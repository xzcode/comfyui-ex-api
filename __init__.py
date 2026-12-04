"""ComfyUI EX API: direct OpenAI-compatible image nodes."""
import base64
import io
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
import requests
import torch
from PIL import Image

_CONFIG = Path(__file__).with_name("config.local.json")
_DEFAULT_MODEL = "gpt-image-2.6-sunburst"


def _config():
    try:
        cfg = json.loads(_CONFIG.read_text(encoding="utf-8")) if _CONFIG.exists() else {}
        if not isinstance(cfg, dict):
            raise ValueError()
    except (OSError, ValueError):
        raise RuntimeError("EX API: invalid config.local.json") from None
    key = (os.getenv("EX_OPENAI_API_KEY") or cfg.get("api_key") or
           os.getenv("OPENAI_API_KEY") or "").strip()
    base = (os.getenv("EX_OPENAI_BASE_URL") or cfg.get("base_url") or
            os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    url = urlsplit(base)
    if (not url.hostname or url.username or url.password or url.query or url.fragment
            or (url.scheme != "https" and not (
                url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
            ))):
        raise RuntimeError("EX API: base URL must be HTTPS or HTTP loopback, without credentials or query")
    if not key:
        raise RuntimeError("EX API: set EX_OPENAI_API_KEY or config.local.json api_key")
    try:
        timeout = float(cfg.get("timeout_seconds", 600))
        if not 0 < timeout < float("inf"):
            raise ValueError()
    except (ValueError, TypeError):
        raise RuntimeError("EX API: timeout_seconds must be positive") from None
    return key, base, timeout


class _Bearer(requests.auth.AuthBase):
    def __init__(self, key):
        self.key = key

    def __call__(self, request):
        request.headers["Authorization"] = "Bearer " + self.key
        return request


def _request(endpoint, params, files=None):
    key, base, timeout = _config()
    options = {"data": params, "files": files} if files else {"json": params}
    try:
        with requests.post(
            base + "/images/" + endpoint, auth=_Bearer(key),
            timeout=(15, timeout), allow_redirects=False, **options
        ) as response:
            if not 200 <= response.status_code < 300:
                hints = {401: "check API key", 403: "check model/project access",
                         429: "check API quota or rate limit",
                         400: "check model, size, quality and inputs"}
                hint = hints.get(response.status_code, "check provider availability and settings")
                raise RuntimeError(f"EX API: HTTP {response.status_code}; {hint}")
            try:
                body = response.json()
            except ValueError:
                raise RuntimeError("EX API: invalid JSON response") from None
    except requests.exceptions.Timeout:
        raise RuntimeError("EX API: timed out; check provider usage before retrying") from None
    except requests.exceptions.RequestException:
        raise RuntimeError("EX API: connection failed; check network and base URL") from None
    return _decode(body)


def _decode(body):
    try:
        data = base64.b64decode(body["data"][0]["b64_json"], validate=True)
        with Image.open(io.BytesIO(data)) as img:
            rgba = np.asarray(img.convert("RGBA"), dtype=np.float32) / 255.0
        rgb = torch.from_numpy(rgba[:, :, :3].copy()).unsqueeze(0)
        mask = torch.from_numpy((1.0 - rgba[:, :, 3]).copy()).unsqueeze(0)
        usage = json.dumps(body.get("usage"), ensure_ascii=False)
    except (KeyError, IndexError, TypeError, ValueError, OSError):
        raise RuntimeError("EX API: response did not contain a valid base64 raster image") from None
    return rgb, mask, usage


def _png(array, mode):
    buffer = io.BytesIO()
    Image.fromarray(array, mode=mode).save(buffer, format="PNG")
    return buffer.getvalue()


def _reference_files(*batches):
    result = []
    for batch in batches:
        if batch is None:
            continue
        if batch.ndim != 4 or batch.shape[-1] != 3 or not batch.shape[0]:
            raise ValueError("EX API: reference IMAGE must have shape [B,H,W,3]")
        for frame in batch:
            rgb = np.rint(np.clip(frame.detach().cpu().numpy(), 0, 1) * 255).astype(np.uint8)
            blob = _png(rgb, "RGB")
            if len(blob) >= 50 * 1024 * 1024:
                raise ValueError("EX API: each encoded reference must be under 50 MiB")
            result.append(blob)
            if len(result) > 16:
                raise ValueError("EX API: maximum 16 reference images per request")
    if not result:
        raise ValueError("EX API: at least one reference image is required")
    return result


def _mask_file(mask, height, width):
    if mask.ndim == 3 and mask.shape[0] == 1:
        mask = mask[0]
    if tuple(mask.shape) != (height, width):
        raise ValueError("EX API: supply one MASK with the same dimensions as the first image")
    alpha = np.rint((1 - np.clip(mask.detach().cpu().numpy(), 0, 1)) * 255).astype(np.uint8)
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[:, :, 3] = alpha
    blob = _png(rgba, "RGBA")
    if len(blob) >= 4 * 1024 * 1024:
        raise ValueError("EX API: encoded mask must be under 4 MiB")
    return blob


def _params(prompt, model, size, quality, complexity, background, output_format):
    if not prompt.strip() or not model.strip():
        raise ValueError("EX API: prompt and model are required")
    size = size.strip()
    if size != "auto" and not re.fullmatch(r"[1-9]\d*x[1-9]\d*", size):
        raise ValueError("EX API: size must be auto or WIDTHxHEIGHT")
    if background == "transparent" and output_format == "jpeg":
        raise ValueError("EX API: JPEG cannot preserve transparency")
    result = dict(prompt=prompt, model=model.strip(), size=size, quality=quality,
                  output_format=output_format, n=1)
    if complexity != "default":
        result["complexity"] = complexity
    if background != "default":
        result["background"] = background
    return result


def _inputs():
    return {
        "prompt": ("STRING", {"multiline": True, "default": ""}),
        "model": ("STRING", {"default": _DEFAULT_MODEL}),
        "size": ("STRING", {"default": "1024x1024"}),
        "quality": (["auto", "low", "medium", "high", "xhigh", "max"], {"default": "medium"}),
        "complexity": (["default", "low", "medium", "high"], {"default": "default"}),
        "background": (["default", "auto", "opaque", "transparent"], {"default": "default"}),
        "output_format": (["png", "webp", "jpeg"], {"default": "png"}),
        "run_nonce": ("INT", {"default": 0, "min": 0, "max": 0xffffffffffffffff,
                              "control_after_generate": True}),
    }


class EXOpenAIImageGenerate:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": _inputs()}

    RETURN_TYPES = ("IMAGE", "MASK", "STRING")
    RETURN_NAMES = ("image", "alpha_mask", "usage_json")
    FUNCTION = "generate"
    CATEGORY = "EX API/OpenAI"

    def generate(self, prompt, model, size, quality, complexity, background,
                 output_format, run_nonce):
        return _request("generations", _params(prompt, model, size, quality,
                        complexity, background, output_format))


class EXOpenAIImageEdit:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image": ("IMAGE",), **_inputs()},
                "optional": {"reference_2": ("IMAGE",), "reference_3": ("IMAGE",),
                             "mask": ("MASK",)}}

    RETURN_TYPES = ("IMAGE", "MASK", "STRING")
    RETURN_NAMES = ("image", "alpha_mask", "usage_json")
    FUNCTION = "edit"
    CATEGORY = "EX API/OpenAI"

    def edit(self, image, prompt, model, size, quality, complexity, background,
             output_format, run_nonce, reference_2=None, reference_3=None, mask=None):
        params = _params(prompt, model, size, quality, complexity, background, output_format)
        refs = _reference_files(image, reference_2, reference_3)
        name = "image" if len(refs) == 1 else "image[]"
        files = [(name, (f"reference_{i}.png", blob, "image/png"))
                 for i, blob in enumerate(refs)]
        if mask is not None:
            files.append(("mask", ("mask.png", _mask_file(mask, image.shape[1],
                                                          image.shape[2]), "image/png")))
        return _request("edits", params, files)


NODE_CLASS_MAPPINGS = {
    "EXOpenAIImageGenerate": EXOpenAIImageGenerate,
    "EXOpenAIImageEdit": EXOpenAIImageEdit,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "EXOpenAIImageGenerate": "EX OpenAI Image Generate",
    "EXOpenAIImageEdit": "EX OpenAI Image Edit",
}

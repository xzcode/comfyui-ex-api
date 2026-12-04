# ComfyUI EX API

[简体中文](README.zh-CN.md)

Lightweight custom nodes for calling your own OpenAI-compatible image API directly from ComfyUI. No separate service, Comfy Credits, GPU for API inference, or ComfyUI fork is required.

## Install

In the ComfyUI Python environment:

```sh
cd ComfyUI/custom_nodes
git clone https://github.com/xzcode/comfyui-ex-api.git
cd comfyui-ex-api
python -m pip install -r requirements.txt
```

The repository is private; authenticate Git before cloning. Use the actual ComfyUI interpreter (including its virtual environment or embedded Python). Configure the API before starting/restarting ComfyUI.

Option A: set `EX_OPENAI_API_KEY` and optionally `EX_OPENAI_BASE_URL` in the ComfyUI process environment. The standard `OPENAI_API_KEY` and `OPENAI_BASE_URL` are fallbacks.

Option B: copy `config.example.json` to `config.local.json`, fill in your credentials, and restrict access to the file. It is intentionally ignored by Git. EX-specific environment variables take precedence over the local file; standard OpenAI variables are the final fallback. The base URL must include any required version prefix (normally /v1). Only use a provider endpoint you trust: your API key, prompts and reference images are sent there. Never commit keys, paste keys into workflows, or use an untrusted proxy. The local file is plaintext, not encrypted.

## Nodes

- **EX OpenAI Image Generate**: text to image.
- **EX OpenAI Image Edit**: image edit, optional reference batches (up to 16 total), optional mask on the first image. A white mask region indicates the area to edit.
- Both accept a free-form model name and size, quality, optional complexity/background, and raster output format. GPT Image 2.6 Sunburst is the default; use `gpt-image-2.6-flare` for Flare. Actual options and access depend on the provider/model.
- Connect IMAGE to Preview Image or Save Image. For alpha preservation, use the alpha MASK output with ComfyUI's Join Image with Alpha node before saving a PNG. MASK is inverted alpha (1 = transparent).
- usage_json is the provider-reported usage JSON, or null if absent. This is not a price calculator.
- run_nonce is a cache-busting control, not a model seed. Change it (or select increment/randomize after generation) to request a new image. Unchanged inputs may reuse ComfyUI's cache. Each real request is billable; no automatic retry is performed.

The nodes return a decoded image tensor, not the original encoded file. Downstream nodes determine how it is saved. v0.1 handles single raster output per request; SVG/GIF, asynchronous Batch API, and additional providers are future extensions. Compatible gateways must support the Images API and base64 raster responses.

## Example

Import an API-format example using your own ComfyUI API client, or create a node from EX API/OpenAI and connect its IMAGE output to Save Image. See `examples/generate.api.json`. Executing it consumes your provider's API balance.

## Offline tests

```sh
python -m unittest discover -s tests -v
```

Tests use fake API responses; they do not require a key or make paid requests. Live API and ComfyUI integration still need verification in a real installation.

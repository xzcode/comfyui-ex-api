import base64
import importlib.util
import io
import json
import os
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

import torch
from PIL import Image

spec = importlib.util.spec_from_file_location("ex_api", Path(__file__).parents[1] / "__init__.py")
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)


class NodeTests(unittest.TestCase):
    def test_decode_rgba(self):
        buf = io.BytesIO()
        Image.new("RGBA", (2, 3), (255, 128, 0, 64)).save(buf, format="PNG")
        data = {"data": [{"b64_json": base64.b64encode(buf.getvalue()).decode()}],
                "usage": {"total_tokens": 42}}
        image, mask, usage = m._decode(data)
        self.assertEqual(tuple(image.shape), (1, 3, 2, 3))
        self.assertEqual(tuple(mask.shape), (1, 3, 2))
        self.assertAlmostEqual(mask[0, 0, 0].item(), 1-64/255, places=6)
        self.assertEqual(json.loads(usage)["total_tokens"], 42)

    def test_params_omit_defaults(self):
        p = m._params("cat", "custom", "auto", "medium", "default", "default", "png")
        self.assertEqual(p["n"], 1)
        self.assertNotIn("complexity", p)
        self.assertNotIn("background", p)

    def test_generate(self):
        with patch.object(m, "_request", return_value="response") as request:
            result = m.EXOpenAIImageGenerate().generate(
                "cat", "custom", "1024x1024", "high", "high", "opaque", "png", 4)
            self.assertEqual(result, "response")
            self.assertEqual(request.call_args.args[0], "generations")
            self.assertEqual(request.call_args.args[1]["complexity"], "high")
            self.assertNotIn("run_nonce", request.call_args.args[1])

    def test_multi_edit_and_mask(self):
        image = torch.zeros(2, 4, 3, 3)
        mask = torch.ones(1, 4, 3)
        with patch.object(m, "_request", return_value="response") as request:
            m.EXOpenAIImageEdit().edit(image, "edit", "custom", "auto",
                                      "auto", "default", "default", "png", 0, mask=mask)
            endpoint, params, files = request.call_args.args
            self.assertEqual(endpoint, "edits")
            self.assertEqual([f[0] for f in files], ["image[]", "image[]", "mask"])
            with Image.open(io.BytesIO(files[-1][1][1])) as png:
                self.assertEqual(png.getpixel((0, 0))[3], 0)

    def test_mask_shape_rejected(self):
        with self.assertRaises(ValueError):
            m._mask_file(torch.zeros(2, 3, 4), 3, 4)

    def test_reference_limit(self):
        with self.assertRaises(ValueError):
            m._reference_files(torch.zeros(17, 2, 2, 3))

    def test_invalid_transparency(self):
        with self.assertRaises(ValueError):
            m._params("cat", "custom", "auto", "auto", "default", "transparent", "jpeg")

    def test_bad_base_url(self):
        with patch.object(m.ex_auth, "_read", return_value={}), patch.dict(os.environ, {"EX_OPENAI_API_KEY": "test",
                                     "EX_OPENAI_BASE_URL": "http://example.org/v1"}, clear=True):
            with self.assertRaises(RuntimeError):
                m._config()

    def test_no_key_in_node_input(self):
        for node in m.NODE_CLASS_MAPPINGS.values():
            self.assertNotIn("api_key", node.INPUT_TYPES()["required"])
            self.assertNotIn("base_url", node.INPUT_TYPES()["required"])


if __name__ == "__main__":
    unittest.main()

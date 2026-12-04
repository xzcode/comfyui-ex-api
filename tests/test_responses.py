import importlib.util
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import torch

spec = importlib.util.spec_from_file_location("ex_api_test", Path(__file__).parents[1] / "__init__.py")
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)
r = m.ex_responses
a = m.ex_auth


def stream(event):
    return ["data: " + json.dumps(event), ""]


class ReviewTests(unittest.TestCase):
    def test_completed_stream(self):
        lines = stream({"type": "response.completed", "response": {
            "status": "completed", "output": [{"type": "message", "content": [
                {"type": "output_text", "text": "hello"}]}]}})
        self.assertEqual(r._read_stream(lines, "ChatGPT OAuth"), "hello")

    def test_missing_terminal_event(self):
        with self.assertRaises(r.ResponseError):
            r._read_stream(stream({"type": "response.output_text.delta", "delta": "pass"}), "API Key")

    def test_quota_failure_not_a_rejection(self):
        with self.assertRaisesRegex(r.ResponseError, "usage_limit_exceeded"):
            r._read_stream(stream({"type": "response.failed", "response": {
                "error": {"code": "subscription_sharing_usage_limit_exceeded"}}}), "ChatGPT OAuth")

    def test_refusal(self):
        with self.assertRaises(r.ResponseError):
            r._completed_text({"status": "completed", "output": [{"type": "message",
                "content": [{"type": "refusal", "refusal": "declined"}]}]})

    def test_validation(self):
        with self.assertRaises(r.ResponseError):
            r._parsed('{"passed":"false","score":95,"issues":[],"repair_prompt":""}', r.QUALITY_SCHEMA)

    def test_quality_pass(self):
        self.assertEqual(r.quality_verdict(
            {"passed": True, "score": 95, "issues": [], "repair_prompt": ""}, 90),
            (True, 95, "", "[]"))

    def test_quality_fail(self):
        result = r.quality_verdict(
            {"passed": False, "score": 60, "issues": ["bad anatomy"], "repair_prompt": "Fix hands"}, 90)
        self.assertEqual(result[0], False)
        self.assertEqual(result[2], "Fix hands")

    def test_threshold_does_not_allow_empty_repair(self):
        with self.assertRaises(r.ResponseError):
            r.quality_verdict({"passed": True, "score": 80, "issues": [], "repair_prompt": ""}, 90)

    def test_image_data(self):
        parts = r._image_parts(torch.zeros(2, 4, 3, 3))
        self.assertEqual(len(parts), 2)
        self.assertTrue(parts[0]["image_url"].startswith("data:image/png;base64,"))

    def test_no_paid_fallback(self):
        with patch.object(a, "chatgpt_credentials", side_effect=a.AuthError("not authorized")), \
             patch.object(a, "api_credentials") as api:
            with self.assertRaises(a.AuthError):
                r.respond("ChatGPT OAuth", "default", "model", "test")
            api.assert_not_called()

    def test_auth_persistence_and_rotating_refresh(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(a, "ROOT", Path(temp)):
            host = a._host_id()
            self.assertEqual(host, a._host_id())
            path = a._path("default")
            a._write(path, {"access_token": "old", "refresh_token": "old_refresh",
                            "client_id": "oaiapp_test", "host_id": host,
                            "expires_at": time.time()-1, "scopes": a.SCOPES.split()})
            with patch.object(a, "_exchange", return_value={
                "access_token": "new", "refresh_token": "new_refresh", "expires_in": 3600,
                "scope": a.SCOPES}) as exchange:
                self.assertEqual(a.chatgpt_credentials()[0], "new")
                self.assertEqual(a.chatgpt_credentials()[0], "new")
                exchange.assert_called_once()
                self.assertEqual(a._read(path)["refresh_token"], "new_refresh")

    def test_invalid_account_alias(self):
        with self.assertRaises(a.AuthError):
            a._path("../../bad")


if __name__ == "__main__":
    unittest.main()

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
import json

sys.path.insert(0,str(Path(__file__).parents[1]))
import ex_batch as b


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.rows=[{"id":"hero","prompt":"draw hero"}]
        self.settings={"review_model":"vision","retries":1}
        self.client=Mock()
        self.client.base="http://127.0.0.1:8188"
        self.client.submit.return_value="receipt"
        self.client.history.return_value=None
        self.client.locate.return_value=None

    def test_dry_run_no_network_or_journal(self):
        with tempfile.TemporaryDirectory() as d:
            journal=Path(d)/"state.json"
            b.run_batch(self.rows,self.settings,journal,self.client)
            self.assertFalse(journal.exists())
            self.client.submit.assert_not_called()

    def test_success_resume_skips(self):
        with tempfile.TemporaryDirectory() as d:
            journal=Path(d)/"state.json"
            def wait(*_):
                rec=json.loads(journal.read_text())["jobs"]["hero"]
                return {"status":{"status_str":"success","completed":True},
                        "outputs":{rec["save_node"]:{"images":[{"subfolder":"approved","type":"output",
                                  "filename":f"hero_{rec['nonce']}_00001_.png"}]}}}
            self.client.wait.side_effect=wait
            b.run_batch(self.rows,self.settings,journal,self.client,execute=True)
            b.run_batch(self.rows,self.settings,journal,self.client,execute=True)
            self.client.submit.assert_called_once()
            self.assertEqual(json.loads(journal.read_text())["jobs"]["hero"]["state"],"approved")

    def test_ambiguous_submit_never_resends(self):
        with tempfile.TemporaryDirectory() as d:
            journal=Path(d)/"state.json"
            self.client.submit.side_effect=b.BatchError("lost receipt")
            with self.assertRaises(b.BatchError):
                b.run_batch(self.rows,self.settings,journal,self.client,execute=True)
            with self.assertRaisesRegex(b.BatchError,"uncertain"):
                b.run_batch(self.rows,self.settings,journal,self.client,execute=True)
            self.client.submit.assert_called_once()

    def test_reconcile_lost_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            journal=Path(d)/"state.json"
            self.client.submit.side_effect=b.BatchError("lost receipt")
            with self.assertRaises(b.BatchError):
                b.run_batch(self.rows,self.settings,journal,self.client,execute=True)
            self.client.locate.return_value="recovered"
            def wait(pid,_):
                self.assertEqual(pid,"recovered")
                rec=json.loads(journal.read_text())["jobs"]["hero"]
                return {"status":{"status_str":"success","completed":True},
                        "outputs":{rec["save_node"]:{"images":[{"subfolder":"rejected","type":"output",
                                  "filename":f"hero_{rec['nonce']}_00001_.png"}]}}}
            self.client.wait.side_effect=wait
            b.run_batch(self.rows,self.settings,journal,self.client,execute=True)
            self.client.submit.assert_called_once()
            self.assertEqual(json.loads(journal.read_text())["jobs"]["hero"]["state"],"rejected")

    def test_failed_execution_does_not_regenerate(self):
        with tempfile.TemporaryDirectory() as d:
            journal=Path(d)/"state.json"
            self.client.wait.return_value={"status":{"status_str":"error"}}
            with self.assertRaises(b.BatchError):
                b.run_batch(self.rows,self.settings,journal,self.client,execute=True)
            with self.assertRaises(b.BatchError):
                b.run_batch(self.rows,self.settings,journal,self.client,execute=True)
            self.client.submit.assert_called_once()

    def test_duplicate_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"data.json"
            path.write_text(json.dumps(self.rows*2))
            with self.assertRaises(b.BatchError):
                b.load_manifest(path)

    def test_mismatched_receipt(self):
        with self.assertRaises(b.BatchError):
            b.result_record({"status":{"status_str":"success","completed":True},
                "outputs":{"2":{"images":[{"type":"output","subfolder":"approved","filename":"wrong.png"}]}}},"2","hero",1)

    def test_nonlocal_target(self):
        with self.assertRaises(b.BatchError):
            b.Client("https://example.org")

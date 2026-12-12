import json
import unittest
import tempfile
from pathlib import Path
from unittest import mock

import dreamteam_integration as d


class IntegrationTests(unittest.TestCase):
    def setup_case(self):
        prompt, expected = d.fixture("seek-terminal")
        f = expected["__patch__"]
        answer = json.dumps({"edits": [{"file": n, "old": f["before"][n], "new": text}
                                     for n, text in f["after"].items()]})
        record = {"id": "a"*32, "plan": {"case": "seek-terminal", "team": "Studio Android",
                  "alias": "qwen", "fixture_hash": d.ab.hash_text(prompt + json.dumps(expected, sort_keys=True))}}
        session = {"id": "b"*32, "state": "done", "final": True}
        result = {"session": session["id"], "final": True, "tasks": [{"status": "done"}]}
        return record, session, result, answer

    def test_exact_artifact_not_human_acceptance(self):
        record, session, result, answer = self.setup_case()
        r = d.evaluate(record, session, result, answer)
        self.assertTrue(r["exact_target"])
        self.assertIsNone(r["human_acceptance"])
        self.assertEqual(r["task_counts"], {"done": 1})
        self.assertNotIn(answer, str(r))

    def test_running_missing_or_wrong_result(self):
        record, session, result, answer = self.setup_case()
        self.assertIsNone(d.evaluate(record, session, result, None)["exact_target"])
        self.assertFalse(d.evaluate(record, session, result, "{}")["exact_target"])
        self.assertIsNone(d.evaluate(record, dict(session, final=False), result, answer)["exact_target"])
        with self.assertRaises(ValueError):
            d.evaluate(record, session, dict(result, session="c"*32), answer)

    def test_recovery_requires_unique_client_ref(self):
        record = {"client_ref": "unique"}
        with mock.patch.object(d, "_load", return_value=record), mock.patch.object(d, "_session_path") as path, mock.patch.object(d, "api",
                return_value={"sessions": [{"client_ref": "other"}]}):
            path.return_value.exists.return_value = False
            with self.assertRaises(RuntimeError):
                d.resolve_run("a"*32)

    def test_saved_mapping_resolves_exact_session(self):
        run_id, sid = "a"*32, "b"*32
        record = {"client_ref": "unique"}
        summary = {"id": sid, "client_ref": "unique", "state": "done"}
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "mapping.json"
            d.sm._write_private_json(path, {"id": sid, "client_ref": "unique"})
            with mock.patch.object(d, "_load", return_value=record), \
                 mock.patch.object(d, "_session_path", return_value=path), \
                 mock.patch.object(d, "api", return_value={"session": summary}) as api:
                self.assertEqual(d.resolve_run(run_id), (record, summary))
                api.assert_called_once_with("GET", "/sessions/" + sid)
            with mock.patch.object(d, "_load", return_value=record), \
                 mock.patch.object(d, "_session_path", return_value=path), \
                 mock.patch.object(d, "api", return_value={"session": dict(summary, client_ref="other")}):
                with self.assertRaises(RuntimeError):
                    d.resolve_run(run_id)

    def test_active_session_blocks(self):
        with mock.patch.object(d.sm, "request", return_value={"sessions": [{"id": "live", "status": "running"}]}):
            with self.assertRaises(RuntimeError):
                d._active_session_check()

    def test_unknown_case(self):
        with self.assertRaises(ValueError):
            d.fixture("unknown")

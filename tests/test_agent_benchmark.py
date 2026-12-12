import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import agent_benchmark as ab


class AgentBenchmarkTests(unittest.TestCase):
    def profile(self):
        return {"name": "Developer", "description": "Code", "instructions": "Review"}

    def test_variants_and_strict_score(self):
        rows = ab.variants(self.profile(), {"audit": "Audit", "docs": "Docs"})
        self.assertEqual([r[0] for r in rows], ["baseline", "role", "role+audit", "role+docs", "role+all"])
        self.assertNotIn("Review", rows[0][1])
        self.assertNotIn("Docs", rows[2][1])
        self.assertTrue(ab.score('{"x":1}', {"x": 1})["exact"])
        self.assertFalse(ab.score('{"x":true}', {"x": 1})["exact"])
        self.assertFalse(ab.score('{"x":1,"y":2}', {"x": 1})["exact"])
        self.assertFalse(ab.score("bad", {"x": 1})["exact"])
        self.assertFalse(ab.score('{"x":0,"x":1}', {"x": 1})["exact"])

    def test_report_errors_and_cancel(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(ab.core, "REPORTS", Path(td)), \
             mock.patch.object(ab.core, "prepare"), \
             mock.patch.object(ab.core, "atomic_json", side_effect=lambda p, d: p.write_text(json.dumps(d))), \
             mock.patch.object(ab, "_identity", return_value={"port": 8091}), \
             mock.patch.object(ab, "_chat", side_effect=OSError("offline")):
            r = ab.run("model", self.profile(), {}, "android")
            self.assertEqual(r["status"], "complete")
            self.assertEqual(r["summary"]["baseline"]["errors"], 3)
            self.assertIsNone(r["summary"]["baseline"]["prompt_tokens"])
            stop = threading.Event()
            stop.set()
            r = ab.run("model", self.profile(), {}, "android", cancel=stop)
            self.assertEqual(r["status"], "cancelled")
            self.assertEqual(json.loads(Path(r["report_path"]).read_text())["rows"], [])

    def test_only_managed_running_server(self):
        with mock.patch.object(ab.multi, "inspect", return_value={"managed": False, "alive": True, "state": "running"}):
            with self.assertRaises(RuntimeError):
                ab._identity("model")

if __name__ == "__main__":
    unittest.main()

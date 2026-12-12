import tempfile
import unittest
from pathlib import Path

import agent_analytics as a


def row(variant, exact=True, task="seek", repeat=1, tokens=100, status="OK", finish="stop"):
    return {"variant": variant, "task": task, "repeat": repeat, "status": status,
            "score": {"exact": exact}, "elapsed_s": 1.5,
            "run": {"answer": "PRIVATE ANSWER", "prompt_tokens": tokens,
                    "completion_tokens": 20, "finish_reason": finish}}


def report(rows):
    return {"format": a.FORMATS["agent-benchmark"], "status": "complete",
            "alias": "qwen4", "role": "developer", "server": {"backend": "strata", "context": 32768},
            "suite": "engineering", "rows": rows}


class AnalyticsTests(unittest.TestCase):
    def test_pair_only_same_task_and_repeat(self):
        r = a.analyze("agent-benchmark", report([row("role", False), row("role+skill:test", True),
                      row("role", True, repeat=2), row("role+skill:test", False, task="other")]))
        p = next(x for x in r["comparisons"] if x["candidate"] == "role+skill:test")
        self.assertEqual((p["paired"], p["improved"], p["regressed"]), (1, 1, 0))
        self.assertEqual((p["unpaired_baseline"], p["unpaired_candidate"]), (1, 1))
        self.assertNotIn("PRIVATE ANSWER", str(r))

    def test_missing_usage_and_truncation(self):
        r = a.analyze("agent-benchmark", report([row("role", tokens=None, finish="length")]))
        m = r["groups"][0]
        self.assertIsNone(m["input_tokens"])
        self.assertEqual(m["exact"], 0)
        self.assertEqual(m["truncated"], 1)

    def test_duplicate_rejected(self):
        with self.assertRaises(ValueError):
            a.analyze("agent-benchmark", report([row("role"), row("role")]))

    def test_context_roles_not_pooled(self):
        rows = [{"role": role, "task": "t", "level": level, "status": "OK", "score": {"exact": True},
                 "run": {"prompt_tokens": 10}, "elapsed_s": 1}
                for role in ("architect", "developer") for level in ("compact", "medium")]
        r = a.analyze("team-benchmark", dict(report(rows), format=a.FORMATS["team-benchmark"]))
        self.assertEqual([p["paired"] for p in r["comparisons"] if p["candidate"] == "medium"], [1, 1])

    def test_delivery_compares_only_implementation_and_baseline(self):
        rows = [{"role": "developer", "case": "seek", "repeat": 0, "stage": stage, "answer": "{}",
                 "score": {"exact": True}, "elapsed_s": 1} for stage in ("baseline", "implementation")]
        rows.append(dict(rows[0], role="reviewer", stage="review"))
        r = a.analyze("team-delivery-benchmark", dict(report(rows), format=a.FORMATS["team-delivery-benchmark"]))
        self.assertEqual(r["comparisons"][0]["paired"], 1)
        self.assertEqual(r["comparisons"][0]["role"], "developer")
        self.assertEqual(len(r["groups"]), 3)

    def test_private_report_and_no_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            folder = root / "agent-benchmark"
            folder.mkdir(mode=0o700)
            path = folder / "20261212-120000-abcdef12.json"
            a.sm._write_private_json(path, report([row("role")]))
            self.assertEqual(len(a.list_reports(root)["reports"]), 1)
            self.assertEqual(a.read_report("agent-benchmark", path.name, root)["rows"], 1)
            with self.assertRaises(ValueError):
                a.read_report("agent-benchmark", "../secret.json", root)

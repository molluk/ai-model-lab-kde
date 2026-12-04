"""Regression tests for model passport report and telemetry readers."""
from __future__ import annotations

import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import model_dashboard


class ModelDashboardTests(unittest.TestCase):
    def test_prometheus_speculative_delta_and_acceptance_rate(self):
        before = model_dashboard.parse_prometheus_metrics(
            "# TYPE llamacpp:spec_decode_num_draft_tokens_total counter\n"
            "llamacpp:spec_decode_num_draft_tokens_total 100\n"
            "llamacpp:spec_decode_num_accepted_tokens_total 60\n"
            "llamacpp:spec_decode_num_drafts_total 20\n"
        )
        after = model_dashboard.parse_prometheus_metrics(
            "llamacpp:spec_decode_num_draft_tokens_total 150\n"
            "llamacpp:spec_decode_num_accepted_tokens_total 100\n"
            "llamacpp:spec_decode_num_drafts_total 30\n"
        )
        delta = model_dashboard.speculative_delta(before, after)
        self.assertTrue(delta["available"])
        self.assertEqual(delta["draft_tokens"], 50)
        self.assertEqual(delta["accepted_tokens"], 40)
        self.assertEqual(delta["drafts"], 10)
        self.assertEqual(delta["acceptance_rate"], 0.8)

    def test_missing_prometheus_metrics_are_not_reported_as_zero(self):
        delta = model_dashboard.speculative_delta({}, {})
        self.assertFalse(delta["available"])
        self.assertIsNone(delta["draft_tokens"])
        self.assertIsNone(delta["accepted_tokens"])
        self.assertIsNone(delta["acceptance_rate"])

    def test_loads_benchmark_v2_and_legacy_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            v2_root = root / "benchmark_v2_test"
            model_dir = v2_root / "models" / "model-a"
            model_dir.mkdir(parents=True)
            (model_dir / "summary.json").write_text(json.dumps({
                "alias": "model-a", "name": "Model A", "status": "completed",
                "started_at": "2026-12-02T10:00:00+00:00",
                "finished_at": "2026-12-02T10:02:00+00:00",
                "profile": {"context": 65536},
                "suites": {"speed": {"generation_tps": 42.5, "runs": []}},
                "mtp": {"request_timings": {"available": True, "draft_tokens": 10,
                        "accepted_tokens": 7, "acceptance_rate": 0.7}},
                "hardware": {"vram_mib": {"max": 18000}, "ram_gib": {"max": 20}},
            }), encoding="utf-8")
            (model_dir / "telemetry.csv").write_text(
                "seconds,gpu_percent,vram_mib\n0,20,1000\n1,80,18000\n", encoding="utf-8")
            (v2_root / "summary.json").write_text(json.dumps({
                "benchmark": "AI Model Lab Benchmark v2",
                "models": [{"alias": "model-a", "name": "Model A",
                            "status": "completed", "report_dir": str(model_dir)}],
            }), encoding="utf-8")
            legacy_dir = root / "model-b_speed_20261202"
            legacy_dir.mkdir()
            (legacy_dir / "summary.json").write_text(json.dumps({
                "model": "model-b", "kind": "speed", "elapsed_s": 12,
                "result": {"status": "completed", "cases": [
                    {"tokens_per_wall_s": 18.0}
                ]},
                "hardware": {"vram_mib": {"max": 9000}},
            }), encoding="utf-8")

            records = model_dashboard.load_records(root)
            self.assertEqual({item["alias"] for item in records}, {"model-a", "model-b"})
            model_a = next(item for item in records if item["alias"] == "model-a")
            metrics = model_dashboard.extract_metrics(model_a)
            self.assertEqual(metrics["generation_tps"], 42.5)
            self.assertEqual(metrics["configured_context"], 65536)
            self.assertEqual(metrics["vram_peak_mib"], 18000)
            self.assertEqual(metrics["mtp_draft_tokens"], 10)
            self.assertEqual(metrics["mtp_accepted_tokens"], 7)
            self.assertEqual(metrics["mtp_acceptance_rate"], 0.7)
            samples = model_dashboard.load_telemetry(model_a["telemetry_path"])
            self.assertEqual(len(samples), 2)
            self.assertEqual(samples[-1]["gpu_percent"], 80)

    def test_report_paths_cannot_escape_reports_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "reports"
            root.mkdir()
            outside = Path(tmp) / "outside"
            outside.mkdir()
            (outside / "summary.json").write_text(json.dumps({
                "alias": "escape", "status": "completed"
            }), encoding="utf-8")
            (root / "benchmark_v2_escape").mkdir()
            (root / "benchmark_v2_escape" / "summary.json").write_text(json.dumps({
                "models": [{"alias": "escape", "report_dir": str(outside)}]
            }), encoding="utf-8")
            records = model_dashboard.load_records(root)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["alias"], "escape")
            self.assertEqual(records[0]["telemetry_path"], "")


class ReadableReportTests(unittest.TestCase):
    def test_verified_context_is_not_estimated(self):
        model = {"suites": {"text_4096": {"status": "PASS", "fixture": {"target_tokens": 4096}}}}
        self.assertIsNone(model_dashboard.extract_metrics({"summary": model})["verified_context_tokens"])

    def test_mtp_sources_are_not_mixed(self):
        model = {"suites": {"speed": {"status": "completed"}},
                 "mtp": {"request_timings": {"draft_tokens": 10},
                         "server_metrics_delta": {"draft_tokens": 100, "accepted_tokens": 60}}}
        metrics = model_dashboard.extract_metrics({"summary": model})
        self.assertEqual(metrics["mtp_draft_tokens"], 100)
        self.assertEqual(metrics["mtp_acceptance_rate"], .6)

    def test_report_preserves_failure_and_measured_tokens(self):
        model = {"name": "Test | Q4", "alias": "q4", "status": "completed",
                 "suites": {"speed": {"runs": [{"input_tokens": 10, "output_tokens": 20}]},
                            "kotlin_di": {"status": "STAND_FAILURE", "compiled": None,
                                          "compile_status": "DEPENDENCY_UNAVAILABLE"}},
                 "elapsed_s": 20}
        report = model_dashboard.render_model_report(model)
        self.assertIn(r"Test \| Q4", report)
        self.assertIn("Проблема стенда", report)
        self.assertIn("Нет зависимостей", report)
        row = next(model_dashboard.overview_rows([model]))
        self.assertEqual(row["input_tokens"], 10)
        self.assertEqual(row["output_tokens"], 20)
        self.assertIsNone(row["verified_context_tokens"])
        self.assertIn("Проблема стенда", model_dashboard.render_run_report({"models": [model]}))

    def test_unknown_token_total_is_not_zero(self):
        model = {"suites": {"speed": {"runs": [{"input_tokens": 12}, {"input_tokens": None}]}}}
        self.assertIsNone(model_dashboard.model_report_values(model)["input_tokens"])


if __name__ == "__main__":
    unittest.main()

"""Headless regression tests for the AI Model Lab Benchmark v2 runner."""
from __future__ import annotations
import base64
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import benchmark_v2 as bench


def valid_kotlin_files():
    return {
        "settings.gradle.kts": 'rootProject.name = "test"\ninclude(":player", ":hello-screen")',
        "build.gradle.kts": 'plugins { kotlin("jvm") version "1.9.24" apply false }',
        "player/build.gradle.kts": 'plugins { kotlin("jvm") }',
        "hello-screen/build.gradle.kts": 'plugins { kotlin("jvm") }\ndependencies { implementation(project(":player")); implementation("io.insert-koin:koin-core:3.5.3") }',
        "player/src/main/kotlin/benchmark/Player.kt": 'package benchmark\ninterface Player { fun play(); fun pause(); fun status(): String }',
        "player/src/main/kotlin/benchmark/SimplePlayer.kt": 'package benchmark\nclass SimplePlayer: Player { override fun play(){}; override fun pause(){}; override fun status()="Idle" }',
        "hello-screen/src/main/kotlin/benchmark/HelloWorldScreen.kt": 'package benchmark\nclass HelloWorldScreen(private val player: Player) { fun hello()="Hello, World!"; fun play()=player.play(); fun pause()=player.pause(); fun status()=player.status() }',
        "hello-screen/src/main/kotlin/benchmark/AppBootstrap.kt": 'package benchmark\nimport org.koin.core.context.startKoin\nimport org.koin.dsl.module\nfun createScreen(): HelloWorldScreen { startKoin { modules(module { single<Player> { SimplePlayer() }; factory { HelloWorldScreen(get()) } }) }; return org.koin.core.context.GlobalContext.get().get() }',
    }


class BenchmarkV2Tests(unittest.TestCase):
    def test_default_time_budgets(self):
        self.assertEqual(bench.DEFAULTS["di_timeout"], 240)
        self.assertEqual(bench.DEFAULTS["compile_timeout"], 120)
        self.assertEqual(bench.DEFAULTS["profile_budget"], 600)
        self.assertGreaterEqual(bench.DEFAULTS["profile_budget"],
                                bench.DEFAULTS["di_timeout"] + bench.DEFAULTS["compile_timeout"])

    def test_json_file_map_is_extracted(self):
        source = {"settings.gradle.kts": 'include(":player", ":hello-screen")',
                  "player/src/main/kotlin/Player.kt": "package benchmark\ninterface Player"}
        parsed = bench.extract_files(json.dumps({"files": source}, ensure_ascii=False))
        self.assertEqual(parsed["settings.gradle.kts"], source["settings.gradle.kts"])
        self.assertIn("player/src/main/kotlin/benchmark/Player.kt", parsed)

    def test_markdown_file_fallback(self):
        fence = chr(96) * 3
        answer = ("### settings.gradle.kts\n" + fence + "kotlin\n"
                  + 'rootProject.name = "demo"\ninclude(":player", ":hello-screen")\n'
                  + fence + "\n\n### player/src/main/kotlin/Player.kt\n"
                  + fence + "kotlin\npackage benchmark\ninterface Player\n" + fence + "\n")
        parsed = bench.extract_files(answer)
        self.assertIn("settings.gradle.kts", parsed)
        self.assertIn("player/src/main/kotlin/benchmark/Player.kt", parsed)

    def test_markdown_comment_filename_fallback(self):
        fence = chr(96) * 3
        answer = fence + "kotlin\n// Player.kt\npackage benchmark\ninterface Player\n" + fence
        parsed = bench.extract_files(answer)
        self.assertIn("player/src/main/kotlin/benchmark/Player.kt", parsed)
        self.assertIn("interface Player", parsed["player/src/main/kotlin/benchmark/Player.kt"])

    def test_unsafe_generated_paths_are_rejected(self):
        self.assertIsNone(bench.normalize_path("../../home/null/secrets.kt"))
        self.assertIsNone(bench.normalize_path("/tmp/evil.kt"))

    def test_static_analysis_detects_missing_root_build_file(self):
        files = valid_kotlin_files()
        del files["build.gradle.kts"]
        result = bench.static_kotlin(files)
        self.assertFalse(result["checks"]["required_files"])
        self.assertIn("build.gradle.kts", result["missing_files"])

    def test_complete_kotlin_project_passes_static_checks(self):
        result = bench.static_kotlin(valid_kotlin_files())
        self.assertEqual(result["passed_indicators"], result["total_indicators"])
        self.assertEqual(result["missing_files"], [])

    def test_qa_fixtures_are_correct(self):
        self.assertEqual(73 * 19 - 48, 1339)
        self.assertEqual(17 * (24 - 9) + 36 / 3, 267)
        self.assertEqual(12 ** 2 + 13 ** 2, 313)

    def test_context_fixtures_have_ground_truth(self):
        text, _ = bench.context_prompt(4096, False)
        for marker in ("TUNDRA-739-K", "повторить", "Q-NEON-17", "NOT_FOUND"):
            self.assertEqual(text.count(marker), 1)
        code, _ = bench.context_prompt(16384, True)
        for marker in ("factory=providePlayer", "impl=VlcPlayer",
                       "open_chain=Screen.onOpen,PlayerController.open,VlcPlayer.play",
                       "stop_chain=Screen.onClose,PlayerController.close,VlcPlayer.stop", "drm=NOT_FOUND"):
            self.assertEqual(code.count(marker), 1)

    def test_png_fixture_is_valid(self):
        uri = bench.vision_png()
        self.assertTrue(uri.startswith("data:image/png;base64,"))
        payload = base64.b64decode(uri.split(",", 1)[1])
        self.assertTrue(payload.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_json_score_requires_exact_schema_and_values(self):
        score = bench.score_json('{"answer": 42}', {"answer": 42})
        self.assertTrue(score["strict_json_schema"])
        self.assertEqual(score["passed"], 1)
        failed = bench.score_json('{"answer": 42, "extra": true}', {"answer": 42})
        self.assertFalse(failed["strict_json_schema"])

    def test_progress_is_monotonic(self):
        progress = bench.Progress(1)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            progress.skip("m", "startup", "start")
            progress.skip("m", "warmup", "warm")
            progress.finish("done")
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        values = [event["percent"] for event in events]
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[-1], 100)

    def test_speed_suite_collects_mtp_response_timings(self):
        args = SimpleNamespace(speed_repeats=2, speed_timeout=10, speed_tokens=32)
        replies = [
            {"elapsed_s": 2.0, "output_tokens": 80, "tokens_per_wall_s": 40.0,
             "timings": {"prompt_per_second": 100.0, "predicted_per_second": 45.0,
                         "draft_n": 8, "draft_n_accepted": 5}},
            {"elapsed_s": 2.0, "output_tokens": 100, "tokens_per_wall_s": 50.0,
             "timings": {"prompt_per_second": 120.0, "predicted_per_second": 50.0,
                         "draft_n": 12, "draft_n_accepted": 9}},
        ]
        with mock.patch.object(bench, "chat", side_effect=replies):
            result = bench.speed_suite(8080, "test-model", args, lambda: 100)
        self.assertEqual(result["generation_tps"], 47.5)
        self.assertEqual(result["prompt_tps"], 110.0)
        self.assertEqual(result["mtp"]["draft_tokens"], 20)
        self.assertEqual(result["mtp"]["accepted_tokens"], 14)
        self.assertEqual(result["mtp"]["acceptance_rate"], 0.7)

    def test_progress_emits_model_and_stage_percentages(self):
        progress = bench.Progress(1, profiles=[{"id": "m", "name": "Model"}])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            progress.begin_model("m", "Model", index=1, total=1)
            progress.skip("m", "startup", "start")
            progress.model_finished("m")
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertIn("model_percent", events[1])
        self.assertIn("stage_percent", events[1])
        self.assertEqual(events[1]["stage_percent"], 100)
        self.assertEqual(events[-1]["models_done"], 1)


    def test_kotlin_suite_preserves_classification(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(bench, "chat", return_value={"answer": "{}"}), \
                 mock.patch.object(bench, "extract_files", return_value=valid_kotlin_files()), \
                 mock.patch.object(bench, "compile_kotlin", return_value={
                     "status": "DEPENDENCY_UNAVAILABLE", "compiled": None}):
                result = bench.kotlin_suite(8080, "m", Path(tmp), SimpleNamespace(di_tokens=32), 10, 10)
        self.assertEqual(result["status"], "STAND_FAILURE")
        self.assertEqual(result["compile_status"], "DEPENDENCY_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import adaptive_resources as a


def sample(vram, ram, swap=0, total=22000):
    return {"vram_mib": vram, "ram_mib": ram, "swap_mib": swap,
            "gpu_total_mib": total, "ram_total_mib": 65536}


class ResourceTests(unittest.TestCase):
    def test_peak_delta_and_margin(self):
        r = a.measure(sample(1000, 8000), [sample(10000, 10000), sample(18000, 24000), sample(16000, 20000)])
        self.assertEqual(r["observed_delta"]["vram_mib"], 17000)
        self.assertEqual(r["recommended_vram_mib"], 18700)
        self.assertEqual(r["recommended_ram_mib"], 17600)

    def test_reject_incomplete_or_swap_growth(self):
        for rows in ([sample(10000, 10000)], [sample(10000, 10000, 1)]*3,
                     [sample(10000, 10000, total=23000)]*3, [sample(1000, 10000)]*3):
            with self.assertRaises(ValueError):
                a.measure(sample(1000, 8000), rows)

    def test_no_calibration_on_running_model(self):
        with mock.patch.object(a, "fingerprint", return_value={"profile_hash": "p"}), \
             mock.patch.object(a.rs, "snapshot", return_value={"profile_hash": "p", "status": "reuse"}), \
             mock.patch.object(a.rs, "_admission_lock", return_value=__import__("contextlib").nullcontext()), \
             mock.patch.object(a.multi, "launch") as launch:
            with self.assertRaises(RuntimeError):
                a.calibrate("model", 1000, 1000, "p")
            launch.assert_not_called()

    def test_recommend_matching_runs_only_and_no_average(self):
        identity = {"key": "a"*64, "alias": "model"}
        with tempfile.TemporaryDirectory() as td, mock.patch.object(a, "_folder", return_value=Path(td)), \
             mock.patch.object(a, "fingerprint", return_value=identity):
            self.assertEqual(a.recommend("model")["status"], "no_measurements")
            for i, v in enumerate((15000, 18000, 50000)):
                identifier = str(i)*32
                a.sm._write_private_json(Path(td)/(identifier+".json"), {
                    "format": a.FORMAT, "identity": identity, "id": identifier,
                    "status": "measured" if i < 2 else "incomplete", "prompt_tokens": 500,
                    "measurement": {"recommended_vram_mib": v, "recommended_ram_mib": 1000}})
            r = a.recommend("model")
            self.assertEqual(r["runs"], 2)
            self.assertEqual(r["vram_mib"], 18000)

    def test_invalid_token_count_is_not_a_recommendation(self):
        identity = {"key": "a"*64, "alias": "model"}
        identifier = "b"*32
        with tempfile.TemporaryDirectory() as td, mock.patch.object(a, "_folder", return_value=Path(td)), \
             mock.patch.object(a, "fingerprint", return_value=identity):
            a.sm._write_private_json(Path(td)/(identifier+".json"), {
                "format": a.FORMAT, "identity": identity, "id": identifier,
                "status": "measured", "prompt_tokens": None,
                "measurement": {"recommended_vram_mib": 18000, "recommended_ram_mib": 1000}})
            with self.assertRaises(ValueError):
                a.recommend("model")

    def test_file_stamp_changes(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)/"model.gguf"
            p.write_bytes(b"a")
            first = a.file_stamp(p)
            p.write_bytes(b"ab")
            self.assertNotEqual(first, a.file_stamp(p))

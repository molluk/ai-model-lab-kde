"""Resource history: temporary database, no real system telemetry."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import telemetry_history as th


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.now = 1000
        self.archive = th.Archive(self.root / 'telemetry' / 'history.sqlite3',
                                  clock=lambda: self.now)

    def test_first_sample_per_bucket_and_persistence(self):
        self.archive.record('cpu', {'util': 20})
        self.assertFalse(self.archive.record('cpu', {'util': 99}))
        self.now += 15
        self.archive.record('cpu', {'util': 60})
        reopened = th.Archive(self.archive.path)
        data = reopened.series('cpu_percent', 0, 900, 1100)
        self.assertEqual((data['count'], data['min'], data['mean'], data['max']), (2, 20, 40, 60))

    def test_gpu_devices_are_independent(self):
        self.archive.record('gpus', [{'index': 0, 'gpu': 10, 'vram': 1000},
                                     {'index': 1, 'gpu': 80, 'vram': 2000}])
        self.assertEqual(self.archive.devices(), [0, 1])
        self.assertEqual(self.archive.series('gpu_percent', 1, 900, 1100)['max'], 80)
        self.assertEqual(self.archive.series('vram_mib', 0, 900, 1100)['max'], 1000)

    def test_unavailable_not_zero_and_gap_preserved(self):
        self.archive.record('cpu', {'util': 10})
        self.now += 15
        self.archive.record('cpu', {})
        self.now += 15
        self.archive.record('cpu', {'util': 30})
        data = self.archive.series('cpu_percent', 0, 990, 1050)
        self.assertEqual(data['count'], 2)
        self.assertEqual(data['samples'][1]['seconds'] - data['samples'][0]['seconds'], 30)

    def test_retention_and_row_cap(self):
        archive = th.Archive(self.archive.path, clock=lambda: self.now, retention=30, max_rows=2)
        for i in range(4):
            archive.record('cpu', {'util': i})
            self.now += 15
        self.assertEqual(archive.series('cpu_percent', 0, 900, 1200)['count'], 2)
        self.now += 100
        archive.record('ram', {'ram': 10})
        self.assertEqual(archive.series('cpu_percent', 0, 900, 1200)['count'], 0)

    def test_export_and_no_overwrite(self):
        self.archive.record('gpus', [{'index': 0, 'vram': 1024, 'gpu': 80}])
        self.archive.record('ram', {'ram': 12, 'ram_total': 64})
        target = self.root / 'history.csv'
        self.assertEqual(self.archive.export_csv(target, 900, 1100), 2)
        with target.open(encoding='utf-8-sig') as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual({x['memory_unit'] for x in rows}, {'GiB', 'MiB'})
        self.assertTrue(all(x['timestamp_utc'].endswith('+00:00') for x in rows))
        original = target.read_bytes()
        with self.assertRaises(FileExistsError):
            self.archive.export_csv(target, 900, 1100)
        self.assertEqual(target.read_bytes(), original)

    def test_archive_failure_does_not_break_live_monitor(self):
        with patch.object(self.archive, 'record', side_effect=OSError('disk unavailable')):
            data = self.archive.wrap('cpu', lambda: {'util': 42})()
        self.assertEqual(data, {'util': 42})
        self.assertIn('cpu', self.archive.status())

    def test_empty_and_invalid_ranges(self):
        self.assertEqual(self.archive.series('cpu_percent', 0, 900, 1100)['count'], 0)
        with self.assertRaises(ValueError):
            self.archive.series('sql injection', 0, 900, 1100)
        with self.assertRaises(ValueError):
            self.archive.series('cpu_percent', 0, 0, th.RETENTION+1)

    def test_report_interval(self):
        path = self.root / 'summary.json'
        path.write_text(json.dumps({'started_at': '2026-12-16T12:00:00+03:00',
                                   'finished_at': '2026-12-16T12:30:00+03:00'}))
        start, end = th.report_range(path)
        self.assertEqual(end-start, 1800)
        path.write_text(json.dumps({'started_at': '2026-12-16T12:00:00',
                                   'finished_at': '2026-12-16T12:30:00'}))
        with self.assertRaises(ValueError):
            th.report_range(path)


if __name__ == '__main__':
    unittest.main()

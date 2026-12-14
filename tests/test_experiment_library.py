import fcntl
import json
import os
import tempfile
import unittest
from pathlib import Path

import experiment_library as library


class ExperimentLibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'drafts.json'
        self.entry = {'base': 'a' * 64, 'changes': {'context': 32768, 'no_kv_offload': False}}

    def test_roundtrip_and_alias_isolation(self):
        library.save(self.path, 'bonsai', '32К', self.entry)
        library.save(self.path, 'other', '32К', self.entry)
        self.assertEqual(library.list_records(self.path, 'bonsai'),
                         [{'alias': 'bonsai', 'name': '32К', **self.entry}])
        self.assertEqual(library.list_records(self.path, 'missing'), [])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_duplicate_does_not_overwrite(self):
        library.save(self.path, 'bonsai', 'x', self.entry)
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            library.save(self.path, 'bonsai', 'x', {**self.entry, 'changes': {'context': 4096}})
        self.assertEqual(self.path.read_bytes(), before)

    def test_delete_matches_full_record(self):
        library.save(self.path, 'bonsai', 'x', self.entry)
        record = library.list_records(self.path, 'bonsai')[0]
        with self.assertRaises(ValueError):
            library.delete(self.path, {**record, 'base': 'b' * 64})
        library.delete(self.path, record)
        self.assertEqual(library.list_records(self.path, 'bonsai'), [])

    def test_corruption_is_not_overwritten(self):
        self.path.write_text('{broken', encoding='utf-8')
        with self.assertRaises(ValueError):
            library.save(self.path, 'bonsai', 'x', self.entry)
        self.assertEqual(self.path.read_text(), '{broken')

    def test_invalid_record(self):
        with self.assertRaises(ValueError):
            library.save(self.path, 'bonsai', '  ', self.entry)
        with self.assertRaises(ValueError):
            library.save(self.path, 'bonsai', 'x', {**self.entry, 'base': 'bad'})
        self.assertFalse(self.path.exists())

    def test_busy_lock_fails_without_writing(self):
        fd = os.open(str(self.path) + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                library.save(self.path, 'bonsai', 'x', self.entry)
            self.assertFalse(self.path.exists())
        finally:
            os.close(fd)

    def test_rejects_unknown_schema(self):
        self.path.write_text(json.dumps({'version': 2, 'records': []}))
        with self.assertRaises(ValueError):
            library.list_records(self.path, 'bonsai')


if __name__ == '__main__':
    unittest.main()

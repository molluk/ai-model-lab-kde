import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

from ui_monitor import collect_full_log, read_log_tail, FULL_LOG_LIMIT, FULL_LOG_CHUNK


class FullLogTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'model.log'
        self.resolver = Mock(return_value=self.path)
        modules = patch.dict(sys.modules, {'multi': SimpleNamespace(log_path=self.resolver)})
        modules.start()
        self.addCleanup(modules.stop)

    def test_large_initial_file_is_chunked_and_bounded(self):
        self.path.write_bytes(b'a' * (FULL_LOG_LIMIT + 100))
        result = collect_full_log('m', {}, None, None)
        tail = result['tail']
        self.assertEqual(tail['start'], 100)
        self.assertEqual(len(tail['text']), FULL_LOG_CHUNK)
        self.assertEqual(tail['remaining'], FULL_LOG_LIMIT - FULL_LOG_CHUNK)
        second = collect_full_log('m', {}, result['path'], tail['cursor'])
        self.assertFalse(second['tail']['reset'])
        self.resolver.assert_called_once_with('m', state={})

    def test_append_does_not_reload_existing_text(self):
        self.path.write_bytes(b'first')
        first = collect_full_log('m', None, None, None)
        with self.path.open('ab') as stream:
            stream.write(b'second')
        second = collect_full_log('m', None, first['path'], first['tail']['cursor'])
        self.assertEqual(second['tail']['text'], 'second')
        self.assertEqual(second['tail']['remaining'], 0)
        self.assertFalse(second['tail']['reset'])

    def test_missing_file_can_be_retried(self):
        self.assertIsNone(collect_full_log('m', {}, None, None)['tail'])
        self.path.write_bytes(b'created')
        self.assertEqual(collect_full_log('m', {}, None, None)['tail']['text'], 'created')

    def test_rotation_resets_view(self):
        self.path.write_bytes(b'old')
        first = collect_full_log('m', {}, None, None)
        self.path.rename(self.path.with_suffix('.old'))
        self.path.write_bytes(b'new')
        second = collect_full_log('m', {}, first['path'], first['tail']['cursor'])
        self.assertTrue(second['tail']['reset'])
        self.assertEqual(second['tail']['text'], 'new')

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'POSIX FIFO required')
    def test_fifo_is_rejected_without_waiting_for_writer(self):
        os.mkfifo(self.path)
        with self.assertRaisesRegex(OSError, 'not a regular file'):
            read_log_tail(self.path)


if __name__ == '__main__':
    unittest.main()

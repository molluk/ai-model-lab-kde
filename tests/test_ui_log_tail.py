import tempfile
import unittest
from pathlib import Path

from ui_monitor import read_log_tail


class LogTailTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'model.log'

    def test_incremental_append_and_empty_poll(self):
        self.path.write_bytes(b'first\n')
        first = read_log_tail(self.path)
        self.assertTrue(first['reset'])
        self.assertEqual(first['text'], 'first\n')
        with self.path.open('ab') as stream:
            stream.write(b'second\n')
        second = read_log_tail(self.path, first['cursor'])
        self.assertFalse(second['reset'])
        self.assertEqual(second['text'], 'second\n')
        self.assertEqual(read_log_tail(self.path, second['cursor'])['text'], '')

    def test_utf8_split_across_chunks(self):
        self.path.write_bytes('Я🙂'.encode())
        cursor, chunks = None, []
        for _ in range(6):
            result = read_log_tail(self.path, cursor, chunk_bytes=1)
            cursor = result['cursor']
            chunks.append(result['text'])
        self.assertEqual(''.join(chunks), 'Я🙂')

    def test_rotation_same_path_and_truncation(self):
        self.path.write_bytes(b'old log content')
        first = read_log_tail(self.path)
        self.path.rename(self.path.with_suffix('.old'))
        self.path.write_bytes(b'new log content')
        second = read_log_tail(self.path, first['cursor'])
        self.assertTrue(second['reset'])
        self.assertEqual(second['text'], 'new log content')
        self.path.write_bytes(b'x')
        third = read_log_tail(self.path, second['cursor'])
        self.assertTrue(third['reset'])
        self.assertEqual(third['text'], 'x')

    def test_initial_tail_and_backlog_are_bounded(self):
        self.path.write_bytes(b'a' * 100 + b'1234567890')
        first = read_log_tail(self.path, initial_bytes=10, chunk_bytes=4)
        self.assertEqual(first['text'], '1234')
        with self.path.open('ab') as stream:
            stream.write(b'b' * 100 + b'abcdefghij')
        second = read_log_tail(self.path, first['cursor'], initial_bytes=10,
                               chunk_bytes=4, max_backlog=20)
        self.assertTrue(second['reset'])
        self.assertEqual(second['text'], 'abcd')

    def test_file_switch_resets_cursor(self):
        self.path.write_bytes(b'one')
        first = read_log_tail(self.path)
        other = self.path.with_name('other.log')
        other.write_bytes(b'two')
        result = read_log_tail(other, first['cursor'])
        self.assertTrue(result['reset'])
        self.assertEqual(result['text'], 'two')


if __name__ == '__main__':
    unittest.main()

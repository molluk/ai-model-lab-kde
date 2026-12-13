import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from model_details import collect_model_details, ModelDetailsCache
from ui_monitor import CachedSnapshotPoller


class ModelDetailsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.backend = dict(kind='llama', name='Llama', id='llama', server_bin='/bin/llama')
        self.resolve = Mock(return_value=self.backend)
        self.legacy = Mock(return_value=self.root / 'legacy.json')
        self.native = Mock(return_value=self.root / 'model.strata')
        self.launch = Mock(return_value={'kv': 'q8'})
        modules = patch.dict(sys.modules, {
            'core': SimpleNamespace(model_root=lambda: self.root),
            'backend_manager': SimpleNamespace(resolve=self.resolve, strata_config=self.legacy,
                strata_model_path=self.native, strata_launch_settings=self.launch),
        })
        modules.start()
        self.addCleanup(modules.stop)

    def test_existing_and_missing_gguf(self):
        path = self.root / 'model.gguf'
        path.touch()
        profile = {'id': 'm', 'path': 'model.gguf'}
        result = collect_model_details(profile)
        self.assertEqual(result['path'], str(path))
        self.assertEqual(result['presence'], '✓ GGUF найден')
        path.unlink()
        self.assertEqual(collect_model_details(profile)['presence'], '⚠ Проверить GGUF')

    def test_match_only_does_not_search_files(self):
        result = collect_model_details({'id': 'm', 'match': 'some-pattern'})
        self.assertEqual(result['path'], 'some-pattern')
        self.assertEqual(result['presence'], 'Путь проверяется при запуске')
        self.native.assert_not_called()

    def test_native_strata_launch_metadata(self):
        self.backend['kind'] = 'strata-cli'
        profile = {'id': 'm', 'path': 'model.strata', 'strata_launch': {'kv': 'q8'}}
        result = collect_model_details(profile)
        self.assertEqual(result['path'], str(self.root / 'model.strata'))
        self.assertEqual(result['launch'], {'kv': 'q8'})
        self.launch.assert_called_once_with(profile)

    def test_missing_strata_path_keeps_backend_identity(self):
        self.backend['kind'] = 'strata-cli'
        self.native.side_effect = FileNotFoundError('missing')
        result = collect_model_details({'id': 'm'})
        self.assertEqual(result['backend']['kind'], 'strata-cli')
        self.assertEqual(result['path'], 'missing')
        self.assertIsNone(result['backend_error'])

    def test_legacy_strata_config(self):
        self.backend['kind'] = 'strata'
        result = collect_model_details({'id': 'm'})
        self.assertEqual(result['presence'], 'Legacy STRATA config: OK')
        self.legacy.assert_called_once_with({'id': 'm'})

    def test_invalid_backend_is_visible(self):
        self.resolve.side_effect = ValueError('unknown backend')
        result = collect_model_details({'id': 'm'})
        self.assertEqual(result['backend_error'], 'unknown backend')
        self.assertIsNone(result['backend'])


class ModelDetailsCacheTests(unittest.TestCase):
    def setUp(self):
        self.poller = Mock()
        self.poller.take.return_value = None
        self.cache = ModelDetailsCache(self.poller)

    def test_selection_invalidates_and_clears_previous_data(self):
        self.cache.select('a', {'id': 'a'})
        self.poller.take.return_value = {'data': {'path': 'a'}, 'error': None}
        self.assertTrue(self.cache.poll())
        self.cache.select('b', {'id': 'b'})
        self.assertIsNone(self.cache.data)
        self.assertEqual(self.poller.invalidate.call_count, 2)
        self.poller.take.return_value = None
        self.assertFalse(self.cache.poll())
        self.poller.request.assert_called_with({'id': 'b'})

    def test_same_key_keeps_cached_result(self):
        self.cache.select('a', {'id': 'a'})
        self.poller.take.return_value = {'data': {'path': 'a'}, 'error': None}
        self.cache.poll()
        self.cache.select('a', {'id': 'a'})
        self.poller.invalidate.assert_called_once_with()
        self.assertEqual(self.cache.data, {'path': 'a'})

    def test_error_and_deselection(self):
        self.cache.select('a', {'id': 'a'})
        self.poller.take.return_value = {'data': None, 'error': 'disk'}
        self.assertTrue(self.cache.poll())
        self.assertEqual(self.cache.error, 'disk')
        self.cache.select(None, None)
        self.assertIsNone(self.cache.error)
        self.poller.request.reset_mock()
        self.assertFalse(self.cache.poll())
        self.poller.request.assert_not_called()
        self.cache.close()
        self.poller.close.assert_called_once_with()


class ModelDetailsThreadTests(unittest.TestCase):
    def test_pending_old_selection_is_discarded_and_latest_is_requested(self):
        entered, release = threading.Event(), threading.Event()

        def collect(profile):
            if profile['id'] == 'a':
                entered.set()
                if not release.wait(2):
                    raise RuntimeError('test worker timeout')
            return {'path': profile['id']}

        cache = ModelDetailsCache(CachedSnapshotPoller(collect, interval=15))
        self.addCleanup(cache.close)
        self.addCleanup(release.set)
        cache.select('a', {'id': 'a'})
        self.assertTrue(entered.wait(1))
        cache.select('b', {'id': 'b'})
        release.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and cache.data is None:
            cache.poll()
            if cache.data is None:
                time.sleep(.005)
        self.assertEqual(cache.data, {'path': 'b'})
        self.assertIsNone(cache.error)


if __name__ == '__main__':
    unittest.main()

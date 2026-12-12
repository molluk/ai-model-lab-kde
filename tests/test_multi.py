"""Multi-instance safety tests with two real local mock HTTP servers, no GPUs required."""
from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import multi
import core
import backend_manager

FAKE_SERVER = r'''import argparse,json,os
from http.server import HTTPServer,BaseHTTPRequestHandler
p=argparse.ArgumentParser()
p.add_argument('--port',type=int,required=True)
p.add_argument('--alias',required=True)
a=p.parse_args()
class H(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        body=json.dumps({'status':'ok'} if self.path=='/health' else {'model_alias':a.alias,'visible_gpu':os.environ.get('CUDA_VISIBLE_DEVICES'),'device_order':os.environ.get('CUDA_DEVICE_ORDER'),'library_path':os.environ.get('LD_LIBRARY_PATH'),'preload':os.environ.get('LD_PRELOAD')})
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.end_headers()
        self.wfile.write(body.encode())
HTTPServer(('127.0.0.1',a.port),H).serve_forever()
'''

class TestMulti(unittest.TestCase):
    def test_late_health_cannot_resurrect_stopped_instance(self):
        from contextlib import ExitStack
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            root = Path(td)
            stack.enter_context(mock.patch.object(multi, 'INSTANCES', root))
            stack.enter_context(mock.patch.object(core, 'prepare'))
            old = multi.record('one', state='starting', pid=123, ticks=42,
                               backend_kind='llama', backend_id='upstream', started_at='old')
            self.assertTrue(multi.record_if_current('one', old, state='stopped'))
            self.assertFalse(multi.record_if_current(
                'one', old, require_states=('starting',), state='running'))
            self.assertEqual(multi.metadata('one')['state'], 'stopped')
            new = multi.record('one', state='starting', pid=124, ticks=43)
            self.assertFalse(multi.record_if_current('one', old, state='stopped'))
            self.assertEqual(multi.metadata('one'), new)

    def test_atomic_json_concurrent_writers_and_failed_serialization(self):
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'):
            path = Path(td) / 'runtime.json'
            values = [{'index': i, 'payload': str(i) * 10000} for i in range(12)]
            with ThreadPoolExecutor(max_workers=6) as pool:
                list(pool.map(lambda value: core.atomic_json(path, value), values))
            saved = json.loads(path.read_text())
            self.assertIn(saved, values)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(TypeError):
                core.atomic_json(path, {'bad': object()})
            self.assertEqual(json.loads(path.read_text()), saved)
            self.assertEqual(list(Path(td).iterdir()), [path])

    def test_regular_stop_rejects_replaced_lease(self):
        from contextlib import ExitStack
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            stack.enter_context(mock.patch.object(multi, 'INSTANCES', Path(td)))
            stack.enter_context(mock.patch.object(core, 'prepare'))
            old = multi.record('one', pid=123, ticks=42, state='running',
                               backend_id='upstream', backend_kind='llama', started_at='old')
            multi.record('one', pid=124, ticks=43, started_at='new')
            stack.enter_context(mock.patch.object(multi, 'inspect',
                                return_value={**old, 'managed': True, 'alive': True}))
            stack.enter_context(mock.patch.object(multi.os, 'pidfd_open', return_value=99))
            close = stack.enter_context(mock.patch.object(multi.os, 'close'))
            send = stack.enter_context(mock.patch.object(multi.signal, 'pidfd_send_signal'))
            with self.assertRaisesRegex(RuntimeError, 'identity changed'):
                multi.stop('one')
            send.assert_not_called()
            close.assert_called_once_with(99)
            self.assertEqual(multi.metadata('one')['pid'], 124)

    def test_stopped_profile_uses_edited_port_not_stale_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            aliases = {'a': {'id': 'a', 'port': 8089, 'gpu': '', 'context': 32768}}
            with mock.patch.object(multi, 'INSTANCES', Path(td)), \
                 mock.patch.object(multi, 'profile_by_id', side_effect=lambda name: aliases.get(name)), \
                 mock.patch.object(multi, 'owned', return_value=False), \
                 mock.patch.object(core, 'verified', return_value=None), \
                 mock.patch.object(core, 'port_open', return_value=False):
                multi.INSTANCES.mkdir(exist_ok=True)
                (multi.INSTANCES/'a.json').write_text(json.dumps({'alias':'a', 'port':8080, 'state':'stopped'}))
                self.assertEqual(multi.inspect('a')['port'], 8089)

    def test_profile_defaults_and_unique_alias(self):
        self.assertEqual(multi.port_of({'port':8081}),8081)
        self.assertEqual(multi.gpu_of({'gpu':'1'}),'1')
        self.assertEqual(multi.gpu_of({'gpu':'GPU-aaaa-bbbb-cccc'}),'GPU-aaaa-bbbb-cccc')
        with self.assertRaises(ValueError):multi.validate_alias('../bad')
        with self.assertRaises(ValueError):multi.port_of({'port':80})
        with self.assertRaises(ValueError):multi.gpu_of({'gpu':'1; rm -rf /'})

    def test_two_servers_are_independent_and_identity_protected(self):
        import socket
        def free_port():
            with socket.socket() as s:
                s.bind(('127.0.0.1',0))
                return s.getsockname()[1]
        a,b=free_port(),free_port()
        while a==b:b=free_port()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'llama-server').write_text(FAKE_SERVER)
            (root/'llama-server').chmod(0o700)
            profiles=[{'id':'one','port':a,'gpu':'0','context':8192,'name':'One','backend':'upstream'},
                      {'id':'two','port':b,'gpu':'GPU-12345678-aaaa-bbbb-cccc-111111111111','context':8192,'name':'Two','backend':'prism'},
                      {'id':'three','port':a,'gpu':'1','context':8192,'name':'Same-port','backend':'prism'}]
            def server_command(profile, backend=None):
                return [sys.executable,str(root/'llama-server'),'--port',str(profile['port']),'--alias',profile['id']]
            def resolve_backend(profile=None, backend_id=None):
                selected = backend_id or (profile or {}).get('backend') or 'upstream'
                return {'id':selected, 'name':selected.title(), 'server_bin':str(root/'llama-server'),
                        'library_dirs':[], 'env':{}}
            with mock.patch.dict(os.environ, {'LD_LIBRARY_PATH':'/foreign/prism/lib', 'LD_PRELOAD':'/foreign/preload.so'}),\
                 mock.patch.object(multi,'INSTANCES',root/'data'/'instances'),\
                 mock.patch.object(core,'DATA',root/'data'),\
                 mock.patch.object(core,'LOGS',root/'data'/'logs'),\
                 mock.patch.object(core,'REPORTS',root/'data'/'reports'),\
                 mock.patch.object(multi,'profile_by_id',side_effect=lambda alias:next((x for x in profiles if x['id']==alias),None)),\
                 mock.patch.object(core,'server_command',side_effect=server_command),\
                 mock.patch.object(backend_manager,'resolve',side_effect=resolve_backend),\
                 mock.patch.object(core,'verified',return_value=None),\
                 mock.patch.object(multi,'gpu_inventory',return_value=[{'index':0,'name':'Mock RTX','uuid':'GPU-12345678-aaaa-bbbb-cccc-000000000000','memory':'22 GiB'}, {'index':1,'name':'Mock RTX','uuid':'GPU-12345678-aaaa-bbbb-cccc-111111111111','memory':'22 GiB'}]):
                try:
                    x=multi.launch('one')
                    y=multi.launch('two')
                    self.assertIn('работает',x)
                    self.assertIn('работает',y)
                    self.assertTrue(multi.inspect('one')['managed'])
                    self.assertTrue(multi.inspect('two')['managed'])
                    self.assertEqual(multi.metadata('one')['backend_id'], 'upstream')
                    self.assertEqual(multi.metadata('two')['backend_id'], 'prism')
                    self.assertEqual(multi.inspect('two')['backend_name'], 'Prism')
                    self.assertEqual(multi.inspect('three')['state'],'port_conflict')
                    with self.assertRaises(RuntimeError):multi.launch('three')
                    # Cannot launch an alias twice.
                    with self.assertRaises(RuntimeError):multi.launch('one')
                    one=multi.metadata('one').copy()
                    self.assertEqual(one['gpu'],'0')
                    self.assertEqual(multi.metadata('two')['gpu'],'GPU-12345678-aaaa-bbbb-cccc-111111111111')
                    self.assertEqual(core.json_api(f'http://127.0.0.1:{a}/props')['visible_gpu'],'0')
                    self.assertEqual(core.json_api(f'http://127.0.0.1:{b}/props')['visible_gpu'],'GPU-12345678-aaaa-bbbb-cccc-111111111111')
                    self.assertEqual(core.json_api(f'http://127.0.0.1:{b}/props')['device_order'],'PCI_BUS_ID')
                    self.assertEqual(core.json_api(f'http://127.0.0.1:{a}/props')['library_path'], str(root))
                    self.assertEqual(core.json_api(f'http://127.0.0.1:{b}/props')['library_path'], str(root))
                    self.assertIsNone(core.json_api(f'http://127.0.0.1:{a}/props')['preload'])
                    self.assertIsNone(core.json_api(f'http://127.0.0.1:{b}/props')['preload'])
                    # A forged PID start tick must never allow stopping another service.
                    wrong=dict(one,ticks=0)
                    self.assertFalse(multi.owned(wrong))
                    multi.stop('one')
                    self.assertFalse(multi.inspect('one')['alive'])
                    self.assertTrue(multi.inspect('two')['alive'])
                finally:
                    multi.stop('one')
                    multi.stop('two')



class TestStrataCliRuntime(unittest.TestCase):
    def test_runtime_profile_is_started_owned_and_stopped_by_exact_identity(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = root / "data"
            logs = data / "logs"
            logs.mkdir(parents=True)
            instances = data / "instances"
            model = root / "Qwen4-35B-A3B-Ultra.strata"
            model.write_text("mock", encoding="utf-8")
            profile = {
                "id": "ultra", "name": "Qwen4-35B-A3B Ultra",
                "path": str(model), "match": "", "context": 32768, "port": 8098,
                "gpu": "", "backend": "strata-cli", "strata_profile": "",
            }
            backend = {
                "id": "strata-cli", "name": "STRATA CLI", "kind": "strata-cli",
                "server_bin": "/tmp/strata", "library_dirs": [], "env": {},
            }
            owner = "a" * 32
            instance = "b" * 32
            stopped = {"ok": True, "profile": "launch-ultra-32k", "state": "stopped"}
            ready = {
                "ok": True, "profile": "launch-ultra-32k", "state": "ready",
                "owner_id": owner, "instance_id": instance, "host_pid": 4321,
            }
            with mock.patch.object(multi, "INSTANCES", instances), \
                 mock.patch.object(core, "DATA", data), \
                 mock.patch.object(core, "LOGS", logs), \
                 mock.patch.object(core, "prepare", return_value=None), \
                 mock.patch.object(multi, "profile_by_id", return_value=profile), \
                 mock.patch.object(backend_manager, "resolve", return_value=backend), \
                 mock.patch.object(backend_manager, "strata_cli_profile_for_model", return_value="launch-ultra-32k"), \
                 mock.patch.object(backend_manager, "strata_cli_runtime_status", side_effect=[stopped, ready, ready]), \
                 mock.patch.object(backend_manager, "strata_cli_runtime_start", return_value=(ready, '{"ok":true}', 0)) as start, \
                 mock.patch.object(backend_manager, "strata_cli_runtime_stop", return_value=(
                     {"ok": True, "profile": "launch-ultra-32k", "state": "stopped"}, '{"ok":true}', 0
                 )) as stop, \
                 mock.patch.object(core, "verified", return_value=None), \
                 mock.patch.object(core, "port_open", return_value=False):
                message = multi.launch("ultra")
                self.assertIn("STRATA ready", message)
                start.assert_called_once()
                self.assertEqual(start.call_args.kwargs["owner_pid"], os.getpid())
                state = multi.inspect("ultra")
                self.assertEqual(state["state"], "running")
                self.assertTrue(state["managed"])
                self.assertTrue(state["alive"])
                self.assertEqual(state["owner_id"], owner)
                result = multi.stop("ultra")
                self.assertIn("остановлен", result)
                stop.assert_called_once()
                self.assertEqual(stop.call_args.kwargs["owner_id"], owner)
                self.assertEqual(stop.call_args.kwargs["instance_id"], instance)
                self.assertEqual(multi.metadata("ultra")["state"], "stopped")

    def test_busy_external_port_is_never_taken_over_by_strata_cli(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            model = root / "Ultra.strata"
            model.write_text("mock", encoding="utf-8")
            profile = {
                "id": "ultra", "name": "Ultra", "path": str(model),
                "context": 32768, "port": 8098, "gpu": "", "backend": "strata-cli",
            }
            backend = {
                "id": "strata-cli", "name": "STRATA CLI", "kind": "strata-cli",
                "server_bin": "/tmp/strata", "library_dirs": [], "env": {},
            }
            with mock.patch.object(multi, "profile_by_id", return_value=profile), \
                 mock.patch.object(backend_manager, "resolve", return_value=backend), \
                 mock.patch.object(core, "verified", return_value=None), \
                 mock.patch.object(core, "port_open", return_value=True), \
                 mock.patch.object(backend_manager, "strata_cli_profile_for_model") as discover, \
                 mock.patch.object(backend_manager, "strata_cli_runtime_start") as start:
                with self.assertRaisesRegex(RuntimeError, "Порт 8098 уже занят"):
                    multi.launch("ultra")
                discover.assert_not_called()
                start.assert_not_called()


class TestGpuAffinity(unittest.TestCase):
    def test_gpu_inventory_and_uuid_validation(self):
        output = ('0, NVIDIA GeForce RTX 2080 Ti, GPU-12345678-aaaa-bbbb-cccc-000000000000, 22528 MiB\n'
                  '1, NVIDIA GeForce RTX 2080 Ti, GPU-12345678-aaaa-bbbb-cccc-111111111111, 22528 MiB\n')
        result = mock.Mock(returncode=0, stdout=output)
        with mock.patch.object(multi.subprocess, 'run', return_value=result):
            cards = multi.gpu_inventory()
        self.assertEqual(len(cards), 2)
        self.assertNotEqual(cards[0]['uuid'], cards[1]['uuid'])
        with mock.patch.object(multi, 'gpu_inventory', return_value=cards):
            multi.verify_gpu_selection(cards[1]['uuid'])
            multi.verify_gpu_selection('1')
            with self.assertRaises(RuntimeError):
                multi.verify_gpu_selection('GPU-aaaa-bbbb-cccc-dddd')
            with self.assertRaises(RuntimeError):
                multi.verify_gpu_selection('2')
        with mock.patch.object(multi, 'gpu_inventory', return_value=[]):
            with self.assertRaises(RuntimeError):
                multi.verify_gpu_selection('0')

    def test_unassigned_gpu_is_allowed_without_nvidia_smi(self):
        with mock.patch.object(multi, 'gpu_inventory', side_effect=AssertionError('must not query')):
            self.assertIsNone(multi.verify_gpu_selection(''))

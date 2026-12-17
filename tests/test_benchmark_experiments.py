import unittest
from unittest.mock import Mock
from types import SimpleNamespace
import benchmark_experiments as ex


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.base = {'id': 'bonsai', 'context': 65536, 'batch': 1024,
                     'ubatch': 256, 'extra_args': ['--spec-type', 'draft-mtp'],
                     'sampling': {'temp': .7}}

    def test_inherited_and_blank_fields(self):
        self.assertEqual(ex.parse_fields(self.base, {'context': '65536', 'ngl': ''}), {})
        self.assertEqual(ex.display(None), '')
        self.assertEqual(ex.parse_fields(self.base, {'ngl': '0', 'no_kv_offload': 'false'}),
                         {'ngl': 0, 'no_kv_offload': False})

    def test_candidate_does_not_mutate_base(self):
        updated = ex.apply(self.base, {'context': 32768})
        updated['sampling']['temp'] = 1
        self.assertEqual(self.base['context'], 65536)
        self.assertEqual(self.base['sampling']['temp'], .7)
        self.assertEqual(updated['extra_args'], self.base['extra_args'])

    def test_validate_ranges_types_and_keys(self):
        for changes in ({'context': 1024}, {'ngl': True}, {'port': 9000}, {'cache_type_k': 'bad'},
                        {'no_kv_offload': 'false'}, {'batch': 64}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                ex.apply(self.base, changes)

    def test_conflicting_extra_args(self):
        self.base['extra_args'] = '--batch-size=1024'
        with self.assertRaises(ValueError):
            ex.apply(self.base, {'batch': 512})

    def test_per_model_and_stale_base(self):
        other = {'id': 'other', 'context': 32768}
        entry = {'base': ex.fingerprint(self.base), 'changes': {'context': 32768}}
        profiles = ex.prepare([self.base, other], {'bonsai': entry})
        self.assertEqual(profiles[0]['context'], 32768)
        self.assertEqual(profiles[1], other)
        with self.assertRaises(ValueError):
            ex.prepare([dict(self.base, context=131072)], {'bonsai': entry})
        with self.assertRaises(ValueError):
            ex.prepare([other], {'bonsai': entry})

    def test_placement_validation_and_launch(self):
        a, b = 'GPU-0123456789abcdef', 'GPU-fedcba9876543210'
        fields = {'placement_gpus': a + ',' + b, 'placement_split_mode': 'layer',
                  'placement_tensor_split': '2,1'}
        candidate = ex.apply(self.base, ex.parse_fields(self.base, fields))
        self.assertFalse(ex.placement_requested(self.base))
        self.assertEqual(ex.placement_spec(candidate)['gpu_uuids'], [a, b])
        help_text = '--device --split-mode --tensor-split --list-devices --fit'
        run = Mock(side_effect=[SimpleNamespace(returncode=0, stdout=help_text, stderr=''),
                               SimpleNamespace(returncode=0, stdout='CUDA0: GPU A\\nCUDA1: GPU B'.replace('\\n', '\n'), stderr='')])
        env, args, spec = ex.placement_launch(candidate, {'kind': 'llama', 'server_bin': '/bin/llama'},
                                               {'CUDA_VISIBLE_DEVICES': '0'}, {a: {}, b: {}}, run=run)
        self.assertEqual(env['CUDA_VISIBLE_DEVICES'], a + ',' + b)
        self.assertEqual(args, ['--device', 'CUDA0,CUDA1', '--split-mode', 'layer',
                                '--tensor-split', '2,1', '--fit', 'off'])
        self.assertEqual(spec, ex.placement_spec(candidate))
        self.assertEqual(run.call_count, 2)

    def test_placement_invalid_and_conflicting_parameters(self):
        a, b = 'GPU-0123456789abcdef', 'GPU-fedcba9876543210'
        good = {'placement_gpus': a + ',' + b, 'placement_split_mode': 'row',
                'placement_tensor_split': '1,1'}
        for changes in ({'placement_gpus': a + ',' + b},
                        dict(good, placement_gpus=a + ',' + a),
                        dict(good, placement_tensor_split='0,1'),
                        dict(good, placement_tensor_split='1,1,1'),
                        dict(good, placement_split_mode='none'), dict(good, ngl=0)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                ex.apply(self.base, changes)
        with self.assertRaisesRegex(ValueError, 'extra_args'):
            ex.apply(dict(self.base, extra_args=['--device=CUDA0']), good)

    def test_placement_fails_closed_before_launch(self):
        a, b = 'GPU-0123456789abcdef', 'GPU-fedcba9876543210'
        candidate = ex.apply(self.base, {'placement_gpus': a + ',' + b,
                                        'placement_split_mode': 'row', 'placement_tensor_split': '1,1'})
        backend = {'kind': 'llama', 'server_bin': '/bin/llama'}
        run = Mock()
        with self.assertRaisesRegex(ValueError, 'UUID'):
            ex.placement_launch(candidate, backend, {}, {a: {}}, run=run)
        run.assert_not_called()
        run.return_value = SimpleNamespace(returncode=0,
            stdout='--device --split-mode --tensor-split --list-devices', stderr='')
        with self.assertRaisesRegex(ValueError, 'flags'):
            ex.placement_launch(candidate, backend, {}, {a: {}, b: {}}, run=run)
        run.reset_mock()
        run.side_effect = [SimpleNamespace(returncode=0,
            stdout='--device --split-mode --tensor-split --list-devices --main-gpu', stderr=''),
            SimpleNamespace(returncode=0, stdout='CUDA0: GPU A', stderr='')]
        with self.assertRaisesRegex(ValueError, 'two visible'):
            ex.placement_launch(candidate, backend, {}, {a: {}, b: {}}, run=run)

    def test_placement_picker_inventory_uses_uuid_and_fresh_memory(self):
        a, b = 'GPU-0123456789abcdef', 'GPU-fedcba9876543210'
        inventory = {a: {'index': 1, 'used_mib': 2000, 'total_mib': 22000},
                     b: {'index': 0, 'used_mib': 1000, 'total_mib': 12000}}
        rows = ex.placement_picker_rows(inventory, [{'uuid': a, 'name': '2080 Ti'}])
        self.assertEqual([r['uuid'] for r in rows], [b, a])
        self.assertEqual(rows[1]['free_mib'], 20000)
        self.assertEqual(rows[1]['name'], '2080 Ti')
        self.assertEqual(ex.placement_picker_rows(None), [])
        inventory[b]['index'] = 1
        self.assertEqual(ex.placement_picker_rows(inventory), [])

    def test_placement_picker_preserves_other_fields_and_reset_is_local(self):
        draft = {'base': ex.fingerprint(self.base), 'fields': ex.field_values(self.base)}
        draft['fields']['context'] = '32768'
        values = {'placement_gpus': 'GPU-0123456789abcdef,GPU-fedcba9876543210',
                  'placement_split_mode': 'layer', 'placement_tensor_split': '2,1'}
        updated = ex.placement_picker_draft(self.base, draft, values)
        self.assertEqual(updated['fields']['context'], '32768')
        self.assertEqual(draft['fields']['placement_gpus'], '')
        cleared = ex.placement_picker_draft(self.base, updated, {key: '' for key in values})
        self.assertEqual(ex.parse_fields(self.base, cleared['fields']), {'context': 32768})
        self.assertEqual(self.base['context'], 65536)

    def test_placement_picker_does_not_override_stale_or_guarded_draft(self):
        values = {key: '' for key in ex.PLACEMENT_FIELDS}
        for draft in ({'base': 'stale', 'fields': {}},
                      {'base': ex.fingerprint(self.base), 'fields': {}, 'selection_guard': {}}):
            with self.assertRaises(ValueError):
                ex.placement_picker_draft(self.base, draft, values)

    def test_bad_draft_text(self):
        for value in ('32K', '-1', '3.2', '1e5'):
            with self.assertRaises(ValueError):
                ex.parse_fields(self.base, {'context': value})


if __name__ == '__main__':
    unittest.main()

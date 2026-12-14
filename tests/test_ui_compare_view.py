import unittest
from ui_compare_view import metric_rows, quality_cell


class CompareViewTests(unittest.TestCase):
    def test_passed_counts(self):
        record = {'summary': {'suites': {'logs': {'passed': 2, 'total': 4}}}}
        self.assertEqual(quality_cell(record, 'logs', 'FAIL'), ('FAIL', '2/4'))
        self.assertEqual(quality_cell(record, 'logs', 'PASS'), ('PASS', None))

    def test_missing_and_unfinished_not_zero(self):
        self.assertEqual(quality_cell({}, 'logs', None), ('—', None))
        self.assertEqual(quality_cell({'summary': {'suites': {'logs': {'passed': 0, 'total': 4}}}},
                                      'logs', 'TIMEOUT'), ('TIMEOUT', None))

    def test_unknown_metric_no_delta(self):
        rows = {r[0]: r[1:] for r in metric_rows({'generation_tps': 0}, {})}
        self.assertEqual(rows['Генерация, tok/s'], ('0.00', '—', '—'))

    def test_vram_in_gib(self):
        rows = {r[0]: r[1:] for r in metric_rows({'vram_peak_mib': 1024}, {'vram_peak_mib': 2048})}
        self.assertEqual(rows['Пиковая VRAM, GiB'], ('1.00', '2.00', '+1.00'))

    def test_context_is_not_inferred(self):
        rows = {r[0]: r[1:] for r in metric_rows({'configured_context': 65536}, {'configured_context': 32768})}
        self.assertEqual(rows['Настроенный контекст, токенов'], ('65536', '32768', '-32768'))
        self.assertEqual(rows['Проверенный контекст, токенов'], ('—', '—', '—'))

    def test_mtp_percentage_points(self):
        rows = {r[0]: r[1:] for r in metric_rows({'mtp_acceptance_rate': .5}, {'mtp_acceptance_rate': .75})}
        self.assertEqual(rows['MTP acceptance, %'], ('50.0', '75.0', '+25.0'))

    def test_invalid_numbers(self):
        rows = {r[0]: r[1:] for r in metric_rows({'mtp_acceptance_rate': 1.5, 'generation_tps': True},
                                                   {'mtp_acceptance_rate': float('nan'), 'generation_tps': -1})}
        self.assertEqual(rows['MTP acceptance, %'], ('—', '—', '—'))
        self.assertEqual(rows['Генерация, tok/s'], ('—', '—', '—'))


if __name__ == '__main__':
    unittest.main()

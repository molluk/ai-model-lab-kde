import unittest
from ui_team_view import project


def resolve(snapshot, record):
    name = record['roles'][0]
    role = next((r for r in snapshot['catalog'] if r['key'] == name), None)
    return {'roles': [role] if role and not role.get('hidden') else [],
            'hidden': [name] if role and role.get('hidden') else [],
            'missing': [name] if role is None else []}


def fixture():
    return {'teams': [{'name': 'Studio', 'roles': ['dev', 'hr', 'dev', 'gone', 'hidden']}],
            'catalog': [{'key': 'dev', 'name': {'ru': 'Разработчик', 'en': 'Developer'},
                         'model': 'local', 'skills': ['code', 'review'], 'instructions': 'private'},
                        {'key': 'hr', 'name': {'ru': 'HR'}, 'skills': []},
                        {'key': 'hidden', 'name': {'ru': 'Hidden'}, 'hidden': True}]}


class TeamViewTests(unittest.TestCase):
    def test_order_duplicates_and_missing(self):
        rows = project(fixture(), {'library': []}, resolve)['teams'][0]['members']
        self.assertEqual([r['name'] for r in rows], ['Разработчик', 'HR', 'Разработчик', 'gone', 'hidden'])
        self.assertEqual([r['status'] for r in rows], ['configured', 'configured', 'configured', 'missing', 'hidden'])

    def test_model_inheritance_and_localization(self):
        rows = project(fixture(), None, resolve, 'en')['teams'][0]['members']
        self.assertEqual(rows[0]['name'], 'Developer')
        self.assertEqual(rows[0]['model'], 'local')
        self.assertIsNone(rows[1]['model'])
        self.assertNotIn('instructions', rows[0])

    def test_library_unknown_not_missing(self):
        result = project(fixture(), None, resolve)
        self.assertFalse(result['library_checked'])
        self.assertIsNone(result['teams'][0]['members'][0]['missing_skills'])

    def test_library_error_entry_is_unavailable(self):
        result = project(fixture(), {'library': [{'name': 'code'}, {'name': 'review', 'error': 'bad'}]}, resolve)
        self.assertTrue(result['library_checked'])
        self.assertEqual(result['teams'][0]['members'][0]['missing_skills'], ['review'])

    def test_empty_teams(self):
        self.assertEqual(project({'teams': [], 'catalog': []}, None, resolve)['teams'], [])

    def test_limit_rejects_instead_of_truncating(self):
        snapshot = fixture()
        snapshot['teams'] *= 201
        with self.assertRaises(ValueError):
            project(snapshot, None, resolve)


if __name__ == '__main__':
    unittest.main()

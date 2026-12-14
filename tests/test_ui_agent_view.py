import unittest
from ui_agent_view import GROUPS, tool_counts


class AgentViewTests(unittest.TestCase):
    def test_all_existing_grouped_actions_once(self):
        expected = {
            'open_team_builder', 'open_agent_catalog', 'open_agent_dashboard',
            'open_skill_manager', 'skill_capacity', 'open_resource_scheduler',
            'open_model_switch', 'sequential_agents', 'open_career_dashboard',
            'configure_career_sources', 'manage_pi_bridge',
        }
        actions = [handler for _, entries in GROUPS for _, handler in entries]
        self.assertEqual(set(actions), expected)
        self.assertEqual(len(actions), len(expected))

    def test_unknown_not_missing(self):
        self.assertEqual(tool_counts(['a', 'b', 'c'], {'a': True, 'b': False}), (1, 1, 1))

    def test_error_or_busy_invalidates_counts(self):
        self.assertEqual(tool_counts(['a', 'b'], {'a': True, 'b': False}, unavailable=True), (0, 0, 2))

    def test_invalid_values_and_extra_keys(self):
        self.assertEqual(tool_counts(['a', 'a', 'b'], {'a': 1, 'b': True, 'c': True}), (1, 0, 1))


if __name__ == '__main__':
    unittest.main()

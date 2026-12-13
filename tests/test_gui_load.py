import unittest

from gui_load import GuiLoadPlan


class GuiLoadTests(unittest.TestCase):
    def test_repeatable_read_only_sequence(self):
        plan = GuiLoadPlan(cycles=2)
        seen = []
        while plan.next_action is not None:
            action = plan.next_action
            seen.append(action)
            plan.complete(action)
        self.assertEqual(seen, list(GuiLoadPlan.ACTIONS) * 2)
        self.assertEqual(plan.summary()['completed'], 12)

    def test_skipped_selection_is_reported(self):
        plan = GuiLoadPlan(cycles=1)
        plan.complete('models')
        plan.complete('select', executed=False)
        self.assertEqual(plan.summary()['skipped'], {'select': 1})
        self.assertEqual(plan.summary()['executed'], {'models': 1})

    def test_out_of_order_and_extra_steps_rejected(self):
        plan = GuiLoadPlan(cycles=1)
        with self.assertRaises(ValueError):
            plan.complete('refresh')
        while plan.next_action:
            plan.complete(plan.next_action)
        with self.assertRaises(ValueError):
            plan.complete(None)

    def test_cycle_limits(self):
        for invalid in (0, -1, 121, 1.5):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                GuiLoadPlan(cycles=invalid)


if __name__ == '__main__':
    unittest.main()

import json
import unittest

import agent_benchmark as ab
import team_delivery_benchmark as d


def answer_for(expected):
    if "__patch__" in expected:
        f = expected["__patch__"]
        return json.dumps({"edits": [{"file": n, "old": f["before"][n], "new": text}
                                     for n, text in f["after"].items()]})
    return json.dumps(expected)


class DeliveryTests(unittest.TestCase):
    def simulate(self, fail_stage=None):
        calls = []
        def ask(stage, role, prompt, expected):
            answer = "{}" if stage == fail_stage else answer_for(expected)
            calls.append((stage, role, prompt, expected))
            return {"stage": stage, "answer": answer, "artifact": d.parse(answer), "score": ab.score(answer, expected)}
        return d.evaluate_case("seek-terminal", ask, "baseline-first"), calls

    def test_good_chain_and_independence(self):
        result, calls = self.simulate()
        self.assertTrue(result["team_exact"])
        self.assertTrue(result["baseline_exact"])
        self.assertFalse(result["human_accepted"])
        self.assertFalse(result["hr_called"])
        self.assertEqual([x[0] for x in calls], list(d.STAGES))
        review, test = calls[5], calls[6]
        self.assertIn("fun error() { locked = false }", review[2])
        self.assertIn("fun error() { locked = false }", test[2])
        self.assertNotIn("request-changes", test[2])
        self.assertNotIn("Return only JSON with exactly one key edits", review[2])
        self.assertNotIn("Return only JSON with exactly one key edits", test[2])

    def test_bad_route_blocks_chain(self):
        result, calls = self.simulate("routing")
        self.assertEqual([c[0] for c in calls], ["baseline", "routing"])
        self.assertFalse(result["team_exact"])
        self.assertIsNone(result["patch_exact"])

    def test_bad_patch_requires_negative_review(self):
        result, calls = self.simulate("implementation")
        self.assertFalse(result["team_exact"])
        self.assertEqual(calls[5][3], {"decision": "request-changes"})
        self.assertEqual(calls[6][3]["decision"], "fail-by-inspection")
        self.assertEqual(calls[7][3]["next"], "return-for-correction")

    def test_bad_research_blocks_gate(self):
        result, calls = self.simulate("research")
        self.assertFalse(result["team_exact"])
        self.assertEqual(calls[7][3]["next"], "return-for-correction")

    def test_oversized_handoff_is_not_forwarded(self):
        self.assertIsNone(d.parse(json.dumps({"text": "x" * 20000})))

    def test_missing_role_and_usage_unknown(self):
        with self.assertRaises(ValueError):
            d.required_profiles([])
        s = d.summary([{"stage": "baseline", "score": {"exact": True}, "elapsed_s": 1,
                        "prompt_tokens": None, "completion_tokens": 10}], [])
        self.assertIsNone(s["baseline"]["input_tokens"])
        self.assertEqual(s["baseline"]["output_tokens"], 10)

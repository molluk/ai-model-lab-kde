import unittest
import context_handoff as h
import skill_selector as ss


class SelectorTests(unittest.TestCase):
    def setUp(self):
        self.p = {"key": "developer", "skills": ["studio-media-playback", "studio-gradle-build",
                  "studio-tool-discipline", "studio-concurrency-lifecycle", "custom-note"]}
        self.card = dict(h.template(self.p), goal="Исправить перемотку VLC и блокировку потоков",
                         acceptance=["Seek releases lock"], skills=["custom-note"])
        self.lib = [{"name": n, "description": ""} for n in self.p["skills"]]
        self.lib.append({"name": "unassigned", "description": "seek VLC"})

    def test_bilingual_relevance_and_manual_guardrails(self):
        r = ss.recommend(self.p, self.card, self.lib)
        self.assertIn("studio-media-playback", r["selected"])
        self.assertIn("studio-concurrency-lifecycle", r["selected"])
        self.assertIn("studio-tool-discipline", r["selected"])
        self.assertIn("custom-note", r["selected"])
        self.assertNotIn("studio-gradle-build", r["selected"])
        self.assertNotIn("unassigned", r["selected"])
        self.assertIsNone(r["token_count"])

    def test_limit_is_optional_not_total(self):
        r = ss.recommend(self.p, self.card, self.lib, limit=0)
        self.assertEqual(set(r["selected"]), {"custom-note", "studio-tool-discipline"})

    def test_missing_guardrail_blocks_apply(self):
        lib = [x for x in self.lib if x["name"] != "studio-tool-discipline"]
        r = ss.recommend(self.p, self.card, lib)
        self.assertEqual(r["missing"], ["studio-tool-discipline"])
        with self.assertRaises(ValueError):
            ss.apply_selection(self.p, self.card, r, r["selected"])

    def test_no_silent_removal_or_unassigned_skill(self):
        r = ss.recommend(self.p, self.card, self.lib)
        for chosen in (["studio-media-playback"], r["selected"] + ["unassigned"]):
            with self.assertRaises(ValueError):
                ss.apply_selection(self.p, self.card, r, chosen)
        updated = ss.apply_selection(self.p, self.card, r, r["selected"])
        self.assertEqual(updated["goal"], self.card["goal"])
        self.assertEqual(updated["skills"], r["selected"])
        self.assertEqual(self.card["skills"], ["custom-note"])

    def test_unmatched_does_not_fill_quota(self):
        card = dict(self.card, goal="zzzz", acceptance=["yyyy"], evidence=[], skills=[])
        r = ss.recommend(self.p, card, self.lib)
        self.assertEqual(r["selected"], ["studio-tool-discipline"])

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import skill_manager as sm


class SkillManagerTests(unittest.TestCase):
    def snapshot(self):
        return {"entries": [{"name": "developer", "model": "ultra", "skills": ["keep", "audit"]},
                            {"name": "Custom Role", "description": "Custom", "skills": ["keep"]}],
                "catalog": [{"key": "developer", "builtin": True, "skills": ["keep", "audit"]},
                            {"key": "custom role", "builtin": False, "skills": ["keep"]},
                            {"key": "architect", "builtin": True, "skills": []}]}

    def test_roles_preserve_other_fields_and_skills(self):
        before = self.snapshot()
        result = sm.role_update(before, "audit", ["custom role", "architect"])
        self.assertEqual(result, [
            {"name": "developer", "model": "ultra", "skills": ["keep"]},
            {"name": "Custom Role", "description": "Custom", "skills": ["keep", "audit"]},
            {"name": "architect", "skills": ["audit"]},
        ])
        self.assertEqual(before, self.snapshot())
        with mock.patch.object(sm, "roles", return_value=before), mock.patch.object(sm, "request") as req:
            sm.assign_roles(before, "audit", ["architect"])
            self.assertEqual(req.call_args.args[:2], ("PUT", "/api/settings"))
            self.assertEqual(set(req.call_args.args[2]["settings"]), {"roles"})

    def test_stale_roles_refused(self):
        with mock.patch.object(sm, "roles", return_value={}), mock.patch.object(sm, "request") as req:
            with self.assertRaises(RuntimeError):
                sm.assign_roles(self.snapshot(), "audit", [])
            req.assert_not_called()

    def test_import_conflict_requires_explicit_replace(self):
        with mock.patch.object(sm, "request", side_effect=sm.HubError(409, {"exists": ["audit"]})) as req:
            self.assertEqual(sm.import_skill({"path": "/tmp/a"}), {"exists": ["audit"]})
            self.assertNotIn("replace", req.call_args.args[2])
        with mock.patch.object(sm, "request", return_value={"imported": []}) as req:
            sm.import_skill({"path": "/tmp/a"}, pick=["audit"], replace=True)
            self.assertEqual(req.call_args.args[2]["pick"], ["audit"])
            self.assertIs(req.call_args.args[2]["replace"], True)

    def test_names_and_git_urls(self):
        for name in ("../x", "a/b", "A", "x--y"):
            with self.assertRaises(ValueError):
                sm.skill_name(name)
        with self.assertRaises(ValueError):
            sm.import_body("git", "https://github.com.evil.org/x")
        self.assertEqual(sm.import_body("git", "https://github.com/org/repo"), {"git": "https://github.com/org/repo"})

    def test_markdown_export_no_overwrite_or_scripts(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            root = home / "library"
            source = root / "audit"
            source.mkdir(parents=True)
            (source / "SKILL.md").write_text("instruction")
            (source / ".dreamteam.json").write_text("{}")
            with mock.patch.object(sm.core, "HOME", home):
                target = Path(sm.export_markdown(root, "audit", "pi"))
                self.assertEqual((target / "SKILL.md").read_text(), "instruction")
                self.assertFalse((target / ".dreamteam.json").exists())
                with self.assertRaises(FileExistsError):
                    sm.export_markdown(root, "audit", "pi")
                (source / "run.py").write_text("print(1)")
                with self.assertRaises(ValueError):
                    sm.export_markdown(root, "audit", "opencode")
                (source / "run.py").unlink()
                (source / "link.md").symlink_to(target / "SKILL.md")
                with self.assertRaises(ValueError):
                    sm.source_dir(root, "audit")

    def test_curated_sources_are_unique_and_offline(self):
        with mock.patch.object(sm, "request") as req:
            sources = sm.curated_sources()
            req.assert_not_called()
        self.assertEqual(len(sources), 34)
        self.assertEqual(len({s["repo"] for s in sources}), len(sources))
        for s in sources:
            self.assertIn(s["priority"], ("S", "A", "B", "C"))
            self.assertEqual(sm.import_body("git", s["url"]), {"git": s["url"]})
        by_repo = {s["repo"]: s for s in sources}
        self.assertTrue(by_repo["pablitoarango/android-skills"]["importable"])
        for repo in ("paperclipai/paperclip", "morluto/rea", "elementalsouls/Claude-OSINT",
                     "darkrishabh/agent-skills-eval"):
            self.assertFalse(by_repo[repo]["importable"])
        sources[0]["repo"] = "changed"
        self.assertNotEqual(sm.curated_sources()[0]["repo"], "changed")

    def test_studio_bundle_has_only_markdown(self):
        import base64
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(sm.studio_bundle()["zip"]))) as z:
            self.assertEqual(set(z.namelist()), {n + "/SKILL.md" for n in sm.STUDIO_SKILLS})
            for n in sm.STUDIO_SKILLS:
                self.assertEqual(z.read(n + "/SKILL.md").decode(), sm.studio_skill_text(n))

    def test_career_memory_is_private_and_preserved(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(sm.core, "HOME", Path(td)):
            root = Path(sm.career_workspace())
            p = root / "career-memory.md"
            self.assertEqual(root.stat().st_mode & 0o777, 0o700)
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)
            p.write_text("my confirmed experience")
            self.assertEqual(sm.career_workspace(), str(root))
            self.assertEqual(p.read_text(), "my confirmed experience")

    def test_register_studio_roles_preserves_existing(self):
        snapshot = {"entries": [{"name": "HR / Career Agent", "description": "custom"}],
                    "catalog": [{"key": "hr / career agent"}]}
        with mock.patch.object(sm, "roles", return_value=snapshot), \
             mock.patch.object(sm, "show", side_effect=lambda n: {"skill_md": sm.studio_skill_text(n)}), \
             mock.patch.object(sm, "request") as req:
            report = sm.register_studio_roles()
            self.assertIn("HR / Career Agent", report["skipped"])
            entries = req.call_args.args[2]["settings"]["roles"]
            self.assertEqual(entries[0], snapshot["entries"][0])
            self.assertEqual(len(report["created"]), 5)
        with mock.patch.object(sm, "roles", return_value=snapshot), \
             mock.patch.object(sm, "show", return_value={"skill_md": "untrusted"}), \
             mock.patch.object(sm, "request") as req:
            with self.assertRaises(RuntimeError):
                sm.register_studio_roles()
            req.assert_not_called()

    def test_starter_import_skips_existing_and_reports_failures(self):
        sources = (("org/a", ("existing", "new")), ("org/b", ("fail",)), ("org/c", ("later",)))
        with mock.patch.object(sm, "STARTER_SOURCES", sources), \
             mock.patch.object(sm, "library", return_value={"library": [{"name": "existing"}]}), \
             mock.patch.object(sm, "import_skill", side_effect=[
                 {"imported": [{"name": "new"}]}, RuntimeError("failure"), {"imported": [{"name": "later"}]}
             ]) as importer:
            report = sm.starter_import()
            self.assertEqual([c.kwargs["pick"] for c in importer.call_args_list], [["new"], ["fail"], ["later"]])
            self.assertEqual(report[1]["error"], "failure")
            self.assertEqual(report[2]["result"]["imported"][0]["name"], "later")
            self.assertTrue(all("replace" not in c.kwargs for c in importer.call_args_list))

    def test_show_remove_use_local_api(self):
        with mock.patch.object(sm, "request", return_value={}) as req:
            sm.show("audit")
            req.assert_called_with("GET", "/api/skills/audit?from=library")
            sm.remove("audit")
            req.assert_called_with("DELETE", "/api/skills/audit?confirm=audit")


if __name__ == "__main__":
    unittest.main()

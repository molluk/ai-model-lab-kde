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

    def test_agent_bundle_roundtrip_and_no_runtime_secrets(self):
        snapshot = {"entries": [], "catalog": [
            {"key": "hr", "name": {"ru": "HR", "en": "HR"}, "description": {"ru": "Career", "en": "Career"},
             "instructions": "review experience", "skills": ["audit"], "model": "private-model",
             "api_key": "secret", "hidden": False}]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            skill = root / "audit"
            skill.mkdir()
            (skill / "SKILL.md").write_text("test")
            (skill / ".dreamteam.json").write_text("private metadata")
            bundle = sm.make_agent_bundle(snapshot, ["hr"], root=root)
            self.assertNotIn("private-model", json.dumps(bundle))
            self.assertNotIn("secret", json.dumps(bundle))
            self.assertEqual(set(bundle["skills"]["audit"]), {"SKILL.md"})
            path = root / "agents.json"
            sm.write_agent_bundle(path, bundle)
            self.assertEqual(sm.read_agent_bundle(path), bundle)
            with self.assertRaises(FileExistsError):
                sm.write_agent_bundle(path, bundle)
            bundle["skills"]["audit"]["../escape"] = "YQ=="
            with self.assertRaises(ValueError):
                sm.validate_agent_bundle(bundle)

    def test_agent_skill_assignment_preserves_role_and_model(self):
        snapshot = self.snapshot()
        with mock.patch.object(sm, "roles", return_value=snapshot), mock.patch.object(sm, "request") as req:
            sm.set_agent_skills(snapshot, "developer", ["new"])
            entries = req.call_args.args[2]["settings"]["roles"]
            self.assertEqual(entries[0], {"name": "developer", "model": "ultra", "skills": ["new"]})
            self.assertEqual(entries[1], snapshot["entries"][1])

    def test_agent_import_does_not_overwrite_and_requires_skills(self):
        snapshot = {"entries": [{"name": "HR", "description": "custom"}],
                    "catalog": [{"key": "hr", "name": {"ru": "HR", "en": "HR"}}]}
        bundle = {"format": sm.AGENT_FORMAT, "agents": [
            {"name": "HR", "description": "incoming", "skills": []},
            {"name": "New", "description": "new", "skills": ["audit"]}], "skills": {}}
        with mock.patch.object(sm, "roles", return_value=snapshot), \
             mock.patch.object(sm, "library", return_value={"library": []}), mock.patch.object(sm, "request") as req:
            with self.assertRaises(RuntimeError):
                sm.import_agent_bundle(bundle)
            req.assert_not_called()
        with mock.patch.object(sm, "roles", return_value=snapshot), \
             mock.patch.object(sm, "library", return_value={"library": [{"name": "audit"}]}), mock.patch.object(sm, "request") as req:
            report = sm.import_agent_bundle(bundle)
            self.assertEqual(report["skipped"], ["HR"])
            self.assertEqual(report["created"], ["New"])
            self.assertEqual(req.call_args.args[2]["settings"]["roles"][0], snapshot["entries"][0])

    def test_hr_upgrade_keeps_custom_configuration_and_is_idempotent(self):
        name = "studio-career-contribution"
        snapshot = {"entries": [{"name": "HR / Career Agent", "instructions": "custom",
                                 "skills": ["keep"], "model": "local"}], "catalog": []}
        with mock.patch.object(sm, "import_skill", return_value={}), \
             mock.patch.object(sm, "show", return_value={"skill_md": sm.studio_skill_text(name)}), \
             mock.patch.object(sm, "roles", return_value=snapshot), mock.patch.object(sm, "request") as req:
            sm.upgrade_hr()
            entry = req.call_args.args[2]["settings"]["roles"][0]
            self.assertTrue(entry["instructions"].startswith("custom"))
            self.assertIn(sm.HR_CONTRIBUTION_RULE, entry["instructions"])
            self.assertEqual(entry["model"], "local")
            self.assertEqual(entry["skills"], ["keep", name])
            snapshot["entries"] = [entry]
            req.reset_mock()
            sm.upgrade_hr()
            req.assert_not_called()

    def test_export_native_clients_without_model_or_overwrite(self):
        snapshot = {"entries": [], "catalog": [
            {"key": "hr", "name": {"ru": "HR", "en": "HR"}, "description": {"ru": "Career", "en": "Career"},
             "instructions": "review evidence", "skills": ["audit"], "model": "private-model"}]}
        with tempfile.TemporaryDirectory() as td, mock.patch.object(sm.core, "HOME", Path(td)), \
             mock.patch.dict(sm.os.environ, {"XDG_CONFIG_HOME": str(Path(td) / "config")}):
            root = Path(td) / "library"
            folder = root / "audit"
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text("audit")
            report = sm.export_agent_client(snapshot, "hr", root, "opencode", "studio-hr")
            text = Path(report["profile"]).read_text()
            self.assertIn("mode: subagent", text)
            self.assertIn("review evidence", text)
            self.assertNotIn("private-model", text)
            self.assertTrue((Path(td) / "config/opencode/skills/audit/SKILL.md").is_file())
            with self.assertRaises(FileExistsError):
                sm.export_agent_client(snapshot, "hr", root, "opencode", "studio-hr")
            pi = sm.export_agent_client(snapshot, "hr", root, "pi", "studio-hr")
            self.assertIn("$ARGUMENTS", Path(pi["profile"]).read_text())
            (folder / "script.py").write_text("print(1)")
            with self.assertRaises(ValueError):
                sm.export_agent_client(snapshot, "hr", root, "pi", "other")
            self.assertFalse((Path(td) / ".pi/agent/prompts/other.md").exists())

    def test_show_remove_use_local_api(self):
        with mock.patch.object(sm, "request", return_value={}) as req:
            sm.show("audit")
            req.assert_called_with("GET", "/api/skills/audit?from=library")
            sm.remove("audit")
            req.assert_called_with("DELETE", "/api/skills/audit?confirm=audit")


if __name__ == "__main__":
    unittest.main()

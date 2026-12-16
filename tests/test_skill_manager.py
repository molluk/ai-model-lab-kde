import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import skill_manager as sm


class SkillManagerTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patcher = mock.patch.object(sm.core, "HOME", Path(home.name))
        patcher.start()
        self.addCleanup(patcher.stop)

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

    def test_model_config_selection_skill_is_assigned_and_quality_first(self):
        skill = sm.studio_skill_text("studio-model-config-selection")
        self.assertIn("Quality is the hard gate", skill)
        self.assertIn("Never write models.json directly", skill)
        self.assertIn("EXP-09", skill)
        self.assertIn("studio-model-config-selection", sm.STUDIO_EXTRA_ASSIGNMENTS["Инженер производительности"])
        self.assertIn("studio-model-config-selection", sm.STUDIO_EXTRA_ASSIGNMENTS["Инженер ИИ"])
        self.assertIn("studio-model-config-selection", sm.BUILTIN_STUDIO_ASSIGNMENTS["tester"])
        self.assertIn("studio-model-config-selection", sm.BUILTIN_STUDIO_ASSIGNMENTS["researcher"])

    def test_studio_bundle_has_only_markdown(self):
        import base64
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(sm.studio_bundle()["zip"]))) as z:
            self.assertEqual(set(z.namelist()), {n + "/SKILL.md" for n in sm.STUDIO_SKILLS})
            for n in sm.STUDIO_SKILLS:
                self.assertEqual(z.read(n + "/SKILL.md").decode(), sm.studio_skill_text(n))

    def test_bundled_catalog_and_export_do_not_require_hub(self):
        import zipfile
        with tempfile.TemporaryDirectory() as td, mock.patch.object(sm, "request") as req:
            rows = sm.studio_catalog()
            self.assertEqual({row["name"] for row in rows}, set(sm.STUDIO_SKILLS))
            self.assertTrue(all(row["roles"] for row in rows))
            path = Path(td) / "skills.zip"
            self.assertEqual(sm.export_studio_zip(path)["skills"], len(rows))
            with zipfile.ZipFile(path) as archive:
                self.assertEqual(set(archive.namelist()), {n + "/SKILL.md" for n in sm.STUDIO_SKILLS})
            with self.assertRaises(FileExistsError):
                sm.export_studio_zip(path)
            req.assert_not_called()

    def test_studio_import_selects_missing_without_replacement(self):
        installed = next(iter(sm.STUDIO_SKILLS))
        with mock.patch.object(sm, "library", return_value={"library": [{"name": installed}]}), mock.patch.object(sm, "import_skill", return_value={"imported": []}) as imp:
            report = sm.install_studio_skills()
            self.assertEqual(report["existing"], [installed])
            self.assertEqual(set(imp.call_args.kwargs["pick"]), set(sm.STUDIO_SKILLS) - {installed})
            self.assertNotIn("replace", imp.call_args.kwargs)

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
            self.assertEqual(len(report["created"]), len(sm.STUDIO_ROLES) - 1)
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

    def team_fixture(self):
        return {"entries": [], "teams": [{"name": "Other", "roles": ["dev"]}],
                "catalog": [{"key": "dev", "builtin": True, "name": {"ru": "Разработчик", "en": "Dev"},
                             "description": {"ru": "Code", "en": "Code"}, "skills": ["audit"], "model": "local"},
                            {"key": "hr", "name": {"ru": "HR", "en": "HR"},
                             "description": {"ru": "Career", "en": "Career"}, "skills": ["career"]}]}

    def test_team_save_order_duplicates_and_stale_guard(self):
        snap = self.team_fixture()
        with mock.patch.object(sm, "team_snapshot", return_value=snap), mock.patch.object(sm, "request") as req:
            result = sm.save_team(snap, "New", ["Разработчик", "HR", "dev"])
            self.assertEqual(result["roles"], ["dev", "HR", "dev"])
            self.assertEqual(req.call_args.args[2]["settings"]["teams"][0], snap["teams"][0])
            self.assertEqual(set(req.call_args.args[2]["settings"]), {"teams"})
            with self.assertRaises(ValueError):
                sm.save_team(snap, "Other", ["dev"])
            with self.assertRaises(ValueError):
                sm.save_team(snap, "Missing", ["absent"])
            status = sm.team_status(snap, result, {"audit"})
            self.assertEqual(status["members"], 3)
            self.assertEqual(status["missing_skills"], ["career"])
            self.assertEqual(status["models"], {"local": 2, "default": 1})
        with mock.patch.object(sm, "team_snapshot", return_value={}), mock.patch.object(sm, "request") as req:
            with self.assertRaises(RuntimeError):
                sm.delete_team(snap, "Other")
            req.assert_not_called()

    def test_team_bundle_roundtrip_preserves_order(self):
        snap = self.team_fixture()
        record = {"name": "New", "roles": ["dev", "HR", "dev"]}
        data = sm.make_team_bundle(snap, record)
        self.assertEqual(data["team"], record)
        self.assertEqual(len(data["bundle"]["agents"]), 2)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "team.json"
            sm.write_team_bundle(p, data)
            self.assertEqual(sm.read_team_bundle(p), data)
            with self.assertRaises(FileExistsError):
                sm.write_team_bundle(p, data)
        data["team"]["roles"].append("missing")
        with self.assertRaises(ValueError):
            sm.validate_team_bundle(data)

    def test_team_import_conflict_has_no_side_effect(self):
        snap = self.team_fixture()
        data = sm.make_team_bundle(snap, snap["teams"][0])
        with mock.patch.object(sm, "team_snapshot", return_value=snap), mock.patch.object(sm, "import_agent_bundle") as importer:
            with self.assertRaises(ValueError):
                sm.import_team_bundle(data)
            importer.assert_not_called()

    def test_agent_memory_separate_preserved_and_hr_reuses_career(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(sm.core, "HOME", Path(td)):
            first = sm.agent_memory_workspace("developer")
            second = sm.agent_memory_workspace("reviewer")
            self.assertNotEqual(first["directory"], second["directory"])
            path = Path(first["directory"]) / first["file"]
            path.write_text("keep me")
            self.assertEqual(sm.agent_memory_workspace("Developer"), first)
            self.assertEqual(path.read_text(), "keep me")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(sm.agent_memory_workspace("HR / Career Agent")["directory"], sm.career_workspace())

    def test_reused_agent_skills_are_checked_for_team_import(self):
        snap = self.team_fixture()
        snap["entries"] = [{"name": "HR", "description": "Career", "skills": ["career"]}]
        data = sm.make_team_bundle(snap, {"name": "Career", "roles": ["HR"]})
        with mock.patch.object(sm, "roles", return_value=snap), \
             mock.patch.object(sm, "library", return_value={"library": []}), mock.patch.object(sm, "request") as req:
            with self.assertRaises(RuntimeError):
                sm.import_agent_bundle(data["bundle"], include_existing=True)
            req.assert_not_called()
        with mock.patch.object(sm, "roles", return_value=snap), \
             mock.patch.object(sm, "library", return_value={"library": [{"name": "career"}]}), mock.patch.object(sm, "request") as req:
            report = sm.import_agent_bundle(data["bundle"], include_existing=True)
            self.assertEqual(report["skipped"], ["HR"])
            req.assert_not_called()

    def test_team_launch_command_quotes_name(self):
        import shlex
        self.assertEqual(shlex.split(sm.team_launch_command("Studio O'Brien")),
                         ["dreamteam", "--team", "Studio O'Brien", "Описание задачи"])

    def test_history_backup_and_restore_preserves_other_roles(self):
        snap = self.snapshot()
        with mock.patch.object(sm, "roles", return_value=snap), mock.patch.object(sm, "request") as req:
            sm.set_agent_skills(snap, "developer", ["new"])
            record = sm.role_history("developer")[0]
            self.assertEqual(record["entry"], snap["entries"][0])
            changed = dict(snap, entries=req.call_args.args[2]["settings"]["roles"])
            req.reset_mock()
        with mock.patch.object(sm, "roles", return_value=changed), \
             mock.patch.object(sm, "library", return_value={"library": [{"name": "keep"}, {"name": "audit"}]}), \
             mock.patch.object(sm, "request") as req:
            sm.restore_role(changed, "developer", record["id"])
            self.assertEqual(req.call_args.args[2]["settings"]["roles"], snap["entries"])
            self.assertEqual(len(sm.role_history("developer")), 2)

    def test_policy_preserves_model_and_other_skills(self):
        snap = self.snapshot()
        with mock.patch.object(sm, "roles", return_value=snap), mock.patch.object(sm, "request") as req:
            sm.set_role_policy(snap, "developer", "read-only")
            e = req.call_args.args[2]["settings"]["roles"][0]
            self.assertEqual(e["skills"], ["keep", "audit"])
            self.assertEqual(e["model"], "ultra")
            self.assertIn(sm.ROLE_POLICIES["read-only"], e["instructions"])

    def test_safety_preserves_complete_sections(self):
        settings = {"skills": {"install": True, "install_proposals": True, "install_scripts": False, "max_mb": 10},
                    "mcp": {"require_approval": False, "external": {"test": {"env": {"TOKEN": "masked"}}}}}
        before = sm._safety_values(settings)
        after = dict(before, **{"skills.install": False, "mcp.require_approval": True})
        updated = {"skills": dict(settings["skills"], install=False),
                   "mcp": dict(settings["mcp"], require_approval=True)}
        with mock.patch.object(sm, "request", side_effect=[
                {"settings": settings}, {}, {"settings": updated}]) as req:
            self.assertEqual(sm.save_safety_settings(before, after), after)
            put = req.call_args_list[1].args[2]["settings"]
            self.assertEqual(put["skills"]["max_mb"], 10)
            self.assertEqual(put["mcp"]["external"], settings["mcp"]["external"])
            self.assertFalse(put["skills"]["install"])
            self.assertTrue(put["mcp"]["require_approval"])

    def test_memory_cards_deduplicate_review_and_keep_career_file(self):
        card = {"format": sm.MEMORY_CARD_FORMAT, "project": "Test", "date": "2026-12-12",
                "summary": "Verified task", "contribution": "Reviewed", "evidence": "local report"}
        key = "HR / Career Agent"
        root = Path(sm.career_workspace())
        original = (root / "career-memory.md").read_text()
        identifier = sm.import_memory_card(key, card)
        self.assertEqual(sm.import_memory_card(key, card), identifier)
        self.assertEqual(len(sm.memory_cards(key)), 1)
        self.assertEqual(sm.memory_cards(key)[0]["status"], "candidate")
        self.assertEqual(sm.review_memory_card(key, identifier, "accepted")["status"], "accepted")
        self.assertEqual(sm.memory_cards(key)[0]["status"], "accepted")
        self.assertEqual((root / "career-memory.md").read_text(), original)
        with self.assertRaises(ValueError):
            sm.review_memory_card(key, identifier, "rejected")
        with self.assertRaises(ValueError):
            sm.import_memory_card(key, dict(card, date="bad"))

    def test_memory_protocol_does_not_replace_existing_instructions(self):
        snap = self.snapshot()
        snap["catalog"][0]["instructions"] = "Custom rule"
        snap["entries"][0]["instructions"] = "Custom rule"
        with mock.patch.object(sm, "roles", return_value=snap), mock.patch.object(sm, "request") as req:
            sm.set_memory_protocol(snap, "developer", True)
            updated = req.call_args.args[2]["settings"]["roles"][0]
            self.assertTrue(updated["instructions"].startswith("Custom rule"))
            self.assertIn(sm.MEMORY_CARD_FORMAT, updated["instructions"])
            self.assertEqual(updated["model"], "ultra")
            self.assertEqual(updated["skills"], ["keep", "audit"])

    def test_memory_folder_is_nonrecursive_and_reports_invalid_cards(self):
        card = {"format": sm.MEMORY_CARD_FORMAT, "project": "Test", "date": "2026-12-12",
                "summary": "Result", "contribution": "Review", "evidence": "report"}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "first.json").write_text(json.dumps(card))
            (root / "copy.json").write_text(json.dumps(card))
            (root / "bad.json").write_text("invalid")
            (root / "link.json").symlink_to(root / "first.json")
            (root / "nested").mkdir()
            (root / "nested" / "ignored.json").write_text(json.dumps(dict(card, project="ignored")))
            report = sm.read_memory_folder(root)
            self.assertEqual(len(report["cards"]), 1)
            self.assertEqual(len(report["errors"]), 2)
            result = sm.import_memory_selection("developer", [r["card"] for r in report["cards"]])
            self.assertEqual(len(result["imported"]), 1)
            self.assertEqual(sm.memory_cards("developer")[0]["status"], "candidate")

    def test_career_audit_is_in_development_presets(self):
        for name, roles in sm.TEAM_PRESETS:
            if name in sm.DEVELOPMENT_PRESETS:
                self.assertEqual(roles.count(sm.HR_NAME), 1)
        self.assertIn(sm.HR_AUDIT_SKILL, sm.STUDIO_ROLES[0][3])
        self.assertIn(sm.HR_MODE_RULE, sm.STUDIO_ROLES[0][2])

    def test_career_team_migration_preserves_order_and_research(self):
        snapshot = {"entries": [], "catalog": [
            {"key": "developer", "name": {"ru": "Разработчик", "en": "Developer"}},
            {"key": sm.HR_KEY, "name": {"ru": sm.HR_NAME, "en": sm.HR_NAME}},
            {"key": "researcher", "name": {"ru": "Исследователь", "en": "Researcher"}}],
            "teams": [{"name": "Code", "roles": ["developer", "developer"]},
                      {"name": "Research", "roles": ["researcher"]},
                      {"name": "Career", "roles": [sm.HR_NAME]}]}
        entries, changed = sm.career_team_plan(snapshot)
        self.assertEqual(changed, ["Code"])
        self.assertEqual(entries[0]["roles"], ["developer", "developer", sm.HR_NAME])
        self.assertEqual(entries[1:], snapshot["teams"][1:])
        self.assertEqual(sm.career_team_plan(dict(snapshot, teams=entries))[1], [])
        self.assertIn("career-audit-v1", sm.career_team_launch_command(snapshot, entries[0]))
        self.assertNotIn("career-audit-v1", sm.career_team_launch_command(snapshot, entries[2]))

    def test_career_upgrade_keeps_custom_role_and_is_idempotent(self):
        entry = {"name": sm.HR_NAME, "description": "custom", "instructions": sm.HR_OLD_INTRO + "\n\nCustom note",
                 "model": "local", "skills": ["keep"]}
        snapshot = {"entries": [entry], "catalog": [{"key": sm.HR_KEY}]}
        with mock.patch.object(sm, "roles", return_value=snapshot), \
             mock.patch.object(sm, "_ensure_studio_skills"), mock.patch.object(sm, "request") as req:
            self.assertEqual(sm.upgrade_career_audit_role(), "updated")
            updated = req.call_args.args[2]["settings"]["roles"][0]
            self.assertIn("Custom note", updated["instructions"])
            self.assertIn(sm.HR_MODE_RULE, updated["instructions"])
            self.assertNotIn(sm.HR_OLD_INTRO, updated["instructions"])
            self.assertEqual(updated["model"], "local")
            self.assertIn("keep", updated["skills"])
            snapshot["entries"] = [updated]
            req.reset_mock()
            self.assertEqual(sm.upgrade_career_audit_role(), "unchanged")
            req.assert_not_called()

    def test_career_audit_import_only_candidates_private_and_deduplicated(self):
        audit = {"format": sm.CAREER_AUDIT_FORMAT, "project": "Test", "date": "2026-12-12",
                 "category": "personal", "milestone": "M1", "problem": "Bug", "action": "Review",
                 "result": "Verified fix", "technologies": "Kotlin", "contribution": "User tested",
                 "evidence": "test report", "resume_candidate": "Improved reliability", "relevance": "candidate"}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "first.json").write_text(json.dumps(audit))
            (root / "same.json").write_text(json.dumps(audit))
            (root / "skip.json").write_text(json.dumps(dict(audit, relevance="skip")))
            report = sm.read_career_audit_folder(root)
            self.assertEqual(len(report["cards"]), 1)
            self.assertEqual(report["skipped"], ["skip.json"])
            result = sm.import_career_audits([r["audit"] for r in report["cards"]])
            self.assertEqual(len(result["queued"]), 1)
            sm.import_career_audits([audit])
            self.assertEqual(sm.memory_cards(sm.HR_KEY), [])
            inbox = sm.career_inbox()
            self.assertEqual(len(inbox), 1)
            with self.assertRaises(ValueError):
                sm.decide_career_audit(inbox[0]["id"], "accepted")
            sm.decide_career_audit(inbox[0]["id"], "accepted", user_confirmed=True)
            sm.decide_career_audit(inbox[0]["id"], "accepted", user_confirmed=True)
            rows = sm.memory_cards(sm.HR_KEY)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["status"], "candidate")
            self.assertIn("category: personal", rows[0]["card"]["summary"])
            with self.assertRaises(ValueError):
                sm.import_career_audits([dict(audit, relevance="skip")])

    def test_career_sources_explicit_opt_in_and_removal(self):
        audit = {"format": sm.CAREER_AUDIT_FORMAT, "project": "Test", "date": "2026-12-12",
                 "category": "personal", "milestone": "M1", "problem": "Bug", "action": "Review",
                 "result": "Verified fix", "technologies": "Kotlin", "contribution": "User tested",
                 "evidence": "test report", "resume_candidate": "Improved reliability", "relevance": "candidate"}
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / ".scratch" / "ai-model-lab-career"
            folder.mkdir(parents=True)
            (folder / "a.json").write_text(json.dumps(audit))
            self.assertEqual(sm.collect_career_sources()["new"], 0)
            with self.assertRaises(ValueError):
                sm.add_career_source(Path(td))
            identifier = sm.add_career_source(folder)
            self.assertEqual(sm.add_career_source(folder), identifier)
            self.assertEqual(sm.collect_career_sources()["new"], 1)
            self.assertEqual(sm.collect_career_sources()["existing"], 1)
            sm.remove_career_source(identifier)
            (folder / "b.json").write_text(json.dumps(dict(audit, milestone="M2")))
            self.assertEqual(sm.collect_career_sources()["new"], 0)
            self.assertEqual(sm.memory_cards(sm.HR_KEY), [])
            self.assertEqual(len(sm.career_inbox()), 1)
            identifier = sm.career_inbox()[0]["id"]
            sm.decide_career_audit(identifier, "rejected", user_confirmed=True)
            self.assertEqual(sm.memory_cards(sm.HR_KEY), [])
            with self.assertRaises(ValueError):
                sm.decide_career_audit(identifier, "accepted", user_confirmed=True)
            self.assertTrue((folder / "a.json").exists())

    def test_studio_assignments_cover_all_roles_and_are_first_party(self):
        assignments = sm.studio_assignments()
        self.assertEqual(len(assignments), 19)
        self.assertEqual(len(sm.STUDIO_SKILLS), 55)
        self.assertIn("studio-resource-admission", assignments["оркестратор"])
        self.assertIn("studio-context-checkpoint", assignments["оркестратор"])
        self.assertIn("studio-technical-memory-retrieval", assignments["оркестратор"])
        self.assertIn("studio-dynamic-skill-routing", assignments["оркестратор"])
        self.assertIn("studio-shared-context-handoff", assignments["оркестратор"])
        self.assertEqual({n for skills in assignments.values() for n in skills}, set(sm.STUDIO_SKILLS))
        self.assertTrue(all(0 < len(skills) <= 20 for skills in assignments.values()))

    def test_android_audit_skills_cover_original_requirements(self):
        assignments = sm.studio_assignments()
        self.assertIn("studio-codebase-audit", assignments["architect"])
        self.assertIn("studio-codebase-audit", assignments["researcher"])
        self.assertIn("studio-audit-checkpoint", assignments["оркестратор"])
        self.assertIn("studio-documentation-review", assignments["reviewer"])
        self.assertIn("studio-android-integration-audit", assignments["безопасник"])
        checkpoint = sm.studio_skill_text("studio-audit-checkpoint")
        for marker in ("60%", "70%", "HANDOFF.md"):
            self.assertIn(marker, checkpoint)
        self.assertIn("Mermaid", sm.studio_skill_text("studio-documentation-review"))
        self.assertIn("GMS", sm.studio_skill_text("studio-android-integration-audit"))

    def test_studio_profile_plan_preserves_existing_and_skips_hidden(self):
        snapshot = {"entries": [{"name": "developer", "model": "local", "instructions": "keep", "skills": ["custom"]}],
                    "catalog": [{"key": "developer", "builtin": True, "skills": ["custom"]},
                                {"key": "tester", "builtin": True, "hidden": True, "skills": []}]}
        entries, report = sm.studio_profile_plan(snapshot)
        self.assertEqual(entries[0]["model"], "local")
        self.assertEqual(entries[0]["instructions"], "keep")
        self.assertEqual(entries[0]["skills"], ["custom", *sm.BUILTIN_STUDIO_ASSIGNMENTS["developer"]])
        self.assertIn("tester", report["skipped"])
        self.assertIn("Android-инженер", report["created"])
        self.assertEqual(snapshot["entries"][0]["skills"], ["custom"])
        rows = sm.studio_profile_matrix(snapshot, {"custom"})
        self.assertEqual(len(rows), 19)
        self.assertIn("studio-implementation", rows[1]["not_assigned"])

    def test_studio_profile_plan_does_not_drop_skills_at_limit(self):
        skills = [f"custom-{i}" for i in range(20)]
        snapshot = {"entries": [{"name": "developer", "skills": skills}],
                    "catalog": [{"key": "developer", "builtin": True, "skills": skills}]}
        entries, report = sm.studio_profile_plan(snapshot)
        self.assertEqual(entries[0]["skills"], skills)
        self.assertIn("developer", report["skipped"])

    def test_external_recommendations_reference_only_known_starter_skills(self):
        allowed = {name for _, names in sm.STARTER_SOURCES for name in names}
        self.assertTrue({name for names in sm.EXTERNAL_ROLE_SKILLS.values() for name in names} <= allowed)

    def test_external_review_only_markdown_and_rechecks_digest(self):
        snapshot = {"entries": [{"name": "developer", "skills": ["keep"]}],
                    "catalog": [{"key": "developer", "builtin": True, "skills": ["keep"]}]}
        name = "debugging-and-error-recovery"
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / name
            folder.mkdir()
            (folder / "SKILL.md").write_text("Review me")
            lib = {"library_dir": td, "library": [{"name": name, "origin": "git"}]}
            report = sm.external_skill_review(snapshot, "developer", lib)
            self.assertEqual(len(report["rows"]), 1)
            reviewed = {name: report["rows"][0]["digest"]}
            self.assertIn("Review me", report["rows"][0]["preview"])
            with mock.patch.object(sm, "roles", return_value=snapshot), \
                 mock.patch.object(sm, "library", return_value=lib), \
                 mock.patch.object(sm, "set_agent_skills") as save:
                with mock.patch.object(sm, "ensure_skill_capacity", return_value={"applied": 46}):
                    sm.attach_reviewed_external(snapshot, "developer", reviewed)
                save.assert_called_once_with(snapshot, "developer", ["keep", name])
                save.reset_mock()
                (folder / "SKILL.md").write_text("Changed")
                with self.assertRaises(RuntimeError):
                    sm.attach_reviewed_external(snapshot, "developer", reviewed)
                save.assert_not_called()
            (folder / "script.py").write_text("print(1)")
            self.assertFalse(sm.external_skill_review(snapshot, "developer", lib)["rows"])

    def test_hr_gate_requires_human_acceptance_in_team_goal_and_skill(self):
        self.assertIn("reviewer=user", sm.CAREER_AUDIT_GOAL)
        self.assertIn("reviewer=user", sm.studio_skill_text(sm.HR_AUDIT_SKILL))
        self.assertIn("явной технической приемки", sm.HR_MODE_RULE)
        self.assertNotEqual(sm.HR_MODE_RULE_V1, sm.HR_MODE_RULE)

    def test_development_workflow_human_gate_and_missing_roles(self):
        snapshot = {"entries": [], "catalog": [
            {"key": "developer", "name": {"ru": "Разработчик", "en": "Developer"}},
            {"key": sm.HR_KEY, "name": {"ru": sm.HR_NAME, "en": sm.HR_NAME}},
            {"key": "tester", "name": {"ru": "Тестировщик", "en": "Tester"}}], "teams": []}
        team = {"name": "Dev", "roles": ["developer", "tester", sm.HR_NAME]}
        stages = {s["id"]: s for s in sm.development_workflow(snapshot, team)}
        self.assertEqual(stages["accept"]["depends_on"], ["review", "test"])
        self.assertEqual(stages["accept"]["roles"], ["user"])
        self.assertEqual(stages["career"]["depends_on"], ["accept"])
        self.assertTrue(stages["review"]["needs_role"])
        self.assertIn("reviewer=user", sm.workflow_text(snapshot, team))
        self.assertEqual(sm.development_workflow(snapshot, {"name": "Career", "roles": [sm.HR_NAME]}), [])

    def full_roster_fixture(self):
        return {"entries": [], "catalog": [
            {"key": sm._role_key(name), "name": {"ru": name, "en": name},
             "builtin": name in sm.BUILTIN_STUDIO_ASSIGNMENTS}
            for name in sm.FULL_DEVELOPMENT_ROSTER
        ], "teams": []}

    def test_full_development_presets_contain_every_role_once(self):
        expected = set(sm.studio_assignments())
        self.assertEqual(len(sm.FULL_DEVELOPMENT_ROSTER), 19)
        self.assertEqual({sm._role_key(n) for n in sm.FULL_DEVELOPMENT_ROSTER}, expected)
        self.assertEqual(sm.FULL_DEVELOPMENT_ROSTER[0], "Оркестратор")
        for name, roster in sm.TEAM_PRESETS:
            if name in sm.DEVELOPMENT_PRESETS:
                self.assertEqual(roster, sm.FULL_DEVELOPMENT_ROSTER)

    def test_team_presets_have_only_three_distinct_rosters(self):
        self.assertEqual([n for n, _ in sm.TEAM_PRESETS],
                         ["Studio Full", "Studio Research", "Studio Career"])

    def test_cleanup_only_exact_old_rosters_with_backup_and_confirmation(self):
        snap = self.full_roster_fixture()
        for name in sm.LEGACY_ANDROID_EXTRAS:
            snap["catalog"].append({"key": sm._role_key(name), "name": {"ru": name}})
        original = ["Оркестратор", "Оркестратор — Orchestrator", "architect", "analyst",
                    "researcher", "Android Expert", "UX/UI Designer", "developer", "reviewer",
                    "tester", "writer", "Безопасник — Security Officer", "UX/UI-инженер",
                    "Инженер диагностики", "Reverse Engineer", "Android-инженер", "Инженер ИИ",
                    "generalist", "Безопасник", "Инженер производительности", "Инженер релизов",
                    "Инженер знаний", sm.HR_NAME]
        full = {"name": sm.FULL_STUDIO_TEAM, "roles": list(sm.FULL_DEVELOPMENT_ROSTER)}
        research = {"name": "Studio Research", "roles": ["researcher", "analyst", "writer"]}
        altered = {"name": "Studio Desktop", "roles": [*full["roles"], "developer"]}
        custom = {"name": "My team", "roles": full["roles"]}
        old = {"name": "Android Development Team", "roles": original}
        obsolete = {"name": "Studio Android Full", "roles": full["roles"]}
        snap["teams"] = [full, research, altered, custom, old, obsolete]
        plan = sm.team_cleanup_plan(snap)
        self.assertEqual(plan["remove"], [old["name"], obsolete["name"]])
        self.assertEqual(plan["preserved"], [altered["name"]])
        with self.assertRaises(ValueError):
            sm.cleanup_duplicate_teams(snap, plan)
        remaining = [full, research, altered, custom]
        with mock.patch.object(sm, "team_snapshot", side_effect=[snap, snap, {**snap, "teams": remaining}]), mock.patch.object(sm, "request") as req:
            result = sm.cleanup_duplicate_teams(snap, plan, confirmed=True)
            req.assert_called_once_with("PUT", "/api/settings", {"settings": {"teams": remaining}})
            backup = Path(result["backup"])
            self.assertEqual(json.loads(backup.read_text())["teams"], snap["teams"])
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        with mock.patch.object(sm, "team_snapshot", return_value={**snap, "teams": remaining}), mock.patch.object(sm, "request") as req:
            with self.assertRaises(RuntimeError):
                sm.cleanup_duplicate_teams(snap, plan, confirmed=True)
            req.assert_not_called()
        with self.assertRaises(RuntimeError):
            sm.team_cleanup_plan({**snap, "teams": [obsolete]})
        with self.assertRaises(RuntimeError):
            sm.team_cleanup_plan({**snap, "teams": [*snap["teams"], dict(obsolete)]})
        modified = {"name": "Studio Bugfix", "roles": ["developer"]}
        modified_full = {"name": sm.FULL_STUDIO_TEAM, "roles": ["developer"]}
        protected = {**snap, "teams": [modified, modified_full]}
        self.assertEqual(sm.full_roster_plan(protected, preserve_presets=True),
                         (protected["teams"], []))

    def test_full_studio_readiness_checks_actual_assignments_and_limits(self):
        snap = self.full_roster_fixture()
        for role in snap["catalog"]:
            role["skills"] = list(sm.studio_assignments()[role["key"]])
        snap["teams"] = [{"name": sm.FULL_STUDIO_TEAM, "roles": list(sm.FULL_DEVELOPMENT_ROSTER)}]
        installed = set(sm.STUDIO_SKILLS)
        result = sm.full_studio_readiness(snap, installed, 1, len(installed))
        self.assertTrue(result["ready"])
        self.assertEqual(result["expected_roles"], 19)
        self.assertEqual(result["assigned_unique_skills"], len(installed))
        self.assertFalse(sm.full_studio_readiness(snap, installed, 2, len(installed))["ready"])
        self.assertFalse(sm.full_studio_readiness(snap, installed, 1, 40)["ready"])
        missing = next(iter(installed))
        self.assertFalse(sm.full_studio_readiness(snap, installed - {missing}, 1, len(installed))["ready"])
        snap["catalog"][0]["skills"] = []
        self.assertIn("оркестратор", sm.full_studio_readiness(snap, installed, 1, len(installed))["role_blockers"])
        snap["catalog"][0]["skills"] = list(sm.studio_assignments()["оркестратор"])
        snap["teams"][0]["roles"].append("developer")
        self.assertFalse(sm.full_studio_readiness(snap, installed, 1, len(installed))["exact_roster"])

    def test_deployment_attempts_presets_even_if_legacy_team_is_blocked(self):
        snap = self.full_roster_fixture()
        for role in snap["catalog"]:
            role["skills"] = list(sm.studio_assignments()[role["key"]])
        snap["teams"] = [{"name": sm.FULL_STUDIO_TEAM, "roles": list(sm.FULL_DEVELOPMENT_ROSTER)}]
        with mock.patch.object(sm, "_ensure_studio_skills"), mock.patch.object(sm, "upgrade_career_audit_role", return_value="unchanged"), mock.patch.object(sm, "roles", return_value=snap), mock.patch.object(sm, "_commit_roles"), mock.patch.object(sm, "execution_settings", return_value=1), mock.patch.object(sm, "set_sequential_execution", return_value={}), mock.patch.object(sm, "team_snapshot", return_value=snap), mock.patch.object(sm, "full_roster_plan", side_effect=RuntimeError("legacy")), mock.patch.object(sm, "install_team_presets", return_value={"unavailable": {}}) as presets, mock.patch.object(sm, "ensure_skill_capacity", return_value={}), mock.patch.object(sm, "skill_capacity_status", return_value={"current": 80}), mock.patch.object(sm, "library", return_value={"library": [{"name": n} for n in sm.STUDIO_SKILLS]}):
            result = sm.apply_studio_profiles()
            presets.assert_called_once_with()
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["team_error"], "legacy")
            self.assertTrue(result["readiness"]["ready"])

    def test_full_roster_preserves_user_roles_and_duplicates(self):
        snap = self.full_roster_fixture()
        snap["catalog"].append({"key": "custom", "name": {"ru": "Custom", "en": "Custom"}})
        record = {"name": "Project", "roles": ["developer", "Custom", "developer"]}
        expanded = sm.expand_development_roster(snap, record)
        self.assertEqual(expanded["roles"][:4], ["Оркестратор", "developer", "Custom", "developer"])
        self.assertEqual(len(expanded["roles"]), 21)
        self.assertEqual(sm.expand_development_roster(snap, expanded), expanded)
        snap["teams"] = [record, {"name": "Career", "roles": [sm.HR_NAME]}]
        entries, changed = sm.full_roster_plan(snap)
        self.assertEqual(changed, ["Project"])
        self.assertEqual(entries[1], snap["teams"][1])
        self.assertIn("--mode board --clarify --max-agents 21", sm.career_team_launch_command(snap, expanded))
        self.assertTrue(sm.team_status(snap, expanded, set())["full_roster"])
        snap["catalog"][0]["hidden"] = True
        with self.assertRaises(RuntimeError):
            sm.expand_development_roster(snap, record)

    def test_workflow_covers_all_roles_without_forced_design(self):
        snap = self.full_roster_fixture()
        stages = sm.development_workflow(snap, {"name": "Full", "roles": list(sm.FULL_DEVELOPMENT_ROSTER)})
        self.assertEqual({n for stage in stages for n in stage["roles"] if n != "user"},
                         set(sm.FULL_DEVELOPMENT_ROSTER))
        design = next(stage for stage in stages if stage["id"] == "design")
        self.assertFalse(design["required"])
        self.assertIn("UX/UI-инженер", design["roles"])
        self.assertEqual(next(stage for stage in stages if stage["id"] == "career")["depends_on"], ["accept"])

    def test_dashboard_view_distinguishes_idle_and_assignment(self):
        state = {"swarm": {"mode": "board", "auto_reply": True},
                 "agents": [{"name": "Dev", "role": "Developer", "status": "working",
                             "tokens_in": 500, "tokens_out": 40, "open_tasks": [1]},
                            {"name": "UX", "role": "UX/UI", "status": "idle", "open_tasks": []}],
                 "tasks": [{"id": 1, "status": "in_progress", "assignee": "Dev"},
                           {"id": 2, "status": "review", "assignee": "Dev", "reviewer": "user"},
                           {"id": 3, "status": "done", "assignee": "Dev", "reviewer": "user"}]}
        result = sm.dashboard_view(state)
        self.assertEqual(result["user_reviews"], [2])
        self.assertTrue(result["auto_reply"])
        self.assertEqual(result["agents"][0]["done"], 1)
        self.assertEqual(result["agents"][0]["tokens_in"], 500)
        self.assertEqual(result["agents"][1]["assigned_total"], 0)
        self.assertEqual(result["agents"][1]["status"], "idle")
        self.assertIsNone(result["agents"][1]["tokens_in"])

    def test_dashboard_reads_only_running_session(self):
        sessions = {"sessions": [{"id": "active-1", "status": "running"}, {"id": "stopped", "status": "stopped"}]}
        state = {"agents": [], "tasks": [], "swarm": {}}
        with mock.patch.object(sm, "request", side_effect=[sessions, state]) as req:
            sm.session_dashboard("active-1")
            self.assertEqual(req.call_args_list, [mock.call("GET", "/api/sessions"),
                mock.call("GET", "/s/active-1/api/state")])
        with mock.patch.object(sm, "request", return_value=sessions) as req:
            with self.assertRaises(RuntimeError):
                sm.session_dashboard("stopped")
            req.assert_called_once_with("GET", "/api/sessions")
        with self.assertRaises(ValueError):
            sm.session_dashboard("../api")

    def test_external_developer_recommendations_preserved(self):
        self.assertIn("receiving-code-review", sm.EXTERNAL_ROLE_SKILLS["developer"])
        self.assertIn("context-engineering", sm.EXTERNAL_ROLE_SKILLS["developer"])

    def test_feature_research_required_before_implementation(self):
        snap = self.full_roster_fixture()
        team = {"name": "Full", "roles": list(sm.FULL_DEVELOPMENT_ROSTER)}
        nodes = {n["id"]: n for n in sm.development_workflow(snap, team)}
        self.assertIn("feature", nodes["research"]["required_for"])
        self.assertIn("research", nodes["implement"]["depends_on"])
        self.assertIn("research", nodes["architecture"]["depends_on"])
        self.assertIn("studio-feature-discovery", sm.studio_assignments()["researcher"])
        self.assertIn("Every new feature MUST", sm.workflow_text(snap, team))

    def test_sequential_execution_preserves_other_settings(self):
        before = {"settings": {"agents": {"max_parallel_llm_calls": 8, "default_model": "local", "context_tokens": 32768}}}
        after = {"settings": {"agents": dict(before["settings"]["agents"], max_parallel_llm_calls=1)}}
        with mock.patch.object(sm, "request", side_effect=[before, {}, after]) as req:
            result = sm.set_sequential_execution(8)
            self.assertEqual(result["max_parallel_llm_calls"], 1)
            self.assertEqual(req.call_args_list[1], mock.call("PUT", "/api/settings", after))
        with mock.patch.object(sm, "request", return_value=before) as req:
            with self.assertRaises(RuntimeError):
                sm.set_sequential_execution(2)
            req.assert_called_once()

    def test_trace_view_does_not_expose_payloads_or_invent_counts(self):
        stats = {"traces": 1, "llm_calls": 2, "tools": [{"name": "read", "calls": 1, "input": "private"}],
                 "models": [{"name": "local", "calls": 2, "avg_ms": 42}]}
        recent = {"traces": [{"id": 1, "agent": "Dev", "llm_calls": 2, "duration_ms": 100,
                              "trigger": "private", "input": "secret"}]}
        result = sm.dashboard_trace_view(stats, recent)
        self.assertEqual(result["totals"]["llm_calls"], 2)
        self.assertIsNone(result["totals"]["tool_calls"])
        self.assertNotIn("trigger", result["recent"][0])
        self.assertNotIn("input", result["tools"][0])
        with mock.patch.object(sm, "session_dashboard", return_value={"tracing": False}), \
             mock.patch.object(sm, "request") as req:
            self.assertFalse(sm.session_trace_report("active")["available"])
            req.assert_not_called()

    def test_session_execution_is_effective_and_validated(self):
        payload = {"session": {"id": "active"}, "config": {"agents": {"max_parallel_llm_calls": 3}}}
        with mock.patch.object(sm, "request", return_value=payload) as req:
            self.assertEqual(sm.session_execution_settings("active"), 3)
            req.assert_called_once_with("GET", "/api/sessions/active")
        with self.assertRaises(ValueError):
            sm.session_execution_settings("../invalid")

    def test_skill_capacity_uses_distinct_team_assignments(self):
        snap = self.full_roster_fixture()
        for role in snap["catalog"]:
            role["skills"] = list(sm.studio_assignments()[role["key"]])
        snap["teams"] = [{"name": "Full", "roles": list(sm.FULL_DEVELOPMENT_ROSTER)}]
        plan = sm.skill_capacity_plan(snap, 40)
        expected = len(sm.STUDIO_SKILLS)
        self.assertEqual(plan["required"], expected)
        self.assertEqual(plan["target"], expected + sm.SKILL_CAPACITY_RESERVE)
        self.assertEqual(sm.skill_capacity_plan(snap, 80)["target"], 80)
        settings = {"settings": {"skills": {"max_attached": 40, "install": False}}}
        updated = {"settings": {"skills": {"max_attached": expected + sm.SKILL_CAPACITY_RESERVE, "install": False}}}
        with mock.patch.object(sm, "team_snapshot", return_value=snap), \
             mock.patch.object(sm, "request", side_effect=[settings, settings, {}, updated]) as req:
            self.assertEqual(sm.ensure_skill_capacity()["applied"], expected + sm.SKILL_CAPACITY_RESERVE)
            self.assertIn(mock.call("PUT", "/api/settings", updated), req.call_args_list)

    def test_complex_problem_research_depends_on_diagnosis(self):
        snap = self.full_roster_fixture()
        team = {"name": "Full", "roles": list(sm.FULL_DEVELOPMENT_ROSTER)}
        nodes = {n["id"]: n for n in sm.development_workflow(snap, team)}
        self.assertIn("complex-problem", nodes["research"]["required_for"])
        self.assertIn("diagnosis", nodes["research"]["depends_on"])
        self.assertIn("research", nodes["architecture"]["depends_on"])
        self.assertIn("studio-problem-research", sm.studio_assignments()["researcher"])
        self.assertIn("studio-network-resilience", sm.studio_assignments()["android-инженер"])
        self.assertIn("Complex, recurring", sm.workflow_text(snap, team))

    def test_career_dashboard_requires_separate_fact_and_disclosure_decisions(self):
        audit = {"format": sm.CAREER_AUDIT_FORMAT, "project": "Demo", "date": "2026-12-12",
                 "category": "personal", "milestone": "M1", "problem": "Bug", "action": "Fix",
                 "result": "Verified", "technologies": "Kotlin", "contribution": "User validated",
                 "evidence": "Reviewed test", "resume_candidate": "Improved reliability", "relevance": "candidate"}
        identifier, _ = sm.queue_career_audit(audit)
        self.assertEqual(sm.career_dashboard()["counts"]["pending_technical"], 1)
        self.assertEqual(sm.career_resume_candidates(), [])
        with self.assertRaises(ValueError):
            sm.decide_career_fact(identifier, "unconfirmed", "confirmed_private", user_confirmed=True)
        sm.decide_career_audit(identifier, "accepted", user_confirmed=True)
        sm.review_memory_card(sm.HR_KEY, identifier, "accepted")
        with self.assertRaises(ValueError):
            sm.decide_career_fact(identifier, "unconfirmed", "confirmed_disclosable", user_confirmed=True)
        with self.assertRaises(ValueError):
            sm.decide_career_fact(identifier, "unconfirmed", "confirmed_private")
        sm.decide_career_fact(identifier, "unconfirmed", "confirmed_private", user_confirmed=True)
        self.assertEqual(sm.career_resume_candidates(), [])
        sm.decide_career_fact(identifier, "confirmed_private", "confirmed_disclosable", user_confirmed=True)
        self.assertEqual(sm.career_resume_candidates()[0]["resume_candidate"], "Improved reliability")
        with self.assertRaises(RuntimeError):
            sm.decide_career_fact(identifier, "confirmed_private", "rejected", user_confirmed=True)
        sm.decide_career_fact(identifier, "confirmed_disclosable", "confirmed_private", user_confirmed=True)
        self.assertEqual(sm.career_resume_candidates(), [])
        self.assertEqual(len(sm.career_fact_history()[identifier]), 3)

    def test_legacy_memory_never_implies_fact_confirmation(self):
        card = {"format": sm.MEMORY_CARD_FORMAT, "project": "Legacy", "date": "2026-12-12",
                "summary": "Old note", "contribution": "Review", "evidence": "Report"}
        identifier = sm.import_memory_card(sm.HR_KEY, card)
        sm.review_memory_card(sm.HR_KEY, identifier, "accepted")
        row = sm.career_dashboard()["rows"][0]
        self.assertEqual(row["technical"], "legacy")
        self.assertFalse(row["eligible"])
        self.assertEqual(row["fact"], "unconfirmed")
        self.assertEqual(sm.career_resume_candidates(), [])

    def test_hr_fact_verification_skill_is_assigned(self):
        self.assertIn("studio-career-fact-verification", sm.studio_assignments()[sm.HR_KEY])
        text = sm.studio_skill_text("studio-career-fact-verification")
        self.assertIn("confirmed_disclosable", text)
        self.assertIn("Never write or modify decision files", text)

    def test_resource_budget_matches_slot_not_sum_of_agent_histories(self):
        config = {"agents": {"context_tokens": 120000}, "models": {
            "local": {"base_url": "http://127.0.0.1:8091/v1", "context_tokens": 65536, "max_tokens": 8192},
            "remote": {"base_url": "https://example.org/v1"}}}
        members = [{"model": "local", "context_tokens": 20000},
                   {"model": "local", "context_tokens": 25000},
                   {"model": "remote", "context_tokens": 5}]
        servers = [{"alias": "test", "port": 8091, "slot_context": 32768, "slots": 1}]
        local, remote = sm.resource_budget_view(config, members, servers)
        self.assertEqual(local["largest_agent_context"], 25000)
        self.assertEqual(local["recommended_context"], 32768)
        self.assertIn("configured_context_exceeds_slot", local["warnings"])
        self.assertIsNone(remote["slot_context"])
        self.assertIn("nonlocal_or_unknown_endpoint", remote["warnings"])
        self.assertIsNone(sm._loopback_port("http://localhost.evil:8091/v1"))
        self.assertIsNone(sm._loopback_port("http://user@localhost:8091/v1"))

    def test_strata_verified_context_distinct_from_slot_and_trial_target(self):
        config = {"agents": {"context_tokens": 114688}, "models": {
            "ultra": {"base_url": "http://127.0.0.1:8099/v1", "model": "qwen4", "max_tokens": 8192}}}
        members = [{"model": "ultra", "context_tokens": 46996}]
        servers = [{"alias": "ultra128", "port": 8099, "server_context": 131072, "api_model": "qwen4"}]
        row = sm.resource_budget_view(config, members, servers)[0]
        self.assertIsNone(row["slot_context"])
        self.assertEqual(row["server_context"], 131072)
        self.assertEqual(row["recommended_context"], 32768)
        self.assertIn("long_context_trial_32k", row["warnings"])
        self.assertNotIn("slot_context_unverified", row["warnings"])
        config["models"]["ultra"]["model"] = "other"
        row = sm.resource_budget_view(config, members, servers)[0]
        self.assertIsNone(row["server_context"])
        self.assertIsNone(row["recommended_context"])

    def test_resource_report_probes_legacy_upstream_and_strata_separately(self):
        from unittest.mock import patch
        import multi
        active = {"old": {"state": "running", "port": 8080, "backend_id": "upstream"},
                  "strata": {"state": "running", "port": 8092, "backend_id": "strata-cli", "backend_kind": "strata-cli"}}
        with patch.object(multi, "active_instances", return_value=active), \
             patch.object(sm, "session_dashboard", return_value={"agents": []}), \
             patch.object(sm, "_session_config", return_value={"agents": {"max_parallel_llm_calls": 1}}), \
             patch.object(sm, "_llama_slot_properties", return_value={"slot_context": 32768, "slots": 1}) as probe, \
             patch.object(sm, "_strata_context_properties", return_value={"server_context": 131072, "api_model": "qwen4"}) as strata, \
             patch.object(sm.core, "all_gpu_metrics", return_value=[]), \
             patch.object(sm.core, "ram_metrics", return_value={}), \
             patch.object(sm, "dashboard_sessions", return_value=[]):
            report = sm.session_resource_report("demo")
            probe.assert_called_once_with(8080)
            self.assertEqual(report["servers"][0]["slot_context"], 32768)
            self.assertNotIn("slot_context", report["servers"][1])
            strata.assert_called_once_with(8092, None, None)
            self.assertEqual(report["servers"][1]["server_context"], 131072)

    def test_show_remove_use_local_api(self):
        with mock.patch.object(sm, "request", return_value={}) as req:
            sm.show("audit")
            req.assert_called_with("GET", "/api/skills/audit?from=library")
            sm.remove("audit")
            req.assert_called_with("DELETE", "/api/skills/audit?confirm=audit")


if __name__ == "__main__":
    unittest.main()

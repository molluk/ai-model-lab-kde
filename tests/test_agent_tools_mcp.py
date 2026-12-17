from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import agent_tools_mcp as mcp


class AgentToolsMcpTests(unittest.TestCase):
    def test_initialize_and_tool_catalog(self):
        initialized = mcp.handle_request({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25"}
        })
        self.assertEqual(initialized["result"]["protocolVersion"], "2025-11-25")
        self.assertIn("instructions", initialized["result"])
        listed = mcp.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = {item["name"]: item for item in listed["result"]["tools"]}
        self.assertEqual(set(tools), {
            "skillspector_scan", "open_code_review", "open_code_review_check",
            "optimizer_inspect", "optimizer_plan", "optimizer_reports", "optimizer_report"
        })
        self.assertTrue(tools["skillspector_scan"]["annotations"]["openWorldHint"])
        self.assertTrue(tools["open_code_review"]["annotations"]["readOnlyHint"])

    def test_notifications_do_not_return_responses(self):
        self.assertIsNone(mcp.handle_request({
            "jsonrpc": "2.0", "method": "notifications/initialized", "params": {}
        }))

    def test_unknown_method_returns_jsonrpc_error(self):
        result = mcp.handle_request({"jsonrpc": "2.0", "id": 3, "method": "unknown"})
        self.assertEqual(result["error"]["code"], -32601)

    def test_workspace_path_rejects_traversal_and_symlinks(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "workspace"
            outside = Path(td) / "outside"
            root.mkdir()
            outside.mkdir()
            (outside / "secret.txt").write_text("secret")
            with self.assertRaises(ValueError):
                mcp.agent_tools.resolve_workspace_path("../outside/secret.txt", root)
            link = root / "escape"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except OSError:
                self.skipTest("Symlink creation is unavailable")
            with self.assertRaises(ValueError):
                mcp.agent_tools.resolve_workspace_path("escape/secret.txt", root)

    def test_skill_scan_rejects_nested_symlinks(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "workspace"
            outside = Path(td) / "outside"
            root.mkdir()
            outside.mkdir()
            (outside / "secret.txt").write_text("secret")
            skill = root / "skill"
            skill.mkdir()
            (skill / "SKILL.md").write_text("# sample")
            try:
                (skill / "external.txt").symlink_to(outside / "secret.txt")
            except OSError:
                self.skipTest("Symlink creation is unavailable")
            with mock.patch.dict(os.environ, {"AI_MODEL_LAB_WORKSPACE": str(root)}):
                with self.assertRaises(ValueError):
                    mcp.call_tool("skillspector_scan", {"target": "skill"})

    def test_skill_scan_returns_bounded_structured_findings(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "workspace"
            logs = Path(td) / "logs"
            root.mkdir()
            logs.mkdir()
            skill = root / "sample-skill"
            skill.mkdir()
            (skill / "SKILL.md").write_text("# sample")
            log = logs / "scan.log"
            log.write_text("scan finished")
            report = logs / "scan.json"
            report.write_text(json.dumps({
                "skill": {"name": "sample", "source": str(skill)},
                "risk_assessment": {"score": 42, "severity": "MEDIUM", "recommendation": "review"},
                "issues": [{
                    "id": "SC1", "category": "supply-chain", "pattern": "dependency",
                    "severity": "MEDIUM", "confidence": 0.9,
                    "location": {"file": "SKILL.md", "start_line": 4, "end_line": 4},
                    "finding": "Unpinned dependency", "explanation": "Version is not pinned",
                    "remediation": "Pin the version", "code_snippet": "must not be returned",
                    "evidence": {"raw": "must not be returned"}
                }],
                "analysis_completeness": {"complete": True},
                "execution_successful": True,
                "metadata": {"osv_lookup": {"status": "complete"}}
            }))
            with mock.patch.dict(os.environ, {"AI_MODEL_LAB_WORKSPACE": str(root)}), \
                 mock.patch.object(mcp.core, "LOGS", logs), \
                 mock.patch.object(mcp.agent_tools, "scan",
                                   return_value=f"Log: {log}\nReport: {report}") as scan:
                result = mcp.call_tool("skillspector_scan", {"target": "sample-skill"})
            scan.assert_called_once_with(str(skill.resolve()), workspace=root.resolve())
            self.assertEqual(result["risk_assessment"]["score"], 42)
            self.assertEqual(result["issues"][0]["rule_id"], "SC1")
            self.assertNotIn("code_snippet", json.dumps(result))
            self.assertNotIn("must not be returned", json.dumps(result))

    def test_ocr_review_uses_current_workspace_and_returns_comments(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "workspace"
            repo = root / "project"
            logs = Path(td) / "logs"
            repo.mkdir(parents=True)
            logs.mkdir()
            log = logs / "ocr.log"
            log.write_text("OCR finished")
            report = logs / "ocr.json"
            report.write_text(json.dumps({
                "status": "success",
                "message": "One issue found",
                "llm": {"provider": "ai-model-lab-local", "model": "blend-q4"},
                "summary": {"files_reviewed": 2, "comments": 1},
                "comments": [{
                    "path": "src/Main.kt", "content": "Potential race",
                    "start_line": 10, "end_line": 12,
                    "existing_code": "old()", "suggestion_code": "new()",
                    "thinking": "not included"
                }]
            }))
            with mock.patch.dict(os.environ, {"AI_MODEL_LAB_WORKSPACE": str(root)}), \
                 mock.patch.object(mcp.core, "LOGS", logs), \
                 mock.patch.object(mcp, "_tool_alias", return_value="blend-q4"), \
                 mock.patch.object(mcp.agent_tools, "review",
                                   return_value=f"Log: {log}\nReport: {report}") as review:
                result = mcp.call_tool("open_code_review", {"repo_path": "project"})
            review.assert_called_once_with("blend-q4", str(repo.resolve()), workspace=root.resolve(), timeout=900)
            self.assertEqual(result["status"], "success")
            self.assertEqual(result["comments"][0]["path"], "src/Main.kt")
            self.assertNotIn("thinking", json.dumps(result))

    def test_tool_errors_are_reported_as_mcp_tool_errors(self):
        result = mcp.handle_request({
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": "not_a_tool", "arguments": {}}
        })
        self.assertTrue(result["result"]["isError"])
        self.assertIn("Unknown AI Model Lab tool", result["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()

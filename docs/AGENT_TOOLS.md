# Agent tools for Pi / OpenCode

[Documentation index](INDEX.md) · [Installation](INSTALL.md)

AI Model Lab attaches a local stdio MCP server named `ai_model_lab_tools` to Pi and OpenCode sessions launched with **Open in** for a running model. It uses Python's standard library; no separate MCP SDK is required.

## Available tools

| MCP tool | Purpose | Approval |
|---|---|---|
| `skillspector_scan` | Static NVIDIA SkillSpector audit of a Skill | User confirmation on every call |
| `open_code_review` | Review the current Git diff with the selected local model | Read-only; no prompt |
| `open_code_review_check` | Test OCR connectivity to the selected local model | Local request only |

## SkillSpector

The tool always uses `--no-llm`; Skill contents are not sent to a hosted LLM. SkillSpector may send dependency names and versions to OSV.dev for vulnerability lookup. Pi asks before every scan; OpenCode uses its `ask` permission for this MCP tool. Offline client profiles block external network access and SkillSpector may fall back to local OSV data.

Only existing local paths inside the active workspace are accepted. The Git worktree root must also remain inside that workspace. Traversal, external paths and symlink paths are rejected; a scan also stops if it finds any symlink inside the target folder. The agent receives a bounded structured risk assessment; raw source snippets and evidence are not returned.

## Open Code Review

The tool reviews staged, unstaged and untracked changes in a Git repository inside the active workspace. It uses the exact local model alias and endpoint that launched the client. It does not modify files, the Git index, commits or remotes, and does not contact an external model provider. It returns the review status, summary, comments, line ranges and suggested code.

The agent should run it when requested or before completing a substantial coding task, not after every small edit.

## Client setup

AI Model Lab passes the installed MCP server path, selected model alias/API URL, workspace path and network mode.

- **Pi:** `extensions/pi-office-bridge.js` registers the server for the current session. Restart Pi through AI Model Lab and use `/mcp` to inspect it.
- **OpenCode 1.x:** the server is injected into the per-session config through `OPENCODE_CONFIG_CONTENT`; SkillSpector requires approval.
- **OpenCode 2.x:** the server is configured under `mcp.servers`, tools are exposed directly (not through Code Mode), and SkillSpector requires approval.

Global Pi/OpenCode configuration files and user MCP servers are not overwritten. A standalone Pi session launched outside AI Model Lab does not receive this server automatically.

## Security boundaries

MCP is not an OS sandbox. The processes run with the user's permissions. MCP input paths are restricted to the current workspace and checked for symlink escapes, but this does not replace OS isolation or the client's own permission controls. Treat scanned Skills, project source and OCR comments as untrusted data.

## Model Optimization Agent (EXP-11a)

Import `skills/model-optimizer/SKILL.md` manually. The four read-only MCP tools are `optimizer_inspect`, `optimizer_plan`, `optimizer_reports`, and `optimizer_report`. Plans require an unchanged baseline, exact profile fingerprint and 2–5 rounds. Review the command, close the agent, stop managed runtimes and run it in a separate terminal. Reopen the agent to inspect the completed report. No automatic runtime stop, restart, profile save or generated-code execution. See [Russian guide](AGENT_TOOLS_RU.md) for acceptance steps.

# Changelog (verified against attached release archives)

## Unreleased — integrated development, December 2026

- EXP-10f3b2a: separate context calibration and tier request observations in one synchronized sampler, exact requested scope and actual input usage, per-GPU sampled peaks and coverage. Sequential warm runtime; no extrapolation or selection change.

- EXP-10f3b1: scoped context and Vision VRAM observations with before/poll/after labels, independent per-UUID peaks, boundary-only and incomplete coverage, and no automatic extrapolation or admission change.

- EXP-10f2a: repeated quality-gated fixed-UUID advisory VRAM demand vectors, all-device prelaunch and postqueue inventory, independent per-GPU headroom and reserve. Queue JSON/Markdown only; no launch, remapping or guarded profile transfer.

- EXP-10f1: sample owned benchmark compute-process VRAM per physical GPU UUID, check PID/start ticks, preserve individual device and process peaks in reports, and block the scalar recommendation for new multi-GPU or incomplete observations. The observed compute peak is also a lower bound for additional single-device VRAM demand, preventing a decreasing background load from hiding the allocation. Multi-GPU placement and live acceptance remain pending.

- EXP-10e: resolve the actual batch/model report hierarchy, require consistent copies, recompute queue metrics and reject duplicate trial directories. Added filesystem-level regression fixtures. Installer regression stages public sources separately from local configuration.

- Installation documentation (RU/EN): complete Git clone, dependencies, user-local install, first launch, XDG storage, upgrade, backup and uninstall; corrected active configuration path and updated installer regression for shared state.

- EXP-10e follow-up: bound recommendation import to 12 variants / 5 rounds and 64 MiB combined report input; reject symlink traversal, round-trip inconsistencies, missing GPU telemetry and fractional VRAM demand rounded up. Added the model-configuration selection Skill for researcher, tester, AI and performance specialists.

- EXP-10e: transfer a recomputed queue recommendation into a guarded Tests draft; revalidate all source reports, profile fingerprint, GPU UUID and VRAM headroom, with a second resource check before explicit profile save. Context verification status is retained; no automatic runtime restart.

- UI redesign merged into dev (PR #14): default redesigned shell, classic fallback, persistent splitters, monitoring charts and model passport paint fix.
- Shared XDG state, one-time migration, archived checkout configuration, stale-write and favorite protections. Owner verified migration and Qt smoke at d45dabe.
- Native STRATA plan screening, experimental fields and isolated Benchmark v2 runtime.
- EXP-10d: separate read-only configuration recommendation using repeated all-PASS quality, sampled single-GPU VRAM headroom, comparable wall throughput and conservative stability thresholds. GUI/CLI reserve, report details and regression fixtures; local/Qt/live acceptance pending.
- Quality-first Pareto ranking in completed experiment queues, with explicit incomplete-evidence and tradeoff states; no automatic profile changes. STRATA engine identity and repeated-run acceptance pending.
- Optional measured Kotlin long-context ladder up to 128K, per-tier quality and API usage checks, passport and queue reports; hardware acceptance pending.
- Sequential queues of 2–12 distinct variants of a single profile; individual reports and a combined manifest; fail-closed stop on ambiguous release. Live hardware and latest Qt acceptance pending.
- Windows runtime port remains a separate compatibility task.


## Unreleased — Pi/OpenCode MCP agent tools
- Add one dependency-free local stdio MCP server exposing NVIDIA SkillSpector and Open Code Review to Pi and OpenCode sessions launched by AI Model Lab.
- Bind OCR to the selected running local model and active workspace; return bounded structured review results to the agent.
- Restrict tool inputs to the workspace, reject symlink escapes, require user approval for SkillSpector OSV.dev lookups, and keep OCR read-only/local.
- Register MCP for Pi sessions through the existing Office Bridge extension and inject version-specific MCP configuration/permissions for OpenCode 1.x and 2.x.
- Add headless MCP protocol, path-security, client-config, extension approval and packaging tests plus RU/EN documentation.

**Provenance:** the commit history is reconstructed; entries describe observed
features/changes in the corresponding ZIP, not claims about original commit dates.

## Unreleased — visual model passports and MTP telemetry
- Add a dedicated Model Passports tab with per-profile configuration, backend/runtime version, measured generation and prompt throughput, VRAM/RAM peaks, power, temperature and verified context.
- Add historical run table, per-run telemetry charts and two-record comparison; distinguish missing measurements from zero values.
- Capture speculative-decoding draft/accepted-token counts from completion timings and per-run /metrics counter deltas when the selected backend exposes them.
- Add separate Benchmark v2 progress bars for all models, current model and current stage, plus elapsed time and ETA.
- Package the dashboard reader, add headless telemetry/report tests and Qt startup smoke assertions.

## Unreleased — Benchmark v2 integrated multi-profile runner
- Add one/multiple/all profile selection with sequential model startup, API verification, telemetry and safe cleanup of only benchmark-owned server processes.
- Add overall percentage progress and a replaceable live status line, separate from the append-only event log.
- Add Kotlin + DI generation/static analysis, trusted offline Gradle compilation, and opt-in bubblewrap runtime smoke testing.
- Increase default Kotlin generation allowance to 240 seconds and per-profile suite budget to 600 seconds; expose request/context/tool/profile limits in the UI.
- Add 4K text and 16K code-context recall, deterministic QA/log checks, local two-step tool calling and optional mmproj vision tests.
- Save per-model JSON, Markdown/CSV summaries and telemetry under data/reports; add headless regression tests and update installation/preflight packaging.

## Unreleased — installed build identification
- Show version and short installed Git commit hash at the lower-right edge of the main window; show full SHA and local-change marker on hover.
- Generate the build manifest during Linux installation from the actual source checkout, without changing user profiles or depending on Git at GUI runtime.
- Show `unknown` when commit provenance is unavailable (e.g., extracted source archive), never invent a SHA.
- Add headless regression tests and RU/EN documentation.

## Unreleased — standalone browser app windows
- Add a third per-service opening mode: standalone Chromium-family `--app=URL` window without browser controls, alongside tabs and regular browser windows.
- Keep the existing `window` preference semantics; select the default supported app browser without launching shell commands, and fail clearly if none is installed.
- Extend both service selectors, EN translations, RU/EN guides, and headless dispatch/preference regression tests.

## Unreleased — Pi Office Bridge
- Add optional observer extension for real Pi lifecycle, tool, and UI-wait events, using Agent Office's existing atomic inbox protocol.
- Auto-load in Pi launched through AI Model Lab, including isolated provider profiles; skip explicit load when the bridge is already present in the Pi extension directory.
- Add opt-in global Pi symlink install/status/uninstall without modifying Pi configuration or tool permissions.
- Ship offline bridge event-contract tests, optional Node.js verification, RU/EN setup guides, and packaging checks.

## Unreleased — one-click service opening
- Open WebUI and Agent Office with a single click: start stopped services, wait for HTTP readiness, then open the browser.
- Choose browser tab or separate window for each service; preferences persist in settings.json.
- Use the configured user-systemd WebUI unit, or a verified locally installed open-webui CLI when the unit is unavailable.
- Track and stop Lab-owned CLI WebUI processes on explicit stop/full exit, without touching external processes.
- Add headless service/browser tests, English translations and packaging checks.

## v3.10 — Verified full shutdown
- Add a fourth close-dialog option: Exit and stop all AI Model Lab-managed services.
- Include managed llama.cpp servers, Agent Office, ComfyUI, systemd-user WebUI, and custom services.
- Check termination outcomes; keep GUI open on failure; never kill external processes or independent Pi/OpenCode sessions.
- Apply PolyForm Noncommercial 1.0.0 to every reconstructed public-history commit and release tag.

## v3.9 — Custom services and licensing
- Unified the Start/Stop buttons for built-in WebUI, Agent Office, and ComfyUI services with state indicators.
- Added editable custom local service profiles, independent background processes, status checks and verified PID-based stopping.
- Added custom-service controls and initial noncommercial licensing documents (public history later normalized to PolyForm in every snapshot).

## v3.8 — Localization
- Added Russian/English language selector in the title area and JSON translation catalogs.
- Persisted language preference without restarting managed model servers.


## v3.7
- Highlight the selected model row with a persistent, contrasting background.
- Separate the client launch button from the Pi/OpenCode selector.
- Save per-model client preferences without starting the server.
- Add actionable missing-client/WebUI/Agent Office installation guidance.
- Add headless regression tests for the new UI flow and preference persistence.
- Replace private Android benchmark prompts with generic public examples in the public source package.

## v3.6
- Fix Qt CSS f-string escaping and add a pre-install regression check.
- Add preferred client per model and public-source templates/safeguards.

## v3.5
- Add client launcher for OpenCode/Pi routed to the selected model and port.
- Add local/isolated agent configuration and client workspace setting.

## v3.4
- Place compact add/clone/delete/edit controls under model lists.
- Add retention periods and manual deletion of old logs and reports.

## v3.3
- Add model GPU/port/PID columns, column dividers and persisted widths.
- Show only running instances under Management and allow GPU selection by UUID.
- Improve layout scrolling for narrower windows.

## v3.2
- Support independent llama.cpp processes by alias, port and GPU.
- Add system tray, status colors, clone action and tabbed profile editor.

## v3.1
- Introduce state-aware model action, scrollable model information and live logs.
- Add model editing and add/delete actions in GUI.

## v3.0
- Introduce Qt6/KDE GUI, hardware metrics, model/service management.
- Bundle benchmark runner, telemetry, Pi guard and report viewer.

## v2.1
- Split terminal menus into Tests and Management sections.
- Add individual service controls and Android benchmark/report actions.

## v2.0
- Consolidate model launches under a local AI management CLI.
- Add model profiles, menu, stop/status actions and quick performance checks.

## v1.0
- Create KDE shortcuts and Bash launcher for local llama.cpp model servers.
- Include simple state/stop actions, startup scripts and an installation README.

- EXP-10b: native STRATA executable identity from Control-owned process tree, SHA-256 before/after benchmark and conservative comparison of native experimental settings. Live acceptance pending.

- EXP-10c: rotating full experiment rounds (1–5), completed-sample median/min/max/sample SD, conservative cross-run quality dominance and GUI round progress. Unit/Qt/GPU acceptance pending.

- MON-02: background total/per-logical-CPU sampling, frequency sources, hwmon temperatures, bounded gap-aware history and CPU detail dialog. Unit/Qt/live acceptance pending.

- MON-03: bounded persistent SQLite resource archive, time-range views, CSV export and report-interval navigation; background I/O. Unit/Qt/live acceptance pending.

# Installation and use (English)

[Русский](INSTALL_RU.md) · [Home](../README.md)

## 1. Prepare the host

Primary target: **CachyOS / Arch Linux, KDE Plasma**. The GUI needs Linux, Bash, Python 3.11+ and PySide6 (or PyQt6). Git is needed to clone and update the checkout. Model execution needs a separately installed compatible backend; NVIDIA features need working drivers and `nvidia-smi`. This installer does not support Windows.

On CachyOS / Arch:

```bash
sudo pacman -Syu --needed git python pyside6
python3 --version
python3 -c 'from PySide6.QtWidgets import QApplication; print("PySide6 OK")'
```

For NVIDIA, check `nvidia-smi`. Install [llama.cpp](https://github.com/ggml-org/llama.cpp) with the required compute backend or [STRATA](https://github.com/Niko1221/Strata) separately. The installer does not download model weights, drivers, engines or external clients. The GUI can open without a model.

## 2. Fresh installation from GitHub

Keep the source checkout separate from the installed application. The following example uses the current integration branch `dev` (Alpha, not a stable release). Commands work in Bash and Fish:

```bash
mkdir -p ~/Projects
cd ~/Projects
git clone --branch dev https://github.com/molluk/ai-model-lab-kde.git
cd ai-model-lab-kde
python3 release_preflight.py
bash ./install.sh
~/.local/bin/ai-model-lab
```

**Never run `install.sh` with sudo.** It installs for the current user without changing system packages. For a complete extracted source archive, run the last three commands from its root. The installer already runs the Python/CSS preflight; the full developer test suite is optional for end users.

| Purpose | Default path |
|---|---|
| Installed code | `~/AI/AI-Model-Lab` |
| Launcher | `~/.local/bin/ai-model-lab` |
| KDE application entry | `~/.local/share/applications/ai-model-lab-kde.desktop` |
| Profiles and settings | `~/.local/share/ai-model-lab` |
| Logs, reports and backups | `~/.local/share/ai-model-lab/data/` |

State respects `XDG_DATA_HOME`. The installer prints the actual paths. A desktop shortcut is also copied if a separate desktop directory exists; KDE may ask you to trust that shortcut. The absolute launcher path works without changing PATH.

To use a different installation directory (separate from source and state):

```bash
env AI_MODEL_LAB_HOME="$HOME/AI/AI-Model-Lab-custom" bash ./install.sh
```

Use the same destination on future updates. Leave `AI_LAB_STATE_DIR` unset for normal use; it is intended for isolated tests. Migration happens before code replacement; existing data takes priority and old copies are preserved. See [migration and recovery](SHARED_STATE.md).

## 2.1. First launch and verification

1. Open AI Model Lab from the KDE menu or the launcher above. Check the build SHA in the footer and the data path on Overview.
2. Open Settings → compute backends; verify the installed llama-server or STRATA CLI path. See [backend guide](BACKENDS_RU.md).
3. Add a model profile or import an existing GGUF with preview. See [model import](MODEL_IMPORT_RU.md). Set weights, backend, context, GPU and an unused local API port.
4. Launch one model and wait for readiness. Verify its actual API port (8080 is an example):

```bash
curl --fail --silent --show-error http://127.0.0.1:8080/health
curl --fail --silent --show-error http://127.0.0.1:8080/v1/models
```

These commands require curl; the model list should match the running runtime. Run a short GUI test and check that a report appears. Do not start several large models without checking VRAM/RAM. See [STRATA guide](STRATA_BENCHMARK.md) for STRATA-specific setup.

## 3. Set real paths

Open the installed application's **Models / Settings** tabs and set the actual location of your `.gguf` file, model context and API port. The example catalog is intentionally generic: paths such as `~/AI/models` may not exist. Point the application's `server_bin` setting in **`~/.local/share/ai-model-lab/models.json`** (or the actual XDG state directory) to your executable `llama-server`. The installed code directory is not the active configuration directory.

You may edit `models.json` as text while the GUI is fully closed. Before editing, make a backup; do not modify running profile settings without understanding the effect on the next launch.

## 4. Multiple GPUs or models

Find NVIDIA GPUs and their stable UUIDs:

```bash
nvidia-smi --query-gpu=index,name,uuid,memory.total --format=csv
```

In the model editor, choose a GPU UUID (preferred for identical cards) or CUDA index, and a free API port. Example: Blend Q4 → UUID of first GPU on `8080`; cloned Blend Q4 → UUID of second GPU on `8081`. The clone may reuse the same GGUF file. Each model instance is an independent process and uses its own memory. Multiple models on one GPU are possible only if memory resources permit.

## 5. Pi, OpenCode, Open WebUI and Agent Office

Install optional agents and UIs **separately using their upstream instructions**. In AI Model Lab, select Pi or OpenCode beside **Open in** to save the model preference. This does not start any client or model. Start the model first, wait until it is ready, then click **Open in**.

The client launcher targets the selected local API address and normally leaves your global client configuration untouched. When needed, an isolated Pi profile is created under `data/clients/`. The tools/permissions available to an agent are still governed by the agent itself.

When launched through AI Model Lab, Pi and OpenCode also receive the local `ai_model_lab_tools` MCP server. It exposes SkillSpector static scans (with user approval for OSV.dev lookups) and read-only Open Code Review using the selected local model. See [Agent tools](AGENT_TOOLS.md). Restart the client after updating AI Model Lab; unrelated standalone sessions are not modified.

**Open WebUI** is expected at `http://127.0.0.1:3000`. The integrated service start/stop operations depend on a suitable systemd-user service; a manually installed Open WebUI may require external setup. Agent Office and ComfyUI locations are configurable separately.

## 6. Benchmarks and reports

Use the **Tests** tab for API speed, numerical QA, synthetic long context, and sample Android tasks. Output is written under `data/reports`; logs under `data/logs`. See [benchmarks documentation](BENCHMARKS.md). Some Android agent runs require a configured Pi installation and a matching model endpoint/context. Read-only tool restrictions do not constitute an OS sandbox.

The old project-specific benchmark prompts are deliberately **not** included in the public release. Comparisons to old private benchmark runs are not equivalent.

## 7. Troubleshooting

- **No `PySide6`**: run `sudo pacman -Syu pyside6` and verify with the import command above.
- **`llama-server` not found**: set `server_bin` to the real compiled executable and confirm execute permissions.
- **GGUF not found**: choose the exact model file path; a wildcard matching multiple files is ambiguous.
- **Port busy**: give each active server a different TCP port. Do not kill unrelated processes merely to free a port.
- **No GPU / wrong GPU**: check `nvidia-smi` and the selected GPU UUID. An empty GPU selection means automatic behavior, not guaranteed single-device isolation.
- **Model cannot fit in VRAM**: lower context/GPU layers or use a smaller model; reduced memory usage can reduce speed.
- **Pi/OpenCode will not start**: install the chosen client, then verify its command is available in the GUI user's PATH. The model must be running first.
- **Something fails to launch**: run `~/.local/bin/ai-model-lab` from a terminal and inspect the app log directory. Share error text without credentials or local private files.

## 8. Upgrade, backup and uninstall

Finish tests, pause active agent sessions, stop managed runtimes and services normally, and exit the GUI completely (including the tray). From the example checkout:

```bash
cd ~/Projects/ai-model-lab-kde
git fetch origin
git switch dev
git pull --ff-only origin dev
python3 release_preflight.py
bash ./install.sh
~/.local/bin/ai-model-lab
```

For an existing checkout, use its actual path. If fast-forward fails, inspect local changes rather than resetting them. Reuse the same `AI_MODEL_LAB_HOME` if customized. A repeat installation should report `already_initialized`. Code and shortcuts update; shared profiles, favorites and reports are preserved. Verify the build SHA. If migration reports a conflict or uninitialized state, do not delete the marker or legacy files; see [SHARED_STATE.md](SHARED_STATE.md).

For an independent backup, copy the actual XDG state directory into a new private directory after stopping the processes. Example for the default path (Bash):

```bash
mkdir -p -m 700 ~/AI/backups
cp -a ~/.local/share/ai-model-lab "$(mktemp -d "$HOME/AI/backups/state-XXXXXXXX")/"
```

Backups can contain private configuration and logs; never commit them. The installer also saves selected code and configuration files under `data/backups/release-*`; these are not full state backups.

To uninstall, stop managed processes and exit the GUI. Manually remove only the installed application directory, `~/.local/bin/ai-model-lab`, `~/.local/share/applications/ai-model-lab-kde.desktop` and its desktop copy if present. Keep the separate XDG state for reinstalls; deleting it destroys profiles and reports. External engines, model weights and clients are not installed by this application. There is currently no automatic uninstall script.

## 9. Developer checks (optional for installation)

From the source checkout:

```bash
python3 release_preflight.py
python3 -m unittest discover -s tests -p test_installer_modules.py -v
python3 -m unittest discover -s tests -p test_state_migration.py -v
python3 ui_acceptance.py --qt
```

Manual acceptance: clean install under a separate user/isolated HOME, menu and terminal launch, first launch without a backend, upgrade preserving profiles/reports, correct SHA and no root-owned files. Check GPU and external clients separately. See the [roadmap](ROADMAP_RU.md) for status.

## Opening WebUI and Agent Office with one click

On the **Models** page, choose **In a browser tab**, **In a separate
browser window**, or **In a separate window without browser controls**
next to **Open WebUI** / **Open Agent Office**. Each service remembers its
own preference. The same controls appear under **Management** (including ComfyUI).
Existing `window` settings retain normal browser-window behavior.

Click **Open** once. If the service is stopped, AI Model Lab starts it, waits
for the local HTTP interface to respond, then opens the selected browser view.
If it already runs (including an external process), the application only opens
it; it does not take ownership of the external process.

**Open WebUI:** configure a `systemd --user` unit or install the
`open-webui` CLI. If the configured unit is missing, AI Model Lab can start an
existing CLI on loopback port 3000; it never downloads software automatically.
**Agent Office:** point `office_dir` at the folder containing `run.py`.
If its URL cannot be discovered from the managed process log, set `office_url`
to the actual local HTTP URL.

A new *tab* is requested through desktop browser integration; the browser's
own settings may change whether this reuses a window. A *regular browser window*
requires a supported installed browser (e.g. Firefox, Chromium or Brave) and
uses `--new-window`.

An *app window* omits tabs, the address bar, and browser navigation controls.
It launches a locally installed Chromium-family browser (Chromium, Google Chrome,
Brave, Vivaldi or Microsoft Edge) with `--app=http://127.0.0.1:<port>`.
This is a separate browser-powered web-app window, **not** a native KDE widget
or a browser plugin. Firefox-only installations need a supported Chromium-family
browser for this mode. If the requested mode cannot be launched, AI Model Lab
reports an error and never silently switches to another mode. The service
remains running.

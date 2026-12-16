# AI Model Lab — local AI workstation manager for KDE

**English** · [Русский](docs/README_RU.md) · [Documentation](docs/INDEX.md) · [Changelog](docs/CHANGELOG.md)

AI Model Lab is an experimental desktop application built with **Python and Qt6** for launching, monitoring and testing local language models on Linux. It manages independent [llama.cpp](https://github.com/ggml-org/llama.cpp) servers and integrates optional AI clients and services.

> **Status: Alpha / experimental.** Primarily developed for CachyOS / Arch Linux with KDE Plasma. Other Linux desktops and GPU configurations need validation. This project does **not** bundle model weights, llama.cpp or external AI clients.

## Current development

The `dev` branch is the integration branch. The redesigned Qt UI is enabled by default (set `AI_LAB_UI_PREVIEW=0` for classic mode). Both an installed copy and a checkout use the same private XDG state directory, normally `~/.local/share/ai-model-lab`. See [shared state and migration](docs/SHARED_STATE.md) before upgrading.

Native STRATA launch plans, experimental overrides and sequential Benchmark v2 queues are implemented; live STRATA acceptance is pending. See [STRATA tests](docs/STRATA_BENCHMARK.md) and [roadmap](docs/ROADMAP_RU.md).

## Features

- **LLM profiles:** add, edit, clone and remove GGUF configurations; adjust context, sampling, CPU/GPU offload, KV cache and multimodal settings. Preview/import locally available GGUFs from both `Censored` and `Uncensored` directories without changing existing profiles ([guide](docs/MODEL_IMPORT_RU.md), Russian).
- **Multiple independent servers:** assign a port and NVIDIA GPU index/UUID per profile; run more than one model simultaneously when hardware resources permit. Each profile can select an independent llama.cpp backend with isolated dynamic-library paths ([backend guide](docs/BACKENDS_RU.md), Russian).
- **Local monitoring:** GPU load, VRAM, RAM, process status, live logs and benchmark history.
- **AI clients and agent tools:** open a running model with **Pi** or **OpenCode**. AI Model Lab attaches a local MCP server with NVIDIA SkillSpector and Open Code Review tools, bound to the selected model and workspace ([guide](docs/AGENT_TOOLS.md)). Optional [Pi Office Bridge](docs/PI_OFFICE_BRIDGE.md) displays actual Pi sessions in Agent Office.
- **Services:** manage compatible Open WebUI, Agent Office and ComfyUI setups, or add custom local services. Open each built-in web UI in a browser tab, regular window, or standalone Chromium-style app window without browser controls.
- **Image tools:** experimental local [Unlimited-SVG image-to-SVG](docs/IMAGE_TO_SVG_RU.md).
- **Agent and Skill benchmark:** controlled local comparison of baseline, role instructions and selected Skill text ([guide](docs/BENCHMARKS_RU.md)).
- **Benchmarks v2:** run one, several or all model profiles sequentially; compare generation speed, QA, 4K/16K context recall, Kotlin + DI, tool calling and optional vision. Live overall/model/stage progress, elapsed time and ETA are built in.
- **Model passports:** a dedicated visual tab with per-profile configuration, generation/prompt speed, VRAM/RAM peaks, power, temperature, verified context, MTP acceptance, telemetry charts, run history and two-run comparison. Missing measurements remain explicitly unavailable.
- **Localization:** Russian and English UI; translation catalogs are extendable.
- **Build identification:** footer shows the application version and exact installed Git commit (full SHA on hover).
- **KDE system tray:** close the GUI while keeping managed servers running, or explicitly stop all owned services when exiting.

Separate models can share a GPU **only if sufficient VRAM/RAM is available**. GPU memory is not automatically pooled, and simultaneous execution is not a guarantee that both models will fit.

## Requirements and quick start

- Linux with **Python 3.11+** and Qt6 Python bindings (Arch/CachyOS package: `pyside6`).
- For inference: a separately installed [llama.cpp](https://github.com/ggml-org/llama.cpp) `llama-server` with GGUF model(s), or a compatible installed STRATA runtime.
- For NVIDIA-specific features: working drivers, CUDA-compatible setup and `nvidia-smi`.
- Optional tools such as Pi, OpenCode, Open WebUI, Agent Office and ComfyUI must be installed separately.

Fresh installation on CachyOS / Arch Linux (development branch):

```bash
sudo pacman -Syu --needed git python pyside6
mkdir -p ~/Projects
cd ~/Projects
git clone --branch dev https://github.com/molluk/ai-model-lab-kde.git
cd ai-model-lab-kde
python3 release_preflight.py
bash ./install.sh
~/.local/bin/ai-model-lab
```

Run the installer without sudo. The installer uses `~/AI/AI-Model-Lab` by default and preserves existing profiles and reports during upgrades. Set GGUF and `llama-server` paths in the application before first use.

**Installation guides:** [English](docs/INSTALL.md) · [Русский](docs/INSTALL_RU.md)

## Documentation

All guides and release history are under **[`docs/`](docs/INDEX.md)**:

- [Documentation index (EN / RU)](docs/INDEX.md)
- [Development roadmap / План работ](docs/ROADMAP_RU.md)
- [Installation and troubleshooting](docs/INSTALL.md) · [Установка и диагностика](docs/INSTALL_RU.md)
- [Agent tools (Pi / OpenCode)](docs/AGENT_TOOLS.md) · [Benchmarks and safety](docs/BENCHMARKS.md) · [Model passports](docs/MODEL_PASSPORTS_RU.md) · [Localization / Локализация](docs/LOCALIZATION.md)
- [Contributing](docs/CONTRIBUTING.md) · [Security](docs/SECURITY.md)
- [Changelog](docs/CHANGELOG.md) · [Git history provenance](docs/HISTORY_PROVENANCE.md)
- [License history](docs/LICENSING_HISTORY.md) · [Licensing guide](docs/LICENSING_GUIDE.md)

## Development

```bash
python3 release_preflight.py
python3 -m unittest discover -s tests -v
```

Automated tests do not replace validation of the real KDE UI, GPU drivers or CUDA inference.

## Security and privacy

The local Git checkout and installed application must not include private `models.json`, `settings.json`, `services.json`, API tokens, `data/` logs/reports, chat histories, private Android projects or GGUF weights. Pi/OpenCode tool restrictions do **not** provide OS-level filesystem isolation. Do not expose local HTTP APIs to untrusted networks without independent authentication and isolation. See [Security](docs/SECURITY.md).

## License and attribution

Copyright © 2026 **molluk and AI Model Lab contributors**.

Distributed under **[PolyForm Noncommercial License 1.0.0](LICENSE)**; see [NOTICE](NOTICE) and [licensing history](docs/LICENSING_HISTORY.md). **Commercial use requires separate permission from the rightsholder(s).** This is **source-available, not OSI-defined Open Source**.

The public Git history is reconstructed from release archives and disclosed as such in [HISTORY_PROVENANCE.md](docs/HISTORY_PROVENANCE.md). Separately supplied older copies may retain the rights originally granted to their recipients.

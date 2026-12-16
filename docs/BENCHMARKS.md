# AI Model Lab Benchmark v2

Current Linux development uses shared XDG state (`~/.local/share/ai-model-lab` by default). Native STRATA launch plans and sequential experiment queues are documented in [STRATA_BENCHMARK.md](STRATA_BENCHMARK.md). Live queue acceptance is pending.

Benchmark v2 is integrated into the **Tests** tab. It can test one profile, any checked subset, or all configured model profiles.

## Execution model

- Profiles run **sequentially**, one server at a time. This avoids VRAM contention and makes model-to-model measurements more comparable.
- If a matching server is already healthy on the profile's configured port, the benchmark reuses it and leaves it running.
- If the benchmark starts a server itself, it stops only that exact child process after the profile finishes. Other AI Lab servers and unrelated processes are never stopped.
- A port occupied by a different model is treated as a conflict; the process is not touched.
- The progress bar reports overall completion. The status line below it is updated in place every second; it is not appended to the text log.
- Each profile has a separate report directory and telemetry CSV.

## Test suites

| Suite | What it measures |
|---|---|
| Warm-up | API readiness and first response |
| Speed | Two repeatable generation requests; output tokens, wall time and tokens/s |
| QA / logic | Deterministic arithmetic, logic and instruction-following checks |
| Kotlin + DI | Multi-module Kotlin/JVM project generation, required-file and architecture checks, Gradle compilation, optional isolated runtime smoke test |
| Text context 4K | Retrieval of facts placed at different positions in a synthetic context |
| Code context 16K | Retrieval of factory, implementation, call-chain and DRM facts from a synthetic Kotlin code context |
| Logs | Root-cause and action extraction from a deterministic Android playback log |
| Tool Calling | Two-step local function-call flow using deterministic fake episode/stream functions |
| Vision | Four-quadrant image recognition; runs only when a valid `mmproj` is configured |

Context fixtures are approximate by character count. The actual `prompt_tokens` reported by the server are recorded for every request. Context acceptance is not proof of perfect attention or recall.

## Default time limits

| Limit | Default |
|---|---:|
| Ordinary API request | 60 s |
| Speed request | 90 s |
| Kotlin + DI generation | **240 s** |
| Kotlin + DI Gradle compilation | 120 s |
| Context request | 120 s |
| One Tool Calling request | 90 s |
| Per-profile test budget | **600 s** |
| Model startup | 180 s |

The per-profile budget covers the test suites after server startup. A suite that cannot start within the remaining budget is marked `SKIPPED_BUDGET`; a request timeout is recorded separately. Limits can be adjusted in the Tests tab.

## Kotlin + DI safety and verification

- The model must return a JSON file map. A Markdown code-fence parser is retained as a fallback.
- The model's Gradle build files are saved and inspected, but **never executed**.
- Compilation uses a benchmark-owned, trusted Gradle build script and the extracted Kotlin source files.
- Gradle is offline by default. If Koin/Kotlin artifacts are not already cached, the report records `DEPENDENCY_UNAVAILABLE`; no network request is made.
- The checkbox **Allow Gradle to download dependencies** explicitly opts in to Maven/Gradle network access.
- Running generated Kotlin is a separate opt-in. Runtime checks are attempted only through `bubblewrap` (`bwrap`) with network namespaces disabled. If the sandbox is unavailable, generated code is not executed and the report says so.
- Runtime smoke checks cover DI construction plus `hello()`, initial `Idle`, `play()` → `Playing`, and `pause()` → `Paused`.

This distinction is intentional: static indicators are not a compilation result, compilation is not a runtime result, and a timeout is not the same as a failed implementation.

## Reports

Reports are stored locally under:

`data/reports/benchmark_v2_<timestamp>_<pid>/`

- `summary.json` — full run metadata and all model results
- `summary.md` — detailed Russian-language report with comparison and per-profile results
- `overview.csv` — spreadsheet-friendly model comparison
- `models/<profile>/summary.json` — per-profile result
- `models/<profile>/summary.md` — human-readable model report
- `models/<profile>/telemetry.csv` — GPU, VRAM, power, temperature and RAM samples
- `models/<profile>/suites/` — individual suite results
- `models/<profile>/kotlin_di/` — generated answer, parsed files, Gradle log and optional runtime log

The original single-instance tests remain available for quick manual checks. Benchmark v2 does not replace or delete existing reports.

## Measured long-context ladder

Optional Benchmark v2 flag `--long-context-max` accepts 0, 32768, 65536, 98304 or 131072. The synthetic Kotlin workload checks seven facts and call-chain relationships. A passing tier requires API-reported input usage within 90–100% of the target (tier minus 2048 tokens), a completed answer and correct strict JSON. Unverified usage or completion stops escalation. This does not prove full physical context capacity or real repository quality. Hardware acceptance is pending.

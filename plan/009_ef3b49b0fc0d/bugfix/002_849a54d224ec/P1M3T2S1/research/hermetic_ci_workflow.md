# Research — P1.M3.T2.S1: pinned Linux native-editor hermetic CI leg

Verified live 2026-11-23 (nvim v0.12.6, node v24.22.0, uv 0.7.11, tokenizers 0.23.1; no `.github/workflows` exists).

## 1. The three legs the workflow must run (exact selectors — pinned from the contracts + live greps)

| Leg | Command (from repo root) | Opt-in gate today | Expected result |
|---|---|---|---|
| Raw tokenizer regression (P1.M1.T1.S1) | `.venv/bin/python -m pytest tests/test_prompt_engine.py -q -k raw_hf` | none — uses in-memory `tokenizers`, NO `importorskip` | **3 passed** (`…raw_hf_encoding_over_budget_applies_exact_newest_suffix` :555, `…raw_hf_count_proven_on_model_space_form` :604, `…raw_hf_short_seed_control` :622) |
| Neovim PTY journey (P1.M3.T1.S2) | `VT_NVIM_PTY=1 … pytest tests/test_native_editor_journeys.py -q -k neovim` | `skipif VT_NVIM_PTY!=1` OR `shutil.which("nvim") is None` (test file :35-36) | **1 passed** (skips without the env/binary) |
| Pi net-client journey (P1.M3.T1.S3, in flight) | `VT_PI_NET=1 … pytest tests/test_native_editor_journeys.py -q -k pi_net_client` | `skipif VT_PI_NET!=1` (S3 contract) | **1 passed** (spawns `node integrations/pi/test/journey-driver.ts` over `node:net`) |

**The skip trap:** both journeys SKIP (green) when the env is unset or the tool is missing. CI must
(a) set both env vars, (b) preflight the tools and FAIL on absence/version mismatch, and (c) assert
from the junit XML that **0 skipped** and the exact pass counts — otherwise a missing tool yields a
green job (explicitly forbidden by the item and hermetic_ci.md).

## 2. Dependencies — lightweight + locked (no `uv sync`, no ASR/CUDA stack)

`uv.lock` pins: `evdev` (:166), `pytest` (:665), `tokenizers` (0.23.1, :829). The harness imports
`voice_typing.daemon` → `key_listener` (evdev) + the pure modules; heavy ASR imports are deferred
(hermetic_ci.md §Evidence). Install exactly the three at their **locked versions** (parsed from
`uv.lock` with stdlib `tomllib` on Python 3.12) into a fresh `uv venv`. evdev builds a C extension
from sdist on Linux → runner needs `build-essential` (gcc) + the Python headers `actions/setup-python`
ships. NO `uv sync` (pulls torch/ctranslate2/CUDA wheels), NO model download, NO `install.sh`.

## 3. Pinned tools

- Python: `requires-python = ">=3.12,<3.13"` (pyproject :8) → `actions/setup-python` with `3.12`.
- Node: v24.22.0 (Pi adapter pin; loads `.ts` natively) → `actions/setup-node` `node-version: 24.22.0`; preflight asserts `node --version` == `v24.22.0`.
- Neovim: official `v0.12.6` release asset `nvim-linux-x86_64.tar.gz` (x86_64, no AppImage/FUSE). Verify the archive digest against the **published** release checksum, then assert `nvim --version` prints `v0.12.6` (hermetic_ci.md: "Verify the archive digest from the pinned release and assert the version in CI"). The digest is pinned as a workflow env constant filled at preflight from the release's published `shasum.txt` — never computed in CI from the same download (circular).

## 4. Boundedness laws (hermetic_ci.md §Boundaries + AGENTS.md two-timeout rule)

- Job-level `timeout-minutes` + EVERY command under GNU `timeout -k <grace> <N>s` (kill-after backstop).
- Never bare `pytest` (full discovery would touch GPU suites); never `install.sh`, systemd
  `start/stop`, hardware E2E scripts (`test_idle_and_gpu.sh`, `e2e_virtual_mic.sh`), mic/CUDA/desktop.
- `-p no:cacheprovider` (no tree pollution), `--junitxml` under `$RUNNER_TEMP`, `-rsx` to surface skips.
- The harness isolates `XDG_RUNTIME_DIR`/`HOME` (short 0700 temp paths for the UNIX socket limit) and
  reaps its process groups in `finally` (native_editor_harness.py :247-253, :297-300, :322-325); the
  nvim PTY has a 60 s watchdog → SIGKILL. CI adds only the outer timeouts.

## 5. Workflow shape (`.github/workflows/native-editor-hermetic.yml`)

`on: pull_request` + `push: branches: [main]`; `permissions: contents: read`; `concurrency`
cancel-in-progress; one job `native-editor-hermetic` on `ubuntu-latest`, `timeout-minutes: 20`;
steps: checkout → setup-uv → setup-python 3.12 → setup-node 24.22.0 → apt build-essential →
install pinned nvim (+digest +version assert) → tool preflight (python/node/nvim/uv) → venv + the
three locked deps → leg 1/2/3 each under `timeout -k 30s 300s` → junit gate (0 skipped; 3/1/1 passed)
→ upload junit (bounded, `if: always()`) → cleanup. Actions pinned by major tag now; pin to commit
SHAs at preflight (noted, non-blocking). The file header carries the **local-equivalent commands**
(the reproducible tool setup + the three leg commands) — the artifact P1.M3.T3.S1 documents (Mode B).

## 6. Local validation of this task (what "verify both journeys and the focused tokenizer regression
in a local equivalent bounded run" means here)

Run, from the repo root, each under its timeout: the tokenizer leg (3 passed), the Neovim leg
(1 passed; ~10-60 s), the Pi leg (1 passed once S3 lands; until then it is deselected-absent → the
`-k pi_net_client` selection collects 0 → treat as a RED gate, re-run after S3). Plus a YAML syntax
check (`python -c "import yaml"` if PyYAML is present, else `ruby`/`nvim -l`? — fall back to
`actionlint` if installed; otherwise the `yaml.safe_load` path). `git status --short` == the one new file.

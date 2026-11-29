# PRP — P1.M3.T2.S1: Add the pinned Linux native-editor workflow (hermetic CI leg)

## Goal

**Feature Goal**: Add `.github/workflows/native-editor-hermetic.yml` — a required-in-workflow Linux leg
that runs the three real-stack legs hermetically on every PR/push: the **raw tokenizer regression**
(P1.M1.T1.S1), the **real Neovim PTY journey** against the production `ControlServer` (P1.M3.T1.S2),
and the **real Pi client over `node:net`** (P1.M3.T1.S3) — with minimally scoped permissions, pinned
tools (Python 3.12, Node 24.22.0, official Neovim v0.12.6 tarball with digest + version assertion),
only the three locked lightweight deps (`pytest`/`evdev`/`tokenizers` at their `uv.lock` versions),
explicit enablement (`VT_NVIM_PTY=1`, `VT_PI_NET=1`), missing-tool FAILURE, a skip-is-failure junit
gate, a job deadline plus inner GNU `timeout -k` on every command, and NO ASR/model install, no
hardware/audio/desktop jobs, no full pytest discovery. The file header carries the reproducible
local-equivalent commands for P1.M3.T3.S1 (Mode B docs).

**Deliverable** (ONE new file; nothing else changes):
`.github/workflows/native-editor-hermetic.yml` — verbatim in Implementation Blueprint → Task 2
(one preflight-filled constant: `NVIM_SHA256`, read from Neovim's published release checksum).

**Success Definition**:
- (a) YAML parses; triggers on `pull_request` + `push` to `main`; `permissions: contents: read`;
  `concurrency` cancel-in-progress; `timeout-minutes: 20`; every run command under `timeout -k`.
- (b) Tool preflight FAILS the job on a missing/mismatched python (3.12), node (v24.22.0), nvim
  (v0.12.6) or uv; the Neovim tarball digest is verified against the pinned published checksum and
  `nvim --version` asserted.
- (c) Dependencies: fresh `uv venv` + exactly `pytest`, `evdev`, `tokenizers` at `uv.lock` versions
  (parsed with stdlib `tomllib`); NO `uv sync`, NO `install.sh`, NO model prefetch.
- (d) Legs: `-k raw_hf` → 3 passed; `VT_NVIM_PTY=1 … -k neovim` → 1 passed; `VT_PI_NET=1 … -k
  pi_net_client` → 1 passed; each under `timeout -k 30s 300s`, `-p no:cacheprovider`,
  `--junitxml` under `$RUNNER_TEMP`.
- (e) The junit gate step FAILS on any `<skipped>` or a passed-count below 3/1/1 (a missing tool can
  never produce a green job).
- (f) Local equivalent (repo root, each bounded): the tokenizer leg → 3 passed; the Neovim leg →
  1 passed; the Pi leg → 1 passed once P1.M3.T1.S3 lands (0 collected before → RED gate, re-run).
- (g) `git status --short` shows exactly `?? .github/workflows/native-editor-hermetic.yml`.

## User Persona

**Target User**: the maintainer (and P1.M3.T3.S1, which documents the leg) — CI must prove both
shipped editor clients and the tokenizer fix against the production socket on every change, without
a GPU, mic, desktop or model cache.

**Use Case**: A PR touches `daemon.py`'s owner pump, the Lua adapter or the Pi client → the workflow
spins a private `ControlServer` on a canonical private XDG socket, drives real nvim on a PTY and the
real Pi `NativeSessionClient` via node, and fails on any skip or regression.

**Pain Points Addressed**: No tracked CI exists; the real-editor journeys opt in via env and SKIP
(green) without tools — exactly how a protocol-level gap (bug-hunt BUG-002) stayed invisible. This
leg makes both journeys and the raw-HF tokenizer regression mandatory and bounded.

## Why

- PRD hunt recommendation: "Add a hermetic CI leg that runs the real Neovim adapter (PTY) and the real
  Pi client against the production ControlServer … the harness … immediately exposed a protocol-level
  gap that fake-peer journeys cannot see."
- hermetic_ci.md §Boundaries: both cases mandatory (missing pinned tools FAILS, not skip-only green),
  runner deadline + GNU timeout with kill-after, bounded per-operation reads/joins, no model cache/
  mic/CUDA/desktop/live socket.
- P1.M3.T3.S1 (Mode B) needs a reproducible command/tool setup to document — this task produces it.

## What

One GitHub Actions workflow (verbatim below). Scope guards: it runs ONLY the three legs (no full
`pytest`), never calls systemd/`install.sh`/hardware scripts, installs no ASR stack, and changes no
test or source file (the journeys already reuse the harness's private fake host/mic/media and typing
tripwires — no new mocks).

### Success Criteria

- [ ] The workflow exists, parses, and has the triggers/permissions/concurrency/deadline above.
- [ ] Tools pinned + asserted (python 3.12.x, node v24.22.0, nvim v0.12.6 via verified tarball).
- [ ] Exactly the three locked deps installed; `uv.lock` versions parsed with `tomllib`.
- [ ] Three legs run with explicit env enablement under `timeout -k 30s 300s`; junit written.
- [ ] Junit gate: 0 skipped, passed ≥ 3/1/1, else the job fails.
- [ ] Local bounded runs green for the tokenizer + Neovim legs (Pi leg after S3).
- [ ] Only the one new file in `git status --short`.

## All Needed Context

### Context Completeness Check

_Pass._ The research note pins the exact leg selectors + opt-in gates + the skip trap, the locked dep
names/versions source, the tool pins, the boundedness laws, and the local validation; the Blueprint
carries the verbatim workflow with one preflight-filled constant.

### Documentation & References

```yaml
# MUST READ — the laws + evidence for this leg (boundaries/acceptance section is the spec)
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/hermetic_ci.md
  why: "No tracked CI; small env (evdev/pytest/tokenizers at uv.lock versions) instead of uv sync;
        official v0.12.6 nvim-linux-x86_64.tar.gz (verify digest, assert version); Node 24.22.0 pinned;
        canonical private XDG socket; mandatory cases (missing tools FAIL), runner deadline + GNU
        timeout kill-after + bounded ops; no model cache/mic/CUDA/desktop/hardware scripts."
  section: "'Evidence and scope' + 'Proposed boundaries and acceptance' (the last paragraph is the CI law)."

# MUST READ — the Neovim leg contract (selector, env gate, skip rule, bounds)
- file: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M3T1S2/PRP.md
  why: "`VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim`
        → 1 passed; without the env or nvim → 1 skipped (skipif at tests/test_native_editor_journeys.py:35-36);
        marker `native_editor`; nvim watchdog 60 s → SIGKILL."

# MUST READ — the Pi leg contract (in flight; selector + env gate)
- file: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M3T1S3/PRP.md
  why: "`VT_PI_NET=1 timeout 300 … -k pi_net_client` → 1 passed; spawns `node integrations/pi/test/journey-driver.ts`
        (own process group, private env) with Node 24 TS support; `-k neovim`/`-k pi_net_client` select exactly one case each."
  critical: "Until S3 lands the `-k pi_net_client` selection collects 0 → the junit gate fails (correct: RED until the contract lands)."

# MUST READ — the raw tokenizer regression (selector + the no-skip rule)
- file: tests/test_prompt_engine.py
  why: "The three raw-HF tests (:555, :604, :622; `-k raw_hf`) build an in-memory `tokenizers.Tokenizer`
        — no HF cache, NO importorskip (CI must RUN them). tokenizers 0.23.1 is locked in uv.lock (:829)."

# MUST READ — the opt-in/skip rules + bounds (live)
- file: tests/test_native_editor_journeys.py
  why: ":11-13 the select commands + 'CI makes it mandatory and asserts the pinned Neovim version';
        :35-36 the two skipifs (env unset / nvim absent) — why the junit gate must assert 0 skipped."
- file: tests/native_editor_harness.py
  why: ":247-253 isolates XDG_RUNTIME_DIR/HOME; :272 private ControlServer; :297-300/:322-325 reaps children;
        :106-109 the harness budgets (start 10 s, state 3 s, join 5 s). CI only adds OUTER timeouts."

# MUST READ — the locked versions source
- file: uv.lock
  why: "`evdev` (:166), `pytest` (:665), `tokenizers` (:829) — the workflow parses name→version with
        stdlib tomllib and installs exactly those pins."
- file: pyproject.toml
  why: "`requires-python = \">=3.12,<3.13\"` (:8) → setup-python 3.12."
```

### Current Codebase tree (excerpt)

```bash
.github/workflows/            # ABSENT today — this task creates it with ONE file
tests/test_prompt_engine.py                      # raw_hf regression (3 tests, in-memory tokenizers)
tests/test_native_editor_journeys.py             # neovim PTY journey (S2) + pi_net_client journey (S3, in flight)
tests/native_editor_harness.py                   # the private ControlServer / fake host / tripwires fixture
integrations/pi/test/journey-driver.ts           # S3's node driver (real NativeSessionClient over node:net)
integrations/neovim/tests/journey_pty.lua        # S2's in-editor driver (shipped adapter, true PTY)
uv.lock                                          # the pinned versions the workflow reads
```

### Desired Codebase tree

```bash
.github/workflows/native-editor-hermetic.yml   # NEW — the required-in-workflow Linux leg (verbatim below)
# NOTHING ELSE. No test/source/README changes (docs are P1.M3.T3.S1, Mode B).
```

### Known Gotchas

```python
# CRITICAL #1 — THE SKIP TRAP. Both journeys SKIP (green) when VT_NVIM_PTY/VT_PI_NET is unset or the
#   binary is missing (skipif, test_native_editor_journeys.py:35-36). CI must (a) set both env vars,
#   (b) preflight the tools and FAIL on absence/mismatch, and (c) parse the junit XML and FAIL on any
#   <skipped> or passed < expected. Never rely on pytest's exit code alone (a skipped test exits 0).

# CRITICAL #2 — NO uv sync. `uv sync` installs the FULL ASR/CUDA stack (torch, ctranslate2, nvidia
#   wheels) — forbidden. Install ONLY pytest/evdev/tokenizers at their uv.lock versions via
#   `uv pip install` into a fresh `uv venv` (versions parsed with stdlib tomllib on Python 3.12).

# CRITICAL #3 — NEVER BARE `pytest`. Full discovery would collect the GPU/audio suites
#   (test_feed_audio, cuda_check, …). Run the three explicit selectors only.

# CRITICAL #4 — TWO-TIMEOUT DISCIPLINE (AGENTS.md). Job `timeout-minutes: 20` + EVERY run command
#   wrapped in `timeout -k 30s <N>s` (kill-after backstop). The harness/nvim watchdogs bound the
#   inner operations; CI adds the outer bound.

# CRITICAL #5 — THE NVIM DIGEST IS PINED FROM THE PUBLISHED CHECKSUM, NOT COMPUTED IN CI. At
#   preflight fetch the v0.12.6 release's published shasum file, copy the nvim-linux-x86_64.tar.gz
#   line into env.NVIM_SHA256, and the workflow verifies `sha256sum -c` against it + asserts
#   `nvim --version` prints v0.12.6. Computing the digest from the same download is circular.

# CRITICAL #6 — THE PI LEG IS RED UNTIL P1.M3.T1.S3 LANDS. `-k pi_net_client` collects 0 today →
#   the junit gate fails (correct — the workflow is required-in-workflow; it must not pass vacuously).
#   Local validation: run it after S3 lands; before that, expect "0 collected" and report it.

# CRITICAL #7 — ISOLATION IS THE HARNESS'S JOB; DO NOT REIMPLEMENT IT. The harness sets a short
#   0700 XDG_RUNTIME_DIR/HOME (UNIX socket path limit), a private canonical control.sock, fake
#   host/mic/media + typing tripwires, and reaps process groups in finally. The workflow adds no
#   desktop env, no DISPLAY/WAYLAND_DISPLAY, no systemd, no hardware scripts.

# CRITICAL #8 — MINIMAL PERMISSIONS + PINNED ACTIONS. `permissions: contents: read`; actions by
#   major tag in the file; preflight: pin each to its commit SHA (hardening; non-blocking).

# GOTCHA #9 — BOUNDED LOGS. `-p no:cacheprovider` (no tree pollution), `--junitxml` under
#   $RUNNER_TEMP, `-rsx` to surface skips in the log, upload-artifact `if: always()` with a short
#   retention (7 days). Never dump the full log into the PRP.

# GOTCHA #10 — evdev BUILDS A C EXTENSION FROM SDIST on Linux: the runner needs gcc
#   (`apt-get install -y build-essential`); the Python headers come with actions/setup-python.
```

## Implementation Blueprint

### Data models and structure

Not applicable — one YAML workflow. Constants: `NVIM_VERSION: "0.12.6"`, `NVIM_SHA256: "<preflight:
the published shasum line for nvim-linux-x86_64.tar.gz>"`, `NODE_VERSION: "24.22.0"`, `PYTHON_VERSION:
"3.12"`, leg budgets `300s` with `-k 30s`.

### Implementation Tasks (ordered)

```yaml
Task 0: PREFLIGHT (read-only + one network fetch)
  - RUN (repo root):
      test ! -d .github/workflows && echo "ok: no workflows dir yet" || ls .github/workflows
      grep -nE "skipif|VT_NVIM_PTY|VT_PI_NET" tests/test_native_editor_journeys.py
      grep -nE "^def test_.*raw_hf" tests/test_prompt_engine.py          # 3 tests
      grep -nE '^name = "(evdev|pytest|tokenizers)"' uv.lock
      .venv/bin/python -c "import tomllib;print('tomllib OK')"            # the lock parser needs 3.11+
      curl -fsSL --max-time 30 https://github.com/neovim/neovim/releases/download/v0.12.6/shasum.txt \
        | grep nvim-linux-x86_64.tar.gz     # copy this line's digest into env.NVIM_SHA256
  - EXPECTED: 2 skipifs (env + which); 3 raw_hf tests; 3 locked names; a digest line. (If shasum.txt
    is absent for the tag, fall back to the release's `nvim-linux-x86_64.tar.gz.sha256sum` asset;
    if neither exists, record that in the PRP note and pin the digest computed from a one-time local
    download — flagged in the file header.)

Task 1: CREATE .github/workflows/native-editor-hermetic.yml — the Task 2 SOURCE verbatim, with
        env.NVIM_SHA256 filled from Task 0. Optionally pin actions to commit SHAs (Critical #8).

Task 2: VALIDATE — see the Validation Loop: YAML parse; the local bounded runs of the three legs
        (tokenizer 3 passed; neovim 1 passed; pi after S3); git status == the one new file.
```

#### Task 2 SOURCE — `.github/workflows/native-editor-hermetic.yml` (write verbatim; fill NVIM_SHA256)

```yaml
# .github/workflows/native-editor-hermetic.yml — the required-in-workflow Linux leg (P1.M3.T2.S1).
#
# Runs the three real-stack legs hermetically on every PR/push — NO GPU, mic, desktop, model cache
# or ASR install:
#   1. raw tokenizer regression  (tests/test_prompt_engine.py -k raw_hf)          — P1.M1.T1.S1
#   2. real Neovim PTY journey   (VT_NVIM_PTY=1 … -k neovim)                      — P1.M3.T1.S2
#   3. real Pi client over net   (VT_PI_NET=1 … -k pi_net_client)                 — P1.M3.T1.S3
# Both journeys SKIP (green) without their env/binary, so this workflow sets the env, FAILS on a
# missing/mismatched tool, and FAILS on any skipped test (junit gate). A missing tool can never
# produce a green job.
#
# LOCAL EQUIVALENT (from the repo root; GNU timeout is mandatory — AGENTS.md two-timeout rule):
#   uv venv .venv && uv pip install --python .venv/bin/python \
#     "pytest==$(.venv/bin/python -c 'import tomllib;print(next(p["version"] for p in tomllib.load(open("uv.lock","rb"))["package"] if p["name"]=="pytest"))')" \
#     "evdev==$(…evdev…)" "tokenizers==$(…tokenizers…)"          # or: .venv/bin/python -m pytest with the dev env
#   timeout -k 30s 300 .venv/bin/python -m pytest tests/test_prompt_engine.py -q -k raw_hf
#   VT_NVIM_PTY=1 timeout -k 30s 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim
#   VT_PI_NET=1   timeout -k 30s 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client
# Pinned tools: Python 3.12, Node v24.22.0, Neovim v0.12.6 (official nvim-linux-x86_64.tar.gz, digest
# verified against the published release checksum — env.NVIM_SHA256 below).
# Scope guards: only these three selectors (never bare `pytest`); never install.sh, systemd
# start/stop, or the hardware E2E scripts; the harness owns XDG/HOME isolation + process reaping.

name: native-editor-hermetic

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

concurrency:
  group: native-editor-hermetic-${{ github.ref }}
  cancel-in-progress: true

env:
  PYTHON_VERSION: "3.12"
  NODE_VERSION: "24.22.0"
  NVIM_VERSION: "0.12.6"
  # The published release checksum for nvim-linux-x86_64.tar.gz (release shasum.txt). Fill from the
  # published file — never compute it from the same download.
  NVIM_SHA256: "<PREFLIGHT: digest from https://github.com/neovim/neovim/releases/download/v0.12.6/shasum.txt>"
  LEG_TIMEOUT: "300s"

jobs:
  native-editor-hermetic:
    name: Native editor journeys (Neovim PTY + Pi net) + raw tokenizer
    runs-on: ubuntu-latest
    timeout-minutes: 20
    steps:
      - uses: actions/checkout@v4

      - uses: astral-sh/setup-uv@v5
        with:
          enable-cache: false

      - uses: actions/setup-python@v5
        with:
          python-version: ${{ env.PYTHON_VERSION }}

      - uses: actions/setup-node@v4
        with:
          node-version: ${{ env.NODE_VERSION }}

      - name: Install pinned Neovim (digest + version verified)
        run: |
          set -euo pipefail
          url="https://github.com/neovim/neovim/releases/download/v${NVIM_VERSION}/nvim-linux-x86_64.tar.gz"
          mkdir -p "$RUNNER_TEMP/nvim" && cd "$RUNNER_TEMP/nvim"
          curl -fsSL --retry 3 --max-time 120 -o nvim.tar.gz "$url"
          echo "${NVIM_SHA256}  nvim.tar.gz" | sha256sum -c -
          tar -xzf nvim.tar.gz --strip-components=1
          echo "$RUNNER_TEMP/nvim/bin" >> "$GITHUB_PATH"

      - name: Tool preflight (missing or mismatched tool FAILS the job)
        run: |
          set -euo pipefail
          py="$(python -c 'import sys;print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
          [ "$py" = "3.12" ] || { echo "FAIL: python $py != 3.12"; exit 1; }
          [ "$(node --version)" = "v${NODE_VERSION}" ] || { echo "FAIL: node $(node --version) != v${NODE_VERSION}"; exit 1; }
          nv="$(nvim --version | head -n1 | awk '{print $2}')"
          [ "$nv" = "v${NVIM_VERSION}" ] || { echo "FAIL: nvim $nv != v${NVIM_VERSION}"; exit 1; }
          command -v uv >/dev/null || { echo "FAIL: uv missing"; exit 1; }
          echo "preflight OK: python $py, node $(node --version), nvim $nv, uv $(uv --version | awk '{print $2}')"

      - name: Install the three locked lightweight deps (no uv sync, no ASR stack)
        run: |
          set -euo pipefail
          sudo apt-get update -qq && sudo apt-get install -y -qq build-essential >/dev/null
          uv venv .venv --python "${PYTHON_VERSION}"
          pins() { .venv/bin/python - "$1" <<'PY'
          import sys, tomllib
          name = sys.argv[1]
          with open("uv.lock", "rb") as fh:
              lock = tomllib.load(fh)
          print(next(p["version"] for p in lock["package"] if p["name"] == name))
          PY
          }
          for name in pytest evdev tokenizers; do
            uv pip install --python .venv/bin/python "${name}==$(pins "$name")"
          done
          .venv/bin/python -c "import pytest, evdev, tokenizers; print('deps OK')"

      - name: Leg 1 — raw tokenizer regression (P1.M1.T1.S1; never skipped)
        run: |
          set -euo pipefail
          timeout -k 30s "${LEG_TIMEOUT}" .venv/bin/python -m pytest tests/test_prompt_engine.py \
            -q -k raw_hf -p no:cacheprovider -rsx --junitxml="$RUNNER_TEMP/junit-tokenizer.xml"

      - name: Leg 2 — real Neovim PTY journey vs the production ControlServer (P1.M3.T1.S2)
        run: |
          set -euo pipefail
          VT_NVIM_PTY=1 timeout -k 30s "${LEG_TIMEOUT}" .venv/bin/python -m pytest \
            tests/test_native_editor_journeys.py -q -k neovim -p no:cacheprovider -rsx \
            --junitxml="$RUNNER_TEMP/junit-neovim.xml"

      - name: Leg 3 — real Pi client over node:net vs the production ControlServer (P1.M3.T1.S3)
        run: |
          set -euo pipefail
          VT_PI_NET=1 timeout -k 30s "${LEG_TIMEOUT}" .venv/bin/python -m pytest \
            tests/test_native_editor_journeys.py -q -k pi_net_client -p no:cacheprovider -rsx \
            --junitxml="$RUNNER_TEMP/junit-pi.xml"

      - name: Junit gate — 0 skipped and the exact pass counts (a skip is a failure)
        if: always()
        run: |
          .venv/bin/python - "$RUNNER_TEMP" <<'PY'
          import sys, pathlib, xml.etree.ElementTree as ET
          rt = pathlib.Path(sys.argv[1])
          expect = {"junit-tokenizer.xml": 3, "junit-neovim.xml": 1, "junit-pi.xml": 1}
          failed = False
          for name, minimum in expect.items():
              path = rt / name
              if not path.exists():
                  print(f"GATE FAIL: {name} missing (the leg did not run)"); failed = True; continue
              root = ET.parse(path).getroot()
              cases = list(root.iter("testcase"))
              skipped = [c for c in cases if c.find("skipped") is not None]
              errors = [c for c in cases if c.find("error") is not None or c.find("failure") is not None]
              passed = len(cases) - len(skipped) - len(errors)
              print(f"{name}: passed={passed} skipped={len(skipped)} failed={len(errors)}")
              if skipped:
                  print("GATE FAIL: skipped tests (a tool was missing or the env unset):",
                        [c.get("name") for c in skipped]); failed = True
              if errors or passed < minimum:
                  print(f"GATE FAIL: expected >= {minimum} passed"); failed = True
          sys.exit(1 if failed else 0)
          PY

      - name: Upload junit (bounded)
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: native-editor-junit
          path: ${{ runner.temp }}/junit-*.xml
          retention-days: 7
          if-no-files-found: ignore

      - name: Cleanup (no stray sockets/children)
        if: always()
        run: |
          pkill -KILL -f 'nvim|journey-driver' 2>/dev/null || true
          rm -rf "$RUNNER_TEMP"/junit-*.xml "$RUNNER_TEMP/nvim"
```

### Implementation Patterns & Key Details

```yaml
# PATTERN — explicit enablement + missing-tool failure (Critical #1):
run: |                      # preflight: assert python 3.12, node v24.22.0, nvim v0.12.6, uv present
# PATTERN — env-gated legs under GNU timeout with kill-after (Critical #4):
VT_NVIM_PTY=1 timeout -k 30s 300s .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim …
# PATTERN — skip-is-failure gate (Critical #1): parse junit; any <skipped> or passed < expected → exit 1
# PATTERN — locked lightweight deps (Critical #2): versions parsed from uv.lock with tomllib; no uv sync
```

### Integration Points

```yaml
CONSUMED (existing legs; unchanged):
  - tests/test_prompt_engine.py: "-k raw_hf (3 tests, in-memory tokenizers, no importorskip)"
  - tests/test_native_editor_journeys.py: "-k neovim (VT_NVIM_PTY=1) / -k pi_net_client (VT_PI_NET=1)"
  - tests/native_editor_harness.py: "private ControlServer + fake host/mic/media + typing tripwires + XDG/HOME isolation"
CONSUMED BY:
  - P1.M3.T3.S1 (Mode B): "documents the leg using the LOCAL EQUIVALENT header block of this workflow"
CI SURFACE:
  - trigger: "pull_request + push to main (make the check 'required' in branch protection — out of band)"
  - tools: "python 3.12 / node 24.22.0 / nvim 0.12.6 (verified tarball) / uv"
NO changes to tests, sources, pyproject, uv.lock, README (docs are P1.M3.T3.S1).
```

## Validation Loop

> FULL PATHS; GNU timeout on every leg (AGENTS.md). No GPU/mic/desktop/model is touched.

### Level 1: YAML parses

```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python -c "import yaml,sys; yaml.safe_load(open('.github/workflows/native-editor-hermetic.yml')); print('L1 YAML OK')" 2>/dev/null \
  || .venv/bin/python -c "import json,subprocess; print('PyYAML absent — fallback: ruby/nvim parse')" 
command -v actionlint >/dev/null && actionlint .github/workflows/native-editor-hermetic.yml && echo "L1 actionlint OK" || echo "L1 note: actionlint absent (YAML parse is the gate)"
```

### Level 2: Local equivalent bounded runs (the same commands the workflow runs)

```bash
cd /home/dustin/projects/voice-typing
timeout -k 30s 300 .venv/bin/python -m pytest tests/test_prompt_engine.py -q -k raw_hf -p no:cacheprovider -rsx      # 3 passed
VT_NVIM_PTY=1 timeout -k 30s 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim -p no:cacheprovider -rsx   # 1 passed (bash-tool ≥ 400)
VT_PI_NET=1   timeout -k 30s 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client -p no:cacheprovider -rsx  # 1 passed after S3; 0 collected before (RED gate)
# Expected: 3 / 1 / 1 passed, 0 skipped. A skip here means a tool is missing locally — fix the tool, not the test.
```

### Level 3: Lock-pin parser + digest verification dry run

```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python - <<'PY'
import tomllib
lock = tomllib.load(open("uv.lock", "rb"))
print({n: next(p["version"] for p in lock["package"] if p["name"] == n) for n in ("pytest", "evdev", "tokenizers")})
PY
curl -fsSL --max-time 30 -o /tmp/nvim.tar.gz https://github.com/neovim/neovim/releases/download/v0.12.6/nvim-linux-x86_64.tar.gz \
  && grep -n "NVIM_SHA256" .github/workflows/native-editor-hermetic.yml \
  && awk -F'"' '/NVIM_SHA256:/{print $2"  /tmp/nvim.tar.gz"}' .github/workflows/native-editor-hermetic.yml | sha256sum -c - ; rm -f /tmp/nvim.tar.gz
# Expected: the three versions print; "OK" from sha256sum (the pinned digest matches the real asset).
```

### Level 4: Scope guard

```bash
cd /home/dustin/projects/voice-typing
git status --short      # expect exactly: ?? .github/workflows/native-editor-hermetic.yml
grep -nE "uv sync|install\.sh|systemctl|test_idle_and_gpu|e2e_virtual_mic|^ *- pytest$|pytest -q$" .github/workflows/native-editor-hermetic.yml
# Expected: no matches (no full sync, no install/systemd/hardware scripts, no bare pytest).
```

## Final Validation Checklist

### Technical Validation
- [ ] YAML parses (Level 1); `on` pull_request + push main; `permissions: contents: read`; concurrency; `timeout-minutes: 20`.
- [ ] Every run command under `timeout -k`; legs write junit under `$RUNNER_TEMP`; `-p no:cacheprovider`.
- [ ] Tools pinned + asserted (3.12 / v24.22.0 / v0.12.6 + digest); only the three locked deps via `tomllib`-parsed `uv.lock` versions.
- [ ] Local bounded runs: tokenizer 3 passed; neovim 1 passed; pi 1 passed after S3 (RED before, by design).

### Feature Validation
- [ ] Junit gate fails on any `<skipped>` or passed < 3/1/1; preflight fails on missing/mismatched tools.
- [ ] No `uv sync`/ASR/model install, no hardware/audio/desktop jobs, no bare pytest, no systemd/install.sh.
- [ ] The harness's isolation/tripwires are reused (no new mocks); no test/source changes.

### Code Quality Validation
- [ ] Workflow reads top-down: install → preflight → deps → legs → gate → artifact → cleanup; comments name the owning tasks.
- [ ] Actions pinned by tag (SHAs optional hardening); minimal permissions; bounded artifact retention.

### Documentation & Deployment
- [ ] The header carries the LOCAL EQUIVALENT commands (P1.M3.T3.S1's Mode B source).
- [ ] Mark the check "required" in branch protection — noted for the maintainer, out of band.

## Anti-Patterns to Avoid

- ❌ Don't rely on pytest's exit code with env-gated journeys — a SKIP exits 0; gate on junit (0 skipped) (Critical #1).
- ❌ Don't `uv sync` or install the ASR/CUDA stack — three locked deps only (Critical #2).
- ❌ Don't run bare `pytest` or the hardware/E2E/systemd scripts (Critical #3/#7).
- ❌ Don't compute the nvim digest from the same download — pin the published checksum (Critical #5).
- ❌ Don't "fix" the Pi leg's pre-S3 RED by deselecting it or lowering the gate — it is required-in-workflow (Critical #6).
- ❌ Don't reimplement XDG/HOME isolation or process reaping in the workflow — the harness owns them (Critical #7).
- ❌ Don't grant write permissions or use `pull_request_target` ( Critical #8).
- ❌ Don't edit tests/sources/README/pyproject/uv.lock — docs are P1.M3.T3.S1.

---

**Confidence Score: 8.5/10** — the leg selectors, env gates, skip trap, locked versions and tool pins
are verified live; the workflow is a single self-contained YAML with boundedness laws encoded; local
equivalents are executable now. −1.5: (a) the nvim digest must be fetched at preflight (the exact
`shasum.txt` asset name for the tag is the one unverified fact, with a stated fallback); (b) the Pi
leg is RED until the parallel P1.M3.T1.S3 lands — by design, but it means the workflow cannot be
shown fully green in this task's local run.

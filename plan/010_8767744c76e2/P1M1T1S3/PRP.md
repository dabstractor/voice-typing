name: "P1.M1.T1.S3 — Run the three CI legs locally"
description: >

---

## Goal

**Feature Goal**: Re-establish the "known-good" record for the three CI legs that the round-004 fix commit (`62ac79a`) never observed, by running them **exactly as `.github/workflows/native-editor-hermetic.yml` runs them** — at HEAD, from the repo root, under the two-timeout rule — proving the workflow's gate (**"0 skipped and the exact pass counts"**) holds locally, and proving **specifically** that the round-004 focus fix (`voice_typing/focus.py` `nvim_processes`/`resolve` editor counting) did not regress the real-editor journeys. Record the measured counts in `plan/010_8767744c76e2/architecture/regression_baseline.md`. Fix only NEW failures traceable to round-004 (none expected — all three legs were verified green during this PRP's research).

**Deliverable**: One appended, dated entry — "P1.M1.T1.S3 — CI legs (native-editor-hermetic)" — under **"## Results appended by implementing subtasks"** in `regression_baseline.md`: actual HEAD, the three exact commands, passed/deselected/skipped counts, durations, exit codes, the warnings inventory, the tool versions, the stray-process check result, the explicit round-004 non-regression statement (evidence: `test_neovim_hotkey_focus_journey` passed), and "fixes: none" (or each fix with file:line). Plus — only if a leg is red — the minimal root-cause fix with its own targeted test.

**Success Definition**:
- (a) Leg 1 `… -k raw_hf` → **3 passed, 0 skipped** (CI minimum 3). Leg 2 `VT_NVIM_PTY=1 … -k neovim` → **2 passed, 0 skipped** (CI minimum 1; `-k neovim` collects the PTY production-stack journey AND the hotkey-focus journey). Leg 3 `VT_PI_NET=1 … -k pi_net_client` → **1 passed, 0 skipped** (CI minimum 1). All exit 0.
- (b) The gate logic (skipped = failure; passed ≥ minimum) is replayed locally against junit XML from each leg and PASSES.
- (c) `regression_baseline.md` has the S3 entry with every field above; the research rows and S1/S2 entries are byte-identical (append-only).
- (d) No NEW `nvim`/`node` process survives the legs; the operator's pre-existing nvim processes are untouched.
- (e) `git diff --name-only` shows no source changes (unless a NEW round-004 regression was fixed — not expected).

> **Research-verified truth (this PRP's author, HEAD `939f2c2`, 2026-12-16):** leg 1 `3 passed, 57 deselected in 0.03s`; leg 2 `2 passed, 1 deselected, 2 warnings in 17.15s`; leg 3 `1 passed, 2 deselected, 1 warning in 7.52s`; all exit 0; **0 skipped**. Total ≈ 25 s wall. The implementer re-runs to confirm at the CURRENT HEAD (S1/S2 may have landed fixes since) and transcribes.

## User Persona

**Target User**: Every later subtask in round 010 (the T11 coverage audits, the T11c GPU-gated evidence run, adapter parity, the docs sync) that diffs against `regression_baseline.md` as the known-good floor — and the maintainer who needs proof that the unvalidated round-004 commit (`62ac79a`: "editor counting, live vocab, lint") is safe on the real Neovim/Pi stacks.

**Use Case**: A regression in editor counting (e.g. `focus.resolve()` refusing ONE Neovim 0.12 editor as "ambiguous focus" because it runs as two `nvim` processes) would break `voicectl hotkey` for the operator. Leg 2's `test_neovim_hotkey_focus_journey` reproduces that exact structure in a real PTY and fails loudly; the recorded PASS is the evidence the fix holds.

**Pain Points Addressed**: the validator's final gate recorded `Ran now: nothing` — the whole tree was re-verified by nobody after the fixes landed; the three CI legs are listed "not run" in the baseline. S3 closes those three rows.

## Why

- **The round-004 commit was never validated.** `regression_baseline.md`: commit `62ac79a` patched four issues *after* the last validation; the CI legs "were never observed". These three legs are the only automated checks that exercise the REAL Neovim 0.12 process model, the REAL Pi TypeScript client over `node:net`, and the REAL `tokenizers` encoding — the exact surfaces the round-004 focus fix touches.
- **A skip is a failure.** Both journey tests `skipif` without their env/binary, and leg 3 has an internal `pytest.skip` when the cached tokenizer is absent — a green-looking "1 passed, 1 skipped" run is a gate FAILURE. Running the exact CI commands (env set, tools present) is the only way to distinguish "passed" from "silently skipped".
- **Shared record, three appenders.** S1 (whole-directory sweep), S2 (lint + adapter suites) and S3 (CI legs) all append to one section of `regression_baseline.md`; S3's entry must be additive and must not disturb the others.
- **Cheapest possible proof.** ≈25 s of hermetic wall time (private sockets; no mic, GPU, systemd or clipboard) settles three baseline rows and the round-004 non-regression claim.

## What

Verification only: preflight the pinned tools + leg-3 precondition + stray inventory; run the three legs with the exact contracted commands; replay the CI gate locally; append the dated entry. No source changes expected.

### Success Criteria

- [ ] Preflight: `node --version` == `v24.22.0`; `nvim --version | head -1` == `NVIM v0.12.6`; `.venv/bin/python` is 3.12; `tokenizers` + `evdev` import; `tests.native_editor_harness._find_tokenizer()` is not None.
- [ ] Leg 1: 3 passed, 0 skipped, exit 0. Leg 2: 2 passed, 0 skipped, exit 0. Leg 3: 1 passed, 0 skipped, exit 0.
- [ ] Local gate replay: no skipped in any junit file; passed ≥ {3, 1, 1} → PASS.
- [ ] `regression_baseline.md` gains the dated S3 entry (HEAD, commands, counts, durations, exit codes, warnings, tools, stray check, round-004 statement, fixes) under "Results appended by implementing subtasks"; research rows + S1/S2 entries untouched.
- [ ] No new stray `nvim`/`node` processes after the legs; pre-existing ones untouched.
- [ ] No source changes (unless a NEW round-004 regression was fixed — not expected).

## All Needed Context

### Context Completeness Check

_Pass._ The three legs were executed at HEAD during this research with their exact contracted commands; the counts, durations, exit codes and skip inventory are recorded; the CI gate logic is read from the workflow and a local replay is specified; the leg-3 tokenizer precondition is verified present with its exact path; the stray-process hazard and the `pgrep -f` contamination are observed and their safe check given; the record file's append point and the two sibling appenders are identified; and the specific round-004 assertion (`test_neovim_hotkey_focus_journey`) is quoted with line numbers.

### Documentation & References

```yaml
# THE THREE LEGS + THE GATE (the authority)
- file: .github/workflows/native-editor-hermetic.yml
  why: Defines the legs verbatim (lines ~104-126: Leg 1 raw_hf; Leg 2 VT_NVIM_PTY=1 -k neovim; Leg 3
        VT_PI_NET=1 -k pi_net_client; each `timeout -k 30s 300 … -q … -p no:cacheprovider -rsx
        --junitxml=…`) and the gate (lines ~131-151): expect {"junit-tokenizer.xml": 3,
        "junit-neovim.xml": 1, "junit-pi.xml": 1}; skipped testcase ⇒ GATE FAIL; errors or
        passed < minimum ⇒ GATE FAIL. Header pins Python 3.12 / Node 24.22.0 / Neovim 0.12.6 and
        the LOCAL EQUIVALENT commands (the contract's). Scope guard: only these three selectors.
  critical: "Minimums are >= floors. Leg 2 collects TWO tests locally (and in CI: same -k), so
            record 2 — the gate's 1 is a floor, not the expected count."

# THE RECORD FILE (shared by S1/S2/S3 — APPEND ONLY)
- file: plan/010_8767744c76e2/architecture/regression_baseline.md
  why: Research rows for the three CI legs read "not run"; the section "## Results appended by
        implementing subtasks" (with the placeholder "_(P1.M1.T1.S1, P1.M1.T1.S2, P1.M1.T1.S3: append
        date, HEAD, command, counts, duration, and every fix made.)_") is S3's append point. The
        triage rule there: set-diff against the last green record; fix only NEW round-004 failures.
  critical: "S1 appends the pytest sweep and S2 the lint/adapter suites to the SAME section (parallel).
            Re-read the file right before the edit and append AFTER the last existing entry. Never
            edit the research rows or a sibling's entry."

# THE JOURNEY TESTS (what legs 2 and 3 actually run)
- file: tests/test_native_editor_journeys.py
  why: 990 lines. pytestmark native_editor (:53). Leg 2 = test_neovim_pty_production_stack_journey
        (:294; real nvim 0.12.6 TUI on a fresh PTY + shipped Lua adapter + PRODUCTION daemon +
        ControlServer on a private socket) AND test_neovim_hotkey_focus_journey (:418; the round-004
        proof — see below). Leg 3 = test_pi_net_client_production_stack_journey (:864; the shipped
        TypeScript client over node:net vs the production ControlServer). skipif markers: env != "1"
        OR binary absent (:292-293, :416-417, :862-863). Harness bounds: per-leg watchdog 60 s →
        SIGKILL of the process group; teardown on every path (finally + atexit + SIGTERM).
  pattern: "Private XDG_RUNTIME_DIR/HOME per journey (operator sockets out of scope); focused_window
            and tmux_clients monkeypatched (no compositor needed); every wait is a bounded predicate."
  gotcha: "Leg 3 has an INTERNAL skip at :878-880 (`_find_tokenizer() is None` → pytest.skip('cached
           tokenizer.json absent — seeded mode unavailable')). A skip here is a GATE FAILURE."

# THE ROUND-004 PROOF (quote this in the record entry)
- file: tests/test_native_editor_journeys.py
  why: test_neovim_hotkey_focus_journey :544-556 asserts EXACTLY two nvim comms under the window
        pid (TUI + setsid'ed `nvim --embed` core; core's ppid IS the TUI); :563-567 asserts
        focus.resolve() → kind == "nvim" with the CORE pid ("was 'ambiguous' at HEAD (round-003
        regression)"); :569-578 asserts the RPC lands ("refused: unsupported_mode") and
        ctl._hotkey_nvim() returns it ("never the 'ambiguous focus' error"). Its PASS is the proof.
  critical: "This journey exercises voice_typing/focus.py:395 nvim_processes() + the _is_nvim_core()
            folding in resolve() (module docstring :25-31) against a REAL 0.12 editor."

# LEG-3 PRECONDITION
- file: tests/native_editor_harness.py
  why: _find_tokenizer() (:92-99) globs the cached small.en tokenizer.json. VERIFIED PRESENT:
        /home/dustin/.cache/huggingface/hub/models--Systran--faster-whisper-small.en/snapshots/
        d1d751a5f8271d482d14ca55d9e2deeebbae577f/tokenizer.json
  critical: "If absent at run time: leg 3 SKIPS → record as GATE FAILURE with the reason. Do NOT
            download models or fabricate the cache (hermetic; AGENTS.md)."

# LEG 1 TESTS
- file: tests/test_prompt_engine.py
  why: _raw_hf_tokenizer() (:506) — "NO importorskip — CI must RUN this regression, never skip it";
        the three raw_hf tests at :555, :604, :622 (over-budget newest-suffix, model-space count,
        short-seed control). Pure CPU; `tokenizers` must be importable (it is: 0.23.1).

# THE SIBLING CONTRACTS (parallel; same record file)
- file: plan/010_8767744c76e2/P1M1T1S2/PRP.md
  why: S2 appends lint + Pi/Neovim adapter unit-suite results to the same section (its research ran
        them green at HEAD). S3 does not run lint or the adapter suites; S2 does not run the CI legs.
- file: plan/010_8767744c76e2/P1M1T1S1/PRP.md
  why: S1 appends the whole-directory pytest sweep (ignore test_feed_audio/test_streaming). S3 does
        not run the sweep.

# THIS SUBTASK'S RESEARCH NOTE
- docfile: plan/010_8767744c76e2/P1M1T1S3/research/ci_legs_at_head.md
  why: §1 the verified results table (3/2/1 green at 939f2c2); §2 the gate replay; §3 every skip
        hazard; §4 the round-004 proof with line numbers; §5 the stray-process hazard and the
        pgrep -f contamination; §6 the append discipline; §7 the warnings hypothesis.
  section: "§1 (results), §3 (skip hazards) and §5 (stray check) are load-bearing."
```

### Current Codebase tree (relevant slice)

```bash
.github/workflows/native-editor-hermetic.yml   # the three legs + the gate (READ-ONLY)
tests/test_prompt_engine.py                    # leg 1: 3 raw_hf tests :555/:604/:622 (READ-ONLY)
tests/test_native_editor_journeys.py           # legs 2+3: :294 PTY, :418 hotkey-focus, :864 Pi net (READ-ONLY)
tests/native_editor_harness.py                 # _find_tokenizer :92 (leg-3 precondition) (READ-ONLY)
voice_typing/focus.py                          # round-004 fix under proof :25-31, :395 (READ-ONLY)
plan/010_8767744c76e2/architecture/regression_baseline.md   # the record ← APPEND the S3 entry
```

### Desired Codebase tree with files to be changed

```bash
plan/010_8767744c76e2/architecture/regression_baseline.md   # MODIFY: APPEND "P1.M1.T1.S3 — CI legs" entry
# NOTHING ELSE. No source changes expected. (Only a NEW round-004 regression would be fixed — none at HEAD.)
```

### Known Gotchas of our Codebase & Library Quirks

```bash
# CRITICAL #1 — A SKIP IS A FAILURE. Both journey tests skipif when the env var is unset or the binary
# is absent; leg 3 ALSO skips internally when the cached tokenizer.json is missing (:878-880). Run the
# EXACT contracted commands (env set) and assert "0 skipped" in the summary line. A "1 passed, 1 skipped"
# leg 3 is a GATE FAILURE — record it as such with the reason; never download models to fix it.

# CRITICAL #2 — LEG 2 COLLECTS TWO TESTS. `-k neovim` matches test_neovim_pty_production_stack_journey
# AND test_neovim_hotkey_focus_journey (the round-004 proof). Expected 2 passed; the CI gate's minimum
# of 1 is a floor. Record 2, and name both tests in the entry.

# CRITICAL #3 — APPEND-ONLY ON A SHARED FILE. regression_baseline.md is appended to by S1 (sweep) and
# S2 (lint/adapters) in parallel. Re-read the file immediately before editing; insert the S3 entry AFTER
# the last existing entry in "## Results appended by implementing subtasks" (or after the placeholder
# line if the section is still empty). Never rewrite the research table rows or a sibling's entry.

# CRITICAL #4 — NEVER KILL THE OPERATOR'S NVIM. Pre-existing processes on this machine include the
# operator's live Neovim (`nvim /home/dustin/.local/state/strata` + its `--embed` core) and root-owned
# nvim-ghost binaries. The journeys are unaffected by them (they count only descendants of their OWN
# window pid and use a private runtime dir). For the before/after stray check use EXACT-COMM matching:
#   pgrep -x nvim -a ; pgrep -x node -a
# NOT `pgrep -f 'nvim'` — that matches the checking shell's own command line (observed this session as
# a phantom "new pid" with empty `ps` output). Only a NEW pid whose cmdline/tmp prefix is a journey's
# (`vt-nvim-hotkey.`, journey tmp) may be killed, after confirming it.

# CRITICAL #5 — TWO TIMEOUTS ON EVERY LEG. Inner GNU `timeout 300` exactly as contracted; the bash
# tool's timeout ≥ 360 per leg (≥ 1000 if all three run in one invocation). Exit 124 = a leg wedged:
# treat as FAILURE, record it, and run the stray check before anything else (a wedged nvim watchdog
# should have SIGKILLed its group — verify).

# GOTCHA #6 — HEAD MAY HAVE MOVED. S1/S2 may land fixes after this PRP. Record the ACTUAL
# `git rev-parse --short HEAD` at run time. If a leg is red, set-diff against this record (3/2/1 green
# at 939f2c2) to classify NEW; fix only round-004-traceable failures; record pre-existing ones.

# GOTCHA #7 — WARNINGS ARE NOT FAILURES (but record them). Leg 2 reports 2 warnings, leg 3 reports 1
# (count == tests collected). Likely PytestUnknownMarkWarning for the unregistered `native_editor` mark
# (pytestmark :53-55). Print the warnings summary (`-q` already shows it; or grep the "warnings summary"
# block) and record one line each. Do NOT add a markers/pytest.ini config — out of scope.

# GOTCHA #8 — SCRATCH UNDER /tmp IS RAM (AGENTS.md Rule 3). The local gate replay writes three tiny
# junit XMLs under a mktemp -d — remove them in the same command (trap/`rm -rf` at the end). Never
# leave them; never write an unbounded log.

# GOTCHA #9 — NEVER run bare `pytest`, other selectors, install.sh, systemd start/stop, the hardware
# E2E scripts, test_feed_audio/test_streaming, or the daemon in the foreground. Only the three
# contracted selectors. The live `voice-typing` user unit may stay active — the journeys use private
# sockets and never touch it.
```

## Implementation Blueprint

### Data models and structure

None — verification only. The record entry is a dated markdown block appended to the baseline doc.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: PREFLIGHT (record every value; a mismatch is recorded, then STOP and report).
  - cd /home/dustin/projects/voice-typing ; git rev-parse --short HEAD   # record
  - node --version (expect v24.22.0) ; nvim --version | head -1 (expect NVIM v0.12.6)
  - .venv/bin/python --version (expect 3.12.x) ; .venv/bin/python -c "import tokenizers, evdev; print('deps OK')"
  - timeout 60 .venv/bin/python -c "import sys; sys.path.insert(0,'.'); from tests.native_editor_harness import _find_tokenizer; print(_find_tokenizer())"
    # EXPECT a tokenizer.json path (verified present). None → leg 3 will SKIP (= gate failure): record + STOP.
  - STRAY INVENTORY (exact-comm): pgrep -x nvim -a ; pgrep -x node -a   # record the pid set as BEFORE

Task 1: RUN THE THREE LEGS (exact contracted commands; one invocation each or all three sequentially).
  - timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py -q -k raw_hf -p no:cacheprovider
  - VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim -p no:cacheprovider
  - VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client -p no:cacheprovider
  - For each: capture the summary line ("N passed, M deselected[, K warnings] in Xs"), the exit code,
    and (for legs 2/3) the warnings-summary block. EXPECT 3 / 2 / 1 passed, 0 skipped, exit 0
    (research: 0.03s / 17.15s / 7.52s at 939f2c2).
  - If ALL three are green with 0 skipped: proceed to Task 2. If any is red/skipped/124: go to Task 4.

Task 2: REPLAY THE CI GATE LOCALLY (the same logic as the workflow's junit step).
  - Scratch dir with teardown: D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT   # bounded: 3 tiny XMLs
  - Re-run each leg ONCE MORE with the additive flag --junitxml="$D/junit-{tokenizer,neovim,pi}.xml"
    (same selectors/env/timeouts; the flag does not change counts), then run the gate snippet from the
    workflow (expect = {"junit-tokenizer.xml": 3, "junit-neovim.xml": 1, "junit-pi.xml": 1}; skipped ⇒
    FAIL; errors or passed < minimum ⇒ FAIL) with ".venv/bin/python - "$D"". EXPECT:
    "junit-tokenizer.xml: passed=3 skipped=0 failed=0", "junit-neovim.xml: passed=2 skipped=0 failed=0",
    "junit-pi.xml: passed=1 skipped=0 failed=0", exit 0.
  - (If re-running the legs for junit is undesirable, Task 1's summary lines with 0 skipped are
    sufficient evidence; the junit replay is the faithful mirror — preferred.)

Task 3: APPEND the record entry to plan/010_8767744c76e2/architecture/regression_baseline.md.
  - Re-read the file FIRST (S1/S2 may have appended). Insert AFTER the last entry under
    "## Results appended by implementing subtasks" (or after the placeholder if none):
        ### P1.M1.T1.S3 — CI legs (native-editor-hermetic) — <YYYY-MM-DD>, HEAD <hash>
        | Leg | Command (inner `timeout 300`) | Result | Exit |
        |---|---|---|---|
        | 1 raw tokenizer | `timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py -q -k raw_hf -p no:cacheprovider` | 3 passed, 57 deselected in <t>s | 0 |
        | 2 Neovim PTY journeys | `VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim -p no:cacheprovider` | 2 passed, 1 deselected, 2 warnings in <t>s | 0 |
        | 3 Pi net client | `VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client -p no:cacheprovider` | 1 passed, 2 deselected, 1 warning in <t>s | 0 |
        - **Gate (0 skipped, exact counts):** PASS — junit replay `passed=3/2/1, skipped=0, failed=0`
          (CI minimums 3/1/1; leg 2 collects BOTH the PTY production-stack journey and the hotkey-focus journey).
        - **Round-004 focus fix NOT regressed:** `test_neovim_hotkey_focus_journey` PASSED — a REAL
          nvim 0.12 editor (TUI + `--embed` core = two `nvim` processes under one window pid) resolves
          to ONE editor (`focus.resolve().kind == "nvim"`, core pid), the RPC lands
          (`refused: unsupported_mode`), and `ctl._hotkey_nvim()` never reports 'ambiguous focus'.
        - Tools: node <v>, nvim <v>, Python <v>, tokenizers <v>; tokenizer cache: present.
        - Stray check (`pgrep -x nvim/node` before/after): no new pids; operator processes untouched.
        - Warnings: <one line each, or "as research: 2/1 PytestUnknownMarkWarning (unregistered native_editor mark)">.
        - Fixes: none. (Or: each fix with file:line + its targeted test.)
  - Do NOT edit the research table rows or any sibling entry.

Task 4: (ONLY if a leg is red/skipped/124) TRIAGE by the baseline's set-diff rule.
  - Compare against this record (3/2/1 green at 939f2c2). Classify each FAILED/SKIPPED name:
    round-004 regression (fix) / pre-existing (evidence) / environmental (tool missing, tokenizer
    cache absent, stray-process interference — record; do not "fix" by weakening).
  - A round-004 regression lives in voice_typing/focus.py (nvim_processes :395 / _is_nvim_core /
    resolve editor counting) — fix at the root with a targeted unit test in tests/test_focus*.py (find
    the existing focus unit suite), then re-run leg 2 AND the focus unit suite. No assertion weakening.
  - Record the fix in the entry's "Fixes" line with file:line.
```

### Implementation Patterns & Key Details

```bash
# The gate replay (the workflow's own logic, run against local junit XML):
D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT            # /tmp is tmpfs — bounded scratch, torn down
timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py -q -k raw_hf -p no:cacheprovider --junitxml="$D/junit-tokenizer.xml"
VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim -p no:cacheprovider --junitxml="$D/junit-neovim.xml"
VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client -p no:cacheprovider --junitxml="$D/junit-pi.xml"
.venv/bin/python - "$D" <<'PY'
import sys, pathlib, xml.etree.ElementTree as ET
rt = pathlib.Path(sys.argv[1]); expect = {"junit-tokenizer.xml": 3, "junit-neovim.xml": 1, "junit-pi.xml": 1}
failed = False
for name, minimum in expect.items():
    path = rt / name
    if not path.exists(): print(f"GATE FAIL: {name} missing"); failed = True; continue
    cases = list(ET.parse(path).getroot().iter("testcase"))
    skipped = [c for c in cases if c.find("skipped") is not None]
    errors = [c for c in cases if c.find("error") is not None or c.find("failure") is not None]
    passed = len(cases) - len(skipped) - len(errors)
    print(f"{name}: passed={passed} skipped={len(skipped)} failed={len(errors)}")
    if skipped: print("GATE FAIL: skipped:", [c.get("name") for c in skipped]); failed = True
    if errors or passed < minimum: print(f"GATE FAIL: expected >= {minimum} passed"); failed = True
sys.exit(1 if failed else 0)
PY
# EXPECT: passed=3 / 2 / 1, skipped=0 everywhere, exit 0.

# The stray check (exact comm — immune to the checking shell's own cmdline):
pgrep -x nvim -a; pgrep -x node -a      # BEFORE vs AFTER: only NEW pids matter; never kill pre-existing ones
```

### Integration Points

```yaml
RECORD FILE (shared):
  - regression_baseline.md "## Results appended by implementing subtasks": S1 (sweep) + S2 (lint and
    adapter suites) + S3 (these three CI legs). S3 appends last-in-file at edit time; additive only.
DOWNSTREAM:
  - P1.M1.T3.S3 ("Pin the round-004 live-correction fix") and the T11 coverage audits diff against
    this baseline as the known-good floor; P1.M2 (T11c evidence) cites the tool pins recorded here.
  - The CI gate's minimums (3/1/1) stay the workflow's authority; the local record (3/2/1) is the
    richer truth because -k neovim collects the hotkey-focus journey too.
NOT TOUCHED: the workflow file, the test files, voice_typing/* (unless a NEW round-004 regression
  is fixed), config, adapters, README.
```

## Validation Loop

> AGENTS.md two-timeout rule on every leg: inner GNU `timeout 300`, bash-tool timeout ≥ 360 per leg (≥ 1000 for all three in one call). `.venv/bin/python -m pytest`. Only the three contracted selectors. Never the daemon, install.sh, systemd, the hardware E2E scripts, or test_feed_audio/test_streaming.

### Level 1: Preflight (tools, precondition, stray inventory)

```bash
cd /home/dustin/projects/voice-typing
git rev-parse --short HEAD                                   # record
node --version | grep -qx 'v24.22.0' && echo "L1a PASS node" || echo "L1a FAIL node"
nvim --version | head -1 | grep -q 'NVIM v0.12.6' && echo "L1b PASS nvim" || echo "L1b FAIL nvim"
.venv/bin/python -c "import sys; assert sys.version_info[:2]==(3,12); import tokenizers, evdev; print('L1c PASS python 3.12 + deps')"
timeout 60 .venv/bin/python -c "import sys; sys.path.insert(0,'.'); from tests.native_editor_harness import _find_tokenizer as f; t=f(); print('L1d', 'PASS tokenizer cache' if t else 'FAIL: absent -> leg 3 would SKIP', t or '')"
echo "--- stray BEFORE (exact comm) ---"; pgrep -x nvim -a; pgrep -x node -a
# Expected: all PASS; record the BEFORE pid set. A FAIL here = environmental: record and STOP (Task 4).
```

### Level 2: The three legs (exact commands; 0 skipped)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py -q -k raw_hf -p no:cacheprovider 2>&1 | tail -1; echo "exit=${PIPESTATUS[0]}"
VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim -p no:cacheprovider 2>&1 | tail -1; echo "exit=${PIPESTATUS[0]}"
VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client -p no:cacheprovider 2>&1 | tail -1; echo "exit=${PIPESTATUS[0]}"
# EXPECT: "3 passed, 57 deselected …" / "2 passed, 1 deselected, 2 warnings …" / "1 passed, 2 deselected, 1 warning …"; exit 0 each; NO "skipped" in any line.
```

### Level 3: The gate replay (the workflow's own logic, locally)

```bash
cd /home/dustin/projects/voice-typing
# Run the gate-replay block from "Implementation Patterns & Key Details" (junit XMLs under a mktemp -d
# with an EXIT trap). EXPECT: passed=3 / 2 / 1, skipped=0, failed=0, exit 0 → "L3 PASS".
```

### Level 4: The record + cleanliness

```bash
cd /home/dustin/projects/voice-typing
DOC=plan/010_8767744c76e2/architecture/regression_baseline.md
echo "--- the S3 entry exists with the required fields ---"
grep -q 'P1.M1.T1.S3 — CI legs' "$DOC" && echo "L4a PASS: entry present" || echo "L4a FAIL"
grep -q 'test_neovim_hotkey_focus_journey' "$DOC" && echo "L4b PASS: round-004 statement present" || echo "L4b FAIL"
grep -qE '3 passed.*2 passed.*1 passed|passed=3/2/1|3 passed' "$DOC" && echo "L4c PASS: counts recorded" || echo "L4c CHECK"
echo "--- research rows + sibling entries intact (append-only) ---"
grep -q '185 passed in 2.98 s' "$DOC" && grep -q 'NOT COMPLETED' "$DOC" && echo "L4d PASS: research rows untouched" || echo "L4d FAIL: a research row was edited"
echo "--- no source changes ---"
git status --short | grep -vE '^.{2}\s+plan/' | grep -E '\.(py|toml|yml|md|ts|lua)$' && echo "L4e FAIL: out-of-scope change" || echo "L4e PASS: only plan/ changed"
echo "--- stray AFTER (exact comm): no NEW nvim/node vs the Level-1 BEFORE set ---"
pgrep -x nvim -a; pgrep -x node -a     # compare by pid; any NEW pid must be confirmed + reaped (never pre-existing ones)
echo "--- scratch torn down ---"; ls -d /tmp/tmp.* 2>/dev/null | head -3; echo "(no junit-*.xml under /tmp = clean)"
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: node v24.22.0, nvim v0.12.6, Python 3.12, tokenizers+evdev import, tokenizer cache present, BEFORE stray inventory recorded.
- [ ] L2: 3 / 2 / 1 passed, 0 skipped, exit 0 on all three legs.
- [ ] L3: gate replay — passed=3/2/1, skipped=0, failed=0, exit 0.
- [ ] L4: S3 entry present with the round-004 statement + counts; research rows intact; no source changes; no new strays; scratch removed.

### Feature Validation
- [ ] All three baseline rows ("CI leg 1/2/3: not run") are superseded by measured results in the appended entry.
- [ ] The round-004 focus fix is explicitly recorded as NOT regressed, with the passing journey named.
- [ ] Tool versions and the tokenizer-cache presence are recorded (context for the GPU-gated T11c items).
- [ ] A skip (if any) is recorded as a FAILURE with its reason — never as green.

### Code Quality Validation
- [ ] The entry cites the exact commands verbatim (copy-pasteable), durations, exit codes, warnings.
- [ ] Fixes (if any) are root-cause, with file:line and a targeted test; no assertion weakening.

### Scope Boundary Validation
- [ ] Only `regression_baseline.md` changed (append-only); research rows and S1/S2 entries untouched.
- [ ] No edits to the workflow, tests, `voice_typing/`, adapters, config, README (unless a NEW round-004 regression was fixed).
- [ ] Only the three contracted selectors were run; no daemon/systemd/E2E/CUDA suites; two timeouts throughout.

### Documentation & Deployment
- [ ] (The record entry IS the deliverable.) No other docs.

---

## Anti-Patterns to Avoid

- ❌ **Don't treat a skip as green** — the gate says "a skip is a failure"; leg 3's internal tokenizer skip and the env/binary `skipif`s are exactly how a run looks green while proving nothing (Critical #1).
- ❌ Don't run bare `pytest` or add selectors — the workflow's scope guard is the three legs only.
- ❌ Don't record leg 2 as "1 passed" to match the CI minimum — it collects 2 tests; record 2 and name both (Critical #2).
- ❌ Don't overwrite or reorder `regression_baseline.md` — S1 and S2 append to the same section in parallel; re-read before the edit and append after the last entry (Critical #3).
- ❌ Don't kill the operator's nvim/node processes, and don't use `pgrep -f 'nvim'` for the stray check (it matches the checking shell) — use `pgrep -x` and only reap confirmed journey strays (Critical #4).
- ❌ Don't omit the inner `timeout 300` or run all three legs under a short bash-tool timeout (Critical #5).
- ❌ Don't fix pre-existing/unrelated reds or weaken assertions to make a leg pass — set-diff against this record; fix only NEW round-004 failures (Gotcha #6).
- ❌ Don't add a pytest markers config to silence the warnings — record them only (Gotcha #7).
- ❌ Don't leave junit scratch under /tmp (tmpfs = RAM) — mktemp -d with an EXIT trap (Gotcha #8).
- ❌ Don't run the daemon, install.sh, systemd, the hardware E2E scripts, test_feed_audio/test_streaming, or download models to satisfy a precondition (Gotcha #9).

---

## Confidence Score

**9.5/10** for one-pass success. The deliverable is one appended record entry whose every number is already measured: the three legs were run at HEAD `939f2c2` with the exact contracted commands and were green with 0 skipped (3 / 2 / 1 passed in 0.03 / 17.15 / 7.52 s); the CI gate logic is read from the workflow and a faithful local replay is specified copy-ready; the leg-3 tokenizer precondition is verified present with its path; the `pgrep -f` contamination was observed and the exact-comm check substituted; and the shared-file append discipline with the two parallel siblings is explicit. The −0.5: HEAD may move (S1/S2 landing fixes) and the environment may drift (a tool version bump, the tokenizer cache disappearing, a wedged leg returning 124) — each is handled by an explicit recorded-stop path rather than a guess, but they are the residual ways a one-pass run could need a second look.

---

## Supervisor Amendments

- **2026-12-16 — L4e scope check corrected (procedural only; scope rule unchanged).** The original L4e
  excluded only *modified* (`M`) paths under `plan/`, so any *untracked* orchestrator artifact ending in
  `.md` under `plan/` — e.g. `plan/010_8767744c76e2/agents/research-P1M1T2S1.prompt.md`, written by a
  concurrently dispatched research agent — made it print `L4e FAIL: out-of-scope change` even when the
  implementer had changed nothing but `regression_baseline.md`. The line now excludes every entry under
  `plan/` (tracked or untracked). Untracked orchestrator files under `plan/` (`agents/*`, `tasks.json`,
  `checks/`, `supervisor/`) are never the implementer's and never count against scope.

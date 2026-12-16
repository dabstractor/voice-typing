# PRP — P1.M5.T1.S1: Run the hermetic sweep and adapter suites; report counts (verification only)

## Goal

**Feature Goal**: Execute the changeset's **final verification sweep** — the hermetic pytest sweep
(all of `tests/` minus the two real-model suites) plus the three adapter suites (pi `npm test`,
pi `tsc --noEmit`, neovim `tests/run.sh`) — under AGENTS.md discipline, and **report counts per
suite**. **Fix NOTHING**: if anything is red, report the failing ids verbatim and stop.

**Deliverable** (no source/test/doc edits — a REPORT only):
- The counts report in the subtask's final result, in the fixed format of "Report format" below
  (per-suite exit + verbatim summary line; failing ids or "none"). Optionally mirrored to
  `plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M5T1S1/sweep_results.md` (≤ 60 lines).

**Success Definition**:
- (a) Sweep: exit 0, last line matches `passed` with **no `failed`/`error`** (expect > 2052 passed,
      ~3 skipped — skips may differ by environment).
- (b) pi `npm test`: exit 0, `fail 0` (312 pass / 3 skipped at baseline). (c) `npx tsc --noEmit`:
      exit 0, no output. (d) neovim `run.sh`: exit 0, final line `run.sh: ALL GREEN`
      (setup 100 · partial 32 · hotkey 52 · PIPE OK 21) — or `SKIPPED (nvim absent)` with the probe shown.
- (e) If any suite is red or wedged (124): failing ids reported VERBATIM and the task STOPS — no fix.
- (f) Nothing modified: scope delta vs a pre-run `git status` capture shows no added/changed path
      outside `plan/…`; `/tmp` scratch removed; the excluded suites were NOT run.

## User Persona

**Target User**: the plan's baseline/closeout — P1.M5.T2.S1 (changeset docs sweep) and the
orchestrator's acceptance record read these counts as the evidence that round 001 (BUG-001…008
fixes) is green at the merged HEAD.

**Use Case**: all 12 implementing subtasks have merged; run the four suites once, paste the counts.

**Pain Points Addressed**: at the pre-fix HEAD the sweep was RED (1 failed — BUG-001, a stale test);
this run is the proof the changeset restored a green suite and that no fix regressed an adapter.

## Why

- The pipeline runs no declared checks (no `.prd/checks.json`): this sweep IS the gate.
- Whole-directory order matters (the earlier torch-pollution false failure was only visible in a
  full run) — per-file runs are not a substitute.
- Adapter suites pin the native-editor wire contracts the Python fixes (vocabulary, control-byte
  guard) must not have broken.

## What

Four commands, run once each, in this order, with outputs captured to a bounded tail. No edits.

### Success Criteria

- [ ] (a)–(f) of the Success Definition hold, evidenced by the verbatim summary lines in the report.
- [ ] Report lists every suite's exit code + counts, HEAD sha, and `Fixes applied: none`.
- [ ] If red: failing ids verbatim (not paraphrased) and the task stopped after reporting.

## All Needed Context

### Context Completeness Check

_Pass._ The implementer gets the exact commands (two timeouts each), live-verified baselines,
the environment facts (nvim/node paths, node_modules present), a shell-agnostic exit-capture
pattern, the red-handling rule, the report format, and the scope-delta technique.

### Documentation & References

```yaml
# MUST READ — binding repo rules + this session's verified baseline.
- docfile: AGENTS.md
  why: "Rule 1 (inner `timeout` + bash-tool `timeout` on EVERY non-trivial command); never run the
        daemon in the foreground; `voicectl` only under `timeout 30` (not needed here); NEVER run
        test_feed_audio.py / test_streaming.py / test_idle_and_gpu.sh / e2e_virtual_mic.sh; /tmp is
        a tmpfs — bounded scratch only."
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M5T1S1/research/sweep_baseline.md
  why: "§1 live results table (sweep 2052 passed / 3 skipped / 138.82s; pi 312/3/0; tsc clean;
        neovim 100/32/52/21 ALL GREEN) — the numbers the report should meet or exceed. §2 env facts.
        §3 exit capture. §4 red handling."

# The in-flight predecessor (contract): its files must be IN the sweep at execution time.
- file: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M4T3S3/PRP.md
  why: "S3 CREATEs tests/test_streaming_sanitize.py and MODIFYs voice_typing/streaming.py. The sweep
        therefore expects > 2052 passed. If that test file is absent at execution, record
        'tests/test_streaming_sanitize.py not present (S3 not merged)' in the report — do NOT create it."

# The suites' entry points (read-only).
- file: integrations/pi/package.json
  why: "`test` = node --test over test/*.test.ts (315 tests); `typecheck` = `tsc --noEmit -p .` —
        the contract's bare `npx tsc --noEmit` is equivalent (tsconfig.json auto-detected)."
- file: integrations/neovim/tests/run.sh
  why: "levels print `…: ALL GREEN (N pass, 0 fail)`, `PIPE OK (21 checks)`; success ends with
        `run.sh: ALL GREEN`."
- file: tests/test_feed_audio.py  +  tests/test_streaming.py
  why: "the EXCLUDED real-model suites (CUDA, minutes, VRAM) — never run; they are `--ignore`d."
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/prd_snapshot.md
  why: "Overview: pre-fix baseline '1 failed / 1992 passed / 3 skipped' (BUG-001, fixed by P1.M1.T1.S1)
        and adapter numbers — the history this run closes."
```

### Current Codebase tree (relevant slice)

```bash
tests/                         # 69 test_*.py files; test_feed_audio.py + test_streaming.py EXCLUDED
integrations/pi/               # package.json (test/typecheck), node_modules PRESENT, tsconfig.json
integrations/neovim/tests/run.sh
# toolchain: /usr/bin/nvim · node/npm/npx v24.22.0 (nvm) · .venv/bin/python
# non-owned tree entries at start: plan/… (tasks.json, P1M4T3S3/, agents/*)
```

### Desired Codebase tree with files to be added

```bash
# NONE modified. Optional report mirror only:
plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M5T1S1/sweep_results.md   # ≤ 60 lines
```

### Known Gotchas of our Codebase & Quirks

```python
# CRITICAL (AGENTS.md) — TWO timeouts per command: inner `timeout` + bash-tool `timeout` ABOVE it.
#   Sweep: 280 / 320. npm test: 300 / 360. tsc: 120 / 150. run.sh: 300 / 360. exit 124 = wedged →
#   report + STOP (never retry-blind).
# CRITICAL — fix NOTHING. Red ⇒ failing ids verbatim ⇒ stop. No stash/revert of plan/ or any file.
# CRITICAL — exit capture must survive the output tail: `set -o pipefail` BEFORE the pipeline, then
#   `echo "exit=$?"` immediately after `timeout … 2>&1 | tail -40 > file`.
# GOTCHA — `-p no:cacheprovider` keeps pytest from writing .pytest_cache (no tree change).
# GOTCHA — npm/npx come from nvm v24.22.0; if not on PATH use
#   /home/dustin/.config/nvm/versions/node/v24.22.0/bin/ — never install anything. If
#   integrations/pi/node_modules is absent: report + stop (no `npm ci`).
# GOTCHA — run.sh only if `command -v nvim` succeeds; otherwise record `SKIPPED (nvim absent)`.
# GOTCHA — skipped counts are environment-dependent (GPU/evdev/nvim gates); only failed/error=0 is
#   the criterion. Passed must be ≥ the baseline (2052 sweep after S3 lands; 312 pi).
# GOTCHA — sweep takes ~140 s warm; do not interrupt it; do not run the 4 excluded suites.
# GOTCHA — /tmp is a tmpfs: the tailed output files are small; delete them in the same step.
```

## Implementation Blueprint

### Data models and structure

N/A — the only "data" is the report (per-suite exit + verbatim summary line).

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: PRE-FLIGHT (no suite run yet).
  - RUN: git status --porcelain | sort > /tmp/vt_status_before.txt     # scope baseline (tiny file)
         git log --oneline -1 | cut -c1-70
         command -v nvim || echo "nvim ABSENT"; command -v npm || echo "npm ABSENT (use $NVM_BIN v24.22.0)"
         test -d integrations/pi/node_modules && echo "node_modules ok" || echo "node_modules ABSENT"
         test -f tests/test_streaming_sanitize.py && echo "S3 test present" || echo "S3 test absent"
  - EXPECTED: HEAD recorded; nvim + npm present; node_modules present. If node_modules is absent →
    report + stop (do not install).

Task 1: HERMETIC SWEEP (bash-tool timeout 320).
  - RUN: set -o pipefail; cd /home/dustin/projects/voice-typing
         timeout 280 .venv/bin/python -m pytest tests/ -q --tb=line -p no:cacheprovider \
           --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py 2>&1 | tail -40 > /tmp/vt_sweep.txt
         echo "sweep exit=$?"; tail -2 /tmp/vt_sweep.txt
         grep -E '^(FAILED|ERROR) ' /tmp/vt_sweep.txt || echo "no failing ids"
  - EXPECTED: exit 0; last line "<N> passed, <k> skipped, … in <t>s" with N > 2052 (or ≥ 2052 if the
    S3 test is absent — note it), no FAILED/ERROR lines. exit 124 → "sweep WEDGED" → report + stop.
  - RED: copy the FAILED/ERROR ids VERBATIM into the report; (optional) one re-run of only those ids
    under `timeout 120` to attach the `--tb=line` reason; then STOP. No edits.
  - CLEANUP: rm -f /tmp/vt_sweep.txt

Task 2: PI ADAPTER SUITES (bash-tool timeout 360) — only if Task 1 is green.
  - RUN: ( cd integrations/pi && set -o pipefail && timeout 300 npm test 2>&1 | tail -12 > /tmp/vt_npm.txt; echo "npm exit=$?"; tail -8 /tmp/vt_npm.txt; rm -f /tmp/vt_npm.txt )
         ( cd integrations/pi && timeout 120 npx tsc --noEmit 2>&1 | tail -20 > /tmp/vt_tsc.txt; echo "tsc exit=$?"; cat /tmp/vt_tsc.txt; rm -f /tmp/vt_tsc.txt )
  - EXPECTED: npm exit 0 with `ℹ fail 0` (pass 312, skipped 3); tsc exit 0 with NO output.
  - RED: copy the `✖` test names / tsc diagnostics verbatim → report → stop.

Task 3: NEOVIM ADAPTER SUITE (bash-tool timeout 360) — only if nvim is present.
  - RUN: set -o pipefail; timeout 300 bash integrations/neovim/tests/run.sh 2>&1 | tail -20 > /tmp/vt_nv.txt; echo "neovim exit=$?"; cat /tmp/vt_nv.txt; rm -f /tmp/vt_nv.txt
  - EXPECTED: exit 0; every level `ALL GREEN (N pass, 0 fail)`, `PIPE OK (21 checks)`, last line
    `run.sh: ALL GREEN`. If nvim is absent: record `SKIPPED (nvim absent)` and continue.
  - RED: the first non-GREEN level's lines verbatim → report → stop.

Task 4: SCOPE DELTA + REPORT.
  - RUN: diff /tmp/vt_status_before.txt <(git status --porcelain | sort) | grep -E '^[<>]' | grep -vE '^[<>] ... plan/' || echo "ok: nothing outside plan/ changed"
         ls /tmp/vt_* 2>/dev/null || echo "ok: scratch removed";  rm -f /tmp/vt_status_before.txt
  - EXPECTED: "ok: nothing outside plan/ changed" (in-flight plan/ entries are fine) and no scratch.
    Anything else = an unintended edit → report it verbatim, do not "repair" it.
  - REPORT: the final result in the "Report format" below.
```

### Implementation Patterns & Key Details

```text
Report format (final result — counts verbatim from the tails):
  HERMETIC SWEEP — exit <rc> — "<last summary line verbatim>"   (HEAD <sha>)
  PI npm test    — exit <rc> — tests <n> · pass <n> · fail <n> · skipped <n>
  PI tsc --noEmit— exit <rc> — clean | <diagnostics verbatim>
  NEOVIM run.sh  — exit <rc>|SKIPPED (nvim absent) — setup <n> · partial <n> · hotkey <n> · PIPE <n> · <final line>
  FAILED/ERROR ids: none | <verbatim, one per line>
  Fixes applied: none · Scope: <delta line> · Scratch removed: yes
```

### Integration Points

```yaml
CONSUMES (read-only): tests/** (minus the 2 excluded suites), integrations/pi, integrations/neovim/tests/run.sh
PRODUCES: the counts report in the subtask result (+ optional sweep_results.md mirror)
FEEDS: P1.M5.T2.S1 (docs sweep cites the counts), the orchestrator's acceptance record
DOES NOT TOUCH: source, tests, docs, config, PRD.md, tasks.json, anything under plan/ except the optional mirror
PARALLEL-SAFE: P1.M4.T3.S3 (in flight) edits voice_typing/streaming.py + tests/test_streaming_sanitize.py;
  this task only READS/runs. If its test file is absent at run time, note it — never create it.
```

## Validation Loop

### Level 1: Preflight

```bash
git log --oneline -1 | cut -c1-70; command -v nvim; command -v npm; test -d integrations/pi/node_modules && echo ok
# Expected: HEAD sha; both binaries; node_modules ok. (bash-tool timeout 30.)
```

### Level 2: Hermetic sweep — THE gate

```bash
set -o pipefail; timeout 280 .venv/bin/python -m pytest tests/ -q --tb=line -p no:cacheprovider \
  --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py 2>&1 | tail -40 > /tmp/vt_sweep.txt; echo "sweep exit=$?"; tail -1 /tmp/vt_sweep.txt
grep -E '^(FAILED|ERROR) ' /tmp/vt_sweep.txt || echo "no failing ids"; rm -f /tmp/vt_sweep.txt
# (bash-tool timeout 320.) Expected: exit 0; "… passed, … skipped, … in …s"; no failing ids.
```

### Level 3: Adapter suites

```bash
( cd integrations/pi && set -o pipefail && timeout 300 npm test 2>&1 | tail -12 | grep -E 'tests|pass|fail|skipped' ; echo "npm exit=${pipestatus[1]:-$?}" )
( cd integrations/pi && timeout 120 npx tsc --noEmit; echo "tsc exit=$?" )
command -v nvim >/dev/null && { set -o pipefail; timeout 300 bash integrations/neovim/tests/run.sh 2>&1 | tail -3; echo "neovim exit=$?"; } || echo "SKIPPED (nvim absent)"
# Expected: npm `fail 0` (pass 312 / skipped 3); tsc exit 0 silent; run.sh `ALL GREEN` (100/32/52/21).
```

### Level 4: Scope + report audit

```bash
diff /tmp/vt_status_before.txt <(git status --porcelain | sort) | grep -E '^[<>]' | grep -vE '^[<>] ... plan/' || echo "ok: nothing outside plan/ changed"
ls /tmp/vt_* 2>/dev/null || echo "ok: scratch removed"
# Expected: both "ok" lines. The report's ids/counts must be verbatim copies of the tails.
```

## Final Validation Checklist

### Technical Validation
- [ ] Sweep exit 0, 0 failed / 0 errors, passed ≥ baseline; npm `fail 0`; tsc clean; run.sh ALL GREEN or SKIPPED.
- [ ] Two timeouts used on every command; no excluded suite run; no daemon started.

### Feature Validation
- [ ] Report in the fixed format with verbatim summary lines, HEAD sha, `Fixes applied: none`.
- [ ] If red: failing ids verbatim and the task stopped (no fix, no retry loop).

### Code Quality Validation
- [ ] Scope delta: nothing outside `plan/` changed; scratch removed.

### Documentation & Deployment
- [ ] Optional mirror `sweep_results.md` (≤ 60 lines) matches the reported numbers.

## Anti-Patterns to Avoid

- ❌ Don't fix, edit, stash, or revert ANYTHING — red means report verbatim + stop.
- ❌ Don't run test_feed_audio.py / test_streaming.py / test_idle_and_gpu.sh / e2e_virtual_mic.sh.
- ❌ Don't run the daemon in the foreground or call voicectl; no suite here needs them.
- ❌ Don't run without both timeouts; don't retry a 124 — report "wedged".
- ❌ Don't lose the exit code in a pipe (set pipefail first; capture `$?` right after the pipeline).
- ❌ Don't paraphrase counts or failing ids; don't run `npm ci`/install anything; don't create S3's file.
- ❌ Don't use an absolute "only N files" scope check — the tree already holds pipeline/parallel entries.

## Confidence Score

**9/10** — all four commands were run live this session and are green (2052/3/0 in 138.8 s; pi
312/3/0; tsc clean; neovim 100/32/52/21), the toolchain and node_modules are present, and the task
changes nothing. Residual −1: the in-flight S3 edits `streaming.py` and adds a test file, so the
sweep's pass count at execution will be higher than the baseline and a transient red is possible if
the run starts before S3 finishes — the red-handling rule (verbatim ids, stop, no fix) covers it.

## Supervisor Amendments

2026-12-16 — supervisor decision_1 (procedural; scope, criteria and mandated commands unchanged).
Reason: the first sweep went red on a single pre-existing id
(`tests/test_native_socket.py::test_queue_fault_then_lost_still_terminates_fast`) that passed on the
one-shot isolation re-run; the literal "red ⇒ stop" rule then blocked the adapter suites.

- **Flake exception to §(e) / Task 1 RED:** if the sweep's ONLY failing ids are in test files the
  changeset did not touch (none of the 12 round-001 commits modified them) AND each such id passes
  on the one-shot isolation re-run, the agent MAY re-run the FULL hermetic sweep exactly ONCE more
  (same command, same two timeouts; `--lf` / per-file runs are NOT a substitute).
- If that re-run is green: record BOTH attempts verbatim in the report (first run's failing id +
  isolation re-run result + second run's summary line), then continue with Tasks 2–4 as written.
- If the re-run is red again (any id) or wedges (124): report verbatim and stop — no further retries.
- Still fix NOTHING: no test edits, no source edits, no stash/revert.

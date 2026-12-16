# PRP — P1.M1.T1.S1: Hermetic whole-directory sweep at HEAD (regression baseline)

## Goal

**Feature Goal**: Re-establish the **known-good regression floor** for round 010 by running the hermetic whole-directory pytest sweep exactly once at HEAD (`939f2c2` — a plan-docs-only commit on top of the round-004 fix commit `62ac79a`), recording passed/skipped/failed counts and duration in `plan/010_8767744c76e2/architecture/regression_baseline.md`, and triaging every FAILED by the repo's set-diff rule — fixing ONLY new failures traceable to the round-004 changes (streaming pending-candidate hold / pure-correction exemption; `compile_rules(retire_terms)` / `_merge_profile_entries` in vocabulary.py; editor counting in focus.py), recording pre-existing failures with evidence.

**Deliverable**: (1) the sweep result appended to `regression_baseline.md` under "Results appended by implementing subtasks" (date, HEAD, exact command, counts, duration, environment notes); (2) a triage table: every FAILED/ERROR name → classified `round-004 regression (fixed)` / `pre-existing (evidence)` / `flaky (evidence + rerun)`; (3) any fixes for round-004 regressions, each with its own targeted test; (4) a green re-sweep (or the documented pre-existing-failure list) as the floor.

**Success Definition**: (a) the sweep ran under the two-timeout rule (`timeout 1500` inner, bash-tool ≥ 1600) with the two real-model suites excluded and completed — not killed; (b) counts + duration recorded; (c) every FAILED triaged with evidence; (d) `tests/test_daemon.py` shows a CLEAN run (any FAILED there is a NEW failure per AGENTS.md); (e) no blanket skips / no behavior changes to fake parity; (f) the baseline doc's last-recorded state is a green sweep or an explicit evidence-backed pre-existing list; (g) no daemon foregrounded, no untimed `voicectl`, no E2E shell scripts, no GPU suites.

## User Persona

**Target User**: Every later subtask in this phase (T11 coverage audits, T11c GPU-gated evidence, adapter parity, docs sync) — they all diff their post-change results against this floor to prove "no new failures".

**Use Case**: A T11b correction-path change makes `test_daemon_vocab_partial.py` fail; the agent consults the baseline to see it was green here → it's their regression, not a pre-existing red.

**Pain Points Addressed**: The round-004 fix commit (`62ac79a`) changed `streaming.py`, `vocabulary.py`, `focus.py`, `daemon.py` and 15+ test files **after** the last validation, whose final gate recorded `Ran now: nothing`; the breakdown research's own sweep attempt was killed ~5 s after launch by a session reload (0 bytes of output). Nothing in the tree has been re-verified since the fixes landed.

## Why

- **PRD §6 T10 / AGENTS.md discipline:** "Follow AGENTS.md timeouts and the daemon-suite baseline set-diff rule." `tests/test_daemon.py` "expects a CLEAN run … any FAILED name is a new failure."
- **The contract's explicit mandate:** run the sweep once; record; triage by set-diff; fix only round-004-traceable new failures; pre-existing = recorded with evidence, never silently patched; no blanket skips, no parity-faking behavior changes.
- **Why it must be a background run:** the sweep takes ~126 s warm (last on-record figure `1930 passed, 2 skipped in 126.26 s` on the pre-vocabulary tree) and is a non-trivial command — AGENTS.md Rule 1/2 require inner GNU `timeout` + bash-tool backstop, and the previous attempt died with the session. A `bg_run` with `surviveReload`-style detachment plus the durable notification is the safe shape; the output must be bounded (a single `-q` summary + `-rs` skip reasons; no per-test verbosity flooding).

## What

Run the mandated sweep command once, capture the summary, append it to the baseline doc, triage any reds, fix round-004 regressions only, re-run the affected files, and (if fixes landed) re-run the sweep to confirm green. No source changes except round-004-regression fixes with their own tests; no config/README/adapter changes.

### Success Criteria

- [ ] Sweep command exactly as contracted: `timeout 1500 .venv/bin/python -m pytest tests -q -p no:cacheprovider -rs --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py` (bash-tool timeout ≥ 1600); completed, summary captured.
- [ ] `regression_baseline.md` gains an S1 entry: date, HEAD, command, passed/skipped/failed, duration, notes (e.g. pytest warnings).
- [ ] Every FAILED/ERROR listed with classification + evidence; `test_daemon.py` specifically confirmed CLEAN (or its failures triaged as NEW).
- [ ] Round-004 regressions fixed with a targeted test each; pre-existing failures recorded (not patched); flaky ones re-run individually with the outcome noted.
- [ ] If any fix landed: full re-sweep green (or the documented pre-existing list unchanged).
- [ ] Exclusions honored: `test_feed_audio.py`/`test_streaming.py` NOT run; no daemon/voicectl/E2E scripts/GPU suites.

## All Needed Context

### Context Completeness Check

_Pass._ The HEAD state, the exact command and timeouts, the baseline file's structure and where to append, the set-diff rule, the three round-004 seams (with their HEAD line numbers), the prior whole-directory figure, and the execution shape that avoids the previous attempt's death are all verified below.

### Verified Current State (re-verified this session)

**HEAD:** `939f2c2` "Add task breakdown and architecture research" on top of **`62ac79a`** "round-004 fixes: editor counting, live vocab, lint" (on top of `a4e330b`, the round-003 sign-off). `62ac79a` touched `voice_typing/daemon.py` (+10/−), `voice_typing/focus.py` (+73), `voice_typing/streaming.py` (+74), `voice_typing/vocabulary.py` (+133), and 15+ test files (`test_focus.py` +101, `test_vocabulary_store.py` +98, `test_vocabulary_correct.py` +41, `test_daemon_vocab_partial.py` +93, `test_native_editor_journeys.py` +182, plus edits to `test_daemon.py`, `test_editor_session.py`, `test_native_lifecycle.py`, `test_native_socket.py`, `test_native_teardown.py`, `test_typing_backends.py`, `test_voicectl_recover.py`, `test_zero_diff_rewind.py`, `pi_t10c_pty.py`, and asr-lab lint). Tree clean except `plan/` (one orchestrator `.pending_delta_hash` deletion).

**The round-004 seams at HEAD (the ONLY code a new failure may be traced to for a fix):**
- `voice_typing/streaming.py` — pending-candidate hold + pure-correction exemption: comments at :263-264 ("the pending-candidate hold and the pure-correction exemption below are byte-identical no-ops without them"), :677 ("pure-correction exemption lands it immediately"), :763 ("Round-004 BUG-002: EXCEPT a pure-correction divergence"), :771 ("PERSISTENT divergence (>= debounce) OR pure-correction divergence").
- `voice_typing/vocabulary.py` — `compile_rules(..., retire_terms=())` :196-212 (round-004 BUG-003: implicit self-rule retirement), `_merge_profile_entries(default_entries, own_entries, …)` :240, used at :417-420 (`merged, retired = …; rules=compile_rules(merged, retire_terms=retired)`).
- `voice_typing/focus.py` — editor counting (round-004 BUG-001: hotkey/editor counting under the focused window pid; `+73` lines; pinned by `tests/test_focus.py` +101).

**The baseline file `plan/010_8767744c76e2/architecture/regression_baseline.md` (42 lines):** states "P1.M1.T1.S1/S2/S3 own this file and append their measured results here"; the research-measured table (9 vocab suites **185 passed in 2.98 s**; whole-directory sweep **NOT COMPLETED** — killed ~5 s after launch; lint/Pi/Neovim/CI legs not run = S2/S3's); "Reference points": last whole-directory figure **`1930 passed, 2 skipped, 1 warning in 126.26 s`** (pre-vocabulary tree), the `test_daemon.py` CLEAN rule, the triage rule; "Machine state": GPU ~215 MiB free (irrelevant here — hermetic), `voice-typing` unit active with models unloaded; and the empty section **"## Results appended by implementing subtasks"** where S1 appends.

**AGENTS.md rules that bind:** two-timeout rule on every non-trivial command (inner GNU `timeout`, bash-tool timeout above); `tests/test_daemon.py` "Expects a CLEAN run … any FAILED name is a new failure"; the REAL-MODEL suites are exactly `test_feed_audio.py` and `test_streaming.py` (excluded via `--ignore`); never foreground the daemon; never an untimed `voicectl`; the E2E/idle shell scripts are out of scope. `tests/` has 67 `.py` files; the sweep runs 65 of them.

**Why the previous attempt died:** a foreground `bash` call that blocks ~2+ minutes is lost to a session reload (the research note: "killed by a session reload ~5 s after launch (0 bytes of output)"). Use `bg_run` (durable completion notification; the task survives the turn ending) rather than a foreground blocking call — and do not poll; the notification wakes the follow-up turn.

### Documentation & References

```yaml
- docfile: plan/010_8767744c76e2/architecture/regression_baseline.md
  why: THE deliverable file — already structured with the research-measured table, reference points, and
       the empty "Results appended by implementing subtasks" section where S1 appends its entry.
  critical: "Append; do not rewrite the research rows. Downstream agents treat the LAST recorded state as
            the known-good floor."
- docfile: plan/010_8767744c76e2/architecture/findings.md
  why: Context on why nothing was re-verified (final gate ran nothing; 62ac79a is the fix; vocab suites
        185 green) and that the research's sweep launch died with the session.
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/validation_report.md  +  checks/final-gate-post-fix.md
  why: The 4 issues 62ac79a claims to fix (BUG-001 editor counting, BUG-002 live-correction stall,
       BUG-003 profile override, BUG-004 lint) and the gate's 'Ran now: nothing' — the reason this sweep exists.
  critical: "The validation's 4 issues are the hypothesis list for triage: a red in focus/streaming/vocab
            territory points at 62ac79a; anything else is a candidate pre-existing failure."
- file: AGENTS.md (repo root)
  why: The two-timeout rule; the test_daemon.py CLEAN/set-diff rule; the real-model-suite exclusion list;
       the hang vectors (daemon/voicectl/E2E scripts) this subtask must never touch.
- file: tests/G1_BASELINE.md
  why: The historical pre-existing-failure record (G1 CPU addendum closure note). If a FAILED name appears
        here as a documented legacy red, that is 'pre-existing (evidence)'; the AGENTS.md rule says the
        formerly-failing daemon cases are ALL fixed, so a test_daemon.py FAILED is NEW regardless.
```

### Current Codebase tree (relevant slice)

```bash
/home/dustin/projects/voice-typing/            # HEAD 939f2c2 (plan docs) on 62ac79a (round-004 fixes)
├── tests/                                      # 67 .py files; sweep runs 65 (excludes test_feed_audio.py, test_streaming.py)
├── AGENTS.md                                   # two-timeout rule; test_daemon.py CLEAN rule; hang vectors
├── tests/G1_BASELINE.md                        # historical legacy-red record (evidence source for 'pre-existing')
└── plan/010_8767744c76e2/architecture/
    └── regression_baseline.md                  # 42 lines; S1 appends under 'Results appended by implementing subtasks'  ← EDIT
```

### Desired Codebase tree with files to be changed

```bash
plan/010_8767744c76e2/architecture/regression_baseline.md   # MODIFY — append the S1 sweep entry + triage table
voice_typing/streaming.py | vocabulary.py | focus.py         # ONLY if a round-004 regression is proven (each fix + its own test)
tests/<the failing file>.py                                   # only alongside a proven round-004 fix
# NOTHING ELSE. No config, no README, no adapter, no GPU suites, no shell scripts.
```

### Known Gotchas of our Codebase & Library Quirks

```python
# CRITICAL #1 — RUN IT IN THE BACKGROUND; DO NOT POLL. The sweep takes ~2+ minutes (126 s warm on the
# pre-vocab tree; 65 files now). The previous attempt died because a foreground call did not survive a
# session reload. Launch with bg_run (isAgent:false; notifyOnCompletion default) and END THE TURN; the
# durable notification wakes the follow-up. Read the summary via bg_logs (bounded) once. Never loop on
# bg_status. Keep output bounded: -q (dots + summary) + -rs (skip reasons) only — no -v, no --tb=long
# in the sweep (tracebacks come from the per-file re-run of a FAILED name, with --tb=short).

# CRITICAL #2 — TWO TIMEOUTS. Inner GNU: `timeout 1500 ...` exactly as contracted. Outer: the bg_run
# timeoutSeconds >= 1600 (so the inner fires first and you observe exit 124 as 'timed out', not a kill).
# A 124 is NOT a test result — treat as 'sweep wedged': triage which file hangs (per-file runs), record,
# and never blindly re-run the whole thing.

# CRITICAL #3 — THE EXCLUSIONS ARE EXACTLY TWO. --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py
# (the REAL-MODEL suites; AGENTS.md). Do not add --ignore for anything else (that would be a blanket skip
# hiding a regression) and do not run them 'to be thorough'. The E2E shell scripts and the daemon are
# never invoked by `pytest tests` (they are .sh / not collected) — but never run them manually either.

# CRITICAL #4 — SET-DIFF TRIAGE, NOT GUESSWORK. For each FAILED/ERROR: (a) `git stash`-free evidence —
# re-run the single test at HEAD with --tb=short; (b) check tests/G1_BASELINE.md and the round-003
# validation report for the name; (c) decide: traceable to a round-004 seam (streaming hold/exemption,
# vocabulary retire/merge, focus editor counting — the line ranges above) → FIX with a targeted test;
# otherwise PRE-EXISTING → record with the traceback evidence; intermittently red → re-run 3× in
# isolation and record the outcome. test_daemon.py: ANY FAILED is NEW (AGENTS.md).

# CRITICAL #5 — NO PARITY FAKING. No xfail/skip additions, no loosening assertions to make a count
# match, no 'fixing' a pre-existing failure in this subtask (record it; the plan decides). A fix is
# legitimate ONLY for a proven round-004 regression, and must not change behavior beyond the regression.

# CRITICAL #6 — APPEND, DON'T REWRITE. regression_baseline.md's research rows stay; S1 adds a dated
# entry under 'Results appended by implementing subtasks' with: HEAD, the exact command, counts
# (passed/skipped/failed), duration, skip reasons summary, the triage table, and any fixes made
# (file:line + the test that pins each). If a fix landed, append the RE-SWEEP result too, and state
# explicitly 'this is the known-good floor for round 010'.

# GOTCHA #7 — ORDER-DEPENDENT FALSE FAILURES ARE KNOWN IN THIS REPO (BUG-006 history: torch pollution
# across files). A failure that passes in isolation but fails in the sweep is recorded as
# 'order-dependent' with both outcomes — that is evidence, not a fix target, unless it is new vs the
# last green record and traceable to round 004.

# GOTCHA #8 — SKIPS ARE RECORDED, NOT INVESTIGATED DEEPLY. -rs prints reasons; summarize them (e.g.
# '2 skipped: GPU/asset-gated T11c replay, nvim PTY opt-in'). A skip that is NOT opt-in/gated by design
# is worth one line of note for the plan.

# GOTCHA #9 — FULL-PATH DISCIPLINE: .venv/bin/python -m pytest (not bare pytest/python3 — zsh aliases).
# -p no:cacheprovider keeps .pytest_cache writes out of the tree (no stray git noise).

# GOTCHA #10 — THE `voice-typing` USER UNIT IS ACTIVE (models unloaded). The hermetic sweep never talks
# to it (private sockets / fakes per the suite headers) — do not stop/start it, and do not run voicectl.
```

## Implementation Blueprint

### Data models and structure

None — this is a measurement + triage + (conditional) regression-fix subtask. The artifact is the appended baseline record.

### Implementation Tasks (ordered)

```yaml
Task 0: PRELAUNCH — confirm state, then launch the sweep in the background.
  - RECORD: git rev-parse --short HEAD (expect 939f2c2 or a plan-docs-only successor); git status --short
    (clean except plan/).
  - LAUNCH (bg_run, name 'Hermetic pytest sweep', isAgent:false, timeoutSeconds:1700):
      cd /home/dustin/projects/voice-typing && timeout 1500 .venv/bin/python -m pytest tests -q -p no:cacheprovider -rs --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py
  - END THE TURN. On the completion notification, read the tail with bg_logs (maxBytes ~8000): the final
    summary line ('N passed, M skipped, K failed, W warnings in T s') + the -rs skip-reason block +
    any 'FAILED tests/...' short lines.

Task 1: RECORD the raw result — append to regression_baseline.md under 'Results appended by implementing
  subtasks': a dated H3 'P1.M1.T1.S1 — whole-directory hermetic sweep' with HEAD, the exact command,
  counts/duration, skip reasons, and 'Exit: 0 (green)' or 'Exit: N (K failed)'.

Task 2: TRIAGE (only if failed/errors > 0) — set-diff per Critical #4:
  - For each FAILED name: re-run it alone: timeout 120 .venv/bin/python -m pytest <nodeid> -q -p no:cacheprovider --tb=short
    (bash timeout 180). Outcomes: passes alone → order-dependent (record both); fails alone → classify.
  - Classification evidence: tests/G1_BASELINE.md; the round-003 validation_report.md; `git log -1 --format=%h -- <file>`
    and whether the failing assertion touches a round-004 seam (streaming :263/:677/:763/:771; vocabulary
    :196-212/:240/:417-420; focus editor counting).
  - Append the triage table: name | alone? | classification | evidence (one line).

Task 3: FIX round-004 regressions ONLY (if any): minimal fix confined to the seam, plus a targeted test
  (in the file that failed or its neighbor) pinning the behavior; re-run that file (timeout 300).

Task 4: If Task 3 changed code: RE-RUN the full sweep (same command, bg_run) and append the result as the
  final S1 entry: 'GREEN — known-good floor for round 010: N passed, M skipped'. If no fix landed and the
  sweep was green: mark the Task-1 entry as the floor. If pre-existing failures remain: list them with
  evidence and mark the floor as 'green except the recorded pre-existing list'.

Task 5: VERIFY (gates below). Commit only if the orchestrator directs (the baseline doc + any fix + its test).
  If asked: "P1.M1.T1.S1: hermetic whole-directory sweep baseline at 939f2c2 (+ round-004 regression fixes)".
```

### Implementation Patterns & Key Details

```bash
# The whole task is a disciplined measurement. Invariants:
#  (1) ONE sweep launch, backgrounded, two timeouts, bounded output (-q -rs), the two real-model suites excluded.
#  (2) The record is APPENDED to the existing baseline doc; the research rows are never edited.
#  (3) Triage is evidence-based set-diff: alone-rerun + G1_BASELINE/validation-report lookup + seam trace.
#  (4) Fixes are limited to proven round-004 regressions; each fix carries its own pinning test; then a
#      confirming re-sweep.
#  (5) The last recorded state in the doc is the floor every later subtask diffs against.
```

### Integration Points

```yaml
DOWNSTREAM CONSUMERS:
  - P1.M1.T1.S2 (lint + adapter suites) and S3 (CI legs) append to the SAME doc — S1 establishes the pytest
    floor they complement.
  - P1.M1.T2/T3/T4 (T11 coverage audits) and P1.M2 (T11c evidence) diff against this floor.
  - P1.M3.T1.S1 (docs sync) cites the final numbers.
CI LEGS (S3's, not S1's): raw-tokenizer prompt_engine test, Neovim PTY journey, Pi net client — S1 does NOT
  run the opt-in env-gated legs (they skip by default and will show in -rs if collected that way).
NO CODE CHANGES unless a round-004 regression is proven (then: streaming.py / vocabulary.py / focus.py + the pinning test).
```

## Validation Loop

> Every command: inner GNU `timeout` + bash-tool timeout above it (AGENTS.md). The sweep itself: bg_run with timeoutSeconds ≥ 1600; do not poll — the notification wakes the follow-up.

### Level 0: Prelaunch state

```bash
cd /home/dustin/projects/voice-typing
git rev-parse --short HEAD            # 939f2c2 (or plan-docs-only successor)
git status --short | grep -vE 'plan/' # empty
ls tests/test_feed_audio.py tests/test_streaming.py   # both exist → the --ignore flags are meaningful
```

### Level 1: The sweep completed and was recorded

```bash
cd /home/dustin/projects/voice-typing
grep -n "P1.M1.T1.S1" plan/010_8767744c76e2/architecture/regression_baseline.md | head -3   # the appended entry exists
grep -nE "passed|skipped|failed" plan/010_8767744c76e2/architecture/regression_baseline.md | tail -4
grep -q "timeout 1500 .venv/bin/python -m pytest tests -q -p no:cacheprovider -rs --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py" plan/010_8767744c76e2/architecture/regression_baseline.md && echo "L1 PASS: exact command recorded"
# Expected: a dated S1 entry with counts + duration + the exact command; no 'NOT COMPLETED' for the S1 row.
```

### Level 2: Triage completeness (only if failures)

```bash
cd /home/dustin/projects/voice-typing
# Every FAILED name from the sweep must appear in the triage table with a classification + evidence line:
# (implementer: cross-check the bg_logs FAILED list against the doc's table)
grep -c "classification\|round-004 regression\|pre-existing\|order-dependent" plan/010_8767744c76e2/architecture/regression_baseline.md
grep -n "test_daemon.py" plan/010_8767744c76e2/architecture/regression_baseline.md | tail -2   # explicit CLEAN/NEW statement
# Expected: each FAILED has a row; test_daemon.py has an explicit 'CLEAN' or 'FAILED <names> — NEW' line.
```

### Level 3: Any fix is scoped + pinned + re-swept

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only | grep -vE 'plan/' 
# Expected: ONLY regression_baseline.md, or that plus {streaming.py|vocabulary.py|focus.py} + exactly the pinning test file(s).
git diff voice_typing/ | grep -E '^\+.*(skip|xfail)' && echo "L3 FAIL: blanket skip introduced" || echo "L3 PASS: no skip/xfail added"
grep -q "known-good floor" plan/010_8767744c76e2/architecture/regression_baseline.md && echo "L3 PASS: floor statement present"
# If code changed: the doc must show a RE-SWEEP entry after the fix (grep the second 'passed' row dated after the fix).
```

### Level 4: Scope — no forbidden commands, no stray artifacts

```bash
cd /home/dustin/projects/voice-typing
git status --short | grep -vE 'plan/' | grep -vE 'regression_baseline|streaming\.py|vocabulary\.py|focus\.py|tests/test_' && echo "L4 FAIL: unexpected file" || echo "L4 PASS: no stray artifacts"
ls .pytest_cache 2>/dev/null && echo "L4 CHECK: .pytest_cache present (should be suppressed by -p no:cacheprovider)" || echo "L4 PASS: no cache dir written"
test ! -f realtimesst.log && echo "L4 PASS: no realtimesst.log" || echo "L4 CHECK: realtimesst.log created (bounded? remove)"
# Expected: all PASS. (No daemon/voicectl/E2E evidence can appear by construction; confirm no cache/log strays.)
```

## Final Validation Checklist

### Technical Validation
- [ ] Sweep launched once via bg_run with `timeout 1500` inner and ≥ 1600 outer; completed (not killed); summary captured.
- [ ] `regression_baseline.md` appended with HEAD, exact command, counts, duration, skip reasons.
- [ ] Every FAILED triaged (alone-rerun + evidence + classification); `test_daemon.py` explicitly CLEAN or its failures marked NEW.
- [ ] Any fix confined to a proven round-004 seam with a pinning test; re-sweep recorded; "known-good floor" stated.
- [ ] No cache/log strays; no forbidden commands.

### Feature Validation
- [ ] The two real-model suites excluded; 65 files ran.
- [ ] No blanket skips / no assertion loosening / no parity faking.
- [ ] Pre-existing failures (if any) recorded with evidence, not patched.

### Code Quality Validation
- [ ] Fixes (if any) minimal, seam-confined, each with a targeted test; no behavior change beyond the regression.
- [ ] Baseline entry dated, structured (table), and appended without altering the research rows.

### Scope Boundary Validation
- [ ] S2 (lint/adapters) and S3 (CI legs) not pre-empted; their rows untouched.
- [ ] No config/README/adapter/docs changes; no daemon/voicectl/E2E/GPU runs.

---

## Anti-Patterns to Avoid

- ❌ Don't run the sweep in a foreground blocking call — it dies with a session reload (the previous attempt). Background it and end the turn; never poll.
- ❌ Don't run it without BOTH timeouts, or with the bash-tool timeout at/below the inner `timeout 1500`.
- ❌ Don't add `--ignore` beyond the two real-model suites, and don't run them "to be thorough" — both hide or invite the exact regressions/hangs the rules exist for.
- ❌ Don't run the daemon, `voicectl`, or the E2E/idle shell scripts; don't touch the active `voice-typing` unit.
- ❌ Don't patch a pre-existing failure, add xfail/skip, or loosen an assertion to make the count match — record with evidence; the plan decides.
- ❌ Don't fix anything not traceable to the three round-004 seams (streaming hold/exemption; vocabulary retire/merge; focus editor counting) — and then only with a pinning test.
- ❌ Don't treat an order-dependent red as a code bug without the isolation evidence (alone-passes vs in-sweep-fails) — record both.
- ❌ Don't rewrite the research rows of `regression_baseline.md`; append only.
- ❌ Don't use `-v`/`--tb=long` on the whole sweep (output flood); tracebacks come from per-file re-runs with `--tb=short`.
- ❌ Don't treat exit 124 as a test result — it's a wedge; triage per file.

---

## Confidence Score

**9.5/10** for one-pass success. The command, timeouts, exclusions, HEAD state, the baseline file's append point, the set-diff rule, the three round-004 seams with HEAD line numbers, the prior whole-directory figure, and the reason the last attempt died are all verified against the live tree and docs. The task is mechanical (one background sweep, one appended record, evidence-based triage). The −0.5 is inherent: the sweep's outcome is unknown until it runs (a wedge or an unexpected red would route through the documented triage path rather than fail the subtask), plus the standard flakiness risk of a 65-file run.

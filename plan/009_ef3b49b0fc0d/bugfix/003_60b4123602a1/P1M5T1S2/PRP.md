# PRP — P1.M5.T1.S2: Final regression sweep — hermetic pytest, Neovim and Pi suites, CLI probes

## Goal

**Feature Goal**: Run the round-003 **final regression sweep** on the completed changeset — the five
verification commands from `architecture/decisions_and_open_items.md:43-51` — under AGENTS.md dual
timeouts, confirm each is **green**, fix ONLY regressions attributable to this changeset, and record
per-suite counts in an evidence record. Anything failing in an untouched area is **reported, not
papered over** (no skip/xfail/weakened assertion).

**Deliverable** (1 NEW evidence record + the task report; source/test edits ONLY on a real
changeset-attributable regression):
- `plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/regression_sweep_003.md` — per-suite
  table (command, inner/outer timeouts, exit code, counts, wall time, verdict), any fixes applied
  (file | change | failing test), and an honest failure list for untouched areas (precedent:
  `architecture/t11c_results.md`, `cancel_cli_and_suite.md`).

**Success Definition**:
- (a) `tests/test_daemon.py`: **0 failed** (collected **297** at research time; baseline 292 passed at
  hunt target — grew with round-003 tests). Record the LIVE count, never copy.
- (b) Whole-directory hermetic sweep: **0 failed** (the hunt-target run was 1657 passed + 1
  order-dependent false failure, BUG-006 — closed by P1.M3.T1.S1; the set now collects **1932**).
- (c) `integrations/neovim/tests/run.sh`: every lua suite ok; (d) `integrations/pi` `npm test`: ok.
- (e) CLI probes return exactly **64 / 0 / 2 / 64** (verified LIVE this session: `status --bogus`→64,
  `vocab --help`→0, `cancel`→2, `start --vocab nope`→64).
- (f) Every failure was classified (changeset regression → fixed with a test; untouched → reported
  with test id + traceback tail); the full sweep re-run green after any fix.

## User Persona

**Target User**: the changeset owner / plan orchestrator (P1.M5 closes round 003) and the next
round's reviewer, who reads `regression_sweep_003.md` as the signed-off evidence that BUG-001…009
fixes + the personal-vocabulary feature landed without regressions.

**Use Case**: All subtasks are Complete/Implementing; this is the last gate before the round closes.
**Pain Points Addressed**: order-dependent false reds (BUG-006 class) and silent cross-suite
regressions (a focus/ctl/daemon edit breaking a neighboring suite) are caught here, in one sweep.

## Why

- The nine fixes + §4.11 vocabulary touched hot paths (focus.py, ctl.py, daemon.py cancel/seed/arm,
  typing_backends.py TmuxBackend, hotkey.lua, Pi TS codec); only a full sweep proves they compose.
- The whole-directory run was red at the hunt target (torch pollution); this is the proof it is green.
- `tests/test_streaming_vocab_casing.py` sits inside the ignored `tests/test_streaming.py`'s name
  space but is a distinct file — it IS collected by the sweep; do not widen the `--ignore`.

## What

### Success Criteria
- [ ] (a)–(f) above, each with exit codes + counts recorded LIVE (not copied from this PRP).
- [ ] `git status --porcelain` + HEAD recorded in the evidence file (the parallel S1 doc sync may be
      mid-flight; note whether its 5 doc files are present so the run is reproducible).
- [ ] No daemon foregrounded; no real-model suites run; every `voicectl` under `timeout 30` with
      `XDG_RUNTIME_DIR=/nonexistent` (cannot reach a live daemon).

## All Needed Context

### Context Completeness Check
_Pass._ The implementer gets the exact five commands with both timeouts, LIVE-verified expected
values, the attribution/fix policy, the untouched-area rule, the BUG-006 diagnosis recipe, and the
evidence-record format. No inference required.

### Documentation & References

```yaml
# MUST READ — this item's research (LIVE-verified counts + codes this session).
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M5T1S2/research/regression_sweep_baselines.md
  why: "Baselines-now (297 / 1932 collected; CLI 64/0/2/64), the 5 commands with bash timeouts,
        attribution policy + touched-area list, the parallel-S1 config.toml risk, BUG-006 recipe."

# MUST READ — the spec for the commands (authoritative).
- file: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/decisions_and_open_items.md
  why: "§Verification commands (:43-51) — the five commands + inner/outer timeouts; §open items for
        what the round changed (the touched-area list for attribution)."
- file: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/system_context.md
  why: "§Test conventions (:39-50): baselines, the in-process ControlServer/ctl.main test patterns,
        the fakes' line anchors, 'never modify PRD.md or TEST_RESULTS.md'."

# MUST READ — repo rules that bind a test-RUN item directly.
- file: AGENTS.md
  why: "Rule 1 two timeouts; `voicectl` ALWAYS under timeout; Rule 3 /tmp is a RAM tmpfs (bounded
        scratch, `-p no:cacheprovider`); never run the daemon in the foreground."
  critical: "Exit 124 = the inner timeout fired (wedged) — NOT a pytest failure. Do not retry blind;
             localize per-file under `timeout 120 … -q`."

# MUST READ (cross-ref) — the parallel doc-sync item's contract.
- file: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M5T1S1/PRP.md
  why: "S1 MODIFYs 5 doc surfaces incl. config.toml COMMENTS. If test_config /
        test_config_repo_default fail after S1 lands, the fix locus is the config.toml edit (TOML
        broken or a default changed), never the drift-guard test."

# External — pytest exit semantics.
- url: https://docs.pytest.org/en/stable/reference/exit-codes.html
  why: "0 green; 1 failures; 2 interrupted/collection error; 5 nothing collected. Distinct from
        timeout's 124."
```

### Current Codebase tree (relevant slice)

```bash
tests/                      # hermetic set collects 1932 (ignore test_feed_audio.py, test_streaming.py)
├── test_daemon.py          # 297 collected — gate (1)
├── test_cuda_check.py      # autouse heavy-import blocker (BUG-006 fix) — pollution canary
└── test_{focus,vocabulary_correct,daem on_vocab*,native_vocab_profile,streaming_vocab_casing,…}.py
integrations/neovim/tests/run.sh   # lua suites, each nvim --headless wrapped 20-60 s — gate (3)
integrations/pi/package.json        # "test": node --test <17 files> — gate (4)
.venv/bin/voicectl                 # gate (5), always XDG_RUNTIME_DIR=/nonexistent + timeout 30
plan/009_…/architecture/            # t11c_results.md, cancel_cli_and_suite.md (record precedent)
```

### Desired Codebase tree

```bash
plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/regression_sweep_003.md   # NEW — the record
# source/test edits ONLY for a changeset-attributable regression (expected: none)
```

### Known Gotchas

```python
# CRITICAL #1 — TWO timeouts every time. Inner GNU `timeout` + bash-tool timeout ABOVE it:
#   (1) 500/560  (2) 1500/1560  (3) 150/200  (4) 300/360  (5) 30/45 per probe. Exit 124 ⇒ wedged:
#   do NOT re-run into it; localize with `timeout 120 .venv/bin/python -m pytest <file> -q`.

# CRITICAL #2 — ALWAYS `.venv/bin/python -m pytest` (zsh aliases python/pytest). Never bare pytest.

# CRITICAL #3 — `voicectl` has NO socket read timeout (ctl.py makefile) — a live daemon can wedge it
#   forever. Every probe: `XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl …; echo $?`.
#   /nonexistent guarantees "daemon not running" (exit 2) without touching the real socket dir.

# CRITICAL #4 — do NOT widen the --ignore list. `--ignore=tests/test_streaming.py` matches that FILE
#   only; test_streaming_vocab_casing.py, test_streaming_commit.py etc. MUST run. test_feed_audio.py
#   and test_streaming.py are the real-model suites (T11c covered them; GPU-gated) — never here.

# CRITICAL #5 — ATTRIBUTION. Fix only if the failing test exercises a round-003 touched area
#   (focus.py, typing_backends.py TmuxBackend, ctl.py, daemon.py seed/cancel/vocab, hotkey.lua,
#   vocabulary.py, Pi TS codec/settings, test_cuda_check.py blocker). Untouched ⇒ REPORT
#   (test id + `--tb=short` tail), never paper over. No xfail/skip/loosened assert. Ever.

# CRITICAL #6 — BUG-006 class: a failure that appears ONLY in the whole-directory run (passes alone)
#   is order-dependent heavy-import pollution. Check the autouse blocker in tests/test_cuda_check.py
#   is still `autouse=True`, and grep the new round-003 tests for module-scope
#   `import torch|ctranslate2|RealtimeSTT`. Fix the IMPORTING test (lazy import / monkeypatch), not
#   the canary.

# CRITICAL #7 — the parallel S1 edits config.toml comments. If config drift guards go red, inspect
#   the TOML (a broken comment line / changed default) — fix the config.toml edit, not the test.

# CRITICAL #8 — run (2) takes ~2+ min; run.sh up to 150 s; npm up to 300 s. Use the bash `timeout`
#   param, never a foreground daemon, never an untimed anything. Logs: pipe to `tail`/`tee` into ONE
#   bounded file under the work-item research/ dir if you need the full output (tmpfs discipline).

# CRITICAL #9 — record what you MEASURE. Collected-now: test_daemon 297, sweep 1932 (research
#   session). The implementing run's numbers are authoritative; record them + HEAD + wall times.
#   Counts grow with S1-adjacent or late tests — a delta vs 297/1932 is not itself a failure.

# CRITICAL #10 — EXIT CODES: never branch on `$?` after a `| tail` pipeline — that is tail's status
#   (always 0), so a failed suite, a run.sh FAILURES exit, an npm failure, or an inner timeout firing
#   (124) would ALL be recorded as exit 0. Capture FIRST, then tail:
#       timeout 1500 <cmd> > "$LOG" 2>&1; echo "exit=$?"; tail -40 "$LOG"
#   (or `set -o pipefail` in the bash-tool shell before the pipeline). Record the echoed `exit=` value
#   — it is the ONLY number the decision tree (Task 6) and the evidence table may use. Gate (1) and the
#   CLI probes already capture `$?` directly (no pipe) — keep them that way.
```

## Implementation Blueprint

### Data models — N/A (evidence record only). Record schema:
`suite | command | inner/outer timeout | exit | passed/failed/skipped | wall | verdict`, then
`fixes: file | change | failing test`, then `untouched-area failures: test id | tb tail | area`.

### Implementation Tasks (ordered)

```yaml
Task 0: PRE-FLIGHT — snapshot the tree state for reproducibility.
  - RUN: git rev-parse --short HEAD; git status --porcelain | head -20   (note S1's doc files present?)
  - RUN: nvidia-smi --query-gpu=memory.used --format=csv,noheader 2>/dev/null | head -1   # info only —
    the real-model suites are NOT run here regardless.
  - EXPECT: no daemon needed; nothing started. (systemctl --user is-active voice-typing is info-only.)

Task 1: GATE (1) — daemon unit suite.
  - RUN: timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no     (bash timeout 560)
  - EXPECT: `N passed`, 0 failed, exit 0 (N ≈ 297). exit 1 ⇒ Task 6; exit 124 ⇒ localize per-file.

Task 2: GATE (2) — whole-directory hermetic sweep (the BUG-006 proof).
  - RUN (exit code captured BEFORE tailing — in a pipeline `$?` is tail's, always 0; CRITICAL #10):
      LOG=plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M5T1S2/research/sweep_pytest.log
      timeout 1500 .venv/bin/python -m pytest tests -q --tb=short -p no:cacheprovider \
        --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py > "$LOG" 2>&1; echo "exit=$?"; tail -40 "$LOG"
      (bash 1560; ONE bounded log, overwritten each run — never `>>` in a loop)
  - EXPECT: `N passed`, 0 failed, exit 0 (N ≈ 1932). ANY failure ⇒ Task 6 (apply CRITICAL #6 first:
    rerun the failing file alone under timeout 120 to split order-dependence from a real regression).

Task 3: GATE (3) — Neovim lua suites.
  - RUN: LOG=plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M5T1S2/research/sweep_neovim.log
      timeout 150 integrations/neovim/tests/run.sh > "$LOG" 2>&1; echo "exit=$?"; tail -30 "$LOG"   (bash 200)
  - EXPECT: every suite "ok", exit 0. A failing lua suite ⇒ Task 6 (attributable iff hotkey.lua /
    codecs / plugin lua changed this round).

Task 4: GATE (4) — Pi adapter.
  - RUN: LOG=plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M5T1S2/research/sweep_pi.log
      (cd integrations/pi && timeout 300 npm test) > "$LOG" 2>&1; echo "exit=$?"; tail -25 "$LOG"   (bash 360)
  - EXPECT: node --test summary pass, fail 0, exit 0 (17 test files).

Task 5: GATE (5) — CLI probes (hermetic by construction).
  - RUN (each line separately; capture the code):
      XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl status --bogus; echo "exit=$?"   # 64
      XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl vocab --help;   echo "exit=$?"   # 0
      XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl cancel;         echo "exit=$?"   # 2
      XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl start --vocab nope; echo "exit=$?"  # 64
    (bash timeout 45 each)   — verified LIVE this session: 64 / 0 / 2 / 64.

Task 6: (ONLY IF a gate is red) CLASSIFY → FIX or REPORT → RE-RUN.
  - REPRODUCE alone: timeout 120 .venv/bin/python -m pytest <file> -q --tb=short   (bash 180)
  - PASSES ALONE ⇒ order-dependence (CRITICAL #6): find the importer; fix THAT test's import.
  - FAILS ALONE ⇒ real. In a round-003 touched area (CRITICAL #5 list)? ⇒ keep/add a failing test,
    fix the SOURCE at the root, re-run the single file, then the FULL gate (2) again. In an untouched
    area ⇒ REPORT it in the record with test id + tb tail; do NOT edit.
  - NEVER: skip/xfail, loosen an assert, edit a drift-guard test to match a broken committed file,
    widen --ignore, or "fix" by retrying.

Task 7: WRITE architecture/regression_sweep_003.md (the deliverable).
  - CONTENT: date, HEAD, git-status note (S1 present?), the 5-row suite table with LIVE counts +
    exit codes + wall times, fixes table (or "none"), untouched-area failure list (or "none"),
    verdict line: GREEN or HONEST-RED with the list. ≤120 lines. Counts only — no recognition text.
  - DO NOT edit PRD.md / TEST_RESULTS.md / tasks.json / prd_snapshot.md / .gitignore.
```

### Implementation Patterns & Key Details

```python
# The decision tree (every gate):
#   exit 0 + "0 failed"            → record row, next gate.
#   exit 1 (FAILURES)              → Task 6: single-file repro → order-dependent? (CRITICAL #6)
#                                     → touched area? fix SOURCE + test → re-run file → re-run gate (2)
#                                     → untouched? REPORT (id + tb tail). Never paper over.
#   exit 2 (COLLECTION/usage)      → an import error in a test module or conftest — Class A: fix the
#                                     importing module/test; re-run.
#   exit 124 (inner timeout FIRED) → WEDGED (thread/socket regression). NOT a retry. Localize per-file
#                                     under timeout 120; clean up stray processes if any (there should
#                                     be none — these suites are hermetic); report if unresolvable.
#   node --test non-zero / run.sh  → read the failing suite's name; same attribution rule.
```

### Integration Points

```yaml
CONSUMES: all completed round-003 subtasks (code as landed on HEAD); the 5 commands (decisions_and_open_items.md:43-51)
PRODUCES: plan/009_…/architecture/regression_sweep_003.md  (+ source/test fixes ONLY on attributable regressions)
PARALLEL-SAFE: S1 (doc sync) edits .md + config.toml comments only — zero code overlap; if S1 breaks the
  TOML, the config drift guards catch it (fix locus = config.toml, CRITICAL #7). Record S1's presence.
DOES NOT RUN: test_feed_audio.py / test_streaming.py (real-model, GPU — T11c), the daemon, systemctl
  start/stop, pactl, any desktop surface.
```

## Validation Loop

### Level 1: Syntax & Style — N/A for a run item; if Task 6 edits Python:
```bash
ruff check <edited files> --fix && ruff format <edited files>   # zero errors; py_compile gate only (no mypy)
```

### Level 2: The five gates ARE the verification (run in Task order, dual timeouts per CRITICAL #1)
```bash
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no                 # bash 560
R=plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M5T1S2/research   # ONE bounded log per gate; exit captured BEFORE tailing
LOG=$R/sweep_pytest.log; timeout 1500 .venv/bin/python -m pytest tests -q --tb=short -p no:cacheprovider \
  --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py > "$LOG" 2>&1; echo "exit=$?"; tail -40 "$LOG"   # bash 1560
LOG=$R/sweep_neovim.log; timeout 150 integrations/neovim/tests/run.sh > "$LOG" 2>&1; echo "exit=$?"; tail -30 "$LOG"   # bash 200
LOG=$R/sweep_pi.log; (cd integrations/pi && timeout 300 npm test) > "$LOG" 2>&1; echo "exit=$?"; tail -25 "$LOG"   # bash 360
for a in "status --bogus" "vocab --help" "cancel" "start --vocab nope"; do
  XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl $a >/dev/null 2>&1; echo "$a -> $?"; done  # bash 45
# Expected: gate1 N passed/0 failed; gate2 N passed/0 failed; gate3 all ok; gate4 pass fail 0; gate5 64 0 2 64.
```

### Level 3: Post-fix regression proof (only if Task 6 changed anything)
```bash
R=plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M5T1S2/research; LOG=$R/sweep_pytest_postfix.log   # exit captured BEFORE tailing
timeout 1500 .venv/bin/python -m pytest tests -q --tb=short -p no:cacheprovider \
  --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py > "$LOG" 2>&1; echo "exit=$?"; tail -3 "$LOG"   # exit MUST be 0 (bash 1560)
git status --porcelain    # only the attributable fix files + the new record (S1's docs may appear)
```

### Level 4: Record integrity
```bash
R=plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/regression_sweep_003.md
test -f "$R" && wc -l "$R"                      # exists, ≤120 lines
grep -c 'exit' "$R"                             # ≥5 rows carry an exit code
grep -qiE 'GREEN|HONEST-RED' "$R" && echo "verdict present"
grep -q "$(git rev-parse --short HEAD)" "$R" && echo "HEAD recorded"
```

## Final Validation Checklist

### Technical
- [ ] All 5 gates run under dual timeouts; exit codes + LIVE counts + wall times recorded.
- [ ] gate (1) 0 failed; gate (2) 0 failed (BUG-006 stays closed); (3) all ok; (4) fail 0; (5) 64/0/2/64.
- [ ] Any edit: ruff clean; single-file green; full sweep (2) re-run green.
### Feature
- [ ] Every failure classified; fixes only in touched areas; untouched failures reported verbatim.
- [ ] No skip/xfail/loosened assert; `--ignore` list unchanged; real-model suites not run.
### Code Quality
- [ ] No green code refactored; fixes carry a test; no bare `sleep`; no unbounded logs.
### Documentation & Deployment
- [ ] `regression_sweep_003.md` written (≤120 lines, HEAD + S1-presence note); PRD/TEST_RESULTS untouched.

---

## Anti-Patterns to Avoid
- ❌ Single or missing timeouts; bare `pytest`/`python`; an untimed `voicectl` (CRITICAL #3).
- ❌ Running `test_feed_audio.py` / `test_streaming.py` or foregrounding the daemon "to be thorough".
- ❌ Widening `--ignore`, skipping/xfailing, or loosening an assertion to turn a red gate green.
- ❌ Editing a drift-guard test to match a broken committed file (config.toml from S1 — fix the file).
- ❌ Fixing an untouched-area failure silently — report it; the owner decides.
- ❌ Retrying exit 124 blindly; writing unbounded logs to the tmpfs; editing PRD.md / TEST_RESULTS.md.
- ❌ Copying this PRP's 297/1932 into the record — record what the run MEASURED.

## Confidence Score
**9/10** — all five commands are the architecture doc's own verified gates; the four CLI codes were
re-produced LIVE this session; both pytest sets collect cleanly (297 / 1932) so there is no collection
risk; the item adds one evidence record and edits code only on a real attributable regression.
Residual -1: the parallel S1 doc sync may still be landing (a mid-edit config.toml could red the
drift guards) and a whole-directory order-dependence could re-emerge from a new test — both have a
named diagnosis recipe and a fixed locus.

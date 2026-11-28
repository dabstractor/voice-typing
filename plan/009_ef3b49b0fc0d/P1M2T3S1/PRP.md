# PRP — P1.M2.T3.S1: Run bounded T10a/b and generic regression gate

## Goal

**Feature Goal**: Execute the **automated qualification gate** for PRD §4.8.1 editor dictation:
run the hermetic **T10a** (priming/compatibility), **T10b** (native lifecycle/recovery) and
**generic-migration** suite groups at the current HEAD, run the **daemon CPU baseline set-diff**
against the operative G1 addendum, investigate every NEW failure name (distinguishing real fixes
from retired lab-only/skipped cases), and record **reproducible run evidence + the unresolved
exception list in `tests/ACCEPTANCE.md`** for P1.M2.T3.S2 (T10c) to consume.

**Deliverable** (evidence + one doc edit; NO source/test changes unless a new regression is found):
1. Bounded runs (AGENTS.md dual timeouts) of the three suite groups + the daemon baseline, with
   captured FAILED-name sets and HEAD/date provenance.
2. `tests/ACCEPTANCE.md` — Mode A record: T10a/T10b/generic-migration results (commands, counts,
   FAILED names, classification), the baseline set-diff outcome, and the **unresolved exception
   list** (empty if clean). Add/update the editor-integrations row (PRD §7 #14: "T10a–c must pass
   and T10d results reported") honestly as `T10a/b PASS, T10c/d pending (S2–S4)`.
3. `tests/G1_BASELINE.md` — a **dated addendum row ONLY for demonstrated fixes** (names gone from
   the daemon FAILED set), per its operative set-diff rule. No other G1 edits.

**Success Definition**:
- (a) T10A (7 files), T10B (8 files), GEN (4 files) each run under `timeout`, all green OR every
  red named + classified; no live service/device/model/clipboard/evdev touched (tripwires intact).
- (b) `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no` (tool timeout ≥560):
  FAILED-name set diffed against the G1 CPU addendum's 20-case inventory; **zero NEW names** (a new
  name blocks release and is investigated/reported, never suppressed); GONE names → dated addendum.
- (c) Retired lab-only / newly-skipped cases recorded separately — never counted as fixes.
- (d) `tests/ACCEPTANCE.md` carries the reproducible commands, results, and the unresolved list.
- (e) `git status --short` == `tests/ACCEPTANCE.md` (+ `tests/G1_BASELINE.md` only if a fix was
  demonstrated) + this task's research artifacts. No `integrations/`, no source, no PRD/tasks.

## User Persona

**Target User**: P1.M2.T3.S2/S3/S4 (T10c real-editor qualification + T10d checklist) and the
release decision: they need to know the automated half of acceptance #14 is green and exactly
which names (if any) remain unresolved before claiming completion. **Use Case**: "Is the daemon
contract (migration, priming, native v1 lifecycle, recovery) safe to qualify against real editors,
and did this changeset regress the daemon CPU baseline?" **Pain Points**: claims without run
evidence; new daemon reds hidden inside pre-classified G1 noise; counts mistaken for identity.

## Why

- **PRD §6 T10 + §7 #14 make T10a–c a hard gate** ("T10a–c must pass and T10d results must be
  reported before claiming completion"). This task produces the T10a/b + migration evidence.
- **The G1 set-diff rule is the regression detector** for daemon changes: only the FAILED-NAME set
  is identity evidence; a new name means the changeset broke something the baseline never
  classified. `verification.md` ("Bounds and regression procedure") mandates it.
- **Hermeticity is the law** (PRD §6 T10, R.7): private sockets, fake ASR/events, deterministic
  barriers — no mic, CUDA, global key injection, systemd changes, clipboard/device rebinding.

## What

Run three hermetic groups + the daemon baseline under dual timeouts; capture FAILED-name sets;
set-diff vs G1; classify; write the ACCEPTANCE record (+ dated G1 addendum only for real fixes).

### Success Criteria

- [ ] T10A/T10B/GEN run bounded; results + FAILED names recorded with HEAD + date.
- [ ] Daemon baseline run bounded; FAILED set == G1 20-case inventory subset (no NEW names).
- [ ] Any new name: investigated, root-caused, reported as blocking (not edited away).
- [ ] ACCEPTANCE.md updated (T10a/b, migration, set-diff, unresolved list); row #14 honest.
- [ ] G1_BASELINE.md touched only by a dated fix addendum (or not at all).

## All Needed Context

### Context Completeness Check

_Pass._ The research note enumerates the exact suite groups with verified collect counts (T10A
311 / T10B 167 / GEN 127), the upstream inputs and where their checks live, the exact daemon
baseline command + the G1 addendum line anchors + the operative set-diff rule, the existing
tripwire precedents to reuse, and the hard boundaries (no live service/device/model; `/tmp` is RAM).

### Documentation & References

```yaml
# MUST READ — the qualification strategy (suite groups, fixtures, tripwires, bounds, set-diff).
- docfile: plan/009_ef3b49b0fc0d/architecture/verification.md
  why: "17 lines: per-gate reuse table (Generic migration / T10a / T10b / T10c / T10d) with the
        exact test files + evidence to capture, and 'Bounds and regression procedure' (dual
        timeouts, private sockets, barriers not sleeps, the G1 set-diff rule, Mode B last)."
  section: "ALL (whole file). T10c/T10d rows are S2–S4's — do not run them here."

# MUST READ — the pre-verified evidence plan.
- docfile: plan/009_ef3b49b0fc0d/P1M2T3S1/research/t10_gate_evidence_plan.md
  why: "§1 upstream inputs → where their checks live. §2 the three suite groups with verified
        collect counts + tripwire precedents. §3 the G1 rule + line anchors. §4 boundaries."

# MUST READ — the operative baseline + set-diff rule.
- file: tests/G1_BASELINE.md
  why: "'## G1 CPU addendum — tests/test_daemon.py' @274; '### The named 20-case inventory' @291
        (the FAILED-name set to diff against); '### Future set-diff rule (operative)' @342."
  critical: "NEW name = new failure (investigate; blocks). GONE name = fix → dated addendum.
             Removed-lab/skip = separate record, never a fix. Counts are never identity."

# MUST READ — the doc being updated (Mode A).
- file: tests/ACCEPTANCE.md
  why: "Criteria table rows 1–13 exist; PRD §7 #14 (editor integrations) needs a row: T10a/b
        automated PASS evidence here; T10c/d marked pending (S2–S4). Add a dated 'T10a/b +
        generic regression gate (P1.M2.T3.S1)' evidence section: commands, counts, FAILED names,
        set-diff outcome, unresolved exception list."
  gotcha: "Rows are very long single lines — edit with exact unique anchors; do not rewrite other
           rows or the shell evidence blocks."

# CONTEXT — PRD definitions.
- docfile: PRD.md   # §6 T10 (lines ~582-587), §7 #14 (line ~606), §4.8.1
  why: "T10a = priming/compatibility (ACK-before-capture both lanes, Unicode/multiline seeds,
        rejected-first-utterance handoff, empty/disabled prompting, lost/late priming, CLI bounds,
        no seed disclosure, plain block arm emits no partials). T10b = native lifecycle (competing
        starts, stop/disconnect, blocked receiver, wrong id/seq, duplicate ACK, queue caps,
        zero global-delivery calls even on error, migration error for bulk-text, recovery classes)."

# CONTEXT — parallel task (disjoint).
- docfile: plan/009_ef3b49b0fc0d/P1M2T2S5/PRP.md
  why: "S5 adapts whisper.nvim reference UI pieces under integrations/neovim/ ONLY. This task
        touches tests/ACCEPTANCE.md (+ maybe G1 addendum) + its research dir — no overlap."
```

### Current Codebase tree (relevant slice)

```bash
tests/
├── ACCEPTANCE.md        # EDIT (Mode A): T10a/b + migration + set-diff record, row #14
├── G1_BASELINE.md       # EDIT only for a dated demonstrated-fix addendum row
├── (T10A 7 files, T10B 8 files, GEN 4 files — RUN; listed in research §2)
└── test_daemon.py       # RUN (CPU baseline, mocked, hermetic)
integrations/            # DO NOT TOUCH (parallel S5)
```

### Known Gotchas of our codebase & Library Quirks

```bash
# CRITICAL #1 — DUAL TIMEOUTS (AGENTS.md): inner GNU `timeout` + larger bash-tool timeout on
#   EVERY pytest/CLI call. daemon baseline: `timeout 500`, tool timeout ≥ 560. Never foreground
#   the daemon; never `systemctl start`; never run the heavy shell labs (test_idle_and_gpu.sh,
#   e2e_virtual_mic.sh) — they need the GPU/live audio and are out of scope.
# CRITICAL #2 — IDENTITY = FAILED-NAME SET. Capture names with `-q --tb=no -rf` (or --tb=line);
#   diff with `comm`/`sort` against the G1 20-case inventory. Pass counts prove nothing.
# CRITICAL #3 — HERMETIC ONLY: private temp sockets/XDG, fake host/feedback/backend, injected
#   monotonic clock, Event barriers — no sleeps. Do NOT select test_recorder_host.py wholesale
#   (non-fixture cases load real ASR) — only its fake-fixture cases if needed (already covered).
# CRITICAL #4 — /tmp IS RAM (tmpfs): pipe captured output through `tail -n 400`/`head -c 200k`
#   into ONE bounded file per group under a mktemp -d with an EXIT trap; delete after.
# CRITICAL #5 — TRIPWIRES: reuse the existing monkeypatched-subprocess / forbidden-call guards in
#   tests/test_native_*.py + test_editor_pump.py. A tripwire firing = a live-path leak = NEW
#   failure → investigate; never widen a guard to make it pass.
# CRITICAL #6 — NO EDIT-TO-GREEN. A new red is reported (blocking) with the first failing frame;
#   source/test fixes belong to the owning task, not this gate. Do not reclassify G1 reds.
# CRITICAL #7 — Full paths (.venv/bin/python); zsh aliases python3/pytest. No ruff/mypy (pytest only).
```

## Implementation Blueprint

### Data models and structure

None (evidence run + Mode A doc record). The "model" is a per-group result record:
`{group, files, command, timeout, date, HEAD, passed, failed, skipped, failed_names[], classification}`.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: PREFLIGHT
  - cd /home/dustin/projects/voice-typing; git rev-parse --short HEAD (record); date -Iseconds.
  - W=$(mktemp -d /tmp/t10gate.XXXXXX); trap 'rm -rf "$W"' EXIT   # bounded scratch, RAM-backed
  - Confirm hermeticity: no `voice-typing-daemon` running needed; do NOT start/stop the service.

Task 1: T10A — priming & compatibility (hermetic)
  - CMD: timeout 400 .venv/bin/python -m pytest <T10A 7 files> -q --tb=short -rf 2>&1 | tail -n 400 > "$W/t10a.txt"   (tool timeout 460)
  - Extract: counts line + FAILED names. Expected: green (collect floor 311).

Task 2: T10B — native lifecycle & recovery (hermetic)
  - CMD: timeout 400 .venv/bin/python -m pytest <T10B 8 files> -q --tb=short -rf 2>&1 | tail -n 400 > "$W/t10b.txt"   (tool timeout 460)
  - Expected: green (collect floor 167). Tripwire failures here = live-path leak → blocking.

Task 3: GEN — generic migration (hermetic; systemd unit NOT started)
  - CMD: timeout 300 .venv/bin/python -m pytest <GEN 4 files> -q --tb=short -rf 2>&1 | tail -n 300 > "$W/gen.txt"   (tool timeout 360)
  - Expected: green (collect floor 127). Spot-assert in the output: bulk-text rejected; stream-edit
    default; plain stream/block behavior pins present (names, not counts).

Task 4: DAEMON CPU BASELINE + G1 SET-DIFF
  - CMD: timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no -rf 2>&1 | tail -n 200 > "$W/daemon.txt"   (tool timeout 560)
  - grep '^FAILED' "$W/daemon.txt" | sed 's/ - .*//' | sort > "$W/failed_now.txt"
  - Build "$W/failed_g1.txt" from tests/G1_BASELINE.md @291+ (the named 20-case inventory; parse names).
  - comm -13 failed_g1.txt failed_now.txt  → NEW names (must be EMPTY; else blocking → Task 6)
  - comm -23 failed_g1.txt failed_now.txt  → GONE names (= demonstrated fixes → Task 5 G1 addendum)
  - Also list any SKIPPED cases newly present vs the inventory (record separately, never a fix).

Task 5: RECORD in tests/ACCEPTANCE.md (Mode A)
  - Add a dated section "## T10a/b + generic regression gate (P1.M2.T3.S1, <date> @ <HEAD>)":
    per-group table (command, timeout, passed/failed/skipped, FAILED names, classification),
    the daemon set-diff outcome (NEW/GONE/SKIP lists), the "unresolved exception list" (empty or
    named + first failing frame + owner task), reproduction commands verbatim.
  - Add/update criteria row #14 (editor integrations): status "T10a/b PASS (automated, hermetic);
    T10c pending P1.M2.T3.S2/S3; T10d pending P1.M2.T3.S4" with the evidence pointer.
  - If GONE names exist: append ONE dated addendum row to tests/G1_BASELINE.md (fix demonstrated).
    If none: leave G1_BASELINE.md untouched.

Task 6: (only if NEW names) INVESTIGATE + REPORT — do not fix
  - Re-run the single failing node with --tb=long under timeout; classify (regression vs flaky vs
    retired-lab-expectation); record in the unresolved list as BLOCKING with the first failing
    frame; hand to the owning task. Never skip/xfail/edit to green.
```

### Implementation Patterns & Key Details

```bash
# Per-group run (bounded capture; dual timeouts):
timeout 400 .venv/bin/python -m pytest tests/test_prompt_engine.py tests/test_editor_protocol.py \
  tests/test_editor_protocol_vectors.py tests/test_native_socket.py tests/test_control_socket.py \
  tests/test_voicectl.py tests/test_voicectl_session.py -q --tb=short -rf 2>&1 | tail -n 400 > "$W/t10a.txt"

# FAILED-name identity + set-diff (names only; counts are not evidence):
grep '^FAILED' "$W/daemon.txt" | sed 's/ - .*//' | sort -u > "$W/failed_now.txt"
comm -13 "$W/failed_g1.txt" "$W/failed_now.txt"   # NEW → must be empty
comm -23 "$W/failed_g1.txt" "$W/failed_now.txt"   # GONE → demonstrated fixes (dated G1 addendum)
```

### Integration Points

```yaml
CONSUMED (read-only): T10A/T10B/GEN suites; tests/test_daemon.py; tests/G1_BASELINE.md inventory.
PRODUCED: tests/ACCEPTANCE.md record (+ row #14); optional dated G1 addendum row; research artifacts.
DOWNSTREAM: P1.M2.T3.S2 (T10c PTYs), S3 (Neovim), S4 (T10d checklist) consume this evidence.
DO NOT TOUCH: integrations/ (S5), source, tests/*.py, PRD.md, tasks.json, prd_snapshot.md, .gitignore,
  the systemd unit/PipeWire/clipboard/evdev; never start the daemon or the user's service.
```

## Validation Loop

### Level 1: Hermetic suite groups (the gate)

```bash
cd /home/dustin/projects/voice-typing   # each under AGENTS.md dual timeouts; capture bounded
# T10A (tool timeout 460) / T10B (460) / GEN (360) — commands in Tasks 1-3.
# Expected: all green, or every red NAMED + classified in the ACCEPTANCE record.
```

### Level 2: Daemon baseline set-diff

```bash
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no -rf 2>&1 | tail -n 200   # tool timeout ≥560
# Expected: FAILED set ⊆ G1 20-case inventory (NEW empty). GONE → dated addendum. SKIPPED recorded separately.
```

### Level 3: Record integrity

```bash
grep -n "T10a/b + generic regression gate" tests/ACCEPTANCE.md      # the dated section exists
grep -n "^| 14 " tests/ACCEPTANCE.md                                 # row #14 present, honest status
git status --short                                                    # ACCEPTANCE (+G1 only if fixes) + research
ls /tmp | grep -c t10gate                                             # 0 (scratch torn down)
```

### Level 4: Creative & Domain-Specific

Not applicable by design — no live desktop/service/device/model may be exercised (T10c/d are S2–S4).

## Final Validation Checklist

### Technical Validation
- [ ] T10A/T10B/GEN run bounded; results + FAILED names recorded with HEAD/date.
- [ ] Daemon baseline run bounded (`timeout 500`, tool ≥560); NEW-name set empty (or blocking report).
- [ ] GONE names → dated G1 addendum; SKIPPED/retired recorded separately, never as fixes.

### Feature Validation
- [ ] ACCEPTANCE.md carries T10a/b + migration evidence, the set-diff outcome, the unresolved list.
- [ ] Row #14 honest: T10a/b PASS (automated), T10c/d pending.

### Code Quality / Scope
- [ ] No source/test edits; no guard widening; no reclassification; no live path touched.
- [ ] Scratch removed; `git status --short` limited to the record files + research.

---

## Anti-Patterns to Avoid

- ❌ Don't compare pass counts — diff the FAILED-NAME set against the G1 inventory.
- ❌ Don't count a removed lab-only test or a new skip as a fix.
- ❌ Don't edit a test/source/xfail to make a new red disappear — report it as blocking.
- ❌ Don't run the heavy GPU/live labs, start the daemon/service, or call live `voicectl`.
- ❌ Don't select `test_recorder_host.py` wholesale (real-ASR cases) or T10c/T10d work.
- ❌ Don't leave unbounded logs in `/tmp` (RAM) — `mktemp -d` + `tail`-bounded files + EXIT trap.
- ❌ Don't use sleeps for races — the suites' Event barriers/injected clocks are the mechanism.
- ❌ Don't touch `integrations/` (S5), README (P1.M2.T4.S1), PRD.md, tasks.json.

---

## Confidence Score

**9/10**. Every command, suite group (with verified collect floors 311/167/127), timeout, G1
line anchor, and the operative set-diff rule is verified against the live tree; the deliverable is
a bounded run + one honest doc record. Residual risk (−1): the daemon baseline may surface a
genuinely new red (then this gate's job is to block and report it, not fix it) and the ACCEPTANCE
table's very long row lines require exact-anchor editing.

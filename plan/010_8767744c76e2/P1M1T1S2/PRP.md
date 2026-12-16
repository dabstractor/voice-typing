# PRP — P1.M1.T1.S2: Lint and adapter unit suites at HEAD

## Goal

**Feature Goal**: Close the "never re-observed" gap for three of the regression-baseline rows the round-004 fix commit (`62ac79a`) claims but never verified: (a) **lint** (BUG-004's "29 pyflakes findings in tests/ and tools/asr-lab/"), (b) the **Pi adapter unit suites** (`npm test` + `npm run typecheck`), and (c) the **Neovim adapter unit suite** (`integrations/neovim/tests/run.sh`). Run each exactly as contracted under the two-timeout rule at HEAD, fix any failure at its root (test-only fixes must not weaken an assertion; F401/F841 only for lint), and **append the measured results** to `plan/010_8767744c76e2/architecture/regression_baseline.md` (the file S1 owns and appends to).

**Deliverable**: One appended, dated entry under "## Results appended by implementing subtasks" in `regression_baseline.md` (HEAD, the three exact commands, counts, durations, exit codes, the by-design skip inventory, and "fixes: none" or each fix with file:line). Plus — only if a leg is red — the minimal root-cause fix (and, if it changes adapter behavior, that adapter's README in the same subtask).

**Success Definition**: (a) `timeout 180 /home/dustin/.local/bin/uvx ruff check --select F tests tools/asr-lab voice_typing` → **0 findings** (`All checks passed!`); (b) `cd integrations/pi && timeout 300 npm test && timeout 300 npm run typecheck` → **0 failed, typecheck exit 0** (bash-tool timeout ≥ 700); (c) `timeout 300 integrations/neovim/tests/run.sh` → **`run.sh: ALL GREEN`, exit 0** (bash-tool timeout ≥ 360); (d) the baseline doc carries the S2 entry with all three results; (e) no assertion weakened, no new skip, no logic edit in a test-only fix; (f) `git status` clean except `plan/` (+ any fix + its README). **Research pre-verified (a)–(c) are ALREADY GREEN at HEAD `939f2c2`** — the implementer re-runs to confirm and records; the expected fix count is zero.

## User Persona

**Target User**: Every later subtask in round 010 (T11 coverage audits, the T11c GPU-gated evidence run, adapter parity, docs sync) that diffs against `regression_baseline.md` as the known-good floor — and the P1.M1.T1.S3 author who appends the CI legs to the same section.

**Use Case**: A T11b change to `protocol.ts`/`protocol.lua` makes `npm test` or `run.lua` red; the agent consults the baseline, sees both suites were green here (310 Pi tests, 405+144+146+172+135+100+32+52 Neovim assertions, 21 pipe checks), and knows the red is theirs.

**Pain Points Addressed**: The last validation's final gate ran nothing (`Ran now: nothing`), so the round-004 "lint" fix and both adapter suites have been unobserved since they landed; the baseline's three rows still read "not run".

## Why

- **The contract mandates observation, not trust.** `62ac79a`'s message claims the lint fix, but the round-003 validation recorded `Ran now: nothing`; the baseline doc's lint/Pi/Neovim rows are "not run". Only a live run converts a claim into a floor.
- **Lint has no repo-configured gate.** No `ruff.toml`/`.ruff.toml`, no `[tool.ruff]` in `pyproject.toml` (only `[tool.hatch…]` :21 and `[tool.pytest.ini_options]` :29); `README.md:874` says "no ruff/mypy gate — pytest is the gate"; `.github/workflows/native-editor-hermetic.yml` has no lint step. So the contract's fallback invocation (`uvx ruff check --select F …`) is THE invocation — use it verbatim so the recorded command is reproducible.
- **Adapter suites are the editor-integration contract** (PRD §4.8.1, T10a/c): shared v1 protocol vectors (83/83), splice/undo, target guards, UI tripwires, the real libuv-pipe transport. They are hermetic by construction (fake servers/peers; env-gated PTY legs skip by design) — safe to run under AGENTS.md with no desktop/daemon/GPU.
- **Record-only when green.** With all three legs verified green at HEAD, the subtask's value is the durable record + the proof that nothing regressed; fixes are the unexpected branch only.

## What

Run lint, the Pi suite, and the Neovim suite at HEAD under the contracted commands/timeouts; append the results to the baseline doc; fix only if a leg is red (root cause; no weakening). No source changes expected.

### Success Criteria

- [ ] Lint: `timeout 180 /home/dustin/.local/bin/uvx ruff check --select F tests tools/asr-lab voice_typing` → `All checks passed!` (0 findings). If NOT: fix only F401/F841 (unused import / assigned-but-unused local) — no logic edits — and re-run to 0.
- [ ] Pi: `cd integrations/pi && timeout 300 npm test` → 0 failed (310 tests: 307 pass, 3 skipped by design); `timeout 300 npm run typecheck` → exit 0 (bash-tool timeout ≥ 700).
- [ ] Neovim: `timeout 300 integrations/neovim/tests/run.sh` → `run.sh: ALL GREEN`, exit 0 (bash-tool timeout ≥ 360); no stray `.pipe_test.sock`.
- [ ] The 3 Pi skips and the 18+18 pad-vector skips are recorded AS BY-DESIGN (env-gated `PI_WRAPPER_SMOKE`/`PI_T10C`; the S4 `splice_padding` deferral) — not investigated, not un-skipped.
- [ ] `regression_baseline.md` gains a dated "P1.M1.T1.S2 — lint + adapter unit suites" entry (HEAD, exact commands, counts, durations, exit codes, skip inventory, "fixes: none" or each fix with file:line) under "## Results appended by implementing subtasks" — APPENDED, research rows untouched.
- [ ] Any fix: root cause; no assertion loosened, no new skip/xfail, no deleted case; if adapter behavior changed, that adapter's README updated in this subtask.
- [ ] `git status --short` clean except `plan/` (+ any fix + README); no artifacts (`node_modules` untouched, no cache/log strays).

## All Needed Context

### Context Completeness Check

_Pass._ All three legs were re-run at HEAD during research and are green; the exact commands, counts, durations, the by-design skip inventory with file:line, the one misleading log line (and why it is not a failure), the absence of any repo lint config, the baseline file's append point, and the fix policy are all below.

### Verified Current State (re-run this session at HEAD `939f2c2`)

**Lint — CLEAN.** No ruff config anywhere (verified: no `ruff.toml`/`.ruff.toml`; `pyproject.toml` sections are `[tool.hatch.build.targets.wheel]` :21 and `[tool.pytest.ini_options]` :29 only). `README.md:874`: "there is no ruff/mypy gate — pytest is the gate". `.github/workflows/native-editor-hermetic.yml` has NO lint step. Fallback invocation run: `timeout 180 /home/dustin/.local/bin/uvx ruff check --select F tests tools/asr-lab voice_typing` → **`All checks passed!`**. → BUG-004 is resolved at HEAD; **no F401/F841 edits needed**.

**Pi suite — GREEN.** `cd integrations/pi && timeout 300 npm test` → `ℹ tests 310 / pass 307 / fail 0 / cancelled 0 / skipped 3 / todo 0 / duration_ms ~1985` (node v24.22.0; `node --test` over the 16 `.test.ts` files — the package.json `test` script lists exactly the 16 on disk; the other 2 files under `test/` are helpers: `journey-driver.ts` (CI leg 3's real-stack driver), `mock-editor.ts` (splice fixture)). `timeout 300 npm run typecheck` (`tsc --noEmit -p .`) → **exit 0**. `node_modules` installed (`@earendil-works`, `@types`, `@typescript`); peer deps `@earendil-works/pi-coding-agent` + `pi-tui` 1.7.0.
- **The 3 skips are BY DESIGN** (record, do not un-skip): `test/smoke.test.ts:28` `t.skip("env-gated: set PI_WRAPPER_SMOKE=1 …")`; `test/t10c.test.ts:58` `t.skip("env-gated: set PI_T10C=1 …")`; `test/protocol.test.ts:80` `{ skip: "P1.M2.T1.S4 owns splice_padding; S2 ships the raw scalars only" }` (the 18 `pad` vector cases).
- **Misleading noise — NOT a failure**: the run prints `voice-typing: session_start setup failed: TypeError: ctx.ui.setWidget is not a function` with a stack through `index.ts:382`/`makeRig`. That is `index.ts:386`'s OWN `console.error` in its `session_start` failure handler, deliberately triggered by `test/ui-tripwire.test.ts`'s negative test (`makeRig` supplies a `ui` without `setWidget` to prove the handler logs-and-continues). `fail 0` is authoritative — do not "fix" it.

**Neovim suite — GREEN** (read `run.sh` first, per contract). `timeout 300 integrations/neovim/tests/run.sh` → **`run.sh: ALL GREEN`, exit 0** (nvim v0.12.6, LuaJIT 2.1). The script self-bounds each level (inner timeouts 20–120 s; its header asks the caller for an outer ≥150 s — 300 used), `cd`s to `integrations/neovim/`, uses `.venv/bin/python` for the fake peer, and removes `tests/.pipe_test.sock` on exit (verified absent). Per level: L1 loadfile syntax all `lua/voice_typing/*.lua` OK; L2 `run.lua` **ALL GREEN (405 assertions)**, vectors **83/83 OK** (18 pad skipped — S3 splice_padding); L2b `target_guard_test` **144 assertions / 29 cases**; L2c `splice_test` **146 assertions** (incl. the real-runtime PTY undo proof); L2d `ui_test` **172 pass**; L2e `actions_test` **135 pass**; L2f `setup_test` **100 pass**; L2g `partial_test` **32 pass**; L2h `hotkey_test` **52 pass**; L3 real-pipe vs Python fake peer **PIPE OK (21 checks)**.

**The record file** `plan/010_8767744c76e2/architecture/regression_baseline.md`: research table rows `Lint (pyflakes/ruff F-rules) | see P1.M1.T1.S2 | not run`, `Pi adapter unit suites | cd integrations/pi && npm test && npm run typecheck | not run`, `Neovim adapter unit suite | integrations/neovim/tests/run.sh | not run`; and the empty section **"## Results appended by implementing subtasks"** with placeholder "_(P1.M1.T1.S1, P1.M1.T1.S2, P1.M1.T1.S3: append date, HEAD, command, counts, duration, and every fix made.)_" ← S2 appends here (S1 appends the pytest sweep; S3 the CI legs — do not collide; APPEND, never edit the research rows).

**Scope after both suites:** `git status --short` clean except `plan/`; `npm test`/`tsc --noEmit`/`run.sh` write no artifacts.

### Documentation & References

```yaml
# THE DELIVERABLE FILE
- docfile: plan/010_8767744c76e2/architecture/regression_baseline.md
  why: THE record — its "Results appended by implementing subtasks" section is S2's append point; the
        three "not run" research rows (Lint / Pi / Neovim) are what S2's entry completes. It also lists
        the exact contracted commands per row.
  critical: "Append a dated S2 entry; never rewrite the research rows (S1/S3 append to the same section)."

# THIS SUBTASK'S RESEARCH NOTE — the live re-run results (all green) + the noise/skip inventory
- docfile: plan/010_8767744c76e2/P1M1T1S2/research/lint_adapter_suites_at_head.md
  why: §1 lint clean + no-config proof; §2 Pi 307/0/3 + the by-design skips with file:line + the
        setWidget noise explanation; §3 Neovim per-level counts; §4 append point; §5 fix policy; §6 commands.
  section: "§2's skip inventory + noise note and §3's per-level counts are what the record must carry."

# THE SIBLING CONTRACT (S1 — owns the file; appends the pytest sweep)
- file: plan/010_8767744c76e2/P1M1T1S1/PRP.md
  why: Establishes the baseline doc's discipline (append-only; two-timeout rule; set-diff triage;
        "the last recorded state is the floor"). S2 follows the same append convention for its three rows.
  critical: "S1's entry (the pytest sweep) and S3's (CI legs) share the section; S2 writes its own
        dated H3 and touches nothing else."

# THE LINT TARGETS (READ-ONLY unless a finding appears)
- file: tests/                      # the pytest suites (67 .py files) — F401/F841 only if flagged
- file: tools/asr-lab/              # the ASR bake-off lab scripts — F401/F841 only if flagged
- file: voice_typing/               # product code (was clean per BUG-004) — must remain clean
  pattern: "ruff --select F = pyflakes rules (F401 unused import, F841 assigned-but-unused local).
            Fix = delete the unused import / the dead binding. NEVER change logic."

# THE PI SUITE
- file: integrations/pi/package.json
  why: scripts 'test' = `node --test` over the 16 test/*.test.ts files (verified set-equal to disk);
        'typecheck' = `tsc --noEmit -p .`; peer deps pi-coding-agent + pi-tui 1.7.0.
- file: integrations/pi/test/smoke.test.ts   # :28 env-gated skip (PI_WRAPPER_SMOKE) — BY DESIGN
- file: integrations/pi/test/t10c.test.ts    # :58 env-gated skip (PI_T10C) — BY DESIGN
- file: integrations/pi/test/protocol.test.ts # :80 skip note (18 pad vectors → S4) — BY DESIGN
- file: integrations/pi/index.ts             # :386 the session_start failure handler whose console.error
                                              # the ui-tripwire negative test triggers — NOT a failure
- file: integrations/pi/README.md            # update ONLY if a fix changes adapter behavior (Mode A)

# THE NEOVIM SUITE
- file: integrations/neovim/tests/run.sh
  why: Read first (done): 3 levels, every step inner-timeout'd (20–120 s), caller wraps ≥150 s;
        uses .venv/bin/python for tests/fake_peer.py; removes tests/.pipe_test.sock on exit.
  gotcha: "Do not run any single level untimed or without the outer timeout; never run the E2E/.sh
          harnesses outside this script."
- file: integrations/neovim/README.md        # update ONLY if a fix changes adapter behavior (Mode A)

# THE REPO RULES
- file: AGENTS.md
  why: Two-timeout rule on every non-trivial command (inner GNU timeout + bash-tool above); full-path
        .venv/bin/python; never foreground the daemon / untimed voicectl / E2E scripts / GPU suites.
- file: README.md
  why: :874 "no ruff/mypy gate — pytest is the gate" — the reason the fallback lint invocation is the
        invocation; do NOT add a ruff config or a lint gate in this subtask.
- file: .github/workflows/native-editor-hermetic.yml
  why: Pinned toolchain (Python 3.12, Node v24.22.0, Neovim v0.12.6) — matches the local tools; its
        three legs are S3's (CI legs), NOT S2's.
```

### Current Codebase tree (relevant slice)

```bash
/home/dustin/projects/voice-typing/            # HEAD 939f2c2 (plan docs) on 62ac79a (round-004 fixes)
├── tests/ tools/asr-lab/ voice_typing/        # lint targets — CLEAN at HEAD (--select F: 0 findings)
├── integrations/pi/                           # package.json (test: 16 files; typecheck); node_modules installed
│   └── test/*.test.ts (16) + journey-driver.ts + mock-editor.ts (helpers)
├── integrations/neovim/tests/run.sh           # 3-level Lua gate — ALL GREEN at HEAD; self-cleaning socket
├── pyproject.toml                             # NO [tool.ruff] (only hatch + pytest.ini_options)
└── plan/010_8767744c76e2/architecture/
    └── regression_baseline.md                 # "Results appended by implementing subtasks"  ← APPEND the S2 entry
```

### Desired Codebase tree with files to be changed

```bash
plan/010_8767744c76e2/architecture/regression_baseline.md   # MODIFY — APPEND the dated S2 entry (lint + Pi + Neovim results)
# Expected: NOTHING ELSE. If (unexpectedly) a leg is red: the minimal root-cause fix in the failing
# file (+ that adapter's README only if behavior changed). No config, no new skips, no lint config.
```

### Known Gotchas of our Codebase & Library Quirks

```python
# CRITICAL #1 — ALL THREE LEGS ARE GREEN AT HEAD (re-run this session). The implementer's job is to
# RE-RUN to confirm and RECORD. Do not invent fixes; do not edit code "while here". A fix is legitimate
# ONLY for a red the re-run actually produces.

# CRITICAL #2 — USE THE FALLBACK LINT INVOCATION VERBATIM. There is NO repo-documented ruff/pyflakes
# command (no ruff config; README:874 says no lint gate; CI has no lint step). The contract's
# `timeout 180 /home/dustin/.local/bin/uvx ruff check --select F tests tools/asr-lab voice_typing`
# IS the invocation — record it exactly so the row is reproducible. Do NOT add ruff.toml/[tool.ruff]
# or a lint CI step (not this subtask's scope).

# CRITICAL #3 — LINT FIXES ARE F401/F841 ONLY (unused import / assigned-but-unused local): delete the
# import or the dead binding. No logic edits, no `# noqa` suppressions (that would be parity-faking),
# no rule-set narrowing. Re-run to exactly 0 findings.

# CRITICAL #4 — THE PI `setWidget` LOG LINE IS NOT A FAILURE. `voice-typing: session_start setup
# failed: TypeError: ctx.ui.setWidget is not a function` is index.ts:386's own console.error, triggered
# ON PURPOSE by test/ui-tripwire.test.ts's negative test. `ℹ fail 0` is the verdict. Do not "fix" the
# handler, the test, or the rig.

# CRITICAL #5 — SKIPS ARE BY DESIGN; RECORD, DON'T UN-SKIP. Pi: smoke.test.ts:28 (PI_WRAPPER_SMOKE),
# t10c.test.ts:58 (PI_T10C) are env-gated PTY legs (real Pi binaries; the CI legs / opt-in runs own
# them); protocol.test.ts:80 (18 pad vectors) and Neovim's "18 pad cases skipped — S3 splice_padding"
# are a deliberate S4 deferral mirrored across both adapters. Un-skipping would need real binaries and
# is out of scope; weakening/removing a skip is a contract violation.

# CRITICAL #6 — TWO TIMEOUTS ON EVERY COMMAND. Inner: 180 (lint), 300 (each npm command), 300 (run.sh).
# Outer bash-tool: 240, ≥700 for the Pi pair, ≥360 for run.sh (the contract's numbers). Full paths
# (/home/dustin/.local/bin/uvx; .venv/bin/python is used internally by run.sh). Never the daemon,
# voicectl, the E2E/.sh harnesses, or the GPU suites.

# CRITICAL #7 — APPEND, DON'T REWRITE, DON'T COLLIDE. regression_baseline.md's research rows ("not run")
# stay; S1 appends its pytest sweep and S3 the CI legs to the SAME "Results appended by implementing
# subtasks" section. Add ONE dated H3 "P1.M1.T1.S2 — lint + adapter unit suites at HEAD" with a small
# results table + the skip inventory + "fixes: none". Re-read the file right before appending (S1 may
# have landed its entry in the meantime) and append BELOW the last entry.

# GOTCHA #8 — A TEST-ONLY FIX MUST NOT WEAKEN AN ASSERTION. If an adapter suite is red: fix the root
# cause in the adapter (or a genuinely wrong test expectation with a stated reason); never loosen an
# assertion, delete a case, add skip/xfail, or widen a tolerance to get green. If the fix changes
# adapter BEHAVIOR, update integrations/pi/README.md or integrations/neovim/README.md in this subtask.

# GOTCHA #9 — PI 'test' SCRIPT IS THE CANONICAL LIST (16 files, set-equal to disk). Do not run
# `node --test test/` (would also pick up helpers / differ from the contract) — use `npm test`.

# GOTCHA #10 — SCOPE HYGIENE: npm test / tsc --noEmit / run.sh write no artifacts (verified: tree clean,
# no .pipe_test.sock). Confirm `git status --short` shows only plan/ (+ any fix) at the end.
```

## Implementation Blueprint

### Data models and structure

None — this is a measurement + record subtask (fixes only in the unexpected branch). The artifact is the appended baseline entry.

### Implementation Tasks (ordered)

```yaml
Task 0: PRECHECK.
  - RUN: git rev-parse --short HEAD (expect 939f2c2 or a plan-docs-only successor); git status --short
    (clean except plan/).
  - RUN (lint is cheap — do it first): grep -n "tool.ruff" pyproject.toml; ls ruff.toml .ruff.toml
    → confirm ABSENT (so the fallback invocation is the one to record).

Task 1: LINT (inner 180 / bash 240).
  - RUN: cd /home/dustin/projects/voice-typing && timeout 180 /home/dustin/.local/bin/uvx ruff check --select F tests tools/asr-lab voice_typing
  - EXPECT: "All checks passed!" → record "0 findings".
  - IF findings: fix ONLY F401/F841 (delete the unused import / dead binding — no logic edits, no noqa),
    re-run to exactly 0, and record each fix as file:line (rule, symbol removed).

Task 2: PI SUITE (inner 300 each / bash ≥ 700).
  - RUN: cd /home/dustin/projects/voice-typing/integrations/pi && timeout 300 npm test && timeout 300 npm run typecheck
  - EXPECT: tests 310 / pass 307 / fail 0 / skipped 3; typecheck exit 0. Record counts + duration.
  - IF red: fix at the root (Critical #8); if the fix changes adapter behavior, update
    integrations/pi/README.md (Mode A). Re-run both commands to green.

Task 3: NEOVIM SUITE (inner 300 / bash ≥ 360). READ tests/run.sh first (already analyzed: 3 levels,
  self-bounded, self-cleaning socket, uses .venv/bin/python for the fake peer).
  - RUN: cd /home/dustin/projects/voice-typing && timeout 300 integrations/neovim/tests/run.sh
  - EXPECT: "run.sh: ALL GREEN", exit 0. Record the per-level counts from the output (run.lua 405
    assertions / vectors 83/83; target_guard 144; splice 146; ui 172; actions 135; setup 100; partial 32;
    hotkey 52; PIPE OK 21 checks).
  - IF red: fix at the root; behavior change → integrations/neovim/README.md (Mode A). Re-run to green.
  - CONFIRM no stray integrations/neovim/tests/.pipe_test.sock.

Task 4: RECORD — append to plan/010_8767744c76e2/architecture/regression_baseline.md.
  - RE-READ the file first (S1/S3 may have appended); add BELOW the last entry, under
    "## Results appended by implementing subtasks":
        ### P1.M1.T1.S2 — lint + adapter unit suites at HEAD (YYYY-MM-DD, HEAD <hash>)
        | Check | Command (two-timeout) | Result |
        |---|---|---|
        | Lint (ruff F-rules; no repo config — fallback invocation) | `timeout 180 /home/dustin/.local/bin/uvx ruff check --select F tests tools/asr-lab voice_typing` | **All checks passed! (0 findings)** — BUG-004 resolved |
        | Pi adapter unit suites | `cd integrations/pi && timeout 300 npm test && timeout 300 npm run typecheck` | **310 tests: 307 pass / 0 fail / 3 skipped, ~2.0 s; tsc --noEmit exit 0** (node v24.22.0) |
        | Neovim adapter unit suite | `timeout 300 integrations/neovim/tests/run.sh` | **run.sh: ALL GREEN, exit 0** (nvim v0.12.6) — run.lua 405 assertions, vectors 83/83; target_guard 144/29 cases; splice 146 (PTY undo proof); ui 172; actions 135; setup 100; partial 32; hotkey 52; PIPE OK 21 checks |
        Skips (by design, not gaps): Pi smoke.test.ts:28 (PI_WRAPPER_SMOKE env-gate), t10c.test.ts:58
        (PI_T10C env-gate), protocol.test.ts:80 (18 pad vectors → S4 splice_padding); Neovim "18 pad
        cases skipped — S3 splice_padding" (mirrored deferral). Pi's `session_start setup failed:
        TypeError: ctx.ui.setWidget is not a function` line is index.ts:386's handler triggered by the
        ui-tripwire negative test — not a failure (fail 0).
        Fixes: none. Scope: only this file changed. Tree clean except plan/.
  - ADAPT the counts/durations to the implementer's own run (they are the evidence); keep the structure.
  - NEVER edit the research rows above (the "not run" cells stay — the appended entry supersedes them).

Task 5: VERIFY (gates below). Commit only if the orchestrator directs (the baseline doc + any fix).
  If asked: "P1.M1.T1.S2: lint (0 findings) + Pi/Neovim adapter suites green at HEAD; baseline recorded".
```

### Implementation Patterns & Key Details

```bash
# The task is three bounded measurements + one appended record. Invariants:
#  (1) EXACT contracted commands under BOTH timeouts — the recorded command must be re-runnable verbatim.
#  (2) Observed at HEAD: lint 0 findings (no repo lint config → the fallback IS the invocation);
#      Pi 307/0/3 + tsc exit 0; Neovim ALL GREEN with the per-level counts. Expected fixes: none.
#  (3) Skips are inventory, not defects (env-gated PTY legs; the mirrored S4 pad-vector deferral).
#  (4) The Pi setWidget console.error is a negative-test artifact of index.ts:386's handler — fail 0 rules.
#  (5) Append below the last entry; S1's sweep and S3's CI legs share the section.
```

### Integration Points

```yaml
DOWNSTREAM CONSUMERS:
  - P1.M1.T1.S3 (CI legs: raw tokenizer, Neovim PTY journey, Pi net client) appends to the SAME section;
    its legs are the env-gated opt-ins S2 records as skipped-by-design (PI_WRAPPER_SMOKE / PI_T10C are
    S3/T10c territory, not S2's).
  - P1.M1.T2/T3/T4 (T11 coverage audits) and P1.M2 (T11c evidence) diff adapter changes against these
    counts (310 Pi tests; the Neovim per-level assertion totals; 83/83 vectors on BOTH adapters).
  - P1.M3.T1.S1 (docs sync) cites the final numbers.
BASELINE FILE: shared with S1 (pytest sweep) — append-only discipline (Critical #7).
NO CODE CHANGES unless a leg is red (then: minimal root-cause fix; README only for behavior changes).
```

## Validation Loop

> AGENTS.md two-timeout rule on every command (inner GNU `timeout`, bash-tool timeout above it). No daemon, no voicectl, no E2E scripts, no GPU suites. All three legs are FAST (lint ~10 s; Pi ~2 s + tsc; Neovim ~1 min) — foreground under the timeouts is fine; none needs backgrounding.

### Level 1: Lint

```bash
cd /home/dustin/projects/voice-typing
ls ruff.toml .ruff.toml 2>&1 | head -2            # EXPECT: "No such file" (fallback invocation applies)
grep -c "tool.ruff" pyproject.toml                  # EXPECT: 0
timeout 180 /home/dustin/.local/bin/uvx ruff check --select F tests tools/asr-lab voice_typing   # bash 240
# EXPECT: "All checks passed!" → L1 PASS (0 findings). Anything else: F401/F841-only fix, re-run to 0.
```

### Level 2: Pi adapter suites

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 300 npm test 2>&1 | tail -9                # bash ≥ 700 for the pair
# EXPECT: ℹ tests 310 / pass 307 / fail 0 / cancelled 0 / skipped 3; the setWidget console.error line may
# appear — NOT a failure (Critical #4).
timeout 300 npm run typecheck; echo "typecheck exit: $?"   # EXPECT: exit 0
ls test/*.test.ts | wc -l                            # EXPECT: 16 (the 'test' script's list — Gotcha #9)
# L2 PASS iff fail 0 AND typecheck exit 0. A red here → root-cause fix (no weakening), then re-run.
```

### Level 3: Neovim adapter suite

```bash
cd /home/dustin/projects/voice-typing
sed -n '1,14p' integrations/neovim/tests/run.sh     # the header (read-before-run discipline)
timeout 300 integrations/neovim/tests/run.sh 2>&1 | grep -E "GREEN|PIPE|vectors|SYNTAX FAIL|run.sh:"   # bash ≥ 360
# EXPECT: "run.sh: ALL GREEN" + the per-level GREEN lines + "PIPE OK (21 checks)"; no SYNTAX FAIL.
test ! -e integrations/neovim/tests/.pipe_test.sock && echo "L3 PASS: no stray socket"
# A red level → root-cause fix (no weakening), README if behavior changed, re-run to ALL GREEN.
```

### Level 4: The record landed + scope

```bash
cd /home/dustin/projects/voice-typing
D=plan/010_8767744c76e2/architecture/regression_baseline.md
# Every check below is ANCHORED to the appended H3 or SCOPED to the text from it onward, so it FAILS
# when no S2 entry exists. (The unmodified doc already contains the bare strings 'P1.M1.T1.S2' ×2,
# 'npm test' ×1, 'run.sh' ×1 in its research rows/placeholder — unscoped greps would pass vacuously.)
grep -q '^### P1.M1.T1.S2' "$D" && echo "L4a PASS: S2 entry present" || echo "L4a FAIL: no '### P1.M1.T1.S2' heading appended"
S=$(sed -n '/^### P1.M1.T1.S2/,/^### P1.M1.T1.S[13]/p' "$D" | sed '$d'); [ -z "$S" ] && S=$(sed -n '/^### P1.M1.T1.S2/,$p' "$D")   # the S2 section: up to the next sibling entry, or to EOF
echo "$S" | grep -q 'timeout 180 /home/dustin/.local/bin/uvx ruff check --select F tests tools/asr-lab voice_typing' && echo "L4b PASS: exact lint command recorded" || echo "L4b FAIL: lint command not in the S2 section"
echo "$S" | grep -q 'timeout 300 npm test && timeout 300 npm run typecheck' && echo "$S" | grep -q 'timeout 300 integrations/neovim/tests/run.sh' && echo "L4c PASS: adapter commands recorded" || echo "L4c FAIL: adapter command(s) not in the S2 section"
echo "$S" | grep -qi 'smoke.test.ts\|PI_WRAPPER_SMOKE' && echo "$S" | grep -qi 'pad' && echo "L4d PASS: by-design skips recorded" || echo "L4d FAIL: skip inventory not in the S2 section"
# Append-only held: the six research-table 'not run' cells (3 S2 rows + 3 S3 CI-leg rows; verified = 6 at HEAD
# before any append) must be UNTOUCHED — the appended entry supersedes them without editing them.
test "$(grep -c '| not run |' "$D")" -eq 6 && echo "L4e PASS: research rows intact (append-only held)" || echo "L4e FAIL: a research 'not run' row was edited/removed (expected 6)"
git status --short | grep -vE 'plan/' | grep -vE '\.md$' ; echo "(residue check — expect only a fix + README if any)"
# Expected: L4a–L4e all PASS; tree clean except plan/ (+ any legitimate fix + README).
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: lint 0 findings via the exact fallback command (no repo config confirmed absent).
- [ ] L2: Pi `npm test` fail 0 (310/307/3) + `tsc --noEmit` exit 0; 16 `.test.ts` files as the canonical list.
- [ ] L3: Neovim `run.sh: ALL GREEN`, exit 0, per-level counts captured; no stray socket.
- [ ] L4: the dated S2 entry appended with exact commands/counts/durations; research rows untouched; scope clean.

### Feature Validation
- [ ] BUG-004 ("29 pyflakes findings") observed RESOLVED at HEAD — recorded, not assumed.
- [ ] Both adapter suites observed green at HEAD with their per-level totals — recorded.
- [ ] The by-design skip inventory (env-gated PTY legs; mirrored S4 pad-vector deferral) recorded, nothing un-skipped.
- [ ] The Pi `setWidget` console.error documented as negative-test noise, not a failure.

### Code Quality Validation
- [ ] No code changes in the green case; any fix is root-cause, minimal, F401/F841-only for lint, and assertion-preserving for tests.
- [ ] Any behavior-changing adapter fix updates that adapter's README in this subtask (Mode A).
- [ ] No ruff config / lint CI step added; no skip/xfail/noqa introduced.

### Scope Boundary Validation
- [ ] Only `regression_baseline.md` changed in the green case (+ a legitimate fix + README otherwise); tree clean otherwise.
- [ ] S1's pytest sweep and S3's CI legs NOT pre-empted; the env-gated PTY legs NOT run.
- [ ] No daemon/voicectl/E2E/GPU commands; two-timeout discipline on every run.

### Documentation & Deployment
- [ ] The appended entry is the durable record downstream subtasks diff against.

---

## Anti-Patterns to Avoid

- ❌ Don't invent fixes — all three legs are green at HEAD; a fix is legitimate only for a red the re-run actually produces.
- ❌ Don't add a `ruff.toml`/`[tool.ruff]` or a lint CI step — the repo has no lint gate by design; the contract's fallback invocation is the record.
- ❌ Don't "fix" lint with `# noqa`, rule narrowing, or any logic edit — F401/F841 deletions only.
- ❌ Don't misread the Pi `setWidget is not a function` console.error as a failure — it is the ui-tripwire negative test exercising `index.ts:386`'s handler; `fail 0` is the verdict.
- ❌ Don't un-skip the env-gated Pi legs (need real Pi binaries in PTYs — S3/T10c territory) or "resolve" the pad-vector deferral (an S4 decision mirrored in both adapters).
- ❌ Don't run `node --test test/` instead of `npm test`, or any Neovim level outside `run.sh` — the canonical commands are the contract.
- ❌ Don't weaken an assertion, delete a case, or add skip/xfail to turn an adapter red green — fix the root cause; README update only for behavior changes.
- ❌ Don't rewrite the research rows of `regression_baseline.md` or collide with S1/S3 — append one dated entry below the last one.
- ❌ Don't run the daemon, `voicectl`, the E2E/idle scripts, or the GPU suites; keep both timeouts on every command.

---

## Confidence Score

**9.5/10** for one-pass success. The subtask is three fast, bounded measurements that were **all re-run at HEAD during this research and are green** (lint `All checks passed!`; Pi 310/307/0-fail/3-skipped + tsc exit 0; Neovim `ALL GREEN` with every per-level count), plus one appended record at a verified append point. Every trap is pre-identified with its disposition: no repo lint config (fallback invocation is THE invocation), the by-design skip inventory with file:line, the misleading-but-benign Pi console.error line, the 16-vs-18 file-count artifact, and the shared append section with S1/S3. The −0.5 is the inherent possibility that a leg flips red between research and implementation (a tree move or a flaky PTY case) — handled by the documented root-cause path (no weakening; README only for behavior changes) rather than by the task failing.

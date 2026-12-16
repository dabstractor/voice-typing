# PRP — P1.M2.T2.S1: Run T11c (A/B + alias arm) and record the result

**Plan:** `plan/010_8767744c76e2` · **Parent:** P1.M2.T2 (GPU-gated T11c evidence run) · **PRD:** §6 T11c ("Real speech replay … Report term accuracy, unwanted substitutions, and partial/final latency separately; do not count deterministic replacements as evidence … Confirm a recurring alias yields the exact final spelling with corrections enabled. Record unverified environments as such."), §4.11, §7 acceptance #15 · **Input contract:** the harness extended by the parallel **P1.M2.T1.S1** (alias arm + round-agnostic output defaults). **Consumer:** **P1.M2.T3.S1** (the acceptance-#15 claim gate).

---

## Goal

**Feature Goal**: Produce the T11c evidence record for PRD acceptance #15 by running the real-speech replay harness **once** against a quiet GPU: the pinned 12-utterance category-balanced set (6 domain-term / 3 confusable / 3 unrelated) decoded through the REAL daemon decode path in an A/B (hotword hints **OFF** vs **ON**, corrections disabled) plus the **corrections-enabled alias arm** (hints ON + the recurring `hyprland ← Hyperland` rule) — and commit the resulting `t11c_results.md` to this round's `architecture/`. If the GPU is busy, the SAME command writes a first-class **`Status: NOT RUN`** record with the reason (exit 3), which is an equally valid deliverable: the harness never fabricates a benefit and never counts deterministic `--instead-of` replacements as recognition improvement.

**Deliverable** (ONE record; no source edits):
- `plan/010_8767744c76e2/architecture/t11c_results.md` — either a **RUN record** (per-category term accuracy hints off vs on, unwanted substitutions, partial/final latency reported separately, **AND the alias-confirmation table** with `final` / `exact` (case-sensitive configured spelling) / `heard_in_on` — the alias arm is a HARD part of the record, not optional) or a **NOT RUN record** (`reason: gpu_busy|cuda_unavailable` + `detail` + the GPU line + a generated timestamp). Written by the harness itself — never hand-composed.

> **PRECONDITION (blocking): the input contract is "the harness from P1.M2.T1.S1" — the alias arm.** At HEAD (`62ac79a`) the harness has NO alias arm (`tools/asr-lab/t11c_replay.py` :722 / :900 say corrections are disabled and "alias->spelling is T11b evidence"; `tools/asr-lab/` is unmodified = S1 has not landed). **Do NOT run the GPU replay until S1 has landed** — a RUN at HEAD would burn the single permitted run on a record with no alias section and leave P1.M2.T3.S1 without the acceptance-#15 alias evidence. Task 1 verifies this first; if absent → report `blocked: P1.M2.T1.S1 has not landed`, write NO record, and stop.

**Success Definition**:
- (a) The item's command runs exactly ONCE under `timeout 600` with the bash-tool timeout ≥ 900: `timeout 600 .venv/bin/python tools/asr-lab/t11c_replay.py --out plan/010_8767744c76e2/architecture --copy-to plan/010_8767744c76e2/architecture`.
- (b) `plan/010_8767744c76e2/architecture/t11c_results.md` exists, is well-formed (a `Status:` line, `- GPU:` line, `- generated:` ISO timestamp), and matches the exit code: exit 0 ⇔ `Status: RUN` with the off/on tables **AND the alias-confirmation section (hard pass/fail — a RUN record without the alias section is a FAILED delivery, never "valid either way")**; exit 3 ⇔ `Status: NOT RUN` with `reason` + `detail`.
- (b') **Blocked precondition:** if the S1 alias arm is not present in the harness (Task 1 check), NO run is performed and NO record is written; the task reports `blocked: P1.M2.T1.S1 has not landed` and stops.
- (c) Precheck recorded in the result: `timeout 15 nvidia-smi --query-gpu=memory.used,memory.total,memory.free --format=csv`. If free < 3072 MiB the operator is ASKED to free VRAM (never `kill` anything — specifically not pid 2563556/`strata` — and never `--min-free-mib` lowered); if VRAM stays busy the command still runs and records NOT RUN.
- (d) No retry loop on exit 3 (record and stop); on exit 1 the record's failure reason is read and the HARNESS/environment is fixed (e.g. missing espeak-ng/sox), never the model; exit 2 is an argparse error in the invocation (fix the command).
- (e) The daemon is NOT armed (`voicectl start` never issued) while the harness runs; the systemd unit is never stopped/restarted; `voice_typing/` and `integrations/` are untouched. **Scope guard = NO NEW CHANGES vs a pre-run baseline** (NOT "diff empty" — the expected input S1 has already edited `tools/asr-lab/t11c_replay.py` + `tests/test_t11c_replay.py`, so an "empty diff" check would false-fail): Task 1 captures `git status --short voice_typing integrations tools tests README.md` BEFORE the run; Task 4 re-runs it and requires the output to be IDENTICAL to the baseline. Additionally `git status --short plan/010_8767744c76e2/architecture/` shows exactly `?? plan/010_8767744c76e2/architecture/t11c_results.md`. **Pre-existing working-tree entries — ` M plan/010_8767744c76e2/tasks.json`, `?? plan/010_8767744c76e2/P1M2T1S1/`, `?? plan/010_8767744c76e2/P1M2T2S1/`, `?? plan/010_8767744c76e2/agents/*`, the supervisor/verdict files, AND S1's edits to `tools/asr-lab/t11c_replay.py` + `tests/test_t11c_replay.py` — are the PIPELINE'S / S1's own state, not this task's output: do NOT revert, stash, checkout, delete, or `git clean` them to make a check pass.**

**Confidence Score**: 9/10 — the harness contract (exit codes, preflight, record shape, scratch, runtime) is read first-hand from HEAD; the exact item command was analyzed against `_write_record` and its one cosmetic quirk verified live (`SameFileError` is caught → `not copied`, record still written); the dry-run proves the harness + espeak/sox are healthy today; the GPU is currently busy (214 MiB free), so a NOT RUN is the likely honest outcome unless the operator frees VRAM. Residual risk: S1 has NOT landed at HEAD — the Task 1 precondition makes that a hard block (no wasted GPU run) rather than a silent incomplete record.

---

## User Persona

**Target User**: the maintainer applying the PRD acceptance-#15 claim gate (P1.M2.T3.S1) and, upstream, the operator who must decide whether to free VRAM.

**Use Case**: The vocabulary delta (PRD §4.11) claims "T11c must demonstrate a recognition benefit on representative domain speech without materially increasing false substitutions or breaking existing latency targets before claiming the hint path works on that model." This task produces the only admissible evidence for that claim.

**Pain Points Addressed**: the only record so far is a prior-round NOT RUN (`free 574 MiB < required 3072 MiB`); acceptance #15 has no T11c evidence yet.

## Why

- **T11c is a named PRD test and acceptance #15's gate.** Without a RUN record (or an honest NOT RUN), the vocabulary feature's central claim ("the hint path works on that model") is unevidenced.
- **NOT RUN is a first-class outcome by design.** The harness encodes the project's evidence discipline: it never stops the daemon or kills processes to free VRAM, never lowers its threshold, never fabricates numbers. A busy GPU must yield a recorded NOT RUN, not a workaround.
- **One run, one record.** Replays load real models on the GPU (~3.5 min of paced lanes + cold cuDNN load, plus the alias pass). Retrying in a loop on a busy card wastes the session and risks interference; the rule is record-and-stop.

## What

Run the harness once from the repo root with the item's explicit output paths, after a one-shot VRAM precheck (and an operator ask if busy). Read the exit code; verify the record; stop. No source edits.

### Success Criteria

- [ ] **Precondition passed before the run:** the harness carries the S1 alias arm (`grep -nE 'heard_in_on|right_closed|alias' tools/asr-lab/t11c_replay.py` hits, or `--help` lists `--alias`); otherwise BLOCKED, no run, no record.
- [ ] VRAM precheck output recorded in the task result (free/used/total).
- [ ] The harness ran exactly once under the dual timeouts; no daemon arm, no process kills, no threshold change.
- [ ] `architecture/t11c_results.md` exists and is well-formed; its `Status` matches the exit code (0 → RUN with off/on tables **AND the alias section — hard check**; 3 → NOT RUN with reason/detail).
- [ ] Exit 3 → stopped after recording (no retry loop); exit 1 → failure reason captured for a harness/environment fix.
- [ ] Scope guard: pre-run baseline of `git status --short voice_typing integrations tools tests README.md` IDENTICAL after the run; `git status --short plan/010_8767744c76e2/architecture/` == exactly the new record. Pre-existing `tasks.json` / `P1M2T1S1/` / `P1M2T2S1/` / `agents/` / S1's harness+test edits are pipeline state — left untouched.

## All Needed Context

### Context Completeness Check

_Pass._ The harness's actual CLI/exit/preflight/record contract is quoted from HEAD (research §2); the live GPU state is captured (research §1); the item's exact command was analyzed and its self-copy quirk verified live as harmless (research §3a); the dry-run proves the harness is healthy (research §3b); the decision tree and the never-do list are explicit (research §4-5). No prior knowledge of the repo is needed to execute the run and classify the outcome.

### Documentation & References

```yaml
- docfile: plan/010_8767744c76e2/P1M2T2S1/research/t11c_evidence_run.md
  why: "§1 the live GPU state (214 MiB free; strata pid 2563556 holds 9432 MiB; daemon active, models unloaded).
        §2 the harness contract at HEAD (exit codes 0/1/2/3; preflight :286-300; --out/--copy-to :780-803; scratch;
        record shape; runtime budget). §3 the TWO QA findings on the item's exact command (self-copy → harmless
        'not copied' line; dry-run exit 0 = healthy harness). §4 the decision tree. §5 scope. §6 tooling."
  section: "ALL load-bearing. §2 (contract), §3 (command quirks), §4 (decision tree) are the core."
- file: tools/asr-lab/t11c_replay.py
  why: "The harness. Docstring :1-58 (usage from the repo root; options; exit codes; the RULE never to stop the
        daemon/kill to free VRAM). preflight :286-300 (nvidia-smi under 15 s; free = total-used; gpu_busy below
        --min-free-mib=3072; cuda_unavailable on warmup failure :922-930). _write_record :780-792 (record written
        FIRST; copy is best-effort, `except OSError`). _record_path/_copy_path :793-803. main :1068+ (dry-run
        bypasses the preflight; NOT RUN → record + exit 3)."
  critical: "READ-ONLY here. The parallel P1.M2.T1.S1 is editing it (alias arm + defaults) — do NOT touch it. The
             explicit --out/--copy-to in the item's command make the record location independent of which defaults
             are live."
- docfile: plan/010_8767744c76e2/P1M2T1S1/PRP.md
  why: "The INPUT contract — a HARD precondition: adds the 'alias' arm (hints ON + correct(final, rules, right_closed=True);
        per-utterance exact/heard_in_on; deterministic replacements never reach verdict()) and round-agnostic --out/--copy-to
        defaults (tools/asr-lab/results/t11c/, gitignored). The RUN record MUST carry the alias section — a RUN without it
        is a failed delivery. At HEAD (62ac79a) S1 has NOT landed (no `--alias`, corrections disabled at :722/:900)."
  critical: "Task 1 verifies S1 landed (grep heard_in_on|right_closed|alias, or --help lists --alias) BEFORE any GPU run.
             Absent → BLOCKED: do not run, do not write a record, report 'blocked: P1.M2.T1.S1 has not landed'. S1's
             harness/test edits are EXPECTED input — part of the pre-run baseline, never a scope violation to revert."
- file: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/t11c_results.md
  why: "The prior-round NOT RUN record — the exact shape the harness writes (Status / reason / detail / the 'Required
        free VRAM … never fabricated' paragraph / GPU line / generated line). Use it to recognize a well-formed record."
- file: .gitignore
  why: ":33 tools/asr-lab/results/ is gitignored — a default-path run leaves nothing in git; this task's explicit
        --out puts the record in the committed architecture/ tree."
- file: plan/010_8767744c76e2/architecture/
  why: "The OUTPUT directory (external_deps.md, findings.md, regression_baseline.md, system_context.md,
        t11_coverage_matrix.md exist; NO t11c_results.md yet). The record lands here."
```

### Current Codebase tree (relevant slice)

```bash
tools/asr-lab/t11c_replay.py                      # the harness (READ-ONLY here; S1 is extending it)
plan/010_8767744c76e2/architecture/
└── t11c_results.md                               # ← CREATE (written by the harness) — the deliverable
tools/asr-lab/results/                            # gitignored scratch (only if defaults are used)
# voice_typing/, integrations/, tests/, README — UNTOUCHED
```

### Known Gotchas

```bash
# CRITICAL #1 — NEVER FREE VRAM YOURSELF. Do NOT stop/restart the daemon (systemctl --user stop/restart), do NOT
#   kill pid 2563556 (strata) or any process, do NOT lower --min-free-mib. If free < 3072 MiB: ASK the operator
#   to free VRAM (a clarification step), then run the command ANYWAY — the harness records NOT RUN (exit 3) itself.
# CRITICAL #2 — EXIT 3 = RECORD AND STOP. Never retry in a loop. A NOT RUN record IS the deliverable when the GPU
#   is busy. Exit 1 = read the record's failure reason and fix the HARNESS/environment (espeak-ng/sox missing,
#   wedged lane), never the model. Exit 2 = argparse error in the invocation.
# CRITICAL #3 — THE ITEM COMMAND COPIES A FILE ONTO ITSELF (harmless). With --out and --copy-to both =
#   plan/010_8767744c76e2/architecture, _write_record writes the record FIRST, then shutil.copyfile(src, src)
#   raises SameFileError — an OSError subclass caught by `except OSError` → prints
#   "t11c: not copied: … are the same file" and CONTINUES. Exit code and record are correct. Do NOT treat the
#   cosmetic line as a failure and do NOT edit the harness to "fix" it (S1 owns it). (Verified live.)
# CRITICAL #4 — DO NOT ARM THE DAEMON while the harness runs (no voicectl start/toggle). The harness owns the GPU
#   during its lanes; the systemd unit stays as-is (active, models unloaded is fine — the harness loads its own
#   model in-process, never via the daemon).
# CRITICAL #5 — DUAL TIMEOUTS: inner `timeout 600` (cold cuDNN/model load + ~3.5 min paced lanes for 2 arms; the
#   alias arm adds a third pass — the docstring says the default fits 600 with headroom), bash-tool timeout >= 900.
#   If it ever times out (124), that is a harness-budget problem: record it, do not raise the inner timeout blindly.
# CRITICAL #6 — RUN FROM THE REPO ROOT with the full interpreter path (.venv/bin/python; zsh aliases python3/pip).
#   The dry-run (`--dry-run`) bypasses the preflight and loads nothing heavy — use it ONLY to prove the harness is
#   healthy if an exit 1 appears; it is not the evidence run.
# CRITICAL #7 — NEVER HAND-COMPOSE OR EDIT THE RECORD. The record must be the harness's own output (evidence
#   integrity). If the record is malformed, re-run once after fixing the cause; do not patch the markdown.
# CRITICAL #8 — SCOPE: this task writes ONLY architecture/t11c_results.md (harness-written). No source edits, no
#   README/asr-lab README changes (P1.M2.T3.S1's), no tests, no plan/tasks/PRD files.
# CRITICAL #9 — THE WORKING TREE ALREADY HAS PIPELINE STATE AND S1's EDITS. ` M plan/010_8767744c76e2/tasks.json`, the
#   untracked `plan/010_8767744c76e2/P1M2T1S1/`, `P1M2T2S1/`, `agents/*` (+ supervisor/verdict files), AND — once the
#   expected input is in place — S1's edits to `tools/asr-lab/t11c_replay.py` and `tests/test_t11c_replay.py` all exist
#   BEFORE this task runs. They are NOT this task's output and NOT a failed check. NEVER `git checkout`/`stash`/`restore`
#   tasks.json, NEVER revert/stash S1's harness or test edits, never delete agent/PRP dirs, never `git clean`. Scope
#   every status check to what this task owns: capture a PRE-RUN BASELINE of
#   `git status --short voice_typing integrations tools tests README.md` and require it IDENTICAL afterwards (an
#   "empty diff" guard would false-fail on S1's expected input); only `architecture/t11c_results.md` must be new.
# CRITICAL #10 — S1 MUST HAVE LANDED BEFORE THE GPU RUN (hard precondition). The item's OUTPUT requires alias
#   confirmation and its INPUT is "the harness from P1.M2.T1.S1". At HEAD the harness has no alias arm (corrections
#   disabled at :722/:900). Running at HEAD burns the single permitted GPU run on a record with no alias section.
#   Task 1 checks FIRST; absent → BLOCKED (no run, no record, report 'blocked: P1.M2.T1.S1 has not landed', stop).
#   Present → the alias section in a RUN record is a HARD pass/fail check (a RUN without it = failed delivery).
```

## Implementation Blueprint

### Data models and structure

None (an evidence run). The record's structure is the harness's: `Status`, `reason`/`detail` (NOT RUN), GPU line, generated timestamp; for RUN: per-category off/on term accuracy, unwanted substitutions, partial/final latency, verdict, and (S1-dependent) the alias table.

### Implementation Tasks (ordered)

```yaml
Task 1: PRECONDITION + PRECHECK (read-only) — do these BEFORE anything else
  - (1a) S1 LANDED? `grep -nE 'heard_in_on|right_closed|alias' tools/asr-lab/t11c_replay.py` shows the alias arm,
    OR `timeout 60 .venv/bin/python tools/asr-lab/t11c_replay.py --help | grep -n -- --alias` lists it. If NEITHER:
    **BLOCKED** — do NOT run the GPU replay, write NO record, report `blocked: P1.M2.T1.S1 has not landed`, stop.
  - (1b) Capture the PRE-RUN BASELINE: `git status --short voice_typing integrations tools tests README.md`
    (a handful of lines; S1's harness/test edits and any pre-existing ` M tests/test_t11c_replay.py` are EXPECTED
    here — record them verbatim, never revert them).
  - (1c) `timeout 15 nvidia-smi --query-gpu=memory.used,memory.total,memory.free --format=csv` → record output.
  - (1d) Confirm the daemon is not armed / models unloaded (`systemctl --user is-active voice-typing`;
    `pgrep -af recorder_host` → none). Do NOT change either.
  - (1e) If free < 3072 MiB: ask the operator to free VRAM (never kill; never lower the threshold). Proceed
    regardless after the ask.

Task 2: RUN ONCE
  - `timeout 600 .venv/bin/python tools/asr-lab/t11c_replay.py --out plan/010_8767744c76e2/architecture
     --copy-to plan/010_8767744c76e2/architecture` (bash-tool timeout ≥ 900). Capture the exit code and the
    stdout/stderr tail (bounded — do not flood context).
  - Expect the cosmetic "t11c: not copied: … are the same file" line (Critical #3) — not a failure.

Task 3: CLASSIFY (decision tree)
  - exit 0 → RUN: verify the record has Status: RUN + off/on tables + **the alias-confirmation section — HARD
    check: `grep -nE 'heard_in_on|alias' …/t11c_results.md` must hit; a RUN record WITHOUT the alias section is a
    FAILED delivery (do not report success; re-check the S1 precondition and the harness) — plus GPU/generated lines.
  - exit 3 → NOT RUN: verify reason/detail; record and STOP (no retry).
  - exit 1 → read the record's failure reason; if environmental (espeak-ng/sox), fix the env and re-run ONCE;
    if a harness defect, report it (do not patch the model or hand-edit the record).
  - exit 2 → fix the invocation (argparse); re-run once.

Task 4: REPORT
  - Summarize in the task result: S1 precondition result, precheck numbers, exit code, Status, and (RUN) the
    headline off vs on term accuracy + latency split + **alias exact count (the alias section MUST be present —
    hard check)**; (NOT RUN) the reason; (precondition failed) `blocked: P1.M2.T1.S1 has not landed`.
  - Scope guard = no NEW changes vs the baseline: re-run `git status --short voice_typing integrations tools tests
    README.md` and require it IDENTICAL to Task 1b's baseline; `git status --short plan/010_8767744c76e2/architecture/`
    == exactly the new record. Leave every pre-existing entry (tasks.json, P1M2T1S1/, P1M2T2S1/, agents/,
    supervisor/verdict, AND S1's harness/test edits) exactly as found — never reverted/stashed/deleted.
```

### Implementation Patterns & Key Details

```bash
# The whole task, in order (each under timeout; bash-tool timeout ≥ 900 for the run):
cd /home/dustin/projects/voice-typing
# (1a) HARD PRECONDITION — the S1 alias arm must exist, else BLOCKED (no run, no record):
grep -nE 'heard_in_on|right_closed|alias' tools/asr-lab/t11c_replay.py | head -5      # must show the alias arm
# (1b) pre-run baseline (S1's harness/test edits are EXPECTED here — never revert them):
git status --short voice_typing integrations tools tests README.md > /tmp/t11c_baseline.txt
# (1c) precheck:
timeout 15 nvidia-smi --query-gpu=memory.used,memory.total,memory.free --format=csv
# (2) run once:
timeout 600 .venv/bin/python tools/asr-lab/t11c_replay.py \
    --out plan/010_8767744c76e2/architecture \
    --copy-to plan/010_8767744c76e2/architecture ; echo "exit=$?"
#   exit 0 → RUN record   |   exit 3 → NOT RUN (record + stop)   |   exit 1 → harness/env   |   exit 2 → invocation
# (3) verify well-formed + the HARD alias check for RUN:
sed -n '1,12p' plan/010_8767744c76e2/architecture/t11c_results.md
grep -nE 'heard_in_on|alias' plan/010_8767744c76e2/architecture/t11c_results.md   # required when Status: RUN
# (4) scope guard = no NEW changes vs the baseline (never "diff empty"):
git status --short voice_typing integrations tools tests README.md | diff - /tmp/t11c_baseline.txt && echo "scope OK"
git status --short plan/010_8767744c76e2/architecture/                               # exactly the new record
# (an unscoped `git status` also lists the pipeline's own pre-existing state — tasks.json, P1M2T1S1/, agents/ — leave it alone)
```

### Integration Points

```yaml
EVIDENCE:
  - record: "plan/010_8767744c76e2/architecture/t11c_results.md (harness-written; RUN or NOT RUN)"
CONSUMED-BY:
  - P1.M2.T3.S1: "applies the acceptance-#15 claim gate to this record and aligns README/asr-lab README"
INPUTS:
  - harness: "tools/asr-lab/t11c_replay.py (HEAD or with S1's alias arm — the explicit --out makes the record
              location independent of S1's default-path change)"
```

## Validation Loop

### Level 1: Precondition + precheck (read-only)

```bash
cd /home/dustin/projects/voice-typing
# HARD precondition — the S1 alias arm. Absent → BLOCKED (no run, no record, report 'blocked: P1.M2.T1.S1 has not landed'):
grep -nE 'heard_in_on|right_closed|alias' tools/asr-lab/t11c_replay.py | head -5
# pre-run baseline for the scope guard (S1's harness/test edits EXPECTED here):
git status --short voice_typing integrations tools tests README.md > /tmp/t11c_baseline.txt; cat /tmp/t11c_baseline.txt
timeout 15 nvidia-smi --query-gpu=memory.used,memory.total,memory.free --format=csv
systemctl --user is-active voice-typing; pgrep -af recorder_host || echo "models unloaded (ok)"
```

### Level 2: The run (THE gate — one invocation)

```bash
cd /home/dustin/projects/voice-typing
timeout 600 .venv/bin/python tools/asr-lab/t11c_replay.py \
    --out plan/010_8767744c76e2/architecture \
    --copy-to plan/010_8767744c76e2/architecture; echo "exit=$?"
# bash-tool timeout >= 900. Expected "t11c: record written: …/architecture/t11c_results.md"
# and the harmless "t11c: not copied: … are the same file" (Critical #3).
```

### Level 3: Record verification (alias section is a HARD check for RUN)

```bash
cd /home/dustin/projects/voice-typing
test -s plan/010_8767744c76e2/architecture/t11c_results.md && echo "record present"
grep -nE '^Status:|^- GPU:|^- generated:|^reason:|^detail:' plan/010_8767744c76e2/architecture/t11c_results.md
# exit 0 → "Status: RUN": off/on tables AND the alias section MUST be present (a RUN without it = FAILED delivery):
grep -nE 'heard_in_on|alias' plan/010_8767744c76e2/architecture/t11c_results.md || echo "ALIAS SECTION MISSING (hard fail)"
# exit 3 → "Status: NOT RUN" + reason + detail
```

### Level 4: Scope guard (no NEW changes vs the pre-run baseline)

```bash
cd /home/dustin/projects/voice-typing
git status --short plan/010_8767744c76e2/architecture/   # == exactly: ?? plan/010_8767744c76e2/architecture/t11c_results.md
# the guard is "IDENTICAL to the Task 1b baseline", NOT "diff empty" — S1's harness/test edits are the EXPECTED input:
git status --short voice_typing integrations tools tests README.md | diff - /tmp/t11c_baseline.txt && echo "scope OK (no new changes)"
# NOTE: an UNSCOPED `git status --short` will ALSO show pre-existing state — ` M plan/010_8767744c76e2/tasks.json`,
# `?? plan/010_8767744c76e2/P1M2T1S1/`, `?? plan/010_8767744c76e2/P1M2T2S1/`, `?? plan/010_8767744c76e2/agents/*`, the
# supervisor/verdict files, AND S1's edits to tools/asr-lab/t11c_replay.py + tests/test_t11c_replay.py. None are produced
# by this task and none is a failure: do NOT revert/stash/checkout/delete them (that would destroy S1's work).
```

## Final Validation Checklist

### Technical Validation
- [ ] Precheck numbers recorded; no process killed, no daemon stop/restart, threshold unchanged.
- [ ] Harness ran exactly once under `timeout 600` (bash ≥ 900); exit code captured.
- [ ] Record present and well-formed; `Status` matches the exit code; generated timestamp present.
- [ ] Exit 3 → stopped (no retry); exit 1 → reason captured for a harness/env fix.

### Feature Validation
- [ ] **S1 precondition passed before the run** (alias arm present in the harness); otherwise BLOCKED with no run and no record.
- [ ] RUN: off vs on term accuracy per category, unwanted substitutions, partial/final latency separately; **alias-confirmation section PRESENT (hard pass/fail — a RUN without it is a failed delivery, never "valid either way")**; no deterministic replacement counted as recognition.
- [ ] NOT RUN: `reason: gpu_busy|cuda_unavailable` + `detail` (free vs required) — honest, never fabricated.

### Code Quality Validation
- [ ] No source/harness/test edits; the record is the harness's own output (never hand-edited).
- [ ] Daemon never armed during the run; GPU never freed by force.
- [ ] Scope guard passed: `git status --short voice_typing integrations tools tests README.md` IDENTICAL to the pre-run baseline; pre-existing pipeline state (tasks.json, P1M2T1S1/, P1M2T2S1/, agents/, supervisor/verdict) AND S1's harness/test edits left exactly as found — never reverted/stashed/deleted.

### Documentation & Deployment
- [ ] No README/asr-lab README changes (P1.M2.T3.S1's).
- [ ] Task result states: S1 precondition result, precheck, exit, Status, alias exact count (RUN) or NOT RUN reason or `blocked: P1.M2.T1.S1 has not landed`.

---

## Anti-Patterns to Avoid

- ❌ Don't kill `strata` (pid 2563556) or any process, stop the daemon, or lower `--min-free-mib` to get a RUN (Critical #1).
- ❌ Don't retry the harness in a loop on exit 3 — NOT RUN is the deliverable when the GPU is busy (Critical #2).
- ❌ Don't treat the `not copied: … are the same file` line as a failure or "fix" the harness for it (Critical #3).
- ❌ Don't arm the daemon or restart the unit while the harness runs (Critical #4).
- ❌ Don't run without the dual timeouts or from `tools/asr-lab` with a relative interpreter path (Critical #5/#6).
- ❌ Don't hand-compose, hand-edit, or "improve" the record markdown (Critical #7).
- ❌ Don't edit the harness, tests, README, or any plan/tasks/PRD file (Critical #8).
- ❌ Don't run the GPU replay before S1's alias arm has landed — Task 1's precondition blocks it (no run, no record, report `blocked`), so the single permitted run is never burned on an alias-less record (Critical #10).
- ❌ Don't report a RUN record without the alias section as success — it is a failed delivery (hard check).
- ❌ Don't use a "diff must be empty" scope guard — S1's harness/test edits are the expected input; compare against the pre-run baseline instead (Critical #9).
- ❌ Don't revert, stash, checkout, or delete the pre-existing `tasks.json` / `P1M2T1S1/` / `P1M2T2S1/` / `agents/` / supervisor-verdict entries — or S1's `t11c_replay.py` + `test_t11c_replay.py` edits — to make a scope check pass; that is pipeline/S1 state (Critical #9).

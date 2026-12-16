# PRP — P1.M2.T3.S1: Align README and asr-lab README with the T11c outcome

## Goal

**Feature Goal**: Apply the **acceptance-#15 claim gate** to the recorded T11c evidence and make
`README.md` + `tools/asr-lab/README.md` state exactly what the record supports — quoting measured
figures verbatim and pointing at the real record path — fixing the stale pointer at
`README.md:554-560` ("results are recorded per run in `tools/asr-lab/README.md`" — false; the
record is `t11c_results.md`).

**Deliverable** (2 markdown files edited; no code, no tests, no new files):
- `README.md` — replace the "Real-speech evidence (T11c)" bullet (@554-560).
- `tools/asr-lab/README.md` — update the `t11c_replay.py` bullet (@20-24) and the record-location
  notes (@43-44) with the outcome + both record paths.
- (Only if a spec concern arises) append to `plan/010_8767744c76e2/architecture/findings.md`.

**Success Definition**:
- (a) The README claim is decided STRICTLY from `plan/010_8767744c76e2/architecture/t11c_results.md`:
  "demonstrated on this model" ONLY if `Status: RUN` AND `verdict: BENEFIT` AND absolute latency
  within PRD §6 targets (partial cadence ≤ 300 ms; final ≤ 1.5 s; paced lane actually ran) AND the
  alias arm reproduces the exact spelling. Otherwise it says the hint benefit is **not demonstrated
  yet**, that explicit `--instead-of` corrections remain fully supported and tested, and what is
  still needed.
- (b) Every quoted number appears verbatim in the record (no rounding, no derived figures).
- (c) Both docs name the correct record paths (default gitignored run record + the committed copy).
- (d) No edits outside the two READMEs (+ findings.md if needed); PRD.md untouched.

## User Persona

**Target User**: a reader deciding whether to rely on hotword hints for their own vocabulary, and
P1.M3.T1.S1 (acceptance-tracker sweep) which inherits this wording. **Use Case**: "Does the hint
path actually help on this model, and where is the evidence?" **Pain Points**: a stale pointer to
a README that holds no numbers; an unqualified "works" claim with no evidence.

## Why

- PRD §7 #15: T11c "must demonstrate a recognition benefit on representative domain speech without
  materially increasing false substitutions or breaking existing latency targets **before claiming
  the hint path works on that model**." The README is where that claim would be read.
- The harness auto-verdict is relative (lag on vs off); the PRD targets are absolute — the README
  gate must check both, or it would over-claim.
- Evidence discipline: never fabricate or round; NOT RUN is a first-class recorded outcome.

## What

Read the record → evaluate the 4-clause gate → write the matching README text (templates below) →
fix both pointers → verify quoted figures against the record.

### Success Criteria

- [ ] `README.md` T11c bullet reflects the record's status/verdict and quotes its figures verbatim.
- [ ] `tools/asr-lab/README.md` T11c lines are consistent with the same outcome + record paths.
- [ ] `grep` cross-check: each quoted number in the READMEs is present in `t11c_results.md`.
- [ ] No "NOT RUN when the GPU is busy"-only stub remains if the record is RUN (and vice versa).

## All Needed Context

### Context Completeness Check

_Pass._ The research note carries the verbatim current text of both edit sites, the record's exact
shape and `verdict()` semantics (t11c_replay.py:310-328), the PRD latency targets, the 4-clause
gate, and the scope boundary (ACCEPTANCE row #15 belongs to P1.M3.T1.S1).

### Documentation & References

```yaml
# MUST READ — current text, record shape, verdict semantics, the claim gate.
- docfile: plan/010_8767744c76e2/P1M2T3S1/research/t11c_readme_claim_gate.md
  why: "§1 verbatim anchors (README.md:554-560; asr-lab README:20-24, 43-44). §2 record shape +
        verdict() rules. §3 the 4-clause claim gate + the not-demonstrated fallback. §4 scope."
  section: "ALL."

# THE INPUT (produced by P1.M2.T2.S1, parallel) — decide only from this file.
- file: plan/010_8767744c76e2/architecture/t11c_results.md
  why: "Status/RUN tables (per-category accuracy off vs on, unwanted substitutions, partial +
        final latency separately, verdict line, alias-confirmation table) or NOT RUN + reason."
  critical: "Must exist and be complete (RUN ⇒ alias section present). If absent/incomplete STOP
             and report blocked — never decide from the old plan/009 NOT RUN record."

# MUST READ — the files edited.
- file: README.md
  why: "Replace the whole bullet starting '- **Real-speech evidence (T11c).**' through
        'No numbers are quoted here.' (anchor is unique)."
- file: tools/asr-lab/README.md
  why: "t11c_replay.py bullet (@20-24) + run-command notes (@43-44): keep the default-path facts,
        add the outcome and the committed-copy path."

# CONTEXT — verdict source + PRD targets.
- file: tools/asr-lab/t11c_replay.py
  why: "verdict() @310-328: HARMFUL iff subs_on > subs_off+1 or lag bound exceeded; BENEFIT iff
        domain recall gain >= +0.10 and subs bound holds; else NO MEASUREABLE BENEFIT; missing lag
        = unevaluable (caveat). Read-only."
- docfile: PRD.md   # §6 latency targets + T11c + §7 #15 + §4.11
  why: "Absolute targets: partial cadence <= 300 ms while speaking; final <= 1.5 s after end of
        utterance. #15 wording the README claim must not exceed."
```

### Current Codebase tree (relevant slice)

```bash
README.md                         # EDIT: T11c bullet @554-560
tools/asr-lab/README.md           # EDIT: T11c lines @20-24 (+ @43-44 record notes)
tools/asr-lab/t11c_replay.py      # READ-ONLY (verdict semantics)
plan/010_8767744c76e2/architecture/t11c_results.md   # INPUT (S1) — may not exist yet
plan/010_8767744c76e2/architecture/findings.md       # append ONLY for a spec concern
tests/ACCEPTANCE.md               # DO NOT EDIT (P1.M3.T1.S1 owns row #15)
```

### Known Gotchas

```bash
# CRITICAL #1 — DECIDE FROM THE RECORD ONLY. No re-run of the harness here (P1.M2.T2.S1 owns the
#   run; it needs a quiet GPU and must never be triggered by a docs task).
# CRITICAL #2 — HARNESS VERDICT IS RELATIVE; PRD TARGETS ARE ABSOLUTE. BENEFIT alone is NOT
#   enough: also require partial cadence <= 300 ms and final <= 1.5 s in the record, and that the
#   paced lane ran (a 'lag unevaluable' caveat blocks the latency clause of the claim).
# CRITICAL #3 — NEVER ROUND OR DERIVE. Copy figures character-for-character from the record
#   (e.g. '72/120', '0.42 s'). Per-utterance exact/heard rows are detail, not new aggregates.
# CRITICAL #4 — THE OLD RECORD IS NOT THE EVIDENCE. plan/009_.../t11c_results.md is a prior-round
#   NOT RUN; only plan/010_8767744c76e2/architecture/t11c_results.md counts.
# CRITICAL #5 — ACCEPTANCE.md HAS NO #15 ROW: leave it; P1.M3.T1.S1 adds it. Don't touch PRD.md;
#   spec concerns go to plan/010_8767744c76e2/architecture/findings.md.
# GOTCHA #6 — README.md uses '—' em dashes and hard-wrapped bullets; keep the wrapping style.
```

## Implementation Blueprint

### Data models and structure

None (doc sync). The decision table: {RUN?, verdict, abs latency ok?, paced lane ran?, alias exact?}
→ demonstrated | not demonstrated.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: PRECONDITION — the record
  - R=plan/010_8767744c76e2/architecture/t11c_results.md; test -f "$R" || STOP (report blocked).
  - grep -nE '^Status:|^verdict|Verdict|alias|exact|cadence|final|partial|unevaluable|caveat' "$R"
  - If Status: RUN but no alias section → STOP (incomplete record; report to S1).

Task 2: EVALUATE the gate (record the 4 answers in your notes)
  - (1) Status RUN?  (2) verdict == BENEFIT?  (3) partial cadence <= 300 ms AND final <= 1.5 s,
    paced lane ran (no unevaluable caveat)?  (4) alias rows all 'exact'?
  - ALL yes → DEMONSTRATED; otherwise → NOT DEMONSTRATED (note which clause failed).

Task 3: EDIT README.md — replace the T11c bullet (anchor: the 4-line bullet @554-560)
  - DEMONSTRATED template (fill ONLY from the record):
      - **Real-speech evidence (T11c).** The hotword A/B replay (hints off vs on, corrections
        disabled) plus the corrections-enabled alias arm ran on this model (large-v3-turbo@float16):
        domain-sentence term accuracy <off> → <on>, unwanted substitutions <off> → <on>,
        partial cadence median <x> ms, final lag median <y> s (targets: <= 300 ms, <= 1.5 s);
        the recurring alias `Hyperland` → `hyprland` produced the exact spelling in <n>/<n> cases.
        Record: `plan/010_8767744c76e2/architecture/t11c_results.md` (harness:
        `tools/asr-lab/t11c_replay.py`; per-run default output `tools/asr-lab/results/t11c/`).
  - NOT DEMONSTRATED template:
      - **Real-speech evidence (T11c).** The hint benefit is NOT demonstrated on this model yet:
        <Status/verdict + the recorded figures verbatim, e.g. 'Status: NOT RUN (gpu_busy)' or
        'verdict: NO MEASUREABLE BENEFIT — domain accuracy 70/120 → 74/120'>. Explicit
        `--instead-of HEARD` corrections remain fully supported and tested (T11a/T11b) and do not
        depend on this result. Still needed: <e.g. a RUN with free VRAM / a >= +0.10 domain gain
        without extra substitutions / latency inside the <= 300 ms and <= 1.5 s targets>. Record:
        `plan/010_8767744c76e2/architecture/t11c_results.md` (harness `tools/asr-lab/t11c_replay.py`).
  - HARMFUL: use the NOT DEMONSTRATED template and name the regression (subs or lag) verbatim.

Task 4: EDIT tools/asr-lab/README.md — T11c lines
  - In the t11c_replay.py bullet (@20-24) keep the mechanics; append one sentence with the
    outcome + committed-copy path: "Latest recorded outcome (plan 010): <status/verdict + date>,
    committed at `plan/010_8767744c76e2/architecture/t11c_results.md`."
  - Keep @43-44 command + default (gitignored) record path; ensure the two docs agree on paths.

Task 5: (only for a spec concern) append to architecture/findings.md — e.g. the relative-only
  auto-verdict vs the PRD's absolute targets, or an unevaluable-latency caveat. Never edit PRD.md.

Task 6: VERIFY — every quoted figure greps in the record; both READMEs agree; scope guard.
```

### Implementation Patterns & Key Details

```bash
# Decision inputs (record only):
grep -nE '^Status:|verdict|Verdict|alias|exact|cadence|median|unevaluable|caveat|generated' \
  plan/010_8767744c76e2/architecture/t11c_results.md
# Quote check after editing (each number you quoted must hit the record):
for n in <figure1> <figure2> ...; do grep -qF -- "$n" plan/010_8767744c76e2/architecture/t11c_results.md && echo "ok $n" || echo "MISSING $n"; done
```

### Integration Points

```yaml
INPUT (consumed, read-only): plan/010_8767744c76e2/architecture/t11c_results.md (P1.M2.T2.S1).
PRODUCED: README.md + tools/asr-lab/README.md consistent with the record (+ findings.md note if any).
DOWNSTREAM: P1.M3.T1.S1 (acceptance #15 row + doc sweep) inherits this wording.
DO NOT TOUCH: PRD.md, tasks.json, tests/, voice_typing/, tools/asr-lab/*.py, tests/ACCEPTANCE.md;
  never run t11c_replay.py here.
```

## Validation Loop

### Level 1: Precondition + decision record

```bash
test -f plan/010_8767744c76e2/architecture/t11c_results.md && echo present || echo BLOCKED
grep -nE '^Status:|verdict|alias|exact' plan/010_8767744c76e2/architecture/t11c_results.md | head -20
```

### Level 2: Quote fidelity (fails if a number was rounded/invented)

```bash
# For every figure quoted in the two READMEs:
grep -qF -- "<figure>" plan/010_8767744c76e2/architecture/t11c_results.md || echo "NOT IN RECORD: <figure>"
grep -n "Real-speech evidence (T11c)" README.md            # bullet replaced, no stale pointer
grep -q "recorded per run in \`tools/asr-lab/README.md\`" README.md && echo "STALE POINTER REMAINS" || echo "pointer fixed"
grep -n "t11c_results.md" tools/asr-lab/README.md README.md  # both name the record paths
```

### Level 3: Consistency + scope

```bash
# Both docs state the SAME status/verdict word (RUN/NOT RUN; BENEFIT/NO MEASUREABLE BENEFIT/HARMFUL):
grep -oE "NOT RUN|NO MEASUREABLE BENEFIT|BENEFIT|HARMFUL" README.md tools/asr-lab/README.md | sort | uniq -c
git status --short    # ONLY README.md + tools/asr-lab/README.md (+ findings.md if appended)
```

### Level 4: Creative & Domain-Specific

Not applicable — a docs task; the harness must NOT be re-run (GPU; owned by P1.M2.T2.S1).

## Final Validation Checklist

### Technical Validation
- [ ] Record present + complete; gate evaluated with the 4 answers noted.
- [ ] Every quoted figure greps verbatim in the record (Level 2).

### Feature Validation
- [ ] README claim == what the record supports (demonstrated only if all 4 clauses hold).
- [ ] Not-demonstrated path states corrections remain supported/tested + what is still needed.
- [ ] Stale pointer removed; both docs name the run-record and committed-copy paths.

### Code Quality / Scope
- [ ] Only the two READMEs changed (+ findings.md for a spec concern); no PRD/tasks/tests/source.
- [ ] ACCEPTANCE.md untouched (P1.M3.T1.S1); harness not re-run.

---

## Anti-Patterns to Avoid

- ❌ Don't claim "demonstrated" on `verdict: BENEFIT` alone — the PRD latency targets are absolute.
- ❌ Don't round, average, or re-aggregate record figures; don't quote the old plan/009 NOT RUN.
- ❌ Don't run `t11c_replay.py` or touch the GPU/service for a docs task.
- ❌ Don't decide without the record — absent/incomplete ⇒ blocked report, not a guess.
- ❌ Don't edit PRD.md or add the ACCEPTANCE #15 row (other owners); spec concerns → findings.md.
- ❌ Don't leave "No numbers are quoted here" if numbers are now recorded (or quote numbers for a NOT RUN).

---

## Confidence Score

**9/10**. A two-file doc sync with verbatim anchors, a mechanical 4-clause gate, the harness's
exact verdict semantics, and a grep-based quote-fidelity check. Residual risk (−1): the S1 record
may not have landed (or is an incomplete RUN) at implementation time — handled by a hard
precondition that stops rather than guesses.

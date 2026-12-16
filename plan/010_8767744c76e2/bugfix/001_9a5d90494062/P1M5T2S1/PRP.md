# PRP — P1.M5.T2.S1: Sweep README.md for staleness against the whole changeset

## Goal

**Feature Goal**: Bring `README.md` into exact agreement with the behavior shipped by bugfix round
001's 12 implementing subtasks (BUG-001…BUG-008), making ONLY edits that reflect behavior already
implemented and leaving accurate sections untouched. This is the Mode B changeset-level doc task.

**Verified baseline (LIVE this session — see research §2)**: the README is already right on the
command count and exit codes; **three passages are stale or missing** and need edits; the other
contract items pass with grep evidence.

**Deliverable**:
- `README.md` with exactly three edits (E1–E3 below), nothing else.
- The subtask result lists the exact lines changed (E1–E3 before→after) plus the grep evidence for
  the "no changes needed" items (a)/(b).

**Success Definition**:
- (a) voicectl command list / error-path prose: verified consistent with the 14-command chooser and
  the single-usage argparse output — NO edit; grep evidence recorded.
- (b) Personal-vocabulary section: no contradiction with the contraction-safe boundary rule or the
  control-character rejection in `vocab add` — NO edit; grep evidence recorded.
- (c) The config table row `asr.graceful_stop` carries the `[output].graceful_stop` deprecated-alias note (E1).
- (d) The text-filter description mentions the control/bidi strip (E2).
- (e) The unknown-key config prose names the shipped `ValueError` + message format (E3).
- (f) `PRD.md` untouched; `git diff --stat` shows README.md (and, only on a concrete stale hit, an
  adapter README) and nothing under `voice_typing/`, `tests/`, or `PRD.md`.

## User Persona

**Target User**: the operator reading README.md as the full voicectl/config reference (README calls
`voicectl --help` the generated source of truth and itself "the full list"), plus P1.M5.T1.S1's
verification consumer reading the closeout.

**Use Case**: Post-fix, a user copies the older `[output].graceful_stop` sample, mistypes a config
key, or asks whether typed text can carry control characters — the README must answer all three
the way the code now behaves.

**Pain Points Addressed**: stale exception type sends users hunting a `TypeError` that no longer
exists for unknown keys; the alias note lives 240 lines away from the config table row it belongs to;
the new control/bidi guard is invisible at the overview level.

## Why

- The README is the full reference; `install.sh` prints only a subset. Drift here misleads every user.
- The contract forbids aspirational edits; every edit below is pinned to a verified source line.

## What

Three targeted README edits + a conditional narrow grep of the two adapter READMEs + a changes list.

### Success Criteria

- [ ] E1: row `asr.graceful_stop` (~L618) ends with an alias cross-reference.
- [ ] E2: one sentence near "Rejected finals recover" (~L384-385) states the control/bidi strip and that `vocab add` rejects such characters.
- [ ] E3: ~L644-647 says unknown keys/tables raise `ValueError` with a `[section] unknown key(s) …` message and that the daemon logs one line; the wrong-type `TypeError` sentence (~L648) is left intact.
- [ ] (a)/(b): zero edits; grep evidence in the result.
- [ ] No other file changed; `PRD.md` unmodified.

## All Needed Context

### Context Completeness Check

_Pass._ The implementer gets the exact stale lines, the exact shipped facts (file:line) they must
match, ready-to-paste replacement text, the leave-alone list, and failing-capable grep gates. No
code knowledge beyond the table below is needed.

### Documentation & References

```yaml
# MUST READ — this item's verified audit (the spec).
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M5T2S1/research/readme_staleness_audit.md
  why: "§1 shipped-behavior oracle with file:line for each subtask; §2 the per-contract-item table
        (finding → action); §3 adapter-README narrow grep; §4 the evidence commands for (a)/(b)."
  critical: "ERRATUM — §4's second command comment ('0 hits' for choose from|thirteen|13
             commands) is WRONG: the live README has exactly 1 hit (L320, the ACCURATE history
             'thirteen commands at that point … fourteen in total' — a leave-alone line). Use this
             PRP's Level 3 gate, not §4's comment."

# MUST READ (slices only — README is ~905 lines).
- file: README.md
  why: "L380-386 (E2 site), L616-620 (config table rows incl. asr.graceful_stop → E1 site),
        L640-668 (config-loader prose → E3 site), L48-52/L106-124/L322 (command count — leave),
        L513-568 (vocabulary section — leave), L375-377 (alias prose — accurate, leave)."

# READ-ONLY oracles (verify, don't edit).
- file: voice_typing/config.py
  why: ":645-663 alias absorb (applied + ONE DeprecationWarning, hidden by default); :741 unknown
        key(s) → ValueError with [table] message; :729 wrong TYPE → TypeError (README already right)."
- file: voice_typing/daemon.py       # :6871 one-line 'failed to load config: %s' log
- file: voice_typing/textproc.py     # :9-10 clean() deletes C0/C1, zero-width, bidi code points
- file: voice_typing/vocabulary.py   # :151-160 vocab add rejects control/bidi (invalid_term); :578-632 contraction joiner
- file: voice_typing/ctl.py          # :132 _CHOOSER = (*_COMMANDS, 'vocab') — 14 names; usage printed once

# Parallel contract (no overlap).
- file: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M5T1S1/PRP.md
  why: "S1 runs the hermetic + adapter sweeps, makes NO edits, writes P1M5T1S1/sweep_results.md.
       This item edits README.md only — zero file overlap. Cite its counts; do not re-run its sweeps."
```

### Current Codebase tree (relevant slice)

```bash
README.md                          # ~905 lines; 3 stale/missing passages (E1-E3) — the ONLY file to edit
integrations/neovim/README.md      # conditional: edit only on a concrete stale hit (§3 narrow grep)
integrations/pi/README.md          # same
PRD.md                             # HUMAN-OWNED — never edit (its §4.5 sample still shows [output] graceful_stop)
voice_typing/{config,daemon,textproc,vocabulary,ctl}.py   # oracles, read-only
```

### Desired Codebase tree

```bash
README.md   # MODIFIED: E1 (config table row), E2 (control/bidi sentence), E3 (unknown-key prose)
```

### Known Gotchas

```python
# CRITICAL #1 — EDIT ONLY WHAT IS STALE. Leave L48-52, L106-124, L322, L313-333, L375-377, L513-568,
#   and L648 (wrong-type TypeError) exactly as they are — all verified accurate.

# CRITICAL #2 — exception TYPES differ by case and the README must keep both: unknown KEY/TABLE →
#   ValueError (config.py:741); wrong TYPE for a known key → TypeError (config.py:729). Do not
#   "fix" the TypeError sentences at L648/L655/L664.

# CRITICAL #3 — the "Restart=on-failure loops it" claim stays: daemon.main still returns 1; the fix
#   changed the message + journal verbosity (one line), not the restart behavior.

# CRITICAL #4 — PRD.md is human-owned. Its §4.5 sample places graceful_stop under [output]; the
#   README alias note is the correct place to document the shipped accommodation. Never edit PRD.md.

# CRITICAL #5 — line numbers drift once you edit; re-locate by anchor text, edit top-to-bottom is
#   NOT required — use unique anchor strings (the edit tool matches text, not lines).

# CRITICAL #6 — commands: read slices (sed -n 'A,Bp'), pipe greps through cut/head; any non-trivial
#   command under `timeout` + a bash-tool timeout (AGENTS.md Rule 1). Docs-only item: no pytest needed.

# CRITICAL #7 — the working tree ALREADY contains ` M plan/010_…/tasks.json` (pipeline bookkeeping,
#   modified before this task starts) and untracked plan/ dirs. They are pipeline-owned: EXPECTED in
#   any unscoped `git status` / `git diff --stat`. Never `git checkout`/revert them; scope the gates
#   to voice_typing/ tests/ PRD.md (Level 3).
```

## Implementation Blueprint

### Data models and structure

N/A — documentation edits only.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: ORIENT — confirm the three sites still match the audit.
  - RUN: sed -n '382,386p;616,620p;642,650p' README.md | cut -c1-200
  - EXPECT: "Rejected finals recover" bullet; table row starting "| `asr.graceful_stop`"; the
    sentence "rejects unknown keys — and unknown top-level tables — with `TypeError`".
  - IF a site already reads correctly (someone edited it meanwhile) → record "already fixed", skip that edit.

Task 1: E3 — config-loader prose (~L644-647). Replace the clause
  "The config loader (`config.py`) rejects unknown keys —\nand unknown top-level tables — with `TypeError`, so a stray key *or a mistyped section\nname* makes the daemon fail to load"
  WITH:
  "The config loader (`config.py`) rejects unknown keys —\nand unknown top-level tables — with a `ValueError` naming the table and the key(s)\n(`[asr] unknown key(s) graceful_stopp (known: …)`), and the daemon logs that one line\n(`failed to load config: …`) — so a stray key *or a mistyped section\nname* makes the daemon fail to load"
  - PRESERVE the rest of the paragraph (the "...and systemd's `Restart=on-failure` loops it forever." tail).
  - LEAVE L648 "raises `TypeError`" (wrong type) untouched.
  - WHY this example: `[output].graceful_stop` itself NEVER reaches the unknown-key gate — the
    alias absorb (`_absorb_deprecated_output_graceful_stop`, config.py ~:645-667) drops it BEFORE
    the gate at :741 — so a README example quoting it would contradict E1. Quote a genuinely
    unknown key (e.g. `graceful_stopp`), never the accepted alias.

Task 2: E1 — config table row `asr.graceful_stop` (~L618). Append INSIDE the row's description cell,
  before the closing ` |`:
  " The older `[output].graceful_stop` placement is accepted as a deprecated alias (applied, one `DeprecationWarning`)."
  - Do NOT add a table row; do NOT touch `output.delivery` or neighbors.

Task 3: E2 — control/bidi strip. Directly AFTER the "Rejected finals recover." bullet (~L384-386)
  add ONE bullet:
  "- **Control characters never reach the keyboard.** Independently of the blocklist, every typed
     text is stripped of control and bidi characters (C0/C1 controls, zero-width space, bidi
     overrides) before it reaches the typing backend, and `voicectl vocab add` rejects such
     characters in terms and heard spellings."
  - ONE place only (no duplicate in the config table — no config key governs it).

Task 4: ADAPTER READMEs (conditional). RUN:
  grep -nE 'unknown key|TypeError|graceful_stop|control char|bidi|choose from|thirteen' \
    integrations/neovim/README.md integrations/pi/README.md | cut -c1-160
  - EDIT only a line that states something now false (e.g. quotes TypeError for unknown keys, or a
    13-name chooser). Otherwise record "adapter READMEs: no stale hits".

Task 5: VERIFY (Validation Loop) + report. In the subtask result list each change as
  `README.md:<anchor> — <before> → <after>` (or "no changes needed" + the grep counts for (a)/(b)).
```

### Implementation Patterns & Key Details

```markdown
<!-- E1 target shape (one table row; keep the leading cells verbatim) -->
| `asr.graceful_stop` | `false` | stop = IMMEDIATE disarm … The older `[output].graceful_stop` placement is accepted as a deprecated alias (applied, one `DeprecationWarning`). |

<!-- E3 must keep BOTH types visible in the same paragraph -->
… rejects unknown keys — and unknown top-level tables — with a `ValueError` naming the table and the
key(s) (`[asr] unknown key(s) graceful_stopp (known: …)`), and the daemon logs that one line …
(or `device = 123` … raises `TypeError` at load …)   ← untouched
```

### Integration Points

```yaml
CONSUMES (read-only): voice_typing/{config,daemon,textproc,vocabulary,ctl}.py (the behavior oracle)
PRODUCES: README.md edits E1-E3 (+ conditional adapter-README line); the changed-lines list in the result
FEEDS: P1.M5 closeout (changeset-level docs done); operators
DOES NOT TOUCH: PRD.md, tasks.json, prd_snapshot.md, .gitignore, source, tests, S1's sweep_results.md
```

## Validation Loop

### Level 1: Syntax & Style

```bash
# Markdown table integrity: every config-table row has the same pipe count as its header row.
awk -F'|' '/^\| `/ && NF<5 {print "short row:", NR}' README.md | head      # expect no output
git diff --stat                                                              # README.md (+ adapter README on a real hit); the pipeline-owned ' M plan/…/tasks.json' line is EXPECTED in this unscoped diff — ignore it, never revert it
```

### Level 2: Grep gates (each FAILS if the edit is wrong or missing)

```bash
grep -c 'bidi' README.md                                   # ≥1 (E2) — was 0
grep -c 'deprecated alias' README.md                       # exactly 1 — the E1 row. (The L375 prose says "a deprecated\nalias" across a line break and does NOT count.) A 2nd occurrence violates the one-place-only rule
sed -n '/^| `asr.graceful_stop`/p' README.md | grep -c 'deprecated alias'   # 1 (E1 is IN the row)
grep -nE 'rejects unknown keys' -A3 README.md | grep -c 'TypeError'         # 0 (E3) — was 1
grep -nE 'rejects unknown keys' -A3 README.md | grep -c 'ValueError'        # 1 (E3)
grep -nE 'device = 123' -A1 README.md | grep -c 'TypeError'                # 1 (wrong-type sentence preserved)
```

### Level 3: Leave-alone evidence (must be unchanged)

```bash
grep -c 'fourteen' README.md                               # same count as before the edits (≥3)
sed -n '/^## Personal vocabulary/,/^## Feedback surfaces/p' README.md | grep -cE 'whole|boundar|apostroph|contraction|control'   # 0 → (b)
grep -nE 'choose from|thirteen|13 commands' README.md      # exactly 1 hit = L320 "thirteen commands at that point" (accurate history — LEAVE). Any 'choose from' hit, or a change in this count, is the stale signal
git status --porcelain -- voice_typing tests PRD.md   # empty (no source/test/PRD changes). plan/ entries incl. the pre-existing ' M …/tasks.json' are pipeline-owned and EXPECTED — never git checkout them
```

### Level 4: Content check

```bash
git diff README.md | grep -E '^[+-]' | grep -vE '^(\+\+\+|---)' | cut -c1-200   # exactly the E1-E3 lines
```

## Final Validation Checklist

### Technical Validation
- [ ] L1 table integrity clean; unscoped `git diff --stat` shows README.md (+ adapter README on a real hit) plus the EXPECTED pipeline-owned `plan/…/tasks.json` line — nothing else.
- [ ] L2 six grep gates pass; L3 leave-alone counts unchanged.

### Feature Validation
- [ ] (a)/(b) zero edits with recorded evidence; (c)(d)(e) edits landed as specified.

### Code Quality Validation
- [ ] No aspirational text; every added clause traces to a source line in the oracle table.

### Documentation & Deployment
- [ ] Changed-lines list (before→after) in the subtask result; PRD.md untouched.

---

## Anti-Patterns to Avoid

- ❌ Don't edit PRD.md (human-owned) — even though its §4.5 sample shows the old key placement.
- ❌ Don't "fix" the wrong-type `TypeError` sentences (L648/L655/L664) — that type is still shipped.
- ❌ Don't restate the 14-command list, quote the chooser, or describe the usage block — none is stale.
- ❌ Don't add vocabulary boundary/contraction prose — the section makes no contradicting claim.
- ❌ Don't add a config key/row for the control strip (no key governs it) or duplicate the note.
- ❌ Don't remove the "Restart=on-failure loops it" tail — restart behavior is unchanged.
- ❌ Don't re-run S1's sweeps or edit its files; don't run the daemon/voicectl against the live service.

---

## Confidence Score

**9/10.** All three edits are pinned to verified source lines with ready replacement text, and the
no-change items have failing-capable grep gates. Residual -1: README line anchors may have drifted
if another leaf touched the file — Task 0 re-confirms each site by anchor text before editing.

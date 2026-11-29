# PRP — P1.M2.T3.S4: Publish the opt-in T10d checklist and results status

## Goal

**Feature Goal**: `tests/ACCEPTANCE.md` carries an explicit, honest T10d record: a dated,
operator-runnable checklist for every PRD §6 T10d check (L587), each row marked
`PENDING (operator run not performed)` unless operator evidence was explicitly supplied,
plus a pointer block stating the status of the automated T10a–c evidence — and criteria
row #14 reflects all four gates truthfully.

**Deliverable** (1 doc edit; nothing else):
1. `tests/ACCEPTANCE.md` — EDIT (Mode A):
   - a new section `## T10d — operator opt-in checklist and T10 status (P1.M2.T3.S4, <date> @ HEAD <short>)` **appended at end of file**;
   - row #14's **Status** and **Evidence** cells updated (cell-append only; see Gotcha #1).

**Success Definition**:
- (a) Every PRD L587 T10d check is a checklist row with ID, steps using the real command
  names, expected result, a Status cell, and an Evidence cell; no row is `PASS`/`FAIL`
  without a cited operator evidence source.
- (b) The section states the T10a–c automated status **by reference** to the S1 section
  (and S2/S3 sections if landed), carries S1's open exception list forward, and never
  re-runs, re-counts, or re-claims those results as its own.
- (c) Row #14 remains ONE table line whose Status says T10a/b automated PASS, T10c per the
  T10c sections, T10d **pending — checklist published**; the Evidence cell points at the section.
- (d) `git status --short` shows only `tests/ACCEPTANCE.md` (plus research/); no
  `voice_typing/*`, `integrations/*`, `tests/G1_BASELINE.md`, or test-file changes; the
  user's service was not started, stopped, or restarted by the implementer.
- (e) A reader with no prior knowledge can run the checklist top-to-bottom on their own
  machine and knows exactly how to flip each row.

## User Persona

**Target User**: (1) the operator, who performs the opt-in smoke on their real desktop;
(2) P1.M2.T4.S1 (README sync), which consumes this record to decide what README may claim.

**Use Case**: The delta must "report T10d results, including unverified hardware acceptance,
before claiming completion" (PRD §7 #14). Automation is forbidden on the live desktop, so
the deliverable is a published procedure + an honest pending/acceptance ledger.

**User Journey**: Operator reads section → runs rows D0–D6 in order → pastes results/evidence
into the rows (or hands them to the next session) → row #14 and README (T4.S1) are updated.

**Pain Points Addressed**: "T10d pending" with no definition of pending; risk of Rev 4 lab
logs (G5/G6/`test_idle_and_gpu.sh`) being cited as T10d evidence; three tasks (S2, S3, S4)
editing the same file and the same table row concurrently.

## Why

- PRD §7 #14 is a release gate: T10a–c must pass **and** T10d results must be reported.
- `architecture/verification.md` (T10d opt-in row) prescribes exactly this: record the
  checklist in `tests/ACCEPTANCE.md`; with no hardware/operator run, mark exact checks
  pending + automated-evidence status; do not claim acceptance.
- P1.M2.T4.S1 needs a single, dated source of truth to sync README claims against.

## What

Doc-only. No code, no tests, no service action. The implementer **does not execute the
checklist** (it needs the operator's real desktop, mic, GPU, tmux, Pi and Neovim). The
implementer **does not call any `voicectl` command** — not even `status` — because the
default assumption is a live operator service (AGENTS.md Rule 2); observing it adds nothing
the operator will not record themselves.

### Success Criteria

- [ ] Section appended at EOF with the exact title prefix `## T10d — operator opt-in checklist and T10 status (P1.M2.T3.S4,`
- [ ] Rows D0–D6 present (D0 = preflight/version capture; D1–D6 = the six L587 checks), each with Status + Evidence cells
- [ ] Every Status is `PENDING (operator run not performed)` unless operator evidence was supplied in the brief/research
- [ ] "Automated evidence status (T10a–c)" block cites S1 by heading and S2/S3 by planned title with an absent-fallback
- [ ] S1's two stale `test_systemd_unit.py` needles are carried forward as OPEN (owner named)
- [ ] Row #14 single line; Status/Evidence cells appended, other cells byte-identical
- [ ] Forbidden-evidence rule written into the section (no G5/G6/`test_idle_and_gpu.sh`/`e2e_virtual_mic.sh`/paste-lab/im-lab as T10d evidence)
- [ ] `git diff --stat` → only `tests/ACCEPTANCE.md`

## All Needed Context

### Context Completeness Check

Passes "No Prior Knowledge": the law (PRD L587/L606), the gate strategy (verification.md),
the file being edited (its row #14 and S1 section), the sibling contracts (S1/S2/S3 PRPs),
and the real command names (README L97-132) are all cited below with exact locations.

### Documentation & References

```yaml
- file: PRD.md
  why: L587 = the T10d check list (the rows); L606 = §7 #14 acceptance law
  pattern: one checklist row per clause of L587, in the same order
  critical: READ-ONLY. "Installed service is used for this opt-in smoke only; no automatic
    restart of the user's service." Never modify PRD.md.
  gotcha: the prompt's selected PRD content truncated at §4.6; read L587/L606 directly.

- file: plan/009_ef3b49b0fc0d/architecture/verification.md
  why: "T10d opt-in" table row + "Bounds and regression procedure"
  pattern: record → pending labels + automated status → don't claim acceptance
  critical: "Don't run the old Rev 4 gates/GPU/desktop labs as acceptance."

- file: tests/ACCEPTANCE.md
  why: THE file edited. Criteria table L29-48 (row #14 at L42); S1 section L293-394 is the
    format precedent (dated H2, prose bounds paragraph, results table, exception list,
    verbatim reproduction commands, pointer to research captures).
  pattern: mirror S1's section structure and its "identity, never counts" honesty style
  gotcha: 394 lines, very long table lines — edit with SHORT unique anchors, never whole rows
    as oldText unless copying them exactly from a fresh read.

- file: plan/009_ef3b49b0fc0d/P1M2T3S1/PRP.md  (+ tests/ACCEPTANCE.md L293-394, its output)
  why: S1's recorded results = the T10a/b + generic status you cite by heading
  pattern: cite "## T10a/b + generic regression gate (P1.M2.T3.S1, 2026-11-28 @ HEAD `8ab3fb3`)"
  critical: cite, do not restate as yours; carry its "Unresolved exception list" forward

- file: plan/009_ef3b49b0fc0d/P1M2T3S2/PRP.md
  why: CONTRACT — appends a T10c section (Pi + stock Pi-Bolt) + edits row #14's T10c clause
  pattern: reference its section by planned title; "if absent at edit time → not yet recorded"
  critical: S2 was "Implementing" at research time — its section may not exist yet; NEVER
    invent its counts. Its gotcha #4 names the remap seam: `app.editor.external` keybinding.

- file: plan/009_ef3b49b0fc0d/P1M2T3S3/PRP.md
  why: CONTRACT — appends a T10c Neovim section + edits row #14 (order-robust vs S2)
  pattern: same absent-fallback rule; Neovim surface = `:VoiceTyping` + `<Plug>VoiceTyping*`
  critical: do not duplicate its per-scenario table; only point at it.

- file: README.md
  why: L97-132 = the real operator surfaces the checklist steps must name
  pattern: `voicectl recover [ID]`; Pi `voice-start/stop/cancel`, `[start]/[stop]/[cancel]`
    border controls, opt-in shortcuts; `/voice-stop` only in an EMPTY draft; Neovim
    `:VoiceTyping` + user-owned mappings (no defaults)
  critical: do NOT edit README (P1.M2.T4.S1 owns it). Do not cite L299+ "Bulk text (retired)".

- file: tests/G1_BASELINE.md
  why: must stay UNTOUCHED (S1 left it untouched; no demonstrated fix exists)
  pattern: none — read-only guard in validation
```

No external/URL research applies: this is an internal evidence ledger; no library API is used.

### Current Codebase tree (relevant slice)

```bash
tests/
├── ACCEPTANCE.md          # 394 lines; criteria table (row #14 L42); S1 T10a/b section L293
├── G1_BASELINE.md         # read-only guard
├── test_idle_and_gpu.sh   # Rev 4 lab — NOT T10d evidence (5–8 min, GPU)
├── e2e_virtual_mic.sh     # Rev 4 lab — NOT T10d evidence (rebinds default source!)
└── G5_TIMING_EVIDENCE.md, G6_*.md   # retired labs — NOT T10d evidence
plan/009_ef3b49b0fc0d/P1M2T3S4/research/t10d_record_inputs.md   # this task's research note
```

### Desired Codebase tree with files to be added and responsibility of file

```bash
tests/ACCEPTANCE.md   # EDIT — (1) row #14 Status/Evidence cells; (2) new T10d section at EOF
plan/009_ef3b49b0fc0d/P1M2T3S4/research/t10d_record_inputs.md   # already written (research)
# nothing else: no source, no tests, no README, no G1_BASELINE, no integrations/
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — THREE CONCURRENT WRITERS on tests/ACCEPTANCE.md (S2, S3, S4) and on row #14.
#   Re-read the file IMMEDIATELY before each edit. Row #14: replace ONLY the Status cell text
#   `**PARTIAL — T10a/b PASS (automated, hermetic); T10c/d pending**` → new Status, and APPEND
#   to the Evidence cell (keep every clause S2/S3 may have added). Section: append at EOF via
#   edit anchored on the file's LAST line (re-read it first) — never insert mid-file.
# CRITICAL #2 — ROW #14 MUST STAY ONE LINE. Markdown tables have no multi-line cells; a stray
#   newline breaks the table render. No `<br>` unless the row already uses it.
# CRITICAL #3 — PENDING IS A VALID RESULT. verification.md: "If no hardware/operator run, mark
#   exact checks pending and status of automated evidence; don't claim acceptance." Never write
#   PASS for a T10d row you did not witness; operator evidence counts only when supplied in the
#   impl brief or a file under plan/009_ef3b49b0fc0d/P1M2T3S4/research/.
# CRITICAL #4 — DO NOT RUN ANYTHING LIVE. No `voicectl` (not even status), no systemctl
#   start/stop/restart, no test_idle_and_gpu.sh, no e2e_virtual_mic.sh, no tmux/Pi/nvim launch.
#   AGENTS.md Rule 1/2 apply to the ONLY commands you run: git + grep + a python table check.
# CRITICAL #5 — DO NOT RE-RUN T10a–c to "refresh" numbers. S1/S2/S3 own those; cite by heading.
#   If S2/S3 sections are absent at edit time write "not yet recorded at this HEAD" — the
#   fallback is honest; inventing results is a release-gate falsification.
# CRITICAL #6 — VERSION/HEAD STAMP: use `git rev-parse --short HEAD` and `date -I` at edit
#   time; do not copy S1's `8ab3fb3` as your own HEAD (repo is at 48e339f+ at research time).
# CRITICAL #7 — zsh aliases python3/pytest: use `.venv/bin/python` full path for the table check.
# CRITICAL #8 — /tmp is RAM: any scratch is a mktemp -d with an EXIT trap; this task needs none.
```

## Implementation Blueprint

### Data models and structure

No code models. The "model" is the ledger row shape (markdown table, one line each):

```text
| ID | Check (PRD L587 clause) | Operator steps | Expected | Status | Evidence |
```

Status vocabulary (closed set — write it in the section):
`PENDING (operator run not performed)` · `PASS (@<HEAD>, <date>, <evidence ref>)` ·
`FAIL (@<HEAD>, <date>, <first failing step + evidence ref>)` · `BLOCKED (<reason>)`.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: STAMP + SAFETY SNAPSHOT (no edits)
  - RUN: cd /home/dustin/projects/voice-typing && git rev-parse --short HEAD && date -I
  - RUN: git status --short | head -20            # record; tasks.json may be M — leave it
  - RUN: systemctl --user is-active voice-typing 2>/dev/null || true   # OBSERVE ONLY, never change
  - RECORD the three values for the section header + row #14; do not act on the service state.

Task 1: RE-READ tests/ACCEPTANCE.md (fresh, right before editing)
  - READ: lines 29-48 (criteria table; locate row `| 14 |`) and the LAST 15 lines (EOF anchor)
  - CHECK: is there already a line starting `## T10d — operator opt-in checklist`? If yes →
    this is a re-run: EDIT that section in place instead of appending a duplicate.
  - CHECK: do `## T10c` sections from S2 (Pi/Pi-Bolt) or S3 (Neovim) exist? Note their EXACT
    headings for the pointer block (fallback per Gotcha #5).

Task 2: EDIT tests/ACCEPTANCE.md — append the T10d section at EOF
  - ANCHOR: the file's current last line (verbatim from Task 1); newText = that line + "\n\n" + section
  - SECTION CONTENT (in this order):
    1. H2 `## T10d — operator opt-in checklist and T10 status (P1.M2.T3.S4, <date> @ HEAD <short>)`
    2. Scope paragraph: opt-in, operator-owned environment only; installed service used, never
       auto-started/restarted by automation; PRD L587 + verification.md cited; the implementer
       did not execute any row; PENDING is the default and legitimate status.
    3. "Forbidden as T10d evidence" line: G5/G6 docs, test_idle_and_gpu.sh, e2e_virtual_mic.sh,
       tools/paste-lab, tools/im-lab, any Rev 4 GPU/desktop lab log.
    4. Status vocabulary (the closed set above).
    5. Preflight row D0: service already running (`timeout 15 .venv/bin/voicectl status` shows
       models_loaded true/false and phase), adapters installed opt-in (`pi -e
       integrations/pi/index.ts`, `require("voice_typing").setup(opts)`), versions captured
       (`pi --version`, `nvim --version | head -1`, `git rev-parse --short HEAD`).
    6. Rows D1–D6 exactly mirroring L587's order (see "Key Details" for steps/expected text).
    7. "Automated evidence status (T10a–c)" block: T10a/b + generic → cite S1 heading with its
       verdict words (T10a GREEN, T10b GREEN, GEN 2 stale doc-pin needles OPEN, daemon = exact
       G1 20-name inventory, zero NEW/GONE); T10c Pi/Pi-Bolt → S2 section (or "not yet recorded
       at this HEAD"); T10c Neovim → S3 section (same fallback). One line: "Counts live in
       those sections; this record does not re-run or re-count them."
    8. "Carried-forward open items": S1's two `test_systemd_unit.py` stale needles (names +
       owner: next task touching installer docs / P1.M2.T4.S1 README sync); every PENDING row.
    9. "What P1.M2.T4.S1 may claim" box: README may state T10a–c automated status exactly as
       the cited sections; README MUST describe T10d as an opt-in operator checklist, PENDING
       until the rows are flipped with evidence; README must not say "T10 passed".
    10. "How to flip a row": operator runs steps → records PASS/FAIL + HEAD/date + evidence
       (journal line, screenshot path, `voicectl recover` output) → edits Status/Evidence cells
       only; then row #14 + README (T4.S1).

Task 3: EDIT tests/ACCEPTANCE.md — row #14 Status + Evidence cells (cell-append)
  - FIND (fresh read): the line beginning `| 14 | **Editor integrations (§4.8.1):**`
  - REPLACE Status cell ONLY: current `**PARTIAL — T10a/b PASS (automated, hermetic); T10c/d pending**`
    → `**PARTIAL — T10a/b PASS (automated, hermetic @ \`8ab3fb3\`); T10c <per S2/S3 sections | not yet recorded>; T10d PENDING — opt-in checklist published (P1.M2.T3.S4)**`
    (if S2/S3 already replaced that cell, APPEND the T10d clause after their text with `; `)
  - APPEND to Evidence cell (before the trailing ` |`): ` T10d: see "## T10d — operator opt-in
    checklist and T10 status (P1.M2.T3.S4, <date> @ HEAD <short>)" — D0–D6, all PENDING.`
  - PRESERVE: the `#`, Criterion text, and every pre-existing Evidence clause byte-for-byte.
  - KEEP the row on ONE line.

Task 4: VERIFY (doc-only gates — see Validation Loop); fix any failure by re-editing the doc
  only. If a gate fails because a sibling's concurrent edit landed mid-task, re-read and
  re-apply Task 3 as a pure cell-append; never revert their text.
```

### Implementation Patterns & Key Details

```markdown
Row texts to write (steps use ONLY names that exist in README L97-132 / the S2-S3 contracts):

D1 Pi mid-draft Stop + Undo
  Steps: In Pi, put the caret MID-draft (text on both sides). `voice-start` (or the `[start]`
  border control / your opt-in shortcut). Dictate a long phrase; while still mid-phrase,
  `voice-stop` (or `[stop]`). Then invoke Pi's editor Undo once.
  Expected: insertion landed at the mid-draft caret (text after it intact); native Stop
  drained the in-flight final as ONE edit; ONE Undo removes exactly that final and nothing
  of the surrounding draft.

D2 External-editor loss during a delayed final
  Steps: `voice-start` in Pi; begin a phrase and, before the commit lands, trigger Pi's
  external-editor action (your own `app.editor.external` keybinding) so Neovim opens. Wait,
  then leave Neovim WITHOUT writing (`:q!`). Run `voicectl recover <id>` using the session id
  from the loss notice.
  Expected: loss warning in Pi (conditional wording, keyed to the session id); NO write in
  Pi and NO write in the Neovim buffer from that session; if a final had been accepted,
  `voicectl recover` prints exactly that unconfirmed text; exit 1 + clipboard untouched if none.

D3 Neovim after unsaved manual edits
  Steps: open a file in Neovim; make manual edits and do NOT save; `:VoiceTyping start`
  (or your `<Plug>VoiceTyping*` mapping) in Insert mode; dictate; `:VoiceTyping stop`.
  Expected: insertion stays in THAT buffer at the caret with one undo step per final; buffer
  still modified (`:h modified`), file mtime unchanged (not auto-saved); no swap/undo file
  outside your normal config.

D4 Close Neovim mid-dictation → late final cannot land in Pi
  Steps: start in Neovim as in D3; dictate; `:q!` while still speaking. Return focus to Pi.
  Expected: nothing appears in Pi's draft from the late final; Pi shows the loss/recover
  notice for that session id; `voicectl recover <id>` holds the unconfirmed words. Then
  EXPLICITLY `voice-start` in Pi — a new session with fresh context; dictate → lands in Pi.

D5 tmux pane isolation
  Steps: dictation armed from Pi in tmux pane A; while speaking switch to pane B (any app);
  keep talking; stop from pane A's controls.
  Expected: pane B's program receives ZERO keystrokes/text (no system-wide fallback); all
  output stayed scoped to pane A's Pi editor.

D6 Warm recorder reuse (Pi ↔ Neovim)
  Steps: with the service already resident, run one full Pi session (D1), then immediately a
  Neovim session (D3). Between them poll `timeout 15 .venv/bin/voicectl status` and after
  both check `journalctl --user -u voice-typing --since "-10min" | grep -iE 'unload|loading|spawn'`.
  Expected: `models_loaded: true` throughout; NO unload/reload/spawn line between the two
  sessions (same resident recorder); the second start was instant (no "Loading…" phase).
```

```markdown
Automated status block — the exact S1 facts you MAY cite (from its section, not re-measured):
  T10a 311/311 GREEN · T10b 167/167 GREEN · GEN 125/127 (2 stale install.sh usage needles in
  tests/test_systemd_unit.py — doc-pin drift, non-blocking, OPEN) · daemon 271/291 = the exact
  G1 20-name inventory, zero NEW / zero GONE / zero skips @ 8ab3fb3.
Do NOT write T10c numbers. Write: "T10c (Pi + stock Pi-Bolt): see <S2 heading> / not yet
recorded at this HEAD" and "T10c (Neovim): see <S3 heading> / not yet recorded at this HEAD".
```

### Integration Points

```yaml
DOCUMENTATION:
  - edit: tests/ACCEPTANCE.md (row #14 cells + new EOF section)   # the only write
  - consume: plan/.../P1M2T3S1 section heading (cite), S2/S3 headings (cite or fallback)
  - producer_for: P1.M2.T4.S1 (README claims box in the section)

CONFIG / DATABASE / ROUTES: none.
```

## Validation Loop

### Level 1: Syntax & Style (Immediate Feedback) — doc equivalents

```bash
cd /home/dustin/projects/voice-typing
# only the deliverable changed (plus research/ + the orchestrator's tasks.json):
git status --short | grep -v '^?? plan/' | grep -v 'tasks.json'
#   → exactly one line: ` M tests/ACCEPTANCE.md`
git diff --stat -- tests/ACCEPTANCE.md            # additions only in the new section + row 14
```

Expected: no `voice_typing/`, `integrations/`, `tests/G1_BASELINE.md`, `tests/test_*` changes.

### Level 2: Structural checks (table integrity + honesty pins)

```bash
.venv/bin/python - <<'PY'
import re,io
t=io.open('tests/ACCEPTANCE.md',encoding='utf-8').read().splitlines()
rows=[l for l in t if l.startswith('| 14 |')]
assert len(rows)==1, f"row #14 must be exactly one line, got {len(rows)}"
cells=[c.strip() for c in rows[0].strip().strip('|').split('|')]
assert len(cells)==4, f"row #14 must have 4 cells, got {len(cells)}"
assert 'T10d PENDING' in cells[2] and 'T10a/b PASS' in cells[2], cells[2]
assert 'P1.M2.T3.S4' in cells[3], "Evidence cell must point at the T10d section"
sec=[i for i,l in enumerate(t) if l.startswith('## T10d — operator opt-in checklist and T10 status (P1.M2.T3.S4')]
assert len(sec)==1, f"exactly one T10d section, got {len(sec)}"
body=t[sec[0]:]
for rid in ('| D0 |','| D1 |','| D2 |','| D3 |','| D4 |','| D5 |','| D6 |'):
    r=[l for l in body if l.startswith(rid)]
    assert len(r)==1, f"{rid} missing/duplicated"
    cs=[c.strip() for c in r[0].strip().strip('|').split('|')]
    assert len(cs)==6, f"{rid} must have 6 cells, got {len(cs)}"
    assert cs[4], f"{rid} Status cell empty"
    if cs[4].startswith(('PASS','FAIL')): assert re.search(r'@[0-9a-f]{7,}',cs[4]), f"{rid} PASS/FAIL lacks @HEAD"
# forbidden-evidence rule + open-items + README-claims box present
s='\n'.join(body)
for needle in ('test_idle_and_gpu.sh','e2e_virtual_mic.sh','test_systemd_unit.py','P1.M2.T4.S1','PENDING (operator run not performed)'):
    assert needle in s, f"section missing: {needle}"
print("T10d record structure OK")
PY
```

Expected: `T10d record structure OK`. Any assertion failure → fix the doc, re-run.

### Level 3: Guard checks (nothing else moved)

```bash
git diff --quiet -- tests/G1_BASELINE.md && echo "G1 untouched OK"
git diff --name-only | grep -E 'voice_typing/|integrations/|README.md|tests/test_' && echo "FORBIDDEN CHANGE" || echo "no forbidden paths OK"
# service state must be whatever Task 0 observed — compare, do NOT change it:
systemctl --user is-active voice-typing 2>/dev/null || true
```

Expected: `G1 untouched OK`, `no forbidden paths OK`, service state identical to Task 0.

### Level 4: Domain-specific validation (honesty audit)

Read the new section once as a stranger and confirm: (1) no `PASS` without `@HEAD` + evidence
ref; (2) T10c never has a number you did not copy from a landed S2/S3 section; (3) the six
L587 clauses map 1:1 to D1–D6 in order; (4) the section says the implementer ran nothing;
(5) the README-claims box forbids "T10 passed". Optional: `timeout 10 git diff --
tests/ACCEPTANCE.md | head -c 20000` piped through `head`, never the whole file into context.

## Final Validation Checklist

### Technical Validation
- [ ] Level 1: only `tests/ACCEPTANCE.md` modified; Level 2 script prints OK; Level 3 guards OK
- [ ] No lint/type tools apply (markdown only; repo rule: pytest-only, and no test is run here)
- [ ] Row #14 is one line, 4 cells, T10d clause present

### Feature Validation
- [ ] D0–D6 rows present with real command names; Status = PENDING unless evidence supplied
- [ ] T10a–c status cited by heading; absent-fallback used where siblings haven't landed
- [ ] S1 open items carried forward with owner
- [ ] Forbidden-evidence rule + README-claims box present

### Code Quality / Documentation Validation
- [ ] Sibling edits preserved byte-for-byte (their T10c clauses intact in row #14)
- [ ] No duplicate T10d section on re-run
- [ ] HEAD/date stamps are this edit's, not S1's

## Anti-Patterns to Avoid

- ❌ Running `voicectl`, `systemctl start/stop/restart`, tmux, Pi, nvim, or any lab script "to check"
- ❌ Writing `PASS` for a T10d row, or any T10c number, without a cited landed source
- ❌ Citing G5/G6/`test_idle_and_gpu.sh`/`e2e_virtual_mic.sh` output as T10d evidence
- ❌ Rewriting row #14 wholesale (destroys S2/S3's concurrent T10c clauses) or breaking it into multiple lines
- ❌ Editing README.md, PRD.md, G1_BASELINE.md, tasks.json, or any source/test file
- ❌ Inserting the section mid-file (e.g., before "Reproduction commands") instead of EOF
- ❌ Re-running the T10a/b/GEN/daemon suites to "refresh" numbers owned by S1

**Confidence Score**: 9/10 — doc-only, every input located with line numbers, sibling
contracts explicit; the single residual risk is the concurrent-writer race on row #14,
which the re-read + cell-append + Level-2 one-line assertion is designed to catch.

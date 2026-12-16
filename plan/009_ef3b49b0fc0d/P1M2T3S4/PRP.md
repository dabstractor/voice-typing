# PRP — P1.M2.T3.S4: Publish the opt-in T10d checklist and results status

## Goal

**Feature Goal**: `tests/ACCEPTANCE.md` carries an explicit, honest T10d record: a dated,
operator-runnable checklist for every PRD §6 T10d check (PRD.md L608), each row marked
`PENDING (operator run not performed)` unless operator evidence was explicitly supplied,
plus a pointer block stating the status of the automated T10a–c evidence — and criteria
row #14 reflects all four gates truthfully.

**Deliverable** (1 doc edit; nothing else):
1. `tests/ACCEPTANCE.md` — EDIT (Mode A):
   - a new section `## T10d — operator opt-in checklist and T10 status (P1.M2.T3.S4, <date> @ HEAD <short>)` **appended at end of file**;
   - row #14's **Status** and **Evidence** cells updated (cell-append only; see Gotcha #1).

**Success Definition**:
- (a) Every PRD.md L608 T10d check is a checklist row with ID, steps using the real command
  names, expected result, a Status cell, and an Evidence cell; no row is `PASS`/`FAIL`
  without a cited operator evidence source.
- (b) The section states the T10a–c automated status **by reference** to the S1 section
  (and S2/S3 sections if landed), carries S1's exception list forward in its current state (RESOLVED/OPEN mirrored word-for-word from the landed section), and never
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
- [ ] Rows D0–D6 present (D0 = preflight/version capture; D1–D6 = the six PRD.md L608 checks), each with Status + Evidence cells
- [ ] Every Status is `PENDING (operator run not performed)` unless operator evidence was supplied in the brief/research
- [ ] "Automated evidence status (T10a–c)" block cites S1 by heading and S2/S3 by planned title with an absent-fallback
- [ ] S1's `test_systemd_unit.py` needles are carried forward in S1's CURRENT state (re-read its exception list at edit time — RESOLVED today, closure 1473/1473 @ HEAD `3e5766d`; GEN row 125/127 cited as the historical count @ `8ab3fb3`; owner named only for an item still OPEN)
- [ ] Row #14 single line; Status/Evidence cells appended, other cells byte-identical
- [ ] Forbidden-evidence rule written into the section (no G5/G6/`test_idle_and_gpu.sh`/`e2e_virtual_mic.sh`/paste-lab/im-lab as T10d evidence)
- [ ] `git diff --stat` → only `tests/ACCEPTANCE.md`

## All Needed Context

### Context Completeness Check

Passes "No Prior Knowledge": the law (PRD.md L608/L633), the gate strategy (verification.md),
the file being edited (its row #14 and the S1/S2 sections), the sibling contracts (S1/S2/S3
PRPs), and the real command names (README L97-153) are all cited below with exact locations.

### Documentation & References

```yaml
- file: PRD.md
  why: L608 = the T10d check list (the rows); L633 = §7 #14 acceptance law (674-line file)
  pattern: one checklist row per clause of L608, in the same order (D1–D6)
  critical: READ-ONLY. "Installed service is used for this opt-in smoke only; no automatic
    restart of the user's service." Never modify PRD.md.
  gotcha: the prompt's selected PRD content truncated at §4.6; read L608/L633 directly (L587
    is blank, L606 is T10b — do not use those). If PRD.md shifts upstream, locate by text:
    `grep -n 'T10d — end-to-end smoke' PRD.md` and `grep -n '^14\. \*\*Editor integrations' PRD.md`.

- file: plan/009_ef3b49b0fc0d/architecture/verification.md
  why: "T10d opt-in" table row + "Bounds and regression procedure"
  pattern: record → pending labels + automated status → don't claim acceptance
  critical: "Don't run the old Rev 4 gates/GPU/desktop labs as acceptance."

- file: tests/ACCEPTANCE.md
  why: THE file edited. Criteria table (row #14 = L47 at amendment time — it SHIFTS as
    siblings edit; always locate with `grep -n '^| 14 |'`); S1 section L293-394 is the
    format precedent (dated H2, prose bounds paragraph, results table, exception list,
    verbatim reproduction commands, pointer to research captures); S2's landed T10c section
    starts at L396.
  pattern: mirror S1's section structure and its "identity, never counts" honesty style
  gotcha: 468 lines at amendment time and GROWING (S3 may land), very long table lines — edit
    with SHORT unique anchors, never whole rows as oldText unless copying them exactly from a
    fresh read made in the same minute as the edit.

- file: plan/009_ef3b49b0fc0d/P1M2T3S1/PRP.md  (+ tests/ACCEPTANCE.md L293-394, its output)
  why: S1's recorded results = the T10a/b + generic status you cite by heading
  pattern: cite "## T10a/b + generic regression gate (P1.M2.T3.S1, 2026-11-28 @ HEAD `8ab3fb3`)"
  critical: cite, do not restate as yours; carry its exception list (heading today:
    "### Exception record — both historical reds RESOLVED")
    forward in its CURRENT state — re-read it at edit time (items 1–2 are RESOLVED today,
    closure 2/2 PASS, 1473/1473 @ HEAD `3e5766d`; only its GEN results-table row 125/127 stays
    the historical count @ `8ab3fb3`).

- file: plan/009_ef3b49b0fc0d/P1M2T3S2/PRP.md
  why: CONTRACT — LANDED: section `## T10c — Pi + stock Pi-Bolt (P1.M2.T3.S2, 2026-11-28 @
    HEAD \`48e339f\`)` at tests/ACCEPTANCE.md L396, and row #14's Status cell now carries its
    T10c clause. Its gotcha #4 names the remap seam: `app.editor.external` keybinding.
  pattern: cite that heading BY NAME in the T10a–c status block; copy its verdict words only
    from the landed section (re-read it), never from S2's PRP or from memory.
  critical: its T10c clause in row #14 is byte-for-byte off-limits to this task.

- file: plan/009_ef3b49b0fc0d/P1M2T3S3/PRP.md
  why: CONTRACT — appends a T10c Neovim section + edits row #14 (order-robust vs S2)
  pattern: NOT landed at amendment time and its PRP fixes no exact title — locate with
    `grep -n '^## T10c.*Neovim' tests/ACCEPTANCE.md`; cite the heading if present, else write
    "not yet recorded at this HEAD" (the ONLY remaining fallback). Neovim surface =
    `:VoiceTyping` + `<Plug>VoiceTyping*`
  critical: do not duplicate its per-scenario table; only point at it.

- file: README.md
  why: L97-153 = the real operator surfaces the checklist steps must name
  pattern: `voicectl recover [ID]` (L97; recovery-vs-copy notes L123/L133); Pi
    `voice-start/stop/cancel`, `[start]/[stop]/[cancel]` border controls, opt-in shortcuts,
    `/voice-stop` only in an EMPTY draft (L143-146); Neovim `:VoiceTyping` (L153).
    `<Plug>VoiceTyping*` and `app.editor.external` appear ONLY in the S3/S2 PRPs — phrase them
    as "your own opt-in mapping / keybinding", never as README text.
  critical: do NOT edit README (P1.M2.T4.S1 owns it). Do not cite L299+ "Bulk text (retired)".

- file: tests/G1_BASELINE.md
  why: must stay UNTOUCHED (S1 left it untouched; no demonstrated fix exists)
  pattern: none — read-only guard in validation
```

No external/URL research applies: this is an internal evidence ledger; no library API is used.

### Current Codebase tree (relevant slice)

```bash
tests/
├── ACCEPTANCE.md          # 468+ lines; row #14 (L47, shifts); S1 T10a/b L293; S2 T10c L396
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
#   Re-read the file IMMEDIATELY before each edit. Row #14's Status cell NOW reads
#   `**PARTIAL — T10a/b PASS (automated, hermetic); T10c PASS for Pi + stock Pi-Bolt (P1.M2.T3.S2, isolated PTYs); T10c Neovim pending (S3); T10d pending (S4)**`
#   (the old `T10c/d pending` cell no longer exists). Replace ONLY the clause `T10d pending (S4)`
#   with the new T10d clause — S2's/S3's T10c text stays byte-for-byte — then APPEND to the
#   Evidence cell. Section: append at EOF via edit anchored on the file's LAST line (re-read it
#   first) — never insert mid-file.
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
#   S2's section has LANDED (cite it by name); only S3's may be absent — then write "not yet
#   recorded at this HEAD" — the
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
| ID | Check (PRD.md L608 clause) | Operator steps | Expected | Status | Evidence |
```

Status vocabulary (closed set — write it in the section):
`PENDING (operator run not performed)` · `PASS (@<HEAD>, <date>, <evidence ref>)` ·
`FAIL (@<HEAD>, <date>, <first failing step + evidence ref>)` · `BLOCKED (<reason>)`.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: STAMP + SAFETY SNAPSHOT (no edits)
  - RUN: cd /home/dustin/projects/voice-typing && git rev-parse --short HEAD && date -I
  - RUN: git status --short | head -20            # record; this IS the Level 1 BASELINE — tracked plan/ edits (tasks.json, prd_index.txt, other PRPs) may be M: leave them
  - RUN: systemctl --user is-active voice-typing 2>/dev/null || true   # OBSERVE ONLY, never change
  - RECORD the three values for the section header + row #14; do not act on the service state.

Task 1: RE-READ tests/ACCEPTANCE.md (fresh, right before editing)
  - READ: lines 29-48 (criteria table; locate row `| 14 |`) and the LAST 15 lines (EOF anchor)
  - CHECK: is there already a line starting `## T10d — operator opt-in checklist`? If yes →
    this is a re-run: EDIT that section in place instead of appending a duplicate.
  - CHECK: `grep -n '^## T10c' tests/ACCEPTANCE.md` — S2's Pi + stock Pi-Bolt section (L396 at
    amendment time) MUST be there: copy its exact heading. A `…Neovim…P1.M2.T3.S3` section may
    or may not have landed (S3 is Ready/Implementing): copy its heading if present, else plan
    the "not yet recorded at this HEAD" fallback (Gotcha #5).

Task 2: EDIT tests/ACCEPTANCE.md — append the T10d section at EOF
  - ANCHOR: the file's current last line (verbatim from Task 1); newText = that line + "\n\n" + section
  - SECTION CONTENT (in this order):
    1. H2 `## T10d — operator opt-in checklist and T10 status (P1.M2.T3.S4, <date> @ HEAD <short>)`
    2. Scope paragraph: opt-in, operator-owned environment only; installed service used, never
       auto-started/restarted by automation; PRD L608 + verification.md cited; the implementer
       did not execute any row; PENDING is the default and legitimate status.
    3. "Forbidden as T10d evidence" line: G5/G6 docs, test_idle_and_gpu.sh, e2e_virtual_mic.sh,
       tools/paste-lab, tools/im-lab, any Rev 4 GPU/desktop lab log.
    4. Status vocabulary (the closed set above).
    5. Preflight row D0: service already running (`timeout 15 .venv/bin/voicectl status` shows
       models_loaded true/false and phase), adapters installed opt-in (`pi -e
       integrations/pi/index.ts`, `require("voice_typing").setup(opts)`), versions captured
       (`pi --version`, first line of `nvim --version`, `git rev-parse --short HEAD`). NO `|`
       INSIDE ANY TABLE CELL — a pipe splits the row; put exact piped commands in a fenced
       ```bash block AFTER the table (see "Key Details" → "Exact piped commands").
    6. Rows D1–D6 exactly mirroring PRD L608's order (see "Key Details" for steps/expected text).
    7. "Automated evidence status (T10a–c)" block: T10a/b + generic → cite the S1 heading
       `## T10a/b + generic regression gate (P1.M2.T3.S1, 2026-11-28 @ HEAD \`8ab3fb3\`)` with
       its verdict words (T10a GREEN, T10b GREEN, GEN 125/127 @ `8ab3fb3` with both needles RESOLVED per its closure note, daemon =
       exact G1 20-name inventory, zero NEW/GONE); T10c Pi/Pi-Bolt → cite the LANDED S2 heading
       `## T10c — Pi + stock Pi-Bolt (P1.M2.T3.S2, 2026-11-28 @ HEAD \`48e339f\`)` by name
       (verdict words copied only from that section); T10c Neovim → cite S3's heading if a
       `## T10c…Neovim…P1.M2.T3.S3` section exists, else "not yet recorded at this HEAD". One
       line: "Counts live in those sections; this record does not re-run or re-count them."
    8. "Carried-forward items — S1 exception list in its CURRENT state": re-read S1's
       exception-list heading (today `### Exception record — both historical reds RESOLVED
       (updated 2026-11-28 @ \`3e5766d\`)`, formerly "Unresolved exception list") AT EDIT TIME and mirror
       its state word-for-word — today items 1–2
       (`test_install_sh_usage_is_generic_and_names_out_of_band_stop`,
       `test_install_sh_documents_cli_without_desktop_bindings`) are **RESOLVED** (closure note:
       needles now include `recover`; 2/2 PASS; full hermetic suite 1473/1473 @ HEAD `3e5766d`),
       while S1's GEN results-table row 125/127 remains the HISTORICAL count @ `8ab3fb3`. Write
       both facts exactly that way; name an owner ONLY for an item still OPEN at edit time
       (none expected). Then list: every PENDING D-row.
    9. "What P1.M2.T4.S1 may claim" box: README may state T10a–c automated status exactly as
       the cited sections; README MUST describe T10d as an opt-in operator checklist, PENDING
       until the rows are flipped with evidence; README must not say "T10 passed".
    10. "How to flip a row": operator runs steps → records PASS/FAIL + HEAD/date + evidence
       (journal line, screenshot path, `voicectl recover` output) → edits Status/Evidence cells
       only; then row #14 + README (T4.S1).

Task 3: EDIT tests/ACCEPTANCE.md — row #14 Status (clause-replace) + Evidence (cell-append)
  - FIND (fresh read): `grep -n '^| 14 |' tests/ACCEPTANCE.md` (L47 at amendment time; SHIFTS)
  - Status cell = the `**…**` span of that line. CLAUSE-REPLACE, never whole-cell: substitute
    ONLY the clause matching `T10d pending[^;*]*` (today `T10d pending (S4)`) with
    `T10d PENDING — opt-in checklist published (P1.M2.T3.S4)`; keep every other clause
    byte-for-byte — S2's `T10c PASS for Pi + stock Pi-Bolt (P1.M2.T3.S2, isolated PTYs)` and
    whatever S3 wrote for Neovim. Resulting cell today:
    `**PARTIAL — T10a/b PASS (automated, hermetic); T10c PASS for Pi + stock Pi-Bolt (P1.M2.T3.S2, isolated PTYs); T10c Neovim <S3's text>; T10d PENDING — opt-in checklist published (P1.M2.T3.S4)**`
    The cell must NOT end up with both `T10d pending (S4)` and the new clause (Level 2 asserts).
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
Row texts to write (steps use ONLY names that exist in README L97-153 / the S2-S3 contracts;
NO `|` in any cell — pipes below are spelled out in prose, exact commands follow the rows):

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
  Neovim session (D3). Between them poll `timeout 15 .venv/bin/voicectl status`; after
  both, filter the last 10 min of `journalctl --user -u voice-typing` for unload / loading /
  spawn lines (exact command in "Exact piped commands" below).
  Expected: `models_loaded: true` throughout; NO unload/reload/spawn line between the two
  sessions (same resident recorder); the second start was instant (no "Loading…" phase).

Exact piped commands (D0 / D6) — place in ONE fenced ```bash block AFTER the checklist table,
never inside a cell (a raw `|` splits the row; `\|` renders but defeats naive tooling):

  nvim --version | head -1
  journalctl --user -u voice-typing --since "-10min" | grep -iE 'unload|loading|spawn'
  timeout 15 .venv/bin/voicectl status          # phase + models_loaded; the ONLY voicectl call
```

```markdown
Automated status block — the exact S1 facts you MAY cite (from its section, not re-measured):
  T10a 311/311 GREEN · T10b 167/167 GREEN · GEN 125/127 @ 8ab3fb3 (historical count; both
  install.sh-usage needles in tests/test_systemd_unit.py RESOLVED — closure 2/2 PASS,
  1473/1473 @ HEAD 3e5766d; mirror the landed exception list's state word at edit time) ·
  daemon 271/291 = the exact G1 20-name inventory, zero NEW / zero GONE / zero skips @ 8ab3fb3.
T10c (Pi + stock Pi-Bolt): cite the LANDED heading `## T10c — Pi + stock Pi-Bolt (P1.M2.T3.S2,
2026-11-28 @ HEAD \`48e339f\`)` by name; its verdict words may be copied ONLY from that section.
T10c (Neovim): cite S3's heading if landed, else "not yet recorded at this HEAD" — the one
remaining fallback. Never write a T10c number from memory or from a sibling's PRP.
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
# only the deliverable changed: drop EVERY plan/ entry regardless of status (the orchestrator
# edits TRACKED plan/ files — tasks.json, prd_index.txt, other PRPs — which you must not touch):
git status --short | grep -vE '^.. plan/009_ef3b49b0fc0d/'
#   → the Task 0 snapshot + exactly ONE new line: ` M tests/ACCEPTANCE.md`
#     (any other new line = a forbidden path changed → revert it, it is not yours)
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
split=lambda row:[c.strip() for c in re.split(r'(?<!\\)\|', row.strip().strip('|'))]  # backslash-aware: `\|` in a cell is NOT a delimiter
cells=split(rows[0])
assert len(cells)==4, f"row #14 must have 4 cells, got {len(cells)}"
assert 'T10d PENDING' in cells[2] and 'T10a/b PASS' in cells[2], cells[2]
assert 'T10d pending (S4)' not in cells[2] and 'T10d pending' not in cells[2], f"stale T10d clause still in row #14: {cells[2]}"
assert 'T10c PASS for Pi + stock Pi-Bolt (P1.M2.T3.S2, isolated PTYs)' in cells[2], "S2's T10c clause was altered or dropped"
assert cells[2].startswith('**PARTIAL') and cells[2].endswith('**') and cells[2].count('**')==2, f"row #14 Status cell lost its bold wrapping: {cells[2]}"
assert 'P1.M2.T3.S4' in cells[3], "Evidence cell must point at the T10d section"
sec=[i for i,l in enumerate(t) if l.startswith('## T10d — operator opt-in checklist and T10 status (P1.M2.T3.S4')]
assert len(sec)==1, f"exactly one T10d section, got {len(sec)}"
body=t[sec[0]:]
for rid in ('| D0 |','| D1 |','| D2 |','| D3 |','| D4 |','| D5 |','| D6 |'):
    r=[l for l in body if l.startswith(rid)]
    assert len(r)==1, f"{rid} missing/duplicated"
    cs=split(r[0])
    assert len(cs)==6, f"{rid} must have 6 cells, got {len(cs)}"
    assert cs[4], f"{rid} Status cell empty"
    if cs[4].startswith(('PASS','FAIL')): assert re.search(r'@[0-9a-f]{7,}',cs[4]), f"{rid} PASS/FAIL lacks @HEAD"
# forbidden-evidence rule + open-items + README-claims box present
s='\n'.join(body)
for needle in ('test_idle_and_gpu.sh','e2e_virtual_mic.sh','P1.M2.T4.S1','PENDING (operator run not performed)'):
    assert needle in s, f"section missing: {needle}"
# S1 needle-state consistency: the T10d section must carry the SAME state word (RESOLVED|OPEN)
# as items 1-2 of S1's '### Unresolved exception list' in THIS file at check time — never a
# bare substring check (which passes for either state).
txt='\n'.join(t)
s1=re.search(r'(?m)^## T10a/b \+ generic regression gate \(P1\.M2\.T3\.S1.*?(?=\n## |\Z)', txt, re.S)   # (?m)^ = a REAL heading line; row #14's Evidence cell quotes this title too
assert s1, "S1 section not found"
ex=re.search(r'(?m)^###[^\n]*[Ee]xception[^\n]*\n(.*?)(?=\n### |\Z)', s1.group(0), re.S)
assert ex, "S1 exception-list heading not found (today: '### Exception record — both historical reds RESOLVED')"
states=sorted(set(re.findall(r'(?m)^\s*\d+\.\s+(RESOLVED|OPEN)\b', ex.group(1))))
assert states, "no 'N. RESOLVED|OPEN' item states in S1's exception list"
mine=[l for l in body if 'test_systemd_unit' in l]
assert mine, "T10d section lacks the test_systemd_unit.py needle sentence"
mj='\n'.join(mine)
for st in states:
    assert re.search(r'\b'+st+r'\b', mj), f"needle sentence must mirror S1's current item state '{st}': {mj[:160]}"
if len(states)==1:
    other='OPEN' if states[0]=='RESOLVED' else 'RESOLVED'
    assert not re.search(r'\b'+other+r'\b', mj), f"needle sentence contradicts S1's state '{states[0]}' (found '{other}'): {mj[:160]}"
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
ref; (2) T10c never has a number you did not copy from a landed S2/S3 section, and the S1
needle sentence carries S1's CURRENT state word (re-read, never assumed); (3) the six
L608 clauses map 1:1 to D1–D6 in order; (4) the section says the implementer ran nothing;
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
- [ ] S1 exception list carried forward in its current state (RESOLVED/OPEN per the landed section); Level 2 asserts the state word matches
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

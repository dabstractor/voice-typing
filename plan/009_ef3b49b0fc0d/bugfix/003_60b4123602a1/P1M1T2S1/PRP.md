# PRP — P1.M1.T2.S1: Rewrite `tmux_text_before_caret`: physical rows + cell-column cut

## Goal

**Feature Goal**: Fix BUG-002 in `voice_typing/focus.py::tmux_text_before_caret`. Today it runs `tmux capture-pane -p -J` (joins wrapped lines) and then indexes the JOINED rows with the PHYSICAL `#{cursor_y}` and slices the caret row by CODEPOINT with the cell column `#{cursor_x}`. Any wrapped line above the caret shifts the cut so the seed includes whole rows at/below the caret — **text AFTER the caret leaks into the Whisper `initial_prompt`** (PRD §4.8.1 A forbids reading text after the caret) — and each wide char (CJK/emoji) before the caret shifts the cut by one codepoint. Rewrite: capture PHYSICAL rows (drop `-J`), cut the caret row by DISPLAY CELLS (East-Asian W/F = 2, combining marks + `Cf` = 0, tab → next multiple of 8, else 1; a wide char straddling the caret column is included), never return text after the caret, keep the newest-suffix `max_bytes` behavior. The public signature is unchanged for the daemon's opt-in probe (daemon.py:1244) and for P1.M1.T2.S2's private-tmux proof.

**Deliverable** (two files):
1. `voice_typing/focus.py` — rewritten `tmux_text_before_caret(front, *, max_bytes=SEED_MAX_BYTES) -> str` + a new pure helper `_cells_prefix(row: str, cursor_x: int) -> str` (cell-column cut); `import unicodedata`; docstring update (Mode A: physical rows + cell cut, never after the caret).
2. `tests/test_focus.py` — update the capture-argv expectation (`-J` gone), keep the three existing seed tests green with their exact outputs, add: a wrapped-line case with the caret on the last row (ghost text after the caret excluded), a CJK/emoji row with `cursor_x` past a wide char (and one straddling the caret column), a tab case, and an argv assertion that `-J` is never passed. Monkeypatch `focus._run` only — no real tmux.

**Success Definition**:
- (a) `_run` is called with exactly `["tmux", "capture-pane", "-p", "-t", front.pane_id]` (no `-J`).
- (b) Head rows are the PHYSICAL `rows[:cursor_y]`, rstripped; the caret row is cut by display cells so the result never contains any character whose starting column is ≥ `cursor_x` (a wide char that STARTS before `cursor_x` but ends at/after it is included).
- (c) `cursor_y >= len(rows)` → `""`; `_run` failure (`None`/`""`) → `""` (unchanged).
- (d) Trailing blank rows are dropped; the whole text is `.strip()`ped; newest-suffix `max_bytes` on a UTF-8 boundary preserved (existing `tail_bytes`, `é`×10/max 7 → `é`×3 still passes).
- (e) Existing tests `test_capture_pane_is_cut_at_the_caret`, `..._off_screen_cursor_or_failure_is_empty`, `..._keeps_the_newest_bytes_on_a_utf8_boundary` pass UNCHANGED in their assertions; the new cases pass.
- (f) `timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q` → all green (bash timeout 180); `git diff --name-only` == the two files. `daemon.py` untouched (the :1244 caller needs no change — same signature).

## User Persona

**Target User**: The opt-in `backend="auto"` + `tmux_pane_seed=true` user whose first utterance is seeded from the focused tmux pane; and P1.M1.T2.S2 (private-tmux proof) which needs a correct pure cut to validate against a real server.

**Use Case**: A shell pane shows a wrapped long line above the prompt and a zsh autosuggestion ghost after the caret. Pre-fix the seed includes whole rows below the caret and the ghost text; post-fix it is exactly the visible text before the caret, cell-accurate through CJK/emoji and tabs.

**Pain Points**: BUG-002 — text after the caret feeding the decoder (hallucinated "context" the user never typed), and a one-codepoint-per-wide-char shift.

## Why

- **PRD §4.8.1 A**: "Do not read … text after the caret … for the seed." The joined-row misindex violates it directly.
- **Architecture Decision 2** (focus_router.md L48-51) prescribes exactly this: "capture PHYSICAL rows (`tmux capture-pane -p -t <pane>`, no `-J`) so `#{cursor_y}` addresses the caret's row, and cut the caret row by CELL columns (display width via `unicodedata`: East-Asian W/F = 2, combining marks and format chars (Cf) = 0, tab = to the next multiple of 8; a wide char straddling the caret column is included). Never include text after the caret."
- **Why `#{cursor_x}` is a cell column**: tmux reports cursor position in screen cells; a CJK char occupies 2 cells. Slicing `row[:cursor_x]` by codepoint therefore returns one extra codepoint per wide char before the caret (and the joined-row bug is on top of that). Cells are the only correct unit.
- **Scope discipline**: S1 = the pure cut. S2 = the private-tmux-server proof. T1.S1/S2 (parallel/complete) own the `tmux_pane_seed` gate + legacy backend mapping; T3 owns ambiguity refusal. No `resolve()`/`focused_tmux()` changes here.

## What

Replace the body of `tmux_text_before_caret` and add a pure cell-cut helper. No signature change; no daemon edit.

### The contract (exact)

```python
def _cells_prefix(row: str, cursor_x: int) -> str:
    """The prefix of `row` occupying display cells [0, cursor_x)."""
    out = []; col = 0
    for ch in row:
        w = _cell_width(ch, col)          # 2 for EAW W/F; 0 for combining (Mn/Me) and Cf;
        if w == 0 and out:                # a 0-width mark BELONGS to the char already emitted:
            out.append(ch)                # attach it, never split the cluster, never let it
            continue                       # trigger the caret break (CRITICAL #2)
        if col >= cursor_x:               # nothing that STARTS at/after the caret column
            break
        out.append(ch)                    # a wide char straddling cursor_x is included
        col += w
    return "".join(out)

def tmux_text_before_caret(front, *, max_bytes=SEED_MAX_BYTES) -> str:
    out = _run(["tmux", "capture-pane", "-p", "-t", front.pane_id], timeout=_TIMEOUT_TMUX_S)
    if not out: return ""
    rows = out.split("\n")
    if front.cursor_y >= len(rows): return ""
    kept = [r.rstrip() for r in rows[:front.cursor_y]]
    kept.append(_cells_prefix(rows[front.cursor_y], front.cursor_x).rstrip())
    while kept and not kept[-1]: kept.pop()
    return tail_bytes("\n".join(kept).strip(), max_bytes)
```

`_cell_width(ch, col)`: `unicodedata.combining(ch) > 0 or unicodedata.category(ch) in ("Mn","Me","Cf")` → 0; `ch == "\t"` → `8 - (col % 8)` (to the next multiple of 8; 8 if already aligned); `unicodedata.east_asian_width(ch) in ("W","F")` → 2; else 1.

### Success Criteria

- [ ] argv has no `-J`; existing 3 seed tests pass with unchanged expected strings.
- [ ] Wrapped line above the caret + caret on the last row: head rows are exactly the physical rows; ghost text after the caret on the caret row is excluded; nothing below the caret appears. Fixture is FOUR explicit physical rows (wrapped continuation is its own row), `cursor_y=3, cursor_x=9` → the result ends with `$ W_CARET` and contains no `ghost`.
- [ ] CJK row: `"日本語abc"` with `cursor_x=6` (日本 = 4 cells + 語 straddles cols 4-5 → included) → `"日本語"`; `cursor_x=4` → `"日本"`; `cursor_x=5` → `"日本語"` (straddling included, `col(4) < 5`).
- [ ] Emoji (EAW W, e.g. `"🐍 x"`) and a combining mark / ZWJ sequence are handled by width (0-width marks attach to the preceding base; never split a base from its marks when the base is included).
- [ ] Tab: `"a\tb"` → tab width 8-1=7 → `_cells_prefix("a\tb", 8) == "a\t"` and `_cells_prefix("a\tb", 1) == "a"` (assert on the HELPER); through the PUBLIC function the caret row is rstripped, so `x=8 → "a"` and `x=9 → "a\tb"`.
- [ ] `cursor_y >= len(rows)` → `""`; `_run → None` → `""`; `max_bytes` newest-suffix on UTF-8 boundary (existing test).
- [ ] Only `focus.py` + `tests/test_focus.py` change; `tests/test_focus.py` fully green.

## All Needed Context

### Context Completeness Check

_Pass._ The current function + `tail_bytes` + `_run` are read verbatim; `TmuxFront` fields (cursor_x/cursor_y are PHYSICAL cells from `#{cursor_x}/#{cursor_y}` via `_TMUX_CLIENT_FMT`), the test fakes (`front_at`, `_run` monkeypatch style), the daemon caller (:1244, same signature), and Decision 2's exact width rule are all verified. Pure unit tests with a faked `_run`.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/focus_router.md
  why: Decision 2 (L48-51) — the exact fix: physical rows (no -J), cell-column cut via unicodedata
       (EAW W/F=2, Mn/Me/Cf=0, tab→next multiple of 8, straddling wide char included), never text
       after the caret; tests fake _run or pin a private server — never the user's tmux.
  critical: "Never include text after the caret; never let a test reach the real tmux server."

- file: voice_typing/focus.py
  why: _run @50-62 (returns stdout or None on ANY failure; `env=` kwarg exists); TmuxFront @132-142
        (frozen; cursor_x/cursor_y ints); tmux_text_before_caret @174-187 (the bug: '-J' in argv,
        rows[:cursor_y] + rows[cursor_y][:cursor_x] codepoint slice); tail_bytes @190-195 (newest
        suffix on a UTF-8 boundary — KEEP as-is). Imports @28-35 — NO unicodedata yet (add it).
  pattern: "Keep the existing structure (out -> rows -> kept list -> strip trailing blanks -> strip
            -> tail_bytes); only the argv, the caret-row cut, and the docstring change."
  gotcha: "`-J` also joins wrapped lines into one long row, so `rows` from `-J` output can have
            FEWER rows than the screen — cursor_y then indexes the wrong row. Dropping -J makes
            `len(rows)` == pane height and cursor_y exact."

- file: tests/test_focus.py
  why: front_at(x,y) @78-79 helper; the three seed tests @57-76 (exact expected strings — KEEP);
        `_run` monkeypatch style `lambda cmd, **kw: text`. Add an argv-recording fake for the
        no-`-J` assertion (e.g. record `cmd` then return text).
  pattern: "Reuse front_at; new tests follow the same one-liner monkeypatch style."

- file: voice_typing/daemon.py
  why: `_tmux_seed_probe` @1234-1246 calls `focus.tmux_text_before_caret(front)` (default
        max_bytes) — signature unchanged, so NO daemon edit. Gated by T1.S2's tmux_pane_seed key.
  critical: "Do not touch daemon.py; S2 proves the cut against a private tmux server afterwards."
```

### Current / Desired tree

```bash
voice_typing/focus.py       # ← EDIT: +import unicodedata; +_cell_width, +_cells_prefix; rewrite
                            #   tmux_text_before_caret (no -J; cell cut). tail_bytes/_run unchanged.
tests/test_focus.py         # ← EDIT: argv assertion (no -J); keep 3 seed tests; +wrapped/ghost,
                            #   CJK (incl. straddle), emoji/combining, tab cases.
# daemon.py — untouched. README wording — P1.M1.T6.S1.
```

### Known Gotchas

```python
# CRITICAL #1 — THE LOOP ORDER: check `col >= cursor_x` BEFORE appending, then append, then
# advance by the char's width. That is what includes a wide char that STARTS before cursor_x but
# ends at/after it (straddle) while excluding anything that starts at/after the caret.

# CRITICAL #2 — ZERO-WIDTH CHARS MUST ATTACH, NOT BREAK. A combining mark or ZWJ (Cf) after a base
# char has width 0; it must be appended whenever its base was appended. With the loop order above
# this happens naturally ONLY if zero-width chars never trigger the break on their own: a 0-width
# char at col == cursor_x would break (col >= cursor_x) — but a 0-width char can never legitimately
# start the caret column in tmux's model (the cursor sits on a cell). To be safe, treat a 0-width
# char as "append if out is non-empty" (it belongs to the previous char) — never let it widen or
# split a cluster. Test: "e\u0301" (e + combining acute) with cursor_x=1 -> "e\u0301".

# CRITICAL #3 — TAB WIDTH IS COLUMN-DEPENDENT. `8 - (col % 8)` (if 0 -> 8). A tab at col 7 is width 1;
# at col 0 is width 8. Pass the CURRENT col into the width function.

# CRITICAL #4 — KEEP tail_bytes AS-IS. The existing `é`×10 / max_bytes=7 → `é`×3 test pins the newest-
# suffix-on-UTF-8-boundary behavior. Do not reimplement it in cells.

# CRITICAL #5 — EXISTING EXPECTED STRINGS MUST NOT CHANGE. `test_capture_pane_is_cut_at_the_caret`
# expects "earlier output line\n$ echo done\n$ git com" for row "$ git comm" @ col 9 — with the new
# cell cut, "$ git co" = 9 cells ("$ git com"m has 'm' at col 9 → excluded) — wait: "$ git com" is
# 9 chars = 9 cells, so prefix = "$ git com". The existing assertion is correct under BOTH schemes
# (ASCII); it must still pass. Run it — do not "update" it.

# GOTCHA #6 — FULL PATHS + timeouts (AGENTS.md): `timeout 120 .venv/bin/python -m pytest
# tests/test_focus.py -q` with bash-tool timeout 180. No real tmux (fake _run). No ruff/mypy.
```

## Implementation Blueprint

### Data models and structure

No new dataclasses. One pure helper pair (`_cell_width`, `_cells_prefix`) + the rewritten function. `TmuxFront` unchanged.

### Tasks

```yaml
Task 1: EDIT voice_typing/focus.py — add `import unicodedata` (alphabetical, after subprocess/time
  imports); add `_cell_width(ch: str, col: int) -> int` and `_cells_prefix(row: str, cursor_x: int)
  -> str` just ABOVE tmux_text_before_caret, with the CRITICAL #1/#2/#3 rules in the docstring.
Task 2: EDIT voice_typing/focus.py — rewrite tmux_text_before_caret per the contract: argv without
  '-J'; `rows[:cursor_y]` rstripped; `_cells_prefix(rows[cursor_y], cursor_x).rstrip()`; trailing
  blank pop; strip; tail_bytes. Docstring: "PHYSICAL rows (no -J) so #{cursor_y} addresses the caret's
  row; caret row cut by DISPLAY CELLS (EAW W/F=2, Mn/Me/Cf=0, tab→next ×8; a straddling wide char is
  included). NEVER returns text after the caret (PRD §4.8.1 A)."
Task 3: EDIT tests/test_focus.py — keep the three existing tests byte-identical; add:
  - test_capture_pane_argv_has_no_join (record cmd; assert cmd == ["tmux","capture-pane","-p","-t","%1"]).
  - test_wrapped_line_and_caret_on_last_row_exclude_ghost_text: FOUR explicit physical rows
    (no -J): row0 = 'LONG ' + 'x'*49 (the wrapped line's physical first row), row1 = its
    continuation 'y'*20 (its own physical row — present BEFORE the caret), row2 = '$ echo done',
    row3 = '$ W_CARET| ghost' (caret row). front_at(9, 3) → result ==
    'LONG xxx…\nyyy…\n$ echo done\n$ W_CARET' (ends with '$ W_CARET'; '|' is col 9 → excluded;
    contains NO 'ghost'; nothing below the caret row).
  - test_cjk_row_cuts_by_cells: "日本語abc" → x=6→"日本語", x=4→"日本", x=5→"日本語" (straddle).
  - test_combining_and_format_chars_attach (assert on the HELPER `_cells_prefix`): "e\u0301x" x=1 →
    "e\u0301"; "a\u200db" x=1 → "a\u200d" (ZWJ is Cf, width 0, attaches to its base) and
    x=2 → "a\u200db"; also the leading-0-width edge: "\u0301x" x=0 → "" (nothing emitted yet —
    a 0-width char with an empty `out` is NOT appended).
  - test_tab_advances_to_next_multiple_of_8: on the HELPER `_cells_prefix("a\tb", 8) == "a\t"`
    and `_cells_prefix("a\tb", 1) == "a"`; via the PUBLIC function (caret row rstripped):
    front_at(8, 0) → "a" and front_at(9, 0) → "a\tb".
Task 4: VALIDATE (Loop). Commit msg if asked: "P1.M1.T2.S1: tmux seed cut on physical rows (no -J)
  + display-cell columns (BUG-002) — never text after the caret".
```

### Integration Points

```yaml
DOWNSTREAM — P1.M1.T2.S2 (private-tmux proof): drives the rewritten function against a pinned
  private tmux server (TMUX env) to confirm the cell cut on real capture output. S1 provides the
  pure cut + unit proof; S2 the real-server proof.
UPSTREAM — P1.M1.T1.S1/S2 (tmux_pane_seed gate + legacy mapping): the daemon caller (:1244) is
  gated by their key; S1 changes only the cut's correctness, not when it runs.
UNCHANGED: tail_bytes, _run, TmuxFront, resolve()/focused_tmux() (T3's), daemon.py, README (T6.S1).
```

## Validation Loop

> No pipeline checks are configured (no .prd/checks.json); the orchestrator's post-exit gate is
> the required check. The foreground checks below are the implementing agent's own loop.

```bash
cd /home/dustin/projects/voice-typing
# L1 static:
grep -q '"-J"' voice_typing/focus.py && echo "L1 FAIL: -J still present" || echo "L1 PASS: no -J"
grep -q "^import unicodedata" voice_typing/focus.py && echo "L1 PASS: unicodedata imported"
.venv/bin/python -c "import voice_typing.focus as f; assert f._cells_prefix('日本語abc',6)=='日本語' and f._cells_prefix('日本語abc',4)=='日本' and f._cells_prefix('a\tb',8)=='a\t' and f._cells_prefix('e\u0301x',1)=='e\u0301' and f._cells_prefix('a\u200db',1)=='a\u200d' and f._cells_prefix('\u0301x',0)==''; print('L1 cells PASS (incl. 0-width attach)')"
# L2 suite (contract gate):
timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q 2>&1 | tail -2        # all pass
timeout 120 .venv/bin/python -m pytest tests/test_focus.py -k "capture_pane or wrapped or cjk or combining or tab" -q 2>&1 | tail -2
# L3 scope:
git diff --name-only | grep -vE 'voice_typing/focus.py|tests/test_focus.py' && echo "L3 FAIL" || echo "L3 PASS"
git diff --quiet voice_typing/daemon.py && echo "L3 PASS: daemon untouched"
```

## Final Validation Checklist

- [ ] L1: no `-J` in argv; `unicodedata` imported; cell prefix helper correct on CJK/tab.
- [ ] L2: full `tests/test_focus.py` green; the 3 existing seed tests unchanged + new cases green.
- [ ] L3: only `focus.py` + `tests/test_focus.py` changed; daemon.py untouched.
- [ ] Physical rows (cursor_y exact); caret row cut by cells; straddling wide char included; 0-width chars attach; tab = next ×8.
- [ ] Never text after the caret (ghost/rows-below cases assert absence).
- [ ] Off-screen cursor / failure → `""`; newest-suffix `max_bytes` on UTF-8 boundary preserved.

## Anti-Patterns

- ❌ Don't keep `-J` or slice by codepoint — joined rows misalign `cursor_y`; codepoints ≠ cells (CRITICAL from Decision 2).
- ❌ Don't append-then-check (would include a char that starts AT the caret column) — check `col >= cursor_x` first (CRITICAL #1).
- ❌ Don't let 0-width marks break a cluster or widen (CRITICAL #2); don't use a fixed tab width (CRITICAL #3).
- ❌ Don't reimplement `tail_bytes` or change the 3 existing expected strings (CRITICAL #4/#5).
- ❌ Don't touch daemon.py / resolve() / focused_tmux() / README (S2/T3/T6.S1 own those); don't run a real tmux in tests.
- ❌ No bare pytest; `timeout 120` + `.venv/bin/python -m pytest` (GOTCHA #6).

## Confidence Score

**9.5/10** — the current function, helper, test fakes, and the daemon caller are read verbatim; Decision 2 specifies the exact width rule; the signature is unchanged so nothing downstream moves. The −0.5 is the 0-width-char edge (a combining mark exactly at the caret column) where tmux's own model never places a cursor — handled defensively (CRITICAL #2) and pinned by a test.

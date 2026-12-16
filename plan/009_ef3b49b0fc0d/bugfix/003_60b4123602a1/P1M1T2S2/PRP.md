# PRP — P1.M1.T2.S2: Prove the pane-seed cut against a private tmux server (pinned TMUX env)

## Goal

**Feature Goal**: Add a **hermetic regression test** that proves P1.M1.T2.S1's rewritten `focus.tmux_text_before_caret` (physical rows, cell-column cut) lands the Whisper pane-seed cut **exactly at the caret** on a **real tmux server** — with a wrapped long line above the caret (the BUG-002 trigger: joined `-J` rows misindexed by the physical `cursor_y`) and a wide-char (CJK) caret row (the cell-vs-codepoint discriminator) — and **never holds text that belongs to the rows above the caret's cut**. The test runs a PRIVATE tmux server (`-L vt-seed-test -f /dev/null`), pins every bare `tmux` call to it via the `TMUX` env var, and can never reach the machine's real default server (the hunt's second observation: an unpinned probe captured a prompt line from the user's default server through `-t %0`). **No production change.** Assertions are **relationships read from tmux** (row count == `cursor_y + 1`; caret-row cell width == `cursor_x`) — no hard-coded row or column anywhere.

**Deliverable** (1 file edited, no new files):
- `tests/test_focus.py` — a `private_tmux` fixture (start a detached private server whose pane runs `cat`, compute and pin `TMUX=<socket>,<pid>,0`, tear down) + two tests (`pytest.mark.skipif(shutil.which("tmux") is None)`): (a) wrapped line above a CJK caret row → the seed has exactly `cursor_y` rows, its last line is the caret-row prefix whose display-cell width equals `cursor_x`, the CJK row above is kept whole (positive control) while its tail does not leak into the caret row; (b) a second CJK caret row where the cut is shown to be by CELLS: the caret-row prefix equals the text typed (wide chars counted as 2 cells), which a codepoint slice `row[:cursor_x]` would over-cut.

**Success Definition**:
- (a) The fixture's server is PRIVATE (`-L vt-seed-test`, started with `-f /dev/null` so it never sources the user's `~/.tmux.conf`) and every tmux call in the test — setup AND the function under test (which runs a BARE `tmux` via `focus._run`, inheriting the env) — is pinned via `monkeypatch.setenv("TMUX", f"{sock},{pid},0")`; a tripwire assertion proves a bare `tmux display-message -p '#{socket_path}'` reports the private socket, not the default.
- (b) Wrapped-line case: with `cx, cy` READ from tmux after a stability poll, `rows = seed.split("\n")`; `len(rows) == cy + 1` (the `cy` physical rows above the caret PLUS the caret row — S1's `kept` list is `rows[:cursor_y]` + the caret-row prefix; a `-J` collapse yields one row fewer); `rows[-1] == <the typed caret-row prefix>` and `cell_width(rows[-1]) == cx`; the wrapped line appears as TWO distinct physical rows (one starting `LONG-`, its continuation starting with the x-run); the CJK row above the caret IS present (positive control: rows above are kept whole) and its trailing `abc` is NOT in `rows[-1]`.
- (c) Cells-not-codepoints: for a caret row of typed wide chars, `cell_width(rows[-1]) == cx` holds while `len(rows[-1]) != cx` (each CJK char is 1 codepoint but 2 cells) — a codepoint cut `row[:cx]` would return more characters than were typed; `len(rows) == cy + 1` likewise.
- (d) Teardown always runs (fixture finalizer + `finally`): `C-d` (cat exits → the server exits on its own) THEN `tmux -L vt-seed-test kill-server` under `timeout 20`, idempotent; no private socket survives; the user's default server is never touched.
- (e) Every tmux invocation is under `timeout 20`; waits are bounded polls (≤2 s) until the cursor is stable across two consecutive reads. Gate: `timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q -k private` (bash 180) → green, and the full `tests/test_focus.py` stays green.
- (f) `git diff --name-only` == `tests/test_focus.py`; `focus.py`/`daemon.py` untouched.
- (g) **Scope honesty**: "nothing below the caret" is NOT claimed by this test (a `cat` pane cannot place text below the caret without cursor motion); it is covered by S1's unit test `test_wrapped_line_and_caret_on_last_row_exclude_ghost_text`. Likewise the same-row after-caret ghost is unit-covered (`_cells_prefix` tests); the real-server test proves ROW indexing + the cell cut on the caret row.

## User Persona

**Target User**: the opt-in `backend="auto"` + `tmux_pane_seed=true` user whose first utterance is seeded from the focused tmux pane — they must never have text after the caret (a zsh autosuggestion ghost, output below the prompt) fed to the decoder as "context", and never a one-codepoint-per-CJK-char shift. Also the maintainer, who needs a real-server proof that the pure unit tests (faked `_run`) cannot give.

## Why

- **PRD §4.8.1 A**: "Do not read … text after the caret … for the seed." BUG-002 (Major) violates it whenever a wrapped line sits above the prompt — "in a shell this is common (any wrapped `ls`/build/log line above the prompt)". S1 fixes the pure cut; this subtask is the mandated real-server proof.
- **Architecture Decision 2** (focus_router.md L48-52): capture PHYSICAL rows (no `-J`) so `#{cursor_y}` addresses the caret's row; cut by CELL columns; **"`tmux` is addressed through the daemon's own environment (`TMUX` or the default socket) — tests must pin a private server (`focus._run(..., env=...)` accepts an env) or fake `_run`; never let a test reach the user's server."**
- **The hunt's second observation is the test-safety requirement**: the same function, called without `TMUX`/`-L` pinned, captured a prompt line from the machine's REAL default tmux server.
- **The unit tests fake `_run`**: they prove the arithmetic, not that `capture-pane -p` without `-J` yields physical rows whose count equals the pane height and whose index `cursor_y` is the caret's row on a real server.
- **Why `cat` and not an interactive shell** (verified live): in a DETACHED session bash readline renders no prompt on the input line, emits raw `^[[D` sequences into the pane on cursor keys, and `display-message` reports the cursor mid-repaint (observed `cursor_x` 22→26→34→38 on a 10-cell line). A `cat` pane echoes exactly the typed bytes with a stable cursor — the only deterministic harness.
- **Scope discipline**: S1 owns `focus.py`; T3 owns ambiguity refusal; T6.S1 the README. This subtask adds tests only.

## What

Add a `private_tmux` fixture + two tests to `tests/test_focus.py`. No production code changes.

### The scenario (empirically verified on this machine, tmux 3.8 — see the research note §0-§3)

Start `['tmux','-L','vt-seed-test','-f','/dev/null','new-session','-d','-x','40','-y','12','bash --noprofile --norc -c "cat"']`. A detached session has NO attached client (`list-clients` is empty), so read the cursor from the PANE: `display-message -p -t %0 '#{cursor_x} #{cursor_y}'`, and build the `TmuxFront` by hand. Drive the pane with `send-keys -l` + `Enter`:
- A 54-char ASCII line in a 40-col pane → TWO physical rows (observed row 0 `LONG-xxx…`, row 1 the x-run continuation) — the wrap that `-J` would collapse.
- A CJK line `日本語abc` (9 cells) on its own row.
- The CARET ROW typed LAST: `日本` (4 cells) — the caret lands at the end of the typed text with nothing after it on that row; the row ABOVE ends in `abc`.

Read `cx, cy` after a stability poll (two consecutive identical reads). Then assert relationships, never literals: `len(rows) == cy + 1` (the `cy` rows above PLUS the caret row); `rows[-1] == "日本"`; `cell_width(rows[-1]) == cx` (= 4); `"abc" not in rows[-1]`; `"日本語abc" in seed`; the wrap is two distinct rows.

### Success Criteria

- [ ] `private_tmux` fixture: starts the private server under `timeout 20` with `-f /dev/null` (hermetic) and a `cat` pane, computes `sock=/tmp/tmux-<uid>/vt-seed-test` + `pid` via `display-message -p '#{pid}'`, `monkeypatch.delenv("TMUX", raising=False)` then `monkeypatch.setenv("TMUX", f"{sock},{pid},0")`, yields the runner, and ALWAYS tears down (`C-d`, then `kill-server` under `timeout 20`, idempotent).
- [ ] Tripwire: under the pinned env, a BARE `tmux display-message -p '#{socket_path}'` reports the private socket.
- [ ] `test_private_tmux_wrapped_line_cuts_at_the_caret`: `len(rows) == cy + 1` (rows above PLUS the caret row); `rows[-1]` is the typed caret-row prefix with `cell_width(rows[-1]) == cx`; the wrapped line is two distinct physical rows; the CJK row above is present (positive control) and its `abc` tail is absent from `rows[-1]`.
- [ ] `test_private_tmux_cjk_caret_row_cuts_by_cells`: for a caret row of only wide chars, `len(rows) == cy + 1`, `cell_width(rows[-1]) == cx` AND `len(rows[-1]) < cx` (a codepoint slice would over-cut) — the cell discriminator.
- [ ] Both tests skip cleanly when `tmux` is absent; every tmux call under `timeout 20`; cursor read via a bounded stability poll, no fixed sleeps; NO hard-coded row/column.
- [ ] `timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q -k private` → green (bash 180); full `tests/test_focus.py` green; only `tests/test_focus.py` changed.

## All Needed Context

### Context Completeness Check

_Pass._ Every seam is verified: `_run(..., env=None)` inherits the parent env (so `setenv` pins the production call path), the bare `tmux` honours `TMUX`, a detached session has no client (cursor via `display-message`), the `cat`-pane design (stable cursor, literal echo, wrapped lines spanning two physical rows — all captured live), the cell arithmetic (`日本語abc` → `cursor_x=9`; `日本` → `cursor_x=4`), the pinning recipe (confirmed to route a bare `tmux` to the private server and, unpinned, to the DEFAULT server), and why readline/cursor-key choreography is unusable. An agent new to the repo can implement from this PRP + the research note.

### Documentation & References

```yaml
# MUST READ — the verified recipe (cat-pane design, pinning, teardown, relationship assertions)
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T2S2/research/private_tmux_server_recipe.md
  why: "§0 the CORRECTION (why the first sketch and any readline/cursor-key choreography is wrong —
        detached readline renders no prompt, emits raw escapes, reports mid-repaint); §1 the seams
        (_run env=None inherits; TmuxFront; detached ⇒ no client; bare-tmux probe); §2 the verified
        cat-pane recipe (stable (9,4) for 日本語abc; wrapped 54-char line = 2 physical rows); §3 the
        relationship assertions; §4 harness mechanics (pin, stability poll, C-d + kill-server, the
        agent-side deny rule); §5 boundaries."
  section: "§0 and §2 are load-bearing (do NOT use an interactive shell or cursor keys); §3 for the asserts."

# MUST READ — the arch decision that mandates the pinning
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/focus_router.md
  why: "Decision 2 (L48-52): physical rows (no -J), cell cut via unicodedata, never text after the
        caret; 'tmux is addressed through the daemon's own environment (TMUX or the default socket) —
        tests must pin a private server (focus._run(..., env=...) accepts an env) or fake _run; never
        let a test reach the user's server.'"
  critical: "The pinning is the safety requirement. An unpinned call in this test is a defect even if
            the assertion passes."

# MUST READ — the function under test (the parallel S1 contract)
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T2S1/PRP.md
  why: "S1 rewrites tmux_text_before_caret: argv ['tmux','capture-pane','-p','-t',pane_id] (no -J);
        head rows = rows[:cursor_y] rstripped; caret row = _cells_prefix(row, cursor_x).rstrip();
        trailing blanks popped; .strip(); tail_bytes. Public signature UNCHANGED. Its unit tests cover
        the same-row ghost and the caret-on-last-row (nothing below) cases; its DOWNSTREAM section
        names THIS task: 'drives the rewritten function against a pinned private tmux server.'"
  critical: "Task 0 gate: grep '\"-J\"' voice_typing/focus.py must be 0 and _cells_prefix must exist.
            If -J is still there, the wrapped-line test is RED for the right reason; STOP and flag —
            never pin buggy behaviour."

# THE EDIT SITE — the test file
- file: tests/test_focus.py
  why: "Imports @12-17 (os, subprocess, pytest, `from voice_typing import focus`); the `_run`
        monkeypatch style @22-23/57-73; `front_at(x,y)` @78-79; existing `monkeypatch.setenv` usage
        @164 (the pinning precedent). The new tests are the ONLY ones in the file that run a real
        subprocess — place them at the END under a banner 'P1.M1.T2.S2 — private tmux server (real
        capture-pane; pinned TMUX env)'."
  pattern: "Fixture yields a runner `run(*args) -> str` that prepends ['timeout','20','tmux','-L',
            'vt-seed-test'] and runs with the INHERITED env. Setup calls use the explicit -L form; the
            function under test uses the BARE form (pinned by env). Build TmuxFront by hand from the
            READ cursor. Assert relationships."
  gotcha: "`monkeypatch.setenv` must happen BEFORE the function under test runs and is restored
           automatically; `monkeypatch.delenv('TMUX', raising=False)` FIRST in case the pytest process
           itself runs inside a tmux (then TMUX points at the user's server!)."

# THE FUNCTION UNDER TEST (read-only)
- file: voice_typing/focus.py
  why: "_run @50-62 (`env=None` → inherits os.environ); TmuxFront @133-142 (frozen; cursor_x/y are
        physical cells); tmux_text_before_caret @174-187 (bare `tmux`; S1 removes -J and adds the cell
        cut)."
  critical: "Do NOT edit focus.py (S1's file). Build the TmuxFront by hand: TmuxFront(client_pid=0,
            session='0', pane_id='%0', tty=None, command='cat', cursor_x=cx, cursor_y=cy)."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/focus.py       # S1's (parallel): -J dropped + _cells_prefix. UNTOUCHED here.
tests/test_focus.py         # ← EDIT: +private_tmux fixture + 2 real-server tests (skipif no tmux).
# daemon.py (the :1244 probe caller, gated by tmux_pane_seed) — untouched.
```

### Desired Codebase tree with files to be changed

```bash
tests/test_focus.py         # MODIFY only. No new files; no production change.
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — PIN EVERY BARE `tmux`. The function under test runs a BARE `tmux` through
# focus._run (env=None → inherits os.environ). monkeypatch.setenv("TMUX", f"{sock},{pid},0") routes it
# to the private server. WITHOUT it a bare `tmux` reaches the machine's REAL default server
# (/tmp/tmux-<uid>/default) and `-t %0` reads the user's actual pane (verified live). Assert the
# tripwire (socket_path == the private sock) at the start of each test.

# CRITICAL #2 — RUN THE PANE UNDER `cat`, NEVER AN INTERACTIVE SHELL; NEVER USE CURSOR KEYS. In a
# DETACHED session bash readline renders no prompt on the input line, emits raw `^[[D` sequences into
# the pane on Left/Right, and `display-message` reports the cursor mid-repaint (observed cursor_x
# 22→26→34→38 on a 10-cell line, then a jump to the next row). A `cat` pane echoes exactly the typed
# bytes with a STABLE cursor. Position the caret by TYPING ORDER only (caret row typed LAST).

# CRITICAL #3 — NO HARD-CODED (row, col). Read cx, cy from tmux after a stability poll and assert
# relationships: len(seed.split("\n")) == cy + 1 (the cy rows above the caret PLUS the caret row — S1's
# kept list is rows[:cursor_y] + the caret-row prefix; `== cy` would be an off-by-one that goes RED
# against CORRECT S1 code); cell_width(last) == cx. The prompt is irrelevant in a
# cat pane; row indices depend on how many Enters precede — never literals.

# CRITICAL #4 — TEARDOWN MUST ALWAYS RUN. Fixture finalizer + `finally`: `send-keys C-d` (cat exits →
# the session and server exit), THEN `timeout 20 tmux -L vt-seed-test kill-server`, swallow nonzero.
# NOTE: this repo's Bash TOOL has a deny rule matching `*tmux*kill-server*` for AGENT-issued commands —
# that constrains manual verification only; the pytest subprocess is unaffected.

# CRITICAL #5 — S1 MUST HAVE LANDED (Task 0). Gate: grep '"-J"' voice_typing/focus.py == 0 AND
# hasattr(focus, "_cells_prefix"). If -J is still present, the wrapped-line test is RED because the
# BUG is still there — STOP and flag; do NOT weaken the assertion to the buggy output.

# CRITICAL #6 — THE CELL DISCRIMINATOR MUST BE ABLE TO FAIL. For a caret row of wide chars,
# cell_width(last) == cx while len(last) < cx (a codepoint slice row[:cx] returns MORE chars than
# typed). Derive expectations from the READ cursor_x, not literals. Do NOT assert a straddling-wide-
# char caret position: it is unreachable by typing in a cat pane and is already covered by S1's
# `_cells_prefix` unit tests.

# GOTCHA #7 — POSITIVE CONTROLS, NOT VACUOUS NEGATIVES. Rows ABOVE the caret are kept WHOLE (correct
# behaviour) — so assert `"日本語abc" in seed` (positive) and only `"abc" not in rows[-1]` (the
# caret-row-specific negative). Never assert that text typed on a row above is absent from the seed.

# GOTCHA #8 — SCOPE HONESTY. "Nothing below the caret" and the "same-row after-caret ghost" are NOT
# provable in a cat pane without cursor motion; they are UNIT-covered by S1. Do not claim them here.

# GOTCHA #9 — FULL PATHS + timeouts (AGENTS.md): `timeout 120 .venv/bin/python -m pytest
# tests/test_focus.py -q -k private` with bash-tool timeout 180. Every tmux call under `timeout 20`.
# No ruff/mypy. No desktop/hyprctl/daemon.
```

## Implementation Blueprint

### Data models and structure

None — tests only. The fixture yields a runner + the pinned env; the `TmuxFront` is built by hand from the pane's READ `cursor_x/cursor_y`.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: GATE — S1 landed + tmux present + baseline green
  - RUN:
      cd /home/dustin/projects/voice-typing
      test "$(grep -c '"-J"' voice_typing/focus.py)" -eq 0 && echo "S1 landed (no -J)" || echo "STOP: S1 not landed"
      .venv/bin/python -c "import voice_typing.focus as f; assert hasattr(f, '_cells_prefix'); print('cells helper ok')"
      which tmux   # must exist for the real run (else the tests skip — still add them)
      timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q 2>&1 | tail -1   # baseline count
  - If -J is still present: STOP and flag (blocked on P1.M1.T2.S1). Do not adjust expectations to the bug.

Task 1: EDIT tests/test_focus.py — the private_tmux fixture + helpers (at the END, under a banner)
  - ADD imports if missing: `shutil`, `time`, `unicodedata` (os/subprocess/pytest already imported).
  - ADD (copy-ready):
        # ===========================================================================
        # P1.M1.T2.S2 — private tmux server (real capture-pane; pinned TMUX env)
        # Proves the physical-row / cell-column cut (P1.M1.T2.S1) on a REAL tmux. The pane runs `cat`
        # (literal echo, stable cursor — a detached readline pane emits raw escapes and reports the
        # cursor mid-repaint). Every bare `tmux` the code under test runs is pinned to this private
        # server via TMUX; unpinned, a bare tmux reaches the machine's REAL default server. Skips
        # without tmux. No row/column is hard-coded: all assertions are relationships READ from tmux.
        # ===========================================================================
        _SOCK_NAME = "vt-seed-test"

        def _cell_width(s: str) -> int:
            return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)

        @pytest.fixture
        def private_tmux(monkeypatch):
            """A detached private tmux server running `cat`; every bare `tmux` pinned via TMUX."""
            if shutil.which("tmux") is None:
                pytest.skip("tmux not installed")
            sock = f"/tmp/tmux-{os.getuid()}/{_SOCK_NAME}"

            def run(*args: str) -> str:
                cmd = ["timeout", "20", "tmux", "-L", _SOCK_NAME, *args]
                return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout

            try:
                # -f /dev/null MUST precede the command: without it the private server sources the
                # user's REAL ~/.tmux.conf (present on this machine) — a remain-on-exit / binding /
                # default-terminal there changes echo, cursor, or teardown behaviour (not hermetic).
                run("-f", "/dev/null", "new-session", "-d", "-x", "40", "-y", "12",
                    'bash --noprofile --norc -c "cat"')
                pid = run("display-message", "-p", "#{pid}").strip()
                monkeypatch.delenv("TMUX", raising=False)   # pytest may itself run inside tmux
                monkeypatch.setenv("TMUX", f"{sock},{pid},0")
                bare = subprocess.run(["timeout", "20", "tmux", "display-message", "-p", "#{socket_path}"],
                                      check=True, capture_output=True, text=True).stdout.strip()
                assert bare == sock, f"bare tmux reached {bare!r}, expected the private {sock!r}"
                yield run
            finally:
                subprocess.run(["timeout", "20", "tmux", "-L", _SOCK_NAME, "send-keys", "-t", "%0", "C-d"],
                               capture_output=True)   # cat exits -> session/server exit on their own
                subprocess.run(["timeout", "20", "tmux", "-L", _SOCK_NAME, "kill-server"],
                               capture_output=True)   # idempotent belt-and-suspenders

        def _stable_cursor(run, *, budget: float = 2.0) -> tuple[int, int]:
            """Poll until two consecutive cursor reads agree (a single read can land mid-render)."""
            def read():
                cx, cy = run("display-message", "-p", "-t", "%0", "#{cursor_x} #{cursor_y}").split()
                return int(cx), int(cy)
            deadline = time.monotonic() + budget
            prev = read()
            while True:
                time.sleep(0.05)
                cur = read()
                if cur == prev:
                    return cur
                prev = cur
                if time.monotonic() > deadline:
                    raise AssertionError(f"cursor never stabilized: {cur}")

        def _type(run, text: str, *, enter: bool = False) -> None:
            run("send-keys", "-l", "-t", "%0", text)
            if enter:
                run("send-keys", "-t", "%0", "Enter")

        def _seed(run) -> tuple[str, int, int]:
            cx, cy = _stable_cursor(run)
            front = focus.TmuxFront(client_pid=0, session="0", pane_id="%0", tty=None,
                                    command="cat", cursor_x=cx, cursor_y=cy)
            return focus.tmux_text_before_caret(front), cx, cy

Task 2: EDIT tests/test_focus.py — the wrapped-line regression (THE BUG-002 proof on a real server)
  - ADD:
        def test_private_tmux_wrapped_line_cuts_at_the_caret(private_tmux):
            """BUG-002 on a real tmux: a wrapped line (two PHYSICAL rows) and a CJK row above the
            caret must not shift the cut. Relationships only: the seed has exactly cursor_y + 1 rows
            (the cursor_y physical rows above the caret PLUS the caret row — S1's kept list is
            rows[:cursor_y] + the caret-row prefix); its last line is the typed caret-row prefix with
            display width == cursor_x."""
            run = private_tmux
            _type(run, "LONG-" + "x" * 49, enter=True)   # 54 cells in a 40-col pane -> wraps to 2 rows
            _type(run, "日本語abc", enter=True)           # 9 cells, one row (ends in 'abc')
            _type(run, "日本")                             # the CARET ROW (4 cells), typed LAST
            seed, cx, cy = _seed(run)
            rows = seed.split("\n")
            assert len(rows) == cy + 1, f"seed rows {len(rows)} != cursor_y + 1 ({cy + 1}): {rows!r}"
            assert rows[-1] == "日本", f"caret row must be the typed prefix: {rows[-1]!r}"
            assert _cell_width(rows[-1]) == cx, f"caret-row width {_cell_width(rows[-1])} != cursor_x {cx}"
            assert "abc" not in rows[-1], "the CJK row above leaked its tail into the caret row"
            assert "日本語abc" in seed, "rows above the caret must be kept whole (positive control)"
            # the wrapped line is TWO distinct physical rows from ONE typed line (rows[1:cy] = the
            # physical rows above the caret, excluding row 0 and the caret row):
            assert rows[0].startswith("LONG-") and any(r.startswith("xxxxxxxxxxxxxx") for r in rows[1:cy]), rows
  - EXPECTED: PASS under S1. Under the OLD -J code it fails on `len(rows) == cy + 1` (the wrap
    collapsed: one row fewer) — and on the continuation-row check.

Task 3: EDIT tests/test_focus.py — the cells-not-codepoints discriminator
  - ADD:
        def test_private_tmux_cjk_caret_row_cuts_by_cells(private_tmux):
            """cursor_x is a CELL column: a caret row of only wide chars has display width == cursor_x
            while its codepoint count is smaller — a codepoint slice row[:cursor_x] would over-cut."""
            run = private_tmux
            _type(run, "日本語abc", enter=True)
            _type(run, "日本語")                             # caret row: 3 wide chars = 6 cells, 3 codepoints
            seed, cx, cy = _seed(run)
            rows = seed.split("\n")
            assert len(rows) == cy + 1, f"seed rows {len(rows)} != cursor_y + 1 ({cy + 1}): {rows!r}"
            assert rows[-1] == "日本語"
            assert _cell_width(rows[-1]) == cx == 6
            assert len(rows[-1]) == 3 and len(rows[-1]) < cx, "cell cut must differ from the codepoint slice"
  - NOTE: no straddling-caret assertion (unreachable by typing; unit-covered by S1's `_cells_prefix`).

Task 4: VALIDATE — the Validation Loop. No git commit unless directed. If asked:
  "P1.M1.T2.S2: prove the tmux pane-seed cut (physical rows + cells) on a private pinned tmux server".
```

### Implementation Patterns & Key Details

```python
# PATTERN 1 — pin a BARE tmux via the inherited env: monkeypatch.setenv("TMUX", f"{sock},{pid},0").
# Tripwire: a bare `tmux display-message -p '#{socket_path}'` must print the PRIVATE socket.

# PATTERN 2 — a `cat` pane (literal echo, stable cursor); caret positioned by TYPING ORDER (typed LAST).
# PATTERN 3 — relationship assertions read from tmux: len(rows) == cursor_y + 1 (the cursor_y rows
#             above the caret PLUS the caret row); cell_width(last) == cursor_x. No literal
#             row/column anywhere. Cursor read via a stability poll (two agreeing reads).
```

### Integration Points

```yaml
UPSTREAM — P1.M1.T2.S1 (the cut rewrite): the function this test proves. Task 0 gates on -J's removal.
UPSTREAM — P1.M1.T1.S2 (tmux_pane_seed gate): the daemon's probe caller (:1244) is opt-in; this test
           exercises focus.py directly (no daemon, no gate needed).
DOWNSTREAM — P1.M1.T3 (ambiguity refusal) and P1.M1.T6.S1 (README): unaffected (tests only).
SAFETY — Decision 2: never let a test reach the user's server. The tripwire assertion + the pinned
         env + the fixture teardown enforce it; an unpinned call is a defect even if green.
```

## Validation Loop

> No pipeline checks are configured (no .prd/checks.json); the orchestrator's post-exit gate is the required check. The foreground checks below are the implementing agent's own loop. Hermetic: private server, no desktop/hyprctl/daemon.

### Level 1: The fixture pins a private server and tears it down (static)

```bash
cd /home/dustin/projects/voice-typing
grep -n 'private_tmux\|vt-seed-test\|kill-server\|socket_path\|-c "cat"' tests/test_focus.py | head -10
grep -c '"-f", "/dev/null"' tests/test_focus.py | xargs -I{} echo "-f /dev/null server starts: {} (expect 1 — hermetic: never source ~/.tmux.conf)"
grep -c 'row=[0-9]\|col=[0-9]' tests/test_focus.py | xargs -I{} echo "hard-coded cursor literals: {} (expect 0)"
# Expected: fixture + tripwire + cat pane + teardown present; exactly one `-f /dev/null` server start
# (hermetic — never the user's ~/.tmux.conf); zero hard-coded cursor literals.
```

### Level 2: The contract gate — the private tests pass on a real server

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q -k private -v 2>&1 | tail -6      # bash timeout 180
# Expected: 2 passed (or 2 skipped if tmux were absent). If the wrapped test fails on `len(rows) == cy + 1`
# (e.g. `cy` rows — one short): the -J collapse is still present (S1 not landed — re-run Task 0);
# never weaken the assertion. If the cursor never stabilizes: the pane is not running cat (an
# interactive shell is mid-repaint) — re-check the new-session command. NOTE: with S1 landed the
# seed is rows[:cursor_y] + the caret row, so cy + 1 rows is the CORRECT expectation — do not
# "fix" the test to `cy`.
```

### Level 3: No stray server + the rest of the file green

```bash
cd /home/dustin/projects/voice-typing
ls /tmp/tmux-$(id -u)/vt-seed-test 2>&1 | head -1        # expect "No such file" (teardown ran)
timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q 2>&1 | tail -2   # all green (baseline + 2)
```

### Level 4: Scope guards

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only | grep -vxE 'tests/test_focus.py' && echo "L4 FAIL: out-of-scope file" || echo "L4 PASS"
git diff --quiet voice_typing/focus.py voice_typing/daemon.py && echo "L4 PASS: no production change" || echo "L4 NOTE: focus.py diff is S1's parallel work, not this task's"
# Expected: only tests/test_focus.py; no production change from this task.
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: fixture + tripwire + `cat` pane + teardown present; the server starts with `-f /dev/null` (hermetic — never the user's `~/.tmux.conf`); zero hard-coded cursor literals; every tmux call under `timeout 20`.
- [ ] L2: `-k private` → 2 passed on a real tmux (wrapped-line relationships + CJK cell discriminator).
- [ ] L3: no stray private socket after the run; full `tests/test_focus.py` green.
- [ ] L4: only `tests/test_focus.py` changed; no production change.

### Feature Validation
- [ ] Wrapped line above a CJK caret row: `len(rows) == cy + 1` (rows above PLUS the caret row); caret row == typed prefix with cell width == `cx`; the CJK row above kept whole while its tail does not leak; the wrap is two distinct physical rows.
- [ ] CJK caret row: cell width == `cx` while codepoint count < `cx` (a codepoint slice would over-cut).
- [ ] A bare `tmux` under the test resolves to the private server (tripwire); the default server is never touched.
- [ ] Skips cleanly without tmux; teardown idempotent.
- [ ] "Nothing below the caret" / same-row ghost: explicitly NOT claimed (unit-covered by S1).

### Code Quality Validation
- [ ] Reuses the file's conventions (banner, `monkeypatch.setenv` precedent); bounded stability poll, no fixed sleeps.
- [ ] Every expectation is a relationship read from tmux — no literals for rows/columns.
- [ ] Full paths + `timeout`; no desktop/hyprctl/daemon.

### Scope Boundary Validation
- [ ] `focus.py`/`daemon.py` untouched; PRD.md/tasks.json/prd_snapshot.md/.gitignore untouched.

### Documentation & Deployment
- [ ] No docs (contract §6). The test's docstrings cite BUG-002 / P1.M1.T2.S2 / Decision 2.

---

## Anti-Patterns to Avoid

- ❌ Don't run any bare `tmux` without the pinned `TMUX` env — it reaches the user's REAL default server (CRITICAL #1). Assert the tripwire.
- ❌ Don't run the pane under an interactive shell or use cursor keys (Left/Right/Home) to place the caret — a detached readline pane emits raw escapes and reports a mid-repaint cursor; use `cat` and typing order (CRITICAL #2).
- ❌ Don't hard-code any (row, col) or prompt width — read `cursor_x/cursor_y` after a stability poll and assert relationships (CRITICAL #3).
- ❌ Don't assert that text typed on a row ABOVE the caret is absent from the seed — rows above are kept whole (correct); use the caret-row-specific negative + a positive control (GOTCHA #7).
- ❌ Don't claim "nothing below the caret" or a same-row after-caret ghost — unreachable in a `cat` pane; unit-covered by S1 (GOTCHA #8).
- ❌ Don't assert a straddling-wide-char caret position — unreachable by typing; unit-covered (CRITICAL #6).
- ❌ Don't skip the teardown or make it non-idempotent (CRITICAL #4).
- ❌ Don't adjust the wrapped-line assertion to buggy output if `-J` is still present — gate on S1 and stop (CRITICAL #5).
- ❌ Don't use fixed sleeps — poll until two consecutive cursor reads agree (CRITICAL #2/#3).
- ❌ Don't edit `focus.py`/`daemon.py`/README, or PRD.md/tasks.json/prd_snapshot.md/.gitignore.

---

## Confidence Score

**8/10** for one-pass implementation success. The design is now grounded in a live-verified `cat`-pane recipe rather than a sketched layout: a `cat` pane echoes typed bytes with a stable cursor (observed `(9,4)` for `日本語abc`, read twice identical), a 54-char line in a 40-col pane wraps to two physical rows (observed), the caret positioned by typing order (`日本` typed last → `cursor_x` = 4 cells), and the pinning (`TMUX=<sock>,<pid>,0` routes a bare `tmux` to the private server; unpinned, to the REAL default server) and the detached-session fact (no client ⇒ cursor via `display-message`) are confirmed. Every assertion is a relationship (`len(rows) == cy + 1` — the `cy` rows above the caret plus the caret row, matching S1's `kept = rows[:cursor_y] + [caret prefix]`; `cell_width(last) == cx`) with no hard-coded coordinates, and each can fail: under the old `-J` code the row count is one short; under a codepoint cut the width/length relation breaks. The −2 is the inherent fragility of a real-process integration test (render timing → mitigated by the stability poll; server teardown → `C-d` plus idempotent `kill-server`) and the gated dependency on S1 landing first (the wrapped test is RED-for-the-right-reason until the `-J` removal).

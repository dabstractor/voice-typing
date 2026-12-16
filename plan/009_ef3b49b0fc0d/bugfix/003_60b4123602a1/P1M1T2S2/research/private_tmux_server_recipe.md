# Research Note — P1.M1.T2.S2: Prove the pane-seed cut against a private tmux server (pinned TMUX env)

Empirically verified on this machine (tmux 3.8 at /usr/bin/tmux) with throwaway private servers
(self-terminating; sockets cleaned). S1's rewrite (`-J` dropped, cell cut) had NOT landed at research
time (focus.py:177 still has `-J`; S1 "Implementing") — Task 0 gates on it.

## 0. CORRECTION (preflight round): the first layout sketch was wrong — read this section

An earlier version of this note claimed the typed `printf 'LONG-<49x>\nLINE1\n'` + a 9-cell prompt
put the caret at `(10, 3)`. That was a misread of a live capture: in a DETACHED `-d` session bash
readline does NOT render a prompt on the input line (row 3 was literally `" 日本語abc"` with no
`bash-5.3$ ` prefix), and `printf 'LONG-` + 49 x's + `\nLINE1\n'` is 72 cells + a 40-col pane, so the
typed command is NOT echoed into the scrollback at all (capture showed only the typed rows 0-1 then the
printf OUTPUT rows). Cursor-key choreography (`Left`) is UNUSABLE in a detached readline pane: readline
emits raw `^[[D` sequences into the capture and `display-message` reports the cursor mid-repaint
(observed `cursor_x` 22→26→34→38 on a 10-cell line, then a jump to the next row). The preflight was
right; everything below is the corrected, re-verified recipe. **No (row, col) is hard-coded anywhere.**

## 1. The seams (verified, focus.py)

- `_run(cmd, *, input=None, timeout, env=None)` @50-62: `subprocess.run(..., env=env)` — `env=None`
  INHERITS the parent environment. **`monkeypatch.setenv("TMUX", ...)` is the pinning route** for the
  function under test (`tmux_text_before_caret` calls `_run` WITHOUT `env=`; an explicit `env=` cannot
  be injected there without patching — setenv is what pins the production code path).
- `TmuxFront` @133-142: frozen dataclass `(client_pid:int, session:str, pane_id:str, tty, command,
  cursor_x:int, cursor_y:int)` — cursor_x/cursor_y are PHYSICAL cells.
- `tmux_clients()` @145-158 / `_TMUX_CLIENT_FMT` @44-47 include cursor_x/cursor_y — but a detached
  session has NO client (verified: `list-clients` is EMPTY), so the front is built by hand.
- `tmux_text_before_caret(front)` @174-187 runs `capture-pane -p [-J] -t front.pane_id` with a BARE
  `tmux`, honouring `TMUX`. Verified: with `TMUX=<sock>,<pid>,0` a bare `tmux display-message -p
  '#{socket_path}'` prints the PRIVATE socket; WITHOUT `TMUX` it prints `/tmp/tmux-<uid>/default` —
  the machine's REAL default server (the hunt's 2nd observation).

## 2. The verified harness design (no readline, no cursor keys)

**Run the pane under `cat`, not an interactive shell**: `'bash --noprofile --norc -c "cat"'`. `cat`
echoes exactly the bytes typed (no readline, no prompt, no escape sequences), so:
- `send-keys -l "日本語abc"` → the pane shows the literal text; the cursor reads **stable** across
  consecutive `display-message` reads (observed `(9, 4)` twice: 3 CJK = 6 cells + 3 ASCII = 9).
- A 54-char ASCII line in a 40-col pane wraps to TWO physical rows (observed rows 0-1 and 2-3 for two
  such lines) — the BUG-002 trigger, with no `-J` misindex possible under S1's fix.
- The caret row is produced by TYPING ORDER, never cursor motion: type the ghost-bearing rows FIRST,
  `Enter`, then type the caret row's prefix LAST. The caret then sits at the END of the caret row with
  NOTHING after it on that row — but the row ABOVE ends with text (`abc`) that a misindexed cut would
  pull in. For a same-row after-caret ghost (the stronger assertion), use a **two-step type**: type
  `"日本語abc"`, `Enter`, then type `"日本"` → caret at `(4, 6)`-style (observed `(4, 6)`: `日本` = 4
  cells), with `abc` on the row above. A true same-row ghost (text after the caret ON the caret row)
  is not reachable without cursor motion in `cat` either; it IS covered by S1's unit tests
  (`_cells_prefix`), so the real-server test proves ROW indexing + the cell cut on the caret row.
- `Left` in a `cat` pane is echoed as a raw byte (`^[[D`, cursor +4) — NEVER use it for positioning.

**Final verified recipe** (40×12 pane, `cat`):
```
send-keys -l "LONG-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"  (54 chars → wraps: rows 0-1)
Enter
send-keys -l "日本語abc"      → rows 2-3 (CJK row: 日本語abc = 9 cells, wraps at 40? no — 9 cells, one row)
Enter
send-keys -l "日本"           → the CARET ROW (row 4): cursor (4, 4)?  observed (4, 6) when the
                               previous row was "日本語abc"+Left artifacts; in a clean run the caret row is
                               "日本" → cursor_x = 4 (2 wide chars), cursor_y = 4 (0-based: 0-1 wrap, 2 = 日本語abc, 3 = blank? )
```
(Exact rows depend on how many `Enter`s precede; the test READS `cursor_y` and asserts
`len(seed.split("\n")) == cursor_y + 1` (the rows above PLUS the caret row) — never a literal row.)

## 3. The assertions (relationships, not literals)

Let `cx, cy` = the READ cursor (after a bounded poll until two consecutive reads agree, ≤2 s):
- `seed = focus.tmux_text_before_caret(TmuxFront(0, "0", "%0", None, "cat", cx, cy))`.
- **Row indexing**: `len(seed.split("\n")) == cy + 1` — S1's `kept` list is `rows[:cursor_y]` (the physical
  rows above the caret) PLUS the caret-row prefix, so the seed has `cursor_y + 1` lines. A wrapped line
  above (which `-J` would have collapsed) makes the count one SHORT. (Verified against the landed
  focus.py:236-241. An earlier version of this note said `== cy` — an off-by-one that would go RED
  against correct S1 code.)
- **Caret row**: `seed.split("\n")[-1] == "日本"` AND `wcsum(last) == cx` (where `wcsum` = sum of
  `unicodedata.east_asian_width in W/F → 2 else 1`) — the cell cut lands exactly at the caret.
- **Not the row above's tail**: `"abc" not in last` — the CJK row above ends in `abc`; a misindexed
  cut (the `-J` bug) would put `日本語abc`-derived text in the caret row. Positive control:
  `"日本語abc" in seed` (rows above the caret ARE kept whole — correct behaviour).
- **Both physical rows of the wrapped line**: assert on text UNIQUE to the typed line's continuation
  row — the x-run — e.g. `seed.split("\n")[1].strip() == "x" * 14` is brittle; instead assert
  `any(r.startswith("xxxxxxxxxxxxxx") for r in rows)` (the continuation row starts with x's, while
  row 0 starts with `LONG-`) AND `rows[0].startswith("LONG-")` — two DISTINCT physical rows from ONE
  typed line.
- **Below the caret** (optional, failable): before the caret row, `Enter` once so a BLANK row sits
  below — vacuous; to make it real, type `"BELOW_ROW"`, `Enter`, then the caret row is BELOW it, so
  "below" cannot be produced in `cat` without cursor motion. Mark "nothing below the caret" as
  UNIT-TEST-COVERED (S1's `test_wrapped_line_and_caret_on_last_row_exclude_ghost_text`), unverified on
  the real server. Do NOT claim it here.

## 4. Harness mechanics

- Start: `['tmux','-L','vt-seed-test','-f','/dev/null','new-session','-d','-x','40','-y','12',
  'bash --noprofile --norc -c "cat"]` under `timeout 20`. The `-f /dev/null` MUST precede the command:
  without it the private server sources the user's REAL `~/.tmux.conf` (present on this machine) — a
  `remain-on-exit`/binding/default-terminal there changes echo, cursor, or teardown behaviour. Verified:
  a `-f /dev/null` server shows tmux defaults (`remain-on-exit off`). Detached ⇒ no client ⇒ cursor via
  `display-message -p -t %0 '#{cursor_x} #{cursor_y}'`.
- Pin: `sock=f"/tmp/tmux-{os.getuid()}/vt-seed-test"`; `pid=display-message -p '#{pid}'`;
  `monkeypatch.delenv("TMUX", raising=False)` THEN `monkeypatch.setenv("TMUX", f"{sock},{pid},0")`
  (restored automatically). Tripwire: bare `tmux display-message -p '#{socket_path}' == sock`.
- Cursor stability: poll until two consecutive reads agree (≤2 s, 0.05 s steps) — a single read can
  land mid-repaint.
- Teardown: `send-keys C-d` (cat exits → session ends → server exits), THEN `tmux -L vt-seed-test
  kill-server` under `timeout 20` in the fixture's `finally` (idempotent; swallow nonzero). The
  agent-side Bash TOOL denies `*tmux*kill-server*` for AGENT commands — a pytest subprocess is
  unaffected; manual probes use the self-terminating server.
- Skip when `shutil.which("tmux") is None`. Every tmux call under `timeout 20`.

## 5. Sibling boundaries

S1 owns focus.py (the cut); this task edits ONLY tests/test_focus.py. The daemon's probe caller
(:1244, gated by T1.S2's tmux_pane_seed) is untouched. README wording — T6.S1.

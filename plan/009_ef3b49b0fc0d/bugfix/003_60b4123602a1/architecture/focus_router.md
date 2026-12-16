# Focus router (backend="auto" + `voicectl hotkey`) — findings and decisions

Covers BUG-001, BUG-002, BUG-003, BUG-007, BUG-008. Read with `decisions_and_open_items.md`.

## Current code (HEAD)
`voice_typing/focus.py`: consts :39-42 (`SEED_MAX_BYTES=4096`), `_run(cmd,*,input,timeout,env)` :50-62, `focused_window()`
:84-103 (`hyprctl -j activewindow` → `{"pid","class"}`), `_ppid` :106-113, `is_descendant(pid, ancestor, max_depth=32)` :116-124
(upward walk only — NO child enumerator exists), `TmuxFront` :132-142, `tmux_clients()` :145-158 (`tmux list-clients -F ...`,
server list order), `focused_tmux(window, fronts)` :161-171 (FIRST client with `is_descendant(client_pid, window.pid)`),
`tmux_text_before_caret(front, *, max_bytes)` :174-187 (`tmux capture-pane -p -J -t <pane>`; `rows[:cursor_y]` +
`rows[cursor_y][:cursor_x]` — joined rows indexed by the PHYSICAL cursor, codepoint slice by a cell column), `tail_bytes` :190,
`in_foreground` :209-222, `nvim_server_path` :232 (`$XDG_RUNTIME_DIR/voice-typing/nvim/<pid>.sock`), `nvim_servers` :246-271
(lists only sockets whose `/proc/<pid>/comm` starts with "nvim", via `_proc_comm_tty` :274-277), `Surface(kind, window, tmux,
nvim)` :280-287, `resolve` :290-313 (tmux front → nvim by pane tty else "tmux"; else nvim servers under the window pid: first
`in_foreground`, else `max(pid)`; else "generic"), `nvim_call(entry, expr)` :316-322 (`nvim --clean --server ... --remote-expr`).
`typing_backends.py`: `make_backend` :332-360 — `"auto"` → `TmuxBackend(fallback=_WtypeWithFallback())`; `TmuxBackend` :260-329
resolves the pane PER CALL (`_pane()` :287-293 → `focus.focused_tmux()`), `type_text` = `tmux load-buffer -` + `tmux paste-buffer
-d -t <pane>` (fallback keystrokes when no pane), `press_backspace` = `tmux send-keys -t <pane> BSpace...`.
`config.py`: `OutputConfig` :245-327 — `backend="tmux"` → `"auto"` at :275-276 (allowed set :277-280). `config.toml` `[output]`
:49-56 (comment :51 advertises the router; legacy "tmux" → "auto"). `daemon.py`: `_tmux_seed_probe()` :1234-1246, ctor kwarg
`seed_probe=None` :1269, `self._seed_probe = seed_probe if seed_probe is not None else (_tmux_seed_probe if backend=="auto" else
None)` :1547-1550, `start()` :4482 / `toggle()` :4506 → `_start_probed` :4542-4563 (plain arms seed from the pane; unconfirmed →
re-arm unseeded). `ctl.py`: `_hotkey_nvim` :708-741 (tmux-with-nvim-command guard only :723-725; generic → `None` :726 → main
falls back to `toggle` :830); help epilog :611-650 says "every other window is a plain toggle (tmux paste + pane seed, or keystrokes)".
`hotkey.lua`: `M.PIN_WINDOW_S` :101, `M.hotkey()` :103-146 — Normal mode = `startinsert` + InsertEnter pin :123-145 (header :17-22
documents the relaxation). `ui_test.lua`: static do-not-adopt tripwire — forbidden token `startinsert` :95, `ALLOW["hotkey.lua"]`
:112-120, vector assertions :200-202 (hotkey.lua MUST contain startinsert). `doc/voice_typing.txt` :64-65 documents Normal mode.
Tests pinning current behaviour: tests/test_config.py :480/:487/:494; tests/test_typing_backends.py :205-:246; tests/test_focus.py
:26-:195 (no wrapped-line / wide-char / two-client cases); tests/test_daemon_focus_seed.py :31-:71; tests/test_voicectl_hotkey.py
:44-:107 (`test_no_nvim_focused_is_exactly_toggle` :44-52 pins the generic→toggle fallback).

## PRD facts that bind the design (PRD.md — requirement source, never edit it)
- Header line 5 "Current output scope (supersedes Rev 4)": no app-specific output path selected from compositor/terminal/tmux
  focus; `output.backend` selects only a low-level injector or disables injection; **legacy `backend="tmux"` loads as `"ydotool"`,
  with no tmux operations**.
- §4.8.1 A: do not read selection contents, text after the caret, chat history, **terminal output**, or other buffers for the
  seed; ordinary starts do not inherit an editor seed. §4.8.1 D: Neovim "Start refuses non-insert mode in v1".
- README.md :249-251 and integrations/neovim/README.md :511-515 already promise: Normal-mode press refused visibly, no mode
  change; a focused nvim that cannot answer is an error, never a blind keystroke toggle.

## Decisions (architect)
1. **Keep the router as an explicit, non-recommended opt-in.** It is the repo owner's own post-plan commit (a20ff83,
   2026-12-16) and the hunt's own fixes for BUG-002/003/007/008 presuppose it stays. What MUST change to satisfy the PRD text
   for the ordinary path: (a) legacy `"tmux"` → `"ydotool"` (never TmuxBackend); (b) the pane seed — which reads terminal
   output — is OFF by default and only enabled by a new explicit key `output.tmux_pane_seed = true` (requires
   `backend="auto"`); (c) README stops recommending/promise-language. The remaining header contradiction (an opt-in router that
   the PRD header does not admit) is an OPEN ITEM for the PRD owner (see decisions file) — do not edit PRD.md.
2. **BUG-002 fix** — capture PHYSICAL rows (`tmux capture-pane -p -t <pane>`, no `-J`) so `#{cursor_y}` addresses the caret's
   row, and cut the caret row by CELL columns (display width via `unicodedata`: East-Asian W/F = 2, combining marks and
   format chars (Cf) = 0, tab = to the next multiple of 8; a wide char straddling the caret column is included). Never include
   text after the caret. `tmux` is addressed through the daemon's own environment (`TMUX` or the default socket) — tests must
   pin a private server (`focus._run(..., env=...)` accepts an env) or fake `_run`; never let a test reach the user's server.
3. **BUG-003 fix** — never guess. New `focus.tmux_focus(window=None, fronts=None) -> (state, front)` with state ∈
   {"none","single","ambiguous"} (all attached clients whose `client_pid` descends from the window pid); `focused_tmux()`
   becomes a wrapper returning the front only when "single". Consequences: `TmuxBackend._pane()` → None on ambiguity →
   keystroke fallback into the focused window (keystrokes reach the focused split, which is the right target);
   `voicectl hotkey` refuses with an error. New `focus.descendants(ancestor) -> set[int]` (ONE /proc pass building a ppid map,
   then BFS — cheaper than per-pid upward walks) and `focus.nvim_processes(window_pid) -> list[int]` (descendants whose comm
   starts with "nvim"). `resolve()` returns `Surface(kind="ambiguous", detail=<fixed, text-free description>)` when >1 tmux
   client OR >1 nvim process sits under the focused window pid, and `Surface(kind="nvim-unreachable", ...)` when exactly one
   nvim descendant publishes no socket. `Surface` gains `detail: str | None = None` (default keeps existing constructors valid).
4. **BUG-007 fix** — `ctl._hotkey_nvim` handles `kind == "nvim-unreachable"` and `kind == "ambiguous"` with fixed error
   strings + new `_HOTKEY_HINTS` entries; never `toggle`. `generic` (no nvim process under the window) still toggles.
5. **BUG-008 fix** — `hotkey.lua` Normal mode: `vim.notify` WARN + `return "refused: unsupported_mode"`; delete the
   startinsert/InsertEnter pin and `M.PIN_WINDOW_S` if unused; make `ui_test.lua` assert hotkey.lua contains NO `startinsert`
   (drop the ALLOW entry) and add a behavioural Normal-mode test (stubbed `vim.api.nvim_get_mode`, fake `actions`) asserting no
   mode change and no start; `_HOTKEY_HINTS["unsupported_mode"]` → "Insert mode only" wording.

## Doc lines each subtask must touch (Mode A)
`config.toml` [output] comment (:51) + new key; `ctl.py` epilog; `README.md` :213-262 (title :213, table :219-223, seed
paragraph :246-248, hotkey paragraph :249-251) and :521 (backend list); `integrations/neovim/README.md` :503-515;
`integrations/neovim/doc/voice_typing.txt` :54-69.

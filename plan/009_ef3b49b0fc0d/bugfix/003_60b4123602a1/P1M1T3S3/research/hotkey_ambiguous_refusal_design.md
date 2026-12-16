# voicectl hotkey refuses an ambiguous focus target — research notes (P1.M1.T3.S3)

## 1. On-disk state (HEAD, this session)
- `voice_typing/focus.py` (S1, landed): `Surface(kind, window, tmux, nvim, detail=None)` frozen dataclass
  (:405-415); `resolve()` returns `Surface("ambiguous", window, None, None, detail="tmux")` when
  `tmux_focus()` is `'ambiguous'` (:424-425) and `detail="nvim"` when >1 nvim process sits under the
  window pid (:439). `detail` is a fixed text-free CODE. `'nvim-unreachable'` appears only in
  docstrings (2x) — the kind itself is T4.S1's; this task must NOT add handling for it.
- `voice_typing/ctl.py`: `_HOTKEY_HINTS` :698-705 (3 keys); `_hotkey_nvim` :708-741 — `kind != "nvim"`
  → `None` except the tmux-with-nvim-command guard → so an `ambiguous` surface blind-toggles TODAY;
  `main` hotkey branch :821-835: prints `voice-typing: nvim: {reply}`; `startswith(("error","refused"))`
  → hint by substring `key in reply` → `_notify(summary, hint, critical)` → return 1; else `cmd = "toggle"`.
- `tests/test_voicectl_hotkey.py` (114 lines, **10 passed** baseline): `_wired(monkeypatch, surface,
  reply)` :22-41 patches `ctl._default_control_socket_path`, `ctl._send_command_with_loading_hint`
  (recorder `sent`), `ctl.send_command` (pytest.fail), `ctl._notify` (recorder `notes` of
  `(summary, body, urgency)`), and `focus.resolve` + `focus.nvim_call` (recorder `calls`). Tests :44-:107
  assert only SUBSTRINGS of stdout (`"nvim: start"`, `"did not answer"`, `"no voice-typing client
  registered"`) and the notification tuples.
- No `.prd/checks.json` → the item's pytest command is the only gate. S2 (parallel) edits
  `typing_backends.py` + `tests/test_typing_backends.py` — disjoint.

## 2. Decisions
- D1 The refusal is produced in `_hotkey_nvim` as a plain `error: ` string (the item's contract) and
  flows through main's EXISTING error branch (hint by substring, notify, exit 1). One new hint key
  `"ambiguous focus"` is a substring of both messages and collides with no existing key/message.
- D2 Two fixed, text-free messages (`_AMBIGUOUS_FOCUS['tmux'|'nvim']`) + a default for an unknown
  `detail` (defensive; S1 only emits those two). The nvim variant qualifies "plain toggle" with "only in
  Insert mode": a blind toggle into a Normal-mode nvim is exactly the BUG-007 hazard this router refuses.
- D3 Stdout label rule (1 line in main): nvim's own reply keeps `nvim: `; a router-side refusal (starts
  with `error: `) is printed WITHOUT the label — otherwise a tmux ambiguity is announced as
  "voice-typing: nvim: error: ambiguous focus: several tmux clients…". Existing tests stay green (they
  pin `nvim: start/stop` and bare substrings of the router errors). The desktop notification — what a
  hotkey user actually sees — already carries the accurate text (`removeprefix("error: ")`).
- D4 Placement: the `ambiguous` branch is the FIRST check after `focus.resolve()` (inside the try, so a
  router crash still degrades to toggle — pinned by :94). T4.S2 adds its `nvim-unreachable` branch there.
- D5 DOCS: docstring of `_hotkey_nvim` + the hotkey comment in main only; README is T6.S1's.

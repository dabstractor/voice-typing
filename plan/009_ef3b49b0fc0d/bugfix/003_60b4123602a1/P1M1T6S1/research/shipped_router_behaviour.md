# P1.M1.T6.S1 research — shipped router behaviour vs. documentation (HEAD ad219d2)

Docs-only item. Sources: `git log` (T1–T4 committed), config.py / focus.py / typing_backends.py /
ctl.py / daemon.py / config.toml greps, README.md :104-106/:158-160/:213-251/:521,
integrations/neovim/README.md :24-27/:503-515, architecture/focus_router.md, P1M1T5S1/PRP.md.

## Shipped behaviour the docs MUST state (verified in code)

| Fact | Code anchor | README.md says | nvim README says |
|---|---|---|---|
| legacy `backend="tmux"` loads as `"ydotool"`, no tmux ops | config.py:251, :279-284 | :521 "load as `"auto"`" — WRONG | — |
| `output.tmux_pane_seed` bool, default `False`; `true` requires `backend="auto"` else `ValueError`; non-bool rejected | config.py:266, :336-341, :347-352; config.toml:56 | absent from tunables table; :246-248 "runs the tmux seed probe on every plain start/toggle" — WRONG; :104-106 "tmux paste + pane seed" — WRONG; :222 "cut at the pane cursor" (imprecise) | :513 "tmux paste + pane seed via output.backend = "auto"" — WRONG |
| seed probe armed only when `backend == "auto" and tmux_pane_seed` | daemon.py:1545-1553, `_tmux_seed_probe` :1234, `_start_probed` :4550 | — | — |
| seed = PHYSICAL rows (`capture-pane -p -t`, no `-J`), caret row cut by cell column, never after the caret | focus.py:273-288 (`tmux_text_before_caret`) | :222, :246 | — |
| two tmux clients under one window pid → `Surface("ambiguous", detail="tmux")`; TmuxBackend `_pane()` → None → keystroke fallback + ONE WARNING per transition | focus.py:206 (`tmux_focus`), :420-428; typing_backends.py:299-322 | not documented | not documented |
| two nvim processes under one window pid → `Surface("ambiguous", detail="nvim")`; hotkey refuses `error: ambiguous focus: several nvim processes share this window; focus exactly one (its own window) or use plain toggle only in Insert mode` | focus.py:443; ctl.py:712-722, :753-754 | not documented | not documented |
| socket-less nvim → `Surface("nvim-unreachable")` → refused with restart hint, never toggle | focus.py:452; ctl.py:745-755 | :250-251 correct (now also true for bare/GUI nvim) | :514-515 correct (T4.S2) |
| Insert-only hotkey (T5.S1 in flight) | hotkey.lua | :249 "by its own pin-first rule" — pin is deleted by T5.S1 | :512 correct |

ctl.py epilog (:626-630) and config.toml :51/:56 are ALREADY aligned (T1.S1/T3.S3) — not this item's files.

## Validation facts
- No test reads README.md or integrations/neovim/README.md (`grep -l README.md tests/*.py` → only
  tests/pi_wrapper_smoke.py, the Pi README). Gates are greps + hermetic code probes:
  `tests/test_config.py` (legacy mapping, tmux_pane_seed), `tests/test_voicectl_hotkey.py`
  (:126-167 ambiguous / socket-less refusals).
- `grep -c recommended README.md` = 1 (the :521 row only) → 0 after the edit.
- `grep -ci pin hotkey.lua` = 20 at HEAD ad219d2 → T5.S1 had NOT landed when this PRP was written;
  the "pin-first rule" reword is conditional on T5.S1 landing.

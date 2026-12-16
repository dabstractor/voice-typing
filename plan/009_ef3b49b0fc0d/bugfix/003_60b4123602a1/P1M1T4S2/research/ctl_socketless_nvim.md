# Research — P1.M1.T4.S2: ctl refuses a socket-less focused nvim (BUG-007)

- Sibling T4.S1 contract: `focus.resolve()` returns `Surface("nvim-unreachable", window, None, None, detail="no socket")`
  when exactly one nvim process sits under the focused window pid and no client socket exists.
- ctl.py `_hotkey_nvim` :726-765: after `resolve()`, `ambiguous` is checked first (:744), then
  `if surface.kind != "nvim":` → only `tmux` with "nvim" in `tmux.command` errors (:747-750); every other
  non-nvim kind (incl. today's `generic` = the socket-less nvim) hits `return None` (:751) → main :864 `cmd = "toggle"`.
- Call site :852-864: non-None reply is printed; `reply.startswith(("error","refused"))` → hint = first
  `_HOTKEY_HINTS` (:698-706) value whose KEY is a substring of the reply → `_notify(title, hint, urgency="critical")`
  → `return 1`. Key `"no voice-typing client registered"` → "This nvim was opened before the voice-typing plugin was
  installed: restart it (or run :lua require('voice_typing').setup{})."
- tests/test_voicectl_hotkey.py: `_wired(monkeypatch, surface, reply="start")` :24 → `(sent, calls, notes)`;
  `test_no_nvim_focused_is_exactly_toggle` :51-54 (generic → `sent == ["toggle"]`); template
  `test_nvim_without_its_client_is_named_not_blind_typed` :88-90 (`main(["hotkey"]) == 1`, `sent == []`).
- Docs: README.md :249-251 already promises the behavior (no edit; router docs are T6.S1's).
  integrations/neovim/README.md :514-515: "A focused nvim that cannot answer is an error (`exit 1`)" — clause
  reads as "did not answer"; widen to name the socket-less case.
- No .prd/checks.json → the agent's own loop is the only gate. Verify: `timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q`.

# Research — BUG-003: chooser hints include `vocab` (P1.M2.T2.S1)

The PRP (../PRP.md) is the runbook. This note pins the live reproduction, the exact
edit sites, the pinned tests that must stay green, and the test plan.

## 1. The defect (BUG-003, Minor) — REPRODUCED LIVE at HEAD

```
$ XDG_RUNTIME_DIR=/nonexistent .venv/bin/voicectl frobnicate
voicectl: invalid command 'frobnicate'; choose from toggle, hotkey, start, toggle-block,
toggle-stream, start-block, start-stream, stop, status, quit, cancel, session, recover   ← 13 names
$ XDG_RUNTIME_DIR=/nonexistent .venv/bin/voicectl            # (no command)
voicectl: a command is required; choose from <same 13 names>
$ .venv/bin/voicectl --help | grep -A4 "positional arguments"
  cmd   toggle | hotkey | start | stop | status | quit | cancel | session | recover |
        toggle-block | toggle-stream | start-block | start-stream | vocab (14 commands …)   ← 14
```
Both runtime chooser hints omit `vocab` while `--help` (the README's "generated source
of truth") advertises 14. A user who mistypes the vocab verb (`voicectl vocb list`) is
shown a chooser that does not contain the command they need.

## 2. Root cause (verified)

- `voice_typing/ctl.py:111-125` — `_COMMANDS` is a 13-name tuple; **`vocab` is
  DELIBERATELY excluded** because the vocab group is daemon-less and intercepted in
  `main()` at :1036 (`if argv and argv[0] == "vocab": return _run_vocab(...)`) BEFORE
  the top-level parse / socket resolution (comment :1026-1035). The exclusion note the
  item cites (~795-801 in the item's numbering; here :1026-1035) says the pinned tests
  hold the tuple exact.
- Both chooser strings are built from `', '.join(_COMMANDS)`:
  - :1049 `f"voicectl: a command is required; choose from {', '.join(_COMMANDS)}"`
  - :1054 `f"voicectl: invalid command {cmd!r}; choose from {', '.join(_COMMANDS)}"`
  both followed by `return _EX_USAGE` (64), printed to `sys.stderr`.
- `--help`'s `cmd` positional (:699-710) hardcodes 14 names ending in `vocab`.

## 3. The pinned tests that FORBID touching `_COMMANDS` (tests/test_voicectl.py)

- :496 `test_help_surfaces_list_all_commands` — `set(ctl._COMMANDS) == commands` (13).
- :548 `test_cancel_in_commands_docstring_and_epilog` — the EXACT 13-tuple
  `assert ctl._COMMANDS == ("toggle", "hotkey", "start", "toggle-block", "toggle-stream",
  "start-block", "start-stream", "stop", "status", "quit", "cancel", "session", "recover")`.
- :531 `test_help_cmd_usage_line_lists_all_14_commands` — already iterates
  `(*ctl._COMMANDS, "vocab")` to check the help line. **This is the exact expression the
  item names** — the fix generalizes it into a module constant.
- All three pass at HEAD (verified: `3 passed`).

## 4. The fix (item LOGIC, verified against the code)

Introduce ONE chooser tuple right after `_COMMANDS` (module level):
```python
# BUG-003 (P1.M2.T2.S1): the runtime chooser hints list the SAME 14 commands as --help's
# usage line. `vocab` is the daemon-less group (intercepted in main() before _COMMANDS is
# consulted), so it is NOT in _COMMANDS — which the pinned tests hold exact — but a user
# who mistypes the vocab verb must still be shown it. Single source for both hints.
_CHOOSER: tuple[str, ...] = (*_COMMANDS, "vocab")
```
and use `', '.join(_CHOOSER)` at BOTH print sites (:1049, :1054). `_COMMANDS` is
UNTOUCHED; the `if cmd not in _COMMANDS` gate (:1046) is UNTOUCHED (the alias remap +
validation still key off `_COMMANDS` — `vocab` never reaches it because :1036 intercepts
it first); rc=64 and stderr unchanged.

## 5. Tests (tests/test_voicectl.py — mirror the :77 / :1144-1169 usage-error idiom)

Use `monkeypatch.setenv("XDG_RUNTIME_DIR", "/nonexistent")` (the existing usage-error
tests' pattern — no socket touched) + `capsys`. No existing test pins the chooser string
(verified by grep: no `choose from` / `a command is required` / `invalid command`
assertions in tests/test_voicectl*.py), so these are additive:

1. `test_invalid_command_chooser_lists_all_14_including_vocab` — `ctl.main(["frobnicate"])
   == 64`; `out == ""`; `err` contains `invalid command 'frobnicate'` and EVERY name in
   `(*ctl._COMMANDS, "vocab")`; the `choose from` list has exactly 14 comma-separated
   names and ENDS with `vocab`.
2. `test_missing_command_hint_lists_all_14_including_vocab` — `ctl.main([]) == 64`;
   `out == ""`; `err` contains `a command is required`; same 14-name/ends-with-vocab check.
3. `test_chooser_matches_help_usage_line` — the chooser set == the names in the `cmd`
   positional's help line (the README's "generated source of truth") — ties the two
   surfaces so they cannot drift again.
4. `test_commands_tuple_unchanged_by_chooser` — `ctl._COMMANDS` still has 13 names and
   `"vocab" not in ctl._COMMANDS`; `ctl._CHOOSER[-1] == "vocab"` and
   `len(ctl._CHOOSER) == 14`.
5. Keep :496/:517/:531/:548 green UNEDITED (they are the guard rails, not the fix).

## 6. Scope boundary

- Parallel **P1.M2.T1.S1** (BUG-002) edits only `_run_vocab`'s list branch (~:863-864,
  `store.listing()` before the header) + its own additive tests. This task edits the
  `_COMMANDS` neighborhood (:111-125 → add `_CHOOSER` right after) and the two chooser
  print sites (:1049/:1054) + its own tests. Disjoint regions of ctl.py — git merges cleanly.
- **P1.M2.T3.S1** (BUG-004) will remove the redundant `format_usage()` in `parse_argv`
  (~:749-757) — a different region again; do NOT touch `parse_argv`.
- No README edit (README.md:51 already documents the full list; the stderr text is not
  documented verbatim). No change to `--help`, `_COMMANDS`, the alias map, or the vocab
  interception.

## 7. Tooling

`timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py -q` (bash tool ≥180 s);
field check: `XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl frobnicate; echo $?`
→ 64 with `vocab` in the chooser. Full paths (zsh aliases).

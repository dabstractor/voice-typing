# Cancel rewind (BUG-004), voicectl exit codes (BUG-009), hermetic sweep (BUG-006)

## BUG-004 — `VoiceTypingDaemon.cancel()` daemon.py:2968-3022
- No parameters → cannot tell the evdev Backspace gesture from the socket command. :3003 `tail_len = self._pending_tail_len()`
  (:2694-2707), :3004 `n = max(tail_len - 1, 0)` ("the keystroke already deleted 1 char"), :3005-3006 raw
  `self._backend.press_backspace(n)`, then suppress/abort (`_cancel_suppress_final`, `host.cancel()`), `_reset_stream_after_cancel()`
  :2709-2719, `note_cancel()`.
- Callers (only two): evdev — `key_listener.py` `parse_key_event` :82-96 (`KEY_BACKSPACE` value 1 → `BACKSPACE_PRESS`, modifiers
  skipped) → `_pump_events` :207-231 calls `cancel_cb()` :228 → `daemon._on_cancel_backspace` :2767-2776 (wired `cancel_cb=`
  :1592) → `self.cancel()`; socket — `ControlServer._dispatch` :5525-5528 `return self._daemon.cancel()` (`voicectl cancel`).
- `StreamingOutput.reset_after_cancel` :334-356: `_tail=""`, `_suppressed=True` :348, `_pending_leading_space=True if had_tail
  and _append_space` :353-354; comment :349-350 repeats the −1 assumption.
- Tests: tests/test_daemon.py `_FakeStream(tail_len=)` :4750-4763, `_make_cancel_daemon` :4766-4776,
  `test_cancel_with_pending_tail_presses_len_minus_1` :4779-4789 (tail 8 → `("bs",7)`), `test_cancel_len_1_tail_issues_no_backspace`
  :4808-4814. In-process socket pattern: `daemon.ControlServer(d)` + `srv._dispatch(json.dumps({"cmd":"cancel"}))` (~:4710).
  NOTE: the hunt's repro used an ad-hoc `Screen` backend; no such class exists in the suite — build the new test on
  `_make_cancel_daemon` + `_FakeStream`/`_FakeBackend`.
- Decision: `cancel(self, *, keystroke_deleted_char: bool = True)`; `_dispatch` passes `False` → `n = len(tail)`; evdev path
  unchanged (−1). Fix docstring :2971-2973 and the streaming comment :349-350. README.md :371-:394 (−1 rationale :374-375,
  keybind fallback :391-394 "runs the identical cancel path") gets one clarifying sentence (Mode A). PRD acceptance #12 is the
  contract: with evdev unavailable `voicectl cancel` performs the same rewind.

## BUG-009 — argparse exit 2 leaks
- `ctl.main` :744: `args = _build_parser().parse_args(argv)` :773 → argparse `SystemExit(2)` escapes for an unknown option
  (`status --bogus`) or a 3rd positional (`vocab add x`, `recover <id> extra`); `--help` exits 0 through the same seam.
  Manual 64s exist only AFTER parsing (:779-815). Exit 2 is reserved for daemon-not-running (:833-839 XDG unset; :907-911 OSError).
- Existing exit-code tests (tests/test_voicectl.py, in-process `ctl.main([...])`): 64 — :77, :308, :315, :726, :837; 2 — :86-95,
  :284, :291, :300. None exercise argparse-level errors.
- Decision: one helper `parse_argv(parser, argv) -> Namespace | None` that catches `SystemExit`: code 2 → print the parser usage
  + a fixed "usage error" line to stderr and signal 64; code 0 (`--help`) propagates (`raise`). Apply at :773. The new `vocab`
  command group (M4) must reuse the same helper for its own sub-parser. Docstring :612-614 and `--help` description stay truthful.

## BUG-006 — heavy imports leak into the pytest process
- `voice_typing/cuda_check.py`: all heavy imports are function-local — `import ctranslate2` :77 (`_cuda_device_count`) and :92
  (`_ctranslate2_version` :89-95), `import torch` :104 (`_torch_cuda_available` :98-107). `_main()` :145-~170 calls
  `_cuda_device_count` :159, `_ctranslate2_version` :161, `_torch_cuda_available` :163, `_verdict` :164.
- `tests/test_cuda_check.py`: no fixtures/sentinels. `test_main_cuda_prints_verdict...` :58-72 patches all three probes;
  `test_main_cpu_verdict_exit_1_and_tiny_en` :74-85 patches ONLY `_cuda_device_count` + `_torch_cuda_available` → the real
  `_ctranslate2_version` imports ctranslate2 (and, on this install, torch) in-process. Header :6-9 claims hermetic.
- Victim: `tests/test_native_editor_harness.py` `_HEAVY=("torch","ctranslate2","RealtimeSTT")` :56; assertion :142-143 in
  `test_seeded_start_over_budget_applies_via_real_tokenizer` :131-148 (skipped without the cached tokenizer.json). It is the
  only in-process torch assertion; `.github/workflows/native-editor-hermetic.yml` runs neither file (CI is not the gate — the
  whole-directory sweep is). AGENTS.md states test_cuda_check is hermetic.
- Decision: an autouse fixture in tests/test_cuda_check.py that blocks heavy imports by construction
  (`monkeypatch.setitem(sys.modules, name, None)` for torch / ctranslate2 / faster_whisper — a `None` entry makes `import x`
  raise ImportError), plus patch `_ctranslate2_version` in the CPU test like its sibling. Keep the harness assertion strict (with
  the pollution gone it is meaningful again). Prove with the whole-directory sweep (see system_context.md for the command).

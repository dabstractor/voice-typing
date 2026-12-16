# Research: socket cancel rewinds the full pending tail (P1.M2.T1.S1 / BUG-004)

## 1. The bug (verified at HEAD; baseline `tests/test_daemon.py -k cancel` = 15 passed)

`VoiceTypingDaemon.cancel(self) -> dict` (daemon.py:2968-3022) takes no args and at :3004 hardcodes
`n = max(tail_len - 1, 0)  # the keystroke already deleted 1 char`. That assumption holds ONLY for
the evdev gesture (`_on_cancel_backspace` :2767+, fed by key_listener.py). The socket command
(`ControlServer._dispatch` ~:5525 `return self._daemon.cancel()`, i.e. `voicectl cancel` — the
documented evdev-free keybind fallback, README :391-394 / PRD acceptance #12) has NO keystroke, so
`len-1` leaves the FIRST character on screen while the engine resets its tail to empty: the re-said
sentence fuses onto the stray char ("hgoodbye all"). For a 1-char tail n=0 → the char stays AND
belief desyncs (the Rev-3 defect class). `test_cancel_with_pending_tail_presses_len_minus_1`
(:4779) pins −1 by modelling the keystroke, so the suite is green while the fallback malfunctions.

## 2. The fix (contract)

```python
def cancel(self, *, keystroke_deleted_char: bool = True) -> dict:
    ...
    tail_len = self._pending_tail_len()
    n = max(tail_len - (1 if keystroke_deleted_char else 0), 0)
```
- Default `True` → the evdev path (`_on_cancel_backspace`) is byte-identical (still −1).
- `_dispatch`'s cancel branch calls `self._daemon.cancel(keystroke_deleted_char=False)` → full
  `len(tail)` rewind. Only these two call sites exist (grep-verified in the contract).
- Docstring (:2971-2973) rewritten: the subtraction applies to the GESTURE only; the socket path
  (no keystroke) rewinds the whole pending fragment. streaming.py `reset_after_cancel` comment
  (:349-350 "one char into the erased fragment (the physical backspace's compensation)") corrected
  to cover both paths — the `_lead_sep`/suppression BEHAVIOR is unchanged (a fresh fragment still
  must not fuse; for the socket path the cursor sits exactly at the fragment's start).

## 3. Tests (existing fakes only: `_make_cancel_daemon` :4766, `_FakeStream(tail_len=)` :4750,
   `_FakeBackend` `.typed == [("bs", n)]`, in-process `daemon.ControlServer(d)` + `srv._dispatch(json.dumps({'cmd':'cancel'}))` ~:4710)

- KEEP `test_cancel_with_pending_tail_presses_len_minus_1` as the GESTURE case (default arg) +
  `test_cancel_len_1_tail_issues_no_backspace` (gesture, tail 1 → no bs).
- NEW socket tests via `_dispatch` (no keystroke modelled):
  (a) tail_len=9 → `d._backend.typed == [("bs", 9)]`, `d._stream.reset_calls == 1`, reply `ok` +
      `listening` True, `fb.finals == []`.
  (b) tail_len=1 → `[("bs", 1)]` — the stray-char/belief-desync case is gone.
  (c) tail_len=0 over the socket → `[()]` no backspace (idempotent no-op preserved), ok reply.
  (d) direct `d.cancel(keystroke_deleted_char=False)` == the socket result (the kwarg is the seam);
      `d.cancel()` (default) still −1 (gesture preserved at the API level too).
  (e) busy path unchanged: a native owner holding the mic → `{"ok": False, "busy": True, ...}` with
      no backend call, regardless of the flag.

## 4. Docs (Mode A)

- README :374-375 (the −1 sentence) and :391-394 (the fallback bullet): add one sentence — "the
  socket/keybind path issues no keystroke, so it rewinds the whole pending fragment."
- daemon.py `cancel()` docstring + streaming.py `reset_after_cancel` comment.
- Contract OUTPUT: the cancel contract is documented in P1.M5.T1.S1 (the changeset doc task) —
  this task only fixes the two README sentences + the code comments.

## 5. Scope + parallel

- Files: `voice_typing/daemon.py` (signature + one expression + `_dispatch` call + docstring),
  `voice_typing/streaming.py` (comment only — NO behavior change), `tests/test_daemon.py`
  (additive socket-path tests), `README.md` (two sentences).
- Parallel P1.M1.T6.S1 (Implementing): README.md router-behaviour alignment (BUG-001/003 docs) +
  the Neovim README — it edits README too but the ROUTER sections (~:213-262, :521), not the
  cancel lines (:374-375, :391-394). Disjoint regions; re-read README before editing (it may have
  shifted) and touch only the two cancel sentences.
- Sibling P1.M2.T2.S1 (BUG-009, ctl.py parse_argv): separate file. `_pending_tail_len` /
  `_reset_stream_after_cancel` unchanged.
- Verify: `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no` (bash 560;
  0 failed — the G1 CPU addendum's legacy reds were closed in an earlier round; if any FAILED
  names appear they must be the documented set, none new).

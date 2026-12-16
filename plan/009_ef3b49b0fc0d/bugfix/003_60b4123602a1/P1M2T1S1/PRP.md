# PRP — P1.M2.T1.S1 (BUG-004): `cancel(keystroke_deleted_char=…)` — full rewind for the socket path, −1 for evdev

## Goal

**Feature Goal**: Fix **BUG-004** (Major): `VoiceTypingDaemon.cancel()` (daemon.py:2968) hardcodes `n = max(tail_len - 1, 0)` because it assumes the physical Backspace keystroke already deleted one character — true only for the evdev gesture. The socket command (`voicectl cancel` — the documented evdev-free keybind fallback: PRD acceptance #12, README :391-394) has no keystroke, so it always leaves the FIRST character of the cancelled fragment on screen while the engine resets its tail to empty (the re-said sentence fuses: "hgoodbye all"; a 1-char tail belief-desyncs). Give `cancel()` a keyword-only `keystroke_deleted_char: bool = True`; the socket dispatch passes `False` → a **full `len(tail)` rewind**; the evdev path is unchanged (still −1).

**Deliverable** (4 files, TDD):
1. `tests/test_daemon.py` — KEEP `test_cancel_with_pending_tail_presses_len_minus_1` (now documented as the GESTURE case) + `test_cancel_len_1_tail_issues_no_backspace`; ADD socket-path tests via `ControlServer(d)._dispatch(json.dumps({'cmd':'cancel'}))` (the in-process pattern ~:4710) using the existing `_make_cancel_daemon` / `_FakeStream(tail_len=)` / `_FakeBackend` fakes.
2. `voice_typing/daemon.py` — `def cancel(self, *, keystroke_deleted_char: bool = True) -> dict`; `n = max(tail_len - (1 if keystroke_deleted_char else 0), 0)`; `_dispatch`'s cancel branch → `self._daemon.cancel(keystroke_deleted_char=False)`; docstring rewritten (the −1 is the GESTURE's compensation; the socket path rewinds the whole fragment).
3. `voice_typing/streaming.py` — the `reset_after_cancel` comment (:349-350) corrected for both paths (comment ONLY; behavior unchanged).
4. `README.md` — one sentence at :374-375 and :391-394: the socket/keybind path issues no keystroke, so it rewinds the whole pending fragment (Mode A).

**Success Definition**:
- (a) Socket path: `_FakeStream(tail_len=9)` + `srv._dispatch('{"cmd":"cancel"}')` → `d._backend.typed == [("bs", 9)]`, `reset_calls == 1`, reply `ok` + `listening: True`, `fb.finals == []`.
- (b) Socket path, `tail_len=1` → `[("bs", 1)]` (no stray char, no belief desync); `tail_len=0` → no backspace (idempotent no-op preserved).
- (c) Gesture path byte-identical: `d.cancel()` (default) with `tail_len=8` → `[("bs", 7)]`; `tail_len=1` → `[]` (the existing tests stay green, unedited).
- (d) The native-owner busy reply (`ok: False, busy: True`) is unchanged and side-effect-free for both paths — **pinned by test, not inspection**: the existing `tests/test_editor_session.py::test_cancel_is_busy_without_side_effects_under_native_owner` (a real `reserve_native` owner; `d.cancel()` default/gesture path) stays green, AND the NEW `test_socket_cancel_under_native_owner_is_busy_with_no_side_effects` (live owner stubbed at the daemon's own `_native_owner_live_locked` seam; `_socket_cancel(d)` + `d.cancel(keystroke_deleted_char=False)` with a 9-char pending tail) asserts the busy reply with `d._backend.typed == []` and `d._stream.reset_calls == 0`.
- (e) `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no` → 0 failed (baseline `-k cancel` 15 passed); only the 4 files changed.

## User Persona

**Target User**: the user who binds a non-Backspace key (or any compositor bind) to `voicectl cancel` because evdev is unavailable/unreadable — the README-documented fallback. **Use Case**: mid-dictation, press the bind → the whole tentative fragment is erased, the buffered audio dropped, the mic stays hot; say the sentence again. **Pain Points Addressed**: today the first character survives every socket cancel and fuses onto the next utterance; a 1-char fragment is never erased while the engine believes the screen is clean.

## Why

- **PRD acceptance #12** ("with evdev unavailable, `voicectl cancel` performs the same rewind over the socket") and README :391-394 document the fallback; the code makes it malfunction. The −1 was right for the gesture and wrong for everything else because the entry point could not tell them apart.
- **Rev-3 accounting invariant**: a rewind must leave screen and engine belief identical; the socket path's `len-1` is exactly the desync class Rev 3 was written against.
- **Minimal, contract-preserving fix**: a keyword-only flag defaults to the gesture semantics, so the evdev path, the busy path, the suppression/abort machinery (`_cancel_suppress_final`, `host.cancel()`, `_reset_stream_after_cancel`) and every existing test are untouched; only the socket dispatch opts into the full rewind.

## What

One keyword argument threaded from the one socket call site; comment/docstring/README alignment. No public config or wire change (the `cancel` request/response shape is unchanged).

### Success Criteria

- [ ] `cancel(self, *, keystroke_deleted_char=True)`; `n = max(tail_len - (1 if keystroke_deleted_char else 0), 0)`.
- [ ] `ControlServer._dispatch` cancel branch passes `keystroke_deleted_char=False`; the evdev caller passes nothing (default).
- [ ] Socket tests: tail 9 → bs 9; tail 1 → bs 1; tail 0 → no bs; ok + listening reply; no final recorded; reset once.
- [ ] Gesture tests unchanged and green (bs 7 for tail 8; none for tail 1).
- [ ] Docstring + streaming comment + README sentences updated; full `test_daemon.py` 0 failed; only the 4 files changed.

## All Needed Context

### Context Completeness Check

_Pass_. The `cancel()` body (verbatim), both call sites, the exact expression, the test fakes and the in-process socket pattern, the README lines, the streaming comment, and the baseline (15 passed) are all captured below + in the research note.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M2T1S1/research/socket_cancel_full_rewind.md
  why: "§1 the bug (both call sites; why −1 is gesture-only). §2 the fix + docstring/comment plan. §3 the five
        socket/gesture tests. §4 docs. §5 scope incl. the README overlap with the parallel router-docs task."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/cancel_cli_and_suite.md
  why: "§BUG-004 (lines 3-6): 'No parameters → cannot tell the evdev Backspace gesture from the socket command'
        with the exact :3003-3006 anchors."
- file: voice_typing/daemon.py
  why: "cancel() @2968: docstring :2971-2973 states the subtraction; body @3003-3006 `tail_len = self._pending_tail_len()`;
        `n = max(tail_len - 1, 0)`; `if n > 0: self._backend.press_backspace(n)`; then suppress/abort/reset (unchanged).
        Callers: `_on_cancel_backspace` @2767 (evdev, keep default) and `ControlServer._dispatch` cancel branch (~:5525,
        `return self._daemon.cancel()`) — pass False there. `_pending_tail_len` @2694 and `_reset_stream_after_cancel`
        @2709 are UNCHANGED."
  critical: "Keyword-only + default True: the evdev path must stay byte-identical. Change ONLY the n expression
             and the dispatch call; the busy gate, suppression window, host.cancel and reset are untouched."
- file: tests/test_daemon.py
  why: "_FakeStream(tail_len=) @4750 (pending_tail_len + reset_after_cancel counting reset_calls); _make_cancel_daemon @4766
        (armed, in-flight, fake host); _FakeBackend .typed records ('bs', n); in-process socket pattern `srv = daemon.ControlServer(d)`
        @4710; gesture tests @4779 (bs 7 for tail 8) and @4808 (tail 1 → none). Busy-branch coverage: there is NO
        cancel-busy test in this file — use the daemon's own seam `monkeypatch.setattr(d, "_native_owner_live_locked",
        lambda: True)` (@6316, the BUG-005 start-context test's pattern) for the new socket-path busy test; the
        gesture-path twin already exists in tests/test_editor_session.py:157 (real reserve_native owner)."
- file: voice_typing/streaming.py
  why: "reset_after_cancel comment @349-350 ('The cursor now sits one char into the erased fragment (the physical backspace's
        compensation)') — true for the gesture only; reword for both paths. NO behavior change."
- file: README.md
  why: ":374-375 'the rewind compensates len(tail) − 1, because the keystroke itself already deleted one character' and
        :391-394 the fallback bullet ('runs the identical cancel path regardless of evdev'). Add ONE sentence to each."
  gotcha: "The parallel P1.M1.T6.S1 edits README's ROUTER sections; re-read before editing and touch only these two
           cancel sentences."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/prd_snapshot.md  # h2.2/h3.3 Issue 4 (BUG-004) — repro + recommendation
```

### Known Gotchas

```python
# CRITICAL #1 — DEFAULT True, KEYWORD-ONLY. `d.cancel()` must keep the gesture semantics (bs len-1); only the socket
#   dispatch opts out with keystroke_deleted_char=False. Do NOT change the default or make it positional.
# CRITICAL #2 — ONLY THE n EXPRESSION CHANGES IN THE BODY. The `if n > 0` guard, the busy gate, _cancel_suppress_final,
#   host.cancel(), the suppress-window stamps and _reset_stream_after_cancel() stay exactly as they are.
# CRITICAL #3 — tail_len=0 OVER THE SOCKET MUST STILL ISSUE NO BACKSPACE (idempotent no-op: "further Backspaces are plain
#   user edits" — and a keybind spam must never delete user text). n = max(0 - 0, 0) = 0 handles it; pin it with a test.
# CRITICAL #4 — THE GESTURE TESTS ARE NOT EDITED. test_cancel_with_pending_tail_presses_len_minus_1 and
#   test_cancel_len_1_tail_issues_no_backspace stay verbatim (they call d.cancel() with the default) — add, don't rewrite.
# CRITICAL #5 — WIRE SHAPE UNCHANGED: the `{"cmd":"cancel"}` request and its {"ok":true,"listening":...} reply are identical;
#   the flag is an in-process kwarg, never a protocol field.
# GOTCHA #6 — Hermetic: the existing fakes only (no host threads, no real backend, no desktop). Full paths + functional
#   `timeout` (AGENTS.md: `timeout 500 … test_daemon.py`, bash tool 560). pytest>=9.1.1; no ruff/mypy.
```

## Implementation Blueprint

### Data models and structure

No schema/protocol change. One keyword-only bool on an existing method.

### Implementation Tasks (ordered — TDD)

```yaml
Task 1: ADD the failing socket-path tests FIRST (RED) — tests/test_daemon.py, after test_cancel_len_1_tail_issues_no_backspace
  - ADD (verbatim):
        def _socket_cancel(d):
            srv = daemon.ControlServer(d)
            return srv._dispatch(json.dumps({"cmd": "cancel"}))

        def test_socket_cancel_rewinds_the_full_pending_tail():
            """BUG-004: `voicectl cancel` (socket) has NO keystroke — it must rewind the WHOLE pending
            fragment (len(tail)), not len(tail)-1; the reply shape is unchanged and nothing is recorded."""
            d, fb = _make_cancel_daemon()
            d._stream = _FakeStream(tail_len=9)
            resp = _socket_cancel(d)
            assert resp["ok"] is True and resp["listening"] is True
            assert d._backend.typed == [("bs", 9)], d._backend.typed
            assert d._stream.reset_calls == 1
            assert fb.finals == []

        def test_socket_cancel_len_1_tail_erases_the_char():
            """A 1-char fragment over the socket is erased (bs 1) — no stray char, no belief desync."""
            d, _fb = _make_cancel_daemon()
            d._stream = _FakeStream(tail_len=1)
            _socket_cancel(d)
            assert d._backend.typed == [("bs", 1)], d._backend.typed

        def test_socket_cancel_without_tail_issues_no_backspace():
            """Socket cancel with NO pending tail is still an idempotent no-op on the backend."""
            d, _fb = _make_cancel_daemon()
            resp = _socket_cancel(d)
            assert resp["ok"] is True
            assert d._backend.typed == [], d._backend.typed

        def test_cancel_keystroke_flag_matches_the_path():
            """The kwarg is the seam: default = gesture (len-1); keystroke_deleted_char=False = full rewind."""
            d, _fb = _make_cancel_daemon()
            d._stream = _FakeStream(tail_len=8)
            d.cancel()
            assert d._backend.typed == [("bs", 7)]
            d2, _fb2 = _make_cancel_daemon()
            d2._stream = _FakeStream(tail_len=8)
            d2.cancel(keystroke_deleted_char=False)
            assert d2._backend.typed == [("bs", 8)]

        def test_socket_cancel_under_native_owner_is_busy_with_no_side_effects(monkeypatch):
            """The busy gate precedes the flag: with a live native owner, BOTH paths reply busy and touch
            nothing — no backspace, no tail reset (Success Definition d). The owner is stubbed at the
            daemon's own seam (the test_daemon.py:6316 pattern); the real-reserve gesture-path twin is
            tests/test_editor_session.py::test_cancel_is_busy_without_side_effects_under_native_owner."""
            d, _fb = _make_cancel_daemon()
            d._stream = _FakeStream(tail_len=9)
            monkeypatch.setattr(d, "_native_owner_live_locked", lambda: True)
            for resp in (_socket_cancel(d), d.cancel(keystroke_deleted_char=False)):
                assert resp["ok"] is False and resp["busy"] is True and "native" in resp["error"]
            assert d._backend.typed == []        # the gate fired BEFORE any rewind
            assert d._stream.reset_calls == 0    # and BEFORE the tail reset
        # (The busy test may already PASS pre-fix — it pins preservation; it is a required gate in the
        #  Validation Loop below, where it must stay green alongside the new socket tests.)
  - RUN (RED): `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no -k "socket_cancel or
    keystroke_flag"` → the socket/flag tests FAIL (today: bs 8 / TypeError unexpected kwarg).

Task 2: EDIT voice_typing/daemon.py (GREEN)
  - 2a signature: `def cancel(self) -> dict:` → `def cancel(self, *, keystroke_deleted_char: bool = True) -> dict:`
  - 2b docstring :2971-2973 →
        The rewind compensates for what the caller's invocation already deleted. The evdev Backspace
        GESTURE (keystroke_deleted_char=True, the default) has already removed the FIRST character of
        the tentative tail, so it subtracts one: press_backspace(max(len(tail) - 1, 0)). The socket
        `cancel` command / `voicectl cancel` (keystroke_deleted_char=False — the evdev-free keybind
        fallback, PRD acceptance #12) issues no keystroke, so it rewinds the WHOLE pending fragment:
        press_backspace(len(tail)). Either way: never a re-type of the fragment, idempotent when no
        tail is pending (no backspace — plain user edits are never compensated).
  - 2c the expression: `n = max(tail_len - 1, 0)  # the keystroke already deleted 1 char` →
        n = max(tail_len - (1 if keystroke_deleted_char else 0), 0)  # gesture: the keystroke deleted 1
  - 2d `_dispatch` cancel branch: `return self._daemon.cancel()` → `return self._daemon.cancel(keystroke_deleted_char=False)`
        (+ a one-line comment: the socket path has no physical keystroke).
  - DO NOT: touch the busy gate, the `if n > 0` guard, the suppress/abort/reset code, `_on_cancel_backspace`
    (keeps the default), `_pending_tail_len`, `_reset_stream_after_cancel`.

Task 3: EDIT voice_typing/streaming.py comment (:349-350) — comment ONLY
  - "The cursor now sits one char into the erased fragment (the physical backspace's compensation)" →
    "The cursor now sits where the erased fragment was: one char into it after the evdev gesture's
    physical keystroke, or exactly at its start after the socket `cancel` (which rewinds the whole
    tail) — in both cases the next fragment must not fuse onto what remains."
  - DO NOT change any statement in reset_after_cancel.

Task 4: EDIT README.md (Mode A) — re-read first (parallel router-docs task may have shifted lines)
  - :374-375 sentence: append " (This subtraction is the evdev gesture's: the socket `voicectl cancel`
    path issues no keystroke and rewinds the whole pending fragment.)"
  - :391-394 fallback bullet: append " Because this path issues no keystroke, it rewinds the whole
    pending fragment (no −1)."

Task 5: VALIDATE.
  - `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no` → 0 failed (bash tool 560).
  - `git status --short` → ONLY voice_typing/daemon.py, voice_typing/streaming.py, tests/test_daemon.py, README.md.
  - Message if committed: "P1.M2.T1.S1/BUG-004: cancel(keystroke_deleted_char=) — socket/voicectl cancel rewinds the
    full pending tail; evdev gesture keeps len-1".
```

### Implementation Patterns & Key Details

```python
# PATTERN — the entry point tells cancel() what its invocation already deleted. Default = gesture.
def cancel(self, *, keystroke_deleted_char: bool = True) -> dict:
    ...
    tail_len = self._pending_tail_len()
    n = max(tail_len - (1 if keystroke_deleted_char else 0), 0)   # gesture −1; socket full
    if n > 0:
        self._backend.press_backspace(n)
# ControlServer._dispatch: self._daemon.cancel(keystroke_deleted_char=False)   # no keystroke on the wire path
```

### Integration Points

```yaml
UPSTREAM callers (the only two): evdev `_on_cancel_backspace` (default, unchanged) and ControlServer._dispatch
  `cancel` (now passes False). ctl.py / voicectl need NO change — the wire shape is identical.
DOWNSTREAM: P1.M5.T1.S1 documents the cancel contract changeset-wide; this task lands the code truth it will cite.
UNCHANGED: _pending_tail_len, _reset_stream_after_cancel, the suppression window, host.cancel, the native-owner
  busy reply, streaming.py behavior (comment only).
PARALLEL — P1.M1.T6.S1: README router sections (not the cancel sentences); P1.M2.T2.S1: ctl.py (separate file).
```

## Validation Loop

> Full paths + functional `timeout` (AGENTS.md). Hermetic fakes only — no host threads, no real backend.

```bash
cd /home/dustin/projects/voice-typing
# RED first (Task 1): the socket/flag tests fail on today's len-1.
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no -k "socket_cancel or keystroke_flag"   # GREEN after Task 2
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no -k "socket_cancel or keystroke_flag or under_native_owner"   # GREEN after Task 2 (incl. the busy gate)
timeout 120 .venv/bin/python -m pytest tests/test_editor_session.py -q --tb=no -k cancel_is_busy   # gesture-path busy twin stays green (1 passed)
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no                                        # 0 failed (bash tool 560)
timeout 200 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no -k cancel                               # gesture + socket cancel tests green
git status --short   # ONLY daemon.py, streaming.py, tests/test_daemon.py, README.md
```

## Final Validation Checklist

### Technical Validation
- [ ] `cancel(self, *, keystroke_deleted_char=True)`; `n = max(tail_len - (1 if keystroke_deleted_char else 0), 0)`; `_dispatch` passes False.
- [ ] Socket: tail 9 → bs 9; tail 1 → bs 1; tail 0 → none; ok + listening; reset once; no final recorded.
- [ ] Gesture: tail 8 → bs 7; tail 1 → none (existing tests unedited and green); busy reply unchanged — ASSERTED by the new socket-path busy test (`typed == []`, `reset_calls == 0`, both paths) and the existing `test_editor_session.py` gesture-path busy test (both commands in the Validation Loop must pass).
- [ ] `test_daemon.py` 0 failed; only the 4 files changed.

### Feature Validation
- [ ] The BUG-004 repro (socket cancel on a 9-char tail) now issues bs 9 — no stray char, no belief desync.
- [ ] `voicectl cancel` wire request/reply unchanged; the evdev gesture behavior byte-identical.

### Code Quality Validation
- [ ] Docstring, streaming comment, and the two README sentences describe both paths truthfully (Mode A).
- [ ] No protocol/config change; no edits to the suppress/abort/reset machinery.
- [ ] Hermetic tests; full paths + `timeout`; no ruff/mypy.

---

## Anti-Patterns to Avoid

- ❌ Don't change the default or make the flag positional — the evdev caller must stay byte-identical.
- ❌ Don't "fix" it by always rewinding `len(tail)` (would double-delete on the gesture) or by making `voicectl` send a different wire command (the shape is fine; only the in-process kwarg changes).
- ❌ Don't rewrite the existing gesture tests — keep them verbatim as the gesture case; add the socket cases.
- ❌ Don't let a tail-less socket cancel issue a backspace (idempotent no-op; never delete user text).
- ❌ Don't touch the busy gate, the suppression window, host.cancel, `_pending_tail_len`, or `_reset_stream_after_cancel`.
- ❌ Don't edit README's router sections (parallel task) or ctl.py (sibling task); re-read README before the two-sentence edit.
- ❌ No pytest without `timeout`; no bare python/pytest (zsh aliases); no ruff/mypy.

---

## Confidence Score

**10/10** — the buggy expression and both call sites are captured verbatim, the fix is a single keyword-only flag with a default that preserves the gesture byte-for-byte, the five verbatim tests reuse the existing fakes and the in-process socket pattern, the baseline (15 cancel tests) is recorded, and the README overlap with the parallel task is bounded to two sentences. No residual uncertainty.

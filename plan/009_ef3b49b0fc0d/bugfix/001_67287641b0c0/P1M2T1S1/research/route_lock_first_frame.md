# Research: lock the native owner route to the first physical frame (P1.M2.T1.S1 / BUG-006)

## 1. The bug (verified in code)

`ControlServer._handle` (daemon.py:4977) routes a connection to the native owner path via a
`peek = json.loads(stripped)` + `peek.get("cmd") == "editor-start"` check that sits INSIDE the
`while True` loop (daemon.py:~5040-5058) with **no first-iteration guard**. Its own docstring
(:4979-4986) and PRD §4.8.1 B ("Editor → daemon, **first** frame") promise that only the FIRST
frame routes. Repro (bug report): a generic client sends `{"cmd":"status"}` (ok reply), then on the
SAME connection `{"cmd":"editor-start",…}` → `{"event":"starting"}` and `len(srv._sessions)==1` —
the mic is reserved mid-connection, and the client's later generic frames are parsed as native
requests and end the session `delivery_failed`.

## 2. The fix (core.md prescription, verbatim intent)

"Split first-frame eligibility from command classification; consume first-frame eligibility on the
first **physical** frame (including empty/malformed/invalid UTF-8/oversize-and-resynchronized), not
the first valid JSON. A later start stays generic and gets one non-owner error reply (existing
unknown-command shape suffices); a valid first-frame handoff keeps `reader.unread` and releases its
buffered writer before handing off. Command classification still applies on *all* generic requests
so later recovery requests can use the correct reply path."

Concretely in `_handle`:
- Add `first_frame = True` before the loop. **Every** path that consumes a physical frame flips it
  to False: the `frame-too-large` reply branch (the reader has consumed + resynced that frame),
  the `invalid UTF-8` branch, and the normal decode path (BEFORE the peek — a malformed/blank first
  frame is consumed too, per BUG-005 it falls to `_dispatch` for the malformed reply).
- The native-handoff `if` gains `and first_frame`. A first physical frame that is a parsed
  `editor-start` → the existing handoff (unchanged: `wfile.close()` release → `_native_handshake`
  → `_run_native_session` → `return`).
- A later `editor-start` on a generic connection → NO handoff → falls to `self._dispatch(stripped)`.
  `_dispatch` never sees `editor-start` today (the docstring says so) — it will hit the
  unknown-command path → `{"ok": false, "error": "unknown command: 'editor-start'"}`: ONE generic
  error reply, no reservation, connection stays generic and keeps answering (e.g. a later `status`).
  (If `_dispatch` has a dedicated native-cmd branch that would treat editor-start differently, route
  it explicitly to the unknown-command reply — the contract requires "one generic error, no
  reservation".)
- **Per-request classification is preserved**: the `editor-recover` check
  (`isinstance(peek, dict) and peek.get("cmd") == "editor-recover"` → `send_line_capped` 7 MiB path)
  stays INSIDE the loop and keyed on EACH request's peek — so a generic connection that sent a
  denied later start, or that began with `status`, can still issue `editor-recover` and get the
  correct bounded reply. The `peek` computation therefore remains per-iteration; ONLY the handoff
  decision is gated on `first_frame`.

## 3. Interaction with existing behavior (must stay green)

- First-frame valid start: unchanged (the `first_frame` is True on iteration 1).
- First-frame `status` then later start: now generic error (the BUG-006 repro → fixed).
- `test_second_editor_start_on_owner_connection` (test_native_socket.py:683): a second start on an
  **owner** connection is a pump-level request loss → EOF + `delivery_failed`. Unaffected — that
  path is inside `_run_native_session` (the owner pump), not `_handle`'s loop.
- Handshake refusals (test_handshake_refusal_*): first-frame → unchanged.
- BUG-005 (empty line → malformed reply, keep serving): unchanged — `""` still falls to `_dispatch`;
  it just also consumes first-frame eligibility.
- Oversized frame resync + invalid-UTF-8 continue: unchanged; they additionally consume eligibility
  (so a start AFTER an oversized first frame is a generic error — the documented "first physical
  frame" rule).
- `reader.unread` handoff: unchanged — a valid first-frame start still hands the LIVE FrameReader
  with coalesced bytes past the newline (pipelined `ping` etc.) to the pump.

## 4. Tests (tests/test_native_socket.py `_build_env` + test_control_socket.py socket pattern)

New section "BUG-006: route lock", using a raw client on the private socket (connect → send →
readline). Cases:
1. **status-then-start is rejected**: `{"cmd":"status"}` → ok reply; SAME conn
   `{"cmd":"editor-start","version":1,"id":<uuid>,"context":""}` → exactly ONE reply
   `{"ok": false, "error": …}` (unknown-command shape); `env.sessions == []` (no reservation);
   `env.d.native_last_end() is None`; a FOLLOWING `{"cmd":"status"}` still answers ok (generic kept).
2. **Blank/malformed/invalid-UTF-8/oversized first frame consumes eligibility**: for each variant
   (`b"\n"`, `b"not json\n"`, `b"\xff\xfe\n"`, `b"x"*(32*1024+8)+b"\n"`), send it first (expect its
   documented error reply + resync), then a well-formed editor-start → generic error, NO session.
3. **First-frame start still hands off with coalesced bytes (pipelining)**: one `sendall` of
   `editor-start\n` + `{"cmd":"ping","id":…}\n` → `starting` then the pump answers the pipelined
   ping (`pong`) — proves `reader.unread` survived the handoff (existing first-frame behavior).
4. **editor-recover still works on a generic connection after a denied start**: `status` → denied
   `editor-start` → `{"cmd":"editor-recover"}` → a valid (bounded-path) reply, not an owner
   takeover. (If the fake env has no retained session, assert the `not_found` reply shape.)
5. **No arm side effect in generic cases**: the tripwire desktop backend/host records no
   engage/arm across cases 1-2-4.

## 5. Scope + consumers

- Files: `voice_typing/daemon.py` (`_handle` only: the `first_frame` flag + the gated handoff +
  docstring; possibly ONE explicit `_dispatch` line if editor-start would not otherwise land on the
  unknown-command reply) + `tests/test_native_socket.py` (additive) — and/or
  `tests/test_control_socket.py` for the pure generic-loop cases with `_StubDaemon` (no
  reserve_native → the handoff is skipped there, so assert the later-start generic error via the
  stub). No protocol/bytes change for native clients; no public invocation change.
- OUTPUT consumers: P1.M2.T1.S2 (BUG-001: the generic `session` reply path — keeps working on
  generic connections, including after a denied start); P1.M3.T1.S1 (the verified first-frame
  handshake).
- Parallel P1.M1.T1.S1 (BUG-003 streaming commit) touches `streaming.py` — zero overlap.
- pytest>=9.1.1; full paths + functional `timeout` (AGENTS.md). No system daemon (private sockets).

# Research — P1.M2.T1.S2 (BUG-001): Send the full legacy session snapshot under a bounded write

> Verified at HEAD. Sources: `voice_typing/daemon.py` (`_handle` :4977-5092; reply helpers :388-430;
> `session_snapshot`/`session_reply` :4454-4489; `_dispatch` session branch :5225), `voice_typing/
> editor_protocol.py` (`send_line_capped`, `encode_line`, `WRITE_CAP_S`), `voice_typing/
> session_recovery.py` (`_MAX_SESSION_BYTES`), `architecture/core.md` §"BUG-006 and BUG-001",
> `tests/test_native_recover.py` (rc_env + w5/w6/w7a — the pattern to mirror), `tests/
> test_control_socket.py` (_StubDaemon.session_reply), and the sibling contract `P1M2T1S1/PRP.md`.

## 1. The bug (BUG-001) — exact mechanism

`ControlServer._handle`'s generic loop writes EVERY reply except `editor-recover` with
`wfile.write(encode_line(response))` (daemon.py:5078). `encode_line` is the NATIVE live-frame encoder
bounded at `MAX_FRAME_BYTES = 32 KiB` (editor_protocol.py:157-162) — it raises `FrameError("frame-too-large")`
for anything larger. `_handle` catches only `OSError` (:5082), so a `{"cmd":"session"}` reply whose
encoded line exceeds 32 KiB raises out of the per-connection thread (unhandled traceback on stderr) and
the client receives EOF with ZERO reply bytes; `voicectl session` prints "daemon closed the connection
without replying" and exits 1 (clipboard untouched). The store keeps up to 1 MiB UTF-8 per session
(`_MAX_SESSION_BYTES = 1 << 20`, session_recovery.py:63), so any session over ~32 KiB (~5,500 words)
is unreachable through every route. Control: 3,000 words (~26 KB) returns a 26,053-byte reply.

## 2. The prescription (core.md, verbatim intent)

"`_encode_reply_line` uses `ensure_ascii=False`; C0 escapes can expand a raw byte to six bytes, plus
JSON envelope and LF. A named/shared 7 MiB compatibility reply budget is ample for current schema, and
must be checked against actual encoded bytes. Only `session` should gain the larger reply class
alongside the already-bounded `editor-recover`. Reuse `editor_protocol.send_line_capped` (absolute 2 s;
never uncapped `sendall`); on partial/failed `session` write close the worker connection so stacked
bytes cannot form a malformed next frame. Return a small structured error if an impossible over-cap
snapshot reaches the writer, no text logs or silently clipped session. Keep ordinary generic and native
live frames and `editor-recover` request/response semantics intact."

## 3. The machinery (verified)

- **`_encode_reply_line(reply) -> bytes`** (daemon.py:398): `(json.dumps(reply, ensure_ascii=False) + "\n").encode("utf-8")`
  — the recovery reply's OWN encoder, NOT bounded by 32 KiB. Reusable as-is for the session reply.
- **`send_line_capped(conn, line, *, cap_s=WRITE_CAP_S=2.0, clock=time.monotonic) -> bool`**
  (editor_protocol.py): offset-tracked `socket.send` loop under an ABSOLUTE deadline (per-attempt
  `SO_SNDTIMEO` budget = remaining cap; never `sendall`, never resend); **True = fully sent; False =
  cap exceeded; raises OSError on a hard socket error**; never leaves a send budget armed. **It does
  NOT close the connection** — the caller owns that.
- **`MAX_RECOVERY_REPLY_BYTES = 7 << 20`** (daemon.py:393): the 7 MiB escaped-JSON-line-incl.-LF
  bound for `editor-recover`. The item: a "dedicated bounded write, using its own named
  `MAX_SESSION_REPLY_BYTES` (7 MiB including LF, **may share the existing bound**)". ⇒ define
  `MAX_SESSION_REPLY_BYTES: int = MAX_RECOVERY_REPLY_BYTES` (own NAME, shared VALUE) so the two
  compatibility replies can diverge later without a wire change today.
- **The payload** — `session_snapshot()` returns `{text, truncated, finals, finals_dropped, tail_chars,
  ended_monotonic}`; `session_reply(copy)` returns `{"ok": True, "session": snap}` or
  `{"ok": False, "error": "no completed session yet"}`. The `_dispatch` branch (:5225):
  `if cmd == "session": return self._daemon.session_reply(copy=bool(msg.get("copy", False)))`.
  The item REQUIRES preserving: the session payload incl. store truncation fields, the no-session
  result, and the copy flag. ⇒ the reply dict is built UNCHANGED; only the WRITE path changes.
- **Size math** (defence-in-depth the docstring already states for recovery): worst-case escaping 6×
  (a C0 byte → `\u00XX`); store text ≤ 1 MiB; envelope (the 5 metadata keys + `ok`/`session` wrapper) is
  a few hundred bytes; LF 1 byte ⇒ max ≈ 6.0 MiB + ε < 7 MiB. So a legitimate snapshot ALWAYS fits; an
  over-cap line is "impossible" (the item: "For unexpected excess send a small normal error").
- **The `editor-recover` branch** (:5063-5076) is the structural precedent: `_encode_reply_line` →
  `send_line_capped` in try/except OSError → on `not sent` ONE codes-only `logger.debug` → `continue`.

## 4. Design — the `session` branch in `_handle`

Insert a sibling branch immediately AFTER the `editor-recover` branch, BEFORE the `encode_line`
fallthrough (both keyed per-request on the parsed `peek`, independent of S1's `first_frame` gate):

```python
# BUG-001 / P1.M2.T1.S2: the legacy `session` reply is the SECOND response with its own bound
# (MAX_SESSION_REPLY_BYTES, 7 MiB incl. newline — NOT the 32 KiB live-frame cap): a completed
# session may hold up to 1 MiB UTF-8, which escapes to at most ~6 MiB on the wire. Same discipline
# as editor-recover (_encode_reply_line + the 2 s whole-write cap — never an uncapped sendall),
# with ONE difference: a capped/failed write CLOSES this connection, because a later reply written
# behind a half-sent line would be parsed by the client as the continuation of a malformed frame.
if isinstance(peek, dict) and peek.get("cmd") == "session":
    line = _encode_reply_line(response)
    if len(line) > MAX_SESSION_REPLY_BYTES:            # impossible for a legitimate snapshot
        wfile.write(encode_line({"ok": False, "error": "session reply too large"}))
        wfile.flush()
        continue                                        # stays generic (normal small error)
    try:
        sent = send_line_capped(conn, line)
    except OSError:
        sent = False
    if not sent:
        logger.debug("session reply: write capped or failed bytes=%d", len(line))  # codes/counts only
        break                                          # CLOSE: never stack a later reply behind partial bytes
    continue                                            # success ⇒ the connection stays generic (one reply per request)
```

Why each choice:
- **Success keeps the connection generic** (`continue`) — mirrors `editor-recover` (w7a: status →
  editor-recover → status each get one reply on ONE connection) and core.md's "Keep ordinary generic
  … semantics intact"; the item's "follow-up commands via private-socket tests" needs exactly this.
- **Capped/failed write ⇒ `break`** — the item: "on partial/capped/failed write close the connection
  rather than concatenating a later reply"; core.md: "close the worker connection so stacked bytes
  cannot form a malformed next frame". `break` falls to the `finally` (closes wfile + conn).
- **Over-cap ⇒ a SMALL NORMAL error via the 32 KiB path**, no clipping, no text in logs (the item:
  "For unexpected excess send a small normal error"; "No transcript logs or raw-frame cap increase").
- **`peek`-keyed, not `_dispatch`-aware**: the reply SHAPE is untouched (`_dispatch`/`session_reply`
  unchanged), so S3 (the CLI) sees byte-identical JSON for normal-size replies, and `test_control_socket.py`'s
  `_dispatch`-level session pins stay green.
- **Coexistence with S1 (parallel)**: S1 adds a `first_frame` flag + `is_first` gating on the handoff
  `if`, flipping on every consumed frame — all ABOVE the `peek`/handoff/dispatch region. The session
  branch sits BELOW `_dispatch`, keyed on `peek` like `editor-recover`. No overlapping lines; if S1
  lands first, the anchor `if isinstance(peek, dict) and peek.get("cmd") == "editor-recover":` is
  unchanged. Find by that anchor, not by line number.

## 5. Tests (hermetic; real serializer/store + private ControlServer; capped-writer double)

Mirror `tests/test_native_recover.py`'s `rc_env` (real `VoiceTypingDaemon` via `td._make_daemon(backend=_NoBackend())`
+ `ControlServer` on a private mkdtemp socket; subprocess patched to raise) and `_recv_line`
(recv-loop until `\n`, no 32 KiB assumption). Seed the LEGACY store the way `tests/test_voicectl_session.py`
does — `d._session_recovery.open_session(); note_final(...); close_session()` (the item's repro).
Suggested file: a new `tests/test_session_reply_wire.py` (or an additive section in
`tests/test_voicectl_session.py` — it already drives the legacy store with the real daemon).

1. **`test_session_reply_over_32kib_arrives_whole`** — 12,000 words (~90 KB) → one reply, exact
   payload match (`json.loads(reply)["session"]["text"] == expected`), all 6 snapshot keys present,
   `ok is True`. (RED today: EOF with 0 bytes + a `FrameError` traceback.)
2. **`test_session_reply_standard_size_byte_identical`** — a small session: the bytes received equal
   `json.dumps(session_reply(), ensure_ascii=False).encode() + b"\n"` exactly (no shape change);
   the no-session case returns `{"ok": False, "error": "no completed session yet"}`.
3. **`test_session_reply_near_cap_multibyte_and_escape_heavy`** — text that maximizes expansion:
   1 MiB of `"\x01"` (→ ~6 MiB escaped) AND a CJK/multibyte mix (ensure_ascii=False keeps CJK raw —
   verifies byte-length vs char-length accounting); both arrive whole under 7 MiB; `truncated` honored.
4. **`test_session_reply_over_cap_gets_small_error_no_clip`** — monkeypatch `MAX_SESSION_REPLY_BYTES`
   to a tiny value (e.g. 64) via `monkeypatch.setattr(dm, "MAX_SESSION_REPLY_BYTES", 64)` → the client
   gets a normal small `{"ok": False, "error": "session reply too large"}` line; the session text is
   NOT clipped/served; no session text in caplog.
5. **`test_session_reply_stalled_writer_closes_connection_and_server_keeps_serving`** — a client
   that sends `session` and never reads (a ~2.4 MiB escaped payload can't fit socket buffers): the
   capped writer gives up ≤ ~2 s, ONE codes-only debug line, and the worker CLOSES that connection
   (the stalled client sees EOF once it reads); a second client's `status` is served immediately.
   Variant with a **capped-writer double**: monkeypatch `dm.send_line_capped` to return False (and
   separately to raise OSError) → connection closed, no traceback, no second frame.
6. **`test_session_reply_connection_stays_generic_after_success`** — on ONE connection:
   `status` → `session` → `status` each get exactly one reply in order (the lockstep preserved; the
   item's "follow-up commands"); also `session --copy` flag path (`{"cmd":"session","copy":true}`)
   returns the same snapshot (copy flag preserved in the payload path).
7. **`test_editor_recover_and_native_frames_unchanged`** — the existing w5/w6/w7a + native-socket
   suites stay green (regression guard; run them, don't duplicate).

## 6. Docs (Mode A)

- `_handle`'s protocol comment/docstring: "TWO replies have their own bound — `editor-recover`
  (MAX_RECOVERY_REPLY_BYTES) and `session` (MAX_SESSION_REPLY_BYTES), both 7 MiB incl. LF, both via
  `_encode_reply_line` + the 2 s whole-write cap; `session` additionally CLOSES the connection on a
  capped/failed write (a later reply must never be stacked behind partial bytes), while a successful
  session reply keeps the generic one-reply-per-line lockstep."
- The `_encode_reply_line` docstring: it now serves BOTH compatibility replies (name them).
- `MAX_SESSION_REPLY_BYTES` gets a comment stating its name/relationship + the 6× escaping math.

## 7. Scope boundaries

- **S1 (parallel, BUG-006)**: edits the SAME `_handle` loop ABOVE `_dispatch` (first_frame flag +
  handoff gating + `_handle`/`_dispatch` docstrings for the route lock). My edit is BELOW `_dispatch`
  (a new `peek`-keyed branch). Both edit `_handle`'s docstring — coordinate: append, don't rewrite.
- **S3 (downstream, BUG-001 client half)**: `ctl.py` `send_command(..., max_reply_bytes=...)` bound to
  the session limit — reads the reply my change produces; I do NOT touch `ctl.py`.
- UNCHANGED: `session_reply`/`session_snapshot` (payload), `_dispatch`, `editor-recover` branch,
  `encode_line`/`MAX_FRAME_BYTES` (no raw-frame cap increase), `send_line_capped`, the native
  protocol/pump, config.

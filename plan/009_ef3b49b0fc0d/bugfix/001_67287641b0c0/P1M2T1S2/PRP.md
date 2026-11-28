# PRP — P1.M2.T1.S2 (BUG-001): Send the full legacy session snapshot under a bounded write

## Goal

**Feature Goal**: Fix **BUG-001** (Major): `voicectl session` (and `session --copy`) kills the connection whenever the recovered session exceeds ~32 KiB, because `ControlServer._handle` writes every reply except `editor-recover` with `encode_line()` — the **32 KiB native live-frame** encoder — so an oversized `session` reply raises `FrameError("frame-too-large")` out of the per-connection thread (uncaught: not an `OSError`) and the client gets EOF with zero reply bytes. Route **only** `session` replies through a dedicated bounded write: encode with `_encode_reply_line` (the recovery reply's own encoder), check the ACTUAL encoded size against a new named `MAX_SESSION_REPLY_BYTES` (7 MiB including LF; shares the existing `MAX_RECOVERY_REPLY_BYTES` value), send under `send_line_capped`'s absolute 2 s whole-write cap (never an uncapped `sendall`), **close the connection on a capped/failed write** (a later reply must never stack behind partial bytes), send a small normal error for an impossible over-cap line (no clipping, no text logs), and keep the generic lockstep after a SUCCESSFUL reply. The session payload — including store truncation fields, the no-session result, and the `copy` flag — is preserved byte-for-byte.

**Deliverable** (1 source file + 1 test file; TDD):
1. `voice_typing/daemon.py` — (a) `MAX_SESSION_REPLY_BYTES: int = MAX_RECOVERY_REPLY_BYTES` (own name, shared value; comment with the 6× escaping math); (b) a new `session` branch in `ControlServer._handle`, inserted AFTER the `editor-recover` branch and BEFORE the `encode_line` fallthrough (verbatim in the Blueprint); (c) Mode A docstring/comment updates (`_handle` protocol comment; `_encode_reply_line` docstring now names both compatibility replies).
2. `tests/test_session_reply_wire.py` (NEW) — hermetic private-socket wire tests (real serializer + real `_session_recovery` store + private `ControlServer`; a capped-writer double for failure paths): >32 KiB whole, standard-size byte-identical + no-session, near-cap multibyte/escape-heavy, over-cap small error (no clip, no text logs), stalled/capped/failed write closes the connection + server keeps serving, connection stays generic after success + `copy` flag, and a regression run of the existing recover/native suites.

**Success Definition**:
- (a) The item's repro — 12,000-word session (~90 KB) → `{"cmd":"session"}` returns ONE complete reply whose `session.text` matches exactly; no `FrameError` traceback; all 6 snapshot keys present; `ok is True`.
- (b) A standard-size session reply is **byte-identical** to `json.dumps(session_reply(), ensure_ascii=False).encode("utf-8") + b"\n"`; the no-session case returns `{"ok": false, "error": "no completed session yet"}`; `{"cmd":"session","copy":true}` returns the same snapshot (copy flag preserved).
- (c) Near-cap payloads (1 MiB of `\x01` → ~6 MiB escaped; a CJK/multibyte mix) arrive whole under 7 MiB; `truncated` and the other store fields are honored.
- (d) An over-cap line (forced via a tiny `MAX_SESSION_REPLY_BYTES`) yields a small normal `{"ok": false, "error": "session reply too large"}` — never a clipped session, never session text in logs.
- (e) A capped (2 s) or failed (`OSError`) session write **closes that connection** (no second frame stacked; the stalled client sees EOF when it reads) with ONE codes-only debug line; a second client is served immediately; no unhandled traceback.
- (f) After a successful session reply the connection stays generic: `status → session → status` each get exactly one reply on ONE connection. `editor-recover` semantics, native live frames, `encode_line`/`MAX_FRAME_BYTES` (no raw-frame cap increase), `_dispatch`/`session_reply` (payload) are unchanged.
- (g) New tests + `tests/test_native_recover.py` + `tests/test_native_socket.py` + `tests/test_control_socket.py` + `tests/test_voicectl_session.py` green; `tests/test_daemon.py` FAILED set == its documented G1 baseline; only `voice_typing/daemon.py` + `tests/test_session_reply_wire.py` change.

## User Persona

**Target User**: the dictation user recovering a long session — PRD §4.2sexies R.6 / README "Session recovery" promise "at most two sessions × 1 MiB UTF-8" retrievable via `voicectl session` / `--copy`. Today anything over ~32 KiB (~5,500 words) is silently unreachable through every route.
**Use Case**: after a long arm→disarm session the user runs `voicectl session` (or `--copy`) and gets the full text.
**User Journey**: daemon stores the completed session (≤ 1 MiB) → `session` request → the daemon encodes the full snapshot under its own 7 MiB bound and streams it under a 2 s whole-write cap → the client (P1.M2.T1.S3 binds its reader to the same limit) prints/copies it. A stalled/failed write closes only that connection; the daemon keeps serving.
**Pain Points Addressed**: no more "daemon closed the connection without replying" + exit 1 for long sessions; no unhandled thread traceback; no text leakage into logs.

## Why

- **R.6 is a stated contract**: memory holds up to 1 MiB per session precisely so it can be recovered; the 32 KiB live-frame cap was designed for native frames, not this compatibility reply. The bug makes the retention useless for exactly the sessions that need it most.
- **core.md prescribes the exact shape**: "Only `session` should gain the larger reply class alongside the already-bounded `editor-recover`. Reuse `editor_protocol.send_line_capped` (absolute 2 s; never uncapped `sendall`); on partial/failed `session` write close the worker connection so stacked bytes cannot form a malformed next frame. Return a small structured error if an impossible over-cap snapshot reaches the writer, no text logs or silently clipped session."
- **The machinery already exists** (`_encode_reply_line`, `send_line_capped`, the 7 MiB constant, the `editor-recover` branch as the structural precedent) — this is a wiring fix, not new design.
- **S3 (CLI half) depends on it**: "shared with the CLI in P1.M2.T1.S3" — the client reader will be bound to `MAX_SESSION_REPLY_BYTES`; the server must actually produce the bounded reply first.

## What

One new module constant + one new `peek`-keyed branch in `_handle`'s generic loop (+ docstrings) and a new wire-test module. The reply SHAPE is untouched (`_dispatch`/`session_reply` unchanged) — only the write path for `session` changes.

### Success Criteria

- [ ] `MAX_SESSION_REPLY_BYTES` exists in `daemon.py` (= `MAX_RECOVERY_REPLY_BYTES`, 7 MiB) with a comment naming both compatibility replies.
- [ ] `_handle` has a `session` branch after `editor-recover`: size check → small error; `send_line_capped` → `continue` on success; `break` (close) on capped/failed with ONE codes-only debug line.
- [ ] >32 KiB session arrives whole with exact payload; standard-size reply byte-identical; no-session + copy-flag behavior preserved.
- [ ] Near-cap multibyte/escape-heavy payloads arrive whole; over-cap ⇒ small error, no clip, no text in logs.
- [ ] Stalled/capped/failed write closes the connection; no traceback; a second client is served; server keeps running.
- [ ] Connection stays generic after a successful session reply (`status→session→status` lockstep).
- [ ] `editor-recover` branch, native frames, `encode_line`/`MAX_FRAME_BYTES`, `_dispatch`, `session_reply`, `send_line_capped` unchanged.
- [ ] New tests green; `test_native_recover.py`/`test_native_socket.py`/`test_control_socket.py`/`test_voicectl_session.py` green; `test_daemon.py` == G1 baseline; only the 2 files change.

## All Needed Context

### Context Completeness Check

_Pass._ The bug mechanism (file:line), the verbatim core.md prescription, every reused helper's exact semantics (`_encode_reply_line`, `send_line_capped`'s True/False/OSError contract — notably that it does NOT close the connection, so the branch must), the payload shape, the 6× escaping size math, the verbatim branch code, the 7-test matrix mirroring the existing `rc_env`/`_recv_line` harness, and the S1/S3 coordination points are all below + in the research note.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M2T1S2/research/session_reply_bounded_write.md
  why: "§1 the bug mechanism. §2 the core.md prescription. §3 the machinery (send_line_capped does NOT close — the
        caller must; _encode_reply_line; MAX_RECOVERY_REPLY_BYTES; payload shape; 6× escaping math). §4 the verbatim
        branch + the rationale for continue-on-success vs break-on-failure. §5 the 7 tests. §6 docs. §7 scope."
  section: "§3, §4, §5 are load-bearing."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/core.md
  why: "§'BUG-006 and BUG-001 — one connection route, two large read-only replies' (lines 13-19): the authoritative
        prescription quoted in Why; also the S1 half (first-frame eligibility) and the S3 half (ctl max_reply_bytes)."
- file: voice_typing/daemon.py
  why: "_handle @4977 (the generic loop; the `editor-recover` branch @5063-5076 is the structural precedent:
        _encode_reply_line → send_line_capped in try/except OSError → ONE logger.debug on failure → continue);
        THE BUG SITE = the fallthrough `wfile.write(encode_line(response))` @5078 (+ flush; `shutting_down` break);
        the outer `except OSError: pass` @5082 and `finally` (closes wfile + conn) — `break` reaches it. Reply
        helpers @388-430: MAX_RECOVERY_REPLY_BYTES @393, _encode_reply_line @398. session_snapshot @4454,
        session_reply @4475 (payload — UNCHANGED). _dispatch session branch @5225-5226 (UNCHANGED)."
  critical: "Anchor the insert on the `if isinstance(peek, dict) and peek.get(\"cmd\") == \"editor-recover\":` block's
             `continue  # one reply per request (BUG-005 contract preserved)` — insert the session branch right after
             it, before `wfile.write(encode_line(response))`. Find by anchor, not line number (S1 lands in parallel
             and shifts lines)."
- file: voice_typing/editor_protocol.py
  why: "send_line_capped(conn, line, *, cap_s=WRITE_CAP_S=2.0, clock=time.monotonic) -> bool: offset-tracked send loop
        under an ABSOLUTE deadline; True = fully sent; False = cap exceeded; raises OSError on hard error; never
        resends; never leaves a budget armed. Does NOT close the connection. encode_line = the 32 KiB live-frame
        encoder (do NOT change MAX_FRAME_BYTES)."
- file: voice_typing/session_recovery.py
  why: "_MAX_SESSION_BYTES = 1 << 20 (1 MiB UTF-8 per session, :63) — the STORE cap, distinct from the wire cap;
        open_session/note_final/close_session are the seeding API for tests (the item's repro)."
- file: tests/test_native_recover.py
  why: "THE PATTERN TO MIRROR: rc_env (real td._make_daemon(backend=_NoBackend()) + ControlServer on a private
        mkdtemp socket; subprocess.run/Popen patched to raise), _recv_line (recv-loop until '\\n' — NO 32 KiB
        assumption), ask(sock_path, req, read=True) (read=False = a stalled client), w5 test_wire_big_reply_arrives_whole
        ('\"\\\\' * 300_000 ⇒ ~1.2 MiB), w6 test_wire_stalled_reader_released_and_server_keeps_serving ('\\x01' * 400_000
        ⇒ ~2.4 MiB; polls caplog for the 'write' debug line; asserts a second client is served < 6 s), w7a
        test_wire_generic_isolation_one_reply_per_line (status→editor-recover→status on ONE connection)."
  critical: "Copy these harness idioms for the legacy store: seed via d._session_recovery.open_session()/
             note_final()/close_session() (the way tests/test_voicectl_session.py drives it). Keep the same
             codes-only log assertions ('no session text in caplog')."
- file: tests/test_voicectl_session.py
  why: "The existing DAEMON-half session tests (real VoiceTypingDaemon over test_daemon fakes; _make_stream_daemon;
        the none/completed/open-draft semantics). They pin the PAYLOAD — must stay green (my change is write-path
        only). A good home for the payload-preservation assertions if you prefer extending it; otherwise the new
        test_session_reply_wire.py imports its helpers."
- file: tests/test_control_socket.py
  why: "_StubDaemon.session_reply (:56-62) mirrors the real one; the _dispatch-level session pins (:380-395) assert
        the reply dict verbatim — unchanged by this task (write path only). Run it as a regression gate."
- file: voice_typing/ctl.py
  why: "send_command(..., max_reply_bytes=None) (:427-472) — the CLIENT reader cap; the recover path already binds
        it to the daemon's 7 MiB (:746-770). S3 (P1.M2.T1.S3) binds `session` to MAX_SESSION_REPLY_BYTES. DO NOT edit
        ctl.py here."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M2T1S1/PRP.md   # THE SIBLING CONTRACT (parallel)
  why: "S1 (BUG-006) edits the SAME _handle loop ABOVE _dispatch: a first_frame flag + is_first gating on the
        handoff `if`, flipped on every consumed frame; plus _handle/_dispatch docstrings for the route lock. Its
        Integration Points name THIS task as downstream ('relies on the generic route staying generic')."
  critical: "Disjoint regions: S1 = everything from `first_frame = True` through the handoff `return`; this task =
             the new branch after _dispatch (keyed on `peek`, like editor-recover). Both touch _handle's docstring —
             APPEND your sentence; never rewrite S1's. Anchor on the editor-recover `continue` line."
```

### Current Codebase tree (relevant slice)

```bash
/home/dustin/projects/voice-typing/
├── voice_typing/
│   ├── daemon.py              # EDIT: +MAX_SESSION_REPLY_BYTES; +session branch in _handle; docstrings (Mode A).
│   │                          #   session_reply/session_snapshot/_dispatch (payload) UNCHANGED; editor-recover branch UNCHANGED.
│   ├── editor_protocol.py     # READ-ONLY (send_line_capped, encode_line, WRITE_CAP_S consumed as-is).
│   └── session_recovery.py    # READ-ONLY (the store; seeded by tests).
├── ctl.py path: voice_typing/ctl.py   # S3's file — DO NOT touch.
└── tests/
    ├── test_session_reply_wire.py   # CREATE — the 7 wire cases (mirrors test_native_recover.py's rc_env/_recv_line).
    ├── test_native_recover.py       # regression gate (w5/w6/w7a).
    ├── test_native_socket.py        # regression gate (S1 also adds its BUG-006 section here).
    ├── test_control_socket.py       # regression gate (_dispatch session pins).
    └── test_voicectl_session.py     # regression gate (payload semantics).
```

### Desired Codebase tree with files to be added

```bash
voice_typing/daemon.py            # EDIT — MAX_SESSION_REPLY_BYTES + the session branch + Mode A docstrings.
tests/test_session_reply_wire.py  # CREATE — hermetic private-socket wire tests (real store/serializer; writer double).
# NOTHING ELSE. (ctl.py = S3; _handle's first_frame/handoff = S1; editor_protocol/session_recovery unchanged.)
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — send_line_capped DOES NOT CLOSE THE CONNECTION. It returns False (cap) or raises OSError (hard
#   error); the caller owns the close. For `session` a capped/failed write MUST close: `break` out of the loop (the
#   `finally` closes wfile + conn). Do NOT `continue` after a failed session write — a later reply would be parsed
#   by the client as the continuation of a half-sent frame (core.md). This is the ONE deliberate difference from the
#   editor-recover branch (which `continue`s under its one-shot contract).

# CRITICAL #2 — SUCCESS KEEPS THE CONNECTION GENERIC (`continue`). Mirror editor-recover: status → session → status on
#   ONE connection each get one reply. The item's "follow-up commands via private-socket tests" + core.md's "Keep
#   ordinary generic … semantics intact" require the lockstep to survive a successful session reply.

# CRITICAL #3 — CHECK THE ACTUAL ENCODED SIZE, NOT THE TEXT LENGTH. `len(_encode_reply_line(response))` — escaped JSON
#   bytes incl. LF. ensure_ascii=False keeps CJK raw (byte ≠ char) while C0 controls expand 6× (\u00XX). The bound is
#   7 MiB incl. LF; a legitimate snapshot (≤ 1 MiB text) can never reach it — an over-cap line is "impossible"; send a
#   SMALL NORMAL error through the 32 KiB path and never clip the text or raise.

# CRITICAL #4 — NO RAW-FRAME CAP INCREASE. Do NOT touch encode_line or MAX_FRAME_BYTES — native live frames stay 32 KiB.
#   Only `session` (and the existing editor-recover) get the larger compatibility-reply class.

# CRITICAL #5 — THE REPLY SHAPE IS UNCHANGED. Build via `_dispatch` → `session_reply(copy=…)` exactly as today (the 6
#   snapshot keys, the no-session error, the copy flag). Only the WRITE path changes. test_control_socket's
#   _dispatch-level pins and test_voicectl_session's payload pins must stay green untouched.

# CRITICAL #6 — NO TEXT IN LOGS. On failure log ONE codes-only debug line (e.g. "session reply: write capped or failed
#   bytes=%d"). Never log the text; the served-log line in session_reply is already counts-only — leave it.

# CRITICAL #7 — COEXIST WITH S1 (PARALLEL) IN THE SAME FUNCTION. S1 adds first_frame/is_first ABOVE _dispatch and edits
#   _handle's docstring for the route lock. Insert the session branch BELOW _dispatch (after the editor-recover
#   `continue`), keyed on `peek`. APPEND to the docstring; find the anchor by text (`"editor-recover"` branch's
#   `continue  # one reply per request (BUG-005 contract preserved)`), never by line number.

# CRITICAL #8 — HERMETIC TESTS ONLY. Private ControlServer on a mkdtemp socket; real daemon via td._make_daemon(backend=
#   _NoBackend()) with subprocess.run/Popen patched to raise; seed the LEGACY store via d._session_recovery.open_session()
#   / note_final() / close_session(). Read replies with a recv-loop until b"\n" (NO 32 KiB assumption). A stalled client
#   = connect + send + never read. Failure paths via a capped-writer double (monkeypatch dm.send_line_capped → False /
#   raise OSError). NO real audio, clipboard, desktop, or system daemon.

# GOTCHA #9 — `_NoBackend`/`ask`/`_recv_line` live in tests/test_native_recover.py (import or copy the idiom); the
#   legacy-store seeding idiom lives in tests/test_voicectl_session.py. Reuse, don't reinvent.

# GOTCHA #10 — FULL PATHS + functional `timeout` on every command (AGENTS.md); pytest>=9.1.1; no ruff/mypy; never bare
#   python/pytest (zsh aliases). test_daemon.py's red set is the documented G1 CPU baseline — diff names, don't chase.
```

## Implementation Blueprint

### Data models and structure

None new. One module-level int constant (`MAX_SESSION_REPLY_BYTES`) aliasing the existing 7 MiB bound; the reply dict shape is unchanged.

### Implementation Tasks (ordered by dependencies — TDD)

```yaml
Task 0: PREFLIGHT (read-only)
  - Read daemon.py: `_handle` (the editor-recover branch + the fallthrough + the finally), the reply helpers (:388-430),
    session_reply/session_snapshot (:4454-4489), the _dispatch session branch (:5225). Read send_line_capped in
    editor_protocol.py. Read tests/test_native_recover.py (rc_env, ask, _recv_line, w5/w6/w7a) and
    tests/test_voicectl_session.py's store-seeding idiom.
  - Check whether S1 has landed (a `first_frame` flag in _handle): if yes, note the anchor is still the editor-recover
    `continue`; if not, proceed — the regions are disjoint.
  - RUN the repro to see RED: seed a 12,000-word session on a private ControlServer; send {"cmd":"session"} → 0 bytes +
    a FrameError traceback on stderr (today's bug). EXPECTED: confirmed; no files modified.

Task 1: CREATE tests/test_session_reply_wire.py FIRST (RED) — mirror test_native_recover.py's harness.
  - Harness: a `sess_env` fixture (td._make_daemon(backend=_NoBackend()) + ControlServer on a mkdtemp socket;
    subprocess.run/Popen patched to raise; teardown stops the server + rmtree); `ask(sock_path, req, read=True)` and
    `_recv_line` (recv-loop until b"\n") copied/imported; a `_seed_session(d, text)` helper doing
    d._session_recovery.open_session(); note_final(text); close_session().
  - Cases (write in the file's existing style):
    (1) test_session_reply_over_32kib_arrives_whole — text = " ".join(f"word{i}" for i in range(12_000)) (~90 KB):
        ask {"cmd":"session"} → ok is True; set(r) == {"ok","session"}; r["session"]["text"] == text; the 6 snapshot
        keys present (text, truncated, finals, finals_dropped, tail_chars, ended_monotonic); no FrameError on stderr.
    (2) test_session_reply_standard_size_byte_identical_and_no_session — small session: the raw line equals
        json.dumps(d.session_reply(), ensure_ascii=False).encode() + b"\n" EXACTLY; a fresh daemon (no session) →
        {"ok": False, "error": "no completed session yet"}.
    (3) test_session_reply_copy_flag_returns_same_snapshot — {"cmd":"session","copy":true} → same session dict as (2).
    (4) test_session_reply_near_cap_multibyte_and_escape_heavy — (a) "\x01" * 1_000_000 (→ ~6 MB escaped) and (b) a CJK
        mix "漢字" * 150_000 (~0.9 MB UTF-8, raw under ensure_ascii=False): each arrives whole, text matches, ok True,
        truncated honored; assert len(line) <= dm.MAX_SESSION_REPLY_BYTES.
    (5) test_session_reply_over_cap_gets_small_error_no_clip — monkeypatch.setattr(dm, "MAX_SESSION_REPLY_BYTES", 64):
        ask session → {"ok": False, "error": "session reply too large"}; the reply line is a normal small line; the
        session text was NOT served (no "word" in the reply); caplog has no session text.
    (6) test_session_reply_stalled_writer_closes_and_server_keeps_serving — "\x01"*400_000 payload; a client that sends
        session and never reads (read=False); poll caplog (DEBUG) for the "write" line ≤ 6 s; then a second client's
        status is ok; then the stalled client, when it finally reads, sees EOF (b"") — the connection was CLOSED, not
        left open; assert no traceback (no "FrameError"/"Traceback" in caplog text); elapsed < 6 s.
    (7) test_session_reply_capped_or_failed_write_closes_connection[false|oserror] — monkeypatch dm.send_line_capped to
        return False (param 1) / raise OSError (param 2); a raw client sends status → session → (expects the session
        reply) → observes EOF right after; asserts the server has no live worker for it (a follow-up status on the SAME
        connection fails/EOF — nothing stacked); no traceback.
    (8) test_session_reply_connection_stays_generic_after_success — ONE connection: status → session → status; three
        replies in order; both status replies ok; the middle is the session; nothing extra.
  - RUN (RED): timeout 300 .venv/bin/python -m pytest tests/test_session_reply_wire.py -q → (1)/(4)/(6) FAIL today
    (EOF/FrameError); (2) may pass; (5)/(7) fail (no branch yet). That's the expected red.

Task 2: EDIT voice_typing/daemon.py (GREEN)
  - 2a: beside MAX_RECOVERY_REPLY_BYTES (:393) add:
        # BUG-001 / P1.M2.T1.S2: the legacy `session` reply's OWN bound — the SECOND compatibility reply (with
        # editor-recover) that exceeds the 32 KiB live-frame cap. Same 7 MiB value (escaped JSON line INCLUDING
        # '\n'): a completed session holds ≤ 1 MiB UTF-8 (session_recovery._MAX_SESSION_BYTES) and C0 escapes expand a
        # byte at most 6× (\u00XX), so ~6.01 MiB is the largest legitimate line. Named separately so the two replies
        # can diverge without touching each other. Code constant, NOT config.
        MAX_SESSION_REPLY_BYTES: int = MAX_RECOVERY_REPLY_BYTES
  - 2b: in ControlServer._handle, find the editor-recover branch's `continue  # one reply per request (BUG-005
        contract preserved)` and INSERT the session branch IMMEDIATELY AFTER it (before `wfile.write(encode_line(response))`):
        # BUG-001 / P1.M2.T1.S2: the legacy `session` reply is the SECOND response with its own bound
        # (MAX_SESSION_REPLY_BYTES — 7 MiB incl. newline, NOT the 32 KiB live-frame cap): a completed
        # session may hold up to 1 MiB UTF-8, escaping to at most ~6 MiB on the wire. Same discipline as
        # editor-recover (_encode_reply_line + the 2 s whole-write cap — never an uncapped sendall), with
        # ONE difference: a capped/failed write CLOSES this connection (a later reply written behind a
        # half-sent line would be parsed by the client as the continuation of a malformed frame).
        if isinstance(peek, dict) and peek.get("cmd") == "session":
            line = _encode_reply_line(response)
            if len(line) > MAX_SESSION_REPLY_BYTES:  # impossible for a legitimate snapshot
                wfile.write(encode_line({"ok": False, "error": "session reply too large"}))
                wfile.flush()
                continue  # a normal small error; the connection stays generic
            try:
                sent = send_line_capped(conn, line)
            except OSError:
                sent = False
            if not sent:
                logger.debug("session reply: write capped or failed bytes=%d", len(line))  # codes/counts only
                break  # CLOSE: never stack a later reply behind partial bytes
            continue  # success ⇒ the connection stays generic (one reply per request)
  - 2c: docstrings (Mode A): extend `_handle`'s protocol comment — "TWO replies carry their own bound — editor-recover
        (MAX_RECOVERY_REPLY_BYTES) and session (MAX_SESSION_REPLY_BYTES), both 7 MiB incl. LF via _encode_reply_line +
        the 2 s whole-write cap; session additionally CLOSES the connection on a capped/failed write, while a successful
        session reply keeps the generic lockstep." Extend `_encode_reply_line`'s docstring to name both replies. If S1
        has already edited `_handle`'s docstring, APPEND — do not rewrite its route-lock text.
  - DO NOT: change session_reply/session_snapshot/_dispatch; touch encode_line/MAX_FRAME_BYTES; log text; `continue`
    after a failed session write; edit ctl.py.

Task 3: VALIDATE — the Validation Loop below. No git commit unless directed.
  Message if committed: "P1.M2.T1.S2/BUG-001: full legacy session snapshot under its own 7 MiB bounded write
  (send_line_capped; close on capped/failed write; payload unchanged)".
```

### Implementation Patterns & Key Details

```python
# PATTERN — a per-request compatibility-reply class (the editor-recover precedent, with the close-on-failure rule):
if isinstance(peek, dict) and peek.get("cmd") == "session":          # keyed on the parsed request, like editor-recover
    line = _encode_reply_line(response)                               # escaped JSON + "\n" (NO 32 KiB cap)
    if len(line) > MAX_SESSION_REPLY_BYTES:                           # ACTUAL encoded bytes, incl. LF
        wfile.write(encode_line({"ok": False, "error": "session reply too large"})); wfile.flush(); continue
    try:
        sent = send_line_capped(conn, line)                           # absolute 2 s; never sendall; never resends
    except OSError:
        sent = False
    if not sent:
        logger.debug("session reply: write capped or failed bytes=%d", len(line))   # codes only
        break                                                         # CLOSE (the finally closes wfile + conn)
    continue                                                          # success ⇒ generic lockstep preserved

# ANTI-PATTERN — the current bug: wfile.write(encode_line(response)) for a >32 KiB session ⇒ FrameError escapes the
# thread (not an OSError) ⇒ the client sees EOF with zero bytes.
```

### Integration Points

```yaml
UPSTREAM CONSUMED (unchanged):
  - editor_protocol.send_line_capped (2 s absolute whole-write cap; True/False/OSError), _encode_reply_line,
    session_recovery store (1 MiB cap), _dispatch → session_reply (payload).

DOWNSTREAM — P1.M2.T1.S3 (BUG-001 client half): binds ctl.send_command(..., max_reply_bytes=dm.MAX_SESSION_REPLY_BYTES)
  for `session` / `session --copy`; reads the LF-terminated line this task now produces whole. S3 must NOT be blocked
  by any payload change (there is none).

PARALLEL — P1.M2.T1.S1 (BUG-006): edits _handle ABOVE _dispatch (first_frame/is_first + docstring). This task edits
  BELOW _dispatch. Disjoint regions; shared docstring → append-only.

UNCHANGED: editor-recover branch + its one-shot contract; native live frames (encode_line/MAX_FRAME_BYTES); the owner
  pump/handshake; ctl.py; config; session_recovery.py; the session reply SHAPE.
```

## Validation Loop

> Full paths + functional `timeout` on every command (AGENTS.md). Hermetic: private sockets, real store/serializer,
> writer double; NO real audio/clipboard/desktop/system daemon. pytest>=9.1.1; no ruff/mypy.

### Level 1: the mechanism is in place (static)

```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python -m py_compile voice_typing/daemon.py && echo "L1 PASS: py_compile" || echo "L1 FAIL"
grep -nE '^MAX_SESSION_REPLY_BYTES' voice_typing/daemon.py                       # the named bound
grep -nE "peek.get\(\"cmd\"\) == \"session\"" voice_typing/daemon.py              # the branch exists
sed -n "$(grep -n 'peek.get("cmd") == "session"' voice_typing/daemon.py | head -1 | cut -d: -f1),+14p" voice_typing/daemon.py
#   → shows size check → send_line_capped → break on failure → continue on success
# No raw-frame cap change; editor-recover branch intact:
grep -nE '^MAX_FRAME_BYTES' voice_typing/editor_protocol.py                        # still 32 * 1024
grep -nE 'peek.get\("cmd"\) == "editor-recover"' voice_typing/daemon.py            # still present
```

### Level 2: the new wire tests (the contract)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_session_reply_wire.py -q
# Expected: all pass (8 cases incl. the 2 params of (7)). If (1)/(4) still EOF: the branch isn't reached — confirm it
# sits AFTER _dispatch and is keyed on `peek`. If (6)/(7) hang: the failure path `continue`s instead of `break`.
```

### Level 3: the item's repro end-to-end + regression gates

```bash
cd /home/dustin/projects/voice-typing
# (a) The exact BUG-001 repro, now fixed — a throwaway inline check (NOT a committed test):
timeout 120 .venv/bin/python - <<'PY'
import json, os, socket, tempfile, sys
sys.path.insert(0, "tests"); import test_daemon as td
import voice_typing.daemon as dm
tmp = tempfile.mkdtemp(prefix="vt-b001-"); d, _fb, _r, _be = td._make_daemon(backend=td._FakeBackend())
cs = dm.ControlServer(d, socket_path=os.path.join(tmp, "s.sock"), accept_timeout=0.05); cs.start()
try:
    text = " ".join(f"word{i}" for i in range(12000))
    d._session_recovery.open_session(); d._session_recovery.note_final(text); d._session_recovery.close_session()
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.settimeout(10); s.connect(os.path.join(tmp, "s.sock"))
    s.sendall(b'{"cmd":"session"}\n'); buf = bytearray()
    while b"\n" not in buf:
        c = s.recv(65536)
        if not c: break
        buf += c
    r = json.loads(buf.decode()); assert r["ok"] is True and r["session"]["text"] == text, "MISMATCH"
    print("L3a PASS: >32 KiB session arrived whole (%d bytes)" % len(buf)); s.close()
finally:
    cs.stop()
PY
# (b) Regression gates:
timeout 300 .venv/bin/python -m pytest tests/test_native_recover.py tests/test_voicectl_session.py tests/test_control_socket.py -q
timeout 300 .venv/bin/python -m pytest tests/test_native_socket.py -q      # (S1 may be adding its BUG-006 section)
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no     # FAILED names == the G1 CPU addendum
```

### Level 4: scope guard

```bash
cd /home/dustin/projects/voice-typing
git status --short
# Expected: ONLY voice_typing/daemon.py (modified) + tests/test_session_reply_wire.py (new). (S1's parallel change
# also shows daemon.py + tests/test_native_socket.py — verify YOUR daemon.py diff is confined to: the new constant,
# the new session branch, and the two docstring extensions; nothing above `_dispatch`.)
git diff voice_typing/daemon.py | grep -E '^[+-]' | grep -vE '^(\+\+\+|---)' | grep -nE 'first_frame|is_first' || echo "L4 PASS: no overlap with S1's region"
```

## Final Validation Checklist

### Technical Validation
- [ ] `MAX_SESSION_REPLY_BYTES` defined (= 7 MiB) with its comment; the `session` branch sits after `editor-recover`, before the fallthrough.
- [ ] L2: the 8 new wire cases pass (>32 KiB whole; byte-identical standard; copy flag; near-cap multibyte/escape; over-cap small error; stalled close + second client served; capped/failed close ×2; generic lockstep preserved).
- [ ] L3: the 12,000-word repro passes inline; `test_native_recover.py`/`test_voicectl_session.py`/`test_control_socket.py`/`test_native_socket.py` green; `test_daemon.py` == G1 baseline.
- [ ] L4: only `daemon.py` + `tests/test_session_reply_wire.py`; the daemon.py diff does not touch S1's region.

### Feature Validation
- [ ] `voicectl session` for a >32 KiB session receives the full snapshot (no EOF, no traceback).
- [ ] Payload preserved verbatim (6 snapshot keys, truncation fields, no-session error, copy flag).
- [ ] Capped/failed write closes the connection (nothing stacked); over-cap ⇒ small error, no clip, no text in logs.
- [ ] `editor-recover`, native frames, `encode_line`/`MAX_FRAME_BYTES`, `_dispatch` unchanged.

### Code Quality Validation
- [ ] Reuses `_encode_reply_line` + `send_line_capped` (no new encoder, no `sendall`); codes-only logging.
- [ ] Mode A docstrings on `_handle` + `_encode_reply_line` (append-only where S1 also edits).
- [ ] Hermetic tests mirror `test_native_recover.py`'s harness; full paths + `timeout` everywhere.

### Documentation & Deployment
- [ ] `_handle`'s protocol comment names both bounded replies and the session close-on-failure boundary.
- [ ] No config/env changes; no ctl.py change (S3's).

---

## Anti-Patterns to Avoid

- ❌ Don't raise `MAX_FRAME_BYTES` or route ordinary/native replies through the big encoder — only `session` joins `editor-recover` in the compatibility class.
- ❌ Don't `continue` after a capped/failed session write — CLOSE (`break`); stacked bytes would form a malformed next frame.
- ❌ Don't close after a SUCCESSFUL session reply — the generic lockstep (`status→session→status`) must survive.
- ❌ Don't clip the session text or log it on the over-cap/failure paths — a small normal error + codes-only debug line.
- ❌ Don't measure the text's character length — check the actual encoded line bytes incl. LF (6× C0 escapes; CJK raw).
- ❌ Don't change the reply shape (`_dispatch`/`session_reply`), `send_line_capped`, or `ctl.py`; don't touch S1's first_frame region or rewrite its docstring text.
- ❌ Don't use `sendall`, real audio/clipboard/desktop, the system daemon, or a 32 KiB-assuming reader in tests; no pytest without `timeout`; no bare python/pytest; no ruff/mypy.

---

## Confidence Score

**9/10** — the bug mechanism is pinned to exact lines (the `encode_line` fallthrough at :5078 + the `OSError`-only catch), core.md's prescription is quoted verbatim, every reused helper's contract is verified from source (including the subtle fact that `send_line_capped` returns False rather than closing — the reason the branch must `break`), the verbatim branch code and the 8-case test matrix mirror a proven harness (`rc_env`/`_recv_line`/w5/w6/w7a), and the S1/S3 boundaries are mapped to disjoint regions of the same function. The −1: the parallel S1 edit lands in the same `_handle` (above `_dispatch`) — mitigated by anchor-by-text instructions and the L4 no-overlap diff check, but a mid-flight merge could still require the implementer to re-locate the insertion point.

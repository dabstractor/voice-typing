# PRP — P1.M2.T1.S1 (BUG-006): Lock the native owner route to the first physical frame

## Goal

**Feature Goal**: Fix **BUG-006** (Minor): `ControlServer._handle` (daemon.py:4977) decides the native-owner handoff by peeking `cmd == "editor-start"` on **every** loop iteration, so a generic lockstep connection that later sends `editor-start` is silently converted into a native owner session (mic reserved; its subsequent generic frames are parsed as native requests → `delivery_failed`). Freeze the route on the **first physical frame** — including malformed/blank, bad UTF-8, and rejected oversized frames (which all consume eligibility) — so only a parsed first-frame `editor-start` hands off (preserving `reader.unread` coalesced bytes and the existing handshake refusals); a later `editor-start` gets ONE generic error reply and no reservation while the connection stays generic (later `status` etc. still reply); per-request command classification (`editor-recover`'s bounded path) remains independent and available to every generic request. Prove it with private-socket tests (no system daemon).

**Deliverable** (2 files, TDD):
1. `tests/test_native_socket.py` — an additive "BUG-006 route lock" section (5 cases) using the existing `_build_env` (production daemon + ControlServer on a private socket, fake host + tripwire desktop backend) and a raw socket client. Verbatim specs below.
2. `voice_typing/daemon.py` — `ControlServer._handle`: a `first_frame` flag flipped on EVERY consumed physical frame (oversized/invalid-UTF-8/normal), the handoff gated on `and first_frame`, and the `_handle`/`_dispatch` docstrings updated (Mode A). Only `_handle` changes (plus at most ONE explicit `_dispatch` line if `editor-start` would not otherwise land on the generic unknown-command reply).

**Success Definition**:
- (a) A generic connection (`status` first) that later sends a well-formed `editor-start` gets exactly ONE `{"ok": false, "error": …}` generic reply (unknown-command shape), `env.sessions == []`, no native end recorded, and a following `status` still answers ok.
- (b) A first physical frame that is blank / malformed / invalid UTF-8 / oversized consumes eligibility: a well-formed `editor-start` sent afterwards gets the generic error — never a reservation.
- (c) A first-frame valid `editor-start` still hands off exactly as today: `starting`, the handshake refusals unchanged, and coalesced bytes past the first newline (a pipelined `ping`) survive via `reader.unread` and are answered by the owner pump.
- (d) `editor-recover` on a generic connection (including after a denied start) still takes its own bounded reply path — never an owner takeover.
- (e) Existing suites stay green: `tests/test_native_socket.py` (incl. `test_second_editor_start_on_owner_connection`, the handshake refusals, the first-frame/coalescing tests) and `tests/test_control_socket.py`; no arm/desktop side effect in any generic case; native client bytes and public invocations unchanged.

## User Persona

Not applicable as an end-user surface — this is wire-protocol correctness (a generic client — a script, `voicectl`-style tooling, or a future integration — can no longer be hijacked into an owner session by a stray later `editor-start`). DOCS: Mode A — the `_handle`/`_dispatch` protocol docstrings (route lock + later-start rejection).

## Why

- **The documented invariant is false today.** `_handle`'s own docstring and PRD §4.8.1 B ("Editor → daemon, **first** frame") say only the first frame routes; the implementation re-checks every iteration. The bug report proved it: `status` → ok, then `editor-start` on the same connection → `{"event":"starting"}` and `len(srv._sessions) == 1`. Any later generic frame from that client is then parsed as a native request and ends the session `delivery_failed`.
- **Eligibility must be consumed by the first PHYSICAL frame, not the first valid JSON** (core.md): otherwise a client can "burn" malformed/blank/oversized frames to keep its start eligible, which is the same invariant hole in a different costume.
- **Classification is a separate concern from eligibility**: `editor-recover`'s 7 MiB bounded reply path is keyed per request and must keep working on generic connections — including one that just had a later start denied (the contract: "Preserve per-request command inspection independently of this decision, including editor-recover later in a generic connection").

## What

A `first_frame` eligibility flag in `_handle`'s loop; the handoff gated on it; a later `editor-start` routed to the generic unknown-command reply; docstrings corrected. No wire/bytes change for native clients; no public invocation change.

### Success Criteria

- [ ] `first_frame` flips False on every consumed physical frame (normal decode, invalid UTF-8, frame-too-large/resync).
- [ ] Native handoff requires `first_frame`; a later `editor-start` → one generic `{"ok": false, "error": …}` reply, no reservation, connection stays generic.
- [ ] First-frame start handoff unchanged (starting; refusals; `reader.unread` pipelining preserved).
- [ ] `editor-recover` per-request classification unchanged (bounded path available on generic connections).
- [ ] The 5 new tests pass; `test_native_socket.py` + `test_control_socket.py` green; only the 2 files changed.

## All Needed Context

### Context Completeness Check

_Pass._ The exact buggy loop (verbatim), the core.md prescription, the distinction from the already-pinned owner-connection case, the handshake refusal shape, the `FrameReader.unread` handoff seam, the 5-test matrix, and the harness (`_build_env`, raw-socket pattern) are all below + in the research note.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M2T1S1/research/route_lock_first_frame.md
  why: "§1 the bug (loop-scoped peek). §2 the fix (first_frame flag; eligibility consumed on the first PHYSICAL
        frame incl. blank/malformed/bad-UTF-8/oversized; later start → generic error; per-request editor-recover
        classification preserved). §3 interactions with existing tests (owner-connection second start is a DIFFERENT
        path; BUG-005; resync). §4 the 5 tests. §5 scope/consumers."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/core.md
  why: "§'BUG-006 and BUG-001' (lines 13-15): the authoritative prescription — 'consume first-frame eligibility on
        the first physical frame (including empty/malformed/invalid UTF-8/oversize-and-resynchronized), not the first
        valid JSON. A later start stays generic and gets one non-owner error reply (existing unknown-command shape
        suffices); a valid first-frame handoff keeps reader.unread and releases its buffered writer before handing
        off. Command classification still applies on *all* generic requests…'"
- file: voice_typing/daemon.py
  why: "_handle @4977 (docstring :4979-4986 states the first-frame rule the code violates). The loop: reader.read_frame_bytes
        → FrameError branches (eof/partial; frame-too-large → reply + continue; io → break) → strict UTF-8 decode
        (UnicodeDecodeError → reply + continue) → stripped → `peek = json.loads(stripped)` (ValueError → None) →
        THE HANDOFF `if (isinstance(peek, dict) and peek.get('cmd') == 'editor-start' and callable(reserve_native))`
        → wfile.close() release → _native_handshake → _run_native_session → return. Then `response = self._dispatch(stripped)`
        → the `editor-recover` per-request branch (send_line_capped) → encode_line + flush → shutting_down break.
        _native_handshake: refusals write ONE {ok:false,error:code} + EOF, nothing reserved."
  critical: "The peek must STAY per-iteration (the editor-recover classification uses it); ONLY the handoff `if` gains
             `and first_frame`. Every consumed-frame path must flip first_frame=False BEFORE the handoff check."
- file: voice_typing/editor_protocol.py
  why: "FrameReader (:93): read_frame_bytes (:112) starts from self._unread; the too-large path (:138-152) consumes the
        runaway frame + newline and resyncs (a physical frame consumed). `unread` (:109) = bytes past the last consumed
        newline — the handoff seam the native pump consumes (pipelined frames survive)."
- file: tests/test_native_socket.py
  why: "_build_env (:186) = production daemon + ControlServer on a PRIVATE socket, fake host via host_factory, tripwire
        desktop backend, _no_subprocess; the `env` fixture (:213); _editor_start/_owner_listening helpers; SID/SID2;
        test_second_editor_start_on_owner_connection (:683) pins the OWNER-connection duplicate-start case (a pump
        request loss → EOF + delivery_failed) — a DIFFERENT path from this bug; the handshake refusal tests (:398-414)."
  gotcha: "test_control_socket.py's _StubDaemon has no reserve_native, so the handoff is skipped there entirely — use
           test_native_socket's _build_env for the reservation assertions; the stub file can still pin the generic
           later-start error reply if convenient."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/prd_snapshot.md  # h2.3/h3.5 Issue 1 (BUG-006) — the repro
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M1T1S1/PRP.md  # parallel: BUG-003 in streaming.py — zero overlap
```

### Known Gotchas

```python
# CRITICAL #1 — ELIGIBILITY IS CONSUMED BY THE FIRST *PHYSICAL* FRAME, NOT THE FIRST VALID JSON. Flip first_frame=False
#   on the normal decode path, the invalid-UTF-8 path, AND the frame-too-large/resync path — otherwise a client can
#   burn blank/malformed/oversized frames and still convert the connection with a later start (the same hole).
# CRITICAL #2 — KEEP THE PEEK PER-ITERATION; GATE ONLY THE HANDOFF. The `editor-recover` bounded-reply classification
#   reads `peek` on EVERY generic request — do not move the peek under first_frame. The change is `and first_frame` on
#   the handoff `if` (plus the flag flips).
# CRITICAL #3 — A LATER editor-start MUST GET ONE GENERIC ERROR AND STAY GENERIC: it falls to _dispatch, which (per its
#   docstring) never expects editor-start → the unknown-command reply {"ok": false, "error": "unknown command:
#   'editor-start'"}. Verify that path actually fires; if _dispatch has any branch that would treat it as a native
#   cmd, add ONE explicit line routing editor-start to the unknown-command reply. No reservation; the loop continues.
# CRITICAL #4 — DON'T TOUCH THE OWNER-CONNECTION CASE: a second editor-start on an OWNER connection (inside
#   _run_native_session's pump) is already pinned (test_second_editor_start_on_owner_connection: EOF + delivery_failed).
#   That is not this bug and must stay as-is.
# CRITICAL #5 — FIRST-FRAME HANDOFF IS UNCHANGED: on iteration 1 first_frame is True, so a parsed editor-start still
#   closes the makefile dup, hands the LIVE FrameReader (reader.unread coalesced bytes) to _native_handshake, and
#   returns. The handshake refusals (validate_request → write_reject → reserve) are untouched.
# GOTCHA #6 — BUG-005 INTERACTION: an empty/blank first line still falls to _dispatch for the malformed-JSON reply and
#   the connection keeps serving — it ALSO consumes eligibility now (documented rule).
# GOTCHA #7 — Hermetic: private sockets only (_build_env); fake host + tripwire desktop backend; NO system daemon, no
#   arm side effect in generic cases. Full paths + functional `timeout` (AGENTS.md); pytest>=9.1.1; no ruff/mypy.
```

## Implementation Blueprint

### Data models and structure

None. One boolean local (`first_frame`) inside `_handle`'s loop scope; no schema/protocol change.

### Implementation Tasks (ordered — TDD)

```yaml
Task 1: ADD the failing tests FIRST (RED) — tests/test_native_socket.py, new section "=== BUG-006: route lock ==="
  - A tiny raw client helper (connect → sendall bytes → readline JSON) if one isn't already handy; reuse `env`
    (_build_env) for the reservation assertions. Cases (specs; write in the file's existing style):
    (1) test_later_editor_start_on_generic_connection_is_rejected_and_stays_generic:
        send {"cmd":"status"} → ok; SAME conn send a well-formed editor-start (SID, context "") → exactly ONE reply
        {"ok": False, "error": <contains "editor-start" or "unknown command">}; assert env.sessions == [] (poll),
        env.d.native_last_end() is None; then send {"cmd":"status"} again → ok reply (still generic).
    (2) test_first_physical_frame_consumes_eligibility[variant] (parametrize: b"\n", b"not json\n", b"\xff\xfe\n",
        b"x"*(32*1024+8)+b"\n"): send the variant first (expect its documented error reply; oversized → the
        "frame too large" reply + resync), then a well-formed editor-start → ONE generic error reply, env.sessions == [].
    (3) test_first_frame_start_hands_off_with_coalesced_bytes: ONE sendall of editor-start\n + {"cmd":"ping","id":SID}\n
        → recv {"event":"starting","id":SID}, then the pipelined ping is answered by the pump ({"event":"pong",...});
        env.sessions has 1 (the handoff preserved reader.unread). (Mirror the existing first-frame/coalescing test
        if one exists — do not duplicate; if it already covers pipelining, keep only a reference + skip (3).)
    (4) test_editor_recover_after_denied_start_uses_generic_bounded_path: status → editor-start (generic error) →
        {"cmd":"editor-recover"} → a generic recovery reply ({"ok": … } per the not_found/retained shape the fake
        env yields), NOT an owner takeover (env.sessions == []).
    (5) test_no_arm_or_desktop_side_effect_in_generic_cases: after (1)+(2)+(4), the tripwire desktop backend/host
        recorded no engage/arm calls.
  - RUN (RED): `timeout 300 .venv/bin/python -m pytest tests/test_native_socket.py -q -k "bug_006 or route_lock or
    later_editor_start or consumes_eligibility or recover_after_denied"` → (1)/(2) FAIL (a session IS reserved today);
    (3)/(4) may pass already (they pin preservation) — that's fine, they are regression guards.
  - DO NOT: use the system daemon; test on test_control_socket's _StubDaemon for reservation assertions.

Task 2: EDIT voice_typing/daemon.py ControlServer._handle (GREEN)
  - 2a: before `while True:` add `first_frame = True  # BUG-006: route eligibility is consumed by the FIRST physical frame`.
  - 2b: flip it on EVERY consumed-frame path, BEFORE the handoff check:
        - in the `fe.reason == "frame-too-large"` branch (after writing the reply, before `continue`): `first_frame = False`
        - in the `except UnicodeDecodeError:` branch (before `continue`): `first_frame = False`
        - on the normal path right after `stripped = line.strip()`: `first_frame = False`  (this frame is consumed)
  - 2c: gate the handoff: change
        `if (isinstance(peek, dict) and peek.get("cmd") == "editor-start"`
        to
        `if (first_frame and isinstance(peek, dict) and peek.get("cmd") == "editor-start"`
        — but NOTE 2b flips first_frame on the normal path BEFORE the peek; so compute the eligibility for THIS
        iteration as `is_first = first_frame` at the top of the iteration (before any flip) and gate on `is_first`.
        (Cleanest: `is_first = first_frame` immediately after a successful read (any non-eof frame), then set
        `first_frame = False`; use `is_first` in the handoff `if`. Apply the same is_first capture for the error
        branches so the flag is consumed there too.)
  - 2d: verify a later editor-start lands on the generic unknown-command reply via _dispatch (its docstring says
        editor-start NEVER reaches it — now it can, for non-first frames). If _dispatch would route it anywhere else,
        add ONE explicit `if msg.get("cmd") == "editor-start": return {"ok": False, "error": "unknown command:
        'editor-start'"}`-shaped line (the existing unknown-command shape). Update the _dispatch docstring line
        that says editor-start never reaches it (Mode A).
  - 2e: update the _handle docstring: "the FIRST PHYSICAL frame alone routes the connection — blank/malformed/invalid
        UTF-8/oversized first frames consume eligibility; a later editor-start stays generic and gets one
        unknown-command error reply with no reservation; per-request classification (editor-recover) is independent."
  - DO NOT: move the peek under first_frame; alter the handshake/pump; change reply bytes for native clients;
    touch _native_handshake/_run_native_session.

Task 3: VALIDATE.
  - `timeout 300 .venv/bin/python -m pytest tests/test_native_socket.py -q` → all green (incl. the owner-connection
    second-start test + handshake refusals + first-frame tests).
  - `timeout 120 .venv/bin/python -m pytest tests/test_control_socket.py -q` → green.
  - `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no` → FAILED set == the G1 CPU addendum
    (no new names).
  - `git status --short` → ONLY voice_typing/daemon.py + tests/test_native_socket.py.
  - Message if committed: "P1.M2.T1.S1/BUG-006: native owner route locked to the first physical frame (later
    editor-start → generic error, no reservation; per-request classification preserved)".
```

### Implementation Patterns & Key Details

```python
# PATTERN — eligibility is consumed by the first PHYSICAL frame; classification stays per-request.
first_frame = True
while True:
    try:
        raw = reader.read_frame_bytes()
    except FrameError as fe:
        ...  # eof/partial → break; frame-too-large → reply; first_frame = False; continue; io → break
    try:
        line = raw.decode("utf-8")
    except UnicodeDecodeError:
        ... reply; first_frame = False; continue
    is_first = first_frame          # capture THIS iteration's eligibility
    first_frame = False             # …and consume it (blank/malformed included — BUG-005 still replies via _dispatch)
    stripped = line.strip()
    peek = json.loads(stripped) if … else None      # STILL per-iteration (editor-recover uses it)
    if is_first and isinstance(peek, dict) and peek.get("cmd") == "editor-start" and callable(reserve_native):
        ... handoff (unchanged) … return
    response = self._dispatch(stripped)             # a later editor-start → unknown-command reply, stays generic
    if isinstance(peek, dict) and peek.get("cmd") == "editor-recover":
        ... send_line_capped ...                    # per-request bounded path — independent of is_first
```

### Integration Points

```yaml
DOWNSTREAM — consumers of this OUTPUT:
  - P1.M2.T1.S2 (BUG-001: full legacy session snapshot under a bounded write) — relies on the generic route staying
    generic (a `session` request after a denied/absent start still takes the generic reply path this task preserves).
  - P1.M3.T1.S1 — consumes the verified first-frame native handshake (unchanged bytes/behavior).
UNCHANGED: the native wire protocol, handshake refusal codes, the owner pump, FrameReader, editor_protocol, native
  client bytes, public invocations, ctl.py.
PARALLEL — P1.M1.T1.S1 (BUG-003): voice_typing/streaming.py — zero overlap.
```

## Validation Loop

> Full paths + functional `timeout` on every command (AGENTS.md). Private sockets only — no system daemon.

```bash
cd /home/dustin/projects/voice-typing
# RED first (Task 1): the later-start cases FAIL (a session is reserved today).
timeout 300 .venv/bin/python -m pytest tests/test_native_socket.py -q -k "route_lock or later_editor_start or consumes_eligibility or recover_after_denied"  # GREEN after Task 2
timeout 300 .venv/bin/python -m pytest tests/test_native_socket.py -q          # whole file green (owner-connection + refusals + first-frame preserved)
timeout 120 .venv/bin/python -m pytest tests/test_control_socket.py -q         # generic loop green
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no         # FAILED names == the G1 CPU addendum
git status --short   # ONLY voice_typing/daemon.py + tests/test_native_socket.py
```

## Final Validation Checklist

### Technical Validation
- [ ] `first_frame` consumed on every physical-frame path (normal/invalid-UTF-8/oversized); handoff gated on it; peek stays per-iteration.
- [ ] Later `editor-start` → one generic error reply, no reservation, connection stays generic; `editor-recover` per-request path intact.
- [ ] First-frame start handoff, handshake refusals, `reader.unread` pipelining, and the owner-connection second-start behavior all unchanged.
- [ ] test_native_socket.py + test_control_socket.py green; test_daemon.py FAILED set == G1 addendum; only 2 files changed.

### Feature Validation
- [ ] The BUG-006 repro (`status` → `editor-start` on one connection) now yields NO `starting` and `sessions == []`.
- [ ] Blank/malformed/bad-UTF-8/oversized first frames consume eligibility.
- [ ] No arm/desktop side effect in generic cases (tripwire).

### Code Quality Validation
- [ ] `_handle`/`_dispatch` docstrings describe the route lock + later-start rejection (Mode A).
- [ ] No protocol/bytes change for native clients; no public invocation change.
- [ ] Hermetic private-socket tests; full paths + `timeout`.

---

## Anti-Patterns to Avoid

- ❌ Don't gate the `peek` itself on `first_frame` — `editor-recover`'s per-request classification needs it on every generic request.
- ❌ Don't consume eligibility only on *valid JSON* frames — blank/malformed/invalid-UTF-8/oversized first frames must consume it too.
- ❌ Don't close the connection or reserve anything on a later `editor-start` — one generic error reply, keep serving.
- ❌ Don't touch the owner-connection duplicate-start path (`_run_native_session`'s pump) — it's a different, already-pinned behavior.
- ❌ Don't alter the first-frame handoff (`reader.unread` coalesced bytes must still survive; handshake refusals unchanged).
- ❌ Don't run against the system daemon or arm anything in tests (private sockets + tripwire backend only); no pytest without `timeout`; no bare python/pytest (zsh aliases); no ruff/mypy.

---

## Confidence Score

**9/10** — the buggy loop is captured verbatim, the fix is a single-flag gating with the core.md prescription quoted, the one subtle trap (capture `is_first` before flipping; keep the peek per-iteration) is spelled out with code, the distinct already-pinned owner-connection case is identified, and the 5-test matrix targets the exact repro plus the physical-frame-consumption rule. The −1: whether `_dispatch` needs one explicit line for a non-first `editor-start` (vs. naturally landing on the unknown-command reply) is determined at implementation time by a one-line check — the PRP gives both paths.

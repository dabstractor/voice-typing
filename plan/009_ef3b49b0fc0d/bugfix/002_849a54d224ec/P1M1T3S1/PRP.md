# PRP — P1.M1.T3.S1: Suppress the shutdown recovery promise in the daemon end state (BUG-003)

## Goal

**Feature Goal**: Fix bugfix **BUG-003** (Minor): a daemon quit with an unacknowledged native final reports `ended{reason:"shutdown", recoverable:true}` (hint `recover_maybe_applied`) in the terminal frame, in `status["native"]`, and in the journal — yet `request_shutdown()`/`shutdown()` call `_native_expire_at_exit()` immediately after, wiping the recovery store. The adapters render every `recoverable:true` end as "recover the text with `voicectl recover <id>`", which then returns `not_found` (or exit 2 against an exited daemon). At the **common policy boundary** — the pure `native_end_hint()` — make **every** `shutdown` end choose `recoverable:false` + `NATIVE_HINT_NONE`, with or without an unsettled offer, while preserving: the `possibly_applied` diagnostic (an offer write was attempted — lack of recovery does NOT prove an edit was unapplied), every other reason's recovery mapping, the exactly-four-key `ended` frame, the no-drain immediate wind-down, and the exit expiry itself.

**Deliverable** (1 source file + 2 test files edited, no new files):
1. `voice_typing/daemon.py` — `native_end_hint()`: one early return `if reason == "shutdown": return False, NATIVE_HINT_NONE` + Mode A docstring on `native_end_hint` and on `NativeEndState`'s consumer contract (the shutdown exception; "lack of recovery does not prove an edit was unapplied").
2. `tests/test_native_socket.py` — APPEND one production-pump case: quit with an offered/unACKed final → `ended{shutdown, recoverable:False}` (exact 4-key dict), `native_last_end()` hint `none` with `possibly_applied` True, `status["native"]` consistent, store expired.
3. `tests/test_native_teardown.py` — one PURE `native_end_hint` unit test (shutdown × {None, unoffered, possibly_applied} snapshots → `(False, NONE)`; controls for non-shutdown reasons unchanged) + EXTEND the two existing shutdown tests (`request_shutdown` path and the direct `shutdown()` entry) to assert recoverable/hint/frame/status/store.

**Success Definition**:
- (a) `native_end_hint("shutdown", <any snapshot>) == (False, NATIVE_HINT_NONE)` — for `None`, an unoffered snapshot, and a `possibly_applied=True` snapshot.
- (b) Non-shutdown mapping byte-identical: `("timeout", pa)` → `(True, RECOVER_MAYBE_APPLIED)`; `("cancelled", pa)` → `(True, RECOVER_MAYBE_APPLIED)`; `("cancelled", unoffered)` → `(False, NONE)`; `(x, None)` → `(False, NONE)`.
- (c) Production pump: owner LISTENING → `_emit_final` → NO ack → `{"cmd":"quit"}` on a second connection → owner receives **exactly** `{"event":"ended","id":SID,"reason":"shutdown","recoverable":False}` (dict equality proves the 4 keys and the absence of any hint text), then EOF.
- (d) `native_last_end()` after that quit: `recoverable is False`, `hint == "none"`, **`possibly_applied is True`** (the diagnostic is preserved, not erased); `status_snapshot()["native"] == {"state":"ended","id":SID,"reason":"shutdown","recoverable":False,"hint":"none"}`; `_native_recovery.recover(SID) is None`.
- (e) Both exit entry points agree: `request_shutdown()` (SIGTERM/quit path) and a DIRECT `d.shutdown()` produce the same `recoverable=False`/`hint=none` end state and the same 4-key frame via `build_ended_frame(SID,"shutdown",False)`.
- (f) Unchanged: `_native_expire_at_exit()` still runs at both exits; shutdown still ends without drain (no settle window, no abort/cancel calls, settle watchdog retired); `terminate_native` idempotent; `desktop_warning` is `None` for shutdown (not in `_NATIVE_DESKTOP_WARN_REASONS`); the journal still logs shutdown at WARNING with `recoverable=False hint=none`.
- (g) `timeout 600 .venv/bin/pytest tests/test_native_socket.py tests/test_native_teardown.py tests/test_native_lifecycle.py -q` → all green; `tests/test_daemon.py` shows NO new failure names vs `tests/G1_BASELINE.md`'s CPU addendum.
- (h) `git diff --name-only` == `{voice_typing/daemon.py, tests/test_native_socket.py, tests/test_native_teardown.py}`.

> **REPRODUCED + FIX VALIDATED LIVE (this PRP's research):** on the production `ControlServer` + owner pump (`_build_env`), quit-with-unACKed-final today yields `ended{shutdown, recoverable:true}` / `hint=recover_maybe_applied` / `recover(SID)→None`. With the one-line fix monkeypatched in, the SAME path yields `ended{shutdown, recoverable:false}`, `hint=none`, `possibly_applied=True` preserved, status/journal consistent, 4-key frame intact. The implementer transcribes proven code and proven assertions.

## User Persona

**Target User**: the editor user who quits the daemon (or `systemctl --user stop voice-typing`) while an editor session has an unconfirmed final in flight. **Use Case**: today the editor pops "dictation ended (shutdown) — recover the text with `voicectl recover <id>`"; the command can never succeed. After: `recoverable:false` → the adapters (P1.M1.T4.S1 Neovim / T4.S2 Pi) render a plain, truthful shutdown notice with no recovery command and no claim that the words were definitely not typed. **Pain Points Addressed**: a UI pointing at a recovery path that cannot work; a journal line asserting a promise the daemon immediately breaks.

## Why

- **PRD §4.8.1 B**: "Shutdown/host failure clean up without promising a recoverable drain." **§4.8.1 C**: "No durable recovery promised after daemon restart" and "Do not claim text was definitely unapplied." The current end state violates the first two and the fix must respect the third — hence `possibly_applied` stays truthful even though `recoverable` goes false.
- **The inconsistency is structural, not cosmetic**: the terminal frame, `status["native"]`, and the journal all derive from ONE `NativeEndState` built in `_native_finish_locked`, and the store is cleared microseconds later by the same exit path. Fixing the single pure `native_end_hint` repairs all three surfaces at once with no change to the frame codec, the expiry, or the wind-down.
- **The contract's chosen remedy (of the bug report's two options)**: report `recoverable:false` for shutdown — not "stop expiring" — because §4.8.1 C forbids promising durable recovery past exit, and the process is going away. The bug report's alternative (hand the text to the client in the terminal frame) is a v1 wire change, explicitly out of scope.
- **Scope discipline.** No adapter edits (T4.S1/T4.S2 consume the corrected flag), no `_retire_sessions`/`terminate_native`/expiry changes, no frame-key change, no host-failure change (a dead recorder child is not a shutdown and may still expose retained text).

## What

Add the shutdown branch at the top of `native_end_hint`; update the two docstrings; add one socket test, one pure test, and extend two teardown tests.

### Success Criteria

- [ ] `native_end_hint`: shutdown → `(False, NATIVE_HINT_NONE)` for every snapshot shape (a-c above).
- [ ] Production-pump quit test (RED today → GREEN after) asserts the exact 4-key frame, `native_last_end()` (`recoverable False`, `hint "none"`, `possibly_applied True`), `status["native"]`, and store expiry.
- [ ] Teardown: pure hint test with non-shutdown controls; both exit entry points (`request_shutdown` + direct `shutdown()`) assert `recoverable/hint/frame/status/store`.
- [ ] Docstrings on `native_end_hint` and `NativeEndState` describe the shutdown exception incl. "lack of recovery does not prove an edit was unapplied".
- [ ] All three native suites green; `test_daemon.py` no NEW failure names; diff == the three files.

## All Needed Context

### Context Completeness Check

_Pass._ The funnel (three exit paths → `terminate_native` → `_native_finish_locked` → `native_end_hint`) is traced with line numbers; the exact one-line edit and both docstrings are given; the bug and the fix were BOTH exercised live on the production pump with recorded outputs; every existing assertion that touches shutdown/recoverable was enumerated and classified (stays green / must extend); the two test harnesses' helpers and imports are verified; the parallel sibling's overlapping files are identified with an append-only discipline. Pure Python + fake host + private socket; no mic/CUDA/desktop/systemd.

### Documentation & References

```yaml
# MUST READ — the funnel, the live repro + fix outputs, the test plan, the docstring text (this task's own research)
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M1T3S1/research/bug003_shutdown_recoverable.md
  why: "§1 the funnel diagram (request_shutdown :4392 / shutdown :4700 / _retire_sessions :5500 →
        terminate_native → _end_native_locked → _native_finish_locked :3763 → native_end_hint :305 →
        NativeEndState → status/journal/frame; then _native_expire_at_exit :3924). §2 the LIVE repro output
        (recoverable:true / hint=recover_maybe_applied / recover(SID)→None). §3 the one-line fix + its LIVE
        validated output (recoverable:false / hint=none / possibly_applied=True / 4 keys). §4 what is NOT
        touched (desktop_warning, _NATIVE_ABNORMAL, frame keys, expiry, existing tests — with the three
        non-shutdown `recoverable:True` pins identified). §5 the exact test bodies. §6 the docstring text.
        §7 the parallel append-only rule."
  critical: "§3 is the implementation; §5 is the test plan. The status block carries hint as the STRING
            'none' (NativeStatus), not Python None — the probe showed {'hint': 'none'}."

# THE POLICY POINT (the only logic edit)
- file: voice_typing/daemon.py
  why: "native_end_hint :305-316 (pure; branches: None→(False,NONE); cancelled&&!possibly_applied→(False,NONE);
        possibly_applied→(True,RECOVER_MAYBE_APPLIED); else (True,RECOVER)). Consumed ONLY by
        _native_finish_locked :3776. NativeEndState consumer-contract docstring :328-370 (the 'Daemon exit
        clears the store (no durable recovery promised)' + 'Adapters …' lines to amend). request_shutdown
        :4360 (terminate at :4392, expire at :4397); shutdown :4666 (terminate :4700, expire :4701);
        _retire_sessions :5484 (terminate only, token-scoped)."
  pattern: "Early-return exceptions precede the snapshot branches (mirror the existing `cancelled` guard).
            Docstrings are Mode A — add, don't restructure."
  gotcha: "Do NOT touch terminate_native/_end_native_locked/_native_finish_locked/_native_expire_at_exit/
           _retire_sessions — the fix belongs at the ONE pure policy function. Do NOT special-case
           `_handle_dead_host` (host failure ≠ shutdown). Do NOT drop possibly_applied from NativeEndState."

# THE PRODUCTION-PUMP HARNESS (the socket test)
- file: tests/test_native_socket.py
  why: "_build_env(tmp_path, monkeypatch) :186 (real ControlServer on a private socket + fake host via
        host_factory); `env` fixture :213 (srv.stop + pump-thread leak assert); Client :120 (recv/expect);
        _owner_listening(e) :233 (editor-start → starting → listening); _emit_final(e, uid, text) :250
        (production on_final route); SID/SID2 constants. The sibling quit test :791
        `test_quit_retires_owner_and_srv_stop_is_clean` asserts recoverable False because its owner had NO
        offer — it stays green and is the structural template."
  pattern: "New test mirrors :791 but inserts `_emit_final(env, 7, 'unacked words here')` +
            `assert c.expect()['event'] == 'final'` BEFORE the quit, then asserts the exact ended dict."
  gotcha: "APPEND at END in its own banner section — P1.M1.T2.S2 (parallel) ALSO appends production-pump
           cases to this file. Never rewrite the file; if T2.S2 landed first, append after it."

# THE UNIT + TEARDOWN HARNESS
- file: tests/test_native_teardown.py
  why: "Already imports NATIVE_HINT_NONE / _RECOVER / _RECOVER_MAYBE_APPLIED / native_end_hint (:26-32).
        _make() :124; _listening_native(d, host, ends, sid) :132; _settling(d, fc, mt, ends) :169 (one
        accepted final queued UN-OFFERED, DRAINING, settle budget armed → possibly_applied False there);
        _Teardown :199 (set_native_teardown recorder); _Sink :187. The two shutdown tests :461 and :492
        assert reason + store expiry but NOT recoverable — extend them."
  gotcha: "In `_settling` the final is un-offered → possibly_applied is False; the possibly_applied=True
           case is covered by the socket test's unACKed OFFER. Build the pure-test snapshot with the REAL
           NativeRecoverySnapshot (session_recovery.py:302-308: session_id, text, truncated,
           possibly_applied, final_count, end_reason, ended_monotonic)."

# THE SPEC + THE MANDATE
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/native_lifecycle.md
  why: "'BUG-003 and adapter notifications': 'Choose recoverable:false/no command hint for all shutdown ends
        at the shared hint policy; do not change v1 frame keys, keep expiry, and keep non-shutdown retention
        and possibly_applied diagnostics. A shutdown ends without ASR drain; a host failure is not a
        shutdown… Add a production socket quit case with an offered/unACKed final and teardown coverage for
        direct shutdown/SIGTERM-like entry points.'"
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/prd_snapshot.md
  why: "h3.2 (BUG-003): the reproduction (`_emit_final(env, 7, 'unacked words here')` → no ack → quit →
        ended{shutdown, recoverable:true} → store cleared) and the two remedies; h2.5: 'at shutdown either
        report recoverable:false (and give the adapters a truthful shutdown message) or stop expiring…'."
  critical: "This task implements the recoverable:false remedy. The adapter messages are T4.S1/T4.S2."

# THE PARALLEL SIBLING — overlapping files, disjoint regions
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M1T2S2/PRP.md
  why: "T2.S2 (implementing) edits daemon.py step()/native_lost (+ docstrings) and APPENDS loss-drain cases to
        tests/test_native_socket.py. Its new tests assert `ended(target_lost, recoverable:true)` — a
        NON-shutdown reason, unaffected by this fix."
  critical: "daemon.py: disjoint functions — apply this task's edit on top of whatever T2.S2 left (never
            revert its hunks). test_native_socket.py: both append — separate banner sections, append-only."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/daemon.py            # native_end_hint :305 (THE edit); NativeEndState docstring :328-370;
                                  # _native_finish_locked :3763; _native_expire_at_exit :3924;
                                  # request_shutdown :4360; shutdown :4666; _retire_sessions :5484.   ← EDIT
tests/test_native_socket.py       # _build_env :186; env :213; Client :120; quit test :791 (template).  ← APPEND
tests/test_native_teardown.py     # hint imports :26-32; _settling :169; shutdown tests :461/:492.   ← EXTEND + ADD
# T2.S2 (parallel): daemon.py step()/native_lost + appends to test_native_socket.py — DISJOINT regions.
```

### Desired Codebase tree with files to be changed

```bash
voice_typing/daemon.py            # EDIT: +4 lines in native_end_hint (shutdown branch); Mode A on 2 docstrings.
tests/test_native_socket.py       # APPEND: test_quit_with_unacked_final_ends_shutdown_not_recoverable (banner section at END).
tests/test_native_teardown.py     # ADD: test_native_end_hint_shutdown_never_promises_recovery (pure);
                                  # EXTEND: test_shutdown_expires_recovery_and_ends_without_drain,
                                  #          test_shutdown_method_alone_expires_recovery.
# No new files. No adapter / expiry / frame / _retire_sessions / terminate_native changes.
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — FIX AT THE PURE POLICY FUNCTION ONLY. native_end_hint() is consumed solely by
# _native_finish_locked, which feeds NativeEndState → frame, status["native"], journal, and the teardown
# callback in ONE build. One early return repairs every surface. Do NOT patch terminate_native,
# request_shutdown, shutdown, _retire_sessions, or build_ended_frame.

# CRITICAL #2 — KEEP possibly_applied TRUTHFUL. NativeEndState.possibly_applied is computed from the
# snapshot INDEPENDENTLY of the hint (daemon.py:3779-3780). After the fix a shutdown end reads
# recoverable=False, hint="none", possibly_applied=True when an offer write was attempted. Do NOT zero it
# — PRD §4.8.1 C "Do not claim text was definitely unapplied"; the adapters' truthful shutdown notice
# depends on this diagnostic staying available on native_last_end().

# CRITICAL #3 — THE FRAME IS EXACTLY FOUR KEYS. Assert the ended frame with FULL dict equality
# ({"event","id","reason","recoverable"}) — that simultaneously proves no hint/command text leaked onto the
# wire and that the v1 codec still accepts it (build_ended_frame is the only builder; do not touch it).

# CRITICAL #4 — status["native"] CARRIES hint AS THE STRING "none". NativeStatus("ended", id, reason,
# recoverable, hint) — the probe printed {'hint': 'none'}. Assert == "none", not `is None`.

# CRITICAL #5 — BOTH EXIT ENTRY POINTS, NOT JUST quit. request_shutdown() (the SIGTERM/quit path) and a
# DIRECT shutdown() (the main()-finally path when request_shutdown did not already end it) both terminate
# with reason "shutdown" through the same funnel. Extend BOTH existing teardown tests (:461 and :492).

# GOTCHA #6 — _settling's FINAL IS UN-OFFERED (possibly_applied False there). The possibly_applied=True
# end-to-end case is the socket test's unACKed OFFER (write attempted, no ACK). Don't assert True in the
# _settling-based test; assert the frame/recoverable/hint there.

# GOTCHA #7 — THE RED TEST IS RED FOR THE RIGHT REASON. Run the new socket test BEFORE the daemon.py edit:
# it must fail on `ended == {...recoverable: False}` with the actual `recoverable: true` (and hint
# 'recover_maybe_applied'). If it fails elsewhere, fix the test first (harness slip), then the source.

# GOTCHA #8 — APPEND-ONLY ON test_native_socket.py (shared with parallel T2.S2). Add a distinct banner
# section at the END; never reorder or rewrite existing tests. On daemon.py, edit only native_end_hint's
# body + the two docstrings — leave T2.S2's step()/native_lost hunks exactly as found.

# GOTCHA #9 — DO NOT TOUCH: adapters (integrations/pi, integrations/neovim — T4.S1/T4.S2),
# _NATIVE_DESKTOP_WARN_REASONS (shutdown is deliberately absent → no desktop popup), _NATIVE_ABNORMAL
# (shutdown still WARNING-logged), _native_expire_at_exit (still runs), the no-drain wind-down.

# GOTCHA #10 — FULL PATHS + two timeouts: `timeout 600 .venv/bin/pytest <files> -q` (bash-tool ≥ 660).
# test_daemon.py: `timeout 500`, diff FAILED NAMES against tests/G1_BASELINE.md's CPU addendum (the
# 20-name set-diff rule) — no NEW names. pytest only (no ruff/mypy). Never bare python/pytest/uv.
# Never stop the live systemd service (all tests use the private socket + fake host).
```

## Implementation Blueprint

### Data models and structure

No schema change. `NativeEndState` (frozen dataclass: session_id, reason, cause, recoverable, possibly_applied, hint) and `NativeStatus` keep their fields; only the VALUES for reason `shutdown` change (recoverable False, hint "none"). `build_ended_frame` unchanged (4 keys).

### Implementation Tasks (ordered by dependencies — TDD)

```yaml
Task 1: WRITE THE RED TESTS FIRST
  - (1a) tests/test_native_socket.py — APPEND at END, under a banner:
        # === BUG-003 / P1.M1.T3.S1: shutdown never promises recovery ==========================
        def test_quit_with_unacked_final_ends_shutdown_not_recoverable(env):
            """BUG-003: quit with an OFFERED, un-ACKed final. request_shutdown expires the native store at
            exit, so the terminal frame must NOT promise recovery: ended{shutdown, recoverable:false} with
            exactly four keys; native_last_end keeps the truthful possibly_applied diagnostic (the offer write
            WAS attempted — lack of recovery does not prove the edit was unapplied); status agrees; the store
            is empty afterwards (no durable recovery past exit, PRD §4.8.1 B/C)."""
            c = _owner_listening(env)
            _emit_final(env, 7, "unacked words here")
            assert c.expect()["event"] == "final"          # the offer reached the owner …
            # … and is deliberately NEVER acknowledged
            other = Client(env.path)
            other.send({"cmd": "quit"})
            assert other.recv() == {"ok": True, "shutting_down": True}
            ended = c.expect()
            assert ended == {"event": "ended", "id": SID, "reason": "shutdown",
                             "recoverable": False}, ended   # 4 keys; no hint/command text
            assert c.recv() is None
            st = env.d.native_last_end()
            assert st is not None and st.reason == "shutdown"
            assert st.recoverable is False and st.hint == "none"
            assert st.possibly_applied is True               # diagnostic PRESERVED
            assert env.d.status_snapshot()["native"] == {
                "state": "ended", "id": SID, "reason": "shutdown",
                "recoverable": False, "hint": "none"}
            assert env.d._native_recovery.recover(SID) is None   # expired at exit — hence no promise
  - (1b) tests/test_native_teardown.py — ADD (pure) + EXTEND the two shutdown tests per research §5:
        def test_native_end_hint_shutdown_never_promises_recovery():
            """BUG-003 (pure policy): EVERY shutdown end is (False, none) — with nothing retained, with an
            un-offered final, and with a possibly-applied offer (the exit wipes the store either way).
            Non-shutdown reasons keep their mapping (controls)."""
            from voice_typing.session_recovery import NativeRecoverySnapshot
            def snap(pa: bool):
                return NativeRecoverySnapshot(SID, TEXT, False, pa, 1, "shutdown", 0.0)
            assert native_end_hint("shutdown", None) == (False, NATIVE_HINT_NONE)
            assert native_end_hint("shutdown", snap(False)) == (False, NATIVE_HINT_NONE)
            assert native_end_hint("shutdown", snap(True)) == (False, NATIVE_HINT_NONE)
            # controls — the non-shutdown mapping is byte-identical:
            assert native_end_hint("timeout", snap(True)) == (True, NATIVE_HINT_RECOVER_MAYBE_APPLIED)
            assert native_end_hint("cancelled", snap(True)) == (True, NATIVE_HINT_RECOVER_MAYBE_APPLIED)
            assert native_end_hint("cancelled", snap(False)) == (False, NATIVE_HINT_NONE)
            assert native_end_hint("target_lost", None) == (False, NATIVE_HINT_NONE)
        EXTEND test_shutdown_expires_recovery_and_ends_without_drain (after `d.request_shutdown()`):
            st = d.native_last_end()
            assert st.recoverable is False and st.hint == NATIVE_HINT_NONE
            assert st.frame() == build_ended_frame(SID, "shutdown", False)
            assert td_cb.states[0].recoverable is False and td_cb.states[0].hint == NATIVE_HINT_NONE
            nat = d.status_snapshot()["native"]
            assert nat["recoverable"] is False and nat["hint"] == "none"
        EXTEND test_shutdown_method_alone_expires_recovery (the DIRECT shutdown() entry) with the same
        native_last_end()/frame/status asserts.
  - RUN (expect RED on the socket test and the pure test; the extended teardown asserts also red):
        timeout 600 .venv/bin/pytest tests/test_native_socket.py tests/test_native_teardown.py -q -k "shutdown or quit_with_unacked" 2>&1 | tail -8

Task 2: EDIT voice_typing/daemon.py — native_end_hint (verbatim)
  - OLD (first lines of the body):
        if snapshot is None:
            return False, NATIVE_HINT_NONE
  - NEW (insert BEFORE the None branch):
        if reason == "shutdown":
            # BUG-003 (P1.M1.T3.S1): request_shutdown()/shutdown() expire the native recovery store at
            # exit (_native_expire_at_exit), so a `recoverable:true` end would point the editor at
            # `voicectl recover <id>` against a daemon that no longer holds the text (PRD §4.8.1 B:
            # shutdown cleans up "without promising a recoverable drain"; §4.8.1 C: no durable recovery
            # past restart). The possibly-applied diagnostic stays truthful in NativeEndState — lack of
            # recovery does NOT prove an edit was unapplied.
            return False, NATIVE_HINT_NONE
  - DOCSTRING (native_end_hint) — append:
        "SHUTDOWN EXCEPTION (BUG-003): reason 'shutdown' NEVER advertises recovery — the exit path wipes
        the store immediately after this hint is computed — so the `ended` frame carries recoverable:false
        and no hint, with or without an unsettled offer. NativeEndState.possibly_applied still reports
        whether an offer write was attempted; lack of recovery does not prove an edit was unapplied."
  - DOCSTRING (NativeEndState consumer contract) — amend two sentences: after "Daemon exit clears the
    store (no durable recovery promised)." add "A `shutdown` end therefore always carries
    recoverable == false / hint 'none' (BUG-003) — never a recovery promise."; and in the Adapters
    line append "For reason 'shutdown' do NOT render a recovery command (recoverable is always false);
    the shutdown warning must not claim the words were definitely not typed."
  - DO NOT: change any other function; drop possibly_applied; touch the frame builder or expiry.

Task 3: VERIFY — GREEN + no regression
  - timeout 600 .venv/bin/pytest tests/test_native_socket.py tests/test_native_teardown.py tests/test_native_lifecycle.py -q   → all green
  - timeout 500 .venv/bin/pytest tests/test_daemon.py -q --tb=no → FAILED-name set == the G1 CPU-addendum 20 (no new names)
  - If committing: "P1.M1.T3.S1: BUG-003 — shutdown ends never promise recovery (native_end_hint); quit-with-unACKed-final
    pump test + direct-shutdown teardown coverage; docstrings".
```

### Implementation Patterns & Key Details

```python
# THE WHOLE FIX (at the one pure policy boundary consumed by _native_finish_locked):
def native_end_hint(reason, snapshot):
    if reason == "shutdown":
        return False, NATIVE_HINT_NONE          # exit wipes the store — never promise recovery
    if snapshot is None:                        # … existing branches byte-identical …
        return False, NATIVE_HINT_NONE
    if reason == "cancelled" and not snapshot.possibly_applied:
        return False, NATIVE_HINT_NONE
    if snapshot.possibly_applied:
        return True, NATIVE_HINT_RECOVER_MAYBE_APPLIED
    return True, NATIVE_HINT_RECOVER

# WHAT ONE FIX REPAIRS (all read the same NativeEndState): the 4-key `ended` frame (pump sends
# state.frame()), status["native"] (NativeStatus("ended", id, reason, recoverable, hint)), the journal
# line (recoverable=%s hint=%s), and the teardown callback's state — while possibly_applied stays truthful.
```

### Integration Points

```yaml
DOWNSTREAM CONSUMERS (the contract's OUTPUT):
  - P1.M1.T4.S1 (Neovim notices) / P1.M1.T4.S2 (Pi notices): key their terminal warning on the
    daemon-authoritative `recoverable`. With shutdown now always false, they render a plain "dictation
    ended (shutdown)" warning — no `voicectl recover` command, and no claim that the words were definitely
    not typed (possibly_applied may be true; it is simply not on the 4-key wire).
PARALLEL — P1.M1.T2.S2 (implementing): daemon.py step()/native_lost + appends to test_native_socket.py.
  Its new cases assert `ended(target_lost, recoverable:true)` — non-shutdown, unaffected. Append-only on
  the shared test file; disjoint functions on daemon.py.
UPSTREAM / UNCHANGED: request_shutdown/shutdown/_retire_sessions (still terminate with reason "shutdown"
  and still expire), terminate_native (no drain, idempotent, mic release), build_ended_frame (4 keys),
  _NATIVE_DESKTOP_WARN_REASONS (shutdown absent → no popup), _handle_dead_host (host failure ≠ shutdown).
```

## Validation Loop

> Full paths; two timeouts (inner `timeout`, bash-tool ≥ +60). pytest only. No live service, no mic/CUDA.

### Level 1: The edit landed (and only where intended)

```bash
cd /home/dustin/projects/voice-typing
grep -nB1 -A2 'if reason == "shutdown":' voice_typing/daemon.py          # the early return inside native_end_hint
grep -c 'BUG-003' voice_typing/daemon.py                                   # >= 2 (comment + docstring)
.venv/bin/python -m py_compile voice_typing/daemon.py && echo "compiles"
git diff voice_typing/daemon.py | grep -E '^[+-]' | grep -vE '^[+-]{3}' | grep -vE 'shutdown|BUG-003|NATIVE_HINT_NONE|recover|possibly|adapter|Adapters|store|promis|^[+-]\s*#|^[+-]\s*"""|^[+-]\s*$' || echo "L1 PASS: only the hint branch + docstrings changed"
```

### Level 2: The new/extended tests are green; the native suites are green

```bash
cd /home/dustin/projects/voice-typing
timeout 600 .venv/bin/pytest tests/test_native_socket.py tests/test_native_teardown.py tests/test_native_lifecycle.py -q 2>&1 | tail -4
# Expected: all green (incl. test_quit_with_unacked_final_ends_shutdown_not_recoverable,
# test_native_end_hint_shutdown_never_promises_recovery, and the two extended shutdown tests).
```

### Level 3: The behavioral proof (hermetic inline — the research probe, post-fix)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python - <<'PY'
import sys, pathlib, tempfile, shutil, json, pytest
sys.path.insert(0, "tests"); import test_native_socket as ns
mp = pytest.MonkeyPatch(); tmp = pathlib.Path(tempfile.mkdtemp(dir="/tmp", prefix="vt-bug003-"))
try:
    e = ns._build_env(tmp, mp); c = ns._owner_listening(e)
    ns._emit_final(e, 7, "unacked words here"); assert c.expect()["event"] == "final"
    o = ns.Client(e.path); o.send({"cmd": "quit"}); o.recv()
    ended = c.expect(); print(json.dumps(ended))
    st = e.d.native_last_end(); print(st.recoverable, st.hint, st.possibly_applied, e.d.status_snapshot()["native"])
    assert ended == {"event":"ended","id":ns.SID,"reason":"shutdown","recoverable":False}
    assert st.recoverable is False and st.hint == "none" and st.possibly_applied is True
    assert e.d._native_recovery.recover(ns.SID) is None
    print("L3 PASS")
finally:
    e.srv.stop(); ns._until(lambda: len(e.sessions) == 0, timeout=5.0); mp.undo(); shutil.rmtree(tmp, ignore_errors=True)
PY
```

### Level 4: No daemon regression + scope guards

```bash
cd /home/dustin/projects/voice-typing
timeout 500 .venv/bin/pytest tests/test_daemon.py -q --tb=no 2>&1 | grep '^FAILED' | sed 's/FAILED //;s/ - .*//' | sort > /tmp/vt_d.txt
# diff /tmp/vt_d.txt against tests/G1_BASELINE.md's CPU-addendum names — NO new names; rm /tmp/vt_d.txt
git diff --name-only   # == {voice_typing/daemon.py, tests/test_native_socket.py, tests/test_native_teardown.py}
git diff --exit-code -- voice_typing/session_recovery.py voice_typing/editor_session.py integrations/ && echo "L4 PASS: store/queue/adapters untouched" || echo "L4 CHECK"
git diff voice_typing/daemon.py | grep -E '^-' | grep -vE '^---' | grep -vE '^\-\s*$' || echo "L4 PASS: no deleted lines in daemon.py (purely additive)"
systemctl --user is-active voice-typing >/dev/null 2>&1 && echo "note: live unit still active (never touched)" || true
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: the shutdown branch exists only in `native_end_hint`; compiles; daemon.py diff is additive and confined to the hint + 2 docstrings.
- [ ] L2: the three native suites green (new + extended tests included).
- [ ] L3: inline production-pump proof — exact 4-key frame `recoverable:False`, `hint "none"`, `possibly_applied True`, store expired.
- [ ] L4: `test_daemon.py` failure-name set == the G1 CPU-addendum set; diff == the three files; store/queue/adapters untouched.

### Feature Validation
- [ ] Every shutdown end (with/without an unsettled offer; via quit/SIGTERM `request_shutdown` or direct `shutdown()`) → `recoverable:false`, `NATIVE_HINT_NONE`.
- [ ] `possibly_applied` diagnostic preserved and truthful; non-shutdown reasons' recovery mapping byte-identical (pure controls).
- [ ] Expiry, no-drain wind-down, idempotency, 4-key frame, WARNING journal, no desktop popup for shutdown — all unchanged.

### Code Quality / Scope Validation
- [ ] Fix at the single pure policy function; no adapter/expiry/frame/retire/terminate changes; no host-failure change.
- [ ] RED-first honored (the socket test failed for the right reason before the edit); no existing test weakened.
- [ ] Append-only on the shared `test_native_socket.py`; T2.S2's daemon.py hunks preserved.

### Documentation & Deployment
- [ ] Mode A: `native_end_hint` + `NativeEndState` docstrings state the shutdown exception and "lack of recovery does not prove an edit was unapplied"; adapters told not to render a recovery command for shutdown.

---

## Anti-Patterns to Avoid

- ❌ Don't patch `terminate_native`/`request_shutdown`/`shutdown`/`_retire_sessions`/`build_ended_frame` — the one pure `native_end_hint` is the single source for frame + status + journal + teardown state. (CRITICAL #1.)
- ❌ Don't zero `possibly_applied` for shutdown — it's a truthful diagnostic; PRD §4.8.1 C forbids claiming the text was definitely unapplied. (CRITICAL #2.)
- ❌ Don't stop expiring the store instead (the bug report's other option) — §4.8.1 C forbids promising durable recovery past exit; the contract chose `recoverable:false`.
- ❌ Don't loosen the frame assertion to `ended["recoverable"] is False` alone — assert the FULL 4-key dict (proves no hint text leaked and the codec still validates). (CRITICAL #3.)
- ❌ Don't assert `hint is None` in the status block — it is the string `"none"`. (CRITICAL #4.)
- ❌ Don't cover only the quit path — the direct `shutdown()` entry must agree too. (CRITICAL #5.)
- ❌ Don't assert `possibly_applied is True` in the `_settling`-based test (its final is un-offered). (GOTCHA #6.)
- ❌ Don't rewrite/reorder `tests/test_native_socket.py` or revert T2.S2's parallel hunks in daemon.py — append-only. (GOTCHA #8.)
- ❌ Don't touch the adapters (T4.S1/T4.S2), the desktop-warning reason set, `_NATIVE_ABNORMAL`, or `_handle_dead_host`. (GOTCHA #9.)
- ❌ Don't stop the live systemd service; don't run pytest without both timeouts; don't invent ruff/mypy gates.

---

## Confidence Score

**9.5/10** for one-pass implementation success. Both the defect and the fix were **exercised live on the production `ControlServer` + owner pump** with recorded outputs — the implementer transcribes a proven one-line edit and proven assertions (the socket test body IS the probe). Every existing assertion touching shutdown/recoverable was enumerated and classified (all stay green; two are extended). The parallel sibling's overlap (daemon.py disjoint functions; a shared append-only test file) is explicitly disciplined. The −0.5 is the residual chance of merge friction with T2.S2's concurrent appends or a harness slip in the teardown extensions — both caught immediately by L2's three-suite gate and the L1 additive-diff check.

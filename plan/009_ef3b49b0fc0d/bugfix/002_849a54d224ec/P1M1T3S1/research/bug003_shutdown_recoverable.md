# Research: BUG-003 — shutdown recovery promise (REPRODUCED + FIX VALIDATED live)

**Status:** Bug reproduced AND fix validated end-to-end on the PRODUCTION `ControlServer` + owner pump
(`tests/test_native_socket.py::_build_env`: private socket, fake host, no systemd) via throwaway probes
(no files written). Read-only. Load-bearing source for `P1M1T3S1/PRP.md`.

## 1. The funnel — ONE pure function is the common policy boundary

All three exit paths converge on a single hint function:
```
request_shutdown()  (daemon.py:4392)  ─┐
shutdown()          (daemon.py:4700)  ─┼─► terminate_native("shutdown", cause="shutdown")
ControlServer._retire_sessions (:5500)┘        │ _end_native_locked(reason, cause)
                                               └► _native_finish_locked(rec, facts)   (:3763)
                                                     ├ end_session(sid, reason)   # store: retain ONLY unconfirmed
                                                     ├ snapshot = recover(sid)     # truth AFTER end_session
                                                     ├ recoverable, hint = native_end_hint(rec.reason, snapshot)  ← THE POLICY POINT (:305)
                                                     └ NativeEndState(session_id, reason, cause, recoverable,
                                                                       possibly_applied=snapshot.possibly_applied, hint)
                                                         → _native_last_end / _publish_native_status_locked (status["native"])
request_shutdown/shutdown then call _native_expire_at_exit() (:3924) → store.clear()
```
`native_end_hint` today (:305-316): None→(False,NONE); cancelled&&!possibly_applied→(False,NONE);
possibly_applied→(True,RECOVER_MAYBE_APPLIED); else (True,RECOVER). **No shutdown exception** — an
unsettled offer at shutdown yields (True, "recover_maybe_applied") while the store is wiped right after.

`_retire_sessions` does NOT itself expire — but it only runs from `ControlServer.stop()`, which the quit
path reaches AFTER `request_shutdown()` already expired. Same frame either way (terminates via the same
funnel). `_handle_dead_host` is NOT a shutdown (host failure) — research doc: may still expose retained text.

## 2. LIVE REPRODUCTION (today, HEAD) — quit with an offered/unACKed final

```
owner LISTENING → _emit_final(e, 7, "unacked words here") → owner gets {"event":"final","seq":1}; NO ack
second connection {"cmd":"quit"} → {"ok":true,"shutting_down":true}
owner receives: ENDED FRAME {"event":"ended","id":SID,"reason":"shutdown","recoverable":true}     ← BUG
native_last_end: reason=shutdown recoverable=True hint=recover_maybe_applied possibly_applied=True
status.native:  {state:ended, reason:shutdown, recoverable:True, hint:recover_maybe_applied}
journal:        "…ended id=… reason=shutdown cause=shutdown recoverable=True hint=recover_maybe_applied"
store after exit: recover(SID) -> None       ← the promise is unfulfillable
```

## 3. THE FIX (one early return at the policy boundary) — VALIDATED live

```python
def native_end_hint(reason, snapshot):
    if reason == "shutdown":                 # BUG-003: exit wipes the store — never promise recovery
        return False, NATIVE_HINT_NONE
    …existing branches unchanged…
```
Monkeypatched into the live daemon and re-run through the SAME production path:
```
ENDED FRAME: {"event":"ended","id":SID,"reason":"shutdown","recoverable":false}      ← 4 keys intact
native_last_end: recoverable=False hint=none possibly_applied=True   ← diagnostic PRESERVED
status.native:  {state:ended, reason:shutdown, recoverable:False, hint:none}
journal:        "…recoverable=False hint=none"
```
`possibly_applied` stays truthful (an offer write WAS attempted) — "lack of recovery does not prove an
edit was unapplied" — it is simply no longer surfaced as a recoverable promise. Non-shutdown reasons
(cancelled / timeout / target_lost / disconnected / delivery_failed) keep their existing mapping.

## 4. What else is (and is NOT) touched by the fix — verified

- `desktop_warning` (:377): `_NATIVE_DESKTOP_WARN_REASONS = {disconnected, timeout}` — shutdown is NOT in
  it → `None` → unaffected. (Editor alive → it warns itself from the `ended` frame.)
- `build_ended_frame` / `NativeEndState.frame()`: EXACTLY 4 keys — unchanged (v1 codec rejects a 5th).
- `_NATIVE_ABNORMAL` includes "shutdown" → still logs at WARNING — unchanged.
- Expiry (`_native_expire_at_exit`), no-drain semantics, `terminate_native` idempotency, the settle-watchdog
  retirement, `_disarm` in the same hold — ALL unchanged.
- Existing tests: `test_quit_retires_owner_and_srv_stop_is_clean` asserts `recoverable: False` (owner had NO
  offer → already False) — stays green. `test_shutdown_expires_recovery_and_ends_without_drain` /
  `test_shutdown_method_alone_expires_recovery` assert reason + store expiry, NOT recoverable — stay green.
  The three `"recoverable": True` pins in test_native_socket.py (:562 stale-ACK delivery_failed, :650
  overflow delivery_failed, :840 busy) are NON-shutdown → unaffected. Only `native_end_hint("stopped", None)`
  is unit-tested directly today (teardown:291) — the shutdown branch has NO direct test.

## 5. Test plan (mirror the existing harnesses exactly)

**tests/test_native_socket.py** (append at END — T2.S2 also appends there; distinct section):
`test_quit_with_unacked_final_ends_shutdown_not_recoverable`: `c=_owner_listening(env)`;
`_emit_final(env, 7, "unacked words here")`; `assert c.expect()["event"]=="final"` (no ack);
`other=Client(env.path); other.send({"cmd":"quit"}); other.recv()`;
`ended=c.expect()` → `== {"event":"ended","id":SID,"reason":"shutdown","recoverable":False}` (exact dict ==
proves 4 keys + no hint text); `c.recv() is None`; `st=env.d.native_last_end()` →
`st.recoverable is False and st.hint=="none" and st.possibly_applied is True`;
`env.d.status_snapshot()["native"] == {"state":"ended","id":SID,"reason":"shutdown","recoverable":False,"hint":"none"}`;
`env.d._native_recovery.recover(SID) is None`. RED today (recoverable True), GREEN after.

**tests/test_native_teardown.py** (imports `native_end_hint`, `NATIVE_HINT_*` already present at :26-32):
- `test_native_end_hint_shutdown_never_promises_recovery` (PURE): for snapshots None / unoffered /
  possibly_applied=True (build a real `NativeRecoverySnapshot(session_id=SID, text=TEXT, truncated=False,
  possibly_applied=True, final_count=1, end_reason="shutdown", ended_monotonic=0.0)` — fields at
  session_recovery.py:302-308) → ALL `== (False, NATIVE_HINT_NONE)`. Controls: `("timeout", pa_snapshot)` →
  `(True, RECOVER_MAYBE_APPLIED)`; `("cancelled", pa_snapshot)` → `(True, RECOVER_MAYBE_APPLIED)`;
  `("cancelled", unoffered)` → `(False, NONE)` — the non-shutdown mapping is unchanged.
- EXTEND `test_shutdown_expires_recovery_and_ends_without_drain`: after `request_shutdown()` assert
  `st=d.native_last_end()`: `recoverable is False`, `hint == NATIVE_HINT_NONE`,
  `st.frame() == build_ended_frame(SID,"shutdown",False)`; `td_cb.states[0]` agrees;
  `d.status_snapshot()["native"]["recoverable"] is False` and `["hint"] == "none"` (hint None→"none"? NO:
  NativeStatus carries `hint` as the string "none" — the probe showed `'hint': 'none'`).
- EXTEND `test_shutdown_method_alone_expires_recovery` (the DIRECT `d.shutdown()` entry): same asserts on
  `native_last_end()` + status + `recover(SID) is None`.

## 6. Docstring edits (Mode A) — the two the contract names

- `native_end_hint` docstring: add the shutdown exception — "shutdown NEVER advertises recovery (BUG-003):
  request_shutdown/shutdown expire the store at exit, so a `recoverable:true` end would point the editor at
  `voicectl recover <id>` against a daemon that no longer holds the text. The possibly-applied diagnostic
  stays truthful in NativeEndState; lack of recovery does NOT prove an edit was unapplied."
- `NativeEndState` consumer-contract docstring: amend the "Daemon exit clears the store (no durable recovery
  promised)" line and the Adapters line: adapters must NOT render a recovery command for reason `shutdown`
  (recoverable is always false there); the shutdown warning must not claim the words were definitely not typed.

## 7. Scope / parallel

Files: `voice_typing/daemon.py` (native_end_hint body + 2 docstrings), `tests/test_native_socket.py`
(append), `tests/test_native_teardown.py` (extend 2 + add 1). Parallel P1.M1.T2.S2 edits daemon.py
`step()`/`native_lost` + appends production-pump cases to test_native_socket.py — DISJOINT regions; both
appends go at the END in separate banner sections (append, never rewrite). Downstream: T4.S1 (Neovim) /
T4.S2 (Pi) consume `recoverable:false` on shutdown to show a plain, truthful notice. No adapter edits here.

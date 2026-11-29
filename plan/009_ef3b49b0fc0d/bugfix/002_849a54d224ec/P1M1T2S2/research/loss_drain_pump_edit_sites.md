# Research Note — P1.M1.T2.S2: Retain the fenced loss final without ending the owner early (BUG-002)

Verified against HEAD `4eb5eae` (daemon.py line numbers current). S1's `OfferQueue.revocation_origin`
is NOT yet in the tree (parallel, "Ready") — treated as the contract; Task 0 gates on it.

## 1. The bug, precisely (pump `step()` daemon.py:536-585)

The single decision hold reads `revoked = bool(q.revoked)` and, after the off-lock sends, runs:
```python
if revoked and live:  # CRITICAL #12: overflow/stale-ACK revoke while still live
    reason = (revocation_reason if revocation_reason in END_REASONS else "delivery_failed")
    d.terminate_native(reason, cause="queue-revoked", token=self.token)   # :575-580
```
It cannot tell a queue that revoked ITSELF (overflow @:319, invalid enqueue/offer, failed/uncertain
write via `finish_offer(False)` @:354, invalid/foreign/stale ACK @:368-385, `check_deadline` @:394)
from one revoked by `native_lost` (`q.revoke(reason)` @:4173). So on the tick after a `lost`, the pump
ends the session while `_drain=True` and `_text_in_flight` is set → the in-flight final (retained
by `enqueue` → `REVOKED` retain-only, never offered) can still land in recovery ONLY IF the session
survives to the drain end — but `terminate_native` wipes that path: `ended{target_lost, recoverable:false}`
and `editor-recover → not_found`.

## 2. The end-state decision table (what the contract requires)

| situation at loss | required behavior |
|---|---|
| STARTING | end immediately (no capture) — existing `native_lost` branch @:4178 |
| LISTENING, no in-flight text | revoke + `_disarm()` + abort → ends once via the `_disarm` tail (`_native_mic_closed_locked` sees `q.revoked` → `_end_native_locked(q.revocation_reason)`) — existing @:4186-4190 |
| LISTENING, in-flight text | revoke + `begin_drain` + snapshot `_native_drain_boundary` + arm the 5 s ASR watchdog → **the pump must NOT end it** → final lands → `enqueue` retains → `_complete_drain` → `_disarm` → `_native_mic_closed_locked` ends with `target_lost`, recoverable per retained text |
| DRAINING (graceful-stop drain already active) | **reuse the active drain's bound**: revoke delivery + snapshot the boundary, do NOT end, do NOT restart the watchdog — **TODAY IT ENDS (@:4178) — a second bug the contract names** ("If an ASR drain is already active, reuse its bound and revoke delivery") |
| DRAINING (ACK-only settlement: `_drain` False, offers unsettled) | end immediately (existing) |
| duplicate `lost`/EOF/lease during the active drain | no-op (cannot shorten, restart, or re-arm) |
| queue FAULT (origin queue_fault) while live | terminate fast (the existing CRITICAL #12 behavior — kept, and it WINS precedence over a later loss) |

## 3. The three edit sites

**A. `step()` @:575-580** — restrict fail-fast to a CURRENT, token-matched QUEUE FAULT:
```python
if revoked and live and (q_snapshot.revocation_origin == "queue_fault"):
    ... terminate_native(reason, cause="queue-revoked", token=self.token)
```
Read `origin` INSIDE the same decision hold as `revoked` (one snapshot — the queue is a lock-free leaf
under `_lock`). `live` already encodes the token match (`_native_owner_live_locked` checks the owner
token); re-snapshot `d._native_queue is q` is not needed post-release because the terminate call is
itself token-fenced — but keep the decision on the snapshot taken under `_lock` (never re-read after
release). The existing post-revoke `begin_offer → None` / `ack → IGNORED` / `check_deadline → False`
inertness (S1 preserves it) means the "no ACK settlement after loss" requirement holds by construction
once the pump stops terminating.

**B. `native_lost` @:4178** — split the DRAINING branch: an ASR drain in flight (`self._drain` set)
must be REUSED, not ended:
```python
if r.stage is Stage.STARTING:
    rec = self._end_native_locked(reason, cause); flush = True
elif r.stage is Stage.DRAINING and self._drain:
    # loss during an active graceful ASR drain: reuse its bound, revoke delivery only
    self._native_drain_boundary = getattr(self._host, "capture_boundary", None)  # keep/refresh the snapshot
    # (no begin_drain, no watchdog re-arm, no end)
elif r.stage is Stage.DRAINING:
    rec = self._end_native_locked(reason, cause); flush = True   # ACK-only settlement → end now
else:  # LISTENING
    ... existing ...
```
Note `q.revoke(reason)` + `q.clear_pending()` already ran before this branch (@:4171-4174) — and
`revoke` is sticky (S1): a second `lost` during the drain returns None and changes nothing; the
`_native_drain_boundary` refresh is a whole-value snapshot of the SAME utterance (idempotent).

**C. `_native_mic_closed_locked` @:4073-4075** — UNCHANGED: it already ends with the revocation
reason when `q.revoked`, which is exactly the recovery-only end after the retained final. Verify (don't
edit) that `native_end_hint` computes `recoverable` from the recovery store's retained text (so a
retained drain final ⇒ `recoverable:true`; nothing retained ⇒ `false`). Docstring refresh only (Mode A).

## 4. Why the wrong boundary can never land (already enforced — verify, don't rebuild)

`_native_final_verdict` @:3547-3553 compares the relayed event's `(host_generation, arm_seq,
session_gen, utterance_id)` to the whole-value `_native_drain_boundary` snapshot → verdict `"drain"`
(dropped) for any OTHER utterance. `_native_reject_final` closes the utterance lifecycle so the run
loop never waits. Future/different-utterance/late finals are therefore refused by construction; the
S2 test must PROVE it (emit a final with a different uid during the drain → not retained, session
still ends via the watchdog).

## 5. Test harness (verified seams, tests/test_native_socket.py)

`_build_env(tmp_path, monkeypatch, *, cfg=None, host_cls=_BHost)` @186 → env with the PRODUCTION
`ControlServer` + pump threads + a fake host; `Client` @120 (frame reader); `_owner_listening(e, sid,
context, host)` @233; `_emit_final(e, uid, text)` @250 (sets `capture_boundary=_CaptureBoundary(3,1,1,uid)`
+ `relay_event=_ev(uid)`); `test_owner_lost_command` @682 (the nothing-in-flight control — keep);
`_text_returned(d)` (test_native_teardown.py:150 / test_native_lifecycle.py:142 — the run-loop tail
that triggers `_complete_drain`). The in-flight recipe from the bug report: `d._text_in_flight.set();
d._host.capture_boundary = _CaptureBoundary(3,1,1,77); d._host.relay_event = _ev(77)`.

## 6. Sibling boundaries

S1 (editor_session.py origin) — upstream; T1.S1 (prompt_engine) — disjoint; T3.S1 (shutdown hint) —
the `native_end_hint` shutdown branch, NOT this task (touch the hint policy only for the loss
recoverable computation if it's wrong — verify first); T4.S1/S2 (adapter warnings) — downstream
consumers of `ended{target_lost, recoverable:true}`; T3.S1 of P1.M3 (production stack) — downstream.

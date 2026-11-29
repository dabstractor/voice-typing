# PRP — P1.M1.T2.S2: Retain the fenced loss final without ending the owner early (BUG-002)

## Goal

**Feature Goal**: Make target loss / disconnect during an in-flight utterance drain the words **into recovery only** instead of ending the native session immediately. Today the production owner pump (`_NativeSession.step`, daemon.py:575-580) terminates on ANY live queue revocation — including the *intentional* one `native_lost` makes — so the owner gets `finishing` → `ended{target_lost, recoverable:false}` while `_drain`/`_text_in_flight` are still set, the drain final is never offered/retained-for-recovery-path, and `editor-recover` returns `not_found`. Fix: restrict the pump's fail-fast to a **current, token-matched queue FAULT** (using S1's `OfferQueue.revocation_origin`), let intentional (external) revocations keep the session DRAINING through the existing bounded ASR watchdog, and make a loss that arrives during an already-active graceful drain **reuse that drain's bound** instead of ending it. Then prove it on the **production pump** (the existing lifecycle test bypasses it).

**Deliverable** (1 source file + 1 test file edited):
1. `voice_typing/daemon.py` — (a) `step()`: terminate only when `revoked and live and origin == "queue_fault"` (origin read in the same `_lock` hold as `revoked`); (b) `native_lost`: the DRAINING branch splits — active ASR drain (`self._drain`) ⇒ reuse (revoke already done; refresh the boundary snapshot; no end, no re-arm); ACK-only settlement ⇒ end (unchanged); (c) Mode A docstrings on `native_lost` + `ControlServer` native v1 lifecycle: bounded recovery-only loss vs immediate queue/protocol faults.
2. `tests/test_native_socket.py` — production-pump cases (real `ControlServer` + owner threads via `_build_env`): `lost` with an utterance in flight → a real tick passes with **no early end and no offer** → release the final → `ended(target_lost, recoverable:true)` → `editor-recover` returns the exact text with `possibly_applied:false`; the EOF twin (assert `disconnected` via a NEW connection, never a frame on the closed one); loss during an active graceful-stop drain reuses its bound; duplicate `lost`/EOF during the drain is inert; a wrong-boundary final cannot land (watchdog still ends once); controls preserved (queue-fault fast-terminate still wins; Cancel discard; normal Stop drain; exactly-once end; STARTING / no-in-flight / ACK-only still end immediately).

**Success Definition**:
- (a) `step()` terminates on `revoked and live` ONLY when `q.revocation_origin == "queue_fault"`; an `external` revocation (loss/cancel/settle/lease) leaves the stage machine to finish the drain.
- (b) `lost` with in-flight text: the next ≥1 `step()` ticks emit NO `ended`, NO offer (`begin_offer` is inert on a revoked queue), stage stays DRAINING; after the drain final + `_text_returned`, exactly ONE `ended{reason: target_lost, recoverable: true}`; `editor-recover` returns the drained text; `possibly_applied` is `false` (no offer was ever attempted).
- (c) EOF (`c.close()`) with in-flight text: same daemon behavior; status via a NEW connection reports `ended`/`disconnected`; `editor-recover` returns the text. No assertion reads a frame from the closed connection.
- (d) Loss during an ACTIVE graceful-stop ASR drain (`_drain` set): the drain is reused (no second watchdog, no early end); ends once with the FIRST loss reason after the final lands.
- (e) Duplicate `lost`/EOF/lease callbacks during the active drain: no end, no restart, no re-arm (sticky revoke returns None; boundary snapshot idempotent).
- (f) A final of a DIFFERENT utterance during the drain is rejected (`_native_final_verdict` → `"drain"`), not retained; the watchdog still ends the session once (`target_lost`, recoverable per nothing-retained ⇒ `false`).
- (g) Preserved: queue-fault fast-terminate (overflow/stale-ACK/failed write/deadline) still ends immediately and WINS precedence over a later loss (sticky origin); Cancel discards; Stop drains normally with `finishing` before any offer; STARTING / no-in-flight / ACK-only-settlement loss ends immediately; exactly-once end.
- (h) `timeout 600 .venv/bin/pytest tests/test_native_socket.py tests/test_native_lifecycle.py tests/test_native_teardown.py tests/test_editor_offer_queue.py -q` → all green; no I/O or host waits under `_lock`; no mic/CUDA/desktop.
- (i) `git diff --name-only` == the two files.

## User Persona

**Target User**: the dictation user who edits the draft / moves the caret / loses the editor mid-sentence. Today the words they were still speaking at that instant vanish (`recoverable:false`, `voicectl recover → not_found`) while both adapters show a "may be recoverable" hint. After this fix those words are retained and recoverable.

## Why

- **PRD §4.8.1 B/C + acceptance #14** (BUG-002, Major): "`lost` invalidates and drains for recovery only"; "Loss/disconnect first revokes delivery, then gracefully drains at most the already-in-flight utterance into recovery only"; "Moving or losing the target stops insertion, shows a warning, and makes unconfirmed finals recoverable."
- **The root ambiguity is already being removed by S1**: `OfferQueue.revocation_origin` (`queue_fault` vs `external`, atomic + sticky) — this subtask is its consumer. The arch note (native_lifecycle.md): "Restrict fail-fast termination to a current, token-matched queue fault, including failures discovered by `finish_offer` or `check_deadline`."
- **The end path already exists**: `enqueue → REVOKED (retain-only)` keeps the final in `NativeRecovery`; `_complete_drain → _disarm → _native_mic_closed_locked` ends ONCE with `q.revocation_reason` (daemon.py:4073-4075). Once the pump stops short-circuiting, the recovery-only end falls out — the fix is to let the existing machine run.
- **The suite masks it**: `test_lost_revokes_first_then_drains_recovery_only` calls `native_lost()` with no pump; `test_owner_lost_command` has nothing in flight. The bug report's recommendation is explicit: "Add a production-pump test."
- **Scope discipline**: S1 owns the queue; T3.S1 owns the shutdown hint policy; T4.S1/S2 own the adapters' warnings. This task owns the pump decision + the `native_lost` DRAINING split + their docstrings + the pump-level tests.

## What

1. **`step()`** — read `origin` in the decision hold; terminate only on `queue_fault`.
2. **`native_lost`** — DRAINING + `_drain` (ASR drain active) ⇒ reuse; DRAINING without `_drain` (ACK-only) ⇒ end (unchanged).
3. **Docstrings (Mode A)** — `native_lost` + the `ControlServer` native v1 lifecycle doc: bounded recovery-only loss vs immediate queue/protocol faults; duplicate-loss inertness; EOF observed via a new connection.
4. **Tests** — the production-pump matrix above, on the real `ControlServer` with the fake host.

### Success Criteria

- [ ] `step()`'s terminate condition includes `revocation_origin == "queue_fault"` (origin snapshotted under `_lock` alongside `revoked`).
- [ ] `native_lost` reuses an active ASR drain (no end, no second watchdog); still ends immediately for STARTING / no-in-flight / ACK-only settlement.
- [ ] Pump test: `lost` in-flight → tick(s) with no `ended`/no offer → release → exactly one `ended(target_lost, recoverable:true)`; `editor-recover` returns the exact text; `possibly_applied:false`.
- [ ] EOF test: daemon-side identical; `disconnected`/`ended` observed through a NEW connection; recovery reply intact.
- [ ] Active-drain reuse test; duplicate-loss inertness test; wrong-boundary rejection + watchdog-ends-once test.
- [ ] Controls: queue-fault fast-terminate still wins; Cancel discard; Stop drain (`finishing` before offer); exactly-once end.
- [ ] All four native suites green; no I/O/host waits under `_lock`; only the two files change.

## All Needed Context

### Context Completeness Check

_Pass._ The pump's decision block, `native_lost`, `_native_mic_closed_locked`, `_complete_drain`, `_native_final_verdict` (the boundary gate), and `_native_on_loss` are read verbatim with current line numbers; the S1 contract (`revocation_origin`) is pinned; the test harness (`_build_env`, `_owner_listening`, `_emit_final`, `Client`, `_text_returned`, the in-flight recipe) is verified; and the decision table (including the second bug — loss during an active graceful drain ends early today) is settled in the research note.

### Documentation & References

```yaml
# MUST READ — the verified edit sites + the decision table + the harness
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M1T2S2/research/loss_drain_pump_edit_sites.md
  why: "§1 the bug (verbatim step() block :575-580); §2 the end-state decision table (incl. the
        DRAINING+active-ASR-drain case that native_lost ends early TODAY — the contract's 'reuse its
        bound'); §3 the three edit sites with code shapes; §4 why the wrong boundary cannot land
        (_native_final_verdict — verify, don't rebuild); §5 the harness seams + the in-flight recipe;
        §6 sibling boundaries."
  section: "§2 (decision table) and §3B (the native_lost split) are load-bearing."

# MUST READ — the arch mandate
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/native_lifecycle.md
  why: "§BUG-002: restrict fail-fast to a current, token-matched queue fault (incl. finish_offer/
        check_deadline discoveries); guard mutations after off-lock sends by stale identity; make
        post-revoke ACK/deadline work inert; no final offer after intentional loss; EOF cannot receive
        'ended' (observe status + editor-recover via a separate connection); native_lost reuses the
        5 s ASR watchdog + the boundary snapshot; duplicate lost/EOF/lease cannot shorten/restart;
        loss during an active graceful drain reuses its bound with delivery revoked; preserve immediate
        end for STARTING / no in-flight / ACK-only; preserve cancel/quit and queue-fault precedence;
        no host waits, socket writes or callbacks under _lock; no fallback into generic typing."
  critical: "Every clause maps to a Success Definition item or a test. The 'separate connection' rule
            for EOF is a TEST requirement — never read a frame from the closed socket."

# MUST READ — the provenance contract consumed (parallel S1)
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M1T2S1/PRP.md
  why: "OfferQueue.revocation_origin: None | 'queue_fault' | 'external', recorded atomically with the
        sticky reason; all 8 internal fault sites → queue_fault; lifecycle revoke() (incl.
        native_lost's and the settle 'timeout') → external; sticky first-write; post-revoke
        begin_offer→None / ack→IGNORED / check_deadline→False (inert)."
  critical: "Task 0 gate: `grep revocation_origin voice_typing/editor_session.py` must hit. If S1 has
            not landed, STOP (the pump cannot distinguish the origins without it)."

# THE EDIT SITES
- file: voice_typing/daemon.py
  why: "_NativeSession.step @536-585 (decision hold @544-553; the terminate block @575-580);
        native_lost @4154-4196 (revoke @:4171-4174; the STARTING/DRAINING end @:4178; the LISTENING
        drain @:4180-4190); _native_mic_closed_locked @4060-4087 (q.revoked → end with the
        revocation reason — the recovery-only end, UNCHANGED); _complete_drain @2922-2941 (the
        run-loop tail that completes the ASR drain); _native_final_verdict @3517-3553 (the
        boundary gate — UNCHANGED); _native_on_loss @5465-5477 (the ControlServer loss funnel)."
  pattern: "One decision hold under d._lock; everything blocking/writing after release; the terminate
            call is token-fenced. Extend the hold's snapshot with `origin`; do NOT re-read the queue
            after release."
  gotcha: "`live` comes from `_native_owner_live_locked()` (token-checked). Keep the decision on the
           snapshot; the post-release `terminate_native(..., token=self.token)` stays fenced."

# THE TEST HARNESS
- file: tests/test_native_socket.py
  why: "_build_env @186 (production ControlServer + pump threads + fake host); Client @120;
        _owner_listening @233; _emit_final @250 (sets capture_boundary + relay_event); the existing
        nothing-in-flight control test_owner_lost_command @682 (KEEP). In-flight recipe (bug report):
        d._text_in_flight.set(); d._host.capture_boundary=_CaptureBoundary(3,1,1,77);
        d._host.relay_event=_ev(77). _text_returned(d) lives in tests/test_native_teardown.py:150 /
        tests/test_native_lifecycle.py:142 (import or copy the run-loop tail)."
  pattern: "Drive a REAL tick: either the pump threads run naturally (the env's ControlServer) or call
            sess.step(d) directly on the owner's session; assert via Client frames (listening →
            finishing/ended) + d.status_snapshot()/the recovery reply. Use events/manual clocks — no
            long sleeps (the file's convention)."
  gotcha: "For EOF, close the owner socket (c.close()); the daemon's `_native_on_loss` fires on the
           reader/writer thread with a 'disconnected'-class cause. Do NOT read frames from c
           afterwards — open a SECOND Client for status + editor-recover."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/daemon.py          # ← EDIT: step() terminate condition; native_lost DRAINING split; docstrings.
voice_typing/editor_session.py  # S1's (parallel) — revocation_origin. UNTOUCHED here (Task 0 gate).
tests/test_native_socket.py     # ← EDIT: +the production-pump loss/EOF matrix.
tests/test_native_lifecycle.py  # existing direct-native_lost tests (keep green; they bypass the pump).
tests/test_native_teardown.py   # _text_returned helper (import); keep green.
```

### Desired Codebase tree with files to be changed

```bash
# (same 2 files; no new files)
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — SNAPSHOT origin UNDER _lock WITH revoked; NEVER RE-READ AFTER RELEASE. The queue is a
# lock-free leaf under d._lock. Read `origin = q.revocation_origin` in the SAME hold as `revoked`/
# `revocation_reason`. The post-release terminate keeps its token fence. A re-read after release
# could observe a revoke that landed after the decision (a stale-identity mutation — the arch note's
# "guard mutations after off-lock sends against stale queue/owner identity").

# CRITICAL #2 — EXTERNAL REVOCATION ≠ "DO NOTHING FOREVER". Letting the pump skip terminate is only
# correct because the drain machine already ends the session: the 5 s watchdog → _drain_timeout →
# abort → run loop → _complete_drain → _disarm → _native_mic_closed_locked (q.revoked → end with the
# revocation reason). If you remove the watchdog or the _disarm tail, an external revoke would hang
# the session. The tests MUST cover the watchdog path (wrong-boundary final → still ends once).

# CRITICAL #3 — THE SECOND BUG: LOSS DURING AN ACTIVE GRACEFUL-STOP DRAIN. native_lost @:4178 ends
# on ANY DRAINING today. Split it: DRAINING and self._drain (ASR drain in flight) ⇒ REUSE (the revoke
# already ran above; refresh the boundary snapshot to the CURRENT host.capture_boundary so the
# verdict still matches; NO begin_drain, NO _arm_drain_watchdog, NO end). DRAINING and not _drain
# (ACK-only settlement) ⇒ end immediately (existing). Do not restart the watchdog (the contract:
# "reuse its bound").

# CRITICAL #4 — DUPLICATE LOSS IS INERT BY CONSTRUCTION; PROVE IT. q.revoke is sticky (returns None
# on the 2nd call); _native_drain_boundary is a whole-value snapshot of the SAME utterance (idempotent
# refresh). A second native_lost during the drain must: not end, not re-arm, not change the first
# reason. The test sends lost twice (and lost + EOF) and asserts exactly one ended with the FIRST
# reason.

# CRITICAL #5 — QUEUE-FAULT PRECEDENCE IS STICKY-ORIGIN-DRIVEN; PROVE IT. If the queue self-revoked
# (fault) BEFORE native_lost's revoke, origin stays queue_fault (S1 sticky) → the pump STILL
# terminates fast → the loss cannot soften a delivery fault. The control test: overflow/stale-ACK
# first, then lost → immediate terminate with cause="queue-revoked".

# CRITICAL #6 — EOF: OBSERVE VIA A NEW CONNECTION. An EOF socket cannot receive 'ended'. Close the
# owner socket; assert the daemon's status (a NEW Client connection: `{"cmd":"status"}` or the
# native status shape) shows ended/disconnected, and `editor-recover` (also on the new connection)
# returns the text. Never call c.recv()/read on the closed client.

# CRITICAL #7 — NO ACK SETTLEMENT AFTER LOSS. With the queue revoked, begin_offer → None and the
# _disarm tail ends via the q.revoked branch BEFORE any settle timer is armed (native_lost's docstring:
# "no ACK can arrive"). The test asserts no offer was attempted (possibly_applied:false) and that no
# 'offer' frame was ever sent after the loss. Do NOT add a settle kick for loss drains.

# CRITICAL #8 — NO I/O / HOST WAITS / CALLBACKS UNDER _lock. native_lost already does host reads
# (capture_boundary snapshot — a lock-free read), the watchdog arm, the flush and the abort OFF the
# lock. Keep that. step() keeps writes off-lock (the pump's writer). Tests must not deadlock: if a
# test hangs, something waited under _lock (the AGENTS.md timeout will fire — read the traceback).

# CRITICAL #9 — FINISHING BEFORE ANY OFFER IN A NORMAL STOP IS UNCHANGED. The `due_finish` logic
# stays byte-identical; the loss path deliberately sends NO offer (revoked queue) and `finishing`
# is still emitted once on the DRAINING tick (the owner sees finishing → ended). Do not reorder.

# GOTCHA #10 — TASK 0 GATE ON S1. `grep -n revocation_origin voice_typing/editor_session.py` must
# hit (property + the enum). If absent, S1 has not landed — STOP and flag; do not add a local origin
# shim to editor_session.py (that is S1's file and would conflict).

# GOTCHA #11 — FULL PATHS + timeout (AGENTS.md): `timeout 600 .venv/bin/pytest ...`. Hermetic: private
# control sockets, fake host, tripwire typing backend (the file already wires it — keep it; assert no
# type_text call). No mic/CUDA/desktop.
```

## Implementation Blueprint

### Data models and structure

No new types. The decision consumes S1's `RevocationOrigin` (`"queue_fault"` / `"external"`) by string comparison (do not import the enum into daemon.py unless already imported — compare against the string value so S1's exact enum identity is irrelevant).

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: GATE — S1 landed + baseline green
  - RUN:
      cd /home/dustin/projects/voice-typing
      grep -n 'revocation_origin' voice_typing/editor_session.py | head -3     # must hit
      timeout 600 .venv/bin/pytest tests/test_native_socket.py tests/test_native_lifecycle.py tests/test_editor_offer_queue.py -q 2>&1 | tail -2
  - If the grep is empty: STOP (blocked on P1.M1.T2.S1). Note the baseline pass count.

Task 1: EDIT tests/test_native_socket.py — the production-pump loss tests FIRST (TDD; expect RED on the in-flight case)
  - ADD a section "P1.M1.T2.S2 — BUG-002: loss drains recovery-only through the PRODUCTION pump".
    Reuse _build_env/_owner_listening/Client; import _text_returned from tests.test_native_teardown
    (or copy its ~10-line run-loop tail). Helper to mark an utterance in flight:
        def _in_flight(e, uid=77):
            e.d._text_in_flight.set()
            e.d._host.capture_boundary = _CaptureBoundary(3, 1, 1, uid)
            e.d._host.relay_event = _ev(uid)
    Helper to run one real tick on the owner session (if the env's pump threads are not already
    ticking in the test): find the session via the server's sessions dict by sid and call sess.step(e.d).
  - TESTS (names in this spirit):
    * test_lost_in_flight_retains_final_through_pump — _owner_listening; _in_flight; send
      {"cmd":"lost","id":SID}; run ≥1 tick; assert NO 'ended' frame yet, NO 'offer' frame,
      d._native.stage is DRAINING, d._drain True, the queue revoked with origin "external" and reason
      "target_lost"; then _emit_final(e, 77, "words that were in flight"); d.on_final(...);
      _text_returned(d); assert exactly one ended{reason:"target_lost", recoverable:true}; a NEW/kept
      Client's {"cmd":"editor-recover","id":SID} → ok:true, text == "words that were in flight",
      possibly_applied false; the tripwire backend saw zero type_text.
    * test_eof_in_flight_retains_and_status_via_new_connection — same, but c.close() instead of lost;
      after release, open a NEW Client: status shows the session ended/disconnected; editor-recover
      returns the text. (Never read from the closed c.)
    * test_loss_during_active_stop_drain_reuses_bound — _owner_listening; _in_flight; send stop
      (graceful drain active: d._drain True, stage DRAINING, boundary snapshotted); THEN send lost;
      run ticks; assert NO ended, NO second watchdog (d._drain_timer unchanged / one arm), boundary
      snapshot still the same utterance; release the final → exactly one ended with reason "stopped"
      (the FIRST reason) — or "target_lost" if the contract's first-loss-reason rule says the loss
      reason wins after delivery was revoked; PIN whichever the existing _end path produces and
      document it (the invariant is: exactly one end, after the final, recoverable:true).
    * test_duplicate_loss_during_drain_is_inert — lost; ticks; lost again (+ c.close()); ticks; assert
      no ended, no re-arm; release → exactly one ended (first reason).
    * test_wrong_boundary_final_during_loss_drain_is_dropped_and_watchdog_ends_once — lost in-flight
      (uid 77); _emit_final(e, 78, "other utterance") + on_final; assert NOT retained, session still
      DRAINING; fire the drain watchdog (call d._drain_timeout() or advance the fake clock) +
      _text_returned; assert exactly one ended{target_lost, recoverable:false} (nothing retained) and
      editor-recover → not_found.
    * test_queue_fault_still_terminates_fast_and_wins_over_loss — overflow the queue (MAX_UNSETTLED+1
      finals with no ACKs) → tick → immediate ended with cause queue-revoked; variant: overflow THEN
      lost → still the fast terminate (origin stays queue_fault).
    * test_lost_with_nothing_in_flight_and_starting_still_end_immediately — keep
      test_owner_lost_command (nothing in flight) green; add the STARTING variant.
    * test_cancel_discard_and_stop_drain_unchanged — existing tests cover; add one assertion that a
      normal stop still sends finishing BEFORE any offer (unchanged ordering).
  - EXPECTED: the in-flight lost/EOF tests are RED today (ended recoverable:false arrives immediately).

Task 2: EDIT voice_typing/daemon.py — step(): terminate only on a queue fault
  - FIND the decision hold (@544-553). ADD inside it (after `revocation_reason = ...`):
        origin = q.revocation_origin if revoked else None   # S1: "queue_fault" | "external"
  - EDIT the terminate block (@575-580):
        if revoked and live and str(origin) == "queue_fault":  # BUG-002: only a queue SELF-fault ends
            reason = (revocation_reason if revocation_reason in END_REASONS else "delivery_failed")
            d.terminate_native(reason, cause="queue-revoked", token=self.token)
        # An EXTERNAL revocation (native_lost / cancel / settle / pump lease) is intentional: the
        # stage machine finishes the recovery-only drain (watchdog → _complete_drain → _disarm →
        # _native_mic_closed_locked ends once with the revocation reason). No ACK settlement, no offer.
  - Keep everything else byte-identical (due_finish, the off-lock sends, the deadline check, the kick).
  - NOTE: `str(origin)` compares the enum's value ("queue_fault") regardless of S1's enum class identity.

Task 3: EDIT voice_typing/daemon.py — native_lost(): reuse an active ASR drain
  - FIND @:4178 `if r.stage is Stage.STARTING or r.stage is Stage.DRAINING:`. REPLACE with:
        if r.stage is Stage.STARTING:
            rec = self._end_native_locked(reason, cause)
            flush = True
        elif r.stage is Stage.DRAINING and self._drain:
            # BUG-002 (P1.M1.T2.S2): loss during an ACTIVE graceful ASR drain — REUSE its bound:
            # delivery is already revoked above; refresh the lock-free boundary snapshot to the
            # utterance in flight so the verdict still matches; NO second watchdog, NO end here —
            # _complete_drain → _disarm → _native_mic_closed_locked ends once with the (now revoked)
            # queue's reason after the final lands. Duplicate lost/EOF lands here inertly (sticky revoke).
            host = self._host
            b = getattr(host, "capture_boundary", None) if host is not None else None
            if b is not None and b.utterance_id is not None:
                self._native_drain_boundary = b
        elif r.stage is Stage.DRAINING:
            rec = self._end_native_locked(reason, cause)   # ACK-only settlement: nothing to drain
            flush = True
        else:  # LISTENING — existing recovery-only drain (unchanged)
  - Docstring (Mode A): state the three DRAINING/STARTING outcomes + duplicate-loss inertness + "no
    ACK settlement after loss; no final offer after intentional loss".
  - CHECK the end reason after a stop-then-loss drain: _native_mic_closed_locked ends with
    q.revocation_reason (the loss reason, since the revoke is sticky-first — if stop's drain did NOT
    revoke, the loss's revoke is first ⇒ "target_lost"). Pin whatever the code yields in Task 1's test.

Task 4: EDIT voice_typing/daemon.py — ControlServer native v1 lifecycle docstring (Mode A)
  - FIND the ControlServer class docstring (the native v1 lifecycle paragraph near _native_handshake /
    _native_on_loss @5465). ADD a short block: "Loss lifecycle (BUG-002): queue/protocol FAULTS
    (overflow, failed/uncertain write, invalid/stale ACK, expired ACK deadline) terminate immediately
    (cause queue-revoked); INTENTIONAL loss (owner 'lost', EOF/disconnect, lease) revokes delivery and
    drains at most the in-flight utterance into recovery only through the bounded ASR watchdog, then
    ends once with recoverable per retained text; duplicate loss callbacks are inert; an EOF owner
    cannot receive 'ended' — observe status + editor-recover on a new connection."

Task 5: VALIDATE — the Validation Loop. No git commit unless directed. If asked:
  "P1.M1.T2.S2: BUG-002 — owner pump terminates only on queue faults; intentional loss drains the
  in-flight final into recovery (ended target_lost recoverable:true); loss during an active drain
  reuses its bound; production-pump tests for lost/EOF".
```

### Implementation Patterns & Key Details

```python
# PATTERN 1 — the pump decision (the whole fix in one condition):
#   under d._lock:  revoked = q.revoked; origin = q.revocation_origin; live = token-checked
#   after release:  if revoked and live and str(origin) == "queue_fault": terminate_native(...)
#   external revocation → fall through; the drain machine ends the session exactly once.

# PATTERN 2 — reuse an active drain on loss (native_lost):
#   if DRAINING and self._drain: refresh _native_drain_boundary from host.capture_boundary; return
#   (no end / no watchdog). elif DRAINING (ACK-only): end now. else LISTENING: existing drain arm.

# PATTERN 3 — the recovery-only end is the EXISTING _disarm tail:
#   enqueue → REVOKED (retain-only) → _complete_drain → _disarm → _native_mic_closed_locked:
#   q.revoked → _end_native_locked(q.revocation_reason) → native_end_hint(recoverable = retained?)
```

### Integration Points

```yaml
UPSTREAM — P1.M1.T2.S1 (OfferQueue.revocation_origin): the provenance this decision consumes. Task 0 gate.
DOWNSTREAM — P1.M1.T4.S1/S2 (adapter warnings): consume ended{target_lost, recoverable:true} (Neovim
           must stop gating the recovery hint on offers_seen > 0; Pi reason-specific text).
DOWNSTREAM — P1.M3.T1.S1 (production-stack fixture): the hermetic Neovim PTY journey that exposed this
           will go green for the loss case.
SIBLING — P1.M1.T3.S1 (shutdown hint): touches native_end_hint's shutdown branch only; this task must
           NOT change the hint policy (verify the loss-recoverable computation is already store-driven).
UNCHANGED: _native_mic_closed_locked, _complete_drain, _native_final_verdict, _native_on_loss,
           editor_session.py, session_recovery.py, the wire frames.
```

## Validation Loop

> Full paths + inner timeouts (AGENTS.md). Hermetic (private sockets, fake host, tripwire backend). Run from `/home/dustin/projects/voice-typing`.

### Level 1: The decision + the split are in place (static)

```bash
cd /home/dustin/projects/voice-typing
grep -n 'revocation_origin' voice_typing/daemon.py | head -3            # the snapshot + the condition
sed -n '/if revoked and live/,/token=self.token)/p' voice_typing/daemon.py | head -8
grep -n 'Stage.DRAINING and self._drain' voice_typing/daemon.py && echo "L1 PASS: active-drain reuse branch" || echo "L1 FAIL"
timeout 60 .venv/bin/python -c "import ast; ast.parse(open('voice_typing/daemon.py').read()); print('L1 PASS: parses')"
# Expected: origin read in the hold; the terminate condition requires "queue_fault"; the DRAINING+self._drain
# branch exists; parses.
```

### Level 2: The production-pump loss tests (the deliverable)

```bash
cd /home/dustin/projects/voice-typing
timeout 600 .venv/bin/pytest tests/test_native_socket.py -q -k "lost_in_flight or eof_in_flight or during_active_stop_drain or duplicate_loss or wrong_boundary or queue_fault_still or nothing_in_flight_and_starting or cancel_discard_and_stop" -v 2>&1 | tail -14
# Expected: all PASSED. If lost_in_flight still ends immediately: the condition still lacks the origin
# check (Task 2). If EOF test hangs: it read from the closed socket (CRITICAL #6). If duplicate_loss
# shows two ends or a re-arm: native_lost's DRAINING path re-armed (Task 3). If wrong_boundary never
# ends: the watchdog wasn't fired in the test (call d._drain_timeout() / advance the fake clock).
```

### Level 3: No regressions (all native suites + the queue suite)

```bash
cd /home/dustin/projects/voice-typing
timeout 600 .venv/bin/pytest tests/test_native_socket.py tests/test_native_lifecycle.py tests/test_native_teardown.py tests/test_editor_offer_queue.py -q 2>&1 | tail -2
# Expected: all green. The direct-native_lost lifecycle tests (bypass the pump) must be unchanged in
# outcome; test_owner_lost_command (nothing in flight) still ends immediately; Stop/Cancel tests green.
# A regression in a Stop test means due_finish/offer ordering was touched (CRITICAL #9) — revert that.
```

### Level 4: Scope guards

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only | grep -vxE 'voice_typing/daemon.py|tests/test_native_socket.py' && echo "L4 FAIL: out-of-scope file" || echo "L4 PASS"
git diff --quiet voice_typing/editor_session.py voice_typing/session_recovery.py && echo "L4 PASS: queue/recovery untouched (S1's file)" || echo "L4 NOTE: editor_session diff is S1's parallel work, not this task's"
git diff voice_typing/daemon.py | grep -E '^[+-].*(def _native_mic_closed_locked|def _native_final_verdict|def _complete_drain|due_finish)' && echo "L4 WARN: an unchanged-by-design site was edited — verify" || echo "L4 PASS: end path/verdict/finish ordering untouched"
# Expected: only the 2 files; queue/recovery untouched by this task; the end path + verdict + finishing
# ordering untouched.
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: `origin` snapshotted in the hold; terminate only on `"queue_fault"`; the DRAINING+`_drain` reuse branch; parses.
- [ ] L2: the production-pump loss/EOF matrix passes (in-flight retained; EOF via new connection; active-drain reuse; duplicate inert; wrong boundary dropped + watchdog ends once; queue-fault precedence; immediate-end cases; cancel/stop unchanged).
- [ ] L3: all four native suites green.
- [ ] L4: diff ⊆ the 2 files; queue/recovery untouched; the end path/verdict/ordering untouched.

### Feature Validation
- [ ] `lost` in-flight → no early end, no offer → final lands → exactly one `ended(target_lost, recoverable:true)`; `editor-recover` returns the exact text; `possibly_applied:false`.
- [ ] EOF in-flight → same; status/recovery observed on a NEW connection (`disconnected`/ended).
- [ ] Loss during an active graceful drain reuses its bound (no second watchdog; ends once after the final).
- [ ] Duplicate loss/EOF cannot end, restart, or re-arm the drain.
- [ ] Wrong-utterance finals are dropped; the watchdog still ends exactly once.
- [ ] Queue faults still terminate fast and take precedence; STARTING/no-in-flight/ACK-only loss still end immediately; Cancel discards; Stop drains normally.

### Code Quality Validation
- [ ] Decision on the under-`_lock` snapshot; no re-read after release; writes/waits off-lock.
- [ ] Mode A docstrings on `native_lost` + the ControlServer native v1 lifecycle.
- [ ] Tests use the production `ControlServer` + owner threads with fake host/clocks/events — no long sleeps; EOF never reads the closed socket.
- [ ] Full paths + `timeout`; no mic/CUDA/desktop; tripwire backend asserts no typing.

### Scope Boundary Validation
- [ ] editor_session.py (S1), session_recovery.py, the adapters (T4), the hint policy (T3) untouched.
- [ ] PRD.md, tasks.json, prd_snapshot.md, .gitignore untouched.

### Documentation & Deployment
- [ ] Mode A docstrings ride with the work; commit message names BUG-002 + the production-pump coverage.

---

## Anti-Patterns to Avoid

- ❌ Don't terminate on `revoked and live` alone — that IS BUG-002. Require `origin == "queue_fault"` (Task 2).
- ❌ Don't re-read `q.revocation_origin` after releasing `_lock` — snapshot it in the decision hold (CRITICAL #1).
- ❌ Don't end on `Stage.DRAINING` indiscriminately in `native_lost` — an ACTIVE ASR drain (`self._drain`) must be reused; only ACK-only settlement ends (CRITICAL #3).
- ❌ Don't re-arm the watchdog or call `begin_drain` on a loss during an active drain — "reuse its bound" (CRITICAL #3).
- ❌ Don't read a frame from the EOF-closed connection in tests — observe via a new connection (CRITICAL #6).
- ❌ Don't add a settle kick / ACK settlement for loss drains — the queue is revoked; nothing can settle (CRITICAL #7).
- ❌ Don't wait on the host, write to sockets, or invoke callbacks under `_lock` (CRITICAL #8).
- ❌ Don't reorder `finishing` before the offer in a normal stop, and don't send an offer after intentional loss (CRITICAL #9).
- ❌ Don't add a local origin shim to editor_session.py if S1 hasn't landed — gate and stop (GOTCHA #10).
- ❌ Don't edit `_native_mic_closed_locked`/`_native_final_verdict`/`_complete_drain` — they already do the right thing once the pump stops short-circuiting.
- ❌ Don't modify PRD.md / tasks.json / prd_snapshot.md / .gitignore.

---

## Confidence Score

**8.5/10** for one-pass implementation success. The bug is a single over-broad condition in a fully-mapped decision block (read verbatim with the off-lock send structure and the token fence), its fix is one added conjunct on S1's contracted provenance, the recovery-only end path already exists end-to-end (`enqueue → REVOKED retain-only → _complete_drain → _disarm → _native_mic_closed_locked` ends with the revocation reason), the boundary gate (`_native_final_verdict`) already refuses wrong-utterance finals, and the test harness (`_build_env` on the PRODUCTION `ControlServer`, `_owner_listening`, `_emit_final`, `Client`, `_text_returned`, the in-flight recipe from the bug report) is verified. The decision table — including the contract's "loss during an active graceful drain reuses its bound" case, which `native_lost` gets wrong today and which the PRP fixes explicitly (Task 3) — leaves no unspecified branch. The −1.5 is the parallel dependency and one pinned-by-observation detail: S1's `revocation_origin` must land first (gated; a shim would conflict), and the end REASON after a stop-then-loss drain depends on whether the stop's drain revoked the queue before the loss — the PRP makes the test pin whichever the existing sticky-first path yields (the invariant is exactly-one end, recoverable:true) rather than guessing.

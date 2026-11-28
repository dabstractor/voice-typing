# PRP — P1.M3.T1.S1: Retain verified Pi offer delivery through Stop (BUG-002)

## Goal

**Feature Goal**: Make the Pi native client (`integrations/pi/native-client.ts`) honor the PRD's graceful Stop — **"Stop (finish the current utterance)"; "stop drains, retaining the editor as sink"** — by separating graceful finishing (stop) from local invalidation (cancel/lost). Today `_sendStopCmd` disables local delivery for ALL three stop-family commands, so the daemon's drain `final` is dropped: a mid-sentence Stop loses the last utterance and ends in a spurious 5 s `ended(timeout, recoverable)` recovery warning. After the fix: Stop keeps the outstanding offer + its ACK window, lets valid next-seq drain offers surface (including server-initiated `finishing`), and reaches `ended(stopped, nonrecoverable)` promptly with exactly ONE ACK from the verified splice; Cancel/Lost (also after Stop) still disable offer/ACK synchronously before the wire with at most one terminal escalation and never reopen delivery.

**Deliverable** (code + tests + Mode A docs; no new production modules):
1. `integrations/pi/native-client.ts` — split `_sendStopCmd` by command; add `_startFrameWritten` / `_pendingStopCmd` / `_escalated`; make a racing `listening` never flip a finishing client back to Listening; guard idle/terminal/repeated calls; rewrite the stop/cancel/lost JSDoc.
2. `integrations/pi/test/client.test.ts` — REPLACE the drop assertion ("finals during a stop-drain are dropped") with the drain-offer-ACK assertion; ADD the race matrix (stop-keeps-outstanding, server-initiated finishing, cancel/lost after stop, stop-while-starting, pre-start ordering, idle/terminal guards).
3. `tests/test_native_stop_drain.py` (NEW) — a focused production `ControlServer` + real `NativeSessionClient` over `node:net` test: Stop with one in-flight final → ONE offer, ONE ACK, prompt `ended(stopped, nonrecoverable)`; Cancel/Lost (incl. target loss while finishing) → no apply/ACK.
4. Docs (Mode A): `native-client.ts` JSDoc, `integrations/pi/docs/client-api.md` (methods/callbacks), `integrations/pi/README.md` (wire/failure law).

**Success Definition**:
- (a) `client.stop()` while an offer is outstanding: the ACK slot survives, `ack(seq)` still returns `true` and writes ONE `applied`; a subsequent valid drain `final {seq: next}` surfaces via `onOffer`; `ack` works; `ended{reason:"stopped"}` ends the session — no `ack:timeout`, no loss callback.
- (b) `client.cancel()` / `client.lost()` — before OR after a Stop (state `finishing`): `_deliveryDisabled` is set synchronously before any wire write, the outstanding offer/ACK slot is cleared, the cancel/lost frame is written EXACTLY once (a second call writes nothing), late finals never fire `onOffer`, `ack()` returns `false`.
- (c) Stop racing startup: the `starting` handshake is accepted at most once (only if the start frame was sent); a racing `listening` clears the start-cap timer but does NOT switch a finishing client back to Listening or fire `onListening`.
- (d) Pre-start connect race: a stop-family call before the start frame was written sends NOTHING first; after `editor-start` is written the pending intent is applied in order (never stop/cancel/lost as the first physical frame — BUG-006's owner-route lock).
- (e) Idle/ended/repeated calls are guarded: stop when idle/ended → no frame; stop while finishing → no-op; cancel/lost when terminal → no-op.
- (f) `cd integrations/pi && npm test` green (node --test, fake clocks); `timeout 300 .venv/bin/python -m pytest tests/test_native_stop_drain.py -q` green (skips cleanly when `node` is absent); `tests/test_native_socket.py` + `tests/test_native_lifecycle.py` still green.
- (g) No out-of-scope files: NOT session.ts/guard.ts/editor.ts (BUG-005 = P1.M3.T3.*), NOT client.lua (BUG-002 Lua parity = P1.M3.T1.S2, which consumes this behavior), NOT daemon.py (compliant), NOT config.py (parallel P1.M2.T2.S2), NOT `PRD.md`/`tasks.json`/`prd_snapshot.md`/`.gitignore`.

## User Persona

**Target User**: the Pi user dictating into the chat-prompt editor who presses Stop (border control or a future keyboard route) mid-sentence.

**Use Case**: Stop pressed with an utterance in flight → the drained sentence is inserted as ONE verified edit + ONE ACK → the indicator leaves `Finishing` promptly on `ended(stopped)` — no recovery warning. Cancel or a target loss at any point (even during the drain) → nothing further is inserted, ever.

**User Journey**: listening → partial offers applied/ACKed → `stop` → `finishing` (spinner) → drain `final seq N` → S4 splice verifies → `ack(N)` → `ended{stopped}` → indicator clears. Versus: `cancel` → indicator clears immediately → cancel frame once → late `final` ignored.

**Pain Points Addressed**: every ordinary Stop-with-pending-utterance currently loses the last sentence (recover-only) and shows "dictation ended (timeout) — recover…" for 5 s. The PRD's Stop semantic becomes real on the Pi adapter; Cancel/Lost semantics are preserved exactly.

## Why

- **PRD §4.8.1 + T10c are unmet on the client side**: "Stop (including idle auto-stop) accepts at most the already-in-flight final and allows queued offers to settle only while the original target remains valid"; "Prove Stop applies an eligible in-flight final while Cancel does not." The daemon complies (native_stop's DRAINING stage, `finishing` ordered before the drain final — daemon.py:539-561); only the client drops the offer.
- **The suite pins the defect** (client.test.ts:222-223) — so the fix MUST flip that assertion and add the race matrix, or the bug would be re-locked in.
- **The daemon owns admission** (adapters.md): the client must not count queued offers; it only continues the existing next-seq / one-outstanding checks and applies while the target is valid. This keeps the fix small and local to the stop-family path — no new counters, no protocol change.
- **Consumed downstream**: P1.M3.T1.S2 ports the same law to the Lua client (parity); P1.M3.T3.S2's keyboard-dispatch fix relies on a Stop that actually drains-and-applies.

## What

Split `_sendStopCmd` into graceful (`stop`) vs invalidating (`cancel`/`lost`) paths; keep the ACK slot on Stop; allow one terminal escalation for cancel/lost while finishing; serialize a pre-start stop-family intent after the first start frame; keep a racing `listening` from re-engaging a finishing client; guard idle/terminal/repeat calls. Rewrite the pinned test + add the race matrix + a real cross-boundary integration test + Mode A docs. Signatures and the public interface (`stop/cancel/lost/ack`, callbacks) are UNCHANGED — only their Stop-family semantics.

### Success Criteria

- [ ] `_sendStopCmd("stop")` no longer calls `_disableDelivery()`; `_outstanding` and the `ack` timer survive a Stop.
- [ ] `_sendStopCmd("cancel"|"lost")` calls `_disableDelivery()` synchronously before the wire even when already `finishing`, writes the frame once, and a repeat call writes nothing.
- [ ] `_dispatch` `case "listening"`: from `finishing`, clears `startCap` but does NOT set state to `listening` nor call `onListening`.
- [ ] `start()` sets `_startFrameWritten = true` only after a successful editor-start write and drains `_pendingStopCmd` afterward; a pre-start stop-family call writes no frame before editor-start.
- [ ] client.test.ts: the drop assertion is replaced by the drain-offer-ACK assertion; ≥6 new race tests pass; `npm test` green.
- [ ] tests/test_native_stop_drain.py: Stop→1 offer+1 ACK+`ended(stopped, nonrecoverable)`; Cancel/Lost (incl. loss while finishing) → no apply/ACK; bounded Node subprocess with teardown; skips without `node`.
- [ ] Docs updated (JSDoc + client-api.md + README) — no "no offers after stop" claims remain (`grep -n 'after.*stop' integrations/pi/docs/client-api.md` → none).
- [ ] test_native_socket.py + test_native_lifecycle.py still green.

## All Needed Context

### Context Completeness Check

_Pass._ The defect is located to exact lines; the law is quoted from the architecture note; the daemon's compliance is cited (finishing-before-final ordering); every edit site is reproduced with its current code and the intended replacement; the test harness idioms (node --test fake transport/clock; `_build_env`/`_ev`/`_text_returned`; bounded Node spawn) are identified with the one open choice (how to run the real TS client under Node) given a decision rule; and the docs surfaces are listed with line numbers.

### Documentation & References

```yaml
# MUST READ — the law + exact code regions + test matrix + docs surfaces + scope
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T1S1/research/pi_stop_drain.md
  why: "§1 the bug at exact lines (:419-433, :360-382, pinned by client.test.ts:222-223) + daemon
        compliance (finishing ordered before the drain final, daemon.py:539-561). §2 THE LAW (stop
        keeps slot + enables drain offers incl. server-initiated; cancel/lost invalidate before wire
        even while finishing, one escalation; stop-vs-startup races; pre-start ordering; guards;
        preserved timers/codecs/one-ACK). §3 the code regions with the intended _sendStopCmd split +
        field additions + the listening-handler condition. §4 tests (unit matrix + the integration
        test design). §5 docs. §6 scope."
  section: "ALL load-bearing — §2 and §3 are the spec."

# MUST READ — the architecture note (the authoritative fix design)
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/adapters.md
  why: "§BUG-002 'preserve verified sink during Stop' — the daemon-admits/client-continues rule, the
        cancel/lost-before-wire rule, the startup-race rules, the pre-start connect ordering, and the
        exact integration-test recipe (_build_env + _ev/_text_returned + real TS client over
        node:net; Stop → one ACK + prompt end; Cancel/Lost no apply)."
  critical: "Follow it verbatim. Do NOT add a client-side counter for queued offers."

# MUST READ — the file being edited (verbatim anchors in the research note §3)
- file: integrations/pi/native-client.ts
  why: "start() :144-187 (resets + the write); stop/cancel/lost JSDoc :188-205; ack() :211-227;
        _dispatch case listening :331-351, case final :360-382, case finishing :383-394, case ended
        :395-414; _sendStopCmd :419-433; _disableDelivery :437-441; _armStartCap :537-541."
  critical: "Keep the public surface (stop/cancel/lost/ack + callbacks) unchanged. ack() must keep
             rejecting when _deliveryDisabled (cancel/lost) — Stop no longer sets that flag. Do not
             touch the v1 codecs, ACK_DEADLINE_S/START_CAP_S, ping/lease arming, or the ended path."

# MUST READ — the test file with the pinned drop assertion
- file: integrations/pi/test/client.test.ts
  why: "makeClient() :172-176 (fake transport `server`, fake `clock`, `rec` callbacks recorders);
        the stop test ~:205-232 with the assertion to REPLACE at :222-223; the pushJson/tick/eof
        idioms. Add the race tests next to it in the same style."
  critical: "REPLACE the drop assertion (never leave both). Fake timers drive the ACK/start-cap slots;
             assert writes by substring on rig.server.writes (existing idiom)."

# MUST READ — the integration seams (real ControlServer + drain helpers)
- file: tests/test_native_socket.py
  why: "_build_env(tmp_path, monkeypatch, *, cfg=None, host_cls=_BHost) :186 — the private-socket
        production daemon + ControlServer + fake host + tripwire backend harness; the hermetic
        pattern comments :823."
  pattern: "env = _build_env(tmp_path, monkeypatch); drive via the real socket; assert on env.be.typed
            (tripwire: zero desktop calls) and the socket frames."
- file: tests/test_native_lifecycle.py
  why: "_ev(uid, gen=1, host_gen=3, arm=1, cls=FinalClass.ACCEPTED) :111 and _text_returned(d) :142 —
        the drain seams that put an utterance in flight and return from text()."
  critical: "Reuse them to put utterance N in flight before client.stop(), then d.on_final(...) +
            _text_returned(d) to deliver the drain final (the PRD repro steps)."
- file: tests/pi_wrapper_smoke.py
  why: "The repo's bounded Node-subprocess pattern: subprocess.Popen + timeout + kill on every exit
        path; full paths; functional timeouts."
  critical: "Mirror its discipline for the Node driver (bounded, torn down). It drives the whole Pi
             binary — NOT needed here; only the Popen/timeout/kill idiom is reused."

# CONTEXT — the daemon side (compliant; do not edit)
- file: voice_typing/daemon.py
  why: "native pump ~:527-561 (finishing_sent once; `finishing` ordered BEFORE any drain final);
        native_stop/native_cancel/native_lost; _in_flight set around recorder.text() :1779-1783."
  critical: "READ-ONLY for this task. The daemon admits the drain utterance; the client must not
             second-guess it."

# CONTEXT — the parallel task (disjoint)
- file: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M2T2S2/PRP.md
  why: "P1.M2.T2.S2 (IN PARALLEL) validates config percent/duration ranges in config.py + tests.
        Zero overlap with the Pi integration files."
  critical: "No conflict."
```

### Current Codebase tree (excerpt)

```bash
integrations/pi/
  native-client.ts          # <-- EDIT: _sendStopCmd split, startup races, JSDoc
  test/client.test.ts       # <-- EDIT: replace the drop assertion + race matrix
  docs/client-api.md        # <-- EDIT (Mode A): stop()/onOffer/onFinishing rows
  README.md                 # <-- EDIT (Mode A): indicator table + wire/failure law
tests/
  test_native_socket.py     # SEAM (_build_env) — read-only
  test_native_lifecycle.py  # SEAM (_ev/_text_returned) — read-only
  test_native_stop_drain.py # <-- CREATE: real ControlServer + real TS client over node:net
voice_typing/daemon.py      # READ-ONLY (compliant)
```

### Desired Codebase tree

```bash
integrations/pi/native-client.ts          # MODIFIED
integrations/pi/test/client.test.ts       # MODIFIED
integrations/pi/docs/client-api.md        # MODIFIED
integrations/pi/README.md                 # MODIFIED
tests/test_native_stop_drain.py           # NEW
# NOTHING ELSE. No session.ts/guard.ts/editor.ts/client.lua/daemon.py/config.py changes.
```

### Known Gotchas

```python
# CRITICAL #1 — STOP MUST NOT CALL _disableDelivery(). That helper clears the ACK slot AND nulls the
#   outstanding offer; calling it on Stop is THE bug. Stop only sets _state="finishing" and writes the
#   frame. ack(seq) keeps returning true for the outstanding seq; the ack timer keeps running (the
#   daemon's drain end will arrive before ACK_DEADLINE_S on a healthy path).

# CRITICAL #2 — CANCEL/LOST STILL INVALIDATE, EVEN WHILE FINISHING. The current early-return
#   `if (this._state === "finishing") return;` is correct for stop (idempotent) but WRONG for
#   cancel/lost: a user who Stops then Cancels (or whose target dies mid-drain) MUST get the
#   synchronous invalidation + exactly ONE escalation frame. Split the guard by cmd.

# CRITICAL #3 — A RACING `listening` MUST NOT RE-ENGAGE A FINISHING CLIENT. Today that's prevented
#   only by _deliveryDisabled (which Stop no longer sets). Add `&& this._state !== "finishing"` to
#   the listening handler's engagement condition; keep the unconditional startCap clear.

# CRITICAL #4 — NEVER A NON-START FIRST FRAME. The daemon classifies the owner route by the FIRST
#   physical frame (BUG-006, P1.M2.T1.S1). A stop-family call before the editor-start write must be
#   parked (_pendingStopCmd) and applied only after the write resolves; if connect/terminal happened
#   first, the intent is consumed with no frame. Never write stop/cancel/lost before editor-start.

# CRITICAL #5 — AT MOST ONE TERMINAL ESCALATION. cancel/lost while finishing writes once; a repeat
#   (or lost-after-cancel) writes nothing. Track with a boolean set on the first escalation and reset
#   in start(). Delivery never reopens (_deliveryDisabled stays true once set; only start() resets it).

# CRITICAL #6 — THE DAEMON ADMITS; THE CLIENT NEVER COUNTS. No new "queued offers" counter or
#   deadline guessing. The existing next-seq + one-outstanding checks are the only gates (adapters.md).

# CRITICAL #7 — REPLACE, DON'T DUPLICATE, THE PINNED DROP ASSERTION. client.test.ts:222-223 currently
#   asserts the drain final is DROPPED. Flip it to assert the offer surfaces + ACK works. Leaving the
#   old assertion (or skipping it) re-locks the bug or hides it.

# GOTCHA #8 — RUNNING THE REAL TS CLIENT FROM PYTEST. integrations/pi tests run via `node --test`
#   on .ts directly (the repo's package.json). For the integration test, spawn Node with a tiny
#   driver that imports native-client.ts: prefer `node --experimental-strip-types` (Node ≥ 22.6) or
#   the repo's tsx if present in integrations/pi/node_modules — CHECK at implementation time
#   (`node --version`; `ls integrations/pi/node_modules/.bin | grep -E 'tsx|ts-node'`). A hand-rolled
#   JS frame-speaker is NOT a substitute (the test's purpose is the REAL client). Skip cleanly
#   (pytest.skip) if no runner is available; the unit matrix remains the primary gate.

# GOTCHA #9 — BOUNDED NODE SUBPROCESS. Popen + communicate(timeout=30) + kill() on timeout; the driver
#   prints ONE JSON result line; pytest parses it. `timeout 300` on the pytest invocation, bash-tool
#   timeout ≥ 400. Never foreground a daemon; the production ControlServer lives on a private socket
#   under tmp_path via _build_env (AGENTS.md).

# GOTCHA #10 — FULL PATHS. .venv/bin/python; node from PATH is fine (`shutil.which("node")`), but
#   invoke `npm test` from integrations/pi (`cd integrations/pi && npm test`). mypy N/A; ruff optional.
```

## Implementation Blueprint

### Data models and structure

No new public types. Three private fields on `NativeSessionClient`:

```ts
private _startFrameWritten = false;                       // editor-start write succeeded (first physical frame sent)
private _pendingStopCmd: "stop" | "cancel" | "lost" | null = null;  // a stop-family intent parked pre-start
private _escalated = false;                               // cancel/lost already escalated while finishing (one max)
```
All three reset in `start()` alongside the existing `_deliveryDisabled = false; _finishingNotified = false;`.

### Implementation Tasks (ordered)

```yaml
Task 0: PREFLIGHT (no mutation)
  - RUN: grep -n "_sendStopCmd\|_disableDelivery\|_deliveryDisabled\|finishing" integrations/pi/native-client.ts
         sed -n '218,226p' integrations/pi/test/client.test.ts     # the pinned drop assertion
         node --version; ls integrations/pi/node_modules/.bin 2>/dev/null | grep -E 'tsx|ts-node' || echo "(strip-types?)"
         grep -n "finishing is ordered before any final" voice_typing/daemon.py   # daemon compliance
  - EXPECTED: anchors match research §1/§3; a Node runner decision per Gotcha #8.

Task 1: EDIT native-client.ts — fields + start() (pre-start ordering + resets)
  - Add the three fields (after `_finishingNotified` :102). In start(): reset them with the other
    resets (:155-156); set `this._startFrameWritten = true;` right AFTER the successful editor-start
    `writeErr === null` check and BEFORE `_armPing()`; then `if (this._pendingStopCmd) { const c =
    this._pendingStopCmd; this._pendingStopCmd = null; this._sendStopCmd(c); }` (only when
    !this._terminal). This guarantees editor-start is the first frame and the intent follows in order.

Task 2: EDIT native-client.ts — _sendStopCmd split (THE fix)
  - REPLACE :419-433 with (per research §3):
      if (this._terminal) return;
      if (this._state === "idle") return;                                   // nothing to stop
      if (!this._startFrameWritten) { this._pendingStopCmd = cmd; return; }  // pre-start: park, never first
      if (cmd === "stop") {
        if (this._state === "finishing") return;                             // idempotent
        this._state = "finishing";                                           // KEEP the offer + ACK slot
      } else {                                                               // cancel | lost
        this._disableDelivery();                                             // synchronous, before wire
        if (this._state === "finishing" && this._escalated) return;          // one escalation max
        this._escalated = this._state === "finishing";
        this._state = "finishing";
      }
      ...encode + write (unchanged)...
  - NOTE: `_state === "revoked"|"failed"|"ended"` are terminal (covered by the first guard).
    `_state === "starting"` with the start frame written proceeds normally (the daemon handles
    STARTING without opening capture — adapters.md).

Task 3: EDIT native-client.ts — _dispatch listening guard + final comment
  - In case "listening": change `if (!this._deliveryDisabled) {` to
    `if (!this._deliveryDisabled && this._state !== "finishing") {` (keep `this._clearSlot("startCap")`
    unconditional above it). Update the comment: a racing listening must not re-engage a Stop'd client.
  - In case "final": update the :361 comment to "cancel/lost won" (logic unchanged).

Task 4: EDIT native-client.ts — JSDoc (Mode A)
  - stop(): "Graceful stop: the daemon drains the in-flight utterance; the outstanding offer keeps its
    ACK window and valid next-seq drain offers keep surfacing (incl. server-initiated finishing) while
    the target stays valid. Ends with `ended{reason:'stopped'}` after the verified splice ACKs."
  - cancel()/lost(): "…disables offer/ACK synchronously BEFORE the wire — also while finishing (after a
    Stop); at most one terminal escalation; never reopens delivery."

Task 5: EDIT test/client.test.ts — replace the drop assertion + add the race matrix
  - REPLACE :222-223 with: pushJson final seq 3 "drain" → offers.length === 3 (seq 3 surfaced);
    ack(3) === true; ONE applied frame for seq 3; then ended{reason:"stopped", recoverable:false} →
    ended recorded, state "ended", losses [].
  - ADD tests (same rig idiom): stop_keeps_outstanding_offer_ack; server_initiated_finishing_delivers;
    cancel_after_stop_invalidates_before_wire_once; lost_after_stop_same; stop_while_starting_accepts_
    starting_once_and_ignores_listening_reengage; stop_before_start_frame_is_sent_after_editor_start;
    stop_when_idle_or_ended_writes_nothing.

Task 6: CREATE tests/test_native_stop_drain.py (real ControlServer + real TS client)
  - Module docstring: purpose, hermetic guarantee (private socket via _build_env, tripwire backend,
    fake host, bounded Node), skip when node/runner absent, run command.
  - `_run_node_driver(script_path_or_inline, socket_path) -> dict`: Popen(node …), communicate(timeout=30),
    kill on timeout, parse the last stdout line as JSON.
  - Driver (TS/JS importing native-client.ts): connect → start({context:""}) → wait listening →
    signal "ready" → on stop signal: client.stop(); record offers/acks/ended → print JSON.
  - test_stop_with_inflight_final_applies_once_and_ends_stopped: env=_build_env; node driver ready;
    put utterance in flight (host relay seam), client.stop(), deliver drain final via d.on_final +
    _text_returned → driver reports offers==1, acks==1, ended reason "stopped", recoverable false,
    elapsed < 1.0 s; the daemon socket saw exactly one `applied`.
  - test_cancel_while_finishing_does_not_apply_or_ack; test_target_loss_while_finishing_sends_lost_
    once_no_apply. Tripwire: env.be.typed == [] throughout.
  - Skip guard: `pytest.mark.skipif(shutil.which("node") is None, reason="node absent")` + runner check.

Task 7: DOCS (Mode A) — client-api.md + README.md
  - client-api.md:34 stop() row → "Graceful stop: keeps the outstanding offer + ACK window; valid
    next-seq drain offers keep surfacing while the target is valid; daemon drains and ends
    (`ended{stopped}`)."; :47 onOffer "never after stop/cancel/lost/terminal" → "never after
    cancel/lost/terminal (Stop still delivers the drain offer)"; :48 onFinishing unchanged.
  - README.md indicator table :62-64 + wire summary :165-168: add the law line.

Task 8: VALIDATE
  - cd integrations/pi && npm test
  - timeout 300 .venv/bin/python -m pytest tests/test_native_stop_drain.py -q     (bash timeout 400)
  - timeout 600 .venv/bin/python -m pytest tests/test_native_socket.py tests/test_native_lifecycle.py -q
  - git status --short == the 5 files (4 modified + 1 new).
```

### Implementation Patterns & Key Details

```ts
// THE split (Critical #1/#2/#5):
private _sendStopCmd(cmd: "stop" | "cancel" | "lost"): void {
	if (this._terminal) return;
	if (this._state === "idle") return;
	if (!this._startFrameWritten) { this._pendingStopCmd = cmd; return; }   // never a non-start first frame
	if (cmd === "stop") {
		if (this._state === "finishing") return;        // idempotent; offer + ACK slot preserved
		this._state = "finishing";
	} else {
		this._disableDelivery();                         // sync invalidation BEFORE wire (also while finishing)
		if (this._state === "finishing" && this._escalated) return;
		this._escalated = this._state === "finishing";
		this._state = "finishing";
	}
	void this._write(encodeLine(validateRequest({ cmd, id: this._id }))).then(/* unchanged */);
}

// Racing listening must not re-engage (Critical #3):
case "listening": {
	if (this._state !== "starting" && this._state !== "finishing") { this._revoke(...); return; }
	this._clearSlot("startCap");
	if (!this._deliveryDisabled && this._state !== "finishing") { this._state = "listening"; this.cbs.onListening(info); }
	return;
}

// Pre-start ordering (Critical #4) — in start(), after the successful editor-start write:
this._startFrameWritten = true;
... arm timers ...
if (!this._terminal && this._pendingStopCmd) { const c = this._pendingStopCmd; this._pendingStopCmd = null; this._sendStopCmd(c); }
```

### Integration Points

```yaml
PI CLIENT (integrations/pi/native-client.ts):
  - semantics: "stop = graceful finishing (offer/ACK retained); cancel/lost = local invalidation before wire"
  - new private fields: "_startFrameWritten, _pendingStopCmd, _escalated"
  - public surface: "UNCHANGED (stop/cancel/lost/ack + callbacks)"
DAEMON (voice_typing/daemon.py): UNCHANGED — native_stop's DRAINING stage + finishing-before-final ordering already comply
CONSUMERS:
  - P1.M3.T1.S2 (Lua parity): "ports the same stop-vs-cancel/lost law to client.lua"
  - P1.M3.T3.S2 (keyboard dispatch): "relies on Stop draining-and-applying"
  - S4 splice (unchanged): "keeps calling ack(seq) after a verified edit — now also for the drain offer"
DOCS: native-client.ts JSDoc, docs/client-api.md rows, README.md indicator + wire law
```

## Validation Loop

### Level 1: Syntax + type (immediate)
```bash
cd /home/dustin/projects/voice-typing/integrations/pi
npx tsc --noEmit -p . 2>/dev/null || node --experimental-strip-types -e "import('./native-client.ts').then(()=>console.log('TS loads'))" 2>&1 | tail -2
# Expected: no type errors / "TS loads". (If the repo has no tsc, the node --test run is the gate.)
```

### Level 2: Unit suite (THE gate)
```bash
cd /home/dustin/projects/voice-typing/integrations/pi && npm test
# Expected: all files pass, incl. client.test.ts with the REPLACED assertion + the new race tests.
```

### Level 3: Cross-boundary integration (real ControlServer + real client)
```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_native_stop_drain.py -v      # bash-tool timeout ≥ 400
# Expected: Stop → offers 1, applied 1, ended(stopped, nonrecoverable), elapsed < 1 s; Cancel/Lost → 0 applied.
# Skips cleanly (not errors) when node/runner is absent.
timeout 600 .venv/bin/python -m pytest tests/test_native_socket.py tests/test_native_lifecycle.py -q
# Expected: green (daemon-side behavior untouched).
```

### Level 4: Docs + scope guard
```bash
cd /home/dustin/projects/voice-typing
grep -nE 'never after stop|no offers after|dropped here' integrations/pi/docs/client-api.md integrations/pi/README.md integrations/pi/native-client.ts
# Expected: NO matches (the stale Stop-drops-everything claims are gone).
git status --short   # exactly: 4 M (native-client.ts, client.test.ts, client-api.md, README.md) + ?? tests/test_native_stop_drain.py
```

## Final Validation Checklist

### Technical Validation
- [ ] `npm test` (integrations/pi) green; the drop assertion replaced (grep "dropped (delivery disabled)" → none).
- [ ] `tests/test_native_stop_drain.py` green or clean skip; `test_native_socket.py` + `test_native_lifecycle.py` green.
- [ ] No type errors (tsc if available).

### Feature Validation
- [ ] Stop keeps the outstanding offer + ACK; the drain final surfaces; `ack` works; `ended(stopped)` promptly (no 5 s timeout, no loss).
- [ ] Cancel/Lost (incl. after Stop, incl. target loss while finishing) invalidate before the wire, escalate once, never reopen.
- [ ] Startup races: `starting` accepted once; racing `listening` doesn't re-engage; pre-start intent serialized after editor-start (never first).
- [ ] Idle/ended/repeat guards hold.

### Code Quality Validation
- [ ] No client-side offer counting; existing next-seq/one-outstanding gates unchanged.
- [ ] v1 codecs, ACK/lease/start-cap timings, ping/lease arming, ended/revoke/close paths untouched.
- [ ] Only the 5 files changed; no session.ts/guard.ts/editor.ts/client.lua/daemon.py/config.py edits.

### Documentation & Deployment
- [ ] JSDoc + client-api.md + README reflect the Stop-vs-Cancel/Lost law (no stale "no offers after stop").
- [ ] No new env vars; the integration test is bounded and torn down on every exit path.

## Anti-Patterns to Avoid

- ❌ Don't call `_disableDelivery()` from `stop()` — it clears the ACK slot and kills the drain offer (THE bug) (Critical #1).
- ❌ Don't early-return cancel/lost on `finishing` — they must invalidate + escalate once even after a Stop (Critical #2/#5).
- ❌ Don't let a racing `listening` flip a finishing client back to Listening (Critical #3).
- ❌ Don't write stop/cancel/lost before the editor-start frame — park the intent (Critical #4).
- ❌ Don't add a queued-offer counter or new deadline logic — the daemon admits (Critical #6).
- ❌ Don't leave the "finals during a stop-drain are dropped" assertion in place — replace it (Critical #7).
- ❌ Don't substitute a hand-rolled JS frame-speaker for the real TS client in the integration test (Gotcha #8).
- ❌ Don't edit session.ts/guard.ts/editor.ts (BUG-005), client.lua (S2), daemon.py, or config.py — out of scope.
- ❌ Don't run the daemon in the foreground or leave the Node driver unbounded (Gotcha #9).

---

**Confidence Score: 9/10** — the defect, its exact lines, the law, and the daemon's compliance are pinned; the fix is local to one method plus a guard and three fields with the public surface unchanged; the pinned assertion and the race matrix make the behavior un-losable; and the cross-boundary test recipe is the architecture note's own. The −1 reserves the one environment choice (how to run the real TS client under Node for the integration test), mitigated by a decision rule + a clean skip and by the unit matrix being the primary gate.

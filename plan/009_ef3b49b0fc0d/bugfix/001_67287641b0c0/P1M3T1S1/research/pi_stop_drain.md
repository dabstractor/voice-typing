# Research — P1.M3.T1.S1 Retain verified Pi offer delivery through Stop (BUG-002, native-client.ts)

Ground truth verified 2026-12-05 by reading integrations/pi/native-client.ts (the full stop-family
+ _dispatch + ack paths), the daemon's native pump (daemon.py ~527-561: `finishing` ordered BEFORE
any drain final), architecture/adapters.md §BUG-002, the TS test harness (client.test.ts) and the
Python integration seams (test_native_socket.py::_build_env, test_native_lifecycle.py::_ev/
_text_returned, pi_wrapper_smoke.py's bounded Node spawn), and the docs surfaces.

---

## 1. The bug (exact sites)

`NativeSessionClient._sendStopCmd(cmd)` (native-client.ts:419-433) treats `stop`, `cancel`, and
`lost` IDENTICALLY: `if (this._terminal || this._state === "finishing") return;` then
`this._disableDelivery()` (sets `_deliveryDisabled`, clears the ACK slot, nulls `_outstanding`)
→ `finishing` → write the cmd. The `final` handler (:360-382) starts with `if (this._deliveryDisabled)
return;` — so the daemon's drain `final` is dropped silently. Result on a mid-sentence Stop: the last
utterance is never inserted, the indicator sits in `Finishing` for the 5 s ACK deadline, and the
session ends `ended{reason:'timeout', recoverable:true}` (a spurious recovery warning). The suite
PINS the drop: client.test.ts:222-223 "finals during a stop-drain are dropped (delivery disabled)".

The daemon side is CORRECT: `native_stop` (owner Stop, generic Stop vs an owner, idle auto-stop) uses
the DRAINING stage; the pump emits `finishing` ONCE, ordered BEFORE any drain final (daemon.py
:539-561: "finishing is ordered before any final"); it admits exactly the single in-flight utterance
plus already-queued offers. `native_cancel`/`native_lost` enforce no-further-delivery when revoked.

## 2. The law to implement (adapters.md §BUG-002 — verbatim intent)

- **Separate graceful finishing (stop) from local invalidation (cancel/lost).** The CLIENT must not
  count or guess how many queued offers are valid after Stop — the DAEMON admits the drain utterance.
  The client continues the existing next-seq + one-outstanding-offer checks and applies only while the
  pinned target is valid (S4's splice does the target check; the client just keeps delivering).
- **Stop**: preserves the outstanding offer + its ACK deadline (do NOT clear the slot); enables NEW
  valid next-seq drain offers (including when the daemon initiates `finishing` server-side — the
  existing `finishing` handler already accepts it from starting/listening/finishing).
- **Cancel/Lost** (also when already finishing, i.e. after a Stop): disable offer/ACK synchronously
  BEFORE the wire (clear the ACK slot, null `_outstanding`), allow ONE terminal escalation (write
  the cancel/lost frame), never reopen delivery. So `_sendStopCmd` must NOT early-return on
  `finishing` for cancel/lost — only stop is idempotent/no-op once finishing.
- **Stop racing startup**: accept the legitimate `starting` handshake confirmation at most once if the
  start frame was sent; a racing `listening` may clear the start cap timer but must NOT switch back to
  Listening (the existing code already guards this via `_deliveryDisabled` — but under the new law
  Stop does NOT set `_deliveryDisabled`, so the `listening` handler needs an explicit "finishing →
  stay finishing" check).
- **Pre-start connect race**: both transports connect asynchronously. A stop-family action BEFORE the
  start frame was written must either end locally before reservation or serialize after the first
  start frame; NEVER put stop/cancel/lost first on the wire (the daemon classifies the owner route by
  the FIRST physical frame — P1.M2.T1.S1's lock, BUG-006), never re-arm on a stale connect, never make
  an invalid draft eligible. Concretely: while `_state === "starting"` and the start frame has not
  been written, record the pending intent (stop/cancel/lost); after the write resolves, apply it
  (stop → finishing; cancel/lost → invalidate + write). If connect failed/terminal → the intent is
  consumed by the terminal path (no frame).
- **Guard idle/repeated/terminal calls**: stop when idle/ended → no-op (optionally one warn); repeated
  stop while finishing → no-op; cancel/lost when terminal → no-op.
- **Preserve**: leased finishing (ping/lease timers keep running until `ended`), the v1 codecs, lease/
  ACK timings (ACK_DEADLINE_S, START_CAP_S), target checks, and EXACTLY ONE ACK from the verified
  splice (S4's `ack(seq)` hook — the client never auto-ACKs; it stays accepted for the outstanding
  seq while finishing).

## 3. The code regions (exact, for anchors)

- `stop()` JSDoc (:188-190) — says "disable local delivery FIRST… finals during the drain are dropped
  here" → REWRITE (Mode A).
- `_dispatch` `case "listening"` (:331-351) — currently `if (!this._deliveryDisabled) { _state =
  "listening"; onListening }`. Under the new law a Stop-then-racing-listening must NOT flip to
  listening: change the condition to `if (!this._deliveryDisabled && this._state !== "finishing")`
  (keep the startCap clear unconditional).
- `_dispatch` `case "final"` (:360-382) — UNCHANGED logic (deliveryDisabled drop + state gate
  listening|finishing + overlap + next-seq + slot + onOffer). Under the new law `_deliveryDisabled`
  is false after Stop, so the drain offer flows. No edit needed here except the comment at :361
  ("stop/cancel/lost won") → "cancel/lost won".
- `_sendStopCmd` (:419-433) — THE fix: split by cmd:
  ```
  private _sendStopCmd(cmd) {
    if (this._terminal) return;
    if (this._state === "idle") return;              // nothing to stop (guard idle)
    if (this._state === "starting" && !this._startFrameWritten) { this._pendingStopCmd = cmd; return; }  // pre-start race
    if (cmd === "stop") {
      if (this._state === "finishing") return;       // idempotent
      this._state = "finishing";                     // KEEP the outstanding offer + ACK slot
      ...write stop...
    } else {                                          // cancel | lost — local invalidation, even while finishing
      this._disableDelivery();                        // synchronous, before wire
      if (this._state === "finishing" && this._escalated) return;   // at most ONE terminal escalation
      this._escalated = (this._state === "finishing");
      this._state = "finishing";
      ...write cmd...
    }
  }
  ```
  (Field additions: `private _startFrameWritten = false;` set true right after the successful
  `_write(line)` of editor-start; `private _pendingStopCmd: "stop"|"cancel"|"lost"|null = null`;
  `private _escalated = false;` reset in start(). After the start write resolves (non-terminal), if
  `_pendingStopCmd` → call `_sendStopCmd(pending)` — now `_startFrameWritten` is true.)
- `start()` (:144-187) — add the two resets + the post-write pending intent drain. The `_armStartCap`
  stays; a Stop-while-starting keeps the cap (the daemon will answer finishing/ended).
- `_disableDelivery` (:437-441) — unchanged (used by cancel/lost/ended/revoke/close).
- `close()` (:229-241) — unchanged.

## 4. Tests

### 4a. Unit (integrations/pi/test/client.test.ts — node --test, fake transport/clock)
- REPLACE the drop assertion (:222-223) with: the drain final surfaces as offer `{seq:3, text:"drain"}`;
  `ack(3)` returns true and writes ONE applied frame; then `ended{reason:"stopped", recoverable:false}`
  (the daemon's clean drain end); callbacks exactly once.
- ADD: (i) stop keeps an ALREADY-outstanding offer's ACK slot (offer seq 2 outstanding → stop →
  ack(2) true → applied written); (ii) server-initiated `finishing` then a valid final → offered;
  (iii) cancel after stop (finishing) → `_deliveryDisabled`, outstanding cleared, cancel frame written
  ONCE, a second cancel/lost writes nothing, a late final is dropped, no ack; (iv) lost after stop →
  same; (v) stop-while-starting: `starting` confirmation accepted once; a racing `listening` clears the
  start cap but state stays `finishing` and onListening does NOT fire; (vi) pre-start race: stop()
  before the start frame → no stop frame before editor-start; after connect+write the stop is sent
  (order: editor-start, then stop); (vii) idle stop → no frame, no state change; ended → no-op.
- Run: `cd integrations/pi && npm test` (node --test; no network, fake clocks).

### 4b. Integration (NEW tests/test_native_stop_drain.py — real ControlServer + real TS client)
Per adapters.md: reuse `tests/test_native_socket.py::_build_env` (real VoiceTypingDaemon + ControlServer
on a private socket, fake host, tripwire backend) + `tests/test_native_lifecycle.py::_ev`/`_text_returned`.
Spawn the real `NativeSessionClient` in a bounded Node subprocess over `node:net` (pattern: the repo's
pi_wrapper_smoke.py Popen + kill; use `node --input-type=module -e <script>` or a small .mjs under
tests/ importing `../integrations/pi/native-client.ts` via tsx/`--experimental-strip-types` — check
Node ≥ 22.6 for strip-types; otherwise a tiny JS driver speaking the SAME frames is NOT acceptable
for this test's purpose: the point is the REAL client). Drive: reach listening (start frame →
listening event), put utterance 7 in flight (`d._in_flight` seam from the repro), `client.stop()`,
deliver the drain final → assert the client logged ONE `offer` + ONE `applied` ACK on the socket and
reached `ended(stopped, nonrecoverable)` promptly (< 1 s, not the 5 s timeout). Then Cancel and Lost
variants: no offer/ACK applied; target loss while finishing → `lost` disables before wire.
Bounded: `subprocess.Popen`, `communicate(timeout=30)`, kill on timeout; the node script prints a
JSON result line; the pytest reads it. Use `pytest.mark.skipif(not shutil.which("node"))`.
Run: `timeout 300 .venv/bin/python -m pytest tests/test_native_stop_drain.py -q` (bash timeout ≥ 400).

## 5. Docs (Mode A)
- native-client.ts JSDoc: stop() ("Graceful stop: the daemon drains the in-flight utterance; valid
  next-seq offers keep surfacing and ACKing while the target stays valid"), cancel()/lost() ("also
  while finishing: disables offer/ACK synchronously before the wire; at most one terminal escalation"),
  the onOffer comment (never after cancel/lost/terminal — stop is NOT in the list).
- integrations/pi/docs/client-api.md:34 (`stop()` row) + :47 (`onOffer` "never after stop/cancel/lost/
  terminal" → "never after cancel/lost/terminal") + :48 (onFinishing) — rewrite the stop row.
- integrations/pi/README.md:62-64 indicator table (Stop sent/daemon finishing → Finishing; Cancel sent
  → cleared immediately) + :165-168 wire summary — add the law: "stop drains (editor stays the sink;
  the in-flight final is offered + ACKed once); cancel/lost invalidate local delivery before the wire".

## 6. Scope
Files: integrations/pi/native-client.ts, integrations/pi/test/client.test.ts, NEW tests/
test_native_stop_drain.py, integrations/pi/docs/client-api.md, integrations/pi/README.md. NOT
session.ts/guard.ts/editor.ts (BUG-005 = P1.M3.T3.*), NOT client.lua (BUG-002 Lua = P1.M3.T1.S2 —
consumes this behavior for parity), NOT daemon.py (daemon side is compliant), NOT config.py
(parallel P1.M2.T2.S2 — disjoint).

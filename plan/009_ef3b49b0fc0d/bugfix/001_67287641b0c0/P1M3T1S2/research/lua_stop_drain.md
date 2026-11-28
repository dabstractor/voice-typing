# Research — P1.M3.T1.S2: Retain verified Lua offer delivery through Stop (BUG-002)

Ground truth verified 2025-11-28 by reading `integrations/neovim/lua/voice_typing/client.lua` (566 lines),
`integrations/neovim/tests/client_fake_test.lua` (476), `tests/run.sh`, `tests/run.lua`, the Neovim README,
`architecture/adapters.md` (the law), and the parallel Pi PRP (P1.M3.T1.S1 — the contract to mirror 1:1).
Baseline: `nvim --headless -S integrations/neovim/tests/run.lua` → `run.lua: ALL GREEN (267 assertions)`.

## 1. The bug in client.lua (exact lines)

`Client:_send_stop_cmd(cmd)` (:394-407) treats ALL stop-family commands identically:
```lua
function Client:_send_stop_cmd(cmd)
  if self._terminal or self._state == "finishing" then return end
  self:_disable_delivery()            -- clears outstanding + the ack slot — for stop TOO
  self:_set_state("finishing")
  ... encode + write ...
```
So `stop()` kills the drain offer before it arrives: the daemon's drain `final` is dropped at
`_dispatch_event` `final` branch (`if self._delivery_disabled then return end`, :336), the ack slot is
gone, and the session sits in `finishing` until the daemon's 5 s ACK deadline ends it
`ended{reason="timeout", recoverable=true}` — a spurious recovery warning on every normal Stop-with-
pending-utterance (PRD BUG-002 repro (c)). The README :72 already PROMISES "graceful drain (editor stays
the sink)" while :55 says "never after stop/cancel/lost" — the docs contradict each other; the code
matches neither.

## 2. The law (adapters.md §BUG-002 + the Pi contract — mirror 1:1)

1. **stop = graceful finishing.** Do NOT call `_disable_delivery()`. Keep `_outstanding` + the `ack`
   slot; a valid next-seq drain `final` surfaces via `on_offer`; `ack(seq)` works; server-initiated
   `finishing` (idle auto-stop, or Stop-vs-startup races) is accepted and delivers the same way.
2. **cancel/lost = local invalidation BEFORE the wire — even while already `finishing` (after a Stop).**
   `_disable_delivery()` synchronously first, then the frame. At most ONE terminal escalation while
   finishing (a repeat call, or lost-after-cancel, writes nothing). Irreversible: delivery never reopens.
3. **Stop racing startup.** `starting` is the legitimate handshake confirmation — accept it at most
   once (only if the start frame was actually written); a racing `listening` clears the start-cap timer
   but must NOT switch a finishing client back to Listening or fire `on_listening`.
4. **Before the start frame** (connect is async): a stop-family call must never be the FIRST physical
   frame (the daemon classifies the owner route by the first frame — BUG-006). Park the intent and apply
   it in order right after the editor-start write lands. "Guard connecting/starting/terminal races."
5. **Idle/terminal/repeat guards.** stop when idle/ended → no frame; stop while finishing → no-op;
   cancel/lost when terminal → no-op.
6. **Keep unchanged:** the v1 codecs, ACK/lease/start-cap timings, ping arming, the no-fallback law,
   `_terminal_transition`/`_revoke`/`_reject_setup`, the public surface (`stop/cancel/lost/ack` +
   callbacks). The daemon admits queued offers; the client never counts (adapters.md).

## 3. The one place Lua differs from Pi — the ASYNC CONNECT

Pi's `start()` writes editor-start synchronously-ish (the write is in `start()`); Lua's editor-start is
written in `_on_connected` (the transport's async connect callback). So a `stop()` issued right after
`start()` (state `connecting`) arrives BEFORE the start frame exists. Today it wrongly writes `stop` as
the first frame (BUG-006 owner-route breach) and then `_on_connected` STILL writes editor-start and
arms ping/lease/start_cap on a finishing client (the "re-arm on stale connect" adapters.md forbids).

**Resolution (mirrors Pi's `_startFrameWritten`/`_pendingStopCmd` law, adapted to the async connect):**
- new fields (all reset in `start()`): `_start_frame_written=false`, `_pending_stop_cmd=nil`,
  `_escalated=false`.
- `_send_stop_cmd`: terminal → return; `idle` → return; **not `_start_frame_written`** → park
  `_pending_stop_cmd=cmd` and return (NO frame, NO state change — nothing is reserved yet); else the
  split (stop keeps delivery / cancel-lost disable-first + one escalation).
- `_on_connected`: if `_terminal` → return (existing). After the successful editor-start write callback:
  set `_start_frame_written=true`; **if `self._state == "finishing"`** (a parked intent or a
  cancel/lost/stop that raced the connect) → do NOT arm ping/lease/start_cap; drain the parked intent
  (`_pending_stop_cmd`) in order. Otherwise arm the timers as today, then drain any parked intent.
  This guarantees editor-start is the first frame and the intent follows it; no stale re-arm.
- `_dispatch_event` `starting`: accept when `_state == "starting"` OR `_state == "finishing"` **and the
  start frame was written** — at most once (`_starting_accepted` flag; a second is a loss). A `starting`
  while `finishing` does not re-engage anything.
- `_dispatch_event` `listening`: keep the `starting|finishing` acceptance; clear `start_cap`
  unconditionally; engage Listening ONLY when `not _delivery_disabled and _state ~= "finishing"`.
- `_dispatch_event` `final`: unchanged checks (delivery-disabled drop is now ONLY cancel/lost;
  next-seq; one-outstanding; state ∈ {listening, finishing}); the schedule-time `_delivery_disabled`
  recheck stays (the schedule-before-Cancel race test — test #9-style — must keep passing).

## 4. Test design — `client_fake_test.lua` (append cases 17-27; reuse `build()`/`jenc`/`kinds`)

| # | Case | Asserts |
|---|---|---|
| 17 | stop keeps outstanding offer + ack | listening → final 1 (offer) → `stop()` → `_outstanding==1`, ack slot STILL armed, probe at write shows `disabled==false` → `ack(1)==true` writes ONE applied → finishing |
| 18 | drain final after stop surfaces + acks | `stop()` → feed finishing → feed final seq N → offer fired; `ack(N)` true |
| 19 | server-initiated finishing (idle auto-stop) delivers | listening → feed finishing (no local stop) → on_finishing once → feed final → offer → ack true → feed ended(stopped,false) → on_ended once, no loss |
| 20 | cancel while finishing (after stop) invalidates before wire, once | stop → outstanding offer → cancel → probe disabled true/outstanding nil BEFORE write; ack(seq) false; a second cancel writes nothing; late final → no offer |
| 21 | lost while finishing — same law, no double escalation | stop → lost → ONE lost frame; then cancel → no write |
| 22 | stop while starting: `starting` accepted once, racing `listening` doesn't re-engage | start → `starting` state → stop → feed starting (ok, no loss) → feed starting again → loss `event:starting-in-finishing`-class; feed listening → start_cap cleared, state stays finishing, NO on_listening |
| 23 | stop before the start frame (connecting) is parked, sent after editor-start | start() (transport connect DEFERRED — need a deferred-connect fake variant) → stop() → zero writes → connect completes → writes[1] editor-start, writes[2] stop; NO ping/lease/start_cap armed (no stale re-arm) |
| 24 | cancel/lost before the start frame likewise parked + invalidates synchronously | deferred connect → cancel() → `_delivery_disabled` true IMMEDIATELY (before any wire), outstanding nil → connect → editor-start then cancel; timers not armed |
| 25 | idle/terminal guards | stop() when idle → no write, state idle; stop after ended → no write; cancel after ended → no write; stop twice while finishing → one frame |
| 26 | timer reentrancy after stop | after stop: firing the (still-armed) lease/ping timers behaves as today (ping writes ping; lease timeout is still a loss — Stop does not disable timers); after cancel: firing a stale ack handle is inert (already cleared) |
| 27 | non-resumption | after cancel (any state), feeding `final`/`finishing`/`listening` never yields an offer/listening; after a drain offer is acked, a duplicate `final` same seq → loss `final:seq` (next-seq law unchanged) |

Fake harness addition: a **deferred-connect** transport option (`t.defer_connect = true` → `connect()`
stores handlers without calling `on_connected`; `t:finish_connect()` fires it) — needed for #23/#24;
otherwise identical. Also a `t.writes` probe (exists). Mirror test #9's `write_probe` idiom for the
before-wire ordering assertions.

## 5. Docs (Mode A)

- `client.lua`: rewrite the header "SCHEDULED UI CALLBACKS"/stop-family comments + `stop()`/`cancel()`/
  `lost()`/`_send_stop_cmd()`/`_disable_delivery()` doc comments (stop :170-172 currently says "finals
  during the drain are dropped here" — now false).
- `integrations/neovim/README.md`: :55 `on_offer` "never after stop/cancel/lost" → "never after
  cancel/lost/terminal (Stop still delivers the drain offer)"; :56 on_finishing (add: also server-
  initiated — idle auto-stop); :72 stop row → the guarded graceful law; :73 cancel/lost row → add
  "even while finishing; at most one escalation; never reversed"; the Timers table (:76-84): note the
  ACK deadline survives Stop and is cleared by Cancel/Lost; the state machine para :33-36 (stop vs
  cancel). NO changelog voice.

## 6. Scope + validation

- EDIT: `client.lua`, `tests/client_fake_test.lua`, `README.md` (3 files). NOT `init.lua`/`guard.lua`/
  `splice.lua`/`target.lua`/`toggle.lua`/`statusline.lua`/`protocol.lua`/`transport.lua` (S2's siblings
  + P1.M3.T2.*), NOT daemon.py (compliant), NOT the Pi files (S1).
- Gate: `timeout 150 sh integrations/neovim/tests/run.sh` → `run.sh: ALL GREEN` (inner timeouts per
  AGENTS.md; bash-tool timeout ≥ 200). Baseline 267 assertions; expect ~267 + ~90 new.
- Downstream: P1.M3.T2.S1's controller consumes `stop/cancel/lost/ack` UNCHANGED — only the semantics.

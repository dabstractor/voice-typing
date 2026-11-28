# PRP — P1.M3.T1.S2: Retain verified Lua offer delivery through Stop (BUG-002)

## Goal

**Feature Goal**: Make the Neovim native client (`integrations/neovim/lua/voice_typing/client.lua`) honor
the PRD's graceful Stop — **"Stop (finish the current utterance)"; "stop drains, retaining the editor as
sink"** — by separating graceful finishing (`stop`) from local invalidation (`cancel`/`lost`), mirroring
the Pi client's fix (P1.M3.T1.S1, the parallel contract) 1:1. Today `Client:_send_stop_cmd` disables
local delivery for ALL three stop-family commands, so the daemon's drain `final` is dropped: a
mid-sentence Stop loses the last utterance and ends in a spurious 5 s `ended(timeout, recoverable)`
recovery warning. After the fix: Stop keeps the outstanding offer + its ACK window, lets valid
next-seq drain offers surface (including server-initiated `finishing` from idle auto-stop), and reaches
`ended(stopped)` promptly with exactly ONE ACK from the verified splice; Cancel/Lost (also after Stop,
and even before the start frame) still disable offer/ACK synchronously before the wire with at most one
terminal escalation and never reopen delivery. The public surface (`stop/cancel/lost/ack` + callbacks),
the v1 codecs, the timer values and the scheduler API are UNCHANGED — only Stop-family semantics.

**Deliverable** (code + tests + Mode A docs; no new production modules):
1. `integrations/neovim/lua/voice_typing/client.lua` — split `_send_stop_cmd` by command; add
   `_start_frame_written` / `_pending_stop_cmd` / `_escalated` / `_starting_accepted`; make `_on_connected`
   never re-arm a finishing client and drain a parked intent after the editor-start write; guard the
   `starting`/`listening` handlers against re-engaging a finishing client; rewrite the stop/cancel/lost
   doc comments.
2. `integrations/neovim/tests/client_fake_test.lua` — ADD cases 17-27 (the race matrix below) + a
   deferred-connect option on the fake transport. (The existing 16 cases stay byte-identical.)
3. Docs (Mode A): `client.lua` public comments + `integrations/neovim/README.md` (`on_offer`/`on_finishing`
   rows, the `stop`/`cancel`/`lost` method rows, the Timers table, the state-machine paragraph).

**Success Definition**:
- (a) `client:stop()` while an offer is outstanding: the ACK slot survives (`_timers.ack` still armed),
  `ack(seq)` returns `true` and writes ONE `applied`; a subsequent valid drain `final {seq: next}` fires
  `on_offer`; `ack` works; `ended{reason:"stopped"}` fires `on_ended` once — no `ack:timeout`, no loss.
- (b) `client:cancel()` / `client:lost()` — before OR after a Stop (state `finishing`), and before the
  start frame (state `connecting`): `_delivery_disabled` is set synchronously before any wire write, the
  outstanding offer/ACK slot is cleared, the cancel/lost frame is written EXACTLY once (a repeat call
  writes nothing), late finals never fire `on_offer`, `ack()` returns `false`.
- (c) Stop racing startup: the `starting` handshake is accepted at most once (only if the start frame was
  written); a racing `listening` clears the start-cap timer but does NOT switch a finishing client back to
  Listening or fire `on_listening`.
- (d) Before the start frame (async connect): a stop-family call writes NOTHING; after `editor-start` is
  written the parked intent is applied in order (never stop/cancel/lost as the first physical frame —
  BUG-006's owner-route lock), and a finishing client never has ping/lease/start_cap armed by the stale
  connect callback.
- (e) Idle/ended/repeated calls are guarded: stop when idle/ended → no frame; stop while finishing →
  no-op; cancel/lost when terminal → no-op.
- (f) `timeout 150 sh integrations/neovim/tests/run.sh` → `run.sh: ALL GREEN` (baseline 267 assertions
  + the new matrix); the existing 16 cases unchanged and still passing.
- (g) No out-of-scope files: NOT `init.lua`/`guard.lua`/`splice.lua`/`target.lua`/`toggle.lua`/
  `statusline.lua`/`protocol.lua`/`transport.lua` (P1.M3.T2.* own them), NOT the Pi files (S1), NOT
  `voice_typing/daemon.py` (compliant), NOT `PRD.md`/`tasks.json`/`prd_snapshot.md`/`.gitignore`.

## User Persona

**Target User**: the Neovim user dictating in Insert mode who presses Stop (a future `<Plug>`/`:VoiceTyping
stop` route from P1.M3.T2.S2) mid-sentence.

**Use Case**: Stop with an utterance in flight → the drained sentence is spliced as ONE verified edit +
ONE ACK → the indicator leaves `Finishing` promptly on `ended(stopped)` — no recovery warning. Cancel or
a target loss at any point (even during the drain) → nothing further is inserted, ever.

**User Journey**: listening → partial offers spliced/ACKed → `stop` → `finishing` → drain `final seq N`
→ splice verifies → `ack(N)` → `ended{stopped}` → indicator clears. Versus: `cancel` → delivery dead
instantly → cancel frame once → late `final` ignored.

**Pain Points Addressed**: every ordinary Stop-with-pending-utterance currently loses the last sentence
(recover-only) and shows "dictation ended (timeout) — recover…" for 5 s. The PRD's Stop semantic becomes
real on the Lua adapter; Cancel/Lost semantics are preserved exactly.

## Why

- **PRD §4.8.1 + T10c are unmet on the Lua client**: "Stop (including idle auto-stop) accepts at most the
  already-in-flight final and allows queued offers to settle only while the original target remains
  valid"; "Prove Stop applies an eligible in-flight final while Cancel does not." The daemon complies
  (native_stop's DRAINING stage, `finishing` ordered before the drain final); only the client drops the offer.
- **Parity with the Pi fix (S1)** — the item says "Match Pi's delivery and escalation semantics without
  changing the wire surface or scheduler API." Both adapters must exhibit the same law so P1.M3.T2.S1's
  controller and the per-editor qualification (T10c) can rely on one behavior.
- **The daemon owns admission** (adapters.md): the client must not count queued offers; it only continues
  the existing next-seq / one-outstanding checks and applies while the target is valid.
- **The README already promises the behavior** (`client:stop() | graceful drain (editor stays the sink)`)
  while also claiming `on_offer` is "never after stop/cancel/lost" — the docs contradict each other and
  the code matches neither. The fix + Mode A docs resolve all three.
- **Consumed downstream**: P1.M3.T2.S1 (controller) calls `stop/cancel/lost/ack` — unchanged signatures,
  corrected semantics.

## What

Split `_send_stop_cmd` into graceful (`stop`) vs invalidating (`cancel`/`lost`) paths; keep the ACK slot on
Stop; allow one terminal escalation for cancel/lost while finishing; serialize a pre-start stop-family
intent after the first start frame; keep a racing `starting`/`listening` from re-engaging a finishing
client; guard idle/terminal/repeat calls. Add the race matrix to the fake suite + Mode A docs.

### Success Criteria

- [ ] `_send_stop_cmd("stop")` no longer calls `_disable_delivery()`; `_outstanding` and the `ack` timer survive a Stop.
- [ ] `_send_stop_cmd("cancel"|"lost")` calls `_disable_delivery()` synchronously before the wire even when already `finishing`, writes the frame once, and a repeat call writes nothing.
- [ ] A stop-family call before the start frame is parked (`_pending_stop_cmd`) and applied right after the editor-start write; `_on_connected` never arms ping/lease/start_cap on a finishing client.
- [ ] `_dispatch_event` `starting`: accepted from `finishing` at most once (start frame written); a second is a loss. `listening`: from `finishing`, clears `start_cap` but does NOT set state to `listening` nor call `on_listening`.
- [ ] `client_fake_test.lua`: cases 17-27 added (≥ 11 new blocks); `run.sh` → ALL GREEN; the existing 16 cases unchanged.
- [ ] Docs updated (client.lua comments + README rows) — no "dropped here"/"never after stop" claims remain.
- [ ] Only the 3 files changed (`git status --short`).

## All Needed Context

### Context Completeness Check

_Pass._ The defect is located to exact lines; the law is quoted from the architecture note + the Pi
contract; the daemon's compliance is cited; every edit site is reproduced with its current code and the
intended replacement; the test harness idioms (`build()`, `jenc`, `kinds`, `write_probe`, fake timers,
manual scheduler flush) are identified with the one harness addition (deferred connect) specified; the docs
surfaces are listed with line numbers; and the gate command is verified green at baseline.

### Documentation & References

```yaml
# MUST READ — the law + exact Lua regions + the async-connect resolution + the test matrix + docs surfaces
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T1S2/research/lua_stop_drain.md
  why: "§1 the bug at exact lines (:394-407, :336) + the README self-contradiction. §2 THE LAW (6 rules).
        §3 THE LUA-SPECIFIC RESOLUTION: the async connect (_on_connected writes editor-start) requires
        the parked-intent + no-stale-re-arm + starting-accepted-once design. §4 the 11-case test matrix
        (17-27) incl. the deferred-connect fake. §5 docs surfaces w/ line numbers. §6 scope + gate."
  section: "ALL load-bearing — §2/§3 are the spec; §4 is the test plan."

# MUST READ — the architecture note (the authoritative fix design)
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/adapters.md
  why: "§BUG-002 'preserve verified sink during Stop' — the daemon-admits/client-continues rule, the
        cancel/lost-before-wire rule (even while finishing, one escalation), the startup-race rules, the
        pre-start ordering ('never put stop/cancel/lost first, re-arm on stale connect'), and 'preserve
        and test the schedule-before-Cancel/Lost race' (the existing test #9/#11 laws)."
  critical: "Follow it verbatim. Do NOT add a client-side counter for queued offers."

# MUST READ — the file being edited (verbatim anchors in the research note §1/§3 + Blueprint below)
- file: integrations/neovim/lua/voice_typing/client.lua
  why: "Client.new fields :92-112 (add the 4 new fields); start() :138-170 (reset the fields); stop()/
        cancel()/lost() :172-187 (JSDoc); ack() :192-207 (UNCHANGED — already rejects when
        _delivery_disabled); _dispatch_event starting :318-324, listening :325-343, final :348-371
        (comment only); _send_stop_cmd :394-407 (THE fix); _disable_delivery :411-415;
        _on_connected :447-470 (no stale re-arm + drain the parked intent)."
  critical: "Keep the public surface + scheduler API unchanged. ack() must keep rejecting when
             _delivery_disabled (cancel/lost) — Stop no longer sets that flag. Do not touch the v1 codecs,
             ACK_DEADLINE_S/START_CAP_S/LEASE_S/PING_INTERVAL_S, ping/lease arming, or the terminal paths."

# MUST READ — the test harness to extend (idioms to mirror exactly)
- file: integrations/neovim/tests/client_fake_test.lua
  why: "fake_timers (:12-36: set_timer/fire/armed), fake_scheduler (:40-54: schedule/flush/pending),
        fake_transport (:59-99: writes[].line, write_probe, feed/feed_eof/feed_error; connect() is
        SYNCHRONOUS), build() (:103-165: client + fakes + recorded.events + start_ok/feed helpers),
        jenc/kinds (:167-180), cases 1-16 (:184-470) — esp. #9 (write_probe ordering), #8 (final after
        cancel/lost), #11 (generation guard), #5 (ack timeout). Append cases 17-27 in the same style."
  critical: "The fake transport's connect() calls on_connected INLINE. Add a `defer_connect` option
             (connect() stores handlers; `t:finish_connect()` fires on_connected) for the pre-start cases.
             Flush the scheduler before asserting callbacks. Do NOT modify cases 1-16."

# MUST READ — the parallel Pi contract (mirror its semantics; do NOT edit its files)
- file: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T1S1/PRP.md
  why: "The Pi fix: _sendStopCmd split, _startFrameWritten/_pendingStopCmd/_escalated, the listening
        guard, the pre-start ordering, the guards. The Lua port reproduces the same law with the async-
        connect adaptation (research §3)."
  critical: "Zero file overlap: S1 edits integrations/pi/*; this task edits integrations/neovim/* only."

# MUST READ — the docs file (Mode A anchors)
- file: integrations/neovim/README.md
  why: ":33-36 state machine paragraph; :55 on_offer row ('never after stop/cancel/lost'); :56 on_finishing
        row; :72 stop row ('graceful drain (editor stays the sink)'); :73 cancel/lost row; :76-84 Timers
        table (ACK deadline row)."
  critical: "Match the README voice (terse table rows). NO changelog voice. Reproduce — em-dashes exactly."

# CONTEXT — the gate runner (READ-ONLY)
- file: integrations/neovim/tests/run.sh
  why: "Level 1 loadfile syntax on every module; Level 2 `run.lua` (vectors + the client fake suite, 45 s
        watchdog); Levels 2b-3 (other suites). Inner `timeout` per AGENTS.md; the caller wraps ≥150 s."
  critical: "Run as `timeout 150 sh integrations/neovim/tests/run.sh` (bash-tool timeout ≥ 200). Baseline:
             ALL GREEN (267 assertions)."

# CONTEXT — the daemon side (compliant; do not edit)
- file: voice_typing/daemon.py
  why: "native_stop's DRAINING stage emits `finishing` BEFORE any drain final; idle auto-stop uses the same
        path; native_cancel/native_lost enforce no further delivery. `build_ended_frame` (:319) carries
        reason/recoverable."
  critical: "READ-ONLY. The daemon admits the drain utterance; the client must not second-guess it."
```

### Current Codebase tree (excerpt)

```bash
integrations/neovim/
  lua/voice_typing/client.lua      # <-- EDIT: _send_stop_cmd split, parked intent, starting/listening guards, comments
  tests/client_fake_test.lua       # <-- EDIT: + deferred-connect fake option, + cases 17-27
  README.md                        # <-- EDIT (Mode A): on_offer/on_finishing/stop/cancel/lost rows, Timers, state machine
voice_typing/daemon.py             # READ-ONLY (compliant)
integrations/pi/*                  # NOT this task (S1)
```

### Desired Codebase tree

```bash
integrations/neovim/lua/voice_typing/client.lua      # MODIFIED
integrations/neovim/tests/client_fake_test.lua       # MODIFIED
integrations/neovim/README.md                        # MODIFIED
# NOTHING ELSE.
```

### Known Gotchas

```python
# CRITICAL #1 — STOP MUST NOT CALL _disable_delivery(). That helper clears the ACK slot AND nulls the
#   outstanding offer; calling it on Stop is THE bug. Stop only sets _state="finishing" and writes the
#   frame. ack(seq) keeps returning true for the outstanding seq; the ack timer keeps running (the
#   daemon's drain end arrives before ACK_DEADLINE_S on a healthy path).

# CRITICAL #2 — CANCEL/LOST STILL INVALIDATE, EVEN WHILE FINISHING (and even while CONNECTING). The
#   current early-return `if self._terminal or self._state == "finishing" then return end` is right for
#   stop (idempotent) but WRONG for cancel/lost: a user who Stops then Cancels MUST get the synchronous
#   invalidation + exactly ONE escalation frame. Split the guard by cmd. A cancel/lost issued while
#   `connecting` (before the start frame) must set _delivery_disabled IMMEDIATELY (synchronously — nothing
#   may ever be delivered from that instant) and park the frame until editor-start is written.

# CRITICAL #3 — A RACING `starting`/`listening` MUST NOT RE-ENGAGE A FINISHING CLIENT. `starting` is the
#   legitimate handshake confirmation: accept it from `finishing` AT MOST ONCE and only if the start
#   frame was written (track `_starting_accepted`); a second `starting` is a loss (as today for other
#   states). `listening` from `finishing`: keep the acceptance, clear start_cap unconditionally, but
#   engage Listening ONLY when `not _delivery_disabled and _state ~= "finishing"`.

# CRITICAL #4 — NEVER A NON-START FIRST FRAME; NEVER RE-ARM ON A STALE CONNECT. Lua's editor-start is
#   written in `_on_connected` (async). A stop-family call while `connecting` must be PARKED
#   (`_pending_stop_cmd`), with cancel/lost ALSO setting `_delivery_disabled` synchronously. In
#   `_on_connected`'s write callback: set `_start_frame_written=true`; if the client is already
#   `finishing` do NOT arm ping/lease/start_cap (adapters.md: "never … re-arm on stale connect"); then
#   drain the parked intent in order. Only a non-finishing client arms the timers as today.

# CRITICAL #5 — AT MOST ONE TERMINAL ESCALATION. cancel/lost while finishing writes once; a repeat (or
#   lost-after-cancel) writes nothing. Track with `_escalated` (set on the first cancel/lost issued while
#   finishing); reset in start(). Delivery never reopens (_delivery_disabled stays true once set; only
#   start() resets it).

# CRITICAL #6 — THE DAEMON ADMITS; THE CLIENT NEVER COUNTS. No "queued offers" counter, no deadline
#   guessing. The existing next-seq + one-outstanding checks are the only gates (adapters.md).

# CRITICAL #7 — PRESERVE THE SCHEDULE-BEFORE-CANCEL RACE LAW. The on_offer closure rechecks
#   `_delivery_disabled` at execution (:365). Keep it; add a test that schedules an offer (no flush),
#   cancels, then flushes → no on_offer (the generation guard does NOT catch this — cancel is not a
#   terminal transition — so the runtime recheck is the only guard).

# GOTCHA #8 — THE FAKE TRANSPORT CONNECTS SYNCHRONOUSLY. `t:connect()` calls `handlers.on_connected()`
#   inline, so `start_ok()` already reaches `starting` with editor-start written. The pre-start cases
#   (connecting state) need a `defer_connect = true` option: connect() stores handlers only;
#   `t:finish_connect()` calls on_connected. Add it to the fake; default false (cases 1-16 unchanged).

# GOTCHA #9 — TIMERS AFTER STOP ARE UNCHANGED. Stop keeps ping/lease running (the daemon still expects
#   pings during the drain); firing the lease timer after Stop is still a loss. Only the ack slot
#   matters for the drain. Don't "helpfully" clear ping/lease on Stop.

# GOTCHA #10 — GATE COMMAND. `timeout 150 sh integrations/neovim/tests/run.sh` (bash-tool timeout ≥ 200).
#   It runs Levels 1-3 with inner timeouts (AGENTS.md two-timeout rule). No real daemon/mic/model: the
#   suite is hermetic (fake transport/clock/scheduler; the Python fake peer for Level 3). mypy N/A.
```

## Implementation Blueprint

### Data models and structure

No new public types. Four private fields on the client (all reset in `start()` alongside
`_delivery_disabled=false; _finishing_notified=false`):

```lua
_start_frame_written = false,   -- editor-start write succeeded (first physical frame sent)
_pending_stop_cmd = nil,        -- a stop-family intent parked before the start frame ("stop"|"cancel"|"lost")
_escalated = false,             -- cancel/lost already escalated while finishing (one max)
_starting_accepted = false,     -- the `starting` handshake was consumed (at most once)
```

### Implementation Tasks (ordered)

```yaml
Task 0: PREFLIGHT (no mutation)
  - RUN: grep -n "_send_stop_cmd\|_disable_delivery\|_delivery_disabled\|finishing\|_on_connected" integrations/neovim/lua/voice_typing/client.lua
         sed -n '394,415p' integrations/neovim/lua/voice_typing/client.lua       # the bug
         sed -n '447,470p' integrations/neovim/lua/voice_typing/client.lua       # _on_connected
         timeout 150 sh integrations/neovim/tests/run.sh                        # baseline ALL GREEN (267)
  - EXPECTED: anchors match research §1/§3; baseline green (bash-tool timeout ≥ 200).

Task 1: EDIT client.lua — fields + start() resets
  - In Client.new's setmetatable table (after `_finishing_notified = false,`): add the 4 fields.
  - In start() (after `self._finishing_notified = false`): reset all 4.

Task 2: EDIT client.lua — _send_stop_cmd split (THE fix) — see "Task 2 SOURCE".
Task 3: EDIT client.lua — _on_connected (no stale re-arm + drain the parked intent) — see "Task 3 SOURCE".
Task 4: EDIT client.lua — _dispatch_event starting/listening guards + the final-branch comment — see "Task 4 SOURCE".
Task 5: EDIT client.lua — doc comments (Mode A): the header "SCHEDULED UI CALLBACKS" para + stop()/cancel()/lost()/_send_stop_cmd()/_disable_delivery() — see "Task 5 SOURCE".
Task 6: EDIT tests/client_fake_test.lua — add the defer_connect option to fake_transport + cases 17-27 (see matrix in Documentation & References / research §4). Append BEFORE the final `print("client fake suite OK")`.
Task 7: EDIT README.md (Mode A) — the 6 row/paragraph edits (see Task 7 SOURCE).
Task 8: VALIDATE — run.sh ALL GREEN; grep for stale claims; git status == 3 files.
```

#### Task 2 SOURCE — replace `Client:_send_stop_cmd` (and the comment above it) verbatim

```lua
-- --- stop-family: graceful finishing vs local invalidation (PRD §4.8.1 B/C) ---
--
-- STOP keeps the sink: the daemon drains the in-flight utterance and offers it as a
-- normal next-seq `final`; the outstanding offer and its ACK deadline SURVIVE, valid
-- drain offers keep surfacing (incl. server-initiated `finishing` from idle auto-stop),
-- and the session ends `ended(stopped)` after the verified splice ACKs.
--
-- CANCEL/LOST invalidate LOCALLY FIRST — synchronously, BEFORE any wire write, also while
-- already `finishing` (after a Stop): the outstanding offer + ACK window die at that
-- instant, at most ONE terminal escalation frame is written, and delivery never reopens.
--
-- BEFORE THE START FRAME (the transport connect is async): a stop-family call is PARKED
-- and applied right after editor-start is written — never as the first physical frame
-- (the daemon classifies the owner route by the first frame). cancel/lost parked this way
-- still disable delivery synchronously now.

function Client:_send_stop_cmd(cmd)
  if self._terminal or self._state == "idle" then return end -- nothing reserved / already over
  if not self._start_frame_written then
    -- connecting: nothing on the wire yet — park; cancel/lost invalidate synchronously regardless
    if cmd ~= "stop" then self:_disable_delivery() end
    self._pending_stop_cmd = self._pending_stop_cmd or cmd
    return
  end
  if cmd == "stop" then
    if self._state == "finishing" then return end -- idempotent; offer + ACK slot preserved
    self:_set_state("finishing")
  else
    self:_disable_delivery() -- synchronous invalidation BEFORE the wire (also while finishing)
    if self._state == "finishing" and self._escalated then return end -- one escalation max
    self._escalated = (self._state == "finishing")
    self:_set_state("finishing")
  end
  local line, err = self:_encode_request({ cmd = cmd, id = self._id })
  if not line then
    self:_revoke("encode:stop-cmd") -- cannot happen — fail closed regardless
    return
  end
  self:_write(line, function(werr)
    if werr and not self._terminal then
      self:_revoke(werr)
    end
  end)
end
```

#### Task 3 SOURCE — replace `Client:_on_connected` verbatim

```lua
-- --- start path (from the transport's connect callback) ---

function Client:_on_connected(context_text)
  if self._terminal then return end -- the connect raced a close/terminal — already over
  self:_set_state("starting")
  local line, err = self:_encode_request({
    cmd = "editor-start",
    version = P.PROTOCOL_VERSION,
    id = self._id,
    context = P.truncate_utf8(context_text or "", P.MAX_CONTEXT_BYTES),
  })
  if not line then
    self:_revoke("encode:" .. tostring(err or "invalid"))
    return
  end
  self:_write(line, function(werr)
    if werr then
      if not self._terminal then self:_revoke(werr) end
      return
    end
    if self._terminal then return end -- raced during the write
    self._start_frame_written = true -- the first physical frame is editor-start, always
    -- A stop-family intent parked while connecting is applied NOW, in order, after the
    -- start frame. If it already flipped us to `finishing` (a parked stop/cancel/lost), do
    -- NOT arm ping/lease/start_cap on the stale connect — the daemon owns the end.
    local pending = self._pending_stop_cmd
    self._pending_stop_cmd = nil
    if pending then
      self._state = "starting" -- the parked path re-evaluates from the reserved state
      self:_send_stop_cmd(pending)
    end
    if self._state == "finishing" and self._delivery_disabled then return end -- cancel/lost won
    self:_arm_ping()
    self:_arm_lease()
    self:_arm_start_cap()
  end)
end
```

> **Why `self._state = "starting"` before the drain:** a parked cancel/lost ran `_disable_delivery()`
> but did NOT change state (the early return precedes `_set_state`), so the state is still `starting`
> here. A parked `stop` likewise parked without a state change. Resetting to `starting` is a no-op in
> every case and makes the intent's own state logic run exactly as if it had arrived now. For a parked
> **stop** the timers ARE armed (Stop keeps the session alive; the daemon expects pings through the drain).
> For parked cancel/lost the `_delivery_disabled` check skips the arming (nothing further is delivered).

#### Task 4 SOURCE — `_dispatch_event` `starting` / `listening` branches (replace those two blocks)

```lua
  if name == "starting" then
    -- The legitimate handshake confirmation. From `finishing` it is accepted AT MOST ONCE
    -- and only when OUR start frame was written (a Stop raced the daemon's start); a second
    -- `starting` in any state is a protocol breach. No callback surface either way.
    if self._state == "starting" then
      if self._starting_accepted then
        self:_revoke("event:starting-dup")
        return
      end
      self._starting_accepted = true
      return
    elseif self._state == "finishing" and self._start_frame_written and not self._starting_accepted then
      self._starting_accepted = true
      return
    end
    self:_revoke("event:starting-in-" .. self._state)
    return
  elseif name == "listening" then
    -- ALSO valid from finishing: the daemon's arm can commit BEFORE it reads our stop cmd —
    -- the event races the drain. The 30 s Start budget is spent either way (start_cap
    -- cleared), but a Stop'd client must NOT switch back to Listening or fire on_listening;
    -- delivery stays enabled so the drain offer still surfaces.
    if self._state ~= "starting" and self._state ~= "finishing" then
      self:_revoke("event:listening-in-" .. self._state)
      return
    end
    self:_clear_slot("start_cap")
    if not self._delivery_disabled and self._state ~= "finishing" then
      self:_set_state("listening")
      local cb = self.cbs.on_listening
      if cb then
        self:_dispatch(function()
          cb(ev.context_seeded, ev.context_reason)
        end)
      end
    end
    return
```

Also in the `final` branch change ONLY the comment: `if self._delivery_disabled then return end -- cancel/lost won: drop silently (no on_offer, ever; Stop still delivers the drain offer)`.

#### Task 5 SOURCE — client.lua public comments (Mode A)

- Header para (after "THE FAILURE LAW"): add
  "STOP VS CANCEL/LOST (PRD §4.8.1 B/C): stop is graceful finishing — the outstanding offer + ACK
  deadline survive and the daemon's drain offer surfaces like any next-seq final; cancel/lost revoke
  local delivery synchronously before the wire (also while finishing), escalate once, and never reopen.
  A stop-family call before the start frame is parked and applied right after editor-start."
- `stop()` comment → "Graceful stop: the daemon drains the in-flight utterance and offers it (the editor
  stays the sink); the outstanding offer keeps its ACK window; ends with `ended(stopped)` after the
  verified splice ACKs."
- `cancel()`/`lost()` comments → append "Also while finishing (after a stop): at most one escalation
  frame; never reopens delivery."
- `_disable_delivery()` comment: "cancel/lost only — never called by stop()".

#### Task 7 SOURCE — README.md (Mode A) edits

| Anchor (oldText) | newText |
|---|---|
| ``Never fired twice without an ack; never after stop/cancel/lost.`` | ``Never fired twice without an ack; never after cancel/lost/terminal — **Stop still delivers the drain offer.**`` |
| ``\| `on_finishing()` \| the daemon entered the drain (stop accepted) \| ordered before any drain finals. \|`` | ``\| `on_finishing()` \| the daemon entered the drain (stop accepted, or server-initiated idle auto-stop) \| ordered before any drain finals; fires once. \|`` |
| ``\| `client:stop()` \| graceful drain (editor stays the sink). \|`` | ``\| `client:stop()` \| **graceful finishing** — keeps the outstanding offer + its ACK deadline; valid next-seq drain offers keep surfacing while the target is valid (the editor stays the sink); the daemon drains and ends (`ended{stopped}`). Idempotent; no frame when idle/ended. \|`` |
| ``\| `client:cancel()` / `client:lost()` \| disable local delivery FIRST (outstanding offer dead from that instant; late finals never surface), THEN write the command. \|`` | ``\| `client:cancel()` / `client:lost()` \| disable local delivery FIRST (outstanding offer dead from that instant; late finals never surface), THEN write the command — also while already finishing (after a stop): at most ONE escalation frame; never reversed. A stop-family call before the start frame is parked until `editor-start` is written. \|`` |
| ``\| ACK deadline \| loss 5 s from the offer (the verified-edit hook did not fire) \| sticky loss \|`` | ``\| ACK deadline \| loss 5 s from the offer (the verified-edit hook did not fire); survives `stop`, cleared by `cancel`/`lost` \| sticky loss \|`` |
| The state-machine paragraph ``— **one session per client lifetime** (a second `start()` is ignored and returns false).`` | append a sentence: `` `stop` is graceful (the drain offer still surfaces); `cancel`/`lost` revoke delivery instantly and irreversibly.`` |

### Implementation Patterns & Key Details

```lua
-- THE split (Critical #1/#2/#5) + the pre-start park (Critical #4):
if not self._start_frame_written then
  if cmd ~= "stop" then self:_disable_delivery() end      -- cancel/lost invalidate NOW, wire later
  self._pending_stop_cmd = self._pending_stop_cmd or cmd  -- first intent wins
  return
end
if cmd == "stop" then
  if self._state == "finishing" then return end           -- idempotent; offer + ACK slot preserved
  self:_set_state("finishing")
else
  self:_disable_delivery()                                -- sync invalidation BEFORE wire
  if self._state == "finishing" and self._escalated then return end
  self._escalated = (self._state == "finishing")
  self:_set_state("finishing")
end

-- Racing listening must not re-engage (Critical #3):
if not self._delivery_disabled and self._state ~= "finishing" then self:_set_state("listening"); ... end
```

### Test matrix (append to `client_fake_test.lua` as cases 17-27; reuse `build`/`jenc`/`kinds`; flush before asserting)

| # | Setup | Key assertions |
|---|---|---|
| 17 stop keeps outstanding + ack | listening → final 1 → `stop()` | `_outstanding==1`, `timers.armed(ack)`, write_probe at the stop write shows `disabled==false`; `ack(1)==true` → ONE `applied`; state finishing |
| 18 drain final after stop | 17 → feed finishing → feed final 2 → ack(2) | offer(seq 2) fired; `ack(2)==true`; ONE applied for seq 2 |
| 19 server-initiated finishing | listening → feed finishing → feed final 1 → ack → feed ended(stopped,false) | on_finishing ONCE; offer; ack true; on_ended(reason stopped, recoverable false) once; NO loss |
| 20 cancel while finishing | listening → final 1 → stop → cancel → cancel | probe at the cancel write: disabled true, outstanding nil; `ack(1)==false`; second cancel → 0 new writes; feed final 2 → no offer |
| 21 lost while finishing | stop → lost → cancel | ONE lost frame; the cancel writes nothing |
| 22 stop while starting | start → feed starting → stop → feed starting → (loss) ; env2: start → stop → feed starting → feed listening | env1: second `starting` → lost `event:starting-dup`; env2: `starting` accepted (no loss), `listening` → start_cap cleared, state finishing, NO on_listening |
| 23 stop before start frame | `build(nil, {defer_connect=true})` → start → stop → (0 stop writes; editor-start not yet) → finish_connect | writes[1] editor-start, writes[2] stop; ping/lease/start_cap ARMED (stop keeps the session) |
| 24 cancel before start frame | defer → start → cancel → finish_connect | `_delivery_disabled` true immediately; after connect: writes[2] cancel; ping/lease/start_cap NOT armed; feed final → no offer |
| 25 idle/terminal guards | idle → stop → (0 writes) ; after ended → stop/cancel/lost → (0 writes); stop twice → 1 frame | state stays idle / ended; write counts exact |
| 26 timer reentrancy | after stop: fire lease → loss (unchanged); fire ping → ping written ; after cancel: the old ack handle fire is inert | Stop keeps timers; cancel's cleared ack handle is dead |
| 27 non-resumption + schedule-before-cancel | listening → final 1 (NO flush) → cancel → flush → no offer ; after cancel feed finishing/final → nothing ; acked offer then duplicate final same seq → lost `final:seq` | the runtime `_delivery_disabled` recheck drops the queued closure; next-seq law unchanged |

Also extend `fake_transport` with `defer_connect = false` (when true, `connect()` stores handlers and
returns; add `t:finish_connect()` → `handlers.on_connected()`), and let `build(callbacks, opts)` pass
`opts.defer_connect` to the fake. Cases 1-16 untouched.

### Integration Points

```yaml
LUA CLIENT (integrations/neovim/lua/voice_typing/client.lua):
  - semantics: "stop = graceful finishing (offer/ACK retained); cancel/lost = local invalidation before wire"
  - new private fields: "_start_frame_written, _pending_stop_cmd, _escalated, _starting_accepted"
  - public surface: "UNCHANGED (stop/cancel/lost/ack + callbacks); scheduler API unchanged"
DAEMON (voice_typing/daemon.py): UNCHANGED — native_stop's DRAINING stage + finishing-before-final ordering already comply
CONSUMERS:
  - P1.M3.T2.S1 (controller): "calls stop/cancel/lost/ack — signatures unchanged, corrected Stop semantics"
  - P1.M3.T2.S2 (commands/plugs): "the :VoiceTyping stop route now drains-and-applies"
  - splice.apply (unchanged): "keeps calling ack(seq) after a verified edit — now also for the drain offer"
DOCS: client.lua comments, README rows (on_offer/on_finishing/stop/cancel+lost/Timers/state machine)
```

## Validation Loop

> The gate is the repo's own Lua runner (headless nvim, inner timeouts). FULL PATHS. No daemon/mic/model.

### Level 1: Syntax (loadfile on every module — run.sh Level 1 does this)
```bash
cd /home/dustin/projects/voice-typing/integrations/neovim
for f in lua/voice_typing/*.lua; do SYNTAX_FILE="$f" timeout 20 nvim --headless -u NONE -i NONE -n \
  -c 'lua assert(loadfile(os.getenv("SYNTAX_FILE")))' -c 'qa!' >/dev/null 2>&1 && echo "OK $f" || echo "SYNTAX FAIL $f"; done
# Expected: OK for every module (client.lua included).
```

### Level 2: The fake suite (THE gate)
```bash
cd /home/dustin/projects/voice-typing
timeout 150 sh integrations/neovim/tests/run.sh        # bash-tool timeout ≥ 200
# Expected: "client fake suite OK" + "run.lua: ALL GREEN (N assertions)" with N ≈ 267 + ~90 new;
#   Levels 2b/2c/2d/3 also green. Any FAIL names its case — read it, reconcile against the law.
```

### Level 3: Targeted re-run of the client suite alone (fast iteration)
```bash
cd /home/dustin/projects/voice-typing
timeout 90 nvim --headless -u NONE -i NONE -n -S integrations/neovim/tests/run.lua 2>&1 | tail -3
# Expected: "client fake suite OK" / "ALL GREEN". The run.lua 45 s watchdog bounds a wedged case.
```

### Level 4: Docs + scope guard
```bash
cd /home/dustin/projects/voice-typing
grep -nE "dropped here|never after stop/cancel|never after stop" integrations/neovim/lua/voice_typing/client.lua integrations/neovim/README.md
# Expected: NO matches (the stale Stop-drops-everything claims are gone).
git status --short    # exactly: M client.lua, M tests/client_fake_test.lua, M README.md (integrations/neovim)
# Any change to init.lua/guard.lua/splice.lua/target.lua/toggle.lua/statusline.lua/protocol.lua/transport.lua,
# integrations/pi/*, voice_typing/daemon.py = SCOPE VIOLATION.
```

## Final Validation Checklist

### Technical Validation
- [ ] `timeout 150 sh integrations/neovim/tests/run.sh` → ALL GREEN; cases 1-16 unchanged (still pass); 17-27 added.
- [ ] loadfile syntax OK for every module (run.sh Level 1).
- [ ] No stale claims (`grep` above → none).

### Feature Validation
- [ ] Stop keeps the outstanding offer + ACK; the drain final surfaces; `ack` works; `ended(stopped)` promptly (no 5 s timeout, no loss).
- [ ] Cancel/Lost (incl. after Stop, incl. before the start frame) invalidate before the wire, escalate once, never reopen.
- [ ] Startup races: `starting` accepted once from finishing; racing `listening` doesn't re-engage; a pre-start intent is serialized after editor-start (never first) with no stale re-arm.
- [ ] Idle/ended/repeat guards hold; the schedule-before-Cancel race still drops the queued offer.

### Code Quality Validation
- [ ] No client-side offer counting; existing next-seq/one-outstanding gates unchanged.
- [ ] v1 codecs, timer values, ping/lease arming, terminal/revoke/reject paths, `_dispatch` generation guard untouched.
- [ ] Public surface + scheduler API unchanged; only the 3 files changed.

### Documentation & Deployment
- [ ] client.lua comments + README reflect the Stop-vs-Cancel/Lost law (no "never after stop" / "dropped here").
- [ ] No new env vars; the suite stays hermetic.

## Anti-Patterns to Avoid

- ❌ Don't call `_disable_delivery()` from `stop()` — it clears the ACK slot and kills the drain offer (THE bug) (Critical #1).
- ❌ Don't early-return cancel/lost on `finishing` — they must invalidate + escalate once even after a Stop (Critical #2/#5).
- ❌ Don't let a racing `starting`/`listening` flip a finishing client back to Listening / accept `starting` twice (Critical #3).
- ❌ Don't write stop/cancel/lost before the editor-start frame, and don't arm ping/lease/start_cap from a stale connect on a finishing client (Critical #4).
- ❌ Don't add a queued-offer counter or new deadline logic — the daemon admits (Critical #6).
- ❌ Don't remove the on_offer closure's `_delivery_disabled` recheck — it is the only guard for the schedule-before-Cancel race (Critical #7).
- ❌ Don't clear ping/lease on Stop — the daemon expects pings through the drain (Gotcha #9).
- ❌ Don't modify test cases 1-16 or the fake transport's default (synchronous) connect (Gotcha #8).
- ❌ Don't edit `init.lua`/`guard.lua`/`splice.lua`/`target.lua`/`toggle.lua`/`statusline.lua`/`protocol.lua`/`transport.lua` (P1.M3.T2.*), the Pi files (S1), or `daemon.py` (compliant) — out of scope.
- ❌ Don't run the daemon/mic/model or leave nvim unbounded — `run.sh` has inner timeouts; wrap the outer call too (Gotcha #10).

---

**Confidence Score: 9/10** — the defect, its exact lines, the law, the Pi contract and the daemon's
compliance are pinned; the one Lua-specific wrinkle (async connect → parked intent + no stale re-arm) is
resolved explicitly in Task 3 SOURCE with the state reasoning documented; the fix is local to one method
plus `_on_connected`, two guard branches and four fields with the public surface unchanged; the 11-case
matrix makes the behavior un-losable and the gate is verified green at baseline. The −1 reserves the
parked-intent state handling in `_on_connected` (the `self._state = "starting"` reset before draining —
correct by the early-return analysis in the research note, but the one spot a subtle ordering mistake
could hide) — mitigated by cases 23/24 asserting the exact write order and the armed/not-armed timers.

-- lua/voice_typing/client.lua — NativeSessionClient: the fail-closed v1 state machine
-- (PRD §4.8.1 B/C; mirrors integrations/pi/native-client.ts semantics 1:1).
--
-- States: idle → connecting → starting → listening → finishing → terminal
-- (ended | lost | failed). ONE session per client lifetime (a second start() is ignored).
--
-- THE FAILURE LAW (PRD §4.8.1 B/C): on any malformed/unexpected frame, late EOF, lease/
-- start-cap/ACK timeout, or write ambiguity the client revokes LOCALLY FIRST (timers
-- cleared, delivery disabled, transport closed — synchronously) and ends with exactly
-- ONE visible on_loss. NO fallback of any kind — a loss is final: the session is never
-- re-established and nothing is ever re-sent.
--
-- STOP VS CANCEL/LOST (PRD §4.8.1 B/C): stop is graceful finishing — the outstanding
-- offer + ACK deadline survive and the daemon's drain offer surfaces like any next-seq
-- final; cancel/lost revoke local delivery synchronously before the wire (also while
-- finishing), escalate once, and never reopen. A stop-family call before the start
-- frame is parked and applied right after editor-start.
--
-- SCHEDULED UI CALLBACKS (PRD §D): every callback dispatch goes through vim.schedule
-- with a captured local generation that is RECHECKED at execution — "a transport close
-- or abnormal terminal event invalidates any not-yet-executed UI callback". Terminal
-- transitions bump the generation FIRST (dropping every queued closure), then dispatch
-- their own one-shot notification under the fresh generation. The on_offer dispatch
-- additionally rechecks delivery-disabled at execution, so a cancel() that lands after
-- the schedule but before the flush also drops it (belt and braces over the generation).
--
-- Strict UTF-8 decoding happens HERE (the bytes-only splitter defers to this layer);
-- a decode failure is a loss. Timers + transport are INJECTED (fake clock + fake
-- transport in tests; never real sleeps, never a real daemon).
local uv = vim.uv or vim.loop
local P = require("voice_typing.protocol")

local function default_timer_api()
  local function clock()
    return uv.hrtime() / 1e9 -- monotonic seconds
  end
  local function set_timer(ms, fn)
    local t = uv.new_timer()
    t:start(ms, 0, function()
      fn()
    end)
    return t
  end
  local function clear_timer(handle)
    if not handle then return end
    pcall(function()
      handle:stop()
    end)
    pcall(function()
      handle:close()
    end)
  end
  return clock, set_timer, clear_timer
end

-- A fresh canonical UUIDv4 session id — generated BEFORE connecting (the daemon rejects
-- a retained/active id with duplicate_id). Seeded from uv.hrtime + pid (the PRD's
-- "math.random seeded from uv.hrtime()+pid"); version nibble forced to 4, variant to
-- 8/9/a/b, 8-4-4-4-12 lowercase — exactly what protocol.is_uuid_v4 validates.
local HEX = { "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "a", "b", "c", "d", "e", "f" }
local VARIANT = { "8", "9", "a", "b" }
local _seeded = false
local _counter = 0

local function make_session_id()
  if not _seeded then
    _seeded = true
    math.randomseed(math.floor(uv.hrtime() % 1000000007) + uv.os_getpid() * 7919)
  end
  _counter = _counter + 1
  local function hex(nchars)
    local out = {}
    for _ = 1, nchars do
      out[#out + 1] = HEX[math.random(16)]
    end
    return table.concat(out)
  end
  local id = hex(8)
    .. "-" .. hex(4)
    .. "-4" .. hex(3)
    .. "-" .. VARIANT[math.random(4)] .. hex(3)
    .. "-" .. hex(12)
  -- belt and braces: the generator must satisfy its own validator
  assert(P.is_uuid_v4(id), "make_session_id produced a non-canonical id: " .. id)
  return id
end

local Client = {}
Client.__index = Client

function Client.new(deps)
  deps = deps or {}
  assert(deps.transport_factory, "client: transport_factory is required")
  assert(deps.path, "client: path is required")
  local self = setmetatable({
    _transport_factory = deps.transport_factory,
    _path = deps.path,
    _vocabulary_profile = deps.vocabulary_profile, -- P1.M4.T5.S1: rides the start frame ONLY when set
    _clock = deps.clock,
    _set_timer = deps.set_timer,
    _clear_timer = deps.clear_timer,
    _schedule = deps.schedule or vim.schedule,
    cbs = deps.callbacks or {},
    _transport = nil,
    _state = "idle",
    _terminal = false,
    _id = "",
    _gen = 0, -- bumped on EVERY terminal transition; stale scheduled closures die here
    _next_seq = 1,
    _outstanding = nil, -- the ONE outstanding offer's seq (nil = none)
    _delivery_disabled = false,
    _finishing_notified = false,
    _start_frame_written = false, -- editor-start write succeeded (first physical frame sent)
    _pending_stop_cmd = nil, -- a stop-family intent parked before the start frame ("stop"|"cancel"|"lost")
    _escalated = false, -- cancel/lost already escalated while finishing (one max)
    _starting_accepted = false, -- the `starting` handshake was consumed (at most once)
    _timers = { ping = nil, lease = nil, start_cap = nil, ack = nil },
  }, Client)
  if not self._set_timer or not self._clear_timer then
    local clock, set_timer, clear_timer = default_timer_api()
    self._clock = self._clock or clock
    self._set_timer = self._set_timer or set_timer
    self._clear_timer = self._clear_timer or clear_timer
  end
  return self
end

function Client:state()
  return self._state
end

function Client:id()
  return self._id
end

-- Reserve the native session: connect (id generated FIRST), write the v1 editor-start
-- (context clamped to MAX_CONTEXT_BYTES code-point-safely), arm ping/lease/start-cap
-- once the write lands. Returns false (and does nothing) unless idle. NEVER raises:
-- every failure flows through on_loss / on_error (fail closed). A configured
-- vocabulary_profile rides the frame (P1.M4.T5.S1); a default frame stays byte-identical.
function Client:start(context_text)
  if self._terminal or self._state ~= "idle" then
    return false -- one session per client lifetime
  end
  self._id = make_session_id() -- BEFORE connecting (duplicate_id otherwise)
  self:_set_state("connecting")
  self._next_seq = 1
  self._outstanding = nil
  self._delivery_disabled = false
  self._finishing_notified = false
  self._start_frame_written = false
  self._pending_stop_cmd = nil
  self._escalated = false
  self._starting_accepted = false
  self._transport = self._transport_factory()
  local handlers = {
    on_connected = function()
      self:_on_connected(context_text)
    end,
    on_frame = function(frame)
      self:_on_frame(frame)
    end,
    on_eof = function()
      -- the daemon EOFs after `ended` (terminal already set — skipped); ANY other close
      -- is a loss (EOF mid-start, mid-listen, daemon death — never re-established).
      if not self._terminal then self:_revoke("eof") end
    end,
    on_error = function(reason)
      -- "connect-timeout" | "frame-too-large" | "connect:<err>" — a protocol breach
      -- or a dead transport is a loss, never resync-and-hope, never a second attempt.
      if not self._terminal then self:_revoke(reason) end
    end,
  }
  self._transport:connect(self._path, handlers)
  return true
end

-- Graceful stop: the daemon drains the in-flight utterance and offers it (the editor
-- stays the sink); the outstanding offer keeps its ACK window; ends with `ended(stopped)`
-- after the verified splice ACKs.
function Client:stop()
  self:_send_stop_cmd("stop")
end

-- Cancel: disable local delivery FIRST — synchronously clearing the outstanding offer
-- (ack() for it is dead from this instant) — then write `cancel`. Late finals drop.
-- Also while finishing (after a stop): at most one escalation frame; never reopens delivery.
function Client:cancel()
  self:_send_stop_cmd("cancel")
end

-- Target lost (S2 calls this on live-target invalidation): disable delivery locally
-- FIRST, then tell the daemon — a lost target is LOSS, never permission to send text
-- anywhere else. Also while finishing (after a stop): at most one escalation frame;
-- never reopens delivery.
function Client:lost()
  self:_send_stop_cmd("lost")
end

-- THE VERIFIED-EDIT HOOK — callable ONLY by S3 after a verified native edit of THE
-- outstanding offer. Any other seq (or a disabled/terminal session) is rejected with
-- false and NO wire write. Never auto-ACKs; never resends.
function Client:ack(seq)
  if self._terminal or self._delivery_disabled then return false end
  if self._outstanding == nil or seq ~= self._outstanding then return false end
  self:_clear_slot("ack")
  self._outstanding = nil
  local line, err = self:_encode_request({ cmd = "applied", id = self._id, seq = seq })
  if not line then
    return false -- cannot happen for a validated seq — fail closed regardless
  end
  self:_write(line, function(werr)
    if werr and not self._terminal then
      self:_revoke(werr)
    end
  end)
  return true
end

-- Local release (session shutdown). Idempotent; terminal-safe; fires NO callback;
-- bumps the generation so any queued UI closure dies.
function Client:close()
  if not self._terminal then
    self._terminal = true
    self._state = "ended"
    self._gen = self._gen + 1
    self:_clear_all_timers()
    self:_disable_delivery()
  end
  if self._transport then
    pcall(function()
      self._transport:close()
    end)
  end
end

-- --- the generation-guarded scheduler (PRD §D: capture → recheck at execution) ---

function Client:_dispatch(fn)
  local gen = self._gen -- captured NOW (libuv side)
  self._schedule(function()
    if self._gen ~= gen then return end -- stale (a terminal bumped it): inert
    fn() -- runs on the main loop; vim.api is legal inside here
  end)
end

function Client:_set_state(state)
  self._state = state
  local cb = self.cbs.on_state
  if cb then
    self:_dispatch(function()
      cb(state)
    end)
  end
end

-- --- inbound: bytes → (strict UTF-8 + JSON via vim.json.decode) → v1 event ---

function Client:_on_frame(frame)
  if self._terminal then return end
  local ok, obj = pcall(vim.json.decode, frame)
  if not ok then
    -- vim.json.decode is STRICT (verified): invalid UTF-8 bytes and malformed JSON both
    -- fail here — name them apart for the loss reason, both are sticky losses.
    if P.utf8_valid(frame) then
      self:_revoke("malformed_json")
    else
      self:_revoke("invalid_utf8")
    end
    return
  end
  if type(obj) ~= "table" or obj[1] ~= nil then
    self:_revoke("malformed_json")
    return
  end
  -- Event frames take precedence over the generic reply path: the PRD §4.8.1 B table
  -- documents the first frame as {"ok":true,"event":"starting","id":"…"} — an ok-bearing
  -- STARTING event is a legal owner-channel frame (validate_event enforces ok:true when
  -- present), NOT a generic-path reply (which would revoke us as unexpected:ok-reply).
  if obj["ok"] ~= nil and not (type(obj["event"]) == "string" and P.EVENT_NAMES[obj["event"]]) then
    self:_on_reply(obj)
    return
  end
  local vok, ev_or_code = P.validate_event(obj)
  if not vok then
    self:_revoke("protocol:" .. tostring(ev_or_code))
    return
  end
  self:_dispatch_event(ev_or_code)
end

-- Owner-channel replies: the daemon speaks EVENTS once editor-start is accepted — an
-- {"ok":...} frame is either a REJECT of our start (busy / duplicate_id / old daemon's
-- `unknown command`) or an unexpected generic-path reply (a protocol breach).
function Client:_on_reply(reply)
  if self._terminal then return end
  if reply["ok"] == true then
    self:_revoke("unexpected:ok-reply") -- never the generic request/reply loop here
    return
  end
  local err = type(reply["error"]) == "string" and reply["error"] or ""
  if err == "busy" or err == "duplicate_id" then
    self:_reject_setup(err) -- reported as-is — never queued, never retried
    return
  end
  if err:find("^unknown command") then
    self:_reject_setup("unsupported") -- an OLD daemon without native v1 — setup error,
    -- never a second attempt (no fallback law)
    return
  end
  self:_revoke("reject:" .. (err ~= "" and err or "error"))
end

-- --- the v1 event state machine (guards mirror native-client.ts verbatim) ---

function Client:_dispatch_event(ev)
  if self._terminal then return end
  if ev.id ~= self._id then
    self:_revoke("event:id-mismatch") -- a foreign session's frame on OUR channel
    return
  end
  local name = ev.event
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
  elseif name == "pong" then
    if self._state ~= "starting" and self._state ~= "listening" and self._state ~= "finishing" then
      self:_revoke("event:pong-in-" .. self._state)
      return
    end
    self:_arm_lease() -- the lease renews from the LAST VALID pong (§4.8.1 B)
    return
  elseif name == "partial" then
    -- Streaming preview (2026-11-30): the in-flight hypothesis, DISPLAY-ONLY — never text
    -- to apply, no seq, no ACK. Same state law as `final`; "" means nothing is in flight.
    if self._delivery_disabled then return end
    if self._state ~= "listening" and self._state ~= "finishing" then
      self:_revoke("event:partial-in-" .. self._state)
      return
    end
    local pcb = self.cbs.on_partial
    if pcb then
      self:_dispatch(function()
        if self._delivery_disabled then return end
        pcb(ev.text)
      end)
    end
    return
  elseif name == "final" then
    if self._delivery_disabled then return end -- cancel/lost won: drop silently (no on_offer, ever; Stop still delivers the drain offer)
    if self._state ~= "listening" and self._state ~= "finishing" then
      self:_revoke("final:" .. self._state)
      return
    end
    if self._outstanding ~= nil then
      self:_revoke("final:overlap") -- exactly ONE outstanding offer — ever
      return
    end
    if ev.seq ~= self._next_seq then
      self:_revoke("final:seq") -- next-expected only: no duplicate, skip, stale — never retry
      return
    end
    self._outstanding = ev.seq
    self._next_seq = ev.seq + 1
    self:_set_slot("ack", P.ACK_DEADLINE_S * 1000, function()
      self:_revoke("ack:timeout") -- the verified-edit hook was not called in time
    end)
    local cb = self.cbs.on_offer
    if cb then
      self:_dispatch(function()
        if self._delivery_disabled then return end -- cancel/lost landed after schedule
        cb({ seq = ev.seq, text = ev.text })
      end)
    end
    return
  elseif name == "finishing" then
    if self._state ~= "starting" and self._state ~= "listening" and self._state ~= "finishing" then
      self:_revoke("event:finishing-in-" .. self._state)
      return
    end
    self:_set_state("finishing")
    if not self._finishing_notified then
      self._finishing_notified = true
      local cb = self.cbs.on_finishing
      if cb then
        self:_dispatch(function()
          cb()
        end)
      end
    end
    return
  elseif name == "ended" then
    -- The daemon's clean terminal (LAST event; EOF follows). Exactly-once.
    self:_terminal_transition("ended")
    self:_dispatch(function()
      local scb = self.cbs.on_state
      if scb then scb("ended") end
      local ecb = self.cbs.on_ended
      if ecb then ecb(ev.reason, ev.recoverable) end
    end)
    return
  end
end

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

-- Kill local delivery NOW (cancel/lost only — never called by stop()): no on_offer
-- fires after this, and the outstanding offer's ACK window is closed (a racing ack()
-- gets false — the edit must not be trusted).
function Client:_disable_delivery()
  self._delivery_disabled = true
  self:_clear_slot("ack")
  self._outstanding = nil
end

-- --- terminals (idempotent under racing Stop/loss/exit/EOF — first wins, exactly once) ---

-- Shared terminal body: bumps the generation FIRST (invalidating every queued UI
-- closure), then tears timers/delivery/transport down synchronously.
function Client:_terminal_transition(state)
  if self._terminal then return end
  self._terminal = true
  self._state = state
  self._gen = self._gen + 1
  self:_clear_all_timers()
  self:_disable_delivery()
  if self._transport then
    pcall(function()
      self._transport:close() -- revoke LOCALLY FIRST — then the loss becomes visible
    end)
  end
end

function Client:_revoke(reason)
  if self._terminal then return end
  self:_terminal_transition("lost")
  -- dispatch under the FRESH generation: this fires exactly once; every closure queued
  -- before the transition was dropped by the bump above.
  self:_dispatch(function()
    local scb = self.cbs.on_state
    if scb then scb("lost") end
    local cb = self.cbs.on_loss
    if cb then cb(reason) end
  end)
end

function Client:_reject_setup(code)
  if self._terminal then return end
  self:_terminal_transition("failed")
  self:_dispatch(function()
    local scb = self.cbs.on_state
    if scb then scb("failed") end
    local cb = self.cbs.on_error
    if cb then cb(code) end
  end)
end

-- --- start path (from the transport's connect callback) ---

function Client:_on_connected(context_text)
  if self._terminal then return end -- the connect raced a close/terminal — already over
  self:_set_state("starting")
  local frame = {
    cmd = "editor-start",
    version = P.PROTOCOL_VERSION,
    id = self._id,
    context = P.truncate_utf8(context_text or "", P.MAX_CONTEXT_BYTES),
  }
  -- P1.M4.T5.S1: the adapter's explicit vocabulary profile rides the start frame ONLY when
  -- configured — a default frame stays byte-identical (an older daemon rejects unknown keys).
  if type(self._vocabulary_profile) == "string" and self._vocabulary_profile ~= "" then
    frame.vocabulary_profile = self._vocabulary_profile
  end
  local line, err = self:_encode_request(frame)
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

-- --- request encoding (validate → encode; a failure here is a named local loss) ---

function Client:_encode_request(obj)
  local ok, checked = P.validate_request(obj)
  if not ok then
    return nil, checked
  end
  local line, enc_err = P.encode_line(checked)
  if not line then
    return nil, enc_err
  end
  return line
end

-- --- bounded write (the transport owns the WRITE_CAP_S watchdog) ---

function Client:_write(line, cb)
  if self._terminal then
    if cb then cb("closed") end
    return
  end
  self._transport:write(line, cb)
end

-- --- timers (ALL via the injected clock; ping never survives local invalidation) ---

function Client:_arm_ping()
  self:_set_slot("ping", P.PING_INTERVAL_S * 1000, function()
    self._timers.ping = nil
    if self._terminal then return end
    local line, err = self:_encode_request({ cmd = "ping", id = self._id })
    if not line then
      self:_revoke("encode:ping")
      return
    end
    self:_write(line, function(werr)
      if werr then
        if not self._terminal then self:_revoke(werr) end
        return
      end
      if not self._terminal then self:_arm_ping() end -- every 2 s while reserved
    end)
  end)
end

function Client:_arm_lease()
  self:_set_slot("lease", P.LEASE_S * 1000, function()
    self._timers.lease = nil
    self:_revoke("lease:timeout") -- 6 s without a VALID pong
  end)
end

function Client:_arm_start_cap()
  self:_set_slot("start_cap", P.START_CAP_S * 1000, function()
    self._timers.start_cap = nil
    self:_revoke("start:timeout") -- 30 s without `listening`
  end)
end

function Client:_set_slot(name, ms, fn)
  self:_clear_slot(name)
  self._timers[name] = self._set_timer(ms, fn)
end

function Client:_clear_slot(name)
  local handle = self._timers[name]
  if handle ~= nil then
    self._timers[name] = nil
    self._clear_timer(handle)
  end
end

function Client:_clear_all_timers()
  self:_clear_slot("ping")
  self:_clear_slot("lease")
  self:_clear_slot("start_cap")
  self:_clear_slot("ack")
end

return Client

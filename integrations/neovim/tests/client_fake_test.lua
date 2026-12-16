-- tests/client_fake_test.lua — the full client state machine over INJECTED fakes
-- (fake transport + fake clock/timers + a manual scheduler queue; no real pipe, no real
-- nvim loop, no sleeps — R.7 determinism). Mirrors the laws of
-- integrations/pi/native-client.ts: one outstanding offer, ack(seq) only for it,
-- disable-first stop family, sticky loss, generation-guarded scheduling, ONE terminal
-- notification, no fallback/reconnect/resend.
local M = {}

-- Fake clock/timers: set_timer returns a handle the test can fire/clear MANUALLY.
local function fake_timers()
  local live = {}
  local seq = 0
  return {
    set_timer = function(ms, fn)
      seq = seq + 1
      local h = { id = seq, ms = ms, fn = fn }
      live[h] = true
      return h
    end,
    clear_timer = function(h)
      if h then live[h] = nil end
    end,
    fire = function(h)
      if h and live[h] then
        live[h] = nil -- one-shot: firing disarms
        h.fn()
      end
    end,
    armed = function(h)
      return h ~= nil and live[h] == true
    end,
  }
end

-- Fake scheduler: vim.schedule is replaced by a manual queue the test flushes — this is
-- what makes the generation-guard test fully deterministic.
local function fake_scheduler()
  local q = {}
  return {
    schedule = function(fn)
      table.insert(q, fn)
    end,
    flush = function()
      while #q > 0 do
        local fn = table.remove(q, 1)
        fn()
      end
    end,
    pending = function()
      return #q
    end,
  }
end

-- Fake transport: connect() completes SYNCHRONOUSLY (on_connected inline) unless built
-- with { defer_connect = true } — then connect() only stores the handlers and the test
-- fires them via finish_connect() (used to reach the pre-start-frame `connecting` state).
-- Records every write (with an optional probe snapshot at write time), and exposes
-- feed/feed_eof/feed_error for scripted inbound traffic.
local function fake_transport(opts)
  opts = opts or {}
  local t = {
    handlers = nil,
    writes = {}, -- { line = str, probe = <write_probe(line) result or nil> }
    connect_count = 0,
    close_count = 0,
    write_probe = nil, -- fn(line) → snapshot recorded alongside the write
    write_err = nil, -- inject a write failure
    defer_connect = opts.defer_connect == true, -- park on_connected behind finish_connect()
    _next_connect_err = nil,
  }
  function t:connect(_path, handlers)
    self.connect_count = self.connect_count + 1
    self.handlers = handlers
    if self._next_connect_err then
      local err = self._next_connect_err
      self._next_connect_err = nil
      handlers.on_error(err)
      return
    end
    if self.defer_connect then return end
    handlers.on_connected()
  end
  function t:finish_connect()
    if self.handlers then
      self.handlers.on_connected()
    end
  end
  function t:write(line, cb)
    table.insert(self.writes, { line = line, probe = self.write_probe and self.write_probe(line) or nil })
    local err = self.write_err
    if cb then cb(err) end
  end
  function t:close()
    self.close_count = self.close_count + 1
  end
  function t:feed(line)
    self.handlers.on_frame(line)
  end
  function t:feed_eof()
    self.handlers.on_eof()
  end
  function t:feed_error(reason)
    self.handlers.on_error(reason)
  end
  return t
end

-- Build a client + its fakes; the scheduler queue must be flushed before asserting
-- callbacks (mirrors the real vim.schedule deferral). opts.defer_connect parks the
-- transport connect behind ft:finish_connect() (pre-start-frame cases).
local function build(callbacks, opts)
  local ft = fake_transport(opts)
  local timers = fake_timers()
  local sched = fake_scheduler()
  local Client = require("voice_typing.client")
  local recorded = { events = {} }
  local function rec(kind, fields)
    local e = { kind = kind }
    if fields then
      for k, v in pairs(fields) do
        e[k] = v
      end
    end
    table.insert(recorded.events, e)
  end
  local client = Client.new({
    transport_factory = function()
      return ft
    end,
    path = "/tmp-does-not-matter/test.sock",
    vocabulary_profile = opts and opts.vocabulary_profile or nil, -- P1.M4.T5.S1 injection seam
    schedule = sched.schedule,
    set_timer = timers.set_timer,
    clear_timer = timers.clear_timer,
    callbacks = callbacks or {
      on_state = function(state)
        rec("state", { state = state })
      end,
      on_listening = function(seeded, reason)
        rec("listening", { seeded = seeded, reason = reason })
      end,
      on_offer = function(offer)
        rec("offer", { seq = offer.seq, text = offer.text })
      end,
      on_finishing = function()
        rec("finishing")
      end,
      on_ended = function(reason, recoverable)
        rec("ended", { reason = reason, recoverable = recoverable })
      end,
      on_loss = function(reason)
        rec("loss", { reason = reason })
      end,
      on_error = function(code)
        rec("error", { code = code })
      end,
    },
  })
  return {
    client = client,
    ft = ft,
    timers = timers,
    sched = sched,
    recorded = recorded,
    start_ok = function(ctx)
      local ok = client:start(ctx or "ctx")
      sched.flush()
      return ok
    end,
    feed = function(line)
      ft:feed(line)
      sched.flush()
    end,
    feed_eof = function()
      ft:feed_eof()
      sched.flush()
    end,
  }
end

local function jenc(obj)
  return vim.json.encode(obj)
end

local ID_PATTERN_OK = "123e4567-e89b-42d3-a456-426614174000" -- the fixture's canonical v4

local function kinds(recorded)
  local out = {}
  for _, e in ipairs(recorded.events) do
    table.insert(out, e.kind)
  end
  return out
end

-- count the writes whose line contains the literal needle ("applied"/"stop"/...)
local function count_writes(ft, needle)
  local n = 0
  for _, w in ipairs(ft.writes) do
    if w.line:find(needle, 1, true) ~= nil then
      n = n + 1
    end
  end
  return n
end

function M.run(T)
  -- 1. handshake → listening --------------------------------------------------------
  do
    local env = build()
    T.ok(env.start_ok("hello world") == true, "start returns true when idle")
    T.eq(env.client:id():sub(15, 15), "4", "id version nibble is 4")
    local variant = env.client:id():sub(20, 20)
    T.ok(variant == "8" or variant == "9" or variant == "a" or variant == "b", "id variant nibble is 8/9/a/b")
    local start_line = env.ft.writes[1] and env.ft.writes[1].line or ""
    T.ok(start_line:find('"editor-start"', 1, true) ~= nil, "first frame is editor-start")
    env.feed(jenc({ event = "starting", id = env.client:id() }))
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    T.eq(env.client:state(), "listening", "state is listening after handshake")
    T.deep_eq(kinds(env.recorded), { "state", "state", "state", "listening" }, "handshake callbacks: state x3 then listening")
    T.eq(env.recorded.events[#env.recorded.events].seeded, true, "on_listening(context_seeded=true)")
  end

  -- 2. ping cadence: armed after start, fires every 2 s, re-arms after each write ----
  do
    local env = build()
    env.start_ok()
    local ping = env.client._timers.ping
    T.ok(env.timers.armed(ping), "ping armed after start")
    T.ok(env.timers.armed(env.client._timers.lease), "lease armed after start")
    T.ok(env.timers.armed(env.client._timers.start_cap), "start_cap armed after start")
    env.timers.fire(ping)
    local last = env.ft.writes[#env.ft.writes]
    T.ok(last.line:find('"ping"', 1, true) ~= nil, "ping frame written on cadence")
    T.ok(env.timers.armed(env.client._timers.ping), "ping re-armed after firing")
    env.timers.fire(env.client._timers.ping)
    T.eq(#env.ft.writes, 3, "two pings total (start + 2 cadence fires)")
  end

  -- 2b. pong re-arms the lease (the OLD handle is dead after the pong) ---------------
  do
    local env = build()
    env.start_ok()
    local old_lease = env.client._timers.lease
    env.feed(jenc({ event = "pong", id = env.client:id() }))
    T.ok(not env.timers.armed(old_lease), "old lease disarmed by pong")
    local new_lease = env.client._timers.lease
    T.ok(new_lease ~= old_lease and env.timers.armed(new_lease), "lease re-armed on the new handle")
  end

  -- 3. lease timeout ⇒ loss ----------------------------------------------------------
  do
    local env = build()
    env.start_ok()
    env.timers.fire(env.client._timers.lease)
    env.sched.flush()
    T.eq(env.client:state(), "lost", "state lost after lease timeout")
    local ev = env.recorded.events
    T.eq(ev[#ev].kind, "loss", "on_loss fired")
    T.eq(ev[#ev].reason, "lease:timeout", "loss reason lease:timeout")
    local losses = {}
    for _, e in ipairs(ev) do
      if e.kind == "loss" then
        table.insert(losses, e)
      end
    end
    T.eq(#losses, 1, "exactly one on_loss")
  end

  -- 4. start-cap timeout ⇒ loss ------------------------------------------------------
  do
    local env = build()
    env.start_ok()
    env.timers.fire(env.client._timers.start_cap)
    env.sched.flush()
    T.eq(env.client:state(), "lost", "state lost after start-cap")
    T.eq(env.recorded.events[#env.recorded.events].reason, "start:timeout", "loss reason start:timeout")
  end

  -- 5. ACK deadline timeout ⇒ loss ---------------------------------------------------
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 1, text = "hi" }))
    T.eq(env.recorded.events[#env.recorded.events].kind, "offer", "offer surfaced")
    T.ok(env.timers.armed(env.client._timers.ack), "ack deadline armed at offer")
    env.timers.fire(env.client._timers.ack)
    env.sched.flush()
    T.eq(env.recorded.events[#env.recorded.events].kind, "loss", "ack timeout is a loss")
    T.eq(env.recorded.events[#env.recorded.events].reason, "ack:timeout", "loss reason ack:timeout")
  end

  -- 6. ack(seq) writes the correct applied frame ONLY for the outstanding seq --------
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 1, text = "hi" }))
    local n_writes = #env.ft.writes
    T.ok(env.client:ack(2) == false, "ack(wrong seq) rejected")
    T.eq(#env.ft.writes, n_writes, "wrong-seq ack made NO write")
    T.ok(env.client:ack(1) == true, "ack(outstanding seq) accepted")
    T.ok(not env.timers.armed(env.client._timers.ack), "ack deadline cleared after ack")
    local applied = env.ft.writes[#env.ft.writes].line
    T.ok(applied:find('"applied"', 1, true) ~= nil, "applied frame written")
    T.ok(applied:find('"seq":1', 1, true) ~= nil, "applied carries seq=1")
    T.ok(env.client:ack(1) == false, "second ack for the same seq rejected")
    T.eq(#env.ft.writes, n_writes + 1, "no duplicate applied write")
  end

  -- 7. overlapping final ⇒ loss (exactly ONE outstanding offer) ----------------------
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 1, text = "a" }))
    local function offer_count()
      local n = 0
      for _, e in ipairs(env.recorded.events) do
        if e.kind == "offer" then n = n + 1 end
      end
      return n
    end
    local before = offer_count()
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 2, text = "b" }))
    env.sched.flush()
    T.eq(offer_count(), before, "no second offer while one is outstanding")
    T.eq(env.client:state(), "lost", "overlap is a loss")
    T.eq(env.recorded.events[#env.recorded.events].reason, "final:overlap", "loss reason final:overlap")
  end

  -- 8. final after cancel / lost ⇒ ZERO on_offer -------------------------------------
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.client:cancel()
    env.sched.flush()
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 1, text = "late" }))
    env.sched.flush()
    for _, e in ipairs(env.recorded.events) do
      T.ok(e.kind ~= "offer", "no on_offer after cancel")
    end
    T.eq(env.client:state(), "finishing", "cancel leaves finishing (daemon still owns the end)")
    -- and `lost` likewise:
    local env2 = build()
    env2.start_ok()
    env2.feed(jenc({ event = "listening", id = env2.client:id(), context_seeded = true }))
    env2.client:lost()
    env2.sched.flush()
    env2.feed(jenc({ event = "final", id = env2.client:id(), seq = 1, text = "late" }))
    env2.sched.flush()
    for _, e in ipairs(env2.recorded.events) do
      T.ok(e.kind ~= "offer", "no on_offer after lost")
    end
  end

  -- 9. cancel/lost disable delivery BEFORE the wire write (ordering assertion) -------
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 1, text = "a" }))
    -- probe the client's delivery state AT WRITE TIME:
    env.ft.write_probe = function()
      return { disabled = env.client._delivery_disabled, outstanding = env.client._outstanding }
    end
    env.client:cancel()
    env.sched.flush()
    local probe = env.ft.writes[#env.ft.writes].probe
    T.ok(probe.disabled == true, "delivery disabled BEFORE the cancel write")
    T.ok(probe.outstanding == nil, "outstanding offer cleared BEFORE the cancel write")
    T.ok(env.client:ack(1) == false, "ack for the cleared offer is dead")
  end

  -- 10. `ended` idempotent; EOF after ended fires nothing ----------------------------
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "ended", id = env.client:id(), reason = "stopped", recoverable = true }))
    env.sched.flush()
    local ends = {}
    for _, e in ipairs(env.recorded.events) do
      if e.kind == "ended" then
        table.insert(ends, e)
      end
    end
    T.eq(#ends, 1, "on_ended fired exactly once")
    T.eq(ends[1].reason, "stopped", "ended reason surfaced")
    T.eq(ends[1].recoverable, true, "ended recoverable surfaced")
    env.feed(jenc({ event = "ended", id = env.client:id(), reason = "idle", recoverable = false }))
    env.feed_eof()
    env.sched.flush()
    local ends2 = {}
    for _, e in ipairs(env.recorded.events) do
      if e.kind == "ended" or e.kind == "loss" then
        table.insert(ends2, e)
      end
    end
    T.eq(#ends2, 1, "terminal stays single (no second ended, no loss after ended)")
  end

  -- 11. a stale scheduled closure is dropped by the generation guard ------------------
  do
    local env = build()
    env.start_ok()
    env.ft:feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true })) -- NO flush:
    -- the on_state/on_listening closures sit in the schedule queue right now
    T.ok(env.sched.pending() >= 1, "an on_listening closure is queued")
    env.client:close() -- bumps the generation; the queued closure must die
    env.sched.flush()
    for _, e in ipairs(env.recorded.events) do
      T.ok(e.kind ~= "listening", "stale scheduled callback dropped after close")
    end
    T.eq(env.client:state(), "ended", "close() is terminal-safe")
  end

  -- 12. second start() ignored; no second connect ------------------------------------
  do
    local env = build()
    T.ok(env.start_ok() == true, "first start ok")
    T.ok(env.client:start("again") == false, "second start ignored while starting")
    env.timers.fire(env.client._timers.lease)
    env.sched.flush()
    T.ok(env.client:start("after loss") == false, "start after terminal ignored")
    T.eq(env.ft.connect_count, 1, "exactly ONE connect — no reconnect ever")
  end

  -- 13. EOF ⇒ loss (mid-session daemon death is never re-established) ----------------
  do
    local env = build()
    env.start_ok()
    env.feed_eof()
    env.sched.flush()
    T.eq(env.client:state(), "lost", "EOF mid-session is a loss")
    T.eq(env.recorded.events[#env.recorded.events].reason, "eof", "loss reason eof")
    T.eq(env.ft.close_count, 1, "transport closed exactly once")
    local total = #env.recorded.events -- state(connecting) + state(starting) + state(lost) + loss
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.sched.flush()
    T.eq(#env.recorded.events, total, "frames after terminal are inert")
  end

  -- 14. seq gap ⇒ loss; foreign id ⇒ loss --------------------------------------------
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 5, text = "gap" }))
    env.sched.flush()
    T.eq(env.client:state(), "lost", "seq gap is a loss")
    T.eq(env.recorded.events[#env.recorded.events].reason, "final:seq", "loss reason final:seq")

    local env2 = build()
    env2.start_ok()
    env2.feed(jenc({ event = "final", id = ID_PATTERN_OK, seq = 1, text = "foreign" }))
    env2.sched.flush()
    T.eq(env2.client:state(), "lost", "foreign-id event is a loss")
    T.eq(env2.recorded.events[#env2.recorded.events].reason, "event:id-mismatch", "loss reason id-mismatch")
  end

  -- 15. busy / duplicate_id / unknown-command rejects surface via on_error, once -----
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ ok = false, error = "busy" }))
    env.sched.flush()
    T.eq(env.client:state(), "failed", "setup reject is failed (not lost)")
    T.eq(env.recorded.events[#env.recorded.events].kind, "error", "on_error fired")
    T.eq(env.recorded.events[#env.recorded.events].code, "busy", "reject code surfaced as-is")

    local env2 = build()
    env2.start_ok()
    env2.feed(jenc({ ok = false, error = "unknown command: x" }))
    env2.sched.flush()
    T.eq(env2.recorded.events[#env2.recorded.events].code, "unsupported", "old daemon maps to unsupported")

    local env3 = build()
    env3.start_ok()
    env3.feed(jenc({ ok = true }))
    env3.sched.flush()
    T.eq(env3.client:state(), "lost", "unexpected ok-reply is a protocol breach")
  end

  -- 16. transport write failure ⇒ loss ------------------------------------------------
  do
    local env = build()
    env.ft.write_err = "write-error"
    env.start_ok()
    env.sched.flush()
    T.eq(env.client:state(), "lost", "write failure on start is a loss")
    T.eq(env.recorded.events[#env.recorded.events].reason, "write-error", "loss reason write-error")
  end

  -- 17. stop() keeps the outstanding offer + ACK slot (BUG-002: the drain survives) ---
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 1, text = "mid-sentence" }))
    T.eq(env.recorded.events[#env.recorded.events].kind, "offer", "17: offer surfaced before stop")
    env.ft.write_probe = function()
      return { disabled = env.client._delivery_disabled, outstanding = env.client._outstanding }
    end
    env.client:stop()
    env.sched.flush()
    T.eq(env.client:state(), "finishing", "17: stop leaves finishing")
    T.eq(env.client._outstanding, 1, "17: outstanding offer SURVIVES stop")
    T.ok(env.timers.armed(env.client._timers.ack), "17: ACK deadline still armed after stop")
    local last = env.ft.writes[#env.ft.writes]
    T.ok(last.line:find('"stop"', 1, true) ~= nil, "17: stop frame written")
    T.ok(last.probe and last.probe.disabled == false, "17: the stop write does NOT disable delivery")
    T.ok(last.probe and last.probe.outstanding == 1, "17: outstanding intact AT the stop write")
    T.ok(env.client:ack(1) == true, "17: ack(1) accepted after stop")
    T.ok(not env.timers.armed(env.client._timers.ack), "17: ack deadline cleared by ack")
    T.eq(count_writes(env.ft, '"applied"'), 1, "17: exactly ONE applied written")
  end

  -- 18. the drain final after stop surfaces like any next-seq final and acks ---------
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 1, text = "one" }))
    env.client:ack(1)
    env.sched.flush()
    local applied_before = count_writes(env.ft, '"applied"')
    env.client:stop()
    env.sched.flush()
    env.feed(jenc({ event = "finishing", id = env.client:id() }))
    T.eq(env.recorded.events[#env.recorded.events].kind, "finishing", "18: on_finishing fired for the drain")
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 2, text = "two" }))
    T.eq(env.recorded.events[#env.recorded.events].kind, "offer", "18: drain offer surfaced")
    T.eq(env.recorded.events[#env.recorded.events].seq, 2, "18: drain offer seq 2")
    T.ok(env.client:ack(2) == true, "18: ack(2) accepted for the drain offer")
    T.eq(count_writes(env.ft, '"applied"'), applied_before + 1, "18: exactly ONE applied for the drain offer")
    T.eq(env.client:state(), "finishing", "18: still finishing until ended")
  end

  -- 19. server-initiated finishing (idle auto-stop) delivers through to ended(stopped) -
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.feed(jenc({ event = "finishing", id = env.client:id() }))
    T.eq(kinds(env.recorded)[#kinds(env.recorded)], "finishing", "19: on_finishing fired (no local stop)")
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 1, text = "drain" }))
    T.eq(env.recorded.events[#env.recorded.events].kind, "offer", "19: drain offer surfaced")
    T.ok(env.client:ack(1) == true, "19: ack accepted for the drain offer")
    env.feed(jenc({ event = "ended", id = env.client:id(), reason = "stopped", recoverable = false }))
    local ends, losses, finishings = 0, 0, 0
    for _, e in ipairs(env.recorded.events) do
      if e.kind == "ended" then
        ends = ends + 1
        T.eq(e.reason, "stopped", "19: ended reason stopped")
        T.eq(e.recoverable, false, "19: ended recoverable false")
      elseif e.kind == "loss" then
        losses = losses + 1
      elseif e.kind == "finishing" then
        finishings = finishings + 1
      end
    end
    T.eq(ends, 1, "19: on_ended exactly once")
    T.eq(losses, 0, "19: NO loss on the healthy drain path (no 5s ack timeout)")
    T.eq(finishings, 1, "19: on_finishing fired ONCE")
  end

  -- 20. cancel while finishing (after stop): invalidates before wire, escalates ONCE -
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 1, text = "pending" }))
    env.client:stop()
    env.sched.flush()
    T.eq(env.client:state(), "finishing", "20: finishing after stop")
    local n_writes = #env.ft.writes
    env.ft.write_probe = function()
      return { disabled = env.client._delivery_disabled, outstanding = env.client._outstanding }
    end
    env.client:cancel()
    env.sched.flush()
    T.eq(#env.ft.writes, n_writes + 1, "20: cancel writes exactly one frame")
    local probe = env.ft.writes[#env.ft.writes].probe
    T.ok(probe.disabled == true, "20: delivery disabled BEFORE the cancel write (while finishing)")
    T.ok(probe.outstanding == nil, "20: outstanding cleared BEFORE the cancel write")
    T.eq(env.client:state(), "finishing", "20: cancel is not terminal — state stays finishing")
    T.ok(env.client:ack(1) == false, "20: ack for the cleared offer is dead")
    env.client:cancel()
    env.sched.flush()
    T.eq(#env.ft.writes, n_writes + 1, "20: a SECOND cancel writes nothing (one escalation)")
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 2, text = "late" }))
    env.sched.flush()
    local offers_after = 0
    for _, e in ipairs(env.recorded.events) do
      if e.kind == "offer" then offers_after = offers_after + 1 end
    end
    T.eq(offers_after, 1, "20: the pre-stop offer is the ONLY offer — the late final never offers")
  end

  -- 21. lost while finishing: ONE lost frame; a follow-up cancel writes nothing ------
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.client:stop()
    env.sched.flush()
    local n_writes = #env.ft.writes
    env.client:lost()
    env.sched.flush()
    T.eq(#env.ft.writes, n_writes + 1, "21: lost while finishing writes ONE frame")
    T.ok(env.ft.writes[#env.ft.writes].line:find('"lost"', 1, true) ~= nil, "21: the lost frame written")
    T.ok(env.client._delivery_disabled == true, "21: delivery disabled after lost")
    env.client:cancel()
    env.sched.flush()
    T.eq(#env.ft.writes, n_writes + 1, "21: cancel after lost writes nothing (one escalation max)")
    T.ok(env.client:ack(1) == false, "21: ack is dead after lost")
  end

  -- 22. stop while starting: `starting` accepted ONCE overall; racing `listening` won't
  -- re-engage. The handshake is consumed at most once — a duplicate while starting is
  -- `starting-dup`; once consumed, a racing starting from finishing is the same breach
  -- (starting-in-finishing); a fresh (never-consumed) starting from finishing is accepted.
  do
    local env1 = build()
    env1.start_ok()
    env1.feed(jenc({ event = "starting", id = env1.client:id() }))
    T.eq(env1.client:state(), "starting", "22: handshake confirmed")
    env1.feed(jenc({ event = "starting", id = env1.client:id() }))
    T.eq(env1.client:state(), "lost", "22: a second starting while starting is a protocol breach")
    T.eq(env1.recorded.events[#env1.recorded.events].reason, "event:starting-dup", "22: loss reason starting-dup")

    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "starting", id = env.client:id() }))
    env.client:stop()
    env.sched.flush()
    T.eq(env.client:state(), "finishing", "22: stop while starting leaves finishing")
    env.feed(jenc({ event = "starting", id = env.client:id() }))
    T.eq(env.client:state(), "lost", "22: starting was consumed once — a racing second is a loss")
    T.eq(env.recorded.events[#env.recorded.events].reason, "event:starting-in-finishing", "22: loss reason starting-in-finishing")

    local env2 = build()
    env2.start_ok()
    env2.client:stop()
    env2.sched.flush()
    T.eq(env2.client:state(), "finishing", "22: env2 finishing right after stop")
    env2.feed(jenc({ event = "starting", id = env2.client:id() }))
    T.eq(env2.client:state(), "finishing", "22: env2 racing starting accepted (start frame was written)")
    env2.feed(jenc({ event = "listening", id = env2.client:id(), context_seeded = true }))
    T.eq(env2.client:state(), "finishing", "22: racing listening does NOT re-engage (state stays finishing)")
    T.ok(not env2.timers.armed(env2.client._timers.start_cap), "22: racing listening still clears start_cap")
    local listenings = 0
    for _, e in ipairs(env2.recorded.events) do
      if e.kind == "listening" then listenings = listenings + 1 end
    end
    T.eq(listenings, 0, "22: NO on_listening for a stopped client")
  end

  -- 23. stop while connecting (pre-start-frame) is parked, applied after editor-start -
  do
    local env = build(nil, { defer_connect = true })
    env.start_ok("ctx")
    T.eq(env.client:state(), "connecting", "23: still connecting before finish_connect")
    T.eq(#env.ft.writes, 0, "23: no frames while connecting")
    env.client:stop()
    env.sched.flush()
    T.eq(#env.ft.writes, 0, "23: a pre-start stop writes NOTHING (parked)")
    T.eq(env.client:state(), "connecting", "23: a parked stop does not change state")
    env.ft:finish_connect()
    env.sched.flush()
    T.eq(env.client:state(), "finishing", "23: the parked stop applied after editor-start")
    T.eq(#env.ft.writes, 2, "23: exactly editor-start then stop")
    T.ok(env.ft.writes[1].line:find('"editor-start"', 1, true) ~= nil, "23: FIRST frame is editor-start (never stop)")
    T.ok(env.ft.writes[2].line:find('"stop"', 1, true) ~= nil, "23: SECOND frame is the parked stop")
    T.ok(env.timers.armed(env.client._timers.ping), "23: ping armed (stop keeps the session alive)")
    T.ok(env.timers.armed(env.client._timers.lease), "23: lease armed (stop keeps the session alive)")
    T.ok(env.timers.armed(env.client._timers.start_cap), "23: start_cap armed (start budget still running)")
    T.ok(env.client._delivery_disabled == false, "23: delivery stays enabled — the drain offer must surface")
  end

  -- 24. cancel while connecting (pre-start-frame) invalidates NOW, parks the frame ---
  do
    local env = build(nil, { defer_connect = true })
    env.start_ok("ctx")
    env.client:cancel()
    env.sched.flush()
    T.ok(env.client._delivery_disabled == true, "24: delivery disabled IMMEDIATELY (before any wire)")
    T.eq(env.client._outstanding, nil, "24: outstanding cleared synchronously")
    T.eq(#env.ft.writes, 0, "24: nothing written while connecting")
    env.ft:finish_connect()
    env.sched.flush()
    T.eq(#env.ft.writes, 2, "24: editor-start then cancel")
    T.ok(env.ft.writes[1].line:find('"editor-start"', 1, true) ~= nil, "24: editor-start first (never cancel)")
    T.ok(env.ft.writes[2].line:find('"cancel"', 1, true) ~= nil, "24: parked cancel second")
    T.eq(env.client:state(), "finishing", "24: finishing after the parked cancel applied")
    T.ok(not env.timers.armed(env.client._timers.ping), "24: NO ping armed (cancel/lost won — no stale re-arm)")
    T.ok(not env.timers.armed(env.client._timers.lease), "24: NO lease armed")
    T.ok(not env.timers.armed(env.client._timers.start_cap), "24: NO start_cap armed")
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 1, text = "late" }))
    env.sched.flush()
    for _, e in ipairs(env.recorded.events) do
      T.ok(e.kind ~= "offer", "24: no on_offer after a pre-start cancel")
    end
  end

  -- 25. idle/terminal/repeat guards write nothing ------------------------------------
  do
    local env = build()
    env.client:stop() -- never started
    env.sched.flush()
    T.eq(#env.ft.writes, 0, "25: stop while idle writes nothing")
    T.eq(env.client:state(), "idle", "25: state stays idle")
    T.eq(env.ft.connect_count, 0, "25: an idle stop never connects")

    local env2 = build()
    env2.start_ok()
    env2.timers.fire(env2.client._timers.lease)
    env2.sched.flush()
    T.eq(env2.client:state(), "lost", "25: env2 lost via lease")
    local n = #env2.ft.writes
    env2.client:stop()
    env2.client:cancel()
    env2.client:lost()
    env2.sched.flush()
    T.eq(#env2.ft.writes, n, "25: stop/cancel/lost after a terminal write nothing")

    local env3 = build()
    env3.start_ok()
    env3.feed(jenc({ event = "listening", id = env3.client:id(), context_seeded = true }))
    env3.client:stop()
    env3.sched.flush()
    env3.client:stop()
    env3.sched.flush()
    T.eq(count_writes(env3.ft, '"stop"'), 1, "25: stop twice while finishing → exactly ONE stop frame")
  end

  -- 26. timers after stop/cancel: the drain keeps ping/lease; a cleared ack handle is inert
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 1, text = "s" }))
    env.client:stop()
    env.sched.flush()
    T.ok(env.timers.armed(env.client._timers.ping), "26: ping still armed after stop (the drain needs pings)")
    T.ok(env.timers.armed(env.client._timers.lease), "26: lease still armed after stop")
    env.timers.fire(env.client._timers.ping)
    T.ok(env.ft.writes[#env.ft.writes].line:find('"ping"', 1, true) ~= nil, "26: ping written during the drain")
    env.timers.fire(env.client._timers.lease)
    env.sched.flush()
    T.eq(env.client:state(), "lost", "26: a lease timeout after stop is STILL a loss")

    local env2 = build()
    env2.start_ok()
    env2.feed(jenc({ event = "listening", id = env2.client:id(), context_seeded = true }))
    env2.feed(jenc({ event = "final", id = env2.client:id(), seq = 1, text = "s" }))
    local stale_ack = env2.client._timers.ack
    T.ok(env2.timers.armed(stale_ack), "26: ack armed before cancel")
    env2.client:cancel()
    env2.sched.flush()
    T.ok(not env2.timers.armed(stale_ack), "26: cancel cleared the ack slot")
    env2.timers.fire(stale_ack) -- the handle is no longer live
    env2.sched.flush()
    T.eq(env2.client:state(), "finishing", "26: firing the cleared ack handle is inert (no loss)")
  end

  -- 27. the schedule-before-Cancel race + non-resumption + the next-seq law ----------
  do
    local env = build()
    env.start_ok()
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    env.ft:feed(jenc({ event = "final", id = env.client:id(), seq = 1, text = "queued" })) -- NO flush:
    T.ok(env.sched.pending() >= 1, "27: the on_offer closure is queued")
    env.client:cancel() -- lands AFTER the schedule, BEFORE the flush
    env.sched.flush()
    for _, e in ipairs(env.recorded.events) do
      T.ok(e.kind ~= "offer", "27: the runtime delivery-disabled recheck drops the queued offer")
    end
    env.feed(jenc({ event = "listening", id = env.client:id(), context_seeded = true }))
    T.eq(env.client:state(), "finishing", "27: a racing listening after cancel does not re-engage")
    env.feed(jenc({ event = "final", id = env.client:id(), seq = 2, text = "late" }))
    env.sched.flush()
    for _, e in ipairs(env.recorded.events) do
      T.ok(e.kind ~= "offer", "27: no on_offer after cancel, ever")
    end

    local env2 = build()
    env2.start_ok()
    env2.feed(jenc({ event = "listening", id = env2.client:id(), context_seeded = true }))
    env2.feed(jenc({ event = "final", id = env2.client:id(), seq = 1, text = "one" }))
    env2.client:ack(1)
    env2.sched.flush()
    env2.feed(jenc({ event = "final", id = env2.client:id(), seq = 1, text = "dup" }))
    env2.sched.flush()
    T.eq(env2.client:state(), "lost", "27: a duplicate same-seq final is a loss (next-seq law unchanged)")
    T.eq(env2.recorded.events[#env2.recorded.events].reason, "final:seq", "27: loss reason final:seq")
  end

  -- 28. vocabulary_profile rides editor-start ONLY when set (P1.M4.T5.S1, PRD §4.11)
  do
    local P = require("voice_typing.protocol")
    local env = build(nil, {})
    env.start_ok("hello")
    local line = env.ft.writes[1].line
    T.ok(line:find("vocabulary_profile", 1, true) == nil, "28: default frame has NO vocabulary_profile")
    local frame = vim.json.decode((line:gsub("%s+$", "")))
    local n = 0
    for _ in pairs(frame) do
      n = n + 1
    end
    T.eq(n, 4, "28: default editor-start keeps exactly cmd/version/id/context")
    T.ok(select(1, P.validate_request(frame)), "28: default frame validates")

    local env2 = build(nil, { vocabulary_profile = "linux" })
    env2.start_ok("hello")
    local line2 = env2.ft.writes[1].line
    T.ok(line2:find('"vocabulary_profile":"linux"', 1, true) ~= nil, "28: set profile is on the wire")
    T.ok(select(1, P.validate_request(vim.json.decode((line2:gsub("%s+$", ""))))), "28: the frame passes the codec")

    for _, bad in ipairs({ 3, true, "" }) do
      local e3 = build(nil, { vocabulary_profile = bad })
      e3.start_ok("x")
      T.ok(e3.ft.writes[1].line:find("vocabulary_profile", 1, true) == nil, "28: non-string/empty never sent")
    end
  end

  print("client fake suite OK")
end

return M

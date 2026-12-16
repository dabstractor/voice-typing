-- tests/partial_test.lua — native STREAMING (2026-11-30): the `partial` event end to end.
--
-- CODEC   — `partial` is a first-class v1 event {event, id, text}: valid (also ""), and the
--           shared-vector failures (missing / non-string text) are invalid_request.
-- CLIENT  — the state law mirrors `final`: Listening/Finishing deliver on_partial, any other
--           state is a sticky loss ("event:partial-in-<state>"); "" = nothing in flight;
--           nothing is delivered once delivery is disabled or the session is terminal.
-- INDICATOR — the ghost: while a partial is in flight the caret decoration shows the
--           hypothesis (dim highlight, one leading space when the text before the caret does
--           not end in whitespace), re-anchored at the LIVE caret; "" / a final / any end
--           restore the badge or remove everything. Never raises on a vanished buffer.
--
-- Run (run.sh Level 2g, or directly):
--   timeout 60 nvim --headless -u NONE -i NONE -n -S tests/partial_test.lua
-- Exits 0 green; 1 with the failing case named. Watchdog: 45 s (AGENTS.md).

vim.defer_fn(function()
  io.write("WATCHDOG: partial suite exceeded 45s — failing\n")
  vim.api.nvim_command("1cq!")
end, 45000)

local here = debug.getinfo(1, "S").source:sub(2):match("^(.*/)") or "./"
package.path = here .. "../lua/?.lua;" .. here .. "../lua/?/init.lua;" .. package.path

local P = require("voice_typing.protocol")
local Client = require("voice_typing.client")
local indicator = require("voice_typing.indicator")

local ID = "123e4567-e89b-42d3-a456-426614174000"

local T = { pass = 0, nfail = 0 }
local function ok(cond, label, detail)
  if cond then
    T.pass = T.pass + 1
  else
    T.nfail = T.nfail + 1
    io.write("FAIL " .. tostring(label) .. (detail ~= nil and (" — " .. tostring(detail)) or "") .. "\n")
  end
end
local function eq(got, want, label)
  ok(got == want, label, tostring(got) .. " ~= " .. tostring(want))
end

-- --- hermetic fakes (the ui_test recipe) --------------------------------------

local function fake_transport()
  local t = { writes = {}, handlers = nil }
  function t:connect(_path, handlers)
    self.handlers = handlers
    handlers.on_connected()
  end
  function t:write(line, cb)
    self.writes[#self.writes + 1] = line
    if cb then
      cb(nil)
    end
  end
  function t:close() end
  function t:feed(line)
    self.handlers.on_frame(line)
  end
  return t
end

local function fake_timers()
  local live, seq = {}, 0
  local t = {}
  function t.set_timer(ms, fn)
    seq = seq + 1
    local h = { id = seq, ms = ms, fn = fn }
    live[h] = true
    return h
  end
  function t.clear_timer(h)
    if h then
      live[h] = nil
    end
  end
  return t
end

local function fake_scheduler()
  local q = {}
  local s = {}
  function s.schedule(fn)
    q[#q + 1] = fn
  end
  function s.flush()
    while #q > 0 do
      local fn = table.remove(q, 1)
      fn()
    end
  end
  return s
end

local function build(cbs)
  local ft, timers, sched = fake_transport(), fake_timers(), fake_scheduler()
  local client = Client.new({
    transport_factory = function()
      return ft
    end,
    path = "voice-typing-partial-fake.sock",
    schedule = sched.schedule,
    set_timer = timers.set_timer,
    clear_timer = timers.clear_timer,
    callbacks = cbs,
  })
  local feed = function(obj)
    ft:feed(vim.json.encode(obj))
    sched.flush()
  end
  return {
    client = client,
    ft = ft,
    start = function()
      local started = client:start("ctx")
      sched.flush()
      return started
    end,
    feed = feed,
    listening = function() -- every frame carries the client's OWN session id
      local sid = client:id()
      feed({ event = "starting", id = sid })
      feed({ event = "listening", id = sid, context_seeded = true })
    end,
  }
end

-- =============================================================================
-- CODEC
-- =============================================================================

ok(P.EVENT_NAMES["partial"] == true, "codec: partial is a known event")
local function valid(frame) -- validate_event returns (ok, event_or_code) — it never raises
  local vok, code = P.validate_event(frame)
  return vok, code
end
eq(valid({ event = "partial", id = ID, text = "hello wor" }), true, "codec: partial ok")
eq(valid({ event = "partial", id = ID, text = "" }), true, "codec: partial '' ok (nothing in flight)")
local vok, code = valid({ event = "partial", id = ID })
eq(vok, false, "codec: partial without text is invalid_request")
eq(code, "invalid_request", "codec: missing text names invalid_request")
eq(valid({ event = "partial", id = ID, text = 7 }), false, "codec: non-string text is invalid_request")
eq(valid({ event = "partial", id = ID, text = "x", seq = 1 }), false, "codec: unknown field is invalid_request")
vok, code = valid({ event = "partial", id = ID, text = string.rep("x", 4097) })
eq(code, "too_large", "codec: > 4 KiB is too_large")

-- =============================================================================
-- CLIENT — the state law
-- =============================================================================

do
  local seen = { partials = {}, offers = {}, losses = {} }
  local ctx = build({
    on_partial = function(text)
      seen.partials[#seen.partials + 1] = text
    end,
    on_offer = function(offer)
      seen.offers[#seen.offers + 1] = offer
    end,
    on_loss = function(reason)
      seen.losses[#seen.losses + 1] = reason
    end,
  })
  ok(ctx.start() == true, "client: started")
  local SID = ctx.client:id() -- the client's own session id (every frame must carry it)
  ctx.feed({ event = "partial", id = SID, text = "too early" }) -- state is `starting`
  eq(seen.partials[1], nil, "client: a partial in `starting` is not delivered")
  eq(ctx.client:state(), "lost", "client: a partial outside Listening/Finishing is a sticky loss")
  eq(seen.losses[1], "event:partial-in-starting", "client: loss names the event and the state")
end

do
  local seen = { partials = {}, offers = 0, losses = {} }
  local ctx = build({
    on_partial = function(text)
      seen.partials[#seen.partials + 1] = text
    end,
    on_offer = function()
      seen.offers = seen.offers + 1
    end,
    on_loss = function(reason)
      seen.losses[#seen.losses + 1] = reason
    end,
  })
  ctx.start()
  ctx.listening()
  ctx.feed({ event = "partial", id = "11111111-2222-4333-8444-555555555555", text = "foreign" })
  eq(ctx.client:state(), "lost", "client: a foreign id on a partial is a loss (id-mismatch law)")
end

do
  local seen = { partials = {}, offers = 0, losses = {}, ends = {} }
  local ctx = build({
    on_partial = function(text)
      seen.partials[#seen.partials + 1] = text
    end,
    on_offer = function()
      seen.offers = seen.offers + 1
    end,
    on_loss = function(reason)
      seen.losses[#seen.losses + 1] = reason
    end,
    on_ended = function(reason)
      seen.ends[#seen.ends + 1] = reason
    end,
  })
  ctx.start()
  local SID = ctx.client:id()
  ctx.listening()
  ctx.feed({ event = "partial", id = SID, text = "hello" })
  ctx.feed({ event = "partial", id = SID, text = "hello wor" })
  eq(table.concat(seen.partials, "|"), "hello|hello wor", "client: partials stream in order while listening (" .. table.concat(seen.losses, ",") .. " state=" .. ctx.client:state() .. ")")
  ctx.feed({ event = "final", id = SID, seq = 1, text = "hello world" })
  eq(seen.offers, 1, "client: the verified final is offered (the preview is not text)")
  ctx.client:ack(1)
  ctx.feed({ event = "partial", id = SID, text = "" })
  eq(seen.partials[#seen.partials], "", "client: '' = nothing in flight (the ghost clears)")
  ctx.feed({ event = "finishing", id = SID })
  ctx.feed({ event = "partial", id = SID, text = "draining" })
  eq(seen.partials[#seen.partials], "draining", "client: a partial during Finishing still previews")
  ctx.feed({ event = "ended", id = SID, reason = "stopped", recoverable = false })
  local n = #seen.partials
  ctx.feed({ event = "partial", id = SID, text = "after end" })
  eq(#seen.partials, n, "client: nothing is delivered after the terminal frame")
  eq(#seen.losses, 0, "client: the whole stream was loss-free")
  eq(seen.ends[1], "stopped", "client: the authoritative end arrived")
end

do
  local seen = { partials = {}, losses = {} }
  local ctx = build({
    on_partial = function(text)
      seen.partials[#seen.partials + 1] = text
    end,
    on_loss = function(reason)
      seen.losses[#seen.losses + 1] = reason
    end,
  })
  ctx.start()
  ctx.listening()
  ctx.client:cancel()
  ctx.feed({ event = "partial", id = ctx.client:id(), text = "cancelled" })
  eq(#seen.partials, 0, "client: once delivery is disabled a partial is dropped silently")
end

-- =============================================================================
-- INDICATOR — the ghost at the caret (real extmarks in a scratch buffer)
-- =============================================================================

local NS = vim.api.nvim_create_namespace("voice_typing.indicator")

local function decoration(buf)
  local marks = vim.api.nvim_buf_get_extmarks(buf, NS, 0, -1, { details = true })
  if #marks == 0 then
    return nil
  end
  local m = marks[1]
  return { row = m[2], col = m[3], text = m[4].virt_text[1][1], hl = m[4].virt_text[1][2] }
end

do
  local buf = vim.api.nvim_create_buf(true, false)
  vim.api.nvim_buf_set_lines(buf, 0, -1, false, { "alpha", "beta" })
  local win = vim.api.nvim_get_current_win()
  vim.api.nvim_win_set_buf(win, buf)
  vim.api.nvim_win_set_cursor(win, { 2, 4 }) -- after "beta"

  local b = indicator.new()
  local cbs = b:client_callbacks()
  cbs.on_state("listening")
  eq(decoration(buf), nil, "indicator: nothing before the pin")

  b:pinned({ buf = buf, win = win, row = 2, col = 4 })
  local d = decoration(buf)
  -- Normal mode keeps the cursor ON the last character (col 3 on "beta"): the decoration
  -- follows the LIVE caret, not the pin's col — exactly what a splice-then-ghost needs.
  ok(d ~= nil and d.text == "🎤 listening" and d.row == 1 and d.col == 3, "indicator: badge at the live caret", vim.inspect(d))

  cbs.on_partial("gamma")
  d = decoration(buf)
  ok(d ~= nil and d.text == " gamma" and d.hl == "VoiceTypingPartial", "indicator: ghost previews with the pad rule", vim.inspect(d))

  vim.api.nvim_win_set_cursor(win, { 1, 0 }) -- the caret moved, as after a splice
  cbs.on_partial("delta")
  d = decoration(buf)
  ok(d ~= nil and d.text == "delta" and d.row == 0 and d.col == 0, "indicator: the ghost follows the LIVE caret", vim.inspect(d))

  cbs.on_partial("")
  eq(decoration(buf).text, "🎤 listening", "indicator: '' restores the badge")
  cbs.on_partial("epsilon")
  eq(decoration(buf).text, "epsilon", "indicator: a new partial shows the ghost again (no pad at the line start)")
  cbs.on_offer()
  eq(decoration(buf).text, "🎤 listening", "indicator: the verified final supersedes the preview")

  cbs.on_partial(string.rep("w", 400))
  d = decoration(buf)
  ok(d ~= nil and d.text:sub(1, 3) == "…" and vim.fn.strcharlen(d.text) <= 162, "indicator: a long hypothesis shows its tail", d and vim.fn.strcharlen(d.text))

  cbs.on_state("ended")
  eq(decoration(buf), nil, "indicator: every end removes the decoration")

  -- safety: a vanished buffer / window never raises
  b:pinned({ buf = buf, win = win, row = 1, col = 0 })
  cbs.on_state("listening")
  vim.api.nvim_buf_delete(buf, { force = true })
  ok(pcall(cbs.on_partial, "gone"), "indicator: a deleted buffer does not raise")
  ok(pcall(cbs.on_state, "ended"), "indicator: clearing after a deleted buffer does not raise")
end

-- =============================================================================
if T.nfail == 0 then
  print(string.format("partial_test: ALL GREEN (%d pass, 0 fail)", T.pass))
  vim.api.nvim_command("qa!")
else
  io.write(string.format("partial_test: %d FAILURES, %d passed\n", T.nfail, T.pass))
  vim.api.nvim_command("1cq!")
end

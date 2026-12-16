-- tests/actions_test.lua — hermetic controller suite for the actions controller
-- (P1.M3.T2.S1, BUG-004). Mock nvim world (builders COPIED from target_guard_test.lua /
-- splice_test.lua / ui_test.lua — they are file-local, Gotcha #11) + a recording fake
-- client; the REAL TargetGuard and the REAL splice.apply run over the shared recorder
-- state so one set_text advances the same tick the guard's observers read.
--
-- Run (run.sh Level 2e, or directly):
--   timeout 60 nvim --headless -u NONE -i NONE -n -S tests/actions_test.lua
-- Exits 0 green; 1 with the failing case named.

-- Watchdog: a wedged suite can never hang the runner.
vim.defer_fn(function()
  io.write("WATCHDOG: actions suite exceeded 45s — failing\n")
  vim.api.nvim_command("1cq!")
end, 45000)

local here = debug.getinfo(1, "S").source:sub(2):match("^(.*/)") or "./"
package.path = here .. "../lua/?.lua;" .. here .. "../lua/?/init.lua;" .. package.path

local actions_mod = require("voice_typing.actions")
local toggle = require("voice_typing.toggle") -- dispatcher-compat case ONLY (Critical #9)

local T = { pass = 0, nfail = 0 }

local function repr(v)
  if type(v) == "string" then
    return string.format("%q", v)
  elseif type(v) == "table" then
    local parts = {}
    for k, val in pairs(v) do
      parts[#parts + 1] = tostring(k) .. "=" .. repr(val)
    end
    return "{" .. table.concat(parts, ", ") .. "}"
  end
  return tostring(v)
end

local function ok(cond, label, detail)
  if cond then
    T.pass = T.pass + 1
  else
    T.nfail = T.nfail + 1
    io.write("FAIL " .. tostring(label)
      .. (detail ~= nil and (" — " .. tostring(detail)) or "") .. "\n")
  end
end

local function eq(got, want, label)
  if got == want then
    T.pass = T.pass + 1
  else
    T.nfail = T.nfail + 1
    io.write(string.format("FAIL %s — got %s, want %s\n", tostring(label), repr(got), repr(want)))
  end
end

local function case(name, fn)
  local ok_case, err = pcall(fn)
  if not ok_case then
    T.nfail = T.nfail + 1
    io.write("FAIL " .. tostring(name) .. " — errored: " .. tostring(err) .. "\n")
  end
end

-- ---------------------------------------------------------------------------
-- The mock world (copied from target_guard_test.lua: new_state/make_api/
-- make_mock_vim; nvim_del_augroup_by_id logs the "detach" ORDER marker).
-- ---------------------------------------------------------------------------

local function new_state(over)
  local s = {
    lines = { "hello world", "second line" },
    cursor = { 1, 5 }, -- {1-based row, 0-based BYTE col}
    tick = 7,
    mode = "i",
    cur_win = "W1",
    cur_buf = "B1",
    options = { buftype = "", modifiable = true, readonly = false, filetype = "" },
    win_valid = true,
    buf_valid = true,
    buf_loaded = true,
    attach_calls = 0,
    attach_cbs = nil,
    augroup_id = 0,
    autocmds = {}, -- { {event, opts} }
    deleted_autocmds = {},
    deleted_groups = {},
    scheduled = {}, -- queued closures (mock vim.schedule)
  }
  for k, v in pairs(over or {}) do
    s[k] = v
  end
  return s
end

local function make_api(s)
  return {
    nvim_get_current_win = function()
      return s.cur_win
    end,
    nvim_get_current_buf = function()
      return s.cur_buf
    end,
    nvim_win_is_valid = function()
      return s.win_valid
    end,
    nvim_buf_is_valid = function()
      return s.buf_valid
    end,
    nvim_buf_is_loaded = function()
      return s.buf_loaded
    end,
    nvim_win_get_cursor = function()
      return s.cursor
    end,
    nvim_buf_get_changedtick = function()
      return s.tick
    end,
    nvim_get_mode = function()
      return { mode = s.mode }
    end,
    nvim_get_option_value = function(name, _)
      return s.options[name]
    end,
    nvim_buf_get_lines = function(_, a, e, _)
      local out = {}
      local last = (e == -1) and #s.lines or e
      for i = a + 1, last do
        out[#out + 1] = s.lines[i]
      end
      return out
    end,
    nvim_buf_attach = function(_, _, cbs)
      s.attach_calls = s.attach_calls + 1
      s.attach_cbs = cbs
      s.order[#s.order + 1] = "attach"
      return true
    end,
    nvim_create_augroup = function()
      s.augroup_id = s.augroup_id + 1
      return s.augroup_id
    end,
    nvim_create_autocmd = function(ev, opts)
      s.autocmds[#s.autocmds + 1] = { event = ev, opts = opts }
      return #s.autocmds
    end,
    nvim_del_autocmd = function(id)
      s.deleted_autocmds[id] = true
    end,
    nvim_del_augroup_by_id = function(id)
      s.deleted_groups[id] = true
      s.order[#s.order + 1] = "detach" -- ordering marker: the guard unhooked
    end,
  }
end

local function make_mock_vim(s)
  return {
    schedule = function(fn)
      s.scheduled[#s.scheduled + 1] = fn
    end,
  }
end

local function flush(s)
  local q = s.scheduled
  s.scheduled = {}
  for _, fn in ipairs(q) do
    fn()
  end
end

local function fire_autocmd(s, event, arg)
  for _, a in ipairs(s.autocmds) do
    if a.event == event then
      a.opts.callback(arg or s.cur_buf)
    end
  end
end

-- ---------------------------------------------------------------------------
-- The splice recorder seam (copied from splice_test.lua's new_world deps block),
-- bound to the SAME mock state the api facade reads.
-- ---------------------------------------------------------------------------

local function make_splice_deps(s)
  local function rec(name)
    s.order[#s.order + 1] = name
  end
  return {
    get_lines = function(_, a, e)
      rec("get_lines")
      local out = {}
      for i = a + 1, e do
        out[#out + 1] = s.lines[i]
      end
      return out
    end,
    set_text = function(_, sr, sc, _, ec, replacement)
      rec("set_text")
      -- Honest nvim: apply the bytes, bump the tick, caret lands after the insert.
      local line = s.lines[sr + 1] or ""
      s.lines[sr + 1] = line:sub(1, sc) .. replacement[1] .. line:sub(ec + 1)
      s.tick = s.tick + 1
      s.cursor = { sr + 1, sc + #replacement[1] }
    end,
    get_cursor = function(_)
      rec("get_cursor")
      return s.cursor[1], s.cursor[2]
    end,
    set_cursor = function(_, pos)
      rec("set_cursor")
      s.cursor = { pos[1], pos[2] }
    end,
    get_changedtick = function(_)
      rec("get_tick")
      return s.tick
    end,
    cmd = function(str)
      rec("cmd:" .. str)
    end,
    warn = function(msg)
      s.warnings[#s.warnings + 1] = msg
      rec("warn")
    end,
  }
end

-- ---------------------------------------------------------------------------
-- The recording fake client (pinned contract; mirrors the real client's
-- scheduled dispatch so a closure can be held un-flushed across a restart).
-- ---------------------------------------------------------------------------

local FakeClient = {}
FakeClient.__index = FakeClient

local function new_fake_client(s, spec)
  local c = setmetatable({
    spec = spec,
    cbs = spec.callbacks or {},
    calls = {},
    _state = "idle",
    acks = {},
    disabled = false,
    closed = 0,
  }, FakeClient)
  s.clients[#s.clients + 1] = c
  return c
end

function FakeClient:log(name)
  self.calls[#self.calls + 1] = name
end

function FakeClient:id()
  return "11111111-2222-4333-8444-555555555555"
end

function FakeClient:state()
  return self._state
end

function FakeClient:start(ctx)
  self:log("start")
  self.ctx = ctx
  self._state = "connecting"
  return true
end

function FakeClient:stop()
  self:log("stop")
  self._state = "finishing"
end

function FakeClient:cancel()
  if self.disabled then
    return
  end
  self:log("cancel")
  self.disabled = true
  self._state = "finishing"
end

function FakeClient:lost()
  if self.disabled then
    return
  end
  self:log("lost")
  self.disabled = true
  self._state = "finishing"
end

function FakeClient:ack(seq)
  self:log("ack")
  self.acks[#self.acks + 1] = seq
  return true
end

function FakeClient:close()
  self.closed = self.closed + 1
end

function FakeClient:emit(name, ...) -- mirrors the real client's scheduled dispatch
  if name == "state" then
    self._state = (...)
  end
  local cb = self.cbs["on_" .. name]
  if not cb then
    return
  end
  local args = { ... }
  local sched = self.spec.schedule
  if sched then
    sched(function()
      cb(unpack(args))
    end)
  else
    cb(unpack(args))
  end
end

-- ---------------------------------------------------------------------------
-- Harness: one build() → {s, sl spies, user spies, actions}.
-- ---------------------------------------------------------------------------

local function count_order(s, name)
  local n = 0
  for _, x in ipairs(s.order) do
    if x == name then
      n = n + 1
    end
  end
  return n
end

local function count_client(c, name)
  local n = 0
  for _, x in ipairs(c.calls) do
    if x == name then
      n = n + 1
    end
  end
  return n
end

local function build(over)
  over = over or {}
  local s = new_state(over)
  s.lines = over.lines or { "hello world" }
  s.cursor = over.cursor or { 1, 11 }
  s.tick = over.tick or 1
  s.order = {}
  s.clients = {}
  s.warnings = {}
  s.api = make_api(s)
  s.vim = make_mock_vim(s)
  s.splice_deps = make_splice_deps(s)
  local sl = {}
  for _, name in ipairs({ "on_state", "on_listening", "on_finishing", "on_ended", "on_loss", "on_error" }) do
    sl[name] = function(...)
      sl[name .. "_args"] = { ... }
    end
  end
  local user = {
    starts = {}, ends = {}, losses = {}, errors = {}, refusals = {},
  }
  function user.on_start(gen)
    user.starts[#user.starts + 1] = gen
  end

  function user.on_end(reason, recoverable)
    user.ends[#user.ends + 1] = { reason, recoverable }
  end

  function user.on_loss(reason)
    user.losses[#user.losses + 1] = reason
  end

  function user.on_error(code)
    user.errors[#user.errors + 1] = code
  end

  function user.on_refused(reason)
    user.refusals[#user.refusals + 1] = reason
  end

  local actions = actions_mod.new({
    vim = s.vim,
    api = s.api,
    client_factory = function(spec)
      local c = new_fake_client(s, spec)
      local real_cancel, real_lost = c.cancel, c.lost
      c.cancel = function(self) -- ORDER log: cancel frames on the same timeline as detach
        s.order[#s.order + 1] = "cancel"
        return real_cancel(self)
      end
      c.lost = function(self)
        s.order[#s.order + 1] = "lost"
        return real_lost(self)
      end
      return c
    end,
    socket_path = over.socket_path or function()
      return "/run/user/1000/voice-typing/control.sock"
    end,
    splice_deps = s.splice_deps,
    statusline_callbacks = function()
      return sl
    end,
    vocabulary_profile = over.vocabulary_profile, -- P1.M1.T4.S1: reach actions.lua's normaliser
    indicator = over.indicator, -- P1.M1.T4.S1: fake indicator for the production fan-out proof
    warn = function(msg)
      s.warnings[#s.warnings + 1] = msg
    end,
    callbacks = user,
    client_deps = { schedule = s.vim.schedule },
  })
  return s, sl, user, actions
end

-- ---------------------------------------------------------------------------
-- 1. refusal / no arm
-- ---------------------------------------------------------------------------

case("refusal_no_arm", function()
  local s, sl, user, actions = build({ mode = "n" })
  eq(actions.start(), false, "start refuses in normal mode")
  eq(#s.clients, 0, "client_factory never called on refusal")
  eq(#user.refusals, 1, "on_refused fired once")
  eq(user.refusals[1], "unsupported_mode", "exact pin_target reason")
  eq(#s.warnings, 1, "one refusal warning")
  ok(s.warnings[1]:find("unsupported_mode", 1, true) ~= nil, "warning carries the reason")
  ok(sl.on_state_args == nil and sl.on_listening_args == nil, "statusline untouched on refusal")
end)

-- ---------------------------------------------------------------------------
-- 2. one exact verified edit + ACK
-- ---------------------------------------------------------------------------

case("one_verified_edit_and_ack", function()
  local s, sl, user, actions = build()
  eq(actions.start(), true, "start pins + arms")
  local c = s.clients[1]
  eq(c.ctx, "hello world", "client started with the pinned seed text")
  c:emit("listening", false, "none")
  flush(s)
  ok(sl.on_listening_args ~= nil, "statusline on_listening fired")
  c:emit("offer", { seq = 1, text = " and more" })
  flush(s)
  eq(count_order(s, "set_text"), 1, "exactly ONE set_text")
  eq(#c.acks, 1, "exactly ONE ack")
  eq(c.acks[1], 1, "acked seq 1")
  -- §C padding: left neighbor "d" is a word char → the splice pads left.
  eq(s.lines[1], "hello world  and more", "byte-exact spliced line")
  eq(s.cursor[2], 21, "caret lands after the inserted payload")
  eq(#user.starts, 1, "on_start fired")
  eq(user.starts[1], 1, "on_start generation 1")
  eq(#s.warnings, 0, "no warnings on a clean applied splice")
end)

-- ---------------------------------------------------------------------------
-- 3. Stop-in-flight keeps the pin; the drain offer still splices + ACKs
-- ---------------------------------------------------------------------------

case("stop_in_flight", function()
  local s, _, user, actions = build()
  actions.start()
  local c = s.clients[1]
  c:emit("offer", { seq = 1, text = " and more" })
  flush(s)
  eq(actions.stop(), true, "stop accepted")
  eq(count_client(c, "lost"), 0, "stop writes no lost frame")
  eq(count_client(c, "cancel"), 0, "stop writes no cancel frame")
  eq(count_order(s, "detach"), 0, "stop does NOT detach the guard")
  eq(actions.state().pinned, true, "target STILL pinned through stop")
  c:emit("offer", { seq = 2, text = " tail" }) -- the drain offer
  flush(s)
  eq(#c.acks, 2, "drain offer ACKed (2 total)")
  eq(c.acks[2], 2, "drain ack seq 2")
  eq(s.lines[1], "hello world  and more  tail", "drain offer spliced byte-exact")
  c:emit("state", "ended")
  c:emit("ended", "stopped", false)
  flush(s)
  eq(actions.state().phase, "ended", "phase ended")
  eq(actions.state().pinned, false, "released after ended")
  eq(#user.ends, 1, "on_end fired once")
  eq(user.ends[1][1], "stopped", "on_end reason")
  eq(user.ends[1][2], false, "on_end recoverable=false")
  eq(#s.warnings, 0, "NO recovery warning when recoverable=false")
end)

-- ---------------------------------------------------------------------------
-- 4. Cancel: detach BEFORE the cancel frame; once; late offers inert
-- ---------------------------------------------------------------------------

case("cancel_once_detach_first", function()
  local s, _, _, actions = build()
  actions.start()
  local c = s.clients[1]
  eq(actions.cancel(), true, "cancel accepted")
  eq(s.order[1], "attach", "pin attached first")
  eq(s.order[2], "detach", "guard detached BEFORE the cancel frame")
  eq(s.order[3], "cancel", "cancel frame written after the detach")
  eq(#s.order, 3, "exactly one terminal sequence")
  eq(actions.cancel(), false, "second cancel refused")
  eq(count_client(c, "cancel"), 1, "still exactly ONE cancel frame")
  c:emit("offer", { seq = 2, text = " late" })
  flush(s)
  eq(count_order(s, "set_text"), 0, "late offer never splices")
  eq(#c.acks, 0, "late offer never acks")
  eq(s.lines[1], "hello world", "buffer untouched by the late offer")
end)

-- ---------------------------------------------------------------------------
-- 5. Lost via target invalidation: one frame; cancel afterwards is a no-op
-- ---------------------------------------------------------------------------

case("lost_once_then_cancel_noop", function()
  local s, sl, user, actions = build()
  actions.start()
  local c = s.clients[1]
  s.mode = "n" -- the user leaves Insert
  fire_autocmd(s, "ModeChanged") -- the guard's mode observer → revoke("mode_change")
  flush(s)
  eq(count_order(s, "lost"), 1, "exactly ONE lost frame")
  ok(sl.on_loss_args == nil, "statusline loss not yet dispatched")
  c:emit("state", "lost") -- the client's terminal-loss notification (real: _revoke)
  c:emit("loss", "mode_change")
  flush(s)
  ok(sl.on_loss_args ~= nil, "statusline on_loss fired")
  eq(#user.losses, 1, "user on_loss fired")
  eq(user.losses[1], "mode_change", "loss reason forwarded")
  eq(actions.cancel(), false, "cancel after a guard-initiated revoke is a no-op")
  eq(count_client(c, "cancel"), 0, "NO cancel frame for the same generation")
  eq(count_order(s, "lost"), 1, "terminal frames per generation == 1")
  eq(actions.state().phase, "ended", "phase ended after the loss")
  eq(actions.state().pinned, false, "released after the loss")
end)

-- ---------------------------------------------------------------------------
-- 6. A stale gen-1 offer held un-flushed never splices against the gen-2 client
-- ---------------------------------------------------------------------------

case("stale_offer_after_restart", function()
  local s, _, user, actions = build()
  actions.start()
  local c1 = s.clients[1]
  c1:emit("offer", { seq = 1, text = " X" }) -- queued, NOT flushed
  eq(actions.cancel(), true, "cancel gen 1")
  c1:emit("state", "ended")
  c1:emit("ended", "cancelled", true)
  eq(actions.start(), true, "restart: generation 2")
  local c2 = s.clients[2]
  eq(actions.state().generation, 2, "generation advanced")
  flush(s) -- NOW the held gen-1 closures run against the gen-2 world
  eq(count_order(s, "set_text"), 0, "stale gen-1 offer never splices")
  eq(#c2.acks, 0, "gen-2 client acked nothing")
  eq(#c1.acks, 0, "gen-1 client acked nothing")
  eq(s.lines[1], "hello world", "buffer unchanged by the stale offer")
  c2:emit("offer", { seq = 1, text = " Y" })
  flush(s)
  eq(#c2.acks, 1, "gen-2 offer acked on c2")
  eq(c2.acks[1], 1, "gen-2 ack seq 1")
  eq(s.lines[1], "hello world  Y", "gen-2 offer spliced normally")
end)

-- ---------------------------------------------------------------------------
-- 7. idempotent / idle-safe teardown
-- ---------------------------------------------------------------------------

case("idempotent_teardown", function()
  local s, _, _, actions = build()
  actions.close() -- idle: no error
  actions.close() -- twice: still no error
  eq(#s.clients, 0, "close when idle creates nothing")
  actions.start()
  local c1 = s.clients[1]
  eq(actions.cancel(), true, "cancel before close")
  actions.close()
  eq(c1.closed, 1, "client closed exactly once")
  eq(count_client(c1, "cancel"), 1, "no extra frames from close")
  actions.close() -- now idle again: no error
  eq(#s.clients, 1, "no new clients from stray closes")
end)

-- ---------------------------------------------------------------------------
-- 8. setup error: socket_path() → nil, reason
-- ---------------------------------------------------------------------------

case("setup_error", function()
  local s, _, user, actions = build({
    socket_path = function()
      return nil, "voice-typing: XDG_RUNTIME_DIR is not set"
    end,
  })
  eq(actions.start(), false, "start refuses on setup error")
  eq(#s.clients, 0, "no client created")
  eq(#s.warnings, 1, "ONE warning")
  ok(s.warnings[1]:find("XDG_RUNTIME_DIR", 1, true) ~= nil, "warning carries the daemon reason")
  eq(#user.refusals, 1, "on_refused fired")
  eq(user.refusals[1], "setup", "refusal reason is setup")
end)

-- ---------------------------------------------------------------------------
-- 9. explicit fan-out: statusline AND user callbacks both see the same events
-- ---------------------------------------------------------------------------

case("explicit_fan_out", function()
  local s, sl, user, actions = build()
  actions.start()
  local c = s.clients[1]
  c:emit("state", "listening")
  c:emit("listening", true, "seeded")
  c:emit("finishing")
  flush(s)
  ok(sl.on_state_args ~= nil and sl.on_state_args[1] == "listening", "sl on_state same args")
  ok(sl.on_listening_args ~= nil and sl.on_listening_args[1] == true and sl.on_listening_args[2] == "seeded",
    "sl on_listening same args")
  ok(sl.on_finishing_args ~= nil, "sl on_finishing fired")
  c:emit("ended", "stopped", true)
  flush(s)
  ok(sl.on_ended_args ~= nil and sl.on_ended_args[1] == "stopped" and sl.on_ended_args[2] == true,
    "sl on_ended same args")
  eq(#user.ends, 1, "user on_end same event")
  eq(user.ends[1][1], "stopped", "user on_end reason matches")
  eq(user.ends[1][2], true, "user on_end recoverable matches")
  actions.start() -- generation 2 for loss
  local c2 = s.clients[2]
  c2:emit("state", "lost")
  c2:emit("loss", "replaced")
  flush(s)
  ok(sl.on_loss_args ~= nil and sl.on_loss_args[1] == "replaced", "sl on_loss same args")
  eq(user.losses[1], "replaced", "user on_loss same args")
  actions.start() -- generation 3 for error
  local c3 = s.clients[3]
  c3:emit("state", "failed")
  c3:emit("error", "connect:ECONNREFUSED")
  flush(s)
  ok(sl.on_error_args ~= nil and sl.on_error_args[1] == "connect:ECONNREFUSED", "sl on_error same args")
  eq(user.errors[1], "connect:ECONNREFUSED", "user on_error same args")
end)

-- ---------------------------------------------------------------------------
-- 10. conditional warnings: recovery hint ONLY when an offer was seen; no transcript
-- ---------------------------------------------------------------------------

case("conditional_warnings", function()
  local s, _, user, actions = build()
  actions.start()
  local c = s.clients[1]
  c:emit("state", "lost")
  c:emit("loss", "mode_change")
  flush(s) -- no offers seen this generation
  eq(#user.losses, 1, "loss recorded")
  eq(#s.warnings, 0, "no recover hint without a seen offer")
  eq(actions.start(), true, "restart generation 2")
  local c2 = s.clients[2]
  c2:emit("offer", { seq = 1, text = " alpha" })
  flush(s)
  c2:emit("state", "ended")
  c2:emit("ended", "timeout", true)
  flush(s)
  eq(#s.warnings, 1, "exactly ONE warning when text may be in flight")
  ok(s.warnings[1]:find("voicectl recover", 1, true) ~= nil, "hint names voicectl recover")
  ok(s.warnings[1]:find("hello", 1, true) == nil, "no transcript text in the warning")
  ok(s.warnings[1]:find("alpha", 1, true) == nil, "no offer text in the warning")
end)

-- ---------------------------------------------------------------------------
-- 11. state() phases + generation + toggle.dispatcher compatibility
-- ---------------------------------------------------------------------------

case("state_and_toggle_compat", function()
  local s, _, _, actions = build()
  local st = actions.state()
  eq(st.phase, "idle", "idle phase")
  eq(st.generation, 0, "generation 0")
  eq(st.pinned, false, "not pinned")
  eq(actions.start(), true, "start")
  eq(actions.state().phase, "connecting", "connecting after start")
  eq(actions.state().pinned, true, "pinned after start")
  eq(actions.state().generation, 1, "generation 1")
  local c1 = s.clients[1]
  c1:emit("state", "listening")
  flush(s)
  eq(actions.state().phase, "listening", "listening")
  eq(actions.stop(), true, "stop")
  eq(actions.state().phase, "finishing", "finishing after stop")
  c1:emit("ended", "stopped", false)
  flush(s)
  eq(actions.state().phase, "ended", "ended")
  eq(actions.state().generation, 1, "same generation after end")
  eq(actions.start(), true, "restart")
  eq(actions.state().generation, 2, "generation incremented across restart")
  local c2 = s.clients[2]
  c2:emit("state", "listening")
  flush(s)
  local dispatch = toggle.dispatcher(actions)
  dispatch()
  eq(count_client(c2, "stop"), 1, "dispatcher called stop() on a listening phase")
  actions.close()
  eq(actions.state().phase, "idle", "idle after close")
  dispatch()
  eq(#s.clients, 3, "dispatcher called start() on idle (new client)")
end)

-- ---------------------------------------------------------------------------
-- 12. daemon-authoritative end warnings (P1.M1.T4.S1): the ended frame's recoverable flag is
--     the retention truth (zero-offer drain after T2.S2; shutdown is always false after T3.S1).
-- ---------------------------------------------------------------------------

case("authoritative_zero_offer_target_loss_is_recoverable", function()
  local s, _, user, actions = build()
  actions.start()
  local c = s.clients[1]
  c:emit("state", "ended")
  c:emit("ended", "target_lost", true) -- the T2.S2 drain: retained, ZERO offers seen
  flush(s)
  eq(#s.warnings, 1, "exactly ONE warning for a zero-offer recoverable loss")
  ok(s.warnings[1]:find("Start again here", 1, true) ~= nil, "loss notice present")
  ok(s.warnings[1]:find("voicectl recover", 1, true) ~= nil, "command present despite zero offers")
  ok(s.warnings[1]:find(s.clients[1]:id(), 1, true) ~= nil, "command carries THIS session's id")
  eq(#user.ends, 1, "on_end once")
  eq(user.ends[1][1], "target_lost", "reason")
  eq(user.ends[1][2], true, "recoverable")
end)

case("authoritative_zero_offer_target_loss_not_recoverable_still_warns", function()
  local s, _, user, actions = build()
  actions.start()
  local c = s.clients[1]
  c:emit("state", "ended")
  c:emit("ended", "target_lost", false) -- nothing in flight, nothing retained
  flush(s)
  eq(#s.warnings, 1, "target loss is NEVER silent")
  ok(s.warnings[1]:find("Start again here", 1, true) ~= nil, "loss notice present")
  ok(s.warnings[1]:find("voicectl recover", 1, true) == nil, "no command when nothing is recoverable")
  eq(user.ends[1][2], false, "recoverable=false passed through")
end)

case("shutdown_notice_has_no_command_and_no_unapplied_claim", function()
  local s, _, user, actions = build()
  actions.start()
  local c = s.clients[1]
  c:emit("offer", { seq = 1, text = " words" }) -- an offer WAS seen (the old code would hint)
  flush(s)
  c:emit("state", "ended")
  c:emit("ended", "shutdown", false) -- T3.S1: always false
  flush(s)
  eq(#s.warnings, 1, "exactly ONE shutdown warning")
  ok(s.warnings[1]:find("shut down", 1, true) ~= nil, "explains the shutdown")
  ok(s.warnings[1]:find("voicectl recover", 1, true) == nil, "no recovery command at shutdown")
  ok(s.warnings[1]:find("not recoverable", 1, true) ~= nil, "says recovery is unavailable")
  ok(s.warnings[1]:find("definitely", 1, true) == nil, "no 'definitely unapplied' claim")
  eq(#user.ends, 1, "on_end once")
  eq(user.ends[1][1], "shutdown", "reason")
  eq(user.ends[1][2], false, "recoverable")
  -- exactly-once: a duplicate terminal frame changes nothing
  c:emit("ended", "shutdown", false)
  flush(s)
  eq(#s.warnings, 1, "no second warning")
  eq(#user.ends, 1, "no second on_end")
end)

case("shutdown_wins_over_a_stale_recoverable_flag", function()
  local s, _, _, actions = build() -- defensive: a pre-T3.S1 daemon sends recoverable:true
  actions.start()
  local c = s.clients[1]
  c:emit("state", "ended")
  c:emit("ended", "shutdown", true)
  flush(s)
  eq(#s.warnings, 1, "one warning")
  ok(s.warnings[1]:find("voicectl recover", 1, true) == nil, "shutdown NEVER prints a command")
end)

case("transport_loss_with_zero_offers_stays_silent_and_distinct", function()
  local s, _, user, actions = build() -- the unchanged transport-local path (on_loss)
  actions.start()
  local c = s.clients[1]
  c:emit("state", "lost")
  c:emit("loss", "mode_change")
  flush(s)
  eq(#s.warnings, 0, "uncertain transport loss: no retention claim, no warning")
  eq(#user.losses, 1, "on_loss fired")
  eq(#user.ends, 0, "on_end NOT fired for transport loss")
  eq(actions.state().reason, "mode_change", "reason recorded")
end)

-- ---------------------------------------------------------------------------
-- 13. vocabulary_profile fans out on listening (P1.M1.T4.S1): the normalised profile rides
--     BOTH sinks (statusline + indicator) as on_listening's THIRD argument; invalid values
--     warn ONCE, never ride the spec, and fan out nil.
-- ---------------------------------------------------------------------------

case("vocabulary_profile_fans_out_on_listening", function()
  for _, v in ipairs({ "default", "off", "linux" }) do
    local s, sl, _, a = build({ vocabulary_profile = v }) -- ONE table; no s.sl
    a.start()
    local c = s.clients[1]
    eq(c.spec.vocabulary_profile, v, "spec carries " .. v) -- sent on the wire
    c:emit("listening", true, "seeded")
    flush(s)
    eq(sl.on_listening_args[3], v, "statusline sees " .. v)
  end
  local s, sl, _, a = build() -- unset
  a.start()
  s.clients[1]:emit("listening", true, "seeded")
  flush(s)
  eq(sl.on_listening_args[3], nil, "unset → nil")
  for _, bad in ipairs({ 42, "", "   " }) do -- invalid
    local s2, sl2, _, a2 = build({ vocabulary_profile = bad })
    a2.start()
    eq(s2.clients[1].spec.vocabulary_profile, nil, "invalid never sent")
    eq(#s2.warnings, 1, "ONE ignored warning")
    ok(s2.warnings[1]:find("vocabulary_profile", 1, true) ~= nil, "fixed words")
    s2.clients[1]:emit("listening", true, "seeded")
    flush(s2)
    eq(sl2.on_listening_args[3], nil, "invalid → nil profile")
  end
  -- PRODUCTION WIRING: a fake indicator receives the profile through actions.lua
  local ind = { args = nil }
  ind.client_callbacks = function() return { on_listening = function(...) ind.args = { ... } end } end
  local s3, _, _, a3 = build({ vocabulary_profile = "linux", indicator = ind })
  a3.start()
  s3.clients[1]:emit("listening", true, "seeded")
  flush(s3)
  ok(ind.args ~= nil, "indicator on_listening FIRED (the ind. fan-out exists)")
  eq(ind.args[3], "linux", "indicator receives the requested profile")
end)

-- ---------------------------------------------------------------------------
-- Report (ui_test style)
-- ---------------------------------------------------------------------------

if T.nfail == 0 then
  print(string.format("actions_test: ALL GREEN (%d pass, 0 fail)", T.pass))
  vim.api.nvim_command("qa!")
else
  io.write(string.format("actions_test: %d FAILURES, %d passed\n", T.nfail, T.pass))
  vim.api.nvim_command("1cq!")
end

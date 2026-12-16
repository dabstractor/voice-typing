-- tests/ui_test.lua — S5 UI tripwire suite (P1.M2.T2.S5).
--
-- STATIC — every lua/voice_typing/*.lua is scanned (as text, after stripping
--   line comments so attribution prose is exempt) for the do-not-adopt token
--   list (research §0): child processes, downloads, timers, buffer edits,
--   register paste, file reads, reference checkout paths. Pre-existing seams
--   are allowed per-file (client/transport new_timer, splice nvim_buf_set_text)
--   and the allow-list is itself asserted to match the tree. The flat layout is
--   enforced (run.sh Level 1 globs lua/voice_typing/*.lua only).
-- DYNAMIC — a scripted v1 session over a REAL client.lua with a fake pipe, a
--   QUEUEING scheduler and counting fake timers proves: the phase sequence and
--   render strings, redraw ONLY on a changed string, zero extra timers vs a
--   no-callback control run, and zero process/file/require calls during the
--   session. Cancel drops the late final; lease loss and setup rejection clear
--   the label and record S4 surfaces. NO daemon, NO PTY, NO real socket.
-- TOGGLE — dispatcher Start/Stop laws (never cancel), opt-in-only mappings,
--   <Plug>VoiceTypingToggle in n AND i, loud config errors, clean unregister.
-- REAL — guarded runtime case: proves the
--   %{v:lua.require'voice_typing.statusline'.render()} statusline form renders
--   the label and that the highlight groups resolve (nvim ≥ 0.10).
--
-- Run (run.sh Level 2d, or directly):
--   timeout 60 nvim --headless -u NONE -i NONE -n -S tests/ui_test.lua
-- Exits 0 green; 1 with the failing case named. Watchdog: 45 s (AGENTS.md).

-- Watchdog: a wedged suite can never hang the runner.
vim.defer_fn(function()
  io.write("WATCHDOG: ui suite exceeded 45s — failing\n")
  vim.api.nvim_command("1cq!")
end, 45000)

local here = debug.getinfo(1, "S").source:sub(2):match("^(.*/)") or "./"
package.path = here .. "../lua/?.lua;" .. here .. "../lua/?/init.lua;" .. package.path

local statusline = require("voice_typing.statusline")
local toggle = require("voice_typing.toggle")
local Client = require("voice_typing.client")
local indicator = require("voice_typing.indicator")

local T = { pass = 0, nfail = 0 }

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
    io.write(string.format("FAIL %s — got %s, want %s\n",
      tostring(label), vim.inspect(got), vim.inspect(want)))
  end
end

local function case(name, fn)
  local ok_case, err = pcall(fn)
  if not ok_case then
    T.nfail = T.nfail + 1
    io.write("FAIL " .. tostring(name) .. " — errored: " .. tostring(err) .. "\n")
  end
end

local function jenc(obj)
  return vim.json.encode(obj)
end

-- ===========================================================================
-- STATIC SCAN — the do-not-adopt tripwire (research §0 token table)
-- ===========================================================================

do
  local FORBIDDEN = {
    { pat = "jobstart", name = "jobstart" },
    { pat = "vim%.system", name = "vim.system" },
    { pat = "io%.popen", name = "io.popen" },
    { pat = "os%.execute", name = "os.execute" },
    { pat = "vim%.fn%.system", name = "vim.fn.system" },
    { pat = "download", name = "download" },
    { pat = "curl", name = "curl" },
    { pat = "wget", name = "wget" },
    { pat = "huggingface", name = "huggingface" },
    { pat = "new_timer", name = "new_timer" },
    { pat = "defer_fn", name = "defer_fn" },
    { pat = "nvim_buf_set_text", name = "nvim_buf_set_text" },
    { pat = "nvim_buf_set_lines", name = "nvim_buf_set_lines" },
    { pat = "nvim_put", name = "nvim_put" },
    { pat = "feedkeys", name = "feedkeys" },
    { pat = "normal!", name = "normal!" },
    { pat = "startinsert", name = "startinsert" },
    { pat = "stopinsert", name = "stopinsert" },
    { pat = "setreg", name = "setreg" },
    { pat = "clipboard", name = "clipboard" },
    { pat = '"%+', name = 'register "+' },
    { pat = '"%*', name = 'register "*' },
    { pat = "io%.open", name = "io.open" },
    { pat = "readfile", name = "readfile" },
    { pat = "/home/dustin", name = "reference checkout path" },
    { pat = "whisper%-stream", name = "whisper-stream" },
    { pat = 'require%s*["\']whisper', name = 'require"whisper…" (bare)' },
    { pat = 'require%s*%(["\']whisper', name = 'require("whisper…")' },
    { pat = "%f[%w]whisper%.nvim", name = "whisper.nvim in code" },
  }

  -- Pre-existing seams recorded at Task 0 (grep of the whole tree; asserted
  -- against reality below, so a stale entry fails loudly rather than hiding).
  local ALLOW = {
    ["client.lua"] = { new_timer = true },
    ["transport.lua"] = { new_timer = true },
    ["splice.lua"] = { nvim_buf_set_text = true },
  }

  -- Strip line comments: "--" to EOL when at line start or preceded by
  -- whitespace (attribution headers are prose; `a--b` in code is not a comment).
  local function strip_comments(text)
    local out = {}
    for _, line in ipairs(vim.split(text, "\n", { plain = true })) do
      local stripped, pos = line, 1
      while true do
        local s, e = stripped:find("--", pos, true)
        if not s then
          break
        end
        local prev = s > 1 and stripped:sub(s - 1, s - 1) or ""
        if prev == "" or prev:match("%s") then
          stripped = stripped:sub(1, s - 1)
          break
        end
        pos = e + 1
      end
      out[#out + 1] = stripped
    end
    return table.concat(out, "\n")
  end

  local function read_lua(path)
    local fh = io.open(path, "r")
    assert(fh, "cannot read " .. path)
    local text = fh:read("*a")
    fh:close()
    return text
  end

  case("static: lua/voice_typing/*.lua clean of do-not-adopt tokens", function()
    local uv = vim.uv or vim.loop
    local dir = here .. "../lua/voice_typing"
    local scandir, derr = uv.fs_scandir(dir)
    assert(scandir, "cannot scan " .. dir .. ": " .. tostring(derr))
    local files = {}
    while true do
      local name, ftype = uv.fs_scandir_next(scandir)
      if not name then
        break
      end
      if ftype == "directory" then
        ok(false, "lua/voice_typing must stay flat (Level 1 globs *.lua) — found dir " .. name)
      elseif ftype == "file" and name:match("%.lua$") then
        files[#files + 1] = name
      end
    end
    table.sort(files)
    ok(#files >= 9, "scan covers the module set (>=9 files)", #files)
    for _, fname in ipairs(files) do
      local code = strip_comments(read_lua(dir .. "/" .. fname))
      local bad = nil
      for _, tok in ipairs(FORBIDDEN) do
        if code:find(tok.pat) then
          local allowed = ALLOW[fname] and ALLOW[fname][tok.name]
          if allowed then
            ok(true, fname .. ": allowed pre-existing seam — " .. tok.name)
          else
            bad = tok.name
          end
          break
        end
      end
      if bad then
        ok(false, fname .. " contains forbidden token: " .. bad)
      else
        ok(true, fname .. " clean (" .. #FORBIDDEN .. " tokens)")
      end
    end
  end)

  case("static: allow-list matches the tree (stale entries fail)", function()
    local probes = {
      { f = "client.lua", tok = "new_timer", want = true },
      { f = "transport.lua", tok = "new_timer", want = true },
      { f = "splice.lua", tok = "nvim_buf_set_text", want = true },
      { f = "hotkey.lua", tok = "startinsert", want = false },
      { f = "hotkey.lua", tok = "stopinsert", want = false },
      { f = "toggle.lua", tok = "startinsert", want = false },
      { f = "indicator.lua", tok = "new_timer", want = false },
      { f = "indicator.lua", tok = "nvim_buf_set_text", want = false },
      { f = "statusline.lua", tok = "new_timer", want = false },
      { f = "toggle.lua", tok = "new_timer", want = false },
      { f = "statusline.lua", tok = "nvim_buf_set_text", want = false },
      { f = "toggle.lua", tok = "nvim_buf_set_text", want = false },
      { f = "statusline.lua", tok = "whisper", want = false },
      { f = "toggle.lua", tok = "whisper", want = false },
    }
    for _, p in ipairs(probes) do
      local text = strip_comments(read_lua(here .. "../lua/voice_typing/" .. p.f))
      eq(text:find(p.tok, 1, true) ~= nil, p.want, p.f .. " contains " .. p.tok .. " (in code)" )
    end
  end)
end

-- ===========================================================================
-- DYNAMIC — scripted v1 session over a REAL client.lua (hermetic fakes)
-- ===========================================================================

local function fake_timers()
  local live, seq = {}, 0
  local t = { set_count = 0, clear_count = 0 }
  function t.set_timer(ms, fn)
    seq = seq + 1
    t.set_count = t.set_count + 1
    local h = { id = seq, ms = ms, fn = fn }
    live[h] = true
    return h
  end
  function t.clear_timer(h)
    if h then
      live[h] = nil
    end
    t.clear_count = t.clear_count + 1
  end
  function t.fire(h)
    if h and live[h] then
      live[h] = nil -- one-shot: firing disarms
      h.fn()
    end
  end
  function t.armed(h)
    return h ~= nil and live[h] == true
  end
  return t
end

local function fake_scheduler()
  local q = {}
  local t = {}
  function t.schedule(fn)
    q[#q + 1] = fn
  end
  function t.flush()
    while #q > 0 do
      (table.remove(q, 1))()
    end
  end
  function t.pending()
    return #q
  end
  return t
end

local function fake_transport()
  local t = { writes = {}, close_count = 0, handlers = nil }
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
  function t:close()
    self.close_count = self.close_count + 1
  end
  function t:feed(line)
    self.handlers.on_frame(line)
  end
  return t
end

local function build(cbs)
  local ft = fake_transport()
  local timers = fake_timers()
  local sched = fake_scheduler()
  local client = Client.new({
    transport_factory = function()
      return ft
    end,
    path = "voice-typing-s5-fake.sock", -- fake; never touched
    schedule = sched.schedule,
    set_timer = timers.set_timer,
    clear_timer = timers.clear_timer,
    callbacks = cbs,
  })
  return {
    client = client,
    ft = ft,
    timers = timers,
    sched = sched,
    start_ok = function(ctx)
      local started = client:start(ctx or "ctx")
      sched.flush()
      return started
    end,
    feed = function(obj)
      ft:feed(jenc(obj))
      sched.flush()
    end,
    feed_raw = function(line)
      ft:feed(line)
      sched.flush()
    end,
  }
end

-- Runtime hermeticity spies: while armed, ANY process spawn / file read /
-- whisper require fails the case naming itself. Armed ONLY around the dynamic
-- module execution (the static scan above legitimately reads files).
local spy = nil
local function arm_spies()
  spy = {
    io_open = 0, io_lines = 0, io_popen = 0, os_execute = 0,
    dofile = 0, loadfile = 0, readfile = 0, whisper_require = 0,
  }
  local io_open, io_lines, io_popen = io.open, io.lines, io.popen
  local os_execute, g_dofile, g_loadfile, g_require = os.execute, dofile, loadfile, require
  spy._restore = function()
    io.open, io.lines, io.popen = io_open, io_lines, io_popen
    os.execute = os_execute
    dofile, loadfile, require = g_dofile, g_loadfile, g_require
  end
  local fake_fh = {
    close = function() end,
    read = function() return nil end,
    lines = function() return function() return nil end end,
    write = function() return true end,
    seek = function() return 0 end,
  }
  io.open = function(...)
    spy.io_open = spy.io_open + 1
    return fake_fh
  end
  io.lines = function(...)
    spy.io_lines = spy.io_lines + 1
    return function() return nil end
  end
  io.popen = function(...)
    spy.io_popen = spy.io_popen + 1
    return fake_fh
  end
  os.execute = function(...)
    spy.os_execute = spy.os_execute + 1
    return true
  end
  dofile = function(...)
    spy.dofile = spy.dofile + 1
  end
  loadfile = function(...)
    spy.loadfile = spy.loadfile + 1
    return nil, "spied"
  end
  require = function(name)
    if tostring(name):find("whisper", 1, true) then
      spy.whisper_require = spy.whisper_require + 1
      error("forbidden require: " .. tostring(name))
    end
    return g_require(name)
  end
end

local function disarm_spies(label)
  assert(spy, "spies not armed")
  for k, v in pairs(spy) do
    if k:sub(1, 1) ~= "_" then
      eq(v, 0, label .. ": zero " .. k .. " calls")
    end
  end
  spy._restore()
  spy = nil
end

case("dynamic: scripted session — phases, renders, redraws, timers", function()
  local redraws, events = {}, {}
  local ind
  ind = statusline.new({
    redraw = function()
      redraws[#redraws + 1] = ind:render()
    end,
  })
  local raw = ind:client_callbacks()
  ok(raw.on_offer == nil, "client_callbacks has NO on_offer (transcript never reaches the UI)")
  local KINDS = {
    on_state = "state", on_listening = "listening", on_finishing = "finishing",
    on_ended = "ended", on_loss = "loss", on_error = "error", on_offer = "offer",
  }
  local cbs = {}
  for k, fn in pairs(raw) do
    cbs[k] = function(a, b)
      events[#events + 1] = { KINDS[k] or k, a, b }
      fn(a, b)
    end
  end
  cbs.on_offer = function(offer) -- test-only spy: proves wire delivery w/o UI text
    events[#events + 1] = { "offer", offer.seq, offer.text }
  end

  arm_spies()
  local env_ok, env_err = pcall(function()
    local env = build(cbs)
    ok(env.start_ok("hello world") == true, "start returns true when idle")
    env.feed({ event = "starting", id = env.client:id() }) -- handshake confirm: no callback
    env.feed({ event = "listening", id = env.client:id(), context_seeded = true })
    env.feed({ event = "final", id = env.client:id(), seq = 1, text = "TRANSCRIPT-MARKER" })
    env.client:stop()
    env.sched.flush()
    env.feed({ event = "ended", id = env.client:id(), reason = "stopped", recoverable = false })
  end)
  if not env_ok then
    ok(false, "scripted session errored: " .. tostring(env_err))
  end
  disarm_spies("scripted session")

  local kinds, states = {}, {}
  for _, e in ipairs(events) do
    kinds[#kinds + 1] = e[1]
    if e[1] == "state" then
      states[#states + 1] = e[2]
    end
  end
  eq(table.concat(kinds, ","),
    "state,state,state,listening,offer,state,state,ended",
    "callback sequence: 5 states + listening + offer + ended")
  eq(table.concat(states, ","),
    "connecting,starting,listening,finishing,ended",
    "state sequence (Critical #8)")

  eq(#redraws, 4, "redraw exactly on each DISTINCT render string (4 changes)")
  eq(redraws[1], "🎤 Starting", "connecting/starting → Starting")
  eq(redraws[2], "🎤 Listening", "listening → Listening")
  eq(redraws[3], "🎤 Finishing", "finishing → Finishing")
  eq(redraws[4], "", "ended → cleared")

  eq(ind.phase, "ended", "final phase ended")
  eq(ind:render(), "", "final render empty")
  ok(ind:render():find("TRANSCRIPT-MARKER", 1, true) == nil, "no transcript text ever rendered")
  eq(ind.last_end.kind, "ended", "last_end.kind")
  eq(ind.last_end.reason, "stopped", "last_end.reason")
  eq(ind.last_end.recoverable, false, "last_end.recoverable")
  eq(ind.last_context.seeded, true, "last_context.seeded")
  ok(ind.last_error == nil, "clean end leaves last_error nil")
end)

case("dynamic: cancel drops the late final and clears", function()
  local redraws, offers = {}, 0
  local ind
  ind = statusline.new({
    redraw = function()
      redraws[#redraws + 1] = ind:render()
    end,
  })
  local cbs = {}
  for k, fn in pairs(ind:client_callbacks()) do
    cbs[k] = fn
  end
  cbs.on_offer = function()
    offers = offers + 1
  end
  arm_spies()
  local env_ok, env_err = pcall(function()
    local env = build(cbs)
    env.start_ok("ctx")
    env.feed({ event = "listening", id = env.client:id(), context_seeded = true })
    env.client:cancel() -- v1 cancel ENDS the session (PRD §4.8.1 B) — never "keep listening"
    env.sched.flush()
    ok(env.client:state() == "finishing", "cancel moves to finishing")
    env.feed({ event = "final", id = env.client:id(), seq = 1, text = "LATE" })
    ok(env.client:state() == "finishing", "late final does not revive the session")
    env.feed({ event = "ended", id = env.client:id(), reason = "cancelled", recoverable = false })
  end)
  if not env_ok then
    ok(false, "cancel session errored: " .. tostring(env_err))
  end
  disarm_spies("cancel path")

  eq(offers, 0, "no offer delivered after cancel (late final dropped)")
  eq(#redraws, 4, "redraws: Starting, Listening, Finishing, clear")
  eq(ind.phase, "ended", "phase ended after cancelled end")
  eq(ind.last_end.reason, "cancelled", "last_end.reason = cancelled")
  eq(ind:render(), "", "render clears on cancelled end")
end)

case("dynamic: lease loss clears the label, records kind=loss", function()
  local redraws = {}
  local ind
  ind = statusline.new({
    redraw = function()
      redraws[#redraws + 1] = ind:render()
    end,
  })
  arm_spies()
  local env_ok, env_err = pcall(function()
    local env = build(ind:client_callbacks())
    env.start_ok("ctx")
    env.timers.fire(env.client._timers.lease)
    env.sched.flush()
  end)
  if not env_ok then
    ok(false, "loss session errored: " .. tostring(env_err))
  end
  disarm_spies("loss path")

  eq(#redraws, 2, "redraws: Starting then clear")
  eq(ind.phase, "loss", "phase loss")
  eq(ind.last_end.kind, "loss", "last_end.kind = loss")
  eq(ind:render(), "", "render clears on loss")
end)

case("dynamic: setup rejection (busy) → failed + last_error", function()
  local ind = statusline.new({ redraw = function() end })
  arm_spies()
  local env_ok, env_err = pcall(function()
    local env = build(ind:client_callbacks())
    ok(env.start_ok("ctx") == true, "start accepted")
    env.feed_raw(jenc({ ok = false, error = "busy" }))
  end)
  if not env_ok then
    ok(false, "reject session errored: " .. tostring(env_err))
  end
  disarm_spies("reject path")

  eq(ind.phase, "failed", "phase failed")
  eq(ind.last_error, "busy", "last_error = busy (S4 surface)")
  ok(ind.last_end == nil, "a setup rejection is not a session end")
  eq(ind:render(), "", "render clears on failure")
end)

case("dynamic: zero extra timers vs a no-callback control run", function()
  local function drive(cbs)
    local env = build(cbs)
    env.start_ok("ctx")
    env.feed({ event = "listening", id = env.client:id(), context_seeded = false, context_reason = "empty" })
    env.feed({ event = "pong", id = env.client:id() })
    env.feed({ event = "final", id = env.client:id(), seq = 1, text = "t" })
    env.client:stop()
    env.sched.flush()
    env.feed({ event = "ended", id = env.client:id(), reason = "stopped", recoverable = false })
    return env.timers.set_count, env.timers.clear_count
  end
  local noop = {}
  for _, k in ipairs({ "on_state", "on_listening", "on_finishing", "on_ended", "on_loss", "on_error" }) do
    noop[k] = function() end
  end
  local ind = statusline.new({ redraw = function() end })
  arm_spies()
  local s1, c1 = drive(ind:client_callbacks())
  local s2, c2 = drive(noop)
  disarm_spies("timer control")
  ok(s1 > 0, "control run armed client timers")
  eq(s1, s2, "set_timer count identical to the no-callback control (UI adds none)")
  eq(c1, c2, "clear_timer count identical to the no-callback control")
end)

case("callbacks: listening without a seed records the context reason", function()
  local ind = statusline.new({ redraw = function() end })
  local cbs = ind:client_callbacks()
  cbs.on_state("listening")
  cbs.on_listening(false, "empty")
  eq(ind.phase, "listening", "phase listening")
  eq(ind.last_context.seeded, false, "seeded=false recorded")
  eq(ind.last_context.reason, "empty", "context reason recorded for S4")
end)

case("unit: set_phase redraws only on a CHANGED render string", function()
  local redraws = 0
  local ind = statusline.new({ redraw = function() redraws = redraws + 1 end })
  eq(ind:render(), "", "idle renders empty")
  ind:set_phase("starting")
  eq(redraws, 1, "redraw on first change")
  ind:set_phase("starting")
  eq(redraws, 1, "no redraw when the string is unchanged")
  ind:set_phase("listening")
  ind:set_phase("listening")
  ind:set_phase("finishing")
  eq(redraws, 3, "redraw per distinct change")
  ind:set_phase("ended")
  eq(redraws, 4, "redraw on clear")
  eq(ind:render(), "", "ended renders empty")
  ind:set_phase("failed", { err = "busy" })
  eq(ind.last_error, "busy", "last_error recorded via detail")
  eq(redraws, 4, "failed renders empty → no redraw")
  eq(ind:statusline(), "", "statusline empty at idle/failed")
  ind:reset()
  eq(ind:render(), "", "reset back to idle")
  ok(ind.last_error == nil, "reset clears last_error")
  ok(ind.last_end == nil and ind.last_context == nil, "reset clears S4 surfaces")
  ind:set_phase("starting")
  ok(ind:active() == true, "active during starting")
  ind:set_phase("loss")
  ok(ind:active() == false, "inactive after loss")
  ind:set_phase("listening")
  local s = ind:statusline()
  ok(s:find("VoiceTypingListening", 1, true) ~= nil, "statusline carries the hl group", s)
  ok(s:find("Listening", 1, true) ~= nil, "statusline carries the label")
  ok(s:sub(-2) == "%*", "statusline ends with %*")
end)

-- ===========================================================================
-- TOGGLE — dispatcher + opt-in mappings + <Plug>
-- ===========================================================================

case("toggle: dispatcher Start/Stop only, never cancel", function()
  local calls
  local function mk_actions(state_fn)
    calls = {}
    return {
      start = function() calls[#calls + 1] = "start" end,
      stop = function() calls[#calls + 1] = "stop" end,
      cancel = function() calls[#calls + 1] = "cancel" end,
      state = state_fn,
    }
  end
  for _, p in ipairs({ "idle", "ended", "loss", "failed" }) do
    local a = mk_actions(function() return p end)
    toggle.dispatcher(a)()
    eq(calls[1], "start", "phase " .. p .. " → start")
    ok(#calls == 1, "exactly one action dispatched for " .. p)
  end
  do
    local a = mk_actions(function() return nil end) -- no session yet
    toggle.dispatcher(a)()
    eq(calls[1], "start", "nil state → start")
  end
  for _, p in ipairs({ "starting", "listening", "finishing" }) do
    local a = mk_actions(function() return p end)
    toggle.dispatcher(a)()
    eq(calls[1], "stop", "phase " .. p .. " → stop")
    ok(#calls == 1, "exactly one action dispatched for " .. p)
  end
  do
    local a = mk_actions(function() return { phase = "listening" } end)
    toggle.dispatcher(a)()
    eq(calls[1], "stop", "{phase=} state table → stop")
    a = mk_actions(function() return { phase = "idle" } end)
    toggle.dispatcher(a)()
    eq(calls[1], "start", "{phase=idle} state table → start")
  end
  -- cancel is in the actions surface ONLY to prove it is never dispatched
  local a = mk_actions(function() return "listening" end)
  toggle.dispatcher(a)()
  ok(vim.tbl_contains(calls, "cancel") == false, "cancel NEVER dispatched")
end)

case("toggle: register binds EXACTLY the supplied mappings", function()
  local a = { start = function() end, stop = function() end, state = function() return "idle" end }
  local function vtmaps(mode)
    local out = 0
    for _, m in ipairs(vim.api.nvim_get_keymap(mode)) do
      local l = m.lhs:lower()
      if l:find("voicetyping", 1, true) and not l:find("<plug", 1, true) then
        out = out + 1
      end
    end
    return out
  end
  eq(#toggle.register(a, nil), 0, "register(actions, nil) binds nothing")
  eq(#toggle.register(a, {}), 0, "register(actions, {}) binds nothing")
  eq(vtmaps("n"), 0, "no default binding in n")
  eq(vtmaps("i"), 0, "no default binding in i")

  local bound = toggle.register(a, { { mode = "i", lhs = "<C-g>" } })
  eq(#bound, 1, "one mapping registered")
  eq(bound[1].mode, "i", "registered mode")
  eq(bound[1].lhs, "<C-g>", "registered lhs")
  local found, silent, desc = 0, nil, nil
  for _, m in ipairs(vim.api.nvim_get_keymap("i")) do
    if m.lhs:lower() == "<c-g>" then
      found = found + 1
      silent = m.silent
      desc = m.desc
    end
  end
  eq(found, 1, "exactly the supplied lhs is bound in i")
  eq(silent, 1, "mapping is silent")
  ok(desc == "Voice typing: start/stop dictation", "default desc set", desc)
  toggle.unregister(bound)
  eq(vtmaps("i"), 0, "unregister removes the mapping")

  ok(not pcall(toggle.register, a, { { mode = "t", lhs = "x" } }), "invalid mode errors loudly")
  ok(not pcall(toggle.register, a, { { mode = "i", lhs = "" } }), "empty lhs errors loudly")
  ok(not pcall(toggle.register, a, { { lhs = "<C-x>" } }), "missing mode errors loudly")
  eq(vtmaps("i"), 0, "failed registrations bind nothing")
end)

case("toggle: <Plug>VoiceTypingToggle defined in n AND i; user binds via remap", function()
  local a = { start = function() end, stop = function() end, state = function() return "idle" end }
  ok(toggle.register_plug(a) == true, "register_plug returns true")
  local function plug_in(mode)
    for _, m in ipairs(vim.api.nvim_get_keymap(mode)) do
      if m.lhs == "<Plug>VoiceTypingToggle" then
        return true
      end
    end
    return false
  end
  ok(plug_in("n"), "<Plug>VoiceTypingToggle exists in n")
  ok(plug_in("i"), "<Plug>VoiceTypingToggle exists in i (per-mode plugs!)")

  vim.keymap.set("i", "<C-g>", "<Plug>VoiceTypingToggle", { remap = true })
  local via = vim.fn.maparg("<C-g>", "i", false, true)
  ok(type(via) == "table" and tostring(via.rhs or ""):find("VoiceTypingToggle", 1, true) ~= nil,
    "user inoremap rhs targets <Plug>VoiceTypingToggle", vim.inspect(via and via.rhs or via))
  vim.keymap.del("i", "<C-g>")

  for _, mode in ipairs({ "n", "i" }) do
    for _, m in ipairs(vim.api.nvim_get_keymap(mode)) do
      local l = m.lhs:lower()
      if l:find("voicetyping", 1, true) then
        ok(l:find("<plug", 1, true) ~= nil,
          "every VoiceTyping lhs is a <Plug> (" .. mode .. ")", m.lhs)
      end
    end
  end
end)

-- ===========================================================================
-- GUARDED REAL RUNTIME — the %{v:lua…} statusline form (nvim ≥ 0.10)
-- ===========================================================================

case("real: %{v:lua…render()} renders the label; highlight groups resolve", function()
  if not vim or not vim.api then
    io.write("SKIP real-runtime case: not under nvim\n")
    return
  end
  local sl = require("voice_typing.statusline")
  local d = sl.default()
  d:reset()
  local idle = vim.api.nvim_eval_statusline("%{v:lua.require'voice_typing.statusline'.render()}", {}).str
  eq(idle, "", "v:lua render is empty at idle")
  d:client_callbacks().on_state("listening")
  local live = vim.api.nvim_eval_statusline("%{v:lua.require'voice_typing.statusline'.render()}", {}).str
  ok(live:find("Listening", 1, true) ~= nil, "v:lua render shows Listening", live)
  local rich = vim.api.nvim_eval_statusline(sl.statusline(), {}).str
  ok(rich:find("Listening", 1, true) ~= nil, "statusline() form shows Listening", rich)
  for _, name in ipairs({ "VoiceTypingStarting", "VoiceTypingListening", "VoiceTypingFinishing" }) do
    ok(pcall(vim.api.nvim_get_hl, 0, { name = name }), "hl group resolves: " .. name)
  end
  d:client_callbacks().on_state("ended")
  d:client_callbacks().on_ended("stopped", false)
  eq(vim.api.nvim_eval_statusline("%{v:lua.require'voice_typing.statusline'.render()}", {}).str,
    "", "v:lua render clears on ended")
  d:reset()
end)

-- ---------------------------------------------------------------------------
-- 12. the caret badge carries the REQUESTED vocabulary profile (P1.M1.T4.S1):
--     "🎤 listening · vocab:<p>" ONLY when set; unset stays byte-identical
--     (the partial_test/ui_test:442 law). Real extmarks in a scratch buffer —
--     the partial_test.lua recipe. HL groups untouched.
-- ---------------------------------------------------------------------------

case("dynamic: indicator badge vocab suffix is conditional and cleared on ended", function()
  local NS = vim.api.nvim_create_namespace("voice_typing.indicator")
  local function badge_text(buf)
    local marks = vim.api.nvim_buf_get_extmarks(buf, NS, 0, -1, { details = true })
    if #marks == 0 then
      return nil
    end
    return marks[1][4].virt_text[1][1]
  end
  local buf = vim.api.nvim_create_buf(true, false)
  vim.api.nvim_buf_set_lines(buf, 0, -1, false, { "alpha beta" })
  local win = vim.api.nvim_get_current_win()
  vim.api.nvim_win_set_buf(win, buf)
  vim.api.nvim_win_set_cursor(win, { 1, 6 })
  local ind = indicator.new()
  local cbs = ind:client_callbacks()
  -- UNSET baseline: byte-identical to the pre-§4.11 badge.
  ind:pinned({ buf = buf, win = win, row = 1, col = 6 })
  cbs.on_state("listening")
  eq(badge_text(buf), "🎤 listening", "unset: the badge is byte-identical")
  -- SET: the profile arrives via on_listening's 3rd arg (actions.lua's production fan-out).
  cbs.on_listening(true, "seeded", "linux")
  eq(badge_text(buf), "🎤 listening · vocab:linux", "set: the badge carries the requested profile")
  -- a later state render keeps the suffix (order-independent).
  cbs.on_state("listening")
  eq(badge_text(buf), "🎤 listening · vocab:linux", "a later state render keeps the suffix")
  -- ended clears it: a later session never shows a stale profile.
  cbs.on_state("ended")
  ind:pinned({ buf = buf, win = win, row = 1, col = 6 })
  cbs.on_state("listening")
  eq(badge_text(buf), "🎤 listening", "ended: the stale profile is gone")
end)

-- ===========================================================================

if T.nfail == 0 then
  print(string.format("ui_test: ALL GREEN (%d pass, 0 fail)", T.pass))
  vim.api.nvim_command("qa!")
else
  io.write(string.format("ui_test: %d FAILURES, %d passed\n", T.nfail, T.pass))
  vim.api.nvim_command("1cq!")
end

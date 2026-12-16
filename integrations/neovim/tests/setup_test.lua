-- tests/setup_test.lua — Level 2f (P1.M3.T2.S2, BUG-004): setup(opts), the
-- :VoiceTyping command, the opt-in <Plug> hooks and teardown/ownership.
-- FAKES ONLY for the controller's deps (client_factory frame recorder +
-- phase dial, socket_path stub, warn recorder, lifecycle recorders); the
-- REAL headless vim.api carries the registrations themselves (keymaps,
-- user command, augroup) — that is the surface under test.
--
-- Run (run.sh Level 2f, or directly):
--   timeout 60 nvim --headless -u NONE -i NONE -n -S tests/setup_test.lua
-- Exits 0 green; 1 with the failing case named.

-- Watchdog: a wedged suite can never hang the runner.
vim.defer_fn(function()
  io.write("WATCHDOG: setup suite exceeded 45s — failing\n")
  vim.api.nvim_command("1cq!")
end, 45000)

local here = debug.getinfo(1, "S").source:sub(2):match("^(.*/)") or "./"
package.path = here .. "../lua/?.lua;" .. here .. "../lua/?/init.lua;" .. package.path

local vt = require("voice_typing")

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
    io.write(string.format("FAIL %s — got %s, want %s\n", tostring(label),
      vim.inspect(got), vim.inspect(want)))
  end
end

-- Order lists compare by content, not table identity.
local function eqs(got, want_csv, label)
  eq(table.concat(got or {}, ","), want_csv, label)
end

local function case(name, fn)
  local ok_case, err = pcall(fn)
  if not ok_case then
    T.nfail = T.nfail + 1
    io.write("FAIL " .. tostring(name) .. " — errored: " .. tostring(err) .. "\n")
  end
end

-- ---------------------------------------------------------------------------
-- The world: fake deps + a fresh real-api slate per case
-- ---------------------------------------------------------------------------

local PLUGS = {
  { mode = "n", lhs = "<Plug>VoiceTypingToggle" },
  { mode = "i", lhs = "<Plug>VoiceTypingToggle" },
  { mode = "n", lhs = "<Plug>VoiceTypingStart" },
  { mode = "i", lhs = "<Plug>VoiceTypingStart" },
  { mode = "n", lhs = "<Plug>VoiceTypingStop" },
  { mode = "i", lhs = "<Plug>VoiceTypingStop" },
  { mode = "n", lhs = "<Plug>VoiceTypingCancel" },
  { mode = "i", lhs = "<Plug>VoiceTypingCancel" },
}

local function new_world()
  local s = {
    clients = {}, -- per-generation fake clients, in factory order
    order = {},   -- global start/stop/cancel order across entry points
    warnings = {},
    notifies = {},
    user = { starts = 0, ends = {}, losses = 0, errors = 0, refusals = {} },
    phase = "idle", -- the fake client phase dial
    fire_ended_on_stop = false,
    foreign_ran = false,
    real_notify = nil,
  }
  return s
end

-- An api facade that reports INSERT mode to the pin (everything else is the
-- real nvim API, so the guard pins/attaches to the real headless buffer).
local function insert_api()
  local facade = setmetatable({}, { __index = vim.api })
  facade.nvim_get_mode = function()
    return { mode = "i", blocking = false }
  end
  return facade
end

-- The pin's context seed reads rows [0, row): with the caret on buffer line 1
-- (row 0) that row range is EMPTY — put a real second line under the caret so
-- capture_seed has a caret row to prefix (works around target.lua:166's
-- line-1-caret edge; the buffer must hold ≥2 lines before any start()).
local function caret_on_line2()
  vim.api.nvim_buf_set_lines(0, 0, -1, true, { "alpha", "beta" })
  vim.api.nvim_win_set_cursor(0, { 2, 0 })
end

local function make_factory(s)
  return function(spec)
    local n = #s.clients + 1
    local c
    c = {
      n = n,
      spec = spec,
      frames = {},
      acks = {},
      closed = 0,
      _phase = "idle",
      id = function()
        return "fake-" .. n
      end,
      state = function()
        return c._phase
      end,
      start = function(_, seed)
        c.frames[#c.frames + 1] = { "start", seed }
        c._phase = "listening"
        s.order[#s.order + 1] = "start"
        return true
      end,
      stop = function()
        c.frames[#c.frames + 1] = { "stop" }
        c._phase = "finishing"
        s.order[#s.order + 1] = "stop"
        if s.fire_ended_on_stop and c.spec.callbacks.on_ended then
          c.spec.callbacks.on_ended("stop", false)
        end
      end,
      cancel = function()
        c.frames[#c.frames + 1] = { "cancel" }
        c._phase = "finishing"
        s.order[#s.order + 1] = "cancel"
      end,
      lost = function()
        c.frames[#c.frames + 1] = { "lost" }
        c._phase = "finishing"
      end,
      close = function()
        c.closed = c.closed + 1
        c.frames[#c.frames + 1] = { "close" }
      end,
      ack = function(_, seq)
        c.acks[#c.acks + 1] = seq
        return true
      end,
    }
    s.clients[n] = c
    return c
  end
end

local function do_setup(s, opts)
  opts = opts or {}
  opts.deps = vim.tbl_deep_extend("force", {
    socket_path = function()
      return "/run/user/0/voice-typing/control.sock" -- stub: never contacted
    end,
    client_factory = make_factory(s),
    warn = function(m)
      s.warnings[#s.warnings + 1] = m
    end,
    callbacks = {
      on_start = function()
        s.user.starts = s.user.starts + 1
      end,
      on_end = function(reason)
        s.user.ends[#s.user.ends + 1] = reason
      end,
      on_loss = function()
        s.user.losses = s.user.losses + 1
      end,
      on_error = function()
        s.user.errors = s.user.errors + 1
      end,
      on_refused = function(reason)
        s.user.refusals[#s.user.refusals + 1] = reason
      end,
    },
  }, opts.deps or {})
  return vt.setup(opts)
end

local function stub_notify(s)
  s.real_notify = vim.notify
  vim.notify = function(msg, level, _)
    s.notifies[#s.notifies + 1] = { msg = tostring(msg), level = level }
  end
end

-- Wipe every surface a case may have touched (teardown + foreign leftovers).
local function fresh(s)
  if s.real_notify then
    vim.notify = s.real_notify
    s.real_notify = nil
  end
  vt.teardown()
  pcall(vim.api.nvim_del_user_command, "VoiceTyping")
  for _, m in ipairs({ { "n", "<M-z>" }, { "n", "<M-s>" }, { "i", "<M-d>" } }) do
    pcall(vim.keymap.del, m[1], m[2])
  end
end

local function plug_in(mode, lhs)
  return vim.fn.maparg(lhs, mode) ~= ""
end

local function foreign_vt_lhs()
  local out = {}
  for _, mode in ipairs({ "n", "i" }) do
    for _, m in ipairs(vim.api.nvim_get_keymap(mode)) do
      local l = m.lhs:lower()
      if l:find("voicetyping", 1, true) and not l:find("<plug>", 1, true) then
        out[#out + 1] = mode .. ":" .. m.lhs
      end
    end
  end
  return out
end

local function plug_callback(mode, lhs)
  local def = vim.fn.maparg(lhs, mode, false, true)
  local cb = type(def) == "table" and def.callback or nil
  if type(cb) ~= "function" then
    error("no Lua callback on " .. mode .. " " .. lhs .. ": " .. vim.inspect(def))
  end
  return cb
end

-- ---------------------------------------------------------------------------
-- Case 1 — setup({}): one command, four plugs × n+i, NO default key
-- ---------------------------------------------------------------------------
case("default_surface", function()
  local s = new_world()
  fresh(s)
  do_setup(s)
  ok(vim.api.nvim_get_commands({}).VoiceTyping ~= nil, ":VoiceTyping registered")
  for _, p in ipairs(PLUGS) do
    ok(plug_in(p.mode, p.lhs), p.mode .. " " .. p.lhs .. " defined")
  end
  eq(#foreign_vt_lhs(), 0, "no non-<Plug> VoiceTyping lhs bound by setup({})")
  fresh(s)
end)

-- ---------------------------------------------------------------------------
-- Case 2 — idempotence: setup ×2 keeps ONE command, single maps, ONE
-- VimLeavePre handler; firing it closes an active session exactly once
-- ---------------------------------------------------------------------------
case("idempotent_setup", function()
  local s = new_world()
  fresh(s)
  caret_on_line2()
  do_setup(s, { deps = { api = insert_api() } })
  do_setup(s, { deps = { api = insert_api() } }) -- re-setup = teardown + rebuild
  ok(vim.api.nvim_get_commands({}).VoiceTyping ~= nil, "one :VoiceTyping after re-setup")
  for _, p in ipairs(PLUGS) do
    local n = 0
    for _, m in ipairs(vim.api.nvim_get_keymap(p.mode)) do
      if m.lhs == p.lhs then
        n = n + 1
      end
    end
    eq(n, 1, "single map entry: " .. p.mode .. " " .. p.lhs)
  end
  local ac = vim.api.nvim_get_autocmds({ group = "VoiceTypingSetup" })
  eq(#ac, 1, "exactly one VimLeavePre handler (recreated, never stacked)")
  eq(ac[1].event, "VimLeavePre", "the handler is VimLeavePre")
  eq(vt.start(), true, "start (insert-facade pin)")
  ac[1].callback() -- fire the hook directly (guard's own VimLeavePre stays out of this)
  local c1 = s.clients[1]
  eq(c1.closed, 1, "close() ran exactly once")
  ac[1].callback()
  eq(c1.closed, 1, "close() is idempotent")
  fresh(s)
end)

-- ---------------------------------------------------------------------------
-- Case 3 — foreign :VoiceTyping: never clobbered, survives teardown
-- ---------------------------------------------------------------------------
case("foreign_command_survives", function()
  local s = new_world()
  fresh(s)
  stub_notify(s)
  vim.api.nvim_create_user_command("VoiceTyping", function()
    s.foreign_ran = true
  end, { nargs = 1, force = true })
  -- VT-005: the ownership probe below is EXPECTED to fail (E174) — that is the
  -- detection mechanism — but the failure must be handled QUIETLY: pcall through
  -- a Lua closure, so nvim's error printer never emits "E174: Command already
  -- exists" into a green gate (or a user's screen). Pin both halves.
  local errmsg_before = vim.v.errmsg
  do_setup(s)
  eq(vim.v.errmsg, errmsg_before,
    "no editor error text leaks from the expected E174 (VT-005)")
  local warned = false
  for _, w in ipairs(s.warnings) do
    if w:find("already defined elsewhere", 1, true) then
      warned = true
    end
  end
  ok(warned, "ONE warning about the foreign command (not overriding)")
  vim.cmd("VoiceTyping start")
  ok(s.foreign_ran, "the foreign handler runs — ours was never installed")
  eq(#s.clients, 0, "our controller untouched by the foreign command")
  vt.teardown()
  ok(vim.api.nvim_get_commands({}).VoiceTyping ~= nil,
    "foreign :VoiceTyping survives teardown")
  fresh(s)
end)

-- ---------------------------------------------------------------------------
-- Case 4 — foreign user mapping survives teardown; owned mappings do not
-- ---------------------------------------------------------------------------
case("foreign_mapping_survives", function()
  local s = new_world()
  fresh(s)
  vim.keymap.set("n", "<M-z>", function() end, { desc = "foreign" })
  do_setup(s, { mappings = { { mode = "n", lhs = "<M-s>", desc = "vt toggle" } } })
  ok(plug_in("n", "<M-s>") or vim.fn.maparg("<M-s>", "n") ~= "",
    "owned user mapping bound")
  vt.teardown()
  eq(vim.fn.maparg("<M-s>", "n"), "", "owned mapping removed by teardown")
  ok(vim.fn.maparg("<M-z>", "n") ~= "", "FOREIGN mapping <M-z> survives teardown")
  for _, p in ipairs(PLUGS) do
    ok(not plug_in(p.mode, p.lhs), "plug removed: " .. p.mode .. " " .. p.lhs)
  end
  fresh(s)
end)

-- ---------------------------------------------------------------------------
-- Case 5 — :VoiceTyping start from Normal (headless mode = "n") refuses
-- visibly; client_factory never called
-- ---------------------------------------------------------------------------
case("normal_start_refuses", function()
  local s = new_world()
  fresh(s)
  stub_notify(s)
  do_setup(s) -- REAL api: headless mode is "n"
  vim.cmd("VoiceTyping start")
  eq(#s.clients, 0, "client_factory NOT called on refusal")
  eq(#s.user.refusals, 1, "on_refused fired once")
  eq(s.user.refusals[1], "unsupported_mode", "the pin_target reason")
  local warned = false
  for _, w in ipairs(s.warnings) do
    if w:find("start refused", 1, true) then
      warned = true
    end
  end
  ok(warned, "the refusal warning is visible")
  fresh(s)
end)

-- ---------------------------------------------------------------------------
-- Case 6 — bogus arg → usage notice, no controller call; start/stop/cancel
-- all reach the SAME controller, in order
-- ---------------------------------------------------------------------------
case("command_routes_to_one_controller", function()
  local s = new_world()
  fresh(s)
  caret_on_line2()
  stub_notify(s)
  do_setup(s, { deps = { api = insert_api() } })
  vim.cmd("VoiceTyping bogus")
  eq(#s.notifies, 1, "usage notice for a bogus arg")
  ok(s.notifies[1].msg:find("usage: VoiceTyping start|stop|cancel", 1, true) ~= nil,
    "the notice says the usage")
  eq(#s.order, 0, "no controller call on a bogus arg")
  vim.cmd("VoiceTyping start")
  vim.cmd("VoiceTyping stop")
  vim.cmd("VoiceTyping cancel")
  eqs(s.order, "start,stop,cancel", "exact routing order")
  eq(#s.clients, 1, "all three verbs hit the SAME controller/generation")
  vim.cmd("VoiceTyping start ") -- trailing whitespace must still route (args are trimmed)
  eqs(s.order, "start,stop,cancel,start", "whitespace-padded arg routes")
  eq(#s.clients, 2, "start after a cancelled generation pins a fresh one")
  fresh(s)
end)

-- ---------------------------------------------------------------------------
-- Case 7 — Insert-safe Stop: the i-mode plug is a LUA callback → frame is
-- "stop", never "lost"; invoking it does not touch the mode
-- ---------------------------------------------------------------------------
case("insert_safe_stop_plug", function()
  local s = new_world()
  fresh(s)
  caret_on_line2()
  do_setup(s, { deps = { api = insert_api() } })
  eq(vt.start(), true, "active session for the stop")
  eq(s.clients[1]._phase, "listening", "fake client listening")
  local cb = plug_callback("i", "<Plug>VoiceTypingStop")
  local mode_before = vim.api.nvim_get_mode().mode
  cb()
  local saw_stop, saw_lost = false, false
  for _, f in ipairs(s.clients[1].frames) do
    if f[1] == "stop" then
      saw_stop = true
    end
    if f[1] == "lost" then
      saw_lost = true
    end
  end
  ok(saw_stop, "the i-mode Stop plug sends stop")
  ok(not saw_lost, "the i-mode Stop plug NEVER sends lost")
  eq(vim.api.nvim_get_mode().mode, mode_before, "mode unchanged by the callback")
  ok(plug_in("i", "<Plug>VoiceTypingCancel"), "i-mode Cancel plug exists")
  fresh(s)
end)

-- ---------------------------------------------------------------------------
-- Case 8 — re-setup over an ACTIVE target: old gen stop → close, new start
-- pins a fresh generation, the old on_offer closure never splices (gen-2
-- acks == 0, buffer untouched)
-- ---------------------------------------------------------------------------
case("rearm_over_active_stale_closure", function()
  local s = new_world()
  fresh(s)
  s.fire_ended_on_stop = true
  caret_on_line2()
  do_setup(s, { deps = { api = insert_api() } })
  eq(vt.start(), true, "old generation live")
  local c1 = s.clients[1]
  do_setup(s, { deps = { api = insert_api() } }) -- re-setup over the active gen
  local stop_i, close_i
  for i, f in ipairs(c1.frames) do
    if f[1] == "stop" then
      stop_i = i
    end
    if f[1] == "close" then
      close_i = i
    end
  end
  ok(stop_i ~= nil and close_i ~= nil and stop_i < close_i,
    "old generation received stop then close", vim.inspect(c1.frames))
  eq(c1.closed, 1, "old client closed exactly once")
  eq(vt.start(), true, "new generation starts")
  local c2 = s.clients[2]
  eq(c2._phase, "listening", "fresh generation listening")
  -- The OLD generation's on_offer closure (captured at factory time) must be
  -- inert against the NEW client: no splice, no ack, no buffer change.
  c1.spec.callbacks.on_offer({ seq = 1, text = "stale hello" })
  eq(#c2.acks, 0, "gen-2 acks == 0 — the stale closure never spliced")
  eq(vim.api.nvim_buf_get_lines(0, 0, 1, true)[1], "alpha", "buffer untouched")
  fresh(s)
end)

-- ---------------------------------------------------------------------------
-- Case 9 — M.start/stop/cancel/state before setup error clearly; after,
-- they route to the same controller as the command
-- ---------------------------------------------------------------------------
case("api_requires_setup", function()
  local s = new_world()
  fresh(s)
  for _, fn in ipairs({ vt.start, vt.stop, vt.cancel, vt.state }) do
    local ok_call, err = pcall(fn)
    ok(not ok_call, "errors before setup: " .. tostring(err))
    ok(tostring(err):find("setup", 1, true) ~= nil, "the error names setup")
  end
  caret_on_line2()
  do_setup(s, { deps = { api = insert_api() } })
  eq(vt.start(), true, "vt.start routes to the controller")
  local st = vt.state()
  eq(st.phase, "listening", "vt.state reads the live phase")
  eq(st.generation, 1, "vt.state generation")
  vt.stop()
  vt.cancel()
  eqs(s.order, "start,stop,cancel", "Lua API + one controller")
  fresh(s)
end)

-- ---------------------------------------------------------------------------
-- Case 10 — after teardown: no command (when owned), no plugs, empty augroup,
-- and teardown is safe when idle / never set up
-- ---------------------------------------------------------------------------
case("teardown_removes_owned_only", function()
  local s = new_world()
  fresh(s)
  vt.teardown() -- never set up: safe no-op
  do_setup(s)
  vt.teardown()
  eq(vim.api.nvim_get_commands({}).VoiceTyping, nil, "owned command removed")
  for _, p in ipairs(PLUGS) do
    ok(not plug_in(p.mode, p.lhs), "plug gone: " .. p.mode .. " " .. p.lhs)
  end
  eq(#foreign_vt_lhs(), 0, "no leftover key of ours")
  eq(#vim.api.nvim_get_autocmds({ group = "VoiceTypingSetup" }), 0, "augroup empty")
  vt.teardown() -- idle again: still safe
  ok(true, "teardown idempotent")
  fresh(s)
end)

-- ---------------------------------------------------------------------------
-- Report (ui_test/actions_test style)
-- ---------------------------------------------------------------------------

-- ---------------------------------------------------------------------------
-- Case — vocabulary_profile setting (P1.M4.T5.S1, PRD §4.11)
-- ---------------------------------------------------------------------------
case("vocabulary_profile_setting", function()
  local s = new_world()
  fresh(s)
  caret_on_line2()
  local vt = do_setup(s, { vocabulary_profile = "linux", deps = { api = insert_api() } })
  ok(vt.start() == true, "start with a profile set")
  eq(s.clients[1].spec.vocabulary_profile, "linux", "the client spec carries the profile")
  -- the daemon's one refusal a profile can draw names the USER's own profile, once
  s.clients[1].spec.callbacks.on_error("invalid_request")
  local named = 0
  for _, m in ipairs(s.warnings) do
    if m:find('vocabulary_profile="linux"', 1, true) then
      named = named + 1
    end
  end
  eq(named, 1, "exactly one warning names the configured profile")
  fresh(s)

  -- mis-typed (3): one fixed-words warning at setup, no profile on the spec, dictation works
  local s2 = new_world()
  fresh(s2)
  caret_on_line2()
  local vt2 = do_setup(s2, { vocabulary_profile = 3, deps = { api = insert_api() } })
  ok(vt2.start() == true, "a mis-typed setting never breaks dictation")
  eq(s2.clients[1].spec.vocabulary_profile, nil, "mis-typed profile is never sent")
  local ignored = 0
  for _, m in ipairs(s2.warnings) do
    if m:find("vocabulary_profile", 1, true) then
      ignored = ignored + 1
    end
  end
  eq(ignored, 1, "exactly one warning mentions vocabulary_profile")
  fresh(s2)

  -- empty string: same treatment (never sent, one warning)
  local s3 = new_world()
  fresh(s3)
  caret_on_line2()
  local vt3 = do_setup(s3, { vocabulary_profile = "", deps = { api = insert_api() } })
  ok(vt3.start() == true, "an empty profile setting still starts")
  eq(s3.clients[1].spec.vocabulary_profile, nil, "empty profile is never sent")
  local ignored3 = 0
  for _, m in ipairs(s3.warnings) do
    if m:find("vocabulary_profile", 1, true) then
      ignored3 = ignored3 + 1
    end
  end
  eq(ignored3, 1, "empty setting warns once")
  fresh(s3)

  -- unset: no warning, no key on the spec
  local s4 = new_world()
  fresh(s4)
  caret_on_line2()
  local vt4 = do_setup(s4, { deps = { api = insert_api() } })
  ok(vt4.start() == true, "default start works")
  eq(s4.clients[1].spec.vocabulary_profile, nil, "unset profile: no key on the spec")
  local warned4 = 0
  for _, m in ipairs(s4.warnings) do
    if m:find("vocabulary_profile", 1, true) then
      warned4 = warned4 + 1
    end
  end
  eq(warned4, 0, "unset profile: no warning")
  fresh(s4)
end)

if T.nfail == 0 then
  print(string.format("setup_test: ALL GREEN (%d pass, 0 fail)", T.pass))
  vim.api.nvim_command("qa!")
else
  io.write(string.format("setup_test: %d FAILURES, %d passed\n", T.nfail, T.pass))
  vim.api.nvim_command("1cq!")
end

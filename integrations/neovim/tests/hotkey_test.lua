-- tests/hotkey_test.lua — behavioural suite for the GLOBAL dictation key dispatch
-- (P1.M1.T5.S1, BUG-008). ONE rule everywhere: hotkey() starts a session ONLY in
-- Insert mode; every other mode (Normal included) refuses VISIBLY (WARN), changes
-- nothing, creates no autocmd, and never calls actions.start (PRD §4.8.1 D).
--
-- Hermetic: the global `vim` is STUBBED (api/cmd/notify/schedule/log) over a state
-- table and a fake `actions` (M._actions injection seam, same idiom as actions_test);
-- the REAL hotkey.lua module runs. The REAL vim is captured BEFORE the stub so the
-- suite self-terminates through it (a missed qa! shows as timeout 124 — wrong red).
--
-- Run (run.sh Level 2h, or directly):
--   timeout 60 nvim --headless -u NONE -i NONE -n -S tests/hotkey_test.lua
-- Exits 0 green; 1 with the failing case named.

local real_vim = vim -- captured BEFORE the stub: watchdog + termination run on the REAL vim

-- Watchdog: a wedged suite can never hang the runner.
real_vim.defer_fn(function()
  io.write("WATCHDOG: hotkey suite exceeded 45s — failing\n")
  real_vim.api.nvim_command("1cq!")
end, 45000)

local here = debug.getinfo(1, "S").source:sub(2):match("^(.*/)") or "./"

-- ---------------------------------------------------------------- harness
local T = { pass = 0, nfail = 0 }

local function fail(name, msg)
  T.nfail = T.nfail + 1
  io.write("FAIL: " .. name .. " — " .. tostring(msg) .. "\n")
end

local function ok(cond, name, msg)
  if cond then
    T.pass = T.pass + 1
  else
    fail(name, msg)
  end
end

local function eq(got, want, name)
  ok(got == want, name, "got " .. tostring(got) .. ", want " .. tostring(want))
end

-- A fresh stubbed-vim world per case. CRITICAL #5: vim.cmd and the augroup/autocmd
-- creators FAIL LOUD (record + flag) so a reintroduced pin/startinsert cannot pass.
local function world(mode, phase)
  local s = {
    mode = mode, phase = phase or "idle",
    starts = 0, stops = 0,
    notifies = {},   -- { msg = , level = }
    cmd_calls = {},  -- every vim.cmd call recorded
    augroup_calls = 0, autocmd_calls = 0,
  }
  local stub = {
    api = {
      nvim_get_mode = function() return { mode = s.mode } end,
      nvim_create_augroup = function()
        s.augroup_calls = s.augroup_calls + 1
        error("hotkey.lua must not create an augroup in this dispatch (BUG-008)")
      end,
      nvim_create_autocmd = function()
        s.autocmd_calls = s.autocmd_calls + 1
        error("hotkey.lua must not create an autocmd in this dispatch (BUG-008)")
      end,
    },
    cmd = function(cmd)
      s.cmd_calls[#s.cmd_calls + 1] = cmd
      error("hotkey.lua must not call vim.cmd (startinsert is gone — BUG-008): " .. tostring(cmd))
    end,
    notify = function(msg, level)
      s.notifies[#s.notifies + 1] = { msg = msg, level = level }
    end,
    schedule = function(f) f() end,
    log = { levels = { WARN = 4 } },
  }
  -- Install the stub ONLY around the dispatch call: hotkey.lua reads the GLOBAL vim
  -- lazily inside M.hotkey(), so swapping _G.vim for the call is enough and keeps the
  -- module load (and any load-time vim use) on the real vim.
  return s, stub
end

local real_vim_global = vim
local M
local function load_hotkey()
  M = dofile(here .. "../lua/voice_typing/hotkey.lua")
end

local function with_vim(stub, name, fn)
  _G.vim = stub
  local okcall, err = pcall(fn)
  _G.vim = real_vim_global
  if not okcall then
    fail(name, "dispatch raised: " .. tostring(err))
  end
end

local function fake_actions(s)
  return {
    state = function() return { phase = s.phase } end,
    start = function() s.starts = s.starts + 1; return true end,
    stop = function() s.stops = s.stops + 1 end,
  }
end

load_hotkey()

-- ---------------------------------------------------------------- cases

-- (1) live phase → stop regardless of mode (UNCHANGED behaviour, mode never read)
do
  local s, stub = world("n", "listening")
  M._actions = fake_actions(s)
  with_vim(stub, "live phase stops", function()
    local r = M.hotkey()
    eq(r, "stop", "live phase stops")
    eq(s.stops, 1, "live phase: 1 stop")
    eq(s.starts, 0, "live phase: 0 starts")
    eq(#s.notifies, 0, "live phase: no notify")
  end)
  M._actions = nil
end

-- (2) Insert mode → the controller's own start(); no notify, no vim.cmd
do
  local s, stub = world("i")
  M._actions = fake_actions(s)
  with_vim(stub, "insert mode starts", function()
    local r = M.hotkey()
    eq(r, "start", "insert mode starts")
    eq(s.starts, 1, "insert mode: 1 start")
    eq(#s.notifies, 0, "insert mode: no notify")
    eq(#s.cmd_calls, 0, "insert mode: no vim.cmd")
  end)
  M._actions = nil
end

-- (3) every non-Insert mode refuses VISIBLY: reply code, counters, one WARN
for _, mode in ipairs({ "n", "v", "R", "c" }) do
  local s, stub = world(mode)
  M._actions = fake_actions(s)
  with_vim(stub, "mode " .. mode .. " refuses", function()
    local r = M.hotkey()
    -- CRITICAL #1: the reply string is pinned — ctl.py keys its hint on it.
    eq(r, "refused: unsupported_mode", "mode " .. mode .. ": refusal reply code")
    eq(s.starts, 0, "mode " .. mode .. ": 0 starts")
    eq(s.stops, 0, "mode " .. mode .. ": 0 stops")
    eq(#s.cmd_calls, 0, "mode " .. mode .. ": 0 vim.cmd")
    eq(s.augroup_calls, 0, "mode " .. mode .. ": 0 augroups")
    eq(s.autocmd_calls, 0, "mode " .. mode .. ": 0 autocmds")
    eq(#s.notifies, 1, "mode " .. mode .. ": exactly one notify")
    local n = s.notifies[1] or {}
    ok(type(n.msg) == "string" and n.msg:find("Insert mode only", 1, true) ~= nil,
      "mode " .. mode .. ": WARN says 'Insert mode only'", tostring(n.msg))
    ok(type(n.msg) == "string" and n.msg:find("(now: " .. mode .. ")", 1, true) ~= nil,
      "mode " .. mode .. ": WARN names the mode", tostring(n.msg))
    eq(n.level, stub.log.levels.WARN, "mode " .. mode .. ": WARN level")
  end)
  M._actions = nil
end

-- (3b) not_mounted still refuses (unchanged)
do
  local s, stub = world("i")
  M._actions = nil
  with_vim(stub, "not mounted refuses", function()
    eq(M.hotkey(), "refused: not_mounted", "not mounted refuses")
  end)
end

-- (4) static: the source itself is free of the mode-changing tokens and the pin constant
do
  local f = io.open(here .. "../lua/voice_typing/hotkey.lua", "r")
  local src = f and f:read("*a") or ""
  if f then f:close() end
  ok(src:find("startinsert", 1, true) == nil, "hotkey.lua source: no startinsert")
  ok(src:find("stopinsert", 1, true) == nil, "hotkey.lua source: no stopinsert")
  ok(src:find("PIN_WINDOW_S", 1, true) == nil, "hotkey.lua source: no PIN_WINDOW_S")
end

-- ---------------------------------------------------------------- verdict
if T.nfail > 0 then
  io.write("hotkey_test: " .. T.nfail .. " FAIL, " .. T.pass .. " pass\n")
  real_vim.api.nvim_command("1cq!")
else
  io.write("hotkey_test: ALL GREEN (" .. T.pass .. " pass, 0 fail)\n")
  real_vim.api.nvim_command("qa!")
end

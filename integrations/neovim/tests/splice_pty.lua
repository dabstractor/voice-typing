-- tests/splice_pty.lua — the IN-EDITOR half of the real-runtime Insert/Undo proof
-- (P1.M2.T2.S3 case 33; loaded by tests/pty_undo_probe.py inside a REAL nvim on a
-- PTY with REAL typed keystrokes — nvim_input/feedkeys do NOT produce an honest
-- Insert session, verified; research §1).
--
-- Job: wait for the typed sentinel, then run the REAL splice.apply() twice against
-- the real vim API through a THIN probe guard (the probe proves the SPLICE's edit/
-- undo semantics: byte-exact landing, caret bytes, Insert preserved, the &l:undolevels
-- boundary, tick +1; the guard itself is S2's suite + T10c's fully-wired re-proof),
-- then record the buffer/caret/mode state after each driver-driven Undo keystroke
-- into a JSON results file the driver hands to splice_test.lua for assertion.

local here = debug.getinfo(1, "S").source:sub(2):match("^(.*/)") or "./"
package.path = here .. "../lua/?.lua;" .. package.path

local splice = require("voice_typing.splice")

local results_path = os.getenv("VOICE_SPLICE_PTY_RESULTS") or "/tmp/vt-splice-results.json"
local trig_dir = os.getenv("VOICE_SPLICE_PTY_TRIG") or "/tmp"

local R = {}

local function save()
  vim.fn.writefile({ vim.json.encode(R) }, results_path)
end

local function snap()
  local row, col = unpack(vim.api.nvim_win_get_cursor(0))
  local lines = vim.api.nvim_buf_get_lines(0, row - 1, row, false)
  return {
    line = lines[1] or "",
    caret = { row = row, col = col },
    mode = vim.api.nvim_get_mode().mode,
    tick = vim.api.nvim_buf_get_changedtick(0),
  }
end

-- A THIN probe guard: honest live-state recheck, bracket passthrough, sticky revoke.
-- (NOT a re-implementation of S2's guard — its observers/autocmds/generation law are
-- S2's, proven by target_guard_test.lua and re-qualified by T10c; this probe needs
-- only assert_live/run_own_mutation/revoke over the real vim state.)
local guard = { checkpoint = nil, dead = false, revocation_reason = nil }

function guard:assert_live()
  if self.dead or not self.checkpoint then
    return nil, self.revocation_reason or "not_pinned"
  end
  if vim.api.nvim_get_mode().mode ~= "i" then
    return nil, "mode_change"
  end
  local cp = self.checkpoint
  if vim.api.nvim_buf_get_changedtick(cp.buf) ~= cp.tick then
    return nil, "edit"
  end
  local row, col = unpack(vim.api.nvim_win_get_cursor(0))
  if row ~= cp.row or col ~= cp.col then
    return nil, "caret_move"
  end
  return cp, nil
end

function guard:run_own_mutation(fn)
  local rs = { pcall(fn) }
  if not rs[1] then
    error(rs[2])
  end
  return unpack(rs, 2)
end

function guard:revoke(reason)
  if self.dead then
    return
  end
  self.dead = true
  self.revocation_reason = reason
  self.checkpoint = nil
end

local client = { acked = {} }
function client:ack(seq)
  self.acked[#self.acked + 1] = seq
  return true
end

local function refresh_cp()
  local row, col = unpack(vim.api.nvim_win_get_cursor(0))
  local buf = vim.api.nvim_get_current_buf()
  guard.checkpoint = {
    buf = buf,
    win = vim.api.nvim_get_current_win(),
    row = row,
    col = col,
    tick = vim.api.nvim_buf_get_changedtick(buf),
    mode = "i",
  }
end

local phase = "wait_typed"
local ticks = 0

local function tick()
  ticks = ticks + 1
  if ticks > 400 then -- 40 s at 100 ms: the driver's own watchdog fires first
    R.error = "probe timeout"
    save()
    vim.cmd("qa!")
    return
  end
  local ok_line, line = pcall(function()
    return (vim.api.nvim_buf_get_lines(0, 0, 1, false))[1] or ""
  end)
  if not ok_line then
    save()
    vim.defer_fn(tick, 100)
    return
  end
  if phase == "wait_typed" then
    if line == "pre post USER " and vim.api.nvim_get_mode().mode == "i" then
      R.AFTER_USER = snap()
      refresh_cp()
      local o1 = splice.apply(guard, client, { seq = 1, text = "one " })
      R.SPLICE1 = { outcome = o1, state = snap(), acked = client.acked }
      refresh_cp()
      local o2 = splice.apply(guard, client, { seq = 2, text = "two " })
      R.SPLICE2 = { outcome = o2, state = snap(), acked = client.acked }
      phase = "wait_undo"
      save()
    end
  elseif phase == "wait_undo" then
    local done_all = true
    for i = 1, 3 do
      if R["UNDO" .. i] == nil then
        if vim.fn.filereadable(trig_dir .. "/u" .. i) == 1 then
          R["UNDO" .. i] = snap()
          save()
        else
          done_all = false
        end
      end
    end
    if done_all then
      R.done = true
      save()
      vim.cmd("qa!")
      return
    end
  end
  save()
  vim.defer_fn(tick, 100)
end

vim.defer_fn(tick, 100)

-- integrations/neovim/tests/t10c_wired.lua — the FULLY-WIRED T10c in-editor scenario
-- script (P1.M2.T3.S3; PRD §6 T10c Neovim half).
--
-- This is the ONLY test code inside nvim. It wires the REAL shipped adapter (guard +
-- client + actions + splice + statusline over the real vim.uv pipe to the scripted
-- native-v1 peer tests/pi_t10c_fake_daemon.mjs) in a REAL PTY Insert session and
-- RECORDS evidence as JSON rows in $NVIM_T10C_RESULTS (one JSON object per line,
-- append-only, capped). Every text/caret/mode/tick/statusline fact is read INSIDE the
-- session (nvim_buf_get_lines / nvim_win_get_cursor / nvim_get_mode / changedtick /
-- nvim_eval_statusline) — the PTY byte stream is never scraped (CRITICAL #2).
--
-- It is NOT an adapter module: observation timers/defer_fn chains and the opt-in
-- user-owned mappings below are TEST instrumentation / user config, never adapter
-- behavior (the §4.8.1 E scan covers lua/voice_typing/ only).
--
-- Contract with the runner (tests/nvim_t10c_pty.py):
--   env  NVIM_T10C_RESULTS  append-only JSONL evidence file
--   env  NVIM_T10C_SENTINEL second-window file (pre-created by the runner)
--   argv <draft file>       the unsaved target (pre-populated, never written)
--   rows: boot / isolation / maps_default / maps_optin / sentinel_init / ready /
--         buf (every draft change, deduped) / state (phase transitions) / mode /
--         caret / started / ended / loss_line / refused / error_line / warn /
--         error / summary (VimLeavePre)
--
-- Attribution-neutral: no code borrowed from whisper.nvim lives here; the adapter
-- under test carries its own attribution headers (THIRD_PARTY_NOTICES.md).

local RESULTS = os.getenv("NVIM_T10C_RESULTS")
local SENTINEL = os.getenv("NVIM_T10C_SENTINEL")
if not RESULTS or RESULTS == "" then
  io.stderr.write("t10c_wired: NVIM_T10C_RESULTS is not set\n")
  return
end

-- Locate the adapter on package.path (the script lives in integrations/neovim/tests/).
-- voice_typing is a DIRECTORY module (voice_typing/init.lua) — BOTH ?-templates are
-- required; NVIM_T10C_LUA_DIR (set by the runner) is the deterministic fallback.
local here = debug.getinfo(1, "S").source
if here:sub(1, 1) == "@" then
  here = here:sub(2)
end
here = here:match("^(.*)[/\\]") or "."
local lua_dir = os.getenv("NVIM_T10C_LUA_DIR")
if not lua_dir or lua_dir == "" then
  lua_dir = here .. "/../lua"
end
package.path = lua_dir .. "/?.lua;" .. lua_dir .. "/?/init.lua;" .. package.path

local MAX_ROWS = 512 -- bounded artifact (AGENTS.md; /tmp is RAM)
local row_count = 0
local phase_seen = {}
local warns = {}
local last_warn = nil

local function row(obj)
  if row_count >= MAX_ROWS then
    return
  end
  obj.seq = row_count
  row_count = row_count + 1
  phase_seen[obj.phase or "?"] = true
  local ok, enc = pcall(vim.json.encode, obj)
  if not ok then
    return
  end
  local f = io.open(RESULTS, "a")
  if f then
    f:write(enc, "\n")
    f:close()
  end
end

local function snap()
  local buf = vim.api.nvim_get_current_buf()
  local win = vim.api.nvim_get_current_win()
  local rowi, col = unpack(vim.api.nvim_win_get_cursor(win))
  local text = table.concat(vim.api.nvim_buf_get_lines(buf, 0, -1, false), "\n")
  local sl = ""
  local ok_sl, ev = pcall(vim.api.nvim_eval_statusline, vim.o.statusline, {})
  if ok_sl and type(ev) == "table" then
    sl = ev.str or ""
  end
  return {
    text = text,
    caret = { row = rowi, col = col },
    mode = vim.api.nvim_get_mode().mode,
    tick = vim.api.nvim_buf_get_changedtick(buf),
    statusline = sl,
  }
end

-- ---------------------------------------------------------------------------
-- boot + isolation (F2/F5: the whisper.nvim checkout EXISTS on this machine —
-- absence is proven STRUCTURALLY, never by touching ~/src).
-- ---------------------------------------------------------------------------

local draft = vim.fn.argv(0)
if draft == "" then
  draft = os.getenv("NVIM_T10C_DRAFT") or ""
end
draft = vim.fn.fnamemodify(draft, ":p")
local draft_buf = vim.api.nvim_get_current_buf()
local draft_win = vim.api.nvim_get_current_win()

local v = vim.version()
row({
  phase = "boot",
  pid = vim.fn.getpid(),
  cwd = vim.fn.getcwd(),
  draft = draft,
  sentinel = SENTINEL,
  results = RESULTS,
  nvim_version = string.format("%d.%d.%d", v.major, v.minor, v.patch),
})

local rtp = vim.o.runtimepath
local pp = vim.o.packpath
local whisper_loaded = package.loaded["whisper"] ~= nil
local whisper_require_ok = false
do
  local ok = pcall(require, "whisper")
  whisper_require_ok = ok
end
row({
  phase = "isolation",
  runtimepath_has_whisper = rtp:find("whisper%.nvim", 0) ~= nil or rtp:find("whisper%-nvim", 0) ~= nil,
  packpath_has_whisper = pp:find("whisper%.nvim", 0) ~= nil or pp:find("whisper%-nvim", 0) ~= nil,
  whisper_loaded = whisper_loaded,
  whisper_require_ok = whisper_require_ok,
  clipboard = vim.o.clipboard,
  swapfile = vim.o.swapfile and 1 or 0,
  undofile = vim.o.undofile and 1 or 0,
  backup = vim.o.backup and 1 or 0,
  writebackup = vim.o.writebackup and 1 or 0,
  modified_at_boot = vim.bo.modified,
  buftype = vim.bo.buftype,
  nvim_version = string.format("%d.%d.%d", v.major, v.minor, v.patch),
})

-- ---------------------------------------------------------------------------
-- Second window (isolation target): pre-created sentinel file, own buffer+win,
-- cursor parked at a FIXED position; re-verified byte-identical at summary.
-- ---------------------------------------------------------------------------

local sentinel_info = nil
if SENTINEL and SENTINEL ~= "" then
  local ok = pcall(function()
    vim.cmd("rightbelow vertical split " .. vim.fn.fnameescape(SENTINEL))
    local sbuf = vim.api.nvim_get_current_buf()
    local swin = vim.api.nvim_get_current_win()
    vim.api.nvim_win_set_cursor(swin, { 2, 3 })
    local srow, scol = unpack(vim.api.nvim_win_get_cursor(swin))
    sentinel_info = {
      buf = sbuf,
      win = swin,
      text = vim.api.nvim_buf_get_lines(sbuf, 0, -1, false),
      cursor = { row = srow, col = scol },
    }
    vim.api.nvim_set_current_win(draft_win)
  end)
  if not ok then
    row({ phase = "error", where = "sentinel_split", detail = "split failed" })
  end
end
-- Sentinel change listener: any mutation of the isolation target is named + dated
-- in the evidence (T10c scenario 7: "nothing else touched").
if sentinel_info then
  vim.api.nvim_buf_attach(sentinel_info.buf, false, {
    on_lines = function()
      vim.schedule(function()
        row({
          phase = "sentinel_change",
          text = vim.api.nvim_buf_get_lines(sentinel_info.buf, 0, -1, false),
          mode = vim.api.nvim_get_mode().mode,
          win = vim.api.nvim_get_current_win(),
        })
      end)
      return false
    end,
  })
end
row({
  phase = "sentinel_init",
  ok = sentinel_info ~= nil,
  text = sentinel_info and sentinel_info.text or nil,
  cursor = sentinel_info and sentinel_info.cursor or nil,
})

-- ---------------------------------------------------------------------------
-- Wiring. setup#1 = the DEFAULT surface with NO user mappings (the no-default-
-- bindings scan, CRITICAL #3); setup#2 = the scenario's OWN opt-in user config
-- (the isolated instance's "user": setup{mappings} + two user keymaps onto the
-- <Plug> hooks — there are NO default bindings by law).
-- ---------------------------------------------------------------------------

local vt_ok, vt = pcall(require, "voice_typing")
if not vt_ok then
  row({ phase = "error", where = "require_voice_typing", detail = tostring(vt),
        package_path = package.path })
  return
end

local function record_warn(msg)
  if last_warn == msg then
    return
  end
  last_warn = msg
  warns[#warns + 1] = msg
  row({ phase = "warn", msg = tostring(msg) })
end

local function lifecycle_rows()
  return {
    on_start = function(gen)
      row({ phase = "started", gen = gen })
    end,
    on_end = function(reason, recoverable)
      row({ phase = "ended", reason = reason, recoverable = recoverable })
    end,
    on_loss = function(reason)
      row({ phase = "loss_line", reason = reason })
    end,
    on_error = function(code)
      row({ phase = "error_line", code = code })
    end,
    on_refused = function(reason)
      row({ phase = "refused", reason = reason })
    end,
  }
end

local function shared_deps()
  return { warn = record_warn, callbacks = lifecycle_rows() }
end

-- maparg scan helper: every n/i/v/s lhs whose mapping is voice-typing-related.
local function vt_keymap_facts()
  local facts = {}
  for _, mode in ipairs({ "n", "i", "v", "s" }) do
    local ok, maps = pcall(vim.api.nvim_get_keymap, mode)
    if ok then
      for _, m in ipairs(maps or {}) do
        local lhs = m.lhs or ""
        local desc = m.desc or ""
        if lhs:find("VoiceTyping") or desc:lower():find("voice typing") then
          facts[#facts + 1] = { mode = mode, lhs = lhs }
        end
      end
    end
  end
  return facts
end

local maps_default = nil
do
  local ok, err = pcall(function()
    vt.setup({ deps = shared_deps() }) -- NO mappings: default surface only
    local maps = vt_keymap_facts()
    local cg = {}
    for _, mode in ipairs({ "n", "i", "v" }) do
      cg[mode] = vim.fn.maparg("<C-g>", mode, false, true) ~= nil
          and (vim.fn.maparg("<C-g>", mode, false, true).lhs or "")
          or ""
    end
    maps_default = {
      vt_maps = maps,
      ctrl_g = cg,
      command_exists = vim.api.nvim_get_commands({}).VoiceTyping ~= nil,
      cmd_exists_fn = vim.fn.exists(":VoiceTyping"),
    }
  end)
  if not ok then
    row({ phase = "error", where = "setup_default", detail = tostring(err) })
  end
end
row({
  phase = "maps_default",
  ok = maps_default ~= nil,
  vt_maps = maps_default and maps_default.vt_maps or nil,
  ctrl_g = maps_default and maps_default.ctrl_g or nil,
  command_exists = maps_default and maps_default.command_exists or nil,
  cmd_exists_fn = maps_default and maps_default.cmd_exists_fn or nil,
})

-- setup#2: the user-owned opt-in surface. <M-d> = the setup{mappings} dispatcher
-- (Start when idle, Stop when active); <M-s> = the :VoiceTyping command via <Cmd>
-- (Insert-safe: no mode change, so the guard survives a graceful Stop); <M-x> =
-- the <Plug>VoiceTypingCancel Lua callback (Insert-safe by construction).
do
  local ok, err = pcall(function()
    vt.setup({
      mappings = { { mode = "i", lhs = "<M-d>", desc = "T10c opt-in toggle" } },
      deps = shared_deps(),
    })
    vim.keymap.set("i", "<M-s>", "<Cmd>VoiceTyping stop<CR>", { silent = true })
    vim.keymap.set("i", "<M-x>", "<Plug>VoiceTypingCancel", { remap = true, silent = true })
    -- The documented statusline wiring (user config) so nvim_eval_statusline proves
    -- the label through the REAL statusline engine (F12 checklist line).
    vim.o.statusline = "vt %{v:lua.require'voice_typing.statusline'.render()}"
  end)
  if not ok then
    row({ phase = "error", where = "setup_optin", detail = tostring(err) })
  end
end
do
  local function ma(mode, lhs)
    local ok, m = pcall(vim.fn.maparg, lhs, mode, false, true)
    if not ok or type(m) ~= "table" or (m.lhs or "") == "" then
      return nil
    end
    return { lhs = m.lhs, rhs = tostring(m.rhs or ""), remap = m.remap }
  end
  row({
    phase = "maps_optin",
    m_d = ma("i", "<M-d>"),
    m_s = ma("i", "<M-s>"),
    m_x = ma("i", "<M-x>"),
  })
end

-- ---------------------------------------------------------------------------
-- Observers (test instrumentation — evidence rows, never adapter behavior).
-- ---------------------------------------------------------------------------

-- Buffer snapshots on every draft change (deduped on text+caret+tick); scheduled so
-- the read-back happens AFTER the change completes (the guard's own mechanic).
local last_snap_key = nil
vim.api.nvim_buf_attach(draft_buf, false, {
  on_lines = function()
    vim.schedule(function()
      local s = snap()
      local key = s.text .. "\n" .. s.caret.row .. ":" .. s.caret.col .. ":" .. s.tick
      if key ~= last_snap_key then
        last_snap_key = key
        s.phase = "buf"
        s.draft_buf = draft_buf
        row(s)
      end
    end)
    return false
  end,
})

-- Mode + caret observations (caret-only moves do NOT bump the tick).
local obs_group = vim.api.nvim_create_augroup("VT10cObs", { clear = true })
vim.api.nvim_create_autocmd({ "ModeChanged", "InsertLeave" }, {
  group = obs_group,
  callback = function()
    row({ phase = "mode", mode = vim.api.nvim_get_mode().mode })
  end,
})
local last_caret_key = nil
vim.api.nvim_create_autocmd("CursorMovedI", {
  group = obs_group,
  callback = function()
    local r, c = unpack(vim.api.nvim_win_get_cursor(0))
    local key = r .. ":" .. c
    if key ~= last_caret_key then
      last_caret_key = key
      row({ phase = "caret", caret = { row = r, col = c }, mode = vim.api.nvim_get_mode().mode })
    end
  end,
})

-- State poller (observation cadence, bounded): emits a row on every phase change of
-- the controller, with the mode + the statusline-engine label AT THAT MOMENT (the
-- statusline-in-Insert evidence).
local last_phase = nil
local poll_left = 3000 -- 3000 × 100 ms = 300 s cap
local function poll()
  if poll_left <= 0 then
    return
  end
  poll_left = poll_left - 1
  local ok, st = pcall(function()
    return vt.state()
  end)
  if ok and type(st) == "table" then
    local phase = tostring(st.phase)
    if phase ~= last_phase then
      last_phase = phase
      local s = snap()
      row({
        phase = "state",
        state = phase,
        pinned = st.pinned and true or false,
        generation = st.generation,
        mode = s.mode,
        statusline = s.statusline,
      })
    end
  end
  vim.defer_fn(poll, 100)
end
vim.defer_fn(poll, 100)

-- ---------------------------------------------------------------------------
-- Ready: setup is COMPLETE. Insert is entered by the RUNNER's real `A` keystroke
-- (append-at-EOL: the caret reaches #line through real key processing — with -i
-- NONE nvim opens at {1,0}, win_set_cursor clamps to #line-1 in Normal mode,
-- and :normal! A does not persist Insert). The runner waits for the mode-i row
-- (ModeChanged observer) before typing the draft.
-- ---------------------------------------------------------------------------

row({ phase = "ready", mode = vim.api.nvim_get_mode().mode, draft = draft })

-- ---------------------------------------------------------------------------
-- Summary (VimLeavePre — last row; :qa! is already in flight).
-- ---------------------------------------------------------------------------

vim.api.nvim_create_autocmd("VimLeavePre", {
  group = vim.api.nvim_create_augroup("VT10cSummary", { clear = true }),
  callback = function()
    local s
    do
      local ok, ss = pcall(snap)
      s = ok and ss or {}
    end
    local sent_now = nil
    if sentinel_info then
      local ok, text, cur = pcall(function()
        return vim.api.nvim_buf_get_lines(sentinel_info.buf, 0, -1, false)
      end)
      local okw, winok = pcall(function()
        return vim.api.nvim_win_is_valid(sentinel_info.win)
      end)
      sent_now = {
        text = ok and text or nil,
        win_valid = winok and winok or false,
        text_matches_init = ok
            and vim.deep_equal(text, sentinel_info.text)
            or false,
      }
    end
    row({
      phase = "summary",
      draft_text = s.text,
      caret = s.caret,
      mode = s.mode,
      tick = s.tick,
      sentinel = sent_now,
      phases = phase_seen,
      warnings = #warns,
      warn_msgs = warns,
      nvim_version = string.format("%d.%d.%d", v.major, v.minor, v.patch),
    })
  end,
})

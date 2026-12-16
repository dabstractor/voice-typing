-- lua/voice_typing/hotkey.lua — the GLOBAL dictation key's way into this nvim.
--
-- ONE key (the Hyprland binding → `voicectl hotkey`) now works in tmux, nvim and every
-- other window. The daemon-side focus router (voice_typing/focus.py) decides who owns the
-- keyboard; when it is THIS nvim it evaluates `require('voice_typing').hotkey()' over the
-- msgpack-RPC socket opened here, and the native client starts or stops the v1 editor
-- session itself: the exact pre-caret seed, verified undoable splices — never keystrokes.
--
-- Discovery needs NO registry file and NO file I/O from the editor: the socket path is a
-- convention, $XDG_RUNTIME_DIR/voice-typing/nvim/<pid>.sock, and the router lists that
-- directory, keeps the live `nvim` pids, and reads each pid's controlling terminal from
-- /proc. Inside tmux the match is pane_tty == this nvim's tty; in a bare terminal or a GUI
-- it is process ancestry (this pid under the focused window pid). Only an instance with a
-- UI opens the socket: headless / `--embed` helper instances sharing the terminal never
-- claim the keyboard. serverstop() removes the socket again on VimLeavePre.
--
-- Dispatch (hotkey): a live generation → stop (drain). Insert mode → the controller's own
-- start(). Any other mode, Normal included, refuses VISIBLY (WARN) and changes nothing —
-- words in Normal mode are commands, so Start is Insert-only in v1 (PRD §4.8.1 D).
--
-- When the published nvim predates the plugin nothing answers here; the router tells the
-- user to restart that instance instead of typing words into it.
local M = {}

local ACTIVE_PHASES = { starting = true, listening = true, finishing = true }
local GROUP = "VoiceTypingHotkey"
local _server, _stop

local function unregister()
  if _stop then
    _stop()
    _stop = nil
  end
  if _server then
    pcall(vim.fn.serverstop, _server) -- removes the socket file
    _server = nil
  end
end

local function open_server()
  if _server then
    return true -- already published
  end
  local xdg = os.getenv("XDG_RUNTIME_DIR")
  if not xdg or xdg == "" then
    return false -- PRD §D: never guess a directory
  end
  local dir = xdg .. "/voice-typing/nvim"
  if vim.fn.mkdir(dir, "p") ~= 1 and vim.fn.isdirectory(dir) == 0 then
    return false
  end
  local server = vim.fn.serverstart(dir .. "/" .. vim.fn.getpid() .. ".sock")
  if server == "" then
    return false
  end
  _server = server
  local group = vim.api.nvim_create_augroup(GROUP, { clear = true })
  vim.api.nvim_create_autocmd("VimLeavePre", { group = group, callback = unregister })
  return true
end

-- Called by setup(): remember the controller for hotkey() and publish this instance.
-- Returns the teardown function (idempotent; removes exactly what was created).
function M.register(actions)
  M._actions = actions
  local published = false
  local function try()
    if not published and #vim.api.nvim_list_uis() > 0 then
      published = open_server()
    end
    return published
  end
  if not try() then
    -- A UI may attach after setup (remote UIs, slow TUIs): publish then.
    local boot = vim.api.nvim_create_augroup(GROUP .. "Boot", { clear = true })
    vim.api.nvim_create_autocmd("UIEnter", {
      group = boot,
      once = true,
      callback = function()
        pcall(vim.api.nvim_create_augroup, GROUP .. "Boot", { clear = true })
        try()
      end,
    })
  end
  return function()
    pcall(vim.api.nvim_create_augroup, GROUP .. "Boot", { clear = true })
    M._actions = nil
    published = false
    unregister()
  end
end

function M.hotkey()
  local actions = M._actions
  if not actions then
    return "refused: not_mounted"
  end
  local st = actions.state()
  local phase = type(st) == "table" and st.phase or st
  if ACTIVE_PHASES[phase] then
    actions.stop()
    return "stop"
  end
  local mode = vim.api.nvim_get_mode().mode
  if mode == "i" then
    return actions.start() and "start" or "refused"
  end
  -- ONE rule everywhere (PRD §4.8.1 D): Start is Insert-only in v1. Words typed in
  -- Normal mode run as commands — the mass-deletion class — so every non-Insert mode
  -- refuses VISIBLY and changes nothing (no mode change, no autocmd, no start).
  vim.notify("voice-typing: dictation starts from Insert mode only (now: " .. tostring(mode) .. ")",
    vim.log.levels.WARN)
  return "refused: unsupported_mode"
end

return M

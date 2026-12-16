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
-- start(). Normal mode → dictate AT THE CARET: enter Insert (like |i|, before the character
-- under the caret) and pin on the first loop turn where Insert is really active — the
-- controller's Insert-only pin rule is kept, never bypassed. Any other mode refuses visibly.
-- A global dictation key that refuses Normal mode is, to the person holding it, a key that
-- does nothing: that was the first cut of this file and it is the one rule relaxed here
-- against ui_test's do-not-adopt tripwire (startinsert is allowed for THIS file only).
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
    pcall(vim.api.nvim_create_augroup, GROUP .. "Pin", { clear = true })
    M._actions = nil
    published = false
    unregister()
  end
end

-- `nvim --server <socket> --remote-expr "luaeval('require(\"voice_typing\").hotkey()')"` lands here.
-- How long after the key press an InsertEnter may still count as "this key entered Insert":
-- beyond it the one-shot pin is dropped, so a later manual `i` never starts a stale session.
M.PIN_WINDOW_S = 2.0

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
  if mode ~= "n" then
    vim.notify("voice-typing: dictation starts from Insert or Normal mode (now: " .. tostring(mode) .. ")",
      vim.log.levels.WARN)
    return "refused: unsupported_mode"
  end
  -- Normal mode: dictate AT THE CARET. :startinsert only REQUESTS Insert (restart_edit is
  -- honored when the main loop regains control) and InsertEnter fires a beat BEFORE the mode
  -- reads "i", so the pin hangs on InsertEnter and runs ONE loop turn later — exactly when
  -- Insert is really active. (A vim.schedule poll loop would starve: re-scheduling inside the
  -- same event-queue drain burns every attempt before restart_edit is ever looked at.)
  local stamp = vim.loop.hrtime()
  local pin_group = GROUP .. "Pin"
  vim.api.nvim_create_augroup(pin_group, { clear = true })
  vim.api.nvim_create_autocmd("InsertEnter", {
    group = pin_group,
    once = true,
    callback = function()
      pcall(vim.api.nvim_create_augroup, pin_group, { clear = true })
      if (vim.loop.hrtime() - stamp) / 1e9 > M.PIN_WINDOW_S then
        return -- Insert came later, from the keyboard: not this key press
      end
      vim.schedule(function()
        actions.start()
      end)
    end,
  })
  vim.cmd("startinsert")
  return "start"
end

return M

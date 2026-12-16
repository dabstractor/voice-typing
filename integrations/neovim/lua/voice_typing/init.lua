-- lua/voice_typing/init.lua — the Neovim voice-typing native client module table.
--
-- Layering (mirrors integrations/pi): protocol (PURE codec) / transport (libuv pipe) /
-- client (fail-closed session state machine) / actions (the one-generation lifecycle
-- controller, P1.M3.T2.S1). P1.M3.T2.S2 (BUG-004) lands the PUBLIC surface:
-- setup(opts) builds ONE actions controller and wires every entry point to it —
-- the Lua API (start/stop/cancel/state), the `:VoiceTyping start|stop|cancel`
-- user command (registered with force=false: a foreign command is never
-- clobbered), the opt-in <Plug> hooks (LUA callbacks, Insert-safe) and the
-- VimLeavePre teardown. protocol/transport/client exports and socket_path()
-- stay the unchanged library surface.
local M = {}

M.protocol = require("voice_typing.protocol")
M.transport = require("voice_typing.transport")
M.client = require("voice_typing.client")

local actions_mod = require("voice_typing.actions")
local toggle = require("voice_typing.toggle")
local statusline = require("voice_typing.statusline")
local hotkey = require("voice_typing.hotkey")
local indicator = require("voice_typing.indicator")

local AUGROUP = "VoiceTypingSetup"
local COMMAND = "VoiceTyping"
-- Mirrors toggle.lua's dispatcher: any phase in here is "a live generation".
local ACTIVE_PHASES = { starting = true, listening = true, finishing = true }
-- The lifecycle keys actions.fire() delivers to deps.callbacks (the LANDED
-- contract; on_offer is deliberately absent — splice ownership is the
-- controller's alone, and statusline's client-level callbacks are fanned out
-- inside actions.lua, never merged).
local LIFECYCLE_KEYS = { "on_start", "on_end", "on_loss", "on_error", "on_refused" }

-- The daemon's native v1 endpoint: the SAME owner-only control socket voicectl uses.
-- PRD §D: a missing runtime directory produces a CLEAR SETUP ERROR, not a guessed /tmp
-- path — so an unset/empty XDG_RUNTIME_DIR returns (nil, reason) and the caller surfaces
-- it; we NEVER fall back to any default directory.
function M.socket_path()
  local xdg = os.getenv("XDG_RUNTIME_DIR")
  if not xdg or xdg == "" then
    return nil,
      "voice-typing: XDG_RUNTIME_DIR is not set — cannot locate the control socket "
        .. "(expected $XDG_RUNTIME_DIR/voice-typing/control.sock); is the voice-typing daemon's user session active?"
  end
  return xdg .. "/voice-typing/control.sock"
end

-- ---------------------------------------------------------------------------
-- The public surface (P1.M3.T2.S2)
-- ---------------------------------------------------------------------------

-- Default production client factory: the SAME spec shape actions.lua builds
-- (client_deps + path + callbacks); it only supplies what is missing — the
-- libuv pipe transport. client.new asserts transport_factory, so setup MUST
-- provide one unless the user brought their own (client_deps.transport_factory
-- already inside the spec wins).
local function default_client_factory(client_mod, transport_mod)
  return function(spec)
    if not spec.transport_factory then
      spec.transport_factory = function()
        return transport_mod.new()
      end
    end
    return client_mod.new(spec)
  end
end

-- The user lifecycle table: the LANDED actions contract is deps.callbacks
-- {on_start, on_end, on_loss, on_error, on_refused}; the PRP's documented
-- opts.deps.on_* keys are accepted as aliases (on_ended → on_end) so both
-- documented shapes work. Never a shallow merge — each key is explicit.
local function collect_user_callbacks(deps)
  local user = deps.callbacks
  if user then
    return user
  end
  for _, key in ipairs(LIFECYCLE_KEYS) do
    if deps[key] then
      local t = {}
      for _, k in ipairs(LIFECYCLE_KEYS) do
        t[k] = deps[k]
      end
      if deps.on_ended and not t.on_end then
        t.on_end = deps.on_ended
      end
      return t
    end
  end
  return nil
end

-- Idempotent setup: builds ONE actions controller and wires the command, the
-- <Plug> hooks, the user mappings and the VimLeavePre teardown to it. A re-run
-- tears the previous wiring down first; if a generation is still live it is
-- STOPPED gracefully (never cancelled — the daemon's drain offer still lands)
-- before the old controller is closed, so old-generation closures can never
-- splice against the new client (the stale-closure law).
--
-- opts (ALL optional; `setup{}` binds NO user key):
--   mappings  array of { mode, lhs, desc } for the Start/Stop dispatcher
--             (toggle.register; a config mistake fails loudly).
--   deps      injected into actions.new: client_factory(spec), socket_path,
--             warn, callbacks {on_start, on_end, on_loss, on_error,
--             on_refused} (deps.on_* aliases accepted), client_deps
--             (transport_factory, schedule, timers), splice_deps, api, vim,
--             pin opts (send_context, excluded_ft, paste_marker, session_id).
--   command   register :VoiceTyping (default true; force=false — a foreign
--             command is warned about once and left alone).
--   plugs     define the four <Plug> hooks (default true).
--   statusline feed statusline.callbacks() into the client UI (default true;
--             false for users driving their own UI via deps.callbacks).
--   indicator true (default): the caret badge — ONE inline virtual-text badge at the
--             pinned caret ("🎤 listening") while a session is live, removed on every
--             end. Needs no statusline wiring; `false` turns it off.
--   vocabulary_profile  optional string (also honoured under deps): the editor's explicit
--             vocabulary profile — rides the start frame ONLY when set (PRD §4.11).
--
-- Returns the controller ({start, stop, cancel, lost, state, close}).
function M.setup(opts)
  opts = opts or {}
  local deps = opts.deps or {}

  -- Re-setup never reloads over an active target (PATTERN: stop → close → rebuild).
  if M._state then
    local prev = M._state
    local ok_state, st = pcall(prev.actions.state)
    if ok_state and st and ACTIVE_PHASES[st.phase] then
      prev.actions.stop() -- graceful: the drain offer still verifies + ACKs
    end
    M.teardown()
  end

  local st = {
    bound = nil,
    plugs_owned = nil,
    command_owned = false,
    augroup = AUGROUP,
  }
  local actions = actions_mod.new({
    vim = deps.vim,
    api = deps.api,
    socket_path = deps.socket_path or M.socket_path,
    client_factory = deps.client_factory or default_client_factory(M.client, M.transport),
    client_deps = deps.client_deps,
    splice_deps = deps.splice_deps,
    -- Explicit fan-out, never a merge (adapters.md:15): actions.build_callbacks
    -- fans the statusline's client-level callbacks itself; the user lifecycle
    -- table is delivered via fire(). statusline=false ⇒ an empty table, so the
    -- user's callbacks still fire with no UI.
    statusline_callbacks = opts.statusline ~= false
        and (deps.statusline_callbacks or statusline.callbacks)
      or function()
        return {}
      end,
    warn = deps.warn,
    callbacks = collect_user_callbacks(deps),
    send_context = deps.send_context,
    vocabulary_profile = opts.vocabulary_profile ~= nil and opts.vocabulary_profile or deps.vocabulary_profile,
    excluded_ft = deps.excluded_ft,
    paste_marker = deps.paste_marker,
    session_id = deps.session_id,
    indicator = (opts.indicator ~= false and deps.indicator ~= false)
        and (deps.indicator or indicator.default())
      or nil,
  })
  st.actions = actions

  -- The user command: force=false (Neovim 0.12.6 defaults to true!) + pcall —
  -- a pre-existing foreign :VoiceTyping is NEVER clobbered and NEVER deleted
  -- by teardown (command_owned=false ⇒ wiring skipped, one warning).
  -- VT-005: ownership is probed by LOOKING first (nvim_get_commands) instead of
  -- the old try-and-fail create. A refused nvim_create_user_command emits E174
  -- through Neovim's error printer ("Error in command line..script …: E174:
  -- Command already exists") even inside a Lua pcall — so on a real user's
  -- screen with a foreign command, and in every headless gate, the HANDLED
  -- failure still sprayed editor error text. Probe-first never triggers the
  -- error: a foreign global/buffer command ⇒ command_owned=false, one warning,
  -- wiring skipped — identical outcome, zero noise. force=false and the pcall
  -- stay as belt-and-suspenders for any corner the probe cannot see.
  local function vt_command_exists()
    if vim.api.nvim_get_commands({})[COMMAND] then
      return true
    end
    local ok_buf, buf_cmds = pcall(vim.api.nvim_buf_get_commands, 0, {})
    return ok_buf and buf_cmds[COMMAND] ~= nil
  end
  local ok_cmd = not vt_command_exists()
  if ok_cmd then
    ok_cmd = pcall(function()
      vim.api.nvim_create_user_command(COMMAND, function(o)
        local arg = type(o.args) == "string" and o.args:match("^%s*(.-)%s*$") or ""
        if arg == "start" or arg == "stop" or arg == "cancel" then
          actions[arg]()
        else
          vim.notify("voice-typing: usage: VoiceTyping start|stop|cancel", vim.log.levels.WARN)
        end
      end, {
        nargs = 1,
        complete = function()
          return { "start", "stop", "cancel" }
        end,
        desc = "voice-typing: start|stop|cancel dictation",
        force = false,
      })
    end)
  end
  st.command_owned = ok_cmd
  if not ok_cmd then
    local warn = deps.warn
      or function(msg)
        vim.notify(msg, vim.log.levels.WARN)
      end
    warn("voice-typing: :VoiceTyping is already defined elsewhere — not overriding (command wiring skipped)")
  end

  -- The <Plug> hooks (Insert-safe Lua callbacks) + the Toggle plug. Both lists
  -- are OWNED: teardown removes exactly these, never a foreign mapping.
  if opts.plugs ~= false then
    st.plugs_owned = toggle.register_plug_actions(actions)
    toggle.register_plug(actions) -- <Plug>VoiceTypingToggle in "n" AND "i" (T10c)
    st.plugs_owned[#st.plugs_owned + 1] = { mode = "n", lhs = "<Plug>VoiceTypingToggle" }
    st.plugs_owned[#st.plugs_owned + 1] = { mode = "i", lhs = "<Plug>VoiceTypingToggle" }
  end

  -- User mappings: opt-in only, bound EXACTLY as supplied (empty/nil binds
  -- nothing). register() fails loudly on a config mistake by design.
  if opts.mappings and #opts.mappings > 0 then
    st.bound = toggle.register(actions, opts.mappings)
  end

  -- Exit hook, in an OWNED augroup (clear=true: re-setup recreates, never stacks).
  vim.api.nvim_create_augroup(AUGROUP, { clear = true })
  vim.api.nvim_create_autocmd("VimLeavePre", {
    group = AUGROUP,
    callback = function()
      st.actions.close()
    end,
    desc = "voice-typing: release the dictation session on exit",
  })

  -- The GLOBAL hotkey's way in: publish this instance (RPC socket + registry entry) so
  -- `voicectl hotkey` can start/stop a native session here from the compositor binding.
  st.hotkey_cleanup = hotkey.register(actions)

  M._state = st
  return actions
end

local function require_setup(what)
  local st = M._state
  if not st then
    error("voice_typing: call require('voice_typing').setup{} before " .. what .. "()", 2)
  end
  return st.actions
end

function M.start()
  return require_setup("start").start()
end

function M.stop()
  return require_setup("stop").stop()
end

function M.cancel()
  return require_setup("cancel").cancel()
end

function M.state()
  return require_setup("state").state()
end

-- Evaluated by `voicectl hotkey` over this instance's RPC socket: a live generation → stop
-- (drain); else the controller's own start() — Insert-only, refused visibly elsewhere,
-- never a mode change.
function M.hotkey()
  return hotkey.hotkey()
end

-- Delete ONLY what setup created: its user mappings, the plugs it defined, the
-- command it registered (a foreign one is left alone), the augroup (cleared,
-- not deleted, per the pinned teardown pattern) and the session itself
-- (actions.close() — idempotent). Safe to call when idle or never set up.
function M.teardown()
  local st = M._state
  if not st then
    return
  end
  M._state = nil
  toggle.unregister(st.bound)
  toggle.unregister_plugs(st.plugs_owned)
  if st.command_owned then
    pcall(vim.api.nvim_del_user_command, COMMAND)
  end
  pcall(vim.api.nvim_create_augroup, st.augroup, { clear = true })
  if st.hotkey_cleanup then
    st.hotkey_cleanup()
  end
  st.actions.close()
end

return M

-- lua/voice_typing/toggle.lua — Start/Stop dictation toggle, opt-in mappings only
-- (PRD §4.10; P1.M2.T2.S5).
--
-- Adapted from whisper.nvim (https://github.com/Avi-D-coder/whisper.nvim), commit
-- 43b9317 — MIT, Copyright (c) 2025 Avi Dessauer; see THIRD_PARTY_NOTICES.md.
-- The reference checkout is a development reference ONLY: nothing here reads,
-- requires, sources or executes it, and it is not required at install or runtime.
--
-- Borrowed mechanics -> ours:
--   - the keymap loop shape (init.lua: mapping config entries -> one toggle fn)
--     becomes register(actions, mappings) over USER-supplied entries only.
--   - the pure dispatcher (audio.lua: recording? stop : start) becomes
--     dispatcher(actions) on the v1 session phase.
-- Adapted:
--   - NO default key, NO default modes: register(actions, {}) binds nothing;
--     only the entries the user supplies are bound (PRD §4.10: every shortcut
--     is user-owned).
--   - explicit Start/Stop instead of a record toggle; NEVER cancel() — on the
--     v1 wire cancel ENDS the session (PRD §4.8.1 B).
--   - the dispatcher never inspects mode/buffer/caret itself; actions.start()
--     refuses non-Insert targets with a visible reason (S4's job, not ours).
--   - <Plug>VoiceTypingToggle is defined in BOTH "n" and "i": <Plug> maps are
--     per-mode, and an inoremap to a plug missing in i inserts the rhs literally.
-- NOT adopted:
--   - the <C-g> n/i/v defaults, keymap save/restore hijack, buffer-local
--     trigger maps, child processes, model fetching, timers.
--
-- Duck-typed contract (S4 not required to be landed): actions = { start = fn,
-- stop = fn, state = fn -> "phase" | { phase = ... } }. S4's setup merges
-- statusline.callbacks() into client.new and calls register/register_plug.

local M = {}

local ACTIVE_PHASES = {
  starting = true,
  listening = true,
  finishing = true,
}

local VALID_MODES = { n = true, i = true, v = true, s = true, x = true, o = true }

-- Pure Start/Stop dispatcher on the session phase (never cancel, never editor).
-- idle / ended / loss / failed / nil -> actions.start(); any active phase ->
-- actions.stop().
function M.dispatcher(actions)
  return function()
    local st = actions.state()
    local phase = type(st) == "table" and st.phase or st
    if ACTIVE_PHASES[phase] then
      actions.stop()
    else
      actions.start()
    end
  end
end

-- Bind EXACTLY the user-supplied mappings (array of { mode = "i"|"n"|..., lhs =
-- "<C-g>", desc = ? }); nothing else. Returns the bound list for unregister().
-- A config mistake must fail loudly, not silently.
function M.register(actions, mappings)
  local bound = {}
  for _, m in ipairs(mappings or {}) do
    if type(m) ~= "table" or type(m.mode) ~= "string" or not VALID_MODES[m.mode] then
      error("voice_typing.toggle.register: mapping.mode must be one of n,i,v,s,x,o — got "
        .. tostring(m and m.mode or m), 2)
    end
    if type(m.lhs) ~= "string" or m.lhs == "" then
      error("voice_typing.toggle.register: mapping.lhs must be a non-empty key string — got "
        .. tostring(m.lhs), 2)
    end
    vim.keymap.set(m.mode, m.lhs, M.dispatcher(actions), {
      silent = true,
      desc = m.desc or "Voice typing: start/stop dictation",
    })
    bound[#bound + 1] = { mode = m.mode, lhs = m.lhs }
  end
  return bound
end

-- Remove the mappings a previous register() returned. Idempotent (pcall).
function M.unregister(bound)
  for _, b in ipairs(bound or {}) do
    pcall(vim.keymap.del, b.mode, b.lhs)
  end
end

-- <Plug>VoiceTypingToggle, inert until a user maps to it (vim.keymap.set("i",
-- "<C-g>", "<Plug>VoiceTypingToggle", { remap = true })). Defined in "n" AND "i"
-- (Critical #9: <Plug> maps are per-mode). Returns true.
function M.register_plug(actions)
  local d = M.dispatcher(actions)
  vim.keymap.set("n", "<Plug>VoiceTypingToggle", d, {
    silent = true,
    desc = "Voice typing: start/stop dictation",
  })
  vim.keymap.set("i", "<Plug>VoiceTypingToggle", d, {
    silent = true,
    desc = "Voice typing: start/stop dictation",
  })
  return true
end

-- ---------------------------------------------------------------------------
-- P1.M3.T2.S2 (BUG-004): the remaining opt-in <Plug> hooks — Start/Stop/Cancel,
-- defined in "n" AND "i" via LUA CALLBACKS. Insert-safety: a callback RHS (or a
-- <Cmd>…<CR> user mapping) runs WITHOUT leaving Insert, so Stop during Insert
-- never fires InsertLeave → the guard's revoke → loss. A TYPED
-- ":VoiceTyping stop<CR>" WOULD leave Insert first — that is by design and is
-- exactly why these plugs are callbacks (guard.lua's InsertLeave revoke is NOT
-- relaxed for mappings). The n-mode Start exists so an nnoremap to it does not
-- insert the rhs literally — from Normal it refuses visibly (actions.start()'s
-- pin-first rule); it never arms globally.
-- ---------------------------------------------------------------------------

local PLUG_ACTIONS = {
  { plug = "<Plug>VoiceTypingStart", call = "start",
    desc = "Voice typing: start dictation (Insert-mode target)" },
  { plug = "<Plug>VoiceTypingStop", call = "stop",
    desc = "Voice typing: stop (finish utterance)" },
  { plug = "<Plug>VoiceTypingCancel", call = "cancel",
    desc = "Voice typing: cancel dictation" },
}

-- Define <Plug>VoiceTypingStart/Stop/Cancel in "n" AND "i", each bound to a Lua
-- callback over ONE actions instance. Returns the OWNED list for
-- unregister_plugs() (setup tracks it; teardown deletes only these).
function M.register_plug_actions(actions)
  local owned = {}
  for _, def in ipairs(PLUG_ACTIONS) do
    for _, mode in ipairs({ "n", "i" }) do
      vim.keymap.set(mode, def.plug, function()
        actions[def.call]()
      end, { silent = true, desc = def.desc })
      owned[#owned + 1] = { mode = mode, lhs = def.plug }
    end
  end
  return owned
end

-- Remove exactly what register_plug_actions() returned (idempotent via pcall).
-- A foreign mapping on any other lhs is never touched.
function M.unregister_plugs(owned)
  for _, p in ipairs(owned or {}) do
    pcall(vim.keymap.del, p.mode, p.lhs)
  end
end

return M

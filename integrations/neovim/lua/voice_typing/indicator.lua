-- lua/voice_typing/indicator.lua — the session badge AT THE CARET (zero-config, on by default).
--
-- An integration owes the user proof that it is running, a picture of where the words will
-- land, and — the point of STREAMING — the words themselves while they are still spoken.
-- While a native session is live this module draws ONE inline virtual-text decoration at the
-- caret: the state badge ("🎤 listening") when nothing is in flight, and the daemon's
-- `partial` hypothesis in a dim highlight while it is — exactly where the next final is
-- spliced. The ghost is a PREVIEW only (never buffer text, no undo entry, no changedtick
-- bump); the verified final replaces it. Everything is removed on every termination (ended /
-- lost / failed / close). The statusline feed (statusline.lua) needs the user's own
-- statusline wiring; this needs nothing.
--
-- It is a buffer DECORATION (an extmark): no text, no caret move — the pinned target stays
-- valid (the guard observes no change). Fed by the pin itself (the checkpoint) and the v1
-- client callbacks (on_state / on_partial / on_offer). NO timers, NO mode changes, and it
-- NEVER raises: every editor call is pcall'd — a failed decoration must never break a session.
local M = {}

-- v1 client state -> badge text (nil = no badge).
local TEXT = {
  connecting = "🎤 starting…",
  starting = "🎤 starting…",
  listening = "🎤 listening",
  finishing = "🎤 …",
}

local HL = {
  connecting = { group = "VoiceTypingBadgeStarting", link = "ModeMsg" },
  starting = { group = "VoiceTypingBadgeStarting", link = "ModeMsg" },
  listening = { group = "VoiceTypingBadgeListening", link = "MoreMsg" },
  finishing = { group = "VoiceTypingBadgeFinishing", link = "Question" },
}

local Badge = {}
Badge.__index = Badge

-- deps: { api = vim.api } — tests inject a fake api.
function M.new(deps)
  deps = deps or {}
  return setmetatable({
    _api = deps.api or vim.api,
    _ns = nil, -- created lazily
    _target = nil, -- { buf, win, row, col } of the pin
    _mark = nil, -- extmark id while shown
    _state = nil, -- last client state fed
    _vocab_profile = nil, -- P1.M1.T4.S1: the REQUESTED vocabulary profile (nil = unset)
    _hls_defined = false,
  }, Badge)
end

function Badge:_namespace()
  if not self._ns then
    self._ns = self._api.nvim_create_namespace("voice_typing.indicator")
  end
  return self._ns
end

function Badge:_define_hls()
  if self._hls_defined then
    return
  end
  self._hls_defined = true
  for _, hl in pairs(HL) do
    pcall(self._api.nvim_set_hl, 0, hl.group, { default = true, link = hl.link })
  end
  pcall(self._api.nvim_set_hl, 0, "VoiceTypingPartial", { default = true, link = "Comment" })
end

-- Remove the decoration. Idempotent; safe after the pinned buffer vanished. The remembered
-- STATE stays (a later pin re-shows it); the target and any in-flight ghost do not. The
-- vocabulary profile does NOT stay (P1.M1.T4.S1): a later unprofiled session must never
-- show a stale one — the next session's on_listening sets it fresh.
function Badge:clear()
  self:_drop_mark()
  self._target = nil
  self._ghost = nil
  self._vocab_profile = nil
end

function Badge:_drop_mark()
  local target, mark = self._target, self._mark
  self._mark = nil
  if target and mark then
    pcall(self._api.nvim_buf_del_extmark, target.buf, self:_namespace(), mark)
  end
end

function Badge:shown()
  return self._mark ~= nil
end

function Badge:target()
  return self._target
end

function Badge:ghost()
  return self._ghost
end

-- The live caret of the pinned window: the guard keeps it equal to the pinned target and a
-- splice moves BOTH, so the next ghost lands exactly where the next final will.
function Badge:_anchor(t)
  local ok, pos = pcall(self._api.nvim_win_get_cursor, t.win)
  if ok and type(pos) == "table" and pos[1] and pos[2] then
    return pos[1], pos[2]
  end
  return t.row, t.col
end

local GHOST_HL = "VoiceTypingPartial"
local GHOST_MAX_CHARS = 160

-- The preview text: what the splice would join — one leading space when the text before the
-- caret does not already end in whitespace (ASCII approximation of the §C pad rule; the
-- verified final does the real, code-point-exact padding). Long hypotheses show their tail.
function Badge:_ghost_text(t, row, col)
  local text = self._ghost
  if not text or text == "" then
    return nil
  end
  local ok, n = pcall(vim.fn.strcharlen, text)
  if ok and type(n) == "number" and n > GHOST_MAX_CHARS then
    local ok2, tail = pcall(vim.fn.strcharpart, text, n - GHOST_MAX_CHARS, GHOST_MAX_CHARS)
    if ok2 and type(tail) == "string" and tail ~= "" then
      text = "…" .. tail
    end
  end
  local line = ""
  pcall(function()
    local lines = self._api.nvim_buf_get_lines(t.buf, row - 1, row, false)
    line = lines and lines[1] or ""
  end)
  local before = line:sub(1, col)
  if before ~= "" and not before:match("%s$") then
    text = " " .. text
  end
  return text
end

-- (Re)draw at the caret: the ghost while a partial is in flight, else the state badge.
function Badge:_show(state)
  local t = self._target
  local badge = TEXT[state]
  -- P1.M1.T4.S1 (G3): the listening badge carries the REQUESTED vocabulary profile — the
  -- daemon's v1 listening frame carries none, and the requested value IS the daemon-active
  -- one on every accepted start. Conditional: unset ⇒ the badge string is byte-identical
  -- to the pre-§4.11 form (ui_test/partial_test pin it); HL groups are untouched.
  if state == "listening" and self._vocab_profile and badge then
    badge = badge .. " · vocab:" .. self._vocab_profile
  end
  if not t or not badge then
    return
  end
  self:_define_hls()
  local row, col = self:_anchor(t)
  local ghost = self:_ghost_text(t, row, col)
  local chunk = ghost and { ghost, GHOST_HL } or { badge, HL[state].group }
  self:_drop_mark()
  -- row is 1-based, col is the 0-based BYTE column of the caret (nvim_win_get_cursor units):
  -- inline virtual text lands AFTER the caret on the caret row — where a final is spliced.
  local ok, id = pcall(self._api.nvim_buf_set_extmark, t.buf, self:_namespace(), row - 1, col, {
    virt_text = { chunk },
    virt_text_pos = "inline",
    hl_mode = "combine",
    right_gravity = false,
    priority = 200,
  })
  if ok then
    self._mark = id
  end
end

-- The pin succeeded: anchor at exactly that caret.
function Badge:pinned(checkpoint)
  self:clear()
  self._target = {
    buf = checkpoint.buf,
    win = checkpoint.win,
    row = checkpoint.row,
    col = checkpoint.col,
  }
  if TEXT[self._state or ""] then
    self:_show(self._state)
  end
end

-- The client-callback table — actions.lua fans it out beside the statusline's (on_state,
-- on_partial, on_offer); every callback already runs under vim.schedule with a generation guard.
function Badge:client_callbacks()
  return {
    on_state = function(state)
      self._state = state
      if TEXT[state] then
        self:_show(state)
      else
        self:clear() -- ended / lost / failed: badge and ghost go
      end
    end,
    on_partial = function(text)
      self._ghost = (type(text) == "string" and text ~= "") and text or nil
      if TEXT[self._state or ""] then
        self:_show(self._state)
      end
    end,
    on_offer = function()
      self._ghost = nil -- the verified final supersedes the preview
      if TEXT[self._state or ""] then
        self:_show(self._state)
      end
    end,
    on_listening = function(_seeded, _why, profile) -- P1.M1.T4.S1: actions.lua fans the
      -- REQUESTED profile here as the 3rd arg (the v1 frame carries none); redraw so a
      -- profile arriving after the listening state shows immediately.
      self._vocab_profile = profile
      if TEXT[self._state or ""] then
        self:_show(self._state)
      end
    end,
  }
end

-- --- module-level default instance -------------------------------------------

local default

function M.default()
  if not default then
    default = M.new()
  end
  return default
end

function M.callbacks()
  return M.default():client_callbacks()
end

function M.clear()
  M.default():clear()
end

return M

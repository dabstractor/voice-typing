-- lua/voice_typing/statusline.lua — event-fed Starting/Listening/Finishing indicator
-- (PRD §4.8.1 C; P1.M2.T2.S5).
--
-- Adapted from whisper.nvim (https://github.com/Avi-D-coder/whisper.nvim), commit
-- 43b9317 — MIT, Copyright (c) 2025 Avi Dessauer; see THIRD_PARTY_NOTICES.md.
-- The reference checkout is a development reference ONLY: nothing here reads,
-- requires, sources or executes it, and it is not required at install or runtime.
--
-- Borrowed mechanics -> ours:
--   - the lualine component shape (a plain function returning "" or an icon +
--     label) becomes render()/lualine(), fed ONLY by the v1 client callbacks.
-- Adapted:
--   - PRD §4.8.1 C labels: Starting / Listening / Finishing (the reference shows
--     "Recording"/"Processing..."/"Loading..." and never clears).
--   - clears on EVERY termination: ended/lost/failed all render "".
--   - event-driven refresh: vim.cmd("redrawstatus") (pcall'd, injectable) is
--     requested ONLY when the rendered string changed — zero timers (the
--     reference relies on lualine's own refresh cadence).
--   - last_end/last_context/last_error are recorded for S4's warning surfaces.
-- NOT adopted:
--   - no child process, no model fetching, no poll timer, no keymap hijack.
--   - NO transcript: on_offer is deliberately absent from client_callbacks() —
--     seed/partial/final text never reaches render() (PRD: transcript must not
--     appear in status).
--
-- Phase changes happen ONLY here, inside client callbacks (callbacks already run
-- under vim.schedule via client._dispatch — do NOT wrap again, do NOT schedule).
-- Render-only law: set_phase/render touch no editor state beyond redrawstatus.

local M = {}

M.PHASE = {
  IDLE = "idle",
  STARTING = "starting",
  LISTENING = "listening",
  FINISHING = "finishing",
  ENDED = "ended",
  LOSS = "loss",
  FAILED = "failed",
}

-- PRD §4.8.1 C: exactly three visible labels; every other phase renders "".
M.LABEL = {
  starting = "Starting",
  listening = "Listening",
  finishing = "Finishing",
}

-- v1 client states -> indicator phases (Critical #8).
local STATE_TO_PHASE = {
  connecting = "starting",
  starting = "starting",
  listening = "listening",
  finishing = "finishing",
  ended = "ended",
  lost = "loss",
  failed = "failed",
}

local HLS = {
  starting = { group = "VoiceTypingStarting", link = "ModeMsg" },
  listening = { group = "VoiceTypingListening", link = "MoreMsg" },
  finishing = { group = "VoiceTypingFinishing", link = "Question" },
}

local Indicator = {}
Indicator.__index = Indicator

-- deps: { redraw = fn, icon = str } — tests inject a redraw spy; the default
-- instance pcalls vim.cmd("redrawstatus"). NO timers here, by construction: the
-- indicator takes no timer deps at all.
function M.new(deps)
  deps = deps or {}
  local self = setmetatable({
    phase = M.PHASE.IDLE,
    icon = deps.icon or "🎤",
    _redraw = deps.redraw or function() pcall(vim.cmd, "redrawstatus") end,
    _hls_defined = false,
    -- S4 warning surfaces (PRD §4.8.1 D): populated from terminal/context events.
    last_end = nil,      -- { kind = "ended"|"loss"|"failed", reason=?, recoverable=? }
    last_context = nil,  -- { seeded = bool, reason = ? }
    last_error = nil,    -- string|nil (setup error code: busy|duplicate_id|unsupported)
  }, Indicator)
  return self
end

function Indicator:render(opts)
  local label = M.LABEL[self.phase]
  if not label then
    return ""
  end
  local icon = (opts and opts.icon) or self.icon
  return icon .. " " .. label
end

-- Statusline entry: "%#VoiceTypingListening#🎤 Listening%*" or "" at idle.
function Indicator:statusline()
  local s = self:render()
  if s == "" then
    return ""
  end
  local hl = HLS[self.phase]
  if hl and not self._hls_defined then
    self:_define_hls()
  end
  if not hl then
    return s
  end
  return "%#" .. hl.group .. "#" .. s .. "%*"
end

function Indicator:_define_hls()
  self._hls_defined = true
  for _, hl in pairs(HLS) do
    pcall(vim.api.nvim_set_hl, 0, hl.group, { default = true, link = hl.link })
  end
end

-- lualine component function (lualine calls it each refresh; pure read, no timer).
function Indicator:lualine()
  return self:render()
end

function Indicator:active()
  return M.LABEL[self.phase] ~= nil
end

-- Test/lifecycle reset: back to idle, S4 surfaces cleared. Not event-fed; no redraw.
function Indicator:reset()
  self.phase = M.PHASE.IDLE
  self.last_end = nil
  self.last_context = nil
  self.last_error = nil
end

-- THE ONLY place the phase changes (event-fed; Critical #3). Requests redraw ONLY
-- when the rendered string changed. detail: { kind=?, reason=?, recoverable=?,
-- context=?, err=? }.
function Indicator:set_phase(phase, detail)
  detail = detail or {}
  local before = self:render()
  self.phase = phase
  if detail.kind then
    self.last_end = { kind = detail.kind, reason = detail.reason, recoverable = detail.recoverable }
  end
  if detail.context then
    self.last_context = detail.context
  end
  if detail.err then
    self.last_error = detail.err
  end
  if self:render() ~= before then
    self._redraw()
  end
end

-- ONE callbacks table for client.new({ callbacks = vim.tbl_extend("keep",
-- statusline.callbacks(), other) }) — every callback already runs under
-- vim.schedule with a generation guard. on_offer is intentionally ABSENT
-- (Critical #4: no transcript in status).
function Indicator:client_callbacks()
  return {
    on_state = function(state)
      self:set_phase(assert(STATE_TO_PHASE[state], "unknown client state: " .. tostring(state)))
    end,
    on_listening = function(seeded, why)
      self.last_context = { seeded = seeded, reason = why }
    end,
    on_finishing = function() end, -- on_state("finishing") already moved the phase
    on_ended = function(reason, recoverable)
      -- phase already "ended" via on_state; record the S4 surface, no redraw needed
      self.last_end = { kind = "ended", reason = reason, recoverable = recoverable }
    end,
    on_loss = function(reason)
      self.last_end = { kind = "loss", reason = reason }
    end,
    on_error = function(code)
      self:set_phase(M.PHASE.FAILED, { err = code })
    end,
  }
end

-- --- module-level default instance -------------------------------------------

local default

function M.default()
  if not default then
    default = M.new({
      redraw = function()
        pcall(vim.cmd, "redrawstatus")
      end,
    })
  end
  return default
end

-- The v:lua statusline entry: %{v:lua.require'voice_typing.statusline'.render()}
-- (v:lua takes a function CALL expression — this must stay argument-less).
function M.render(opts)
  return M.default():render(opts)
end

function M.statusline()
  return M.default():statusline()
end

function M.lualine(...)
  return M.default():lualine(...)
end

function M.callbacks()
  return M.default():client_callbacks()
end

return M

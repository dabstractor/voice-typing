-- lua/voice_typing/guard.lua — TargetGuard: the sticky pin/observe/revoke law for the
-- Neovim Insert-mode target (PRD §4.8.1 C, P1.M2.T2.S2).
--
-- LAW (mirrors integrations/pi/src/guard.ts — cross-adapter parity):
--   - REVOKE FIRST, THEN DISABLE. revoke() completes synchronously — mark dead, clear the
--     checkpoint, detach observations, then client:lost() — so delivery is dead BEFORE the
--     call returns (client.lua disables local delivery first; a lost target is LOSS, never
--     permission to send text anywhere else).
--   - STICKY. revoke() is idempotent and never un-revokes; pin() on a dead guard refuses
--     (never resurrects — a new explicit Start builds a NEW guard).
--   - THE ONE EXEMPTION. The adapter's own verified splice (S3) runs inside
--     run_own_mutation(fn); outside that bracket, ANY tick change revokes.
--   - EDIT-AND-RETURN IS A LOSS. undo/redo still moves changedtick (verified live), so a
--     tick inequality revokes even when the user restores the exact text and caret — the
--     text/caret comparison only selects the reason STRING (edit_and_return vs edit).
--
-- LIVE-VERIFIED MECHANICS (nvim v0.12.6 — see research §2):
--   - Detach = return TRUE from an nvim_buf_attach on_* callback (nvim_buf_detach does NOT
--     exist). Every callback here returns true the instant self.dead is set.
--   - on_changedtick is ACCEPTED BUT NEVER FIRES — edits are detected by comparing
--     nvim_buf_get_changedtick in the on_bytes/on_lines callbacks; caret-only moves do NOT
--     bump the tick and need the CursorMovedI autocmd.
--   - LIVENESS: after bdelete! nvim_buf_is_valid stays TRUE while nvim_buf_is_loaded goes
--     FALSE — assert_live requires is_valid AND is_loaded (plus the BufUnload autocmd).
--   - Window liveness = nvim_get_current_win() == checkpoint.win (flips after wincmd p).
--
-- GENERATION GUARD (Critical #10): every scheduled closure captures `gen` when created;
-- _schedule re-checks gen == self.gen before acting and revoke() bumps gen — a stale
-- closure can never resurrect the guard or double-revoke.

local target = require("voice_typing.target")

local M = {}

local TargetGuard = {}
TargetGuard.__index = TargetGuard
M.TargetGuard = TargetGuard

-- FNV-1a (64-bit-truncated to Lua number precision via multiply-add) — a LOCAL validity
-- fingerprint for the edit-and-return distinction. Privacy (Critical #11): the buffer
-- text is hashed and the HASH retained; the text itself never persists in the guard.
local function hash_lines(lines)
  local h = 2166136261
  for _, line in ipairs(lines) do
    for i = 1, #line do
      h = (h * 16777619 + line:byte(i)) % 4294967296
    end
    h = (h * 16777619 + 10) % 4294967296 -- the "\n" join byte
  end
  return h
end

function M.new(deps)
  -- deps = { api = vim.api (injected in tests), vim = vim|nil (schedule; defaults real),
  --          client = function -> client|nil  (only lost() is consumed — Pi parity) }
  deps = deps or {}
  local self = setmetatable({}, TargetGuard)
  self.deps = deps
  self.checkpoint = nil -- nil once revoked (context cleared)
  self.live = false
  self.dead = false -- a REVOKE happened (sticky; a fresh guard is un-pinned but not dead)
  self.revocation_reason = nil
  self.last_reason = nil
  self.gen = 0
  self.own = false
  self.pinned_hash = nil
  self.autocmd_ids = {}
  self.augroup = nil
  self._attached = false
  return self
end

local function schedule_now(vim)
  if vim and type(vim.schedule) == "function" then
    return vim.schedule
  end
  return function(fn)
    fn() -- no vim facade (pure tests): run synchronously
  end
end

-- Explicit Start: pin in one synchronous turn + seed (target.pin_target does the gate).
-- On a dead guard this refuses (never resurrects — build a new guard for a new Start).
function TargetGuard:pin(opts)
  if self.dead then
    return { ok = false, reason = "unsupported" } -- Pi parity: revoked guard refuses
  end
  local result = target.pin_target(self.deps, opts)
  if not result.ok then
    return result -- visible refusal; nothing pinned, client never started
  end
  self.checkpoint = result.checkpoint
  self.live = true
  -- The edit-and-return fingerprint: hash + caret AT PIN (tick moved + fingerprint match
  -- ⇒ "edit_and_return"; any other tick move ⇒ "edit"). Hash retained, never text.
  self:_capture_fingerprint()
  self:attach()
  return result
end

-- Capture the edit-and-return fingerprint for the CURRENT checkpoint: a hash of the
-- buffer text + the caret AT CAPTURE TIME. Public for the guarded real-runtime test
-- (which pins via the same checkpoint+attach machinery — headless cannot enter Insert;
-- see tests/target_guard_test.lua case_real_runtime). Hash retained, never text.
function TargetGuard:_capture_fingerprint()
  local cp = self.checkpoint
  if not cp then
    return
  end
  self.pinned_hash = hash_lines(self.deps.api.nvim_buf_get_lines(cp.buf, 0, -1, false))
end

-- Invalidate the checkpoint FIRST (idempotent, sticky): mark dead, clear context, bump
-- the generation (stale scheduled closures die), detach observations, then client:lost()
-- SYNCHRONOUSLY before returning. Never un-revokes. (Critical #9 fixed order.)
function TargetGuard:revoke(reason)
  if self.dead then
    return
  end
  self.dead = true
  self.last_reason = reason
  self.revocation_reason = reason
  self.checkpoint = nil
  self.live = false
  self.pinned_hash = nil
  self.gen = self.gen + 1
  self:detach()
  local client = self.deps.client and self.deps.client() or nil
  if client then
    client:lost() -- delivery dead BEFORE this call returns (S1's disable-first)
  end
end

-- S3's pre-splice recheck (PRD §4.8.1 D: recheck live handles/eligibility/tick/caret
-- immediately before mutation). Pure — reports (cp, nil) or (nil, reason); revocation
-- stays the OBSERVERS' job. Lua idiom instead of Pi's thrown TargetLostError.
-- The recheck set (Critical #4): buffer is_valid AND is_loaded, current window equality,
-- mode == "i", changedtick equality, caret (row + BYTE col) equality.
function TargetGuard:assert_live()
  local cp = self.checkpoint
  if self.dead or not cp then
    return nil, self.last_reason or "not_pinned"
  end
  local api = self.deps.api
  if not (api.nvim_buf_is_valid(cp.buf) and api.nvim_buf_is_loaded(cp.buf)) then
    return nil, "replaced"
  end
  if api.nvim_get_current_win() ~= cp.win then
    return nil, "replaced"
  end
  if api.nvim_get_mode().mode ~= "i" then
    return nil, "mode_change"
  end
  if api.nvim_buf_get_changedtick(cp.buf) ~= cp.tick then
    return nil, self:_edit_reason()
  end
  local row, col = unpack(api.nvim_win_get_cursor(cp.win))
  if row ~= cp.row or col ~= cp.col then
    return nil, "caret_move"
  end
  return cp, nil
end

-- The ONLY revocation exemption: S3's splice bracket. While own=true, every observation
-- (and on_bytes) ignores its trigger; on exit even on error, the bracket closes.
function TargetGuard:run_own_mutation(fn)
  self.own = true
  local results = { pcall(fn) }
  self.own = false
  if not results[1] then
    error(results[2]) -- the splice's failure propagates; the guard did NOT revoke on it
  end
  return unpack(results, 2)
end

-- --- observations (public for tests; wired by attach() while pinned) -----------------
-- Every observer: no-op unless live and outside the own-mutation bracket; revoke() is
-- idempotent so racing observers are safe (first reason wins, exactly one lost()).

-- Edit detection: tick inequality is THE sticky signal (Critical #3 — undo still moves
-- the tick; never forgive an edit-and-return).
function TargetGuard:observe_bytes(tick_now)
  if not self.live or self.own then
    return
  end
  local cp = self.checkpoint
  if tick_now ~= cp.tick then
    self:revoke(self:_edit_reason())
  end
end

-- Caret observer (CursorMovedI — a caret-only move does NOT bump the tick, Critical #2).
function TargetGuard:observe_cursor()
  if not self.live or self.own then
    return
  end
  local cp = self.checkpoint
  local row, col = unpack(self.deps.api.nvim_win_get_cursor(cp.win))
  if row ~= cp.row or col ~= cp.col then
    self:revoke("caret_move")
  end
end

-- Mode observer: visual (v/V/CTRL-V) is a SELECTION (§4.8.1 C); any other non-insert
-- mode is mode_change (PRD D — Start refuses non-insert, so insert is the only live mode).
function TargetGuard:observe_mode(mode)
  if not self.live or self.own then
    return
  end
  if mode == "v" or mode == "V" or mode == "\22" then
    self:revoke("selection")
    return
  end
  if mode ~= "i" then
    self:revoke("mode_change")
  end
end

-- Window/buffer-switch observer: current-window equality is the liveness check
-- (verified: it flips after wincmd p while the handle stays valid).
function TargetGuard:observe_window()
  if not self.live or self.own then
    return
  end
  if self.deps.api.nvim_get_current_win() ~= self.checkpoint.win then
    self:revoke("replaced")
  end
end

-- BufEnter observer: entering a DIFFERENT buffer (or a different window over the same
-- buffer) replaces the target.
function TargetGuard:observe_buf_enter(buf)
  if not self.live or self.own then
    return
  end
  local api = self.deps.api
  if buf ~= self.checkpoint.buf or api.nvim_get_current_win() ~= self.checkpoint.win then
    self:revoke("replaced")
  end
end

-- Unload observer (BufUnload/BufDelete, buffer-scoped): the pinned buffer going away
-- replaces the target — even though is_valid may still read true (Critical #4).
function TargetGuard:observe_unload(buf)
  if not self.live or self.own then
    return
  end
  if buf == self.checkpoint.buf then
    self:revoke("replaced")
  end
end

-- Editor exit (VimLeavePre): the target ceases to exist — a late final can never land.
function TargetGuard:observe_vimleave()
  if not self.live or self.own then
    return
  end
  self:revoke("shutdown")
end

-- Selection entered mid-pin (routed from ModeChanged v/V/CTRL-V): §4.8.1 C.
function TargetGuard:observe_selection()
  if not self.live or self.own then
    return
  end
  self:revoke("selection")
end

-- --- internals -----------------------------------------------------------------------

-- Tick moved (cp still set — callers revoke THROUGH this only for live guards): the
-- reason STRING is edit_and_return only when the fingerprint + caret match the pin.
function TargetGuard:_edit_reason()
  local cp = self.checkpoint
  if not cp then
    return "edit"
  end
  local api = self.deps.api
  local ok, hash = pcall(function()
    return hash_lines(api.nvim_buf_get_lines(cp.buf, 0, -1, false))
  end)
  local row, col = unpack(api.nvim_win_get_cursor(cp.win))
  if ok and hash == self.pinned_hash and row == cp.row and col == cp.col then
    return "edit_and_return"
  end
  return "edit"
end

-- vim.schedule wrapper with the generation guard (Critical #10): the closure captures
-- gen NOW; by the time it runs, any revoke() has bumped gen and the closure is dead.
function TargetGuard:_schedule(gen, fn)
  local schedule = schedule_now(self.deps.vim)
  schedule(function()
    if gen ~= self.gen or self.dead then
      return -- stale closure: never acts, never resurrects, never double-revokes
    end
    fn()
  end)
end

-- Wire the verified hook set (PRD §4.8.1 D): nvim_buf_attach(on_bytes/on_lines) + the
-- scoped autocmds. Attach callbacks return TRUE the instant the guard is dead (detach =
-- return true; nvim_buf_detach does NOT exist, Critical #1).
function TargetGuard:attach()
  if self._attached or not self.checkpoint then
    return
  end
  local api = self.deps.api
  local buf = self.checkpoint.buf

  local function on_change()
    if self.dead then
      return true -- DETACH (verified mechanic; there is no nvim_buf_detach)
    end
    self:_schedule(self.gen, function()
      self:observe_bytes(api.nvim_buf_get_changedtick(buf))
    end)
    return false
  end
  local ok = api.nvim_buf_attach(buf, false, {
    on_bytes = on_change,
    on_lines = on_change, -- on_changedtick NEVER fires (verified) — bytes/lines only
  })
  self._attached = ok and true or false

  self.augroup = api.nvim_create_augroup("VoiceTypingTargetGuard", { clear = true })
  self.autocmd_ids = {}

  local function autocmd(event, make_check, global)
    local opts = { group = self.augroup, callback = function()
      if self.dead then
        return true -- detached autocmd: never acts
      end
      self:_schedule(self.gen, make_check)
    end }
    if not global then
      opts.buffer = buf -- buffer-scoped where applicable
    end
    self.autocmd_ids[#self.autocmd_ids + 1] = api.nvim_create_autocmd(event, opts)
  end

  autocmd("CursorMovedI", function()
    self:observe_cursor()
  end)
  autocmd("ModeChanged", function()
    local mode = api.nvim_get_mode().mode
    if mode == "v" or mode == "V" or mode == "\22" then
      self:observe_selection()
    else
      self:observe_mode(mode)
    end
  end)
  autocmd("InsertLeave", function()
    self:observe_mode(api.nvim_get_mode().mode)
  end)
  autocmd("WinEnter", function()
    self:observe_window()
  end)
  autocmd("WinLeave", function()
    self:observe_window() -- vim.schedule defers: current win is the NEW one by then
  end)
  autocmd("BufEnter", function()
    self:observe_buf_enter(api.nvim_get_current_buf())
  end)
  autocmd("BufUnload", function()
    self:observe_unload(buf)
  end)
  autocmd("BufDelete", function()
    self:observe_unload(buf)
  end)
  autocmd("VimLeavePre", function()
    self:observe_vimleave()
  end, true) -- editor exit is global, not buffer-scoped
end

-- Tear down the hooks. The attach callbacks read self.dead (set BEFORE detach in
-- revoke()) and return true; the augroup is deleted so the autocmds die with it.
function TargetGuard:detach()
  local api = self.deps.api
  for _, id in ipairs(self.autocmd_ids) do
    pcall(function()
      api.nvim_del_autocmd(id)
    end)
  end
  self.autocmd_ids = {}
  if self.augroup then
    pcall(function()
      api.nvim_del_augroup_by_id(self.augroup)
    end)
    self.augroup = nil
  end
  self._attached = false
end

return M

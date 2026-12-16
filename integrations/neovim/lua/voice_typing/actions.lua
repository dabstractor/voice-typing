-- lua/voice_typing/actions.lua — the single-generation actions controller (BUG-004; PRD §4.8.1 D).
--
-- Composes the landed libraries — target.lua (eligibility + seed), guard.lua (sticky
-- invalidation), splice.lua (ONE verified edit + ACK), statusline.lua (indicator
-- callbacks) and client.lua (the v1 session) — into the Start/Stop/Cancel lifecycle.
-- P1.M3.T2.S2 (setup, Lua action entry points, :VoiceTyping, opt-in <Plug>) and
-- toggle.lua's dispatcher consume the closures new() returns. This module binds NO
-- keys, creates NO user command, defines NO setup() and edits NO buffer itself.
--
-- TARGET LIFETIME (one generation):
--   Start  — pin FIRST: target.pin_target decides eligibility (Insert mode, modifiable,
--            not excluded; the context seed unless send_context=false) BEFORE any
--            network I/O. A refusal creates no client and writes nothing. On success a
--            FRESH client + guard are created for this generation on the canonical XDG
--            socket (init.socket_path — never a /tmp fallback) and the client is started
--            with the pinned seed. The guard's deps.client closure resolves ONLY this
--            generation's client.
--   Stop   — client:stop() only. The guard STAYS pinned so the daemon's drain offer still
--            verifies + ACKs (PRD §4.8.1 C: "stop drains, retaining the editor as sink").
--   Cancel — mark closing → guard:detach() FIRST (no observer can revoke afterwards) →
--            client:cancel() exactly once. Delivery is dead from that instant.
--   Lost   — a guard observer revokes (sticky) → client:lost() exactly once; or lost()
--            → guard:revoke("user"). ONE terminal frame per generation: cancel() after the
--            guard is already dead is a no-op (lost already won).
--   Release — guard:detach() (NEVER revoke: that writes a lost frame) ONCE on ended /
--            loss / error / close. A new Start after release makes a NEW generation; a
--            retained closure from an old generation never touches the new client.
--
-- SPLICE OWNERSHIP: the on_offer callback below is the ONLY production caller of
-- splice.apply. It runs in the client's scheduled turn, re-checks its own generation
-- and the guard's liveness, then delegates — splice.apply alone verifies (text / caret /
-- changedtick) and ACKs. No second edit, padding or ACK path exists here.
--
-- CALLBACK FAN-OUT is explicit: every client callback invokes the statusline callback
-- (if any) AND the controller handler AND the user lifecycle callback — never a shallow
-- tbl_extend (duplicate names would silently drop one side's cleanup or UI). Warnings
-- follow the daemon's authoritative `ended` frame (recoverable flag + reason), never
-- local offer bookkeeping; only the transport-local `on_loss` path keeps an
-- offer-conditional hint (uncertainty, not a retention claim). Never the transcript.
-- No fallback, no auto-retry, no resume.

local guard_mod = require("voice_typing.guard")
local splice = require("voice_typing.splice")
local statusline = require("voice_typing.statusline")

local M = {}

local RECOVER_HINT = "voice-typing: unconfirmed text may be recoverable with `voicectl recover %s`"

-- P1.M4.T5.S1 (PRD §4.11): the adapter's optional explicit vocabulary profile. Fixed words
-- only — the mis-TYPED warning never echoes the value; the refusal notice names the profile
-- the USER configured (their own setting, shown once — never a transcript).
local VOCAB_PROFILE_IGNORED =
  "voice-typing: vocabulary_profile must be a non-empty profile name — setting ignored"
local VOCAB_REJECTED_NOTICE =
  "voice-typing: the daemon rejected the start (invalid_request) while vocabulary_profile=%q was set "
  .. "— the profile is unknown to it (`voicectl vocab list`) or the daemon is too old for this setting (update it, or remove the setting)"
-- Daemon-authoritative end notices (P1.M1.T4.S1). The `ended` frame's `recoverable` flag IS the
-- retention truth (daemon native_end_hint; shutdown is always false after P1.M1.T3.S1); the
-- controller never infers retention from offers_seen on an authoritative end — the first
-- recovery-only final arrives with ZERO offers (P1.M1.T2.S2 drains it straight into recovery).
local LOSS_NOTICE = "voice-typing: dictation stopped — draft or caret changed. Start again here."
local LOSS_RECOVER_NOTICE = LOSS_NOTICE .. " Unconfirmed text: `voicectl recover %s`"
local SHUTDOWN_NOTICE = "voice-typing: dictation stopped — the voice-typing daemon shut down. "
  .. "Start the daemon and start dictation again. Unconfirmed text is not recoverable; "
  .. "it may or may not have been typed."

-- deps (ALL injectable; tests pass fakes for everything vim-touching):
--   vim                  the vim globals table (schedule / notify / api); default _G.vim
--   api                  the nvim API facade; default vim.api (nil → pin refuses "not_mounted")
--   client_factory       function(spec) -> client (spec = the client.new deps table)
--   socket_path          function() -> path | nil, reason (default voice_typing.init.socket_path)
--   splice_deps          the splice.apply seam (nil = the real nvim API)
--   statusline_callbacks function() -> callbacks table (default statusline.callbacks())
--   client_deps          extra keys forwarded into the spec (transport_factory, clock,
--                        set_timer, clear_timer, schedule)
--   send_context (default true), excluded_ft, paste_marker, session_id — pin opts
--   vocabulary_profile   optional explicit profile name (string): rides every start frame
--                        when set (PRD §4.11); mis-typed ⇒ one warning, treated as unset
--   warn(msg)            default vim.notify at WARN
--   callbacks            user lifecycle: on_start(gen), on_end(reason, recoverable),
--                        on_loss(reason), on_error(code), on_refused(reason)
function M.new(deps)
  deps = deps or {}
  local vim = deps.vim or _G.vim
  local api = deps.api or (vim and vim.api) or nil
  local socket_path = deps.socket_path
    or function()
      return require("voice_typing.init").socket_path()
    end
  local splice_deps = deps.splice_deps
  local statusline_callbacks = deps.statusline_callbacks or statusline.callbacks
  -- Optional caret badge (indicator.lua): pinned(checkpoint) right after the pin, the same
  -- client callbacks fanned out beside the statusline's, clear() on close. nil = off.
  local indicator = deps.indicator
  local warn = deps.warn or function(msg)
    if vim and vim.notify then
      vim.notify(msg, (vim.log and vim.log.levels and vim.log.levels.WARN) or 4)
    end
  end
  local pin_opts = {
    send_context = deps.send_context ~= false,
    excluded_ft = deps.excluded_ft,
    paste_marker = deps.paste_marker,
  }
  -- P1.M4.T5.S1: normalise the optional profile ONCE (like send_context): a trimmed
  -- non-empty string is kept; anything else warns ONCE with fixed words and is unset.
  local vocabulary_profile = nil
  local raw_profile = deps.vocabulary_profile
  if raw_profile ~= nil then
    local trimmed = type(raw_profile) == "string" and raw_profile:match("^%s*(.-)%s*$") or nil
    if trimmed and trimmed ~= "" then
      vocabulary_profile = trimmed
    else
      warn(VOCAB_PROFILE_IGNORED) -- ONCE, fixed words, no value echoed
    end
  end
  local user = deps.callbacks or {}

  local self = { gen = 0 }
  local cur = nil -- the current generation record (nil = idle)

  local function fire(name, ...)
    local fn = user[name]
    if fn then
      fn(...)
    end
  end

  local function session_id(rec)
    local c = rec and rec.client
    if c and c.id then
      local ok, id = pcall(c.id, c)
      if ok and id then
        return id
      end
    end
    return "?"
  end

  -- Release = stop observing. NEVER revoke here (the wire is already terminal and revoke
  -- writes a lost frame). Idempotent: guard:detach() is a no-op when already detached.
  local function release(rec)
    if rec.guard and not rec.detached then
      rec.detached = true
      pcall(rec.guard.detach, rec.guard)
    end
  end

  local function finish(rec, kind, reason, recoverable)
    if rec.state == "ended" then
      return
    end
    rec.state = "ended"
    rec.reason = reason
    release(rec)
    if kind == "ended" then
      -- AUTHORITATIVE end: warn from the daemon's flags, not from local offer bookkeeping.
      if reason == "shutdown" then
        -- PRD §4.8.1 B/C: shutdown promises no recoverable drain; never print a command and never
        -- claim the words were definitely unapplied (an offer write may have been attempted).
        warn(SHUTDOWN_NOTICE)
      elseif recoverable and reason == "target_lost" then
        warn(string.format(LOSS_RECOVER_NOTICE, session_id(rec))) -- zero-offer recovery-only final
      elseif recoverable then
        warn(string.format(RECOVER_HINT, session_id(rec))) -- authoritative, offers irrelevant
      elseif reason == "target_lost" then
        warn(LOSS_NOTICE) -- visible even if nothing is recoverable
      end
      fire("on_end", reason, recoverable)
    elseif kind == "loss" then
      if rec.offers_seen > 0 then
        warn(string.format(RECOVER_HINT, session_id(rec)))
      end
      fire("on_loss", reason)
    else
      warn("voice-typing: dictation failed (" .. tostring(reason) .. ")")
      fire("on_error", reason)
    end
  end

  -- ONE callbacks table per generation. Explicit fan-out: statusline + indicator →
  -- controller → user. Every closure resolves ONLY its own generation (a retained closure
  -- from a previous generation is stale and does nothing). Never a tbl_extend: a duplicate
  -- key can never silently drop a surface.
  local function build_callbacks(rec)
    local sl = statusline_callbacks()
    local ind = indicator and indicator.client_callbacks and indicator.client_callbacks(indicator) or {}
    local function stale()
      return cur ~= rec or rec.state == "ended"
    end
    return {
      on_state = function(state)
        if stale() then
          return
        end
        if sl.on_state then
          sl.on_state(state)
        end
        if ind.on_state then
          ind.on_state(state)
        end
      end,
      on_partial = function(text)
        if stale() then
          return
        end
        if ind.on_partial then -- the stream preview (display-only; the statusline never shows it)
          ind.on_partial(text)
        end
      end,
      on_listening = function(seeded, why)
        if stale() then
          return
        end
        if sl.on_listening then
          sl.on_listening(seeded, why, vocabulary_profile) -- P1.M1.T4.S1: the REQUESTED profile (the v1 listening frame carries none)
        end
        if ind.on_listening then -- the caret badge needs it too — without this branch the indicator's callback is dead code
          ind.on_listening(seeded, why, vocabulary_profile)
        end
      end,
      on_finishing = function()
        if stale() then
          return
        end
        if sl.on_finishing then
          sl.on_finishing()
        end
      end,
      on_ended = function(reason, recoverable)
        if stale() then
          return
        end
        if sl.on_ended then
          sl.on_ended(reason, recoverable)
        end
        finish(rec, "ended", reason, recoverable)
      end,
      on_loss = function(reason)
        if stale() then
          return
        end
        if sl.on_loss then
          sl.on_loss(reason)
        end
        finish(rec, "loss", reason, nil)
      end,
      on_error = function(code)
        if stale() then
          return
        end
        if sl.on_error then
          sl.on_error(code)
        end
        finish(rec, "error", code, nil)
        if code == "invalid_request" and vocabulary_profile then
          warn(string.format(VOCAB_REJECTED_NOTICE, vocabulary_profile))
        end
      end,
      on_offer = function(offer)
        -- The ONLY production splice caller. A stale / closing generation never mutates;
        -- a dead or un-pinned guard means lost() already went out. splice.apply alone
        -- verifies + ACKs — nothing here inspects or re-implements its outcome.
        if stale() or rec.state ~= "active" then
          return
        end
        if not rec.guard.live or rec.guard.dead then
          return
        end
        rec.offers_seen = rec.offers_seen + 1
        if ind.on_offer then
          ind.on_offer(offer) -- the verified final supersedes the preview
        end
        splice.apply(rec.guard, rec.client, offer, splice_deps)
      end,
    }
  end

  local function start()
    if cur and cur.state == "active" then
      warn(string.format("voice-typing: already active (generation %d)", cur.gen))
      return false -- no resume / no second session on a live generation
    end
    if cur then -- a finished / closing generation: make sure it is fully released
      release(cur)
      if cur.client and cur.client.close then
        pcall(cur.client.close, cur.client)
      end
      cur = nil
    end
    local path, err = socket_path()
    if not path then
      warn(err or "voice-typing: cannot locate the control socket")
      fire("on_refused", "setup")
      return false
    end
    -- ORDER IS THE LAW: pin FIRST. Nothing touches the pipe before an eligible target.
    local n = self.gen + 1
    local rec = { gen = n, state = "pinning", offers_seen = 0, reason = nil }
    local g = guard_mod.new({
      api = api,
      vim = vim,
      client = function()
        return rec.client -- this generation ONLY (nil until created below)
      end,
    })
    local pinned = g:pin(pin_opts)
    if not pinned.ok then
      fire("on_refused", pinned.reason)
      warn("voice-typing: start refused — " .. tostring(pinned.reason))
      return false
    end
    rec.guard = g
    rec.state = "active"
    self.gen = n
    cur = rec
    if indicator then -- the badge anchors at EXACTLY the pinned caret
      pcall(indicator.pinned, indicator, pinned.checkpoint)
    end
    local spec = {}
    for k, v in pairs(deps.client_deps or {}) do
      spec[k] = v
    end
    spec.path = path
    spec.callbacks = build_callbacks(rec)
    spec.vocabulary_profile = vocabulary_profile -- nil ⇒ no key on the spec
    rec.client = deps.client_factory(spec)
    -- An observer may have revoked between the pin (which attaches) and now: the guard's
    -- lost() found no client, so never start a session nobody watches.
    if g.dead then
      rec.state = "ended"
      if indicator then
        pcall(indicator.clear, indicator)
      end
      release(rec)
      if rec.client.close then
        pcall(rec.client.close, rec.client)
      end
      cur = nil
      fire("on_loss", g.revocation_reason or "target_lost")
      return false
    end
    -- capture_seed returns the seed STRING itself (target.lua) — nil only when
    -- send_context=false or whitespace-only; both mean "unseeded" on the wire.
    local seed_text = pinned.seed or ""
    local started = rec.client:start(seed_text)
    if not started then
      rec.state = "ended"
      release(rec)
      cur = nil
      fire("on_refused", "start_rejected")
      return false
    end
    fire("on_start", n)
    return true
  end

  local function stop()
    if not cur or cur.state ~= "active" then
      return false
    end
    cur.client:stop() -- graceful: the guard STAYS pinned; the drain offer still splices + ACKs
    return true
  end

  local function cancel()
    if not cur or cur.state ~= "active" then
      return false
    end
    local rec = cur
    if rec.guard.dead then -- an observer already sent lost(); never a second terminal frame
      rec.state = "ended"
      release(rec)
      return false
    end
    rec.state = "closing"
    rec.guard:detach() -- FIRST: no observer can revoke (→ lost) during the cancel
    rec.client:cancel() -- exactly once (the client itself ignores repeats)
    return true
  end

  local function lost()
    if not cur or cur.state ~= "active" then
      return false
    end
    local rec = cur
    if rec.guard.dead then
      return false -- lost already sent by an observer
    end
    rec.state = "closing"
    rec.guard:revoke("user") -- sticky: detach + client:lost() exactly once
    return true
  end

  local function close()
    local rec = cur
    cur = nil
    if indicator then
      pcall(indicator.clear, indicator)
    end
    if not rec then
      return
    end
    if rec.state == "active" then
      rec.state = "closing"
      if not rec.guard.dead then
        rec.guard:detach() -- no observer can turn this into a lost frame
        pcall(rec.client.cancel, rec.client) -- ONE cancel so the daemon frees the session now
      end
    end
    release(rec) -- idempotent
    rec.state = "ended"
    if rec.client and rec.client.close then
      pcall(rec.client.close, rec.client)
    end
  end

  local function state()
    if not cur then
      return { phase = "idle", generation = self.gen, pinned = false }
    end
    local rec = cur
    local phase
    if rec.state == "ended" or not rec.client then
      phase = "ended"
    else
      phase = rec.client:state()
    end
    return {
      phase = phase,
      generation = rec.gen,
      pinned = rec.state == "active" and rec.guard.live and not rec.guard.dead,
      reason = rec.reason,
    }
  end

  return {
    start = start,
    stop = stop,
    cancel = cancel,
    lost = lost,
    state = state,
    close = close,
  }
end

return M

-- lua/voice_typing/splice.lua — the verified native Neovim splice (PRD §4.8.1 C,
-- D-Neovim; P1.M2.T2.S3). Mirrors integrations/pi/src/splice.ts 1:1 (outcomes,
-- ordering law, failure matrix) so S4's UI and the T10 docs share one vocabulary.
--
-- THE EDIT (D-Neovim): in ONE synchronous UI turn — apply() is called from S1's
-- vim.schedule'd on_offer turn and never awaits — re-check the pinned checkpoint
-- (guard:assert_live), validate BEFORE any mutation that the live caret is on a UTF-8
-- code-point boundary and the payload can land exactly, compute §C padding from the
-- live line's adjacent code points, then inside guard:run_own_mutation (the splice
-- bumps changedtick by exactly 1 — live-verified — so it MUST be the exempt own
-- mutation): split the undo block (`let &l:undolevels = &l:undolevels` — same value,
-- window-local, NO persistent setting change), make exactly ONE zero-width
-- nvim_buf_set_text at the pinned BYTE offsets, place the caret after the insertion
-- by BYTE math, read the line + caret + tick back, advance the checkpoint ONCE,
-- and only then ack(seq) — once, last.
--
-- THE UNDO LAW (live-verified in a real Insert session over a PTY, nvim v0.12.6 —
-- research §1; T10c re-proves against the wired plugin): one ordinary `u` reverses
-- exactly one final; the user's own typed block stays a SEPARATE single undo step.
-- The `&l:undolevels` boundary is issued before every set_text, so each final is its
-- own undo block.
--
-- UNCERTAINTY LAW (PRD §4.8.1 C): any mismatch/exception/re-pin failure/ack refusal
-- REVOKES — ONE concise warning, no retry, no undo, no compensating rewrite, no
-- wholesale line replacement, no key injection or paste, no saving files, no Pi
-- temp-file access, no target switch. READ-BACK IS THE ONLY TRUTH: a thrown set_text
-- whose read-back EXACTLY matches is applied; a successful call whose read-back differs
-- is uncertain. Recovery is the daemon's (`voicectl recover <id>`).
--
-- THE BOUNDARY LAW (live-verified footgun): nvim_buf_set_text does NOT validate
-- UTF-8 byte boundaries — a start_col inside a multibyte char returns success and
-- silently corrupts the line (no API error). The splice therefore verifies, BEFORE
-- any mutation, that the caret byte column cuts the live line between characters;
-- otherwise it refuses with zero API calls. Byte math everywhere: the caret after
-- the splice is `col + #payload` (bytes; verified with a 17-byte astral payload).

local M = {}

-- ---------------------------------------------------------------------------
-- UTF-8 validation + code-point walking (byte scans — LuaJIT has no utf8 lib;
-- nvim_buf_set_text does not validate, so WE do — the corruption footgun).
-- ---------------------------------------------------------------------------

-- Decode one code point at 1-based byte offset `i`. Returns (cp, next_i, ok).
-- RFC-3629-exact: rejects overlong encodings, surrogates U+D800-DFFF, > U+10FFFF,
-- stray continuation bytes and 0xC0/0xC1/0xF5-0xFF leads.
local function decode_cp(s, i)
  local b1 = s:byte(i)
  if not b1 then
    return nil, i, false
  end
  if b1 < 0x80 then
    return b1, i + 1, true
  elseif b1 < 0xC2 or b1 > 0xF4 then
    return nil, i, false -- continuation byte out of place, overlong lead, > U+10FFFF lead
  elseif b1 < 0xE0 then -- 2-byte
    local b2 = s:byte(i + 1)
    if not b2 or (b2 & 0xC0) ~= 0x80 then
      return nil, i, false
    end
    return (b1 - 0xC0) * 64 + (b2 - 0x80), i + 2, true
  elseif b1 < 0xF0 then -- 3-byte
    local b2, b3 = s:byte(i + 1), s:byte(i + 2)
    if not b2 or not b3 or (b2 & 0xC0) ~= 0x80 or (b3 & 0xC0) ~= 0x80 then
      return nil, i, false
    end
    local cp = (b1 - 0xE0) * 4096 + (b2 - 0x80) * 64 + (b3 - 0x80)
    if cp < 0x800 or (cp >= 0xD800 and cp <= 0xDFFF) then
      return nil, i, false -- overlong or lone surrogate (cannot land exactly)
    end
    return cp, i + 3, true
  else -- 4-byte
    local b2, b3, b4 = s:byte(i + 1), s:byte(i + 2), s:byte(i + 3)
    if not b2 or not b3 or not b4 or (b2 & 0xC0) ~= 0x80 or (b3 & 0xC0) ~= 0x80 or (b4 & 0xC0) ~= 0x80 then
      return nil, i, false
    end
    local cp = (b1 - 0xF0) * 262144 + (b2 - 0x80) * 4096 + (b3 - 0x80) * 64 + (b4 - 0x80)
    if cp < 0x10000 or cp > 0x10FFFF then
      return nil, i, false -- overlong or beyond Unicode
    end
    return cp, i + 4, true
  end
end

-- Iterate (offset, codepoint) over a string; stops at the first invalid byte.
-- Every consumer iterates CODE POINTS, never bytes (a byte scan reads continuation
-- bytes as the "last char" — Critical #9).
local function codepoints(s)
  local i = 1
  return function()
    if i > #s then
      return nil
    end
    local cp, next_i, ok = decode_cp(s, i)
    if not ok then
      return nil
    end
    local at = i
    i = next_i
    return at, cp
  end
end

function M.utf8_valid(s)
  if type(s) ~= "string" then
    return false
  end
  local i = 1
  while i <= #s do
    local _, next_i, ok = decode_cp(s, i)
    if not ok then
      return false
    end
    i = next_i
  end
  return true
end

-- True iff byte column `col` (0-based, nvim_win_get_cursor units) cuts `line`
-- between characters: in range, and neither the byte before the cut nor the byte
-- at the cut is a UTF-8 continuation byte (0x80-0xBF). Endpoints are boundaries.
-- THE footgun guard: nvim_buf_set_text at a non-boundary col returns OK and
-- silently corrupts the line — this check runs BEFORE any mutation.
function M.on_codepoint_boundary(line, col)
  if type(line) ~= "string" or col < 0 or col > #line then
    return false
  end
  if col == 0 or col == #line then
    return true
  end
  local b = line:byte(col) -- the byte BEFORE the cut (1-based)
  local n = line:byte(col + 1) -- the byte AT the cut
  return (b & 0xC0) ~= 0x80 and (n & 0xC0) ~= 0x80
end

-- ---------------------------------------------------------------------------
-- Insertability (Critical #8): what cannot land BYTE-EXACTLY is refused before any
-- mutation. C0/C1 controls (\r \n \t \0 \x7f, U+0080-009F incl. U+0085 as a payload
-- char), U+2028/U+2029 line separators, and invalid UTF-8 / lone surrogates.
-- ---------------------------------------------------------------------------

local OPEN_DELIMITERS = { [0x28] = true, [0x5B] = true, [0x7B] = true } -- ( [ {
local CLOSE_PUNCTUATION = { -- ) ] } , . ! ? ; :
  [0x29] = true, [0x5D] = true, [0x7D] = true, [0x2C] = true,
  [0x2E] = true, [0x21] = true, [0x3F] = true, [0x3B] = true, [0x3A] = true,
}

function M.is_insertable_exactly(text)
  if type(text) ~= "string" then
    return false
  end
  local i = 1
  while i <= #text do
    local cp, next_i, ok = decode_cp(text, i)
    if not ok then
      return false -- invalid UTF-8 (incl. lone surrogates) would be mangled
    end
    if cp < 0x20 or cp == 0x7F or (cp >= 0x80 and cp <= 0x9F) then
      return false -- C0/C1 controls (incl. \r \n \t \0, U+0085)
    end
    if cp == 0x2028 or cp == 0x2029 then
      return false -- line separators split the payload across lines
    end
    i = next_i
  end
  return true
end

-- ---------------------------------------------------------------------------
-- §C padding — the Lua CODE-POINT mirror of voice_typing/editor_protocol.py
-- splice_padding (:425-441). The 18 `kind:"pad"` vectors in
-- tests/fixtures/editor_v1.json are the oracle.
--
-- Whitespace is Python str.isspace semantics — Lua "%s" is ASCII-only, so the set
-- ALSO covers U+001C-001F, U+0085, NBSP U+00A0, U+1680, U+2000-200A, U+2028/2029,
-- U+202F, U+205F, U+3000. Openers "([{" suppress the left pad; closers
-- ")]},.!?;:" suppress the right; empty text gets no pads; adjacency is decided by
-- CODE POINTS (utf8.codes-style walk), never bytes.
-- ---------------------------------------------------------------------------

local WS = {
  [0x09] = true, [0x0A] = true, [0x0B] = true, [0x0C] = true, [0x0D] = true,
  [0x20] = true, [0x1C] = true, [0x1D] = true, [0x1E] = true, [0x1F] = true,
  [0x85] = true, [0xA0] = true, [0x1680] = true,
  [0x2028] = true, [0x2029] = true, [0x202F] = true, [0x205F] = true, [0x3000] = true,
}
for cp = 0x2000, 0x200A do
  WS[cp] = true
end

local function last_codepoint(s)
  local last = nil
  for _, cp in codepoints(s) do
    last = cp
  end
  return last
end

local function first_codepoint(s)
  for _, cp in codepoints(s) do
    return cp
  end
  return nil
end

function M.splice_padding(before, text, after)
  if text == "" then
    return "", ""
  end
  local left = ""
  local prev = last_codepoint(before)
  if prev and not WS[prev] and not OPEN_DELIMITERS[prev] then
    left = " "
  end
  local right = ""
  local next_ = first_codepoint(after)
  if next_ and not WS[next_] and not CLOSE_PUNCTUATION[next_] then
    right = " "
  end
  return left, right
end

-- ---------------------------------------------------------------------------
-- The splice operation.
-- ---------------------------------------------------------------------------

local SP = "voice-typing: " -- one concise warning prefix per refused/uncertain outcome

-- Injectable seam (Criticals: the recorder in tests pins the call order). Defaults
-- are the real nvim API; every function is synchronous, so apply() stays ONE UI turn.
local function default_deps()
  local api = vim.api
  return {
    get_lines = function(buf, s, e)
      return api.nvim_buf_get_lines(buf, s, e, false)
    end,
    set_text = function(buf, sr, sc, er, ec, lines)
      return api.nvim_buf_set_text(buf, sr, sc, er, ec, lines)
    end,
    get_cursor = function(win)
      return unpack(api.nvim_win_get_cursor(win))
    end,
    set_cursor = function(win, pos)
      return api.nvim_win_set_cursor(win, pos)
    end,
    get_changedtick = function(buf)
      return api.nvim_buf_get_changedtick(buf)
    end,
    cmd = function(str)
      return vim.cmd(str)
    end,
    warn = function(msg)
      if vim.notify then
        vim.notify(msg, vim.log.levels.WARN, { title = "voice-typing" })
      else
        api.nvim_err_writeln(msg)
      end
    end,
  }
end

-- The re-pin (PRD §4.8.1 C: "update the checkpoint before ACK"; S2 shipped no
-- dedicated repin — the shipped surface is the public checkpoint field + the
-- fingerprint capture). Advances the checkpoint IN PLACE to the verified post-edit
-- state, then re-captures the edit-and-return fingerprint and re-checks liveness
-- against the new state — one step, so the guard never observes our own edit as a
-- loss and the NEXT splice re-checks against the advanced checkpoint.
local function advance_checkpoint(guard, deps, row, col, tick)
  local cp = guard.checkpoint
  if not cp or guard.dead then
    return false
  end
  cp.row, cp.col, cp.tick = row, col, tick
  if type(guard._capture_fingerprint) == "function" then
    pcall(function()
      guard:_capture_fingerprint()
    end)
  end
  local now, why = guard:assert_live()
  if not now then
    deps.warn(SP .. "checkpoint lost after the splice — delivery stopped")
    guard:revoke("uncertain")
    return false
  end
  return true
end

--- Apply one final offer as ONE verified native edit.
-- `guard`  — S2's TargetGuard (assert_live / run_own_mutation / revoke / checkpoint).
-- `client` — S1's Client (ack(seq) -> boolean; the verified-edit hook).
-- `offer`  — { seq: number, text: string }.
-- `deps`   — optional injectable seam (default: the real nvim API; see default_deps).
-- Returns a SpliceOutcome:
--   {kind="applied",   seq, caret={row, col}}          — verified, checkpoint advanced, acked
--   {kind="zero_diff", seq}                             — empty text: acked, zero edits
--   {kind="refused",   seq, reason="not_insertable"|"boundary"} — BEFORE mutation, zero set_text
--   {kind="uncertain", seq, reason="readback"|"caret"|"tick"|"re_pin_failed"|"ack"}
--   {kind="revoked",   seq, reason=string}              — not live at offer time (S2 sent lost())
-- ORDER IS THE LAW: assert_live → zero_diff → boundary → insertable → plan →
-- [run_own_mutation: undo boundary → ONE set_text → caret] → read-back → advance
-- checkpoint ONCE → ack LAST, exactly once. Never ack on refused/uncertain/revoked.
function M.apply(guard, client, offer, deps)
  deps = deps or default_deps()

  -- 1. liveness — a dead checkpoint revokes before anything runs (S2 sent lost()).
  local cp, why = guard:assert_live()
  if not cp then
    return { kind = "revoked", seq = offer.seq, reason = why }
  end

  -- 2. zero-diff: an empty final is acknowledged, never mutated, never re-pinned.
  if offer.text == "" then
    client:ack(offer.seq) -- Pi parity: the ack result is not checked here (no edit happened)
    return { kind = "zero_diff", seq = offer.seq }
  end

  -- The LIVE line in this same UI turn (not the pinned seed) — padding + boundary
  -- truth. A vanished row is a caret-out-of-range refusal (zero API calls).
  local lines = deps.get_lines(cp.buf, cp.row - 1, cp.row)
  local line = lines and lines[1]
  if type(line) ~= "string" or cp.col > #line or not M.on_codepoint_boundary(line, cp.col) then
    deps.warn(SP .. "the caret no longer addresses a splicable position — delivery refused")
    guard:revoke("caret_out_of_range")
    return { kind = "refused", seq = offer.seq, reason = "boundary" }
  end

  -- 3. refusals BEFORE mutation (never clean up the payload here).
  if not M.is_insertable_exactly(offer.text) then
    deps.warn(SP .. "final contains characters that cannot be inserted exactly — delivery refused")
    guard:revoke("not_insertable")
    return { kind = "refused", seq = offer.seq, reason = "not_insertable" }
  end

  -- 4. plan: §C padding from the live line's adjacent code points + the prediction.
  local left, right = M.splice_padding(line:sub(1, cp.col), offer.text, line:sub(cp.col + 1))
  local payload = left .. offer.text .. right
  local predicted = line:sub(1, cp.col) .. payload .. line:sub(cp.col + 1)
  local new_col = cp.col + #payload -- BYTES (Critical #3 — never utf8.len/char counts)

  -- 5. the own-mutation bracket: undo boundary → ONE zero-width set_text → caret.
  --    (The splice bumps changedtick by exactly 1 — live-verified — so it MUST be
  --    inside S2's exemption or the guard revokes on our own edit.)
  local set_threw = false
  guard:run_own_mutation(function()
    deps.cmd("let &l:undolevels = &l:undolevels") -- undo boundary BEFORE the edit (same value)
    local ok, _err = pcall(deps.set_text, cp.buf, cp.row - 1, cp.col, cp.row - 1, cp.col, { payload })
    if not ok then
      set_threw = true -- ambiguity, not verdict — the read-back decides below
    else
      pcall(deps.set_cursor, 0, { cp.row, new_col })
    end
  end)

  -- 6. read-back is the ONLY truth: line text + caret + tick advanced by exactly 1.
  --    A thrown set_text with an exact read-back is APPLIED (Pi parity); a successful
  --    call with a differing read-back is UNCERTAIN. Byte-exact comparison, no folding.
  local got = deps.get_lines(cp.buf, cp.row - 1, cp.row)
  local got_line = got and got[1]
  local gr, gc = deps.get_cursor(0)
  local tick = deps.get_changedtick(cp.buf)
  local text_exact = got_line == predicted
  local caret_exact = gr == cp.row and gc == new_col
  local tick_exact = tick == cp.tick + 1
  local exact = text_exact and caret_exact and tick_exact
  if not exact then
    local reason = set_threw and not text_exact and "readback"
      or not tick_exact and "tick"
      or not caret_exact and "caret"
      or "readback"
    deps.warn(SP .. "splice unverified — delivery stopped; your words remain recoverable on the daemon")
    guard:revoke("uncertain")
    return { kind = "uncertain", seq = offer.seq, reason = reason }
  end

  -- 7. advance the checkpoint ONCE (the verified edit's revision + caret), then ack
  --    LAST — exactly once, never on refused/uncertain/revoked.
  if not advance_checkpoint(guard, deps, cp.row, new_col, tick) then
    return { kind = "uncertain", seq = offer.seq, reason = "re_pin_failed" }
  end
  if not client:ack(offer.seq) then
    deps.warn(SP .. "the verified edit could not be acknowledged — delivery stopped; recover with voicectl recover")
    guard:revoke("client_lost")
    return { kind = "uncertain", seq = offer.seq, reason = "ack" }
  end
  return { kind = "applied", seq = offer.seq, caret = { row = cp.row, col = new_col } }
end

M.decode_codepoints = codepoints
return M

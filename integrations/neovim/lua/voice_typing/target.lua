-- lua/voice_typing/target.lua — Neovim Insert-mode target: pin + seed (PRD §4.8.1 A, P1.M2.T2.S2).
--
-- Pure layer over an INJECTABLE `api` facade (tests mock it; production passes vim.api).
-- ONE synchronous UI turn per pin, ZERO editor mutation. The pinned checkpoint is the
-- contract S3 consumes before every splice; the seed is what client:start() sends.
--
-- CONTRACTS MIRRORED 1:1 FROM THE PI ADAPTER (integrations/pi/src/target.ts) so S4's UI
-- shares one reason vocabulary across editors. PRD §4.8.1:
--   A (:442) — newest ≤ 4 KiB of pre-caret text across lines, UTF-8 code-point-truncated,
--              never past the caret; no selection/other-buffer reads; no mutation to
--              gather it; whitespace-only ⇒ unseeded; send_context=false ⇒ "" (still pins).
--   D (:481) — Start refuses non-insert mode in v1; ordinary modifiable buffers only
--              (incl. the live unsaved Pi external draft); refuse special/read-only/
--              nonmodifiable/excluded VISIBLY — there is NO fallback to global delivery.
--
-- PRIVACY (Critical #11): the checkpoint stores the seed's BYTE LENGTH only — never the
-- text; selection contents, text after the caret, other buffers and Pi temp files are
-- never read. The seed string lives only in the PinResult handed to client:start().

local M = {}

-- PRD §4.8.1 A: the seed cap (== voice_typing.protocol.MAX_CONTEXT_BYTES; kept local so
-- this module stays testable without loading the wire codec).
M.MAX_SEED_BYTES = 4096

-- Why a Start was refused (one concise visible reason; never a fallback). Pi parity + the
-- Neovim-specific option gates (readonly/nonmodifiable are INDEPENDENT — verified live).
M.REFUSAL_REASONS = {
  "not_mounted",
  "unsupported_editor",
  "unsupported_mode",
  "readonly",
  "nonmodifiable",
  "special_buffer",
  "selection_present",
  "paste_marker",
  "excluded",
}

-- Why a pinned target stopped being live. Every reason is STICKY (see guard.lua): the
-- checkpoint never comes back; only a new explicit Start re-pins. Pi parity (Pi's
-- submit/external_action are Pi input-model specifics and are NOT part of the Neovim v1
-- union). The last three are S3's splice outcomes (S2 defines the union; S3 maps them).
M.REVOCATION_REASONS = {
  "user_input",
  "edit",
  "edit_and_return",
  "caret_move",
  "paste",
  "selection",
  "mode_change",
  "replaced",
  "shutdown",
  "client_lost",
  "not_insertable",
  "caret_out_of_range",
  "uncertain",
}

local function to_set(list)
  local s = {}
  for _, v in ipairs(list) do
    s[v] = true
  end
  return s
end

M.REFUSAL = to_set(M.REFUSAL_REASONS)
M.REVOCATION = to_set(M.REVOCATION_REASONS)

local REQUIRED_API = {
  "nvim_get_current_win",
  "nvim_get_current_buf",
  "nvim_win_is_valid",
  "nvim_buf_is_valid",
  "nvim_buf_is_loaded",
  "nvim_win_get_cursor",
  "nvim_buf_get_changedtick",
  "nvim_get_mode",
  "nvim_get_option_value",
  "nvim_buf_get_lines",
}

-- The pinned target (PRD §4.8.1 D): editor identity (buf+win handles), caret (1-based
-- row, 0-based BYTE col), the buffer revision (changedtick) at pin time, and the pin
-- options. `session_id` is the LOCAL checkpoint id (fresh per pin — the daemon session
-- id is a separate concept created by client:start()). `pinned_text_len` is the seed's
-- byte length ONLY — the seed text itself is NEVER retained (Critical #11).
function M.new_checkpoint(fields)
  local cp = {
    buf = fields.buf,
    win = fields.win,
    row = fields.row, -- 1-based
    col = fields.col, -- 0-based BYTES (nvim_win_get_cursor units — Critical #6)
    tick = fields.tick,
    mode = "i",
    send_context = fields.send_context and true or false,
    session_id = fields.session_id,
    pinned_text_len = fields.pinned_text_len or 0,
  }
  return cp
end

-- Eligibility of the CURRENT target, over pre-gathered facts (pure → unit-testable).
-- `facts` = { win_valid, buf_valid, buf_loaded, buftype, modifiable, readonly, mode,
--             filetype, excluded_ft = table|nil, paste_marker = bool|nil }.
-- Each ineligible case yields exactly ONE visible reason; check order is deterministic.
function M.eligibility(facts)
  if not (facts.win_valid and facts.buf_valid and facts.buf_loaded) then
    -- not an ordinary LIVE buffer at pin time (unload/invalid handle) — same family as
    -- terminal/prompt: nothing to pin, refuse visibly, never guess.
    return "special_buffer"
  end
  if facts.buftype ~= "" then
    -- verified: terminal/prompt/help/quickfix/… all carry a NON-empty buftype; ordinary
    -- file buffers AND scratch/no-name buffers both carry "" — both pin.
    return "special_buffer"
  end
  if facts.readonly then
    return "readonly"
  end
  if not facts.modifiable then
    return "nonmodifiable"
  end
  -- selection first: a visual mode IS a selection (v/V/CTRL-V — verified mode strings);
  -- "unsupported_mode" is for any other non-insert mode (PRD D: v1 refuses them).
  if facts.mode == "v" or facts.mode == "V" or facts.mode == "\22" then
    return "selection_present"
  end
  if facts.mode ~= "i" then
    return "unsupported_mode"
  end
  if facts.paste_marker then
    return "paste_marker"
  end
  if facts.excluded_ft and facts.excluded_ft[facts.filetype or ""] then
    return "excluded"
  end
  return nil
end

-- Newest ≤ MAX_SEED_BYTES bytes on a UTF-8 CODE-POINT boundary (Critical #7 — TAIL-newest,
-- the OPPOSITE of protocol.truncate_utf8's head cut for the wire): cut INDEX
-- i = #s - n + 1, then advance while the byte is a UTF-8 continuation byte (0b10xxxxxx).
-- Verified live: a 6000-byte CJK body → ≤4096 bytes starting on a non-continuation byte.
local function tail_truncate_utf8(s, max_bytes)
  if #s <= max_bytes then
    return s
  end
  local i = #s - max_bytes + 1
  while i <= #s and (s:byte(i) & 0xC0) == 0x80 do
    i = i + 1
  end
  return s:sub(i)
end

-- The pre-caret seed (PRD §4.8.1 A; Criticals #6/#7/#11): rows [0, row) (0-based) plus
-- the caret row's BYTE prefix :sub(1, col) — text after the caret is NEVER read; the
-- join crosses lines with "\n"; opt-out and whitespace-only both yield "" (unseeded BUT
-- still pinned). No editor mutation; nothing retained beyond the returned string.
function M.capture_seed(api, buf, row, col, send_context)
  if not send_context then
    return ""
  end
  local lines = api.nvim_buf_get_lines(buf, 0, row, false) -- rows 1..row (1-based)
  lines[#lines] = lines[#lines]:sub(1, col) -- caret row: BYTE prefix only (Critical #6)
  local text = table.concat(lines, "\n")
  if text:match("^%s*$") then
    return "" -- whitespace-only ⇒ unseeded (valid pin, empty context)
  end
  return tail_truncate_utf8(text, M.MAX_SEED_BYTES)
end

-- Explicit Start (PRD §4.8.1 D): pin the live Insert-mode target in ONE synchronous UI
-- turn with ZERO editor mutation. deps = { api = vim.api (injected in tests), vim = vim
-- (optional; unused today), session_id = string|nil }. opts = { send_context = bool|nil
-- (default true), excluded_ft = {ft: true}|nil }. Returns
-- { ok=true, checkpoint, seed } | { ok=false, reason=REFUSAL_REASONS } — a refusal is
-- returned for VISIBLE surfacing; the caller never falls back to global delivery.
function M.pin_target(deps, opts)
  opts = opts or {}
  if not deps or not deps.api then
    return { ok = false, reason = "not_mounted" }
  end
  local api = deps.api
  for _, fn in ipairs(REQUIRED_API) do
    if type(api[fn]) ~= "function" then
      return { ok = false, reason = "unsupported_editor" }
    end
  end

  local win = api.nvim_get_current_win()
  local buf = api.nvim_get_current_buf()
  local mode = api.nvim_get_mode().mode
  local facts = {
    win_valid = api.nvim_win_is_valid(win),
    buf_valid = api.nvim_buf_is_valid(buf),
    buf_loaded = api.nvim_buf_is_loaded(buf),
    buftype = api.nvim_get_option_value("buftype", { buf = buf }),
    modifiable = api.nvim_get_option_value("modifiable", { buf = buf }) and true or false,
    readonly = api.nvim_get_option_value("readonly", { buf = buf }) and true or false,
    filetype = api.nvim_get_option_value("filetype", { buf = buf }),
    mode = mode,
    excluded_ft = opts.excluded_ft,
    paste_marker = opts.paste_marker,
  }
  local refusal = M.eligibility(facts)
  if refusal then
    return { ok = false, reason = refusal }
  end

  local row, col = unpack(api.nvim_win_get_cursor(win)) -- {1-based row, 0-based BYTE col}
  local send_context = opts.send_context ~= false -- default true (PRD §4.8.1 A)
  local seed = M.capture_seed(api, buf, row, col, send_context)
  local session_id = deps.session_id or ("vt-pin-" .. tostring(os.clock()))
  local checkpoint = M.new_checkpoint({
    buf = buf,
    win = win,
    row = row,
    col = col,
    tick = api.nvim_buf_get_changedtick(buf),
    send_context = send_context,
    session_id = session_id,
    pinned_text_len = #seed,
  })
  return { ok = true, checkpoint = checkpoint, seed = seed }
end

return M

-- lua/voice_typing/protocol.lua — the PURE native v1 protocol module (PRD §4.8.1 B/D).
--
-- Peer: voice_typing/editor_protocol.py — the Lua side MUST match its validators exactly;
-- tests/fixtures/editor_v1.json (101 cases; 83 applicable here) is the arbiter, so a
-- cross-language divergence is a NAMED failing case, not a debugging session.
--
-- Layering (deliberate, mirrors integrations/pi/protocol.ts):
--   - THIS module: constants, closed-schema request/event validation, encode_line,
--     code-point-safe truncation, and a BYTES-ONLY FrameSplitter. NO I/O, NO decoding —
--     strict UTF-8 decoding is the CLIENT's job (client.lua, via the strict
--     vim.json.decode). The frame vectors pin this: `frame.invalid-utf8` expects the raw
--     bytes `fffe7b` emitted VERBATIM by the splitter.
--   - Error vocabulary of the splitter: exactly "eof" and "frame-too-large" (the Python
--     FrameError reasons).
--
-- Lua notes (LuaJIT 2.1 / 5.1 idiom): strings are BYTE strings (# = byte length — exactly
-- the unit every limit uses); JSON numbers decode as Lua numbers (doubles), so "strict
-- int" is type(x)=="number" AND x % 1 == 0 (booleans decode as boolean, never number).
local M = {}

-- --- constants (the fixture self-check pins these to tests/fixtures/editor_v1.json) ---

M.PROTOCOL_VERSION = 1
M.MAX_FRAME_BYTES = 32768
M.MAX_CONTEXT_BYTES = 4096
M.MAX_FINAL_TEXT_BYTES = 4096

-- Client-side timers (§4.8.1 B; seconds — the daemon peer's editor_protocol.py:454-458).
M.PING_INTERVAL_S = 2
M.LEASE_S = 6
M.START_CAP_S = 30
M.ACK_DEADLINE_S = 5
M.WRITE_CAP_S = 2

-- --- enums (closed sets; the fixture's `codes` block is the arbiter) ---

M.NATIVE_ERROR_CODES = {
  "invalid_request",
  "too_large",
  "unsupported_version",
  "busy",
  "duplicate_id",
}
M.END_REASONS = {
  "stopped", "idle", "cancelled", "target_lost", "disconnected",
  "timeout", "delivery_failed", "load_failed", "shutdown",
}
M.CONTEXT_REASONS = { "empty", "disabled", "unavailable" }

local function to_set(list)
  local set = {}
  for _, v in ipairs(list) do set[v] = true end
  return set
end

M.NATIVE_ERROR_SET = to_set(M.NATIVE_ERROR_CODES)
M.END_REASON_SET = to_set(M.END_REASONS)
M.CONTEXT_REASON_SET = to_set(M.CONTEXT_REASONS)

-- --- closed schemas (§4.8.1 B forbids extra keys; unknown ⇒ invalid_request) ---

M.REQUEST_FIELDS = {
  ["editor-start"] = to_set({ "cmd", "version", "id", "context" }),
  ping = to_set({ "cmd", "id" }),
  applied = to_set({ "cmd", "id", "seq" }),
  stop = to_set({ "cmd", "id" }),
  cancel = to_set({ "cmd", "id" }),
  lost = to_set({ "cmd", "id" }),
}
M.REQUEST_CMDS = to_set({ "editor-start", "ping", "applied", "stop", "cancel", "lost" })

-- Optional REQUEST fields (P1.M4.T5.S1, PRD §4.11): allowed by validate_request when
-- present, never required. `vocabulary_profile` is the adapter's explicit session choice;
-- TYPE-ONLY here (any string, even "") — the DAEMON decides what a name means (unknown ⇒
-- invalid_request at the native handshake). Mirrors M.EVENT_OPTIONAL_FIELDS below.
M.REQUEST_OPTIONAL_FIELDS = {
  ["editor-start"] = to_set({ "vocabulary_profile" }),
}

-- required ∪ optional — what reject_unknown checks; built ONCE at module load. Lua has no
-- set-union operator, and M.REQUEST_FIELDS is shared: union() NEVER mutates its inputs.
local function union(a, b)
  local out = {}
  for k, _ in pairs(a) do out[k] = true end
  for k, _ in pairs(b or {}) do out[k] = true end
  return out
end

M.REQUEST_ALLOWED = {}
for cmd, required in pairs(M.REQUEST_FIELDS) do
  M.REQUEST_ALLOWED[cmd] = union(required, M.REQUEST_OPTIONAL_FIELDS[cmd])
end

M.EVENT_FIELDS = {
  starting = to_set({ "event", "id" }),
  listening = to_set({ "event", "id", "context_seeded", "context_reason" }),
  pong = to_set({ "event", "id" }),
  final = to_set({ "event", "id", "seq", "text" }),
  partial = to_set({ "event", "id", "text" }),
  finishing = to_set({ "event", "id" }),
  ended = to_set({ "event", "id", "reason", "recoverable" }),
}
M.EVENT_NAMES = to_set({ "starting", "listening", "pong", "final", "partial", "finishing", "ended" })

-- Optional event fields: allowed by validate_event, never required, never emitted by the
-- daemon. PRD §4.8.1 B's wire table documents the first frame as
-- {"ok":true,"event":"starting","id":"…"}, while the shipped daemon speaks events WITHOUT
-- an `ok` key on the owner channel (its {"ok":…} frames are only the start-REJECT path),
-- so a client written straight from the PRD table would be revoked as
-- "unexpected:ok-reply". Tolerating an explicit ok:true on `starting` keeps the table and
-- the wire interoperable; every other event keeps its closed schema (issue NEW-006).
M.EVENT_OPTIONAL_FIELDS = {
  starting = to_set({ "ok" }),
}

-- --- ids (canonical lowercase RFC 4122 v4 — mirrors editor_protocol.py's UUID_V4_RE) ---

-- Lua patterns have no {n} quantifiers and %x admits uppercase — build the strict
-- lowercase-hyphenated v4 shape explicitly (the 12 req.start.bad.id-* vectors pin it).
-- NOTE: a bare '-' is a LAZY QUANTIFIER in Lua patterns — literal hyphens must be '%-'.
local UUID_V4_PAT = "^"
  .. ("[0-9a-f]"):rep(8) .. "%-"
  .. ("[0-9a-f]"):rep(4) .. "%-4" .. ("[0-9a-f]"):rep(3) .. "%-"
  .. "[89ab]" .. ("[0-9a-f]"):rep(3) .. "%-"
  .. ("[0-9a-f]"):rep(12) .. "$"

function M.is_uuid_v4(value)
  return type(value) == "string" and value:match(UUID_V4_PAT) ~= nil
end

-- --- size helpers (the unit of every limit is UTF-8 TEXT bytes — Lua # is bytes) ---

function M.utf8_len(text)
  return #text
end

-- True if the byte string contains a lone (unpaired) UTF-16 surrogate encoded in the
-- CESU-8 shape (ED A0-BF ..) or any byte beyond U+10FFFF (F4 90+). Such bytes are not
-- valid UTF-8 (vim.json.decode rejects them at the wire), but direct callers (S2 building
-- a context from editor text) can still hand us one — the peer REJECTS, so we do too.
function M.has_lone_surrogates(text)
  local n = #text
  for i = 1, n - 1 do
    local b = text:byte(i)
    if b == 0xED then
      local b1 = text:byte(i + 1)
      if b1 and b1 >= 0xA0 and b1 <= 0xBF then return true end
    elseif b == 0xF4 then
      local b1 = text:byte(i + 1)
      if b1 and b1 >= 0x90 then return true end
    end
  end
  return false
end

-- Strict UTF-8 validity scan (used by the client to name an inbound decode failure
-- "invalid_utf8" vs "malformed_json" — and as the surrogate check's backing law).
-- Rejects: stray continuations, overlongs, CESU-8 surrogates, > U+10FFFF, truncated
-- sequences. ~Wheel reinvention is deliberate: the pure module has no deps.
function M.utf8_valid(bytes)
  local i, n = 1, #bytes
  while i <= n do
    local b = bytes:byte(i)
    if b < 0x80 then
      i = i + 1
    elseif b >= 0xC2 and b <= 0xDF then
      if i + 1 > n then return false end
      local b1 = bytes:byte(i + 1)
      if b1 < 0x80 or b1 > 0xBF then return false end
      i = i + 2
    elseif b >= 0xE0 and b <= 0xEF then
      if i + 2 > n then return false end
      local b1, b2 = bytes:byte(i + 1), bytes:byte(i + 2)
      if b1 < 0x80 or b1 > 0xBF then return false end
      if b == 0xE0 and b1 < 0xA0 then return false end -- overlong
      if b == 0xED and b1 >= 0xA0 then return false end -- UTF-16 surrogate
      if b2 < 0x80 or b2 > 0xBF then return false end
      i = i + 3
    elseif b >= 0xF0 and b <= 0xF4 then
      if i + 3 > n then return false end
      local b1, b2, b3 = bytes:byte(i + 1), bytes:byte(i + 2), bytes:byte(i + 3)
      if b1 < 0x80 or b1 > 0xBF then return false end
      if b == 0xF0 and b1 < 0x90 then return false end -- overlong
      if b == 0xF4 and b1 >= 0x90 then return false end -- > U+10FFFF
      if b2 < 0x80 or b2 > 0xBF then return false end
      if b3 < 0x80 or b3 > 0xBF then return false end
      i = i + 4
    else
      return false
    end
  end
  return true
end

-- The NEWEST ≤maxBytes of `text`, cut on a UTF-8 code-point boundary (§4.8.1 A seed
-- rule). Keeps the suffix (text nearest the caret); if the cut lands inside a multi-byte
-- character the whole partial leading sequence is dropped. ≤ max → unchanged.
function M.truncate_utf8(text, max_bytes)
  if #text <= max_bytes then return text end
  local start = #text - max_bytes + 1 -- first byte of the max_bytes-wide suffix window
  while start <= #text do
    local b = text:byte(start)
    if b < 0x80 or b >= 0xC0 then break end -- a lead byte: the suffix now decodes cleanly
    start = start + 1 -- continuation byte: the cut landed mid-character — drop the head
  end
  return text:sub(start)
end

-- --- validation failure plumbing ---
-- Validators THROW { vt_code = code } internally (clean abort from any depth) and the
-- public wrappers return (ok, result_or_code) per the client contract.

local function throw(code)
  error({ vt_code = code }, 0)
end

local function is_plain_object(obj)
  return type(obj) == "table" and obj[1] == nil
end

local function reject_unknown(obj, allowed)
  for key, _ in pairs(obj) do
    if not allowed[key] then
      throw("invalid_request") -- unknown field
    end
  end
end

local function require_id(obj)
  local v = obj["id"]
  if type(v) ~= "string" or v == "" then
    throw("invalid_request") -- field 'id': expected non-empty string
  end
  if not M.is_uuid_v4(v) then
    throw("invalid_request") -- field 'id': expected canonical lowercase UUIDv4
  end
end

-- Strict int ≥ minimum: JSON true must NOT pass as a seq (bool decodes as boolean, not
-- number, so the type check excludes it); 1.0 (== 1 as a Lua double) passes — the shared
-- fixture contains no float-authored case, matching the TS peer's documented stance.
local function require_int(obj, key, minimum)
  local v = obj[key]
  if type(v) ~= "number" or v ~= v or v % 1 ~= 0 then
    throw("invalid_request") -- field: expected int
  end
  if v < minimum then
    throw("invalid_request") -- field: expected int >= minimum
  end
end

local function require_str(obj, key)
  local v = obj[key]
  if type(v) ~= "string" then
    throw("invalid_request") -- field: expected string
  end
  if M.has_lone_surrogates(v) then
    throw("invalid_request") -- field: lone surrogate
  end
end

-- Validate one editor→daemon v1 request; returns (true, obj) unchanged or
-- (false, code). Precedence (pinned by the vectors; MUST match the Python peer):
-- (1) object/shape/types → invalid_request, (2) version value → unsupported_version
-- (editor-start only), (3) context bytes → too_large. busy/duplicate_id are
-- reservation-state decisions on the daemon — never raised here.
function M.validate_request(o)
  local ok, result = pcall(function()
    if not is_plain_object(o) then
      throw("invalid_request") -- expected a JSON object
    end
    local obj = o
    local cmd = obj["cmd"]
    if type(cmd) ~= "string" or not M.REQUEST_CMDS[cmd] then
      throw("invalid_request") -- field 'cmd': unknown native command
    end
    if cmd == "editor-start" then
      reject_unknown(obj, M.REQUEST_ALLOWED[cmd])
      if obj["version"] == nil then
        throw("invalid_request") -- missing field 'version'
      end
      local version = obj["version"]
      if type(version) ~= "number" or version ~= version or version % 1 ~= 0 then
        throw("invalid_request") -- field 'version': expected int
      end
      require_id(obj)
      require_str(obj, "context")
      if obj["vocabulary_profile"] ~= nil then -- OPTIONAL string (P1.M4.T5.S1): absent ⇒ unchanged
        require_str(obj, "vocabulary_profile") -- non-string ⇒ invalid_request (never coerced)
      end
      if version ~= M.PROTOCOL_VERSION then
        throw("unsupported_version") -- field 'version': unsupported protocol version
      end
      if #obj["context"] > M.MAX_CONTEXT_BYTES then
        throw("too_large") -- field 'context': exceeds 4 KiB UTF-8
      end
      return obj
    end
    reject_unknown(obj, M.REQUEST_ALLOWED[cmd])
    require_id(obj)
    if cmd == "applied" then
      require_int(obj, "seq", 1)
    end
    return obj
  end)
  if ok then return true, result end
  if type(result) == "table" and result.vt_code then
    return false, result.vt_code
  end
  error(result) -- an unexpected internal error is NOT a validation verdict — re-raise
end

-- Validate one daemon→editor v1 event (the CLIENT validates every inbound frame here).
-- Same layer order as validate_request; ended.reason ∈ the 9 END_REASONS;
-- context_reason present only when context_seeded is false; final.text ≤ 4 KiB UTF-8.
function M.validate_event(o)
  local ok, result = pcall(function()
    if not is_plain_object(o) then
      throw("invalid_request") -- expected a JSON object
    end
    local obj = o
    local event = obj["event"]
    if type(event) ~= "string" or not M.EVENT_NAMES[event] then
      throw("invalid_request") -- field 'event': unknown native event
    end
    local spec = M.EVENT_FIELDS[event]
    local optional = M.EVENT_OPTIONAL_FIELDS[event] or {}
    local allowed = {}
    for key, _ in pairs(spec) do allowed[key] = true end
    for key, _ in pairs(optional) do allowed[key] = true end
    reject_unknown(obj, allowed)
    for key, _ in pairs(spec) do
      if key ~= "context_reason" and optional[key] == nil and obj[key] == nil then -- optional fields
        throw("invalid_request") -- missing field
      end
    end
    require_id(obj)
    if event == "starting" and obj["ok"] ~= nil and obj["ok"] ~= true then
      throw("invalid_request") -- field 'ok': expected true
    end
    if event == "listening" then
      if type(obj["context_seeded"]) ~= "boolean" then
        throw("invalid_request") -- field 'context_seeded': expected bool
      end
      if obj["context_reason"] ~= nil then
        if obj["context_seeded"] ~= false then
          throw("invalid_request") -- field 'context_reason': only when context_seeded is false
        end
        if type(obj["context_reason"]) ~= "string" or not M.CONTEXT_REASON_SET[obj["context_reason"]] then
          throw("invalid_request") -- field 'context_reason': expected empty|disabled|unavailable
        end
      end
    end
    if event == "final" then
      require_int(obj, "seq", 1)
      require_str(obj, "text")
      if #obj["text"] > M.MAX_FINAL_TEXT_BYTES then
        throw("too_large") -- field 'text': exceeds 4 KiB UTF-8
      end
    end
    if event == "partial" then
      require_str(obj, "text") -- "" = nothing in flight (the ghost clears)
      if #obj["text"] > M.MAX_FINAL_TEXT_BYTES then
        throw("too_large") -- field 'text': exceeds 4 KiB UTF-8
      end
    end
    if event == "ended" then
      if type(obj["reason"]) ~= "string" or not M.END_REASON_SET[obj["reason"]] then
        throw("invalid_request") -- field 'reason': unknown end reason
      end
      if type(obj["recoverable"]) ~= "boolean" then
        throw("invalid_request") -- field 'recoverable': expected bool
      end
    end
    return obj
  end)
  if ok then return true, result end
  if type(result) == "table" and result.vt_code then
    return false, result.vt_code
  end
  error(result)
end

-- Encode one request as ONE UTF-8 JSON line + "\n", bounded by MAX_FRAME_BYTES
-- (INCLUDING the newline — the Python encode_line rule). vim.json.encode emits raw
-- UTF-8 (no \u escapes) like JSON.stringify. Past the bound: (false, "too_large").
function M.encode_line(obj)
  local line = vim.json.encode(obj) .. "\n"
  if #line > M.MAX_FRAME_BYTES then
    return nil, "too_large" -- encoded frame exceeds 32 KiB incl. newline
  end
  return line
end

-- --- BYTES-ONLY framing (mirror of FrameReader; NO decoding happens here) ---

-- Bytes-only JSONL frame splitter (the client-side FrameReader). Byte-bounded WHILE
-- reading: the 32 KiB cap applies to RAW BYTES incl. the newline — JSON parsing and
-- UTF-8 decoding happen ONLY afterwards, in the client's decode step. An oversized
-- frame is skipped with ONE "frame-too-large" and the stream RESYNCS through its
-- newline (the Python _drain_runaway rule: without it, the runaway's tail would parse
-- as a phantom frame). finish() always reports the terminal "eof"; a partial trailing
-- frame is dropped, never emitted.
local FrameSplitter = {}
M.FrameSplitter = FrameSplitter
FrameSplitter.__index = FrameSplitter

function M.FrameSplitter.new()
  return setmetatable({ buf = "", draining = false }, FrameSplitter)
end

function FrameSplitter:push(chunk)
  local frames, errors = {}, {}
  local data = self.buf
  if #data > 0 then
    data = data .. chunk
  else
    data = chunk
  end
  self.buf = ""
  while true do
    if self.draining then
      -- Mid-runaway: discarding bytes until the next newline (the oversized frame's tail).
      local nl = data:find("\n", 1, true)
      if not nl then
        return frames, errors -- runaway continues in a later push
      end
      self.draining = false
      data = data:sub(nl + 1) -- resynced: past the runaway's newline
    else
      local nl = data:find("\n", 1, true)
      if nl then
        local frame = data:sub(1, nl - 1)
        data = data:sub(nl + 1)
        if #frame + 1 > M.MAX_FRAME_BYTES then
          table.insert(errors, "frame-too-large") -- INCLUDING the newline, like the peer
        else
          table.insert(frames, frame)
        end
      else
        if #data + 1 > M.MAX_FRAME_BYTES then
          -- No newline yet and the NEXT byte would exceed the cap: the frame is runaway.
          -- One error now; discard until the newline (same-push tail AND later pushes).
          table.insert(errors, "frame-too-large")
          self.draining = true
        else
          self.buf = data -- partial frame — kept for the next push
          return frames, errors
        end
      end
    end
  end
end

-- The stream closed: the terminal "eof" is ALWAYS reported (the Python reader loop ends
-- on it — with or without a partial buffer). Returns (frames, errors); frames is empty.
function FrameSplitter:finish()
  self.buf = ""
  self.draining = false
  return {}, { "eof" }
end

return M

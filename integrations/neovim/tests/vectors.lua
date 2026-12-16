-- tests/vectors.lua — replays the SHARED v1 oracle (tests/fixtures/editor_v1.json,
-- READ-ONLY — the cross-language arbiter named by the fixture's own $note).
--
-- Asserts EVERY applicable case against lua/voice_typing/protocol.lua, mirroring
-- integrations/pi/test/protocol.ts exactly:
--   request 34 + event 24 + truncate 8 + frame 5 = 71 cases (the 18 `pad` cases are
--   S3's splice_padding — skipped here with a note). Frame cases replay the bytes-only
--   splitter: frames from push(), the terminal "eof" from finish().
--
-- Lua representation note (lone surrogates): the two surrogate vectors carry the text
-- as the JSON escape \ud800. vim.json.decode is STRICTER than JSON — it rejects the
-- escape outright (verified live on nvim v0.12.6) — so the fixture TEXT is preprocessed
-- to a sentinel string, and the sentinel is swapped IN MEMORY for the surrogate's
-- CESU-8 bytes (\xed\xa0\x80) before validation. protocol.has_lone_surrogates flags
-- those bytes, so the verdict is IDENTICAL to the Python/TS peers (invalid_request)
-- with the validator genuinely exercised. The fixture file itself is never modified.
local M = {}

local function script_dir()
  return debug.getinfo(1, "S").source:sub(2):match("^(.*/)") or "./"
end

local function from_hex(hex)
  local out = {}
  for i = 1, #hex, 2 do
    out[#out + 1] = string.char(tonumber(hex:sub(i, i + 1), 16))
  end
  return table.concat(out)
end

local function to_hex(bytes)
  local out = {}
  for i = 1, #bytes do
    out[#out + 1] = string.format("%02x", bytes:byte(i))
  end
  return table.concat(out)
end

local SURROGATE_MARKER = "__VT_LONE_SURROGATE__"
local SURROGATE_BYTES = "\xed\xa0\x80" -- CESU-8 encoding of U+D800 (invalid UTF-8)

-- Deep-copy any decoded fixture value, swapping the sentinel for the real surrogate bytes.
local function fixup(v)
  if type(v) == "string" then
    if v == SURROGATE_MARKER then return SURROGATE_BYTES end
    return v
  end
  if type(v) == "table" then
    local out = {}
    for k, val in pairs(v) do
      out[k] = fixup(val)
    end
    return out
  end
  return v
end

function M.run(T)
  local P = require("voice_typing.protocol")

  local path = script_dir() .. "../../../tests/fixtures/editor_v1.json"
  local fh = assert(io.open(path, "r"), "fixture not found: " .. path)
  local raw = fh:read("a")
  fh:close()
  raw = raw:gsub("\\ud800", SURROGATE_MARKER) -- the ONLY escapes in the fixture (verified)
  local V = vim.json.decode(raw)

  -- fixture self-check: the module constants must equal the fixture's version/limits/codes
  T.eq(V.version, P.PROTOCOL_VERSION, "fixture.version == PROTOCOL_VERSION")
  T.eq(V.version, 1, "fixture.version == 1")
  T.eq(V.limits.frame_bytes, P.MAX_FRAME_BYTES, "limits.frame_bytes == MAX_FRAME_BYTES")
  T.eq(V.limits.context_bytes, P.MAX_CONTEXT_BYTES, "limits.context_bytes == MAX_CONTEXT_BYTES")
  T.eq(V.limits.final_text_bytes, P.MAX_FINAL_TEXT_BYTES, "limits.final_text_bytes == MAX_FINAL_TEXT_BYTES")
  T.eq_set(V.codes.error, P.NATIVE_ERROR_CODES, "codes.error == NATIVE_ERROR_CODES")
  T.eq_set(V.codes.end_reason, P.END_REASONS, "codes.end_reason == END_REASONS")
  T.eq_set(V.codes.context_reason, P.CONTEXT_REASONS, "codes.context_reason == CONTEXT_REASONS")

  local by_kind = { request = {}, event = {}, truncate = {}, frame = {}, pad = {} }
  for _, c in ipairs(V.cases) do
    table.insert(by_kind[c.kind], c)
  end
  local applicable =
    #by_kind.request + #by_kind.event + #by_kind.truncate + #by_kind.frame
  T.eq(applicable, 84, "expected exactly 84 applicable cases (request+event+truncate+frame; +6 editor-start vocabulary_profile vectors (default|off|named), P1.M1.T4.S1)")
  print(string.format(
    "note: skipping %d pad cases (S3 splice_padding owns them — they are not transport)",
    #by_kind.pad
  ))

  local vector_pass = 0

  -- request vectors (39) -------------------------------------------------------------
  for _, c in ipairs(by_kind.request) do
    if c.expect.ok then
      local ok, out = P.validate_request(c.frame)
      T.ok(ok, c.name .. ": expected acceptance")
      if ok then
        T.deep_eq(out, c.frame, c.name .. ": returned unchanged")
      end
    else
      local ok, code = P.validate_request(fixup(c.frame))
      T.ok(not ok, c.name .. ": expected rejection")
      T.eq(code, c.expect.code, c.name .. ": expected code " .. tostring(c.expect.code))
    end
    vector_pass = vector_pass + 1
  end

  -- event vectors (22) — accepted events must also encode within the frame bound ------
  for _, c in ipairs(by_kind.event) do
    if c.expect.ok then
      local ok, out = P.validate_event(c.frame)
      T.ok(ok, c.name .. ": expected acceptance")
      if ok then
        T.deep_eq(out, c.frame, c.name .. ": returned unchanged")
        local line, err = P.encode_line(out)
        T.ok(line ~= nil, c.name .. ": encodable")
        if line then
          T.ok(line:sub(-1) == "\n", c.name .. ": encoded line ends with newline")
          T.ok(
            #line <= P.MAX_FRAME_BYTES,
            c.name .. ": accepted event must encode within 32 KiB"
          )
        end
      end
    else
      local ok, code = P.validate_event(fixup(c.frame))
      T.ok(not ok, c.name .. ": expected rejection")
      T.eq(code, c.expect.code, c.name .. ": expected code " .. tostring(c.expect.code))
    end
    vector_pass = vector_pass + 1
  end

  -- §A code-point-safe newest-suffix truncation (8) -----------------------------------
  for _, c in ipairs(by_kind.truncate) do
    local out = P.truncate_utf8(c.text, c.max_bytes)
    T.eq(out, c.expect, c.name .. ": truncated text mismatch")
    T.ok(#out <= c.max_bytes, c.name .. ": result must never exceed max_bytes")
    vector_pass = vector_pass + 1
  end

  -- S1 framing cases (5) — bytes come from hex; the splitter NEVER decodes, so an
  -- invalid-UTF-8 frame round-trips as RAW bytes (fffe7b passes through verbatim).
  for _, c in ipairs(by_kind.frame) do
    local splitter = P.FrameSplitter.new()
    local frames, errors = splitter:push(from_hex(c.wire_hex))
    local fframes, ferrors = splitter:finish() -- the terminal "eof", like the reader loop
    for _, f in ipairs(fframes) do
      table.insert(frames, f)
    end
    for _, e in ipairs(ferrors) do
      table.insert(errors, e)
    end
    local got_hex = {}
    for _, f in ipairs(frames) do
      table.insert(got_hex, to_hex(f))
    end
    T.deep_eq(errors, c.expect.errors, c.name .. ": framing errors mismatch")
    T.deep_eq(got_hex, c.expect.frames_hex, c.name .. ": emitted frames mismatch")
    vector_pass = vector_pass + 1
  end

  return { applicable = applicable, vector_pass = vector_pass, pad_skipped = #by_kind.pad }
end

return M

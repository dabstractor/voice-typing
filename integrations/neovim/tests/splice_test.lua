-- tests/splice_test.lua — S3 suite (PRP P1.M2.T2.S3): the verified native splice.
--
-- ~33 hermetic cases over a RECORDER world (fake deps simulate an honest nvim:
-- set_text applies the bytes, bumps the tick, moves the caret after the insert —
-- configurable knobs create the failure matrix; a fake guard/client record the call
-- ORDER so "order is the law" is pinned). Plus case 33, the real-runtime PTY proof:
-- real typed Insert keystrokes → two `apply` splices → `u` ×3 — driven by
-- tests/pty_undo_probe.py (skips LOUDLY when nvim/python/PTY is unavailable; never
-- a silent pass).
--
-- Run (run.sh Level 2c, or directly):
--   timeout 120 nvim --headless -u NONE -i NONE -n -S tests/splice_test.lua
-- Exits 0 green; 1 with the failing case named. Watchdog: 60 s.

vim.defer_fn(function()
  io.write("WATCHDOG: splice suite exceeded 60s — failing\n")
  vim.api.nvim_command("1cq!")
end, 60000)

local here = debug.getinfo(1, "S").source:sub(2):match("^(.*/)") or "./"
package.path = here .. "../lua/?.lua;" .. here .. "../lua/?/init.lua;" .. package.path

local splice = require("voice_typing.splice")

local T = { pass = 0, nfail = 0 }

local function repr(v)
  if type(v) == "string" then
    return string.format("%q", v)
  elseif type(v) == "table" then
    local parts = {}
    for k, val in pairs(v) do
      parts[#parts + 1] = tostring(k) .. "=" .. repr(val)
    end
    return "{" .. table.concat(parts, ", ") .. "}"
  end
  return tostring(v)
end

local function ok(cond, label, detail)
  if cond then
    T.pass = T.pass + 1
  else
    T.nfail = T.nfail + 1
    io.write("FAIL " .. tostring(label) .. (detail and (" — " .. tostring(detail)) or "") .. "\n")
  end
end

local function eq(got, want, label)
  if got == want then
    T.pass = T.pass + 1
  else
    T.nfail = T.nfail + 1
    io.write(string.format("FAIL %s — got %s, want %s\n", tostring(label), repr(got), repr(want)))
  end
end

-- ---------------------------------------------------------------------------
-- The recorder world.
-- ---------------------------------------------------------------------------

local UNDO_CMD = "let &l:undolevels = &l:undolevels"

local function new_world(over)
  local w = {
    buf = "B1",
    win = "W1",
    lines = { "hello world" },
    cursor = { 1, 5 }, -- {1-based row, 0-based BYTE col} (nvim_win_get_cursor units)
    tick = 7,
    mode = "i",
    -- knobs (the failure matrix):
    live = true, -- guard liveness at assert time
    live_reason = "mode_change",
    raise_set_text = false, -- set_text throws (Pi "ambiguity, not verdict")
    throw_after_apply = false, -- ...but AFTER applying + ticking (thrown + exact read-back)
    drop_cursor_move = false, -- neither set_text nor set_cursor moves the caret
    tick_bump = 1, -- what one edit advances the tick by (2 = a concurrent editor won)
    ack_result = true,
    repin_ok = true, -- post-advance assert_live still green
    -- recorders:
    order = {}, -- every seam call, in order
    warns = {},
    set_text_calls = 0,
    ack_calls = 0,
    assert_live_calls = 0,
    fingerprint_calls = 0,
  }
  for k, v in pairs(over or {}) do
    w[k] = v
  end

  local function rec(s)
    w.order[#w.order + 1] = s
  end

  w.deps = {
    get_lines = function(buf, s, e)
      rec("get_lines")
      local out = {}
      for i = s + 1, e do
        out[#out + 1] = w.lines[i]
      end
      return out
    end,
    set_text = function(buf, sr, sc, er, ec, replacement)
      w.set_text_calls = w.set_text_calls + 1
      w.last_set_text = { buf, sr, sc, er, ec, replacement[1] }
      rec("set_text")
      if w.raise_set_text and not w.throw_after_apply then
        error("boom") -- thrown BEFORE applying: nothing changed (read-back will differ)
      end
      -- Simulate an honest nvim: apply the bytes, bump the tick, leave the caret
      -- after the inserted text (nvim_buf_set_text moves the caret to the insert end).
      local line = w.lines[sr + 1] or ""
      w.lines[sr + 1] = line:sub(1, sc) .. replacement[1] .. line:sub(ec + 1)
      w.tick = w.tick + w.tick_bump
      if not w.drop_cursor_move then
        w.cursor = { sr + 1, sc + #replacement[1] }
      end
      if w.raise_set_text and w.throw_after_apply then
        error("boom-after") -- thrown AFTER applying: read-back is exact ⇒ applied
      end
    end,
    get_cursor = function(win)
      rec("get_cursor")
      return w.cursor[1], w.cursor[2]
    end,
    set_cursor = function(win, pos)
      rec("set_cursor:" .. pos[1] .. "," .. pos[2])
      if not w.drop_cursor_move then
        w.cursor = { pos[1], pos[2] }
      end
    end,
    get_changedtick = function(buf)
      rec("get_tick")
      return w.tick
    end,
    cmd = function(str)
      rec("cmd:" .. str)
    end,
    warn = function(msg)
      w.warns[#w.warns + 1] = msg
      rec("warn")
    end,
  }

  w.cp = { buf = w.buf, win = w.win, row = w.cursor[1], col = w.cursor[2], tick = w.tick, mode = "i" }

  w.guard = {
    checkpoint = w.cp,
    dead = false,
    revocation_reason = nil,
    _world = w,
  }
  function w.guard:assert_live()
    w.assert_live_calls = w.assert_live_calls + 1
    rec("assert_live")
    -- The re-pin failure knob: the world moved on between the edit and the advance.
    if w.repin_ok == false and w.assert_live_calls >= 2 then
      return nil, "edit"
    end
    if w.guard.dead or not w.guard.checkpoint then
      return nil, w.guard.revocation_reason or "not_pinned"
    end
    if not w.live then
      return nil, w.live_reason
    end
    local cp = w.guard.checkpoint
    if w.tick ~= cp.tick then
      return nil, "edit"
    end
    if w.cursor[1] ~= cp.row or w.cursor[2] ~= cp.col then
      return nil, "caret_move"
    end
    if w.mode ~= "i" then
      return nil, "mode_change"
    end
    return cp, nil
  end
  function w.guard:run_own_mutation(fn)
    rec("bracket_begin")
    local rs = { pcall(fn) }
    rec("bracket_end")
    if not rs[1] then
      error(rs[2]) -- the splice's failure propagates; the guard did NOT revoke on it
    end
    return unpack(rs, 2)
  end
  function w.guard:revoke(reason)
    if w.guard.dead then
      return
    end
    w.guard.dead = true
    w.guard.revocation_reason = reason
    w.guard.checkpoint = nil
    rec("revoke:" .. reason)
  end
  function w.guard:_capture_fingerprint()
    w.fingerprint_calls = w.fingerprint_calls + 1
    rec("fingerprint")
  end

  w.client = {
    acks = {},
  }
  function w.client:ack(seq)
    w.ack_calls = w.ack_calls + 1
    w.client.acks[#w.client.acks + 1] = seq
    rec("ack:" .. seq)
    return w.ack_result
  end

  return w
end

local function idx(w, what)
  for i, s in ipairs(w.order) do
    if s == what then
      return i
    end
  end
  return nil
end

local function before(w, a, b, label)
  local ia, ib = idx(w, a), idx(w, b)
  ok(ia ~= nil and ib ~= nil and ia < ib, label,
    string.format("order: %s@%s %s@%s", a, tostring(ia), b, tostring(ib)))
end

local function apply(w, text, seq)
  return splice.apply(w.guard, w.client, { seq = seq or 1, text = text }, w.deps)
end

-- ---------------------------------------------------------------------------
-- 1-18. The 18 shared `pad` fixture vectors (the oracle) through splice_padding.
-- ---------------------------------------------------------------------------

local fixture_path = here .. "../../../tests/fixtures/editor_v1.json"
local fh = assert(io.open(fixture_path, "r"), "fixture not found: " .. fixture_path)
local raw = fh:read("*a")
fh:close()
-- vim.json.decode is STRICTER than JSON: the fixture's lone-surrogate escapes
-- (\ud800 — the only ones, verified by S1's vectors.lua) must be masked first.
raw = raw:gsub("\\ud800", "<lone-surrogate>")
local fixture = vim.json.decode(raw)

local n_pad = 0
for _, case in ipairs(fixture.cases) do
  if case.kind == "pad" then
    n_pad = n_pad + 1
    local left, right = splice.splice_padding(case.before, case.text, case.after)
    ok(left == case.expect[1] and right == case.expect[2],
      "pad vector " .. case.name,
      string.format("got (%q, %q), want (%q, %q)", left, right, case.expect[1], case.expect[2]))
  end
end
eq(n_pad, 18, "fixture pad-vector count")

-- ---------------------------------------------------------------------------
-- 19. Lua whitespace/code-point traps beyond the fixture (Critical #9).
-- ---------------------------------------------------------------------------

eq(select(1, splice.splice_padding("x\28", "y", "")), "", "U+001C before ⇒ no left pad (str.isspace)")
eq(select(2, splice.splice_padding("", "y", "\194\160")), "", "NBSP after ⇒ no right pad")
eq(select(1, splice.splice_padding("\240\159\171\161", "y", "")), " ", "astral neighbour is NOT ws ⇒ left pad")
eq(select(1, splice.splice_padding("(", "y", "")), "", "opener suppresses left")
eq(select(2, splice.splice_padding("", "y", ";")), "", "closer suppresses right")
eq(select(2, splice.splice_padding("", "y", "日")), " ", "CJK after is not ws/closer ⇒ right pad")

-- 20. Code-point iteration (byte iteration would read a CONTINUATION BYTE as the
--     "last char" and misjudge the pad): the decisive pinned behaviors —
eq(select(1, splice.splice_padding("日本", "x", "")), " ", "code-point tail: 日本 ⇒ left pad")
eq(select(1, splice.splice_padding("日\40", "x", "")), "", "opener '(' tail suppresses left")
eq(select(2, splice.splice_padding("", "x", "\226\128\172")), " ", "U+3012 ⟪ is not a closer ⇒ right pad")

-- 21. Insertability classes (Critical #8).
local not_insertable = { "\r", "\n", "\t", "\0", "\127", "\194\133", "\226\128\168", "\226\128\169" }
for _, bad in ipairs(not_insertable) do
  eq(splice.is_insertable_exactly(bad), false, "not insertable: " .. repr(bad))
end
eq(splice.is_insertable_exactly("\237\160\128"), false, "lone surrogate U+D800 refused")
eq(splice.is_insertable_exactly("\192\128"), false, "overlong C0 80 refused")
eq(splice.is_insertable_exactly("\226"), false, "truncated UTF-8 refused")
eq(splice.is_insertable_exactly("Zoë — naïve 🫡"), true, "rich valid UTF-8 insertable")
eq(splice.is_insertable_exactly("日本語テキスト"), true, "CJK insertable")
eq(splice.is_insertable_exactly("\194\160"), true, "NBSP payload is insertable (ws, not a control)")

-- ---------------------------------------------------------------------------
-- 22. The boundary guard (Critical #2 — the silent-corruption footgun).
-- ---------------------------------------------------------------------------

local w = new_world({ lines = { "日" }, cursor = { 1, 1 } }) -- col 1 = inside 日's 3 bytes
local out = apply(w, "x")
eq(out.kind, "refused", "boundary: refused")
eq(out.reason, "boundary", "boundary: reason boundary")
eq(w.set_text_calls, 0, "boundary: ZERO set_text calls")
eq(w.order[#w.order], "revoke:caret_out_of_range", "boundary: revoke caret_out_of_range")
eq(#w.warns, 1, "boundary: one warning")
eq(w.ack_calls, 0, "boundary: never acked")

-- col past the end also refuses:
w = new_world({ cursor = { 1, 99 } })
out = apply(w, "x")
eq(out.kind, "refused", "boundary: col past EOL refused")
eq(w.set_text_calls, 0, "boundary: col past EOL, zero set_text")

-- an ASCII boundary col passes the guard (control for the case above):
w = new_world({})
out = apply(w, "x")
eq(out.kind, "applied", "boundary control: ASCII col applies")

-- ---------------------------------------------------------------------------
-- 23. The applied path — one set_text, byte caret, read-back, advance, ack LAST.
-- ---------------------------------------------------------------------------

w = new_world({})
out = apply(w, "x")
eq(out.kind, "applied", "applied: outcome")
eq(out.caret.row, 1, "applied: caret row")
eq(out.caret.col, 7, "applied: caret col = col + #payload (bytes; payload ' x')")
eq(w.set_text_calls, 1, "applied: exactly ONE set_text")
eq(w.last_set_text[1], "B1", "applied: set_text buf")
eq(w.last_set_text[2], 0, "applied: set_text start row (0-based)")
eq(w.last_set_text[3], 5, "applied: set_text start col (the pinned BYTE offset)")
eq(w.last_set_text[4], 0, "applied: set_text end row (zero-width)")
eq(w.last_set_text[5], 5, "applied: set_text end col (zero-width)")
eq(w.last_set_text[6], " x", "applied: payload = pad + text (§C)")
eq(w.ack_calls, 1, "applied: ack exactly once")
eq(w.warns[1], nil, "applied: no warning")
eq(w.cp.col, 7, "applied: checkpoint col advanced")
eq(w.cp.tick, 8, "applied: checkpoint tick advanced by exactly 1")
eq(w.fingerprint_calls, 1, "applied: fingerprint recaptured once")
before(w, "cmd:" .. UNDO_CMD, "set_text", "applied: undo boundary BEFORE the edit")
before(w, "bracket_end", "ack:1", "applied: ack AFTER the bracket")
before(w, "fingerprint", "ack:1", "applied: advance before ack")

-- ---------------------------------------------------------------------------
-- 24. The undo boundary precedes EVERY set_text (one u per final — the mechanism).
-- ---------------------------------------------------------------------------

w = new_world({})
apply(w, "x", 1)
apply(w, "y", 2)
local cmds, sets = {}, {}
for i, s in ipairs(w.order) do
  if s == "cmd:" .. UNDO_CMD then
    cmds[#cmds + 1] = i
  elseif s == "set_text" then
    sets[#sets + 1] = i
  end
end
eq(#cmds, 2, "two finals: two undo boundaries")
eq(#sets, 2, "two finals: two set_text calls")
ok(cmds[1] < sets[1] and cmds[2] < sets[2], "undo boundary precedes each set_text")

-- ---------------------------------------------------------------------------
-- 25. Uncertainty: read-back is the only truth (Criticals #6/#7).
-- ---------------------------------------------------------------------------

-- (a) thrown set_text + differing read-back ⇒ uncertain, no ack, no second attempt.
w = new_world({ raise_set_text = true })
out = apply(w, "x")
eq(out.kind, "uncertain", "thrown+mismatch: uncertain")
eq(out.reason, "readback", "thrown+mismatch: reason readback")
eq(w.set_text_calls, 1, "thrown+mismatch: NO second attempt")
eq(w.ack_calls, 0, "thrown+mismatch: never acked")
eq(#w.warns, 1, "thrown+mismatch: one warning")
eq(w.order[#w.order], "revoke:uncertain", "thrown+mismatch: revoke uncertain")

-- (b) thrown set_text + EXACT read-back ⇒ applied (read-back is the only truth; Pi parity).
w = new_world({ raise_set_text = true, throw_after_apply = true })
out = apply(w, "x")
eq(out.kind, "applied", "thrown+exact: applied (read-back decides)")
eq(w.ack_calls, 1, "thrown+exact: acked once")

-- (c) caret drift ⇒ uncertain(caret).
w = new_world({ drop_cursor_move = true })
out = apply(w, "x")
eq(out.kind, "uncertain", "caret drift: uncertain")
eq(out.reason, "caret", "caret drift: reason caret")
eq(w.ack_calls, 0, "caret drift: never acked")

-- (d) tick advanced by ≠1 (a plugin edited concurrently) ⇒ uncertain(tick).
w = new_world({ tick_bump = 2 })
out = apply(w, "x")
eq(out.kind, "uncertain", "tick≠+1: uncertain")
eq(out.reason, "tick", "tick≠+1: reason tick")

-- ---------------------------------------------------------------------------
-- 26. Re-pin failure ⇒ uncertain(re_pin_failed), no ack.
-- ---------------------------------------------------------------------------

w = new_world({ repin_ok = false })
out = apply(w, "x")
eq(out.kind, "uncertain", "re-pin fail: uncertain")
eq(out.reason, "re_pin_failed", "re-pin fail: reason")
eq(w.ack_calls, 0, "re-pin fail: never acked")
eq(#w.warns, 1, "re-pin fail: one warning")

-- ---------------------------------------------------------------------------
-- 27. ack false ⇒ one warning, revoke(client_lost), ack called once.
-- ---------------------------------------------------------------------------

w = new_world({ ack_result = false })
out = apply(w, "x")
eq(out.kind, "uncertain", "ack false: uncertain")
eq(out.reason, "ack", "ack false: reason")
eq(w.ack_calls, 1, "ack false: called once (never twice)")
eq(w.order[#w.order], "revoke:client_lost", "ack false: revoke client_lost")
eq(#w.warns, 1, "ack false: one warning")

-- ---------------------------------------------------------------------------
-- 28. Not live at offer time ⇒ revoked, ZERO set_text, no ack, silent (S2 sent lost()).
-- ---------------------------------------------------------------------------

w = new_world({ live = false, live_reason = "mode_change" })
out = apply(w, "x")
eq(out.kind, "revoked", "not live: revoked")
eq(out.reason, "mode_change", "not live: S2's reason passed through")
eq(w.set_text_calls, 0, "not live: zero set_text")
eq(w.ack_calls, 0, "not live: never acked")
eq(#w.warns, 0, "not live: silent (delivery is already dead)")

-- ---------------------------------------------------------------------------
-- 29. Empty text ⇒ zero_diff + ack, ZERO edits, no re-pin.
-- ---------------------------------------------------------------------------

w = new_world({})
out = apply(w, "")
eq(out.kind, "zero_diff", "empty: zero_diff")
eq(w.set_text_calls, 0, "empty: zero edits")
eq(w.ack_calls, 1, "empty: acked once")
eq(w.cp.tick, 7, "empty: checkpoint untouched")
eq(#w.warns, 0, "empty: no warning")

-- ---------------------------------------------------------------------------
-- 30. Not insertable ⇒ refused, zero set_text, revoke(not_insertable).
-- ---------------------------------------------------------------------------

w = new_world({})
out = apply(w, "line1\r\nline2")
eq(out.kind, "refused", "not insertable: refused")
eq(out.reason, "not_insertable", "not insertable: reason")
eq(w.set_text_calls, 0, "not insertable: zero set_text")
eq(w.order[#w.order], "revoke:not_insertable", "not insertable: revoke")
eq(#w.warns, 1, "not insertable: one warning")

-- ---------------------------------------------------------------------------
-- 31. Bracket containment: boundary + set_text + caret INSIDE; read-back + advance
--     + ack AFTER (PRP Critical #1 order — the bracket is edit-only; note research
--     §3 test 31 wanted the re-pin inside, the PRP's ordering law wins).
-- ---------------------------------------------------------------------------

w = new_world({})
apply(w, "x")
local bb, be = idx(w, "bracket_begin"), idx(w, "bracket_end")
ok(bb ~= nil and be ~= nil and bb < be, "bracket: opens and closes")
for _, s in ipairs({ "cmd:" .. UNDO_CMD, "set_text", "set_cursor:1,7" }) do
  local i = idx(w, s)
  ok(i ~= nil and bb < i and i < be, "inside bracket: " .. s)
end
for _, s in ipairs({ "get_cursor", "get_tick", "ack:1" }) do
  local i = idx(w, s)
  ok(i ~= nil and i > be, "after bracket: " .. s)
end

-- ---------------------------------------------------------------------------
-- 32. Two sequential offers: byte math accumulates across finals.
-- ---------------------------------------------------------------------------

w = new_world({})
local o1 = apply(w, "x", 1) -- payload " x" → col 7
local o2 = apply(w, "y", 2) -- payload " y" → col 9
eq(o1.kind, "applied", "seq: first applied")
eq(o2.kind, "applied", "seq: second applied")
eq(o1.caret.col, 7, "seq: first caret col")
eq(o2.caret.col, 9, "seq: second caret col (byte math across finals)")
eq(w.cp.tick, 9, "seq: checkpoint advanced twice")
eq(w.cp.col, 9, "seq: checkpoint caret advanced twice")
eq(w.set_text_calls, 2, "seq: two set_text")
eq(w.ack_calls, 2, "seq: two acks (once each, in order)")
eq(w.client.acks[1], 1, "seq: ack order 1")
eq(w.client.acks[2], 2, "seq: ack order 2")

-- ---------------------------------------------------------------------------
-- 33. The real-runtime PTY case — genuine Insert session, real typed keystrokes,
--     two apply() splices, then u ×3 (research §1's live-verified numbers).
--     Loud SKIP when the driver/python/nvim is unavailable — never a silent pass.
-- ---------------------------------------------------------------------------

if os.getenv("VOICE_SPLICE_PTY") == "1" then
  -- We ARE the probe session: the results only finalize after the undo phase, so the
  -- in-session assertion would race. The DRIVER asserts (pty_undo_probe.py) and the
  -- run.sh Level-2c invocation below asserts from the results file it wrote.
  io.write("PTY session: splice_test loaded inside the probe (assertions by the driver)\n")
  T.pass = T.pass + 1
else
  local repo = here .. "../.."
  local py = repo .. "/../../.venv/bin/python"
  if vim.fn.executable(py) ~= 1 then
    py = "python3"
  end
  local driver = here .. "pty_undo_probe.py"
  if vim.fn.filereadable(driver) ~= 1 or vim.fn.executable("nvim") ~= 1 then
    io.write("SKIP: real-runtime undo case (no nvim/PTY driver)\n")
  else
    local rpath = "/tmp/vt-splice-results-" .. tostring(os.time()) .. "-" .. tostring(math.random(1000, 9999)) .. ".json"
    local out = vim.fn.system(string.format(
      "VOICE_SPLICE_PTY_RESULTS=%q timeout 90 %q %q", rpath, py, driver))
    local code = vim.v.shell_error
    io.write(out)
    if code == 3 then
      os.remove(rpath)
      io.write("SKIP: real-runtime undo case (driver reports nvim/PTY unavailable)\n")
    elseif code ~= 0 then
      os.remove(rpath)
      ok(false, "PTY undo case: driver failed", "exit " .. tostring(code))
    else
      local f = io.open(rpath, "r")
      os.remove(rpath)
      if not f then
        ok(false, "PTY undo case: no results file", rpath)
      else
        local res = vim.json.decode(f:read("*a"))
        f:close()
        eq(res.AFTER_USER.line, "pre post USER ", "PTY: typed line")
        eq(res.AFTER_USER.caret.col, 14, "PTY: typed caret")
        eq(res.AFTER_USER.mode, "i", "PTY: insert mode")
        eq(res.SPLICE1.outcome.kind, "applied", "PTY: splice1 applied")
        eq(res.SPLICE1.outcome.caret.col, 18, "PTY: splice1 caret")
        eq(res.SPLICE1.state.line, "pre post USER one ", "PTY: splice1 line")
        eq(res.SPLICE1.state.mode, "i", "PTY: splice1 keeps Insert")
        eq(res.SPLICE2.outcome.kind, "applied", "PTY: splice2 applied")
        eq(res.SPLICE2.outcome.caret.col, 22, "PTY: splice2 caret")
        eq(res.SPLICE2.state.line, "pre post USER one two ", "PTY: splice2 line")
        eq(res.SPLICE2.acked[1], 1, "PTY: splice1 acked")
        eq(res.SPLICE2.acked[2], 2, "PTY: splice2 acked")
        eq(res.UNDO1.line, "pre post USER one ", "PTY: u1 removes exactly one final")
        eq(res.UNDO1.caret.col, 17, "PTY: u1 caret")
        eq(res.UNDO1.mode, "n", "PTY: u1 in normal mode")
        eq(res.UNDO2.line, "pre post USER ", "PTY: u2 restores the pre-splice text")
        eq(res.UNDO2.caret.col, 13, "PTY: u2 caret")
        eq(res.UNDO3.line, "", "PTY: u3 removes the user block as one change")
        eq(res.UNDO3.caret.col, 0, "PTY: u3 caret")
        eq(res.SPLICE2.state.tick - res.AFTER_USER.tick, 2, "PTY: each splice bumped tick by exactly 1")
      end
    end
  end
end

-- ---------------------------------------------------------------------------

if T.nfail == 0 then
  io.write(string.format("splice_test: ALL GREEN (%d assertions)\n", T.pass))
  vim.api.nvim_command("qa!")
else
  io.write(string.format("splice_test: %d FAILURES, %d passed\n", T.nfail, T.pass))
  vim.api.nvim_command("1cq!")
end

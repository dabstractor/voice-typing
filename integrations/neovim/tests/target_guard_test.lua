-- tests/target_guard_test.lua — S2 hermetic suite (PRD P1.M2.T2.S2).
--
-- A mocked api facade (in-memory buffer model: lines/cursor/tick/mode/options/valid/
-- loaded flags), a QUEUEING mock vim.schedule (tests flush explicitly — that is what
-- makes the stale-closure/generation cases provable), and a mock client recording lost()
-- order. NO real daemon, NO real transport. The ONE real-runtime case at the end runs
-- against the REAL vim.api of the hosting headless nvim (guarded: skipped cleanly when
-- not under nvim) and proves the risky live wiring — attach/autocmd/schedule/detach.
--
-- Run (run.sh Level 2b, or directly):
--   timeout 60 nvim --headless -u NONE -i NONE -n -S tests/target_guard_test.lua
-- Exits 0 green; 1 with the failing case named. Watchdog: 45 s (Critical #8/AGENTS.md).

-- Watchdog: a wedged suite can never hang the runner.
vim.defer_fn(function()
  io.write("WATCHDOG: target/guard suite exceeded 45s — failing\n")
  vim.api.nvim_command("1cq!")
end, 45000)

local here = debug.getinfo(1, "S").source:sub(2):match("^(.*/)") or "./"
package.path = here .. "../lua/?.lua;" .. here .. "../lua/?/init.lua;" .. package.path

local target = require("voice_typing.target")
local guard = require("voice_typing.guard")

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
    local msg = "FAIL " .. tostring(label)
    if detail then
      msg = msg .. " — " .. tostring(detail)
    end
    io.write(msg .. "\n")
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
-- The mock world: state + api facade + queueing vim + recording client.
-- ---------------------------------------------------------------------------

local function new_state(over)
  local s = {
    lines = { "hello world", "second line" },
    cursor = { 1, 5 }, -- {1-based row, 0-based BYTE col}
    tick = 7,
    mode = "i",
    cur_win = "W1",
    cur_buf = "B1",
    options = { buftype = "", modifiable = true, readonly = false, filetype = "" },
    win_valid = true,
    buf_valid = true,
    buf_loaded = true,
    attach_calls = 0,
    attach_cbs = nil,
    attach_removed = false, -- set when a callback answers true (detach mechanic)
    augroup_id = 0,
    autocmds = {}, -- { {event, opts} }
    deleted_autocmds = {},
    deleted_groups = {},
    scheduled = {}, -- queued closures (mock vim.schedule)
    events = {}, -- ordering log: "attach" / "detach" / "lost"
    client_lost_calls = 0,
  }
  for k, v in pairs(over or {}) do
    s[k] = v
  end
  return s
end

local function make_api(s)
  return {
    nvim_get_current_win = function()
      return s.cur_win
    end,
    nvim_get_current_buf = function()
      return s.cur_buf
    end,
    nvim_win_is_valid = function()
      return s.win_valid
    end,
    nvim_buf_is_valid = function()
      return s.buf_valid
    end,
    nvim_buf_is_loaded = function()
      return s.buf_loaded
    end,
    nvim_win_get_cursor = function()
      return s.cursor
    end,
    nvim_buf_get_changedtick = function()
      return s.tick
    end,
    nvim_get_mode = function()
      return { mode = s.mode }
    end,
    nvim_get_option_value = function(name, _)
      return s.options[name]
    end,
    nvim_buf_get_lines = function(_, a, e, _)
      local out = {}
      local last = (e == -1) and #s.lines or e
      for i = a + 1, last do
        out[#out + 1] = s.lines[i]
      end
      return out
    end,
    nvim_buf_attach = function(_, _, cbs)
      s.attach_calls = s.attach_calls + 1
      s.attach_cbs = cbs
      s.events[#s.events + 1] = "attach"
      return true
    end,
    nvim_create_augroup = function()
      s.augroup_id = s.augroup_id + 1
      return s.augroup_id
    end,
    nvim_create_autocmd = function(ev, opts)
      s.autocmds[#s.autocmds + 1] = { event = ev, opts = opts }
      return #s.autocmds
    end,
    nvim_del_autocmd = function(id)
      s.deleted_autocmds[id] = true
    end,
    nvim_del_augroup_by_id = function(id)
      s.deleted_groups[id] = true
      s.events[#s.events + 1] = "detach" -- ordering marker: augroup deleted
    end,
  }
end

local function make_mock_vim(s)
  return {
    schedule = function(fn)
      s.scheduled[#s.scheduled + 1] = fn
    end,
  }
end

local function make_client(s)
  return {
    lost = function()
      s.client_lost_calls = s.client_lost_calls + 1
      s.events[#s.events + 1] = "lost"
    end,
  }
end

local function make_guard(s, deps_over)
  local deps = {
    api = make_api(s),
    vim = make_mock_vim(s),
    client = function()
      return make_client(s)
    end,
    session_id = "s-1",
  }
  for k, v in pairs(deps_over or {}) do
    deps[k] = v
  end
  return guard.new(deps), deps
end

-- Event drivers (mock-only): simulate real nvim behavior through the recorded hooks.

local function fire_bytes(s, with_line_change)
  s.tick = s.tick + 1
  if with_line_change then
    s.lines[1] = s.lines[1] .. "!"
  end
  if s.attach_cbs and s.attach_cbs.on_bytes then
    if s.attach_cbs.on_bytes(s.cur_buf, s.tick, 0, 0, 0, 0, 0) == true then
      s.attach_removed = true -- callback returned true = detached
    end
  end
end

local function fire_autocmd(s, event, arg)
  for _, a in ipairs(s.autocmds) do
    if a.event == event then
      a.opts.callback(arg or s.cur_buf)
    end
  end
end

local function flush(s)
  local q = s.scheduled
  s.scheduled = {}
  for _, fn in ipairs(q) do
    fn()
  end
end

-- ---------------------------------------------------------------------------
-- 1. Refusals — each ineligible case refuses with exactly ONE visible reason
--    (ok=false, reason, client NEVER touched, nothing live).
-- ---------------------------------------------------------------------------

local function assert_refusal(label, result, want_reason, s)
  ok(result.ok == false, label .. ": refused")
  eq(result.reason, want_reason, label .. ": reason")
  if s then
    eq(s.client_lost_calls, 0, label .. ": client untouched")
  end
end

local function case_refusal_not_mounted()
  local g = guard.new({ deps_missing = true }) -- no api at all
  assert_refusal("not_mounted", g:pin({}), "not_mounted")
  ok(g.live == false, "not_mounted: nothing live")
end

local function case_refusal_unsupported_editor()
  local s = new_state()
  local g, deps = make_guard(s)
  deps.api.nvim_win_get_cursor = nil -- editor lacks a required API surface
  assert_refusal("unsupported_editor", g:pin({}), "unsupported_editor", s)
end

local function case_refusal_unsupported_mode()
  local s = new_state({ mode = "n" })
  local g = make_guard(s)
  assert_refusal("unsupported_mode(normal)", g:pin({}), "unsupported_mode", s)
end

local function case_refusal_selection_visual()
  for _, m in ipairs({ "v", "V", "\22" }) do
    local s = new_state({ mode = m })
    local g = make_guard(s)
    assert_refusal("selection_present(mode=" .. m .. ")", g:pin({}), "selection_present", s)
  end
end

local function case_refusal_special_buffer()
  local s = new_state({ options = { buftype = "terminal", modifiable = true, readonly = false, filetype = "" } })
  local g = make_guard(s)
  assert_refusal("special_buffer(terminal)", g:pin({}), "special_buffer", s)
end

local function case_refusal_readonly()
  local s = new_state({ options = { buftype = "", modifiable = true, readonly = true, filetype = "" } })
  local g = make_guard(s)
  assert_refusal("readonly", g:pin({}), "readonly", s)
end

local function case_refusal_nonmodifiable()
  local s = new_state({ options = { buftype = "", modifiable = false, readonly = false, filetype = "" } })
  local g = make_guard(s)
  assert_refusal("nonmodifiable", g:pin({}), "nonmodifiable", s)
end

local function case_refusal_excluded()
  local s = new_state({ options = { buftype = "", modifiable = true, readonly = false, filetype = "fugitive" } })
  local g = make_guard(s)
  assert_refusal("excluded", g:pin({ excluded_ft = { fugitive = true } }), "excluded", s)
end

local function case_eligibility_direct()
  -- paste_marker is a caller-supplied fact (parity reason; no nvim detector in v1):
  eq(target.eligibility({
    win_valid = true, buf_valid = true, buf_loaded = true, buftype = "",
    modifiable = true, readonly = false, mode = "i", paste_marker = true,
  }), "paste_marker", "eligibility: paste_marker")
  -- an invalid/not-loaded buffer at pin time is not an ordinary live buffer:
  eq(target.eligibility({
    win_valid = true, buf_valid = true, buf_loaded = false, buftype = "",
    modifiable = true, readonly = false, mode = "i",
  }), "special_buffer", "eligibility: not-loaded buffer")
  -- the healthy facts table is eligible:
  eq(target.eligibility({
    win_valid = true, buf_valid = true, buf_loaded = true, buftype = "",
    modifiable = true, readonly = false, mode = "i",
  }), nil, "eligibility: healthy facts pass")
end

-- ---------------------------------------------------------------------------
-- 2. Pin successes + checkpoint contract
-- ---------------------------------------------------------------------------

local function case_pin_file_buffer()
  local s = new_state()
  local g = make_guard(s)
  local r = g:pin({ send_context = true })
  ok(r.ok == true, "pin file buffer: ok")
  local cp = r.checkpoint
  eq(cp.buf, "B1", "checkpoint.buf")
  eq(cp.win, "W1", "checkpoint.win")
  eq(cp.row, 1, "checkpoint.row (1-based)")
  eq(cp.col, 5, "checkpoint.col (0-based BYTES)")
  eq(cp.tick, 7, "checkpoint.tick")
  eq(cp.mode, "i", "checkpoint.mode")
  eq(cp.send_context, true, "checkpoint.send_context")
  eq(cp.session_id, "s-1", "checkpoint.session_id (local id)")
  eq(cp.pinned_text_len, 5, "checkpoint.pinned_text_len == #seed")
  -- privacy: the checkpoint NEVER stores the seed text (Critical #11):
  for k, v in pairs(cp) do
    ok(v ~= "hello", "checkpoint carries no seed text (key " .. tostring(k) .. ")")
  end
  ok(g.live == true, "pin file buffer: live")
  eq(s.attach_calls, 1, "pin file buffer: nvim_buf_attach wired")
  eq(g.checkpoint.session_id, "s-1", "guard exposes the checkpoint")
end

local function case_pin_scratch_buffer()
  -- verified live: scratch/no-name buffers carry buftype "" — they pin like file buffers
  -- (the unsaved Pi external draft is exactly this shape).
  local s = new_state({ options = { buftype = "", modifiable = true, readonly = false, filetype = "" } })
  local g = make_guard(s, { session_id = "scratch-pin" })
  local r = g:pin({})
  ok(r.ok == true, "pin scratch buffer: ok")
  eq(r.checkpoint.session_id, "scratch-pin", "scratch pin: session id")
end

-- ---------------------------------------------------------------------------
-- 3. Seed capture (PRD §4.8.1 A)
-- ---------------------------------------------------------------------------

local function case_seed_multiline_byte_prefix()
  local s = new_state({ lines = { "hello world", "second line" } })
  local api = make_api(s)
  eq(target.capture_seed(api, "B1", 1, 5, true), "hello", "seed: caret-row BYTE prefix")
  eq(target.capture_seed(api, "B1", 2, 3, true), "hello world\nsec", "seed: newline join across rows")
end

local function case_seed_never_past_caret()
  local s = new_state({ lines = { "alpha", "beta gamma", "delta" }, cursor = { 2, 4 } })
  local api = make_api(s)
  local seed = target.capture_seed(api, "B1", 2, 4, true)
  eq(seed, "alpha\nbeta", "seed: rows below caret and caret-row suffix never read")
end

local function case_seed_opt_out_and_whitespace()
  local s = new_state()
  local api = make_api(s)
  eq(target.capture_seed(api, "B1", 1, 5, false), "", "seed: send_context=false ⇒ empty")
  -- and the pin STILL succeeds, pinned delivery unchanged:
  local s2 = new_state()
  local g = make_guard(s2)
  local r = g:pin({ send_context = false })
  ok(r.ok == true, "opt-out: still pins")
  eq(r.seed, "", "opt-out: seed empty")
  eq(r.checkpoint.send_context, false, "opt-out: checkpoint records send_context=false")
  -- whitespace-only pre-caret text is unseeded but valid:
  local s3 = new_state({ lines = { "   ", "" }, cursor = { 2, 0 } })
  local api3 = make_api(s3)
  eq(target.capture_seed(api3, "B1", 2, 0, true), "", "seed: whitespace-only ⇒ empty")
end

local function case_seed_tail_truncation_code_point()
  -- 4201-byte body: "a" + 1400×"日" (3 bytes each). Cut index i = 4201-4096+1 = 106
  -- lands INSIDE a code point (byte 2 of 日 = continuation) → advance to the boundary.
  local big = "a" .. string.rep("日", 1400)
  local s = new_state({ lines = { big }, cursor = { 1, #big } })
  local api = make_api(s)
  local seed = target.capture_seed(api, "B1", 1, #big, true)
  -- cut i = 106 lands on 日#35's third byte → advance to the char boundary at 107:
  eq(#seed, 4095, "seed: tail cut ≤4096 bytes on a code-point boundary")
  ok((seed:byte(1) & 0xC0) ~= 0x80, "seed: starts on a UTF-8 code-point boundary")
  ok(#seed <= target.MAX_SEED_BYTES, "seed: never exceeds the 4 KiB cap")
  -- exactly-at-cap is NOT truncated:
  local exact = string.rep("x", 4096)
  local s2 = new_state({ lines = { exact }, cursor = { 1, 4096 } })
  eq(target.capture_seed(make_api(s2), "B1", 1, 4096, true), exact, "seed: 4096 bytes pass through")
  -- one byte over cuts from the TAIL (newest kept, oldest dropped):
  local s3 = new_state({ lines = { string.rep("y", 4097) }, cursor = { 1, 4097 } })
  local seed3 = target.capture_seed(make_api(s3), "B1", 1, 4097, true)
  eq(#seed3, 4096, "seed: 4097 → 4096")
  eq(seed3:byte(1), string.byte("y"), "seed: tail keeps the newest bytes")
end

-- ---------------------------------------------------------------------------
-- 4. Guard lifecycle — sticky revoke, ordering, refusal of resurrection
-- ---------------------------------------------------------------------------

local function case_revoke_idempotent_sticky()
  local s = new_state()
  local g = make_guard(s)
  ok(g:pin({}).ok == true, "revoke case: pinned")
  g:revoke("caret_move")
  g:revoke("caret_move") -- idempotent
  g:revoke("edit") -- a second reason does not overwrite the sticky one
  eq(s.client_lost_calls, 1, "revoke: lost() exactly once")
  eq(g.live, false, "revoke: not live")
  eq(g.checkpoint, nil, "revoke: checkpoint cleared")
  eq(g.revocation_reason, "caret_move", "revoke: reason sticky (first wins)")
end

local function case_revoke_order_synchronous()
  local s = new_state()
  local g = make_guard(s)
  g:pin({})
  s.events = {}
  g:revoke("edit")
  -- FIXED order (Critical #9): context cleared → detached → client:lost(), all before
  -- revoke() returns.
  eq(s.events[#s.events - 1], "detach", "revoke order: detach before lost")
  eq(s.events[#s.events], "lost", "revoke order: lost is last")
  eq(s.client_lost_calls, 1, "revoke order: exactly one lost")
  ok(s.deleted_groups[s.augroup_id] == true, "revoke order: augroup deleted")
end

local function case_dead_guard_refuses_pin()
  local s = new_state()
  local g = make_guard(s)
  g:pin({})
  g:revoke("shutdown")
  local calls = s.attach_calls
  local r = g:pin({})
  ok(r.ok == false, "dead guard: pin refuses (never resurrects)")
  eq(r.reason, "unsupported", "dead guard: Pi-parity refusal reason")
  eq(s.attach_calls, calls, "dead guard: no new attach")
end

-- ---------------------------------------------------------------------------
-- 5. Observations → reasons (PRD (e); every invalidation class)
-- ---------------------------------------------------------------------------

local function pin_guard(s, opts)
  local g = make_guard(s)
  ok(g:pin(opts or {}).ok == true, "observation case: pinned")
  return g
end

local function case_observe_edit_and_return()
  -- Tick moved, text+caret RESTORED (edit + undo) ⇒ edit_and_return — still a LOSS
  -- (Critical #3: never forgive because the text matches).
  local s = new_state()
  local g = pin_guard(s)
  fire_bytes(s, false) -- tick bumps; lines unchanged (the undo completed)
  flush(s)
  eq(g.revocation_reason, "edit_and_return", "edit-and-return: tick moved, text restored")
  eq(s.client_lost_calls, 1, "edit-and-return: lost() once")
end

local function case_observe_edit()
  local s = new_state()
  local g = pin_guard(s)
  fire_bytes(s, true) -- tick bumps AND text changes
  flush(s)
  eq(g.revocation_reason, "edit", "edit: tick moved, text differs")
end

local function case_observe_caret_move()
  -- Caret-only move: tick UNCHANGED (verified) — caught by the CursorMovedI autocmd.
  local s = new_state()
  local g = pin_guard(s)
  s.cursor = { 1, 6 }
  fire_autocmd(s, "CursorMovedI")
  flush(s)
  eq(g.revocation_reason, "caret_move", "caret move: autocmd observed, tick untouched")
end

local function case_observe_mode_change_and_selection()
  local s = new_state()
  local g = pin_guard(s)
  s.mode = "n"
  fire_autocmd(s, "InsertLeave")
  flush(s)
  eq(g.revocation_reason, "mode_change", "InsertLeave ⇒ mode_change")

  local s2 = new_state()
  local g2 = pin_guard(s2)
  s2.mode = "\22" -- visual block (verified mode string)
  fire_autocmd(s2, "ModeChanged")
  flush(s2)
  eq(g2.revocation_reason, "selection", "visual block ⇒ selection")
end

local function case_observe_replaced()
  -- window switch:
  local s = new_state()
  local g = pin_guard(s)
  s.cur_win = "W2"
  fire_autocmd(s, "WinEnter")
  flush(s)
  eq(g.revocation_reason, "replaced", "window switch ⇒ replaced")

  -- buffer switch (BufEnter): nvim fires BufEnter AFTER entering, so the CURRENT buffer
  -- is the new one at callback time — model reality:
  local s2 = new_state()
  local g2 = pin_guard(s2)
  s2.cur_buf = "B2"
  fire_autocmd(s2, "BufEnter", "B2")
  flush(s2)
  eq(g2.revocation_reason, "replaced", "buffer switch ⇒ replaced")

  -- unload: is_valid STAYS true while is_loaded flips false (Critical #4) — the
  -- observation must catch it via the autocmd, not the handle lie.
  local s3 = new_state({ buf_loaded = true })
  local g3 = pin_guard(s3)
  s3.buf_loaded = false -- bdelete! aftermath (is_valid still true)
  fire_autocmd(s3, "BufUnload")
  flush(s3)
  eq(g3.revocation_reason, "replaced", "unload (valid handle, unloaded) ⇒ replaced")
  ok(s3.buf_valid == true, "unload case: is_valid was still true (the handle lies)")
end

local function case_observe_shutdown()
  local s = new_state()
  local g = pin_guard(s)
  fire_autocmd(s, "VimLeavePre")
  flush(s)
  eq(g.revocation_reason, "shutdown", "VimLeavePre ⇒ shutdown")
end

-- ---------------------------------------------------------------------------
-- 6. The own-mutation bracket (the ONE exemption — Critical #5)
-- ---------------------------------------------------------------------------

local function case_own_mutation_bracket()
  local s = new_state()
  local g = pin_guard(s)
  g:run_own_mutation(function()
    fire_bytes(s, true) -- S3's own splice ticks the buffer (own edits DO fire on_bytes)
    flush(s)
  end)
  ok(g.live == true, "own mutation: bracket suppresses the self-edit")
  eq(s.client_lost_calls, 0, "own mutation: no lost()")
  fire_bytes(s, true) -- outside the bracket the same trigger revokes
  flush(s)
  ok(g.live == false, "own mutation: after the bracket the guard observes again")
end

-- ---------------------------------------------------------------------------
-- 7. Detach + generation (Criticals #1/#10)
-- ---------------------------------------------------------------------------

local function case_detach_after_revoke()
  local s = new_state()
  local g = pin_guard(s)
  g:revoke("edit")
  fire_bytes(s, true) -- post-revoke callback
  ok(s.attach_removed == true, "detach: attach callback returned true")
  eq(s.client_lost_calls, 1, "detach: no second lost()")
  for _, id in ipairs({ 1, 2, 3, 4, 5, 6, 7, 8, 9 }) do
    if s.autocmds[id] then
      ok(s.deleted_autocmds[id] == true, "detach: autocmd " .. s.autocmds[id].event .. " deleted")
    end
  end
end

local function case_stale_scheduled_closure_never_acts()
  local s = new_state()
  local g = pin_guard(s)
  fire_bytes(s, true) -- queues an observation (generation captured)
  g:revoke("caret_move") -- revokes BEFORE the flush; gen bumped
  flush(s) -- the stale closure runs now — and must no-op
  eq(s.client_lost_calls, 1, "generation: stale closure does not double-lost")
  eq(g.revocation_reason, "caret_move", "generation: sticky reason preserved")
  ok(g.live == false, "generation: nothing resurrected")
end

-- ---------------------------------------------------------------------------
-- 8. assert_live — the recheck set S3 consumes before each splice
-- ---------------------------------------------------------------------------

local function case_assert_live()
  local s = new_state()
  local g = pin_guard(s)
  local cp, reason = g:assert_live()
  ok(cp ~= nil and reason == nil, "assert_live: green pin returns cp")
  eq(cp.col, 5, "assert_live: checkpoint is the pinned one")

  -- unloaded buffer (is_valid true / is_loaded false — the handle lie):
  local s2 = new_state()
  local g2 = pin_guard(s2)
  s2.buf_loaded = false
  local _, r2 = g2:assert_live()
  eq(r2, "replaced", "assert_live: unloaded ⇒ replaced")

  -- window switch:
  local s3 = new_state()
  local g3 = pin_guard(s3)
  s3.cur_win = "W9"
  local _, r3 = g3:assert_live()
  eq(r3, "replaced", "assert_live: window switch ⇒ replaced")

  -- mode drift:
  local s4 = new_state()
  local g4 = pin_guard(s4)
  s4.mode = "n"
  local _, r4 = g4:assert_live()
  eq(r4, "mode_change", "assert_live: mode drift ⇒ mode_change")

  -- tick drift (text restored ⇒ edit_and_return string, still a loss):
  local s5 = new_state()
  local g5 = pin_guard(s5)
  s5.tick = s5.tick + 1
  local _, r5 = g5:assert_live()
  eq(r5, "edit_and_return", "assert_live: tick drift ⇒ edit_and_return")

  -- caret drift:
  local s6 = new_state()
  local g6 = pin_guard(s6)
  s6.cursor = { 1, 6 }
  local _, r6 = g6:assert_live()
  eq(r6, "caret_move", "assert_live: caret drift ⇒ caret_move")

  -- never pinned:
  local g7 = make_guard(new_state())
  local _, r7 = g7:assert_live()
  eq(r7, "not_pinned", "assert_live: unpinned guard ⇒ not_pinned")

  -- assert_live is PURE: it reports, it does not revoke (revocation is the observers' job):
  eq(s2.client_lost_calls, 0, "assert_live: no lost() from the recheck")
  ok(g2.live == true, "assert_live: guard still live after a failed recheck")
end

-- ---------------------------------------------------------------------------
-- 9. REAL RUNTIME (guarded) — the live API wiring, in THIS headless nvim.
--    Production eligibility requires mode=="i"; headless cannot reliably enter Insert
--    (verified: :startinsert reads "n" without a PTY), so this case pins via the same
--    checkpoint+attach machinery the guard uses (the fingerprint setter included) and
--    drives REAL autocmds + REAL vim.schedule. The PRP's Level-3 note sanctions exactly
--    this build. We ATTEMPT true Insert via feedkeys and degrade honestly if the host
--    refuses (caret_move stays covered by the mock cases above).
-- ---------------------------------------------------------------------------

local function case_real_runtime()
  local api = vim.api
  local function make_recording_client(s)
    return {
      lost_calls = 0,
      lost = function(self)
        self.lost_calls = self.lost_calls + 1
      end,
      _sink = s,
    }
  end

  local ok_run, err = pcall(function()
    -- create a real scratch target (ordinary writable buffer content, no name)
    local buf = api.nvim_create_buf(false, true)
    api.nvim_buf_set_lines(buf, 0, -1, false, { "alpha beta", "gamma" })
    local win = api.nvim_open_win(buf, true, {
      width = 40, height = 4, relative = "editor", row = 0, col = 0,
    })
    api.nvim_win_set_cursor(win, { 1, 0 })

    local client = make_recording_client()
    local g = guard.new({
      api = api,
      vim = vim, -- REAL vim.schedule: vim.wait pumps it
      client = function()
        return client
      end,
    })
    g.checkpoint = target.new_checkpoint({
      buf = buf,
      win = win,
      row = 1,
      col = 0,
      tick = api.nvim_buf_get_changedtick(buf),
      send_context = false,
      session_id = "real-1",
    })
    g.live = true
    g:_capture_fingerprint() -- the same fingerprint capture pin() performs
    g:attach()

    -- REAL cursor move. CursorMovedI is INSERT-scoped by nvim design, and headless
    -- cannot reliably enter Insert (verified live: feedkeys "i" reads mode "n" without
    -- a PTY), so we drive the EXACT production hook through the REAL autocmd machinery
    -- (nvim_exec_autocmds) after the real move — registration → exec → schedule →
    -- observe → revoke → lost() all real; only the physical mode condition is simulated.
    local keys = api.nvim_replace_termcodes("i", true, false, true)
    api.nvim_feedkeys(keys, "m", false)
    vim.wait(200, function()
      return api.nvim_get_mode().mode == "i"
    end)
    api.nvim_win_set_cursor(win, { 1, 2 })
    api.nvim_exec_autocmds("CursorMovedI", { buffer = buf })
    vim.wait(500, function()
      return not g.live
    end)

    eq(g.revocation_reason, "caret_move", "real: cursor move ⇒ caret_move")
    eq(client.lost_calls, 1, "real: exactly one lost()")

    -- unload path on a fresh guard: BufUnload ⇒ replaced (via the REAL autocmd)
    local client2 = make_recording_client()
    local buf2 = api.nvim_create_buf(false, true)
    api.nvim_buf_set_lines(buf2, 0, -1, false, { "x" })
    local win2 = api.nvim_open_win(buf2, true, {
      width = 40, height = 4, relative = "editor", row = 5, col = 0,
    })
    local g2 = guard.new({
      api = api,
      vim = vim,
      client = function()
        return client2
      end,
    })
    g2.checkpoint = target.new_checkpoint({
      buf = buf2,
      win = win2,
      row = 1,
      col = 0,
      tick = api.nvim_buf_get_changedtick(buf2),
      send_context = false,
      session_id = "real-2",
    })
    g2.live = true
    g2:_capture_fingerprint()
    g2:attach()
    api.nvim_buf_delete(buf2, { force = true }) -- REAL BufUnload
    vim.wait(500, function()
      return not g2.live
    end)
    eq(g2.revocation_reason, "replaced", "real: buffer unload ⇒ replaced")
    eq(client2.lost_calls, 1, "real: exactly one lost() on unload")

    -- teardown of the fixture (never leave windows/buffers behind)
    pcall(function()
      api.nvim_win_close(win, true)
    end)
    pcall(function()
      api.nvim_buf_delete(buf, { force = true })
    end)
  end)
  ok(ok_run, "real runtime case completed", err)
end

-- ---------------------------------------------------------------------------
-- Run all cases
-- ---------------------------------------------------------------------------

local cases = {
  case_refusal_not_mounted,
  case_refusal_unsupported_editor,
  case_refusal_unsupported_mode,
  case_refusal_selection_visual,
  case_refusal_special_buffer,
  case_refusal_readonly,
  case_refusal_nonmodifiable,
  case_refusal_excluded,
  case_eligibility_direct,
  case_pin_file_buffer,
  case_pin_scratch_buffer,
  case_seed_multiline_byte_prefix,
  case_seed_never_past_caret,
  case_seed_opt_out_and_whitespace,
  case_seed_tail_truncation_code_point,
  case_revoke_idempotent_sticky,
  case_revoke_order_synchronous,
  case_dead_guard_refuses_pin,
  case_observe_edit_and_return,
  case_observe_edit,
  case_observe_caret_move,
  case_observe_mode_change_and_selection,
  case_observe_replaced,
  case_observe_shutdown,
  case_own_mutation_bracket,
  case_detach_after_revoke,
  case_stale_scheduled_closure_never_acts,
  case_assert_live,
  case_real_runtime,
}

for _, c in ipairs(cases) do
  local ok_case, err = pcall(c)
  if not ok_case then
    T.nfail = T.nfail + 1
    io.write("FAIL " .. tostring(c) .. " — errored: " .. tostring(err) .. "\n")
  end
end

if T.nfail == 0 then
  print(string.format("target_guard_test: ALL GREEN (%d assertions, %d cases)", T.pass, #cases))
  vim.api.nvim_command("qa!")
else
  io.write(string.format("target_guard_test: %d FAILURES, %d passed\n", T.nfail, T.pass))
  vim.api.nvim_command("1cq!")
end

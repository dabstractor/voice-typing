-- tests/transport_pipe_test.lua — REAL libuv pipe vs the Python fake peer (research §3
-- probe generalized). Runs in its OWN headless nvim instance, launched by tests/run.sh
-- with the test socket path in $VT_PIPE_TEST_SOCK (NEVER the daemon's real socket).
--
-- Covers (PRD Success Definition (c)):
--   - split frames reassembled           (scenario "split")
--   - two frames in one chunk            (scenario "coalesce")
--   - EOF with a partial tail            (scenario "eof")
--   - oversize ⇒ "frame-too-large" + resync keeps the next valid frame (scenario "oversize")
--   - invalid-UTF-8 bytes ⇒ CLIENT loss verdict, no crash (scenario "invalid_utf8")
--   - a stalled write ⇒ the 2 s write watchdog fires within bounds (scenario "write_watchdog")
--
-- The client-level scenario drives the REAL Transport + REAL Client (with real uv
-- timers) against the peer; the loss callback is observed via vim.wait's loop pumping
-- (bounded — never a bare sleep).

local here = debug.getinfo(1, "S").source:sub(2):match("^(.*/)") or "./"
package.path = here .. "../lua/?.lua;" .. here .. "../lua/?/init.lua;" .. package.path

vim.defer_fn(function()
  io.write("WATCHDOG: pipe suite exceeded 45s — failing\n")
  vim.api.nvim_command("1cq!")
end, 45000)

local Transport = require("voice_typing.transport")
local Client = require("voice_typing.client")

local sock = os.getenv("VT_PIPE_TEST_SOCK")
if not sock or sock == "" then
  io.write("PIPE FAIL: VT_PIPE_TEST_SOCK is not set\n")
  vim.api.nvim_command("1cq!")
end

local failures = 0
local checks = 0
local function ok(cond, label, detail)
  checks = checks + 1
  if not cond then
    failures = failures + 1
    io.write("FAIL " .. tostring(label) .. (detail and (" — " .. detail) or "") .. "\n")
  end
end

-- drive the loop until pred() is true or the deadline passes (bounded poll — pumps the
-- event loop, which also runs vim.schedule callbacks and uv timers)
local function wait_for(pred, timeout_s)
  return vim.wait(math.floor((timeout_s or 3) * 1000), pred, 5)
end

-- --- transport-level scenarios (raw frames, no client) --------------------------------

local function run_transport_scenario(name, setup)
  local frames, errors, eof = {}, {}, false
  local t = Transport.new()
  t:connect(sock, {
    on_connected = function()
      t:write(name .. "\n", function() end) -- pick the peer scenario
    end,
    on_frame = function(frame)
      table.insert(frames, frame)
    end,
    on_error = function(reason)
      table.insert(errors, reason)
    end,
    on_eof = function()
      eof = true
    end,
  })
  if setup then
    setup(t)
  end
  local done = wait_for(function()
    return eof or (setup and setup.done and setup.done(t, frames, errors))
  end, 8)
  t:close()
  return frames, errors, eof, done
end

do -- split: two writes carry one frame
  local frames, errors, eof, done = run_transport_scenario("split")
  ok(done, "split: scenario completed in bounds")
  ok(#errors == 0, "split: no framing errors", table.concat(errors, ","))
  ok(#frames == 1 and frames[1] == '{"ok":false}', "split: frame reassembled verbatim",
    "frames=" .. #frames)
end

do -- coalesce: two frames in one chunk
  local frames, errors, eof, done = run_transport_scenario("coalesce")
  ok(done, "coalesce: scenario completed in bounds")
  ok(#errors == 0, "coalesce: no framing errors", table.concat(errors, ","))
  ok(#frames == 2 and frames[1] == '{"n":1}' and frames[2] == '{"n":2}',
    "coalesce: both frames emitted in order", "frames=" .. #frames)
  ok(eof, "coalesce: EOF surfaced after the peer closed")
end

do -- oversize: error + resync keeps the next valid frame
  local frames, errors = run_transport_scenario("oversize")
  ok(#errors == 1 and errors[1] == "frame-too-large", "oversize: exactly one frame-too-large",
    table.concat(errors, ","))
  ok(#frames == 1 and frames[1] == '{"ok":true}',
    "oversize: resync kept the following valid frame", "frames=" .. #frames)
end

do -- eof: one frame + partial tail, then EOF
  local frames, errors, eof, done = run_transport_scenario("eof")
  ok(done and eof, "eof: EOF surfaced")
  ok(#frames == 1 and frames[1] == '{"ok":false}', "eof: full frame delivered, partial dropped",
    "frames=" .. #frames)
  ok(#errors == 0, "eof: no framing errors (eof is signalled via on_eof)")
end

do -- write watchdog: a non-reading peer must trip the 2 s cap
  -- 300 KB in ONE write: AF_UNIX stream sockets buffer in the SENDER's ~208 KB sndbuf
  -- even when the receiver never reads, so the stall only bites past that — the 2 s
  -- watchdog must fire while the write is still pending.
  local write_err, elapsed
  local t = Transport.new()
  t:connect(sock, {
    on_connected = function()
      t:write("write_watchdog\n", function() end)
      local big = '{"pad":"' .. string.rep("x", 300000) .. '"}\n'
      local t0 = vim.uv.hrtime()
      t:write(big, function(err)
        elapsed = (vim.uv.hrtime() - t0) / 1e9
        write_err = err
      end)
    end,
  })
  wait_for(function()
    return write_err ~= nil
  end, 8)
  t:close()
  ok(write_err == "write-timeout", "write watchdog fired with write-timeout",
    tostring(write_err))
  ok(elapsed ~= nil and elapsed >= 1.5 and elapsed <= 5.0,
    "write watchdog fired within the 2 s bound (+ slack)",
    elapsed and string.format("%.2fs", elapsed) or "nil")
end

-- --- client-level scenario: invalid UTF-8 ⇒ sticky loss verdict, no crash -------------
-- The client's FIRST frame is the editor-start; the peer detects that by content and
-- answers with the real handshake (echoing OUR id), then sends the raw invalid bytes.

do
  local events = {}
  local client = Client.new({
    transport_factory = function()
      return Transport.new()
    end,
    path = sock,
    callbacks = {
      on_state = function(state)
        events[#events + 1] = { kind = "state", state = state }
      end,
      on_listening = function(seeded)
        events[#events + 1] = { kind = "listening", seeded = seeded }
      end,
      on_offer = function(offer)
        events[#events + 1] = { kind = "offer", seq = offer.seq, text = offer.text }
      end,
      on_ended = function(reason)
        events[#events + 1] = { kind = "ended", reason = reason }
      end,
      on_loss = function(reason)
        events[#events + 1] = { kind = "loss", reason = reason }
      end,
      on_error = function(code)
        events[#events + 1] = { kind = "error", code = code }
      end,
    },
  })
  local started = client:start("pipe probe context")
  ok(started == true, "client: start over a real pipe")
  local listening = wait_for(function()
    for _, e in ipairs(events) do
      if e.kind == "listening" then return true end
    end
    return false
  end, 5)
  ok(listening, "client: handshake reached listening over the real socket")

  wait_for(function()
    for _, e in ipairs(events) do
      if e.kind == "loss" then return true end
    end
    return false
  end, 6)

  local seen_loss, loss_reason = false, nil
  for _, e in ipairs(events) do
    if e.kind == "loss" then
      seen_loss = true
      loss_reason = e.reason
    end
  end
  ok(seen_loss, "client: invalid UTF-8 produced the loss verdict")
  ok(loss_reason == "invalid_utf8", "client: loss reason is invalid_utf8", tostring(loss_reason))
  ok(client:state() == "lost", "client: state is lost (sticky)")
  local offers = 0
  for _, e in ipairs(events) do
    if e.kind == "offer" then offers = offers + 1 end
  end
  ok(offers == 0, "client: no offer ever fired in this scenario")
  local listens = 0
  for _, e in ipairs(events) do
    if e.kind == "listening" then listens = listens + 1 end
  end
  ok(listens == 1, "client: exactly one listening before the loss", "listens=" .. listens)
end

if failures == 0 then
  print(string.format("PIPE OK (%d checks)", checks))
  vim.api.nvim_command("qa!")
else
  io.write(string.format("PIPE FAIL: %d failures of %d checks\n", failures, checks))
  vim.api.nvim_command("1cq!")
end

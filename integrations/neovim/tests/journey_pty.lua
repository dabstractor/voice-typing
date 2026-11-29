-- tests/journey_pty.lua — the IN-EDITOR driver for the production-stack PTY journey
-- (P1.M3.T1.S2). Runs inside a REAL nvim TUI on a PTY, loads the SHIPPED adapter from an
-- isolated package.path and calls require('voice_typing').setup{...} with ONLY test-local
-- capture seams (socket_path, warn, callbacks) plus a DELEGATING client tap that records
-- on_offer / on_listening / the session id while the REAL client/transport/splice/guard
-- run against the PRODUCTION daemon (the tap delegates; it never replaces the stack and
-- never injects client_deps/api/vim). Steered by a nonce-suffixed command file
-- (start|stop|cancel|snap) polled on a 20 ms timer; writes a JSON snapshot after every
-- step (atomic writefile→rename, so the Python side never reads a half-written file).
-- The invalidating edit is a REAL keystroke typed by the Python driver — this file never
-- simulates the user's loss and never calls lost().
local socket_path = assert(os.getenv("VT_JOURNEY_SOCKET"), "VT_JOURNEY_SOCKET")
local results_path = assert(os.getenv("VT_JOURNEY_RESULTS"), "VT_JOURNEY_RESULTS")
local cmd_path = assert(os.getenv("VT_JOURNEY_CMD"), "VT_JOURNEY_CMD")
local lua_dir = assert(os.getenv("VT_JOURNEY_LUA"), "VT_JOURNEY_LUA")
package.path = lua_dir .. "/?.lua;" .. lua_dir .. "/?/init.lua;" .. package.path

local R = {
  step = "boot",
  seq = 0, -- bumped per EXECUTED command (+1 for ready); callback saves keep it
  ok = true,
  err = nil,
  client = { state = "idle", id = nil },
  events = {}, -- {"start",gen} | {"end",reason,recoverable} | {"loss",reason} | {"error",code} | {"refused",reason}
  warns = {}, -- the injected warn capture (actions' authoritative notices)
  offers = {}, -- every client on_offer: { seq, text } (splice still owns the edit + ACK)
  listening = nil, -- { seeded, reason } from the client's on_listening
  buf = nil, -- { line, caret = { row, col }, mode, tick }
}

local function save()
  local tmp = results_path .. ".tmp"
  vim.fn.writefile({ vim.json.encode(R) }, tmp)
  os.rename(tmp, results_path) -- atomic: readers never see a torn file
end

local vt = require("voice_typing")

local function client_state()
  local ok, st = pcall(vt.state)
  R.client = {
    state = (ok and st and st.phase) or "?",
    id = R.client_id, -- captured by the delegating tap after each successful start()
  }
end

local function snap()
  local row, col = unpack(vim.api.nvim_win_get_cursor(0))
  local lines = vim.api.nvim_buf_get_lines(0, row - 1, row, false)
  R.buf = {
    line = lines[1] or "",
    caret = { row = row, col = col }, -- nvim_win_get_cursor: 1-based row, 0-based BYTE col
    mode = vim.api.nvim_get_mode().mode,
    tick = vim.api.nvim_buf_get_changedtick(0),
  }
end

vt.setup({
  statusline = false,
  deps = {
    socket_path = function()
      return socket_path
    end,
    warn = function(msg)
      table.insert(R.warns, msg)
      save()
    end,
    callbacks = {
      on_start = function(gen)
        table.insert(R.events, { "start", gen })
        save()
      end,
      on_end = function(reason, recoverable)
        table.insert(R.events, { "end", reason, recoverable })
        snap() -- the authoritative end is the LAST editor-relevant turn (e.g. the loss key)
        save()
      end,
      on_loss = function(reason)
        table.insert(R.events, { "loss", reason })
        snap()
        save()
      end,
      on_error = function(code)
        table.insert(R.events, { "error", code })
        save()
      end,
      on_refused = function(reason)
        table.insert(R.events, { "refused", reason })
        save()
      end,
    },
    -- The DELEGATING tap (the only sanctioned client_factory use): build the REAL client
    -- via vt.client.new(spec) after wrapping spec.callbacks with recording taps that
    -- then delegate to the controller's originals. The real transport is wired exactly
    -- like init.lua's default factory. NO client_deps / api / vim anywhere.
    client_factory = function(spec)
      local ol = spec.callbacks.on_listening
      spec.callbacks.on_listening = function(seeded, why)
        R.listening = { seeded = seeded, reason = why }
        if ol then ol(seeded, why) end
        snap() -- the callback turns are synchronous: capture POST-delivery editor truth
        save()
      end
      local oo = spec.callbacks.on_offer
      spec.callbacks.on_offer = function(offer)
        table.insert(R.offers, { seq = offer.seq, text = offer.text })
        if oo then oo(offer) end -- splice.apply runs SYNCHRONOUSLY here (edit + ACK)
        snap() -- post-splice line/caret/mode/tick — never a stale snapshot
        save()
      end
      if not spec.transport_factory then
        spec.transport_factory = function()
          return vt.transport.new()
        end
      end
      local c = vt.client.new(spec) -- the REAL client (real codec, timers, generation guard)
      local real_start = c.start
      c.start = function(self, seed)
        local ok = real_start(self, seed)
        if ok then
          R.client_id = self._id -- the session id the loss warning will name
          save()
        end
        return ok
      end
      return c
    end,
  },
})

-- The command loop. Python writes "<name>:<nonce>" atomically (os.replace); any new
-- content is executed once. `start` defers until the user's Insert session is live (the
-- -c startinsert boot race) — the SAME command is retried on the next tick.
local last_cmd = nil
vim.fn.timer_start(20, function()
  local f = io.open(cmd_path, "r")
  if not f then
    return
  end
  local cmd = f:read("a")
  f:close()
  if not cmd or cmd == "" or cmd == last_cmd then
    return
  end
  local name = cmd:match("^(%w+)") or cmd
  if name == "start" and vim.api.nvim_get_mode().mode ~= "i" then
    last_cmd = nil -- defer: startinsert has not landed yet; retry unchanged next tick
    return
  end
  last_cmd = cmd
  R.step = name
  R.seq = R.seq + 1 -- freshness marker: bumps BEFORE execution, so errors are visible too
  local ok, err = pcall(function()
    if name == "start" then
      vt.start()
    elseif name == "stop" then
      vt.stop()
    elseif name == "cancel" then
      vt.cancel()
    elseif name == "snap" then
      -- snapshot only
    end
  end)
  if ok then
    client_state()
    snap()
    R.ok = true
  else
    R.ok = false
    R.err = tostring(err)
  end
  save()
end, { ["repeat"] = -1 })

R.step = "ready"
R.ok = true
R.seq = R.seq + 1
save()

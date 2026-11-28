-- lua/voice_typing/transport.lua — libuv Unix-pipe transport (PRD §4.8.1 D).
--
-- A class over an INJECTABLE pipe object (defaults to vim.uv.new_pipe(false)) with:
--   - a connect watchdog (WRITE_CAP_S → on_error("connect-timeout")),
--   - read_start feeding the BYTES-ONLY FrameSplitter → on_frame(frame_str) per frame,
--     splitter errors ("frame-too-large") surfaced via on_error (resync stays the
--     splitter's own business — the CLIENT decides that any framing error is a loss),
--   - EOF via on_eof (chunk == nil in the read callback),
--   - a bounded write (WRITE_CAP_S watchdog → cb("write-timeout") + close),
--   - an idempotent close (read_stop + close + watchdog teardown).
--
-- LAW (PRD §B): NO vim.api / vim.fn call ever happens in a libuv callback — this module
-- touches ONLY the pipe, the splitter, and the injected timers. Everything UI-facing is
-- the client's vim.schedule responsibility.
local uv = vim.uv or vim.loop
local P = require("voice_typing.protocol")

local function default_timer_api()
  local function clock()
    return uv.hrtime() / 1e9 -- monotonic seconds
  end
  local function set_timer(ms, fn)
    local t = uv.new_timer()
    t:start(ms, 0, function()
      fn()
    end)
    return t
  end
  local function clear_timer(handle)
    if not handle then return end
    pcall(function()
      handle:stop()
    end)
    pcall(function()
      handle:close()
    end)
  end
  return clock, set_timer, clear_timer
end

local Transport = {}
Transport.__index = Transport

function Transport.new(deps)
  deps = deps or {}
  local clock, set_timer, clear_timer = default_timer_api()
  local self = setmetatable({
    _pipe = deps.pipe or uv.new_pipe(false),
    _clock = deps.clock or clock,
    _set_timer = deps.set_timer or set_timer,
    _clear_timer = deps.clear_timer or clear_timer,
    _splitter = P.FrameSplitter.new(),
    _handlers = nil,
    _closed = false,
    _connected = false,
    _connect_watch = nil,
    _write_watches = {}, -- { handle = true } — concurrent writes each get one
  }, Transport)
  return self
end

-- handlers = { on_connected = fn, on_frame = fn(frame_str), on_eof = fn, on_error = fn(reason) }
function Transport:connect(path, handlers)
  self._handlers = handlers
  local pipe = self._pipe
  self._connect_watch = self._set_timer(P.WRITE_CAP_S * 1000, function()
    if self._closed or self._connected then return end
    self:_close_pipe()
    if handlers.on_error then handlers.on_error("connect-timeout") end
  end)
  pipe:connect(path, function(err)
    if self._closed then return end
    if self._connect_watch then
      self._clear_timer(self._connect_watch)
      self._connect_watch = nil
    end
    if err then
      if handlers.on_error then handlers.on_error("connect:" .. tostring(err)) end
      return
    end
    self._connected = true
    if handlers.on_connected then handlers.on_connected() end
    pipe:read_start(function(_read_err, chunk)
      if self._closed then return end
      if chunk then
        local frames, errors = self._splitter:push(chunk)
        for i = 1, #errors do
          if handlers.on_error then handlers.on_error(errors[i]) end
        end
        for i = 1, #frames do
          if handlers.on_frame then handlers.on_frame(frames[i]) end
        end
      else
        -- EOF: the daemon closed (or the stream died) — chunk == nil.
        if handlers.on_eof then handlers.on_eof() end
      end
    end)
  end)
end

-- Bounded write: the callback receives nil on success, else "write-timeout" (the 2 s
-- watchdog fired — the pipe was closed) or "write-error" (libuv reported an error).
-- Returns false (and calls cb("write-error")) when the transport is already closed.
function Transport:write(line, cb)
  if self._closed then
    if cb then cb("write-error") end
    return false
  end
  local done = false
  -- NOTE: `local watch = set_timer(..., function() watch ... end)` would capture the
  -- GLOBAL `watch` (nil) — a local is not in scope inside its own initializer. Declare
  -- first, assign second, so the closures capture the real handle.
  local watch
  watch = self._set_timer(P.WRITE_CAP_S * 1000, function()
    if done then return end
    done = true
    if watch ~= nil then self._write_watches[watch] = nil end
    self:_close_pipe()
    if cb then cb("write-timeout") end
  end)
  self._write_watches[watch] = true
  self._pipe:write(line, function(err)
    if done then return end
    done = true
    if watch ~= nil and self._write_watches[watch] then
      self._write_watches[watch] = nil
      self._clear_timer(watch)
    end
    if cb then cb(err and "write-error" or nil) end
  end)
  return true
end

-- Idempotent close: read_stop + pipe close + every watchdog torn down. Libuv callbacks
-- that arrive after this are dropped by the _closed guard.
function Transport:close()
  if self._closed then return end
  self._closed = true
  if self._connect_watch then
    self._clear_timer(self._connect_watch)
    self._connect_watch = nil
  end
  for watch, _ in pairs(self._write_watches) do
    self._clear_timer(watch)
  end
  self._write_watches = {}
  self:_close_pipe()
end

function Transport:_close_pipe()
  local pipe = self._pipe
  if not pipe then return end
  self._pipe = nil
  pcall(function()
    pipe:read_stop()
  end)
  pcall(function()
    pipe:close()
  end)
end

return Transport

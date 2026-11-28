-- lua/voice_typing/init.lua — the Neovim voice-typing native client module table.
--
-- Layering (mirrors integrations/pi): protocol (PURE codec) / transport (libuv pipe) /
-- client (fail-closed session state machine). S2 (Insert-mode target pinning), S3
-- (byte-exact edit + ACK), S4 (actions) and S5 (UI) build on this interface.
local M = {}

M.protocol = require("voice_typing.protocol")
M.transport = require("voice_typing.transport")
M.client = require("voice_typing.client")

-- The daemon's native v1 endpoint: the SAME owner-only control socket voicectl uses.
-- PRD §D: a missing runtime directory produces a CLEAR SETUP ERROR, not a guessed /tmp
-- path — so an unset/empty XDG_RUNTIME_DIR returns (nil, reason) and the caller surfaces
-- it; we NEVER fall back to any default directory.
function M.socket_path()
  local xdg = os.getenv("XDG_RUNTIME_DIR")
  if not xdg or xdg == "" then
    return nil,
      "voice-typing: XDG_RUNTIME_DIR is not set — cannot locate the control socket "
        .. "(expected $XDG_RUNTIME_DIR/voice-typing/control.sock); is the voice-typing daemon's user session active?"
  end
  return xdg .. "/voice-typing/control.sock"
end

return M

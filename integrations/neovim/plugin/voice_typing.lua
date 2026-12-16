-- plugin/voice_typing.lua — sourced once at startup: the whole default surface, NO keys.
-- :VoiceTyping, the four <Plug> hooks, the statusline feed, the caret badge and the hotkey
-- RPC socket all come from setup{} (PRD §4.10: every shortcut is user-owned). A later
-- setup{opts} — lazy.nvim's `opts`, or the user's own call — rebuilds on the same controller
-- (idempotent), so this file only supplies the defaults. `vim.g.voice_typing_auto_setup =
-- false` before startup keeps the plugin a bare library.
if vim.g.voice_typing_auto_setup == false then
  return
end
local ok, err = pcall(function()
  require("voice_typing").setup()
end)
if not ok then
  vim.notify("voice-typing: setup failed: " .. tostring(err), vim.log.levels.ERROR)
end

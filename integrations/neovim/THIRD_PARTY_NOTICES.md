# Third-party notices — voice-typing Neovim integration

This directory adapts UI pieces from the MIT-licensed reference project
[whisper.nvim](https://github.com/Avi-D-coder/whisper.nvim) (commit `43b9317`,
"cleanup", 2025-12-25). The reference is dual-licensed **MIT OR Apache-2.0**; we
rely on the MIT option. The reference checkout is a **development reference
only** — it is not required at install or at runtime, and no code path in this
directory reads, requires, sources or executes it (tripwire-enforced by
`tests/ui_test.lua`).

## MIT License (verbatim)

```
MIT License

Copyright (c) 2025 Avi Dessauer

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## What was borrowed, adapted, or not adopted (P1.M2.T2.S5)

| Reference piece | Source (whisper.nvim @ 43b9317) | Our code | Adaptations |
|---|---|---|---|
| Recording toggle as a mapping pattern | `lua/whisper/init.lua` (keymap loop over `config.modes`); `lua/whisper/audio.lua` (pure `toggle_recording`: recording → stop, else start) | `lua/voice_typing/toggle.lua` (`dispatcher`, `register`, `unregister`, `register_plug`) | Adapted: NO default key or modes (user-supplied mappings only, PRD §4.10); explicit Start/Stop instead of a record toggle; `cancel()` is never dispatched (v1 cancel ends the session, PRD §4.8.1 B); the dispatcher never inspects mode/buffer itself; `<Plug>VoiceTypingToggle` defined in **n AND i** (plugs are per-mode) |
| Lualine/statusline presentation | `lua/whisper/init.lua` (`lualine_component`: plain function returning `"🎤 Recording"` / `"🎤 Processing..."` / `""`); README "Lualine Integration" | `lua/voice_typing/statusline.lua` (`M.new` indicator, module-level `render`/`lualine`/`statusline`/`callbacks`) | Adapted: PRD §4.8.1 C labels — Starting / Listening / Finishing — fed ONLY by v1 client callbacks; clears on every termination (`ended`/`lost`/`failed` render `""`); event-driven `redrawstatus` only when the rendered string changed (zero timers); highlight groups `VoiceTyping{Starting,Listening,Finishing}` (`default=true`); `last_end`/`last_context`/`last_error` recorded for warning surfaces |

### Deliberately NOT adopted

- **Default bindings** — the reference's `<C-g>` keybind in `{n,i,v}` modes; every
  shortcut here is opt-in (`register(actions, mappings)` binds exactly what is
  supplied; `<Plug>VoiceTypingToggle` is inert until mapped).
- **The `whisper-stream` child process** (`audio.lua` `jobstart`); this adapter talks
  only to the native v1 daemon socket via `lua/voice_typing/client.lua`.
- **Model downloads** (`auto_download_model`, `WhisperDownloadModel`, curl/wget/huggingface).
- **Timer-driven insertion** — the `uv.new_timer()` poll loop, `vim.defer_fn`,
  `nvim_put` / `normal! "ap` / `feedkeys` insertion, register/clipboard paste.
- **Keymap hijack/restore** — the save/restore of pre-existing keymaps and
  buffer-local trigger maps; we use only global `vim.keymap.set`/`del` of
  user-requested mappings and delete exactly those on unregister.
- **Transcript in status** — seed/partial/final text never reaches the statusline
  (`on_offer` is deliberately absent from the indicator's callback table).

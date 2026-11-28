# Research — P1.M2.T2.S5: adapt whisper.nvim reference UI pieces

Facts only (no implementation). Line numbers are from the checkouts at research time.

## 0. The reference checkout (dev-only; never executed, sourced or installed)

- `/home/dustin/src/whisper.nvim` — remote `github.com/Avi-D-coder/whisper.nvim`, HEAD
  `43b9317c35d33cecb89cad6b9f581f136f26a22d` (2025-12-25 "cleanup").
- Dual-licensed **MIT OR Apache-2.0** (`LICENSE-MIT`, `LICENSE-APACHE`). We rely on the MIT
  option: `LICENSE-MIT` = "MIT License / Copyright (c) 2025 Avi Dessauer" + the standard
  MIT text. Attribution = keep that notice beside copied code (file header + notices file).

### Borrowed piece 1 — the recording toggle as a mapping pattern
- `lua/whisper/init.lua` L11-16: `for _, mode in ipairs(config.modes) do vim.keymap.set(mode,
  config.keybind, function() require('whisper.audio').toggle_recording(config) end, { desc = … }) end`
- `lua/whisper/audio.lua` L36-42: `toggle_recording = if state.is_recording() then stop_recording() else
  start_recording(config) end` — a pure dispatcher on recorded state.
- `lua/whisper/config.lua` ≈L41-42: `keybind = '<C-g>'`, `modes = { 'n', 'i', 'v' }` (DEFAULTS — not adopted).

### Borrowed piece 2 — lualine/statusline presentation
- `lua/whisper/init.lua` `M.lualine_component` (≈L70-84): a plain function returning
  `'🎤 Processing...'` / `'🎤 Recording'` / `'🎤 Loading...'` / `''` from the state module —
  no highlight, no timer, pure read.
- `README.md` L110-125: usage = put `require('whisper').lualine_component` in `lualine_x`.

### Do-NOT-adopt list (with locations — the tripwire's token source)
| Not adopted | Where | Token signature |
|---|---|---|
| Default binding `<C-g>` in n/i/v | `config.lua` keybind/modes; `init.lua` L11-16 | any non-`<Plug>` default `vim.keymap.set` |
| `whisper-stream` child process | `audio.lua` L411-413 `vim.fn.jobstart(cmd, …)` | `jobstart`, `vim.system`, `io.popen`, `os.execute` |
| Model downloads | `audio.lua` L313-326 (`auto_download_model`), `model.lua`, `init.lua` `download_model` (`WhisperDownloadModel`) | `download`, `curl`, `wget`, `huggingface` |
| Timer-driven insertion | `audio.lua` L263 `vim.loop.new_timer()` poll; `insert.lua` L20-24 `vim.cmd('normal! "ap')` + `nvim_put`; `state.lua` `poll_timer` | `new_timer`, `defer_fn`, `nvim_put`, `feedkeys`, `normal!`, `nvim_buf_set_lines` |
| Keymap hijack/restore | `state.lua` `original_keymaps`; `audio.lua` L366-380 buffer-local trigger maps | `nvim_buf_get_keymap`-save/restore pattern |
| Register paste | `insert.lua` L20 `"ap` | `setreg`, `clipboard`, `"+`, `"*` |
| Debug log file | `config.lua` `debug_file = '/tmp/whisper-debug.log'` | `io.open` writes, `/tmp/` paths |

## 1. Our landed seams (S1/S2/S3) that S5 consumes — READ-ONLY

- `integrations/neovim/lua/voice_typing/client.lua` (S1): `Client.new({transport_factory, path,
  callbacks, clock, set_timer, clear_timer, schedule})`. Callback table: `on_state(state)` for
  every transition (`connecting|starting|listening|finishing|ended|lost|failed`),
  `on_listening(context_seeded, context_reason)`, `on_offer({seq,text})`, `on_finishing()`,
  `on_ended(reason, recoverable)`, `on_loss(reason)`, `on_error(code)` (`busy|duplicate_id|
  unsupported`). All callbacks are dispatched through the injectable `deps.schedule` behind a
  generation guard (`_dispatch`) — libuv never touches `vim.api`. `stop()/cancel()/lost()` →
  `_send_stop_cmd` (disable delivery first, state → `finishing`). `cancel()` on the v1 wire
  ENDS the session (daemon `ended` reason `cancelled`) — it is not "keep listening".
- `integrations/neovim/README.md` "Sibling boundaries": **"S5 — whisper.nvim UI pieces: consume
  `on_state`/`on_listening`/`on_finishing`/`on_ended`/`on_loss`"** and the callbacks table row
  `on_state` → "UI phase feed (S5 indicator)". Verified: nvim **v0.12.6**.
- `splice.lua` is the ONLY module allowed to call `nvim_buf_set_text`; `client.lua` (and the
  transport write cap) are the only legitimate `uv.new_timer` users.
- `tests/run.sh`: Level 1 `loadfile` glob `lua/voice_typing/*.lua` (flat files only — a
  `ui/` subdir would be silently uncovered), Level 2 `-S tests/run.lua`, 2b `-S
  tests/target_guard_test.lua`, 2c `-S tests/splice_test.lua`, Level 3 real pipe. Each suite
  is its own `timeout N nvim --headless -u NONE -i NONE -n -S tests/x.lua` line; additive hook
  = one more echo + line.
- Test-suite shape (`tests/target_guard_test.lua` L1-45): a 45 s `vim.defer_fn` watchdog →
  `1cq!`; `package.path = here … "../lua/?.lua;"`; `T.pass/nfail` + `ok(cond,label,detail)`;
  suites mock by INJECTING deps (api facade `make_api(s)`, queueing `vim.schedule` that tests
  flush, fake client recording `lost()` order).

## 2. The Pi precedent to mirror 1:1 (P1.M2.T1.S6, landed in `aab8856`)

- `integrations/pi/src/ui/indicator.ts` / `mappings.ts` / `session-state.ts` — each file opens
  with the attribution header ("Adapted from … — MIT, Copyright … see THIRD_PARTY_NOTICES.md")
  followed by a borrowed-mechanics → ours bullet list and a NOT-adopted bullet list.
- `integrations/pi/test/ui-tripwire.test.ts` — STATIC scan of every non-test source file as
  text, after stripping full-line comments (attribution headers are prose), for forbidden
  paths (audio, providers, Enter-to-send, timer-driven insertion, clipboard/save/global
  typing, child processes, checkout paths) with explicit per-file allow-list deviations;
  DYNAMIC scripted v1 session over an in-process fake server + injected timers proving phase
  sequence, indicator clear BEFORE cancel write, zero editor calls after cancel.
- `integrations/pi/THIRD_PARTY_NOTICES.md` — verbatim MIT text + a "What was borrowed,
  adapted, or not adopted" table (reference piece | source@commit | our code | adaptations) +
  "Deliberately NOT adopted". `integrations/pi/README.md` §"Attribution (P1.M2.T1.S6)".

## 3. Dependencies and hazards

1. **S4 (`actions.lua`) is NOT landed** (status Ready; no file in the tree). S5 must land
   independently: its modules take a duck-typed `actions = { start(), stop(), state() }` and
   expose a `client_callbacks()` table that S4 merges into `client.new({callbacks=…})`.
   Task 0 must re-check for `actions.lua`; if present, wire to its real exports instead.
2. **`<Plug>` maps are per-mode.** S4's PRP registers plugs with `vim.keymap.set("n", plug, …)`
   only; an `inoremap <key> <Plug>X` needs the plug defined in `i` too, else the rhs is
   inserted literally. S5 defines `<Plug>VoiceTypingToggle` in BOTH `n` and `i` and documents
   the hazard for S4/P1.M2.T3.S3.
3. **Cancel semantics discrepancy (flag, not ours to fix):** S4's PRP says "cancel keeps
   listening" (legacy §4.2quater wording), but PRD §4.8.1 B makes native `cancel` terminal
   (`ended` reason `cancelled`; "end dictation"). S5's toggle only dispatches Start/Stop, so it
   is unaffected; the statusline simply clears on `ended`.
4. **Statusline refresh without a timer:** the reference relies on lualine's own refresh. For
   a plain `statusline=` user, call `vim.cmd("redrawstatus")` (pcall-wrapped, injectable) when
   the rendered string changes — event-driven, zero timers.
5. **`v:lua` statusline form:** `%{v:lua.require'voice_typing.statusline'.render()}` needs a
   module-level entry function; prove with `vim.api.nvim_eval_statusline` (nvim ≥ 0.10) in the
   guarded real-runtime case.
6. **Multibyte icon:** `🎤` is 4 bytes / usually 2 cells; lualine widths handle it, plain
   `statusline` `%{}` too. Make the icon an option (default `🎤`), label text ASCII.

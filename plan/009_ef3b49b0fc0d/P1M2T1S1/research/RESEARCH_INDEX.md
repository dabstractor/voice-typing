# Research index — P1.M2.T1.S1 (2026-11-28)

| File | Seam | Origin |
|---|---|---|
| `pi_extension_api.md` | Pi 1.7.0 extension/TUI API, verbatim with file:line | child A (complete) |
| `pi_bolt_runtime_and_pty_harness.md` | `pi-bolt` identity/loader, lab PTY harness, toolchain | child B final reply (child had no write tool; persisted by parent) |
| `v1_wire_and_conventions.md` | native v1 wire grammar, socket path, test conventions | child D final reply (persisted by parent) |
| `pty_probe.py` | isolated-PTY launch recipe, 14 s per binary | parent, ran exit 0 |
| this file | pi-voice-stt findings (child C never reported — run stopped by session reload) + probe output | parent, direct bounded look |

## Probe output (verbatim)

```
--- upstream pi -ne: bytes=3780 first_output_s=0.22 exit=0 mouse/alt marks={'[?1000h': True, '[?1002h': True, '[?1003h': True, '[?1006h': True, '[?1049h': True, '[>1u': False, '[?2004h': True, '[?25l': True}
█▀ █ escape interrupt · ctrl+c/ctrl+d clear/exit · / commands · ! bash · ctrl+o more   Press ctrl+o to show full startup help and loaded resources.   Pi can explain its own features and look up its docs. Ask it how to use or extend Pi.   Warning: No models available. Use /login to log into a provider via OAuth or API key. See: ...
--- pi-bolt -ne: bytes=3785 first_output_s=0.04 exit=0 mouse/alt marks={'[?1000h': True, '[?1002h': True, '[?1003h': True, '[?1006h': True, '[?1049h': True, '[>1u': False, '[?2004h': True, '[?25l': True}
(same layout; banner reads "Pi-Bolt can explain its own features…"; docs paths under /home/dustin/.pi-bolt/pi-bolt-linux-x64/docs/)
probe exit=0 ; no stray probe processes
```

Reading: both binaries start the interactive TUI with a private HOME, no config, no API key and no
trust dialog; both default to the fullscreen TUI (`\x1b[?1049h`, `docs/settings.md:100` `tuiMode`
default `"fullscreen"`) with SGR mouse tracking on (`1000/1002/1003/1006`), bracketed paste on
(`2004`), Kitty keyboard NOT pushed (`[>1u` absent because the harness answers no device queries).
Two Ctrl+D presses exit with code 0.

## pi-voice-stt (`/home/dustin/src/pi-voice-stt`, v0.11.0) — patterns and exclusions

- Configurable shortcut: `pi.registerShortcut(startup.realtimeKeybind as KeyId, { description, handler: async (ctx) => { if (!ctx.hasUI) return; ... } })` — `src/index.ts:534-542` (profile chord `:524-531`). Chord comes from `~/.pi/agent/stt.json` top-level `keybind` or env `PI_STT_KEYBIND` (env wins), default `ctrl+r`; registered at load, so restart or `/reload` applies changes (`README.md:100-111`).
- Commands: `pi.registerCommand("stt", {...})` — `src/index.ts:270`; `/stt cancel` (`README.md:93`).
- Border indicator: installed in `session_start` only if `typeof uiRecord.setEditorComponent === "function"`, capturing `getEditorComponent()` first and passing it as `previousFactory` (`src/index.ts:581-607`); otherwise `console.warn("... host ExtensionUI has no setEditorComponent.")` (`:655`). `src/ui/input-indicator.ts` tints `this.base.borderColor` by state — error while recording/streaming, warning processing/stopping, accent connecting/polishing, default when idle (`:120-123`); "Pi-native animated input indicator, right-aligned in the prompt border" (`README.md:16`).
- Cancel feedback: toasts only — `ctx.ui.notify(message, toastType(toast.variant))` (`src/index.ts:55`); `recordingCancelled` / `transcriptionCancelled` (`src/core/dictation-controller.ts:232,242`).
- EXCLUDE (never adopt): audio capture `src/audio/*` (`bridge-recorder.ts`, `ffmpeg-recorder.ts`, `file.ts`); transcription providers `src/providers/*` (e.g. `assemblyai-stream.ts`); Enter-to-send / submit interception — `submitOnStop` (`src/config/defaults.ts:179`, `README.md:125`), `controller.stopAndSubmit(handlerCtx)` (`src/index.ts:623`), Enter-while-recording (`README.md:7,15`), Esc-to-cancel in `handleInput` (`src/ui/input-indicator.ts:140-164`).
- Packaging: `peerDependencies` `@earendil-works/pi-coding-agent` and `pi-tui` `"*"`, devDependencies `^0.75.5` (targets an OLDER Pi than 1.7.0 — patterns only, not API truth), `typescript ^5.9.3`; installed with `pi install npm:pi-voice-stt` (`README.md:41`).
- Gotcha worth keeping: Kitty CSI-u fallback via `ctx.ui.onTerminalInput` because "pi-tui's key parser misreads Kitty modifier 5 (shift+ctrl) as ctrl-only" (`src/index.ts:545-560`) — avoid `ctrl+shift+<letter>` defaults.

## Extra pins (parent, direct)

- Default editor: `this.defaultEditor = new CustomEditor(this.ui, getEditorTheme(), this.keybindings, { ... embedWorkingStatus: true, ...})` — `dist/modes/interactive/interactive-mode.js:481-484`; `interactive-mode.js:100-101` embeds the working status in the top border only when `editor.embedWorkingStatus === true`.
- `docs/keybindings.md:38` "Function: `f1`-`f12`"; none of the 133 `defaultKeys` entries in `dist/core/keybindings.d.ts` is an F-key.
- Package manifest: `"pi": { "extensions": ["./src/extension.ts"] }` — `docs/packages.md:67-72`.
- `KeybindingHints` exists only on render contexts (`types.d.ts:372,1183,1216`), not on `ExtensionContext` — an extension cannot query host chords.
- Toolchain: Node v24.22.0; `integrations/pi/node_modules/.bin/{pi,tsc}`; `tsc --version` → `Version 7.0.2`; TypeScript 7.0.2, `@types/node` 24.19.4, pi-coding-agent 1.7.0, pi-tui 1.7.0 in `integrations/pi/node_modules`; `integrations/pi` has no tracked files; `.gitignore:11` ignores `node_modules/`.

# Brief C — pi-voice-stt UI reference patterns (briefId P1M2T1S1-C)
You are a READ-ONLY research child. Echo the briefId in supervisor asks; never treat it as a file.
CWD: /home/dustin/src/pi-voice-stt (pi-voice-stt — a Pi extension adding voice-to-text; for us a development-only
UI REFERENCE, never a runtime/install/PATH dependency).
Authority/edit boundary: modify NOTHING. Your ONLY write is
/home/dustin/projects/voice-typing/plan/009_ef3b49b0fc0d/P1M2T1S1/research/pi_voice_stt_patterns.md (create it).
Wrap any possibly-blocking command in `timeout N`. Do not run pi or any audio program.
MUST-QUOTE verbatim with file:line:
1. The configurable shortcut/keybinding registration: settings/config schema (file), default chord(s), how it
   registers with Pi's keybinding API (ctx.keybindings.register? keybindings.json? ctx.ui?), user remapping and
   conflict handling, TUI-only?
2. Command registration (registerCommand / slash commands): names, handlers, how a command invokes the same action
   as the shortcut.
3. The prompt-border indicator: how recording state is drawn around the prompt/editor — which Pi API
   (ctx.ui.setEditorComponent wrapper? getEditorComponent + custom footer? setWidget? setStatus?), theme/color
   handling, how it restores the previous component on stop/unload.
4. Cancel feedback: what the user sees on cancel and which API produces it; how it returns to idle.
5. package.json: name, version, targeted Pi version / peer deps / devDeps, entry point, build (tsc config), where
   it expects to be installed (.pi/extensions/ in a project? ~/.pi/agent/extensions? npm global?), how Pi loads it
   (TS directly? compiled JS?). Quote the README install section.
6. Parts to EXCLUDE (name files + functions): audio capture (mic/sox/arecord/etc.), transcription providers
   (whisper/cloud), and the Enter-to-send / submit-interception behavior (quote the lines that intercept submit or
   handleInput).
7. How it opens its control channel (unix socket? HTTP? child process?) — quote the connection code.
8. Any mouse/pointer controls or fullscreen widgets — report if none.
If the checkout lacks docs, consult github.com/cgarrot/pi-voice-stt (zread tools or web search) and cite URLs.
Expected output: (1) the notes file with all quotes; (2) final reply ≤ ~1500 words with the verbatim
registration/indicator/cancel snippets and the exclusion list. If blocked, ask via contact_supervisor.

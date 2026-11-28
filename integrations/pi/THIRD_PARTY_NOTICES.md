# Third-party notices — voice-typing Pi integration

This directory adapts UI pieces from the MIT-licensed reference project
[pi-voice-stt](https://github.com/cgarrot/pi-voice-stt) (commit `1e134b9`, v0.11.0).
The reference checkout is a **development reference only** — it is not required at
install or at runtime, and no code path in this directory reads it.

## MIT License (verbatim)

```
MIT License

Copyright (c) 2026 pi-voice-stt contributors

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

## What was borrowed, adapted, or not adopted (P1.M2.T1.S6)

| Reference piece | Source (pi-voice-stt @ 1e134b9) | Our code | Adaptations |
|---|---|---|---|
| Prompt-border indicator | `src/ui/input-indicator.ts` (`injectRightLabel`, `applyModeBorder`, `createInputIndicator`, `PROCESSING_FRAMES`, animation start/stop/sync/dispose) | `src/ui/indicator.ts` + `editor.ts` (`renderTopBorder` label, `borderColor` accessor interception) | Adapted: three phases only (Starting/Listening/Finishing); blink 480 ms (every 4th 120 ms tick); no live-partial line; no i18n/profile/idle keybind hint; tint + right-aligned label on OUR existing border row (the reference re-renders the whole first line) |
| Configurable shortcut + command patterns | `src/index.ts` :270 `registerCommand(name, {description, handler})`, :524/:534 `registerShortcut(key, {description, handler})`; `src/utils/keybind.ts` ('+'-split, case-insensitive parsing) | `src/ui/mappings.ts` (`parseKeybind`/`parseMapping`/`registerMappings`) | Adapted: keybinds validated against pi 1.7.0's documented KeyId grammar; strictly opt-in (nothing registered by default); built-in command names unshadowable; the reference's raw Kitty CSI-u interception inside `handleInput` is NOT adopted |
| Cancel feedback | `src/index.ts` cancel branches (:347-357, :375-382); `src/i18n/strings.ts` cancel notices | `src/ui/feedback.ts` (`cancelFeedback`, `endFeedbackLevel`) + `session.ts` (emission) | Adapted: transcript-free fixed English templates (no i18n); immediate indicator clear BEFORE the cancel frame; idempotent "nothing to cancel" info when idle; level rule (warning only on actionable end/loss reasons) |

## Deliberately NOT adopted

- `src/audio/*` — audio capture (our daemon owns capture; the extension never touches audio).
- `src/providers/*`, `src/cleanup/*` — transcription/LLM post-processing (owned by the voice-typing daemon).
- Enter-to-send (`input-indicator.ts` `handleInput`: `mode === "recording" && matchesKey(data, "enter") → onSend`) and Escape-to-cancel — we consume ZERO keys; stop/cancel come from the border pointer controls, S5's callables, or opt-in registered shortcuts.
- `setLive` / `renderLiveLine` live-partial rendering — v1 has no live partials, and recognition text must never appear in editor or status.
- i18n / profiles / speakers / realtime controllers.
- Any timer-driven insertion — our indicator timer only requests a render.

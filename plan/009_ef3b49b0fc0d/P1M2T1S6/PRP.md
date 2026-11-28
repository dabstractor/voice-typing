# PRP — P1.M2.T1.S6: Adapt pi-voice-stt reference UI pieces

**Plan:** `plan/009_ef3b49b0fc0d` · **Parent:** P1.M2.T1 (Ship the Pi and stock Pi-Bolt adapter) · **PRD:** §4.8.1 C/D/E, §4.10, §6 T10c, §7.14
**Sibling contract:** this item produces *components* consumed by **P1.M2.T1.S5** (editor-local actions + opt-in install) and exercised by **T10c** ("status", "visible warning"). S5's PRP (`plan/009_ef3b49b0fc0d/P1M2T1S5/PRP.md`) was written first and *guesses* at this item — see "Ordering with S5" below before touching any file S5 owns.

---

## Goal

**Feature Goal**: Adapt three small, self-contained UI pieces from the MIT reference `pi-voice-stt` (`/home/dustin/src/pi-voice-stt`, v0.11.0 `1e134b9`, https://github.com/cgarrot/pi-voice-stt) into the opt-in Pi extension at `integrations/pi/`: (1) the **prompt-border indicator** (border tint + right-aligned state label on the prompt's top border, with a bounded blink/spinner timer), (2) the **configurable shortcut + command pattern** (validated, strictly opt-in `registerShortcut`/`registerCommand` mappings — nothing registered by default), and (3) **cancel feedback** (immediate indicator clear + one transcript-free acknowledgement; idempotent when idle). They show exactly the PRD states **Starting / Listening / Finishing**, clear on every terminal event, and are driven **solely by v1 session events** (S2 `session.ts` callbacks + the local action results).

**Deliverable**: Four new modules under `integrations/pi/src/ui/` (`session-state.ts`, `indicator.ts`, `feedback.ts`, `mappings.ts`), additive edits to `editor.ts` (render-only decorator seam), `session.ts` (state registry + feedback levels), `index.ts` (wiring + shutdown cleanup), three new `node --test` suites (`test/ui-indicator.test.ts`, `test/ui-mappings.test.ts`, `test/ui-tripwire.test.ts`), a license notice beside the adapted code (`THIRD_PARTY_NOTICES.md`) and a Mode A `## Attribution` section in `integrations/pi/README.md`.

**Success Definition**:
- With a scripted fake socket server (`test/mock-peer.mjs`) and the fake editor (`test/mock-editor.ts`), the indicator phases observed are exactly `starting → listening → finishing → (cleared)` for Start→final→Stop, it clears *before* the `cancel` frame is written on Cancel, and a late final after Cancel/loss causes **zero** editor calls and never re-lights the indicator.
- Across the whole scripted session the mock editor records **exactly one** `insertTextAtCursor` per accepted final (the S4 splice), **zero** `setText`, **zero** `onSubmit`, and the client writes only protocol frames.
- `timeout 180 npm test` and `timeout 120 npx tsc --noEmit -p .` are green in `integrations/pi/`; the existing suites (wrapper, smoke, protocol, client, net-transport, target, guard, splice) stay green unchanged.
- The tripwire suite proves (static scan + dynamic run) that no audio-capture, provider, Enter-to-send, timer-driven-insertion, clipboard, save, or global-typing path is referenced and that no reference-checkout path is read at runtime.
- Nothing is registered on `pi` by default (`registerShortcut`/`registerCommand` call count is 0 unless a caller explicitly passes mappings).
- Attribution is complete: MIT notice + borrowed-vs-adapted table + do-not-adopt list, and the reference checkout is not required at install or runtime.

**Confidence Score**: 8/10 — all seams below were read first-hand at HEAD `df243d2` + staged S4; the residual risk is the S5 landing order (handled by Task 0 + the ordering rule) and the exact pi-tui `EditorTheme.fg`/`Theme.fg` shapes (one grep in Task 0).

---

## User Persona

**Target User**: A Pi (upstream 1.7.0 TUI or stock Pi-Bolt) user who dictates into the prompt with the `voice-typing` daemon and needs to see, without leaving the editor or reading a log, whether dictation is Starting / Listening / Finishing, and whether a Cancel took effect.

**Use Case**: The user presses the `[start]` control on the prompt border (or an opt-in shortcut). While models load the border shows `Starting…`; while the mic is hot it shows a red `● Listening`; after Stop it shows `Finishing` until the in-flight final lands; then everything returns to the normal Pi border. Cancel clears it immediately and prints one line.

**User Journey**:
1. Start (pointer control / opt-in shortcut / S5 callable) → `runVoiceAction("start")` → `setSessionState("starting")` → border tinted accent + spinner.
2. Daemon `listening` event → `onListening` → red blink `Listening`; a final arrives → S4 splice (unchanged) → ACK.
3. Stop → local `finishing` → daemon `finishing`/`ended{stopped}` → cleared. Cancel → cleared at once (local revoke is S3's, already ordered before the frame write) → daemon `ended{cancelled}` is idempotent.
4. Caret move / edit / submit / external editor → S3 revokes → `onLoss("target_lost")` → cleared + ONE `warning` with the `voicectl recover <id>` hint (S2 text).

**Pain Points Addressed**: no in-editor state visibility before this item (S2 only emits transient `notify` lines); Cancel gave no immediate visual confirmation; no validated, documented way to bind a user-chosen shortcut; no attribution for borrowed UI.

---

## Why

- PRD §4.8.1 C **requires** non-blocking Starting / Listening / Finishing in each editor and a visible warning on loss; §4.8.1 E names pi-voice-stt as the reference to borrow the indicator, shortcut/command patterns and cancel feedback from, with license notices preserved and the checkout never becoming a runtime dependency.
- S5 (actions + installer) and T10c (status + warning checks) consume these components; without them S5's status widget is the only surface and the distinctive in-prompt border indicator — the piece the PRD explicitly asks to reuse — is missing.
- System-wide dictation (`voice_typing/`) is untouched: this item lives entirely in `integrations/pi/` and never reads the reference at runtime, so it cannot regress the daemon or the generic keyboard path.

---

## What

User-visible behavior (Pi TUI only; fail closed outside `tui` mode exactly like S1):

| v1 session event (S2 seam) | UI state | Border (whole prompt frame) | Top-border label (right-aligned) | Timer |
|---|---|---|---|---|
| Start sent (`runVoiceAction("start")`, `sent:true`) | `starting` | accent tint | `•  Starting…` (4-frame spinner) | 120 ms/frame |
| `onListening(info)` | `listening` | **error (red) tint** | `● Listening` / `○ Listening` blink | 480 ms blink |
| Stop sent / `onFinishing()` | `finishing` | warning (orange) tint | `•  Finishing` (spinner) | 120 ms/frame |
| Cancel sent (local) | `ended{cancelled, local}` | cleared → app's own color | none | stopped |
| `onEnded(end)` / `onLoss(reason)` / rejected start | `ended{reason}` | cleared | none | stopped |
| `session_shutdown` / `releaseVoiceClient()` | `idle` | cleared | none | stopped |

- Cancel feedback: ONE `info` line from the existing `runVoiceAction` return path (reworded per `feedback.ts`), indicator cleared immediately; when not dictating, ONE `info` line ("nothing to cancel") — never an error. No recognition text ever appears in feedback (PRD: transcript-free lifecycle status only).
- End/loss notice **level** follows the reason: `warning` for `target_lost | disconnected | timeout | delivery_failed | load_failed | shutdown`, `info` for `stopped | idle | cancelled`. Text stays S2's `endMessage/lossMessage/rejectMessage` (S2's `lossMessage` already carries the PRD's "Dictation stopped: draft or caret changed. Start again here. Unconfirmed text: `voicectl recover <id>`." wording for target loss — do not duplicate it).
- Shortcut/command pattern: a **validated** mapping descriptor `{ action, shortcut?, command?, description? }` and a `registerMappings()` helper. It is exported for S5's opt-in config and documented with the typed-slash-command hazard; **nothing is registered unless a caller passes mappings** (PRD §4.10 user-owned shortcuts; S5 CRITICAL #3).
- Attribution (Mode A): `integrations/pi/THIRD_PARTY_NOTICES.md` (full MIT text + copyright + per-piece table) and README `## Attribution` (borrowed vs adapted vs not adopted; checkout not required).

### Success Criteria

- [ ] `integrations/pi/src/ui/indicator.ts` renders Starting/Listening/Finishing with the reference's tint/label/timer mechanics, adapted to our three states; cleared on every terminal event and on shutdown.
- [ ] `editor.ts` decoration is render-only: `getLines()`, `getCursor()`, `revision`, the onChange/onSubmit chains, the `[start] [stop] [cancel]` pointer zones (`VOICE_BORDER_ZONES`) and the S4 splice are byte-identical in behavior (existing wrapper/splice/target/guard suites unchanged and green).
- [ ] Cancel clears the indicator before the `cancel` frame is written; a `final` arriving afterwards is never spliced (S3 sticky revoke) and never re-lights the indicator.
- [ ] `mappings.ts` validates keybind grammar and command names, rejects the built-in `voice-start|voice-stop|voice-cancel` names and malformed input with a reason, and registers exactly what it is given — never anything by default.
- [ ] Static + dynamic tripwires pass (lists in Implementation Blueprint → "Tripwire contract").
- [ ] `THIRD_PARTY_NOTICES.md` + README `## Attribution` exist with the exact MIT notice (Copyright (c) 2026 pi-voice-stt contributors), the per-file table and the do-not-adopt list; every adapted source file carries the header notice.
- [ ] No file outside `integrations/pi/` changes; `git status` shows only the files in "Desired codebase tree".

---

## All Needed Context

### Context Completeness Check

*"If someone knew nothing about this codebase, would they have everything needed?"* Yes: the S1–S4 seams are named with line anchors, the reference pieces are described mechanically (no need to open the checkout), the S5 collision rule is explicit, the test harness and commands are exact, and every unverified API shape has a one-line Task 0 grep.

### Documentation & References

```yaml
# MUST READ — in this order
- file: integrations/pi/index.ts
  why: Mount + lifecycle. The factory (lines 76-121) is where `tui`, `theme`, the editor instance and the render surface live; `invokeAction` (64-71); `editor.onVoiceAction` → `ctx.ui.notify` (116-119); `setNotifySink` (169); `session_shutdown` release block (177-189); `resetStateForTest` (54-62); the "No registerShortcut mappings by default (S5…)" comment (197-198).
  pattern: additive, symbol-anchored edits only; module-level `state` object survives session waves; everything created in a wave is released in session_shutdown.
  gotcha: session_start fires more than once — the indicator must be created per mount wave (inside the factory) and disposed in session_shutdown; never create it in the extension factory body.

- file: integrations/pi/editor.ts
  why: `VoiceEditor extends CustomEditor` (61). Property interception pattern for app-assigned handlers (105-125: Object.defineProperty get/set chaining). `handleInput` is PURE pass-through (134-138: onKeyObserved → super → onInputSettled). `handleMouse` top-border pointer zones (141-160). `renderTopBorder(width, hiddenLineCount)` (199-208) already owns the top-border row: "  [start] [stop] [cancel]" + fill.
  pattern: mirror the onChange/onSubmit accessor interception for `borderColor`; extend `renderTopBorder` with a right-aligned label; keep pointer zones and their columns untouched.
  gotcha: the existing `used = out.length` counts ANSI escape bytes (latent overcount) — replace with an escape-aware visible width but keep the control columns identical; `width < BORDER_MIN_WIDTH` falls back to the stock border (label omitted there too).

- file: integrations/pi/session.ts
  why: THE event source. `setNotifySink`/`notifyUser` (41-), `setSpliceRender` (78), `ensureVoiceClient` callbacks (150-198): onListening(info{contextSeeded,contextReason}), onOffer (S4 splice), onFinishing, onEnded(end), onLoss(reason), onRejected(code), onWarn. `releaseVoiceClient` (209). `runVoiceAction(action, source?, opts?)` (219-272) returns {notify, sent}. `wireVoiceActions` (274-295) registers /voice-start|stop|cancel.
  pattern: add `setSessionState(...)` calls at the transition points listed in Task 3; swap the hard-coded "info" level in onEnded for endFeedbackLevel(end.reason).
  gotcha: `runVoiceAction` returns literal notify strings that wrapper/client tests may pin — grep tests before rewording the cancel line (Task 0).

- file: integrations/pi/native-client.ts
  why: ClientState union (55-61): "idle" | "starting" | "listening" | "finishing" | "ended" | "revoked" | "failed". Our SessionUiState = that minus revoked/failed, plus "ended" carrying the reason.
  gotcha: DO NOT edit this file (S2). State is observed through session.ts callbacks only.

- file: integrations/pi/src/guard.ts, src/target.ts, src/splice.ts
  why: S3/S4 invariants the UI must never bypass — pin/revoke (sticky), checkpoint revision, one verified splice per offer, ACK after verification. Read-only for this item.
  gotcha: any UI code path that reads/writes the editor outside `applySplice` is a defect; the tripwire forbids `insertTextAtCursor`/`setText` under src/ui/.

- file: integrations/pi/test/wrapper.test.ts, test/smoke.test.ts, test/mock-peer.mjs, test/mock-editor.ts
  why: The hermetic harness to copy: fake `pi` (records registerCommand/registerShortcut), fake `ctx.ui` (notify recorder, setEditorComponent/getEditorComponent), fake factory with a fake `tui.requestRender`, the fake socket server (`mock-peer.mjs`) that speaks v1 frames, and the fake editor used by the splice suite.
  pattern: build `test/ui-indicator.test.ts` and `test/ui-tripwire.test.ts` on these fixtures (fixture names/shapes: follow the files; summarized in research/integration_seams_and_conventions.md §D).
  gotcha: package.json's `test` script is an EXPLICIT file list — a new test file is invisible until appended.

- file: integrations/pi/package.json
  why: scripts: test = `node --test <list>`, typecheck = `tsc --noEmit -p .`; peerDependencies pin @earendil-works/pi-coding-agent 1.7.0 + @earendil-works/pi-tui 1.7.0; no `license` field.
  gotcha: tests import .ts directly (Node type-stripping) — keep new tests dependency-free (node:test, node:assert/strict), no new deps.

- file: integrations/pi/tsconfig.json
  why: strict, nodenext, `paths` map the peer packages to the installed Pi (…/@earendil-works/pi-coding-agent and its nested pi-tui) for types; `include` already covers `src/**/*.ts` and `test/**/*.ts`.
  gotcha: the `paths` are machine-local (fine for typecheck; never add runtime imports of private Pi internals).

- file: integrations/pi/README.md
  why: Sections: Mounted wrapper API (:39), Install (S5 will polish) (:72), Development (:82), Native session client (:107), Modules (:116), Wire contract (:125), Timers (:141), Failure law (:151), Prerequisites (:167), Tests (:177), S3 (:185), S4 (:224). No Attribution section yet.
  pattern: add `## Attribution (P1.M2.T1.S6)` after the S4 section and a short "State indicator" subsection under Mounted wrapper API; update `## Tests`.
  gotcha: S5's PRP rewrites Install/Uninstall/Actions/Mappings/Privacy/Warnings and *plans* an Attribution table "filled by S6" — see Ordering with S5.

- file: plan/009_ef3b49b0fc0d/P1M2T1S5/PRP.md
  why: The consumer. It plans NEW root files `actions.ts` (SessionUiState = "idle"|"starting"|"listening"|"finishing"|"ended", indicatorText, recoveryHint, onState) and `status-widget.ts` (ctx.ui.setWidget("voice-typing", lines)), `THIRD_PARTY_NOTICES.md` scaffold, README sections, `test/actions.test.ts`, and inline opt-in registration `pi.registerShortcut(m.shortcut, {description, handler})` / `pi.registerCommand(...)` (its lines 252-270, 369-370).
  gotcha: Its "FEEDS — P1.M2.T1.S6" note assumes S5 lands first. If S5 has landed, IMPORT its SessionUiState/onState instead of defining a second one (Task 0 decides).

- file: plan/009_ef3b49b0fc0d/architecture/editor_apis.md
  why: Shipping rules: create the base editor once inside the app-invoked factory; preserve onSubmit/onChange chains; `InteractiveMode` registers `app.editor.external`; "Invocation caveat: a slash command typed into the pinned draft changes/submits it … a slash-only Start cannot use a nonempty draft. Expose the same editor-local callable actions to a non-shortcut UI control that acts without writing the draft … and optional user mappings."
  critical: our commands must carry that caveat in their descriptions; the indicator must be a pure render decoration; no key interception (we consume zero keys).

- docfile: plan/009_ef3b49b0fc0d/P1M2T1S6/research/pi_voice_stt_reference_ui.md
  why: Evidence-grade anatomy of the reference pieces (file:line quotes, API usage, lifecycle, do-not-adopt inventory, license text, test patterns). Written by this research session; if absent, this PRP is self-sufficient (all mechanics are restated below).
  section: indicator mechanics, cancel feedback strings, DO-NOT-ADOPT inventory

- docfile: plan/009_ef3b49b0fc0d/P1M2T1S6/research/integration_seams_and_conventions.md
  why: Exact fixture shapes of wrapper.test.ts / mock-peer.mjs / mock-editor.ts, README line map, conventions, S5 collision list.
  section: §A session hooks, §D test harness, §H S5 risks

- docfile: plan/009_ef3b49b0fc0d/P1M2T1S6/research/pi_v1_7_ui_api_surface.md
  why: Exact v1.7.0 signatures for ctx.ui.notify / setWidget / registerShortcut / registerCommand / setEditorComponent and the slash-command hazard quotes.
  section: UI primitives table, command surface, registerShortcut semantics

- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/docs/extensions.md
  why: Public API this item may call: `pi.registerShortcut(key, { description, handler })`, `pi.registerCommand(name, { description, handler })`, `ctx.ui.notify(msg, level)`, `ctx.ui.theme.fg(name, str)`, `ctx.ui.getEditorComponent()/setEditorComponent(factory)`, `session_shutdown`. (S5's research verified registerCommand :106/:205, registerShortcut :206, setWidget :200.)
  critical: documented package resolution only — no private imports; unsupported versions fail closed.

- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/docs/keybindings.md
  why: KeyId grammar for the shortcut validator (modifier names/order, named keys). Verify the exact token list in Task 0 (`grep -n 'ctrl+\|shift+\|Keybind\|KeyId' docs/keybindings.md`).

- url: https://github.com/cgarrot/pi-voice-stt/blob/main/LICENSE
  why: MIT License, Copyright (c) 2026 pi-voice-stt contributors — the notice to reproduce verbatim in THIRD_PARTY_NOTICES.md.
  critical: "The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software."

- url: https://github.com/cgarrot/pi-voice-stt/blob/main/src/ui/input-indicator.ts
  why: The adapted source (reference only; never a runtime path): `injectRightLabel`, `applyModeBorder` (mode → theme.fg("error"|"warning"|"accent")), `createInputIndicator` (mode/label/timer 120 ms/dispose), `createVoiceEditorFactory` (previousFactory ?? CustomEditor, Proxy forward).
  critical: its `handleInput` intercept (`mode !== "idle" && matchesKey(data,"escape") → onCancel`; `mode === "recording" && matchesKey(data,"enter") → onSend`) and `setLive/renderLiveLine` are NOT adopted.
```

### Current codebase tree (voice-typing @ HEAD df243d2 + staged S4)

```bash
integrations/pi/
├── index.ts            # 199 lines: mount (factory 76-121), invokeAction 64-71, session_shutdown 177-189, wireVoiceActions 196
├── editor.ts           # 211 lines: VoiceEditor extends CustomEditor; onChange/onSubmit accessor chaining 105-125; handleInput 134 (pass-through); handleMouse 141; renderTopBorder 199
├── session.ts          # 295 lines: notifyUser/setNotifySink; ensureVoiceClient callbacks 150-198; runVoiceAction 219-272; wireVoiceActions 274-295 (/voice-start|stop|cancel)
├── native-client.ts    # 557 lines: ClientState 55-61 (idle|starting|listening|finishing|ended|revoked|failed)   # S2 — do not edit
├── protocol.ts / net-transport.ts / runtime.ts                                              # S1/S2 — do not edit
├── src/guard.ts (282) / src/target.ts (278) / src/splice.ts (292)                           # S3/S4 — do not edit
├── docs/client-api.md  / README.md (271) / package.json / tsconfig.json / .gitignore
└── test/  wrapper(447) smoke(45) protocol(174) client(555) net-transport(92) target(226) guard(293) splice(501) + mock-editor.ts(198) mock-peer.mjs
plan/009_ef3b49b0fc0d/P1M2T1S{1,2,3,4}/PRP.md + research/   # landed context; P1M2T1S5/PRP.md (consumer); P1M2T1S6/ (this item)
/home/dustin/src/pi-voice-stt/   # MIT reference, READ-ONLY: src/ui/input-indicator.ts, src/utils/keybind.ts, src/index.ts (:270 registerCommand, :524/:534 registerShortcut), src/core/voice-commands.ts, src/i18n/strings.ts, LICENSE
```

### Desired codebase tree (files to add / edit)

```bash
integrations/pi/
├── index.ts                      # EDIT (additive): create indicator per mount wave in the factory → editor.voiceDecorator; subscribe onSessionState; dispose + unsubscribe in session_shutdown; test seam for timers
├── editor.ts                     # EDIT (additive): `voiceDecorator` field; borderColor accessor interception (same pattern as onChange); right-aligned label in renderTopBorder
├── session.ts                    # EDIT (additive): setSessionState at every transition; endFeedbackLevel in onEnded; cancelFeedback wording in runVoiceAction
├── src/ui/session-state.ts       # NEW: SessionUiState + detail, listener registry (onSessionState/setSessionState/sessionUiState/resetSessionStateForTest) — OR a 1-line re-export of S5's actions.ts if S5 landed
├── src/ui/indicator.ts           # NEW (adapted, MIT header): createIndicator — phase → label / borderColor / bounded timer (requestRender only); visibleWidth
├── src/ui/feedback.ts            # NEW: transcript-free cancel/end feedback templates + endFeedbackLevel(reason)
├── src/ui/mappings.ts            # NEW (adapted pattern): parseKeybind / parseMapping / registerMappings (never called by default)
├── THIRD_PARTY_NOTICES.md        # NEW (or FILL S5's scaffold): full MIT text + copyright + borrowed/adapted/not-adopted table
├── README.md                     # EDIT: "State indicator" under Mounted wrapper API; ## Attribution (Mode A); ## Tests list
├── package.json                  # EDIT: append test/ui-indicator.test.ts test/ui-mappings.test.ts test/ui-tripwire.test.ts to the node --test list
└── test/
    ├── ui-indicator.test.ts      # NEW: pure indicator unit tests (fake timers, fake requestRender) + editor decoration (border color restore, label placement, pointer zones unchanged)
    ├── ui-mappings.test.ts       # NEW: keybind/command validation + registerMappings with a fake pi (zero default registrations)
    └── ui-tripwire.test.ts       # NEW: static source scan + dynamic scripted session through mock-peer.mjs + mock-editor.ts
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL: package.json "test" is an explicit `node --test <files>` list — append the three new suites or they never run.
# CRITICAL: two timeouts on every non-trivial command (repo AGENTS.md): inner `timeout N npm …`, outer bash-tool timeout ≥ N+30.
# CRITICAL: never run the voice-typing daemon/voicectl/pytest for this item; everything is hermetic under integrations/pi (fake peer, fake editor, fake pi).
# CRITICAL: the reference checkout must never be executed, built, imported or installed (PRD §4.8.1 E). Read-only; no code may contain its path.
# CRITICAL: nothing registered on `pi` by default (PRD §4.10; S5 CRITICAL #3). `registerMappings` is exported, not called.
# CRITICAL: the app reassigns onSubmit/onChange (and borderColor) AFTER the factory returns — the accessor-interception pattern (editor.ts 105-125) is the only safe way to tint the border; never clobber.
# CRITICAL: the base editor is created exactly once inside the app-invoked factory; the indicator is created there too (needs `tui.requestRender`), never in the extension body.
# CRITICAL: the typed slash-command hazard (editor_apis.md): "/voice-*" typed into a NONEMPTY draft changes/submits it. Commands are a convenience route only; the draft-safe routes are the border pointer controls (already in editor.ts) and S5's callables/shortcuts. Put the caveat in every command description; do NOT add new commands here.
# GOTCHA: renderTopBorder's `used = out.length` counts ANSI bytes (overcount). Use an escape-aware visible width; keep the `[start] [stop] [cancel]` columns byte-identical (VOICE_BORDER_ZONES hit-testing).
# GOTCHA: the indicator timer calls ONLY `tui.requestRender()`. It must never touch the editor, the guard, the client or the socket (tripwire).
# GOTCHA: ctx.ui.theme (pi-coding-agent `Theme`) has `fg(name, str)`; the factory's `theme` is pi-tui `EditorTheme` — type the decorator with a structural `{ fg(name: string, s: string): string }` and pass `ctx.ui.theme` from index.ts (what the reference does). Verify in Task 0.
# GOTCHA: S2 client states "revoked"/"failed" are not UI states — map them to "ended" with the reason from onLoss/onRejected.
# GOTCHA: `endMessage`/`lossMessage`/`rejectMessage` (session.ts) own the end/loss TEXT; do not duplicate — only the LEVEL and the indicator clear are this item's.
# GOTCHA: Node type-stripping runs the .ts tests directly: no enums/namespaces/parameter properties that require transform in new test files (mirror existing tests' syntax).
```

---

## Ordering with S5 (read before Task 0)

S5's PRP was written first and says it "FEEDS — P1.M2.T1.S6: the state contract (SessionUiState), indicatorText/recoveryHint templates, THIRD_PARTY_NOTICES scaffold + README Attribution table"; this item's description says its output is "for P1.M2.T1.S5". Both are true: whoever lands second consumes the first. Rule:

1. **S5 already landed** (`integrations/pi/actions.ts` exporting `SessionUiState`/`onState`, `status-widget.ts`, `THIRD_PARTY_NOTICES.md` exist) → `src/ui/session-state.ts` becomes a thin re-export of `actions.ts`'s `SessionUiState` + `onState` (one source of truth), S6 still adds the state *emission* in session.ts if S5 did not, FILLS the existing notices file and README Attribution table, and leaves S5's `status-widget.ts` untouched (the border indicator and the widget coexist: same state feed, different surface).
2. **S5 not landed** (current tree at research time) → create everything in "Desired codebase tree"; in README Attribution write "S5 may adopt `registerMappings` for its opt-in mapping seam" so S5's implementer finds it.
3. Never edit `actions.ts`, `status-widget.ts`, `install.sh`, `uninstall.sh`, `test/actions.test.ts` (S5's files). Never edit `native-client.ts`, `protocol.ts`, `net-transport.ts`, `runtime.ts`, `src/guard.ts`, `src/target.ts`, `src/splice.ts`.

---

## Implementation Blueprint

### Data models and structure

```ts
// integrations/pi/src/ui/session-state.ts  (if S5 landed: re-export from ../../actions.ts instead)
export type SessionUiState = "idle" | "starting" | "listening" | "finishing" | "ended"; // = S5's contract; client "revoked"/"failed" → "ended"
export interface SessionUiDetail { reason?: string; recoverable?: boolean; local?: boolean }
export type SessionUiListener = (state: SessionUiState, detail: SessionUiDetail) => void;
export function sessionUiState(): SessionUiState;
export function onSessionState(cb: SessionUiListener): () => void;          // returns unsubscribe
export function setSessionState(next: SessionUiState, detail?: SessionUiDetail): void; // notifies on state change OR new detail.reason; terminal is idempotent
export function resetSessionStateForTest(): void;                           // listeners cleared, state "idle"

// integrations/pi/src/ui/indicator.ts  (header: "Adapted from pi-voice-stt src/ui/input-indicator.ts — MIT, Copyright (c) 2026 pi-voice-stt contributors; see THIRD_PARTY_NOTICES.md")
export type IndicatorPhase = "starting" | "listening" | "finishing";
export interface IndicatorTimers { setInterval(cb: () => void, ms: number): unknown; clearInterval(handle: unknown): void }
export interface IndicatorOptions { requestRender: () => void; timers?: IndicatorTimers } // default: global timers; interval 120 ms (code constant)
export interface ThemeLike { fg(name: string, s: string): string }
export function visibleWidth(s: string): number;            // strips CSI SGR sequences (\x1b\[[0-9;?]*[ -\/]*[@-~]), counts code points; ● ○ • … count 1
export function createIndicator(opts: IndicatorOptions): {
  setPhase(phase: IndicatorPhase | null): void;            // null = clear + stop timer; same phase = no-op
  phase(): IndicatorPhase | null;
  label(theme: ThemeLike): string | undefined;              // undefined when idle
  borderColor(theme: ThemeLike, fallback: (s: string) => string): (s: string) => string; // tinted while active, fallback when idle
  ticks(): number;                                          // test-only
  dispose(): void;                                          // stops timer, clears phase; requestRender never called afterwards
};
// Adapted from the reference: mode→color (applyModeBorder), label table (renderLabel), PROCESSING_FRAMES spinner, blink dot,
// startAnimation/stopAnimation/syncAnimation, dispose. Adaptations: three phases only; blink 480 ms (tick % 4), spinner 120 ms/frame;
// no live-partial line (setLive/renderLiveLine NOT adopted); no i18n/profile; no keybind hint in the idle label.

// integrations/pi/editor.ts (additive)
voiceDecorator: { label(theme: ThemeLike): string | undefined; borderColor(theme: ThemeLike, fallback: (s: string) => string): (s: string) => string } | null = null;
private readonly editorTheme: ThemeLike;                    // the factory's `theme` argument (structural type)
private appBorderColor: ((s: string) => string) | undefined; // captured BEFORE redefining the accessor (base may set it in its constructor)

// integrations/pi/src/ui/feedback.ts
export type FeedbackLevel = "info" | "warning";
export interface FeedbackLine { message: string; level: FeedbackLevel }
export function cancelFeedback(dictating: boolean): FeedbackLine;
//   true  → { "voice-typing: cancelled — pending speech discarded; completed edits stay. Start again to resume.", "info" }
//   false → { "voice-typing: nothing to cancel — not dictating", "info" }
export function endFeedbackLevel(reason: string | undefined): FeedbackLevel;
//   "warning" for target_lost|disconnected|timeout|delivery_failed|load_failed|shutdown; "info" otherwise (stopped|idle|cancelled)

// integrations/pi/src/ui/mappings.ts  (pattern adapted from pi-voice-stt src/index.ts :270/:524/:534 + src/utils/keybind.ts)
export type MappingAction = "start" | "stop" | "cancel";
export interface Mapping { action: MappingAction; shortcut?: string; command?: string; description?: string }
export const BUILTIN_COMMANDS = ["voice-start", "voice-stop", "voice-cancel"] as const; // S2's commands — cannot be shadowed
export function parseKeybind(raw: string): { ok: true; keyId: string } | { ok: false; reason: string };
//   '+'-joined, case-insensitive; modifiers ⊆ {ctrl, alt, shift, super} (each once, ≥1 recommended but optional), exactly one key: /^[a-z0-9]$/ or a named key
//   from docs/keybindings.md (verify list in Task 0); canonical output lowercase, modifiers first in Pi's documented order.
export function parseMapping(raw: unknown): { ok: true; mapping: Mapping } | { ok: false; reason: string };
//   action ∈ MappingAction; at least one of shortcut|command; command /^[a-z][a-z0-9-]{0,31}$/ and ∉ BUILTIN_COMMANDS
export function registerMappings(pi: Pick<ExtensionAPI, "registerShortcut" | "registerCommand">, mappings: Mapping[], run: (action: MappingAction) => void):
  { registered: { shortcuts: number; commands: number }; skipped: Array<{ name: string; reason: string }> };
//   pi.registerShortcut(keyId, { description, handler: () => run(action) }) / pi.registerCommand(command, { description, handler })
//   Command descriptions get the hazard suffix: "(runs from an empty prompt; from a nonempty draft use the [start]/[stop]/[cancel] border controls or a shortcut)".
//   NOT ADOPTED from the reference: raw CSI-u regex interception inside handleInput (we consume zero keys; pi's KeybindingsManager matches registered shortcuts).
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: VERIFY (blocking gate — read-only)
  - RUN: cd integrations/pi && timeout 180 npm test && timeout 120 npx tsc --noEmit -p .   # baseline green before any edit (bash timeout 240/180)
  - CHECK S5 landing: ls integrations/pi/{actions.ts,status-widget.ts,THIRD_PARTY_NOTICES.md} → apply "Ordering with S5"
  - GREP API shapes (installed Pi, types only):
      grep -n 'fg(' /home/dustin/.local/lib/node_modules/@earendil-works/pi-coding-agent/node_modules/@earendil-works/pi-tui/dist/*.d.ts   # EditorTheme.fg?
      grep -rn 'registerShortcut\|registerCommand\|notify(' /home/dustin/.local/lib/node_modules/@earendil-works/pi-coding-agent/dist/core/extensions/types.d.ts
      grep -n 'ctrl+\|shift+\|alt+\|super+' /home/dustin/.local/lib/node_modules/@earendil-works/pi-coding-agent/docs/keybindings.md | head -20   # KeyId grammar
  - GREP pinned strings: grep -rn 'cancelled\|stopping…\|finishing' integrations/pi/test/*.ts   # which notify literals tests assert (reword safely)
  - READ fixtures: integrations/pi/test/wrapper.test.ts (fake pi/ctx/tui), test/smoke.test.ts + test/mock-peer.mjs (how the fake server is started/driven), test/mock-editor.ts (call log API)
  - STOP if any assumption above is contradicted; adjust the plan in the commit message, never silently.

Task 1: CREATE src/ui/session-state.ts  (+ unit cases inside test/ui-indicator.test.ts)
  - IMPLEMENT: the registry per the data model; notify on state change or new detail.reason; "ended" is sticky until a later "starting"/"idle".
  - FOLLOW pattern: module-level state + reset…ForTest like index.ts 44-62.
  - NAMING: SessionUiState / SessionUiDetail / onSessionState / setSessionState / sessionUiState.

Task 2: CREATE src/ui/indicator.ts (adapted, MIT header) + EDIT editor.ts (render-only decorator)
  - IMPLEMENT: createIndicator per the data model (adapted from input-indicator.ts: applyModeBorder, renderLabel, PROCESSING_FRAMES, timer start/stop/sync, dispose).
  - EDIT editor.ts: add `voiceDecorator`, capture `editorTheme`, intercept `borderColor` with the SAME Object.defineProperty get/set chaining used for onChange (105-125) — getter returns the decorator's tint while a phase is active else the app's function; setter stores the app's function. In renderTopBorder: `const color = this.borderColor` (now tinted while active), compute prefix visible width (25 = 2 + "[start]" 7 + 1 + "[stop]" 6 + 1 + "[cancel]" 8), label = voiceDecorator?.label(editorTheme); fill = width − 25 − (label ? visibleWidth(label) + 1 : 0); emit fill then " " + label only when fill > 0 and width ≥ BORDER_MIN_WIDTH.
  - PRESERVE: VOICE_BORDER_ZONES / voiceActionAt columns, handleInput pass-through, revision/onChange/onSubmit chains, handleMouse fall-through.
  - GOTCHA: capture the pre-existing borderColor value BEFORE defineProperty (base constructor may already have assigned it).

Task 3: CREATE src/ui/feedback.ts + EDIT session.ts (state emission + levels) — additive, symbol-anchored
  - session.ts: import { setSessionState } from "./src/ui/session-state.ts" and feedback helpers.
    runVoiceAction start: after `void c.start(...)` → setSessionState("starting").
    runVoiceAction stop: after c.stop() → setSessionState("finishing", { local: true }).
    runVoiceAction cancel: after c.cancel() → setSessionState("ended", { reason: "cancelled", local: true }); notify = cancelFeedback(true).message (was "voice-typing: cancelled"); the "not dictating" branch for cancel → cancelFeedback(false).message.
    onListening → setSessionState("listening", { reason: info.contextReason }); onFinishing → setSessionState("finishing");
    onEnded → setSessionState("ended", { reason: end.reason, recoverable: end.recoverable }); notifyUser(endMessage(...), endFeedbackLevel(end.reason))  [was "info"];
    onLoss → setSessionState("ended", { reason }); onRejected → setSessionState("ended", { reason: code }) only when currently "starting";
    releaseVoiceClient → setSessionState("idle").
  - PRESERVE: onOffer/applySplice untouched; every existing notify text other than the two cancel lines unchanged.

Task 4: CREATE src/ui/mappings.ts + test/ui-mappings.test.ts
  - IMPLEMENT parseKeybind / parseMapping / registerMappings per the data model; no side effects at import; nothing registered unless called.
  - FOLLOW pattern: reference registerShortcut(key, { description, handler }) / registerCommand(name, { description, handler }) shapes; keybind.ts's '+'-split case-insensitive parsing.

Task 5: EDIT index.ts (wiring) — additive, symbol-anchored
  - In the factory (after `setSpliceRender(...)` line ~87): `const indicator = createIndicator({ requestRender: () => tui.requestRender(), timers: indicatorTimers });` (module-level `indicatorTimers` setter `setIndicatorTimersForTest`, undefined = global timers); `editor.voiceDecorator = { label: (t) => indicator.label(t), borderColor: (t, fb) => indicator.borderColor(t, fb) }` with `ctx.ui.theme` captured for the label call site if EditorTheme lacks fg; `const unsubscribe = onSessionState((s) => indicator.setPhase(s === "starting" || s === "listening" || s === "finishing" ? s : null))`; keep `indicator`/`unsubscribe` in module `state` (one per wave).
  - session_shutdown (inside the existing block, before `state.mounted = null`): `state.indicator?.dispose(); state.unsubscribe?.(); state.indicator = null; state.unsubscribe = null;`.
  - resetStateForTest: also dispose/unsubscribe + resetSessionStateForTest().
  - PRESERVE: mount idempotence, sticky unsupported, runtime seam, wireVoiceActions(pi) call, the "No registerShortcut mappings by default" comment (extend it: "…S6 ships the validated registerMappings helper; still not called by default").

Task 6: ATTRIBUTION (Mode A) — THIRD_PARTY_NOTICES.md + README.md
  - THIRD_PARTY_NOTICES.md (NEW, or FILL S5's scaffold — never duplicate the license text): full MIT text verbatim from /home/dustin/src/pi-voice-stt/LICENSE with "Copyright (c) 2026 pi-voice-stt contributors", source URL + commit 1e134b9 (v0.11.0), then the table:
      prompt-border indicator | src/ui/input-indicator.ts (injectRightLabel, applyModeBorder, createInputIndicator, PROCESSING_FRAMES) → src/ui/indicator.ts + editor.ts (renderTopBorder label, borderColor accessor) | adapted: 3 phases, blink 480 ms, no live-partial line, no idle keybind hint
      configurable shortcut + command patterns | src/index.ts :270 registerCommand(name,{description,handler}), :524/:534 registerShortcut(key,{description,handler}); src/utils/keybind.ts ('+'-split ctrl+shift+letter parsing) → src/ui/mappings.ts | adapted: validated opt-in mappings; raw CSI-u handleInput interception NOT adopted
      cancel feedback | src/index.ts cancel branches (:347-357, :375-382) + src/i18n/strings.ts cancel notices → src/ui/feedback.ts + session.ts cancel emission | adapted: transcript-free fixed templates, immediate indicator clear, idempotent when idle
      NOT adopted | src/audio/* (capture), src/providers/* + src/cleanup/* (transcription/LLM), Enter-to-send (input-indicator.ts handleInput `mode === "recording" && matchesKey(data, "enter") → onSend`), setLive/renderLiveLine live partials, i18n/profile/speakers/realtime controllers, any timer-driven insertion.
  - README.md: "### State indicator (P1.M2.T1.S6)" under `## Mounted wrapper API` (table of states; render-only; cleared on end/shutdown); `## Attribution` after the S4 section pointing to THIRD_PARTY_NOTICES.md with the borrowed/adapted/not-adopted summary and "the reference checkout is a development reference only — not required at install or runtime; no code path reads it"; mention `registerMappings` as the validated opt-in helper for user-chosen shortcuts/commands with the slash-command caveat; `## Tests` += the three suites.

Task 7: TESTS — test/ui-indicator.test.ts, test/ui-mappings.test.ts, test/ui-tripwire.test.ts; EDIT package.json test list
  - ui-indicator: (a) phase→label/color table incl. undefined/app color when idle; (b) timer starts on first phase, one handle, stops on clear/dispose, requestRender count == ticks, none after dispose; (c) same-phase setPhase is a no-op; (d) editor decoration with a fake base: app assigns borderColor after construction → while active render uses the tint, after clear the app's function is returned unchanged; top border contains "[start] [stop] [cancel]" at the same columns and the label right-aligned; narrow width → no label; (e) session-state registry: notify on change, idempotent terminal, unsubscribe works.
  - ui-mappings: parseKeybind accepts "ctrl+shift+v"/"Ctrl+Alt+S" (canonical lowercase), rejects "ctrl+ctrl+s", "s", "ctrl+", named-key list; parseMapping rejects missing action, bad command, BUILTIN_COMMANDS, no shortcut/command; registerMappings with a fake pi: exactly N registerShortcut/registerCommand calls with the hazard suffix, zero calls for [], skipped entries carry reasons; importing the module registers nothing.
  - ui-tripwire: see "Tripwire contract".

Task 8: VALIDATE (Validation Loop) → commit "P1.M2.T1.S6: adapt pi-voice-stt reference UI pieces (indicator, opt-in mappings, cancel feedback) + attribution".
```

### Tripwire contract (test/ui-tripwire.test.ts)

```ts
// STATIC — read every *.ts under integrations/pi (excluding node_modules, excluding test/) as text:
//   forbidden anywhere: /pi-voice-stt/, /\/home\/dustin/, /cgarrot/, /mediaDevices|getUserMedia/,
//     /node:child_process|execSync|spawn\(/, /\b(ffmpeg|sox|arecord|pw-cat|paplay)\b/,
//     /\b(openai|deepgram|assemblyai|elevenlabs|groq|mistral|soniox|gladia)\b/i,
//     /onSend|matchesKey\(|\.submit\(|addToHistory\(|setEditorText/,
//     /clipboard|wl-copy|xclip|xsel|osc52|\\x1b\]52/, /\b(wtype|ydotool|hyprctl|pactl|wpctl|playerctl|notify-send|evdev)\b/,
//     /process\.env\.(DISPLAY|WAYLAND_DISPLAY|TMUX)/, /\/dev\/input/,
//     /readFileSync|readFile\(|statSync|createReadStream|readdirSync|writeFileSync|appendFile|createWriteStream/   // index.ts's single `existsSync(sockPath)` is the only fs use
//   scoped: `setInterval|setTimeout` only in src/ui/indicator.ts; `insertTextAtCursor|setText\(|setCursor\(|getLines\(|getCursor\(` forbidden under src/ui/**.
//   Scoped allowlist: exactly the MIT header lines in src/ui/indicator.ts and src/ui/mappings.ts may mention "pi-voice-stt" in a comment — strip `//` comments before scanning.
// DYNAMIC — scripted session through test/mock-peer.mjs (fake v1 server) + test/mock-editor.ts + the wrapper.test fake pi/ctx/tui, injected timers:
//   1. Start → peer replies starting, listening(context_seeded) → indicator phases [starting, listening]; editor call log empty.
//   2. peer sends final seq 1 → exactly ONE insertTextAtCursor (the S4 splice, expected padded text) → client writes {"cmd":"applied","seq":1}.
//   3. Stop → phase finishing (local) → peer finishing → ended(stopped) → phase null; socket writes ⊆ [editor-start, ping, applied, stop] and no frame payload contains "\r".
//   4. Cancel variant: the shared order log shows indicator cleared BEFORE the `cancel` frame write; a late `final` after it → zero editor calls, phase stays null; notices: exactly one "cancelled" info line.
//   5. Loss variant: peer drops / onLoss("target_lost") → phase null + one "warning" notice containing "voicectl recover".
//   6. session_shutdown → timer handles 0 (injected timers' active count), requestRender not called again, unsubscribe called; a second session_shutdown is a no-op.
```

### Implementation Patterns & Key Details

```ts
// editor.ts — borderColor accessor interception (mirror of the onChange pattern at 105-125)
this.appBorderColor = this.borderColor;               // capture whatever the base set
Object.defineProperty(this, "borderColor", {
  configurable: true, enumerable: true,
  get: () => (this.voiceDecorator ? this.voiceDecorator.borderColor(this.editorTheme, (s) => (this.appBorderColor ?? ((x: string) => x))(s)) : this.appBorderColor),
  set: (fn) => { this.appBorderColor = fn; },          // the app's assignment after the factory returns lands here
});

// renderTopBorder — label right-aligned inside the fill; pointer-zone columns unchanged
const color = this.borderColor;                         // tinted only while a phase is active
let out = "  " + color("[start]") + " " + color("[stop]") + " " + color("[cancel]");
const label = this.voiceDecorator?.label(this.editorTheme);
const reserve = label ? visibleWidth(label) + 1 : 0;
const fill = width - PREFIX_VISIBLE_WIDTH - reserve;
if (fill > 0) out += color("\u2500".repeat(fill));
if (label && fill > 0) out += label;

// session.ts — the ONLY event→state emission points (additive)
void c.start({ context: pinned.context }); setSessionState("starting");
if (action === "stop") { c.stop(); setSessionState("finishing", { local: true }); }
else { c.cancel(); setSessionState("ended", { reason: "cancelled", local: true }); }   // S3 revoke already precedes the frame write

// index.ts — per-wave wiring inside the factory
const indicator = createIndicator({ requestRender: () => tui.requestRender(), timers: indicatorTimers });
editor.voiceDecorator = { label: (t) => indicator.label(t), borderColor: (t, fb) => indicator.borderColor(t, fb) };
state.indicator = indicator;
state.unsubscribe = onSessionState((s) => indicator.setPhase(isPhase(s) ? s : null));
```

### Integration Points

```yaml
CONFIG: none (no new config keys; interval/blink are code constants). No daemon, systemd, compositor or desktop change.
ROUTES/COMMANDS: none added. Existing /voice-start|stop|cancel (S2) untouched; registerMappings is exported for S5 only.
DOCS: [Mode A] integrations/pi/README.md (Attribution + State indicator + Tests) and integrations/pi/THIRD_PARTY_NOTICES.md.
PLAN: do not edit tasks.json / prd_snapshot.md / PRD.md. Research notes live in plan/009_ef3b49b0fc0d/P1M2T1S6/research/.
```

---

## Validation Loop

All commands from `/home/dustin/projects/voice-typing/integrations/pi`, each with an inner `timeout` and a bash-tool timeout ≥ inner + 30 s (repo AGENTS.md). No daemon, `voicectl`, pytest, PTY or real socket is involved.

### Level 1: Syntax & Style (Immediate Feedback)

```bash
timeout 120 npx tsc --noEmit -p .                       # the project's only static gate (strict, nodenext)
grep -n 'setInterval\|setTimeout' *.ts src/**/*.ts       # Expected: only src/ui/indicator.ts
git status --short                                        # Expected: only files in "Desired codebase tree"
```

### Level 2: Unit Tests (Component Validation)

```bash
timeout 120 node --test test/ui-indicator.test.ts test/ui-mappings.test.ts      # after Tasks 1-4
timeout 120 node --test test/ui-tripwire.test.ts                                 # after Tasks 5-7
timeout 180 npm test                                                            # ALL suites incl. the existing wrapper/smoke/protocol/client/net-transport/target/guard/splice
# Expected: all pass; the pre-existing suites pass WITHOUT modification (any diff in them is a regression signal — fix the source, not the test).
```

### Level 3: Integration Testing (System Validation)

```bash
# The dynamic tripwire IS the integration test (fake v1 socket server + fake editor + fake pi, injected timers):
timeout 120 node --test test/ui-tripwire.test.ts
# Manual hermetic smoke in an isolated Pi (optional, env-gated like tests/pi_seam_lab.py — never the user's live session):
#   start → "Starting…" accent border → "● Listening" red blink → dictate nothing → [stop] → "Finishing" → normal border.
# Expected: phases in Table order; zero editor calls outside the splice; nothing left running after /quit or /reload (session_shutdown).
```

### Level 4: Creative & Domain-Specific Validation

```bash
# Attribution present and exact:
grep -c 'pi-voice-stt' integrations/pi/README.md integrations/pi/THIRD_PARTY_NOTICES.md      # ≥ 3 and ≥ 2
grep -n 'Copyright (c) 2026 pi-voice-stt contributors' integrations/pi/THIRD_PARTY_NOTICES.md
diff <(sed -n '1,21p' /home/dustin/src/pi-voice-stt/LICENSE) <(sed -n '/MIT License/,/SOFTWARE\./p' integrations/pi/THIRD_PARTY_NOTICES.md | head -21) && echo "license text verbatim"   # research-time check only; the implementer copies the text once
# No runtime reference to the checkout:
grep -rn 'pi-voice-stt\|/home/dustin/src' integrations/pi --include='*.ts' --include='*.json' | grep -v 'THIRD_PARTY\|Adapted from'   # Expected: no output
# Nothing registered by default:
grep -n 'registerShortcut\|registerCommand' integrations/pi/*.ts integrations/pi/src/**/*.ts   # Expected: only session.ts wireVoiceActions (S2 commands) and src/ui/mappings.ts (helper body)
```

---

## Final Validation Checklist

### Technical Validation
- [ ] `timeout 180 npm test` green (all 11 suites); `timeout 120 npx tsc --noEmit -p .` clean.
- [ ] No new dependency; package.json `test` list extended; no `license`/peer changes beyond S5's scope.
- [ ] Timers: exactly one interval while a phase is active; none after clear/dispose/session_shutdown (asserted with injected timers).

### Feature Validation
- [ ] Starting / Listening / Finishing rendered on the prompt border and cleared on ended/loss/reject/shutdown; Cancel clears before the frame write; late final after cancel → zero editor calls.
- [ ] One `insertTextAtCursor` per accepted final (S4), zero `setText`, zero `onSubmit`, only protocol frames on the socket — asserted in the tripwire.
- [ ] Cancel: one `info` line (sent) / one `info` line (not dictating); loss: one `warning` with the recover hint; no recognition text in any notice.
- [ ] `registerMappings` registers exactly what it is given; nothing by default; command descriptions carry the slash-command hazard.

### Code Quality Validation
- [ ] Additive, symbol-anchored edits in index.ts/session.ts/editor.ts; S2/S3/S4 files untouched; S5's files untouched (or consumed, per Task 0).
- [ ] Every adapted file has the MIT header notice; THIRD_PARTY_NOTICES.md carries the verbatim license and the table; README Attribution states the checkout is not required.

### Documentation & Deployment
- [ ] README: State indicator subsection, Attribution section, Tests list updated.
- [ ] Commit message names the item and lists borrowed vs adapted vs not adopted.

---

## Anti-Patterns to Avoid

- ❌ Copying the reference's `VoiceEditorWrapper.handleInput` key interception, Escape-to-cancel or Enter-to-send — we consume zero keys; Stop/Cancel come from the border controls, S5's callables, or opt-in registered shortcuts.
- ❌ Rendering live partial text in the editor (reference `setLive`/`renderLiveLine`) — v1 has no live partials and transcript must not appear in status.
- ❌ Calling `pi.registerShortcut`/`registerCommand` at import or by default.
- ❌ A timer that does anything but `requestRender()`, or that survives `session_shutdown`.
- ❌ Reading/writing the editor from UI code (`setText`, `insertTextAtCursor`, caret moves) — the only editor write is S4's `applySplice`.
- ❌ Duplicating S2's end/loss message text or S5's `SessionUiState`/widget; editing S2/S3/S4/S5 files.
- ❌ Any runtime dependency on `/home/dustin/src/pi-voice-stt` or on display/compositor/clipboard tools.
- ❌ Rewording notify literals that existing tests pin without checking (Task 0 grep) — fix the source, never loosen a test.

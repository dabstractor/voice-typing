# P1.M3.T3.S3 research — typed Stop/Cancel without editing the pinned draft (BUG-005)

Verified in the WORKING TREE at research time (HEAD 288a649 + the landed P1.M3.T3.S1/S2 edits:
`index.ts`, `editor.ts`, `mappings.ts`, `ui-tripwire.test.ts` already contain S2's candidate
branch and keyboard rig). Re-grep symbols before editing — anchors shift. Companion note:
`pi_host_internals.md` (Pi 1.7.0 dist evidence; the facts cited below as §H.n refer to it).

## §0 Why skipping `onKeyObserved` is not enough
- Pi submits a slash command through `Editor.submitValue()`, which rewrites the draft to
  `{lines:[""],cursor 0,0}`, fires `onChange("")` and only THEN calls `onSubmit` (§H.4). The
  typed text `/voice-stop` itself goes through `insertTextAtCursor` → `onChange` →
  `VoiceEditor.onTextChanged` → `TargetGuard.observeChange` → `revoke("edit")`, and the
  submit fires `onSubmitObserved` → `revoke("submit")`. Exempting the key observation still
  leaves change/submit revocation AND destroys the pinned draft. ⇒ The token must never
  reach the base editor.
- Normal typing is NOT coalesced: `StdinBuffer` emits one sequence per key (§H.2); paste is
  one atomic `\x1b[200~…\x1b[201~` event. Direct callers (tests) may pass any string.
- Enter: base Editor tests NEWLINE before SUBMIT; bare `\n` inserts a newline (§H.1, §H.6).
  `matchesKey(data,"enter")` accepts `"\r"`, `"\n"` (legacy), `"\x1bOM"`, `"\x1b[13u"`.
  Confirm rule: `matchesKey(data,"enter") && data !== "\n"`.
- Public read-only facts: `getText()`, `getExpandedText()`, `getCursor()`,
  `isShowingAutocomplete()` (§H.3). No public selection getter → use optional `hasSelection?.()`.

## §1 Repo seams (working tree)
- `editor.ts`: observer fields :93-110 (`onKeyObserved`, `shortcutArbiter`, `onTextChanged`,
  `onVoiceAction(action,"pointer")`, `onSubmitObserved`, `onInputSettled`), `revision`,
  `keyStrokeCount`; `handleInput` :193-210 (S2 candidate branch; legacy path = observe →
  delegate → settle); `handleMouse` :215-229 (border zones; fall-through → settled);
  `eligibility()` :262-268 (paste-marker refusal); `renderTopBorder` :275-290
  (`[start] [stop] [cancel]` + fill + right-aligned `voiceDecorator.label()`; ANSI-aware
  `visibleWidth`; stock border when `width < BORDER_MIN_WIDTH`).
  Imports: `CustomEditor` from `@earendil-works/pi-coding-agent`; `visibleWidth` from
  `./src/ui/indicator.ts`; pi-tui types. `index.ts` already imports `matchesKey, KeyId` from
  `@earendil-works/pi-tui` (:19) — the editor may import `matchesKey` too.
- `src/guard.ts`: `observeInput` :173-176 (external chord ⇒ `external_action`, else
  `user_input`); `observeSettled` :179+ (paste / `mount.valid()`+`checkMounted()` ⇒
  `replaced` / selection / caret / mode); `observeChange` :204+ ⇒ `edit`; `attach` :240-267
  chains the four observers and restores them on detach. NO change here (fail-shut path).
- `session.ts`: `currentTargetGuard()` :87; `runVoiceAction` :238-304 (`stop` ⇒ `c.stop()` +
  `setSessionState("finishing",{local:true})`; `cancel` ⇒ `c.cancel()` + `ended(cancelled)`);
  `wireVoiceActions` :306-327 — descriptions at :315-326.
- `src/ui/mappings.ts`: `BUILTIN_COMMANDS` :30, `COMMAND_RE = /^[a-z][a-z0-9-]{0,31}$/` :63
  (⇒ token ≤ 32 chars, staged buffer ≤ 33), `MappingRegistration` :188-195 (`keys` from S2),
  `registerMappings` :201-236 (commands registered :226-233; names NOT returned yet).
- `index.ts` (working tree): module state `state.mounted` :52; `resetStateForTest` :83-94
  (resets `shortcutArbiter` :94); `mountEditor` :107 → `new VoiceEditor(...)` :114 →
  `state.mounted = editor` :117 → `editor.shortcutArbiter = shortcutArbiter` :120; guard
  mount adapter :149-152 (`checkMounted: () => state.mounted === editor`); factory
  `createVoiceTypingExtension(pi, options)` :183; `createShortcutArbiter` :194;
  `pi.on("session_start")` :197 → `mountEditor(ctx)` :216. Static guard
  (`test/wrapper.test.ts:425-440`, comments stripped): index.ts must not contain
  `"node:fs"`, `SocketPeerRuntime`, `MockRuntime`, `EditorRuntime`, `"key"`, `"change"`,
  `state.runtime`.
- `test/ui-tripwire.test.ts`: STATIC tripwire :126-145 — any file under `src/ui/` must NOT
  contain the token `setTimeout`, nor `insertTextAtCursor|setText(|setCursor(|getLines(|getCursor(`
  (regex on RAW source, comments included); `setInterval` only in `src/ui/indicator.ts`.
  `FakeTimers` :176-194 (interval-only; add a sibling `FakeTimeouts` for this task).
  `FakeV1Peer` :196-271 (`start()`, `writes` frame log, `send({event,id,seq,text})`,
  `lastId()`, `notices`, `order`, `close()`). `waitFor` :322. `makeKeyboardRig` :548-637:
  real mounted `VoiceEditor` via the factory with `fakeTui()/fakeTheme()/fakeKeybindings()`
  (Proxy: every keybinding query returns undefined), `setTargetGuardFactory` capturing
  `liveGuard`, `guardFactoryCalls`, `press(data) => editor.handleInput(data)`,
  `startSession()`. Confirmed-Stop leg :654-695 is the splice+ACK template:
  `peer.send({event:"final", id, seq:1, text})` → `editor.getText()` includes text →
  `peer.writes` has `"cmd":"applied"` with `"seq":1` → no `lost` → `finishing`+`ended`.
- Runner: `cd integrations/pi && timeout 180 node --test test/<files>` (package.json:8 lists
  files explicitly — ADD the new test file there); `npm run typecheck` = `tsc --noEmit -p .`.
  Node v24.22.0 (`node:test` mock timers exist, but this design injects fake timers instead).

## §2 Locked design (the narrowest fail-closed change)
1. NEW pure `src/ui/command_stage.ts` (no Pi imports, no `setTimeout` token, no editor method
   names in the source): `createCommandStage(deps)` → `{ feed(data,{promptEmpty}), active(),
   display(), tokens(), reset() }` returning `held | confirmed | replay(held[]) | dropped | pass`.
2. `editor.ts`: owns the stage; `handleInput` order = count → (stage active? feed) →
   (S2 candidate? S2 path) → (armable? feed) → legacy path. Replay routes each held chunk
   through the SAME S2-aware unstaged path (no recount). Confirm ⇒ `onVoiceAction(action,"typed")`.
   The staged token renders right-aligned in the top border while active.
3. `index.ts`: built-in tokens ON by default (stop/cancel only); aliases from
   `registerMappings(...).commands` (new additive field); `editor.voiceTarget = () =>
   state.mounted !== editor ? "gone" : currentTargetGuard()?.live ? "live" : "inactive"`.
4. `guard.ts`, `session.ts` logic, `native-client.ts`: untouched (session.ts: descriptions only).

## §3 Precedent for the constants
- Idle timeout: Readline `keyseq-timeout` (500 ms), zsh `KEYTIMEOUT` (0.4 s), Neovim
  `ttimeoutlen`/`timeoutlen` (100/1000 ms) all disambiguate ESC prefixes — far too short for
  *typing* a word. 2 000 ms idle between staged keys is the bounded, human-typing-safe value;
  it only ever REPLAYS, never confirms.
- Max staged length = 1 + 32 (`COMMAND_RE`) ⇒ a buffer longer than 33 can never complete.

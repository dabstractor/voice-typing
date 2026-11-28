# P1.M3.T3.S2 research — confirmed Stop/Cancel shortcut dispatch ahead of ordinary-input loss (BUG-005)

Verified at research time. Line anchors are CURRENT at HEAD; P1.M3.T3.S1 (parallel) edits
`index.ts`, so re-grep symbols there before editing.

## §0 The bug, precisely
- `integrations/pi/editor.ts:179-184` `VoiceEditor.handleInput`: `keyStrokeCount++` →
  `this.onKeyObserved?.(data)` → `super.handleInput(data)` → `this.onInputSettled?.()`.
- `src/guard.ts:240-249` `attach()` chains `ed.onKeyObserved = (d) => { prevKey?.(d);
  this.observeInput(d); }`; `observeInput` :173-176 revokes `external_action` for the
  external chord else `user_input` on ANY key → `client.lost()`.
- Pi 1.7.0 dispatches extension shortcuts INSIDE `super.handleInput` (CustomEditor checks its
  public `onExtensionShortcut` first; the host-installed handler synchronously invokes the
  registered callback and returns consumed). So the Stop/Cancel chord itself, and the first
  `/` of a slash command, revoke the session before the action runs. Slash is S3's; this task
  is REGISTERED SHORTCUTS only (Stop/Cancel).
- `src/ui/mappings.ts:197-226` `registerMappings(pi, mappings, run)` — validated opt-in
  helper; returns `MappingRegistration {registered:{shortcuts,commands}, skipped}` :188-191.
  `index.ts:245-249` comment confirms it is NOT called in production; default export
  `voiceTypingPiExtension(pi)` at :168; mount `new VoiceEditor(tui, theme, keybindings, {…})`
  at :104. VoiceEditor ctor :117; public observer field pattern `onKeyObserved` :92.
- `session.ts:238-300` `runVoiceAction` (stop → `c.stop()` + `finishing`; cancel → `c.cancel()`
  + `ended` synchronously); `wireVoiceActions` :306-327 (commands only).

## §1 Host facts (version-pinned, plan architecture/external.md — do not re-derive)
- Effective dispatcher checks extension shortcuts FIRST and returns whether consumed; the
  registered callback runs synchronously BEFORE the consumed return.
- `ExtensionRunner.getShortcuts` SKIPS restricted built-in conflicts and RESOLVES extension
  collisions — a locally configured chord is NOT proof the host will call our handler.
- `@earendil-works/pi-tui` 1.7.0 exports `matchesKey` (terminal key normalization); guard's
  default external matcher is `editor.voiceKeybindings?.matches(data, "app.editor.external")`
  (guard.ts:90-92).
- The installed package is not resolvable from `integrations/pi` via node resolution here
  (`require.resolve` empty) — treat external.md's pinned-commit evidence as the contract.

## §2 Locked design
1. NEW `src/ui/shortcut_confirm.ts` — `ConfirmedShortcutArbiter` (pure, no Pi imports):
   `setKeys(entries:{action:"stop"|"cancel"; key:string}[])`, `isCandidate(data)` (exact
   host-normalized chord vs ONLY adapter-owned stop/cancel keys; else null), `begin(action)`,
   `markDispatched(action): boolean` (true only while a candidate for that action is open),
   `resolve(): {action, confirmed}|null` (always clears). Factory `createShortcutArbiter()`.
2. `editor.ts`: public field `shortcutArbiter: ConfirmedShortcutArbiter | null = null` (the
   :92 pattern). `handleInput`: non-candidate → byte-identical legacy path. Candidate →
   `begin` → `super.handleInput` → `resolve`; if NOT confirmed → `this.onKeyObserved?.(data)`
   (ordinary loss, fail shut); confirmed → skip ONLY the key observation; `onInputSettled`
   ALWAYS runs; change/submit observers untouched. Exceptions from super: resolve + observe
   (fail shut) then rethrow.
3. `mappings.ts`: additive `keys: Array<{action, key}>` on `MappingRegistration` (parsed,
   registered shortcut keys only).
4. `index.ts`: `createVoiceTypingExtension(pi, options:{mappings?: Mapping[]} = {})` holding
   the current body; `export default (pi) => createVoiceTypingExtension(pi)` (EMPTY default
   → no registerMappings call, no keys — policy preserved). Mount sets
   `editor.shortcutArbiter = arbiter`; when `options.mappings` non-empty:
   `registerMappings(pi, mappings, confirmedRun)` where `confirmedRun = (a) => {
   arbiter.markDispatched(a); return runVoiceAction(a) }`; then
   `arbiter.setKeys(res.keys.filter(k => k.action !== "start"))`. Opt-in route for users = a
   tiny wrapper extension importing the named factory (no env var, no daemon setting).
5. `guard.ts`: NO code change (observeInput IS the fail-shut path). S3 owns slash; S4 owns
   lossMessage; S1 owns telemetry removal.

## §3 Test seams (verified)
- Runner: `cd integrations/pi && timeout 180 node --test test/<files>` (package.json:8).
- `test/ui-tripwire.test.ts:338 makeRig()` (real mounted VoiceEditor + MockEditor-backed guard
  factory; `new TargetGuard({…})` :361) — the mounted-editor harness.
- No test fakes `onExtensionShortcut` yet → the fake effective host assigns the PUBLIC field
  `editor.onExtensionShortcut = (data) => { …synchronously call the registered callback for a
  matching chord and return true… }` with conflict variants: consumed-without-callback
  (collision), unconsumed (built-in conflict), callback-then-edit.
- `test/ui-mappings.test.ts:118-154` registerMappings call style (fake `pi` host, `runs` log).
- `test/guard.test.ts:123` `new TargetGuard({mount, editor, client: () => client, matcher})`.
- `index.ts:72 resetStateForTest()` — reset the arbiter there (S1 also edits this fn: keep the
  hunk to one line).
- README sections: "Mounted wrapper API" :49, "Install (S5 will polish)" :104, "Target pinning,
  context opt-out and target-loss triggers" :224 (key guard).

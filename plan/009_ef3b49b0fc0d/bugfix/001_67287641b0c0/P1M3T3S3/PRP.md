# PRP — P1.M3.T3.S3: Route typed Pi Stop/Cancel commands without editing the pinned draft (BUG-005)

## Goal

**Feature Goal**: While a native dictation session is LIVE on the mounted Pi editor, a user who
types `/voice-stop` (or `/voice-cancel`, or a registered alias) into a GENUINELY EMPTY prompt and
presses Enter gets the SAME adapter action as the `[stop]`/`[cancel]` border control — Stop drains
and applies the in-flight final (P1.M3.T1.S1 contract), Cancel applies nothing — WITHOUT any of
the typed keystrokes reaching the pinned draft, the guard being revoked, or the draft being
cleared/re-pinned. Today every typed `/` is `user_input` loss, and even if that were exempted,
Pi's `submitValue()` rewrites the draft before any command handler runs, so the pinned target is
destroyed (see research). Every other typed key — other slash commands, incomplete prefixes plus
timeout, paste, movement, Ctrl chords, a nonempty draft, a replaced mount — keeps today's
fail-closed behavior: the held keystrokes are replayed through the existing observe-before-delegate
path on the SAME mount (never into a replacement), exactly as if staging had never existed.

**Deliverable** (1 new module, 4 modified source files, 1 new test, 2 extended tests, docs):
1. NEW `integrations/pi/src/ui/command_stage.ts` — `createCommandStage(deps)`: pure staging
   recognizer (no Pi imports, no timers of its own, no editor access).
2. `integrations/pi/editor.ts` — the stage on the mounted editor: `handleInput` routing
   (staged → S2 candidate → arm → legacy), replay through the unstaged path, the staged token
   rendered in the top border, `onVoiceAction` source `"typed"`, injectable `stageTimers`.
3. `integrations/pi/src/ui/mappings.ts` — additive `MappingRegistration.commands` (names).
4. `integrations/pi/index.ts` — built-in tokens on by default + aliases; `editor.voiceTarget`
   predicate; `resetStateForTest` one line.
5. `integrations/pi/session.ts` — command DESCRIPTIONS only (empty-prompt path documented).
6. NEW `integrations/pi/test/command-stage.test.ts` (recognizer unit tests) + typed-command legs
   in `test/ui-tripwire.test.ts` (real mounted editor, per-keystroke `handleInput`, FakeV1Peer)
   + `commands` assertions in `test/ui-mappings.test.ts` + `package.json` test list.
7. `integrations/pi/README.md` (Mode A): typed-command route + draft-safe alternatives.

**Success Definition**: `cd integrations/pi && timeout 120 npm run typecheck` clean; `timeout 240
node --test test/command-stage.test.ts test/ui-mappings.test.ts test/ui-tripwire.test.ts
test/shortcut-confirm.test.ts test/guard.test.ts test/wrapper.test.ts` all pass (existing S1/S2
legs unchanged); typed `/voice-stop`⏎ on a live session → `finishing` → drain final spliced +
`applied` ACK seq 1 on the SAME client, no `lost`, `ended(stopped)`, zero warnings, draft
revision untouched by the keys, `guardFactoryCalls() === 1`; typed `/voice-cancel`⏎ →
`ended(cancelled)`, zero splice, zero ACK; every fail-closed leg revokes exactly as today;
`git status --porcelain` shows only the files above (plus S1/S2's own in-flight files).

## User Persona

**Target User**: The Pi user dictating with voice-typing who has hands on the keyboard and types
the documented `/voice-stop` instead of reaching for the mouse — today that ALWAYS ends the
session as `target_lost` with a recovery warning and the in-flight words are never inserted.

**Use Case**: Dictating into an empty prompt (the normal case — text is spoken, not typed). The
user types `/voice-stop` and presses Enter: the border shows the staged token while typing, the
session drains, the last sentence lands, the session ends normally.

**User Journey**: `[start]` → speak → type `/` (the border's right side shows `/▏`) →
`voice-stop` (border shows `/voice-stop▏`) → ⏎ → "voice-typing: stopping…" → the in-flight final is
inserted → indicator clears on `ended`. Mistypes (`/voice-stoq`) or waits > 2 s mid-token: the
typed characters appear in the draft as ordinary text and the session is lost exactly as today
(recovery hint). With a NONEMPTY draft: typed `/` is ordinary input (loss) — the user must click
`[stop]`/`[cancel]` or use a registered shortcut (draft-safe; S2).

**Pain Points Addressed**: BUG-005 — "every keyboard route to Stop (`/voice-stop` command …)
self-revokes the session before the Stop handler runs — only the mouse border control stops."

## Why

- PRD §4.8.1 D ("expose an editor-native action … Start/Stop/Cancel") and §C ("Stop drains,
  retaining the editor as sink") are unmet for the documented typed route. PRD §2.5 recommends
  exempting "slash-command keystrokes" — but Pi's submit path mutates and clears the draft, so a
  key exemption alone is insufficient; the token must be recognized OUTSIDE the draft.
- Built on P1.M3.T3.S2 (landed in the working tree): `createVoiceTypingExtension(pi, options)`,
  `editor.shortcutArbiter` candidate window in `handleInput`, `registerMappings(...).keys`.
  S3 adds the typed route through the SAME `onVoiceAction → runVoiceAction` surface; it does not
  touch `guard.ts` (the fail-shut path), the client, or the daemon. S4 owns `lossMessage`.
- Built-in typed Stop/Cancel is ON by default (unlike S2's shortcuts): it only intercepts
  printable text beginning with `/` in a genuinely empty prompt during a live session — input
  that today is a guaranteed loss — so it cannot collide with host keybindings or widen anything.

## What

- **Arm** (no stage active) requires ALL of: `voiceTarget() === "live"` (guard live AND this
  editor is the mounted one); the prompt is genuinely empty (`getText() === ""`, cursor `(0,0)`,
  `eligibility().ok`, `isShowingAutocomplete?.() !== true`, `hasSelection?.() !== true`); the
  key chunk is printable-only text (every code point ≥ 0x20, none 0x7F/ESC) that starts with `/`
  AND is a prefix of an eligible token. Otherwise the key takes today's path (`pass`).
- **Eligible tokens**: `/voice-stop`, `/voice-cancel` (built-ins, always) + registered alias
  command names whose mapping action is `stop` or `cancel`. NEVER `/voice-start` (native Start
  from an idle prompt stays Pi's own command; during a live session it stays ordinary input).
- **Hold**: further printable-only chunks that keep the buffer a prefix of an eligible token and
  ≤ 33 chars (1 + `COMMAND_RE`'s 32). Each hold restarts the idle timer (2 000 ms).
- **Confirm**: `matchesKey(data,"enter") && data !== "\n"` while the buffer EXACTLY equals a
  token and `voiceTarget() === "live"` → clear the stage, `this.onVoiceAction(action,"typed")`
  (index.ts → `runVoiceAction`). Enter and the staged keys are consumed — never delegated.
- **Deviation** (replay): any non-printable key (ESC sequences, arrows, Tab, Backspace, Ctrl
  chords, bracketed-paste markers, bare `\n`, `\x1b\r`, `\x1b[13;2~`), a chunk that breaks the
  prefix rule or the length cap, Enter on a strict prefix, liveness lost (`"inactive"`), or the
  idle timer firing. Replay = the held chunks in order followed by the triggering chunk (if
  any), each routed through the UNSTAGED path (S2 candidate window or legacy observe → delegate
  → settle; `keyStrokeCount` NOT re-incremented). `"gone"` (this editor no longer mounted) ⇒
  `dropped`: nothing is replayed, ever, into a replacement or a new session.
- **Visible staging**: while active the top border shows the staged token right-aligned
  (e.g. `/voice-st▏`), omitted under `BORDER_MIN_WIDTH` like the label; a render is requested on
  every stage change. Timer fires only REPLAY (never confirm). Timers are cleared on
  confirm/deviation/drop and guarded by a generation token against stale fires.
- **Docs (Mode A)**: `session.ts` command descriptions mention the empty-prompt typed path;
  README "Mounted wrapper API" gains a "Typed slash commands" subsection and the target-pinning
  key-guard paragraph names the draft-safe alternatives.

### Success Criteria

- [ ] Typed `/voice-stop` + Enter (per keystroke through the real mounted editor) → guard stays
      live, `finishing`, drain final spliced + ACKed on the same client, `ended(stopped)`, no
      `lost`, zero warnings, draft revision unchanged by the keys, no re-pin.
- [ ] Typed `/voice-cancel` + Enter → `ended(cancelled)`, zero splice, zero `applied`.
- [ ] A registered alias (`{action:"stop", command:"vs"}`) is staged and routed identically.
- [ ] `/voice-start` is never staged (idle → Pi's native command; live → ordinary loss).
- [ ] Unrelated command, strict prefix + Enter, prefix + idle timeout, paste, movement key,
      nonempty draft → `revocationReason === "user_input"`, `lost` frame, replayed text in the
      draft, NO stop/cancel frame — identical to today.
- [ ] Mount replaced/unmounted during staging → held keys dropped (draft stays empty), no action.
- [ ] Default extension: tokens are exactly the two built-ins; no options needed.
- [ ] S2 suites and the static tripwires (timers/editor-access under `src/ui/`, index.ts
      needles) stay green; `guard.ts`, `native-client.ts` untouched.

## All Needed Context

### Context Completeness Check

_Pass._ The research pins: why the draft is destroyed by the native submit path; the exact
host key semantics (per-key splitting, Enter vs newline, printable vs sequences); every seam
with working-tree line anchors; the complete recognizer/editor/index design with the fail-shut
and replay rules; the rig functions and the splice+ACK template; and the static-tripwire
constraints that dictate file placement and injected timers.

### Documentation & References

```yaml
# MUST READ — this task's research
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T3S3/research/staging_design.md
  section: "ALL (§0–§3): why key exemption is insufficient, repo seams with anchors, locked design, constants."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T3S3/research/pi_host_internals.md
  section: "§1 (handleInput order + exact key tests), §2 (per-key splitting, paste), §3 (public read-only facts),
           §4 (submitValue clears BEFORE onSubmit), §8 (recognizer rules)."
  critical: "Bare '\\n' inserts a newline, it does not submit — never treat it as confirmation."

# MUST READ — the prescribing notes
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/adapters.md
  section: "BUG-005 — the slash paragraph ('Stage only bounded, exact eligible control command tokens
            in transient UI-owned input, off the pinned draft … replay rejected buffered ordinary input
            on the still-current editor …')."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T3S2/PRP.md
  why: "The contract S3 builds on: createVoiceTypingExtension(pi, options), editor.shortcutArbiter,
        the candidate window in handleInput, registerMappings(...).keys, makeKeyboardRig legs."
  critical: "S2's path must stay behavior-identical — it becomes routeUnstaged(); replay uses it."

# MUST EDIT — the staging site
- file: integrations/pi/editor.ts
  why: ":93-110 observer field pattern (copy for voiceTarget/stageTimers); :193-210 handleInput
        (S2 candidate branch — extract into routeUnstaged, add staging around it); :215-229
        handleMouse (pointer route — leave staging lazy); :262-268 eligibility(); :275-290
        renderTopBorder (add the staged token right-aligned with visibleWidth)."
  pattern: "legacy path = onKeyObserved → super.handleInput → onInputSettled; candidate path = begin →
            super → resolve → observe unless confirmed → settled."
  gotcha: "keyStrokeCount++ stays FIRST and counts a key ONCE (replay must not recount). The settled
           observer runs inside routeUnstaged per replayed key, exactly as the legacy path does."

# MUST EDIT — alias names
- file: integrations/pi/src/ui/mappings.ts
  why: ":30 BUILTIN_COMMANDS; :63 COMMAND_RE (⇒ max token 32); :188-195 MappingRegistration (add
        `commands`); :201-236 registerMappings (push {action, name: mapping.command} in the command
        branch :226-233). parseMapping stays the ONLY validator."
  gotcha: "`COMMAND_HAZARD` text stays accurate (typed commands work from an EMPTY prompt only)."

# MUST EDIT — production entry (S1/S2 edits are in the working tree; re-grep symbols)
- file: integrations/pi/index.ts
  why: ":52 state.mounted; :83-94 resetStateForTest (add ONE line); :107-120 mountEditor (assign
        editor.voiceTarget + editor.commandStage.setTokens(commandTokens) next to :120); :149-152
        mount adapter (same identity test); :183 createVoiceTypingExtension (after
        registerMappings: commandTokens = builtins + res.commands minus start)."
  gotcha: "Static guard (wrapper.test.ts:425-440, comments stripped): never write the literals
           '\"key\"', '\"change\"', '\"node:fs\"', 'SocketPeerRuntime', 'MockRuntime',
           'EditorRuntime', 'state.runtime' in index.ts production code."

# MUST READ (no logic edit) — the action path and the guard
- file: integrations/pi/session.ts
  why: ":87 currentTargetGuard(); :238-304 runVoiceAction (stop ⇒ c.stop()+finishing; cancel ⇒
        c.cancel()+ended(cancelled)); :306-327 wireVoiceActions — EDIT ONLY the three description
        strings (:315-326) per DOCS."
- file: integrations/pi/src/guard.ts
  why: ":173-176 observeInput (fail-shut); :179-230 settled/change/submit observers; :240-267
        attach(). NO code change — a staged key is simply never observed; a replayed key is."

# TEST RIGS
- file: integrations/pi/test/ui-tripwire.test.ts
  why: ":126-145 STATIC tripwire (no `setTimeout`, no editor method names under src/ui/);
        :176-194 FakeTimers (add FakeTimeouts sibling); :196-271 FakeV1Peer; :322 waitFor;
        :548-637 makeKeyboardRig (copy as makeTypedRig); :654-695 confirmed-Stop leg = the
        splice+ACK assertion template."
- file: integrations/pi/test/ui-mappings.test.ts   # :118-154 registerMappings call style
- file: integrations/pi/test/mock-editor.ts        # not used by the typed legs (real editor)
- file: integrations/pi/package.json               # :8 explicit test file list — ADD the new file

# HOST FACTS (version-pinned; installed dist is the contract)
- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/src/modes/interactive/components/custom-editor.ts
  why: "handleInput order: onExtensionShortcut first, …, super.handleInput last."
- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/tui/src/components/editor.ts
  why: "newline tested before submit; bare '\\n' inserts a newline; submit = keybinding 'tui.input.submit'
        (default enter); submitValue() clears the draft BEFORE onSubmit; bracketed paste via
        data.includes('\\x1b[200~')."
- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/tui/src/keys.ts
  why: "matchesKey(data,'enter') accepts '\\r', '\\n' (legacy only), '\\x1bOM', '\\x1b[13u'."
- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/tui/src/stdin-buffer.ts
  why: "normal typing arrives ONE sequence per handleInput call; paste arrives as one wrapped event."

# PRECEDENT (constants)
- url: https://tiswww.case.edu/php/chet/readline/readline.html
  why: "keyseq-timeout (500 ms) — ESC-prefix disambiguation precedent; too short for typing a word."
- url: http://zsh.sourceforge.net/Doc/Release/Zsh-Line-Editor.html
  why: "KEYTIMEOUT (0.4 s): incomplete prefix is flushed as ordinary input — the same replay rule."
- url: https://nodejs.org/api/test.html#class-mocktimers
  why: "Alternative to injected fake timers; NOT used — the repo injects timers (FakeTimers pattern)."
```

### Current Codebase tree (excerpt; working tree incl. landed S1/S2)

```bash
integrations/pi/
├── index.ts                     # S1/S2 edits present: factory, arbiter wiring, mount, resetStateForTest
├── editor.ts                    # S2 candidate branch in handleInput (:193-210)
├── session.ts                   # runVoiceAction / wireVoiceActions (descriptions :315-326)
├── src/guard.ts                 # fail-shut observers (no edit)
├── src/ui/mappings.ts           # BUILTIN_COMMANDS, COMMAND_RE, MappingRegistration.keys
├── src/ui/shortcut_confirm.ts   # S2 arbiter (no edit)
├── src/ui/indicator.ts          # only file allowed to use setInterval
├── test/ui-tripwire.test.ts     # static tripwires + FakeV1Peer + makeRig + makeKeyboardRig
├── test/ui-mappings.test.ts / test/guard.test.ts / test/wrapper.test.ts / test/shortcut-confirm.test.ts
└── package.json                 # "test" lists files explicitly
```

### Desired Codebase tree with files to be added

```bash
integrations/pi/
├── src/ui/command_stage.ts      # ← NEW: createCommandStage(deps) — pure recognizer
├── editor.ts                    # ← EDIT: stage routing, replay, border hint, "typed" source
├── src/ui/mappings.ts           # ← EDIT: MappingRegistration.commands (additive)
├── index.ts                     # ← EDIT: tokens (builtins + aliases), editor.voiceTarget, reset line
├── session.ts                   # ← EDIT: three command descriptions only
├── test/command-stage.test.ts   # ← NEW: recognizer unit tests (injected fake timers)
├── test/ui-tripwire.test.ts     # ← EDIT: FakeTimeouts + makeTypedRig + typed legs
├── test/ui-mappings.test.ts     # ← EDIT: commands populated / skipped / command-only
├── package.json                 # ← EDIT: add test/command-stage.test.ts to "test"
└── README.md                    # ← EDIT (Mode A)
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — THE DRAFT IS THE TARGET. Never delegate a staged key to super.handleInput, never
#   insert/setText, never submit, never re-pin, never fake a revision. The typed token lives ONLY
#   in the recognizer's buffer and the border render. Pi's own submit path would clear the draft.

# CRITICAL #2 — FAIL SHUT EVERYWHERE. Anything not EXACTLY (live + empty prompt + "/" prefix …)
#   is today's path. Replay mirrors "no staging existed": each held chunk goes through the SAME
#   S2-aware unstaged routing (a replayed registered chord is NOT exempt from observation — do not
#   route replay through the candidate window's skip; routeUnstaged handles it exactly as S2 does
#   for a fresh key). Only the stage's own hold/confirm consume keys.

# CRITICAL #3 — TIMER RULES (static tripwire ui-tripwire.test.ts:126-145): a file under src/ui/
#   must not contain the token `setTimeout` nor the substrings insertTextAtCursor / setText( /
#   setCursor( / getLines( / getCursor( — the regex runs on RAW SOURCE (comments and strings
#   count!). So: the recognizer takes {setTimer, clearTimer} in deps; editor.ts (package root)
#   supplies the globals by default via the public `stageTimers` field; tests inject FakeTimeouts.
#   The timer NEVER confirms; it only triggers replay (or drop when the mount is gone); it is
#   cleared on every resolution and guarded by a generation counter against stale fires.

# CRITICAL #4 — ENTER IS NOT NEWLINE. Confirm on matchesKey(data,"enter") && data !== "\n".
#   Bare "\n", "\x1b\r", "\x1b[13;2~" are deviations. Editor.ts may import matchesKey from
#   @earendil-works/pi-tui (index.ts:19 already does). The keyboard rig's fakeKeybindings is a
#   Proxy returning undefined for every query — never depend on voiceKeybindings.matches for Enter.

# CRITICAL #5 — PER-KEY, BUT DEFENSIVE. Real Pi delivers one key per handleInput; tests may call
#   press("/voi"). A chunk is staged only if EVERY code point is printable (≥0x20, not 0x7F);
#   mixed chunks (text + ESC/CR) are whole-chunk deviations, never split by the recognizer.

# CRITICAL #6 — NEVER START. `/voice-start` is not an eligible token: idle → Pi's native command
#   (Start must stay native); live → ordinary input (loss). Aliases with action "start" are
#   excluded from the token set exactly like S2 excludes start keys.

# CRITICAL #7 — SCOPE OF SIBLINGS. S1 (telemetry removal) and S2 (shortcuts) edit index.ts and
#   editor.ts in the same wave: re-grep `new VoiceEditor(`, `editor.shortcutArbiter =`,
# `resetStateForTest`, `registerMappings(` before editing; keep each hunk minimal. Do NOT touch
#   guard.ts, native-client.ts, runtime.ts, lossMessage (S4), or any daemon code.

# GOTCHA #8 — RUNNER. `cd integrations/pi && timeout 180 node --test test/<files>`; package.json:8
#   enumerates test files (add the new one). Never run the PTY smoke (tests/pi_wrapper_smoke.py)
#   or anything against the live daemon socket. ui-tripwire isolates XDG_RUNTIME_DIR per process.

# GOTCHA #9 — RENDER. renderTopBorder uses visibleWidth (ANSI-aware); the staged hint is reserved
#   like the label (width + 1) and omitted when width < BORDER_MIN_WIDTH. Request a render after
#   every stage change via the TUI passed to the constructor (store it; call requestRender?.()).

# LIBRARY — Pi registerCommand names are case-sensitive exact matches; COMMAND_RE bounds aliases
#   to [a-z][a-z0-9-]{0,31}; staged matching is case-sensitive; max buffer 33 chars.
```

## Implementation Blueprint

### Data models and structure

```ts
// src/ui/command_stage.ts — pure, stdlib-only (NO setTimeout token, NO editor method names)
export type StageAction = "stop" | "cancel";
export interface CommandToken { action: StageAction; name: string }   // name WITHOUT "/", e.g. "voice-stop"
export type TargetState = "live" | "inactive" | "gone";              // gone ⇒ never replay
export interface StageTimers { setTimer(fn: () => void, ms: number): unknown; clearTimer(id: unknown): void }
export interface StageDeps {
  tokens(): readonly CommandToken[];
  state(): TargetState;                                   // evaluated at call time by the editor
  timers(): StageTimers;                                  // read at use time (tests swap it)
  idleTimeoutMs: number;                                  // editor passes STAGE_IDLE_TIMEOUT_MS = 2000
  maxBufferLength?: number;                               // default 33
  isEnter(data: string): boolean;                         // editor: matchesKey(data,"enter") && data !== "\n"
  onTimeout(held: string[]): void;                        // fired ONLY when state() !== "gone"; stage already cleared
  onChange(): void;                                       // stage visibility changed → editor requests render
}
export type FeedResult =
  | { kind: "pass" }                                       // not ours — route the key normally
  | { kind: "held" }                                       // consumed into the stage
  | { kind: "confirmed"; action: StageAction }             // consumed; editor runs onVoiceAction(action,"typed")
  | { kind: "replay"; held: string[] }                     // held chunks + triggering chunk last (timeout: no trigger)
  | { kind: "dropped" };                                   // mount gone: nothing replayed
export interface CommandStage {
  feed(data: string, ctx: { promptEmpty: boolean }): FeedResult;  // promptEmpty consulted ONLY when arming
  active(): boolean;
  display(): string | undefined;                           // e.g. "/voice-st▏" while active
  setTokens(tokens: readonly CommandToken[]): void;        // stop/cancel only; start entries ignored
  reset(): FeedResult;                                     // drop + clear timer (tests/unmount)
}
export function createCommandStage(deps: StageDeps): CommandStage;
export const STAGE_IDLE_TIMEOUT_MS = 2000;                 // lives in editor.ts (see Critical #3) or here as a plain number

// mappings.ts — additive
export interface MappingRegistration {
  registered: { shortcuts: number; commands: number };
  skipped: Array<{ name: string; reason: string }>;
  keys: Array<{ action: MappingAction; key: string }>;
  commands: Array<{ action: MappingAction; name: string }>;   // parsed + REGISTERED command names only
}

// editor.ts — additive public surface
readonly commandStage: CommandStage;                       // built in the ctor with injected deps
stageTimers: StageTimers = { setTimer: (fn, ms) => setTimeout(fn, ms), clearTimer: (id) => clearTimeout(id as any) };
voiceTarget: (() => TargetState) | null = null;            // assigned by index.ts at mount
// onVoiceAction: ((action: VoiceAction, source: "pointer" | "typed") => void) | null
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: PREFLIGHT
  - RUN: cd integrations/pi; grep -n 'new VoiceEditor(\|editor.shortcutArbiter =\|resetStateForTest\|
         registerMappings(\|override handleInput\|renderTopBorder' index.ts editor.ts
         timeout 240 node --test test/ui-tripwire.test.ts test/ui-mappings.test.ts | tail -3
         timeout 120 npm run typecheck | tail -3
  - EXPECT: anchors as in research §1 (S1/S2 may have shifted index.ts); suites green before edits.

Task 2: CREATE src/ui/command_stage.ts + test/command-stage.test.ts (TDD; Critical #3/#5)
  - IMPLEMENT per the blueprint: closure state { tokens, held: string[], gen, timerId }.
    feed(): active? → classify: isEnter → exact token? (state()==="live" ? confirmed : inactive→replay /
    gone→dropped) : strict prefix → replay; printable+prefix+length ok → held (restart timer); else → replay.
    Not active? → promptEmpty && state()==="live" && printable && startsWith("/") && isPrefix → held (arm +
    timer); else pass. Timer callback: gen check → state()==="gone" ? dropped(+onChange) : clear + onTimeout(held).
  - TESTS (node:test + assert; injected fake timers {set/clear/fire/activeCount}): built-in tokens only until
    setTokens; start entries ignored; arm needs live+empty+prefix; hold chain "/","voice-st"; exact + "\r" →
    confirmed; "\x1bOM" → confirmed; "\n" → replay (never confirm); strict prefix + Enter → replay in order;
    "/h" → pass (not armed); non-printable chunk ("\x1b[D", "\x7f", "\x1b[200~x\x1b[201~", "a\r") → replay;
    length cap 33; idle timer fires → replay(held) via onTimeout; timer cleared after confirm/replay;
    stale fire after reset → no-op; state "gone" at timer → dropped, onTimeout NOT called; onChange called
    on every visibility change; setTokens while active → reset (replay current held).
  - ADD test/command-stage.test.ts to package.json "test".

Task 3: MODIFY src/ui/mappings.ts (+ test/ui-mappings.test.ts)
  - ADD `commands` to MappingRegistration; push {action: mapping.action, name: mapping.command} ONLY in the
    registered-command branch. TESTS: populated for a valid command; absent for skipped; [] for shortcut-only.

Task 4: MODIFY editor.ts (Critical #1/#2/#4/#5/#9)
  - ADD imports: matchesKey (pi-tui), createCommandStage/types. ADD fields per the blueprint; build the stage
    in the ctor: createCommandStage({ tokens: () => this.commandTokens (a small mutable array owned by the
    editor, set via commandStage.setTokens), state: () => this.voiceTarget?.() ?? "inactive", timers: () =>
    this.stageTimers, idleTimeoutMs: STAGE_IDLE_TIMEOUT_MS, isEnter: (d) => matchesKey(d,"enter") && d !== "\n",
    onTimeout: (held) => this.replay(held), onChange: () => this.requestRender() }).
  - EXTRACT S2's body into `private routeUnstaged(data, candidate)` (behavior-identical; no keyStrokeCount).
  - NEW handleInput: keyStrokeCount++ → if (commandStage.active()) applyStage(feed(data,{promptEmpty:true}))
    → else candidate = isCandidate(data); if (candidate===null && couldArm(data)) { r = feed(data,
    {promptEmpty: promptIsEmpty()}); if (r.kind!=="pass") applyStage(r) } → routeUnstaged(data, candidate).
  - promptIsEmpty(): getText()==="" && cursor (0,0) && eligibility().ok && !isShowingAutocomplete?.() &&
    hasSelection?.()!==true.   couldArm(data): data.length>0 && data[0]==="/" (cheap pre-filter).
  - applyStage(r): held → nothing more (render requested by onChange); confirmed →
    this.onVoiceAction?.(action, "typed"); replay(held) → for (d of held) routeUnstaged(d, isCandidate(d));
    dropped → nothing.   requestRender(): (this.voiceTui as {requestRender?: () => void}).requestRender?.().
  - renderTopBorder: const staged = this.commandStage.display(); reserve = label + staged widths (+1 each);
    append " " + label then " " + staged when fill > 0.
  - WIDEN onVoiceAction's source type to "pointer" | "typed"; update the handleInput doc comment (cite BUG-005,
    the staging contract, the replay rule).

Task 5: MODIFY index.ts (Critical #7)
  - IMPORT BUILTIN_COMMANDS type-safe; module-level `const BUILTIN_TOKENS: CommandToken[] = [
    {action:"stop",name:"voice-stop"},{action:"cancel",name:"voice-cancel"}]` and
    `let commandTokens = [...BUILTIN_TOKENS]`.
  - In createVoiceTypingExtension after registerMappings: commandTokens = [...BUILTIN_TOKENS,
    ...res.commands.filter(c => c.action !== "start")].   resetStateForTest: commandTokens = [...BUILTIN_TOKENS].
  - In mountEditor next to editor.shortcutArbiter (line ~120):
    editor.voiceTarget = () => state.mounted !== editor ? "gone" : (currentTargetGuard()?.live === true ? "live" : "inactive");
    editor.commandStage.setTokens(commandTokens);   (import currentTargetGuard from ./session.ts if not imported)

Task 6: DOCS (Mode A)
  - session.ts:315-326 descriptions → mention "typed /voice-stop works from an EMPTY prompt while a
    session is live; with text in the draft use [stop] or a shortcut" (same for cancel; start unchanged).
  - README "Mounted wrapper API": new "### Typed slash commands (empty prompt, live session) (P1.M3.T3.S3;
    BUG-005)" after S2's shortcuts subsection (:52): what is staged, Enter confirms, 2 s idle replay,
    everything else = today's loss; aliases via mappings.command.
  - README "Target pinning, context opt-out and target-loss triggers" (:280): key-guard paragraph — typed
    "/" in a genuinely empty prompt during a live session opens staging (never touches the draft); with a
    nonempty draft use [stop]/[cancel] or a registered shortcut (draft-safe).

Task 7: VALIDATE (loop below) + scope guard; then hand the summary to P1.M3.T4.S1 (README sync).
```

### Implementation Patterns & Key Details

```ts
// editor.ts — routing (S2's path is preserved verbatim inside routeUnstaged)
override handleInput(data: string): void {
  this.keyStrokeCount++;                                   // counted ONCE per received key
  if (this.commandStage.active()) { this.applyStage(this.commandStage.feed(data, { promptEmpty: true })); return; }
  const candidate = this.shortcutArbiter?.isCandidate(data) ?? null;
  if (candidate === null && data.startsWith("/")) {        // cheap pre-filter; couldArm
    const r = this.commandStage.feed(data, { promptEmpty: this.promptIsEmpty() });
    if (r.kind !== "pass") { this.applyStage(r); return; } // armed (held) — the key never reaches the draft
  }
  this.routeUnstaged(data, candidate);                     // S2: candidate window | legacy observe→delegate→settle
}
private replay(held: string[]): void {                     // SAME mount, SAME path as if no staging existed
  for (const d of held) this.routeUnstaged(d, this.shortcutArbiter?.isCandidate(d) ?? null);
}
private applyStage(r: FeedResult): void {
  if (r.kind === "confirmed") this.onVoiceAction?.(r.action, "typed");   // index.ts → runVoiceAction (NOT a submit)
  else if (r.kind === "replay") this.replay(r.held);
  // held: visible via renderTopBorder; dropped: nothing (the mount is gone)
}

// command_stage.ts — classification (pure)
const printable = (s: string) => [...s].every((ch) => { const c = ch.codePointAt(0)!; return c >= 0x20 && c !== 0x7f; });
const isPrefix = (buf: string) => tokens.some((t) => ("/" + t.name).startsWith(buf));   // case-sensitive
```

### Integration Points

```yaml
PI EXTENSION API:
  - uses: "pi.registerCommand via registerMappings (aliases) and wireVoiceActions (built-ins); no new host
           hook; no onTerminalInput (the stage lives in the mounted editor, so mount identity is inherent)."
CONFIG:
  - none: "no env var, no daemon setting, no new config key; built-in typed route is on by default."
EXPORTS:
  - add: "mappings.ts MappingRegistration.commands (additive); command_stage.ts createCommandStage + types"
  - change: "editor.ts onVoiceAction source union 'pointer' | 'typed' (index.ts passes it to runVoiceAction)"
NEXT ITEM (P1.M3.T4.S1): "summarize the typed route in the root README sync; P1.M3.T3.S4 owns lossMessage."
```

## Validation Loop

### Level 1: Syntax & types

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 120 npm run typecheck 2>&1 | tail -5        # tsc --noEmit -p . — Expected: no output/exit 0
```

### Level 2: Unit suites

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 240 node --test test/command-stage.test.ts test/ui-mappings.test.ts 2>&1 | tail -8
# Expected: pass (recognizer lifecycle; commands populated/skipped/shortcut-only).
```

### Level 3: Mounted-editor + private peer (real per-keystroke flow)

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 300 node --test test/ui-tripwire.test.ts test/shortcut-confirm.test.ts test/guard.test.ts test/wrapper.test.ts 2>&1 | tail -8
# Expected: pass — includes the NEW makeTypedRig legs:
#   typed /voice-stop ⏎ → guard live, revision unchanged by keys, guardFactoryCalls 1, finishing, stop frame,
#     final seq 1 → editor.getText() includes it → "cmd":"applied" "seq":1, no "lost", ended(stopped), 0 warnings
#   typed /voice-cancel ⏎ → ended(cancelled), text "", no "applied", cancel frame
#   alias /vs ⏎ (createVoiceTypingExtension(pi,{mappings:[{action:"stop",command:"vs"}]})) → stop path
#   /help ⏎ → at "h": revocationReason "user_input", "lost" frame, draft contains "/help", no stop frame
#   /voice-s ⏎ (strict prefix) → replay → user_input loss; /voice-s + fake timeout fire → same, timers 0
#   "\x1b[D" or "\x1b[200~x\x1b[201~" during /voice → replay → user_input loss
#   draft "hello" before Start → "/" is NOT staged → user_input loss (draft "hello/")
#   session_shutdown (unmount) during /voice + timer fire → draft stays "", no action, no stop frame
#   /voice-start never staged: idle → legacy path; live → "a" replays → user_input loss
#   keyStrokeCount increased by exactly the number of pressed keys (no recount on replay)
timeout 300 node --test test/client.test.ts test/smoke.test.ts test/protocol.test.ts 2>&1 | tail -5
# Expected: pass (no client/protocol change; Stop-drain contract intact).
```

### Level 4: Scope guard + static tripwires

```bash
cd /home/dustin/projects/voice-typing && git status --porcelain
# Expected ONLY (beyond S1/S2's in-flight files): integrations/pi/{editor.ts, index.ts, session.ts,
#   src/ui/mappings.ts, src/ui/command_stage.ts, test/command-stage.test.ts, test/ui-tripwire.test.ts,
#   test/ui-mappings.test.ts, package.json, README.md}
git diff --stat -- integrations/pi/src/guard.ts integrations/pi/native-client.ts | wc -l      # → 0
grep -n 'setTimeout\|getCursor(\|getLines(\|setText(\|setCursor(\|insertTextAtCursor' integrations/pi/src/ui/command_stage.ts   # → no matches
timeout 300 node --test test/ui-tripwire.test.ts test/wrapper.test.ts 2>&1 | grep -c '^ok'    # static tripwires green
```

## Final Validation Checklist

### Technical Validation

- [ ] L1–L4 green; `git status --porcelain` shows only the listed files (plus S1/S2's).
- [ ] S2's candidate path is behavior-identical after extraction into `routeUnstaged`
      (test/shortcut-confirm + the S2 tripwire legs unchanged and green).
- [ ] `src/ui/command_stage.ts` contains no `setTimeout` token and no editor method names;
      the only real timer call site is editor.ts's default `stageTimers`.

### Feature Validation

- [ ] Typed `/voice-stop` ⏎ → drain final applied + ACKed on the same client; no `lost`; no re-pin;
      draft revision unchanged by the typed keys.
- [ ] Typed `/voice-cancel` ⏎ → no edit, no ACK, `ended(cancelled)`.
- [ ] Alias command staged and routed; `/voice-start` never staged.
- [ ] Unrelated command / strict prefix / timeout / paste / movement / nonempty draft → `user_input`
      loss with the replayed text in the draft — identical to today.
- [ ] Unmount during staging → dropped, never replayed into a replacement.
- [ ] Default extension: exactly the two built-in tokens.

### Code Quality Validation

- [ ] No edit to guard.ts/native-client.ts/runtime.ts/lossMessage; session.ts changed only in descriptions.
- [ ] `registerMappings` remains the only alias registration path; `commands` is additive.
- [ ] Timer lifecycle: cleared on every resolution; stale fire is a no-op; the timer never confirms.

### Documentation & Deployment

- [ ] README + session.ts descriptions reflect the empty-prompt typed route and draft-safe alternatives.
- [ ] Exported API comments (stage, `commands`, `"typed"` source) updated (Mode A).

## Anti-Patterns to Avoid

- ❌ Don't exempt `/` in `TargetGuard.observeInput`, don't wait for `onSubmit`, don't route the token
  through Pi's command dispatcher (submitValue clears the draft first — Critical #1).
- ❌ Don't call `super.handleInput`/`insertTextAtCursor`/`setText` for staged keys; don't re-pin or fake a
  revision; don't suppress `onInputSettled`/change/submit observers (Critical #1/#2).
- ❌ Don't stage from a nonempty draft, when not live, on a replaced mount, or for `/voice-start` (#6).
- ❌ Don't treat `\n` as Enter, don't split mixed chunks, don't stage multi-key or ESC-led data (#4/#5).
- ❌ Don't let the timer confirm anything; don't leave a timer armed after resolution; don't put
  `setTimeout` or editor method names under `src/ui/` (#3).
- ❌ Don't recount replayed keys in `keyStrokeCount`; don't replay into a different editor instance.
- ❌ Don't add config/env/daemon settings; don't run the PTY smoke or touch the live daemon socket.

---

**Confidence Score: 8/10.** The host facts (per-key delivery, Enter vs newline, submit clearing), the
landed S2 contract, every seam with anchors, the rig functions and the splice+ACK template are verified in
the working tree, and the design is the narrowest fail-closed change (stage only printable `/`-prefixes in a
live+empty prompt; everything else replays through today's path). −2: (a) the real-editor legs depend on
base-editor behavior under the rig's Proxy keybindings (replay inserting printable text, `requestRender`
presence) — both are probed by optional calls and the legs assert on draft text and frame logs rather than
render internals; (b) index.ts/editor.ts merge with S1/S2's concurrent edits (anchors will shift — grep).

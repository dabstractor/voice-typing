# PRP — P1.M3.T3.S2: Dispatch only confirmed Pi Stop/Cancel shortcuts ahead of ordinary-input loss (BUG-005)

## Goal

**Feature Goal**: Make a REGISTERED Pi Stop/Cancel shortcut reach the adapter's action
instead of self-revoking the session. `VoiceEditor.handleInput` (editor.ts:179-184) observes
every key BEFORE `super.handleInput`, and `TargetGuard.observeInput` (guard.ts:173-176) treats
any non-external key as `user_input` → `client.lost()` — so today the Stop/Cancel chord itself
kills the session before the handler runs. Fix: for a key that EXACTLY matches an
adapter-owned, opt-in Stop/Cancel shortcut, defer the key observation until after
`super.handleInput` returns and skip it ONLY IF the host's effective dispatcher synchronously
invoked THIS adapter's action (proof by confirmation, not by chord match). Anything else —
collision, built-in conflict, consumed-without-dispatch, unknown chord — keeps today's
ordinary-loss behavior (fail shut). No default mappings; slash commands are S3's.

**Deliverable** (1 new module, 4 modified files, 1 new test, docs):
1. NEW `integrations/pi/src/ui/shortcut_confirm.ts` — `ConfirmedShortcutArbiter` (pure state).
2. `integrations/pi/editor.ts` — public `shortcutArbiter` field + the candidate path in
   `handleInput` (legacy path byte-identical for non-candidates).
3. `integrations/pi/src/ui/mappings.ts` — additive `MappingRegistration.keys`.
4. `integrations/pi/index.ts` — `createVoiceTypingExtension(pi, options)` factory with EMPTY
   default; mount wires the arbiter; opt-in mappings register through `registerMappings` with
   the confirming `run` wrapper.
5. NEW `integrations/pi/test/shortcut-confirm.test.ts` + extensions to
   `test/ui-mappings.test.ts` and `test/ui-tripwire.test.ts` (fake effective host).
6. `integrations/pi/README.md` (Mode A): how to enable shortcuts, collision behavior,
   no-default policy.

**Success Definition**: `cd integrations/pi && timeout 180 node --test
test/shortcut-confirm.test.ts test/ui-mappings.test.ts test/guard.test.ts
test/ui-tripwire.test.ts test/wrapper.test.ts` → all pass; confirmed Stop → the P1.M3.T1.S1
drain final is applied + ACKed (same client, guard retained); confirmed Cancel → no edit, no
ACK; collision/consumed-without-dispatch → `user_input` loss exactly as today; default
extension registers ZERO shortcuts and the arbiter has ZERO keys; `git status --porcelain`
shows only the files above.

## User Persona

**Target User**: The Pi user who binds Stop/Cancel to a key (opt-in) and expects Stop to
drain-and-apply (PRD §4.8.1 "Stop drains, retaining the editor as sink") — today every
keyboard route ends the session as `target_lost` with a recovery warning.

**Use Case**: Dictating; press the registered Stop chord → the host dispatches our handler
synchronously → `runVoiceAction("stop")` → `finishing` → the in-flight final lands, is ACKed,
session ends normally. No `lost`, no recovery hint.

**User Journey**: write a 5-line wrapper extension calling `createVoiceTypingExtension(pi,
{mappings:[{action:"stop", shortcut:"ctrl+alt+s"}]})` → Start via `[start]` → speak → chord
→ Stop drains. If another extension owns that chord, Pi resolves the collision; our handler is
not called → the key is ordinary input → session is lost exactly as today (never a silent
no-op, never a double action).

**Pain Points Addressed**: BUG-005 — "every keyboard route to Stop self-revokes the session
before the Stop handler runs — only the mouse border control stops".

## Why

- PRD §4.8.1 D ("optional registerShortcut mappings") and §C ("Stop drains, retaining the
  editor as sink") are unmet for every keyboard route.
- Pi 1.7.0 dispatches extension shortcuts INSIDE `CustomEditor.handleInput` (public
  `onExtensionShortcut` checked first; the host handler invokes the registered callback
  synchronously before returning consumed) — so "observe before delegate" and "shortcuts work"
  are incompatible without a confirmation step. Configured keys are not proof of ownership:
  `ExtensionRunner.getShortcuts` skips restricted built-in conflicts and resolves extension
  collisions — hence PROOF OF DISPATCH, never a chord allowlist.
- Order: consumes P1.M3.T3.S1's cleaned mount (no telemetry observers in production) and
  P1.M3.T1.S1's Stop-drains contract (same client through the late final + ACK). Produces the
  "explicit registered action metadata + confirmed dispatch contract" P1.M3.T3.S3 consumes.

## What

- **Arbiter** (`src/ui/shortcut_confirm.ts`): `createShortcutArbiter()` →
  `{ setKeys(entries), isCandidate(data): "stop"|"cancel"|null, begin(action),
  markDispatched(action): boolean, resolve(): {action, confirmed}|null }`. Keys are
  host-normalized exact chords (reuse the same normalization the guard's external matcher
  uses — `voiceKeybindings.matches` when available, else `parseKeybind` from mappings.ts);
  Start keys are never candidates (Start happens with no live guard).
- **editor.ts**: `shortcutArbiter: ConfirmedShortcutArbiter | null = null` (the `onKeyObserved`
  field pattern, :92). `handleInput`:
  - `arbiter === null || !isCandidate(data)` → EXACTLY today's three steps.
  - candidate → `begin(action)`; `try { super.handleInput(data) } finally { const r =
    resolve(); if (!r?.confirmed) this.onKeyObserved?.(data) }` (an exception propagates
    AFTER the fail-shut observe); then `onInputSettled?.()` ALWAYS. Change/submit/settled
    observers untouched — a "shortcut" whose handler also edits still revokes via `edit`.
- **mappings.ts**: `MappingRegistration.keys: Array<{action: MappingAction; key: string}>` —
  the PARSED shortcut keys actually registered (skipped entries excluded; command-only → none).
- **index.ts**: `export interface VoiceTypingExtensionOptions { mappings?: Mapping[] }`;
  `export function createVoiceTypingExtension(pi, options = {})` = current body + (a) mount
  sets `editor.shortcutArbiter = arbiter` (fresh per extension instance; reset in
  `resetStateForTest`), (b) after `wireVoiceActions(pi)`: if `options.mappings?.length` →
  `registerMappings(pi, options.mappings, (a) => { arbiter.markDispatched(a); return
  runVoiceAction(a); })` then `arbiter.setKeys(res.keys.filter(k => k.action !== "start"))`.
  `export default (pi) => createVoiceTypingExtension(pi)` — EMPTY options: no
  `registerMappings` call, zero keys (no-default policy preserved; replace the :245-249
  comment with the new policy text).
- **guard.ts**: NO code change — `observeInput` IS the fail-shut path.
- **Tests**: `test/shortcut-confirm.test.ts` (arbiter unit: exact-match only, start excluded,
  markDispatched-without-begin false, resolve clears, stale begin overwritten);
  `test/ui-mappings.test.ts` (`keys` populated/skipped/command-only); `test/ui-tripwire.test.ts`
  fake effective host (`editor.onExtensionShortcut = (data) => …` — matching chord → call the
  registered callback synchronously → return true) driving: confirmed Stop → late final →
  verified ACK on the SAME client; confirmed Cancel → no edit/no ACK; consumed-without-callback
  → `user_input` loss; unconsumed → `user_input` loss; ordinary key/external chord unchanged;
  draft text/revision untouched, no re-pin; default extension → zero shortcuts registered,
  zero arbiter keys.
- **README** (Mode A): "Mounted wrapper API" — new "Shortcuts (opt-in, confirmed dispatch)"
  subsection; "Install" — the wrapper-extension recipe; "Target pinning … target-loss
  triggers" — key-guard paragraph updated (registered Stop/Cancel are not ordinary input once
  confirmed; collisions fall back to loss).

### Success Criteria

- [ ] Fake host dispatches the registered Stop chord → guard stays live, `finishing`, the
      drain final is spliced + ACKed (P1.M3.T1.S1 contract), no `lost`.
- [ ] Confirmed Cancel → guard released, indicator `ended(cancelled)`, zero splice, zero ACK.
- [ ] Consumed-without-dispatch and unconsumed chords → `revocationReason === "user_input"`,
      client `lost` — identical to today.
- [ ] Non-candidate key path unchanged (existing guard/wrapper/tripwire suites green).
- [ ] `createVoiceTypingExtension(pi)` registers no shortcuts; `arbiter.isCandidate` null for
      every tested chord; the default export's behavior equals today's.
- [ ] `registerMappings(...).keys` lists only parsed+registered shortcuts.
- [ ] No changes to guard.ts, session.ts, native-client.ts, runtime.ts, daemon code.

## All Needed Context

### Context Completeness Check

_Pass._ The research note pins: the exact three-line bug and both hook sites; the version-
pinned host dispatch facts (checked-first, synchronous callback, collision/built-in
resolution against us); the complete arbiter/handleInput/factory design with the fail-shut
rule; the test runner command and the three rig styles; the README anchors; and the S1/S3/S4
file boundaries.

### Documentation & References

```yaml
# MUST READ — this task's research: bug anatomy, host facts, locked design, rigs
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T3S2/research/shortcut_dispatch.md
  section: "ALL (§0–§3)."

# MUST READ — the prescribing notes
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/adapters.md
  section: "BUG-005 — Pi actions must not count as draft edits (the whole section; note the
            slash paragraph is S3's — do NOT implement it here)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/external.md
  section: "Pi 1.7.0 bullet: onExtensionShortcut ordering, getShortcuts collision rules,
            pi-tui matchesKey; upstream URLs at tag v1.7.0."
  critical: "The installed package is not resolvable from integrations/pi in this checkout;
             treat the pinned-commit evidence as the contract; use public surfaces only."

# MUST EDIT — the bug site
- file: integrations/pi/editor.ts
  why: ":92 public observer field pattern (copy for shortcutArbiter); :117 ctor (unchanged
        signature); :179-184 handleInput — add the candidate branch; doc comment :174-178."
  gotcha: "keyStrokeCount++ stays FIRST; non-candidate path must stay byte-identical; the
           settled observer ALWAYS runs; never call the action from the probe."

# MUST READ (no edit) — the fail-shut path
- file: integrations/pi/src/guard.ts
  why: ":173-176 observeInput (external chord vs user_input); :240-249 attach() chains
        onKeyObserved; :90-92 default external matcher via editor.voiceKeybindings.matches —
        reuse that normalization for candidate matching."
  gotcha: "Do NOT add an allowlist here. A confirmed key skips onKeyObserved entirely, which
           also skips prevKey observers — after S1 there are none in production."

# MUST EDIT — validated opt-in helper
- file: integrations/pi/src/ui/mappings.ts
  why: ":173-176 MappingHost; :188-191 MappingRegistration (add keys); :197-226
        registerMappings (record parsed mapping.shortcut per action when registered)."
  pattern: "parseMapping is the ONLY validator; never register an unparsed chord."

# MUST EDIT — production entry (S1 lands first; re-grep symbols)
- file: integrations/pi/index.ts
  why: ":104 mount (set editor.shortcutArbiter); :168 default export (becomes the empty-
        options factory call); :245-249 no-default comment (rewrite); :72 resetStateForTest
        (reset arbiter — ONE line; S1 also edits this function)."
  gotcha: "No env var, no daemon setting, no default mappings. Options reach users via a
           wrapper extension importing the NAMED factory."

# MUST READ (no edit) — the action path the confirmed key reaches
- file: integrations/pi/session.ts
  why: ":238-300 runVoiceAction (stop → c.stop()+finishing; cancel → c.cancel()+ended);
        :306-327 wireVoiceActions. The confirmed run wrapper calls runVoiceAction(action)
        AFTER markDispatched — never before (confirmation must precede the action)."

# MUST READ — contracts consumed
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T1S1/PRP.md
  why: "Stop-drains: same client applies + ACKs the drain final (test to reproduce in the
        tripwire)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T3S1/PRP.md
  why: "Cleaned mount (no telemetry observers; TargetGuard owns onKeyObserved/onTextChanged).
        S2's index.ts hunks must sit AFTER S1's; do not reintroduce any observer."
  critical: "wrapper.test.ts has a STATIC source guard on index.ts (comments stripped): keep
             index.ts free of node:fs, SocketPeerRuntime, MockRuntime, type:key/change."

# TEST RIGS
- file: integrations/pi/test/ui-tripwire.test.ts   # :338 makeRig — mounted-editor harness
- file: integrations/pi/test/ui-mappings.test.ts   # :118-154 registerMappings style
- file: integrations/pi/test/guard.test.ts         # :123 TargetGuard deps style
- file: integrations/pi/test/mock-editor.ts        # MockEditor double
```

### Current Codebase tree (excerpt)

```bash
integrations/pi/
├── index.ts                    # ← EDIT: factory + arbiter wiring + opt-in mappings
├── editor.ts                   # ← EDIT: shortcutArbiter field + candidate branch
├── session.ts                  # (no edit — runVoiceAction is the confirmed target)
├── src/guard.ts                # (no edit — fail-shut path)
├── src/ui/mappings.ts          # ← EDIT: MappingRegistration.keys
├── src/ui/shortcut_confirm.ts  # ← NEW: ConfirmedShortcutArbiter
├── test/shortcut-confirm.test.ts # ← NEW
├── test/ui-mappings.test.ts    # ← EDIT: keys assertions
├── test/ui-tripwire.test.ts    # ← EDIT: fake effective host + confirmed-dispatch legs
└── README.md                   # ← EDIT (Mode A)
```

### Desired Codebase tree with files to be added

`src/ui/shortcut_confirm.ts` — candidate registry + begin/markDispatched/resolve, pure,
stdlib-only, no Pi imports (unit-testable in isolation). `test/shortcut-confirm.test.ts`.

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — PROOF, NOT MATCH. The chord match only OPENS a candidate; the key observation
#   is skipped ONLY IF the registered handler ran synchronously inside super.handleInput
#   (markDispatched returned true). A chord that Pi gives to another extension, a restricted
#   built-in, or a handler that consumes without dispatching → unconfirmed → ordinary loss.

# CRITICAL #2 — FAIL SHUT ON EVERYTHING. resolve() returns null/unconfirmed → observeInput
#   runs exactly as today. Exceptions from super.handleInput: resolve + observe in finally,
#   rethrow. Never leave a candidate open across turns (JS is single-threaded; the window is
#   exactly the synchronous super.handleInput call).

# CRITICAL #3 — ONE ACTION, NO PROBE CALLS. The probe never calls runVoiceAction; the
#   registered handler does (via the confirming wrapper). markDispatched BEFORE the action so
#   a throwing action still counts as dispatched (no second invocation via observation).

# CRITICAL #4 — OBSERVERS STAY ARMED. onInputSettled, onTextChanged, onSubmitObserved are
#   untouched in the candidate branch; a "shortcut" that edits/submit still revokes ("edit",
#   "submit"). Delivery cannot run with an unresolved candidate (splice is UI-turn-scheduled;
#   the candidate resolves synchronously).

# CRITICAL #5 — SCOPE: stop|cancel ONLY. Start keys are never candidates (no guard is live
#   when idle; a Start chord during a session stays ordinary input → loss, fail shut). Slash
#   commands are S3's — do NOT exempt "/" or stage tokens. lossMessage is S4's.

# CRITICAL #6 — NO DEFAULT MAPPINGS. The default export must register nothing; only an
#   explicit options.mappings triggers registerMappings. Keep index.ts's static-guard
#   constraints (S1): no node:fs, no runtime doubles, no telemetry frames.

# CRITICAL #7 — FRESH ARBITER PER EXTENSION INSTANCE (a reload re-mounts); reset in
#   resetStateForTest with ONE line — S1 edits that function too; merge, don't replace.

# GOTCHA #8 — LINE ANCHORS: index.ts is being edited by S1 in parallel; grep
#   'export default\|new VoiceEditor(\|wireVoiceActions(pi)\|resetStateForTest' before editing.

# GOTCHA #9 — RUNNER: `cd integrations/pi && timeout 180 node --test test/<files>`
#   (package.json:8 uses node --test on .ts directly). Never run the PTY smoke or anything
#   against the live daemon socket; wrapper.test.ts forces an isolated XDG_RUNTIME_DIR.
```

## Implementation Blueprint

### Data models and structure

```ts
// src/ui/shortcut_confirm.ts
export type ConfirmedAction = "stop" | "cancel";
export interface ConfirmedKey { action: ConfirmedAction; key: string }   // key = host-normalized
export interface ShortcutArbiter {
  setKeys(entries: ConfirmedKey[]): void;
  isCandidate(data: string): ConfirmedAction | null;   // EXACT chord match, stop/cancel only
  begin(action: ConfirmedAction): void;                // opens the synchronous window
  markDispatched(action: ConfirmedAction): boolean;    // true only while THAT candidate is open
  resolve(): { action: ConfirmedAction; confirmed: boolean } | null;  // always clears
}
export function createShortcutArbiter(): ShortcutArbiter { /* closure state; no Pi imports */ }

// mappings.ts — additive:
export interface MappingRegistration {
  registered: { shortcuts: number; commands: number };
  skipped: Array<{ name: string; reason: string }>;
  keys: Array<{ action: MappingAction; key: string }>;   // parsed+registered shortcuts only
}
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: PREFLIGHT
  - RUN: cd integrations/pi; grep -n 'export default\|new VoiceEditor(\|wireVoiceActions(pi)\|
         resetStateForTest' index.ts; grep -n 'handleInput\|onKeyObserved' editor.ts
         timeout 180 node --test test/guard.test.ts test/ui-tripwire.test.ts test/ui-mappings.test.ts test/wrapper.test.ts | tail -3
  - EXPECT: anchors as in research §0 (S1 may have shifted index.ts); suites green.

Task 2: CREATE src/ui/shortcut_confirm.ts + test/shortcut-confirm.test.ts (TDD)
  - IMPLEMENT per the blueprint; normalize via a injected `matches(data, key): boolean`
    (default built from mappings.ts parseKeybind; the mount passes editor.voiceKeybindings.matches
    when present so candidate matching == the guard's external-chord normalization).
  - TESTS: exact match only ("ctrl+alt+s" ≠ "ctrl+alt+S" per normalizer); unknown → null;
    start keys rejected by setKeys; begin/markDispatched/resolve lifecycle; markDispatched
    without begin → false; resolve returns null when nothing open; second begin replaces first.

Task 3: MODIFY src/ui/mappings.ts (+ test/ui-mappings.test.ts)
  - ADD `keys` to MappingRegistration; push {action, key: mapping.shortcut} ONLY in the
    registered-shortcut branch. Tests: keys lists parsed keys; skipped absent; command-only → [].

Task 4: MODIFY editor.ts — the candidate branch (Critical #1–#4)
  - ADD public field `shortcutArbiter: ShortcutArbiter | null = null` near :92.
  - REPLACE handleInput body per "What"; update the :174-178 doc comment (confirmed-dispatch
    contract; cite BUG-005).
  - TESTS (test/ui-tripwire.test.ts): build the FAKE EFFECTIVE HOST — assign the PUBLIC
    `editor.onExtensionShortcut = (data) => …` — with variants: dispatch (call the registered
    callback synchronously, return true), consumed-no-callback (return true), unconsumed
    (return false), dispatch-then-edit. Register the callback via
    `createVoiceTypingExtension(fakePi, {mappings:[{action:"stop", shortcut:…},{action:"cancel",…}]})`
    capturing fakePi.registerShortcut handlers.
    LEGS: confirmed Stop → guard live, state finishing, drain final spliced + ACK (same client,
    P1.M3.T1.S1 rig); confirmed Cancel → ended(cancelled), 0 splice, 0 ACK; consumed-no-callback
    → revocationReason "user_input" + client lost; unconsumed → same; dispatch-then-edit →
    "edit"; ordinary key + external chord unchanged; draft text/revision untouched, no re-pin;
    default createVoiceTypingExtension(fakePi) → registerShortcut never called, every chord
    isCandidate null.

Task 5: MODIFY index.ts — factory + wiring (Critical #6, #7; Gotcha #8)
  - SPLIT: `export function createVoiceTypingExtension(pi, options: VoiceTypingExtensionOptions = {})`
    holds the body; `export default (pi) => createVoiceTypingExtension(pi)`.
  - MOUNT: `const arbiter = createShortcutArbiter(...)` per instance; `editor.shortcutArbiter = arbiter`.
  - AFTER wireVoiceActions(pi): if (options.mappings?.length) { const res = registerMappings(pi,
    options.mappings, (a) => { arbiter.markDispatched(a); return runVoiceAction(a); });
    arbiter.setKeys(res.keys.filter(k => k.action !== "start")); }
  - RESET: resetStateForTest clears the arbiter (one line, merged with S1's edit).
  - REWRITE the :245-249 comment: no-default policy + the opt-in factory + collision behavior.
  - KEEP the S1 static guard green (no new imports beyond mappings.ts/shortcut_confirm.ts).

Task 6: DOCS (Mode A) — integrations/pi/README.md
  - "Mounted wrapper API": add "Shortcuts (opt-in, confirmed dispatch)" — what counts as
    confirmed, what falls back to loss.
  - "Install": the wrapper-extension recipe (import createVoiceTypingExtension; pass mappings).
  - "Target pinning … triggers": key-guard paragraph — registered Stop/Cancel are exempt from
    ordinary-input loss ONLY when the host dispatches them; collisions/built-ins keep loss.

Task 7: VALIDATE (loop below) + scope guard.
```

### Implementation Patterns & Key Details

```ts
// editor.ts — the candidate branch (non-candidate path untouched)
override handleInput(data: string): void {
  this.keyStrokeCount++;
  const candidate = this.shortcutArbiter?.isCandidate(data) ?? null;
  if (candidate === null) {             // legacy: observe → delegate → settle
    this.onKeyObserved?.(data);
    super.handleInput(data);
    this.onInputSettled?.();
    return;
  }
  this.shortcutArbiter!.begin(candidate);  // opens the ONLY window; no action called here
  try {
    super.handleInput(data);              // Pi checks onExtensionShortcut FIRST (1.7.0)
  } finally {
    const r = this.shortcutArbiter!.resolve();   // always clears
    if (!r?.confirmed) this.onKeyObserved?.(data); // FAIL SHUT: ordinary loss (Critical #2)
  }
  this.onInputSettled?.();                // observers stay armed (Critical #4)
}

// index.ts — the confirming wrapper: confirmation precedes the action (Critical #3)
const confirmedRun = (a: MappingAction) => { arbiter.markDispatched(a); return runVoiceAction(a); };

// Fake effective host in tests (mirrors 1.7.0: checked first, synchronous, returns consumed):
editor.onExtensionShortcut = (data) => {
  const h = registered.get(data); if (!h) return false;
  if (variant === "consumed-no-callback") return true;   // collision: another extension won
  h(); return true;                                      // dispatch
};
```

### Integration Points

```yaml
PI EXTENSION API:
  - uses: "pi.registerShortcut / registerCommand via registerMappings (existing helper only); CustomEditor public onExtensionShortcut (host-installed; never assigned in production code)"
CONFIG:
  - none: "no env var, no daemon setting, no new config key"
EXPORTS:
  - add: "index.ts createVoiceTypingExtension (named), VoiceTypingExtensionOptions; default export unchanged in behavior"
  - add: "mappings.ts MappingRegistration.keys (additive)"
NEXT ITEM (S3): "consumes res.keys + the arbiter's confirmation semantics for typed Stop/Cancel commands"
```

## Validation Loop

### Level 1: Syntax & types

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 120 npx tsc --noEmit -p . 2>&1 | tail -5      # or the repo's typecheck script if present
```

### Level 2: Unit suites (the touched surfaces)

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 180 node --test test/shortcut-confirm.test.ts test/ui-mappings.test.ts | tail -3
# Expected: pass (arbiter lifecycle; keys populated/skipped/command-only).
```

### Level 3: Mounted-editor + guard integration (fake effective host)

```bash
timeout 240 node --test test/ui-tripwire.test.ts test/guard.test.ts test/wrapper.test.ts | tail -3
# Expected: pass — confirmed Stop drains+ACKs; Cancel no-edit; collision/consumed → user_input
# loss; ordinary/external unchanged; default extension registers nothing; S1's static source
# guard on index.ts still green.
timeout 300 node --test test/client.test.ts test/smoke.test.ts test/protocol.test.ts | tail -3
# Expected: pass (no client/protocol change; Stop-drain contract from P1.M3.T1.S1 intact).
```

### Level 4: Scope guard

```bash
cd /home/dustin/projects/voice-typing && git status --porcelain
# Expected ONLY: integrations/pi/{index.ts, editor.ts, src/ui/mappings.ts, README.md,
#   src/ui/shortcut_confirm.ts, test/shortcut-confirm.test.ts, test/ui-mappings.test.ts, test/ui-tripwire.test.ts}
git diff --stat -- integrations/pi/src/guard.ts integrations/pi/session.ts integrations/pi/native-client.ts | wc -l   # → 0
grep -n 'onExtensionShortcut' integrations/pi/*.ts integrations/pi/src/**/*.ts   # → only in tests (never assigned in production)
```

## Final Validation Checklist

### Technical Validation

- [ ] L1–L4 green; `git status --porcelain` shows only the listed files.
- [ ] Non-candidate path in `handleInput` is byte-identical to today (diff shows an early
      return + the candidate branch only).
- [ ] Production code never assigns `onExtensionShortcut`; the arbiter never imports Pi.

### Feature Validation

- [ ] Confirmed Stop → drain final applied + ACKed on the same client; no `lost`.
- [ ] Confirmed Cancel → no edit, no ACK, `ended(cancelled)`.
- [ ] Collision / consumed-without-dispatch / unconsumed / unknown chord → ordinary loss.
- [ ] Default export registers zero shortcuts; arbiter has zero keys.
- [ ] Draft text, revision, pin state untouched by a confirmed key; no re-pin.

### Code Quality Validation

- [ ] `registerMappings` remains the only registration path; no keybinding guessing.
- [ ] `keys` is additive; existing ui-mappings tests unchanged.
- [ ] No default mappings; no env/daemon config.

### Documentation & Deployment

- [ ] README: opt-in recipe, confirmed-dispatch semantics, collision fallback, no-default policy.
- [ ] Exported API comments (factory, arbiter, `keys`) updated (Mode A).

## Anti-Patterns to Avoid

- ❌ Don't add a key allowlist to `TargetGuard.observeInput` or exempt keys by chord match
      alone (Critical #1 — collision/built-in resolution runs against us).
- ❌ Don't call `runVoiceAction` from the probe or skip `onKeyObserved` before `resolve()`
      (Critical #2/#3).
- ❌ Don't disable `onInputSettled`/change/submit observers in the candidate branch (#4).
- ❌ Don't include Start keys or slash commands; don't touch `lossMessage` (#5; S3/S4).
- ❌ Don't register default mappings or add env/daemon config (#6).
- ❌ Don't assign `onExtensionShortcut` in production code — it is the host's seam.
- ❌ Don't run anything against the live daemon socket; use the isolated rigs (Gotcha #9).

---

**Confidence Score: 8/10.** The bug anatomy, both hook sites, the opt-in helper, and the rigs
are verified in-repo, and the design is deliberately the narrowest fail-shut change (proof of
synchronous dispatch, everything else unchanged). −2: the Pi 1.7.0 dispatch ordering rests on
the plan's version-pinned upstream evidence rather than this checkout's installed source (not
resolvable here), so the implementer must build the fake host strictly to that contract and
must not touch the host seam; and `index.ts` merges with S1's in-flight edits (anchors will
shift — grep symbols).

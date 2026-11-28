# PRP — P1.M2.T1.S3: Pin the live Pi target and revoke before mutation

## Goal

**Feature Goal**: Give the mounted wrapper (S1 `src/wrapper.ts`) a **sticky target checkpoint/guard** and a **live-buffer seed**, wired to the `NativeSessionClient` (S2). At explicit Start, snapshot the **actual editor identity, edit revision, caret and supported mode** in one synchronous turn and derive the context seed — the newest ≤ 4 KiB pre-caret UTF-8 suffix across lines, or `""` with `send_context=false`. **Revoke before any mutation or delegation**: user input, external edit (incl. edit-and-return), caret move, paste marker, submit, a **remapped `app.editor.external` action**, editor replacement, or `session_shutdown` mark the checkpoint invalid **first** (`client.lost()`), then the user's input is forwarded byte-unchanged. Ambiguous paste-marker/selection conditions and unsupported modes **refuse Start visibly** (no seed, no socket write). The own-mutation path (S4's splice) stays distinct from external edits so S4's verified edit can advance the checkpoint exactly once.

**Deliverable** (new TS modules + tests + Mode A docs; additive to S1/S2 files):
1. `integrations/pi/src/target.ts` — `TargetCheckpoint`, `PinResult`, `RevocationReason`, `pinTarget(mount, editor, opts)`, `readContextSeed(editor, caret, opts)`, `isCheckpointLive(editor, cp)`, pure `eligibilityOf(facts)`.
2. `integrations/pi/src/guard.ts` — `TargetGuard`: `pin()`, `revoke(reason)`, `assertLive()`, `beginOwnMutation()/endOwnMutation()`; feeds S1's `MountDeps.observe.{onChange,onInput}` seam; revokes via `client.lost()` **before** the base sees input; sticky per session id.
3. `integrations/pi/session.ts` — **replace** S2's placeholder `getContext()` provider with the guard-gated Start (`pinTarget` → refuse visibly on `{ok:false}`, else `client.start({context})`); route `onEnded`/`onLoss` → `revoke("client_lost")`; `session_shutdown` → `revoke("shutdown")`. Minimal edit; S1 mount logic untouched.
4. `integrations/pi/test/target.test.ts` + `integrations/pi/test/guard.test.ts` — mocked mounted editor, mocked keybinding matcher/`handleInput` chain, mock socket client; proves **remap revokes before external invocation**.
5. `integrations/pi/README.md` — Mode A: "Target eligibility, context opt-out and target-loss triggers"; checkpoint-contract docstrings on every new export.

**Success Definition**:
- (a) Start on an eligible nonempty draft pins `{identity, revision, caret, mode}` and seeds the ≤ 4 KiB pre-caret suffix; `send_context:false` seeds `""` and still pins; whitespace-only ⇒ `""` (daemon reports `context_seeded:false`).
- (b) Every trigger — user key, edit-and-return (text+caret equal afterwards), caret move, paste marker, submit, **remapped external action**, replacement, `session_shutdown` — revokes (`client.lost()`) **before** delegation/mutation, is sticky, and forwards user input byte-unchanged.
- (c) Refusals: paste-marker ambiguity, selection present, unsupported mode, missing `getLines`/`getCursor`, S1 `valid()===false` ⇒ Start refused with ONE concise visible reason; `client.start` **never called**.
- (d) Own mutation (flag set) does not revoke; external edits always do.
- (e) `timeout 180 npm test` green; `tsc --noEmit` clean; Node built-ins only; no desktop/PTY in unit tests; only `integrations/pi/**` changes.

## User Persona

**Target User**: the Pi operator using opt-in contextual dictation; downstream S4 (splice+ack) and S5 (actions/install).
**Use Case**: Start in a prompt with existing text → the newest words before the caret seed the decoder; the instant the user edits/moves/submits/opens the external editor, delivery stops fail-closed before anything lands in the wrong place.
**Pain Points Addressed**: stale-editor offers; seeds leaking selection/history/future text; an external-editor chord silently keeping delivery alive.

## Why

- **Architecture mandate** (editor_apis.md): sticky invalidation on replacement/lifecycle; intercept before delegation/matcher action; fail-closed on submit/edits/paste/caret/replacement/`session_shutdown` even when buffer+caret equal the start; "don't repeatedly resnapshot eligibility to let an invalidation disappear."
- **PRD §4.8.1 A/C**: bounded pre-caret seed, no selection/after-caret/history reads, no mutation to gather, `send_context` opt-out, ineligible targets refuse Start visibly, never fall back to global delivery; "revoke before the action runs, not on return from the external process."
- **S1 exposes the seam and S2 only the hooks**: `MountDeps.observe.{onChange,onInput}` is labelled "seam for S3"; S2 provides `onOffer`, `lost()`, and an injectable `getContext()` returning `""`. S4 needs a verified-live checkpoint to splice against — this item is the bridge.

## What

### Checkpoint contract (normative)

```ts
export interface TargetCheckpoint { sessionId: string; editor: object /* reference identity */;
  revision: number; caret: { line: number; col: number }; mode: string; sendContext: boolean; pinnedAt: number }
export type RevocationReason = "user_input" | "edit" | "edit_and_return" | "caret_move" | "paste" | "submit" |
  "selection" | "external_action" | "replaced" | "mode_change" | "shutdown" | "client_lost";
export type RefusalReason = "paste_marker" | "selection_present" | "unsupported_mode" | "unsupported_editor" |
  "not_mounted" | "unsupported";
export type PinResult = { ok: true; checkpoint: TargetCheckpoint; context: string } | { ok: false; reason: RefusalReason };
```
- `pinTarget` reads identity (`mount.checkMounted()` and the `instance()` reference), revision (the wrapper's change counter, incremented by every `onChange`), caret, mode in **one** synchronous call; `getLines`/`getCursor` absent or non-functions ⇒ `unsupported_editor` (fail closed, never guess). Seed from `getLines()` joined with `"\n"` + caret line `[0,col)` — never `getExpandedText()`; tail-truncated to `MAX_CONTEXT_BYTES` via `protocol.ts` `truncateUtf8`.
- `TargetGuard.revoke(reason)`: idempotent; sets `revoked`; calls `client.lost()` synchronously **before** returning; clears the seed/offer context; never un-revokes (a new Start builds a new guard).
- `observe.onInput(data)`: live + not own-mutation ⇒ if the keybinding matcher identifies `app.editor.external` (**including remaps**) revoke `"external_action"`, else `"user_input"` — THEN S1's wrapper calls `base.handleInput(data)` unchanged. `onChange` (not own-mutation) ⇒ `"edit"` (`"edit_and_return"` when text+caret equal the checkpoint's); `onSubmit` ⇒ `"submit"`; caret differs at any observation ⇒ `"caret_move"`.
- `onEnded`/`onLoss` from the client ⇒ `revoke("client_lost")`; `mount.valid()===false` ⇒ `revoke("replaced")`; `session_shutdown` ⇒ `revoke("shutdown")`.

### Success Criteria

- [ ] `target.ts`/`guard.ts` exist with the contract above; docstrings state eligibility, opt-out and loss triggers.
- [ ] `session.ts` Start path: refuse ⇒ visible reason, no socket write; accept ⇒ `client.start({context})`.
- [ ] Tests prove: pin+seed (4 KiB tail truncation on a code-point boundary, multiline, `send_context:false`), every revoke trigger incl. edit-and-return and remapped external action (order asserted: revoke → `client.lost()` → base `handleInput`), stickiness, own-mutation immunity, refusal matrix.
- [ ] `timeout 180 npm test` + `tsc --noEmit` green; only `integrations/pi/**` touched; S1's factory/mount composition byte-identical.

## All Needed Context

### Context Completeness Check

_Pass._ The architecture mandates, PRD §4.8.1 A/B/C rules, S1's revised seams (`observe` hook, accessor-property callbacks, `Mount.valid/checkMounted/instance`), S2's client surface, coordinate facts (UTF-16 cols; `getLines` not `getExpandedText`), the trigger→reason map, the remap test shape, and consumer handoffs are all pinned with file anchors.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/architecture/editor_apis.md
  why: "§ Pi — verbatim mandates: getLines/getCursor on the actual instance; getExpandedText is not an offset
        space; refuse paste-marker/revision/mode/selection ambiguity; sticky invalidation; app.editor.external is
        matcher-dispatched (remappable) and must be intercepted before delegation; fail-closed list incl.
        session_shutdown; one synchronous UI turn; revoke never compensates."
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S3/research/pi_target_pin.md
  why: "Distilled inputs (S1 wrapper seams, S2 client surface), coordinate facts, own-vs-external rule, remap-revoke
        test shape, conventions. §2 notes S1's EditorLike exposes getText() only — S3 widens it optionally."
- file: integrations/pi/src/wrapper.ts          # S1 — READ; hook ONLY via MountDeps.observe
  why: "MountDeps.observe?: { onChange?(text), onInput?(data) } is the 'seam for S3'; handleInput(d) calls
        observe.onInput(d) THEN baseHandleInput.call(base, d) byte-identical once (revoke-before-delegation is
        structural). onSubmit/onChange are accessor properties (app overwrites them post-factory). Mount {
        instance(), valid() sticky, checkMounted(), draft(): {bytes,nonEmpty} NEVER text, dispose() }."
  gotcha: "Do NOT alter the factory/mount composition; S1's EditorLike lacks getLines/getCursor — probe the
           instance optionally and refuse unsupported_editor when absent."
- file: integrations/pi/native-client.ts         # S2 — READ
  why: "client.lost() disables local delivery synchronously BEFORE its write (safe from a revocation).
        ClientCallbacks onOffer/onEnded/onLoss; EndReason includes target_lost."
- file: integrations/pi/session.ts              # S2 — EDIT (minimal)
  why: "Replace the injectable getContext() placeholder with the guard-gated Start; add onEnded/onLoss → revoke
        and session_shutdown → revoke('shutdown'). Keep wireVoiceActions(pi, client) signature."
- file: integrations/pi/protocol.ts             # S2 — READ
  why: "MAX_CONTEXT_BYTES=4096 and truncateUtf8 (code-point aligned) — reuse; do not re-implement."
- file: .pi/extensions/voice-editor.ts          # LAB-ONLY reference; never import
  why: ":140-151 getLines()/getCursor() → {line,col}; insertTextAtCursor usage (S4's primitive)."
- file: integrations/pi/README.md              # EDIT (Mode A): eligibility / context opt-out / loss triggers
- docfile: plan/009_ef3b49b0fc0d/prd_snapshot.md
  why: "§4.8.1 A (:442) seed rules verbatim; §4.8.1 C target validity + 'revoke before the action runs'; §4.8.1 B
        table (:459-460) applied/lost semantics."
  section: "4.8.1 A, B, C"
```

### Current Codebase tree (relevant slice)

```bash
integrations/pi/                 # S1 (Implementing) + S2 (Ready) land in parallel
├── index.ts  runtime.ts  editor.ts  package.json  tsconfig.json  test/
├── src/wrapper.ts               # S1: mountVoiceEditor + MountDeps.observe seam (S3's hook)
├── protocol.ts  net-transport.ts  native-client.ts  session.ts   # S2
└── README.md
.pi/extensions/voice-editor.ts   # LAB-ONLY (API shapes; never ship/import)
```

### Desired Codebase tree with files to be added and responsibility of file

```bash
integrations/pi/
├── src/target.ts        # NEW — TargetCheckpoint, pinTarget, readContextSeed, isCheckpointLive, eligibilityOf
├── src/guard.ts         # NEW — TargetGuard (pin/revoke/assertLive + own-mutation bracket; observe → client.lost())
├── session.ts           # EDIT — guard-gated Start + loss/shutdown → revoke (minimal)
├── test/target.test.ts  # NEW — pin/seed/truncation/opt-out/refusal matrix (mock editor)
├── test/guard.test.ts   # NEW — trigger matrix, remap-revoke-before-external, order + stickiness, own-mutation
└── README.md            # EDIT — eligibility, context opt-out, target-loss triggers (Mode A)
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — REVOKE FIRST, THEN DELEGATE. TargetGuard.revoke() (→ client.lost()) completes inside
#   observe.onInput BEFORE S1's wrapper calls base.handleInput. Order is asserted in tests, not assumed.
# CRITICAL #2 — REMAPS. app.editor.external is resolved by the app's keybindings matcher, not a fixed ctrl+g.
#   Consult the matcher (keybindings-aware) from onInput; a remapped chord still revokes as 'external_action'.
# CRITICAL #3 — ONE SYNCHRONOUS TURN. Snapshot identity+revision+caret+mode together; never resnapshot to
#   'heal' a revoke; only S4's own verified edit advances the checkpoint, once.
# CRITICAL #4 — OWN vs EXTERNAL. The own-mutation bracket is the ONLY exemption; every other onChange/onInput/
#   onSubmit revokes — including edit-and-return where text+caret end equal to the start.
# CRITICAL #5 — COORDINATES. getCursor().col is UTF-16 code units; build the suffix from getLines() joined with
#   "\n" (full lines before caret + caret line [0,col)). NEVER getExpandedText() for offsets.
# CRITICAL #6 — SEED HYGIENE. Only text BEFORE the caret; never selection, after-caret text, history, terminal
#   output; no editor mutation to gather it; ≤4096 UTF-8 bytes via truncateUtf8 on the TAIL. Never log the seed.
# CRITICAL #7 — REFUSE VISIBLY, NEVER FALL BACK. Ineligible ⇒ ONE concise reason and NO socket write; no global
#   delivery fallback; S1 valid()===false is sticky.
# CRITICAL #8 — STOCK RUNTIME. Node built-ins only; plain jiti-interpretable TS; tsc --noEmit clean; public Pi
#   imports only; no PTY/desktop/daemon in unit tests (S1 owns the env-gated smoke).
```

## Implementation Blueprint

### Data models and structure

See "Checkpoint contract". `editor` is compared by reference identity to `mount.instance()`; `revision` is the
wrapper's change counter (incremented on every `onChange`, including own mutations — S4 re-pins with the new value).

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: CREATE test/target.test.ts (RED) + src/target.ts.
  - Mock editor: getLines()/getCursor()/mode/selection/paste-marker flags; instance reference; change counter.
  - Cases: pin+seed basic; multiline suffix; >4 KiB tail truncation (code-point boundary, no split surrogate);
    send_context:false → "" + pinned; whitespace-only → "" ; selection present → refuse; paste marker → refuse;
    unsupported mode → refuse; missing getLines/getCursor → unsupported_editor; valid()===false → not_mounted;
    no start() call on any refusal.
Task 2: CREATE test/guard.test.ts (RED) + src/guard.ts.
  - Mock client (records call order); fake keybinding matcher identifying the external chord (default AND remapped).
  - Cases: user key → revoke('user_input') BEFORE base handleInput (order list); remapped external action →
    revoke('external_action') before the base runs; external onChange → revoke('edit'); edit-and-return → STILL
    revoke('edit_and_return'); caret move → revoke; paste marker → revoke; onSubmit → revoke('submit');
    own-mutation bracket → NO revoke; valid() flips false → revoke('replaced'); session_shutdown →
    revoke('shutdown'); client onLoss/onEnded → revoke('client_lost'); stickiness (no un-revoke; second Start
    re-pins); user input forwarded byte-identical after revoke.
Task 3: EDIT session.ts — guard-gated Start (pinTarget → refuse visibly OR client.start({context})); onEnded/
  onLoss → revoke; session_shutdown → revoke('shutdown'). Keep wireVoiceActions(pi, client); S1 wrapper/mount
  code untouched (consume MountDeps.observe from index.ts where the mount is created).
Task 4: EDIT README.md (Mode A) + docstrings on every new export (checkpoint contract, eligibility, opt-out, triggers).
Task 5: VALIDATE: timeout 180 npm test; npx tsc --noEmit; grep-pins (no getExpandedText offsets; no non-builtin
  imports); git status → only integrations/pi/**.
```

### Implementation Patterns & Key Details

```ts
// PATTERN — S1 wrapper already calls observe.onInput(d) BEFORE base.handleInput(d); S3 supplies the observer:
observe: { onInput: (d) => { if (guard.live && !guard.ownMutation)
                               guard.revoke(matcher.isExternal(d) ? "external_action" : "user_input"); },   // → client.lost() first
           onChange: (t) => { if (guard.live && !guard.ownMutation) guard.revoke(sameTextAndCaret(t) ? "edit_and_return" : "edit"); } }
// PATTERN — one-turn pin + seed (fail closed on missing primitives):
const inst = mount.instance(); if (!mount.checkMounted() || !inst) return { ok: false, reason: "not_mounted" };
if (typeof inst.getLines !== "function" || typeof inst.getCursor !== "function") return { ok: false, reason: "unsupported_editor" };
const caret = inst.getCursor(); const lines = inst.getLines();
const pre = [...lines.slice(0, caret.line), lines[caret.line].slice(0, caret.col)].join("\n");
const context = sendContext ? truncateUtf8(pre.trimStart() === "" ? "" : pre, MAX_CONTEXT_BYTES) : "";
```

### Integration Points

```yaml
DOWNSTREAM — P1.M2.T1.S4 (splice+ack): consumes TargetGuard.assertLive()/checkpoint for compare-and-splice; uses
  the own-mutation bracket and re-pins once after its verified edit (advance revision + caret).
DOWNSTREAM — P1.M2.T1.S5 (actions/install): routes Start/Stop/Cancel through this guard-gated path.
PARALLEL — S1 (src/wrapper.ts, index.ts) + S2 (native-client.ts, session.ts): additive; only session.ts edited
  (minimal) plus the observe hook supplied where index.ts creates the mount.
```

## Validation Loop

> Run from `integrations/pi/`. Node built-ins only; hermetic (mock editor/matcher/socket). Full timeouts (AGENTS.md).

### Level 1: Syntax & Style

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 120 npx tsc --noEmit                                   # Expected: clean
grep -n "getExpandedText" src/*.ts *.ts                        # Expected: no offset use (eligibility only or absent)
grep -nE "^import .* from \"(?!node:|@earendil-works|\./)" -P src/*.ts *.ts   # Expected: no other imports
```

### Level 2: Unit Tests

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 180 npm test -- test/target.test.ts      # pin/seed/truncation/opt-out/refusals
timeout 180 npm test -- test/guard.test.ts       # trigger matrix, remap-before-external, order, stickiness
timeout 180 npm test                             # full package (S1+S2 suites still green)
# Expected: all green. A failure in S1/S2 suites means an additive edit broke them — fix S3's code.
```

### Level 3: Contract smoke (mocked, no desktop)

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 60 node --test test/guard.test.ts 2>&1 | grep -E "revoke.*before|remap" | head -3   # order proofs present
```

### Level 4: Scope guard

```bash
cd /home/dustin/projects/voice-typing && git status --short
# Expected: ONLY integrations/pi/** (src/target.ts, src/guard.ts, session.ts, 2 tests, README.md). No voice_typing/,
# no .pi/, no fixture edits.
```

## Final Validation Checklist

### Technical Validation
- [ ] `tsc --noEmit` clean; `timeout 180 npm test` green (new + S1/S2 suites).
- [ ] Only `integrations/pi/**` changed; Node built-ins + public Pi imports only.

### Feature Validation
- [ ] Start pins identity/revision/caret/mode + bounded pre-caret seed; opt-out and unseeded paths preserved.
- [ ] Every loss trigger revokes BEFORE delegation/mutation, is sticky, forwards input unchanged (incl. remaps).
- [ ] Refusal matrix: paste marker / selection / unsupported mode / missing primitives / not-mounted ⇒ visible reason, no socket write.
- [ ] Own-mutation immunity; external edit-and-return still revokes.

### Code Quality Validation
- [ ] Docstrings (checkpoint contract, eligibility, opt-out, triggers) on all new exports; README section added.
- [ ] S1 mount/factory logic byte-identical; S2 client untouched; no fallback/retry/resnapshot paths; seed never logged.

## Anti-Patterns to Avoid

- ❌ Don't delegate first and revoke after — revoke (→ `client.lost()`) must precede the base `handleInput`/external action.
- ❌ Don't hardcode ctrl+g — consult the keybindings matcher so remaps still revoke.
- ❌ Don't resnapshot eligibility to un-revoke; don't compensate/rewrite on mismatch; don't un-revoke, ever.
- ❌ Don't exempt "text+caret equal afterwards" from revocation; only the own-mutation bracket is exempt.
- ❌ Don't read selection/after-caret/history/`getExpandedText()` for the seed; don't mutate to gather it; don't log it.
- ❌ Don't fall back to global delivery or silently start on an ineligible target; don't touch S1's mount composition.

## Confidence Score

**8/10** — mandates are quoted from editor_apis.md and PRD §4.8.1 A/B/C; S1's revised seams (`observe` hook,
accessor callbacks, `Mount` checks) and S2's client surface are pinned exactly; the trigger→reason map, ordering
proof and refusal matrix are test-pinned. The −2: S1/S2 land in parallel, so runtime names (change counter,
matcher access point, `EditorLike` widening) may differ slightly — the tasks say "use the seam S1 exposes" and
keep edits additive, but a small adaptation step at implementation time is likely.

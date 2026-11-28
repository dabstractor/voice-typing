# Research — pin the live Pi target and revoke before mutation (P1.M2.T1.S3)

## 1. Mandates (verbatim anchors)

- architecture/editor_apis.md § Pi: check `getLines()`/`getCursor()` on the actual instance; `getExpandedText()` is
  NOT an offset coordinate space (eligibility signal only); refuse ambiguous paste-marker/revision/mode/selection;
  sticky invalidation on replacement/lifecycle/unsupported factory keeps a stale editor from accepting offers;
  `InteractiveMode` registers `app.editor.external` (default ctrl+g) and `CustomEditor.handleInput` dispatches via
  the supplied matcher/action — intercept BEFORE delegation, forward user input unchanged incl. remaps after
  revocation; submit/terminal edits/paste/caret/component-dialog-session replacement/`session_shutdown` fail closed
  even when buffer+caret equal the start; compare-and-splice in ONE synchronous UI turn; never resnapshot to let an
  invalidation disappear; mismatch/uncertainty revokes, never compensates.
- PRD §4.8.1 A: at Start snapshot the insertion point; newest ≤4 KiB of text BEFORE it, across lines, truncated on a
  UTF-8 code-point boundary; never read selection/after-caret/history/terminal output; no mutation to gather;
  empty/whitespace-only ⇒ unseeded; `send_context=false` ⇒ empty seed, still pinned; ineligible ⇒ refuse Start
  visibly, never fall back to global delivery.
- PRD §4.8.1 C: pin editor instance + draft identity + insertion point + edit revision at Start; invalidate before
  delegating; local invalidation is sticky for the id and precedes `lost`/`cancel`/close; queued callbacks recheck
  it; only the adapter's own successful edit advances the checkpoint; revoke before the external action RUNS, not on
  return. §4.8.1 B: `applied` only after verifying the edit + new caret (S4).

## 2. Inputs (contracts assumed landed — verified against the CURRENT PRPs)

- S1 (`integrations/pi/src/wrapper.ts`, host-free `mountVoiceEditor(ctxLike, deps)`): `MountDeps.observe?:
  { onChange?(text), onInput?(data) }` is explicitly labelled "seam for S3". `handleInput(d)` calls
  `deps.observe?.onInput?.(d)` then `baseHandleInput.call(base, d)` byte-identical exactly once — S3's hook is
  consulted BEFORE delegation by construction. `onSubmit`/`onChange` are accessor properties (setter stores the
  app-assigned fn; getter returns a stable chain) because the app OVERWRITES them after the factory returns.
  `Mount { factory; instance(); valid() (sticky); checkMounted(); draft(): DraftFacts{bytes,nonEmpty} (NEVER text);
  dispose() }`. `ActionName = start|stop|cancel`; `AdapterState` inactive|idle|busy|unreachable.
  NOTE: S1's `EditorLike` exposes `getText()` only — S3 must widen it with the optional `getLines?()/getCursor?()`
  and verify them at pin time (absent ⇒ refuse `unsupported-editor`, fail closed).
- S2 (`integrations/pi/native-client.ts` + `session.ts`): `NativeSessionClient{start({context}),stop(),cancel(),
  lost(),ack(seq),close(),state,id}`; `ClientCallbacks{onListening({contextSeeded,contextReason?}),onOffer({seq,
  text}),onFinishing,onEnded({reason,recoverable}),onLoss(reason),onRejected,onWarn}`; `EndReason` includes
  `target_lost`. `cancel()`/`lost()` disable local delivery synchronously BEFORE the write. `wireVoiceActions(pi,
  client)` currently sources context from an injectable `getContext()` returning "" — S3 replaces that provider and
  adds the revoke wiring. `protocol.ts`: `MAX_CONTEXT_BYTES=4096`, `truncateUtf8` (code-point aligned).

## 3. Design facts

- Coordinates: `getCursor()` = `{line, col}` with col in UTF-16 code units (editor_apis + lab G3 row). Seed suffix =
  `getLines().slice(0,line).join("\n") + "\n" + lines[line].slice(0,col)` — never `getExpandedText()`. Tail-truncate
  to 4096 UTF-8 bytes with `truncateUtf8` (newest suffix).
- Own vs external: the wrapper's own synchronous `insertTextAtCursor` (S4) must be bracketed by an own-mutation
  flag the guard reads; every other `onChange`/`onInput`/`onSubmit` revokes — including edit-and-return.
- Remap proof: the app's keybindings tree resolves `app.editor.external`; the wrapper can't see the matcher
  directly, but it sees `onInput(data)` FIRST. Test shape: a fake base whose `handleInput` records the call and a
  fake keybinding matcher marking a non-default chord as external ⇒ assert order [revoke → client.lost() →
  base.handleInput] and no offer applies afterwards.
- Sticky: revoke is idempotent; no observation un-revokes; a new explicit Start builds a new guard. `Mount.valid()
  === false` or `checkMounted() === false` ⇒ `revoke("replaced")`; `session_shutdown` ⇒ `revoke("shutdown")`.

## 4. Conventions (S1/S2 PRPs)

Node built-ins only; plain jiti-interpretable TS; `tsc --noEmit` gate; `timeout 180 npm test` (node:test); fake
clock + mock socket/editor; no desktop/PTY/daemon in unit tests (S1 owns the env-gated two-binary PTY smoke).
Public Pi imports only; no `.pi/` lab imports.

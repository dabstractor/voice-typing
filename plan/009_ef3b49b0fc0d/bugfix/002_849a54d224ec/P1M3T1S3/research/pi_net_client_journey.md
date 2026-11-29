# Research — P1.M3.T1.S3: real Pi client + net transport vs the production daemon

Verified on HEAD 4f3eca2 (Node v24.22.0, `.venv`). All line numbers are from this checkout.

## 1. What loads standalone (spike, hermetic — import only, no socket)

`cd integrations/pi && node --input-type=module -e 'import("./session.ts")'` succeeds. Exports:
`currentTargetGuard, currentVoiceClient, endMessage, ensureVoiceClient, lossMessage, releaseVoiceClient,
runVoiceAction, setNotifySink, setSpliceRender, setTargetGuardFactory, setVoiceIoForTest, wireVoiceActions`.
`src/guard.ts` exports `TargetGuard, TargetLostError`; `test/mock-editor.ts` exports `MockEditor`
(`new MockEditor(["ab"],{line:0,col:1})`, `.typeText("x")` → `"axb"`, caret `{0,2}`).
The session import graph (`session.ts native-client.ts net-transport.ts runtime.ts protocol.ts src/guard.ts
src/target.ts src/splice.ts src/ui/session-state.ts src/ui/feedback.ts test/mock-editor.ts`) imports
**no** `@earendil-works/*` → the driver must NOT import `editor.ts`/`index.ts` (peer runtime deps).
Type-only imports (`import type { GuardEditor } from "../src/guard.ts"`) are erased — safe.
Node type stripping (default in 24) requires ERASABLE syntax only: no `enum`, `namespace`, parameter
properties, `import x =`; relative imports carry the `.ts` extension (repo convention).

## 2. The shipped seams (integrations/pi/session.ts)

| Seam | Line | Fact |
|---|---|---|
| `setNotifySink(fn)` | :47 | every visible notice goes here (fallback console otherwise) |
| `setTargetGuardFactory(fn\|null)` | :73 | EVERY Start builds a FRESH guard via the factory; null ⇒ Start refuses |
| `setSpliceRender(fn\|null)` | :84 | S4's `requestRender` |
| `setVoiceIoForTest(io)` | :94 | **LEAVE UNSET** — production = realClock + `connectNativeSocket` |
| `currentVoiceClient()` | :123 | the module client (`.id`, `.state`) |
| `ensureVoiceClient()` | :202 | resolves `xdgControlSocketPath()` (runtime.ts:22, `$XDG_RUNTIME_DIR/voice-typing/control.sock`); transport = `connectNativeSocket(path)` (node:net, net-transport.ts:30); connects lazily on first start |
| `releaseVoiceClient()` | :306 | revokes guard("shutdown"), `client.close()`, state idle |
| `runVoiceAction(action, source?, opts?)` | :319 | "start": dead client ⇒ fresh lifetime (new id); `guard.pin({sendContext})` → `c.start({context})`; "stop": `c.stop()`; "cancel": `c.cancel()`; returns `{notify, sent}` |
| `endMessage(end, id)` | :170 | exported pure (T4.S2 landed, commit 020366c) |

Callbacks (inside `ensureVoiceClient`, :222-300): `onListening` → notice `voice-typing: listening — context
seeded from the editor` when `contextSeeded`; `onOffer` → `applySplice(cp.editor, guard, offer, {requestRender,
warn, ack: seq => currentVoiceClient()?.ack(seq)})`; `onFinishing` → `voice-typing: finishing…`; `onEnded` →
`currentTargetGuard()?.revoke("client_lost")`, notice `endMessage(end, client.id)` at `endFeedbackLevel(reason)`
(feedback.ts:38-47: target_lost/disconnected/timeout/delivery_failed/load_failed/shutdown → "warning"; else "info");
`onLoss` → `lossMessage(...)` warning starting `voice-typing: dictation stopped (`.

End texts (T4.S2 PRP, verify at session.ts:182-185): `TARGET_LOST_END = "voice-typing: dictation ended
(target_lost) — the draft or caret changed, so dictation stopped here; start dictation again to continue."` then
`" Unconfirmed text: \`voicectl recover <id>\`."` only when `recoverable`; `{stopped,false}` →
`voice-typing: dictation ended (stopped).`; `{cancelled,false}` → `voice-typing: dictation ended (cancelled).`

## 3. The real client (native-client.ts) — real timers, no injection

`LEASE_S = 6` (protocol.ts:36, needs a VALID pong), `START_CAP_S = 30`, `ACK_DEADLINE_S = 5` (:38/:40). `ack(seq)`
(:245) rejects unless the outstanding offer matches and delivery is enabled; `lost()` → `_sendStopCmd("lost")`
(disable delivery locally FIRST, then tell the daemon); `cancel()` → `_sendStopCmd("cancel")`. Only `_revoke`
(:503-514) fires `onLoss` (eof, malformed, id-mismatch, ack:timeout, lease:timeout, …). Frame handler: `final`
(:395) accepted only in listening/finishing; `ended` (:432) has NO state gate → `onEnded` still fires after a
guard-initiated `lost()`. Consequences for the journey: ACK within 5 s (applySplice acks synchronously), each
listening within 30 s, real ping/pong traffic on node:net — a `lease:timeout` is a FINDING, never a retry.

## 4. The real guard over a controlled editor (how index.ts does it; how the rig does it)

Production (index.ts:219-230): `setSpliceRender(() => tui.requestRender())`; `setTargetGuardFactory(() => new
TargetGuard({ mount: { instance: () => editor, checkMounted: () => state.mounted === editor, valid: … }, editor,
client: () => currentVoiceClient() }))`; teardown :373-374 nulls both. The hermetic rig
(test/loss-notice.test.ts:267-297) builds the SAME `TargetGuard` over `new MockEditor([""])` cast
`as unknown as EditorComponent`, with `mount: { instance: () => editor, checkMounted: () => true, valid: () => true }`.
GuardEditor hooks (src/guard.ts:48-60; editor.ts:116/125/136): `onKeyObserved(data)` (pre-delegation, fired at
editor.ts:291), `onTextChanged(text)` (non-own mutation only, editor.ts:194 `if (!self._ownMutation)`),
`onInputSettled()` (post-application, editor.ts:293). `TargetGuard`: `live`, `checkpoint`, `revocationReason`,
`pin(opts)`, `revoke(reason)` (guard.ts:97-131). Revocation is sticky; the guard calls `client.lost()`.

`SpliceEditor` (splice.ts:47-52) = `getLines()`, `getCursor()`, `insertTextAtCursor(text)` — MockEditor satisfies
it (`test/mock-editor.ts:13 SpliceEditorLike`; `insertTextAtCursor` counts into `this.calls`). Splice outcomes
(splice.ts:35-40): applied / zero_diff / refused / uncertain / revoked. `splicePadding` (splice.ts:88-103, oracle
`tests/fixtures/editor_v1.json`): ONE ASCII space where the inserted text would touch a neighbour unless that
neighbour is whitespace, `before` ends with `([{`, or `after` starts with `)]},.!?;:`. Caret unit = UTF-16 code
units (`utf16Len`, splice.ts:68) — equals code points for the BMP-only Unicode final.

## 5. The fixture consumed (tests/native_editor_harness.py — landed)

`NativeEditorHarness`: `runtime_dir`, `socket_path`, `d`, `backend.calls`, `notify_calls`, `start_session(sid, context)`,
`owner_stage()` (:365, `d._native.stage.value`), `wait_for_native_state(pred|str, timeout)` (:371), `pump_tick(timeout=1.0)`
(:380, snapshot = `(stage, (pending_count, outstanding is not None, revoked))`), `begin_utterance(uid)`, `deliver_final(uid, text)`
(production `on_final`), `finish_utterance()` (`_text_returned` tail), `advance(s)`, `recover(sid)` (:432, NEW
`tns.Client`, `{"cmd":"editor-recover","id":sid}`), `register_child(proc)` (:447, reaped TERM→KILL in `close()`).
`subprocess` is NOT patched. The harness acceptance sends the ACK itself (test_native_editor_harness.py:107/239) —
read the "ACK accepted" expression there and reuse it (the real Pi client sends it here).

## 6. S2's module contract and the one integration hazard

S2 creates `tests/test_native_editor_journeys.py` with a MODULE-level `pytestmark` that skips the whole module
unless `VT_NVIM_PTY=1` and nvim exists, and says "the Pi case is P1.M3.T1.S3's, appended later — leave the module
open for it". Appending a Pi case under that module-level skip would make `VT_PI_NET=1 … -k pi_net_client` skip
(unless VT_NVIM_PTY is also set) — so S3 relocates the two nvim-specific `skipif`s onto the nvim test function
(keeping `native_editor` module-wide) — the minimal edit S2's contract allows. pyproject has no `markers` table
(S2 may add one; S3 does not touch pyproject).

## 7. Existing Pi qualification to preserve and distinguish in docs

`npm test` (package.json) runs 16 explicit `test/*.test.ts` files under `node --test` with FakeTransport/FakeClock
(a non-`*.test.ts` driver is never picked up). `tests/pi_t10c_pty.py` + `tests/pi_t10c_fake_daemon.mjs` = real
Pi/Pi-Bolt TUI on a PTY against a SCRIPTED peer; `tests/pi_wrapper_smoke.py` = two-binary isolated-PTY smoke
(tmux -L). README anchors: `## Development` :372, `## Tests` :501 (sh block :503-507), `## Versions` :355.

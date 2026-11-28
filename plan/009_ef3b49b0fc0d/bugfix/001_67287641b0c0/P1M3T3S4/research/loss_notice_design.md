# P1.M3.T3.S4 research — truthful, conditional Pi loss notice (BUG-009)

Working tree at HEAD 32a934b (S3 "Implementing" in a separate lane; nothing of S3 is in this checkout yet).
All anchors are `integrations/pi/` paths, 1-indexed, verified 2026-11-28.

## 1. What exists today (session.ts)

| Anchor | Fact |
|---|---|
| session.ts:41-56 | `notifySink` + `setNotifySink` + `notifyUser(msg, level)` (console fallback). The ONLY visible-output path. |
| session.ts:113-119 | `lossMessage(reason, id)`: `connect:` → "could not reach the voice-typing daemon (…) — is it running? Nothing was typed."; EVERYTHING else → "dictation stopped (<reason>) — nothing was typed. Your last words are safe on the daemon: run `voicectl recover <id>`". Both clauses after the dash are unsupported (PRD §4.8.1 C, h3.8). |
| session.ts:121-125 | `endMessage(end, id)`: daemon-authoritative (`ended.recoverable`). Already conditional on the daemon's flag. KEEP. |
| session.ts:127-137 | `rejectMessage(code)` — "Nothing was queued" (truthful, setup only). KEEP. |
| session.ts:97-101 | `realClock` module constant; :139-144 `connectNativeSocket(path)` — the client's clock and transport are NOT injectable (no seam). |
| session.ts:146-152 | `onListening` → `setSessionState("listening")` + info notice. (The only place "listening reached" is observable.) |
| session.ts:155-174 | `onOffer` → `applySplice(cp.editor, guard, offer, { requestRender, warn, ack: (seq) => currentVoiceClient()?.ack(seq) === true })` — the RETURN VALUE (`SpliceOutcome`) is discarded today. |
| session.ts:180-188 | `onEnded` → revoke guard, `setSessionState("ended")`, `notifyUser(endMessage(...), endFeedbackLevel(reason))`. |
| session.ts:189-195 | `onLoss(reason)` → revoke guard, `setSessionState("ended", { reason })`, ONE `notifyUser(lossMessage(reason, client?.id ?? ""), "warning")`. |
| session.ts:204-210 | `ensureVoiceClient()`: constructs ONE `NativeSessionClient({ transport, clock: realClock, path, callbacks })` per Pi session; a dead client is replaced on the next Start (`runVoiceAction` :251-258 → `releaseVoiceClient()` + `ensureVoiceClient()`). |

## 2. What the ADAPTER can and cannot know (the truth table behind the fix)

Local facts the adapter establishes itself (no daemon knowledge needed):
- **reached listening** — `onListening` fired for THIS client (session.ts:146).
- **inserted passages** — `applySplice` returned `kind:"applied"` (splice.ts:35-41: the ENTIRE predicted text + caret were verified by read-back). The text is in the editor and STAYS there on loss (splice.ts:18-21 "NO undo … The text stays as-is"; nothing in session.ts/guard.ts/splice.ts removes it on loss — `grep -n undo` shows comments only).
- **uncertain edits** — `kind:"uncertain"` (splice.ts:39, :265, :271): the mutation may or may not be visible; no ACK sent (splice.ts:278-282 warns + revokes).
- **acks initiated** — the `ack` hook returned `true` (native-client.ts:247-259: clears the ack slot, sets `_outstanding = null`, starts an async `_write`; returns `true` = "write initiated", NOT "daemon processed it").
- **the session id** — `client.id` exists before connect (native-client.ts:149; "UUIDv4 id generated FIRST").

Facts the adapter CANNOT establish (research note `architecture/adapters.md`, BUG-009 paragraph: "no transcript, guessed retention or automatic fallback"; PRD h3.8):
- whether the daemon processed an ACK (`_write` resolution is internal only — native-client.ts:535-560; no callback on success),
- whether the daemon retained anything (`editor-recover` returns `not_found` for a session lost during `starting`),
- therefore whether `voicectl recover <id>` will print anything, and whether what it prints duplicates text already in the editor.

`_revoke` call sites (native-client.ts:139,177,192,197,257,283,292,299,303,321,335,347,355,361-450,485-489,576-597): every non-connect loss reason — `eof`, `lease:timeout`, `ack:timeout`, `start:timeout`, `write:expired|error`, `frame:*`, `malformed_json`, `invalid_utf8`, `protocol:*`, `event:*`, `final:*`, `reject:*`, `encode:*`. `_revoke` runs `_disableDelivery()` (sets `_outstanding = null`) BEFORE `onLoss` (native-client.ts:503-516) → by the time the notice is built the client no longer knows which offer was outstanding. **The ledger must live in session.ts's callbacks.**

`write:*` attribution: `_write` is shared by editor-start / ping / applied / stop-family frames (native-client.ts:535), so a `write:expired` loss cannot be attributed to the ACK frame from the reason string alone → the wording must stay conditional ("may not have received the confirmation").

## 3. CLI facts for the hint (root README.md)

- :95-98 `voicectl recover [ID]` **prints** an ENDED native editor session's unconfirmed text — it never types. :300-303 recovery memory ≤ 2 sessions × 1 MiB, cleared at daemon exit.
- The Pi client has no `editor-recover` request at all (protocol.ts grep: none) and the static tripwire forbids `node:child_process` in non-test .ts (ui-tripwire.test.ts:79) → "do not issue a recovery request" is provable by: no frame with `cmd:"editor-recover"` in the peer's write log, no new imports.

## 4. Test assets

- `test/ui-tripwire.test.ts` — :176-194 `FakeTimers` (indicator only); :196-271 `FakeV1Peer` (real `node:net` server on the canonical XDG path; replies to `editor-start` with `starting`+`listening` immediately at :228-231; `send()`, `dropSockets()`, `writes[]`, `lastId()`); :291-320 `makeCtx` (notification recorder → `notices: Array<[msg, level]>`); :342-398 `makeRig()` (real `voiceTypingExtension(pi)` + real session.ts + `MockEditor` pinned by OUR guard factory); :400-442 start→splice→stop leg = the "acknowledged edit" template (final seq 1 → `insertTextAtCursor === 1` → `"cmd":"applied"` with `"seq":1`); :478-494 the existing loss leg (`dropSockets()` → EOF → exactly one warning matching `/voicectl recover/` — must stay green). Uses the REAL clock (session.ts:97) → only timer-less losses (EOF, protocol breach, `ended`) are drivable here.
- `test/client.test.ts` :21-73 `FakeServerTransport` (scriptable: `pushJson`, `eof()`, `hangWrites` → stalls past the write cap) and :75-100 `FakeClock` (manual `advance(ms)`, yields microtasks between timers). File-private; `lease:timeout` legs there show the exact "advance 6 s without a pong" pattern.
- `test/guard.test.ts` :258-295 — the hermetic session.ts pattern: isolate `XDG_RUNTIME_DIR`, `setNotifySink((m) => notes.push(m))`, `setTargetGuardFactory(...)`, `runVoiceAction("start")`, `finally { releaseVoiceClient(); setTargetGuardFactory(null); setNotifySink(() => {}); }`.
- `package.json:8` explicit test file list (S3 also appends `test/command-stage.test.ts` — re-grep before editing).
- Repo-wide assertions on the old text: ONLY `integrations/pi/README.md:253-254` quotes it (grep over *.ts/*.py/*.md/*.lua/*.json outside plan/, node_modules, .venv). No Python smoke asserts the notice.

## 5. Locked design (smallest truthful change, session.ts only + tests + README)

1. `export interface LossFacts { listening: boolean; inserted: number; uncertain: number; acksSent: number }`.
2. `export function lossMessage(reason, id, facts)` — PURE. `connect:` branch verbatim. Otherwise: `voice-typing: dictation stopped (<reason>).` + STATUS + HINT:
   - STATUS: `inserted > 0` → `The {n} passage(s) already inserted into this editor stay there.`; else `Nothing was inserted into this editor by this session.` + (`!listening` → ` The session never reached listening.`).
   - `uncertain > 0` → ` {n} passage(s) may be partly inserted — check the editor.`
   - HINT: `inserted > 0 && reason.startsWith("write:")` → ` The daemon may not have received the confirmation of the last passage: \`voicectl recover <id>\` may list it again — check before using it.`; `inserted > 0` otherwise → ` If the daemon still holds unconfirmed words for this session, \`voicectl recover <id>\` prints them — they may include a passage already in the editor, so check before using them.`; `inserted === 0` → ` If the daemon kept any words for this session, \`voicectl recover <id>\` prints them.`
3. The facts object is created INSIDE `ensureVoiceClient()` (per client lifetime, replaced with the client on the next Start). `onListening` sets `listening = true`. `onOffer` records the `applySplice` outcome (`applied` → inserted++, `uncertain` → uncertain++) and its `ack` hook records `acksSent++` when it returns true. `onLoss` passes the id captured at construction (keyed to THAT session).
4. `onEnded`/`endMessage` unchanged (daemon-authoritative, distinct). `notifyUser` unchanged. No recovery request, no new import, no daemon/protocol/client change, no config.
5. ONE test seam: `setVoiceIoForTest({ clock, transport } | null)` so a hermetic suite can drive timer-based losses (`lease:timeout`, `write:expired`) through the REAL session.ts wiring; production default untouched; the new test resets it in `finally` (no index.ts edit needed).
6. README (Mode A): §"The failure law" :253-254 quote → the conditional forms; :355-356 "the daemon retains the recoverable recognition and the operator recovers via" → conditional. `docs/client-api.md:49-50` carry no quoted notice → no edit.

## 6. Sibling boundaries

- S3 (in flight): edits session.ts ONLY at the three command descriptions (:315-326), editor.ts, index.ts (`resetStateForTest` +1 line, mount), mappings.ts, README :52/:280 sections, package.json test list. S4 touches none of those README sections; session.ts hunks do not overlap; package.json line will merge — re-grep.
- `src/splice.ts:278-281` ("your words remain recoverable on the daemon") and `:286-289` ("recover with voicectl recover", no id, after a VERIFIED insert that stays in the editor) carry the same class of over-claim. OUT OF S4 SCOPE (INPUT is session.ts; splice.test.ts pins them) — hand to P1.M3.T4.S1 notes / a follow-up item.
- P1.M3.T1.S1 (landed): Stop keeps delivery open; `final` during Finishing is applied + ACKed → S4's "acknowledged edit" legs must use `stop`-free losses or account for the drain final.

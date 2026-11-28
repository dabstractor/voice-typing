# PRP — P1.M3.T3.S4: Make Pi loss recovery hints conditional and truthful (BUG-009)

## Goal

**Feature Goal**: When the Pi adapter's native session is lost LOCALLY (`onLoss`: lease/ACK/start
timeout, EOF, stalled write, protocol breach), the ONE visible warning the user gets states only what the
adapter itself established — whether the session reached `listening`, whether any passage was verified
inserted into THIS editor, whether an edit is uncertain — and offers recovery guidance that is CONDITIONAL
("if the daemon still holds unconfirmed words…") and KEYED TO THAT SESSION (`voicectl recover <id>` with the
id of the client that was lost). It never asserts "nothing was typed" when an edit was inserted, never
asserts the daemon retained anything, and never issues a recovery request. The daemon-authoritative
`ended{recoverable}` notice (`endMessage`) stays a distinct, unchanged path.

**Deliverable** (1 modified source file, 1 new test, 1 extended test, 1 manifest line, docs):
1. `integrations/pi/session.ts` — `LossFacts` ledger fed by the client callbacks; pure, exported
   `lossMessage(reason, id, facts)`; `setVoiceIoForTest` seam (clock + transport) for hermetic suites.
2. NEW `integrations/pi/test/loss-notice.test.ts` — pure message table + fake-clock/scriptable-transport
   legs through the REAL session.ts wiring (acknowledged edit → lease loss; loss before retention;
   ambiguous ACK; connect failure; `ended.recoverable` unchanged; no recovery request).
3. `integrations/pi/test/ui-tripwire.test.ts` — `FakeV1Peer` handshake option + two private-peer legs
   (acknowledged edit then daemon death; loss during `starting`).
4. `integrations/pi/package.json` — add the new test file to the explicit `"test"` list.
5. `integrations/pi/README.md` (Mode A) — replace the quoted loss notice in §"The failure law"; make the
   other recovery example conditional.

**Success Definition**: `cd integrations/pi && timeout 120 npm run typecheck` clean; `timeout 300 node --test
test/loss-notice.test.ts test/ui-tripwire.test.ts test/guard.test.ts test/splice.test.ts
test/client.test.ts` all pass (the existing loss leg `ui-tripwire.test.ts:478` still matches
`/voicectl recover/`); after an acknowledged edit the warning contains the session id and
"already inserted", and contains NONE of `nothing was typed` / `No dictated text` / `are safe` /
`Your last words`; on a loss before `listening` and on an ambiguous ACK exactly ONE warning is shown with
the conditional hint; no frame with `cmd:"editor-recover"` is ever written; `grep -n "are safe on\|Your
last words" session.ts README.md` → no hits; `git status --porcelain` shows only the files above (plus
S3's in-flight files).

## User Persona

**Target User**: The Pi user dictating with voice-typing whose session dies locally (daemon crash, lease
expiry, a stalled socket, a bad frame).

**Use Case**: Words were dictated, then the connection drops. The user must learn (a) what happened, (b)
whether the text they see in the editor is all the adapter inserted, (c) how to get anything the daemon may
still hold — without being told falsehoods ("nothing was typed" while a sentence sits in the draft; "your
last words are safe on the daemon" when the daemon kept nothing).

**User Journey**: `[start]` → speak → final spliced + ACKed → the daemon dies → ONE warning:
"voice-typing: dictation stopped (eof). The 1 passage already inserted into this editor stay there. If the
daemon still holds unconfirmed words for this session, `voicectl recover <id>` prints them — they may
include a passage already in the editor, so check before using them." The user runs the command, pastes
only what is missing. On a loss during `starting` the warning says nothing was inserted here and the
session never reached listening, with the same conditional hint.

**Pain Points Addressed**: BUG-009 — "Pi loss notice asserts facts the adapter cannot know ('nothing was
typed', 'your last words are safe on the daemon')".

## Why

- PRD §4.8.1 C: "Do not claim text was definitely unapplied when an ACK may have been lost"; its example
  warning is conditional ("Unconfirmed text: voicectl recover <id>"). PRD h3.8 reproduces: apply + ACK seq 1,
  lease expiry → the user is told nothing was typed although the sentence is in the editor and `recover`
  has nothing outstanding.
- `architecture/adapters.md` (BUG-008 and BUG-009 paragraph): "Replace uncertain local-loss text with a
  conditional `Unconfirmed text: voicectl recover <id>` or equivalent; connection/setup failures can
  explain the connection without promising any recovery. Preserve daemon-authoritative `ended.recoverable`
  handling, one warning on loss, no transcript/logging or automatic recovery."
- Local loss cannot establish apply status or daemon retention (research §2): the client discards its
  outstanding-offer state BEFORE `onLoss`, write resolution is never reported to callbacks, and
  `editor-recover` returns `not_found` for a session lost during `starting`. So every retention/apply
  clause must be conditional; only the adapter's own ledger is assertable.

## What

- **Message shapes** (exact text; `n` = count, singular/plural by count):
  - `connect:<err>` (UNCHANGED): ``voice-typing: could not reach the voice-typing daemon (<err>) — is it running? Nothing was typed.`` — no session id, no recover hint (the daemon never saw this session).
  - Every other local loss: ``voice-typing: dictation stopped (<reason>). `` + STATUS + HINT below.
  - STATUS: `inserted > 0` → `The <n> passage(s) already inserted into this editor stay there.` ·
    `inserted === 0` → `Nothing was inserted into this editor by this session.` (+ ` The session never
    reached listening.` when `listening === false`).
  - `uncertain > 0` → append ` <n> passage(s) may be partly inserted — check the editor.`
  - HINT: `inserted > 0 && reason.startsWith("write:")` → `` The daemon may not have received the
    confirmation of the last passage: `voicectl recover <id>` may list it again — check before using it.`` ·
    `inserted > 0` otherwise → `` If the daemon still holds unconfirmed words for this session, `voicectl
    recover <id>` prints them — they may include a passage already in the editor, so check before using
    them.`` · `inserted === 0` → `` If the daemon kept any words for this session, `voicectl recover <id>`
    prints them.``
- **Ledger** (`LossFacts`, per client lifetime, created inside `ensureVoiceClient()`): `listening` set by
  `onListening`; `inserted`/`uncertain` set from the `applySplice` return value in `onOffer`;
  `acksSent` set by the `ack` hook when `NativeSessionClient.ack(seq)` returns `true`. A replaced client
  (next Start after a terminal) gets a FRESH ledger.
- **Keyed to that session**: `onLoss` passes the id captured when the client was constructed (not a
  module-level lookup).
- **Unchanged**: `endMessage` (`ended.recoverable`), `rejectMessage`, `notifyUser`, the guard revoke +
  `setSessionState("ended", { reason })` on loss, the warning LEVEL (`"warning"`), exactly ONE notice per
  loss. No `editor-recover`, no child process, no new import, no client/protocol/daemon/config change.
- **Seam**: `setVoiceIoForTest({ clock, transport } | null)` — used only by `ensureVoiceClient()` to pick
  the clock and transport factory; `null` = production (`realClock`, `connectNativeSocket`).

### Success Criteria

- [ ] Acknowledged edit (final seq 1 spliced + `applied` written) then lease expiry on the fake clock →
      exactly ONE warning; matches `/dictation stopped \(lease:timeout\)/`, `/1 passage already inserted/`,
      contains `voicectl recover <id>` for the lost client's id; does NOT match
      `/nothing was typed|No dictated text|are safe|Your last words/i`.
- [ ] Same, via the private peer: acknowledged edit then `dropSockets()` → ONE warning, `reason` `eof`,
      same assertions; the existing leg at `ui-tripwire.test.ts:478` still passes.
- [ ] Loss BEFORE retention (EOF while `starting`, no `listening`) → ONE warning matching
      `/Nothing was inserted into this editor by this session\. The session never reached listening\./` and
      `/If the daemon kept any words for this session, `voicectl recover <id>` prints them\./`.
- [ ] Ambiguous ACK (`applied` write stalls past the 2 s write cap) → ONE warning, reason `write:expired`,
      matching `/may not have received the confirmation of the last passage/` and `/may list it again/`.
- [ ] `connect:` failure → the unchanged connection text; no recover hint; no id.
- [ ] `ended{reason:"timeout", recoverable:true}` → the UNCHANGED `endMessage` text (distinct path).
- [ ] No leg writes a frame whose `cmd` is outside `{editor-start, ping, applied, stop, cancel, lost}`;
      in particular never `editor-recover`. No new import in session.ts beyond types already imported
      (`Clock`, `SocketLike`).
- [ ] README §"The failure law" no longer quotes "nothing was typed" / "safe on the daemon"; the
      splice-section recovery sentence is conditional.
- [ ] `guard.ts`, `native-client.ts`, `protocol.ts`, `net-transport.ts`, `runtime.ts`, `splice.ts`,
      `index.ts`, `editor.ts` untouched.

## All Needed Context

### Context Completeness Check

_Pass._ The research pins every anchor in session.ts, the exact client semantics that bound what is
assertable (`_revoke` ordering, `ack()` = write-initiated, shared `_write`), the CLI fact that
`voicectl recover` PRINTS, the two test rigs (private peer + fake clock/transport fakes), the full message
vocabulary, and the sibling boundaries (S3 in flight, T1.S1 landed, splice.ts over-claims out of scope).

### Documentation & References

```yaml
# MUST READ — this task's research
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T3S4/research/loss_notice_design.md
  section: "ALL (§1 anchors, §2 truth table, §3 CLI facts, §4 rigs, §5 locked design, §6 siblings)."
  critical: "The client nulls its outstanding offer BEFORE onLoss and never reports write resolution —
             the ledger MUST live in session.ts's callbacks; `write:` reasons cannot be attributed to
             the ACK frame, so that wording stays conditional ('may')."

# MUST EDIT — the notice
- file: integrations/pi/session.ts
  why: ":113-119 lossMessage (replace body; export it + LossFacts); :146-152 onListening (set listening);
        :155-174 onOffer (capture the applySplice outcome; count acksSent in the ack hook);
        :180-188 onEnded (UNCHANGED); :189-195 onLoss (pass the captured id + facts);
        :139-144 ensureVoiceClient (create the facts object + capture id; use the seam for clock/transport);
        :97-101 realClock (keep as the production default)."
  pattern: "Module-level seam pair: `let x = null; export function setX(v) { x = v }` (setNotifySink :41-46,
            setTargetGuardFactory :66-70, setSpliceRender :78-80)."
  gotcha: "Do NOT read `client?.id` at loss time for the hint — capture the id at construction ('keyed to
           that session'). Do NOT add a recovery request: the TS client has no editor-recover at all."

# MUST EDIT — private-peer legs
- file: integrations/pi/test/ui-tripwire.test.ts
  why: ":196-271 FakeV1Peer (handshake is hard-wired to starting+listening at :228-231 → add an option);
        :291-320 makeCtx (notification recorder); :342-398 makeRig (real extension + session.ts + MockEditor);
        :400-442 the start→splice→stop leg = the acknowledged-edit template (final seq 1 →
        insertTextAtCursor === 1 → '\"cmd\":\"applied\"' with '\"seq\":1'); :478-494 the existing EOF loss leg."
  pattern: "Legs always end with `finally { await rig.cleanup(); }`; outcomes are asserted on
            rig.peer.notices (Array<[msg, level]>) and rig.peer.writes (JSON lines)."
  gotcha: "This rig uses the REAL clock (session.ts:97) — only timer-less losses are drivable here
           (dropSockets → eof; peer.send of a bad frame). Timer losses go to the fake-clock file."

# TEST RIGS for the new file
- file: integrations/pi/test/client.test.ts
  why: ":21-73 FakeServerTransport (pushJson / eof / hangWrites) and :75-100 FakeClock (manual advance that
        yields to microtasks between timers) — copy their SHAPE (file-private fakes are the repo convention;
        do not import from a .test.ts). The `lease:timeout` legs there show 'advance 6 s without a pong'."
- file: integrations/pi/test/guard.test.ts
  why: ":258-295 the hermetic session.ts pattern: isolate XDG_RUNTIME_DIR (mkdtemp under os.tmpdir()),
        setNotifySink recorder, setTargetGuardFactory with a mock editor, runVoiceAction('start'),
        finally { releaseVoiceClient(); setTargetGuardFactory(null); setNotifySink(() => {}); }."
- file: integrations/pi/test/mock-editor.ts
  why: "MockEditor(['']) + TargetGuard({ mount:{instance,checkMounted,valid}, editor, client }) exactly as
        makeRig does (:363-376) — the real applySplice then inserts into `insertedTexts`."
- file: integrations/pi/package.json          # :8 explicit test list — ADD test/loss-notice.test.ts
- file: integrations/pi/README.md             # :246-262 §The failure law (quote at :253-254); :354-356

# MUST READ (no edit) — what bounds the wording
- file: integrations/pi/native-client.ts
  why: ":64-72 ClientState; :247-259 ack() returns true = write INITIATED; :503-516 _revoke disables delivery
        (nulls the outstanding offer) BEFORE onLoss; :535-560 _write is shared by every frame (write cap 2 s)."
- file: integrations/pi/src/splice.ts
  why: ":35-41 SpliceOutcome kinds (applied = verified by read-back and acked; uncertain = no ack, revoke;
        refused/revoked = zero editor calls); :18-21 NO undo on loss — inserted text STAYS. :278-289 two
        over-claiming warnings — OUT OF SCOPE here (see Handoff)."
- file: integrations/pi/docs/client-api.md  # :49-50 onEnded/onLoss rows — no quoted notice; NO edit needed
- file: README.md (repo root)                # :95-98 voicectl recover PRINTS (never types); :300-303 caps

# PRECEDENT
- url: https://www.nngroup.com/articles/error-message-guidelines/
  why: "Error-message best practice: say what happened, what state the user is in, and the next step —
        never speculate about state the system cannot observe."
```

### Current Codebase tree (excerpt; working tree at HEAD 32a934b, S3 not yet merged)

```bash
integrations/pi/
├── session.ts                   # lossMessage :113-119, endMessage :121-125, callbacks :146-195, ensureVoiceClient :139-210
├── native-client.ts             # _revoke → onLoss (:503-516); ack() (:247-259) — NO EDIT
├── src/splice.ts                # SpliceOutcome (:35-41) — NO EDIT
├── index.ts                     # resetStateForTest :83-95 — NO EDIT (S3 adds a line there)
├── test/ui-tripwire.test.ts     # FakeV1Peer :196-271, makeCtx :291-320, makeRig :342-398, loss leg :478-494
├── test/client.test.ts          # FakeServerTransport/FakeClock shapes (file-private)
├── test/guard.test.ts           # hermetic session.ts pattern :258-295
├── test/mock-editor.ts          # MockEditor (insertedTexts / calls)
├── package.json                 # "test": explicit file list (:8)
└── README.md                    # §The failure law :246-262; splice "No replay" bullet :354-356
```

### Desired Codebase tree with files to be added

```bash
integrations/pi/
├── session.ts                   # ← EDIT: LossFacts ledger, pure lossMessage(reason,id,facts), setVoiceIoForTest
├── test/loss-notice.test.ts     # ← NEW: message table + fake-clock/transport legs through real session.ts
├── test/ui-tripwire.test.ts     # ← EDIT: FakeV1Peer handshake option + 2 private-peer legs
├── package.json                 # ← EDIT: add test/loss-notice.test.ts to "test"
└── README.md                    # ← EDIT (Mode A): failure-law quote + conditional recovery sentence
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — ONLY LOCAL FACTS ARE ASSERTABLE. The notice may state: the reason, whether THIS adapter
#   inserted passages (applySplice "applied"), whether an edit is uncertain, whether listening was reached,
#   and the session id. Everything about the DAEMON (retained text, ACK processed, what `recover` will
#   print) must be phrased "if the daemon …" / "may". Never "are safe", "retains", "nothing was typed".

# CRITICAL #2 — "NOTHING WAS TYPED" IS ONLY TRUE FOR connect: (no frame ever left). Keep that branch
#   VERBATIM. Every other branch uses "Nothing was inserted into this editor by this session" (a local fact)
#   and only when facts.inserted === 0.

# CRITICAL #3 — THE LEDGER LIVES IN session.ts. _revoke() nulls the client's outstanding offer BEFORE
#   onLoss fires; applySplice's return value is the ONLY record of an insert. Capture it.

# CRITICAL #4 — ONE WARNING PER LOSS. onLoss keeps its three effects in order: guard revoke →
#   setSessionState("ended", { reason }) → ONE notifyUser(..., "warning"). Do not add a second notice,
#   do not change the level, do not touch onEnded/endMessage (daemon-authoritative, distinct).

# CRITICAL #5 — NO RECOVERY REQUEST. Never write an `editor-recover` frame, never spawn `voicectl`
#   (the static tripwire ui-tripwire.test.ts:78-93 forbids node:child_process / execSync / spawn( in
#   non-test .ts, and also matchesKey( / clipboard / fs reads). The hint is TEXT the user runs.

# CRITICAL #6 — TEST ISOLATION (AGENTS.md Rule 3: /tmp is a RAM tmpfs). The new test file sets
#   process.env.XDG_RUNTIME_DIR to a mkdtemp dir, uses an in-process fake transport (NO socket at all),
#   and removes the dir in `finally`. Never touch the live daemon socket; never run the PTY smoke.

# CRITICAL #7 — FAKE CLOCK + PINGS. With a manual clock the client's ping (2 s) and lease (6 s) timers
#   only advance when you call clock.advance(ms); the lease re-arms from the last VALID pong. For the
#   lease-expiry leg: reach listening, splice + ACK, then advance 6000 ms WITHOUT pushing a pong.
#   For the ambiguous-ACK leg set transport.hangWrites = true ONLY after the handshake (otherwise the
#   editor-start write itself expires → start:timeout), then push the final and advance 2000 ms.

# CRITICAL #8 — RUNNER + TIMEOUTS (AGENTS.md Rules 1-2): every command under BOTH `timeout N` and a
#   bash-tool timeout above it: `cd integrations/pi && timeout 120 npm run typecheck`,
#   `timeout 300 node --test <files>`. package.json:8 enumerates test files — add the new one
#   (S3 appends test/command-stage.test.ts on the same line: re-grep `node --test` before editing).

# CRITICAL #9 — S3 IS IN FLIGHT in another lane. It edits session.ts ONLY at the three command
#   descriptions (:315-326), plus editor.ts/index.ts/mappings.ts/README :52 & :280/package.json.
#   Re-grep your anchors before editing; do not edit index.ts (the new test resets its own seam in
#   `finally`, so resetStateForTest needs no change).

# LIBRARY — node:test + node:assert only (no jest/vitest); tests are plain .ts run by `node --test`
#   (Node ≥ 22 type stripping). The session.ts notify sink is a module singleton: ALWAYS restore
#   `setNotifySink(() => {})` and call `releaseVoiceClient()` in `finally` or later files inherit it.
```

## Implementation Blueprint

### Data models and structure

```ts
// session.ts — additive surface
export interface LossFacts {
	listening: boolean; // onListening fired for THIS client
	inserted: number;   // applySplice outcomes with kind === "applied" (verified edit, text STAYS)
	uncertain: number;  // outcomes with kind === "uncertain" (no ack; the edit may be partly visible)
	acksSent: number;   // ack() returned true (write initiated; NOT proof the daemon processed it)
}
/** PURE: the ONE local-loss notice. `connect:` keeps the setup text (no id, no hint). */
export function lossMessage(reason: string, id: string, facts: LossFacts): string;
/** Test seam: hermetic suites swap the client clock + transport factory. null = production. */
export function setVoiceIoForTest(io: { clock: Clock; transport: (path: string) => SocketLike } | null): void;
// endMessage(end, id) — UNCHANGED (daemon-authoritative ended.recoverable)
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: PREFLIGHT
  - RUN: cd integrations/pi; grep -n 'lossMessage\|onLoss\|onListening\|onOffer\|realClock\|connectNativeSocket\|ensureVoiceClient' session.ts
         grep -n 'node --test' package.json
         timeout 300 node --test test/ui-tripwire.test.ts test/guard.test.ts test/splice.test.ts 2>&1 | tail -4
         timeout 120 npm run typecheck 2>&1 | tail -3
  - EXPECT: anchors as in research §1 (shift only if S3 merged descriptions); suites green before edits.

Task 2: MODIFY session.ts (Critical #1-#5)
  - ADD `export interface LossFacts` + `export function lossMessage(reason, id, facts)` implementing the
    exact shapes in §What (singular/plural helper: `passages(n)` → "1 passage" / "2 passages").
  - ADD the seam: `let voiceIo: { clock: Clock; transport: (path: string) => SocketLike } | null = null;
    export function setVoiceIoForTest(io) { voiceIo = io; }`; in ensureVoiceClient():
    `clock: voiceIo?.clock ?? realClock`, `transport: (voiceIo?.transport ?? connectNativeSocket)(path)`.
  - IN ensureVoiceClient(): before `callbacks`, `const facts: LossFacts = { listening: false, inserted: 0,
    uncertain: 0, acksSent: 0 };` and after construction `const lossId = c.id;`.
    onListening → `facts.listening = true;` (keep the indicator + info notice).
    onOffer → `const outcome = applySplice(...)`; `if (outcome.kind === "applied") facts.inserted += 1;
    else if (outcome.kind === "uncertain") facts.uncertain += 1;` and the ack hook becomes
    `(seq) => { const ok = currentVoiceClient()?.ack(seq) === true; if (ok) facts.acksSent += 1; return ok; }`.
    onLoss → `notifyUser(lossMessage(reason, lossId, facts), "warning")` (guard revoke + state unchanged).
  - UPDATE the header comment (:1-13): "a loss is always surfaced, WITH a conditional recovery hint keyed
    to the session — never a retention claim, never retried, never auto-recovered (BUG-009)."

Task 3: CREATE test/loss-notice.test.ts (+ package.json entry)
  - PART A (pure table, no client): for each facts shape assert the exact STATUS/HINT sentences; assert
    `connect:` text is byte-identical to today's; assert no non-connect output matches
    /are safe|Your last words|nothing was typed/i; assert the id appears exactly once in every
    non-connect output; assert pluralization (1 passage / 2 passages).
  - PART B (real session.ts wiring; file-private FakeClock + scriptable transport copied in shape from
    client.test.ts:21-100; hermetic pattern from guard.test.ts:258-295):
    rig(): isolate XDG_RUNTIME_DIR; notes recorder; setVoiceIoForTest({clock, transport});
    setTargetGuardFactory(() => new TargetGuard({ mount: { instance: () => mock, checkMounted: () => true,
    valid: () => true }, editor: mock, client: () => currentVoiceClient() })); runVoiceAction("start");
    push {event:"starting"} then {event:"listening"}; finally { releaseVoiceClient();
    setVoiceIoForTest(null); setTargetGuardFactory(null); setNotifySink(() => {}); rm the XDG dir; }.
    Legs: (1) acknowledged edit: push final seq 1 "first sentence" → wait insertTextAtCursor 1 and an
    "applied" write → clock.advance(6000) with NO pong → ONE warning /lease:timeout/ + /1 passage already
    inserted/ + id; (2) loss before retention: transport.eof() right after "starting" → ONE warning
    /never reached listening/ + /If the daemon kept any words/ + id; (3) ambiguous ACK: hangWrites=true,
    push final seq 1, clock.advance(2000) → ONE warning /write:expired/ + /may list it again/;
    (4) connect failure (transport.connect rejects) → unchanged connect text, no "recover", no id;
    (5) daemon end: push ended{timeout, recoverable:true} → the unchanged endMessage text;
    (6) every leg: `warnings.length === 1` for the loss, `writes` contains no "editor-recover".
  - ADD test/loss-notice.test.ts to package.json "test".

Task 4: EDIT test/ui-tripwire.test.ts (private peer, real clock)
  - FakeV1Peer: constructor option `{ handshake?: "full" | "starting-only" }` (default "full"); in the
    editor-start branch send `starting` always, `listening` only for "full".
  - Leg A "acknowledged edit then daemon death": makeRig → drive start → listening →
    peer.send final seq 1 "hello" → wait insert + "applied" frame → dropSockets() → wait ended →
    warnings.length 1; match /dictation stopped \(eof\)/, /already inserted/, `voicectl recover ${id}`;
    doesNotMatch /nothing was typed|No dictated text|are safe|Your last words/i; no "editor-recover".
  - Leg B "loss during starting": makeRig needs a peer option (add `makeRig(opts?: { handshake? })`
    forwarded to `new FakeV1Peer(opts)`) → drive start → wait "starting" phase → dropSockets() →
    warnings.length 1; match /never reached listening/ and /If the daemon kept any words/ + id.
  - LEAVE the :478 leg and every other leg untouched.

Task 5: DOCS (Mode A)
  - README :253-254: replace the quoted notice with: the fixed prefix
    `voice-typing: dictation stopped (<reason>)`, then the three conditional forms (nothing inserted
    [+ never reached listening]; N passages already inserted stay there; + the "may list it again" form on
    a write stall), each ending in `voicectl recover <id>` PHRASED AS A CONDITION; and one sentence that
    the notice never claims what the daemon retained nor that nothing was typed.
  - README :354-356: "the daemon retains the recoverable recognition and the operator recovers via
    `voicectl recover <id>`" → "the daemon MAY retain the unconfirmed recognition; the operator can check
    with `voicectl recover <id>`, which prints whatever the daemon still lists as unconfirmed (it never
    types)".
  - docs/client-api.md: NO edit (rows carry no quoted notice).

Task 6: VALIDATE (loop below) + scope guard; append the Handoff notes to the task summary for P1.M3.T4.S1.
```

### Implementation Patterns & Key Details

```ts
// session.ts — the pure notice (exact vocabulary; see §What)
export function lossMessage(reason: string, id: string, f: LossFacts): string {
	if (reason.startsWith("connect:")) {
		return `voice-typing: could not reach the voice-typing daemon (${reason.slice(8)}) — is it running? Nothing was typed.`; // VERBATIM
	}
	const head = `voice-typing: dictation stopped (${reason}).`;
	const p = (n: number) => `${n} passage${n === 1 ? "" : "s"}`;
	let status = f.inserted > 0
		? `The ${p(f.inserted)} already inserted into this editor stay there.`
		: `Nothing was inserted into this editor by this session.${f.listening ? "" : " The session never reached listening."}`;
	if (f.uncertain > 0) status += ` ${p(f.uncertain)} may be partly inserted — check the editor.`;
	const hint = f.inserted > 0
		? (reason.startsWith("write:")
			? ` The daemon may not have received the confirmation of the last passage: \`voicectl recover ${id}\` may list it again — check before using it.`
			: ` If the daemon still holds unconfirmed words for this session, \`voicectl recover ${id}\` prints them — they may include a passage already in the editor, so check before using them.`)
		: ` If the daemon kept any words for this session, \`voicectl recover ${id}\` prints them.`;
	return head + " " + status + hint;
}

// session.ts — ensureVoiceClient(): per-client ledger + captured id (keyed to THAT session)
const facts: LossFacts = { listening: false, inserted: 0, uncertain: 0, acksSent: 0 };
const c = new NativeSessionClient({ transport: (voiceIo?.transport ?? connectNativeSocket)(path), clock: voiceIo?.clock ?? realClock, path, callbacks });
client = c;
const lossId = c.id;                      // exists before connect (UUIDv4 generated FIRST)
// onLoss: (reason) => { currentTargetGuard()?.revoke("client_lost"); setSessionState("ended", { reason });
//                      notifyUser(lossMessage(reason, lossId, facts), "warning"); }
```

### Integration Points

```yaml
PI EXTENSION API:
  - uses: "none new — the notice still flows through setNotifySink → ctx.ui.notify (index.ts:228)."
CONFIG:
  - none: "no env var, no daemon setting, no mapping, no new config key."
EXPORTS:
  - add: "session.ts LossFacts, lossMessage (pure), setVoiceIoForTest (test seam; production default null)"
  - unchanged: "endMessage, rejectMessage, notifyUser, runVoiceAction, wireVoiceActions"
NEXT ITEM (P1.M3.T4.S1):
  - "Root README sync: describe the Pi loss notice as conditional + session-keyed; no 'nothing was typed'.
     Follow-up candidate (NOT this item): src/splice.ts:278-281 'your words remain recoverable on the
     daemon' and :286-289 'recover with voicectl recover' (no id; after a VERIFIED insert that stays in
     the editor) carry the same over-claim class — splice.test.ts pins them; needs its own item."
```

## Validation Loop

### Level 1: Syntax & types

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 120 npm run typecheck 2>&1 | tail -5          # tsc --noEmit -p . — Expected: no output / exit 0
```

### Level 2: Unit suites (pure notice + real wiring on fakes)

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 300 node --test test/loss-notice.test.ts 2>&1 | tail -12
# Expected: pass — table shapes byte-exact; legs (1)-(6) each: ONE warning, the required variant, no editor-recover.
timeout 300 node --test test/guard.test.ts test/splice.test.ts test/client.test.ts 2>&1 | tail -5
# Expected: pass (no client/splice/guard change).
```

### Level 3: Private peer (real extension, real session.ts, real clock)

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 300 node --test test/ui-tripwire.test.ts 2>&1 | tail -8
# Expected: pass — Leg A (acknowledged edit → eof: "already inserted" + id), Leg B (starting → eof:
#   "never reached listening" + conditional hint), the :478 loss leg still green, static tripwires green.
timeout 300 node --test test/wrapper.test.ts test/ui-mappings.test.ts test/shortcut-confirm.test.ts 2>&1 | tail -4
# Expected: pass (neighbors unaffected).
```

### Level 4: Scope + truthfulness guards

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
grep -n 'are safe on\|Your last words\|safe on the daemon' session.ts README.md        # → no hits
grep -n 'nothing was typed' session.ts README.md                                       # → ONLY the connect branch in session.ts
grep -n 'editor-recover\|child_process\|execSync\|spawn(' session.ts                    # → no hits
git diff --stat -- src/guard.ts native-client.ts protocol.ts net-transport.ts runtime.ts src/splice.ts index.ts editor.ts | wc -l   # → 0
cd /home/dustin/projects/voice-typing && git status --porcelain
# Expected ONLY (beyond S3's in-flight files): integrations/pi/{session.ts, README.md, package.json,
#   test/loss-notice.test.ts, test/ui-tripwire.test.ts}
```

## Final Validation Checklist

### Technical Validation

- [ ] L1–L4 green; `git status --porcelain` shows only the listed files (plus S3's).
- [ ] `lossMessage` is pure and exported; the `connect:` branch is byte-identical to the old text.
- [ ] The ledger is per client lifetime (fresh on the next Start) and the hint uses the id captured at
      construction.

### Feature Validation

- [ ] Acknowledged edit → loss: ONE warning, "already inserted", session-keyed `voicectl recover <id>`,
      duplicate caveat; never "nothing was typed".
- [ ] Loss before `listening`: ONE warning, "never reached listening", conditional hint; no retention claim.
- [ ] Ambiguous ACK (`write:expired` after an insert): ONE warning, "may list it again".
- [ ] `ended.recoverable` notice unchanged and distinct; connect failure text unchanged (no hint, no id).
- [ ] No recovery request in any leg (no `editor-recover` frame, no child process).

### Code Quality Validation

- [ ] No edit outside session.ts in production code; no new runtime import; no config/env/daemon setting.
- [ ] `onLoss` still does exactly: guard revoke → indicator `ended` → ONE warning at level `"warning"`.
- [ ] New test restores every module singleton (`setNotifySink(() => {})`, `setVoiceIoForTest(null)`,
      `releaseVoiceClient()`, `setTargetGuardFactory(null)`) and removes its XDG scratch dir.

### Documentation & Deployment

- [ ] README §"The failure law" shows the conditional forms only; the splice "No replay" bullet is
      conditional; no environment variables added.
- [ ] Handoff notes for P1.M3.T4.S1 recorded (root README wording; splice.ts follow-up).

## Anti-Patterns to Avoid

- ❌ Don't assert daemon state in any form ("are safe", "retains", "will print") — only "if the daemon …" / "may".
- ❌ Don't say "nothing was typed"/"no dictated text" when `facts.inserted > 0`; don't say it about the
      DAEMON's view at all — only about what THIS adapter inserted.
- ❌ Don't drop the recovery hint or the session id on non-connect losses (PRD §4.8.1 C: a loss is always
      surfaced with the hint); don't add the hint to the `connect:` branch (no session exists daemon-side).
- ❌ Don't merge `endMessage` into `lossMessage`, don't "improve" the daemon-authoritative text, don't
      add a second notice or change the level.
- ❌ Don't call `voicectl`, don't send `editor-recover`, don't add child_process/fs/network imports.
- ❌ Don't read the outstanding offer from the client in `onLoss` (already nulled) — use the session.ts ledger.
- ❌ Don't edit guard.ts/native-client.ts/splice.ts/index.ts/editor.ts, the PTY smoke, or the live socket;
      don't run the daemon; keep both timeouts on every command.

---

**Confidence Score: 8/10.** The change is confined to one module whose anchors, the client semantics that
bound assertable facts, both test rigs, the exact message vocabulary and the sibling boundaries are
verified in the working tree; the legs reuse existing patterns (hermetic guard.test.ts rig, FakeV1Peer
makeRig). −2: (a) the fake-clock legs depend on copying the client.test.ts FakeClock's microtask-yielding
`advance` faithfully (lease re-arm + ping chaining) — mitigated by pointing at the existing `lease:timeout`
legs to copy; (b) package.json/README merge with S3's concurrent edits on the same test line and adjacent
README sections — mitigated by the re-grep preflight and disjoint sections.

# PRP — P1.M2.T1.S2: Connect the Pi client to the native session

## Goal

**Feature Goal**: Implement the **independent TypeScript v1 protocol client** for the Pi extension (PRD §4.8.1 B): a pure protocol module (closed-schema request/event validation, byte-bounded BYTES-ONLY JSONL framing, code-point-safe truncation — mirroring the landed `voice_typing/editor_protocol.py` and pinned by the shared `tests/fixtures/editor_v1.json` oracle), the real `node:net` Unix-socket transport over the owner-only `$XDG_RUNTIME_DIR/voice-typing/control.sock` (qualified **stock non-JIT** runtime: Node built-ins only, jiti-interpreted TS, no build step), and the **`NativeSessionClient` state machine** — v1 Start/events, bounds, 2 s ping / 6 s lease, 30 s start cap, 5 s ACK deadline, 2 s write cap, stop/cancel/lost, and an **ACK hook callable only by a verified edit** — that **fails closed**: on any malformed/unexpected frame, late task/EOF, lease/ACK/start timeout, or write ambiguity it **revokes locally first** and ends with a visible loss — **no fallback, no reconnect, no replay, no retry**. It exposes the **loss/offer callbacks** that P1.M2.T1.S3 (pin+revoke), S4 (splice/verify → `ack`), S5 (actions/install), and S6 (pi-voice-stt UI adaptation) consume.

**Deliverable** (new TS modules under `integrations/pi/` + tests + Mode A docs; S1's parallel files are added to, not rewritten):
1. `integrations/pi/protocol.ts` — pure v1 protocol: constants (`PROTOCOL_VERSION=1`, `MAX_FRAME_BYTES=32768`, `MAX_CONTEXT_BYTES=4096`, `MAX_FINAL_TEXT_BYTES=4096`, `PING_INTERVAL_S=2`, `LEASE_S=6`, `START_CAP_S=30`, `ACK_DEADLINE_S=5`, `WRITE_CAP_S=2`), `validateRequest`, `validateEvent` (shape→version→size precedence; UUIDv4; strict int), `encodeLine` (≤ 32 KiB incl. newline), `truncateUtf8` (code-point aligned), a **bytes-only** `FrameSplitter` (32 KiB cap on raw bytes + resync-through-newline; emits `Uint8Array`, does NOT decode), `makeSessionId`/`isUuidV4`.
2. `integrations/pi/net-transport.ts` — `connectNativeSocket(path)` → a `SocketLike` over `node:net.createConnection` (bounded writes, close/error/data callbacks; bytes passthrough).
3. `integrations/pi/native-client.ts` — `NativeSessionClient` (injectable transport + clock; strict-UTF-8 decode step; the state machine + loss/offer callbacks).
4. `integrations/pi/session.ts` — `wireVoiceActions(pi, client)`: replaces S1's "no session" stub bodies with Start/Stop/Cancel driving the client; `index.ts` gets at most one import/registration line.
5. Tests — `integrations/pi/test/protocol.test.ts` (replays the shared vectors) + `integrations/pi/test/client.test.ts` (fake server + fake clock) (+ optional `net-transport.test.ts`).
6. Docs (Mode A) — `integrations/pi/README.md` "Native session client" section + `integrations/pi/docs/client-api.md`.

**Success Definition**:
- (a) **Vector parity**: every applicable case in `tests/fixtures/editor_v1.json` (request 34, event 22, truncate 8, frame 5 = **69**; the 18 `pad` cases are S4's) passes through the TS validators/splitter, and the TS constants equal the fixture's version/limits/codes — a cross-language divergence is a named failing case.
- (b) **State machine**: `idle→starting→listening→finishing→ended` + terminal `revoked`/`failed`; exactly ONE outstanding offer; `ack(seq)` accepted only for the outstanding seq; ping written every 2 s while reserved (never after local invalidation); loss on 6 s without valid pong, 5 s without ACK, 30 s without `listening`, malformed/unexpected frame, wrong seq, final outside Listening/Finishing, invalid UTF-8, EOF, write-cap expiry.
- (c) **Fail closed**: stop/cancel/lost disable local delivery BEFORE the transport processes them; terminal transition idempotent under racing Stop/loss/exit/EOF; old daemon's unknown-command ⇒ `unsupported`; NO reconnect/replay/retry/fallback code (grep-pinned).
- (d) **Stock runtime**: Node built-ins only; plain TS; `tsc --noEmit` clean; public Pi imports only.
- (e) **Hermetic tests**: fake server + fake clock + shared vectors; no clipboard/audio/desktop/daemon. `timeout 180 npm test` green; the Python vector suite stays green (fixture read-only).
- (f) Only `integrations/pi/**` changes (new files + the minimal `index.ts`/README additions); no daemon/`editor_protocol.py`/fixture/lab edits.

## User Persona

**Target User**: the Pi user opting into contextual dictation (PRD §4.8.1), and downstream tasks S3/S4/S5/S6.
**Use Case**: Start in the Pi editor → the client reserves the native session, keeps the lease alive, surfaces each accepted final as an offer (S4 verifies+applies, then ACKs), and on stop/loss ends cleanly with a warning + recovery hint — never guessing, never re-sending.
**User Journey**: Start → `editor-start` (id generated first) → `starting` → `listening` (context seeded?) → `final` offers applied+ACKed one at a time → Stop → `finishing` → `ended` → status cleared. Any anomaly → immediate local revoke + visible warning (`Dictation stopped … voicectl recover <id>`).
**Pain Points Addressed**: no shipped client exists (S1 lands only the seam + mock); the landed daemon native v1 (P1.M1.T3/T4) is unreachable from the editor until this lands. The PRD's failure law (never retry a possibly-applied edit; never fall back to typing) is enforced in code.

## Why

- **PRD §4.8.1 B mandates the client side**: enforce byte limits "while reading, before unbounded buffering"; reject invalid UTF-8/malformed/invalid types/oversized/unsupported before arming; ping/lease/ACK/start/write deadlines; "Clients never insert duplicate, skipped, stale, or out-of-generation offers"; "invalidates locally first, warns, and abandons delivery, never retries"; "Clients close on expired deadline"; "EOF, client failure, or expired lease is loss, never permission to send text anywhere else."
- **The daemon peer is landed** (`editor_protocol.py`, `editor_session.py`, daemon.py T4.S7 dispatch) and the **cross-language oracle exists** (`tests/fixtures/editor_v1.json` — its docstring names this task as a consumer). The TS client is the missing piece.
- **S1's seam is explicitly waiting**: S1's `runtime.ts` leaves "the real `node:net` implementation + native protocol" to S2; its action stubs report "no session" until S2 wires them.
- **Stock non-JIT compatibility is a gate** (`architecture/editor_apis.md`): stock Pi/Pi-Bolt run extensions interpreted via jiti — no build step, built-ins only; `node:net`+XDG already proven in the lab extension.

## What

New modules + one wiring module + tests + docs. Pure protocol first (vector-pinned), then the state machine against a fake server/fake clock, then the real transport, then the action wiring — all fail-closed, all hermetic.

### Success Criteria

- [ ] `protocol.ts` passes all 69 applicable shared-vector cases (request/event/truncate/frame) and asserts constants === fixture.
- [ ] `FrameSplitter` is bytes-only: `frame.invalid-utf8` emits `fffe7b` verbatim (strict decode is the client's job); oversize ⇒ `frame-too-large` + resync; EOF with partial buffer ⇒ `eof`.
- [ ] `NativeSessionClient`: one outstanding offer; ack-only-outstanding; 2 s ping / 6 s lease / 30 s start cap / 5 s ACK / 2 s write cap — each proven via the fake clock.
- [ ] Fail-closed laws pinned by tests (malformed, unknown event, wrong seq, final outside Listening, duplicate final, ack(wrong seq)=false, EOF mid-start, lease/ACK/start expiry, busy/unsupported reject, stop/cancel during startup, late final after cancel, racing terminals idempotent, write-cap expiry, invalid UTF-8).
- [ ] No reconnect/retry/replay/backoff/typing/clipboard vocabulary in the client modules (grep).
- [ ] Node built-ins only; `tsc --noEmit` clean; S1's `EditorRuntime`/`MockRuntime`/`xdgControlSocketPath` byte-identical.
- [ ] `index.ts` change limited to one import/registration line (or documented for S5 if S1 hasn't landed).
- [ ] README "Native session client" + `docs/client-api.md` (Mode A) document daemon/protocol, prerequisites, no automatic fallback.
- [ ] `timeout 180 npm test` green; `timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol_vectors.py -q` green; `git status` shows only `integrations/pi/**`.

## All Needed Context

### Context Completeness Check

_Pass._ The full v1 frame table (PRD §4.8.1 B + the landed module's dispatch doc), the exact validators/schemas/precedence/enums/constants (file:line), the 87-case oracle's shape and the **verbatim frame-vector semantics** (incl. the bytes-only/invalid-UTF-8 pass-through law), the failure law, the stock-runtime constraints, S1's seam, the module/test design, and the S3/S4/S5/S6 handoff are all below + in the research note.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S2/research/pi_native_client.md
  why: "§1 S1-vs-S2 boundary (+S6). §2 the wire contract (frame table, validation precedence, timers, failure law).
        §3 the oracle — incl. the VERBATIM frame-vector semantics (bytes-only splitter; eof / frame-too-large
        vocabulary; invalid-utf8 passes through). §4 stock-runtime gate. §5 module design. §6 docs. §7 scope."
  section: "§2, §3, §5 are load-bearing."
- file: voice_typing/editor_protocol.py   # THE PEER — mirror exactly (read-only)
  why: "MAX_FRAME_BYTES :81; PROTOCOL_VERSION/MAX_CONTEXT_BYTES/MAX_FINAL_TEXT_BYTES :172-175; enums :178-203;
        _REQUEST_SPECS/_EVENT_SPECS + validate_request/validate_event precedence (:310-452); timers :454-458;
        FrameReader semantics in the module docstring ('Strict UTF-8 decoding is the HANDLER's job: this module is
        bytes-only'); MESSAGE LIFECYCLE wire order (starting→listening→final…→finishing→ended)."
  critical: "TS validators must match EXACTLY (closed key sets; shape→version→size; int-not-bool; UUIDv4; byte caps).
             The TS splitter must be BYTES-ONLY like FrameReader — do NOT decode/validate UTF-8 inside it."
- file: tests/fixtures/editor_v1.json   # THE ORACLE (read-only)
  why: "87 cases: request 34 / event 22 / pad 18 / truncate 8 / frame 5. Shapes: request+event {frame, expect:{ok|
        error}}; truncate {text,max_bytes,expect}; frame {wire_hex, expect:{frames_hex, errors}}. Frame errors are
        exactly 'eof' and 'frame-too-large'; frame.invalid-utf8 expects the raw bytes emitted as-is. Runner to mirror:
        tests/test_editor_protocol_vectors.py (per-kind iteration + constants self-check)."
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S1/PRP.md   # THE SIBLING CONTRACT (S1, parallel "Implementing")
  why: "S1 ships runtime.ts: `EditorRuntime { connect(): Promise<void>; send(frame): void; onEvent(cb): void;
        close(): void }` + `xdgControlSocketPath()` + `MockRuntime`; index.ts voice-start/stop/cancel callables with a
        'no session' stub ('S2 wires them'); editor.ts VoiceEditor. S1's Integration Points: S2 'implements the real
        EditorRuntime (node:net over the XDG socket) + wires the voice-start/stop/cancel callables to the native v1
        session … on the seam shipped here.'"
  critical: "At research time integrations/pi/ held ONLY node_modules (S1 mid-flight; no .ts yet). Build the NEW
             modules standalone against S1's DECLARED names; coordinate the single index.ts line; never rewrite S1."
- docfile: plan/009_ef3b49b0fc0d/architecture/editor_apis.md   # the stock non-JIT gate (item RESEARCH NOTE)
  why: "Stock Pi + Pi-Bolt (JIT off) interpret extensions via jiti: no build step, Node built-ins only, public package
        resolution; fail closed on unsupported APIs. Lab precedent: .pi/extensions/voice-editor.ts:46-48 (node:net + XDG)."
- file: PRD.md   # §4.8.1 B (wire protocol v1), §4.8.1 C (target validity/warnings — S3/S4; S2 provides callbacks +
                 # 'no fallback'), §4.8.1 D (Pi boundaries: public APIs only, no clipboard/typing tools),
                 # §4.8.1 E (pi-voice-stt UI references — S6 adapts the indicator/shortcut/cancel-feedback pieces;
                 # S2 exposes the states it renders but builds NO UI).
- file: voice_typing/daemon.py   # T4.S7 dispatch (read-only): first frame cmd=='editor-start' → reserve → owner pump;
                                  # generic protocol otherwise. The client speaks editor-start as the FIRST frame only.
- file: .pi/extensions/voice-editor.ts   # LAB-ONLY reference (XDG path + node:net). Do NOT copy its deferred-claim loop.
```

### Current Codebase tree (relevant slice)

```bash
/home/dustin/projects/voice-typing/
├── integrations/pi/            # S1's (landing in parallel — currently only node_modules/): package.json, index.ts,
│                               #   editor.ts, runtime.ts, README.md, test/*. S2 ADDS to this directory; rewrites nothing.
├── voice_typing/
│   ├── editor_protocol.py      # THE PEER (landed) — the TS client mirrors its validators/constants. READ-ONLY.
│   ├── editor_session.py       # daemon-side session (landed). READ-ONLY.
│   └── daemon.py               # T4.S7 dispatch (landed). READ-ONLY.
├── tests/fixtures/editor_v1.json          # THE ORACLE (87 cases). READ-ONLY.
└── tests/test_editor_protocol_vectors.py  # the Python runner — mirror its iteration. READ-ONLY.
# Lab files (.pi/extensions/voice-editor.ts, voice_typing/pi_editor.py, tests/pi_seam_*): LAB-ONLY, untouched.
```

### Desired Codebase tree with files to be added

```bash
integrations/pi/
├── protocol.ts          # NEW — pure v1 protocol (constants, validators, encodeLine, truncateUtf8, bytes-only
│                        #        FrameSplitter, makeSessionId/isUuidV4). Vector-pinned; no I/O; no decoding.
├── net-transport.ts     # NEW — connectNativeSocket(path) → SocketLike over node:net; bounded writes; bytes passthrough.
├── native-client.ts     # NEW — NativeSessionClient state machine + strict-UTF-8 decode + loss/offer callbacks;
│                        #        injectable transport + clock.
├── session.ts           # NEW — wireVoiceActions(pi, client): Start/Stop/Cancel → client (replaces S1's stub bodies).
├── docs/client-api.md   # NEW — Mode A: the client API + callback contract for S3/S4/S5/S6.
├── README.md            # S1's — ADD "Native session client" (daemon/protocol, prerequisites, NO fallback).
├── index.ts             # S1's — at most one import/registration line for session.ts (coordinate; no restructure).
└── test/
    ├── protocol.test.ts # NEW — replays tests/fixtures/editor_v1.json (request/event/truncate/frame = 69 cases).
    ├── client.test.ts   # NEW — fake server transport + fake clock: happy path + every fail-closed law + every timer.
    └── net-transport.test.ts   # OPTIONAL — node:net server on a tmp XDG dir; connect/line round-trip/close (no daemon).
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — THE SPLITTER IS BYTES-ONLY (mirror FrameReader). Enforce the 32 KiB cap on RAW BYTES, emit frames as
#   Uint8Array WITHOUT decoding (vector frame.invalid-utf8 expects fffe7b passed through verbatim), resync through the
#   newline after an oversize frame (vector frame.oversize.resync → ["frame-too-large","eof"]), and report "eof" when
#   the stream closes with a partial buffer. Strict UTF-8 (TextDecoder fatal:true) happens in the CLIENT's decode step —
#   a decode failure there is a loss. Error vocabulary: exactly "eof" and "frame-too-large".

# CRITICAL #2 — MATCH THE PYTHON VALIDATORS EXACTLY; THE FIXTURE PINS THEM. Closed key sets (unknown ⇒ invalid_request);
#   precedence shape → version → size; strict int (Number.isInteger AND not boolean); UUIDv4 id (canonical
#   123e4567-e89b-42d3-a456-426614174000); context_reason ONLY when context_seeded===false and ∈ {empty,disabled,
#   unavailable}; ended.reason ∈ the 9 END_REASONS; final.text ≤ 4096 UTF-8 BYTES (TextEncoder, not .length);
#   context ≤ 4096 UTF-8 bytes. truncateUtf8 is CODE-POINT aligned (2-byte/4-byte straddle vectors; suffix-keeps-newest).

# CRITICAL #3 — THE ACK HOOK IS THE VERIFIED-EDIT HOOK. ack(seq) is callable ONLY by S4 after a verified native edit;
#   the client rejects any seq ≠ the outstanding offer (returns false, no write), never auto-ACKs, never resends.
#   The 5 s ACK deadline starts at OFFER WRITE; expiry ⇒ loss (delivery_failed-class). No retry.

# CRITICAL #4 — STOP/CANCEL/LOST DISABLE LOCAL DELIVERY IMMEDIATELY (synchronously clear pending onOffer/UI callbacks)
#   BEFORE writing the command; a transport close or abnormal terminal event invalidates not-yet-executed UI callbacks.
#   Terminal transition is IDEMPOTENT under racing stop/loss/exit/EOF — exactly one onEnded/onLoss, ever.

# CRITICAL #5 — NO FALLBACK/RECONNECT/REPLAY/RETRY — ANYWHERE. No typing backends, clipboard, second connection,
#   backoff, or offer resend. Old daemon's {"ok":false,"error":"unknown command: ..."} ⇒ surface "unsupported" (setup
#   error), never retry as a generic command. Grep-pin the absence (Validation L1).

# CRITICAL #6 — STOCK NON-JIT RUNTIME: Node built-ins only (node:net, node:crypto randomUUID, node:fs/path/os,
#   TextEncoder/TextDecoder). Plain TS, jiti-interpretable (no build output to run); `tsc --noEmit` is the type gate.
#   Generate the UUIDv4 id BEFORE connecting (retained/active id ⇒ duplicate_id).

# CRITICAL #7 — INJECTABLE CLOCK + TRANSPORT. All timers via injected {now, setTimeout, clearTimeout}; all I/O via
#   SocketLike. Tests use a fake server + fake clock (advance 2 s ⇒ a ping was written; 6 s no pong ⇒ loss; 5 s no ack
#   ⇒ loss; 30 s no listening ⇒ loss). Never real sleeps.

# CRITICAL #8 — DON'T REWRITE S1'S FILES. Add new modules; keep runtime.ts's EditorRuntime/MockRuntime/
#   xdgControlSocketPath byte-identical; index.ts at most ONE coordinated line. If integrations/pi/ has no .ts yet
#   (S1 mid-flight), create the new modules standalone (they depend only on S1's declared names) and document the line.

# GOTCHA #9 — XDG PATH: reuse S1's xdgControlSocketPath() (or mirror $XDG_RUNTIME_DIR/voice-typing/control.sock;
#   missing/empty ⇒ clear setup error, never /tmp). The socket is owner-only: a busy start is reported as-is (no queue).

# GOTCHA #10 — FULL PATHS + functional `timeout` on EVERY command (AGENTS.md); Node v24.22.0; jiti caches under
#   /tmp/jiti (nuke /tmp/jiti/extensions-* if an edit doesn't take). R.7: no live desktop/clipboard/mic/daemon in tests.
```

## Implementation Blueprint

### Data models and structure

TypeScript, Node built-ins + S1's public seam only.

```ts
// protocol.ts (pure, bytes-only framing)
export const PROTOCOL_VERSION = 1, MAX_FRAME_BYTES = 32768, MAX_CONTEXT_BYTES = 4096, MAX_FINAL_TEXT_BYTES = 4096;
export const PING_INTERVAL_S = 2, LEASE_S = 6, START_CAP_S = 30, ACK_DEADLINE_S = 5, WRITE_CAP_S = 2;
export type ErrorCode = "invalid_request"|"too_large"|"unsupported_version"|"busy"|"duplicate_id";   // + "unsupported" (old daemon)
export type EndReason = "stopped"|"idle"|"cancelled"|"target_lost"|"disconnected"|"timeout"|"delivery_failed"|"load_failed"|"shutdown";
export class ProtocolError extends Error { constructor(public code: ErrorCode, detail?: string) { super(); } }
export function validateRequest(o: unknown): Record<string, unknown>;   // throws ProtocolError
export function validateEvent(o: unknown): Record<string, unknown>;
export function encodeLine(o: unknown): string;                           // throws too_large past 32 KiB incl. "\n"
export function truncateUtf8(text: string, maxBytes: number): string;    // code-point aligned (fixture `truncate` kind)
export class FrameSplitter {                                             // BYTES-ONLY (mirrors FrameReader)
  push(chunk: Uint8Array): { frames: Uint8Array[]; errors: string[] };   // "frame-too-large" + resync; emits raw frames
  close(): { frames: Uint8Array[]; errors: string[] }; }                 // "eof" when a partial buffer remains
export function makeSessionId(): string; export function isUuidV4(s: string): boolean;

// native-client.ts
export interface SocketLike { connect(path: string): Promise<void>; write(line: string): Promise<void>;
  onData(cb: (b: Uint8Array) => void): void; onClose(cb: () => void): void; close(): void; }
export interface Clock { now(): number; setTimeout(fn: () => void, ms: number): unknown; clearTimeout(h: unknown): void; }
export type ClientState = "idle"|"starting"|"listening"|"finishing"|"ended"|"revoked"|"failed";
export interface ClientCallbacks { onListening(i: {contextSeeded: boolean; contextReason?: string}): void;
  onOffer(o: {seq: number; text: string}): void; onFinishing(): void; onEnded(e: {reason: EndReason; recoverable: boolean}): void;
  onLoss(reason: string): void; onRejected(code: ErrorCode | "unsupported"): void; onWarn(msg: string): void; }
export class NativeSessionClient {
  constructor(deps: {transport: SocketLike; clock: Clock; path: string; callbacks: ClientCallbacks});
  start(opts: {context: string}): Promise<void>; stop(): void; cancel(): void; lost(): void;
  ack(seq: number): boolean; close(): void; readonly state: ClientState; readonly id: string; }
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: PREFLIGHT (read-only)
  - Read editor_protocol.py (:81, :172-203, :310-458 + the module docstring's MESSAGE LIFECYCLE) and the fixture's
    top-level + the 5 `frame` cases + sample request/event/truncate cases.
  - Check integrations/pi/: if S1's runtime.ts/index.ts exist, note the exact EditorRuntime/MockRuntime/
    xdgControlSocketPath exports + the stub callable names; else proceed standalone (documented names) and defer
    the index.ts line. EXPECTED: contract understood; no files modified.

Task 1: CREATE protocol.ts + test/protocol.test.ts (TDD — vectors first)
  - test/protocol.test.ts loads ../../../tests/fixtures/editor_v1.json; asserts constants === fixture (version, limits,
    codes); for every `request`/`event` case: validate*(frame) throws {code: expect.error} or returns the frame when
    expect.ok; every `truncate`: truncateUtf8(text,max_bytes) === expect; every `frame`: hex→bytes → push/close →
    frames (hex, sans newline) === frames_hex && errors === errors. `pad` cases: skipped with a note (S4's).
  - Implement protocol.ts to pass ALL 69; FrameSplitter BYTES-ONLY (CRITICAL #1).
  - RUN: cd integrations/pi && timeout 120 npm test -- test/protocol.test.ts → green (log the case count ≥ 69).

Task 2: CREATE native-client.ts + test/client.test.ts (TDD — fake server + fake clock)
  - FakeServerTransport: scriptable replies per written line; records writes; pushes events at will; can EOF; write()
    can hang past the write cap. FakeClock: manual time; advance(ms) fires due timers.
  - Cases: happy path (start→starting→listening→final#1→ack(1)→final#2→stop→finishing→ended{stopped}); ping every
    2 s; lease loss (6 s no pong); ACK loss (5 s); start-cap loss (30 s no listening); malformed JSON; unknown event;
    wrong seq; final while starting (outside Listening); duplicate final; ack(wrong seq) → false + no write; invalid
    UTF-8 frame → loss; EOF mid-start → loss; busy reject; old-daemon unknown-command → onRejected("unsupported");
    stop during startup; cancel clears a pending offer synchronously (before the write); late final after cancel →
    dropped (no onOffer); racing stop+EOF → exactly ONE terminal callback; write-cap expiry → loss.
  - Implement NativeSessionClient (one outstanding offer; next-expected seq; ping timer cleared on invalidation;
    lease renewed per valid pong; start-cap timer; ACK deadline per offer; bounded write; validateEvent on EVERY frame;
    idempotent terminal).
  - RUN: timeout 180 npm test -- test/client.test.ts → green.

Task 3: CREATE net-transport.ts (+ optional test/net-transport.test.ts)
  - connectNativeSocket(path) → SocketLike over node:net.createConnection(path); bytes passthrough to onData; 'close'/
    'error' ⇒ onClose once; write with a 2 s cap via the injected clock. Built-ins only; plain TS.
  - Optional hermetic test: node:net SERVER on a tmp $XDG_RUNTIME_DIR socket — connect / one JSONL line round-trip /
    close. NO daemon.

Task 4: CREATE session.ts (+ the single index.ts line)
  - wireVoiceActions(pi, client): `voice-start` → client.start({context}) (context from an injectable getContext();
    "" is acceptable for S2 — the daemon reports context_seeded=false/empty; S3/S4 refine); `voice-stop` → stop();
    `voice-cancel` → cancel(). Module-level client: created in session_start, closed in session_shutdown (idempotent).
  - index.ts: ONLY the import/registration line replacing S1's stub bodies. If S1 hasn't landed, leave index.ts
    untouched and document the one-liner for S5. DO NOT implement S3's pin/revoke or S4's splice/ack-on-verify.

Task 5: DOCS (Mode A)
  - README.md += "Native session client": v1 protocol summary, limits/timers, prerequisites (daemon with native v1 =
    the P1.M1 build; Node ≥ tested; XDG runtime dir; stock non-JIT jiti OK; built-ins only), and "**No automatic
    fallback**": every loss ends with a visible warning + `voicectl recover <id>` hint; never types/pastes/
    reconnects/replays.
  - docs/client-api.md: NativeSessionClient API + the callback contract for S3/S4/S5/S6 (onOffer → verify → ack;
    revoke → lost()/cancel(); onLoss/onEnded; exactly-once terminal).
  - DO NOT over-claim ("verified on stock Pi" only for what S1's smoke + these hermetic tests prove); don't edit
    S1's compatibility section.

Task 6: VALIDATE — the Validation Loop. No git commit unless directed.
  Message if committed: "P1.M2.T1.S2: TS v1 native-session client for Pi (vector-pinned bytes-only protocol, node:net
  transport, fail-closed state machine, loss/offer callbacks; no fallback)".
```

### Implementation Patterns & Key Details

```typescript
// PATTERN 1 — bytes-only framing, strict decode in the client; any failure ⇒ revoke locally + loss.
onData: (bytes) => { const { frames, errors } = splitter.push(bytes);
  for (const f of frames) { let ev; try { ev = validateEvent(JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(f))); }
                            catch (e) { return this._revoke(`protocol:${e.code ?? "invalid_utf8"}`); } this._dispatch(ev); }
  for (const err of errors) this._revoke(`frame:${err}`); }        // "frame-too-large" etc.

// PATTERN 2 — exactly ONE outstanding offer; ack only for the outstanding seq; 5 s deadline from write time.
private _offer(ev) { if (this._outstanding != null) return this._revoke("final:overlap");
  if (ev.seq !== this._nextSeq) return this._revoke("final:seq");     // next-expected only
  this._outstanding = ev.seq; this._nextSeq++;
  this._ackTimer = this._setTimer(ACK_DEADLINE_S, () => this._revoke("ack:timeout"));
  this.cbs.onOffer({ seq: ev.seq, text: ev.text }); }
ack(seq) { if (seq !== this._outstanding) return false; this._clearTimer(this._ackTimer); this._outstanding = null;
  return this._write({cmd: "applied", id: this.id, seq}); }

// PATTERN 3 — local invalidation precedes the wire; terminal is idempotent.
stop() { if (this._terminal) return; this._disableDelivery(); this._safeWrite({cmd: "stop", id: this.id}); }
private _revoke(reason) { if (this._terminal) return; this._terminal = true; this._disableDelivery(); this._clearTimers();
  this.transport.close(); this.cbs.onLoss(reason); }   // exactly once — Stop/loss/exit/EOF may race; first wins

// ANTI-PATTERN — none of these may appear: reconnect(); retry(); resend(offer); backoff timers; typing/clipboard.
```

### Integration Points

```yaml
UPSTREAM CONSUMED (read-only):
  - voice_typing/editor_protocol.py + editor_session.py + daemon.py T4.S7 — the peer; tests/fixtures/editor_v1.json —
    the oracle; S1's runtime.ts seam (EditorRuntime, xdgControlSocketPath, MockRuntime) + index.ts action callables.

DOWNSTREAM (consumers of THIS task's OUTPUT — the item's OUTPUT line):
  - P1.M2.T1.S3: pins the live Pi target; on invalidation calls client.lost()/cancel(); consumes onListening/onLoss.
  - P1.M2.T1.S4: onOffer → splice/verify (fixture `pad` vectors) → client.ack(seq) ONLY after verification.
  - P1.M2.T1.S5: editor-local actions + opt-in installation polish.
  - P1.M2.T1.S6 (new): adapts pi-voice-stt UI pieces (prompt-border indicator, shortcut/command patterns, cancel
    feedback) to the Starting/Listening/Finishing states THIS client exposes via callbacks. S2 builds NO UI.

PARALLEL — P1.M2.T1.S1 (Implementing): scaffold + wrapper + seam + README compat + smoke. S2 ADDS protocol.ts/
  net-transport.ts/native-client.ts/session.ts/docs + tests; index.ts at most one coordinated line.

UNCHANGED: daemon/, editor_protocol.py, editor_session.py, the fixture, the Python suites, lab files, config.
```

## Validation Loop

> Full paths + functional `timeout` on EVERY command (AGENTS.md). R.7: hermetic only — no live desktop, clipboard,
> mic, daemon, or systemctl. Node v24.22.0. `tsc --noEmit` is the TS type gate.

### Level 1: compiles + built-ins only + no fallback vocabulary (static)

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 120 npx tsc --noEmit -p . && echo "L1 PASS: tsc clean" || echo "L1 FAIL"
node -e "const p=require('./package.json'); if (p.dependencies && Object.keys(p.dependencies).length) { console.error('L1 FAIL: runtime deps', p.dependencies); process.exit(1);} console.log('L1 PASS: no runtime deps')"
# non-relative, non-builtin imports in the S2 modules must be ONLY the public Pi packages:
grep -hoE "from ['\"][^./][^'\"]*['\"]" protocol.ts net-transport.ts native-client.ts session.ts | grep -vE "node:|@earendil-works/pi-" || echo "L1 PASS: built-ins + public Pi imports only"
# FAIL-CLOSED vocabulary absent from the client modules:
! grep -niE "reconnect|retry|replay|backoff|wtype|ydotool|clipboard|wl-copy" protocol.ts net-transport.ts native-client.ts session.ts \
  && echo "L1 PASS: no fallback/retry vocabulary" || echo "L1 FAIL: forbidden vocabulary found"
# S1's seam untouched:
git diff --stat -- runtime.ts editor.ts | tail -3   # expect runtime.ts/editor.ts absent from the diff (or unchanged)
```

### Level 2: vector parity + the state-machine suite (the contract)

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 180 npm test -- test/protocol.test.ts      # ALL 69 applicable vectors + constants self-check
timeout 180 npm test -- test/client.test.ts        # every fail-closed law + timers via the fake clock
timeout 300 npm test                               # the whole package (incl. S1's wrapper tests if landed)
# Expected: all green; protocol.test.ts reports ≥ 69 vector cases exercised.
```

### Level 3: the oracle stays consistent (Python side untouched + green)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol_vectors.py -q   # green (fixture read-only)
git status --short tests/fixtures/editor_v1.json                                  # expect: no changes
```

### Level 4: real socket smoke over an isolated XDG runtime dir (no daemon)

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 60 env XDG_RUNTIME_DIR="$(mktemp -d)" npm test -- test/net-transport.test.ts
# A node:net SERVER on the tmp socket asserts connect / one JSONL line round-trip / close — proves the real transport
# with built-ins only. NO daemon, NO desktop. (Optional if folded into client.test.ts — never spin a real daemon.)
```

### Level 5: scope guard

```bash
cd /home/dustin/projects/voice-typing && git status --short | grep -vE 'integrations/pi/' || echo "(only integrations/pi/**)"
# Expected: ONLY integrations/pi/** (new files + the minimal index.ts/README additions). NO voice_typing/, NO tests/
# (Python), NO tests/fixtures/, NO lab files. (S1's parallel work also shows under integrations/pi/ — coordinate.)
```

## Final Validation Checklist

### Technical Validation
- [ ] `tsc --noEmit` clean; Node built-ins only; no runtime npm deps; S1's `runtime.ts`/`editor.ts` byte-identical.
- [ ] `protocol.test.ts` passes all 69 applicable shared vectors and asserts constants === fixture; splitter is bytes-only (`fffe7b` passes through; `frame-too-large`+resync; `eof`).
- [ ] `client.test.ts` passes every fail-closed law + each timer (2 s / 6 s / 30 s / 5 s / 2 s) via the fake clock + fake server.
- [ ] Python vector suite still green; the fixture unchanged.
- [ ] Real-transport hermetic round-trip (node:net server on a tmp XDG dir) passes, if included.
- [ ] Only `integrations/pi/**` changed.

### Feature Validation
- [ ] v1 Start/events with byte-bounded framing; one outstanding offer; ack-only-outstanding (the verified-edit hook).
- [ ] Fail-closed on malformed/unexpected frame, wrong seq, final outside Listening/Finishing, invalid UTF-8, late task/EOF, lease/ACK/start timeout, write ambiguity — revoke locally first; no fallback/reconnect/replay.
- [ ] stop/cancel/lost disable delivery before the wire; terminal transition idempotent under races.
- [ ] Old-daemon unknown-command ⇒ `unsupported`; busy reported as-is.
- [ ] Loss/offer callbacks exposed for S3/S4/S5/S6; the `voice-*` stubs wired to the client.

### Code Quality Validation
- [ ] Pure bytes-only protocol module (no I/O, no decoding) separate from transport and state machine; injectable clock/transport everywhere.
- [ ] Mirrors the Python validators exactly — pinned by the shared oracle.
- [ ] Public Pi imports only; plain TS (jiti-compatible, no build step).

### Documentation & Deployment
- [ ] README "Native session client": daemon/protocol, runtime prerequisites, **no automatic fallback**.
- [ ] `docs/client-api.md`: the API + callback contract for S3/S4/S5/S6.
- [ ] No new env vars; no daemon/config changes; nothing over-claimed.

---

## Anti-Patterns to Avoid

- ❌ Don't decode or validate UTF-8 inside the splitter (vector `frame.invalid-utf8` requires raw pass-through); don't JSON.parse before the 32 KiB raw-byte cap.
- ❌ Don't ACK before S4's verification, auto-ACK, resend an offer, or accept a non-outstanding seq — exactly-once.
- ❌ Don't reconnect, retry, replay, backoff, or fall back to typing/clipboard/a second connection on any loss.
- ❌ Don't let the client's validators drift from `editor_protocol.py` — the shared fixture is the arbiter (closed key sets; shape→version→size; int-not-bool; UUIDv4; byte-not-length caps).
- ❌ Don't use real timers/sleeps, a real daemon, or the live desktop in tests (R.7) — fake server + fake clock + shared vectors only.
- ❌ Don't rewrite S1's `editor.ts`/`runtime.ts`/`index.ts` structure; don't implement S3's pin/revoke, S4's splice/pad logic, or S6's UI — expose the hooks/states only.
- ❌ Don't add npm runtime dependencies, a build step, private/checkout-relative imports, or a guessed `/tmp` socket path.
- ❌ Don't treat an old daemon's unknown-command reply as retryable — it's `unsupported` (setup error).
- ❌ Don't run pytest/npm/node without `timeout` or with bare aliases (AGENTS.md); don't touch the fixture, the daemon, or the lab files.

---

## Confidence Score

**8/10** — the wire contract is fully pinned (PRD §4.8.1 B verbatim + the landed `editor_protocol.py` with line numbers + the 87-case oracle whose docstring names this task), the frame-vector semantics are read verbatim (bytes-only splitter; `eof`/`frame-too-large`; invalid-UTF-8 pass-through), the failure law and every deadline are explicit, S1's seam names are quoted from its PRP, and the module/test design is concrete with a fake-server/fake-clock matrix. The −2: (1) `integrations/pi/` has no `.ts` files yet (S1 mid-implementation) — the new modules are designed standalone against S1's declared names, but the single `index.ts` wiring line is a coordination point that may land as a documented handoff to S5; (2) the stock non-JIT runtime's exact `node:net` + `randomUUID` behavior under jiti is inferred from the lab precedent + S1's smoke scope rather than re-proven here — the PRP keeps the real-transport check hermetic and built-ins-only, and S3/S4's PTY qualification exercises it end-to-end on both binaries.

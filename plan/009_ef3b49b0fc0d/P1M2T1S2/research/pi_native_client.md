# Research — P1.M2.T1.S2: Connect the Pi client to the native session

> Re-verified at HEAD. Sources: `voice_typing/editor_protocol.py` (the landed peer — P1.M1.T3.S2/S3),
> `voice_typing/daemon.py` (T4.S7 dispatch), `tests/fixtures/editor_v1.json` (87-case oracle),
> PRD §4.8.1 B/C/D/E, and the sibling contract `plan/009_ef3b49b0fc0d/P1M2T1S1/PRP.md`.
> `integrations/pi/` currently holds ONLY `node_modules` (S1 mid-implementation; no `.ts` files yet).

## 1. Boundary (S1 ships the seam; S2 = this task ships the client)

S1 (`P1M2T1S1`, "Implementing") creates `integrations/pi/{package.json,index.ts,editor.ts,runtime.ts,
README.md,test/*}`:
- `runtime.ts`: **`EditorRuntime` interface** (`connect(): Promise<void>; send(frame): void; onEvent(cb):
  void; close(): void`) + `xdgControlSocketPath()` + a **`MockRuntime`**. S1's PRP: "The real
  `node:net` implementation + native protocol is P1.M2.T1.S2 — leave a clearly marked seam, not a
  half-implementation."
- `index.ts`: idempotent mount + `voice-start/stop/cancel` commands calling ONE shared set of
  editor-local callables with a "no session" stub ("S2 wires them to the native session").
- `editor.ts`: `VoiceEditor extends CustomEditor` (the mounted wrapper).

**S2 (this task) owns**: the independent TS v1 client — pure protocol module (vector-pinned), the
real `node:net` transport, the `NativeSessionClient` state machine (Start/events, bounds, ping,
deadlines, stop/cancel/lost, verified-edit ACK hook), and the **loss/offer callbacks** S3/S4/S5
consume. S2 does NOT own: target pinning/revoke-on-editor-events (S3), splice/verify (S4),
actions/install (S5), or the pi-voice-stt UI adaptation (S6 — new; PRD §4.8.1 E). S2 must not
rewrite S1's files; new modules only, plus at most a single coordinated wiring line in `index.ts`.

## 2. The wire contract (PRD §4.8.1 B + `editor_protocol.py`)

Transport: owner-only Unix socket `$XDG_RUNTIME_DIR/voice-typing/control.sock` (missing runtime dir ⇒
clear setup error, never `/tmp`). UTF-8 newline-delimited JSON; **32 KiB per frame INCLUDING the
newline** (`MAX_FRAME_BYTES = 32768`, :81), enforced on RAW BYTES while reading, before any unbounded
buffering. A connection becomes the native owner iff its FIRST frame is `{"cmd":"editor-start",…}`
(daemon.py T4.S7); every other first frame stays the generic one-reply-per-line voicectl protocol.

| Dir | Frame | Notes |
|---|---|---|
| C→D first | `{"cmd":"editor-start","version":1,"id":"<UUIDv4>","context":"..."}` | id generated+remembered BEFORE connecting; context ≤ 4096 UTF-8 bytes; CLOSED schema |
| D→C | `{"ok":true,"event":"starting","id":…}` | reservation acquired. Failure: `{"ok":false,"error":code}` + EOF — codes `invalid_request, too_large, unsupported_version, busy, duplicate_id`; an OLD daemon replies `{"ok":false,"error":"unknown command: ..."}` ⇒ **unsupported** |
| D→C | `{"event":"listening","id":…,"context_seeded":bool[,"context_reason":…]}` | reason ∈ {empty,disabled,unavailable} ONLY when unseeded; precedes any final |
| C→D / D→C | `{"cmd":"ping","id":…}` / `{"event":"pong","id":…}` | ping every **2 s** while reserved (incl. load+drain); each valid pong renews the **6 s** lease; none after local invalidation |
| D→C | `{"event":"final","id":…,"seq":1,"text":"..."}` | cleaned text; seq from 1, monotonic; ONE outstanding; text ≤ 4096 UTF-8 bytes |
| C→D | `{"cmd":"applied","id":…,"seq":1}` | ONLY after the editor verified its edit + caret (S4) |
| C→D | `{"cmd":"stop"|"cancel"|"lost","id":…}` | stop drains (editor stays sink); cancel invalidates+aborts; lost invalidates + drains to recovery only |
| D→C | `{"event":"finishing","id":…}` | after graceful stop (incl. idle auto-stop); ordered BEFORE any final accepted during the drain |
| D→C | `{"event":"ended","id":…,"reason":…,"recoverable":bool}` | LAST frame then EOF. reason ∈ {stopped, idle, cancelled, target_lost, disconnected, timeout, delivery_failed, load_failed, shutdown} |

Validation (mirror `validate_request`/`validate_event`, :310-452): closed key sets (unknown ⇒
`invalid_request`); precedence **shape → version → size**; `type(x) is int` (JSON `1.0`/`true` are
NOT ints — in TS: `Number.isInteger(v) && typeof v !== "boolean"`); UUIDv4 `id`; `context_reason`
only when `context_seeded === false`; byte caps via `TextEncoder` (not `.length`).

Timers (client-side): ping 2 s; lease 6 s (client also treats >6 s without a valid pong as loss);
start cap 30 s to `listening`; ACK deadline 5 s from OFFER WRITE; write cap 2 s per whole line;
monotonic time (injectable).

Failure law: malformed/unexpected frame, wrong seq, final outside Listening/Finishing, lease/ACK/
start timeout, late task/EOF, write ambiguity ⇒ **revoke locally first**, warn, abandon — **never
retry**. Cancel/lost disable local delivery IMMEDIATELY (before the transport processes them); a
close or abnormal terminal event invalidates not-yet-executed UI callbacks; terminal transition is
idempotent under racing stop/loss/exit/EOF. **No fallback** (no typing, clipboard, second
connection, reconnect, replay).

## 3. The oracle `tests/fixtures/editor_v1.json` — 87 cases (verified)

`version=1`; `limits={frame_bytes:32768, context_bytes:4096, final_text_bytes:4096}`; `codes` (5
error / 9 end_reason / 3 context_reason); `pad_tables`; canonical `id=123e4567-e89b-42d3-a456-426614174000`.
Kinds: **request 34**, **event 22** (`{name,kind,frame,expect:{ok:true}|{ok:false,error}}`), **pad 18**
(S4's), **truncate 8** (`{text,max_bytes,expect}` — code-point-aligned UTF-8; incl. 2-byte/4-byte
straddle cut/fit, CJK, suffix-keeps-newest), **frame 5** (`{wire_hex, expect:{frames_hex, errors}}`).

**Frame-vector semantics (verbatim, load-bearing for the TS splitter):**
- `frame.split.001`: one frame split across reads → 1 frame, `errors:["eof"]` at EOF with empty buffer.
- `frame.coalesced.handoff`: two frames in one chunk → 2 frames, `["eof"]`.
- `frame.oversize.resync`: an oversize frame → NO frame, `["frame-too-large","eof"]` — the reader
  RESYNCS by consuming through the newline (one error per bad frame).
- `frame.invalid-utf8`: wire `fffe7b` + a valid frame → the invalid bytes are emitted AS-IS
  (`frames_hex:["fffe7b", <valid>]`), `errors:["eof"]` — **the splitter is BYTES-ONLY: it does NOT
  validate UTF-8**; strict decode is the HANDLER's (client's) job. TS `FrameSplitter` must therefore
  pass raw byte frames through and the client must `TextDecoder(fatal)` them and treat a decode
  failure as loss. (Python docstring: "Strict UTF-8 decoding is the HANDLER's job: this module is
  bytes-only so a decode failure never corrupts the handoff buffer.")
- `frame.partial-eof`: bytes without a newline then EOF → no frames, `["eof"]`.
Error vocabulary: exactly `eof` and `frame-too-large`.

## 4. Stock non-JIT runtime gate (architecture/editor_apis.md)

Stock Pi 1.7.0 + stock Pi-Bolt 1.7.0 (JIT off) interpret extensions via **jiti** ⇒ plain TS, no
build step, Node **built-ins only**: `node:net` (Unix socket), `node:crypto` (`randomUUID`), `node:fs`
(read the vectors in tests), `node:path`/`node:os` (XDG), `TextDecoder`/`TextEncoder` (strict UTF-8
+ byte lengths), timers via injectable `setTimeout`/`clearTimeout` + monotonic `performance.now()`.
The lab extension `.pi/extensions/voice-editor.ts:46-48` already uses `node:net` + the XDG path under
jiti — precedent. Generate the UUIDv4 id BEFORE connecting (a retained/active id ⇒ `duplicate_id`).

## 5. Design (modules S3/S4/S5 consume)

- **`protocol.ts`** (pure, no I/O): constants; `validateRequest`, `validateEvent` (throw
  `ProtocolError{code}`); `encodeLine` (≤ 32 KiB incl. newline else `too_large`); `truncateUtf8`
  (code-point aligned); **`FrameSplitter` — BYTES-ONLY** (32 KiB cap on raw bytes → `frame-too-large`
  + resync-through-newline; `eof` when closed with a partial buffer; frames emitted as `Uint8Array`
  — NOT decoded); `makeSessionId`, `isUuidV4`.
- **`native-client.ts`**: `NativeSessionClient` with injected `SocketLike` + `Clock`; states
  `idle→starting→listening→finishing→ended` + terminal `revoked`/`failed`; one outstanding offer;
  `ack(seq)` only for the outstanding seq (S4's verified-edit hook); ping/lease/start-cap/ACK/write
  timers; callbacks `onListening`, `onOffer`, `onFinishing`, `onEnded`, `onLoss`, `onRejected`,
  `onWarn`. Decode step: `TextDecoder("utf-8",{fatal:true})` per frame → on failure `revoke(loss)`.
- **`net-transport.ts`**: `connectNativeSocket(path)` → `SocketLike` over `node:net.createConnection`
  (bounded write w/ 2 s cap; `connect`/`data`/`close`/`error`; bytes passthrough).
- **`session.ts`**: `wireVoiceActions(pi, client)` — Start/Stop/Cancel → client; module-level client
  lifecycle (`session_start` create, `session_shutdown` close). `index.ts`: at most one import/registration
  line (coordinate with S1; if S1 hasn't landed, document the line for S5).
- Tests: `protocol.test.ts` replays all applicable vectors (request/event/truncate/frame = **69**;
  pad passthrough optional) + asserts constants === fixture; `client.test.ts` fake server + fake clock
  (every fail-closed law + every timer); optional `net-transport.test.ts` (node:net server on a tmp
  XDG dir — no daemon).

## 6. Docs (Mode A)

`integrations/pi/README.md` += "Native session client" (daemon/protocol, runtime prerequisites,
**no automatic fallback** — every loss ends with a visible warning + `voicectl recover <id>` hint;
never types/pastes/reconnects/replays). `integrations/pi/docs/client-api.md` — the API + callback
contract for S3/S4/S5.

## 7. Scope

- S1 (parallel): scaffold/wrapper/seam/README-compat/smoke — add, don't rewrite.
- S3: pin/revoke → calls `lost()`/`cancel()`; S4: `onOffer`→verify→`ack(seq)` (uses `pad` vectors);
  S5: actions/install; **S6 (new)**: pi-voice-stt UI adaptation (prompt-border indicator etc.) — S2's
  callbacks (`onListening`/`onFinishing`/`onLoss`) are the states S6's UI renders; S2 builds NO UI.
- UNCHANGED: daemon/, `editor_protocol.py`, `editor_session.py`, the fixture, Python suites, lab files.

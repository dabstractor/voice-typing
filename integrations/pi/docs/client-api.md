# NativeSessionClient — the API + callback contract (P1.M2.T1.S2)

The editor-side client for the daemon's native v1 protocol (PRD §4.8.1 B). This document
is the handoff contract for P1.M2.T1.S3 (pin+revoke), S4 (splice/verify → ack), S5
(actions/install), and S6 (UI adaptation). Everything here is proven by
`test/client.test.ts` (fake server + fake clock) and the shared vector suite
(`test/protocol.test.ts` over `tests/fixtures/editor_v1.json`).

## Construction & lifecycle

```ts
import { NativeSessionClient } from "./native-client.ts";
import { connectNativeSocket } from "./net-transport.ts";
import { xdgControlSocketPath } from "./runtime.ts";

const client = new NativeSessionClient({
	transport: connectNativeSocket(xdgControlSocketPath()), // any SocketLike; fakes in tests
	clock: myClock, // { now, setTimeout, clearTimeout } — injectable, no real timers needed
	path: xdgControlSocketPath(),
	callbacks: myCallbacks,
});
```

`integrations/pi/session.ts` owns the module-level client for the extension: created in
`session_start` (`ensureVoiceClient()` — construct only, **lazy connect on first start**),
released in `session_shutdown` (`releaseVoiceClient()`), both idempotent. A terminal
client is never reused: the next `voice-start` builds a fresh lifetime.

## API

| Member | Contract |
|---|---|
| `start({context, vocabularyProfile?}) : Promise<void>` | Reserve the session: connect (UUIDv4 id generated FIRST), write the v1 `editor-start`, arm ping/lease/start-cap. NEVER rejects — failures surface via `onLoss`/`onRejected`. Context is clamped to 4 KiB UTF-8 code-point-safely. `vocabularyProfile` (a non-empty string) rides the frame's `vocabulary_profile` key ONLY when set — a default frame stays byte-identical (P1.M4.T5.S2); an old daemon (pre-P1.M4.T3) answers `invalid_request` to a frame carrying it, which is a documented LOSS (no retry without the field). Valid from `idle` only; otherwise an `onWarn` and no-op. |
| `stop()` | Graceful stop (§4.8.1 "stop drains, retaining the editor as sink"): writes `stop` and enters `finishing` WITHOUT disabling local delivery — the outstanding offer keeps its ACK window and valid next-seq drain offers (incl. server-initiated `finishing`) keep surfacing while the target stays valid (the DAEMON admits them; the client never counts). Ends with `ended{reason:"stopped"}` after the verified splice ACKs. Idempotent while finishing; no-op when idle/terminal. |
| `cancel()` | Invalidates local delivery FIRST — synchronously clearing the outstanding offer (a racing `ack()` returns false) — then writes `cancel`. Also while finishing (i.e. after a Stop): invalidation precedes the wire and writes AT MOST ONE terminal frame per session; delivery never reopens. The pending utterance is discarded; late finals drop. |
| `lost()` | Same shape with `lost` — call when the live target is invalidated (S3); also valid while finishing (after a Stop) with the same one-shot escalation law. Loss is loss, never permission to send text anywhere else. |
| `ack(seq) : boolean` | **THE VERIFIED-EDIT HOOK** — S4 calls this ONLY after a verified native edit of THE outstanding offer. `false` (and NO wire write) for any other seq or a disabled/terminal session. Never auto-ACKs; never resends. |
| `close()` | Local release (shutdown). Idempotent, terminal-safe, fires NO callback. |
| `state` | `idle → starting → listening → finishing → ended`, terminal `revoked` (loss) / `failed` (setup reject). |
| `id` | THIS session's UUIDv4 — quote it in `voicectl recover <id>` hints. |

### The optional `vocabulary_profile` field

`start({vocabularyProfile})` takes a profile name from `voicectl vocab list`,
`default`, or `off` (`off` = this session runs with no vocabulary). The key is sent
verbatim AFTER TRIM — the extension option is trimmed in `index.ts` (`" linux "` rides
as `linux`; a non-string, empty, or whitespace-only value is ignored with ONE warning
and dictation keeps working — the client itself only gates on a non-empty string).
Daemon-side
precedence: an explicit `voicectl --vocab` beats `vocabulary_profile`, which beats
the saved `voicectl vocab use` selection — but `--vocab` is not accepted on native
editor sessions at all, so this field IS the per-session route there. Daemon-version
behavior (a daemon older than P1.M4.T3 answers `invalid_request` to a frame carrying
the key — a documented loss, never retried without the field) is on the `start(...)`
row above; the frame-shape law is rule 7. The editor-side settings are documented in
`integrations/neovim/README.md` and `integrations/pi/README.md`.

## Callbacks (exactly-once semantics; the S3/S4/S5/S6 surface)

| Callback | When | Consumer |
|---|---|---|
| `onListening({contextSeeded, contextReason?})` | the arm committed (start budget spent) | S6 renders the listening indicator |
| `onOffer({seq, text})` | ONE outstanding validated final; never twice without an ack; never after cancel/lost/terminal — a graceful Stop KEEPS delivering (the daemon's drain offer surfaces here) | **S4**: splice/verify (the fixture `pad` vectors) → `client.ack(seq)` ONLY after a verified edit |
| `onFinishing()` | the daemon entered the drain | S6 indicator |
| `onEnded({reason, recoverable})` | the daemon's clean `ended` (LAST event; EOF follows) | S6 teardown; the daemon's end frame is authoritative: `shutdown` never shows a `voicectl recover` command and never claims the words were unapplied; `target_lost` explains that dictation stopped and to start dictation again; the `voicectl recover <id>` hint follows only `recoverable` |
| `onLoss(reason)` | ANY local invalidation: `lease:timeout`, `ack:timeout`, `start:timeout`, `write:expired`/`write:error`, malformed JSON, unknown/unexpected frame, wrong seq, final outside Listening/Finishing, `invalid_utf8`, `frame:frame-too-large`, `eof`, `connect:…`, `event:id-mismatch` | S3 un-pins the target; the UI shows the visible warning. Fires EXACTLY once — timers/delivery/transport are already dead when it runs |
| `onRejected(code)` | setup rejects — `busy`/`duplicate_id` as-is, `unsupported` for an old daemon's `unknown command` reply | S5: a setup notice, never a retry |
| `onWarn(msg)` | non-fatal notices (e.g. an ignored second `start`) | S5/S6 |

## The laws (pinned by tests — do not regress them)

1. **Fail closed.** Any anomaly ⇒ revoke locally FIRST (timers cleared, delivery disabled,
   transport closed, synchronously), then exactly ONE terminal callback. Racing
   stop/loss/EOF/ended: first wins, exactly one `onEnded`/`onLoss` ever.
2. **Local invalidation precedes the wire.** `cancel()`/`lost()` disable delivery BEFORE writing the command — also while finishing (after a Stop) — with at most ONE cancel/lost frame per session; a racing `listening` (arm committed before the daemon read the stop) is accepted but never re-engages a finishing client. `stop()` is GRACEFUL: it does NOT disable delivery — the outstanding offer keeps its ACK window and valid next-seq drain offers keep surfacing while the target stays valid (the daemon admits the drain utterance; the client never counts). A stop-family intent that races the start is parked and applied IN ORDER after the editor-start write — `stop`/`cancel`/`lost` is NEVER the first physical frame (the daemon classifies the owner route by frame #1).
3. **Exactly ONE outstanding offer; next-expected seq only.** No duplicate, skipped,
   stale, or out-of-generation offers — an overlap or gap is a loss.
4. **No fallback/reconnect/replay/retry** — no typing/clipboard, no second connection, no
   backoff, no offer resend. The vocabulary is grep-pinned in the validation loop.
5. **Bounded everything.** 32 KiB frames (raw bytes, BEFORE parse); 4 KiB context/final
   text; 2 s pings; 6 s lease; 30 s start cap; 5 s ACK; 2 s writes.
6. **Bytes-only framing; strict decode in the client.** The splitter never decodes
   (`frame.invalid-utf8` passes `fffe7b` through verbatim); a fatal-decode failure is a loss.
7. **The default frame is byte-identical; `vocabulary_profile` only when set.** An
   unconfigured `start({context})` writes EXACTLY
   `{"cmd":"editor-start","version":1,"id":"<id>","context":"<ctx>"}\n` (string-
   equality-pinned); the optional key appears ONLY for a non-empty string, appended
   LAST (contract 6 — adapters never widen the default wire).

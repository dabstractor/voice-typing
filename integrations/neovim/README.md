# voice-typing Neovim client (native editor v1 protocol)

**[Mode A — runtime, socket and Lua transport documentation.]** The sibling tasks
(P1.M2.T2.S2–S5) build the Insert-mode target pinning, byte-exact edit + ACK, actions
and UI on the interfaces documented here.

## Compatibility & prerequisites

- **Neovim ≥ 0.12** — verified live on **nvim v0.12.6** (LuaJIT 2.1). No plugin manager
  is required: drop this tree on your `runtimepath` (the `lua/` layout is standard), or
  run the headless test suite directly (see below).
- **The voice-typing daemon must be running** and listening on its owner-only control
  socket at `$XDG_RUNTIME_DIR/voice-typing/control.sock` (same user session as nvim).
- **`XDG_RUNTIME_DIR` must be set.** `socket_path()` returns a clear setup error when it
  is unset/empty — the client **never guesses `/tmp`** or any other fallback path (PRD
  §4.8.1 D).
- No compositor/display dependency exists in the editor path: the client is a plain
  `vim.uv` (libuv) Unix pipe + `vim.schedule`'d UI callbacks — portable to any nvim UI
  (terminal, GUI, remote).

## The wire (protocol v1, PRD §4.8.1 B)

One connection per dictation session. The client's **first frame** is the
`editor-start` request (`{"cmd":"editor-start","version":1,"id":"<uuidv4>","context":"<newest ≤4 KiB>"}`),
then newline-framed JSON both ways. Frames are bounded at **32 KiB including the
newline**; the byte-level splitter (bytes-only, never decodes) resyncs past an oversize
frame and surfaces strict `eof`/`frame-too-large` errors. Strict UTF-8 decoding is the
client's job (`vim.json.decode` is strict — invalid bytes are a **loss**, never a
crash). The shared cross-language vectors (`tests/fixtures/editor_v1.json`, 69
transport-applicable cases) are replayed by `tests/vectors.lua` — a divergence from the
Python/TypeScript peers is a NAMED failing vector.

## The client state machine

`idle → connecting → starting → listening → finishing → terminal (ended | lost | failed)`
— **one session per client lifetime** (a second `start()` is ignored and returns false).

```lua
local vt = require("voice_typing")
local path = assert(vt.socket_path())
local client = vt.client.new({
  transport_factory = function() return vt.transport.new() end,
  path = path,
  callbacks = { --[[ the table below ]] },
})
client:start(context_text)  -- reserves the session (id generated BEFORE connecting)
```

### Lua transport callbacks (`callbacks`)

| callback | fires when | contract |
|---|---|---|
| `on_state(state)` | every state transition (`connecting`, `starting`, `listening`, `finishing`, `ended`, `lost`, `failed`) | UI phase feed (S5 indicator). |
| `on_listening(context_seeded, context_reason)` | the daemon committed the arm (start budget spent either way) | `context_reason` (`empty`/`disabled`/`unavailable`) is present only when `context_seeded == false`. |
| `on_offer({seq, text})` | a verified-shape final arrived | **ONE outstanding offer at a time.** S3 splices + verifies, then `client:ack(seq)`. Never fired twice without an ack; never after stop/cancel/lost. |
| `on_finishing()` | the daemon entered the drain (stop accepted) | ordered before any drain finals. |
| `on_ended(reason, recoverable)` | the daemon's clean `ended` (LAST event; EOF follows) | fires exactly once. |
| `on_loss(reason)` | lease/start-cap/ACK timeout, EOF, invalid frame/UTF-8, write ambiguity | **sticky loss** — terminal, exactly once; the session is never re-established and nothing is ever re-sent. |
| `on_error(code)` | a setup reject: `busy`/`duplicate_id` as-is; `unsupported` for an old daemon's `unknown command` | setup failure, not a delivery loss; never retried. |

Every callback runs inside `vim.schedule` (libuv callbacks never touch `vim.api`) and
carries a captured **local generation** rechecked at execution: a terminal transition
bumps the generation and drops every queued closure, so a late callback can never
mutate a buffer for a dead session.

### Methods (the sibling contract)

| method | contract |
|---|---|
| `client:start(context_text)` | reserve the session; context is clamped to 4 KiB code-point-safely. `false` unless idle. |
| `client:ack(seq)` | **the verified-edit hook (S3)** — accepted ONLY for the outstanding seq (after the verified native edit); writes `{"cmd":"applied",…}`; never auto-ACKs, never resends. Wrong/disabled/terminal ⇒ `false` with NO write. |
| `client:stop()` | graceful drain (editor stays the sink). |
| `client:cancel()` / `client:lost()` | disable local delivery FIRST (outstanding offer dead from that instant; late finals never surface), THEN write the command. |
| `client:close()` | teardown; idempotent; fires no callback; kills queued UI callbacks. |

### Timers (all monotonic, seconds — the daemon peer's values)

| timer | value | law |
|---|---|---|
| ping | every 2 s while reserved (incl. load + drain) | `{"cmd":"ping"}` |
| lease | loss 6 s after the last VALID pong | sticky loss |
| start cap | loss 30 s without `listening` | sticky loss |
| ACK deadline | loss 5 s from the offer (the verified-edit hook did not fire) | sticky loss |
| write cap | at most 2 s per whole encoded line | stalled write ⇒ loss |

All timers go through the injectable `{clock, set_timer, clear_timer}` seam (defaults:
`uv.hrtime` + `uv.new_timer`); the test suite fires them manually on fakes. No fallback,
no reconnect, no resend — an expired deadline is loss, never permission to send text
anywhere else.

## Test suite (hermetic; no daemon, no mic, no model)

```sh
timeout 120 integrations/neovim/tests/run.sh
```

- **Level 1** — `loadfile` syntax on every module (headless nvim = the authoritative LuaJIT parser).
- **Level 2** — the 69-vector replay + the fake-transport state machine suite (14+ behaviors:
  handshake, ping cadence, lease/start-cap/ACK losses, ack ordering, overlap, disable-first,
  idempotent ended, generation guard, one session, EOF loss, rejects, write failure).
- **Level 3** — real `vim.uv` pipe vs `tests/fake_peer.py` (an AF_UNIX peer on a TEST
  socket — never the daemon's): split-frame reassembly, coalesced frames, EOF,
  invalid-UTF-8 loss verdict, oversize resync, and the 2 s write watchdog against a
  non-reading peer.

Run under `timeout` (AGENTS.md two-timeout rule). The Lua side never modifies the fixture.

## Sibling boundaries

- **S2** — Insert-mode target pinning/invalidation: calls `start(context)`, `lost()`.
- **S3** — byte-exact splice + undo + padding: consumes `on_offer`, calls `ack(seq)`.
- **S4** — actions/mappings/`<Plug>` + `VimLeavePre` teardown wiring: calls `stop()`/`cancel()`.
- **S5** — whisper.nvim UI pieces: consume `on_state`/`on_listening`/`on_finishing`/`on_ended`/`on_loss`.

# Research — scheduled libuv v1 transport, Neovim Lua client (P1.M2.T2.S1)

The PRP (../PRP.md) is the runbook. This note records the verified contract, the
real-runtime feasibility probe, the design (mirroring the landed Pi adapter), and the
test plan.

## 1. The contract this task implements (PRD §4.8.1 B + D)

`integrations/neovim/` is an **opt-in Lua plugin** using a **libuv Unix pipe**
(`vim.uv`/`vim.loop`) and **scheduled UI callbacks** (PRD §D Neovim; item: "private XDG
libuv pipe, strict bounded frame/read-write/lease state, scheduled UI callbacks guarded
by local generation, clean timer/pipe teardown. Expose Stop/Cancel, offer/verified ACK
and sticky loss, no fallback or reconnect."). This task = the **transport + session
client** layer ONLY (S1). S2 = Insert-mode target pinning/invalidation; S3 = byte-exact
edit + Undo; S4 = actions/mappings; S5 = whisper.nvim UI pieces. The client event/
command interface this task exposes is S2/S3's input.

## 2. INPUTs (verified landed)

- **Shared vectors** `tests/fixtures/editor_v1.json` (P1.M1.T3.S2): 87 cases —
  `request` 34, `event` 22, `pad` 18, `truncate` 8, `frame` 5. The `$note` says
  "Python, TypeScript (integrations/pi) and Lua (integrations/neovim) MUST assert
  identical results. … a failure names the vector." **The 18 `pad` cases belong to S3's
  splice** (the Pi protocol test likewise skips them: "request 34 + event 22 + truncate
  8 + frame 5 = 69 applicable"). So the Lua transport suite asserts **69**.
  Limits: frame 32768 / context 4096 / final 4096 bytes. `wire_hex` = raw bytes incl.
  invalid-UTF-8; `frames_hex` = emitted frames (bytes-only splitter emits `fffe7b`
  VERBATIM for `frame.invalid-utf8`); `errors` = `["eof"]` / `["frame-too-large"]`.
- **v1 endpoint** (P1.M1.T4.S7): `$XDG_RUNTIME_DIR/voice-typing/control.sock` — the
  SAME owner-only socket; native `editor-start` is the FIRST frame on the connection.
  Daemon peer: `voice_typing/editor_protocol.py` (MAX_FRAME_BYTES 32768 incl. newline;
  FrameReader reasons `eof`|`frame-too-large`; `validate_request` closed schemas:
  `_POST_START_CMDS = {ping, applied, stop, cancel, lost}`; error codes
  invalid_request/too_large/unsupported_version/busy/duplicate_id) and
  `voice_typing/editor_session.py` (ACK_TIMEOUT_S 5; MAX_UNSETTLED 8). Daemon-side
  timers (editor_protocol.py:454-458 per the Pi peer comment): ping 2 s, lease 6 s,
  start cap 30 s, ACK 5 s, write 2 s.
- **Editor API constraints** (architecture/editor_apis.md §Neovim): `vim.uv.new_pipe(false)`
  (Unix stream); monotonic timers (`uv.hrtime`, `vim.defer_fn` is wall-ish — prefer
  `uv.new_timer` for the protocol timers); **`vim.schedule`/`vim.schedule_wrap` for
  editor API calls from libuv**; "A scheduled event captures a local generation; recheck
  at execution"; Lua `%s` ≠ PRD Unicode whitespace (S3's pad concern — note only).

## 3. ★ Real-runtime feasibility probe (VERIFIED LIVE on nvim v0.12.6) ★

Headless `nvim --headless -u NONE -i NONE -n -S probe.lua` with a `vim.uv` pipe
connecting to a **Python `AF_UNIX` fake peer**:
- `pipe:connect(path, cb)` → `pipe:write(str)` → `pipe:read_start(cb)` all work; chunks
  arrive on the libuv (main-loop) thread and `vim.api.nvim_get_mode()` is reachable
  from inside `vim.schedule` (nested schedule also fine).
- **Split-frame reassembly**: the peer sent frame 2 as `'{"ok":tr'` + `'b":false}\n'` in
  two writes — the Lua splitter reassembled it (`FRAMES=2`, second == `{"ok":false}`).
- **`vim.json.decode` is STRICT UTF-8**: `pcall(vim.json.decode, "\xff{}")` → **false**
  (rejected) — so strict decoding needs no hand-rolled validator; a decode failure ⇒
  `invalid_request`-class local verdict (never buffer, never crash).
- Round-trip wall ≈ 550 ms incl. process start — a full 69-case vector replay in one
  headless instance is comfortably under a 60 s `timeout`.
- **Gotcha (hit during the probe)**: `nvim -c 'lua _'` cannot take a multi-line heredoc;
  run Lua from a FILE (`-S script.lua`) or single-line `-c`. The plugin tests must
  launch nvim with a script file + an explicit `vim.defer_fn(... qa!)` watchdog.

## 4. Design (mirror the Pi adapter's layering — `protocol.ts` / `net-transport.ts` / `native-client.ts` → Lua modules)

```
integrations/neovim/
├── lua/voice_typing/protocol.lua      -- PURE: constants, validate_request/validate_event (closed schemas),
│                                        encode_line (bounded 32 KiB), truncate_utf8 (code-point-safe, 4 KiB),
│                                        FrameSplitter (BYTES-ONLY: push(chunk)->frames, errors; never decodes)
├── lua/voice_typing/transport.lua     -- libuv pipe + bounded read/write + connect watchdog + close; emits
│                                        raw chunks + EOF/error; write bounded by WRITE_CAP_S (2 s)
├── lua/voice_typing/client.lua        -- NativeSessionClient: state machine, ping/lease/start-cap/ack timers,
│                                        local generation guard for scheduled callbacks, offer/ack, sticky loss,
│                                        Stop/Cancel/Lost; NO fallback/reconnect
├── lua/voice_typing/init.lua          -- module table: voice_typing.protocol/transport/client (+ `socket_path()`)
├── tests/vectors.lua                  -- loads tests/fixtures/editor_v1.json via vim.json; asserts 69 cases
├── tests/run.lua                      -- tiny xUnit-ish harness (assertions name the vector), exits non-zero
├── tests/transport_pipe_test.lua      -- real libuv pipe vs python fake peer: split frames, oversize, EOF, invalid UTF-8
├── tests/client_fake_test.lua         -- fake transport + fake clock: full state machine incl. sticky loss
├── tests/run.sh                      -- `timeout 60 nvim --headless -u NONE -i NONE -n -S tests/run.lua` + pipe test
└── README.md                          -- [Mode A] runtime/socket prerequisites + Lua transport callbacks
```
**Injectable seams (so unit tests need NO real pipe/clock)**: `transport.lua` is a
class over a `pipe` object (defaults to `vim.uv.new_pipe(false)`) — tests inject a fake
pipe; `client.lua` takes `{ transport, clock = uv.hrtime, set_timer/clear_timer }` —
tests inject a fake clock + manual timer firing (mirrors the Pi `Clock`/timers injection).

### 4.1 Protocol (`protocol.lua`) — the exact behaviors the 69 vectors pin
- Constants pinned to the fixture's `limits`/`codes` (a self-check asserts the fixture
  equals the module constants — cross-language drift is a NAMED failure).
- `validate_request(obj)`: `editor-start` requires `version==1`, `id` UUIDv4 lowercase
  w/ hyphens (the 12 `req.start.bad.id-*` cases incl. upper/braced/urn/nohyphen/v1),
  `context` str ≤4096 UTF-8 bytes, no lone surrogates, no unknown fields; post-start
  cmds `ping/applied/stop/cancel/lost` + `seq` int ≥1 (reject bool/float/zero/missing).
  Error codes exactly per vector `expect.code`.
- `validate_event(obj)`: `starting/listening/finishing/ended/final/pong` closed schemas
  (`listening.context_seeded` bool, `context_reason` ∈ set only when unseeded; `final.seq`
  ≥1 int + `text` ≤4096 no-surrogate; `ended.reason` ∈ END_REASONS + `recoverable` bool).
- `truncate_utf8(text, 4096)` → newest suffix on a code-point boundary (8 cases:
  ascii exact/short, 2-byte/4-byte straddle cut/fit, CJK, keeps-newest).
- `FrameSplitter:push(bytes)` → `(frames[], errors[])`: bytes-only; emit on `\n`;
  `frame-too-large` when a frame would exceed 32768 bytes INCLUDING the newline **then
  resync at the next newline keeping the following valid frame** (`frame.oversize.resync`);
  `eof` for a non-empty remainder at EOF (`frame.partial-eof`); emits `fffe7b` verbatim
  (`frame.invalid-utf8`); `frame.coalesced.handoff` (two frames in one chunk) and
  `frame.split.001` (one frame across chunks).
- `encode_line(obj)` → string ending `\n`, `ensure_ascii`-off, error if >32768 bytes.

### 4.2 Transport (`transport.lua`) — libuv pipe
- `connect(path, cb)`: `pipe:connect`; a connect watchdog (WRITE_CAP_S) → on expiry
  close + `on_error("connect-timeout")`. `path` from `socket_path()` =
  `os.getenv("XDG_RUNTIME_DIR").."/voice-typing/control.sock"`; unset XDG ⇒ a **clear
  setup error** (PRD §D: "a missing runtime directory produces a clear setup error, not
  a guessed /tmp path") — never `/tmp`.
- `read_start`: each chunk → `splitter:push(chunk)`; frames dispatched to the client's
  **scheduled** handler; errors (`frame-too-large`) surfaced as a loss class
  (`invalid_request`-equivalent local verdict → sticky loss; the PRD: "reject invalid
  UTF-8, malformed frames … before arming"). EOF/`on_error` → `on_eof`.
- `write(line, cb)`: bounded — a write watchdog (2 s) → on expiry close + loss
  ("bounded socket writes (at most 2 s)").
- `close()`: idempotent; `read_stop` + `close` + cancel watchdogs. **All UI/editor API
  calls happen ONLY inside `vim.schedule`** (libuv callbacks never touch `vim.api`).

### 4.3 Client (`client.lua`) — the state machine (mirror native-client.ts semantics)
- States: `idle → connecting → starting → listening → finishing → terminal(ended|lost|failed)`.
  ONE session per client lifetime (a second `start()` is ignored/returns false).
- `start()`: generate the UUIDv4 id **before connecting** (`math.random(…)` seeded from
  `uv.hrtime` + pid; format 8-4-4-4-12 lowercase hex with version/variant nibbles), build
  the `editor-start` frame with the newest-≤4 KiB context (S2 supplies the seed text;
  this task only truncates/validates it), arm `start_cap` (30 s) + `ping` (2 s).
- Timers (all monotonic via injected clock): **ping** every 2 s while reserved (incl.
  load + drain); **lease** 6 s since the last VALID pong → loss; **start_cap** 30 s
  without `listening` → loss; **ack** 5 s from an offer's WRITE → loss. No renewal after
  local invalidation ("No renewal after local invalidation").
- Event handling (strict order per §B): `starting` (handshake, no callback surface);
  `listening` (clear start_cap, arm lease; surface `context_seeded`/`context_reason`);
  `pong` (re-arm lease; only valid while reserved — else revoke `pong-in-<state>`);
  `finishing` (ordered before any final in the drain); `final` — drop silently when
  delivery disabled; **exactly ONE outstanding offer** (overlap ⇒ revoke); seq must be
  the next-expected (gap/dup ⇒ local invalidate first, warn, abandon — never retry);
  `ended` (last frame then EOF; idempotent terminal transition).
- `ack(seq)`: accepted ONLY for the outstanding seq — S3 calls it AFTER the verified
  native edit; never auto-ACK, never resend. Writes `{"cmd":"applied","id","seq"}`.
- `stop()` drains (editor stays sink); `cancel()` disables local delivery FIRST
  (outstanding ack dead from that instant), then writes `cancel`; `lost()` (S2 calls on
  target invalidation) disables delivery first, then writes `lost`. **Sticky loss**:
  `cancel`/`lost`/lease/start-cap/ack timeouts/EOF/invalid frames ⇒ `_delivery_disabled
  = true` permanently; late finals never fire `on_offer`; a late scheduled callback is
  dropped by the **local generation** check (every `vim.schedule` closure captures
  `self._gen`; terminal transitions bump it).
- **NO fallback, NO reconnect**: a loss is final; nothing is ever re-sent; no second
  connect attempt; the client surfaces exactly ONE `on_loss(reason)` / `on_ended(reason,
  recoverable)` and stays terminal.
- Callback surface (for S2/S3/S4/S5): `on_state(state)`, `on_listening(context_seeded,
  context_reason)`, `on_offer({seq, text})` (ONE outstanding; S3 splices+verifies then
  `ack(seq)`), `on_finishing()`, `on_ended(reason, recoverable)`, `on_loss(reason)`,
  `on_error(code)` (a failed initial request: `{"ok":false,"error":code}` then EOF).

### 4.4 Teardown
`close()`: stop all timers (`uv.timer_stop` + `uv.close`), `read_stop` + pipe close,
bump generation (drops any queued scheduled callbacks), idempotent. `VimLeavePre` is S4's
wiring concern — this task exposes `client:close()`.

## 5. Tests (no daemon, no mic, no model; hermetic + one real-runtime pipe test)

1. `tests/vectors.lua` — loads `tests/fixtures/editor_v1.json` (path resolved from the
   script dir: `../../../tests/fixtures/editor_v1.json`), asserts **69** applicable
   cases: request (ok → encoded shape / bad → `code`), event (ok → accepted / bad → code),
   truncate (exact string equality), frame (bytes from hex → `frames_hex` + `errors`),
   plus the fixture self-check (constants == `limits`/`codes`). The 18 pad cases are
   **skipped with a note** (S3's). A failure prints the case NAME.
2. `tests/client_fake_test.lua` — fake transport (scripted frames, records writes) +
   fake clock/timers: start handshake → listening; ping cadence; lease loss after 6 s
   without pong; start-cap loss; offer → ack(seq) writes the right frame; wrong-seq ack
   rejected with NO write; overlapping offer ⇒ loss; final after cancel ⇒ no on_offer;
  `cancel`/`lost` disable before write (ordering assertion); `ended` idempotent;
   scheduled-callback generation guard (a stale closure after terminal is dropped);
   second `start()` ignored; EOF ⇒ loss.
3. `tests/transport_pipe_test.lua` — REAL `vim.uv` pipe vs a **Python fake peer**
   (the §3 probe generalized): split frames, two-frames-one-chunk, EOF, invalid UTF-8
   bytes surface as a loss verdict (never a crash), oversize ⇒ resync keeps the next
   valid frame; write watchdog path via a non-reading peer (bounded by the 2 s cap).
4. `tests/run.sh` — `timeout 60 nvim --headless -u NONE -i NONE -n -S tests/run.lua`
   (+ the pipe test with the peer) and `luac -p`/`loadfile` syntax check for every
   module; non-zero exit on any failure; an internal `vim.defer_fn` watchdog `qa!`s.

## 6. Boundaries / tooling

- No daemon edits, no Python edits, no Pi edits; no config/desktop changes; no
  `/tmp` socket guessing; no typing fallback. S2/S3/S4/S5 own target pinning, splice/
  pad, mappings, UI pieces.
- Tooling: nvim **v0.12.6** at `/usr/bin/nvim` (verified); tests under `timeout`
  (AGENTS.md); no plugin manager required (`-u NONE`); the fixture path is the only
  cross-tree read (READ-ONLY).

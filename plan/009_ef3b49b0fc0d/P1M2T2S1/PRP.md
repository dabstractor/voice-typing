# PRP — P1.M2.T2.S1: Implement scheduled libuv v1 transport (Neovim Lua client)

**Plan:** `plan/009_ef3b49b0fc0d` · **Parent:** P1.M2.T2 (Ship the Neovim adapter) · **PRD:** §4.8.1 B (wire protocol v1), D (adapter boundaries — Neovim), §6 T10c · **Sibling contract:** this item produces the transport + session-client interface consumed by **P1.M2.T2.S2** (Insert-mode target pinning), **S3** (byte-exact edit + ACK), **S4** (actions), **S5** (whisper.nvim UI pieces).

---

## Goal

**Feature Goal**: Implement the Neovim Lua client's **transport layer** for the native v1 editor protocol (PRD §4.8.1 B/D): a `vim.uv` Unix-pipe transport over the daemon's owner-only control socket (`$XDG_RUNTIME_DIR/voice-typing/control.sock`), a **bytes-only bounded frame splitter** (32 KiB incl. newline, oversize resync, EOF), **strict closed-schema request/event validation** (UUIDv4 id, 4 KiB context/final, error codes), code-point-safe truncation, and a **session state machine** with strict bounded read/write/lease timing (ping 2 s, lease 6 s, start cap 30 s, ACK 5 s, write 2 s — all monotonic), **scheduled UI callbacks guarded by a local generation**, **offer / verified ACK** (one outstanding offer; never auto-ACK, never resend), **Stop / Cancel / Lost** with **sticky loss**, and **no fallback or reconnect**. Every UI/editor-API call happens only inside `vim.schedule` from libuv callbacks. The client is verified against the **shared cross-language wire vectors** (`tests/fixtures/editor_v1.json`, 69 applicable cases) so a divergence from the Python/TypeScript peers is a NAMED failing vector.

**Deliverable** (new files under `integrations/neovim/`; no daemon/Pi/config edits):
1. `lua/voice_typing/protocol.lua` — PURE: constants, `validate_request`/`validate_event` (closed schemas), `encode_line`, `truncate_utf8`, `FrameSplitter` (bytes-only).
2. `lua/voice_typing/transport.lua` — libuv pipe + connect/read/write watchdogs + idempotent close; injectable `pipe` object.
3. `lua/voice_typing/client.lua` — `NativeSessionClient` state machine with injectable clock/timers, generation guard, offer/ack, sticky loss.
4. `lua/voice_typing/init.lua` — module table + `socket_path()` (clear setup error when XDG is unset — never `/tmp`).
5. `tests/run.lua`, `tests/vectors.lua`, `tests/client_fake_test.lua`, `tests/transport_pipe_test.lua`, `tests/fake_peer.py`, `tests/run.sh` — headless-nvim test suite (69 vectors + fake-transport state machine + one real-pipe test).
6. `README.md` — [Mode A] runtime/socket prerequisites + Lua transport callbacks.

**Success Definition**:
- (a) `timeout 120 integrations/neovim/tests/run.sh` → exit 0: the 69 applicable vectors pass (34 request + 22 event + 8 truncate + 5 frame; the 18 `pad` cases are S3's and are skipped with a note), the fixture self-check pins constants to `limits`/`codes`, every module passes `loadfile`.
- (b) Fake-transport suite proves: handshake → `listening`; ping cadence; lease/start-cap/ACK timeouts ⇒ loss; `ack(seq)` writes the correct `applied` frame only for the outstanding seq (wrong seq → NO write); overlapping offer ⇒ loss; final after `cancel`/`lost` ⇒ zero `on_offer`; `cancel`/`lost` disable delivery BEFORE the write; `ended` idempotent; a stale scheduled closure is dropped by the generation guard; second `start()` ignored; EOF ⇒ loss.
- (c) Real-pipe suite (headless nvim + Python fake peer): split frames reassembled, two-frames-one-chunk, EOF, invalid-UTF-8 bytes ⇒ loss verdict (no crash), oversize ⇒ resync keeps the next valid frame.
- (d) No fallback/reconnect anywhere: a loss is terminal; nothing is re-sent; no second connect; exactly ONE `on_loss`/`on_ended`.
- (e) `git status --short` shows ONLY new files under `integrations/neovim/`; no `voice_typing/*`, no `integrations/pi/*`, no fixture edits.

**Confidence Score**: 9/10 — the wire contract, vectors, daemon peer, and the Pi reference layering were read first-hand; the real-runtime feasibility (libuv pipe ↔ Python peer, split frames, strict `vim.json.decode`, `vim.schedule` from libuv) was **verified live on nvim v0.12.6**; residual risk is LuaJIT/Lua 5.1 idiom drift (no `goto`-less `continue`, 0-based vs byte offsets) — mitigated by the exact-behavior specs below.

---

## User Persona

**Target User**: the Neovim user who opts into contextual dictation (S4 exposes the actions); and the sibling implementers S2/S3/S4/S5, who consume this task's client interface.

**Use Case**: The user triggers Start in Insert mode (S2/S4); this transport connects to the already-running daemon, performs the v1 handshake, keeps the lease alive, surfaces **offers** (accepted finals) for S3 to splice + verify + ACK, and ends cleanly with exactly one visible terminal event.

**Pain Points Addressed**: No Neovim transport exists today (editor_apis.md: "no v1 adapter exists or was run"). Without strict bounded framing/lease/ACK discipline, a lost target or late callback could mutate the wrong buffer — this layer makes loss **sticky** and late callbacks **inert** before S2/S3 ever touch a buffer.

## Why

- **PRD §D mandates the mechanism**: "`integrations/neovim/` is an opt-in Lua plugin using a libuv Unix pipe (`vim.uv` / `vim.loop`) and scheduled UI callbacks" with bounded wire framing and the v1 protocol; §B mandates the timers, one outstanding offer, verified ACK, sticky invalidation, no resend/retry, and bounded writes.
- **Cross-language parity is testable today**: the 87-case fixture's `$note` says Lua MUST assert identical results to Python/TypeScript. Replaying the 69 transport-applicable vectors turns any divergence into a named failure instead of a debugging session.
- **The Pi adapter is the proven template**: `protocol.ts` (pure codec) / `net-transport.ts` (socket) / `native-client.ts` (state machine, fake-clock-tested). Mirroring that layering in Lua keeps the two adapters semantically identical and lets S2–S5 build on a known shape.
- **Feasibility is verified, not assumed**: the libuv pipe round-trip, chunk reassembly, strict JSON, and `vim.schedule`-from-libuv all work in the installed headless runtime (research §3).

## What

Four Lua modules (pure protocol / libuv transport / session client / module init) + a headless-nvim test suite + a Mode A README. The protocol module is bytes-only (strict UTF-8 decoding is the client's job, via `vim.json.decode`); the transport is a class over an injectable pipe with bounded read/write; the client is a state machine over an injectable clock with sticky loss and generation-guarded scheduling.

### Success Criteria

- [ ] `protocol.lua` constants equal the fixture's `limits`/`codes` (self-check test); `validate_request`/`validate_event` return the exact `expect.code` for every bad vector and accept every ok vector.
- [ ] `truncate_utf8(text, 4096)` returns the exact expected suffix for all 8 truncate vectors (code-point boundary, newest suffix).
- [ ] `FrameSplitter:push(bytes)` emits the exact `frames_hex`/`errors` for all 5 frame vectors (bytes verbatim incl. `fffe7b`; oversize resync; `eof` on partial remainder).
- [ ] Client timers: ping 2 s / lease 6 s / start-cap 30 s / ACK 5 s / write 2 s, monotonic, injectable; `cancel`/`lost` disable delivery BEFORE the write; sticky loss; no reconnect/resend.
- [ ] Every editor-API/libuv→UI transition goes through `vim.schedule` with a captured generation that is rechecked at execution.
- [ ] `socket_path()` errors clearly when `XDG_RUNTIME_DIR` is unset (no `/tmp` guess).
- [ ] `tests/run.sh` green under `timeout 120`; README documents prerequisites + callbacks.

## All Needed Context

### Context Completeness Check

_Pass._ The wire contract is pinned to PRD §4.8.1 B (quoted in the selection) and to the landed daemon peer (`editor_protocol.py`/`editor_session.py` constants); the 69 applicable vectors and their exact expectation shapes are enumerated (research §2 + §4.1); the Pi reference layering and its vector-loading test pattern are cited by file:line; the real-runtime feasibility is proven live (research §3, incl. the `-S script.lua` gotcha); the exact timer values, state machine transitions, and callback surface are specified; and the sibling boundaries (S2 target, S3 splice/pad, S4 actions, S5 UI) are drawn.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/P1M2T2S1/research/neovim_libuv_transport.md
  why: "§2 the INPUT contract (87 vectors → 69 applicable; limits/codes; daemon peer constants + timer values).
        §3 THE LIVE FEASIBILITY PROBE (libuv pipe ↔ Python peer; split frames; vim.json.decode strict UTF-8;
        vim.schedule from libuv; the -S script.lua gotcha). §4 the design: module layout, protocol behaviors
        per vector kind, transport watchdogs, client state machine + callback surface, teardown. §5 the tests.
        §6 boundaries/tooling."
  section: "ALL load-bearing. §3 (feasibility), §4.1 (vector-pinned behaviors), §4.3 (state machine) are the core."
- docfile: plan/009_ef3b49b0fc0d/architecture/editor_apis.md
  why: "§Neovim: vim.uv.new_pipe(false); monotonic timers + bounded byte framing; vim.schedule/vim.schedule_wrap
        for editor API calls from libuv; 'a scheduled event captures a local generation; recheck at execution';
        Lua %s ≠ PRD Unicode whitespace (S3's concern); nvim v0.12.6 pin."
  critical: "The generation-capture-and-recheck rule is the heart of the 'scheduled UI callbacks guarded by local
             generation' requirement — every vim.schedule closure captures client._gen and returns if stale."
- file: tests/fixtures/editor_v1.json
  why: "The cross-language arbiter (87 cases). Shapes: request {frame, expect{ok|code}}, event {frame, expect{ok|code}},
        truncate {text, expect<str>}, frame {wire_hex, expect{frames_hex, errors}}, pad (S3's). limits/codes blocks
        feed the self-check."
  critical: "READ-ONLY. Resolve its path RELATIVE to the test script (../../../tests/fixtures/editor_v1.json) so the
             suite runs from any cwd. Never modify the fixture to make a case pass."
- file: voice_typing/editor_protocol.py
  why: "The daemon peer: MAX_FRAME_BYTES=32768 (:81), FrameReader reasons eof|frame-too-large (:84-93),
        PROTOCOL_VERSION=1 (:172), MAX_CONTEXT_BYTES/MAX_FINAL_TEXT_BYTES=4096 (:174-175), the closed code sets
        (:178-208), _POST_START_CMDS (:326), request_kind/validate_request (:329-361)."
  critical: "The Lua validators MUST reject exactly what validate_request rejects (unknown fields, bool version,
             bad id forms, ctx too large/surrogate, seq bool/float/zero/missing) — the 34 request vectors pin this."
- file: voice_typing/editor_session.py
  why: "ACK_TIMEOUT_S=5.0 (:166); MAX_UNSETTLED=8 (:167); OfferQueue ack semantics (:356) — the daemon half of the
        offer/ACK contract the client mirrors (one outstanding, ack only the outstanding seq)."
- file: integrations/pi/protocol.ts
  why: "The reference codec: constants (:24-42 incl. PING_INTERVAL_S 2, LEASE_S 6, START_CAP_S 30, ACK_DEADLINE_S 5,
        WRITE_CAP_S 2), closed enums (:46-70), isUuidV4/makeSessionId/utf8Len/hasLoneSurrogates/truncateUtf8/
        validateRequest/validateEvent/encodeLine (:90-320); bytes-only FrameSplitter doctrine (:8-14)."
  critical: "Mirror the SEMANTICS 1:1 in Lua. The TS layering note is binding: the splitter NEVER decodes; strict
             UTF-8 decoding is the client's job (vim.json.decode is strict — verified)."
- file: integrations/pi/native-client.ts
  why: "The reference state machine: ClientState/ClientCallbacks (:54-86), one outstanding offer + ack(seq) only for
        it (:208-219), cancel/lost disable-first ordering (:194-206), pong re-arms lease & revoke outside reserved
        (:345-350), final overlap ⇒ revoke (:359-360), no-fallback law (:12)."
  critical: "Copy these exact laws into client.lua; the fake-clock suite must prove each one."
- file: integrations/pi/test/protocol.test.ts
  why: "The vector-loading pattern to port: readFileSync of the fixture, byKind filter, 'expected exactly 69
        applicable cases', pad cases skipped with a note (:1-7, :35-78), frame cases via a bytes-only splitter
        (:147-169)."
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S6/PRP.md
  why: "The parallel item (Pi UI pieces) — touches ONLY integrations/pi/. Disjoint: this task touches ONLY
        integrations/neovim/. No shared files."
```

### Current Codebase tree (relevant slice)

```bash
integrations/
├── pi/                      # the sibling adapter (reference layering; UNTOUCHED here)
└── neovim/                  # (proposed shipped location per editor_apis.md — does not exist yet at HEAD)
tests/fixtures/editor_v1.json  # the shared vectors (READ-ONLY)
voice_typing/editor_protocol.py, editor_session.py  # the daemon peer (READ-ONLY context)
```

### Known Gotchas

```lua
-- CRITICAL #1 — LIBUV CALLBACKS NEVER TOUCH vim.api. Every read_start/connect/write callback runs on the
--   libuv (main-loop) side; ALL editor/API/UI work is vim.schedule'd, and EVERY scheduled closure captures
--   client._gen at schedule time and RETURNS if client._gen changed by execution time ("a transport close or
--   abnormal terminal event invalidates any not-yet-executed UI callback" — PRD §B). Verified: vim.schedule
--   works from inside a read_start callback (research §3).
-- CRITICAL #2 — THE SPLITTER IS BYTES-ONLY. It must emit `fffe7b` VERBATIM (frame.invalid-utf8) and never
--   decode. Strict UTF-8 decoding happens in the client via vim.json.decode (VERIFIED strict: "\xff{}" → pcall
--   false). A decode failure ⇒ local invalid_request-class loss, never a buffer, never a crash.
-- CRITICAL #3 — FRAME BOUND IS 32768 BYTES *INCLUDING* THE NEWLINE, enforced WHILE READING (before unbounded
--   buffering): once the pending buffer exceeds the bound without a newline, emit "frame-too-large", DISCARD
--   bytes up to the next newline, and RESYNC (frame.oversize.resync keeps the following valid frame). A
--   non-empty remainder at EOF ⇒ "eof" (frame.partial-eof). Errors' vocabulary is exactly {"eof","frame-too-large"}.
-- CRITICAL #4 — TIMERS ARE MONOTONIC + INJECTABLE. Use uv.hrtime()/1e9 for now and uv.new_timer for ping/lease/
--   start-cap/ack/write; the client takes a {clock, set_timer, clear_timer} table so the fake suite fires them
--   manually. vim.defer_fn is acceptable only for the test watchdog, never for protocol deadlines.
-- CRITICAL #5 — STICKY LOSS + DISABLE-FIRST ORDERING. cancel()/lost() set _delivery_disabled (and kill the
--   outstanding ack slot) BEFORE writing the command frame; every terminal transition bumps _gen; a loss is
--   FINAL (no reconnect, no resend, no second start). Terminal transitions are idempotent (Stop/EOF/exit race).
-- CRITICAL #6 — UUIDv4 BEFORE CONNECTING, LOWERCASE HYPHENATED. math.random seeded from uv.hrtime()+pid (or a
--   stdlib-free PRNG); set the version nibble to '4' and the variant to 8/9/a/b; 8-4-4-4-12 lowercase. The 12
--   req.start.bad.id-* vectors reject upper/braced/urn/nohyphen/v1/badvariant — the validator must be as strict.
-- CRITICAL #7 — NEVER GUESS /tmp. socket_path() = XDG_RUNTIME_DIR .. "/voice-typing/control.sock"; unset/empty
--   XDG_RUNTIME_DIR ⇒ a clear setup error (return nil, "XDG_RUNTIME_DIR is not set…"), never a /tmp fallback.
-- CRITICAL #8 — HEADLESS NVIM NEEDS A SCRIPT FILE + WATCHDOG. `nvim -c 'lua _'` cannot take a multi-line heredoc
--   (verified failure). Run `nvim --headless -u NONE -i NONE -n -S tests/run.lua`; the runner installs a
--   vim.defer_fn watchdog that qa!s at ~45 s; run.sh wraps everything in `timeout 120` (AGENTS.md two-timeout rule).
-- CRITICAL #9 — LUA 5.1/LUAJIT IDIOMS. No `continue`; use repeat/until or nested ifs. String indexes are 1-based
--   BYTE offsets (good — the splitter is byte-oriented). JSON numbers decode as Lua numbers: distinguish
--   bool/int by `type(x)=="number"` and math.floor(x)==x (seq 1.0 is valid; true/"1" are not — the vectors pin it).
-- CRITICAL #10 — SCOPE. No daemon/Pi/fixture edits; no buffer pinning/splice/pad (S2/S3); no mappings/<Plug>
--   (S4); no UI pieces (S5). The client EXPOSES the interface; it does not wire Neovim autocmds beyond its own timers.
```

## Implementation Blueprint

### Data models and structure

```lua
-- protocol.lua (PURE)
M.PROTOCOL_VERSION, M.MAX_FRAME_BYTES, M.MAX_CONTEXT_BYTES, M.MAX_FINAL_TEXT_BYTES = 1, 32768, 4096, 4096
M.PING_INTERVAL_S, M.LEASE_S, M.START_CAP_S, M.ACK_DEADLINE_S, M.WRITE_CAP_S = 2, 6, 30, 5, 2
M.NATIVE_ERROR_CODES / M.END_REASONS / M.CONTEXT_REASONS / M.POST_START_CMDS  -- closed sets == fixture codes
M.validate_request(obj) -> ok, result_or_code      -- result = {cmd=..., id=..., [seq=], [context=]}
M.validate_event(obj)   -> ok, ev_or_code          -- ev = {event=..., id=..., ...}
M.encode_line(obj)      -> string (ends "\n"; error if > MAX_FRAME_BYTES)
M.truncate_utf8(text, max_bytes) -> string         -- newest suffix, code-point boundary
M.FrameSplitter.new(); splitter:push(bytes_str) -> frames(list of str), errors(list of str); splitter:finish() -> errors

-- transport.lua
Transport.new({pipe = vim.uv.new_pipe(false), clock = uv.hrtime, set_timer, clear_timer})
t:connect(path, {on_frame, on_eof, on_error})  -- read_start → splitter → on_frame(frame_str) (bytes)
t:write(line, cb)                               -- bounded by WRITE_CAP_S; on expiry close + on_error("write-timeout")
t:close()                                       -- idempotent; read_stop + close + clear timers

-- client.lua
Client.new({transport_factory, clock, set_timer, clear_timer, callbacks})
callbacks = {on_state, on_listening(seeded, reason), on_offer({seq,text}), on_finishing,
             on_ended(reason, recoverable), on_loss(reason), on_error(code)}
client:start(context_text) -> boolean     -- false if not idle (one session per lifetime)
client:ack(seq) -> boolean                -- ONLY the outstanding seq; writes applied
client:stop() / client:cancel() / client:lost()   -- lost/cancel disable delivery FIRST
client:close()                            -- teardown; bumps _gen
-- state: "idle"|"connecting"|"starting"|"listening"|"finishing"|"ended"|"lost"|"failed"
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: CREATE integrations/neovim/ skeleton + tests/run.sh + tests/run.lua (the harness first)
  - run.sh: `timeout 120 nvim --headless -u NONE -i NONE -n -S tests/run.lua`; exit code propagates.
  - run.lua: package.path includes lua/; a tiny assert helper (names the case on failure); runs vectors.lua,
    client_fake_test.lua; installs vim.defer_fn watchdog (qa! at 45 s); prints "OK n/n" or the first failure + cq! 1.

Task 1: CREATE lua/voice_typing/protocol.lua (pure) + tests/vectors.lua (69 cases)
  - Constants + closed sets; fixture self-check (limits/codes equal module constants).
  - is_uuid_v4 (strict: lowercase, hyphenated 8-4-4-4-12, version nibble 4, variant 8/9/a/b), utf8_len,
    has_lone_surrogates (scan for \xED[\xA0-\xAF] / \xF4\x90+ patterns — or decode via vim.json on a wrapper),
    truncate_utf8 (walk back to a lead byte; PRD newest-suffix), validate_request/validate_event (closed
    schemas; reject unknown fields; seq integer >=1 non-bool), encode_line (vim.json.encode + "\n"; bound).
  - FrameSplitter: bytes-only; push() splits on "\n"; >32768 w/o newline → "frame-too-large" + resync; finish()
    → "eof" if remainder non-empty.
  - vectors.lua: load fixture via vim.json.decode(io.open(...):read("a")); request/event/truncate/frame loops;
    skip pad with a note; assert "exactly 69 applicable".

Task 2: CREATE lua/voice_typing/transport.lua (libuv pipe, injectable pipe + timers)
  - connect watchdog (WRITE_CAP_S) → on_error("connect-timeout"); read_start → splitter → on_frame; EOF → on_eof;
    write with 2 s watchdog → close + on_error("write-timeout"); close idempotent. NO vim.api calls in callbacks.

Task 3: CREATE lua/voice_typing/client.lua (state machine) + tests/client_fake_test.lua
  - Implement per research §4.3: start (id first, editor-start, arm start_cap+ping), event handling order,
    one outstanding offer, ack(seq), stop/cancel/lost disable-first, sticky loss, generation-guarded vim.schedule
    for EVERY callback dispatch, no reconnect/resend.
  - Fake transport (scripted inbound frames, records writes), fake clock + manual timer firing; the 14 behaviors
    listed in Success Definition (b).

Task 4: CREATE lua/voice_typing/init.lua (module table + socket_path with the XDG clear-error rule)

Task 5: CREATE tests/transport_pipe_test.lua + tests/fake_peer.py (real libuv pipe vs a Python AF_UNIX peer)
  - Port the research §3 probe: split frames, coalesced frames, EOF, invalid-UTF-8 → loss verdict, oversize →
    resync; non-reading peer → write watchdog fires within bound. Add to run.sh as a second nvim invocation.

Task 6: CREATE integrations/neovim/README.md ([Mode A])
  - "Compatibility & prerequisites": nvim >= 0.12 (verified 0.12.6), the voice-typing daemon running at
    $XDG_RUNTIME_DIR/voice-typing/control.sock (same user; unset XDG = clear setup error), no plugin manager
    required, no compositor/display dependency in the editor path (PRD §D portability).
  - "Lua transport callbacks": the ClientCallbacks table (each callback: when it fires, its args, the one-
    outstanding-offer law, ack-after-verified-edit, sticky loss, exactly-one on_loss/on_ended), the timers table,
    and the states table. Note S2/S3/S4/S5 build on this interface.

Task 7: VALIDATE — `timeout 120 integrations/neovim/tests/run.sh` green; `git status --short` == only new files
  under integrations/neovim/; `luac -p` (or nvim loadfile) on every module.
```

### Implementation Patterns & Key Details

```lua
-- (1) Generation-guarded scheduling — THE pattern for every UI-facing dispatch (Critical #1):
function Client:_dispatch(fn)
  local gen = self._gen            -- captured NOW (libuv side)
  vim.schedule(function()
    if self._gen ~= gen or self._terminal then return end   -- stale/terminal: inert
    fn()                                                      -- runs on the main loop; vim.api is legal here
  end)
end
-- every terminal transition: self._gen = self._gen + 1; self._terminal = true

-- (2) Sticky loss + disable-first (Critical #5):
function Client:cancel()
  self:_disable_delivery()        -- outstanding ack slot killed NOW; late finals never on_offer
  self:_send_stop_cmd("cancel")   -- THEN the wire write
end
function Client:_on_final(ev)
  if self._delivery_disabled then return end            -- stop/cancel/lost won: drop silently
  if self._outstanding then return self:_revoke("final:overlap") end
  if ev.seq ~= self._next_seq then return self:_invalidate_first_and_warn() end  -- never retry
  self._outstanding = ev.seq; self:_arm_ack_deadline()   -- 5 s from the WRITE
  self:_dispatch(function() self.cbs.on_offer({seq = ev.seq, text = ev.text}) end)
end
function Client:ack(seq)
  if self._outstanding ~= seq then return false end     -- ONLY the outstanding seq; no write otherwise
  self._outstanding = nil; self:_clear_timer("ack")
  self.transport:write(M.encode_line({cmd="applied", id=self.id, seq=seq})); return true
end

-- (3) Bytes-only splitter core (Critical #2/#3):
function FrameSplitter:push(chunk)
  self.buf = self.buf .. chunk; local frames, errors = {}, {}
  while true do
    local nl = self.buf:find("\n", 1, true)
    if not nl then
      if #self.buf > M.MAX_FRAME_BYTES then           -- no newline within bound: oversize
        table.insert(errors, "frame-too-large"); self._resync = true; self.buf = "" end
      break end
    local line = self.buf:sub(1, nl - 1)
    if self._resync then self._resync = false          -- dropped the oversize tail up to this newline
    elseif nl > M.MAX_FRAME_BYTES then table.insert(errors, "frame-too-large")
    else table.insert(frames, line) end
    self.buf = self.buf:sub(nl + 1)
  end
  return frames, errors
end
-- NOTE: the oversize test case (frame.oversize.resync) must land in the SAME branch semantics as the
-- Python FrameReader / TS splitter — if their resync differs in whether the oversize frame's own newline
-- is consumed, MATCH THE VECTORS (frames_hex/errors), not this sketch.
```

### Integration Points

```yaml
SOCKET:
  - path: "$XDG_RUNTIME_DIR/voice-typing/control.sock (same owner-only socket as voicectl; unset XDG → clear error)"
  - first_frame: '{"cmd":"editor-start","version":1,"id":"<uuidv4>","context":"<newest ≤4 KiB>"}'
INTERFACE (consumed by siblings):
  - S2: "client:start(context_text); client:lost() on target invalidation (disable-first)"
  - S3: "callbacks.on_offer({seq,text}) → splice+verify → client:ack(seq) (never auto-ACK)"
  - S4: "client:stop()/cancel(); on_state/on_listening/on_finishing/on_ended for UI + <Plug> actions"
  - S5: "on_state phases starting→listening→finishing; on_loss/on_ended clear the indicator"
NO_FALLBACK: "loss is terminal; no reconnect/resend; no typing/clipboard/desktop fallback (PRD §B/D)"
```

## Validation Loop

### Level 1: Syntax & Style

```bash
cd /home/dustin/projects/voice-typing
for f in integrations/neovim/lua/voice_typing/*.lua integrations/neovim/tests/*.lua; do
  timeout 20 nvim --headless -u NONE -i NONE -n -c 'lua assert(loadfile(vim.fn.argv(1)))' -c 'qa!' -- "$f" && echo "OK $f"; done
# (or `luac -p` if available; nvim's loadfile is the authoritative parser here — LuaJIT)
```

### Level 2: The suite (THE gate)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 integrations/neovim/tests/run.sh
# Expected: "vectors 69/69 OK", "client fake suite OK", "pipe suite OK", exit 0.
# AGENTS.md: inner timeout + the bash-tool timeout (≥150 s) on the call.
```

### Level 3: Real-runtime pipe probe (also inside run.sh; shown for manual re-run)

```bash
cd /home/dustin/projects/voice-typing
timeout 20 .venv/bin/python integrations/neovim/tests/fake_peer.py &   # AF_UNIX fake peer (split/oversize/invalid bytes)
timeout 60 nvim --headless -u NONE -i NONE -n -S integrations/neovim/tests/transport_pipe_test.lua
# Expected: "PIPE OK" with frames reassembled, invalid-UTF-8 → loss verdict, oversize resync kept the next frame.
```

### Level 4: Cross-language parity + scope guard

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol_vectors.py -q   # the Python side stays green (fixture untouched)
cd integrations/pi && timeout 180 npm test 2>&1 | tail -3                         # the TS side stays green
git status --short   # ONLY new files under integrations/neovim/
```

## Final Validation Checklist

### Technical Validation
- [ ] `timeout 120 integrations/neovim/tests/run.sh` → exit 0 (69 vectors + fake client suite + pipe suite).
- [ ] Every module passes `loadfile` under headless nvim.
- [ ] Python + TypeScript vector suites still green (fixture read-only, untouched).

### Feature Validation
- [ ] 69 vectors pass by NAME; pad cases skipped with a note (S3's); constants self-check pins limits/codes.
- [ ] Client proves all 14 fake-suite behaviors (handshake, ping, lease/start-cap/ack loss, ack ordering,
      overlap loss, drop-after-cancel, disable-first, idempotent ended, generation guard, one session, EOF loss).
- [ ] Real pipe: split/coalesced/EOF/invalid-UTF-8/oversize-resync + write watchdog.
- [ ] No fallback/reconnect; exactly one `on_loss`/`on_ended`; every UI dispatch generation-guarded.

### Code Quality Validation
- [ ] Layering mirrors the Pi adapter (pure protocol / transport / client); no `vim.api` outside `vim.schedule`.
- [ ] Timers monotonic + injectable; `socket_path()` never guesses `/tmp`.
- [ ] Only `integrations/neovim/` added; no daemon/Pi/fixture/config edits.

### Documentation & Deployment
- [ ] README (Mode A): prerequisites (nvim ≥0.12 verified 0.12.6; daemon socket; XDG rule; no plugin manager;
      no compositor dependency) + the Lua transport callbacks table (args, laws, timers, states).
- [ ] Sibling contract section names what S2/S3/S4/S5 consume.

---

## Anti-Patterns to Avoid

- ❌ Don't call `vim.api`/`vim.fn` from a libuv callback — always `vim.schedule` with a captured generation that is rechecked (Critical #1).
- ❌ Don't decode inside the splitter or accept invalid UTF-8 silently — bytes-only splitter; strict `vim.json.decode` in the client; failure ⇒ loss (Critical #2).
- ❌ Don't buffer past 32 KiB or drop the frame after an oversize one — enforce while reading, then resync (Critical #3).
- ❌ Don't use `vim.defer_fn`/`os.time` for protocol deadlines — monotonic `uv.hrtime` + `uv.new_timer`, injectable (Critical #4).
- ❌ Don't write `cancel`/`lost` before disabling delivery, and don't let a loss ever reconnect/resend/restart (Critical #5).
- ❌ Don't loosen the UUIDv4 validator or the seq type checks — the 12 id vectors and 5 seq vectors pin them (Critical #6/#9).
- ❌ Don't guess `/tmp` or any default socket path when XDG is unset (Critical #7).
- ❌ Don't pass multi-line Lua via `nvim -c` — use `-S script.lua` + a watchdog, everything under `timeout` (Critical #8).
- ❌ Don't implement buffer pinning/splice/pad/mappings/UI here — S2/S3/S4/S5 own them (Critical #10); don't edit the fixture to make a vector pass.

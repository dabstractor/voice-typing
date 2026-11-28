# PRP — P1.M3.T2.S1: Compose Neovim actions with target pinning, verified splice and teardown (BUG-004)

## Goal

**Feature Goal**: Land `integrations/neovim/lua/voice_typing/actions.lua` — the **single-generation
actions controller** that finally wires the landed Lua libraries together (PRD §4.8.1 D; BUG-004:
"no module builds a guard + client pipeline, no production code consumes `on_offer` or calls
`splice.apply()`"). `actions.new(deps)` returns `start / stop / cancel / lost / state / close`
closures that: pin the current eligible Insert target FIRST (respecting the `send_context=false`
opt-out) and refuse with a visible reason before any network I/O; create a FRESH client + guard per
generation on the canonical XDG pipe (`init.socket_path()`, no `/tmp` fallback); route `on_offer` — in
the client's scheduled turn — to `splice.apply(guard, client, offer, deps)`, the ONE caller that
verifies and ACKs; keep the target pinned through Stop so the daemon's drain offer still lands
(P1.M3.T1.S2 contract); disable + detach synchronously on Cancel/Lost with exactly ONE terminal frame
per generation; release exactly once on end / loss / error / exit; fan out statusline + user
callbacks explicitly (never a shallow `tbl_extend`); and warn only conditionally — no fallback,
no auto-retry, no resume.

**Deliverable** (2 new files + 2 Mode-A doc edits; nothing else changes):
1. `integrations/neovim/lua/voice_typing/actions.lua` — NEW. `M.new(deps)` → the closures above.
   Verbatim source in Implementation Blueprint → Task 2.
2. `integrations/neovim/tests/actions_test.lua` — NEW. 11 hermetic cases (matrix below) over a
   mock nvim world (copied builders from `target_guard_test.lua`/`splice_test.lua`) + a recording
   fake client; real `guard` + real `splice.apply` over the recorder seam.
3. `integrations/neovim/tests/run.sh` — EDIT (one line): add Level 2e running the new suite.
4. `integrations/neovim/README.md` — EDIT (Mode A): the `### Wiring` subsection under
   *Target pinning & invalidation* (controller wiring + target lifetime) and a splice-ownership
   paragraph under *Splice verification*. Do NOT claim `setup()`/`:VoiceTyping` (P1.M3.T2.S2).

**Success Definition**:
- (a) `timeout 150 sh integrations/neovim/tests/run.sh` → `run.sh: ALL GREEN` with the new
  `actions_test: ALL GREEN (N pass, 0 fail)` line, and every pre-existing suite unchanged
  (run.lua 267 / target_guard 144 / splice 146 / ui 164 / pipe 21 at baseline — T1.S2 in parallel
  raises run.lua's count).
- (b) The five item scenarios pass exactly: ONE exact verified edit + ACK (one `set_text`, one
  `ack`); refusal with no arm (no client created, no pipe); Stop-in-flight (guard still pinned,
  drain offer spliced + ACKed, release on `ended`); Cancel/Lost (detach-before-cancel, one frame,
  no duplicate, late offers never splice); stale offer after restart (a retained gen-1 closure never
  touches the gen-2 client); idempotent teardown (`close()` twice, cancel→close, close-when-idle).
- (c) The module imports ONLY `voice_typing.guard` / `voice_typing.splice` / `voice_typing.statusline`
   (+ `voice_typing.init` lazily for the default `socket_path`); it binds no keys, creates no user
   command, defines no `setup()`, and never calls `type`/editing APIs itself.
- (d) `git status --short` shows exactly: `?? lua/voice_typing/actions.lua`, `?? tests/actions_test.lua`,
   ` M tests/run.sh`, ` M README.md` (under `integrations/neovim/`).

## User Persona

**Target User**: P1.M3.T2.S2 (setup/Lua actions/`:VoiceTyping`/plugs — the consumer that merges
`actions.new()` into `require('voice_typing').setup(opts)` and `toggle.register`), and — through
it — the Neovim user dictating in Insert mode.

**Use Case**: `:VoiceTyping start` → the controller pins the buffer under the caret (or refuses with
a reason), starts a v1 session; each `on_offer` becomes ONE byte-exact undoable edit + ONE ACK;
`stop` drains the last utterance; `cancel` kills delivery instantly; a mode switch/buffer switch
revokes the target and tells the daemon once.

**User Journey**: start (pin → connect) → offers spliced + ACKed → stop (pin kept) → drain offer
→ `ended(stopped)` → released. Or: cancel → detach → one cancel frame → nothing further inserted.
Or: the user leaves Insert → guard revoke → one `lost` frame → released + conditional recover hint.

**Pain Points Addressed**: BUG-004 — the shipped adapter has NO Start/Stop/Cancel wiring; no
production code calls `splice.apply`; nothing can reach a buffer. This controller is the missing
composition (the public setup surface is the NEXT task).

## Why

- PRD §4.8.1 D ("Expose Lua Start/Stop/Cancel functions") and acceptance #14 (one native undoable
  edit per final on both adapters) are unmet without it; the root README already over-claims.
- adapters.md BUG-004 pins the design laws (pin before I/O; fresh client/guard per Start; splice is
  the sole scheduled mutation; release once; explicit fan-out; conditional warnings; no import
  cycle). This task implements exactly that, with no second splice path.
- It is the dependency of P1.M3.T2.S2 and of `toggle.dispatcher` (which already duck-types
  `actions = {start, stop, state}`); landing it first keeps S2 a thin exposure layer.
- Hermetic: everything vim-touching is injected; the suite runs headless with no daemon/mic/model.

## What

`actions.new(deps)` → `{start, stop, cancel, lost, state, close}` over a private **generation
record** `{gen, client, guard, state ∈ pinning|active|closing|ended, reason, offers_seen}`. Full
semantics + verbatim code in the Blueprint. Scope boundaries: no init.lua export changes (S2), no
toggle/plug/command wiring (S2), no edits to client/guard/splice/target/statusline (client.lua is
the parallel T1.S2's), no daemon changes.

### Success Criteria

- [ ] `start()` pins FIRST: a non-Insert/readonly/excluded/`send_context=false`-opted target refuses with the exact `pin_target` reason; `client_factory` is NOT called; `on_refused(reason)` fires; nothing is written to any pipe.
- [ ] On a successful pin a NEW client + guard are created for generation N; `client:start(seed)` is called with the pinned seed; `on_start(N)` fires; `state()` reports the client phase + `generation=N` + `pinned=true`.
- [ ] `on_offer` is the ONLY `splice.apply` caller; after one offer the recorder shows exactly ONE `set_text` with the exact payload and exactly ONE `ack(seq)`; text/caret exact.
- [ ] `stop()` calls only `client:stop()`; the guard stays live + attached; a drain offer still splices + ACKs; `on_ended(stopped,false)` → release (detach, NOT revoke), `state.phase=="ended"`, NO warning.
- [ ] `cancel()`: guard detached BEFORE `client:cancel()`; one cancel frame; repeat → false/no frame; late offers never splice/ack. `lost()`: `guard:revoke("user")` → one `lost` frame; `cancel()` after a guard-initiated revoke → no-op; terminal frames per generation == 1.
- [ ] Stale closure: an un-flushed gen-1 `on_offer` after cancel + restart never splices against the gen-2 client (gen-2 acks == 0, buffer unchanged); a gen-2 offer splices normally.
- [ ] `close()` is idempotent and safe when idle; `client:close` once per generation; no extra frames.
- [ ] Setup error (`socket_path()` → nil) → `start()` false, ONE warning with the reason, `on_refused("setup")`, no client.
- [ ] Every client event reaches BOTH the statusline callback and the user callback (explicit fan-out); the recovery hint appears only when an offer was seen and never contains transcript text.
- [ ] `toggle.dispatcher(actions)` (pure) calls `stop()` on listening and `start()` on idle.
- [ ] `run.sh` ALL GREEN incl. the new Level 2e; only the 4 files changed.

## All Needed Context

### Context Completeness Check

_Pass._ The research note pins every consumed API with its verified shape (§1), the laws → design
consequences (§2), scope boundaries + README anchors (§3), the harness builders to copy with line
ranges (§4), the 11-case matrix (§5) and three cheap preflight checks (§6). The Blueprint carries the
verbatim `actions.lua`, the fake client + test skeleton, the run.sh line and the README text.

### Documentation & References

```yaml
# MUST READ — the design: API shapes, laws→design, scope, harness idioms, matrix, preflight checks
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T2S1/research/actions_controller_design.md
  why: "§1 the EXACT API of guard/target/splice/statusline/client/toggle/init as consumed; §2 the nine
        design laws; §3 scope + README anchors (disjoint from T1.S2's rows); §4 the builders to copy
        (target_guard_test :64-223, splice_test :59-160, ui_test :41-70) + the recording fake client
        contract; §5 the 11-case matrix; §6 the three preflight sed checks (seed shape, detach
        idempotence, close() is wire-free)."
  section: "ALL load-bearing — §1/§2 are the spec; §4/§5 are the test plan."

# MUST READ — the authoritative BUG-004 design note (read the BUG-004 section; BUG-002 is context)
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/adapters.md
  why: "BUG-004: 'Pin before network I/O; preserve guard on Stop, disable/release on Cancel and
        target loss, release once on rejection/end/transport loss/exit, and make a new client/guard
        for each new Start. Do not send both cancel and lost for the same local cancel… Fan out
        statusline.callbacks() and action-level lifecycle callbacks explicitly; shallow merging with
        duplicate callback names loses cleanup or UI. Warn conditionally… no fallback, auto-retry or
        resume. Keep init's existing exports and avoid an import cycle if actions needs a socket
        path function.'"
  critical: "Follow verbatim. splice.apply is the SOLE scheduled mutation — do not duplicate edit,
             padding or ACK logic."

# MUST READ — the parallel contract (client.lua Stop semantics; signatures UNCHANGED)
- file: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T1S2/PRP.md
  why: "T1.S2 (in flight) makes stop graceful (offer + ACK slot survive; drain offers surface) and
        cancel/lost synchronous + one escalation; adds private fields; public surface and the
        callbacks table unchanged. The controller relies on: stop keeps the sink; cancel/lost
        disable delivery; repeat cancel/lost write nothing; callbacks run under vim.schedule with a
        generation guard."
  critical: "Do NOT edit client.lua / client_fake_test.lua (T1.S2 owns them). README overlap: T1.S2
             edits rows :33-36 and :55-84 — this task edits ONLY :180-185 and ~:240-252."

# MUST READ — the composed modules (read the cited ranges; do NOT edit)
- file: integrations/neovim/lua/voice_typing/guard.lua
  why: "new(deps) :53-71 (deps.client = fn -> client|nil; only lost() consumed); pin :84-104
        (refusal reasons; attaches on success); revoke :116-137 (STICKY: dead=true, detach, then
        deps.client():lost(); second revoke returns early); assert_live :139; observers :182-262;
        detach :378."
  critical: "revoke WRITES a lost frame — release on a terminal wire must use detach(), never revoke."
- file: integrations/neovim/lua/voice_typing/splice.lua
  why: "apply :302-386 — the SpliceOutcome union, the ORDER law, deps = {get_lines,set_text,
        get_cursor,set_cursor,get_changedtick,cmd,warn} (nil = real nvim API); zero_diff acks;
        never acks on refused/uncertain/revoked."
- file: integrations/neovim/lua/voice_typing/target.lua
  why: "pin_target(deps, opts) :180-229 — deps {api, session_id?}, opts {send_context (default true),
        excluded_ft, paste_marker}; refusals not_mounted/unsupported_editor/unsupported_mode/
        selection_visual/special_buffer/readonly/nonmodifiable/excluded; success {ok,checkpoint,seed}."
- file: integrations/neovim/lua/voice_typing/statusline.lua
  why: "callbacks() :212 → the indicator's client_callbacks :161-186: on_state/on_listening/
        on_finishing/on_ended/on_loss/on_error (NO on_offer)."
- file: integrations/neovim/lua/voice_typing/client.lua
  why: "Client.new deps :88-112 (path, transport_factory, clock/set_timer/clear_timer/schedule,
        callbacks); start(context_text) :129 (false unless idle); stop/cancel/lost/ack/close
        :164-207; _dispatch :220 (scheduled + generation-guarded)."
- file: integrations/neovim/lua/voice_typing/init.lua
  why: "socket_path() :16-24 → path | nil,reason (no /tmp fallback). init requires protocol/
        transport/client only → actions requiring init is cycle-free as long as init is NOT edited."
- file: integrations/neovim/lua/voice_typing/toggle.lua
  why: "dispatcher(actions) :45-55 duck-types {start, stop, state} with state() → phase | {phase=}."

# MUST READ — the harness idioms to COPY (file-local builders) and the runner
- file: integrations/neovim/tests/target_guard_test.lua
  why: "new_state :67, make_api :96 (nvim facade over the state), make_mock_vim :157 (queueing
        schedule + notify), make_client :165, flush :211 — copy :64-223 into actions_test.lua."
- file: integrations/neovim/tests/splice_test.lua
  why: "new_world :64-160 — the recorder deps (w.deps) + ORDER helpers idx/before :217-231; copy the
        deps block so set_text mutates the SAME mock state's lines/cursor/tick the api facade reads."
- file: integrations/neovim/tests/ui_test.lua
  why: "ok/eq/case kit :41-70 and the `ALL GREEN (N pass, M fail)` reporting style."
- file: integrations/neovim/tests/run.sh
  why: "Levels run as separate headless nvim invocations (:33-43). Add ONE Level 2e line after 2d."
  critical: "Caller wraps ≥150 s (AGENTS.md two-timeout rule); the new line gets its own inner timeout 60."

# MUST READ — the docs surface (Mode A)
- file: integrations/neovim/README.md
  why: ":117 '## Target pinning & invalidation' … :180 '### Wiring' (append the controller wiring +
        target lifetime after the run.sh paragraph); :186 '## Splice verification' … :240-252 the
        verification API paragraph (append the splice-ownership paragraph)."
  critical: "Terse table/paragraph voice; no changelog voice; em-dashes reproduced exactly; do NOT
             claim setup()/ :VoiceTyping."
```

### Current Codebase tree (excerpt, baseline verified GREEN)

```bash
integrations/neovim/
  lua/voice_typing/{init,protocol,transport,client,guard,target,splice,statusline,toggle}.lua   # landed libraries; unwired
  tests/{run.sh,run.lua,vectors.lua,client_fake_test.lua,target_guard_test.lua,splice_test.lua,
         ui_test.lua,transport_pipe_test.lua,fake_peer.py,pty_undo_probe.py,splice_pty.lua}     # hermetic suites
  README.md
# NO actions.lua, NO actions_test.lua yet. client.lua/client_fake_test.lua are being edited by T1.S2 (parallel).
```

### Desired Codebase tree

```bash
integrations/neovim/lua/voice_typing/actions.lua   # NEW — M.new(deps) → {start,stop,cancel,lost,state,close}
integrations/neovim/tests/actions_test.lua         # NEW — 11 hermetic cases (mock world + recording fake client + real guard/splice)
integrations/neovim/tests/run.sh                   # EDIT — + "== Level 2e: actions controller suite (P1.M3.T2.S1) ==" line
integrations/neovim/README.md                      # EDIT — §Wiring + splice ownership (Mode A)
# NOTHING ELSE. No init.lua/toggle.lua/client.lua/guard/splice/target/statusline edits; no Pi; no daemon.
```

### Known Gotchas

```python
# CRITICAL #1 — RELEASE ≠ REVOKE. guard:revoke() WRITES a lost frame (it calls deps.client():lost()).
#   On a terminal wire (ended/loss/error/close) release with guard:detach() ONLY. revoke() is used
#   in exactly ONE place: the explicit lost() entry (and by the guard's own observers).

# CRITICAL #2 — CANCEL DETACHES FIRST. guard:detach() BEFORE client:cancel(): with observers still
#   attached, a mode/cursor event during the cancel would revoke → client:lost() → TWO terminal
#   frames (cancel + lost) for one local cancel. After detach no observer can fire.

# CRITICAL #3 — ONE TERMINAL FRAME PER GENERATION. Both cancel() and lost() check guard.dead
#   (sticky, set synchronously inside revoke) BEFORE writing: if an observer already sent lost,
#   cancel() becomes a no-op release. Mark rec.state="closing" BEFORE the first wire write so the
#   sibling entry (and on_offer) sees a non-active generation.

# CRITICAL #4 — STOP KEEPS THE TARGET PINNED. stop() calls client:stop() and NOTHING else — no
#   detach, no revoke, no release. The drain offer (T1.S2: Stop keeps the sink) must still find a
#   live guard to splice + ACK; release happens on on_ended.

# CRITICAL #5 — PIN BEFORE ANY NETWORK I/O; A REFUSAL CREATES NO CLIENT. The guard's deps.client
#   closure returns rec.client (nil until after the pin) — a revoke in the pin→client window sends
#   no lost frame; the controller detects guard.dead right after creating the client and never
#   starts it (no session nobody watches). A second `start()` while active refuses (no resume).

# CRITICAL #6 — on_offer IS THE ONLY splice.apply CALLER AND IT RE-CHECKS ITS GENERATION. The
#   closure captures `rec`; it returns unless `cur == rec and rec.state == "active"` and the guard
#   is live. The real client also drops stale scheduled closures (_gen) — the controller's check is
#   the belt-and-suspenders for restart-after-cancel (test #6). NEVER splice against "the current
#   client" looked up at run time.

# CRITICAL #7 — EXPLICIT FAN-OUT, NO tbl_extend. Each callback = `if stale() then return end;
#   sl.X(...) if present; controller handler; user callback`. Shallow merging two tables with the
#   same on_ended key would drop one side's cleanup or UI (adapters.md). Statusline callbacks come
#   from a FRESH statusline_callbacks() call per generation.

# CRITICAL #8 — WARNINGS ARE CONDITIONAL AND CARRY NO TRANSCRIPT. Recovery hint (`voicectl recover
#   <id>`) only when rec.offers_seen > 0 (text may have been in flight) and the end is recoverable
#   or a loss; setup/refusal warnings once with the exact reason. Never the recognized text.

# CRITICAL #9 — THE CONTROLLER NEVER EDITS. No nvim_buf_set_lines, no keys, no commands, no
# setup(), no user command, no <Plug>. Everything vim-touching is injected (vim/api/splice_deps/
# statusline_callbacks/warn) so the suite is hermetic. toggle.lua is NOT required by actions.lua
# (the test requires it only for the dispatcher-compat case).

# CRITICAL #10 — README ANCHORS ARE DISJOINT FROM T1.S2's. Edit ONLY the §Wiring paragraph (:180-185)
#   and append after the Splice verification API paragraph (:240-252). Use the `edit` tool with
#   unique oldText anchors; never rewrite rows :55-84 or :33-36.

# GOTCHA #11 — THE TEST BUILDERS ARE FILE-LOCAL. target_guard_test.lua / splice_test.lua run their
#   cases at load; you cannot `require` their helpers. COPY the minimal builders (ranges in the
#   research §4) into actions_test.lua and make ONE shared mock state: the api facade AND the
#   splice recorder must read/mutate the same `s.lines / s.cursor / s.tick` so a splice's set_text
#   advances the tick the guard's observers see.

# GOTCHA #12 — GATE COMMAND. `timeout 150 sh integrations/neovim/tests/run.sh` (bash-tool timeout
#   ≥ 200). Fast iteration: `timeout 60 nvim --headless -u NONE -i NONE -n -S tests/actions_test.lua`.
#   Baseline (pre-change) is ALL GREEN; if T1.S2 lands mid-run, run.lua's count changes — that is
#   expected, not a regression. mypy N/A; no daemon/mic/model.
```

## Implementation Blueprint

### Data models and structure

```lua
-- actions.lua (stdlib + voice_typing.guard / splice / statusline; init lazily for socket_path)
M.new(deps) -> { start(), stop(), cancel(), lost(), state(), close() }
-- private generation record (one per successful Start):
rec = { gen = n, client = <client|nil>, guard = <TargetGuard>, state = "pinning"|"active"|"closing"|"ended",
        reason = nil, offers_seen = 0 }
-- deps (ALL injectable):
--   vim, api, client_factory(spec), socket_path(), splice_deps, statusline_callbacks(),
--   client_deps (transport_factory + timers/schedule forwarded into spec), send_context,
--   excluded_ft, paste_marker, session_id, warn(msg), callbacks {on_start,on_end,on_loss,on_error,on_refused}
-- state() -> { phase = "idle"|<client state>|"ended", generation, pinned, reason }  (toggle.dispatcher-compatible)
```

### Implementation Tasks (ordered)

```yaml
Task 0: PREFLIGHT (read-only)
  - RUN (from integrations/neovim):
      sed -n '161,179p' lua/voice_typing/target.lua     # confirm the seed shape (context_text field) used by client:start
      sed -n '378,395p' lua/voice_typing/guard.lua      # confirm detach() is idempotent / safe when not attached
      sed -n '203,219p' lua/voice_typing/client.lua     # confirm close() is local teardown (no wire frame)
      test ! -e lua/voice_typing/actions.lua && test ! -e tests/actions_test.lua && echo "targets absent"
      cd ../.. && timeout 150 sh integrations/neovim/tests/run.sh 2>&1 | tail -1     # ALL GREEN (bash-tool timeout ≥ 200)
  - If the seed field differs from `pinned.seed.context_text`, adjust ONE line in Task 2 (flagged).
  - If detach() is not idempotent, wrap the release call in a `rec.detached` flag (flagged).

Task 1: CREATE lua/voice_typing/actions.lua — write the Task 1 SOURCE verbatim (two flagged lines allowed).
Task 2: CREATE tests/actions_test.lua — Task 2 SOURCE (fake client + cases) with the copied builders (Task 2 notes).
Task 3: EDIT tests/run.sh — insert ONE line after the Level 2d block (Task 3 SOURCE).
Task 4: EDIT README.md (Mode A) — two anchored edits (Task 4 SOURCE).
Task 5: VALIDATE — run.sh ALL GREEN (Level 2e included); git status == 4 files; grep guards. No commit unless directed.
```

#### Task 1 SOURCE — `integrations/neovim/lua/voice_typing/actions.lua` (write verbatim)

```lua
-- lua/voice_typing/actions.lua — the single-generation actions controller (BUG-004; PRD §4.8.1 D).
--
-- Composes the landed libraries — target.lua (eligibility + seed), guard.lua (sticky
-- invalidation), splice.lua (ONE verified edit + ACK), statusline.lua (indicator
-- callbacks) and client.lua (the v1 session) — into the Start/Stop/Cancel lifecycle.
-- P1.M3.T2.S2 (setup, Lua action entry points, :VoiceTyping, opt-in <Plug>) and
-- toggle.lua's dispatcher consume the closures new() returns. This module binds NO
-- keys, creates NO user command, defines NO setup() and edits NO buffer itself.
--
-- TARGET LIFETIME (one generation):
--   Start  — pin FIRST: target.pin_target decides eligibility (Insert mode, modifiable,
--            not excluded; the context seed unless send_context=false) BEFORE any
--            network I/O. A refusal creates no client and writes nothing. On success a
--            FRESH client + guard are created for this generation on the canonical XDG
--            socket (init.socket_path — never a /tmp fallback) and the client is started
--            with the pinned seed. The guard's deps.client closure resolves ONLY this
--            generation's client.
--   Stop   — client:stop() only. The guard STAYS pinned so the daemon's drain offer still
--            verifies + ACKs (PRD §4.8.1 C: "stop drains, retaining the editor as sink").
--   Cancel — mark closing → guard:detach() FIRST (no observer can revoke afterwards) →
--            client:cancel() exactly once. Delivery is dead from that instant.
--   Lost   — a guard observer revokes (sticky) → client:lost() exactly once; or lost()
--            → guard:revoke("user"). ONE terminal frame per generation: cancel() after the
--            guard is already dead is a no-op (lost already won).
--   Release — guard:detach() (NEVER revoke: that writes a lost frame) ONCE on ended /
--            loss / error / close. A new Start after release makes a NEW generation; a
--            retained closure from an old generation never touches the new client.
--
-- SPLICE OWNERSHIP: the on_offer callback below is the ONLY production caller of
-- splice.apply. It runs in the client's scheduled turn, re-checks its own generation
-- and the guard's liveness, then delegates — splice.apply alone verifies (text / caret /
-- changedtick) and ACKs. No second edit, padding or ACK path exists here.
--
-- CALLBACK FAN-OUT is explicit: every client callback invokes the statusline callback
-- (if any) AND the controller handler AND the user lifecycle callback — never a shallow
-- tbl_extend (duplicate names would silently drop one side's cleanup or UI). Warnings
-- are conditional: a recovery hint only when an offer was seen this generation (text may
-- have been in flight), never the transcript. No fallback, no auto-retry, no resume.

local guard_mod = require("voice_typing.guard")
local splice = require("voice_typing.splice")
local statusline = require("voice_typing.statusline")

local M = {}

local RECOVER_HINT = "voice-typing: unconfirmed text may be recoverable with `voicectl recover %s`"

-- deps (ALL injectable; tests pass fakes for everything vim-touching):
--   vim                  the vim globals table (schedule / notify / api); default _G.vim
--   api                  the nvim API facade; default vim.api (nil → pin refuses "not_mounted")
--   client_factory       function(spec) -> client (spec = the client.new deps table)
--   socket_path          function() -> path | nil, reason (default voice_typing.init.socket_path)
--   splice_deps          the splice.apply seam (nil = the real nvim API)
--   statusline_callbacks function() -> callbacks table (default statusline.callbacks())
--   client_deps          extra keys forwarded into the spec (transport_factory, clock,
--                        set_timer, clear_timer, schedule)
--   send_context (default true), excluded_ft, paste_marker, session_id — pin opts
--   warn(msg)            default vim.notify at WARN
--   callbacks            user lifecycle: on_start(gen), on_end(reason, recoverable),
--                        on_loss(reason), on_error(code), on_refused(reason)
function M.new(deps)
  deps = deps or {}
  local vim = deps.vim or _G.vim
  local api = deps.api or (vim and vim.api) or nil
  local socket_path = deps.socket_path
    or function()
      return require("voice_typing.init").socket_path()
    end
  local splice_deps = deps.splice_deps
  local statusline_callbacks = deps.statusline_callbacks or statusline.callbacks
  local warn = deps.warn or function(msg)
    if vim and vim.notify then
      vim.notify(msg, (vim.log and vim.log.levels and vim.log.levels.WARN) or 4)
    end
  end
  local pin_opts = {
    send_context = deps.send_context ~= false,
    excluded_ft = deps.excluded_ft,
    paste_marker = deps.paste_marker,
  }
  local user = deps.callbacks or {}

  local self = { gen = 0 }
  local cur = nil -- the current generation record (nil = idle)

  local function fire(name, ...)
    local fn = user[name]
    if fn then
      fn(...)
    end
  end

  local function session_id(rec)
    local c = rec and rec.client
    if c and c.id then
      local ok, id = pcall(c.id, c)
      if ok and id then
        return id
      end
    end
    return "?"
  end

  -- Release = stop observing. NEVER revoke here (the wire is already terminal and revoke
  -- writes a lost frame). Idempotent: guard:detach() is a no-op when already detached.
  local function release(rec)
    if rec.guard and not rec.detached then
      rec.detached = true
      pcall(rec.guard.detach, rec.guard)
    end
  end

  local function finish(rec, kind, reason, recoverable)
    if rec.state == "ended" then
      return
    end
    rec.state = "ended"
    rec.reason = reason
    release(rec)
    if kind == "ended" then
      if recoverable and rec.offers_seen > 0 then
        warn(string.format(RECOVER_HINT, session_id(rec)))
      end
      fire("on_end", reason, recoverable)
    elseif kind == "loss" then
      if rec.offers_seen > 0 then
        warn(string.format(RECOVER_HINT, session_id(rec)))
      end
      fire("on_loss", reason)
    else
      warn("voice-typing: dictation failed (" .. tostring(reason) .. ")")
      fire("on_error", reason)
    end
  end

  -- ONE callbacks table per generation. Explicit fan-out: statusline → controller → user.
  -- Every closure resolves ONLY its own generation (a retained closure from a previous
  -- generation is stale and does nothing).
  local function build_callbacks(rec)
    local sl = statusline_callbacks()
    local function stale()
      return cur ~= rec or rec.state == "ended"
    end
    return {
      on_state = function(state)
        if stale() then
          return
        end
        if sl.on_state then
          sl.on_state(state)
        end
      end,
      on_listening = function(seeded, why)
        if stale() then
          return
        end
        if sl.on_listening then
          sl.on_listening(seeded, why)
        end
      end,
      on_finishing = function()
        if stale() then
          return
        end
        if sl.on_finishing then
          sl.on_finishing()
        end
      end,
      on_ended = function(reason, recoverable)
        if stale() then
          return
        end
        if sl.on_ended then
          sl.on_ended(reason, recoverable)
        end
        finish(rec, "ended", reason, recoverable)
      end,
      on_loss = function(reason)
        if stale() then
          return
        end
        if sl.on_loss then
          sl.on_loss(reason)
        end
        finish(rec, "loss", reason, nil)
      end,
      on_error = function(code)
        if stale() then
          return
        end
        if sl.on_error then
          sl.on_error(code)
        end
        finish(rec, "error", code, nil)
      end,
      on_offer = function(offer)
        -- The ONLY production splice caller. A stale / closing generation never mutates;
        -- a dead or un-pinned guard means lost() already went out. splice.apply alone
        -- verifies + ACKs — nothing here inspects or re-implements its outcome.
        if stale() or rec.state ~= "active" then
          return
        end
        if not rec.guard.live or rec.guard.dead then
          return
        end
        rec.offers_seen = rec.offers_seen + 1
        splice.apply(rec.guard, rec.client, offer, splice_deps)
      end,
    }
  end

  local function start()
    if cur and cur.state == "active" then
      warn(string.format("voice-typing: already active (generation %d)", cur.gen))
      return false -- no resume / no second session on a live generation
    end
    if cur then -- a finished / closing generation: make sure it is fully released
      release(cur)
      if cur.client and cur.client.close then
        pcall(cur.client.close, cur.client)
      end
      cur = nil
    end
    local path, err = socket_path()
    if not path then
      warn(err or "voice-typing: cannot locate the control socket")
      fire("on_refused", "setup")
      return false
    end
    -- ORDER IS THE LAW: pin FIRST. Nothing touches the pipe before an eligible target.
    local n = self.gen + 1
    local rec = { gen = n, state = "pinning", offers_seen = 0, reason = nil }
    local g = guard_mod.new({
      api = api,
      vim = vim,
      client = function()
        return rec.client -- this generation ONLY (nil until created below)
      end,
    })
    local pinned = g:pin(pin_opts)
    if not pinned.ok then
      fire("on_refused", pinned.reason)
      warn("voice-typing: start refused — " .. tostring(pinned.reason))
      return false
    end
    rec.guard = g
    rec.state = "active"
    self.gen = n
    cur = rec
    local spec = {}
    for k, v in pairs(deps.client_deps or {}) do
      spec[k] = v
    end
    spec.path = path
    spec.callbacks = build_callbacks(rec)
    rec.client = deps.client_factory(spec)
    -- An observer may have revoked between the pin (which attaches) and now: the guard's
    -- lost() found no client, so never start a session nobody watches.
    if g.dead then
      rec.state = "ended"
      release(rec)
      if rec.client.close then
        pcall(rec.client.close, rec.client)
      end
      cur = nil
      fire("on_loss", g.revocation_reason or "target_lost")
      return false
    end
    local seed_text = pinned.seed and pinned.seed.context_text or "" -- (preflight: confirm the seed field)
    local started = rec.client:start(seed_text)
    if not started then
      rec.state = "ended"
      release(rec)
      cur = nil
      fire("on_refused", "start_rejected")
      return false
    end
    fire("on_start", n)
    return true
  end

  local function stop()
    if not cur or cur.state ~= "active" then
      return false
    end
    cur.client:stop() -- graceful: the guard STAYS pinned; the drain offer still splices + ACKs
    return true
  end

  local function cancel()
    if not cur or cur.state ~= "active" then
      return false
    end
    local rec = cur
    if rec.guard.dead then -- an observer already sent lost(); never a second terminal frame
      rec.state = "ended"
      release(rec)
      return false
    end
    rec.state = "closing"
    rec.guard:detach() -- FIRST: no observer can revoke (→ lost) during the cancel
    rec.client:cancel() -- exactly once (the client itself ignores repeats)
    return true
  end

  local function lost()
    if not cur or cur.state ~= "active" then
      return false
    end
    local rec = cur
    if rec.guard.dead then
      return false -- lost already sent by an observer
    end
    rec.state = "closing"
    rec.guard:revoke("user") -- sticky: detach + client:lost() exactly once
    return true
  end

  local function close()
    local rec = cur
    cur = nil
    if not rec then
      return
    end
    if rec.state == "active" then
      rec.state = "closing"
      if not rec.guard.dead then
        rec.guard:detach() -- no observer can turn this into a lost frame
        pcall(rec.client.cancel, rec.client) -- ONE cancel so the daemon frees the session now
      end
    end
    release(rec) -- idempotent
    rec.state = "ended"
    if rec.client and rec.client.close then
      pcall(rec.client.close, rec.client)
    end
  end

  local function state()
    if not cur then
      return { phase = "idle", generation = self.gen, pinned = false }
    end
    local rec = cur
    local phase
    if rec.state == "ended" or not rec.client then
      phase = "ended"
    else
      phase = rec.client:state()
    end
    return {
      phase = phase,
      generation = rec.gen,
      pinned = rec.state == "active" and rec.guard.live and not rec.guard.dead,
      reason = rec.reason,
    }
  end

  return {
    start = start,
    stop = stop,
    cancel = cancel,
    lost = lost,
    state = state,
    close = close,
  }
end

return M
```

#### Task 2 SOURCE — `integrations/neovim/tests/actions_test.lua`

**Builders (copy, do not import — Gotcha #11):** copy `ok/eq/repr` + `new_state` + `make_api` +
`make_mock_vim` + `flush` from `tests/target_guard_test.lua:28-223` and the recorder `deps` block
of `new_world` from `tests/splice_test.lua:97-156`, then make them share ONE state table `s`:

```lua
-- make_splice_deps(s): the recorder seam over the SAME mock state the api facade reads.
local function make_splice_deps(s)
  s.calls = s.calls or {}
  local function rec(name) s.calls[#s.calls + 1] = { name = name } end
  return {
    get_lines = function(buf, from, to) rec("get_lines"); return { s.lines[1] } end,
    set_text = function(buf, r0, c0, r1, c1, lines)
      rec("set_text"); local line = s.lines[1]; s.lines[1] = line:sub(1, c0) .. lines[1] .. line:sub(c1 + 1)
      s.tick = s.tick + 1
    end,
    get_cursor = function() rec("get_cursor"); return { s.cursor[1], s.cursor[2] } end,
    set_cursor = function(_, pos) rec("set_cursor"); s.cursor = { pos[1], pos[2] } end,
    get_changedtick = function() rec("get_changedtick"); return s.tick end,
    cmd = function() rec("cmd") end, -- the undo boundary
    warn = function(msg) s.warns = s.warns or {}; s.warns[#s.warns + 1] = msg end,
  }
end
```

**Recording fake client (pinned contract):**

```lua
local FakeClient = {}; FakeClient.__index = FakeClient
local function new_fake_client(s, spec)
  local c = setmetatable({ spec = spec, cbs = spec.callbacks or {}, calls = {}, state = "idle",
    acks = {}, disabled = false, closed = 0 }, FakeClient)
  s.clients[#s.clients + 1] = c
  return c
end
function FakeClient:log(name) self.calls[#self.calls + 1] = name end
function FakeClient:id() return "11111111-2222-4333-8444-555555555555" end
function FakeClient:start(ctx) self:log("start"); self.ctx = ctx; self.state = "connecting"; return true end
function FakeClient:stop() self:log("stop"); self.state = "finishing" end
function FakeClient:cancel() if self.disabled then return end self:log("cancel"); self.disabled = true; self.state = "finishing" end
function FakeClient:lost() if self.disabled then return end self:log("lost"); self.disabled = true; self.state = "finishing" end
function FakeClient:ack(seq) self:log("ack"); self.acks[#self.acks + 1] = seq; return true end
function FakeClient:close() self.closed = self.closed + 1 end
function FakeClient:emit(name, ...) -- mirrors the real client's scheduled dispatch
  local cb = self.cbs["on_" .. name]
  if cb then self.spec.schedule and self.spec.schedule(function() cb(...) end) or cb(...) end
end
```

**Harness `build(over)`:** `s = new_state(over)` (mode `"i"`, lines `{"hello world"}`, cursor `{1, 11}`,
tick 1, clients `{}`, warns `{}`); `s.api = make_api(s)`; `s.vim = make_mock_vim(s)`; `s.deps =
make_splice_deps(s)`; a `sl` spy table for every statusline callback; `user` spies; `actions =
actions_mod.new({ vim = s.vim, api = s.api, client_factory = function(spec) return new_fake_client(s, spec) end,
socket_path = over.socket_path or function() return "/run/user/1000/voice-typing/control.sock" end,
splice_deps = s.deps, statusline_callbacks = function() return sl end, warn = s.warns.push,
callbacks = user, client_deps = { schedule = s.vim.schedule } })`. `flush(s)` runs the queued
closures. `count(s, name)` counts `s.calls` entries / client `calls` by name.

**The 11 cases (research §5 matrix) — names + the load-bearing assertions:**

| # | `case("…")` | Must hold |
|---|---|---|
| 1 | `refusal_no_arm` | `new_state({mode="n"})` → `start()==false`; `#s.clients==0`; `user.on_refused=="unsupported_mode"`; `#s.warnings==1`; no statusline cb touched |
| 2 | `one_verified_edit_and_ack` | `start()==true`; `c:emit("listening", false, "none")` flush; `c:emit("offer", {seq=1, text=" and more"})` flush → `count(set_text)==1`, `#c.acks==1 and c.acks[1]==1`, `s.lines[1]=="hello world and more"`, `s.cursor[2]==21`, `user.on_start==1`, `sl.on_listening` fired |
| 3 | `stop_in_flight` | offer 1 applied → `actions.stop()==true` → `c.calls` has NO `"lost"/"cancel"`; `guard` still `live and not dead` (reach it via a `get_rec()` test hook — expose `actions._rec` for tests OR assert `state().pinned==true`) → `c:emit("offer",{seq=2,text=" tail"})` → `#c.acks==2`, text exact → `c:emit("state","ended")`, `c:emit("ended","stopped",false)` → `state().phase=="ended"`, `user.on_end==("stopped",false)`, `#s.warnings==0` |
| 4 | `cancel_once_detach_first` | `actions.cancel()==true` → ORDER: the guard detach is recorded BEFORE `c.calls` "cancel" (add a `detach` recorder via `make_mock_vim`'s augroup/autocmd removal or a `sl`-style hook; simplest: wrap `s.api.nvim_del_autocmd` to log `"detach"`) → `count(cancel)==1`; `actions.cancel()==false`, still 1; `c:emit("offer",{seq=2,…})` → no `set_text`, `#c.acks` unchanged |
| 5 | `lost_once_then_cancel_noop` | `fire_mode(s, "n")` (the mock's mode change → observer) → `count(lost)==1`; `user.on_loss` fired after flush; `actions.cancel()==false`; total terminal frames (cancel+lost) == 1; `state().phase=="ended"` |
| 6 | `stale_offer_after_restart` | gen1: `c1:emit("offer",{seq=1,text=" X"})` WITHOUT flush; `cancel()`; `c1:emit("state","ended")`+`("ended","cancelled",true)` flush; `start()` → gen2 `c2`; NOW flush the held gen-1 closure → `count(set_text)==0`, `#c2.acks==0`, `s.lines[1]=="hello world"`; then `c2:emit("offer",{seq=1,text=" Y"})` → applied + acked on `c2` |
| 7 | `idempotent_teardown` | `close()` twice → no error; `start()`; `cancel()`; `close()` → `c.closed==1`, frames unchanged; `close()` when idle → no error, `#s.clients` unchanged |
| 8 | `setup_error` | `socket_path=function() return nil, "voice-typing: XDG_RUNTIME_DIR is not set" end` → `start()==false`, `#s.clients==0`, `s.warnings[1]` contains `"XDG_RUNTIME_DIR"`, `user.on_refused=="setup"` |
| 9 | `explicit_fan_out` | for state/listening/finishing/ended/loss/error: each event fires the `sl` spy AND (for ended/loss/error) the `user` spy; both see the same args |
| 10 | `conditional_warnings` | no offers → loss → `#s.warnings==0`; offers seen → `ended("timeout", true)` → exactly 1 warning containing `"voicectl recover"`, NOT containing `"hello"`/the offer text |
| 11 | `state_and_toggle_compat` | `state().phase` idle → connecting (after start) → listening → finishing (after stop) → ended; `.generation` increments across restart; `toggle.dispatcher(actions)` with phase listening calls `stop()` (fake client logs "stop"); with idle calls `start()` (client count +1) |

Report `actions_test: ALL GREEN (N pass, M fail)` / exit 1 naming the failing case (ui_test style).

#### Task 3 SOURCE — `tests/run.sh` (insert after the Level 2d block, before Level 3)

```sh
echo "== Level 2e: actions controller suite (P1.M3.T2.S1) =="
timeout 60 "$NVIM" --headless -u NONE -i NONE -n -S tests/actions_test.lua || status=1
```

#### Task 4 SOURCE — README.md (Mode A; two anchored edits)

After the `### Wiring` paragraph (ends ``…new modules automatically.``), append:

```markdown

**Controller wiring (`actions.lua`, P1.M3.T2.S1).** `actions.new(deps)` composes the libraries into
one generation at a time: `start()` pins FIRST via `target.pin_target` (eligibility + the context
seed unless `send_context=false`) and refuses with the exact reason BEFORE any network I/O — no
client exists on a refusal; on a successful pin a FRESH `client` + `TargetGuard` are created for that
generation on `init.socket_path()`'s canonical socket and `client:start(seed)` is called. The guard's
`deps.client` closure resolves only its own generation. `stop` is `client:stop()` alone — the target
stays pinned so the daemon's drain offer still verifies + ACKs; `cancel` marks the generation
closing, detaches the guard FIRST, then writes ONE cancel; `lost` is `guard:revoke("user")` (the
guard's own observers take the same path) — one terminal frame per generation, and `cancel` after a
guard-initiated revoke is a no-op. Release is `guard:detach()` (never `revoke`, which writes a lost
frame), exactly once on `ended` / loss / error / `close()`. Statusline callbacks, the controller's
handlers and user `callbacks` (`on_start`/`on_end`/`on_loss`/`on_error`/`on_refused`) are fanned out
explicitly per callback — never `tbl_extend`ed. Warnings are conditional (a `voicectl recover <id>`
hint only when an offer was seen; never the transcript). No fallback, retry or resume: a second
`start()` on a live generation refuses. The public `setup()`/`:VoiceTyping`/`<Plug>` surface is the
next task (P1.M3.T2.S2) — `actions.new()` is internal until then.
```

After the Splice verification API paragraph (ends ``…the editor qualification is T10c's (P1.M2.T3.S3).``), append:

```markdown

**Splice ownership.** `splice.apply` has exactly ONE production caller: the `on_offer` callback
built by `actions.lua` for each generation. It runs in the client's scheduled turn, re-checks its own
generation (`cur == rec`, state `active`) and the guard's liveness, then delegates — `apply` alone
verifies (text / caret / changedtick inside the own-mutation bracket) and ACKs, exactly once, last.
The controller never edits, pads or acknowledges on its own; a stale closure retained across a
restart never splices against the next client.
```

### Implementation Patterns & Key Details

```lua
-- ORDER IS THE LAW on Start (Critical #5):
local g = guard_mod.new({ api = api, vim = vim, client = function() return rec.client end })
local pinned = g:pin(pin_opts)            -- eligibility + seed; attaches observers on success
if not pinned.ok then fire("on_refused", pinned.reason); return false end   -- NO client, NO pipe
rec.client = deps.client_factory(spec)    -- fresh per generation
if g.dead then ... never start ... end    -- an observer won the pin→client window
rec.client:start(pinned.seed and pinned.seed.context_text or "")

-- Cancel: detach FIRST, then ONE frame (Critical #2/#3):
rec.state = "closing"; rec.guard:detach(); rec.client:cancel()
-- Lost: the guard's sticky revoke is the single writer (Critical #1/#3):
rec.state = "closing"; rec.guard:revoke("user")   -- detach + client:lost() once

-- Release ≠ revoke (Critical #1):  release(rec) → guard:detach() once; never lost() here.
-- Fan-out (Critical #7):            if stale() then return end; sl.X(...); <controller>; fire("on_X", ...)
-- on_offer (Critical #6):           if stale() or rec.state ~= "active" then return end
--                                    if not rec.guard.live or rec.guard.dead then return end
--                                    splice.apply(rec.guard, rec.client, offer, splice_deps)  -- the ONLY call
```

### Integration Points

```yaml
CONSUMED (landed modules; unchanged):
  - voice_typing.guard: "new({api,vim,client}) / :pin(opts) / :detach() / :revoke(reason) / .live / .dead"
  - voice_typing.splice: "apply(guard, client, offer, deps) — the sole verified edit + ACK"
  - voice_typing.statusline: "callbacks() — the indicator's client_callbacks table"
  - voice_typing.client: "new(spec) / start(ctx) / stop / cancel / lost / ack / close / state / id"
  - voice_typing.init: "socket_path() (lazy default; init NOT edited — no import cycle)"
CONSUMED BY (next tasks; zero wiring here):
  - P1.M3.T2.S2: "require('voice_typing').setup(opts) builds actions.new(...) and exposes Lua
                  actions + :VoiceTyping start|stop|cancel + toggle.register/register_plug"
  - toggle.dispatcher: "duck-types {start, stop, state} — state() returns {phase=…}"
NO config keys, NO feedback/wire changes, NO daemon changes, NO new dependencies.
TEST GATE:
  - tests/run.sh: "+ Level 2e (actions_test.lua) — hermetic, headless nvim, inner timeout 60"
```

## Validation Loop

> The gate is the repo's own Lua runner (headless nvim, inner timeouts). FULL PATHS. No daemon/mic/model.

### Level 1: Syntax (run.sh Level 1 globs every module — actions.lua is covered automatically)

```bash
cd /home/dustin/projects/voice-typing/integrations/neovim
SYNTAX_FILE=lua/voice_typing/actions.lua timeout 20 nvim --headless -u NONE -i NONE -n \
  -c 'lua assert(loadfile(os.getenv("SYNTAX_FILE")))' -c 'qa!' && echo "L1 OK actions.lua"
SYNTAX_FILE=tests/actions_test.lua timeout 20 nvim --headless -u NONE -i NONE -n \
  -c 'lua assert(loadfile(os.getenv("SYNTAX_FILE")))' -c 'qa!' && echo "L1 OK actions_test.lua"
# Purity: the module requires only guard/splice/statusline (+ init lazily); no toggle/typing/keys/commands.
grep -nE 'require\("voice_typing\.[a-z_]+"\)' lua/voice_typing/actions.lua
grep -nE 'keymap|nvim_create_user_command|setup =|nvim_buf_set_lines' lua/voice_typing/actions.lua   # expect: no match
```

### Level 2: The new suite (fast iteration) + the full gate

```bash
cd /home/dustin/projects/voice-typing/integrations/neovim
timeout 60 nvim --headless -u NONE -i NONE -n -S tests/actions_test.lua 2>&1 | tail -3
# Expected: "actions_test: ALL GREEN (N pass, 0 fail)"; a failure names its case.
cd /home/dustin/projects/voice-typing
timeout 150 sh integrations/neovim/tests/run.sh 2>&1 | grep -E "GREEN|FAIL|pass|assertions"   # bash-tool timeout ≥ 200
# Expected: every suite green incl. the new Level 2e line; "run.sh: ALL GREEN".
```

### Level 3: Behavioural spot-probe (real guard + real splice over a recorder, no daemon)

```bash
cd /home/dustin/projects/voice-typing/integrations/neovim
timeout 30 nvim --headless -u NONE -i NONE -n -c 'lua package.path = "lua/?.lua;" .. package.path' \
  -c 'lua local A = require("voice_typing.actions"); print(type(A.new), type(A.new({}).start), type(A.new({}).state))' -c 'qa!'
# Expected: function function function
```

### Level 4: Docs + scope guard

```bash
cd /home/dustin/projects/voice-typing
grep -n "Controller wiring\|Splice ownership" integrations/neovim/README.md        # both paragraphs present
grep -nE "VoiceTyping start|:VoiceTyping" integrations/neovim/README.md | tail -3   # no NEW public-surface claim beyond S2's pending note
git status --short
# Expected (under integrations/neovim/): ?? lua/voice_typing/actions.lua, ?? tests/actions_test.lua, M tests/run.sh, M README.md
#   (+ T1.S2's own M client.lua / M tests/client_fake_test.lua if it landed — NOT this task's edits).
# Any M to init.lua/toggle.lua/guard.lua/splice.lua/target.lua/statusline.lua = SCOPE VIOLATION.
```

## Final Validation Checklist

### Technical Validation
- [ ] `timeout 150 sh integrations/neovim/tests/run.sh` → ALL GREEN incl. `actions_test: ALL GREEN (11 pass, 0 fail)`; all pre-existing suites unchanged.
- [ ] loadfile OK for actions.lua + actions_test.lua; purity greps clean (no keymap/command/setup/set_lines; requires only guard/splice/statusline).
- [ ] Preflight checks done (seed field, detach idempotence, close() wire-free) and the two flagged lines adjusted if needed.

### Feature Validation
- [ ] Pin-before-I/O; refusal creates no client; fresh client+guard per generation; `client:start(seed)`.
- [ ] `on_offer` → `splice.apply` only; one `set_text` + one `ack` per offer; stale/restart closures inert.
- [ ] Stop keeps the pin (drain offer applies); release on `ended` via detach (no warning when `recoverable=false`).
- [ ] Cancel: detach-before-cancel, one frame, late offers inert; Lost: one frame via revoke; `cancel` after revoke = no-op.
- [ ] `close()` idempotent / idle-safe; `client:close` once per generation.
- [ ] Setup error → one warning + `on_refused("setup")`; explicit fan-out to statusline + user callbacks; conditional recover hint without transcript text.
- [ ] `state()` phases + generation; `toggle.dispatcher` compatibility.

### Code Quality Validation
- [ ] Mirrors the module style (header contract comment; Mode A); no duplicated splice/ACK logic; no `tbl_extend`.
- [ ] Only the 4 files changed; no edits to client/guard/splice/target/statusline/init/toggle, Pi, daemon.
- [ ] Suite hermetic (no daemon/mic/model; inner timeouts; run.sh Level 2e line).

### Documentation & Deployment
- [ ] README §Wiring + splice-ownership paragraphs landed (Mode A, terse voice); no `setup()`/`:VoiceTyping` claim.
- [ ] No new env vars/dependencies; the internal callback + target lifetime documented in actions.lua.

## Anti-Patterns to Avoid

- ❌ Don't release with `guard:revoke()` on a terminal wire — it writes a lost frame; use `detach()` (Critical #1).
- ❌ Don't cancel while observers are still attached — detach FIRST or a racing observer produces cancel + lost (Critical #2).
- ❌ Don't let `cancel()` write after a guard-initiated revoke — check `guard.dead`; one terminal frame per generation (Critical #3).
- ❌ Don't detach/revoke/release on Stop — the drain offer must still find a live guard (Critical #4).
- ❌ Don't create the client before the pin succeeds, or start it when the guard died in the pin→client window (Critical #5).
- ❌ Don't look up "the current client" at offer time — the closure must resolve only its own `rec` (Critical #6).
- ❌ Don't `vim.tbl_extend` the statusline and controller callbacks — fan out explicitly (Critical #7).
- ❌ Don't warn unconditionally or include recognized text in any message (Critical #8).
- ❌ Don't add `setup()`, user commands, `<Plug>`s, keymaps, or edit buffers in actions.lua — S2 / the splice own those (Critical #9).
- ❌ Don't edit `client.lua`/`client_fake_test.lua` (T1.S2), `init.lua`/`toggle.lua` (S2), or README rows :33-36/:55-84 (T1.S2's anchors) (Critical #10).
- ❌ Don't try to `require` the other suites' helpers — they are file-local; copy the builders and share ONE mock state (Gotcha #11).
- ❌ Don't run the daemon/mic/model or leave nvim unbounded — inner `timeout 60`, outer ≥150 s (Gotcha #12).

---

**Confidence Score: 9/10** — the composed APIs are pinned with verified shapes, the design laws come
verbatim from adapters.md, the module is ~250 lines of pure composition with everything vim-touching
injected, the suite reuses proven harness builders with a pinned fake-client contract, the gate is
verified green at baseline, and the README anchors are disjoint from the parallel T1.S2 edits. −1:
three small facts are confirmed at preflight rather than here (the `seed.context_text` field name,
`detach()` idempotence, `close()` being wire-free) — each is a one-line adjustment with a flagged
spot in the source and a test that would catch a wrong guess.

# PRP — P1.M3.T3.S1: Remove Pi production smoke telemetry and idle socket traffic (BUG-008)

## Goal

**Feature Goal**: Make the shipped Pi extension's production entry path (`integrations/pi/index.ts`)
**socket-free and telemetry-free** except for the ONE legitimate native v1 connection opened lazily on
an eligible Start. Remove the S1-smoke leftover: the `SocketPeerRuntime` constructed at every
`session_start` (a persistent second connection to the owner-only daemon socket on every start/reload)
and the per-keystroke `{"type":"key","length":N}` / `{"type":"change","revision":N}` frames written from
`editor.onKeyObserved`/`onTextChanged` (which the daemon answers `unknown command: None`). Leave
untouched: TargetGuard's real observation hooks, `xdgControlSocketPath()` canonical resolution, the
lazy native dial in `session.ts`, the indicator, mount/base-once, sticky-unsupported, and reload
behavior. Keep the smoke doubles (`MockRuntime`/`SocketPeerRuntime`/`EditorRuntime`) as **test-only**
code. Migrate — not delete — the wrapper unit test and the PTY smoke legs that currently *require*
the telemetry, so they now prove: normal typing preserved, **zero** connections/frames on start,
reload, and ordinary input, and **exactly one** native connection on an eligible Start, released at
shutdown.

**Deliverable** (4 files modified; nothing else):
1. `integrations/pi/index.ts` — remove the production runtime state, the `fs`/runtime imports, the
   session_start connect block, the shutdown `rt?.close()`, and both telemetry observer assignments.
2. `integrations/pi/runtime.ts` — header/docstrings retitled TEST-ONLY (no code-path change; keep
   `xdgControlSocketPath`/`RuntimeSeamError` production exports).
3. `integrations/pi/test/wrapper.test.ts` — REWRITE the telemetry-pinning test into a
   counting-peer test of the new contract + a static source guard; keep the three runtime-double unit
   tests. Add `peer-close` logging to `test/mock-peer.mjs` (one additive line) for the smoke's
   shutdown-cleanup proof.
4. `tests/pi_wrapper_smoke.py` — migrate legs per research §3 (MOUNT/PRESERVED/LIFECYCLE → zero
   traffic; INVOKE → exactly one connection + v1 wire; new CLEANUP → close observed, no reconnect).
5. `integrations/pi/README.md` — Mode A: mounted-wrapper lifecycle/runtime bullets (L93-103), the
   compatibility table row (L19) and limits (L41-43), and the Development/Tests smoke lines (L114-126,
   L216-222) — distinguishing test-only runtime doubles from the one production native connection.

**Success Definition**:
- (a) `grep -nE 'node:fs|SocketPeerRuntime|MockRuntime|EditorRuntime|type: ?"key"|type: ?"change"|state\.runtime' integrations/pi/index.ts` → **no hits**.
- (b) `cd integrations/pi && timeout 100 node --test test/wrapper.test.ts` → 0 failed (baseline 17/17 at HEAD; after ≥18 pass incl. the new contract + static-guard tests).
- (c) `timeout 180 npm test` → 0 failed across the whole hermetic suite; `timeout 120 npx tsc --noEmit -p .` → clean.
- (d) `timeout 240 env PI_WRAPPER_SMOKE=1 .venv/bin/python tests/pi_wrapper_smoke.py --bin /home/dustin/.local/bin/pi` → exit 0 with PASS lines for zero-traffic start/reload/input, one-connection Start, and shutdown close.
- (e) `git status --porcelain` → exactly the 5 files above (index.ts, runtime.ts, wrapper.test.ts, mock-peer.mjs, pi_wrapper_smoke.py, README.md — 6 paths; no `session.ts`, `guard.ts`, `editor.ts`, `native-client.ts`, daemon, or neovim changes).

## User Persona

**Target User**: the Pi user running the extension against their live daemon (who today gets an
undeclared second connection + a `unknown command: None` reply pair per keystroke for the whole
session), and the next items P1.M3.T3.S2–S4 (BUG-005/BUG-009) that build on a clean `index.ts` input
wiring base.

**Use Case**: Start Pi with the extension → edit normally → nothing touches the daemon socket until
an eligible Start → one v1 connection → Stop/shutdown releases it. `/reload` remounts without any
socket traffic.

**Pain Points Addressed**: undeclared per-keystroke traffic to the user's dictation daemon; a
persistent second connection to the owner-only control socket (the daemon's native owner route is
first-frame-classified — BUG-006's fix makes stray generic connections even less welcome); test
suites that pin the bug as "intended".

## Why

- PRD bugfix h3.7 (BUG-008) names the exact lines (index.ts:146-155, :196-204) and the reproduce
  (`unknown command: None` ×2). `runtime.ts`'s own header says the frame shapes are throwaway and
  "do not build on" them; the adapter README already calls SocketPeerRuntime "superseded by the
  native client for sessions" — yet it ships in the entry path.
- `architecture/adapters.md` (BUG-008/009 section) prescribes exactly this: "Remove the production
  runtime entirely without disabling real target observations, canonical socket path resolution or
  lazy native start… `tests/pi_wrapper_smoke.py`… revise those assertions (not skip them)… verify no
  idle traffic, preserved editor input/render/reload, one valid native connection only upon accepted
  Start and cleanup… Do not connect against the live daemon."
- This is the **input wiring base for P1.M3.T3.S2** (BUG-005 shortcut dispatch): the guard's real
  `onKeyObserved` seam must be the only observer on the mounted editor.

## What

- **index.ts**: delete the `node:fs` import and the `runtime.ts` import; drop `runtime` from `state`
  and from `resetStateForTest`; delete the `editor.onKeyObserved`/`editor.onTextChanged` telemetry
  assignments (do NOT replace them with no-ops — TargetGuard owns those seams at pin time); delete the
  session_start "Runtime seam" try-block; in session_shutdown delete the two runtime lines. Update the
  header's "resources (the runtime seam)" comment to describe the native client as the only resource.
- **runtime.ts**: no code change. Retitle the header: TEST-ONLY doubles; `xdgControlSocketPath` is
  the sole production export (consumed by session.ts). Mark `EditorRuntime`/`MockRuntime`/
  `SocketPeerRuntime` JSDoc `@testOnly`.
- **wrapper.test.ts**: (1) keep the XDG-path tests + the three double tests; (2) REPLACE the
  "session_start connects to a live peer… keys stream" test with
  `session_start/reload/ordinary input open NO socket; an eligible Start opens exactly ONE native connection, released on shutdown`
  using a counting `net.createServer` peer at the isolated canonical XDG path and the ui-tripwire
  `makeRig` recipe (MockEditor-backed guard factory) for the Start leg; (3) ADD a static source-guard
  test: index.ts (comments stripped) must not reference `node:fs`, `SocketPeerRuntime`, `MockRuntime`,
  `"type":"key"`, `"type":"change"`; (4) update the "shutdown clears runtime" test comment + assert no
  connection count change.
- **mock-peer.mjs**: add `conn.on("close", () => log({ type: "peer-close", at: Date.now() }))`.
- **pi_wrapper_smoke.py**: migrate per research §3; docstring legs rewritten.
- **README.md (integrations/pi)**: Mode A edits listed in Deliverable 5.

### Success Criteria

- [ ] index.ts contains no fs/runtime import, no `state.runtime`, no telemetry sends (grep gate (a)).
- [ ] wrapper.test.ts: no-connection-at-start (settle ≥300 ms), no frames on `handleInput`, no new connection across a shutdown+start reload wave; Start → `connections === 1` + `editor-start` frame; shutdown → `connections[0].destroyed`.
- [ ] Static guard test present and green.
- [ ] The three runtime-double unit tests still pass unchanged (doubles stay test-only).
- [ ] Smoke: all migrated legs PASS on `/home/dustin/.local/bin/pi`; INVOKE BLOCKED contract preserved (exit 0 when the PTY can't qualify the pointer).
- [ ] README distinguishes test-only runtime doubles from the one production native connection; no stale "typed key = ONE frame" / "one new peer connection per reload" claims.
- [ ] Scope: only the 6 listed paths changed; `session.ts`/`guard.ts`/`editor.ts`/`native-client.ts`/daemon/neovim untouched.

## All Needed Context

### Context Completeness Check

_Pass._ The research note locates every offending line in index.ts (§0), identifies which runtime.ts
exports are production vs test (§0 — `xdgControlSocketPath` MUST stay because session.ts:17 imports
it), lists the exact tests that pin the bug with their line ranges (§2), gives the proven in-process
Start recipe (`makeRig` in ui-tripwire.test.ts:337-390) to reuse (§1), specifies the smoke migration
leg-by-leg including the one additive `peer-close` log line (§3), records the verified 17/17 baseline
and the validation commands (§5), and maps adjacent items' file ownership (§4).

### Documentation & References

```yaml
# MUST READ — this task's research: exact lines, test map, smoke leg design, commands
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T3S1/research/bug008_telemetry_removal.md
  section: "ALL load-bearing: §0 (lines to delete / exports to keep), §2 (tests that pin the bug), §3 (smoke legs), §5 (commands)."

# MUST READ — the prescribing architecture note (the contract in prose)
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/adapters.md
  why: "Section 'BUG-008 and BUG-009 — no telemetry, accurate warnings': remove the production
        runtime entirely; keep real target observations, canonical path resolution, lazy native start;
        runtime.ts may remain for isolated test helpers; revise (not skip) the smoke assertions;
        verify with wrapper.test.ts + ui-tripwire.test.ts; never connect against the live daemon."
  critical: "BUG-009 (lossMessage) is P1.M3.T3.S4's — do NOT touch session.ts lossMessage here."

# MUST EDIT — the production entry (the bug lives here)
- file: integrations/pi/index.ts
  why: "Delete: L13 fs import; L21 runtime import; L40 state.runtime; L77 reset close; L146-156 the
        two telemetry observer assignments; L189-204 the session_start connect block; L208-216 the
        two shutdown runtime lines. KEEP everything else verbatim — mount/factory (L100-143),
        indicator + onSessionState (L121-129), splice render (L133), TargetGuard factory (L139-145),
        onVoiceAction (L157-160), sticky-unsupported + notify (L166-186), ensureVoiceClient +
        setNotifySink (L205-209), releaseVoiceClient on shutdown (L214), wireVoiceActions (L225)."
  gotcha: "Keep the edit line-local (no reformat) — P1.M3.T3.S2/S3/S4 edit this file next. Do not
           replace the deleted observer assignments with no-ops; TargetGuard owns those seams."

# MUST READ (do NOT edit) — why xdgControlSocketPath must survive
- file: integrations/pi/session.ts
  why: "L17 imports xdgControlSocketPath from ./runtime.ts; L140-150 ensureVoiceClient() resolves the
        canonical path lazily (visible warning + null on missing XDG_RUNTIME_DIR) and creates the
        module-level NativeSessionClient WITHOUT connecting. This is the one legitimate production
        connection path — unchanged. releaseVoiceClient() closes it at shutdown."

# MUST EDIT (docs only) — the doubles file
- file: integrations/pi/runtime.ts
  why: "Retitle the header (L1-12) and the SocketPeerRuntime JSDoc (L78-85) to TEST-ONLY; note that
        xdgControlSocketPath (L20-30) + RuntimeSeamError (L32) are the only production exports. NO
        code change — wrapper.test.ts's three double tests must keep passing byte-for-byte."

# MUST EDIT — the unit test that pins the bug
- file: integrations/pi/test/wrapper.test.ts
  why: "L262-314 is the telemetry-pinning test (asserts 1 connection at start, 2 frames per key) —
        REWRITE. L248-259 shutdown test — comment + no-socket assertion. KEEP L129-210 (xdg path +
        three double tests) and all editor.ts tests. Reuse: the file's own fakeTui/fakeTheme/
        fakeKeybindings/makePi/makeCtx/mouseEvent helpers (L48-127) and the isolated XDG env set at
        L36."
  pattern: "For the Start leg, copy the makeRig recipe from test/ui-tripwire.test.ts:337-390: import
            MockEditor from ./mock-editor.ts, setTargetGuardFactory + TargetGuard +
            currentVoiceClient from ../session.ts / ../src/guard.ts; drive via
            editor.onVoiceAction!('start','pointer'); reply {event:'starting',id} then
            {event:'listening',id,context_seeded:true}; poll with a bounded waitFor (≤2 s)."
  gotcha: "ui-tripwire's FakeV1Peer (L195-240) binds the CANONICAL path from process.env.XDG_RUNTIME_DIR
           — do the same so the lazy native dial actually reaches your counting peer. Reset state
           (resetStateForTest + resetSessionStateForTest) at the top of each new test."

# MUST EDIT (one line) — the PTY smoke's counting peer
- file: integrations/pi/test/mock-peer.mjs
  why: "Add conn.on('close', () => log({ type: 'peer-close', at: Date.now() })) inside the
        createServer callback so the smoke can assert the native connection is released at shutdown.
        Keep the bounded log + pong + timed-event behavior (the smoke's PEER leg is being removed,
        but the timed event is harmless)."

# MUST EDIT — the PTY smoke (migrate legs, do not delete)
- file: tests/pi_wrapper_smoke.py
  why: "L215 (MOUNT requires peer-connect), L222-229 (PRESERVE requires a key frame), L237-242 (PEER
        leg), L262-286 (LIFECYCLE requires +1 connection and a key frame) all REQUIRE the bug.
        Rewrite per research §3: MOUNT → 0 connects/0 frames; PRESERVED → visible text, 0 frames;
        LIFECYCLE moved before INVOKE → reload with connect delta 0, 'z' visible, 0 frames; INVOKE →
        exactly ONE connect + the editor-start v1 wire (existing logic); CLEANUP (new) → second
        /reload → a peer-close appears and connect delta stays 0. Update the module docstring legs."
  gotcha: "Keep the INVOKE BLOCKED contract (results.append(..., True, blocker); exit stays 0) and the
           bounded Peer log reader. Draft row reading must stay in the idle state (the transient
           'starting' indicator renders its own line — see the existing 1.5 s settle). /reload into a
           NONEMPTY draft appends — keep the C-u clear first."

# MUST EDIT (Mode A) — adapter README
- file: integrations/pi/README.md
  why: "L19 compatibility row ('typed key = ONE frame', 'mock-peer socket round-trip + real timer
        event', 'exactly one new peer connection') → new facts; L41-43 limits (mock peer speaks S1
        schema — still true for the INVOKE wire proof); L93-103 bullets 'Lifecycle' (resources =
        the native client, created in session_start, connects lazily on Start) and 'Runtime seam'
        (xdgControlSocketPath is production; EditorRuntime/MockRuntime/SocketPeerRuntime are
        test-only doubles); L114-126 + L216-222 smoke commands/description."

# READ — the proven Start rig to copy
- file: integrations/pi/test/ui-tripwire.test.ts
  why: "L195-240 FakeV1Peer (canonical-path bind, starting+listening reply); L337-390 makeRig; the
        'protocol frames only' assertion at L424-426 is the model for 'no non-protocol frames'."
  critical: "Do NOT edit this file (its L231 comment about the S1 telemetry seam is optional Mode A;
             leave it unless trivial)."

# READ — coordination
- file: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T2S2/PRP.md
  why: "The parallel item touches FIVE files under integrations/neovim/ only — fully disjoint."
```

### Current Codebase tree (excerpt, state at start)

```bash
integrations/pi/
  index.ts              # ← EDIT: remove runtime/telemetry (bug lives at L13,21,40,77,146-156,189-204,208-216)
  runtime.ts            # ← EDIT docs only: TEST-ONLY doubles; keep xdgControlSocketPath/RuntimeSeamError
  session.ts            # READ ONLY — lazy native dial (L140-150); untouched
  editor.ts src/guard.ts native-client.ts net-transport.ts   # READ ONLY — untouched
  README.md             # ← EDIT (Mode A): L19, L41-43, L93-103, L114-126, L216-222
  test/
    wrapper.test.ts     # ← EDIT: rewrite the telemetry-pinning test; add static guard; keep doubles tests
    mock-peer.mjs       # ← EDIT: + peer-close log line
    ui-tripwire.test.ts # READ ONLY (the makeRig recipe to copy)
    mock-editor.ts      # IMPORT (MockEditor) for the Start leg
tests/
  pi_wrapper_smoke.py   # ← EDIT: migrate legs per research §3
```

### Desired Codebase tree with files to be added

No new files. Six modified paths.

### Known Gotchas of our codebase & Library Quirks

```bash
# CRITICAL #1 — DO NOT DELETE xdgControlSocketPath / RuntimeSeamError from runtime.ts. session.ts:17
#   imports it for the ONE legitimate production connection (lazy dial on Start). Only the USE of
#   SocketPeerRuntime/MockRuntime/EditorRuntime by index.ts goes. Grep after:
#     grep -rn 'from "./runtime.ts"' integrations/pi/*.ts   → only session.ts remains.

# CRITICAL #2 — MIGRATE, DON'T DELETE. The wrapper test L262-314 and four smoke legs currently PIN
#   the bug. Deleting them would leave "no connection on start" unproven. Every removed assertion
#   gets an inverse replacement (adapters.md: "revise those assertions (not skip them)").

# CRITICAL #3 — THE MOUNTED EDITOR'S OBSERVER SEAMS BELONG TO TargetGuard. Remove the production
#   onKeyObserved/onTextChanged ASSIGNMENTS entirely; do NOT install no-op lambdas (a no-op would
#   still be overwritten by the guard at pin, but it misdocuments the seam). The guard's real hooks
#   (src/guard.ts) are untouched by this task — P1.M3.T3.S2 changes them next.

# CRITICAL #4 — HERMETICITY: NEVER THE LIVE DAEMON. wrapper.test.ts already forces an isolated
#   XDG_RUNTIME_DIR at module load (L36); the new test must bind its counting peer on THAT dir's
#   canonical path ($XDG_RUNTIME_DIR/voice-typing/control.sock) so the lazy dial is exercised
#   in-process. The PTY smoke already uses an isolated XDG dir + its own tmux -L socket. Never
#   point either at the operator's real $XDG_RUNTIME_DIR.

# CRITICAL #5 — ONE CONNECTION, PROVEN BY COUNT. In the new wrapper test assert
#   `connections.length === 0` after session_start + ≥300 ms settle, again after handleInput, and
#   again across a shutdown+start wave; then after Start `=== 1` and the first frame parsed has
#   cmd === "editor-start" (v1). After session_shutdown assert `connections[0].destroyed === true`
#   (poll ≤2 s — the close is async). Count, don't sample.

# CRITICAL #6 — STATIC SOURCE GUARD: STRIP COMMENTS BEFORE MATCHING. index.ts legitimately MENTIONS
#   "runtime seam" in comments after the edit. Reuse the comment-stripping approach already in
#   ui-tripwire.test.ts:93-107 (static tripwire) so the guard checks CODE, not prose. Assert the
#   stripped source lacks: node:fs, SocketPeerRuntime, MockRuntime, EditorRuntime, "key", "change"
#   as telemetry type strings.

# CRITICAL #7 — SMOKE ORDER + TIMING. Move LIFECYCLE (reload) BEFORE INVOKE so the "zero traffic"
#   claims are made while no native connection has ever existed; the post-Start reload doubles as
#   the CLEANUP proof (releaseVoiceClient closes the socket → peer-close). Keep every bounded wait
#   (wait_until/Peer.wait_frame) and the finally-teardown (tmux kill-server + peer stop + rm).

# GOTCHA #8 — THE MOCK PEER'S PONG REVOKE IS EXPECTED. The mock peer answers the v1 editor-start
#   with a non-v1 pong; the client revokes (README L41-43 documents this). The smoke asserts the
#   REQUEST wire, not a session journey. Don't "fix" the peer to speak v1.

# GOTCHA #9 — NODE 24 TYPE-STRIPS .ts; RUN FROM integrations/pi/. `npm test` = `node --test` over
#   the 11 files in package.json scripts.test. `npx tsc --noEmit -p .` is the typecheck. Always
#   wrap in `timeout` (AGENTS.md Rule 1); the smoke takes minutes → `timeout 240` + bash-tool 300.

# GOTCHA #10 — EDIT index.ts LINE-LOCALLY. Three sibling items (S2/S3/S4) edit index.ts/session.ts/
#   guard.ts right after this. No reformatting, no import reordering beyond the two deletions.
```

## Implementation Blueprint

### Data models and structure

No data model. `index.ts` `state` loses one field:
```ts
const state = {
	mounted: null as VoiceEditor | null,
	unsupported: false,
	factory: null as EditorFactory | null,
	notifiedMounted: false,
	indicator: null as ReturnType<typeof createIndicator> | null,
	unsubscribe: null as (() => void) | null,
};   // `runtime` REMOVED — the native client (session.ts) is the only production resource
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: PREFLIGHT (no mutation)
  - RUN: cd integrations/pi
         grep -nE 'node:fs|SocketPeerRuntime|xdgControlSocketPath|EditorRuntime|state\.runtime|onKeyObserved|onTextChanged' index.ts
         grep -rn 'from "./runtime.ts"' *.ts          # expect index.ts + session.ts
         timeout 100 node --test test/wrapper.test.ts 2>&1 | tail -3     # baseline 17/17
  - EXPECTED: lines match research §0; baseline green. Record the count.

Task 2: EDIT integrations/pi/index.ts (production fix)
  - DELETE the `import * as fs` line; DELETE the `import { SocketPeerRuntime, xdgControlSocketPath, type EditorRuntime }` line.
  - DELETE `runtime: null as EditorRuntime | null` from `state`; DELETE the two runtime lines in resetStateForTest.
  - DELETE the `editor.onKeyObserved = …` and `editor.onTextChanged = …` telemetry blocks (incl. their comment).
  - DELETE the session_start "Runtime seam" try/catch block (sockPath → connect) — keep a one-line
    comment: the native client (ensureVoiceClient, below) is the ONLY production resource; it
    connects lazily on the first eligible Start.
  - DELETE the two shutdown lines (`const rt = state.runtime; state.runtime = null; rt?.close();`); keep the comment about idempotent release but drop "runtime transport".
  - UPDATE the header's "resources (the runtime seam)" phrase → "resources (the native client)".
  - FILE: integrations/pi/index.ts

Task 3: EDIT integrations/pi/runtime.ts (docs only) + test/mock-peer.mjs (+1 line)
  - runtime.ts: header → "TEST-ONLY doubles …; the sole production export is xdgControlSocketPath
    (session.ts's lazy native dial) + RuntimeSeamError". JSDoc @testOnly on EditorRuntime/MockRuntime/SocketPeerRuntime.
  - mock-peer.mjs: inside createServer(conn): conn.on("close", () => log({ type: "peer-close", at: Date.now() }));
  - NO behavior change to the doubles (the three unit tests must still pass unchanged).

Task 4: EDIT integrations/pi/test/wrapper.test.ts (migrate + static guard)
  - KEEP imports of the doubles (still tested); ADD imports: MockEditor (./mock-editor.ts),
    setTargetGuardFactory, currentVoiceClient (../session.ts), TargetGuard (../src/guard.ts),
    resetSessionStateForTest (../src/ui/session-state.ts), net/fs/os/path already present.
  - ADD helper `countingPeer(dir)`: net.createServer on `${dir}/voice-typing/control.sock`; pushes
    conn into `connections`, parsed lines into `frames`; `reply(obj, conn)` helper.
  - ADD helper `waitFor(pred, ms, what)` (bounded poll, 25 ms).
  - REWRITE the L262-314 test as:
    "session_start, ordinary input and reload open NO socket; an eligible Start opens exactly ONE native connection, released on shutdown":
      resetStateForTest(); resetSessionStateForTest(); peer = countingPeer(isolated dir);
      session_start → factory → editor; waitFor nothing; settle 300 ms; assert connections.length === 0
      editor.handleInput("x"); assert editor.getText() === "x"; settle 100 ms; assert connections 0, frames 0
      session_shutdown; session_start again (reload wave); build editor2; settle 300 ms; assert connections 0
      install the makeRig-style MockEditor guard factory; editor2.onVoiceAction!("start","pointer");
      waitFor connections.length === 1; first frame JSON.parse(...).cmd === "editor-start" && version === 1
      reply starting + listening (id from the frame); waitFor phases/notices "listening" (or just settle)
      session_shutdown; waitFor connections[0].destroyed === true
      finally: server.close(); rm dir; restore XDG.
  - ADD "static guard: index.ts production code has no fs/runtime-double import and no telemetry frames":
    read index.ts, strip // and /* */ comments (copy the ui-tripwire:93-107 approach), assert none of
    ['node:fs','SocketPeerRuntime','MockRuntime','EditorRuntime','"key"','"change"','state.runtime'] occur.
  - UPDATE "shutdown clears runtime + mounted" → rename "shutdown is idempotent and opens no socket";
    assert the counting peer saw 0 connections.
  - FILE: integrations/pi/test/wrapper.test.ts

Task 5: EDIT tests/pi_wrapper_smoke.py (migrate legs)
  - Rewrite per research §3: MOUNT (0 connects/frames) → PRESERVED (text visible, frames == 0) →
    LIFECYCLE (reload before INVOKE: connect delta 0, border up, 'z' visible, frames 0) → INVOKE
    (exactly ONE new peer-connect; editor-start v1 wire; draft byte-identical; BLOCKED contract kept)
    → CLEANUP (second C-u + /reload: wait for a peer-close entry; connect delta 0 → "native
    connection released on shutdown; remount did not reconnect").
  - Update the module docstring legs 1-5 to the new contract.
  - FILE: tests/pi_wrapper_smoke.py

Task 6: EDIT integrations/pi/README.md (Mode A)
  - L19 row: replace "typed key = ONE frame … mock-peer socket round-trip + real timer event …
    exactly one new peer connection" with "no socket traffic on startup/reload/ordinary input; the
    [start] click opens exactly ONE native v1 connection carrying the draft prefix as context;
    released at shutdown".
  - L93-103: Lifecycle bullet → resources = the native client (created in session_start, dials lazily
    on Start, released in session_shutdown); Runtime seam bullet → xdgControlSocketPath is the
    production export; EditorRuntime/MockRuntime/SocketPeerRuntime are TEST-ONLY doubles.
  - L114-126 / L216-222 smoke lines: describe the migrated legs.
  - FILE: integrations/pi/README.md

Task 7: VALIDATE (levels below), iterate to green.
```

### Implementation Patterns & Key Details

```ts
// PATTERN 1 — the counting peer for the new wrapper test (binds the ISOLATED canonical path).
function countingPeer(dir: string) {
	const connections: net.Socket[] = [];
	const frames: string[] = [];
	const server = net.createServer((conn) => {
		connections.push(conn);
		conn.setEncoding("utf8");
		let buf = "";
		conn.on("data", (c: string) => {
			buf += c;
			let i: number;
			while ((i = buf.indexOf("\n")) >= 0) {
				const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1);
				if (line) frames.push(line);
			}
		});
		conn.on("error", () => {});
	});
	fs.mkdirSync(path.join(dir, "voice-typing"), { recursive: true });
	return new Promise<{ connections: typeof connections; frames: typeof frames; server: net.Server }>(
		(resolve) => server.listen(path.join(dir, "voice-typing", "control.sock"), () =>
			resolve({ connections, frames, server })));
}
// set process.env.XDG_RUNTIME_DIR = dir BEFORE session_start so ensureVoiceClient's lazy dial
// resolves to this peer.

// PATTERN 2 — the zero-traffic assertions (count, after a settle — never a single sample).
await new Promise((r) => setTimeout(r, 300));
assert.equal(peer.connections.length, 0, "session_start must NOT open a socket");
editor.handleInput("x");
assert.equal(editor.getText(), "x", "ordinary typing preserved");
await new Promise((r) => setTimeout(r, 100));
assert.equal(peer.frames.length, 0, "no telemetry frames on input");

// PATTERN 3 — the eligible Start (makeRig recipe, ui-tripwire.test.ts:337-390) + the one connection.
const mockEditor = new MockEditor([""]);
setTargetGuardFactory(() => new TargetGuard({
	mount: { instance: () => mockEditor, checkMounted: () => true, valid: () => true },
	editor: mockEditor as unknown as EditorComponent,
	client: () => currentVoiceClient(),
}));
editor.onVoiceAction!("start", "pointer");
await waitFor(() => peer.connections.length === 1, 2000, "one native connection");
const start = JSON.parse(peer.frames[0]!) as { cmd: string; version: number; id: string };
assert.equal(start.cmd, "editor-start"); assert.equal(start.version, 1);
peer.connections[0]!.write(JSON.stringify({ event: "starting", id: start.id }) + "\n");
peer.connections[0]!.write(JSON.stringify({ event: "listening", id: start.id, context_seeded: true }) + "\n");
// … later: session_shutdown →
await waitFor(() => peer.connections[0]!.destroyed, 2000, "socket released on shutdown");

// PATTERN 4 — static guard with comment stripping (model: ui-tripwire.test.ts:93-107).
const src = fs.readFileSync(new URL("../index.ts", import.meta.url), "utf8")
	.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
for (const needle of ['"node:fs"', "SocketPeerRuntime", "MockRuntime", "EditorRuntime", '"key"', '"change"'])
	assert.ok(!src.includes(needle), `index.ts production code must not contain ${needle}`);
```

### Integration Points

```yaml
PRODUCTION ENTRY:
  - remove: "index.ts fs + runtime imports, state.runtime, telemetry observers, session_start connect, shutdown rt.close"
  - keep: "ensureVoiceClient (lazy dial via session.ts → xdgControlSocketPath), releaseVoiceClient, guard factory, indicator"
TEST DOUBLES (test-only, unchanged behavior):
  - runtime.ts: "EditorRuntime / MockRuntime / SocketPeerRuntime — header retitled; still unit-tested by wrapper.test.ts"
  - mock-peer.mjs: "+ peer-close log entry"
SMOKE:
  - pi_wrapper_smoke.py: "legs reordered/migrated; INVOKE BLOCKED contract preserved"
DOCS (Mode A):
  - integrations/pi/README.md: "L19 row, L41-43 limits, L93-103 lifecycle/runtime bullets, L114-126 + L216-222 smoke lines"
NEXT ITEMS (not here): "P1.M3.T3.S2 (shortcut dispatch, guard.ts/index.ts), S3 (slash commands), S4 (lossMessage in session.ts)"
```

## Validation Loop

> All commands from `integrations/pi/` unless noted; always under `timeout` (AGENTS.md Rule 1).
> Never run anything against the operator's real `$XDG_RUNTIME_DIR` daemon socket.

### Level 1: Static gates

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
grep -nE 'node:fs|SocketPeerRuntime|MockRuntime|EditorRuntime|type: ?"key"|type: ?"change"|state\.runtime' index.ts
# Expected: NO hits (comments included is fine to check conservatively; the unit-test guard strips comments).
grep -rn 'from "./runtime.ts"' *.ts          # Expected: session.ts only
timeout 120 npx tsc --noEmit -p . && echo "L1 typecheck OK"
```

### Level 2: Unit suites

```bash
timeout 100 node --test test/wrapper.test.ts 2>&1 | tail -8   # 0 failed; ≥18 pass
timeout 180 npm test 2>&1 | tail -8                             # 0 failed across the 11 files
```

### Level 3: PTY smoke (real Pi, isolated; hermetic by construction)

```bash
cd /home/dustin/projects/voice-typing
timeout 240 env PI_WRAPPER_SMOKE=1 .venv/bin/python tests/pi_wrapper_smoke.py --bin /home/dustin/.local/bin/pi 2>&1 | tail -25
# Expected: exit=0 with PASS lines for:
#   MOUNT: no socket traffic on startup / PRESERVE (text visible, 0 frames) /
#   LIFECYCLE: reload → connect delta 0 / INVOKE: exactly ONE connect + editor-start v1 /
#   CLEANUP: peer-close observed, no reconnect.  (INVOKE may record BLOCKED — still exit 0.)
# Optional second binary: --bin /home/dustin/.local/bin/pi-bolt
```

### Level 4: Scope guard + doc consistency

```bash
cd /home/dustin/projects/voice-typing
git status --porcelain
# Expected exactly: integrations/pi/index.ts, integrations/pi/runtime.ts, integrations/pi/README.md,
#   integrations/pi/test/wrapper.test.ts, integrations/pi/test/mock-peer.mjs, tests/pi_wrapper_smoke.py
git status --porcelain | grep -qE 'session\.ts|guard\.ts|editor\.ts|native-client|daemon|neovim' && echo "L4 FAIL: out of scope" || echo "L4 ok"
grep -nE 'ONE frame|one new peer connection|round-trip' integrations/pi/README.md   # Expected: no stale claims
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: index.ts grep clean; only session.ts imports runtime.ts; `tsc --noEmit` clean.
- [ ] L2: wrapper.test.ts 0 failed (incl. new contract test + static guard); `npm test` 0 failed.
- [ ] L3: smoke exit 0 with the migrated PASS lines on upstream pi (BLOCKED-invoke still 0).
- [ ] L4: exactly the 6 paths changed; no stale README claims.

### Feature Validation
- [ ] session_start / reload / ordinary input → **zero** socket connections and zero frames (counted, settled).
- [ ] Eligible Start → exactly ONE native connection whose first frame is v1 `editor-start`; normal typing preserved (`getText()`).
- [ ] session_shutdown → that connection is destroyed; remount does not reconnect.
- [ ] TargetGuard hooks, indicator, mount/base-once, sticky-unsupported, `/reload` behavior untouched (existing wrapper + tripwire tests still green).
- [ ] Smoke doubles remain test-only and still unit-tested.

### Code Quality Validation
- [ ] index.ts edit is line-local; no reformat; header comment updated.
- [ ] runtime.ts: docs-only change; doubles byte-identical in behavior.
- [ ] mock-peer.mjs: single additive log line; bounded log preserved.
- [ ] No new deps; no live daemon/keyboard/desktop touched (hermetic peer on isolated XDG path).

### Documentation & Deployment
- [ ] README (integrations/pi) distinguishes test-only runtime doubles from the one production native connection; smoke sections match the migrated legs.

## Anti-Patterns to Avoid

- ❌ Don't delete the tests that pinned the bug — invert them (Critical #2; adapters.md: "not skip them").
- ❌ Don't remove `xdgControlSocketPath`/`RuntimeSeamError` from runtime.ts — session.ts needs them (Critical #1).
- ❌ Don't install no-op observers in place of the telemetry — remove the assignments; TargetGuard owns the seams (Critical #3).
- ❌ Don't connect to the real daemon to "check" anything — isolated XDG dir + counting peer only (Critical #4).
- ❌ Don't assert "no connection" from a single immediate sample — settle ≥300 ms and count (Critical #5).
- ❌ Don't write the static guard against raw source with comments — strip comments first (Critical #6).
- ❌ Don't run INVOKE before the zero-traffic legs in the smoke — order matters (Critical #7).
- ❌ Don't make the mock peer speak v1 or "fix" the pong revoke — the smoke asserts the request wire (Gotcha #8).
- ❌ Don't reformat index.ts or touch session.ts/guard.ts/neovim — adjacent items own those (Gotcha #10).
- ❌ Don't run `node`/`npm`/the smoke bare — `timeout` wrappers everywhere (Gotcha #9).

---

**Confidence Score: 9/10.** The fix is a precise, line-identified deletion in one file with the
"keep" set enumerated; the test migration reuses a proven in-process rig (`makeRig`) and the file's own
helpers; the smoke migration is specified leg-by-leg with the one additive peer log line needed; the
baseline (17/17) and every validation command were verified live. −1: the PTY smoke's new CLEANUP leg
depends on observing `peer-close` after `/reload` in a real Pi — the client's socket close on
`releaseVoiceClient` is the designed path, but the exact close timing under jiti reload is the one
piece not yet exercised; the PRP bounds it with a `wait_until` and keeps it a named check so a miss is
diagnosable rather than a hang.

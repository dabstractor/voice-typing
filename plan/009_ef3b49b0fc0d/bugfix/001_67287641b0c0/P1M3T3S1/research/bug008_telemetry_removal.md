# Research — P1.M3.T3.S1: Remove Pi production smoke telemetry and idle socket traffic (BUG-008)

## §0. The defect, located exactly (verified at HEAD)

`integrations/pi/index.ts`:
- L13 `import * as fs from "node:fs";` — used ONLY by the session_start connect block.
- L21 `import { SocketPeerRuntime, xdgControlSocketPath, type EditorRuntime } from "./runtime.ts";`
  — used ONLY by the runtime seam (the native client has its own import of xdgControlSocketPath in
  session.ts:17).
- L40 `state.runtime: null as EditorRuntime | null` — module production runtime state.
- L77 `if (state.runtime) state.runtime.close(); state.runtime = null;` in `resetStateForTest`.
- L146-156 telemetry observers (THE per-keystroke frames):
  ```ts
  editor.onKeyObserved = (data) => { if (state.runtime?.connected) state.runtime.send(JSON.stringify({ type: "key", length: data.length })); };
  editor.onTextChanged = () => { if (state.runtime?.connected) state.runtime.send(JSON.stringify({ type: "change", revision: editor.revision })); };
  ```
  These also SHADOW the real observer seam on the mounted editor (TargetGuard assigns its own
  observers at pin time — the production telemetry assignment is pure leftover).
- L189-204 session_start connect block: `fs.existsSync(xdgControlSocketPath())` → `new SocketPeerRuntime(path)`
  → `rt.connect()` → stored in `state.runtime`. This is the persistent SECOND connection to the
  owner-only socket on every session start / reload.
- L208-216 session_shutdown: `const rt = state.runtime; state.runtime = null; rt?.close();`.

Everything else in index.ts is REAL and must stay untouched: mount/factory/base-once, sticky
unsupported, indicator + session-state subscription, splice render seam, TargetGuard factory,
`onVoiceAction` → `runVoiceAction`, `ensureVoiceClient()` (creates the module-level native client,
does NOT connect — lazy dial on first Start), `releaseVoiceClient()` on shutdown, `wireVoiceActions`.

`integrations/pi/runtime.ts` (142 lines):
- `xdgControlSocketPath()` (L20-30) + `RuntimeSeamError` (L32) — **PRODUCTION: imported by
  session.ts:17 and used at session.ts:145 for the lazy native dial. MUST STAY.**
- `EditorRuntime` interface (L34-46), `MockRuntime` (L50-76), `SocketPeerRuntime` (L86-142) —
  smoke/test doubles; header already says "SMOKE/TEST TRANSPORT … do not build on the frame shapes".
  After the fix NOTHING in production imports these three. Per adapters.md: "runtime.ts can remain for
  isolated test helpers." Keep the file; retitle the header to TEST-ONLY (Mode A).

`integrations/pi/session.ts:140-150` `ensureVoiceClient()`: resolves `xdgControlSocketPath()` (warns
visibly + returns null on missing XDG_RUNTIME_DIR), builds `NativeSessionClient` with callbacks. The
client connects lazily on the first eligible Start (connectNativeSocket in net-transport.ts:30). This
is the ONE legitimate production connection — unchanged by this task.

`integrations/pi/docs/client-api.md:14-19` imports xdgControlSocketPath — doc, still correct.

## §1. Consumers of the doubles that STAY (test-only)

- `test/wrapper.test.ts` L13-18 imports `MockRuntime, RuntimeSeamError, SocketPeerRuntime,
  xdgControlSocketPath` — keeps the three runtime.ts unit tests (L153-210: MockRuntime echo;
  SocketPeerRuntime round-trip; fails-soft) — these test the DOUBLE, hermetic, no production path.
- `test/mock-peer.mjs` — the PTY smoke's counting peer: logs `peer-connect` per connection,
  `peer-frame` per line, sends `pong` + one `peer-timed-event` 400 ms after the first frame.
  Bounded log (512 KiB). Needs ONE additive log line: `peer-close` on `conn.on("close")` so the smoke
  can assert the native connection is released at shutdown (currently unobservable).
- `test/ui-tripwire.test.ts` L195-325 `FakeV1Peer` + L337-390 `makeRig()` — the proven recipe for
  driving an eligible Start in-process: `resetStateForTest()`, peer at the CANONICAL XDG path
  (`$XDG_RUNTIME_DIR/voice-typing/control.sock`), session_start, factory → VoiceEditor, REPLACE the
  guard factory with a MockEditor-backed TargetGuard (`test/mock-editor.ts`), then
  `editor.onVoiceAction!("start","pointer")` → `editor-start` frame on the peer → reply
  `starting` + `listening`. Its non-JSON catch comment at L231 says "non-JSON (the S1 telemetry seam)" —
  after the fix no such frame can arrive; the comment can be updated (optional, Mode A).

## §2. Tests that currently REQUIRE the bug (must be migrated, not deleted)

- `test/wrapper.test.ts` L262-314 "session_start connects to a live peer at the XDG path; keys stream
  from ONE editor": asserts `connections.length === 1` at session_start and `frames.length === 2`
  (`["change","key"]`) after `handleInput("x")`. This test PINS THE BUG. Rewrite (same test name
  family) to assert the INVERSE + the one legitimate connection — see PRP Task 3.
- `test/wrapper.test.ts` L248-259 "shutdown clears runtime + mounted" — comment references the
  runtime; behavior (double shutdown safe) stays; update comment, optionally also assert no socket.
- `tests/pi_wrapper_smoke.py` legs: MOUNT requires `peer-connect ≥ 1` (L215); PRESERVE requires a
  `peer-frame` per key (L222-229); PEER leg requires ≥2 frames + the timed event (L237-242);
  LIFECYCLE requires reload → `+1 peer-connect` (L262-277) and a key frame after (L279-286).
  ALL of these are telemetry assertions. Migrate per PRP Task 4 (keep every leg, invert the
  traffic assertions, keep the INVOKE leg's editor-start wire proof, ADD the shutdown-cleanup proof).
- Baseline at HEAD: `node --test test/wrapper.test.ts` → 17/17 pass (0.8 s).

## §3. Smoke migration design (pi_wrapper_smoke.py) — leg by leg

Reorder so the traffic-free legs run BEFORE the one legitimate connection:
1. MOUNT — unchanged visibility checks (border + marker once); REPLACE "peer connection accepted"
   with `check("MOUNT: no socket traffic on startup", len(peer.frames("peer-connect")) == 0 and len(peer.frames("peer-frame")) == 0)`.
2. PRESERVED — type "x" then "hello draft"; assert visible in draft_row; assert
   `len(peer.frames("peer-frame")) == 0` (NO key/change frames) — "normal typing preserved, no frames".
3. LIFECYCLE (moved before INVOKE) — C-u, /reload, Enter×2; wait for border up; assert
   `peer-connect` delta == 0 across the wave; type "z" → visible, still 0 frames.
4. INVOKE — the [start] click → wait for exactly ONE `peer-connect` AND the `editor-start` v1 frame
   with `context == draft`; draft byte-identical (existing logic kept). Record `conn_after_start`.
5. CLEANUP (new) — /reload again (session_shutdown fires `releaseVoiceClient()` → the native client's
   socket is destroyed) → assert a new `peer-close` entry appears (mock-peer addition) and the
   `peer-connect` delta is 0 (the remount does NOT reconnect; connection count stays exactly 1).
   The peer's `pong` already revoked the client earlier (README L41-43 documents this) — the close is
   observable regardless because the client closes its socket on end/loss/release.
   Docstring legs 1-5 rewritten accordingly; the INVOKE BLOCKED contract (exit stays 0) is preserved.

## §4. Parallel/adjacent items — file ownership

- P1.M3.T2.S2 (parallel, "Implementing"): FIVE files under `integrations/neovim/` only. Disjoint.
- P1.M3.T3.S2 (BUG-005 shortcuts), S3 (BUG-005 slash), S4 (BUG-009 loss notice): all touch
  `index.ts`/`session.ts`/`guard.ts` LATER. This task must keep its index.ts edit MINIMAL and
  line-local (remove telemetry + runtime only) to avoid conflicts; do not reformat the file.
- P1.M3.T4.S1 (README sync for stream_chunks) touches root README.md — this task touches only
  `integrations/pi/README.md`.

## §5. Validation commands (verified)

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 100 node --test test/wrapper.test.ts          # baseline 17/17 at HEAD; after: ≥18 pass, 0 fail
timeout 180 npm test                                  # the full hermetic suite (package.json scripts.test)
timeout 120 npx tsc --noEmit -p .                     # typecheck (typescript is a devDependency)
cd /home/dustin/projects/voice-typing
timeout 240 env PI_WRAPPER_SMOKE=1 .venv/bin/python tests/pi_wrapper_smoke.py --bin /home/dustin/.local/bin/pi
# static guard (production entry must be telemetry-free):
grep -nE 'node:fs|SocketPeerRuntime|MockRuntime|EditorRuntime|type: ?"key"|type: ?"change"|state\.runtime' integrations/pi/index.ts  # → no hits
```

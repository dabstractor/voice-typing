# PRP — P1.M3.T1.S3: Drive the real Pi client and net transport against the daemon (production-stack journey)

## Goal

**Feature Goal**: Add the **Pi leg** of the production-stack editor journey: the SHIPPED Pi client stack —
`integrations/pi/session.ts` (`runVoiceAction`, `ensureVoiceClient`, callbacks, `endMessage`), the REAL
`NativeSessionClient` (native-client.ts), the REAL `node:net` transport (`connectNativeSocket`, net-transport.ts),
the REAL `TargetGuard` (src/guard.ts) and `applySplice` (src/splice.ts), with REAL timers — talking over the
canonical `$XDG_RUNTIME_DIR/voice-typing/control.sock` to the PRODUCTION `VoiceTypingDaemon` + `ControlServer`
(P1.M3.T1.S1's `NativeEditorHarness`). A controlled editor object (not Pi's editor component) is mounted behind
the real guard. Asserts, per hermetic_ci.md's per-adapter acceptance list and PRD §4.8.1 B-C / acceptance #14:
seeded Start → `listening` (`context_seeded: true` via the REAL tokenizer on an over-budget seed); a byte-exact
Unicode final spliced at the caret with a VERIFIED ACK on the wire; **Stop with an utterance in flight** delivering
the drained final and ending `stopped`; **Cancel** discarding it; and a **user-style draft mutation observed by
the REAL guard** before the in-flight final is released — after which the user edit alone remains, nothing is
inserted, ONE visible warning carries the ID-keyed recovery path (P1.M1.T4.S2 text), `editor-recover` returns the
EXACT drain words, and the generic typing/desktop tripwires are never touched.

**Deliverable** (ONE new file + ONE appended test + ONE Mode A doc edit; no production code changes):
1. `integrations/pi/test/journey-driver.ts` — NEW: a Node 24 TypeScript driver (NOT a `*.test.ts`; not in the npm
   glob) holding the controlled editor + the REAL guard/session/client/net, steered over bounded JSON-lines IPC.
2. `tests/test_native_editor_journeys.py` — APPEND the `PiNetDriver` helper + `test_pi_net_client_production_stack_journey`
   (env `VT_PI_NET=1`), and relocate S2's two nvim-specific `skipif`s from module level onto the nvim test (the
   module is contractually "left open" for this case).
3. `integrations/pi/README.md` — EDIT (Mode A): `## Tests` subsection distinguishing production-net-client coverage
   from the npm fake-peer suites and the Pi/Pi-Bolt PTY suites; one pointer line under `## Development`.

**Success Definition**:
- (a) `VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client`
  → **1 passed** with `VT_NVIM_PTY` UNSET; without `VT_PI_NET=1` or without `node` → skipped (never failed).
- (b) Five phases pass with the exact assertions of "The five-phase journey" below (texts byte-exact; ONE warning in
  the loss phase with the exact T4.S2 literal + `voicectl recover <sid>`; `h.recover(sid)["text"] == "words still in flight"`).
- (c) The REAL stack ran: the driver imports `session.ts`/`native-client.ts`/`net-transport.ts`/`src/guard.ts`/
  `src/splice.ts` only; `setVoiceIoForTest` is NEVER called; the socket path comes from `xdgControlSocketPath()`
  (asserted equal to `h.socket_path` at boot — no override is passed anywhere); real ping/pong + ACK traffic
  crossed `node:net`; `index.ts`/`editor.ts` are NOT imported.
- (d) Tripwires: `h.backend.calls == []` and `h.notify_calls == []` after every phase.
- (e) Bounded: every IPC read/write has a deadline; driver watchdog 60 s → exit 75; pytest-side monotonic deadline
  → `killpg` SIGKILL → FAIL (not hang); lines > 64 KiB and event overflow are errors; teardown on every path
  (`quit` → TERM → KILL of the process group, `atexit`, `finally`, plus `h.register_child`).
- (f) Neighbors green: `tests/test_native_editor_harness.py`; `cd integrations/pi && timeout 300 npm test` (16 files,
  unchanged); `timeout 120 npx tsc --noEmit -p .` still passes if `test/` is in its include set.
- (g) Scope: `git status --short` shows exactly the new driver, `M tests/test_native_editor_journeys.py` (Pi case +
  skip relocation only), `M integrations/pi/README.md`. `native_editor_harness.py`, `voice_typing/*`,
  `integrations/pi/*.ts`, `src/*`, `package.json`, every `*.test.ts`, pyproject are UNCHANGED.
- (h) Docs do NOT claim this replaces full Pi / Pi-Bolt TUI qualification or the npm fake-peer suites.

## User Persona

**Target User**: the maintainer qualifying the release and the CI leg (P1.M3.T2.S1) that must make this case
mandatory; secondarily anyone debugging the Pi adapter's wire behavior against the real daemon.

**Use Case**: `VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client`.

**User Journey** (what the test simulates): a Pi user with ~300 words of prose above the caret presses Start →
"listening — context seeded"; dictates "Grüße — café naïve ✓" → it lands byte-exact at the caret, one ACK → presses
Stop mid-sentence → the last words still land, "dictation ended (stopped)" → Start, Cancel → the in-flight words
vanish → Start, then TYPES `x` while speaking → the `x` stays, dictation stops, ONE warning names `voicectl recover
<id>`, and that command returns exactly the words that were in flight.

**Pain Points Addressed**: every existing Pi session test runs on `FakeTransport` + `FakeClock`
(`setVoiceIoForTest`), and the only real-TUI Pi suites talk to a SCRIPTED peer (`tests/pi_t10c_fake_daemon.mjs`).
The PRD's BUG-002 was invisible to exactly those suites. This leg makes client↔daemon protocol gaps (late ACK after
`ended`, `lost` handling, drain retention, recovery replies) visible against the production pump.

## Why

- hermetic_ci.md: "Pi: run the shipped `integrations/pi/session.ts` (including `NativeSessionClient` and
  `connectNativeSocket`/`node:net`) with a controlled/mock mounted editor, real guard/splice, and notification
  capture. `setTargetGuardFactory`, `setSpliceRender`, `setNotifySink`, `runVoiceAction`, `currentVoiceClient` and
  `releaseVoiceClient` are usable seams; leave `setVoiceIoForTest` unset so storage/transport/timers stay real. This
  qualifies the real Pi **client** against the server, not a full Pi/Pi-Bolt binary/TUI compatibility matrix." And:
  "Do not replace the real transport with [`loss-notice.test.ts`] for CI." And the recommendation: "Add a hermetic
  CI leg that runs … the real Pi client against the production ControlServer for Start/final/Stop/Cancel/loss".
- P1.M1.T2.S2 (loss drain retained through the pump), P1.M1.T3.S1 (shutdown recoverable flag) and P1.M1.T4.S2
  (reason-specific Pi warnings) landed — this leg is their end-to-end proof over the real wire.
- S1 landed the fixture (canonical socket, no `subprocess` patch, real-tokenizer prime, bounded orchestration,
  child reaping); S2 lands the journeys module this case joins.

## What

A pytest case spawns `node integrations/pi/test/journey-driver.ts` (own process group, private env) and steers it
through five phases with JSON-line requests; the driver mounts a controlled editor behind the REAL guard, calls the
shipped `runVoiceAction`, and streams notify/insert events back. Finals arrive ONLY through the fixture's production
`on_final` relay + run-loop drain tail; the invalidating edit is a user-style mutation observed by the real guard.
Evidence is the driver's JSON (draft, caret, inserts, guard state, notices) + the fixture's daemon state + the
real recovery reply — never inferred from timing.

### Success Criteria

- [ ] `integrations/pi/test/journey-driver.ts` exists, loads under `node` 24 with type stripping (erasable syntax only), never calls `setVoiceIoForTest`, never imports `index.ts`/`editor.ts`.
- [ ] The driver resolves the socket via `xdgControlSocketPath()` and asserts it equals `VT_JOURNEY_SOCKET` at boot (an expectation, never an injection).
- [ ] `tests/test_native_editor_journeys.py` gains `PiNetDriver` + `test_pi_net_client_production_stack_journey`; the nvim case keeps its own skip rule; `-k pi_net_client` and `-k neovim` select exactly one case each.
- [ ] All five phases pass with byte-exact drafts/caret, the verified ACK, exact end notices, exact `editor-recover` text, zero tripwire calls.
- [ ] After the run: no `journey-driver` process, no `/tmp/vt-pi.*` scratch, no runtime dir, no `owner-pump*` threads.
- [ ] README `## Tests` distinguishes the three coverage classes with the exact command, skip rule, Node pin, bounds and limits.
- [ ] Scope exactly as Success Definition (g).

## All Needed Context

### Context Completeness Check

_Pass._ The loading mechanism is SPIKED (Node 24.22.0 imports `session.ts`, `src/guard.ts`, `test/mock-editor.ts`
standalone; the session graph has no peer imports). Every seam is located with its line and behavior; the real
client's timers, `lost()`/`_revoke` semantics, the state gates on `final`/`ended`, the production guard construction
and hook order, the `SpliceEditor` surface, the padding rule and caret unit, the landed `endMessage` texts, the
fixture API and the S2 module hazard are pinned from source. The IPC protocol, the controlled-editor design, the
five phases with exact strings, the bounds and teardown are specified verbatim. Residual unknowns are enumerated
with an explicit resolution rule each (never "loosen an assertion").

### Documentation & References

```yaml
# MUST READ — the decision record (all facts above with line numbers)
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M3T1S3/research/pi_net_client_journey.md
  why: "§1 what loads standalone + erasable-TS rule; §2 the session seams/callbacks/notice texts;
        §3 client timers, lost()/_revoke, frame gates; §4 guard construction + hook order + splice surface/padding;
        §5 fixture API; §6 S2 module hazard; §7 suites to distinguish."
  section: "ALL load-bearing — §2, §3, §4 are the spec."

# MUST READ — the brief (authoritative)
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/hermetic_ci.md
  why: "§'Evidence and scope' Pi paragraph (quoted in Why). §'Proposed boundaries and acceptance': the per-adapter
        list, 'readiness/events before final injection, not arbitrary sleeps; wait through a pump tick before
        releasing the loss final', 'exposes exact unconfirmed words by the session id through editor-recover',
        'name that test boundary honestly', CI-mandatory/opt-in-local, deadlines + kill-after, bounded reads,
        reaped process groups, no transcript logs."
  critical: "The separate production socket suite owns EOF/protocol faults/shutdown — do not assert those here."

# MUST READ — the shipped surface the driver calls (READ-ONLY; do not edit)
- file: integrations/pi/session.ts
  why: "setNotifySink :47; setTargetGuardFactory :73; setSpliceRender :84; setVoiceIoForTest :94 (NEVER call);
        currentVoiceClient :123; endMessage :170 (+ SHUTDOWN_END/TARGET_LOST_END ~:182-185 — confirm literals);
        ensureVoiceClient :202 (xdgControlSocketPath, connectNativeSocket, callbacks :222-300); releaseVoiceClient
        :306; runVoiceAction :319 (start → fresh lifetime when dead, guard.pin({sendContext}), c.start({context});
        stop → c.stop(); cancel → c.cancel(); returns {notify, sent})."
  critical: "onOffer → applySplice(cp.editor, guard, offer, {ack: seq => currentVoiceClient()?.ack(seq)}) — the ACK is
             sent ONLY on a verified edit. onEnded → endMessage(end, client.id) at endFeedbackLevel(reason)."

# MUST READ — the real client + transport (READ-ONLY)
- file: integrations/pi/native-client.ts
  why: "ClientCallbacks :73 (onListening{contextSeeded,contextReason}, onOffer{seq,text}, onFinishing, onEnded, onLoss,
        onRejected, onWarn); ack :245; lost()/cancel() → _sendStopCmd :~227; frame gates :366-432 (final only in
        listening/finishing :399; ended :432 ungated); _revoke :503-514 is the ONLY onLoss path; real timers
        LEASE_S=6, START_CAP_S=30, ACK_DEADLINE_S=5 (protocol.ts:36-40)."
  gotcha: "Real timers: every ACK must happen within 5 s (synchronous in applySplice); a lease:timeout in the run
           is a FINDING to report, never a retry."
- file: integrations/pi/net-transport.ts
  why: "connectNativeSocket(path) :30 — the production SocketLike over node:net (WRITE_CAP_S from protocol.ts)."

# MUST READ — the real guard + splice + the controlled editor's contract (READ-ONLY)
- file: integrations/pi/src/guard.ts
  why: "GuardEditor :48-60 (onKeyObserved/onTextChanged/onInputSettled hooks the guard installs); TargetGuardDeps
        :63-76 (mount, editor, client, matcher?, supportedModes?, now?); TargetGuard :78 — live :97, checkpoint :102,
        revocationReason :107, pin(opts) :114, revoke(reason) :131."
  critical: "Construct EXACTLY as the hermetic rig does (test/loss-notice.test.ts:277-282): new TargetGuard({ mount:
             { instance: () => editor, checkMounted: () => true, valid: () => true }, editor: editor as unknown as
             GuardEditor, client: () => currentVoiceClient() }). Production wiring for reference: index.ts:219-230."
- file: integrations/pi/editor.ts   # READ the three hook firing sites ONLY — do NOT import (peer deps)
  why: "onKeyObserved fired :291 BEFORE the input is applied; onTextChanged :194 only when !self._ownMutation;
        onInputSettled :293 after application. Mirror this order for the user-style mutation."
- file: integrations/pi/src/splice.ts
  why: "SpliceEditor :47-52 = getLines/getCursor/insertTextAtCursor; SpliceOutcome :35-40; utf16Len :68 (caret unit);
        splicePadding :88-103 (ONE ASCII space before a letter neighbour unless before ends with whitespace/([{ or
        after starts with )]},.!?;:); oracle tests/fixtures/editor_v1.json."
- file: integrations/pi/test/mock-editor.ts
  why: "MockEditor(lines, caret) :60; getText/getLines/getCursor :68-76; insertTextAtCursor :99 (counts into
        this.calls.insertTextAtCursor); typeText :141 (inserts at cursor, fireChange()); undo :152. Satisfies
        SpliceEditorLike :13."
  pattern: "Delegate the three SpliceEditor methods to a MockEditor; RECORD each insert (text, col before/after)."
  gotcha: "Wrap the splice's own insert in an ownMutation flag so its change event is NOT reported as non-own
           (editor.ts:194 discipline). Read the file for the change-subscription name before wiring onTextChanged."
- file: integrations/pi/test/loss-notice.test.ts
  why: "rig() :267-297 (the real-guard-over-MockEditor construction; cleanup restores EVERY singleton :290-296);
        waitFor :247 (bounded predicate); assertProtocolOnly :237; the :413 pin (zero 'dictation stopped' on an
        authoritative end)."
  gotcha: "Its FakeTransport/FakeClock via setVoiceIoForTest is the thing this leg must NOT do."

# MUST READ — the fixture consumed (landed) and the module joined (S2, in flight)
- file: tests/native_editor_harness.py
  why: "runtime_dir/socket_path; d; backend.calls; notify_calls; owner_stage() :365; wait_for_native_state(pred|str,
        timeout) :371; pump_tick(timeout=1.0) :380 (snapshot = stage + (pending_count, outstanding, revoked));
        begin_utterance :391; deliver_final :399 (production on_final); finish_utterance :403 (_text_returned tail);
        recover(sid) :432 (NEW real control client); register_child(proc) :447 (reaped in close())."
  critical: "Do NOT call start_session/stop/cancel/lost — the real Pi client owns the wire. Drain final BEFORE
             finish_utterance(). Stage NAMES: print type(h.d._native.stage).__members__ at Task 0 (expected
             starting/listening/draining/finishing/ended) and adapt the predicates."
- file: tests/test_native_editor_harness.py
  why: "The fixture's own 'final → applied ACK accepted' assertion (:107, :239) — reuse its daemon-side expression
        to observe the VERIFIED ACK the real client sends."
- file: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M3T1S2/PRP.md   # CONTRACT
  why: "Owns tests/test_native_editor_journeys.py: module docstring, NvimPty, test_neovim_pty_production_stack_journey,
        module-level pytestmark [native_editor, skipif VT_NVIM_PTY != 1, skipif nvim absent], constants
        UNICODE_FINAL/DRAIN_TEXT/LOSS_DRAIN_TEXT/SEED_PROSE, the _step triple-gate idiom, the drain-before-tail rule."
  critical: "It says 'the Pi case is P1.M3.T1.S3's, appended later — leave the module open for it'. Its module-level
             nvim skipifs MUST move onto the nvim function or the Pi case can never run alone. Change nothing else."

# CONTEXT — Pi warnings (landed) whose exact text this leg pins
- file: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M1T4S2/PRP.md
  why: "Verbatim TARGET_LOST_END/SHUTDOWN_END + ' Unconfirmed text: `voicectl recover ${id}`.' rule; endFeedbackLevel."

# MUST READ — Mode A doc anchors
- file: integrations/pi/README.md
  why: "## Development :372; ## Tests :501 (sh block :503-507: npm test / npx tsc / install_smoke); ## Versions
        (candidate ≠ verified) :355 documents Node 24.22.0."
  critical: "The README's first section is 'VERIFIED FACTS ONLY' — claim only what this leg proves."

# CONTEXT — the suites to preserve/distinguish (READ headers only)
- file: tests/pi_t10c_pty.py   and   file: tests/pi_t10c_fake_daemon.mjs   and   file: tests/pi_wrapper_smoke.py
  why: "Real Pi/Pi-Bolt TUI on a PTY vs a SCRIPTED peer (t10c) and the two-binary isolated-PTY smoke (wrapper).
        Do NOT import or edit; the README edit must say this leg does not replace them."
```

### Current Codebase tree (excerpt)

```bash
tests/
  native_editor_harness.py            # S1 (landed) — IMPORT NativeEditorHarness
  test_native_editor_harness.py       # S1's acceptance — must stay green
  test_native_editor_journeys.py      # S2 (in flight) — APPEND the Pi case; relocate nvim skipifs
  pi_t10c_pty.py, pi_wrapper_smoke.py # real Pi TUI qualification — UNCHANGED
integrations/pi/
  session.ts native-client.ts net-transport.ts runtime.ts protocol.ts   # shipped client stack — CALLED, not edited
  src/guard.ts src/splice.ts src/target.ts src/ui/feedback.ts           # real guard/splice/levels — CALLED
  index.ts editor.ts                                                  # peer-dep modules — NOT imported by the driver
  test/mock-editor.ts                                                 # the controlled editor's base — IMPORT
  test/loss-notice.test.ts                                            # the rig idiom — READ
  test/journey-driver.ts                                              # <-- CREATE (Node TS driver; not in the npm glob)
  README.md                                                           # <-- EDIT (Mode A) ## Tests (+ pointer in ## Development)
  package.json                                                        # UNCHANGED (explicit test list — driver never picked up)
```

### Desired Codebase tree

```bash
integrations/pi/test/journey-driver.ts     # NEW
tests/test_native_editor_journeys.py       # MODIFIED — append PiNetDriver + the Pi case; move 2 skipifs to the nvim test
integrations/pi/README.md                   # MODIFIED (Mode A)
# NOTHING ELSE.
```

### Known Gotchas

```python
# CRITICAL #1 — NEVER CALL setVoiceIoForTest. Real clock, real node:net, real daemon. The driver imports
#   { runVoiceAction, setNotifySink, setTargetGuardFactory, setSpliceRender, currentVoiceClient, releaseVoiceClient }
#   from "../session.ts", type TargetGuard from "../src/guard.ts", MockEditor from "./mock-editor.ts",
#   xdgControlSocketPath from "../runtime.ts" (for the boot ASSERT only). Never index.ts/editor.ts.

# CRITICAL #2 — THE LOSS IS A USER-STYLE MUTATION OBSERVED BY THE REAL GUARD, never guard.revoke()/client.lost()
#   from the driver. Fire the production hook order: onKeyObserved(text) → mock.typeText(text) →
#   onTextChanged(getText()) (only if not own) → onInputSettled(). The guard revokes (sticky) and calls
#   client.lost() itself. At least one hook must revoke — assert currentTargetGuard().revocationReason !== null
#   and the daemon reached draining/finishing. If the key matcher needs voiceKeybindings, the non-own text
#   change path still revokes; report which hook did it (research note), do not add one.

# CRITICAL #3 — WAIT THROUGH A PUMP TICK BEFORE RELEASING THE LOSS FINAL: mutate → h.wait_for_native_state(stage in
#   draining/finishing) → h.pump_tick() → h.deliver_final(uid, LOSS_DRAIN_TEXT) → h.finish_utterance() →
#   wait ended → h.pump_tick(). Reversed order is the race that hid BUG-002.

# CRITICAL #4 — DRAIN FINAL BEFORE finish_utterance(); and for the STOP phase, wait for the driver's `insert`
#   EVENT (the client applied + ACKed) BEFORE finish_utterance() releases the run-loop tail — otherwise `ended`
#   can race the ACK on the wire (the daemon may log a stale ACK). Events before injection/release, never sleeps.

# CRITICAL #5 — THE MODULE-LEVEL SKIP HAZARD (S2): the module's pytestmark skips everything unless VT_NVIM_PTY=1.
#   Replace it with pytestmark = [pytest.mark.native_editor] and decorate the nvim test with the two original
#   skipifs (verbatim reasons); decorate the Pi test with skipif(os.environ.get("VT_PI_NET") != "1", reason="set
#   VT_PI_NET=1 to run the Pi production-stack journey") and skipif(shutil.which("node") is None, ...). Do not
#   touch NvimPty, the nvim test body, or its constants. If S2 landed differently (already per-function), adapt.

# CRITICAL #6 — ERASABLE TYPESCRIPT ONLY (Node 24 type stripping): no enum/namespace/parameter properties/
#   import-equals; `import type` for types; relative imports with the .ts extension. Nothing else may write to
#   stdout (setNotifySink is installed BEFORE any action, so the console fallback never fires; use stderr for
#   diagnostics). Every stdout write is one JSON object + "\n".

# CRITICAL #7 — REAL CLIENT TIMERS: ACK_DEADLINE_S=5 (ack is synchronous in applySplice — fine), START_CAP_S=30
#   (listening arrives in ms), LEASE_S=6 (real ping/pong). Keep each phase well under these; never h.advance()
#   by large jumps mid-session (the daemon's clock is the fixture's fake). A client revoke with lease:timeout /
#   ack:timeout / start:timeout in the run is a FAILURE to report with its reason, not a retry.

# CRITICAL #8 — BYTE-EXACT EXPECTATIONS derive from splicePadding (splice.ts:88-103; oracle
#   tests/fixtures/editor_v1.json): with prefix ending in ", " and after-text "tail", phase 2 yields
#   prefix + UNICODE_FINAL + " tail" (right pad: letter neighbour); phase 3 prefix + UNICODE_FINAL + DRAIN_TEXT +
#   " tail" (after-text now starts with a space → no pad); phase 5 … + "x tail". Caret col is UTF-16 code units
#   (utf16Len :68) == code points for the BMP-only final. If a live run disagrees, reconcile against the oracle —
#   never downgrade to startswith/endswith.

# CRITICAL #9 — THE ACK IS OBSERVED ON THE DAEMON SIDE: reuse the fixture acceptance's "applied ACK accepted"
#   expression (tests/test_native_editor_harness.py :107/:239 — e.g. h.d._native_queue.outstanding is None and
#   pending_count == 0) after the insert event; the client state stays "listening" (an un-ACKed offer would revoke
#   with ack:timeout after 5 s — the journey must finish the check within that). Do not wrap the transport to
#   "see" the ACK frame.

# CRITICAL #10 — BOUNDED IPC. Popen(stdin=PIPE, stdout=PIPE, stderr=PIPE, start_new_session=True). A reader thread
#   pulls raw chunks (read1(65536)), splits on b"\n", keeps a partial buffer that must stay <= 64 KiB (else set an
#   error flag), parses each line with json.loads (<= 64 KiB) into a queue.Queue(maxsize=1000) (full → error flag).
#   stderr drains into a 16 KiB ring. request() = write one line + wait for the matching tag with a monotonic
#   deadline (default 10 s). wait_event(pred, timeout) bounded. Journey deadline 60 s. Driver watchdog:
#   setTimeout(() => process.exit(75), 60_000); stdin EOF ⇒ release + exit 0 (a crashed pytest leaves no child).

# CRITICAL #11 — TEARDOWN ON EVERY PATH. PiNetDriver.close(): request("quit", 3 s) → stdin.close() → wait(2 s) →
#   os.killpg(pgid, TERM) → 0.5 s → killpg(KILL) → waitpid; close all pipes; rmtree(scratch). Register atexit +
#   call from finally; ALSO h.register_child(proc) so the harness reaps it if the test died first. After the run:
#   pgrep -f journey-driver is empty; no /tmp/vt-pi.*; the harness asserts no owner-pump* threads.

# CRITICAL #12 — CHILD ENV. Copy os.environ, strip DISPLAY/WAYLAND_DISPLAY/HYPRLAND_INSTANCE_SIGNATURE/
#   DBUS_SESSION_BUS_ADDRESS; XDG_RUNTIME_DIR=h.runtime_dir (so xdgControlSocketPath() == h.socket_path);
#   HOME=<private /tmp/vt-pi.XXXXXX/home>; VT_JOURNEY_SOCKET=h.socket_path (EXPECTATION the driver asserts);
#   VT_JOURNEY_DEADLINE_MS optional. Short paths (sun_path 108 B). No desktop, no systemd, no E2E scripts.

# CRITICAL #13 — END-NOTICE PINS. Loss phase: EXACTLY ONE warning, equal to TARGET_LOST_END + " Unconfirmed text:
#   `voicectl recover <sid5>`." (literal in "The five-phase journey"); ZERO notices starting "voice-typing:
#   dictation stopped (" (no onLoss — lost() does not revoke; _revoke is the only onLoss path) and ZERO "a final
#   arrived with no pinned target" (no offer arrives during a recovery-only drain). Phases 1-4: ZERO warnings;
#   one "voice-typing: dictation ended (stopped)." and one starting "voice-typing: dictation ended (cancelled).".
#   If a live run shows a loss notice, that is a client defect to REPORT (never delete the assertion).

# GOTCHA #14 — THE OVER-BUDGET SEED is the BUG-001 regression: ~300 "wordN" tokens (~2.1 KB, < the 4 KiB context
#   cap) before the caret; pass { sendContext: true } explicitly; assert contextSeeded via the notice "voice-typing:
#   listening — context seeded from the editor" AND h's daemon state. If the tokenizer is unavailable the harness
#   skips seeded mode → pytest.skip with that reason.

# GOTCHA #15 — NAMES/SELECTION. Test: test_pi_net_client_production_stack_journey (so -k pi_net_client matches
#   only it and S2's -k neovim cannot match it; "pi" alone would be ambiguous). Driver: journey-driver.ts (kebab-case
#   like mock-editor.ts; NOT *.test.ts so package.json's explicit list never runs it).

# GOTCHA #16 — FULL PATHS/TIMEOUTS. `timeout 300 .venv/bin/python -m pytest … -k pi_net_client` (bash-tool ≥ 400);
#   `cd integrations/pi && timeout 300 npm test` (≥ 360). Never foreground a daemon; the fixture never calls run().
```

## Implementation Blueprint

### Data models and structure

No production data model. Test-side structures: (1) the driver's `ControlledEditor` (a MockEditor delegate with
an insert log, a render counter, the three GuardEditor hooks, and an own-mutation flag); (2) the IPC schema;
(3) `PiNetDriver` on the pytest side.

**IPC schema (JSON lines; one object per line; UTF-8)**

```jsonc
// pytest → driver (stdin)
{"tag": 1, "op": "start"}                        // runVoiceAction("start", "journey", {sendContext: true})
{"tag": 2, "op": "stop"} {"tag": 3, "op": "cancel"}
{"tag": 4, "op": "mutate", "args": {"text": "x"}} // user-style edit through the guard's hooks
{"tag": 5, "op": "snap"}
{"tag": 6, "op": "quit"}
// driver → pytest (stdout)
{"event": "ready", "socket": "<xdgControlSocketPath()>", "node": "v24.22.0", "draft": ["…"], "caret": {"line": 0, "col": N}}
{"event": "notify", "level": "info"|"warning", "msg": "voice-typing: listening — context seeded from the editor"}
{"event": "insert", "text": "Grüße — café naïve ✓", "colBefore": N, "colAfter": N, "seq": 1}
{"tag": 1, "ok": true, "sent": true, "notify": "voice-typing: starting dictation…", "id": "<sid>", "state": "starting"}
{"tag": 4, "ok": true, "guard": {"live": false, "reason": "<RevocationReason>"}, "client": {"state": "revoked"}}
{"tag": 5, "ok": true, "draft": ["…"], "caret": {"line": 0, "col": N}, "inserts": 2, "renders": 2,
          "client": {"id": "<sid>", "state": "listening"}}
{"tag": 9, "ok": false, "error": "unknown op"}
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: PREFLIGHT (no mutation; everything under timeout)
  - RUN: node --version                                   # v24.22.0 (CI asserts the pin)
         test -f tests/native_editor_harness.py && test -f tests/test_native_editor_journeys.py
         # If the journeys module is absent (S2 not landed): STOP and report blocked — do not create it yourself.
         grep -nE "pytestmark|skipif|^def test_|^class NvimPty" tests/test_native_editor_journeys.py
         grep -nE "TARGET_LOST_END|SHUTDOWN_END" integrations/pi/session.ts        # confirm the literals (:182-185)
         grep -nE "cancelFeedback|message:" integrations/pi/src/ui/feedback.ts       # the cancel(true) message
         grep -nE "applied|outstanding" tests/test_native_editor_harness.py         # the ACK-accepted expression
         sed -n "99,140p" integrations/pi/test/mock-editor.ts                       # insertTextAtCursor/fireChange subscription
         sed -n "225,240p" integrations/pi/native-client.ts                         # _sendStopCmd (lost disables delivery first)
         .venv/bin/python - <<'EOF'
         import tests.native_editor_harness as m, inspect
         print([n for n in dir(m.NativeEditorHarness) if not n.startswith('_')])
         EOF
         cd integrations/pi && timeout 30 node --input-type=module -e 'const m = await import("./session.ts"); console.log(Object.keys(m).length)' && cd ../..
  - EXPECTED: Node 24; both files present; the module's pytestmark shape known; literals confirmed; the ACK
    expression known; session.ts loads. Record the daemon stage names: in the test, print/type(h.d._native.stage)
    once at implementation (expected: starting, listening, draining, finishing, ended) — adapt predicates.

Task 1: CREATE integrations/pi/test/journey-driver.ts  (see "Task 1 SOURCE")
  - Header comment: purpose; what is REAL vs controlled; the IPC schema; the run command; "does not replace npm
    fake-peer suites or Pi/Pi-Bolt TUI qualification".
  - ControlledEditor: MockEditor(lines, caret); getLines/getCursor/insertTextAtCursor delegate + RECORD + emit
    {event:"insert"}; own-mutation flag around the splice insert; onKeyObserved/onTextChanged/onInputSettled
    hooks; userTypes(text) in production order (Critical #2); renders counter via setSpliceRender.
  - Boot: assert process.env.VT_JOURNEY_SOCKET === xdgControlSocketPath(); setNotifySink → emit notify;
    setTargetGuardFactory(() => new TargetGuard({mount:{instance:()=>ed, checkMounted:()=>true, valid:()=>true},
    editor: ed as unknown as GuardEditor, client: () => currentVoiceClient()})); setSpliceRender(() => { renders++ });
    emit ready; watchdog; read stdin line-by-line (async iterator); EOF ⇒ quit; dispatch ops; quit ⇒ releaseVoiceClient()
    + null the singletons + setNotifySink(() => {}) + respond + exit 0.

Task 2: MODIFY tests/test_native_editor_journeys.py
  - Relocate the two nvim skipifs onto the nvim test; pytestmark = [pytest.mark.native_editor] (Critical #5).
  - APPEND constants (reuse S2's UNICODE_FINAL/DRAIN_TEXT/LOSS_DRAIN_TEXT/SEED_PROSE if present — import/alias, do
    not redefine duplicates beyond PI_* names), PiNetDriver (Critical #10-12), and the test (see "Task 2 SOURCE").
  - Extend the module docstring with a "Pi leg (P1.M3.T1.S3)" paragraph (what is real/controlled, the command).

Task 3: EDIT integrations/pi/README.md (Mode A) — see "Task 3 SOURCE".

Task 4: VALIDATE (Validation Loop below).
```

#### Task 1 SOURCE — `integrations/pi/test/journey-driver.ts` (contract skeleton)

```ts
// integrations/pi/test/journey-driver.ts — production-stack Pi journey driver (P1.M3.T1.S3).
// REAL: session.ts (runVoiceAction/callbacks/endMessage), NativeSessionClient, connectNativeSocket (node:net),
// TargetGuard, applySplice, real timers — against the PRODUCTION daemon on the canonical socket.
// CONTROLLED: the editor object (a MockEditor behind the SpliceEditor surface + the GuardEditor observation
// hooks), the notification sink. NOT a Pi/Pi-Bolt TUI, not index.ts/editor.ts, never setVoiceIoForTest.
// IPC: JSON lines (schema in P1M3T1S3/PRP.md). Run by tests/test_native_editor_journeys.py under VT_PI_NET=1.
import { createInterface } from "node:readline";
import type { GuardEditor } from "../src/guard.ts";
import { TargetGuard } from "../src/guard.ts";
import { xdgControlSocketPath } from "../runtime.ts";
import { currentVoiceClient, releaseVoiceClient, runVoiceAction, setNotifySink, setSpliceRender,
	setTargetGuardFactory } from "../session.ts";
import { MockEditor } from "./mock-editor.ts";

const out = (o: unknown) => process.stdout.write(`${JSON.stringify(o)}\n`);
class ControlledEditor {
	readonly mock = new MockEditor([process.env.VT_JOURNEY_DRAFT ?? ""], { line: 0, col: Number(process.env.VT_JOURNEY_CARET ?? 0) });
	inserts = 0; renders = 0; own = false; seqSeen = 0;
	onKeyObserved: ((data: string) => void) | null = null;
	onTextChanged: ((text: string) => void) | null = null;
	onInputSettled: (() => void) | null = null;
	getLines() { return this.mock.getLines(); }
	getCursor() { return this.mock.getCursor(); }
	insertTextAtCursor(text: string) {                       // the SpliceEditor surface S4 calls
		const colBefore = this.mock.getCursor().col; this.own = true;
		try { this.mock.insertTextAtCursor(text); } finally { this.own = false; }
		this.inserts += 1;
		out({ event: "insert", text, colBefore, colAfter: this.mock.getCursor().col, seq: ++this.seqSeen });
	}
	userTypes(text: string) {                                 // production hook order (editor.ts:291/194/293)
		this.onKeyObserved?.(text); this.mock.typeText(text);
		if (!this.own) this.onTextChanged?.(this.mock.getText());
		this.onInputSettled?.();
	}
}
// NOTE: `seq` in the insert event is a local counter, not the wire seq (onOffer is closed over in session.ts).
const ed = new ControlledEditor();
const expect = process.env.VT_JOURNEY_SOCKET;
const resolved = xdgControlSocketPath();                     // the PRODUCTION resolver — no override anywhere
if (expect !== undefined && resolved !== expect) { process.stderr.write(`socket mismatch: ${resolved} != ${expect}\n`); process.exit(2); }
setNotifySink((msg, level) => out({ event: "notify", level, msg }));
setSpliceRender(() => { ed.renders += 1; });
setTargetGuardFactory(() => new TargetGuard({
	mount: { instance: () => ed, checkMounted: () => true, valid: () => true },
	editor: ed as unknown as GuardEditor, client: () => currentVoiceClient(),
}));
setTimeout(() => { process.stderr.write("journey-driver: watchdog\n"); process.exit(75); }, 60_000);
const client = () => { const c = currentVoiceClient(); return c ? { id: c.id, state: c.state } : null; };
const guard = () => { const g = currentTargetGuard(); return g ? { live: g.live, reason: g.revocationReason } : null; };
async function quit() { releaseVoiceClient(); setTargetGuardFactory(null); setSpliceRender(null); setNotifySink(() => {}); }
out({ event: "ready", socket: resolved, node: process.version, draft: ed.getLines(), caret: ed.getCursor() });
const rl = createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const line of rl) {
	let req: { tag?: number; op?: string; args?: { text?: string } } = {};
	try { req = line.length <= 65536 ? JSON.parse(line) : (() => { throw new Error("line too long"); })(); } catch (e) { out({ tag: req.tag, ok: false, error: String(e) }); continue; }
	try {
		switch (req.op) {
			case "start": { const r = runVoiceAction("start", "journey", { sendContext: true }); out({ tag: req.tag, ok: true, ...r, ...client() }); break; }
			case "stop": { const r = runVoiceAction("stop"); out({ tag: req.tag, ok: true, ...r, ...client() }); break; }
			case "cancel": { const r = runVoiceAction("cancel"); out({ tag: req.tag, ok: true, ...r, ...client() }); break; }
			case "mutate": { ed.userTypes(req.args?.text ?? "x"); out({ tag: req.tag, ok: true, guard: guard(), client: client() }); break; }
			case "snap": { out({ tag: req.tag, ok: true, draft: ed.getLines(), caret: ed.getCursor(), inserts: ed.inserts, renders: ed.renders, client: client(), guard: guard() }); break; }
			case "quit": { await quit(); out({ tag: req.tag, ok: true }); process.exit(0); }
			default: out({ tag: req.tag, ok: false, error: `unknown op ${req.op}` });
		}
	} catch (e) { out({ tag: req.tag, ok: false, error: e instanceof Error ? e.message : String(e) }); }
}
await quit(); process.exit(0);                                 // stdin EOF: a dead pytest leaves no child
```

> **Implementer notes.** (1) The `mock-editor.ts` change subscription: read how `fireChange()` reaches listeners
> and route NON-own changes to `onTextChanged` exactly as editor.ts:194 does (the `own` flag above covers the
> splice's own insert). (2) `currentTargetGuard` is exported (session.ts:101) — import it for `guard()`.
> (3) The draft/caret may instead be passed via the `start` op's args or a `seed` op — keep the boot-time
> env approach only if it keeps the driver stateless; either way the draft is set BEFORE the first Start.
> (4) Keep the driver free of `console.log`; diagnostics go to stderr.

#### Task 2 SOURCE — `tests/test_native_editor_journeys.py` (appended; contract skeleton)

```python
# --- Pi leg (P1.M3.T1.S3): the real session.ts + node:net client against the production daemon ------------
PI_DRIVER = os.path.join(HERE, "..", "integrations", "pi", "test", "journey-driver.ts")
PI_DEADLINE_S = 60.0
PI_LINE_CAP = 64 * 1024
PI_SCRATCH_PREFIX = "vt-pi."

class PiNetDriver:
    """Bounded JSON-lines driver for integrations/pi/test/journey-driver.ts (own process group)."""

    def __init__(self, h, draft: str, caret_col: int):
        self.tmp = tempfile.mkdtemp(prefix=PI_SCRATCH_PREFIX, dir="/tmp")      # private HOME
        self.events: collections.deque = collections.deque(maxlen=2000)
        self._q: queue.Queue = queue.Queue(maxsize=1000)
        self._partial = bytearray(); self.err_ring = bytearray(); self.error: str | None = None
        self.deadline = time.monotonic() + PI_DEADLINE_S
        env = {k: v for k, v in os.environ.items() if k not in (
            "DISPLAY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "DBUS_SESSION_BUS_ADDRESS")}
        env.update({"XDG_RUNTIME_DIR": h.runtime_dir, "HOME": os.path.join(self.tmp, "home"),
                    "VT_JOURNEY_SOCKET": h.socket_path, "VT_JOURNEY_DRAFT": draft, "VT_JOURNEY_CARET": str(caret_col)})
        self.proc = h.register_child(subprocess.Popen(   # noqa: S603 — fixed argv; the harness reaps it too
            ["node", os.path.abspath(PI_DRIVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, start_new_session=True, env=env, cwd=os.path.join(HERE, "..", "integrations", "pi")))
        atexit.register(self.close)
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self):   # raw chunks → lines (partial ≤ PI_LINE_CAP) → json → queue (full ⇒ error)
        ...
    def _read_stderr(self):   # chunks → bounded 16 KiB ring (never blocks the child)
        ...
    def request(self, op: str, args: dict | None = None, timeout: float = 10.0) -> dict:
        """One JSON line in; wait for the response with the same tag (monotonic deadline); events seen meanwhile
        are appended to self.events. Raises TimeoutError (never blocks past the deadline)."""
        ...
    def wait_event(self, pred, timeout: float = 10.0) -> dict: ...
    def notifies(self) -> list[tuple[str, str]]: return [(e["level"], e["msg"]) for e in self.events if e.get("event") == "notify"]
    def close(self): ...     # quit(3 s) → stdin.close → wait(2 s) → killpg TERM → 0.5 s → KILL → waitpid; rmtree


def test_pi_net_client_production_stack_journey():
    from tests.native_editor_harness import NativeEditorHarness
    prefix = f"{SEED_PROSE} Hello world, "
    pi = None
    with NativeEditorHarness() as h:
        try:
            if not h.host_tokenizer_available():      # adapt to the fixture's real accessor (S1: tokenizer_available)
                pytest.skip("tokenizer.json absent — seeded mode unavailable")
            pi = PiNetDriver(h, prefix + "tail", len(prefix))
            ready = pi.wait_event(lambda e: e.get("event") == "ready")
            assert ready["socket"] == h.socket_path and ready["node"].startswith("v24.")

            # 1. Seeded Start → listening (over-budget seed APPLIES via the real tokenizer).
            r = pi.request("start"); assert r["ok"] and r["sent"] is True, r; sid1 = r["id"]; assert sid1
            assert h.wait_for_native_state("listening"), h.owner_stage()
            n = pi.wait_event(lambda e: e.get("msg") == "voice-typing: listening — context seeded from the editor")
            assert h.pump_tick(); s = pi.request("snap"); assert s["client"]["state"] == "listening"

            # 2. Unicode final → byte-exact splice at the caret, verified ACK, ONE undoable edit.
            h.begin_utterance(1); h.deliver_final(1, UNICODE_FINAL); h.finish_utterance()
            ins = pi.wait_event(lambda e: e.get("event") == "insert")
            assert ins["text"] == UNICODE_FINAL and ins["colAfter"] - ins["colBefore"] == len(UNICODE_FINAL), ins
            assert _ack_settled(h)            # the fixture acceptance's daemon-side expression (Critical #9)
            s = pi.request("snap")
            assert s["draft"] == [prefix + UNICODE_FINAL + " tail"] and s["caret"] == {"line": 0, "col": len(prefix) + len(UNICODE_FINAL)}, s
            assert s["inserts"] == 1 and s["renders"] >= 1 and s["client"]["state"] == "listening"
            assert h.backend.calls == [] and h.notify_calls == [] and [l for l, _ in pi.notifies() if l == "warning"] == []

            # 3. Stop with an utterance in flight → drained final delivered + ACKed, ended(stopped).
            h.begin_utterance(2)
            r = pi.request("stop"); assert r["sent"] is True, r
            assert h.wait_for_native_state(lambda st: st in ("draining", "finishing")); h.pump_tick()
            h.deliver_final(2, DRAIN_TEXT)
            ins = pi.wait_event(lambda e: e.get("event") == "insert"); assert ins["text"] == DRAIN_TEXT, ins   # BEFORE the tail
            assert _ack_settled(h); h.finish_utterance()
            assert h.wait_for_native_state("ended"); h.pump_tick()
            pi.wait_event(lambda e: e.get("msg") == "voice-typing: dictation ended (stopped).")
            s = pi.request("snap"); assert s["draft"] == [prefix + UNICODE_FINAL + DRAIN_TEXT + " tail"], s

            # 4. Cancel with an utterance in flight → discarded: no offer, no insert, recover → not_found.
            r = pi.request("start"); sid3 = r["id"]; assert sid3 != sid1
            assert h.wait_for_native_state("listening"); h.pump_tick(); h.begin_utterance(3)
            r = pi.request("cancel"); assert r["sent"] is True, r
            assert h.wait_for_native_state("ended"); h.pump_tick()
            h.deliver_final(3, "scratch that"); h.finish_utterance(); h.pump_tick()
            pi.wait_event(lambda e: e.get("msg", "").startswith("voice-typing: dictation ended (cancelled)"))
            s = pi.request("snap"); assert s["draft"] == [prefix + UNICODE_FINAL + DRAIN_TEXT + " tail"] and s["inserts"] == 2, s
            assert h.recover(sid3).get("error") == "not_found"
            assert "scratch that" not in [e.get("text") for e in pi.events if e.get("event") == "insert"]

            # 5. USER-STYLE draft mutation through the REAL guard, then the in-flight final → recovery-only.
            r = pi.request("start"); sid5 = r["id"]; assert h.wait_for_native_state("listening"); h.pump_tick()
            h.begin_utterance(5)
            m = pi.request("mutate", {"text": "x"})
            assert m["guard"] and m["guard"]["live"] is False and m["guard"]["reason"], m       # the REAL guard revoked
            assert h.wait_for_native_state(lambda st: st in ("draining", "finishing")), h.owner_stage()   # client.lost() reached the daemon
            h.pump_tick()                                                  # hermetic_ci: through a pump turn FIRST
            h.deliver_final(5, LOSS_DRAIN_TEXT); h.finish_utterance()
            assert h.wait_for_native_state("ended"); h.pump_tick()
            w = pi.wait_event(lambda e: e.get("event") == "notify" and "dictation ended (target_lost)" in e.get("msg", ""))
            assert w["level"] == "warning" and w["msg"] == (TARGET_LOST_END + f" Unconfirmed text: `voicectl recover {sid5}`."), w
            s = pi.request("snap")
            assert s["draft"] == [prefix + UNICODE_FINAL + DRAIN_TEXT + "x tail"] and s["inserts"] == 2, s   # user edit only; drain final NEVER inserted
            assert h.recover(sid5)["text"] == LOSS_DRAIN_TEXT
            notes = pi.notifies()
            assert sum("dictation ended (target_lost)" in msg for _, msg in notes) == 1
            assert not [msg for _, msg in notes if msg.startswith("voice-typing: dictation stopped (")], notes
            assert not [msg for _, msg in notes if "no pinned target" in msg], notes
            assert [l for l, m_ in notes if l == "warning"] == ["warning"]
            assert h.backend.calls == [] and h.notify_calls == []
        finally:
            if pi is not None:
                pi.close()

TARGET_LOST_END = ("voice-typing: dictation ended (target_lost) — the draft or caret changed, "
                   "so dictation stopped here; start dictation again to continue.")   # session.ts ~:184 — pin (T4.S2)
```

> **Implementer notes.** (1) Reuse S2's module constants (`UNICODE_FINAL`, `DRAIN_TEXT`, `LOSS_DRAIN_TEXT`,
> `SEED_PROSE`) by name — do not redefine them; add only `PI_*` names. (2) `_ack_settled(h)` wraps the fixture
> acceptance's expression (`tns._until(lambda: h.d._native_queue is not None and h.d._native_queue.outstanding
> is None and h.d._native_queue.pending_count == 0, 3.0)`) — read :107/:239 and reuse exactly. (3) Stage names:
> adapt to `h.owner_stage()` values (Task 0). (4) `h.host_tokenizer_available()` is a placeholder — use the
> fixture's real accessor (`HarnessHost.tokenizer_available` :157) or the fixture's skip idiom from its seeded
> acceptance test. (5) `h.pump_tick()` returns bool — assert it where a pump turn is load-bearing (phases 3/5).
> (6) Every `assert` message carries the offending dict so a failure is diagnosable in one run.

#### Task 3 SOURCE — README (Mode A)

Under `## Development` (after its first paragraph) add one line:
> The production-stack journey (`node test/journey-driver.ts`, driven by `tests/test_native_editor_journeys.py`) is documented under [Tests](#tests) — it is the only Pi suite that talks to the real daemon.

Append under `## Tests`, after the existing `sh` block and its bullet:

```markdown

### Production-net-client journey (P1.M3.T1.S3 — real `session.ts` + `node:net`, production daemon)

The `npm test` suites above are **fake-peer** suites: `FakeTransport` + `FakeClock` behind `setVoiceIoForTest`.
The real-TUI Pi/Pi-Bolt PTY suites (`tests/pi_t10c_pty.py` with its scripted peer `tests/pi_t10c_fake_daemon.mjs`,
and `tests/pi_wrapper_smoke.py`) qualify the editor binaries. The case below is a third class — **opt-in locally**:

```sh
VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client
```

- **Real:** `runVoiceAction` and the session callbacks (`session.ts`), `NativeSessionClient`, the `node:net`
  transport (`connectNativeSocket`), the `TargetGuard`, `applySplice`, real timers (ping/pong, 5 s ACK deadline),
  the canonical `$XDG_RUNTIME_DIR/voice-typing/control.sock` resolved by `xdgControlSocketPath()`, the
  **production** `VoiceTypingDaemon` + `ControlServer` (`tests/native_editor_harness.py`), and the real tokenizer
  for one over-budget seed prime. Driver: `test/journey-driver.ts` (Node **24.22.0**, type stripping; not in `npm test`).
- **Controlled:** the editor object (a `MockEditor` behind the `SpliceEditor` surface and the guard's observation
  hooks — not Pi's editor component), the notification sink, ASR/audio/desktop/typing (the fixture's fakes and
  tripwires). `setVoiceIoForTest` is never called; `index.ts`/`editor.ts` are never imported.
- **Proves:** seeded Start → `listening — context seeded`; a byte-exact Unicode final spliced at the caret with a
  verified ACK on the wire; **Stop** with an utterance in flight delivers the drained final and ends `stopped`;
  **Cancel** discards it (`editor-recover` → `not_found`); a user-style draft mutation observed by the **real guard**
  ends `target_lost` with ONE warning naming `voicectl recover <id>`, nothing inserted, and `editor-recover`
  returning the exact drain words — with zero generic typing/desktop calls.
- **Skips** (never fails) when `VT_PI_NET` is unset or `node` is absent; CI makes it mandatory and asserts the
  Node pin. Bounds: JSON-lines IPC with 64 KiB line cap and bounded queues, 10 s per request, 60 s journey deadline
  and driver watchdog → SIGKILL of the process group, teardown on every path.
- **Limits:** finals arrive through the fixture's production `on_final` relay (no microphone); this qualifies the
  Pi **client** against the daemon — it does **not** replace `npm test`, the Pi/Pi-Bolt TUI PTY suites, or the
  EOF/protocol-fault/shutdown coverage in `tests/test_native_socket.py`.
```

### Implementation Patterns & Key Details

```python
# PATTERN — every phase is gated by events + daemon state + a pump turn, never a sleep (Critical #3/#4):
r = pi.request("start"); assert r["sent"]
assert h.wait_for_native_state("listening"); pi.wait_event(lambda e: e.get("msg", "").startswith("voice-typing: listening"))
h.pump_tick()

# PATTERN — the loss: the REAL guard revokes on a user-style mutation; the final is released AFTER a pump turn:
m = pi.request("mutate", {"text": "x"}); assert m["guard"]["live"] is False
assert h.wait_for_native_state(lambda st: st in ("draining", "finishing")); assert h.pump_tick()
h.deliver_final(5, LOSS_DRAIN_TEXT); h.finish_utterance()

# PATTERN — the controlled editor records the verified edit (the ONLY insert record; the ACK follows synchronously):
def insertTextAtCursor(self, text):  # TS in the driver
    colBefore = self.mock.getCursor().col; self.own = True
    try: self.mock.insertTextAtCursor(text) finally: self.own = False
    out({event: "insert", text, colBefore, colAfter: self.mock.getCursor().col})
```

### Integration Points

```yaml
PRODUCTION STACK (driven, not edited):
  - session.ts: "runVoiceAction(start|stop|cancel) + callbacks; ensureVoiceClient → xdgControlSocketPath + connectNativeSocket"
  - native-client.ts/net-transport.ts: "real timers; node:net on the canonical socket; ack() on verified edits"
  - src/guard.ts + src/splice.ts: "new TargetGuard({...}) over the controlled editor; applySplice via session.onOffer"
  - daemon: "NativeEditorHarness (S1): begin_utterance/deliver_final/finish_utterance, wait_for_native_state, pump_tick, recover"
TEST SEAMS (test-local only): "setNotifySink (event stream), setTargetGuardFactory (REAL TargetGuard), setSpliceRender (counter)"
NOT USED: "setVoiceIoForTest; index.ts; editor.ts; harness start_session/stop/cancel/lost (the client owns the wire)"
DOCS: "integrations/pi/README.md ## Tests (+ pointer in ## Development)"
SELECTION: "VT_PI_NET=1 … -k pi_net_client; P1.M3.T2.S1 makes it mandatory + asserts node v24.22.0"
```

## Validation Loop

> FULL PATHS; two timeouts (AGENTS.md). No daemon in the foreground (the fixture never calls `run()`).

### Level 1: Syntax + hermeticity
```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python -m py_compile tests/test_native_editor_journeys.py && echo "py OK"
grep -nE "setVoiceIoForTest|from \"\.\./(index|editor)\.ts\"" integrations/pi/test/journey-driver.ts   # expect: none
grep -nE "^\s*(enum|namespace) |constructor\((private|public|readonly) " integrations/pi/test/journey-driver.ts   # expect: none
cd integrations/pi && timeout 120 npx tsc --noEmit -p . ; cd ../..          # must still pass (driver included if test/ is)
# bounded boot, no hang: wrong expectation ⇒ clean non-zero exit
XDG_RUNTIME_DIR=/tmp VT_JOURNEY_SOCKET=/nonexistent timeout 10 node integrations/pi/test/journey-driver.ts </dev/null; echo "exit=$?"   # exit=2
```

### Level 2: THE journey (the gate)
```bash
cd /home/dustin/projects/voice-typing
VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client -v   # bash-tool ≥ 400
# Expected: 1 passed. A failure names the phase (assert messages carry the dict) — reconcile against the research
#   note and the fixture; NEVER loosen an assertion (a stray loss notice or a missing ended is a FINDING: report it).
timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client      # env unset → 1 skipped
timeout 120 .venv/bin/python -m pytest tests/test_native_editor_journeys.py --collect-only -q            # both cases listed, no import error
```

### Level 3: Neighbors stay green
```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_native_editor_harness.py -q          # S1 untouched
cd integrations/pi && timeout 300 npm test 2>&1 | tail -6 ; cd ../..                  # 16 files, unchanged (bash ≥ 360)
```

### Level 4: Teardown + scope guard
```bash
cd /home/dustin/projects/voice-typing
pgrep -af journey-driver || echo "no leftover driver"; ls /tmp | grep -E '^vt-pi\.' || echo "no scratch"
git status --short      # exactly: ?? integrations/pi/test/journey-driver.ts
                        #          M tests/test_native_editor_journeys.py (Pi case + skip relocation)
                        #          M integrations/pi/README.md   (+ S2's own files if it landed concurrently)
git diff -- tests/test_native_editor_journeys.py | grep -E "^-" | grep -vE "pytestmark|skipif|^\-\-\-|^-$" | head   # no removed nvim logic
# Any change to native_editor_harness.py, voice_typing/, integrations/pi/*.ts, src/, package.json, *.test.ts = SCOPE VIOLATION.
```

## Final Validation Checklist

### Technical Validation
- [ ] py_compile OK; driver loads under Node 24; no `setVoiceIoForTest`, no `index.ts`/`editor.ts` import; erasable TS only.
- [ ] `VT_PI_NET=1 … -k pi_net_client` → 1 passed with `VT_NVIM_PTY` unset; env unset → skipped; collect-only lists both cases.
- [ ] S1 suite + `npm test` green; no leftover driver/scratch/runtime dir/owner-pump threads.

### Feature Validation
- [ ] Seeded Start → `listening — context seeded from the editor` (over-budget seed, real tokenizer) on the real wire.
- [ ] Unicode final byte-exact (`… ✓ tail`), caret at `len(prefix)+len(final)`, ONE insert, render requested, VERIFIED ACK settled daemon-side, client still `listening`.
- [ ] Stop in-flight → drained final delivered + ACKed BEFORE the tail; `dictation ended (stopped).`; draft exact.
- [ ] Cancel in-flight → no offer/insert; draft unchanged; `dictation ended (cancelled)`; `editor-recover` → `not_found`.
- [ ] Real-guard mutation → `revocationReason` set; daemon reached draining; final released after a pump turn; ONE warning == `TARGET_LOST_END + recover hint`; zero loss notices; draft has only the `x`; `recover(sid5)["text"] == "words still in flight"`; tripwires zero throughout.

### Code Quality Validation
- [ ] Gates are events + daemon state + pump turns (no sleeps); IPC bounded (line cap, queues, deadlines); watchdog + killpg teardown in `finally`/`atexit`/`register_child`.
- [ ] Only the three test-local seams installed; the real guard/client/transport/splice run; the loss is a user-style mutation.
- [ ] The nvim case's skip rule and body are byte-identical apart from the relocated decorators; S2 constants reused by name.
- [ ] Only the 3 files changed.

### Documentation & Deployment
- [ ] README `## Tests` distinguishes the three coverage classes (command, skip rule, Node pin, bounds, limits); `## Development` pointer.
- [ ] Module docstring + driver header state the honest boundary (driven finals; controlled editor; real net; no mic/CUDA/model; not TUI qualification).

## Anti-Patterns to Avoid

- ❌ Don't call `setVoiceIoForTest`, wrap the transport, or import `index.ts`/`editor.ts` — that is the fake-peer suite again (Critical #1/#9).
- ❌ Don't call `guard.revoke()`/`client.lost()` for the loss phase — mutate the draft through the guard's hooks (Critical #2).
- ❌ Don't release the loss final before the pump observed the revocation; don't run `finish_utterance()` before the drain final / the insert event (Critical #3/#4).
- ❌ Don't append the Pi case under S2's module-level nvim skip — it would never run alone (Critical #5).
- ❌ Don't use non-erasable TypeScript or let anything but the IPC write to stdout (Critical #6).
- ❌ Don't retry a `lease:timeout`/`ack:timeout`/`start:timeout` or delete a notice assertion to get green — report the finding (Critical #7/#13).
- ❌ Don't guess the splice text/caret or loosen to `startswith` — reconcile against `splicePadding` + the oracle (Critical #8).
- ❌ Don't leave the driver/scratch behind on any path (Critical #11); don't touch the user's desktop env (Critical #12).
- ❌ Don't add the driver to `npm test`, edit `package.json`, the fixture, production `.ts`, or `pyproject.toml`.
- ❌ Don't claim in docs that this replaces `npm test` or the Pi/Pi-Bolt PTY qualification.

---

**Confidence Score: 8/10** — the loading mechanism is spiked, every seam/timer/hook/padding rule is pinned from
source, the fixture API is landed, and the IPC/driver/test contracts are specified verbatim. The −2 reserves
genuine integration unknowns only a live run resolves: (a) S2's final module shape (its skip relocation must be
adapted, never duplicated); (b) which guard hook revokes on the mutation (all three fire in production order; the
non-own text change is the safety net); (c) the exact splice text/caret unit confirmed against the oracle; (d) the
daemon-side ACK-settled expression's exact attribute names. Each has a Task-0 read + a "never loosen" rule.

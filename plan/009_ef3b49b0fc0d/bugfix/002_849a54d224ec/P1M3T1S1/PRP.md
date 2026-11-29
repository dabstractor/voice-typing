# PRP — P1.M3.T1.S1: Build the bounded private production-control test fixture (`tests/native_editor_harness.py`)

## Goal

**Feature Goal**: Create the shared, reusable test fixture that qualifies the PRODUCTION stack (real `VoiceTypingDaemon` owner pump + real `ControlServer` on the private **canonical** `$XDG_RUNTIME_DIR/voice-typing/control.sock`) against real editor clients — with every ASR/audio/desktop/typing effect replaced by fakes, bounded waits, controlled utterance/final/drain seams, real-control-client recovery reads, and guaranteed teardown. It is the substrate P1.M3.T1.S2 (real Neovim on a PTY) and P1.M3.T1.S3 (real Pi client over `node:net`) build on. Its OWN acceptance is a lifecycle + teardown smoke (including failure-path cleanup), not "test-writing only".

**Deliverable** (TWO new files; nothing else changes):
1. `tests/native_editor_harness.py` — `NativeEditorHarness` (context manager) exposing `runtime_dir`/`socket_path`, `start_session`, `wait_for_native_state`, `begin_utterance`, `deliver_final`, `finish_utterance`, `recover`, `advance`/`pump_tick`, `stop`/`cancel`/`lost`, `close`; a `HarnessHost` (the imported `_BHost` + a `prime_prompt` that runs the REAL `PromptedExecutor.install_initial_prompt` on a warmed executor stub with the REAL offline tokenizer); scoped desktop/typing tripwires; bounded log capture; `finally` cleanup of socket, threads, children, scratch.
2. `tests/test_native_editor_harness.py` — the fixture's acceptance suite: lifecycle (start → listening → final → ACK → stop → ended), seeded start incl. a genuine over-budget seed (BUG-001 path), the loss-drain seam (P1.M1.T2.S2), bounded-wait behavior, privacy, and teardown/failure cleanup.

**Success Definition**:
- (a) The harness runs the production `VoiceTypingDaemon` + `ControlServer.start()` on the canonical path inside a private short 0700 `XDG_RUNTIME_DIR` (both real clients resolve it with no override); HOME isolated; desktop env stripped for the daemon only.
- (b) No global `subprocess` monkeypatch: consumers may launch real editors (Neovim/Node) intentionally; desktop/typing tripwires are scoped to the backend object + the notify path.
- (c) API: `start_session(sid, context)` → `starting` → `listening`; `begin_utterance(uid)` sets the in-flight state + host boundary/relay; `deliver_final(uid, text)` drives the production `on_final` relay; `finish_utterance()` runs the run-loop drain tail (`_text_in_flight.clear(); _complete_drain(); _flush_native_end()`); `wait_for_native_state(...)` is strictly bounded and pump-aware; `recover(sid)` reads `editor-recover` over a NEW real control client.
- (d) Seeded prime: the real tokenizer (cached `tokenizer.json`, no model load) through a warmed `PromptedExecutor` stub — a ~400-word seed APPLIES (tokens ≤ 223) and `listening` carries `context_seeded: true`; a short seed control passes.
- (e) Native clock/timers are faked (`_native_clock`/`_native_timers`) so ACK/settle deadlines are driven deterministically; `advance(s)` fires them.
- (f) Teardown in `finally`: server stopped, zero `owner-pump*` threads, socket + runtime dir removed, no leaked children — proven by a failure-path test that raises mid-session.
- (g) `timeout 300 .venv/bin/python -m pytest tests/test_native_editor_harness.py -q` green; `tests/test_native_socket.py` + `tests/test_native_lifecycle.py` still green; no foreground daemon, no model import, no live socket, no mic/CUDA.
- (h) Only the two new files exist; `tests/test_native_socket.py` (edited by the parallel P1.M2.T2.S1), `test_native_lifecycle.py`, `conftest.py`, `daemon.py`, `prompt_engine.py` are UNCHANGED.

## User Persona

**Target User**: The authors of P1.M3.T1.S2/S3 (and the CI leg P1.M3.T2.S1) — they need a trustworthy production stack with injectable audio seams and bounded control, so their journeys assert editor/adapter behavior rather than re-inventing daemon plumbing. Secondary: every future maintainer running the hermetic CI leg.

**Use Case**: `with NativeEditorHarness() as h: c = h.start_session("sid-1"); h.begin_utterance(7); ... h.deliver_final(7, "hello"); h.finish_utterance(); assert c.expect()["event"] == "final"; ...` — and then S2 launches Neovim in a PTY pointing at `h.socket_path`, or S3 spawns a Node driver importing `native-client.ts`.

**Pain Points Addressed**: `test_native_socket._build_env` patches ALL of `subprocess` (blocks intentional editor launches), uses a noncanonical socket path (the real clients can't find it), has no bounded utterance/drain/recovery controls, and its teardown is pytest-fixture-bound. Every real-stack journey so far rebuilt ~150 lines of plumbing ad hoc (hermetic_ci) — and that ad hoc harness immediately exposed a protocol-level gap the fake-peer suites could not see.

## Why

- hermetic_ci.md prescribes exactly this: "a shared fixture (proposed `tests/native_editor_harness.py`) with an isolated ControlServer, private canonical XDG socket, explicit fake host/capture controls, and assertable backend/desktop tripwires. Expose bounded test orchestration (wait for listen/drain/terminal state, begin utterance, deliver final, release text(), read recovery) outside the owner wire." This task is that fixture.
- The PRD's validation found that "the only suite test of this contract … calls `d.native_lost()` directly with no pump running, so the integration short-circuit is invisible" — the harness keeps the REAL owner pump running and drives only the reader/run-loop seams, so S2/S3 can catch exactly that class of bug.
- Canonical socket + scoped tripwires are what make the real clients usable without overrides while still proving "zero generic backend writes."
- Built once, consumed twice (S2 + S3) and then by CI (P1.M3.T2.S1).

## What

A context-managed harness object wrapping the production daemon/ControlServer with: a `HarnessHost(_BHost)` whose `prime_prompt` runs the real prompt fit on a warmed stub + real offline tokenizer; `_NoBackend` as the typing tripwire; a notify/hyprctl tripwire recorder; `FakeClock`/`ManualTimers` on `_native_clock/_native_timers`; a bounded log ring; and the orchestration API. Plus its acceptance suite.

### Success Criteria

- [ ] `NativeEditorHarness` is a context manager; `__enter__` brings up the stack, `__exit__`/`close()` tears it down idempotently in `finally`.
- [ ] `socket_path == f"{runtime_dir}/voice-typing/control.sock"`; the dir is 0700 and the path is < 100 bytes; `XDG_RUNTIME_DIR` + `HOME` are isolated (monkeypatch-scoped or env-restored).
- [ ] `subprocess.run/Popen` are NOT patched by the harness (a test asserts a trivial `Popen(["true"])` works inside the context).
- [ ] `start_session` reaches `listening`; `begin_utterance`/`deliver_final`/`finish_utterance` produce a `final` frame + accept an `applied` ACK; `stop` → `finishing` → `ended(stopped)`.
- [ ] Over-budget seeded start → `context_seeded: true` via the real tokenizer (no CUDA/model import — assert `torch`/`ctranslate2`/`RealtimeSTT` absent from `sys.modules`).
- [ ] Loss with an utterance in flight → `ended(target_lost, recoverable=true)` and `recover(sid)` returns the drained text over a new connection.
- [ ] `wait_for_native_state` with an unsatisfiable predicate returns `False` within its timeout; no unbounded waits anywhere (grep: no bare `time.sleep` outside `_until`-style polling).
- [ ] Privacy: the bounded log ring never contains dictated text (counts only).
- [ ] Failure-path test: an exception mid-session still leaves no socket file, no `owner-pump*` threads, no children, no runtime dir.
- [ ] `tests/test_native_editor_harness.py` green; `test_native_socket.py` + `test_native_lifecycle.py` green.

## All Needed Context

### Context Completeness Check

_Pass._ The design brief (hermetic_ci.md) is read in full and quoted; every reusable seam is located with its exact signature (`_BHost`, `_NoBackend`, `_ev`, `_text_returned`, `Client`, `_until`, `hermetic_cfg`, `_DaemonFakeFeedback`, `_ok_probe`, `FakeClock`/`ManualTimers`, `_CaptureBoundary`); the reason `_build_env` is not drop-in is verified at the source (global Popen patch, noncanonical path, fixture-bound teardown, parallel task editing the file); the warmed-executor + real-tokenizer stub recipe is taken from the existing `test_prompt_engine` precedent and the BUG-001 repro; the API contract for S2/S3 is enumerated; and the constraints (AGENTS.md timeouts, bounded logs, short private paths, no foreground daemon) are pinned.

### Documentation & References

```yaml
# MUST READ — the design brief (authoritative) 
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/hermetic_ci.md
  why: "§'Proposed boundaries and acceptance': the fixture's name/path, isolated ControlServer,
        private canonical XDG socket, fake host/capture controls, assertable tripwires, the bounded
        orchestration list (wait/begin/deliver/release/recover), 'readiness/events before final
        injection, not arbitrary sleeps; wait through a pump tick before releasing the loss final',
        'drive the production on_final relay and _complete_drain run-loop tail explicitly … name that
        test boundary honestly', the real-tokenizer over-budget prime ('not claim model load'),
        no transcript logs. §'Evidence and scope': why _build_env must not be imported unchanged
        (all-Popen patch; noncanonical ctl.sock) and which seams to reuse."
  critical: "Canonical socket path; no broad Popen monkeypatch; bounded everything; the harness
             boundary is the run-loop tail (no foreground daemon)."

# MUST READ — the verified reuse/build split, API design, acceptance matrix, constraints, scope
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M3T1S1/research/native_editor_harness.md
  why: "§1 WHY _build_env is a pattern not drop-in (4 verified reasons incl. the parallel edit).
        §2 REUSE (exact imports + signatures) vs BUILD (HarnessHost, API, scoped tripwires, fake
        native clock). §3 the honest test boundary. §4 the acceptance matrix (6 groups). §5 AGENTS.md
        constraints. §6 consumers + scope."
  section: "ALL load-bearing — §2 is the spec."

# MUST READ — the pattern source (READ; import its Client/_until; DO NOT edit — parallel task owns it)
- file: tests/test_native_socket.py
  why: "_build_env :186 (the pattern: host_factory delivery, FakeClock/ManualTimers → _native_clock/
        _native_timers, ControlServer(d, socket_path=…, accept_timeout=0.05)), _no_subprocess (the
        global Popen patch to AVOID), _owner_listening (the 10-line start handshake to reimplement as
        start_session), _emit_final (the on_final relay drive), Client :121 (send/recv/expect with
        timeouts — IMPORT), _until :111 (bounded poll — IMPORT), the teardown assertions (sessions
        drained; no owner-pump threads)."
  critical: "DO NOT edit this file (P1.M2.T2.S1 is editing it in parallel). Import Client/_until
             only. Never call _build_env/_no_subprocess."

# MUST READ — the fake seams (IMPORT)
- file: tests/test_native_lifecycle.py
  why: "_BHost :93 (generation=3, arm_seq bump in set_microphone(True), relay_event, capture_boundary),
        _NoBackend :83 (type_text/press_backspace raise), _ev(uid,…) :111, _text_returned(d) :142 (the
        drain tail: _text_in_flight.clear(); _complete_drain(); _flush_native_end()), _make pattern."
  critical: "Subclass _BHost as HarnessHost; call _text_returned from finish_utterance (do not
             reimplement). The drain final must be delivered BEFORE finish_utterance releases text()."

# MUST READ — config + daemon fakes (IMPORT)
- file: tests/conftest.py
  why: "hermetic_cfg(cfg, *, state_file=None) :22 — duck_mode='off', private state_file."
- file: tests/test_daemon.py
  why: "_DaemonFakeFeedback, _ok_probe (mic prober), _FakeBackend — the construction fakes _build_env uses."
  critical: "Import via `import tests.test_daemon as td` (the existing idiom)."

# MUST READ — the production objects under test (READ-ONLY)
- file: voice_typing/daemon.py
  why: "VoiceTypingDaemon(cfg, fb, backend=, host_factory=, mic_prober=); ControlServer(d,
        socket_path=, accept_timeout=); _native_clock/_native_timers :1441-1442; the owner pump
        (~:536-630, thread named owner-pump*; ACK deadline check :595; ack :629); native_stop/
        native_cancel/native_lost :4029/:4159/:4187; _complete_drain :2955; editor-recover handling
        :5213 (bounded reply on a NEW connection)."
  critical: "The pump runs for real. The harness never calls run(); it drives on_final + the
             _text_returned tail. The socket path resolver reads XDG_RUNTIME_DIR — set it privately."

# MUST READ — the seeded-prime path (the real-tokenizer stub recipe)
- file: voice_typing/prompt_engine.py
  why: "PromptedExecutor.install_initial_prompt :426 (APPLIED only on a WARMED self._model with a
        tokenizer; _token_ids normalizes Encoding.ids post P1.M1.T1.S1; budget 448//2-1 = 223);
        model_tokenizer :209 (hf_tokenizer then .tokenizer fallback)."
  pattern: "Stub: ex = PromptedExecutor('small.en','cuda','float16'); ex._model = types.SimpleNamespace(
            hf_tokenizer=Tokenizer.from_file(<cached tokenizer.json>), max_length=448) — the
            test_prompt_engine.py ~:502 precedent + the BUG-001 repro. NO model load."
  critical: "tokenizer.json lives under ~/.cache/huggingface/hub/models--Systran--faster-whisper-small.en/
             snapshots/*/tokenizer.json — locate via glob at runtime; SKIP the seeded tests (not error)
             if absent. Assert torch/ctranslate2/RealtimeSTT never enter sys.modules."

# CONTEXT — the parallel task (owns test_native_socket.py right now)
- file: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M2T2S1/PRP.md
  why: "P1.M2.T2.S1 (IN PARALLEL) edits voice_typing/daemon.py (ArmOutcome.native_busy, _context_reply),
        ctl.py, tests/test_native_socket.py (start-context busy tests), tests/test_daemon.py. Its
        daemon.py changes are additive (a defaulted field + an envelope branch) — the harness
        constructs the production daemon the same way and is unaffected."
  critical: "Do NOT edit test_native_socket.py/test_daemon.py/daemon.py. The harness only IMPORTS
             Client/_until and the td fakes (stable names)."
```

### Current Codebase tree (excerpt)

```bash
tests/
  conftest.py                     # hermetic_cfg — IMPORT
  test_native_socket.py           # Client/_until — IMPORT (parallel task editing it; do not touch)
  test_native_lifecycle.py        # _BHost/_NoBackend/_ev/_text_returned — IMPORT
  test_daemon.py                  # _DaemonFakeFeedback/_ok_probe — IMPORT (parallel task editing; import only)
  native_editor_harness.py        # <-- CREATE (the fixture)
  test_native_editor_harness.py   # <-- CREATE (the fixture's acceptance smoke)
voice_typing/
  daemon.py                       # production daemon + ControlServer + owner pump — READ-ONLY
  prompt_engine.py                # PromptedExecutor — READ-ONLY (stub its _model)
```

### Desired Codebase tree

```bash
tests/native_editor_harness.py          # NEW — NativeEditorHarness + HarnessHost + scoped tripwires
tests/test_native_editor_harness.py     # NEW — lifecycle/seed/loss/bounded/privacy/teardown acceptance
# NOTHING ELSE. No edits to existing tests, conftest, daemon.py, prompt_engine.py, config.
```

### Known Gotchas

```python
# CRITICAL #1 — DO NOT IMPORT/CALL _build_env OR _no_subprocess. The former uses a noncanonical
#   tmp/ctl.sock (the real clients resolve $XDG_RUNTIME_DIR/voice-typing/control.sock and would NOT
#   find it); the latter patches subprocess.run AND Popen globally (fatal for S2/S3's intentional
#   editor launches). Reuse the PATTERN (host_factory delivery, FakeClock/ManualTimers, accept_timeout)
#   and IMPORT only Client + _until + the fakes.

# CRITICAL #2 — CANONICAL SOCKET INSIDE A PRIVATE, SHORT XDG_RUNTIME_DIR. Create a 0700 dir with a
#   SHORT name (sun_path is 108 bytes; `tempfile.mkdtemp(prefix="vt-")` under /tmp or a short tmp_path
#   subdir), point XDG_RUNTIME_DIR at it (monkeypatch.setenv inside the harness's own pytest usage, or
#   save/restore os.environ in __enter__/__exit__ for standalone use), and pass
#   socket_path = f"{rt}/voice-typing/control.sock" to ControlServer (mkdir voice-typing 0700).
#   Verify the production resolver (`_default_control_socket_path`) agrees — assert it equals socket_path.

# CRITICAL #3 — SCOPED TRIPWIRES ONLY. The typing tripwire is the BACKEND OBJECT (_NoBackend: raises on
#   any type_text/press_backspace; record calls). The desktop tripwire is the notify/hyprctl path
#   (monkeypatch feedback's notify function to record, never spawn). NEVER patch subprocess module-wide.
#   The acceptance suite proves it: a trivial Popen(["true"]) succeeds inside the context.

# CRITICAL #4 — THE HONEST TEST BOUNDARY. No run() loop; the REAL owner pump runs; the harness drives
#   the reader seam (production `d.on_final(text)` after setting host.capture_boundary/relay_event)
#   and the run-loop tail (`_text_returned(d)` = _text_in_flight.clear(); _complete_drain();
#   _flush_native_end()). State this in the module docstring. The drain FINAL is delivered BEFORE
#   finish_utterance() (otherwise the drained utterance has nothing to retain).

# CRITICAL #5 — FAKE THE NATIVE CLOCK. d._native_clock = FakeClock().now; d._native_timers = ManualTimers()
#   (the _build_env idiom) so ACK/settle deadlines fire only when the test calls advance(s). Without
#   this the 5 s ACK deadline and settle timers run on wall clock → flaky/hanging tests. Use the SAME
#   FakeClock/ManualTimers classes test_native_socket uses (import them; do not reinvent).

# CRITICAL #6 — BOUNDED EVERYTHING. wait_for_native_state(pred, timeout) polls with _until (default
#   3 s, step 0.05) and returns bool; Client.recv/expect carry timeouts; recover() opens a NEW Client
#   with a timeout; close() joins threads with a bound; the log ring is capped (e.g. 500 lines). No
#   bare time.sleep outside the poll helper. Per AGENTS.md: inner `timeout 300` on pytest + bash-tool
#   timeout ≥ 400.

# CRITICAL #7 — SEEDED PRIME = REAL TOKENIZER, NO MODEL. HarnessHost.prime_prompt(seed, timeout):
#   build/keep a PromptedExecutor with ex._model = SimpleNamespace(hf_tokenizer=Tokenizer.from_file(
#   <cached tokenizer.json>), max_length=448); call ex.install_initial_prompt(seed) and map APPLIED →
#   the confirming prime result the daemon expects (mirror _PrimeHost in test_native_socket: it records
#   booleans only — never carries seed text). Locate tokenizer.json by glob under the HF cache; if
#   absent → the harness marks seeded mode unavailable and the seeded tests SKIP (never error).
#   Over-budget control: ' '.join(f'word{i}' for i in range(400)) must APPLY with tokens ≤ 223 (the
#   BUG-001 regression — P1.M1.T1.S1 landed _token_ids normalization). Assert no torch/ctranslate2/
#   RealtimeSTT in sys.modules after the seeded path.

# CRITICAL #8 — ISOLATE HOME + DESKTOP ENV FOR THE DAEMON ONLY. Set HOME to a private dir and strip
#   WAYLAND_DISPLAY/DISPLAY/HYPRLAND_INSTANCE_SIGNATURE from the environment the daemon code sees
#   (save/restore in __enter__/__exit__) so hyprctl/notify can never reach the user's session. Do NOT
#   mutate anything global that outlives the context. duck_mode='off' via hermetic_cfg.

# CRITICAL #9 — TEARDOWN IS THE DELIVERABLE TOO. close() in finally: srv.stop(); _until(no sessions);
#   join the owner-pump thread by name with a bound; assert no thread named owner-pump* survives;
#   remove the socket file + runtime dir; kill any child Popen the harness owns (TERM→KILL). The
#   failure-path acceptance test raises mid-session and then asserts all of the above.

# GOTCHA #10 — PRIVACY. The log ring captures formatted records but the acceptance asserts no dictated
#   text appears in it (the daemon logs counts/times only; the harness must not add any text-bearing
#   logging either). Mirror the `_assert_privacy` idea from test_native_socket.

# GOTCHA #11 — FULL PATHS (.venv/bin/python); ruff optional; mypy N/A. The parallel task is editing
#   test_native_socket.py/test_daemon.py — if a run shows their new tests red, that is NOT this task's
#   failure; run only this task's file + test_native_lifecycle.py for the regression check, and
#   test_native_socket.py as a read-only import sanity (its own tests may be mid-edit).
```

## Implementation Blueprint

### Data models and structure

```python
# tests/native_editor_harness.py
@dataclass
class HarnessConfig:
    start_timeout: float = 3.0        # bounded start_session handshake
    state_timeout: float = 3.0        # default wait_for_native_state budget
    log_ring_size: int = 500          # bounded captured log lines (no transcripts)

class HarnessHost(_BHost):            # the imported fake recorder host
    # __init__: super().__init__; self.primed: list[bool] = []; self._executor = None; self._tok_available = <bool>
    def prime_prompt(self, seed, timeout=1.0) -> <the confirming result _PrimeHost returns>:
        # None/"" → clear-confirm; else run the REAL install_initial_prompt on the warmed stub;
        # map APPLIED→confirm(True), UNCONFIRMED→confirm(False); record booleans only.

class NativeEditorHarness:            # context manager
    runtime_dir: str; socket_path: str
    # attributes: d (daemon), srv, fb, backend (_NoBackend), host (after first start), fc, mt,
    #             notify_calls: list, log_ring: deque, _children: list[Popen], _env_saved: dict
```

### Implementation Tasks (ordered)

```yaml
Task 0: PREFLIGHT (no mutation)
  - RUN: grep -n "def _build_env\|def _no_subprocess\|^class Client\|def _until\|class FakeClock\|class ManualTimers\|class _PrimeHost" tests/test_native_socket.py
         grep -n "^class _BHost\|^class _NoBackend\|^def _ev\|^def _text_returned\|_CaptureBoundary" tests/test_native_lifecycle.py | head
         grep -n "def _default_control_socket_path" voice_typing/daemon.py
         ls ~/.cache/huggingface/hub/models--Systran--faster-whisper-small.en/snapshots/*/tokenizer.json
  - EXPECTED: all seams located; tokenizer.json present (else seeded tests will skip by design).

Task 1: CREATE tests/native_editor_harness.py — scaffold + lifecycle
  - Module docstring: purpose; the HONEST boundary (real owner pump; no run(); drives on_final +
    _text_returned); the API; the injection boundary (ASR/audio/desktop/typing faked; subprocess NOT
    patched); the canonical-socket rule; run command with timeouts.
  - Imports: `import tests.test_native_socket as tns` (Client, _until, FakeClock, ManualTimers — verify
    names), `import tests.test_native_lifecycle as tnl` (_BHost, _NoBackend, _ev, _text_returned),
    `import tests.test_daemon as td`, `from tests.conftest import hermetic_cfg`, `from voice_typing import
    daemon as vtd`, `_CaptureBoundary` (from where tnl gets it).
  - NativeEditorHarness.__enter__: mkdtemp short 0700 → runtime_dir; mkdir voice-typing 0700; save
    env (XDG_RUNTIME_DIR, HOME, desktop vars) → set private; cfg = hermetic_cfg(); fb = td._DaemonFakeFeedback();
    backend = _NoBackend(); d = vtd.VoiceTypingDaemon(cfg, fb, backend=backend, host_factory=lambda *a, **k:
    HarnessHost(*a, **k), mic_prober=td._ok_probe); fc, mt = FakeClock(), ManualTimers(); d._native_clock,
    d._native_timers = fc.now, mt; srv = vtd.ControlServer(d, socket_path=socket_path, accept_timeout=0.05);
    srv.start(); install the notify tripwire (monkeypatch-style attribute swap on the feedback object's
    notify method, recorded, restored in close); attach a bounded logging handler (ring). Assert
    vtd._default_control_socket_path() == socket_path.

Task 2: ADD the orchestration API
  - start_session(sid, context="") -> Client: new Client(socket_path); send editor-start; expect
    `starting` then `listening` (bounded); stash the client; return it.
  - wait_for_native_state(pred, timeout=None) -> bool: _until(lambda: pred(self._stage()), timeout).
    Provide helpers: stage() (reads the owner stage from the daemon's session record), owner_stage_name.
  - begin_utterance(uid): self.d._text_in_flight.set(); host = self.d._host; host.capture_boundary =
    _CaptureBoundary(3, 1, 1, uid); host.relay_event = _ev(uid).
  - deliver_final(uid, text): self.d.on_final(text)   # the production reader seam
  - finish_utterance(): tnl._text_returned(self.d)      # the run-loop drain tail
  - advance(seconds): fc.advance(seconds); mt.fire_due(fc.now()) (adapt to the real ManualTimers API)
  - pump_tick(): _until(lambda: <pump iteration counter or queue state changed>, 1.0) — expose the
    daemon's stage/queue snapshot; simplest: wait until the session's queue state reflects the last op.
  - stop(sid)/cancel(sid)/lost(sid): write the frame via the session client (or a fresh Client).
  - recover(sid) -> dict: NEW Client(socket_path); send {"cmd":"editor-recover","id":sid}; recv (bounded).

Task 3: ADD HarnessHost.prime_prompt (real tokenizer, warmed stub)
  - Locate tokenizer.json (glob); if missing set self.tok_available=False. Build a PromptedExecutor
    once; set ex._model = types.SimpleNamespace(hf_tokenizer=Tokenizer.from_file(path), max_length=448).
  - prime_prompt(seed, timeout): record bool(seed); if not seed → the clear-confirm result; else
    r = ex.install_initial_prompt(seed); return confirm(r.state == APPLIED) — mirror _PrimeHost's
    return shape EXACTLY (read tns._PrimeHost).

Task 4: ADD close()/__exit__ (finally teardown)
  - srv.stop(); _until(sessions drained, 5.0); join owner-pump* threads by name (bound 5 s); assert
    none remain; kill children (TERM→KILL); unlink socket; rmtree runtime_dir; restore env; detach
    log handler. Idempotent (a _closed flag).

Task 5: CREATE tests/test_native_editor_harness.py (acceptance; plain functions + one fixture)
  - pytestmark skipif nothing heavy; module docstring w/ run command.
  - test_canonical_socket_and_no_global_popen_patch; test_lifecycle_start_final_ack_stop (zero backend
    calls); test_seeded_start_over_budget_applies_via_real_tokenizer (skipif tokenizer absent; assert
    context_seeded True; no torch/ctranslate2/RealtimeSTT in sys.modules); test_seeded_short_control;
    test_loss_with_inflight_drains_to_recovery (ended target_lost recoverable true; recover(sid) ==
    drained text); test_bounded_wait_returns_false; test_recover_unknown_not_found;
    test_log_ring_has_no_transcript; test_failure_path_cleanup (raise inside the with; assert after).
  - Use a module fixture `h()` yielding the harness and asserting teardown in its finalizer.

Task 6: VALIDATE
  - timeout 300 .venv/bin/python -m pytest tests/test_native_editor_harness.py -v     (bash ≥ 400)
  - timeout 600 .venv/bin/python -m pytest tests/test_native_lifecycle.py -q
  - timeout 600 .venv/bin/python -m pytest tests/test_native_socket.py -q    (import sanity; parallel
    task may be mid-edit — if ITS new tests are red, note it; the harness's imports must still work)
  - git status --short == the two new files.
```

### Implementation Patterns & Key Details

```python
# The honest boundary (Critical #4):
def deliver_final(self, uid: int, text: str) -> None:
    self.d.on_final(text)                 # the PRODUCTION reader seam (what the host reader thread calls)
def finish_utterance(self) -> None:
    tnl._text_returned(self.d)            # _text_in_flight.clear(); _complete_drain(); _flush_native_end()

# In-flight admission (the _build_env/_emit_final idiom, as a method):
def begin_utterance(self, uid: int) -> None:
    self.d._text_in_flight.set()
    host = self.d._host
    host.capture_boundary = _CaptureBoundary(3, 1, 1, uid)
    host.relay_event = _ev(uid)

# Bounded wait (never a bare sleep):
def wait_for_native_state(self, pred, timeout=None) -> bool:
    return tns._until(lambda: pred(self.owner_stage()), timeout or self.cfg.state_timeout)

# Seeded prime — real fit, no model (Critical #7):
r = self._executor.install_initial_prompt(seed)      # APPLIED only via the real tokenizer on the stub
self.primed.append(bool(seed))                      # booleans only — never the seed text
```

### Integration Points

```yaml
PRODUCTION (driven, not edited):
  - VoiceTypingDaemon: "host_factory=HarnessHost; backend=_NoBackend; mic_prober=td._ok_probe; cfg=hermetic_cfg()"
  - ControlServer: "socket_path=<private canonical>; accept_timeout=0.05; start()/stop()"
  - native clock: "d._native_clock=FakeClock().now; d._native_timers=ManualTimers()"
  - seams driven: "d.on_final(text); tnl._text_returned(d); editor-recover over a NEW Client"
IMPORTS (stable names): "tns.Client/_until/FakeClock/ManualTimers; tnl._BHost/_NoBackend/_ev/_text_returned/
  _CaptureBoundary; td._DaemonFakeFeedback/_ok_probe; conftest.hermetic_cfg"
CONSUMERS: "P1.M3.T1.S2 (Neovim PTY) + P1.M3.T1.S3 (Pi client over node:net) — launch real editors
  against h.socket_path; P1.M3.T2.S1 wires the journeys into CI"
NO config keys, NO daemon/prompt_engine edits, NO edits to existing test files.
```

## Validation Loop

### Level 1: Syntax + import purity
```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python -m py_compile tests/native_editor_harness.py tests/test_native_editor_harness.py && echo OK
.venv/bin/python -c "import tests.native_editor_harness as h; print(sorted(n for n in dir(h.NativeEditorHarness) if not n.startswith('_')))"
# Expected: the API names present (start_session, wait_for_native_state, begin_utterance, deliver_final, finish_utterance, recover, close, …)
grep -nE 'subprocess\.(run|Popen)\s*=' tests/native_editor_harness.py     # expect: NO global patch
```

### Level 2: The acceptance suite (THE gate)
```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_native_editor_harness.py -v      # bash-tool timeout ≥ 400
# Expected: all pass (seeded tests skip only if tokenizer.json is absent).
timeout 600 .venv/bin/python -m pytest tests/test_native_lifecycle.py -q
# Expected: green (its fakes are imported, not modified).
```

### Level 3: Cross-check the pattern source still imports (read-only)
```bash
cd /home/dustin/projects/voice-typing
timeout 600 .venv/bin/python -m pytest tests/test_native_socket.py -q
# Expected: green, or red ONLY in the parallel task's brand-new start-context tests (its mid-edit
# state) — the harness's imports (Client/_until/FakeClock/ManualTimers) must resolve regardless.
```

### Level 4: Scope + hermeticity guard
```bash
cd /home/dustin/projects/voice-typing
git status --short      # exactly: ?? tests/native_editor_harness.py  ?? tests/test_native_editor_harness.py
grep -nE 'time\.sleep\(' tests/native_editor_harness.py     # only inside the _until-based poll helper, if at all
grep -nE 'systemctl|e2e_virtual_mic|test_idle_and_gpu|nvidia-smi' tests/native_editor_harness.py   # expect: none
ls /tmp | grep -E '^vt-' || echo "no leftover scratch"      # after the run: no leftover runtime dirs
```

## Final Validation Checklist

### Technical Validation
- [ ] py_compile OK; the API names present; no global subprocess patch; no bare sleeps.
- [ ] `tests/test_native_editor_harness.py` green (seeded skip only without tokenizer.json).
- [ ] `test_native_lifecycle.py` green; `test_native_socket.py` imports resolve.

### Feature Validation
- [ ] Canonical socket under a private short 0700 XDG_RUNTIME_DIR; resolver agrees.
- [ ] start → listening → final → ACK → stop → ended(stopped); zero backend calls.
- [ ] Over-budget seed APPLIES via the real tokenizer; no torch/ctranslate2/RealtimeSTT in sys.modules.
- [ ] Loss-with-in-flight → ended(target_lost, recoverable) + recover(sid) returns the text over a new connection.
- [ ] Bounded waits return False in time; unknown recover → not_found.
- [ ] Failure-path cleanup proven (no socket/threads/children/scratch after an exception).

### Code Quality Validation
- [ ] Reuses tns/tnl/td/conftest seams by import; no duplicated fakes; no edits to existing files.
- [ ] Honest boundary documented (real pump; driven reader/tail seams).
- [ ] Scoped tripwires (backend object + notify), env restored on exit.

### Documentation & Deployment
- [ ] Module docstring documents the API + injection boundary + run command.
- [ ] No README/ACCEPTANCE edits (test-private fixture).

## Anti-Patterns to Avoid

- ❌ Don't import/call `_build_env` or `_no_subprocess` (noncanonical path; global Popen patch) (Critical #1).
- ❌ Don't use a noncanonical socket path or an invented client override (Critical #2).
- ❌ Don't patch `subprocess` module-wide — S2/S3 must be able to launch real editors (Critical #3).
- ❌ Don't run the daemon's `run()` loop or a fake socket peer; do deliver the drain final BEFORE `finish_utterance()` (Critical #4).
- ❌ Don't leave the native clock on wall time — fake it or the ACK/settle deadlines hang/flake (Critical #5).
- ❌ Don't add unbounded waits or bare sleeps (Critical #6).
- ❌ Don't claim a model load for the seeded prime — real tokenizer on a warmed stub only; skip (don't error) if absent (Critical #7).
- ❌ Don't leak env changes past the context or touch the user's desktop/session (Critical #8).
- ❌ Don't make teardown best-effort-only — the failure-path test is part of the deliverable (Critical #9).
- ❌ Don't log dictated text anywhere in the harness (Gotcha #10).
- ❌ Don't edit test_native_socket.py/test_daemon.py/daemon.py/prompt_engine.py (parallel task / out of scope).

---

**Confidence Score: 9/10** — the design brief is explicit, every reusable seam is located with its signature, the reasons `_build_env` is not drop-in are verified at the source, the warmed-stub + real-tokenizer recipe has an in-repo precedent, and the acceptance matrix covers lifecycle, the genuine over-budget path, the loss-drain seam, bounded waits, privacy, and failure cleanup. The −1 reserves the two integration unknowns (the exact `ManualTimers.fire` API and the `_PrimeHost` return shape to mirror), both resolvable by reading the two cited files at implementation time.

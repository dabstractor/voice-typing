# Research — P1.M3.T1.S1 bounded private production-control test fixture (tests/native_editor_harness.py)

Ground truth verified 2026-12-12 from architecture/hermetic_ci.md (the design brief), tests/
test_native_socket.py::_build_env/_no_subprocess/Client/_until, tests/test_native_lifecycle.py::
_BHost/_NoBackend/_ev/_text_returned, tests/conftest.py::hermetic_cfg, voice_typing/prompt_engine.py
(PromptedExecutor.install_initial_prompt + the real-tokenizer stub precedent), the owner pump
(daemon.py), and the parallel PRP.

---

## 1. Why `_build_env` is "a pattern, not a drop-in" (verified)

`tests/test_native_socket.py::_build_env` (:186):
- calls `_no_subprocess(monkeypatch)` which replaces `subprocess.run` AND `subprocess.Popen` with an
  AssertionError raiser — module-wide. Correct for ITS socket tests (no editors), fatal for a harness
  that must LAUNCH real editors (Neovim on a PTY, a Node driver) intentionally. The harness must
  scope desktop tripwires to the daemon's TYPING/DESKTOP effects (the backend object + hyprctl/notify
  seams), never the global Popen.
- uses a noncanonical `tmp_path/"ctl.sock"`. The real clients resolve the CANONICAL
  `$XDG_RUNTIME_DIR/voice-typing/control.sock` (hermetic_ci: "test through the canonical … so both
  production clients need no invented socket override"). The harness must create a private short
  0700 XDG_RUNTIME_DIR (sun_path 108 bytes — keep it SHORT) and let the production resolver find the
  socket there.
- exposes a bare SimpleNamespace with no bounded waits, no utterance controls, no recovery read, and
  its teardown lives in a pytest fixture — the harness needs an object with an explicit API + `finally`
  cleanup usable from pytest AND from standalone journeys.
- ALSO: the parallel P1.M2.T2.S1 EDITS test_native_socket.py (adds start-context tests). → the
  harness must IMPORT its seams (Client, _until) without editing that file; prefer importing the
  fakes from test_native_lifecycle.py (_BHost/_NoBackend/_ev) + conftest (hermetic_cfg).

## 2. What to REUSE (import) vs BUILD

REUSE (import; do not duplicate):
- `tests.test_native_lifecycle`: `_BHost` (fake recorder host w/ generation=3, arm_seq bump on
  set_microphone(True), `relay_event`, `capture_boundary`), `_NoBackend` (typing tripwire: any
  type_text/press_backspace call raises), `_ev(uid, gen=1, host_gen=3, arm=1, cls=FinalClass.ACCEPTED)`
  (a relay event for uid), `_text_returned(d)` (the run-loop drain tail: `_text_in_flight.clear();
  _complete_drain(); _flush_native_end()`), `_CaptureBoundary` (production class — import from
  voice_typing.daemon or wherever the test imports it).
- `tests.test_native_socket`: `Client` (real control client: send/recv/expect with timeouts),
  `_until(fn, timeout, step)` (bounded wall-clock poll), `_owner_listening` pattern (read its body,
  reimplement in the harness as `start_session()` — it's 10 lines; do NOT call it because it binds
  to the env namespace).
- `tests.conftest`: `hermetic_cfg(cfg)` (duck_mode='off', private state_file).
- `tests.test_daemon`: `_DaemonFakeFeedback`, `_ok_probe`.
- Production: `VoiceTypingDaemon(host_factory=…, backend=…, mic_prober=…)`, `ControlServer(
  d, socket_path=<canonical private>, accept_timeout=0.05)`, `FakeClock`/`ManualTimers` →
  `d._native_clock/_native_timers` (so ACK/settle deadlines are DRIVEN, not wall-clock — bounded).
- `voice_typing.prompt_engine.PromptedExecutor` + the real tokenizer stub (tests/test_prompt_engine
  ~:502 `ex._model = _WarmModel()`; BUG-001 repro: `types.SimpleNamespace(hf_tokenizer=<tokenizers.
  Tokenizer from the cached tokenizer.json>, max_length=448)`). Post P1.M1.T1.S1 `_token_ids`
  normalizes `Encoding.ids` → the stub genuinely exercises the over-budget fit path with NO CUDA/model
  load (only the `tokenizers` package + the cached tokenizer.json file).

BUILD (new, in tests/native_editor_harness.py):
- `NativeEditorHarness` (context manager): private XDG_RUNTIME_DIR (0700, short — under
  tempfile.mkdtemp with a short prefix, or `tmp_path` with a short name; isolates HOME too), the
  production daemon + ControlServer on the CANONICAL socket inside that dir, a `_BHost`-derived
  `HarnessHost` (adds a `prime_prompt` that runs the REAL `install_initial_prompt` on the warmed stub
  when seeded, else returns the confirming result), scoped desktop tripwires (NoBackend + a notify/
  hyprctl tripwire), `FakeClock`/`ManualTimers` for the native clock.
- API: `runtime_dir`, `socket_path`, `start_session(sid, context="") -> Client` (editor-start →
  `starting` → `listening`), `wait_for_native_state(pred_or_name, timeout)`, `begin_utterance(uid)`
  (sets `_text_in_flight`, host.capture_boundary, host.relay_event), `deliver_final(uid, text)`
  (production `on_final` relay), `finish_utterance()` (the `_text_returned` tail), `recover(sid)`
  (real `editor-recover` over a NEW control client), `advance(seconds)` (ManualTimers/FakeClock),
  `pump_tick()` (wait through one owner-pump iteration — poll the daemon's stage/queue state with
  `_until`), `stop()/cancel()/lost(sid)` (write the frame via the session Client), `close()` in
  `finally`: stop the server, join/reap the owner-pump thread (assert none named owner-pump* remain),
  remove the socket + runtime dir, assert no children.
- Scoped tripwire: patch ONLY `hyprctl`/notify functions (feedback `_notify` path) and keep `_NoBackend`
  as the typing backend; do NOT touch subprocess globally. If a journey must assert "no generic
  injection", assert `harness.backend.calls == []` + the notify recorder is empty.

## 3. The test boundary (name it honestly — hermetic_ci)

No foreground daemon `run()` loop; the REAL owner pump (daemon.py ~536-630, the `owner-pump` thread)
runs for real; the harness drives the production `on_final` relay + the `_complete_drain` run-loop
tail explicitly. Module docstring states this. "Use readiness/events before final injection, not
arbitrary sleeps; wait through a pump tick before releasing the loss final."

## 4. The fixture's own acceptance = a lifecycle + teardown smoke (not test-writing-only)

`tests/test_native_editor_harness.py` (the fixture's acceptance suite):
1. lifecycle: canonical socket exists under runtime_dir; start_session → starting → listening; one
   valid final (begin/deliver/finish) → `final` frame seq 1 on the owner stream → ACK via the
   session client (`applied`) → stop → finishing → ended(stopped); `env.be.calls == []` (tripwire).
2. seeded start (over-budget): a seed of ~400 words through the HarnessHost.prime_prompt →
   `listening` with `context_seeded: true` (APPLIED via the real tokenizer stub, tokens ≤ 223) — the
   genuine BUG-001 regression path; and a SHORT seed control.
3. loss drain seam: in-flight utterance → `lost` → finishing; deliver the final during the drain →
   `ended(target_lost, recoverable:true)` (P1.M1.T2.S2 landed) → `recover(sid)` returns the drained
   text over a NEW connection.
4. bounded waits: `wait_for_native_state` with an impossible predicate returns False within its
   timeout (no hang); `recover` on an unknown id → `not_found` shape.
5. teardown/failure cleanup: a test that raises mid-session → after the context exits: socket file
   gone, no `owner-pump*` threads, no leaked children, runtime_dir removed; and an explicit
   `close()` idempotence check.
6. privacy: no transcript in logs — the harness's bounded log capture (a list capped at N lines)
   never contains the dictated text (counts only), mirroring the daemon's privacy rule.

## 5. Constraints (AGENTS.md + hermetic_ci)

- FULL PATHS (.venv/bin/python); inner `timeout 300` on pytest + bash-tool timeout ≥ 400; bounded
  per-op reads (Client timeouts); no `sleep`-based waiting (use `_until` + pump state).
- Isolate HOME + strip desktop env (WAYLAND_DISPLAY/DISPLAY/HYPRLAND_INSTANCE_SIGNATURE) for the
  daemon process only — do not mutate the user's session; the ControlServer listens on the private
  canonical path.
- Scratch: short private 0700 dir; logs bounded (cap lines); remove in finally.
- No model import/download/CUDA/mic; no live socket; no systemd; no hardware E2E scripts.
- mypy N/A; ruff optional (/home/dustin/.local/bin/ruff).

## 6. Consumers + scope

Consumers: P1.M3.T1.S2 (Neovim PTY journey) and P1.M3.T1.S3 (real Pi client + node:net journey) —
they need: `runtime_dir`/`socket_path`, `wait_for_native_state`, `begin_utterance`, `deliver_final`,
`finish_utterance`, `recover`, plus `start_session`, `advance`, `close`, and the ability to LAUNCH a
child (so NO global Popen patch). Files: tests/native_editor_harness.py (NEW) + tests/
test_native_editor_harness.py (NEW). Do NOT edit test_native_socket.py (parallel P1.M2.T2.S1 owns it
right now), test_native_lifecycle.py, conftest.py, daemon.py, or prompt_engine.py.

# Validation Report — voice-typing

**Validator run:** 2026-11-29 17:28–17:40 (authoritative run of `./validate.sh`, all phases, `VT_VALIDATE_HEAVY=1`)
**Repo:** `/home/dustin/projects/voice-typing` @ `232309f` (branch `main`, clean except this validator's 3 untracked files)
**Verdict:** `validate.sh` exit **1** — `PASS=85  WARN=2  FAIL=1  SKIP=4`. The one FAIL is an **intermittent product race** reproduced in isolation (3 of 16 runs), not a validator artifact.

| Severity | Count |
| --- | --- |
| Critical | 0 |
| Major | 2 |
| Minor | 6 |
| **Total issues** | **8** |

No source, config, plan or PRD file was modified. The user's live systemd daemon (`voice-typing.service`, pid 1835314, uptime ≈ 20 h) was never armed, stopped or reconfigured — the only contact was a bounded read-only `voicectl status`.

---

## 1. What was validated and how

`./validate.sh` (executable; `bash validate.sh`) runs only tooling the repo actually owns as hard gates, and reports everything else as advisory `WARN`:

| Phase | Gate / check | Result |
| --- | --- | --- |
| 0 preflight | `.venv` Python 3.12.10; **Node v24.22.0 and Neovim v0.12.6 — exact CI pins**; `uv lock --check --offline` (lockfile in sync); `ast.parse` over every `.py` (no files written) | PASS |
| 1 lint | ruff critical rules (`E9,F63,F7,F82,F811`) on `voice_typing/` → clean; ruff default rules → advisory (247); ShellCheck `-S error` over 20 shell scripts → clean; `bash -n` → clean | PASS (+2 advisory WARN) |
| 2 type check | `integrations/pi`: `npm run typecheck` (`tsc --noEmit`) → clean. No Python type checker is configured in the repo | PASS / SKIP |
| 3 style | No formatter/linter config exists (no black / ruff-format / prettier / eslint / .editorconfig) | SKIP (not configured) |
| 4 unit | **45 hermetic pytest files, one file per call under GNU `timeout`** (README: never bare `pytest`) + the three hermetic CI legs with their opt-in env flags | 45/45 PASS; CI leg Neovim PTY PASS; CI leg Pi net client **FAIL (flaky — Issue 1)** |
| 5 adapters | Pi `npm test` (291 tests: **288 pass, 0 fail, 3 env-gated skips**), hermetic install/uninstall smoke, Neovim `tests/run.sh` levels 1–3 (`ALL GREEN`) | PASS |
| 6 journeys | Safe README journeys — see §3 | PASS (10/10) |
| 7 heavy | `VT_VALIDATE_HEAVY=1`: real-CUDA T1 pipeline; **private daemon lifecycle on the real GPU + real mic**; **real Pi 1.7.0 and Pi-Bolt 1.4.0 in isolated PTYs** (PRD T10c) | PASS (T1 9/9, lifecycle 9/9, editor journeys 5/5) |
| 7 desktop | `VT_VALIDATE_DESKTOP=1` scripts (rebind the default audio source / pause real players / need the unit stopped) — refused while the unit is active | SKIP (by design) |

Totals executed: **1,587 Python tests passed** (45 hermetic files + the real-CUDA T1 suite + the Neovim CI leg; the 48th pytest invocation — the Pi net-client leg — is the intermittent failure in Issue 1) + 291 Node tests + the Lua suites; every command ran under two timeouts (inner GNU `timeout`, outer harness timeout); all logs were size-capped in a RAM-tmpfs scratch tree that was removed on exit (verified: 0 leftover processes, 0 leftover scratch).

## 2. Evidence highlights (real-stack, not mocked)

- **T1 offline pipeline (real CUDA `small.en`, real-time paced WAVs):** 9 passed in 69.5 s.
- **T8 streaming (real model via `feed_audio`):** 9 passed in 127.6 s.
- **Private daemon lifecycle (PRD T6 / acceptance #6, #9), null typing backend, private socket + state, real GPU + real default mic:**
  boot `phase=unloaded` with no VRAM → first arm **1,985 ms** lazy-load, CUDA resident → `stop` **73 ms** → `phase=idle`, models still resident → idle-unload (8 s config) → `phase=unloaded`, VRAM reclaimed → re-arm reloads **1,994 ms** in block mode → `cancel` no-op keeps mic hot → `toggle-block` off → `session` exit 1 → `quit` **662 ms**, no leftover process, socket unlinked.
- **Production evidence (read-only journal of the live daemon, last 6 h):** idle-unload fires in long-running use (`idle-unload: 1800.0s disarmed` at 14:27 and 15:35; each followed by a reload) — but also recurring key-listener tracebacks (Issues 2/3).
- **Real editors (PRD T10c):** shipped extension inside upstream Pi `1.7.0` and stock Pi-Bolt `1.4.0 (linux-x64, JIT off)` — wrapper smoke (mount, lifecycle, `[start]` click → exactly one native connection, draft byte-identical) and the 8-scenario T10c matrix (finals + one-Undo-per-final, Stop vs Cancel, edit-and-return loss, remapped external-editor revoke-before-launch, no-daemon no-fallback) — PASS on both binaries; Node T10c matrix 1/1.
- **Config loader:** 14/14 sub-checks (retired `bulk-text` → migration `ValueError`; unknown key/table and wrong types → `TypeError`; ranges/enums → `ValueError`; legacy `backend="tmux"` → `"ydotool"`).
- **CLI contract:** all 10 commands exit 2 with "daemon not running" when no daemon; 7 usage-error forms exit 64; installed systemd unit is byte-identical to `systemd/voice-typing.service` after `__REPO__` substitution.
- **Spec constants (PRD §4.8.1 B, §4.2quinquies, Rev 3d):** 32 KiB frame, 4 KiB context, 4 KiB/final, 8 unsettled finals, 5 s ACK, 2 s ping / 6 s lease / 30 s start cap / 2 s write cap, 2 × 1 MiB recovery, 10 s `VOICECTL_TIMEOUT`, 12 ms/char + 25 ms spawn floor under a lock, `KillMode=mixed` / `TimeoutStopSec=15` / `graphical-session.target` — all match.

## 3. User journeys exercised (README workflows)

| README workflow | How it was exercised | Result |
| --- | --- | --- |
| "If the daemon is not running: clear message + exit 2" | every `voicectl` command against a private empty `$XDG_RUNTIME_DIR`, plus `XDG_RUNTIME_DIR` unset | PASS (10/10 exit 2) |
| Usage errors (BSD `EX_USAGE`) | no args, bogus command, `--copy` with `status`/`toggle`/`recover`, `--context-stdin` with `status`/no command | PASS (7/7 exit 64) |
| Configuration → "fails fast at startup instead of crash-looping" | 14 loader probes on `config.toml` mutations | PASS 14/14 |
| First run: `systemctl start` → `voicectl toggle` → `status` → `toggle` → `quit` | private daemon on the real GPU/mic (types nothing) | PASS 9/9 steps |
| Model lifecycle & VRAM (T6 a–d) | `nvidia-smi` scoped to the daemon's process tree at each step | PASS |
| `toggle-block` / `start-block` (final-only mode) | `output: block` in status after reload | PASS |
| `cancel` with nothing in flight / `session` with no dictation | exit 0 mic hot / exit 1 | PASS |
| Editor dictation in Pi and Neovim (README §"Editor dictation") | real binaries in isolated PTYs vs the production `ControlServer` / scripted v1 daemon | PASS |
| Troubleshooting: "control socket stops responding" | documented `systemctl --user stop` — not executed (would stop the live unit) | not run (intentional) |

## 4. Bug tracker (itemized)

### Issue 1 — **Major** (race; low probability, high impact; flakes a required CI gate). Native **Cancel** clears the native fence *before* clearing the listening gate, so a late final is typed through the **global keyboard path**
- **Where:** `voice_typing/daemon.py` — `native_cancel()` (≈ line 4170): `rec = self._end_native_locked("cancelled", "cancel")` → `_native_close_capture_locked()` sets `self._native_fence = None` and publishes `ended` (+ a synchronous journal write) **before** `if self._listening.is_set(): self._disarm()` clears `_listening`. `on_final()` (≈ line 1935) reads both flags lock-free on the recorder thread: gate on `_listening`, then `if self._native_fence is not None` → native route, **else generic output**.
- **Effect:** a final that lands in that window passes the `_listening` gate with no fence and is committed by the generic streaming path — in production that is **keystrokes injected into the focused window for an utterance the user just cancelled**. Violates PRD §4.8.1 B ("Cancel … no new recognition accepted or inserted after cancellation") and acceptance #14 ("no writes to any other target"). The Stop and loss paths are safe (they clear `_listening` first via `_disarm()`'s tail); every other native end cause that funnels through `_end_native_locked` should be audited for the same ordering.
- **Evidence:** required CI leg `VT_PI_NET=1 pytest tests/test_native_editor_journeys.py -k pi_net_client` failed in the authoritative run and in **2 of 12** isolated reruns (3/16 overall; passes otherwise) at `tests/test_native_editor_journeys.py:804` — `AssertionError: [('type_text', 13)] == []` (the journey's tripwire backend). Captured daemon log of a failing run: `native: ended owner token=2 from=listening reason=cancelled cause=cancel` → `WARNING voice_typing.streaming: streaming type_text('scratch that ') failed (tripwire: generic type_text reached the harness backend)` → `voice-typing latency: … text='scratch that'` (the step-4 "late final MUST drop").
- **Reproduce:** `for i in $(seq 1 12); do VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q --tb=long -p no:cacheprovider -k pi_net_client; done` (outer bash timeout ≥ 400 s).
- **Fix direction (not applied):** clear `_listening` (or set a "native ended → drop finals" latch checked by `on_final`) *before* `_end_native_locked` in `native_cancel`, and make `on_final` refuse generic output whenever a native session is ending/ended for the current arm generation.

### Issue 2 — **Major** (conditional on keyboard re-enumeration, which happens on this machine ~every 30 min). Key-press protection (HALT) and Backspace-cancel are **lost for up to 10 s** after a keyboard device dies
- **Where:** `voice_typing/key_listener.py` — the supervisor loop `while not self._stop_event.wait(10.0): self._refresh_devices()` re-enumerates on a hard-coded 10 s period; the reader thread's death (`OSError: [Errno 19] No such device`) only logs and does not trigger an immediate refresh. The comment at line 325 names a `_RESUPERVISE_S` constant that does not exist.
- **Effect:** PRD Rev 3 makes "any real user keypress while armed DISARMS dictation" the guard against typing over the user's cursor. During the gap after a re-enumeration neither HALT nor Backspace-cancel works while armed — the exact failure class Rev 3 was introduced to prevent. (The PRD's literal requirement "MUST survive device death (WARN + periodic re-enumeration)" is met.)
- **Evidence (live daemon journal, last 6 h, read-only):** 5 incidents (15:16, 15:45, 16:24, 16:55, 16:56) in which both halves of the user's split keyboard (`/dev/input/event7` and `event11`, "dabstractor Dactyl-Manuform (5x7-1)") vanished together; recovery always followed (`reader … died — reopening` → `supervisor now watching`), with a measured protection gap of **11.2 s** at 16:55:10.685 → 16:55:21.894.
- **Fix direction (not applied):** refresh immediately when a reader thread exits (event-driven), keep the 10 s poll only for new devices; name the constant.

### Issue 3 — Minor. Expected, recoverable device loss is logged with a full stack trace
- `key_listener.py:425` — `logger.warning("… keypress protection LOST …", exc_info=True)` prints the whole `evdev` traceback per device per incident: 10 tracebacks in ~100 min on this machine. `ENODEV` is the documented recovery path and deserves a one-line WARN; the noise hides real errors.

### Issue 4 — Minor. Injector subprocess is unbounded and runs on the recorder reader thread under the global spawn lock
- `voice_typing/typing_backends.py:68` — `_paced_run` → `subprocess.run(cmd, check=True)` with **no `timeout=`**; `StreamingOutput._safe_type` handles *exceptions* but a hung `wtype`/`ydotool` (e.g. compositor not flushing) blocks the reader thread forever while holding `_SPAWN_LOCK`, stalling all typing and `cancel` (`voicectl cancel` would only return at `VOICECTL_TIMEOUT`=10 s as "daemon wedged"). `ydotoold_client._send` → `sendall` on the connected `SOCK_DGRAM` is likewise unbounded. Suggest a bounded timeout with the existing freeze/fallback handling.

### Issue 5 — Minor. Inconsistent exception type for config value-set violations
- `voice_typing/config.py`: `cancel.keypress_action` (l. 362) and `audio.duck_mode` (l. 391) raise **`TypeError`** for an invalid *value*, while `asr.device` (l. 217), `output.backend` (l. 276), `output.stream_chunks` (l. 301) raise **`ValueError`** ("the TYPE is correct, the VALUE is not" per the code's own comment). README states value violations raise `ValueError`. Anything branching on the exception class misclassifies those two fields.

### Issue 6 — Minor. Documentation drift (README.md, install.sh)
- README "Upgrading from Rev 1": "eight commands in total" — `ctl._COMMANDS` has **12** (`toggle`, `start`, `toggle-block`, `toggle-stream`, `start-block`, `start-stream`, `stop`, `status`, `quit`, `cancel`, `session`, `recover`).
- README tuning table omits `asr.post_speech_silence_duration` (documented only in prose as unconsumed) and `feedback.state_file` (prose only) — PRD §7.7 asks for the config table.
- `install.sh` (socket wait loop) still says the control socket "binds AFTER recorder construction in main()" — no recorder is built at boot since lazy load (§4.2bis).

### Issue 7 — Minor. AGENTS.md test-suite guidance is inaccurate for two suites
- The hang-vector table lists `tests/test_cuda_check.py` among "CUDA suites … load real CUDA models … minutes"; its own header declares it hermetic (monkeypatched probes) and it ran in ~1 s. Conversely `tests/test_streaming.py` (PRD T8) constructs a **real `AudioToTextRecorder`** with real-time paced audio (129 s, VRAM) but is not listed; under AGENTS.md's generic `timeout 300` habit that leaves thin margin on a cold GPU. "291 passed" for `test_daemon.py` is now 292.

### Issue 8 — Minor (process). Plan tracking lags the code; concurrent writers in one checkout
- `plan/009_ef3b49b0fc0d/tasks.json` marks `P1.M2.T2.S4` (Neovim actions), `P1.M2.T3.S3/S4`, `P1.M2.T4.S1` as not complete and contains no `P1.M3.*` items, while the repo has ten `P1.M3.*` commits and the Neovim `setup()` / `:VoiceTyping` / `<Plug>` / statusline surface is shipped and tested (`run.sh` levels 2e/2f). During validation, two implementation sessions (`prd-impl-P1.M2.T2.S4`, one `pi` and one `pi-bolt`) were active in this same working tree, contrary to the AGENTS.md "one writer per checkout" rule (the intermittent failure in Issue 1 reproduces in isolation, so it is not caused by that load).

## 5. Advisory observations (not counted as issues)

- **No Python lint/type/format gates exist — by declared decision** (README: "there is no ruff/mypy gate — pytest is the gate"). ruff's default rules report 247 findings, none a defect: `E702`=186 and `E701`=20 (multi-statement lines), `E402`=13 (documented lazy imports in `editor_protocol.py`, `typing_backends.py`), `F841`=18 and `F401`=7 (all in tests), `E401`=3. Critical rules are clean.
- **ShellCheck** error-level is clean for all 20 shell scripts; warning-level notes: `integrations/pi/test/install_smoke.sh:53` (unused `BEFORE`), `integrations/neovim/tests/run.sh:14` (`cd` without `|| exit`), `tests/d1_duck_evidence.sh:210,236` (unescaped `&` in text).
- `tests/test_streaming.py` is a real-model suite inside the "hermetic" set (~2 min); fine as a gate, worth labelling.

## 6. Not verified by this run (honest boundary)

- **T3** `tests/e2e_virtual_mic.sh` — rebinds the system-wide default audio source; **T4/T6** `tests/test_idle_and_gpu.sh` (5–8 min, needs the unit stopped); **D1** `tests/d1_duck_evidence.sh` (pauses *real* MPRIS players). All three are wired into `validate.sh` behind `VT_VALIDATE_DESKTOP=1` and refused while the unit is active. Idle-unload was instead evidenced on a private daemon (8 s config) and in the live daemon's journal.
- **T5 real-hardware smoke** (speak → keystrokes typed into a focused window): cannot be automated safely; every journey here used a null/tripwire typing backend. Speech→text is covered by T1/T8 with real models (no keystrokes); Backspace-cancel with a physical key was not exercised.
- **T10d** opt-in real-service editor smoke (PRD: "record result, or mark hardware-dependent checks pending user run").
- CPU-only mode (this host has an RTX 3080 Ti); real `wtype`/`ydotool` injection; media ducking against real players.

## 7. Verdict

The codebase is in strong shape: 1,587 Python tests, 291 Node tests and the Lua suites pass, every protocol constant matches the PRD, the real GPU/mic lifecycle meets its latency and VRAM budgets, and the shipped editor integrations pass their full real-binary scenario matrices. Two Major items need attention before this can be called production-clean: the **Cancel race that can type a cancelled utterance system-wide** (Issue 1 — also the cause of the flaky required CI leg that turned this run red), and the **10 s key-press-protection gap after keyboard re-enumeration** (Issue 2), both evidenced on this machine.

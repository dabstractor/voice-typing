# Research — bounded T10a/b + generic regression gate (plan 009, P1.M2.T3.S1)

Verified at HEAD `8ab3fb3` ("P1.M2.T2.S3: verified native Neovim splice with undo boundary").
Authoritative strategy: `plan/009_ef3b49b0fc0d/architecture/verification.md` (17 lines; read whole).

## §1 Inputs consumed (landed, Complete) — what their checks cover

| Upstream | Produced | Where its checks live |
|---|---|---|
| P1.M1.T1.S4 generic migration | installer/CLI generic usage; retired `bulk-text` rejected before arm/injection; plain start/stop/stream/block keep keyboard behavior | `tests/test_config.py`, `test_config_repo_default.py`, `test_typing_backends.py`, `test_control_socket.py`, `test_voicectl.py`, `test_voicectl_session.py`, `test_streaming*`, daemon arm/dispatch tests; `test_systemd_unit.py` WITHOUT starting the unit |
| P1.M1.T2.S5 context-only CLI | bounded focus-based context starts; no fallback to focus start on old daemon/timeouts; 4 KiB/32 KiB + invalid UTF-8/JSON bounds | `tests/test_prompt_engine.py`, `test_recorder_host.py` (ONLY fake-fixture cases — other cases load real ASR), `tests/test_daemon.py` host injection/`_PromptRecordingHost`, `test_control_socket.py`, CLI doubles |
| P1.M1.T4.S7 native v1 on control socket | production `ControlServer` owner pump, one sequenced offer + verified ACK, finals routed before generic output | `tests/test_native_socket.py`, `test_native_lifecycle.py`, `test_native_final_route.py`, `test_editor_*` |
| P1.M1.T5.S2 recovery print + stderr warnings | owner-only capped recovery reply, transcript-free hints | `tests/test_native_recover*.py`, `test_voicectl.py` |

## §2 The three hermetic suite groups (verified collect counts @ HEAD)

```
T10A (7 files, 311 tests): tests/test_prompt_engine.py tests/test_editor_protocol.py
     tests/test_editor_protocol_vectors.py tests/test_native_socket.py tests/test_control_socket.py
     tests/test_voicectl.py tests/test_voicectl_session.py
T10B (8 files, 167 tests): tests/test_native_lifecycle.py tests/test_native_recovery.py
     tests/test_native_recover.py tests/test_native_teardown.py tests/test_native_final_route.py
     tests/test_editor_session.py tests/test_editor_offer_queue.py tests/test_editor_pump.py
GEN  (4 files, 127 tests): tests/test_config.py tests/test_config_repo_default.py
     tests/test_typing_backends.py tests/test_systemd_unit.py
```
Counts are a sanity floor (passers grow) — identity evidence is the FAILED-NAME SET, never counts.
Existing tripwire precedent (monkeypatched `subprocess.run` / forbidden-call guards):
`tests/test_native_final_route.py`, `test_native_recover.py`, `test_native_socket.py`,
`test_native_teardown.py`, `test_editor_pump.py` — reuse these guards; do not invent new ones.

## §3 Daemon CPU baseline set-diff (the operative G1 rule)

- Command (AGENTS.md two timeouts): `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no`,
  bash-tool timeout ≥ 560. Capture the exact `FAILED` names (`-rf` or `--tb=no -q` summary).
- Compare against the **named 20-case inventory** in `tests/G1_BASELINE.md` → "## G1 CPU addendum"
  (@274) → "### The named 20-case inventory" (@291) → "### Future set-diff rule (operative)" (@342).
- Rule (verbatim intent): **a NEW name = a new failure — investigate before trusting the change
  (blocks release); a GONE name = a fix — update the addendum with a dated row.** A removed
  lab-only case or a newly-skipped case is recorded SEPARATELY and never counted as a fix.
  Pass counts are never identity evidence.
- The G1 addendum is updated ONLY for demonstrated fixes (dated) — never rewritten wholesale.

## §4 Boundaries (what this task must NOT do)

- No live service/daemon (never foreground `voice-typing-daemon`/`launch_daemon.sh`; do not
  `systemctl start`), no `voicectl` against the real socket, no CUDA/model load (skip
  `test_feed_audio.py`, `test_streaming.py`, real-ASR `test_recorder_host.py` cases), no mic,
  no evdev, no clipboard (`wl-copy`), no media tools, no systemd unit start, no DISPLAY.
- T10c (real editors in PTYs) = P1.M2.T3.S2/S3; T10d checklist = S4; README = P1.M2.T4.S1.
- Parallel P1.M2.T2.S5 edits `integrations/neovim/` only — do not touch `integrations/`.
- Scratch: `/tmp` is RAM tmpfs — every captured log bounded (`| tail -n`, `head -c`), deleted after.
- Deterministic barriers (Events / injected monotonic clock / fake host+feedback+backend), no sleeps.
- Do not edit tests/source to force green; do not reclassify G1 reds; do not touch PRD.md/tasks.json.

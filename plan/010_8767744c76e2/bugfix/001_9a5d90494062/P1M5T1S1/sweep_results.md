# P1.M5.T1.S1 — final verification sweep (run-and-report) — GREEN

HEAD: c431020 (P1.M4.T3.S3 merged) · 2026-12-16 · Fixes applied: none

```
HERMETIC SWEEP — attempt 2 exit 0 — "2062 passed, 3 skipped, 17 warnings in 141.29s (0:02:21)"   (HEAD c431020)
PI npm test    — exit 0 — tests 315 · pass 312 · fail 0 · skipped 3
PI tsc --noEmit— exit 0 — clean
NEOVIM run.sh  — exit 0 — setup 100 · partial 32 · hotkey 52 · PIPE OK (21 checks) · run.sh: ALL GREEN
FAILED/ERROR ids: none (attempt 2; attempt-1 flake below, supervisor-authorized re-run)
Fixes applied: none · Scope: nothing outside plan/ changed (empty delta) · Scratch removed: yes
```

## Attempt 1 (red — single pre-existing flake; recorded verbatim per Supervisor Amendments)

```
1 failed, 2061 passed, 3 skipped, 1 warning in 144.43s (0:02:24)
FAILED tests/test_native_socket.py::test_queue_fault_then_lost_still_terminates_fast
tests/test_native_socket.py:1218: AssertionError: {'event': 'final', 'id': '0f8e7c2a-1b3d-4e5f-8a9b-0c1d2e3f4a5b', 'seq': 1, 'text': 'final number 0'}
```

Expected last event `ended/delivery_failed/recoverable=True`; a queued `final` event won the
drain race while the daemon log shows `ended … cause=queue-revoked` was correctly emitted.
One-shot isolation re-run (contract-permitted): **1 passed in 0.10s**. Supervisor ruling:
load-sensitive race in a PRE-EXISTING test no round-001 commit touched (git log --name-only
over 75365aa..c431020) — a flake, not a changeset regression; full-sweep re-run authorized once.

## Attempt 2 (authorized re-run, identical command/timeouts)

`2062 passed, 3 skipped, 17 warnings in 141.29s (0:02:21)` — exit 0, no FAILED/ERROR.
(2062 = attempt-1's 2061 + the flaky id, now passing; same suite, all green.)

## Context

- Baseline (research §1, HEAD 627ce74 pre-S3): 2052 passed / 3 skipped / 0 failed. This run
  2062 passed (+9 = S3's tests/test_streaming_sanitize.py) / 3 skipped / 0 failed.
- Adapter baselines met exactly: pi 312/3/0; tsc clean; neovim 100/32/52/21 ALL GREEN.
- Excluded suites never run: tests/test_feed_audio.py, tests/test_streaming.py,
  tests/test_idle_and_gpu.sh, tests/e2e_virtual_mic.sh. No daemon started.
- Env: nvim /usr/bin/nvim · npm/npx nvm v24.22.0 · integrations/pi/node_modules present.
- Scope delta vs pre-run capture: EMPTY — nothing added/changed/removed, inside or outside plan/.

## Verdict

All gates green: sweep exit 0 (≥ 2052 passed, 0 failed/error), npm fail 0, tsc clean,
run.sh ALL GREEN. Round 001 (BUG-001…008 fixes) verified green at merged HEAD c431020.
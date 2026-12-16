# P1.M5.T1.S1 research — final hermetic sweep + adapter suites (run-and-report)

## §1 Live baseline (verified this session, HEAD 627ce74 = P1.M4.T3.S2; S3 still in flight)

All under AGENTS.md two-timeout discipline, outputs tailed:

| suite | command | result | exit |
|---|---|---|---|
| hermetic sweep | `timeout 280 .venv/bin/python -m pytest tests/ -q --tb=line -p no:cacheprovider --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py` | **2052 passed, 3 skipped, 15 warnings in 138.82s** | 0 |
| pi adapter | `cd integrations/pi && timeout 300 npm test` | tests 315 · **pass 312 · fail 0 · skipped 3** (2.2 s) | 0 |
| pi typecheck | `cd integrations/pi && timeout 120 npx tsc --noEmit` | no output | 0 |
| neovim adapter | `timeout 300 bash integrations/neovim/tests/run.sh` | setup 100 · partial 32 · hotkey 52 · PIPE OK (21 checks) · `run.sh: ALL GREEN` | 0 |

At execution the counts GROW: P1.M4.T3.S3 (in flight) CREATEs `tests/test_streaming_sanitize.py`
and MODIFYs `voice_typing/streaming.py` — so expect **> 2052 passed**, 0 failed, ~3 skipped
(skip count is environment-dependent and may differ). Pi/neovim counts are stable (S3 touches neither).

## §2 Environment facts

- nvim `/usr/bin/nvim`; node/npm/npx from nvm `v24.22.0` (`/home/dustin/.config/nvm/versions/node/v24.22.0/bin`)
  — on PATH in this shell; if `npm` is not found, use that absolute bin dir (do NOT install anything).
- `integrations/pi/node_modules` PRESENT (no `npm ci` needed). If absent at execution: report + stop.
- `package.json` scripts: `test` = `node --test test/*.test.ts …`; `typecheck` = `tsc --noEmit -p .`
  (the contract's bare `npx tsc --noEmit` is equivalent — tsconfig.json auto-detected).
- `run.sh` final line on success is `run.sh: ALL GREEN`; per-level lines `…: ALL GREEN (N pass, 0 fail)`,
  `PIPE OK (21 checks)`.
- Tree already holds non-owned entries: `plan/…` (tasks.json modified by the pipeline, P1M4T3S3/,
  agents/*). Scope check = delta vs a pre-run capture (never an absolute "only N files" filter).

## §3 Exit-code capture (shell-agnostic)

`set -o pipefail` then `timeout … | tail -N`; `$?` right after the pipeline = the suite's status
(124 = wedged). Write the tailed output to ONE small file under /tmp (tmpfs — bounded by the tail),
grep it for `^(FAILED|ERROR) ` ids, delete it in the same step.

## §4 Red handling (contract: fix NOTHING)

If any suite is red: list failing node-ids VERBATIM (the `FAILED tests/x.py::test - reason` /
`ERROR …` lines from `--tb=line`; for node --test the `✖` names; for run.sh the first non-GREEN
level), then STOP. A single re-run of only the failing ids under timeout is allowed only to attach
the one-line reason — no edits, no retries to "see if it is flaky", no stash/revert of anything.

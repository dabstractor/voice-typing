# Regression baseline — round 010

Started by the breakdown research (2026-12-16, HEAD `62ac79a`). **P1.M1.T1.S1/S2/S3 own this file** and
append their measured results here; downstream agents treat the last recorded state as the known-good floor.

## Why this file exists

Commit `62ac79a` ("round-004 fixes: editor counting, live vocab, lint") patched the four issues the last
validation reported (BUG-001 hotkey/editor counting in `focus.py`, BUG-002 live-correction stall in
`streaming.py`, BUG-003 profile override in `vocabulary.py`, BUG-004 lint) **after** that validation. The
validator's final gate recorded `Ran now: nothing`, and its report states the whole-directory sweep and the
CI legs were never observed. So nothing in the tree has been re-verified since the fixes landed.

## Measured by breakdown research

| Check | Command (two-timeout rule) | Result |
|---|---|---|
| 9 vocabulary suites | `timeout 280 .venv/bin/python -m pytest tests/test_vocabulary_store.py tests/test_vocabulary_correct.py tests/test_voicectl_vocab.py tests/test_daemon_vocab.py tests/test_daemon_vocab_partial.py tests/test_daemon_vocab_final.py tests/test_streaming_vocab_casing.py tests/test_native_vocab_profile.py tests/test_t11c_replay.py -q -p no:cacheprovider` | **185 passed in 2.98 s** |
| Whole-directory hermetic sweep | `timeout 1500 .venv/bin/python -m pytest tests -q -p no:cacheprovider -rs --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py` | **NOT COMPLETED** — killed by a session reload ~5 s after launch (0 bytes of output). Re-run: P1.M1.T1.S1. |
| Lint (pyflakes/ruff F-rules) | see P1.M1.T1.S2 | not run |
| Pi adapter unit suites | `cd integrations/pi && npm test && npm run typecheck` | not run |
| Neovim adapter unit suite | `integrations/neovim/tests/run.sh` | not run |
| CI leg 1 raw tokenizer | `timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py -q -k raw_hf -p no:cacheprovider` | not run |
| CI leg 2 Neovim PTY journey | `VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim -p no:cacheprovider` | not run |
| CI leg 3 Pi net client | `VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client -p no:cacheprovider` | not run |

## Reference points

- Last whole-directory figure on record (earlier tree, before the vocabulary delta): `1930 passed, 2 skipped, 1 warning in 126.26s`.
- `tests/test_daemon.py` rule (AGENTS.md): expects a CLEAN run; **any FAILED name is a NEW failure**.
- Triage rule: set-diff against the last green record; fix only NEW failures traceable to the round-004
  changes; record pre-existing failures with evidence — no blanket skips, no behavior changes to fake parity.

## Machine state at research time (context for the GPU-gated items)

- GPU: RTX 3080 Ti, 12288 MiB total, ~215 MiB free; `strata --serve` (pid 2563556) held ~9.4 GiB.
- `voice-typing` user unit: active, models unloaded (no `recorder_host` process).
- Tools: Python 3.12 (`.venv`), Node v24.22.0, Neovim v0.12.6, `/usr/bin/luajit`, uv at `/home/dustin/.local/bin/uv`.

## Results appended by implementing subtasks

_(P1.M1.T1.S1, P1.M1.T1.S2, P1.M1.T1.S3: append date, HEAD, command, counts, duration, and every fix made.)_

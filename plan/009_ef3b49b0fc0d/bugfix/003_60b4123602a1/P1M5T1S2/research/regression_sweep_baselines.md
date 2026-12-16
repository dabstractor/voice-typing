# Research — P1.M5.T1.S2: final regression sweep (round 003)

## LIVE-verified this session (HEAD = post-P1.M4, S1 doc sync in flight)
| check | hunt-target baseline (architecture docs) | collected/observed now |
|---|---|---|
| `tests/test_daemon.py --co -q` | 292 passed / 0 failed | **297 tests collected** (0.05s) — grew with round-003 tests |
| whole-dir hermetic set `--co` (ignore feed_audio, streaming) | 1657 passed + 1 false failure (BUG-006) | **1932 tests collected** (0.23s) — vocabulary/focus/cancel suites added |
| CLI probes (XDG_RUNTIME_DIR=/nonexistent, timeout 30) | contract codes | `status --bogus`→**64**, `vocab --help`→**0**, `cancel`→**2**, `start --vocab nope`→**64** — all match |

New test files this round (now part of the sweep): test_focus.py, test_vocabulary_correct.py,
test_daemon_vocab{,_final,_partial}.py, test_daemon_focus_seed.py, test_native_vocab_profile.py,
test_streaming_vocab_casing.py.

## Commands + timeouts (architecture/decisions_and_open_items.md:43-51 — the spec)
1. `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no` (bash 560) — 0 failed.
2. `timeout 1500 .venv/bin/python -m pytest tests -q --tb=short -p no:cacheprovider --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py` (bash 1560; ~121 s at hunt target, longer now) — **0 failed** (BUG-006 closed by P1.M3.T1.S1).
3. `timeout 150 integrations/neovim/tests/run.sh` (bash 200) — every lua suite ok (run.sh wraps each `nvim --headless` 20-60 s).
4. `cd integrations/pi && timeout 300 npm test` (bash 360) — `node --test` over 17 test files, ok.
5. CLI probes as above — 64 / 0 / 2 / 64.

## Attribution + fix policy (task contract)
Fix ONLY regressions attributable to the round-003 changeset. Touched areas: voice_typing/focus.py,
typing_backends.py (TmuxBackend), ctl.py (hotkey / parse_argv / vocab), daemon.py (seed / cancel /
vocab arm), integrations/neovim hotkey.lua + codecs, voice_typing/vocabulary.py, Pi TS codec +
settings, tests/test_cuda_check.py autouse heavy-import blocker, + the new test files. An untouched-area
failure is REPORTED (test id + tb tail), never papered over (no skip/xfail/weak assert).

## Cross-cutting risk with the parallel S1 (doc sync)
S1 edits 5 doc surfaces incl. **config comments** (config.toml). A malformed TOML edit or an altered
default breaks test_config / test_config_repo_default (drift guards READ the committed file) —
changeset-attributable; fix locus = the config.toml edit, never the test. Record HEAD + whether S1's
files are present (`git status --porcelain`) in the results so the sweep is reproducible.

## BUG-006 class (order-dependent heavy-import pollution)
If the whole-dir sweep fails only in the full run with a "torch/ctranslate2 must never load" style
assertion: rerun the single file alone; if it passes alone ⇒ pollution. Check the autouse blocker in
tests/test_cuda_check.py is still autouse and whether any NEW round-003 test imports torch /
ctranslate2 / RealtimeSTT at module scope.

## Deliverable precedent
Evidence records live in plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/ (t11c_results.md,
cancel_cli_and_suite.md). This item's record: architecture/regression_sweep_003.md.

# Regression sweep — round 003 (P1.M5.T1.S2)

- Date: 2026-11-29 · HEAD: `1ea5823` (P1.M5.T1.S1: prose caught up to code)
- Tree state: `git status --porcelain` showed ONLY orchestrator-owned plan/ entries
  (tasks.json modified; P1M5T1S2/ + agents/ untracked). The parallel S1 doc sync's
  5 doc files were NOT present at run time (no modified docs, no config.toml edit) —
  the sweep ran against a clean HEAD; re-run reproducible from this state.
- Daemon: active under systemd (info only); no daemon work was performed or needed.
  GPU: 11714 MiB used (info only — real-model suites NOT run, per contract).
- All runs under AGENTS.md dual timeouts; exit codes captured BEFORE tailing
  (CRITICAL #10); logs in `P1M5T1S2/research/sweep_*.log` (bounded, overwritten).

## Gate results (measured LIVE)

| # | Suite | Command (inner timeout / bash timeout) | exit | Result | Wall |
|---|-------|----------------------------------------|------|--------|------|
| 1 | daemon unit | `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no` / 560 | exit=0 | **297 passed**, 0 failed | 15.5 s |
| 2 | whole-dir hermetic sweep | `timeout 1500 .venv/bin/python -m pytest tests -q --tb=short -p no:cacheprovider --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py` / 1560 | exit=0 | **1930 passed, 2 skipped**, 0 failed | 128 s |
| 3 | Neovim lua suites | `timeout 150 integrations/neovim/tests/run.sh` / 200 | exit=0 | ALL GREEN — splice 146, ui 172/0, actions 135/0, setup 100/0, partial 32/0, hotkey 52/0 assertions/pass, PIPE OK (21 checks) | 10 s |
| 4 | Pi adapter | `(cd integrations/pi && timeout 300 npm test)` / 360 | exit=0 | node --test: **307 pass, 0 fail**, 3 skipped (node-side env-gated, pre-existing) | 2 s |
| 5 | CLI probes | `XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl <probe>` each / 45 | exit codes 64/0/2/64 | `status --bogus`→**64**, `vocab --help`→**0**, `cancel`→**2**, `start --vocab nope`→**64** | <1 s each |

Notes on counts vs research baselines (297 / 1932 collected):
- Gate (1) measured **297 passed** — matches the research-time collection exactly.
- Gate (2) measured 1930 passed + 2 skipped = **1932 collected** — matches the
  research baseline. The 2 skips are pre-existing env-gated opt-in journeys in
  `tests/test_native_editor_journeys.py` (`set VT_NVIM_PTY=1` / `set VT_PI_NET=1`
  to run; verified via `-rs`), NOT introduced by this run and NOT papered over.
- BUG-006 class (order-dependent heavy-import pollution): the whole-directory run
  is green with the `test_cuda_check.py` autouse blocker in place — stays closed.

## Fixes applied

**None.** Every gate was green on the first run; no changeset-attributable
regression was found, so no source/test file was edited (per the attribution
policy, CRITICAL #5). No skip/xfail/weakened assertion; `--ignore` list unchanged;
real-model suites (test_feed_audio.py / test_streaming.py) not run.

## Untouched-area failures

**None.** No failure of any kind occurred in any gate.

## Verdict

**GREEN** — the round-003 changeset (BUG-001…009 fixes + §4.11 personal
vocabulary + native v1 editor-session protocol) composes without regressions:
297/297 daemon, 1932/1932 hermetic sweep (2 intentional opt-in skips), all lua
suites green, 307/0 node, CLI exit codes exactly 64/0/2/64. Round 003 is clear
to close from this gate.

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

### P1.M1.T1.S1 — whole-directory hermetic sweep (2026-12-16)

- **HEAD**: `939f2c2` ("Add task breakdown and architecture research" — plan-docs-only on top of round-004 `62ac79a`); tree clean except `plan/` at launch.
- **Command** (contracted, two-timeout rule: inner `timeout 1500`, bg outer 1700 s; the bg wrapper appended `2>&1 | tail -60` purely to bound output):
  `timeout 1500 .venv/bin/python -m pytest tests -q -p no:cacheprovider -rs --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py`
- **Result**: `1 failed, 1947 passed, 3 skipped, 1 warning in 126.83s (0:02:06)` — pytest exit 1 (1 failed); the bg task completed normally (not killed; wall ~128 s). The wrapper-recorded exitCode 0 is `tail`'s, not pytest's.
- **Exclusions honored**: exactly the two REAL-MODEL suites (`test_feed_audio.py`, `test_streaming.py`); 67 test `.py` files exist, 65 ran. No other `--ignore`, no blanket skips.
- **Skips (3, all env-gated opt-in by design — S3's CI legs)**: `test_native_editor_journeys.py` ×2 "set VT_NVIM_PTY=1 to run the PTY journey", ×1 "set VT_PI_NET=1 to run the Pi production-stack journey". (Prior record was "2 skipped" on the pre-vocab tree; the skip sets differ — noted, not investigated further per gotcha #8.)
- **Warning (1)**: `PytestUnknownMarkWarning: Unknown pytest.mark.native_editor` at `test_native_editor_journeys.py:53` — unregistered marker, cosmetic.
- **`tests/test_daemon.py`: CLEAN** — the sweep's short summary lists exactly one FAILED line and it is NOT from `test_daemon.py` (see triage). Per AGENTS.md there are no NEW daemon failures.
- **Duration**: 126.83 s pytest / ~128 s wall — on par with the last record's 126.26 s.

#### Triage (1 FAILED — set-diff per Critical #4 / gotcha #7)

| FAILED | Alone? | Classification | Evidence |
|---|---|---|---|
| `tests/test_native_editor_harness.py::test_loss_with_inflight_drains_to_recovery` | passes alone 3/3 (`timeout 180 ... -q`, exit 0, 0.15–0.61 s); passes file-level 3/3 (`13 passed` ×3, ~2.7 s each) | **order-dependent** — in-sweep red, recorded as evidence, NOT a fix target (PRP gotcha #7) | In-sweep failure is an event-ordering race: `assert 'ended' == 'finishing'` — the loss wind-down emitted `ended` (reason=target_lost, from=draining) before the `finishing` announcement; captured log shows the target_lost end path overtaking the drain wind-down. NEW vs the last green record (the test file is an ancestor of `a4e330b`, so it ran in the 1930-green tree and passed). NOT traceable to any round-004 seam: the assertion is daemon session-lifecycle event ordering on the loss-drain path, while the round-004 diffs are `daemon.py` `_sync_preferred_terms` (vocab sync), `streaming.py` pending-candidate hold / pure-correction exemption (text output), `focus.py` editor counting, `vocabulary.py` rule compile/merge — none is on this path, and the failure does not reproduce in isolation (6/6 passes). Absent from `tests/G1_BASELINE.md` and the round-003 validation report, so it is not a documented pre-existing red either. Both outcomes recorded; no code change, no skip/xfail added. |

No round-004 regression found → no fix landed → no re-sweep (Task 4: re-sweep only if code changed).

**Known-good floor for round 010**: `1947 passed, 3 skipped, 1 warning in 126.83s` at HEAD `939f2c2` — green except the one recorded order-dependent red above (passes alone 6/6; both outcomes and the seam-trace evidence are in the triage table). Later subtasks diff deterministic regressions against this floor; a recurrence of this same red is only a NEW failure if isolation evidence ties it to a change (gotcha #7).

### P1.M1.T1.S2 — lint + adapter unit suites at HEAD (2026-12-16, HEAD 03d73a8)

Re-run of the three "never re-observed" rows the round-004 fix commit `62ac79a` claimed but the
round-003 validation never executed ("Ran now: nothing"). All three legs observed green at HEAD.

| Check | Command (two-timeout) | Result |
|---|---|---|
| Lint (ruff F-rules; no repo config — fallback invocation) | `timeout 180 /home/dustin/.local/bin/uvx ruff check --select F tests tools/asr-lab voice_typing` | **All checks passed! (0 findings)** — BUG-004 ("29 pyflakes findings in tests/ and tools/asr-lab/") observed RESOLVED at HEAD |
| Pi adapter unit suites | `cd integrations/pi && timeout 300 npm test && timeout 300 npm run typecheck` | **310 tests: 307 pass / 0 fail / 3 skipped / 0 cancelled, ~1.9 s; tsc --noEmit exit 0** (node v24.22.0; 16 `.test.ts` files = the canonical `test` script list) |
| Neovim adapter unit suite | `timeout 300 integrations/neovim/tests/run.sh` | **run.sh: ALL GREEN, exit 0** (nvim v0.12.6) — run.lua 405 assertions, vectors 83/83 OK; target_guard 144 assertions/29 cases; splice 146 assertions (incl. real-runtime PTY undo proof); ui 172; actions 135; setup 100; partial 32; hotkey 52; PIPE OK (21 checks); no stray `.pipe_test.sock` |

- **Skips (by design — inventory, not gaps; nothing un-skipped)**: Pi `test/smoke.test.ts:28`
  (env-gated `PI_WRAPPER_SMOKE=1`), `test/t10c.test.ts:58` (env-gated `PI_T10C=1`),
  `test/protocol.test.ts:80` (18 `pad` vectors → S4 `splice_padding`; S2 ships raw scalars only);
  Neovim "skipping 18 pad cases (S3 splice_padding owns them)" — the mirrored deferral across both
  adapters. The env-gated PTY legs are S3/T10c territory, not run here.
- **Pi noise — NOT a failure**: the run can print
  `voice-typing: session_start setup failed: TypeError: ctx.ui.setWidget is not a function` — that is
  `index.ts:386`'s own console.error in the `session_start` failure handler, deliberately triggered by
  `test/ui-tripwire.test.ts`'s negative test (a `ui` without `setWidget` proves log-and-continue).
  `fail 0` is the verdict; do not "fix" the handler, the test, or the rig.
- **Fixes: none.** No code changes, no ruff config / lint CI step added, no skip/xfail/noqa introduced,
  no assertion touched. Scope: only this file changed; tree clean except `plan/`.

### P1.M1.T1.S3 — CI legs (native-editor-hermetic) — 2026-12-16, HEAD c7bf81f

The three legs the round-004 fix commit `62ac79a` "never observed" re-observed green at HEAD, run
with the exact contracted commands (the workflow's LOCAL EQUIVALENT block in
`.github/workflows/native-editor-hermetic.yml`). A skip is a failure: 0 skipped on every leg.

| Leg | Command (inner `timeout 300`) | Result | Exit |
|---|---|---|---|
| 1 raw tokenizer | `timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py -q -k raw_hf -p no:cacheprovider` | 3 passed, 57 deselected in 0.03s | 0 |
| 2 Neovim PTY journeys | `VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim -p no:cacheprovider` | 2 passed, 1 deselected, 2 warnings in 17.17s | 0 |
| 3 Pi net client | `VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client -p no:cacheprovider` | 1 passed, 2 deselected, 1 warning in 7.49s | 0 |

- **Gate (0 skipped, exact counts):** PASS — local junit replay of the workflow's own gate logic:
  `junit-tokenizer.xml: passed=3 skipped=0 failed=0`, `junit-neovim.xml: passed=2 skipped=0 failed=0`,
  `junit-pi.xml: passed=1 skipped=0 failed=0`, exit 0 (CI minimums 3/1/1; leg 2's `-k neovim` collects
  BOTH `test_neovim_pty_production_stack_journey` and `test_neovim_hotkey_focus_journey` — 2 is the
  measured truth, the gate's 1 is a floor).
- **Round-004 focus fix NOT regressed:** `test_neovim_hotkey_focus_journey` PASSED — a REAL nvim 0.12
  editor (TUI + `--embed` core = two `nvim` processes under one window pid) resolves to ONE editor
  (`focus.resolve().kind == "nvim"`, core pid), the RPC lands (`refused: unsupported_mode`), and
  `ctl._hotkey_nvim()` never reports 'ambiguous focus'.
- Tools: node v24.22.0, nvim NVIM v0.12.6, Python 3.12.10 (.venv), tokenizers 0.23.1; tokenizer cache
  PRESENT (`~/.cache/huggingface/hub/models--Systran--faster-whisper-small.en/snapshots/d1d751a5…/tokenizer.json`)
  — leg 3's internal skip precondition satisfied.
- Stray check (`pgrep -x nvim -a; pgrep -x node -a` before/after): identical pid sets —
  {2103018, 2103020, 2936328, 2949989} nvim (operator's strata TUI + embed core + two pre-existing
  embeds), no node; no NEW pids, operator processes untouched.
- Warnings: leg 2 = `PytestUnknownMarkWarning` (unregistered `native_editor` mark,
  tests/test_native_editor_journeys.py:53) + `DeprecationWarning` (pty.py:95, forkpty in a
  multi-threaded process); leg 3 = the same `PytestUnknownMarkWarning` (:53). Recorded only —
  no markers config added (out of scope).
- Fixes: none. Scope: only this file changed (append-only); research rows and the S1/S2 entries are
  byte-identical.

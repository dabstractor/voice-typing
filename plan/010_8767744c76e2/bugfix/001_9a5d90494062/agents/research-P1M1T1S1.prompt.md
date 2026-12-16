Create a PRP for Subtask P1.M1.T1.S1 of the PRD. Store it at plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M1T1S1/PRP.md.

SCOPE: Write ONLY this item's PRP (P1.M1.T1.S1). You were asked for ONE PRP. Writing PRPs for other items in this session is allowed ONLY after you clear the MULTI-PRP BATCHING POLICY in the prompt (full task tree + full PRD + thorough per-item research for EVERY PRP you write). When in doubt, write one.
<item_title>Assert the session none-reply error on stderr with empty stdout</item_title>
<item_description>CONTRACT DEFINITION:
1. RESEARCH NOTE: Verified at HEAD. tests/test_voicectl_session.py:288-299 `test_main_session_none_reply_unchanged` does `out = capsys.readouterr().out; assert out == 'error: no completed session yet\n'`, but voice_typing/ctl.py (~1246-1253, the intended Issue 2 fix) prints a session FAILURE's text to stderr and keeps stdout empty so `voicectl session | wl-copy` can never copy an error string. Product code is correct; ONLY the test is stale (see plan/010_8767744c76e2/bugfix/001_9a5d90494062/architecture/system_context.md, BUG-001).
2. INPUT: The existing test body and its two siblings in the same file (`test_main_session_oversized_reply...` and `test_main_session_incomplete_reply_fails_clean`) which already use `out, err = capsys.readouterr(); assert out == ''; assert '<fixed words>' in err`.
3. LOGIC: Change ONLY the assertion tail of test_main_session_none_reply_unchanged to mirror the siblings: `out, err = capsys.readouterr()`; `assert code == 1`; `assert out == ''`; `assert err == 'error: no completed session yet\n'` (the exact text the old assertion expected, now on err); keep `assert calls == []`. Update the test docstring to say the error rides stderr (stdout purity). Do NOT touch voice_typing/ctl.py. If the test cannot pass without a product change, STOP and report: that would contradict the PRD. MOCKING: none new — the test already uses the `_session_wire` fake server and a monkeypatched `_copy_session_to_clipboard`.
4. OUTPUT: `timeout 120 .venv/bin/python -m pytest tests/test_voicectl_session.py -q` fully green; the hermetic sweep baseline for P1.M5.T1.S1 is 0 failed.
5. DOCS: none — test-only change, no user-facing/config/API surface change.</item_description>
<prd_selectors>["h2.0","h2.2","h2.2/h3.0","h2.5"]</prd_selectors>
<selected_prd_content>
heading:h2.0:
## Overview

Post-fix bug hunt at HEAD e061ffa (validation-fix commit for plan 010). EXECUTED: full hermetic pytest sweep (tests/ minus the two real-model suites, per AGENTS.md timeout discipline): 1 failed / 1992 passed / 3 skipped — the single failure is BUG-001 (stale test left by the Issue 2 fix; product behavior itself is correct). Adapter suites: integrations/pi `npm test` 312 pass / 3 skipped / 0 fail, `tsc --noEmit` clean; integrations/neovim tests/run.sh ALL GREEN (setup 100, partial 32, hotkey 52, pipe 21). CI legs 2 and 3 with real nvim/node (VT\_NVIM\_PTY=1 / VT\_PI\_NET=1): 2 passed and 1 passed. Re-ran the validator's own e2e phase (real daemon + real voicectl, scripted host, private runtime dirs, backend=null) from a scratch copy: 59 PASS / 1 FAIL / 9 INFO — the one FAIL (`first-arm-write-failure`, validate.sh C2) is a STALE HARNESS EXPECTATION, not a product defect: the Issue 1 fix now lets the first arm SUCCEED while the state dir is unwritable (toggle#1 rc=0 'listening: on', the desired behavior), so toggle#2 correctly toggles OFF and the check's 'recovery' condition (listening == true) misreads it; the check should be updated to expect arm success. Issue 1 (boot/first-arm/armed state-write failures), Issue 4 (trailing flush), Issue 7 (help line), Issue 8 (device line), Issue 9 (ducking restore log) and Issue 10 (AGENTS.md) fixes verified effective; daemon-side device cache is reset on teardown. Targeted adversarial probes that PASSED: vocabulary correction engine (longest-match, no chaining, conflict rejection, Unicode/ß casefold, right\_closed hold, case-variant normalization, broken/future-version store refusal without overwrite, whitespace/empty/same-as-term validation), config loader (bulk-text migration error, legacy tmux→ydotool, typed numeric validation), native protocol FrameReader boundaries (at-limit/over-limit/runaway resync/EOF/CRLF), session-recovery caps (R.6), prompt fitting (real tokenizer leg in sweep), evdev auto-repeat/modifier/grace rules, clipboard session path (no newline, wl-copy fork mode). NOT RUN (hardware, intrusive): test\_feed\_audio.py / test\_streaming.py real-GPU suites, test\_idle\_and\_gpu.sh, e2e\_virtual\_mic.sh. CONTEXT NOTES, not filed as product bugs: (a) the pipeline's post-fix final gate ran ZERO checks ('nothing was verified by the pipeline') — the fix was only ever verified by its own unit tests until this hunt; (b) validation Issues 3 (PRD §4.5 graceful\_stop under \[output]), 5 (case-only commit rewinds whole tail — design question) and 6 (opt-in focus router outside PRD output scope) remain unchanged/deferred; (c) the live systemd daemon predates HEAD (started 2026-12-15), so the running service does not include the fix until a restart; (d) `vocabulary.pending_tail_start` returns the casefolded length (>= len(text)) on its miss path — harmless given every caller's `< len(text)` check, latent only. Overall quality is high: the hermetic/adapter/CI surfaces are green apart from one stale test, and the remaining findings are minor UX/robustness edges.
heading:h2.2:
## Major Issues (Should Fix)

Issues that significantly impact user experience or functionality.

### Issue 1: Validation-fix for Issue 2 left a stale test: hermetic suite is RED at HEAD (1 failed)

**Severity**: Major
**ID**: BUG-001
**Location**: tests/test\_voicectl\_session.py:296-298 (vs voice\_typing/ctl.py:1246-1253)

**Description**:
Commit e061ffa moved `voicectl session`'s failure text to stderr (voice\_typing/ctl.py:1246-1253, the intended Issue 2 fix: stdout stays exactly the session text) but did not update tests/test\_voicectl\_session.py::test\_main\_session\_none\_reply\_unchanged, which still asserts the 'error: no completed session yet' line on STDOUT (lines 296-298: `out = capsys.readouterr().out; assert out == 'error: no completed session yet\n'`). The product behavior is correct; the test suite is not: the whole hermetic suite reports `1 failed, 1992 passed, 3 skipped`, so any release gate, CI leg or AGENTS.md 'clean run' check on the suite fails at HEAD, and a `-x`/`--maxfail=1` run stops early and hides later results. Violates the plan's own 'sweep green' / 'three CI legs green, 0 skipped' acceptance state (plan 010 P1.M1.T1.S1/S3) and the repo's documented expectation of a clean hermetic run.

**Steps to Reproduce**:
cd /home/dustin/projects/voice-typing && timeout 280 .venv/bin/python -m pytest tests/test\_voicectl\_session.py -q --tb=line -p no:cacheprovider  ->  `1 failed`: `test_main_session_none_reply_unchanged` with `AssertionError: assert '' == 'error: no co...session yet\n'` (stdout is now empty because the text went to stderr). Same failure in the full hermetic sweep (tests/ minus test\_feed\_audio.py/test\_streaming.py): `1 failed, 1992 passed, 3 skipped in 127.44s`. Fix direction: assert the error on `capsys.readouterr().err` and stdout == '' (mirrors the recover stdout-purity tests).
heading:h2.2/heading:h3.0:
### Issue 1: Validation-fix for Issue 2 left a stale test: hermetic suite is RED at HEAD (1 failed)

**Severity**: Major
**ID**: BUG-001
**Location**: tests/test\_voicectl\_session.py:296-298 (vs voice\_typing/ctl.py:1246-1253)

**Description**:
Commit e061ffa moved `voicectl session`'s failure text to stderr (voice\_typing/ctl.py:1246-1253, the intended Issue 2 fix: stdout stays exactly the session text) but did not update tests/test\_voicectl\_session.py::test\_main\_session\_none\_reply\_unchanged, which still asserts the 'error: no completed session yet' line on STDOUT (lines 296-298: `out = capsys.readouterr().out; assert out == 'error: no completed session yet\n'`). The product behavior is correct; the test suite is not: the whole hermetic suite reports `1 failed, 1992 passed, 3 skipped`, so any release gate, CI leg or AGENTS.md 'clean run' check on the suite fails at HEAD, and a `-x`/`--maxfail=1` run stops early and hides later results. Violates the plan's own 'sweep green' / 'three CI legs green, 0 skipped' acceptance state (plan 010 P1.M1.T1.S1/S3) and the repo's documented expectation of a clean hermetic run.

**Steps to Reproduce**:
cd /home/dustin/projects/voice-typing && timeout 280 .venv/bin/python -m pytest tests/test\_voicectl\_session.py -q --tb=line -p no:cacheprovider  ->  `1 failed`: `test_main_session_none_reply_unchanged` with `AssertionError: assert '' == 'error: no co...session yet\n'` (stdout is now empty because the text went to stderr). Same failure in the full hermetic sweep (tests/ minus test\_feed\_audio.py/test\_streaming.py): `1 failed, 1992 passed, 3 skipped in 127.44s`. Fix direction: assert the error on `capsys.readouterr().err` and stdout == '' (mirrors the recover stdout-purity tests).
heading:h2.5:
## Recommendations

* Update tests/test\_voicectl\_session.py::test\_main\_session\_none\_reply\_unchanged to assert the error on stderr with empty stdout (keeps the Issue 2 contract and turns the suite green), and re-run the hermetic sweep to confirm 0 failed.
* Fix the validator harness's C2 `first-arm-write-failure` check so it expects the first arm to SUCCEED with an unwritable state dir (toggle#1 arms, toggle#2 toggles off) instead of expecting a failure+recovery — otherwise every future validation run records a false FAIL against correct behavior.
* In `voicectl vocab list`, validate `--profile` via `store.listing()` BEFORE printing the 'selected profile' header so an unknown profile yields only the error (stdout empty), and add `vocab` to the invalid-command chooser (or append it to the `_COMMANDS`-derived text).
* Make config loading reject unknown keys with the same friendly '\[section] ...' ValueError format used for typed errors (and consider accepting the PRD-documented `[output].graceful_stop` with a deprecation warning); the human-owned PRD §4.5 sample still needs the key moved to \[asr].
* Treat apostrophes between alphanumerics as word characters in the vocabulary boundary rule so contractions (won't, don't) are not rewritten by stem rules.
* Bound `_drain_runaway` memory (discard chunks instead of accumulating) and add a control-byte/bidi strip in textproc.clean as defense-in-depth before keystroke injection.
* Restart the live systemd unit at a convenient time so the running daemon actually includes the validation fixes (it predates HEAD).
</selected_prd_content>
<prd_index>
h1.0 Bug Fix Requirements
 h2.0 Overview
 h2.1 Critical Issues (Must Fix)
 h2.2 Major Issues (Should Fix)
  h3.0 Issue 1: Validation-fix for Issue 2 left a stale test: hermetic suite is RED at HEAD (1 failed)
 h2.3 Minor Issues (Nice to Fix)
  h3.1 Issue 1: voicectl vocab list --profile <unknown> errors AND still prints a listing of the selected profile
  h3.2 Issue 2: Invalid-command guidance lists 13 commands — vocab is missing while --help advertises 14
  h3.3 Issue 3: Every argparse-level usage error prints the usage block twice
  h3.4 Issue 4: An unknown config key crash-loops the daemon with a raw dataclass TypeError — and the PRD's own §4.5 sample triggers it
  h3.5 Issue 5: Vocabulary corrections treat the apostrophe as a word boundary and corrupt contractions
  h3.6 Issue 6: Native-protocol FrameReader buffers a newline-less peer without bound (violates the read-then-limit rule)
  h3.7 Issue 7: No control-byte guard before keystroke injection: ESC/NUL/BEL, zero-width and bidi controls pass through clean() to the typing backends
 h2.4 Testing Summary
 h2.5 Recommendations
---
para:29 list:2
</prd_index>
<issue_feedback>

</issue_feedback>
<plan_status>Task Status Summary
==================================================

P1: Bug-fix round 001: restore a green suite and harden voicectl, config and text-safety edges - Planned
  P1.M1: Restore a truthful verification baseline (hermetic suite + validator harness) - Planned
    P1.M1.T1: Fix the stale voicectl session none-reply test (BUG-001) - Researching
      P1.M1.T1.S1: Assert the session none-reply error on stderr with empty stdout - Researching (1 points)
    P1.M1.T2: Update validator harness C2 to expect first-arm success with an unwritable state dir - Planned
      P1.M1.T2.S1: Rewrite the C2 first-arm-write-failure check's PASS condition and messages - Planned (2 points)
  P1.M2: voicectl error-path UX (vocab list, invalid-command chooser, argparse usage) - Planned
    P1.M2.T1: vocab list validates --profile before printing anything (BUG-002) - Planned
      P1.M2.T1.S1: Call store.listing() before the 'selected profile' header in _run_vocab - Planned (1 points)
    P1.M2.T2: Invalid-command chooser includes vocab (BUG-003) - Planned
      P1.M2.T2.S1: Build both chooser hints from (*_COMMANDS, 'vocab') - Planned (1 points)
    P1.M2.T3: Argparse usage errors print the usage block once (BUG-004) - Planned
      P1.M2.T3.S1: Remove the redundant format_usage() in parse_argv - Planned (1 points)
  P1.M3: Config load robustness (unknown keys, deprecated [output].graceful_stop) - Planned
    P1.M3.T1: Friendly unknown-key rejection and a deprecated [output].graceful_stop alias (BUG-005) - Planned
      P1.M3.T1.S1: Reject unknown config keys/tables with a friendly [section] error; one-line daemon log - Planned (2 points)
      P1.M3.T1.S2: Accept [output].graceful_stop as a deprecated alias of [asr].graceful_stop - Planned (1 points)
  P1.M4: Text-safety and protocol hardening (vocabulary boundaries, FrameReader memory, control bytes) - Planned
    P1.M4.T1: Contraction-safe vocabulary boundaries (BUG-006) - Planned
      P1.M4.T1.S1: Treat an apostrophe between alphanumerics as a word character in correct() - Planned (2 points)
    P1.M4.T2: Bound FrameReader runaway-drain memory (BUG-007) - Planned
      P1.M4.T2.S1: Make _drain_runaway discard chunks instead of accumulating them - Planned (1 points)
    P1.M4.T3: Control-byte/bidi guard before keystroke injection (BUG-008) - Planned
      P1.M4.T3.S1: Add textproc.strip_unsafe_controls / has_unsafe_controls and apply in clean() - Planned (1 points)
      P1.M4.T3.S2: Reject control/bidi characters in vocabulary term and heard fields - Planned (1 points)
      P1.M4.T3.S3: Apply the sanitizer at the streaming type_text choke point - Planned (1 points)
  P1.M5: Changeset closeout (final verification sweep, changeset-level docs) - Planned
    P1.M5.T1: Final hermetic verification sweep - Planned
      P1.M5.T1.S1: Run the hermetic sweep and adapter suites; report counts - Planned (1 points)
    P1.M5.T2: Sync changeset-level documentation - Planned
      P1.M5.T2.S1: Sweep README.md for staleness against the whole changeset - Planned (1 points)</plan_status>

# PROJECT INITIATION

**INPUT DOCUMENTATION (PRD):**
# Bug Fix Requirements

## Overview
Post-fix bug hunt at HEAD e061ffa (validation-fix commit for plan 010). EXECUTED: full hermetic pytest sweep (tests/ minus the two real-model suites, per AGENTS.md timeout discipline): 1 failed / 1992 passed / 3 skipped — the single failure is BUG-001 (stale test left by the Issue 2 fix; product behavior itself is correct). Adapter suites: integrations/pi `npm test` 312 pass / 3 skipped / 0 fail, `tsc --noEmit` clean; integrations/neovim tests/run.sh ALL GREEN (setup 100, partial 32, hotkey 52, pipe 21). CI legs 2 and 3 with real nvim/node (VT_NVIM_PTY=1 / VT_PI_NET=1): 2 passed and 1 passed. Re-ran the validator's own e2e phase (real daemon + real voicectl, scripted host, private runtime dirs, backend=null) from a scratch copy: 59 PASS / 1 FAIL / 9 INFO — the one FAIL (`first-arm-write-failure`, validate.sh C2) is a STALE HARNESS EXPECTATION, not a product defect: the Issue 1 fix now lets the first arm SUCCEED while the state dir is unwritable (toggle#1 rc=0 'listening: on', the desired behavior), so toggle#2 correctly toggles OFF and the check's 'recovery' condition (listening == true) misreads it; the check should be updated to expect arm success. Issue 1 (boot/first-arm/armed state-write failures), Issue 4 (trailing flush), Issue 7 (help line), Issue 8 (device line), Issue 9 (ducking restore log) and Issue 10 (AGENTS.md) fixes verified effective; daemon-side device cache is reset on teardown. Targeted adversarial probes that PASSED: vocabulary correction engine (longest-match, no chaining, conflict rejection, Unicode/ß casefold, right_closed hold, case-variant normalization, broken/future-version store refusal without overwrite, whitespace/empty/same-as-term validation), config loader (bulk-text migration error, legacy tmux→ydotool, typed numeric validation), native protocol FrameReader boundaries (at-limit/over-limit/runaway resync/EOF/CRLF), session-recovery caps (R.6), prompt fitting (real tokenizer leg in sweep), evdev auto-repeat/modifier/grace rules, clipboard session path (no newline, wl-copy fork mode). NOT RUN (hardware, intrusive): test_feed_audio.py / test_streaming.py real-GPU suites, test_idle_and_gpu.sh, e2e_virtual_mic.sh. CONTEXT NOTES, not filed as product bugs: (a) the pipeline's post-fix final gate ran ZERO checks ('nothing was verified by the pipeline') — the fix was only ever verified by its own unit tests until this hunt; (b) validation Issues 3 (PRD §4.5 graceful_stop under [output]), 5 (case-only commit rewinds whole tail — design question) and 6 (opt-in focus router outside PRD output scope) remain unchanged/deferred; (c) the live systemd daemon predates HEAD (started 2026-12-15), so the running service does not include the fix until a restart; (d) `vocabulary.pending_tail_start` returns the casefolded length (>= len(text)) on its miss path — harmless given every caller's `< len(text)` check, latent only. Overall quality is high: the hermetic/adapter/CI surfaces are green apart from one stale test, and the remaining findings are minor UX/robustness edges.


## Critical Issues (Must Fix)
Issues that prevent core functionality from working.

None.


## Major Issues (Should Fix)
Issues that significantly impact user experience or functionality.

### Issue 1: Validation-fix for Issue 2 left a stale test: hermetic suite is RED at HEAD (1 failed)
**Severity**: Major
**ID**: BUG-001
**Location**: tests/test_voicectl_session.py:296-298 (vs voice_typing/ctl.py:1246-1253)

**Description**:
Commit e061ffa moved `voicectl session`'s failure text to stderr (voice_typing/ctl.py:1246-1253, the intended Issue 2 fix: stdout stays exactly the session text) but did not update tests/test_voicectl_session.py::test_main_session_none_reply_unchanged, which still asserts the 'error: no completed session yet' line on STDOUT (lines 296-298: `out = capsys.readouterr().out; assert out == 'error: no completed session yet\n'`). The product behavior is correct; the test suite is not: the whole hermetic suite reports `1 failed, 1992 passed, 3 skipped`, so any release gate, CI leg or AGENTS.md 'clean run' check on the suite fails at HEAD, and a `-x`/`--maxfail=1` run stops early and hides later results. Violates the plan's own 'sweep green' / 'three CI legs green, 0 skipped' acceptance state (plan 010 P1.M1.T1.S1/S3) and the repo's documented expectation of a clean hermetic run.

**Steps to Reproduce**:
cd /home/dustin/projects/voice-typing && timeout 280 .venv/bin/python -m pytest tests/test_voicectl_session.py -q --tb=line -p no:cacheprovider  ->  `1 failed`: `test_main_session_none_reply_unchanged` with `AssertionError: assert '' == 'error: no co...session yet\n'` (stdout is now empty because the text went to stderr). Same failure in the full hermetic sweep (tests/ minus test_feed_audio.py/test_streaming.py): `1 failed, 1992 passed, 3 skipped in 127.44s`. Fix direction: assert the error on `capsys.readouterr().err` and stdout == '' (mirrors the recover stdout-purity tests).


## Minor Issues (Nice to Fix)
Small improvements or polish items.

### Issue 1: `voicectl vocab list --profile <unknown>` errors AND still prints a listing of the selected profile
**Severity**: Minor
**ID**: BUG-002
**Location**: voice_typing/ctl.py:863-864

**Description**:
The `vocab list` handler prints the header `selected profile: <saved selection>` to stdout (ctl.py:863) BEFORE calling `store.listing(sub.profile)` (ctl.py:864), which raises `unknown_profile` for an unknown `--profile`. Result: exit 1 with the error on stderr, but stdout already carries the header line for a profile the user did not ask for (and would carry its rows in a non-empty store). PRD §4.11: 'Invalid CLI edits or unknown explicit profiles get a clear error' and 'list --profile NAME shows what that profile uses' — a mixed error+data reply is not a clear error; a script consuming stdout gets data for the wrong profile alongside rc=1. Contrast `voicectl vocab use nope`, which prints only the error.

**Steps to Reproduce**:
export XDG_CONFIG_HOME=$(mktemp -d); .venv/bin/voicectl vocab add hyprland --instead-of Hyperland; .venv/bin/voicectl vocab list --profile nope; echo rc=$?  ->  stderr: `voicectl: vocab: unknown_profile: unknown profile 'nope'`; stdout: `selected profile: default` (+ the default profile's entries); rc=1.

### Issue 2: Invalid-command guidance lists 13 commands — `vocab` is missing while `--help` advertises 14
**Severity**: Minor
**ID**: BUG-003
**Location**: voice_typing/ctl.py:1044-1052 (list source: _COMMANDS at ctl.py:111, note at ctl.py:801)

**Description**:
`voicectl frobnicate` replies `invalid command 'frobnicate'; choose from toggle, hotkey, start, toggle-block, toggle-stream, start-block, start-stream, stop, status, quit, cancel, session, recover` — 13 names, no `vocab` — because `_COMMANDS` deliberately excludes the daemon-less vocab group (ctl.py:801) and the error text is built from it (ctl.py:1047, 1052). The same commit's Issue 7 fix updated `--help` to say 14 commands including `vocab` (ctl.py:699-708), and the README calls `voicectl --help` the generated source of truth. A user who mistypes the vocab verb (`voicectl vocb list`) is shown a chooser that does not contain the command they need; the same list is used for the 'a command is required' hint.

**Steps to Reproduce**:
XDG_RUNTIME_DIR=/nonexistent .venv/bin/voicectl frobnicate; echo rc=$?  ->  rc=64, chooser text without `vocab`. Compare: .venv/bin/voicectl --help | grep -A3 positional  ->  '... | vocab (14 commands ...)'.

### Issue 3: Every argparse-level usage error prints the usage block twice
**Severity**: Minor
**ID**: BUG-004
**Location**: voice_typing/ctl.py:749-757

**Description**:
`parse_argv` catches argparse's SystemExit(2) and then prints `parser.format_usage()` again plus the fixed exit-64 line (ctl.py:755-757) — but argparse has ALREADY written its own usage + 'error: ...' to stderr before raising. Every unrecognized flag/extra positional/missing-argument error therefore shows the usage text twice (observed for `voicectl --bogus`, `voicectl start extra1 extra2`, `voicectl vocab add --instead-of X`, `voicectl vocab`). Cosmetic, but it doubles the noise of the most common user mistake and makes the output look like two failures. Exit codes (64) and stream (stderr) are correct.

**Steps to Reproduce**:
XDG_RUNTIME_DIR=/nonexistent .venv/bin/voicectl --bogus 2>&1  ->  usage block, `voicectl: error: unrecognized arguments: --bogus`, usage block AGAIN, then the exit-64 line; rc=64.

### Issue 4: An unknown config key crash-loops the daemon with a raw dataclass TypeError — and the PRD's own §4.5 sample triggers it
**Severity**: Minor
**ID**: BUG-005
**Location**: voice_typing/config.py:694 (surfaced via voice_typing/daemon.py:6865-6869)

**Description**:
Unknown keys inside a known table reach `section_cls(**section)` (config.py:694) and surface as `TypeError: OutputConfig.__init__() got an unexpected keyword argument 'graceful_stop'` — a raw Python traceback naming a dataclass, not the friendly `[section] key ...` format every other config error uses (e.g. `[asr] post_speech_silence_duration must be ...`). `daemon.main()` logs 'failed to load config; exiting' and returns 1 (daemon.py:6865-6869), so under the shipped unit's `Restart=on-failure` a one-key typo becomes a boot crash-loop. Concretely: PRD §4.5's sample config places `graceful_stop = false` under `[output]` while the real key is `[asr].graceful_stop`; copying the PRD sample verbatim (validation Issue 3, filed PRD-side and left unchanged in the fix round) takes the daemon down. Suggested direction: reject unknown keys with a `[section] unknown key 'x' (known: ...)` ValueError, and/or accept `[output].graceful_stop` with a deprecation warning so the documented sample keeps working; the PRD sample still needs the human-owned fix.

**Steps to Reproduce**:
printf '[asr]\nlanguage="en"\n[output]\ngraceful_stop=false\n' > /tmp/c.toml; .venv/bin/python -c "from voice_typing.config import VoiceTypingConfig; VoiceTypingConfig.load('/tmp/c.toml')"  ->  TypeError: OutputConfig.__init__() got an unexpected keyword argument 'graceful_stop'. (Also for any typo key in any table.)

### Issue 5: Vocabulary corrections treat the apostrophe as a word boundary and corrupt contractions
**Severity**: Minor
**ID**: BUG-006
**Location**: voice_typing/vocabulary.py:557-560 (_is_word_char) and 562-608 (correct)

**Description**:
`correct()` defines a word boundary as 'not (str.isalnum() or `_")' (vocabulary.py:557), so `'` is a boundary and the stem inside a contraction counts as a whole word. A rule `won -> one` rewrites "I won't go" to "I one't go"; `don -> do not` rewrites "don't stop" to "do not't stop"; the same applies to `can't`, `isn't`, `we'll`, `he'd` ... for any taught term that matches a contraction stem. PRD §4.11: 'match literal, case-insensitive whole words or phrases, not substrings' — `won` is not a whole word in `won't`, and the output is a user-visible mis-correction of ordinary English that the user never dictated. These are soft, user-taught rules so the blast radius is one entry, but the failure is silent and the common contractions are exactly the short stems people teach. Suggested: treat `'` (U+0027, U+2019) as a word character when it sits between two alphanumerics.

**Steps to Reproduce**:
.venv/bin/python -c "from voice_typing.vocabulary import compile_rules, correct; print(correct(\"I won't go\", compile_rules({'one': ['won']}), right_closed=True)); print(correct(\"don't stop\", compile_rules({'do not': ['don']}), right_closed=True))"  ->  `I one't go` / `do not't stop`.

### Issue 6: Native-protocol FrameReader buffers a newline-less peer without bound (violates the read-then-limit rule)
**Severity**: Minor
**ID**: BUG-007
**Location**: voice_typing/editor_protocol.py:135-155

**Description**:
PRD §4.8.1 B: 'enforce byte limits while reading, before unbounded buffering'. `FrameReader.read_frame_bytes` correctly refuses a frame past MAX_FRAME_BYTES (32768 incl. newline; verified: at-limit accepted, limit+1 rejected with frame-too-large, no phantom empty frame after a runaway), but its recovery path `_drain_runaway` (editor_protocol.py:135-155) keeps doing `buf += chunk` until it finds a newline or EOF with NO cap. A buggy/hostile editor adapter that writes megabytes without a newline grows the daemon's buffer to the stream size before the error is raised. Same-user Unix socket, so low risk; still a bounded-memory invariant the module docstring claims ('never buffers past the cap'). Suggested: discard chunks without accumulating once the cap is exceeded (only scan each chunk for the newline).

**Steps to Reproduce**:
FrameReader(recv) where recv returns 3 MiB of 'z' with no newline then EOF: read_frame_bytes() eventually raises FrameError('frame-too-large') only after the whole stream has been accumulated (buffer grows to stream size).

### Issue 7: No control-byte guard before keystroke injection: ESC/NUL/BEL, zero-width and bidi controls pass through clean() to the typing backends
**Severity**: Minor
**ID**: BUG-008
**Location**: voice_typing/textproc.py:clean (step 1 whitespace join only); voice_typing/typing_backends.py:134-170

**Description**:
`textproc.clean` only normalizes whitespace and applies the min_chars/blocklist gates; C0 controls (\x1b, \x00, \x07), zero-width space and bidi overrides (U+202E/U+202C) are returned verbatim, and `typing_backends.py` (WtypeBackend/YdotoolBackend) applies no filtering before `type_text`. On the system-wide keyboard path a decoded final containing ESC would be typed into the focused window — in a terminal that is an escape sequence, violating the PRD's 'No control bytes ... escape sequences' delivery rule (§4.2sexies R.3) and the §4.7 intent that only cleaned text is typed. Realism is low (faster-whisper does not emit raw control bytes), but the vocabulary path lets a user store such a term (`vocab add` rejects only newlines), and the native editor `final.text` is cleaned by the same function. Defense-in-depth: strip/replace C0/C1 controls and bidi overrides in clean() (and in vocabulary fields).

**Steps to Reproduce**:
.venv/bin/python -c "from voice_typing import textproc as T; from voice_typing.config import FilterConfig; print(repr(T.clean('hello \x1b[31mworld', FilterConfig())), repr(T.clean('nul\x00byte', FilterConfig())), repr(T.clean('zero\u200bwidth', FilterConfig())))"  ->  all three returned unchanged.

## Testing Summary
- Total bugs found: 8
- Critical: 0
- Major: 1
- Minor: 7

## Recommendations
- Update tests/test_voicectl_session.py::test_main_session_none_reply_unchanged to assert the error on stderr with empty stdout (keeps the Issue 2 contract and turns the suite green), and re-run the hermetic sweep to confirm 0 failed.
- Fix the validator harness's C2 `first-arm-write-failure` check so it expects the first arm to SUCCEED with an unwritable state dir (toggle#1 arms, toggle#2 toggles off) instead of expecting a failure+recovery — otherwise every future validation run records a false FAIL against correct behavior.
- In `voicectl vocab list`, validate `--profile` via `store.listing()` BEFORE printing the 'selected profile' header so an unknown profile yields only the error (stdout empty), and add `vocab` to the invalid-command chooser (or append it to the `_COMMANDS`-derived text).
- Make config loading reject unknown keys with the same friendly '[section] ...' ValueError format used for typed errors (and consider accepting the PRD-documented `[output].graceful_stop` with a deprecation warning); the human-owned PRD §4.5 sample still needs the key moved to [asr].
- Treat apostrophes between alphanumerics as word characters in the vocabulary boundary rule so contractions (won't, don't) are not rewritten by stem rules.
- Bound `_drain_runaway` memory (discard chunks instead of accumulating) and add a control-byte/bidi strip in textproc.clean as defense-in-depth before keystroke injection.
- Restart the live systemd unit at a convenient time so the running daemon actually includes the validation fixes (it predates HEAD).


**PRD STRUCTURE INDEX:**
Use these selectors in `prd_selectors` to reference specific sections for each subtask.
Downstream PRP agents will only receive the selected sections, not the full PRD.

```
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
```

**INSTRUCTIONS:**
1.  **Analyze** the PRD above.
2.  **Spawn** subagents immediately to research the current codebase state and external documentation. validate that the PRD is feasible and identify architectural patterns to follow.
3.  **Store** your high-level research findings in the `plan/010_8767744c76e2/bugfix/001_9a5d90494062/architecture/` directory. This is critical: the downstream PRP agents will rely on this documentation to generate implementation plans.
4.  **Decompose** the project into the JSON Backlog format defined in the System Prompt. Ensure your breakdown is grounded in the reality of the research you just performed.
5.  **Populate `prd_selectors`** for each subtask using selectors from the PRD STRUCTURE INDEX. Reference ALL relevant sections.
6.  **CRITICAL: Write the JSON to `./plan/010_8767744c76e2/bugfix/001_9a5d90494062/tasks.json` (current working directory) using your file writing tools.** Do NOT output the JSON to the conversation. Do NOT search for or modify any existing tasks.json files in other directories. Create a NEW file at `./plan/010_8767744c76e2/bugfix/001_9a5d90494062/tasks.json`. The file MUST exist when you are done.

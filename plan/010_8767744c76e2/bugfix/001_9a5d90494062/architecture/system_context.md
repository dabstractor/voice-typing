# System context — bug-fix round 001 (plan 010 validation follow-up)

Repo: `/home/dustin/projects/voice-typing` (Python, `uv` venv at `.venv`). PRD authored at
product HEAD `e061ffa` ("validation fixes: state writes, tail flush, help line"); the repo HEAD is
`4b17f6c` = e061ffa + the bug-report commit only (no product code differs).

Every location below was READ at HEAD and matches the PRD's claim. Nothing here is inferred.

## Layout that matters for this round

| Area | Path | Role |
|---|---|---|
| CLI client | `voice_typing/ctl.py` (1280 lines) | `voicectl`: top-level parser, `parse_argv`, daemon-less `vocab` group, socket commands |
| Config | `voice_typing/config.py` (760) | dataclasses per TOML table; `VoiceTypingConfig.from_toml` / `.load` |
| Daemon | `voice_typing/daemon.py` (6931) | `main()` config-load gate (~6861-6869); `on_final` calls `textproc.clean` at 2308 and 4184 |
| Vocabulary | `voice_typing/vocabulary.py` (649) | store (`add/remove/use/listing/selection`), field validation (~150-156), `correct()` engine (557-608) |
| Text cleaning | `voice_typing/textproc.py` (174) | `clean()` (PRD §4.7), `apply_streaming_guards()` |
| Streaming | `voice_typing/streaming.py` | `on_partial` (606), `commit` (842), the `type_text` choke point (~1023-1045) |
| Native protocol | `voice_typing/editor_protocol.py` (925) | `MAX_FRAME_BYTES` (32768), `FrameReader` (read_frame_bytes 110-133, `_drain_runaway` 135-155) |
| Injection | `voice_typing/typing_backends.py` (412) | six `type_text` impls (111, 134, 162, 198, 224, 330); WtypeBackend 131, YdotoolBackend ~158 — NO filtering before injection |
| Tests | `tests/` | hermetic suite = `tests/` minus `test_feed_audio.py` / `test_streaming.py` (real-GPU) |
| Validator harness | `plan/010_8767744c76e2/validate.sh` (1025, git-tracked) | the C2 check at lines 886-898; a byte-identical snapshot exists at `plan/010_8767744c76e2/validation/validate.sh` |

No `docs/` directory exists at the repo root. User-facing documentation = `README.md` (plus
`integrations/*/README.md` for the adapters). `PRD.md` is the human-owned spec — NEVER edit it.

## Verified bug map (PRD ID → code fact)

### BUG-001 (Major) — stale test, suite RED at HEAD
- `tests/test_voicectl_session.py::test_main_session_none_reply_unchanged` (lines 288-299):
  `out = capsys.readouterr().out; assert out == 'error: no completed session yet\n'`.
- Product at `voice_typing/ctl.py` ~1246-1253: `if cmd == "session" and code != 0:
  print(text, file=sys.stderr); return code` (the intended Issue 2 fix — stdout stays pure).
- The two sibling tests in the SAME file already use the right pattern:
  `test_main_session_oversized_reply...` and `test_main_session_incomplete_reply_fails_clean` do
  `out, err = capsys.readouterr(); assert out == ""; assert "<fixed words>" in err`.
  → The fix is to make (c) match (a)/(b): `out == ""`, `"no completed session yet" in err`.
  Nothing in `ctl.py` changes.

### Validator harness C2 — stale PASS condition (Overview + Recommendations, not a numbered issue)
- `plan/010_8767744c76e2/validate.sh` 886-898: `sandbox c2; boot c2; chmod 555 "$RUN/voice-typing"`;
  `toggle` #1 → `rc`, `ph1`; `chmod 755`; `toggle` #2 → `rc2`, `ph2`, `lit2=$(st '.listening')`;
  PASS iff `rc2 -eq 0 && lit2 = "true"`.
- With the Issue 1 fix, toggle#1 now SUCCEEDS (arms, `listening: on`) despite the unwritable state
  dir, so toggle#2 legitimately toggles OFF → `lit2=false` → false FAIL.
- Correct expectation: toggle#1 `rc=0` and the daemon reports listening/armed after it (state
  written or not, the arm works), daemon still healthy, no Traceback in `$SCRATCH/c2/daemon.log`;
  toggle#2 `rc=0` and listening `false` (a clean toggle-off). The check's `bad` text (which still
  describes the OLD wedge symptom) must be rewritten to describe the new failure mode.
- No template for this check exists anywhere outside `plan/` (grep over the repo excluding
  `plan/`, `.git`, `.venv`, `node_modules`, `.pi` finds nothing) — the fix target is the tracked
  `plan/010_8767744c76e2/validate.sh`. The `validation/validate.sh` copy is a run snapshot.
- Harness mechanics (delegate-verified): self-contained bash (`set -u -o pipefail`), derives
  `ROOT` from its own location and REQUIRES `$ROOT/.venv` → it only runs from a checkout root
  (hence "from a scratch copy"). Invoke `VALIDATE_PHASES="e2e" bash validate.sh` (default
  phases `static unit ci cli e2e`); header says the caller owns an outer backstop ≥ 2400 s.
  Each check is `ok|bad|skip|info <phase> <id> "detail"` → stdout + `$SCRATCH/results.tsv`
  (`$SCRATCH = mktemp -d /tmp/vt-validate.XXXXXX`, tmpfs); an EXIT trap kills `$PIDS` and removes
  `$SCRATCH`; final line `VALIDATION RESULT: N failed, P passed, S skipped, I info`, exit code
  = `[ N -eq 0 ]`; e2e with < 50 rows is itself a FAIL (`e2e-incomplete`). Daemon logs are capped
  (`VT_E2E_LOG_CAP` 256 KiB). Any re-run must follow AGENTS.md: stop the systemd unit first, two
  timeouts (inner `timeout`, outer bash-tool timeout well above the 2400 s), never foreground,
  teardown verified afterwards.
- IMPORTANT for the rewrite: `lit2` is `jq -r '.listening' "$STATE"` — read from the STATE
  FILE, not from `voicectl status`. toggle#1 (dir unwritable) cannot persist state, so the
  post-arm assertion must use the toggle#1 reply (`out` carries `listening: on`) and/or `ph1`
  from `status` (the daemon's live view), while toggle#2 runs with the dir writable and so IS
  persisted (`lit2` = `false` after a clean toggle-off).
- Canonical artifact = `plan/010_8767744c76e2/validate.sh` (named by
  `plan/010_8767744c76e2/validation_report.md:3-4`). `validation/validate.sh` is a byte-equal
  snapshot of the validation run — leave it untouched. Both are git-tracked (the header's
  "validator-owned; temporary" is stale). The original wedge the check was written against is
  described at `validation_report.md:36-42` (rc=1 "daemon closed the connection without
  replying", phase stuck `loading`, later toggles hang to rc=124, zero tracebacks).
- No template for this check exists anywhere outside `plan/` (grep over the repo excluding
  `plan/`, `.git`, `.venv`, `node_modules`, `.pi` finds nothing).

### BUG-002 — `vocab list --profile nope` prints the selected profile's header first
- `voice_typing/ctl.py` `_run_vocab` list branch (~863-864):
  `print(f"selected profile: {store.selection()}")` THEN `rows = store.listing(sub.profile)`.
- `vocabulary.py:374-386` `listing()` raises `VocabularyError("unknown_profile", ...)` for an
  unknown explicit profile; `selection()` (370) returns the SAVED selection — a different profile.
- Fix = compute `rows = store.listing(sub.profile)` BEFORE the first `print`, so the `except
  VocabularyError` at the bottom yields stderr-only + rc=1 (same as `vocab use nope`).

### BUG-003 — invalid-command chooser omits `vocab`
- `ctl.py:111` `_COMMANDS` = 13 names, no `vocab`. Chooser text at ~1044-1052 is
  `', '.join(_COMMANDS)` in BOTH the `a command is required` and the `invalid command` branches.
- CONSTRAINT: the comment block at ~795-801 says `vocab` is *deliberately* NOT in `_COMMANDS`
  because pinned tests hold that tuple exact — `tests/test_voicectl.py:517`
  (`set(ctl._COMMANDS) == commands`) and `:548` (`ctl._COMMANDS == (...)`).
  → Fix must build the chooser TEXT from `(*_COMMANDS, "vocab")` (14 names, matching the
  `--help` usage line at ~699-708 which already says 14 incl. `vocab`). Do NOT edit `_COMMANDS`.
- No test pins the exact chooser string (grep `choose from` in `tests/` → nothing), so adding the
  name breaks nothing; add a test that asserts `vocab` is in both hints and the count is 14.

### BUG-004 — argparse usage errors print the usage block twice
- `ctl.py:749-757` `parse_argv`: argparse has already written usage + `error:` to stderr before
  `SystemExit(2)`; the handler then prints `parser.format_usage()` AGAIN plus the fixed line
  `voicectl: usage error (exit 64; exit 2 is reserved for daemon-not-running)`.
- `parse_argv` is SHARED by the top-level parser and the `vocab` sub-parser (`_run_vocab`), so one
  fix covers `voicectl --bogus`, `voicectl start extra1 extra2`, `voicectl vocab`, etc.
- CONSTRAINT: pinned tests `tests/test_voicectl.py:1151,1162,1166,1207` assert the
  `usage error (exit 64` / `reserved for daemon-not-running` line is present on stderr with
  stdout empty — keep that line; only drop the duplicate `format_usage()` and fix the docstring
  ("print the usage + a fixed line" → argparse already printed the usage).
- Edge to decide in-task: `--help` (`SystemExit(0)`) must keep propagating (code != 2 → re-raise).

### BUG-005 — unknown config key → raw dataclass `TypeError` → boot crash-loop
- `config.py:694` `_overlay`: `return section_cls(**section)` → raw
  `TypeError: OutputConfig.__init__() got an unexpected keyword argument 'graceful_stop'`.
  Unknown top-level TABLES raise a raw `TypeError` too (~677-683).
- `daemon.py:6865-6869`: `except Exception: _setup_logging("INFO");
  logger.exception("failed to load config; exiting"); return 1` — under `Restart=on-failure`
  this is a crash-loop with a traceback in journald. The daemon catches EVERYTHING, so changing
  the exception type is safe daemon-side; the friendly message just needs to reach the log.
- CONSTRAINT: `tests/test_config.py:139-146` pin `pytest.raises(TypeError)` for an unknown key AND
  an unknown table ("A typo'd key must surface as a loud TypeError"). Those two tests must move to
  the new exception type with the new message. Wrong-TYPED values keep raising `TypeError`
  (`test_config.py:162-171`) — do not touch that contract.
- `[output].graceful_stop`: the real key is `[asr].graceful_stop`; PRD.md §4.5's sample puts it
  under `[output]` (human-owned spec gap, validation Issue 3 — NOT ours to edit). The PRD
  suggests accepting it as a deprecated alias with a warning so the documented sample keeps
  working. That alias must be carved out BEFORE the unknown-key gate rejects it.
- `config.toml` at the repo root is the shipped default config — check its comments when touching
  key docs; never change its values.

### BUG-006 — apostrophe treated as a word boundary (contractions corrupted)
- `vocabulary.py:557-560` `_is_word_char(ch) = ch.isalnum() or ch == "_"`; `correct()` (562-608)
  checks the left neighbour `text[idx[pos-1]]` and right neighbour `text[idx[end]]` with it.
- Fix per PRD: `'` (U+0027) and `’` (U+2019) count as a word char WHEN sandwiched between two
  alphanumerics. Both boundary checks need the neighbour-of-neighbour (left: `idx[pos-2]`;
  right: `idx[end+1]`), guarded by the folded-index map (`_fold_map`, 541-554) and text
  start/end. `right_closed` semantics (hold at text end for a live partial) must not change.
- Docstrings that state the OLD rule must be updated in the same change: `correct()` ("Boundary =
  text start/end or a char that is not (str.isalnum() or '_')") and `_is_word_char`.
- `pending_tail_start` (610+) reuses the same boundary logic — re-verify its hold path with a
  contraction at the tail (PRD context note (d) about its casefolded-length miss path is latent,
  NOT in scope). Tests live in `tests/test_vocabulary_correct.py`.
- Related but out of scope (recorded, not planned): `textproc._begins_preferred_term` uses the
  same alnum|`_` boundary for streaming casing guards.

### BUG-007 — `FrameReader._drain_runaway` buffers a newline-less peer without bound
- `editor_protocol.py:135-155`: `while True: i = buf.find(b"\n") ... chunk = self._recv(...);
  buf += chunk` — no cap; the buffer grows to the stream size before `frame-too-large`.
- `read_frame_bytes` itself is correct (cap check at 124-127 before each recv).
- Fix: once in drain mode, do NOT accumulate — scan only the fresh `chunk` for `\n`; keep
  `self._unread = chunk[i+1:]` on a hit (preserves the resync seam that prevents the phantom
  empty frame); on EOF/OSError clear `_unread` as today. Module docstring already promises
  "never buffers past the cap" — make it true. Tests: `tests/test_editor_protocol.py` (the
  existing runaway-resync test is the regression guard — it must still pass).

### BUG-008 — no control-byte guard before keystroke injection
- `textproc.clean` step 1 is only `" ".join(text.split())` — `str.split()` does not treat
  ESC/NUL/BEL, U+200B, U+202E/U+202C as whitespace, so they pass verbatim.
- `clean()` is called ONLY on the final paths (`daemon.py:2308`, `:4184`). VERIFIED GAP:
  streaming partials (`streaming.py:on_partial` → `apply_streaming_guards` at ~1023 →
  `_backend.type_text` at ~1045) NEVER pass through `clean()` — a sanitizer added to `clean()`
  alone would leave live STREAM-mode partials uncovered.
- `typing_backends.py` applies no filtering in any `type_text`.
- `vocabulary.py:150-154` field validation rejects only `\n` / `\r` (`invalid_term`), so a user
  can store a term carrying controls.
- Design: ONE pure sanitizer + ONE predicate in `textproc.py` (C0/C1 controls except the
  whitespace that step 1 already collapses; zero-width U+200B-U+200D, U+2060, U+FEFF; bidi
  U+202A-U+202E, U+2066-U+2069). Apply at (1) `clean()`, (2) the streaming choke point, and use
  the predicate in (3) vocabulary field validation (REJECT with `invalid_term`, never silently
  strip a user-taught term).

## Out of scope / human-owned (do not plan as code tasks)
- PRD.md §4.5 sample config key placement (`[output].graceful_stop`) — spec file, human-owned.
- Restarting the live systemd unit so the running daemon includes e061ffa — an ops action "at a
  convenient time"; the implementing agent must NOT restart the user's daemon unasked.
- Validation Issues 3/5/6 from the previous round (deferred by the PRD's Overview).
- Context note (d) `pending_tail_start` casefolded-length miss path — latent, harmless.

## Test-running discipline (AGENTS.md — binding)
- Hermetic sweep: `timeout 280 .venv/bin/python -m pytest tests/ -q --tb=line -p no:cacheprovider
  --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py` (≈127 s at HEAD:
  1 failed / 1992 passed / 3 skipped — the 1 failure is BUG-001). bash-tool timeout ≥ 320.
- Single files while iterating: `timeout 120 .venv/bin/python -m pytest tests/<file> -q`.
- Adapters: `cd integrations/pi && timeout 300 npm test` (312 pass / 3 skip / 0 fail),
  `tsc --noEmit`; `integrations/neovim tests/run.sh` ALL GREEN.
- NEVER run `voice-typing-daemon` / `launch_daemon.sh` in the foreground; `voicectl` only under
  `timeout 30`; do NOT run `test_idle_and_gpu.sh` / `e2e_virtual_mic.sh` (rebinds the global
  default audio source) — none of these bugs need them.
- Every scratch file under `/tmp` (tmpfs = RAM) must be bounded and torn down.

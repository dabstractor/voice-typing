# PRP — P1.M2.T2.S1: Build both chooser hints from `(*_COMMANDS, "vocab")` (BUG-003)

**Plan:** `plan/010_8767744c76e2/bugfix/001_9a5d90494062` · **Parent:** P1.M2.T2 (Invalid-command chooser includes vocab) · **PRD:** §4.8 (voicectl usage errors → exit 64; `--help` is the README's generated source of truth) · **Sibling contracts:** parallel **P1.M2.T1.S1** (BUG-002) edits only `_run_vocab`'s list branch (~:863-864) — disjoint; **P1.M2.T3.S1** (BUG-004) will edit `parse_argv` (~:749-757) — untouched here.

---

## Goal

**Feature Goal**: Close BUG-003: both runtime chooser hints — `voicectl: invalid command '…'; choose from …` and `voicectl: a command is required; choose from …` — are built from `', '.join(_COMMANDS)`, a 13-name tuple that **deliberately excludes** the daemon-less `vocab` group, while `--help`'s `cmd` usage line advertises **14** commands including `vocab`. A user who mistypes the vocab verb (`voicectl vocb list`) is shown a chooser that does not contain the command they need. Introduce ONE chooser tuple `_CHOOSER = (*_COMMANDS, "vocab")` next to `_COMMANDS` and use it at BOTH print sites, so each hint lists the same 14 names as `--help`, ending with `vocab`. `_COMMANDS` is **NOT modified** (pinned exact by tests); rc=64 and stderr are unchanged.

**Deliverable** (2 files; TDD):
1. `voice_typing/ctl.py` — module-level `_CHOOSER: tuple[str, ...] = (*_COMMANDS, "vocab")` immediately after `_COMMANDS` (:111-125) with a comment; `', '.join(_CHOOSER)` at both chooser print sites (:1049 `a command is required`, :1054 `invalid command`). Nothing else.
2. `tests/test_voicectl.py` — 4 additive tests: invalid-command chooser lists all 14 incl. `vocab` (rc 64, stdout empty, stderr ends with `vocab`); missing-command hint likewise; chooser == the `--help` `cmd` usage-line names (drift guard); `_COMMANDS` unchanged (13, no `vocab`) + `_CHOOSER` shape (14, last `vocab`).

**Success Definition**:
- (a) `ctl.main(["frobnicate"]) == 64`, stdout `""`, stderr contains `invalid command 'frobnicate'` and a `choose from` list of EXACTLY 14 comma-separated names, every one of `(*_COMMANDS, "vocab")`, ending with `vocab`.
- (b) `ctl.main([]) == 64`, stdout `""`, stderr contains `a command is required` + the same 14-name list ending with `vocab`.
- (c) `ctl._COMMANDS` is byte-identical to today (13 names, no `vocab`); `ctl._CHOOSER == (*ctl._COMMANDS, "vocab")`; the pinned tests `tests/test_voicectl.py:496, :517, :531, :548` pass UNEDITED.
- (d) Field check: `XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl frobnicate; echo $?` → 64 with `vocab` in the chooser (was 13 names without it).
- (e) `timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py -q` → 0 failed; `git status --short` shows only `voice_typing/ctl.py` + `tests/test_voicectl.py` changed (compare against a pre-run baseline — the working tree carries pipeline state and the parallel S1's edits that must be left alone).

**Confidence Score**: 10/10 — the bug is reproduced live (13 vs 14), both print sites and `_COMMANDS` are pinned by line, the exact-tuple tests that forbid touching `_COMMANDS` are quoted, the `(*_COMMANDS, "vocab")` expression already exists in the file's own :531 test (generalized, not invented), no existing test pins the chooser string (grep-verified), and the fix was APPLIED AND VERIFIED on a scratch copy (14-name hints, rc 64, empty stdout, 103 passed incl. the three unedited pins).

---

## User Persona

**Target User**: the operator typing a `voicectl` command at the shell.

**Use Case**: The operator runs `voicectl vocb list` (typo). Today the reply lists 13 commands — none of them `vocab` — so the obvious correction is invisible; `--help` would have shown it.

**Pain Points Addressed**: the chooser (the one surface shown exactly when the user is confused about command names) omitting a documented command.

## Why

- **`--help` is the documented source of truth** (README: "voicectl --help is the generated source of truth"); the runtime hints contradict it (14 vs 13).
- **`vocab` is excluded from `_COMMANDS` for a good reason** — the vocab group is daemon-less and intercepted in `main()` before `_COMMANDS` is consulted, and the pinned tests hold the tuple exact. A separate chooser tuple adds the name to the hints without weakening that contract or the interception.
- **One source for both hints**: today two independent f-strings each `join(_COMMANDS)`; a single `_CHOOSER` guarantees the two hints (and, via a drift test, the help line) can never diverge again.
- **Tiny, additive, parallel-safe**: one constant + two token swaps; disjoint from the parallel S1 (`_run_vocab`) and S3 (`parse_argv`) regions.

## What

Add `_CHOOSER = (*_COMMANDS, "vocab")` after `_COMMANDS`; replace `', '.join(_COMMANDS)` with `', '.join(_CHOOSER)` at the two chooser print sites; add 4 tests. `_COMMANDS`, the `cmd not in _COMMANDS` gate, the alias map, the vocab interception, `--help`, and `parse_argv` are untouched.

### Success Criteria

- [ ] `_CHOOSER` exists at module level right after `_COMMANDS`; both chooser hints use it.
- [ ] Both hints list exactly 14 names ending with `vocab`; rc 64; stderr; stdout empty.
- [ ] `_COMMANDS` unchanged (13, no `vocab`); tests :496/:517/:531/:548 green unedited.
- [ ] New tests: both hints, the help-line drift guard (order-insensitive set/membership compare), the `_COMMANDS`/`_CHOOSER` shape pins.
- [ ] Only `voice_typing/ctl.py` + `tests/test_voicectl.py` change vs the pre-run baseline.

## All Needed Context

### Context Completeness Check

_Pass._ The bug is reproduced live with the exact 13-name output and the 14-name help line (research §1); the root cause and both print sites are pinned by line (research §2); the three tests that forbid touching `_COMMANDS` are quoted with their line numbers and verified green (research §3); the fix is specified verbatim (research §4); the tests mirror the file's existing usage-error idiom with the env/mock recipe (research §5); the parallel/sibling boundaries are drawn (research §6).

### Documentation & References

```yaml
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M2T2S1/research/bug003_chooser_vocab.md
  why: "§1 live repro (13-name chooser vs 14-name --help). §2 root cause: _COMMANDS :111-125 excludes vocab
        (daemon-less, intercepted at :1036 before the gate); both hints join(_COMMANDS) at :1049/:1054.
        §3 the pinned tests (:496 set-equality, :548 EXACT tuple, :531 already iterates (*_COMMANDS,'vocab')).
        §4 the verbatim fix. §5 the 4 tests + the XDG_RUNTIME_DIR=/nonexistent idiom. §6 scope. §7 commands."
  section: "ALL load-bearing. §2 (sites), §3 (do-not-touch pins), §4 (fix), §5 (tests) are the core."
- file: voice_typing/ctl.py
  why: "The file being edited. _COMMANDS :111-125 (13 names, trailing comment) → insert _CHOOSER right after.
        The vocab interception :1036 (`if argv and argv[0] == 'vocab': return _run_vocab(...)`, comment :1026-1035)
        — why vocab is NOT in _COMMANDS and never reaches the gate. The gate `if cmd not in _COMMANDS` :1046 and
        the two print sites :1049 (`a command is required`) and :1054 (`invalid command`), each followed by
        `return _EX_USAGE`. --help cmd positional :699-710 (14 names incl. vocab — the source of truth)."
  critical: "Edit ONLY: insert the constant after :125, and swap the two join() arguments. Do NOT touch _COMMANDS,
             the :1046 gate, :1036 interception, --help, parse_argv (:749-757, S3's), or _run_vocab (:863-864, S1's)."
- file: tests/test_voicectl.py
  why: "Pins that must stay green UNEDITED: :496 test_help_surfaces_list_all_commands (set(_COMMANDS) == 13),
        :531 test_help_cmd_usage_line_lists_all_14_commands (membership loop `for name in (*_COMMANDS,'vocab'):
        assert name in usage_help` — copy THIS order-insensitive style for the drift guard), :548
        test_cancel_in_commands_docstring_and_epilog (EXACT 13-tuple). Idiom to mirror: in-process
        `ctl.main([...]) == 64` (:77 has no mock at all; the exit-code tests :1144-1169 use
        `monkeypatch.delenv('XDG_RUNTIME_DIR', raising=False)` — the file's actual idiom; `setenv(...,
        '/nonexistent')` is equally fine)."
  critical: "No existing test pins the chooser string (grep-verified) — the new tests are purely additive. Do NOT
             edit the three pins. The help line's ORDER differs from _COMMANDS — compare sets/membership only."
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M2T1S1/PRP.md
  why: "The parallel item (BUG-002): swaps two lines in _run_vocab's list branch (~:863-864) + 2 additive tests.
        Disjoint region of ctl.py — no merge conflict with the _COMMANDS neighborhood or the :1049/:1054 sites."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/ctl.py          # EDIT: +_CHOOSER after _COMMANDS (:111-125); join(_CHOOSER) at :1049 and :1054.
tests/test_voicectl.py       # EDIT: +4 additive tests; the :496/:531/:548 pins UNEDITED.
# README.md — untouched (already documents the full list). ctl.py _run_vocab — parallel S1's. parse_argv — S3's.
```

### Known Gotchas

```python
# CRITICAL #1 — DO NOT MODIFY _COMMANDS. tests/test_voicectl.py:548 asserts the EXACT 13-tuple and :496 asserts
#   set(_COMMANDS) == 13 names. `vocab` is excluded BY DESIGN (daemon-less; intercepted at :1036 before the gate).
#   Add a SEPARATE `_CHOOSER`; never append to _COMMANDS.
#   INSERTION ANCHOR: the tuple's trailing comment is THREE lines (:125-:127); insert AFTER :127
#   (`# (P1.M1.T5.S2, PRD §4.8.1 C)`), NOT after the `)` at :125 — an edit anchored on :125 alone won't match
#   (QA-verified) and the constant silently never lands.
# CRITICAL #2 — BOTH SITES, ONE SOURCE. Replace join(_COMMANDS) at :1049 ('a command is required') AND :1054
#   ('invalid command'). Two independent f-strings are how the hints drifted from --help in the first place;
#   the single _CHOOSER (plus the drift test) is the fix, not just adding 'vocab' to two strings.
# CRITICAL #3 — THE GATE STAYS `cmd not in _COMMANDS`. The :1046 membership check, the alias remap just above it,
#   and the :1036 vocab interception are UNTOUCHED. `vocab` never reaches the gate (intercepted first), so the
#   chooser merely ADVERTISES it; no routing/exit-code change.
# CRITICAL #4 — RC=64 + STDERR + EMPTY STDOUT are the contract. Both sites already `return _EX_USAGE` and print to
#   sys.stderr; keep them. The new tests assert out == "" (a hint on stdout would pollute scripts).
# CRITICAL #5 — SCOPE: do NOT touch parse_argv (~:749-757 — P1.M2.T3.S1 / BUG-004 removes its redundant
#   format_usage()), _run_vocab (~:863-864 — the parallel P1.M2.T1.S1), --help text, or README. Only the constant
#   insertion + the two join swaps + additive tests.
# CRITICAL #6 — WORKING-TREE STATE: the tree carries pipeline state (tasks.json, plan/* dirs) and possibly the
#   parallel S1's ctl.py/test edits. Scope the change check to a PRE-RUN BASELINE (`git status --short` before
#   editing, compare after); never revert/stash/checkout anything pre-existing.
# CRITICAL #7 — AGENTS.md: `timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py -q` (bash ≥180) and the
#   field check under `timeout 30`. XDG_RUNTIME_DIR=/nonexistent → no socket is ever touched. Full paths.
```

## Implementation Blueprint

### Data models and structure

None. One new module-level `tuple[str, ...]` constant derived from the existing `_COMMANDS`.

### Implementation Tasks (ordered; TDD — tests RED first)

```yaml
Task 0: BASELINE — `git status --short > /tmp/chooser_baseline.txt` (Critical #6).

Task 1: EDIT tests/test_voicectl.py — the 4 additive tests (RED)
  - invalid-command hint: rc 64, out "", err has 'invalid command' + all 14 names, ends with 'vocab'
  - missing-command hint: rc 64, out "", err has 'a command is required' + same 14/ends-with-vocab
  - drift guard (ORDER-INSENSITIVE — the help line lists a DIFFERENT order than _COMMANDS and ends
    with `vocab (14 commands; …)`): parse `cmd_action.help`, split on ' | ', strip each segment from
    ' (' onward, then assert `set(names) == set(ctl._CHOOSER)` — or simply mirror the membership style
    of tests/test_voicectl.py:531-539 (`for name in ctl._CHOOSER: assert name in usage_help`).
    NEVER compare order or split naively on the raw string — that would fail against a CORRECT
    implementation and tempt an edit to _COMMANDS or the help line (both forbidden).
  - shape pins: len(_COMMANDS)==13 and 'vocab' not in _COMMANDS; _CHOOSER == (*_COMMANDS,'vocab'); _CHOOSER[-1]=='vocab'
  - Mocking: EITHER `monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)` (the file's ACTUAL idiom, 7×)
    OR `monkeypatch.setenv("XDG_RUNTIME_DIR", "/nonexistent")` — both are fine; neither is reached
    (both chooser paths return at the :1046 gate before any socket resolution; verified live rc=64).

Task 2: EDIT voice_typing/ctl.py — the constant + the two swaps (GREEN)
  - Insert `_CHOOSER: tuple[str, ...] = (*_COMMANDS, "vocab")` with the BUG-003 comment **AFTER the
    `_COMMANDS` tuple's FULL trailing comment block** — the block spans THREE lines (:125 `)  # Rev 2 single-mode
    …`; :126 `# 'session' = R.6 …`; :127 `# (P1.M1.T5.S2, PRD §4.8.1 C)`). The exact anchor is the :127 line
    `# (P1.M1.T5.S2, PRD §4.8.1 C)` (contains `§`); insert the constant on the line AFTER it. **QA-VERIFIED TRAP:**
    anchoring on the `)` line (:125) alone does NOT match — the comment continues for two more lines; a patch
    that assumes the tuple ends at :125 silently never lands.
  - :1049 and :1054: `', '.join(_COMMANDS)` → `', '.join(_CHOOSER)` (verbatim in Patterns). Exactly TWO `choose from
    {', '.join(_COMMANDS)}` occurrences exist — assert `count == 2` before replacing.

Task 3: VALIDATE — the file suite green (incl. the 3 untouched pins); field check → 64 with vocab;
  change set == the 2 files vs the baseline.
```

### Implementation Patterns & Key Details

```python
# (1) The constant — immediately after the _COMMANDS tuple (ctl.py, after :125):
# BUG-003 (P1.M2.T2.S1): the runtime chooser hints list the SAME 14 commands as --help's
# usage line. `vocab` is the daemon-less group (intercepted in main() BEFORE _COMMANDS is
# consulted), so it is NOT in _COMMANDS — which the pinned tests hold exact — but a user who
# mistypes the vocab verb must still be shown it. Single source for BOTH hints.
_CHOOSER: tuple[str, ...] = (*_COMMANDS, "vocab")

# (2) The two swaps (only the join argument changes; rc/stderr/flow verbatim):
    if cmd not in _COMMANDS:  # missing (None) or unknown string -> usage error   ← UNTOUCHED
        if cmd is None:
            print(
                f"voicectl: a command is required; choose from {', '.join(_CHOOSER)}",
                file=sys.stderr,
            )
        else:
            print(
                f"voicectl: invalid command {cmd!r}; choose from {', '.join(_CHOOSER)}",
                file=sys.stderr,
            )
        return _EX_USAGE

# (3) Test core (tests/test_voicectl.py). Mocking: delenv OR setenv — both fine, neither reached:
def test_invalid_command_chooser_lists_all_14_including_vocab(monkeypatch, capsys):
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)      # the file's actual idiom (no socket touched)
    assert ctl.main(["frobnicate"]) == 64
    out, err = capsys.readouterr()
    assert out == ""
    assert "invalid command 'frobnicate'" in err
    names = err.split("choose from ", 1)[1].strip().split(", ")        # the HINT is ordered → exact list is right HERE
    assert names == [*ctl._COMMANDS, "vocab"] and len(names) == 14 and names[-1] == "vocab"

# the help-line drift guard is ORDER-INSENSITIVE (the help line's order differs from _COMMANDS):
def test_chooser_matches_help_usage_line():
    usage_help = next(a for a in ctl._build_parser()._actions if a.dest == "cmd").help or ""
    assert all(name in usage_help for name in ctl._CHOOSER)          # mirror :531-539's membership style
```

### Integration Points

```yaml
CLI (no new command/flag; no routing change):
  - hints: "both chooser strings list 14 names = _COMMANDS + 'vocab' (== --help's cmd usage line)"
  - unchanged: "rc 64; stderr; stdout empty; the cmd-not-in-_COMMANDS gate; the :1036 vocab interception; aliases"
CONSTANT:
  - ctl._CHOOSER: "(*_COMMANDS, 'vocab') — the single source for both hints"
DOCS: none (README.md:51 already documents the full list; the stderr text is not documented verbatim)
```

## Validation Loop

### Level 1–2 (the gate)

```bash
cd /home/dustin/projects/voice-typing
git status --short > /tmp/chooser_baseline.txt                                          # pre-run baseline
timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py -q                        # 0 failed (bash ≥180)
timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py -q -k "help_surfaces or usage_line_lists or cancel_in_commands"   # the 3 pins, unedited
# Optional: /home/dustin/.local/bin/ruff check voice_typing/ctl.py tests/test_voicectl.py
```

### Level 3 (field check — the exact reproduction, now fixed)

```bash
cd /home/dustin/projects/voice-typing
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl frobnicate; echo $?   # → 64; chooser ends with 'vocab' (14 names)
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl; echo $?               # → 64; 'a command is required' + 14 names
timeout 30 .venv/bin/voicectl --help | grep -c 'start-stream | vocab'               # → 1 (pins the cmd usage line only; unchanged)
# NOTE: an unscoped `grep -c vocab` on --help returns 9 (the epilog mentions vocab on 8 further lines, ctl.py:664-679) — not a change signal.
```

### Level 4 (scope guard — vs the pre-run baseline, never "diff empty")

```bash
cd /home/dustin/projects/voice-typing
git status --short | diff /tmp/chooser_baseline.txt - | grep '^[<>]'               # expect ONLY ctl.py and test_voicectl.py deltas
# (pre-existing pipeline state — tasks.json, plan/* dirs, the parallel S1's edits — is NOT yours: leave it alone)
```

## Final Validation Checklist

### Technical Validation
- [ ] `tests/test_voicectl.py` green under `timeout 120`; the :496/:531/:548 pins pass UNEDITED.
- [ ] Field check: `frobnicate` → 64, 14-name chooser ending `vocab`; no-command → 64 likewise; `--help`'s cmd usage line unchanged (`grep -c 'start-stream | vocab'` → 1).
- [ ] Change set vs the baseline == `voice_typing/ctl.py` + `tests/test_voicectl.py` only.

### Feature Validation
- [ ] Both hints list exactly 14 names = `(*_COMMANDS, "vocab")`, ending with `vocab`; stdout empty; stderr; rc 64.
- [ ] `_COMMANDS` unchanged (13, no `vocab`); `_CHOOSER == (*_COMMANDS, "vocab")`.
- [ ] Chooser names match the `--help` `cmd` usage-line names as a SET (order-insensitive; drift guard test).

### Code Quality Validation
- [ ] One constant, two token swaps; no gate/interception/alias/help/parse_argv/_run_vocab changes.
- [ ] No README edit; no new command/flag; additive tests only.

### Documentation & Deployment
- [ ] The `_CHOOSER` comment explains why `vocab` is outside `_COMMANDS` yet in the hints.
- [ ] No new env vars/keys.

---

## Anti-Patterns to Avoid

- ❌ Don't append `vocab` to `_COMMANDS` — three pinned tests hold it exact, and the vocab group is intercepted before the gate (Critical #1).
- ❌ Don't fix only one of the two hints, or hardcode `'vocab'` into two separate strings — one `_CHOOSER` source for both (Critical #2).
- ❌ Don't change the `cmd not in _COMMANDS` gate, the :1036 interception, rc, or the stderr stream (Critical #3/#4).
- ❌ Don't touch `parse_argv`, `_run_vocab`, `--help`, or README (Critical #5).
- ❌ Don't compare the chooser against the `--help` usage line in ORDER or by a naive split — the help line's order differs and its last segment carries a parenthetical; compare as a set / membership only (never edit `_COMMANDS` or the help line to force a match).
- ❌ Don't use an unscoped `grep -c vocab` on `--help` as a change signal (it returns 9 at HEAD) — pin the cmd usage line with `grep -c 'start-stream | vocab'` (→ 1).
- ❌ Don't use an "empty diff" scope check or revert pre-existing tree state — compare against the pre-run baseline (Critical #6).
- ❌ Don't run un-timed commands or touch a real socket (`XDG_RUNTIME_DIR=/nonexistent`) (Critical #7).

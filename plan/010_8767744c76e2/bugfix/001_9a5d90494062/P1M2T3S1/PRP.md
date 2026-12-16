# PRP — P1.M2.T3.S1: Remove the redundant `format_usage()` in `parse_argv`

## Goal

**Feature Goal**: Close BUG-004 — every argparse-level usage error currently prints the usage
block TWICE (argparse writes `usage:` + `error:` before raising `SystemExit(2)`, then
`parse_argv` prints `parser.format_usage()` again). Make it print **once**: argparse's usage block,
argparse's `error:` line, then the fixed exit-64 line; rc=64; stdout empty. Keep the 64-vs-2
distinction and `--help`'s exit 0.

**Deliverable** (1 source edit + ~5 tests; no new files):
- `voice_typing/ctl.py` `parse_argv` (@741-759): delete the `print(parser.format_usage(), end="",
  file=sys.stderr)` line; keep the fixed line, `return None`, the `if e.code == 2` guard and the
  re-`raise`; update the docstring.
- `tests/test_voicectl.py`: add tests asserting exactly ONE `usage:` line for `--bogus`, an extra
  positional, and the two sub-parser paths (`vocab`, `vocab add --instead-of X`); pin `--help` → 0.

**Success Definition**:
- (a) `XDG_RUNTIME_DIR=/nonexistent .venv/bin/voicectl --bogus 2>&1 | grep -c '^usage:'` → `1`; rc=64.
- (b) Same single-usage behavior for `voicectl start extra1 extra2`, `voicectl vocab`,
  `voicectl vocab add --instead-of X` (sub-parser shares `parse_argv`).
- (c) Existing pinned tests (`usage error (exit 64`, `reserved for daemon-not-running`, stdout
  empty) still pass; `--help` still exits 0.
- (d) `timeout 300 .venv/bin/python -m pytest tests/test_voicectl.py -q` → 0 failed.

## User Persona

**Target User**: anyone who mistypes a `voicectl` flag/command (the most common mistake).
**Use Case**: `voicectl --bogus` → one usage block + one error line + the exit-64 hint.
**Pain Points Addressed**: doubled stderr noise that reads like two failures.

## Why

- Bug-hunt Issue 3 (BUG-004, Minor): cosmetic but hits the most common user error on both the
  top-level parser and the vocab sub-parser. Exit code (64) and stream (stderr) are already correct.

## What

Remove one redundant print; document that argparse already emitted usage + error. Tests count
`usage:` line-starts == 1 and check ordering (error line before the exit-64 line, exit-64 line last).

### Success Criteria

- [ ] `parse_argv` no longer calls `format_usage()`; docstring updated.
- [ ] 4 new single-usage tests (top-level ×2, sub-parser ×2) + `--help` exit-0 pin pass.
- [ ] All pre-existing BUG-009 tests unchanged and green; `git status` == `ctl.py` + `tests/test_voicectl.py`.

## All Needed Context

### Context Completeness Check

_Pass._ The current function body is quoted verbatim in the research note with the exact
keep/remove lines, the pinned tests and their mocking pattern are identified by name, the robust
"once" assertion is specified (line-start count, not substring), and the parallel sibling's
disjoint edit region is recorded.

### Documentation & References

```yaml
# MUST READ — verbatim current code, keep/remove map, test anchors, assertion recipe.
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M2T3S1/research/parse_argv_double_usage.md
  section: "ALL"

# MUST EDIT — the function (anchor by text; lines ~741-759 at HEAD 98ed8df).
- file: voice_typing/ctl.py
  why: "parse_argv: remove ONLY `print(parser.format_usage(), end=\"\", file=sys.stderr)`. Keep the
        fixed exit-64 print, `return None`, `if e.code == 2`, and the bare `raise`. Docstring:
        'code 2 → argparse has ALREADY printed usage + \"error: …\"; we add only the exit-64 line
        and return None'. `_run_vocab` reuses parse_argv — no second site to fix."
  gotcha: "Do not touch the exit-64 wording — existing tests assert on it. Do not swallow
           SystemExit(0) (--help must exit 0)."

# MUST EDIT (append) — the pinned tests + where new ones go.
- file: tests/test_voicectl.py
  why: "Section '--- BUG-009 (P1.M2.T2.S1): argparse-level usage errors → 64' holds
        test_argparse_unknown_option_is_usage_error_64 (@1144), …third_positional… (@1156),
        test_manual_usage_errors_still_64 (@1169), and one more (@1207). Mocking:
        `monkeypatch.delenv(\"XDG_RUNTIME_DIR\", raising=False)`; assert via `capsys.readouterr()`."
  gotcha: "Parallel P1.M2.T2.S1 ALSO appends tests here — append at EOF, expect line drift,
           never rewrite the existing tests."

# CONTEXT — sibling contract (disjoint code region).
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M2T2S1/PRP.md
  why: "S1 adds `_CHOOSER = (*_COMMANDS, 'vocab')` after `_COMMANDS` (~:111-125) + 4 chooser tests.
       No overlap with parse_argv (@741) — only shared file + shared append target."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/ctl.py        # EDIT parse_argv @741-759 (one print removed + docstring)
tests/test_voicectl.py     # APPEND ~5 tests at EOF
```

### Known Gotchas

```python
# CRITICAL #1 — COUNT LINE-STARTS, NOT SUBSTRINGS: the kept fixed line contains the words
#   "usage error", so `err.err.count("usage")` would false-fail. Use
#   sum(ln.startswith("usage:") for ln in err.err.splitlines()) == 1.
# CRITICAL #2 — KEEP the exit-64 line byte-identical; four existing tests pin it.
# CRITICAL #3 — `raise` must stay for non-2 codes: `--help` raises SystemExit(0) → exit 0.
# CRITICAL #4 — vocab paths are daemon-less; still delenv XDG_RUNTIME_DIR for uniformity.
# GOTCHA #5 — Full paths (.venv/bin/python, .venv/bin/voicectl); pytest only (no ruff/mypy);
#   wrap in `timeout`. Lines may drift vs HEAD 98ed8df — anchor by text.
```

## Implementation Blueprint

### Data models and structure

None.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: EDIT voice_typing/ctl.py parse_argv
  - DELETE:   print(parser.format_usage(), end="", file=sys.stderr)
  - KEEP:     the "voicectl: usage error (exit 64; exit 2 is reserved for daemon-not-running)" print
  - KEEP:     return None / if e.code == 2 / raise
  - DOCSTRING: "…argparse has ALREADY written its usage + 'error: …' to stderr before raising;
    we add ONLY the exit-64 line and return None (caller returns _EX_USAGE). Any other code
    propagates — --help's SystemExit(0) keeps exiting 0. Shared with the vocab sub-parser."

Task 2: APPEND tests/test_voicectl.py (EOF; delenv XDG_RUNTIME_DIR; capsys)
  - helper _usage_lines(err) -> [ln for ln in err.splitlines() if ln.startswith("usage:")]
  - test_argparse_usage_printed_once_unknown_option:   ctl.main(["status","--bogus"]) == 64;
      len(_usage_lines(err.err)) == 1; "voicectl: error:" in err.err; err.out == "";
      exit-64 line is the LAST stderr line and follows the error line.
  - test_argparse_usage_printed_once_extra_positional: ctl.main(["start","extra1","extra2"]) == 64; same asserts.
  - test_vocab_subparser_usage_printed_once_no_subcommand: ctl.main(["vocab"]) == 64; one usage line; out == "".
  - test_vocab_subparser_usage_printed_once_instead_of_without_term: ctl.main(["vocab","add","--instead-of","X"]) == 64; same.
  - test_help_still_exits_zero: with pytest.raises(SystemExit) as ei: ctl.main(["--help"]); ei.value.code == 0.
    (skip if an existing test already pins this — grep "SystemExit" first.)

Task 3: VALIDATE — Level 1-3 below; confirm no existing BUG-009 test changed (git diff).
```

### Implementation Patterns & Key Details

```python
def _usage_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.startswith("usage:")]

def test_argparse_usage_printed_once_unknown_option(monkeypatch, capsys):
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert ctl.main(["status", "--bogus"]) == 64
    err = capsys.readouterr()
    assert len(_usage_lines(err.err)) == 1          # argparse's own block, printed once
    assert "voicectl: error:" in err.err
    assert err.err.rstrip().splitlines()[-1].startswith("voicectl: usage error (exit 64")
    assert err.out == ""
```

### Integration Points

```yaml
CODE: voice_typing/ctl.py parse_argv (top-level + vocab sub-parser share it). No config/README change.
TESTS: tests/test_voicectl.py (append-only; parallel S1 also appends — disjoint content).
DO NOT TOUCH: exit-code mapping (_EX_USAGE=64, 2 reserved), _run_vocab internals, README, PRD.md, tasks.json.
```

## Validation Loop

### Level 1: Focused tests (the gate)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_voicectl.py -q -k "usage or argparse or 64 or help"
timeout 300 .venv/bin/python -m pytest tests/test_voicectl.py -q          # whole file, 0 failed
```

### Level 2: Real CLI (bounded)

```bash
XDG_RUNTIME_DIR=/nonexistent timeout 20 .venv/bin/voicectl --bogus 2>&1 | grep -c '^usage:'    # → 1
XDG_RUNTIME_DIR=/nonexistent timeout 20 .venv/bin/voicectl --bogus >/dev/null 2>&1; echo rc=$?  # → 64
XDG_RUNTIME_DIR=/nonexistent timeout 20 .venv/bin/voicectl vocab 2>&1 | grep -c '^usage:'       # → 1
XDG_RUNTIME_DIR=/nonexistent timeout 20 .venv/bin/voicectl --help >/dev/null 2>&1; echo rc=$?  # → 0
```

### Level 3: Scope guard

```bash
git status --short          # ONLY voice_typing/ctl.py + tests/test_voicectl.py (+ sibling's own edits)
git diff tests/test_voicectl.py | grep '^-' | grep -v '^---'   # expect NO deleted existing-test lines
```

### Level 4: Creative & Domain-Specific

Not applicable (cosmetic stderr fix; no desktop/service involved).

## Final Validation Checklist

### Technical Validation
- [ ] Focused + whole-file `tests/test_voicectl.py` green; `--help` exits 0 pinned.
- [ ] Real CLI: one `usage:` line for both top-level and sub-parser errors; rc=64; stdout empty.

### Feature Validation
- [ ] Output order: usage block → `voicectl: error:` → exit-64 line (last).
- [ ] Existing BUG-009 tests untouched and passing.

### Code Quality / Scope
- [ ] Only `parse_argv` changed in `ctl.py`; docstring truthful; no new patterns/files.
- [ ] `git status` limited to `ctl.py` + `tests/test_voicectl.py`.

---

## Anti-Patterns to Avoid

- ❌ Don't remove or reword the exit-64 line (pinned by four tests; the 64-vs-2 distinction).
- ❌ Don't catch `SystemExit` broadly — `--help` (code 0) must still propagate and exit 0.
- ❌ Don't assert `"usage"` as a substring — the kept line contains "usage error"; count line-starts.
- ❌ Don't rewrite existing tests or edit `_run_vocab` / the vocab parser (shared `parse_argv` suffices).
- ❌ Don't use bare `python`/`pytest`/`voicectl` (zsh aliases); no ruff/mypy — pytest only.

---

## Confidence Score

**9.5/10** — a one-line deletion with the exact keep/remove map, verbatim anchors, a robust
once-assertion recipe, and pinned regression tests. Residual risk is line drift from the parallel
sibling's appends (mitigated by text anchors and EOF appends).

# PRP — P1.M2.T1.S1 (BUG-002): Call `store.listing()` before the 'selected profile' header in `_run_vocab`

## Goal

**Feature Goal**: Fix **BUG-002** (Minor): `voicectl vocab list --profile <unknown>` prints `selected profile: <saved selection>` (and, with a non-empty store, the default profile's rows) to **stdout before** `store.listing(sub.profile)` raises `unknown_profile` — a mixed error+data reply (rc=1 with data for a profile the user did not ask for). In `_run_vocab`'s `else:  # list` branch (voice_typing/ctl.py ~:863-864), call `rows = store.listing(sub.profile)` **first** so an unknown profile raises before any stdout write; then print the header and rows exactly as today. Reuse the existing `except VocabularyError` path — no new error text. `--profile` unset (`None`) keeps today's behavior.

**Deliverable** (2 files, TDD):
1. `tests/test_voicectl.py` — 2 additive CLI tests (capsys + `ctl.main([...])`, monkeypatched `XDG_CONFIG_HOME`): the unknown-profile case (rc=1, **stdout empty**, the `unknown_profile` line on stderr) and the valid/unset cases (header + rows, rc=0).
2. `voice_typing/ctl.py` — the two-line swap in the list branch of `_run_vocab` (listing first, then the header print). Nothing else.

**Success Definition**:
- (a) `voicectl vocab list --profile nope` (with a non-empty store) → rc == 1, `out == ""`, stderr contains `unknown_profile` and `nope` — pinned by a test that is RED before the swap (today `out` starts with `selected profile:`).
- (b) `voicectl vocab list --profile linux` (a profile with one term) → rc == 0, stdout's first line starts with `selected profile: `, and the term row is present; `voicectl vocab list` (unset) → rc == 0, header + rows — unchanged from today.
- (c) `timeout 200 .venv/bin/python -m pytest tests/test_voicectl.py -q` → 0 failed (baseline `-k vocab` 19 passed + the 2 new); only the 2 files changed; `vocabulary.py`, help text, and README untouched.

## User Persona

**Target User**: the user/script running `voicectl vocab list --profile NAME`. **Use Case**: a typo'd profile name. **Pain Points Addressed**: today rc=1 arrives together with a listing of the WRONG profile on stdout; a script consuming stdout gets data it must not trust. After the fix the reply is a clean error (PRD §4.11: "unknown explicit profiles get a clear error"), matching `voicectl vocab use nope`. DOCS: none — README.md:519 and `voicectl vocab --help` stay accurate.

## Why

- **The documented contract**: PRD §4.11 — "`list --profile NAME` shows what that profile uses" and "Invalid CLI edits or unknown explicit profiles get a clear error". A mixed reply is not a clear error.
- **Smallest possible fix**: `listing()` is a side-effect-free read (`_read_state`), so hoisting it above the first `print` changes nothing for valid inputs and everything for the invalid one. The existing `except VocabularyError → stderr + rc 1` already produces the right error text.

## What

Ordering fix only: validate via `store.listing(sub.profile)` before the header print. No API, help, or doc change.

### Success Criteria

- [ ] List branch: `rows = store.listing(sub.profile)` precedes `print(f"selected profile: {store.selection()}")`; the rest of the branch is byte-identical.
- [ ] Unknown `--profile` → rc=1, empty stdout, the existing `unknown_profile` stderr line (no new text).
- [ ] Valid / unset `--profile` output unchanged (header + rows, rc=0).
- [ ] 2 new tests pass (the unknown-profile one RED first); `tests/test_voicectl.py` green; only the 2 files changed.

## All Needed Context

### Context Completeness Check

_Pass_. The list branch, the except path, `listing()`'s raise, the header/row semantics (including the header printing the SAVED selection), the test pattern, the baseline, and the disjoint sibling/parallel edits are all captured verbatim below + in the research note.

### Documentation & References

```yaml
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M2T1S1/research/vocab_list_ordering.md
  why: "§1 the verbatim buggy branch + listing()'s raise; §2 the swap (why hoisting is safe: pure read); §3 the two
        tests incl. the RED-first case; §4 scope (siblings edit other parts of ctl.py; parallel edits validate.sh only)."
- file: voice_typing/ctl.py
  why: "_run_vocab ~:852-886: `store = default_store()` inside the try; the list branch :863-872 (`print(f\"selected
        profile: {store.selection()}\")` THEN `rows = store.listing(sub.profile)`, `if not rows: print(\"no entries\")`,
        the row loop, `return 0`); the except path :874+ `except VocabularyError as e: print(f\"voicectl: vocab: {e}\",
        file=sys.stderr); return 1`."
  critical: "Swap ONLY the two lines. The header intentionally prints the SAVED selection (store.selection()), not the
             --profile argument — do not 'fix' that; and `listing(None)` returns the default list — also existing
             behavior, preserve it."
- file: voice_typing/vocabulary.py
  why: "VocabularyStore.listing(profile=None) :374-386 — None → default-list rows; unknown → `raise
        VocabularyError(\"unknown_profile\", f\"unknown profile {profile!r}\")` (a pure `_read_state` read). DO NOT change it."
- file: tests/test_voicectl.py
  why: "The CLI cases use `ctl.main([...])` with `capsys` (e.g. test_main_status_round_trip_returns_zero_and_prints
        :278) and monkeypatch XDG dirs to tmp_path (:270). Mirror that; the vocab group is daemon-less, so only
        XDG_CONFIG_HOME needs redirecting (VocabularyStore.store_path honors it)."
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/prd_snapshot.md  # h2.3/h3.1 Issue 1 (BUG-002) — the repro
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M1T2S1/PRP.md  # parallel: plan/010_8767744c76e2/validate.sh ONLY — zero overlap
```

### Known Gotchas

```python
# CRITICAL #1 — SWAP ONLY; PRESERVE SEMANTICS. The header prints store.selection() (the SAVED selection), not the
#   --profile argument, and listing(None) returns the default list. Both are existing behavior — do not change them.
# CRITICAL #2 — NO NEW ERROR TEXT. The existing `except VocabularyError` already prints
#   `voicectl: vocab: unknown_profile: unknown profile 'nope'` to stderr and returns 1. After the swap that path now
#   runs with stdout EMPTY — that is the whole fix.
# CRITICAL #3 — RED FIRST. Write the unknown-profile test before the swap: with a NON-EMPTY store (add a term first)
#   it fails on `out == ""` because today's stdout carries `selected profile: ...` (+ rows). An empty store would
#   only leak the header — still a failure, but the non-empty store is the stronger repro.
# GOTCHA #4 — Hermetic: monkeypatch XDG_CONFIG_HOME to tmp_path (the vocab group is daemon-less — no socket, no mic,
#   no desktop). Full paths + functional `timeout` (AGENTS.md). pytest>=9.1.1; no ruff/mypy.
# GOTCHA #5 — Siblings P1.M2.T2.S1 (invalid-command chooser, ~:1044-1052) and P1.M2.T3.S1 (parse_argv usage block,
#   ~:749-757) edit OTHER regions of ctl.py — touch only the list branch.
```

## Implementation Blueprint

### Data models and structure

None. A two-line ordering change inside one branch; no schema/API/protocol effect.

### Implementation Tasks (ordered — TDD)

```yaml
Task 1: ADD the failing test FIRST (RED) — tests/test_voicectl.py (beside the other test_main_* CLI cases)
  - ADD (verbatim; adapt the import of `ctl`/`main` to the file's existing style):
        def test_vocab_list_unknown_profile_prints_only_the_error(tmp_path, monkeypatch, capsys):
            """BUG-002: `vocab list --profile <unknown>` must be a CLEAN error — rc=1, EMPTY stdout (no header
            or rows of the saved profile), the existing unknown_profile line on stderr."""
            monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
            assert ctl.main(["vocab", "add", "hyprland", "--instead-of", "Hyperland"]) == 0  # non-empty store
            capsys.readouterr()
            rc = ctl.main(["vocab", "list", "--profile", "nope"])
            out, err = capsys.readouterr()
            assert rc == 1
            assert out == "", out                      # RED before the fix: carries 'selected profile: ...' + rows
            assert "unknown_profile" in err and "nope" in err

        def test_vocab_list_valid_profile_and_unset_print_header_and_rows(tmp_path, monkeypatch, capsys):
            """A valid --profile and the unset case are unchanged: rc=0, the 'selected profile:' header, the rows."""
            monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
            assert ctl.main(["vocab", "add", "hyprland", "--profile", "linux"]) == 0
            capsys.readouterr()
            rc = ctl.main(["vocab", "list", "--profile", "linux"])
            out, err = capsys.readouterr()
            assert rc == 0 and err == ""
            assert out.splitlines()[0].startswith("selected profile: ")
            assert "hyprland" in out
            rc = ctl.main(["vocab", "list"])            # --profile unset → unchanged behavior
            out2, _ = capsys.readouterr()
            assert rc == 0 and out2.splitlines()[0].startswith("selected profile: ")
  - RUN (RED): `timeout 200 .venv/bin/python -m pytest tests/test_voicectl.py -q --tb=short -k vocab_list` →
    the unknown-profile test FAILS on `out == ""`; the valid/unset test may already pass (preservation).

Task 2: EDIT voice_typing/ctl.py — the list branch (GREEN)
  - FIND in `_run_vocab` (~:863-864):
        else:  # list
            print(f"selected profile: {store.selection()}")
            rows = store.listing(sub.profile)
  - REPLACE WITH:
        else:  # list
            # BUG-002: validate --profile BEFORE any stdout — an unknown profile must be a clean
            # error (stderr + rc 1), never a header/rows of the saved profile followed by an error.
            rows = store.listing(sub.profile)
            print(f"selected profile: {store.selection()}")
  - Everything below (`if not rows: …`, the row loop, `return 0`, the except paths) stays byte-identical.
  - DO NOT: change vocabulary.py, the error text, help text, README, or any other branch of _run_vocab.

Task 3: VALIDATE.
  - `timeout 200 .venv/bin/python -m pytest tests/test_voicectl.py -q` → 0 failed.
  - Manual repro (hermetic): `XDG_CONFIG_HOME=$(mktemp -d) .venv/bin/voicectl vocab add hyprland --instead-of Hyperland`
    then `XDG_CONFIG_HOME=<same> .venv/bin/voicectl vocab list --profile nope > /tmp/vt_out 2> /tmp/vt_err; echo rc=$?`
    → rc=1, `/tmp/vt_out` EMPTY, `/tmp/vt_err` has the unknown_profile line; `rm -f /tmp/vt_out /tmp/vt_err`.
  - `git status --short` → ONLY voice_typing/ctl.py + tests/test_voicectl.py.
  - Message if committed: "P1.M2.T1.S1/BUG-002: vocab list validates --profile before printing (clean error, empty stdout)".
```

### Implementation Patterns & Key Details

```python
# PATTERN — validate before the first byte of output. listing() is a pure read, so hoisting it is free.
else:  # list
    rows = store.listing(sub.profile)          # raises VocabularyError("unknown_profile", ...) FIRST
    print(f"selected profile: {store.selection()}")   # header only after validation succeeded
    ...                                        # unchanged
# except VocabularyError as e: print(f"voicectl: vocab: {e}", file=sys.stderr); return 1   # unchanged
```

### Integration Points

```yaml
UPSTREAM — VocabularyStore.listing/selection (UNCHANGED): listing(None) → default rows; unknown → raises.
DOWNSTREAM — README.md:519 and `voicectl vocab --help` remain accurate (no change). Siblings P1.M2.T2.S1
  (chooser) and P1.M2.T3.S1 (usage block) edit other regions of ctl.py — disjoint.
PARALLEL — P1.M1.T2.S1 edits only plan/010_8767744c76e2/validate.sh — zero overlap.
```

## Validation Loop

> Full paths + functional `timeout` on every command (AGENTS.md). Hermetic — no daemon/socket/mic. The
> pipeline declares no checks; this loop is the gate.

```bash
cd /home/dustin/projects/voice-typing
# RED first (Task 1), GREEN after Task 2:
timeout 200 .venv/bin/python -m pytest tests/test_voicectl.py -q -k vocab_list
timeout 200 .venv/bin/python -m pytest tests/test_voicectl.py -q            # 0 failed (baseline -k vocab: 19 passed)
# The contract's repro, end to end (hermetic; bounded scratch, removed after):
D=$(mktemp -d); XDG_CONFIG_HOME="$D" .venv/bin/voicectl vocab add hyprland --instead-of Hyperland >/dev/null
XDG_CONFIG_HOME="$D" .venv/bin/voicectl vocab list --profile nope >"$D/out" 2>"$D/err"; echo "rc=$?"
[ ! -s "$D/out" ] && grep -q "unknown_profile" "$D/err" && echo "PASS: clean error, empty stdout"; rm -rf "$D"
git status --short   # ONLY voice_typing/ctl.py + tests/test_voicectl.py
```

## Final Validation Checklist

### Technical Validation
- [ ] `rows = store.listing(sub.profile)` precedes the header print; the rest of the branch and the except path are byte-identical.
- [ ] Unknown `--profile`: rc=1, `out == ""`, `unknown_profile` + the name on stderr (RED→GREEN test).
- [ ] Valid + unset `--profile`: rc=0, header first line, rows present (test).
- [ ] `tests/test_voicectl.py` green; only the 2 files changed.

### Feature Validation
- [ ] The BUG-002 repro now yields ONLY the error on stderr (no saved-profile header/rows on stdout).
- [ ] No new error text; README/help unchanged and still accurate.

### Code Quality Validation
- [ ] Minimal diff (two-line swap + a comment); no vocabulary.py change; hermetic tests; full paths + `timeout`; no ruff/mypy.

---

## Anti-Patterns to Avoid

- ❌ Don't "fix" the header to print the `--profile` argument or change `listing(None)`'s default-list semantics — preserve both.
- ❌ Don't add new error text or a pre-validation regex — the existing `except VocabularyError` path is the contract.
- ❌ Don't write the test against an EMPTY store only (it would leak just the header) — add a term first so the RED is unambiguous.
- ❌ Don't touch the chooser (~:1044) or `parse_argv` (~:749) regions (sibling tasks), vocabulary.py, help text, or README.
- ❌ No pytest without `timeout`; no bare python/pytest/voicectl (zsh aliases); no ruff/mypy.

---

## Confidence Score

**10/10** — a two-line ordering fix with the buggy branch captured verbatim, `listing()`'s raise and pure-read nature confirmed, the header/row semantics to preserve identified, the RED→GREEN test specified against a non-empty store, and the baseline recorded. No residual uncertainty.

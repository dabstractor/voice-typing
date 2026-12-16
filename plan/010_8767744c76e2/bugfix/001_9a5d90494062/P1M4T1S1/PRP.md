# PRP — P1.M4.T1.S1: Treat an apostrophe between alphanumerics as a word character in `correct()`

## Goal
**Feature Goal**: Fix BUG-006 — `voice_typing/vocabulary.py` `correct()` treats `'` as a word boundary, so a taught rule `won -> one` rewrites "I won't go" → "I one't go" (and `don -> do not` → "do not't stop"). Make `'` (U+0027) and `’` (U+2019) count as a word character **only when both original neighbours are `str.isalnum()`**, at BOTH boundary checks of `correct()`. All 21 existing tests stay green; contractions are never rewritten.

**Deliverable**: `voice_typing/vocabulary.py` (one helper + two boundary conditions + Mode A docstrings) and `tests/test_vocabulary_correct.py` (+~7 tests). No other files.

**Success Definition**:
- (a) `timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_correct.py tests/test_vocabulary_store.py -q` → 0 failed (21 existing + new).
- (b) `correct("I won't go", compile_rules({'one': ['won']}), right_closed=True)` == `"I won't go"`; `"don't stop"` with `do not: [don]` unchanged; `"I won the race"` → `"I one the race"`; typographic `’` (`I won’t go`) unchanged; `'won`/`won'` still corrected (edge apostrophe is a boundary); case-variant heard (`WON'T`) unchanged.
- (c) `pending_tail_start("I won", rules_for_one_won)` still returns the hold (unchanged behavior).
- (d) `git status --porcelain -- voice_typing tests` shows only ` M voice_typing/vocabulary.py` and ` M tests/test_vocabulary_correct.py` (a ` M voice_typing/config.py` may appear — it belongs to P1.M3.T1.S2; do not touch or revert it). `git diff --quiet -- voice_typing/ctl.py voice_typing/textproc.py voice_typing/editor_protocol.py README.md PRD.md` exits 0.

## Why
PRD §4.11: corrections match "literal, case-insensitive whole words or phrases, not substrings" — `won` is not a whole word in `won't`. The current output is a silent user-visible mis-correction of ordinary English; the common contractions are exactly the short stems people teach.

## What
Verified at HEAD: `_is_word_char(ch)` (vocabulary.py:557-560) = `ch.isalnum() or ch == "_"`. `correct()` (562-608) checks the LEFT neighbour `text[idx[pos-1]]` (:589) and the RIGHT neighbour `text[idx[end]]` (:596-597) with it. `_fold_map` (:541-554) gives `idx[p]` = original index of folded position p (`idx[len(folded)] == len(text)`). `pending_tail_start` (:610+) uses the same left-boundary test (:644) — unchanged.

Add:
```python
_APOSTROPHES = ("'", "\u2019")
def _is_inner_apostrophe(text: str, i: int) -> bool:
    """True when text[i] is ' or ’ AND both ORIGINAL neighbours are alnum (a contraction joiner)."""
    return 0 < i < len(text) - 1 and text[i] in _APOSTROPHES and text[i-1].isalnum() and text[i+1].isalnum()
```
Boundary conditions:
- LEFT (pos > 0): boundary iff `not _is_word_char(text[idx[pos-1]]) and not _is_inner_apostrophe(text, idx[pos-1])`. (So "won" inside "won't" — whose left char is a space — is fine, but the RIGHT check stops it; and a stem STARTING right after an apostrophe, e.g. `t` in `won't`, never begins a match.)
- RIGHT (end < n): boundary iff `not _is_word_char(text[idx[end]]) and not _is_inner_apostrophe(text, idx[end])`. For "won" in "won't", `text[idx[end]]` is `'` with alnum on both sides → NOT a boundary → `continue` (no match).
Keep `right_closed`, longest-match ordering, no chaining, per-char casefold copy, and `pending_tail_start` untouched.

Tests to add (TDD first — RED on the first two):
1. `test_contraction_stem_not_corrected` ("I won't go", `one:[won]`, right_closed=True → unchanged).
2. `test_contraction_stem_not_corrected_dont` ("don't stop", `do not:[don]` → unchanged).
3. `test_plain_word_still_corrected` ("I won the race" → "I one the race").
4. `test_typographic_apostrophe_is_joiner` ("I won’t go" → unchanged).
5. `test_edge_apostrophe_is_boundary` ("'won go" → "'one go"; "I won' go" → "I one' go"; also "won't" alone with right_closed=False unchanged).
6. `test_case_variant_heard_in_contraction` ("I WON'T GO" with `one:[won]` → unchanged; "I Won the race" → "I one the race" per case-insensitivity).
7. `test_pending_tail_start_still_holds_on_contraction` (`pending_tail_start("I won", rules)` returns the held start, not `len`).
Also a direct unit test for `_is_inner_apostrophe`: True at the `'` in `won't`; False at `'` in `'won`, `won'`, `a'`, `'a`, and for `o'(`.

Docs (Mode A): update `_is_word_char`, `_is_inner_apostrophe`, `correct()` (:568 "Boundary = text start/end or a char that is not (str.isalnum() or '_')" → add the apostrophe joiner rule) and `pending_tail_start`'s docstring line. README unchanged.

## Context
- file: voice_typing/vocabulary.py :541-650 — the only code touched. Re-grep symbols (`grep -n '_is_word_char' voice_typing/vocabulary.py`) if lines drift.
- file: tests/test_vocabulary_correct.py — 21 tests, hermetic, 0.02s; mirror its style (rules via `compile_rules({...})`).
- docfile: PRD.md §4.11 (whole-word rule). Architecture note: `plan/010_8767744c76e2/bugfix/001_9a5d90494062/architecture/` bug digest (BUG-006 reproduction).
- Parallel P1.M3.T1.S2 edits `voice_typing/config.py` only — disjoint.

### Gotchas
- CRITICAL: always index with `idx[...]` (folded→original), never `pos`/`end` directly into `text` (ß/ﬁ casefold length differences).
- CRITICAL: `_is_inner_apostrophe` must look at ORIGINAL neighbours; guard `0 < i < len(text)-1` so text start/end are never out of range.
- CRITICAL: don't change `_is_word_char` itself (used by `pending_tail_start` and the module's documented rule) — add the helper, keep the old one pure.
- GOTCHA: `’` U+2019 in source as `\u2019`; `.venv/bin/python -m pytest` under `timeout 120` (AGENTS.md).

## Validation
```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python -m py_compile voice_typing/vocabulary.py tests/test_vocabulary_correct.py && echo L1 OK
timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_correct.py tests/test_vocabulary_store.py -q   # gate
timeout 60 .venv/bin/python -c "
from voice_typing.vocabulary import compile_rules as c, correct as x, pending_tail_start as p
r=c({'one':['won']}); assert x(\"I won't go\",r,right_closed=True)==\"I won't go\" and x('I won the race',r,right_closed=True)=='I one the race'
assert x(\"I won’t go\",r,right_closed=True)==\"I won’t go\" and x(\"'won go\",r,right_closed=True)==\"'one go\"
assert x(\"don't stop\",c({'do not':['don']}),right_closed=True)==\"don't stop\"
assert p('I won', r) < len('I won'); print('L3 OK')"
git status --porcelain -- voice_typing tests
```

## Anti-Patterns
- ❌ Making `'` a word char unconditionally (breaks `'won` quoting and the documented rule).
- ❌ Patching only one of the two boundary checks. ❌ Changing `pending_tail_start`'s logic.
- ❌ Indexing `text` by folded position. ❌ Editing ctl/textproc/editor_protocol/README/config.

**Confidence: 9.5/10** — 10-line change in a fully mapped function with a fast hermetic suite and exact reproductions.

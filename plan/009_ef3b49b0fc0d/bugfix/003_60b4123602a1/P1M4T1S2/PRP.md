# PRP — P1.M4.T1.S2: `correct()` — whole-word case-insensitive longest-match `--instead-of` corrections with the right-boundary rule

## Goal

**Feature Goal**: Add the deterministic correction engine of PRD §4.11 to `voice_typing/vocabulary.py`:
`correct(text, rules, *, right_closed: bool) -> str` — a PURE function that rewrites user-taught "heard"
spellings to their preferred term. Corrections are literal, case-insensitive (casefold) WHOLE words or
phrases (never substrings), preserve surrounding punctuation, emit the user's exact stored casing, take
the longest applicable match at each position, replace each match exactly once, never chain, and on a
live partial apply only once the full match has a known right boundary (a final's utterance end is a
boundary). Mirrors the proven minimal-edit discipline: original-character index mapping.

**Deliverable** (additive; S1's file + one new test file):
1. `voice_typing/vocabulary.py` — APPEND `_fold_map()`, `_is_word_char()`, `correct()` (verbatim below).
   Do NOT modify any S1 symbol (`VocabularyError`, `Rule`, `EffectiveVocabulary`, `compile_rules`, …).
2. `tests/test_vocabulary_correct.py` — NEW; the T11b vector suite (verbatim below).

**Success Definition**:
- (a) `timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_correct.py -q` → all pass; S1's
  `tests/test_vocabulary_store.py` still green; `git diff --stat` names only `voice_typing/vocabulary.py`
  (additions only) and the new test file.
- (b) 'Hyperland' → 'hyprland' when closed; 'Hyperlander' untouched (substring never matches).
- (c) `right_closed=False`: a match ending AT TEXT END does not qualify (waits for a boundary); a match
  followed by a real non-word char does qualify.
- (d) Longest match wins at a position; each occurrence replaced once; replaced output is never re-scanned.
- (e) Case variants of a term that has a correction are normalised (via S1's self-rule); a term without
  a correction has no rule and is never rewritten.
- (f) Unicode: accented phrases match case-insensitively; length-changing casefold ('ß'→'ss') never
  desyncs indices (match and copy paths both verified).
- (g) Pure: no I/O, no state, no Unicode normalisation, `correct()` returns `text` unchanged for empty
  text / no live rules; cannot infinite-loop on a malformed (empty-heard) rule.

## User Persona

**Target User**: Internal — P1.M4.T4.S1 (live partials, `right_closed=False`) and P1.M4.T4.S2 (finals,
typing, native offers, recovery; `right_closed=True`) are the only callers. End users feel it as "I taught
it *hyprland* instead of *hyperland*, and it fixes what it hears — but never mid-word."

**Use Case**: User ran `voicectl vocab add hyprland --instead-of hyperland`. While dictating, a partial
"…then open Hyperland" (end of partial) is left alone until the next word arrives; "…then open Hyperland
and" becomes "…then open hyprland and". A final "Hyperlander" is untouched. "HYPR LAND"? no — only whole
phrase/word matches: "HyperLand rocks" → "hyprland rocks".

**Pain Points Addressed**: BUG-005 — §4.11's `--instead-of` corrections do not exist. Without the
boundary rules, a naive `str.replace` would corrupt words ("Hyperlander" → "hyprlander"), rewrite
mid-partial, chain corrections, or desync on 'ß'.

## Why

- Closes the engine half of BUG-005 (the store half is S1); T4.S1/T4.S2 cannot ship without it.
- Pure + deterministic + unit-pinned = safe to call on every partial and final on both decode lanes.
- Small, fenced, additive: two functions + one helper appended to S1's module; one test file.

## What

```python
def _fold_map(text: str) -> tuple[str, list[int]]      # (casefolded text, folded-pos -> ORIGINAL index)
def _is_word_char(ch: str) -> bool                    # ch.isalnum() or ch == "_"
def correct(text: str, rules: Iterable[Rule], *, right_closed: bool) -> str
```

Boundary = text start/end or a char that is not (`str.isalnum()` or `_`). Casefold compare. Rules sorted
longest-heard-first (casefolded length). One left-to-right pass over the folded text; a hit appends
`rule.term` verbatim and jumps past the match; a miss copies one ORIGINAL char.

### Success Criteria

- [ ] `correct` exists in `voice_typing/vocabulary.py`, is a pure function, importable without I/O.
- [ ] All 17 tests in `tests/test_vocabulary_correct.py` pass (table below).
- [ ] S1 store tests unregressed; diff is additions-only in vocabulary.py.
- [ ] Fences: no edits to S1 symbols, `textproc.py`, `streaming.py`, `daemon.py`, `ctl.py`, config, README.

## All Needed Context

### Context Completeness Check

_Pass._ Verbatim source + verbatim tests are provided; the algorithm was prototyped against the live venv
(15/15 vectors); every rule traces to a cited line of the architecture contract; the S1 dependency
(`Rule(term, heard)`) is pinned and gated by preflight.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/personal_vocabulary.md
  why: "Contract 2 (:24-27) and :86 — whole words/phrases, preserve punctuation, longest match, each
        match once/no chaining, partial right-boundary rule, final end-is-boundary, boundary charset,
        casefold, one pass."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T1S1/PRP.md
  why: "The CONTRACT consumed: Rule(term, heard) frozen dataclass; compile_rules emits the self-rule
        Rule(term, term) ONLY for terms with >=1 correction (the has-correction flag is its presence)."
  critical: "S1 is in flight in the SAME file. Preflight requires `class Rule` present; APPEND only."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T1S2/research/correct_engine.md
  section: "ALL — §3 design decisions (fold map, right-boundary, zero-width guard), §4 verified vectors."
- file: tests/test_textproc.py
  why: "House style for a pure-function test module (pytest funcs, from __future__ import annotations)."
- file: PRD.md
  section: "§4.11 (vocabulary), T11b."
```

### Current / Desired tree

```bash
voice_typing/vocabulary.py   # S1 (in flight) → APPEND _fold_map, _is_word_char, correct
tests/test_vocabulary_store.py   # S1 — must stay green
tests/test_vocabulary_correct.py # CREATE (this task)
# NOTHING ELSE
```

### Known Gotchas

```python
# CRITICAL #1 — ZERO-WIDTH RULE = INFINITE LOOP. heard='' casefolds to ''; startswith('', pos) is True
#   at a non-word char, end == pos, no advance. DROP empty-heard rules up front (pinned by a test).

# CRITICAL #2 — NEVER SLICE THE ORIGINAL WITH WHOLE-STRING CASEFOLD INDICES. 'ß'.casefold() == 'ss'
#   (length 2). Use the per-char map; on a miss advance pos by len(c.casefold()) — NOT by 1.

# CRITICAL #3 — RIGHT BOUNDARY HAS THREE CASES: neighbour is a word char → never a match; neighbour is
#   a non-word char → match; at text end → match ONLY when right_closed. Order the checks exactly so.

# CRITICAL #4 — LONGEST-FIRST MUST USE CASEFOLDED LENGTH and correct() must sort itself (do not rely
#   on S1's ordering). Emit rule.term VERBATIM; never re-scan the output (no chaining).

# CRITICAL #5 — SAME FILE AS PARALLEL S1. Append at END; touch no S1 line. If `class Rule` is absent at
#   preflight, S1 has not landed — STOP and report (tests import Rule from vocabulary). S1's files are
#   UNTRACKED while in flight: `git diff` sees nothing, so L4 diffs the Task 3 snapshot instead.

# GOTCHA #6 — gates under GNU timeout + .venv/bin/python (AGENTS.md). No GPU/daemon/mic.
```

## Implementation Blueprint

### Tasks

```yaml
Task 0: SEQUENCING GATE (orchestrator — do not launch until satisfied) — this item MUST NOT start
    until S1 has landed: voice_typing/vocabulary.py exists with `^class Rule` AND
    tests/test_vocabulary_store.py passes.
Task 1: PREFLIGHT — test -f voice_typing/vocabulary.py && grep -q "^class Rule" voice_typing/vocabulary.py \
    && echo ok || echo "STOP: S1 not landed";  test ! -e tests/test_vocabulary_correct.py; \
    grep -n "^def correct\|^def _fold_map" voice_typing/vocabulary.py   # expect no hits; \
    timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_store.py -q   # must be green (S1 landed)
Task 2: WRITE tests/test_vocabulary_correct.py (RED — correct() absent).
Task 3: SNAPSHOT, then APPEND. S1's files may be UNTRACKED while in flight (git diff prints nothing
    for untracked paths, so a later git-diff check would be vacuous) — take a before-snapshot FIRST
    (tiny bounded scratch under /tmp, removed in L4):
      mkdir -p /tmp/vt_s2_before && cp voice_typing/vocabulary.py /tmp/vt_s2_before/vocabulary.py \
        && cp tests/test_vocabulary_store.py /tmp/vt_s2_before/test_vocabulary_store.py \
        && git status --porcelain > /tmp/vt_s2_before/status_before.txt
    Then APPEND the source below to voice_typing/vocabulary.py (add `from collections.abc import Iterable`
    to the typing imports ONLY if absent). GREEN.
Task 4: VALIDATE L1–L4.
```

### Source (append verbatim)

```python
# ---------------------------------------------------------------------------
# Correction engine (P1.M4.T1.S2, PRD §4.11 / architecture contract 2)
# ---------------------------------------------------------------------------


def _fold_map(text: str) -> "tuple[str, list[int]]":
    """Casefold `text` per CHARACTER, returning (folded, idx) where idx[p] is the ORIGINAL
    index of the character that produced folded position p (idx[len(folded)] == len(text)).

    Whole-string casefold changes length for some chars ('ß' -> 'ss'); slicing the original with
    folded indices would desync. Per-character folding keeps a position-exact map.
    """
    folded_parts: "list[str]" = []
    idx: "list[int]" = []
    for i, ch in enumerate(text):
        f = ch.casefold()
        folded_parts.append(f)
        idx.extend([i] * len(f))
    idx.append(len(text))
    return "".join(folded_parts), idx


def _is_word_char(ch: str) -> bool:
    """A word character per the §4.11 boundary rule: str.isalnum() or '_'."""
    return ch.isalnum() or ch == "_"


def correct(text: str, rules: "Iterable[Rule]", *, right_closed: bool) -> str:
    """Rewrite user-taught 'heard' spellings to their preferred terms (PRD §4.11).

    Whole words/phrases only (never substrings); case-insensitive via casefold; the user's exact
    stored casing is emitted; surrounding punctuation is preserved; the longest applicable match
    wins at each position; each occurrence is replaced once and the output is never re-scanned
    (no chaining). Boundary = text start/end or a char that is not (str.isalnum() or '_').

    right_closed: True when `text` ends at a known boundary (a final's utterance end) — a match
    ending at text end qualifies. False for a live partial — a match ending at text end WAITS
    until its right neighbour is known; only a real non-word right neighbour qualifies.

    Pure: no I/O, no Unicode normalisation. Returns `text` unchanged when empty or no live rule.
    """
    if not text:
        return text
    live = [r for r in rules if r.heard.casefold()]
    if not live:
        return text
    folded, idx = _fold_map(text)
    n = len(folded)
    # Longest heard first; do not rely on the caller's ordering. Term emitted verbatim.
    order = sorted(live, key=lambda r: (-len(r.heard.casefold()), r.heard.casefold()))
    out: "list[str]" = []
    pos = 0
    while pos < n:
        hit = None
        if pos == 0 or not _is_word_char(text[idx[pos - 1]]):       # left boundary
            for rule in order:
                heard = rule.heard.casefold()
                if not folded.startswith(heard, pos):
                    continue
                end = pos + len(heard)
                if end < n:
                    if _is_word_char(text[idx[end]]):
                        continue                                        # word char → not a boundary
                elif not right_closed:
                    continue                                            # text end, boundary unknown
                hit = (rule, end)
                break
        if hit is None:
            ch = text[idx[pos]]                                        # copy ONE original char
            out.append(ch)
            pos += len(ch.casefold())
        else:
            out.append(hit[0].term)                                    # user's exact casing
            pos = hit[1]                                               # jump past; never re-scan
    return "".join(out)
```

### Tests (write verbatim) — `tests/test_vocabulary_correct.py`

```python
"""T11b vectors for voice_typing.vocabulary.correct (PRD §4.11; P1.M4.T1.S2). Pure function, no I/O.

Run:  timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_correct.py -q
"""
from __future__ import annotations

from voice_typing.vocabulary import Rule, correct

H = [Rule("hyprland", "hyperland")]                      # one --instead-of correction
S = H + [Rule("hyprland", "hyprland")]                   # + the self-rule compile_rules emits


def test_case_variant_of_heard_is_corrected():
    assert correct("Hyperland", H, right_closed=True) == "hyprland"


def test_substring_never_matches():
    assert correct("Hyperlander", H, right_closed=True) == "Hyperlander"


def test_open_partial_waits_for_right_boundary():
    assert correct("Hyperland", H, right_closed=False) == "Hyperland"


def test_open_partial_corrects_once_boundary_known():
    assert correct("Hyperland is", H, right_closed=False) == "hyprland is"


def test_case_variant_of_term_with_correction_is_normalised():
    assert correct("HyprLand rocks", S, right_closed=True) == "hyprland rocks"


def test_term_without_correction_is_never_rewritten():
    assert correct("Hyperland", [], right_closed=True) == "Hyperland"


def test_longest_match_wins():
    rules = [Rule("New York", "new york"), Rule("New York City", "new york city")]
    assert correct("new york city", rules, right_closed=True) == "New York City"   # exact stored casing


def test_rules_order_does_not_matter():
    rules = [Rule("b", "aa"), Rule("c", "aaa")]
    assert correct("aaa aa", rules, right_closed=True) == "c b"


def test_unicode_accented_phrase():
    assert correct("Cafe Au Lait, please", [Rule("café au lait", "cafe au lait")], right_closed=True) \
        == "café au lait, please"


def test_length_changing_casefold_matches():
    assert correct("STRAßE x", [Rule("Strasse", "strasse")], right_closed=True) == "Strasse x"


def test_length_changing_casefold_copies_exactly():
    assert correct("äöß ü", [Rule("q", "zz")], right_closed=True) == "äöß ü"


def test_punctuation_preserved():
    assert correct("(Hyperland)", H, right_closed=True) == "(hyprland)"


def test_no_chaining():
    assert correct("foo", [Rule("bar", "foo"), Rule("baz", "bar")], right_closed=True) == "bar"


def test_each_occurrence_once():
    assert correct("Hyperland, Hyperland", H, right_closed=True) == "hyprland, hyprland"


def test_underscore_is_a_word_char():
    assert correct("my_Hyperland", H, right_closed=True) == "my_Hyperland"


def test_empty_heard_rule_terminates():
    assert correct("a,b", [Rule("x", "")], right_closed=True) == "a,b"


def test_empty_text_and_empty_rules_return_text():
    assert correct("", H, right_closed=True) == ""
    assert correct("abc", [Rule("x", "")], right_closed=False) == "abc"
```

### Integration Points

```yaml
CONSUMED BY (future; do NOT wire here):
  - P1.M4.T4.S1: correct(partial, vocab.rules, right_closed=False) before the minimal-edit diff
  - P1.M4.T4.S2: correct(final, vocab.rules, right_closed=True) at the acceptance point
IMPORTS: stdlib only (collections.abc.Iterable) + S1's Rule (type hint only).
NO INTEGRATION TOUCHED.
```

## Validation Loop

### Level 1 — syntax/purity
```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python -m py_compile voice_typing/vocabulary.py tests/test_vocabulary_correct.py && echo L1-OK
```
### Level 2 — the gate (item-declared)
```bash
timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_correct.py -q      # bash timeout 180; expect 17 passed
timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_store.py -q        # S1 unregressed
```
### Level 3 — behaviour smoke
```bash
timeout 30 .venv/bin/python -c "
from voice_typing.vocabulary import Rule, correct
H=[Rule('hyprland','hyperland')]
assert correct('Hyperland',H,right_closed=False)=='Hyperland'
assert correct('Hyperland and',H,right_closed=False)=='hyprland and'
assert correct('Hyperlander',H,right_closed=True)=='Hyperlander'
print('L3-OK')"
```
### Level 4 — scope (untracked-safe: diffs the Task 3 snapshot; `git status` sees untracked files)
```bash
B=/tmp/vt_s2_before
test -f $B/vocabulary.py && test -f $B/status_before.txt || echo "FAIL: Task 3 snapshot missing — this check cannot pass"
diff $B/vocabulary.py voice_typing/vocabulary.py | grep -E '^<' && echo "FAIL: S1 lines removed" || echo "additions-only OK"
diff -q $B/test_vocabulary_store.py tests/test_vocabulary_store.py && echo "store tests untouched" || echo "FAIL: test_vocabulary_store.py modified"
git status --porcelain | sort > $B/after.txt; sort $B/status_before.txt > $B/before.txt
comm -13 $B/before.txt $B/after.txt | grep -vE 'voice_typing/vocabulary\.py|tests/test_vocabulary_correct\.py|tests/test_vocabulary_store\.py|plan/' | grep -q . && echo SCOPE-LEAK || echo L4-OK
rm -rf $B   # scratch teardown (AGENTS.md Rule 3)
```

## Final Validation Checklist

- [ ] L1–L4 green; 17 tests pass; S1 store suite green; snapshot diff proves additions-only (S1 files untouched).
- [ ] Whole-word / right-boundary / longest / no-chain / exact-casing / punctuation / Unicode behaviours each pinned by a named test.
- [ ] Pure function; no I/O; no edits outside the two files; no T4 wiring.

## Anti-Patterns to Avoid

- ❌ `str.replace` / regex without boundaries — corrupts substrings and chains.
- ❌ Slicing the original text with whole-string-casefold indices (ß desync).
- ❌ Letting an empty `heard` rule through (infinite loop).
- ❌ Applying an end-of-text match on an open partial.
- ❌ Rewriting S1's code or assuming its rule order; wiring T4 call sites here.

---

**Confidence Score: 9.5/10.** Pure function with verbatim source + 17 verbatim tests; the algorithm was
prototyped in the live venv against every vector (15/15). The only dependency (S1's `Rule`) is gated by
preflight in a shared file; −0.5 for S1 landing late or renaming `Rule`.

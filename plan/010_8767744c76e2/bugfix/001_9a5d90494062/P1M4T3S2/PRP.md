# PRP — P1.M4.T3.S2: Reject control/bidi characters in vocabulary `term` and `heard` fields

## Goal

**Feature Goal**: Close the vocabulary half of BUG-008 (PRD §4.11; bug-hunt Issue 7): the store's
field validator `_clean_field` (voice_typing/vocabulary.py:146-156) rejects only `\n`/`\r`, so a
user can teach a `term` or `--instead-of` heard form carrying ESC/NUL/BEL, zero-width or bidi
control characters, which `correct()` later emits verbatim into dictated text. Extend the validator
with the ONE shared predicate from P1.M4.T3.S1 — `textproc.has_unsafe_controls(value)` — to **REJECT**
such fields with the existing `invalid_term` code and a fixed-words message (`<field> must not
contain control or bidi characters`; never echo raw bytes), for BOTH `term` and `heard` in `add` AND
`remove`. Never silently strip a user-taught term.

**Deliverable** (1 MODIFY source + 2 MODIFY tests; NO new files):
1. `voice_typing/vocabulary.py` — `_clean_field`: one import (`from voice_typing.textproc import
   has_unsafe_controls`, with a comment naming S1 as the single source), one new check placed
   AFTER the newline check and BEFORE the whitespace collapse, and the docstring updated (DOCS).
2. `tests/test_vocabulary_store.py` — APPEND the new bad values to the `bad` parametrization at :445
   + a `heard` case + a `remove`-path case.
3. `tests/test_voicectl.py` — ADD ONE CLI test: `voicectl vocab add $'a\x1bb'` → rc=1, stderr with
   `invalid_term`, stdout empty, store file unchanged (XDG_CONFIG_HOME on tmp_path).

**Success Definition**:
- (a) `timeout 500 .venv/bin/python -m pytest tests/test_vocabulary_store.py
  tests/test_vocabulary_correct.py tests/test_textproc.py tests/test_voicectl.py -q --tb=no` →
  green (bash timeout 560). The existing store suite (72 collected at HEAD — the item's "53" is
  stale; record the LIVE number, never hard-code) passes with zero edits to existing bodies.
- (b) `VocabularyStore.add(term | instead_of=heard)` and `.remove(term | instead_of=heard)` raise
  `VocabularyError` with `.code == "invalid_term"` and a message naming the field
  (`term`/`heard`) when the value contains ANY member of S1's `_UNSAFE_CONTROLS` — pinned for at
  least ESC (`\x1b`), NUL (`\x00`), BEL (`\x07`), RLO (`\u202e`), ZWSP (`\u200b`) and TAB (`\t`).
- (c) The message is fixed-words: it contains the field name and NOT the offending bytes; the
  value is never mutated/stripped (the store raises instead).
- (d) The single-source rule holds: `vocabulary.py` imports `has_unsafe_controls` from `textproc`
  — no local re-implementation of the unsafe set (test-pinned by a grep in L4).
- (e) CLI: `ctl.main(["vocab", "add", "a\x1bb"])` → rc==1, stderr contains `voicectl: vocab:` and
  `invalid_term`, stdout == `""`, and the store file is byte-identical to its pre-call snapshot.
- (f) Fences: NO edits to `textproc.py` (S1 owns the predicate), `streaming.py`/
  `typing_backends.py`/`daemon.py` (S3), `ctl.py` (the existing `_run_vocab` error path already
  gives rc=1 + stderr), README, config.

## User Persona

**Target User**: End user teaching names/jargon with `voicectl vocab add` — gets a clear, safe
rejection instead of a stored term that would later inject control bytes into the focused window.
Internal: **P1.M4.T3.S1** (the predicate's owner) and **P1.M4.T3.S3** (the streaming strip).

**Use Case**: A user pastes a term copied from a web page that carries a zero-width space or a
bidi override (or a shell-escaped `\x1b`). `voicectl vocab add <term>` exits 1 with
`voicectl: vocab: invalid_term: term must not contain control or bidi characters`; nothing is
written; `voicectl vocab list` is unchanged.

**Pain Points Addressed**: Today such a term is silently stored and later emitted verbatim by
`correct()` into typed text — on the system-wide keyboard path an ESC is an escape sequence
(BUG-008; PRD §4.2sexies R.3 "No control bytes … escape sequences").

## Why

- BUG-008 names both halves: `clean()` (S1) AND "vocabulary fields" (this task). Without this
  half, a user-taught term bypasses S1's `clean()` guard at the correction choke points.
- One definition of the unsafe set: S1's `has_unsafe_controls` is the single source; importing it
  (rather than re-deriving the set here) prevents drift between the two guards.
- Rejecting (not stripping) preserves the user's intent: a term with an embedded NUL is a
  copy/paste accident, not a term — a fixed-words error lets the user fix it.

## What

Per the research note (`research/vocab_control_bidi_validation.md`) §2 anchors and §3 decisions.
The exact source is in the Blueprint.

### Success Criteria

- [ ] Gate command green; the new store cases (term × 6 values incl. TAB; heard; remove-path) and
      the CLI case pass; existing test bodies untouched.
- [ ] The rejection message carries the field name and never the raw bytes; nothing is stripped.
- [ ] `vocabulary.py` has exactly one new import — `has_unsafe_controls` from `textproc` — and no
      local control-range definition (L4 grep).
- [ ] `_clean_field`'s docstring documents the control/bidi rejection (DOCS); no README change.

## All Needed Context

### Context Completeness Check

_Pass._ The validator, its two callers, the test parametrizations, the CLI seam
(`ctl.main(argv)` → `_run_vocab`, daemon-less) and the CLI error contract (rc=1, stderr) are all
anchored with line numbers; the S1 predicate is pinned verbatim with a preflight gate; the import
chain is proven cycle-free; the one semantic change (TAB now rejected) is called out explicitly.

### Documentation & References

```yaml
# MUST READ — this task's design record.
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M4T3S2/research/vocab_control_bidi_validation.md
  section: "ALL — §1 the S1 predicate, §2 live anchors, §3 pinned decisions (incl. the TAB change
            and the import-cycle proof), §4 the gate."

# CONTRACT — the predicate this task imports (assume landed; Task 0 verifies).
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M4T3S1/PRP.md
  why: "Integration Points: `from voice_typing.textproc import has_unsafe_controls  (vocabulary
        term/heard validation)`. Signature `has_unsafe_controls(text: str) -> bool`; PURE;
        short-circuits; True for ANY member of _UNSAFE_CONTROLS (C0, DEL+C1, zero-width, bidi …)."
  critical: "S1 Critical #7: a TAB is C0, so has_unsafe_controls('\\t') is True — run the predicate
             on the RAW value (before the whitespace collapse), and do not add a tab exception."

# MUST READ — the file being evolved.
- file: voice_typing/vocabulary.py
  why: "_clean_field :146-156 — the ONE validator for term AND heard in add() (:388) and remove()
        (:433) and for profile names. Current checks: str → newline → collapse → non-empty, each
        raising VocabularyError('invalid_term', '<field> …'). Imports :53-65 are stdlib-only."
  gotcha: "Place the new check AFTER the newline check (so 'a\\nb' keeps its clearer
           'must be single-line' message) and BEFORE `' '.join(value.split())` (which would hide
           tabs/controls). Do not strip — raise."

# READ-ONLY — the predicate's home (S1 lands it; do NOT edit).
- file: voice_typing/textproc.py
  why: "`has_unsafe_controls` :201-207 (S1) over `_UNSAFE_CONTROLS` :186. Its only package import
        is `voice_typing.config` (:35), which is stdlib-only — so
        vocabulary → textproc → config closes no import cycle."
  gotcha: "FENCED. If the preflight finds the predicate missing, STOP (dependency not landed)."

# MUST READ — the tests being extended.
- file: tests/test_vocabulary_store.py
  why: "`bad` parametrization :445 (test_bad_term_raises_invalid_term :446 — asserts
        ei.value.code == 'invalid_term'); test_bad_heard_raises :453 (instead_of path). Helpers:
        VocabularyStore(tmp_path / 'v.json') is the established store-under-test form."
  pattern: "APPEND values to the existing `bad` list; add the heard/remove cases as new test
            functions right below. Do not edit existing bodies."
- file: tests/test_voicectl.py
  why: "Daemon-less CLI pattern :340 (`code = ctl.main([...])`) + `capsys`. There is NO existing
        vocab CLI test — ours is the first. `monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))`
        isolates store_path() (the store tests' own pattern :46-52)."
  gotcha: "ctl._run_vocab prints the success line to stdout only AFTER the store call (:887-889
           catches VocabularyError → stderr + return 1), so stdout must be empty on rejection."

# CONTEXT — the bug being closed.
- docfile: PRD.md   # (the round's bug-fix requirements — read-only)
  section: "§4.2sexies R.3 ('No control bytes … escape sequences'); §4.11 (invalid edits get a
            clear, fixed error). Bug-hunt Issue 7: 'the vocabulary path lets a user store such a
            term (vocab add rejects only newlines) … and in vocabulary fields'."
```

### Current Codebase tree (excerpt)

```bash
voice_typing/vocabulary.py           # EVOLVE: _clean_field + import + docstring (DOCS)
voice_typing/textproc.py             # S1 (in flight) — READ-ONLY (has_unsafe_controls)
voice_typing/ctl.py                  # READ-ONLY (_run_vocab error path already correct)
tests/test_vocabulary_store.py       # APPEND cases (72 collected at HEAD)
tests/test_voicectl.py               # ADD one CLI test
tests/test_vocabulary_correct.py     # existing — must stay green
tests/test_textproc.py               # S1's suite — must stay green
```

### Desired Codebase tree

```bash
voice_typing/vocabulary.py           # + has_unsafe_controls import; _clean_field control/bidi rejection; docstring
tests/test_vocabulary_store.py       # + term × {ESC,NUL,BEL,RLO,ZWSP,TAB} + heard + remove-path cases
tests/test_voicectl.py               # + test_vocab_add_rejects_control_char (rc 1, stderr, stdout empty, file unchanged)
```

### Known Gotchas

```python
# CRITICAL #1 — RUN THE PREDICATE ON THE RAW VALUE, BEFORE THE WHITESPACE COLLAPSE. A TAB is C0
#   (S1 Critical #7): has_unsafe_controls("\t") is True. If the check ran after
#   `" ".join(value.split())` it would never see tabs/other whitespace-class controls.
# CRITICAL #2 — THIS IS THE ONE SEMANTIC CHANGE TO AN EXISTING ACCEPTANCE: "a\tb" is ACCEPTED
#   today (collapses to "a b") and will be REJECTED after this task. That is the honest predicate
#   and the item's "reject, never strip". Before relying on it, grep the suite for any assertion
#   that a tab-containing term/heard IS accepted (the :445 list's "\t\n" is rejected by the
#   newline rule first, so it is unaffected). If such an assertion exists, it encodes the OLD
#   behavior — update it in the same commit and say so.
# CRITICAL #3 — FIXED WORDS, NEVER BYTES. The message is
#   f"{field_name} must not contain control or bidi characters" — do not interpolate `value`
#   (a repr of a bidi override is itself an active bidi sequence in a terminal). Tests assert the
#   message names the field and does not contain the offending substring.
# CRITICAL #4 — DO NOT STRIP. Replacing/deleting the control char would silently mutate a
#   user-taught term. The store raises `invalid_term`; the file is untouched.
# CRITICAL #5 — SINGLE SOURCE. Import `has_unsafe_controls` from textproc; never define a local
#   control-range set in vocabulary.py (L4 greps for it). This is the first package-internal
#   import in the stdlib-only vocabulary.py — cycle-free: textproc's only package import is
#   config (stdlib-only), and config imports nothing from the package.
# CRITICAL #6 — ORDER OF CHECKS: str → newline → control/bidi → collapse → non-empty. Keeps the
#   existing clearer "must be single-line" message for "a\nb" and the type message for non-str.
# CRITICAL #7 — BOTH FIELDS, BOTH OPERATIONS. `_clean_field` is the shared validator for term
#   and instead_of in add() (:388) and remove() (:433) — pin the heard case and the remove case,
#   not just `add(term)`.
# GOTCHA #8 — THE ITEM'S "53 EXISTING STORE TESTS" IS STALE: test_vocabulary_store.py collects 72
#   at HEAD. Record the live count in the commit message; never hard-code a count in a test.
# GOTCHA #9 — CLI TEST ISOLATION: monkeypatch XDG_CONFIG_HOME to tmp_path (NOT HOME) so
#   store_path() lands under the test's temp dir; the test must never touch the real
#   ~/.config/voice-typing/vocabulary.json.
# GOTCHA #10 — GNU timeout + .venv/bin/python on every command (AGENTS.md Rule 1; zsh aliases).
```

## Implementation Blueprint

### Data models and structure

No new dataclasses. The change is one validator branch reusing the existing `VocabularyError(code,
message)` with code `invalid_term`.

### `_clean_field` after the change (implement verbatim)

```python
from voice_typing.textproc import has_unsafe_controls  # P1.M4.T3.S1: the ONE definition of the unsafe set


def _clean_field(value, field_name: str) -> str:
    """Normalize a user-supplied term/heard/profile name.

    str, single-line, non-empty after strip; internal whitespace runs collapsed.
    Multi-line is rejected (a term is one line); ``"  a   b  "`` → ``"a b"``.
    Control and bidi characters (ESC/NUL/BEL, zero-width, bidi overrides — the set
    defined by ``textproc.has_unsafe_controls``) are REJECTED with a fixed-words
    message; a user-taught term is never silently stripped. Tabs are controls.
    """
    if not isinstance(value, str):
        raise VocabularyError("invalid_term", f"{field_name} must be a string")
    if "\n" in value or "\r" in value:
        raise VocabularyError("invalid_term", f"{field_name} must be single-line")
    if has_unsafe_controls(value):  # RAW value — before the collapse could hide tabs/controls
        raise VocabularyError("invalid_term", f"{field_name} must not contain control or bidi characters")
    cleaned = " ".join(value.split())
    if not cleaned:
        raise VocabularyError("invalid_term", f"{field_name} must not be empty")
    ...  # (existing remainder unchanged)
```

### Implementation Tasks

```yaml
Task 0: PREFLIGHT (no mutation)
  - RUN:
      env -u WAYLAND_DISPLAY timeout 60 .venv/bin/python -c "from voice_typing.textproc import \
        has_unsafe_controls as h; assert h('\x1b') and h('\u202e') and h('\t') and not h('ab'); print('S1 ok')"
      timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_store.py tests/test_voicectl.py -q --tb=no | tail -1
      timeout 60 .venv/bin/python -m pytest tests/test_vocabulary_store.py --collect-only -q | tail -1   # RECORD the live count
      grep -nE '\\"[^"]*\\t[^"]*\\\"' tests/test_vocabulary_store.py | grep -vi 'raises\|bad' | head   # any tab-ACCEPTANCE assertion?
  - EXPECTED: S1's predicate present (else STOP — dependency not landed); baseline green; no
    tab-acceptance assertion (Critical #2). RECORD the baseline count.

Task 1: tests/test_vocabulary_store.py — EXTEND FIRST (TDD RED).
  a) Append to the `bad` list at :445: "a\x1bb", "a\x00b", "a\x07b", "a\u202eb", "a\u200bb", "a\tb".
  b) ADD test_bad_heard_control_char_raises_invalid_term: s.add("foo", instead_of="b\x1bar") and
     instead_of="x\u202ey" → code "invalid_term"; the message contains "heard" and NOT "\x1b".
  c) ADD test_remove_rejects_control_char_in_fields: s.add("foo", instead_of="bar"); then
     s.remove("foo", instead_of="b\x00ar") and s.remove("f\x07oo", instead_of="bar") → "invalid_term";
     the listing still contains the original entry.
  d) ADD test_control_char_message_is_fixed_words: for term="a\u202eb": "term" in str(ei.value)
     and "a\u202eb" not in str(ei.value) and "control or bidi" in str(ei.value).
  DO NOT: edit existing test bodies; assert the raw bytes appear anywhere; touch textproc.py.

Task 2: EVOLVE voice_typing/vocabulary.py per the Blueprint (import + the one check + docstring)
        → the store suite GREEN.

Task 3: ADD the CLI test to tests/test_voicectl.py:
  def test_vocab_add_rejects_control_char(tmp_path, monkeypatch, capsys):
      monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
      assert ctl.main(["vocab", "add", "hyprland"]) == 0          # seed a valid entry
      path = tmp_path / "voice-typing" / "vocabulary.json"; before = path.read_bytes()
      capsys.readouterr()
      rc = ctl.main(["vocab", "add", "a\x1bb"])
      out, err = capsys.readouterr()
      assert rc == 1 and out == "" and "voicectl: vocab:" in err and "invalid_term" in err
      assert "\x1b" not in err
      assert path.read_bytes() == before                            # store file unchanged
  (The `$'a\x1bb'` shell form in the item is the same string; the test passes it as a Python
  literal — no shell involved.)

Task 4: VALIDATE (below). Commit if directed:
        "P1.M4.T3.S2: reject control/bidi chars in vocabulary term/heard (invalid_term, fixed words)".
```

### Integration Points

```yaml
CONSUMES (landed by S1): "voice_typing.textproc.has_unsafe_controls — the single unsafe-set predicate"
CONSUMED BY (unchanged): "ctl._run_vocab already maps VocabularyError → stderr + rc 1 (ctl.py:887-889);
                          P1.M4.T3.S3 strips at the streaming choke point"
NOT WIRED HERE: "no ctl.py / textproc.py / streaming.py / daemon.py / README / config changes"
```

## Validation Loop

```bash
cd /home/dustin/projects/voice-typing
# L1 syntax + purity (fresh interpreter: the new package import must not pull heavy deps)
timeout 60 .venv/bin/python -m py_compile voice_typing/vocabulary.py tests/test_vocabulary_store.py tests/test_voicectl.py && echo "L1 OK"
env -u WAYLAND_DISPLAY timeout 60 .venv/bin/python -c "import voice_typing.vocabulary as v, sys; \
  assert not any(m.startswith(('torch','ctranslate2','realtimestt')) for m in sys.modules); print('pure import ok')"

# L2 focused (fast iterate)
timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_store.py -q

# L3 THE ITEM GATE (bash timeout 560)
timeout 500 .venv/bin/python -m pytest tests/test_vocabulary_store.py tests/test_vocabulary_correct.py \
  tests/test_textproc.py tests/test_voicectl.py -q --tb=no

# L4 scope guard + single-source check
git status --porcelain    # ONLY: vocabulary.py(M), test_vocabulary_store.py(M), test_voicectl.py(M)
git diff --stat voice_typing/textproc.py voice_typing/ctl.py voice_typing/streaming.py voice_typing/daemon.py README.md | wc -l   # 0
grep -n "has_unsafe_controls" voice_typing/vocabulary.py          # the import + the one call site
! grep -nE "_UNSAFE_CONTROL|range\(0x|\\\\x1b" voice_typing/vocabulary.py   # NO local control-set definition
```

## Final Validation Checklist

- [ ] L1–L4 green; the item gate passes; fenced files untouched; existing test bodies unedited.
- [ ] term AND heard, in add AND remove, reject ESC/NUL/BEL/RLO/ZWSP/TAB with `invalid_term`.
- [ ] Message names the field, never the bytes; nothing stripped; store file unchanged on rejection.
- [ ] CLI: rc==1, stderr `voicectl: vocab: … invalid_term`, stdout empty (pinned by the new test).
- [ ] Single source: the predicate is imported from textproc; no local set.
- [ ] Docstring updated (DOCS); no README change; live test count recorded (not "53").

## Anti-Patterns to Avoid

- ❌ Don't run the check after the whitespace collapse (hides tabs/controls) or add a tab exception.
- ❌ Don't strip/replace the offending character — reject; a user-taught term is never mutated.
- ❌ Don't echo the raw value in the error message or the log.
- ❌ Don't re-define the control ranges in vocabulary.py — import S1's predicate.
- ❌ Don't test only `add(term)` — pin the heard path and the remove path too.
- ❌ Don't edit textproc.py/ctl.py/README or existing test bodies; don't run commands without GNU
      timeout + `.venv/bin/python`.

---

**Confidence Score: 9/10.** A small, fully-anchored change: the validator, both callers, the test
parametrizations, the daemon-less CLI seam and its error contract are pinned with line numbers; the
S1 predicate is stated verbatim with a STOP gate; the import cycle is proven absent; the one
semantic change (TAB now rejected) is explicit with a preflight grep. −1: S1 lands in parallel
(mitigated by Task 0) and the live store-test count must be recorded rather than the item's stale
"53".

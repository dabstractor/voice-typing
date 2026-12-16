# PRP — P1.M4.T3.S1: `textproc.strip_unsafe_controls` / `has_unsafe_controls` + apply in `clean()` (BUG-008)

## Goal

**Feature Goal**: Close BUG-008 — the control-byte guard before keystroke injection. Add to
`voice_typing/textproc.py` two PURE functions driven by ONE explicit, documented code-point set —
`strip_unsafe_controls(text) -> str` (delete) and `has_unsafe_controls(text) -> bool` (predicate) —
covering C0 `U+0000–U+001F`, C1 `U+0080–U+009F`, zero-width `U+200B–U+200D`/`U+2060`/`U+FEFF`, and
bidi `U+202A–U+202E`/`U+2066–U+2069` — and apply the strip in `clean()` step 1 so that only cleaned
text can ever reach the typing backends (PRD §4.7 intent; §4.2sexies R.3 "No control bytes …
escape sequences"). Clean text stays **byte-identical** to today; the pinned whitespace contract is
preserved. The two functions are the shared primitives P1.M4.T3.S2 (vocabulary validation) and
P1.M4.T3.S3 (streaming choke point) MUST import — never re-implement the set.

**Deliverable** (1 MODIFY source + 1 MODIFY tests; NO new files):
1. `voice_typing/textproc.py` — ADD `_UNSAFE_CONTROL_RANGES` (documented tuple of inclusive
   `(lo, hi)` pairs) + the precomputed `_UNSAFE_CONTROLS: frozenset[str]`; ADD
   `strip_unsafe_controls(text: str) -> str` and `has_unsafe_controls(text: str) -> bool`; CHANGE
   `clean()` step 1 to `cleaned = strip_unsafe_controls(" ".join(text.split()))` (join FIRST, strip
   SECOND — see Why); UPDATE the module docstring PIPELINE list (step 1) + `CONSUMED BY` + the
   `clean()` docstring (Mode A docs).
2. `tests/test_textproc.py` — APPEND a control-byte section (~14 cases; the existing 31 bodies
   UNCHANGED).

**Success Definition**:
- (a) `timeout 120 .venv/bin/python -m pytest tests/test_textproc.py -q` → green (baseline 31
  passed; ~45 after); the existing 31 test bodies are byte-identical (regression proof for the
  whitespace contract) — OBSERVED by the L4b removed-lines check: `git diff -U0 HEAD --
  tests/test_textproc.py | grep -E '^-[^-]'` yields EXACTLY one line, the old :16 import.
- (b) `strip_unsafe_controls`: `'hello \x1b[31mworld'` → `'hello [31mworld'`; `'nul\x00byte'` →
  `'nulbyte'`; `'zero\u200bwidth'` → `'zerowidth'`; `'a\u202Ecb\u202C'` → `'acb'`; C1 (`'\x85'`,
  `'\x9f'`) removed; ZWJ (`\u200d`), word-joiner (`\u2060`), BOM (`\ufeff`) removed; bidi isolates
  (`\u2066`–`\u2069`) removed. Clean text is returned IDENTICAL (Unicode letters/digits/emoji/
  punctuation untouched); `""` → `""`.
- (c) `has_unsafe_controls`: True for at least one member of EVERY range group (`\x00`, `\x9f`,
  `\u200b`, `\u2060`, `\ufeff`, `\u202a`, `\u2069`); False for clean text (`"Hello, world!"`,
  `"café naïve 🐍"`).
- (d) `clean()` applies the strip: the four item vectors pass THROUGH `clean()` with a default
  `FilterConfig()`; `min_chars` applies to the STRIPPED result (`'a\x00'` + `min_chars=2` → `None`;
  `'ab\x00'` → `'ab'`); the blocklist still matches after stripping (`'bye\x00'` → `None`).
- (e) **Whitespace contract preserved**: `clean("Hello\tworld") == "Hello world"` and the
  trailing-newline collapse test stay green (join-first order); clean text byte-identical to today
  (explicit identity assertions on multi-word Unicode text).
- (f) Both functions are PURE (no I/O, no regex required), O(n), share ONE set object; no new
  dependency; `textproc.py` stays stdlib-only.
- (g) Docs: module docstring PIPELINE step 1 + `clean()` docstring describe the control-byte/bidi
  strip and the ORDER (whitespace-class controls collapse via the join; non-whitespace controls are
  deleted); `CONSUMED BY` names P1.M4.T3.S2 (predicate) and P1.M4.T3.S3 (strip).
- (h) Fences: NO edits to `vocabulary.py` (S2), `streaming.py`/`typing_backends.py`/`daemon.py`
  (S3 / daemon), `editor_protocol.py` (T2.S1, in flight), config, README.

## User Persona

**Target User**: Internal — **P1.M4.T3.S2** imports `has_unsafe_controls` to reject control/bidi
chars in `vocab add` term/heard fields; **P1.M4.T3.S3** imports `strip_unsafe_controls` at the
streaming `type_text` choke point. End users: no ESC/NUL/BEL/zero-width/bidi character can be typed
into the focused window from a decoded final (defense-in-depth; faster-whisper rarely emits them,
but `vocab add` can store them today).

**Use Case**: A final containing `hello \x1b[31mworld` (or a vocabulary term with `\u202E`) reaches
`clean()` → step 1 collapses whitespace, then deletes the ESC → `"hello [31mworld"` is typed as
visible text instead of an ANSI color escape; `min_chars`/blocklist evaluate the stripped result.

**Pain Points**: (1) Today `clean()` step 1 is only `" ".join(text.split())` — non-whitespace
controls pass verbatim to `type_text` (typing_backends.py applies no filtering; `clean()` is the only
guard on the final paths daemon.py:2308/:4184). (2) Three downstream tasks need the SAME set —
without one exported primitive they would drift.

## Why

- **Defense-in-depth before keystroke injection** (PRD §4.7 intent + R.3 delivery rule): a decoded
  ESC typed into a terminal is an escape sequence; a bidi override spoofs displayed text.
- **ONE set, three consumers**: exporting the primitives from textproc (the existing normalizer)
  makes the set single-sourced; S2/S3 import rather than re-implement (the item's MUST).
- **Join-first preserves the pinned whitespace contract.** The existing tests pin
  `"Hello\tworld" → "Hello world"` and newline collapse. `\t\n\r` are C0 controls AND whitespace;
  deleting them before the join would fuse words (`"Helloworld"`). Running the strip AFTER the join
  means whitespace-class controls have already become spaces (untouched by the strip) while every
  non-whitespace control (ESC/NUL/BEL/C1/zero-width/bidi) is deleted — all four item vectors pass
  under this order. (One documented nuance: U+0085 NEL is C1 AND Unicode whitespace → join-first
  collapses it to a space as today; the standalone `strip_unsafe_controls('\x85')` still deletes it.)
- **Tiny, pure, fenced.** Two functions + one constant + a one-line step-1 change; the parallel
  T2.S1 edits `editor_protocol.py` only (disjoint).

## What

Per research §2/§3/§6. Exact code below.

### Success Criteria

- [ ] (a)–(h) above; `tests/test_textproc.py` green with the 31 existing bodies unchanged.
- [ ] Item vectors pass through both the direct strip and `clean()`; `min_chars` on the stripped result.
- [ ] Whitespace contract preserved; clean text byte-identical.
- [ ] One shared set object; docs updated; fences held.

## All Needed Context

### Context Completeness Check

_Pass._ The file is 174 lines and quoted at every edit point; the exact set, the two functions, the
step-1 change, the order rationale (with the tab/newline conflict resolved), and the test vectors
are all pinned; the validation commands are executable (baseline verified this round: 31 passed).

### Documentation & References

```yaml
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M4T3S1/research/control_byte_guard_design.md
  why: "§1 today's behavior, §2 the ONE set, §3 order semantics, §4 downstream importers, §5 test
        vectors, §6 the tab/newline order question RESOLVED (join first, strip second)."
  section: "ALL"
- file: voice_typing/textproc.py
  why: "MODIFY. Module docstring PIPELINE :7-14 (step 1 text) + CONSUMED BY :26-30. `clean()` :44-74
        — step 1 is `cleaned = \" \".join(text.split())` at :60 (THE line to change); min_chars gate
        :63 reads `cleaned`; blocklist :69-72. Pure stdlib (`from __future__`, FilterConfig import
        :35). Place the ranges + frozenset + two functions AFTER the `_TRAILING_PUNCT` block (~:38-42)
        and BEFORE `clean()`."
  gotcha: "Do NOT touch apply_streaming_guards/_begins_preferred_term/_SENTENCE_TERMINALS (:85+).
           Do NOT change the join expression itself — only wrap it with the strip."
- file: tests/test_textproc.py
  why: "APPEND. 31 tests; imports at :15-16 (`from voice_typing.textproc import apply_streaming_guards,
        clean`) — REPLACE this import line IN PLACE with the same line plus `has_unsafe_controls,
        strip_unsafe_controls` (the L4b check requires exactly ONE removed line; do NOT add a second
        import line). The whitespace
        tests :23-42 (`test_tabs_are_whitespace_too` asserts \"Hello world\") MUST stay green."
  gotcha: "Do not edit existing bodies. New tests go in a clearly delimited section at the end."
- file: voice_typing/config.py
  why: "FilterConfig :531 (min_chars=2 :535; blocklist :539). READ-ONLY — consumed by clean()."
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M4T2S1/PRP.md
  why: "Contract: the parallel item edits ONLY voice_typing/editor_protocol.py + tests/
        test_editor_protocol.py. Disjoint — no conflict. Do not touch those files."
```

### Current → Desired tree

```bash
voice_typing/textproc.py    # MODIFY: +_UNSAFE_CONTROL_RANGES, +_UNSAFE_CONTROLS, +strip_unsafe_controls, +has_unsafe_controls, clean() step 1 wrapped, docstrings
tests/test_textproc.py      # APPEND ~14 control-byte cases (existing 31 unchanged)
# NOTHING ELSE: no vocabulary.py / streaming.py / typing_backends.py / daemon.py / editor_protocol.py / config / README
```

### Known Gotchas

```python
# CRITICAL #1 — JOIN FIRST, STRIP SECOND. `cleaned = strip_unsafe_controls(" ".join(text.split()))`.
#   `\t\n\r` are C0 controls AND whitespace: a strip-before-join would DELETE them and fuse words,
#   breaking the pinned test_tabs_are_whitespace_too ("Hello\tworld" -> "Hello world") and real ASR
#   output. After the join they are already spaces, so the strip cannot touch them. All four item
#   vectors pass under this order. Document it.
# CRITICAL #2 — ONE SET OBJECT. Both functions iterate the SAME precomputed frozenset built from the
#   documented ranges tuple. No regex-vs-set drift. S2/S3 import these — never re-implement.
# CRITICAL #3 — THE SET IS EXACTLY: C0 U+0000-U+001F; C1 U+0080-U+009F; U+200B-U+200D, U+2060,
#   U+FEFF; U+202A-U+202E, U+2066-U+2069. Do NOT add U+00AD (soft hyphen — legitimate in words),
#   U+200E/U+200F (LRM/RLM — debatable; out of contract), or any format char outside the contract.
# CRITICAL #4 — DELETE, NEVER REPLACE WITH A SPACE. 'nul\x00byte' -> 'nulbyte'. (NUL/ESC are not
#   word separators; inserting a space would change typed text.)
# CRITICAL #5 — min_chars AND blocklist evaluate the STRIPPED+joined result (they read `cleaned`,
#   which is now the stripped string) — pin: 'a\x00' with min_chars=2 -> None.
# CRITICAL #6 — BYTE-IDENTICAL ON CLEAN TEXT. strip is a no-op on text with no set members; the join
#   is unchanged. Assert identity on multi-word Unicode text (letters/digits/emoji/punctuation).
# CRITICAL #7 — has_unsafe_controls("\t") is True (tab IS C0). That is the honest predicate; S2 may
#   use it to reject controls in stored terms (tabs in a vocabulary term are undesirable anyway).
#   Document in the docstring; do NOT special-case whitespace in the predicate.
# GOTCHA #8 — GNU timeout (120) + .venv/bin/python -m pytest; bash timeout 180. Pure unit test; no daemon.
```

## Implementation Blueprint

### Data models and structure

```python
# voice_typing/textproc.py — place after _TRAILING_PUNCT (~:38-42), before clean().

# ONE explicit, documented code-point set — the single source of truth for the control-byte/bidi
# guard (BUG-008; PRD §4.7 intent, §4.2sexies R.3 "No control bytes ... escape sequences").
# Inclusive (lo, hi) ranges. Consumers (P1.M4.T3.S2 vocabulary validation, P1.M4.T3.S3 streaming
# choke point) MUST import the two functions below — never re-implement this set.
_UNSAFE_CONTROL_RANGES: tuple[tuple[int, int], ...] = (
    (0x0000, 0x001F),  # C0 controls: NUL, BEL, ESC (ANSI/escape sequences in a terminal) ...
    (0x0080, 0x009F),  # C1 controls (8-bit escape sequences)
    (0x200B, 0x200D),  # zero-width space / non-joiner / joiner (invisible, corrupts typed text)
    (0x202A, 0x202E),  # bidi embedding / override / pop (display spoofing: RLO)
    (0x2060, 0x2060),  # word joiner
    (0x2066, 0x2069),  # bidi isolates (LRI/RLI/FSI/PDI)
    (0xFEFF, 0xFEFF),  # zero-width no-break space (BOM)
)
_UNSAFE_CONTROLS: frozenset[str] = frozenset(
    chr(cp) for lo, hi in _UNSAFE_CONTROL_RANGES for cp in range(lo, hi + 1)
)


def strip_unsafe_controls(text: str) -> str:
    """Delete every control/bidi code point in _UNSAFE_CONTROLS (BUG-008). PURE.

    DELETE, never replace with a space: 'nul\\x00byte' -> 'nulbyte'. Clean text is returned
    identically. Note: \\t\\n\\r are C0 members — clean() runs the whitespace join BEFORE this
    strip so those collapse to spaces instead of being deleted (word fusion).
    """
    return "".join(ch for ch in text if ch not in _UNSAFE_CONTROLS)


def has_unsafe_controls(text: str) -> bool:
    """True iff `text` contains any member of _UNSAFE_CONTROLS (BUG-008). PURE; short-circuits.

    Honest about ALL members: a tab is C0, so has_unsafe_controls("\\t") is True. Callers that only
    care about visible corruption may compare len(text) vs len(strip_unsafe_controls(text)).
    """
    return any(ch in _UNSAFE_CONTROLS for ch in text)
```

### `clean()` step 1 change (the ONLY body line changed)

```python
    # Step 1: strip() + drop trailing newlines + collapse internal whitespace runs to single
    # spaces, THEN delete control/bidi code points (BUG-008). ORDER MATTERS: the join runs FIRST
    # so whitespace-class C0 controls (\t\n\r) collapse to spaces as before; the strip then deletes
    # only the non-whitespace controls (ESC/NUL/BEL, C1, zero-width, bidi). Clean text is unchanged.
    cleaned = strip_unsafe_controls(" ".join(text.split()))
```

Docstring additions: module PIPELINE step 1 → "collapse whitespace runs to single spaces, THEN
delete control/bidi code points (C0/C1 controls, zero-width, bidi overrides — BUG-008; PRD §4.7
intent, §4.2sexies R.3)". `CONSUMED BY` += "`P1.M4.T3.S2` (has_unsafe_controls — vocabulary field
validation) and `P1.M4.T3.S3` (strip_unsafe_controls — the streaming type_text choke point); both
import these primitives and never re-implement the set." `clean()` docstring Args/Returns unchanged;
add one line: "Control/bidi code points are deleted (never replaced) before the length/blocklist gates."

### Implementation Tasks

```yaml
Task 0: PREFLIGHT —
  timeout 120 .venv/bin/python -m pytest tests/test_textproc.py -q | tail -1     # expect: 31 passed
  grep -nE 'strip_unsafe|has_unsafe' voice_typing/textproc.py || echo "ok: free"
  grep -nE 'cleaned = " ".join\(text.split\(\)\)' voice_typing/textproc.py         # exactly ONE hit (:60)
Task 1: tests/test_textproc.py — APPEND (TDD RED), ~14 cases: the 8 direct strip vectors (4 item
        vectors + C1 + ZWJ/WJ/BOM + isolates + clean-identity incl. "" ); 2 predicate cases (every
        range group True; clean Unicode False); clean() passthrough of the 4 item vectors with
        FilterConfig(); min_chars on stripped ('a\x00'→None, 'ab\x00'→'ab'); blocklist after strip
        ('bye\x00'→None); whitespace contract still green (rely on the existing tests + one explicit
        "Hello\tworld" assertion); identity on "café naïve 🐍 — hello, world!".
        DO NOT edit existing bodies. Change the import at :16 IN PLACE (replace
        `from voice_typing.textproc import apply_streaming_guards, clean` with the same line plus
        `has_unsafe_controls, strip_unsafe_controls`) — so `git diff -U0 HEAD -- tests/test_textproc.py`
        shows EXACTLY ONE removed line (the old import) and nothing else from the existing 31 tests
        (verified by L4b).
Task 2: voice_typing/textproc.py per Blueprint (ranges + frozenset + 2 functions + step-1 wrap +
        docstrings) → GREEN.
Task 3: VALIDATE (below). Commit if directed:
  "P1.M4.T3.S1: textproc control-byte/bidi guard — strip_unsafe_controls/has_unsafe_controls, applied in clean()".
```

### Integration Points

```yaml
DOWNSTREAM (NOT this task — they IMPORT these primitives):
  - P1.M4.T3.S2: "from voice_typing.textproc import has_unsafe_controls  (vocabulary term/heard validation)"
  - P1.M4.T3.S3: "from voice_typing.textproc import strip_unsafe_controls  (streaming type_text choke point)"
NOT WIRED HERE: "no vocabulary.py / streaming.py / typing_backends.py / daemon.py / editor_protocol.py edits."
```

## Validation Loop

```bash
cd /home/dustin/projects/voice-typing
# L1 — syntax + purity (stdlib only; no regex/dependency added)
timeout 60 .venv/bin/python -m py_compile voice_typing/textproc.py tests/test_textproc.py && echo "L1 OK"
timeout 60 .venv/bin/python -c "
import sys, voice_typing.textproc as T
assert not any(m in sys.modules for m in ('torch','ctranslate2','realtimestt')), 'heavy import'
assert callable(T.strip_unsafe_controls) and callable(T.has_unsafe_controls)
assert T.strip_unsafe_controls('hello \x1b[31mworld') == 'hello [31mworld'
assert T.strip_unsafe_controls('nul\x00byte') == 'nulbyte'
assert T.strip_unsafe_controls('zero\u200bwidth') == 'zerowidth'
assert T.strip_unsafe_controls('a\u202Ecb\u202C') == 'acb'
assert T.has_unsafe_controls('\x00') and T.has_unsafe_controls('\u2069') and not T.has_unsafe_controls('clean')
from voice_typing.config import FilterConfig
assert T.clean('Hello\tworld', FilterConfig()) == 'Hello world'          # whitespace contract
assert T.clean('nul\x00byte', FilterConfig()) == 'nulbyte'               # strip applied in clean()
assert T.clean('a\x00', FilterConfig(min_chars=2)) is None               # min_chars on stripped
print('L1 contract OK')"

# L2 — THE gate (bash timeout 180)
timeout 120 .venv/bin/python -m pytest tests/test_textproc.py -q | tail -1     # expect ~45 passed, 0 failed

# L3 — consumers unregressed (clean() callers; streaming guards share the module)
timeout 120 .venv/bin/python -m pytest tests/test_streaming_core.py tests/test_zero_diff_rewind.py -q | tail -1 || true
# (any failure here = the step-1 change altered streaming behavior — read first)

# L4 — scope guards
git status --porcelain    # ONLY: voice_typing/textproc.py(M), tests/test_textproc.py(M)
git diff --stat voice_typing/vocabulary.py voice_typing/streaming.py voice_typing/typing_backends.py \
  voice_typing/daemon.py voice_typing/editor_protocol.py voice_typing/config.py README.md | wc -l   # 0

# L4b — PROOF the 31 existing test bodies are unchanged (a pass count CANNOT show this: a silently
#   edited body that still passes looks identical). Compare the working tree to HEAD and list every
#   REMOVED line: exactly one is allowed — the old :16 import. Any other '-' line = an existing body
#   was edited = FAIL. (Working tree is clean apart from the untracked plan dir, so this is exact.)
removed="$(git diff -U0 HEAD -- tests/test_textproc.py | grep -E '^-[^-]' || true)"
expect='-from voice_typing.textproc import apply_streaming_guards, clean'
if [ "$removed" = "$expect" ]; then echo "ok: only the :16 import line was replaced";
else echo "FAIL: an existing test body was edited (or the import was not replaced in place):";
     printf '%s\n' "$removed"; exit 1; fi
# Expected: "ok: only the :16 import line was replaced".
```

## Final Validation Checklist

- [ ] L1–L4 green; `tests/test_textproc.py` green (31 existing bodies unchanged — PROVEN by the
      L4b removed-lines check: exactly one `-` line, the old :16 import — + ~14 new).
- [ ] Item vectors pass through `strip_unsafe_controls` AND `clean()`; `min_chars`/blocklist on the stripped result.
- [ ] Whitespace contract preserved (`"Hello\tworld" → "Hello world"`); clean text byte-identical.
- [ ] ONE shared frozenset from the documented ranges; both functions pure; delete-not-replace.
- [ ] Docs: PIPELINE step 1 + `clean()` docstring + `CONSUMED BY` updated with the ORDER explained.
- [ ] Fences held (no vocabulary/streaming/typing_backends/daemon/editor_protocol/config/README edits).

## Anti-Patterns to Avoid

- ❌ Don't strip BEFORE the whitespace join — `\t\n\r` would be deleted and words fused, breaking the
      pinned whitespace contract. Join first, strip second (Critical #1).
- ❌ Don't build two different sets (regex in one function, frozenset in the other) — ONE set object (Critical #2).
- ❌ Don't replace controls with a space — DELETE (`'nul\x00byte' → 'nulbyte'`) (Critical #4).
- ❌ Don't widen the set beyond the contract (soft hyphen, LRM/RLM, …) — exact ranges only (Critical #3).
- ❌ Don't special-case whitespace in `has_unsafe_controls` (a tab is C0 → True; document it).
- ❌ Don't edit vocabulary.py / streaming.py / typing_backends.py / daemon.py / editor_protocol.py /
      config / README — S2, S3, T2.S1, and docs own them. Don't touch existing test bodies.

---

**Confidence Score: 9/10.** The file is small and fully quoted at every edit point; the set, both
functions, the single changed line, the order rationale (with the tab/newline conflict explicitly
resolved in favor of the existing pinned contract), and the test vectors are all pinned; the
baseline (31 passed) was verified this round. −1: the join-first order is a judgment call that
differs from the item's literal "before the whitespace join" phrasing — it is justified by the
pinned whitespace tests (which would otherwise fail) and documented as the decision; if the
orchestrator prefers strip-first, the existing whitespace tests must be re-pinned (flagged, not
silently chosen).

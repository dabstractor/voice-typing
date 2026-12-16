# P1.M4.T3.S1 — control-byte/bidi guard in textproc (verified at HEAD)

All anchors re-grepped this round. `voice_typing/textproc.py` = 174 lines, pure stdlib;
`tests/test_textproc.py` = 31 tests, baseline **31 passed in 0.03s**.

## 1. Today's behavior (BUG-008 repro confirmed in the item contract)

`clean()` step 1 is only `cleaned = " ".join(text.split())` (textproc.py:60). `str.split()` treats
`\t\n\r\x0b\x0c` + Unicode whitespace as separators (so those are collapsed/removed by the join), but
every OTHER control passes verbatim: C0 `\x1b`/`\x00`/`\x07`, C1 `\x80-\x9f`, zero-width `U+200B`,
bidi `U+202E`/`U+202C`. `typing_backends.py` applies no filtering (grep: 0 hits for strip_unsafe/
has_unsafe). `clean()` is called only on the final paths (daemon.py:2308 and :4184).

## 2. The ONE code-point set (explicit, documented — the single source of truth)

Ranges (inclusive), as a module-level tuple of `(lo, hi)` pairs, documented in the docstring:

| class | ranges | why |
|---|---|---|
| C0 controls | `U+0000–U+001F` | ESC/NUL/BEL etc. — "No control bytes … escape sequences" (§4.2sexies R.3) |
| C1 controls | `U+0080–U+009F` | the 8-bit control range (C1 escape sequences) |
| zero-width | `U+200B–U+200D`, `U+2060`, `U+FEFF` | ZWSP/ZWNJ/ZWJ/word-joiner/BOM — invisible, corrupt typed text |
| bidi controls | `U+202A–U+202E`, `U+2066–U+2069` | embedding/override/isolates — spoofing class |

Implementation: a precomputed `frozenset` built from the ranges (`_UNSAFE_CONTROLS`), so membership
is O(1) and the set is one object both functions iterate. `strip_unsafe_controls(text)` = `"".join(
ch for ch in text if ch not in _UNSAFE_CONTROLS)` (pure, no regex dependency needed; a compiled
regex character class is an acceptable equivalent as long as BOTH functions use the SAME source).
`has_unsafe_controls(text)` = `any(ch in _UNSAFE_CONTROLS for ch in text)` (short-circuits).

## 3. Order in clean() (documented)

Step 1 becomes: `text = strip_unsafe_controls(text)` FIRST, THEN `" ".join(text.split())`. Why this
order: `\t\n\r` are in the C0 set and are ALSO whitespace — stripping them first removes them
outright rather than collapsing them to a space. That is the desired semantics ("`'hello \x1b[31mworld'`
→ `'hello [31mworld'` — ESC removed, the `[31m` tail survives as visible text; `'nul\x00byte'` →
`'nulbyte'` — NUL removed with NO space inserted). If the join ran first, a `\t` would become a
space; since the join runs after, `\t` is simply gone. For ordinary text (no controls) the result
is BYTE-IDENTICAL to today: `strip` is a no-op and the join is unchanged — pinned by the existing 31
tests staying green + an explicit identity test. `min_chars` applies to the STRIPPED+joined result
(as today — the gate reads `cleaned`). Document: step 1 is now "strip unsafe controls, then strip()
+ collapse whitespace".

## 4. Exports / downstream (importers MUST import, never re-implement the set)

- P1.M4.T3.S2 (vocabulary validation): `from voice_typing.textproc import has_unsafe_controls`.
- P1.M4.T3.S3 (streaming choke point): `from voice_typing.textproc import strip_unsafe_controls`.
`vocabulary.py:150-154` today rejects only `\n`/`\r` — that is S2's edit, NOT this task's.

## 5. Tests (APPEND to tests/test_textproc.py; existing 31 bodies UNCHANGED)

Direct (strip): `'hello \x1b[31mworld'` → `'hello [31mworld'`; `'nul\x00byte'` → `'nulbyte'`;
`'zero\u200bwidth'` → `'zerowidth'`; `'a\u202Ecb\u202C'` → `'acb'`; C1 (`'\x85'` NEL is C1 → removed,
whereas today `str.split()` treats U+0085 as whitespace and would SPACE-join — assert removed, no
space); ZWJ/BOM/word-joiner removed; clean text identity (`"Hello, world!"` unchanged; Unicode
letters/digits/emoji/punctuation untouched — e.g. `'café naïve 🐍'` identical); `""` → `""`.
Predicate (has): True for each class (one per range group: `\x00`, `\x9f`, `\u200b`, `\u2060`,
`\ufeff`, `\u202a`, `\u2069`), False for clean text incl. tab/newline/space (`\t` is NOT in the
predicate's "unsafe" answer? — DECISION: `\t\n\r` ARE in the C0 set, so `has_unsafe_controls("\t")`
is True; document that callers wanting only "visible-corrupting" controls may check `strip` deltas).
Through clean(): the four item vectors (`clean('hello \x1b[31mworld', cfg) == 'hello [31mworld'`,
etc.); `min_chars` applies to the stripped result (`'a\x00'` with min_chars=2 → None; `'ab\x00'` →
`'ab'`); blocklist still works on stripped text; the existing `test_tabs_are_whitespace_too`
(`"Hello\tworld"` → `"Hello world"`) — VERIFY it stays green: with strip-first, `\t` is REMOVED
→ `"Helloworld"`, NOT `"Hello world"`. **This is an ORDER CONFLICT** — see §6.

## 6. The tab/newline order question (RESOLVED — keep the existing contract)

The existing pinned test `test_tabs_are_whitespace_too` asserts `clean("Hello\tworld") == "Hello world"`
and `test_drops_trailing_newlines_and_collapses` asserts newline collapse. If the strip ran BEFORE
the join, `\t` (a C0 control) would be deleted, yielding `"Helloworld"` — breaking the pinned
whitespace contract (and real ASR output with `\n` between words would fuse words). DECISION: the
whitespace-class C0 controls (`\t\n\r\x0b\x0c` and `\x1c-\x1f`? NO — keep it minimal and exact)
must be EXCLUDED from deletion by the clean() step-1 strip so the join can collapse them. Cleanest
rule that satisfies BOTH the item vectors and the existing tests: **the strip set is the full
documented set (incl. all C0), but `clean()` step 1 runs the JOIN FIRST and the strip SECOND**:
`cleaned = strip_unsafe_controls(" ".join(text.split()))`. After the join, `\t\n\r` are already
spaces, so stripping cannot touch them; the remaining controls (ESC/NUL/BEL/C1/zero-width/bidi) are
removed. Check the item vectors under join-first: `'hello \x1b[31mworld'` → join no-op → strip →
`'hello [31mworld'` ✓; `'nul\x00byte'` → `'nulbyte'` ✓ (NUL is not whitespace); `'zero\u200bwidth'`
→ `'zerowidth'` ✓; `'a\u202Ecb\u202C'` → `'acb'` ✓. And `"Hello\tworld"` → join → `"Hello world"`
→ strip no-op ✓ (existing test green). ONE nuance: U+0085 (NEL, a C1 control) IS Unicode whitespace,
so join-first turns it into a space (today's behavior) rather than deleting it — acceptable and
backward-compatible; the standalone `strip_unsafe_controls('\x85')` still removes it. The item's
"document the order" instruction is satisfied by documenting exactly this: **join first, then strip**
(whitespace-class controls collapse; non-whitespace controls are deleted).

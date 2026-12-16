# Research — P1.M4.T3.S2: reject control/bidi characters in vocabulary `term` and `heard` fields

## §1. The S1 contract being consumed (assume landed; Task 0 verifies)

`voice_typing.textproc.has_unsafe_controls(text: str) -> bool` — PURE, short-circuits; True iff `text`
contains any member of `_UNSAFE_CONTROLS` (precomputed from the documented `_UNSAFE_CONTROL_RANGES`:
C0, DEL+C1, zero-width, bidi overrides/embedding/isolates …). **Honest about ALL members: a TAB is C0,
so `has_unsafe_controls("\t")` is True** (S1 Critical #7) — the validator MUST run it on the RAW
value, which is what makes the new guard correct (S1's note: "S2 may …" — see §3 decision 2).

## §2. Live anchors (verified at HEAD)

| Surface | Anchor | State |
|---|---|---|
| `_clean_field(value, field_name)` | `vocabulary.py:146-156` | str check → `"invalid_term", "<f> must be a string"`; `"\n" in value or "\r" in value` → `"invalid_term", "<f> must be single-line"`; `cleaned = " ".join(value.split())`; empty → `"<f> must not be empty"`. **No control/bidi check** — ESC/NUL/BEL/U+202E pass into the file and `correct()` emits them verbatim. |
| callers of `_clean_field` | `add()` :388, `remove()` :433 (both `term` and `instead_of`), profile names | ONE validator for term AND heard in both add/remove — extending it covers everything the item requires. |
| imports | `vocabulary.py:53-65` | stdlib only (json/os/tempfile/contextlib/dataclasses/pathlib/typing/collections/fcntl). NO `voice_typing.*` import yet. |
| import-cycle safety | `textproc.py:35` → `config.py:38-41` (stdlib only) | `vocabulary → textproc → config` closes no loop (config imports nothing from the package). SAFE. |
| store test | `tests/test_vocabulary_store.py:445-450` | `@pytest.mark.parametrize("bad", ["", "   ", "\t\n", "a\nb", "a\rb", 123, None, ["x"]])` `test_bad_term_raises_invalid_term` — asserts `ei.value.code == "invalid_term"`. Note `"\t\n"` is ALREADY rejected (by the newline rule). |
| heard test | `:453-460` `test_bad_heard_raises` | `instead_of=""` / `instead_of=5` → `invalid_term`. |
| store test count | `pytest --collect-only` | **72** collected in test_vocabulary_store.py at HEAD (the item's "53" is stale — record the live number, do not hard-code). |
| CLI seam | `ctl.py:990` `main(argv=None)`; `:1041-1042` `if argv and argv[0] == "vocab": return _run_vocab(argv[1:])` | DAEMON-LESS: `ctl.main(["vocab", "add", term])` needs NO socket. |
| CLI error contract | `ctl.py:887-889` | `except VocabularyError as e: print(f"voicectl: vocab: {e}", file=sys.stderr); return 1` → rc=1, stderr carries the code, stdout empty (provided the error is raised BEFORE any stdout print — `add` prints its success line only after the store call). |
| CLI test pattern | `tests/test_voicectl.py:340` `code = ctl.main([])` + `capsys` | NO existing vocab CLI test in this file — ours is the first. `XDG_CONFIG_HOME` on tmp_path (monkeypatch.setenv) isolates `store_path()`. |
| `VocabularyError` | `vocabulary.py:69-77` | `(code, message)` — `.code` is what tests assert; `str(e)` renders for the CLI line. |

## §3. Design decisions pinned

1. **Where**: inside `_clean_field`, AFTER the newline check and BEFORE the whitespace collapse — on
   the RAW `value` (so a TAB or any C0 is caught; a later `.split()` would otherwise hide it).
   `raise VocabularyError("invalid_term", f"{field_name} must not contain control or bidi characters")`.
   Fixed words, NEVER the bytes. No silent strip (a user-taught term must not be mutated).
2. **TAB interaction (the one semantic change to an existing rejection)**: today `"a\tb"` is ACCEPTED
   (the whitespace run collapses to `"a b"`). After this task it is REJECTED (`\t` is C0). That is the
   honest, single-sourced predicate per S1 Critical #7 and the item's "reject, never strip". No existing
   store test asserts that a tab-containing term is accepted (verified: the parametrization's `"\t\n"`
   is rejected by the newline rule first) — but the implementer MUST grep for any `"\t"`-acceptance
   assertion before relying on this.
3. **Import**: `from voice_typing.textproc import has_unsafe_controls` — a package-internal import is a
   NEW precedent for the stdlib-only `vocabulary.py`; it is cycle-free (§2) and mandated by the item
   ("the ONE definition of the unsafe set"). Add a one-line comment naming S1 as the source.
4. **Docstring (DOCS)**: `_clean_field`'s "Multi-line is rejected (a term is one line)" → also
   controls/bidi rejected, fixed-words message, never stripped. No README change.
5. **Tests**:
   - store: extend the `bad` parametrization with `"\x1bb"`, `"a\x00b"`, `"a\x07b"`,
     `"a\u202eb"` (RLO), `"a\u200bb"` (ZWSP), `"a\tb"` (TAB — now rejected); each → `invalid_term`.
     Add a `heard` case: `s.add("foo", instead_of="b\x1bar")` → `invalid_term`; and a `remove`
     case: `s.add("foo", instead_of="bar")` then `s.remove("foo", instead_of="b\x00ar")` →
     `invalid_term` (remove's heard goes through the same validator). Assert the message carries the
     field name and does NOT echo the raw bytes.
   - CLI: `tests/test_voicectl.py`: `monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))`;
     `rc = ctl.main(["vocab", "add", "a\x1bb"])` → rc==1; stderr contains `invalid_term` and
     `"voicectl: vocab:"`; stdout == ""; the store file does NOT exist (or is byte-identical to a
     pre-written snapshot — the stronger form: seed a valid entry first, snapshot the bytes, attempt
     the bad add, assert the bytes are unchanged).

## §4. Verify command (the item's gate)

`timeout 500 .venv/bin/python -m pytest tests/test_vocabulary_store.py tests/test_vocabulary_correct.py tests/test_textproc.py tests/test_voicectl.py -q --tb=no`
(bash timeout 560). Focused while iterating: `timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_store.py -q`.

# P1.M4.T3.S3 research — sanitizer at the streaming type_text choke point (BUG-008, stream half)

## §1 Verified anchors (HEAD, S1 landed)

| Fact | Anchor |
|---|---|
| Sanitizer (S1, single source) | `textproc.py:71 strip_unsafe_controls(text) -> str` (DELETE, pure, clean text returned identically; `\t\n\r` are C0 members — deleted when called standalone); `:82 has_unsafe_controls`; `:57 _UNSAFE_CONTROL_RANGES` |
| streaming already imports textproc | `streaming.py:78 import voice_typing.textproc as textproc` — NO new import |
| Module docstring CONSUMES line | `streaming.py:57 CONSUMES: typing_backends.TypingBackend (...)` — append `textproc.strip_unsafe_controls` |
| The ONE choke point | `streaming.py:1042 _safe_type(self, s) -> bool` → `:1045 self._backend.type_text(s)`; failure ⇒ WARNING + `_frozen=True` |
| `_safe_type` call sites (ALL record the string they passed, AFTER success) | `:698→701 self._tail += guarded`; `:742→745 self._tail += piece`; `:788→791/794 self._tail = self._tail[:keep_n] (+ guarded)`; `:968→970 self._tail += delta`; `:997→998/1005` (commit revise) |
| Backspace arithmetic | `:785 self._safe_backspace(len(self._tail) - keep_n)` — counts `_tail` (recorded string) |
| Diff is computed on the RAW partial | `:781 k = _ci_common_prefix_len(vtail, text)` — `text` = raw incoming partial; `_tail` = recorded typed string |
| Public ingest points | `:606 on_partial(self, text)`; `:842 commit(self, final_text)` — no `clean()`/whitespace step on this path (grep: none) |
| Feedback | `:617/:621 update_partial(text)` (raw partial), `:645/:786/:792 update_partial(self._tail)` |
| Hermetic harness | `tests/test_streaming_core.py:28 class RecordingBackend(TypingBackend)` (`type_text` :41, `press_backspace` :46); `_typed(be)` helper; suites `test_streaming_core.py`, `test_streaming_commit.py`, `test_streaming_freeze.py`, `test_textproc.py` = **145 collected** at baseline |
| Real-model suite — NEVER run | `tests/test_streaming.py` |

## §2 The design decision: wrapper-only stripping DESYNCS three things

If the strip lives only inside `_safe_type` (the literal choke point), the backend types
`strip(s)` but every caller still records the UNstripped `s`:
1. `_tail` (bookkeeping) ≠ on-screen text;
2. the next `_safe_backspace(len(self._tail) - keep_n)` over-deletes → **eats user text** (worst class);
3. `_ci_common_prefix_len(vtail, text)` compares stripped `_tail` vs raw `text` → a control byte
   becomes a spurious divergence → an unnecessary mid-utterance rewind (visible-edit regression).

Worked example: partial `"ab\x1b[31m"` → typed `"ab[31m"`. Next partial `"ab\x1b[31m more"`:
wrapper-only ⇒ common prefix `"ab"`, `keep_n=2`, backspace 4, retype `"[31m more"` (correct end
state, spurious rewind). Ingest-strip ⇒ `keep_n=6`, zero backspaces, type `" more"`.

**Resolution (the item's own clause: "if the wrapper strips after the committed text is recorded,
strip before both"):** strip at INGEST — the first line of `on_partial(text)` and of
`commit(final_text)`, BEFORE any diff/guard/bookkeeping — so every downstream string (`_tail`,
`keep_n`, backspace counts, feedback, the string handed to `_safe_type`) is in stripped space and
callers are UNTOUCHED. Keep the literal choke-point strip in `_safe_type` as the enforcement
guarantee ("no control bytes reach any backend from the streaming path") — a no-op in normal
flow, the backstop if any future caller bypasses ingest. Two roles, one predicate.

## §3 Trade-off recorded (not implemented): `\n`/`\t` in a partial

No whitespace normalization exists on the streaming path today, so a decoder-emitted `\n` would be
typed RAW (= Enter in the user's field — forbidden by PRD R.3). Ingest `strip_unsafe_controls`
DELETES it (S1's documented standalone-caller contract ⇒ word fusion) — strictly safer than Enter,
but R.3 says "prose line breaks normalize to a space". A space-collapse is a whitespace-semantics
change inside the diff/debounce engine and is OUT OF THIS ITEM'S CONTRACT ("apply
strip_unsafe_controls"). Record it for the human; do not implement.

## §4 Fences

`typing_backends.py` (the six backends — never strip inside), `daemon.py` (block-mode finals
already `clean()` → stripped via S1), `textproc.py` (S1 owns the predicate), `vocabulary.py`/
`ctl.py` (S2), `tests/test_streaming.py` (real model), README.

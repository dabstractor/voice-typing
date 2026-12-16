# Research note — P1.M4.T4.S1 (correct live partials before the minimal-edit diff)

## Seams (verified live)

- `daemon.py:2590` `_on_partial(text)`: gate → native-slot preview → native-fence/ended-gate returns
  → `self._stream.on_partial(text)` (`:2623`). Runs on the host reader thread. **The ONLY edit point:
  one `text = correct(...)` line immediately before `:2623`** — after every native return, so block
  mode / native sessions never see it (they type no partials; the preview slot keeps raw text).
- `vocabulary.correct(text, rules, *, right_closed: bool)` (`vocabulary.py:517`), keyword-only
  `right_closed`. Pure, no I/O; returns `text` unchanged when empty or no live rule. Whole-word,
  case-insensitive (casefold), longest-match, user's exact casing emitted, no chaining.
  `right_closed=False`: a match ENDING at text end WAITS; only a real non-word right neighbour
  qualifies. Vectors: `tests/test_vocabulary_correct.py` (T11b).
- `streaming.py:591` `StreamingOutput.on_partial`: minimal-edit diff against the DISPLAYED tail
  (`_ci_common_prefix_len` `:134`, `_safe_backspace` `:988-1015`); `_tail` is the displayed string.
  Fast path (docstring `:19`) extends when the new text starts with the tail — zero backspaces.
- INPUT: `self._vocab.rules` — the `_VocabSession` dataclass field (T3.S2 contract, "Ready"; NOT yet
  on the daemon at research time — `grep self._vocab daemon.py` is empty). Default `[]`.
- Fakes: `tests/test_daemon.py:4750` `_FakeStream(tail_len=)`; `tests/test_streaming_core.py:28`
  `RecordingBackend`, `:77` `_make_stream()` → `(stream, backend, fb)`, `_typed(backend)`.

## Why the ordering is load-bearing

The displayed tail is always a CORRECTED partial (every partial passes `correct` first). So the diff
compares corrected-vs-displayed, never raw-vs-corrected:
- `"use Hyperland t"` → correct (right neighbour space known) → `"use hyprland t"`; displayed was
  `"use Hyperland"` (uncorrected: the partial `"use Hyperland"` ended at text end → waited). Common
  prefix = `"use "` (case-insensitive), so the engine backspaces the diverging suffix `"Hyperland"`
  and types `"hyprland t"` — ONE minimal edit at the moment the boundary becomes known.
- The transition happens exactly once: the next partial `"use Hyperland to"` corrects to
  `"use hyprland to"`, which STARTS WITH the displayed tail → pure extension, ZERO backspaces. If
  correction ran AFTER the diff (or on the raw text), the raw `"Hyperland"` would keep re-diverging
  from the displayed corrected tail → a rewrite on every partial. That is the defect this ordering
  prevents, and the test that fails if the line is placed wrong.
- Incomplete `"Hyperlan"` stays as heard (text end, boundary unknown) — correct returns it verbatim.

## Immediate stop

The stop path never calls `_on_partial` (the `:2605` listening gate returns first), so no corrected
partial can arrive after disarm → no rewrite of the tail left by immediate stop. `correct` is pure;
it is never invoked from stop/drain/cancel. A gate test pins it.

## Zero-diff regression

No rules → `rules == []` → `correct` returns the identical object/bytes → every existing streaming
test is byte-identical. Pinned with a real `StreamingOutput` + `RecordingBackend` through the real
daemon `_on_partial`, asserting the call list equals the uncorrected baseline.

## Handoff (OUTPUT)

T4.S2 (finals) MUST use the identical call: `correct(text, self._vocab.rules, right_closed=True)` at
the final acceptance point — so the committed final matches the displayed corrected tail and the
commit is a pure extension. Continuation casing guards run inside the engine on the corrected text
(never on the raw heard form), so they cannot undo the preferred casing.

## Access pattern

`rules = self._vocab.rules if getattr(self, "_vocab", None) else []` — `getattr` guard keeps the
dozens of duck-typed test daemons (which never construct the real `__init__`) working without edits.
Use `Rule`-shaped test doubles: `Rule(heard=..., term=...)` from `vocabulary.py:86`.

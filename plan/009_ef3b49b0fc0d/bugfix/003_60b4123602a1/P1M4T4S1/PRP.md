# PRP — P1.M4.T4.S1: Correct live partials BEFORE the minimal-edit diff (right-boundary rule)

## Goal

**Feature Goal**: Make live-streamed partials honour the user's personal vocabulary (PRD §4.11,
`architecture/personal_vocabulary.md` contract 5) without extra visible edits. In `daemon._on_partial`,
correct the partial with `vocabulary.correct(text, rules, right_closed=False)` **before** it reaches
`StreamingOutput.on_partial`, so the engine's minimal-edit diff always compares a *corrected* candidate
against the *displayed* tail — and the displayed tail is itself always a corrected partial.

**Deliverable** (1 source line-group + 1 test file; everything else fenced):
1. `voice_typing/daemon.py` — **EVOLVE** `_on_partial` (`:2590`): exactly one correction inserted
   immediately before `self._stream.on_partial(text)` (`:2623`), i.e. AFTER all three native returns.
   Update the docstring (one short paragraph: contract 5, the ordering rule, the right-boundary rule).
2. `tests/test_daemon_vocab_partial.py` — **CREATE** (~7 cases; real daemon `_on_partial` + real
   `StreamingOutput` + `RecordingBackend`; `_FakeStream` where only the forwarded text matters).
3. Nothing else. No config/CLI/README changes (DOCS: none). Finals are **P1.M4.T4.S2**.

**Success Definition**:
- (a) `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py tests/test_streaming_core.py
  tests/test_daemon_vocab_partial.py -q --tb=no` → all green (bash tool timeout 560).
- (b) `'Hyperland'` typed live becomes `'hyprland'` in ONE minimal edit, and only once a right
  boundary exists; an incomplete `'Hyperlan'` partial stays as heard (text untouched).
- (c) At most ONE edit per utterance: in production the divergent corrected partial is debounced until the
  divergence persists (or T4.S2's commit does the edit once); once it lands, every later partial is a
  pure extension with zero backspaces.
- (d) A correction never causes a rewrite after an immediate stop: with a tail displayed, a
  correction-bearing partial arriving after `d._listening.clear()` leaves the backend call list and
  the displayed tail unchanged. (The "no `correct` call on stop paths" clause is inspection-only —
  manual check in the Validation Loop.)
- (e) With no rules the behaviour is byte-identical (zero-diff regression): identical backend call list
  through the real daemon `_on_partial`.
- (f) Block mode types nothing (the engine's streaming-disabled path is unchanged; its feedback mirror
  now shows the CORRECTED partial — intended: state.json reflects what the user would see). Native
  slot/fence/ended sessions receive RAW text, because the three native returns precede the correction.

## Why

- **PRD §4.11 contract 5**: "Partials: correct only once the full match has a known right boundary …
  Compare against the text actually displayed when revising a live tail … no extra rewrite of a tail
  left by immediate stop."
- **The ordering is the whole task**: correcting after the diff (or diffing raw text against a
  corrected display) makes every partial re-diverge → a backspace+retype per partial. Correcting first
  bounds it to at most ONE edit per utterance (in production debounced until the divergence persists, or
  done once by the T4.S2 commit); once that edit lands, everything after it is a pure extension.
- Hotword hints (T3.S1/S2) only bias the decoder; `--instead-of` corrections are deterministic and
  land here.

## What

`_on_partial` becomes: gate → native returns → **`text = correct(text, rules, right_closed=False)`** →
`self._stream.on_partial(text)`. Rules come from `self._vocab.rules` (T3.S2's `_VocabSession`, default
`[]`), read with a `getattr` guard so duck-typed test daemons need no change.

### Success Criteria

- [ ] (a)–(f) above, each with a test that fails when the line is misplaced or removed.

## All Needed Context

### Context Completeness Check

_Pass._ The implementer gets the exact line numbers, the exact call, the ordering rationale with a
worked example, the input source, the fakes, and the test matrix.

### Documentation & References

```yaml
- file: voice_typing/daemon.py
  why: the edit site. _on_partial :2590; gate :2605; native slot/fence/ended returns :2610-2621;
       the single call `self._stream.on_partial(text)` :2623.
  gotcha: insert AFTER the native returns (native preview must stay raw). Runs on the reader thread —
          `correct` is pure and fast; add no I/O, locks or logging of text.

- file: voice_typing/vocabulary.py
  why: correct() :517 (keyword-only right_closed), Rule :86, boundary rule :512-513.
  pattern: right_closed=False ⇒ a match ending at text end WAITS; a non-word right neighbour qualifies.
  gotcha: signature is `correct(text, rules, *, right_closed)` — positional `False` is a TypeError.

- file: voice_typing/streaming.py
  why: on_partial :591 diffs against the DISPLAYED `_tail`; _ci_common_prefix_len :134; extend fast
       path (zero backspaces when the new text starts with the tail); _safe_backspace :988-1015.
  gotcha: DO NOT EDIT. The engine already does the minimal edit once fed corrected text.

- file: tests/test_streaming_core.py
  why: RecordingBackend :28 (calls list of ("type", s) / ("bs", n)), _make_stream :77, _typed :92.
- file: tests/test_daemon.py
  why: the existing daemon-construction helpers only. Do NOT use `_FakeStream` (:4750) as `d._stream`
       here — it has only `pending_tail_len()`/`reset_after_cancel()` and NO `on_partial` method, so a
       partial reaching it raises AttributeError and any "sees nothing" assertion would be vacuous.
- file: tests/test_vocabulary_correct.py
  why: T11b vectors — reuse Rule(heard=, term=) construction style.
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/personal_vocabulary.md
  section: contract 5 (lines ~27-30, ~99-101).
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T4S1/research/partial_correction_seam.md
  why: the worked example + zero-diff proof + handoff to T4.S2.
```

### Known Gotchas

```python
# CRITICAL: correct BEFORE the diff. Raw-vs-corrected comparison = a rewrite on every partial.
# CRITICAL: right_closed=False for partials (True is T4.S2's finals-only value).
# CRITICAL: getattr guard — test daemons never run the real __init__, so self._vocab may be absent:
rules = getattr(self, "_vocab", None)
rules = rules.rules if rules is not None else []
# GOTCHA: `correct` returns text unchanged for [] / "" — the zero-diff path needs no special case.
# GOTCHA: never call `correct` on stop/drain/cancel — the left-behind tail must not be rewritten.
# CRITICAL: the EXACT call lists in (b)/(c) and cases (1)-(3) hold only because test_streaming_core's
#   _make_stream() defaults revision_debounce_s=0.0. The PRODUCTION engine (daemon.py:1574-1580) keeps
#   _REVISION_DEBOUNCE_S = 2.0 (streaming.py:96, time.monotonic :228-229): a divergent partial is
#   mirror-only (zero keystrokes, streaming.py:716-723) until the divergence has persisted 2 s. Build
#   the engine via _make_stream() for the exact-list cases; use _make_stream(clock=FakeClock(),
#   revision_debounce_s=2.0) for the debounce case. Production behaviour is NOT "edit on next partial".
# CRITICAL (AGENTS.md): inner `timeout 500` + bash tool timeout 560; --tb=no; no GPU/host needed.
```

## Implementation Blueprint

### Implementation Tasks

```yaml
Task 1: MODIFY voice_typing/daemon.py::_on_partial
  - ADD (immediately before `self._stream.on_partial(text)`):
      rules = getattr(self, "_vocab", None)
      text = correct(text, rules.rules if rules is not None else [], right_closed=False)
  - ADD import: `from voice_typing.vocabulary import correct` beside the existing
    `VocabularyError, default_store` import (:195).
  - EXTEND docstring with the contract-5 paragraph.

Task 2: CREATE tests/test_daemon_vocab_partial.py
  - Real StreamingOutput + RecordingBackend via the daemon's real `_on_partial`; rules injected as
    `d._vocab = SimpleNamespace(rules=[Rule(heard="hyperland", term="hyprland")])`.
  - Every case uses the REAL `StreamingOutput` + `RecordingBackend` (`from test_streaming_core import
    RecordingBackend, _make_stream`), EXCEPT (6), which needs a stand-in with no engine side effects —
    define it in this file: `class _RecStream: def __init__(self): self.partials = []` /
    `def on_partial(self, t): self.partials.append(t)`.
  - Cases: (1) boundary correction = one minimal edit: partials `"use Hyperland"` then
    `"use Hyperland to"` → calls are `type "use Hyperland"`, `bs 9`, `type "hyprland to"` (exactly
    ONE `bs`, count = len("Hyperland")); (2) right-boundary SEQUENCE: `"use Hyperlan"` → typed raw;
    `"use Hyperland"` (FULL match at text end, no right neighbour) → still typed raw, no `bs`;
    `"use Hyperland to"` → corrected (the `bs` + retype appears only here); (3) the NEXT partial
    `"use hyprland to edit"` is a pure extension (no additional `bs`); (4) immediate stop
    (`d._listening.clear()`) as a SEQUENCE: first `d._on_partial("use Hyperland")` -> `[('type', 'use Hyperland')]`;
    then clear; then send the correction-bearing partial `"use Hyperland to"` and assert
    `backend.calls == [('type', 'use Hyperland')]` AND `stream.tail == 'use Hyperland'` (no rewrite of
    the displayed tail); (5) `rules=[]` → call list is
    byte-identical to a rules-free baseline run; (6) native slot set (`d._native_partial_slot =` a
    recorder) → `stream.partials == []` AND the slot holds `_partial_wire_text(raw)`; likewise
    with only `_native_fence` set → `partials == []`; (7) `del d._vocab` → no AttributeError;
    (8) BLOCK MODE: real engine built with `streaming=False` + rules present → zero `type`/`bs`
    calls, and `FakeFeedback` mirror equals the CORRECTED text; (9) DEBOUNCE: `_make_stream(clock=
    FakeClock(), revision_debounce_s=2.0)` -> after `"use Hyperland"` then `"use Hyperland to"` there is
    NO `bs` yet; advance the clock past 2 s and resend `"use Hyperland to"` -> exactly one `bs 9`, then
    the retype; the next partial is a pure extension.
```

### Key pattern

```python
# displayed "use Hyperland" (partial ended at text end → waited)
# new partial "use Hyperland to" → correct → "use hyprland to"
# diff vs displayed: common prefix "use " → ONE edit; next partial extends with ZERO backspaces.
```

## Validation Loop

```bash
ruff check voice_typing/daemon.py tests/test_daemon_vocab_partial.py --fix
ruff format voice_typing/daemon.py tests/test_daemon_vocab_partial.py
timeout 500 .venv/bin/python -m pytest tests/test_daemon_vocab_partial.py -q   # fast iterate (bash 120)
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py tests/test_streaming_core.py \
  tests/test_daemon_vocab_partial.py -q --tb=no                               # GATE (bash 560)
# Mutation checks (prove the tests bite — exact expectations):
#  (A) comment out the `correct(` line      -> (1), (2) FAIL (no correction ever lands);
#                                            (6) stays GREEN (the control: native path is independent).
#                                            (4) does NOT distinguish (A): `correct` is pure and the
#                                            BUG-004 gate returns first -> (4) bites on a gate/cancel
#                                            regression, not on the `correct` line.
#  (B) pass right_closed=True instead      → (2) FAILS ("use Hyperland" at text end gets rewritten
#                                            before its right neighbour is known); (1) stays green.
#  (C) make correct() match bare prefixes  → (2) FAILS ("use Hyperlan" would be rewritten).
# Case (2) ONLY bites against (A)/(B)/(C) as a SEQUENCE — a lone "untouched" assertion is vacuous.
# INSPECTION-ONLY (no automated check can fail for the `correct` line itself — it is pure and the
# BUG-004 gate at daemon.py:2606-2609 returns first): the "no `correct` on stop paths" clause of (d):
rg -n "correct\(" voice_typing/daemon.py   # expect EXACTLY one hit, inside _on_partial after the native returns
```

## Final Validation Checklist

- [ ] Gate command green; ruff clean; `git status --porcelain` shows only the two files.
- [ ] (b)–(f) each pinned; the line sits after all native returns and immediately before `:2623`.
- [ ] No edits to streaming.py / vocabulary.py; no `correct` call on stop paths; no text in logs.

## Anti-Patterns to Avoid

- ❌ Correcting inside `StreamingOutput` or after the diff — breaks the displayed-tail invariant.
- ❌ Passing `right_closed=True` for partials — would rewrite an incomplete word prematurely.
- ❌ Backspacing-and-retyping the whole tail on correction — the engine's minimal diff must do the edit.
- ❌ Assuming `self._vocab` always exists (test doubles) or importing evdev/host code in tests.

## Confidence Score

**9/10** — a one-line seam with a pure function, a worked ordering proof, existing fakes, and a
guarded attribute access. Residual risk: T3.S2 must have landed `self._vocab.rules` (contract says
Ready); the `getattr` guard makes the item safe even if it has not.

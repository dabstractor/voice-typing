# PRP — P1.M1.T1.S1: Reconcile the displayed tail against the guarded whole final (BUG-003)

## Goal

**Feature Goal**: Fix BUG-003 in `StreamingOutput.commit()` — the authoritative correction currently guards only the **correction suffix** against `committed + the speculative typed tail`, so the tail (never terminator-ended at that moment) forces the mid-sentence branch and **eats the final's own sentence period**, which cascades into lowercase, unpunctuated run-on transcripts (reproduced on the PRD's own `utt_simple.wav`/`utt_multi.wav` with the real model). The fix: **guard the entire whitespace-normalized final exactly once against the prior `committed` context** (synthetic separators kept out of the language rule), then diff that guarded target against the displayed tail at character boundaries — never re-guarding the delta, never re-lowercasing a word inside the authoritative final — while preserving every other commit law (zero-rewind extension, minimal rewind of only divergent uncommitted text, no lone-space writes, deferred separator truth, `append_space`, frozen/no-op/failure, repeated-final absorb) and leaving `on_partial` + nonstreaming delivery untouched.

**Deliverable**: Four files:
1. `voice_typing/streaming.py` — `commit()` restructured around a guarded **whole-final target** + tail reconciliation; `_guard_context*` usage in commit retired accordingly; docstring updated.
2. `voice_typing/textproc.py` — `apply_streaming_guards` docstring updated to state the commit-time contract (whole final vs `committed`), behavior unchanged (pure).
3. `tests/test_streaming_commit.py` — replace the contradicted pins (notably `test_commit_extend_strips_spurious_mid_sentence_period` :249 and `:238`'s tail-context claim); add extend/revise/punctuation-only, next-sentence capital, **real** mid-paragraph guard (prior *nonterminal* commit), and independent seeded screen differentials across wobble/debounce.
4. `tests/test_streaming.py` — T8 commit-screen oracle compares the screen to **actual cleaned finals guarded with prior committed context**; controlled three-terminator sequence; targeted `utt_simple`/`utt_multi` GPU qualification with an explicit skip reason.
(Plus README's streaming-correction paragraph **only if** it misstates the guard — Mode A.)

**Success Definition**: (a) `on_partial('Hello there'); commit('Hello there.')` → screen `Hello there ` (period **kept**); three sentences → three terminators and capitalized starts; (b) a real mid-paragraph fragment (prior commit without a terminator) is still lowercased and loses its spurious trailing `.`; (c) the extend path with a guard-lowercased prefix still rewinds zero; a case-only retained mismatch that would change the visible result is not counted as exact truth (minimal rewind); (d) all preserved laws hold (frozen/no-op/failure/repeat/lazy separator/`append_space=false`); (e) `on_partial` behavior unchanged; (f) `test_streaming_commit.py` + `test_streaming_core.py` + `test_streaming_freeze.py` green; T8 runs on a qualified CUDA/asset lane or **skips with an explicit reason**; (g) only the listed files change.

## User Persona

**Target User**: The dictating user in the default system-wide streaming mode — their transcript must keep model-supplied sentence periods and capitalization instead of degrading into `the weather looks good today i need to buy some groceries…`.

**Use Case**: Dictate several sentences; the commit/correction pass lands each authoritative final with its punctuation and the next sentence capitalized.

**Pain Points Addressed**: BUG-003 (Major): corrupted primary output; unit suites green while real output is wrong because the pins encoded the fault and T1/T8 oracles were punctuation/case-insensitive.

## Why

- **PRD §4.2quater "Deterministic guards"** keys BOTH guards on `committed` ("if `committed` does not end a sentence … lowercase the fragment's first word"; "if the casing guard fired … strip one trailing `.`") and scopes the no-period rule to mid-paragraph fragments (acceptance #11, T8c). `committed` is empty at session start → the first sentence keeps its period.
- **The fault (architecture/core.md §BUG-003):** both normal correction paths pass only the suffix to `apply_streaming_guards` with `_guard_context*()` adding the speculative tail to `_committed` (streaming.py:882-884 extend; :902-904 revise; helpers :930-943). The tail never ends in a terminator → always mid-sentence → the final's `.` is stripped. Pinned as "intended" by `test_streaming_commit.py:249-257`.
- **The prescribed fix (core.md):** apply the guard **once to the whole whitespace-normalized final** with the prior `committed` context, before deriving a suffix; keep the synthetic leading separator outside the rule; do **not** re-guard the suffix; compare the displayed tail to the already-guarded target; rewind only the differing tail, never the committed region; no new ASR or punctuation inference.
- **Why whole-final:** guarding a suffix can lowercase a word *inside* the authoritative final (a delta beginning mid-sentence would be re-cased against the tail), and guarding against the tail misclassifies the utterance end. Guarding the whole final against `committed` is the PRD's own definition.

## What

Restructure `commit()`'s two normal paths around one guarded target (`target = apply_streaming_guards(self._committed, text)` computed once, after whitespace normalization and after the deferred-separator prepend is peeled off for the rule), then reconcile the typed tail against `target` with the existing minimal-diff machinery (keeping the lead-separator bookkeeping). Reconcile the contradicted pins, add the new coverage, tighten the T8 oracle, update docstrings (+ README paragraph if wrong).

### Success Criteria

- [ ] `commit()` guards the whole normalized final exactly once against `self._committed` (synthetic separator excluded), and never re-guards the correction delta.
- [ ] Sentence-final periods supplied by the model are preserved at utterance end; the next utterance's capital is preserved (committed ends in a terminator).
- [ ] Real mid-paragraph case (prior nonterminal commit): first cased char lowercased, one spurious trailing `.` stripped — unchanged guard semantics.
- [ ] Zero-rewind extension preserved for correctly guard-lowercased prefixes; case-only retained mismatches that change the visible result get a minimal rewind; rewind never enters committed text; no lone-space writes; deferred separator truth preserved; `append_space=False` paths unchanged.
- [ ] Frozen / no-op (`streaming=False`) / backend-failure / repeated-sentence absorb branches unchanged; `on_partial` + nonstreaming delivery untouched.
- [ ] `test_streaming_commit.py` pins reconciled; new cases + seeded differentials green; `test_streaming_core.py`/`test_streaming_freeze.py` green.
- [ ] T8 oracle tightened; controlled three-terminator sequence passes; `utt_simple`/`utt_multi` punctuation-sensitive run passes on CUDA or skips with a recorded hardware/asset reason.
- [ ] Docstrings updated (Mode A); README paragraph corrected only if it misstates the guard.

## All Needed Context

### Context Completeness Check

_Pass._ The commit() body, both faulty call sites, the guard's exact semantics, the contradicted pins with their current assertions, the T8 seam symbols, the repro sequences (engine + GPU), and the architecture's prescribed reconciliation are all verified below with line numbers. The implementer reads two regions at edit time (pinned by line): `commit()` :781-926 and `_make_stream`/`_typed` :75-98.

### Verified Current State (re-verified this session)

**`voice_typing/streaming.py` `commit()` (:781-926), in order:** `streaming=False → return`; `text = " ".join(final_text.split())` (:821); continuation-separator prepend when tail empty + `_pending_leading_space` + append_space (:822-833, sets `text = " " + text`); `space` (:834); **frozen absorb** (:835-850, no keystrokes, lazy separator via flag); **repeated-last-sentence absorb** (:851-873); **EXTEND** (:874-893): `_ci_startswith(text, vtail)` → `delta = text[len(tail)-lead:]` → `guarded = apply_streaming_guards(self._guard_context_delta(), delta)` ← **FAULT A**; types `guarded + space`, `self._tail += guarded`; empty delta → `_pending_leading_space = True`. **REVISE** (:894-919): `k = _ci_common_prefix_len(vtail, text)`, `keep_n = k + lead` → `guarded = apply_streaming_guards(self._guard_context(self._tail[:keep_n]), text[k:])` ← **FAULT B**; `_safe_backspace(len(tail) - keep_n)`; `_safe_type(guarded + space)`; tail/`_lead_sep` bookkeeping. **Checkpoint** (:920-926): `committed = base + glue + typed + space`; tail cleared; mirror.

**Helpers (:930-943):** `_guard_context(tail)` = `" ".join(committed.strip(), tail)`; `_guard_context_delta()` = `_guard_context(self._tail)`. These exist for `on_partial` too (:662, :695, :735 use them) — **on_partial must keep its current behavior** (the contract), so do NOT delete the helpers; only commit's use changes.

**`textproc.apply_streaming_guards(committed, fragment)`** (pure): context = `committed.rstrip()`; if empty OR ends in `.!?` → fragment verbatim; else lowercase first cased char, then strip exactly ONE trailing `.`.

**Contradicted pins (`tests/test_streaming_commit.py`):** `:238 test_commit_checkpoint_guard_context_is_screen_truth` (asserts the next utterance lands lowercase after a period-eaten commit — encodes the cascade); `:249 test_commit_extend_strips_spurious_mid_sentence_period` (`commit("Done.")` → `committed == "Done "` + next `" next"` lowercase — the PRD's "first sentence keeps its period" contradicted). Helpers: `_make_stream(...)` :75, `_typed(be)` :91, `RecordingBackend`. **Preserve** the rest (minimal rewind :155/:167/:209, fresh :181, not-rate-limited :190, append_space false :264/:275, frozen :288/:304/:455/:479/:493, failure :319/:335/:345, disabled :363, reset :375/:390/:401).

**T8 seam (`tests/test_streaming.py`):** `StreamingHarness` (on_final → `commit`), `_run_streamed` :687, `stream_recorder` fixture (session, real small.en), `test_b_commit_rewind_exact` :1265 (rewind oracle; docstring says reconstruction = "guarded final + trailing space"), `test_c_pause_join` :1294 (guard postconditions), screen invariant `expected_screen = committed + tail` (allow one deferred trailing space) :1048-1053, `G-FUZZY` `_token_overlap` :215, `pytestmark` skip + `_load_deps` :147-193. **Oracle limit:** the current reconstruction compares to `stream.committed`/fuzzy tokens — it never asserts the screen against the *actual decoded finals guarded with prior committed context*, which is how BUG-003 stayed green.

**Repro (PRD h3.2):** engine: `on_partial('Hello there'); commit('Hello there.')` → today screen `Hello there` (period eaten). GPU: `utt_simple.wav` final 'The quick brown fox jumps over the lazy dog.' → SCREEN '…lazy dog ' (trace `bs 8`, `type 'lazy dog '`); `utt_multi.wav` finals `['The weather looks good today.', 'I need to buy some groceries', 'let us meet at the cafe']` → 'the weather looks good today i need to buy some groceries let us meet at the cafe '. Property: 734/… mismatches, all this class, zero over-rewinds.

**Oracle limit to respect (core.md):** `utt_multi.wav` decodes only ONE terminator — a raw GPU test cannot require three; use controlled finals for the strict three-terminator sequence and keep the GPU run punctuation-sensitive but model-faithful.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/core.md
  why: §"BUG-003 — authoritative streaming correction" is the design authority: guard the whole
       normalized final once vs prior committed; separator outside the rule; no suffix re-guard;
       case-only retained prefixes; rewind only the tail; the exact test list; the T8 oracle fix;
       the utt_multi one-terminator caveat; the validation boundary (inner timeout + longer harness
       timeout; GPU harness only; explicit skip reason).
  critical: "No new ASR or punctuation inference — never invent missing terminators; preserve only
            model-supplied punctuation as the guard allows."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/prd_snapshot.md
  why: h3.2 BUG-003 (fault + repro) and h2.5 recommendation ("give the commit's correction suffix the
       PRD casing context (committed, not committed+tail) … flip test_streaming_commit.py:249-257 to
       expect 'Done. ' and add a real-GPU assertion on utt_multi.wav that the screen keeps three
       sentence terminators" — note core.md's caveat refines the utt_multi part to controlled finals).
- file: voice_typing/streaming.py
  why: commit() :781-926 (edit), helpers :930-943 (keep for on_partial; commit stops using them for
        the suffix), _ci_common_prefix_len / _ci_startswith (reuse), _safe_type/_safe_backspace laws.
  pattern: "All state under self._lock; synthetic separator tracked by _lead_sep and peeled via
            vtail = tail[1:] if _lead_sep; keep_n accounts for the separator; space GLUED into payloads;
            lazy separator via _pending_leading_space when nothing is typed."
- file: voice_typing/textproc.py
  why: apply_streaming_guards semantics (quoted above) — unchanged; docstring gains the commit contract.
- file: tests/test_streaming_commit.py
  why: the pins to flip (:238, :249) and the large preserved family; _make_stream/_typed helpers.
- file: tests/test_streaming.py
  why: the T8 seam (:687, :1265, :1294, :1048, :147-193) + the GPU lane/skip plumbing.
- file: README.md
  why: :162-170 streaming correction paragraph ("a mid-paragraph fragment doesn't start capitalized or
        gain a spurious trailing period") — Mode A: edit ONLY if it misstates the guard after the fix.
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/streaming.py          # commit() :781-926 (FAULTS at :882-884 and :902-904); helpers :930-943  ← EDIT
voice_typing/textproc.py           # apply_streaming_guards (pure; unchanged)                                  ← EDIT docstring only
tests/test_streaming_commit.py     # contradicted pins :238/:249 + preserved family                             ← EDIT
tests/test_streaming.py            # T8 seam (harness/_run_streamed/oracles/skip guards)                        ← EDIT
README.md                          # :162-170 correction paragraph                                             ← EDIT only if wrong
tests/test_streaming_core.py       # must stay green                                                           ← gate
tests/test_streaming_freeze.py     # must stay green                                                           ← gate
```

### Desired Codebase tree with files to be changed

```bash
voice_typing/streaming.py          # MODIFY: commit() guards the whole final once vs _committed; tail reconciliation; docstring
voice_typing/textproc.py           # MODIFY: apply_streaming_guards docstring (commit-time contract)
tests/test_streaming_commit.py     # MODIFY: flip :238/:249; add extend/revise/punct-only/next-capital/mid-paragraph/seeded diffs
tests/test_streaming.py            # MODIFY: T8 oracle vs actual guarded finals; 3-terminator controlled seq; targeted GPU lane
README.md                          # MODIFY only if the paragraph misstates the guard
# NOTHING ELSE: on_partial, nonstreaming delivery, daemon.py, feedback untouched.
```

### Known Gotchas of our Codebase & Library Quirks

```python
# CRITICAL #1 — GUARD THE WHOLE FINAL, EXACTLY ONCE, AGAINST _committed. Compute
#   target = textproc.apply_streaming_guards(self._committed, text)
# AFTER whitespace normalization, and with the deferred-separator space PEELED OFF for the rule
# (the synthetic " " prefix is not decoder text; apply the guard to the bare final, then re-attach
# the separator to the target for the diff). NEVER call apply_streaming_guards on the correction
# suffix — that is FAULT A/B, and it can lowercase a word inside the authoritative final.

# CRITICAL #2 — DIFF target vs DISPLAYED TAIL AT CHARACTER BOUNDARIES. Use the existing
# _ci_common_prefix_len / _ci_startswith machinery against the already-guarded target, then:
#   - pure extension (target starts with vtail): type target[len(vtail):] (+ space) — ZERO rewinds
#     even when the guard lowercased the retained prefix (correctly-lowercased prefix extends);
#   - otherwise: minimal rewind of ONLY the divergent uncommitted suffix (backspace len(tail)-keep_n),
#     never entering committed; retype the guarded target suffix (+ space).
#   A retained prefix that is only CASE-insensitively equal but whose visible form differs from the
#   guarded target (e.g. tail "Then", target "then …") must be RECONCILED (rewind that prefix) — a
#   case-only mismatch that changes the visible result is not exact screen truth. Do not, however,
#   rewind when the visible prefix already equals the guarded target.

# CRITICAL #3 — DO NOT TOUCH on_partial. It keeps using _guard_context/_guard_context_delta with the
# tail as context (its wobble-debounce design; :662/:695/:735). Only commit's suffix-guarding changes.
# Nonstreaming delivery (streaming=False → return) is byte-identical.

# CRITICAL #4 — PRESERVE EVERY OTHER COMMIT LAW verbatim: frozen absorb (:835-850), repeated-sentence
# absorb (:851-873), _safe_type/_safe_backspace failure handling (freeze + no checkpoint advance),
# space GLUED into payloads / lazy separator via _pending_leading_space when nothing is typed,
# append_space=False variants, lead-separator bookkeeping (_lead_sep, keep_n), checkpoint truth
# (committed gains the text ACTUALLY typed + space).

# CRITICAL #5 — NO PUNCTUATION INFERENCE. Preserve only model-supplied terminators as the guard
# allows (the guard still strips ONE spurious trailing '.' for a real mid-paragraph fragment whose
# committed context is nonterminal). Never add a missing period; never require utt_multi's model
# output to carry three terminators (it decodes one).

# CRITICAL #6 — TDD ORDER. Write the new pins FIRST (period kept; next capital; real mid-paragraph;
# seeded differentials) and confirm RED on today's engine, then restructure commit(), then GREEN.
# Run the deterministic suites with the inner `timeout 300` + a longer bash-tool timeout; the T8
# GPU lane with `timeout 600`+ (first model load is tens of seconds) — and ONLY if
# tests/out/utt_{simple,multi}.wav + CUDA exist; otherwise the module's existing skip guards apply
# and the run records the explicit skip reason.

# GOTCHA #7 — THE DEFERRED-SEPARATOR PREPEND AT :822-833 MUTATES `text` (" " + text) BEFORE THE
# SPLIT. Keep that behavior for the TARGET (the separator must still reach the screen glued to the
# payload), but the GUARD must see the bare final. Implementation: compute the guard on
# text.lstrip(" ") (or peel before prepend), then prepend the separator to the guarded target.

# GOTCHA #8 — SEEDED DIFFERENTIALS. Use a fixed seed (e.g. random.Random(1234)); generate wobble
# partials (grow/shrink/case flips/trailing '.' flips) + an authoritative final per scenario; run at
# debounce 0 and a large debounce; assert the exact screen equals the independently computed
# expectation: prior committed text + apply_streaming_guards(committed_before, final) + " " (with
# the deferred-separator rule), across wobble — "independent" means compute the expectation in the
# test from the PRD rule, not from engine internals.

# GOTCHA #9 — T8 ORACLE. Tighten test_b_commit_rewind_exact's reconstruction to: for each decoded
# final f_k, expected committed_k = expected_committed_{k-1} + apply_streaming_guards(
# expected_committed_{k-1}, normalized f_k) + " "; assert the screen equals that (allowing one
# deferred trailing space), keeping the partial-prefix and fuzzy-token checks. Add a CONTROLLED
# three-terminator sequence (fed finals via the harness's on_final, no model) asserting three
# terminators + capitals. The targeted GPU run on utt_simple/utt_multi asserts punctuation/casing
# against the ACTUAL decoded finals (model-faithful), not against an idealized three-terminator text.

# GOTCHA #10 — FULL-PATH DISCIPLINE + no live desktop: .venv/bin/python -m pytest; private fake
# backend/feedback/clock; the GPU harness feeds WAVs to a virtual screen only (no mic, no desktop).
```

## Implementation Blueprint

### Data models and structure

No schema change. `commit()` gains one local concept — the **guarded whole-final target** (`str`) — derived once and reconciled against the tail. `apply_streaming_guards` keeps its signature and purity.

### Implementation Tasks (ordered — TDD)

```yaml
Task 0: CONFIRM THE RED (engine level, before any change):
  - .venv/bin/python -c: construct StreamingOutput(fake backend, fake feedback, True);
    on_partial('Hello there'); commit('Hello there.') -> assert today's screen lacks the period.
  - RUN the current commit suite to know the baseline: timeout 300 .venv/bin/python -m pytest tests/test_streaming_commit.py -q

Task 1: WRITE the new/updated pins in tests/test_streaming_commit.py (RED first):
  - FLIP :249 -> test_commit_keeps_model_supplied_sentence_period: on_partial("Done"); commit("Done.")
    -> committed == "Done. " and _typed includes "Done. " (period kept); then on_partial("Next") ->
    "Next" lands CAPITALIZED ("Next" typed as-is; deferred separator glued) because committed ends in '.'.
  - FLIP :238 -> test_commit_checkpoint_guard_context_is_screen_truth: after a terminator-ending
    commit the next fragment keeps its capital; keep the screen-truth spirit.
  - ADD test_commit_extend_period_only_delta_types_only_the_period: on_partial("Hello there");
    commit("Hello there.") -> exactly one type of ". " (zero backspaces), screen "Hello there. ".
  - ADD test_commit_real_mid_paragraph_fragment_is_guarded: committed "He said" (commit("He said") with
    NO terminator), then on_partial("Stop"); commit("Stop.") -> "stop" lowercased, trailing '.' stripped,
    screen "He said stop " (guard semantics unchanged for REAL mid-paragraph).
  - ADD test_commit_revise_keeps_final_capital_and_period_when_committed_ends_terminal: committed
    "First one. "; tail "the second"; commit("The second one.") -> minimal rewind of the divergent
    suffix only, retype "The second one. " (capital + period preserved; no re-guard of the suffix).
  - ADD test_commit_case_only_visible_mismatch_is_reconciled_minimally: committed "First. "; tail
    "then"; commit("Then we left.") -> rewind only "then" (4) and retype "Then we left. ".
  - ADD test_commit_guard_lowercased_prefix_extends_with_zero_rewinds: committed "He said "; tail
    "Stop"; commit("stop it.") -> zero backspaces; type " it. "? NO — per the whole-final rule the
    target is "stop it." vs tail "Stop": reconcile per Critical #2 (this documents the chosen,
    PRP-consistent outcome: the visible case mismatch is reconciled with a minimal rewind; assert
    the screen equals the guarded target). Keep the seed-differential test as the authoritative check.
  - ADD test_commit_seeded_wobble_differentials (parametrized debounce 0 and 10.0; random.Random(1234);
    ~200 scenarios): independent expectation = committed_before + guard(committed_before, final) + " "
    (deferred-separator rule), exact screen equality; include punctuation-only deltas, last-word
    correction, case correction, empty/exact/shorter suffix, next capitalized sentence, and a freeze
    invariant subset (frozen backend -> no checkpoint advance, unchanged).
  - RUN -> confirm RED on the period/capital pins.

Task 2: RESTRUCTURE voice_typing/streaming.py commit() (GREEN):
  - Keep :819-873 verbatim (disabled return, normalization, separator prepend, space, frozen absorb,
    repeat absorb). After the separator prepend, derive:
        bare = text[1:] if (text.startswith(" ") and not self._tail and <prepend happened>) else text
        guarded_final = textproc.apply_streaming_guards(self._committed, bare)
        target = (" " + guarded_final) if <prepend happened> else guarded_final
  - EXTEND path (target starts with vtail, case-insensitively, AND the retained visible prefix equals
    the target prefix): delta = target[len(vtail):]; type delta + space (or lazy separator if empty).
  - REVISE path: k = _ci_common_prefix_len(vtail, target); keep_n = k + lead; but if
    vtail[:k] != target[:k] (case-only visible mismatch) shrink k to the longest EXACT-equal prefix
    (so the mismatched prefix is rewound) — minimal rewind; backspace len(tail)-keep_n; type
    target[k:] + space (or lazy separator if empty); tail/lead bookkeeping as today.
  - DO NOT guard the suffix. Keep the checkpoint block (:920-926) verbatim.
  - Update the commit() docstring: "the whole normalized final is guarded exactly once against
    `committed`; the displayed tail is reconciled to that target (zero-rewind extension; minimal
    rewind of divergent uncommitted text; case-only visible mismatches reconciled)".

Task 3: UPDATE voice_typing/textproc.py apply_streaming_guards docstring (Mode A): state that
  StreamingOutput.commit applies it ONCE to the whole normalized final with the PRIOR COMMITTED text
  as context (not committed+tail), while on_partial applies it to deltas with the tail as context.

Task 4: TIGHTEN tests/test_streaming.py (T8):
  - test_b_commit_rewind_exact: reconstruction = running expected committed computed from ACTUAL
    decoded finals via apply_streaming_guards(expected_prev_committed, normalized final) + " ";
    assert screen == committed + tail (one deferred trailing space allowed); keep partial-prefix +
    fuzzy checks; keep the exact-rewind law (bs n == diverging suffix).
  - ADD a controlled three-terminator sequence through the harness's on_final (no model): three
    finals ending in '.' -> screen keeps three terminators and the 2nd/3rd sentences capitalized.
  - Keep/adjust test_c_pause_join: mid-paragraph postconditions only when the PRIOR committed is
    nonterminal (deterministic T8c coverage retained even if pause recognition yields a terminal).
  - Targeted GPU lane: a test (or -k target) running utt_simple + utt_multi with punctuation-sensitive
    assertions against the actual decoded finals; relies on the module's existing skip guards; record
    the explicit skip reason when WAVs/CUDA are absent (do not fabricate three terminators).

Task 5: README.md :162-170 — Mode A: correct ONLY if it misstates the guard (e.g. if it says the
  commit's correction is guarded against the typed tail). P1.M3.T4.S1 owns the overview sweep.

Task 6: VERIFY (gates below). No git commit unless the orchestrator directs. If asked:
  "P1.M1.T1.S1: commit() guards the whole final once vs committed; reconcile tail (BUG-003)".
```

### Implementation Patterns & Key Details

```python
# Invariants of the restructured commit():
#  (1) ONE guard call on the whole bare final with self._committed as context (separator excluded).
#  (2) Reconciliation never re-guards; it only slices/rewinds/types the already-guarded target.
#  (3) Rewind is clamped to the typed tail (never committed); zero rewinds for pure extension.
#  (4) Every other law byte-identical (frozen, repeat, failure, lazy separator, append_space=False).
# Why this fixes BUG-003 at the root: the utterance END is classified by `committed` (PRD), so a
# first-sentence final "Done." sees an empty context -> kept verbatim -> period + next capital survive;
# a REAL mid-paragraph fragment ("Stop." after "He said") still gets lowercased + de-perioded.
```

### Integration Points

```yaml
ENGINE: StreamingOutput.commit(final_text) — same interface; advances committed + feedback from the
  corrected output; consumed by the daemon's on_final (unchanged) and the T8 harness.
GUARD: textproc.apply_streaming_guards — unchanged behavior; docstring-only update.
TESTS: test_streaming_commit.py (unit pins), test_streaming.py (T8 GPU/virtual-screen lane).
DOCS: README paragraph (Mode A, conditional); P1.M3.T4.S1 owns the overview sweep.
UNTOUCHED: on_partial, nonstreaming delivery, daemon.py, feedback.py, recorder_host.py.
```

## Validation Loop

> AGENTS.md: inner `timeout` + bash-tool timeout above it on every pytest run; `.venv/bin/python -m pytest`. No live desktop; the GPU harness feeds WAVs to a virtual screen only.

### Level 0: RED (before the engine change)

```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python - <<'PY'
from voice_typing.streaming import StreamingOutput
class B:
    def __init__(s): s.calls=[]
    def type_text(s,t): s.calls.append(("t",t))
    def press_backspace(s,n): s.calls.append(("b",n))
class F:
    def update_partial(s,t): pass
b=B(); so=StreamingOutput(b,F(),True); so.on_partial("Hello there"); so.commit("Hello there.")
print("today:", b.calls, "| committed:", repr(so.committed))   # period eaten -> RED baseline
PY
```

### Level 1: The engine change landed (one-off)

```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python - <<'PY'
from voice_typing.streaming import StreamingOutput
class B:
    def __init__(s): s.calls=[]; s.screen=""
    def type_text(s,t): s.calls.append(("t",t)); s.screen+=t
    def press_backspace(s,n): s.calls.append(("b",n)); s.screen=s.screen[:-n]
class F:
    def update_partial(s,t): pass
b=B(); so=StreamingOutput(b,F(),True,append_space=True)
so.on_partial("Hello there"); so.commit("Hello there.")
assert b.screen=="Hello there. ", b.screen                     # period KEPT
so.on_partial("Second one"); so.commit("Second one.")
assert b.screen=="Hello there. Second one. ", b.screen         # capital KEPT
b2=B(); so2=StreamingOutput(b2,F(),True,append_space=True)
so2.commit("He said"); so2.on_partial("Stop"); so2.commit("Stop.")
assert b2.screen=="He said stop ", b2.screen                   # real mid-paragraph still guarded
print("L1 PASS: period/capital preserved; mid-paragraph guard intact")
PY
```

### Level 2: Deterministic suites green

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_streaming_commit.py tests/test_streaming_core.py tests/test_streaming_freeze.py -q 2>&1 | tail -4
# Expected: all passed (flipped pins + new cases + differentials; core/freeze unchanged-green).
```

### Level 3: T8 — controlled oracle + GPU lane (run or explicit skip)

```bash
cd /home/dustin/projects/voice-typing
ls tests/out/utt_simple.wav tests/out/utt_multi.wav 2>/dev/null || echo "NO WAV ASSETS -> GPU lane must SKIP with reason"
timeout 900 .venv/bin/python -m pytest tests/test_streaming.py -q -k "commit_rewind_exact or pause_join or three_terminator or punctuation" -rs 2>&1 | tail -8
# Expected on a CUDA+assets box: passed (incl. the controlled three-terminator sequence); the GPU
# punctuation tests assert against ACTUAL decoded finals. Without assets/CUDA: SKIPPED with the
# module's reason printed (-rs). Either outcome is acceptable; an ERROR/fail is not.
```

### Level 4: Scope

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only
git diff --name-only | grep -vE 'voice_typing/streaming\.py|voice_typing/textproc\.py|tests/test_streaming_commit\.py|tests/test_streaming\.py|README\.md' | grep -E '\.py$|\.md$|\.toml$' && echo "L4 FAIL: out of scope" || echo "L4 PASS"
git diff voice_typing/streaming.py | grep -E '^[+-].*def on_partial' && echo "L4 FAIL: on_partial touched" || echo "L4 PASS: on_partial untouched"
git diff voice_typing/textproc.py | grep -EE '^[+-]' | grep -vE '^\+\+\+|^---' | grep -vE '^[+-]\s*(#|"""|$)' | grep -qE '^[+-][^"'"'"']' && echo "L4 CHECK: textproc non-docstring change?" || echo "L4 PASS: textproc docstring-only"
```

## Final Validation Checklist

### Technical Validation
- [ ] L0: RED reproduced (period eaten) before the change.
- [ ] L1: period + next-sentence capital preserved; real mid-paragraph guard intact.
- [ ] L2: commit/core/freeze suites green (flipped pins + new cases + seeded differentials).
- [ ] L3: T8 controlled three-terminator sequence passes; GPU punctuation lane passes on CUDA or SKIPS with a recorded reason.
- [ ] L4: only the listed files changed; `on_partial` untouched; textproc docstring-only.

### Feature Validation
- [ ] Whole final guarded exactly once vs `committed`; separator excluded from the rule; suffix never re-guarded.
- [ ] Zero-rewind extension for guard-consistent prefixes; minimal rewind of divergent uncommitted text; case-only visible mismatches reconciled.
- [ ] Preserved: lazy separator / no lone-space writes / `append_space` / frozen / no-op / failure / repeat absorb.
- [ ] No punctuation invention; only model-supplied punctuation preserved as the guard allows.

### Code Quality Validation
- [ ] Docstrings updated (commit, apply_streaming_guards); README paragraph corrected only if wrong.
- [ ] Seeded differentials compute expectations independently (PRD rule), across debounce 0 and large.

### Scope Boundary Validation
- [ ] `on_partial`, nonstreaming delivery, daemon/feedback/recorder_host untouched.
- [ ] P1.M3.T4.S1's overview sweep not pre-empted.

---

## Anti-Patterns to Avoid

- ❌ Don't guard the correction **suffix** (FAULT A/B) or re-guard the delta — lowercase corruption inside the authoritative final.
- ❌ Don't use `committed + tail` as the commit-time casing context — the tail is never terminal at commit time; that is the root cause.
- ❌ Don't delete `_guard_context*` — `on_partial` still needs them; only commit's usage changes.
- ❌ Don't invent terminators or require `utt_multi.wav` to decode three — the model supplies one; use controlled finals for the strict sequence.
- ❌ Don't weaken the rewind law (bs n == diverging suffix, never committed) or the no-lone-space/deferred-separator rules.
- ❌ Don't touch `on_partial` or nonstreaming delivery.
- ❌ Don't leave the contradicted pins (:238/:249) in place — they encode the fault.
- ❌ Don't let the T8 oracle keep comparing to fuzzy tokens/`stream.committed` alone — assert against actual decoded finals guarded with prior committed.
- ❌ Don't run unwrapped pytest or the live daemon; GPU lane = existing harness + virtual screen only.

---

## Confidence Score

**9/10** for one-pass success. The fault, both call sites, the guard semantics, the contradicted pins, the T8 seam, the repro, and the prescribed reconciliation are all verified against the live tree and the architecture note; the design follows core.md exactly and the PRD's guard definition. The −1 covers the two judgment points the contract leaves to the implementer — the exact treatment of a guard-lowercased retained prefix (Critical #2 / Task 1's documented choice) and the GPU lane's dependence on assets/CUDA (explicit skip path) — plus standard tree-drift on the cited line numbers.

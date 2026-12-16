# PRP — P1.M1.T3.S2: Corrections path — every T11b input on partials and finals, one corrected final for all consumers

## Goal

**Feature Goal**: Close the **corrections half of T11b** ("Recognition and output", PRD §4.11 / T11b): audit
the `--instead-of` correction path end to end — `correct()` engine → `on_partial` pre-diff correction →
`_apply_vocabulary` at both final acceptance points → stream typing, block typing, the native offer,
`feedback.record_final` and session recovery — against every input T11b names, **verify an asserting test
exists for each**, and add the missing ones. Research at HEAD `fc0c71a` shows the correction path is
**correct by construction with NO source defect**: 9 of the 12 T11b inputs are already pinned. The gaps are
assertions, not behavior: (1) a **rejected final that CONTAINS a configured term** (the literal T11b
"rejected/cancelled finals" input — today only `"you"`/`"hi"`, which contain no term, are fed); (2)
**overlapping longest-match** and (3) **Unicode phrases** are unit-tested in `correct()` but never driven
through the daemon/stream seam the way T11b phrases it ("with a fake decoder … no extra revisions beyond the
pending tail"). Deliver three appended test groups (fake decoder + `RecordingTypingBackend` only) that pin
those inputs — including the reject-on-HEARD boundary in both directions and on the native route — with zero
source change.

**Deliverable** (2 test files appended; **no source file edited** unless a probe-proven defect appears):
1. `tests/test_daemon_vocab_final.py` — APPEND one group: the rejected-with-term boundary (blocklist +
   min_chars, generic + native, both directions) — 4 tests.
2. `tests/test_daemon_vocab_partial.py` — APPEND one group: overlapping longest-match through `on_partial`
   (one match, zero extra revisions) and a Unicode accented phrase through `on_partial` (one minimal edit).
3. `plan/010_8767744c76e2/architecture/t11_coverage_matrix.md` — the `--instead-of` / correction rows
   (selected by TEXT) name the new tests with a "closed P1.M1.T3.S2" note.

**Success Definition**:
- (a) **Rejected final containing a term, not resurrected:** `Rule(heard="you", term="Hyprland")` with
  `blocklist=["you"]` → `on_final("you")` types NOTHING, `fb.finals == []`, `note_rejected` called once; the
  native route records `{"filtered": 1}`, offers nothing, retains nothing. The INVERSE pins the boundary's
  meaning: heard `Hyperland` (not blocklisted) with the TERM `hyprland` blocklisted → the correction LANDS
  (`"hyprland "`) — reject is decided on the HEARD text before `_apply_vocabulary`, never on the output.
- (b) **Overlapping phrases on a partial:** rules `New York` / `New York City`; partials `visit New York` →
  `visit New York City` → `visit New York City now`. The short heard at text end is HELD raw; the longer
  heard completing is applied ONCE (tail `visit New York city`, a pure `("type", " city")` extend); after the
  boundary is known the tail is `visit New York city now` and the whole session has **ZERO** `bs` events —
  longest match wins, replaced once, no chaining, no extra revision.
- (c) **Unicode phrase on a partial:** `Rule(heard="café au lait", term="cafe au lait")`; `a Café Au Lait`
  held raw, then `a Café Au Lait, please` → exactly ONE `("bs", 9)` + retype; tail `a Cafe au lait, please`;
  the accented HEARD form is gone from the tail.
- (d) **min_chars with a term, not rescued (the other half of the item's 'blocklist/min_chars'):** heard
  `"you"` (3 chars) with `min_chars = 10` and `term="Hyperland X"` (11 chars) → nothing typed, nothing
  recorded, `note_rejected` once — even though the corrected output WOULD clear the bar, because reject is
  decided on the HEARD text before `_apply_vocabulary`.
- (e) Every pre-existing test in the four suites passes UNMODIFIED (58 → 64); the corrected-final
  contract consumed by P1.M1.T4.S1 (native offers) and P1.M2.T1.S1 is unchanged — `git diff` shows NO
  change under `voice_typing/`.
- (e) `timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_correct.py tests/test_streaming_vocab_casing.py
  tests/test_daemon_vocab_partial.py tests/test_daemon_vocab_final.py -q` (bash-tool 180) → 0 failures.
- (f) `git diff --name-only` ⊆ `{tests/test_daemon_vocab_final.py, tests/test_daemon_vocab_partial.py,
  plan/010_8767744c76e2/architecture/t11_coverage_matrix.md}` (+ a `voice_typing/` file ONLY if a probe
  reproduced a real defect — none found at research time).

> **PROBE-VALIDATED (this PRP's research):** every new assertion below was executed against the live tree on
> the suites' own harnesses — the three reject directions (generic, native, inverse), the overlapping
> session (zero `bs`), and the accented partial (one `bs 9`) all reproduce the stated values. The probes
> also **ruled out two suspected defects**: an accented-heard "miss" (a probe built `Rule(term, heard)` in
> the wrong direction — the dataclass is `Rule(term, heard)`) and an overlapping "wrong casing" on screen
> (the engine's case-insensitive minimal-diff against the DISPLAYED tail is the PRD's own rule). Neither is
> a bug; both are now pinned as contracts.

## User Persona

**Target User**: the dictation user who taught `voicectl vocab add hyprland --instead-of Hyperland` and
dictates names mid-sentence, in several editors. **Use Case**: (1) a recognized phrase is on the blocklist
(a classic hallucination) yet contains a word they taught — it must stay rejected, never "resurrected" by a
correction; (2) two taught phrases overlap (`New York` / `New York City`) — the longest must win once, with no
flicker; (3) accented phrases (`café au lait`) must correct on the live partial. **Pain Points Addressed**:
T11b's own list — "Feed `Hyperland`, an incomplete live phrase, neighbors such as `Hyperlander`, overlapping
and Unicode phrases, and rejected/cancelled finals … no substring or recursive rewrites, no extra revisions
beyond the pending tail." The matrix marks the daemon-level rows for these as unpinned.

## Why

- **PRD §4.11 is normative**: "`--instead-of` … match literal, case-insensitive whole words or phrases, not
  substrings … Use the longest applicable match at a given position, replace each match once without
  chaining … Apply corrections within a single utterance: on a partial only after the full match has a known
  right boundary … Compare against the text actually displayed when revising a live tail … Use the same
  corrected final for stream, block, native editor offers, and their corresponding feedback and recovery."
  §4.7: "Apply opt-in vocabulary corrections before delivery, without resurrecting a final rejected by these
  filters." T11b names the inputs and the oracle ("with a fake decoder").
- **The audit found assertions missing, not behavior.** `correct()` (vocabulary.py:562) is pinned for
  longest-match/no-chaining/Unicode at the UNIT level; `on_partial` (daemon.py:2777-2780) and
  `_apply_vocabulary` (:3045, called at :2333 and :4158) are pinned for the hyprland journey at the DAEMON
  level. Nothing drives overlapping/Unicode through `on_partial`, and no rejected final ever CONTAINS a term
  — so the one boundary T11b explicitly calls out ("without resurrecting") rests on construction, not a test.
- **A test is the right deliverable.** The probes reproduced the correct behavior for every gap; adding the
  pins turns "correct by construction" into "correct by contract", and makes any future change to the reject
  ordering or the diff rule a deliberate, visible red.
- **Scope discipline.** Hints/lane/budget work is S1 (parallel). The round-004 live-correction debounce is
  T3.S3. Store/CLI is T2.S1 (landed). Adapter parity is T4.S1. This task touches only the two daemon-level
  correction suites (append-only, so S1's byte-identical guarantee holds) and the matrix's correction rows.
  DOCS: none — no user-facing change.

## What

Append three test groups and record them in the matrix. No production code change.

### Success Criteria

- [ ] `tests/test_daemon_vocab_final.py` gains `test_rejected_final_containing_a_term_is_not_resurrected`
      (generic: blocklisted heard, valid term → nothing typed/recorded, `note_rejected` once) and
      `test_rejected_final_with_term_on_native_route_is_filtered_not_retained` (`{"filtered": 1}`, no offer,
      no retain) and `test_reject_is_decided_on_heard_not_on_the_corrected_term` (inverse: correction lands).
- [ ] `tests/test_daemon_vocab_partial.py` gains `test_overlapping_phrases_longest_match_once_no_extra_revision`
      and `test_unicode_accented_phrase_corrects_on_the_partial`.
- [ ] Matrix correction rows name the new tests with "closed P1.M1.T3.S2"; S1's hint rows untouched.
- [ ] Zero change under `voice_typing/`; all 58 pre-existing tests green unmodified; diff ⊆ the three paths.

## All Needed Context

### Context Completeness Check

_Pass._ The engine and both integration sites are cited with line numbers and quoted where load-bearing; the
census maps every T11b input to a named existing test or a named gap; each new test body is given verbatim
and was executed against the live tree with its exact expected values (including the two probe-ruled-out
false alarms, documented so the implementer does not chase them); the harness helpers (`_armed`,
`_engine_final`, `_vocab`, `_RetainSpy`, `_wire_native`, `native_listening`, `ev`, `_make_stream`, `_host`,
`_on_partial`) are named with their files. Hermetic: fake decoder/host doubles + `RecordingTypingBackend`.

### Documentation & References

```yaml
# MUST READ — the full census table, the probes with exact values, the two ruled-out false alarms
- docfile: plan/010_8767744c76e2/P1M1T3S2/research/t11b_corrections_census.md
  why: "§1 the path with line numbers. §2 the T11b-input → test census (9 closed, 3 gaps). §3 the probes:
        P1 reject-with-term both directions + native; P2 overlapping on a partial (correct() input is right;
        the on-screen casing is the engine's ci-diff BY DESIGN); P3 Unicode (works; the earlier 'miss' was a
        Rule(term, heard) argument-order slip in the probe); P4 one bs event. §4 the decision: no source change."
  critical: "Rule is `Rule(term, heard)` POSITIONALLY — build every rule with KEYWORDS (Rule(heard=…, term=…))
            or the test silently pins the wrong direction (this is exactly how the probe's first 'Unicode
            defect' arose)."

# THE ENGINE (read-only; the oracle)
- file: voice_typing/vocabulary.py
  why: "correct :562 — _fold_map :540 (per-char, length-change-safe), _is_word_char :557, longest-heard-first
        `order`, left boundary = pos 0 or non-word char, right boundary = non-word char OR text end only when
        right_closed, `pos = hit[1]` jumps past (no re-scan), term emitted verbatim. pending_tail_start :~610
        mirrors it for the engine's held candidate (T3.S3's territory — do not touch)."
  pattern: "Pure, no I/O, no normalization. Returns `text` unchanged for empty text or no live rule."

# THE INTEGRATION SITES (read-only; they define what the tests drive)
- file: voice_typing/daemon.py
  why: "on_partial :2744-2790 — `correct(text, rules, right_closed=False)` at :2777 BEFORE `self._stream.
        on_partial(text)`; getattr-guarded `_vocab`. _apply_vocabulary :3045 (`correct(cleaned, rules,
        right_closed=True)`); the two acceptance points :2333 (generic) and :4158 (native), each right after
        `textproc.clean` returns non-empty (:2278 / :4154). `_sync_preferred_terms` :3024-3039."
  gotcha: "clean() rejects on the HEARD string BEFORE _apply_vocabulary — that ordering IS the
           'not resurrected' guarantee. Only two `correct(` CALL SITES exist (:2777 partial, :3053 final) — never in
           stop/drain/cancel. (A plain `grep -c 'correct('` prints 3, not 2: daemon.py:2744 is `_on_partial`'s
           DOCSTRING mention — not a call. L1 counts call sites exactly via AST; never edit the docstring to
           make a count match.)"

# THE FINAL-SIDE SUITE (append target 1)
- file: tests/test_daemon_vocab_final.py
  why: "11 tests. `_HYPERLAND = Rule(heard='hyperland', term='hyprland')` :27; `_vocab(rules)` :45;
        `_armed(rules)` :53 (an ARMED generic daemon via test_daemon._make_cancel_daemon + `_vocab`);
        `_engine_final(rules)` :60; `_RetainSpy` (wraps a native recovery, records `.retained`); imports
        `_wire_native, ev, native_listening` from tests/test_native_final_route. The existing reject test
        :213 feeds 'you' with `_HYPERLAND` installed — no term IN the text (the gap)."
  pattern: "Generic: `d._cfg.output.streaming = False; d.on_final(...)`; assert `d._backend.typed` (each item
            carries the trailing space), `fb.finals`, and a SimpleNamespace `_session_recovery` spy. Native:
            `_wire_native(cfg)` + `_RetainSpy` + `native_listening(d)` + `host.relay_event = ev()`; assert
            `d._native_rejects`, `d._native_queue.pending_count`, `spy.retained`."
  gotcha: "`_armed` reuses `_make_cancel_daemon` — the daemon is ARMED and streaming is ON by default; set
           `streaming = False` for the block-typing assertions exactly as the siblings do."

# THE PARTIAL-SIDE SUITE (append target 2)
- file: tests/test_daemon_vocab_partial.py
  why: "15 tests. `RULES` :~46; `_make_stream` from tests/test_streaming_core (RecordingTypingBackend `be`,
        `be.calls` of ('type'|'bs', …), `stream.tail`); `_host(stream, rules=…)` builds the duck-typed self
        `on_partial` touches (`_listening` set, `_stream`, `_vocab=SimpleNamespace(rules=…)`); `_on_partial(d,
        text)` drives the real `daemon._on_partial`. Sibling :103 `test_boundary_correction_is_one_minimal_
        edit_then_pure_extension` is the exact shape to mirror."
  gotcha: "`_make_stream()` defaults `revision_debounce_s=0.0` (edits land at once). The engine compares
           case-insensitively against the DISPLAYED tail — an already-typed capital is kept and the correction
           arrives as a lowercase extend (that is the PRD's rule, not a casing bug)."

# THE MATRIX (edit ONLY the correction rows, by TEXT)
- docfile: plan/010_8767744c76e2/architecture/t11_coverage_matrix.md
  why: "The §4.11 correction sentences ('--instead-of is an explicit correction…', '…longest applicable match…
        without chaining…', '…a partial only after the full match has a known right boundary…', '…same
        corrected final for stream, block, native…') and the T11b named inputs ('overlapping and Unicode
        phrases', 'rejected/cancelled finals', 'no extra revisions beyond the pending tail'). S1 (parallel)
        edits the HINT/privacy rows of the same file by text."
  critical: "Select rows by their TEXT, never a line number (S1's parallel edit shifts them). Leave every
            hint/budget/privacy/log row byte-identical."

# THE PARALLEL SIBLINGS — disjoint
- docfile: plan/010_8767744c76e2/P1M1T3S1/PRP.md
  why: "S1 fixes prompt_engine.set_prompt, appends to test_prompt_engine/test_recorder_host, CREATES
        tests/test_daemon_vocab_hints.py (imports `_VocabFakeHost`/`_daemon_with` from test_daemon_vocab.py
        and mirrors test_daemon_vocab_final.py's harness). It guarantees the rules hand-off and the four
        correction suites byte-identical."
  critical: "Do not rename or move `_armed/_engine_final/_vocab/_HYPERLAND/_RetainSpy` — S1's new file may
            import them. Append-only below a banner keeps both tasks' edits disjoint."

# THE PLANNED SIBLING — NOT YET WRITTEN; DO NOT READ (no PRP exists for it at HEAD)
- note: "P1.M1.T3.S3 ('Pin the round-004 live-correction fix') has NO PRP directory yet. The one fact this task
         needs is already in CRITICAL #6 and GOTCHA: the production-debounce tests at
         tests/test_daemon_vocab_partial.py:281-374 belong to T3.S3 — leave them untouched; the new partial
         tests use `_make_stream()`'s default zero debounce. Nothing else is required from that sibling."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/vocabulary.py        # correct :562 (engine), _fold_map :540, _is_word_char :557, pending_tail_start.   (read-only)
voice_typing/textproc.py          # apply_streaming_guards :85-119, _begins_preferred_term :119; clean :44.           (read-only)
voice_typing/streaming.py         # on_partial diff (ci common prefix vs DISPLAYED tail) :126-139, :658-680.        (read-only)
voice_typing/daemon.py            # on_partial :2744-2790 (correct :2777); _apply_vocabulary :3045; accept :2333/:4158. (read-only)
tests/test_vocabulary_correct.py       # 21 — engine units (longest, no-chain, Unicode).                                     (read-only)
tests/test_streaming_vocab_casing.py   # 11 — casing-guard exemption.                                                       (read-only)
tests/test_daemon_vocab_partial.py     # 15 — on_partial seam.                                                            ← APPEND (group 2)
tests/test_daemon_vocab_final.py       # 11 — final acceptance, all consumers.                                             ← APPEND (group 1)
plan/010_8767744c76e2/architecture/t11_coverage_matrix.md   # correction rows name tests.                                    ← EDIT (correction rows only)
# S1 (parallel): prompt_engine.py + test_prompt_engine/test_recorder_host/test_daemon_vocab_hints.py (NEW).
# T3.S3 (planned): the debounce tests in test_daemon_vocab_partial.py :281-374 — untouched here.
```

### Desired Codebase tree with files to be changed

```bash
tests/test_daemon_vocab_final.py       # APPEND: 4 tests (rejected-with-term: blocklist, min_chars, native, inverse boundary).
tests/test_daemon_vocab_partial.py     # APPEND: 2 tests (overlapping longest-match on a partial; Unicode phrase on a partial).
plan/010_8767744c76e2/architecture/t11_coverage_matrix.md   # EDIT: correction rows → named tests + closure note.
# NO voice_typing/ change (no defect found). No README (DOCS: none). No new files.
```

### Known Gotchas of our Codebase & Library Quirks

```python
# CRITICAL #1 — Rule IS `Rule(term, heard)` POSITIONALLY. The unit suite writes Rule("café au lait",
# "cafe au lait") = term FIRST. Always build rules with KEYWORDS: Rule(heard="café au lait", term="cafe au
# lat"). The research probe's first "Unicode defect" was exactly a positional-order slip — it pinned the
# inverse mapping and read a correct result as a failure.

# CRITICAL #2 — REJECT IS DECIDED ON THE HEARD TEXT, BEFORE _apply_vocabulary. That ordering IS PRD §4.7's
# "without resurrecting a final rejected by these filters". Pin BOTH directions: a blocklisted HEARD whose
# term is a valid word → nothing (no resurrection); a blocklisted TERM with a clean heard → the correction
# LANDS (the filters never inspect the corrected output). Do not "fix" the second — it is the contract.

# CRITICAL #3 — THE ENGINE DIFFS AGAINST THE DISPLAYED TAIL, CASE-INSENSITIVELY (PRD: "Compare against the
# text actually displayed"). In the overlapping test the on-screen tail is 'visit New York city' — the
# already-typed 'New York' is kept and the correction arrives as the lowercase extend ' city' with ZERO
# backspaces. Do not assert 'New York City' (the term's stored casing) on the PARTIAL; the commit owns
# authoritative final casing (pinned by test_stream_final_is_corrected_and_typed). Assert zero bs + the
# exact tail below.

# CRITICAL #4 — A MATCH AT TEXT END IS HELD ON A PARTIAL (right_closed=False). 'visit New York' and
# 'a Café Au Lait' are typed RAW (no bs). The correction lands only when a non-word right neighbour exists.
# Sequence the partials so each step's expectation is unambiguous (the bodies below are probe-exact).

# CRITICAL #5 — THE REAL STREAMING ENGINE KEEPS THE DISPLAYED PREFIX. For 'a Café Au Lait' → 'a Café Au
# Lait, please' the edit is ('bs', 9) + ('type', 'e au lait, please') and the tail is 'a Cafe au lait,
# please' (ci common prefix keeps the displayed capital 'C'). Assert the bs LIST == [('bs', 9)] and the
# exact tail — never that the accented heard remains.

# CRITICAL #6 — APPEND-ONLY UNDER A BANNER; NEVER TOUCH SIBLINGS. test_daemon_vocab_partial.py's debounce
# tests (:281-374) are T3.S3's; S1's new hints file may import test_daemon_vocab_final.py's helpers. Do not
# rename/move `_armed`, `_engine_final`, `_vocab`, `_HYPERLAND`, `_RetainSpy`, `_host`, `_on_partial`.

# CRITICAL #7 — NO SOURCE CHANGE IS EXPECTED. If a new test is RED, the tree drifted from the probe —
# investigate against the census (§3) before touching voice_typing/. A confirmed defect may be fixed ONLY in
# voice_typing/{vocabulary,textproc,streaming,daemon}.py and must be recorded in the matrix as a finding.

# GOTCHA #8 — FULL PATHS + two timeouts: `timeout 120 .venv/bin/python -m pytest <files> -q` (bash ≥ 180).
# Hermetic (conftest heavy-import blocker): no torch/CUDA/mic/live socket. pytest only (no ruff/mypy).

# GOTCHA #9 — MATRIX EDITS ARE ROW-SELECTED BY TEXT, not line number: S1 shifts the file in parallel.
# Edit only the correction/--instead-of rows and the T11b named-input rows for overlapping/Unicode/rejected;
# leave hint/budget/privacy/log rows byte-identical.

# GOTCHA #10 — the native harness lives in tests/test_native_final_route.py (`_wire_native`, `ev`,
# `native_listening`) and tests/native_editor_harness.py; they are imported by the final suite already —
# reuse the imports present in the file; add none.
```

## Implementation Blueprint

### Data models and structure

None — a pure test-closure task. No config, schema, wire, or API change. The only "data" is `Rule(term,
heard)` (frozen dataclass; build with keywords).

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: BASELINE — prove the suites are green and the path unchanged
  - RUN: timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_correct.py tests/test_streaming_vocab_casing.py
         tests/test_daemon_vocab_partial.py tests/test_daemon_vocab_final.py -q
  - EXPECT: 58 passed (21 + 11 + 15 + 11). Any red here is pre-existing — STOP and report; do not "fix" it.

Task 1: APPEND to tests/test_daemon_vocab_final.py — the rejected-with-term boundary (group 1)
  - BANNER + 4 tests (verbatim — PROBE-EXACT):
        # === P1.M1.T3.S2 (T11b): a rejected final that CONTAINS a term is never resurrected ==========
        # PRD §4.7 "without resurrecting a final rejected by these filters": clean() rejects on the HEARD
        # text BEFORE _apply_vocabulary runs, so a correction can neither rescue a blocklisted final nor be
        # suppressed by a blocklisted TERM. (The sibling reject test feeds 'you'/'hi' with a rule that never
        # appears in the text — these pin the boundary WITH a term present.)


        def test_rejected_final_containing_a_term_is_not_resurrected():
            d, fb = _armed([Rule(heard="you", term="Hyprland")])  # the HEARD form is a blocklist word; the term is valid
            d._cfg.output.streaming = False
            d._cfg.filter.blocklist = ["you"]
            rejected: list[bool] = []
            d._session_recovery = SimpleNamespace(
                note_rejected=lambda key=None: rejected.append(True),
                note_final=lambda text, key=None: None,
            )
            d.on_final("you")
            assert d._backend.typed == [], d._backend.typed        # the correction never typed "Hyprland"
            assert fb.finals == [], fb.finals                       # nothing recorded
            assert rejected == [True], rejected                     # decided as a REJECT on the heard text


        def test_min_chars_reject_with_a_longer_term_is_not_rescued():
            # The min_chars half of the SAME ordering (item LOGIC: 'blocklist/min_chars'): the heard text is
            # 3 chars (< min_chars=10) while the configured term is 11 — if the correction ran BEFORE the
            # filter, the corrected 'Hyperland X' would clear the bar and be typed. It is not: reject happens
            # on the heard text.
            d, fb = _armed([Rule(heard="you", term="Hyperland X")])
            d._cfg.output.streaming = False
            d._cfg.filter.min_chars = 10
            rejected: list[bool] = []
            d._session_recovery = SimpleNamespace(
                note_rejected=lambda key=None: rejected.append(True),
                note_final=lambda text, key=None: None,
            )
            d.on_final("you")
            assert d._backend.typed == [], d._backend.typed        # the 11-char term was never typed
            assert fb.finals == [], fb.finals
            assert rejected == [True], rejected


        def test_rejected_final_with_term_on_native_route_is_filtered_not_retained():
            cfg = VoiceTypingConfig(filter=FilterConfig(blocklist=["you"]))
            d, fb, rec, be, stream, recovery = _wire_native(cfg)
            spy = _RetainSpy(d._native_recovery)
            d._native_recovery = spy
            host = native_listening(d)
            d._vocab = _vocab([Rule(heard="you", term="Hyprland")])
            host.relay_event = ev()
            d.on_final("you")
            assert d._native_rejects == {"filtered": 1}, d._native_rejects   # rejected, not offered
            assert d._native_queue.pending_count == 0                          # no offer carried the term
            assert spy.retained == [], spy.retained                            # nothing reached native recovery


        def test_reject_is_decided_on_heard_not_on_the_corrected_term():
            # The INVERSE boundary: a clean heard form whose preferred TERM is on the blocklist still
            # corrects — the filters never inspect the corrected output (reject happens before correction).
            d, fb = _armed([Rule(heard="Hyperland", term="hyprland")])
            d._cfg.output.streaming = False
            d._cfg.filter.blocklist = ["hyprland"]
            d.on_final("Hyperland")
            assert d._backend.typed == ["hyprland "], d._backend.typed
            assert fb.finals == ["hyprland"], fb.finals
  - RUN: expect 4 GREEN at HEAD (these pin existing behavior). If one is RED the tree drifted — investigate
    against the census before editing anything (CRITICAL #7); a real fix is allowed only in the four
    voice_typing files and MUST be recorded in the matrix.

Task 2: APPEND to tests/test_daemon_vocab_partial.py — overlapping + Unicode through on_partial (group 2)
  - BANNER + 2 tests (verbatim — PROBE-EXACT):
        # === P1.M1.T3.S2 (T11b): overlapping + Unicode phrases driven through the on_partial seam ==========
        # The engine units (tests/test_vocabulary_correct.py) pin longest-match / no-chaining / Unicode on
        # correct() alone; T11b asks for them "with a fake decoder" — i.e. through on_partial with the real
        # StreamingOutput diff (RecordingTypingBackend), asserting the revision count, not only the string.


        def test_overlapping_phrases_longest_match_once_no_extra_revision():
            rules = [
                Rule(heard="new york", term="New York"),          # KEYWORDS: Rule(term, heard) positional order is a trap (CRITICAL #1)
                Rule(heard="new york city", term="New York City"),
            ]
            stream, be, _fb = _make_stream()
            d = _host(stream, rules=rules)
            # 'New York' (the SHORT heard) sits at text end: right_closed=False HOLDS it — typed raw, no bs.
            _on_partial(d, "visit New York")
            assert be.calls == [("type", "visit New York")] and stream.tail == "visit New York"
            # The LONGER heard completes: longest-match wins ONCE. The displayed prefix is kept (ci diff vs
            # the DISPLAYED tail — PRD "compare against the text actually displayed"), so the correction is
            # a pure extend with ZERO backspaces: the term's ' city' in its stored casing.
            _on_partial(d, "visit New York City")
            assert be.calls == [("type", "visit New York"), ("type", " city")], be.calls
            assert stream.tail == "visit New York city", stream.tail
            # The right boundary is now known: still no rewrite — exactly one match, never a second pass
            # over 'New York' inside 'New York City' (no chaining, no extra revision beyond the tail).
            _on_partial(d, "visit New York City now")
            assert be.calls == [
                ("type", "visit New York"),
                ("type", " city"),
                ("type", " now"),
            ]
            assert stream.tail == "visit New York city now"
            assert [c for c in be.calls if c[0] == "bs"] == []          # the WHOLE session: zero rewinds


        def test_unicode_accented_phrase_corrects_on_the_partial():
            stream, be, _fb = _make_stream()
            d = _host(stream, rules=[Rule(heard="café au lait", term="cafe au lait")])
            _on_partial(d, "a Café Au Lait")                              # accented heard, text end: HELD raw
            assert be.calls == [("type", "a Café Au Lait")] and stream.tail == "a Café Au Lait"
            _on_partial(d, "a Café Au Lait, please")                       # the comma closes the boundary
            assert [c for c in be.calls if c[0] == "bs"] == [("bs", 9)], be.calls   # ONE minimal edit
            assert stream.tail == "a Cafe au lait, please", stream.tail   # displayed 'C' kept; heard accent gone
            assert "café" not in stream.tail and "Café" not in stream.tail
  - RUN: expect 2 GREEN at HEAD. Same drift rule as Task 1.

Task 3: EDIT plan/010_8767744c76e2/architecture/t11_coverage_matrix.md — correction rows ONLY (by TEXT)
  - NOTE the matrix's spelling: `overlapping + Unicode phrases`, `rejected / cancelled finals` (plus-slash
    with SPACES). Locate each row by the exact text quoted below (S1 shifts line numbers in parallel).
  - '## T11b named inputs' table — row `| overlapping + Unicode phrases | test_vocabulary_correct | ? |`:
      → `| overlapping + Unicode phrases | test_vocabulary_correct, test_daemon_vocab_partial | D |`
        and add a closing sentence in the State cell: `D (daemon-level: test_overlapping_phrases_longest_match_once_no_extra_revision,
        test_unicode_accented_phrase_corrects_on_the_partial — closed P1.M1.T3.S2)`.
  - Row `| rejected / cancelled finals | test_daemon_vocab_final | ? |`:
      → State `D (cancelled: test_cancelled_final_is_dropped_not_corrected; rejected-with-term:
        test_rejected_final_containing_a_term_is_not_resurrected,
        test_rejected_final_with_term_on_native_route_is_filtered_not_retained,
        test_reject_is_decided_on_heard_not_on_the_corrected_term — closed P1.M1.T3.S2)`.
  - '## Recognition and delivery contract' table:
      row `longest match at a position; replace once; no chaining; reject conflicts in one list` — Test cell
        → `test_vocabulary_correct — per case D; daemon-level test_overlapping_phrases_longest_match_once_no_extra_revision (closed P1.M1.T3.S2)`.
      row `same corrected final for stream, block, native offers, feedback, recovery` — Test cell `block ?` is
        STALE: `test_block_final_is_corrected_and_typed` passes at HEAD → `test_daemon_vocab_final, test_native_vocab_profile
        (block pinned: test_block_final_is_corrected_and_typed)`. Also add `no extra revisions beyond the pending
        tail: test_boundary_correction_is_one_minimal_edit_then_pure_extension + the overlapping test (closed P1.M1.T3.S2)`.
      row `keep filter / minimal-edit / cancel / stop / pinned-target guarantees` — Test `?` → `D (test_rejected_finals_are_never_corrected,
        test_cancelled_final_is_dropped_not_corrected, test_immediate_stop_never_rewrites_the_displayed_tail,
        test_min_chars_reject_is_not_rescued_by_vocabulary, test_min_chars_reject_with_a_longer_term_is_not_rescued,
        test_rejected_final_containing_a_term_is_not_resurrected,
        test_rejected_final_with_term_on_native_route_is_filtered_not_retained,
        test_reject_is_decided_on_heard_not_on_the_corrected_term (closed P1.M1.T3.S2)`.`
  - ADD one line under the '## T11b named inputs' table:
      `Audit P1.M1.T3.S2 (HEAD fc0c71a): corrections path has NO source defect; 9/12 inputs were pinned, the
       remaining 3 (rejected-with-term, overlapping on a partial, Unicode on a partial) closed here.`
  - DO NOT: touch any hint/budget/privacy/log row (`bounded preferred terms`, `soft hints`, `profile terms
    prioritized`, `hints unavailable`, `vocabulary entries and editor seeds are not logged`, `terms/seeds absent`)
    — S1's rows — or any T11a/T11c row.

Task 4: VERIFY (L1–L4). If committing: "P1.M1.T3.S2: T11b corrections path — rejected-with-term boundary
  (generic/native/inverse), overlapping longest-match and Unicode phrase through on_partial pinned; 12/12
  T11b inputs asserted; matrix rows closed; no source change".
```

### Implementation Patterns & Key Details

```python
# PATTERN 1 — the reject boundary is ORDER (heard → clean → reject | correct). Both directions pinned:
#   blocklisted HEARD + valid term    -> typed [] , finals [] , note_rejected once   (no resurrection)
#   clean HEARD + blocklisted TERM    -> typed ["hyprland "]                          (filters see HEARD only)
d._cfg.filter.blocklist = ["you"];   d.on_final("you")        # nothing
d._cfg.filter.blocklist = ["hyprland"]; d.on_final("Hyperland")  # "hyprland "

# PATTERN 2 — partial-level revision counting via the RecordingTypingBackend: assert the ('bs', n) LIST, the
# ('type', s) sequence, and stream.tail at every step. A held candidate (text end) types RAW with no bs.
P._on_partial(d, "visit New York City")   # -> ('type', ' city'), zero bs (ci diff vs the displayed tail)

# PATTERN 3 — native route: _wire_native(cfg) + _RetainSpy + native_listening(d) + host.relay_event = ev();
# assert d._native_rejects == {"filtered": 1}, pending_count == 0, spy.retained == [].
```

### Integration Points

```yaml
UPSTREAM / UNCHANGED (read-only — the oracle this task pins):
  - vocabulary.correct :562; textproc.apply_streaming_guards/_begins_preferred_term :85-119; streaming's
    ci minimal-diff vs the displayed tail; daemon.on_partial :2777 (right_closed=False, pre-diff);
    _apply_vocabulary :3045 (right_closed=True) at :2333 and :4158; _sync_preferred_terms :3024.

DOWNSTREAM CONSUMERS (the contract's OUTPUT — unchanged by this task):
  - P1.M1.T4.S1 (adapter vocabulary_profile parity) and P1.M2.T1.S1 (T11c harness): consume the SAME
    corrected-final contract (one corrected final for stream/block/native/feedback/recovery) — now fully pinned.
  - P1.M1.T3.S3 (round-004 live-correction debounce): owns the production-debounce tests in
    test_daemon_vocab_partial.py :281-374 — untouched here.

PARALLEL — P1.M1.T3.S1 (hints): prompt_engine.py + test_prompt_engine/test_recorder_host +
  tests/test_daemon_vocab_hints.py (NEW; may import this task's append targets' helpers). Disjoint: this task
  edits ONLY the two correction suites (append-only) and the matrix's CORRECTION rows; S1 the HINT rows.

DOCS: none (no user-facing change). README 'Hints and corrections' (README.md:546-553) is edited ONLY if a
  confirmed defect forces a semantics change — not expected.
```

## Validation Loop

> Full paths; two timeouts (inner `timeout 120`, bash-tool 180). pytest only. Hermetic — the conftest
> heavy-import blocker stays in force (no torch/CUDA/mic/live socket); the only "decoder" is a fake.

### Level 1: The tests landed (and nothing under voice_typing/ changed)

```bash
cd /home/dustin/projects/voice-typing
grep -nE 'def test_(rejected_final_containing_a_term|min_chars_reject_with_a_longer_term|rejected_final_with_term_on_native|reject_is_decided_on_heard)' tests/test_daemon_vocab_final.py
grep -nE 'def test_(overlapping_phrases_longest|unicode_accented_phrase_corrects_on_the_partial)' tests/test_daemon_vocab_partial.py
.venv/bin/python -m py_compile tests/test_daemon_vocab_final.py tests/test_daemon_vocab_partial.py && echo "L1 PASS: compiles"
git diff --name-only -- voice_typing/ | grep . && echo "L1 NOTE: a source file changed — must be a probe-proven defect, recorded in the matrix" || echo "L1 PASS: no source change"
# correct() call sites — EXACT (AST), plus the visible grep. A plain `grep -c 'correct('` prints 3 at HEAD:
# daemon.py:2744 is _on_partial's DOCSTRING mention (`correct(text, self._vocab.rules, right_closed=False)`),
# not a call; :2777 (partial) and :3053 (final) are the only call sites. Do NOT edit the docstring to match a count.
grep -nE 'correct\(' voice_typing/daemon.py        # the 3 matching lines, visible: :2744 docstring, :2777, :3053
timeout 60 .venv/bin/python - <<'PY' && echo "L1 PASS: exactly 2 correct() call sites (_on_partial, _apply_vocabulary)"
import ast, pathlib
tree = ast.parse(pathlib.Path("voice_typing/daemon.py").read_text())
seen, sites = set(), []
for fn in ast.walk(tree):                      # attribute each call to its enclosing def (outermost first)
    if isinstance(fn, ast.FunctionDef):
        for n in ast.walk(fn):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "correct" and id(n) not in seen:
                seen.add(id(n)); sites.append((n.lineno, fn.name))
print("correct() call sites:", sites)
assert len(sites) == 2, sites                                                        # a THIRD call anywhere is a defect
assert {name for _, name in sites} == {"_on_partial", "_apply_vocabulary"}, sites     # partial + final ONLY — never stop/drain/cancel
PY
```

### Level 2: The new tests + every pre-existing test unmodified

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_daemon_vocab_final.py tests/test_daemon_vocab_partial.py -q -k "containing_a_term or longer_term or on_native_route or decided_on_heard or overlapping_phrases or accented_phrase_corrects" 2>&1 | tail -3
timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_correct.py tests/test_streaming_vocab_casing.py tests/test_daemon_vocab_partial.py tests/test_daemon_vocab_final.py -q 2>&1 | tail -3
# Expected: 6 new pass; the four suites 58 + 6 = 64 passed.
git diff tests/test_daemon_vocab_final.py tests/test_daemon_vocab_partial.py | grep -E '^-' | grep -vE '^---' || echo "L2 PASS: append-only (no deleted lines in either suite)"
```

### Level 3: The behavioral proof (hermetic inline — the research probe, post-append)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python - <<'PY'
import sys; sys.path.insert(0, "tests")
from types import SimpleNamespace
import test_daemon_vocab_partial as P, test_daemon_vocab_final as F
from voice_typing.vocabulary import Rule
from voice_typing.config import VoiceTypingConfig, FilterConfig
from test_native_final_route import _wire_native, ev, native_listening
d, fb = F._armed([Rule(heard="you", term="Hyprland")]); d._cfg.output.streaming = False; d._cfg.filter.blocklist = ["you"]
d.on_final("you"); assert d._backend.typed == [] and fb.finals == []                       # no resurrection
d, fb = F._armed([Rule(heard="Hyperland", term="hyprland")]); d._cfg.output.streaming = False; d._cfg.filter.blocklist = ["hyprland"]
d.on_final("Hyperland"); assert d._backend.typed == ["hyprland "]                          # reject on HEARD
d, fb = F._armed([Rule(heard="you", term="Hyperland X")]); d._cfg.output.streaming = False; d._cfg.filter.min_chars = 10
rej = []; d._session_recovery = SimpleNamespace(note_rejected=lambda key=None: rej.append(True), note_final=lambda t, key=None: None)
d.on_final("you"); assert d._backend.typed == [] and fb.finals == [] and rej == [True]    # min_chars: 11-char term never rescued it
cfg = VoiceTypingConfig(filter=FilterConfig(blocklist=["you"])); n, _, _, _, _, _ = _wire_native(cfg)
spy = F._RetainSpy(n._native_recovery); n._native_recovery = spy; host = native_listening(n)
n._vocab = F._vocab([Rule(heard="you", term="Hyprland")]); host.relay_event = ev(); n.on_final("you")
assert n._native_rejects == {"filtered": 1} and spy.retained == []                          # native: filtered
s, be, _fb = P._make_stream(); p = P._host(s, rules=[Rule(heard="new york", term="New York"), Rule(heard="new york city", term="New York City")])
for t in ["visit New York", "visit New York City", "visit New York City now"]: P._on_partial(p, t)
assert [c for c in be.calls if c[0] == "bs"] == [] and s.tail == "visit New York city now" # longest once, 0 bs
s, be, _fb = P._make_stream(); p = P._host(s, rules=[Rule(heard="café au lait", term="cafe au lait")])
P._on_partial(p, "a Café Au Lait"); P._on_partial(p, "a Café Au Lait, please")
assert [c for c in be.calls if c[0] == "bs"] == [("bs", 9)] and s.tail == "a Cafe au lait, please"  # one minimal edit
print("L3 PASS: reject boundary (blocklist both directions + min_chars + native), overlapping (0 bs), Unicode (1 bs)")
PY
```

### Level 4: Scope guards + the matrix hunk-range check

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only    # ⊆ {tests/test_daemon_vocab_final.py, tests/test_daemon_vocab_partial.py, plan/.../t11_coverage_matrix.md}
git diff --exit-code -- voice_typing/ tests/test_daemon_vocab.py tests/test_prompt_engine.py tests/test_recorder_host.py README.md \
  && echo "L4 PASS: source + sibling suites untouched" || echo "L4 CHECK: source changed (must be a recorded defect) or a sibling's parallel edit"
# matrix: every changed hunk must sit on a CORRECTION row (located by TEXT — S1 shifts line numbers).
# The anchors are the matrix's OWN spellings (verified: 'overlapping + Unicode phrases', 'rejected / cancelled finals').
M=plan/010_8767744c76e2/architecture/t11_coverage_matrix.md
owned=" $(grep -niE '`--instead-of`: literal, case-insensitive WHOLE|preserve punctuation; exact configured|longest match at a position|known right boundary|utterance end is a boundary|text actually displayed|continuation casing guards|same corrected final|keep filter / minimal-edit|overlapping \+ Unicode|rejected / cancelled|Audit P1.M1.T3.S2' "$M" | cut -d: -f1 | sort -n | tr '\n' ' ')"
# (anchored to the CORRECTION rows only: T2.S1's store/CLI rows also say '--instead-of' — L25/27/37/38 at HEAD — and must stay out of `owned`.)
git diff -U0 "$M" | awk -v owned="$owned" '/^@@/ { s=$2; sub(/^-/,"",s); split(s,r,","); a=r[1]+0; n=(r[2]==""?1:r[2]+0);
  for (i=0;i<n;i++){ l=a+i; if (index(owned," " l " ")==0) { print "L4 NOTE: old line " l " is a hint/privacy/T11c row — verify it is S1'"'"'s parallel edit, not yours" } } }'
# (S1's uncommitted hint-row hunks show as NOTEs — they are not this task's; this task's hunks all land on owned rows.)
grep -rnE 'import torch|import ctranslate2|from RealtimeSTT' tests/test_daemon_vocab_final.py tests/test_daemon_vocab_partial.py || echo "L4 PASS: hermetic"
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: the 4 final-side + 2 partial-side tests exist; compile; NO change under `voice_typing/`; exactly 2 `correct()` call sites (AST: `_on_partial` + `_apply_vocabulary` only — a plain `grep -c 'correct('` reads 3 because daemon.py:2744 is a docstring mention).
- [ ] L2: 6 new pass; all four suites 64 passed; append-only (no deleted lines).
- [ ] L3: inline proof — reject boundary both directions + min_chars + native; overlapping session zero `bs`; Unicode one `bs 9`.
- [ ] L4: diff ⊆ the three paths; source + sibling suites untouched; matrix hunks on correction rows only; hermetic.

### Feature Validation (12/12 T11b inputs asserted)
- [ ] `Hyperland` → exact term; incomplete `Hyperlan` never rewritten on a partial; neighbour `Hyperlander` untouched; cancelled final → no correction keystroke; casing survives the continuation guard; same corrected final to stream/block/native/feedback/recovery; immediate-stop tail never rewritten (all pre-existing pins, still green).
- [ ] **NEW** rejected final CONTAINING a term → not resurrected (blocklist, generic), `filtered` not retained (native), the inverse boundary (reject on HEARD) pinned, AND the min_chars variant (a longer term never rescues a too-short heard text).
- [ ] **NEW** overlapping phrases through `on_partial`: longest match ONCE, zero extra revisions beyond the tail.
- [ ] **NEW** Unicode accented phrase through `on_partial`: held, then ONE minimal edit; heard accent gone.

### Code Quality / Scope Validation
- [ ] Pure test closure — no production change; rules built with keywords (`Rule(heard=, term=)`).
- [ ] Append-only under banners; T3.S3's debounce tests and S1's imports untouched; no helper renamed/moved.
- [ ] Matrix: only correction rows edited (by text), closure note added; hint/privacy/T11c rows byte-identical.

### Documentation & Deployment
- [ ] DOCS: none — no user-facing change; README 'Hints and corrections' untouched unless a recorded defect changed semantics.

---

## Anti-Patterns to Avoid

- ❌ Don't build a `Rule` positionally — it is `Rule(term, heard)`; a swapped pair silently tests the inverse mapping and manufactures a fake "Unicode defect". Use keywords. (CRITICAL #1.)
- ❌ Don't "fix" the fact that a blocklisted TERM still corrects — reject is decided on the HEARD text before correction (PRD §4.7); pin it, don't change it. (CRITICAL #2.)
- ❌ Don't assert the term's stored casing (`New York City`) on a PARTIAL — the engine diffs case-insensitively against the DISPLAYED tail; assert zero `bs` + the exact tail. The commit owns final casing. (CRITICAL #3/#5.)
- ❌ Don't expect a correction at text end on a partial — `right_closed=False` holds it raw; sequence a non-word right neighbour. (CRITICAL #4.)
- ❌ Don't edit T3.S3's debounce tests or rename the harness helpers S1's new file imports. (CRITICAL #6.)
- ❌ Don't change `voice_typing/` unless a new test is RED against a re-confirmed probe — and then only the four allowed files, recorded in the matrix. (CRITICAL #7.)
- ❌ Don't select matrix rows by line number (S1 shifts them) or touch hint/privacy/T11c rows. (GOTCHA #9.)
- ❌ Don't run pytest without both timeouts; don't invent ruff/mypy gates; don't import torch/RealtimeSTT.

---

## Confidence Score

**9.5/10** for one-pass implementation success. Every new assertion was executed against the live tree on
the suites' own harnesses and reproduces the stated values (the three reject directions including the native
route; the overlapping session with zero backspaces; the accented partial with exactly one `bs 9`), and the
two plausible "defects" a less careful implementer would chase were **disproven by probe** and documented as
contracts. The task is pure test closure with no source change, the 58-test baseline is green, and the
append-only discipline keeps it disjoint from S1 (parallel) and T3.S3. The −0.5 is tree drift between probe
and implementation (handled by the Task 0 baseline and the "investigate before editing" rule) and the
matrix's shared-file parallelism (handled by text-selected rows + the hunk-range check).

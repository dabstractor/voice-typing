# PRP — P1.M1.T3.S3: Pin the round-004 live-correction fix (no 2 s freeze, minimal edit)

## Goal

**Feature Goal**: Turn the round-004 BUG-002 fix (commit `62ac79a`) from "landed, never re-validated in
its own right" into a **pinned regression contract** at production defaults: a mid-sentence
`--instead-of` correction must reach the screen **promptly** (on its own partial, with every clock sample
the engine takes far below the 2 s revision debounce), as a **minimal edit** (a pure extend, or exactly one
`bs` of only the diverging suffix), with **no freeze and no stray rewind** before or after — and
`correction_rules=()` must stay byte-identical to the rules-free engine (no hold).

**Deliverable** (1 NEW test file; **no source change** — every probe is green at HEAD):
`tests/test_streaming_vocab_debounce.py` — 5 tests driving the REAL `VoiceTypingDaemon._on_partial`
(duck-typed self) + real `vocabulary.correct` + real `StreamingOutput` + `RecordingBackend`, with an
injected clock and `revision_debounce_s = 2.0` (the daemon's engine uses the ctor default; `stream_chunks`
defaults to `"char"`, config.py:255).

**Success Definition**:
- (a) **Window re-arm:** after the straddling candidate's immediate correction (`bs 6` + `"rland to"`),
  an ORDINARY later wobble is mirror-only (debounced), re-converges as an extend, and the whole session
  shows exactly ONE rewind — `[("bs", 6)]`. (A stale window would land the wobble at once as a second
  rewind.)
- (b) **Promptly as a clock fact:** the report's repro ('open the Hyperland' → 'open the Hyperland
  config') at a 0.25 s cadence: the corrected partial types on its own event with zero backspaces, the
  engine took NO clock sample to do it, and the next real wobble's samples read `[0.0, 0.25]` (< 2.0 s).
- (c) **Retraction:** to a different word ('open the door') → pure extend, zero `bs`, commit confirms;
  full retraction ('open the') → nothing more typed, then completion → the corrected form extends, zero `bs`.
- (d) **No-hold baseline:** a fresh engine has `correction_rules == ()`; with `correction_rules = ()` the
  raw candidate is typed in full on the first partial, identically to the rules-free engine, under the same
  production debounce/clock (`[("type", "use Hyperland")]` for both).
- (e) `timeout 120 .venv/bin/python -m pytest tests/test_streaming_vocab_debounce.py
  tests/test_daemon_vocab_partial.py tests/test_streaming_vocab_casing.py -q` → **33 passed** at HEAD
  (5 + 17 + 11; 35 once S2's two tests land). `git status --short` shows ONE new untracked file and
  **no modification** under `voice_typing/` or any existing test.

## User Persona

**Target User**: the dictation user who taught `voicectl vocab add hyprland --instead-of Hyperland` and
says names mid-sentence. **Use Case**: they dictate "open the Hyperland config". **Before the fix**: the raw
"Hyperland" appeared, then typing froze for 2 s and the word was rewound and retyped — a visible stall on
every configured term. **After**: "open the " appears, "hyprland config" extends it with no keystroke
wasted; if the raw spelling did reach the screen (mid-word growth), it is corrected at once with one
minimal edit. **Pain Points Addressed**: PRD §1 "lag/stutter/buffering reduced to imperceptible levels"
and §4.2quater "the common case is zero mid-utterance rewinds", now asserted for vocabulary.

## Why

- **The fix was never validated on its own terms.** `62ac79a` added the hold (`streaming.py:678-681`,
  `:722-724` via `vocabulary.pending_tail_start`) and the pure-correction exemption
  (`_is_correction_divergence` `:802-812`, consulted at `:751-767` to bypass `_REVISION_DEBOUNCE_S = 2.0`)
  together with four production-debounce tests in `tests/test_daemon_vocab_partial.py:281-386`. Both
  suites are green at HEAD (28 passed) and P1.M1.T1.S2 re-observed the round-004 legs — but the pins have
  gaps (below) that would let a regression of the *stall* class through.
- **What is already pinned (do not duplicate):** the exact repro (hold → pure extend → commit confirms), the
  straddling candidate (immediate `bs 6` + `"rland to"` while the window is fresh at 0.0), a prefix
  retraction ('open the hyper'), and the debounce control (engine without rules + daemon with rules →
  raw displayed, mirror-only until 3.0 − 0.0 ≥ 2.0). `tests/test_streaming_vocab_casing.py` was NOT
  touched by `62ac79a` (git shows no diff) — nothing to add there.
- **The four gaps this task closes:** (G1) nothing asserts the window RE-ARMS after an immediate
  correction, so a later ordinary wobble is still debounced — a stale window would produce a second,
  *un-corrected* mid-utterance rewind; (G2) "promptly" is only shown with a `FakeClock(0.0, 3.0)`, which
  cannot tell "typed at once" from "typed after a 3 s jump" if a regression ever moved the correction
  onto a clock-sampling path; (G3) only a prefix retraction is pinned, not a different word or a full
  retraction followed by completion; (G4) `correction_rules=()` is only compared at ZERO debounce (:198),
  not under the production debounce as the explicit no-hold baseline.
- **Scope discipline.** Tests only ("no engine behavior change unless a case fails" — none does). S2
  (parallel) APPENDS to `test_daemon_vocab_partial.py` and edits the matrix's correction rows; S1 edits the
  hint rows. A NEW file has zero merge contact. DOCS: none (internal engine behaviour; README states the
  correction contract, not the debounce).

## What

Add one hermetic test module that pins G1–G4 on the real engine at production defaults. No production
code, README, config or sibling-suite change.

### Success Criteria

- [ ] `tests/test_streaming_vocab_debounce.py` exists with the 5 tests named below (verbatim bodies), a
      module docstring stating the hermeticity + run command, and `PRODUCTION_DEBOUNCE_S = 2.0`.
- [ ] G1: after the immediate correction, a wobble types nothing; re-convergence extends; `_rewinds(be) ==
      [("bs", 6)]` for the session.
- [ ] G2: the corrected partial types with zero `bs`; `clock.samples == []` right after it; `[0.0, 0.25]`
      after two wobble partials; `_rewinds(be) == []`.
- [ ] G3: both retraction flows show zero `bs` through commit; committed strings end with the trailing space.
- [ ] G4: default `correction_rules == ()`; `correction_rules = ()` → `be.calls == base_be.calls ==
      [("type", "use Hyperland")]`.
- [ ] The two existing suites pass UNMODIFIED; the three files together → 33 passed; no tracked file changes.

## All Needed Context

### Context Completeness Check

_Pass._ The engine paths are cited by line and their decision rules quoted; every new test body is given
verbatim with PROBE-EXACT expected values from HEAD `68e3de5`; the harness (`_make_stream`, `FakeClock`,
`_host`, `_on_partial`, `RULES`) is documented with its defaults and import paths; what the existing
tests already pin is enumerated by name so nothing is duplicated; the parallel siblings' file boundaries
are disjoint by construction (new file). Hermetic: no torch/CUDA/mic/socket.

### Documentation & References

```yaml
# MUST READ — this task's research: on-disk state, the four gaps, the probe values, decisions D1–D3
- docfile: plan/010_8767744c76e2/P1M1T3S3/research/live_correction_pins.md
  why: "§1 what 62ac79a changed and what :281-:386 already pin (incl. the fact that the casing suite was
        NOT part of the commit). §2 the gaps G1–G4 with WHY each is regression-sensitive. §3 the exact
        probe values every assertion below is transcribed from. §4 D1: new file (S2 appends to the
        partial suite at EOF in parallel)."
  critical: "G1 is the non-obvious one: the correction path resets `_diverged_since = None` AFTER the edit
            (streaming.py:~797). If a refactor dropped that reset, the next ordinary wobble would land
            immediately (3.0 − 0.0 ≥ 2.0) as a second rewind — only the new test would see it."

# THE ENGINE (read-only; the oracle)
- file: voice_typing/streaming.py
  why: "_REVISION_DEBOUNCE_S :100; ctor :224-233 (append_space=True, stream_chunks='char',
        revision_debounce_s=_REVISION_DEBOUNCE_S, clock=time.monotonic) and `self.correction_rules = ()`
        :265; on_partial :606-800: EXTEND path with the pending-candidate hold :678-681 (only a candidate
        FULLY inside the delta is held), fresh-start hold :722-724, the REVISE path :750-767 (`now =
        self._clock()` is the ONLY clock sample; `_is_correction_divergence` bypasses the debounce), the
        minimal edit :773-797 (k = ci common prefix; `press_backspace(len(tail) − keep_n)`), the window
        re-arm `_diverged_since = None` :~798; `_is_correction_divergence` :802-812."
  pattern: "Hold ⇒ the corrected partial is a pure EXTEND (no clock sample, zero bs). Straddling ⇒ a
            REVISE that is exempt (lands now, ONE bs of the diverging suffix), then the window re-arms."
  gotcha: "The clock is sampled ONLY in the REVISE path. An assertion `clock.samples == []` after the
           correction is therefore a proof that no window was ever opened for it."
- file: voice_typing/vocabulary.py
  why: "correct :562 (right_closed=False holds a match ending at text end); pending_tail_start :612 —
        leftmost original index of a heard match ending exactly at text end, `len(text)` when none."
- file: voice_typing/daemon.py
  why: ":1679-1685 builds the engine with the ctor-default debounce/clock and `stream_chunks=
        cfg.output.stream_chunks` (default 'char', config.py:255); `_on_partial` corrects with
        right_closed=False BEFORE `stream.on_partial`; `_sync_preferred_terms` hands the engine BOTH
        `preferred_terms` and `correction_rules` (pinned by test_daemon_vocab_partial.py:387)."

# THE HARNESS TO REUSE (import — do not copy or modify)
- file: tests/test_streaming_core.py
  why: "`FakeClock(*values)` :64-74 — pops scripted values, REPEATS the last; `_make_stream(backend=None,
        *, streaming=True, clock=None, revision_debounce_s=0.0)` :77-89 → `(StreamingOutput,
        RecordingBackend, FakeFeedback)`. The backend's `.calls` is a list of `('type', s) | ('bs', n)`."
  gotcha: "`_make_stream()`'s DEFAULT debounce is 0.0 — every test here MUST pass `revision_debounce_s=2.0`
           explicitly (that is what 'production defaults' means in this harness)."
- file: tests/test_daemon_vocab_partial.py
  why: "`RULES = [Rule(heard='hyperland', term='hyprland')]` :46; `_host(stream, rules=…)` :62-78 (the
        duck-typed daemon self `_on_partial` touches; sets `_vocab.rules`); `_on_partial(d, text)` :80
        drives the REAL `VoiceTypingDaemon._on_partial`. Its :281-:386 production tests are the existing
        pins — read them, do not edit them (S2 appends below them in parallel)."
  pattern: "Production engine = `_make_stream(clock=…, revision_debounce_s=2.0)` then
            `stream.correction_rules = tuple(RULES)` — exactly what the arm sync does."

# THE SIBLING CONTRACT — S2 (parallel; append-only to the same suite)
- docfile: plan/010_8767744c76e2/P1M1T3S2/PRP.md
  why: "Appends 2 partial-side tests to tests/test_daemon_vocab_partial.py at EOF (zero debounce) and 4 to
        test_daemon_vocab_final.py; edits the matrix's correction rows; guarantees zero `voice_typing/`
        change. Its CRITICAL #6 names the :281-374 production-debounce tests as THIS task's."
  critical: "Because S2 appends at EOF of test_daemon_vocab_partial.py, this task must NOT append there —
            a new file keeps both diffs disjoint and S2's 58→64 gate intact."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/streaming.py           # the fix: hold :678-681/:722-724, exemption :751-767/:802-812.        (read-only)
voice_typing/vocabulary.py          # correct :562, pending_tail_start :612.                              (read-only)
tests/test_streaming_core.py        # FakeClock :64, _make_stream :77 (DEFAULT debounce 0.0).             (read-only; import)
tests/test_daemon_vocab_partial.py  # RULES/_host/_on_partial; production pins :281-:386; 17 passed.     (read-only; import; S2 appends)
tests/test_streaming_vocab_casing.py# 11 passed; NOT touched by 62ac79a.                                 (read-only)
tests/test_streaming_vocab_debounce.py   # ← CREATE: the 5 missing pins.
```

### Desired Codebase tree with files to be added

```bash
tests/test_streaming_vocab_debounce.py   # CREATE — 5 tests: window re-arm, prompt-at-cadence, retract-other-word,
#                                        # retract-full-then-complete, no-rules no-hold baseline. Hermetic.
# Nothing else: no voice_typing/ change, no README (DOCS: none), no matrix edit (S1/S2 own it in parallel).
```

### Known Gotchas of our Codebase & Library Quirks

```python
# CRITICAL #1 — PRODUCTION DEFAULTS MEAN AN EXPLICIT 2.0. `_make_stream()` defaults `revision_debounce_s`
# to 0.0 (edits land at once). Every test in this file passes `revision_debounce_s=PRODUCTION_DEBOUNCE_S`
# (= streaming._REVISION_DEBOUNCE_S = 2.0) and sets `stream.correction_rules = tuple(RULES)` AFTER
# construction — the same two facts the daemon's engine has (ctor default + arm sync).

# CRITICAL #2 — THE CLOCK IS SAMPLED ONLY IN THE REVISE PATH. A hold ⇒ pure EXTEND ⇒ zero samples;
# a straddling correction ⇒ ONE sample (opens the window) then the exemption lands the edit and the code
# resets `_diverged_since = None`. `FakeClock(0.0, 3.0)` makes the SECOND sample satisfy the debounce
# (3.0 − t ≥ 2.0 for any t ≤ 1.0) — which is exactly how G1 detects a stale window and how the existing
# debounce control works.

# CRITICAL #3 — EXPECTED VALUES ARE PROBE-EXACT; DO NOT "IMPROVE" THEM. The straddling edit is
# ('bs', 6) + ('type', 'rland to') because the ci common prefix is 'use Hyp' (the displayed capital 'H'
# is KEPT — PRD "compare against the text actually displayed"; final casing is the commit's). The
# commits append ' now ' / ' please ' (leading AND trailing space) because append_space=True and the
# typed tail has no trailing space.

# CRITICAL #4 — DRIVE THROUGH `daemon._on_partial` (imported `_on_partial`), NOT `stream.on_partial`
# DIRECTLY: the DAEMON runs `correct(text, rules, right_closed=False)` before the engine; feeding the
# engine raw partials would exercise a path production never takes.

# CRITICAL #5 — NEW FILE ONLY. Do not append to test_daemon_vocab_partial.py (S2 does, at EOF, in
# parallel), do not edit :281-:386, test_streaming_vocab_casing.py, test_streaming_core.py, or anything
# under voice_typing/. If a new test is RED, the tree drifted from the probe — STOP and report; do not
# change the engine to make it pass ("no engine behavior change unless a case fails" — and then only
# after re-confirming the probe against streaming.py).

# GOTCHA #6 — IMPORTS: `from test_streaming_core import FakeClock, _make_stream` and
# `from test_daemon_vocab_partial import RULES, _host, _on_partial` work because tests/ is importable
# (the partial suite itself does `from test_streaming_core import …`). Import ONLY non-test names —
# importing a `test_*` function would re-collect it under this module.

# GOTCHA #7 — FULL PATHS + two timeouts: `timeout 120 .venv/bin/python -m pytest <files> -q`
# (bash-tool 180). Hermetic (conftest heavy-import blocker): no torch/CUDA/mic/live socket.
# pytest only (no ruff/mypy). Never bare python/pytest/uv.

# GOTCHA #8 — PIPELINE CHECKS: none are configured (no .prd/checks.json). The pytest command in (e) is
# the item's required gate; the orchestrator may run it after you exit. Never promise it is skipped.
```

## Implementation Blueprint

### Data models and structure

None — a pure test-closure task. The only "types" are the recorder's `('type', str) | ('bs', int)` calls
and a 12-line `RecordingClock` wrapper defined in the test module.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: BASELINE — the two existing suites are green and the fix is on disk
  - RUN: grep -c 'def _is_correction_divergence\|self.correction_rules: tuple = ()' voice_typing/streaming.py
         grep -c 'def pending_tail_start' voice_typing/vocabulary.py
         timeout 120 .venv/bin/python -m pytest tests/test_daemon_vocab_partial.py tests/test_streaming_vocab_casing.py -q
  - EXPECT: grep ≥ 3 and ≥ 1; 28 passed. Any red is pre-existing — STOP and report (do not "fix" it).

Task 1: CREATE tests/test_streaming_vocab_debounce.py (verbatim — PROBE-EXACT at HEAD 68e3de5)
  - CONTENT:
    """tests/test_streaming_vocab_debounce.py — P1.M1.T3.S3: regression pins for the round-004
    BUG-002 live-correction fix (commit 62ac79a), at PRODUCTION defaults.

        timeout 120 .venv/bin/python -m pytest tests/test_streaming_vocab_debounce.py -q

    Round-004 BUG-002: a mid-sentence `--instead-of` correction froze live typing for the full 2 s
    revision debounce and then rewound. The fix (voice_typing/streaming.py) holds an UNDECIDED trailing
    candidate off the screen (`vocabulary.pending_tail_start`) so the corrected partial arrives as a
    pure EXTEND, and lands a pure-correction divergence immediately (`_is_correction_divergence`
    bypasses the debounce). tests/test_daemon_vocab_partial.py :281-:386 already pin the exact repro,
    the straddling candidate and a prefix retraction; this file adds the missing pins: the window
    RE-ARMS after an immediate correction (a later ordinary wobble is still debounced), "promptly" as
    a clock fact at a realistic cadence, retraction to another word / full retraction then completion,
    and `correction_rules=()` as the no-hold baseline under the production debounce. PRD §1
    "lag/stutter/buffering reduced to imperceptible levels" and §4.2quater "zero mid-utterance
    rewinds" — asserted for vocabulary.

    Hermetic: the REAL `VoiceTypingDaemon._on_partial` (duck-typed self) + real `correct()` + real
    `StreamingOutput` + `RecordingBackend` from tests/test_streaming_core; an injected clock; NO
    torch/CUDA/mic/socket. No engine behaviour is expected to change: every value below was probed
    at HEAD 68e3de5.
    """
    from __future__ import annotations

    from test_streaming_core import FakeClock, _make_stream

    from test_daemon_vocab_partial import RULES, _host, _on_partial

    PRODUCTION_DEBOUNCE_S = 2.0  # streaming._REVISION_DEBOUNCE_S — never _make_stream's 0.0 default here


    class RecordingClock:
        """FakeClock that records every sample the engine takes (what "promptly" means, as a fact)."""

        def __init__(self, *values: float) -> None:
            self._clock = FakeClock(*values)
            self.samples: list[float] = []

        def __call__(self) -> float:
            value = self._clock()
            self.samples.append(value)
            return value


    def _production(clock):
        """A production-default engine (2.0 s debounce, char chunks, append_space) holding the arm's
        rules exactly as `_sync_preferred_terms` hands them, driven through the real daemon `_on_partial`."""
        stream, be, fb = _make_stream(clock=clock, revision_debounce_s=PRODUCTION_DEBOUNCE_S)
        stream.correction_rules = tuple(RULES)
        return stream, be, fb, _host(stream, rules=RULES)


    def _rewinds(be) -> list:
        return [call for call in be.calls if call[0] == "bs"]


    def test_immediate_correction_re_arms_the_window_a_later_wobble_is_still_debounced():
        """Straddling candidate → the correction lands NOW as ONE minimal edit. The engine must then
        have CLOSED its divergence window: a later ORDINARY wobble is not a correction, so it is
        mirror-only until it persists (3.0 − 3.0 < 2.0). Had the window stayed stale (0.0), this wobble
        would land at once as a SECOND mid-utterance rewind (bs 1 + 'wo'). Exactly one rewind overall."""
        clock = FakeClock(0.0, 3.0)
        stream, be, _fb, d = _production(clock)
        for text in ("use Hyperlan", "use Hyperland", "use Hyperland to"):
            _on_partial(d, text)
        assert be.calls == [("type", "use Hyperlan"), ("type", "d"), ("bs", 6), ("type", "rland to")]
        assert stream.tail == "use Hyprland to"
        _on_partial(d, "use Hyprland two")  # decoder wobble: diverges, but is NOT a correction
        assert be.calls == [("type", "use Hyperlan"), ("type", "d"), ("bs", 6), ("type", "rland to")]  # nothing typed
        assert stream.tail == "use Hyprland to"  # the tail stays on screen (mirror-only)
        _on_partial(d, "use Hyprland to edit")  # re-convergence closes the window: a pure extend
        assert be.calls == [
            ("type", "use Hyperlan"),
            ("type", "d"),
            ("bs", 6),
            ("type", "rland to"),
            ("type", " edit"),
        ]
        assert stream.tail == "use Hyprland to edit"
        assert _rewinds(be) == [("bs", 6)]  # PRD §4.2quater: exactly one correction, no stray rewind


    def test_held_correction_is_prompt_at_a_realistic_cadence():
        """The report's repro with the clock advancing 0.25 s per sample (live partials ~4/s): the
        corrected partial types on ITS OWN event with zero backspaces while the engine has taken NO
        clock sample to do it — and the next real wobble's samples read far below the 2 s debounce. If
        the correction were debounced, it could not have landed here."""
        clock = RecordingClock(0.0, 0.25, 0.5, 0.75, 1.0)
        stream, be, _fb, d = _production(clock)
        _on_partial(d, "open the Hyperland")  # candidate at text end: held off screen
        assert be.calls == [("type", "open the ")]
        assert stream.tail == "open the "
        _on_partial(d, "open the Hyperland config")  # boundary known: the corrected form is a pure extend
        assert be.calls == [("type", "open the "), ("type", "hyprland config")]
        assert stream.tail == "open the hyprland config"
        assert clock.samples == []  # the extend path never consults the clock: no window was opened
        _on_partial(d, "open the hyprland con fig")  # a real wobble AFTER the correction: still debounced
        _on_partial(d, "open the hyprland con fig")
        assert be.calls == [("type", "open the "), ("type", "hyprland config")]  # mirror-only, nothing typed
        assert clock.samples == [0.0, 0.25]
        assert all(sample < PRODUCTION_DEBOUNCE_S for sample in clock.samples)
        _on_partial(d, "open the hyprland config and")  # re-convergence
        assert be.calls == [("type", "open the "), ("type", "hyprland config"), ("type", " and")]
        assert stream.tail == "open the hyprland config and"
        assert _rewinds(be) == []


    def test_held_candidate_retracting_to_another_word_is_a_pure_extend():
        """The decoder abandons the held candidate for a different word: nothing was displayed, so the
        new word types as an extension — zero backspaces — and the commit confirms without a rewind."""
        stream, be, _fb, d = _production(FakeClock(0.0, 3.0))
        _on_partial(d, "open the Hyperland")
        _on_partial(d, "open the door")
        assert be.calls == [("type", "open the "), ("type", "door")]
        assert stream.tail == "open the door"
        stream.commit("open the door now")
        assert be.calls == [("type", "open the "), ("type", "door"), ("type", " now ")]
        assert stream.committed == "open the door now "
        assert _rewinds(be) == []


    def test_held_candidate_fully_retracted_then_completed_never_rewinds():
        """The candidate dissolves entirely ('open the') and comes back completed: nothing to rewind at
        either step; the corrected completion extends the held tail."""
        stream, be, _fb, d = _production(FakeClock(0.0, 3.0))
        _on_partial(d, "open the Hyperland")
        _on_partial(d, "open the")  # full retraction: nothing more typed, nothing rewound
        assert be.calls == [("type", "open the ")]
        assert stream.tail == "open the "
        _on_partial(d, "open the Hyperland config")  # completed, with a known right boundary
        assert be.calls == [("type", "open the "), ("type", "hyprland config")]
        assert stream.tail == "open the hyprland config"
        stream.commit("open the hyprland config please")
        assert be.calls == [("type", "open the "), ("type", "hyprland config"), ("type", " please ")]
        assert stream.committed == "open the hyprland config please "
        assert _rewinds(be) == []


    def test_no_rules_on_the_engine_is_the_no_hold_baseline():
        """`correction_rules=()` (the constructor default) is byte-identical to the rules-free engine:
        no hold — the raw candidate is typed in full — under the SAME production debounce and clock."""
        fresh, _be, _fb = _make_stream()
        assert fresh.correction_rules == ()
        base, base_be, _fb = _make_stream(clock=FakeClock(0.0, 3.0), revision_debounce_s=PRODUCTION_DEBOUNCE_S)
        base.on_partial("use Hyperland")  # rules-free baseline: the raw partial goes straight to the engine
        stream, be, _fb, d = _production(FakeClock(0.0, 3.0))
        stream.correction_rules = ()  # the arm sync did not hand the rules over
        _on_partial(d, "use Hyperland")  # the daemon's correct() holds it; the engine does not
        assert be.calls == base_be.calls == [("type", "use Hyperland")]
  - DO NOT: modify any existing file; copy harness helpers instead of importing; feed `stream.on_partial`
    directly; use `_make_stream()`'s zero debounce; touch the matrix (S1/S2) or README.

Task 2: VERIFY (L1–L4). If committing: "P1.M1.T3.S3: pin the round-004 live-correction fix at production
  defaults — window re-arm after an immediate correction, prompt-at-cadence clock proof, retract-to-other-
  word / full-retraction-then-completion, correction_rules=() no-hold baseline; no engine change".
```

### Implementation Patterns & Key Details

```python
# PATTERN 1 — production engine + arm sync, driven through the real daemon seam (CRITICAL #1/#4):
stream, be, fb = _make_stream(clock=clock, revision_debounce_s=2.0)
stream.correction_rules = tuple(RULES)          # what _sync_preferred_terms does at arm
d = _host(stream, rules=RULES)                  # daemon-side correct(right_closed=False) runs in _on_partial
_on_partial(d, "open the Hyperland")            # -> ('type', 'open the ')      (held: no raw candidate)

# PATTERN 2 — the three proofs this file adds:
#   no window:   assert clock.samples == []                    (extend path never samples the clock)
#   re-arm:      wobble after the exempt edit types NOTHING;  _rewinds(be) == [("bs", 6)]
#   no hold:     stream.correction_rules = ()  ->  be.calls == rules-free engine's calls
```

### Integration Points

```yaml
UPSTREAM / UNCHANGED (read-only — the oracle this task pins):
  streaming.on_partial (hold :678-681/:722-724; exemption :751-767/:802-812; window re-arm :~798);
  vocabulary.correct :562 / pending_tail_start :612; daemon._on_partial + _sync_preferred_terms; engine
  ctor defaults (daemon.py:1679-1685; config.stream_chunks default "char").

DOWNSTREAM: P1.M1.T3.S2 (parallel) appends to test_daemon_vocab_partial.py — unaffected (this task adds a
  NEW file; S2's 58→64 count and the :281-:386 pins stay byte-identical). P1.M2.T1.S1 (T11c harness) and
  P1.M3.T1.S1 (docs sweep) may cite these tests as the "lag/stutter imperceptible" + "zero mid-utterance
  rewinds" regression pins for vocabulary. The coverage matrix is NOT edited here (S1 hint rows / S2
  correction rows are being edited in parallel; DOCS: none).

NO CHANGE: voice_typing/**, tests/test_streaming_core.py, tests/test_daemon_vocab_partial.py,
  tests/test_streaming_vocab_casing.py, README.md, config.toml, the matrix.
```

## Validation Loop

> Full paths; two timeouts (inner `timeout 120`, bash-tool 180). pytest only. Hermetic. No pipeline
> checks are configured (no `.prd/checks.json`): the gate in Level 2 is the item's required check — the
> orchestrator may run it after you exit.

### Level 1: The file landed (and nothing else did)

```bash
cd /home/dustin/projects/voice-typing
test -f tests/test_streaming_vocab_debounce.py && grep -c '^def test_' tests/test_streaming_vocab_debounce.py   # 5
grep -c 'PRODUCTION_DEBOUNCE_S = 2.0' tests/test_streaming_vocab_debounce.py                                 # 1
.venv/bin/python -m py_compile tests/test_streaming_vocab_debounce.py && echo "L1 PASS: compiles"
git status --short | grep -v '^??' | grep . && echo "L1 FAIL: a tracked file was modified" || echo "L1 PASS: only the new untracked file"
```

### Level 2: The new suite + the two existing suites (unmodified)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_streaming_vocab_debounce.py -q 2>&1 | tail -3                                    # 5 passed
timeout 120 .venv/bin/python -m pytest tests/test_streaming_vocab_debounce.py tests/test_daemon_vocab_partial.py tests/test_streaming_vocab_casing.py -q 2>&1 | tail -3
# Expected: 33 passed (5 + 17 + 11). If S2 has landed its 2 partial-side tests: 35 passed.
git diff --exit-code -- voice_typing/ tests/ && echo "L2 PASS: no existing file changed"     # the new file is untracked
```

### Level 3: The behavioral proof (hermetic inline — the research probe; must print PASS unchanged)

```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python - <<'PY'
import sys; sys.path.insert(0, "tests")
from test_streaming_core import FakeClock, _make_stream
import test_daemon_vocab_partial as P
def prod(clock):
    s, be, fb = _make_stream(clock=clock, revision_debounce_s=2.0); s.correction_rules = tuple(P.RULES)
    return s, be, P._host(s, rules=P.RULES)
s, be, d = prod(FakeClock(0.0, 3.0))
for t in ["use Hyperlan", "use Hyperland", "use Hyperland to", "use Hyprland two"]: P._on_partial(d, t)
assert be.calls == [("type", "use Hyperlan"), ("type", "d"), ("bs", 6), ("type", "rland to")]   # wobble: nothing typed
P._on_partial(d, "use Hyprland to edit"); assert [c for c in be.calls if c[0] == "bs"] == [("bs", 6)]
s, be, d = prod(FakeClock(0.0, 3.0)); P._on_partial(d, "open the Hyperland"); P._on_partial(d, "open the Hyperland config")
assert be.calls == [("type", "open the "), ("type", "hyprland config")] and not any(c[0] == "bs" for c in be.calls)
s, be, d = prod(FakeClock(0.0, 3.0)); P._on_partial(d, "open the Hyperland"); P._on_partial(d, "open the")
P._on_partial(d, "open the Hyperland config"); assert be.calls == [("type", "open the "), ("type", "hyprland config")]
s, be, d = prod(FakeClock(0.0, 3.0)); s.correction_rules = (); P._on_partial(d, "use Hyperland"); assert be.calls == [("type", "use Hyperland")]
print("L3 PASS: one rewind after an immediate correction, prompt extend, full-retraction extend, no-hold baseline")
PY
```

### Level 4: Scope guards

```bash
cd /home/dustin/projects/voice-typing
git status --short | grep '^??'                      # exactly: ?? tests/test_streaming_vocab_debounce.py
git diff --exit-code -- voice_typing/ && echo "L4 PASS: engine untouched"
grep -rnE 'import torch|import ctranslate2|from RealtimeSTT|socket\.' tests/test_streaming_vocab_debounce.py || echo "L4 PASS: hermetic"
grep -c 'revision_debounce_s=PRODUCTION_DEBOUNCE_S' tests/test_streaming_vocab_debounce.py   # 2 (helper + baseline)
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: new file with 5 tests; compiles; only untracked change is the new file.
- [ ] L2: 5 passed alone; 33 passed with the two existing suites (35 after S2 lands); no existing file changed.
- [ ] L3: inline probe prints PASS (values identical to HEAD).
- [ ] L4: `voice_typing/` untouched; hermetic; the production debounce is passed explicitly.

### Feature Validation
- [ ] Window re-arm: after the immediate `bs 6` correction, an ordinary wobble is mirror-only and re-converges; exactly one rewind.
- [ ] Promptly: the corrected partial types on its own event, zero `bs`, zero clock samples; later wobble samples `[0.0, 0.25]` < 2.0 s.
- [ ] Retraction to another word / full retraction then completion: zero `bs` through commit; commits confirm.
- [ ] `correction_rules=()` default and explicit: no hold — identical first partial to the rules-free engine.
- [ ] Existing pins (exact repro, straddling, prefix retraction, debounce control) still green and unmodified.

### Code Quality / Scope Validation
- [ ] New file only; harness imported, not copied; driven through `daemon._on_partial`; rules built from `RULES`.
- [ ] No engine, README, config, matrix or sibling-suite change; S2's append target untouched.

### Documentation & Deployment
- [ ] Module docstring states the contract, the hermeticity, the run command, and what :281-:386 already pin. DOCS: none.

---

## Anti-Patterns to Avoid

- ❌ Don't append to `tests/test_daemon_vocab_partial.py` — S2 does, at EOF, in parallel; use the new file. (CRITICAL #5.)
- ❌ Don't rely on `_make_stream()`'s default debounce (0.0) — pass `revision_debounce_s=2.0`; that is the production default the daemon's engine gets. (CRITICAL #1.)
- ❌ Don't feed `stream.on_partial` raw partials — production corrects in the daemon first; drive `_on_partial`. (CRITICAL #4.)
- ❌ Don't "correct" the expected values to the term's casing (`Hyprland` on the partial) or drop the commit's leading/trailing spaces — the values are the engine's real behaviour (ci diff vs the displayed tail; `append_space`). (CRITICAL #3.)
- ❌ Don't change the engine if a test is red — re-run the probe, then STOP and report; the item forbids behaviour change unless a case fails against a re-confirmed probe.
- ❌ Don't import `test_*` names from the sibling modules (pytest would collect them twice); don't run pytest without both timeouts; don't invent ruff/mypy gates.

---

## Confidence Score

**9.5/10** for one-pass implementation success. Every assertion in the five test bodies was **executed
against the live tree** at HEAD `68e3de5` and reproduces the stated values, the two existing suites are
green (28 passed), and the deliverable is a single new hermetic file that imports the existing harness —
so the change cannot regress production or collide with S2's parallel append. The gaps it closes are the
ones a regression of the stall class would slip through (a stale divergence window, a correction moved
onto a clock-sampling path, a broken hold on non-prefix retractions). The −0.5 is tree drift between
probe and implementation (handled by the Task 0 baseline and the "STOP if red" rule) and the inherent
limit that a retracted-candidate pin can only enumerate representative decoder shapes.

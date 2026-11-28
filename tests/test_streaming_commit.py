"""Unit tests for StreamingOutput.commit()/reset_session() (PRD §4.2quater R2 — P1.M2.T6.S2).

Pure-Python: no CUDA, no mic, no real keystrokes — reuses the S1 doubles
(RecordingBackend / FakeFeedback / FakeClock) from tests/test_streaming_core.py.
Run:
    cd /home/dustin/projects/voice-typing
    timeout 120 .venv/bin/python -m pytest tests/test_streaming_commit.py tests/test_streaming_core.py -q

Covers: prefix-extend commit types only the guarded delta + trailing space; a
differing commit rewinds EXACTLY len(tail) and retypes the guarded final; commits
are NOT subject to the >=300 ms full-rewind rate limit; the checkpoint advances so
the next utterance's partials diff against an empty tail and its casing guard sees
the new committed text; append_space=False types no space; frozen commit touches no
backend and absorbs the tail; backend failure inside commit freezes and never
propagates; reset_session() clears everything INCLUDING frozen; and the
context_after_last_boundary() slicing helper.
"""
from __future__ import annotations

import random

import pytest

from voice_typing.streaming import StreamingOutput, context_after_last_boundary
from voice_typing.textproc import apply_streaming_guards
from voice_typing.typing_backends import TypingBackend


# ---------------------------------------------------------------------------
# Test doubles (copied verbatim from tests/test_streaming_core.py, S1 pattern)
# ---------------------------------------------------------------------------

class RecordingBackend(TypingBackend):
    """Records (method, arg) calls; never spawns a subprocess. Optionally raises.

    press_backspace(n<=0) is a no-op and is NOT recorded (backend contract).
    """

    def __init__(self, *, fail_backspace: bool = False, fail_type: bool = False) -> None:
        self.calls: list[tuple[str, object]] = []
        self._fail_backspace = fail_backspace
        self._fail_type = fail_type

    def type_text(self, text: str) -> None:
        if self._fail_type:
            raise RuntimeError("type_text failed (test)")
        self.calls.append(("type", text))

    def press_backspace(self, n: int) -> None:
        if n <= 0:
            return  # contract no-op — nothing recorded
        if self._fail_backspace:
            raise RuntimeError("press_backspace failed (test)")
        self.calls.append(("bs", n))


class FakeFeedback:
    """Captures update_partial args in order (the Feedback partial mirror)."""

    def __init__(self) -> None:
        self.partials: list[str] = []

    def update_partial(self, text: str) -> None:
        self.partials.append(text)


class FakeClock:
    """Deterministic monotonic clock: pops scripted values, repeating the last."""

    def __init__(self, *values: float) -> None:
        self._values = list(values) or [0.0]
        self._i = 0

    def __call__(self) -> float:
        v = self._values[min(self._i, len(self._values) - 1)]
        self._i += 1
        return v


def _make_stream(
    backend: RecordingBackend | None = None,
    *,
    streaming: bool = True,
    append_space: bool = True,
    clock: FakeClock | None = None,
    revision_debounce_s: float = 0.0,
) -> tuple[StreamingOutput, RecordingBackend, FakeFeedback]:
    backend = backend if backend is not None else RecordingBackend()
    fb = FakeFeedback()
    kwargs: dict = {"append_space": append_space, "revision_debounce_s": revision_debounce_s}
    if clock is not None:
        kwargs["clock"] = clock
    return StreamingOutput(backend, fb, streaming, **kwargs), backend, fb


def _typed(backend: RecordingBackend) -> list[str]:
    """Just the type_text args, in order."""
    return [arg for method, arg in backend.calls if method == "type"]


# ---------------------------------------------------------------------------
# Commit: prefix-extend path (delta + space only)
# ---------------------------------------------------------------------------

def test_commit_extend_types_only_delta_and_space():
    stream, be, fb = _make_stream()
    stream.on_partial("hello wor")          # fresh start: types the whole partial
    stream.commit("hello world")            # final extends the tail -> delta + space
    assert be.calls == [("type", "hello wor"), ("type", "ld ")]
    assert stream.tail == ""                # checkpoint advanced: nothing pending
    assert stream.committed == "hello world "
    assert fb.partials[-1] == "hello world "


def test_commit_keeps_final_capital_and_period_from_empty_committed():
    # BUG-003 fix: the commit guard keys on the PRIOR COMMITTED text — empty at
    # session start — so the whole final lands VERBATIM: the model's capital +
    # sentence period are KEPT (the old delta-guard read the tail's mid-sentence
    # context and ate both). The final's own "Stop." waffle stays authoritative.
    stream, be, _fb = _make_stream()
    stream.on_partial("then he said")
    stream.commit("then he said Stop.")     # empty committed -> verbatim final
    assert _typed(be) == ["then he said", " Stop. "]  # space GLUED into the payload
    assert stream.committed == "then he said Stop. "


def test_commit_empty_delta_defers_the_space_lazily():
    # tail already matches the final exactly: ZERO further keystrokes (Rev 3c/3d —
    # a lone-space spawn is exactly the sub-2 ms burst class browsers drop); the
    # separator is carried lazily and rides INSIDE the next typed payload.
    stream, be, _fb = _make_stream()
    stream.on_partial("hello world")
    stream.commit("hello world")
    assert be.calls == [("type", "hello world")]
    assert stream.committed == "hello world "   # checkpoint includes the deferred space
    stream.on_partial("more")
    assert be.calls == [("type", "hello world"), ("type", " more")]  # separator glued to the next payload


def test_commit_extend_matches_case_insensitively():
    # BUG-008 mirror: a capitalized final over a guard-lowercased tail commits
    # as a delta + trailing space — no rewind (screen text is identical either
    # way because the delta guard re-applies the same casing policy).
    stream, be, _fb = _make_stream()
    stream.commit("and then he said")        # seeds mid-sentence committed
    stream.on_partial("The quick")           # guard lowercases -> "the quick"
    stream.commit("The quick brown fox")     # capital final over guarded tail: EXTEND
    assert not [c for c in be.calls if c[0] == "bs"]
    assert be.calls == [
        ("type", "and then he said "),
        ("type", "the quick"),
        ("type", " brown fox "),
    ]
    assert stream.committed == "and then he said the quick brown fox "


# ---------------------------------------------------------------------------
# Commit: revise / fresh path (minimal-diff rewind + guarded suffix retype —
# the SAME common-prefix rule as partial typing; PRD §4.2quater rule 2, amended)
# ---------------------------------------------------------------------------

def test_commit_revise_backspaces_exactly_the_diverging_suffix():
    stream, be, _fb = _make_stream()
    stream.on_partial("hello world")        # tail = "hello world" (11 chars)
    stream.commit("hello there")            # k=6 -> bs 5, type "there"; NOT rate-limited
    assert be.calls == [
        ("type", "hello world"),
        ("bs", 5),
        ("type", "there "),
    ]
    assert stream.committed == "hello there "


def test_commit_confirming_prefix_rewinds_only_the_diverging_suffix():
    # T8b: a commit that confirms most of the typed tail rewinds ONLY the
    # diverging suffix — a whole-tail rewind for a tail-only edit is a FAILURE.
    stream, be, _fb = _make_stream()
    stream.on_partial("hello world foo")
    stream.commit("hello world bar")        # k=12 -> bs 3, type "bar"
    assert be.calls == [
        ("type", "hello world foo"),
        ("bs", 3),
        ("type", "bar "),
    ]
    assert stream.committed == "hello world bar "


def test_commit_fresh_start_no_backspace_recorded():
    # No tail (commit without any partial): no backspace event at all (n<=0 no-op
    # must not be recorded), just the guarded final + space.
    stream, be, _fb = _make_stream()
    stream.commit("Hello world")
    assert be.calls == [("type", "Hello world ")]
    assert stream.committed == "Hello world "


def test_commit_not_rate_limited_back_to_back():
    # Two full-rewind commits back-to-back on a clock that NEVER advances: both must
    # go through (if commit consulted/stamped the limiter, the second would freeze).
    stream, be, _fb = _make_stream(clock=FakeClock(0.0))
    stream.on_partial("hello")              # types "hello"
    stream.commit("goodbye")                # rewind #1 (bs 5)
    stream.on_partial("goodbye now")        # fresh start after commit: types whole
    stream.commit("farewell")               # rewind #2 (bs 11) — still allowed
    assert be.calls == [
        ("type", "hello"),
        ("bs", 5), ("type", "goodbye "),
        ("type", "goodbye now"),
        ("bs", 11), ("type", "farewell "),
    ]
    # committed ACCUMULATES across commits; the previous commit's trailing space is
    # not doubled by the second join (screen truth: one space between utterances).
    assert stream.committed == "goodbye farewell "


def test_commit_shorter_final_backspaces_only_the_extra():
    stream, be, _fb = _make_stream()
    stream.on_partial("hello world how are")
    stream.commit("hello world")            # final SHORTER: k=11 -> bs 8, no retype
    assert be.calls == [
        ("type", "hello world how are"),
        ("bs", 8),  # rewind ONLY the extra — never the kept prefix; NO lone-space retype
                    # (Rev 3d): the guard suffix is empty, so the separator is carried
                    # lazily into the next payload instead of its own spawn.
    ]
    assert stream.committed == "hello world "


# ---------------------------------------------------------------------------
# Checkpoint advance: next utterance diffs fresh + guards see the new committed
# ---------------------------------------------------------------------------

def test_commit_advances_checkpoint_next_partial_diffs_against_empty_tail():
    stream, be, _fb = _make_stream()
    stream.on_partial("Hello wor")
    stream.commit("Hello world")            # checkpoint -> "Hello world "
    stream.on_partial("The quick")          # NEXT utterance: fresh tail (no prefix diff)
    assert _typed(be) == ["Hello wor", "ld ", "the quick"]  # casing guard saw committed; space glued to the delta
    assert stream.committed == "Hello world "   # partials never advance the checkpoint
    assert stream.tail == "the quick"
    stream.commit("The quick fox")          # the next commit extends the checkpoint
    assert stream.committed == "Hello world the quick fox "


def test_commit_checkpoint_guard_context_is_screen_truth():
    # Screen truth after the BUG-003 fix: a TERMINATOR-ending commit puts '.' into
    # `committed`, so the next utterance's capital is preserved — the checkpoint is
    # the real casing context for every later fragment.
    stream, be, _fb = _make_stream()
    stream.on_partial("he said")
    stream.commit("he said Done.")          # empty committed -> verbatim; period KEPT
    assert stream.committed == "he said Done. "
    stream.on_partial("Then")
    assert _typed(be) == ["he said", " Done. ", "Then"]   # capital preserved


def test_commit_keeps_model_supplied_sentence_period():
    # BUG-003 (PRD h3.2 repro): the utterance END is classified by `committed`
    # (empty here), so the model's sentence period SURVIVES and the next utterance
    # starts capitalized — no run-on lowercase cascade.
    stream, be, _fb = _make_stream()
    stream.on_partial("Done")
    stream.commit("Done.")
    assert [c for c in be.calls if c[0] == "bs"] == []    # zero-rewind extension
    assert _typed(be) == ["Done", ". "]                    # period-only delta + glued space
    assert stream.committed == "Done. "
    stream.on_partial("Next")
    assert _typed(be) == ["Done", ". ", "Next"]            # next capital preserved


# ---------------------------------------------------------------------------
# BUG-003 (P1.M1.T1.S1): commit() guards the WHOLE normalized final exactly once
# against the PRIOR committed text (never committed+tail, never the bare suffix),
# then reconciles the displayed tail to that guarded target at character
# boundaries: zero-rewind pure extension; minimal rewind of only the divergent
# uncommitted text; case-only visible mismatches reconciled (the screen must show
# the guarded target, not a stale case form). No punctuation is ever invented.
# ---------------------------------------------------------------------------


def test_commit_real_mid_paragraph_fragment_is_guarded():
    # REAL mid-paragraph guard (semantics unchanged): prior commit with NO
    # terminator -> first cased char lowercased, ONE spurious trailing '.' stripped.
    stream, be, _fb = _make_stream()
    stream.commit("He said")                # committed "He said " (nonterminal)
    stream.on_partial("Stop")               # on_partial guard lowercases -> "stop"
    stream.commit("Stop.")                  # commit guard agrees: "stop" ('.' stripped)
    assert not [c for c in be.calls if c[0] == "bs"]      # zero rewinds (guards agree)
    assert stream.committed == "He said stop "
    assert _typed(be) == ["He said ", "stop"]


def test_commit_guard_lowercased_prefix_extends_with_zero_rewinds():
    # The documented reconciliation choice: when BOTH guards render the same
    # visible prefix (on_partial lowercased the live tail; commit's whole-final
    # guard agrees), the retained prefix extends with ZERO rewinds.
    stream, be, _fb = _make_stream()
    stream.commit("First one.")             # terminal committed
    stream.on_partial("He said stop")       # terminal context -> verbatim
    stream.commit("He said stop.")          # guard agrees -> delta is the period only
    assert not [c for c in be.calls if c[0] == "bs"]
    assert stream.committed == "First one. He said stop. "


def test_commit_revise_keeps_final_capital_and_period_when_committed_ends_terminal():
    # Committed ends in a terminator; the live tail landed as the decoder emitted
    # it (lowercase); the authoritative final carries the capital + period. The
    # case-only visible prefix mismatch is RECONCILED (rewind the mismatched
    # uncommitted prefix — never committed text) and the guarded whole final is
    # retyped. No suffix re-guarding; the capital + period survive.
    stream, be, _fb = _make_stream()
    stream.commit("First one.")             # committed "First one. " (terminal)
    stream.on_partial("the second")         # terminal context -> verbatim lowercase
    stream.commit("The second one.")        # model capital + period
    assert be.calls == [
        ("type", "First one. "),
        ("type", "the second"),
        ("bs", 10),
        ("type", "The second one. "),
    ]
    assert stream.committed == "First one. The second one. "


def test_commit_case_only_visible_mismatch_is_reconciled_minimally():
    # Same reconciliation, minimal form: tail "then" vs target "Then we left." —
    # rewind ONLY the divergent uncommitted prefix (4), retype the guarded target.
    stream, be, _fb = _make_stream()
    stream.commit("First.")
    stream.on_partial("then")
    stream.commit("Then we left.")
    assert be.calls == [
        ("type", "First. "),
        ("type", "then"),
        ("bs", 4),
        ("type", "Then we left. "),
    ]
    assert stream.committed == "First. Then we left. "


# ---------------------------------------------------------------------------
# append_space=False: never a space keystroke, committed has no trailing space
# ---------------------------------------------------------------------------

def test_commit_append_space_false_types_no_space():
    stream, be, _fb = _make_stream(append_space=False)
    stream.on_partial("hello wor")
    stream.commit("hello world")
    assert _typed(be) == ["hello wor", "ld"]
    assert stream.committed == "hello world"
    # next utterance still guards correctly (context joins with a space internally)
    stream.on_partial("The")
    assert _typed(be) == ["hello wor", "ld", "the"]


def test_commit_append_space_false_revise_path():
    stream, be, _fb = _make_stream(append_space=False)
    stream.on_partial("hello world")
    stream.commit("hello there")            # k=6 -> bs 5, type "there"
    assert be.calls == [("type", "hello world"), ("bs", 5), ("type", "there")]
    assert stream.committed == "hello there"


# ---------------------------------------------------------------------------
# Frozen commit: tail absorbed into committed + the append_space separator
# typed (BUG-003 fix) — no revision keystrokes (no rewind, no retype)
# ---------------------------------------------------------------------------

def test_commit_frozen_absorbs_tail_and_defers_the_separator():
    # Rev 3c: the frozen absorb sends NO keystrokes at all — a lone-space separator
    # spawn is the burst class browsers drop, so the space is carried lazily (flag)
    # and lands glued to the next fragment's payload. Screen-truth accounting
    # (`committed` gains tail + space) is unchanged.
    stream, be, fb = _make_stream()
    stream.on_partial("hello wor")          # typed tail
    stream.freeze("test freeze")
    stream.commit("hello world")
    assert be.calls == [("type", "hello wor")]   # absorb: zero keystrokes, no separator spawn
    assert stream.committed == "hello wor "           # tail + deferred separator (screen truth)
    assert stream.tail == ""
    assert fb.partials[-1] == "hello wor "
    assert stream.frozen is True                      # freeze lifecycle untouched (T6.S3)


def test_commit_frozen_with_empty_tail():
    # append_space=False keeps this the pure empty-absorb semantics (nothing to
    # type at all: no tail to absorb, no separator to send).
    stream, be, fb = _make_stream(append_space=False)
    stream.freeze("test freeze")
    stream.commit("hello world")
    assert be.calls == []
    assert stream.committed == ""
    assert fb.partials[-1] == ""


# ---------------------------------------------------------------------------
# Backend failure inside commit: freeze, never propagate, checkpoint intact
# ---------------------------------------------------------------------------

def test_commit_type_failure_freezes_and_never_raises():
    stream, be, fb = _make_stream()
    stream.on_partial("hello")              # tail = "hello"
    be._fail_type = True                    # the retype (and space) will fail
    stream.commit("goodbye")                # must NOT raise
    assert stream.frozen is True
    assert stream.committed == ""           # checkpoint NOT advanced
    assert be.calls == [("type", "hello"), ("bs", 5)]  # rewind landed, retype did not
    stream.on_partial("next")               # frozen: mirror-only, no backend calls
    assert be.calls == [("type", "hello"), ("bs", 5)]   # no NEW calls after the freeze
    # frozen mirror = SCREEN TRUTH after the landed rewind: the diverging suffix
    # was deleted, the retype never landed, so only the kept prefix remains
    # (tail[:k] — here k=0, an empty screen).
    assert fb.partials[-1] == ""


def test_commit_backspace_failure_freezes_tail_intact():
    stream, be, _fb = _make_stream()
    stream.on_partial("hello")
    be._fail_backspace = True
    stream.commit("goodbye")                # must NOT raise
    assert stream.frozen is True
    assert stream.tail == "hello"           # tail untouched: rewind never landed
    assert be.calls == [("type", "hello")]


def test_commit_exact_confirm_with_failing_backend_cannot_freeze():
    # Rev 3c: an exact-confirm commit has NO delta and NEVER spawns the separator as
    # its own op — there is no keystroke to fail, so the old separator-failure
    # fail-safe promote cannot fire. The checkpoint advances (screen truth) and the
    # separator rides the next payload.
    stream, be, _fb = _make_stream()
    stream.on_partial("hello world")
    be._fail_type = True
    stream.commit("hello world")            # must NOT raise
    assert stream.frozen is False           # nothing was typed -> nothing can fail
    assert stream.committed == "hello world "
    assert be.calls == [("type", "hello world")]   # only the ORIGINAL partial typing


# ---------------------------------------------------------------------------
# Disabled engine: commit is a no-op (Rev 1 rollback hatch)
# ---------------------------------------------------------------------------

def test_commit_disabled_is_a_noop():
    stream, be, fb = _make_stream(streaming=False)
    stream.commit("hello world")
    assert be.calls == []
    assert stream.committed == ""
    assert fb.partials == []


# ---------------------------------------------------------------------------
# reset_session: the ONLY method that clears frozen (session lifecycle)
# ---------------------------------------------------------------------------

def test_reset_session_clears_everything_including_frozen():
    stream, be, fb = _make_stream()
    stream.on_partial("Hello")
    stream.commit("Hello world")
    stream.freeze("test freeze")
    assert stream.committed == "Hello world " and stream.frozen is True
    stream.reset_session()
    assert stream.committed == ""
    assert stream.tail == ""
    assert stream.frozen is False
    stream.on_partial("Next")               # fresh session start: case preserved, types again
    assert _typed(be) == ["Hello", " world ", "Next"]  # separator glued to the commit delta
    assert fb.partials[-1] == "Next"


def test_reset_session_clears_post_cancel_suppression():
    stream, be, _fb = _make_stream()
    stream.on_partial("hello")
    stream.reset_after_cancel()             # suppressed
    stream.on_partial("stale")              # mirror-only while suppressed
    assert be.calls == [("type", "hello")]
    stream.reset_session()
    stream.on_partial("fresh")
    assert _typed(be) == ["hello", " fresh"]  # Rev 3: continuation separator


def test_reset_boundary_still_does_not_clear_frozen():
    # P1.M2.T6.S3 refined the S2 interim contract: reset_boundary lifts a PER-UTTERANCE
    # freeze (see tests/test_streaming_freeze.py) but must NEVER clear a SESSION-class
    # one — reset_session() is the only path that does. (Deliberate call-site update:
    # the explicit session= tag is what preserves the survival property asserted here.)
    stream, be, _fb = _make_stream()
    stream.freeze("test freeze", session=True)
    stream.reset_boundary()
    assert stream.frozen is True and stream.frozen_session is True


# ---------------------------------------------------------------------------
# context_after_last_boundary: the daemon's prompt-slice helper
# ---------------------------------------------------------------------------

def test_context_no_terminator_is_empty():
    assert context_after_last_boundary("hello world") == ""
    assert context_after_last_boundary("") == ""
    assert context_after_last_boundary("no commas, only commas") == ""


def test_context_terminator_mid_text():
    assert context_after_last_boundary("First one. second part tail") == "second part tail"
    assert context_after_last_boundary("First one! second tail") == "second tail"
    assert context_after_last_boundary("First one? second tail") == "second tail"


def test_context_terminator_at_very_end_is_empty():
    assert context_after_last_boundary("Done.") == ""
    assert context_after_last_boundary("Done. ") == ""


def test_context_last_terminator_wins():
    assert context_after_last_boundary("One. Two? three tail") == "three tail"
    assert context_after_last_boundary("One? Two. Three! ") == ""


def test_context_strips_surrounding_whitespace():
    assert context_after_last_boundary("Hi.   spaced tail  ") == "spaced tail"


def test_context_after_committed_with_trailing_space():
    # The real post-commit shape: committed always ends with the appended space.
    assert context_after_last_boundary("First one. second ") == "second"


# ---------------------------------------------------------------------------
# P1.M1.T3.S1 / BUG-003 — frozen commit types the append_space separator
# (the frozen-absorb path previously sent NO keystrokes at all, so after a
# user-keypress freeze + reset_boundary() the next utterance's first word
# glued onto the absorbed tail: '…the quicknew sentence'.)
# ---------------------------------------------------------------------------


def test_frozen_commit_types_separator_prd_sequence():
    # The bug report's exact Steps-to-Reproduce (PRD h3.2), end to end: a normal
    # commit, then a user-keypress freeze (any non-Backspace key) whose fragment
    # commits absorbed, then reset_boundary() lifts the freeze and the next
    # utterance must land SPACE-SEPARATED. The casing guard lowercases 'New'
    # (committed has no terminal punctuation) -> 'new sentence'.
    stream, be, _fb = _make_stream(append_space=True)
    stream.on_partial("Hello world")
    stream.commit("Hello world")
    stream.reset_boundary()
    stream.on_partial("the quick")
    stream.note_user_keypress()          # freeze the pending fragment
    stream.commit("the quick")          # frozen-ABSORB branch — must still type ' '
    assert stream.committed == "Hello world the quick "   # checkpoint gained the space
    stream.reset_boundary()              # the daemon's post-commit lift
    # reset_boundary()'s own frozen-absorb rstrips the checkpoint (the separator is
    # already ON SCREEN; the next commit re-appends it) — the SCREEN is the contract:
    assert stream.frozen is False
    stream.on_partial("New sentence")
    screen = "".join(t for m, t in be.calls if m == "type")
    assert screen == "Hello world the quick new sentence"
    assert stream.committed == "Hello world the quick"


def test_frozen_commit_append_space_false_stays_space_free():
    # append_space=False: the frozen absorb must not invent a separator either.
    stream, be, _fb = _make_stream(append_space=False)
    stream.on_partial("Hello world")
    stream.commit("Hello world")
    stream.reset_boundary()
    stream.on_partial("the quick")
    stream.note_user_keypress()
    stream.commit("the quick")
    stream.reset_boundary()
    stream.on_partial("New sentence")
    assert ("type", " ") not in be.calls


def test_frozen_commit_absorb_is_keystroke_free_even_with_failing_backend():
    # Rev 3c mirror of the old separator-failure fail-safe: the frozen absorb path
    # sends NO keystrokes (no separator spawn), so a dying backend cannot wedge it —
    # the absorb SUCCEEDS, screen truth is kept, and no fail-safe promote fires
    # (nothing typed, nothing failed). The keypress freeze itself survives the
    # boundary; only the freeze CLASS is untouched (per-utterance stays).
    stream, be, _fb = _make_stream()
    stream.on_partial("hello wor")
    stream.note_user_keypress()
    be._fail_type = True                 # nothing types here — the absorb cannot fail
    stream.commit("hello world")         # must NOT raise
    assert stream.frozen is True         # the keypress freeze survives (the boundary lifts it)
    assert stream.frozen_session is False  # absorb path never promotes to session-class
    assert stream.committed == "hello wor "  # tail absorbed + deferred separator
    assert stream.tail == ""
    assert be.calls == [("type", "hello wor")]


# ---------------------------------------------------------------------------
# BUG-003 seeded differentials: the screen after EVERY commit equals the
# INDEPENDENTLY computed PRD expectation — prior committed +
# apply_streaming_guards(committed_before, normalized final) + " " — across
# seeded wobble (grow/shrink/case flips/'.' flips) at revision-debounce 0 and a
# starved (10 s) debounce. Expectations come from the rule, not engine internals.
# ---------------------------------------------------------------------------

_FINALS = [
    "The quick brown fox jumps over the lazy dog.",
    "first fragment without punctuation",
    "He said",
    "Running late again",
    "The weather looks good today.",
    "Note to self: buy milk.",
]


class _ScreenBackend(TypingBackend):
    """Simulated screen buffer: type_text appends, press_backspace truncates."""

    def __init__(self) -> None:
        self.screen = ""

    def type_text(self, text: str) -> None:
        self.screen += text

    def press_backspace(self, n: int) -> None:
        if n:
            self.screen = self.screen[:-n]


def _wobbles_for(final: str) -> list[str]:
    words = final.split()
    pool = [" ".join(words[:n]) for n in range(1, len(words) + 1)]
    pool += [final[:-1], final.lower(), final + ".", final.rstrip(".")]
    return pool


@pytest.mark.parametrize("debounce_s", [0.0, 10.0])
def test_commit_seeded_wobble_differentials(debounce_s):
    """~200 seeded scenarios (100 x 2 debounce params): after EVERY commit the
    simulated screen equals the independently computed expectation (one deferred
    lazy separator allowed) — the punctuation/case contract across wobble."""
    rng = random.Random(1234)
    for _scenario in range(100):
        be = _ScreenBackend()
        stream, _backend, _fb = _make_stream(
            backend=be, revision_debounce_s=debounce_s
        )
        expected = ""
        for _cycle in range(rng.randint(2, 4)):
            final = rng.choice(_FINALS)
            for _w in range(rng.randint(1, 4)):
                stream.on_partial(rng.choice(_wobbles_for(final)))
            stream.commit(final)
            guarded = apply_streaming_guards(expected, " ".join(final.split()))
            expected = " ".join(p for p in (expected.rstrip(), guarded) if p) + " "
            assert be.screen in (expected, expected[:-1]), (
                f"screen {be.screen!r} != expected {expected!r} "
                f"(debounce={debounce_s}, final={final!r})"
            )


def test_commit_failure_freezes_checkpoint_unchanged_seeded():
    """Freeze invariant subset of the differential contract: a backend failure
    inside commit freezes the engine and NEVER advances the checkpoint — the
    committed text before the failed commit survives byte-for-byte."""
    rng = random.Random(99)
    for _case in range(6):
        stream, be, _fb = _make_stream()
        stream.commit(rng.choice(_FINALS))       # lands: committed = final + " "
        before = stream.committed
        stream.on_partial("tail bits")           # live tail typed
        be._fail_type = True
        stream.commit("authoritative correction")  # must NOT raise
        assert stream.frozen is True
        assert stream.committed == before        # checkpoint NOT advanced

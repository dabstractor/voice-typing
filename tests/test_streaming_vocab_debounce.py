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

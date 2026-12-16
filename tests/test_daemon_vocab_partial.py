"""tests/test_daemon_vocab_partial.py — P1.M4.T4.S1: live partials are CORRECTED
before the engine's minimal-edit diff (PRD §4.11 contract 5, right-boundary rule).

Drives the REAL `VoiceTypingDaemon._on_partial` (a duck-typed self — the test
daemons never run the real __init__, hence the getattr guard on `_vocab`) with
the REAL `StreamingOutput` + `RecordingBackend` from test_streaming_core, except
the native-path cases, which only need a stand-in with no engine side effects
(_RecStream).

EXPECTATIONS ARE THE ENGINE'S REAL BEHAVIOUR, not the PRP draft's: the diff uses
`_ci_common_prefix_len` (streaming.py:134 — case-INSENSITIVE), so a corrected
"use hyprland to" against the displayed raw "use Hyperland" shares the prefix
"use Hyp" (7 chars): ONE `bs 6` (= len("erland"), the diverging suffix) +
`type "rland to"`, and the displayed tail keeps Whisper's capital 'H'
("use Hyprland to"). Consequence, stated honestly: the word is corrected in ONE
minimal edit once a right boundary exists, but the engine's ci common prefix
retains the already-displayed leading 'H' — exact stored casing on screen is NOT
delivered by the live-partial path (engine untouched; the casing question is
T4.S2's final/commit). The exact-casing edit IS pinned by the rule whose term
diverges before any shared ci-prefix (term='linux' → bs 9 + "linux to").

Matrix: (1) boundary correction = ONE minimal edit · (2) right-boundary SEQUENCE
(incomplete word never rewritten; the edit lands only when the neighbour is
known) · (3) the next partial is a pure extension (zero backspaces) ·
(1b) exact stored casing when the term diverges prefix-free · (4) immediate stop:
no rewrite of the displayed tail · (5) rules=[] → byte-identical zero-diff ·
(6) native slot/fence get RAW text (the correction sits AFTER the native
returns) · (7) missing _vocab → no AttributeError · (8) block mode types nothing
and mirrors the CORRECTED partial · (9) production debounce: a divergent partial
is mirror-only until the divergence persists (revision_debounce_s), then ONE edit.

No GPU, no host, no threads: the engine is driven synchronously.
"""

from __future__ import annotations

import threading
from types import SimpleNamespace

from voice_typing import daemon as daemon_mod
from voice_typing.vocabulary import Rule

from test_streaming_core import FakeClock, _make_stream

# The rule family the PRP + research note work with.
RULES = [Rule(heard="hyperland", term="hyprland")]


class _RecStream:
    """Stand-in for the native-path cases: records forwarded partials ONLY —
    no engine side effects (the PRP: used where only the forwarded text matters)."""

    def __init__(self):
        self.partials: list[str] = []

    def on_partial(self, t):
        self.partials.append(t)


class _SlotRecorder:
    """Native partial-slot double: records set() payloads + wakes."""

    def __init__(self):
        self.values: list[str] = []
        self.wakes = 0

    def set(self, v):
        self.values.append(v)

    def wake(self):
        self.wakes += 1


def _host(stream, rules=None):
    """Duck-typed daemon self: exactly the attributes `_on_partial` touches.
    rules=None → `_vocab` absent entirely (case 7); otherwise a _VocabSession
    stand-in with `.rules`."""
    d = SimpleNamespace(
        _listening=threading.Event(),
        _native_partial_slot=None,
        _native_fence=None,
        _native_ended_gate=False,
        _stream=stream,
        _session_recovery=SimpleNamespace(note_tail=lambda t: None),
        _native_offer_evt=SimpleNamespace(set=lambda: None),
        _latency=SimpleNamespace(note_partial=lambda t: None),
    )
    d._listening.set()
    if rules is not None:
        d._vocab = SimpleNamespace(rules=rules)
    return d


def _on_partial(d, text):
    return daemon_mod.VoiceTypingDaemon._on_partial(d, text)


# ---------------------------------------------------------------------------
# (1)+(3) boundary correction = ONE minimal edit, then a pure extension
# ---------------------------------------------------------------------------


def test_boundary_correction_is_one_minimal_edit_then_pure_extension():
    stream, be, _fb = _make_stream()  # revision_debounce_s=0.0: the edit lands at once
    d = _host(stream, rules=RULES)
    # Partial 1: the match ends at TEXT END → right_closed=False WAITS → raw.
    _on_partial(d, "use Hyperland")
    assert be.calls == [("type", "use Hyperland")]
    # Partial 2: the space neighbour closes the boundary → corrected → ONE edit.
    # ci common prefix of "use hyprland to" vs displayed "use Hyperland" = "use Hyp"
    # (7 chars — the engine is case-insensitive), so: bs 6 (= len("erland")) +
    # type "rland to". The displayed tail keeps the already-typed capital 'H'.
    _on_partial(d, "use Hyperland to")
    assert be.calls == [("type", "use Hyperland"), ("bs", 6), ("type", "rland to")]
    assert stream.tail == "use Hyprland to"
    # (3) The NEXT partial starts with the displayed tail → pure extension,
    # ZERO additional backspaces (the correction transitioned exactly once).
    _on_partial(d, "use hyprland to edit")
    assert be.calls == [
        ("type", "use Hyperland"),
        ("bs", 6),
        ("type", "rland to"),
        ("type", " edit"),
    ]
    assert stream.tail == "use Hyprland to edit"


def test_exact_casing_lands_when_term_diverges_prefix_free():
    """Honest-casing pin (Success Definition (b), restated): with the term
    diverging BEFORE any shared ci-prefix (heard='hyperland' → term='linux'),
    the user's EXACT stored casing lands on screen: bs 9 (= len('Hyperland'))
    + type 'linux to'. The hyprland case above cannot assert this byte-exactly —
    the ci common prefix retains the displayed 'H' (engine untouched; final
    casing is T4.S2's commit path)."""
    rules = [Rule(heard="hyperland", term="linux")]
    stream, be, _fb = _make_stream()
    d = _host(stream, rules=rules)
    _on_partial(d, "use Hyperland")
    _on_partial(d, "use Hyperland to")
    assert be.calls == [("type", "use Hyperland"), ("bs", 9), ("type", "linux to")]
    assert stream.tail == "use linux to"  # exact stored casing on screen


# ---------------------------------------------------------------------------
# (2) the right-boundary SEQUENCE — an incomplete word is NEVER rewritten
# ---------------------------------------------------------------------------


def test_right_boundary_sequence_edits_only_once_neighbour_known():
    stream, be, _fb = _make_stream()
    d = _host(stream, rules=RULES)
    # "use Hyperlan": incomplete heard form at text end — correct() returns it
    # verbatim; the engine just extends by "d" on the next partial.
    _on_partial(d, "use Hyperlan")
    assert be.calls == [("type", "use Hyperlan")]
    # "use Hyperland": FULL match at text end, no right neighbour → STILL raw,
    # no bs — the boundary rule holds (right_closed=False).
    _on_partial(d, "use Hyperland")
    assert be.calls == [("type", "use Hyperlan"), ("type", "d")]
    assert stream.tail == "use Hyperland"
    # "use Hyperland to": the boundary is known → corrected; the bs + retype
    # appears HERE and only here (the ONE minimal edit).
    _on_partial(d, "use Hyperland to")
    assert be.calls == [
        ("type", "use Hyperlan"),
        ("type", "d"),
        ("bs", 6),
        ("type", "rland to"),
    ]
    assert stream.tail == "use Hyprland to"


# ---------------------------------------------------------------------------
# (4) immediate stop: a correction-bearing partial after disarm rewrites NOTHING
# ---------------------------------------------------------------------------


def test_immediate_stop_never_rewrites_the_displayed_tail():
    stream, be, _fb = _make_stream()
    d = _host(stream, rules=RULES)
    _on_partial(d, "use Hyperland")
    assert be.calls == [("type", "use Hyperland")]
    assert stream.tail == "use Hyperland"
    # Disarm (the stop path: the BUG-004 gate returns FIRST — `correct` is pure
    # and is never called from stop/drain/cancel; the inspection grep in the
    # PRP's Validation Loop pins that the only call site is _on_partial).
    d._listening.clear()
    _on_partial(d, "use Hyperland to")  # correction-bearing, but gated
    assert be.calls == [("type", "use Hyperland")]  # unchanged — no rewrite
    assert stream.tail == "use Hyperland"  # the tail left by immediate stop stands


# ---------------------------------------------------------------------------
# (5) zero-diff regression: no rules → byte-identical behaviour
# ---------------------------------------------------------------------------


def test_no_rules_is_byte_identical_to_the_baseline():
    partials = ["use Hyperland", "use Hyperland to", "use hyprland to edit"]
    base_stream, base_be, _ = _make_stream()
    for t in partials:  # the rules-free baseline: raw partials, straight to the engine
        base_stream.on_partial(t)
    stream, be, _fb = _make_stream()
    d = _host(stream, rules=[])  # _VocabSession.rules defaults to []
    for t in partials:
        _on_partial(d, t)
    assert be.calls == base_be.calls  # correct([]) returns the text unchanged


# ---------------------------------------------------------------------------
# (6) native sessions get RAW text — the correction sits AFTER the native returns
# ---------------------------------------------------------------------------


def test_native_slot_receives_raw_text_not_corrected():
    stream = _RecStream()
    d = _host(stream, rules=RULES)
    slot = _SlotRecorder()
    d._native_partial_slot = slot
    d._native_offer_evt = SimpleNamespace(set=slot.wake)
    # A correction-BEARING partial: if the correct() line ever moved BEFORE the
    # native return, the slot would carry "use hyprland to" — it must carry RAW.
    _on_partial(d, "use Hyperland to")
    assert stream.partials == []  # the generic engine never ran
    assert slot.values == [daemon_mod._partial_wire_text("use Hyperland to")]
    assert slot.values == ["use Hyperland to"]  # wire text is verbatim for clean input
    assert slot.wakes == 1


def test_native_fence_receives_nothing():
    stream = _RecStream()
    d = _host(stream, rules=RULES)
    d._native_fence = object()  # fence-cleared→disarm window: lifecycle-only
    _on_partial(d, "use Hyperland to")
    assert stream.partials == []


# ---------------------------------------------------------------------------
# (7) the getattr guard: duck-typed daemons without _vocab never raise
# ---------------------------------------------------------------------------


def test_missing_vocab_attribute_is_tolerated():
    stream, be, _fb = _make_stream()
    d = _host(stream)  # no _vocab at all
    assert not hasattr(d, "_vocab")
    _on_partial(d, "use Hyperland to")  # no AttributeError — rules == []
    assert be.calls == [("type", "use Hyperland to")]


def test_deleted_vocab_attribute_is_tolerated():
    stream, be, _fb = _make_stream()
    d = _host(stream, rules=RULES)
    del d._vocab  # PRP case 7: del d._vocab → no AttributeError
    _on_partial(d, "use Hyperland to")
    assert be.calls == [("type", "use Hyperland to")]


# ---------------------------------------------------------------------------
# (8) block mode: the engine types NOTHING; the mirror shows the CORRECTED partial
# ---------------------------------------------------------------------------


def test_block_mode_types_nothing_and_mirrors_corrected_text():
    stream, be, fb = _make_stream(
        streaming=False
    )  # the engine's streaming-disabled path
    d = _host(stream, rules=RULES)
    _on_partial(d, "use Hyperland to")
    assert be.calls == []  # zero type/bs — unchanged by this task
    # state.json reflects what the user WOULD see: the corrected text (the
    # correction runs before the diff, and the mirror shows what the engine got).
    assert fb.partials == ["use hyprland to"]


# ---------------------------------------------------------------------------
# (9) production debounce: a divergent partial is mirror-only until it persists
# ---------------------------------------------------------------------------


def test_production_debounce_holds_the_edit_until_the_divergence_persists():
    # Production keeps _REVISION_DEBOUNCE_S = 2.0 (streaming.py:96; the daemon's
    # engine is built with it) — NOT "edit on the next partial". FakeClock
    # samples once per divergent partial: 0.0 opens the window, 3.0 persists it.
    stream, be, _fb = _make_stream(clock=FakeClock(0.0, 3.0), revision_debounce_s=2.0)
    d = _host(stream, rules=RULES)
    _on_partial(d, "use Hyperland")  # fresh start: typed now, NO clock sample
    assert be.calls == [("type", "use Hyperland")]
    # Divergent corrected partial: window OPENS (first sample 0.0) → mirror-only,
    # zero keystrokes — the tail stays on screen.
    _on_partial(d, "use Hyperland to")
    assert be.calls == [("type", "use Hyperland")]  # no bs yet
    assert stream.tail == "use Hyperland"
    # Resend: the divergence has persisted (3.0 - 0.0 >= 2.0) → ONE minimal-diff
    # rewind + retype with the LATEST partial.
    _on_partial(d, "use Hyperland to")
    assert be.calls == [("type", "use Hyperland"), ("bs", 6), ("type", "rland to")]
    assert stream.tail == "use Hyprland to"
    # The edit transitioned once: the next partial is a pure extension.
    _on_partial(d, "use hyprland to edit")
    assert be.calls == [
        ("type", "use Hyperland"),
        ("bs", 6),
        ("type", "rland to"),
        ("type", " edit"),
    ]

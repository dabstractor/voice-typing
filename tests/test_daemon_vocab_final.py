"""P1.M4.T4.S2 — the user's vocabulary lands on EVERY finalized utterance, once.

PRD §4.11 contract 5: the SAME corrected final feeds streaming typing, block typing,
native editor offers, their recovery stores and feedback; rejected/cancelled finals
are untouched; a continuation casing guard never undoes a preferred term's casing.

Hermetic: no daemon process, no torch/ctranslate2/RealtimeSTT import, no live socket
(the harness test uses the hermetic NativeEditorHarness), no CUDA. Daemon seams come
from the sibling fakes (repo convention): test_daemon._make_cancel_daemon and
test_streaming_core._make_stream; the native-route shape mirrors test_native_final_route.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from voice_typing.config import FilterConfig, VoiceTypingConfig
from voice_typing.daemon import _VocabSession
from voice_typing.vocabulary import Rule

from test_daemon import _DaemonFakeFeedback, _make_cancel_daemon
from test_native_final_route import _wire_native, ev, native_listening
from test_streaming_core import _make_stream
from native_editor_harness import NativeEditorHarness

_HYPERLAND = Rule(heard="hyperland", term="hyprland")


class _RetainSpy:
    """Wraps the real NativeRecovery; records retain_final TEXTS (delegates everything else)."""

    def __init__(self, real) -> None:
        self._real = real
        self.retained: list[str] = []

    def retain_final(self, session_id, seq, text) -> bool:
        self.retained.append(text)
        return self._real.retain_final(session_id, seq, text)

    def __getattr__(self, name):
        return getattr(self._real, name)


def _vocab(rules):
    """A REAL _VocabSession carrying the test's rules (S1's install shape: the daemon
    reads .rules at the acceptance seam; status_snapshot reads the counters)."""
    sess = _VocabSession()
    sess.rules = list(rules)
    return sess


def _armed(rules) -> tuple:
    """An ARMED generic daemon (test_daemon fakes) with the given vocab rules installed."""
    d, fb = _make_cancel_daemon()
    d._vocab = _vocab(rules)
    return d, fb


def _engine_final(rules) -> tuple:
    """Generic daemon wired to a REAL engine (streaming path)."""
    d, fb = _armed(rules)
    stream, backend, _ = _make_stream()
    d._stream = stream
    d._cfg.output.streaming = True
    assert d._streaming_now()
    return d, fb, stream, backend


# === (b) the corrected final reaches every generic consumer =========================


def test_stream_final_is_corrected_and_typed():
    # (1) STREAM path: rule heard="hyperland" -> term="hyprland" lands typed, verbatim
    # term casing, zero backspaces.
    d, fb, stream, backend = _engine_final([_HYPERLAND])
    d.on_final("Hyperland rocks")
    pieces = [s for m, s in backend.calls if m == "type"]
    assert "".join(pieces).rstrip() == "hyprland rocks", backend.calls
    assert not any(m == "bs" for m, _ in backend.calls), backend.calls
    # (D-vector) a final ENDING in the heard form is corrected too — utterance end
    # is a right boundary (right_closed=True; S1's partial value is False).
    d2, fb2 = _armed([_HYPERLAND])
    d2._cfg.output.streaming = False
    d2.on_final("we use hyperland")
    assert d2._backend.typed[0].rstrip() == "we use hyprland", d2._backend.typed


def test_block_final_is_corrected_and_typed():
    # (2) BLOCK path (Rev 1 type_text): the same corrected final, one payload.
    d, fb = _armed([_HYPERLAND])
    d._cfg.output.streaming = False
    d.on_final("Hyperland rocks")
    assert len(d._backend.typed) == 1, d._backend.typed
    assert d._backend.typed[0].rstrip() == "hyprland rocks", d._backend.typed
    assert d._rev1_committed.startswith("hyprland rocks"), d._rev1_committed


def test_feedback_and_recovery_carry_the_identical_corrected_final():
    # (3) feedback.record_final AND SessionRecovery.note_final see the SAME corrected
    # text as the typing (one correction, every consumer).
    d, fb = _armed([_HYPERLAND])
    d._cfg.output.streaming = False
    noted: list[str] = []
    d._session_recovery = SimpleNamespace(
        note_final=noted.append, note_rejected=lambda key=None: None
    )
    d.on_final("Hyperland rocks")
    assert fb.finals == ["hyprland rocks"], fb.finals
    assert noted == ["hyprland rocks"], noted


# === (b) the native route: offer + native recovery share the corrected final =======


def test_native_offer_and_retain_carry_the_corrected_final():
    # (4) NATIVE: retain-before-offer means ONE correction reaches the offer text AND
    # NativeRecovery; the generic seams stay silent (tripwires raise on touch).
    d, fb, rec, be, stream, recovery = _wire_native()
    d._feedback = _DaemonFakeFeedback()
    spy = _RetainSpy(d._native_recovery)
    d._native_recovery = spy
    host = native_listening(d)
    d._vocab = _vocab([_HYPERLAND])
    host.relay_event = ev()  # the ACCEPTED relay event matching the latched fence

    d.on_final("Hyperland rocks")

    assert d._native_queue is not None
    assert d._native_queue.pending_count == 1
    attempt = d._native_queue.begin_offer()
    assert attempt is not None and attempt.text == "hyprland rocks"
    assert spy.retained == ["hyprland rocks"], spy.retained
    assert be.typed == [], "nothing may be typed from a native session"
    assert d._feedback.finals == [], "native bypasses feedback.record_final by design"


def test_harness_journey_corrected_final_is_what_recovery_returns():
    # (5) one FULL harness journey: the offered final frame AND the recovery reply
    # both carry the corrected text — never the raw heard form.
    with NativeEditorHarness() as h:
        sid = str(uuid.uuid4())
        c = h.start_session(sid)
        h.d._vocab = _vocab([_HYPERLAND])
        h.begin_utterance(7)
        h.deliver_final(7, "Hyperland rocks")
        h.pump_tick()
        frame = c.expect()
        assert frame["event"] == "final"
        assert frame["text"] == "hyprland rocks", frame
        h.lost(sid)
        assert h.wait_for_native_state("draining")
        h.finish_utterance()
        assert h.wait_for_native_state("ended", timeout=5)
        c.close()
        reply = h.recover(sid)
        assert reply.get("ok") is True
        assert "hyprland rocks" in reply.get("text", ""), reply
        assert "Hyperland rocks" not in reply.get("text", ""), reply


# === (c) no applicable rule => zero-diff verbatim ==================================


def test_final_without_applicable_rule_is_verbatim():
    # (6) empty rules; a SUBSTRING of a heard form; and an absent heard form — each
    # lands exactly as heard (correct() returns the SAME string on no match).
    d, fb = _armed([])
    d._cfg.output.streaming = False
    d.on_final("Hyperland rocks")
    assert d._backend.typed[0].rstrip() == "Hyperland rocks"

    d, fb = _armed(
        [_HYPERLAND]
    )  # "Hyperlander" contains the heard form but no boundary
    d._cfg.output.streaming = False
    d.on_final("Hyperlander rocks")
    assert d._backend.typed[0].rstrip() == "Hyperlander rocks"

    d, fb = _armed([Rule(heard="kubernetes", term="k8s")])
    d._cfg.output.streaming = False
    d.on_final("Hyperland rocks")
    assert d._backend.typed[0].rstrip() == "Hyperland rocks"


# === (d) the continuation casing guard never undoes preferred casing ===============


def test_mid_sentence_continuation_keeps_term_casing():
    # (7) committed "then he said" (no match), then heard "hyper land rocks" ->
    # corrected "Hyperland rocks" must NOT be lowercased by the engine guard.
    d, fb, stream, backend = _engine_final([Rule(heard="hyper land", term="Hyperland")])
    d.on_final("then he said")
    d.on_final("hyper land rocks")
    assert stream.preferred_terms == ("Hyperland",), stream.preferred_terms
    pieces = [s for m, s in backend.calls if m == "type"]
    assert pieces[-1].rstrip() == "Hyperland rocks", backend.calls
    assert not any(p.rstrip() == "hyperland rocks" for p in pieces), backend.calls


def test_casing_control_at_session_start():
    # (8) fresh session (empty committed): the same correction lands too — rule (a)
    # never fired there, so the casing is preserved with or without the exemption.
    d, fb, stream, backend = _engine_final([Rule(heard="hyper land", term="Hyperland")])
    d.on_final("hyper land rocks")
    pieces = [s for m, s in backend.calls if m == "type"]
    assert "".join(pieces).rstrip() == "Hyperland rocks", backend.calls


# === (e) rejected and cancelled finals are untouched by the correction =============


def test_rejected_finals_are_never_corrected():
    # (9) generic: a blocklist final is decided on what was HEAR — clean() rejects it
    # BEFORE the vocabulary helper; nothing typed, nothing recorded, note_rejected only.
    d, fb = _armed([_HYPERLAND])
    d._cfg.output.streaming = False
    calls = {"rejected": 0, "final": []}
    d._session_recovery = SimpleNamespace(
        note_rejected=lambda key=None: calls.__setitem__(
            "rejected", calls["rejected"] + 1
        ),
        note_final=calls["final"].append,
    )
    d._cfg.filter.blocklist = ["you"]
    d.on_final("you")
    assert d._backend.typed == [], d._backend.typed
    assert fb.finals == [], fb.finals
    assert calls["rejected"] == 1 and calls["final"] == [], calls

    # native: the same reject decision on the native route — "filtered", no retain.
    cfg = VoiceTypingConfig(filter=FilterConfig(blocklist=["you"]))
    d, fb, rec, be, stream, recovery = _wire_native(cfg)
    spy = _RetainSpy(d._native_recovery)
    d._native_recovery = spy
    host = native_listening(d)
    d._vocab = _vocab([_HYPERLAND])
    host.relay_event = ev()
    d.on_final("you")
    assert d._native_rejects == {"filtered": 1}, d._native_rejects
    assert d._native_queue.pending_count == 0
    assert spy.retained == [], spy.retained


def test_cancelled_final_is_dropped_not_corrected():
    # (10) a final racing a cancel is dropped by the suppression window: the only
    # keystrokes are the cancel rewind; nothing corrected, nothing recorded.
    d, fb, stream, backend = _engine_final([_HYPERLAND])
    stream.on_partial("pending text")
    resp = d.cancel()
    assert resp["ok"] is True
    d.on_final("Hyperland rocks")
    assert fb.finals == [], fb.finals
    engine_typed = [s for m, s in backend.calls if m == "type"]
    assert not any("hyprland" in s.lower() for s in engine_typed), backend.calls
    assert all(isinstance(t, tuple) and t[0] == "bs" for t in d._backend.typed), (
        d._backend.typed
    )


def test_min_chars_reject_is_not_rescued_by_vocabulary():
    # (11) below min_chars the final is rejected on the HEARD text — a longer
    # preferred term never rescues it (the reject boundary is decided before
    # the vocabulary helper runs).
    d, fb = _armed([_HYPERLAND])
    d._cfg.output.streaming = False
    d._cfg.filter.min_chars = 10
    rejected = []
    d._session_recovery = SimpleNamespace(
        note_rejected=lambda key=None: rejected.append(True),
        note_final=lambda text, key=None: None,
    )
    d.on_final("hi")
    assert d._backend.typed == [], d._backend.typed
    assert fb.finals == [], fb.finals
    assert rejected == [True], rejected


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

"""P1.M4.T3.S3 (BUG-008, stream half) — the sanitizer at the streaming type_text
choke point: NO control bytes reach any backend from the streaming path.

Hermetic (NO CUDA, NO mic, NO real keystrokes): StreamingOutput over
test_streaming_core.RecordingBackend. Pins the two-layer design (research §2):

  - INGEST strip (the load-bearing half): on_partial/commit strip FIRST, so the
    diff base, the guards, _tail/keep_n, the backspace arithmetic AND the
    feedback mirror ALL live in the SAME stripped space — a control-carrying
    extend stays an extend (zero rewind; wrapper-only stripping would desync
    _tail from the screen and over-delete user text on the next rewind);
  - CHOKE-POINT strip (the guarantee): _safe_type strips before type_text — a
    no-op in normal flow, the backstop if any future caller bypasses ingest.

Single source: textproc.strip_unsafe_controls / has_unsafe_controls (S1) —
this file never re-implements the unsafe set. text_streaming.py (real model)
is NEVER referenced.
"""
from __future__ import annotations

import voice_typing.textproc as textproc

from test_streaming_core import _make_stream, _typed

# === choke point: _safe_type enforcement =========================================


def test_choke_point_strips_esc():
    stream, be, _fb = _make_stream()
    assert stream._safe_type("ab\x1b[31m") is True
    # ESC deleted, clean text identical (S1's DELETE-not-replace contract)
    assert _typed(be) == ["ab[31m"]


def test_choke_point_strips_zero_width_and_bidi():
    stream, be, _fb = _make_stream()
    assert stream._safe_type("hi\u200bthere\u202e") is True
    assert _typed(be) == ["hithere"]


def test_choke_point_clean_text_identical():
    # Byte-identical regression: clean text passes through untouched.
    stream, be, _fb = _make_stream()
    assert stream._safe_type("hello world") is True
    assert _typed(be) == ["hello world"]


# === ingest: bookkeeping, diff space, feedback ====================================


def test_partial_ingest_matches_bookkeeping():
    # _tail (what every caller records) must be in the SAME stripped space as
    # what is typed — otherwise the next rewind over-deletes (Critical #1).
    stream, be, fb = _make_stream()
    stream.on_partial("ab\x1b[31m")
    assert stream.tail == "ab[31m"
    assert _typed(be) == ["ab[31m"]
    assert not textproc.has_unsafe_controls(fb.partials[-1])  # mirror carries the clean text


def test_diff_space_zero_rewind():
    # THE proof that ingest (not wrapper-only) is required: with the strip at
    # ingest, the second partial is a pure EXTEND in stripped space — ZERO
    # press_backspace and the delta is exactly " more". (A desynced _tail would
    # treat the control byte as a phantom divergence and rewind+retype.)
    stream, be, _fb = _make_stream()
    stream.on_partial("ab\x1b[31m")
    stream.on_partial("ab\x1b[31m more")
    assert not [c for c in be.calls if c[0] == "bs"]      # ZERO backspaces
    assert _typed(be) == ["ab[31m", " more"]              # delta exactly " more"
    assert stream.tail == "ab[31m more"


def test_zero_width_partial_stripped():
    stream, be, _fb = _make_stream()
    stream.on_partial("hi\u200bthere")
    assert _typed(be) == ["hithere"]
    assert stream.tail == "hithere"


# === commit path ==================================================================


def test_commit_path_sanitized():
    # Partial "ab\x1b" types "ab"; the final "ab\x1b cd" strips to "ab cd",
    # confirms the tail and EXTENDS with the glued space — no typed string
    # carries a control byte, and the rewind count stays consistent with the
    # stripped-space tail (this extend-path commit rewinds NOTHING).
    stream, be, _fb = _make_stream()
    stream.on_partial("ab\x1b")
    stream.commit("ab\x1b cd")
    typed = _typed(be)
    assert all(not textproc.has_unsafe_controls(s) for s in typed)
    assert not [c for c in be.calls if c[0] == "bs"]      # extend path: zero rewinds
    screen = "".join(typed)
    assert screen.endswith("ab cd ")                      # "ab" + " cd" + glued space
    assert stream.tail == ""                              # commit cleared the tail
    assert not textproc.has_unsafe_controls(stream.committed)


# === invariant sweep + degenerate inputs ==========================================


def test_invariant_sweep():
    # 4-step scripted run (clean, esc, zwsp, extend): at EVERY step no typed
    # string and no tail snapshot contains any _UNSAFE_CONTROLS member.
    stream, be, _fb = _make_stream()
    steps = [
        "hello there",
        "hello there\x1bworld",
        "hello there\x1bworld\u200b!",
        "hello there\x1bworld! again",
    ]
    for i, raw in enumerate(steps):
        stream.on_partial(raw)
        assert all(not textproc.has_unsafe_controls(s) for s in _typed(be)), f"step {i}"
        assert not textproc.has_unsafe_controls(stream.tail), f"step {i}"
    assert stream.tail == "hello thereworld! again"


def test_all_control_partial_types_nothing():
    # Gotcha #7: an all-control partial strips to "" — record the observed
    # behaviour: no exception, nothing typed, tail stays "".
    stream, be, fb = _make_stream()
    stream.on_partial("\x1b\x00")          # must not raise
    assert _typed(be) == []                # nothing typed
    assert stream.tail == ""
    assert not textproc.has_unsafe_controls(fb.partials[-1])


def test_clean_run_unchanged():
    # Regression pin: a CLEAN run's typed list is byte-identical to the
    # pre-S3 behaviour (mirrors test_streaming_core's multi-word growth test).
    stream, be, _fb = _make_stream()
    stream.on_partial("the quick")
    stream.on_partial("the quick brown fox")
    stream.on_partial("the quick brown fox jumps")
    assert _typed(be) == ["the quick", " brown fox", " jumps"]
    assert stream.tail == "the quick brown fox jumps"

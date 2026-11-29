"""Acceptance suite for the native_editor_harness fixture itself (BUGFIX-002/P1.M3.T1.S1).

This is the fixture's OWN gate: a lifecycle + teardown smoke proving the harness
qualifies the PRODUCTION stack (real VoiceTypingDaemon owner pump + real
ControlServer on the CANONICAL private XDG socket) with bounded orchestration and
guaranteed cleanup. It is NOT a test-writing exercise — the teardown/failure path is
part of the deliverable.

Covered (hermetic_ci.md §'Proposed boundaries and acceptance'):
  1. canonical socket + env isolation + NO global subprocess patch (an intentional
     trivial child works inside the context);
  2. lifecycle: start → listening → final → applied ACK → stop → ended(stopped), zero
     generic backend calls, quiet desktop tripwire;
  3. the genuine over-budget seeded start (real offline tokenizer on a warmed stub,
     tokens ≤ 223 — the BUG-001 path; NO model import) + a short-seed control;
  4. the loss-drain seam (P1.M1.T2.S2): in-flight → lost → pump-aware drain → the
     recovery-only final → ended(target_lost, recoverable) → editor-recover over a NEW
     connection returns the drained text;
  5. the fake native clock DRIVES deadlines (advance → ack deadline → ended{timeout});
  6. bounded waits (an unsatisfiable predicate returns False in time);
  7. privacy (the bounded log ring never carries dictated text);
  8. teardown/failure cleanup (an exception mid-session leaves no socket, no
     owner-pump* threads, no children, no runtime dir; close() idempotent).

Hermetic: no foreground daemon (the run() loop is never started — the honest boundary
is documented in the harness), no CUDA/model load, no live socket, no mic. The only
subprocess is the intentional `Popen(["true"])` proof. Run:
    cd /home/dustin/projects/voice-typing
    timeout 300 .venv/bin/python -m pytest tests/test_native_editor_harness.py -q
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import threading
import time
import uuid

import pytest

from native_editor_harness import (
    HarnessTeardownError,
    NativeEditorHarness,
    _find_tokenizer,
)

DRAIN_TEXT = "the lost words surface in recovery"
SECRET_PHRASE = "secret dictated phrase never logged"
SEED_OVER_BUDGET = " ".join(f"word{i}" for i in range(400))  # ~400 words → way over 223 tokens
_SHORT_SEED = "the quarterly launch metrics"

_TOKENIZER_PRESENT = _find_tokenizer() is not None
_HEAVY = ("torch", "ctranslate2", "RealtimeSTT")


# ---------------------------------------------------------------------------
# 1. canonical socket + env isolation + no global subprocess patch
# ---------------------------------------------------------------------------

def test_canonical_socket_env_isolation_and_no_global_popen_patch():
    before = {k: os.environ.get(k) for k in ("XDG_RUNTIME_DIR", "HOME")}
    h = NativeEditorHarness()
    with h:
        assert h.socket_path == os.path.join(h.runtime_dir, "voice-typing", "control.sock")
        assert os.path.exists(h.socket_path), "the production server is live on the canonical path"
        assert len(h.socket_path.encode("utf-8")) < 108, "sun_path bound"
        assert stat.S_IMODE(os.stat(h.runtime_dir).st_mode) == 0o700
        assert os.environ["XDG_RUNTIME_DIR"] == h.runtime_dir
        assert os.environ["HOME"] == os.path.join(h.runtime_dir, "home")
        for var in ("WAYLAND_DISPLAY", "DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE"):
            assert var not in os.environ, f"{var} must be stripped for the daemon's view"

        from voice_typing import daemon as vtd  # the production resolver agrees

        assert vtd._default_control_socket_path() == h.socket_path

        # CRITICAL: the harness does NOT patch subprocess globally — an intentional
        # trivial child launches fine inside the context (S2/S3 need this for editors).
        p = h.register_child(subprocess.Popen(["true"]))
        assert p.wait(timeout=5) == 0
        assert len(h.children) == 1
    # after exit: env restored, scratch gone, children reaped
    assert os.environ.get("XDG_RUNTIME_DIR") == before["XDG_RUNTIME_DIR"]
    assert os.environ.get("HOME") == before["HOME"]
    assert not os.path.exists(h.runtime_dir)
    assert h.children == []


# ---------------------------------------------------------------------------
# 2. lifecycle: start → listening → final → ACK → stop → ended(stopped)
# ---------------------------------------------------------------------------

def test_lifecycle_start_final_ack_stop():
    with NativeEditorHarness() as h:
        sid = str(uuid.uuid4())
        c = h.start_session(sid)
        assert h.owner_stage() == "listening"
        assert h.last_listening["context_seeded"] is False, "empty context → known-clear"

        h.begin_utterance(7)
        h.deliver_final(7, "hello world")  # the production reader seam
        frame = c.expect()
        assert frame == {"event": "final", "id": sid, "seq": 1, "text": "hello world"}
        c.send({"cmd": "applied", "id": sid, "seq": 1})  # the verified-edit ACK
        h.finish_utterance()  # the run-loop tail (text() returned)

        h.stop(sid)
        assert c.expect()["event"] == "finishing"
        ended = c.expect()
        assert ended == {"event": "ended", "id": sid, "reason": "stopped", "recoverable": False}
        assert h.wait_for_native_state("ended")

        # scoped tripwires: zero generic typing; the notify surface is the fake recorder
        # (the arm's cue toast — never a real desktop spawn)
        assert h.backend.calls == []
        assert h.fb.toasts == ["Loading…"]
        end = h.d.native_last_end()
        assert end is not None and end.reason == "stopped"
        c.close()


# ---------------------------------------------------------------------------
# 3. seeded starts — the REAL tokenizer, no model load (BUG-001 over-budget path)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not _TOKENIZER_PRESENT, reason="cached tokenizer.json absent")
def test_seeded_start_over_budget_applies_via_real_tokenizer():
    with NativeEditorHarness() as h:
        sid = str(uuid.uuid4())
        c = h.start_session(sid, context=SEED_OVER_BUDGET)
        assert h.last_listening["context_seeded"] is True, "over-budget seed APPLIES (fit, not clip)"
        host = h.d._host
        assert host.tokenizer_available
        assert host.primed_seeds == [True], "booleans only — the host never carries the text"
        assert isinstance(host.last_prime_tokens, int) and 0 < host.last_prime_tokens <= 223, (
            f"the real tokenizer fit the seed into the 448//2-1 budget, got {host.last_prime_tokens}"
        )
        # NO model import anywhere on this path — the stub genuinely exercises the fit
        for heavy in _HEAVY:
            assert heavy not in sys.modules, f"{heavy} must never load for a seeded start"
        h.stop(sid)
        c.expect()  # finishing
        assert c.expect()["event"] == "ended"
        c.close()


@pytest.mark.skipif(not _TOKENIZER_PRESENT, reason="cached tokenizer.json absent")
def test_seeded_short_control():
    with NativeEditorHarness() as h:
        sid = str(uuid.uuid4())
        c = h.start_session(sid, context=_SHORT_SEED)
        assert h.last_listening["context_seeded"] is True
        assert h.d._host.last_prime_tokens is not None
        h.stop(sid)
        c.expect()
        assert c.expect()["event"] == "ended"
        c.close()


# ---------------------------------------------------------------------------
# 4. the loss-drain seam (P1.M1.T2.S2) + editor-recover over a NEW connection
# ---------------------------------------------------------------------------

def test_loss_with_inflight_drains_to_recovery():
    with NativeEditorHarness() as h:
        sid = str(uuid.uuid4())
        c = h.start_session(sid)
        h.begin_utterance(7)
        h.lost(sid)
        # wait through the pump's wind-down BEFORE releasing the loss final (hermetic_ci)
        assert h.wait_for_native_state("draining"), "the REAL pump moved the stage"
        h.deliver_final(7, DRAIN_TEXT)  # drains INTO RECOVERY only (the queue is revoked)
        h.finish_utterance()
        assert c.expect()["event"] == "finishing", "the loss wind-down is announced first"
        ended = c.expect()
        assert ended["event"] == "ended"
        assert ended["reason"] == "target_lost"
        assert ended["recoverable"] is True, "the loss final is retained for recovery"
        c.close()

        rec = h.recover(sid)  # a NEW real control client
        assert rec.get("ok") is True
        assert DRAIN_TEXT in rec.get("text", ""), "recover(sid) returns the drained text"
        assert h.backend.calls == [], "recovery never reaches the generic backend"


def test_recover_unknown_not_found():
    with NativeEditorHarness() as h:
        rec = h.recover(str(uuid.uuid4()))
        assert rec.get("ok") is False
        assert rec.get("error") == "not_found"


# ---------------------------------------------------------------------------
# 5. the fake native clock DRIVES the deadlines
# ---------------------------------------------------------------------------

def test_fake_clock_drives_ack_deadline():
    """The fake native clock DRIVES the deadlines: past the 5 s ACK deadline the queue
    revokes and the session ends `timeout` — with NO second offer. The wire on this
    fault path may close without `finishing`/`ended` (hermetic_ci: never expect an
    `ended` frame on EOF) — the daemon-authoritative state is the assertion."""
    with NativeEditorHarness() as h:
        sid = str(uuid.uuid4())
        c = h.start_session(sid)
        h.begin_utterance(7)
        h.deliver_final(7, "never acked")
        frame = c.expect()
        assert frame["event"] == "final" and frame["seq"] == 1
        h.advance(6)  # ACK_DEADLINE_S = 5 — the deadline is now due on the fake clock
        h.finish_utterance()  # release the text() tail: complete the loss-drain deterministically
        assert h.wait_for_native_state("ended", timeout=5), "the driven deadline ended the session"
        end = h.d.native_last_end()
        assert end is not None and end.reason == "timeout"
        assert [f.get("event") for f in c.frames].count("final") == 1, "no further offers"
        c.close()


# ---------------------------------------------------------------------------
# 6. bounded waits
# ---------------------------------------------------------------------------

def test_bounded_wait_returns_false_in_time():
    with NativeEditorHarness() as h:
        t0 = time.monotonic()
        assert h.wait_for_native_state(lambda stage: False, timeout=0.3) is False
        assert time.monotonic() - t0 < 2.0, "an unsatisfiable predicate must not hang"
        assert h.pump_tick(timeout=0.2) in (True, False)  # bounded either way


# ---------------------------------------------------------------------------
# 7. privacy: the bounded log ring never carries dictated text
# ---------------------------------------------------------------------------

def test_log_ring_has_no_transcript():
    with NativeEditorHarness() as h:
        sid = str(uuid.uuid4())
        c = h.start_session(sid)
        h.begin_utterance(7)
        h.deliver_final(7, SECRET_PHRASE)
        frame = c.expect()
        assert frame["event"] == "final"
        c.send({"cmd": "applied", "id": sid, "seq": 1})
        h.finish_utterance()
        h.stop(sid)
        c.expect()
        assert c.expect()["event"] == "ended"
        c.close()

        ring_text = "\n".join(h.log_ring.records)
        assert len(h.log_ring.records) > 0, "the ring captured the daemon's codes-only lines"
        assert SECRET_PHRASE not in ring_text, "PRIVACY: dictated text never enters the logs"
        assert "hello" not in ring_text.lower() or SECRET_PHRASE not in ring_text


# ---------------------------------------------------------------------------
# 8. teardown/failure cleanup is part of the deliverable
# ---------------------------------------------------------------------------

def test_failure_path_cleanup_and_close_idempotence():
    rt = None
    with pytest.raises(RuntimeError, match="boom"):
        with NativeEditorHarness() as h:
            rt = h.runtime_dir
            sid = str(uuid.uuid4())
            h.start_session(sid)  # a LIVE session mid-flight
            h.begin_utterance(1)
            raise RuntimeError("boom")
    assert rt is not None
    assert not os.path.exists(rt), "no runtime dir survives an exception mid-session"
    assert not os.path.exists(os.path.join(rt, "voice-typing", "control.sock"))
    assert not any(t.name.startswith("owner-pump") for t in threading.enumerate()), (
        "no owner-pump thread survives"
    )


def test_double_close_is_idempotent():
    h = NativeEditorHarness()
    h.__enter__()
    sid = str(uuid.uuid4())
    c = h.start_session(sid)
    h.stop(sid)  # nothing in flight → the daemon ends promptly (no drain armed)
    c.expect()
    assert c.expect()["event"] == "ended"
    c.close()
    h.close()
    h.close()  # second call: no-op, no error
    assert not os.path.exists(h.runtime_dir)


def test_teardown_reports_surviving_state():
    """A teardown guarantee violation is RAISED (after cleanup) — never swallowed."""
    from native_editor_harness import HarnessConfig

    h = NativeEditorHarness(HarnessConfig(join_timeout=0.3))
    h.__enter__()
    fake = subprocess.Popen(["true"])
    release = threading.Event()
    try:
        fake.wait(timeout=5)
        # Simulate a wedged owner-pump survivor the (shortened) join cannot reap: a
        # live thread bearing the name, parked until this test releases it.
        blocker = threading.Thread(target=release.wait, args=(10.0,), name="owner-pump-wedge")
        blocker.start()
        with pytest.raises(HarnessTeardownError, match="owner-pump"):
            h.close()
    finally:
        release.set()
        blocker.join(timeout=5)
        if fake.poll() is None:
            fake.kill()


# ---------------------------------------------------------------------------
# the pytest-fixture shape (the S2/S3 consumption pattern)
# ---------------------------------------------------------------------------

@pytest.fixture()
def harness():
    with NativeEditorHarness() as h:
        yield h  # __exit__ runs the guaranteed teardown; a violation surfaces here


def test_fixture_pattern_reaches_listening(harness):
    sid = str(uuid.uuid4())
    harness.start_session(sid)
    assert harness.owner_stage() == "listening"
    harness.stop(sid)
    c = harness._owner(sid)
    c.expect()
    assert c.expect()["event"] == "ended"
    c.close()

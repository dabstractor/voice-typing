"""Unit tests for voice_typing.feedback (PRD §4.6 — state file + hyprctl notify).

Pure-Python, NO real hyprctl, NO real disk throttle timing:
  - subprocess.run is monkeypatched (same _Recorder mechanic as tests/test_typing_backends.py)
    so hyprctl argv is captured and NEVER sent to the OS.
  - time.monotonic is monkeypatched (a controllable fake clock) so the >=10 Hz throttle is
    asserted DETERMINISTICALLY (no timing flakiness, no sleeps).
  - the state file is written to pytest's tmp_path (real round-trip: write -> json.load back).

Run:
    cd /home/dustin/projects/voice-typing
    .venv/bin/python -m pytest tests/test_feedback.py -v

Covers: state-file round-trip + shape, atomic write (no .tmp litter, valid JSON), throttle
(>=10 Hz cap, first-call-writes, in-memory partial always updated), hyprctl argv pinning,
the "never notify per partial" contract, notify-only-on-transition, hypr_notify=False gate,
and fire-and-forget error swallowing. TDD — RED until voice_typing/feedback.py (P1.M3.T2.S1)
lands.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import time

import pytest

from voice_typing.config import FeedbackConfig
from voice_typing.feedback import Feedback


# ---------------------------------------------------------------------------
# Harness: subprocess.run recorder (hyprctl) — identical mechanic to
# tests/test_typing_backends.py::_Recorder. Captures argv + kwargs, never touches the OS.
# ---------------------------------------------------------------------------


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[tuple[str, ...], dict[str, object]]] = {}
        self.calls = []
        self._raises: dict[str, BaseException] = {}

    def raise_on(self, cmd0: str, exc: BaseException) -> None:
        self._raises[cmd0] = exc

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake_run(argv, **kwargs):
            self.calls.append((tuple(argv), dict(kwargs)))
            exc = self._raises.get(argv[0])
            if exc is not None:
                raise exc
            return subprocess.CompletedProcess(args=list(argv), returncode=0)

        monkeypatch.setattr(subprocess, "run", fake_run)

    @property
    def argvs(self) -> list[tuple[str, ...]]:
        return [argv for argv, _kw in self.calls]


# ---------------------------------------------------------------------------
# Harness: controllable monotonic clock (throttle). time.time() is left REAL so ts is a
# plausible epoch; only time.monotonic is frozen/advanced (it drives the throttle).
# ---------------------------------------------------------------------------


class _Clock:
    def __init__(self, start: float = 1000.0) -> None:
        self._now = start

    def monotonic(self) -> float:
        return self._now

    def advance(self, dt: float) -> None:
        self._now += dt


# ---------------------------------------------------------------------------
# Fixtures: a Feedback pointed at a tmp_path state file, with hyprctl + clock mocked.
# ---------------------------------------------------------------------------


def _cfg(tmp_path) -> FeedbackConfig:
    return FeedbackConfig(state_file=str(tmp_path / "state.json"), hypr_notify=True, notify_ms=2500)


@pytest.fixture
def feedback(monkeypatch, tmp_path):
    """A Feedback with hyprctl mocked + a frozen monotonic clock; state file in tmp_path."""
    rec = _Recorder()
    rec.install(monkeypatch)
    clock = _Clock()
    monkeypatch.setattr(time, "monotonic", clock.monotonic)
    fb = Feedback(_cfg(tmp_path))
    yield fb, rec, clock
    # validation 2026-12-16 Issue 4: no stray trailing-flush Timer may outlive the test
    fb.cancel_pending_partial_flush()


def _read_state(tmp_path) -> dict:
    with open(tmp_path / "state.json", "r", encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
# Trailing partial flush (validation 2026-12-16 Issue 4)
# ---------------------------------------------------------------------------

def test_throttle_trailing_flush_writes_latest_partial(feedback, tmp_path):
    """A throttled partial schedules a TRAILING flush: the latest words reach state.json
    within one throttle window even with no later event (the e2e 'state-throttle-consistent'
    lag). The Timer target is driven directly here (real-time timer -> deterministic assert)."""
    fb, _rec, clock = feedback
    fb.update_partial("first")               # writes (clock=1000.0)
    clock.advance(0.01)
    fb.update_partial("throttle one two")    # throttled -> trailing flush scheduled
    assert _read_state(tmp_path)["partial"] == "first"
    fb._trailing_partial_flush()             # what the Timer would do
    assert _read_state(tmp_path)["partial"] == "throttle one two"


def test_throttle_reschedule_refreshes_baseline(feedback, tmp_path):
    """Each throttled partial reschedules the flush (one Timer, latest deadline); the
    trailing write refreshes the throttle baseline, so a partial right after it is
    throttled against THIS write (never exceeding the 10 Hz cap)."""
    fb, _rec, clock = feedback
    fb.update_partial("a")
    clock.advance(0.05)
    fb.update_partial("b")                   # throttled; timer armed
    clock.advance(0.02)
    fb.update_partial("c")                   # still throttled; timer rescheduled
    fb._trailing_partial_flush()
    assert _read_state(tmp_path)["partial"] == "c"
    clock.advance(0.01)                      # 10 ms after the flush -> under the cap
    fb.update_partial("d")                   # throttled again
    assert _read_state(tmp_path)["partial"] == "c"
    fb._trailing_partial_flush()
    assert _read_state(tmp_path)["partial"] == "d"


def test_cancel_pending_partial_flush_is_idempotent(feedback):
    fb, _rec, clock = feedback
    fb.update_partial("first")
    clock.advance(0.01)
    fb.update_partial("second")              # schedules the trailing flush
    fb.cancel_pending_partial_flush()
    fb.cancel_pending_partial_flush()        # no Timer pending -> no-op, never raises
    assert fb._partial_flush_timer is None


# ---------------------------------------------------------------------------
# State-write failure discipline (validation 2026-12-16 Issue 1 — MAJOR)
# ---------------------------------------------------------------------------

def test_write_oserror_is_swallowed_with_one_rate_limited_warning(feedback, tmp_path, caplog):
    """An OSError on the state-file path (the 2026-12-03 ENOSPC journal) must NEVER
    propagate — set_phase/record_final/set_listening keep working (no boot crash-loop,
    no first-arm wedge, no broken stop reply), ONE warning names the failure, and the
    write resumes when the path recovers. The dir is unwritable AND state.json does not
    exist yet, so BOTH the atomic path and the degraded direct write fail."""
    fb, _rec, clock = feedback
    tmp_path.chmod(0o555)
    try:
        with caplog.at_level(logging.WARNING, logger="voice_typing.feedback"):
            fb.set_phase("idle")                 # would have crashed the daemon at boot
            fb.record_final("typed.")            # the final is still recorded in memory
            fb.set_listening(True)               # and the listening gate still flips
            warns = [r for r in caplog.records if "state-file write failed" in r.getMessage()]
            assert len(warns) == 1               # rate-limited: one line per window
            assert "Permission denied" in warns[0].getMessage()
        tmp_path.chmod(0o755)                    # path recovered
        fb.set_phase("listening")                # real write again
        assert _read_state(tmp_path)["phase"] == "listening"
        # the failed writes left no .state.*.tmp litter
        assert not list(tmp_path.glob(".state.*.tmp"))
    finally:
        tmp_path.chmod(0o755)


def test_write_error_warnings_are_rate_limited_with_count(feedback, tmp_path, caplog):
    """Failures inside the 30 s window are counted and reported with the NEXT warning
    (an ENOSPC crash loop must not flood journald)."""
    fb, _rec, clock = feedback
    tmp_path.chmod(0o555)
    try:
        with caplog.at_level(logging.WARNING, logger="voice_typing.feedback"):
            fb.set_phase("a")                    # failure #1 -> warns immediately
            fb.set_phase("b")                    # failure #2 -> swallowed, counted
            clock.advance(31.0)                  # past the 30 s window
            fb.set_phase("c")                    # failure #3 -> warns again, carrying the count
        msgs = [r.getMessage() for r in caplog.records if "state-file write failed" in r.getMessage()]
        assert len(msgs) == 2
        assert "1 failure(s)" in msgs[0]
        assert "2 failure(s)" in msgs[1]         # the suppressed #2 + #3, reported together
    finally:
        tmp_path.chmod(0o755)


def test_write_non_oserror_still_propagates(monkeypatch):
    """The RuntimeError from resolved_state_file (empty state_file + no XDG_RUNTIME_DIR)
    is a MISCONFIGURATION and still fails clearly — only OSError is swallowed (Issue 1)."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    fb = Feedback(FeedbackConfig(state_file="", hypr_notify=False, notify_ms=2500))
    with pytest.raises(RuntimeError):
        fb.set_phase("idle")


def test_write_falls_back_to_direct_write_when_dir_unwritable(feedback, tmp_path):
    """Validation 2026-12-16 Issue 1 (armed-write-failure probe): the runtime dir going
    unwritable mid-session (chmod 555 — the tmpfs-full shape) fails the atomic path
    (mkstemp + rename need dir WRITE permission), but an EXISTING 0600 state.json can
    still be updated directly — finals keep landing in the file (the state surface stays
    truthful) instead of freezing."""
    fb, _rec, clock = feedback
    fb.set_phase("idle")                       # creates state.json via the atomic path
    assert (tmp_path / "state.json").exists()
    tmp_path.chmod(0o555)
    try:
        fb.record_final("During the failure.")  # atomic path fails -> degraded direct write
        assert _read_state(tmp_path)["last_final"] == "During the failure."
        fb.set_phase("listening")              # and phase updates keep landing
        assert _read_state(tmp_path)["phase"] == "listening"
    finally:
        tmp_path.chmod(0o755)


# ---------------------------------------------------------------------------
# (the boot-shape warning path is covered by test_write_oserror_is_swallowed_with_one_
#  rate_limited_warning above: unwritable dir + no existing state.json)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# State-file round-trip + shape (PRD §4.6)
# ---------------------------------------------------------------------------


def test_initial_state_not_written_until_first_call(tmp_path):
    # __init__ is lazy — no file until a state-changing call (daemon's set_listening(False)
    # at startup creates it).
    Feedback(_cfg(tmp_path))
    assert not os.path.exists(tmp_path / "state.json")


def test_update_partial_round_trip(feedback, tmp_path):
    fb, _rec, _clock = feedback
    fb.update_partial("hello world")
    state = _read_state(tmp_path)
    assert state["partial"] == "hello world"
    assert isinstance(state["ts"], float) and state["ts"] > 0.0


def test_state_shape_has_the_documented_fields(feedback, tmp_path):
    fb, _rec, _clock = feedback
    fb.update_partial("x")
    state = _read_state(tmp_path)
    assert set(state.keys()) == {
        "listening", "phase", "models_loaded", "mode", "ducked",
        # P1.M3.T3.S2: bulk-delivery status surface (PRD §4.2sexies R.5) — always present
        "delivery_mode", "delivery_state", "delivery_reason", "last_confirmed_op",
        "partial", "last_final", "ts",
    }


def test_set_phase_round_trip(feedback, tmp_path):
    fb, _rec, _clock = feedback
    fb.set_phase("speaking")
    assert _read_state(tmp_path)["phase"] == "speaking"


def test_set_mode_writes_mode_field(feedback, tmp_path):
    """set_mode publishes the armed mode to state.json (PRD §4.2ter)."""
    fb, _rec, _clock = feedback
    assert fb.snapshot()["mode"] == "lite"           # Rev 2 constant from construction (validation Issue 4)
    fb.set_mode("lite")
    assert _read_state(tmp_path)["mode"] == "lite"     # written to disk


def test_record_final_sets_last_final(feedback, tmp_path):
    fb, _rec, _clock = feedback
    fb.record_final("A finished sentence.")
    state = _read_state(tmp_path)
    assert state["last_final"] == "A finished sentence."


def test_set_listening_round_trip(feedback, tmp_path):
    fb, _rec, _clock = feedback
    fb.set_listening(True)
    assert _read_state(tmp_path)["listening"] is True


# ---------------------------------------------------------------------------
# Atomic write — no .tmp litter; file is always valid JSON (readable mid-write)
# ---------------------------------------------------------------------------


def test_atomic_write_leaves_no_tmp_files(feedback, tmp_path):
    fb, _rec, _clock = feedback
    for i in range(20):
        fb.update_partial(f"partial {i}")
    leftovers = [p for p in os.listdir(tmp_path) if p.startswith(".state.") and p.endswith(".tmp")]
    assert leftovers == [], f"orphaned temp files: {leftovers}"


def test_state_file_mode_0600(feedback, tmp_path):
    fb, _rec, _clock = feedback
    fb.update_partial("x")
    mode = os.stat(tmp_path / "state.json").st_mode & 0o777
    assert mode == 0o600, oct(mode)


def test_state_dir_mode_0700(tmp_path, monkeypatch):
    # Nested target dir must be created 0o700.
    rec = _Recorder(); rec.install(monkeypatch)  # noqa: E702
    monkeypatch.setattr(time, "monotonic", _Clock().monotonic)
    nested = tmp_path / "voice-typing" / "state.json"
    Feedback(FeedbackConfig(state_file=str(nested))).update_partial("x")
    dmode = os.stat(tmp_path / "voice-typing").st_mode & 0o777
    assert dmode == 0o700, oct(dmode)


# ---------------------------------------------------------------------------
# Throttle — >=10 Hz max (min 0.1 s between writes); in-memory partial always updated
# ---------------------------------------------------------------------------


def test_first_partial_always_writes(feedback, tmp_path):
    fb, _rec, _clock = feedback
    fb.update_partial("first")
    assert _read_state(tmp_path)["partial"] == "first"


def test_throttle_skips_write_within_0_1s(feedback, tmp_path):
    fb, _rec, clock = feedback
    fb.update_partial("first")          # writes (clock=1000.0)
    clock.advance(0.05)                 # 50 ms later — under the 0.1 s cap
    fb.update_partial("second")         # throttled: NOT written to disk
    fb.cancel_pending_partial_flush()   # deterministic: no trailing Timer can fire mid-assert
    assert _read_state(tmp_path)["partial"] == "first"  # disk still shows first


def test_throttle_releases_after_0_1s(feedback, tmp_path):
    fb, _rec, clock = feedback
    fb.update_partial("first")          # writes
    clock.advance(0.1)                  # exactly the cap
    fb.update_partial("second")         # writes again
    assert _read_state(tmp_path)["partial"] == "second"


def test_in_memory_partial_updated_even_when_throttled(feedback):
    fb, _rec, clock = feedback
    fb.update_partial("first")
    clock.advance(0.01)                 # under cap -> throttled write
    fb.update_partial("second")
    # memory has the latest; the NEXT non-throttled write flushes it
    assert fb._state["partial"] == "second"


def test_set_phase_always_writes_regardless_of_throttle(feedback, tmp_path):
    fb, _rec, clock = feedback
    fb.update_partial("p")              # writes (resets throttle baseline)
    clock.advance(0.001)                # way under cap
    fb.set_phase("speaking")            # set_phase is NOT throttled -> writes immediately
    assert _read_state(tmp_path)["phase"] == "speaking"


def test_record_final_always_writes_regardless_of_throttle(feedback, tmp_path):
    fb, _rec, clock = feedback
    fb.update_partial("p")
    clock.advance(0.001)
    fb.record_final("done.")            # record_final is NOT throttled -> writes
    assert _read_state(tmp_path)["last_final"] == "done."


# ---------------------------------------------------------------------------
# hyprctl notify — argv pinning, the "never per partial" contract, transitions, gate
# ---------------------------------------------------------------------------


def test_hyprctl_argv_exact_on_listening_start(feedback):
    _fb, rec, _clock = feedback
    feedback[0].set_listening(True)
    assert rec.argvs[0] == (
        "hyprctl", "notify", "-1", "2500", "rgb(88c0d0)", "Recording"
    )


def test_hyprctl_passes_check_false_and_devnull(feedback):
    fb, rec, _clock = feedback
    fb.set_listening(True)
    _argv, kw = rec.calls[0]
    assert kw.get("check") is False
    assert kw.get("stdout") == subprocess.DEVNULL
    assert kw.get("stderr") == subprocess.DEVNULL


def test_record_final_notifies_with_check_glyph(feedback):
    fb, rec, _clock = feedback
    fb.record_final("Hello there.")
    assert rec.argvs[-1][-1] == "✔ Hello there."


def test_record_final_updates_partial_so_status_matches_screen(feedback, tmp_path):
    """record_final must write the FINAL text into partial, not leave the stale realtime partial.

    Regression: status consumers used to keep showing the last realtime partial, which
    trails the final by a word or two (final '...here today?' vs partial '...here?'). The
    status must match what was typed, so record_final overwrites partial with the final text.
    """
    fb, _rec, _clock = feedback
    fb.set_listening(True)
    fb.update_partial("okay what are we typing here")          # trailing realtime partial
    fb.record_final("Okay, what are we typing here today?")    # final has the last word
    state = _read_state(tmp_path)
    assert state["partial"] == "Okay, what are we typing here today?"
    assert state["last_final"] == "Okay, what are we typing here today?"


def test_record_final_silent_when_notify_on_final_false(monkeypatch, tmp_path):
    """notify_on_final=False suppresses ONLY the final popup; start/stop still fire; state still written."""
    rec = _Recorder(); rec.install(monkeypatch)  # noqa: E702
    monkeypatch.setattr(time, "monotonic", _Clock().monotonic)
    cfg = FeedbackConfig(state_file=str(tmp_path / "state.json"), hypr_notify=True,
                         notify_ms=2500, notify_on_final=False)
    fb = Feedback(cfg)
    fb.set_listening(True)        # start popup STILL fires (gated by hypr_notify, not notify_on_final)
    fb.record_final("a final")   # final popup SUPPRESSED; state still written; partial = final
    state = _read_state(tmp_path)
    assert state["last_final"] == "a final" and state["partial"] == "a final"
    fb.set_listening(False)       # stop popup STILL fires
    msgs = [a[-1] for a in rec.argvs if a[0] == "hyprctl"]
    assert msgs == ["Recording", "Recording Stopped"]   # NO "✔ a final" in the list


def test_set_listening_stop_notifies_stopped(feedback):
    fb, rec, _clock = feedback
    fb.set_listening(True)   # start
    fb.set_listening(False)  # stop
    assert rec.argvs[-1][-1] == "Recording Stopped"


def test_update_partial_never_invokes_hyprctl(feedback):
    """THE anti-spam contract: partials go to state.json ONLY, NEVER to hyprctl."""
    fb, rec, _clock = feedback
    for i in range(50):
        fb.update_partial(f"partial {i}")
    assert rec.argvs == [], f"hyprctl was called {len(rec.argvs)} times for partials"


def test_set_phase_never_invokes_hyprctl(feedback):
    fb, rec, _clock = feedback
    fb.set_phase("speaking"); fb.set_phase("listening"); fb.set_phase("idle")  # noqa: E702
    assert rec.argvs == []


def test_no_notify_on_noop_listening_transition(feedback):
    # set_listening(False) when already False -> write but NO popup (no startup spam).
    fb, rec, _clock = feedback
    fb.set_listening(False)
    assert rec.argvs == []


def test_no_double_notify_when_set_true_twice(feedback):
    fb, rec, _clock = feedback
    fb.set_listening(True)
    fb.set_listening(True)   # already True -> no transition -> no popup
    notify_calls = [a for a in rec.argvs if a[0] == "hyprctl"]
    assert len(notify_calls) == 1


def test_no_notify_when_hypr_notify_false(monkeypatch, tmp_path):
    rec = _Recorder(); rec.install(monkeypatch)  # noqa: E702
    monkeypatch.setattr(time, "monotonic", _Clock().monotonic)
    cfg = FeedbackConfig(state_file=str(tmp_path / "state.json"), hypr_notify=False, notify_ms=2500)
    fb = Feedback(cfg)
    fb.set_listening(True)
    fb.record_final("text")
    fb.set_listening(False)
    assert rec.argvs == []  # hypr_notify=False suppresses ALL popups


def test_notify_ms_from_config_in_argv(monkeypatch, tmp_path):
    rec = _Recorder(); rec.install(monkeypatch)  # noqa: E702
    monkeypatch.setattr(time, "monotonic", _Clock().monotonic)
    cfg = FeedbackConfig(state_file=str(tmp_path / "state.json"), hypr_notify=True, notify_ms=9999)
    Feedback(cfg).set_listening(True)
    assert rec.argvs[0][3] == "9999"  # str(notify_ms) in the argv


def test_start_clears_stale_partial_so_status_does_not_flash_old_words(feedback, tmp_path):
    """Arming (False->True) must clear any leftover partial from the previous session.

    Regression: state.json carries the stale partial the moment listening flips true, so the
    OLD utterance would flash in status consumers on every re-arm until new
    speech arrived. The partial must be blank on arm and repopulate only from the next
    realtime callback.
    """
    fb, _rec, _clock = feedback
    fb.set_listening(True)
    fb.update_partial("leftover from last session")
    assert _read_state(tmp_path)["partial"] == "leftover from last session"
    fb.set_listening(False)  # disarm: partial persists on disk (invisible — listening is False)
    assert _read_state(tmp_path)["partial"] == "leftover from last session"
    fb.set_listening(True)   # re-arm: partial MUST be cleared
    state = _read_state(tmp_path)
    assert state["partial"] == ""
    assert state["listening"] is True


def test_stop_does_not_clear_partial(feedback, tmp_path):
    """Only arming clears; disarming leaves the partial in place (it's just invisible)."""
    fb, _rec, _clock = feedback
    fb.set_listening(True)
    fb.update_partial("said something")
    fb.set_listening(False)
    assert _read_state(tmp_path)["partial"] == "said something"


def test_noop_set_listening_does_not_clear_partial(feedback, tmp_path):
    """A no-op set_listening (same value, no transition) must not wipe the partial."""
    fb, _rec, _clock = feedback
    fb.set_listening(True)
    fb.update_partial("keep me")
    fb.set_listening(True)  # already True -> no transition -> no clear
    assert _read_state(tmp_path)["partial"] == "keep me"


# ---------------------------------------------------------------------------
# Fire-and-forget — hyprctl failures never propagate (missing binary / non-Hyprland)
# ---------------------------------------------------------------------------


def test_notify_swallows_missing_binary(monkeypatch, tmp_path):
    rec = _Recorder(); rec.install(monkeypatch)  # noqa: E702
    rec.raise_on("hyprctl", FileNotFoundError(2, "No such file", "hyprctl"))
    monkeypatch.setattr(time, "monotonic", _Clock().monotonic)
    cfg = FeedbackConfig(state_file=str(tmp_path / "state.json"))
    fb = Feedback(cfg)
    fb.set_listening(True)  # must NOT raise despite hyprctl missing
    assert os.path.exists(tmp_path / "state.json")  # state write still happened


def test_notify_swallows_subprocess_error(monkeypatch, tmp_path):
    rec = _Recorder(); rec.install(monkeypatch)  # noqa: E702
    rec.raise_on("hyprctl", subprocess.SubprocessError("hyprctl exploded"))
    monkeypatch.setattr(time, "monotonic", _Clock().monotonic)
    cfg = FeedbackConfig(state_file=str(tmp_path / "state.json"))
    Feedback(cfg).record_final("x")  # must NOT raise


# ---------------------------------------------------------------------------
# No real hyprctl — the recorder guarantees subprocess.run never runs for real.
# ---------------------------------------------------------------------------


def test_no_real_subprocess_run_during_tests(monkeypatch, tmp_path):
    rec = _Recorder(); rec.install(monkeypatch)  # noqa: E702
    monkeypatch.setattr(time, "monotonic", _Clock().monotonic)
    fb = Feedback(FeedbackConfig(state_file=str(tmp_path / "state.json")))
    fb.set_listening(True); fb.update_partial("p"); fb.record_final("f")  # noqa: E702
    # every hyprctl call was captured, none reached the OS
    assert all(a[0] == "hyprctl" for a in rec.argvs) or rec.argvs == []


# ===========================================================================
# P1.M4.T2.S1 — Feedback.snapshot() (additive: a low-latency in-memory read for status)
# ===========================================================================

def test_snapshot_returns_a_copy_with_the_state_keys(tmp_path, monkeypatch):
    monkeypatch.setattr(time, "monotonic", _Clock().monotonic)
    fb = Feedback(FeedbackConfig(state_file=str(tmp_path / "state.json")))
    fb.set_listening(True)
    fb.update_partial("hello")
    snap = fb.snapshot()
    assert set(snap.keys()) == {
        "listening", "phase", "models_loaded", "mode", "ducked",
        # P1.M3.T3.S2: bulk-delivery status surface (PRD §4.2sexies R.5) — always present
        "delivery_mode", "delivery_state", "delivery_reason", "last_confirmed_op",
        "partial", "last_final", "ts",
    }
    assert snap["listening"] is True and snap["partial"] == "hello"


def test_snapshot_is_a_copy_not_an_alias(tmp_path, monkeypatch):
    # Mutating the snapshot must NOT affect the live in-memory state (concurrent-reader safety).
    monkeypatch.setattr(time, "monotonic", _Clock().monotonic)
    fb = Feedback(FeedbackConfig(state_file=str(tmp_path / "state.json")))
    fb.update_partial("orig")
    snap = fb.snapshot()
    snap["partial"] = "mutated"
    assert fb._state["partial"] == "orig"   # live state untouched


def test_snapshot_reflects_recorded_final(tmp_path, monkeypatch):
    monkeypatch.setattr(time, "monotonic", _Clock().monotonic)
    fb = Feedback(FeedbackConfig(state_file=str(tmp_path / "state.json")))
    fb.record_final("a final utterance")
    assert fb.snapshot()["last_final"] == "a final utterance"


# ---------------------------------------------------------------------------
# P1.M3.T3.S2: bulk-delivery status surface (PRD §4.2sexies R.5).
# 4 always-present _state keys + 3 set_phase-style setters (always write, NEVER
# notify) + the sanitizer guard (whitespace-collapse + 160-char cap) that keeps
# delivery_reason/last_confirmed_op to counts/times — never recognition text or
# the surrounding user document. Seed values are the truthful "surface unwired"
# defaults until the bulk wiring (P1.M6.T2.S1) drives them.
# ---------------------------------------------------------------------------


def test_delivery_fields_seed_defaults(feedback, tmp_path):
    """The 4 delivery keys exist from construction with the config-default literals
    (surface unwired until M6.T2.S1 — the daemon core never writes them)."""
    fb, _rec, _clock = feedback
    snap = fb.snapshot()
    assert snap["delivery_mode"] == "stream-edit"
    assert snap["delivery_state"] == "inactive"
    assert snap["delivery_reason"] == ""
    assert snap["last_confirmed_op"] == ""
    fb.set_listening(False)  # first write flushes the seeds to disk
    state = _read_state(tmp_path)
    assert (
        state["delivery_mode"] == "stream-edit"
        and state["delivery_state"] == "inactive"
        and state["delivery_reason"] == ""
        and state["last_confirmed_op"] == ""
    )


def test_set_delivery_mode_round_trips_both_legal_values(feedback, tmp_path):
    fb, _rec, _clock = feedback
    fb.set_delivery_mode("bulk-text")
    assert _read_state(tmp_path)["delivery_mode"] == "bulk-text"
    fb.set_delivery_mode("stream-edit")
    assert _read_state(tmp_path)["delivery_mode"] == "stream-edit"


def test_set_delivery_mode_rejects_non_member(feedback):
    """Setter misuse = wiring bug — fail fast, and the message names the offending value."""
    fb, _rec, _clock = feedback
    with pytest.raises(ValueError, match=r"bulk-text"):
        fb.set_delivery_mode("Bulk-Text")  # case-sensitive vocabulary
    with pytest.raises(ValueError, match=r"bogus"):
        fb.set_delivery_mode("bogus")
    assert fb.snapshot()["delivery_mode"] == "stream-edit"  # unchanged on rejection


def test_set_delivery_state_round_trips_state_and_reason(feedback, tmp_path):
    fb, _rec, _clock = feedback
    fb.set_delivery_state("fault", "op-deadline")
    state = _read_state(tmp_path)
    assert state["delivery_state"] == "fault"
    assert state["delivery_reason"] == "op-deadline"
    fb.set_delivery_state("active")  # legal re-arm
    state = _read_state(tmp_path)
    assert state["delivery_state"] == "active"


def test_set_delivery_state_default_reason_clears_stale_reason(feedback, tmp_path):
    """reason is ALWAYS overwritten: the default \"\" clears a stale fault reason on the
    next healthy transition — never leave a dead fault label on a live session."""
    fb, _rec, _clock = feedback
    fb.set_delivery_state("fault", "queue-overflow")
    assert _read_state(tmp_path)["delivery_reason"] == "queue-overflow"
    fb.set_delivery_state("active")  # no reason arg
    state = _read_state(tmp_path)
    assert state["delivery_state"] == "active"
    assert state["delivery_reason"] == ""  # cleared, not retained


def test_set_delivery_state_rejects_taxonomy_misspell(feedback):
    fb, _rec, _clock = feedback
    with pytest.raises(ValueError, match=r"actve"):
        fb.set_delivery_state("actve")
    with pytest.raises(ValueError, match=r"Failed"):
        fb.set_delivery_state("Failed", "target-error")
    assert fb.snapshot()["delivery_state"] == "inactive"  # unchanged on rejection


def test_record_confirmed_op_round_trip(feedback, tmp_path):
    fb, _rec, _clock = feedback
    fb.record_confirmed_op("insert utt=3 seq=7 rev=12 +34ch 41ms")
    assert _read_state(tmp_path)["last_confirmed_op"] == "insert utt=3 seq=7 rev=12 +34ch 41ms"


def test_sanitizer_caps_reason_and_op_to_single_line(feedback, tmp_path):
    """THE privacy guard (R.5): a 500-char multi-line payload collapses to ONE line,
    <=160 chars, in BOTH delivery_reason and last_confirmed_op — a pasted document can
    never ride into state.json or break ctl's one-line rendering."""
    fb, _rec, _clock = feedback
    payload = "line one\n\tline two\n" + ("x" * 480)  # >160 chars, multi-line
    fb.set_delivery_state("fault", payload)
    fb.record_confirmed_op(payload)
    state = _read_state(tmp_path)
    for key in ("delivery_reason", "last_confirmed_op"):
        assert "\n" not in state[key] and "\t" not in state[key]
        assert len(state[key]) <= 160
    assert state["delivery_reason"].startswith("line one line two xx")


def test_delivery_setters_never_invoke_hyprctl(feedback):
    """THE anti-spam contract: the delivery setters are set_phase-style — assign +
    _write(), NO hyprctl call, NO throttle gate (write frequency is M6's concern)."""
    fb, rec, _clock = feedback
    fb.set_delivery_mode("bulk-text")
    fb.set_delivery_state("fault", "op-deadline")
    fb.set_delivery_state("active")
    fb.record_confirmed_op("insert seq=1 rev=1 12ms")
    assert rec.argvs == [], f"hyprctl was called {len(rec.argvs)} times by delivery setters"


def test_partial_and_final_leave_delivery_fields_untouched(feedback):
    """Critical #4 (one direction): recognition-text paths NEVER hijack the delivery
    fields — partial/last_final carry text BY DESIGN, delivery carries state only."""
    fb, _rec, _clock = feedback
    fb.set_delivery_mode("bulk-text")
    fb.set_delivery_state("fault", "op-deadline")
    fb.record_confirmed_op("insert seq=9 rev=3 40ms")
    fb.update_partial("some recognition text")
    fb.record_final("a final sentence")
    snap = fb.snapshot()
    assert snap["delivery_mode"] == "bulk-text"
    assert snap["delivery_state"] == "fault"
    assert snap["delivery_reason"] == "op-deadline"
    assert snap["last_confirmed_op"] == "insert seq=9 rev=3 40ms"
    assert snap["partial"] == "a final sentence"  # recognition text lands where it belongs


def test_delivery_setters_leave_partial_and_last_final_untouched(feedback):
    """Critical #4 (other direction): delivery setters NEVER hijack partial/last_final."""
    fb, _rec, _clock = feedback
    fb.record_final("a final sentence")
    fb.set_delivery_mode("bulk-text")
    fb.set_delivery_state("fault", "target-error")
    fb.record_confirmed_op("delete seq=2 rev=4 -7ch 9ms")
    snap = fb.snapshot()
    assert snap["partial"] == "a final sentence"
    assert snap["last_final"] == "a final sentence"


# ---------------------------------------------------------------------------
# Issue 5 (P1.M2.T2.S2): the THREAD SAFETY module-docstring must NOT restate the
# FALSE "The daemon serializes on_final anyway" claim. It must name the actual
# serialization mechanism — VoiceTypingDaemon._on_final_lock (sibling P1.M2.T2.S1).
# Textual guard only. NOTE: `feedback` is a fixture here, so use a distinct alias.
# ---------------------------------------------------------------------------


def test_module_docstring_names_on_final_serialization_lock():
    """Issue 5 regression guard: THREAD SAFETY note names _on_final_lock; stale false claim gone."""
    import voice_typing.feedback as feedback_module  # NOT `feedback` — that's a pytest fixture here

    doc = feedback_module.__doc__ or ""
    assert "_on_final_lock" in doc, "THREAD SAFETY note must reference _on_final_lock"
    assert "serializes on_final anyway" not in doc, "stale FALSE claim removed (Issue 5)"

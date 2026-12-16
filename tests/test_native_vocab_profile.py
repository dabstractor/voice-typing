"""tests/test_native_vocab_profile.py — the native `vocabulary_profile` wire field
(P1.M4.T5.S1, PRD §4.11 / BUG-005).

NO real model / NO CUDA / NO mic / NO subprocess: the production daemon +
ControlServer on a private socket with fake hosts/clock/timers, per
tests/test_native_socket.py's harness (imported as tns — the suite's
cross-module import convention). Pins:

  * an editor-start carrying a KNOWN profile arms with it (`_vocab.profile`) and
    the value reaches _start_fenced(vocabulary_profile=…);
  * a frame WITHOUT the field passes None (byte-identical default behaviour);
  * an UNKNOWN profile is refused at the handshake BEFORE anything is reserved —
    ONE {"ok":false,"error":"invalid_request"} + EOF, `_native is None`, no
    worker, no host spawn (the answer an older daemon gives the field);
  * "off"/"default" need no store file; a BROKEN store never refuses;
  * arm-time `vocab-unknown` (a profile vanishing between handshake and arm)
    ends the session PROMPTLY as load_failed — the _NATIVE_START_FAILURE
    backstop, never a 30 s Start-cap park.

Run:
    cd /home/dustin/projects/voice-typing
    timeout 180 .venv/bin/python -m pytest tests/test_native_vocab_profile.py -q
"""
from __future__ import annotations

import pytest

from voice_typing import vocabulary

import test_native_socket as tns  # noqa: E402 (suite convention: sibling-module import)

SID = tns.SID


class _KwPrimeHost(tns._PrimeHost):
    """_PrimeHost + **kw: a profile WITH hints makes the arm pass hotwords= to
    prime_prompt — counts only, never text (privacy law)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.hotword_counts = []

    def prime_prompt(self, seed, timeout=1.0, **kw):
        self.hotword_counts.append(len(kw.get("hotwords") or []))
        return super().prime_prompt(seed, timeout)


@pytest.fixture()
def xdg_store(monkeypatch, tmp_path):
    """XDG_CONFIG_HOME -> tmp_path, with a seeded store holding the 'linux' profile
    (copied from tests/test_control_socket.py — default_store() resolves
    XDG_CONFIG_HOME at CALL time, so setenv PRECEDES every daemon build)."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    vocabulary.default_store().add("systemd", profile="linux")
    return tmp_path


def _mk_env(tmp_path, monkeypatch, *, host_cls=_KwPrimeHost):
    e = tns._build_env(tmp_path, monkeypatch, host_cls=host_cls)
    return e


def _finish(e):
    e.srv.stop()
    tns._until(lambda: len(e.sessions) == 0, timeout=5.0)


class _OMIT:  # sentinel: the field is absent from the frame entirely
    pass


def _start_with_profile(e, profile, sid=SID):
    c = tns.Client(e.path)
    frame = {"cmd": "editor-start", "version": 1, "id": sid, "context": ""}
    if profile is not _OMIT:
        frame["vocabulary_profile"] = profile
    c.send(frame)
    return c


# --- 1. a known profile rides the frame to the arm --------------------------------


def test_editor_start_profile_arms_with_it(xdg_store, tmp_path, monkeypatch):
    e = _mk_env(tmp_path, monkeypatch)
    seen = []
    real = e.d._start_fenced

    def recorder(*a, **kw):
        seen.append(kw.get("vocabulary_profile", "<absent>"))
        return real(*a, **kw)

    monkeypatch.setattr(e.d, "_start_fenced", recorder)
    try:
        c = _start_with_profile(e, "linux")
        assert c.recv() == {"event": "starting", "id": SID}
        f2 = c.expect()
        assert f2.get("event") == "listening", f2
        assert e.d._vocab.profile == "linux"
        assert tns._until(lambda: seen == ["linux"], timeout=3.0), seen
        assert e.d._host is not None and e.d._host.hotword_counts  # hints rode the prime
    finally:
        _finish(e)


def test_editor_start_without_profile_passes_none(xdg_store, tmp_path, monkeypatch):
    e = _mk_env(tmp_path, monkeypatch)
    seen = []
    # bind the REAL method once, then patch the instance (the worker calls self._start_fenced)
    real = e.d._start_fenced

    def recorder(*a, **kw):
        seen.append(kw.get("vocabulary_profile", "<absent>"))
        return real(*a, **kw)

    monkeypatch.setattr(e.d, "_start_fenced", recorder)
    try:
        c = _start_with_profile(e, _OMIT)
        assert c.recv() == {"event": "starting", "id": SID}
        assert c.expect().get("event") == "listening"
        assert tns._until(lambda: seen == [None], timeout=3.0), seen
    finally:
        _finish(e)


# --- 2. unknown profile: refused BEFORE anything is reserved -----------------------


def test_editor_start_unknown_profile_refused_before_reserve(xdg_store, tmp_path, monkeypatch):
    e = _mk_env(tmp_path, monkeypatch)
    try:
        tns._refusal_case(
            e,
            {"cmd": "editor-start", "version": 1, "id": SID, "context": "",
             "vocabulary_profile": "nope"},
            "invalid_request",
        )
        assert e.d._native is None, "a refusal must leave NO reservation"
        assert e.d._native_worker is None
        assert e.d._host is None, "no arm ⇒ no host spawn"
    finally:
        _finish(e)


# --- 3. "off"/"default" need no store; a broken store never refuses ----------------


def test_editor_start_off_and_default_need_no_store(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty-xdg"))
    e = _mk_env(tmp_path, monkeypatch)
    try:
        for profile, sid in (("off", SID), ("default", tns.SID2)):
            c = _start_with_profile(e, profile, sid=sid)
            assert c.recv() == {"event": "starting", "id": sid}
            f = c.expect()
            assert f.get("event") == "listening", (profile, f)
            c.send({"cmd": "stop", "id": sid})
            assert c.expect()["event"] == "finishing"
            assert c.expect()["event"] == "ended"
            assert c.recv() is None
    finally:
        _finish(e)


def test_editor_start_broken_store_does_not_refuse(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = vocabulary.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{ this is not json", encoding="utf-8")
    e = _mk_env(tmp_path, monkeypatch)
    try:
        c = _start_with_profile(e, "linux")
        assert c.recv() == {"event": "starting", "id": SID}
        assert c.expect().get("event") == "listening", "a broken store must not block dictation"
    finally:
        _finish(e)


# --- 4. arm-time backstop: vocab-unknown ends PROMPTLY (no Start-cap park) ---------


def test_native_arm_vocab_unknown_ends_promptly(xdg_store, tmp_path, monkeypatch):
    """A profile vanishing BETWEEN the handshake and the arm: the handshake's
    refusal is neutralised, so _resolve_vocab's "vocab-unknown" is the only
    guard — _NATIVE_START_FAILURE must map it to load_failed and end the
    reservation WITHOUT firing the 30 s Start-cap watchdog."""
    e = _mk_env(tmp_path, monkeypatch)
    monkeypatch.setattr(e.d, "refuse_unknown_native_profile", lambda profile: None)
    try:
        c = _start_with_profile(e, "nope")
        assert c.recv() == {"event": "starting", "id": SID}
        ended = c.expect()
        assert ended == {
            "event": "ended", "id": SID, "reason": "load_failed", "recoverable": False,
        }, ended
        assert c.recv() is None
        assert e.mt.fired == [], "the Start-cap timer must NEVER fire for this end"
        assert not e.d.is_listening()
    finally:
        _finish(e)

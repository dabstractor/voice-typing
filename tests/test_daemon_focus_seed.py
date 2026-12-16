"""VoiceTypingDaemon._start_probed — the focus seed probe on the plain start/toggle path.

    timeout 120 .venv/bin/python -m pytest tests/test_daemon_focus_seed.py -q

Hermetic (no models, no mic, no tmux): the daemon object is built without __init__ and its
fenced start is a recorder. Pins the contract the "auto" backend relies on: a probe that is
absent, fails, or returns "" arms EXACTLY as before (one unseeded fenced start); a seed arms
seeded; an UNCONFIRMED seed re-arms unseeded — the probe must never refuse an arm.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from voice_typing.daemon import VoiceTypingDaemon, _tmux_seed_probe

import test_daemon as td  # noqa: E402 — hermetic ctor fakes (_DaemonFakeFeedback,
                          # _StubRecorder, _FakeBackend, _ok_probe, hermetic_cfg);
                          # precedent: test_session_recovery imports test_daemon.


def _daemon(probe):
    calls: list = []
    outcomes: list = []

    def fenced(seed, *, streaming=None):
        calls.append((seed, streaming))
        return outcomes.pop(0) if outcomes else SimpleNamespace(ok=True, reason="seed-applied")

    d = VoiceTypingDaemon.__new__(VoiceTypingDaemon)
    d._seed_probe = probe
    d._start_fenced = fenced
    return d, calls, outcomes


def test_no_probe_is_the_plain_arm():
    d, calls, _ = _daemon(None)
    d._start_probed(streaming=True)
    assert calls == [(None, True)]


def test_empty_or_failing_probe_is_the_plain_arm():
    d, calls, _ = _daemon(lambda: "")
    d._start_probed()
    assert calls == [(None, None)]

    def boom():
        raise RuntimeError("probe")

    d, calls, _ = _daemon(boom)
    d._start_probed()
    assert calls == [(None, None)]


def test_seed_arms_seeded_once():
    d, calls, _ = _daemon(lambda: "$ git co")
    d._start_probed(streaming=False)
    assert calls == [("$ git co", False)]


def test_unconfirmed_seed_rearms_unseeded():
    d, calls, outcomes = _daemon(lambda: "$ git co")
    outcomes.extend([SimpleNamespace(ok=False, reason="seed-unconfirmed"),
                     SimpleNamespace(ok=True, reason="ok")])
    d._start_probed()
    assert calls == [("$ git co", None), (None, None)]


def test_other_failures_are_not_retried():
    d, calls, outcomes = _daemon(lambda: "$ git co")
    outcomes.append(SimpleNamespace(ok=False, reason="busy"))
    d._start_probed()
    assert calls == [("$ git co", None)]


def test_default_probe_degrades_to_none(monkeypatch):
    from voice_typing import focus

    monkeypatch.setattr(focus, "focused_tmux", lambda: None)
    assert _tmux_seed_probe() is None
    monkeypatch.setattr(focus, "focused_tmux", lambda: focus.TmuxFront(1, "s", "%1", None, "zsh", 2, 0))
    monkeypatch.setattr(focus, "tmux_text_before_caret", lambda front: "$ ls")
    assert _tmux_seed_probe() == "$ ls"
    monkeypatch.setattr(focus, "focused_tmux", lambda: (_ for _ in ()).throw(OSError("wedged")))
    assert _tmux_seed_probe() is None


# ---------------------------------------------------------------------------
# P1.M1.T1.S2 — ctor gate: the seed probe is OPT-IN (backend "auto" AND
# output.tmux_pane_seed=true). The __new__ harness above bypasses the ctor and can
# never catch a regression here, so these build a REAL daemon (fake recorder/
# backend/mic; NEVER armed) and inspect _seed_probe.
# ---------------------------------------------------------------------------


def _ctor(cfg):
    """A real, hermetic, NEVER-armed daemon (fake backend per the PRP gotcha: the
    test is about the ctor gate, not the backend object)."""
    cfg = td.hermetic_cfg(cfg)
    return VoiceTypingDaemon(
        cfg,
        td._DaemonFakeFeedback(),
        recorder=td._StubRecorder(),
        backend=td._FakeBackend(),
        mic_prober=td._ok_probe,
    )


def test_ctor_auto_without_key_has_no_probe():
    """backend="auto" alone (the default tmux_pane_seed=False) arms UNSEEDED — no pane read."""
    from voice_typing.config import VoiceTypingConfig

    d = _ctor(VoiceTypingConfig.from_toml({"output": {"backend": "auto"}}))
    assert d._seed_probe is None


def test_ctor_auto_with_key_gets_the_tmux_probe():
    """Opted in: backend="auto" + tmux_pane_seed=true wires the tmux seed probe."""
    from voice_typing.config import VoiceTypingConfig

    d = _ctor(
        VoiceTypingConfig.from_toml({"output": {"backend": "auto", "tmux_pane_seed": True}})
    )
    assert d._seed_probe is _tmux_seed_probe


@pytest.mark.parametrize("backend", ["wtype", "ydotool", "null"])
def test_ctor_non_auto_has_no_probe(backend):
    """Every non-auto backend gets NO probe (S1 rejects tmux_pane_seed=True + non-auto at
    load, so the key defaults False here — the ctor stays None for every reachable config)."""
    from voice_typing.config import VoiceTypingConfig

    d = _ctor(VoiceTypingConfig.from_toml({"output": {"backend": backend}}))
    assert d._seed_probe is None


def test_ctor_injected_probe_wins():
    """The explicit seed_probe= kwarg outranks the config gate (the injection seam)."""
    from voice_typing.config import VoiceTypingConfig

    probe = lambda: "$ x"  # noqa: E731
    cfg = td.hermetic_cfg(VoiceTypingConfig())  # wtype: no config probe of its own
    d = VoiceTypingDaemon(
        cfg,
        td._DaemonFakeFeedback(),
        recorder=td._StubRecorder(),
        backend=td._FakeBackend(),
        mic_prober=td._ok_probe,
        seed_probe=probe,
    )
    assert d._seed_probe is probe

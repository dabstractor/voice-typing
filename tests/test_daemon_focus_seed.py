"""VoiceTypingDaemon._start_probed — the focus seed probe on the plain start/toggle path.

    timeout 120 .venv/bin/python -m pytest tests/test_daemon_focus_seed.py -q

Hermetic (no models, no mic, no tmux): the daemon object is built without __init__ and its
fenced start is a recorder. Pins the contract the "auto" backend relies on: a probe that is
absent, fails, or returns "" arms EXACTLY as before (one unseeded fenced start); a seed arms
seeded; an UNCONFIRMED seed re-arms unseeded — the probe must never refuse an arm.
"""
from __future__ import annotations

from types import SimpleNamespace

from voice_typing.daemon import VoiceTypingDaemon, _tmux_seed_probe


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

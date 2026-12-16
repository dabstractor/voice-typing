"""`voicectl hotkey` — the global dictation key's dispatcher (client side).

    timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q

Hermetic: no socket, no nvim, no tmux. focus.resolve / focus.nvim_call are replaced, and the
control-socket transport is a recorder. Pins the contract the Hyprland binding relies on:
no nvim focused → EXACTLY `toggle`; a focused nvim answers for itself (its native session)
and the daemon socket is never opened; a focused nvim that cannot answer NEVER degrades to
keystrokes (words typed into Normal mode are commands) — it is an error, exit 1.
"""
from __future__ import annotations

import pytest

from voice_typing import ctl, focus

ENTRY = {"pid": 276460, "tty": "/dev/pts/7", "server": "/run/user/1000/voice-typing/nvim/276460.sock"}
FRONT = focus.TmuxFront(4009648, "main", "%3", "/dev/pts/7", "nvim", 0, 0)
WINDOW = {"pid": 4009566, "class": "Alacritty"}


def _wired(monkeypatch, surface, reply="start"):
    sent: list = []
    monkeypatch.setattr(ctl, "_default_control_socket_path", lambda: "/nope/control.sock")
    monkeypatch.setattr(
        ctl, "_send_command_with_loading_hint",
        lambda path, cmd, extra=None: sent.append(cmd) or {"ok": True, "listening": True},
    )
    monkeypatch.setattr(ctl, "send_command", lambda *a, **k: pytest.fail("non-arm transport used"))
    notes: list = []  # desktop notifications (never a real notify-send in a test)
    monkeypatch.setattr(ctl, "_notify", lambda summary, body="", **kw: notes.append((summary, body, kw.get("urgency"))))
    calls: list = []

    def nvim_call(entry, expr):
        calls.append((entry, expr))
        return reply

    if surface is not None:
        monkeypatch.setattr(focus, "resolve", lambda: surface)
        monkeypatch.setattr(focus, "nvim_call", nvim_call)
    return sent, calls, notes


@pytest.mark.parametrize("surface", [
    focus.Surface("generic", WINDOW, None, None),
    focus.Surface("tmux", WINDOW, focus.TmuxFront(4009648, "main", "%3", "/dev/pts/9", "zsh", 0, 0), None),
    focus.Surface("generic", None, None, None),  # no compositor answer at all
])
def test_no_nvim_focused_is_exactly_toggle(monkeypatch, capsys, surface):
    sent, calls, _notes = _wired(monkeypatch, surface)
    assert ctl.main(["hotkey"]) == 0
    assert sent == ["toggle"] and calls == []


def test_focused_nvim_answers_for_itself_and_the_socket_stays_closed(monkeypatch, capsys):
    sent, calls, _notes = _wired(monkeypatch, focus.Surface("nvim", WINDOW, FRONT, ENTRY))
    assert ctl.main(["hotkey"]) == 0
    assert sent == []
    assert calls == [(ENTRY, "luaeval('require(\"voice_typing\").hotkey()')")]
    assert "nvim: start" in capsys.readouterr().out


def test_focused_nvim_in_a_bare_terminal_too(monkeypatch, capsys):
    _wired(monkeypatch, focus.Surface("nvim", WINDOW, None, ENTRY), reply="stop")
    assert ctl.main(["hotkey"]) == 0
    assert "nvim: stop" in capsys.readouterr().out


def test_unreachable_nvim_never_degrades_to_keystrokes(monkeypatch, capsys):
    sent, _, notes = _wired(monkeypatch, focus.Surface("nvim", WINDOW, FRONT, ENTRY), reply=None)
    assert ctl.main(["hotkey"]) == 1
    assert sent == []
    assert "did not answer" in capsys.readouterr().out
    assert notes == [("voice-typing: nvim is focused but did not answer (busy, or its voice-typing client is not loaded)",
                      ctl._HOTKEY_HINTS["did not answer"], "critical")]


def test_nvim_refusal_is_exit_1_without_toggle(monkeypatch, capsys):
    sent, _, notes = _wired(monkeypatch, focus.Surface("nvim", WINDOW, FRONT, ENTRY),
                     reply="refused: unsupported_mode")
    assert ctl.main(["hotkey"]) == 1
    assert sent == []
    assert notes[0][1] == ctl._HOTKEY_HINTS["unsupported_mode"]


def test_nvim_without_its_client_is_named_not_blind_typed(monkeypatch, capsys):
    sent, _, notes = _wired(monkeypatch, focus.Surface("tmux", WINDOW, FRONT, None))
    assert ctl.main(["hotkey"]) == 1
    assert sent == []
    assert "no voice-typing client registered" in capsys.readouterr().out
    assert notes[0][1] == ctl._HOTKEY_HINTS["no voice-typing client registered"] and notes[0][2] == "critical"


def test_router_crash_degrades_to_toggle(monkeypatch, capsys):
    sent, _, notes = _wired(monkeypatch, None)

    def boom():
        raise RuntimeError("router")

    monkeypatch.setattr(focus, "resolve", boom)
    assert ctl.main(["hotkey"]) == 0
    assert sent == ["toggle"]
    assert "focus router failed" in capsys.readouterr().err
    assert notes[0][0] == "voice-typing: focus router failed"


def test_notify_is_best_effort(monkeypatch):
    monkeypatch.setattr(ctl.shutil, "which", lambda name: None)
    ctl._notify("x")  # no notify-send: a no-op
    monkeypatch.setattr(ctl.shutil, "which", lambda name: "/usr/bin/notify-send")
    seen = []
    monkeypatch.setattr(ctl.subprocess, "run", lambda argv, **kw: seen.append((argv, kw.get("timeout"))))
    ctl._notify("title", "body", urgency="critical")
    assert seen == [(["notify-send", "-a", "voice-typing", "-u", "critical", "title", "body"], 2)]

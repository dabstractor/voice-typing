"""`voicectl hotkey` — the global dictation key's dispatcher (client side).

    timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q

Hermetic: no socket, no nvim, no tmux. focus.resolve / focus.nvim_call are replaced, and the
control-socket transport is a recorder. Pins the contract the Hyprland binding relies on:
no nvim focused → EXACTLY `toggle`; a focused nvim answers for itself (its native session)
and the daemon socket is never opened; a focused nvim that cannot answer NEVER degrades to
keystrokes (words typed into Normal mode are commands) — it is an error, exit 1.
An AMBIGUOUS target (two tmux clients or two nvims under ONE terminal window) is refused the
same way — never a guessed editor, never the generic toggle.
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


# === BUG-003 / P1.M1.T3.S3: an ambiguous focus target is refused — never a guessed editor, never toggle ===


@pytest.mark.parametrize("surface, code", [
    (focus.Surface("ambiguous", WINDOW, None, None, detail="tmux"), "tmux"),
    (focus.Surface("ambiguous", WINDOW, None, None, detail="nvim"), "nvim"),
])
def test_ambiguous_focus_is_refused_not_toggled(monkeypatch, capsys, surface, code):
    sent, calls, notes = _wired(monkeypatch, surface)
    assert ctl.main(["hotkey"]) == 1
    assert sent == [] and calls == []                      # no toggle over the socket, no nvim was asked
    assert capsys.readouterr().out == f"voice-typing: {ctl._AMBIGUOUS_FOCUS[code]}\n"
    assert notes == [("voice-typing: " + ctl._AMBIGUOUS_FOCUS[code].removeprefix("error: "),
                      ctl._HOTKEY_HINTS["ambiguous focus"], "critical")]


def test_ambiguous_focus_messages_are_fixed_text_free_and_hintable():
    assert ctl._AMBIGUOUS_FOCUS == {
        "tmux": "error: ambiguous focus: several tmux clients share this window; "
                "focus exactly one (its own window) or use plain toggle",
        "nvim": "error: ambiguous focus: several nvim processes share this window; "
                "focus exactly one (its own window) or use plain toggle only in Insert mode",
    }
    for msg in (*ctl._AMBIGUOUS_FOCUS.values(), ctl._AMBIGUOUS_FOCUS_DEFAULT):
        assert msg.startswith("error: ") and "ambiguous focus" in msg   # main()'s two substring rules
        assert not any(ch in msg for ch in "%$")                       # no pane id / pid formatting
    assert "ambiguous focus" in ctl._HOTKEY_HINTS


def test_ambiguous_focus_with_unknown_detail_still_refuses(monkeypatch, capsys):
    sent, calls, notes = _wired(monkeypatch, focus.Surface("ambiguous", WINDOW, None, None, detail=None))
    assert ctl.main(["hotkey"]) == 1 and sent == [] and calls == []
    assert f"voice-typing: {ctl._AMBIGUOUS_FOCUS_DEFAULT}\n" == capsys.readouterr().out
    assert notes[0][1] == ctl._HOTKEY_HINTS["ambiguous focus"] and notes[0][2] == "critical"


def test_router_refusals_are_not_labelled_as_nvim_replies(monkeypatch, capsys):
    """nvim's own reply keeps the 'nvim:' label; an 'error:' produced by the router is not nvim's doing."""
    _wired(monkeypatch, focus.Surface("nvim", WINDOW, FRONT, ENTRY))
    assert ctl.main(["hotkey"]) == 0 and "voice-typing: nvim: start\n" in capsys.readouterr().out
    _wired(monkeypatch, focus.Surface("nvim", WINDOW, FRONT, ENTRY), reply=None)
    assert ctl.main(["hotkey"]) == 1 and "nvim:" not in capsys.readouterr().out   # "did not answer": router-side


# === BUG-007 / P1.M1.T4.S2: a socket-less nvim (bare terminal/GUI/wrapper) is REFUSED with the
# existing 'no voice-typing client registered' hint — never the generic toggle. ===


def test_socketless_nvim_is_refused_with_hint_not_blind_toggled(monkeypatch, capsys):
    surface = focus.Surface("nvim-unreachable", WINDOW, None, None, detail="no socket")
    sent, calls, notes = _wired(monkeypatch, surface)
    assert ctl.main(["hotkey"]) == 1
    assert sent == [] and calls == []          # no toggle, no nvim call
    out = capsys.readouterr().out
    assert "no voice-typing client registered" in out and "blind keystroke toggle refused" in out
    # _wired (:33) captures _notify as (summary, body, urgency): the key substring is in the SUMMARY,
    # the body IS the hint value, the urgency is critical (the :93 template form).
    assert len(notes) == 1 and "no voice-typing client registered" in notes[0][0]
    assert notes[0][1] == ctl._HOTKEY_HINTS["no voice-typing client registered"]
    assert notes[0][2] == "critical"


def test_generic_without_any_nvim_process_still_toggles(monkeypatch):
    sent, calls, _notes = _wired(monkeypatch, focus.Surface("generic", WINDOW, None, None))
    assert ctl.main(["hotkey"]) == 0 and sent == ["toggle"] and calls == []


# === BUG-008 / P1.M1.T5.S1: the hint says the ONE rule — Insert mode only (the refusal
# test above keys on the hint's KEY and cannot catch wording drift; this pins the TEXT). ===


def test_unsupported_mode_hint_says_insert_only():
    h = ctl._HOTKEY_HINTS["unsupported_mode"]
    assert "Insert mode only" in h and "Normal" not in h

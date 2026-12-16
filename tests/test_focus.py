"""Unit tests for voice_typing.focus — the focus router (hermetic: no hyprctl/tmux/nvim).

    timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q

Pins the three routing facts the typing router, the ASR seed probe and `voicectl hotkey`
depend on: (1) the tmux client is found by ANCESTRY under the focused window pid, never by
guessing a session; (2) `tmux capture-pane` is cut at the pane cursor, newest ≤ 4 KiB on a
UTF-8 boundary; (3) nvim wins by pane TTY, then by process ancestry, else tmux, else generic.
"""
from __future__ import annotations

import os
import subprocess

import pytest

from voice_typing import focus

FRONT = focus.TmuxFront(4009648, "main", "%12", "/dev/pts/5", "zsh", 3, 9)


def _clients(monkeypatch, text):
    monkeypatch.setattr(focus, "_run", lambda cmd, **kw: text if cmd[1] == "list-clients" else None)


def test_tmux_clients_one_call_carries_the_active_pane(monkeypatch):
    _clients(monkeypatch, "4009648\t/dev/pts/50\tmain\t%1497\t/dev/pts/91\tpi\t0\t70\n"
                          "garbage\n7\tx\n")
    assert focus.tmux_clients() == [focus.TmuxFront(4009648, "main", "%1497", "/dev/pts/91", "pi", 0, 70)]


def test_no_tmux_server_means_no_clients(monkeypatch):
    _clients(monkeypatch, None)
    assert focus.tmux_clients() == []


def test_focused_tmux_is_the_client_under_the_window_pid(monkeypatch):
    # window pid 4009566 = the terminal; the tmux client 4009648 is its CHILD.
    parents = {4009648: 4009566, 4009566: 3834070, 5000: 7}
    monkeypatch.setattr(focus, "_ppid", lambda pid: parents.get(pid, 0))
    fronts = [focus.TmuxFront(5000, "other", "%9", "/dev/pts/9", "zsh", 0, 0), FRONT]
    assert focus.focused_tmux({"pid": 4009566, "class": "Alacritty"}, fronts) is FRONT
    assert focus.focused_tmux({"pid": 3834070, "class": "Alacritty"}, fronts) is FRONT  # ancestor
    assert focus.focused_tmux({"pid": 999999, "class": "firefox"}, fronts) is None     # not tmux
    monkeypatch.setattr(focus, "focused_window", lambda: None)
    assert focus.focused_tmux(None, fronts) is None  # no compositor answer


def test_is_descendant_on_the_real_proc_tree():
    me, parent = os.getpid(), os.getppid()
    assert focus.is_descendant(me, parent)
    assert focus.is_descendant(me, me)
    assert focus.is_descendant(me, 1)
    assert not focus.is_descendant(me, 2)


def test_capture_pane_is_cut_at_the_caret(monkeypatch):
    screen = "earlier output line\n$ echo done\n$ git comm\n\n\n"
    monkeypatch.setattr(focus, "_run", lambda cmd, **kw: screen)
    # cursor on row 2 ("$ git comm"), column 9 → "$ git co" is the newest text.
    front = focus.TmuxFront(1, "s", "%1", None, "zsh", 9, 2)
    assert focus.tmux_text_before_caret(front) == "earlier output line\n$ echo done\n$ git com"


def test_capture_pane_off_screen_cursor_or_failure_is_empty(monkeypatch):
    monkeypatch.setattr(focus, "_run", lambda cmd, **kw: "a\nb\n")
    assert focus.tmux_text_before_caret(front_at(0, 5)) == ""  # cursor row beyond the capture
    monkeypatch.setattr(focus, "_run", lambda cmd, **kw: None)
    assert focus.tmux_text_before_caret(front_at(0, 0)) == ""


def test_capture_pane_keeps_the_newest_bytes_on_a_utf8_boundary(monkeypatch):
    monkeypatch.setattr(focus, "_run", lambda cmd, **kw: "é" * 10 + "\n")
    text = focus.tmux_text_before_caret(front_at(10, 0), max_bytes=7)  # é = 2 bytes
    assert text == "é" * 3  # 7 bytes → 3 whole code points, the partial lead byte dropped


def front_at(x, y):
    return focus.TmuxFront(1, "s", "%1", None, "zsh", x, y)


def test_capture_pane_argv_has_no_join(monkeypatch):
    """BUG-002: capture-pane WITHOUT -J — the joined output can have FEWER rows than the
    screen, so #{cursor_y} would index the wrong row. Physical rows only."""
    seen: list[list[str]] = []
    monkeypatch.setattr(focus, "_run", lambda cmd, **kw: seen.append(cmd) or "x\n")
    focus.tmux_text_before_caret(front_at(0, 0))
    assert seen == [["tmux", "capture-pane", "-p", "-t", "%1"]]
    assert "-J" not in seen[0]


def test_wrapped_line_and_caret_on_last_row_exclude_ghost_text(monkeypatch):
    """BUG-002 repro: a wrapped line above the caret (its continuation is its OWN physical
    row) + a zsh autosuggestion ghost after the caret. Physical-row indexing keeps every
    head row exact and the cell cut excludes the ghost; nothing below the caret appears."""
    row0 = "LONG " + "x" * 49          # the wrapped line's physical first row
    row1 = "y" * 20                    # its continuation — its OWN physical row
    row2 = "$ echo done"
    row3 = "$ W_CARET| ghost"          # caret row; '|' is col 9 → excluded
    monkeypatch.setattr(focus, "_run", lambda cmd, **kw: "\n".join([row0, row1, row2, row3]))
    result = focus.tmux_text_before_caret(front_at(9, 3))
    assert result == "\n".join([row0, row1, row2, "$ W_CARET"])
    assert result.endswith("$ W_CARET")
    assert "ghost" not in result       # text AFTER the caret never leaks into the seed


def test_cjk_row_cuts_by_cells(monkeypatch):
    """tmux's cursor_x is a CELL column: a CJK char is 2 cells, so a codepoint slice is
    wrong by one per wide char. A char STARTING before the caret is included even when it
    STRADDLES the caret column; anything starting at/after it is excluded."""
    monkeypatch.setattr(focus, "_run", lambda cmd, **kw: "\u65e5\u672c\u8a9eabc\n")
    assert focus.tmux_text_before_caret(front_at(6, 0)) == "\u65e5\u672c\u8a9e"  # 語 straddles 4-5
    assert focus.tmux_text_before_caret(front_at(4, 0)) == "\u65e5\u672c"
    assert focus.tmux_text_before_caret(front_at(5, 0)) == "\u65e5\u672c\u8a9e"  # straddle included
    # emoji (EAW W = 2 cells) through the public path:
    monkeypatch.setattr(focus, "_run", lambda cmd, **kw: "\U0001f40d x\n")
    assert focus.tmux_text_before_caret(front_at(2, 0)) == "\U0001f40d"
    assert focus.tmux_text_before_caret(front_at(4, 0)) == "\U0001f40d x"


def test_combining_and_format_chars_attach():
    """Width-0 chars (combining marks, ZWJ/Cf) attach to the base they follow — never
    widen, never break a cluster; a LEADING 0-width char (empty out) is not emitted."""
    assert focus._cells_prefix("e\u0301x", 1) == "e\u0301"   # combining acute rides 'e'
    assert focus._cells_prefix("a\u200db", 1) == "a\u200d"   # ZWJ is Cf: attaches to its base
    assert focus._cells_prefix("a\u200db", 2) == "a\u200db"
    assert focus._cells_prefix("\u0301x", 0) == ""            # nothing emitted yet → nothing
    # a ZWJ family sequence stays intact (bases never split from their joiners):
    family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"      # 👨‍👩‍👧
    # x=4: 👧 starts AT col 4 → excluded; the trailing ZWJ stays because its base 👩 (col 2)
    # was included — a 0-width char attaches to whatever base was emitted (CRITICAL #2):
    assert focus._cells_prefix(family, 4) == "\U0001f468\u200d\U0001f469\u200d"
    assert focus._cells_prefix(family, 6) == family


def test_tab_advances_to_next_multiple_of_8(monkeypatch):
    """Tab width is COLUMN-DEPENDENT: 8 - (col % 8) — col 1 → 7 (lands on 8), col 0 → 8."""
    assert focus._cells_prefix("a\tb", 8) == "a\t"   # a(col0) + tab(col1, w7) → col 8
    assert focus._cells_prefix("a\tb", 1) == "a"     # caret at col 1: the tab is excluded
    monkeypatch.setattr(focus, "_run", lambda cmd, **kw: "a\tb\n")
    # through the PUBLIC function the caret row is rstripped, so the trailing tab drops:
    assert focus.tmux_text_before_caret(front_at(8, 0)) == "a"
    assert focus.tmux_text_before_caret(front_at(9, 0)) == "a\tb"


def test_resolve_nvim_by_pane_tty_then_tmux_then_ancestry_then_generic(monkeypatch):
    """Neovim 0.12's editor core is `nvim --embed`, setsid'ed (never a tty's foreground
    group): inside tmux the pane TTY alone identifies it, by design."""
    window = {"pid": 4009566, "class": "Alacritty"}
    pane = focus.TmuxFront(4009648, "main", "%3", "/dev/pts/7", "nvim", 0, 0)
    shell = focus.TmuxFront(4009648, "main", "%4", "/dev/pts/8", "zsh", 0, 0)
    core = {"pid": 2950857, "tty": "/dev/pts/7", "server": "/run/user/1000/voice-typing/nvim/2950857.sock"}
    other = {"pid": 935061, "tty": "/dev/pts/168", "server": "x"}
    monkeypatch.setattr(focus, "focused_window", lambda: window)
    monkeypatch.setattr(focus, "_ppid", lambda pid: {4009648: 4009566, 935061: 4009566}.get(pid, 0))
    monkeypatch.setattr(focus, "in_foreground", lambda pid: False)  # the real stat of every core

    monkeypatch.setattr(focus, "tmux_clients", lambda: [pane])
    s = focus.resolve(servers=[other, core])
    assert (s.kind, s.tmux, s.nvim) == ("nvim", pane, core)

    monkeypatch.setattr(focus, "tmux_clients", lambda: [shell])  # a shell owns the pane
    s = focus.resolve(servers=[other, core])
    assert (s.kind, s.tmux, s.nvim) == ("tmux", shell, None)

    monkeypatch.setattr(focus, "tmux_clients", lambda: [])  # a bare terminal hosting nvim
    assert focus.resolve(servers=[other, core]).nvim is other  # newest pid among descendants
    assert focus.resolve(servers=[]).kind == "generic"

    monkeypatch.setattr(focus, "focused_window", lambda: None)
    assert focus.resolve(servers=[other]).kind == "generic"


def test_nvim_servers_are_live_nvim_pids_with_a_convention_socket(tmp_path):
    """No registry file: a listdir of <runtime>/voice-typing/nvim + a per-pid comm/tty read."""
    reg = tmp_path / "voice-typing" / "nvim"
    reg.mkdir(parents=True)
    for name in ("276460.sock", "400.json", "notes.txt", "abc.sock", "935061.sock", "777.sock"):
        (reg / name).write_text("")
    comm = {276460: ("nvim", "/dev/pts/30"), 935061: ("nvim", None), 777: ("kitty", "/dev/pts/1")}
    servers = focus.nvim_servers(str(tmp_path), procs=lambda pid: comm[pid])
    assert servers == [{"pid": 276460, "tty": "/dev/pts/30", "server": str(reg / "276460.sock")},
                       {"pid": 935061, "tty": None, "server": str(reg / "935061.sock")}]

    def dead(pid):  # the process behind a leftover socket is gone
        raise OSError("no such process")

    assert focus.nvim_servers(str(tmp_path), procs=dead) == []
    assert focus.nvim_servers(str(tmp_path / "missing")) == []
    assert focus.nvim_server_path(276460, str(tmp_path)) == str(reg / "276460.sock")
    assert focus.nvim_server_path(1, "") == ""


def test_nvim_tty_reads_the_controlling_terminal():
    me = os.getpid()
    tty = focus.nvim_tty(me)  # whatever this test process owns: a pty, or a pipe → None
    assert tty is None or tty.startswith("/dev/")
    assert focus.nvim_tty(2147483646) is None  # no such pid


def test_nvim_call_is_a_bounded_rpc(monkeypatch):
    seen = []
    monkeypatch.setattr(focus, "_run", lambda cmd, **kw: seen.append((cmd, kw)) or '"start"\n')
    assert focus.nvim_call({"server": "/x.sock"}, "require('voice_typing').hotkey()") == '"start"'
    assert seen[0][0] == ["nvim", "--clean", "--server", "/x.sock", "--remote-expr",
                          "require('voice_typing').hotkey()"]
    assert seen[0][1]["timeout"] == focus._TIMEOUT_NVIM_RPC_S
    assert focus.nvim_call({"pid": 1}, "1 + 1") is None  # no server address → no spawn


def test_run_swallows_every_failure(monkeypatch):
    def boom(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="tmux", timeout=1)
    monkeypatch.setattr(focus.subprocess, "run", boom)
    assert focus._run(["tmux", "list-clients"], timeout=1) is None


@pytest.mark.parametrize("text,n,expected", [
    ("abc", 10, "abc"), ("abcdef", 3, "def"), ("ééé", 4, "éé"),
])
def test_tail_bytes(text, n, expected):
    assert focus.tail_bytes(text, n) == expected


def test_stale_instance_signature_retries_the_newest_instance(monkeypatch, tmp_path):
    """A daemon/shell outlives a Hyprland restart: its inherited signature is dead, the newest
    instance directory is the live one — the second hyprctl call targets it explicitly."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "old")
    (tmp_path / "hypr" / "old").mkdir(parents=True)
    (tmp_path / "hypr" / "new").mkdir()
    os.utime(tmp_path / "hypr" / "old", (0, 0))
    calls = []

    def run(cmd, **kw):
        calls.append(kw["env"]["HYPRLAND_INSTANCE_SIGNATURE"] if kw.get("env") else "inherited")
        return None if len(calls) == 1 else '{"pid": 4009566, "class": "Alacritty"}'

    monkeypatch.setattr(focus, "_run", run)
    assert focus.focused_window() == {"pid": 4009566, "class": "Alacritty"}
    assert calls == ["inherited", "new"]
    # No other instance to fall back to: one call, None.
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "new")
    calls.clear()
    assert focus.focused_window() is None and calls == ["inherited"]


def test_in_foreground_is_the_tty_foreground_process_group(monkeypatch):
    """The editor the user sees owns the tty's FOREGROUND group (tpgid == pgrp > 0). A plugin's
    `nvim --embed` child is setsid'ed: tty_nr 0, tpgid -1 — same stdin pty, never foreground."""
    stats = {2600347: (2600347, 34862, 2600347), 2600349: (2600349, 0, -1), 7: (7, 5, 99)}
    monkeypatch.setattr(focus, "_stat_fields", lambda pid: stats.get(pid))
    assert focus.in_foreground(2600347)          # the TUI nvim: foreground job of its terminal
    assert not focus.in_foreground(2600349)      # the --embed helper: no controlling terminal
    assert not focus.in_foreground(7)            # a background job group (tpgid is another group)
    assert not focus.in_foreground(1)            # no /proc entry → unknown, not foreground


def test_real_proc_stat_fields_shape():
    me = os.getpid()
    fields = focus._stat_fields(me)  # (pgrp, tty_nr, tpgid) — three ints, pgrp > 0
    assert isinstance(fields, tuple) and len(fields) == 3 and fields[0] > 0
    assert focus._stat_fields(2147483647) is None

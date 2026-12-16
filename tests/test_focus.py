"""Unit tests for voice_typing.focus — the focus router (hermetic: no hyprctl/tmux/nvim).

    timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q

Pins the three routing facts the typing router, the ASR seed probe and `voicectl hotkey`
depend on: (1) the tmux client is found by ANCESTRY under the focused window pid, never by
guessing a session; (2) `tmux capture-pane` is cut at the pane cursor, newest ≤ 4 KiB on a
UTF-8 boundary; (3) nvim wins by pane TTY, then by process ancestry, else tmux, else generic.

EXCEPTION (P1.M1.T2.S2, at the END of this file): two tests drive the REAL tmux against a
PRIVATE server (`-L vt-seed-test -f /dev/null`) pinned by the TMUX env var — the pure unit
tests fake `_run`, so they prove the arithmetic but not that `capture-pane` without `-J`
yields physical rows whose index `cursor_y` is the caret's row on a live server. They skip
cleanly without tmux and can never reach the user's default server (tripwire-asserted).
See the banner at the bottom of the file.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
import unicodedata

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
    monkeypatch.setattr(focus, "nvim_processes", lambda pid: [])  # BUG-003: no real-/proc sweep in a unit test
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


# ===========================================================================
# P1.M1.T2.S2 — private tmux server (real capture-pane; pinned TMUX env)
# ---------------------------------------------------------------------------
# Proves P1.M1.T2.S1's physical-row / display-cell cut on a REAL tmux, which the faked `_run`
# unit tests above cannot. The pane runs `cat` (literal echo, stable cursor — a detached
# readline pane emits raw escapes and reports the cursor mid-repaint). Every BARE `tmux` the
# code under test runs inherits this process env, so `TMUX=<sock>,<pid>,0` pins it to the
# PRIVATE server; unpinned it reaches the machine's REAL default server (tripwire-asserted).
# No row/column is hard-coded: every expectation is a relationship READ from tmux.
# ===========================================================================
_SOCK_NAME = "vt-seed-test"

# A pane whose FIRST row is filler and whose caret row is `日本語abc` with the caret three
# cells back — i.e. `abc` sits to the RIGHT of the caret (6 cells of 日本語 before it).
# Positioned by OUTPUT (printf, then cursor-left 3), never by typing or by cursor KEYS: an
# output escape is consumed by the terminal emulator, whereas `send-keys Left` would be echoed
# by cat as a raw byte. Text after the caret on the caret row is what makes the cell cut
# distinguishable from a codepoint slice (see the test's docstring).
_CARET_ROW_PANE = (
    "bash --noprofile --norc -c 'printf \"LINE-ABOVE\\n"
    "日本語abc\\033[3D\"; exec cat'"
)


def _cell_width(s: str) -> int:
    """Display width in screen cells (East Asian Wide/Fullwidth = 2) — what tmux counts."""
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)


@pytest.fixture
def private_tmux(monkeypatch):
    """Factory yielding `start(pane_cmd) -> run(*args) -> str` over a PRIVATE tmux server.

    A factory rather than a bare runner because the two tests need DIFFERENT pane contents,
    and the cell-cut discriminator needs text pre-seeded to the RIGHT of the caret. `run`
    prepends ['timeout', '20', 'tmux', '-L', _SOCK_NAME]; the function under test is reached
    through the BARE form, pinned by TMUX. Teardown ALWAYS runs (C-d, then an idempotent
    kill-server): C-d alone is NOT sufficient — with input pending, the first C-d flushes the
    partial line instead of EOF-ing cat, verified to leave the server and its socket alive.
    """
    if shutil.which("tmux") is None:
        pytest.skip("tmux not installed")
    sock = f"/tmp/tmux-{os.getuid()}/{_SOCK_NAME}"

    def start(pane_cmd: str):
        def run(*args: str) -> str:
            cmd = ["timeout", "20", "tmux", "-L", _SOCK_NAME, *args]
            return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout

        # A server left over from an earlier test would SILENTLY cross-talk (verified: a second
        # `new-session` on a live server keeps `%0` pointing at the FIRST pane) — refuse, never
        # reuse.
        if subprocess.run(["timeout", "20", "tmux", "-L", _SOCK_NAME, "list-sessions"],
                          capture_output=True).returncode == 0:
            raise RuntimeError(f"a tmux server is already running on the private {_SOCK_NAME!r}")
        # `-f /dev/null` MUST precede the command: otherwise the private server sources the
        # user's REAL ~/.tmux.conf (present on this machine) — a remain-on-exit / binding /
        # default-terminal there changes echo, cursor or teardown behaviour (not hermetic).
        run("-f", "/dev/null", "new-session", "-d", "-x", "40", "-y", "12", pane_cmd)
        pid = run("display-message", "-p", "#{pid}").strip()
        monkeypatch.delenv("TMUX", raising=False)  # pytest may itself run inside tmux
        monkeypatch.setenv("TMUX", f"{sock},{pid},0")
        bare = subprocess.run(
            ["timeout", "20", "tmux", "display-message", "-p", "#{socket_path}"],
            check=True, capture_output=True, text=True).stdout.strip()
        assert bare == sock, f"bare tmux reached {bare!r}, expected the private {sock!r}"
        return run

    try:
        yield start
    finally:
        for args in (["send-keys", "-t", "%0", "C-d"], ["kill-server"]):
            subprocess.run(["timeout", "20", "tmux", "-L", _SOCK_NAME, *args],
                           capture_output=True)  # idempotent; nonzero swallowed
        # tmux 3.8 LEAVES A STALE SOCKET INODE behind once the server exits (verified on all
        # three paths: natural C-d EOF, kill-server, and both — the server is gone but the file
        # remains), so "no private socket survives" needs the unlink to be literally true.
        # GUARDED: only unlink after the server is confirmed dead, and only ever this fixture's
        # own private path — a live server's socket must never be removed out from under it.
        for _ in range(20):
            if subprocess.run(["timeout", "20", "tmux", "-L", _SOCK_NAME, "list-sessions"],
                              capture_output=True).returncode != 0:
                break
            time.sleep(0.05)
        else:  # still alive after 1 s — leave the socket alone rather than orphan a server
            return
        try:
            os.unlink(sock)
        except FileNotFoundError:
            pass  # tmux already removed it


def _stable_cursor(run, *, budget: float = 2.0) -> tuple[int, int]:
    """Poll until two consecutive cursor reads agree (a single read can land mid-render)."""

    def read() -> tuple[int, int]:
        cx, cy = run("display-message", "-p", "-t", "%0", "#{cursor_x} #{cursor_y}").split()
        return int(cx), int(cy)

    deadline = time.monotonic() + budget
    prev = read()
    while True:
        time.sleep(0.05)
        cur = read()
        if cur == prev:
            return cur
        prev = cur
        if time.monotonic() > deadline:
            raise AssertionError(f"cursor never stabilized: {cur}")


def _type(run, text: str, *, enter: bool = False) -> None:
    run("send-keys", "-l", "-t", "%0", text)
    if enter:
        run("send-keys", "-t", "%0", "Enter")


def _seed(run) -> tuple[str, int, int]:
    """The production seed call against the private server + the cursor it was cut at."""
    cx, cy = _stable_cursor(run)
    front = focus.TmuxFront(client_pid=0, session="0", pane_id="%0", tty=None,
                            command="cat", cursor_x=cx, cursor_y=cy)
    return focus.tmux_text_before_caret(front), cx, cy


def test_private_tmux_wrapped_line_cuts_at_the_caret(private_tmux):
    """BUG-002 on a real tmux: a WRAPPED line (two PHYSICAL rows) and a CJK row above the caret
    must not shift the cut — `capture-pane -J` joined wrapped rows, so every row below a wrap
    was misindexed by the physical `#{cursor_y}` and whole rows at/below the caret leaked in.

    Relationships only, read from tmux: the seed has exactly `cursor_y + 1` rows (the
    `cursor_y` physical rows above the caret PLUS the caret row — S1's kept list is
    `rows[:cursor_y]` + the caret-row prefix, so a `-J` collapse leaves it one row SHORT); its
    last line is the typed caret-row prefix with display width == `cursor_x`. (In a `cat` pane
    an Enter-terminated line is echoed TWICE — tty ECHO plus cat's write-back — while the final
    unterminated caret row appears once; the exact layout is irrelevant because nothing here is
    a literal coordinate.)
    """
    run = private_tmux('bash --noprofile --norc -c "cat"')
    _type(run, "LONG-" + "x" * 49, enter=True)  # 54 cells in a 40-col pane -> wraps to 2 rows
    _type(run, "日本語abc", enter=True)          # 9 cells; ends in the `abc` tail
    _type(run, "日本")                          # the CARET ROW (4 cells), typed LAST
    seed, cx, cy = _seed(run)
    rows = seed.split("\n")
    assert len(rows) == cy + 1, f"seed rows {len(rows)} != cursor_y + 1 ({cy + 1}): {rows!r}"
    assert rows[-1] == "日本", f"caret row must be the typed prefix: {rows[-1]!r}"
    assert _cell_width(rows[-1]) == cx, f"caret-row width {_cell_width(rows[-1])} != cursor_x {cx}"
    assert "abc" not in rows[-1], "the CJK row above leaked its tail into the caret row"
    assert "日本語abc" in seed, "rows above the caret must be kept whole (positive control)"
    # ONE typed line spans TWO distinct physical rows: row 0 starts `LONG-` and the x-run
    # continuation is a SEPARATE row above the caret (a `-J` collapse would merge them).
    assert rows[0].startswith("LONG-"), rows
    assert any(r.startswith("x" * 14) for r in rows[1:cy]), rows


def test_private_tmux_cjk_caret_row_cuts_by_cells(private_tmux):
    """`cursor_x` is a CELL column, not a codepoint index: the caret row `日本語abc` with the
    caret at cell 6 cuts to `日本語` — display width 6 == `cursor_x` — while a codepoint slice
    `row[:cursor_x]` returns `日本語abc` (6 codepoints, 12 cells), over-cutting past the caret.

    The caret row is pre-seeded by OUTPUT (printf, then cursor-left 3) so NON-BLANK TEXT SITS
    AFTER the caret. That is what makes this a discriminator: with the caret at the END of a
    typed row (the typing-order recipe) the caret row holds only the typed text plus tmux's
    blank padding, and a codepoint slice rstrips to the SAME string as the cell cut — the test
    could not fail. Here a codepoint cut is caught three independent ways: width, length, and
    the leaked `abc`.
    """
    run = private_tmux(_CARET_ROW_PANE)
    seed, cx, cy = _seed(run)
    rows = seed.split("\n")
    assert len(rows) == cy + 1, f"seed rows {len(rows)} != cursor_y + 1 ({cy + 1}): {rows!r}"
    assert rows[-1] == "日本語", f"cell cut must stop at the caret: {rows[-1]!r}"
    assert _cell_width(rows[-1]) == cx, f"caret-row width {_cell_width(rows[-1])} != cursor_x {cx}"
    assert len(rows[-1]) < cx, (
        f"a codepoint slice row[:{cx}] would return {rows[-1]!r} "
        f"({len(rows[-1])} codepoints), not the {cx}-cell prefix"
    )
    assert "abc" not in rows[-1], "text after the caret leaked into the seed"
    assert "LINE-ABOVE" in seed, "rows above the caret must be kept whole (positive control)"


# === BUG-003 / P1.M1.T3.S1: refuse an ambiguous tmux/nvim target under ONE window pid ============


def _fake_proc(root, *rows):
    """rows = (pid, comm, ppid); writes <root>/<pid>/stat exactly like /proc (comm may have spaces/parens)."""
    for pid, comm, ppid in rows:
        d = root / str(pid); d.mkdir()
        (d / "stat").write_text(f"{pid} ({comm}) S {ppid} 0 0 0\n", encoding="ascii")


def test_descendants_bfs_over_a_fake_proc_root(tmp_path, monkeypatch):
    _fake_proc(tmp_path, (100, "kitty", 1), (200, "tmux", 100), (300, "zsh", 100),
               (201, "nvim (x)", 200), (202, "nvim", 200), (301, "bash", 300), (999, "unrelated", 1))
    (tmp_path / "cpuinfo").write_text("junk")                       # non-numeric entry: skipped
    (tmp_path / "777").mkdir(); (tmp_path / "777" / "stat").write_text("garbage")  # unparseable: skipped
    monkeypatch.setattr(focus, "PROC_ROOT", str(tmp_path))
    assert focus.descendants(100) == {200, 300, 201, 202, 301}
    assert focus.descendants(200) == {201, 202}
    assert focus.descendants(999) == set() and focus.descendants(12345) == set()
    assert focus.descendants(100, max_procs=1) == set()          # bounded: one stat read, no raise
    assert len(focus.descendants(100, max_procs=3)) <= 3


def test_tmux_focus_none_single_ambiguous(monkeypatch):
    parents = {4009648: 4009566, 4009649: 4009566, 5000: 7}
    monkeypatch.setattr(focus, "_ppid", lambda pid: parents.get(pid, 0))
    a = focus.TmuxFront(4009648, "main", "%3", "/dev/pts/7", "zsh", 0, 0)
    b = focus.TmuxFront(4009649, "other", "%4", "/dev/pts/8", "zsh", 0, 0)
    other = focus.TmuxFront(5000, "x", "%9", "/dev/pts/9", "zsh", 0, 0)
    w = {"pid": 4009566, "class": "Alacritty"}
    assert focus.tmux_focus(w, [a, b]) == ("ambiguous", None)     # two splits, ONE pid: refuse
    assert focus.focused_tmux(w, [a, b]) is None
    assert focus.tmux_focus(w, [a, other]) == ("single", a) and focus.focused_tmux(w, [a, other]) is a
    assert focus.tmux_focus(w, [other]) == ("none", None)
    monkeypatch.setattr(focus, "focused_window", lambda: None)
    assert focus.tmux_focus() == ("none", None) and focus.focused_tmux() is None


def test_nvim_processes_are_the_nvim_descendants(tmp_path, monkeypatch):
    _fake_proc(tmp_path, (100, "kitty", 1), (201, "nvim (x)", 100), (202, "nvim", 100), (301, "bash", 100))
    monkeypatch.setattr(focus, "PROC_ROOT", str(tmp_path))
    comms = {201: ("nvim (x)", "/dev/pts/7"), 301: ("bash", None)}
    def fake(pid):
        if pid == 202:
            raise OSError(202)                                   # died between the stat pass and the comm read
        return comms[pid]
    monkeypatch.setattr(focus, "_proc_comm_tty", fake)
    assert focus.nvim_processes(100) == [201]                    # sorted; dead skipped; non-nvim excluded


def test_resolve_refuses_ambiguous_targets(monkeypatch):
    w = {"pid": 4009566, "class": "Alacritty"}
    monkeypatch.setattr(focus, "focused_window", lambda: w)
    monkeypatch.setattr(focus, "_ppid", lambda pid: {4009648: 4009566, 4009649: 4009566}.get(pid, 0))
    a = focus.TmuxFront(4009648, "main", "%3", "/dev/pts/7", "nvim", 0, 0)
    b = focus.TmuxFront(4009649, "other", "%4", "/dev/pts/8", "zsh", 0, 0)
    core = {"pid": 2950857, "tty": "/dev/pts/7", "server": "x"}
    monkeypatch.setattr(focus, "tmux_clients", lambda: [a, b])
    s = focus.resolve(servers=[core])
    assert (s.kind, s.detail, s.tmux, s.nvim) == ("ambiguous", "tmux", None, None)  # even though a server matches pane a's tty
    monkeypatch.setattr(focus, "tmux_clients", lambda: [])
    monkeypatch.setattr(focus, "nvim_processes", lambda pid: [11, 22])
    monkeypatch.setattr(focus, "_is_nvim_core", lambda pid: False)  # two SEPARATE editors, not one 0.12 TUI+core
    s = focus.resolve(servers=[core])
    assert (s.kind, s.detail, s.nvim) == ("ambiguous", "nvim", None)                 # no server picked
    assert focus.Surface("generic", w, None, None).detail is None                   # default keeps constructors valid


def test_resolve_socket_less_nvim_is_unreachable_not_generic(monkeypatch):
    """BUG-007: an nvim that descends from the focused window but published NO socket (no
    plugin / pre-install / XDG unset / wrapper) is 'nvim-unreachable' — never 'generic' (which
    ctl would blind-toggle into). Only a window with NO nvim descendant is 'generic'."""
    w = {"pid": 4009566, "class": "Alacritty"}
    monkeypatch.setattr(focus, "focused_window", lambda: w)
    monkeypatch.setattr(focus, "tmux_clients", lambda: [])            # bare terminal / GUI
    monkeypatch.setattr(focus, "in_foreground", lambda pid: False)
    monkeypatch.setattr(focus, "is_descendant", lambda pid, anc: False)
    # (1) exactly one nvim process, no server -> unreachable, text-free detail code
    monkeypatch.setattr(focus, "nvim_processes", lambda pid: [777])
    monkeypatch.setattr(focus, "_is_nvim_core", lambda pid: False)  # an editor, not a core half
    s = focus.resolve(servers=[])
    assert (s.kind, s.detail, s.tmux, s.nvim) == ("nvim-unreachable", "no socket", None, None)
    assert s.window is w
    # (2) one nvim process WITH a published server -> still 'nvim' (the server leg wins)
    core = {"pid": 777, "tty": "/dev/pts/7", "server": "x"}
    monkeypatch.setattr(focus, "is_descendant", lambda pid, anc: pid == 777)
    s = focus.resolve(servers=[core])
    assert (s.kind, s.nvim) == ("nvim", core)
    # (3) no nvim process at all -> 'generic' (a plain shell)
    monkeypatch.setattr(focus, "nvim_processes", lambda pid: [])
    assert focus.resolve(servers=[]).kind == "generic"
    # (4) >1 nvim process -> 'ambiguous' still wins over everything (BUG-003 precedence kept)
    monkeypatch.setattr(focus, "nvim_processes", lambda pid: [11, 22])
    monkeypatch.setattr(focus, "_is_nvim_core", lambda pid: False)  # two SEPARATE editors
    s = focus.resolve(servers=[])
    assert (s.kind, s.detail) == ("ambiguous", "nvim")


# ===========================================================================
# Round-004 BUG-001: Neovim 0.12 runs ONE editor as TWO `nvim` processes — the
# foreground TUI plus a setsid'ed `nvim --embed` core child (verified live on the
# pinned v0.12.6: the core's ppid IS the TUI, tty_nr 0 / tpgid -1, fd0 the SAME
# pty, and the CORE publishes $XDG_RUNTIME_DIR/voice-typing/nvim/<core pid>.sock).
# resolve() must count EDITORS, not processes: the round-003 process count called
# exactly ONE editor "ambiguous focus: several nvim processes share this window".
# The real-binary journey (pty + plugin + socket) lives in
# tests/test_native_editor_journeys.py::test_neovim_hotkey_focus_journey.
# ===========================================================================


def _wire_012_editor(monkeypatch, window_pid: int, tui: int, core: int):
    """Wire the pinned 0.12 two-process editor model into resolve()'s seams:
    window pid → TUI `nvim` → `nvim --embed` core (setsid'ed: never foreground)."""
    monkeypatch.setattr(focus, "focused_window",
                        lambda: {"pid": window_pid, "class": "Alacritty"})
    monkeypatch.setattr(focus, "tmux_clients", lambda: [])  # bare terminal / GUI
    monkeypatch.setattr(focus, "nvim_processes",
                        lambda pid: [tui, core])             # BOTH halves descend
    monkeypatch.setattr(focus, "is_descendant", lambda pid, anc: pid in (tui, core))
    monkeypatch.setattr(focus, "in_foreground", lambda pid: False)  # the core: no controlling tty
    cmdlines = {tui: ["nvim", "--clean", "-u", "NONE"],
                core: ["nvim", "--embed", "--clean", "-u", "NONE"]}
    monkeypatch.setattr(focus, "_proc_cmdline", lambda pid: cmdlines.get(pid))
    monkeypatch.setattr(focus, "_ppid", lambda pid: {core: tui, tui: window_pid}.get(pid, 0))
    comms = {tui: ("nvim", "/dev/pts/7"), core: ("nvim", "/dev/pts/7")}  # SAME pty as fd0

    def fake_comm(pid):
        if pid not in comms:
            raise OSError(pid)  # dead / unrelated pid: unreadable
        return comms[pid]

    monkeypatch.setattr(focus, "_proc_comm_tty", fake_comm)


def test_resolve_one_nvim_012_editor_resolves_to_its_core_socket(monkeypatch):
    """THE round-003 regression's control: ONE real 0.12 editor (TUI + --embed core, core
    publishing the socket) under the focused window pid resolves to 'nvim' — never
    'ambiguous'. The core is the RPC target (it holds the editor state + the plugin)."""
    _wire_012_editor(monkeypatch, 4009566, 846359, 846361)
    server = {"pid": 846361, "tty": None, "server": "/run/user/1000/voice-typing/nvim/846361.sock"}
    s = focus.resolve(servers=[server])
    assert (s.kind, s.nvim) == ("nvim", server)


def test_resolve_two_nvim_012_editors_are_still_ambiguous(monkeypatch):
    """TWO real editors in the splits of ONE window pid (each = TUI + core, four nvim
    processes): still 'ambiguous' — the refusal counts EDITORS, and these are two."""
    monkeypatch.setattr(focus, "focused_window",
                        lambda: {"pid": 4009566, "class": "Alacritty"})
    monkeypatch.setattr(focus, "tmux_clients", lambda: [])
    monkeypatch.setattr(focus, "nvim_processes", lambda pid: [846359, 846361, 846370, 846372])
    monkeypatch.setattr(focus, "is_descendant", lambda pid, anc: True)
    monkeypatch.setattr(focus, "in_foreground", lambda pid: False)
    cmdlines = {846359: ["nvim", "--clean"], 846361: ["nvim", "--embed"],
                846370: ["nvim", "--clean"], 846372: ["nvim", "--embed"]}
    monkeypatch.setattr(focus, "_proc_cmdline", lambda pid: cmdlines.get(pid))
    monkeypatch.setattr(focus, "_ppid",
                        lambda pid: {846361: 846359, 846372: 846370}.get(pid, 4009566))
    monkeypatch.setattr(focus, "_proc_comm_tty", lambda pid: ("nvim", "/dev/pts/7"))
    server = {"pid": 846361, "tty": None, "server": "/x/846361.sock"}
    s = focus.resolve(servers=[server])
    assert (s.kind, s.detail, s.nvim) == ("ambiguous", "nvim", None)  # refuse, never pick


def test_resolve_socketless_nvim_012_is_unreachable_not_ambiguous(monkeypatch):
    """Round-003 BUG-007's diagnosis survives the 0.12 structure: an editor whose plugin
    is ABSENT publishes NO socket → 'nvim-unreachable' ('no voice-typing client
    registered'), not 'ambiguous' — the round-004 report's distorted-diagnosis case."""
    _wire_012_editor(monkeypatch, 4009566, 846359, 846361)
    s = focus.resolve(servers=[])
    assert (s.kind, s.detail, s.nvim) == ("nvim-unreachable", "no socket", None)


def test_is_nvim_core_pairs_the_embed_child_with_its_nvim_parent(monkeypatch):
    """The pairing rule: `--embed` cmdline + nvim parent ⇒ the editor's core. A standalone
    `nvim --embed` (a script's embedded instance under a non-nvim parent) is NOT folded,
    and an unreadable pid is NEVER a core (a false core would hide a real second editor;
    a false non-core only over-counts — the safe ambiguity refusal)."""
    cmdlines = {201: ["nvim", "--clean"], 202: ["nvim", "--embed", "--clean"],
                203: ["nvim", "--embed"], 204: None}
    comms = {201: ("nvim", None), 202: ("nvim", None), 203: ("bash", None)}
    monkeypatch.setattr(focus, "_proc_cmdline", lambda pid: cmdlines.get(pid))
    monkeypatch.setattr(focus, "_ppid", lambda pid: {202: 201, 203: 100}.get(pid, 0))

    def fake_comm(pid):
        if pid not in comms:
            raise OSError(pid)
        return comms[pid]

    monkeypatch.setattr(focus, "_proc_comm_tty", fake_comm)
    assert focus._is_nvim_core(202)     # --embed under an nvim parent: the core half
    assert not focus._is_nvim_core(201)  # the TUI itself: no --embed
    assert not focus._is_nvim_core(203)  # --embed under a bash parent: not folded
    assert not focus._is_nvim_core(204)  # unreadable pid: never a core (safe direction)

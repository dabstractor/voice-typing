"""voice_typing.focus — the focus router: WHERE is the keyboard?

One question, three consumers. The typing router (`typing_backends` "auto"), the ASR
context seed probe (`VoiceTypingDaemon._focus_seed`) and the global-hotkey dispatcher
(`voicectl hotkey`) all need the same answer before dictation starts:

  1. focused_window()      — Hyprland's active window: its pid + class.
  2. focused_tmux(window)  — the tmux client running INSIDE that window and its active
                             pane. The gate is process ANCESTRY, never a session guess:
                             the window pid is the terminal emulator (alacritty), the tmux
                             client is its child. (The 2026-11-27 TmuxBackend tested
                             /proc/<window pid>/exe for "tmux" — always the emulator's
                             exe, so its tmux path never fired on a real desktop.)
                             tmux_focus() answers the three-state version (BUG-003):
                             'none' / 'single' (front set) / 'ambiguous' (>1 attached
                             client under ONE window pid — hyprctl reports one pid per
                             window, so ancestry cannot pick); focused_tmux() returns the
                             front ONLY when 'single' — None on ambiguity (never a guess).
  3. nvim_servers() + resolve() — the published nvim that owns the keyboard. A UI nvim
                             opens $XDG_RUNTIME_DIR/voice-typing/nvim/<pid>.sock
                             (integrations/neovim hotkey.lua; NO registry file). With a tmux
                             pane focused the match is the pane TTY (nvim's stdin is the
                             pane's pty); otherwise the nvim pid chain must run under the
                             focused window pid (terminal-direct and GUI nvim). resolve()
                             REFUSES when >1 tmux client OR >1 nvim EDITOR sits under the
                             one window pid (Surface kind 'ambiguous', BUG-003) instead of
                             guessing a target. Neovim 0.12 runs ONE editor as TWO `nvim`
                             processes — the foreground TUI plus a setsid'ed `nvim --embed`
                             core child — so resolve() counts EDITORS, not processes: an
                             `nvim --embed` process whose parent is nvim is its parent's
                             core, never a separate editor (BUG-001, round-004).

ZERO synthesized keystrokes and ZERO clipboard use: context comes from `tmux capture-pane`
cut at the pane cursor, never from select-all + copy.

Every helper is bounded (per-subprocess timeout) and NEVER raises; any failure (no
Hyprland, no tmux server, unreadable /proc, stale registry entry) degrades to None so the
caller keeps the generic wtype/ydotool route. PURE STDLIB.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import unicodedata
from dataclasses import dataclass
from typing import Callable

logger = logging.getLogger(__name__)

_TIMEOUT_HYPRCTL_S = 1.0
_TIMEOUT_TMUX_S = 1.5
_TIMEOUT_NVIM_RPC_S = 3.0
SEED_MAX_BYTES = 4096  # the adapters' IPC input bound (PRD §4.8.1 A); the daemon trims to the model budget

_TMUX_CLIENT_FMT = (
    "#{client_pid}\t#{client_tty}\t#{client_session}\t#{pane_id}\t#{pane_tty}"
    "\t#{pane_current_command}\t#{cursor_x}\t#{cursor_y}"
)

PROC_ROOT = "/proc"  # module constant, read at CALL time so tests can point it at a fake tree


def _run(cmd: list[str], *, input: str | None = None, timeout: float,
         env: "dict[str, str] | None" = None) -> str | None:
    """Bounded subprocess; None on ANY failure (caller falls back)."""
    try:
        return subprocess.run(
            cmd, check=True, capture_output=True, text=True, input=input, timeout=timeout, env=env
        ).stdout
    except Exception as exc:  # noqa: BLE001 — missing binary, timeout, nonzero exit: all "unknown"
        logger.debug("focus probe failed: %s (%s)", cmd[0], type(exc).__name__)
        return None


# ---------------------------------------------------------------------------
# 1. The focused window
# ---------------------------------------------------------------------------

def _newest_hypr_instance() -> str | None:
    """The most recently created instance under $XDG_RUNTIME_DIR/hypr, or None.

    hyprctl talks to $HYPRLAND_INSTANCE_SIGNATURE's instance. A long-lived process (the daemon,
    a shell, a tmux pane) inherits a signature that goes STALE the moment Hyprland restarts —
    every hyprctl call then fails and the router would silently degrade to "no window". The
    newest instance directory is the live one.
    """
    base = os.environ.get("XDG_RUNTIME_DIR") or ""
    hypr = os.path.join(base, "hypr")
    if not base or not os.path.isdir(hypr):
        return None
    try:
        return max(os.listdir(hypr), key=lambda n: os.stat(os.path.join(hypr, n)).st_mtime)
    except OSError:
        return None


def focused_window() -> dict | None:
    """Hyprland's active window as {"pid": int, "class": str}, or None."""
    cmd = ["hyprctl", "-j", "activewindow"]
    out = _run(cmd, timeout=_TIMEOUT_HYPRCTL_S)
    if not out:  # stale/absent inherited signature → retry against the newest instance
        newest = _newest_hypr_instance()
        if newest is None or newest == os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
            return None
        out = _run(cmd, timeout=_TIMEOUT_HYPRCTL_S,
                   env={**os.environ, "HYPRLAND_INSTANCE_SIGNATURE": newest})
    if not out:
        return None
    try:
        data = json.loads(out)
        pid = int(data.get("pid") or 0)
    except (ValueError, TypeError, AttributeError):
        return None
    if pid <= 0:
        return None
    return {"pid": pid, "class": str(data.get("class") or "")}


def _ppid(pid: int) -> int:
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as fh:
            data = fh.read()
        rest = data[data.rfind(")") + 2:].split()  # comm may contain spaces/parens
        return int(rest[1])
    except (OSError, ValueError, IndexError):
        return 0


def is_descendant(pid: int, ancestor: int, *, max_depth: int = 32) -> bool:
    """True iff `ancestor` is `pid` itself or lies on its parent chain."""
    cur = pid
    for _ in range(max_depth):
        if cur == ancestor:
            return True
        if cur <= 1:
            return False
        cur = _ppid(cur)
    return False


def descendants(ancestor: int, *, max_procs: int = 4096) -> set[int]:
    """Every pid whose parent chain reaches `ancestor` (transitive children) — BUG-003 (focus_router
    Decision 3). ONE pass over <PROC_ROOT>/[0-9]*/stat builds a ppid map (same split-after-last-')'
    rule as _ppid: comm may contain spaces/parens), then BFS — cheaper than per-pid upward walks.
    Bounded: at most `max_procs` stat reads. NEVER raises: non-numeric names, unparseable stat content
    and unreadable (dead) pids are skipped; a missing ancestor yields set()."""
    kids: dict[int, list[int]] = {}
    try:
        names = os.listdir(PROC_ROOT)
    except OSError:
        return set()
    read = 0
    for name in names:
        if not name.isdigit():
            continue
        if read >= max_procs:
            break
        read += 1
        try:
            with open(os.path.join(PROC_ROOT, name, "stat"), encoding="ascii", errors="replace") as fh:
                data = fh.read()
            ppid = int(data[data.rfind(")") + 2:].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        kids.setdefault(ppid, []).append(int(name))
    out: set[int] = set()
    stack, seen = [ancestor], {ancestor}
    while stack:
        for child in kids.get(stack.pop(), ()):
            if child not in seen:
                seen.add(child); out.add(child); stack.append(child)
    return out


# ---------------------------------------------------------------------------
# 2. tmux: the client under the focused window and its active pane
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TmuxFront:
    """The tmux surface that owns the keyboard: one attached client + its active pane."""

    client_pid: int
    session: str
    pane_id: str          # "%12" — paste-buffer / send-keys / capture-pane target
    tty: str | None       # pane pty slave ("/dev/pts/5") — matches an editor's stdin tty
    command: str | None   # pane_current_command ("zsh", "nvim", "pi", …)
    cursor_x: int
    cursor_y: int


def tmux_clients() -> list[TmuxFront]:
    """Every attached client with its session's active pane — ONE tmux call."""
    out = _run(["tmux", "list-clients", "-F", _TMUX_CLIENT_FMT], timeout=_TIMEOUT_TMUX_S)
    fronts = []
    for line in (out or "").splitlines():
        p = line.split("\t")
        if len(p) != 8 or not p[0].isdigit():
            continue
        try:
            fronts.append(TmuxFront(int(p[0]), p[2], p[3], p[4] or None, p[5] or None,
                                    int(p[6]), int(p[7])))
        except ValueError:
            continue
    return fronts


def tmux_focus(window: dict | None = None, fronts: list[TmuxFront] | None = None) -> tuple[str, TmuxFront | None]:
    """(state, front) for the tmux clients running under the focused window pid — BUG-003: NEVER guess.
    state: 'none' (no client / no compositor answer), 'single' (exactly one — front set), 'ambiguous'
    (two or more attached clients descend from the window pid: two tmux sessions in the splits of ONE
    terminal. hyprctl reports ONE pid per window, so ancestry cannot tell them apart; the caller must
    refuse — TmuxBackend falls back to keystrokes (which reach the focused split), the hotkey refuses).
    Every attached client is checked through is_descendant (the _ppid seam), independent of list order."""
    window = window if window is not None else focused_window()
    if not window:
        return "none", None
    if fronts is None:
        fronts = tmux_clients()
    hits = [f for f in fronts if is_descendant(f.client_pid, window["pid"])]
    if len(hits) == 1:
        return "single", hits[0]
    return ("ambiguous", None) if hits else ("none", None)


def focused_tmux(window: dict | None = None, fronts: list[TmuxFront] | None = None) -> TmuxFront | None:
    """The ONE client under the focused window pid, or None — INCLUDING when the target is ambiguous
    (two clients under one pid: refusal, not a guess; BUG-003). Use tmux_focus() to tell 'none' from
    'ambiguous'."""
    state, front = tmux_focus(window, fronts)
    return front if state == "single" else None


def _cell_width(ch: str, col: int) -> int:
    """Display cell width of `ch` starting at column `col` (focus_router Decision 2).

    Combining marks and format chars (Cf) are width 0 (they ride the preceding base);
    TAB advances to the next multiple of 8 — COLUMN-DEPENDENT (a tab at col 0 is width
    8, at col 7 width 1; CRITICAL #3); East-Asian W/F are width 2 (tmux reports cursor_x
    in SCREEN CELLS, so codepoints and cells diverge on wide text); else 1.
    """
    if unicodedata.combining(ch) > 0 or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    if ch == "\t":
        return 8 - (col % 8)
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def _cells_prefix(row: str, cursor_x: int) -> str:
    """The prefix of `row` occupying display cells [0, cursor_x).

    Loop order (CRITICAL #1): check `col >= cursor_x` BEFORE appending, then append, then
    advance by the char's width — that is what INCLUDES a wide char that starts before
    cursor_x but ends at/after it (straddle) while excluding anything that starts at/after
    the caret column. Zero-width marks/format chars (CRITICAL #2): a 0-width char BELONGS
    to the char already emitted — it is appended whenever `out` is non-empty and NEVER
    triggers the caret break, so a base is never split from its marks; a 0-width char with
    an empty `out` is not emitted (tmux never parks the cursor on a lone mark, but a
    leading mark must not leak in).
    """
    out: list[str] = []
    col = 0
    for ch in row:
        w = _cell_width(ch, col)
        if w == 0 and out:
            out.append(ch)  # attach to the preceding base; never widen, never break
            continue
        if col >= cursor_x:
            break  # nothing that STARTS at/after the caret column
        out.append(ch)  # a wide char straddling cursor_x is included
        col += w
    return "".join(out)


def tmux_text_before_caret(front: TmuxFront, *, max_bytes: int = SEED_MAX_BYTES) -> str:
    """The visible pane up to the caret — PHYSICAL rows + a display-cell cut, newest
    <= max_bytes.

    capture-pane WITHOUT -J so `rows` are the pane's PHYSICAL rows and #{cursor_y}
    addresses the caret's row exactly (the old -J join merged wrapped lines, so every
    row below a wrap was misindexed and whole rows at/below the caret leaked in).
    The caret row is cut by CELL columns (_cells_prefix: EAW W/F = 2, Mn/Me/Cf = 0,
    tab -> next multiple of 8; a wide char straddling the caret column is included)
    because tmux reports cursor_x in screen cells, not codepoints.

    NEVER returns text after the caret (PRD 4.8.1 A): nothing from rows below the caret
    row, nothing starting at/after the caret column. An off-screen cursor or a capture
    failure yields "" — never a guess.
    """
    out = _run(["tmux", "capture-pane", "-p", "-t", front.pane_id], timeout=_TIMEOUT_TMUX_S)
    if not out:
        return ""
    rows = out.split("\n")
    if front.cursor_y >= len(rows):
        return ""
    kept = [row.rstrip() for row in rows[:front.cursor_y]]
    kept.append(_cells_prefix(rows[front.cursor_y], front.cursor_x).rstrip())
    while kept and not kept[-1]:
        kept.pop()
    return tail_bytes("\n".join(kept).strip(), max_bytes)


def tail_bytes(text: str, max_bytes: int) -> str:
    """The newest ≤ max_bytes of `text`, cut on a UTF-8 code-point boundary."""
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    return raw[-max_bytes:].decode("utf-8", errors="ignore")


def _stat_fields(pid: int) -> tuple[int, int, int] | None:
    """(pgrp, tty_nr, tpgid) from /proc/<pid>/stat — comm may contain spaces/parens."""
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as fh:
            data = fh.read()
        rest = data[data.rfind(")") + 2:].split()
        return int(rest[2]), int(rest[4]), int(rest[5])
    except (OSError, ValueError, IndexError):
        return None


def in_foreground(pid: int) -> bool:
    """True iff `pid`'s process group is the FOREGROUND group of its controlling terminal
    (/proc/<pid>/stat: tpgid == pgrp > 0) — the process the kernel hands typed keys to.

    This is what separates the editor the user is looking at from a plugin's helper child:
    `nvim --embed` is jobstart'ed with setsid(), so it owns NO controlling terminal (tty_nr 0,
    tpgid -1) even though its stdin is the same pty and it may carry a mirror UI.
    tcgetpgrp(3) cannot answer this from another session (ENOTTY), /proc can.
    """
    fields = _stat_fields(pid)
    if fields is None:
        return False
    pgrp, _tty_nr, tpgid = fields
    return tpgid > 0 and tpgid == pgrp


# ---------------------------------------------------------------------------
# 3. nvim: the published instance that owns the keyboard
# ---------------------------------------------------------------------------

NVIM_SERVER_DIR = "voice-typing/nvim"  # <pid>.sock — integrations/neovim/lua/voice_typing/hotkey.lua


def nvim_server_path(pid: int, runtime_dir: str | None = None) -> str:
    base = runtime_dir if runtime_dir is not None else (os.environ.get("XDG_RUNTIME_DIR") or "")
    return os.path.join(base, NVIM_SERVER_DIR, f"{pid}.sock") if base else ""


def nvim_tty(pid: int) -> str | None:
    """An editor's controlling terminal: /proc/<pid>/fd/0 resolved (the tmux pane pty inside tmux)."""
    try:
        target = os.readlink(f"/proc/{pid}/fd/0")
    except OSError:
        return None
    return target if target.startswith("/dev/") else None


def nvim_servers(runtime_dir: str | None = None, *, procs: "Callable[[int], tuple[str, str | None]] | None" = None) -> list[dict]:
    """Published nvims: live `nvim` processes whose RPC socket sits at the convention path.

    The editor side only calls serverstart() (no registry file, no file I/O) — discovery is
    this listdir + a per-pid comm/tty read from /proc (`procs`, injectable for tests).
    """
    base = runtime_dir if runtime_dir is not None else (os.environ.get("XDG_RUNTIME_DIR") or "")
    if not base:
        return []
    try:
        names = sorted(os.listdir(os.path.join(base, NVIM_SERVER_DIR)))
    except OSError:
        return []
    servers = []
    for name in names:
        if not name.endswith(".sock") or not name[:-5].isdigit():
            continue
        pid = int(name[:-5])
        try:
            comm, tty = procs(pid) if procs else _proc_comm_tty(pid)
            if not comm.startswith("nvim"):
                continue
        except OSError:
            continue  # dead pid (or unreadable /proc): its socket is stale
        servers.append({"pid": pid, "tty": tty, "server": os.path.join(base, NVIM_SERVER_DIR, name)})
    return servers


def _proc_comm_tty(pid: int) -> tuple[str, str | None]:
    with open(f"/proc/{pid}/comm", encoding="ascii", errors="replace") as fh:
        comm = fh.read().strip()
    return comm, nvim_tty(pid)


def nvim_processes(window_pid: int) -> list[int]:
    """nvim PROCESSES among the descendants of `window_pid` — by comm, NOT by published socket (BUG-003).
    Sorted (deterministic). This is the RAW process list: Neovim 0.12 runs ONE editor as TWO
    `nvim` processes (TUI + `--embed` core), so resolve() folds the cores with _is_nvim_core()
    and counts EDITORS (BUG-001); the raw list stays the 'something nvim descends at all'
    signal for 'nvim-unreachable' (T4.S1: no socket → the editor cannot answer). A pid that
    dies between the stat pass and the comm read is skipped."""
    out: list[int] = []
    for pid in sorted(descendants(window_pid)):
        try:
            if _proc_comm_tty(pid)[0].startswith("nvim"):
                out.append(pid)
        except OSError:
            continue
    return out


def _proc_cmdline(pid: int) -> list[str] | None:
    """/proc/<pid>/cmdline as a token list (NUL-separated); None when the pid is unreadable."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            raw = fh.read()
    except OSError:
        return None
    return [t for t in raw.decode("utf-8", "replace").split("\0") if t]


def _is_nvim_core(pid: int) -> bool:
    """True iff `pid` is the `nvim --embed` CORE of a parent nvim process — the second half of
    ONE Neovim 0.12 editor (BUG-001, round-004; verified live on the pinned v0.12.6):

        window pid → TUI `nvim` (foreground, owns the tty) → `nvim --embed` core
                     (setsid'ed: tty_nr 0, tpgid -1; fd0 the SAME pty; publishes the socket)

    Counting nvim PROCESSES called that ONE editor 'ambiguous' (the round-003 regression):
    the core pairs with its TUI parent via cmdline (`--embed`) + ancestry (parent comm
    `nvim`), and resolve() counts editors, not processes. A plugin's own jobstart'ed
    `nvim --embed` helper child pairs the same way — folding it into the parent editor is
    right for focus: it has no UI of its own and never claims the keyboard (hotkey.lua's
    UI guard). UNREADABLE ⇒ False: a false CORE would hide a real second editor (the
    dangerous direction); a false non-core only over-counts, and over-counting is the
    safe ambiguity refusal."""
    args = _proc_cmdline(pid)
    if args is None or "--embed" not in args:
        return False
    parent = _ppid(pid)
    if parent <= 0:
        return False
    try:
        return _proc_comm_tty(parent)[0].startswith("nvim")
    except OSError:
        return False


@dataclass(frozen=True)
class Surface:
    """What the keyboard is talking to right now. 'ambiguous': two or more tmux clients
    (detail 'tmux') or nvim EDITORS (detail 'nvim') under ONE window pid — refuse, never
    guess (BUG-003; a 0.12 TUI + its `--embed` core are ONE editor — BUG-001). 'nvim-
    unreachable': exactly one nvim descends from the focused window pid but published no
    client socket (BUG-007) — the editor is focused and cannot answer; detail 'no socket'.
    detail is a fixed text-free CODE (not a sentence, never a pid/text)."""

    kind: str                  # "nvim" | "tmux" | "generic" | "ambiguous" | "nvim-unreachable"
    window: dict | None
    tmux: TmuxFront | None
    nvim: dict | None          # the registry entry when kind == "nvim"
    detail: str | None = None  # LAST + defaulted (frozen dataclass): 'tmux'/'nvim' codes when ambiguous


def resolve(window: dict | None = None, fronts: list[TmuxFront] | None = None,
            servers: list[dict] | None = None) -> Surface:
    """nvim (native client) > tmux (paste + capture seed) > ambiguous (REFUSED: >1 tmux client or
    >1 nvim EDITOR under the focused window pid — BUG-003; cores folded by _is_nvim_core — BUG-001)
    > nvim-unreachable (REFUSED: an nvim descends, no published socket — BUG-007) > generic (keystrokes)."""
    window = window if window is not None else focused_window()
    state, front = tmux_focus(window, fronts) if window else ("none", None)
    if state == "ambiguous":  # two tmux clients under ONE pid: refuse before anything is picked (BUG-003)
        return Surface("ambiguous", window, None, None, detail="tmux")
    if servers is None:
        servers = nvim_servers()
    if front is not None:
        # The pane's pty IS this nvim's stdin. Only an editor CORE with a UI publishes a
        # socket (Neovim 0.12 runs the editor as `nvim --embed`, setsid'ed, so it owns no
        # controlling terminal and is never "in the foreground" — a foreground test here
        # would reject the very instance the user is looking at).
        for entry in servers:
            if entry.get("tty") and entry["tty"] == front.tty:
                return Surface("nvim", window, front, entry)
        return Surface("tmux", window, front, None)
    if window:  # bare terminal / GUI: an nvim under the focused window pid
        procs = nvim_processes(window["pid"])  # by comm, not by socket (BUG-003 helper; ONE sweep)
        # BUG-001 (round-004): count EDITORS, not processes — Neovim 0.12 runs ONE editor as the
        # foreground TUI plus a setsid'ed `nvim --embed` core child (the core publishes the socket);
        # counting nvim processes called that ONE editor ambiguous.
        editors = [p for p in procs if not _is_nvim_core(p)]
        if len(editors) > 1:  # two editors under ONE pid: refuse, never pick by pid
            return Surface("ambiguous", window, None, None, detail="nvim")
        cands = [e for e in servers if is_descendant(int(e.get("pid") or 0), window["pid"])]
        for entry in cands:  # a foreground tty owner first (an nvim started on its own tty)
            if in_foreground(int(entry["pid"])):
                return Surface("nvim", window, None, entry)
        if cands:  # else the newest instance (the --embed core of a TUI bridge has no tty)
            return Surface("nvim", window, None, max(cands, key=lambda e: int(e["pid"])))
        if procs:  # exactly ONE nvim descends but published NO socket (BUG-007): the editor is
            return Surface(  #  focused and CANNOT answer — never a blind keystroke toggle
                "nvim-unreachable", window, None, None, detail="no socket"
            )
    return Surface("generic", window, None, None)


def nvim_call(entry: dict, expr: str) -> str | None:
    """Evaluate `expr` in that nvim over its msgpack-RPC socket (bounded); None on failure."""
    server = entry.get("server")
    if not server:
        return None
    out = _run(["nvim", "--clean", "--server", server, "--remote-expr", expr],
               timeout=_TIMEOUT_NVIM_RPC_S)
    return out.rstrip("\n") if out else None

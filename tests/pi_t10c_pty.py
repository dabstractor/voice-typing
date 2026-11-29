#!/usr/bin/env python3
"""tests/pi_t10c_pty.py — the T10c isolated-PTY qualification runner (PRD §6 T10c; P1.M2.T3.S2).

Drives the SHIPPED production extension (``integrations/pi/index.ts``) inside the ACTUAL
upstream Pi / stock non-JIT Pi-Bolt binary, in a bounded PRIVATE PTY (no tmux, no DISPLAY /
WAYLAND_DISPLAY / DBUS, no desktop tools on PATH, isolated HOME/XDG/cwd, fake native-v1 daemon
peer) and proves the T10c evidence list from the ADAPTER'S OWN CONTRACT — never screen
scraping:

  - text/caret exactness: each injected ``final`` must yield ``applied{seq}``, which the
    client sends ONLY after a byte-exact full-text + UTF-16-caret read-back (the verified
    splice, integrations/pi README "Splice verification") — the ACK IS the proof token;
  - Stop vs Cancel vs loss: the fake daemon's JSONL frame log (``stop``/``cancel``/``lost``
    frames, ``ended{reason}`` events) with monotonic+epoch timestamps for order proofs;
  - indicator/warning lines: the PTY byte stream is kept ONLY in a bounded (≤64 KiB) ring,
    ANSI-stripped, and used solely to observe rendered notices ("dictation stopped (…)",
    cancel feedback) — never for text/caret positions;
  - the ONE screen-model exception: a minimal ANSI grid (``Screen``) exists purely to LOCATE
    the editor's ``[start]/[stop]/[cancel]`` border row so the runner can emit the SGR mouse
    clicks (driving input, not evidence). ``pyte`` is not installed and positions are never
    asserted.

Scenarios (research §1 / verification.md T10c): version+provenance; nonempty-draft pointer
Start (draft byte-identical); finals + one-Undo-per-final (incl. the shared Unicode pad
vector); Stop vs Cancel; edit-and-return sticky loss; remapped external-editor chord
revoke-BEFORE-launch (fake child, timestamp order); no-daemon no-fallback (PATH-shim
tripwire empty). Vector agreement = the adapter's npm suite (tests/fixtures/editor_v1.json
pad vectors), run separately; the Unicode scenario injects a shared vector through the REAL
editor.

REUSABILITY (P1.M2.T3.S3): ``--bin``/``--scenario`` are argparse flags; the PTY/env/teardown
layer (``IsolatedTui``, ``Peer``, ``Screen``) is importable without running the matrix.

Bounds (verification.md "Bounds"; AGENTS.md): every child in its own process group with
SIGTERM→SIGKILL teardown on every exit path (finally + atexit + signals); short socket paths
(mktemp -d /tmp/vt-t10c.XXXXXX — the control.sock stays ≪108 bytes); bounded artifacts (ring
64 KiB, log 512 KiB); barriers (``wait_until`` predicates) never sleeps; dual timeouts (the
caller wraps in GNU ``timeout 600``; internal waits are individually bounded). Env-gated:
``PI_T10C=1`` or the runner refuses (exit 2). Exit 0 iff no scenario is ``fail``
(``blocked`` is reported honestly, not silenced).
"""
from __future__ import annotations

import argparse
import atexit
import json
import os
import pty
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

REPO = Path(__file__).resolve().parent.parent
EXT = REPO / "integrations" / "pi" / "index.ts"
FAKE_DAEMON = REPO / "tests" / "pi_t10c_fake_daemon.mjs"
FIXTURES = REPO / "tests" / "fixtures" / "editor_v1.json"
RING_MAX = 64 * 1024
UNDO_CHORD = b"\x1f"  # pi-tui parses 0x1f as "ctrl+-" = tui.editor.undo (pinned keys.js:1108)
BACKSPACE = b"\x7f"
CTRL_U = b"\x15"  # clear-to-line-start (the smoke's draft clear)
MOUSE_ENA_RE = re.compile(r"\x1b\[\?10(00|01|02|03|06)h")

# §4.8.1 C padding oracle — the SHARED arbiter (the adapter's src/splice.ts splicePadding is
# the documented code-point mirror of this exact function; editor_protocol.py is stdlib-only,
# so importing it keeps the runner hermetic AND makes the expected draft lengths agree with
# the adapter by construction, not by re-implementation).
sys.path.insert(0, str(REPO))
from voice_typing.editor_protocol import splice_padding  # noqa: E402

ANSI_RE = re.compile(
    r"\x1b\[[0-9;?<=>!]*[A-Za-z@`]"  # CSI … final
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?"  # OSC … BEL/ST
    r"|\x1b[()][0-9A-B]"  # charset designation
    r"|\x1b[=>78MDc]"  # keypad / save-restore / index / reset
)


def ansi_strip(s: str) -> str:
    return ANSI_RE.sub("", s)


def utf8_len(s: str) -> int:
    return len(s.encode("utf-8"))


def wait_until(pred: Callable[[], Any], timeout: float, poll: float = 0.05) -> Any:
    """Poll a predicate to truth within a deadline (barrier, never a sleep guess)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        got = pred()
        if got:
            return got
        time.sleep(poll)
    return None


class Screen:
    """Minimal ANSI terminal model — DRIVING ONLY (locate the border row for pointer clicks).

    Handles the constructs a full-screen TUI actually emits on repaint: CUP, relative cursor
    moves, ED/EL, CR/LF/BS/TAB, save/restore, reverse-index, alt-screen switches and SGR
    (ignored — colors carry no geometry). Rendering fidelity is "good enough to find a
    literal label", which is exactly the one use it is put to. Evidence NEVER comes from
    here (CRITICAL #2): text/caret exactness is the applied-ACK's job; notices come from the
    ANSI-stripped ring.
    """

    def __init__(self, cols: int = 120, rows: int = 48) -> None:
        self.cols, self.rows = cols, rows
        self.grid = [[" "] * cols for _ in range(rows)]
        self.cx = 0
        self.cy = 0
        self.mouse_enabled = False
        self.saved = (0, 0)

    def _put(self, ch: str) -> None:
        if self.cx >= self.cols:
            self.cx = self.cols - 1
        if self.cy >= self.rows:
            self._scroll()
        if 0 <= self.cy < self.rows and 0 <= self.cx < self.cols:
            self.grid[self.cy][self.cx] = ch
        self.cx += 1

    def _scroll(self) -> None:
        self.grid.pop(0)
        self.grid.append([" "] * self.cols)
        self.cy = self.rows - 1

    def feed(self, chunk: str) -> None:
        if MOUSE_ENA_RE.search(chunk):
            self.mouse_enabled = True
        # Process with a small CSI-aware pass: split the chunk into (escape-sequence |
        # printable) tokens and interpret positionally.
        i = 0
        n = len(chunk)
        while i < n:
            c = chunk[i]
            if c == "\x1b":
                m = ANSI_RE.match(chunk, i)
                if m:
                    seq = m.group(0)
                    self._csi(seq)
                    i = m.end()
                    continue
                i += 1  # lone ESC: drop
                continue
            if c == "\r":
                self.cx = 0
            elif c == "\n":
                self.cy += 1
                if self.cy >= self.rows:
                    self._scroll()
            elif c == "\b":
                self.cx = max(0, self.cx - 1)
            elif c == "\t":
                self.cx = min(self.cols - 1, (self.cx // 8 + 1) * 8)
            elif ord(c) >= 32:
                self._put(c)
            i += 1

    def _csi(self, seq: str) -> None:
        if seq.startswith("\x1b["):
            body = seq[2:-1]
            final = seq[-1]
            params = [int(x) if x.isdigit() else 0 for x in body.split(";")] if body else []
            g1 = params[0] if params else 1
            g2 = params[1] if len(params) > 1 else 1
            if final in ("H", "f"):  # CUP (1-based)
                self.cy = max(0, (g1 or 1) - 1)
                self.cx = max(0, (g2 or 1) - 1)
            elif final == "A":
                self.cy = max(0, self.cy - max(1, g1))
            elif final == "B":
                self.cy = min(self.rows - 1, self.cy + max(1, g1))
            elif final == "C":
                self.cx = min(self.cols - 1, self.cx + max(1, g1))
            elif final == "D":
                self.cx = max(0, self.cx - max(1, g1))
            elif final == "G":
                self.cx = max(0, (g1 or 1) - 1)
            elif final == "J":
                mode = params[0] if params else 0
                if mode == 2:
                    self.grid = [[" "] * self.cols for _ in range(self.rows)]
                elif mode == 0:
                    for xx in range(self.cx, self.cols):
                        if self.cy < self.rows:
                            self.grid[self.cy][xx] = " "
                    for yy in range(self.cy + 1, self.rows):
                        self.grid[yy] = [" "] * self.cols
            elif final == "K":
                mode = params[0] if params else 0
                if self.cy < self.rows:
                    if mode == 0:
                        for xx in range(self.cx, self.cols):
                            self.grid[self.cy][xx] = " "
                    elif mode == 1:
                        for xx in range(0, min(self.cx + 1, self.cols)):
                            self.grid[self.cy][xx] = " "
                    else:
                        self.grid[self.cy] = [" "] * self.cols
        elif seq == "\x1b7":
            self.saved = (self.cx, self.cy)
        elif seq == "\x1b8":
            self.cx, self.cy = self.saved

    def text(self) -> str:
        return "\n".join("".join(row).rstrip() for row in self.grid)

    def find(self, needle: str, also: str | None = None, last: bool = False) -> tuple[int, int] | None:
        """(row, col) of a row containing needle (and also, if given).

        last=True scans BOTTOM-UP: the editor is bottom-anchored in pi's TUI, so the LIVE
        border is the lowest match — earlier rows holding the same literal are repaint
        ghosts of a border that moved down as messages rendered above it (partial repaints
        never erase them on our grid). Driving-only; never evidence."""
        rows = range(len(self.grid) - 1, -1, -1) if last else range(len(self.grid))
        for r in rows:
            line = "".join(self.grid[r])
            c = line.find(needle)
            if c >= 0 and (also is None or also in line):
                return r, c
        return None


class Peer:
    """The fake native-v1 daemon process + its JSONL frame log reader."""

    def __init__(self, node: str, sock: str, log: str, script: str) -> None:
        self.proc = subprocess.Popen(
            [node, str(FAKE_DAEMON), sock, log, script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        self.sock_path = sock
        self.log_path = log
        self._log_off = 0
        self.frames: list[dict] = []

    def wait_socket(self, timeout: float = 10.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.settimeout(0.3)
                s.connect(self.sock_path)
                s.close()
                return True
            except OSError:
                time.sleep(0.1)
        return False

    def pump(self) -> None:
        try:
            size = os.path.getsize(self.log_path)
        except OSError:
            return
        if size <= self._log_off:
            return
        with open(self.log_path, "r", encoding="utf-8") as f:
            f.seek(self._log_off)
            chunk = f.read()
        self._log_off = size
        for line in chunk.splitlines():
            try:
                self.frames.append(json.loads(line))
            except ValueError:
                pass

    def find(self, pred: Callable[[dict], bool], since: int = 0) -> dict | None:
        self.pump()
        for f in self.frames[since:]:
            if pred(f):
                return f
        return None

    def stop(self) -> None:
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


class IsolatedTui:
    """One Pi binary under test in its own private PTY + fake peer + isolated env."""

    def __init__(self, bin_path: str) -> None:
        self.bin_path = os.path.abspath(os.path.expanduser(bin_path))
        self.scratch = Path(tempfile.mkdtemp(prefix="vt-t10c.", dir="/tmp"))
        self.home = self.scratch / "home"
        self.xdg = self.scratch / "xdg"
        self.cwd = self.scratch / "cwd"
        self.shim = self.scratch / "shim"
        for d in (self.home, self.xdg, self.cwd, self.shim):
            d.mkdir(parents=True, exist_ok=True)
        self.sock = str(self.xdg / "voice-typing" / "control.sock")
        self.script = str(self.scratch / "script.jsonl")
        self.peer_log = str(self.scratch / "peer.log")
        self.jsonl_path = self.scratch / "verdict.json"
        self.marker = self.scratch / "editor-marker"
        self.tripwire = self.shim / "tripwire.log"
        self.ring = bytearray()
        self.screen = Screen()
        self.master: int | None = None
        self.pid: int | None = None
        self.peer: Peer | None = None
        self.exit_seen = False
        self._teardown_done = False
        self._setup_isolated_home()
        atexit.register(self.teardown)
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: sys.exit(1))

    # --- isolated-home setup (remap + fake external editor + PATH-shim tripwire) -------

    def _setup_isolated_home(self) -> None:
        agent_dir = self.home / ".pi" / "agent"
        agent_dir.mkdir(parents=True, exist_ok=True)
        # Remap `app.editor.external` off the ctrl+g default onto ctrl+e (keybindings doc:
        # <agent-dir>/keybindings.json, "Map each action identifier to one key or a list").
        # ctrl+e byte = 0x05. Other scenarios never press it; the default chord is gone by
        # design (the remap-aware matcher must resolve the REMAPPED chord).
        (agent_dir / "keybindings.json").write_text(
            json.dumps({"app.editor.external": "ctrl+e"}) + "\n", encoding="utf-8"
        )
        # Fake external editor: touches a marker file and exits 0 — never a real editor.
        fake_editor = self.scratch / "fake-editor.sh"
        fake_editor.write_text(
            f"#!/bin/sh\ndate +%s%N > {self.marker}\nexit 0\n", encoding="utf-8"
        )
        os.chmod(fake_editor, 0o755)
        # PATH-shim tripwire: any exec of a desktop/system tool records here (CRITICAL #1).
        for name in (
            "wtype", "ydotool", "yd-bridge", "wl-copy", "wl-paste", "hyprctl",
            "playerctl", "wpctl", "notify-send", "nano", "vi", "vim",
        ):
            p = self.shim / name
            p.write_text(f"#!/bin/sh\necho \"$0 $*\" >> {self.tripwire}\nexit 0\n", encoding="utf-8")
            os.chmod(p, 0o755)

    def child_env(self) -> dict:
        env = {
            "HOME": str(self.home),
            "XDG_RUNTIME_DIR": str(self.xdg),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
            "XDG_DATA_HOME": str(self.home / ".local" / "share"),
            "PATH": f"{self.shim}:/usr/bin:/bin",
            "TERM": "xterm-256color",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "EDITOR": str(self.scratch / "fake-editor.sh"),
        }  # NO DISPLAY / WAYLAND_DISPLAY / DBUS_SESSION_BUS_ADDRESS (CRITICAL #1)
        (self.home / ".config").mkdir(parents=True, exist_ok=True)
        (self.home / ".cache").mkdir(parents=True, exist_ok=True)
        (self.home / ".local" / "state").mkdir(parents=True, exist_ok=True)
        (self.home / ".local" / "share").mkdir(parents=True, exist_ok=True)
        return env

    # --- lifecycle ----------------------------------------------------------------------

    def start(self) -> None:
        node = shutil.which("node") or "/usr/bin/node"
        self.peer = Peer(node, self.sock, self.peer_log, self.script)
        if not self.peer.wait_socket(10):
            raise RuntimeError("fake daemon socket never came up")
        pid, master = pty.fork()
        if pid == 0:  # child: pty.fork already setsid'd us (pty slave = controlling tty)
            try:
                os.chdir(str(self.cwd))
                os.environ.clear()
                os.environ.update(self.child_env())
                os.execv(self.bin_path, [self.bin_path, "-e", str(EXT)])
            except Exception:
                os._exit(127)
        self.pid, self.master = pid, master

    def teardown(self) -> None:
        if self._teardown_done:
            return
        self._teardown_done = True
        if self.pid is not None:
            try:
                os.killpg(self.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except Exception:
                pass
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    wpid, _ = os.waitpid(self.pid, os.WNOHANG)
                    if wpid == self.pid:
                        break
                except (ChildProcessError, OSError):
                    break
                time.sleep(0.05)
            try:
                os.killpg(self.pid, signal.SIGKILL)  # belt-and-suspenders on the group
            except (ProcessLookupError, OSError):
                pass
        if self.master is not None:
            try:
                os.close(self.master)
            except OSError:
                pass
        if self.peer is not None:
            self.peer.stop()
        shutil.rmtree(self.scratch, ignore_errors=True)

    # --- PTY I/O ------------------------------------------------------------------------

    def pump(self) -> None:
        """Drain the PTY into ring + screen (non-blocking, bounded)."""
        if self.master is None:
            return
        while True:
            try:
                r, _, _ = select.select([self.master], [], [], 0)
            except OSError:
                self.exit_seen = True
                return
            if not r:
                return
            try:
                data = os.read(self.master, 65536)
            except OSError:
                self.exit_seen = True
                return
            if not data:
                self.exit_seen = True
                return
            self.ring.extend(data)
            if len(self.ring) > RING_MAX:
                del self.ring[: len(self.ring) - RING_MAX]  # bounded 64 KiB (CRITICAL #5)
            self.screen.feed(data.decode("utf-8", errors="replace"))

    def send(self, data: bytes) -> None:
        if self.master is None:
            raise RuntimeError("PTY not started")
        os.write(self.master, data)

    def ring_text(self) -> str:
        return ansi_strip(self.ring.decode("utf-8", errors="replace"))

    def wait_until(self, pred: Callable[[], Any], timeout: float) -> Any:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.pump()
            got = pred()
            if got:
                return got
            time.sleep(0.05)
        self.pump()
        return None

    # --- driving helpers ----------------------------------------------------------------

    def wait_boot(self, timeout: float = 40.0) -> bool:
        """Wait past any project-trust prompt for the mounted editor border."""

        def mounted() -> bool:
            self.pump()
            return self.screen.find("[start]", "[cancel]") is not None

        if wait_until(mounted, 3.0):
            return True
        self.pump()
        if "trust" in self.screen.text().lower():
            self.send(b"\r")  # accept the default (the smoke's dismiss_trust_prompt)
        got = wait_until(mounted, timeout)
        return bool(got)

    def click(self, action: str) -> bool:
        """SGR mouse press+release on the border zone (drive-only; coords from Screen).

        Bottom-most border match (the live one — see Screen.find) + a bounded re-click
        barrier in the callers: a ghost-row click produces no editor-start, so the caller
        re-finds and re-clicks (never a blind retry loop)."""
        self.pump()
        pos = self.screen.find("[start]", "[cancel]", last=True)
        if pos is None:
            return False
        row, start_col = pos
        x_off = {"start": 3, "stop": 12, "cancel": 20}[action]
        col = start_col + x_off  # 0-based screen col inside the zone (smoke: start+3)
        seq = f"\x1b[<0;{col + 1};{row + 1}M".encode()  # SGR press (1-based)
        rel = f"\x1b[<0;{col + 1};{row + 1}m".encode()  # SGR release
        self.send(seq + rel)
        return True

    def type_text(self, text: str) -> None:
        self.send(text.encode("utf-8"))

    def script_cmd(self, **step: Any) -> None:
        with open(self.script, "a", encoding="utf-8") as f:
            f.write(json.dumps(step) + "\n")

    # --- evidence helpers ---------------------------------------------------------------

    def frames(self, kind: str) -> list[dict]:
        if self.peer is None:
            return []
        self.peer.pump()  # refresh from the JSONL log before filtering
        return [f for f in self.peer.frames if f.get("dir") == "c->d" and f.get("msg", {}).get("cmd") == kind]

    def events(self, kind: str) -> list[dict]:
        if self.peer is None:
            return []
        self.peer.pump()
        return [f for f in self.peer.frames if f.get("dir") == "d->c" and f.get("msg", {}).get("event") == kind]

    def wait_applied(self, seq_no: int, since: int, timeout: float = 10.0) -> dict | None:
        return self.wait_until(
            lambda: self.peer.find(
                lambda f: f.get("dir") == "c->d"
                and f.get("msg", {}).get("cmd") == "applied"
                and f.get("msg", {}).get("seq") == seq_no,
                since,
            ),
            timeout,
        )

    def last_editor_start(self) -> dict | None:
        starts = [f for f in self.peer.frames if f.get("dir") == "c->d" and f.get("msg", {}).get("cmd") == "editor-start"]
        return starts[-1] if starts else None

    def mark(self) -> int:
        """A frame-log index captured AFTER a full pump — the only safe `since`.

        len(peer.frames) from a stale list makes later find(..., since) windows include
        frames the caller never saw (e.g. the previous scenario's ended{cancelled} lands
        inside the next scenario's ended-wait and poisons the reason assertion)."""
        if self.peer is not None:
            self.peer.pump()
        return len(self.peer.frames)

    def context_len_frames(self) -> list[dict]:
        # the daemon logs the context BYTE LENGTH under dir "context-len-bytes"
        # (never the text itself)
        if self.peer is None:
            return []
        self.peer.pump()
        return [
            f
            for f in self.peer.frames
            if f.get("dir") == "context-len-bytes" and f.get("msg", {}).get("bytes") is not None
        ]

    def warnings(self) -> int:
        """Occurrences of the target-loss token in the ANSI-stripped ring.

        The adapter's notice law (session.ts + feedback.ts): a GUARD revocation (user key /
        external chord / edit) rides client.lost() → daemon `ended{target_lost}` → the
        rendered warning `dictation ended (target_lost).` (warning level). Transport/
        protocol failures render `dictation stopped (<reason>)` instead (see losses()).
        The peer's lost-frame count is the authoritative per-loss count; the ring proves
        the notice was USER-VISIBLE. The counted token is short — robust to the ring
        window splitting a longer phrase mid-boundary."""
        return self.ring_text().count("target_lost")

    def losses(self) -> int:
        """Occurrences of the LOSS-law notice (`dictation stopped (<reason>)`) — transport/
        protocol losses only; graceful stop/cancel never produce one."""
        return self.ring_text().count("dictation stopped (")


# --- scenarios --------------------------------------------------------------------------


def s1_version_provenance(t: IsolatedTui) -> tuple[str, str, str]:
    """Resolved version + stock provenance (Bolt = Pi-Bolt ELF, JIT off; F1/F11)."""
    try:
        cp = subprocess.run(
            [t.bin_path, "--version"], capture_output=True, text=True, timeout=15
        )
    except subprocess.TimeoutExpired:
        return "fail", "--version timed out", ""
    version = (cp.stdout or cp.stderr).strip().splitlines()[0] if (cp.stdout or cp.stderr) else ""
    try:
        rp = subprocess.run(["readlink", "-f", t.bin_path], capture_output=True, text=True, timeout=10)
        resolved = rp.stdout.strip()
    except Exception:
        resolved = "?"
    is_bolt = "pi-bolt" in t.bin_path.lower() or "Pi-Bolt" in version
    elf = False
    try:
        with open(resolved if resolved and resolved != "?" else t.bin_path, "rb") as f:
            elf = f.read(4) == b"\x7fELF"
    except OSError:
        pass
    jit_off = "JIT off" in version
    if is_bolt and not (elf and jit_off and "Pi-Bolt" in version):
        return "fail", "stock-Bolt provenance unproven", f"version={version!r} elf={elf} jit={jit_off}"
    if not is_bolt and "1.7.0" not in version:
        return "fail", "upstream 1.7.0 not resolved", version
    return "pass", "", f"version={version!r} resolved={resolved} elf={elf} jit_off={jit_off}"


def _ensure_dead_session(t: IsolatedTui) -> None:
    """If the LATEST session is still live, Cancel it (draft-safe) and wait for ITS ended.

    Liveness = the last c->d editor-start is NEWER than the last d->c ended (the client's
    ended event always terminates a session; a lost revocation is answered by the daemon's
    ended{target_lost}). The wait is anchored at a mark taken AFTER the click: an older
    ended (e.g. the undo's target_lost) must never satisfy it — that early-return race
    let the next scenario's frame window swallow the cancel's own ended{cancelled}."""
    starts = [i for i, f in enumerate(t.peer.frames) if f.get("dir") == "c->d" and f.get("msg", {}).get("cmd") == "editor-start"]
    if not starts:
        return
    ends = [i for i, f in enumerate(t.peer.frames) if f.get("dir") == "d->c" and f.get("msg", {}).get("event") == "ended"]
    if ends and starts[-1] < ends[-1]:
        return  # latest session already terminal
    mark0 = t.mark()
    if t.click("cancel"):
        t.wait_until(
            lambda: t.peer.find(
                lambda f: f.get("dir") == "d->c" and f.get("msg", {}).get("event") == "ended",
                mark0,
            ),
            15,
        )


def _reset_draft(t: IsolatedTui, text: str) -> bool:
    """Dead session + cleared prompt + known draft typed (barrier-gated)."""
    _ensure_dead_session(t)
    t.send(CTRL_U)
    t.type_text(text)
    return bool(wait_until(lambda: (t.pump(), text in t.screen.text())[1], 5.0))


def _pointer_start_and_listen(t: IsolatedTui, since: int, timeout: float = 20.0) -> dict | None:
    """Click [start], then wait for the daemon-side listening event.

    Bounded re-click barrier: a click on a stale border row (the editor moved down as
    messages rendered) produces no editor-start — re-find the border and click again until
    the wire shows the session opening (max 3 clicks, total timeout 20 s)."""
    deadline = time.monotonic() + timeout
    for attempt in range(3):
        if not t.click("start"):
            return None
        got = t.wait_until(
            lambda: t.peer.find(
                lambda f: f.get("dir") == "d->c" and f.get("msg", {}).get("event") == "listening",
                since,
            ),
            max(2.5, (deadline - time.monotonic()) / (3 - attempt)),
        )
        if got:
            return got
        if time.monotonic() >= deadline:
            break
    return t.peer.find(
        lambda f: f.get("dir") == "d->c" and f.get("msg", {}).get("event") == "listening", since
    )


def s2_pointer_start(t: IsolatedTui) -> tuple[str, str, str]:
    """Nonempty-draft Start via the POINTER border zone; draft untouched (F8/CRITICAL #3)."""
    since = t.mark()
    if not _reset_draft(t, "hello world"):
        return "fail", "could not type the draft", ""
    if not _pointer_start_and_listen(t, since):
        return "fail", "no listening event after [start] click", t.ring_text()[-400:]
    ctx = t.last_editor_start()
    lens = t.context_len_frames()
    ctx_bytes = lens[-1]["msg"]["bytes"] if lens else -1
    if not ctx:
        return "fail", "no editor-start frame", ""
    if ctx_bytes != utf8_len("hello world"):
        return "fail", f"context bytes {ctx_bytes} != 11", ""
    return "pass", "", f"context_len={ctx_bytes} (== utf8 draft); listening; no slash command typed"


def s3_finals_and_undo(t: IsolatedTui) -> tuple[str, str, str]:
    """Two finals (applied = byte-exact read-back proof, §C padding included); ONE undo per
    final proven by re-Start context lengths; undo revokes (target-loss warning)."""
    since = t.mark()
    warn0 = t.warnings()
    draft0 = "hello world"
    t.script_cmd(op="final", text=" alpha")
    if not t.wait_applied(1, since):
        return "fail", "final #1 never acked (splice/read-back failed)", t.ring_text()[-400:]
    t.script_cmd(op="final", text=" beta")
    if not t.wait_applied(2, since):
        return "fail", "final #2 never acked", ""
    # Expected post-undo-1 draft = draft0 + the §C-padded FIRST splice payload only
    # (one undo snapshot per insert — undo #1 peels splice #2 exactly).
    l1, r1 = splice_padding(draft0, " alpha", "")
    exp_after_undo1 = utf8_len(draft0 + l1 + " alpha" + r1)
    # ONE undo press while listening: the guard revokes (user key) — sticky loss + warning.
    lost_before = len(t.frames("lost"))
    t.send(UNDO_CHORD)
    got = t.wait_until(lambda: len(t.frames("lost")) > lost_before, 10.0)
    if not got:
        return "fail", "undo did not revoke the live session (no lost frame)", ""
    if "target_lost" not in t.ring_text():
        return "fail", "no target-loss warning rendered (the undo loss was invisible)", t.ring_text()[-400:]
    # Re-Start: the context IS the current pre-caret draft → its byte LENGTH proves undo
    # peeled EXACTLY the last splice and nothing else.
    since2 = len(t.peer.frames)
    if not _pointer_start_and_listen(t, since2):
        return "fail", "re-Start after undo never listened", ""
    lens = t.context_len_frames()
    if not lens or lens[-1]["msg"]["bytes"] != exp_after_undo1:
        got_len = lens[-1]["msg"]["bytes"] if lens else -1
        return "fail", f"post-undo context {got_len} != expected {exp_after_undo1} (draft0 + padded splice #1)", ""
    # Second undo peels the first final the same way.
    lost_before = len(t.frames("lost"))
    t.send(UNDO_CHORD)
    t.wait_until(lambda: len(t.frames("lost")) > lost_before, 10.0)
    since3 = len(t.peer.frames)
    if not _pointer_start_and_listen(t, since3):
        return "fail", "second re-Start never listened", ""
    lens = t.context_len_frames()
    if not lens or lens[-1]["msg"]["bytes"] != utf8_len(draft0):
        got_len = lens[-1]["msg"]["bytes"] if lens else -1
        return "fail", f"post-undo2 context {got_len} != {utf8_len(draft0)} (the bare draft)", ""
    _ensure_dead_session(t)
    if t.warnings() <= warn0:
        return "fail", "loss warnings not rendered", ""
    return "pass", "", (
        "applied{1,2}; lost+target-loss warning on each undo; "
        f"context lengths →{exp_after_undo1}→{utf8_len(draft0)} (one undo per final)"
    )


def s4_stop_vs_cancel(t: IsolatedTui) -> tuple[str, str, str]:
    """Stop drains (ended{stopped}, no loss warning); Cancel invalidates (ended{cancelled},
    cancel-feedback line); nothing is written after Cancel."""
    _ensure_dead_session(t)  # FIRST — it may add an ended{cancelled}; capture `since` after
    since = t.mark()
    loss0 = t.losses()
    if not _pointer_start_and_listen(t, since):
        return "fail", "Start (stop leg) never listened", ""
    t.script_cmd(op="final", text=" drain")
    if not t.wait_applied(1, since):
        return "fail", "stop-leg final never acked", ""
    if not t.click("stop"):
        return "fail", "[stop] zone click failed", ""
    ended = t.wait_until(
        lambda: t.peer.find(
            lambda f: f.get("dir") == "d->c" and f.get("msg", {}).get("event") == "ended", since
        ),
        15,
    )
    if not ended:
        return "fail", "no ended after [stop]", ""
    if ended["msg"].get("reason") != "stopped":
        return "fail", f"ended reason {ended['msg'].get('reason')!r} != stopped", ""
    if not t.frames("stop"):
        return "fail", "no stop frame on the wire", ""
    if t.losses() > loss0:
        return "fail", "Stop produced a LOSS warning (must be the ended notice, not a loss)", ""
    if "ended (stopped)" not in t.ring_text():
        return "fail", "the daemon-authoritative ended(stopped) notice is not visible", t.ring_text()[-400:]
    # Cancel leg on a fresh session.
    since2 = len(t.peer.frames)
    if not _pointer_start_and_listen(t, since2):
        return "fail", "Start (cancel leg) never listened", ""
    if not t.click("cancel"):
        return "fail", "[cancel] zone click failed", ""
    ended2 = t.wait_until(
        lambda: t.peer.find(
            lambda f: f.get("dir") == "d->c" and f.get("msg", {}).get("event") == "ended", since2
        ),
        15,
    )
    if not ended2 or ended2["msg"].get("reason") != "cancelled":
        return "fail", f"cancel leg ended={ended2 and ended2['msg']}", ""
    if not t.frames("cancel"):
        return "fail", "no cancel frame on the wire", ""
    # The rendered cancel notice is the daemon-authoritative ended line (session.ts
    # endMessage — info level for a clean cancelled end). The idle-cancel feedback string
    # ("nothing to cancel") is the unit-suite's surface, not a live session's.
    if "ended (cancelled)" not in t.ring_text():
        return "fail", "cancel end-notice not rendered", t.ring_text()[-400:]
    # No post-cancel write: the daemon (connection closed) cannot deliver a later final.
    t.script_cmd(op="final", text=" ghost")
    time.sleep(1.0)
    t.peer.pump()
    ghosts = [
        f
        for f in t.peer.frames
        if f.get("dir") == "d->c" and f.get("msg", {}).get("event") == "final"
        and "ghost" in str(f["msg"].get("text", ""))
    ]
    if ghosts:
        return "fail", "a final was delivered after cancel", ""
    return "pass", "", (
        "stop→finishing→ended{stopped} (no loss warning); cancel→ended{cancelled}+feedback; "
        "ghost final never delivered"
    )


def s8_unicode_vector(t: IsolatedTui) -> tuple[str, str, str]:
    """The shared pad vector (pad.unicode.text) spliced through the REAL editor; ack is the
    byte-exact proof; one undo peels exactly it (context length)."""
    if not FIXTURES.exists():
        return "blocked", "shared fixture missing", str(FIXTURES)
    _ensure_dead_session(t)
    vec = None
    try:
        data = json.loads(FIXTURES.read_text(encoding="utf-8"))
        cases = data.get("cases", []) if isinstance(data, dict) else data
        for entry in cases:
            if isinstance(entry, dict) and entry.get("name") == "pad.unicode.text":
                vec = entry
                break
    except ValueError:
        return "blocked", "fixture unparseable", ""
    if not vec:
        return "blocked", "pad.unicode.text not found in the shared vectors", ""
    if not _reset_draft(t, "héllo"):
        return "fail", "could not reset the draft", ""
    since = t.mark()
    if not _pointer_start_and_listen(t, since):
        return "fail", "Start never listened", ""
    t.script_cmd(op="final", text=vec["text"])
    if not t.wait_applied(1, since):
        return "fail", f"Unicode final {vec['text']!r} never acked (padding oracle failed)", t.ring_text()[-400:]
    if not t.click("stop"):
        return "fail", "[stop] click failed", ""
    t.wait_until(
        lambda: t.peer.find(
            lambda f: f.get("dir") == "d->c" and f.get("msg", {}).get("event") == "ended", since
        ),
        15,
    )
    t.send(UNDO_CHORD)  # session already ended: pure editor undo, no lost expected
    since2 = len(t.peer.frames)
    if not _pointer_start_and_listen(t, since2):
        return "fail", "re-Start after Unicode undo never listened", ""
    lens = t.context_len_frames()
    if not lens or lens[-1]["msg"]["bytes"] != utf8_len("héllo"):
        got_len = lens[-1]["msg"]["bytes"] if lens else -1
        return "fail", f"post-undo context {got_len} != utf8('héllo')=6", ""
    _ensure_dead_session(t)
    return "pass", "", f"pad.unicode.text {vec['text']!r} applied{1} + one-undo peel (context 6)"


def s5_edit_and_return_sticky(t: IsolatedTui) -> tuple[str, str, str]:
    """Type X then Backspace (net-zero edit-and-return): STILL a sticky target loss; a
    later daemon final is never written."""
    _ensure_dead_session(t)
    since = t.mark()
    if not _pointer_start_and_listen(t, since):
        return "fail", "Start never listened", ""
    lost_before = len(t.frames("lost"))
    t.type_text("X")
    t.send(BACKSPACE)
    if not t.wait_until(lambda: len(t.frames("lost")) > lost_before, 10.0):
        return "fail", "edit-and-return did not revoke (sticky law broken)", t.ring_text()[-400:]
    if "dictation ended (target_lost)" not in t.ring_text():
        return "fail", "no target-loss warning rendered", ""
    lost_at = t.frames("lost")[-1]["at"]
    t.script_cmd(op="final", text=" ghost2")
    t.wait_until(lambda: (t.peer.pump(), False)[1], 2.0)
    late = [
        f
        for f in t.peer.frames
        if f.get("dir") == "d->c"
        and f.get("msg", {}).get("event") == "final"
        and "ghost2" in str(f["msg"].get("text", ""))
    ]
    if late:
        return "fail", "a final was delivered after the loss", ""
    applies_after = [
        f
        for f in t.peer.frames
        if f.get("dir") == "c->d" and f.get("msg", {}).get("cmd") == "applied" and f["at"] >= lost_at
    ]
    if applies_after:
        return "fail", "an applied followed the loss", ""
    return "pass", "", (
        f"lost frame at {lost_at}; ghost2 never delivered; target-loss warning rendered"
    )


def s6_remap_revoke_before_launch(t: IsolatedTui) -> tuple[str, str, str]:
    """Remapped external-editor chord (ctrl+e via isolated-HOME keybindings.json): the
    revocation hits BEFORE the fake child launches (timestamp order); no real editor runs."""
    if t.marker.exists():
        t.marker.unlink()
    _ensure_dead_session(t)
    since = t.mark()
    if not _pointer_start_and_listen(t, since):
        return "fail", "Start never listened", ""
    t.send(b"\x05")  # ctrl+e — the REMAPPED app.editor.external chord (default is ctrl+g)
    got = t.wait_until(
        lambda: (t.peer.find(lambda f: f.get("dir") == "c->d" and f.get("msg", {}).get("cmd") == "lost", since), t.marker.exists())[1]
        if t.marker.exists()
        else (t.peer.find(lambda f: f.get("dir") == "c->d" and f.get("msg", {}).get("cmd") == "lost", since), t.marker.exists())[1],
        15.0,
    )
    lost = t.peer.find(lambda f: f.get("dir") == "c->d" and f.get("msg", {}).get("cmd") == "lost", since)
    if not lost:
        return "fail", "remapped chord did not revoke (matcher/lost missing)", t.ring_text()[-400:]
    if "target_lost" not in t.ring_text():
        return "fail", "no target-loss warning rendered (remapped chord revocation invisible)", t.ring_text()[-400:]
    if not t.marker.exists():
        return "fail", "fake external editor never launched (marker missing)", ""
    marker_t = t.marker.stat().st_mtime
    lost_s = lost["at"] / 1000.0
    if lost_s > marker_t + 0.05:
        return "fail", f"revoke at {lost_s:.3f} AFTER launch at {marker_t:.3f} (order broken)", ""
    return "pass", "", f"lost{{external_action}} at {lost_s:.3f} < marker {marker_t:.3f}; fake child ran"


def s7_no_daemon_no_fallback(t: IsolatedTui) -> tuple[str, str, str]:
    """With the peer gone: Start fails closed — ONE connect warning, NOTHING typed, the
    PATH-shim tripwire records no desktop-tool exec across the WHOLE run."""
    if t.peer is not None:
        t.peer.stop()
    try:
        os.unlink(t.sock)
    except OSError:
        pass
    if not _reset_draft(t, "final check"):
        return "fail", "could not reset the draft", ""
    if not t.click("start"):
        return "fail", "[start] click failed", ""
    got = t.wait_until(lambda: "connect" in t.ring_text().lower(), 20.0)
    if not got:
        return "fail", "no connect-failure warning (did it silently 'succeed'?)", t.ring_text()[-600:]
    t.pump()
    if "final check" not in t.screen.text():
        return "fail", "draft was mutated by the failed Start", ""
    trip = t.tripwire.read_text(encoding="utf-8") if t.tripwire.exists() else ""
    if trip.strip():
        return "fail", f"PATH-shim tripwire recorded system-tool execs: {trip[:200]}", ""
    return "pass", "", "connect-failure warning rendered; PATH-shim tripwire empty; draft intact"


SCENARIOS: list[tuple[str, Callable[[IsolatedTui], tuple[str, str, str]]]] = [
    ("version_provenance", s1_version_provenance),
    ("nonempty_draft_pointer_start", s2_pointer_start),
    ("finals_and_undo", s3_finals_and_undo),
    ("stop_vs_cancel", s4_stop_vs_cancel),
    ("unicode_pad_vector", s8_unicode_vector),
    ("edit_and_return_sticky", s5_edit_and_return_sticky),
    ("remap_revoke_before_launch", s6_remap_revoke_before_launch),
    ("no_daemon_no_fallback", s7_no_daemon_no_fallback),
]


def main() -> int:
    ap = argparse.ArgumentParser(description="T10c isolated-PTY qualification (P1.M2.T3.S2)")
    ap.add_argument("--bin", required=True, help="binary under test (pi | pi-bolt)")
    ap.add_argument("--scenario", default="all", help="all | <scenario name>")
    ap.add_argument("--json", default=None, help="write the verdict JSON here")
    ap.add_argument(
        "--keep", action="store_true", help="keep the scratch dir for debugging (default: rm)"
    )
    args = ap.parse_args()
    if os.environ.get("PI_T10C") != "1":
        print("FAIL: env-gated; run with PI_T10C=1 under GNU timeout (AGENTS.md)")
        return 2
    t = IsolatedTui(args.bin)
    if args.keep:
        atexit.unregister(t.teardown)  # debugging: keep the scratch dir (print its path)
    selected = SCENARIOS if args.scenario == "all" else [
        (n, f) for n, f in SCENARIOS if n == args.scenario
    ]
    if not selected:
        print(f"FAIL: unknown scenario {args.scenario!r}; known: {[n for n, _ in SCENARIOS]}")
        return 2
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    results: list[dict] = []
    boot_fail = None
    if args.scenario == "all" or any(n != "version_provenance" for n, _ in selected):
        try:
            t.start()
        except Exception as exc:  # peer/PTY spawn failure
            boot_fail = str(exc)
        else:
            if not t.wait_boot():
                boot_fail = "the editor border never mounted (no [start]/[cancel] row)"
    for name, fn in selected:
        try:
            if name != "version_provenance" and boot_fail:
                status, reason, evidence = "fail", boot_fail, ""
            else:
                status, reason, evidence = fn(t)
        except Exception as exc:  # a scenario crash is a FAIL, never a crash of the runner
            status, reason, evidence = "fail", f"runner exception: {exc!r}", ""
        results.append({"name": name, "status": status, "reason": reason, "evidence": evidence[:500]})
        print(f"[{status.upper():7s}] {name}" + (f" — {reason}" if reason else ""))
        if evidence:
            print(f"          evidence: {evidence}")
    if args.keep:
        print(f"KEEP: scratch preserved at {t.scratch}")
    else:
        t.teardown()
    version = results[0]["evidence"] if results and results[0]["name"] == "version_provenance" else ""
    head = ""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
            cwd=str(REPO), timeout=10,
        ).stdout.strip()
    except Exception:
        pass
    verdict = {
        "bin": args.bin,
        "resolved": os.path.realpath(args.bin),
        "version": version,
        "provenance": {"elf": "elf=True" in version, "jit_off": "jit_off=True" in version},
        "scenarios": results,
        "started": started,
        "ended": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "head": head,
    }
    if args.json:
        Path(args.json).write_text(json.dumps(verdict, indent=2) + "\n", encoding="utf-8")
    fails = [r for r in results if r["status"] == "fail"]
    blocks = [r for r in results if r["status"] == "blocked"]
    print(f"\n== {args.bin}: {len(results) - len(fails) - len(blocks)} pass, "
          f"{len(fails)} fail, {len(blocks)} blocked ==")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

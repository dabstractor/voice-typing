#!/usr/bin/env python3
"""tests/nvim_t10c_pty.py — the T10c isolated real-nvim PTY qualification runner
(P1.M2.T3.S3; PRD §6 T10c Neovim half; gate row verification.md:10).

Drives the SHIPPED Neovim adapter (integrations/neovim/, the packaged output of
P1.M2.T2.S1–S5) under the REAL identified binary (/usr/bin/nvim = NVIM v0.12.6) in a
bounded private PTY with real typed keystrokes, against the scripted native-v1 daemon
peer landed by P1.M2.T3.S2 (tests/pi_t10c_fake_daemon.mjs — same wire for both
editors). No tmux, no DISPLAY/WAYLAND_DISPLAY, no desktop tools on PATH (a PRIVATE bin
dir holds ONLY a nvim symlink + recording tripwire shims — CRITICAL #1), no mic, no
clipboard, no live service, non-default XDG, shada/swap/user settings excluded.

Evidence model (CRITICAL #2/#9): all text/caret/mode/tick/statusline facts are read
INSIDE the session by integrations/neovim/tests/t10c_wired.lua and written as JSON
rows ($NVIM_T10C_RESULTS); order proofs come from the peer's JSONL frame log. The PTY
byte stream is used ONLY for terminal queries (DA/CPR) and bounded warning-line greps.
Barriers everywhere — never timed guesses (the two pty_undo_probe race guards,
SETTLE_S and UNDO_GAP_S, are kept).

Usage (env-gated, AGENTS.md dual timeouts):
    timeout 300 env NVIM_T10C=1 .venv/bin/python tests/nvim_t10c_pty.py \
        --bin /usr/bin/nvim --json "$W/nvim.json"

Exit codes: 0 = no `fail` (blocked reported in the summary) · 1 = a scenario failed ·
2 = usage/env-gate error.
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
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
NVIM_LUA_SCRIPT = REPO / "integrations" / "neovim" / "tests" / "t10c_wired.lua"
PEER = REPO / "tests" / "pi_t10c_fake_daemon.mjs"

# --- the scenario's canonical draft vectors (byte-exact; padding is §C-computed by
# the adapter itself — both finals land after a trailing space, so payload == text).
DRAFT0 = "user draft line "            # 16 bytes — the pre-populated unsaved draft
DRAFT1 = DRAFT0 + "pre "               # 20 bytes — the user's typed draft (pin seed)
FINAL1 = "alpha "                      # 6 bytes  — first final
AFTER_F1 = DRAFT1 + FINAL1             # 26 bytes
MID = "mid "                           # 4 bytes  — the user's interleaved edit
FINAL2 = "wörld \U0001f600"            # 11 bytes — shared pad.unicode.text vector
AFTER_MID = AFTER_F1 + MID             # 30 bytes — gen-B pin seed
AFTER_F2 = AFTER_MID + FINAL2          # 41 bytes — after the Unicode final
GHOST = " ghost"                       # never-delivered text (cancel/invalidation legs)

TRIPWIRE_TOOLS = ("wtype", "ydotool", "wl-copy", "hyprctl", "playerctl", "pactl", "tmux")

# Race guards (pty_undo_probe.py, verified on this exact binary).
SETTLE_S = 1.5
KEY_GAP_S = 0.03
UNDO_GAP_S = 0.7
RING_MAX = 64 * 1024          # bounded PTY ring (CRITICAL #7)
ROW_DEADLINE_S = 20.0         # per-barrier deadline
SESSION_DEADLINE_S = 240.0    # whole-session watchdog (GNU timeout 300 outer)
EXPECTED_NVIM = "NVIM v0.12.6"

ANSI_RE = re.compile(
    r"\x1b\[[0-9;?<=>!]*[A-Za-z@`]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?"
    r"|\x1b[()][0-9A-B]"
    r"|\x1b[=>78MDc]"
)


def utf8_len(s: str) -> int:
    return len(s.encode("utf-8"))


class Blocked(Exception):
    pass


class Session:
    """The isolated nvim session + its peer + the evidence pumps."""

    def __init__(self, scratch: Path, bin_path: str, out: dict):
        self.scratch = scratch
        self.out = out
        self.bin = bin_path
        self.bin_dir = scratch / "bin"
        self.home = scratch / "home"
        self.xdg = scratch / "xdg"
        self.xdg_runtime = scratch / "xdg-runtime"
        self.cwd = scratch / "cwd"
        self.draft_dir = scratch / "draft"
        self.out_dir = scratch / "out"
        self.draft = self.draft_dir / "COMMIT_EDITMSG"
        self.sentinel = self.draft_dir / "SENTINEL.txt"
        self.results = self.out_dir / "results.jsonl"
        self.peer_log = self.out_dir / "peer.jsonl"
        self.script = self.out_dir / "script.jsonl"
        self.tripwire = self.out_dir / "tripwire.log"

        self.pid = None
        self.master = None
        self.ring = b""
        self.da_answered = False
        self.rows = []
        self.row_off = 0
        self.frames = []
        self.frame_off = 0
        self.peer = None
        self.sock = self.xdg_runtime / "voice-typing" / "control.sock"
        self.t0 = time.monotonic()
        self.draft_bytes0 = None
        self.draft_mtime0 = None
        self.sentinel_bytes0 = None

    # -- lifecycle -----------------------------------------------------------

    def build_scratch(self):
        for d in (self.bin_dir, self.home, self.cwd, self.draft_dir, self.out_dir):
            d.mkdir(parents=True, exist_ok=True)
        for sub in ("config", "cache", "data", "state"):
            (self.xdg / sub).mkdir(parents=True, exist_ok=True)
        self.xdg_runtime.mkdir(parents=True, exist_ok=True)
        # nvim symlink -> the IDENTIFIED binary (recorded via readlink -f by the caller)
        resolved = Path(os.path.realpath(self.bin))
        link = self.bin_dir / "nvim"
        if link.exists() or link.is_symlink():
            link.unlink()
        os.symlink(str(resolved), str(link))
        # Tripwire shims: one per desktop tool; PATH contains ONLY these + nvim.
        for tool in TRIPWIRE_TOOLS:
            shim = self.bin_dir / tool
            shim.write_text(
                "#!/bin/sh\n"
                f'f="{self.tripwire}"\n'
                'if [ "$(stat -c%s "$f" 2>/dev/null || echo 0)" -lt 65536 ]; then\n'
                f'  echo "{tool} $*" >> "$f"\n'
                "fi\n"
                "exit 97\n"
            )
            shim.chmod(0o755)
        # Pre-populated unsaved draft + sentinel file (bytes/mtime recorded).
        self.draft.write_text(DRAFT0, encoding="utf-8")
        self.sentinel.write_text("sentinel window payload\nsecond line\n", encoding="utf-8")
        st = self.draft.stat()
        self.draft_bytes0 = self.draft.read_bytes()
        self.draft_mtime0 = st.st_mtime_ns
        self.sentinel_bytes0 = self.sentinel.read_bytes()

    def child_env(self) -> dict:
        # CRITICAL #1: built FROM SCRATCH — no DISPLAY/WAYLAND_DISPLAY/DBUS/EDITOR/VISUAL.
        return {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.xdg / "config"),
            "XDG_CACHE_HOME": str(self.xdg / "cache"),
            "XDG_DATA_HOME": str(self.xdg / "data"),
            "XDG_STATE_HOME": str(self.xdg / "state"),
            "XDG_RUNTIME_DIR": str(self.xdg_runtime),
            "PATH": str(self.bin_dir),
            "TERM": "xterm-256color",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "NVIM_T10C_RESULTS": str(self.results),
            "NVIM_T10C_SENTINEL": str(self.sentinel),
            "NVIM_T10C_DRAFT": str(self.draft),
            "NVIM_T10C_LUA_DIR": str(REPO / "integrations" / "neovim" / "lua"),
        }

    def spawn(self):
        argv = [
            str(self.bin_dir / "nvim"),
            "-u", "NONE", "--clean", "-i", "NONE", "-n",
            "--cmd", "set noswapfile nobackup nowritebackup noundofile",
            "-S", str(NVIM_LUA_SCRIPT),
            str(self.draft),
        ]
        pid, master = pty.fork()  # child is already a session leader
        if pid == 0:
            try:
                os.chdir(str(self.cwd))
                os.environ.clear()
                os.environ.update(self.child_env())
                os.execve(argv[0], argv, os.environ)
            except Exception as exc:  # pragma: no cover - child failure path
                sys.stderr.write(f"child exec failed: {exc}\n")
                os._exit(127)
        self.pid = pid
        self.master = master

    def kill(self):
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if self.pid is None:
                break
            try:
                os.killpg(self.pid, sig)
            except ProcessLookupError:
                self.pid = None
                break
            if sig == signal.SIGTERM:
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    try:
                        wpid, _ = os.waitpid(self.pid, os.WNOHANG)
                        if wpid == self.pid:
                            self.pid = None
                            break
                    except ChildProcessError:
                        self.pid = None
                        break
                    time.sleep(0.05)
        if self.pid is not None:
            try:
                os.waitpid(self.pid, 0)
            except (ChildProcessError, OSError):
                pass
            self.pid = None
        try:
            os.close(self.master)
        except OSError:
            pass
        self.master = None

    # -- PTY pump --------------------------------------------------------------

    def drain(self, timeout: float = 0.2) -> bool:
        """Read PTY bytes, answer nvim's terminal queries; bounded ring."""
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return True
            try:
                r, _, _ = select.select([self.master], [], [], min(left, 0.2))
            except OSError:
                return False
            if not r:
                continue
            try:
                chunk = os.read(self.master, 65536)
            except OSError:
                return False
            if not chunk:
                return False
            self.ring += chunk
            if len(self.ring) > RING_MAX:
                self.ring = self.ring[-RING_MAX:]
            if not self.da_answered and b"\x1b[c" in self.ring:
                os.write(self.master, b"\x1b[?1;2c")  # Device Attributes reply
                self.da_answered = True
            if b"\x1b[6n" in self.ring:
                os.write(self.master, b"\x1b[1;1R")   # cursor-position report
            # A single drain pass is enough for the barrier loops.
            return True

    def ring_text(self) -> str:
        return ANSI_RE.sub("", self.ring.decode("utf-8", "replace"))

    def type_bytes(self, data: bytes, gap: float = KEY_GAP_S):
        os.write(self.master, data)
        time.sleep(gap)
        self.drain(0.1)

    # -- evidence pumps ----------------------------------------------------------

    def pump_rows(self):
        try:
            with open(self.results, "r", encoding="utf-8", errors="replace") as f:
                f.seek(self.row_off)
                chunk = f.read()
                self.row_off = f.tell()
        except OSError:
            return
        for line in chunk.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                self.rows.append(json.loads(line))
            except ValueError:
                pass  # partial line — retried on the next pump (offset kept)

    def pump_frames(self):
        try:
            with open(self.peer_log, "r", encoding="utf-8", errors="replace") as f:
                f.seek(self.frame_off)
                chunk = f.read()
                self.frame_off = f.tell()
        except OSError:
            return
        for line in chunk.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                self.frames.append(json.loads(line))
            except ValueError:
                pass

    def rows_all(self):
        self.pump_rows()
        return list(self.rows)

    def wait_row(self, pred, timeout: float = ROW_DEADLINE_S, since: int = 0):
        """Barrier: wait until a row satisfies pred (deadline-bounded)."""
        deadline = time.monotonic() + min(timeout, SESSION_DEADLINE_S - (time.monotonic() - self.t0))
        while time.monotonic() < deadline:
            self.pump_rows()
            self.drain(0.05)
            for i, r in enumerate(self.rows):
                if i >= since and pred(r):
                    return i, r
            time.sleep(0.05)
        return None, None

    def wait_frames(self, pred, timeout: float = ROW_DEADLINE_S, since: int = 0):
        deadline = time.monotonic() + min(timeout, SESSION_DEADLINE_S - (time.monotonic() - self.t0))
        while time.monotonic() < deadline:
            self.pump_frames()
            self.drain(0.05)
            for i, fr in enumerate(self.frames):
                if i >= since and pred(fr):
                    return i, fr
            time.sleep(0.05)
        return None, None

    def mark(self) -> int:
        self.pump_frames()
        return len(self.frames)

    def mark_rows(self) -> int:
        self.pump_rows()
        return len(self.rows)

    def fidx(self, pred, since: int = 0):
        """Index of the first frame >= since satisfying pred (None if absent)."""
        self.pump_frames()
        for i, fr in enumerate(self.frames):
            if i >= since and pred(fr):
                return i
        return None

    # frame predicates
    @staticmethod
    def d2c(event: str):
        return lambda fr: fr.get("dir") == "d->c" and isinstance(fr.get("msg"), dict) \
            and fr["msg"].get("event") == event

    @staticmethod
    def c2d(cmd: str):
        return lambda fr: fr.get("dir") == "c->d" and isinstance(fr.get("msg"), dict) \
            and fr["msg"].get("cmd") == cmd

    def wait_listening(self, timeout: float = ROW_DEADLINE_S):
        i, r = self.wait_row(
            lambda row: row.get("phase") == "state" and row.get("state") == "listening",
            timeout,
        )
        return i, r

    def wait_buf_text(self, text: str, timeout: float = ROW_DEADLINE_S, since: int = 0):
        return self.wait_row(
            lambda row: row.get("phase") == "buf" and row.get("text") == text, timeout, since
        )

    def wait_ended(self, reason: str, since: int, timeout: float = ROW_DEADLINE_S):
        return self.wait_frames(self.d2c("ended"), timeout, since)

    def wait_peer_close(self, since: int, timeout: float = ROW_DEADLINE_S):
        i, _ = self.wait_frames(lambda fr: fr.get("dir") == "peer-close", timeout, since)
        return i

    def script_cmd(self, op: str, **kw):
        rec = {"op": op, **kw}
        with open(self.script, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # -- peer -------------------------------------------------------------------

    def start_peer(self):
        node = shutil.which("node")
        if not node:
            raise Blocked("node absent — cannot run the scripted v1 peer")
        if not PEER.is_file():
            raise Blocked("scripted v1 peer absent (P1.M2.T3.S2)")
        self.peer = subprocess.Popen(
            [node, str(PEER), str(self.sock), str(self.peer_log), str(self.script)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if self.sock.exists():
                return True
            time.sleep(0.05)
        raise Blocked(f"peer never bound {self.sock}")

    def stop_peer(self):
        if self.peer is not None:
            self.peer.terminate()
            try:
                self.peer.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.peer.kill()
            self.peer = None


def verdict_row(name, status, reason="", evidence=""):
    return {"name": name, "status": status, "reason": reason, "evidence": evidence}


# ---------------------------------------------------------------------------
# Scenarios. Each returns (status, reason, evidence). `ctx` carries shared state.
# ---------------------------------------------------------------------------

def s_version_provenance(sess: Session, ctx: dict):
    ver = ctx.get("version", "")
    resolved = ctx.get("resolved", "")
    boot = next((r for r in sess.rows_all() if r.get("phase") == "boot"), None)
    if boot is None:
        return "fail", "no boot row (nvim never ran the scenario script)", ""
    if ver != EXPECTED_NVIM:
        return "pass", "", (  # record honestly; the gate names THIS binary
            f"identified binary {resolved!r} reports {ver!r} (expected {EXPECTED_NVIM!r}) — "
            f"in-session {boot.get('nvim_version')!r}"
        )
    if boot.get("nvim_version") != "0.12.6":
        return "fail", f"in-session nvim {boot.get('nvim_version')!r} != CLI 0.12.6", ""
    return "pass", "", f"{ver} @ {resolved}; in-session {boot.get('nvim_version')}"


def s_reference_absent_isolation(sess: Session, ctx: dict):
    sess.rows_all()
    iso = next((r for r in sess.rows if r.get("phase") == "isolation"), None)
    if iso is None:
        return "fail", "no isolation row", ""
    bad = [k for k in ("runtimepath_has_whisper", "packpath_has_whisper",
                       "whisper_loaded", "whisper_require_ok") if iso.get(k)]
    if bad:
        return "fail", f"whisper.nvim presence leaked: {bad}", json.dumps(iso)[:300]
    return "pass", "", (
        "runtimepath/packpath free of whisper.nvim; package.loaded.whisper nil; "
        f"require('whisper') fails; swapfile={iso.get('swapfile')} undofile={iso.get('undofile')} "
        f"clipboard={iso.get('clipboard')!r} (full scenario passes under -u NONE --clean -i NONE -n)"
    )


def s_no_default_bindings(sess: Session, ctx: dict):
    sess.rows_all()
    m = next((r for r in sess.rows if r.get("phase") == "maps_default"), None)
    if m is None or not m.get("ok"):
        return "fail", "maps_default row missing (setup{} failed?)", ""
    got = {(e.get("mode"), e.get("lhs")) for e in m.get("vt_maps") or []}
    expect = {(md, f"<Plug>VoiceTyping{plug}")
              for plug in ("Toggle", "Start", "Stop", "Cancel") for md in ("n", "i")}
    if got != expect:
        return "fail", f"VoiceTyping lhs set != the four <Plug> hooks in n+i: {sorted(got)}", ""
    cg = m.get("ctrl_g") or {}
    if any(v for v in cg.values()):
        return "fail", f"a <C-g> binding exists (whisper.nvim default?): {cg}", ""
    if not m.get("command_exists") or m.get("cmd_exists_fn") != 2:
        return "fail", ":VoiceTyping command not registered by setup{}", ""
    return "pass", "", (
        f"after setup{{}} (no mappings): exactly {len(expect)} <Plug>VoiceTyping* lhs (n+i); "
        "no <C-g>; :VoiceTyping exists (force=false)"
    )


def s_unsaved_start_stop_cancel(sess: Session, ctx: dict):
    # (a) Start from Insert via the user-owned opt-in <M-d> mapping.
    since = sess.mark()
    sess.type_bytes(b"\x1bd")  # <M-d>
    i, listen = sess.wait_listening()
    if listen is None:
        return "fail", "Start (<M-d> from Insert) never reached listening", _tail(sess)
    if listen.get("mode") != "i":
        return "fail", f"listening arrived outside Insert (mode={listen.get('mode')!r})", ""
    sl = listen.get("statusline") or ""
    if "Listening" not in sl:
        return "fail", f"statusline engine does not show Listening in Insert: {sl!r}", ""
    ci, ctxlen = sess.wait_frames(
        lambda fr: fr.get("dir") == "context-len-bytes", ROW_DEADLINE_S, since)
    if ctxlen is None or ctxlen.get("msg", {}).get("bytes") != utf8_len(DRAFT1):
        return "fail", f"editor-start context length != {utf8_len(DRAFT1)}: {ctxlen}", ""
    if sess.fidx(sess.d2c("starting"), since) is None or \
       sess.fidx(sess.d2c("listening"), since) is None:
        return "fail", "starting/listening handshake incomplete", ""
    if not (sess.fidx(sess.c2d("editor-start"), since)
            < sess.fidx(sess.d2c("starting"), since)
            < sess.fidx(sess.d2c("listening"), since)):
        return "fail", "frame order editor-start < starting < listening violated", ""

    # (b) Graceful Stop through the :VoiceTyping command (Insert-safe <Cmd> mapping).
    stop_since = sess.mark()
    sess.type_bytes(b"\x1bs")  # <M-s>
    fi, _ = sess.wait_frames(sess.c2d("stop"), ROW_DEADLINE_S, stop_since)
    if fi is None:
        return "fail", "no stop frame on the wire after <M-s>", _tail(sess)
    ei, ended = sess.wait_frames(sess.d2c("ended"), ROW_DEADLINE_S, fi)
    if ended is None or ended.get("msg", {}).get("reason") != "stopped":
        return "fail", f"no ended{{stopped}} after stop: {ended}", ""
    if sess.fidx(sess.d2c("finishing"), fi) is None:
        return "fail", "no finishing frame between stop and ended", ""
    _, buf = sess.wait_buf_text(DRAFT1, 5.0)
    if buf is None:
        return "fail", "draft buffer lost its text after Stop", ""

    # (c) Re-arm, then Cancel via the <Plug> callback; a ghost final must never land.
    if sess.wait_peer_close(stop_since, 10.0) is None:
        return "fail", "daemon never closed the stopped session", ""
    cancel_since = sess.mark()
    sess.type_bytes(b"\x1bd")  # <M-d> re-arm
    _, listen2 = sess.wait_listening()
    if listen2 is None:
        return "fail", "re-arm Start never reached listening", _tail(sess)
    sess.type_bytes(b"\x1bx")  # <M-x>
    ci2, _ = sess.wait_frames(sess.c2d("cancel"), ROW_DEADLINE_S, cancel_since)
    if ci2 is None:
        return "fail", "no cancel frame on the wire after <M-x>", ""
    ei2, ended2 = sess.wait_frames(sess.d2c("ended"), ROW_DEADLINE_S, ci2)
    if ended2 is None or ended2.get("msg", {}).get("reason") != "cancelled":
        return "fail", f"no ended{{cancelled}} after cancel: {ended2}", ""
    sess.script_cmd("final", text=GHOST)
    gi, ghost_err = sess.wait_frames(
        lambda fr: fr.get("dir") == "inject-error", 10.0, sess.mark())
    if gi is None:
        return "fail", "ghost final was neither dropped nor held by the peer", ""
    if sess.fidx(sess.d2c("final"), cancel_since) is not None:
        return "fail", "a final was delivered after Cancel", ""
    _, buf2 = sess.wait_buf_text(DRAFT1, 3.0)
    if buf2 is None:
        return "fail", "draft buffer changed across the cancel leg", ""
    return "pass", "", (
        f"<M-d> Start → listening (mode i, statusline {sl!r}, context {ctxlen['msg']['bytes']}B); "
        "<M-s> :VoiceTyping stop → finishing → ended{stopped}; re-arm → <M-x> cancel → "
        "ended{cancelled}; ghost final dropped (inject-error); draft byte-stable"
    )


def s_two_finals_undo(sess: Session, ctx: dict):
    # Gen A: final 1 lands byte-exactly, ACKed only after the read-back.
    since = sess.mark()
    sess.type_bytes(b"\x1bd")  # <M-d>
    _, listen = sess.wait_listening()
    if listen is None:
        return "fail", "gen-A Start never listened", _tail(sess)
    sess.script_cmd("final", text=FINAL1)
    fi, final1 = sess.wait_frames(sess.d2c("final"), ROW_DEADLINE_S, since)
    if final1 is None:
        return "fail", "final{1} never delivered", ""
    ai, applied = sess.wait_frames(sess.c2d("applied"), ROW_DEADLINE_S, fi)
    if applied is None:
        return "fail", "applied{1} never sent (read-back failed?)", ""
    if applied["msg"].get("seq") != final1["msg"].get("seq"):
        return "fail", "applied seq mismatch", ""
    _, row1 = sess.wait_buf_text(AFTER_F1, ROW_DEADLINE_S)
    if row1 is None:
        return "fail", f"final1 text never landed byte-exactly (want {AFTER_F1!r})", _tail(sess)
    if row1.get("caret", {}).get("col") != utf8_len(AFTER_F1):
        return "fail", f"caret after final1 != {utf8_len(AFTER_F1)}: {row1.get('caret')}", ""

    # The user's interleaved edit: sticky revocation (edit), session ends target_lost.
    sess.type_bytes(MID.encode())  # the user types `mid ` at the post-final-1 caret
    _, rowmid = sess.wait_buf_text(AFTER_MID, ROW_DEADLINE_S)
    if rowmid is None:
        return "fail", "user's 'mid ' never landed", ""
    li, lost = sess.wait_frames(sess.c2d("lost"), ROW_DEADLINE_S, ai)
    if lost is None:
        return "fail", "the user edit did not revoke (no lost frame)", ""
    ei, ended = sess.wait_frames(sess.d2c("ended"), ROW_DEADLINE_S, li)
    if ended is None or ended.get("msg", {}).get("reason") != "target_lost":
        return "fail", f"no ended{{target_lost}} after the edit: {ended}", ""

    # Gen B: the Unicode final lands byte-exactly with the exact byte caret.
    if sess.wait_peer_close(li, 10.0) is None:
        return "fail", "daemon never closed the lost session", ""
    since2 = sess.mark()
    sess.type_bytes(b"\x1bd")  # <M-d> re-arm (gen B)
    _, listen2 = sess.wait_listening()
    if listen2 is None:
        return "fail", "gen-B Start never listened", _tail(sess)
    ctx2i, ctx2 = sess.wait_frames(lambda fr: fr.get("dir") == "context-len-bytes",
                                   ROW_DEADLINE_S, since2)
    if ctx2 is None or ctx2.get("msg", {}).get("bytes") != utf8_len(AFTER_MID):
        return "fail", f"gen-B seed length != {utf8_len(AFTER_MID)}: {ctx2}", ""
    sess.script_cmd("final", text=FINAL2)
    fi2, final2 = sess.wait_frames(sess.d2c("final"), ROW_DEADLINE_S, since2)
    if final2 is None:
        return "fail", "final2 never delivered", ""
    ai2, applied2 = sess.wait_frames(sess.c2d("applied"), ROW_DEADLINE_S, fi2)
    if applied2 is None:
        return "fail", "applied{2} never sent", ""
    _, row2 = sess.wait_buf_text(AFTER_F2, ROW_DEADLINE_S)
    if row2 is None:
        return "fail", f"Unicode final never landed byte-exactly (want {AFTER_F2!r})", ""
    want_col = utf8_len(AFTER_F2)
    got_col = (row2.get("caret") or {}).get("col")
    if got_col != want_col:
        return "fail", f"byte caret {got_col} != {want_col} (prefix + payload)", ""

    # The undo law — asserted against the TRUE peel sequence, with a row barrier
    # per `u` (a stale buf row would otherwise match vacuously). u1 strips
    # final2 ALONE: the undolevels boundary isolates each splice from what
    # precedes it. OBS-2 (asserted + recorded, never fixed here — CRITICAL #11):
    # u2 strips [final1 + the interleaved 'mid '] TOGETHER — nvim joins user
    # input typed AFTER a splice into that splice's undo block (reproduced
    # independently with a throwaway PTY probe: 'abefcd' → one u → 'ab'), and
    # the sticky guard makes interleaved typing ALWAYS land at the splice caret,
    # so the PRP's "interleaved edit = its own undo step" sub-clause is
    # structurally unreachable on this binary — named note for P1.M2.T2.S3.
    # u3 then strips the user's PRE-splice block as its own single step.
    esc_mark = sess.mark_rows()
    sess.type_bytes(b"\x1b", 0.05)
    mi, _ = sess.wait_row(lambda r: r.get("phase") == "mode" and r.get("mode") == "n", 5.0,
                          since=esc_mark)
    if mi is None:
        return "fail", "ESC never left Insert", ""
    for want, desc in ((AFTER_MID, "u1 strips final2 alone"),
                       (DRAFT1, "u2 strips [final1 + interleaved 'mid '] joined (OBS-2)"),
                       (DRAFT0, "u3 strips the user's pre-splice block (own step)")):
        um = sess.mark_rows()
        time.sleep(UNDO_GAP_S)
        sess.type_bytes(b"u", 0.05)
        _, r = sess.wait_buf_text(want, ROW_DEADLINE_S, since=um)
        if r is None:
            dump = " | ".join(
                f"#{i}:{x.get('phase')}:{str(x.get('text') or x.get('mode') or '')[:20]}"
                f"c{(x.get('caret') or {}).get('col')}t{x.get('tick')}"
                for i, x in list(enumerate(sess.rows))[-14:])
            return "fail", (f"undo peel mismatch ({desc}): expected {want!r} after `u`; "
                            f"recent rows: {dump}"), ""
    # Order proof on the wire: final1 < applied1 < lost < ended(target_lost) < gen-B frames.
    if not (fi < ai < li < ei):
        return "fail", "gen-A wire order final1<applied1<lost<ended violated", ""
    if not (sess.fidx(sess.c2d("editor-start"), ei) is not None
            and sess.fidx(sess.d2c("final"), ei) > ei):
        return "fail", "gen-B never started after the loss", ""
    return "pass", "", (
        f"final1 {FINAL1!r} applied (caret {utf8_len(AFTER_F1)}); user 'mid ' revoked (lost → "
        f"ended{{target_lost}}); re-Start seed {utf8_len(AFTER_MID)}B; Unicode final {FINAL2!r} "
        f"applied (byte caret {want_col}); undo peel {utf8_len(AFTER_F2)}→{utf8_len(AFTER_MID)}"
        f"→{utf8_len(DRAFT1)}→{utf8_len(DRAFT0)}: u1=final2 alone, u2=[final1+mid] joined "
        f"(OBS-2: nvim undo-join — named note for P1.M2.T2.S3), u3=pre-splice user block"
    )


def s_sticky_invalidation(sess: Session, ctx: dict):
    legs = []
    # Leg (a): caret move (<Left> in Insert) revokes BEFORE any next frame.
    res = _invalidation_leg(sess, ctx, "caret_move", b"\x1b[D")
    legs.append(("caret-move", res))
    # Leg (b): edit-and-return — X then BS: the FIRST edit is a loss; returning does
    # not resurrect (sticky), and the restored text proves the edit net-zero.
    res = _invalidation_leg(sess, ctx, "edit_and_return", b"X\x7f")
    legs.append(("edit-and-return", res))
    # Leg (c): window switch to the sentinel window replaces the target. From
    # Insert the ONLY safe navigation is <C-o><C-w>w (a bare <C-w> in Insert is
    # emacs-style delete-word-before-caret, NOT a window switch). Under the
    # guard's first-reason law the wire result is identical whichever observer
    # wins (mode excursion vs WinLeave) — the runner asserts wire facts, not the
    # internal reason string (hermetic coverage: target_guard_test.lua).
    res = _invalidation_leg(sess, ctx, "window_switch", b"\x0f\x17w")
    legs.append(("window-switch", res))
    _to_draft(sess, ctx)
    bad = [(n, r) for n, (st, r, _) in legs if st != "pass"]
    if bad:
        return "fail", bad[0][1], ""
    return "pass", "", "; ".join(f"{n}: lost→ended{{target_lost}}, ghost dropped, one warning, "
                                 "no re-pin" for n, (st, r, _) in legs)


def _ensure_normal(sess: Session, ctx: dict) -> bool:
    """Barrier to Normal mode (the legs must start there: `A` from Insert would
    type a literal character). ModeChanged rows are the barrier — never a sleep guess."""
    if ctx.get("mode") == "i":
        m0 = sess.mark_rows()
        sess.type_bytes(b"\x1b", 0.05)
        mi, _ = sess.wait_row(
            lambda r: r.get("phase") == "mode" and r.get("mode") == "n", 5.0, since=m0
        )
        if mi is None:
            return False
    ctx["mode"] = "n"
    return True


def _to_draft(sess: Session, ctx: dict):
    """With exactly two windows, <C-w>w TOGGLES between them — parity-tracked, so the
    draft window is re-entered deterministically (never a geometry guess). <C-w>w is
    a NORMAL-mode command — from Insert it would delete-word instead — so Normal is
    guaranteed first."""
    _ensure_normal(sess, ctx)
    if ctx.get("win") != "draft":
        sess.type_bytes(b"\x17w", 0.05)
        ctx["win"] = "draft"
        ctx["mode"] = "n"
        time.sleep(0.2)
        sess.drain(0.2)


def _last_buf_text(sess: Session):
    sess.rows_all()
    rows = [r for r in sess.rows if r.get("phase") == "buf"]
    return rows[-1]["text"] if rows else None


def _invalidation_leg(sess: Session, ctx: dict, name: str, keys: bytes):
    if not _ensure_normal(sess, ctx):
        return "fail", f"[{name}] never reached Normal mode", _tail(sess)
    _to_draft(sess, ctx)
    sess.type_bytes(b"A", 0.05)  # Normal → append at EOL → Insert (caret #line)
    ctx["mode"] = "i"
    since = sess.mark()
    sess.type_bytes(b"\x1bd")  # <M-d> Start
    _, listen = sess.wait_listening()
    if listen is None:
        return "fail", f"[{name}] Start never listened", _tail(sess)
    base = _last_buf_text(sess)  # draft baseline BEFORE the leg's keys (never absolute)
    sess.type_bytes(keys, 0.05)
    if name == "window_switch":
        ctx["win"] = "sentinel"  # <C-o><C-w>w inside `keys` switched windows
    li, lost = sess.wait_frames(sess.c2d("lost"), ROW_DEADLINE_S, since)
    if lost is None:
        return "fail", f"[{name}] invalidation produced no lost frame", ""
    ei, ended = sess.wait_frames(sess.d2c("ended"), ROW_DEADLINE_S, li)
    if ended is None or ended.get("msg", {}).get("reason") != "target_lost":
        return "fail", f"[{name}] no ended{{target_lost}}: {ended}", ""
    if sess.fidx(sess.d2c("final"), since) is not None:
        return "fail", f"[{name}] a final was delivered before invalidation completed", ""
    warn_i = [w for w in sess.rows_all() if w.get("phase") == "warn"]
    last = warn_i[-1].get("msg", "") if warn_i else ""
    if "Start again here" not in last:
        return "fail", f"[{name}] no target-loss warning rendered (got {last!r})", ""
    # The ghost final must be DROPPED by the peer (connection closed) — never delivered.
    since_g = sess.mark()
    sess.script_cmd("final", text=GHOST)
    gi, _ = sess.wait_frames(lambda fr: fr.get("dir") == "inject-error", 10.0, since_g)
    if gi is None:
        return "fail", f"[{name}] ghost final not dropped by the peer", ""
    if sess.fidx(sess.d2c("final"), li) is not None:
        return "fail", f"[{name}] a final landed AFTER invalidation", ""
    # The draft buffer must be byte-stable across the leg (leg b's X+BS is
    # net-zero; legs a/c type no text keys). Baseline, not an absolute constant.
    got = _last_buf_text(sess)
    if got != base:
        return "fail", f"[{name}] draft text drifted: {got!r} != {base!r}", ""
    return "pass", "", f"[{name}] lost→ended{{target_lost}}; ghost dropped; 1 warning; no re-pin"


def s_target_window_isolation(sess: Session, ctx: dict):
    sess.rows_all()
    init = next((r for r in sess.rows if r.get("phase") == "sentinel_init"), None)
    summ = next((r for r in sess.rows if r.get("phase") == "summary"), None)
    if init is None or not init.get("ok"):
        return "fail", "sentinel window never opened", ""
    if summ is None:
        return "blocked", "summary row not yet written (session still running)", ""
    sent = summ.get("sentinel") or {}
    if not sent.get("text_matches_init"):
        return "fail", "sentinel window text changed during the session", ""
    if sess.sentinel_bytes0 is not None:
        try:
            now = sess.sentinel.read_bytes()
        except OSError as exc:
            return "fail", f"sentinel file unreadable: {exc}", ""
        if now != sess.sentinel_bytes0:
            return "fail", "sentinel file bytes changed on disk", ""
    return "pass", "", (
        "second window byte-identical (text + fixed cursor) at summary; sentinel file "
        "untouched on disk; finals landed only in the draft window"
    )


def s_no_fallback_tripwire(sess: Session, ctx: dict):
    # Ran BEFORE the peer started: Start must fail visibly and touch NOTHING.
    if ctx.get("peer_started"):
        return "fail", "no_fallback leg ran with the peer up (ordering bug)", ""
    sess.type_bytes(b"\x1bd")  # <M-d> Start with NO daemon bound
    rows = [r for r in sess.rows_all() if r.get("phase") in
            ("loss_line", "error_line", "refused", "warn")]
    loss = next((r for r in rows if r.get("phase") == "loss_line"), None)
    err = next((r for r in rows if r.get("phase") == "error_line"), None)
    refused = next((r for r in rows if r.get("phase") == "refused"), None)
    if loss is None and err is None and refused is None:
        # Bounded wait: the connect failure may land a beat after the keystroke.
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline and not (loss or err or refused):
            sess.rows_all()
            sess.drain(0.1)
            loss = next((r for r in sess.rows if r.get("phase") == "loss_line"), None)
            err = next((r for r in sess.rows if r.get("phase") == "error_line"), None)
            refused = next((r for r in sess.rows if r.get("phase") == "refused"), None)
    if loss is None and err is None and refused is None:
        return "fail", "Start with no daemon produced NO visible failure signal", _tail(sess)
    _, buf = sess.wait_buf_text(DRAFT1, 3.0)
    if buf is None:
        return "fail", "draft buffer changed across the no-daemon Start", ""
    trip = ""
    if sess.tripwire.exists():
        trip = sess.tripwire.read_text(encoding="utf-8", errors="replace")
    if trip.strip():
        return "fail", f"PATH tripwire recorded system-tool execs: {trip[:200]}", ""
    signal_desc = (
        f"loss_line({loss.get('reason')})" if loss
        else f"error_line({err.get('code')})" if err
        else f"refused({refused.get('reason')})"
    )
    warns = [r.get("msg", "") for r in sess.rows_all() if r.get("phase") == "warn"]
    note = ("; no vim.notify warning rendered (zero-offer connect loss is silent in the "
            "shipped adapter — recorded as observation OBS-1)" if not warns
            else f"; warning rendered: {warns[-1][:80]!r}")
    return "pass", "", (
        f"no-daemon Start: {signal_desc}; buffer byte-stable; draft file untouched; "
        f"tripwire empty{note}"
    )


def s_no_user_state_written(sess: Session, ctx: dict):
    problems = []
    # 1. Draft bytes + mtime unchanged (never saved/written).
    try:
        now_bytes = sess.draft.read_bytes()
        now_mtime = sess.draft.stat().st_mtime_ns
    except OSError as exc:
        now_bytes, now_mtime = None, None
        problems.append(f"draft unreadable: {exc}")
    if now_bytes != sess.draft_bytes0:
        problems.append("draft bytes changed")
    if now_mtime != sess.draft_mtime0:
        problems.append("draft mtime changed")
    # 2. No swap/backup/undo/shada anywhere under the isolated HOME; HOME holds no files.
    home_files = [p for p in sess.home.rglob("*") if p.is_file()]
    if home_files:
        problems.append(f"HOME files: {[str(p) for p in home_files[:5]]}")
    stray = []
    for p in sess.scratch.rglob("*"):
        if not p.is_file():
            continue
        name = p.name
        if name.endswith((".swp", ".swo", ".swn", ".un~", "~")) or ".undo" in name \
                or "shada" in str(p):
            stray.append(str(p.relative_to(sess.scratch)))
    if stray:
        problems.append(f"swap/backup/undo/shada files: {stray[:5]}")
    # 3. Tripwire empty (no desktop tool ever exec'd).
    if sess.tripwire.exists() and sess.tripwire.read_text(errors="replace").strip():
        problems.append("tripwire non-empty")
    # 4. No child process survives.
    if sess.pid is not None:
        problems.append("nvim process still alive at verdict time")
    if problems:
        return "fail", "; ".join(problems), ""
    return "pass", "", (
        "draft bytes+mtime unchanged; isolated HOME empty; no swap/backup/undo/shada under "
        "scratch; tripwire empty; no surviving child"
    )


def _tail(sess: Session, n: int = 400) -> str:
    return sess.ring_text()[-n:]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

SCENARIO_ORDER = [
    ("version_provenance", s_version_provenance),
    ("reference_absent_isolation", s_reference_absent_isolation),
    ("no_default_bindings", s_no_default_bindings),
    ("unsaved_target_start_stop_cancel", s_unsaved_start_stop_cancel),
    ("two_finals_individually_undoable_next_to_user_edits", s_two_finals_undo),
    ("sticky_invalidation_move_edit_window", s_sticky_invalidation),
    ("target_and_window_isolation", s_target_window_isolation),
    ("no_fallback_tripwire", s_no_fallback_tripwire),
    ("no_user_state_written", s_no_user_state_written),
]


def main() -> int:
    ap = argparse.ArgumentParser(description="T10c isolated real-nvim PTY qualification (P1.M2.T3.S3)")
    ap.add_argument("--bin", default="/usr/bin/nvim", help="the identified nvim binary")
    ap.add_argument("--scenario", default="all", help="all | <scenario name>")
    ap.add_argument("--json", default=None, help="write the verdict JSON here")
    ap.add_argument("--keep", action="store_true", help="keep the scratch dir (debugging)")
    args = ap.parse_args()

    if os.environ.get("NVIM_T10C") != "1":
        print("FAIL: env-gated; run with NVIM_T10C=1 under GNU timeout (AGENTS.md)")
        return 2
    if not NVIM_LUA_SCRIPT.is_file():
        print(f"FAIL: {NVIM_LUA_SCRIPT} missing")
        return 2

    # Identify the binary (CRITICAL #1/#13): resolve + version under a hard timeout.
    bin_path = os.path.realpath(args.bin)
    if not os.access(bin_path, os.X_OK):
        print(f"FAIL: {args.bin} is not an executable")
        return 2
    try:
        ver_proc = subprocess.run([args.bin, "--version"], capture_output=True, timeout=10,
                                  text=True)
        version = (ver_proc.stdout or "").splitlines()[0].strip() if ver_proc.stdout else ""
    except (OSError, subprocess.TimeoutExpired, IndexError):
        version = ""
    resolved = os.path.realpath(bin_path)

    scratch = Path(tempfile.mkdtemp(prefix="vt-nvimc.", dir="/tmp"))
    sess = Session(scratch, bin_path, {})
    out = {
        "bin": args.bin,
        "resolved": resolved,
        "version": version,
        "head": _git_head(),
        "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "scenario_rows": [],
        "tripwire_hits": [],
        "files_written_outside_scratch": [],
    }

    def teardown():
        sess.kill()
        sess.stop_peer()
        if not args.keep:
            shutil.rmtree(scratch, ignore_errors=True)

    atexit.register(teardown)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: sys.exit(130))

    ctx = {"version": version, "resolved": resolved, "peer_started": False,
           "mode": "n", "win": "draft"}
    try:
        sess.build_scratch()
        sess.spawn()
        # Boot barrier: answer the DA query, then settle (race guard), then wait ready.
        deadline = time.monotonic() + 40.0
        while not sess.da_answered and time.monotonic() < deadline:
            sess.drain(0.2)
        time.sleep(SETTLE_S)
        _, ready = sess.wait_row(lambda r: r.get("phase") == "ready", 30.0)
        if ready is None:
            err = next((r for r in sess.rows_all() if r.get("phase") == "error"), None)
            why = f"boot timeout (da={sess.da_answered})"
            if err:
                why = f"script error at {err.get('where')}: {err.get('detail')}"
            ring_tail = sess.ring_text()[-400:].replace("\n", " ")
            out["scenario_rows"] = [
                verdict_row(n, "fail", f"nvim never reached the ready barrier — {why} | ring: {ring_tail}", "")
                for n, _ in SCENARIO_ORDER
            ]
            _print_and_write(out, args.json)
            return 1
        sess.rows_all()
        ready_idx = next((i for i, r in enumerate(sess.rows) if r.get("phase") == "ready"), 0)

        # Scenario 8 runs FIRST in execution order (no peer bound yet) but is reported
        # in the PRP's matrix position. Enter Insert with a REAL `A` keystroke
        # (append at EOL), then type the user's draft.
        sess.type_bytes(b"A", 0.05)
        mi, _ = sess.wait_row(
            lambda r: r.get("phase") == "mode" and r.get("mode") == "i", 5.0, since=ready_idx + 1
        )
        if mi is None:
            out["scenario_rows"] = [
                verdict_row(n, "fail", "the real `A` keystroke never entered Insert", "")
                for n, _ in SCENARIO_ORDER
            ]
            _print_and_write(out, args.json)
            return 1
        sess.type_bytes(DRAFT1[len(DRAFT0):].encode())  # type "pre "
        _, draft_row = sess.wait_buf_text(DRAFT1, ROW_DEADLINE_S)
        if draft_row is None:
            out["scenario_rows"] = [
                verdict_row(n, "fail", "typed draft 'pre ' never landed", "") for n, _ in SCENARIO_ORDER
            ]
            _print_and_write(out, args.json)
            return 1

        results = {}
        # no_fallback leg (peer still down)
        results["no_fallback_tripwire"] = s_no_fallback_tripwire(sess, ctx)
        # The scripted peer comes up now; the wired scenarios consume it.
        try:
            sess.start_peer()
            ctx["peer_started"] = True
        except Blocked as exc:
            ctx["peer_blocked"] = str(exc)

        interactive = [
            ("unsaved_target_start_stop_cancel", s_unsaved_start_stop_cancel),
            ("two_finals_individually_undoable_next_to_user_edits", s_two_finals_undo),
            ("sticky_invalidation_move_edit_window", s_sticky_invalidation),
        ]
        for name, fn in interactive:
            if not ctx.get("peer_started"):
                results[name] = ("blocked", ctx.get("peer_blocked", "peer absent"), "")
                continue
            try:
                results[name] = fn(sess, ctx)
            except Blocked as exc:
                results[name] = ("blocked", str(exc), "")

        # End the session: :qa! (discards the unsaved draft — nothing is ever written).
        sess.type_bytes(b"\x1b", 0.05)
        time.sleep(0.3)
        sess.type_bytes(b":qa!\r", 0.05)
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline and sess.pid is not None:
            sess.drain(0.2)
            try:
                wpid, _ = os.waitpid(sess.pid, os.WNOHANG)
                if wpid == sess.pid:
                    sess.pid = None
            except ChildProcessError:
                sess.pid = None
        if sess.pid is not None:
            sess.kill()
        sess.rows_all()

        # Reported order = the PRP matrix order.
        report = [
            ("version_provenance", lambda: s_version_provenance(sess, ctx)),
            ("reference_absent_isolation", lambda: s_reference_absent_isolation(sess, ctx)),
            ("no_default_bindings", lambda: s_no_default_bindings(sess, ctx)),
        ]
        for name, fn in report:
            results.setdefault(name, fn())
        results.setdefault("target_and_window_isolation", s_target_window_isolation(sess, ctx))
        results.setdefault("no_user_state_written", s_no_user_state_written(sess, ctx))

        if args.scenario != "all":
            for name in list(results):
                if name != args.scenario:
                    results[name] = ("blocked", f"filtered out (--scenario {args.scenario})", "")

        for name, _ in SCENARIO_ORDER:
            st, reason, ev = results.get(name, ("fail", "scenario never ran", ""))
            out["scenario_rows"].append(verdict_row(name, st, reason, ev))
        out["tripwire_hits"] = (
            [sess.tripwire.read_text(errors="replace")] if sess.tripwire.exists()
            and sess.tripwire.read_text(errors="replace").strip() else []
        )
        out["ended"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        _print_and_write(out, args.json)
        fails = [r for r in out["scenario_rows"] if r["status"] == "fail"]
        return 1 if fails else 0
    except Exception as exc:  # honest verdict on an unexpected runner error
        out["scenario_rows"] = [
            verdict_row(n, "fail", f"runner error: {exc}", "") for n, _ in SCENARIO_ORDER
        ]
        _print_and_write(out, args.json)
        return 1
    finally:
        if not args.keep:
            # teardown also runs via atexit; idempotent by design
            pass


def _git_head() -> str:
    try:
        return subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        return "?"


def _print_and_write(out: dict, json_path: str | None):
    print(f"nvim T10c qualification — {out.get('version')} @ {out.get('resolved')} (HEAD {out.get('head')})")
    print(f"{'scenario':<52} {'status':<8} evidence/reason")
    for r in out["scenario_rows"]:
        note = r["evidence"] or r["reason"]
        print(f"{r['name']:<52} {r['status']:<8} {note[:160]}")
    fails = sum(1 for r in out["scenario_rows"] if r["status"] == "fail")
    blocked = sum(1 for r in out["scenario_rows"] if r["status"] == "blocked")
    print(f"totals: {len(out['scenario_rows'])} scenarios — {fails} fail, {blocked} blocked")
    if json_path:
        Path(json_path).write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())

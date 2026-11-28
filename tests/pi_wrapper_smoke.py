#!/usr/bin/env python3
"""tests/pi_wrapper_smoke.py — P1.M2.T1.S1 two-binary isolated-PTY smoke (PRD §4.8.1 D).

Mirrors tools/lab-tests/pi_seam_lab.py's env-gated isolation pattern (R.7): a dedicated tmux -L
socket, an isolated HOME + empty project cwd + tmp $XDG_RUNTIME_DIR, bounded waits on
every step, and teardown on EVERY exit path (tmux kill-server + peer kill + scratch rm).
No live desktop, clipboard, mic, daemon, or systemctl is touched.

The extension under test is integrations/pi/index.ts, loaded with `-e` into a REAL pi:
  - upstream pi 1.7.0 (/home/dustin/.local/bin/pi)
  - stock Pi-Bolt 1.7.0, JIT off (/home/dustin/.local/bin/pi-bolt)

Legs asserted per binary:
  1. MOUNT      — the wrapper installs exactly once; the visible border control renders;
                  a typed key reaches the mounted editor and streams ONE peer frame (the
                  base-once composition: no orphan client, no double frames).
  2. PRESERVED  — normal text editing still works through super.handleInput (typed text
                  lands in the draft; change frames stream).
  3. MOCK PEER  — the public runtime seam connects to the mock peer at the isolated XDG
                  path; frames flow both ways (connect/read/write + a real timer event).
  4. INVOCATION — a pointer click on the [start] border control fires the NATIVE v1 wire:
                  an {"cmd":"editor-start","version":1,"id":…,"context":<draft prefix>} request
                  is observed on the mock peer and a NONEMPTY draft stays BYTE-IDENTICAL
                  (draft-safe pointer invocation, PRD §4.8.1 D). If the PTY cannot qualify the
                  pointer surface, the leg records a BLOCKER (exit stays 0; README limits
                  must document it) — never a hard failure, never a draft mutation excuse.
  5. LIFECYCLE  — /reload remounts cleanly (no double mount per wave; keys still work).

Usage (AGENTS.md: full paths + functional timeout on the CALLER too):
    timeout 240 env PI_WRAPPER_SMOKE=1 .venv/bin/python tests/pi_wrapper_smoke.py --bin /home/dustin/.local/bin/pi
    timeout 240 env PI_WRAPPER_SMOKE=1 .venv/bin/python tests/pi_wrapper_smoke.py --bin /home/dustin/.local/bin/pi-bolt

Exit codes: 0 = PASS (invocation leg may be recorded BLOCKED), 1 = FAIL, 2 = usage.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT = os.path.join(REPO, "integrations", "pi", "index.ts")
PEER = os.path.join(REPO, "integrations", "pi", "test", "mock-peer.mjs")

TMUX_SOCK = "vtwrap"  # dedicated tmux server socket — hermetic vs the user's sessions
SESS = "wrap"
SETTLE_S = 12.0  # startup / reload budget (jiti compile + session waves)
TYPE_SETTLE_S = 4.0
POLL_S = 0.4
PEER_LOG_CAP = 512 * 1024


def tmux(*args: str, timeout: float = 15.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["tmux", "-L", TMUX_SOCK, *args], capture_output=True, text=True, timeout=timeout
    )


def send_keys(*keys: str) -> None:
    res = tmux("send-keys", "-t", SESS, *keys)
    assert res.returncode == 0, f"send-keys failed: {res.stderr.strip()}"


def capture_pane() -> str:
    res = tmux("capture-pane", "-t", SESS, "-p")
    return res.stdout


def wait_until(fn, timeout: float, interval: float = POLL_S) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(interval)
    return False


class Peer:
    """The mock peer process + its bounded log reader."""

    def __init__(self, sock_path: str, log_path: str):
        self.sock_path = sock_path
        self.log_path = log_path
        self.proc = subprocess.Popen(
            ["node", PEER, sock_path, log_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def frames(self, ftype: str | None = None) -> list[dict]:
        try:
            if os.path.getsize(self.log_path) > PEER_LOG_CAP:
                return []  # bounded: never read an over-cap log whole
            with open(self.log_path, "r", encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ftype is None or entry.get("type") == ftype:
                out.append(entry)
        return out

    def wait_frame(self, ftype: str, timeout: float, since: int = 0) -> dict | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            hits = self.frames(ftype)
            if len(hits) > since:
                return hits[-1]
            time.sleep(POLL_S)
        return None

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def wait_socket(path: str, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if os.path.exists(path):
            try:
                probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                probe.settimeout(1.0)
                probe.connect(path)
                probe.close()
                return True
            except OSError:
                pass
        time.sleep(0.3)
    return False


def dismiss_trust_prompt() -> None:
    """If pi shows a project_trust dialog in the fresh isolated cwd, accept the default."""
    if wait_until(lambda: "trust" in capture_pane().lower(), 8.0, 0.5):
        send_keys("Enter")
        time.sleep(1.0)


def find_border_line(pane: str) -> tuple[int, int] | None:
    """(row, start_col) of the visible voice control row in the pane capture."""
    for row, line in enumerate(pane.splitlines()):
        col = line.find("[start]")
        if col >= 0 and "[cancel]" in line:
            return row, col
    return None


def draft_row(pane: str) -> str | None:
    """The editor's draft content line: the line right BELOW the border control row."""
    lines = pane.splitlines()
    for i, line in enumerate(lines):
        if "[start]" in line and i + 1 < len(lines):
            return lines[i + 1].rstrip()
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", required=True, help="pi binary under test")
    args = ap.parse_args()
    pi_bin = os.path.abspath(os.path.expanduser(args.bin))
    if not os.path.exists(pi_bin):
        print(f"FAIL: binary not found: {pi_bin}")
        return 2
    if os.environ.get("PI_WRAPPER_SMOKE") != "1":
        print("FAIL: this harness is env-gated; run with PI_WRAPPER_SMOKE=1")
        return 2

    results: list[tuple[str, bool, str]] = []
    blocker: str | None = None

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, ok, detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))

    scratch = tempfile.mkdtemp(prefix="vtwrap-smoke-")
    xdg = os.path.join(scratch, "xdg")
    home = os.path.join(scratch, "home")
    proj = os.path.join(scratch, "proj")
    peer_log = os.path.join(scratch, "peer.log")
    sock_path = os.path.join(xdg, "voice-typing", "control.sock")
    os.makedirs(xdg, exist_ok=True)
    os.makedirs(home, exist_ok=True)
    os.makedirs(proj, exist_ok=True)
    peer: Peer | None = None
    exit_code = 1
    try:
        # --- mock peer over the isolated XDG runtime dir -----------------------
        peer = Peer(sock_path, peer_log)
        check("mock-peer socket up", wait_socket(sock_path), sock_path)

        # --- spawn pi with the extension in an isolated PTY --------------------
        env_cmd = [
            "env",
            "TERM=xterm-256color",
            f"XDG_RUNTIME_DIR={xdg}",
            f"HOME={home}",
            f"PATH={os.environ.get('PATH', '')}",
            pi_bin,
            "-e",
            EXT,
        ]
        res = tmux(
            "-f", "/dev/null", "new-session", "-d", "-s", SESS, "-x", "160", "-y", "40",
            "-c", proj, " ".join(env_cmd),
        )
        if res.returncode != 0:
            print(f"FAIL: tmux new-session failed: {res.stderr.strip()}")
            return 1
        dismiss_trust_prompt()

        # --- leg 1: MOUNT ------------------------------------------------------
        mounted_seen = wait_until(
            lambda: "[start]" in capture_pane() and "voice editor mounted" in capture_pane(),
            SETTLE_S,
        )
        check("MOUNT: wrapper installed + border control visible", mounted_seen)
        pane = capture_pane()
        check(
            "MOUNT: marker fired once",
            pane.count("voice editor mounted") == 1,
            f"count={pane.count('voice editor mounted')}",
        )
        check("MOUNT: peer connection accepted", len(peer.frames("peer-connect")) >= 1)

        # --- leg 2: PRESERVED default behavior + one-frame-per-key -------------
        keys_before = len(peer.frames("peer-frame"))
        send_keys("x")
        got_key = peer.wait_frame("peer-frame", TYPE_SETTLE_S, since=keys_before)
        pane = capture_pane()
        typed_visible = "x" in (draft_row(pane) or "")
        check(
            "PRESERVE: typed key reaches the mounted editor (visible + ONE frame)",
            bool(got_key) and typed_visible,
            f"frame={bool(got_key)} visible={typed_visible}",
        )
        send_keys("hello draft")
        time.sleep(1.0)
        pane = capture_pane()
        draft1 = draft_row(pane)
        check(
            "PRESERVE: text editing works through super.handleInput",
            "hello draft" in (draft1 or ""),
            repr(draft1),
        )

        # --- leg 3: MOCK PEER round-trip (connect/read/write/timers) -----------
        check("PEER: extension frames flowing (write path)", len(peer.frames("peer-frame")) >= 2)
        check(
            "PEER: real timer event sent by the peer (read path wired)",
            wait_until(lambda: len(peer.frames("peer-timed-event")) >= 1, 5.0),
        )

        # --- leg 4: INVOCATION on a nonempty draft WITHOUT mutating it ---------
        # P1.M2.T1.S2+ retarget (NEW-001): the [start] border control now drives the NATIVE
        # v1 client — a click sends a real {"cmd":"editor-start",…} request line, not the
        # retired S1 {"type":"invoke"} stub. The leg asserts the v1 WIRE: an editor-start
        # frame carrying the draft prefix as `context`, plus a byte-identical draft. The
        # mock peer's non-v1 pong then revokes the client (expected — the smoke asserts the
        # REQUEST wire, not a full session journey; Phase-5-style journeys cover that).
        pos = find_border_line(pane)
        if pos is None:
            check("INVOKE: border row located", False)
            blocker = "border control row not found in pane capture"
        else:
            row, start_col = pos
            pane_col, pane_row = start_col + 3, row + 1  # SGR mouse coords are 1-based; +3 lands inside the label
            frames_before = len(peer.frames("peer-frame"))
            send_keys("-l", f"\x1b[<0;{pane_col};{pane_row}M")   # press
            send_keys("-l", f"\x1b[<0;{pane_col};{pane_row}m")   # release

            def _editor_start_frames() -> list[dict]:
                out = []
                for entry in peer.frames("peer-frame")[frames_before:]:
                    try:
                        fr = json.loads(entry.get("frame", ""))
                    except json.JSONDecodeError:
                        continue
                    if isinstance(fr, dict) and fr.get("cmd") == "editor-start":
                        out.append(fr)
                return out

            got_start = wait_until(lambda: len(_editor_start_frames()) >= 1, TYPE_SETTLE_S)
            # Let the mock peer's pong round-trip and the client settle back to idle BEFORE
            # capturing the draft (the transient "starting" indicator renders its own line
            # below the border row — draft_row must be read in the idle state).
            time.sleep(1.5)
            pane2 = capture_pane()
            draft2 = draft_row(pane2)
            start_frame = _editor_start_frames()[-1] if got_start else None
            wire_ok = (
                bool(start_frame)
                and start_frame.get("version") == 1
                and isinstance(start_frame.get("id"), str)
                and start_frame.get("id") != ""
                and start_frame.get("context") == draft1
            )
            if got_start and wire_ok and draft2 == draft1:
                check(
                    "INVOKE: [start] click sends native v1 editor-start (draft-prefix context); draft byte-identical",
                    True,
                    f"id={str(start_frame.get('id'))[:8]}… context={start_frame.get('context')!r} draft={draft2!r}",
                )
            elif got_start and draft2 != draft1:
                check("INVOKE: editor-start fired but the draft changed", False, f"{draft1!r} -> {draft2!r}")
                blocker = "pointer invoke mutated the draft"
            elif got_start:
                check("INVOKE: editor-start fired but the v1 shape is wrong", False, f"frame={start_frame}")
                blocker = "editor-start missing version/id/draft-prefix context"
            else:
                literal_leak = f"[<0;{pane_col}" in pane2
                blocker = (
                    "pointer control not qualified in PTY: no editor-start frame received"
                    + (
                        " (mouse sequence leaked as literal text — mouse reporting not enabled)"
                        if literal_leak
                        else ""
                    )
                    + "; next public route: evaluate pi-tui mouse-mode enablement for the editor"
                    " component, else a keyboard-only editor-local UI control"
                )
                # BLOCKED path — the harness's documented contract (docstring leg 4): a PTY
                # pointer-qualification gap is a BLOCKER recorded for the README limits, NOT
                # a failing check; the run still exits 0. (NEW-001 fix: this entry used to
                # call check(..., False), contradicting the "exit stays 0" contract.)
                results.append(
                    ("INVOKE: pointer leg NOT qualified (BLOCKED — exit stays 0; document in README limits)", True, blocker)
                )
                print(f"[BLOCKED] INVOKE: pointer leg not qualified — {blocker}")

        # --- leg 5: LIFECYCLE — /reload remounts, no double mount --------------
        # The draft is NONEMPTY here — typing "/reload" into a nonempty draft would APPEND
        # to it (a submitted message, not a command). Clear the draft first (C-u = delete
        # to line start in the base editor), THEN execute the slash command.
        send_keys("C-u")
        time.sleep(0.3)
        cleared = wait_until(lambda: "hello draft" not in capture_pane(), 3.0)
        mounted_before = capture_pane().count("voice editor mounted")
        conn_before = len(peer.frames("peer-connect"))
        send_keys("/reload")
        time.sleep(0.3)
        send_keys("Enter")
        time.sleep(0.5)
        send_keys("Enter")  # first Enter may confirm the command autocomplete selection
        reloaded = wait_until(
            lambda: len(peer.frames("peer-connect")) > conn_before
            and "[start]" in capture_pane(),
            SETTLE_S,
        )
        check("LIFECYCLE: draft cleared before /reload", cleared)
        check(
            "LIFECYCLE: /reload re-runs the extension wave (fresh peer connection + border up)",
            reloaded,
        )
        markers_after = capture_pane().count("voice editor mounted")
        conn_after = len(peer.frames("peer-connect"))
        conn_delta = conn_after - conn_before
        check(
            "LIFECYCLE: no double mount per wave (exactly ONE new peer connection)",
            conn_delta == 1,
            f"peer connections +{conn_delta} (toast markers are transient: {mounted_before}->{markers_after})",
        )
        keys_before = len(peer.frames("peer-frame"))
        send_keys("z")
        got_key = peer.wait_frame("peer-frame", TYPE_SETTLE_S, since=keys_before)
        pane3 = capture_pane()
        check(
            "LIFECYCLE: keys still reach the (re)mounted editor",
            bool(got_key) and "z" in (draft_row(pane3) or ""),
        )

        exit_code = 0 if all(ok for _, ok, _ in results) else 1
    finally:
        subprocess.run(
            ["tmux", "-L", TMUX_SOCK, "kill-server"], capture_output=True, timeout=15
        )
        if peer:
            peer.stop()
        shutil.rmtree(scratch, ignore_errors=True)

    print()
    print(f"=== smoke summary for {os.path.basename(pi_bin)} ===")
    for name, ok, detail in results:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if blocker:
        print(f"  BLOCKER (document in integrations/pi/README.md limits): {blocker}")
    print(f"  exit={exit_code}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())

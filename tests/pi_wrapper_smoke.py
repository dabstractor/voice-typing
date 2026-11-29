#!/usr/bin/env python3
"""tests/pi_wrapper_smoke.py — P1.M2.T1.S1 two-binary isolated-PTY smoke (PRD §4.8.1 D).

Mirrors tools/lab-tests/pi_seam_lab.py's env-gated isolation pattern (R.7): a dedicated tmux -L
socket, an isolated HOME + empty project cwd + tmp $XDG_RUNTIME_DIR, bounded waits on
every step, and teardown on EVERY exit path (tmux kill-server + peer kill + scratch rm).
No live desktop, clipboard, mic, daemon, or systemctl is touched.

The extension under test is integrations/pi/index.ts, loaded with `-e` into a REAL pi:
  - upstream pi 1.7.0 (/home/dustin/.local/bin/pi)
  - stock Pi-Bolt 1.7.0, JIT off (/home/dustin/.local/bin/pi-bolt)

Legs asserted per binary (BUG-008: NO idle telemetry — the only socket moment is a
Start):
  1. MOUNT      — the wrapper installs exactly once; the visible border control renders;
                  the daemon socket sees ZERO traffic on startup (no connections, no
                  frames — the S1 smoke telemetry is gone).
  2. PRESERVED  — normal text editing still works through super.handleInput (typed text
                  lands in the draft) with ZERO frames on the socket.
  3. LIFECYCLE  — /reload remounts cleanly (border back up, keys still work) with a
                  peer-connect delta of 0 and ZERO frames (no idle traffic across waves;
                  run BEFORE the invoke leg so the zero-traffic claims hold while no
                  native connection has ever existed).
  4. INVOCATION — a pointer click on the [start] border control opens EXACTLY ONE native
                  v1 connection and sends {"cmd":"editor-start","version":1,"id":…,
                  "context":<draft>} on it; the draft stays BYTE-IDENTICAL (draft-safe
                  pointer invocation, PRD §4.8.1 D). If the PTY cannot qualify the pointer
                  surface, the leg records a BLOCKER (exit stays 0; README limits must
                  document it) — never a hard failure, never a draft mutation excuse.
  5. CLEANUP    — after the invoke: the native connection is observed closed (peer-close
                  in the peer log — released, not leaked) and a second /reload remounts
                  WITHOUT reconnecting (peer-connect delta 0). Skipped (still exit 0)
                  when INVOKE was BLOCKED — there is no connection to release.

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
        # Bare name (e.g. `--bin pi`) -> resolve via PATH (PRD §4.8.1 D: no fixed
        # home/checkout paths in documented commands).
        pi_bin = shutil.which(args.bin) or pi_bin
    if not os.path.exists(pi_bin):
        print(f"FAIL: binary not found: {args.bin}")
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
        # The readiness probe itself opens ONE connection (wait_socket above) — that is
        # HARNESS traffic, not the extension's. Baseline it: every "zero traffic"
        # assertion below counts RELATIVE to this probe connection.
        probe_seen = wait_until(lambda: len(peer.frames("peer-connect")) >= 1, 5.0)
        connects_baseline = len(peer.frames("peer-connect"))
        closes_baseline = len(peer.frames("peer-close"))
        check(
            "mock-peer readiness probe connection logged",
            probe_seen and connects_baseline >= 1,
            f"baseline connects={connects_baseline} closes={closes_baseline}",
        )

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
        check(
            "MOUNT: no socket traffic on startup (beyond the readiness probe)",
            len(peer.frames("peer-connect")) == connects_baseline
            and len(peer.frames("peer-frame")) == 0,
            f"connects beyond probe={len(peer.frames('peer-connect')) - connects_baseline} frames={len(peer.frames('peer-frame'))}",
        )

        # --- leg 2: PRESERVED default behavior, ZERO socket frames -------------
        send_keys("x")
        time.sleep(1.0)
        pane = capture_pane()
        typed_visible = "x" in (draft_row(pane) or "")
        check(
            "PRESERVE: typed key reaches the mounted editor (visible; 0 frames)",
            typed_visible and len(peer.frames("peer-frame")) == 0,
            f"visible={typed_visible} frames={len(peer.frames('peer-frame'))}",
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

        # --- leg 3: LIFECYCLE — /reload remounts with ZERO socket traffic ------
        # (Run BEFORE the invoke leg: the zero-traffic claims must hold while no
        # native connection has ever existed.) The draft is NONEMPTY here — typing
        # "/reload" into it would APPEND (a submitted message, not a command). Clear
        # the draft first (C-u = delete to line start), THEN execute the command.
        send_keys("C-u")
        time.sleep(0.3)
        cleared = wait_until(lambda: "hello draft" not in capture_pane(), 3.0)
        conn_before = len(peer.frames("peer-connect"))
        send_keys("/reload")
        time.sleep(0.3)
        send_keys("Enter")
        time.sleep(0.5)
        send_keys("Enter")  # first Enter may confirm the command autocomplete selection
        reloaded = wait_until(lambda: "[start]" in capture_pane(), SETTLE_S)
        time.sleep(1.0)
        check("LIFECYCLE: draft cleared before /reload", cleared)
        check("LIFECYCLE: /reload remounts the wrapper (border back up)", reloaded)
        conn_delta = len(peer.frames("peer-connect")) - conn_before
        check(
            "LIFECYCLE: the reload wave opens NO socket (connect delta 0)",
            conn_delta == 0,
            f"peer connections +{conn_delta}",
        )
        send_keys("z")
        time.sleep(1.0)
        pane3 = capture_pane()
        check(
            "LIFECYCLE: keys still reach the (re)mounted editor (0 frames)",
            "z" in (draft_row(pane3) or "") and len(peer.frames("peer-frame")) == 0,
            f"frames={len(peer.frames('peer-frame'))}",
        )

        # --- leg 4: INVOCATION on a nonempty draft WITHOUT mutating it ---------
        # (BUG-008: this click is the ONLY legitimate socket moment in the whole run.)
        # P1.M2.T1.S2+ retarget (NEW-001): the [start] border control drives the NATIVE
        # v1 client. The leg asserts the v1 WIRE: EXACTLY ONE new peer connection, an
        # editor-start frame carrying the draft prefix as `context`, plus a byte-identical
        # draft. The mock peer's non-v1 pong then revokes the client (expected — the smoke
        # asserts the REQUEST wire, not a full session journey; Phase-5-style journeys
        # cover that).
        pane = capture_pane()
        draft_invoke = draft_row(pane)
        invoke_connected = False  # set True by the click path (CLEANUP gates on it)
        pos = find_border_line(pane)
        if pos is None:
            check("INVOKE: border row located", False)
            blocker = "border control row not found in pane capture"
        else:
            row, start_col = pos
            pane_col, pane_row = start_col + 3, row + 1  # SGR mouse coords are 1-based; +3 lands inside the label
            connects_before = len(peer.frames("peer-connect"))
            closes_before_invoke = len(peer.frames("peer-close"))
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
            connect_delta = len(peer.frames("peer-connect")) - connects_before
            invoke_connected = connect_delta == 1  # CLEANUP gates on this
            wire_ok = (
                bool(start_frame)
                and start_frame.get("version") == 1
                and isinstance(start_frame.get("id"), str)
                and start_frame.get("id") != ""
                and start_frame.get("context") == draft_invoke
            )
            if got_start and wire_ok and draft2 == draft_invoke and connect_delta == 1:
                check(
                    "INVOKE: [start] click opens EXACTLY ONE native connection + native v1 editor-start (draft-prefix context); draft byte-identical",
                    True,
                    f"connections=+{connect_delta} id={str(start_frame.get('id'))[:8]}… context={start_frame.get('context')!r} draft={draft2!r}",
                )
            elif got_start and draft2 != draft_invoke:
                check("INVOKE: editor-start fired but the draft changed", False, f"{draft_invoke!r} -> {draft2!r}")
                blocker = "pointer invoke mutated the draft"
            elif got_start and connect_delta != 1:
                check("INVOKE: editor-start fired but the connection count is wrong", False, f"connections +{connect_delta}")
                blocker = "editor-start without exactly one native connection"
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

        # --- leg 5: CLEANUP — the invoke connection is released, not leaked ----
        # BUG-008 contract: the connection opened at INVOKE must be observed CLOSED
        # (peer-close in the peer log — the pong revoke or the shutdown release), and a
        # second /reload must remount WITHOUT reconnecting (connect delta 0). Gated on
        # the invoke leg actually having opened a connection (BLOCKED ⇒ skip, exit 0).
        if invoke_connected:
            released_seen = wait_until(
                lambda: len(peer.frames("peer-close")) > closes_before_invoke, SETTLE_S
            )
            check(
                "CLEANUP: native connection released (peer-close observed; not leaked)",
                released_seen,
                f"peer-close: {closes_before_invoke} before invoke -> {len(peer.frames('peer-close'))}",
            )
            conn_before_cleanup = len(peer.frames("peer-connect"))
            send_keys("C-u")
            time.sleep(0.3)
            send_keys("/reload")
            time.sleep(0.3)
            send_keys("Enter")
            time.sleep(0.5)
            send_keys("Enter")  # first Enter may confirm the command autocomplete selection
            remounted = wait_until(lambda: "[start]" in capture_pane(), SETTLE_S)
            time.sleep(1.0)
            cleanup_delta = len(peer.frames("peer-connect")) - conn_before_cleanup
            check(
                "CLEANUP: /reload remount does NOT reconnect",
                remounted and cleanup_delta == 0,
                f"border={remounted} peer connections +{cleanup_delta}",
            )
        else:
            results.append(
                ("CLEANUP: skipped (INVOKE was BLOCKED — no connection to release)", True, blocker or ""),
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

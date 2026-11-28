#!/usr/bin/env python3
"""tests/pty_undo_probe.py — the PTY DRIVER for the real-runtime Insert/Undo proof
(P1.M2.T2.S3 case 33; PRD §4.8.1 C "one ordinary Undo reverses that insertion alone").

Drives a REAL nvim (v0.12.6-verified recipe, research §1) over a fresh PTY with REAL
typed keystrokes — nvim_input after startinsert is dropped and headless feedkeys loses
keys, so only PTY bytes make an honest Insert session. Isolated HOME/XDG dirs, own
session, killpg teardown, GNU-timeout wrapped by the caller (AGENTS.md).

Flow: spawn nvim on an empty file with tests/splice_pty.lua loaded + startinsert;
answer nvim's Device Attributes query (ESC[c → ESC[?1;2c) and any CPR (ESC[6n →
ESC[1;1R); type "pre post USER "; the probe lua then runs two REAL splice.apply()
splices and records states; send Esc + three real `u` keystrokes, touching trigger
files so the probe snapshots after each undo. Writes assertions-grade state to
$VOICE_SPLICE_PTY_RESULTS (set by splice_test.lua; default a scratch json we print).

Exit codes: 0 probe completed (results.done) · 1 failure/timeout · 3 SKIP (no nvim).
The VERDICT assertions live in tests/splice_test.lua (single authority).
"""

import json
import os
import pty
import shutil
import signal
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PTY_LUA = os.path.join(HERE, "splice_pty.lua")
SENTINEL = "pre post USER "
SETTLE_S = 1.5      # after the DA answer, let nvim finish booting before typing
KEY_GAP_S = 0.03    # per keystroke pace
UNDO_GAP_S = 0.7    # after each undo key, before touching the trigger (race guard)
DEADLINE_S = 40.0   # hard watchdog: SIGKILL the session, exit 1


def skip(reason):
    print(f"SKIP-DRIVER: real-runtime undo case ({reason})")
    return 3


def main():
    nvim = shutil.which("nvim")
    if not nvim:
        return skip("no nvim binary")
    if not os.path.isfile(PTY_LUA):
        return skip("splice_pty.lua missing")

    results = os.environ.get("VOICE_SPLICE_PTY_RESULTS") or os.path.join(
        tempfile.mkdtemp(prefix="vt-splice-"), "results.json"
    )
    tmp = tempfile.mkdtemp(prefix="vt-splice-pty-")
    trig = os.path.join(tmp, "trig")
    home = os.path.join(tmp, "home")
    os.makedirs(trig)
    for sub in ("config", "cache", "data", "state"):
        os.makedirs(os.path.join(home, sub))
    probe_txt = os.path.join(tmp, "probe.txt")
    open(probe_txt, "w").close()  # empty buffer file

    env = dict(os.environ)
    env.update(
        HOME=home,
        XDG_CONFIG_HOME=os.path.join(home, "config"),
        XDG_CACHE_HOME=os.path.join(home, "cache"),
        XDG_DATA_HOME=os.path.join(home, "data"),
        XDG_STATE_HOME=os.path.join(home, "state"),
        TERM="xterm",
        VOICE_SPLICE_PTY="1",
        VOICE_SPLICE_PTY_RESULTS=results,
        VOICE_SPLICE_PTY_TRIG=trig,
    )

    deadline = time.monotonic() + DEADLINE_S
    pid, fd = pty.fork()
    if pid == 0:  # child: fresh session (pty.fork already makes it the session leader)
        os.execve(
            nvim,
            [nvim, "-u", "NONE", "-i", "NONE", "-n",
             "-c", f"luafile {PTY_LUA}", "-c", "startinsert", probe_txt],
            env,
        )

    import select

    state = {"typed": False, "da_answered": False, "cpr_answered": False}
    buf = b""

    def drain(deadline_check=True):
        """Read available PTY bytes into buf, answering nvim's terminal queries."""
        nonlocal buf
        while True:
            left = deadline - time.monotonic()
            if deadline_check and left <= 0:
                return False
            r, _, _ = select.select([fd], [], [], 0.2)
            if not r:
                return True
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                return True
            if not chunk:
                return True
            buf += chunk
            if not state["da_answered"] and b"\x1b[c" in buf:
                os.write(fd, b"\x1b[?1;2c")  # Device Attributes reply (primary DA)
                state["da_answered"] = True
                buf = b""
            elif b"\x1b[6n" in buf:
                os.write(fd, b"\x1b[1;1R")  # cursor-position report
                buf = b""

    def wait_results(key, timeout_s):
        """Poll the results json until `key` appears (or deadline)."""
        end = time.monotonic() + timeout_s
        while time.monotonic() < end and time.monotonic() < deadline:
            drain()
            try:
                with open(results) as f:
                    data = json.loads(f.read() or "{}")
                if data.get(key) is not None:
                    return data
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        return None

    rc = 1
    try:
        # 1. boot: answer the DA query, then settle before typing.
        while not state["da_answered"]:
            if not drain() or time.monotonic() > deadline:
                raise RuntimeError("nvim never sent its terminal query")
        time.sleep(SETTLE_S)
        drain()

        # 2. type the sentinel with REAL keystrokes (Insert mode).
        for ch in SENTINEL:
            os.write(fd, ch.encode())
            time.sleep(KEY_GAP_S)
        drain()

        # 3. the probe lua applies the two splices once it sees the sentinel.
        data = wait_results("SPLICE2", 25)
        if data is None or data.get("SPLICE2") is None:
            raise RuntimeError("probe never recorded the splices")

        # 4. Esc, then three REAL `u` keystrokes, snapshotting between each.
        for i, key in enumerate((b"\x1b", b"u", b"u", b"u"), start=0):
            os.write(fd, key)
            time.sleep(UNDO_GAP_S if i == 0 else 0.35)
            drain()
            if i >= 1:  # after each u: let the probe snapshot, then arm the next trigger
                want = f"UNDO{i}"
                got = wait_results(want, 10)
                if got is None or got.get(want) is None:
                    raise RuntimeError(f"probe never recorded {want}")
                data = got
            if i < 3:
                open(os.path.join(trig, f"u{i + 1}"), "w").close()

        # 5. done flag from the probe (it qa!s itself).
        end = time.monotonic() + 10
        while time.monotonic() < end:
            drain()
            try:
                with open(results) as f:
                    if json.loads(f.read() or "{}").get("done"):
                        data = json.load(open(results))
                        rc = 0
                        break
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        if rc != 0:
            raise RuntimeError("probe never signalled done")
        print(json.dumps(data, indent=1))
        print("PTY undo proof: probe session completed (assertions in splice_test.lua)")
    except RuntimeError as exc:
        print(f"PTY undo proof FAILED: {exc}", file=sys.stderr)
        rc = 1
    finally:
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            time.sleep(0.3)
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.close(fd)
        shutil.rmtree(tmp, ignore_errors=True)

    return rc


if __name__ == "__main__":
    sys.exit(main())

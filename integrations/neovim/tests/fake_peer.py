#!/usr/bin/env python3
"""fake_peer.py — an AF_UNIX scripted peer for the REAL-pipe transport tests
(integrations/neovim/tests/transport_pipe_test.lua, run by tests/run.sh).

The peer listens on a TEST socket (never the daemon's real control.sock — the path is
passed via --path) and executes ONE scenario per connection, selected by the first line
the nvim side sends ("split\\n", "coalesce\\n", ...). Scenarios:

  split         two writes carry one frame; the Lua splitter must reassemble it
  coalesce      two frames arrive in ONE chunk
  oversize      a 32901-byte line (over the 32 KiB bound incl. newline), then a valid
                frame — the splitter must emit "frame-too-large", resync, and keep the
                next frame
  eof           one full frame, then a partial tail, then close — frame + on_eof
  invalid_utf8  a CLIENT scenario: reads the peer's editor-start, echoes the id in
                starting/listening, then sends raw invalid-UTF-8 bytes — the client must
                revoke (loss verdict) without crashing
  write_watchdog  accepts and NEVER reads; the listener sets a tiny SO_RCVBUF so the
                nvim side's 32 KiB write cannot drain, forcing the 2 s write watchdog
  quit          stops the peer

Every read/write is bounded; the peer exits after ~55 s even if abandoned (run.sh kills
it anyway — AGENTS.md: nothing unbounded).
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time

CONTROL_BYTES = b"\xff\xfe\x7b"  # the frame.invalid-utf8 vector's raw bytes


def recv_line(conn: socket.socket, limit: int = 65536) -> bytes | None:
    """Read one \\n-terminated line, bounded by `limit` bytes; None on EOF/overflow."""
    buf = b""
    while b"\n" not in buf:
        try:
            chunk = conn.recv(4096)
        except (socket.timeout, OSError):
            return None
        if not chunk:
            return None
        buf += chunk
        if len(buf) > limit:
            return None
    return buf.split(b"\n", 1)[0]


def scenario_split(conn: socket.socket) -> None:
    # "{'ok":fal" + "se}\n" reassembles to {"ok":false} — the split is mid-token
    conn.sendall(b'{"ok":fal')
    time.sleep(0.15)
    conn.sendall(b'se}\n')
    time.sleep(0.2)


def scenario_coalesce(conn: socket.socket) -> None:
    conn.sendall(b'{"n":1}\n{"n":2}\n')  # two frames, ONE chunk
    time.sleep(0.2)


def scenario_oversize(conn: socket.socket) -> None:
    conn.sendall(b"x" * 32900 + b"\n")  # 32901 bytes incl. newline > 32768 → error+resync
    conn.sendall(b'{"ok":true}\n')  # the following valid frame must survive the resync
    time.sleep(0.2)


def scenario_eof(conn: socket.socket) -> None:
    conn.sendall(b'{"ok":false}\n{"partial"')  # one frame + a partial tail
    time.sleep(0.15)
    # close on return → EOF


def scenario_invalid_utf8(conn: socket.socket, first_line: bytes) -> None:
    """A CLIENT connection: its first frame IS the editor-start. Echo the id in
    starting/listening, then send raw invalid-UTF-8 bytes — the client must revoke
    (sticky loss verdict) without crashing."""
    try:
        req = json.loads(first_line.decode("utf-8", "replace"))
    except ValueError:
        return
    sid = str(req.get("id", ""))
    conn.sendall(json.dumps({"event": "starting", "id": sid}).encode() + b"\n")
    conn.sendall(
        json.dumps({"event": "listening", "id": sid, "context_seeded": True}).encode() + b"\n"
    )
    # Let the handshake callbacks surface BEFORE the breach: if the invalid bytes
    # arrived in the SAME chunk, the client would (correctly, per the generation law)
    # drop the not-yet-executed listening callback — deterministic either way, but the
    # pause makes the pipe suite PROVE the handshake too.
    time.sleep(0.2)
    conn.sendall(CONTROL_BYTES + b"\n")  # raw invalid UTF-8 frame → client loss verdict
    time.sleep(0.3)


def scenario_write_watchdog(conn: socket.socket) -> None:
    # The listener already set a tiny SO_RCVBUF; NEVER read — the nvim write cannot
    # drain, so its WRITE_CAP_S watchdog must fire within bounds.
    time.sleep(5.0)


SCENARIOS = {
    "split": scenario_split,
    "coalesce": scenario_coalesce,
    "oversize": scenario_oversize,
    "eof": scenario_eof,
    "write_watchdog": scenario_write_watchdog,
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--path", required=True, help="test socket path (NEVER the daemon's)")
    args = ap.parse_args()

    try:
        os.unlink(args.path)
    except OSError:
        pass

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    # Small receive buffer BEFORE bind → accepted sockets inherit it → a 32 KiB write
    # from the nvim side stalls (the write_watchdog scenario). Harmless to the others.
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    srv.bind(args.path)
    srv.listen(8)
    srv.settimeout(55)

    deadline = time.monotonic() + 50.0
    while time.monotonic() < deadline:
        try:
            conn, _ = srv.accept()
        except (socket.timeout, OSError):
            break
        conn.settimeout(10)

        def handle(c: socket.socket) -> None:
            # One thread per connection: the 5 s write_watchdog hold must never starve
            # a concurrently-arriving client-scenario connection.
            try:
                first = recv_line(c)
                if first is None:
                    return
                # A connection whose FIRST frame is an editor-start is a CLIENT
                # connection (the client cannot send a scenario line — it speaks the
                # protocol). Others pick their scenario by name.
                is_client = False
                try:
                    req = json.loads(first.decode("utf-8", "replace"))
                    is_client = isinstance(req, dict) and req.get("cmd") == "editor-start"
                except ValueError:
                    pass
                if is_client:
                    scenario_invalid_utf8(c, first)
                else:
                    name = first.decode("utf-8", "replace").strip()
                    fn = SCENARIOS.get(name)
                    if fn is None:
                        print(f"fake_peer: unknown scenario {name!r}", file=sys.stderr)
                    else:
                        fn(c)
                try:
                    c.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            except Exception as exc:  # a scenario failure must not kill the peer
                print(f"fake_peer: scenario error: {exc}", file=sys.stderr)
            finally:
                try:
                    c.close()
                except OSError:
                    pass

        threading.Thread(target=handle, args=(conn,), daemon=True).start()

    try:
        os.unlink(args.path)
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

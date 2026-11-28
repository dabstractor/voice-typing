"""BUG-001 / P1.M2.T1.S2 — the legacy ``session`` reply's OWN bounded write (wire tests).

Today ``ControlServer._handle`` writes every reply except ``editor-recover`` with
``encode_line`` — the 32 KiB live-frame encoder — so a >32 KiB session reply raises
``FrameError`` out of the per-connection thread and the client sees EOF with zero bytes.
These tests pin the FIX: ``session`` is routed through ``_encode_reply_line`` +
``MAX_SESSION_REPLY_BYTES`` (7 MiB incl. LF) + ``send_line_capped``'s 2 s whole-write cap,
with a capped/failed write CLOSING that connection (never stacking a later reply behind
partial bytes) while a SUCCESSFUL reply keeps the generic lockstep.

Hermetic (R.7): a real hermetic daemon + a real ControlServer on a private mkdtemp socket;
the real session_recovery store + the real serializer; failure paths via a monkeypatched
``dm.send_line_capped`` double. NO real audio/clipboard/desktop/system daemon; the reader
is a recv-loop until ``\\n`` (no 32 KiB assumption).

Run:
    cd /home/dustin/projects/voice-typing
    timeout 300 .venv/bin/python -m pytest tests/test_session_reply_wire.py -q
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling-test imports

import test_daemon as td  # noqa: E402 — the hermetic daemon fakes (_make_daemon, _FakeBackend)
import voice_typing.daemon as dm  # noqa: E402 — the module under test
from test_native_recover import (  # noqa: E402 — the proven harness idioms (reuse, don't reinvent)
    _NoBackend,
    _recv_line,
    _status_ok,
    ask,
)

SNAPSHOT_KEYS = {"text", "truncated", "finals", "finals_dropped", "tail_chars", "ended_monotonic"}
NO_SESSION_REPLY = {"ok": False, "error": "no completed session yet"}


def _no_subprocess(*a, **kw):
    """Tripwire: the session read must spawn NOTHING (no notify, no wtype, no clipboard)."""
    raise AssertionError("subprocess reached in a session-reply test (side-effect)")


@pytest.fixture()
def sess_env(monkeypatch):
    """(daemon, socket_path, control_server): real hermetic daemon + ControlServer on ONE
    private mkdtemp socket; subprocess.run/Popen patched to raise for the whole test.
    Mirrors test_native_recover.py's rc_env."""
    monkeypatch.setattr(subprocess, "run", _no_subprocess)
    monkeypatch.setattr(subprocess, "Popen", _no_subprocess)
    tmp = tempfile.mkdtemp(prefix="vt-s2-")
    d, _fb, _rec, _be = td._make_daemon(backend=_NoBackend())
    sock_path = os.path.join(tmp, "control.sock")
    cs = dm.ControlServer(d, socket_path=sock_path, accept_timeout=0.05)
    cs.start()
    try:
        yield d, sock_path, cs
    finally:
        cs.stop()
        shutil.rmtree(tmp, ignore_errors=True)


def _seed_session(d, text: str) -> None:
    """Seed the LEGACY store with one completed session (the test_voicectl_session idiom)."""
    d._session_recovery.open_session()
    d._session_recovery.note_final(text)
    d._session_recovery.close_session()


def _raw_line(sock_path: str, obj: dict) -> bytes:
    """One-shot client returning the RAW reply line (byte-exact assertions)."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(10)
    s.connect(sock_path)
    s.sendall((json.dumps(obj) + "\n").encode("utf-8"))
    line = _recv_line(s)
    s.close()
    return line


# ---------------------------------------------------------------------------
# (1) the item's repro: a >32 KiB session arrives WHOLE (today: FrameError + EOF)
# ---------------------------------------------------------------------------


def test_session_reply_over_32kib_arrives_whole(sess_env, capsys):
    """A ~90 KB (12,000-word) session — the BUG-001 repro — gets ONE complete reply with
    the exact text, all six snapshot keys, ok=True, and NO FrameError traceback."""
    d, sock_path, _cs = sess_env
    text = " ".join(f"word{i}" for i in range(12_000))
    _seed_session(d, text)
    r = ask(sock_path, {"cmd": "session"})
    assert r.get("ok") is True
    assert set(r) == {"ok", "session"}
    assert r["session"]["text"] == text, "the reply text must be EXACTLY the stored session"
    assert SNAPSHOT_KEYS <= set(r["session"]), "all 6 snapshot keys present"
    err = capsys.readouterr().err  # the OLD bug: FrameError escaped the thread onto stderr
    assert "FrameError" not in err and "Traceback" not in err


# ---------------------------------------------------------------------------
# (2) standard size: byte-identical to the plain encoder + the no-session result
# ---------------------------------------------------------------------------


def test_session_reply_standard_size_byte_identical_and_no_session(sess_env):
    """A fresh daemon (no session) returns the small standard error; a SMALL session's
    reply is byte-identical to json.dumps(session_reply(), ensure_ascii=False) + '\\n' —
    the payload shape is untouched (only the write path changed)."""
    d, sock_path, _cs = sess_env
    r = ask(sock_path, {"cmd": "session"})
    assert r == NO_SESSION_REPLY
    _seed_session(d, "alpha beta gamma")
    raw = _raw_line(sock_path, {"cmd": "session"})  # NOTE: returns the line WITHOUT its LF
    expected = (json.dumps(d.session_reply(), ensure_ascii=False) + "\n").encode("utf-8")
    assert expected.endswith(b"\n") and raw + b"\n" == expected, (
        "a standard-size reply must be byte-identical to today's shape (incl. the LF)"
    )


# ---------------------------------------------------------------------------
# (3) the copy flag is preserved
# ---------------------------------------------------------------------------


def test_session_reply_copy_flag_returns_same_snapshot(sess_env):
    """{"cmd":"session","copy":true} returns the SAME snapshot as the plain request —
    the copy flag only changes what the CLIENT does, never the wire payload."""
    d, sock_path, _cs = sess_env
    _seed_session(d, "plain and copy see the same words")
    plain = ask(sock_path, {"cmd": "session"})
    copy = ask(sock_path, {"cmd": "session", "copy": True})
    assert copy == plain
    assert copy["session"]["text"] == "plain and copy see the same words"


# ---------------------------------------------------------------------------
# (4) near-cap: escape-heavy + multibyte payloads arrive whole under the 7 MiB bound
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "note"),
    [
        ("\x01" * 1_000_000, "C0 controls escape 6× (\\u00XX) ⇒ ~6 MB line"),
        ("漢字" * 150_000, "CJK stays RAW under ensure_ascii=False (byte ≠ char)"),
    ],
    ids=["escape-heavy", "multibyte-raw"],
)
def test_session_reply_near_cap_multibyte_and_escape_heavy(sess_env, text, note):
    """Near-cap payloads (≤ the store's 1 MiB) arrive WHOLE under MAX_SESSION_REPLY_BYTES;
    the store's truncated flag (and every other field) is honored verbatim."""
    d, sock_path, _cs = sess_env
    _seed_session(d, text)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(10)
    s.connect(sock_path)
    s.sendall(b'{"cmd":"session"}\n')
    buf = bytearray()
    while b"\n" not in buf:
        chunk = s.recv(1 << 20)
        if not chunk:
            break
        buf += chunk
    s.close()
    assert b"\n" in buf, "the reply must be ONE complete LF-terminated line (no EOF mid-line)"
    line = bytes(buf)
    snap = d.session_snapshot()
    r = json.loads(line.decode("utf-8"))
    assert r["ok"] is True and r["session"]["text"] == snap["text"] == text, note
    assert r["session"]["truncated"] == snap["truncated"], "the store's truncated flag is honored"
    assert SNAPSHOT_KEYS <= set(r["session"])
    assert len(line) <= dm.MAX_SESSION_REPLY_BYTES, "the whole line respects its 7 MiB bound"


# ---------------------------------------------------------------------------
# (5) impossible over-cap line: a SMALL normal error — no clipping, no text in logs
# ---------------------------------------------------------------------------


def test_session_reply_over_cap_gets_small_error_no_clip(sess_env, monkeypatch, caplog):
    """A forced over-cap line (tiny bound) yields the small structured error through the
    normal 32 KiB path; the session text is never clipped-and-sent, never logged."""
    d, sock_path, _cs = sess_env
    text = " ".join(f"word{i}" for i in range(5_000))
    _seed_session(d, text)
    monkeypatch.setattr(dm, "MAX_SESSION_REPLY_BYTES", 64)  # impossible: forces the error path
    with caplog.at_level(logging.DEBUG, logger="voice_typing.daemon"):
        r = ask(sock_path, {"cmd": "session"})
    assert r == {"ok": False, "error": "session reply too large"}
    assert "word" not in json.dumps(r), "never a clipped session"
    served = " ".join(rec.getMessage() for rec in caplog.records)
    assert "word" not in served, "no session text in the logs (codes/counts only)"
    assert d.session_snapshot()["text"] == text, "the store is untouched by the error path"


# ---------------------------------------------------------------------------
# (6) a stalled reader: capped write → connection CLOSED, server keeps serving
# ---------------------------------------------------------------------------


def test_session_reply_stalled_writer_closes_and_server_keeps_serving(sess_env, caplog):
    """A client that sends ``session`` and never reads cannot wedge its thread: the 2 s
    absolute whole-write cap gives up, ONE codes-only debug line notes it, that
    connection is CLOSED (the stalled client sees EOF when it finally reads), and a
    second client is served immediately — with no unhandled traceback."""
    d, sock_path, _cs = sess_env
    big = "\x01" * 400_000  # escapes to ~2.4 MB — cannot fit any socket buffer at once
    _seed_session(d, big)
    with caplog.at_level(logging.DEBUG, logger="voice_typing.daemon"):
        stalled = ask(sock_path, {"cmd": "session"}, read=False)  # never reads
        t0 = time.monotonic()
        while time.monotonic() - t0 < 6.0:
            if any("write" in r.getMessage().lower() for r in caplog.records):
                break
            time.sleep(0.05)
        r = _status_ok(sock_path)  # a second client must NOT wait behind the stalled one
    assert r.get("ok") is True, "the server kept serving"
    assert any("write" in rec.getMessage().lower() for rec in caplog.records), \
        "the capped writer never released within its cap"
    assert time.monotonic() - t0 < 6.0
    stalled.settimeout(10)
    # The client first drains whatever prefix reached its kernel buffer (send_line_capped
    # makes partial progress), then MUST hit EOF: the server closed the connection instead
    # of leaving it open (a later reply could never stack behind the partial bytes).
    saw_eof = False
    drain_deadline = time.monotonic() + 10
    while time.monotonic() < drain_deadline:
        if stalled.recv(65536) == b"":
            saw_eof = True
            break
    assert saw_eof, "the stalled connection was CLOSED (EOF), not left open"
    stalled.close()
    served = " ".join(rec.getMessage() for rec in caplog.records)
    assert "FrameError" not in served and "Traceback" not in served, "no unhandled traceback"
    assert "\x01" not in served, "codes/counts only — no session text in the logs"


# ---------------------------------------------------------------------------
# (7) a capped OR failed session write closes the connection (nothing stacked)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["capped", "oserror"], ids=["capped", "oserror"])
def test_session_reply_capped_or_failed_write_closes_connection(sess_env, monkeypatch, caplog, mode):
    """``send_line_capped`` returning False (cap) or raising OSError both CLOSE the
    connection immediately: no reply bytes for the session, nothing stacked behind the
    half-sent line, and ONE codes-only debug line — never a traceback."""
    d, sock_path, _cs = sess_env
    _seed_session(d, "sent only under a working writer")

    def _double(conn, line, **kw):
        if mode == "capped":
            return False
        raise OSError("hard send failure")

    monkeypatch.setattr(dm, "send_line_capped", _double)
    with caplog.at_level(logging.DEBUG, logger="voice_typing.daemon"):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(5)
        s.connect(sock_path)
        s.sendall(b'{"cmd":"status"}\n')
        pre = json.loads(_recv_line(s).decode("utf-8"))
        assert pre.get("ok") is True, "an ordinary reply before the session still works"
        s.sendall(b'{"cmd":"session"}\n')
        assert s.recv(65536) == b"", "the session write failed → CLOSED with zero reply bytes"
        try:
            s.sendall(b'{"cmd":"status"}\n')
            assert s.recv(65536) == b"", "nothing stacked on the closed connection"
        except BrokenPipeError:
            pass  # the kernel already knew the peer closed -- nothing can ever stack
        s.close()
    served = " ".join(rec.getMessage() for rec in caplog.records)
    assert any("session reply: write capped or failed" in rec.getMessage() for rec in caplog.records), \
        "ONE codes-only debug line for the failed write"
    assert "sent only under a working writer" not in served, "no session text in the logs"
    assert "Traceback" not in served and "FrameError" not in served


# ---------------------------------------------------------------------------
# (8) a SUCCESSFUL session reply keeps the connection generic (the lockstep)
# ---------------------------------------------------------------------------


def test_session_reply_connection_stays_generic_after_success(sess_env):
    """ONE connection: status → session → status — three replies in order, nothing extra.
    The generic lockstep survives a successful session reply (core.md)."""
    d, sock_path, _cs = sess_env
    _seed_session(d, "the middle reply of three")
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(10)
    s.connect(sock_path)
    try:
        replies = []
        for req in ({"cmd": "status"}, {"cmd": "session"}, {"cmd": "status"}):
            s.sendall((json.dumps(req) + "\n").encode("utf-8"))
            replies.append(json.loads(_recv_line(s).decode("utf-8")))
        assert replies[0].get("ok") is True and replies[2].get("ok") is True
        assert replies[1].get("ok") is True
        assert replies[1]["session"]["text"] == "the middle reply of three"
        # nothing extra was pushed: a fourth read finds silence (timeout) or clean EOF --
        # never a stray reply.
        s.settimeout(0.3)
        try:
            extra = s.recv(65536)
        except socket.timeout:
            extra = b""  # timeout == silence == correct
        assert extra == b"", "no extra bytes after the three replies"
    finally:
        s.close()

"""tests/test_voicectl_session.py — P1.M6.T2.S3: real-daemon session_reply semantics.

The DAEMON half of the `voicectl session [--copy]` surface (PRD §4.2sexies R.6): what the
control socket answers for {"cmd": "session"} on a REAL VoiceTypingDaemon driven exactly the
way tests/test_session_recovery.py drives it (fakes ONLY — no CUDA, no subprocess, no live
desktop; AGENTS.md). The CLIENT half lives in tests/test_voicectl.py (format_result, main()
orchestration, mocked wl-copy/wl-paste); the dispatch/socket layer lives in
tests/test_control_socket.py. Pinned here:
  - none → {"ok": false, "error": "no completed session yet"} (G1: rides the existing
    ok:false path → client exit 1, clipboard untouched);
  - completed → {"ok": true, "session": <the S2 snapshot dict, verbatim>};
  - an open draft (moving partial) is INVISIBLE — the previous completed session answers;
  - the served log line is counts-only (R.6 log law: never the session text).

Run:
    cd /home/dustin/projects/voice-typing
    timeout 300 .venv/bin/python -m pytest tests/test_voicectl_session.py -q
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(
    0, str(Path(__file__).resolve().parent)
)  # sibling-test fixture imports

import test_daemon as td  # noqa: E402 — stream-edit fakes (_make_lazy_daemon, _fake_host_factory)

_NONE_REPLY = {"ok": False, "error": "no completed session yet"}


def _make_stream_daemon():
    """An ARMED stream-edit daemon over test_daemon's fakes (the S2 driving pattern —
    tests/test_session_recovery.py::_make_stream_daemon, verbatim). recorder=None so
    _load_host uses the host_factory; no threads run; events are driven synchronously."""
    d, fb = td._make_lazy_daemon(host_factory=td._fake_host_factory(spawn_result=True))
    assert d._load_host() is True
    d.start()  # → _arm() under the lock (open_session included)
    return d, fb, d._backend


def _disarm(d):
    """Disarm under the daemon lock (the S2 pattern — _disarm is the internal funnel)."""
    with d._lock:
        d._disarm()


def test_session_reply_none_maps_to_error():
    """(c) fresh daemon (empty store) → the ok:false error reply — NOT a {"session": null}
    shape (G1 anti-pattern): the client's existing error path yields exit 1 untouched."""
    d, _fb, _be = _make_stream_daemon()
    assert d.session_reply() == _NONE_REPLY


def test_session_reply_completed_carries_snapshot():
    """(a) arm → accepted final → disarm → {"ok": true, "session": <S2 snapshot verbatim>},
    exactly {ok, session} on the wire (no status keys leak into the session reply)."""
    d, _fb, _be = _make_stream_daemon()
    d.on_final("hello world")
    _disarm(d)
    reply = d.session_reply()
    assert set(reply) == {"ok", "session"}
    assert reply["ok"] is True
    snap = reply["session"]
    assert snap["text"] == "hello world"
    assert snap["truncated"] is False and snap["finals_dropped"] == 0
    assert snap["finals"] == 1 and snap["tail_chars"] == 0
    assert isinstance(snap["ended_monotonic"], float)
    assert set(snap) == {
        "text",
        "truncated",
        "finals",
        "finals_dropped",
        "tail_chars",
        "ended_monotonic",
    }


def test_session_reply_copy_flag_accepted():
    """The additive 'copy' payload key is read by dispatch and passed through (informational
    on the daemon side — the copy itself is client-side); the reply shape is unchanged."""
    d, _fb, _be = _make_stream_daemon()
    d.on_final("copied text")
    _disarm(d)
    assert d.session_reply(copy=True)["session"]["text"] == "copied text"
    assert d.session_reply(copy=False)["session"]["text"] == "copied text"


def test_session_reply_never_exposes_open_draft():
    """(f) an armed session with a live partial is INVISIBLE: session_reply() still answers
    the previous COMPLETED session; the draft string appears NOWHERE in the reply."""
    d, _fb, _be = _make_stream_daemon()
    d.on_final("the keeper")
    _disarm(d)
    d.start()  # re-arm: a NEW session opens (session #2, still empty)
    d._on_partial("moving draft tail")  # the live draft — must not leak
    reply = d.session_reply()
    assert reply["ok"] is True
    assert reply["session"]["text"] == "the keeper"
    assert "moving draft tail" not in json.dumps(reply)


def test_session_reply_log_is_counts_only(caplog):
    """(R.6 log law) the served INFO line carries counts/times ONLY — never the session text."""
    d, _fb, _be = _make_stream_daemon()
    secret = "secret transcript words"
    with caplog.at_level("INFO", logger="voice_typing.daemon"):
        d.on_final(secret)
        _disarm(d)
        d.session_reply(copy=True)
        d.session_reply(copy=False)
    served = [
        r.getMessage() for r in caplog.records if "session served" in r.getMessage()
    ]
    assert len(served) == 2, served  # one line per session_reply() call
    for line in served:
        assert re.search(
            r"session recovery: session served copy=[01] chars=\d+ truncated=[01]",
            line,
        ), line
        assert secret not in line  # R.6: no transcript-bearing logs
    assert "copy=1" in served[0] and "copy=0" in served[1]


# =============================================================================
# BUG-001 CLI half (P1.M2.T1.S3) — ADDITIVE: the bounded, complete-line session
# read. The daemon (S2) answers `session` with its own larger reply class
# (daemon.MAX_SESSION_REPLY_BYTES, 7 MiB incl. LF); the client reads it with the
# SAME cap AND requires the complete LF-terminated line. Over-cap or incomplete
# replies fail cleanly: exit 1, fixed-words stderr, EMPTY stdout, clipboard
# helper never called. Hermetic: a raw unix-socket peer (no daemon) + a mocked
# _copy_session_to_clipboard (G10: never a real clipboard).
# =============================================================================

import os as _os
import socket as _socket
import threading as _threading

from voice_typing import ctl as _ctl  # noqa: E402
from voice_typing import daemon as _daemon  # noqa: E402

_SESSION_MAX = 7 << 20  # daemon.MAX_SESSION_REPLY_BYTES — 7 MiB INCLUDING the framing newline


def _serve_one(socket_path: str, payload: bytes, requests: list[str]) -> _threading.Thread:
    """ONE raw fake peer: bind+listen SYNCHRONOUSLY (no connect/bind race), then a
    thread accepts, reads the client's request line (recorded), sends `payload`
    verbatim (any bytes — may lack the LF, may exceed any cap), closes. Tolerates
    the client hanging up early (the over-cap refusal path)."""
    if _os.path.exists(socket_path):
        _os.unlink(socket_path)  # a closed unix socket leaves its file behind
    srv = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
    srv.bind(socket_path)
    srv.listen(1)

    def _run() -> None:
        try:
            conn, _ = srv.accept()
            with conn:
                buf = bytearray()
                while b"\n" not in buf:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buf.extend(chunk)
                requests.append(bytes(buf).split(b"\n", 1)[0].decode("utf-8", "replace"))
                try:
                    conn.sendall(payload)
                except OSError:
                    pass  # client refused an over-cap reply and hung up — expected
        except OSError:
            pass  # accept hiccup: client-side assertions fail loudly
        finally:
            srv.close()

    t = _threading.Thread(target=_run, daemon=True)
    t.start()
    return t


def _session_wire(monkeypatch, tmp_path):
    """Point XDG_RUNTIME_DIR at tmp_path and return the canonical socket path."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    sock_dir = tmp_path / "voice-typing"
    sock_dir.mkdir(parents=True, exist_ok=True)
    return str(sock_dir / "control.sock")


def _long_session_payload(text: str) -> bytes:
    """The S2 session reply shape (format_result reads session.text) as ONE wire line."""
    reply = {
        "ok": True,
        "session": {
            "text": text,
            "truncated": False,
            "finals": 12000,
            "finals_dropped": 0,
            "tail_chars": 0,
            "ended_monotonic": 1.0,
        },
    }
    return (json.dumps(reply) + "\n").encode("utf-8")


def test_session_client_cap_matches_daemon():
    """The client bound is EXACTLY S2's daemon constant (shared cap, never duplicated)."""
    assert _ctl._SESSION_REPLY_MAX_BYTES == _daemon.MAX_SESSION_REPLY_BYTES == _SESSION_MAX


def test_main_session_long_reply_prints_exact_text(monkeypatch, tmp_path, capsys):
    """(a) A > 32 KiB reply (the old daemon cap) prints session.text + ONE newline,
    exit 0 — the full retained text within the store cap."""
    big = ("lorem ipsum dolor " * 5000).strip()  # ~85 KB — far past the old 32 KiB class
    assert len(big.encode("utf-8")) > 32 * 1024
    path = _session_wire(monkeypatch, tmp_path)
    t = _serve_one(path, _long_session_payload(big), [])
    code = _ctl.main(["session"])
    t.join(timeout=5)
    out = capsys.readouterr().out
    assert code == 0
    assert out == big + "\n"


def test_main_session_copy_hands_exact_text(monkeypatch, tmp_path, capsys):
    """(a)+(c) --copy: {"copy": true} on the wire; the helper gets EXACTLY session.text;
    stdout is only the 'copied N chars' notice."""
    big = ("alpha beta gamma delta " * 4000).strip()
    calls: list[str] = []
    monkeypatch.setattr(_ctl, "_copy_session_to_clipboard", lambda t: (calls.append(t), (True, ""))[1])
    path = _session_wire(monkeypatch, tmp_path)
    requests: list[str] = []
    t = _serve_one(path, _long_session_payload(big), requests)
    code = _ctl.main(["session", "--copy"])
    t.join(timeout=5)
    out = capsys.readouterr().out
    assert code == 0
    assert calls == [big]  # EXACTLY session.text — byte-exact payload
    assert out == f"copied {len(big)} chars\n"
    assert json.loads(requests[0])["copy"] is True  # (c) wire flag preserved


def test_main_session_over_cap_fails_clean(monkeypatch, tmp_path, capsys):
    """(b) Over-cap reply (tiny monkeypatched bound): exit 1, stderr names the bound,
    stdout EMPTY, clipboard helper never called."""
    calls: list[str] = []
    monkeypatch.setattr(_ctl, "_copy_session_to_clipboard", lambda t: calls.append(t))
    monkeypatch.setattr(_ctl, "_SESSION_REPLY_MAX_BYTES", 64)
    path = _session_wire(monkeypatch, tmp_path)
    payload = _long_session_payload("x" * 4096)  # far past the 64-byte bound
    t = _serve_one(path, payload, [])
    code = _ctl.main(["session"])
    t.join(timeout=5)
    out, err = capsys.readouterr()
    assert code == 1
    assert out == ""
    assert "exceeded 64 bytes" in err
    assert "x" * 16 not in err  # the error names the bound, never reply content
    assert calls == []  # no clipboard side effect


def test_main_session_incomplete_reply_fails_clean(monkeypatch, tmp_path, capsys):
    """(b) EOF before the newline: exit 1, fixed-words stderr, stdout EMPTY, clipboard
    helper never called — a partial reply is never printed or copied."""
    calls: list[str] = []
    monkeypatch.setattr(_ctl, "_copy_session_to_clipboard", lambda t: calls.append(t))
    path = _session_wire(monkeypatch, tmp_path)
    partial = json.dumps({"ok": True, "session": {"text": "half a sent"}}).encode("utf-8")
    t = _serve_one(path, partial, [])  # NO trailing newline, then close
    code = _ctl.main(["session"])
    t.join(timeout=5)
    out, err = capsys.readouterr()
    assert code == 1
    assert out == ""
    assert "ended before its newline" in err
    assert "half a sent" not in err  # no reply content in the error
    assert calls == []


def test_main_session_none_reply_unchanged(monkeypatch, tmp_path, capsys):
    """(c) The no-session reply rides the SAME bounded branch — the fixed message, exit 1,
    clipboard untouched — and (Issue 2) the error rides STDERR with stdout EMPTY, so
    `voicectl session | wl-copy` can never copy an error string."""
    calls: list[str] = []
    monkeypatch.setattr(_ctl, "_copy_session_to_clipboard", lambda t: calls.append(t))
    path = _session_wire(monkeypatch, tmp_path)
    payload = (json.dumps({"ok": False, "error": "no completed session yet"}) + "\n").encode("utf-8")
    t = _serve_one(path, payload, [])
    code = _ctl.main(["session"])
    t.join(timeout=5)
    out, err = capsys.readouterr()
    assert code == 1
    assert out == ""                                          # stdout purity (Issue 2): nothing to copy
    assert err == "error: no completed session yet\n"          # the SAME fixed message, on stderr
    assert calls == []


def test_send_command_default_tail_kept_newline_gate_added(monkeypatch, tmp_path):
    """(d) CRITICAL #1: WITHOUT require_newline an EOF-after-bytes reply still decodes
    the partial line (every other command's tail semantics); WITH require_newline=True
    the same bytes raise ValueError naming the condition (no content)."""
    path = _session_wire(monkeypatch, tmp_path)
    partial = b'{"a": 1}'  # valid JSON, NO framing newline (the tail-kept shape)
    t = _serve_one(path, partial, [])
    got = _ctl.send_command(path, "session")
    t.join(timeout=5)
    assert got == {"a": 1}  # default: unchanged EOF-after-bytes tail decode

    t2 = _serve_one(path, partial, [])
    with pytest.raises(ValueError, match="ended before its newline"):
        _ctl.send_command(path, "session", require_newline=True)
    t2.join(timeout=5)
    assert _os.path.exists(path)

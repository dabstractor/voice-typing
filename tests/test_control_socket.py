"""Unit + integration tests for voice_typing.daemon.ControlServer (P1.M4.T2.S1).

Three layers (research §8):
  A. _dispatch() logic — no socket; a _StubDaemon records calls + returns canned status.
  B. Real AF_UNIX round-trip — ControlServer on a tmp_path socket_path; a client connects,
     sends one JSON line, reads one response line, json.loads, asserts.
  C. Lifecycle/hardening — idempotent start, dir 0700 / socket 0600, stale-.sock recovery,
     clean stop (select-poll) joins the thread <1 s + unlinks the file.

NO RealtimeSTT / NO CUDA / NO XDG_RUNTIME_DIR (explicit socket_path under tmp_path).
Run:
    cd /home/dustin/projects/voice-typing
    .venv/bin/python -m pytest tests/test_control_socket.py -v
"""
from __future__ import annotations

import json
import os
import socket
import time as _time

import pytest

from voice_typing import daemon


class _StubDaemon:
    """Duck-type VoiceTypingDaemon for dispatch tests (no recorder, no CUDA)."""
    def __init__(self, *, listening=False, snapshot=None, session=None):
        self.calls: list[str] = []
        self._listening = listening
        self._session = session
        self.session_calls: list[bool] = []
        self.context_calls: list[tuple] = []  # P1.M1.T2.S5: (context, streaming) triples
        self._context_reply = {"ok": True, "listening": True, "context_seeded": True,
                               "context_tokens": 3}
        self._snapshot = snapshot or {
            "listening": listening, "mode": "lite", "phase": "idle", "models_loaded": True,
            "load_error": "", "partial": "", "last_final": "", "uptime_s": 0.0,
            "device": "cuda", "compute_type": "float32", "model": "small.en",
            "mic_ok": True, "mic_error": "",
        }
    def toggle(self):
        self.calls.append("toggle"); self._listening = not self._listening  # noqa: E702
    def start(self): self.calls.append("start"); self._listening = True  # noqa: E702
    def stop(self): self.calls.append("stop"); self._listening = False  # noqa: E702
    def cancel(self, *, keystroke_deleted_char: bool = True):
        # P1.M2.T7.S1: mirror VoiceTypingDaemon.cancel() — records the call, returns the shape
        # dispatch passes through verbatim ({ok, listening, **status_snapshot()}). The socket path
        # passes keystroke_deleted_char=False (daemon._dispatch, BUG-004); the stub must accept
        # the same keyword-only contract the real daemon honors (mirrors test_voicectl.py's stub).
        self.calls.append("cancel")
        return {"ok": True, "listening": self._listening, **self.status_snapshot()}
    def request_shutdown(self): self.calls.append("quit")
    def is_listening(self): return self._listening
    def status_snapshot(self):
        s = dict(self._snapshot); s["listening"] = self._listening; return s  # noqa: E702
    def session_reply(self, copy: bool = False):
        # P1.M6.T2.S3: mirror VoiceTypingDaemon.session_reply() — records the copy flag,
        # returns the canned shape (None -> the no-completed-session error).
        self.session_calls.append(bool(copy))
        if self._session is None:
            return {"ok": False, "error": "no completed session yet"}
        return {"ok": True, "session": dict(self._session)}

    def start_context(self, context, *, streaming=None):
        # P1.M1.T2.S5: mirror VoiceTypingDaemon.start_context() — records the call and
        # returns the canned reply (dispatch passes it through VERBATIM).
        self.calls.append("start-context")
        self.context_calls.append((context, streaming))
        return dict(self._context_reply)


def _wait_for(predicate, timeout=2.0, interval=0.01):
    deadline = _time.monotonic() + timeout
    while _time.monotonic() < deadline:
        if predicate():
            return True
        _time.sleep(interval)
    return predicate()


def _send(path, msg_obj_or_bytes):
    """One client round-trip: connect, send one line, read one response line, close."""
    raw = msg_obj_or_bytes if isinstance(msg_obj_or_bytes, bytes) else (
        json.dumps(msg_obj_or_bytes) + "\n"
    ).encode()
    c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    c.connect(path)
    c.sendall(raw)
    data = b""
    while not data.endswith(b"\n"):
        chunk = c.recv(4096)
        if not chunk:
            break
        data += chunk
    c.close()
    return data.decode().strip()


def _send_lines(path, *objs):
    """Send multiple JSON lines in one connection; return the list of response lines."""
    payload = b"".join((json.dumps(o) + "\n").encode() for o in objs)
    c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    c.connect(path)
    c.sendall(payload)
    data = b""
    while data.count(b"\n") < len(objs):
        chunk = c.recv(4096)
        if not chunk:
            break
        data += chunk
    c.close()
    return [ln for ln in data.decode().splitlines() if ln]


def stat_is_socket(p):
    import stat
    return stat.S_ISSOCK(os.stat(p).st_mode)


@pytest.fixture
def server(tmp_path):
    """A ControlServer on a tmp_path socket backed by a _StubDaemon."""
    path = str(tmp_path / "control.sock")
    srv = daemon.ControlServer(_StubDaemon(), socket_path=path)
    srv.start()
    yield srv, path
    srv.stop()


def test_dispatch_exception_gets_one_error_reply_and_connection_survives(tmp_path):
    """Validation 2026-12-16 Issue 1 (layer 3): an exception ESCAPING _dispatch (a daemon
    arm path blowing up) must NOT kill the per-connection worker — the client gets ONE
    generic error reply (instead of 'daemon closed the connection without replying') and
    the connection keeps serving."""

    class _ExplodingDaemon(_StubDaemon):
        def toggle(self):
            raise RuntimeError("arm path exploded")

    path = str(tmp_path / "control.sock")
    srv = daemon.ControlServer(_ExplodingDaemon(), socket_path=path)
    srv.start()
    try:
        # ONE connection, TWO requests: the failing toggle AND a healthy status after it.
        lines = _send_lines(path, {"cmd": "toggle"}, {"cmd": "status"})
        assert len(lines) == 2               # one reply per request — the worker survived
        first = json.loads(lines[0])
        assert first["ok"] is False
        assert first["error"] == "internal daemon error"
        second = json.loads(lines[1])
        assert second["ok"] is True          # the connection keeps serving
    finally:
        srv.stop()


# --- A. dispatch logic (no socket) --------------------------------------------------------

def _disp(msg_obj_or_str):
    return daemon.ControlServer(_StubDaemon())._dispatch(
        msg_obj_or_str if isinstance(msg_obj_or_str, str) else json.dumps(msg_obj_or_str)
    )


def test_dispatch_toggle():
    r = _disp({"cmd": "toggle"})
    assert r["ok"] is True and r["listening"] is True and "device" in r   # uniform payload


def test_dispatch_status_has_all_keys():
    r = _disp({"cmd": "status"})
    assert set(r) == {"ok", "listening", "mode", "phase", "models_loaded", "load_error",
                      "partial", "last_final", "uptime_s", "device", "compute_type",
                      "model", "mic_ok", "mic_error"}   # ok + the 13-key Rev 2 snapshot


def test_dispatch_start_stop_set_listening():
    assert _disp({"cmd": "start"})["listening"] is True
    assert _disp({"cmd": "stop"})["listening"] is False


def test_dispatch_lite_commands_are_unknown_except_toggle_lite_alias():
    """Rev 2 (P1.M1.T2.S2): start-lite is gone — unknown-command reply. toggle-lite survives
    ONLY as a deprecated migration alias for `toggle` (validation Issue 2: pre-Rev-2 keybind
    wrappers still call it), so over the socket it dispatches exactly like toggle."""
    assert _disp({"cmd": "start-lite"}) == {"ok": False, "error": "unknown command: 'start-lite'"}
    assert _disp({"cmd": "toggle-lite"}) == _disp({"cmd": "toggle"})   # identical payload
    assert _disp({"cmd": "toggle-lite"})["listening"] is True           # ...and it arms


def test_dispatch_status_response_carries_mode():
    """The wire status response carries the daemon's 'mode' field.

    The shared _StubDaemon.status_snapshot() carries the Rev 2 CONSTANT 'lite'; this subclass
    proves the {'ok': True, **status_snapshot()} spread surfaces mode on the wire (the PRD §4.2
    status-payload contract) even when a daemon reports a different value.
    """
    class _ModeDaemon(_StubDaemon):
        def status_snapshot(self):
            return {**super().status_snapshot(), "mode": "other"}

    srv = daemon.ControlServer(_ModeDaemon())
    r = srv._dispatch(json.dumps({"cmd": "status"}))
    assert r["ok"] is True
    assert r.get("mode") == "other", f"status response missing 'mode': {r}"


def test_dispatch_quit_calls_request_shutdown():
    d = _StubDaemon()
    daemon.ControlServer(d)._dispatch(json.dumps({"cmd": "quit"}))
    assert d.calls == ["quit"]
    r = daemon.ControlServer(_StubDaemon())._dispatch(json.dumps({"cmd": "quit"}))
    assert r == {"ok": True, "shutting_down": True}


def test_dispatch_unknown_command():
    assert _disp({"cmd": "frobnicate"}) == {"ok": False, "error": "unknown command: 'frobnicate'"}


def test_dispatch_missing_cmd():
    assert _disp({})["ok"] is False and "unknown command" in _disp({})["error"]


def test_dispatch_malformed_json():
    r = _disp("not json{")
    assert r["ok"] is False and r["error"].startswith("malformed JSON:")


def test_dispatch_empty_line():
    # BUG-005: an empty request line is just malformed JSON — it must get the standard error
    # reply, never silence (silence hangs a client forever on the timeout-less control socket).
    for line in ("", "   "):
        r = _disp(line)
        assert r["ok"] is False
        assert r["error"].startswith("malformed JSON:")


def test_dispatch_non_dict_json():
    for bad in ('"a string"', "42", "[1,2]"):
        assert _disp(bad) == {"ok": False, "error": "request must be a JSON object"}


# --- B. real-socket round-trip ------------------------------------------------------------

def test_round_trip_status(server):
    _srv, path = server
    r = json.loads(_send(path, {"cmd": "status"}))
    assert r["ok"] is True and r["device"] == "cuda"


def test_round_trip_toggle_then_status(server):
    _srv, path = server
    json.loads(_send(path, {"cmd": "toggle"}))      # arms
    r = json.loads(_send(path, {"cmd": "status"}))
    assert r["listening"] is True


def test_round_trip_malformed_over_wire(server):
    _srv, path = server
    r = json.loads(_send(path, b"garbled\n"))
    assert r["ok"] is False


def test_round_trip_multi_line_one_connection(server):
    _srv, path = server
    lines = _send_lines(path, {"cmd": "start"}, {"cmd": "stop"}, {"cmd": "status"})
    assert len(lines) == 3
    assert json.loads(lines[0])["listening"] is True
    assert json.loads(lines[1])["listening"] is False


def test_round_trip_empty_line_gets_error_reply(server):
    # BUG-005: the reported hang — a bare newline (and a whitespace-only line) used to get NO
    # response, wedging the client on the timeout-less socket. Each must now yield exactly one
    # malformed-JSON error line (the _send helper itself is the hang repro: it blocks until a
    # reply line arrives).
    _srv, path = server
    for raw in (b"\n", b"   \n"):
        r = json.loads(_send(path, raw))
        assert r["ok"] is False
        assert r["error"].startswith("malformed JSON:")


def test_round_trip_empty_line_mid_connection(server):
    # BUG-005: an error reply mid-connection must neither kill the loop nor desync the
    # one-response-per-request-line lockstep: valid, empty, valid over ONE connection -> 3 replies.
    _srv, path = server
    payload = (
        json.dumps({"cmd": "start"}) + "\n\n" + json.dumps({"cmd": "status"}) + "\n"
    ).encode()
    c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    c.connect(path)
    c.sendall(payload)
    data = b""
    while data.count(b"\n") < 3:
        chunk = c.recv(4096)
        if not chunk:
            break
        data += chunk
    c.close()
    lines = [ln for ln in data.decode().splitlines() if ln]
    assert len(lines) == 3
    assert json.loads(lines[0])["listening"] is True  # valid request 1 processed
    assert json.loads(lines[1])["ok"] is False        # empty line -> malformed-JSON reply
    assert json.loads(lines[2])["ok"] is True          # loop survived; valid request 2 processed


def test_round_trip_quit(server):
    _srv, path = server
    r = json.loads(_send(path, {"cmd": "quit"}))
    assert r == {"ok": True, "shutting_down": True}


# --- C. lifecycle / hardening -------------------------------------------------------------

def test_start_creates_dir_0700_and_socket_0600(tmp_path):
    path = str(tmp_path / "sub" / "control.sock")
    srv = daemon.ControlServer(_StubDaemon(), socket_path=path)
    srv.start()
    try:
        assert oct(os.stat(tmp_path / "sub").st_mode & 0o777) == "0o700"
        assert oct(os.stat(path).st_mode & 0o777) == "0o600"
    finally:
        srv.stop()


def test_start_recovers_stale_socket_file(tmp_path):
    path = str(tmp_path / "control.sock")
    open(path, "w").close()                # pre-existing stale file -> would block bind
    srv = daemon.ControlServer(_StubDaemon(), socket_path=path)
    srv.start()
    try:
        assert os.path.exists(path) and stat_is_socket(path)
    finally:
        srv.stop()


def test_start_is_idempotent(tmp_path):
    path = str(tmp_path / "control.sock")
    srv = daemon.ControlServer(_StubDaemon(), socket_path=path)
    srv.start()
    t1 = srv._thread
    srv.start()          # second start is a no-op
    t2 = srv._thread
    assert t1 is t2
    srv.stop()


def test_stop_joins_thread_and_unlinks(tmp_path):
    path = str(tmp_path / "control.sock")
    srv = daemon.ControlServer(_StubDaemon(), socket_path=path)
    srv.start()
    srv.stop()
    assert srv._thread is not None and not srv._thread.is_alive()
    assert not os.path.exists(path)


def test_default_socket_path_honors_xdg(monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/tmp/fake-xdg-123")
    assert daemon._default_control_socket_path() == "/tmp/fake-xdg-123/voice-typing/control.sock"


def test_default_socket_path_raises_when_xdg_unset(monkeypatch):
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    with pytest.raises(RuntimeError):
        daemon._default_control_socket_path()


# --- P1.M2.T7.S1: dispatch 'cancel' -------------------------------------------------------


def test_dispatch_cancel_routes_to_daemon_cancel_and_returns_shape():
    """'cancel' dispatches to daemon.cancel() exactly once and returns its dict verbatim — the
    {ok: true, listening: true, **status} shape voicectl renders as 'listening: on' (exit 0)."""
    stub = _StubDaemon(listening=True)
    r = daemon.ControlServer(stub)._dispatch(json.dumps({"cmd": "cancel"}))
    assert stub.calls == ["cancel"]
    assert r["ok"] is True
    assert r["listening"] is True
    assert "mode" in r   # the uniform status payload rides along


def test_dispatch_cancel_disarmed_still_ok():
    """cancel while disarmed: the stub mirrors the daemon's idempotent ok (no error, no 500-style
    reply) — dispatch must not special-case the disarmed state."""
    stub = _StubDaemon(listening=False)
    r = daemon.ControlServer(stub)._dispatch(json.dumps({"cmd": "cancel"}))
    assert stub.calls == ["cancel"]
    assert r["ok"] is True and r["listening"] is False


def test_dispatch_cancel_near_miss_still_unknown():
    """Guards the unknown-command fallthrough ordering: a near-miss of 'cancel' is still unknown
    (the 'cancel' case must not shadow other commands, and vice versa)."""
    assert _disp({"cmd": "cancel-now"}) == {"ok": False, "error": "unknown command: 'cancel-now'"}


# --- P1.M6.T2.S3: dispatch 'session' ------------------------------------------------------

_SESSION = {
    "text": "hello world", "truncated": False, "finals": 2,
    "finals_dropped": 0, "tail_chars": 0, "ended_monotonic": 12345.678,
}


def test_dispatch_session_returns_reply_verbatim():
    """'session' dispatches to daemon.session_reply() and returns its dict verbatim — NOT via
    _arm_response, so no status keys leak into the reply (it is exactly {ok, session})."""
    stub = _StubDaemon(session=dict(_SESSION))
    r = daemon.ControlServer(stub)._dispatch(json.dumps({"cmd": "session"}))
    assert r == {"ok": True, "session": dict(_SESSION)}
    assert set(r) == {"ok", "session"}


def test_dispatch_session_reads_copy_flag():
    """The dispatch reads the additive 'copy' payload key (send_command extra keys, P1.M6.T2.S3):
    {"cmd":"session","copy":true} -> session_reply(copy=True); key absent -> copy=False."""
    stub = _StubDaemon(session=dict(_SESSION))
    daemon.ControlServer(stub)._dispatch(json.dumps({"cmd": "session", "copy": True}))
    assert stub.session_calls == [True]
    stub2 = _StubDaemon(session=dict(_SESSION))
    daemon.ControlServer(stub2)._dispatch(json.dumps({"cmd": "session"}))
    assert stub2.session_calls == [False]


def test_dispatch_session_none_is_error():
    """No completed session in the store -> the daemon's own ok:false reply rides the existing
    error path (client exit 1, clipboard untouched — G1)."""
    assert _disp({"cmd": "session"}) == {"ok": False, "error": "no completed session yet"}


def test_socket_session_round_trip(server):
    """Real AF_UNIX round-trip: the session reply survives the wire verbatim, in both variants."""
    _srv, path = server
    r = json.loads(_send(path, {"cmd": "session"}))
    assert r == {"ok": False, "error": "no completed session yet"}   # none-variant (default stub)
    _srv._daemon._session = dict(_SESSION)
    r = json.loads(_send(path, {"cmd": "session"}))
    assert r == {"ok": True, "session": dict(_SESSION)}


# --- P1.M1.T2.S5: start-context routing (§4.8.1 A) ----------------------------------------

def _disp_on(stub, msg_obj_or_str):
    """_dispatch on a KNOWN stub (so the recorded call is assertable — unlike _disp)."""
    return daemon.ControlServer(stub)._dispatch(
        msg_obj_or_str if isinstance(msg_obj_or_str, str) else json.dumps(msg_obj_or_str)
    )


def test_dispatch_start_context_routes_with_mode_and_default_none():
    """start-context reaches daemon.start_context(context, streaming=...) with mode mapped:
    stream -> True, block -> False, absent -> None; the reply passes through verbatim."""
    stub = _StubDaemon()
    r = _disp_on(stub, {"cmd": "start-context", "context": "abc", "mode": "stream"})
    assert stub.context_calls == [("abc", True)]
    assert r == stub._context_reply  # passthrough, untouched
    stub_b = _StubDaemon()
    _disp_on(stub_b, {"cmd": "start-context", "context": "abc", "mode": "block"})
    assert stub_b.context_calls == [("abc", False)]
    stub_n = _StubDaemon()
    _disp_on(stub_n, {"cmd": "start-context", "context": "abc"})
    assert stub_n.context_calls == [("abc", None)]
    assert stub_n.calls == ["start-context"]


def test_dispatch_start_context_rejects_bad_mode_without_echo():
    """mode outside {block, stream, absent} -> ok:false; the bad value is NEVER echoed and
    the daemon is not called (no coercion, CRITICAL #12)."""
    stub = _StubDaemon()
    r = _disp_on(stub, {"cmd": "start-context", "context": "abc", "mode": "Stream"})
    assert r["ok"] is False and r["context_seeded"] is False
    assert stub.context_calls == []
    assert "Stream" not in json.dumps(r)  # the invalid value is not reflected anywhere


def test_dispatch_start_context_rejects_missing_or_non_string_context():
    """Missing / non-string context -> ok:false WITHOUT str()-coercion; never dispatched."""
    for msg in (
        {"cmd": "start-context"},
        {"cmd": "start-context", "mode": "block"},  # mode valid but context missing
        {"cmd": "start-context", "context": 123},
        {"cmd": "start-context", "context": {"nested": True}},
        {"cmd": "start-context", "context": ["a"]},
    ):
        stub = _StubDaemon()
        r = _disp_on(stub, msg)
        assert r["ok"] is False and stub.context_calls == [], msg
        assert r["context_seeded"] is False


def test_socket_start_context_round_trip(server):
    """Real AF_UNIX round-trip: the start-context reply survives the wire verbatim."""
    _srv, path = server
    r = json.loads(_send(path, {"cmd": "start-context", "context": "abc", "mode": "block"}))
    assert r == _srv._daemon._context_reply
    assert _srv._daemon.context_calls == [("abc", False)]


# ===========================================================================
# P1.M4.T2.S2 — the request field "vocab" (PRD §4.11, architecture contract 6):
# _dispatch re-validates it BEFORE any arm state change, refuses unknown names
# and non-strings with the fixed {ok:false, listening:false} convention, passes
# a broken store through (P1.M4.T3.S2 degrades it to vocabulary off + warning),
# and passes kw ONLY when the request carries it (duck-typed no-arg stubs keep
# working; the no-field wire is byte-identical).
# ===========================================================================

from voice_typing import vocabulary  # P1.M4.T2.S2: store seam for the "vocab" field tests


class _KwargStubDaemon(_StubDaemon):
    """_StubDaemon that records the arm kwargs (P1.M4.T2.S2): toggle/start take **kw;
    start_context takes the vocab keyword. arm_kwargs entries are (name, ...) tuples —
    the empty-dict case proves the no-arg contract still rides the same path."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.arm_kwargs: list[tuple] = []

    def toggle(self, **kw):
        self.arm_kwargs.append(("toggle", kw))
        return super().toggle()

    def start(self, **kw):
        self.arm_kwargs.append(("start", kw))
        return super().start()

    def start_context(self, context, *, streaming=None, vocab=None):
        self.arm_kwargs.append(("start-context", context, streaming, vocab))
        return super().start_context(context, streaming=streaming)


@pytest.fixture
def xdg_store(monkeypatch, tmp_path):
    """XDG_CONFIG_HOME -> tmp_path, with a seeded store holding the 'linux' profile
    (default_store() resolves XDG_CONFIG_HOME at CALL time, so setenv precedes every use)."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    vocabulary.default_store().add("systemd", profile="linux")
    return tmp_path


def test_dispatch_vocab_valid_toggle_passes_kwarg(xdg_store):
    """D1: {"cmd":"toggle","vocab":"linux"} -> ok; the daemon gets vocab= only."""
    stub = _KwargStubDaemon()
    r = _disp_on(stub, {"cmd": "toggle", "vocab": "linux"})
    assert r["ok"] is True
    assert stub.arm_kwargs == [("toggle", {"vocab": "linux"})]


def test_dispatch_vocab_start_block_combines_streaming_and_vocab(xdg_store):
    """D2: start-block carries BOTH streaming=False and vocab (the wire keeps mode + vocab)."""
    stub = _KwargStubDaemon()
    r = _disp_on(stub, {"cmd": "start-block", "vocab": "linux"})
    assert r["ok"] is True
    assert stub.arm_kwargs == [("start", {"streaming": False, "vocab": "linux"})]


def test_dispatch_vocab_toggle_stream_off(xdg_store):
    """D3: 'off' is a VALID choice — toggle-stream arms with streaming=True + vocab='off'."""
    stub = _KwargStubDaemon()
    r = _disp_on(stub, {"cmd": "toggle-stream", "vocab": "off"})
    assert r["ok"] is True
    assert stub.arm_kwargs == [("toggle", {"streaming": True, "vocab": "off"})]


def test_dispatch_vocab_start_default(xdg_store):
    """D4: 'default' resolves with no profile of that name in the store (built-in choice)."""
    stub = _KwargStubDaemon()
    r = _disp_on(stub, {"cmd": "start", "vocab": "default"})
    assert r["ok"] is True
    assert stub.arm_kwargs == [("start", {"vocab": "default"})]


def test_dispatch_vocab_unknown_refuses_before_state_change(xdg_store):
    """D5: unknown name -> the pinned refusal; the daemon method is NEVER called, so an
    armed stub stays armed (a bad --vocab can never disarm via toggle)."""
    stub = _KwargStubDaemon(listening=True)   # armed FIRST: the refusal must not disarm
    r = _disp_on(stub, {"cmd": "toggle", "vocab": "nope"})
    assert r == {"ok": False, "listening": False,
                 "error": "start rejected: unknown vocabulary profile"}
    assert stub.arm_kwargs == []
    assert stub.is_listening() is True        # state untouched (CRITICAL #9)


def test_dispatch_vocab_non_string_refused_without_coercion(xdg_store):
    """D6: a list/number/bool in "vocab" -> the fixed type refusal; NEVER str()-coerced,
    never dispatched (a dict/number must not become a profile name; TypeError guard)."""
    for bad in (["linux"], 42, True):
        stub = _KwargStubDaemon()
        r = _disp_on(stub, {"cmd": "toggle", "vocab": bad})
        assert r == {"ok": False, "listening": False,
                     "error": "start rejected: 'vocab' must be a string"}, bad
        assert stub.arm_kwargs == [], bad


def test_dispatch_start_context_vocab_unknown_adds_context_seeded(xdg_store):
    """D7: start-context + unknown vocab -> the refusal PLUS context_seeded:false; the
    daemon method is not called (no seed side effects)."""
    stub = _KwargStubDaemon()
    r = _disp_on(stub, {"cmd": "start-context", "context": "s", "vocab": "nope"})
    assert r == {"ok": False, "listening": False, "context_seeded": False,
                 "error": "start rejected: unknown vocabulary profile"}
    assert stub.arm_kwargs == [] and stub.context_calls == []


def test_dispatch_start_context_vocab_valid_records_triple(xdg_store):
    """D8: start-context + a valid vocab -> start_context(context, streaming, vocab) recorded."""
    stub = _KwargStubDaemon()
    r = _disp_on(stub, {"cmd": "start-context", "context": "s", "vocab": "linux"})
    assert r["ok"] is True
    assert stub.arm_kwargs == [("start-context", "s", None, "linux")]


def test_dispatch_vocab_broken_store_passes_through_with_warning(xdg_store, caplog):
    """D9: an UNREADABLE store does NOT refuse (contract 1): the request passes through with
    the vocab kwarg; ONE codes-only warning is logged (never the file content). T3.S2 owns
    the degrade-to-off + warning on the real daemon."""
    broken = vocabulary.store_path()
    broken.write_bytes(b"{not json")
    stub = _KwargStubDaemon()
    with caplog.at_level("WARNING", logger="voice_typing.daemon"):
        r = _disp_on(stub, {"cmd": "toggle", "vocab": "linux"})
    assert r["ok"] is True
    assert stub.arm_kwargs == [("toggle", {"vocab": "linux"})]   # NOT refused
    assert "broken_store" in caplog.text
    assert "{not json" not in caplog.text                        # codes only, never content


def test_dispatch_no_vocab_field_keeps_no_arg_contract(xdg_store):
    """D10: the no-field wire is unchanged — toggle() rides with NO kwargs at all, and
    _arm_kwargs({}, None) == {} (the duck-typed `def toggle(self)` contract)."""
    stub = _KwargStubDaemon()
    r = _disp_on(stub, {"cmd": "toggle"})
    assert r["ok"] is True
    assert stub.arm_kwargs == [("toggle", {})]
    assert daemon.ControlServer(stub)._arm_kwargs({}, None) == {}


def test_dispatch_vocab_field_ignored_on_non_arm_commands(xdg_store):
    """D11: "vocab" on a non-arm command is IGNORED (no validation, no kwarg) — the field
    is defined ONLY on the arm commands; other clients can't wedge status/stop with it."""
    stub = _KwargStubDaemon()
    r = _disp_on(stub, {"cmd": "status", "vocab": "nope"})
    assert r["ok"] is True
    assert stub.arm_kwargs == []

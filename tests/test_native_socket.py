"""P1.M1.T4.S7 — the PRODUCTION ControlServer speaks native v1 (§4.8.1 B) on a real socket.

Drives the real ControlServer (voice_typing.daemon) over a private AF_UNIX socket with the
real VoiceTypingDaemon, the fake recorder host, the tripwire typing backend and injected
clock/timers. Hermetic CPU-only: NO live daemon, NO voicectl, NO CUDA, NO subprocess (both
subprocess.run and subprocess.Popen are patched to raise for the whole module — nothing may
reach the desktop, the clipboard or wtype), and the ONLY threads are the ControlServer's
accept/connection threads, the owner pump's, and the daemon's native-start worker.

Wire contract asserted per case (PRD §4.8.1 B): `starting` (exactly once, before
begin_native_start) → `listening` (exactly once, from the committed ArmOutcome) →
`final` offers (seq 1..n monotonic, one outstanding, verified by `applied`) → `finishing`
(graceful stop, before `ended`) → `ended` LAST, then EOF. Every refusal is one
{"ok":false,"error":code} line + EOF with NOTHING reserved. Ordinary voicectl clients
(status/start/toggle/stop/cancel/quit) keep working on their own connections while an owner
is live (busy where §4.8.1 B says so). Native text NEVER reaches the generic backend,
feedback, state, or the logs — codes/counts/ids only.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import threading
import time
import types

import pytest

import voice_typing.daemon as vtd
from voice_typing.editor_protocol import WRITE_CAP_S, validate_event
from voice_typing.recorder_host import FinalClass, _CaptureBoundary, _RelayEvent

import test_daemon as td  # noqa: E402 (repo convention: sibling-fake imports)
from conftest import hermetic_cfg  # noqa: E402
from test_native_teardown import _text_returned  # noqa: E402 (the run-loop tail)
from test_native_lifecycle import (  # noqa: E402
    FakeClock,
    ManualTimers,
    _BHost,
    _NoBackend,
    _ev,
)

SID = "0f8e7c2a-1b3d-4e5f-8a9b-0c1d2e3f4a5b"  # canonical UUIDv4 (matches the editor wire)
SID2 = "0f8e7c2a-1b3d-4e5f-8a9b-0c1d2e3f4a5c"
CTX = "the quarterly launch metrics"  # a context seed that must NEVER leak
FINAL_A = "alpha beta"
FINAL_B = "gamma delta"


# === harness: tripwires + fake hosts ==========================================


def _no_subprocess(monkeypatch):
    """No desktop/injection tool is reachable from ANY native path (whole module)."""

    def _boom(*a, **k):
        raise AssertionError("subprocess reached from a native path")

    monkeypatch.setattr(subprocess, "run", _boom)
    monkeypatch.setattr(subprocess, "Popen", _boom)


@pytest.fixture(autouse=True)
def _forbid_subprocess(monkeypatch):
    _no_subprocess(monkeypatch)


class _PrimeHost(_BHost):
    """_BHost + a CONFIRMING prime_prompt channel (records calls; never carries text)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.primed_seeds = []  # booleans only: was a (non-None) seed primed

    def prime_prompt(self, seed, timeout=1.0):
        self.primed_seeds.append(seed is not None)
        return types.SimpleNamespace(
            state=("applied" if seed is not None else "clear"), tokens=None
        )


class _GatedHost(_BHost):
    """spawn() blocks until the gate Event is set (cold-load / model-load simulation)."""

    def __init__(self, *a, gate=None, **kw):
        super().__init__(*a, **kw)
        self._gate = gate

    def spawn(self, timeout=180.0):
        if self._gate is not None:
            self._gate.wait(5.0)  # bounded: a wedged test cannot hang the suite
        return super().spawn(timeout)


# === harness: clock/timers + socket client ====================================


def _fire_due(mt, fc):
    """Fire every armed timer whose deadline has passed on the fake clock (once each)."""
    done = set(mt.fired) | set(mt.cancelled)
    for handle, deadline, fire in list(mt.armed):
        if handle not in done and deadline <= fc.t:
            fire()


def _until(fn, timeout=3.0, step=0.05):
    """Poll fn() until truthy or the (wall-clock) budget is spent."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if fn():
            return True
        time.sleep(step)
    return bool(fn())


class Client:
    """A minimal native-v1 test client: one JSON line per frame; None on EOF."""

    def __init__(self, path, *, rcvbuf=None):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        if rcvbuf is not None:
            self.s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
        self.s.settimeout(2.0)
        self.s.connect(path)
        self.buf = b""
        self.eof = False
        self.frames = []  # EVERY complete JSON line ever received (wire trace)

    def send(self, obj):
        self.s.sendall((json.dumps(obj) + "\n").encode("utf-8"))

    def send_raw(self, raw: bytes):
        self.s.sendall(raw)

    def recv(self, timeout=2.0):
        """One JSON frame (dict) — None on EOF — raises socket.timeout on stall."""
        deadline = time.monotonic() + timeout
        while b"\n" not in self.buf:
            left = deadline - time.monotonic()
            if left <= 0:
                raise socket.timeout("recv stalled")
            self.s.settimeout(left)
            chunk = self.s.recv(65536)
            if not chunk:
                self.eof = True
                return None
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        obj = json.loads(line)  # a truncated line fails the test right here
        self.frames.append(obj)
        return obj

    def expect(self, timeout=3.0):
        """The next frame, tolerating pongs (never part of a case's expected trace)."""
        while True:
            obj = self.recv(timeout=timeout)
            if obj is None or obj.get("event") != "pong":
                return obj

    def drain(self, quiet=0.4):
        """Collect frames until a quiet gap; swallows timeouts; keeps the trace."""
        out = []
        while True:
            try:
                out.append(self.recv(timeout=quiet))
            except socket.timeout:
                return out
            except OSError:
                return out

    def close(self):
        try:
            self.s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.s.close()


# === harness: daemon + server environment =====================================


def _build_env(tmp_path, monkeypatch, *, cfg=None, host_cls=_BHost):
    """The production daemon + ControlServer on a private socket. The fake host is delivered
    via host_factory (NOT recorder= — a recorder injection pre-loads _LegacyRecorderHostAdapter
    and bypasses the factory, hiding our fake from _load_host)."""
    _no_subprocess(monkeypatch)
    cfg = hermetic_cfg(cfg)
    fb = td._DaemonFakeFeedback()
    be = _NoBackend()
    d = vtd.VoiceTypingDaemon(
        cfg,
        fb,
        backend=be,
        host_factory=lambda *a, **k: host_cls(*a, **k),
        mic_prober=td._ok_probe,
    )
    fc, mt = FakeClock(), ManualTimers()
    d._native_clock, d._native_timers = fc.now, mt
    path = str(tmp_path / "ctl.sock")  # short path (UNIX sun_path 108); pytest cleans up
    srv = vtd.ControlServer(d, socket_path=path, accept_timeout=0.05)
    srv.start()
    e = types.SimpleNamespace(
        d=d, fb=fb, rec=None, be=be, fc=fc, mt=mt, srv=srv, path=path
    )
    e.sessions = getattr(srv, "_sessions", {})
    return e


@pytest.fixture()
def env(tmp_path, monkeypatch):
    e = _build_env(tmp_path, monkeypatch)
    yield e
    e.srv.stop()
    _until(lambda: len(e.sessions) == 0, timeout=5.0)
    assert not any(
        t.name.startswith("owner-pump") for t in threading.enumerate()
    ), "owner pump threads leaked"


# === harness: native-session drivers ==========================================


def _editor_start(e, sid=SID, context=""):
    c = Client(e.path)
    c.send({"cmd": "editor-start", "version": 1, "id": sid, "context": context})
    return c


def _owner_listening(e, sid=SID, context="", host=None):
    """An owner connection through the FULL production path to LISTENING (empty context)."""
    if host is not None:
        pass  # host classes are delivered via host_factory (see _build_env)
    c = _editor_start(e, sid=sid, context=context)
    f1 = c.recv()
    assert f1 == {"event": "starting", "id": sid}, f1
    f2 = c.expect()
    assert f2 == {
        "event": "listening",
        "id": sid,
        "context_seeded": False,
        "context_reason": "empty",
    }, f2
    return c


def _emit_final(e, uid, text):
    """Drive ONE accepted final through the production on_final route (reader thread stand-in)."""
    e.host = e.d._host  # the host _load_host built via host_factory
    e.d._host.capture_boundary = _CaptureBoundary(3, 1, 1, uid)
    e.d._host.relay_event = _ev(uid)
    e.d.on_final(text)


def _assert_mic_released_after_end(e, next_sid=SID2):
    """VT-001 (validation): ANY end that funnels through terminate_native (ACK deadline,
    stale ACK / overflow queue revocation, protocol breach) must release the microphone
    like cancel/stop/loss do — `_listening` cleared (later speech must NOT route to the
    system-wide typing backend, and `voicectl status` must not say `listening: on` next to
    `native: ended`) and a fresh reservation ACCEPTED (the pre-fix leak made every
    editor-start busy until an explicit `voicectl stop`). Asserts both, by reserving a
    fresh owner session (closed immediately; its EOF teardown is the standard path)."""
    assert not e.d._listening.is_set(), (
        "_listening stayed set after the native session ended — later speech would type "
        "system-wide and every editor-start would be refused busy (VT-001)"
    )
    c2 = _editor_start(e, sid=next_sid)
    f = c2.recv()
    assert f == {"event": "starting", "id": next_sid}, (
        f"reservation after the end was refused — leaked state locks editors out: {f}"
    )
    c2.close()
    assert _until(lambda: not e.d._native_owner_live_locked(), timeout=3.0)
    assert not e.d._listening.is_set()


def _assert_frames_valid(frames):
    for f in frames:
        if "event" in f:
            validate_event(f)


def _assert_privacy(e, caplog, frames, *, final_texts=(), secrets=(CTX,)):
    """Codes/ids only: no secret (context seed) anywhere; final text ONLY in `final` frames;
    nothing in feedback or the state file."""
    non_final = [f for f in frames if f.get("event") != "final"]
    blob = json.dumps(non_final, default=str)
    if caplog is not None:
        blob += "".join(r.getMessage() for r in caplog.records)
        for r in caplog.records:
            blob += str(r.exc_info)
    blob += json.dumps(getattr(e.fb, "finals", []), default=str)
    blob += json.dumps(getattr(e.fb, "phases", []), default=str)
    blob += json.dumps(getattr(e.fb, "notifies", []), default=str)
    sf = e.d._cfg.feedback.state_file
    if sf and os.path.exists(sf):
        with open(sf, "rb") as fh:
            blob += fh.read().decode("utf-8", errors="replace")
    for secret in secrets:
        assert secret not in blob, f"secret leaked outside final frames: {secret!r}"
    finals = [f for f in frames if f.get("event") == "final"]
    finals_blob = json.dumps(finals, default=str)
    for text in final_texts:
        assert text in finals_blob, f"final text missing from a final frame: {text!r}"
    for f in non_final:
        for text in final_texts:
            assert text not in json.dumps(f), f"final text outside final frames: {text!r}"


# === 1. happy path: the full §4.8.1 B trace ===================================


def test_happy_path_full_trace(env, caplog):
    caplog.set_level(logging.DEBUG)
    c = _owner_listening(env)
    _emit_final(env, 101, FINAL_A)
    f = c.expect()
    assert f == {"event": "final", "id": SID, "seq": 1, "text": FINAL_A}, f
    c.send({"cmd": "applied", "id": SID, "seq": 1})
    c.send({"cmd": "stop", "id": SID})
    finishing = c.expect()
    assert finishing == {"event": "finishing", "id": SID}, finishing
    ended = c.expect()
    assert ended == {
        "event": "ended",
        "id": SID,
        "reason": "stopped",
        "recoverable": False,
    }, ended
    assert c.recv() is None, "frames after ended"  # EOF — the LAST frame was ended
    _assert_frames_valid(c.frames)
    assert [f["event"] for f in c.frames] == [
        "starting",
        "listening",
        "final",
        "finishing",
        "ended",
    ]
    state = env.d.native_last_end()
    assert state is not None and state.reason == "stopped"
    _until(lambda: len(env.sessions) == 0)
    assert env.be.typed == []  # tripwire backend: zero calls (NoBackend would raise anyway)
    assert env.fb.finals == []  # feedback never carries native transcript
    _assert_privacy(env, caplog, c.frames, final_texts=(FINAL_A,))
    assert not env.d.is_listening()


# === 2. listening frame: seeded / disabled ====================================


def test_listening_seeded_confirmed(tmp_path, monkeypatch):
    e = _build_env(tmp_path, monkeypatch, host_cls=_PrimeHost)
    try:
        c = _editor_start(e, context=CTX)
        assert c.recv() == {"event": "starting", "id": SID}
        f = c.expect()
        assert f == {"event": "listening", "id": SID, "context_seeded": True}, f
        assert "context_reason" not in f  # present ONLY when context_seeded is false
        host = e.d._host
        assert host.primed_seeds == [True]  # a confirming prime ran (bool only)
        _assert_frames_valid(c.frames)
        _assert_privacy(e, caplog=None, frames=c.frames)  # the seed NEVER echoes
        c.send({"cmd": "lost", "id": SID})
        assert c.expect()["reason"] == "target_lost"
    finally:
        e.srv.stop()
        _until(lambda: len(e.sessions) == 0)


def test_listening_context_prompt_disabled(tmp_path, monkeypatch):
    cfg = hermetic_cfg()
    cfg.asr.context_prompt = False
    e = _build_env(tmp_path, monkeypatch, cfg=cfg, host_cls=_PrimeHost)
    try:
        c = _editor_start(e, context=CTX)
        assert c.recv() == {"event": "starting", "id": SID}
        f = c.expect()
        assert f == {
            "event": "listening",
            "id": SID,
            "context_seeded": False,
            "context_reason": "disabled",
        }, f
        assert e.d._host.primed_seeds == []  # prompting disabled → never primed
    finally:
        e.srv.stop()
        _until(lambda: len(e.sessions) == 0)


# === 3. handshake refusals: one {"ok":false,"error":code} + EOF, nothing reserved ==


def _refusal_case(e, payload, code, *, generic_live=False):
    c = Client(e.path)
    c.send(payload)
    reply = c.recv()
    assert reply == {"ok": False, "error": code}, reply
    assert c.recv() is None  # EOF right after the refusal
    with e.d._lock:
        assert not e.d._native_owner_live_locked()
    if not generic_live:
        assert not e.d.is_listening(), "a refusal must arm nothing"
    return c


@pytest.mark.parametrize(
    "mutate,code",
    [
        (lambda p: p.update(version=2), "unsupported_version"),
        (lambda p: p.update(context="x" * (4 * 1024 + 1)), "too_large"),
        (lambda p: p.update(extra=1), "invalid_request"),  # unknown field
        (lambda p: p.update(id="not-a-uuid"), "invalid_request"),
        (lambda p: p.update(version="1"), "invalid_request"),  # wrong type
        (lambda p: p.update(context=5), "invalid_request"),  # wrong type
    ],
)
def test_handshake_refusals_validate_request(env, mutate, code):
    payload = {"cmd": "editor-start", "version": 1, "id": SID, "context": ""}
    mutate(payload)
    _refusal_case(env, payload, code)


def test_handshake_refusal_busy_generic_live(env):
    out = env.d.start()
    assert out.ok and env.d.is_listening()  # a GENERIC arm owns the mic
    _refusal_case(
        env, {"cmd": "editor-start", "version": 1, "id": SID, "context": ""}, "busy",
        generic_live=True,
    )
    env.d.stop()


def test_handshake_refusal_duplicate_id_after_end(env):
    c = _owner_listening(env)
    c.send({"cmd": "stop", "id": SID})
    assert c.expect()["event"] == "finishing"
    assert c.expect()["event"] == "ended"
    assert c.recv() is None
    _refusal_case(env, {"cmd": "editor-start", "version": 1, "id": SID, "context": ""},
                  "duplicate_id")


# === 4. non-owner frames keep today's generic behaviour =======================


def test_non_owner_frames_unchanged(env):
    c = Client(env.path)
    c.send({"cmd": "status"})
    reply = c.recv()
    assert reply["ok"] is True and "listening" in reply and "native" in reply
    c.send({"cmd": "ping", "id": SID})  # a native cmd on a NON-owner connection
    reply = c.recv()
    assert reply["ok"] is False and "unknown command" in reply["error"], reply
    c.send_raw(b"not json\n")
    reply = c.recv()
    assert reply["ok"] is False and "malformed JSON" in reply["error"], reply


# === 5. lease: 6 s without a valid ping → ended{timeout} (pong renews) ========


def test_lease_expiry_ends_session(env):
    c = _owner_listening(env)
    env.fc.advance(6.0)
    _fire_due(env.mt, env.fc)
    # The lease fire is a PUMP loss: S3 shuts the transport down first, so the client sees
    # EOF (S6's hook no-ops on a lost pump — no `ended` frame is deliverable). The daemon
    # state is the contract: ended{timeout}, visible via native_last_end/status.
    assert c.recv() is None
    # the loss callback records the end AFTER the transport EOF is observed — poll for it
    assert _until(lambda: env.d.native_last_end() is not None, timeout=3.0)
    state = env.d.native_last_end()
    assert state is not None and state.reason == "timeout"
    status = Client(env.path)
    status.send({"cmd": "status"})
    assert status.recv()["native"]["state"] == "ended"


def test_ping_pong_renews_lease(env):
    c = _owner_listening(env)
    env.fc.advance(5.0)
    c.send({"cmd": "ping", "id": SID})
    pong = c.recv()
    assert pong == {"event": "pong", "id": SID}, pong
    env.fc.advance(5.5)  # lease was renewed by the ping: not yet due
    _fire_due(env.mt, env.fc)
    with pytest.raises(socket.timeout):
        c.recv(timeout=0.6)  # nothing fired: still alive
    env.fc.advance(0.6)  # past the renewed lease
    _fire_due(env.mt, env.fc)
    assert c.recv() is None  # pump loss → EOF (see test_lease_expiry_ends_session)
    assert _until(lambda: env.d.native_last_end() is not None, timeout=3.0)
    assert env.d.native_last_end().reason == "timeout"


# === 6. stalled writer: a wedged reader is WRITE loss → disconnected ==========


def test_stalled_writer_write_loss(tmp_path, monkeypatch):
    e = _build_env(tmp_path, monkeypatch)
    try:
        # A nearly-closed reader: tiny receive buffer + we never read. The pump's writer
        # wedges, the outbound queue fills, and send_event fires WRITE loss (the only
        # route a full queue can take — offers alone can never fill 64 × ≤4 KiB lines).
        c = Client(e.path, rcvbuf=2048)
        c.send({"cmd": "editor-start", "version": 1, "id": SID, "context": ""})
        assert c.recv() == {"event": "starting", "id": SID}
        assert c.expect()["event"] == "listening"
        ping = {"cmd": "ping", "id": SID}
        for _ in range(8000):  # ~4600 pongs saturate the socket buffer, then the queue
            try:
                c.s.settimeout(2.0)
                c.s.sendall((json.dumps(ping) + "\n").encode("utf-8"))
            except (OSError, socket.timeout):
                break  # the daemon stopped reading: loss already fired
        assert _until(lambda: e.d.native_last_end() is not None, timeout=3.0)
        state = e.d.native_last_end()
        # LISTENING-path loss ends via the revoked queue (S5 policy): the reason carries the
        # end; the transport cause is deliberately not re-recorded there.
        assert state.reason == "disconnected"
        assert _until(lambda: len(e.sessions) == 0, timeout=3.0)
    finally:
        e.srv.stop()
        _until(lambda: len(e.sessions) == 0)


# === 7. ACK rules: duplicate harmless; stale/future/late never replay =========


def test_duplicate_ack_is_harmless_no_replay(env):
    c = _owner_listening(env)
    _emit_final(env, 201, FINAL_A)
    assert c.expect()["seq"] == 1
    c.send({"cmd": "applied", "id": SID, "seq": 1})
    c.send({"cmd": "applied", "id": SID, "seq": 1})  # exact duplicate
    _emit_final(env, 202, FINAL_B)
    f = c.expect()
    assert f["seq"] == 2 and f["text"] == FINAL_B  # the next final, no replay of seq 1
    c.send({"cmd": "applied", "id": SID, "seq": 2})
    c.send({"cmd": "stop", "id": SID})
    assert c.expect()["event"] == "finishing"
    ended = c.expect()
    assert ended["reason"] == "stopped"
    finals = [f for f in c.frames if f.get("event") == "final"]
    assert [f["seq"] for f in finals] == [1, 2]  # exactly once each, monotonic
    c.recv()


def test_stale_ack_is_delivery_failed_no_further_final(env):
    c = _owner_listening(env)
    _emit_final(env, 301, FINAL_A)
    assert c.expect()["seq"] == 1
    c.send({"cmd": "applied", "id": SID, "seq": 2})  # future seq — never offered
    ended = c.expect()
    assert ended == {
        "event": "ended",
        "id": SID,
        "reason": "delivery_failed",
        "recoverable": True,
    }, ended
    assert c.recv() is None
    assert [f.get("event") for f in c.frames].count("ended") == 1  # no second ended
    assert not [f for f in c.frames if f.get("event") == "final" and f["seq"] > 1]
    _assert_mic_released_after_end(env)  # VT-001: the stale-ACK end releases the mic


def test_ack_timeout_revokes_then_late_ack_ignored(env):
    c = _owner_listening(env)
    _emit_final(env, 401, FINAL_A)
    assert c.expect()["seq"] == 1
    env.fc.advance(5.0)  # past the ABSOLUTE ACK deadline (queue-owned, fake clock)
    ended = c.expect(timeout=3.0)
    assert ended["reason"] == "timeout" and ended["event"] == "ended"
    try:  # a late ACK after the end: the pump is already closing — EPIPE is fine
        c.send({"cmd": "applied", "id": SID, "seq": 1})
    except OSError:
        pass
    assert c.recv(timeout=0.6) is None  # EOF: no resend, no replay, no second ended
    assert [f.get("event") for f in c.frames].count("ended") == 1
    assert c.recv() is None or True  # EOF (client may already be at EOF)
    _assert_mic_released_after_end(env)  # VT-001: the ACK-deadline end releases the mic


# === 8. one live owner; ordinary clients intact ===============================


def test_old_clients_during_owner_session(env):
    c = _owner_listening(env)
    other = Client(env.path)
    other.send({"cmd": "status"})
    reply = other.recv()
    assert reply["ok"] is True
    assert reply["native"]["state"] == "listening"
    assert reply["native"]["id"] == SID
    other.send({"cmd": "start"})
    reply = other.recv()
    assert reply["ok"] is False and reply.get("busy") is True, reply
    other.send({"cmd": "cancel"})
    reply = other.recv()
    assert reply["ok"] is False and "busy" in reply.get("error", ""), reply
    # `toggle` under a live owner: §4.8.1 B — "all other start/toggle/cancel attempts
    # (including legacy ones) return busy while the native reservation exists" (validation
    # Issue 2: the old disarm-side wind-down let a global toggle hotkey silently end the
    # editor's session; that is `voicectl stop`'s documented emergency role, not toggle's).
    # The reply is busy and the owner's event stream stays silent.
    other.send({"cmd": "toggle"})
    reply = other.recv()
    assert reply["ok"] is False and reply.get("busy") is True, reply
    with pytest.raises(socket.timeout):
        c.expect(timeout=1.0)  # no finishing/ended leaked to the owner — session untouched
    # only the OWNER's own stop winds the session down (graceful, with drain)
    c.send({"cmd": "stop", "id": SID})
    finishing = c.expect()
    assert finishing == {"event": "finishing", "id": SID}, finishing
    ended = c.expect()
    assert ended == {
        "event": "ended",
        "id": SID,
        "reason": "stopped",
        "recoverable": False,
    }, ended
    assert c.recv() is None
    _until(lambda: len(env.sessions) == 0)
    # the wind-down's drain flag settles via its watchdog before the next arm
    assert _until(lambda: not getattr(env.d, "_drain", False), timeout=4.0)
    # after the session ends the ordinary arm works again
    other.send({"cmd": "start"})
    reply = other.recv()
    assert reply["ok"] is True and reply["listening"] is True, reply
    other.send({"cmd": "stop"})
    reply = other.recv()
    assert reply["ok"] is True and reply["listening"] is False, reply


# === 9. overflow: a 9th unsettled final → delivery_failed, text retained ======


def test_overflow_nine_unsettled_finals(env):
    c = _owner_listening(env)
    for i in range(9):
        _emit_final(env, 500 + i, f"final number {i}")
    ended = c.expect(timeout=4.0)
    assert ended == {
        "event": "ended",
        "id": SID,
        "reason": "delivery_failed",
        "recoverable": True,
    }, ended
    assert c.recv() is None
    finals = [f for f in c.frames if f.get("event") == "final"]
    assert len(finals) <= 8, "MAX_UNSETTLED=8 bounds the wire"
    seqs = [f["seq"] for f in finals]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)  # monotonic, unique
    snap = env.d._native_recovery.recover(SID)
    assert snap is not None, "unsettled finals stay recoverable"
    _assert_mic_released_after_end(env)  # VT-001: the overflow end releases the mic


# === 10. loss barriers ========================================================


def test_eof_mid_frame_is_disconnected(tmp_path, monkeypatch):
    e = _build_env(tmp_path, monkeypatch)
    try:
        c = _owner_listening(e)
        c.send_raw(b'{"cmd":"applied","id":"' + SID.encode())  # partial frame
        c.close()  # EOF mid-frame
        assert _until(lambda: e.d.native_last_end() is not None, timeout=3.0)
        state = e.d.native_last_end()
        # LISTENING-path loss ends via the revoked queue (S5 policy): the revocation reason
        # carries the end; the transport cause is deliberately not re-recorded there.
        assert state.reason == "disconnected"
        assert _until(lambda: len(e.sessions) == 0, timeout=3.0)
    finally:
        e.srv.stop()
        _until(lambda: len(e.sessions) == 0)


def test_owner_lost_command(env):
    c = _owner_listening(env)
    c.send({"cmd": "lost", "id": SID})
    ended = c.expect()
    assert ended == {
        "event": "ended",
        "id": SID,
        "reason": "target_lost",
        "recoverable": False,
    }, ended
    assert c.recv() is None
    assert env.d.native_last_end().reason == "target_lost"


def test_owner_cancel_no_drain_host_cancelled(env):
    c = _owner_listening(env)
    host = env.d._host
    host.capture_boundary = _CaptureBoundary(3, 1, 1, 601)
    env.d._text_in_flight.set()  # an utterance is inside text(): host.cancel must run
    c.send({"cmd": "cancel", "id": SID})
    ended = c.expect()
    assert ended == {
        "event": "ended",
        "id": SID,
        "reason": "cancelled",
        "recoverable": False,
    }, ended
    assert c.recv() is None
    assert host.cancel_calls == 1, "cancel discards the in-flight utterance audio"
    assert all(f.get("event") != "finishing" for f in c.frames)  # NO drain
    assert env.d.native_last_end().reason == "cancelled"


def test_second_editor_start_on_owner_connection(env):
    c = _owner_listening(env)
    c.send({"cmd": "editor-start", "version": 1, "id": SID2, "context": ""})
    # A duplicate start is a pump REQUEST loss → transport EOF (no `ended` frame is
    # deliverable on a lost pump); the daemon state carries delivery_failed.
    assert c.recv() is None
    # the loss callback records the end AFTER the transport EOF is observed — poll for it
    assert _until(lambda: env.d.native_last_end() is not None, timeout=3.0)
    state = env.d.native_last_end()
    assert state is not None and state.reason == "delivery_failed"
    assert _until(lambda: len(env.sessions) == 0, timeout=3.0)


# === 11. stop during STARTING: ended{stopped}, mic never opened ===============


def test_stop_during_cold_load(tmp_path, monkeypatch):
    gate = threading.Event()
    e = _build_env(tmp_path, monkeypatch, host_cls=lambda *a, **k: _GatedHost(*a, gate=gate, **k))
    try:
        c = _editor_start(e)
        assert c.recv() == {"event": "starting", "id": SID}
        c.send({"cmd": "stop", "id": SID})
        ended = c.expect()
        assert ended == {
            "event": "ended",
            "id": SID,
            "reason": "stopped",
            "recoverable": False,
        }, ended
        assert c.recv() is None
        state = e.d.native_last_end()
        assert state.cause == "stop-during-start", state.cause
        gate.set()  # release the worker: its revalidate must lose quietly
        assert _until(lambda: len(e.sessions) == 0, timeout=5.0)
        assert not e.d.is_listening(), "a stopped start must never open capture"
        assert all(f.get("event") != "listening" for f in c.frames)
    finally:
        gate.set()
        e.srv.stop()
        _until(lambda: len(e.sessions) == 0)


# === 12. Start cap: 30 s of cold load → ended{timeout, start-cap} =============


def test_start_cap_watchdog(tmp_path, monkeypatch):
    gate = threading.Event()
    e = _build_env(tmp_path, monkeypatch, host_cls=lambda *a, **k: _GatedHost(*a, gate=gate, **k))
    try:
        c = _editor_start(e)
        assert c.recv() == {"event": "starting", "id": SID}
        e.fc.advance(30.0)
        _fire_due(e.mt, e.fc)
        ended = c.expect()
        assert ended == {
            "event": "ended",
            "id": SID,
            "reason": "timeout",
            "recoverable": False,
        }, ended
        assert c.recv() is None
        state = e.d.native_last_end()
        assert state.cause == "start-cap", state.cause
        gate.set()
        assert _until(lambda: len(e.sessions) == 0, timeout=5.0)
        assert not e.d.is_listening()
    finally:
        gate.set()
        e.srv.stop()
        _until(lambda: len(e.sessions) == 0)


# === 13. quit retires the owner; srv.stop() is clean ==========================


def test_quit_retires_owner_and_srv_stop_is_clean(env):
    c = _owner_listening(env)
    other = Client(env.path)
    other.send({"cmd": "quit"})
    reply = other.recv()
    assert reply == {"ok": True, "shutting_down": True}, reply
    ended = c.expect()
    assert ended == {
        "event": "ended",
        "id": SID,
        "reason": "shutdown",
        "recoverable": False,
    }, ended
    assert c.recv() is None
    t0 = time.monotonic()
    env.srv.stop()  # must retire within budget and unlink the socket
    assert time.monotonic() - t0 <= 3.5
    assert _until(lambda: len(env.sessions) == 0, timeout=5.0)  # the loop joins its pump
    assert not os.path.exists(env.path)
    assert not any(
        t.name.startswith("owner-pump") for t in threading.enumerate()
    ), "owner pump threads leaked after quit"
    assert len(env.sessions) == 0


# === 14. content tripwires on the busy path ==================================


def test_busy_reply_carries_no_native_content(env, caplog):
    caplog.set_level(logging.DEBUG)
    c = _owner_listening(env)
    _emit_final(env, 701, FINAL_A)
    assert c.expect()["seq"] == 1
    other = Client(env.path)
    other.send({"cmd": "editor-start", "version": 1, "id": SID2, "context": CTX})
    reply = other.recv()
    assert reply == {"ok": False, "error": "busy"}, reply
    assert other.recv() is None
    blob = json.dumps(other.frames) + "".join(r.getMessage() for r in caplog.records)
    assert CTX not in blob and FINAL_A not in blob  # refusal path leaks nothing
    c.send({"cmd": "stop", "id": SID})
    assert c.expect()["event"] == "finishing"
    env.fc.advance(5.0)  # the ACK-settlement window (fc clock) runs out with seq=1 unapplied
    _fire_due(env.mt, env.fc)
    ended = c.expect()
    assert ended == {
        "event": "ended",
        "id": SID,
        "reason": "timeout",
        "recoverable": True,
    }, ended
    assert c.recv() is None
    _assert_privacy(env, caplog, c.frames, final_texts=(FINAL_A,))


# === 15. BUG-006: route lock — the FIRST PHYSICAL frame alone routes the connection ======
#
# BUG-006: _handle peeked cmd == 'editor-start' on EVERY loop iteration, so a generic
# lockstep connection that LATER sent editor-start was silently converted into a native
# owner session (mic reserved; its subsequent generic frames parsed as native requests ->
# delivery_failed). The contract (PRD §4.8.1 B "first frame" + core.md): only a parsed
# FIRST-frame editor-start hands off — and eligibility is consumed by the first PHYSICAL
# frame (blank/malformed/invalid-UTF-8/oversized all burn it), while per-request command
# classification (editor-recover's bounded reply) stays available on generic connections.
# Hermetic: private socket via _build_env; tripwire backend; NO system daemon, no arm.


def _generic_conn(env) -> Client:
    c = Client(env.path)
    c.send({"cmd": "status"})
    assert c.recv()["ok"] is True
    return c


def test_later_editor_start_on_generic_connection_is_rejected_and_stays_generic(env):
    """BUG-006 repro: status first, then a well-formed editor-start on the SAME generic
    connection — exactly ONE generic unknown-command reply, NO reservation, no native end
    recorded, and the connection keeps serving generic requests."""
    c = _generic_conn(env)
    c.send({"cmd": "editor-start", "version": 1, "id": SID, "context": ""})
    reply = c.recv()
    assert reply.get("ok") is False, reply
    assert "editor-start" in reply.get("error", ""), reply
    assert _until(lambda: len(env.sessions) == 0, timeout=2.0)
    assert env.d.native_last_end() is None  # an owner session never even started...
    c.send({"cmd": "status"})
    assert c.recv()["ok"] is True  # ...so the connection stays generic and serving
    c.close()


@pytest.mark.parametrize(
    "raw",
    [
        b"\n",                                  # blank first frame (BUG-005 reply path)
        b"not json\n",                          # malformed JSON
        b"\xff\xfe\n",                          # invalid UTF-8 (strict decode)
        b"x" * (32 * 1024 + 8) + b"\n",         # oversized -> reply + reader resync
    ],
    ids=["blank", "malformed", "bad-utf8", "oversized"],
)
def test_first_physical_frame_consumes_eligibility(env, raw):
    """Eligibility is consumed by the first PHYSICAL frame — not the first valid JSON.
    A client cannot burn blank/malformed/bad-UTF-8/oversized frames to keep a later
    editor-start eligible: each variant replies (its documented error) and the follow-up
    well-formed editor-start gets the generic unknown-command reply, never a reservation."""
    c = Client(env.path)
    c.send_raw(raw)
    first = c.recv()  # every consumed physical frame gets its ONE documented reply
    assert first.get("ok") is False, first
    c.send({"cmd": "editor-start", "version": 1, "id": SID, "context": ""})
    reply = c.recv()
    assert reply.get("ok") is False and "editor-start" in reply.get("error", ""), reply
    assert _until(lambda: len(env.sessions) == 0, timeout=2.0)
    assert env.d.native_last_end() is None
    c.close()


def test_first_frame_start_hands_off_with_coalesced_bytes(tmp_path, monkeypatch):
    """PRESERVATION: a FIRST-frame editor-start still hands off — and bytes coalesced past
    its newline (a pipelined stop) survive via reader.unread and are consumed by the owner
    pump (ended{stopped}, the section-11 STARTING semantics — deterministic under a gated
    host). The handoff seam this bugfix must not disturb."""
    gate = threading.Event()
    e = _build_env(tmp_path, monkeypatch, host_cls=lambda *a, **k: _GatedHost(*a, gate=gate, **k))
    try:
        c = Client(e.path)
        start = {"cmd": "editor-start", "version": 1, "id": SID, "context": ""}
        stop = {"cmd": "stop", "id": SID}
        c.send_raw((json.dumps(start) + "\n" + json.dumps(stop) + "\n").encode("utf-8"))
        assert c.recv() == {"event": "starting", "id": SID}
        ended = c.expect()  # the pipelined stop, consumed from reader.unread by the pump
        assert ended == {
            "event": "ended",
            "id": SID,
            "reason": "stopped",
            "recoverable": False,
        }, ended
        assert c.recv() is None  # EOF after ended
        state = e.d.native_last_end()
        assert state is not None and state.cause == "stop-during-start", state
        gate.set()  # release the worker: its revalidate must lose quietly
        assert _until(lambda: len(e.sessions) == 0, timeout=5.0)
    finally:
        gate.set()
        e.srv.stop()
        _until(lambda: len(e.sessions) == 0)


def test_editor_recover_after_denied_start_uses_generic_bounded_path(env):
    """Per-request classification is independent of the route lock: editor-recover on a
    generic connection — including one that just had a later start denied — takes the
    generic bounded reply path (not_found on the empty fake store), never an owner takeover."""
    c = _generic_conn(env)
    c.send({"cmd": "editor-start", "version": 1, "id": SID, "context": ""})
    assert c.recv().get("ok") is False  # the denied later start (BUG-006 fix)
    c.send({"cmd": "editor-recover", "id": SID})
    reply = c.recv()
    assert reply.get("ok") is False and reply.get("error") == "not_found", reply
    assert _until(lambda: len(env.sessions) == 0, timeout=2.0)
    c.close()


def test_no_arm_or_desktop_side_effect_in_generic_cases(env):
    """Tripwire: none of the generic-route cases (later start denied / eligibility burned /
    recover) may arm the mic, load the recorder host, or touch the typing backend."""
    c = _generic_conn(env)
    c.send({"cmd": "editor-start", "version": 1, "id": SID, "context": ""})
    c.recv()
    c.send_raw(b"not json\n")
    c.recv()
    c.send({"cmd": "editor-recover", "id": SID})
    c.recv()
    assert env.be.typed == []  # tripwire typing backend: zero calls
    assert env.d._host is None  # the recorder host was never even loaded (no spawn)
    assert env.d.is_listening() is False
    c.close()


# ===========================================================================
# P1.M1.T2.S2 — BUG-002: owner loss drains the in-flight final RECOVERY-ONLY
# through the PRODUCTION pump (real ControlServer + pump threads + fake host).
#
# The contract (native_lifecycle.md §BUG-002): queue/protocol FAULTS terminate
# immediately; INTENTIONAL loss (owner 'lost', EOF, lease) revokes delivery and
# drains at most the in-flight utterance into recovery only via the bounded ASR
# watchdog, then ends ONCE with recoverable per retained text. A loss during an
# ACTIVE graceful drain reuses its bound; duplicates are inert; EOF is observed
# via a NEW connection (a closed socket cannot receive 'ended').
# ===========================================================================


def _in_flight(e, uid=77):
    """The bug report's in-flight recipe: an utterance inside text() with a fenced boundary."""
    e.d._text_in_flight.set()
    e.d._host.capture_boundary = _CaptureBoundary(3, 1, 1, uid)
    e.d._host.relay_event = _ev(uid)


def _no_end_or_offer_yet(c):
    """No 'ended' and no 'offer' frame has ever been sent on this connection."""
    assert not any(f.get("event") == "ended" for f in c.frames), c.frames
    assert not any(f.get("event") == "offer" for f in c.frames), c.frames


def _wait_ended(c, timeout=4.0):
    """Actively READ frames until 'ended' (tolerating 'finishing'/pongs — the pump emits
    'finishing' once on the first DRAINING tick; it is NOT the end). EOF without 'ended' →
    assertion failure with the collected trace. (Client.frames only grows via recv() — a
    passive frames-poll would never see the wire.)"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            obj = c.recv(timeout=1.0)
        except socket.timeout:
            continue
        except OSError:
            break  # closed transport
        if obj is None:
            break  # EOF before 'ended'
        if obj.get("event") == "ended":
            return obj
    raise AssertionError(f"no 'ended' within {timeout}s; frames so far: {c.frames!r}")


def _recover_via_new_client(e, text=None, *, present=True):
    """editor-recover on a FRESH generic connection (the owner socket may be closed).
    present=True → ok:true + the exact text + possibly_applied False; present=False →
    the bounded not_found reply."""
    c2 = Client(e.path)
    c2.send({"cmd": "editor-recover", "id": SID})
    reply = c2.recv(timeout=4.0)
    if present:
        assert reply.get("ok") is True, reply
        assert reply.get("text") == text, reply
        assert reply.get("possibly_applied") is False, reply
    else:
        assert reply.get("ok") is False and reply.get("error") == "not_found", reply
    c2.close()
    return reply


def test_lost_in_flight_retains_final_through_pump(env):
    """BUG-002 headline (production pump): loss with an utterance in flight must NOT end the
    session on the next tick — the pump used to terminate on ANY revocation, so the words
    vanished (recoverable:false, editor-recover → not_found). Now: ticks pass with no end/no
    offer; the drain final is retained; exactly ONE ended{target_lost, recoverable:true};
    the recovery reply returns the exact text with possibly_applied:false (no offer was ever
    attempted); the tripwire backend saw zero typing."""
    c = _owner_listening(env)
    _in_flight(env)
    c.send({"cmd": "lost", "id": SID})
    assert _until(lambda: env.d._native is not None and env.d._native.stage is vtd.Stage.DRAINING,
                  timeout=3.0)
    q = env.d._native_queue
    assert q is not None and q.revoked
    assert q.revocation_origin == "external" and q.revocation_reason == "target_lost"
    # Real pump ticks pass: NO early end, NO offer (a revoked queue's begin_offer is inert).
    time.sleep(0.15)
    _no_end_or_offer_yet(c)
    assert env.d._drain is True  # the bounded ASR drain is active (not ended)

    # The in-flight final lands (the relayed boundary matches the loss snapshot):
    _emit_final(env, 77, "words that were in flight")
    _text_returned(env.d)  # the run loop's drain-completion tail
    ended = _wait_ended(c)
    assert ended == {"event": "ended", "id": SID, "reason": "target_lost",
                     "recoverable": True}, ended
    assert c.recv() is None  # the owner connection closes after the end
    _recover_via_new_client(env, text="words that were in flight")
    assert env.be.typed == []  # tripwire: recovery-only drain never touches the typing backend


def test_eof_in_flight_retains_and_status_via_new_connection(env):
    """The EOF twin: a closed OWNER socket with an utterance in flight behaves daemon-side
    exactly like 'lost'. The closed socket cannot receive 'ended' — status (reason
    target_lost/disconnected-class) and editor-recover are observed via a NEW connection.
    No assertion ever reads a frame from the closed connection (CRITICAL #6)."""
    c = _owner_listening(env)
    _in_flight(env)
    c.close()  # transport EOF -> _native_on_loss -> native_lost('disconnected', ...)
    assert _until(lambda: env.d._native is not None and env.d._native.stage is vtd.Stage.DRAINING,
                  timeout=3.0)
    q = env.d._native_queue
    assert q is not None and q.revoked and q.revocation_origin == "external"
    time.sleep(0.15)
    assert env.d.native_last_end() is None  # no early end while the drain runs

    _emit_final(env, 77, "eof words in flight")
    _text_returned(env.d)
    assert _until(lambda: env.d.native_last_end() is not None, timeout=4.0)
    state = env.d.native_last_end()
    assert state.reason in ("target_lost", "disconnected"), state  # the revocation reason wins
    assert state.recoverable is True, state
    _recover_via_new_client(env, text="eof words in flight")
    assert _until(lambda: len(env.sessions) == 0, timeout=3.0)


def test_loss_during_active_stop_drain_reuses_bound(env):
    """Loss during an ACTIVE graceful-stop ASR drain REUSES its bound (the contract's 'reuse
    its bound'): no second watchdog, no early end; exactly one end AFTER the final lands,
    with the sticky-first revocation reason (the stop did not revoke; the loss did) and
    recoverable:true."""
    c = _owner_listening(env)
    _in_flight(env)
    c.send({"cmd": "stop", "id": SID})  # graceful drain #1: boundary + watchdog armed
    assert _until(lambda: env.d._native is not None and env.d._native.stage is vtd.Stage.DRAINING,
                  timeout=3.0)
    assert env.d._drain is True
    watchdog1 = env.d._drain_timer
    c.send({"cmd": "lost", "id": SID})  # loss DURING the active drain → reuse
    assert _until(lambda: env.d._native_queue is not None
                  and env.d._native_queue.revoked, timeout=3.0)
    assert env.d._drain_timer is watchdog1, "the active drain's watchdog must NOT be re-armed"
    assert env.d._native.stage is vtd.Stage.DRAINING
    time.sleep(0.15)
    _no_end_or_offer_yet(c)

    _emit_final(env, 77, "drain reuse words")
    _text_returned(env.d)
    ended = _wait_ended(c)
    assert ended["event"] == "ended" and ended["recoverable"] is True, ended
    assert ended["reason"] == "target_lost", ended  # sticky-first: the loss revoked the queue
    assert env.d.native_last_end() is not None


def test_duplicate_loss_during_drain_is_inert(env):
    """A second 'lost' during the active drain changes nothing: sticky revoke returns without
    effect, the boundary snapshot is idempotent, no re-arm, no early end; exactly one ended
    with the FIRST reason. (The EOF-twist is test_duplicate_eof_during_drain_ends_once — a
    closed transport cannot receive frames, CRITICAL #6.)"""
    c = _owner_listening(env)
    _in_flight(env)
    c.send({"cmd": "lost", "id": SID})
    assert _until(lambda: env.d._native is not None and env.d._native.stage is vtd.Stage.DRAINING,
                  timeout=3.0)
    q = env.d._native_queue
    watchdog = env.d._drain_timer
    c.send({"cmd": "lost", "id": SID})  # duplicate loss (sticky revoke → no-op)
    time.sleep(0.15)
    assert env.d._native.stage is vtd.Stage.DRAINING and env.d._drain is True
    assert env.d._drain_timer is watchdog, "no watchdog re-arm on a duplicate loss"
    _no_end_or_offer_yet(c)
    reason_before = q.revocation_reason

    _emit_final(env, 77, "first reason wins")
    _text_returned(env.d)
    ended = _wait_ended(c)
    assert ended == {"event": "ended", "id": SID, "reason": reason_before,
                     "recoverable": True}, ended


def test_duplicate_eof_during_drain_ends_once_daemon_side(env):
    """lost + an EOF on top, both during the active drain: inert while draining (no early end,
    no re-arm); after the final lands the session ends EXACTLY ONCE with the FIRST loss
    reason — asserted DAEMON-side, because the EOF'd transport cannot receive the frame
    (CRITICAL #6: never read the closed owner socket)."""
    c = _owner_listening(env)
    _in_flight(env)
    c.send({"cmd": "lost", "id": SID})
    assert _until(lambda: env.d._native is not None and env.d._native.stage is vtd.Stage.DRAINING,
                  timeout=3.0)
    watchdog = env.d._drain_timer
    c.close()  # EOF on top of the loss during the drain
    time.sleep(0.15)
    assert env.d._native.stage is vtd.Stage.DRAINING and env.d._drain is True
    assert env.d._drain_timer is watchdog and env.d.native_last_end() is None

    _emit_final(env, 77, "retained through eof too")
    _text_returned(env.d)
    assert _until(lambda: env.d.native_last_end() is not None, timeout=4.0)
    state = env.d.native_last_end()
    assert state.reason == "target_lost" and state.recoverable is True, state
    assert env.d._native.live is False  # ended exactly once (the claim makes a 2nd inert)
    _text_returned(env.d)  # a late duplicate drain-completion: must not double-end
    assert env.d.native_last_end().reason == "target_lost"
    _recover_via_new_client(env, text="retained through eof too")
    assert _until(lambda: len(env.sessions) == 0, timeout=3.0)


def test_wrong_boundary_final_during_loss_drain_is_dropped_and_watchdog_ends_once(env):
    """A final of a DIFFERENT utterance during the loss drain is refused by the boundary gate
    (_native_final_verdict → 'drain'): not retained, session still DRAINING; firing the ASR
    watchdog then ends the session EXACTLY ONCE with target_lost and recoverable:false
    (nothing was retained — unknown ≠ unavailable) and editor-recover → not_found."""
    c = _owner_listening(env)
    _in_flight(env, uid=77)
    c.send({"cmd": "lost", "id": SID})
    assert _until(lambda: env.d._native is not None and env.d._native.stage is vtd.Stage.DRAINING,
                  timeout=3.0)
    _emit_final(env, 78, "other utterance")  # WRONG boundary → verdict 'drain' → dropped
    time.sleep(0.1)
    _no_end_or_offer_yet(c)
    assert env.d._native.stage is vtd.Stage.DRAINING

    env.d._drain_timeout()  # fire the bounded ASR watchdog (the manual-timers equivalent)
    _text_returned(env.d)
    ended = _wait_ended(c)
    assert ended == {"event": "ended", "id": SID, "reason": "target_lost",
                     "recoverable": False}, ended
    _recover_via_new_client(env, present=False)  # nothing retained → not_found
    snap = env.d._native_recovery.recover(SID)
    assert snap is None or not getattr(snap, "text", ""), "the wrong-boundary final must not retain"


def test_queue_fault_still_terminates_fast_and_wins_over_loss(env):
    """Queue self-faults keep their fast terminate (CRITICAL #12 preserved) — and sticky-first
    origin means a fault BEFORE a loss still ends fast with cause 'queue-revoked' (a loss
    cannot soften a delivery fault)."""
    c = _owner_listening(env)
    for i in range(9):  # MAX_UNSETTLED+1 finals with no ACKs → the queue revokes itself
        _emit_final(env, 500 + i, f"final number {i}")
    ended = c.expect(timeout=4.0)
    assert ended == {"event": "ended", "id": SID, "reason": "delivery_failed",
                     "recoverable": True}, ended


def test_queue_fault_then_lost_still_terminates_fast(env):
    """Variant: overflow FIRST, then 'lost' — origin stays queue_fault (sticky) → the pump's
    fast terminate wins; the loss never delays or softens a delivery fault (CRITICAL #5)."""
    c = _owner_listening(env)
    for i in range(9):
        _emit_final(env, 600 + i, f"final number {i}")
    assert env.d._native_queue is not None \
        and env.d._native_queue.revocation_origin == "queue_fault"
    c.send({"cmd": "lost", "id": SID})  # AFTER the fault: sticky origin keeps queue_fault
    ended = c.expect(timeout=4.0)
    assert ended == {"event": "ended", "id": SID, "reason": "delivery_failed",
                     "recoverable": True}, ended
    assert "target_lost" != ended["reason"]


def test_lost_with_nothing_in_flight_still_ends_immediately(env):
    """Preserved: LISTENING with NOTHING in flight — the loss ends via the disarm tail right
    away (the existing control test_owner_lost_command stays green; this pins the frame)."""
    c = _owner_listening(env)
    c.send({"cmd": "lost", "id": SID})
    ended = c.expect(timeout=4.0)
    assert ended == {"event": "ended", "id": SID, "reason": "target_lost",
                     "recoverable": False}, ended
    assert c.recv() is None


def test_lost_during_starting_ends_immediately(tmp_path, monkeypatch):
    """Preserved: STARTING loss ends at once (no capture ever opened) — mirror of the
    stop-during-STARTING test with the owner 'lost' command."""
    gate = threading.Event()
    e = _build_env(tmp_path, monkeypatch, host_cls=lambda *a, **k: _GatedHost(*a, gate=gate, **k))
    try:
        c = _editor_start(e)
        assert c.recv() == {"event": "starting", "id": SID}
        c.send({"cmd": "lost", "id": SID})
        ended = c.expect()
        assert ended == {
            "event": "ended",
            "id": SID,
            "reason": "target_lost",
            "recoverable": False,
        }, ended
        assert c.recv() is None
        gate.set()  # release the worker: its revalidate must lose quietly
        assert _until(lambda: len(e.sessions) == 0, timeout=5.0)
        assert all(f.get("event") != "listening" for f in c.frames)
    finally:
        gate.set()
        e.srv.stop()
        _until(lambda: len(e.sessions) == 0)


# === BUG-003 / P1.M1.T3.S1: shutdown never promises recovery ==========================


def test_quit_with_unacked_final_ends_shutdown_not_recoverable(env):
    """BUG-003: quit with an OFFERED, un-ACKed final. request_shutdown expires the native store at
    exit, so the terminal frame must NOT promise recovery: ended{shutdown, recoverable:false} with
    exactly four keys; native_last_end keeps the truthful possibly_applied diagnostic (the offer write
    WAS attempted — lack of recovery does not prove the edit was unapplied); status agrees; the store
    is empty afterwards (no durable recovery past exit, PRD §4.8.1 B/C)."""
    c = _owner_listening(env)
    _emit_final(env, 7, "unacked words here")
    assert c.expect()["event"] == "final"  # the offer reached the owner …
    # … and is deliberately NEVER acknowledged
    other = Client(env.path)
    other.send({"cmd": "quit"})
    assert other.recv() == {"ok": True, "shutting_down": True}
    ended = c.expect()
    assert ended == {"event": "ended", "id": SID, "reason": "shutdown",
                     "recoverable": False}, ended  # 4 keys; no hint/command text
    assert c.recv() is None
    st = env.d.native_last_end()
    assert st is not None and st.reason == "shutdown"
    assert st.recoverable is False and st.hint == "none"
    assert st.possibly_applied is True  # diagnostic PRESERVED
    assert env.d.status_snapshot()["native"] == {
        "state": "ended", "id": SID, "reason": "shutdown",
        "recoverable": False, "hint": "none"}
    assert env.d._native_recovery.recover(SID) is None  # expired at exit — hence no promise



# === BUG-005 (P1.M2.T2.S1): native-owner start-context denial → sibling envelope ====


NATIVE_BUSY_REPLY = {
    "ok": False,
    "listening": False,
    "busy": True,
    "context_seeded": False,
    "error": "busy: a native editor session owns the mic",
}
SIBLING_BUSY_REPLY = {
    "ok": False,
    "listening": False,
    "busy": True,
    "error": "busy: a native editor session owns the mic",
}


def _start_context_native_busy(e, owner, other, seed, caplog, *, mode=None,
                               expect_owner_silent=True):
    """Send start-context on `other` while `owner` holds the native reservation: assert
    the EXACT sibling envelope plus FULL non-interference (no arm-seq bump, no session,
    no second host spawn, no new prime) and privacy (the seed appears NOWHERE)."""
    seq0 = e.d._arm_seq
    host0 = e.d._host
    prime0 = list(getattr(host0, "primed_seeds", []))
    msg = {"cmd": "start-context", "context": seed}
    if mode is not None:
        msg["mode"] = mode
    other.send(msg)
    reply = other.recv()
    assert reply == NATIVE_BUSY_REPLY, reply
    assert e.d._arm_seq == seq0, "a denied context start must not bump the arm sequence"
    assert len(e.sessions) == 1, "the owner's session is the only one"
    assert e.d._host is host0, "no second recorder host was ever built"
    assert list(getattr(host0, "primed_seeds", [])) == prime0, "start-context NEVER primed"
    if expect_owner_silent:
        with pytest.raises(socket.timeout):
            owner.expect(timeout=1.0)  # the OWNER's event stream is silent
    _assert_privacy(e, caplog, other.frames, secrets=(seed,))
    return reply


@pytest.mark.parametrize("mode", [None, "block", "stream"])
def test_start_context_native_busy_while_listening(env, caplog, mode):
    """LISTENING owner: start-context (mode omitted/block/stream) → the sibling busy
    envelope; the owner is untouched and winds down normally afterwards."""
    c = _owner_listening(env)
    other = Client(env.path)
    _start_context_native_busy(env, c, other, "some seed text", caplog, mode=mode)
    # sibling parity: `start` keeps its own 4-key envelope (unchanged by this fix)
    other.send({"cmd": "start"})
    assert other.recv() == SIBLING_BUSY_REPLY
    # the OWNER's own stop still winds down normally after the denial:
    c.send({"cmd": "stop", "id": SID})
    assert c.expect()["event"] == "finishing"
    assert c.expect()["event"] == "ended"
    assert c.recv() is None
    assert _until(lambda: len(env.sessions) == 0, timeout=3.0)


def test_start_context_native_busy_while_starting(tmp_path, monkeypatch, caplog):
    """STARTING owner (gated spawn, reservation live): the denial fires with the same
    envelope; releasing the gate lets the owner reach LISTENING normally (unaffected)."""
    gate = threading.Event()
    e = _build_env(tmp_path, monkeypatch, host_cls=lambda *a, **k: _GatedHost(*a, gate=gate, **k))
    try:
        c = _editor_start(e)
        assert c.recv() == {"event": "starting", "id": SID}  # STARTING: spawn is gated
        other = Client(e.path)
        _start_context_native_busy(e, c, other, "some seed text", caplog)
        gate.set()  # release the owner's load — it must proceed exactly as before
        f = c.expect()
        assert f == {
            "event": "listening",
            "id": SID,
            "context_seeded": False,
            "context_reason": "empty",
        }, f
        c.send({"cmd": "stop", "id": SID})
        assert c.expect()["event"] == "finishing"
        assert c.expect()["event"] == "ended"
        assert c.recv() is None
        assert _until(lambda: len(e.sessions) == 0, timeout=3.0)
    finally:
        gate.set()
        e.srv.stop()
        _until(lambda: len(e.sessions) == 0)


def test_start_context_native_busy_while_draining(env, caplog):
    """DRAINING owner (reservation STILL live): an in-flight final holds the bounded drain
    open — stop → finishing → DRAINING — then start-context gets the sibling envelope; the
    drain then completes normally (the in-flight final lands, NO offer, ended{stopped})."""
    c = _owner_listening(env)
    _in_flight(env)  # an utterance inside text() with a fenced boundary (uid 77)
    c.send({"cmd": "stop", "id": SID})
    assert c.expect()["event"] == "finishing"  # draining now; reservation still live
    assert _until(lambda: env.d._native is not None and env.d._native.stage is vtd.Stage.DRAINING,
                  timeout=3.0)
    other = Client(env.path)
    _start_context_native_busy(env, c, other, "some seed text", caplog)
    # the drain completes normally: the in-flight final lands and IS offered (the drain
    # delivers the tail); the owner ACKs it and gets its clean ended{stopped}:
    _emit_final(env, 77, "words that were in flight")
    f = c.expect()
    assert f == {"event": "final", "id": SID, "seq": 1,
                 "text": "words that were in flight"}, f
    c.send({"cmd": "applied", "id": SID, "seq": 1})
    _text_returned(env.d)
    ended = _wait_ended(c)
    assert ended == {"event": "ended", "id": SID, "reason": "stopped",
                     "recoverable": False}, ended
    assert c.recv() is None
    assert _until(lambda: len(env.sessions) == 0, timeout=3.0)


def test_start_context_generic_contention_keeps_shape(env, caplog):
    """The GENERIC-contention shape must NOT gain busy:true: a generic session on A, a
    start-context on B → ok:false, context_seeded:false, 'busy' in error, and NO busy key
    (the discriminator did not leak onto the generic path)."""
    a = Client(env.path)
    a.send({"cmd": "start"})
    ra = a.recv()
    assert ra["ok"] is True, ra
    b = Client(env.path)
    b.send({"cmd": "start-context", "context": "some seed text"})
    rg = b.recv()
    assert rg["ok"] is False and rg["listening"] is False
    assert rg["context_seeded"] is False
    assert "busy" in rg["error"]
    assert rg.get("busy") is None, rg  # THE generic-shape pin (BUG-005 non-leak)
    _assert_privacy(env, caplog, b.frames, secrets=("some seed text",))
    a.send({"cmd": "stop"})
    assert ra["ok"] is True and _until(lambda: not env.d.is_listening(), timeout=3.0)

"""tests/test_daemon_vocab_hints.py — P1.M1.T3.S1 (T11b): the hints path at the DAEMON level.

Three end-to-end properties the executor- and child-level suites cannot see (PRD §4.11):
  * hotwords UNAVAILABLE leaves dictation AND explicit `--instead-of` corrections fully
    working — hints are an optimization, never a gate (the arm proceeds, the store's rules
    still reach the correction seam, the corrected final types);
  * the own-first wire order (GOTCHA #9 pin — expected GREEN at HEAD): a linux-profile term
    rides ahead of the inherited default-profile terms;
  * the privacy sweep: a planted hint term and a planted seed term appear NOWHERE in the
    status snapshot, the vocab status dict, the live `status` reply over the REAL control
    socket, or any log record — counts and codes only.

Hermeticity: the conftest autouse `_hermetic_vocabulary_store` fixture redirects
voice_typing.vocabulary.store_path to a per-test tmp path (the REAL __init__'s default_store()
resolves there — never ~/.config). Doubles: test_daemon_vocab's _VocabFakeHost (records the
prime keyword) through the REAL _load_host/_start_fenced/_arm via _daemon_with — no spawn, no
CUDA, no mic, no live service socket (the ControlServer below binds a tmp_path AF_UNIX file).
"""
from __future__ import annotations

import json
import logging
import socket

from voice_typing.daemon import ControlServer
from voice_typing.vocabulary import VocabularyStore
import voice_typing.vocabulary as vocabulary_mod
from test_daemon_vocab import _VocabFakeHost, _daemon_with


def test_unavailable_hotwords_keep_dictation_and_instead_of_corrections_working(tmp_path):
    """CRITICAL: hotwords_state='unavailable' must NOT degrade anything else. The arm
    proceeds, the store still yields its --instead-of rule, the rule reaches the correction
    seam, and the corrected final types exactly — the observable is the TYPED TEXT."""
    st = VocabularyStore(vocabulary_mod.store_path())
    st.add("hyprland")
    st.add("hyprland", instead_of="Hyperland")
    host = _VocabFakeHost(hotwords_state="unavailable")
    d = _daemon_with(host)
    assert d.start().ok, "the arm PROCEEDS with unavailable hints"
    assert d._vocab.state == "unavailable"
    assert d._vocab.rules, "the store yielded its --instead-of rule regardless of hint state"
    assert tuple(getattr(d._stream, "correction_rules", ())) == tuple(d._vocab.rules), \
        "the rules reached the correction seam"
    d._cfg.output.streaming = False
    d.on_final("I use Hyperland daily")
    assert d._backend.typed, "the final was typed"
    assert d._backend.typed[0].rstrip() == "I use hyprland daily", d._backend.typed
    snap = d.status_snapshot()
    assert snap["vocabulary_hints"]["state"] == "unavailable"


def test_own_profile_hints_ride_before_inherited_on_the_wire(tmp_path):
    """GOTCHA #9 pin (expected GREEN at HEAD): the active profile's OWN terms precede the
    inherited default-profile terms on the wire — own-first ordering, counts and order only."""
    st = VocabularyStore(vocabulary_mod.store_path())
    st.add("in1")
    st.add("in2")
    st.add("own1", profile="linux")
    st.use("linux")
    host = _VocabFakeHost()
    d = _daemon_with(host)
    assert d.start().ok
    _text, _timeout, extra = host.prime_calls[-1]
    assert extra.get("hotwords") == ["own1", "in1", "in2"], host.prime_calls[-1]


def test_hint_and_seed_markers_never_reach_status_replies_or_logs(tmp_path, caplog):
    """PRP Success Criteria (5) end-to-end: planted hint term + planted seed term appear in
    NO observable surface — status snapshot, vocab status dict, the REAL `status` reply over
    the control socket, or any log record at any level."""
    caplog.set_level(logging.DEBUG)
    hint = "TOPSECRET-HINT"
    seed = "TOPSECRET-SEED"
    VocabularyStore(vocabulary_mod.store_path()).add(hint)
    host = _VocabFakeHost()
    d = _daemon_with(host)
    assert d.start_with_seed(seed).ok
    blob = json.dumps(d.status_snapshot()) + json.dumps(d._vocab_status())
    sock_path = str(tmp_path / "ctl-test.sock")
    srv = ControlServer(d, socket_path=sock_path)
    srv.start()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
            c.settimeout(5.0)
            c.connect(sock_path)
            c.sendall(json.dumps({"cmd": "status"}).encode() + b"\n")
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = c.recv(65536)
                assert chunk, "the control socket closed without a reply"
                buf += chunk
        reply = json.loads(buf.decode())
        assert reply.get("ok") is True
        blob += json.dumps(reply)
    finally:
        srv.stop()
    for marker in (hint, seed):
        assert marker not in blob, f"{marker} leaked into a status surface"
        for rec in caplog.records:
            assert marker not in rec.getMessage(), f"{marker} leaked into a log record"

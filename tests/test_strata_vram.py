"""The Strata handoff never contacts a real server or GPU in this suite."""
import errno
import json
import os
import threading
from unittest.mock import Mock

import pytest

from voice_typing import strata_vram as vram


@pytest.fixture
def resize(monkeypatch):
    monkeypatch.setattr(vram, "_slot", threading.Lock())
    monkeypatch.setenv("VOICE_TYPING_STRATA_RESERVE_MIB", "1408")
    calls = Mock(return_value=False)
    monkeypatch.setattr(vram, "_resize", calls)
    return calls


def test_borrow_before_start_restore_only_on_exit(resize):
    # A closing pipe models the process sentinel even on SIGKILL: no shutdown
    # command, successful ready event or graceful stop is required.
    rd, wr = os.pipe()
    watcher = None
    proc = Mock(sentinel=rd)
    proc.start.side_effect = lambda: resize.assert_called_once_with("127.0.0.1", 31490, 1408)
    try:
        watcher = vram.start_recorder(proc, "127.0.0.1:31490")
        proc.start.assert_called_once()
        assert vram._slot.locked() and resize.call_count == 1
    finally:
        os.close(wr)
        if watcher is not None:
            watcher.join(timeout=2)
        os.close(rd)
    assert watcher is not None and not watcher.is_alive()
    resize.assert_called_with("127.0.0.1", 31490, None)
    assert resize.call_count == 2 and not vram._slot.locked()


@pytest.mark.parametrize("error", [errno.ECONNREFUSED, errno.EADDRNOTAVAIL])
def test_no_strata_loads_normally(resize, error):
    resize.side_effect = OSError(error, "offline")
    proc = Mock()
    assert vram.start_recorder(proc, "127.0.0.1:31490") is None
    proc.start.assert_called_once()
    assert resize.call_count == 1 and not vram._slot.locked()


@pytest.mark.parametrize("stage", ["borrow", "spawn"])
def test_failure_returns_reserve_even_after_timeout(resize, stage):
    proc = Mock()
    if stage == "borrow":
        resize.side_effect = [TimeoutError(), None]
    else:
        proc.start.side_effect = RuntimeError("spawn failed")
    with pytest.raises((TimeoutError, RuntimeError)):
        vram.start_recorder(proc, "127.0.0.1:31490")
    assert proc.start.called == (stage == "spawn")
    assert [call.args[-1] for call in resize.call_args_list] == [1408, None]
    assert not vram._slot.locked()


def test_partial_restore_retries_once_while_holding_slot(resize, monkeypatch):
    assert vram._slot.acquire(blocking=False)
    resize.side_effect = [True, False]
    held = []
    monkeypatch.setattr(vram.time, "sleep", lambda seconds: held.append(vram._slot.locked()))
    vram._restore("127.0.0.1", 31490)
    assert held == [True]
    assert [call.args[-1] for call in resize.call_args_list] == [None, None]
    assert not vram._slot.locked()


def test_restore_error_does_not_strand_next_arm(resize):
    resize.side_effect = TimeoutError()
    assert vram._slot.acquire(blocking=False)
    vram._restore("127.0.0.1", 31490)
    assert not vram._slot.locked()


def test_shortfall_warns_but_proceeds(monkeypatch, caplog):
    # 2026-12-21: Strata's expert-cache floor left less free than the target. The borrow
    # still succeeded (the model fits); the shortfall must be visible, not silent.
    constructor = Mock()
    monkeypatch.setattr(vram.http.client, "HTTPConnection", constructor)
    constructor.return_value.getresponse.return_value.read.return_value = (
        b'{"status":"ok","vram_free_mib":1209,"expert_slots":2835,'
        b'"expert_slots_full":3077}'
    )
    constructor.return_value.getresponse.return_value.status = 200
    with caplog.at_level("INFO", logger="voice_typing.strata_vram"):
        assert vram._resize("192.168.1.2", 31490, 1536) is True  # below capacity, not an error
    assert "shortfall: requested 1536 MiB free, Strata reports 1209 MiB" in caplog.text


def test_no_hostnames_or_urls(resize):
    with pytest.raises(ValueError):
        vram.start_recorder(Mock(), "http://example.com:31490")
    resize.assert_not_called()


def test_local_json_only(monkeypatch):
    constructor = Mock()
    monkeypatch.setattr(vram.http.client, "HTTPConnection", constructor)
    conn = constructor.return_value
    response = conn.getresponse.return_value
    response.status = 200
    response.read.return_value = b'{"status":"ok","expert_slots":2520,"expert_slots_full":2869}'
    assert vram._resize("192.168.1.2", 31490, None)
    assert constructor.call_args.kwargs["source_address"] == ("192.168.1.2", 0)
    assert 0 < constructor.call_args.kwargs["timeout"] <= 2
    method, path, payload, headers = conn.request.call_args.args
    assert (method, path) == ("POST", "/v1/vram")
    assert json.loads(payload) == {"reserve_mib": None}
    assert headers == {"Content-Type": "application/json"}
    conn.close.assert_called_once()
    response.status = 503
    with pytest.raises(RuntimeError, match="503"):
        vram._resize("192.168.1.2", 31490, 1408)
    assert conn.close.call_count == 2

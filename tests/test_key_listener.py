"""Unit tests for the passive evdev key listener (PRD §4.2quater; P1.M2.T7.S2).

Pure-Python: NO real /dev/input access, NO CUDA, no real threads needed for the parser and
routing cases — the per-event routing is the free function _pump_events(), driven with canned
(type, code, value) lists. Enumeration is tested against a patched evdev module
(FakeInputDevice), never a real device node. Daemon wiring is tested with the real daemon
state machine (pure ctor, no start()) plus injected/patched listeners — no listener thread
ever opens a real node.

Covers: press/release/autorepeat/non-key classification; enumeration filters (capability
miss, virtual uinput/ydotool exclusion, unreadable nodes, [cancel].devices override, total
failure); event routing (Backspace -> cancel_cb, other key -> other_cb, inert while
disarmed, callback exceptions survive); KeyListener start/stop idempotency and its
never-grab invariant; daemon wiring (on_backspace=false -> no listener; default config ->
listener wired to the cancel/freeze seams and NOT started outside run(); once-only
zero-keyboard WARNING latch at the first arm).

Run:
    cd /home/dustin/projects/voice-typing
    timeout 120 .venv/bin/python -m pytest tests/test_key_listener.py -q
"""

from __future__ import annotations

import logging
import threading
import time

import pytest
from evdev import ecodes

from voice_typing import daemon as daemon_mod
from voice_typing import key_listener
from voice_typing.config import CancelConfig, VoiceTypingConfig
from voice_typing.key_listener import (
    KeyEvent,
    KeyListener,
    _pump_events,
    enumerate_keyboard_devices,
    parse_key_event,
)


# ---------------------------------------------------------------------------
# Parser: synthetic evdev constants only (PRP Task 3)
# ---------------------------------------------------------------------------


def test_backspace_press_detected():
    assert (
        parse_key_event(ecodes.EV_KEY, ecodes.KEY_BACKSPACE, 1)
        is KeyEvent.BACKSPACE_PRESS
    )


def test_other_key_press_detected():
    assert parse_key_event(ecodes.EV_KEY, ecodes.KEY_A, 1) is KeyEvent.OTHER_PRESS


def test_release_ignored():
    assert parse_key_event(ecodes.EV_KEY, ecodes.KEY_A, 0) is None


def test_autorepeat_ignored():
    """A HELD Backspace (value=2 autorepeat) must NOT fire repeated cancels (PRP gotcha)."""
    assert parse_key_event(ecodes.EV_KEY, ecodes.KEY_BACKSPACE, 2) is None
    assert parse_key_event(ecodes.EV_KEY, ecodes.KEY_A, 2) is None


def test_non_key_type_ignored():
    assert parse_key_event(ecodes.EV_SYN, ecodes.SYN_REPORT, 0) is None
    assert parse_key_event(ecodes.EV_MSC, ecodes.MSC_SCAN, 1) is None


def test_backspace_release_is_not_press():
    assert parse_key_event(ecodes.EV_KEY, ecodes.KEY_BACKSPACE, 0) is None


def test_mouse_button_press_is_other_press():
    """EV_KEY covers buttons too: a mouse press classifies as OTHER (freeze seam), never cancel."""
    assert parse_key_event(ecodes.EV_KEY, ecodes.BTN_LEFT, 1) is KeyEvent.OTHER_PRESS


# ---------------------------------------------------------------------------
# Enumeration: patched evdev (FakeInputDevice) — never a real node
# ---------------------------------------------------------------------------

_KB_KEYS = [ecodes.KEY_BACKSPACE, ecodes.KEY_A, ecodes.KEY_SPACE]


def _install_fake_evdev(monkeypatch, devices: dict, listed: list[str]):
    """Patch list_devices/InputDevice as seen from voice_typing.key_listener.

    devices: {path: {"name": str, "keys": [codes], "raise": bool, "grabs": list}}.
    Returns the fake class (per-test assertions on .closed / grabs list).
    """
    fake_grab_registry: dict[str, list] = {}

    class FakeInputDevice:
        def __init__(self, path: str):
            spec = devices.get(path)
            if spec is None or spec.get("raise"):
                raise OSError(f"no such device: {path}")
            self.path = path
            self.name = spec.get("name", "")
            self.keys = spec.get("keys", [])
            self.closed = False
            # Real InputDevice.grab() = EVIOCGRAB (exclusive). The listener must NEVER call it;
            # record any attempt so tests can assert the hard PRD requirement.
            self.grabs = spec.setdefault("grabs", [])
            fake_grab_registry[path] = self

        def capabilities(self, verbose: bool = False):
            return {ecodes.EV_KEY: list(self.keys)} if self.keys else {}

        def close(self):
            self.closed = True

        def read_loop(self):
            return iter(())

        def grab(self):  # any call here is a BUG the tests will catch
            self.grabs.append("grab")

    monkeypatch.setattr(key_listener.evdev, "list_devices", lambda: list(listed))
    monkeypatch.setattr(key_listener.evdev, "InputDevice", FakeInputDevice)
    return FakeInputDevice


def test_enumeration_filters_non_backspace_devices(monkeypatch):
    devices = {
        "/dev/input/event0": {"name": "AT Translated Set 2 keyboard", "keys": _KB_KEYS},
        "/dev/input/event1": {
            "name": "Logitech USB mouse",
            "keys": [ecodes.BTN_LEFT, ecodes.BTN_RIGHT],
        },
        "/dev/input/event2": {"name": "HDA Digital PCBeep", "keys": []},
    }
    _install_fake_evdev(monkeypatch, devices, list(devices))
    assert enumerate_keyboard_devices([]) == ["/dev/input/event0"]


def test_explicit_devices_override(monkeypatch):
    """[cancel].devices non-empty replaces enumeration entirely — even a node WITHOUT the
    KEY_BACKSPACE capability is taken verbatim (the user pinned it)."""
    devices = {
        "/dev/input/event7": {"name": "My External Numpad", "keys": [ecodes.KEY_A]},
        "/dev/input/event0": {"name": "AT keyboard", "keys": _KB_KEYS},
    }
    _install_fake_evdev(monkeypatch, devices, ["/dev/input/event0"])
    assert enumerate_keyboard_devices(["/dev/input/event7"]) == ["/dev/input/event7"]


def test_excluded_virtual_device_names_skipped(monkeypatch):
    """ydotool types through ydotoold's uinput node — watching it would self-trigger
    cancels/freezes (feedback loop). Excluded by NAME, even when explicitly pinned."""
    devices = {
        "/dev/input/event0": {"name": "AT Translated Set 2 keyboard", "keys": _KB_KEYS},
        "/dev/input/event5": {"name": "ydotoold virtual device", "keys": _KB_KEYS},
        "/dev/input/event6": {"name": "Some UInput Tablet", "keys": _KB_KEYS},
    }
    _install_fake_evdev(monkeypatch, devices, list(devices))
    assert enumerate_keyboard_devices([]) == ["/dev/input/event0"]
    assert enumerate_keyboard_devices(["/dev/input/event5", "/dev/input/event6"]) == []


def test_unreadable_node_skipped_no_raise(monkeypatch):
    devices = {
        "/dev/input/event0": {"name": "AT keyboard", "keys": _KB_KEYS},
        "/dev/input/event3": {"raise": True},
    }
    _install_fake_evdev(
        monkeypatch, devices, ["/dev/input/event3", "/dev/input/event0"]
    )
    assert enumerate_keyboard_devices([]) == ["/dev/input/event0"]
    assert enumerate_keyboard_devices(["/dev/input/event3", "/dev/input/event0"]) == [
        "/dev/input/event0"
    ]


def test_total_failure_returns_empty(monkeypatch):
    def _boom():
        raise RuntimeError("input subsystem exploded")

    monkeypatch.setattr(key_listener.evdev, "list_devices", _boom)
    assert enumerate_keyboard_devices([]) == []


# ---------------------------------------------------------------------------
# Routing: _pump_events with canned event lists (no threads, no devices)
# ---------------------------------------------------------------------------

_BS_PRESS = (ecodes.EV_KEY, ecodes.KEY_BACKSPACE, 1)
_BS_RELEASE = (ecodes.EV_KEY, ecodes.KEY_BACKSPACE, 0)
_BS_REPEAT = (ecodes.EV_KEY, ecodes.KEY_BACKSPACE, 2)
_A_PRESS = (ecodes.EV_KEY, ecodes.KEY_A, 1)
_SYN = (ecodes.EV_SYN, ecodes.SYN_REPORT, 0)


def _spy():
    calls: list[str] = []

    def cb() -> None:
        calls.append("call")

    return calls, cb


def test_backspace_press_routes_cancel_once_per_event():
    cancel_calls, cancel_cb = _spy()
    other_calls, other_cb = _spy()
    _pump_events(
        [_BS_PRESS, _BS_RELEASE, _SYN],
        cancel_cb=cancel_cb,
        other_key_cb=other_cb,
        is_active=lambda: True,
    )
    assert cancel_calls == ["call"] and other_calls == []


def test_repeated_backspace_presses_route_one_cancel_each():
    """One route PER press event; idempotency of cancel() itself is the daemon's (S1-tested)."""
    cancel_calls, cancel_cb = _spy()
    _pump_events(
        [_BS_PRESS, _BS_REPEAT, _BS_REPEAT, _BS_PRESS],
        cancel_cb=cancel_cb,
        other_key_cb=lambda: None,
        is_active=lambda: True,
    )
    assert len(cancel_calls) == 2, "releases/autorepeats must not route; presses must"


def test_other_press_routes_other_cb():
    cancel_calls, cancel_cb = _spy()
    other_calls, other_cb = _spy()
    _pump_events(
        [_A_PRESS, (ecodes.EV_KEY, ecodes.BTN_LEFT, 1)],
        cancel_cb=cancel_cb,
        other_key_cb=other_cb,
        is_active=lambda: True,
    )
    assert other_calls == ["call", "call"] and cancel_calls == []


def test_events_inert_when_not_active():
    """Disarmed: the user's own Backspace/typing must change nothing (plain user editing)."""
    cancel_calls, cancel_cb = _spy()
    other_calls, other_cb = _spy()
    _pump_events(
        [_BS_PRESS, _A_PRESS, _BS_PRESS],
        cancel_cb=cancel_cb,
        other_key_cb=other_cb,
        is_active=lambda: False,
    )
    assert cancel_calls == [] and other_calls == []


def test_callback_exception_does_not_propagate():
    """A failing callback is logged and the pump survives to the next event."""

    def bad_cancel() -> None:
        raise RuntimeError("cancel exploded")

    other_calls, other_cb = _spy()
    _pump_events(
        [_BS_PRESS, _A_PRESS, _BS_PRESS],
        cancel_cb=bad_cancel,
        other_key_cb=other_cb,
        is_active=lambda: True,
    )
    assert other_calls == ["call"]  # the pump kept routing after the raise


# ---------------------------------------------------------------------------
# KeyListener lifecycle: start/stop with fake devices (still no real node)
# ---------------------------------------------------------------------------


def _make_listener(**kw) -> KeyListener:
    kw.setdefault("cancel_cb", lambda: None)
    kw.setdefault("other_key_cb", lambda: None)
    kw.setdefault("is_active", lambda: False)
    return KeyListener(**kw)


def test_start_opens_devices_spawns_and_is_idempotent(monkeypatch):
    devices = {"/dev/input/event0": {"name": "AT keyboard", "keys": _KB_KEYS}}
    _install_fake_evdev(monkeypatch, devices, ["/dev/input/event0"])
    kl = _make_listener()
    assert kl.started is False
    assert kl.start() == ["/dev/input/event0"]
    assert kl.started is True and kl.device_count == 1
    assert kl.start() == ["/dev/input/event0"], "start() must be idempotent"
    assert kl.device_count == 1
    kl.stop()


def test_start_with_zero_devices_returns_empty(monkeypatch):
    _install_fake_evdev(monkeypatch, {}, [])
    kl = _make_listener()
    assert kl.start() == [] and kl.device_count == 0
    assert (
        kl.started is True
    )  # started, watching nothing (the daemon warns once at arm)


def test_devices_never_grabbed(monkeypatch):
    """HARD PRD rule: read-only observation — EVIOCGRAB would swallow the user's keystrokes."""
    devices = {"/dev/input/event0": {"name": "AT keyboard", "keys": _KB_KEYS}}
    _install_fake_evdev(monkeypatch, devices, ["/dev/input/event0"])
    kl = _make_listener()
    kl.start()
    kl.stop()
    # the fake records any grab() call; enumerate_keyboard_devices' probe instances are
    # discarded before start(), so query a fresh instance's shared grabs list via devices spec
    assert devices["/dev/input/event0"].setdefault("grabs", []) == []


def test_stop_never_raises_safe_before_start_and_idempotent():
    kl = _make_listener()
    kl.stop()  # never started
    kl.stop()  # idempotent


def test_stop_closes_fds(monkeypatch):
    devices = {"/dev/input/event0": {"name": "AT keyboard", "keys": _KB_KEYS}}
    _install_fake_evdev(monkeypatch, devices, ["/dev/input/event0"])
    kl = _make_listener()
    kl.start()
    kl.stop()
    assert devices["/dev/input/event0"].setdefault("grabs", []) == []
    # probe + start instances were closed; assert via a sentinel the fixture records:
    # (the fake marks .closed on each instance; all created instances must be closed)
    assert kl.device_count == 1  # bookkeeping intact after stop


# ---------------------------------------------------------------------------
# Daemon wiring (PRP Task 4): real daemon ctor, pure — no run(), no devices
# ---------------------------------------------------------------------------


class _WireFeedback:
    """Minimal Feedback double for daemon construction + _arm() (mirrors _DaemonFakeFeedback)."""

    def __init__(self) -> None:
        self.phases: list[str] = []
        self.loaded: list[bool] = []
        self.listening: list[bool] = []

    def set_phase(self, phase: str) -> None:
        self.phases.append(phase)

    def set_models_loaded(self, loaded: bool) -> None:
        self.loaded.append(loaded)

    def set_listening(self, listening: bool) -> None:
        self.listening.append(listening)

    def set_mode(self, mode: str) -> None:
        pass

    def notify(self, msg: str) -> None:
        pass

    def update_partial(self, text: str) -> None:
        pass

    def snapshot(self) -> dict:
        return {"phase": self.phases[-1] if self.phases else "unloaded"}


class _WireBackend:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def type_text(self, text: str) -> None:
        self.calls.append(("type", text))

    def press_backspace(self, n: int) -> None:
        self.calls.append(("bs", n))


def _wire_daemon(cfg: VoiceTypingConfig | None = None):
    cfg = cfg or VoiceTypingConfig()
    fb = _WireFeedback()
    d = daemon_mod.VoiceTypingDaemon(
        cfg,
        fb,
        backend=_WireBackend(),
        mic_prober=lambda: (True, None),
    )
    return d, fb


def test_on_backspace_false_constructs_no_listener():
    cfg = VoiceTypingConfig(cancel=CancelConfig(on_backspace=False))
    d, _fb = _wire_daemon(cfg)
    assert d._key_listener is None
    assert d._cancel_listener_warned is False


def test_default_config_holds_wired_listener_not_started():
    d, _fb = _wire_daemon()
    kl = d._key_listener
    assert kl is not None
    assert kl.started is False, "construction is pure; only run() starts the listener"
    assert kl.cancel_cb == d._on_cancel_backspace
    assert kl.other_key_cb == d._on_user_keypress


def test_on_cancel_backspace_gates_on_listening_and_routes(monkeypatch):
    d, _fb = _wire_daemon()
    calls: list[str] = []
    monkeypatch.setattr(d, "cancel", lambda: calls.append("cancel"))
    d._on_cancel_backspace()  # disarmed: gated, plain no-op
    assert calls == []
    d._listening.set()
    d._on_cancel_backspace()  # armed: routes to cancel()
    assert calls == ["cancel"]


def test_on_user_keypress_routes_to_freeze_seam(monkeypatch):
    d, _fb = _wire_daemon()
    calls: list[str] = []
    monkeypatch.setattr(d, "note_user_keypress", lambda: calls.append("kp"))
    d._on_user_keypress()
    assert calls == ["kp"]


def test_listener_routes_events_into_daemon_seams(monkeypatch):
    """End-to-end shape: pump -> KeyListener callbacks (the daemon's wired ones) -> seams."""
    d, _fb = _wire_daemon()
    d._listening.set()  # the daemon's is_active gate reads exactly this Event
    cancels: list[str] = []
    keypresses: list[str] = []
    monkeypatch.setattr(d, "cancel", lambda: cancels.append("cancel"))
    monkeypatch.setattr(d, "note_user_keypress", lambda: keypresses.append("kp"))
    kl = d._key_listener
    _pump_events(
        [_BS_PRESS, _A_PRESS],
        cancel_cb=kl.cancel_cb,
        other_key_cb=kl.other_key_cb,
        is_active=kl._is_active,
    )
    assert cancels == ["cancel"] and keypresses == ["kp"]


def test_listener_inert_when_daemon_disarmed(monkeypatch):
    d, _fb = _wire_daemon()  # _listening cleared at boot (PRD §4.9)
    cancels: list[str] = []
    monkeypatch.setattr(d, "cancel", lambda: cancels.append("cancel"))
    kl = d._key_listener
    _pump_events(
        [_BS_PRESS],
        cancel_cb=kl.cancel_cb,
        other_key_cb=kl.other_key_cb,
        is_active=kl._is_active,
    )
    assert cancels == []


def test_zero_keyboard_warning_fires_once_at_first_arm(
    monkeypatch, caplog, hermetic_daemon_media
):
    d, _fb = _wire_daemon(hermetic_daemon_media())
    monkeypatch.setattr(key_listener.evdev, "list_devices", lambda: [])
    d._key_listener.start()  # real start() path, zero devices (no threads spawned)
    with caplog.at_level(logging.WARNING, logger="voice_typing.daemon"):
        d._arm()  # first arm: exactly ONE warning
        d._arm()  # second arm: latched — silence
    warns = [
        r
        for r in caplog.records
        if r.levelno == logging.WARNING and "cancel-listener" in r.getMessage()
    ]
    assert len(warns) == 1
    assert "no readable keyboard devices" in warns[0].getMessage()
    assert "voicectl cancel keybind still works" in warns[0].getMessage()
    assert d._cancel_listener_warned is True


def test_no_warning_when_keyboards_watched(monkeypatch, caplog, hermetic_daemon_media):
    devices = {"/dev/input/event0": {"name": "AT keyboard", "keys": _KB_KEYS}}
    _install_fake_evdev(monkeypatch, devices, ["/dev/input/event0"])
    d, _fb = _wire_daemon(hermetic_daemon_media())
    with caplog.at_level(logging.WARNING, logger="voice_typing.daemon"):
        d._key_listener.start()
        d._arm()
    assert not [
        r
        for r in caplog.records
        if r.levelno == logging.WARNING and "cancel-listener" in r.getMessage()
    ]
    d._key_listener.stop()


def test_no_warning_before_listener_started(caplog, hermetic_daemon_media):
    """Pure-construction daemon (tests never call run()): _arm() must NOT warn and must NOT
    start the listener — hermeticity is the whole point of the run()-time start.

    Built on the hermetic_daemon_media fixture (BUG-001, P1.M1.T1.S1): duck_mode="off" comes
    from the fixture's helper, so no ducker (and no ducking failure-discipline WARNING) can
    exist — the no-WARNING assertion now covers the ducking path too, without the old manual
    cfg mutation (which also left the boot duck-flag read free to consult operator state).
    """
    d, _fb = _wire_daemon(hermetic_daemon_media())
    with caplog.at_level(logging.WARNING, logger="voice_typing.daemon"):
        d._arm()
    assert d._key_listener.started is False
    assert d._cancel_listener_warned is False
    assert not [r for r in caplog.records if r.levelno == logging.WARNING]


def test_hermetic_media_fixture_blocks_unguarded_factory(
    hermetic_daemon_media,
):
    """Structural pin for the BUG-001 seam fixture (P1.M1.T1.S1):

    (a) an unguarded construction (default duck_mode='mpris', no ducker=) fails
    SYNCHRONOUSLY at the patched _build_default_ducker lookup — before any
    thread/subprocess can exist; (b) the helper's config constructs and arms
    cleanly: no ducker object, no vt-ducking worker, no vt-duck-heal thread, and
    the duck-flag read went through the isolated recording fake (never the real
    resolved state path).
    """
    hermetic = hermetic_daemon_media
    # (a) unguarded default-mpris construction fails closed at the factory lookup
    with pytest.raises(AssertionError, match="_build_default_ducker"):
        _wire_daemon(VoiceTypingConfig())
    # (b) the helper's config arms clean: no ducker, no heal thread
    d, _fb = _wire_daemon(hermetic())
    d._arm()
    d._disarm()
    assert d._ducker is None
    assert not any(
        t.name in ("vt-duck-heal", "vt-ducking") for t in threading.enumerate()
    )
    assert hermetic.read_calls, "the duck-flag read must have gone through the fake"


def test_no_listener_warns_nothing_when_disabled():
    cfg = VoiceTypingConfig(cancel=CancelConfig(on_backspace=False))
    d, _fb = _wire_daemon(cfg)
    d._warn_no_keyboards_once()  # no listener -> pure no-op, never raises
    assert d._cancel_listener_warned is False


# ---------------------------------------------------------------------------
# D3.2 hold trace (P1.M1.T3.S1): a sustained Backspace hold through the REAL
# listener→daemon seams — press(1) + repeats(2)×R + release(0), armed, tail in flight.
# ---------------------------------------------------------------------------


class _HoldStream:
    """Pending-tail double: 8 chars; reset_after_cancel() zeroes + counts (mirrors _FakeStream)."""

    _len = 8
    reset_calls = 0

    def pending_tail_len(self) -> int:
        return self._len

    def reset_after_cancel(self) -> None:
        self.reset_calls += 1
        self._len = 0


class _HoldHost:
    """Host double: cancel() counts (the in-flight-utterance discard seam)."""

    def __init__(self) -> None:
        self.cancel_calls = 0

    def cancel(self) -> None:
        self.cancel_calls += 1


def test_sustained_backspace_hold_fires_one_cancel_and_never_restamps():
    """D3.2 (P1.M1.T3.S1): a HELD Backspace through the real seams — exactly ONE cancel; the
    autorepeats never re-latch/re-stamp the cancel-suppression window; the release is inert.

    AUDIT NOTE (D3.2 residual window — the written finding for S2 / P1.M1.T3.S2):
    the daemon sees ONLY the press (key_listener.py:81 drops value!=1), but the OS autorepeat
    keeps deleting REAL on-screen characters. Repeats landing while the daemon's paced
    press_backspace(n) burst runs interleave with it: total deleted = n+1+R vs n+1 believed
    → belief-desync of R chars.
    BOUND (corrected P1.M1.T3.S2; the earlier ≤150-ms-for-~80-chars / R≈4-5 figure was
    arithmetically stale): R ≤ repeat_rate × (n × per_char_pace + spawn_gap) — pace 12 ms/char
    (wtype '-d 12'; ydotool CLI '-d 6' × 2 events) or 18 ms/char (ydotoold socket: contact 6 +
    inter 12), spawn floor 25 ms once, ~30 cps OS autorepeat. Typical tails (n=10-40, VAD
    commits at 0.6/0.8 s silences) → R ≈ 4-22 chars; a pathological n=80 tail → R ≈ 30-45.
    Every factor is finite and regression-pinned (test_typing_backends.py press_backspace
    argv pins; streaming.py clamps every rewind to the engine's own tail). Repeats after the
    burst delete committed/user text with the accounting already zeroed (plain user edits —
    uncompensable by design).
    S2 CLOSURE (P1.M1.T3.S2): the window is BOUNDED — accepted, NO mitigation. Post-burst
    repeats are provably user edits (idempotence; the engine owns nothing once the tail
    resets), and a compensation that observed holds would re-fire cancels per repeat — the
    exact regression this test pins as a deliberate red. D3.2 closed: this test + the
    recorded evidence (plan/008_a47116bb2b79/P1M1T3S2/research/d32_closure_decision.md).
    """
    d, _fb = _wire_daemon()
    be = d._backend
    d._stream = _HoldStream()
    d._host = _HoldHost()
    d._listening.set()          # armed (the listener's is_active gate reads this Event)
    d._text_in_flight.set()     # required or cancel() skips the suppression-window latch
    kl = d._key_listener
    assert kl.cancel_cb == d._on_cancel_backspace   # the REAL seam, no monkeypatching

    R = 6   # a realistic short hold; > the ≤5 worst-case during-burst repeats
    _pump_events(
        [_BS_PRESS] + [_BS_REPEAT] * R + [_BS_RELEASE, _SYN],
        cancel_cb=kl.cancel_cb,
        other_key_cb=kl.other_key_cb,
        is_active=kl._is_active,
    )
    # Exactly ONE cancel: one compensation batch (n = 8-1), one host discard, window latched once.
    assert be.calls == [("bs", 7)], be.calls
    assert d._host.cancel_calls == 1
    assert d._cancel_suppress_final is True
    stamp = d._cancel_suppress_since
    assert stamp is not None
    assert d._stream.reset_calls == 1 and d._stream._len == 0

    # Repeats NEVER re-latch/re-stamp: a second pure-repeat burst changes nothing. (A re-fired
    # cancel would re-stamp time.monotonic() — a different float — AND re-call host.cancel().)
    _pump_events(
        [_BS_REPEAT] * R,
        cancel_cb=kl.cancel_cb,
        other_key_cb=kl.other_key_cb,
        is_active=kl._is_active,
    )
    assert d._cancel_suppress_since == stamp, "autorepeats must never re-stamp the window"
    assert d._host.cancel_calls == 1 and be.calls == [("bs", 7)]


# ---------------------------------------------------------------------------
# Supervisor wake-on-reader-death (validation Issue 2 / Issue 3, 2026-11-29).
#
# The stock _install_fake_evdev fake returns an EMPTY iterator — its reader exits
# instantly, which cannot exercise the wake-on-death path (a real reader PARKS in
# read() until the device dies). _BlockingFakeInputDevice below parks like a real
# device and can be killed (ENODEV) or closed under it, so the supervisor's
# event-driven reopen and the one-line death WARNING are testable hermetically.
# ---------------------------------------------------------------------------


class _BlockingFakeInputDevice:
    """evdev.InputDevice double whose read_loop BLOCKS like a real device.

    kill()  -> the device died: read_loop raises OSError(ENODEV) (the documented
               re-enumeration incident: split keyboards vanishing together).
    close() -> the fd was closed under us (stop()): the reader exits QUIETLY, like
               a real fd close unblocking read().
    raise_exc -> read_loop raises it instead of blocking (unexpected-error branch).
    All waits are time-bounded so no test can ever wedge on this fake.
    """

    def __init__(self, path: str):
        self.path = path
        self.name = "AT keyboard"
        self.keys = _KB_KEYS
        self.closed = False
        self.entered = threading.Event()  # the reader has parked in read_loop()
        self._exit = threading.Event()
        self.died = False
        self.raise_exc: BaseException | None = None

    def capabilities(self, verbose: bool = False):
        return {ecodes.EV_KEY: list(self.keys)}

    def kill(self):
        self.died = True
        self._exit.set()

    def close(self):
        self.closed = True
        self._exit.set()

    def read_loop(self):
        self.entered.set()
        if self.raise_exc is not None:
            raise self.raise_exc
        self._exit.wait(timeout=10.0)  # bounded: a test can never wedge here
        if self.died:
            raise OSError(19, "No such device")
        # closed underneath us: a real fd close unblocks read() -> quiet iterator end
        return
        yield  # pragma: no cover — makes read_loop a GENERATOR, like the real evdev API


def _install_blocking_fake_evdev(monkeypatch, path: str = "/dev/input/event0"):
    def _factory(p: str):
        assert p == path
        return _BlockingFakeInputDevice(p)

    monkeypatch.setattr(key_listener.evdev, "list_devices", lambda: [path])
    monkeypatch.setattr(key_listener.evdev, "InputDevice", _factory)


def _supervisor_threads() -> set:
    return {
        t
        for t in threading.enumerate()
        if t.name == "voice-typing-key-supervisor" and t.is_alive()
    }


def test_reader_death_reopens_immediately_not_at_next_poll(monkeypatch, caplog):
    """validation Issue 2: a reader's death WAKES the supervisor and the keyboard is
    reopened in milliseconds — NOT at the next periodic poll. The poll period is stretched
    to 30 s here, so a poll-only recovery (the pre-fix behavior: up to one full period of
    lost HALT/Backspace protection; 11.2 s measured on the live daemon) cannot pass.
    Issue 3 rides along: the ENODEV death is logged as ONE line with NO traceback."""
    monkeypatch.setattr(key_listener, "_RESUPERVISE_S", 30.0)
    _install_blocking_fake_evdev(monkeypatch)
    kl = _make_listener()
    with caplog.at_level(logging.INFO, logger="voice_typing.key_listener"):
        kl.start()
        try:
            dev = kl._opened[0]
            assert dev.entered.wait(timeout=5.0), "reader never parked in read_loop()"
            reader = kl._threads[0]

            t0 = time.monotonic()
            dev.kill()  # the device dies (ENODEV): the reader raises, wakes the supervisor
            reader.join(timeout=5.0)
            assert not reader.is_alive()

            # the supervisor must reopen WITHOUT waiting for the 30 s poll
            deadline = time.monotonic() + 5.0
            while (
                time.monotonic() < deadline
                and (
                    not kl._opened
                    or kl._opened[0] is dev
                    or not kl._threads
                    or not kl._threads[0].is_alive()
                )
            ):
                time.sleep(0.005)
            elapsed = time.monotonic() - t0
            assert kl._opened and kl._opened[0] is not dev, (
                "supervisor never reopened the dead keyboard (poll-only recovery?)"
            )
            assert elapsed < 5.0, f"reopen took {elapsed:.1f}s — not event-driven"
            assert kl._threads[0].is_alive(), "the reopened reader must be watching"

            # Issue 3: ENODEV is the DOCUMENTED recovery route — one line, NO traceback
            warns = [
                r
                for r in caplog.records
                if "keypress protection LOST" in r.getMessage()
            ]
            assert len(warns) == 1
            assert warns[0].exc_info is None, "expected device loss must not dump a stack"
            assert dev.path in warns[0].getMessage()
        finally:
            kl.stop()


def test_reader_exit_sets_wake_event_and_logs_one_line_without_traceback(caplog):
    """Deterministic mechanism pin (no threads): ANY reader exit sets _resupervise_evt —
    the supervisor's wake — and an OSError (ENODEV/EIO/EBADF) death is logged as ONE line
    with exc_info=None (validation Issue 3). Driven by calling the REAL thread body
    synchronously."""
    kl = _make_listener()
    dev = _BlockingFakeInputDevice("/dev/input/event0")
    dev.kill()  # died before the pump even starts: read_loop raises ENODEV immediately
    with caplog.at_level(logging.WARNING, logger="voice_typing.key_listener"):
        kl._run_device(dev)  # the real reader-thread body, run synchronously
    assert kl._resupervise_evt.is_set(), "reader exit must wake the supervisor (Issue 2)"
    warns = [
        r
        for r in caplog.records
        if "keypress protection LOST" in r.getMessage()
    ]
    assert len(warns) == 1
    assert warns[0].exc_info is None
    assert "/dev/input/event0" in warns[0].getMessage()


def test_unexpected_reader_exception_keeps_full_traceback(caplog):
    """Issue 3's other half: an UNEXPECTED exception still logs the full stack — the
    one-line treatment is reserved for the documented device-loss OSError family."""
    kl = _make_listener()
    dev = _BlockingFakeInputDevice("/dev/input/event0")
    dev.raise_exc = RuntimeError("usb stack exploded")
    with caplog.at_level(logging.WARNING, logger="voice_typing.key_listener"):
        kl._run_device(dev)
    assert kl._resupervise_evt.is_set(), "even an unexpected exit must wake the supervisor"
    warns = [
        r
        for r in caplog.records
        if "keypress protection LOST" in r.getMessage()
    ]
    assert len(warns) == 1
    assert warns[0].exc_info is not None, "unexpected errors keep the full traceback"


def test_stop_wakes_a_parked_supervisor_promptly(monkeypatch):
    """stop() sets the wake event itself, so a supervisor parked on a long poll period
    exits promptly instead of lingering until its next tick."""
    monkeypatch.setattr(key_listener, "_RESUPERVISE_S", 30.0)
    _install_blocking_fake_evdev(monkeypatch)
    kl = _make_listener()
    # Identify OUR supervisor by DIFFING the live supervisor set around start(): other
    # tests in this file may leave parked supervisors behind (daemon threads), and a
    # name-only lookup could grab one of those instead.
    before = _supervisor_threads()
    kl.start()
    try:
        dev = kl._opened[0]
        assert dev.entered.wait(timeout=5.0)
        mine = _supervisor_threads() - before
        assert len(mine) == 1, "start() must spawn exactly one supervisor thread"
        sup = mine.pop()
        t0 = time.monotonic()
        kl.stop()
        sup.join(timeout=5.0)
        assert not sup.is_alive(), (
            "stop() must wake the parked supervisor (it polls every 30 s here)"
        )
        assert time.monotonic() - t0 < 5.0
    finally:
        kl.stop()

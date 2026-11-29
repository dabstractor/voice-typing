"""tests/test_native_editor_journeys.py — production-stack editor journeys (PRD §4.8.1 B/C; T10c).

REAL: a Neovim 0.12.6 TUI on a fresh PTY, the SHIPPED Lua adapter (setup/start/stop/cancel over an
isolated package.path), the PRODUCTION VoiceTypingDaemon + ControlServer on the canonical socket, and
the REAL tokenizer for the over-budget seed prime (tests/native_editor_harness.py, P1.M3.T1.S1).
FAKED (fixture): ASR/audio (host seams), desktop notifications (`fb.toasts` cue recorder), generic
typing (the backend tripwire raises). BOUNDARY: finals arrive through the fixture's production
`on_final` relay + run-loop drain tail; the ONE invalidating edit is a REAL keystroke typed into the
PTY (never an action call).

Select:  VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim
Without VT_NVIM_PTY=1 or without nvim the case SKIPS (ordinary unit runs stay green); CI makes it
mandatory and asserts the pinned Neovim version. Bounds: nvim watchdog 60 s → SIGKILL of the process
group; PTY reads via select (0.2 s) into a ≤64 KiB ring (handshake only, never evidence); the driver's
results file polled every 50 ms; every wait is a predicate + a pump turn, never a long sleep. Teardown
on every path (finally + atexit + SIGTERM).
"""
from __future__ import annotations

import atexit
import json
import os
import pty
import select
import shutil
import signal
import tempfile
import threading
import time

import pytest

pytestmark = [
    pytest.mark.native_editor,
    pytest.mark.skipif(os.environ.get("VT_NVIM_PTY") != "1", reason="set VT_NVIM_PTY=1 to run the PTY journey"),
    pytest.mark.skipif(shutil.which("nvim") is None, reason="nvim binary absent"),
]

HERE = os.path.dirname(os.path.abspath(__file__))
DRIVER = os.path.join(HERE, "..", "integrations", "neovim", "tests", "journey_pty.lua")
LUA_DIR = os.path.join(HERE, "..", "integrations", "neovim", "lua")
PIN = "0.12.6"  # CI (P1.M3.T2.S1) asserts this; the recipe below is live-verified on it
KEY_GAP_S = 0.03
POLL_S = 0.05
DEADLINE_S = 60.0
RING_CAP = 64 * 1024

UNICODE_FINAL = "Grüße — café naïve ✓"
DRAIN_TEXT = "and this is the last sentence"
LOSS_DRAIN_TEXT = "words still in flight"
CANCEL_TEXT = "scratch that"
SEED_PROSE = " ".join(f"word{i}" for i in range(300))  # ~300 words: over the 223-token budget
PREFIX = f"{SEED_PROSE} Hello world, "
# The splice's §C padding (splice.lua): PREFIX ends with a space (no left pad), "tail" follows
# (right pad " ") — so every landed final carries exactly one trailing space before "tail".
CUE_TOASTS = ("Loading…", "Recording")  # the daemon's own cue surface; nothing else may appear


def _loss_warn(sid: str) -> str:
    # actions.lua LOSS_RECOVER_NOTICE, formatted with the REAL session id (em-dash verbatim).
    return (
        "voice-typing: dictation stopped — draft or caret changed. Start again here. "
        f"Unconfirmed text: `voicectl recover {sid}`"
    )


def _begin_utterance(h, uid: int) -> None:
    """begin_utterance + the LIVE capture identity. The fixture's begin_utterance pins the
    FIRST arm's identity (host_gen=3, arm_seq=1); a multi-session journey's later captures
    latch (host_generation, arm_seq) = d._native_fence (the daemon rejects a stale arm's
    final as 'fence'). Re-point the SAME two seams the fixture sets (relay_event +
    capture_boundary) to the live fence — utterance_id stays the driven uid and the fixture
    itself is untouched."""
    from voice_typing.recorder_host import _CaptureBoundary
    import test_native_lifecycle as tnl

    h.begin_utterance(uid)
    fence = h.d._native_fence
    assert fence is not None, "capture not open — begin_utterance only after listening"
    host_gen, arm = fence
    h.d._host.relay_event = tnl._ev(uid, gen=1, host_gen=host_gen, arm=arm)
    h.d._host.capture_boundary = _CaptureBoundary(host_gen, arm, 1, uid)


class NvimPty:
    """A bounded real-nvim PTY session (mechanics from tests/pty_undo_probe.py, v0.12.6-verified)."""

    def __init__(self, harness_runtime_dir: str, socket_path: str, buffer_text: str, caret_col: int):
        self.tmp = tempfile.mkdtemp(prefix="vt-nv.", dir="/tmp")
        self.results_path = os.path.join(self.tmp, "results.json")
        self.cmd_path = os.path.join(self.tmp, "cmd")
        self._cmd_tmp = self.cmd_path + ".tmp"
        open(self.cmd_path, "w").close()
        self._nonce = 0
        self._last_seq = 0
        self.ring = bytearray()
        self.da_answered = False
        self.pid = None
        self.fd = None
        self.deadline = time.monotonic() + DEADLINE_S
        self._closed = False
        home = os.path.join(self.tmp, "home")
        for sub in ("config", "cache", "data", "state"):
            os.makedirs(os.path.join(home, sub))
        self.file = os.path.join(self.tmp, "buf.txt")
        with open(self.file, "w", encoding="utf-8") as fh:
            fh.write(buffer_text)
        env = {
            k: v
            for k, v in os.environ.items()
            if k
            not in ("DISPLAY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "DBUS_SESSION_BUS_ADDRESS")
        }
        env.update(
            {
                "HOME": home,
                "XDG_CONFIG_HOME": os.path.join(home, "config"),
                "XDG_CACHE_HOME": os.path.join(home, "cache"),
                "XDG_DATA_HOME": os.path.join(home, "data"),
                "XDG_STATE_HOME": os.path.join(home, "state"),
                "XDG_RUNTIME_DIR": harness_runtime_dir,  # the canonical resolver == h.socket_path
                "TERM": "xterm",
                "VT_JOURNEY_SOCKET": socket_path,
                "VT_JOURNEY_RESULTS": self.results_path,
                "VT_JOURNEY_CMD": self.cmd_path,
                "VT_JOURNEY_LUA": os.path.abspath(LUA_DIR),
            }
        )
        atexit.register(self.close)
        self._prev_sigterm = None
        if threading.main_thread() is threading.current_thread():  # a SIGTERM'd run must still reap
            self._prev_sigterm = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGTERM, lambda *_: (self.close(), os._exit(1)))
        self.pid, self.fd = pty.fork()
        if self.pid == 0:  # child: session leader (pty.fork) — killpg reaches the whole editor
            nvim = shutil.which("nvim")
            os.execve(
                nvim,
                [
                    nvim,
                    "-u", "NONE",
                    "-i", "NONE",
                    "-n",
                    "-c", f"luafile {os.path.abspath(DRIVER)}",
                    "-c", f"lua vim.api.nvim_win_set_cursor(0, {{1, {caret_col}}})",
                    "-c", "startinsert",
                    self.file,
                ],
                env,
            )

    # --- bounded PTY I/O (handshake only — NEVER parsed as evidence) -------------------

    def pump(self) -> None:
        """Read available bytes (bounded ring), answering nvim's terminal queries."""
        if time.monotonic() > self.deadline:
            raise TimeoutError("nvim PTY deadline exceeded (60 s watchdog)")
        while True:
            r, _, _ = select.select([self.fd], [], [], 0.2)
            if not r:
                return
            try:
                chunk = os.read(self.fd, 65536)
            except OSError:
                return
            if not chunk:
                return
            self.ring += chunk
            if len(self.ring) > RING_CAP:
                del self.ring[: len(self.ring) - RING_CAP]
            if not self.da_answered and b"\x1b[c" in self.ring:
                os.write(self.fd, b"\x1b[?1;2c")  # primary DA reply
                self.da_answered = True
                self.ring.clear()
            elif b"\x1b[6n" in self.ring:
                os.write(self.fd, b"\x1b[1;1R")  # CPR reply
                self.ring.clear()

    def wait_da(self, timeout: float = 15.0) -> None:
        end = time.monotonic() + timeout
        while not self.da_answered:  # noqa: SIM110 — bounded predicate loop
            if time.monotonic() > end:
                raise TimeoutError("nvim never sent its terminal query")
            self.pump()

    def type_keys(self, text: str) -> None:
        for ch in text:
            os.write(self.fd, ch.encode())
            time.sleep(KEY_GAP_S)
            self.pump()

    # --- the driver's JSON (THE evidence — never screen scraping) ----------------------

    def results(self) -> dict:
        try:
            with open(self.results_path, encoding="utf-8") as fh:
                return json.loads(fh.read() or "{}")
        except (OSError, ValueError):
            return {}

    def cmd(self, name: str) -> None:
        self._nonce += 1
        with open(self._cmd_tmp, "w", encoding="utf-8") as fh:
            fh.write(f"{name}:{self._nonce}")
        os.replace(self._cmd_tmp, self.cmd_path)  # atomic: the driver never reads a torn command

    def wait_step(self, name: str, timeout: float = 15.0) -> dict:
        """Wait for the driver to EXECUTE the named command (step + a fresh seq > last seen)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.pump()
            data = self.results()
            if data.get("step") == name and data.get("seq", 0) > self._last_seq:
                self._last_seq = data["seq"]
                return data
            time.sleep(POLL_S)
        raise TimeoutError(f"driver never reported step {name!r}; last={self.results()}")

    def fresh_snap(self, timeout: float = 15.0) -> dict:
        self.cmd("snap")
        return self.wait_step("snap", timeout)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._prev_sigterm is not None:
            signal.signal(signal.SIGTERM, self._prev_sigterm)
            self._prev_sigterm = None
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
        if self.pid:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(self.pid, sig)
                except ProcessLookupError:
                    pass
                if sig == signal.SIGTERM:
                    time.sleep(0.3)
            try:
                os.waitpid(self.pid, 0)
            except ChildProcessError:
                pass
            self.pid = None
        shutil.rmtree(self.tmp, ignore_errors=True)


def _wait_until(fn, timeout: float, nv: NvimPty) -> bool:
    """Bounded predicate wait (drains the PTY while polling); never a bare sleep."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        nv.pump()
        if fn():
            return True
        time.sleep(POLL_S)
    return False


def _step(nv: NvimPty, h, name: str, pred, timeout: float = 15.0) -> dict:
    """Driver command → its snapshot → gate on the daemon stage → one pump turn → fresh snap."""
    nv.cmd(name)
    snap = nv.wait_step(name, timeout)
    assert snap.get("ok") is True, f"driver step {name!r} failed: {snap}"
    assert h.wait_for_native_state(pred, timeout), (
        f"daemon never reached the gate after {name!r} (stage={h.owner_stage()!r})"
    )
    h.pump_tick()
    return nv.fresh_snap(timeout)


def test_neovim_pty_production_stack_journey():
    from tests.native_editor_harness import NativeEditorHarness

    assert shutil.which("nvim"), "nvim absent"
    buffer_text = PREFIX + "tail\n"
    caret_col = len(PREFIX)  # 0-based byte col, before "tail" (PREFIX is pure ASCII)
    expected2 = PREFIX + UNICODE_FINAL + " tail"
    expected3 = PREFIX + UNICODE_FINAL + " " + DRAIN_TEXT + " tail"
    expected5 = PREFIX + UNICODE_FINAL + " " + DRAIN_TEXT + " xtail"
    nv = None
    with NativeEditorHarness() as h:
        try:
            nv = NvimPty(h.runtime_dir, h.socket_path, buffer_text, caret_col)
            nv.wait_da()
            time.sleep(1.0)  # the ONE bounded settle: the TUI must finish booting + startinsert
            nv.pump()
            assert nv.wait_step("ready", 20.0), "the in-editor driver never booted"

            # 1. Seeded Start → listening; the over-budget seed APPLIES via the REAL tokenizer.
            s = _step(nv, h, "start", "listening", 30.0)
            assert _wait_until(lambda: nv.results().get("listening") is not None, 15, nv), nv.results()
            s = nv.fresh_snap()
            assert s["listening"]["seeded"] is True, s.get("listening")
            sid1 = s["client"]["id"]
            assert sid1, s.get("client")
            assert s["buf"]["mode"] == "i" and s["buf"]["line"] == PREFIX + "tail", s.get("buf")
            base_tick = s["buf"]["tick"]

            # 2. Unicode final → byte-exact splice at the caret, Insert intact, ONE undoable edit.
            _begin_utterance(h, 1)
            h.deliver_final(1, UNICODE_FINAL)
            h.finish_utterance()
            assert _wait_until(lambda: nv.results().get("buf", {}).get("line") == expected2, 15, nv), nv.results()
            h.pump_tick()
            s = nv.fresh_snap()
            assert s["buf"]["line"] == expected2, s.get("buf")
            assert s["buf"]["caret"]["col"] == len((PREFIX + UNICODE_FINAL + " ").encode("utf-8")), s.get("buf")
            assert s["buf"]["mode"] == "i" and s["buf"]["tick"] == base_tick + 1, s.get("buf")
            assert [o["text"] for o in s["offers"]] == [UNICODE_FINAL], s.get("offers")

            # 3. Stop with an utterance in flight → the drain final splices + ACKs, ended(stopped).
            _begin_utterance(h, 2)
            s = _step(nv, h, "stop", "draining")
            ev_n, off_n = len(s["events"]), len(s["offers"])
            h.deliver_final(2, DRAIN_TEXT)
            h.finish_utterance()
            assert _wait_until(lambda: nv.results().get("buf", {}).get("line") == expected3, 15, nv), nv.results()
            assert h.wait_for_native_state("ended", 15.0)
            h.pump_tick()
            s = nv.fresh_snap()
            assert s["buf"]["line"] == expected3 and s["buf"]["tick"] == base_tick + 2, s.get("buf")
            delta = [tuple(e) for e in s["events"][ev_n:]]
            assert ("end", "stopped", False) in delta, delta
            assert not any(e[0] == "loss" for e in delta), f"healthy drain must not lose: {delta}"

            # 4. Cancel with an utterance in flight → discarded (buffer untouched), zero offers.
            line_before, tick_before = s["buf"]["line"], s["buf"]["tick"]
            s = _step(nv, h, "start", "listening", 30.0)
            sid3 = s["client"]["id"]
            ev_n, off_n = len(s["events"]), len(s["offers"])
            _begin_utterance(h, 3)
            s = _step(nv, h, "cancel", lambda st: st in ("draining", "ended"))
            h.deliver_final(3, CANCEL_TEXT)
            h.finish_utterance()
            assert h.wait_for_native_state("ended", 15.0)
            h.pump_tick()
            s = nv.fresh_snap()
            assert s["buf"]["line"] == line_before and s["buf"]["tick"] == tick_before, s.get("buf")
            assert s["offers"][off_n:] == [], s["offers"][off_n:]
            delta = [tuple(e) for e in s["events"][ev_n:]]
            assert any(e[0] == "end" and e[1] == "cancelled" for e in delta), delta
            rec = h.recover(sid3)
            assert rec.get("ok") is False and rec.get("error") == "not_found", rec

            # 5. REAL keystroke during in-flight speech → revoke BEFORE the final; recovery-only drain.
            s = _step(nv, h, "start", "listening", 30.0)
            sid5 = s["client"]["id"]
            ev_n, off_n, warn_n = len(s["events"]), len(s["offers"]), len(s["warns"])
            _begin_utterance(h, 4)
            nv.type_keys("x")  # the invalidating edit — REAL bytes, never an action call
            assert h.wait_for_native_state("draining", 15.0), f"loss never reached the daemon: {h.owner_stage()!r}"
            h.pump_tick()  # hermetic_ci: through a pump turn BEFORE releasing the loss final
            h.deliver_final(4, LOSS_DRAIN_TEXT)
            h.finish_utterance()
            assert h.wait_for_native_state("ended", 15.0)
            h.pump_tick()
            assert _wait_until(lambda: nv.results().get("buf", {}).get("line") == expected5, 15, nv), (
                f"buf={nv.results().get('buf')} offers={nv.results().get('offers')} "
                f"events={nv.results().get('events')} warns={nv.results().get('warns')}"
            )
            s = nv.fresh_snap()
            assert s["buf"]["line"] == expected5, s.get("buf")  # exactly the user edit remains
            assert s["buf"]["tick"] == base_tick + 3, s.get("buf")  # splice, splice, x — no drain splice
            assert s["offers"][off_n:] == [], s["offers"][off_n:]  # the drain final NEVER offered
            delta = [tuple(e) for e in s["events"][ev_n:]]
            assert ("end", "target_lost", True) in delta, delta
            assert s["warns"][warn_n:] == [_loss_warn(sid5)], s["warns"][warn_n:]
            rec = h.recover(sid5)
            assert rec.get("ok") is True, rec
            assert rec.get("text") == LOSS_DRAIN_TEXT, rec  # the EXACT drain text
            # tripwires untouched: zero generic typing; the cue toasts are the only notify surface
            assert h.backend.calls == [], h.backend.calls
            assert all(t in CUE_TOASTS for t in h.fb.toasts), h.fb.toasts
        finally:
            if nv is not None:
                nv.close()

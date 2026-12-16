"""tests/test_native_editor_journeys.py — production-stack editor journeys (PRD §4.8.1 B/C; T10c).

REAL: a Neovim 0.12.6 TUI on a fresh PTY, the SHIPPED Lua adapter (setup/start/stop/cancel over an
isolated package.path), the PRODUCTION VoiceTypingDaemon + ControlServer on the canonical socket, and
the REAL tokenizer for the over-budget seed prime (tests/native_editor_harness.py, P1.M3.T1.S1).
FAKED (fixture): ASR/audio (host seams), desktop notifications (`fb.toasts` cue recorder), generic
typing (the backend tripwire raises). BOUNDARY: finals arrive through the fixture's production
`on_final` relay + run-loop drain tail; the ONE invalidating edit is a REAL keystroke typed into the
PTY (never an action call).

Pi leg (P1.M3.T1.S3) — the SHIPPED TypeScript client over the real wire:
`node integrations/pi/test/journey-driver.ts` mounts a controlled MockEditor
subclass behind the REAL TargetGuard and calls the shipped `runVoiceAction` from
session.ts — the REAL NativeSessionClient + node:net transport + applySplice +
REAL timers, socket resolved by the production `xdgControlSocketPath()` (never
`setVoiceIoForTest`; `index.ts`/`editor.ts` never imported) — against the SAME
production daemon. Select:
  VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client
Without VT_PI_NET=1 or without node this case SKIPS (never fails). Finals arrive
through the fixture's production on_final relay (no microphone); the invalidating
edit is a user-style mutation through the guard's production hook order. Bounds:
JSON-lines IPC with a 64 KiB line cap + bounded queues, 10 s per request, a 60 s
journey deadline + driver watchdog → SIGKILL of the process group; teardown on
every path. This qualifies the Pi CLIENT against the daemon — not the Pi/Pi-Bolt
TUI binaries (those stay with the PTY suites below).

Select:  VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim
Without VT_NVIM_PTY=1 or without nvim the case SKIPS (ordinary unit runs stay green); CI makes it
mandatory and asserts the pinned Neovim version. Bounds: nvim watchdog 60 s → SIGKILL of the process
group; PTY reads via select (0.2 s) into a ≤64 KiB ring (handshake only, never evidence); the driver's
results file polled every 50 ms; every wait is a predicate + a pump turn, never a long sleep. Teardown
on every path (finally + atexit + SIGTERM).
"""
from __future__ import annotations

import atexit
import collections
import json
import os
import pty
import queue
import select
import shutil
import signal
import subprocess
import tempfile
import threading
import time

import pytest

pytestmark = [
    pytest.mark.native_editor,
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


@pytest.mark.skipif(os.environ.get("VT_NVIM_PTY") != "1", reason="set VT_NVIM_PTY=1 to run the PTY journey")
@pytest.mark.skipif(shutil.which("nvim") is None, reason="nvim binary absent")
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


# -------------------------------------------------------------------------
# Round-004 BUG-001 journey: the PINNED Neovim 0.12 two-process editor structure
# is what the focus router and `voicectl hotkey` must model. One real editor =
# a foreground TUI `nvim` + a setsid'ed `nvim --embed` core CHILD (the core
# publishes the client socket); the round-003 ambiguity fix counted nvim
# PROCESSES and refused exactly ONE editor as "ambiguous focus: several nvim
# processes share this window". resolve() now counts EDITORS.
# NO daemon: the Normal-mode hotkey RPC refuses BEFORE any daemon contact
# (Insert-only gate), and the private XDG_RUNTIME_DIR keeps the operator's
# sockets out of scope. Bounds: socket barrier 30 s, every read via select,
# killpg SIGTERM→SIGKILL teardown on every path (atexit + finally).
# -------------------------------------------------------------------------


@pytest.mark.skipif(os.environ.get("VT_NVIM_PTY") != "1", reason="set VT_NVIM_PTY=1 to run the PTY journey")
@pytest.mark.skipif(shutil.which("nvim") is None, reason="nvim binary absent")
def test_neovim_hotkey_focus_journey(monkeypatch):
    """One real 0.12 editor under ONE window pid resolves to 'nvim' (the core's socket),
    the RPC reaches the editor, and `voicectl hotkey` never says 'ambiguous focus'."""
    from voice_typing import ctl, focus

    tmp = tempfile.mkdtemp(prefix="vt-nvim-hotkey.", dir="/tmp")
    runtime = os.path.join(tmp, "xdg-runtime")
    os.makedirs(os.path.join(runtime, "voice-typing", "nvim"), exist_ok=True)
    home = os.path.join(tmp, "home")
    os.makedirs(home)
    plugin_root = os.path.abspath(os.path.join(HERE, "..", "integrations", "neovim"))

    # Pin the binary: this journey models the pinned 0.12 structure only.
    ver = subprocess.run([shutil.which("nvim"), "--version"], capture_output=True,
                         text=True, timeout=10).stdout
    assert "NVIM v0.12" in ver, ver.splitlines()[:1]

    env = {
        "HOME": home,
        "XDG_CONFIG_HOME": os.path.join(home, "config"),
        "XDG_CACHE_HOME": os.path.join(home, "cache"),
        "XDG_DATA_HOME": os.path.join(home, "data"),
        "XDG_STATE_HOME": os.path.join(home, "state"),
        "XDG_RUNTIME_DIR": runtime,  # private: the operator's daemon sockets stay out of scope
        "PATH": "/usr/bin:/bin",
        "TERM": "xterm-256color",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }
    # The way a terminal emulator runs an editor: the "window" bash STAYS as a process and
    # nvim is its child (a lone command would be exec'd in place — keep bash distinct).
    inner = (
        "nvim --clean -u NONE -i NONE -n"
        f" -c 'set rtp+={plugin_root}'"
        " -c 'lua require(\"voice_typing\").setup{}'"
        " -c 'sleep 120'; sleep 120"
    )
    pid, fd = pty.fork()
    if pid == 0:  # child: session leader on the pty — killpg reaches the whole tree
        try:
            os.chdir(tmp)
            os.environ.clear()
            os.environ.update(env)
            os.execvp("bash", ["bash", "--noprofile", "--norc", "-c", inner])
        except Exception:
            os._exit(127)
    assert pid > 0  # parent: the child never returns from exec (or _exit(127) above)

    ring = bytearray()
    da_answered = False

    def pump(timeout=0.2):
        """Bounded PTY drain; answer the terminal queries nvim makes at boot."""
        nonlocal ring, da_answered
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            left = max(0.01, deadline - time.monotonic())
            r, _, _ = select.select([fd], [], [], min(0.1, left))
            if not r:
                continue
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                return False
            if not chunk:
                return False
            ring += chunk
            if len(ring) > RING_CAP:
                del ring[:-RING_CAP]
            if not da_answered and b"\x1b[c" in ring:
                os.write(fd, b"\x1b[?1;2c")  # Device Attributes reply
                da_answered = True
            if b"\x1b[6n" in ring:
                os.write(fd, b"\x1b[1;1R")  # cursor-position report
        return True

    closed = False

    def close():
        nonlocal closed
        if closed:
            return
        closed = True
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(pid, sig)
            except OSError:
                break
            if sig == signal.SIGTERM:
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    try:
                        w, _ = os.waitpid(pid, os.WNOHANG)
                        if w == pid:
                            break
                    except ChildProcessError:
                        break
                    time.sleep(0.05)
        try:
            os.waitpid(pid, 0)
        except (ChildProcessError, OSError):
            pass
        try:
            os.close(fd)
        except OSError:
            pass
        shutil.rmtree(tmp, ignore_errors=True)

    atexit.register(close)
    try:
        # Barrier: the plugin's setup() publishes the `--embed` core's socket (0.12 structure).
        sock_dir = os.path.join(runtime, "voice-typing", "nvim")
        deadline = time.monotonic() + 30.0
        sockets = []
        while time.monotonic() < deadline and not sockets:
            pump(0.3)
            try:
                sockets = [n for n in os.listdir(sock_dir) if n.endswith(".sock")]
            except OSError:
                pass
        assert sockets, "the plugin never published a socket (nvim never booted?)"

        # The pinned 0.12.6 structure: EXACTLY two `nvim` comms under the window pid — the
        # foreground TUI and the setsid'ed `nvim --embed` core (core's ppid IS the TUI);
        # the socket belongs to the CORE. This is the process model the router must count
        # as ONE editor (round-004 BUG-001).
        nvims = []
        for p in sorted(focus.descendants(pid)):
            try:
                if focus._proc_comm_tty(p)[0].startswith("nvim"):
                    nvims.append(p)
            except OSError:
                continue
        assert len(nvims) == 2, f"0.12 runs one editor as two nvim processes; got {nvims}"
        embeds = [p for p in nvims if "--embed" in (focus._proc_cmdline(p) or [])]
        assert len(embeds) == 1, f"exactly one --embed core expected; got {nvims}"
        core = embeds[0]
        tui = next(p for p in nvims if p != core)
        assert focus._ppid(core) == tui, "the --embed core must be a child of the TUI"
        assert focus._ppid(tui) == pid, "the TUI must descend from the window pid"
        assert {int(n[:-5]) for n in sockets} == {core}, "the client socket belongs to the core"

        # resolve() counts EDITORS: one 0.12 editor → 'nvim' (the core's socket), NOT the
        # round-003 'ambiguous' refusal. Bare terminal: no tmux clients, window fed in.
        monkeypatch.setenv("XDG_RUNTIME_DIR", runtime)
        monkeypatch.setattr(focus, "focused_window", lambda: {"pid": pid, "class": "vt-journey"})
        monkeypatch.setattr(focus, "tmux_clients", lambda: [])
        surface = focus.resolve()
        assert surface.kind == "nvim", surface  # was 'ambiguous' at HEAD (round-003 regression)
        assert surface.nvim is not None and surface.nvim["pid"] == core

        # The RPC reaches the editor: Normal-mode hotkey() refuses VISIBLY (Insert-only,
        # PRD §4.8.1 D) — the documented refusal PROVES the connection landed.
        expr = "luaeval('require(\"voice_typing\").hotkey()')"
        reply = focus.nvim_call(surface.nvim, expr)
        # --remote-expr returns the string raw (no JSON quoting): the Insert-only refusal
        # of a Normal-mode editor — the documented refusal PROVES the connection landed.
        assert reply == "refused: unsupported_mode", reply

        # And `voicectl hotkey` end to end: the editor's reply — never the
        # 'ambiguous focus' error the round-003 process count produced for ONE editor.
        assert ctl._hotkey_nvim() == reply
    finally:
        close()


# -------------------------------------------------------------------------
# Pi leg (P1.M3.T1.S3) — the real session.ts + node:net client vs the production
# daemon. REAL: session.ts / NativeSessionClient / connectNativeSocket (node:net),
# TargetGuard, applySplice, real timers, the socket resolved by the production
# xdgControlSocketPath(). CONTROLLED: the editor object + the notify sink (inside
# the driver). The driver runs in its own process group with a private env; every
# IPC read/write is deadline-bounded.
# -------------------------------------------------------------------------

PI_DRIVER = os.path.join(HERE, "..", "integrations", "pi", "test", "journey-driver.ts")
PI_DEADLINE_S = 60.0          # journey deadline (the driver's own watchdog exits 75 past it)
PI_LINE_CAP = 64 * 1024       # stdout line / partial-buffer cap
PI_STDERR_RING = 16 * 1024    # stderr drains into a bounded ring, never blocks the child
PI_SCRATCH_PREFIX = "vt-pi."
# session.ts TARGET_LOST_END (P1.M1.T4.S2), verbatim — the recovery-only end line the
# REAL client shows when the guard observes a user edit:
PI_TARGET_LOST_END = (
    "voice-typing: dictation ended (target_lost) — the draft or caret changed, "
    "so dictation stopped here; start dictation again to continue."
)


def _ack_settled(h, timeout: float = 3.0) -> bool:
    """The fixture acceptance's 'applied ACK accepted' state, daemon-side: the offered
    final was applied by the REAL client, its `applied` ACK crossed the wire and
    settled (outstanding cleared, nothing pending). Bounded poll — a miss is a
    finding, never a retry (the client ACKs within 5 s or revokes with ack:timeout)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        q = h.d._native_queue
        if q is not None and q.outstanding is None and q.pending_count == 0:
            return True
        time.sleep(0.02)
    return False


class PiNetDriver:
    """Bounded JSON-lines driver for integrations/pi/test/journey-driver.ts (own
    process group, private env: no desktop bus, XDG_RUNTIME_DIR at the harness
    runtime dir so the REAL resolver finds the production socket, private HOME).
    stdout lines (≤ PI_LINE_CAP) land on a bounded queue; stderr drains into a
    16 KiB ring; request()/wait_event() are monotonic-deadline bounded; the journey
    deadline turns any overrun into a closed driver + a failed assert — never a
    hang. Teardown on every path: quit → stdin EOF → TERM → KILL → reap + scrub."""

    def __init__(self, h, draft: str, caret_col: int):
        self.tmp = tempfile.mkdtemp(prefix=PI_SCRATCH_PREFIX, dir="/tmp")  # private HOME
        self.events = collections.deque(maxlen=2000)
        self._q = queue.Queue(maxsize=1000)
        self._partial = bytearray()
        self._err = bytearray()
        self._tag = 0
        self._cursor = 0   # journal index: what wait_event has already consumed
        self.error = None
        self.deadline = time.monotonic() + PI_DEADLINE_S
        env = {k: v for k, v in os.environ.items() if k not in (
            "DISPLAY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE",
            "DBUS_SESSION_BUS_ADDRESS")}
        home = os.path.join(self.tmp, "home")
        os.makedirs(home, exist_ok=True)
        env.update({
            "XDG_RUNTIME_DIR": h.runtime_dir,      # → xdgControlSocketPath() == h.socket_path
            "HOME": home,
            "VT_JOURNEY_SOCKET": h.socket_path,    # EXPECTATION the driver asserts at boot
            "VT_JOURNEY_DRAFT": draft,
            "VT_JOURNEY_CARET": str(caret_col),
        })
        self.proc = subprocess.Popen(  # noqa: S603 — fixed argv, private env, own group
            ["node", os.path.abspath(PI_DRIVER)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True, env=env,
            cwd=os.path.abspath(os.path.join(HERE, "..", "integrations", "pi")),
        )
        h.register_child(self.proc)   # the harness reaps it too if the test died first
        atexit.register(self.close)
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _alive(self):
        proc = self.proc
        return proc if proc is not None and proc.poll() is None else None

    # -- bounded readers ------------------------------------------------------

    def _read_stdout(self) -> None:
        try:
            while True:
                proc = self.proc
                if proc is None:
                    return
                chunk = proc.stdout.read1(65536)
                if not chunk:
                    return
                self._partial += chunk
                while True:
                    nl = self._partial.find(b"\n")
                    if nl < 0:
                        break
                    line = bytes(self._partial[:nl])
                    del self._partial[: nl + 1]
                    self._dispatch_line(line)
                if len(self._partial) > PI_LINE_CAP:
                    self.error = f"stdout partial line exceeds {PI_LINE_CAP} bytes"
                    self.close()
                    return
        except Exception as exc:  # a dead reader must surface, never hang the waiters
            self.error = f"stdout reader died: {exc!r}"

    def _dispatch_line(self, line: bytes) -> None:
        if len(line) > PI_LINE_CAP:
            self.error = "driver line exceeds the 64 KiB cap"
            return
        if not line.strip():
            return
        try:
            obj = json.loads(line.decode("utf-8"))
        except Exception as exc:
            self.error = f"undecodable driver line: {exc!r}"
            return
        try:
            self._q.put_nowait(obj)
        except queue.Full:
            self.error = "driver event queue overflow"

    def _read_stderr(self) -> None:
        try:
            while True:
                proc = self.proc
                if proc is None:
                    return
                chunk = proc.stderr.read1(4096)
                if not chunk:
                    return
                self._err.extend(chunk)
                del self._err[:-PI_STDERR_RING]
        except Exception:
            pass

    def stderr_text(self) -> str:
        return bytes(self._err).decode("utf-8", "replace")

    # -- bounded request/response + event waits --------------------------------

    def _budget(self, where: str) -> None:
        if time.monotonic() > self.deadline:
            self.close()
            raise AssertionError(
                f"journey deadline ({PI_DEADLINE_S}s) spent at {where}; "
                f"stderr={self.stderr_text()!r} error={self.error!r}")

    def request(self, op: str, args: dict | None = None, timeout: float = 10.0) -> dict:
        """One JSON line in; wait for the response with the same tag (monotonic
        deadline). Events seen meanwhile are appended to self.events."""
        self._budget(f"op {op!r}")
        self._tag += 1
        tag = self._tag
        frame = {"tag": tag, "op": op}
        if args is not None:
            frame["args"] = args
        proc = self._alive()
        if proc is None:
            raise AssertionError(
                f"driver not alive before {op!r} (rc={self.proc.returncode if self.proc else 'closed'}); "
                f"stderr={self.stderr_text()!r} error={self.error!r}")
        end = time.monotonic() + timeout
        try:
            proc.stdin.write((json.dumps(frame) + "\n").encode("utf-8"))
            proc.stdin.flush()
        except Exception as exc:
            self.close()
            raise AssertionError(
                f"driver stdin write failed during {op!r}: {exc!r}; "
                f"stderr={self.stderr_text()!r}") from exc
        while True:
            remaining = end - time.monotonic()
            if remaining <= 0:
                self.close()
                raise AssertionError(
                    f"driver never answered {op!r} (tag {tag}) within {timeout}s; "
                    f"stderr={self.stderr_text()!r} error={self.error!r}")
            try:
                obj = self._q.get(timeout=min(remaining, 0.2))
            except queue.Empty:
                if self._alive() is None:
                    self.close()
                    raise AssertionError(
                        f"driver exited early during {op!r} "
                        f"(rc={self.proc.returncode if self.proc else 'closed'}); "
                        f"stderr={self.stderr_text()!r} error={self.error!r}")
                continue
            if obj.get("tag") == tag and "ok" in obj:
                if obj.get("ok") is not True:
                    raise AssertionError(f"driver op {op!r} failed: {obj}")
                return obj
            self.events.append(obj)

    def wait_event(self, pred, timeout: float = 10.0) -> dict:
        """Bounded predicate wait over the driver's event stream, SEQUENTIALLY: only
        events not yet consumed by an earlier wait are considered (each wait
        consumes everything it scans — a phase's event is matched at most once).
        Everything seen stays in self.events for the journal asserts."""
        self._budget("wait_event")
        end = time.monotonic() + timeout
        while True:
            events = list(self.events)
            while self._cursor < len(events):
                e = events[self._cursor]
                self._cursor += 1
                if pred(e):
                    return e
            remaining = end - time.monotonic()
            if remaining <= 0:
                raise AssertionError(
                    f"driver event never arrived within {timeout}s; "
                    f"backlog={list(self.events)[-40:]} stderr={self.stderr_text()!r} "
                    f"error={self.error!r}")
            try:
                obj = self._q.get(timeout=min(remaining, 0.2))
            except queue.Empty:
                if self._alive() is None:
                    raise AssertionError(
                        f"driver exited early while waiting for an event "
                        f"(rc={self.proc.returncode if self.proc else 'closed'}); "
                        f"stderr={self.stderr_text()!r} error={self.error!r}")
                continue
            self.events.append(obj)

    def notifies(self) -> list:
        return [(e["level"], e["msg"]) for e in self.events if e.get("event") == "notify"]

    # -- teardown on every path --------------------------------------------------

    def close(self) -> None:
        proc = getattr(self, "proc", None)
        if proc is None:
            return
        self.proc = None  # idempotent: atexit + finally + reader threads all call this
        try:
            if proc.poll() is None:
                try:
                    proc.stdin.write((json.dumps({"tag": 0, "op": "quit"}) + "\n").encode())
                    proc.stdin.flush()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=2)
                except Exception:
                    pass
            if proc.poll() is None:
                try:
                    proc.stdin.close()
                except Exception:
                    pass
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                time.sleep(0.5)
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except Exception:
                    pass
            shutil.rmtree(self.tmp, ignore_errors=True)


@pytest.mark.skipif(os.environ.get("VT_PI_NET") != "1", reason="set VT_PI_NET=1 to run the Pi production-stack journey")
@pytest.mark.skipif(shutil.which("node") is None, reason="node binary absent")
def test_pi_net_client_production_stack_journey():
    """The five-phase production-stack journey over the REAL wire (PRD §4.8.1 B-C,
    acceptance #14): seeded Start → byte-exact Unicode splice with a verified ACK →
    Stop mid-utterance delivers the drained final → Cancel discards it (recover →
    not_found) → a user-style draft mutation observed by the REAL guard ends
    target_lost with the ID-keyed recovery path and `editor-recover` returning the
    exact drain words. Tripwires: zero generic typing/desktop calls throughout."""
    from tests.native_editor_harness import NativeEditorHarness, _find_tokenizer

    expected2 = PREFIX + UNICODE_FINAL + " tail"                      # §C right pad before "tail"
    caret2 = len(PREFIX) + len(UNICODE_FINAL) + 1                     # end of payload (incl. the pad)
    expected3 = PREFIX + UNICODE_FINAL + " " + DRAIN_TEXT + " tail"
    expected5 = PREFIX + UNICODE_FINAL + " " + DRAIN_TEXT + " xtail"  # user "x" only — no drain splice
    pi = None
    with NativeEditorHarness() as h:
        if _find_tokenizer() is None:  # S1's seeded-skip idiom; never a failure
            pytest.skip("cached tokenizer.json absent — seeded mode unavailable")
        try:
            pi = PiNetDriver(h, PREFIX + "tail", len(PREFIX))
            ready = pi.wait_event(lambda e: e.get("event") == "ready", 10.0)
            assert ready["socket"] == h.socket_path and ready["node"].startswith("v24."), ready

            # 1. Seeded Start → listening; the over-budget seed APPLIES via the REAL tokenizer.
            r = pi.request("start")
            assert r["ok"] and r["sent"] is True and r["id"], r
            assert r["notify"] == "voice-typing: starting dictation…", r
            sid1 = r["id"]
            assert h.wait_for_native_state("listening", 15.0), h.owner_stage()
            pi.wait_event(
                lambda e: e.get("msg") == "voice-typing: listening — context seeded from the editor",
                10.0)
            h.pump_tick()
            s = pi.request("snap")
            assert s["client"] == {"id": sid1, "state": "listening"}, s
            assert s["inserts"] == 0 and s["renders"] == 0, s

            # 2. Unicode final → byte-exact splice at the caret, verified ACK, ONE insert.
            _begin_utterance(h, 1)
            h.deliver_final(1, UNICODE_FINAL)
            ins = pi.wait_event(lambda e: e.get("event") == "insert", 10.0)
            assert ins["text"] == UNICODE_FINAL + " ", ins  # the payload incl. the §C right pad
            assert ins["colBefore"] == len(PREFIX) and ins["colAfter"] == caret2, ins
            assert _ack_settled(h), "the verified-edit ACK never settled daemon-side"
            h.finish_utterance()
            s = pi.request("snap")
            assert s["draft"] == [expected2] and s["caret"] == {"line": 0, "col": caret2}, s
            assert s["inserts"] == 1 and s["renders"] >= 1, s
            assert s["client"] == {"id": sid1, "state": "listening"}, s  # un-ACKed ⇒ ack:timeout loss
            assert h.backend.calls == [], h.backend.calls
            assert all(t in CUE_TOASTS for t in h.fb.toasts), h.fb.toasts

            # 3. Stop with an utterance in flight → the drained final is delivered +
            #    ACKed BEFORE the run-loop tail (else `ended` races the ACK on the wire).
            _begin_utterance(h, 2)
            r = pi.request("stop")
            assert r["ok"] and r["sent"] is True, r
            assert h.wait_for_native_state(lambda st: st in ("draining", "finishing"), 15.0), h.owner_stage()
            h.deliver_final(2, DRAIN_TEXT)
            ins = pi.wait_event(lambda e: e.get("event") == "insert", 10.0)
            assert ins["text"] == DRAIN_TEXT + " ", ins
            assert _ack_settled(h), "the drained final's ACK never settled before the tail"
            h.finish_utterance()
            assert h.wait_for_native_state("ended", 15.0), h.owner_stage()
            h.pump_tick()
            pi.wait_event(lambda e: e.get("msg") == "voice-typing: dictation ended (stopped).", 10.0)
            s = pi.request("snap")
            assert s["draft"] == [expected3] and s["inserts"] == 2, s

            # 4. Cancel with an utterance in flight → discarded: no offer, no insert,
            #    `editor-recover` → not_found.
            r = pi.request("start")
            assert r["ok"] and r["sent"] is True and r["id"] not in ("", sid1), r
            sid3 = r["id"]
            assert h.wait_for_native_state("listening", 15.0), h.owner_stage()
            h.pump_tick()
            _begin_utterance(h, 3)
            r = pi.request("cancel")
            assert r["ok"] and r["sent"] is True, r
            assert h.wait_for_native_state(lambda st: st in ("draining", "ended"), 15.0), h.owner_stage()
            h.deliver_final(3, CANCEL_TEXT)  # the late final MUST drop
            h.finish_utterance()
            assert h.wait_for_native_state("ended", 15.0), h.owner_stage()
            h.pump_tick()
            pi.wait_event(
                lambda e: e.get("msg", "").startswith("voice-typing: dictation ended (cancelled)"),
                10.0)
            s = pi.request("snap")
            assert s["draft"] == [expected3] and s["inserts"] == 2, s
            rec = h.recover(sid3)
            assert rec.get("ok") is False and rec.get("error") == "not_found", rec
            assert CANCEL_TEXT not in [e.get("text") for e in pi.events if e.get("event") == "insert"], pi.events

            # 5. USER-style draft mutation through the REAL guard → recovery-only drain.
            r = pi.request("start")
            assert r["ok"] and r["sent"] is True and r["id"] != sid3, r
            sid5 = r["id"]
            assert h.wait_for_native_state("listening", 15.0), h.owner_stage()
            h.pump_tick()
            _begin_utterance(h, 4)
            m = pi.request("mutate", {"text": "x"})
            assert m["guard"] is not None and m["guard"]["live"] is False and m["guard"]["reason"], m
            assert h.wait_for_native_state(lambda st: st in ("draining", "finishing"), 15.0), (
                f"loss never reached the daemon: {h.owner_stage()!r}")
            h.pump_tick()  # hermetic_ci: through a pump turn BEFORE releasing the loss final
            h.deliver_final(4, LOSS_DRAIN_TEXT)
            h.finish_utterance()
            assert h.wait_for_native_state("ended", 15.0), h.owner_stage()
            h.pump_tick()
            w = pi.wait_event(
                lambda e: e.get("event") == "notify" and "dictation ended (target_lost)" in e.get("msg", ""),
                10.0)
            assert w["level"] == "warning", w
            assert w["msg"] == PI_TARGET_LOST_END + f" Unconfirmed text: `voicectl recover {sid5}`.", w
            s = pi.request("snap")
            assert s["draft"] == [expected5] and s["inserts"] == 2, s  # user edit only; drain final NEVER inserted
            rec = h.recover(sid5)
            assert rec.get("ok") is True and rec.get("text") == LOSS_DRAIN_TEXT, rec
            notes = pi.notifies()
            assert sum("dictation ended (target_lost)" in msg for _, msg in notes) == 1, notes
            assert not [msg for _, msg in notes if msg.startswith("voice-typing: dictation stopped (")], notes
            assert not [msg for _, msg in notes if "no pinned target" in msg], notes
            assert [lvl for lvl, _msg in notes if lvl == "warning"] == ["warning"], notes
            assert h.backend.calls == [], h.backend.calls
            assert all(t in CUE_TOASTS for t in h.fb.toasts), h.fb.toasts
        finally:
            if pi is not None:
                pi.close()

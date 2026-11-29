"""native_editor_harness — the bounded private production-control test fixture (BUGFIX-002/P1.M3.T1.S1).

QUALIFIES THE PRODUCTION STACK against real editor clients (P1.M3.T1.S2: real Neovim on a
PTY; P1.M3.T1.S3: the real Pi client over node:net): the real `VoiceTypingDaemon` owner
pump + the real `ControlServer` listening on the CANONICAL
`$XDG_RUNTIME_DIR/voice-typing/control.sock` inside a private short 0700 runtime dir, so
both production clients resolve it with no override.

THE HONEST TEST BOUNDARY (hermetic_ci.md — name it, keep it): the daemon's `run()` loop
is NEVER started; the REAL owner pump runs for real. The harness drives exactly two
production seams that production gets from the recorder/run-loop threads:
  - the reader seam:  `deliver_final()` → the production `d.on_final(text)` route;
  - the run-loop tail: `finish_utterance()` → `_text_returned(d)`
    (=_text_in_flight.clear(); _complete_drain(); _flush_native_end()).
Everything ASR/audio/desktop/typing is faked and SCOPED: the typing tripwire is the
backend object (`HarnessBackend` — records lengths, raises on any generic injection),
the desktop tripwire is the fake feedback's notify recorder (`fb.toasts` — never spawns),
and HOME/`XDG_RUNTIME_DIR`/desktop vars are isolated for the context and restored on
exit. `subprocess` is deliberately NOT patched — consumers launch real editors on
purpose; register such children with `register_child()` so `close()` reaps them
(TERM → KILL). No foreground daemon, no model import, no live socket, no mic/CUDA.

API (all waits strictly bounded — no bare sleeps anywhere):
  with NativeEditorHarness() as h:
      c = h.start_session(sid, context="")       # editor-start → starting → listening
      h.begin_utterance(7)                       # in-flight state + host boundary/relay
      h.deliver_final(7, "hello")                # production on_final relay
      frame = c.expect()                         # {"event":"final","seq":1,...}
      c.send({"cmd":"applied","id":sid,"seq":1}) # the verified-edit ACK
      h.finish_utterance()                       # the run-loop tail (text() returned)
      h.stop(sid)                                # → finishing → ended(stopped)
  h.wait_for_native_state("draining")  -> bool   # bounded, pump-aware stage poll
  h.advance(seconds)                             # fires due fake-clock native timers
  h.pump_tick()                                  # yield until the pump advances state
  h.recover(sid) -> dict                         # editor-recover over a NEW control client
  h.register_child(proc) / h.children            # child bookkeeping for close() to reap

Seeded starts use the REAL offline tokenizer on a warmed `PromptedExecutor` stub (no
model load, no CUDA): an ~400-word seed APPLIES with tokens ≤ 223 (the BUG-001 path).
If the cached tokenizer.json is absent, `h.host.tokenizer_available` is False and the
seeded tests SKIP (never error).

Run: cd /home/dustin/projects/voice-typing
     timeout 300 .venv/bin/python -m pytest tests/test_native_editor_harness.py -q
"""

from __future__ import annotations

import glob
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import uuid
from collections import deque
from dataclasses import dataclass
from pathlib import Path

# Sibling-test imports work under pytest's rootdir insertion AND under a plain
# `import tests.native_editor_harness` from the repo root (namespace package).
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import test_daemon as td  # noqa: E402  (repo convention: sibling-fake imports)
import test_native_lifecycle as tnl  # noqa: E402
import test_native_socket as tns  # noqa: E402
from conftest import hermetic_cfg  # noqa: E402
from voice_typing import daemon as vtd  # noqa: E402
from voice_typing.prompt_engine import PromptedExecutor  # noqa: E402
from voice_typing.recorder_host import _CaptureBoundary  # noqa: E402

_DESKTOP_VARS = ("WAYLAND_DISPLAY", "DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE")
_ENV_KEYS = ("XDG_RUNTIME_DIR", "HOME") + _DESKTOP_VARS
_SOCKET_SUBPATH = os.path.join("voice-typing", "control.sock")
_TOKENIZER_GLOB = os.path.join(
    str(Path.home()), ".cache", "huggingface", "hub",
    "models--Systran--faster-whisper-small.en", "snapshots", "*", "tokenizer.json",
)
_OWNER_PUMP_PREFIX = "owner-pump"


class HarnessTeardownError(RuntimeError):
    """Raised AFTER cleanup completes when teardown guarantees were violated."""


def _find_tokenizer() -> str | None:
    """The cached small.en tokenizer.json (real offline tokenizer; NO model download)."""
    try:
        from tokenizers import Tokenizer  # noqa: F401 — importability is part of availability
    except Exception:  # noqa: BLE001 — a missing package is "unavailable", never a crash
        return None
    hits = sorted(glob.glob(_TOKENIZER_GLOB))
    return hits[0] if hits else None


@dataclass
class HarnessConfig:
    """Bounded budgets: every wait in the harness carries one of these."""

    start_timeout: float = 10.0   # the editor-start → listening handshake (fake host: ms)
    state_timeout: float = 3.0    # default wait_for_native_state budget
    log_ring_size: int = 500      # captured log lines max — counts/codes only, never text
    join_timeout: float = 5.0     # close()'s owner-pump thread-join budget


class _BoundedLogRing(logging.Handler):
    """A capped in-memory record ring (privacy: the daemon logs counts/codes, not text)."""

    def __init__(self, capacity: int) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: deque[str] = deque(maxlen=capacity)
        self.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.records.append(self.format(record))
        except Exception:  # noqa: BLE001 — a logging failure must never break a journey
            pass


class HarnessBackend(tnl._NoBackend):
    """The SCOPED typing tripwire: any generic-injection attempt is recorded (LENGTHS only —
    never the text, the seed is dictation) and raised so the daemon's fail path sees it."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, int]] = []

    def type_text(self, text: str) -> None:
        self.calls.append(("type_text", len(text)))
        raise AssertionError("tripwire: generic type_text reached the harness backend")

    def press_backspace(self, n: int) -> None:
        self.calls.append(("press_backspace", n))
        raise AssertionError("tripwire: generic press_backspace reached the harness backend")


class HarnessHost(tnl._BHost):
    """_BHost + the CONFIRMING seeded-prime channel: the REAL prompt fit on a warmed
    `PromptedExecutor` stub (real offline tokenizer, `max_length=448` → budget 223) — the
    genuine BUG-001 over-budget path with NO model load (warmup() is never called).
    Records booleans/counts only — never the seed text (mirrors _PrimeHost)."""

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.primed_seeds: list[bool] = []       # booleans only: was a (non-None) seed primed
        self.last_prime_tokens: int | None = None
        self._executor: PromptedExecutor | None = None
        self._tokenizer_path = _find_tokenizer()

    @property
    def tokenizer_available(self) -> bool:
        return self._tokenizer_path is not None

    def _seed_executor(self) -> PromptedExecutor:
        if self._executor is None:
            from tokenizers import Tokenizer  # deferred: only the seeded path needs it

            # The ctor stores strings only (warmup() owns model construction — never called):
            # the "model" is a stub carrying the REAL raw HF tokenizer, exactly the
            # test_prompt_engine._WarmModel precedent / BUG-001 repro.
            ex = PromptedExecutor("small.en", "cuda", "float16")
            ex._model = types.SimpleNamespace(
                hf_tokenizer=Tokenizer.from_file(self._tokenizer_path), max_length=448
            )
            self._executor = ex
        return self._executor

    def prime_prompt(self, seed, timeout=1.0):
        self.primed_seeds.append(seed is not None)
        if not seed:
            return types.SimpleNamespace(state="clear", tokens=None)
        result = self._seed_executor().install_initial_prompt(seed)
        self.last_prime_tokens = getattr(result, "tokens", None)  # a count, never text
        return result  # .state is a str-Enum ("applied"/"unconfirmed") — the daemon reads the word


class NativeEditorHarness:
    """Context-managed production stack with bounded orchestration (see module docstring).

    Attributes after __enter__: `runtime_dir`, `socket_path`, `d` (daemon), `srv`,
    `fb` (fake feedback; `.toasts` is the desktop tripwire), `backend` (HarnessBackend),
    `fc`/`mt` (the fake native clock/timers), `host` (the HarnessHost after first start),
    `log_ring` (bounded captured lines). Never patches `subprocess` module-wide.
    """

    cfg: HarnessConfig

    runtime_dir: str | None = None
    socket_path: str | None = None
    d: object = None
    srv: object = None
    fb: object = None
    backend: HarnessBackend | None = None
    host: HarnessHost | None = None
    fc: object = None
    mt: object = None
    log_ring: _BoundedLogRing | None = None
    last_listening: dict | None = None

    def __init__(self, cfg: HarnessConfig | None = None) -> None:
        self.cfg = cfg or HarnessConfig()
        self.runtime_dir = None
        self.socket_path = None
        self.d = None
        self.srv = None
        self.fb = None
        self.backend = None
        self.host = None
        self.fc = None
        self.mt = None
        self.log_ring = None
        self.last_listening = None
        self._clients: list = []
        self._by_sid: dict[str, object] = {}
        self._children: list = []
        self._env_saved: dict[str, str | None] = {}
        self._prev_log_level: int | None = None
        self._closed = False

    # --- lifecycle -----------------------------------------------------------

    def __enter__(self) -> "NativeEditorHarness":
        self._open()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.close()  # a teardown violation REPLACES a body exception — teardown is the deliverable
        return False

    def _open(self) -> None:
        # Private, SHORT, 0700 runtime dir: the canonical socket must fit sun_path (108).
        rt = tempfile.mkdtemp(prefix="vt-")
        os.chmod(rt, 0o700)
        self.runtime_dir = rt
        self.socket_path = os.path.join(rt, _SOCKET_SUBPATH)
        os.mkdir(os.path.dirname(self.socket_path), 0o700)
        assert len(self.socket_path.encode("utf-8")) < 108, "socket path too long for sun_path"

        # Isolate env for everything the daemon code sees; restored in close().
        self._env_saved = {k: os.environ.get(k) for k in _ENV_KEYS}
        os.environ["XDG_RUNTIME_DIR"] = rt
        home = os.path.join(rt, "home")
        os.makedirs(home, exist_ok=True)
        os.environ["HOME"] = home
        for k in _DESKTOP_VARS:
            os.environ.pop(k, None)
        # The production resolver must agree — this IS the canonical path (no overrides).
        assert vtd._default_control_socket_path() == self.socket_path

        cfg = hermetic_cfg()  # duck_mode='off'; private state file
        self.fb = td._DaemonFakeFeedback()
        self.backend = HarnessBackend()
        self.d = vtd.VoiceTypingDaemon(
            cfg,
            self.fb,
            backend=self.backend,
            host_factory=lambda *a, **k: HarnessHost(*a, **k),
            mic_prober=td._ok_probe,
        )
        self.fc = tnl.FakeClock()
        self.mt = tnl.ManualTimers()
        self.d._native_clock = self.fc.now
        self.d._native_timers = self.mt  # ACK/settle deadlines fire only via advance()

        self.srv = vtd.ControlServer(self.d, socket_path=self.socket_path, accept_timeout=0.05)
        self.srv.start()

        # Bounded log capture on the daemon's logger (restored in close()).
        self.log_ring = _BoundedLogRing(self.cfg.log_ring_size)
        vlog = logging.getLogger("voice_typing")
        self._prev_log_level = vlog.level
        if not vlog.isEnabledFor(logging.INFO):
            vlog.setLevel(logging.INFO)
        vlog.addHandler(self.log_ring)

    def close(self) -> None:
        """Idempotent `finally` teardown; raises HarnessTeardownError AFTER cleanup if any
        guarantee was violated (socket gone, threads joined, children reaped, env restored)."""
        if self._closed:
            return
        self._closed = True
        problems: list[str] = []

        # 1. intentional children first (an editor may hold the socket open)
        for proc in list(self._children):
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
            except Exception as exc:  # noqa: BLE001 — a dead child must not block teardown
                problems.append(f"child reap: {exc!r}")
        self._children.clear()

        # 2. complete any pending harness-driven drain FIRST (production gets this from
        #    the run loop's text()-return tail): a session stopped mid-utterance arms the
        #    REAL 5 s drain watchdog — releasing the tail here makes teardown deterministic
        #    instead of racing it. The tail is a no-op when no drain was armed.
        if self.d is not None and self.d._text_in_flight.is_set():
            try:
                tnl._text_returned(self.d)
            except Exception as exc:  # noqa: BLE001 — teardown proceeds regardless
                problems.append(f"drain tail: {exc!r}")

        # 3. the server + its owner sessions/pumps
        if self.srv is not None:
            try:
                self.srv.stop()
            except Exception as exc:  # noqa: BLE001
                problems.append(f"srv.stop: {exc!r}")
        sessions = getattr(self.srv, "_sessions", {}) if self.srv is not None else {}
        if sessions and not tns._until(lambda: len(sessions) == 0, timeout=5.0):
            problems.append(f"owner sessions survived: {len(sessions)}")

        deadline = time.monotonic() + self.cfg.join_timeout
        me = threading.current_thread()
        for t in threading.enumerate():
            if t.name.startswith(_OWNER_PUMP_PREFIX) and t is not me:
                t.join(max(0.05, deadline - time.monotonic()))
        survivors = [t.name for t in threading.enumerate()
                     if t.name.startswith(_OWNER_PUMP_PREFIX) and t is not me]
        if survivors:
            problems.append(f"owner-pump threads survived: {survivors}")

        # 4. scratch: socket + runtime dir; disarm any surviving drain watchdog (a REAL
        #    wall-clock Timer the driven tail above may not have cancelled)
        if self.d is not None:
            timer = getattr(self.d, "_drain_timer", None)
            if timer is not None:
                timer.cancel()
        if self.runtime_dir:
            shutil.rmtree(self.runtime_dir, ignore_errors=True)
            if os.path.exists(self.runtime_dir):
                problems.append(f"runtime dir survived: {self.runtime_dir}")

        # 5. env + logging restore
        for k, v in self._env_saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if self.log_ring is not None:
            vlog = logging.getLogger("voice_typing")
            vlog.removeHandler(self.log_ring)
            if self._prev_log_level is not None:
                vlog.setLevel(self._prev_log_level)

        if problems:
            raise HarnessTeardownError("; ".join(problems))

    # --- bounded orchestration API ------------------------------------------

    def start_session(self, sid: str | None = None, context: str = ""):
        """Reserve the native session over the REAL wire: editor-start → `starting` →
        `listening` (bounded). Returns the session `Client` (send `applied`/`stop` on it)."""
        sid = sid or str(uuid.uuid4())
        c = tns.Client(self.socket_path)
        c.send({"cmd": "editor-start", "version": 1, "id": sid, "context": context})
        starting = c.recv(timeout=self.cfg.start_timeout)
        if not (isinstance(starting, dict) and starting.get("event") == "starting"):
            c.close()
            raise AssertionError(f"expected starting, got {starting!r}")
        listening = c.expect(timeout=self.cfg.start_timeout)
        if not (isinstance(listening, dict) and listening.get("event") == "listening"):
            c.close()
            raise AssertionError(f"expected listening, got {listening!r}")
        self._by_sid[sid] = c
        self.last_listening = listening
        return c

    def owner_stage(self) -> str | None:
        """The live native reservation's stage name (None before the first reservation)."""
        r = self.d._native
        stage = getattr(r, "stage", None) if r is not None else None
        return getattr(stage, "value", None)

    def wait_for_native_state(self, pred, timeout: float | None = None) -> bool:
        """Bounded, pump-aware poll: `pred` takes the stage name (or pass a stage string);
        returns False when the budget is spent — NEVER blocks past its timeout."""
        if isinstance(pred, str):
            wanted = pred
            pred = lambda stage: stage == wanted  # noqa: E731
        return tns._until(lambda: pred(self.owner_stage()),
                          timeout if timeout is not None else self.cfg.state_timeout)

    def pump_tick(self, timeout: float = 1.0) -> bool:
        """Yield until the REAL owner pump advances observable state (stage/queue/offer)
        or the budget is spent — the bounded 'wait through one pump iteration'."""
        def snap():
            q = self.d._native_queue
            queue = None if q is None else (q.pending_count, q.outstanding is not None, q.revoked)
            return (self.owner_stage(), queue)

        before = snap()
        return tns._until(lambda: snap() != before, timeout)

    def begin_utterance(self, uid: int) -> None:
        """Put an utterance IN FLIGHT (production: run() inside recorder.text()) and pin
        its capture boundary + relay identity (the drain snapshot / final verdict read these)."""
        self.d._text_in_flight.set()
        host = self.d._host
        host.capture_boundary = _CaptureBoundary(3, 1, 1, uid)
        host.relay_event = tnl._ev(uid)

    def deliver_final(self, uid: int, text: str) -> None:
        """The PRODUCTION reader seam: what the host's reader thread calls on a final."""
        self.d.on_final(text)

    def finish_utterance(self) -> None:
        """The run-loop tail for a returning text(): release the in-flight flag, complete
        the (possibly armed) drain, flush the native end. Deliver the drain final FIRST."""
        tnl._text_returned(self.d)

    def advance(self, seconds: float) -> None:
        """Move the fake native clock and fire every due timer once (deadlines are DRIVEN)."""
        self.fc.advance(seconds)
        tns._fire_due(self.mt, self.fc)

    # --- owner commands ------------------------------------------------------

    def _owner(self, sid: str):
        c = self._by_sid.get(sid)
        if c is None:
            raise KeyError(f"no live session client for {sid!r}; call start_session first")
        return c

    def stop(self, sid: str) -> None:
        self._owner(sid).send({"cmd": "stop", "id": sid})

    def cancel(self, sid: str) -> None:
        self._owner(sid).send({"cmd": "cancel", "id": sid})

    def lost(self, sid: str, reason: str = "target_lost") -> None:
        self._owner(sid).send({"cmd": "lost", "id": sid})

    # --- recovery ------------------------------------------------------------

    def recover(self, sid: str | None = None) -> dict:
        """`editor-recover` over a NEW real control client (owner-only, non-consuming)."""
        c = tns.Client(self.socket_path)
        try:
            frame = {"cmd": "editor-recover"}
            if sid is not None:
                frame["id"] = sid
            c.send(frame)
            reply = c.recv(timeout=self.cfg.state_timeout)
            return reply if isinstance(reply, dict) else {}
        finally:
            c.close()

    # --- children (intentional editor launches; NO global Popen patch anywhere) ---

    def register_child(self, proc: subprocess.Popen) -> subprocess.Popen:
        """Book a journey's child process so close() reaps it (TERM → KILL)."""
        self._children.append(proc)
        return proc

    @property
    def children(self) -> list:
        return list(self._children)

"""Unit tests for voice_typing.typing_backends (PRD §4.3 — typing-backend test harness).

Pure-Python, subprocess.run MOCKED: no display, no ydotoold, NO real keystrokes. Run:
    cd /home/dustin/projects/voice-typing
    .venv/bin/python -m pytest tests/test_typing_backends.py -v

subprocess.run is monkeypatched for every test via the `recorder` fixture, so each call
is captured (argv + kwargs) and never reaches the OS. This is the test harness for
typing_backends.py (P1.M3.T1.S1): it pins the three PRD §4.3 command lists (wtype /
ydotool --key-delay 2 / null no-op) and the wtype->ydotool auto-fallback
contract (PRD §4.3 + §8 risk "wtype fails on some window") before the daemon
(P1.M4.T1.S2) is wired.

Written FIRST (TDD) — RED until voice_typing/typing_backends.py (P1.M3.T1.S1) lands.
"""
from __future__ import annotations

import logging
import subprocess
import time

import pytest

from voice_typing import focus
from voice_typing import typing_backends as tb_mod
from voice_typing.config import OutputConfig, VoiceTypingConfig
from voice_typing.typing_backends import (
    NullBackend,
    TmuxBackend,
    TypingBackend,
    WtypeBackend,
    YdotoolBackend,
    _WtypeWithFallback,
    _inject_timeout,
    make_backend,
)


# ---------------------------------------------------------------------------
# subprocess.run recorder — captures EVERY call; never sends real keystrokes.
#
# typing_backends does `import subprocess` and calls `subprocess.run(...)`, so
# patching the `run` attribute on the `subprocess` module is what every backend
# sees (same module object regardless of importer). monkeypatch restores the real
# subprocess.run after each test — no leakage between tests.
# ---------------------------------------------------------------------------


# P1.M1.T1.S3 (BUG-001): any argv[0] in _MEDIA_TRANSPORTS reaching this file's recorder is BY
# DEFINITION a leaked media call (BUG-001's order-dependent busctl pollution). The recorder
# trips loudly on it; the wtype victim tests below additionally scan the ledger (a leaked
# worker swallows in-thread raises, so the tripwire alone is not the guard — two layers).
_MEDIA_TRANSPORTS = ("busctl", "wpctl")


class _Recorder:
    """Records subprocess.run(argv, **kwargs) calls and never touches the OS.

    By default each call returns CompletedProcess(returncode=0) (success under
    check=True). Configure failures with raise_on(argv[0], exc): the first element
    of argv selects the behavior ("wtype" / "ydotool").
    """

    def __init__(self) -> None:
        self.calls: list[tuple[tuple[str, ...], dict[str, object]]] = []
        self._raises: dict[str, BaseException] = {}

    def raise_on(self, cmd0: str, exc: BaseException) -> None:
        """Make every call whose argv[0] == cmd0 raise `exc`."""
        self._raises[cmd0] = exc

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake_run(argv, **kwargs):
            self.calls.append((tuple(argv), dict(kwargs)))
            if argv and argv[0] in _MEDIA_TRANSPORTS:
                # Recorded FIRST (above), then raised: a raise swallowed inside a leaked
                # worker thread still leaves ledger evidence for the victims' ledger scan.
                raise AssertionError(
                    f"media transport {argv[0]!r} invoked in a typing-backend test "
                    "(BUG-001 leak — the fix is isolation, never filtering)"
                )
            exc = self._raises.get(argv[0])
            if exc is not None:
                raise exc
            return subprocess.CompletedProcess(args=list(argv), returncode=0)

        monkeypatch.setattr(subprocess, "run", fake_run)

    @property
    def argvs(self) -> list[tuple[str, ...]]:
        """Just the argv tuples, in call order."""
        return [argv for argv, _kw in self.calls]


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    """subprocess.run is mocked for the WHOLE test; no real keystroke is ever sent."""
    rec = _Recorder()
    rec.install(monkeypatch)
    return rec


# ---------------------------------------------------------------------------
# WtypeBackend — exact argv ["wtype","--",text] (PRD §4.3)
# ---------------------------------------------------------------------------


def test_wtype_invokes_exact_argv(recorder):
    WtypeBackend().type_text("hello world")
    assert recorder.argvs == [("wtype", "-d", "12", "--", "hello world")]
    assert not any(a[0] in ("busctl", "wpctl") for a in recorder.argvs)  # zero media leaks (S3/BUG-001)


def test_wtype_passes_check_true(recorder):
    # check=True turns nonzero exit into CalledProcessError -> the fallback can catch it.
    WtypeBackend().type_text("hi")
    assert recorder.calls[0][1].get("check") is True
    assert not any(a[0] in ("busctl", "wpctl") for a in recorder.argvs)  # zero media leaks (S3/BUG-001)


def test_wtype_text_starting_with_dash_stays_literal(recorder):
    # `--` keeps "-5 degrees" positional (not parsed as an option) — PRD §4.3.
    WtypeBackend().type_text("-5 degrees")
    assert recorder.argvs == [("wtype", "-d", "12", "--", "-5 degrees")]


def test_wtype_never_appends_newline_or_space(recorder):
    # Backends type EXACTLY `text`; the trailing space is the daemon's job.
    WtypeBackend().type_text("Hello")
    assert recorder.argvs[0][-1] == "Hello"  # no "\n", no extra " "


# ---------------------------------------------------------------------------
# YdotoolBackend — argv includes ["type","--key-delay", "12","--",text] (PRD §4.3; Rev 3d pacing)
# ---------------------------------------------------------------------------


def test_ydotool_uses_key_delay_2(recorder):
    YdotoolBackend().type_text("hi")
    assert recorder.argvs[0][:4] == ("ydotool", "type", "--key-delay", "12")


def test_ydotool_invokes_exact_argv(recorder):
    YdotoolBackend().type_text("hello")
    assert recorder.argvs[0] == (
        "ydotool",
        "type",
        "--key-delay", "12",
        "--",
        "hello",
    )


def test_ydotool_passes_check_true(recorder):
    YdotoolBackend().type_text("hi")
    assert recorder.calls[0][1].get("check") is True


# ---------------------------------------------------------------------------
# NullBackend — types nothing (headless E2E verifies finals via state.json)
# ---------------------------------------------------------------------------


def test_null_backend_spawns_no_subprocess(recorder):
    # The null backend must not touch the OS at all — the E2E relies on that so a
    # headless run never types into the developer's focused window.
    NullBackend().type_text("hi")
    assert recorder.argvs == []


# ---------------------------------------------------------------------------
# TypingBackend ABC — abstract, uninstantiable (PRD §4.3 interface)
# ---------------------------------------------------------------------------


def test_typing_backend_is_abstract():
    with pytest.raises(TypeError):
        TypingBackend()


def test_concrete_backends_are_typing_backends():
    assert isinstance(WtypeBackend(), TypingBackend)
    assert isinstance(YdotoolBackend(), TypingBackend)
    assert isinstance(NullBackend(), TypingBackend)


# ---------------------------------------------------------------------------
# make_backend — factory dispatch on cfg.backend (PRD §4.3)
# ---------------------------------------------------------------------------


def test_make_backend_wtype_returns_fallback_wrapper():
    b = make_backend(OutputConfig(backend="wtype"))
    assert isinstance(b, _WtypeWithFallback)
    # S1 designed _primary/_fallback as testable injection points.
    assert isinstance(b._primary, WtypeBackend)
    assert isinstance(b._fallback, YdotoolBackend)


def test_make_backend_ydotool():
    b = make_backend(OutputConfig(backend="ydotool"))
    assert isinstance(b, YdotoolBackend)


def test_legacy_tmux_backend_loads_as_ydotool():
    """BUG-001 / PRD 'Current output scope': legacy backend="tmux" loads as "ydotool" with
    NO tmux operations (never the "auto" focus router / TmuxBackend)."""
    cfg = OutputConfig(backend="tmux")
    assert cfg.backend == "ydotool"
    assert isinstance(make_backend(cfg), YdotoolBackend)


def test_auto_tmux_paste_into_the_focused_pane_else_keystrokes(recorder, monkeypatch):
    """ONE backend value, two surfaces: a tmux client under the focused window gets ONE atomic
    paste + ONE batched BSpace into its active pane; any other window gets wtype→ydotool."""
    front = focus.TmuxFront(4009648, "main", "%12", "/dev/pts/5", "zsh", 3, 9)
    state = {"front": front}
    monkeypatch.setattr(focus, "focused_tmux", lambda: state["front"])
    monkeypatch.setattr(focus, "tmux_focus", lambda *a, **k: ("none", None))  # BUG-003: hermetic classifier
    b = make_backend(OutputConfig(backend="auto"))
    b.type_text("hello")
    b.press_backspace(2)
    assert recorder.argvs == [
        ("tmux", "load-buffer", "-"),
        ("tmux", "paste-buffer", "-d", "-t", "%12"),
        ("tmux", "send-keys", "-t", "%12", "BSpace", "BSpace"),
    ]
    assert recorder.calls[0][1]["input"] == "hello"
    state["front"] = None  # focus moved to a browser: the generic route, unchanged
    recorder.calls.clear()
    b.type_text("world")
    b.press_backspace(3)
    assert recorder.argvs == [
        ("wtype", "-d", "12", "--", "world"),
        ("wtype", "-d", "12", "-k", "Backspace", "-k", "Backspace", "-k", "Backspace"),
    ]


def test_auto_tmux_failure_falls_back_once_per_call(recorder, monkeypatch):
    monkeypatch.setattr(focus, "focused_tmux", lambda: focus.TmuxFront(1, "s", "%1", None, "zsh", 0, 0))
    recorder.raise_on("tmux", subprocess.CalledProcessError(1, "tmux"))
    b = make_backend(OutputConfig(backend="auto"))
    b.type_text("x")
    b.press_backspace(1)
    assert [argv[0] for argv in recorder.argvs] == ["tmux", "wtype", "tmux", "wtype"]


def test_auto_probe_bug_never_blocks_typing(recorder, monkeypatch):
    def boom():
        raise RuntimeError("probe")
    monkeypatch.setattr(focus, "focused_tmux", boom)
    make_backend(OutputConfig(backend="auto")).type_text("x")
    assert recorder.argvs == [("wtype", "-d", "12", "--", "x")]


def test_retired_delivery_never_reaches_backend_subprocess(recorder):
    """BUG-fix P1.M1.T1.S1: delivery="bulk-text" is retired AT THE CONFIG BOUNDARY — the
    load raises ValueError before any backend dispatch, so the argv recorder stays empty
    (no ydotool/tmux/wtype invocation, no subprocess of any kind). The stale-lab config
    fails fast with migration guidance instead of silently arming anything."""
    with pytest.raises(ValueError, match="retired"):
        VoiceTypingConfig.from_toml({"output": {"delivery": "bulk-text"}})
    assert recorder.argvs == []


def test_make_backend_null():
    b = make_backend(OutputConfig(backend="null"))
    assert isinstance(b, NullBackend)


def test_make_backend_unknown_raises_value_error():
    with pytest.raises(ValueError, match="bogus"):
        make_backend(OutputConfig(backend="bogus"))


# ---------------------------------------------------------------------------
# Auto-fallback — wtype -> ydotool on failure (PRD §4.3 + §8 risk).
# Monkeypatch subprocess.run to simulate failure (the item's required approach).
# These exercise the REAL backends end-to-end (not injected fakes).
# ---------------------------------------------------------------------------


def test_wtype_success_does_not_invoke_fallback(recorder):
    make_backend(OutputConfig(backend="wtype")).type_text("hi")
    assert len(recorder.calls) == 1
    assert recorder.argvs[0][0] == "wtype"


def test_wtype_nonzero_exit_falls_back_to_ydotool(recorder):
    # check=True converts a nonzero returncode into CalledProcessError -> caught -> fallback.
    recorder.raise_on("wtype", subprocess.CalledProcessError(1, ["wtype"]))
    make_backend(OutputConfig(backend="wtype")).type_text("hi")
    assert recorder.argvs[0] == ("wtype", "-d", "12", "--", "hi")
    assert recorder.argvs[1] == (
        "ydotool",
        "type",
        "--key-delay", "12",
        "--",
        "hi",
    )


def test_wtype_missing_binary_falls_back_to_ydotool(recorder):
    # FileNotFoundError (binary not installed) is an OSError -> caught -> fallback.
    recorder.raise_on(
        "wtype", FileNotFoundError(2, "No such file or directory", "wtype")
    )
    make_backend(OutputConfig(backend="wtype")).type_text("hi")
    assert recorder.argvs[0][0] == "wtype"
    assert recorder.argvs[1][0] == "ydotool"


def test_wtype_permission_error_also_falls_back(recorder):
    # PermissionError (binary not executable) is an OSError too -> must fall back.
    recorder.raise_on("wtype", PermissionError("wtype not executable"))
    make_backend(OutputConfig(backend="wtype")).type_text("hi")
    assert recorder.argvs[1][0] == "ydotool"


def test_fallback_fails_too_propagates(recorder):
    # If ydotool ALSO fails, the exception propagates (retry ONCE; no silent swallow).
    recorder.raise_on("wtype", subprocess.CalledProcessError(1, ["wtype"]))
    recorder.raise_on("ydotool", subprocess.CalledProcessError(1, ["ydotool"]))
    with pytest.raises(subprocess.CalledProcessError):
        make_backend(OutputConfig(backend="wtype")).type_text("hi")
    # Exactly 2 subprocess calls: primary once, fallback once.
    assert len(recorder.calls) == 2


def test_fallback_retries_exactly_once(recorder):
    # Must NOT loop / retry repeatedly on consecutive failures.
    recorder.raise_on("wtype", subprocess.CalledProcessError(1, ["wtype"]))
    recorder.raise_on("ydotool", subprocess.CalledProcessError(1, ["ydotool"]))
    with pytest.raises(subprocess.CalledProcessError):
        make_backend(OutputConfig(backend="wtype")).type_text("hi")
    assert len(recorder.calls) == 2  # never more than primary + one fallback


def test_fallback_logs_warning(recorder, caplog):
    recorder.raise_on("wtype", subprocess.CalledProcessError(1, ["wtype"]))
    with caplog.at_level(logging.WARNING, logger="voice_typing.typing_backends"):
        make_backend(OutputConfig(backend="wtype")).type_text("hi")
    assert any(
        r.levelno == logging.WARNING and "ydotool" in r.getMessage()
        for r in caplog.records
    )


# ---------------------------------------------------------------------------
# Bounded injector spawns (validation Issue 4, 2026-11-29).
#
# Unbounded, a hung wtype/ydotool (compositor not flushing, wedged ydotoold) blocked the
# recorder reader thread FOREVER while holding _SPAWN_LOCK — stalling all typing AND
# cancel(). Every spawn must therefore carry a timeout that scales with the payload.
# ---------------------------------------------------------------------------


def test_every_paced_spawn_passes_a_bounded_timeout(recorder):
    """Each backend call records a `timeout` kwarg equal to _inject_timeout(payload size)
    — the bound is always present and scales with the text/burst length."""
    be = make_backend(OutputConfig(backend="wtype"))  # wtype -> ydotool wrapper
    be.type_text("hello")  # 1 call: wtype success (recorder default) -> no fallback
    be.press_backspace(3)  # 1 call: batched wtype backspaces
    yd = YdotoolBackend()  # no client injected -> pure CLI path
    yd.type_text("hi")
    yd.press_backspace(2)
    expected = [
        _inject_timeout(5),  # wtype type "hello"
        _inject_timeout(3),  # wtype 3x Backspace
        _inject_timeout(2),  # ydotool type "hi"
        _inject_timeout(2),  # ydotool 2x backspace burst
    ]
    assert len(recorder.calls) == 4
    for (argv, kwargs), want in zip(recorder.calls, expected):
        got = kwargs.get("timeout")
        assert got is not None, f"{argv[0]} spawn carried NO timeout — unbounded injector"
        assert got == want, f"{argv[0]} timeout {got} != payload-scaled budget {want}"
        assert got > 0


def test_inject_timeout_floor_and_scaling():
    """The budget is a positive floor plus a per-char term; never negative."""
    floor = tb_mod._INJECT_TIMEOUT_FLOOR_S
    per_char = tb_mod._INJECT_TIMEOUT_PER_CHAR_S
    assert floor > 0 and per_char > 0
    assert _inject_timeout(0) == floor
    assert _inject_timeout(100) == pytest.approx(floor + 100 * per_char)
    assert _inject_timeout(-5) == floor  # defensive: never a negative timeout


def test_wtype_timeout_falls_back_to_ydotool(recorder):
    """A hung wtype (TimeoutExpired — the child already killed by subprocess.run) is a
    failed wtype: the fallback wrapper retries once via ydotool, exactly like any other
    wtype failure (validation Issue 4)."""
    recorder.raise_on("wtype", subprocess.TimeoutExpired(cmd="wtype", timeout=5.0))
    make_backend(OutputConfig(backend="wtype")).type_text("hi")
    assert recorder.argvs[0][0] == "wtype"
    assert recorder.argvs[1][0] == "ydotool"


def test_wtype_backspace_timeout_falls_back_to_ydotool(recorder):
    recorder.raise_on("wtype", subprocess.TimeoutExpired(cmd="wtype", timeout=5.0))
    make_backend(OutputConfig(backend="wtype")).press_backspace(4)
    assert recorder.argvs[0][0] == "wtype"
    assert recorder.argvs[1] == (
        "ydotool", "key", "-d", "6", "14:1", "14:0", "14:1", "14:0",
        "14:1", "14:0", "14:1", "14:0",
    )


def test_hung_injector_times_out_and_frees_the_spawn_lock(monkeypatch):
    """The REAL bound (the one real child process in this file — `sleep`, never a typing
    binary): a wedged injector is killed and TimeoutExpired unwinds OUTSIDE _SPAWN_LOCK,
    so the next spawn proceeds immediately. The pre-fix unbounded code parked here
    forever (holding the lock and the reader thread; `voicectl cancel` only returned at
    VOICECTL_TIMEOUT as "daemon wedged")."""
    # Shrink the budget so the bound is observable without a multi-second test.
    monkeypatch.setattr(tb_mod, "_INJECT_TIMEOUT_FLOOR_S", 0.05)
    monkeypatch.setattr(tb_mod, "_INJECT_TIMEOUT_PER_CHAR_S", 0.0)
    t0 = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        tb_mod._paced_run(["sleep", "30"], length=0)
    elapsed = time.monotonic() - t0
    assert elapsed < 5.0, f"the bound did not fire (elapsed {elapsed:.1f}s)"
    # The lock was released on the way out: the next spawn proceeds at once.
    tb_mod._paced_run(["true"], length=0)


# ---------------------------------------------------------------------------
# No real keystrokes — the recorder guarantees subprocess.run never runs for real.
# ---------------------------------------------------------------------------


def test_no_real_subprocess_run_during_tests(monkeypatch):
    # Sanity guard: the monkeypatch mechanism itself replaces `subprocess.run`, so a
    # stray call records instead of executing (it would otherwise type into the user's
    # FOCUSED window — a real safety hazard). Every other test uses the `recorder`
    # fixture; this one asserts the mechanism directly.
    rec = _Recorder()
    rec.install(monkeypatch)
    result = subprocess.run(["wtype", "-d", "12", "--", "x"], check=True)
    assert result.returncode == 0
    assert rec.argvs == [("wtype", "-d", "12", "--", "x")]


# ---------------------------------------------------------------------------
# Issue 5 (P1.M2.T2.S2): the THREAD SAFETY module-docstring must NOT restate the
# FALSE "The daemon serializes on_final calls, so no locking is needed" claim. It
# must name the actual serialization mechanism — VoiceTypingDaemon._on_final_lock,
# added by the sibling task P1.M2.T2.S1. Textual guard only (does not import daemon).
# ---------------------------------------------------------------------------


def test_module_docstring_names_on_final_serialization_lock():
    """Issue 5 regression guard: THREAD SAFETY note names _on_final_lock; stale false claim gone."""
    import voice_typing.typing_backends as typing_backends

    doc = typing_backends.__doc__ or ""
    assert "_on_final_lock" in doc, "THREAD SAFETY note must reference _on_final_lock"
    assert "no locking is needed" not in doc, "stale FALSE claim removed (Issue 5)"
    assert "serializes on_final calls" not in doc, "stale FALSE claim removed (Issue 5)"


# ===========================================================================
# Rev 2 P1.M1.T3.S1 — press_backspace(n): batched backspace primitive (PRD §4.2quater R2)
# (ONE subprocess per call — the <150ms/80-char budget; n<=0 is a no-op. Exact argv pins for
#  wtype (-k Backspace ×n) and ydotool (key -d 6 + 14:1/14:0 ×n); the wrapper mirrors the
#  type_text catch/WARNING/retry-once contract. All via the `recorder` fixture — no real keys.)
# ===========================================================================


def test_wtype_press_backspace_exact_argv(recorder):
    WtypeBackend().press_backspace(3)
    assert recorder.argvs == [
        ("wtype", "-d", "12", "-k", "Backspace", "-k", "Backspace", "-k", "Backspace")
    ]
    assert recorder.calls[0][1].get("check") is True


def test_ydotool_press_backspace_exact_argv(recorder):
    YdotoolBackend().press_backspace(2)
    assert recorder.argvs == [
        ("ydotool", "key", "-d", "6", "14:1", "14:0", "14:1", "14:0")
    ]
    assert recorder.calls[0][1].get("check") is True


@pytest.mark.parametrize("n", [0, -1, -5])
def test_press_backspace_nonpositive_spawns_nothing(recorder, caplog, n):
    with caplog.at_level(logging.WARNING, logger="voice_typing.typing_backends"):
        WtypeBackend().press_backspace(n)
        YdotoolBackend().press_backspace(n)
        make_backend(OutputConfig(backend="wtype")).press_backspace(n)
    assert recorder.calls == []  # no subprocess at all
    assert not any(
        "ydotool" in r.getMessage() for r in caplog.records
    )  # no spurious WARNING


# ===========================================================================
# P1.M1.T2.S3 — journal-noise regression guard (D3.1, PRD §8 known defects):
# a healthy ydotoold DATAGRAM socket must NEVER degrade to per-burst CLI spawns
# + WARNINGs (the pre-merge Errno-91 storm: 56 journal warnings/week); a single
# socket death costs exactly ONE fallback spawn + ONE warning, then heals.
# Counts-only assertions (no timing) — delta acceptance #3: tests, not scraping.
# ===========================================================================


def _dgram_server(tmp_path):
    """In-process AF_UNIX SOCK_DGRAM stand-in for ydotoold (self-contained — S3 deliberately
    does not import S1's test_ydotoold_client module). Returns (sock, received, path, stop)."""
    import socket as _s, threading as _t
    sock = _s.socket(_s.AF_UNIX, _s.SOCK_DGRAM)
    path = str(tmp_path / "ydotoold-test.sock")
    sock.bind(path)
    received: list[bytes] = []
    stop = _t.Event()

    def _drain():
        while not stop.is_set():
            try:
                data, _ = sock.recvfrom(4096)
            except OSError:
                break
            received.append(data)

    th = _t.Thread(target=_drain, daemon=True); th.start()
    return sock, received, path, stop


def test_socket_healthy_datagram_zero_cli_spawns_zero_warnings(recorder, caplog, tmp_path):
    """D3.1 regression: a healthy datagram socket routes EVERY burst over the socket —
    zero CLI spawns, zero 'falling back' warnings (pre-merge: N spawns + N warnings)."""
    from voice_typing.ydotoold_client import YdotoolClient

    sock, received, path, stop = _dgram_server(tmp_path)
    try:
        backend = YdotoolBackend(client=YdotoolClient(socket_path=path))
        with caplog.at_level(logging.WARNING, logger="voice_typing.typing_backends"):
            for _ in range(8):                       # N consecutive bursts
                backend.press_backspace(2)
        assert recorder.argvs == [], f"healthy socket spawned CLI: {recorder.argvs}"
        storms = [r for r in caplog.records if "falling back" in r.getMessage()]
        assert storms == [], f"healthy socket warned: {[r.getMessage() for r in storms]}"
        assert len(received) > 0                     # datagrams actually flowed
    finally:
        stop.set(); sock.close()


class _DyingOnceClient:
    """Socket-death double: fails the FIRST call (Errno-91 flavor) then succeeds — models the
    real client's self-heal reconnect (restart coverage: S1's test_ydotoold_client)."""

    def __init__(self):
        self.calls = 0
        self._died = False

    def press_backspace(self, n: int) -> None:
        self.calls += 1
        if not self._died:
            self._died = True
            raise RuntimeError("Protocol wrong type for socket (Errno 91)")


def test_socket_death_one_fallback_spawn_one_warning_then_heals(recorder, caplog):
    """One socket death = exactly ONE CLI fallback spawn + ONE WARNING, then the healed client
    serves the rest with zero further spawns/warnings (the no-storm property)."""
    client = _DyingOnceClient()
    backend = YdotoolBackend(client=client)
    with caplog.at_level(logging.WARNING, logger="voice_typing.typing_backends"):
        for _ in range(6):                           # N total bursts, first one dies
            backend.press_backspace(2)
    assert client.calls == 6                         # every burst routed to the client first
    assert len(recorder.argvs) == 1, f"expected exactly ONE fallback spawn: {recorder.argvs}"
    assert recorder.argvs[0][:4] == ("ydotool", "key", "-d", "6")   # the CLI fallback argv
    warns = [r for r in caplog.records if "ydotoold client failed" in r.getMessage()]
    assert len(warns) == 1, f"expected exactly ONE warning: {[r.getMessage() for r in warns]}"


def test_press_backspace_n80_is_one_invocation(recorder):
    # The budget contract (PRD §4.2quater): ~80 chars must rewind via ONE subprocess call.
    WtypeBackend().press_backspace(80)
    assert len(recorder.argvs) == 1
    assert len(recorder.argvs[0]) == 3 + 2 * 80  # "wtype" + "-d","12" + 80 × ("-k","Backspace") (Rev 3d pacing)
    assert recorder.argvs[0].count("Backspace") == 80
    YdotoolBackend().press_backspace(80)
    assert len(recorder.argvs) == 2  # one MORE call (total), still 1 each
    assert len(recorder.argvs[1]) == 4 + 2 * 80  # + "-d", "6" pair
    assert recorder.argvs[1].count("14:1") == 80 and recorder.argvs[1].count("14:0") == 80


def test_press_backspace_fallback_ordering(recorder):
    recorder.raise_on("wtype", subprocess.CalledProcessError(1, ["wtype"]))
    make_backend(OutputConfig(backend="wtype")).press_backspace(2)
    assert recorder.argvs == [
        ("wtype", "-d", "12", "-k", "Backspace", "-k", "Backspace"),
        ("ydotool", "key", "-d", "6", "14:1", "14:0", "14:1", "14:0"),
    ]  # retry exactly ONCE, correct argv each


def test_press_backspace_fallback_missing_binary_also_retries(recorder):
    recorder.raise_on("wtype", FileNotFoundError("wtype"))
    make_backend(OutputConfig(backend="wtype")).press_backspace(1)
    assert recorder.argvs[0][0] == "wtype" and recorder.argvs[1][0] == "ydotool"


def test_press_backspace_fallback_logs_warning(recorder, caplog):
    recorder.raise_on("wtype", subprocess.CalledProcessError(1, ["wtype"]))
    with caplog.at_level(logging.WARNING, logger="voice_typing.typing_backends"):
        make_backend(OutputConfig(backend="wtype")).press_backspace(1)
    assert any(
        r.levelno == logging.WARNING and "ydotool" in r.getMessage()
        for r in caplog.records
    )


def test_press_backspace_fallback_failure_propagates(recorder):
    recorder.raise_on("wtype", subprocess.CalledProcessError(1, ["wtype"]))
    recorder.raise_on("ydotool", FileNotFoundError("ydotool"))
    with pytest.raises(OSError):
        make_backend(OutputConfig(backend="wtype")).press_backspace(1)


def test_press_backspace_primary_success_no_fallback(recorder):
    make_backend(OutputConfig(backend="wtype")).press_backspace(2)
    assert len(recorder.argvs) == 1 and recorder.argvs[0][0] == "wtype"


def test_null_press_backspace_spawns_no_subprocess(recorder):
    NullBackend().press_backspace(5)
    assert recorder.calls == []


def test_press_backspace_is_abstract_on_abc():
    with pytest.raises(TypeError):
        TypingBackend()  # still abstract overall

    class _OnlyTypeText(TypingBackend):
        def type_text(self, text):
            ...

    with pytest.raises(TypeError):
        _OnlyTypeText()  # press_backspace missing -> uninstantiable (genuinely abstract)


# === BUG-003 / P1.M1.T3.S2: an ambiguous tmux target uses keystrokes, never a guessed pane ==========
_AMBIG = "tmux target ambiguous"


def _amb_backend(monkeypatch, *, seam_front, focus_state):
    """make_backend('auto') with BOTH focus seams patched: focused_tmux (pane source) + tmux_focus."""
    monkeypatch.setattr(focus, "focused_tmux", lambda: seam_front)
    monkeypatch.setattr(focus, "tmux_focus", lambda *a, **k: focus_state)
    return make_backend(OutputConfig(backend="auto"))


def test_ambiguous_tmux_target_uses_keystrokes_not_a_guessed_pane(recorder, monkeypatch):
    """Two tmux clients under ONE window pid: no load-buffer/paste-buffer/send-keys; wtype only."""
    b = _amb_backend(monkeypatch, seam_front=None, focus_state=("ambiguous", None))
    b.type_text("hello")
    b.press_backspace(4)
    assert recorder.argvs == [
        ("wtype", "-d", "12", "--", "hello"),
        ("wtype", "-d", "12", "-k", "Backspace", "-k", "Backspace", "-k", "Backspace", "-k", "Backspace"),
    ]
    assert not any(argv[0] == "tmux" for argv in recorder.argvs)


def test_ambiguous_backspace_never_sends_tmux_send_keys(recorder, monkeypatch):
    """The destructive half of BUG-003: a Rev-3 rewind must not BSpace a pane the engine never typed."""
    b = _amb_backend(monkeypatch, seam_front=None, focus_state=("ambiguous", None))
    b.press_backspace(9)
    assert recorder.argvs == [("wtype", "-d", "12") + ("-k", "Backspace",) * 9]


def test_ambiguous_warning_is_logged_once_per_transition(recorder, monkeypatch, caplog):
    state = {"s": ("ambiguous", None)}
    b = _amb_backend(monkeypatch, seam_front=None, focus_state=None)
    monkeypatch.setattr(focus, "tmux_focus", lambda *a, **k: state["s"])
    with caplog.at_level(logging.WARNING, logger="voice_typing.typing_backends"):
        b.type_text("a"); b.type_text("b"); b.type_text("c")      # 3 deltas, still ambiguous
        assert sum(_AMBIG in r.getMessage() for r in caplog.records) == 1
        state["s"] = ("none", None); b.type_text("d")               # left ambiguity: silent, re-arms
        state["s"] = ("ambiguous", None); b.type_text("e")          # ambiguous again: ONE new line
        assert sum(_AMBIG in r.getMessage() for r in caplog.records) == 2
    assert recorder.argvs == [("wtype", "-d", "12", "--", t) for t in "abcde"]


def test_none_state_is_silent(recorder, monkeypatch, caplog):
    b = _amb_backend(monkeypatch, seam_front=None, focus_state=("none", None))
    with caplog.at_level(logging.WARNING, logger="voice_typing.typing_backends"):
        b.type_text("x")
    assert recorder.argvs == [("wtype", "-d", "12", "--", "x")]
    assert not any(_AMBIG in r.getMessage() for r in caplog.records)


def test_pane_comes_from_the_seam_never_from_the_classifier(recorder, monkeypatch):
    a = focus.TmuxFront(1, "a", "%A", None, "zsh", 0, 0)
    other = focus.TmuxFront(2, "b", "%B", None, "zsh", 0, 0)
    # The classifier claims a DIFFERENT single client: the seam's front is the pane.
    b = _amb_backend(monkeypatch, seam_front=a, focus_state=("single", other))
    b.type_text("x")
    assert recorder.argvs == [("tmux", "load-buffer", "-"), ("tmux", "paste-buffer", "-d", "-t", "%A")]
    # The classifier claims 'single' but the seam says None: keystrokes, never %B.
    recorder.calls.clear()
    b = _amb_backend(monkeypatch, seam_front=None, focus_state=("single", other))
    b.type_text("y")
    assert recorder.argvs == [("wtype", "-d", "12", "--", "y")]


def test_focus_state_classifier_bug_never_blocks_typing(recorder, monkeypatch, caplog):
    def boom():
        raise RuntimeError("classifier")
    b = _amb_backend(monkeypatch, seam_front=None, focus_state=None)
    monkeypatch.setattr(focus, "tmux_focus", boom)
    with caplog.at_level(logging.WARNING, logger="voice_typing.typing_backends"):
        b.type_text("x")                     # must not raise
    assert recorder.argvs == [("wtype", "-d", "12", "--", "x")]

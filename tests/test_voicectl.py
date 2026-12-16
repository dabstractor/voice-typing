"""Unit + integration tests for voice_typing.ctl (P1.M5.T1.S1).

Three layers (research §4):
  A. format_result() — pure function fed CANNED JSON (the item's mandated TDD core); no socket.
  B. real-socket round-trip — a live daemon.ControlServer + _StubDaemon on a tmp socket; ctl.main([..])
     connects, sends, formats, returns the exit code; assert stdout (capsys).
  C. exit-2 paths — socket absent (FileNotFoundError), stale socket no listener (ConnectionRefusedError),
     XDG_RUNTIME_DIR unset (RuntimeError).

NO RealtimeSTT / NO CUDA / NO real VoiceTypingDaemon. Run:
    cd /home/dustin/projects/voice-typing
    .venv/bin/python -m pytest tests/test_voicectl.py -v
"""
from __future__ import annotations

import importlib.util
import io
import json
import socket
import subprocess
import sys
import threading
import time

import pytest

from voice_typing import ctl, daemon


# ---------------------------------------------------------------------------
# canned daemon status_snapshot (matches daemon.ControlServer._dispatch output)
# ---------------------------------------------------------------------------
_STATUS_ON = {
    "ok": True, "listening": True, "phase": "listening", "models_loaded": True, "load_error": "",
    "partial": "hello wor", "last_final": "previous sentence.",
    "uptime_s": 12.345, "device": "cuda", "compute_type": "float32",
    "mode": "lite", "model": "small.en",                 # Rev 2 13-key snapshot (P1.M1.T2.S2/S3)
    "mic_ok": True, "mic_error": "",                       # bugfix Issue 2 / P1.M1.T2.S2
}


# --- Layer A: format_result (pure; canned JSON) --------------------------------------------

def test_format_toggle_on():
    assert ctl.format_result("toggle", {**_STATUS_ON, "listening": True}) == ("listening: on", 0)


def test_format_toggle_off():
    assert ctl.format_result("toggle", {**_STATUS_ON, "listening": False}) == ("listening: off", 0)


def test_format_start_on():
    assert ctl.format_result("start", {**_STATUS_ON, "listening": True}) == ("listening: on", 0)


def test_format_stop_off():
    assert ctl.format_result("stop", {**_STATUS_ON, "listening": False}) == ("listening: off", 0)


def test_format_quit_no_listening_key():
    # quit reply is {"ok":true,"shutting_down":true} — NO listening key -> must not KeyError
    assert ctl.format_result("quit", {"ok": True, "shutting_down": True}) == ("shutting down", 0)


def test_format_status_multiline_has_partial_and_mode():
    text, code = ctl.format_result("status", _STATUS_ON)
    assert code == 0
    assert "listening: on" in text
    assert "mode: lite" in text                      # Rev 2 constant (P1.M1.T2.S2); .get default stays
    assert "phase: listening" in text                # P1.M2.T2.S1: lifecycle phase rendered
    assert "hello wor" in text                      # partial
    assert "models:" not in text                     # models line DROPPED (P1.M1.T2.S3); JSON-only now
    assert "cuda" in text and "float32" in text      # device + compute_type
    assert "12.345" in text                          # uptime


def test_lite_commands_are_rejected_as_usage_errors():
    """Rev 2 single-mode (P1.M1.T2.S3): start-lite is gone from the surface and rejected with
    exit 64 (EX_USAGE) BEFORE any socket connect. toggle-lite is ALSO absent from _COMMANDS —
    it survives only as a deprecated migration alias (validation Issue 2), remapped to
    `toggle` by main() before this check (see test_toggle_lite_alias_maps_to_toggle)."""
    assert "toggle-lite" not in ctl._COMMANDS and "start-lite" not in ctl._COMMANDS
    assert ctl.main(["start-lite"]) == 64      # usage path returns before socket resolution


def test_toggle_lite_alias_maps_to_toggle(monkeypatch):
    """validation Issue 2: pre-Rev-2 keybind wrappers (this machine's own Hyprland bind among
    them) still call `voicectl toggle-lite`. main() remaps it to `toggle` BEFORE the usage
    gate, so the stale command arms dictation instead of dying with exit 64. With the socket
    deliberately unresolvable, the remapped command proceeds to the daemon-not-running path
    (exit 2) — proving it passed the usage gate (which alone returns 64)."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert ctl._ALIASES == {"toggle-lite": "toggle"}  # the shim is exactly this one mapping
    assert ctl.main(["toggle-lite"]) == 2  # NOT 64: remapped to `toggle`, socket attempted


def test_format_status_shows_unloaded_state_and_load_error():
    # P1.M2.T2.S1: an unloaded daemon (failed/never-loaded) renders phase + (not loaded) + the load error.
    resp = {**_STATUS_ON, "phase": "unloaded", "models_loaded": False,
            "load_error": "CUDA load failed: RuntimeError('no cudnn')"}
    text, code = ctl.format_result("status", resp)
    assert code == 0
    assert "phase: unloaded" in text
    assert "load error: CUDA load failed" in text


def test_format_status_device_line_reports_residency_not_stale_cache():
    """Validation 2026-12-16 Issue 8: with models NOT loaded the device line says so
    (the config-derived cache must not read as a live model beside 'phase: unloaded');
    loaded → today's line unchanged; an OLD daemon without models_loaded keeps the
    device line (defensive default True)."""
    resp = {**_STATUS_ON, "phase": "unloaded", "models_loaded": False,
            "device": "cuda", "compute_type": "float16"}
    text, code = ctl.format_result("status", resp)
    assert code == 0
    assert "device: none (models not loaded)" in text
    assert "cuda" not in text  # the stale resolved device is NOT rendered when unloaded
    resp_on = {**_STATUS_ON, "models_loaded": True, "device": "cuda", "compute_type": "float16"}
    text, _code = ctl.format_result("status", resp_on)
    assert "device: cuda (float16)" in text
    resp_old = {k: v for k, v in resp_on.items() if k != "models_loaded"}
    text, _code = ctl.format_result("status", resp_old)
    assert "device: cuda (float16)" in text  # old daemon (no key) -> unchanged line


def test_format_status_shows_mic_ok_when_healthy():
    text, code = ctl.format_result("status", _STATUS_ON)
    assert code == 0
    assert "mic: ok" in text


def test_format_status_shows_mic_unavailable_with_error_when_broken():
    resp = {**_STATUS_ON, "mic_ok": False, "mic_error": "no PyAudio input devices available"}
    text, code = ctl.format_result("status", resp)
    assert code == 0
    assert "mic: unavailable (no PyAudio input devices available)" in text


def test_format_status_mic_defaults_healthy_when_key_absent():
    # A response missing mic_ok (old daemon) must read as healthy, never 'unavailable'.
    resp = {k: v for k, v in _STATUS_ON.items() if k not in ("mic_ok", "mic_error")}
    text, code = ctl.format_result("status", resp)
    assert code == 0 and "mic: ok" in text


# --- P1.M3.T3.S2: delivery status lines (PRD §4.2sexies R.5 surface) -----------------------


def test_format_status_delivery_line_renders_after_context_prompt():
    """Ordering pin: the delivery line lands AFTER context-prompt (before the optional
    load error) — the G3/G5 evidence harnesses grep these lines in order."""
    resp = {**_STATUS_ON, "delivery_mode": "bulk-text", "delivery_state": "active"}
    text, code = ctl.format_result("status", resp)
    assert code == 0
    assert text.index("context-prompt:") < text.index("delivery: bulk-text (active)")


def test_format_status_delivery_reason_and_op_render_when_populated():
    resp = {
        **_STATUS_ON,
        "delivery_mode": "bulk-text",
        "delivery_state": "fault",
        "delivery_reason": "op-deadline",
        "last_confirmed_op": "insert utt=3 seq=7 rev=12 +34ch 41ms",
    }
    text, code = ctl.format_result("status", resp)
    assert code == 0
    assert "delivery: bulk-text (fault)" in text
    assert "delivery reason: op-deadline" in text
    assert "delivery op: insert utt=3 seq=7 rev=12 +34ch 41ms" in text
    assert "\ndelivery reason: op-deadline\n" in "\n" + text + "\n"  # exactly one line


def test_format_status_delivery_reason_and_op_hidden_when_empty():
    """The PRD R.5 default (stream-edit, nothing wired): exactly ONE new line, and the
    reason/op lines are hidden while empty — no 'delivery reason:' noise."""
    resp = {**_STATUS_ON, "delivery_mode": "stream-edit", "delivery_state": "inactive",
            "delivery_reason": "", "last_confirmed_op": ""}
    text, code = ctl.format_result("status", resp)
    assert code == 0
    assert "delivery: stream-edit (inactive)" in text
    assert "delivery reason:" not in text
    assert "delivery op:" not in text


def test_format_status_delivery_defaults_unknown_when_keys_absent():
    """Old-daemon tolerance (the context_prompt precedent): a reply with NO delivery keys
    at all renders 'delivery: unknown (unknown)', never raises, exit 0."""
    resp = {k: v for k, v in _STATUS_ON.items() if k not in
            ("delivery_mode", "delivery_state", "delivery_reason", "last_confirmed_op")}
    text, code = ctl.format_result("status", resp)
    assert code == 0
    assert "delivery: unknown (unknown)" in text
    assert "delivery reason:" not in text and "delivery op:" not in text


def test_format_ok_false_unknown_command():
    text, code = ctl.format_result("toggle", {"ok": False, "error": "unknown command: 'x'"})
    assert code == 1 and "unknown command" in text


def test_format_ok_false_malformed_json_error():
    text, code = ctl.format_result("status", {"ok": False, "error": "malformed JSON: ..."})
    assert code == 1 and "malformed JSON" in text


def test_format_ok_false_missing_error_key_is_defensive():
    text, code = ctl.format_result("toggle", {"ok": False})
    assert code == 1 and "unknown error" in text


# --- Layer B: real-socket round-trip (live ControlServer + _StubDaemon) --------------------

class _StubDaemon:
    """Duck-type VoiceTypingDaemon for round-trip tests (mirror tests/test_control_socket.py)."""
    def __init__(self, session=None):
        self.calls = []
        self._listening = False
        self._session = session
        self.session_calls: list[bool] = []

    def toggle(self):
        self.calls.append("toggle")
        self._listening = not self._listening

    def start(self):
        self.calls.append("start")
        self._listening = True

    def stop(self):
        self.calls.append("stop")
        self._listening = False

    def cancel(self, *, keystroke_deleted_char: bool = True):
        # P1.M2.T7.S1: mirror VoiceTypingDaemon.cancel() — records the call, returns the shape.
        # The socket/CLI path passes keystroke_deleted_char=False (daemon._dispatch, BUG-004);
        # the stub must accept the same keyword-only contract the real daemon honors.
        self.calls.append("cancel")
        return {"ok": True, "listening": self._listening, **self.status_snapshot()}

    def request_shutdown(self):
        self.calls.append("quit")

    def is_listening(self):
        return self._listening

    def status_snapshot(self):
        return {**_STATUS_ON, "listening": self._listening}

    def session_reply(self, copy: bool = False):
        # P1.M6.T2.S3: mirror VoiceTypingDaemon.session_reply() — records the copy flag,
        # returns the canned shape (None -> the no-completed-session error).
        self.session_calls.append(bool(copy))
        if self._session is None:
            return {"ok": False, "error": "no completed session yet"}
        return {"ok": True, "session": dict(self._session)}

    def start_context(self, context, *, streaming=None):
        # P1.M1.T2.S5: mirror VoiceTypingDaemon.start_context() — records the wire triple,
        # returns a canned SEEDED reply (dispatch passes it through verbatim).
        self.calls.append(("start-context", context, streaming))
        self._listening = True
        return {"ok": True, "listening": True, "context_seeded": True,
                "context_tokens": 5, **self.status_snapshot()}


@pytest.fixture
def running_server(monkeypatch, tmp_path):
    """A ControlServer on a tmp socket; XDG_RUNTIME_DIR pointed at tmp_path so ctl resolves it."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    socket_path = str(tmp_path / "voice-typing" / "control.sock")
    srv = daemon.ControlServer(_StubDaemon(), socket_path=socket_path)
    srv.start()
    yield srv, socket_path
    srv.stop()


def test_main_status_round_trip_returns_zero_and_prints(capsys, running_server):
    srv, path = running_server
    code = ctl.main(["status"])
    out = capsys.readouterr().out
    assert code == 0
    assert "listening: off" in out and "mode: lite" in out
    assert "models:" not in out                     # models line dropped (P1.M1.T2.S3)


def test_main_toggle_then_status_lists_on(capsys, running_server):
    srv, path = running_server
    assert ctl.main(["toggle"]) == 0
    capsys.readouterr()
    assert ctl.main(["status"]) == 0
    assert "listening: on" in capsys.readouterr().out


def test_main_quit_returns_zero_and_says_shutting_down(capsys, running_server):
    srv, path = running_server
    code = ctl.main(["quit"])
    assert code == 0
    assert "shutting down" in capsys.readouterr().out
    assert srv._daemon.calls == ["quit"]


# --- Layer C: exit-2 paths (daemon not running) -------------------------------------------

def test_main_exit2_when_socket_absent(monkeypatch, tmp_path, capfd):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))   # path resolves but file does NOT exist
    code = ctl.main(["status"])
    err = capfd.readouterr().err
    assert code == 2 and "not running" in err


def test_main_exit2_when_stale_socket_no_listener(monkeypatch, tmp_path, capfd):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    sockdir = tmp_path / "voice-typing"
    sockdir.mkdir()
    (sockdir / "control.sock").touch()                     # stale file present, nothing listening
    code = ctl.main(["status"])
    assert code == 2 and "not running" in capfd.readouterr().err


def test_main_exit2_when_xdg_runtime_dir_unset(monkeypatch, capfd):
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    code = ctl.main(["status"])
    assert code == 2 and "not running" in capfd.readouterr().err


# --- argparse / structural ---------------------------------------------------------------

def test_main_rejects_unknown_command():
    # Unknown command is now validated in main() (not argparse), returning EX_USAGE (64)
    # so exit 2 is reserved exclusively for "daemon not running" (PRD §4.8, bugfix Issue 7).
    code = ctl.main(["frobnicate"])
    assert code == 64


def test_main_rejects_missing_command():
    # `voicectl` with no command is a usage error -> EX_USAGE (64), NOT argparse SystemExit(2).
    # Requires the positional to be nargs='?' so argparse does not raise SystemExit(2) for a
    # missing required arg (see PRP research/exit_code_matrix.md).
    code = ctl.main([])          # empty list == zero positionals (NOT None == sys.argv)
    assert code == 64


def test_ctl_module_present_and_imports_pure():
    # Import purity, ORDER-INDEPENDENT: a FRESH interpreter importing only voice_typing.ctl
    # must NOT pull in RealtimeSTT/torch/ctranslate2. Asserting in a child process means the
    # result reflects ONLY what ctl itself imports — never what earlier tests left in this
    # process's sys.modules (PRD bugfix Issue 4; defense-in-depth with P1.M2.T1.S1).
    assert importlib.util.find_spec("voice_typing.ctl") is not None
    probe = (
        "import sys, voice_typing.ctl; "
        "leaked = [m for m in ('RealtimeSTT', 'torch', 'ctranslate2') if m in sys.modules]; "
        "assert not leaked, f'voice_typing.ctl transitively imports heavy deps: {leaked}'"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, (
        "fresh interpreter importing voice_typing.ctl leaked heavy deps or failed to import:\n"
        f"--- returncode {result.returncode}\n--- stdout:\n{result.stdout}\n--- stderr:\n{result.stderr}"
    )


def test_main_returns_int(monkeypatch, tmp_path):
    # main()'s return type is the exit-code contract — it must be an int in every branch.
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))   # socket absent -> exit 2 path
    assert isinstance(ctl.main(["status"]), int)
# ===========================================================================
# P1.M2.T1.S2 — 'loading models…' hint (client-side, during the blocking first arm)
# + _dispatch ok:false on model-load failure (PRD §4.2bis). Stubs simulate T1.S1's
# contract (start() blocks on _load_recorder; _load_error set on failure) so these
# tests are hermetic — NO GPU / NO RealtimeSTT.
# ===========================================================================


class _SlowStartStubDaemon(_StubDaemon):
    """A _StubDaemon whose start() blocks briefly to simulate the ~1–3 s lazy model load."""
    def __init__(self, delay: float = 0.4):
        super().__init__()
        self._delay = delay

    def start(self):
        time.sleep(self._delay)   # simulate _load_recorder() blocking the arm (PRD §4.2bis)
        super().start()


class _FailingLoadStubDaemon(_StubDaemon):
    """Simulates T1.S1's failed-load state: start()/toggle()-arm do NOT arm + _load_error is set (§4.2bis).

    Mirrors the REAL T1.S1 contract (voice_typing/daemon.py): on an arm attempt both start() and the
    arm-branch of toggle() call _load_recorder() FIRST and, on failure, return early WITHOUT arming (the
    daemon stays not-listening, _load_error set). _StubDaemon.toggle() unconditionally flips _listening,
    which would NOT model a failed arm — so override it to suppress the arm on the not-listening branch
    (the only branch this stub is used on; it starts not-listening and never arms).
    """
    def __init__(self, error: str = "cuda init failed: no device"):
        super().__init__()
        self._load_error = error   # the attr P1.M2.T1.S1 adds on a failed _load_recorder()

    def start(self):
        self.calls.append("start")
        # load failed → arm suppressed → stays not-listening (mirrors T1.S1 start() when _load_recorder() is False)

    def toggle(self):
        # Mirror T1.S1 toggle(): a disarm (was listening) still disarms; an ARM attempt (was not listening)
        # would load → fail → stay not-listening. This stub is never armed, so any toggle is an arm attempt
        # that fails → do NOT flip _listening (the real _arm() is never reached).
        self.calls.append("toggle")
        if self._listening:
            self._listening = False   # disarm path (defensive; not used by the failing-load tests)
        # else: arm attempt with a failed load → stays not-listening (mirrors T1.S1 toggle() early-return)


def _server_for(stub, monkeypatch, tmp_path):
    """A ControlServer on a tmp socket backed by `stub` (mirrors the running_server fixture)."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    socket_path = str(tmp_path / "voice-typing" / "control.sock")
    srv = daemon.ControlServer(stub, socket_path=socket_path)
    srv.start()
    return srv, socket_path


def test_start_prints_loading_hint_when_arm_is_slow(monkeypatch, tmp_path, capsys):
    """voicectl start prints 'loading models…' to stderr when the arm blocks (PRD §4.2bis)."""
    monkeypatch.setattr(ctl, "_LOADING_HINT_DELAY", 0.02)   # fire well under the stub's 0.4 s
    srv, _socket_path = _server_for(_SlowStartStubDaemon(0.4), monkeypatch, tmp_path)
    try:
        code = ctl.main(["start"])
    finally:
        srv.stop()
    out, err = capsys.readouterr()
    assert code == 0
    assert "listening: on" in out
    assert "loading models" in err


def test_start_does_not_print_loading_hint_for_fast_arm(capsys, running_server):
    """A resident (instant) arm replies before the threshold → no hint (no flicker)."""
    code = ctl.main(["start"])
    out, err = capsys.readouterr()
    assert code == 0
    assert "listening: on" in out
    assert "loading models" not in err


def test_status_and_stop_do_not_print_loading_hint(capsys, running_server):
    """status/stop use plain send_command → never the loading-hint wrapper."""
    assert ctl.main(["status"]) == 0
    assert ctl.main(["stop"]) == 0
    _out, err = capsys.readouterr()
    assert "loading models" not in err


def test_start_load_failure_returns_ok_false_and_exit_one(monkeypatch, tmp_path, capsys):
    """A failed model load → _dispatch ok:false → voicectl 'error:' + exit 1 (PRD §4.2bis)."""
    srv, _socket_path = _server_for(_FailingLoadStubDaemon(), monkeypatch, tmp_path)
    try:
        code = ctl.main(["start"])
    finally:
        srv.stop()
    out, _err = capsys.readouterr()
    assert code == 1
    assert "error" in out and "model load failed" in out


def test_dispatch_start_returns_ok_false_with_load_error():
    """Unit: _dispatch('start') on a failed-load daemon → {'ok':False,'error':...} (the §4.2bis contract)."""
    srv = daemon.ControlServer(_FailingLoadStubDaemon(), socket_path="/tmp/unused-p1m2t1s2")
    resp = srv._dispatch(json.dumps({"cmd": "start"}))
    assert resp["ok"] is False
    assert "model load failed" in resp["error"]


def test_dispatch_toggle_arm_failure_returns_ok_false():
    """A toggle that attempts to arm + load fails → ok:false (was_listening=False path)."""
    srv = daemon.ControlServer(_FailingLoadStubDaemon(), socket_path="/tmp/unused-p1m2t1s2")
    resp = srv._dispatch(json.dumps({"cmd": "toggle"}))
    assert resp["ok"] is False and "model load failed" in resp["error"]


def test_dispatch_start_ok_true_when_no_load_error_attr():
    """The duck-typed _StubDaemon (no _load_error) → ok:true (existing-behavior guard)."""
    srv = daemon.ControlServer(_StubDaemon(), socket_path="/tmp/unused-p1m2t1s2")
    resp = srv._dispatch(json.dumps({"cmd": "start"}))
    assert resp["ok"] is True
    assert resp["listening"] is True   # _StubDaemon.start() arms
# ===========================================================================
# P1.M1.T2.S3 — help surfaces list exactly the 5 Rev 2 commands (bugfix Issue 3, inverted)
# (argparse format_help() + the module docstring must list the 5 commands matching _COMMANDS
#  + the no-arg error path — and NO stale toggle-lite/start-lite anywhere. The negative sweep
#  catches a stale epilog/docstring line the way Issue 3's positive sweep caught the missing ones.)
# ===========================================================================
def test_help_surfaces_list_all_commands():
    """Rev 2 surface (P1.M1.T2.S3; 'cancel' added by P1.M2.T7.S1; 'session' added by
    P1.M6.T2.S3; 'recover' added by P1.M1.T5.S2): exactly 12 commands in _COMMANDS,
    --help (positional help + epilog), and the module docstring — and NO stale lite entries
    anywhere (bugfix Issue 3's consistency guard, inverted for the collapse).
    """
    commands = {
        "toggle",
        "start",
        "stop",
        "status",
        "quit",
        "cancel",
        "session",
        "toggle-block",
        "start-block",  # per-session output mode (2026-11-27)
        "toggle-stream",
        "start-stream",
        "recover",  # native editor recovery read (P1.M1.T5.S2)
        "hotkey",  # the focus router's global dictation key (2026-11-30)
    }
    assert set(ctl._COMMANDS) == commands, sorted(ctl._COMMANDS)   # _COMMANDS = the source of truth
    # (1) argparse --help (format_help renders BOTH the positional help AND the epilog):
    help_text = ctl._build_parser().format_help()
    for cmd in commands:
        assert cmd in help_text, f"{cmd!r} missing from --help:\n{help_text}"
        assert cmd in ctl.__doc__, f"{cmd!r} missing from the ctl module docstring"
    # (2) negative sweep: the lite commands must be ABSENT from every help surface. (toggle-lite
    # remains a FUNCTIONAL migration alias in main() — validation Issue 2 — but is deliberately
    # undocumented: the Rev 2 surface stays the six commands above.)
    for stale in ("toggle-lite", "start-lite"):
        assert stale not in help_text, f"{stale!r} still in --help:\n{help_text}"
        assert stale not in ctl.__doc__, f"{stale!r} still in the module docstring"


def test_help_cmd_usage_line_lists_all_14_commands():
    """Validation 2026-12-16 Issue 7: the `cmd` positional's OWN help line lists ALL
    fourteen commands (the 9 core + the 4 per-session mode variants + `vocab`) — the
    variants used to appear only in the epilog prose."""
    parser = ctl._build_parser()
    cmd_action = next(a for a in parser._actions if a.dest == "cmd")
    usage_help = cmd_action.help or ""
    for name in (*ctl._COMMANDS, "vocab"):
        assert name in usage_help, f"{name!r} missing from the cmd usage line: {usage_help}"


# --- P1.M2.T7.S1: 'cancel' subcommand -------------------------------------------------------


def test_cancel_in_commands_docstring_and_epilog():
    """'cancel' is a first-class subcommand: the _COMMANDS entry, the module docstring subcommand
    block, and the --help epilog all list it."""
    assert ctl._COMMANDS == (
        "toggle", "hotkey", "start", "toggle-block", "toggle-stream", "start-block", "start-stream",
        "stop", "status", "quit", "cancel", "session", "recover",
    )
    assert "hotkey" in (ctl.__doc__ or ""), "the module docstring's subcommand block must list hotkey"
    assert "hotkey" in (ctl._build_parser().epilog or ""), "the argparse epilog must list hotkey"
    assert "cancel" in (ctl.__doc__ or ""), "the module docstring's subcommand block must list cancel"
    epilog = ctl._build_parser().epilog or ""
    assert "cancel" in epilog, "the argparse epilog must list cancel"


# --- P1.M1.T1.S4: usage baseline (troubleshooting help + no stale bulk + wedged remedy) ------


def test_help_troubleshooting_names_out_of_band_stop_and_migration():
    """P1.M1.T1.S4 (usage baseline): --help and the module docstring must tell a user whose
    control socket is nonresponsive how to stop the installed user unit OUT OF BAND
    (`systemctl --user stop voice-typing` — the supplied unit's dependable remedy; Restart=
    on-failure never overrides an explicit stop), reuse S1's actionable migration wording, and
    state that keybinds are user-owned (PRD §4.10 — nothing is shipped)."""
    help_text = ctl._build_parser().format_help()
    doc = ctl.__doc__ or ""
    for needle in (
        "systemctl --user stop voice-typing",                 # the out-of-band stop
        "journalctl --user -u voice-typing",                  # where the startup error lands
        'output.delivery="bulk-text" is retired',            # S1's wording (config.py:204-207)
        'set delivery = "stream-edit"',                      # …with BOTH actionable verbs
        "user-owned",                                        # no shipped shortcut (PRD §4.10)
    ):
        assert needle in help_text, f"{needle!r} missing from --help:\n{help_text}"
        assert needle in doc, f"{needle!r} missing from the ctl module docstring"
    # The retired delivery state machine is no longer advertised as a live status feature
    assert "mode/state, reason/op" not in doc


def test_voicectl_source_has_no_bulk_surface_beyond_migration_hint():
    """P1.M1.T1.S4: the only 'bulk' token left in ctl.py is S1's retirement phrase (the
    migration hint users must see). Mirrors S2/S3's no-bulk-surface pins on their modules."""
    import inspect

    src = inspect.getsource(ctl)
    assert src.lower().count("bulk") == src.count('output.delivery="bulk-text" is retired'), (
        "a stale bulk claim crept into ctl.py — only the migration phrase may name it"
    )


def test_wedged_timeout_names_out_of_band_stop(monkeypatch, tmp_path, capfd):
    """P1.M1.T1.S4: a socket that accepts but NEVER replies must produce the wedged ValueError
    with (a) the 'daemon wedged: no reply within' prefix kept byte-identical (existing match=
    tests/users depend on it) and (b) `systemctl --user stop voice-typing` as the remedy.
    main() routes ValueError -> stderr + exit 1; the fake server never touches a real daemon."""
    sock_dir = tmp_path / "voice-typing"
    sock_dir.mkdir()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(sock_dir / "control.sock"))
    server.listen(1)
    held: list[socket.socket] = []

    def accept_and_hold() -> None:
        conn, _ = server.accept()
        held.append(conn)  # accept, then NEVER reply

    acceptor = threading.Thread(target=accept_and_hold, daemon=True)
    acceptor.start()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))  # ctl resolves .../voice-typing/control.sock
    monkeypatch.setenv("VOICECTL_TIMEOUT", "1")           # keep the test fast
    try:
        rc = ctl.main(["status"])
    finally:
        server.close()
        for conn in held:
            conn.close()
    _, err = capfd.readouterr()
    assert rc == 1, err
    assert err.startswith("voicectl: daemon wedged: no reply within"), err  # prefix contract
    assert "systemctl --user stop voice-typing" in err, err


def test_format_cancel_renders_listening_on_and_off():
    """cancel falls through format_result's default branch: 'listening: on/off', exit 0 — no
    loading-hint wrapping (it is NOT an arm command; P1.M2.T7.S1)."""
    assert ctl.format_result("cancel", {"ok": True, "listening": True}) == ("listening: on", 0)
    assert ctl.format_result("cancel", {"ok": True, "listening": False}) == ("listening: off", 0)


def test_main_cancel_round_trip_returns_zero_and_routes(capsys, running_server):
    """'voicectl cancel' routes {cmd: cancel} over the socket and renders the listening line."""
    srv, _path = running_server
    code = ctl.main(["cancel"])
    out = capsys.readouterr().out
    assert code == 0
    assert "listening:" in out
    assert srv._daemon.calls == ["cancel"], "the cancel command must reach the daemon"


# ===========================================================================
# P1.M6.T2.S3 — `voicectl session [--copy]` (R.6 recovery surface)
# Layer A: format_result session branch (pure); Layer B: main() orchestration over the
# running_server fixture; helper tests: _copy_session_to_clipboard with a fully mocked
# subprocess (G10: no real clipboard is EVER touched in automated validation).
# ===========================================================================

_SESSION = {
    "text": "hello dictated world", "truncated": False, "finals": 3,
    "finals_dropped": 0, "tail_chars": 0, "ended_monotonic": 12345.678,
}


# --- Layer A: format_result session branch (PURE) -----------------------------------------

def test_format_session_prints_text_exactly():
    """session ok:true → (text, 0) — stdout is EXACTLY the recovered text, no metadata (G2)."""
    text, code = ctl.format_result("session", {"ok": True, "session": dict(_SESSION)})
    assert (text, code) == (_SESSION["text"], 0)
    assert "truncated" not in text and "finals" not in text


def test_format_session_none_is_error_exit1():
    """The none-case rides format_result's FIRST branch (G1): ok:false → error text + exit 1 —
    so --copy code in main() is unreachable when no session exists (clipboard untouched)."""
    text, code = ctl.format_result("session", {"ok": False, "error": "no completed session yet"})
    assert (text, code) == ("error: no completed session yet", 1)


# --- Layer B: main() orchestration over the real socket -----------------------------------

def test_main_session_round_trip_prints_text(capsys, running_server):
    """Full stack: canned session → main(["session"]) == 0; stdout is EXACTLY text + one
    terminal newline (byte-exact stdout purity, G2)."""
    srv, _path = running_server
    srv._daemon._session = dict(_SESSION)
    code = ctl.main(["session"])
    out = capsys.readouterr().out
    assert code == 0
    assert out == _SESSION["text"] + "\n"


def test_main_session_none_exits_1_no_subprocess(monkeypatch, capsys, running_server):
    """No completed session → exit 1, the error on STDERR (stdout purity — validation
    2026-12-16 Issue 2: `voicectl session | wl-copy` must never copy an error string),
    and ZERO subprocesses (clipboard untouched — G1/G10 by construction: ok:false →
    code 1 → the --copy orchestration never runs)."""

    def _boom(*_a, **_k):
        raise AssertionError("subprocess spawned on the none path")

    monkeypatch.setattr(ctl.subprocess, "run", _boom)
    srv, _path = running_server   # default stub: _session is None
    code = ctl.main(["session"])
    out, err = capsys.readouterr()
    assert code == 1
    assert out == ""                                  # stdout stays EMPTY on failure
    assert "no completed session yet" in err          # the error rides STDERR


def test_main_session_truncation_warns_on_stderr(capsys, running_server):
    """Truncated session (store cap): exit 0, stdout == text exactly, the warning + the
    finals_dropped count on STDERR only (G2)."""
    srv, _path = running_server
    canned = {**_SESSION, "text": "only the newest tail", "truncated": True,
              "finals_dropped": 2}
    srv._daemon._session = canned
    code = ctl.main(["session"])
    out, err = capsys.readouterr()
    assert code == 0
    assert out == "only the newest tail\n"
    assert "truncated" in err and "2" in err
    assert "truncated" not in out


def test_main_session_copy_calls_helper_with_exact_text(monkeypatch, capsys, running_server):
    """--copy: the helper is called ONCE with EXACTLY the recovered text; stdout 'copied N chars'."""
    calls: list[str] = []

    def fake_copy(t):
        calls.append(t)
        return (True, "")

    monkeypatch.setattr(ctl, "_copy_session_to_clipboard", fake_copy)
    srv, _path = running_server
    srv._daemon._session = dict(_SESSION)
    code = ctl.main(["session", "--copy"])
    out = capsys.readouterr().out
    assert code == 0
    assert calls == [_SESSION["text"]]
    assert out == f"copied {len(_SESSION['text'])} chars\n"


def test_main_session_copy_failure_exits_1(monkeypatch, capsys, running_server):
    """A failed copy (wl-copy error / verify timeout) → exit 1, detail on stderr, no 'copied'."""
    monkeypatch.setattr(
        ctl, "_copy_session_to_clipboard", lambda t: (False, "wl-copy failed: boom")
    )
    srv, _path = running_server
    srv._daemon._session = dict(_SESSION)
    code = ctl.main(["session", "--copy"])
    out, err = capsys.readouterr()
    assert code == 1
    assert "wl-copy failed: boom" in err
    assert "copied" not in out


def test_main_session_copy_sends_copy_flag_through_socket(monkeypatch, running_server):
    """Full-stack wire pin: --copy → {"copy": true} survives send_command → _dispatch → the
    stub records session_calls == [True]."""
    monkeypatch.setattr(ctl, "_copy_session_to_clipboard", lambda t: (True, ""))
    srv, _path = running_server
    srv._daemon._session = dict(_SESSION)
    assert ctl.main(["session", "--copy"]) == 0
    assert srv._daemon.session_calls == [True]


def test_main_copy_flag_requires_session(capsys):
    """--copy with a non-session command is a usage error (64) BEFORE any socket resolution."""
    code = ctl.main(["status", "--copy"])
    err = capsys.readouterr().err
    assert code == 64
    assert "--copy" in err


# --- _copy_session_to_clipboard: fully mocked subprocess (G10) -----------------------------

def test_copy_helper_stages_exact_bytes_no_newline(monkeypatch):
    """THE clipboard contract (G3/G4/G6): wl-copy fork mode with explicit MIME, input == the
    exact UTF-8 bytes (no trailing \\n added); wl-paste --no-newline byte-verify; the ONLY
    subprocesses ever spawned are wl-copy and wl-paste (never wtype/ydotool)."""
    text = "paste me exactly\nwith a legit trailing newline\n"
    payload = text.encode("utf-8")
    calls: list[tuple[list, dict]] = []

    def fake_run(argv, **kwargs):
        calls.append((list(argv), dict(kwargs)))
        if argv[0].endswith("wl-copy"):
            return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")
        return subprocess.CompletedProcess(argv, 0, stdout=payload, stderr=b"")

    monkeypatch.setattr(ctl.subprocess, "run", fake_run)
    ok, detail = ctl._copy_session_to_clipboard(text)
    assert (ok, detail) == (True, "")
    copy_calls = [c for c in calls if c[0][0].endswith("wl-copy")]
    paste_calls = [c for c in calls if c[0][0].endswith("wl-paste")]
    assert len(copy_calls) == 1 and len(paste_calls) == 1
    argv, kwargs = copy_calls[0]
    assert "--type" in argv and "text/plain;charset=utf-8" in argv
    for banned in ("--primary", "--paste-once", "--trim-newline", "--foreground"):
        assert banned not in argv
    assert kwargs["input"] == payload  # EXACT bytes — no trailing b"\n" added
    paste_argv, _paste_kwargs = paste_calls[0]
    assert "--no-newline" in paste_argv
    for argv_all, _kw in calls:  # G6: only wl tools, never wtype/ydotool
        assert argv_all[0].endswith(("wl-copy", "wl-paste"))


def test_copy_helper_verify_retries_then_succeeds(monkeypatch):
    """A FRESH wl-paste connection may lag one compositor event-loop turn (G4): first readback
    mismatches, second matches → (True, '')."""
    text = "retry verify"
    payload = text.encode("utf-8")
    state = {"n": 0}

    def fake_run(argv, **kwargs):
        if argv[0].endswith("wl-paste"):
            state["n"] += 1
            out = b"stale" if state["n"] == 1 else payload
            return subprocess.CompletedProcess(argv, 0, stdout=out, stderr=b"")
        return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(ctl.subprocess, "run", fake_run)
    monkeypatch.setattr(ctl, "_WL_VERIFY_POLL_S", 0.0)   # no real sleeping
    ok, detail = ctl._copy_session_to_clipboard(text)
    assert (ok, detail) == (True, "")
    assert state["n"] == 2


def test_copy_helper_verify_timeout_fails(monkeypatch):
    """wl-paste never sees the bytes → bounded failure with 'verification failed' detail."""
    text = "never matches"
    bad = b"something else"

    def fake_run(argv, **kwargs):
        if argv[0].endswith("wl-paste"):
            return subprocess.CompletedProcess(argv, 0, stdout=bad, stderr=b"")
        return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(ctl.subprocess, "run", fake_run)
    monkeypatch.setattr(ctl, "_WL_VERIFY_DEADLINE_S", 0.05)
    monkeypatch.setattr(ctl, "_WL_VERIFY_POLL_S", 0.0)
    ok, detail = ctl._copy_session_to_clipboard(text)
    assert ok is False and "verification failed" in detail


def test_copy_helper_missing_binary(monkeypatch):
    """wl-copy absent (pinned path missing AND not on PATH) → (False, 'wl-copy not found')."""
    monkeypatch.setattr(ctl, "_WL_COPY", "/nonexistent/wl-copy")
    monkeypatch.setattr(ctl.shutil, "which", lambda name: None)
    ok, detail = ctl._copy_session_to_clipboard("anything")
    assert ok is False and "wl-copy not found" in detail


def test_copy_helper_wl_copy_error_surfaces_stderr(monkeypatch):
    """wl-copy exit 1 (e.g. not on Wayland) → the first stderr line becomes the failure detail."""
    err = b"Failed to connect to a Wayland server\n"

    def fake_run(argv, **kwargs):
        assert argv[0].endswith("wl-copy")
        return subprocess.CompletedProcess(argv, 1, stdout=b"", stderr=err)

    monkeypatch.setattr(ctl.subprocess, "run", fake_run)
    ok, detail = ctl._copy_session_to_clipboard("anything")
    assert ok is False and "Failed to connect to a Wayland server" in detail


# ===========================================================================
# P1.M1.T2.S5 — context starts (§4.8.1 A): start|start-block|start-stream
# --context-stdin. Bounded stdin reader, the start-context wire route, the
# format branch, usage pairing (64), old-daemon + uncertain-outcome handling.
# Hermetic: send paths are monkeypatched (or the in-process ControlServer stub
# is used) — NO real daemon, NO CUDA, no sleeps (bounded joins / Events only).
# ===========================================================================

_SEED_MARKER = "SEEDTEXT-MARKER-7f3a"  # a seed string asserted ABSENT from all output


def test_context_flag_on_non_start_commands_is_usage_error(monkeypatch, capsys):
    """--context-stdin with any non-start command is a usage error (64) BEFORE any socket
    I/O — mirror of the --copy check (PRD §4.8 exit-code contract; CRITICAL #10)."""

    def _boom(*a, **k):
        raise AssertionError("send paths must not be called on a usage error")

    monkeypatch.setattr(ctl, "send_command", _boom)
    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _boom)
    for argv in (
        ["toggle", "--context-stdin"],
        ["status", "--context-stdin"],
        ["stop", "--context-stdin"],
        ["quit", "--context-stdin"],
        ["cancel", "--context-stdin"],
        ["session", "--context-stdin"],
        ["session", "--copy", "--context-stdin"],  # --copy + --context-stdin together: 64
    ):
        assert ctl.main(argv) == ctl._EX_USAGE, argv
        assert capsys.readouterr().out == ""  # usage errors print to stderr only


def test_utf8_suffix_keeps_newest_4k_on_codepoint_boundary():
    """The newest 4096 BYTES survive; a cut landing mid-character drops the leading
    continuation byte(s) instead of emitting U+FFFD at the head (CRITICAL #7)."""
    s = "é" * 3000  # 6000 bytes of 2-byte chars
    out = ctl._utf8_suffix(s.encode("utf-8"))
    assert out.encode("utf-8") == s.encode("utf-8")[-4096:]  # exact newest suffix
    assert out.startswith("é")
    e = "\U0001f600" * 2000  # 8000 bytes of 4-byte chars
    out2 = ctl._utf8_suffix(e.encode("utf-8"))
    assert len(out2.encode("utf-8")) <= 4096 and out2.startswith("\U0001f600")
    odd = "a" + "é" * 3000  # 6001 bytes: the 4096-byte cut lands mid-character
    out3 = ctl._utf8_suffix(odd.encode("utf-8"))
    assert out3.startswith("é") and not out3.startswith("\ufffd")


def test_read_context_stdin_multiline_unicode_and_empty():
    """Round-trips to EOF: interior newlines survive, empty stdin is VALID ("")."""
    assert ctl._read_context_stdin(io.BytesIO("a\nb\n日本語".encode("utf-8"))) == "a\nb\n日本語"
    assert ctl._read_context_stdin(io.BytesIO(b"")) == ""
    got = ctl._read_context_stdin(io.BytesIO(b"x" * 9000))
    assert got == "x" * 4096  # only the newest 4 KiB are retained whatever the size


def test_read_context_stdin_unreadable_stream_raises_type_name():
    """A stream without .read -> ValueError carrying the exception TYPE name only."""
    with pytest.raises(ValueError, match="TypeError"):
        ctl._read_context_stdin(object())


def test_read_context_stdin_unreadable_sys_stdin_is_exit_1(monkeypatch, tmp_path, capsys):
    """Unreadable stdin fails BEFORE the socket: exit 1, zero sends (CRITICAL #8/#9)."""

    def _boom(*a, **k):
        raise AssertionError("send paths must not be called on an unreadable stdin")

    monkeypatch.setattr(ctl, "send_command", _boom)
    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _boom)
    monkeypatch.setattr(sys, "stdin", object())  # no .buffer, no .read
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert ctl.main(["start", "--context-stdin"]) == 1
    assert "TypeError" in capsys.readouterr().err


def test_read_context_stdin_deadline_is_uncertain_and_sends_nothing(
    monkeypatch, tmp_path, capsys
):
    """EOF never reached within _STDIN_DEADLINE_S -> UNCERTAIN input: ValueError BEFORE the
    socket, nothing sent, exit 1 well inside the bound (a hung producer can't hang the keybind)."""
    gate = threading.Event()  # never set: the producer never closes its pipe

    class _HangingStream:
        def read(self, _n):
            gate.wait(5.0)  # bounded so the daemon pump thread cannot outlive the test
            return b""

    def _boom(*a, **k):
        raise AssertionError("send paths must not be called on an uncertain stdin")

    monkeypatch.setattr(ctl, "send_command", _boom)
    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _boom)
    monkeypatch.setattr(sys, "stdin", _HangingStream())
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(ctl, "_STDIN_DEADLINE_S", 0.2)
    t0 = time.monotonic()
    try:
        code = ctl.main(["start-block", "--context-stdin"])
        dt = time.monotonic() - t0
    finally:
        gate.set()  # release the pump thread (daemon thread; hygiene only)
    assert code == 1
    assert dt < 1.5  # the 0.2 s budget + join slack, never the full deadline default
    err = capsys.readouterr().err
    assert "EOF" in err and "nothing was sent" in err


@pytest.mark.parametrize(
    "argv,mode",
    [
        (["start", "--context-stdin"], None),
        (["start-block", "--context-stdin"], "block"),
        (["start-stream", "--context-stdin"], "stream"),
    ],
)
def test_context_start_wires_start_context_with_mode(
    monkeypatch, tmp_path, capsys, argv, mode
):
    """Wire/CLI parity: each start variant sends EXACTLY ONE start-context line with the
    right mode extra, prints 'listening: on' + 'context: seeded', exits 0."""
    sends = []

    def _fake_send(socket_path, cmd, extra=None):
        sends.append((socket_path, cmd, extra))
        return {"ok": True, "listening": True, "context_seeded": True, "context_tokens": 7}

    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _fake_send)
    monkeypatch.setattr(ctl, "send_command", _fake_send)
    monkeypatch.setattr(ctl, "_default_control_socket_path", lambda: str(tmp_path / "c.sock"))
    monkeypatch.setattr(sys, "stdin", io.BytesIO(b"hello"))
    code = ctl.main(argv)
    out = capsys.readouterr()
    assert code == 0
    assert len(sends) == 1  # exactly one send on the happy path too
    _path, cmd, extra = sends[0]
    assert cmd == "start-context"
    assert extra["context"] == "hello"
    assert extra.get("mode") == mode
    assert out.out == "listening: on\ncontext: seeded\n"


def test_context_start_old_daemon_hint_exit_1(monkeypatch, tmp_path, capsys):
    """An OLD daemon answers unknown command: exit 1 + the stderr hint; exactly one send,
    never a retry or a plain-start fallback (CRITICAL #9)."""
    sends = []

    def _fake_send(socket_path, cmd, extra=None):
        sends.append(cmd)
        return {"ok": False, "error": "unknown command: 'start-context'"}

    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _fake_send)
    monkeypatch.setattr(ctl, "_default_control_socket_path", lambda: str(tmp_path / "c.sock"))
    monkeypatch.setattr(sys, "stdin", io.BytesIO(_SEED_MARKER.encode()))
    code = ctl.main(["start", "--context-stdin"])
    captured = capsys.readouterr()
    out, err = captured.out, captured.err
    assert code == 1 and sends == ["start-context"]
    assert "predates context starts" in err and "nothing was armed" in err
    assert _SEED_MARKER not in out + err  # the seed never reaches stdout/stderr


def test_context_start_timeout_is_uncertain_no_retry(monkeypatch, tmp_path, capsys):
    """Socket timeout / malformed reply -> UNCERTAIN outcome: exit 1 + 'outcome unknown',
    exactly one send, no retry (the daemon may still have completed its fenced start)."""
    sends = []

    def _raise(socket_path, cmd, extra=None):
        sends.append(cmd)
        raise ValueError("daemon wedged: no reply within 10s")

    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _raise)
    monkeypatch.setattr(ctl, "_default_control_socket_path", lambda: str(tmp_path / "c.sock"))
    monkeypatch.setattr(sys, "stdin", io.BytesIO(b"seed"))
    code = ctl.main(["start", "--context-stdin"])
    assert code == 1 and sends == ["start-context"]
    assert "outcome unknown" in capsys.readouterr().err


def test_context_start_busy_reply_exit_1(monkeypatch, tmp_path, capsys):
    """The daemon's busy rejection renders as 'error: ...' on stdout, exit 1."""

    def _fake_send(socket_path, cmd, extra=None):
        return {"ok": False, "listening": False, "context_seeded": False,
                "error": "start-context rejected: busy (arming, listening or draining)"}

    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _fake_send)
    monkeypatch.setattr(ctl, "_default_control_socket_path", lambda: str(tmp_path / "c.sock"))
    monkeypatch.setattr(sys, "stdin", io.BytesIO(_SEED_MARKER.encode()))
    code = ctl.main(["start", "--context-stdin"])
    out = capsys.readouterr()
    assert code == 1
    assert "error: start-context rejected: busy" in out.out
    assert _SEED_MARKER not in out.out + out.err


def test_arm_busy_reply_renders_error_exit_1(monkeypatch, tmp_path, capsys):
    """VT-002 (validation): the arm commands must SURFACE the daemon's busy rejection —
    'error: busy: a native editor session owns the mic' + exit 1 — never a silent
    'listening: off' with exit 0. toggle/start ride the loading-hint sender, stop/cancel
    the plain one; the daemon's exact busy reply shape (daemon.py _dispatch, P1.M1.T3.S4)
    is pinned through BOTH routes and through the pure renderer."""
    busy = {"ok": False, "listening": False, "busy": True,
            "error": "busy: a native editor session owns the mic"}
    monkeypatch.setattr(ctl, "_default_control_socket_path", lambda: str(tmp_path / "c.sock"))
    monkeypatch.setattr(ctl, "send_command", lambda p, c, extra=None, **kw: busy)
    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", lambda p, c, extra=None: busy)
    for argv in (["toggle"], ["start"], ["stop"], ["cancel"]):
        code = ctl.main(argv)
        out = capsys.readouterr().out
        assert code == 1, (argv, out)
        assert "error: busy: a native editor session owns the mic" in out, (argv, out)
    text, code = ctl.format_result("toggle", busy)
    assert (text, code) == ("error: busy: a native editor session owns the mic", 1)


def test_format_start_context_unseeded_reasons():
    """Pure format_result: the three reason codes + the defensive 'unknown'."""
    for reason in ("empty", "disabled", "unavailable"):
        text, code = ctl.format_result(
            "start-context",
            {"ok": True, "listening": True, "context_seeded": False,
             "context_reason": reason},
        )
        assert code == 0
        assert text == f"listening: on\ncontext: unseeded ({reason})"
    text, code = ctl.format_result(
        "start-context", {"ok": True, "listening": False, "context_seeded": False}
    )
    assert code == 0 and "unseeded (unknown)" in text


def test_context_seed_never_in_output(monkeypatch, tmp_path, capsys):
    """On every reply shape the seed string stays off stdout+stderr (CRITICAL #6); it only
    rides the wire inside the request extra."""
    for reply in (
        {"ok": False, "listening": False, "context_seeded": False,
         "error": "start-context rejected: busy (arming, listening or draining)"},
        {"ok": False, "error": "unknown command: 'start-context'"},
        {"ok": True, "listening": True, "context_seeded": False, "context_reason": "empty"},
        {"ok": True, "listening": True, "context_seeded": True, "context_tokens": 3},
    ):
        seen = {}

        def _fake_send(socket_path, cmd, extra=None, _r=reply):
            seen["extra"] = extra
            return dict(_r)

        monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _fake_send)
        monkeypatch.setattr(ctl, "_default_control_socket_path", lambda: str(tmp_path / "c.sock"))
        monkeypatch.setattr(sys, "stdin", io.BytesIO(_SEED_MARKER.encode()))
        code = ctl.main(["start", "--context-stdin"])
        out = capsys.readouterr()
        assert code in (0, 1)
        assert seen["extra"]["context"] == _SEED_MARKER  # sent (on the wire), never echoed
        assert _SEED_MARKER not in out.out + out.err


def test_help_lists_context_stdin_flag(capsys):
    """--help surfaces the flag + the focus-vs-native Mode A paragraph."""
    with pytest.raises(SystemExit) as exc_info:
        ctl.main(["--help"])
    assert exc_info.value.code == 0
    out = capsys.readouterr().out
    assert "--context-stdin" in out
    assert "NOT a safe editor integration" in out


def test_context_round_trip_over_real_server(monkeypatch, capsys, running_server):
    """One real-socket round trip: the wire request reaches _dispatch and the stub's
    start_context, and the seeded reply renders through format_result."""
    srv, _path = running_server
    monkeypatch.setattr(sys, "stdin", io.BytesIO(b"piped seed\n"))
    code = ctl.main(["start", "--context-stdin"])
    out = capsys.readouterr()
    assert code == 0
    assert "listening: on" in out.out and "context: seeded" in out.out
    assert srv._daemon.calls == [("start-context", "piped seed\n", None)]  # raw wire value
    # (the CLIENT never strips — the daemon's _normalize_context owns .strip(); an echo-style
    # trailing newline must not become prompt text server-side)


# --- BUG-009 (P1.M2.T2.S1): argparse-level usage errors → 64; 2 stays exclusive -----------

def test_argparse_unknown_option_is_usage_error_64(monkeypatch, capsys):
    """An UNKNOWN OPTION is an argparse-level error: argparse prints its own usage + error to
    stderr and raises SystemExit(2); parse_argv maps it to 64 (the reserved code for usage).
    XDG is deliberately unset so a mis-routed path would surface as 2 (daemon-down)."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert ctl.main(["status", "--bogus"]) == 64
    err = capsys.readouterr()
    assert "usage error (exit 64" in err.err
    assert "reserved for daemon-not-running" in err.err
    assert err.out == ""


def test_argparse_third_positional_is_usage_error_64(monkeypatch, capsys):
    """A THIRD positional is also argparse-level (the parser accepts exactly two): valid
    UUID + extra for recover, and two extras for toggle — both exit 64 with the fixed line."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert ctl.main(["recover", "123e4567-e89b-42d3-a456-426614174000", "extra"]) == 64
    err = capsys.readouterr()
    assert "usage error (exit 64" in err.err and "reserved for daemon-not-running" in err.err
    assert err.out == ""
    assert ctl.main(["toggle", "extra", "more"]) == 64
    err = capsys.readouterr()
    assert "usage error (exit 64" in err.err and err.out == ""


def test_manual_usage_errors_still_64(monkeypatch):
    """Regression (Critical #3): the POST-parse manual checks must keep firing unchanged —
    `toggle extra` (2 positionals, argparse accepts them; the manual id-with-non-recover
    check rejects), unknown command, and the missing-command path."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert ctl.main(["toggle", "extra"]) == 64
    assert ctl.main(["bogus"]) == 64
    assert ctl.main([]) == 64


def test_help_still_exits_zero(capsys):
    """--help travels the SAME SystemExit seam with code 0: the helper re-raises anything
    that is not 2, so the [project.scripts] sys.exit(main()) wrapper keeps exiting 0."""
    with pytest.raises(SystemExit) as ei:
        ctl.main(["--help"])
    assert ei.value.code == 0
    out = capsys.readouterr()
    assert "Exits 0 on success" in out.out
    assert "usage error" not in out.err


def test_daemon_not_running_valid_command_still_exit_2(monkeypatch, capfd):
    """Critical #4: a VALID command with the daemon down still returns 2 (the exclusive
    code) — the helper only converts argparse's own errors, never the XDG/daemon paths."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert ctl.main(["status"]) == 2
    assert "not running" in capfd.readouterr().err


def test_parse_argv_helper_contract(monkeypatch, capsys):
    """The exported helper's direct contract (reused by P1.M4.T2.S1's vocab sub-parser):
    valid argv -> Namespace; argparse usage error -> None (+ fixed stderr line); --help ->
    SystemExit(0) propagates; any OTHER SystemExit code propagates unchanged."""
    parser = ctl._build_parser()
    ns = ctl.parse_argv(parser, ["status"])
    assert ns.cmd == "status"
    assert ctl.parse_argv(parser, ["status", "--bogus"]) is None
    err = capsys.readouterr().err
    assert "usage error (exit 64" in err and "reserved for daemon-not-running" in err
    with pytest.raises(SystemExit) as ei:
        ctl.parse_argv(parser, ["--help"])
    assert ei.value.code == 0

    class _Rude:  # a parser whose parse_args exits with a non-2/non-0 code
        def parse_args(self, argv):
            raise SystemExit(3)

    with pytest.raises(SystemExit) as ei:
        ctl.parse_argv(_Rude(), ["status"])
    assert ei.value.code == 3


# ===========================================================================
# P1.M4.T2.S2 — --vocab NAME|default|off on the six arm commands (PRD §4.11,
# BUG-005; architecture contracts 6/7). Validated against the store BEFORE any
# socket I/O (unknown -> 64 with a hint, never 2; broken store -> 1), travels
# as the top-level request field "vocab" (kept with context/mode), and the
# daemon re-validates it (covered in tests/test_control_socket.py). Hermetic:
# send paths are monkeypatched (or one live stub server), NO real daemon, NO CUDA.
# ===========================================================================

from voice_typing import vocabulary  # P1.M4.T2.S2: store seam (store_path) for the broken-store test

_VOCAB_REPLY = {"ok": True, "listening": True, "context_seeded": True, "context_tokens": 3}
_VOCAB_PAIRING_MSG = (
    "voicectl: --vocab applies only to start, start-block, start-stream, toggle, "
    "toggle-block or toggle-stream"
)


@pytest.fixture
def xdg_store(monkeypatch, tmp_path):
    """XDG_CONFIG_HOME -> tmp_path, with a seeded store holding the 'linux' profile
    (ctl.default_store resolves XDG_CONFIG_HOME at CALL time — setenv precedes every use)."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    ctl.default_store().add("systemd", profile="linux")
    return tmp_path


def _boom(*a, **k):
    raise AssertionError("send/socket paths must not be called on a validation failure")


@pytest.mark.parametrize(
    "cmd", ["start", "start-block", "start-stream", "toggle", "toggle-block", "toggle-stream"]
)
def test_vocab_accepted_on_all_six_arm_commands(
    monkeypatch, tmp_path, capsys, xdg_store, cmd
):
    """V1: each of the six accepts --vocab linux -> exit 0; the recorded wire cmd is the
    command's OWN name, extra carries exactly {"vocab": "linux"}, and the arm rides the
    loading-hint wrapper (plain send_command never called)."""
    sends, plain = [], []

    def _fake_hint(socket_path, wire, extra=None):
        sends.append((wire, extra))
        return dict(_VOCAB_REPLY)

    def _fake_plain(socket_path, wire, extra=None):
        plain.append((wire, extra))
        return dict(_VOCAB_REPLY)

    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _fake_hint)
    monkeypatch.setattr(ctl, "send_command", _fake_plain)
    monkeypatch.setattr(ctl, "_default_control_socket_path", lambda: str(tmp_path / "c.sock"))
    assert ctl.main([cmd, "--vocab", "linux"]) == 0
    assert capsys.readouterr().out == "listening: on\n"   # ok reply, uniform arm output
    assert len(sends) == 1 and plain == []
    wire, extra = sends[0]
    assert wire == cmd                      # the command's own wire name (alias-free)
    assert extra == {"vocab": "linux"}      # exactly the vocab field, nothing else


def test_vocab_default_and_off_need_no_store_and_create_nothing(
    monkeypatch, tmp_path, capsys
):
    """V2: 'default'/'off' resolve with NO store file (XDG_CONFIG_HOME -> empty dir): exit 0,
    extra carries the choice as given, and NOTHING is created (no dir, no .lock — CRITICAL #4)."""
    empty_home = tmp_path / "xdg-config"
    empty_home.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(empty_home))
    sends = []

    def _fake_hint(socket_path, wire, extra=None):
        sends.append((wire, extra))
        return dict(_VOCAB_REPLY)

    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _fake_hint)
    monkeypatch.setattr(ctl, "send_command", _boom)
    monkeypatch.setattr(ctl, "_default_control_socket_path", lambda: str(tmp_path / "c.sock"))
    for choice in ("default", "off"):
        assert ctl.main(["start", "--vocab", choice]) == 0
    assert [extra["vocab"] for _w, extra in sends] == ["default", "off"]
    assert not (empty_home / "voice-typing").exists()   # validation created NOTHING


def test_vocab_unknown_profile_is_64_before_any_io(monkeypatch, tmp_path, capsys, xdg_store):
    """V3: an unknown name is a USAGE error (64) — not 2 — with the hint, stdout empty, and
    the send paths AND the socket resolver never called; same with XDG_RUNTIME_DIR unset
    (the real resolver would yield exit 2 there — the store check must fire first)."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(ctl, "send_command", _boom)
    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _boom)
    monkeypatch.setattr(ctl, "_default_control_socket_path", _boom)
    assert ctl.main(["start", "--vocab", "nope"]) == 64
    cap = capsys.readouterr()
    assert cap.out == ""
    assert "unknown profile 'nope'" in cap.err and "voicectl vocab list" in cap.err
    # ...and with NO XDG_RUNTIME_DIR: even the (unreachable, _boom-guarded) resolver would
    # exit 2 there — the store check must fire first, so the code stays 64 (CRITICAL #1).
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert ctl.main(["start", "--vocab", "nope"]) == 64   # never 2


def test_vocab_flag_on_non_arm_commands_is_64_without_store_read(monkeypatch, capsys):
    """V4: --vocab on status/stop/quit/cancel/session/hotkey/recover is a pairing error (64)
    BEFORE the store is read (default_store patched to raise) and before any socket I/O."""
    def _no_store(*a, **k):
        raise AssertionError("the store must not be read for a pure usage error")

    monkeypatch.setattr(ctl, "default_store", _no_store)
    monkeypatch.setattr(ctl, "send_command", _boom)
    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _boom)
    for cmd in ("status", "stop", "quit", "cancel", "session", "hotkey", "recover"):
        assert ctl.main([cmd, "--vocab", "off"]) == 64, cmd
        assert _VOCAB_PAIRING_MSG in capsys.readouterr().err


def test_vocab_missing_value_is_64(monkeypatch, capsys):
    """V5: `start --vocab` with NO value -> argparse usage error mapped to 64 (never 2)."""
    monkeypatch.setattr(ctl, "send_command", _boom)
    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _boom)
    assert ctl.main(["start", "--vocab"]) == 64


def test_vocab_broken_store_is_1_and_bytes_untouched(
    monkeypatch, tmp_path, capsys, xdg_store
):
    """V6: a broken store makes ANY explicit --vocab exit 1 (environment fault — even
    'default', CRITICAL #4), with the broken_store code on stderr, the file bytes
    UNCHANGED, and no socket I/O."""
    store = vocabulary.store_path()
    store.write_bytes(b"{not json")
    monkeypatch.setattr(ctl, "send_command", _boom)
    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _boom)
    monkeypatch.setattr(ctl, "_default_control_socket_path", _boom)
    assert ctl.main(["start", "--vocab", "default"]) == 1
    cap = capsys.readouterr()
    assert cap.out == "" and "broken_store" in cap.err
    assert store.read_bytes() == b"{not json"   # validation never mutates the store


def test_vocab_rides_with_context_stdin_fields(monkeypatch, tmp_path, capsys, xdg_store):
    """V7: --vocab merges AFTER the context_route block (CRITICAL #5): start-context keeps
    context (+mode) AND gains vocab — the wire field survives the replacement of `extra`."""
    seed = "SEED-VOCAB-9c1"
    sends = []

    def _fake_hint(socket_path, wire, extra=None):
        sends.append((wire, extra))
        return dict(_VOCAB_REPLY)

    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _fake_hint)
    monkeypatch.setattr(ctl, "send_command", _boom)
    monkeypatch.setattr(ctl, "_default_control_socket_path", lambda: str(tmp_path / "c.sock"))
    monkeypatch.setattr(sys, "stdin", io.BytesIO(seed.encode("utf-8")))
    assert ctl.main(["start", "--context-stdin", "--vocab", "linux"]) == 0
    assert sends[-1] == ("start-context", {"context": seed, "vocab": "linux"})
    monkeypatch.setattr(sys, "stdin", io.BytesIO(seed.encode("utf-8")))
    assert ctl.main(["start-block", "--context-stdin", "--vocab", "off"]) == 0
    assert sends[-1] == ("start-context",
                         {"context": seed, "mode": "block", "vocab": "off"})


def test_vocab_toggle_lite_alias_sends_toggle_wire(monkeypatch, tmp_path, capsys, xdg_store):
    """V8: the deprecated toggle-lite alias remaps to `toggle` — the wire carries toggle's
    own name plus vocab (the daemon's _VOCAB_ARM_CMDS keeps the alias for direct clients)."""
    sends = []

    def _fake_hint(socket_path, wire, extra=None):
        sends.append((wire, extra))
        return dict(_VOCAB_REPLY)

    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _fake_hint)
    monkeypatch.setattr(ctl, "send_command", _boom)
    monkeypatch.setattr(ctl, "_default_control_socket_path", lambda: str(tmp_path / "c.sock"))
    assert ctl.main(["toggle-lite", "--vocab", "linux"]) == 0
    assert sends == [("toggle", {"vocab": "linux"})]


def test_vocab_on_recover_is_64_without_store_read(monkeypatch, capsys):
    """V9: recover --vocab -> the pairing error wins (64) BEFORE any store read."""
    def _no_store(*a, **k):
        raise AssertionError("the store must not be read for a pure usage error")

    monkeypatch.setattr(ctl, "default_store", _no_store)
    monkeypatch.setattr(ctl, "send_command", _boom)
    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _boom)
    assert ctl.main(["recover", "--vocab", "linux"]) == 64
    assert _VOCAB_PAIRING_MSG in capsys.readouterr().err


def test_vocab_option_before_command_is_accepted(monkeypatch, tmp_path, capsys, xdg_store):
    """V10: option-first argv (--vocab linux start) interleaves normally (no REMAINDER
    positional — the S1 intercept keeps the top-level parser a plain one)."""
    sends = []

    def _fake_hint(socket_path, wire, extra=None):
        sends.append((wire, extra))
        return dict(_VOCAB_REPLY)

    monkeypatch.setattr(ctl, "_send_command_with_loading_hint", _fake_hint)
    monkeypatch.setattr(ctl, "send_command", _boom)
    monkeypatch.setattr(ctl, "_default_control_socket_path", lambda: str(tmp_path / "c.sock"))
    assert ctl.main(["--vocab", "linux", "start"]) == 0
    assert sends == [("start", {"vocab": "linux"})]


def test_vocab_help_documents_the_flag(capsys):
    """V11: --help (Mode A) documents --vocab NAME|default|off and the per-session
    vocabulary paragraph (epilog, Raw formatter — literal lines)."""
    with pytest.raises(SystemExit) as ei:
        ctl.main(["--help"])
    assert ei.value.code == 0
    out = capsys.readouterr().out
    assert "--vocab NAME|default|off" in out
    assert "per-session vocabulary" in out


def test_main_vocab_real_round_trip_records_the_kwarg(monkeypatch, tmp_path, capsys, xdg_store):
    """V12: ONE real round-trip — ctl.main over a live ControlServer whose stub records the
    arm kwargs: toggle --vocab linux arrives at the daemon with vocab="linux" (the wire
    field survives end to end; the no-field contract stays {} — see test_control_socket D10)."""

    class _KwargStub(_StubDaemon):
        def __init__(self, **kw):
            super().__init__(**kw)
            self.arm_kwargs: list[dict] = []

        def toggle(self, **kw):
            self.arm_kwargs.append(kw)
            return super().toggle()

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    socket_path = str(tmp_path / "voice-typing" / "control.sock")
    stub = _KwargStub()
    srv = daemon.ControlServer(stub, socket_path=socket_path)
    srv.start()
    try:
        code = ctl.main(["toggle", "--vocab", "linux"])
    finally:
        srv.stop()
    assert code == 0
    assert stub.arm_kwargs == [{"vocab": "linux"}]


def test_vocab_toggle_overrides_only_arming_and_still_stops_a_listening_session(
    monkeypatch, tmp_path, capsys, xdg_store
):
    """PRD §4.11: 'Toggling an active generic session off still stops it; the override
    is for arming only.' A LISTENING session + `toggle --vocab linux` must send wire cmd
    "toggle" (never a re-arm), the daemon flips it OFF, and the vocab kwarg rides the wire
    for the (not-taken) arming half. (P1.M1.T2.S1 / matrix row L39.)

    LIVE ControlServer (CRITICAL #2): the fake-sender twin
    test_vocab_accepted_on_all_six_arm_commands proves the wire field but never a listening
    state — only a real dispatch to a stub that IS listening proves the stop.
    """

    class _KwargStub(_StubDaemon):
        """Copy of the nested class in test_main_vocab_real_round_trip_records_the_kwarg
        (not importable — it is NESTED there): _StubDaemon.toggle(self) takes no kwargs and
        would TypeError through the live server's toggle(**arm_kwargs) dispatch."""

        def __init__(self, **kw):
            super().__init__(**kw)
            self.arm_kwargs: list[dict] = []

        def toggle(self, **kw):
            self.arm_kwargs.append(kw)
            return super().toggle()

    stub = _KwargStub()
    srv, _sock = _server_for(stub, monkeypatch, tmp_path)  # TUPLE: (srv, socket_path)
    try:
        assert ctl.main(["start"]) == 0 and stub.is_listening()
        capsys.readouterr()
        assert ctl.main(["toggle", "--vocab", "linux"]) == 0
        assert stub.calls == ["start", "toggle"]  # toggle reached the daemon, NOT start
        assert not stub.is_listening()             # the LISTENING session was STOPPED
        assert stub.arm_kwargs == [{"vocab": "linux"}]  # the override rode the wire
        assert capsys.readouterr().out == "listening: off\n"
    finally:
        srv.stop()


def test_status_renders_vocabulary_line_but_never_store_entries(monkeypatch, capsys, xdg_store):
    """PRD §4.11: 'status … shows the active profile … plus whether word hints are
    unavailable or some did not fit. It does not print vocabulary entries; listing them
    is explicit.' (matrix row L50; P1.M1.T2.S1.) The renderer (ctl.format_result) reads
    only the profile name + hint COUNTS — a stored term/heard must never appear."""
    ctl.default_store().add("systemd")                 # ctl.default_store resolves XDG at CALL time
    ctl.default_store().add("systemd", "System D")     # (the seam the xdg_store fixture uses)
    reply = {
        **_STATUS_ON,
        "vocabulary_profile": "linux",
        "vocabulary_hints": {"state": "ok", "applied": 2, "omitted": 0},
    }
    monkeypatch.setattr(ctl, "send_command", lambda *a, **k: dict(reply))  # status = plain send
    assert ctl.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "vocabulary: linux · hints 2 applied, 0 omitted" in out
    assert "systemd" not in out and "System D" not in out  # NEVER a store entry


# --- BUG-002 (P1.M2.T1.S1, bugfix/001): vocab list validates --profile before printing -----------
def test_vocab_list_unknown_profile_prints_only_the_error(tmp_path, monkeypatch, capsys):
    """BUG-002: `vocab list --profile <unknown>` must be a CLEAN error — rc=1, EMPTY stdout (no header
    or rows of the saved profile), the existing unknown_profile line on stderr."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert ctl.main(["vocab", "add", "hyprland", "--instead-of", "Hyperland"]) == 0  # non-empty store
    capsys.readouterr()
    rc = ctl.main(["vocab", "list", "--profile", "nope"])
    out, err = capsys.readouterr()
    assert rc == 1
    assert out == "", out                      # RED before the fix: carries 'selected profile: ...' + rows
    assert "unknown_profile" in err and "nope" in err


def test_vocab_list_valid_profile_and_unset_print_header_and_rows(tmp_path, monkeypatch, capsys):
    """A valid --profile and the unset case are unchanged: rc=0, the 'selected profile:' header, the rows."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert ctl.main(["vocab", "add", "hyprland", "--profile", "linux"]) == 0
    capsys.readouterr()
    rc = ctl.main(["vocab", "list", "--profile", "linux"])
    out, err = capsys.readouterr()
    assert rc == 0 and err == ""
    assert out.splitlines()[0].startswith("selected profile: ")
    assert "hyprland" in out
    rc = ctl.main(["vocab", "list"])            # --profile unset -> unchanged behavior
    out2, _ = capsys.readouterr()
    assert rc == 0 and out2.splitlines()[0].startswith("selected profile: ")


# --- BUG-003 (P1.M2.T2.S1): chooser hints include `vocab` (14 names == --help) -------------

def test_invalid_command_chooser_lists_all_14_including_vocab(monkeypatch, capsys):
    """A mistyped command's chooser must list the SAME 14 names --help's cmd usage line
    advertises — including `vocab`, which _COMMANDS deliberately excludes (daemon-less,
    intercepted before the gate). The HINT is ordered → the exact list is asserted HERE."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)   # the file's idiom; never reached
    assert ctl.main(["frobnicate"]) == 64
    out, err = capsys.readouterr()
    assert out == ""
    assert "invalid command 'frobnicate'" in err
    names = err.split("choose from ", 1)[1].strip().split(", ")
    assert names == [*ctl._COMMANDS, "vocab"] and len(names) == 14 and names[-1] == "vocab"


def test_missing_command_hint_lists_all_14_including_vocab(monkeypatch, capsys):
    """The no-command hint shares the SAME single source (_CHOOSER) — 14 names ending
    with `vocab`; rc 64, stderr only, stdout empty."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert ctl.main([]) == 64
    out, err = capsys.readouterr()
    assert out == ""
    assert "a command is required" in err
    names = err.split("choose from ", 1)[1].strip().split(", ")
    assert names == [*ctl._COMMANDS, "vocab"] and len(names) == 14 and names[-1] == "vocab"


def test_chooser_matches_help_usage_line():
    """Drift guard (ORDER-INSENSITIVE, mirrors :531-539's membership style): every
    _CHOOSER name appears in the `cmd` positional's help line — the hints can never
    silently diverge from --help again. Never compared in order (the help line's order
    differs) and never by naive split (its last segment carries a parenthetical)."""
    usage_help = next(a for a in ctl._build_parser()._actions if a.dest == "cmd").help or ""
    for name in ctl._CHOOSER:
        assert name in usage_help, f"{name!r} missing from the cmd usage line: {usage_help}"


def test_commands_tuple_unchanged_chooser_shape():
    """Shape pins: _COMMANDS stays the EXACT 13-tuple WITHOUT `vocab` (the daemon-less
    group is intercepted in main() before the gate — appending to _COMMANDS is forbidden
    and would break the pinned surface tests); _CHOOSER is derived, 14, last == vocab."""
    assert len(ctl._COMMANDS) == 13 and "vocab" not in ctl._COMMANDS
    assert ctl._CHOOSER == (*ctl._COMMANDS, "vocab")
    assert len(ctl._CHOOSER) == 14 and ctl._CHOOSER[-1] == "vocab"


# ===========================================================================
# BUG-004 (P1.M2.T3.S1): argparse-level usage errors print the usage block
# EXACTLY ONCE. argparse's own error() already writes `usage: …` + `voicectl:
# error: …` to stderr before raising SystemExit(2); parse_argv must NOT re-print
# the usage (it used to call parser.format_usage() — the doubled block read like
# two failures). The fixed exit-64 line stays byte-identical (pinned in the
# BUG-009 section above) and lands LAST. Top-level AND vocab sub-parser share
# parse_argv, so both paths are covered. Line-START counting, never substring:
# the kept fixed line contains the words "usage error" (CRITICAL #1). The
# --help -> SystemExit(0) seam is already pinned by test_help_still_exits_zero.
# ===========================================================================

def _usage_lines(text: str) -> list[str]:
    """Line-starts of the usage block — robust against the kept 'usage error' line."""
    return [ln for ln in text.splitlines() if ln.startswith("usage:")]


def _assert_usage_printed_once(err: str) -> None:
    """BUG-004's full shape on one captured stderr: exactly ONE 'usage:' line-start,
    exactly ONE argparse error line, ordering usage -> error -> fixed line, and the
    fixed exit-64 line LAST."""
    assert len(_usage_lines(err)) == 1  # argparse's own block, printed exactly once
    lines = err.rstrip().splitlines()
    usage_idx = next(i for i, ln in enumerate(lines) if ln.startswith("usage:"))
    # argparse's error line is "<prog>: error: …" — prog is 'voicectl' at the top
    # level and 'voicectl vocab' on the sub-parser path, so match the ': error:'
    # seam (the kept fixed line contains "usage error" but never ": error:").
    error_idxs = [i for i, ln in enumerate(lines) if ": error:" in ln]
    assert len(error_idxs) == 1  # exactly one argparse error line
    error_idx = error_idxs[0]
    assert usage_idx < error_idx  # argparse writes usage first, then its error line
    assert error_idx < len(lines) - 1  # the error line precedes the fixed line
    assert lines[-1].startswith("voicectl: usage error (exit 64")  # fixed line is LAST


def test_argparse_usage_printed_once_unknown_option(monkeypatch, capsys):
    """`status --bogus`: one usage block + one error line + the fixed exit-64 line (BUG-004)."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert ctl.main(["status", "--bogus"]) == 64
    err = capsys.readouterr()
    _assert_usage_printed_once(err.err)
    assert err.out == ""


def test_argparse_usage_printed_once_extra_positional(monkeypatch, capsys):
    """`start extra1 extra2` (the parser takes exactly cmd + id): one usage block (BUG-004)."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert ctl.main(["start", "extra1", "extra2"]) == 64
    err = capsys.readouterr()
    _assert_usage_printed_once(err.err)
    assert err.out == ""


def test_vocab_subparser_usage_printed_once_no_subcommand(monkeypatch, capsys):
    """`vocab` with no verb (the subparsers are required=True): one usage block (BUG-004)."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert ctl.main(["vocab"]) == 64
    err = capsys.readouterr()
    _assert_usage_printed_once(err.err)
    assert err.out == ""


def test_vocab_subparser_usage_printed_once_instead_of_without_term(monkeypatch, capsys):
    """`vocab add --instead-of X` (term is a required positional): one usage block (BUG-004)."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert ctl.main(["vocab", "add", "--instead-of", "X"]) == 64
    err = capsys.readouterr()
    _assert_usage_printed_once(err.err)
    assert err.out == ""


def test_vocab_add_rejects_control_char(tmp_path, monkeypatch, capsys):
    """P1.M4.T3.S2: a term carrying ESC is REJECTED — invalid_term with fixed words, stdout
    empty, and the store file is byte-identical after the attempt (nothing written)."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert ctl.main(["vocab", "add", "hyprland"]) == 0          # seed a valid entry
    path = tmp_path / "voice-typing" / "vocabulary.json"; before = path.read_bytes()
    capsys.readouterr()
    rc = ctl.main(["vocab", "add", "a\x1bb"])
    out, err = capsys.readouterr()
    assert rc == 1 and out == "" and "voicectl: vocab:" in err and "invalid_term" in err
    assert "\x1b" not in err
    assert path.read_bytes() == before                            # store file unchanged

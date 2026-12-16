"""voice_typing/status.sh — the tmux status-line helper (restored 2026-11-30).

    timeout 60 .venv/bin/python -m pytest tests/test_status_script.py -q

The tmux status segment (`#(…/voice_typing/status.sh)`, polled every second) is the ONE
listening indicator that works in every tmux pane. Pins its contract: "" while idle,
"🎤 <live partial>" while listening, one line always, truncated with "…", and a missing or
corrupt state file is silent with exit 0 (never an error string in a status line).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "voice_typing" / "status.sh"


def run(state: object | None, **env: str) -> str:
    """Run the helper against a state file (None = no file at all); returns stdout + exit."""
    if state is None:
        path = Path("/nonexistent/voice-typing/state.json")
    else:
        path = Path(subprocess.run(["mktemp"], capture_output=True, text=True, check=True).stdout.strip())
        path.write_text(json.dumps(state), encoding="utf-8")
    try:
        proc = subprocess.run(
            ["sh", str(SCRIPT)], capture_output=True, text=True, timeout=10,
            env={"PATH": "/usr/bin:/bin", "VOICE_TYPING_STATE_FILE": str(path), **env},
        )
    finally:
        if state is not None:
            path.unlink(missing_ok=True)
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""
    return proc.stdout


@pytest.mark.parametrize("state", [
    {"listening": False, "partial": "stale words"},
    {"listening": True, "partial": ""},
])
def test_idle_is_blank_and_silent_listening_shows_the_mic(state):
    assert run({"listening": False, "partial": "stale words"}) == "\n"  # one EMPTY line, exit 0
    assert run({"listening": True, "partial": ""}) == "🎤 \n"  # silent, but the mic is up


def test_listening_shows_the_live_partial():
    assert run({"listening": True, "partial": "hello wor"}) == "🎤 hello wor\n"


def test_one_status_line_always():
    assert run({"listening": True, "partial": "a\nb\r\nc\td"}) == "🎤 a b  c d\n"


def test_truncated_on_overflow_with_an_ellipsis():
    out = run({"listening": True, "partial": "x" * 80})
    assert out == "🎤 " + "x" * 57 + "…\n"  # exactly 60 codepoints: mic + space + 57 + "…"
    wide = run({"listening": True, "partial": "x" * 120}, VOICE_TYPING_STATUS_MAX="90").rstrip("\n")
    assert len(wide) == 90 and wide.endswith("…")  # the env override widens the cap
    assert len(run({"listening": True, "partial": "x" * 80}, VOICE_TYPING_STATUS_MAX="90").rstrip("\n")) == 82  # under the cap: verbatim


def test_missing_or_corrupt_state_is_silent_with_exit_zero():
    assert run(None) == ""
    path = Path(subprocess.run(["mktemp"], capture_output=True, text=True, check=True).stdout.strip())
    try:
        path.write_text("{not json", encoding="utf-8")
        proc = subprocess.run(["sh", str(SCRIPT)], capture_output=True, text=True, timeout=10,
                              env={"PATH": "/usr/bin:/bin", "VOICE_TYPING_STATE_FILE": str(path)})
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")
    finally:
        path.unlink(missing_ok=True)

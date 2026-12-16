#!/usr/bin/env python3
"""tests/test_neovim_adapter_limits.py — the always-on §4.8.1 E static scan (P1.M2.T3.S3).

PRD §4.8.1 E is shipped-code law for the Neovim adapter: borrow ONLY the recording-toggle
mapping pattern and the lualine/statusline presentation; NEVER default bindings, the
`whisper-stream` child process, model downloads, or timer-driven insertion. This hermetic
scan turns that law into a regression gate over integrations/neovim/lua/voice_typing/*.lua
(no nvim, no daemon, no network — runs everywhere, always on).

It mirrors the research pre-scan (F9/F10: 0 subprocess hits; timers confined to
client.lua/transport.lua) and the attribution law (F11: whisper.nvim 43b9317, MIT).
A hit here is a §4.8.1 E violation → a NAMED BLOCKER for the owning task (P1.M2.T2.S*),
never silenced (PRP CRITICAL #11).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
ADAPTER = REPO / "integrations" / "neovim" / "lua" / "voice_typing"
NOTICES = REPO / "integrations" / "neovim" / "THIRD_PARTY_NOTICES.md"

FILES = sorted(ADAPTER.glob("*.lua"))
assert FILES, f"no adapter Lua found under {ADAPTER}"


def text(name: str) -> str:
    p = ADAPTER / name
    assert p.is_file(), f"missing adapter module: {name}"
    return p.read_text(encoding="utf-8")


# --- 1. No subprocess / download / reference-require surface (§4.8.1 E) ----------------

FORBIDDEN = [
    "jobstart",
    "vim.system",
    "io.popen",
    "os.execute",
    "systemlist",
    "curl",
    "wget",
    "download",
    "huggingface",
    "whisper-stream",
    "whisper_stream",
    'require("whisper"',
    "require 'whisper'",
    'require "whisper"',
]


@pytest.mark.parametrize("token", FORBIDDEN)
def test_no_forbidden_subprocess_or_download_tokens(token: str):
    hits = [f.name for f in FILES if token in f.read_text(encoding="utf-8")]
    assert not hits, f"§4.8.1 E violation: {token!r} found in {hits}"


# --- 2. Timers confined to the protocol seam (client.lua / transport.lua) ---------------

TIMER_RE = re.compile(r"uv\.new_timer|timer_start|defer_fn")
TIMER_FILES = {"client.lua", "transport.lua"}


def test_timers_confined_to_protocol_seam():
    offenders = []
    for f in FILES:
        if TIMER_RE.search(f.read_text(encoding="utf-8")) and f.name not in TIMER_FILES:
            offenders.append(f.name)
    assert not offenders, (
        f"timer-driven surface outside the protocol seam ({sorted(TIMER_FILES)}): {offenders}"
    )


# --- 3. Buffer mutation confined to splice.lua -------------------------------------------

WRITE_RE = re.compile(r"nvim_buf_set_text|nvim_buf_set_lines")


def test_buffer_writes_confined_to_splice():
    offenders = [
        f.name for f in FILES if WRITE_RE.search(f.read_text(encoding="utf-8"))
        and f.name != "splice.lua"
    ]
    assert not offenders, f"nvim_buf_set_text/lines outside splice.lua: {offenders}"


def test_splice_is_the_mutator_and_ui_modules_are_render_only():
    assert WRITE_RE.search(text("splice.lua")), "splice.lua must remain the mutator"
    for name in ("statusline.lua", "toggle.lua"):
        assert "nvim_buf_set" not in text(name), f"{name} must not write buffer text"


# --- 4. No default bindings: toggle.lua keymaps only via the opt-in/user paths -----------

def test_toggle_keymap_sets_live_only_in_user_owned_paths():
    src = text("toggle.lua")
    # Strip Lua line comments first — the attribution/usage docs quote vim.keymap.set
    # examples; the scan is about EXECUTABLE binding calls.
    src = re.sub(r"--[^\n]*", "", src)
    allowed_funcs = {"register", "register_plug", "register_plug_actions"}
    # Section the file by top-level `function M.<name>` boundaries.
    sections = {}
    current = "<module>"
    buf: list[str] = []
    for line in src.splitlines():
        m = re.match(r"function M\.(\w+)\(", line)
        if m:
            if buf:
                sections[current] = "\n".join(buf)
            current = m.group(1)
            buf = [line]
        else:
            buf.append(line)
    sections[current] = "\n".join(buf)

    sets_outside = [
        name for name, body in sections.items()
        if "vim.keymap.set(" in body and name not in allowed_funcs
    ]
    assert not sets_outside, f"vim.keymap.set outside the opt-in paths: {sets_outside}"
    # Every bound lhs must be a <Plug>VoiceTyping* literal or the user-supplied entry
    # (register → m.lhs; register_plug_actions → def.plug from the PLUG_ACTIONS table,
    # whose literals are asserted below). No other key string is ever bound.
    call_re = re.compile(r"vim\.keymap\.set\(\s*[^,]+,\s*([^,]+),")
    calls = call_re.findall(src)
    assert calls, "toggle.lua must still bind through vim.keymap.set"
    for lhs in calls:
        lhs = lhs.strip()
        allowed_lhs = lhs.startswith('"<Plug>VoiceTyping') or lhs in ("m.lhs", "def.plug")
        assert allowed_lhs, f"unexpected bound lhs in toggle.lua: {lhs!r}"
    # The PLUG_ACTIONS table's plug literals are all VoiceTyping ones.
    plugs = re.findall(r'plug = "([^"]+)"', src)
    assert plugs and all(p.startswith("<Plug>VoiceTyping") for p in plugs), (
        f"PLUG_ACTIONS literals must all be <Plug>VoiceTyping*: {plugs}"
    )


def test_init_registers_exactly_one_user_command():
    src = re.sub(r"--[^\n]*", "", text("init.lua"))  # executable code only
    assert src.count("nvim_create_user_command(") == 1, (
        "init.lua must register exactly one command"
    )
    assert 'COMMAND = "VoiceTyping"' in src, "the one command must be :VoiceTyping"
    assert "force = false" in src, ":VoiceTyping must never clobber a foreign command"


# --- 5. Attribution (F11): headers + the notices file ------------------------------------

def test_adapted_modules_carry_attribution_headers():
    for name in ("statusline.lua", "toggle.lua"):
        src = text(name)
        assert "whisper.nvim" in src and "43b9317" in src, (
            f"{name} must cite the borrowed source (whisper.nvim @ 43b9317)"
        )
        assert "P1.M2.T2.S5" in src, f"{name} must carry its S5/§4.8.1 header"


def test_notices_file_cites_whisper_nvim_mit():
    src = NOTICES.read_text(encoding="utf-8")
    for needle in ("whisper.nvim", "43b9317", "MIT License"):
        assert needle in src, f"THIRD_PARTY_NOTICES.md must contain {needle!r}"

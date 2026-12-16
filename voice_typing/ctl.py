"""voicectl — command-line client for the voice-typing daemon (PRD §4.8, §4 architecture).

Connects to the daemon's AF_UNIX control socket ($XDG_RUNTIME_DIR/voice-typing/control.sock,
P1.M4.T2.S1), sends ONE JSON line {"cmd": <cmd>}, reads ONE JSON-line response, prints a
human-readable result, and exits:

    0  success            (daemon replied {"ok": true, ...})
    1  logical failure    (daemon replied {"ok": false, "error": ...})
    2  daemon not running (socket absent / connection refused / XDG_RUNTIME_DIR unset) — EXCLUSIVE
    64 usage error        (unknown or missing command — BSD EX_USAGE)

Subcommands (PRD §4.8):

    toggle   arm/disarm the mic (flip the listening gate)
    hotkey   the GLOBAL dictation key's dispatcher (bind this instead of toggle): the focus
             router (voice_typing/focus.py) decides who owns the keyboard — a registered
             nvim (integrations/neovim) starts/stops its NATIVE session over its RPC socket
             (exact pre-caret seed, undoable splices; it never changes modes — Insert-only, a
             Normal-mode press is refused visibly); a tmux pane
             or any other window gets plain toggle (the daemon's "auto" backend: tmux paste or
             keystrokes; pane seed only with tmux_pane_seed=true). ONE key for tmux AND nvim AND everything else
    start    arm the mic (start listening)
    toggle-block | start-block     arm in BLOCK mode: nothing typed until the utterance ends,
             then the whole final typed once (the tool's original output behavior)
    toggle-stream | start-stream   arm in STREAM mode: live partials typed as you speak
             (the configured default). Plain toggle/start follow [output] streaming, so a
             second keybind can select either mode against the SAME daemon.
    stop     disarm the mic (stop listening); on a native editor session: emergency graceful
             stop (finishes the in-flight utterance, then ends the session)
    status   pretty-print listening + mode + phase + partial + last final + uptime + device + mic
             + context-prompt + output delivery + native editor session (state / last end
             reason / recovery hint)
    quit     request a clean daemon shutdown (releases GPU workers)
    cancel   drop the pending dictation fragment and keep listening (Backspace keybind fallback);
             busy while a native editor session owns the mic - use the editor's Cancel
    session  print the most recent COMPLETED dictation session (arm→disarm recovery,
             R.6; never a moving draft). --copy stages it on the Wayland CLIPBOARD
             instead — exact bytes, no added newline, PRIMARY untouched, never
             types/erases/submits. Exit 1 when no completed session exists.
    recover [ID]
             print the UNCONFIRMED words of an ENDED native editor session (PRD
             §4.8.1 C): stdout is EXACTLY the text; warnings (truncation / may
             already be partially inserted) go to STDERR; never re-inserted, never
             copied, exit 1 when nothing is retained, 64 for a bad id/flags.
             Ordinary copy vs explicit recovery: `session [--copy]` recovers the
             last COMPLETED keyboard-typed dictation (--copy = clipboard), while
             `recover [ID]` reads an ended NATIVE EDITOR session's unconfirmed
             words — read-only, no --copy, never retried or replayed.
    start | start-block | start-stream --context-stdin
             arm with the pre-caret seed read from STDIN (newest 4 KiB): the EXISTING
             focus-based delivery with a first-utterance decode seed — NOT a pinned
             native editor integration (P1.M1.T2.S5). Prints 'context: seeded' when the
             recognizer child confirmed the seed on both decode lanes, otherwise
             'context: unseeded (<reason>)'. Rejected (exit 1) while
             arming/listening/draining, by an old daemon, on a socket timeout, or when
             stdin does not reach EOF within 2 s — never retried, never downgraded to a
             plain start; the seed is never echoed (P1.M1.T2.S5).

        Troubleshooting — the daemon runs as the systemd USER unit that install.sh installs
        (systemd/voice-typing.service); voicectl itself only talks to the control socket:

            exit 2 (daemon not running)       systemctl --user status voice-typing
                                                 journalctl --user -u voice-typing -e
            "daemon wedged: no reply within"  the control socket is nonresponsive — voicectl gives up
                                                 on its own after VOICECTL_TIMEOUT seconds. Stop the unit out
                                                 of band, start it again when you want it back:
                                                   systemctl --user stop voice-typing
                                                   systemctl --user start voice-typing
            startup error naming               output.delivery="bulk-text" is retired: remove the key
            output.delivery                    (default "stream-edit") or set delivery = "stream-edit"
                                                 in $XDG_CONFIG_HOME/voice-typing/config.toml

        Keybinds are user-owned (PRD §4.10): this tool installs no shortcut — bind the commands
        above (for example `voicectl toggle-stream`) in your own compositor config.

Usage:  voicectl <toggle|start|stop|status|cancel|quit|session|recover>
        toggle-block | start-block   arm in BLOCK mode (whole final typed once at the end)
        toggle-stream| start-stream  arm in STREAM mode (live partials) — the config default
        (the full usage table is in the project README; this is the user-facing CLI surface.)

Stdlib-only: argparse, json, os, shutil, socket, subprocess, sys, threading, time + the shared
socket-path resolver and the 7 MiB recovery-reply cap from voice_typing.daemon (P1.M1.T5.S1) +
the shared UUIDv4 session-id validator from voice_typing.editor_protocol (P1.M1.T5.S2).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time

from voice_typing.daemon import (
    MAX_RECOVERY_REPLY_BYTES,
    MAX_SESSION_REPLY_BYTES,
    _default_control_socket_path,
)  # canonical resolver (P1.M4.T2.S1) + the recovery-reply cap (P1.M1.T5.S1); reuse, do not duplicate
from voice_typing.editor_protocol import (
    is_uuid_v4,
)  # the ONE session-id validator (P1.M1.T3.S2): the client rejects exactly what the daemon rejects
from voice_typing.vocabulary import (
    VocabularyError,
    default_store,
)  # PRD §4.11 personal vocabulary (P1.M4.T2.S1): the daemon-less `vocab` group's store

_COMMANDS: tuple[str, ...] = (
    "toggle",
    "hotkey",  # the focus router's dispatcher (2026-11-30): nvim native | tmux | keystrokes
    "start",
    "toggle-block",
    "toggle-stream",
    "start-block",
    "start-stream",
    "stop",
    "status",
    "quit",
    "cancel",
    "session",
    "recover",
)  # Rev 2 single-mode (P1.M1.T2.S3); 'cancel' = Backspace-cancel fallback (P1.M2.T7.S1);
# 'session' = R.6 recovery surface (P1.M6.T2.S3); 'recover' = native editor recovery read
# (P1.M1.T5.S2, PRD §4.8.1 C)
# BUG-003 (P1.M2.T2.S1): the runtime chooser hints list the SAME 14 commands as --help's
# usage line. `vocab` is the daemon-less group (intercepted in main() BEFORE _COMMANDS is
# consulted), so it is NOT in _COMMANDS — which the pinned tests hold exact — but a user who
# mistypes the vocab verb must still be shown it. Single source for BOTH hints.
_CHOOSER: tuple[str, ...] = (*_COMMANDS, "vocab")
# Per-session output mode (2026-11-27): toggle-block / start-block arm in BLOCK mode (nothing
# typed until the utterance ends, then the whole final once); toggle-stream / start-stream arm
# in STREAM mode (live partials). Plain toggle/start keep the configured default ([output]
# streaming) — so two keybinds can share one daemon. The toggle-*/start-* commands take the
# SAME arm path as toggle/start (loading hint included); only the arm side honors the suffix.
# Migration shim (validation Issue 2): Rev 1's two-mode CLI survives in the wild — e.g. this
# machine's own pre-Rev-2 Hyprland keybind wrapper still ends in `voicectl toggle-lite`.
# main() remaps it to the canonical command BEFORE the _COMMANDS validation so stale callers
# keep working. Deliberately NOT a member of _COMMANDS and NOT listed in any help surface
# (--help / module docstring): the documented Rev 2 surface stays the seven commands above.
_ALIASES: dict[str, str] = {"toggle-lite": "toggle"}

# P1.M1.T5.S2 (PRD §4.8.1 C): client-side reply bound for `recover` — the ONE command whose
# reply can be huge (up to 7 MiB of retained unconfirmed text). Parity with the daemon's cap
# (daemon.MAX_RECOVERY_REPLY_BYTES, S1), framing newline included; re-exported so tests can pin
# equality. ONLY `recover` passes it — every other command keeps the default (None = unbounded).
_RECOVERY_REPLY_MAX_BYTES: int = MAX_RECOVERY_REPLY_BYTES

# BUG-001 (P1.M2.T1.S3): client-side reply bound for `session` — the daemon's retained-
# snapshot reply class (daemon.MAX_SESSION_REPLY_BYTES, S2), 7 MiB incl. the framing
# newline; re-exported so tests can pin equality (the _RECOVERY_REPLY_MAX_BYTES pattern).
# ONLY `session` passes it, AND requires the complete LF-terminated line — every other
# command keeps the default (None = unbounded, EOF-after-bytes tail decode).
_SESSION_REPLY_MAX_BYTES: int = MAX_SESSION_REPLY_BYTES

# BSD sysexits.h: command-line usage error. Usage errors (unknown/missing command) exit 64
# so exit 2 stays exclusive to "daemon not running" (PRD §4.8, bugfix Issue 7).
_EX_USAGE: int = 64
# Seconds an arm command (start/toggle) may block before voicectl prints a 'loading models…' hint to stderr.
# The FIRST arm blocks ~1–3 s while the daemon lazy-loads models (PRD §4.2bis); a resident arm replies in ms,
# so this fires ONLY on a real load (no flicker on instant arms). Tuned well below the ~1 s minimum load and
# well above local socket round-trip latency. (P1.M2.T1.S2.)
_LOADING_HINT_DELAY: float = 0.3
# VT-009 (2026-10): how long ANY voicectl command may block on the control socket before
# giving up (connect + read). The old makefile("r") read IGNORED the socket timeout, so a
# wedged daemon hung the keybind's `voicectl toggle` forever — the "stops responding to my
# shortcut" report. Overridable: VOICECTL_TIMEOUT=<seconds> (tests use it).
_SOCKET_TIMEOUT_S: float = 10.0

# P1.M6.T2.S3 (--copy): wl-clipboard tools + subprocess bounds. Absolute paths preferred
# (verified present on this machine) with a PATH fallback via shutil.which; a missing
# binary is a REPORTED copy failure (exit 1), never a typing fallback (PRD §4.2sexies R.3).
_WL_COPY = "/usr/bin/wl-copy"
_WL_PASTE = "/usr/bin/wl-paste"
_WL_STAGE_TIMEOUT_S = 5.0  # wl-copy subprocess timeout (fork-mode parent)
_WL_VERIFY_DEADLINE_S = 2.0  # total wl-paste verify poll budget
_WL_PASTE_TIMEOUT_S = 1.0  # each wl-paste attempt
_WL_VERIFY_POLL_S = 0.025  # poll interval

# P1.M1.T2.S5 (§4.8.1 A): context-only starts read the pre-caret seed from STDIN (never argv).
# Bounded twice: memory (only the newest _CONTEXT_MAX_BYTES are retained whatever the producer
# writes) and time (monotonic _STDIN_DEADLINE_S to reach EOF — a producer that never closes its
# pipe is an UNCERTAIN input: fail before the socket, send nothing).
_CONTEXT_MAX_BYTES: int = 4096      # newest UTF-8 suffix, cut on a code-point boundary
_CONTEXT_CHUNK_BYTES: int = 65536   # per read; the rolling suffix keeps memory at <= 4 KiB + chunk
_STDIN_DEADLINE_S: float = 2.0      # monotonic budget for stdin to reach EOF


def _utf8_suffix(raw: bytes, max_bytes: int = _CONTEXT_MAX_BYTES) -> str:
    """Newest <= max_bytes of `raw` decoded as UTF-8, cut on a code-point boundary. Never raises."""
    if len(raw) > max_bytes:
        raw = raw[-max_bytes:]
        i = 0
        while i < 3 and i < len(raw) and 0x80 <= raw[i] <= 0xBF:  # drop a cut continuation byte
            i += 1
        raw = raw[i:]
    return raw.decode("utf-8", errors="replace")


def _read_context_stdin(stream: object, *, deadline_s: float | None = None) -> str:
    """Read `stream` (bytes) to EOF; return the newest <= 4 KiB as str ("" is valid → unseeded).

    Raises ValueError with a FIXED message (exception TYPE only, never stream content) when the
    stream cannot be read or EOF is not reached within the deadline. The pump thread is a daemon:
    voicectl is one-shot, so a stuck producer cannot keep the process alive.
    """
    budget = _STDIN_DEADLINE_S if deadline_s is None else deadline_s
    box: dict[str, object] = {}

    def _pump() -> None:
        try:
            tail = b""
            read = getattr(stream, "read", None)
            if not callable(read):
                raise TypeError("stdin is not readable")
            while True:
                chunk = read(_CONTEXT_CHUNK_BYTES)
                if not chunk:
                    break
                tail = (tail + chunk)[-_CONTEXT_MAX_BYTES:]
            box["tail"] = tail
        except Exception as exc:  # OSError / TypeError / non-bytes
            box["error"] = type(exc).__name__

    t = threading.Thread(target=_pump, daemon=True)
    t.start()
    t.join(budget)  # monotonic deadline: a producer that never closes must not hang the keybind
    if "error" in box:
        raise ValueError(f"context stdin could not be read ({box['error']})")
    if t.is_alive():
        raise ValueError(
            f"context stdin did not reach EOF within {budget:.0f}s — "
            "pipe or redirect the seed text; nothing was sent"
        )
    return _utf8_suffix(box["tail"])  # type: ignore[arg-type]


def _socket_timeout_s() -> float:
    """Resolve the socket timeout: $VOICECTL_TIMEOUT (seconds, parsed defensively) or the default."""
    raw = os.environ.get("VOICECTL_TIMEOUT")
    if not raw:
        return _SOCKET_TIMEOUT_S
    try:
        val = float(raw)
    except ValueError:
        return _SOCKET_TIMEOUT_S
    return val if val > 0 else _SOCKET_TIMEOUT_S


def format_result(cmd: str, response: dict) -> tuple[str, int]:
    """Render a daemon JSON response as (human-readable text, exit code) — PURE, no I/O.

    Exit code: 0 if response["ok"] is true, else 1 (logical failure). The text:
      - ok:false                      -> the daemon's error text ("error: <...>")
      - quit ({"ok":true,"shutting_down":true}) -> "shutting down"  (NO listening key -> branch first)
      - status                        -> multi-line: listening, mode, phase, partial, last_final, uptime,
                                        device, compute_type, mic, context-prompt, delivery +
                                        delivery reason/delivery op (only when non-empty)
                                        (PRD §4.8; mic per bugfix Issue 2; context-prompt P1.M2.T5.S2;
                                        delivery P1.M3.T3.S2 — PRD §4.2sexies R.5 status surface)
      - session                       -> the recovered session text, exactly (print adds the
                                        single terminal newline; P1.M6.T2.S3 — truncation is
                                        reported on stderr by main(), never here)
      - toggle/start/stop/cancel      -> "listening: on" / "listening: off"

    Defensive .get(...) everywhere so a missing key never raises (the protocol guarantees the 8-key
    block for toggle/start/stop/status, but .get keeps the unit tests + future shapes safe).
    """
    if response.get("ok") is not True:
        return f"error: {response.get('error', 'unknown error')}", 1
    if response.get(
        "shutting_down"
    ):  # quit reply (no listening key) -> branch BEFORE .get("listening")
        return "shutting down", 0
    if cmd == "status":
        listening = "on" if response.get("listening") else "off"
        phase = (
            response.get("phase", "") or ""
        )  # P1.M2.T2.S1: lifecycle phase (§4.2bis)
        mode = (
            response.get("mode", "normal") or "normal"
        )  # Rev 2: daemon constant "lite" (P1.M1.T2.S2); default kept defensive
        partial = response.get("partial", "") or ""
        last_final = response.get("last_final", "") or ""
        uptime = response.get("uptime_s", 0.0)
        device = response.get("device", "unknown")
        compute_type = response.get("compute_type", "unknown")
        # Validation 2026-12-16 (Issue 8): with models NOT resident (boot / idle-unloaded)
        # the config-derived device line ("device: cuda (float16)" beside "phase:
        # unloaded") reads as a live model — report the residency truth instead. The key
        # defaults True so an OLDER daemon without models_loaded keeps today's line.
        models_loaded = response.get("models_loaded", True)
        load_error = (
            response.get("load_error", "") or ""
        )  # P1.M2.T2.S1: last load failure
        mic_ok = response.get(
            "mic_ok", True
        )  # bugfix Issue 2 / P1.M1.T2.S2: default True
        mic_error = (
            response.get("mic_error", "") or ""
        )  #   so a missing key never looks broken
        # P1.M2.T5.S2: rolling context-prompt state — the daemon sends the human label
        # (on / off (disabled by config) / off (degraded — context-free decoding) /
        # off (models not loaded)); a missing key (old daemon) reads as 'unknown'.
        context_prompt = response.get("context_prompt", "") or "unknown"
        # Output-delivery status fields. Since the alternate delivery experiment was retired
        # (P1.M1.T1.S1 config rejection; P1.M1.T1.S2 daemon detach) the daemon only ever reports
        # delivery_mode="stream-edit" / delivery_state="inactive" — kept for status-shape
        # compatibility. Missing/empty keys (old daemon) read as 'unknown' like context_prompt;
        # reason/op render ONLY when non-empty.
        delivery_mode = response.get("delivery_mode", "") or "unknown"
        delivery_state = response.get("delivery_state", "") or "unknown"
        delivery_reason = response.get("delivery_reason", "") or ""
        delivery_op = response.get("last_confirmed_op", "") or ""
        if mic_ok:
            mic_line = "mic: ok"
        elif mic_error:
            mic_line = f"mic: unavailable ({mic_error})"
        else:
            mic_line = "mic: unavailable"
        # Issue 8: the device line carries the RESIDENCY truth (see models_loaded above).
        if models_loaded:
            device_line = f"device: {device} ({compute_type})"
        else:
            device_line = "device: none (models not loaded)"
        text = (
            f"listening: {listening}\n"
            f"mode: {mode}\n"
            f"output: {response.get('output_mode') or 'unknown'}\n"
            f"phase: {phase}\n"
            f"partial: {partial}\n"
            f"last: {last_final}\n"
            f"uptime: {uptime}s\n"
            f"{device_line}\n"
            f"{mic_line}\n"
            f"context-prompt: {context_prompt}\n"
            f"delivery: {delivery_mode} ({delivery_state})"
        )
        if delivery_reason:
            text += f"\ndelivery reason: {delivery_reason}"
        if delivery_op:
            text += f"\ndelivery op: {delivery_op}"
        # P1.M4.T3.S2 (PRD §4.11 / BUG-005): the personal-vocabulary status — ONE line, counts
        # and codes ONLY (never hint entries or transcript text). Rendered ONLY when the daemon
        # publishes the keys (older daemons don't): state ok => "vocabulary: <profile> · hints
        # <applied> applied, <omitted> omitted"; off => "vocabulary: off"; unavailable =>
        # "vocabulary: unavailable (<code>)"; "none"/unknown => NO line (nothing to tell).
        vocab_hints = response.get("vocabulary_hints")
        if isinstance(vocab_hints, dict) and "state" in vocab_hints:
            vstate = vocab_hints.get("state") or ""
            vprofile = response.get("vocabulary_profile") or ""
            if vstate == "ok":
                text += (f"\nvocabulary: {vprofile or 'unknown'} · hints "
                         f"{vocab_hints.get('applied', 0)} applied, "
                         f"{vocab_hints.get('omitted', 0)} omitted")
            elif vstate == "off":
                text += "\nvocabulary: off"
            elif vstate == "unavailable":
                vreason = vocab_hints.get("reason") or ""
                text += (f"\nvocabulary: unavailable ({vreason})" if vreason
                         else "\nvocabulary: unavailable")
        if load_error:  # surface §4.2bis load failures (absent on the happy path)
            text += f"\nload error: {load_error}"
        # P1.M1.T4.S6 (PRD §4.8.1 C): the native editor session's state + last end. Codes and
        # the opaque session id only — never dictated text; the hint tells the user HOW to
        # recover (`voicectl recover`, T5, is the only surface that ever prints words).
        native = response.get("native") or {}
        if (native.get("state") or "inactive") != "inactive":
            text += f"\nnative: {native['state']}"
            if native.get("id"):
                text += f" ({native['id']})"
        if native.get("reason"):
            hint = native.get("hint") or "none"
            sid = native.get("id") or "<id>"
            if hint == "recover":
                hint = f"unconfirmed text: voicectl recover {sid}"
            elif hint == "recover_maybe_applied":
                hint = (
                    f"unconfirmed text: voicectl recover {sid}"
                    " (may already be partially typed)"
                )
            text += f"\nnative end: {native['reason']}  recovery: {hint}"
        return text, 0
    if cmd == "session":
        # P1.M6.T2.S3 (§4.2sexies R.6): stdout is EXACTLY the recovered text (print adds
        # the single terminal newline); truncation is reported on stderr by main(); the
        # ok:false none-case never reaches here (first branch → exit 1).
        session = response.get("session") or {}
        return session.get("text", "") or "", 0
    if cmd == "start-context":
        # P1.M1.T2.S5 (§4.8.1 A): focus-based start with a decode seed. Only fixed words below —
        # the seed never appears in any reply, error or this text.
        listening = "on" if response.get("listening") else "off"
        if response.get("context_seeded") is True:
            ctx = "seeded"
        else:
            ctx = f"unseeded ({response.get('context_reason') or 'unknown'})"
        return f"listening: {listening}\ncontext: {ctx}", 0
    # toggle / start / stop / cancel (cancel is NOT an arm command: no loading hint, falls through
    # to the default branch — P1.M2.T7.S1)
    return f"listening: {'on' if response.get('listening') else 'off'}", 0


def _recovery_shape_error(response: dict, requested_id: str | None) -> str:
    """P1.M1.T5.S2: validate an ok:true editor-recover reply's SHAPE; "" when valid, else fixed
    reason words — NEVER reply values. Strict five keys (ok was checked by the caller): id/text
    must be str, truncated/possibly_applied must be REAL bools (`type(x) is bool`, not
    isinstance — True is an int too); when an id was requested, the reply's id must MATCH
    (never print another session's words). Extra keys are ignored (forward-compat, like status)."""
    for key in ("id", "text", "truncated", "possibly_applied"):
        if key not in response:
            return f"missing key: {key}"
    if not isinstance(response["id"], str) or not isinstance(response["text"], str):
        return "bad type: id/text"
    if type(response["truncated"]) is not bool or type(response["possibly_applied"]) is not bool:
        return "bad type: truncated/possibly_applied"
    if requested_id is not None and response["id"] != requested_id:
        return "session id mismatch"
    return ""


def format_recovery(response: dict, requested_id: str | None) -> tuple[str, list[str], int]:
    """P1.M1.T5.S2 (PRD §4.8.1 C; PURE — no I/O): render an `editor-recover` reply as
    (stdout_text, stderr_lines, exit_code). stdout carries ONLY the recovered text (main()
    adds the single terminal newline); every warning/error is a FIXED stderr line — reply
    text and ids never appear in them. Strict: ok replies must carry id/text (str) +
    truncated/possibly_applied (real bools), and when an id was requested it must match.
    Deliberately NOT routed through format_result: its error branch would put "error: …" on
    stdout. Exit codes per the PRP table: 0 ok (warnings allowed), 1 error/malformed reply;
    OSError→2 and usage→64 stay in main()."""
    if response.get("ok") is not True:
        err = str(response.get("error", ""))
        if err.startswith("unknown command"):  # old daemon — the T2.S5 idiom, S1's reply shape
            return "", [
                "voicectl: this daemon predates native recovery (editor-recover) — update "
                "voice-typing and restart the unit; nothing was read"
            ], 1
        if err == "not_found":
            what = (
                f"session {requested_id}"
                if requested_id
                else "any ended native editor session"
            )
            return "", [
                f"voicectl: nothing to recover (no retained unconfirmed text for {what}; "
                "recovery is not kept across daemon restarts)"
            ], 1
        if err == "busy":  # S1: key on the ERROR CODE — there is NO "busy": True flag here
            return "", [
                "voicectl: that native editor session is still active — stop it first "
                "(the editor's Stop or 'voicectl stop'); nothing was read"
            ], 1
        if err == "invalid_request":
            return "", [
                "voicectl: daemon rejected the recovery request (invalid_request) — "
                "re-check the session id from 'voicectl status'"
            ], 1
        return "", [f"voicectl: recovery failed ({err or 'unknown error'})"], 1
    reason = _recovery_shape_error(response, requested_id)
    if reason:
        return "", [
            f"voicectl: malformed recovery reply from the daemon ({reason}); nothing printed"
        ], 1
    warnings: list[str] = []
    if response["truncated"]:
        warnings.append(
            "voicectl: recovery text is TRUNCATED — some unconfirmed words were not retained "
            "(recovery keeps at most 1 MiB per session); proofread against the editor"
        )
    if response["possibly_applied"]:
        warnings.append(
            "voicectl: this text MAY ALREADY BE (partially) inserted in the editor — an edit "
            "was attempted without a confirmed acknowledgement; check for duplication before "
            "pasting. Nothing was re-inserted."
        )
    return response["text"], warnings, 0


def send_command(
    socket_path: str,
    cmd: str,
    extra: dict | None = None,
    *,
    max_reply_bytes: int | None = None,
    require_newline: bool = False,
) -> dict:
    """Open the control socket, send {"cmd": <cmd>}\\n, read ONE JSON line, return the parsed dict.

    `extra` payload keys are merged after 'cmd' (P1.M6.T2.S3: {"copy": true} for session
    --copy); the daemon ignores unknown keys, so old daemons fail safe (unknown command
    -> exit 1, clipboard untouched).

    Raises OSError (FileNotFoundError / ConnectionRefusedError / PermissionError) if the daemon is
    unreachable at connect time — caller maps to exit 2. Raises ValueError if the daemon replies with
    an empty or non-JSON line (a protocol error) — caller maps to exit 1 — or if the daemon accepts
    the connection but never replies within the socket timeout (WEDGED — previously this hung
    FOREVER: makefile("r") silently ignores settimeout). Reads exactly ONE line then closes
    (voicectl is one-shot).

    max_reply_bytes (P1.M1.T5.S2, keyword-only): optional cap on the BUFFERED reply — checked
    after each 4096-byte chunk, so a line longer than the cap raises ValueError naming the byte
    bound (never reply content) without meaningfully over-buffering. ONLY `recover` (its own
    7 MiB class) and `session` (BUG-001: the daemon's retained-snapshot reply class,
    daemon.MAX_SESSION_REPLY_BYTES — the SAME 7 MiB bound, shared not duplicated) pass it;
    every other command keeps the default None = unbounded — byte-identical to the
    pre-T5.S2 behaviour.

    require_newline (P1.M2.T1.S3, keyword-only, default False): when True the reply must be
    a COMPLETE LF-terminated line — EOF after some bytes (peer closed mid-line) raises
    ValueError naming the condition (never reply content) INSTEAD of the default tail decode.
    Default OFF: without it an EOF-after-bytes reply still decodes whatever was buffered —
    every other command relies on that tail semantics; ONLY `session` sets it (a partial
    snapshot must never print or reach the clipboard).
    """
    timeout = _socket_timeout_s()
    line = ""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)  # bounds connect AND every recv (the wedge guard)
        sock.connect(
            socket_path
        )  # raises FileNotFoundError/ConnectionRefusedError/PermissionError
        sock.sendall((json.dumps({"cmd": cmd, **(extra or {})}) + "\n").encode("utf-8"))
        buf = bytearray()
        try:
            while b"\n" not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf.extend(chunk)
                if max_reply_bytes is not None and len(buf) > max_reply_bytes:
                    # P1.M1.T5.S2: refuse BEFORE the newline is found — bounded buffering, and
                    # the message names the bound only, never any reply content.
                    raise ValueError(
                        f"daemon reply exceeded {max_reply_bytes} bytes before its "
                        "newline — refused"
                    )
        except socket.timeout:
            # P1.M1.T1.S4: name the OUT-OF-BAND stop for the unit install.sh installs. The control
            # socket has no server-side deadline, so VOICECTL_TIMEOUT only gets the client back; the
            # dependable way down is systemd's (Restart=on-failure never overrides an explicit stop).
            raise ValueError(
                f"daemon wedged: no reply within {timeout:.0f}s — the control socket is "
                "nonresponsive. Stop the installed user unit out of band with "
                "'systemctl --user stop voice-typing' (or kill the voice-typing-daemon process if "
                "you started it by hand); 'systemctl --user restart voice-typing' brings it back"
            ) from None
        line = bytes(buf).split(b"\n", 1)[0].decode("utf-8", errors="replace")
    if not line:
        raise ValueError("daemon closed the connection without replying")
    if require_newline and b"\n" not in buf:
        # P1.M2.T1.S3 (session only): the peer closed BEFORE the framing newline — the reply
        # is incomplete, so whatever arrived is refused whole (fixed words, no content).
        raise ValueError("daemon reply ended before its newline — refused")
    return json.loads(line)  # json.JSONDecodeError is a ValueError subclass


def _send_command_with_loading_hint(
    socket_path: str, cmd: str, extra: dict | None = None
) -> dict:
    """send_command for start/toggle/start-context: print a 'loading models…' hint to stderr if the daemon doesn't reply
    within _LOADING_HINT_DELAY (PRD §4.2bis — "voicectl prints a loading models… hint" while the first arm blocks).

    Why CLIENT-SIDE: start()/toggle() block inside the daemon's _load_recorder() (~1–3 s), so the JSON response
    is produced only AFTER the load completes — an in-band 'loading' signal is impossible under the one-line-
    request/one-line-response protocol. Why a Timer (not socket timeout): the hint must fire DURING the wait,
    while send_command's socket timeout stays the hard bound on the wait itself. `extra` payload keys pass
    through to send_command (P1.M1.T2.S5: {"context": ..., "mode": ...} for start-context). The hint goes to
    STDERR so stdout (the structured result) stays clean for scripts; the Timer is cancelled in `finally`, so
    a fast (resident) arm never prints it.
    """
    timer = threading.Timer(
        _LOADING_HINT_DELAY,
        lambda: print(
            "loading models… (first arm, ~1–3 s)", file=sys.stderr, flush=True
        ),
    )
    timer.daemon = True
    timer.start()
    try:
        return send_command(socket_path, cmd, extra=extra)
    finally:
        timer.cancel()


def _resolve_tool(preferred: str, name: str) -> str | None:
    """Absolute-path-first tool resolver (P1.M6.T2.S3): use the pinned path when it exists,
    else fall back to $PATH via shutil.which. None = not installed (a REPORTED copy failure).
    """
    return preferred if os.path.exists(preferred) else shutil.which(name)


def _copy_session_to_clipboard(text: str) -> tuple[bool, str]:
    """Stage `text` on the Wayland CLIPBOARD — exact UTF-8 bytes, NO added newline —
    and verify the round-trip. Returns (ok, error detail).

    Stage: wl-copy FORK MODE (no --foreground — it blocks until the selection is
    replaced; a CLI hang risk). Source-verified: wl-copy's parent exits 0 only AFTER
    set_selection + roundtrip, so exit 0 means the selection is registered; the
    forked child serves it until the next selection (normal paste UX). Verify:
    `wl-paste --no-newline` stdout must BYTE-EQUAL the staged bytes (wl-paste always
    appends \\n without --no-newline); bounded poll — a fresh connection can see the
    new selection one event-loop turn later. PRIMARY untouched (no --primary); no
    --paste-once (a history-manager read would consume the offer); no --trim-newline
    (we add no newline). NEVER types/erases/submits: the only subprocesses are
    wl-copy and wl-paste (PRD §4.2sexies R.6; research/wlclipboard_external.md).
    """
    wl_copy = _resolve_tool(_WL_COPY, "wl-copy")
    if wl_copy is None:
        return False, "wl-copy not found (install wl-clipboard)"
    wl_paste = _resolve_tool(_WL_PASTE, "wl-paste")
    if wl_paste is None:
        return False, "wl-paste not found (install wl-clipboard)"
    payload = text.encode("utf-8")
    try:
        staged = subprocess.run(
            [wl_copy, "--type", "text/plain;charset=utf-8"],
            input=payload,
            capture_output=True,
            timeout=_WL_STAGE_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return False, "wl-copy timed out staging the clipboard"
    if staged.returncode != 0:
        lines = staged.stderr.decode("utf-8", errors="replace").strip().splitlines()
        first = lines[0] if lines else f"exit {staged.returncode}"
        return False, f"wl-copy failed: {first}"
    deadline = time.monotonic() + _WL_VERIFY_DEADLINE_S
    while True:
        try:
            readback = subprocess.run(
                [wl_paste, "--no-newline"],
                capture_output=True,
                timeout=_WL_PASTE_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired:
            return False, "wl-paste timed out verifying the clipboard"
        if readback.returncode == 0 and readback.stdout == payload:
            return True, ""
        if time.monotonic() >= deadline:
            return False, (
                "clipboard verification failed (content did not match within "
                f"{_WL_VERIFY_DEADLINE_S:.0f}s)"
            )
        time.sleep(_WL_VERIFY_POLL_S)


def _build_parser() -> argparse.ArgumentParser:
    """argparse with one optional positional `cmd`. choices validation is intentionally NOT done
    here — main() validates against _COMMANDS so usage errors map to exit 64 (EX_USAGE), not
    argparse's SystemExit(2) which would collide with the daemon-not-running code (PRD §4.8).
    BUG-009 (P1.M2.T2.S1): argparse's OWN SystemExit(2) — an unknown option or a third
    positional — is caught by parse_argv() and mapped to 64 as well; --help's SystemExit(0)
    propagates unchanged."""
    parser = argparse.ArgumentParser(
        prog="voicectl",
        # Raw: the help text is rendered verbatim. The default formatter re-wraps the epilog
        # and textwrap splits hyphenated tokens at a line boundary (toggle-\nblock), so the
        # per-session mode commands could vanish from `--help` on narrow terminals.
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "Control the voice-typing daemon. Connects to the control socket, sends one command, "
            "prints the result. Exits 0 on success, 1 on a logical failure, 2 if the daemon is not "
            "running, 64 on a usage error (unknown/missing command)."
        ),
        epilog=(
            "subcommands: toggle, hotkey, start, stop, status, quit, cancel, session [--copy],\n"
            "recover [ID], vocab add|list|remove|use  (see the project README for the full usage table)\n"
            "vocab = personal vocabulary (daemon-less): add <term> [--instead-of HEARD] [--profile NAME] | list [--profile NAME] | remove ... | use NAME|default|off\n"
            "hotkey = the global dictation key: a focused nvim starts/stops its NATIVE session\n"
            "itself; every other window is a plain toggle (tmux paste or keystrokes; pane seed only with tmux_pane_seed=true).\n"
            "ordinary copy vs explicit recovery: `session [--copy]` prints the last COMPLETED\n"
            "keyboard-typed dictation (--copy = clipboard); `recover [ID]` prints the UNCONFIRMED\n"
            "words of an ENDED native editor session — read-only, never re-inserted, no --copy.\n"
            "per-session output mode: toggle-block | start-block   arm in BLOCK mode (nothing typed\n"
            "until the utterance ends, then the whole final once); toggle-stream | start-stream\n"
            "arm in STREAM mode (live partials — the configured default). Plain toggle/start\n"
            "follow [output] streaming, so two keybinds can pick either mode on one daemon."
            "\n"
            "per-session vocabulary (PRD §4.11): start | start-block | start-stream | toggle |\n"
            "toggle-block | toggle-stream --vocab NAME|default|off   use that vocabulary profile for\n"
            "  THIS session instead of the saved selection ('off' = none). Unknown name -> exit 64,\n"
            "  before the daemon is contacted. Native editor sessions take vocabulary_profile instead.\n"
            "\n"
            "if the control socket is nonresponsive ('daemon wedged'):\n"
            "systemctl --user stop voice-typing stops the installed user unit out of band\n"
            "(start it again to resume; logs: journalctl --user -u voice-typing -e).\n"
            'config: output.delivery="bulk-text" is retired — remove the key (default "stream-edit")\n'
            'or set delivery = "stream-edit".\n'
            "context starts (focus-based delivery — NOT a safe editor integration):\n"
            "  start | start-block | start-stream --context-stdin   seed = newest 4 KiB read from stdin\n"
            "  (piped/redirected stdin only). Reply 'context: seeded' means the recognizer child confirmed\n"
            "  the seed on both decode lanes; 'context: unseeded (empty|disabled|unavailable)' starts without\n"
            "  one. Rejected (exit 1) while arming/listening/draining, by an old daemon, or on timeout —\n"
            "  never retried, never downgraded to a plain start.\n"
            "native editor sessions: `status` shows the session state, the last end reason and a\n"
            "recovery hint (codes only — never dictated text); `voicectl recover [ID]` is the\n"
            "explicit, one-shot read of the retained unconfirmed words (never auto-inserted).\n"
            "keybinds are user-owned: this tool installs no shortcut — bind commands in your\n"
            "own compositor config."
        ),
    )
    parser.add_argument(
        "cmd",
        nargs="?",
        # Validation 2026-12-16 (Issue 7): the usage line lists ALL 14 commands (the 9
        # core + the 4 per-session mode variants + the daemon-less `vocab` group) — the
        # block/stream variants used to appear only in the epilog prose.
        help=(
            "toggle | hotkey | start | stop | status | quit | cancel | session | recover | "
            "toggle-block | toggle-stream | start-block | start-stream | vocab "
            "(14 commands; the epilog + README carry the full table)"
        ),
    )
    parser.add_argument(
        "id",
        nargs="?",
        help="with 'recover': the native session id (UUIDv4) shown by 'voicectl status'",
    )
    parser.add_argument(
        "--copy",
        action="store_true",
        help="with 'session': copy the recovered text to the Wayland clipboard (exact "
        "bytes, no added newline, PRIMARY untouched) instead of printing it",
    )
    parser.add_argument(
        "--context-stdin",
        action="store_true",
        help="with start | start-block | start-stream: read the pre-caret seed (newest 4 KiB) "
        "from stdin — piped/redirected only, never argv — and arm FOCUS-based dictation with it; "
        "while an editor session owns the mic the start is rejected with "
        "busy: a native editor session owns the mic",
    )
    parser.add_argument(
        "--vocab",
        default=None,
        metavar="NAME|default|off",
        help="with start | start-block | start-stream | toggle | toggle-block | toggle-stream: "
        "use that vocabulary profile for THIS session instead of the saved selection (PRD §4.11); "
        "a profile name, 'default' or 'off' — validated against the store before the daemon is contacted",
    )
    return parser


def parse_argv(parser: argparse.ArgumentParser, argv: list[str] | None
               ) -> argparse.Namespace | None:
    """parse_args that maps ARGPARSE's own usage errors to exit 64 (BUG-009 / PRD §4.8).

    argparse has ALREADY written its usage + "error: …" to stderr before raising
    SystemExit(2) for an unknown option or an extra positional — the code voicectl reserves
    EXCLUSIVELY for daemon-not-running. So on code 2 we add ONLY the fixed exit-64 line and
    return None (the caller returns _EX_USAGE); re-printing the usage here was BUG-004's
    doubled block. Any other code propagates unchanged — --help's SystemExit(0) must keep
    exiting 0. The vocab sub-parser (P1.M4.T2.S1) reuses this for its own argparse errors.
    """
    try:
        return parser.parse_args(argv)
    except SystemExit as e:
        if e.code == 2:
            print("voicectl: usage error (exit 64; exit 2 is reserved for daemon-not-running)",
                  file=sys.stderr)
            return None
        raise


# P1.M4.T2.S2 (PRD §4.11): the commands that may carry --vocab (the six socket arm commands).
_VOCAB_ARM_COMMANDS: tuple[str, ...] = (
    "start", "start-block", "start-stream", "toggle", "toggle-block", "toggle-stream",
)


def _validate_vocab_choice(choice: str) -> int | None:
    """Check --vocab NAME against the store BEFORE any socket I/O (PRD §4.11; contract 6/7).

    Returns None when the name resolves ('default' and 'off' always do — no store file needed, and a
    missing store creates nothing). An UNKNOWN profile is a usage error → 64 (the name is an argument;
    `vocab use <unknown>` is 1 because it mutates the store). broken_store / OSError → 1 (environment
    fault, the `vocab` command's class). Never 2 (daemon-not-running only). Every value goes through
    effective() — no short-circuit — so a broken store is reported for any explicit --vocab.
    """
    try:
        default_store().effective(choice)
    except VocabularyError as exc:
        if exc.code == "unknown_profile":
            print(
                f"voicectl: --vocab: {exc} (use a profile name from 'voicectl vocab list', "
                "'default' or 'off')",
                file=sys.stderr,
            )
            return _EX_USAGE
        print(f"voicectl: --vocab: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"voicectl: --vocab: io_error: {exc}", file=sys.stderr)
        return 1
    return None


# ===========================================================================
# P1.M4.T2.S1 (PRD §4.11, BUG-005): the `vocab` command group — DAEMON-LESS.
# Intercepted in main() BEFORE the top-level parse and ANY socket resolution
# (exit 2 stays exclusive to daemon-not-running). Deliberately NOT a top-level
# REMAINDER positional: argparse's REMAINDER swallows --copy/--context-stdin
# for EVERY other command (verified on Py 3.12.10), and 'vocab' is deliberately
# NOT in _COMMANDS — the pinned command-surface tests keep that tuple exact.
# The epilog above is the --help surface; `vocab --help` prints the workflow.
# Exit taxonomy: 0 ok | 64 usage (parse_argv — NEVER 2) | 1 store error.
# ===========================================================================

_VOCAB_WORKFLOW = (
    "workflow:\n"
    "  voicectl vocab add <term>                       teach a name/jargon term (hotword hint)\n"
    "  voicectl vocab add <term> --instead-of HEARD    correct a word the recognizer keeps mishearing\n"
    "  voicectl vocab list [--profile NAME]            show own vs inherited entries + the selected profile\n"
    "  voicectl vocab remove <term> [--instead-of HEARD] [--profile NAME]\n"
    "  voicectl vocab use NAME|default|off             select the profile for future starts (off = none)\n"
    "changes apply on the next start; stored under $XDG_CONFIG_HOME/voice-typing/ (portable, atomic writes)."
)


def _build_vocab_parser() -> argparse.ArgumentParser:
    """The `vocab` sub-parser; parsed via parse_argv so usage errors map to 64, never 2."""
    p = argparse.ArgumentParser(
        prog="voicectl vocab",
        description="Personal vocabulary (PRD §4.11).",
        epilog=_VOCAB_WORKFLOW,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="verb", required=True)
    a = sub.add_parser("add", help="add a term and/or a correction")
    a.add_argument("term")
    a.add_argument("--instead-of", default=None)
    a.add_argument("--profile", default="default")
    l = sub.add_parser("list", help="list entries")
    l.add_argument("--profile", default=None)
    r = sub.add_parser("remove", help="remove a correction or a whole term")
    r.add_argument("term")
    r.add_argument("--instead-of", default=None)
    r.add_argument("--profile", default="default")
    u = sub.add_parser("use", help="select the profile for future starts")
    u.add_argument("name")
    return p


def _run_vocab(rest: list[str]) -> int:
    """Daemon-less vocab group (PRD §4.11): 0 ok, 64 usage (via parse_argv), 1 store error.

    Placed BEFORE socket resolution in main() — with XDG_RUNTIME_DIR unset this still
    works; exit 2 is NEVER produced here. The store is the source of truth for the
    semantics (idempotence, last-correction-keeps-hint, profile auto-create); this
    function only formats ChangeResult — never re-implements rules, never repairs a
    broken store, never creates the file on error (fixed-words stderr, str(e) only —
    the store guarantees the message carries no raw bytes).
    """
    sub = parse_argv(_build_vocab_parser(), rest)
    if sub is None:
        return _EX_USAGE
    try:
        store = default_store()
        if sub.verb == "add":
            res = store.add(sub.term, sub.instead_of, sub.profile)
        elif sub.verb == "remove":
            res = store.remove(sub.term, sub.instead_of, sub.profile)
        elif sub.verb == "use":
            res = store.use(sub.name)
        else:  # list
            # BUG-002: validate --profile BEFORE any stdout — an unknown profile must be a clean
            # error (stderr + rc 1), never a header/rows of the saved profile followed by an error.
            rows = store.listing(sub.profile)
            print(f"selected profile: {store.selection()}")
            if not rows:
                print("no entries")
            for term, heards, inherited in rows:
                mark = "* " if inherited else "  "
                tail = f"  -> {', '.join(heards)}" if heards else ""
                print(f"{mark}{term}{tail}{' (inherited)' if inherited else ''}")
            return 0
        if sub.verb == "use":
            print((f"using profile {res.profile}; applies on the next start") if res.changed
                  else f"unchanged: profile {res.profile}")
        else:
            pair = f"{res.term}" + (f" -> {sub.instead_of}" if sub.instead_of else "")
            print((f"changed: {pair} in profile {res.profile}; applies on the next start") if res.changed
                  else f"unchanged: {pair} in profile {res.profile}")
        return 0
    except VocabularyError as e:  # fixed-code, fixed-words message (never raw bytes)
        print(f"voicectl: vocab: {e}", file=sys.stderr)
        return 1
    except OSError as e:  # io_error wording parity
        print(f"voicectl: vocab: io_error: {e}", file=sys.stderr)
        return 1


def _notify(summary: str, body: str = "", *, urgency: str = "normal") -> None:
    """Desktop notification, best-effort and 2 s bounded. A hotkey press has no terminal to
    print to: without this its failures are silent no-ops ("nothing is working")."""
    if not shutil.which("notify-send"):
        return
    try:
        subprocess.run(
            ["notify-send", "-a", "voice-typing", "-u", urgency, summary, body],
            check=False, capture_output=True, timeout=2,
        )
    except Exception:  # noqa: BLE001 — a notification must never decide the outcome
        pass


_HOTKEY_HINTS = {
    "unsupported_mode": "Dictation starts from Insert mode only — press i, then the voice key again.",
    "no voice-typing client registered": (
        "This nvim was opened before the voice-typing plugin was installed: "
        "restart it (or run :lua require('voice_typing').setup{})."
    ),
    "did not answer": "nvim is busy (a prompt or macro is open) or the plugin is not loaded.",
    "ambiguous focus": (
        "Splits or tabs: two tmux clients or two nvim editors share ONE terminal window, so the "
        "key cannot tell which one you mean. Give each its own window. (Plain toggle types into "
        "the focused split — in nvim, only safe from Insert mode.)"
    ),
}

# BUG-003 / P1.M1.T3.S3: focus.resolve() -> Surface(kind="ambiguous", detail="tmux"|"nvim") — two or
# more tmux clients / nvim processes under ONE window pid (splits/tabs). The hotkey REFUSES with one
# fixed text-free message per detail code; never a guessed editor, never the generic toggle. The
# hint above is found by main() as a SUBSTRING of the message ("ambiguous focus").
_AMBIGUOUS_FOCUS: dict = {
    "tmux": "error: ambiguous focus: several tmux clients share this window; "
            "focus exactly one (its own window) or use plain toggle",
    "nvim": "error: ambiguous focus: several nvim processes share this window; "
            "focus exactly one (its own window) or use plain toggle only in Insert mode",
}
_AMBIGUOUS_FOCUS_DEFAULT = ("error: ambiguous focus: several targets share this window; "
                            "focus exactly one (its own window)")

# BUG-007 / P1.M1.T4.S2: an nvim under the focused window with NO client socket (bare terminal/GUI/
# wrapper, plugin absent or setup() not run). Refuse — a blind toggle types words into Normal mode
# as commands. The phrase 'no voice-typing client registered' is the existing _HOTKEY_HINTS key.
_NVIM_UNREACHABLE = ("error: this nvim has no voice-typing client registered "
                     "(no socket under $XDG_RUNTIME_DIR/voice-typing/nvim) - blind keystroke toggle "
                     "refused; start dictation from inside nvim or focus another window")


def _hotkey_nvim() -> str | None:
    """`voicectl hotkey`, the nvim leg: when a REGISTERED nvim owns the keyboard, its native
    client starts/stops the v1 editor session itself (exact pre-caret seed, verified undoable
    splices) — `nvim --server <socket> --remote-expr` lands in hotkey.lua. Returns that nvim's
    reply, or None when no nvim is focused (the caller runs the generic toggle).

    An nvim that IS focused but unreachable never falls back to keystrokes — a blind toggle
    types words into Normal mode as commands — the reply is an error string instead (exit 1).
    An AMBIGUOUS target (two or more tmux clients, or nvim processes, under ONE window pid —
    splits/tabs of one terminal: BUG-003) is REFUSED the same way: a fixed text-free error
    string (_AMBIGUOUS_FOCUS, by the surface's detail code). The key never guesses an editor
    and never degrades to the generic toggle; the caller exits 1.
    A socket-less nvim (kind 'nvim-unreachable') is refused the same way (_NVIM_UNREACHABLE);
    only a surface with NO nvim process falls back to the generic toggle.
    A router crash degrades to the generic route: worst case == the pre-router behavior.
    """
    try:
        from voice_typing import focus  # stdlib-only

        surface = focus.resolve()
        if surface.kind == "ambiguous":  # BUG-003: refuse, never guess (checked BEFORE the generic fall-through)
            return _AMBIGUOUS_FOCUS.get(surface.detail or "", _AMBIGUOUS_FOCUS_DEFAULT)
        if surface.kind == "nvim-unreachable":  # BUG-007: socket-less nvim — refuse, never toggle
            return _NVIM_UNREACHABLE
        if surface.kind != "nvim":
            if surface.kind == "tmux" and surface.tmux and "nvim" in (surface.tmux.command or ""):
                return ("error: this nvim has no voice-typing client registered "
                        "(is the plugin loaded? see integrations/neovim/README.md)")
            return None
        reply = focus.nvim_call(
            surface.nvim, "luaeval('require(\"voice_typing\").hotkey()')"
        )
    except Exception as exc:  # noqa: BLE001 — the generic route must survive a router bug
        print(
            f"voicectl hotkey: focus router failed ({type(exc).__name__}); using toggle",
            file=sys.stderr,
        )
        _notify("voice-typing: focus router failed", f"{type(exc).__name__} — using plain toggle",
                urgency="critical")
        return None
    if reply is None:
        return ("error: nvim is focused but did not answer "
                "(busy, or its voice-typing client is not loaded)")
    return reply


def main(argv: list[str] | None = None) -> int:
    """voicectl entry point: parse -> validate command -> resolve socket -> send -> format -> print.

    Returns 0 (success), 1 (logical failure / protocol error), 2 (daemon not running), or
    64 (usage error — unknown/missing command, BSD EX_USAGE). NEVER raises on the usage path:
    every path returns an int (the [project.scripts] wrapper does sys.exit(main())). The command
    is validated HERE (not by argparse choices) so usage errors map to 64 while 2 stays exclusive
    to daemon-not-running (PRD §4.8, bugfix Issue 7). --help still exits 0 via argparse as usual.
    BUG-009 (P1.M2.T2.S1): this holds for ARGPARSE's own errors too — unknown flags and extra
    positionals go through parse_argv(), which maps argparse's SystemExit(2) to 64 (never leaks
    2); --help's SystemExit(0) is the one documented exception that propagates.

    Migration (validation Issue 2): a command found in _ALIASES ('toggle-lite') is remapped to
    its canonical name BEFORE validation, so a Rev 1 caller arms dictation instead of dying
    with exit 64. Unknown names are untouched by the remap and still exit 64.

    session (P1.M6.T2.S3): prints the most recent COMPLETED dictation session; --copy stages
    it on the Wayland clipboard instead (exact bytes, byte-verified via wl-paste --no-newline)
    and prints 'copied N chars'. Exit 1 when no completed session exists (clipboard untouched —
    the ok:false reply rides format_result's error branch before any copy code runs). --copy
    with a non-session command is a usage error (64). Truncation (store cap) is reported on
    stderr only; stdout stays the exact recovered text. BUG-001 (P1.M2.T1.S3): the reply is
    read at the daemon's session reply class (daemon.MAX_SESSION_REPLY_BYTES, shared 7 MiB
    bound) AND must arrive complete (LF-terminated) — an over-cap or partial reply fails
    cleanly (fixed-words stderr, exit 1) with NOTHING printed and NOTHING copied.

    recover (P1.M1.T5.S2, PRD §4.8.1 C): the EXPLICIT native editor recovery read. One plain
    send_command on a fresh connection ({"cmd": "editor-recover"}[, "id"]), bounded at the
    daemon's 7 MiB reply cap, NEVER retried. stdout is exactly the retained text; warnings
    (truncation / may already be inserted) and all errors are fixed-words stderr lines
    (format_recovery — never format_result, whose error text would pollute stdout). Exit 0 ok,
    1 error/malformed/wedge, 2 daemon not running, 64 usage (bad id / flags / an id with a
    non-recover command — all validated BEFORE any I/O; the id must be the UUIDv4 'status'
    shows, checked with the daemon's own is_uuid_v4).

    --vocab (P1.M4.T2.S2, PRD §4.11): the six arm commands (start, start-block, start-stream,
    toggle, toggle-block, toggle-stream — plus the toggle-lite alias) accept NAME|default|off to
    override the saved vocabulary profile for THIS session only (the saved `vocab use` selection
    is untouched). The value is validated against the store BEFORE the daemon is contacted (no
    socket resolution, no socket I/O): unknown profile -> 64 with a hint, broken store / I/O
    fault -> 1, never 2 (daemon-not-running only). Valid values ride as the top-level request
    field "vocab" (kept alongside "context"/"mode" for --context-stdin starts); the daemon
    re-validates the field before any arm state change (architecture contract 6).
    """
    if argv is None:
        argv = sys.argv[1:]
    # PRD §4.11 (P1.M4.T2.S1): the vocab group is DAEMON-LESS — intercepted HERE, before
    # the top-level parse and ANY socket resolution, so it works with no daemon running
    # and exit 2 stays exclusive to daemon-not-running. The sub-parser owns ALL vocab
    # parsing: usage errors route through parse_argv → 64 (never 2), store errors → 1,
    # success → 0, `vocab --help` → SystemExit(0) with the workflow epilog.
    if argv and argv[0] == "vocab":
        return _run_vocab(list(argv[1:]))
    args = parse_argv(_build_parser(), argv)   # BUG-009: argparse-level usage errors → 64
    if args is None:
        return _EX_USAGE
    cmd: str | None = args.cmd  # None when no command given (positional is nargs='?')
    if cmd is not None:
        cmd = _ALIASES.get(
            cmd, cmd
        )  # deprecated Rev 1 names -> canonical (validation Issue 2); unknown names pass through
    if cmd not in _COMMANDS:  # missing (None) or unknown string -> usage error
        if cmd is None:
            print(
                f"voicectl: a command is required; choose from {', '.join(_CHOOSER)}",
                file=sys.stderr,
            )
        else:
            print(
                f"voicectl: invalid command {cmd!r}; choose from {', '.join(_CHOOSER)}",
                file=sys.stderr,
            )
        return _EX_USAGE
    if args.copy and cmd != "session":
        print("voicectl: --copy applies only to the 'session' command", file=sys.stderr)
        return _EX_USAGE
    # P1.M1.T2.S5: --context-stdin is valid ONLY with an arm command that can carry a seed.
    # Usage error (64) BEFORE anything else — no socket I/O, no stdin read (mirrors --copy).
    context_route = bool(args.context_stdin)
    if context_route and cmd not in ("start", "start-block", "start-stream"):
        print(
            "voicectl: --context-stdin applies only to start, start-block or start-stream",
            file=sys.stderr,
        )
        return _EX_USAGE
    # P1.M4.T2.S2 (PRD §4.11): --vocab pairs only with the six arm commands. Usage error (64) BEFORE
    # the store is read or any socket I/O (mirrors --context-stdin).
    if args.vocab is not None and cmd not in _VOCAB_ARM_COMMANDS:
        print(
            "voicectl: --vocab applies only to start, start-block, start-stream, toggle, "
            "toggle-block or toggle-stream",
            file=sys.stderr,
        )
        return _EX_USAGE
    # P1.M1.T5.S2 (§4.8.1 C): the optional positional id is valid ONLY with 'recover', and for
    # recover it must be the lowercase UUIDv4 'status' shows — the SAME validator the daemon
    # applies (S1), so the client never sends what the daemon would reject. Usage error (64)
    # BEFORE any socket I/O / stdin read (mirrors --copy / --context-stdin).
    if args.id is not None and cmd != "recover":
        print("voicectl: an id applies only to the 'recover' command", file=sys.stderr)
        return _EX_USAGE
    if cmd == "recover" and args.id is not None and not is_uuid_v4(args.id):
        print(
            f"voicectl: invalid session id {args.id!r} for 'recover' — expected the "
            "UUIDv4 shown by 'voicectl status'",
            file=sys.stderr,
        )
        return _EX_USAGE
    # P1.M4.T2.S2: the profile must exist — store check still BEFORE socket resolution, so a bad name
    # is 64 even when the daemon is down (exit 2 stays daemon-not-running only).
    if args.vocab is not None:
        bad = _validate_vocab_choice(args.vocab)
        if bad is not None:
            return bad

    if cmd == "hotkey":
        # The focus router's nvim leg lives HERE, client side (2026-11-30): the v1 wire is
        # editor-initiated by design, so the compositor's dictation key asks the FOCUSED nvim
        # to start/stop its own native session over its RPC socket. No nvim focused → this is
        # exactly `toggle` (the daemon's "auto" backend routes tmux paste itself; pane seed only with tmux_pane_seed=true).
        # An AMBIGUOUS target (BUG-003: two tmux clients or two nvims under ONE window pid) is an
        # error, exit 1 — the key never guesses an editor.
        reply = _hotkey_nvim()
        if reply is not None:
            # nvim's own reply is labelled "nvim:"; an "error:" is the router's own refusal
            # (ambiguous target, no client, no answer) and is not nvim's doing.
            label = "" if reply.startswith("error: ") else "nvim: "
            print(f"voice-typing: {label}{reply}")
            if reply.startswith(("error", "refused")):
                hint = next((h for key, h in _HOTKEY_HINTS.items() if key in reply), "")
                _notify("voice-typing: " + reply.removeprefix("error: ").removeprefix("refused: "),
                        hint, urgency="critical")
                return 1
            return 0
        cmd = "toggle"

    # 1. Resolve the socket path. XDG_RUNTIME_DIR unset -> RuntimeError -> daemon can't be running.
    try:
        socket_path = _default_control_socket_path()
    except RuntimeError:
        print(
            "voicectl: daemon not running (XDG_RUNTIME_DIR is not set)", file=sys.stderr
        )
        return 2

    # 2. Talk to the daemon. Connect OSError -> exit 2; protocol ValueError -> exit 1.
    #    start/toggle may block ~1–3 s on the COLD FIRST ARM (PRD §4.2bis lazy load of the single
    #    model); route them through _send_command_with_loading_hint so voicectl prints a 'loading
    #    models…' hint if the reply is slow (resident arms reply in ms → no hint).
    #    stop/status/quit/cancel use plain send_command (cancel is NOT an arm command;
    #    P1.M2.T7.S1); session uses the bounded+complete-line read (BUG-001: the daemon's
    #    retained-snapshot reply class, shared 7 MiB cap — a partial or over-cap reply is
    #    refused whole, nothing printed or copied). session passes {"copy": true} on the wire
    #    when --copy was given (the daemon logs it; the copy itself is CLIENT-side —
    #    P1.M6.T2.S3).
    try:
        extra = {"copy": True} if (cmd == "session" and args.copy) else None
        wire_cmd = cmd
        if cmd == "recover":
            # P1.M1.T5.S2 (§4.8.1 C): wire remap (the start-context pattern) + the bounded
            # read: ONE plain send on a fresh connection — NOT the loading-hint wrapper
            # (recover is not an arm), max_reply_bytes at the daemon's 7 MiB cap, never
            # retried (see the ValueError handler below).
            wire_cmd = "editor-recover"
            extra = {"id": args.id} if args.id is not None else None
        if context_route:
            try:  # P1.M1.T2.S5: bounded stdin read BEFORE any socket I/O (empty "" is valid)
                text_in = _read_context_stdin(getattr(sys.stdin, "buffer", sys.stdin))
            except ValueError as exc:
                print(f"voicectl: {exc}", file=sys.stderr)
                return 1
            wire_cmd = "start-context"
            extra = {"context": text_in}
            if cmd == "start-block":
                extra["mode"] = "block"
            elif cmd == "start-stream":
                extra["mode"] = "stream"
        # Per-session mode commands (toggle-*/start-*) take the SAME arm path -> loading hint;
        # start-context rides the same wrapper (cold load ~1–3 s).
        if args.vocab is not None:  # P1.M4.T2.S2: top-level request field, kept with context/mode
            if extra is None:
                extra = {}
            extra["vocab"] = args.vocab
        if wire_cmd == "editor-recover":
            # P1.M1.T5.S2: bounded read at the daemon cap; plain send, no loading hint.
            response = send_command(
                socket_path,
                wire_cmd,
                extra=extra,
                max_reply_bytes=_RECOVERY_REPLY_MAX_BYTES,
            )
        elif wire_cmd == "session":
            # BUG-001 (P1.M2.T1.S3): the session reply is its own (larger) reply class —
            # read at the daemon's shared MAX_SESSION_REPLY_BYTES bound AND required to be
            # COMPLETE (LF-terminated): an over-cap or partial snapshot fails cleanly
            # (stderr + exit 1) with nothing printed and nothing copied. Plain send, no
            # loading hint (same shape as editor-recover).
            response = send_command(
                socket_path,
                wire_cmd,
                extra=extra,
                max_reply_bytes=_SESSION_REPLY_MAX_BYTES,
                require_newline=True,
            )
        elif wire_cmd in ("start", "toggle", "start-context") or wire_cmd.startswith(
            ("start-", "toggle-")
        ):
            response = _send_command_with_loading_hint(socket_path, wire_cmd, extra=extra)
        else:
            response = send_command(socket_path, wire_cmd, extra=extra)
    except (
        OSError
    ) as exc:  # FileNotFoundError / ConnectionRefusedError / PermissionError
        print(f"voicectl: daemon not running ({exc.strerror or exc})", file=sys.stderr)
        return 2
    except ValueError as exc:  # empty / malformed response line
        print(f"voicectl: {exc}", file=sys.stderr)
        if context_route:
            # UNCERTAIN (timeout / malformed reply): the daemon may still complete its fenced
            # start — report, never retry, never fall back to a plain start (§4.8.1 A).
            print(
                "voicectl: context start outcome unknown — not retried; "
                "check 'voicectl status'",
                file=sys.stderr,
            )
        if cmd == "recover":
            # P1.M1.T5.S2: outcome UNKNOWN (wedge / malformed / over-cap line) — report and
            # stop. Never retried, never fallen back to `session`; the read is non-consuming,
            # so the user can simply run it again.
            print(
                "voicectl: recovery read outcome unknown — not retried; the read is "
                "non-consuming, run it again",
                file=sys.stderr,
            )
        return 1

    # 3. Format + print the human result; return the exit code.
    if cmd == "recover":
        # P1.M1.T5.S2 (§4.8.1 C): stdout is EXACTLY the recovered text (print adds the single
        # terminal newline, like `session`) — and ONLY on an ok reply (exit 0): every error
        # row of the PRP table leaves stdout completely EMPTY (not even a newline), warnings/
        # errors are fixed stderr lines. Warnings print FIRST — a `voicectl recover | wl-copy`
        # user still sees them on stderr. An ok reply with empty text (S1 cap path) prints
        # the empty line and exits 0 — the daemon is the source of truth.
        out, lines, code = format_recovery(response, args.id)
        for line in lines:
            print(line, file=sys.stderr)
        if code == 0:
            print(out)
        return code
    text, code = format_result(wire_cmd, response)
    if (
        context_route
        and response.get("ok") is not True
        and str(response.get("error", "")).startswith("unknown command")
    ):
        # P1.M1.T2.S5: an OLD daemon answers "unknown command" — the distinct wire cmd worked
        # as designed: nothing was armed silently. Hint on stderr; no retry, no fallback.
        print(
            "voicectl: this daemon predates context starts (start-context) — update "
            "voice-typing and restart the unit; nothing was armed",
            file=sys.stderr,
        )
    if cmd == "session" and code != 0:
        # Validation 2026-12-16 (Issue 2): a session FAILURE's error text goes to STDERR —
        # stdout stays EXACTLY the session text (empty on failure), so
        # `voicectl session | wl-copy` can never copy an error string. Mirrors recover's
        # stdout-purity discipline (P1.M1.T5.S2): the none-case is a logical failure, not
        # content.
        print(text, file=sys.stderr)
        return code
    if cmd == "session" and code == 0:
        # P1.M6.T2.S3: truncation warning -> STDERR (stdout purity); then either the
        # --copy flow (stage + verify + 'copied N chars') or the plain print below. The
        # none-case never gets here: ok:false -> code 1 from format_result's first branch.
        session = response.get("session") or {}
        if session.get("truncated"):
            dropped = session.get("finals_dropped", 0)
            print(
                f"voicectl: session was truncated ({dropped} finals dropped by the "
                "1 MiB cap; the newest text that fits is shown)",
                file=sys.stderr,
            )
        if args.copy:
            copied, detail = _copy_session_to_clipboard(text)
            if not copied:
                print(f"voicectl: {detail}", file=sys.stderr)
                return 1
            print(f"copied {len(text)} chars")
            return 0
    print(text)
    return code


if __name__ == "__main__":
    # Console-script-style guard (matches voice_typing/cuda_check.py). sys.exit propagates main()'s
    # exit code to the shell. (The [project.scripts] `voicectl` wrapper already does sys.exit(main()).)
    sys.exit(main())

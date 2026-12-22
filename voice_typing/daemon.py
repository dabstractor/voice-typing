"""voice_typing.daemon — recorder construction + callback wiring + listen-forever daemon
(PRD §4.2, §4.4).

SCOPE (P1.M4.T1.S1 + P1.M4.T1.S2):
  - S1: cfg_to_kwargs() + build_recorder() factory + RealtimeSTT→Feedback callback wiring +
    cuda_check-gated CPU fallback. The recorder is constructed ONCE so models stay resident.
  - S2: VoiceTypingDaemon — the listen-forever run() loop (the WhisperX-flaw fix: recorder.text()
    returning is normal SEGMENTATION, never session end), on_final→gate→clean→type→record, the
    listening gate (threading.Event cleared at boot → no hot-mic, PRD §4.9), and start/stop/toggle
    that arm/disarm the mic via set_microphone+abort (models stay resident → instant toggle-on).
  - DONE: control socket, bounded recorder teardown (hard timeout + force-cleanup of worker
    processes) — see _bounded_shutdown(). LATER: precise per-utterance latency timestamps
    (P1.M4.T1.S3). These are NOT in this module yet.

LAZY LOAD (PRD §4.2bis): AudioToTextRecorder.__init__ loads the single Whisper model into resident
memory (GPU VRAM on cuda, RAM on cpu) — seconds of work + VRAM. To avoid taxing the GPU on
boots where voice typing is never used, the recorder is NOT built at daemon boot — it is built lazily on the
FIRST arm (start/toggle) via VoiceTypingDaemon._load_host() (single-flight). A session that never arms
stays at ~0 VRAM; after the first arm the recorder stays resident so re-arms are instant.

CPU FALLBACK (PRD §4.4): cfg_to_kwargs() resolves device/compute_type/model via
voice_typing.cuda_check.resolve_device_and_models(), which returns the cuda config when
ctranslate2 sees a GPU, else the PRD §4.4 CPU_FALLBACK (cpu/int8/tiny.en) wholesale. This is
applied BEFORE construction so the recorder is built for the right device the first time. Rev 2
(PRD §4.2quater) has ONE model: cfg.asr.lite_model — cuda_check maps it to the CPU substitute
tiny.en on no-CUDA, and cfg_to_kwargs fills BOTH the model= and realtime_model_type= slots from
that single resolved value (use_main_model_for_realtime=True skips the separate realtime engine —
verified against RealtimeSTT v1.0.2).

  KNOWN LIMITATION (not fixed here): resolve_device_and_models() probes the CUDA DRIVER only
  (ctranslate2.get_cuda_device_count) — it does NOT load cuDNN. A missing libcudnn_ops.so.9
  therefore still yields "cuda-ok", and the failure surfaces later at recorder CONSTRUCTION
  (WhisperModel load), not at resolve. A construction-failure→CPU retry is a robustness hook for
  main() (P1.M4.T3.S1) or a future task; S1 applies ONLY the verdict-based fallback above.

DEFENSIVE KWARGS (PRD §4.4 note + §8 risk "API drift"): RealtimeSTT's constructor changes across
versions. _filter_kwargs_to_signature() inspects AudioToTextRecorder.__init__'s signature and
DROPS any kwarg we computed that isn't accepted, logging a WARNING per dropped key — so an
unknown kwarg is logged-and-skipped, never a TypeError crash.

TWO ITEM CORRECTIONS vs PRD §4.4 (verified against installed RealtimeSTT v1.0.2 — see
plan/.../P1M4T1S1/research/daemon_recorder_wiring_verification.md §1):
  (a) silero: pass silero_backend="auto" (modern control; default, prefers a bundled CPU ONNX
      → already avoids the torch-hub download). DROP the legacy silero_use_onnx=True.
  (b) ensure_sentence_starting_uppercase=False + ensure_sentence_ends_with_period=False so
      textproc (P1.M2.T2.S1) owns cleanup (avoid double capitalization/period processing).

CONSUMES:
  - voice_typing.config.VoiceTypingConfig (P1.M2.T1.S1): cfg.asr.* / cfg.output.append_space /
    cfg.filter (READ ONLY — never mutated).
  - voice_typing.cuda_check (P1.M1.T2.S2): resolve_device_and_models(), CUDA_DEFAULTS, CPU_FALLBACK.
  - voice_typing.feedback.Feedback (P1.M3.T2.S1): update_partial(text), set_phase(phase) (wired by
    S1's _build_callbacks) + record_final(text), set_listening(bool) (driven by S2's daemon).
  - voice_typing.textproc (P1.M2.T2.S1): clean(text, cfg.filter) — the gate inside on_final.
  - voice_typing.typing_backends (P1.M3.T1.S1): make_backend(cfg.output).type_text(text).
CONSUMED BY:
  - the daemon main loop (P1.M4.T1.S2 + P1.M2.T1.S1): VoiceTypingDaemon builds the recorder LAZILY on first arm via _load_host() (§4.2bis), not in __init__.
  - the control socket (P1.M4.T2.S1): VoiceTypingDaemon.toggle/start/stop/is_listening/
    uptime_s/request_shutdown.
  - the daemon entry point (P1.M4.T3.S1): VoiceTypingDaemon.run() under `if __name__ == "__main__":`.
  - install.sh CUDA smoke (P1.M6.T1.S1): may import cfg_to_kwargs.
MEDIA DUCKING (PRD §4.2quinquies, P1.M2.T3.S1): while armed, the daemon ducks the user's media
(mpris tier pauses playing players; volume tier lowers the sink) and releases it on EVERY disarm
path. Engage happens at ONE choke point — _arm()'s set_listening(True) toast site (covers every
arm: start, toggle, warm/cold). Release happens at _disarm()'s set_listening(False) (which manual
stop/toggle-off immediate + graceful-drain completion + idle auto-stop + Rev-3 HALT all funnel
into), in request_shutdown() (quit + SIGTERM), and in _handle_dead_host() (child death while
ducked — that path fires the stop toast WITHOUT _disarm). cancel() must NEVER release: Backspace-
cancel keeps the mic hot. All dispatch is non-blocking: every seam calls the injected/self-built
AsyncDucker (ducking_async.py), whose engage()/release() return immediately — the subprocess work
runs on its vt-ducking worker — because _arm()/_disarm()/_handle_dead_host() run UNDER self._lock
and nothing blocking may ever be added there (the NEW-2 control-lock wedge class). cfg.audio
duck_mode="off" ⇒ self._ducker is None ⇒ every seam no-ops: behavior byte-identical to
pre-D1. (The SHIPPED default is "mpris" since P1.M2.T4 — a default-config daemon builds a
ducker; "off" restores the pre-D1 behavior exactly.) Ducking is an enhancement, NEVER a gate: a dispatch
failure is one WARNING and the arm proceeds. Feedback.set_ducked() mirrors the DESIRED state at
each seam ("ducked" in state.json — the crash-safety signal T3.S2's boot self-heal reads).
CRASH SAFETY (PRD §4.2quinquies, P1.M2.T3.S2): the boot reads the persisted `ducked` flag BEFORE
any Feedback write (the boot set_models_loaded write would clobber it to the seeded False) and,
when set, spawns the one-shot vt-duck-heal thread (ducking_heal.heal, force=True). shutdown()
ends with a bounded ducker.flush(2.0) so S1's async release lands before process exit, and the
systemd unit's ExecStopPost runs `python -m voice_typing.ducking_heal` on every stop (flag-gated:
no-ops unless a crash left the flag set).

PURE IMPORTS at module top (inspect, logging, threading, time, typing, voice_typing.config,
voice_typing.cuda_check, voice_typing.textproc, voice_typing.typing_backends — all cheap stdlib +
already-landed pure-stdlib modules; plus the ducking stack audio_ducking/ducking_async/
ducking_mpris/ducking_volume, equally cheap — all pure-python, no torch). RealtimeSTT is
imported LAZILY inside build_recorder so `import voice_typing.daemon` stays cheap and unit tests
never touch torch/ctranslate2. Feedback is imported only under TYPE_CHECKING. The daemon class
holds self._recorder as a REFERENCE, never importing AudioToTextRecorder (so import purity holds).

DELIVERY — GENERIC ONLY (P1.M1.T1.S2 detach): output.delivery has ONE constructible value,
"stream-edit" — "bulk-text" is REJECTED at config load (P1.M1.T1.S1). Output is stream
partials/finals (output.streaming) or explicit block accepted-final-only, selected per arm via
the -stream/-block commands; keyboard injection via output.backend (wtype|ydotool|null). The
Rev-4 bulk-text experiment (PRD §4.2sexies) is RETIRED: its daemon wiring is removed and
bulk_controller/ime/* survive only as lab references. Native editor routing (PRD §4.8.1) will
be a SEPARATE opt-in integration — it is NOT an output.delivery backend.
- RECOVERY — SESSION MEMORY (PRD §4.2sexies R.6, P1.M6.T2.S2): the daemon holds the last
  nonempty arm→disarm session in a pure-memory leaf store (voice_typing/session_recovery.py —
  own lock, no persistence, no crash recovery, cleared at exit via request_shutdown() →
  clear()). Hooks are 1-3-line insertions AFTER the existing gates (the listening gate, the
  cancel-suppression window, the rejected-final block) in BOTH delivery modes: stream-edit
  (on_final accepted → note_final after record_final; rejected block top → note_rejected;
  _on_partial → note_tail(self._stream.tail); legacy cancel → note_cancel). The exclusion
  rules are inherited from gate placement, never duplicated. Cap: 2 sessions × 1 MiB UTF-8, code constants — on overflow the newest
  complete text that fits is kept (whole oldest items dropped first; only a lone oversized
  item is sliced at a codepoint boundary), with truncated=True + finals_dropped reported.
  The close-time INFO line carries counts/times ONLY (never session text — R.5/R.6); the one
  text exit point is session_snapshot(), pulled by T2.S3's `voicectl session [--copy]`.
"""

from __future__ import annotations

import collections
from dataclasses import dataclass, field
import inspect
import json
import logging
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import TYPE_CHECKING, Any, Callable

import voice_typing.prompt_engine as prompt_engine
import voice_typing.session_recovery as session_recovery
import voice_typing.streaming as streaming
import voice_typing.textproc as textproc
import voice_typing.typing_backends as typing_backends
from voice_typing import cuda_check
from voice_typing.config import VoiceTypingConfig
from voice_typing.editor_protocol import (
    END_REASONS,
    MAX_FRAME_BYTES,
    START_CAP_S,
    ThreadTimers,
    WRITE_CAP_S,
    FrameError,
    FrameReader,
    OwnerPump,
    ProtocolError,
    PumpClosed,
    encode_line,
    is_uuid_v4,
    native_error_reply,
    remaining,
    send_line_capped,
    validate_event,
    validate_request,
    write_reject,
)

# P1.M1.T3.S4 (§4.8.1 B): native owner reservation + startup fence — the pure state machine the
# daemon drives under _lock (this module owns the LOCKING, never the module itself).
from voice_typing.editor_session import (
    EndRecord,
    EnqueueOutcome,
    NativeReservation,
    PartialSlot,
    NativeReserveResult,
    OfferQueue,
    Owner,
    Stage,
)

# P1.M2.T7.S2: passive evdev Backspace-cancel listener (PRD §4.2quater). Pure-python import —
# evdev pulls no torch/RealtimeSTT into the daemon process (import-purity rule, §4.2bis).
from voice_typing.key_listener import KeyListener
from voice_typing.recorder_host import (
    FinalClass,
    RecorderHost,
)  # P1.M3.T2.S2: child-subprocess recorder owner; FinalClass = T4.S3 relay classes (T4.S4)

# P1.M2.T3.S1: the media-ducking stack (PRD §4.2quinquies). All four modules are
# stdlib+subprocess-light — the import-purity rule holds (RealtimeSTT stays lazy inside
# build_recorder; these import no torch/RealtimeSTT). S1 owns AudioDucker (FROZEN), S2/S3 own the
# tier backends, S4 owns AsyncDucker; this module only CALLS them (via _build_default_ducker +
# the _duck_engage/_duck_release dispatch helpers).
from voice_typing.audio_ducking import AudioDucker
from voice_typing.ducking_async import AsyncDucker
from voice_typing.ducking_mpris import MprisBusctlBackend
from voice_typing.ducking_volume import WpctlVolumeBackend
import voice_typing.ducking_heal as ducking_heal  # crash-safety heal (P1.M2.T3.S2; stdlib-light)

# P1.M4.T2.S2 (PRD §4.11): the personal-vocabulary store — ControlServer re-validates the
# request field "vocab" BEFORE any arm state change (architecture contract 6). Stdlib-only
# module (json/os/tempfile/pathlib/fcntl): the import-purity rule holds, no torch/RealtimeSTT.
from voice_typing.vocabulary import VocabularyError, correct, default_store

if TYPE_CHECKING:
    # Type hint only — never executed at runtime, so importing daemon.py is safe even while
    # feedback.py (P1.M3.T2.S1) is still absent. S1 wires only update_partial + set_phase;
    # S2's VoiceTypingDaemon also calls record_final + set_listening.
    from voice_typing.feedback import Feedback
    from voice_typing.typing_backends import TypingBackend

logger = logging.getLogger(__name__)

# PRD §4.4 — fixed VAD/timing/silero values NOT exposed in config.toml. Tuning these is a
# deliberate code change (they are tightly coupled to the segmentation UX + the torch-hub
# avoidance). Mirrors the PRD §4.4 block with the two item corrections applied.
_FIXED_KWARGS: dict[str, Any] = {
    "enable_realtime_transcription": True,
    "min_length_of_recording": 0.3,
    "min_gap_between_recordings": 0.0,  # resume listening immediately
    "silero_sensitivity": 0.4,
    "webrtc_sensitivity": 3,
    "silero_backend": "auto",  # item correction (a); avoids torch-hub download
    "spinner": False,
    "use_microphone": True,  # False + feed_audio() in tests (P1.M7.T2.S1)
    "ensure_sentence_starting_uppercase": False,  # item correction (b); textproc owns cleanup
    "ensure_sentence_ends_with_period": False,
    "no_log_file": True,  # bugfix Issue 1: suppress RealtimeSTT's unbounded realtimesst.log (PRD §4.2 sole path = stderr→journald)
}

# Which realtime-partial callback to wire. PREFERRED: stabilized (more accurate, slight delay).
# If stabilized proves too laggy, change this constant to "on_realtime_transcription_update"
# (faster, rougher) — single source so the swap is a one-line change (PRD §4.2; item contract).
_PARTIAL_CALLBACK_ATTR = "on_realtime_transcription_stabilized"

# PRD §4.2sexies R.8 (BUG-002 remediation): the partial-source SELECTOR. RealtimeSTT 1.0.2
# fires BOTH legacy callbacks in the same eligible decode, so a build must register EXACTLY
# ONE. The choice travels as picklable DATA across the spawn boundary (daemon __init__ ->
# RecorderHost -> ctx.Process args -> _worker_main -> build_recorder/_construct) because a
# parent-side monkeypatch of _PARTIAL_CALLBACK_ATTR never reaches the fresh child interpreter.
# _PARTIAL_CALLBACK_ATTR stays the DEFAULT resolved key: the default "stabilized" build is
# byte-identical to the pre-selector dict; the G5 lab (P1.M2.T1.S4/S6) flips it per arm, and
# the final selection (P1.M2.T2.S3) — if it flips the default — flips it HERE in the same
# change as the stream-edit decision. One definition; the build site never re-types the keys.
_PARTIAL_SOURCES = {
    "plain": "on_realtime_transcription_update",
    "stabilized": "on_realtime_transcription_stabilized",
}

# Mic-health probe TTL (bugfix Issue 3 / P1.M2.T2.S1): re-probe at most once every 30s so _arm()
# does NOT pay the ~40ms PyAudio init on every keystroke. _refresh_mic_status() skips the probe
# when the last probe is within this window; __init__ (force=True) and explicit force=True bypass it.
_MIC_PROBE_TTL_S: float = 30.0

# Cold first-arm model-load toast (PRD §4.2bis lazy load). The FIRST arm of a session blocks
# ~1–3 s while the recorder-host child loads the Whisper models. To make that gap visible (the
# hotkey would otherwise look dead), the daemon fires this transient hyprctl toast BEFORE the load
# (Feedback.notify). The load is then confirmed by the normal 'Recording' start toast from
# set_listening. Warm arms (models already resident) reply in ms and skip this toast — only the
# 'Recording' start toast fires. See _load_host.
_COLD_LOAD_NOTIFY_LOADING = "Loading…"

# Graceful-stop drain timeout (seconds). When the user stops mid-utterance we do NOT abort — we let
# the run loop's blocked text() return the natural final (the large model finishes + on_final types
# it), THEN disarm. This is the max we'll wait for that final before the drain watchdog aborts the
# blocked text() so the stop can't hang (no pending utterance / model wedged). Comfortably covers
# post_speech_silence_duration (~0.8s trailing silence to trigger finalization) + the model's
# transcription time (~0.5–1.5s); raise if you load a much larger model.
_DRAIN_TIMEOUT_S: float = 5.0

# P1.M1.T4.S5 (PRD §4.8.1 B): the TOTAL post-drain ACK settlement budget for a native
# editor session's queued offers (a code constant, not config). Applied only AFTER the
# bounded ASR drain completes; a native stop/idle waits at most this long for the editor's
# ACKs before ending with reason 'timeout'. Waiting is a timer handle + pump kicks — never
# Event.wait(), never a settlement thread.
NATIVE_SETTLE_TIMEOUT_S: float = 5.0

# P1.M1.T4.S5 vocabularies (both subsets of END_REASONS — terminate()/revoke() raise on
# anything else): what native_stop / native_lost may record. Lease expiry is 'timeout'.
_STOP_REASONS = frozenset({"stopped", "idle"})
_LOSS_REASONS = frozenset({"target_lost", "disconnected", "timeout"})

# P1.M1.T4.S6 (PRD §4.8.1 C): recovery-hint vocabulary for the status `native` block and the
# teardown state. Codes only — never dictated text.
NATIVE_HINT_NONE = "none"
NATIVE_HINT_RECOVER = "recover"  # unconfirmed text is retained
NATIVE_HINT_RECOVER_MAYBE_APPLIED = (
    "recover_maybe_applied"  # … and an edit may have landed
)

# Desktop warning is attempted ONLY when the transport itself is gone (disconnected / a lease
# or settle timeout): the editor UI may be gone, so the daemon warns on the desktop instead.
# `target_lost` arrives over a LIVE transport (the editor warns itself); stopped / cancelled /
# shutdown are user actions; load_failed leaves the transport alive — a second popup is noise.
_NATIVE_DESKTOP_WARN_REASONS = frozenset({"disconnected", "timeout"})
_NATIVE_WARN_TEXT = {
    # Fixed, transcript-free templates; the only variable is the OPAQUE session UUID.
    "disconnected": "Dictation stopped: editor connection lost. Start again in your editor.",
    "timeout": "Dictation stopped: editor stopped responding. Start again in your editor.",
}
# Everything except stopped / idle: an abnormal end logs at WARNING (journal-worthy).
_NATIVE_ABNORMAL = frozenset(
    {
        "cancelled",
        "timeout",
        "target_lost",
        "disconnected",
        "delivery_failed",
        "load_failed",
        "shutdown",
    }
)


@dataclass(frozen=True)
class NativeEndFacts:
    """Transcript-free facts stashed by _end_native_locked for T4.S6 (the `ended` frame +
    desktop hints). reason = the EndRecord.reason actually recorded; revoked = the
    OfferQueue.revocation_reason at end (None = delivery was never revoked); recoverable =
    OfferQueue.drain_pending() at end (some accepted final is not known applied). Codes,
    codes and a boolean only — never recognition text (G6)."""

    reason: str
    revoked: str | None
    recoverable: bool


def native_end_hint(
    reason: str, snapshot: "session_recovery.NativeRecoverySnapshot | None"
) -> tuple[bool, str]:
    """P1.M1.T4.S6 (pure): (recoverable, hint) from the recovery snapshot taken AFTER
    end_session (§4.8.1 C). None → nothing retained → not recoverable. A `cancelled`
    session is NEVER advertised as recoverable — the user asked to drop the words — unless
    an edit may already have landed (snapshot.possibly_applied), which MUST be reported.

    SHUTDOWN EXCEPTION (BUG-003 / P1.M1.T3.S1): reason 'shutdown' NEVER advertises recovery —
    request_shutdown()/shutdown() expire the recovery store at exit (_native_expire_at_exit)
    immediately after this hint is computed, so a `recoverable:true` end would point the editor
    at `voicectl recover <id>` against a daemon that no longer holds the text (PRD §4.8.1 B:
    shutdown cleans up "without promising a recoverable drain"; §4.8.1 C: no durable recovery
    past restart). The `ended` frame therefore carries recoverable:false and no hint, with or
    without an unsettled offer. NativeEndState.possibly_applied still reports whether an offer
    write was attempted; lack of recovery does NOT prove an edit was unapplied.
    """
    if reason == "shutdown":
        # BUG-003 (P1.M1.T3.S1): request_shutdown()/shutdown() expire the native recovery store at
        # exit (_native_expire_at_exit), so a `recoverable:true` end would point the editor at
        # `voicectl recover <id>` against a daemon that no longer holds the text (PRD §4.8.1 B:
        # shutdown cleans up "without promising a recoverable drain"; §4.8.1 C: no durable recovery
        # past restart). The possibly-applied diagnostic stays truthful in NativeEndState — lack of
        # recovery does NOT prove an edit was unapplied.
        return False, NATIVE_HINT_NONE
    if snapshot is None:
        return False, NATIVE_HINT_NONE
    if reason == "cancelled" and not snapshot.possibly_applied:
        return False, NATIVE_HINT_NONE
    if snapshot.possibly_applied:
        return True, NATIVE_HINT_RECOVER_MAYBE_APPLIED
    return True, NATIVE_HINT_RECOVER


def build_ended_frame(session_id: str, reason: str, recoverable: bool) -> dict:
    """P1.M1.T4.S6 (pure): the §4.8.1 B `ended` frame — EXACTLY these four keys (the v1
    codec rejects a 5th). Built ONLY here; consumers send state.frame() verbatim."""
    return {
        "event": "ended",
        "id": session_id,
        "reason": reason,
        "recoverable": bool(recoverable),
    }


@dataclass(frozen=True)
class NativeEndState:
    """Transcript-free end state of ONE native session (P1.M1.T4.S6). Built under _lock in
    the terminal action; consumed off-lock by on_end's caller, the teardown callback, status
    and the desktop warning. reason = EndRecord.reason (the wire `ended.reason`,
    codec-validated); cause = EndRecord.cause (fixed code); recoverable/hint follow the
    recovery store AFTER end_session (recover(sid) is the truth); possibly_applied = an
    offer write was attempted without a verified ACK. Codes/ids/booleans only — never text.

    HANDOFF — CONSUMER CONTRACT (P1.M1.T4.S7 owner-connection pump; verbatim):
      d.set_native_teardown(cb)  — ONE daemon-level hook; cb(NativeEndState) fires exactly
          once per ended session, off-lock, AFTER on_end(EndRecord) and AFTER
          NativeRecovery.end_session — i.e. recover(id) is final.
          In cb: `pump.send_event(state.frame())` (the `ended` frame — EXACTLY
          {"event","id","reason","recoverable"}), then close the owner connection /
          retire pump timers. Do NOT build the frame yourself.
          `finishing` stays the pump's: emit {"event":"finishing","id":…} ONCE on
          _native_offer_evt wake while d._native.stage is DRAINING (S5 handoff). The daemon
          core never writes to the socket.
          Keep passing on_end=… to reserve_native if you need the raw EndRecord (cause,
          stage, ended_at).
      d.native_last_end() → NativeEndState | None (lock-free) for diagnostics;
          status["native"] for the CLI.
      P1.M1.T5.S1 (owner-only capped recovery reply): no new API — after end_session the
          snapshot is immutable: active_id() == id → busy; recover(id or None) → None →
          not_found; else {ok, id, text, truncated, possibly_applied} from
          NativeRecoverySnapshot (≤ 1 MiB escaped). Daemon exit clears the store (no durable
          recovery promised). A `shutdown` end therefore always carries recoverable == false /
          hint 'none' (BUG-003) — never a recovery promise. Use state.hint only for hints,
          never for the reply.
      Adapters (P1.M2.T1/T2): on `ended` with reason ∉ {stopped, idle} show the editor-side
          warning; with recoverable == true append "Unconfirmed text: voicectl recover <id>"
          (§4.8.1 C wording). For reason 'shutdown' do NOT render a recovery command
          (recoverable is always false there); the shutdown warning must not claim the words
          were definitely not typed.
    """

    session_id: str
    reason: str
    cause: str | None
    recoverable: bool
    possibly_applied: bool
    hint: str

    def frame(self) -> dict:
        """PRD §4.8.1 B — EXACTLY the four codec keys; the pump sends this verbatim."""
        return build_ended_frame(self.session_id, self.reason, self.recoverable)

    @property
    def desktop_warning(self) -> str | None:
        """The §4.8.1 C desktop warning text — ONLY for a lost transport (the editor UI may
        be gone); None for every other reason. Fixed template + the opaque session id.
        EXCEPTION: reason 'disconnected' with cause 'host-died' is the RECORDER child's
        death, not the editor transport's — the editor link is still alive, so the editor
        warns itself from the `ended` frame and a desktop popup would be noise."""
        if self.reason not in _NATIVE_DESKTOP_WARN_REASONS or self.cause == "host-died":
            return None
        msg = _NATIVE_WARN_TEXT[self.reason]
        if self.recoverable:
            msg += f" Unconfirmed text: voicectl recover {self.session_id}"
            if self.possibly_applied:
                msg += " (may already be partially typed)"
        return msg


# ---------------------------------------------------------------------------
# P1.M1.T5.S1 (PRD §4.8.1 C): the owner-only capped recovery reply (`editor-recover`).
# Pure module-level helpers: the wire layer only SELECTS (store public API) and BUILDS
# (immutable snapshot -> reply dict); it never types, copies, replays, clears, or logs text.
# ---------------------------------------------------------------------------

MAX_RECOVERY_REPLY_BYTES: int = (
    7 << 20
)  # §4.8.1 C — escaped JSON line INCLUDING '\n' (code constant, NOT config)

# BUG-001 / P1.M2.T1.S2: the legacy `session` reply's OWN bound — the SECOND compatibility reply
# (with editor-recover) that exceeds the 32 KiB live-frame cap. Same 7 MiB value (escaped JSON line
# INCLUDING '\n'): a completed session holds ≤ 1 MiB UTF-8 (session_recovery._MAX_SESSION_BYTES) and
# C0 escapes expand a byte at most 6× (\u00XX), so ~6.01 MiB is the largest legitimate line. Named
# separately so the two compatibility replies can diverge without touching each other. Code constant,
# NOT config. P1.M2.T1.S3 binds ctl's session reader to THIS same limit.
MAX_SESSION_REPLY_BYTES: int = MAX_RECOVERY_REPLY_BYTES

_RECOVER_KEYS = frozenset(
    {"cmd", "id"}
)  # the ONLY keys an editor-recover request may carry


def _encode_reply_line(reply: dict) -> bytes:
    """The COMPATIBILITY replies' OWN line encoding — escaped JSON + '\\n' (BUG-001/§4.8.1 C).

    NOT editor_protocol.encode_line: that encoder is bounded by MAX_FRAME_BYTES (32 KiB)
    for LIVE frames. TWO replies use THIS encoder instead — the native `editor-recover`
    reply (§4.8.1 C, bounded at MAX_RECOVERY_REPLY_BYTES) and the legacy `session` reply
    (BUG-001, bounded at MAX_SESSION_REPLY_BYTES) — both 7 MiB, newline included, encoded
    with ensure_ascii=False. Defence-in-depth: worst-case escaping is 6× (a 1-byte control
    char -> the 6-byte \\u00XX sequence) and the store caps text at 1 MiB UTF-8, so the
    largest reply the default store can produce is ~6.01 MiB < 7 MiB."""
    return (json.dumps(reply, ensure_ascii=False) + "\n").encode("utf-8")


def build_recovery_reply(
    snapshot, *, max_bytes: int = MAX_RECOVERY_REPLY_BYTES
) -> dict:
    """P1.M1.T5.S1 (pure): the §4.8.1 C recovery reply from a NativeRecoverySnapshot —
    EXACTLY the five keys {ok, id, text, truncated, possibly_applied} (final_count /
    end_reason / ended_monotonic are diagnostics, never on the wire).

    The encoded line (escaped JSON + '\\n', via _encode_reply_line) is bounded at
    max_bytes: while it does not fit, clip ``text`` UTF-8-safely KEEPING ITS START
    (session_recovery._fit_text) and force truncated=True. Deterministic; terminates
    (each pass at least halves the text — 1 MiB reaches "" in ≤ 21 passes)."""
    reply = {
        "ok": True,
        "id": snapshot.session_id,
        "text": snapshot.text,
        "truncated": bool(snapshot.truncated),
        "possibly_applied": bool(snapshot.possibly_applied),
    }
    for _ in range(64):
        if len(_encode_reply_line(reply)) <= max_bytes:
            return reply
        text = reply["text"]
        reply["text"] = session_recovery._fit_text(text, len(text.encode("utf-8")) // 2)
        reply["truncated"] = True
    raise AssertionError(
        "recovery reply did not converge"
    )  # unreachable: halving ⇒ ≤ ~21 passes


def select_native_recovery(store, session_id):
    """P1.M1.T5.S1 (pure w.r.t. the store's public API; no I/O, no logs): the §4.8.1 C
    selection order — ("busy", None) when store.active_id() == session_id (decided by
    active_id(), NEVER by recover(), which returns a live snapshot for the active id);
    ("not_found", None) when store.recover(session_id) is None; else ("ok", snapshot).
    An omitted id selects the store's LATEST ENDED session (never the active one)."""
    if session_id is not None and store.active_id() == session_id:
        return "busy", None
    snapshot = store.recover(session_id)
    return ("ok", snapshot) if snapshot is not None else ("not_found", None)


@dataclass(frozen=True)
class NativeStatus:
    """The `native` block of status_snapshot() (P1.M1.T4.S6): an immutable value published
    under _lock and read lock-free as ONE reference — the ENDED reservation stays in
    self._native (tombstoned), so status must never read that attribute lock-free. Codes /
    the opaque session id only — never dictated text (§4.8.1 C)."""

    state: str  # "inactive" | "starting" | "listening" | "draining" | "ended"
    session_id: str | None
    reason: str | None
    recoverable: bool
    hint: str | None

    @classmethod
    def inactive(cls) -> "NativeStatus":
        return cls("inactive", None, None, False, None)

    def as_dict(self) -> dict:
        return {
            "state": self.state,
            "id": self.session_id,
            "reason": self.reason,
            "recoverable": self.recoverable,
            "hint": self.hint,
        }


# Cancel-suppression window bound (the Backspace stuck-suppression bug). cancel() latches
# _cancel_suppress_final, and ONLY the child's MARKED sentinel final (or a fresh _arm()) was
# allowed to clear it — if the sentinel was LOST (a cancel landing while the child sat BETWEEN
# text() cycles was wiped by the fresh-marker clears; see recorder_host's stale-signal check,
# which now closes that at the source), the window stayed latched FOREVER: every later final
# was silently dropped (no commit, no reset_boundary), the streaming tail accumulated across
# utterances, and everything dictated after the Backspace kept rewinding to the edit point.
# This constant is the daemon-side backstop: the sentinel is emitted within ~0.5 s (0.2 s
# handler poll + the abort), and a racing REAL final of the cancelled utterance lands within
# ~2 s (the large model finishing) — both far inside this bound, which matches
# _DRAIN_TIMEOUT_S, the repo's existing "no final is coming" budget. A final arriving past
# it cannot belong to the cancelled utterance (its audio was discarded at cancel time), so
# on_final closes the window and PROCESSES it.
_CANCEL_SUPPRESS_TIMEOUT_S: float = 5.0

# Fenced start seam (P1.M1.T2.S3 — §4.8.1 "confirmed seed before capture"). The native start cap
# is a TOTAL start deadline (single-flight load + confirmed prompt prime + commit), not per-step;
# the prime wait is additionally bounded by its own budget (mirrors recorder_host's prime default)
# so a slow prime can never consume the whole deadline.
_START_DEADLINE_S: float = 30.0
_PRIME_BUDGET_S: float = 5.0

# P1.M1.T3.S4: active + recently ended native ids → duplicate_id ("reject an id already active or
# retained", §4.8.1 B). Retention is a bounded deque (memory-only; no recovery store — T4.S1).
_NATIVE_ID_MEMORY: int = 8
# ArmOutcome.reason → ended.reason for a native start (§4.8.1 B ended reasons; fixed codes only).
_NATIVE_START_FAILURE = {
    "load-failed": "load_failed",
    "seed-unconfirmed": "load_failed",
    "prompt-unconfirmed": "load_failed",
    # P1.M4.T5.S1: the handshake already refuses an unknown adapter profile BEFORE
    # reserving; this backstop only covers a profile vanishing between the handshake
    # and the arm — end PROMPTLY, never park until the 30 s Start cap.
    "vocab-unknown": "load_failed",
}


def _partial_wire_text(text: str) -> str:
    """A partial as the wire carries it: DISPLAY-ONLY, never text to apply. Control
    characters (newlines, tabs — an inline ghost is one line) become spaces; stripped;
    capped at 1000 code points (<= 4 KiB UTF-8, the frame bound)."""
    cleaned = "".join(" " if (ord(ch) < 0x20 or ch == "\x7f") else ch for ch in text)
    return cleaned.strip()[-1000:]


@dataclass
class _NativeSession:
    """ONE owner connection's live native v1 session (P1.M1.T4.S7). Created on the connection
    thread by ControlServer._native_handshake; the same thread runs _run_native_session until
    the pump threads are joined. Flags are guarded by `lock` (the session tick and the S6
    teardown hook run on different threads); `inbox` is the pump-reader → session-thread
    command handoff (append on the reader thread, drain in step()). NEVER a socket write
    outside OwnerPump.send_event (CRITICAL #2: one writer — the pump's)."""

    sid: str  # the client's UUIDv4 == reservation id
    token: int  # daemon owner token — THE fence on every call
    pump: Any = None  # editor_protocol.OwnerPump (single writer)
    inbox: "collections.deque" = field(default_factory=collections.deque)
    inbox_evt: threading.Event = field(default_factory=threading.Event)
    started: bool = False  # begin_native_start() returned True
    listening_sent: bool = False  # `listening` emitted (on_committed, once)
    finishing_sent: bool = False  # `finishing` emitted (once; tick OR hook backstop)
    seed_empty: bool = True  # handshake's normalized context was ""
    context_prompt_enabled: bool = True  # cfg.asr.context_prompt at handshake
    ended: Any = None  # NativeEndState set by the S6 teardown hook
    done: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(
        default_factory=threading.Lock
    )  # guards the flags only

    # --- the session tick (connection thread; also unit-testable directly) --------

    def step(self, d: "VoiceTypingDaemon") -> None:
        """ONE tick, no sleeping: drain owner commands, then ONE d._lock hold decides
        (stage transitions + begin_offer — CRITICAL #4), and everything that can block or
        write happens after release (CRITICAL #3/#9). Order is load-bearing: `finishing`
        is decided in the SAME hold that would begin an offer, and an observed DRAINING
        defers the offer to the next tick — finishing is ordered before any final
        accepted during that drain. ACK-deadline checks run only while an offer is
        outstanding (each with the settle kick the S5 contract requires)."""
        self._drain_inbox(d)
        with d._lock:
            live = d._native_owner_live_locked()
            r = d._native
            stage = r.stage if live else None
            q = d._native_queue if live else None
            now = d._native_clock()
            due_finish = stage is Stage.DRAINING and not self.finishing_sent
            attempt = None if (q is None or due_finish) else q.begin_offer(now)
            revoked = bool(q.revoked) if q is not None else False
            revocation_reason = q.revocation_reason if revoked else None
            origin = (
                q.revocation_origin if revoked else None
            )  # BUG-002: "queue_fault" | "external"
            outstanding = q.outstanding is not None if q is not None else False
            # 2026-11-30 native streaming: a partial frame goes out ONLY with nothing unsettled —
            # it previews the words that will land at the CURRENT caret, i.e. after every final
            # has been offered and ACKed (a partial queued behind a final would be misplaced).
            partial_idle = bool(
                stage is Stage.LISTENING
                and attempt is None
                and not outstanding
                and not due_finish
                and q is not None
                and q.pending_count == 0
            )
            slot = (
                r.partial if live else None
            )  # the reservation's slot (its own tiny lock)
        if due_finish:
            with self.lock:
                first = not self.finishing_sent
                self.finishing_sent = True
            if first:
                self._send({"event": "finishing", "id": self.sid})
        if attempt is not None:  # mark-before-write: finish_offer AFTER the queue put
            ok = self._try_send(attempt.event())
            with d._lock:
                qn = d._native_queue
                if qn is not None:
                    qn.finish_offer(ok)
        if outstanding or attempt is not None:
            with d._lock:
                qn = d._native_queue
                if qn is not None:
                    qn.check_deadline(d._native_clock())
            d.native_settle_kick(token=self.token)  # off-lock; without it `ended` waits
        if partial_idle and slot is not None:
            text = slot.take()
            if text is not None:
                self._send({"event": "partial", "id": self.sid, "text": text})
        if revoked and live and str(getattr(origin, "value", origin)) == "queue_fault":
            # CRITICAL #12 (preserved, BUG-002 narrowed): only a CURRENT queue SELF-fault
            # (overflow / stale or invalid ACK / failed or uncertain write / ACK deadline)
            # terminates the session fast. An EXTERNAL revocation (native_lost / cancel /
            # settle / pump lease) is intentional — terminating here would kill the recovery-
            # only drain mid-utterance (the in-flight final ends recoverable:false and
            # editor-recover → not_found). The stage machine finishes an external-revocation
            # drain instead: the bounded ASR watchdog → _complete_drain → _disarm →
            # _native_mic_closed_locked (q.revoked) ends ONCE with the revocation reason and
            # recoverable per retained text. No ACK settlement, no offer on a revoked queue
            # (S1: post-revoke begin_offer → None / ack → IGNORED / check_deadline → False).
            reason = (
                revocation_reason
                if revocation_reason in END_REASONS
                else "delivery_failed"
            )
            # native_lost() validates _LOSS_REASONS only — a queue revocation's reason
            # (delivery_failed/timeout) ends through the generic terminate funnel instead;
            # the queue already revoked itself (recovery retains whatever is unsettled).
            d.terminate_native(reason, cause="queue-revoked", token=self.token)

    def _drain_inbox(self, d: "VoiceTypingDaemon") -> None:
        """Owner commands from the pump reader (S5 contracts, token-fenced; short lock
        holds, no socket I/O — the pump's shutdown is a queue put)."""
        self.inbox_evt.clear()
        while True:
            try:
                obj = self.inbox.popleft()
            except IndexError:
                return
            cmd = obj.get("cmd")
            if cmd == "applied":
                with d._lock:
                    q = d._native_queue
                    if q is not None:
                        q.ack(obj, now=d._native_clock())
                d.native_settle_kick(token=self.token)
            elif cmd == "stop":
                d.native_stop("stopped", token=self.token)
            elif cmd == "cancel":
                d.native_cancel(token=self.token)
            elif cmd == "lost":
                d.native_lost("target_lost", "owner-request", token=self.token)

    def on_committed(self, out: "ArmOutcome") -> None:
        """The native-start worker's commit callback (off-lock, before the park): emit
        `listening` from the committed ArmOutcome with ZERO tick delay — before any final
        can exist, since capture opens only after LISTENING (CRITICAL #4)."""
        with self.lock:
            first = not self.listening_sent
            self.listening_sent = True
        if first and self.ended is None:
            self._send(
                _listening_frame(
                    self.sid,
                    out,
                    seed_empty=self.seed_empty,
                    context_prompt_enabled=self.context_prompt_enabled,
                )
            )

    def _send(self, obj: dict) -> None:
        """Queue ONE daemon→editor line through the pump (codec-validated first; loss is
        the pump's business — a closed pump swallows the event, on_loss already fired)."""
        try:
            validate_event(obj)
        except (
            ProtocolError
        ) as exc:  # a daemon-side bug must never emit an invalid frame
            logger.debug("native frame dropped (%s)", exc.code)
            return
        try:
            self.pump.send_event(obj)
        except (PumpClosed, FrameError):
            pass

    def _try_send(self, obj: dict) -> bool:
        """_send, but reports whether the event was QUEUED (mark-before-write wants to
        know; begin_offer pre-validated the event, so only transport failures remain)."""
        try:
            self.pump.send_event(obj)
        except (PumpClosed, FrameError):
            return False
        return True


def _listening_frame(
    sid: str, out: "ArmOutcome", *, seed_empty: bool, context_prompt_enabled: bool
) -> dict:
    """PRD §4.8.1 B `listening` — same reason derivation as VoiceTypingDaemon.start_context
    (daemon.py `_context_reply`): empty seed → 'empty'; prompting disabled → 'disabled';
    else 'unavailable'. `context_seeded` is True ONLY on a CONFIRMED seed
    (out.context_seeded is True); None/False (unconfirmed/plain) is reported as
    False + a context_reason. Never carries the seed text."""
    if out.context_seeded is True:
        return {"event": "listening", "id": sid, "context_seeded": True}
    if seed_empty:
        reason = "empty"
    elif not context_prompt_enabled:
        reason = "disabled"
    else:
        reason = "unavailable"
    return {
        "event": "listening",
        "id": sid,
        "context_seeded": False,
        "context_reason": reason,
    }


@dataclass(frozen=True)
class ArmOutcome:
    """Sanitized result of the fenced start seam (P1.M1.T2.S3) — safe to repr/log/return.

    Consumers (P1.M1.T2.S4 handoff, S5 focus starts, T3.S4 native owner) read `context_seeded`
    (True = a confirmed seed is installed and awaits handoff at the first accepted final; False =
    plain/known-clear; None = unconfirmed/failed) + `reason` (a sanitized code, never user text)
    + `tokens` (an opaque count, seed-applied only). There is deliberately NO prompt-text field:
    outcomes travel through logs and control replies, so they must stay text-free.
    """

    ok: bool
    listening: bool
    reason: str  # "ok" | "seed-applied" | "seed-clear" | "seed-unconfirmed" |
    # "prompt-unconfirmed" | "seed-cleanup-unconfirmed" | "load-failed" |
    # "aborted" | "superseded"
    context_seeded: bool | None
    tokens: int | None
    arm_seq: int
    native_busy: bool = False
    """BUG-005 (P1.M2.T2.S1): True ONLY when `reason == "busy"` was caused by a LIVE
    NATIVE owner — decided INSIDE _start_fenced's `with self._lock:` block, so
    _context_reply can emit the sibling native envelope WITHOUT re-reading owner state
    outside the lock (a re-read could race the owner's lifetime: the owner can end
    between the decision and the reply → mislabel). The generic-contention busy branch
    and the toggle-path busy leave it False. Text-free — the sanitized-outcome contract
    holds."""


# D3.3 RE-LATCH CHAIN BOUND (P1.M1.T4.S1): max CONSECUTIVE dropped finals since the last
# HEALTHY close (sentinel consume / timeout self-heal / this cap / fresh arm). Deliberately
# NOT reset by a re-press re-stamp: each press refreshing the budget would re-open the
# unbounded cancel→re-speak chain (one drop per latch, cap never reached) — see on_final's
# drop path. A code constant, not config: a self-protection bound like the timeout above.
_CANCEL_SUPPRESS_MAX_DROPS: int = 3


def _resolve_device_config(cfg: VoiceTypingConfig) -> dict[str, str]:
    """Build cuda_check defaults from cfg, then resolve (applies PRD §4.4 CPU fallback).

    Returns {device, compute_type, model}. compute_type comes from cfg.asr.compute_type
    (config.py field — "float16" default for the Ampere daily driver) on the CUDA path;
    "int8" whenever device="cpu". cuda_check.resolve_device_and_models() then either
    keeps these defaults (cuda available) or overrides wholesale with CPU_FALLBACK —
    device cpu, compute_type int8, and the CPU substitute model tiny.en
    (no CUDA, ONE place maps the model; Rev 2 §4.2quater).
    """
    defaults = {
        "device": cfg.asr.device,
        "compute_type": cfg.asr.compute_type if cfg.asr.device == "cuda" else "int8",
        "model": cfg.asr.lite_model,
    }
    return cuda_check.resolve_device_and_models(defaults)


def cfg_to_kwargs(
    cfg: VoiceTypingConfig, *, resolved: dict[str, str] | None = None
) -> dict[str, Any]:
    """Build the AudioToTextRecorder kwargs from cfg (CPU fallback already applied).

    Returns the NON-callback kwargs (model/device/timing/VAD/silero). The on_* callbacks are wired
    separately in build_recorder() (they need the Feedback instance).

    `resolved` ({device,compute_type,model} | None): when given, use it INSTEAD of calling
    _resolve_device_config(cfg). The force_cpu path (bugfix Issue 3 / P1.M1.T3.S1) passes
    dict(cuda_check.CPU_FALLBACK) here so the cuda_check driver probe is SKIPPED entirely and
    kwargs are built straight from the PRD §4.4 CPU config (no ctranslate2 import / no driver
    probe during a CPU retry). Default None resolves via cuda_check (the normal path — the only
    side effect is cuda_check.resolve_device_and_models() probing CUDA; tests monkeypatch it to
    force a path deterministically).

    Rev 2 single model (§4.2quater): ONE model fills BOTH the final and realtime slots
    (use_main_model_for_realtime=True skips the separate realtime engine — verified against
    RealtimeSTT v1.0.2). The CPU substitute (tiny.en) comes from cuda_check's CPU_FALLBACK
    wholesale override — there is NO device discrimination here; both slots get resolved["model"]
    verbatim. The endpointer silence gate is cfg.asr.lite_post_speech_silence_duration.
    """
    if resolved is None:
        resolved = _resolve_device_config(cfg)
    kwargs: dict[str, Any] = {
        # Rev 2 single model (§4.2quater): ONE model fills BOTH the final and realtime slots
        # (use_main_model_for_realtime=True skips the separate realtime engine — verified
        # against RealtimeSTT v1.0.2). The CPU substitute (tiny.en) comes from cuda_check's
        # CPU_FALLBACK wholesale override — no device discrimination here.
        "model": resolved["model"],
        "realtime_model_type": resolved["model"],
        "use_main_model_for_realtime": True,
        "language": cfg.asr.language,
        "device": resolved["device"],
        "compute_type": resolved["compute_type"],
        "realtime_processing_pause": cfg.asr.realtime_processing_pause,
        "post_speech_silence_duration": cfg.asr.lite_post_speech_silence_duration,
    }
    kwargs.update(_FIXED_KWARGS)
    return kwargs


def _build_callbacks(
    feedback: "Feedback",
    latency: "LatencyLog | None" = None,
    on_speech: "Callable[[], None] | None" = None,
    partial_source: str = "stabilized",
) -> dict[str, Callable[..., None]]:
    """Wire RealtimeSTT callbacks -> Feedback (+ optional LatencyLog; PRD §4.2; P1.M4.T1.S3).

    Exactly ONE upstream partial callback is registered per build (PRD §4.2sexies R.8 —
    RealtimeSTT 1.0.2 fires both in one eligible decode; two deliveries to one consumer is
    forbidden): `partial_source` selects it via _PARTIAL_SOURCES — "stabilized" (the default,
    byte-identical to the pre-selector wiring) or "plain". An invalid value raises ValueError
    (a bad argument, not TOML). The `_partial` closure body is IDENTICAL for both sources —
    only the upstream key name varies.

      <partial key>         (str) -> feedback.update_partial(text) [+ latency.note_partial]
      on_vad_detect_start() -> feedback.set_phase("listening")   # system starts listening for VAD
      on_vad_start()        -> feedback.set_phase("speaking")    # voice activity detected
      on_vad_stop()         -> feedback.set_phase("listening")   # voice ended -> back to listening
                           [+ latency.note_speech_end  (t_speech_end for the latency log)]

    `latency` is OPTIONAL (default None) so S1's callers (1-arg) keep working unchanged: when None,
    the partial/on_vad_stop callbacks behave exactly as S1 (no extra side effect). VoiceTypingDaemon
    passes its LatencyLog so the per-utterance latency log gets t_speech_end + partial count.
    """
    if partial_source not in _PARTIAL_SOURCES:
        raise ValueError(
            f"partial_source expects 'plain' or 'stabilized', got {partial_source!r}"
        )

    def _partial(text: str) -> None:
        feedback.update_partial(text)
        if latency is not None:
            latency.note_partial(text)
        if on_speech is not None:
            on_speech()  # idle auto-stop: recognized words reset the clock

    def _vad_stop() -> None:
        feedback.set_phase("listening")
        if latency is not None:
            latency.note_speech_end()

    return {
        _PARTIAL_SOURCES[partial_source]: _partial,
        "on_vad_detect_start": lambda: feedback.set_phase("listening"),
        "on_vad_start": lambda: feedback.set_phase("speaking"),
        "on_vad_stop": _vad_stop,
    }


def _filter_kwargs_to_signature(
    kwargs: dict[str, Any], recorder_cls: type
) -> dict[str, Any]:
    """Drop kwargs not accepted by recorder_cls.__init__ (defensive vs RealtimeSTT API drift).

    PRD §4.4 note + item contract: an unknown kwarg must be logged-and-skipped, never a crash.
    Inspects the constructor signature; logs a WARNING per dropped key. If the class declares
    **kwargs (VAR_KEYWORD) it accepts ANY name -> return everything verbatim (correct, and makes
    fakes trivial). The real AudioToTextRecorder has an explicit 85-param signature (no **kwargs),
    so the strict-drop path applies in production.
    """
    params = inspect.signature(recorder_cls.__init__).parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(kwargs)  # class accepts arbitrary kwargs — nothing to filter
    valid = set(params) - {"self"}
    accepted: dict[str, Any] = {}
    dropped: list[str] = []
    for key, value in kwargs.items():
        if key in valid:
            accepted[key] = value
        else:
            dropped.append(key)
    if dropped:
        logger.warning(
            "AudioToTextRecorder: dropping %d unsupported kwarg(s) %r "
            "(not in the installed constructor signature); construction proceeds without them.",
            len(dropped),
            dropped,
        )
    return accepted


def _construct(
    cfg: VoiceTypingConfig,
    feedback: "Feedback",
    recorder_cls: type,
    latency: "LatencyLog | None" = None,
    force_cpu: bool = False,
    on_speech: "Callable[[], None] | None" = None,
    extra_kwargs: "dict[str, Any] | None" = None,
    partial_source: str = "stabilized",
) -> Any:
    """Build kwargs + callbacks, defensively filter to the signature, construct recorder_cls.

    Split out from build_recorder() so unit tests pass a fake recorder_cls and NEVER import
    RealtimeSTT / load models / touch CUDA. build_recorder() is the thin production wrapper that
    supplies the real AudioToTextRecorder via a lazy import. `latency` (optional, default None) is
    threaded into _build_callbacks so on_vad_stop/partial feed the per-utterance latency log.

    `partial_source` (PRD §4.2sexies R.8, default "stabilized") selects the ONE upstream partial
    callback registered on the recorder (see _build_callbacks). AFTER the signature filter the
    selection is ENFORCED: if recorder_cls's signature DROPPED the chosen key, raise ValueError —
    a build with NO partial callback is broken, not drift (the stream-edit + idle auto-stop
    features all hang off the partial callback). Build success therefore ⟹ the key survived ⟹
    the ready payload may report it as the installed key. The log-and-drop filter stays lenient
    for every OTHER kwarg.

    force_cpu (bugfix Issue 3 / P1.M1.T3.S1, default False): when True, replace the resolved
    device dict with dict(cuda_check.CPU_FALLBACK) BEFORE building kwargs — this SKIPS the
    _resolve_device_config / cuda_check path entirely (no driver probe, no ctranslate2 import)
    so the CPU retry in the recorder-host child never re-touches a GPU whose construction just
    failed. The recorder is then built with the exact PRD §4.4 degraded config (device=cpu,
    compute_type=int8, model=tiny.en — the CPU substitute fills BOTH slots). The NON-device kwargs
    (language, timing, _FIXED_KWARGS) still come from cfg as usual; only device/compute_type/
    model are overridden. Consumed via build_recorder(..., force_cpu=True).

    BUG-002 / P1.M2.T2.S2 (PRD §4.2sexies R.1/R.8): RETIRED with the bulk experiment
    (P1.M1.T1.S2). The former bulk-only recognizer-cadence overrides
    (realtime_processing_pause / use_main_model_for_realtime / beam_size_realtime) are gone —
    every build now uses the cfg's own values byte-identically (the stream-edit shape).
    """
    resolved = dict(cuda_check.CPU_FALLBACK) if force_cpu else None
    kwargs = cfg_to_kwargs(cfg, resolved=resolved)
    kwargs.update(
        _build_callbacks(
            feedback, latency, on_speech=on_speech, partial_source=partial_source
        )
    )
    if extra_kwargs:
        # P1.M2.T5.S1: the recorder-host CHILD injects the context-prompt executors here (after
        # cfg_to_kwargs — cfg_to_kwargs stays executor-free; the executor objects are constructed
        # in the child and must never exist daemon-side). Merged BEFORE the signature filter:
        # AudioToTextRecorder 1.0.2 declares transcription_executor/realtime_transcription_executor,
        # so they survive the filter; unknown keys would still be logged-and-dropped defensively.
        kwargs.update(extra_kwargs)
    filtered = _filter_kwargs_to_signature(kwargs, recorder_cls)
    partial_key = _PARTIAL_SOURCES[partial_source]
    if partial_key not in filtered:
        raise ValueError(
            f"partial_source={partial_source!r}: {partial_key!r} was dropped by "
            f"{recorder_cls.__name__}'s signature — refusing to build a recorder with no "
            f"partial callback"
        )
    return recorder_cls(**filtered)


def build_recorder(
    cfg: VoiceTypingConfig,
    feedback: "Feedback",
    latency: "LatencyLog | None" = None,
    force_cpu: bool = False,
    on_speech: "Callable[[], None] | None" = None,
    extra_kwargs: "dict[str, Any] | None" = None,
    partial_source: str = "stabilized",
) -> Any:
    """Construct ONE AudioToTextRecorder wired to feedback (+ optional latency) (PRD §4.2, §4.4).

    Resolves device/model (CPU fallback), builds kwargs + callbacks, defensively filters to the
    installed RealtimeSTT signature, then constructs the recorder. Model load happens HERE (in
    __init__) and stays resident — the main loop (P1.M4.T1.S2) reuses this single recorder for the
    daemon's lifetime. `latency` (optional) threads the per-utterance collector into on_vad_stop/
    partial. Returns the constructed AudioToTextRecorder.

    `partial_source` (PRD §4.2sexies R.8, default "stabilized"): the ONE upstream partial callback
    to register — "plain" (on_realtime_transcription_update) or "stabilized". Threaded through to
    _construct/_build_callbacks; an ineffective selection (the installed signature lacks the key)
    is REJECTED there, never silently dropped. The selector is constructor DATA on purpose: the
    recorder-host child builds via this function inside a fresh spawn interpreter, so the choice
    must arrive as a picklable parameter, not as parent-side module state.

    Heavy: imports RealtimeSTT + loads the model on first call (seconds). Unit tests call
    _construct() with a fake class instead; this function is exercised by the feed_audio test
    (P1.M7.T2.S1) and the real daemon startup (P1.M4.T1.S2).

    `extra_kwargs` (P1.M2.T5.S1): optional kwargs merged AFTER cfg_to_kwargs + callbacks and
    BEFORE the signature filter — the CHILD-side injection point for the context-prompt
    transcription_executor/realtime_transcription_executor objects (recorder_host._worker_main).
    NEVER populated in the daemon process: executors own CUDA contexts (unpicklable + an import-
    purity violation); default None leaves the daemon path byte-for-byte unchanged.

    `force_cpu=True` (bugfix Issue 3 / P1.M1.T3.S1) builds a CPU-only recorder from
    cuda_check.CPU_FALLBACK without probing CUDA — the construction-failure retry hook for
    main() (P1.M1.T3.S2). Default False (the normal CUDA/CPU-fallback path).
    """
    from RealtimeSTT import (
        AudioToTextRecorder,
    )  # lazy: keeps `import voice_typing.daemon` cheap

    return _construct(
        cfg,
        feedback,
        AudioToTextRecorder,
        latency,
        force_cpu=force_cpu,
        on_speech=on_speech,
        extra_kwargs=extra_kwargs,
        partial_source=partial_source,
    )


# --- Control socket path resolution (P1.M4.T2.S1; PRD §4.2(3)) -------------------------------
# The voicectl<->daemon control socket lives at $XDG_RUNTIME_DIR/voice-typing/control.sock
# (AF_UNIX SOCK_STREAM; owner-only — dir 0700 + socket file 0600 enforced by ControlServer).
# Mirrors FeedbackConfig.resolved_state_file(): raise if XDG_RUNTIME_DIR is unset (no safe
# default — fail clearly rather than bind a socket to a wrong path). Tests pass socket_path=.
_CONTROL_SOCKET_SUBPATH = ("voice-typing", "control.sock")  # under $XDG_RUNTIME_DIR


def _default_control_socket_path() -> str:
    """Resolve $XDG_RUNTIME_DIR/voice-typing/control.sock (PRD §4.2(3)).

    Mirrors FeedbackConfig.resolved_state_file(): raises RuntimeError if XDG_RUNTIME_DIR is
    unset/empty (no safe default — fail clearly rather than bind a socket to a wrong path).
    Production runs under a systemd user session (XDG_RUNTIME_DIR=/run/user/$UID, 0700). Tests
    pass an explicit socket_path so they never hit this.
    """
    xdg = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if not xdg:
        raise RuntimeError(
            "XDG_RUNTIME_DIR is not set; cannot resolve the control socket path. "
            "Pass socket_path= explicitly, or run under a session that exports "
            "XDG_RUNTIME_DIR (systemd user sessions set it)."
        )
    return os.path.join(xdg, *_CONTROL_SOCKET_SUBPATH)


# --- Per-utterance latency logging (P1.M4.T1.S3; PRD §4.2 logging, §6 latency targets) ---------
# A bounded ring buffer of recent utterance records + a structured log line the latency tests parse.
# t_speech_end comes from the on_vad_stop callback (threaded in via _build_callbacks); t_final_ready
# / t_typed come from on_final. All delta timestamps are time.monotonic() (NTP-safe); ts is wall epoch.
_LATENCY_LOG_PREFIX = (
    "voice-typing latency:"  # STABLE prefix — T1 greps this (do not rename)
)
_LATENCY_RING_SIZE = 64

# P1.M1.T2.S1 / bugfix Issue 1: bounded wait shutdown() uses for an in-flight teardown claimed
# by request_shutdown() (the SIGTERM signal thread). 8.0s covers a ~7s teardown (5s join +
# 2s second join, post-T2.S2) with margin; a timeout falls back to shutdown()'s OWN teardown
# (safe — RecorderHost._stop_lock serializes host.stop, P1.M1.T1.S1). A named constant (not a
# literal) so the fallback unit test can monkeypatch it to ~0.2s and stay fast.
_TEARDOWN_WAIT_TIMEOUT = 8.0


def _ms(seconds: float) -> float:
    """Seconds → milliseconds, rounded to 0.1 ms (log readability + stable parse)."""
    return round(seconds * 1000.0, 1)


class LatencyLog:
    """Per-utterance latency capture for the latency tests (PRD §6 T1/T3; PRD §4.2 logging).

    Fed by RealtimeSTT callbacks (note_partial/note_speech_end — wired via _build_callbacks) and by
    VoiceTypingDaemon.on_final (finalize_utterance). Timestamps are time.monotonic() (delta-safe vs
    NTP); a wall epoch `ts` is added for journal correlation. A bounded ring buffer (deque maxlen) of
    recent records is queryable via snapshot() (future status cmd, P1.M4.T2.S1) + by tests.

    Thread-safe: note_partial fires on the realtime thread, note_speech_end on the VAD thread,
    finalize_utterance on the on_final worker thread, snapshot() on the socket thread — all short,
    guarded by self._lock.
    """

    def __init__(self, *, ring_size: int = _LATENCY_RING_SIZE) -> None:
        self._lock = threading.Lock()
        self._records: collections.deque = collections.deque(maxlen=ring_size)
        self._partial_count = 0
        self._t_speech_end: float | None = None

    def note_partial(self, _text: str) -> None:
        """Count a realtime partial (partial CADENCE is T1's own measurement; we just count)."""
        with self._lock:
            self._partial_count += 1

    def note_speech_end(self) -> None:
        """Record t_speech_end (on_vad_stop — VAD closed = speech ended)."""
        with self._lock:
            self._t_speech_end = time.monotonic()

    def finalize_utterance(
        self, *, text: str, t_final_ready: float, t_typed: float
    ) -> dict:
        """Build + store the per-utterance record; reset counters; return the record for logging.

        t_speech_end may be None (no on_vad_stop seen) → the two *_ms fields derived from it are None
        (rendered 'n/a' in the log line); final_to_typed_ms is always numeric.
        """
        with self._lock:
            t_speech_end = self._t_speech_end
            partials = self._partial_count
            self._partial_count = 0
            self._t_speech_end = None
        record = {
            "event": "utterance_final",
            "t_speech_end": t_speech_end,
            "t_final_ready": t_final_ready,
            "t_typed": t_typed,
            "speech_end_to_final_ms": _ms(t_final_ready - t_speech_end)
            if t_speech_end is not None
            else None,
            "final_to_typed_ms": _ms(t_typed - t_final_ready),
            "total_ms": _ms(t_typed - t_speech_end)
            if t_speech_end is not None
            else None,
            "partials": partials,
            "text": text,
            "ts": time.time(),
        }
        with self._lock:
            self._records.append(record)
        return record

    def snapshot(self) -> list[dict]:
        """Newest-last copy of the ring buffer (for status + tests)."""
        with self._lock:
            return list(self._records)


class _LegacyRecorderHostAdapter:
    """Wraps a legacy stub recorder (recorder.text/set_microphone/abort/shutdown) as a host.

    P1.M3.T2.S2 (re-plan): the daemon now talks to a RecorderHost everywhere. The existing test
    suite injects legacy _StubRecorder/_FakeSlowRecorder/_ControllableShutdownRecorder instances
    via the `recorder=` seam; this adapter forwards the host surface to those stubs so the existing
    assertions (rec.mic / rec.aborts / rec.shutdowns / rec.text_calls) keep holding WITHOUT a mass
    rewrite of ~50 tests. Production never uses this (production spawns a real RecorderHost child).

    The callbacks (on_partial/on_speech) are wired by the daemon via _load_host on the REAL host;
    this adapter is only used when a recorder is INJECTED (already loaded), so the daemon's run loop
    drives text() directly and the stub's text(on_final) fires on_final in-process (no IPC).
    """

    def __init__(self, recorder: Any) -> None:
        self._recorder = recorder
        self._device: dict[str, str] = {}

    # host surface
    def spawn(self, timeout: float = 180.0) -> bool:
        return True  # injected -> already "spawned"

    @property
    def device(self) -> dict[str, str]:
        return dict(self._device)

    @property
    def is_alive(self) -> bool:
        return True

    @property
    def pid(self) -> int | None:
        return None

    def set_microphone(self, on: bool) -> None:
        self._recorder.set_microphone(on)

    def abort(self) -> None:
        self._recorder.abort()

    def text(self, on_final: Callable[[str], None]) -> None:
        self._recorder.text(on_final)

    def stop(self, timeout: float = 5.0) -> None:
        # The legacy stub's shutdown() may block (e.g. _FakeSlowRecorder). Mirror the OLD
        # _bounded_shutdown: run shutdown() in a daemon thread under a bounded wait; on timeout
        # force-terminate transcript_process/reader_process + mark is_shut_down + drop the realtime
        # model ref (the force-cleanup the test_bounded_shutdown_force_cleans_on_timeout test pins).
        rec = self._recorder
        done = threading.Event()

        def _do() -> None:
            try:
                rec.shutdown()
                logger.info("recorder shutdown complete (GPU workers released)")
            except Exception:
                logger.exception(
                    "recorder.shutdown() failed during teardown (best-effort; ignored)"
                )
            finally:
                done.set()

        t = threading.Thread(target=_do, name="vt-recorder-shutdown", daemon=True)
        t.start()
        if done.wait(timeout=timeout):
            return  # completed within budget
        logger.warning(
            "recorder.shutdown() exceeded %.1fs budget; force-terminating worker processes "
            "(transcript_process, reader_process) to release VRAM",
            timeout,
        )
        for attr in ("transcript_process", "reader_process"):
            proc = getattr(rec, attr, None)
            try:
                if proc is not None and proc.is_alive():
                    proc.terminate()
            except Exception:
                logger.debug(
                    "force-terminate of %s failed (best-effort)", attr, exc_info=True
                )
        try:
            rec.is_shut_down = True
        except Exception:
            pass
        try:
            rec.realtime_transcription_model = None
        except Exception:
            pass


def _build_default_ducker(cfg: VoiceTypingConfig) -> Any:
    """Build the production ducker for the daemon's arm/disarm seams (P1.M2.T3.S1).

    Tier backend chosen by cfg.audio.duck_mode ("mpris" → busctl MPRIS over
    ducking_mpris.MprisBusctlBackend; "volume" → wpctl sink volume over
    ducking_volume.WpctlVolumeBackend), wrapped in S4's AsyncDucker so engage()/release()
    dispatch returns immediately (safe inline under self._lock — the NEW-2 wedge class) and
    the backend subprocess work runs on the vt-ducking worker, never on the caller's thread.
    Returns None for duck_mode="off" (the ctor also guards, but the factory stays honest on
    its own — off ⇒ no ducker ⇒ byte-identical behavior).
    CONSTRUCTION IS PURE (mirrors the key_listener rule above): no subprocess runs and no
    thread starts here — the factory only assembles objects; AsyncDucker's worker spawns
    lazily on the first dispatch and the backends shell out only inside their primitives.
    """
    if cfg.audio.duck_mode == "off":
        return None
    if cfg.audio.duck_mode == "mpris":
        backend: Any = MprisBusctlBackend()
    else:  # "volume" (config __post_init__ guards the enum)
        backend = WpctlVolumeBackend()
    return AsyncDucker(AudioDucker.from_config(cfg, backend))


def _tmux_seed_probe() -> str | None:
    """The "auto" router's ASR seed (2026-11-30): the focused tmux pane up to its caret.

    ZERO keystrokes and ZERO clipboard: `tmux capture-pane` cut at the pane cursor. Best-effort —
    any failure is "no seed" (the plain unseeded arm), never a refused arm.
    """
    try:
        from voice_typing import (
            focus,
        )  # stdlib-only; lazy to keep the import graph flat

        front = focus.focused_tmux()
        return focus.tmux_text_before_caret(front) if front is not None else None
    except Exception:  # noqa: BLE001 — context must never block arming
        logger.warning("tmux focus seed probe raised", exc_info=True)
        return None


@dataclass
class _VocabSession:
    """Per-arm vocabulary snapshot (PRD §4.11 / BUG-005; P1.M4.T3.S2).

    Built ONCE per arm by _resolve_vocab (BEFORE the load, outside the lock), primed by the
    fence's primer call, and INSTALLED by the real _arm from _start_fenced's stash (ONE
    install/reset mechanism — CRITICAL #9). COUNTS and CODES ONLY: this object (and everything
    that renders it — status_snapshot, ctl) never carries hint ENTRIES or transcript text.

    `state` ∈ {"ok", "unavailable", "off", "none"}; `reason` is a fixed code when unavailable
    (broken_store / io_error / unknown_profile / no_primer / unconfirmed / the primer's own
    hotwords_state). `rules` is the hand-off for P1.M4.T4.S1/S2 (correction application) — this
    task does NOT apply them.
    """

    profile: str = ""  # the ACTIVE choice for this arm ("" when nothing resolved)
    state: str = "none"  # ok | unavailable | off | none
    reason: str = ""  # fixed code when unavailable
    hints_total: int = 0  # resolved hint COUNT (entries never ride this object)
    applied: int = 0  # primer-confirmed hotword count (0 until primed)
    omitted: int = 0  # primer-omitted hotword count (budget drops)
    rules: list = field(default_factory=list)  # P1.M4.T4.S1/S2 consume this


class VoiceTypingDaemon:
    """The listen-forever daemon core: recorder loop + on_final→type + listening gate + toggle.

    PRD §4.2 items 1+2. run() is the main-thread loop that fixes the WhisperX flaw: recorder.text()
    returning is normal SEGMENTATION, never session end (PRD §1 #1). on_final gates→cleans→types→records.
    start/stop/toggle arm/disarm the mic via set_microphone+abort; the FIRST arm lazily loads the models
    via _load_host() (§4.2bis) — subsequent arms are instant (resident). NEVER recorder.shutdown() on
    toggle/stop — only on quit (bounded teardown).
    """

    def __init__(
        self,
        cfg: VoiceTypingConfig,
        feedback: "Feedback",
        *,
        recorder: Any = None,
        recorder_host: "RecorderHost | Any | None" = None,
        host_factory: "Callable[..., Any] | None" = None,
        backend: "TypingBackend | None" = None,
        seed_probe: "Callable[[], str | None] | None" = None,
        latency: "LatencyLog | None" = None,
        mic_prober: Callable[[], tuple[bool, str | None]] | None = None,
        key_listener: KeyListener | None = None,
        ducker: Any = None,
        feed_input: bool = False,
        partial_source: str = "stabilized",
    ) -> None:
        self._cfg = cfg
        # P1.M2.T3.S2 crash safety (PRD §4.2quinquies): read the persisted `ducked` flag FIRST —
        # BEFORE any Feedback write this ctor can trigger (set_models_loaded below resets `ducked`
        # to the seeded False). Feedback.__init__ itself never writes, so a crashed session's
        # flag is still on disk right here; the boot write that follows self-clears it, and the
        # heal thread spawned at the end of __init__ restores the orphaned media. Never raises
        # (read_ducked_flag is swallow-all): boot must not depend on a readable state file.
        self._startup_ducked = ducking_heal.read_ducked_flag(cfg)
        self._feedback = feedback
        # VT-001: seed the status device cache with the UN-PROBED config values so the first
        # `voicectl status` (and install.sh's readiness poll) NEVER calls into cuda_check -> the
        # daemon process NEVER imports ctranslate2/torch/creates a CUDA context (the
        # recorder-host subprocess architecture's core invariant, recorder_host.py). The cache is
        # REPLACED by the child's actual resolved device on every successful _load_host() and
        # RESEEDED to these un-probed values on host death / idle-unload (VT-002). Never None after
        # __init__, so _resolved_device() never probes.
        self._resolved_device_cache: dict[str, str] = self._unprobed_device_config()
        # P1.M3.T2.S2 (re-plan): the recorder now lives in a CHILD subprocess owned by a
        # RecorderHost. self._host replaces self._recorder. The daemon process NEVER imports
        # RealtimeSTT/torch/ctranslate2 and NEVER creates a CUDA context (all of that lives in
        # the child); idle-unload = host.stop() = terminate the child PROCESS GROUP -> ALL VRAM
        # released -> daemon tree ABSENT on nvidia-smi (PRD §7.9 + §6 T6(d)). See
        # voice_typing/recorder_host.py.
        #
        # host_factory= (default RecorderHost) is what _load_host calls to BUILD a fresh host on
        # the first arm. Tests inject a fake factory (or a pre-built fake host via recorder_host=)
        # so the fast pytest stays CUDA-free. recorder_host= (a pre-built host) short-circuits
        # _load_host ("already loaded" — mirrors the legacy recorder= injection).
        #
        # recorder= (LEGACY test seam, kept for minimal churn in the existing suite): when given,
        # it is wrapped into a host-shaped adapter so the daemon talks to self._host uniformly.
        # The adapter forwards set_microphone/abort/text/stop to the legacy stub recorder, so the
        # existing assertions (rec.mic / rec.aborts / rec.shutdowns / rec.text_calls) still hold.
        self._host_factory = host_factory
        # G5 feed seam pass-through (P1.M6.T4.S1): forwarded to the REAL RecorderHost ONLY
        # (in _load_host, exactly like is_listening). False by default → the spawned child
        # is byte-identical to today; the lab passes True to feed synthetic audio.
        self._feed_input = feed_input
        # R.8 partial-source selector (P1.M2.T1.S1): the PRIVATE upstream-callback choice,
        # forwarded to the REAL RecorderHost ONLY (in _load_host, exactly like feed_input),
        # which carries it as picklable data through the spawn args into the child's
        # build_recorder calls. It must travel as a constructor str — multiprocessing spawn
        # gives the child a fresh interpreter, so parent-side module state (e.g. a monkeypatch
        # of _PARTIAL_CALLBACK_ATTR) never reaches it. Default "stabilized" = production
        # byte-identical; the G5 lab (S4/S6) flips it per arm. NOT a config/env/CLI knob.
        self._partial_source = partial_source
        self._lock = threading.Lock()
        # Serializes on_final callbacks (bugfix Issue 5 / P1.M2.T2.S1). RealtimeSTT fires each
        # on_final in a NEW thread without joining, so a second final can arrive while a slow
        # type_text is still running. SEPARATE from _lock: a slow type_text must not stall
        # toggle/start/stop (which take _lock via _arm/_disarm), and on_final never takes _lock
        # (nor do _arm/_disarm call on_final) -> no lock-ordering deadlock. Held across clean→
        # type→record→log; the gate check stays OUTSIDE (read-only race guard).
        self._on_final_lock = threading.Lock()
        self._listening = (
            threading.Event()
        )  # cleared → NOT listening at boot (PRD §4.9)
        self._shutdown = threading.Event()  # cleared → keep looping
        # P1.M1.T2.S1 / bugfix Issue 1: signaled when the in-flight _bounded_shutdown() finishes, so
        #   a concurrent shutdown() (main-thread finally, on the SIGTERM path) can WAIT for it
        #   instead of starting a second teardown (SIGTERM double-teardown fix). Set in
        #   request_shutdown()'s finally + shutdown()'s finally.
        self._teardown_done = threading.Event()
        # In-flight text() tracking (validation Issue 1 / abort() deadlock fix): SET while the
        # run() loop is blocked INSIDE recorder.text(), CLEAR otherwise. RealtimeSTT's abort()
        # blocks on was_interrupted.wait(), an event set ONLY inside text() (transcription_api.py
        # L37/L102). When the loop is disarmed/idle (in time.sleep(0.05)) nothing sets that event,
        # so an unconditional abort() blocks FOREVER (the voicectl stop/toggle/quit hang). _safe_abort()
        # gates abort() on this flag so it can NEVER block the control-socket response. Set/cleared
        # ONLY by run() on the single main thread; read by _safe_abort() on control/worker threads
        # (a stale True during the brief teardown window is harmless — abort() is then a valid nudge).
        self._text_in_flight = (
            threading.Event()
        )  # cleared → no thread in text() at boot
        # P1.M2.T7.S1 (PRD §4.2quater Backspace-cancel): set by cancel() while it aborts the
        # in-flight utterance; while set, on_final DROPS every final (the real final that raced
        # the cancel AND the marked sentinel). Cleared by the cancelled sentinel
        # (consume_cancel_mark() True), re-armed defensively on the next _arm(), and — the
        # LOST-SENTINEL SELF-HEAL — force-closed by on_final after _CANCEL_SUPPRESS_TIMEOUT_S
        # (a lost sentinel must not eat every later final). Plain bool: written by cancel() under
        # _lock, read/cleared by on_final under _on_final_lock — no read-modify-write race (each
        # writer owns the full transition).
        self._cancel_suppress_final = False
        # LOST-SENTINEL SELF-HEAL (see _CANCEL_SUPPRESS_TIMEOUT_S): time.monotonic() of the
        # cancel() that latched _cancel_suppress_final (refreshed by a re-press); None when
        # the window is closed. Read here by on_final (under _on_final_lock) to bound the
        # suppression window — same atomic-store discipline as the flag itself.
        self._cancel_suppress_since: float | None = None
        # D3.3 chain bound (P1.M1.T4.S1): consecutive dropped finals since the last HEALTHY
        # close. Same ownership discipline as the flag: on_final (under _on_final_lock) owns
        # increments + the close resets, _arm() (under _lock) owns the fresh-session reset —
        # each writer owns the full transition, no shared read-modify-write.
        self._cancel_suppress_drops = 0
        self._start_monotonic: float | None = None
        # Idle auto-stop: timestamp of the last recognized speech; the _idle_watchdog thread disarms
        # when now - this exceeds cfg.asr.auto_stop_idle_seconds. None while NOT listening. Set on
        # _arm, cleared on _disarm, refreshed by the realtime partial callback (on_speech hook).
        # Float store is atomic in CPython (read by the watchdog, written by RealtimeSTT worker +
        # control-socket threads); the disarm re-checks the deadline under _lock (no false stop).
        self._last_speech_monotonic: float | None = None
        # Idle UNLOAD clock (P1.M3.T1.S1 / PRD §4.2bis): time.monotonic() of when the mic was last
        # DISARMED; the _idle_unload_watchdog tears the recorder down after cfg.asr.auto_unload_idle_seconds
        # in this state to reclaim VRAM. None while armed/listening (clock inactive). Set in _disarm,
        # cleared in _arm. Float store is atomic in CPython; _unload_recorder re-checks under _lock.
        self._disarmed_monotonic: float | None = None
        # Per-utterance latency collector (P1.M4.T1.S3): fed by on_vad_stop/partial (via
        # build_recorder→_build_callbacks) + on_final. Injectable for tests; a real one otherwise.
        self._latency = latency if latency is not None else LatencyLog()
        # Graceful-stop drain (let the FINAL model finish before disarming). _final_pending is True
        # from the first speech of an utterance (_touch_speech) until that utterance is bookended:
        # its final is typed (on_final), its final is rejected (on_final), or the CANCELLED sentinel
        # of a Backspace-cancel is consumed (BUG-007 / P1.M2.T7.S1 — the real final can never come,
        # so the in-flight signal must drop there). This lets _request_stop tell "an utterance is in
        # flight — let it finish" from "idle — stop now". _drain is set by _request_stop when a final is pending; the run loop completes the
        # drain (disarms) once text() returns the final. _drain_timer is the hang safety net: if no
        # final fires within _DRAIN_TIMEOUT_S it aborts the blocked text() so the drain still ends.
        # All bool/Timer-ref stores here are atomic in CPython (written by reader/control threads,
        # read by the run loop + watchdog).
        self._final_pending: bool = False
        # validation Issue 2 (within-session residual): _final_pending alone is NOT a reliable
        # "utterance in flight" signal — the realtime partial callback (_touch_speech) sets it on
        # EVERY partial, and the run loop re-enters text() the instant a final returns, so a stray
        # post-final partial re-sets it even though that utterance already landed. _utterance_finalized
        # is the precise counter-signal: it is set True in on_final (this text() invocation's
        # utterance is DONE) and reset False when the run loop (re-)enters text() for the next
        # utterance. _touch_speech refuses to re-arm _final_pending once _utterance_finalized is True,
        # so a stray late partial from the just-finished utterance cannot resurrect a ~5s drain.
        # Idle-clock reset (_last_speech_monotonic) still happens on every partial (untouched). Stores
        # are atomic in CPython (written by on_final/reader threads + the run loop, read by
        # _request_stop on the control-socket thread).
        self._utterance_finalized: bool = False
        self._drain: bool = False
        self._drain_timer: threading.Timer | None = None
        # Lazy load (PRD §4.2bis / delta D1,D2): the recorder (now in a child subprocess owned by a RecorderHost)
        # is NOT built at boot — it is spawned on the FIRST arm (start/toggle) via _load_host(), so a session that
        # never arms stays at ~0 VRAM. recorder_host= injected (unit tests / a pre-built host) → already loaded;
        # recorder= injected (LEGACY) → wrapped into a host adapter, already loaded; None → lazy (self._host is
        # None until the first successful _load_host()).
        if recorder_host is not None:
            self._host: Any = recorder_host
            loaded = True
        elif recorder is not None:
            self._host = _LegacyRecorderHostAdapter(recorder)
            loaded = True
        else:
            self._host = None
            loaded = False
        self._models_loaded = loaded
        # P1.M2.T5.S2 — rolling context prompt, daemon side. _context_prompt_active is the
        # loaded child's ready-payload capability flag: None = no child loaded yet,
        # True = the PromptedExecutor armed (probe passed), False = degraded (config-off
        # OR probe failure — the child built stock context-free kwargs). Captured from
        # the child's 'ready' dict in _load_host(); mirrored HERE for a pre-built
        # recorder_host= injection (which short-circuits _load_host — the legacy
        # recorder= adapter has no ready payload, so it stays None there). This flag
        # gates every daemon-side prompt push/clear; status labels disabled vs degraded
        # vs not-loaded from it + the config key.
        self._context_prompt_active: bool | None = (
            bool(getattr(recorder_host, "device", {}).get("context_prompt", False))
            if recorder_host is not None
            else None
        )
        # Rev 1 rollback hatch (output.streaming=false): the daemon-side committed-text
        # accumulator. StreamingOutput is deliberately NOT touched in that mode (T6.S2
        # pinned the hatch keystroke-identical), so the commit-time prompt refresh
        # sources from here instead. Reset at every _arm().
        self._rev1_committed: str = ""
        # P1.M1.T2.S4 — seed handoff (§4.8.1 "confirmed seed before capture"): a confirmed
        # seed installed by the fenced seam is recognition-only conditioning; it is REPLACED
        # exactly once, on this session's FIRST ACCEPTED final (see _handoff_context_prompt).
        self._seed_handoff_pending = False  # a confirmed seed is resident AND not yet replaced (set ONLY by the fenced seam's hook)
        self._seed_handoff_done = False  # this armed session replaced its seed via the accumulator (per-session; reset in _arm)
        self._session_accepted: list[
            str
        ] = []  # THIS session's accepted finals only — never seed / tail / partial text (reset in _arm)
        self._loading = False
        self._load_error: str | None = None
        # Single-flight load wait (PRD §4.2bis "waits on the in-flight one"): a Condition over the SAME _lock so a
        # second arm while _loading blocks on the in-flight load, then sees its result. Condition(_lock) shares the
        # existing lock; existing `with self._lock:` code is unaffected.
        self._load_cond = threading.Condition(self._lock)
        # P1.M1.T2.S3 — fenced start seam (§4.8.1 confirmed seed before capture). _arm_seq is the
        # monotonic arm-reservation generation (a newer reservation supersedes an older one's
        # commit); _arming is the outstanding reservation token (or None); _seed_active records
        # that a CONFIRMED seed is resident in the child — it PERSISTS ACROSS DISARM (the child
        # stays resident with the seed; the NEXT arm decides: re-prime on a seed arm, CONFIRMED
        # clear on a plain arm), so clearing it here would let a plain arm inherit a seed.
        self._arm_seq = 0
        self._arming: int | None = None
        self._seed_active = False
        # P1.M4.T3.S2 (PRD §4.11 / BUG-005): vocabulary at EVERY arm. _store is CONSTRUCTED
        # here and NEVER read at construction (per-arm resolution happens in _start_fenced,
        # outside the lock); _vocab is the last COMMITTED arm's session, installed by _arm from
        # _vocab_pending (ONE install/reset mechanism — CRITICAL #9); _vocab_pending starts None
        # so a direct _arm() with nothing stashed installs fresh defaults.
        self._store = default_store()
        self._vocab = _VocabSession()
        self._vocab_pending: _VocabSession | None = None
        # Stop marker for the same seam: bumped by every disarm (stop/toggle-off/auto-stop) so a
        # stop landing between a reservation and its commit aborts that commit (criterion: "a stop
        # between prime and commit aborts the commit"). Bookkeeping only — disarm logic unchanged.
        self._stop_seq = 0
        # P1.M1.T3.S4 — native owner reservation (§4.8.1 B). _native is the ONE connection-bound owner
        # (kept, ENDED, until the next reserve replaces it — a tombstoned token still fails the fence);
        # _native_seq mints owner tokens (the startup fence); _native_ids remembers active + recently
        # ended ids (duplicate_id). Clock + timer source are instance attributes so tests inject fakes;
        # production uses editor_protocol's START_CAP_S + ThreadTimers (the client-facing 30 s reference).
        self._native: NativeReservation | None = None
        self._native_seq = 0
        self._native_ids: collections.deque = collections.deque(
            maxlen=_NATIVE_ID_MEMORY
        )
        self._native_timer = None  # Start-cap watchdog handle (armed at reserve)
        self._native_worker: threading.Thread | None = None
        self._native_clock = time.monotonic
        self._native_timers = ThreadTimers(time.monotonic)
        self._native_end_cb = None  # T4.S6/T4.S7: receives the EndRecord once, off-lock
        self._native_end_delivered = False
        # P1.M1.T4.S5 — the wind-down policy state. _native_drain_boundary is the LOCK-FREE
        # "DRAINING" sentinel on the reader thread: a whole-value _CaptureBoundary snapshot
        # taken at native_stop/native_lost (None during LISTENING — set under _lock BEFORE
        # anything else). The DRAINING verdict compares the relayed event against THIS, never
        # against self._native.stage (which is _lock-guarded) or a re-read host.capture_boundary.
        # _native_settle_deadline/_native_settle_timer are the ≤ NATIVE_SETTLE_TIMEOUT_S ACK
        # settlement window armed by _native_mic_closed_locked (same seam/handling as
        # _native_timer); _native_end_facts is the NativeEndFacts snapshot T4.S6 reads when
        # on_end fires.
        self._native_drain_boundary = (
            None  # whole-value _CaptureBoundary snapshot | None
        )
        self._native_settle_deadline: float | None = None
        self._native_settle_timer = (
            None  # _native_timers handle (same as _native_timer)
        )
        self._native_end_facts: NativeEndFacts | None = None
        # P1.M1.T4.S6 — end-state publication (§4.8.1 B/C). _native_last_end is the last
        # ended session's NativeEndState (read lock-free — ONE attribute reference);
        # _native_status is THE immutable `native` block of status_snapshot(): published
        # under _lock, read as one reference (the ENDED reservation stays in self._native,
        # so status must never read THAT lock-free); _native_teardown_cb is T4.S7's one
        # daemon-level per-end hook; _native_warning_sink is injectable (tests record;
        # production = _desktop_warning, the §4.8.1 C notify-send attempt).
        self._native_last_end: NativeEndState | None = None
        self._native_status = NativeStatus.inactive()
        self._native_teardown_cb: Callable[[NativeEndState], None] | None = None
        self._native_warning_sink: Callable[[str], None] = self._desktop_warning
        # P1.M1.T4.S4 — the native acceptance route (§4.8.1 B). _native_recovery is DAEMON-WIDE
        # (it outlives sessions: T5.S1 `voicectl recover` serves retained finals after the
        # session ended); _native_fence is the OPEN native capture's (host.generation,
        # host.arm_seq) arm fence — latched in _arm AFTER the mic cmd bumps the host's arm_seq
        # (T4.S3 Critical #4), assigned ONLY under _lock so the reader thread's lock-free
        # sentinel read (`_native_fence is not None`) is atomic in CPython; _native_queue is
        # the per-session offer FIFO (retain-before-offer — built at arm commit, closed at
        # every native end); _native_offer_evt wakes the T4.S7 socket pump after a QUEUED
        # enqueue; _native_rejects is a bounded verdict-code → count map (≤ 8 fixed keys —
        # logs carry codes/counts only, never text).
        self._native_recovery = session_recovery.NativeRecovery()
        self._native_fence: "tuple[int, int] | None" = None
        self._native_queue: OfferQueue | None = None
        # 2026-11-30 native streaming: the OPEN capture's partial slot, read lock-free by the
        # reader thread (a plain reference — same sentinel discipline as _native_fence above).
        self._native_partial_slot: "PartialSlot | None" = None
        self._native_offer_evt = threading.Event()
        self._native_rejects: dict[str, int] = {}
        # validation Issue 1 (2026-11-29): the native-ENDED drop latch. Set by
        # _end_native_locked BEFORE the fence clears (every end cause funnels there),
        # cleared by _arm on every fresh arm (the single _listening.set() site).
        # on_final/_on_partial consult it when the fence is already None: a straggler of
        # a native session in the fence-cleared→_disarm window (native_cancel orders the
        # end BEFORE the disarm) must never reach the generic output path — that typed a
        # cancelled utterance's text into the focused window (PRD §4.8.1 B / #14). A
        # whole-flag read on this reader thread is atomic in CPython (same sentinel
        # discipline as _native_fence above).
        self._native_ended_gate = False
        # Boot lifecycle phase (delta D2/D3): 'idle' if a recorder was injected (loaded), else 'unloaded' (the lazy
        # boot state). _load_host() drives loading->idle; a failed load returns to 'unloaded'. (The feedback
        # models_loaded FIELD + status_snapshot/ctl exposure is P1.M2.T2.S1; T1 tracks the daemon-side
        # self._models_loaded + drives phase via the existing set_phase — no feedback.py edit.)
        self._feedback.set_phase("idle" if loaded else "unloaded")
        self._feedback.set_models_loaded(loaded)  # P1.M2.T2.S1: mirror phase at boot
        self._backend = (
            backend if backend is not None else typing_backends.make_backend(cfg.output)
        )
        # Focus seed probe (OPT-IN, P1.M1.T1.S2 / BUG-001): only with backend "auto" AND
        # output.tmux_pane_seed=true does a plain start/toggle seed the first decode with the
        # focused tmux pane's TERMINAL OUTPUT up to the caret (§4.8.1 A context prompt, zero
        # keystrokes). Off by default — ordinary starts never read the pane (PRD §4.8.1 A).
        # None for every other backend/config; the `seed_probe` parameter injects (tests).
        self._seed_probe = (
            seed_probe
            if seed_probe is not None
            else (
                _tmux_seed_probe
                if cfg.output.backend == "auto" and cfg.output.tmux_pane_seed
                else None
            )
        )
        # P1.M2.T6.S1 (PRD §4.2quater): the streaming-output engine (minimal-diff
        # extend/revise with guards + persistence-debounced revisions: extend-only
        # while divergence is fresh, ONE rewind after it persists, the commit is
        # the authoritative end-of-utterance correction). Constructed UNCONDITIONALLY so the landed
        # cancel() seam (_pending_tail_len/_reset_stream_after_cancel -> self._stream via
        # getattr) now resolves to the real API instead of the defensive no-op. Pure-python
        # object: no models, no threads, no subprocesses at construction. Nothing ROUTES
        # partials through it yet — _on_partial wiring + the commit path are P1.M2.T6.S2 —
        # so daemon behavior is unchanged: idle tail is "" (pending_tail_len() -> 0) and
        # reset_after_cancel() is a no-op on an empty tail, identical to the pre-T6 path.
        # With cfg.output.streaming False the engine is a mirror-only pass-through (the
        # P1.M2.T6.S2 rollback hatch — daemon finals route around it entirely).
        self._stream = streaming.StreamingOutput(
            self._backend,
            self._feedback,
            cfg.output.streaming,
            append_space=cfg.output.append_space,
            stream_chunks=cfg.output.stream_chunks,
        )
        # PER-SESSION OUTPUT MODE (2026-11-27): "stream" = live partials typed as you speak
        # (the engine); "block" = nothing on screen until the utterance ends, then the whole
        # final is typed ONCE (the Rev 1 hatch below — the tool's original behavior). The
        # config flag stays the DEFAULT for plain start/toggle; start-block/start-stream (and
        # the toggle-* twins) override it for one armed session, so two keybinds can coexist
        # against one daemon. Every session-scoped decision reads _streaming_now(), never the
        # config directly.
        self._session_streaming = (
            None  # per-session override; None = the config is read live
        )
        # P1.M2.T7.S2 (PRD §4.2quater): the passive evdev listener behind Backspace-cancel —
        # routes a physical Backspace press -> cancel() (S1) and any other keypress ->
        # note_user_keypress() (T6.S3 freeze, PRD §4.2quater rule 5) while armed. Constructed
        # here when cfg.cancel.on_backspace (schema: CancelConfig, P1.M1.T1.S1 — read-only;
        # never extended). CONSTRUCTION IS PURE: no devices opened, no threads started. The
        # reader threads start in run() (_start_key_listener) — run() is the repo's hermetic
        # boundary for background threads (mirrors both idle watchdogs) precisely because the
        # unit suite exercises _arm() heavily and must never open real /dev/input nodes.
        # Events are inert while disarmed (is_active gate), so boot-time start is
        # behaviorally identical to the first-arm start. key_listener= injects a test double
        # (same seam pattern as backend=/latency=/mic_prober=).
        self._key_listener: KeyListener | None = key_listener
        if self._key_listener is None and cfg.cancel.on_backspace:
            self._key_listener = KeyListener(
                cancel_cb=self._on_cancel_backspace,
                other_key_cb=self._on_user_keypress,
                is_active=lambda: self._listening.is_set(),
                devices=list(cfg.cancel.devices),
            )
        # P1.M2.T3.S1: media ducking (PRD §4.2quinquies). Injected via ducker= (test double —
        # same seam pattern as backend=/latency=/mic_prober=/key_listener=) or built from
        # cfg.audio by _build_default_ducker above. duck_mode="off" ⇒
        # self._ducker stays None ⇒ every _duck_engage/_duck_release seam no-ops: behavior
        # byte-identical to pre-D1. The SHIPPED default is "mpris" (config.py AudioConfig,
        # P1.M2.T4), so a default-config daemon DOES build a ducker — set "off" to restore
        # pre-D1 behavior exactly. CONSTRUCTION IS PURE: the factory runs
        # no subprocess and starts no thread — AsyncDucker's vt-ducking worker spawns lazily
        # on the first dispatch, exactly like the key_listener's reader threads start in run().
        self._ducker: Any = ducker
        if self._ducker is None and cfg.audio.duck_mode != "off":
            self._ducker = _build_default_ducker(cfg)
        # P1.M2.T3.S2 crash safety (PRD §4.2quinquies): a `ducked` flag that survived a crash
        # means media may be stuck paused/ducked. Best-effort heal on a ONE-SHOT daemon thread —
        # never blocks boot, never runs under _lock, never gates anything. force=True because
        # _startup_ducked was read pre-clobber above; re-reading inside the thread could race
        # the boot set_models_loaded write (which resets the flag) and silently no-op.
        if self._startup_ducked:
            logger.info(
                "voice-typing: crash-recovery: ducked flag set at boot; best-effort media release"
            )
            threading.Thread(
                target=ducking_heal.heal,
                args=(cfg,),
                kwargs={"force": True},
                daemon=True,
                name="vt-duck-heal",
            ).start()
        # Once-only latch for the zero-keyboard WARNING (P1.M2.T7.S2 fail-safe): logged at the
        # FIRST _arm() after the listener started with nothing watchable; later arms stay
        # silent forever. Plain bool, written only under _lock (via _arm) — same discipline
        # as _cancel_suppress_final.
        self._cancel_listener_warned = False
        # Mic health probe (bugfix Issue 2 / P1.M1.T2.S1): detect a dead/missing mic so status
        # (P1.M1.T2.S2) can surface it instead of silently reporting "listening: on". Injectable
        # (mic_prober=) so unit tests stay hermetic — NO real PyAudio/CUDA in the test suite
        # (production leaves mic_prober=None -> self._probe_mic, which imports pyaudio LAZILY).
        self._mic_ok: bool = (
            True  # default True: never-probed != broken (PRD §4.4 spirit)
        )
        self._mic_error: str | None = None
        self._mic_prober = mic_prober
        # TTL cache stamp for _refresh_mic_status (bugfix Issue 3 / P1.M2.T2.S1): time.monotonic()
        # of the last probe; 0.0 == never (sentinel matching MicRetryRateLimitFilter._last_seen).
        # Read/written ONLY under self._lock (via _arm) or here in single-threaded __init__.
        self._mic_probe_at: float = 0.0
        # P1.M6.T2.S2 (R.6): session recovery store — pure-memory leaf (own Lock, never calls
        # back into the daemon). Fed by hooks placed AFTER the existing gates (G1); holds the
        # last nonempty arm→disarm session, ≤2 sessions × 1 MiB UTF-8, cleared at exit (G10).
        self._session_recovery = session_recovery.SessionRecovery()
        # Boot write (P1.M3.T3.S2: config validated the enum at construction — cannot raise).
        # getattr-guarded (the daemon's established defensive-seam shape, e.g.
        # consume_cancel_mark): minimal status doubles in the untouched suites lack the method;
        # the real Feedback surface always has it.
        _set_delivery_mode = getattr(feedback, "set_delivery_mode", None)
        if callable(_set_delivery_mode):
            _set_delivery_mode(cfg.output.delivery)
        self._refresh_mic_status(
            force=True
        )  # construction always probes (sets the initial stamp)

    def _load_host(self) -> bool:
        """Single-flight lazy SPAWN of the recorder-host child (PRD §4.2bis). True iff ready.

        Rev 2 single path (§4.2quater): there is ONE recorder construction — a resident, alive child
        short-circuits True (instant warm arm); there is no mode machinery to compare or reload.

        Called by start()/toggle() BEFORE arming — NOT inside _arm() (which holds self._lock; this
        method acquire-release-reacquires that same lock, so nesting would deadlock). P1.M1.T2.S3:
        the fenced start seam `_start_fenced` also calls it OUTSIDE _lock (before a confirmed
        prompt prime); its own contract is unchanged. Single-flight
        via _load_cond: a second caller while _loading WAITS for the in-flight spawn and returns ITS
        result (never starts a 2nd child). The heavy host.spawn() runs OUTSIDE _lock so concurrent
        status/stop stay responsive during the load.
        """
        # Fast path under the lock: resident + alive → instant (there is only ONE mode).
        with self._lock:
            if self._models_loaded and self._host is not None and self._host.is_alive:
                return True
            if self._loading:
                while (
                    self._loading
                ):  # wait for the in-flight spawn (spurious-wake safe)
                    self._load_cond.wait()
                return self._models_loaded
            self._loading = True  # we are the loader
            self._load_error = None
            # Validation 2026-12-16 (Issue 1): the loading-mark feedback writes are
            # best-effort — Feedback._write swallows OSError, and this guard covers ANY
            # other raise (e.g. the resolved_state_file RuntimeError) so _loading is
            # NEVER left set: a stuck _loading made every later arm wait on _load_cond
            # forever (the first-arm wedge the validation reproduced — rc=124 on every
            # subsequent toggle, zero tracebacks in the journal).
            try:
                self._feedback.set_phase("loading")
                self._feedback.set_models_loaded(False)  # models not resident while loading
            except Exception:
                self._loading = False
                self._load_error = "state write failed while marking load"
                self._load_cond.notify_all()
                logger.exception(
                    "feedback failed while marking host loading; load aborted (staying unloaded)"
                )
                return False
        # Cold-load UX toast (see _COLD_LOAD_NOTIFY_LOADING): fires for cold loads (any heavy work
        # ahead) so the hotkey isn't a silent gap. Gated by hypr_notify.
        # --- heavy spawn OUTSIDE _lock (status/stop stay responsive during the ~1–3 s child load) ---
        factory = self._host_factory or RecorderHost
        host = None
        ok = False
        try:
            self._feedback.notify(_COLD_LOAD_NOTIFY_LOADING)
        # Issue 2 residual gate: the real RecorderHost gets an is_listening predicate so stray
        # ('vad', ...) events racing a disarm cannot flip phase while listening: off. We snapshot
        # is_listening (a bound method on _listening) here; it is queried on the host reader thread.
        # Test fakes (self._host_factory) keep the old surface; only the real RecorderHost takes it
        # (and only the real RecorderHost takes feed_input — the G5 lab seam; never sent in
        # production, so the default path stays byte-identical).
            if self._host_factory is None:
                host = factory(
                    self._cfg,
                    self._feedback,
                    self._latency,
                    self.on_final,
                    self._on_partial,
                    self._touch_speech,
                    is_listening=self.is_listening,
                    feed_input=self._feed_input,
                    partial_source=self._partial_source,
                )
            else:
                host = factory(
                    self._cfg,
                    self._feedback,
                    self._latency,
                    self.on_final,
                    self._on_partial,
                    self._touch_speech,
                )
            ok = host.spawn()
        except Exception:
            # Validation 2026-12-16 (Issue 1): a factory/spawn RAISE (not just a False
            # return) must still publish a failed load — _loading clears + waiters wake
            # in the block below; the caller gets the honest False (load failed) instead
            # of a wedged _loading or a dead control worker.
            logger.exception("recorder host factory/spawn raised; treating as load failure")
            ok = False
        # --- re-acquire _lock to publish the result + wake any waiters ---
        with self._lock:
            self._loading = False
            try:
                if ok and host is not None:
                    self._host = host
                    self._models_loaded = True
                    self._load_error = None
                    # Seed the status device cache from the CHILD's 'ready' dict (the daemon must NOT probe
                    # CUDA itself — the child owns the cuda_check resolution now). Replaces the old in-process
                    # _resolved_device() probe at load time.
                    self._resolved_device_cache = host.device
                    # P1.M2.T5.S2: the SAME 'ready' dict carries the additive context_prompt
                    # flag (True iff the child's PromptedExecutor armed; False on the
                    # config-off/probe-failure degrade). Gates every prompt push/clear;
                    # a missing key (test fakes predating S1) degrades to False.
                    self._context_prompt_active = bool(
                        host.device.get("context_prompt", False)
                    )
                    self._feedback.set_phase("idle")
                    self._feedback.set_models_loaded(
                        True
                    )  # P1.M2.T2.S1: models now resident
                    success = True
                else:
                    # NO half-built host (§4.2bis): stop the child (best-effort) + drop the handle.
                    if host is not None:
                        try:
                            host.stop()
                        except Exception:
                            logger.exception(
                                "failed to stop a half-spawned host (best-effort; ignored)"
                            )
                    self._load_error = (
                        "recorder host spawn failed"  # child reports the detail in its log
                    )
                    self._models_loaded = False
                    self._host = None
                    self._context_prompt_active = (
                        None  # P1.M2.T5.S2: no child -> no capability
                    )
                    self._feedback.set_phase("unloaded")
                    self._feedback.set_models_loaded(
                        False
                    )  # P1.M2.T2.S1: models not resident
                    success = False
            finally:
                # Validation 2026-12-16 (Issue 1): waiters ALWAYS wake — even if a publish
                # feedback write raised, _loading is already False and a missed notify would
                # wedge every later arm on _load_cond.
                self._load_cond.notify_all()
        # Log OUTSIDE _lock (status/logging is ~ms; don't hold the lock for it).
        if success:
            self._log_resolved_device()  # log the ACTUAL loaded device (CRITICAL #8 — now from the child)
            logger.info(
                "voice-typing models loaded (recorder-host child ready); resident"
            )
        else:
            logger.error(
                "voice-typing model load failed (%s); staying unloaded",
                self._load_error,
            )
        return success

    def run(self) -> None:
        """The listen-forever loop (main thread, BLOCKS until shutdown)."""
        self._start_monotonic = time.monotonic()
        self._configure_log_level()  # PRD §4.2: DEBUG via config (namespace logger; T3 adds handler)
        if (
            self._host is not None
        ):  # lazy load (§4.2bis): no device to log at boot; _load_host logs it
            self._log_resolved_device()  # PRD §4.2/acceptance T6: prove CUDA residency (at LOAD time now)
        self._feedback.set_listening(
            False
        )  # PRD §4.9: starts NOT listening (no hot-mic on boot)
        # Stop queueing captured audio into the VAD pipeline while idle (validation Issue 2). The
        # child's recorder is constructed with use_microphone=True (PRD §4.4 / _FIXED_KWARGS), so at boot the
        # "listening" Event is cleared but that gate only suppresses recorder.text() OUTPUT.
        # set_microphone(False) (proxied to the child as a 'disarm' cmd) makes RealtimeSTT's audio worker
        # skip buffering/queueing captured frames while idle (the worker still does stream.read() but
        # discards the data until armed), so no audio reaches VAD/transcription until the first
        # start()/toggle().
        #
        # KNOWN LIMITATION (verified against RealtimeSTT 1.0.2): set_microphone(False) toggles a
        # shared `use_microphone` flag that gates QUEUEING — it does NOT cork or close the underlying
        # PyAudio capture stream (which lives in a separate worker process and stays uncorked). So
        # PipeWire still lists an active source-output while idle. Truly closing the physical stream
        # would require recorder.shutdown() + full reconstruction on every toggle, which reloads the
        # multi-GB Whisper models (seconds) and directly defeats the PRD §4.2 "construct once, models
        # resident, instant toggle-on" design. The PRD's "never hot-mics on boot" (§4.9) is honored
        # in its intended sense: NO TRANSCRIPTION/OUTPUT happens while idle (the gate + this flag
        # guarantee that). The residual physical-capture-while-idle is the accepted trade-off for
        # instant toggle. Mirrors the existing set_listening(False) line: device state matches the
        # listening gate from boot; the first start()/toggle() re-arms via _arm().
        if self._host is not None:
            self._host.set_microphone(False)
        logger.info(
            "voice-typing daemon ready (not listening); %s",
            "recorder resident"
            if self._host is not None
            else "models lazy (not yet loaded)",
        )
        # Idle auto-stop watchdog: disarms after cfg.asr.auto_stop_idle_seconds of no speech.
        threading.Thread(
            target=self._idle_watchdog, name="voice-typing-idle", daemon=True
        ).start()
        # Idle UNLOAD watchdog (P1.M3.T1.S1 / PRD §4.2bis): reclaims VRAM after cfg.asr.auto_unload_idle_seconds
        # DISARMED. Mirrors the idle-watchdog start above; same _shutdown.wait(1.0) tick + daemon thread.
        threading.Thread(
            target=self._idle_unload_watchdog,
            name="voice-typing-idle-unload",
            daemon=True,
        ).start()
        # P1.M2.T7.S2: passive evdev Backspace-cancel listener (daemon reader threads). Started
        # here, NOT at the first _arm() — see _start_key_listener's docstring for why (test-suite
        # hermeticity; is_active gating makes the timing behaviorally identical).
        self._start_key_listener()
        while not self._shutdown.is_set():
            # Liveness check (bugfix Issue 3 / P1.M2.T2.S1): detect a crashed recorder-host child
            # (CUDA OOM / segfault / OOM-killer) on each ~50ms idle iteration. is_alive is cheap
            # (proc.is_alive() + _dead flag) and always True for the legacy injected-recorder adapter,
            # so this is dormant in unit tests. On a real death: log the pid, reset to 'unloaded', and
            # idle — the next arm re-spawns via _load_host() (_models_loaded=False => no short-circuit).
            if self._host is not None and not self._host.is_alive:
                logger.warning(
                    "recorder-host child (pid=%s) died; transitioning to unloaded",
                    getattr(self._host, "pid", "?"),
                )
                # P1.M2.T6.S3 / PRD §4.2quater rule 4: the child's in-flight final died with
                # it — a typed tail can never be committed. Freeze it SESSION-class BEFORE
                # _handle_dead_host() mutates state (it clears _listening, the gate that
                # _pending_tail_len reads). The tail stays on screen exactly as last shown;
                # no keystrokes are ever sent for it again this session. Called outside
                # self._lock (see _freeze_stranded_tail) — the run loop holds no lock here.
                self._freeze_stranded_tail("recorder-host child died: stranded tail")
                self._handle_dead_host()
                continue
            if self._host is None:
                time.sleep(
                    0.05
                )  # no models loaded yet → idle, ~0 VRAM (PRD §4.2(1)/§4.2bis)
                continue
            if self._drain:
                # A graceful stop is pending and text() just returned (the final was emitted, or the
                # drain watchdog aborted it). Complete the disarm here, then idle. Checked BEFORE the
                # _listening re-entry so a drained session disarms instead of re-listening.
                self._complete_drain()
                continue
            if self._listening.is_set():
                # blocks until ONE utterance finalizes → on_final on the host's reader thread → returns → re-listen.
                # Returning is NORMAL SEGMENTATION, never session end (the WhisperX-flaw fix, PRD §1 #1).
                #
                # Track in-flight text() (validation Issue 1): abort() can only safely wake a thread
                # that is blocked HERE. The flag is SET just before entering text() and CLEARED the
                # instant it returns, so _safe_abort() (called by stop/toggle/quit) never invokes
                # abort() when the loop is idle in time.sleep(0.05) — which would block forever on
                # was_interrupted.wait() (set only inside text()). See _safe_abort().
                #
                # validation Issue 2 (within-session residual): reset _utterance_finalized here so the
                # NEXT utterance's partials can re-arm _final_pending. Without this reset, the flag set
                # by the previous utterance's on_final would suppress _touch_speech for all later
                # utterances — breaking the drain for genuine new speech. text() returns after ONE
                # final, so each (re-)entry here is exactly the start of a fresh utterance.
                self._utterance_finalized = False
                self._text_in_flight.set()
                try:
                    self._host.text(self.on_final)
                finally:
                    self._text_in_flight.clear()
            else:
                time.sleep(0.05)
        logger.info("shutdown requested; run() loop exiting")

    def _handle_dead_host(self) -> None:
        """Recover from an unexpected recorder-host child death (bugfix Issue 3 / PRD §4.2bis).

        Called from run() when the resident host's `is_alive` is False (the child crashed: CUDA OOM,
        segfault, uncaught exception, OOM-killer). The child is ALREADY gone, so this does NOT call
        host.stop() (nothing to tear down — and stop() on a dead host could block/error); it drops the
        dead reference and resets the daemon to the 'unloaded' lifecycle state UNDER self._lock so a
        consistent snapshot is published. Clears _listening (the child died WHILE listening) so
        voicectl status reports listening: off, sets _load_error so status surfaces the crash, and
        clears both idle clocks. The run() loop then sees self._host is None -> idles (~0 work); the
        NEXT arm re-spawns a fresh child via _load_host() (the _models_loaded=False reset means
        _load_host()'s `if self._models_loaded: return True` guard does NOT short-circuit). Composes
        with idle-unload: _unload_host() re-checks `not self._models_loaded` first -> no-op if this
        ran first. Mirrors the cleanup half of _unload_host() (without the host.stop() teardown).

        Race guard (validation Issue 1): _idle_unload_watchdog -> _unload_host() holds self._lock
        ACROSS _bounded_shutdown() while it kills the child (os.killpg). During that window the run()
        loop's 50 ms liveness check still sees self._host set (it is only nulled AFTER the shutdown
        returns) AND not host.is_alive (the child just died from killpg) -> calls THIS method, which
        blocks on the lock until _unload_host() finishes, then runs and would clobber the clean
        teardown's state with _load_error="recorder-host child died unexpectedly". That makes
        voicectl status show a scary "load error" after ordinary idle-unload (every 30 min of idle).
        Fix: if another path already transitioned us to unloaded (self._host is None and not
        _models_loaded), this racing call is a NO-OP — a clean unload is not a child death. The
        explicit condition also documents why: the dead-host detection is only meaningful when the
        host reference is STILL live (host died but nobody cleaned it up yet).

        P1.M1.T4.S6: a live native owner ends through the terminal action — reason
        'load_failed' while STARTING else 'disconnected', cause 'host-died' — with NO drain
        and NO host.abort/cancel/stop on the dead child (CRITICAL: abort/cancel on a dead
        host can block forever; the child is already gone). Media ducking is released; the
        transcript-free reason + recovery hint surface in the status `native` block and the
        §4.8.1 C journal line. The recovery store is NOT expired here (an ended session
        stays recoverable until daemon exit).
        """
        with self._lock:
            # Race guard (validation Issue 1): a concurrent _unload_host() (or a prior dead-host
            # handling) already dropped the host + cleared _models_loaded. Re-running here would
            # (a) be a no-op on state and (b) clobber _load_error with the "died" message even
            # though _unload_host() cleared it on its clean teardown path. Early-return keeps a
            # successful idle-unload from being misreported as a crash.
            if self._host is None and not self._models_loaded:
                return
            self._host = None
            self._models_loaded = False
            self._context_prompt_active = (
                None  # P1.M2.T5.S2: dead child -> capability gone
            )
            self._listening.clear()
            self._feedback.set_phase("unloaded")
            self._feedback.set_models_loaded(False)
            self._feedback.set_listening(False)
            self._duck_release()  # §4.2quinquies EDGE: child died while ducked — no _disarm ran
            self._load_error = "recorder-host child died unexpectedly"
            self._disarmed_monotonic = None
            self._last_speech_monotonic = None
            # VT-002: the dead child's resolved device is now stale (no recorder exists). Reseed
            # the cache to the UN-PROBED config (NOT None — that would make the next status call
            # probe CUDA, reintroducing VT-001). Combined with the VT-001 seed, status now reports
            # the configured device with models_loaded=False / phase=unloaded / load_error set
            # until the next successful arm re-seeds the cache from the child.
            self._resolved_device_cache = self._unprobed_device_config()
        # P1.M1.T3.S4: the reservation is bound to the recorder host's lifetime. AFTER the lock block
        # (CRITICAL #10 — the terminator delivers off-lock and must not run under this lock).
        with self._lock:
            starting = (
                self._native_owner_live_locked()
                and self._native.stage is Stage.STARTING
            )
        self.terminate_native(
            "load_failed" if starting else "disconnected", cause="host-died"
        )

    def _configure_log_level(self) -> None:
        """Apply cfg.log.level to the `voice_typing` namespace logger (PRD §4.2 'DEBUG via config').

        Namespace-scoped only — NOT basicConfig (handler/root config is P1.M4.T3.S1's job). An invalid
        level string is ignored (leave the default). Tests use pytest caplog (own handler).
        """
        log_cfg = getattr(self._cfg, "log", None)
        level_name = log_cfg.level.upper() if log_cfg is not None else "INFO"
        try:
            logging.getLogger("voice_typing").setLevel(level_name)
        except (ValueError, TypeError):
            logger.warning(
                "invalid log level %r; leaving default", getattr(log_cfg, "level", None)
            )

    def _log_resolved_device(self) -> None:
        """Log the resolved device/models once at startup (CUDA residency proof; PRD acceptance T6).

        Reads self._resolved_device() — the SAME cached resolution status_snapshot() reports — so
        the startup log and voicectl status always agree. After a construction-failure CPU fallback
        (bugfix Issue 3 / P1.M1.T3.S2), main() seeds _resolved_device_cache with
        cuda_check.CPU_FALLBACK, so this logs the ACTUAL cpu recorder (not the driver probe, which
        still sees the GPU). _resolved_device() never raises (it degrades to 'unknown' on probe
        failure); the try/except is retained as a defensive guard.
        """
        try:
            resolved = self._resolved_device()
            logger.info(
                "voice-typing device resolved: device=%s compute_type=%s model=%s",
                resolved["device"],
                resolved["compute_type"],
                resolved["model"],
            )
        except Exception:
            logger.info(
                "voice-typing device resolved: (resolution failed; see cuda_check logs)"
            )

    def on_final(self, text: str) -> None:
        """Gate → clean → type → record + log latency. Fired by RealtimeSTT in a NEW thread.

        P1.M1.T2.S4 (§4.8.1 seed privacy): a confirmed initial-prompt seed is
        recognition-only conditioning — it never reaches displayed text, spacing, latency,
        logs, status, feedback, recovery, replies, or the next session. Immediately after
        the acceptance point below (textproc.clean returned non-empty and the final was not
        dropped), _handoff_context_prompt appends the accepted final to the session
        accumulator and — on the FIRST acceptance of a seeded session — replaces the seed
        with this session's rolling context (or a known-empty prompt). A rejected final
        returns BEFORE that call and never consumes the seed ("say it again").

        NATIVE ROUTE (P1.M1.T4.S4, PRD §4.8.1 B): while a native editor session has capture
        open — the lock-free sentinel self._native_fence is not None (a tuple/None reference
        assigned under _lock; atomic read on this reader thread) — the FIRST statement
        inside _on_final_lock routes this final to _native_on_final and returns, bypassing
        ALL generic output: the cancel-suppression window, StreamingOutput commit, generic
        SessionRecovery, feedback.record_final, the latency log, the desktop notify and the
        evdev guards. _native_final_verdict admits only the CONSUMER CONTRACT identity
        (FinalClass.ACCEPTED and (host_generation, arm_seq) == the latched fence); reject
        codes: "missing" | "kind" | "class:<value>" | "fence" | "filtered" | "ended". A
        rejected final closes the utterance lifecycle (_final_pending False,
        _utterance_finalized True) and NEVER consumes the seed.
        """
        t_final_ready = time.monotonic()  # entry stamp (PRD §4.2 latency logging)
        if (
            not self._listening.is_set()
        ):  # GATE: race guard (PRD §4.2/§8 — utterance may
            return  #   complete right after stop)
        # Serialize clean→type→record→log across concurrent on_final worker threads (bugfix Issue 5 /
        # P1.M2.T2.S1). The gate above stays OUTSIDE the lock (read-only race guard); the lock is
        # SEPARATE from _lock (see __init__) so this never stalls toggle/start/stop and never deadlocks.
        with self._on_final_lock:
            # P1.M1.T4.S4: NATIVE ROUTE FIRST (§4.8.1 B) — before ANY generic output. The
            # listening gate above already ran; everything generic below stays untouched.
            if self._native_fence is not None:
                self._native_on_final(text)
                return
            # validation Issue 1 (2026-11-29): a native session ended THIS arm — a straggler
            # final must drop here, NEVER fall through to generic output. The fence sentinel
            # is cleared by _end_native_locked BEFORE native_cancel's _disarm clears
            # _listening; a final landing in that window passed the gate above with no fence
            # and was committed by the generic streaming path — keystrokes typed for an
            # utterance the user just cancelled (PRD §4.8.1 B "no new recognition accepted
            # or inserted after cancellation" / acceptance #14). Set by EVERY native end
            # cause, cleared on the next arm, so generic sessions are unaffected.
            if self._native_ended_gate:
                if self._streaming_now() and self._pending_tail_len() > 0:
                    # defensive (same shape as the cancel-suppression window): absorb any
                    # stale generic tail so this drop can never rewind+retype it later
                    self._stream.freeze(
                        "native ended (straggler final dropped)",
                        session=True,
                    )
                    self._stream.reset_boundary()
                self._native_reject_final("ended")
                return
            # P1.M2.T7.S1 cancel window: while the flag is set, EVERY final is dropped — the real
            # final that raced the cancel AND the marked sentinel itself. The sentinel (relayed
            # with the "cancelled" mark) closes the window: consume_cancel_mark() True re-arms
            # the pipeline. RACE-SAFE by construction: textproc.clean('') rejection alone cannot
            # tell a racing real final from the sentinel.
            if self._cancel_suppress_final:
                # LOST-SENTINEL SELF-HEAL (see _CANCEL_SUPPRESS_TIMEOUT_S): if the marked
                # sentinel never arrived, this window would stay latched forever and drop
                # EVERY later final — no commit, no reset_boundary — so the streaming tail
                # would accumulate across utterances and each new one would rewind everything
                # back to the edit point (the reported Backspace bug). A final arriving this
                # late cannot belong to the cancelled utterance (its audio was discarded at
                # cancel time): close the window and fall through to normal processing.
                if (
                    self._cancel_suppress_since is not None
                    and time.monotonic() - self._cancel_suppress_since
                    > _CANCEL_SUPPRESS_TIMEOUT_S
                ):
                    logger.warning(
                        "cancel: suppression window open >%.1fs with no marked sentinel — "
                        "the sentinel was lost (cancel raced a text() boundary); closing "
                        "the window and processing this final",
                        _CANCEL_SUPPRESS_TIMEOUT_S,
                    )
                    self._cancel_suppress_final = False
                    self._cancel_suppress_since = None
                    self._cancel_suppress_drops = 0  # healthy close: fresh drop budget
                    # TAIL-ACCUMULATION FIX: while the window was latched, dropped finals
                    # never reset the boundary — partials kept typing and the tail grew
                    # across utterances, so THIS commit rewound "way farther than it ever
                    # typed". Absorb whatever tail accumulated (no keystrokes) and process
                    # this final as a fresh utterance.
                    if self._streaming_now() and self._pending_tail_len() > 0:
                        self._stream.freeze(
                            "cancel-suppression window closed (tail absorbed)",
                            session=True,
                        )
                        self._stream.reset_boundary()
                    # fall through: clean/commit this (new-utterance) final below
                else:
                    consume = getattr(self._host, "consume_cancel_mark", None)
                    if callable(consume) and consume():
                        self._cancel_suppress_final = (
                            False  # sentinel seen; pipeline re-armed
                        )
                        self._cancel_suppress_since = None
                        self._cancel_suppress_drops = (
                            0  # healthy close: fresh drop budget
                        )
                        # BUG-007 / P1.M2.T7.S1: the cancelled utterance is bookended HERE — its
                        # audio was discarded, so no further final can ever come for it. Clear
                        # _final_pending so _request_stop takes the immediate path (a drain would
                        # wait _DRAIN_TIMEOUT_S for a final that cannot arrive), and set
                        # _utterance_finalized so a stray late partial/'speech' of the cancelled
                        # utterance cannot re-arm the flag before the run loop re-enters text()
                        # (same validation-Issue-2 semantics as the two exits below). The run
                        # loop's re-entry into text() resets _utterance_finalized, so genuinely-
                        # new speech (the re-said sentence) re-arms the drain correctly.
                        self._final_pending = False
                        self._utterance_finalized = True
                    # TAIL-ACCUMULATION FIX (latched window): each dropped final is still an
                    # utterance boundary — absorb the tail into the checkpoint (no keystrokes)
                    # so it can never grow across dropped finals into a mass rewind.
                    # Same shape as the timeout self-heal's absorb above: gate on a PENDING
                    # tail. With no tail there is nothing to absorb, and an unconditional
                    # session freeze would leave the engine frozen at the cap force-close's
                    # commit below — the engine's frozen path absorbs WITHOUT keystrokes, so
                    # the force-closed final could never type (P1.M1.T4.S1). A pending tail
                    # still absorbs + resets the boundary exactly as before (the tail can
                    # never grow across dropped finals into a mass rewind).
                    if self._streaming_now() and self._pending_tail_len() > 0:
                        self._stream.freeze(
                            "final dropped (cancel suppression window latched)",
                            session=True,
                        )
                        self._stream.reset_boundary()
                    if self._cancel_suppress_final:
                        # D3.3 re-latch chain bound (P1.M1.T4.S1) — PRODUCT DECISION: cap
                        # consecutive dropped finals since the last HEALTHY close (sentinel
                        # consume / timeout self-heal / this cap / fresh arm). The counter is
                        # deliberately NOT reset by a re-press re-stamp: each press refreshing
                        # it would re-open the unbounded cancel→re-speak chain (one drop per
                        # latch, cap never reached). Closing on a fresh partial was REJECTED:
                        # stray late partials of the cancelled utterance are indistinguishable
                        # from new speech (_touch_speech's documented strays) and a premature
                        # close would admit the racing real final (the double-type bug class
                        # this window exists to prevent). 3 covers the racing final + duplicate
                        # finals; the NEXT drop is by construction the user's re-said sentence.
                        self._cancel_suppress_drops += 1
                        if self._cancel_suppress_drops >= _CANCEL_SUPPRESS_MAX_DROPS:
                            logger.warning(
                                "cancel: suppression window dropped %d consecutive finals "
                                "(sentinel lost + re-latch chain) — force-closing and "
                                "processing this final",
                                self._cancel_suppress_drops,
                            )
                            self._cancel_suppress_final = False
                            self._cancel_suppress_since = None
                            self._cancel_suppress_drops = 0
                            # fall through: the boundary was just reset above; process this
                            # final (same shape + residual risk as the timeout self-heal)
                        else:
                            return  # dropped: no clean, no type_text, no record_final
                    else:
                        return  # sentinel consumed (healthy close above): its final is dropped
            cleaned = textproc.clean(text, self._cfg.filter)
            if not cleaned:  # rejected: blocklist hallucination / below min_chars
                # P1.M6.T2.S2 (R.6): rejected final — content no-op; the shown tail is
                # retained (the gate above already dropped the racing/suppressed finals).
                self._session_recovery.note_rejected()
                # P1.M2.T6.S2: under streaming a rejected final FREEZES the tail as-is
                # (PRD §4.2quater rule 2 — nothing authoritative was decoded, so nothing
                # is rewound) and resets the boundary; the drain/idle flags still run so
                # a pending drain sees the utterance as finished. Rev 1 mode stays
                # today's plain early return, byte for byte.
                if self._streaming_now():
                    # P1.M2.T6.S3 class tag: a rejected final is an UNTRUSTWORTHY decode —
                    # deliberately a SESSION-class freeze. The reset_boundary() on the next
                    # line is this utterance's boundary event (it clears the tail so late
                    # stragglers mirror instead of type); a per-utterance freeze would be
                    # lifted by it immediately, so the freeze must survive every boundary
                    # until reset_session() (fresh arm). The landed S2 test pins frozen=True
                    # across this call — do not retag to per-utterance.
                    self._stream.freeze(
                        "rejected final (blocklist/min_chars)", session=True
                    )
                    self._stream.reset_boundary()
                    # ISSUE-002 (Rev-2 validation): arm the engine's stray-echo guard with
                    # the REJECTED decode. Every partial is relayed with a PAIRED
                    # ('speech', {}) event (the child fires on_speech inside the partial
                    # callback to reset the idle clock), so strays of the dead utterance
                    # DO reach _touch_speech -> resume(). The guard makes resume() — and
                    # the frozen partial path — hold the freeze until the first partial
                    # that is NOT an echo of this text (genuinely-new speech) lifts it
                    # inside the engine and streams live (BUG-001's "next utterance
                    # types", now with the hallucination actually suppressed).
                    arm_guard = getattr(self._stream, "arm_stray_echo_guard", None)
                    if callable(arm_guard):
                        arm_guard(text)
                    self._final_pending = (
                        False  # finalized-by-rejection: a drain can finish
                    )
                    self._utterance_finalized = (
                        True  # validation Issue 2: this text() is done
                    )
                    # BUG-001 / P1.M1.T1.S2: never a silent rejection (PRD h2.5). The tail
                    # is frozen as-is and typing resumes at the first non-echo partial
                    # (genuinely-new speech; engine on_partial lifts the guarded freeze).
                    logger.warning(
                        "streaming: final rejected by filter (blocklist/min_chars); tail frozen "
                        "as-is, typing resumes at the first non-echo partial (new speech)"
                    )
                    self._feedback.notify(
                        "filtered hallucination — not typed; keep dictating"
                    )
                return
            self._final_pending = False  # the in-flight utterance is finalized; a pending drain can finish
            self._utterance_finalized = (
                True  # validation Issue 2: mark this text() invocation done
            )
            cleaned = self._apply_vocabulary(
                cleaned
            )  # P1.M4.T4.S2 contract 5 — ONE corrected final for EVERY consumer below
            self._handoff_context_prompt(
                cleaned
            )  # P1.M1.T2.S4: seed → rolling on the FIRST accepted final — BEFORE any typing/commit
            if self._streaming_now():
                # P1.M2.T6.S2 streaming commit path (the correction pass): the engine
                # corrects the on-screen tail in place (rewind+retype only when the
                # final differs), appends the trailing space, advances the checkpoint.
                # MUST run INSIDE _on_final_lock so a racing cancel() can never
                # interleave rewind keystrokes (lock ordering: the engine never takes a
                # daemon lock back). commit() contains backend failures internally
                # (fail-safe freeze); this wrap only defends the reader thread against
                # the truly unexpected.
                try:
                    self._stream.commit(cleaned)
                except Exception:
                    logger.exception("streaming commit failed for final %r", cleaned)
                t_typed = time.monotonic()  # right after commit typing (PRD §4.2)
            else:
                # Rev 1 rollback hatch (output.streaming=false): the pre-S2 body
                # VERBATIM — no StreamingOutput backend call can occur in this mode.
                payload = cleaned + (" " if self._cfg.output.append_space else "")
                try:
                    self._backend.type_text(
                        payload
                    )  # may raise → caught so the on_final thread survives
                except Exception:
                    logger.exception("typing backend failed for final %r", cleaned)
                t_typed = (
                    time.monotonic()
                )  # right after type_text (PRD §4.2 latency logging)
                # P1.M2.T5.S2: Rev 1 committed accumulator — asr.context_prompt=true +
                # output.streaming=false is a legal combination and must not silently
                # disable conditioning. StreamingOutput is deliberately NOT touched in
                # this mode (T6.S2 pinned the rollback hatch keystroke-identical), so
                # the daemon accumulates the committed text itself, mirroring
                # StreamingOutput.commit's join discipline (single-space join, then the
                # trailing space iff append_space).
                self._rev1_committed = (
                    self._rev1_committed.rstrip() + " " + cleaned
                ).lstrip()
                if self._cfg.output.append_space:
                    self._rev1_committed += " "
            self._feedback.record_final(
                cleaned
            )  # recognition is final regardless of typing success
            self._session_recovery.note_final(
                cleaned
            )  # P1.M6.T2.S2 (R.6): accepted final → recovery draft (stream-edit: no key —
            #   the single post-record_final funnel fires once per utterance, G7)
            record = self._latency.finalize_utterance(
                text=cleaned, t_final_ready=t_final_ready, t_typed=t_typed
            )
            # Structured per-utterance latency line — T1 (test_feed_audio) parses this. Stable prefix +
            # key=value tokens; text=<repr> is LAST (repr may contain spaces). *_ms are 'n/a' when no
            # on_vad_stop preceded this final (t_speech_end is None). (PRD §6 latency targets.)
            logger.info(
                "%s event=%s speech_end_to_final_ms=%s final_to_typed_ms=%s total_ms=%s "
                "partials=%d ts_epoch=%.3f text=%r",
                _LATENCY_LOG_PREFIX,
                record["event"],
                record["speech_end_to_final_ms"]
                if record["speech_end_to_final_ms"] is not None
                else "n/a",
                record["final_to_typed_ms"],
                record["total_ms"] if record["total_ms"] is not None else "n/a",
                record["partials"],
                record["ts"],
                cleaned,
            )
            logger.debug(
                "voice-typing latency debug: t_speech_end=%s t_final_ready=%.4f t_typed=%.4f",
                record["t_speech_end"] if record["t_speech_end"] is not None else "n/a",
                record["t_final_ready"],
                record["t_typed"],
            )
            if self._streaming_now():
                # P1.M2.T6.S3: the utterance-boundary event — lifts a PER-UTTERANCE freeze
                # (e.g. user keypress) exactly once per utterance, AFTER the commit: a frozen
                # commit absorbs the tail first, then the boundary unfreezes the engine so the
                # next utterance streams. Behavior-neutral on the healthy path (commit()
                # already cleared tail/suppression internally).
                self._stream.reset_boundary()
                # P1.M2.T5.S2: refresh the rolling context prompt AFTER the commit —
                # prompt_engine.rolling_context_prompt(self._stream.committed) pushed
                # via host.set_prompt (formalizes the thin T6.S2 seam). Deliberate
                # NO-OPs elsewhere (documented on _refresh_context_prompt): rejected
                # finals (blocklist/min_chars — committed unchanged, early return
                # above), cancel() (the fragment is never committed), and unload
                # teardown (a respawned child starts prompt-free).
                self._refresh_context_prompt()
            else:
                # P1.M2.T5.S2: the Rev 1 hatch refreshes too (the accumulator was
                # appended in the type branch above) — BOTH output modes condition
                # the next decode on the rolling committed context.
                self._refresh_context_prompt()

    def _duck_engage(self) -> None:
        """Best-effort media-ducking engage at the arm seam (PRD §4.2quinquies, P1.M2.T3.S1).

        Called from _arm() immediately after set_listening(True) — the ONE engage choke point
        (covers every arm: start, toggle, warm/cold). _arm() runs UNDER self._lock, so this is
        safe only because the AsyncDucker dispatch returns immediately (the subprocess work
        runs on its vt-ducking worker — nothing blocking is ever added at this seam, the NEW-2
        wedge class). set_ducked(True) mirrors the DESIRED state into state.json — the
        crash-safety signal T3.S2's boot self-heal reads (conservative: errs "ducked" if we die
        between dispatch and apply, where a boot-time release is a safe no-op when wrong).
        Enhancement, NEVER a gate: any failure is one WARNING and the arm proceeds.
        """
        d = self._ducker
        if (
            d is None
        ):  # duck_mode="off" ⇒ no-op: byte-identical behavior (shipped default is "mpris")
            return
        try:
            d.engage()  # AsyncDucker: non-blocking dispatch (S4); idempotent, coalesced
            self._feedback.set_ducked(True)
        except Exception:
            logger.warning("ducking: engage dispatch failed (ignored)")

    def _duck_release(self) -> None:
        """Best-effort media-ducking release on EVERY disarm path (PRD §4.2quinquies).

        Called from _disarm()'s toast site (manual stop / toggle-off immediate + graceful-drain
        completion + idle auto-stop + Rev-3 HALT all funnel into _disarm), from
        request_shutdown() right after _shutdown.set() (quit + SIGTERM), and from
        _handle_dead_host() (child death while ducked — that path fires the stop toast WITHOUT
        _disarm). NOT from cancel(): Backspace-cancel keeps the mic hot (PRD). Same discipline
        as _duck_engage — never a gate, one WARNING max, safe under self._lock.
        """
        d = self._ducker
        if d is None:
            return
        try:
            d.release()  # AsyncDucker: non-blocking dispatch (S4); idempotent, latest-wins
            self._feedback.set_ducked(False)
        except Exception:
            logger.warning("ducking: release dispatch failed (ignored)")

    def _clear_context_prompt(self) -> None:
        """Queue the child's context-prompt CLEAR (set_prompt("")), best-effort (P1.M2.T5.S2).

        P1.M6.T3.S1 extracted _arm's inline clear VERBATIM into this helper so the arm path
        and any other caller reuse the exact same gates + put — behavior-identical; do not
        'improve'. From _arm it is called BEFORE the arm/mic cmd: the child reads its cmd
        queue FIFO between utterances, so a warm re-arm (the child stays resident across
        disarm/arm, §4.2bis) never conditions the session's FIRST decode on the previous
        session's text — the child blocks in text() right after arming. An idle-unload
        respawn starts a fresh child (prompt already None), so the clear is a harmless
        no-op there. Gated like the commit-time push (config AND the child's ready flag);
        the put is best-effort (S1 contract) — no retries; NEVER raises into the caller,
        takes no daemon lock.
        """
        if self._cfg.asr.context_prompt and self._context_prompt_active is True:
            clearer = getattr(self._host, "set_prompt", None)
            if callable(clearer):
                try:
                    clearer("")
                except Exception:
                    logger.debug("context-prompt clear failed (ignored)", exc_info=True)
            else:
                logger.debug(
                    "context-prompt clear skipped: host has no set_prompt seam"
                )

    def _arm(self, streaming: bool | None = None, *, native: bool = False) -> None:
        """Private: arm mic + set listening + notify. Called under the lock by _start_fenced.

        `streaming` selects THIS session's output mode (see _session_streaming in __init__):
        None = the configured default, True = stream, False = block. Resolved at every arm
        (not at construction) so a config edited underneath a resident daemon is honored.

        P1.M1.T2.S3: the context-prompt seed/clear POLICY is decided by the fenced seam BEFORE this
        method runs (a confirmed seed skips the clear — the seed IS the prompt; a confirmed clear
        proves the child prompt-None; hosts without a confirmed channel get the legacy best-effort
        clear from the seam's commit step, still before the mic cmd below). This method only arms:
        it must run LAST (it sets _listening first — once it returns, the run loop may enter
        text()), so everything abortable happens before it.

        P1.M1.T2.S4: the arm also resets the seed-handoff per-session state — the accepted-finals
        accumulator (_session_accepted) and the done flag (_seed_handoff_done). _seed_handoff_pending
        is the fenced seam's (set beside _seed_active on an applied prime) and is NEVER reset here.

        set_listening(True) fires the transient 'Recording' start toast (feedback.py). A COLD first
        arm is preceded by a 'Loading…' toast from _load_host(); a warm arm fires only 'Recording'.

        P1.M1.T4.S4: native=True (a native editor session's arm) skips ONLY the generic-session
        setup — the engine output-mode pin, the generic recovery draft and the engine session
        reset (§4.8.1 B: no stream-engine session state for native) — while the mic, the
        listening gate, the lifecycle feedback and ducking run unchanged, and it latches the
        native arm fence AFTER the mic opens (fail-closed: no fence → no capture).
        """
        self._listening.set()
        # P1.M4.T3.S2: install THIS arm's vocabulary session — ONE install/reset mechanism
        # (CRITICAL #9): _start_fenced stashes the resolved session in _vocab_pending just
        # before the commit's _arm call; a direct _arm() with nothing pending installs fresh
        # defaults (state "none"). Counts/codes only — the session never carries entries.
        self._vocab = getattr(self, "_vocab_pending", None) or _VocabSession()
        self._vocab_pending = None
        self._sync_preferred_terms()  # P1.M4.T4.S2: engine guard exemption tracks THIS arm's terms
        self._native_ended_gate = (
            False  # validation Issue 1: a fresh arm re-opens generic
        )
        # admission — the native-ended drop latch must never survive into THIS session.
        # P1.M1.T4.S4: generic-session setup ONLY — a native arm skips the engine output-mode
        # pin and the generic recovery draft (§4.8.1 B: no stream-engine session state, no
        # generic SessionRecovery for native; the lifecycle stores below run for BOTH routes).
        if not native:
            # Per-session output mode: resolve BEFORE the engine's reset_session() so the engine
            # and the daemon agree from the first partial on. Defensive getattr (engine doubles).
            # None = plain start/toggle: the config stays the source of truth for this session
            # (read live, so a config edited underneath a resident daemon is honored); a *-block /
            # *-stream arm PINS the mode for this one session only.
            self._session_streaming = None if streaming is None else bool(streaming)
            set_mode = getattr(self._stream, "set_streaming", None)
            if callable(set_mode):
                set_mode(self._streaming_now())
            # P1.M6.T2.S2 (R.6): fresh recovery draft per arm (resets any stale draft state).
            self._session_recovery.open_session()
        self._final_pending = False  # Issue 2: fresh arm = no utterance in flight (clear stale stray partials)
        self._utterance_finalized = (
            False  # validation Issue 2: fresh arm = no final yet for this session
        )
        self._cancel_suppress_final = (
            False  # P1.M2.T7.S1: a fresh arm re-arms the final pipeline
        )
        self._cancel_suppress_since = (
            None  # LOST-SENTINEL SELF-HEAL: fresh arm, fresh window
        )
        self._cancel_suppress_drops = 0  # D3.3: fresh arm, fresh (full) drop budget
        if not native:  # P1.M1.T4.S4: no stream-engine session state for native
            stream_reset = getattr(
                self._stream, "reset_session", None
            )  # P1.M2.T6.S2: NEW session
            if callable(stream_reset):
                stream_reset()  # a fresh arm legitimately unfreezes; engine strings reset for the session
        # P1.M2.T5.S2: fresh session = fresh rolling context (daemon-side trackers reset here).
        # P1.M1.T2.S3: the context-prompt CLEAR/SEED policy moved into _start_fenced — the prompt
        # state is CONFIRMED (applied / proven clear) BEFORE this arm opens the mic, never an
        # unconditional fire-and-forget clear (which would erase a confirmed seed). The legacy
        # best-effort clear for hosts WITHOUT a confirmed channel fires in the seam's commit step,
        # still BEFORE this mic cmd (the FIFO pin holds).
        self._rev1_committed = ""
        # P1.M1.T2.S4: per-session seed-handoff state. _seed_handoff_pending is deliberately
        # NOT reset here — the fenced seam sets it (beside _seed_active on an applied prime)
        # BEFORE this body runs; resetting it would erase the seam's mark (CRITICAL: the seed
        # arm's hook fires before _arm is called).
        self._session_accepted = []  # fresh session = THIS session's accepted finals only
        self._seed_handoff_done = False
        self._armed_monotonic = (
            time.monotonic()
        )  # keypress-disarm grace window anchor (note_user_keypress)
        self._last_speech_monotonic = (
            time.monotonic()
        )  # start the idle auto-stop clock fresh
        self._disarmed_monotonic = (
            None  # armed -> idle-UNLOAD clock inactive (P1.M3.T1.S1)
        )
        if self._host is not None:
            self._host.set_microphone(True)
        # P1.M1.T4.S4: latch the native arm fence AFTER the mic cmd (the host bumps arm_seq
        # BEFORE its put — T4.S3 Critical #4), inside this _lock hold (the _start_fenced call
        # site commits the reservation under the same hold). Fail CLOSED: without a latched
        # fence the capture must not open — close the mic, clear listening, end the
        # reservation, stay disarmed (a native session without a fence must never capture).
        if native and not self._native_open_capture_locked():
            if self._host is not None:
                self._host.set_microphone(False)
            self._listening.clear()
            self._end_native_locked("delivery_failed", "no-fence")
            logger.warning("native: arm fence could not be latched; capture not opened")
            return
        self._feedback.set_mode(
            "lite"
        )  # Rev 2 single-mode constant (§4.6 schema stable; ctl renders it)
        self._feedback.set_listening(True)
        self._duck_engage()  # §4.2quinquies: duck media while armed (non-blocking dispatch)
        self._refresh_mic_status()  # TTL-cached (Issue 3 / P1.M2.T2.S1): re-probes at most once / 30s
        # P1.M2.T7.S2: once-only zero-keyboard WARNING (latched — see _warn_no_keyboards_once).
        self._warn_no_keyboards_once()

    def _disarm(self) -> None:
        """Private: disarm mic + clear listening + notify. Called under lock.

        NOTE: host.abort() is deliberately NOT called here (see start/stop/toggle, which call
        it AFTER releasing _lock). Calling abort() under _lock was the root cause of the transient
        control-lock wedge under rapid automated toggling (validation NEW-2): if the abort() (proxied
        to the child) blocks briefly on the recorder's internal state during a fast re-arm, the handler
        thread holds _lock and serializes every later start/stop/toggle (voicectl start/stop/toggle
        then hit `timeout` → exit 124; only the lock-free `status` stays responsive). Moving abort()
        out from under _lock is safe because (a) the listening Event gate in on_final + the run()
        loop already guarantee correctness the instant _listening is cleared (no finals typed, no
        new text() calls), (b) set_microphone(False) (proxied to the child) already halts audio
        queueing, and (c) abort() is merely a nudge to unblock a sleeping text(); called right after
        lock release it still wakes the same sleeping text(), and the loop re-checks _listening
        (already cleared). A fast re-arm races the delayed abort() harmlessly: abort() is a no-op
        when no text() is blocked, and any straggler final is dropped by the on_final gate.
        (bugfix validation NEW-2)
        """
        self._listening.clear()
        self._stop_seq += (
            1  # P1.M1.T2.S3: a stop landed — aborts any in-flight fenced arm's commit
        )
        self._final_pending = False  # Issue 2: disarm clears any stale stray-partial flag (defense in depth)
        self._utterance_finalized = (
            False  # validation Issue 2: session ends -> no final on record
        )
        self._last_speech_monotonic = None  # not listening → idle clock is inactive
        self._disarmed_monotonic = (
            time.monotonic()
        )  # start the idle-UNLOAD clock (P1.M3.T1.S1)
        # P1.M6.T2.S2 (R.6): close the recovery session BEFORE the engine reset (G4 —
        # pending_tail is event-fed, never read from the engine here; the order documents
        # the invariant). Counts-only log line (G6 — never session text).
        _sr_completed = self._session_recovery.close_session()
        if _sr_completed is not None:
            logger.info(
                "session recovery: session completed finals=%d tail_chars=%d bytes=%d "
                "truncated=%d store=%d",
                len(_sr_completed.finals),
                len(_sr_completed.tail),
                _sr_completed.byte_len(),
                int(_sr_completed.truncated),
                self._session_recovery.count(),
            )
        stream_reset = getattr(
            self._stream, "reset_session", None
        )  # P1.M2.T6.S2: session over
        if callable(stream_reset):
            stream_reset()  # engine strings reset; the pending tail simply stays typed (T6.S3 owns cleanup)
        if self._host is not None:
            self._host.set_microphone(False)
        self._feedback.set_listening(False)
        self._duck_release()  # §4.2quinquies: EVERY disarm path unducks (stop/toggle-off/drain/auto-stop/HALT)
        self._feedback.set_phase(
            "idle"
        )  # Issue 2 / P1.M2.T1.S1: 'loaded / not listening' ⇒ phase idle (PRD §4.2bis, §4.6)
        # P1.M1.T4.S5: the native owner's mic just closed — its tail settles or ends (under
        # _lock; Timer.arm/cancel are the only non-attribute calls allowed here). A DRAINING
        # session with unsettled offers gets the bounded ACK-settlement window; anything else
        # ends right here with the recorded drain reason ('stopped' if none). on_end is
        # delivered off-lock by the kicker/watchdog, never under this lock.
        if self._native_owner_live_locked():
            self._native_mic_closed_locked()
        # NOTE: caller MUST call self._safe_abort() AFTER releasing _lock (see start/stop/toggle).

    def _touch_speech(self) -> None:
        """Mark 'recognized speech happened now' — resets the idle auto-stop clock + flags an
        in-flight utterance.

        Wired into the host's 'speech' event (the child's realtime partial callback fires
        on_speech → ('speech', {}) → the host reader thread calls this). Called from the host's
        reader thread; the stores are atomic in CPython. Finals are always preceded by partials, so
        this single hook covers all active speech. _final_pending (cleared in on_final) lets
        _request_stop tell "an utterance is in flight" from "idle" so a premature stop can drain.

        Validation Issue 2 (within-session residual): the idle-clock reset (_last_speech_monotonic)
        fires on EVERY partial — correct, recognized words keep the auto-stop clock alive. But
        _final_pending must NOT be re-armed by a stray post-final partial: once on_final set
        _utterance_finalized for this text() invocation, further partials belong to the just-
        finished utterance (the final is the LAST event of an utterance; the run loop re-enters
        text() for the NEXT one). _utterance_finalized is reset False only when the run loop
        (re-)enters text(), so a stray late partial cannot resurrect a ~5s drain.

        P1.M1.T4.S4: native sessions skip ONLY stream.resume() — the idle-clock reset and
        the _final_pending flag still run (lifecycle-only).
        """
        # BUG-001 / P1.M1.T1.S2 (re-scoped by the Rev-2 validation, ISSUE-001/ISSUE-002):
        # this hook fires on EVERY stabilized partial (the child's on_speech hook lives
        # inside the partial callback to reset the idle auto-stop clock), so resume() is
        # the per-partial seam — deliberately stray-safe BY ENGINE CONTRACT, not by
        # event ordering: resume() never lifts a per-utterance (user-keypress) freeze
        # (that one lifts only at reset_boundary()), and never lifts a rejected-final
        # freeze while the engine's stray-echo guard holds (that one lifts at the first
        # non-echo partial, inside engine on_partial). What it DOES do here, every
        # partial: clear post-cancel suppression, and lift a stranded non-backend
        # session freeze. Must run BEFORE the _final_pending guard: after a rejected
        # final _utterance_finalized is already True, and clearing post-cancel
        # suppression is needed precisely then. (The old claim that a stray late partial
        # never reaches this hook was FALSE — it arrives right here, paired with its
        # partial.)
        # BUG-002 / P1.M1.T2.S2: this is the ONE post-cancel lift point — the on_final
        # sentinel branch deliberately does NOT resume (a stray late final of the cancelled
        # utterance must not lift suppression; only new speech may).
        if (
            self._native_fence is None
        ):  # P1.M1.T4.S4: native never touches the stream engine
            self._stream.resume()
        self._last_speech_monotonic = time.monotonic()
        if not self._utterance_finalized:
            self._final_pending = True

    def _on_partial(self, text: str) -> None:
        """Handle a realtime partial from the host's reader thread (P1.M3.T2.S2 re-plan).

        Routes the partial through the streaming engine (P1.M2.T6.S2): extend/revise
        typing with guards — the engine mirrors into the Feedback partial on EVERY path
        (streaming disabled = verbatim raw-partial mirror, Rev 1 parity), so
        state.json keeps showing what the user sees — and count it for the latency log.
        The 'speech' event (fired alongside by the child's on_speech hook) drives
        _touch_speech separately (which flags the in-flight utterance for the drain).
        Called from the host reader thread (daemon thread). The engine never raises
        (backend calls are fail-safe wrapped).

        P1.M1.T4.S4: for a native session this hook is lifecycle-only — it returns right
        after the gate (partials never reach the stream engine, recovery or latency; the
        paired 'speech' event drives _touch_speech for the idle clock).

        P1.M4.T4.S1 (PRD §4.11 contract 5): the partial is CORRECTED before it reaches the
        engine — `correct(text, self._vocab.rules, right_closed=False)` immediately before
        `on_partial`, AFTER every native return (native preview stays raw; block mode mirrors
        the corrected text). Ordering is the whole contract: the displayed tail is always a
        corrected partial, so the engine's minimal-edit diff compares corrected-vs-displayed
        (never raw-vs-corrected) and the vocabulary rewrite lands in ONE minimal edit at the
        moment the right boundary is known — right_closed=False makes a match ending at text
        end WAIT (an incomplete 'Hyperlan' is never rewritten). `correct` is pure and runs on
        this reader thread; it is NEVER called from the stop/drain/cancel paths, so a tail
        left by immediate stop is never rewritten.
        """
        if (
            not self._listening.is_set()
        ):  # GATE: race guard (BUG-004 / P1.M1.T4.S1) — a stray
            return  #   post-disarm partial must neither type nor count into latency
        slot = self._native_partial_slot  # lock-free reference read (CPython atomic)
        if slot is not None:
            # 2026-11-30 native streaming: a DISPLAY-ONLY preview for the editor. Nothing
            # generic runs (no stream engine, recovery, latency, feedback); the session tick
            # sends it through the pump — the reader thread never writes a frame.
            slot.set(_partial_wire_text(text))
            self._native_offer_evt.set()  # wake the tick (the pump is the single writer)
            return
        if self._native_fence is not None:  # P1.M1.T4.S4: lifecycle-only otherwise
            return  # (the paired 'speech' event drives _touch_speech; nothing generic runs)
        if (
            self._native_ended_gate
        ):  # validation Issue 1: a straggler partial of an ENDED
            return  # native session (fence-cleared→_disarm window) must not mirror into
        #   the generic stream engine — same race window as on_final's gate above.
        # PRD §4.11 contract 5 (P1.M4.T4.S1): correct BEFORE the diff (see docstring).
        # getattr guard: duck-typed test daemons never run __init__ (self._vocab may be
        # absent); _VocabSession.rules defaults to []. No I/O, no locks, no text logging.
        rules = getattr(self, "_vocab", None)
        text = correct(
            text, rules.rules if rules is not None else [], right_closed=False
        )
        self._stream.on_partial(text)
        # P1.M6.T2.S2 (R.6): the engine tail is now current — newest visible fragment wins.
        # Defensive getattr (the _pending_tail_len seam style): minimal stream doubles in the
        # untouched suites lack .tail; the real StreamingOutput always has it (streaming.py).
        self._session_recovery.note_tail(getattr(self._stream, "tail", ""))
        self._latency.note_partial(text)

    def _request_stop(self) -> None:
        """Stop listening — gracefully: let the final model finish an in-flight utterance, then disarm.

        The user presses the hotkey (toggle-off) or `voicectl stop`. If an utterance is in flight
        (the run loop is blocked inside text() AND speech has occurred with no final yet for THIS
        text() invocation) we do NOT abort — aborting kills the large model mid-finalization and
        drops its text. Instead we set a drain flag and let text() return the natural final
        (on_final types it), after which the run loop completes the drain (disarms). A watchdog
        aborts the rare case where no final ever fires so the drain can't hang. If NOTHING is in
        flight (idle, or the last utterance already finalized) we disarm immediately + abort as
        before — responsive when there's nothing to wait for. Routed by stop()/toggle()'s disarm
        branch.

        _final_pending is a reliable "utterance in flight" signal because _touch_speech refuses to
        re-arm it once on_final has set _utterance_finalized for this text() invocation (validation
        Issue 2 within-session residual): a stray post-final realtime partial cannot resurrect a
        ~5s drain the way it could when _final_pending was set on every partial.

        NATIVE (P1.M1.T4.S5): a LISTENING native owner is routed to native_stop — always
        drains the in-flight utterance, independent of asr.graceful_stop; STARTING →
        _stop_native_start; DRAINING → no-op (first reason wins). Only a daemon with NO
        native reservation reaches the generic branch below, byte-identical behaviour.
        """
        with self._lock:
            r = self._native
            native_stage = r.stage if (r is not None and r.live) else None
        if native_stage is Stage.LISTENING:
            # P1.M1.T4.S5: a native stop ALWAYS drains the in-flight utterance — the generic
            # graceful_stop heuristic below never dictates native semantics (§4.8.1 B).
            self.native_stop("stopped")
            return
        if native_stage is Stage.STARTING and self._stop_native_start():
            return
        if native_stage is Stage.DRAINING:
            # P1.M1.T4.S5: already winding down — first reason wins; a repeated control stop
            # neither restarts nor FORCE-ENDS the drain (the in-flight utterance keeps its
            # bounded wait). It only completes an ALREADY-SETTLED wind-down (mic closed,
            # nothing in text()): the tail then ends with the recorded reason, or starts the
            # ACK-settlement window — mirroring what _complete_drain just did. A legacy tag
            # (_native_drain_or_stop) followed by stop() still ends the session this way.
            with self._lock:
                if not self._text_in_flight.is_set():
                    self._native_mic_closed_locked()
            self._flush_native_end()
            return
        if native_stage is not None:
            return  # STARTING but raced (lost/ended between the two lock holds): idempotent
        if (
            self._cfg.asr.graceful_stop
            and self._host is not None
            and self._text_in_flight.is_set()
            and self._final_pending
        ):
            self._begin_drain()
        else:
            # IMMEDIATE stop (default since 2026-10; graceful_stop=false): disarm NOW — mic
            # off, engine reset, toast — never wait on the child's decode. The racing final
            # is dropped by the _listening gate in on_final; the tail stays typed as-is
            # (session reset, no keystrokes). "All the way. No exceptions."
            with self._lock:
                self._disarm()
            if self._host is not None:
                self._safe_abort()

    def _streaming_now(self) -> bool:
        """THIS session's output mode: True = stream (live partials), False = block.

        The one reader for every session-scoped streaming decision (on_final's commit vs
        direct-type branch, the rejected-final freeze, cancel/stranded-tail gates, the context
        prompt source). The per-session override is set only by an explicit start-block /
        start-stream (toggle-*) arm; a plain arm clears it and the config is read live."""
        if self._session_streaming is None:
            return self._cfg.output.streaming
        return self._session_streaming

    def _pending_tail_len(self) -> int:
        """Chars of the tentative tail typed since the last commit checkpoint. 0 = nothing pending.

        Narrow seam over the P1.M2.T6 streaming state. Defensive getattr: cancel() (P1.M2.T7.S1)
        must land standalone and keep working before AND after T6's real StreamingOutput API
        arrives — T6 snaps onto this single call site.
        """
        stream = getattr(
            self, "_stream", None
        )  # StreamingOutput (P1.M2.T6) — may not exist yet
        if stream is None or not self._listening.is_set():
            return 0
        getter = getattr(stream, "pending_tail_len", None)
        return int(getter()) if callable(getter) else 0

    def _reset_stream_after_cancel(self) -> None:
        """Fresh tail at the current cursor; committed text unchanged. No-op pre-T6 (P1.M2.T7.S1).

        Also clears the Feedback partial mirror so state.json's partial shows the (now-empty)
        tail instead of the cancelled fragment. Never raises (the T6 reset may not exist yet).
        """
        stream = getattr(self, "_stream", None)
        reset = getattr(stream, "reset_after_cancel", None)
        if callable(reset):
            reset()  # T6: clears the tail, suppresses partial typing until the next boundary
        self._feedback.update_partial("")

    def note_user_keypress(self) -> None:
        """P1.M2.T6.S3 / PRD §4.2quater rule 5 seam: a NON-Backspace user keypress was observed.

        Forwards to StreamingOutput.note_user_keypress(), which freezes a pending tail
        PER-UTTERANCE — "never type over the user's cursor": the engine stops typing and
        revising the utterance until the next boundary (its commit absorbs the tail without
        keystrokes, then the boundary unfreezes the engine). The T7.S2 evdev listener is the
        intended caller — this seam lands standalone so the listener only ever calls this one
        daemon method; do NOT add evdev/device code here (Backspace-cancel is T7.S1, landed).
        Gated on _listening (a keypress while idle touches no engine state) and written in the
        defensive-getattr style of _pending_tail_len. Safe from ANY thread: the engine's
        internal lock serializes with on_partial/commit; never raises.

        P1.M1.T4.S4: a NO-OP while a native session is listening — the editor's own input
        (which is what a user is typing there) must neither HALT nor cancel native
        dictation: no disarm, no cancel, no abort, no engine touch, mic stays on.
        """
        if not self._listening.is_set():
            return
        if (
            self._native_fence is not None
        ):  # P1.M1.T4.S4: native keypresses are expected input
            return
        if self._cfg.cancel.keypress_action == "disarm":
            # HALT semantics (user decision 2026-10): any real keypress while armed stops
            # dictation ENTIRELY — mic off, engine reset, no drain, no late keystrokes.
            # GRACE: the arm hotkey's own chord (Ctrl/Super/Alt/D) arrives as EV_KEY presses
            # right after arming — without this window every arm would instantly self-disarm.
            # (Modifier-only presses are already filtered in key_listener.parse_key_event.)
            armed_at = getattr(self, "_armed_monotonic", None)
            if armed_at is not None and time.monotonic() - armed_at < 1.5:
                return
            logger.warning(
                "voice-typing: user keypress while armed — halting dictation (disarm)"
            )
            with self._lock:
                if (
                    self._listening.is_set()
                ):  # re-check under the lock (racing stop/toggle)
                    self._disarm()
            if self._host is not None:
                self._safe_abort()
            return
        stream = getattr(self, "_stream", None)
        note = getattr(stream, "note_user_keypress", None)
        if callable(note):
            note()

    # --- P1.M2.T7.S2: the KeyListener callback wrappers + lifecycle (PRD §4.2quater) ---------

    def _on_cancel_backspace(self) -> None:
        """PRD §4.2quater Backspace-cancel gesture (P1.M2.T7.S2): a physical Backspace press.

        Runs on a KeyListener reader thread with NO daemon locks held. cancel() self-gates on
        armed-ness + pending tail and is idempotent (proven by the S1 tests), so a Backspace
        while disarmed or with no tail is a plain user-editing no-op here; the is-active check
        is just the cheap first gate (cancel() takes self._lock internally — we hold none).
        """
        if self._listening.is_set():
            self.cancel()

    def _on_user_keypress(self) -> None:
        """PRD §4.2quater rule 5 (P1.M2.T7.S2): a NON-Backspace keypress was observed.

        Forwards to note_user_keypress() (T6.S3), which is already gated on _listening and
        pending-tail — a keypress while idle or with no tail is a no-op there.
        """
        self.note_user_keypress()

    def _start_key_listener(self) -> None:
        """Start the passive evdev Backspace-cancel listener (P1.M2.T7.S2). NEVER raises.

        Called ONCE by run() — NOT at the first _arm(): run() is the repo's hermetic boundary
        for background threads (mirrors the idle watchdogs) and the unit suite exercises _arm()
        heavily; it must never open real /dev/input nodes. start() is idempotent, takes no
        daemon locks, and spawns only daemon=True threads, so calling it here (before any arm)
        is behaviorally identical: events stay inert until _listening is set.
        """
        listener = self._key_listener
        if listener is None:  # on_backspace=false (or a None injection): pure no-op
            return
        try:
            watched = listener.start()
        except Exception:  # pylint: disable=broad-except — the listener must never break boot
            logger.warning(
                "voice-typing cancel-listener: start failed; Backspace-cancel unavailable"
                " (voicectl cancel keybind still works)",
                exc_info=True,
            )
            return
        if watched:
            logger.info(
                "voice-typing cancel-listener watching %d keyboard(s): %s",
                len(watched),
                watched,
            )

    def _warn_no_keyboards_once(self) -> None:
        """P1.M2.T7.S2 fail-safe (PRD §4.2quater): if the listener started with ZERO readable
        keyboards, log ONE WARNING at the first arm, then stay silent forever — no retry storm,
        and the `voicectl cancel` keybind (S1) still works. Called from _arm() (under _lock)."""
        listener = self._key_listener
        if listener is None or self._cancel_listener_warned:
            return
        if not listener.started or listener.device_count > 0:
            return  # not started yet (tests), or keyboards ARE being watched — nothing to warn about
        self._cancel_listener_warned = True  # latch: later arms stay silent
        logger.warning(
            "voice-typing cancel-listener: no readable keyboard devices; Backspace-cancel"
            " unavailable (voicectl cancel keybind still works)"
        )

    def _freeze_stranded_tail(self, reason: str) -> None:
        """SESSION-freeze a typed streaming tail that can never be committed (P1.M2.T6.S3,
        PRD §4.2quater rule 4).

        Called from the drain watchdog (Timer thread) and the run-loop child-death branch —
        always OUTSIDE self._lock: cancel() takes daemon _lock THEN the engine lock, so engine
        calls under self._lock would invert that order (the engine's internal lock is the
        serializer, mirroring _complete_drain's out-of-lock discipline). The frozen tail stays
        on screen exactly as last shown — never rewound, never deleted; reset_session() at the
        next disarm/arm clears engine strings WITHOUT keystrokes, and only an explicit cancel
        (T7.S1) removes text. Defensive getattr + tail gate mirror the _pending_tail_len seam:
        no-op when the engine is a Rev 1 pass-through (its tail is always empty there) and when
        the S3 freeze API is absent. Never raises.
        """
        if not self._streaming_now():
            return
        if self._pending_tail_len() <= 0:
            return
        stream = getattr(self, "_stream", None)
        freeze = getattr(stream, "freeze", None)
        if callable(freeze):
            freeze(reason, session=True)

    def _sync_preferred_terms(self) -> None:
        """P1.M4.T4.S2: hand the engine THIS arm's preferred TERMS (spellings only; never the heard
        forms; never logged) so apply_streaming_guards never lowercases a term at a fragment start.
        Round-004 BUG-002: the arm's RULES ride along — the engine holds an UNDECIDED trailing
        correction candidate off the screen and lands a pure-correction divergence immediately
        instead of paying the revision debounce (2 s freeze + rewind per mid-sentence term)."""
        sess = getattr(self, "_vocab", None)
        terms = (
            tuple(dict.fromkeys(r.term for r in sess.rules)) if sess is not None else ()
        )
        rules = tuple(sess.rules) if sess is not None else ()
        stream = getattr(self, "_stream", None)
        if getattr(stream, "preferred_terms", None) != terms and hasattr(
            stream, "preferred_terms"
        ):
            stream.preferred_terms = terms
        if getattr(stream, "correction_rules", None) != rules and hasattr(
            stream, "correction_rules"
        ):
            stream.correction_rules = rules

    def _apply_vocabulary(self, cleaned: str) -> str:
        """P1.M4.T4.S2 (PRD §4.11 contract 5): the ONE final-acceptance correction. Runs right
        after textproc.clean returned non-empty at BOTH acceptance points, BEFORE the seed→rolling
        handoff, typing, the native offer, feedback and recovery — every consumer sees the same
        corrected final. Utterance end is a right boundary. Pure; no I/O; never logs text."""
        sess = getattr(self, "_vocab", None)
        rules = sess.rules if sess is not None else []
        self._sync_preferred_terms()
        return correct(cleaned, rules, right_closed=True)

    def _handoff_context_prompt(self, accepted: str) -> None:
        """P1.M1.T2.S4 (§4.8.1 "confirmed seed before capture"): replace the seed exactly once.

        Called from on_final at the ACCEPTANCE point (textproc.clean returned non-empty),
        BEFORE any typing/commit — a raising backend, a frozen engine, or a downstream
        early return can never skip it. Every accepted final is appended to
        _session_accepted (the accepted-only, session-scoped accumulator — never seed
        text, never a frozen tail, never a partial; reset in _arm). While
        _seed_handoff_pending (a confirmed seed is resident — set by the fenced seam's
        hook beside _seed_active on an APPLIED prime), the FIRST accepted final REPLACES
        it: exactly one host.set_prompt(rolling_context_prompt(" ".join(_session_accepted)))
        when the rolling prompt is enabled and the child lane is active, else
        set_prompt("") — a known-EMPTY prompt, NEVER a skip (skipping is the whole-session
        seed leak this closes; on a seam-less host the setter is a harmless no-op). A
        rejected final never reaches this method (it returns in on_final before the
        acceptance point), so the seed stays pending ("say it again"). After the handoff,
        _refresh_context_prompt sources from the accumulator (its _seed_handoff_done
        branch) — StreamingOutput.committed is deliberately NOT the source: it can absorb
        an unaccepted frozen tail and does not exist on the native path.

        PRIVACY (Mode A / arch "Confirmed seed before capture"): the seed is
        recognition-only conditioning — it never reaches committed text, spacing, latency,
        logs, status, feedback, SessionRecovery, replies, or the next session. This method
        logs a WORD COUNT only and the seed string never enters any method it calls (the
        argument is the ACCEPTED final). Runs on the on_final reader thread under
        _on_final_lock (NOT _lock): set_prompt is a non-blocking queue put (S2 contract) —
        no waits, no _lock, never raises (whole body defensively wrapped).
        """
        try:
            self._session_accepted.append(accepted)
            if not self._seed_handoff_pending:
                return
            self._seed_handoff_pending = False
            self._seed_handoff_done = True
            if self._cfg.asr.context_prompt and self._context_prompt_active is True:
                text = prompt_engine.rolling_context_prompt(
                    " ".join(self._session_accepted)
                )
            else:
                text = ""  # rolling disabled/degraded → the replacement is a known EMPTY prompt
            setter = getattr(self._host, "set_prompt", None)
            if callable(setter):
                setter(text)
                logger.debug(
                    "context-prompt: seed handed off to rolling context (%d words)",
                    len(text.split()),
                )
            else:
                logger.debug(
                    "context-prompt handoff skipped: host has no set_prompt seam"
                )
        except Exception:
            logger.debug("context-prompt handoff failed (ignored)", exc_info=True)

    def _refresh_context_prompt(self) -> None:
        """Push the rolling context prompt to the recorder-host child (P1.M2.T5.S2 — formal).

        THE daemon-side brain feeding S1's child mechanism: after every commit it sends
        prompt_engine.rolling_context_prompt(source) so the child's small.en decode of the
        NEXT utterance starts primed with the current in-progress sentence (PRD
        §4.2quater). GATES (both must pass — the gates ARE the spec, do not push "for
        safety" when either fails):
          - cfg.asr.context_prompt is true (config-off -> zero pushes, status 'disabled');
          - self._context_prompt_active is True — the loaded child's ready payload
            reported the executor armed. None (no child loaded) or False (probe
            degraded) -> zero pushes, status 'degraded'.
        SOURCE (P1.M1.T1.S2, post-bulk-detach): under streaming the committed checkpoint is
        self._stream.committed (the engine's post-commit mirror); in the Rev 1 rollback
        hatch it is self._rev1_committed (the daemon-side accumulator) — StreamingOutput is
        NOT touched in that mode (T6.S2 pinned it keystroke-identical).
        P1.M1.T4.S4: a native session sources ONLY _session_accepted (the FIRST branch —
        its latched fence is the discriminator), regardless of output mode.
        P1.M1.T2.S4: once this session has handed its seed off (_seed_handoff_done), the
        source is ONLY _session_accepted — the accepted-finals accumulator — in BOTH modes:
        StreamingOutput.committed can absorb an unaccepted frozen tail and does not exist
        on the native path, so the decoder is conditioned on accepted dictation alone.

        Defensive getattr seam (unchanged from the T6.S2 thin version): a host without
        set_prompt (unit-test fakes, the legacy recorder adapter) is a silent DEBUG
        no-op. NEVER raises — the on_final reader thread must survive. The prompt TEXT
        is never logged above DEBUG (it is user dictation).

        Deliberate NO-OPs (do not 'fix'): rejected finals (blocklist/min_chars —
        nothing confirmed changed), cancel() (the fragment is never committed), and
        unload teardown (a respawned child starts with no prompt). Partial shows never
        push (the push sites are commit-time only).
        """
        try:
            if (
                not self._cfg.asr.context_prompt
                or self._context_prompt_active is not True
            ):
                return
            if self._native_fence is not None:
                # P1.M1.T4.S4: native source = THIS session's accepted finals ONLY — its
                # fence is the discriminator and the FIRST branch. An unseeded native session
                # never sets _seed_handoff_done, so without this branch the fallbacks below
                # would read a generic engine checkpoint that native sessions never feed
                # (StreamingOutput.committed does not exist on the native path).
                source = " ".join(self._session_accepted)
            elif (
                self._seed_handoff_done
            ):  # P1.M1.T2.S4: accepted-only accumulator, BOTH modes
                source = " ".join(self._session_accepted)
            elif self._streaming_now():
                source = self._stream.committed
            else:
                source = self._rev1_committed
            text = prompt_engine.rolling_context_prompt(source)
            setter = getattr(self._host, "set_prompt", None)
            if callable(setter):
                setter(text)
                logger.debug(
                    "context-prompt: pushed %d words to child", len(text.split())
                )
            else:
                logger.debug("context-prompt push skipped: host has no set_prompt seam")
        except Exception:
            logger.debug("context-prompt push failed (ignored)", exc_info=True)

    def cancel(self, *, keystroke_deleted_char: bool = True) -> dict:
        """Cancel the pending dictation fragment and KEEP listening (PRD §4.2quater; P1.M2.T7.S1).

        The rewind compensates for what the caller's invocation already deleted. The evdev
        Backspace GESTURE (keystroke_deleted_char=True, the default) has already removed the
        FIRST character of the tentative tail, so it subtracts one: press_backspace(max(len(tail)
        - 1, 0)). The socket `cancel` command / `voicectl cancel` (keystroke_deleted_char=False —
        the evdev-free keybind fallback, PRD acceptance #12) issues no keystroke, so it rewinds
        the WHOLE pending fragment: press_backspace(len(tail)). Either way: never a re-type of
        the fragment, idempotent when no tail is pending (no backspace — plain user edits are
        never compensated). It then aborts the in-flight
        utterance with an audio-DISCARDING cancel (host.cancel(): the child drops buffered/queued
        audio so NO late final from the cancelled utterance can land) and resets the streaming
        tail to a fresh one at the current cursor (committed text unchanged — the fragment is
        GONE, not committed). The cancellation sentinel is emitted MARKED and dropped (see
        _cancel_suppress_final): nothing typed, nothing recorded, mic stays hot. The suppression
        window is BOUNDED (_CANCEL_SUPPRESS_TIMEOUT_S): if the marked sentinel is lost (a cancel
        racing the child's text() boundary — see recorder_host's stale-signal check, which closes
        that at the source), on_final self-heals after the bound instead of dropping every later
        final (the stuck "everything after the Backspace keeps rewinding to the edit point" bug).
        The suppression window is doubly bounded: the 5 s lost-sentinel timeout AND a
        3-consecutive-dropped-finals cap (D3.3) that a re-press re-stamp does NOT reset — see
        on_final's drop path.

        Idempotent (PRD §4.2quater freeze-rule): when NOT armed, or armed with NO pending tail,
        this issues no backspace and still replies ok — further Backspaces are plain user edits,
        never compensated (only typed dictation may be deleted, and only by this path).

        P1.M1.T3.S4 / P1.M1.T4.S5: cancel is not an owner command — while a native owner holds
        the mic it replies busy with NO side effects; the owner's cancel is native_cancel
        (invalidate-then-abort, §4.8.1 B).
        """
        with self._lock:
            if (
                self._native_owner_live_locked()
            ):  # P1.M1.T3.S4: cancel is not an owner command
                return {
                    "ok": False,
                    "listening": self._listening.is_set(),
                    "busy": True,
                    "error": "busy: a native editor session owns the mic",
                }
        with self._lock:
            if not self._listening.is_set():
                # Not armed: nothing pending — idempotent no-op (never touch backend/host).
                return {"ok": True, **self.status_snapshot()}
            tail_len = self._pending_tail_len()
            n = max(
                tail_len - (1 if keystroke_deleted_char else 0), 0
            )  # gesture: the keystroke deleted 1
            if n > 0:  # backends no-op at n<=0 too; the guard is the contract
                self._backend.press_backspace(n)
            if self._text_in_flight.is_set() and self._host is not None:
                # Same gate as _safe_abort: touching the recorder while NO text() is in flight can
                # block forever (RealtimeSTT abort() waits on an event set only inside text()).
                host_cancel = getattr(self._host, "cancel", None)
                if callable(host_cancel):
                    # Drop the racing real final AND the marked sentinel (on_final suppression).
                    self._cancel_suppress_final = True
                    # Bound the window (LOST-SENTINEL SELF-HEAL): refreshed per press so it
                    # measures from the LATEST cancel.
                    self._cancel_suppress_since = time.monotonic()
                    host_cancel()
            self._reset_stream_after_cancel()  # fresh tail at the cursor; committed unchanged
            # P1.M6.T2.S2 (R.6): the cancelled fragment is excluded — clear the pending tail
            # (the racing final is dropped by the suppression window ABOVE the recovery hook).
            self._session_recovery.note_cancel()
        return {"ok": True, "listening": True, **self.status_snapshot()}

    def _begin_drain(self) -> None:
        """Mark a drain in progress + arm the hang watchdog. Idempotent vs a re-press of the hotkey.

        P1.M1.T4.S5: this is ALSO the NATIVE bounded ASR drain — native_stop/native_lost use
        the _begin_drain_locked/_arm_drain_watchdog split so the flag flips under _lock and
        the Timer starts off-lock (self-locking _begin_drain would deadlock a lock-holding
        native path). A watchdog timeout loses the in-flight utterance (never recoverable);
        the session's end reason is unchanged."""
        if not self._begin_drain_locked():
            return  # already draining (e.g. the hotkey was pressed again mid-drain)
        self._arm_drain_watchdog()

    def _begin_drain_locked(self) -> bool:
        """Flip the drain flag (caller holds _lock). True iff THIS call started the drain."""
        if self._drain:
            return False
        self._drain = True
        return True

    def _arm_drain_watchdog(self) -> None:
        """Arm the hang watchdog (caller must NOT hold _lock: Timer construction + start)."""
        self._drain_timer = threading.Timer(_DRAIN_TIMEOUT_S, self._drain_timeout)
        self._drain_timer.daemon = True
        self._drain_timer.start()
        logger.info(
            "voice-typing drain: letting the final model finish the utterance before stop"
        )

    def _complete_drain(self) -> None:
        """Finish a drain: disarm now that text() returned the final (or the watchdog aborted it).

        Called from the run loop after text() returns while _drain is set. Disarms (mic off, listen
        gate cleared, 'Recording Stopped' toast, phase idle) and cancels the watchdog. No abort is
        needed here — text() has already returned, so the run loop won't re-enter it before the
        _listening re-check.

        P1.M1.T4.S5: this ALSO completes a NATIVE bounded ASR drain (armed by
        native_stop/native_lost); the native tail inside _disarm then starts or finishes the
        ACK settlement (or ends the session outright when nothing is unsettled).
        """
        timer = None
        with self._lock:
            if not self._drain:
                return  # not draining (defensive — run loop shouldn't call otherwise)
            self._drain = False
            self._disarm()
            timer = self._drain_timer
            self._drain_timer = None
        if timer is not None:
            timer.cancel()
        logger.info("voice-typing drain complete; stopped")

    def _drain_timeout(self) -> None:
        """Watchdog: the final didn't fire in time — abort the blocked text() so the drain completes.

        Runs on the Timer thread. The abort breaks the blocked text(); the run loop then sees _drain
        still set and calls _complete_drain. Best-effort + never re-raises (a wedged abort must not
        strand the drain). Covers the case where nothing was actually pending (the _final_pending
        heuristic raced) or the final model wedged.

        P1.M2.T6.S3 / PRD §4.2quater rule 4: the abort kills the in-flight final, so a typed tail
        can never be committed — freeze it SESSION-class BEFORE the abort (a late partial then
        mirrors, a final that raced the watchdog is still absorbed by commit()'s frozen path, and
        nothing ever rewinds). Mainly closes the abort→_complete_drain→_disarm race window and
        documents intent. _freeze_stranded_tail is a no-op without a pending tail and runs OUTSIDE
        self._lock (Timer thread; engine lock is the serializer).

        P1.M1.T4.S5: the same watchdog bounds the NATIVE ASR drain; a native timeout loses the
        in-flight utterance — never recoverable — and the session's end reason is unchanged.
        """
        if self._drain and self._host is not None and self._text_in_flight.is_set():
            logger.info(
                "voice-typing drain: no final within %.1fs; aborting to complete stop",
                _DRAIN_TIMEOUT_S,
            )
            self._freeze_stranded_tail("drain timeout: stranded tail")
            self._safe_abort()  # breaks the blocked text(); run loop then completes the drain

    def _maybe_auto_stop(self) -> None:
        """Disarm if listening AND idle beyond cfg.asr.auto_stop_idle_seconds. Thread-safe (_lock).

        Re-checks the idle deadline UNDER the lock so a partial arriving between the watchdog's
        1s tick and here cancels the stop (no false disarm). threshold<=0 disables (no-op). Called
        by _idle_watchdog ~once/second; also safe to call directly (unit tests do).

        P1.M1.T4.S5: a native owner is routed to native_stop('idle') — tagged/routed ONLY when
        this idle check actually holds (a non-idle native session stays LISTENING; the old
        first-statement tag rejected every later final of a still-talking session).
        """
        threshold = self._cfg.asr.auto_stop_idle_seconds
        if threshold <= 0:
            return
        native_idle = False
        disarmed = False
        with self._lock:
            if not self._listening.is_set() or self._last_speech_monotonic is None:
                return
            if time.monotonic() - self._last_speech_monotonic < threshold:
                return
            if self._native_owner_live_locked():
                # P1.M1.T4.S5: idle holds — route through native finishing ('idle').
                native_idle = True
            else:
                logger.info(
                    "voice-typing auto-stop: %.1fs of no recognized speech; disarming "
                    "(set [asr] auto_stop_idle_seconds=0 to disable)",
                    threshold,
                )
                self._disarm()
                disarmed = True
        if native_idle:
            self.native_stop(
                "idle"
            )  # P1.M1.T4.S5: native routes through native finishing
            return
        # abort() moved OUT of _lock (validation NEW-2; see _disarm docstring) + gated on
        # _text_in_flight (validation Issue 1; see _safe_abort). Auto-stop fires only after
        # auto_stop_idle_seconds of NO speech, so the last utterance finalized long ago — nothing to
        # drain, an immediate disarm+abort is correct.
        if disarmed and self._host is not None:
            self._safe_abort()

    def _idle_watchdog(self) -> None:
        """Background thread: periodically call _maybe_auto_stop(). Started by run(); daemon thread.

        Ticks via _shutdown.wait(1.0) so it both sleeps ~1s AND exits promptly on shutdown. The
        check swallows its own exceptions so a transient error never kills the watchdog.
        """
        while not self._shutdown.wait(1.0):
            try:
                self._maybe_auto_stop()
            except Exception:
                logger.exception("idle auto-stop check raised; continuing")

    def _idle_unload_watchdog(self) -> None:
        """Background thread: periodically call _maybe_idle_unload(). Started by run(); daemon thread.

        P1.M3.T1.S1 / PRD §4.2bis Idle unload. Mirrors _idle_watchdog: ticks via _shutdown.wait(1.0)
        (sleeps ~1s AND exits promptly on shutdown) and swallows its own exceptions.
        """
        while not self._shutdown.wait(1.0):
            try:
                self._maybe_idle_unload()
            except Exception:
                logger.exception("idle unload check raised; continuing")

    def _maybe_idle_unload(self) -> None:
        """If the mic has been DISARMED long enough, tear down the recorder to reclaim VRAM.

        P1.M3.T1.S1 / PRD §4.2bis. Lock-free pre-check (atomic bool/float/Event reads are safe in
        CPython) so the common path (not time yet) does NOT acquire _lock every tick. When the
        pre-check passes, delegate to _unload_recorder(), which does the authoritative re-check +
        bounded teardown UNDER _lock (single-flight: a racing arm waits, then loads fresh).

        threshold<=0 disables (short-circuit, never calls _unload_recorder). Composes with idle
        auto-stop: _maybe_auto_stop's _disarm() is what stamps _disarmed_monotonic, so the 30s
        auto-stop starts this 30-min clock for free.
        """
        threshold = self._cfg.asr.auto_unload_idle_seconds
        if threshold <= 0:
            return
        # Lock-free pre-check (avoid hammering _lock every 1s). _unload_recorder re-checks under _lock.
        if (
            not self._models_loaded
            or self._listening.is_set()
            or self._disarmed_monotonic is None
            or time.monotonic() - self._disarmed_monotonic < threshold
        ):
            return
        self._unload_recorder()

    def _unload_recorder(self) -> None:
        """Back-compat alias for _unload_host (P1.M3.T2.S2 re-plan renamed the method).

        Kept under the old name so _maybe_idle_unload's call site is unchanged.
        """
        self._unload_host()

    def _unload_host(self) -> None:
        """Tear down the resident recorder-host child to reclaim VRAM (PRD §4.2bis Idle unload). Single-flight.

        THE line that makes T6(d-gone) pass. Acquires _lock (the SAME lock _load_host uses) and
        re-checks the FULL unload condition UNDER the lock — including self._listening.is_set() — so
        an arm that raced this call (between the watchdog's lock-free pre-check and here) ABORTS the
        unload. self._host.stop() terminates the child PROCESS GROUP UNDER _lock so a concurrent
        arm's _load_host() blocks on this lock, waits for teardown, then spawns fresh (an arm never
        sees a half-torn-down host). host.stop() is bounded (~<=5s join then SIGKILL) + best-effort
        + never touches _lock, so holding _lock across it is safe (no deadlock). threshold<=0 is
        handled by _maybe_idle_unload; this method also guards for safety if called directly.

        After teardown: self._host=None, _models_loaded=False, phase 'unloaded', models_loaded False
        (so voicectl status reports it via P1.M2.T2.S1's surface). The run() loop then sees
        self._host is None -> idle (~0 VRAM); the next arm reloads via _load_host(). Killing the
        child GROUP releases ALL VRAM (including the realtime-model CUDA context) -> daemon tree
        ABSENT on nvidia-smi while the daemon lives (PRD §7.9 + §6 T6(d)).

        P1.M1.T4.S6 (PRD §4.8.1 B): a LIVE native owner (STARTING/LISTENING/DRAINING) DEFERS
        the unload — the under-lock condition returns without tearing down while
        _native_owner_live_locked() holds. The idle-unload watchdog never kills the models
        out from under a starting/draining editor session; the session's lifetime is already
        bounded (the 30 s start cap / the drain + settle budgets), and the NEXT tick after
        it reaches ENDED reclaims the VRAM normally (the clock keeps running).
        """
        threshold = self._cfg.asr.auto_unload_idle_seconds
        with self._lock:
            if (
                not self._models_loaded  # nothing resident (or a load/unload beat us)
                or self._listening.is_set()  # user armed — abort the unload (race guard)
                or self._disarmed_monotonic
                is None  # never disarmed (shouldn't happen here)
                or threshold <= 0  # disabled
                or time.monotonic() - self._disarmed_monotonic < threshold  # not yet
                or self._native_owner_live_locked()  # P1.M1.T4.S6: a live native owner
                # (STARTING/LISTENING/DRAINING) DEFERS the unload — never kill the models
                # out from under a session; its lifetime is already bounded (the start cap /
                # drain + settle budgets), and the NEXT tick after it ends reclaims normally.
            ):
                return
            logger.info(
                "voice-typing idle-unload: %.1fs disarmed; unloading models",
                threshold,
            )
            # _bounded_shutdown terminates the child PROCESS GROUP (releases ALL VRAM) — routed
            # through here so the existing teardown-routing test (test_unload_routes_through_
            # bounded_shutdown_so_arm_wait_is_bounded) still holds. It never touches _lock -> safe
            # to call under _lock. Bounded (~5s join then SIGKILL the group).
            self._bounded_shutdown(timeout=5.0)
            self._host = None
            self._models_loaded = False
            self._context_prompt_active = (
                None  # P1.M2.T5.S2: torn-down child -> capability gone
            )
            self._feedback.set_phase(
                "unloaded"
            )  # P1.M2.T2.S1 surface (CONSUME, don't re-add)
            self._feedback.set_models_loaded(False)  # P1.M2.T2.S1 surface
            # Validation Issue 1: a successful idle-unload is NOT a load failure. Clear any stale
            # _load_error so voicectl status does not surface a scary "load error" after ordinary
            # idle behavior. (A racing _handle_dead_host() — invoked from run()'s liveness check
            # while this method held the lock across _bounded_shutdown killing the child — is also
            # short-circuited by its own host-already-cleared guard, so the two fixes are
            # belt-and-suspenders: this one ensures a clean unload publishes clean error state.)
            self._load_error = None
            # VT-002: the torn-down child's resolved device is now stale. Reseed the cache to the
            # UN-PROBED config (NOT None — that would make the next status call probe CUDA,
            # reintroducing VT-001). status now reports the configured device with models_loaded=
            # False / phase=unloaded until the next arm re-seeds it from the child.
            self._resolved_device_cache = self._unprobed_device_config()

    def _refresh_mic_status(self, *, force: bool = False) -> None:
        """Run the mic probe (real or injected) and store ok/error. NEVER raises.

        TTL-cached (bugfix Issue 3 / P1.M2.T2.S1): the probe (~40ms PyAudio init in production) runs
        at most once every _MIC_PROBE_TTL_S (30s). When the last probe is within the TTL window this
        method returns early and the cached _mic_ok/_mic_error stay valid. force=True bypasses the
        gate (used by __init__ so construction always probes and sets the initial stamp; tests that
        swap mic_prober also use force=True to bypass the cache). _mic_probe_at is the
        time.monotonic() stamp of the last probe; 0.0 == never (sentinel matching
        MicRetryRateLimitFilter._last_seen) — in production monotonic is never 0.0, so the sentinel
        is unambiguous.

        Sanctioned caller of the probe (bugfix Issue 2 / P1.M1.T2.S1): both __init__ and _arm()
        route through here so the try/except + attribute update live in ONE place. A probe failure
        (pyaudio missing, no devices, any exception) degrades to _mic_ok=False + _mic_error=str(exc)
        — the daemon stays runnable (degraded mode is acceptable; PRD §4.4 spirit). Tests inject
        mic_prober to stay hermetic; production leaves it None -> self._probe_mic.

        Thread safety: called only under self._lock (via _arm) or in single-threaded __init__, so
        _mic_probe_at/_mic_ok/_mic_error need NO extra locking.
        """
        if (
            not force
            and self._mic_probe_at != 0.0
            and (time.monotonic() - self._mic_probe_at) < _MIC_PROBE_TTL_S
        ):
            return  # cached: last probe is within the TTL window -> keep _mic_ok/_mic_error
        prober = self._probe_mic if self._mic_prober is None else self._mic_prober
        try:
            ok, error = prober()
        except Exception as exc:  # defensive: a probe must never break startup or arm
            ok, error = False, str(exc)
        self._mic_ok = bool(ok)
        self._mic_error = error
        self._mic_probe_at = time.monotonic()  # stamp AFTER storing the result

    def _probe_mic(self) -> tuple[bool, str | None]:
        """Lazy PyAudio probe: is an input device present, and will the DEFAULT one capture?

        Returns (ok, error|None).

        Mirrors RealtimeSTT's own AudioInputWorker device discovery (core/audio_input_worker.py:
        enumerate devices, keep those with maxInputChannels > 0). pyaudio is imported INSIDE this
        method (NOT at module top) so `import voice_typing.daemon` / `voice_typing.ctl` stay pure
        (bugfix Issue 4 invariant). Opens a SEPARATE, short-lived PyAudio instance only to ENUMERATE
        (no stream opened) — does not disturb the recorder's own capture stream. May RAISE on
        pyaudio-not-installed / no audio subsystem; _refresh_mic_status converts that to (False, str).

        ALSA journal noise suppression (validation Issue LOW): PortAudio's ALSA backend probes every
        ALSA device during PyAudio()/get_device_count(), and the ALSA C lib writes a burst of ~20–30
        'ALSA lib ... Cannot get card index for 0' / 'Unknown PCM ...' lines to stderr (→ journald)
        on EVERY daemon boot, before the 'daemon ready' line. The probe itself succeeds; this is pure
        log noise that clutters the journal and can mask real errors. We temporarily dup2 a throwaway
        fd over stderr for the duration of the enumeration so the C-level noise is silenced while the
        Python-level result (the device list) is unaffected. Suppressed ONLY here (a short, bounded
        enumeration), never globally, so genuine runtime errors elsewhere still reach the journal.
        """
        import os
        import pyaudio  # lazy: preserve ctl import purity (bugfix Issue 4)

        # Silence ALSA C-lib stderr chatter ONLY during device enumeration (see docstring).
        _saved_stderr_fd = os.dup(2)
        _null_fd = None
        try:
            _null_fd = os.open(os.devnull, os.O_WRONLY)
            os.dup2(_null_fd, 2)
            pa = pyaudio.PyAudio()
        except Exception:
            # PyAudio() itself failed (pyaudio missing, no audio subsystem). Restore stderr first so
            # any traceback we let propagate is logged normally, then re-raise for the caller.
            if _null_fd is not None:
                os.dup2(_saved_stderr_fd, 2)
                os.close(_null_fd)
            os.close(_saved_stderr_fd)
            raise
        settled, capture = True, (True, None)
        try:
            inputs = [
                i
                for i in range(pa.get_device_count())
                if (pa.get_device_info_by_index(i).get("maxInputChannels") or 0) > 0
            ]
            # Enumerating is not capturing: a source WirePlumber will not route to still lists
            # here (2026-12-21: the default mic was unplugged, every remaining port read "not
            # available", and each open failed with 'no target node available'). Prove it opens.
            if inputs:
                settled, capture = _probe_default_input_capture(
                    pa, pyaudio, _MIC_CAPTURE_PROBE_TIMEOUT_S
                )
        finally:
            # A worker still blocked inside PortAudio must not have its interface yanked away.
            if settled:
                pa.terminate()
            # Restore stderr ASAP so nothing after the probe is silenced.
            os.dup2(_saved_stderr_fd, 2)
            os.close(_saved_stderr_fd)
        if not inputs:
            return False, "no PyAudio input devices available"
        return capture

    def _safe_abort(self) -> None:
        """Abort the recorder ONLY when a thread is blocked inside text() (validation Issue 1).

        RealtimeSTT's AudioToTextRecorder.abort() blocks on was_interrupted.wait(), an event that
        is set ONLY inside text() (transcription_api.py L37/L102). When the run() loop is NOT inside
        text() — i.e. it is disarmed/idle in time.sleep(0.05) — there is nothing to set that event,
        so an unconditional abort() blocks FOREVER. That deadlocked voicectl stop / toggle(off) /
        quit intermittently (a race between disarm clearing _listening and the subsequent abort()):
        if abort() fired while the loop was still in text() it returned fine; once the loop had
        returned to sleep() it hung indefinitely.

        Fix: gate abort() on the _text_in_flight flag (set by run() around recorder.text()). When no
        thread is in text() abort() is SKIPPED — it would be a no-op anyway (there is nothing to
        wake), so skipping it is correct, not just safe. Correctness does NOT depend on abort(): the
        listening Event gate in on_final + the run() loop + set_microphone(False) already guarantee
        the instant disarm takes effect (no finals typed, no new text() calls); abort() is merely a
        best-effort nudge to unblock a sleeping text() so the loop re-checks _listening/_shutdown
        promptly.

        Never re-raises (a wedged abort() under the rare overlap window must not stall the
        control-socket response). Called by stop()/toggle(off)/_maybe_auto_stop()/request_shutdown()
        AFTER releasing _lock (unchanged from validation NEW-2: abort() stays out of _lock).
        """
        if not self._text_in_flight.is_set():
            return  # no thread blocked in text() -> abort() would hang forever; skip it (no-op anyway)
        try:
            self._host.abort()
        except Exception:
            logger.exception("host.abort() raised (best-effort; ignored)")

    def _vocabulary_store(self):
        """The vocabulary store handle, or None for a `__new__`-built daemon (no _store attr).

        getattr, never attribute access: a __new__ fixture must degrade to a state="none"
        session with NO file access, never AttributeError into an arm (P1.M4.T3.S2).
        """
        return getattr(self, "_store", None)

    def _resolve_vocab(
        self, vocab: object, vocabulary_profile: object
    ) -> tuple[_VocabSession, list, str | None]:
        """Resolve the arm's vocabulary BEFORE the load, OUTSIDE the lock; NEVER raises.

        Precedence (architecture contract 4): explicit `vocab` kwarg > adapter
        `vocabulary_profile` > the store's saved selection. Returns (session, hints, refusal):

          * refusal is not None -> the arm is REFUSED with the fixed-words reason code (an
            unknown/non-string explicit name — CRITICAL #3); the caller routes it through the
            existing abort path: no load, no prime, no state change.
          * "off" -> NO store read at all (CRITICAL #4): state "off", empty hints, no warning
            even on a broken store — the user asked for off.
          * broken/unreadable store (or a DANGLING saved selection) -> state "unavailable" +
            ONE codes-only warning; the arm PROCEEDS (CRITICAL #2: the store's breakage is the
            user's problem, not a reason to refuse dictation). Logs carry the CODE only — never
            the store's content, never hint entries (CRITICAL #6).
          * hints: the resolved EffectiveVocabulary.hints list (rides the primer kwarg only —
            it NEVER rides the session object, which stays counts-only for status/logs).
        """
        explicit = vocab if vocab is not None else vocabulary_profile
        if isinstance(explicit, str) and explicit == "off":
            return _VocabSession(profile="off", state="off"), [], None
        store = self._vocabulary_store()
        if store is None:
            # A __new__ fixture (no _store attribute): state "none", hints empty, NO file read.
            return _VocabSession(), [], None
        try:
            if explicit is not None:
                if not isinstance(explicit, str):
                    # No str() coercion (contract 6 discipline): refuse with fixed words.
                    return _VocabSession(), [], "vocab-unknown"
                eff = store.effective(explicit)
            else:
                eff = store.effective(store.selection())
        except VocabularyError as exc:
            if exc.code == "unknown_profile" and explicit is not None:
                # CRITICAL #3: an UNKNOWN EXPLICIT name refuses the arm (fixed words, no
                # entries). A DANGLING SAVED selection is not explicit — it degrades like a
                # broken store (arm proceeds, one codes-only warning, CRITICAL #2/#8).
                return _VocabSession(), [], "vocab-unknown"
            logger.warning(
                "vocabulary: store unusable (%s); arming with vocabulary off", exc.code
            )
            return _VocabSession(state="unavailable", reason=exc.code), [], None
        except OSError as exc:
            logger.warning(
                "vocabulary: store unreadable (%s); arming with vocabulary off",
                type(exc).__name__,
            )
            return _VocabSession(state="unavailable", reason="io_error"), [], None
        except (
            Exception
        ) as exc:  # defensive: a misbehaving store — TYPE name only (no text)
            logger.warning(
                "vocabulary: store resolution raised (%s); arming with vocabulary off",
                type(exc).__name__,
            )
            return _VocabSession(state="unavailable", reason="unavailable"), [], None
        return (
            _VocabSession(
                profile=eff.profile,
                state="ok",
                hints_total=len(eff.hints),
                rules=list(eff.rules),
            ),
            list(eff.hints),
            None,
        )

    def refuse_unknown_native_profile(self, profile: object) -> str | None:
        """P1.M4.T5.S1 (PRD §4.11): may an editor-start carrying THIS adapter profile reserve?
        Called BEFORE reserve_native: an unknown EXPLICIT name is refused with ONE
        {"ok":false,"error":"invalid_request"} line and NOTHING reserved — the same answer an
        older daemon gives the field, so adapters handle one case. "off"/"default" never touch
        the store; a broken/unreadable store NEVER refuses (the arm proceeds vocabulary-off with
        its one warning). Never raises; never logs the name."""
        if not isinstance(profile, str) or profile in ("off", "default"):
            return None
        store = self._vocabulary_store()
        if store is None:
            return None
        try:
            store.effective(profile)
        except VocabularyError as exc:
            return "invalid_request" if exc.code == "unknown_profile" else None
        except Exception:  # OSError or a misbehaving store: refuse nothing (codes-only rule stands)
            return None
        return None

    def _start_fenced(
        self,
        seed: str | None,
        *,
        streaming: bool | None = None,
        timeout: float = _START_DEADLINE_S,
        reject_busy: bool = False,
        native_tok: int | None = None,
        vocab: str | None = None,
        vocabulary_profile: str | None = None,
    ) -> ArmOutcome:
        """Reserve → load → prime → atomic revalidate → arm (P1.M1.T2.S3; §4.8.1).

        P1.M1.T2.S5 (Mode A docs): with reject_busy=True (context-only starts) the reserve
        block REJECTS with reason 'busy' instead of superseding an in-flight arm — nothing is
        reserved (no _arm_seq bump, no token), so the in-flight arm / live session is untouched.
        The default (False) keeps start()/toggle()/start_with_seed()'s supersede semantics.

        P1.M1.T3.S4: native_tok carries a native owner's token — the arm commits only into ITS OWN
        live STARTING reservation inside the 30 s Start cap (checked here at reserve AND in the
        atomic commit block; an expired one is ended as 'timeout'). Without native_tok, a live
        native owner makes this call return reason 'busy' with NOTHING reserved — no generic or
        context arm supersedes or joins a native session (§4.8.1 B).

        Reservation + the final arm decision run UNDER self._lock; the heavy waits (_load_host's
        spawn, the host's confirmed prime_prompt) run OUTSIDE it so status/stop/quit stay
        responsive and the reader is never blocked. The mic is never opened until the prompt state
        is KNOWN: a seed arm captures only on 'applied' (or a known-clear), a plain arm after a
        seeded session captures only after a CONFIRMED clear (unconfirmable → the host is isolated,
        never reused blind), and a plain arm with no prior seed keeps the legacy best-effort clear
        (hosts without a confirmed channel) or skips it (nothing to clear). A stop/shutdown/drain/
        newer-reservation/dead-host between prime and commit aborts the commit — a late or stale
        prime result can never re-arm (the _arming/_arm_seq token is the daemon-side fence; the
        host token is recorder_host's). Never raises; never logs or returns prompt text.
        """
        t0 = time.monotonic()
        with self._lock:
            if native_tok is not None:
                if not self._native_can_commit_locked(native_tok):
                    return ArmOutcome(
                        False, False, "superseded", None, None, self._arm_seq
                    )
            elif (
                self._native_owner_live_locked()
            ):  # P1.M1.T3.S4: never supersede/join a native owner
                # BUG-005 (P1.M2.T2.S1): carry WHY from THIS under-lock decision so
                # _context_reply can emit the sibling native envelope without a racy
                # owner re-read outside the lock (the owner can end in between).
                return ArmOutcome(
                    False, False, "busy", None, None, self._arm_seq, native_busy=True
                )
            if (
                reject_busy
                and (  # P1.M1.T2.S5: context starts REJECT instead of superseding
                    self._arming
                    is not None  # an arm is in flight (a live reservation token)
                    or self._loading  # a recorder load is in flight
                    or self._listening.is_set()  # already armed (a live session)
                    or self._drain  # graceful drain in progress
                )
            ):
                # ATOMIC with the reservation (checked under _lock BEFORE the bump): no token is
                # taken, no finally interaction — the in-flight arm / live session is unaffected.
                return ArmOutcome(False, False, "busy", None, None, self._arm_seq)
            self._arm_seq += 1
            tok = self._arm_seq
            self._arming = tok  # a newer reservation supersedes an older one
            stop_seq0 = self._stop_seq
        try:
            # --- P1.M4.T3.S2: vocabulary resolution BEFORE the load, OUTSIDE the lock, never
            # raises (CRITICAL #2/#3). An unknown/non-string explicit profile refuses the arm
            # here — no load, no prime; the reservation token is cleared by the finally block.
            vocab_sess, vocab_hints, vocab_refusal = self._resolve_vocab(
                vocab, vocabulary_profile
            )
            if vocab_refusal is not None:
                return self._abort_start(tok, None, vocab_refusal)
            # --- load OUTSIDE the lock (single-flight inside _load_host; it re-acquires the lock) ---
            if not self._load_host():
                return self._abort_start(tok, None, "load-failed")
            host = self._host
            primer = getattr(host, "prime_prompt", None) if host is not None else None
            remaining = max(0.0, timeout - (time.monotonic() - t0))
            want_seed = seed is not None
            need_clear = (not want_seed) and self._seed_active
            # P1.M4.T3.S2 (PRD §4.11): hints ride the confirmed prime — CRITICAL #5: warm
            # UNSEEDED arms need hints too, so the condition gains bool(hints); CRITICAL #5b:
            # the kwargs are built CONDITIONALLY (never hotwords=None — a host that predates
            # the kwarg must never see it).
            want_hints = vocab_sess.hints_total > 0 and bool(vocab_hints)
            result = None
            if callable(primer) and (want_seed or need_clear or want_hints):
                # --- confirmed prime OUTSIDE the lock, bounded by the start deadline ---
                budget = min(_PRIME_BUDGET_S, remaining)
                kw: dict = {"timeout": budget}
                if want_hints:
                    kw["hotwords"] = vocab_hints
                try:
                    result = primer(seed if want_seed else None, **kw)
                except (
                    Exception
                ) as exc:  # defensive: a misbehaving host — TYPE name only (no text)
                    logger.warning(
                        "start: prime_prompt raised (%s) — treating as unconfirmed",
                        type(exc).__name__,
                    )
                    result = None
                # --- vocabulary counts (COUNTS ONLY — never entries/text; CRITICAL #6). Read
                # ONLY when hotwords were actually sent (an older PrimeResult lacks the fields;
                # getattr defaults keep that path working).
                if "hotwords" in kw:
                    if result is None:
                        vocab_sess.state, vocab_sess.reason = (
                            "unavailable",
                            "unconfirmed",
                        )
                    else:
                        hs = getattr(result, "hotwords_state", "unavailable")
                        vocab_sess.applied = int(
                            getattr(result, "hotwords_applied", 0) or 0
                        )
                        vocab_sess.omitted = int(
                            getattr(result, "hotwords_omitted", 0) or 0
                        )
                        vocab_sess.state = (
                            "ok"
                            if hs == "applied"
                            else ("none" if hs == "none" else "unavailable")
                        )
                        vocab_sess.reason = "" if vocab_sess.state == "ok" else str(hs)
                state = getattr(result, "state", "unconfirmed")
                if want_seed and state not in ("applied", "clear"):
                    # UNKNOWN prompt state and the user asked for a SEEDED session: fail closed —
                    # an unknown prompt is not a seeded session (no capture; host stays idle).
                    return self._abort_start(
                        tok, host, "seed-unconfirmed", installed=False
                    )
                if need_clear and state != "clear":
                    # Unknown prompt in a resident child while the user asked for a PLAIN arm:
                    # isolate the host so the next arm cold-loads a prompt-None child (fail closed).
                    self._isolate_host("prompt-unconfirmed")
                    return ArmOutcome(
                        False, False, "prompt-unconfirmed", None, None, tok
                    )
            elif want_hints:
                # No confirmed prime channel (CRITICAL #7): vocabulary unavailable, arm proceeds.
                vocab_sess.state, vocab_sess.reason = "unavailable", "no_primer"
            installed = bool(
                want_seed
                and result is not None
                and getattr(result, "state", None) == "applied"
            )
            # --- ATOMIC revalidate + commit UNDER the lock (last abortable step before capture) ---
            abort_reason = None
            with self._lock:
                stale = self._arm_seq != tok or self._arming != tok
                # The listening gate applies ONLY to the primed path (want_seed/need_clear): those
                # arms carry prompt semantics the fence must protect. The pure-legacy path (no
                # confirmed channel, no seed, no prior seed) keeps the historical re-arm semantics
                # (start() on a listening daemon re-arms — cancel-suppression resets + mic-probe
                # TTL tests rely on it); a host without a prime channel can never hold a confirmed
                # seed (_seed_active stays False), so nothing is unprotected.
                primed = want_seed or need_clear
                if (
                    stale
                    or self._shutdown.is_set()
                    or (primed and self._listening.is_set())
                    or self._drain
                    or self._loading
                    or self._host is not host
                    or not getattr(host, "is_alive", True)
                    or self._stop_seq != stop_seq0
                    or (
                        native_tok is not None
                        and not self._native_can_commit_locked(native_tok)
                    )
                ):
                    abort_reason = "superseded" if stale else "aborted"
                else:
                    # Commit: the prompt state is KNOWN — apply the policy, then capture.
                    if native_tok is not None:
                        # P1.M1.T3.S4 COMMIT HOOK — same lock hold as capture: STARTING→LISTENING is
                        # atomic with the mic opening; the Start-cap watchdog is retired
                        # (Timer.cancel = flag set, allowed here).
                        self._native.commit(native_tok)
                        handle, self._native_timer = self._native_timer, None
                        if handle is not None:
                            self._native_timers.cancel(handle)
                    if want_seed:
                        self._seed_active = installed  # applied → the seed IS the prompt; clear → known-clear
                        self._seed_handoff_pending = installed  # P1.M1.T2.S4: an APPLIED seed awaits the first accepted final
                    elif need_clear:
                        self._seed_active = False  # CONFIRMED clear
                    elif not callable(primer):
                        self._clear_context_prompt()  # legacy best-effort (no confirmed channel)
                    # else: plain arm, channel present, no prior seed → prompt provably None: skip
                    self._load_error = None
                    self._arming = None
                    # P1.M4.T3.S2: the resolved session installs at the commit — ONE mechanism
                    # (CRITICAL #9): the real _arm consumes _vocab_pending. A refused/failed arm
                    # never reaches here, so no stale armed-active profile can survive.
                    self._vocab_pending = vocab_sess
                    # P1.M1.T4.S4: a native token's commit arms the NATIVE route — the fence
                    # latch + offer queue are built inside _arm under this same lock hold.
                    self._arm(streaming=streaming, native=native_tok is not None)
                    return ArmOutcome(
                        True,
                        True,
                        "seed-applied"
                        if want_seed
                        else ("seed-clear" if need_clear else "ok"),
                        True if want_seed else False,
                        getattr(result, "tokens", None) if want_seed else None,
                        tok,
                    )
            return self._abort_start(tok, host, abort_reason, installed=installed)
        finally:
            # EVERY exit path clears our reservation (a stale non-None _arming would confuse the
            # next reservation's revalidation). Another arm's newer token is left alone.
            with self._lock:
                if self._arming == tok:
                    self._arming = None

    def _abort_start(
        self, tok: int, host, reason: str, *, installed: bool = False
    ) -> ArmOutcome:
        """Abort a fenced start; if a seed may be resident in the child (THIS arm installed one, or
        an earlier confirmed one is still active), CONFIRM its cleanup (prime(None) → clear) or
        ISOLATE the host — never leave a seed for the next arm (P1.M1.T2.S3 §4.2). Called OUTSIDE
        _lock (the cleanup prime must not run under it). Never raises; the only log content is an
        exception TYPE name — never prompt text. Reasons: load-failed (host already dropped by
        _load_host; its _load_error stands), seed-unconfirmed (no capture; host stays idle-resident;
        _load_error carries the sanitized reason for _arm_response's ok:false), aborted/superseded
        (commit lost a race; cleanup only when a seed may reside)."""
        if (
            reason in ("aborted", "superseded")
            and host is not None
            and (installed or self._seed_active)
        ):
            primer = getattr(host, "prime_prompt", None)
            cleared = False
            if callable(primer):
                try:
                    cleared = (
                        getattr(primer(None, timeout=_PRIME_BUDGET_S), "state", None)
                        == "clear"
                    )
                except Exception as exc:
                    logger.warning(
                        "start: abort cleanup prime raised (%s)", type(exc).__name__
                    )
            if cleared:
                with self._lock:
                    self._seed_active = False
            else:
                self._isolate_host("seed-cleanup-unconfirmed")
        if reason == "seed-unconfirmed":
            self._load_error = "context seed unconfirmed"
        return ArmOutcome(False, False, reason, None, None, tok)

    def _isolate_host(self, reason: str) -> None:
        """Retire a host whose prompt state is UNKNOWN (fail closed, P1.M1.T2.S3): drop the handle
        + phase 'unloaded' so the next arm cold-loads a fresh prompt-None child, then bounded
        best-effort teardown OUTSIDE _lock (mirrors _bounded_shutdown's body — its own contract is
        unchanged). Never raises; sets _load_error to the sanitized reason so the control socket
        reports ok:false."""
        with self._lock:
            host = self._host
            self._host = None
            self._models_loaded = False
            self._context_prompt_active = None  # no child → no capability
            self._seed_active = False  # the child is going away; no seed can persist it
            self._feedback.set_phase("unloaded")
            self._feedback.set_models_loaded(False)
            self._load_error = reason
        if host is not None:
            try:
                host.stop(timeout=5.0)
            except Exception:
                logger.exception(
                    "start: isolating an unconfirmable host failed (ignored)"
                )

    # --- P1.M1.T3.S4: native owner reservation + startup fence (§4.8.1 B) ---

    def _native_owner_live_locked(self) -> bool:
        """§4.8.1 B 'a native reservation exists': the one owner is in a non-terminal stage.
        Caller holds _lock (CRITICAL #1: this reads state only — no waits, no callbacks)."""
        return self._native is not None and self._native.live

    def _native_blockers_locked(self) -> bool:
        """§4.8.1 B 'any other arm is loading, listening, or draining' — T2.S5's four flags, verbatim."""
        return (
            self._arming is not None
            or self._loading
            or self._listening.is_set()
            or self._drain
        )

    # --- P1.M1.T4.S4: the native acceptance route (§4.8.1 B) ---------------------

    def _native_open_capture_locked(self) -> bool:
        """Latch the arm fence + build this session's offer queue (control thread, _lock held).

        Called from _arm AFTER self._host.set_microphone(True) — the host bumps arm_seq
        BEFORE its cmd put (T4.S3 Critical #4), so the read here is the fence of the capture
        that is opening. Caller holds _lock (reads/writes shared in-memory state only — no
        waits, no I/O, no callbacks). The fence tuple is what the reader thread's lock-free
        sentinel (`self._native_fence is not None`) routes on.

        A host WITHOUT the T4.S3 identity surface (test doubles predating it) latches (0, 0):
        capture still opens (mic/gate/feedback are not identity-dependent), but every final
        from such a host fails the verdict (arm_seq <= 0 / fence mismatch) — fail-closed at
        the eligibility layer, exactly where the contract rejects missing identity."""
        native = self._native
        host = self._host
        if not (
            self._native_owner_live_locked()
            and native.stage is Stage.LISTENING
            and host is not None
        ):
            logger.warning(
                "native: cannot latch arm fence (stage=%s host=%s)",
                getattr(native, "stage", None),
                "present" if host is not None else "missing",
            )
            return False
        self._native_fence = (
            getattr(host, "generation", 0),
            getattr(host, "arm_seq", 0),
        )
        self._native_partial_slot = native.partial
        # CRITICAL #13: the queue's ACK deadlines run on the INJECTED clock (FakeClock in
        # tests) — the same clock the settle watchdog and the session tick read.
        self._native_queue = OfferQueue(
            native.owner.id, self._native_recovery, clock=self._native_clock
        )
        self._native_rejects = {}  # fresh per-session verdict counts (codes only)
        self._native_offer_evt.clear()
        self._publish_native_status_locked()  # P1.M1.T4.S6: "listening"
        logger.info(
            "voice-typing native capture open: gen=%d arm_seq=%d", *self._native_fence
        )
        return True

    def _native_close_capture_locked(self) -> None:
        """Clear the fence + close the offer queue + clear the pump wakeup (control thread,
        _lock held). Idempotent; called from _end_native_locked so EVERY native end cause
        funnels here. close() makes later enqueue CLOSED (no retain) — a late final cannot
        resurrect the ended session (T4.S2 contract). No I/O, no waits, no callbacks."""
        self._native_fence = None
        self._native_partial_slot = None
        q, self._native_queue = self._native_queue, None
        if q is not None:
            q.close()
        self._native_offer_evt.clear()

    def _native_final_verdict(self, ev) -> str:
        """Identity/fence verdict for the relayed event snapshot ("ok" | reject code).

        Reader thread — reads ONLY the snapshot taken inside the callback
        (host.relay_event), never a cached value (T4.S3: DUPLICATE/STALE finals never reach
        on_final; the host drops them before the callback). Codes:
          "missing"                    no snapshot / no utterance ids / arm_seq <= 0
          "kind"                       not a "final" relay (partials are never admitted)
          "class:<final_class.value>"  only FinalClass.ACCEPTED is eligible; SENTINEL /
                                       CANCELLED / UNIDENTIFIED are diagnostic classes
          "fence"                      (host_generation, arm_seq) != this session's latched
                                       fence — a previous arm's or a respawned host's final
          "ok"                         eligible — clean → handoff → refresh → enqueue

        P1.M1.T4.S5 (DRAINING): after the fence passes, acceptance narrows to the utterance
        in flight at stop/loss — the whole-value _native_drain_boundary snapshot taken at
        native_stop/native_lost (host_generation, arm_seq, session_gen, utterance_id must
        all match; at most 1 event may be superseded off the reader thread, hence the SNAPSHOT
        is compared — never a re-read of host.capture_boundary). Verdict "drain": a final of
        any OTHER utterance during the wind-down is dropped."""
        if ev is None:
            return "missing"
        if ev.kind != "final":
            return "kind"
        if ev.final_class is not FinalClass.ACCEPTED:
            return "class:" + ev.final_class.value
        if ev.arm_seq <= 0 or ev.session_gen is None or ev.utterance_id is None:
            return "missing"
        if (ev.host_generation, ev.arm_seq) != self._native_fence:
            return "fence"
        if (
            self._native_drain_boundary is not None
        ):  # P1.M1.T4.S5: DRAINING — lock-free sentinel
            b = self._native_drain_boundary
            if b.utterance_id is None or (
                ev.host_generation,
                ev.arm_seq,
                ev.session_gen,
                ev.utterance_id,
            ) != tuple(b):
                return "drain"  # only the utterance in flight at stop/loss may land
        return "ok"

    def _native_reject_final(self, why: str) -> None:
        """Close the utterance lifecycle for a REJECTED native final (reader thread).

        Rejected ≠ lost-but-hanging: the same two stores as the generic path's exits
        (_final_pending False, _utterance_finalized True) so run()/drain never waits for a
        "typed" final that will not come. Counts the verdict (bounded fixed keys) and logs
        the CODE only — never text, never a seed, never a ProtocolError detail. Deliberately
        does NOT call _handoff_context_prompt: a rejected final never consumes the seed
        (T2.S4 — "say it again" stays pending). No locks (the reader holds _on_final_lock;
        these stores are atomic in CPython)."""
        self._final_pending = False
        self._utterance_finalized = True
        self._native_rejects[why] = self._native_rejects.get(why, 0) + 1
        logger.info("voice-typing native final rejected: %s", why)

    def _native_on_final(self, text: str) -> None:
        """THE NATIVE ACCEPTANCE ROUTE (§4.8.1 B) — replaces ALL generic output.

        Runs on the recorder reader thread with _on_final_lock held (NEVER _lock except the
        short in-memory enqueue below; no socket write, no begin_offer, no wait/join, no
        _safe_abort, no _begin_drain — set_prompt inside _refresh_context_prompt is a
        non-blocking queue put and is legal under _on_final_lock per its own contract).
        Order is load-bearing: verdict → clean → handoff → refresh → enqueue → lifecycle
        stores → wakeup. A rejected/ended final must not reach _handoff_context_prompt.

        CONSUMER CONTRACT (hand to T4.S5 / T4.S6 / T4.S7 verbatim):
          T4.S5 (stop/cancel/drain): extend _native_final_verdict for Stage.DRAINING — accept iff
              (ev.host_generation, ev.arm_seq, ev.session_gen, ev.utterance_id) == host.capture_boundary
              (whole-value snapshot, may be <=1 event superseded). The route already sets
              _final_pending=False / _utterance_finalized=True exactly like the generic path, so the
              existing _begin_drain / _drain_timeout seams work unchanged. Cancel/lost: with d._lock:
              q.revoke("cancelled") (then the existing off-lock _safe_abort).
          T4.S6 (ended): recoverable = q.drain_pending(); call
              self._native_recovery.end_session(sid, reason) at end. The queue is already closed and
              the fence cleared by _native_close_capture_locked.
          T4.S7 (pump): wait on d._native_offer_evt (bounded by the 2 s ping tick); on wake: evt.clear();
              loop `with d._lock: attempt = q.begin_offer(now)` → send_line_capped OUTSIDE the lock →
              `with d._lock: q.finish_offer(ok)`; `with d._lock: q.ack(obj)` on "applied"; `with d._lock:
              q.check_deadline(now)` on the timer. A stale set after close is harmless (q is None). Only
              QUEUED enqueues set the event; REVOKED = recovery-only (T4.S6 surfaces delivery_failed).
        """
        why = self._native_final_verdict(getattr(self._host, "relay_event", None))
        if why != "ok":
            self._native_reject_final(why)
            return
        cleaned = textproc.clean(text, self._cfg.filter)
        if not cleaned:  # rejected: blocklist hallucination / below min_chars
            self._native_reject_final("filtered")
            return
        cleaned = self._apply_vocabulary(
            cleaned
        )  # P1.M4.T4.S2 contract 5 — the offer, native recovery and rolling context share ONE corrected final
        self._handoff_context_prompt(
            cleaned
        )  # T2.S4 acceptance point (seed → rolling, once)
        self._refresh_context_prompt()  # native source branch (below) — accepted finals only
        with (
            self._lock
        ):  # pure in-memory; NO I/O under the lock (CRITICAL: the OfferQueue
            # is not thread-safe by design — EVERY mutation happens under _lock, and the
            # reader thread must never hold it across anything but this enqueue)
            q = self._native_queue
            if not self._native_owner_live_locked() or q is None:
                ended = True
                outcome = None
                pending = 0
            else:
                ended = False
                outcome = q.enqueue(
                    cleaned
                )  # retain-before-offer (T4.S2: overflow/invalid
                # text REVOKES sticky but the final is STILL retained — recovery-only)
                pending = q.pending_count
        if ended:
            self._native_reject_final("ended")
            return
        self._final_pending = (
            False  # the in-flight utterance is finalized; a pending drain can finish
        )
        self._utterance_finalized = (
            True  # validation Issue 2: this text() invocation is done
        )
        if outcome is EnqueueOutcome.QUEUED:
            self._native_offer_evt.set()  # WAKEUP for the T4.S7 pump (REVOKED = recovery-only)
        logger.info(
            "voice-typing native final: %s pending=%d",
            outcome.value,
            pending,
        )  # outcome code + count only — never text (G6)

    def native_id_known(self, session_id: str) -> bool:
        """duplicate_id predicate ('active or retained', §4.8.1 B); T4.S1 may extend it with its
        recovery store."""
        return session_id in self._native_ids

    def reserve_native(
        self, conn, session_id: str, *, on_end=None
    ) -> NativeReserveResult:
        """INTERNAL (T4.S7 wires `editor-start` to it). ATOMIC check-and-reserve under _lock, in this
        order: shutdown → busy; id active/retained → duplicate_id; native owner live → busy; any
        generic arm loading/listening/draining → busy. On acceptance mints the owner token, installs the
        STARTING reservation, registers the id, and (outside the lock) arms the 30 s Start-cap watchdog.
        Spawns nothing — call begin_native_start(token) after emitting `starting`. Never writes."""
        if not is_uuid_v4(session_id):
            return NativeReserveResult(False, None, "invalid_request")
        with self._lock:
            if self._shutdown.is_set():
                return NativeReserveResult(False, None, "busy")
            if session_id in self._native_ids:
                return NativeReserveResult(False, None, "duplicate_id")
            if self._native_owner_live_locked() or self._native_blockers_locked():
                return NativeReserveResult(False, None, "busy")
            self._native_seq += 1
            now = self._native_clock()
            owner = Owner(session_id, self._native_seq, now, now + START_CAP_S)
            self._native = NativeReservation(owner, conn, now=now)
            self._native_ids.append(session_id)
            self._native_end_cb = on_end
            self._native_end_delivered = False
            self._native_worker = None
            self._publish_native_status_locked()  # P1.M1.T4.S6: "starting"
        # outside the lock: arm the watchdog; a fire is re-checked against the clock under the lock
        self._native_timer = self._native_timers.arm(
            owner.deadline, lambda tok=owner.token: self._native_start_expired(tok)
        )
        logger.info(
            "voice-typing native: reserved owner token=%d stage=starting cap=%.0fs",
            owner.token,
            START_CAP_S,
        )
        return NativeReserveResult(True, owner, None)

    def _native_start_expired(self, token: int) -> None:
        """Watchdog (timer thread). Ends the reservation as 'timeout' only if it is still the current
        STARTING owner AND the injected clock says the cap has passed (a late/early fire is ignored)."""
        with self._lock:
            r = self._native
            if (
                r is None
                or r.owner.token != token
                or r.stage is not Stage.STARTING
                or self._native_clock() < r.owner.deadline
            ):
                return
            self._end_native_locked("timeout", "start-cap")
        self._flush_native_end()

    def begin_native_start(
        self,
        token: int,
        *,
        seed: str | None = None,
        streaming: bool | None = None,
        on_committed: "Callable[[ArmOutcome], None] | None" = None,
        vocabulary_profile: str | None = None,
    ) -> bool:
        """INTERNAL (T4.S7): spawn the session's lifecycle thread for a reserved token. False if the
        token is no longer the current STARTING owner inside its cap (tombstoned/replaced/expired — an
        expired one is ended here as 'timeout') or a worker already exists. Idempotent per token.
        on_committed(ArmOutcome) — the T4.S7 owner-connection callback — fires OFF-LOCK on the worker
        thread the moment the arm COMMITS (Stage.LISTENING), before the worker parks on end_evt: the
        owner pump sends `listening` from the committed outcome with zero tick delay (CRITICAL #4:
        before any final can exist — capture opens only after LISTENING). Never the seed text."""
        with self._lock:
            if (
                not self._native_can_commit_locked(token)
                or self._native_worker is not None
            ):
                spawn = False
            else:
                self._native_worker = threading.Thread(
                    target=self._native_start_worker,
                    args=(token,),
                    kwargs={
                        "seed": seed,
                        "streaming": streaming,
                        "on_committed": on_committed,
                        # P1.M4.T5.S1: the adapter's explicit session choice (PRD §4.11).
                        "vocabulary_profile": vocabulary_profile,
                    },
                    name=f"native-start-{token}",
                    daemon=True,
                )
                spawn = True
        self._flush_native_end()
        if not spawn:
            return False
        self._native_worker.start()
        return True

    def _native_can_commit_locked(self, token: int) -> bool:
        """THE STARTUP FENCE (caller holds _lock). True iff `token` is the CURRENT reservation, still
        STARTING, inside its Start cap. An expired reservation is terminated HERE ('timeout',
        'start-cap'; stashed for off-lock delivery) so the cap holds even when the watchdog fires late.
        False for a tombstoned or replaced token."""
        r = self._native
        if r is None or r.owner.token != token or r.stage is not Stage.STARTING:
            return False
        now = self._native_clock()
        if now >= r.owner.deadline:
            self._end_native_locked("timeout", "start-cap", now=now)
            return False
        return True

    def _end_native_locked(
        self, reason: str, cause: str | None, *, now: float | None = None
    ) -> EndRecord | None:
        """THE terminal action (P1.M1.T4.S5): transition the live reservation to ENDED under
        _lock — every native end cause (stop/loss/cancel/drain/settle/shutdown/host death)
        funnels HERE and nowhere else. Stashes NativeEndFacts BEFORE T4.S4's hook drops the
        queue; P1.M1.T4.S6: _native_finish_locked then finalises recovery (end_session),
        builds the NativeEndState and publishes the `native` status block while still under
        the lock (leaf-store calls only — NativeRecovery has its own lock, no callbacks);
        retires BOTH watchdogs (Timer.cancel is a flag set — the ONE thing allowed under the
        lock); wakes a parked worker. Idempotent. Cleanup/warning/callbacks run off-lock in
        _flush_native_end, exactly once per claim."""
        r = self._native
        if r is None or not r.live:
            return None
        rec = r.terminate(
            reason, cause, now=self._native_clock() if now is None else now
        )
        # P1.M1.T4.S5: stash the transcript-free facts BEFORE T4.S4's hook drops the queue,
        # and retire the ACK-settlement watchdog + the DRAINING reader sentinel.
        q = self._native_queue
        self._native_end_facts = NativeEndFacts(
            reason=rec.reason,
            revoked=q.revocation_reason if q is not None else None,
            recoverable=q.drain_pending() if q is not None else False,
        )
        # P1.M1.T4.S6: finalise recovery (end_session), build the NativeEndState and publish
        # the `native` status block — BEFORE the queue is closed. Leaf-store calls only in
        # this hold: NativeRecovery has its own lock, touches no callbacks, never blocks.
        self._native_finish_locked(rec, self._native_end_facts)
        settle_handle, self._native_settle_timer = self._native_settle_timer, None
        if settle_handle is not None:
            self._native_timers.cancel(settle_handle)
        self._native_settle_deadline = None
        self._native_drain_boundary = None
        # P1.M1.T4.S4: the capture is over on EVERY end cause — clear the fence + close the
        # offer queue in this same lock hold (a late final can no longer be routed native;
        # a later enqueue would return CLOSED without retaining — no session resurrection).
        # validation Issue 1: the drop latch MUST be set BEFORE the fence clears — it is
        # what makes on_final/_on_partial drop a straggler that lands in the fence-cleared→
        # _disarm window (native_cancel orders the end BEFORE the disarm) instead of
        # committing it through the generic output path. Cleared by the next _arm.
        self._native_ended_gate = True
        self._native_close_capture_locked()
        handle, self._native_timer = self._native_timer, None
        if handle is not None:
            self._native_timers.cancel(handle)
        r.end_evt.set()
        logger.info(
            "voice-typing native: ended owner token=%d from=%s reason=%s cause=%s",
            r.owner.token,
            rec.stage.value,
            rec.reason,
            rec.cause,
        )
        return rec

    def _native_finish_locked(
        self, rec: EndRecord, facts: NativeEndFacts
    ) -> NativeEndState:
        """P1.M1.T4.S6 — finalise the recovery store + publish the end state (caller holds
        _lock; called ONCE from the terminal action). Leaf-store calls only in this hold:
        NativeRecovery.end_session/recover keep their own lock, touch no callbacks and never
        block on the daemon. `recover(sid)` AFTER end_session is the recoverable TRUTH (a
        fully-ACKed / empty ending is DISCARDED → None); facts.recoverable (drain_pending()
        at end) stays a cross-check only. A `cancelled` session is never advertised as
        recoverable unless an edit may already have landed. Builds the transcript-free
        NativeEndState, remembers it for native_last_end()/status, publishes the `native`
        status block."""
        sid = rec.owner.id
        self._native_recovery.end_session(
            sid, rec.reason
        )  # T4.S1: retains ONLY unconfirmed
        snapshot = self._native_recovery.recover(sid)  # None ⇒ nothing to recover
        recoverable, hint = native_end_hint(rec.reason, snapshot)
        state = NativeEndState(
            session_id=sid,
            reason=rec.reason,
            cause=rec.cause,
            recoverable=recoverable,
            possibly_applied=bool(snapshot.possibly_applied)
            if snapshot is not None
            else False,
            hint=hint,
        )
        self._native_last_end = state
        self._publish_native_status_locked()
        return state

    def _publish_native_status_locked(self) -> None:
        """Publish the `native` status block (caller holds _lock; attribute store ONLY — no
        I/O, no waits, no callbacks). One immutable NativeStatus per phase transition: live
        stages read the reservation; a ended/absent one reports the last end (or inactive
        before the first session). status_snapshot() reads this as ONE lock-free reference
        (CRITICAL: never read self._native there — a tombstoned ENDED reservation stays)."""
        r = self._native
        if r is None or not r.live:
            e = self._native_last_end
            self._native_status = (
                NativeStatus("ended", e.session_id, e.reason, e.recoverable, e.hint)
                if e is not None
                else NativeStatus.inactive()
            )
        else:
            self._native_status = NativeStatus(
                r.stage.value.lower(), r.owner.id, None, False, None
            )

    def _claim_native_end_locked(self) -> EndRecord | None:
        """Exactly-once delivery claim: the first caller gets the record, everyone after gets None."""
        r = self._native
        if r is None or r.end is None or self._native_end_delivered:
            return None
        self._native_end_delivered = True
        return r.end

    def _flush_native_end(self) -> None:
        """P1.M1.T4.S6 — the ONE per-end cleanup + delivery (off-lock; swallows raising
        listeners; a no-op when nothing is pending). Exactly-once comes ONLY from the
        _claim_native_end_locked claim (T3.S4) — the FIRST statement here; a late/second
        call returns at the claim, so cleanup and callbacks never double-run. The cleanup
        NEVER depends on a callback being registered and NEVER runs under _lock. Order:
          1. seed clear       (best-effort _clear_context_prompt; a no-op when the prompt is
                              off, the capability is gone or there is no host; never writes
                              the _seed_* flags — T2.S4 rule)
          2. diagnostic log   (PRD §4.8.1 C: reason/hint codes + the opaque id — WARNING for
                              an abnormal reason, INFO for stopped/idle; never text)
          3. desktop warning  (only when the transport is gone; injectable sink, bounded,
                              never raises into the end path)
          4. on_end(EndRecord) then set_native_teardown's cb(NativeEndState) — each isolated
                              (type name only in logs). Do NOT wait on end_evt here.
        Safe from any thread; runs on the terminator's thread after the lock is released."""
        with self._lock:
            rec = self._claim_native_end_locked()
        if rec is None:
            return
        state = self._native_last_end
        if state is None or state.session_id != rec.owner.id:
            state = None  # defensive: never hand out another session's end state
        # 1) seed clear — best-effort, off-lock, no-op when inactive / no host (T2 rule:
        #    never write _seed_active / _seed_handoff_pending from here).
        self._clear_context_prompt()
        # 2) the PRD §4.8.1 C diagnostic — codes/ids only, never text.
        line = (
            "voice-typing native: ended id=%s reason=%s cause=%s recoverable=%s hint=%s"
        )
        args = (
            rec.owner.id,
            rec.reason,
            rec.cause,
            state.recoverable if state is not None else False,
            state.hint if state is not None else NATIVE_HINT_NONE,
        )
        (logger.warning if rec.reason in _NATIVE_ABNORMAL else logger.info)(line, *args)
        # 3) desktop warning (editor UI may be gone) — injectable, bounded, never raises.
        if state is not None and state.desktop_warning:
            try:
                self._native_warning_sink(state.desktop_warning)
            except Exception as exc:  # defensive: a misbehaving sink — TYPE name only
                logger.warning("native warning sink raised (%s)", type(exc).__name__)
        # 4) callbacks — each isolated by type name; teardown fires AFTER on_end so
        #    recover(id) is final by the time the pump sends the `ended` frame.
        cb = self._native_end_cb
        if cb is not None:
            try:
                cb(rec)
            except (
                Exception
            ) as exc:  # defensive: a misbehaving listener — TYPE name only
                logger.warning("native end callback raised (%s)", type(exc).__name__)
        tcb = self._native_teardown_cb
        if tcb is not None and state is not None:
            try:
                tcb(state)
            except (
                Exception
            ) as exc:  # defensive: a misbehaving listener — TYPE name only
                logger.warning(
                    "native teardown callback raised (%s)", type(exc).__name__
                )

    def set_native_teardown(self, cb: Callable[[NativeEndState], None] | None) -> None:
        """Register the ONE daemon-level per-end teardown hook (P1.M1.T4.S7 wires the owner
        pump with it). cb(NativeEndState) fires exactly once per ended session, off-lock,
        AFTER on_end(EndRecord) and AFTER NativeRecovery.end_session — i.e. recover(id) is
        final by the time cb runs. See NativeEndState's docstring for the full CONSUMER
        CONTRACT (send state.frame() verbatim; never build the frame; the daemon core never
        writes to the socket). Re-registering replaces the hook; None unregisters."""
        self._native_teardown_cb = cb

    def native_last_end(self) -> NativeEndState | None:
        """The last ended native session's NativeEndState (None before the first end).
        Lock-free diagnostic read: ONE attribute reference (atomic in CPython); the CLI
        surface is status_snapshot()["native"] instead."""
        return self._native_last_end

    def _desktop_warning(self, msg: str) -> None:
        """§4.8.1 C desktop warning sink: notify-send if available, the configured notifier
        as the optional fallback — never a dependency, never blocking, never raising.
        notify-send is probed via which() and run with a hard 1 s timeout, check=False and
        DEVNULL stdio (same bounded-subprocess precedent as ducking's wpctl/playerctl); a
        TimeoutExpired/OSError falls through to self._feedback.notify (fire-and-forget).
        Gated on feedback.hypr_notify so the popup prefers the user's notifier settings.
        Injectable via _native_warning_sink (tests record instead)."""
        try:
            if not self._cfg.feedback.hypr_notify:
                return
            exe = shutil.which("notify-send")
            if exe is not None:
                try:
                    subprocess.run(
                        [
                            exe,
                            "-a",
                            "voice-typing",
                            "-t",
                            str(int(self._cfg.feedback.notify_ms)),
                            msg,
                        ],
                        timeout=1.0,
                        check=False,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    return
                except (subprocess.TimeoutExpired, OSError):
                    pass  # missing/failed binary -> the configured notifier fallback
            self._feedback.notify(msg)
        except Exception as exc:  # best-effort popup: never raise into the end path
            logger.debug("native desktop warning raised (%s)", type(exc).__name__)

    def _native_expire_at_exit(self) -> None:
        """P1.M1.T4.S6 (§4.8.1 C: 'No durable recovery promised after daemon restart'): drop
        the whole native recovery store — active + ended — leaving it reusable. Daemon exit
        only (request_shutdown / shutdown); never on stop/cancel/loss, where an ended session
        stays recoverable until exit."""
        self._native_recovery.clear()

    def terminate_native(
        self, reason: str, *, cause: str | None = None, token: int | None = None
    ) -> EndRecord | None:
        """INTERNAL hook (T4.S5/S6/S7): end the live reservation with an §4.8.1 B reason; `token`
        restricts the call to that owner (None = any). Must be called WITHOUT _lock held. Delivers
        on_end — plus the S6 cleanup (seed clear, diagnostic log, desktop warning) and the T4.S7
        teardown callback — on the calling thread after releasing the lock. Ends WITHOUT drain
        (no settle window is armed; the caller owns expiry of the recovery store —
        request_shutdown/shutdown call _native_expire_at_exit; _handle_dead_host does not).
        Idempotent (None if already ended).

        VT-001 (validation): the generic terminate funnel MUST release the microphone like
        every other end path. An ended reservation clears the native fence, so a still-set
        _listening would route the NEXT utterance through the GENERIC backend — dictation
        typed system-wide with no editor scoping — and _native_blockers_locked() (the
        _listening check in reserve_native) would refuse every later editor-start with
        'busy'. Mirrors native_cancel: _disarm() in the SAME lock hold (after the end, so
        its _native_mic_closed_locked tail is a no-op), then — off-lock, gated on
        _text_in_flight exactly like _safe_abort/native_cancel (cancel BLOCKS forever unless
        a thread is inside text()) — host.cancel() discards any in-flight utterance's audio
        and unblocks text(). No drain is promised: that utterance is neither typed nor
        retained (unsettled offers stay recoverable in the queue's revocation state)."""
        with self._lock:
            r = self._native
            if r is None or (token is not None and r.owner.token != token):
                return None
            rec = self._end_native_locked(reason, cause)
            if self._listening.is_set():
                self._disarm()  # VT-001: mic off in the SAME hold (its native tail is now a no-op)
        self._flush_native_end()
        host = (
            self._host
        )  # off-lock: discard any in-flight utterance's audio + unblock text()
        if host is not None and self._text_in_flight.is_set():
            try:
                host.cancel()
            except Exception:
                logger.exception("host.cancel() raised (best-effort; ignored)")
        return rec

    def begin_native_drain(self, reason: str) -> bool:
        """INTERNAL hook (T4.S5; also _request_stop/_maybe_auto_stop): LISTENING -> DRAINING and record
        the reason the end will carry. No-op (False) without a LISTENING native owner."""
        with self._lock:
            r = self._native
            return r is not None and r.begin_drain(reason)

    def _native_drain_or_stop(self, reason: str) -> None:
        """Tag a LISTENING native owner so _disarm ends it with `reason` (no-op otherwise)."""
        self.begin_native_drain(reason)

    def _stop_native_start(self) -> bool:
        """§4.8.1 B (emergency graceful stop): a STARTING native owner ends here ('stopped',
        'stop-during-start'), delivered off-lock; the worker's late commit finds a tombstoned token.
        False when there is nothing to stop (capture never opens from a stopped start)."""
        with self._lock:
            if not (
                self._native_owner_live_locked()
                and self._native.stage is Stage.STARTING
            ):
                return False
            self._end_native_locked("stopped", "stop-during-start")
        self._flush_native_end()
        return True

    # === P1.M1.T4.S5 — the native wind-down policy (§4.8.1 B) ======================
    # Pattern: ONE lock hold that only decides + stores, then off-lock side effects
    # (Timer start → on_end delivery → host abort/cancel). No waiting under _lock, no
    # abort/cancel under _lock, no settlement thread; the terminal action is idempotent
    # when stop / loss / exit / EOF race (first reason wins).

    def native_stop(
        self, reason: str = "stopped", *, token: int | None = None
    ) -> EndRecord | None:
        """THE graceful funnel (§4.8.1 B): owner `stop` / `voicectl stop` / idle auto-stop.

        Behaviour:
          STARTING  → end at once ('stop-during-start'): stop during startup aborts the
                      reservation without opening capture.
          LISTENING → DRAINING(reason): wake the pump, snapshot host.capture_boundary as
                      the lock-free reader sentinel, then EITHER the bounded ASR drain
                      (_DRAIN_TIMEOUT_S; run() completes it in _complete_drain) for the
                      ONE utterance in flight at stop, OR mic-off now (abort off-lock via
                      _safe_abort) when nothing is in flight. After the ASR drain the
                      queued offers settle for at most NATIVE_SETTLE_TIMEOUT_S
                      (_native_mic_closed_locked arms the watchdog; the pump kicks
                      native_settle_kick after every ack/check_deadline).
          DRAINING  → None (already winding down — first reason wins).

        Drains REGARDLESS of cfg.asr.graceful_stop — the generic heuristic never dictates
        native semantics. Never waits; never aborts under _lock.

        CONSUMER CONTRACT (T4.S7 owner-connection pump, all with owner token):
          owner "stop"   → d.native_stop("stopped", token=tok)
          owner "cancel" → d.native_cancel(token=tok)
          owner "lost" / local invalidation → d.native_lost("target_lost", <LossCause>, token=tok)
          transport EOF / write failure        → d.native_lost("disconnected", <LossCause>, token=tok)
          lease expiry (6 s without valid ping) → d.native_lost("timeout", "lease-expired", token=tok)
          after EVERY d._lock-guarded q.ack(...) / q.check_deadline(...) → d.native_settle_kick()
          (off-lock); without the kick `ended` still arrives, but only at the 5 s deadline.
        """
        if reason not in _STOP_REASONS:
            raise ValueError("unknown stop reason")
        timer_due = abort = flush = False
        rec = None
        with self._lock:
            r = self._native
            if (
                r is None
                or not r.live
                or (token is not None and r.owner.token != token)
            ):
                return None
            if r.stage is Stage.STARTING:
                rec = self._end_native_locked(reason, "stop-during-start")
                flush = True
            elif r.stage is Stage.LISTENING:
                r.begin_drain(reason)
                self._publish_native_status_locked()  # P1.M1.T4.S6: "draining"
                self._native_offer_evt.set()  # wake the pump: `finishing` before any offer
                host = self._host
                b = (
                    getattr(host, "capture_boundary", None)
                    if host is not None
                    else None
                )
                self._native_drain_boundary = (
                    b  # reader sentinel + THE utterance that may land
                )
                if (
                    self._text_in_flight.is_set()
                    and b is not None
                    and b.utterance_id is not None
                ):
                    timer_due = (
                        self._begin_drain_locked()
                    )  # bounded ASR drain; Timer off-lock
                else:
                    self._disarm()  # nothing in flight: mic off NOW; its tail ends/settles
                    abort = True
                    rec = r.end  # the terminal action ran in the _disarm tail
                    flush = (
                        True  # deliver off-lock HERE (the parked worker's claim no-ops)
                    )
            else:
                return None  # DRAINING: already winding down — first reason wins
        if timer_due:
            self._arm_drain_watchdog()
        if flush:
            self._flush_native_end()
        if abort:
            self._safe_abort()
        return rec

    def _native_mic_closed_locked(self) -> None:
        """The _disarm tail for a live native owner (caller holds _lock; called ONLY from
        _disarm — never waits, never aborts, never releases the lock). Cases:
          queue revoked (loss/cancel/pump) → nothing can settle: end with the revocation reason.
          no queue / nothing unsettled     → fully settled (or nothing ever queued): end now.
          DRAINING with unsettled offers   → arm the ≤ NATIVE_SETTLE_TIMEOUT_S settlement
                                             window (Timer.arm — the ONLY non-attribute call
                                             allowed inside this lock hold) and return; the
                                             pump's kicks / the watchdog fire end the session.
        on_end is delivered off-lock (kicker/watchdog, or the stop/lost funnel that triggered
        this disarm — the parked worker's claim then no-ops; exactly-once holds)."""
        r = self._native
        if r is None or not r.live:
            return
        q = self._native_queue
        if q is not None and q.revoked:
            self._end_native_locked(q.revocation_reason, None)
            return
        if q is None or not q.drain_pending():
            self._end_native_locked(r.end_reason, None)
            return
        now = self._native_clock()
        self._native_settle_deadline = now + NATIVE_SETTLE_TIMEOUT_S
        tok = r.owner.token
        self._native_settle_timer = self._native_timers.arm(
            self._native_settle_deadline,
            lambda tok=tok: self.native_settle_kick(token=tok),
        )
        logger.info(
            "voice-typing native: settling offers token=%d budget=%.0fs pending=%d",
            tok,
            NATIVE_SETTLE_TIMEOUT_S,
            q.pending_count,
        )

    def _native_settle_step_locked(self, now: float) -> EndRecord | None:
        """One settlement decision (caller holds _lock). Ends the session iff delivery is
        revoked (its reason wins), the queue is fully settled (the drain reason), or the
        budget is spent with work unsettled ('timeout' / 'settle-timeout' — the queue is
        revoked and the text stays recoverable). None = still settling."""
        r = self._native
        if (
            r is None
            or r.stage is not Stage.DRAINING
            or self._native_settle_deadline is None
        ):
            return None
        q = self._native_queue
        if q is not None and q.revoked:
            reason, cause = q.revocation_reason, None
        elif q is None or not q.drain_pending():
            reason, cause = r.end_reason, None
        elif now >= self._native_settle_deadline:
            q.revoke("timeout")
            reason, cause = "timeout", "settle-timeout"  # budget spent, work unsettled
        else:
            return None
        return self._end_native_locked(reason, cause, now=now)

    def native_settle_kick(self, *, token: int | None = None) -> EndRecord | None:
        """One settlement step: decide under _lock, deliver off-lock. Called by the T4.S7
        pump after EVERY _lock-guarded q.ack(...)/q.check_deadline(...) and by the settle
        watchdog fire; `token` fences a late watchdog fire of a PREVIOUS owner (no-op).

        CONSUMER CONTRACT (T4.S7 pump, verbatim): without the kick `ended` still arrives,
        but only at the 5 s deadline; a stale set after close is harmless (q is None);
        while DRAINING the queue stays open and unrevoked for stop/idle — keep offering
        pending finals."""
        with self._lock:
            r = self._native
            if token is not None and (r is None or r.owner.token != token):
                return None  # late fire of a previous owner's watchdog: fenced
            rec = self._native_settle_step_locked(self._native_clock())
        self._flush_native_end()
        return rec

    def native_cancel(self, *, token: int | None = None) -> EndRecord | None:
        """§4.8.1 B: invalidate FIRST, then abort; NEVER drains. Order is load-bearing —
        revoke queue + drop unattempted finals → _end_native_locked (tombstone, close queue,
        clear fence) → mic off in the SAME hold → [off-lock] host.cancel() (gated on
        _text_in_flight, exactly like _safe_abort: cancel BLOCKS forever unless a thread is
        inside text()) to discard the utterance's audio and unblock text(). A late final is
        neither retained nor typed: the fence is cleared by the end, and the native-ended
        drop latch (set by _end_native_locked BEFORE the fence clears — validation Issue 1)
        drops any straggler that lands in the fence-cleared→_disarm window instead of
        letting it commit through the generic output path."""
        rec = None
        with self._lock:
            r = self._native
            if (
                r is None
                or not r.live
                or (token is not None and r.owner.token != token)
            ):
                return None
            q = self._native_queue
            if q is not None:
                q.revoke("cancelled")
                q.clear_pending()
            rec = self._end_native_locked("cancelled", "cancel")
            if self._listening.is_set():
                self._disarm()  # mic off in the SAME hold (its native tail is now a no-op)
        self._flush_native_end()
        host = self._host  # off-lock: discard the utterance's audio + unblock text()
        if host is not None and self._text_in_flight.is_set():
            try:
                host.cancel()
            except Exception:
                logger.exception("host.cancel() raised (best-effort; ignored)")
        return rec

    def native_lost(
        self, reason: str, cause: str | None = None, *, token: int | None = None
    ) -> EndRecord | None:
        """§4.8.1 B: loss/disconnect — revoke delivery FIRST, then drain for recovery only.

        Loss lifecycle (BUG-002 / P1.M1.T2.S2 — the bounded recovery-only loss vs the
        immediate queue/protocol faults the owner pump still fast-terminates on):
          STARTING                → end at once (no capture ever opened).
          LISTENING               → revoke + DRAINING(reason): at most the in-flight utterance
                                    drains INTO RECOVERY ONLY (the queue is already revoked,
                                    so its enqueue returns REVOKED and the pump is never woken
                                    — no ACK can arrive, NO final offer after an intentional
                                    loss, no settle timer); then one end via the _disarm tail.
          DRAINING + _drain set   → REUSE the active graceful ASR drain's bound (BUG-002's
                                    second bug): delivery is already revoked above; refresh
                                    the lock-free boundary snapshot to the utterance in
                                    flight so the verdict still matches; NO second watchdog,
                                    NO end here — _complete_drain → _disarm →
                                    _native_mic_closed_locked ends ONCE with the (sticky-first)
                                    revocation reason after the final lands.
          DRAINING, no _drain     → end at once (ACK-only settlement: nothing to drain).

        DUPLICATE loss/EOF/lease callbacks are INERT by construction: q.revoke is sticky
        (a second revoke is a no-op that cannot change the first reason) and the boundary
        refresh is a whole-value snapshot of the SAME utterance (idempotent). A loss during
        STARTING aborts without capture. The pump (bugfix 002) no longer ends the session on
        an external revocation — that is what makes the recovery-only drain reachable."""
        if reason not in _LOSS_REASONS:
            raise ValueError("unknown loss reason")
        timer_due = abort = flush = False
        rec = None
        with self._lock:
            r = self._native
            if (
                r is None
                or not r.live
                or (token is not None and r.owner.token != token)
            ):
                return None
            q = self._native_queue
            if q is not None:
                q.revoke(
                    reason
                )  # revoke delivery FIRST (sticky: a duplicate is a no-op)
                q.clear_pending()
            if r.stage is Stage.STARTING:
                rec = self._end_native_locked(reason, cause)
                flush = True
            elif r.stage is Stage.DRAINING and self._drain:
                # BUG-002 (P1.M1.T2.S2): loss during an ACTIVE graceful ASR drain — REUSE its
                # bound. Delivery is already revoked above (sticky). Refresh the lock-free
                # boundary snapshot to the utterance in flight so _native_final_verdict still
                # matches it; NO second watchdog, NO begin_drain, NO end here — the existing
                # drain completes and _native_mic_closed_locked ends once with the queue's
                # (sticky-first) revocation reason. Duplicate lost/EOF lands here inertly.
                host = self._host
                b = (
                    getattr(host, "capture_boundary", None)
                    if host is not None
                    else None
                )
                if b is not None and b.utterance_id is not None:
                    self._native_drain_boundary = b
            elif r.stage is Stage.DRAINING:
                rec = self._end_native_locked(
                    reason, cause
                )  # ACK-only settlement: nothing to drain
                flush = True
            else:
                r.begin_drain(
                    reason
                )  # LISTENING: recovery-only drain of the in-flight utterance
                self._publish_native_status_locked()  # P1.M1.T4.S6: "draining"
                host = self._host
                b = (
                    getattr(host, "capture_boundary", None)
                    if host is not None
                    else None
                )
                self._native_drain_boundary = b
                if (
                    self._text_in_flight.is_set()
                    and b is not None
                    and b.utterance_id is not None
                ):
                    timer_due = self._begin_drain_locked()
                else:
                    self._disarm()
                    abort = True
                    rec = r.end  # the terminal action ran in the _disarm tail
                    flush = (
                        True  # deliver off-lock HERE (the parked worker's claim no-ops)
                    )
        if timer_due:
            self._arm_drain_watchdog()
        if flush:
            self._flush_native_end()
        if abort:
            self._safe_abort()
        return rec

    def _native_start_worker(
        self,
        token: int,
        *,
        seed: str | None,
        streaming: bool | None,
        on_committed: "Callable[[ArmOutcome], None] | None" = None,
        vocabulary_profile: str | None = None,
    ) -> None:
        """The native session's lifecycle thread. (1) runs the fenced start carrying its owner token
        (heavy waits inside _start_fenced run OUTSIDE _lock; stop/status stay responsive); (2) on
        failure ends the reservation with the mapped reason; (3) on success parks on its reservation's
        end_evt and delivers the EndRecord an under-lock terminator (_disarm) stashed. P1.M1.T4.S7:
        on a COMMIT, on_committed(outcome) fires off-lock before the park — the owner pump's
        `listening` (T4.S7), with no tick delay. Never holds the lock across a wait; never logs text."""
        with self._lock:
            r = self._native
            if r is None or r.owner.token != token:
                return
        out = self._start_fenced(
            seed,
            streaming=streaming,
            timeout=max(0.0, remaining(r.owner.deadline, self._native_clock())),
            reject_busy=True,
            native_tok=token,
            vocabulary_profile=vocabulary_profile,
        )  # P1.M4.T5.S1: the adapter profile rides the editor-start frame (PRD §4.11)
        with self._lock:
            mine = self._native is r and r.live
            if not out.ok and mine:
                reason = _NATIVE_START_FAILURE.get(out.reason)
                if (
                    reason is not None
                ):  # superseded/aborted/busy/start-timeout → someone ended us already
                    self._end_native_locked(reason, None)
            committed = out.ok and self._native is r and r.stage is Stage.LISTENING
        self._flush_native_end()
        if not committed:
            return
        if (
            on_committed is not None
        ):  # T4.S7: `listening` NOW, off-lock, before the park
            try:
                on_committed(out)
            except (
                Exception
            ) as exc:  # defensive: a misbehaving listener — TYPE name only
                logger.warning("native on_committed raised (%s)", type(exc).__name__)
        r.end_evt.wait()  # woken by _end_native_locked (per-reservation Event)
        self._flush_native_end()

    def start_with_seed(
        self,
        seed: str | None,
        *,
        streaming: bool | None = None,
        timeout: float = _START_DEADLINE_S,
    ) -> ArmOutcome:
        """Fenced start with a §4.8.1 initial-prompt seed (P1.M1.T2.S3). Returns a sanitized
        ArmOutcome; the mic opens only on a CONFIRMED applied seed (or a known-clear when seed is
        None). Callers (S5 focus-based starts, T3.S4 native owner) surface context_seeded/reason
        in their replies — never the seed text itself."""
        return self._start_fenced(seed, streaming=streaming, timeout=timeout)

    def start_context(
        self,
        context: str | None,
        *,
        streaming: bool | None = None,
        timeout: float = _START_DEADLINE_S,
        vocab: str | None = None,
    ) -> dict:
        """§4.8.1 A context-only start for NON-integrated callers (P1.M1.T2.S5; Mode A docs).

        Arms the EXISTING focus-based delivery (keyboard injection into the focused window) with
        `context` as the first-utterance decode seed — this is NOT a pinned native editor session
        (§4.8.1 B). Rejected (error 'busy', nothing reserved or armed) while arming, listening or
        draining. Empty / whitespace-only, config-disabled, or unavailable prompting starts
        UNSEEDED through the plain fenced arm (which guarantees a known-clear prompt or no prompt
        executor) and says so via context_seeded:false + context_reason. A non-empty enabled seed
        captures only on the child's bounded acknowledgement (S2/S3); unknown ⇒ fail, not armed.
        Returns a sanitized dict (fixed codes, counts, status) — the seed never appears in it, in
        logs, or in status. Never raises.
        """
        try:
            seed = _normalize_context(context)
            unseeded_reason: str | None = None
            if not seed:
                seed, unseeded_reason = None, "empty"
            elif not self._cfg.asr.context_prompt:
                seed, unseeded_reason = None, "disabled"
            out = self._start_fenced(
                seed,
                streaming=streaming,
                timeout=timeout,
                reject_busy=True,
                vocab=vocab,
            )
            return self._context_reply(out, unseeded_reason=unseeded_reason)
        except Exception:
            logger.exception(
                "start-context failed (not armed)"
            )  # no request data in the message
            return {
                "ok": False,
                "listening": False,
                "context_seeded": False,
                "error": "start-context failed: internal error",
            }

    def _context_reply(self, out: ArmOutcome, *, unseeded_reason: str | None) -> dict:
        """Sanitized reply for start-context. Fixed error text per ArmOutcome.reason; no request data."""
        if not out.ok:
            if out.reason == "busy" and out.native_busy:
                # BUG-005 (P1.M2.T2.S1): the NATIVE-owner denial only — the sibling busy
                # envelope (== start/toggle) plus the start-context contract field, so a
                # caller branching on `busy` sees "an editor session owns the mic". The
                # discriminator was decided under _lock in _start_fenced (no re-read).
                return {
                    "ok": False,
                    "listening": False,
                    "busy": True,
                    "context_seeded": False,
                    "error": "busy: a native editor session owns the mic",
                }
            errors = {
                "busy": "start-context rejected: busy (arming, listening or draining)",
                "seed-unconfirmed": "start-context failed: context seed unconfirmed (not armed)",
                "prompt-unconfirmed": "start-context failed: prompt state unknown (not armed)",
                "load-failed": f"model load failed: {self._load_error}",
                "aborted": "start-context aborted",
                "superseded": "start-context superseded",
                # P1.M4.T3.S2: an unknown/non-string explicit vocabulary profile refuses the arm
                # (fixed words — CRITICAL #3; the socket layer pre-rejects, this is the daemon-side
                # defence for the start-context/native/adapter paths). No entries, ever.
                "vocab-unknown": "start-context rejected: unknown vocabulary profile",
            }
            error = errors.get(out.reason, f"start-context failed: {out.reason}")
            return {
                "ok": False,
                "listening": False,
                "context_seeded": False,
                "error": error,
            }
        confirmed = out.context_seeded is True and callable(
            getattr(self._host, "prime_prompt", None)
        )
        if confirmed:  # a best-effort put is NOT confirmation (§4.8.1 A)
            reply = {"ok": True, "context_seeded": True}
            if out.tokens is not None:
                reply["context_tokens"] = out.tokens  # opaque count, never text
            return {**reply, **self.status_snapshot()}
        return {
            "ok": True,
            "context_seeded": False,
            "context_reason": unseeded_reason or "unavailable",
            **self.status_snapshot(),
        }

    def start(
        self, streaming: bool | None = None, *, vocab: str | None = None
    ) -> "ArmOutcome | None":
        """Arm the mic (lazy-loading the recorder-host child on the first arm) — via the fenced
        start seam (P1.M1.T2.S3).

        P1.M4.T3.S2 (PRD §4.11): `vocab` is the explicit per-arm vocabulary profile (keyword-only,
        default None = the store's saved selection; "off" skips the store entirely). It rides
        through _start_probed -> _start_fenced's resolution — CRITICAL #1: _dispatch ALREADY
        passes vocab= from _arm_kwargs, so this kwarg must exist or every --vocab arm TypeErrors.

        P1.M1.T3.S4: returns the outcome — reason 'busy' while a native editor session owns the
        mic (nothing reserved).

        `streaming`: None = config default, True/False = THIS session's output mode (_arm). The
        seam RESERVES the arm under _lock, runs the heavy waits (the child spawn in _load_host, a
        §4.8.1 confirmed prompt prime) OUTSIDE _lock, and ATOMICALLY revalidates under _lock before
        the capture — the mic never opens until the context-prompt state is KNOWN (applied /
        confirmed clear) or the host is isolated on uncertainty. A plain start carries no seed
        (start_with_seed is the seeded entry, S5/T3.S4); with no seed and no prior seed the behavior
        matches the pre-seam sequence (load → arm; the best-effort prompt clear still precedes the
        mic cmd for hosts without a confirmed channel). A load failure still leaves _load_error set
        so the control socket reports ok:false via _arm_response."""
        return self._start_probed(streaming=streaming, vocab=vocab)

    def stop(self) -> None:
        # Graceful stop: if an utterance is in flight, let the final model finish + emit its text
        # before disarming (drain); otherwise disarm immediately + abort. See _request_stop.
        # P1.M1.T3.S4: Stop during startup aborts the reservation; capture never opens.
        if self._stop_native_start():
            return
        self._request_stop()

    def toggle(
        self, streaming: bool | None = None, *, vocab: str | None = None
    ) -> "ArmOutcome | None":
        """Single-path toggle (Rev 2 §4.2quater): disarm iff listening, arm otherwise.
        `streaming` only matters on the arm side (None = config default; see _arm).

        P1.M4.T3.S2: `vocab` is the explicit per-arm vocabulary profile (keyword-only, default
        None; see start()) — CRITICAL #1: _dispatch passes it, so the kwarg must exist.

        P1.M1.T3.S4: returns the outcome — reason 'busy' while a native editor session owns
        the mic. §4.8.1 B (validation Issue 2): that busy fence covers the WHOLE toggle —
        "all other start/toggle/cancel attempts (including legacy ones) return busy while
        the native reservation exists" — so a global toggle hotkey can no longer silently
        wind a live editor session down; the documented emergency stop for that is
        `voicectl stop`.

        Pressing the key while idle arms the ONE recorder; pressing it while armed disarms. There
        is no cross-mode switching (the two-mode substrate is gone): a re-arm while the resident
        child is alive short-circuits in _load_host (instant, like a warm arm).

        The read/act split is race-tolerant exactly like the abort()-outside-_lock design (the
        listening Event + on_final gate are the source of truth; toggle is user-paced): _listening
        is read under _lock, then the fenced arm (`_start_fenced`, P1.M1.T2.S3) runs with NO lock
        held across its waits — reserve under _lock, load/prime outside, atomic revalidate +
        capture under _lock.
        """
        with self._lock:
            listening = self._listening.is_set()
            # §4.8.1 B (validation Issue 2): a live native reservation owns the mic — a
            # legacy toggle is "another toggle attempt" and returns busy, never a silent
            # owner wind-down (the generic listening flag is set by the native arm too, so
            # WITHOUT this check the disarm branch below would stop the editor's session).
            # _native_owner_live_locked reads state only — safe under _lock (CRITICAL #1).
            if self._native_owner_live_locked():
                return ArmOutcome(False, False, "busy", None, None, self._arm_seq)
        if listening:
            self._request_stop()  # armed → disarm
            return
        return self._start_probed(streaming=streaming, vocab=vocab)

    def _start_probed(
        self,
        *,
        streaming: bool | None = None,
        vocab: str | None = None,
        vocabulary_profile: str | None = None,
    ) -> "ArmOutcome | None":
        """Plain start/toggle with the (opt-in) focus seed probe. With backend "auto" AND
        output.tmux_pane_seed=true (P1.M1.T1.S2), the focused tmux pane's text up to the caret
        seeds the FIRST decode — best-effort: a probe that is absent, fails, or returns "" arms
        exactly as before (one unseeded fenced start); a seed the recognizer child cannot CONFIRM
        re-arms unseeded (the probe must never refuse an arm). Off by default: with the key unset
        `_seed_probe` is None and this is the plain arm.

        P1.M4.T3.S2: forwards the vocabulary choice (explicit `vocab` / adapter
        `vocabulary_profile`) to EVERY _start_fenced arm — including the unseeded re-arm after an
        unconfirmed focus seed (a vocabulary refusal is NOT in the re-arm set: it returns as-is).
        The kwargs ride ONLY when present (the _arm_kwargs discipline): duck-typed test daemons
        that stub _start_fenced with a narrow signature keep working (both default to None —
        omitting them is byte-equivalent for the real daemon).
        """
        kw: dict = {}
        if vocab is not None:
            kw["vocab"] = vocab
        if vocabulary_profile is not None:
            kw["vocabulary_profile"] = vocabulary_profile
        if self._seed_probe is None:
            return self._start_fenced(None, streaming=streaming, **kw)
        try:
            seed = self._seed_probe()
        except Exception:  # noqa: BLE001 — defensive: a misbehaving probe arms unseeded
            logger.warning("seed probe raised (%s)", type(sys.exc_info()[1]).__name__)
            seed = None
        if not seed:
            return self._start_fenced(None, streaming=streaming, **kw)
        out = self._start_fenced(seed, streaming=streaming, **kw)
        if out.ok or out.reason not in ("seed-unconfirmed", "prompt-unconfirmed"):
            return out
        logger.info("focus seed unconfirmed (%s); arming unseeded", out.reason)
        return self._start_fenced(None, streaming=streaming, **kw)

    def request_shutdown(self) -> None:
        """Signal run() to exit + tear down the child so a blocked text() unblocks (BUG-1 fix).

        Sets _shutdown (the real signal run() checks on its 0.05s tick) + aborts any in-flight
        text() (a best-effort nudge) + tears down the recorder-host child via _bounded_shutdown().
        The child teardown is REQUIRED for the SIGTERM/systemctl-stop path: while listening the
        run() loop is blocked inside host.text(), whose wait-loop only returns on a "final" event
        OR child death. The child's aborted recorder.text() does NOT always fire a final, so
        _safe_abort() alone leaves the loop stranded ~40% of the time -> SIGKILL after
        TimeoutStopSec. Killing the child (host.stop()) guarantees host.text()'s loop sees a dead
        child and returns within ~0.5s -> run() exits -> main()'s finally runs -> clean exit.

        P1.M1.T3.S4: a live native reservation ends here as 'shutdown' before any teardown.
        P1.M1.T4.S6: the native recovery store is EXPIRED beside the generic session store
        (§4.8.1 C: no durable recovery is promised past daemon exit); the end carries the
        transcript-free reason/hint in status + the journal. The native session ends WITHOUT
        drain (terminate_native → _end_native_locked), so a STARTING/LISTENING/DRAINING
        owner never waits for a recoverable drain here.

        This mirrors what the voicectl quit path already does (ControlServer._dispatch("quit") ->
        request_shutdown() -> on_quit=daemon.shutdown()). P1.M1.T2.S1: this method CLAIMS
        _shutdown_done under _lock and signals _teardown_done on completion, so a CONCURRENT
        shutdown() (main-thread finally, on the SIGTERM path) WAITS for this teardown instead of
        starting a second one (bugfix Issue 1). The quit path is unaffected (sequential: shutdown()
        sees _teardown_done already set and returns immediately).

        abort() + _bounded_shutdown() are called OUTSIDE _lock (validation NEW-2; see _disarm
        docstring) so a slow teardown can't wedge the shutdown signal or block concurrent
        start/stop/toggle. Only the _shutdown_done claim is under _lock (short critical section).
        _shutdown.set() is the real signal the run() loop checks.
        """
        self._shutdown.set()
        self.terminate_native("shutdown", cause="shutdown")  # P1.M1.T3.S4
        self._duck_release()  # §4.2quinquies: quit/SIGTERM must never leave media ducked
        # P1.M6.T2.S2 (R.6/G10): daemon exit clears the recovery store — memory only, no
        # crash persistence. A quit while armed may skip _disarm; clear() covers that too.
        self._session_recovery.clear()
        self._native_expire_at_exit()  # P1.M1.T4.S6: §4.8.1 C — no durable native recovery
        # Cancel any pending graceful-stop drain watchdog so it can't fire mid-teardown.
        timer, self._drain_timer = self._drain_timer, None
        if timer is not None:
            timer.cancel()
        if self._host is None:
            # Nothing loaded (never armed, or already torn down) -> _shutdown is enough — but
            # CLAIM the teardown + signal _teardown_done anyway (validation Issue 2): with no
            # host there is no teardown to run, so a concurrent shutdown() (main()'s finally,
            # racing this on the quit path) must see the claim AND an already-set
            # _teardown_done. The old bare return let main()'s shutdown() claim instead and
            # then early-return WITHOUT signalling, leaving the quit worker blocked on a
            # never-set event while process exit killed it before the client reply was
            # written ("voicectl: daemon closed the connection without replying", exit 1).
            with self._lock:
                self._shutdown_done = True
            self._teardown_done.set()
            return
        # P1.M1.T2.S1 / bugfix Issue 1: CLAIM the teardown so a concurrent shutdown() (main-thread
        # finally, on the SIGTERM path) WAITS on _teardown_done instead of starting a SECOND
        # _bounded_shutdown() (the double-teardown that blew TimeoutStopSec). Under _lock (short
        # critical section); the teardown itself runs OUTSIDE _lock. Idempotent: a second signal /
        # quit+signal overlap sees _shutdown_done already True and returns here.
        with self._lock:
            if getattr(self, "_shutdown_done", False):
                return  # another path already claimed/is doing the teardown — don't re-tear-down
            self._shutdown_done = True
        # abort() gated on _text_in_flight (validation Issue 1; see _safe_abort): when no thread is
        # blocked in text() there is nothing to wake — abort() would hang forever.
        self._safe_abort()  # break any blocked text() so run() can return promptly (NOT under _lock)
        # Tear down the child (BUG-1): kills the process group so host.text()'s wait-loop detects
        # child death and returns, unblocking the run() loop for a prompt, bounded SIGTERM exit.
        # _bounded_shutdown() is best-effort + never re-raises; safe to run alongside main()'s
        # finally-block shutdown() (which is a guarded no-op if the child is already gone).
        # P1.M1.T2.S1: wrap in try/finally so _teardown_done ALWAYS fires — a concurrent shutdown()
        # is waiting on it (a missing signal would deadlock it until the wait timeout).
        try:
            self._bounded_shutdown()
        finally:
            self._teardown_done.set()

    def is_listening(self) -> bool:
        return self._listening.is_set()

    @property
    def _recorder(self) -> Any:
        """Back-compat shim for tests that assert on d._recorder (P1.M3.T2.S2 re-plan).

        The daemon now owns self._host (a RecorderHost or a _LegacyRecorderHostAdapter). Tests that
        injected a legacy stub via recorder= and assert d._recorder is <stub> / d._recorder is None
        read this property. It returns the adapter's WRAPPED recorder when a legacy adapter is in
        use, else None (a real RecorderHost child has no in-process recorder object on the daemon
        side; lazy boot has no host at all). Setting it is a no-op kept for test compatibility
        (test_shutdown_is_noop_when_recorder_is_none sets d._recorder = None — mapped to dropping
        the host).
        """
        host = self.__dict__.get("_host")
        if isinstance(host, _LegacyRecorderHostAdapter):
            return host._recorder
        return None

    @_recorder.setter
    def _recorder(self, value: Any) -> None:
        # test_shutdown_is_noop_when_recorder_is_none sets d._recorder = None to simulate "no
        # recorder". Map that to dropping the host so shutdown() is a no-op (the production
        # invariant: a None host = nothing to tear down).
        if value is None:
            self.__dict__["_host"] = None
            self.__dict__["_models_loaded"] = False
        # A non-None set is not used by any test; ignore it (the host is owned via _load_host).

    @property
    def uptime_s(self) -> float:
        return (
            time.monotonic() - self._start_monotonic
            if self._start_monotonic is not None
            else 0.0
        )

    # --- control-socket status surface (P1.M4.T2.S1; additive — no existing-method edit) ---

    def _context_prompt_label(self) -> str:
        """Human label for the rolling context-prompt state (P1.M2.T5.S2 status surface).

        Precedence: config-off > models-not-loaded > degraded > on. Config-off wins so
        a deliberate [asr] context_prompt=false is never misread as a probe failure;
        None (no child loaded) and False (probe degraded) are distinct states. Never
        raises.
        """
        if not self._cfg.asr.context_prompt:
            return "off (disabled by config)"
        if self._context_prompt_active is None:
            return "off (models not loaded)"
        if self._context_prompt_active is False:
            return "off (degraded — context-free decoding)"
        return "on"

    def session_snapshot(self) -> "dict | None":
        """P1.M6.T2.S3 contract point (PRD §4.2sexies R.6): the last completed recovery
        session as a plain dict — {text, truncated, finals, finals_dropped, tail_chars,
        ended_monotonic} — or None when the store is empty (fresh boot, cleared at exit,
        or only empty/failed arms so far). `text` is EXACTLY what `voicectl session`
        prints/copies (no added newline). Lock-safe from the control thread: the store is
        a leaf with its own lock (G2) — this never takes self._lock. Counts/times only in
        the returned metadata; `text` is the single sanctioned exit point for session text.
        """
        s = self._session_recovery.latest_completed()
        if s is None:
            return None
        return {
            "text": s.text(),
            "truncated": s.truncated,
            "finals": len(s.finals),
            "finals_dropped": s.finals_dropped,
            "tail_chars": len(s.tail),
            "ended_monotonic": s.ended_monotonic,
        }

    def session_reply(self, copy: bool = False) -> dict:
        """Control-socket reply for {"cmd": "session"} — P1.M6.T2.S3 (PRD §4.2sexies R.6).

        Most recent COMPLETED session only (session_snapshot() never exposes an open
        draft). None → ok:false, so the client's existing error path yields exit 1 with
        the clipboard untouched. Log line is counts-only (R.6: no transcript-bearing logs).
        """
        snap = self.session_snapshot()
        if snap is None:
            return {"ok": False, "error": "no completed session yet"}
        logger.info(
            "session recovery: session served copy=%d chars=%d truncated=%d",
            int(bool(copy)),
            len(snap.get("text", "")),
            int(bool(snap.get("truncated"))),
        )
        return {"ok": True, "session": snap}

    def status_snapshot(self) -> dict:
        """The status payload for the control socket `status`/`toggle`/`start`/`stop` cmds.

        Returns {listening, mode, output_mode, phase, models_loaded, load_error, partial,
        last_final, uptime_s, device, compute_type, model, mic_ok, mic_error, context_prompt,
        delivery_mode, delivery_state, delivery_reason, last_confirmed_op, native,
        vocabulary_profile, vocabulary_hints} — 22 keys. `mode` is the
        Rev 2 CONSTANT "lite" (§4.6 schema stability: state.json/ctl rendering unchanged; there is
        only one mode). phase/models_loaded come from the LIVE in-memory Feedback state (the lazy-load lifecycle,
        §4.2bis — unloaded/loading/idle/listening/speaking + models resident bool); load_error is
        the daemon attr _load_host sets on failure. mic_ok/mic_error come from S1's PyAudio probe
        (self._mic_ok/self._mic_error), refreshed in __init__/_arm — lets voicectl status + JSON
        consumers see a dead mic without journalctl. partial/last_final come from the LIVE in-memory
        Feedback state (NOT the throttled state.json, which lags >=10 Hz); device/compute_type/model
        come from the cached resolution (the child's 'ready' dict once armed — status matches the
        actually-loaded model). context_prompt (P1.M2.T5.S2) is a human label for the rolling
        prompt state: on / off (disabled by config) / off (degraded — context-free decoding) /
        off (models not loaded) — ADDITIVE key, existing readers ignore it. The 4 delivery keys
        (P1.M3.T3.S2, PRD §4.2sexies R.5) come from the LIVE feedback state too, read via .get
        with defaults EQUAL to the Feedback seeds: they are written ONLY by the bulk wiring
        (P1.M6.T2.S1 — the daemon core never calls those setters or reads the [output]
        delivery config value),
        so the defaults are the truthful "surface unwired" values (stream-edit/inactive/empty).
        `native` (P1.M1.T4.S6, PRD §4.8.1 C) is the native editor session's transcript-free
        state: ALWAYS present — {state, id, reason, recoverable, hint} — built from ONE
        immutable attribute (self._native_status, published under _lock at every phase
        transition) read LOCK-FREE; it never touches self._native / the offer queue / the
        recovery store (a tombstoned ENDED reservation stays in self._native), and it
        carries codes/ids only — never dictated text or the seed. Safe to call from the
        socket thread; never raises (device probe failures degrade to 'unknown').
        """
        snap = self._feedback.snapshot()
        dev = self._resolved_device()
        return {
            "listening": self.is_listening(),
            "mode": "lite",  # Rev 2 constant (§4.6 schema stable)
            "output_mode": "stream"
            if self._streaming_now()
            else "block",  # this session
            "phase": snap.get(
                "phase", "unloaded"
            ),  # P1.M2.T2.S1: lifecycle phase (§4.2bis)
            "models_loaded": snap.get(
                "models_loaded", False
            ),  # P1.M2.T2.S1: models resident?
            "load_error": self._load_error
            or "",  # P1.M2.T2.S1: last load failure (None -> "")
            "partial": snap.get("partial", ""),
            "last_final": snap.get("last_final", ""),
            "uptime_s": round(self.uptime_s, 3),
            "device": dev.get("device", "unknown"),
            "compute_type": dev.get("compute_type", "unknown"),
            "model": dev.get(
                "model", "unknown"
            ),  # P1.M1.T2.S2: ONE model key (the two-model pair is gone)
            "mic_ok": self._mic_ok,  # bugfix Issue 2 / P1.M1.T2.S2: surface mic health (S1 detects)
            "mic_error": self._mic_error
            or "",  # None -> "" so JSON always carries a string
            "context_prompt": self._context_prompt_label(),  # P1.M2.T5.S2: rolling-prompt state label
            # P1.M3.T3.S2: bulk-delivery status surface (PRD §4.2sexies R.5) — ADDITIVE keys,
            # .get defaults == the Feedback seeds so minimal snapshot() doubles keep working;
            # written only by the bulk wiring (P1.M6.T2.S1).
            "delivery_mode": snap.get("delivery_mode", "stream-edit"),
            "delivery_state": snap.get("delivery_state", "inactive"),
            "delivery_reason": snap.get("delivery_reason", ""),
            "last_confirmed_op": snap.get("last_confirmed_op", ""),
            "native": self._native_status.as_dict(),  # P1.M1.T4.S6: lock-free,
            # transcript-free (§4.8.1 C) — codes/ids only; ALWAYS present (inactive default)
            # P1.M4.T3.S2 (PRD §4.11 / BUG-005): vocabulary status — ADDITIVE keys, counts/codes
            # ONLY (never hint entries or transcript text). Armed => the ACTIVE choice + primed
            # counts from the committed session; idle => the saved selection (raw, even dangling).
            **self._vocab_status(),
        }

    def _vocab_status(self) -> dict:
        """The two additive vocabulary status keys (P1.M4.T3.S2; CRITICAL #8).

        Armed (listening) => the ACTIVE choice + primed counts from the committed _vocab session.
        Idle => the SAVED selection (raw — a dangling name is reported as-is with state
        "unavailable" + its code, NEVER silently "default") resolved against the store. A daemon
        without a _store (the __new__ fixtures) reports profile "" + state "none" with NO file
        access. Counts/codes only; never raises (status runs on the socket thread).
        """
        if self.is_listening():
            v = getattr(self, "_vocab", None)
            if v is None:
                v = _VocabSession()
            hints = {"state": v.state, "applied": v.applied, "omitted": v.omitted}
            if v.state == "unavailable" and v.reason:
                hints["reason"] = v.reason
            return {"vocabulary_profile": v.profile, "vocabulary_hints": hints}
        store = self._vocabulary_store()
        if store is None:
            return {
                "vocabulary_profile": "",
                "vocabulary_hints": {"state": "none", "applied": 0, "omitted": 0},
            }
        saved = ""
        try:
            saved = store.selection()
            if saved == "off":
                return {
                    "vocabulary_profile": "off",
                    "vocabulary_hints": {"state": "off", "applied": 0, "omitted": 0},
                }
            eff = store.effective(saved)
        except VocabularyError as exc:
            # Dangling saved name / broken store: report the raw selection + the CODE (CRITICAL #8).
            return {
                "vocabulary_profile": saved,
                "vocabulary_hints": {
                    "state": "unavailable",
                    "applied": 0,
                    "omitted": 0,
                    "reason": exc.code,
                },
            }
        except OSError:
            return {
                "vocabulary_profile": saved,
                "vocabulary_hints": {
                    "state": "unavailable",
                    "applied": 0,
                    "omitted": 0,
                    "reason": "io_error",
                },
            }
        except Exception:  # defensive: status NEVER raises (socket thread)
            return {
                "vocabulary_profile": "",
                "vocabulary_hints": {"state": "none", "applied": 0, "omitted": 0},
            }
        return {
            "vocabulary_profile": eff.profile,
            "vocabulary_hints": {"state": "ok", "applied": 0, "omitted": 0},
        }

    def _resolved_device(self) -> dict[str, str]:
        """Resolved {device,compute_type,model}, cached.

        VT-001: the daemon process MUST NEVER probe CUDA (import ctranslate2 / torch / create a
        CUDA context) — that is the recorder-host subprocess architecture's core invariant. So
        this method ONLY returns the cache; it NEVER calls _resolve_device_config / cuda_check.
        The cache is seeded in __init__ to the UN-PROBED config values, replaced by the child's
        actual resolved device on every successful _load_host(), and reseeded to the un-probed
        config on host death / idle-unload (VT-002). The authoritative resolved device (cuda vs
        cpu-fallback) is reported by the CHILD on arm; until then status reflects the configured
        intent (e.g. device="cuda"), which models_loaded=False / phase=unloaded clearly qualify.
        Never raises. In tests that previously monkeypatched cuda_check.resolve_device_and_models
        to force a status device, assert on the cache / _load_host seeding instead.
        """
        resolved = getattr(self, "_resolved_device_cache", None)
        if resolved is None:
            # Defensive: __init__ seeds the cache so this branch is unreachable. If something
            # clears it to None, fall back to the UN-PROBED config — NEVER cuda_check (VT-001).
            resolved = self._unprobed_device_config()
            self._resolved_device_cache = resolved
        return resolved

    def _unprobed_device_config(self) -> dict[str, str]:
        """Config-derived {device,compute_type,model} WITHOUT probing CUDA.

        compute_type is derived from cfg.asr.device the SAME way _resolve_device_config does, but
        cuda_check.resolve_device_and_models() is NEVER called — the daemon must stay CUDA-free
        (VT-001). This is the value status_snapshot reports before the child reports its actual
        resolved device (and after a death / idle-unload). The child's _child_resolved_device()
        performs the real cuda_check resolution and seeds the cache on arm.
        """
        return {
            "device": self._cfg.asr.device,
            "compute_type": self._cfg.asr.compute_type
            if self._cfg.asr.device == "cuda"
            else "int8",
            "model": self._cfg.asr.lite_model,
        }

    def _bounded_shutdown(self, timeout: float = 5.0) -> None:
        """Tear down the recorder-host child with a hard timeout (PRD §4.2; §8 risk row).

        P1.M3.T2.S2 (re-plan): this now routes through self._host.stop() — for a REAL RecorderHost
        that terminates the child PROCESS GROUP (os.killpg, bounded by `timeout` then SIGKILL —
        releases ALL VRAM incl. grandchildren; cannot reproduce RealtimeSTT's ~90 s shutdown wedge).
        For the LEGACY _LegacyRecorderHostAdapter (tests), stop() does the in-process force-cleanup
        (bounded shutdown() + force-terminate transcript_process/reader_process + drop the realtime
        model ref). Both paths are bounded + best-effort + never re-raise.

        Budget (bugfix Issue 1 / Fix 1C, P1.M1.T2.S2): host.stop(timeout=5) -> proc.join(5) +
        _terminate_group() (killpg) + join(2) = ~7s max per call (only if the child wedges the full
        join; normally far less); plus ControlServer.stop() join(2) = ~2s. With daemon single-flight
        (P1.M1.T2.S1: exactly ONE _bounded_shutdown runs on the SIGTERM path) the total is <= ~9s —
        comfortable headroom under systemd TimeoutStopSec=15. The default was 10.0 (-> ~12s/call,
        ~14s total, no margin); 5.0 makes the clean single-teardown path fit.

        Does NOT null self._host (the caller — _unload_host / shutdown — does that after this
        returns). Idempotent-vs-missing-host: a None host is a no-op (a session that never armed).
        """
        if self._host is None:
            return
        try:
            self._host.stop(timeout=timeout)
        except Exception:
            logger.exception(
                "host.stop() raised during teardown (best-effort; ignored)"
            )

    def shutdown(self) -> None:
        """Full recorder teardown — BOUNDED (PRD §4.2; §4.2bis idle-unload prerequisite; §8 risk row).

        Idempotent + defensive. Delegates to _bounded_shutdown(): runs recorder.shutdown() in a
        daemon thread under a hard timeout (default 5s); on timeout it force-terminates the
        spawn-started transcript_process + reader_process (the CUDA/VRAM holders) so VRAM is
        released and a racing re-arm under the single-flight lock is never blocked for the ~90s
        RealtimeSTT wedge (root cause: an unbounded threading.Thread.join() inside
        shutdown_recorder() — confirmed). Keeps the idempotency + defensive guarantees; never
        re-raises.

        IDEMPOTENT + SINGLE-FLIGHT (P1.M1.T2.S1 / bugfix Issue 1): _shutdown_done (under
        _lock) + _teardown_done (Event) coordinate the SIGTERM path, where request_shutdown()
        (signal thread) + this method (main-thread finally) run CONCURRENTLY. The first caller
        claims + does the teardown + signals _teardown_done; a concurrent second caller WAITS on
        _teardown_done (bounded _TEARDOWN_WAIT_TIMEOUT) instead of starting a second
        _bounded_shutdown(). The quit path (sequential) sees _teardown_done already set and
        returns immediately. A wait timeout falls back to this method's own teardown, kept
        single-flight by RecorderHost._stop_lock (P1.M1.T1.S1).
        DEFENSIVE: a recorder.shutdown() failure is logged inside the bounded thread via
        logger.exception, NOT re-raised — the daemon is exiting and teardown is best-effort (a
        broken teardown must not mask the original shutdown reason).

        NEVER call this on toggle/stop (models must stay resident — those use set_microphone+
        abort). The sanctioned callers are the quit on_quit hook (after request_shutdown() broke
        text()) and main()'s finally block (after run() returns; covers the signal path). Must NOT
        run while the main thread is inside recorder.text() — request_shutdown()/abort() guarantees
        it has exited text() before this is reached.

        P1.M1.T3.S4: a live native reservation ends here as 'shutdown' (idempotent; covers the
        SIGTERM/finally path when request_shutdown did not already end it). P1.M1.T4.S6: the
        native recovery store is expired right after (§4.8.1 C — no durable recovery past
        daemon exit; native_last_end() still reports reason='shutdown' for status).
        """
        self.terminate_native("shutdown", cause="shutdown")  # P1.M1.T3.S4 (idempotent)
        self._native_expire_at_exit()  # P1.M1.T4.S6: §4.8.1 C — no durable native recovery
        # P1.M1.T2.S1 / bugfix Issue 1: daemon-level single-flight. If request_shutdown() (the SIGTERM
        # signal thread) already CLAIMED _shutdown_done, a second _bounded_shutdown() here would race
        # it (the double-teardown that blew TimeoutStopSec). Instead WAIT on _teardown_done (bounded,
        # OUTSIDE _lock — a slow teardown must not hold _lock) and return when it finishes. On
        # timeout (signal thread died) fall back to our OWN teardown — safe because
        # RecorderHost._stop_lock (P1.M1.T1.S1) serializes host.stop(), so the fallback cannot
        # reproduce the double-teardown.
        # P1.M2.T7.S2: best-effort listener teardown FIRST — closing the evdev fds lets the
        # reader threads exit promptly. Pure hygiene: the threads are daemon=True, so process
        # exit alone is safe; stop() is idempotent and never raises.
        if self._key_listener is not None:
            try:
                self._key_listener.stop()
            except Exception:  # pylint: disable=broad-except — teardown is best-effort
                logger.debug(
                    "key-listener stop raised during shutdown (ignored)", exc_info=True
                )
        with self._lock:
            already_claimed = getattr(self, "_shutdown_done", False)
            if not already_claimed:
                self._shutdown_done = (
                    True  # WE claim the teardown (called-first / normal path)
                )
        if already_claimed:
            # Another path is doing (or did) the teardown — wait for it, do NOT start a second one.
            if self._teardown_done.wait(timeout=_TEARDOWN_WAIT_TIMEOUT):
                # P1.M2.T3.S2: THAT path dispatches the ducking release (request_shutdown seam);
                # this is the systemd-stop path's only exit — flush here too so the async
                # release lands before process exit (see _duck_flush_at_quit).
                self._duck_flush_at_quit()
                return  # in-flight teardown finished -> done (no second teardown)
            logger.warning(
                "shutdown(): in-flight teardown did not signal within %.1fs; proceeding with fallback",
                _TEARDOWN_WAIT_TIMEOUT,
            )
            # fall through: do our own teardown as the fallback (safe via _stop_lock)
        if self._host is None:
            # M2 lazy-load prep: the recorder-host child is spawned on first arm, so it may never
            # exist (e.g. a session that never armed). Nothing to tear down — but we may have
            # CLAIMED the teardown just above, so signal _teardown_done before returning
            # (validation Issue 2): a concurrent waiter (e.g. the quit worker's shutdown()
            # seeing already_claimed=True) must be released immediately, not left to burn the
            # full _TEARDOWN_WAIT_TIMEOUT on an event that would never fire while process exit
            # kills it mid-wait (the lost `voicectl quit` reply on an unloaded daemon).
            self._teardown_done.set()
            self._duck_flush_at_quit()
            return
        try:
            self._bounded_shutdown()
        except Exception:
            # Defensive belt-and-suspenders: _bounded_shutdown is already best-effort, but
            # shutdown() itself must NEVER re-raise (a teardown failure must not mask the original
            # shutdown reason).
            logger.exception("bounded teardown failed (best-effort; ignored)")
        finally:
            # P1.M1.T2.S1: signal any waiter (covers the called-first path + the fallback path).
            self._teardown_done.set()
        # P1.M2.T3.S2 (PRD §4.2quinquies): LAST act of teardown — join the async ducking worker
        # (bounded) so S1's dispatched release actually completes before the process exits.
        self._duck_flush_at_quit()

    def _duck_flush_at_quit(self) -> None:
        """Bounded join of S4's async ducking worker at quit (P1.M2.T3.S2, PRD §4.2quinquies).

        S1's request_shutdown() seam only DISPATCHES the release (AsyncDucker returns
        immediately, by the NEW-2 never-block-under-lock rule); without this flush the process
        can exit before the worker finishes resuming — media stuck despite the seam. 2 s fits
        the TimeoutStopSec=15 budget (5 s bounded teardown + 2 s flush + headroom). Swallow-all:
        ducking is an enhancement, never a gate — a flush failure is one WARNING and exit
        proceeds. Called on every shutdown() exit path that follows teardown coordination (the
        wait-success path, the no-host path, and the normal teardown tail); the fallback-teardown
        path falls through past it. FLUSH-ONLY (P1.M2.T4 correction): it NEVER runs the teardown
        itself — every caller has already run (or deliberately deferred) _bounded_shutdown() +
        _teardown_done.set(); a duplicated teardown tail here re-ran teardown on EVERY exit path
        once a ducker existed (dormant while duck_mode="off" early-returned; the P1.M2.T4 default
        flip to "mpris" activated it). self._ducker is None for duck_mode="off" ⇒ no-op
        (byte-identical behavior to pre-D1).
        """
        if self._ducker is None:
            return
        try:
            self._ducker.flush(2.0)
        except Exception:  # pylint: disable=broad-except — teardown is best-effort
            logger.warning("ducking: flush at quit failed (ignored)")
        # P1.M2.T4 correction: this seam is FLUSH-ONLY. A duplicated
        # _bounded_shutdown()/_teardown_done.set() tail used to live here and re-ran the teardown
        # on every shutdown() exit path once a ducker existed — dormant while duck_mode="off"
        # early-returned; the P1.M2.T4 default flip to "mpris" activated it (3× shutdown() →
        # rec.shutdowns == 4, breaking every single-teardown contract). Every caller of this
        # method has ALREADY run (or deliberately defers to the fallback path) the teardown tail,
        # so the only job left here is the bounded flush above.


# --- ControlServer (P1.M4.T2.S1; PRD §4.2(3), §4.8) -----------------------------------------
# The voicectl<->daemon wire surface: an AF_UNIX SOCK_STREAM socket speaking one-JSON-object-
# per-line, dispatched to the running VoiceTypingDaemon. Constructed + started by main()
# (P1.M4.T3.S1) AFTER the daemon is built; stop()'d after run() returns. Pure stdlib (json/os/
# select/socket/threading) — keeps import purity. The accept loop uses select() polling + a stop
# Event (NOT close-to-unblock — unreliable on Linux, close(7) NOTES — and NOT settimeout, which
# breaks makefile()). See plan/.../P1M4T2S1/research/control_socket_design.md §3/§6 for the
# empirical proof.


_CONTEXT_MAX_BYTES: int = (
    4096  # §4.8.1 A: newest <= 4 KiB of pre-caret text (code-point boundary)
)


# How long the reachability probe may wait on ONE open of the default input. Generous for a
# healthy stack (tens of ms); it exists so a wedged one cannot hold self._lock for long.
_MIC_CAPTURE_PROBE_TIMEOUT_S = 2.0


def _probe_default_input_capture(
    pa: Any, pyaudio_module: Any, timeout: float
) -> tuple[bool, tuple[bool, str | None]]:
    """Open the DEFAULT input the way RealtimeSTT does (paInt16, mono; 16 kHz, then the device
    rate) and read one chunk. Returns (settled, (ok, error)); settled=False means the worker is
    still blocked inside PortAudio, so the caller must not terminate `pa` under it.

    Runs on a helper thread with a bounded join: _probe_mic is called on the daemon main loop under
    self._lock, and a hung audio stack must not stall the control socket (voicectl would time out).
    """

    outcome: list[tuple[bool, str | None]] = []

    def _worker() -> None:
        try:
            index = pa.get_default_input_device_info()["index"]
            device_rate = int(pa.get_device_info_by_index(index).get("defaultSampleRate") or 0)
            rates = [16000]
            if 0 < device_rate != 16000:
                rates.append(device_rate)
            failure: Exception | None = None
            for rate in rates:
                stream = None
                try:
                    stream = pa.open(
                        format=pyaudio_module.paInt16,
                        channels=1,
                        rate=rate,
                        input=True,
                        frames_per_buffer=1024,
                        input_device_index=index,
                    )
                    stream.read(1024, exception_on_overflow=False)
                    outcome.append((True, None))
                    return
                except Exception as exc:  # this rate would not open or read
                    failure = exc
                finally:
                    if stream is not None:
                        try:
                            stream.close()
                        except Exception:
                            pass
            outcome.append((False, f"default input device {index} will not capture ({failure})"))
        except Exception as exc:  # no default input, or PortAudio refused the device info
            outcome.append((False, f"default input device unusable ({exc})"))

    worker = threading.Thread(target=_worker, name="vt-mic-probe", daemon=True)
    worker.start()
    worker.join(timeout)
    if not outcome:
        return False, (False, f"default input device probe timed out after {timeout:g}s")
    return True, outcome[0]


def _normalize_context(text: object) -> str:
    """Newest <= _CONTEXT_MAX_BYTES of `text`, UTF-8-safe, stripped; "" for anything non-str/empty.
    Deliberately duplicated with ctl._utf8_suffix: the server must not trust the client (any
    same-user process can hit the socket). Never raises.
    """
    if not isinstance(text, str) or not text:
        return ""
    raw = text.encode("utf-8", errors="replace")
    if len(raw) > _CONTEXT_MAX_BYTES:
        raw = raw[-_CONTEXT_MAX_BYTES:]
        i = 0
        while (
            i < 3 and i < len(raw) and 0x80 <= raw[i] <= 0xBF
        ):  # drop a cut continuation byte
            i += 1
        raw = raw[i:]
    return raw.decode("utf-8", errors="replace").strip()


def _cmd_streaming(cmd: object) -> "bool | None":
    """Per-session output mode requested by a socket command: True = stream (live partials),
    False = block (whole final typed once at utterance end), None = the configured default
    (plain start/toggle, and every non-arm command)."""
    if isinstance(cmd, str):
        if cmd.endswith("-stream"):
            return True
        if cmd.endswith("-block"):
            return False
    return None


# P1.M4.T2.S2 (PRD §4.11; contract 6): requests whose arm may carry an explicit "vocab" profile.
# The six socket arm commands + the 'toggle-lite' migration alias + start-context (the
# --context-stdin wire route, whose refusal reply adds "context_seeded": False).
_VOCAB_ARM_CMDS: frozenset[str] = frozenset(
    (
        "toggle",
        "toggle-lite",
        "toggle-stream",
        "toggle-block",
        "start",
        "start-stream",
        "start-block",
        "start-context",
    )
)


class ControlServer:
    """AF_UNIX SOCK_STREAM control socket speaking one-JSON-object-per-line (PRD §4.2(3), §4.8).

    A background daemon thread accepts connections (one daemon worker per connection); each worker
    reads newline-delimited JSON requests, dispatches cmd to the daemon, and writes one JSON line
    per request. Robust to malformed JSON, stale socket files, and clean shutdown.

    Lifecycle: construct with the daemon (and optional socket_path + on_quit hook); start() binds
    + listens + launches the accept thread; stop() sets a stop Event (the accept loop uses
    select() polling, NOT close-to-unblock, which is unreliable on Linux) and joins the thread.
    The daemon does NOT own a ControlServer — the entry point (P1.M4.T3.S1 main()) constructs +
    starts one and calls stop() after run() returns.

    Protocol (PRD §4.2(3); research §2 — uniform status payload):
      {"cmd":"toggle"|"start"|"stop"|"status"} -> {"ok":true, **daemon.status_snapshot()}
      {"cmd":"cancel"}                         -> {"ok":true, **daemon.status_snapshot()}  (idempotent; T7.S1)
      {"cmd":"quit"}                           -> {"ok":true,"shutting_down":true}  (+ request_shutdown)
      {"cmd":"session"}                        -> session reply (R.6 recovery surface; session_reply)
      {"cmd":"start-context","context":"...","mode":"block"|"stream"}
                                   -> §4.8.1 A context-only start (P1.M1.T2.S5): the EXISTING
                                      focus-based delivery (keyboard injection into the focused
                                      window) with a first-utterance decode seed — NOT a pinned
                                      native editor session (§4.8.1 B; the native v1 owner/lease is
                                      P1.M1.T3.S4 / P1.M1.T4.S7).
                                      {"ok":true,"context_seeded":true,"context_tokens":N,**status}
                                      | {"ok":true,"context_seeded":false,
                                         "context_reason":"empty"|"disabled"|"unavailable",**status}
                                      | {"ok":false,"listening":false,"context_seeded":false,"error":"..."}
                                        'busy' while arming/listening/draining (GENERIC contention);
                                        the seed is never echoed.
                                      | {"ok":false,"listening":false,"busy":true,"context_seeded":false,
                                         "error":"busy: a native editor session owns the mic"}
                                        while a NATIVE editor session OWNS the mic (BUG-005) — the
                                        same envelope as start/toggle (+ context_seeded).
      malformed JSON (incl. empty/whitespace-only lines — BUG-005: silence would hang a
                                   client forever on this timeout-less socket)
                                   -> {"ok":false,"error":"malformed JSON: ..."}
      non-dict JSON                            -> {"ok":false,"error":"request must be a JSON object"}
      unknown/missing cmd                      -> {"ok":false,"error":"unknown command: ..."}

    Native v1 (PRD §4.8.1 B; P1.M1.T4.S7) — the EDITOR route on this same socket:
      FIRST frame {"cmd":"editor-start","version":1,"id":"<UUIDv4>","context":"..."}
                                   -> ONE connection becomes the LIVE OWNER of a native
                                      session; from then on it speaks the event protocol
                                      (never the generic request/reply loop):
        daemon→editor: starting {event,id} · listening {event,id,context_seeded[,context_reason]}
                       · final {event,id,seq,text} · pong {event,id}
                       · finishing {event,id} · ended {event,id,reason,recoverable} (LAST, then EOF)
        editor→daemon: applied {cmd,id,seq} · stop/cancel/lost {cmd,id} · ping {cmd,id} (lease 6 s)
        lifecycle:     starting (handshake, BEFORE begin_native_start) → listening (the moment
                       the arm commits, via begin_native_start(on_committed)) → final/applied
                       (one outstanding, 5 s ACK deadline, ≤8 unsettled) → finishing (graceful
                       stop/drain; ordered before any final accepted during the drain) → ended
                       (the S6 teardown hook; EOF after). EOF/IO/bad frame/bad request/lease
                       expiry/write cap are LOSS: native_lost, delivery revoked first, NEVER a
                       fallback to any generic output. Refused first frames get ONE
                       {"ok":false,"error":"<code>"} (unsupported_version/too_large/
                       invalid_request/busy/duplicate_id) then EOF, nothing reserved.
        old clients:   status/stop/quit stay served on their own connections; start/toggle/cancel
                       return busy while the owner holds the mic (§4.8.1 B).
        Loss lifecycle (BUG-002 / P1.M1.T2.S2): queue/protocol FAULTS — overflow, a failed or
                       uncertain offer write, an invalid/stale ACK, an expired ACK deadline —
                       terminate the session IMMEDIATELY (cause "queue-revoked"; sticky origin:
                       a fault before a loss still wins). INTENTIONAL loss — owner "lost",
                       transport EOF/disconnect, lease expiry — revokes delivery and drains at
                       most the already-in-flight utterance INTO RECOVERY ONLY through the
                       bounded ASR watchdog, then ends ONCE with recoverable per retained text
                       (no ACK settlement, no final offer on a revoked queue). A loss during an
                       ACTIVE graceful drain reuses its bound (no second watchdog, no early
                       end); duplicate loss callbacks are inert (sticky revoke + idempotent
                       boundary snapshot). An EOF owner cannot receive "ended" — observe status
                       (native_last_end) and editor-recover on a NEW connection.

    Framing (PRD §4.8.1 B; P1.M1.T3.S1): every request AND every reply/live event is ONE UTF-8
    JSON line bounded by 32 KiB INCLUDING the newline, enforced on raw bytes WHILE READING
    (editor_protocol.FrameReader — never an unbounded text readline). Oversized frame -> ONE
    {"ok":false,"error":"frame too large (max 32768 bytes)"} reply, then the reader resyncs at
    the next real frame boundary (one reply per bad frame — the lockstep). Invalid UTF-8 -> ONE
    {"ok":false,"error":"invalid UTF-8 frame"} reply, connection continues. Partial frame at
    EOF -> ONE {"ok":false,"error":"partial frame at EOF"} reply, then the connection closes.
    Error replies NEVER echo the offending bytes. reader.unread preserves coalesced bytes past a
    frame's newline for the native protocol handoff (P1.M1.T3.S3 consumes it).
    """

    def __init__(
        self,
        daemon: "VoiceTypingDaemon",
        *,
        socket_path: str | None = None,
        on_quit: "Callable[[], None] | None" = None,
        accept_timeout: float = 0.3,
    ) -> None:
        self._daemon = daemon
        self._socket_path = (
            socket_path if socket_path is not None else _default_control_socket_path()
        )
        self._on_quit = on_quit
        self._accept_timeout = accept_timeout
        self._sock: Any = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        # P1.M1.T4.S7: live native owner sessions (ONE per editor-start connection)
        self._sessions: "dict[str, _NativeSession]" = {}
        self._sessions_lock = threading.Lock()
        # THE ONE daemon-level teardown hook (S6 contract): every ended native session —
        # whatever thread terminated it — funnels into _on_native_ended, which queues the
        # `ended` frame through that session's pump and releases its session thread.
        if callable(getattr(daemon, "set_native_teardown", None)):
            daemon.set_native_teardown(self._on_native_ended)

    def start(self) -> None:
        """Bind + listen + launch the accept thread. Idempotent (no-op if already running).

        Creates the parent dir 0700; unlinks a stale .sock (EADDRINUSE prevention, PRD §4.2(3));
        binds; chmod 0600; listen(8). Raises RuntimeError if bind still fails (a live daemon
        holds the path — a real misconfiguration the operator must see).
        """
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return  # already running
            directory = os.path.dirname(self._socket_path) or "."
            os.makedirs(directory, exist_ok=True, mode=0o700)
            # stale socket: unlink before bind (SO_REUSEADDR is meaningless for AF_UNIX path sockets)
            try:
                os.unlink(self._socket_path)
            except FileNotFoundError:
                pass
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                sock.bind(self._socket_path)
            except OSError as exc:
                sock.close()
                raise RuntimeError(
                    f"cannot bind control socket {self._socket_path!r}: {exc}"
                ) from exc
            os.chmod(
                self._socket_path, 0o600
            )  # owner-only (belt-and-suspenders on the 0700 dir)
            sock.listen(8)
            self._sock = sock
            self._stop = threading.Event()
            self._thread = threading.Thread(
                target=self._accept_loop,
                name="voice-typing-control",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        """Signal the accept loop to exit + close the listening socket + join the thread.

        Uses the stop Event (the accept loop polls via select(), so it notices within
        accept_timeout) and ALSO closes the socket (belt-and-suspenders: any blocked select/
        accept raises immediately). Joins up to 2 s. P1.M1.T4.S7: then retires any LIVE
        native owner sessions (terminate_native('shutdown') per owner; bounded by 3 s —
        each owner's `ended` frame + EOF go out through its pump via the S6 teardown hook).
        Unlinks the socket file (next start() also unlinks, but a clean quit leaves no
        stale .sock).
        """
        with self._lock:
            self._stop.set()
            sock = self._sock
            self._sock = None
            thread = self._thread
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if thread is not None:
            thread.join(timeout=2.0)
        self._retire_sessions(
            3.0
        )  # P1.M1.T4.S7: live owners end as 'shutdown', bounded
        try:
            os.unlink(self._socket_path)
        except (FileNotFoundError, OSError):
            pass

    def _accept_loop(self) -> None:
        """Accept connections until stop(). Uses select() polling (NOT close-to-unblock)."""
        sock = self._sock
        if sock is None:
            return
        while not self._stop.is_set():
            try:
                ready, _, _ = select.select([sock], [], [], self._accept_timeout)
            except (OSError, ValueError):
                break  # listening socket closed (stop()) -> select raises
            if not ready:
                continue  # poll timeout -> re-check the stop Event
            try:
                conn, _addr = sock.accept()
            except OSError:
                break  # socket closed between select and accept
            # one daemon worker per connection (voicectl is one-shot; a persistent client also works)
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: Any) -> None:
        """Per-connection framed read loop: parse JSON, dispatch, write one JSON line per request.

        P1.M1.T4.S7: the FIRST frame alone routes the connection — a first frame whose parsed
        object has cmd == 'editor-start' hands the connection (with its LIVE FrameReader, so
        coalesced bytes past the frame's newline survive via reader.unread) to the native v1
        owner path (_native_handshake → _run_native_session); the generic loop below never
        runs on that connection again. A refused handshake wrote {"ok":false,"error":code} +
        EOF and returns here only to close. Every other first frame — including native cmds
        like stop/ping from a voicectl-style client — keeps the generic behaviour verbatim.

        BUG-006 route lock: "first frame" means the first PHYSICAL frame — a blank, malformed,
        invalid-UTF-8, or oversized-and-resynced first frame CONSUMES the routing eligibility
        (one documented error reply each, loop continues). A LATER editor-start on a generic
        connection is NEVER converted: it falls to _dispatch and gets exactly ONE generic
        unknown-command error reply, no reservation, and the connection keeps serving. The
        per-request peek below stays per-iteration regardless (editor-recover's bounded reply
        classification is independent of the route lock).

        EVERY request line — including empty/whitespace-only ones (BUG-005) — gets exactly one
        response line: an empty line is just malformed JSON, and silence would hang a client
        forever on this timeout-less socket (the exact AGENTS.md wedge-hazard class).

        BUG-001 / P1.M2.T1.S2: TWO replies carry their OWN bound, beyond the 32 KiB live-frame
        limit — editor-recover (MAX_RECOVERY_REPLY_BYTES) and session (MAX_SESSION_REPLY_BYTES),
        both 7 MiB escaped-JSON incl. LF via _encode_reply_line + the 2 s whole-write cap
        (send_line_capped — never an uncapped sendall). A session reply additionally CLOSES the
        connection on a capped/failed write (a later reply stacked behind a half-sent line would
        be parsed as the continuation of a malformed frame), while a SUCCESSFUL session reply
        keeps the generic lockstep below (status → session → status on ONE connection).

        Reads via editor_protocol.FrameReader: a 32 KiB byte bound PER FRAME INCLUDING the newline,
        enforced while reading raw bytes (before any unbounded buffering — PRD §4.8.1 B). An
        oversized frame gets ONE "frame too large (max 32768 bytes)" reply, then the reader resyncs
        at the next real frame boundary (the runaway frame's tail + newline are consumed — never a
        phantom empty frame, never a second spurious reply). Invalid UTF-8 (strict decode —
        UnicodeDecodeError is a ValueError, NOT an OSError, so it must be caught explicitly) gets
        ONE "invalid UTF-8 frame" reply and the connection CONTINUES. Bytes without a newline at
        EOF get ONE "partial frame at EOF" reply, then the connection closes; clean EOF just
        closes. Error replies never echo the offending bytes. reader.unread preserves coalesced
        bytes past a frame's newline — the protocol-handoff seam the native owner pump (T3.S3)
        consumes; no read deadline exists here by design (clients bound themselves with
        VOICECTL_TIMEOUT; T3.S3 adds owner-pump timers around, not inside, the reader).
        """
        reader = FrameReader(
            conn.recv
        )  # byte-bounded (32 KiB incl. newline); preserves unread for handoff
        wfile = None
        try:
            wfile = conn.makefile(
                "wb"
            )  # binary: encode_line() emits BYTES (one JSON line each)
            first_frame = True  # BUG-006: route eligibility — consumed by the FIRST PHYSICAL frame
            while True:
                try:
                    raw = reader.read_frame_bytes()
                except FrameError as fe:
                    if fe.reason == "eof":
                        if fe.detail == "partial":  # bytes without a newline, then EOF
                            wfile.write(
                                encode_line(
                                    {"ok": False, "error": "partial frame at EOF"}
                                )
                            )
                            wfile.flush()
                        break  # clean EOF: client closed — done
                    if fe.reason == "frame-too-large":
                        first_frame = (
                            False  # the runaway frame is a CONSUMED physical frame:
                        )
                        # eligibility is spent on it too (a client cannot burn oversized frames
                        # to keep a later editor-start eligible — same route-lock rule).
                        text = f"frame too large (max {MAX_FRAME_BYTES} bytes)"
                    else:  # "io": recv failed — nothing more to read
                        break
                    wfile.write(
                        encode_line({"ok": False, "error": text})
                    )  # no raw echo
                    wfile.flush()
                    continue  # lockstep: one reply per bad frame, then resynced
                try:
                    line = raw.decode("utf-8")  # strict; never errors="replace"
                except UnicodeDecodeError:
                    first_frame = (
                        False  # undecodable bytes still consume eligibility (BUG-006)
                    )
                    wfile.write(
                        encode_line({"ok": False, "error": "invalid UTF-8 frame"})
                    )
                    wfile.flush()
                    continue
                # No empty-line special case (BUG-005): "" falls through to _dispatch,
                # where json.loads("") raises ValueError -> the standard malformed-JSON
                # error reply. One response line per request line, no exceptions.
                is_first = first_frame  # THIS iteration's route eligibility...
                first_frame = (
                    False  # ...consumed by this physical frame (blank/malformed
                )
                # included — BUG-006: eligibility is spent on the first PHYSICAL frame, not
                # the first valid JSON). ONLY a first-frame editor-start routes to the owner
                # path; any LATER editor-start falls to _dispatch below and gets the ONE
                # generic unknown-command reply with no reservation — the connection stays
                # generic and keeps serving (status etc. still answer).
                stripped = line.strip()
                # P1.M1.T4.S7 NATIVE HANDOFF: the FIRST frame alone decides the route.
                # ONLY a first frame whose parsed object has cmd == 'editor-start' turns
                # this connection into an owner session (NEVER request_kind — plain
                # 'stop'/'cancel' are native cmds too but voicectl sends them too).
                # Everything else — including a native cmd arriving FIRST from a voicectl
                # client — keeps the generic behaviour below. The parsed object is used
                # ONLY for detection; _dispatch re-parses the original line (its own
                # parse is the error path for malformed JSON).
                peek = None
                try:
                    peek = json.loads(stripped)
                except ValueError:
                    peek = None
                if (
                    is_first
                    and isinstance(peek, dict)
                    and peek.get("cmd") == "editor-start"
                    and callable(getattr(self._daemon, "reserve_native", None))
                ):
                    if (
                        wfile is not None
                    ):  # release the makefile dup BEFORE the pump dups conn
                        try:
                            wfile.close()
                        except OSError:
                            pass
                        wfile = None
                    sess = self._native_handshake(conn, reader, peek)
                    if (
                        sess is not None
                    ):  # a refusal already wrote {ok:false,error} + EOF
                        self._run_native_session(sess)
                    return  # the generic loop NEVER runs on an owner connection again
                # Validation 2026-12-16 (Issue 1): _dispatch promises "never raises", but a
                # daemon-side failure escaping an arm path (a feedback seam, a bug in a
                # command handler) must NOT kill this worker — the client would see
                # "daemon closed the connection without replying" and the documented
                # one-reply-per-request lockstep would break. ONE generic error reply keeps
                # the contract; the connection keeps serving.
                try:
                    response = self._dispatch(stripped)
                except Exception:
                    logger.exception("control dispatch failed; replying generic error")
                    response = {"ok": False, "error": "internal daemon error"}
                # P1.M1.T5.S1: the recovery reply is the ONE response with its own bound
                # (7 MiB incl. newline — NOT the 32 KiB live-frame limit) and its own
                # whole-write cap (2 s via send_line_capped): a client that stops reading
                # must never wedge this thread on a multi-MiB line (the AGENTS.md hang
                # class). NEVER sendall it uncapped. On a capped/failed write, log ONE
                # codes-only debug line and move on — the daemon owes that client nothing
                # further (the client owns its one-shot close). Every other reply keeps
                # the byte-identical encode_line + flush path below.
                if isinstance(peek, dict) and peek.get("cmd") == "editor-recover":
                    line = _encode_reply_line(response)
                    try:
                        sent = send_line_capped(conn, line)
                    except OSError:
                        sent = False
                    if not sent:
                        logger.debug(
                            "native recover: write capped or failed bytes=%d", len(line)
                        )
                    continue  # one reply per request (BUG-005 contract preserved)
                # BUG-001 / P1.M2.T1.S2: the legacy `session` reply is the SECOND response with its
                # own bound (MAX_SESSION_REPLY_BYTES — 7 MiB incl. newline, NOT the 32 KiB live-frame
                # cap): a completed session may hold up to 1 MiB UTF-8, escaping to at most ~6 MiB on
                # the wire. Same discipline as editor-recover (_encode_reply_line + the 2 s whole-write
                # cap — never an uncapped sendall), with ONE difference: a capped/failed write CLOSES
                # this connection (`break` → the finally below closes wfile + conn), because a later
                # reply written behind a half-sent line would be parsed by the client as the
                # continuation of a malformed frame. A successful reply keeps the generic lockstep.
                if isinstance(peek, dict) and peek.get("cmd") == "session":
                    line = _encode_reply_line(response)
                    if (
                        len(line) > MAX_SESSION_REPLY_BYTES
                    ):  # ACTUAL encoded bytes incl. LF; impossible for a legitimate snapshot
                        wfile.write(
                            encode_line(
                                {"ok": False, "error": "session reply too large"}
                            )
                        )
                        wfile.flush()
                        continue  # a normal small error; the connection stays generic
                    try:
                        sent = send_line_capped(conn, line)
                    except OSError:
                        sent = False
                    if not sent:
                        logger.debug(
                            "session reply: write capped or failed bytes=%d", len(line)
                        )  # codes/counts only
                        break  # CLOSE: never stack a later reply behind partial bytes
                    continue  # success ⇒ the connection stays generic (one reply per request)
                wfile.write(encode_line(response))
                wfile.flush()  # CRITICAL: makefile("w") buffers; flush every reply
                if response.get("shutting_down"):
                    break  # quit -> reply sent, then close this connection
        except OSError:
            pass  # client gone mid-frame; worker exits cleanly
        finally:
            if wfile is not None:
                try:
                    wfile.close()
                except OSError:
                    pass
            try:
                conn.close()
            except OSError:
                pass

    def _arm_response(self) -> dict:
        """Build the response after a start/toggle ARM attempt (PRD §4.2bis / P1.M2.T1.S2).

        After P1.M2.T1.S1, start()/toggle() call _load_host() BEFORE arming; on a load failure the arm is
        suppressed (daemon stays not-listening) and self._load_error is set. Per §4.2bis the arm command MUST
        then return {"ok":false,"error":...} (NOT ok:true with listening:false, which voicectl would render as a
        silent 'listening: off'). _load_error is reset by _load_host on each fresh attempt and set only on a
        fresh failure, so a set value read on an arm attempt is always THIS attempt's failure (never stale — see
        P1.M2.T1.S2 research §4.1). getattr(..., None) keeps the duck-typed test _StubDaemon (no _load_error) on
        the ok:true path. The 'loading models…' hint itself is printed CLIENT-SIDE by ctl.py during the block;
        this method only shapes the (eventual) post-load response.
        """
        load_error = getattr(self._daemon, "_load_error", None)
        if load_error and not self._daemon.is_listening():
            return {"ok": False, "error": f"model load failed: {load_error}"}
        return {"ok": True, **self._daemon.status_snapshot()}

    def _recover_reply(self, msg: Any) -> dict:
        """P1.M1.T5.S1 (§4.8.1 C): shape -> select -> build for `editor-recover`.

        Request (validated HERE — _REQUEST_SPECS/validate_request untouched): a dict with
        keys ⊆ {cmd, id}; `id` optional, else a canonical UUIDv4 str. Outcomes in
        precedence order: invalid_request (malformed shape) → busy (the id is the ACTIVE
        session) → not_found (no retained recovery) → the 5-key reply {ok, id, text,
        truncated, possibly_applied}. NON-CONSUMING (no clear/settle/replay/copy/typing),
        no backend, no subprocess, no clipboard; status/state.json/feedback untouched.
        Logs ONE codes-only line per request (code/id/byte count/flags — NEVER the text
        or the context). getattr guard → not_found on stub daemons without a store."""
        if not isinstance(msg, dict) or not set(msg) <= _RECOVER_KEYS:
            return native_error_reply("invalid_request")
        sid = msg.get("id")
        if sid is not None and not (isinstance(sid, str) and is_uuid_v4(sid)):
            return native_error_reply("invalid_request")
        store = getattr(self._daemon, "_native_recovery", None)
        if store is None:
            code, snap = "not_found", None
        else:
            code, snap = select_native_recovery(store, sid)
        if code != "ok":
            logger.info("native recover: %s id=%s", code, sid or "latest")
            return native_error_reply(code)
        reply = build_recovery_reply(snap)
        logger.info(
            "native recover: ok id=%s bytes=%d truncated=%s possibly_applied=%s",
            snap.session_id,
            len(_encode_reply_line(reply)),
            reply["truncated"],
            reply["possibly_applied"],
        )
        return reply

    _VOCAB_REJECT = {
        "ok": False,
        "listening": False,
        "error": "start rejected: unknown vocabulary profile",
    }

    def _vocab_rejection(self, vocab: object) -> dict | None:
        """Validate the request field "vocab" -> a fixed-words {ok:false} reply, or None (P1.M4.T2.S2).

        Re-validated HERE — the daemon never trusts the client — BEFORE the arm is attempted, so an
        unknown name is refused with the state untouched. Only an UNKNOWN name (and a non-string; no
        str() coercion — a dict/number must never become a profile name) refuses. A store that cannot be
        read does NOT refuse: the request passes through and the arm resolves it to "vocabulary off +
        warning" (architecture contract 1/4 — P1.M4.T3.S2), like a start without --vocab on a broken
        store. `listening: False` is the fixed arm-rejection convention ("not armed by this request"),
        never a status read.
        """
        if not isinstance(vocab, str):
            return {
                "ok": False,
                "listening": False,
                "error": "start rejected: 'vocab' must be a string",
            }
        try:
            default_store().effective(vocab)
        except VocabularyError as exc:
            if exc.code == "unknown_profile":
                return dict(self._VOCAB_REJECT)
            logger.warning(
                "vocab request: store unusable (%s); arming with vocabulary off",
                exc.code,
            )
        except OSError as exc:
            logger.warning(
                "vocab request: store unreadable (%s); arming with vocabulary off",
                type(exc).__name__,
            )
        return None

    def _arm_kwargs(self, msg: dict, mode: bool | None) -> dict:
        """Kwargs for the daemon's toggle()/start()/start_context(): ONLY what the request carries
        (duck-typed daemons keep the no-arg contract): streaming=<mode> when the wire name sets a mode;
        vocab=<name> when the request carries "vocab" (P1.M4.T2.S2). {} when neither."""
        kw: dict = {}
        if mode is not None:
            kw["streaming"] = mode
        vocab = msg.get("vocab")
        if vocab is not None:
            kw["vocab"] = vocab
        return kw

    def _dispatch(self, line: str) -> dict:
        """Parse one request line -> dispatch cmd -> response dict. Never raises (robustness).

        P1.M1.T4.S7: unchanged for ordinary clients. Since BUG-006's route lock, a NON-FIRST
        editor-start DOES reach here (the _handle first-physical-frame rule routes only a
        first-frame start to the native owner path) and lands on the unknown-command reply
        below — one generic error, no reservation, the connection stays generic. The
        start/toggle/cancel busy branches (P1.M1.T3.S4) are what a second client sees while
        a native owner holds the mic."""
        try:
            msg = json.loads(line)
        except ValueError as exc:  # json.JSONDecodeError is a ValueError subclass
            return {"ok": False, "error": f"malformed JSON: {exc}"}
        if not isinstance(msg, dict):
            return {"ok": False, "error": "request must be a JSON object"}
        cmd = msg.get("cmd")
        # P1.M1.T5.S1 (§4.8.1 C): owner-only recovery read — validated HERE (never in
        # _REQUEST_SPECS: the shared codec + vectors stay byte-identical), answered with
        # the native error shape {"ok":false,"error":<code>} (native_error_reply — NOT
        # the generic busy-flag arm shapes below). Read-only and NON-CONSUMING.
        if cmd == "editor-recover":
            return self._recover_reply(msg)
        mode = _cmd_streaming(cmd)  # None for the plain commands (config default)
        if (
            msg.get("vocab") is not None
            and cmd in _VOCAB_ARM_CMDS
            and cmd != "start-context"
        ):
            # P1.M4.T2.S2: re-validate the request field HERE (contract 6) — refused BEFORE any
            # state change, so a `toggle` with an unknown name can never disarm an armed daemon.
            # start-context handles its own (context_seeded-aware) refusal inside its branch.
            bad = self._vocab_rejection(msg["vocab"])  # refused BEFORE any state change
            if bad is not None:
                return bad
        if cmd in ("toggle", "toggle-lite", "toggle-stream", "toggle-block"):
            # 'toggle-lite' is the Rev 1 two-mode name, kept ONLY as a deprecated migration
            # alias for `toggle` (validation Issue 2: pre-Rev-2 Hyprland keybind wrappers
            # still call it). It behaves EXACTLY like toggle — the same single arm/disarm
            # path, same response. 'start-lite' stays unknown-command (below).
            was_listening = self._daemon.is_listening()
            # P1.M4.T2.S2: kwarg ONLY when the request carries it — {} == the no-arg contract
            # (duck-typed daemons with `def toggle(self)` keep working; the wire is unchanged).
            out = self._daemon.toggle(**self._arm_kwargs(msg, mode))
            if (
                getattr(out, "reason", None) == "busy"
            ):  # P1.M1.T3.S4: duck-typed daemons return None
                return {
                    "ok": False,
                    "listening": False,
                    "busy": True,
                    "error": "busy: a native editor session owns the mic",
                }
            # A toggle arms (from idle) or disarms (when armed) — Rev 2 single path, no cross-mode
            # switch. On every arm path a load may have failed: route through _arm_response whenever
            # an arm was ATTEMPTED so voicectl surfaces _load_error honestly (validation Issue
            # MEDIUM heritage: 'error: model load failed: ...' instead of a silent ok:true).
            if not was_listening or self._daemon.is_listening():
                return self._arm_response()
            return {"ok": True, **self._daemon.status_snapshot()}
        if cmd in ("start", "start-stream", "start-block"):
            out = self._daemon.start(
                **self._arm_kwargs(msg, mode)
            )  # P1.M4.T2.S2: {} == no-arg
            if (
                getattr(out, "reason", None) == "busy"
            ):  # P1.M1.T3.S4: duck-typed daemons return None
                return {
                    "ok": False,
                    "listening": False,
                    "busy": True,
                    "error": "busy: a native editor session owns the mic",
                }
            return (
                self._arm_response()
            )  # ok:false+error if the first arm's model load failed (§4.2bis)
        if cmd == "start-context":  # P1.M1.T2.S5 (§4.8.1 A): context-only FOCUS start
            mode_name = msg.get("mode")
            if mode_name is not None and mode_name not in ("block", "stream"):
                # Fixed message: the bad value is NEVER echoed back.
                return {
                    "ok": False,
                    "listening": False,
                    "context_seeded": False,
                    "error": "start-context rejected: mode must be 'block' or 'stream'",
                }
            if "context" not in msg or not isinstance(
                msg.get("context"), (str, type(None))
            ):
                # No str()-coercion (a dict/number context must not become prompt text).
                return {
                    "ok": False,
                    "listening": False,
                    "context_seeded": False,
                    "error": "start-context rejected: 'context' must be a string",
                }
            streaming = None if mode_name is None else (mode_name == "stream")
            kw = self._arm_kwargs(
                msg, streaming
            )  # P1.M4.T2.S2: {} when neither field is carried
            if "vocab" in kw:
                # Refusal reply adds the start-context key: {**bad, "context_seeded": False}.
                bad = self._vocab_rejection(kw["vocab"])
                if bad is not None:
                    return {**bad, "context_seeded": False}
            return self._daemon.start_context(msg["context"], **kw)
        if cmd == "stop":
            self._daemon.stop()
            return {"ok": True, **self._daemon.status_snapshot()}
        if cmd == "cancel":
            # P1.M2.T7.S1 (PRD §4.2quater): drop the pending fragment, keep listening.
            # Idempotent; returns the daemon's own {ok, listening, **status} dict.
            # BUG-004: the socket path has NO physical keystroke — full tail rewind (no −1).
            return self._daemon.cancel(keystroke_deleted_char=False)
        if cmd == "status":
            return {"ok": True, **self._daemon.status_snapshot()}
        if cmd == "quit":
            self._daemon.request_shutdown()
            if self._on_quit is not None:
                try:
                    self._on_quit()
                except Exception:
                    logger.exception("on_quit callback failed")
            return {"ok": True, "shutting_down": True}
        if (
            cmd == "session"
        ):  # P1.M6.T2.S3 (§4.2sexies R.6): most recent COMPLETED session
            return self._daemon.session_reply(copy=bool(msg.get("copy", False)))
        return {"ok": False, "error": f"unknown command: {cmd!r}"}

    # --- P1.M1.T4.S7: the native v1 owner route (§4.8.1 B) -----------------------

    def _native_handshake(
        self, conn: Any, reader: FrameReader, peek: dict
    ) -> "_NativeSession | None":
        """Turn an `editor-start` FIRST frame into a reserved owner session — or refuse it.

        Order is the T3.S4 prescription: validate_request → write_reject(refusal) | reserve →
        `starting` → begin_native_start. Every refusal is ONE {"ok":false,"error":code} line
        then EOF (write_reject), with NOTHING reserved and the daemon byte-identical. On
        acceptance: the pump is built around the LIVE FrameReader (S1's unread bytes are the
        handoff), registered BEFORE begin_native_start (CRITICAL #6: a synchronous end — stop-
        during-start, shutdown, Start-cap — always finds its pump), `starting` is queued, then
        pump.start() + begin_native_start(token, seed=…, on_committed=sess.on_committed).
        A pump failure at the very first send ends the just-reserved session 'disconnected'.
        Runs on the CONNECTION thread; never holds the daemon lock."""
        d = self._daemon
        try:
            obj = validate_request(peek)
        except ProtocolError as exc:  # S2 precedence: shape → version → size
            write_reject(conn, exc.code)
            logger.info("voice-typing native: rejected first frame (%s)", exc.code)
            return None
        profile = obj.get("vocabulary_profile")  # OPTIONAL (P1.M4.T5.S1): absent ⇒ no adapter choice
        if profile is not None and d.refuse_unknown_native_profile(profile) is not None:
            # Unknown explicit adapter profile: refuse BEFORE anything is reserved — the same
            # {"ok":false,"error":"invalid_request"} + EOF an older daemon gives the field, so
            # adapters handle ONE case (a late refusal would park until the 30 s Start cap).
            write_reject(conn, "invalid_request")
            logger.info("voice-typing native: rejected first frame (%s)", "invalid_request")
            return None
        res = d.reserve_native(conn, obj["id"], on_end=None)
        if not res.accepted:  # busy | duplicate_id | invalid_request (state-dependent)
            write_reject(conn, res.error)
            logger.info(
                "voice-typing native: refused reservation (%s) id=%s",
                res.error,
                obj["id"],
            )
            return None
        sess = _NativeSession(sid=obj["id"], token=res.owner.token)
        cfg = getattr(d, "_cfg", None)
        asr = getattr(cfg, "asr", None)
        sess.context_prompt_enabled = bool(getattr(asr, "context_prompt", True))
        normalized = _normalize_context(obj.get("context"))
        sess.seed_empty = not normalized
        seed = normalized or None
        if seed is not None and not sess.context_prompt_enabled:
            seed = None  # prompting disabled: plain arm — the frame says 'disabled'
        pump = OwnerPump(
            conn,
            sess.sid,
            on_command=lambda o: self._native_on_command(sess, o),
            on_loss=lambda cause: self._native_on_loss(sess, cause),
            reader=reader,  # CRITICAL #10: SAME reader — coalesced bytes preserved
            clock=getattr(d, "_native_clock", None) or time.monotonic,
            timers=getattr(d, "_native_timers", None),  # CRITICAL #13: tests' FakeClock
        )
        sess.pump = pump
        with self._sessions_lock:
            self._sessions[sess.sid] = sess  # BEFORE begin (CRITICAL #6)
        try:
            pump.send_event({"event": "starting", "id": sess.sid})  # CRITICAL #7 shape
        except PumpClosed as exc:
            cause = getattr(exc, "cause", None)
            d.terminate_native(
                "disconnected",
                cause=str(getattr(cause, "value", "write")),
                token=sess.token,
            )
            self._drop(sess)
            return None
        except FrameError:
            d.terminate_native("disconnected", cause="frame", token=sess.token)
            self._drop(sess)
            return None
        pump.start()
        sess.started = d.begin_native_start(
            sess.token, seed=seed, on_committed=sess.on_committed, vocabulary_profile=profile
        )
        logger.info(
            "voice-typing native: owner session live id=%s token=%d",
            sess.sid,
            sess.token,
        )
        return sess

    def _run_native_session(self, sess: "_NativeSession") -> None:
        """Drive ONE owner session on its connection thread until the S6 hook releases it.

        The loop waits on d._native_offer_evt with a bounded 0.5 s tick (CRITICAL #9: never
        an unbounded wait; the tick runs check_deadline and the revoked-queue safety net
        even with nothing enqueued). Exits when the teardown hook sets sess.done; the pump
        threads are joined BEFORE returning (CRITICAL #11: only then may _handle's finally
        close the connection)."""
        d = self._daemon
        try:
            while not sess.done.is_set():
                if not sess.started and sess.ended is None:
                    # begin lost the reservation (stop/shutdown/cap between reserve and
                    # begin): the hook normally delivered already — give it a beat; if it
                    # genuinely missed us (pre-registration race) retire EOF-only, no frame
                    # is ours to build (PRP CRITICAL #5/#6).
                    with d._lock:
                        live = d._native_owner_live_locked()
                    if not live and not sess.done.wait(0.05):
                        logger.debug(
                            "native session end missed the pump id=%s", sess.sid
                        )
                        try:
                            sess.pump.shutdown(None)
                        except Exception:
                            pass
                        sess.done.set()
                        break
                sess.step(d)
                if sess.done.is_set():
                    break
                d._native_offer_evt.wait(0.5)
        finally:
            sess.pump.wait(WRITE_CAP_S + 1.0)  # join BOTH pump threads, bounded
            self._drop(sess)
            logger.info("voice-typing native: owner session done id=%s", sess.sid)

    def _on_native_ended(self, state) -> None:
        """THE S6 teardown hook (ONE registration, at construction; fires exactly once per
        ended session, off-lock, AFTER recovery is final). Delivers `ended` through the
        session's pump — state.frame() VERBATIM, never rebuilt — as the LAST line, then
        EOF (pump.shutdown), and releases the session thread. Also the graceful-stop
        BACKSTOP for `finishing`: a fully-settled stop ends inside native_stop's own lock
        hold, so the DRAINING tick can lose the race — queue `finishing` here (same writer,
        FIFO: strictly before `ended`), exactly once via the shared flag."""
        with self._sessions_lock:
            sess = self._sessions.get(state.session_id)
        if sess is None:
            logger.debug(
                "native teardown: no live owner session id=%s", state.session_id
            )
            return
        sess.ended = state
        if state.reason in _STOP_REASONS and sess.listening_sent:
            with sess.lock:
                first = not sess.finishing_sent
                sess.finishing_sent = True
            if first:
                try:
                    sess.pump.send_event({"event": "finishing", "id": sess.sid})
                except (PumpClosed, FrameError):
                    pass  # lost transport: `ended` would not have gone out either
        try:
            sess.pump.shutdown(state.frame())  # CRITICAL #5: S6's frame, last, then EOF
        except Exception as exc:
            logger.warning("native teardown shutdown raised (%s)", type(exc).__name__)
        sess.done.set()

    def _native_on_command(self, sess: "_NativeSession", obj: dict) -> None:
        """Pump READER thread → session-thread inbox (never blocks on I/O; CRITICAL #8).
        Both events are set so the parked tick wakes at once; a stale set after close is
        harmless (step() finds nothing)."""
        try:
            sess.inbox.append(obj)
            sess.inbox_evt.set()
            ev = getattr(self._daemon, "_native_offer_evt", None)
            if ev is not None:
                ev.set()
        except Exception as exc:  # defensive: the pump turns a raise into REQUEST loss
            logger.warning("native on_command raised (%s)", type(exc).__name__)

    def _native_on_loss(self, sess: "_NativeSession", cause) -> None:
        """Pump loss callback (reader/writer/lease thread): route the sticky loss through
        the S5 funnel, token-fenced. Codes only — never a frame detail (CRITICAL #14).
        LossCause.REQUEST maps to 'delivery_failed', which is an END_REASONS code but NOT
        a _LOSS_REASONS loss — that end goes through the generic terminate funnel."""
        reason = cause.end_reason
        code = str(getattr(cause, "value", "io"))
        try:
            if reason in _LOSS_REASONS:
                self._daemon.native_lost(reason, code, token=sess.token)
            else:
                self._daemon.terminate_native(reason, cause=code, token=sess.token)
        except Exception as exc:
            logger.warning("native on_loss raised (%s)", type(exc).__name__)

    def _drop(self, sess: "_NativeSession") -> None:
        with self._sessions_lock:
            self._sessions.pop(sess.sid, None)

    def _retire_sessions(self, timeout: float = 3.0) -> None:
        """End every LIVE owner session as 'shutdown' and wait, bounded (ControlServer.stop).
        terminate_native is idempotent; already-done sessions are skipped; the S6 hook
        delivers each `ended` frame through its pump."""
        with self._sessions_lock:
            sessions = list(self._sessions.values())
        if not sessions:
            return
        deadline = time.monotonic() + timeout
        term = getattr(self._daemon, "terminate_native", None)
        for sess in sessions:
            if sess.done.is_set():
                continue
            if callable(term):
                try:
                    term("shutdown", cause="shutdown", token=sess.token)
                except Exception as exc:
                    logger.warning("native retire raised (%s)", type(exc).__name__)
            sess.done.wait(max(0.0, deadline - time.monotonic()))


def install_shutdown_signal_handlers(
    daemon: "VoiceTypingDaemon",
    *,
    signals: "tuple[int, ...] | None" = None,
) -> "Callable[[], None]":
    """Install SIGTERM/SIGINT handlers that request clean daemon shutdown (PRD §4.2/§4.9; P1.M4.T2.S2).

    systemd stop/restart sends SIGTERM (Python's default = immediate process death, NO Python
    cleanup -> the spawn-started model workers orphan + VRAM leaks). Ctrl-C sends SIGINT. Both
    route to the SAME clean path. The handler runs in the MAIN thread (CPython signal semantics)
    and therefore MUST NOT call recorder.abort() or recorder.shutdown() directly: abort() blocks
    on was_interrupted.wait(), set only by text() in the main thread -> deadlock (CPython #121649);
    shutdown() joins the very worker threads the main thread is still inside. Instead the handler
    spawns a daemon THREAD that calls daemon.request_shutdown() (abort OFF the main thread = safe);
    the handler returns at once. The spawned thread breaks text(); run() exits; main()'s finally
    calls daemon.shutdown() + ControlServer.stop() (T3.S1 wires; T2.S2 provides this fn).

    Must be called from the MAIN thread (signal.signal() requires it; raises ValueError otherwise).
    Returns a restore() callable that reinstalls the previous handlers (tests + clean uninstall).
    Idempotent-vs-reentry: a signal received while _shutdown is already set is ignored (no thread
    spam).
    """
    sigs = signals if signals is not None else (signal.SIGTERM, signal.SIGINT)
    previous: dict[int, Any] = {}

    def _handler(signum: int, frame: Any) -> None:
        # Runs in the MAIN thread. Do NOT call abort()/shutdown() here (deadlock, research §3).
        if daemon._shutdown.is_set():
            return  # already tearing down — ignore further signals
        logger.info("received signal %s; requesting clean shutdown", signum)
        threading.Thread(
            target=daemon.request_shutdown,
            name="voice-typing-signal-shutdown",
            daemon=True,
        ).start()

    for s in sigs:
        previous[s] = signal.signal(s, _handler)

    def restore() -> None:
        for s, prev in previous.items():
            signal.signal(s, prev)

    return restore


def _resolve_log_level(level_name: object) -> int:
    """Resolve a config log-level name to a logging int (INFO default; PRD §4.2 'DEBUG via config').

    `logging.getLevelName(name)` returns an int for a valid level name ("INFO"->20, "DEBUG"->10)
    but returns the STRING 'Level <name>' for an unknown one (it does NOT raise) -> the isinstance
    guard turns any typo/garbage into INFO. Mirrors VoiceTypingDaemon._configure_log_level's
    defensive posture (an invalid level is ignored, not crashed on). A non-str input (None, int)
    -> INFO.
    """
    if not isinstance(level_name, str):
        return logging.INFO
    level = logging.getLevelName(level_name.strip().upper())
    return level if isinstance(level, int) else logging.INFO


def _extract_mic_retry_error(message: str) -> str:
    """Pull <e> out of 'Microphone connection failed: <e>. Retrying...'.

    Returns <e> (or the whole message as a fallback). Keeps the periodic mic-retry summary
    actionable (bugfix Issue 2 / P1.M1.T2.S3): it names the most recent failure instead of
    just counting attempts. Strips the known prefix + suffix; falls back to the full message
    if the shape differs.
    """
    prefix = "Microphone connection failed: "
    suffix = ". Retrying..."
    text = message
    if text.startswith(prefix):
        text = text[len(prefix) :]
    if text.endswith(suffix):
        text = text[: -len(suffix)]
    return text


def _summarize_mic_retry(record: logging.LogRecord, count: int, message: str) -> None:
    """Rewrite a mic-retry LogRecord IN PLACE into a single WARNING summary (no traceback).

    Bugfix Issue 2 / P1.M1.T2.S3. CPython Formatter.format appends record.exc_text (a CACHE of
    the traceback) if truthy, so BOTH exc_info and exc_text must be cleared to fully strip the
    traceback. getMessage() is not cached, so rewriting record.msg + record.args changes the
    formatted text. Runs inside a logging.Filter (documented: 'the record may be modified
    in-place'), before callHandlers -> handler.emit -> Formatter.format.
    """
    record.levelno = logging.WARNING
    record.levelname = "WARNING"
    record.exc_info = None
    record.exc_text = None
    record.msg = (
        f"Microphone still unavailable after {count} retry attempts "
        f"(last error: {_extract_mic_retry_error(message)})"
    )
    record.args = ()


class MicRetryRateLimitFilter(logging.Filter):
    """Rate-limit RealtimeSTT's per-retry 'Microphone connection failed' ERROR+traceback spam.

    Bugfix Issue 2 / P1.M1.T2.S3. RealtimeSTT's AudioInputWorker retries the mic in an
    infinite ~3-second loop (core/audio_input_worker.py:162), logging a full traceback
    (exc_info=True) on EVERY attempt -> thousands of identical errors in journald (2822+
    observed on the live daemon). Attached to the 'realtimestt' logger via
    _install_mic_retry_rate_limiter (called from _setup_logging) so a SINGLE filter gates
    records in Logger.handle BEFORE callHandlers -> it suppresses BOTH the library's own
    console handler AND propagation to the root stderr/journald handler (CPython:
    Filterer.filter runs before callHandlers; RealtimeSTT leaves propagate=True).

    Behavior:
      - first occurrence (count==1): pass through unchanged (the full ERROR+traceback logs ONCE);
      - subsequent within `dedup_seconds` of the last emitted record, not on a summary tick:
        SUPPRESSED (return False);
      - on every `summary_every`-th occurrence OR once `dedup_seconds` elapsed since the last
        emitted record: rewrite the record in place to a WARNING summary WITHOUT a traceback
        ('Microphone still unavailable after N retry attempts (last error: <e>)'), pass through.

    This throttles the LOG line only — it does NOT stop the actual ~3s mic retry (that loop
    lives in the spawned worker thread). Match key: record.getMessage() contains
    'Microphone connection failed' (robust for f-string and %-style call sites). Non-matching
    records pass through untouched and do NOT increment the counter.
    """

    def __init__(self, dedup_seconds: float = 60.0, summary_every: int = 20) -> None:
        super().__init__()
        self.dedup_seconds = float(dedup_seconds)
        self.summary_every = max(1, int(summary_every))
        self._count = 0
        self._last_seen = (
            0.0  # time.monotonic() of the last EMITTED record; 0.0 == never
        )

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "Microphone connection failed" not in message:
            return True  # unrelated record — never touch it (counter stays clean)
        self._count += 1
        now = time.monotonic()
        if self._count == 1:
            self._last_seen = (
                now  # first ever: let the full ERROR + traceback through once
            )
            return True
        if (
            now - self._last_seen >= self.dedup_seconds
            or self._count % self.summary_every == 0
        ):
            _summarize_mic_retry(record, self._count, message)
            self._last_seen = now
            return True
        return False  # within the window and not a summary tick — drop the per-attempt spam


def _install_mic_retry_rate_limiter(logger_name: str = "realtimestt") -> None:
    """Attach the mic-retry rate-limit filter to the named logger, IDEMPOTENTLY.

    Bugfix Issue 2 / P1.M1.T2.S3. Removes any already-attached MicRetryRateLimitFilter first,
    so repeated _setup_logging calls (main() may invoke it on the config-load-fail fallback
    path AND the normal path) never double-register. CPython addFilter/removeFilter are NOT
    lock-protected and use __eq__ (distinct instances both register), so this reset-then-add
    is the safe pattern; it is called once per _setup_logging from the MAIN thread (never
    concurrently). A fresh instance also resets the dedup counter, so re-calling _setup_logging
    cannot leave stale state from a prior run.
    """
    target = logging.getLogger(logger_name)
    for existing in [
        f for f in target.filters if isinstance(f, MicRetryRateLimitFilter)
    ]:
        target.removeFilter(existing)
    target.addFilter(MicRetryRateLimitFilter())


def _setup_logging(level_name: object) -> None:
    """Configure stderr logging at the resolved level (PRD §4.2; P1.M4.T3.S1).

    Closes the gap VoiceTypingDaemon._configure_log_level deliberately left open: that fn sets
    ONLY the 'voice_typing' namespace logger LEVEL (no handler) -> without this, records pass the
    logger gate but have nowhere to emit (silent daemon). logging.basicConfig is IDEMPOTENT: a
    no-op if the root logger already has a handler (e.g. under pytest caplog -> tests keep using
    caplog, the desired non-intrusive behavior); in a fresh process (systemd, console script,
    `python -m`) it installs a single StreamHandler on stderr (journald captures unit stderr) at
    the resolved level. The SAME cfg.log.level is read by run()'s _configure_log_level -> root
    handler + namespace logger agree, so 'DEBUG' actually shows debug records (not just passes the
    namespace gate).

    Also attaches (idempotently) a MicRetryRateLimitFilter to the 'realtimestt' logger so the
    library's per-~3s 'Microphone connection failed' ERROR+traceback spam logs once then degrades
    to periodic WARNING summaries (bugfix Issue 2 / P1.M1.T2.S3).
    """
    logging.basicConfig(
        stream=sys.stderr,
        level=_resolve_log_level(level_name),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # bugfix Issue 2 / P1.M1.T2.S3: rate-limit RealtimeSTT's per-retry mic traceback spam.
    _install_mic_retry_rate_limiter("realtimestt")


def main() -> int:
    """Daemon process entry point: logging + config + daemon/server + signals + run + teardown.

    (PRD §4.2/§4.9; P1.M4.T3.S1.) Wires together the components built by every prior subtask into
    the single sanctioned lifecycle. Guarded by `if __name__ == "__main__": sys.exit(main())`
    (RealtimeSTT uses spawn-started multiprocessing workers that re-import __main__ -> ALL heavy
    work must live in main(), never at module top; the guard + this invariant keep spawn children
    clean).

    Lifecycle (the teardown order is the P1.M4.T2.S2 contract):
      cfg = VoiceTypingConfig.load(); _setup_logging(cfg.log.level)
      Feedback(cfg.feedback) -> VoiceTypingDaemon(cfg, fb) -> ControlServer(d, on_quit=d.shutdown)
      srv.start(); restore = install_shutdown_signal_handlers(d);   (both main-thread)
      try: d.run()                                            # BLOCKS until quit/signal
      finally: restore(); d.shutdown(); srv.stop()            # idempotent; srv.stop main-thread only
      return 0
    Returns 0 on clean shutdown, 1 on a fatal error (config/recorder/server init) so systemd
    Restart=on-failure restarts the unit. NEVER raises (all fatal paths caught + logged).
    """
    # 1. Config first (needed for the logging level). A load failure is fatal + unrecoverable;
    #    set up a fallback stderr INFO handler so the traceback is visible (logging may not yet
    #    be configured).
    try:
        cfg = VoiceTypingConfig.load()
    except (TypeError, ValueError) as exc:
        # A user config error (unknown key/table, wrong type, malformed TOML — TOMLDecodeError
        # is a ValueError): ONE friendly, actionable line — no traceback in the journal
        # (BUG-005). Still fatal (return 1) so Restart=on-failure keeps its contract.
        _setup_logging("INFO")
        logger.error("failed to load config: %s", exc)
        return 1
    except Exception:
        _setup_logging("INFO")
        logger.exception("failed to load config; exiting")
        return 1
    # 2. Logging to stderr (journald) at cfg.log.level (PRD §4.2). Closes the gap above.
    _setup_logging(cfg.log.level)
    logger.info("voice-typing daemon starting (pid=%s)", os.getpid())

    daemon = None  # type: VoiceTypingDaemon | None
    server = None  # type: ControlServer | None
    restore = None  # type: Callable[[], None] | None
    try:
        # Lazy import: keeps the module-top change to just `import sys`, and stays monkeypatchable
        # (tests patch voice_typing.feedback.Feedback; `from X import Y` resolves the live attr).
        from voice_typing.feedback import Feedback

        feedback = Feedback(cfg.feedback)
        # One LatencyLog shared by _load_host()'s build_recorder (recorder on_vad_stop/partial callbacks) and the
        # daemon's on_final.finalize_utterance. (bugfix Issue 3 CPU-fallback now lives in the recorder-host child — P1.M2.T1.S1
        # lazy load — so main() no longer retries here; construction is fast and model-free.)
        latency = LatencyLog()
        daemon = VoiceTypingDaemon(
            cfg, feedback, latency=latency
        )  # FAST — no models loaded (lazy, §4.2bis)
        # quit path: ControlServer._dispatch("quit") -> request_shutdown() (blocks until text()
        #   returns) -> on_quit=daemon.shutdown() -> recorder.shutdown() (release VRAM).
        server = ControlServer(daemon, on_quit=daemon.shutdown)
        # SIGTERM/SIGINT -> a spawned daemon thread calls daemon.request_shutdown() (NOT abort()
        #   from the handler — that deadlocks; T2.S2). Returns restore() reinstating prior handlers.
        restore = install_shutdown_signal_handlers(daemon)
        server.start()
        daemon.run()  # BLOCKS until quit/signal; starts NOT-LISTENING (PRD §4.9; no hot-mic).
    except Exception:
        logger.exception("fatal error during daemon lifecycle; exiting")
        return 1
    finally:
        # Teardown order (P1.M4.T2.S2 contract): stop diverting signals -> release GPU workers ->
        # close the control socket. Each step is NULL-SAFE + best-effort (a failure here must not
        # mask the original reason). server.stop() runs ONLY here (main thread): it joins the
        # accept thread, and on_quit runs on a worker OF that thread -> calling server.stop() from
        # on_quit would self-join.
        if restore is not None:
            try:
                restore()
            except Exception:
                logger.exception("signal handler restore failed (ignored)")
        if daemon is not None:
            try:
                daemon.shutdown()  # idempotent: no-op if on_quit (quit path) already shut recorder.
            except Exception:
                logger.exception("daemon.shutdown() failed during teardown (ignored)")
        if server is not None:
            try:
                server.stop()  # close socket + unlink + join accept thread (main thread only).
            except Exception:
                logger.exception(
                    "ControlServer.stop() failed during teardown (ignored)"
                )
    return 0


if __name__ == "__main__":
    # The guard RealtimeSTT's spawn-based multiprocessing requires (re-import of __main__ in
    # children skips this body). sys.exit propagates main()'s exit code to systemd (Restart=on-
    # failure).
    sys.exit(main())

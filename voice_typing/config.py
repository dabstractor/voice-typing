"""voice-typing configuration: dataclasses + stdlib tomllib loader (PRD §4.5).

Loads user config from TOML into nested dataclasses. The schema and every default
below mirror config.toml (P1.M2.T1.S2) and PRD §4.5 EXACTLY — they are the single
source of truth for runtime tuning.

SEARCH ORDER (PRD §4.5), implemented by VoiceTypingConfig.load(path=None):
  1. $XDG_CONFIG_HOME/voice-typing/config.toml   (XDG_CONFIG_HOME unset/empty → ~/.config/...)
  2. <repo>/config.toml                          (module-relative; parent dir of voice_typing/)
  3. built-in dataclass defaults                 (no candidate found → VoiceTypingConfig())
The FIRST existing file wins. An explicit `path=` disables the search and loads
that one file (used by tests and a future --config flag).

THIS MODULE IS PURE DATA + A LOADER (stdlib only: os, pathlib, dataclasses,
tomllib). It must NOT import cuda_check / ctranslate2 / torch / realtimestt —
config must load in CPU-only and test contexts. The `device="cuda"` default is the
user's DESIRED setting; whether CUDA is actually available is decided at daemon
startup by voice_typing.cuda_check.resolve_device_and_models() (P1.M1.T2.S2),
which the daemon (P1.M4.T1.S1) APPLIES as an override on the loaded config
(e.g. `cfg.asr.device = "cpu"`). `compute_type` IS a config field
(AsrConfig.compute_type, default "float16" — cuda_check applies it on the CUDA
path per §4.4; do not remove it here).

state_file LAZY RESOLUTION: FeedbackConfig.state_file defaults to "" (empty).
Its effective path ($XDG_RUNTIME_DIR/voice-typing/state.json when empty) is
resolved lazily by FeedbackConfig.resolved_state_file() — NOT at load time —
because XDG_RUNTIME_DIR is unset outside real login sessions (cron, tests,
non-interactive shells). feedback.py (P1.M3.T2.S1) calls resolved_state_file()
at write time; if state_file is empty AND XDG_RUNTIME_DIR is unset it raises
RuntimeError (no safe default — fail clearly rather than write to a wrong path).

CONSUMERS: textproc.clean(cfg.filter) (P1.M2.T2.S1), typing_backends (cfg.output)
(P1.M3.T1.S1), feedback (cfg.feedback) (P1.M3.T2.S1), daemon (whole cfg + the
cuda_check override) (P1.M4.T1.S1).
"""
from __future__ import annotations

import os
import tomllib
import math
import warnings
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Mapping


# ---------------------------------------------------------------------------
# Sub-config dataclasses (PRD §4.5 — defaults mirror config.toml EXACTLY)
# ---------------------------------------------------------------------------

# BUG-004 part 4 (P1.M2.T1.S3): version-sourced static vocabularies for the two
# free-form [asr] enums. PURE tables — no faster_whisper/ctranslate2 import, no
# network/model/device probing at config load (test-pinned via sys.modules).
# BUMP BOTH TABLES when uv.lock bumps the pins (the versions are cited below).
_CT2_COMPUTE_TYPES: frozenset[str] = frozenset(
    {
        # CTranslate2 4.8.1 docs/quantization.md ("Quantize a model" table):
        "default",
        "auto",
        "int8",
        "int8_float32",
        "int8_float16",
        "int8_bfloat16",
        "int16",
        "float16",
        "float32",
        "bfloat16",
        # + the runtime parser alias `float` — accepted by str_to_compute_type in
        # CTranslate2 4.8.1 src/types.cc but OMITTED by the docs.
        "float",
    }
)
_FW_LANGUAGE_CODES: frozenset[str] = frozenset(
    {
        # faster-whisper 1.2.1 faster_whisper/tokenizer.py `_LANGUAGE_CODES`, copied
        # VERBATIM (the multilingual set — NOT ISO-639-1-only; `yue` is here).
        "af", "am", "ar", "as", "az", "ba", "be", "bg", "bn", "bo",
        "br", "bs", "ca", "cs", "cy", "da", "de", "el", "en", "es",
        "et", "eu", "fa", "fi", "fo", "fr", "gl", "gu", "ha", "haw",
        "he", "hi", "hr", "ht", "hu", "hy", "id", "is", "it", "ja",
        "jw", "ka", "kk", "km", "kn", "ko", "la", "lb", "ln", "lo",
        "lt", "lv", "mg", "mi", "mk", "ml", "mn", "mr", "ms", "mt",
        "my", "ne", "nl", "nn", "no", "oc", "pa", "pl", "ps", "pt",
        "ro", "ru", "sa", "sd", "si", "sk", "sl", "sn", "so", "sq",
        "sr", "su", "sv", "sw", "ta", "te", "tg", "th", "tk", "tl",
        "tr", "tt", "uk", "ur", "uz", "vi", "yi", "yo", "zh", "yue",
    }
)

@dataclass
class AsrConfig:
    """[asr] — ASR model + device settings. `device` may be overridden by cuda_check."""

    lite_model: str = "small.en"            # Rev 2 single-mode: THE model — loads once and is
                                          # used for both partials + finals (the old two-model
                                          # pair is gone; PRD §4.2quater collapse)
    language: str = "en"  # faster-whisper 1.2.1 language code (see _FW_LANGUAGE_CODES —
                          # the multilingual set incl. `yue`) or "" for auto-detection
                          # (prompt_engine forwards `language or None`). Load-time validated:
                          # anything else raises a field-named ValueError (BUG-004 part 4).
    device: str = "cuda"  # "cuda" | "cpu" (daemon may override via cuda_check at startup)
    compute_type: str = "float16"  # ctranslate2 compute type on the CUDA path — one of
                                   # _CT2_COMPUTE_TYPES (CTranslate2 4.8.1 docs set + the
                                   # `float` parser alias); load-time validated (BUG-004
                                   # part 4). "float16" =
                                   # Ampere+ native (~2x faster decode than float32 — the
                                   # measured difference between usable and laggy live partials
                                   # on large models). "float32" = legacy cards without usable
                                   # fp16 (e.g. Maxwell 940MX). IGNORED when device="cpu" or on
                                   # the no-CUDA fallback (always int8 there).
    post_speech_silence_duration: float = 0.6  # VAD: finalize after this much silence (seconds)
    lite_post_speech_silence_duration: float = 0.8  # PRD §4.2quater: the endpointer only delays
                                               # COMMIT under streaming (words are already typed
                                               # live) — 0.8 halves mid-thought cuts for +0.3 s
                                               # commit latency. 0.5 = razor-snappy;
                                               # 1.0 = near-zero cuts.
    context_prompt: bool = True                # PRD §4.2quater: condition every decode on the
                                             # rolling committed context (back to the last
                                             # sentence boundary, ~200-token cap)
    realtime_processing_pause: float = 0.15    # partials cadence (seconds)
    auto_stop_idle_seconds: float = 30.0       # auto-disarm after this many seconds of no recognized
                                               # speech (partials reset the clock); 0 disables
    auto_unload_idle_seconds: float = 1800.0   # PRD §4.2bis: after this many seconds DISARMED with
                                               # models loaded, tear down the recorder to free VRAM
                                               # (~0); the clock starts on disarm and resets on arm.
                                               # 0 disables (models stay resident until quit)
    graceful_stop: bool = False       # stop = IMMEDIATE disarm (mic off now; the racing final
                                       # is dropped, the tail stays typed as-is). The old drain
                                       # (wait up to ~5 s for the in-flight final) is opt-in
                                       # (2026-10: "all the way, no exceptions")

    def __post_init__(self) -> None:
        """Validate field types at construction (bugfix Issue 4 / PRD §4.5 robustness).

        dataclasses do NOT enforce annotations at runtime, so a wrong-typed TOML value (e.g.
        auto_stop_idle_seconds = "thirty") loaded via from_toml(**section) would pass silently and
        break the feature at runtime — _maybe_auto_stop's `time.monotonic() - ts < threshold` raises
        TypeError, which the _idle_watchdog swallows, so auto-stop silently dies. This raises
        TypeError at LOAD time (construction = when from_toml calls AsrConfig(**section); before
        models load, before systemd loops), mirroring the existing unknown-key rejection (also
        TypeError). bool is rejected even for numeric fields: bool is an int subclass in Python but
        is not a valid config value here.

        BUG-004 / P1.M2.T1.S2 — the uniform duration contract: ALL FIVE durations take an int or
        float (bool excluded), FINITE and NONNEGATIVE, with NO upper bound; zero is valid (0
        disables the idle clocks). Wrong type → field-named TypeError (the loop above); bad value
        → field-named ValueError (the loop below). Finiteness is INT-AWARE — an int is finite by
        definition, so a very large TOML integer loads (never math.isfinite on an int, which would
        raise OverflowError).
        """
        # Numeric fields: accept int or float, reject bool (int subclass) + everything else.
        for _name in (
            "post_speech_silence_duration",
            "lite_post_speech_silence_duration",
            "realtime_processing_pause",
            "auto_stop_idle_seconds",
            "auto_unload_idle_seconds",
        ):
            _v = getattr(self, _name)
            if isinstance(_v, bool) or not isinstance(_v, (int, float)):
                raise TypeError(
                    f"[asr] {_name} expects a number (int or float), "
                    f"got {type(_v).__name__}: {_v!r}"
                )
        # Duration RANGE validation (BUG-004 / P1.M2.T1.S2 — consolidates BUG-007's two-field guard):
        # ALL FIVE durations are SECONDS fed deep into the runtime (the endpointer, RealtimeSTT's
        # processing pause, the idle clocks). A correct TYPE with an invalid VALUE is poisonous far
        # from the config mistake: nan makes every idle comparison false-y (_maybe_auto_stop disarms
        # on its first tick), a negative pause goes to RealtimeSTT's sleep, inf never fires.
        # ValueError (TYPE is correct, VALUE is not — the asr.device precedent). NO upper bound (an
        # intentionally long gate/idle is legitimate); zero is valid (0 disables the idle clocks).
        # INT-AWARE finiteness: an int is finite BY DEFINITION — calling math.isfinite on a very
        # large TOML integer would raise OverflowError (int too large to convert to float), so
        # isfinite runs ONLY on floats. The type loop above guarantees int|float with bool excluded.
        for _name in (
            "post_speech_silence_duration",
            "lite_post_speech_silence_duration",
            "realtime_processing_pause",
            "auto_stop_idle_seconds",
            "auto_unload_idle_seconds",
        ):
            _v = getattr(self, _name)
            if (isinstance(_v, float) and not math.isfinite(_v)) or _v < 0:
                raise ValueError(
                    f"[asr] {_name} must be a finite nonnegative number of seconds, got {_v!r}"
                )
        # String fields: must be str.
        for _name in ("lite_model", "language", "device", "compute_type"):
            _v = getattr(self, _name)
            if not isinstance(_v, str):
                raise TypeError(
                    f"[asr] {_name} expects str, got {type(_v).__name__}: {_v!r}"
                )
        # Bool fields: must be genuine bools. Same int/bool asymmetry as the numeric guard
        # above, mirrored: the numerics REJECT bool (bool is an int subclass); the bools REJECT
        # int (a bare `context_prompt = 1` in config.toml is a typo, not a flag). Raises
        # TypeError at LOAD time instead of silently flipping the feature off.
        if not isinstance(self.context_prompt, bool):
            raise TypeError(
                f"[asr] context_prompt expects bool, got "
                f"{type(self.context_prompt).__name__}: {self.context_prompt!r}"
            )
        # graceful_stop likewise (BUG-007): a quoted TOML boolean ("false") parses as a
        # non-empty str — TRUTHY — and would silently INVERT the written intent (the
        # immediate-stop default would become the opt-in drain).
        if not isinstance(self.graceful_stop, bool):
            raise TypeError(
                f"[asr] graceful_stop expects bool, got "
                f"{type(self.graceful_stop).__name__}: {self.graceful_stop!r}"
            )
        # device VALUE validation (VT-005): only "cuda" | "cpu" are valid. A typo such as
        # device="cud" or device="gpu" is a valid str so it passed the type guard above, but it
        # would then flow into _resolve_device_config -> AudioToTextRecorder(device=…) and fail
        # noisily at construction (force-CPU retry) FAR from the config mistake. Reject it here at
        # load time with a clear ValueError, mirroring the fast-fail posture for bad types.
        # (cuda_check already auto-falls-back from "cuda" when no GPU is visible, so no "auto"
        # sentinel is needed.) ValueError (not TypeError): the TYPE is correct, the VALUE is not.
        if self.device not in ("cuda", "cpu"):
            raise ValueError(
                f'[asr] device must be "cuda" or "cpu", got {self.device!r}'
            )
        # BUG-004 part 4 (P1.M2.T1.S3): VALUE validation for the two free-form [asr]
        # enums — LAST in __post_init__ (after the device check, after both TypeError
        # guards: the TYPE is correct by here, so these are pure VALUE errors). A typo
        # such as compute_type="float8" or language="zzz" used to sail through and fail
        # at FIRST ARM inside faster-whisper/CTranslate2 — far from the config mistake.
        # Vocabulary comes from the STATIC version-pinned tables above (never an eager
        # ASR import, network, device, or model-capability probe). No trimming, no
        # case-folding, no aliases: "" is the ONLY auto-detection spelling for language
        # (prompt_engine forwards `language or None`); "auto" as a language is REJECTED.
        # Model-name/language combinations and hardware capability stay out of scope
        # (cuda_check's CPU int8 fallback is untouched — compute_type is only consulted
        # on the CUDA path).
        if self.compute_type not in _CT2_COMPUTE_TYPES:
            raise ValueError(
                f"[asr] compute_type must be a CTranslate2 4.8.1 compute type "
                f"(e.g. float16, int8, auto, float), got {self.compute_type!r}"
            )
        if self.language != "" and self.language not in _FW_LANGUAGE_CODES:
            raise ValueError(
                f"[asr] language must be a faster-whisper 1.2.1 language code "
                f"(e.g. en, de, yue) or \"\" for auto-detection, got {self.language!r}"
            )


@dataclass
class OutputConfig:
    """[output] — system-wide keyboard injection and dictation behavior."""

    backend: str = "wtype"     # "wtype" | "ydotool" | "null" (types nothing) | "auto" (the
                               # FOCUS ROUTER — EXPLICIT, non-recommended opt-in); legacy
                               # "tmux" loads as "ydotool" (compatibility alias, NO tmux ops)
    append_space: bool = True  # daemon appends one trailing space to each final
    streaming: bool = True     # PRD §4.2quater: type stabilized partials live + revise in place;
                               # false = append-only finals (rollback hatch)
    stream_chunks: str = "char"  # live-stream flush granularity (ONLY when streaming=true):
                               # "word" = hold each partial's delta until the next non-word
                               # char, then type the whole word-chunk at once (\W-to-\W — text
                               # lands word-by-word, never letter-by-letter); "char" = legacy
                               # behavior (every delta types as soon as it arrives).
    delivery: str = "stream-edit"  # The ONLY accepted value (PRD §4.5: the keyboard-delivery
                               # default; native editor sessions do not use this selector).
                               # "bulk-text" — the Rev 4 §4.2sexies paste-as-policy lab — is
                               # RETIRED and rejected at load with migration guidance:
                               # remove the key (default "stream-edit") or set
                               # delivery = "stream-edit".
    tmux_pane_seed: bool = False  # OPT-IN (PRD §4.8.1 A: ordinary starts never read terminal
                                  # output): with backend="auto", seed the ASR prompt from the
                                  # focused tmux pane's text before the caret. OFF by default;
                                  # requires backend="auto" (cross-field rule below).

    def __post_init__(self) -> None:
        # backend VALUE validation (bugfix Issue 3 / VT-005 precedent): only "wtype" | "ydotool" |
        # "null" are valid. A typo such as backend="wtyp" is a valid str, but it would otherwise flow
        # into typing_backends.make_backend() -> VoiceTypingDaemon.__init__() and raise there — under
        # systemd that is a Restart=on-failure crash-loop discoverable only via journalctl. Reject it
        # here at load time with a clear ValueError (the TYPE is correct, the VALUE is not — mirrors
        # AsrConfig's device validation). make_backend() retains its own ValueError as a defensive
        # second gate.
        # Legacy "tmux" (the 2026-11-27 tmux-first experiment) loads as "ydotool" for
        # compatibility — PRD "Current output scope": output.backend selects only a
        # low-level keyboard injector; the legacy alias performs NO tmux operations
        # (bugfix BUG-001). The explicit focus router ("auto") remains available as an
        # opt-in value.
        if self.backend == "tmux":
            self.backend = "ydotool"
        if self.backend not in ("wtype", "ydotool", "null", "auto"):
            raise ValueError(
                f'[output] backend must be "wtype", "ydotool", "auto" or "null", got {self.backend!r}'
            )
        # streaming must be a genuine bool (rejects int — `streaming = 1` is a typo, not a
        # flag; mirrors the AsrConfig.context_prompt guard).
        if not isinstance(self.streaming, bool):
            raise TypeError(
                f"[output] streaming expects bool, got "
                f"{type(self.streaming).__name__}: {self.streaming!r}"
            )
        # append_space likewise (BUG-007) — mirrors the streaming guard: a quoted TOML
        # boolean ("false") is a truthy str and would silently invert the written intent.
        if not isinstance(self.append_space, bool):
            raise TypeError(
                f"[output] append_space expects bool, got "
                f"{type(self.append_space).__name__}: {self.append_space!r}"
            )
        # stream_chunks VALUE validation (same typo class as backend/delivery):
        # only "char" | "word" are valid.
        if not isinstance(self.stream_chunks, str):
            raise TypeError(
                f"[output] stream_chunks expects str, got "
                f"{type(self.stream_chunks).__name__}: {self.stream_chunks!r}"
            )
        if self.stream_chunks not in ("char", "word"):
            raise ValueError(
                f'[output] stream_chunks must be "char" or "word", got {self.stream_chunks!r}'
            )
        # delivery VALUE validation (backend / VT-005 precedent): the only accepted value is
        # "stream-edit" (or the key omitted — the default). "bulk-text" is a RETIRED lab
        # experiment (PRD §4.2sexies, superseded): it gets its own actionable migration error
        # rather than the generic unknown-value message, so a stale operator config fails fast
        # AT LOAD — before any daemon arming or backend construction — with both remedies. Any
        # OTHER unknown string stays a plain ValueError (the typo class: "Bulk-Text", "bulk",
        # "paste", …).
        if not isinstance(self.delivery, str):
            raise TypeError(
                f"[output] delivery expects str, got "
                f"{type(self.delivery).__name__}: {self.delivery!r}"
            )
        if self.delivery == "bulk-text":
            raise ValueError(
                'output.delivery="bulk-text" is retired: remove the key (default '
                '"stream-edit") or set delivery = "stream-edit"'
            )
        if self.delivery != "stream-edit":
            raise ValueError(
                f'[output] delivery must be "stream-edit", got {self.delivery!r}'
            )
        # tmux_pane_seed must be a genuine bool (BUG-007 quoted-"false" class: a quoted TOML
        # boolean parses as a truthy str and would silently invert the written intent).
        if not isinstance(self.tmux_pane_seed, bool):
            raise TypeError(
                f"[output] tmux_pane_seed expects bool, got "
                f"{type(self.tmux_pane_seed).__name__}: {self.tmux_pane_seed!r}"
            )
        # … and it is only meaningful with the explicit focus router: the daemon arms the
        # pane-seed probe ONLY for backend="auto" (the seed gate S2 wires to this key), so
        # true with any other backend would be silently meaningless — reject the combination
        # at load with an actionable cross-field error (VT-005/BUG-007 posture). This runs
        # AFTER the backend normalization above, so legacy "tmux" is already "ydotool" here:
        # the alias can never arm the router-only seed (intentional — the legacy alias
        # promises NO tmux operations).
        if self.tmux_pane_seed and self.backend != "auto":
            raise ValueError(
                f'[output] tmux_pane_seed=true requires backend = "auto" (the focus router), '
                f"got backend={self.backend!r}"
            )


@dataclass
class CancelConfig:
    """[cancel] — Rev 2 Backspace-cancel of the last committed utterance (PRD §4.2quater).

    While dictation is armed, Alt+Super+Backspace erases the last committed utterance
    (types Backspaces to undo it) instead of typing a literal Backspace. `on_backspace`
    enables the gesture; `devices` optionally pins the keyboard device node(s) to watch
    (e.g. ["/dev/input/event3"]) — an empty list means auto-detect (P1.M2.T7.S2 owns the
    enumeration).
    """

    on_backspace: bool = True  # Alt+Super+Backspace erases the last committed utterance
    keypress_action: str = "disarm"  # user keypress while armed (2026-10 user decision):
                                     # "disarm" = halt dictation ENTIRELY (mic off, no late
                                     # keystrokes, re-arm with the hotkey) | "freeze" = legacy
                                     # per-utterance freeze (typing resumes at the boundary)
    # default_factory: each CancelConfig gets its OWN list (mutable-default guard,
    # mirroring FilterConfig.blocklist). Empty list = auto-detect the keyboard device(s).
    devices: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Validate field types at construction (PRD §4.5 robustness; mirrors the other sections).

        on_backspace must be a genuine bool (int rejected — the same asymmetry as everywhere
        else: numeric fields reject bool, bool fields reject int). devices must be a list of
        str (FilterConfig.blocklist guard style): a wrong-typed value would otherwise only
        crash at RUNTIME when the cancel listener opens/grabs the device — under systemd,
        far from the config mistake. TypeError at LOAD time keeps the fail-fast posture.
        """
        if not isinstance(self.on_backspace, bool):
            raise TypeError(
                f"[cancel] on_backspace expects bool, got "
                f"{type(self.on_backspace).__name__}: {self.on_backspace!r}"
            )
        if self.keypress_action not in ("disarm", "freeze"):
            # validation Issue 5 (2026-11-29): ValueError, not TypeError — the TYPE is
            # correct, the VALUE is not (the asr.device / output.backend precedent; the
            # module's own comment at asr.device states the rule and README documents it).
            raise ValueError(
                f"[cancel] keypress_action expects 'disarm' or 'freeze', got "
                f"{self.keypress_action!r}"
            )
        if not isinstance(self.devices, list) or not all(
            isinstance(_d, str) for _d in self.devices
        ):
            raise TypeError(
                f"[cancel] devices expects a list of str, got "
                f"{type(self.devices).__name__}: {self.devices!r}"
            )


@dataclass
class AudioConfig:
    """[audio] — media ducking while listening (PRD §4.2quinquies).

    Defaults to duck_mode="mpris" (P1.M2.T4 — the ducker landed; this IS that round): MPRIS
    players pause at arm, and at disarm we resume ONLY what WE paused (still paused) — user
    sovereignty. "off" is byte-identical to pre-D1 behavior (no audio subprocess is ever
    spawned).
    """

    duck_mode: str = "mpris"      # "mpris" (pause players at arm) | "volume" (duck sink) | "off"
    duck_volume_pct: int = 15     # target sink volume % for the "volume" tier (wpctl)

    def __post_init__(self) -> None:
        """Validate at construction = load time (mirrors CancelConfig's guards)."""
        if self.duck_mode not in ("off", "mpris", "volume"):
            # validation Issue 5 (2026-11-29): ValueError, not TypeError — the TYPE is
            # correct, the VALUE is not (the duck_volume_pct range check below and the
            # asr.device precedent both follow the same rule).
            raise ValueError(
                f"[audio] duck_mode expects 'off', 'mpris', or 'volume', got "
                f"{self.duck_mode!r}"
            )
        if isinstance(self.duck_volume_pct, bool) or not isinstance(self.duck_volume_pct, int):
            raise TypeError(
                f"[audio] duck_volume_pct expects int, got "
                f"{type(self.duck_volume_pct).__name__}: {self.duck_volume_pct!r}"
            )
        # RANGE validation (BUG-007 / P1.M2.T2.S2): the CONFIGURED duck target is a percentage
        # 0..100. ValueError for a correct TYPE with an invalid VALUE (the asr.device precedent).
        # This validates the config value ONLY — the ducker's live sink snapshot/restore is
        # compare-before-restore by design and is NEVER clamped (architecture/core.md).
        if not 0 <= self.duck_volume_pct <= 100:
            raise ValueError(
                f"[audio] duck_volume_pct must be an integer percentage 0..100, "
                f"got {self.duck_volume_pct}"
            )


@dataclass
class FeedbackConfig:
    """[feedback] — state file + Hyprland notification settings."""

    state_file: str = ""       # "" → resolved lazily to $XDG_RUNTIME_DIR/voice-typing/state.json
    hypr_notify: bool = True   # hyprctl notify one-liner for start/final/stop
    notify_ms: int = 2500      # hyprctl notify duration (ms)
    notify_on_final: bool = True  # also pop a hyprctl popup per final ("✔ <text>")? The text is
                                  # already typed into the focused window, so this popup is
                                  # status line, so this is redundant for most setups — set False to
                                  # keep only the brief Recording / Recording Stopped toasts.
                                  # hypr_notify=False still wins (suppresses ALL popups).

    def __post_init__(self) -> None:
        """Validate notify_ms and the two bool flags (bugfix Issue 4 / PRD §4.5 robustness).

        notify_ms is the only runtime-numeric FeedbackConfig field. tomllib parses a bare `2500` as
        int (correct); `2500.0` parses as float and `true`/`"2500"` as bool/str. Reject all but a
        genuine int (and reject bool, an int subclass) at load time, mirroring AsrConfig.__post_init__
        and the unknown-key TypeError. hypr_notify / notify_on_final are validated as GENUINE bools
        (BUG-007): a quoted TOML "false" parses as str and is truthy — it would silently INVERT the
        written intent (toasts still pop), so it is rejected at load like every sibling bool key.
        state_file must be a str (BUG-004): a number/bool/array is rejected at LOAD with a
        field-named TypeError — '' still resolves lazily to $XDG_RUNTIME_DIR/voice-typing/state.json
        and nonempty strings are returned verbatim (no existence/absolute-path tightening).
        """
        # BUG-004: isinstance(str), NOT a truthiness check — "" is VALID (lazy XDG) while
        # 0/False/[] are falsey NON-STRINGS a truthiness check would wave through, and a
        # truthy non-string only detonated at the FIRST STATE WRITE (TypeError: 'int' object
        # is not callable) far from the config mistake. Fail at load, naming the field.
        if not isinstance(self.state_file, str):
            raise TypeError(
                f"[feedback] state_file expects str, got "
                f"{type(self.state_file).__name__}: {self.state_file!r}"
            )
        _v = self.notify_ms
        if isinstance(_v, bool) or not isinstance(_v, int):
            raise TypeError(
                f"[feedback] notify_ms expects int, got {type(_v).__name__}: {_v!r}"
            )
        # RANGE validation (BUG-007 / P1.M2.T2.S2): milliseconds passed to `hyprctl notify`.
        # Nonnegative; zero is a valid "no duration". ValueError for a correct TYPE with an
        # invalid VALUE (the asr.device precedent). Sits AFTER the type guard so a wrong type
        # still raises the TypeError above.
        if _v < 0:
            raise ValueError(
                f"[feedback] notify_ms must be a nonnegative integer number of milliseconds, got {_v}"
            )
        # The two bool flags must be genuine bools (BUG-007) — mirrors the
        # AsrConfig.context_prompt / OutputConfig.streaming guards: a quoted TOML
        # boolean ("false") is a truthy str, so it would silently invert the written
        # intent (toasts still pop) instead of disabling them.
        if not isinstance(self.hypr_notify, bool):
            raise TypeError(
                f"[feedback] hypr_notify expects bool, got "
                f"{type(self.hypr_notify).__name__}: {self.hypr_notify!r}"
            )
        if not isinstance(self.notify_on_final, bool):
            raise TypeError(
                f"[feedback] notify_on_final expects bool, got "
                f"{type(self.notify_on_final).__name__}: {self.notify_on_final!r}"
            )

    def resolved_state_file(self) -> str:
        """Return the effective state-file path (lazy XDG_RUNTIME_DIR resolution).

        Non-empty state_file → returned verbatim. Empty →
        $XDG_RUNTIME_DIR/voice-typing/state.json. Raises RuntimeError if empty
        AND XDG_RUNTIME_DIR is unset/empty (no safe default — fail clearly).
        """
        if self.state_file:
            return self.state_file
        xdg_runtime = os.environ.get("XDG_RUNTIME_DIR", "").strip()
        if not xdg_runtime:
            raise RuntimeError(
                "feedback.state_file is empty and XDG_RUNTIME_DIR is not set; "
                "cannot determine the state-file path. Set state_file in config "
                "or run under a session that exports XDG_RUNTIME_DIR (systemd "
                "user sessions set it)."
            )
        return os.path.join(xdg_runtime, "voice-typing", "state.json")


@dataclass
class FilterConfig:
    """[filter] — post-recognition text filter. Consumed by textproc.clean()."""

    min_chars: int = 2
    # default_factory: each FilterConfig gets its OWN list (mutable-default guard).
    # Stored VERBATIM; textproc lowercases + strips trailing punctuation at compare
    # time (PRD §4.7). Defaults are already lowercase per §4.5.
    blocklist: list[str] = field(
        default_factory=lambda: [
            "thank you.",
            "thanks for watching.",
            "bye.",
            "thank you for watching",
        ]
        # NOTE (VT-006): the bare "you" entry was REMOVED from the defaults. "you" is a common
        # English word a user frequently wants to type as a standalone utterance, and the
        # blocklist matches on the punctuation/case-normalized form (textproc.clean), so it
        # silently dropped dictating the single word "you" with no feedback. The blocklist's
        # purpose is suppressing Whisper silence hallucinations (the other entries are genuine
        # hallucinations); a single-word "you" is not. If a lone "you" hallucination is observed,
        # filter it with a hallucination-pattern heuristic (e.g. drop a lone word only when VAD
        # saw no real speech) rather than blanket-suppressing the word for all dictation.
    )

    def __post_init__(self) -> None:
        """Validate field types at construction (validation Issue 4 / PRD §4.5 robustness).

        FilterConfig was the lone sub-config with no load-time validation. A wrong-typed value
        loaded via from_toml(**section) would pass silently and crash at RUNTIME inside
        textproc.clean (called from on_final on every utterance): e.g. min_chars = "two" raises
        TypeError on `len(cleaned) < cfg.min_chars`; blocklist = [123] raises AttributeError on
        `b.lower()`. Both would silently drop EVERY final (on_final swallows textproc exceptions
        are not the issue — clean() itself raises before typing). This raises TypeError at LOAD
        time, mirroring AsrConfig/OutputConfig/FeedbackConfig + the unknown-key rejection.
        bool is rejected for min_chars even though bool is an int subclass (a `min_chars = true`
        config typo is not a meaningful threshold). min_chars must be NONNEGATIVE (0 valid); a
        negative threshold is a correct type with a disallowed value -> ValueError (BUG-004),
        placed AFTER the type guard so wrong types still raise TypeError.
        """
        # min_chars: a non-bool int (a float threshold like 2.0 would technically compare but is
        # not a meaningful char count and config.toml documents it as an int — accept int only).
        _v = self.min_chars
        if isinstance(_v, bool) or not isinstance(_v, int):
            raise TypeError(
                f"[filter] min_chars expects int, got {type(_v).__name__}: {_v!r}"
            )
        # BUG-004 (the notify_ms type-then-range precedent): a NEGATIVE threshold is a correct
        # type with a disallowed VALUE — a silently never-rejecting filter (every final length
        # >= min_chars). 0 stays valid (type everything). The TypeError above still fires
        # first, so only a genuine negative int reaches this comparison.
        if _v < 0:
            raise ValueError(f"[filter] min_chars must be a nonnegative integer, got {_v}")
        # blocklist: must be a LIST before anything iterates it (VT-003 residual after
        # BUG-007). TOML's flexible types made these load-time silent traps:
        #   blocklist = "you"  -> iterated CHARACTER-WISE, so clean()'s blocklist became
        #                         {'y','o','u'} and matching singles were silently dropped;
        #   blocklist = {a=1}  -> a TOML table arrives as a dict; iterating it yields the
        #                         KEYS (the same character/set trap through a different door);
        #   blocklist = 5      -> the element loop raised bare "'int' object is not
        #                         iterable", the only sibling error not naming its key.
        # Require list strictly (what TOML arrays produce and what the type annotation
        # promises); every other type is a config typo and is rejected at LOAD time.
        if not isinstance(self.blocklist, list):
            raise TypeError(
                f"[filter] blocklist expects a list of strings (a TOML array like "
                f"[\"you.\", \"bye.\"]), got {type(self.blocklist).__name__}: "
                f"{self.blocklist!r}"
            )
        # blocklist: each element must be a str (textproc calls .lower() on every entry).
        for _i, _entry in enumerate(self.blocklist):
            if not isinstance(_entry, str):
                raise TypeError(
                    f"[filter] blocklist[{_i}] expects str, "
                    f"got {type(_entry).__name__}: {_entry!r}"
                )


@dataclass
class LogConfig:
    """[log] — daemon logging verbosity (PRD §4.2 'logging … at INFO; DEBUG via config').

    `level` sets the `voice_typing` namespace logger level (applied in VoiceTypingDaemon.run). The
    entry point (P1.M4.T3.S1) also reads this for basicConfig's handler/root level. "INFO" ships the
    per-utterance latency line; "DEBUG" adds the raw monotonic-timestamp line.
    """

    level: str = "INFO"  # "INFO" | "DEBUG" (case-insensitive at apply time)

    def __post_init__(self) -> None:
        """Validate `level`'s TYPE at load time (VT-003 residual after BUG-007).

        Any TYPE was accepted: `level = 5`, `= ["DEBUG"]`, `= true` all loaded and were
        caught only later by _configure_log_level's generic "invalid level" warning (which
        never names the key's type). A wrong NAME (unknown string) stays a tolerated,
        warned deferred error — the documented "INFO" | "DEBUG" vocabulary is checked at
        APPLY time — but a non-str is a config typo and is rejected here, mirroring every
        sibling key's load-time TypeError with the key named.
        """
        if not isinstance(self.level, str):
            raise TypeError(
                f"[log] level expects str (\"INFO\" or \"DEBUG\"), "
                f"got {type(self.level).__name__}: {self.level!r}"
            )


# BUG-006: the ONLY top-level TOML tables from_toml understands. Anything else in the
# mapping is a typo'd SECTION header (e.g. [outpt]) — worse than a typo'd key, it would
# silently disable the whole feature. Rejected loudly in from_toml (TypeError), matching
# the unknown-KEY rejection the dataclass __init__ already performs. ALL-CAPS literal
# (cf. textproc._TRAILING_PUNCT): one definition, never re-typed at the check site.
_KNOWN_TABLES = frozenset({"asr", "output", "cancel", "audio", "feedback", "filter", "log"})


def _absorb_deprecated_output_graceful_stop(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return a normalized copy of `data` with a deprecated ``[output].graceful_stop`` moved to ``[asr]``.

    PRD §4.5's sample config places ``graceful_stop`` under ``[output]`` while the real key is
    ``[asr].graceful_stop`` (validation Issue 3; the PRD is human-owned). The unknown-key gate in
    ``from_toml._overlay`` would otherwise reject the documented sample. This runs BEFORE that gate:
    the ``[output]`` copy is always dropped; when ``[asr]`` did not also set ``graceful_stop`` the
    value is applied onto the ``[asr]`` table (so it is type-validated exactly like any
    ``asr.graceful_stop`` by ``AsrConfig.__post_init__``). Exactly ONE ``DeprecationWarning`` is
    emitted whenever the ``[output]`` copy is present — including the both-set case, where ``[asr]``
    wins. Never mutates ``data``; a non-table ``[output]`` is left untouched so the existing
    "must be a TOML table" TypeError still fires. (P1.M3.T1.S2 / BUG-005 follow-up.)
    """
    out_section = data.get("output")
    if not isinstance(out_section, Mapping) or "graceful_stop" not in out_section:
        return dict(data)  # nothing to migrate (a malformed [output] is the Mapping check's job)
    warnings.warn(
        "[output].graceful_stop is deprecated; use [asr].graceful_stop — the value is applied",
        DeprecationWarning,
        stacklevel=2,
    )
    normalized = dict(data)
    normalized["output"] = {k: v for k, v in out_section.items() if k != "graceful_stop"}
    asr_section = data.get("asr")
    if not isinstance(asr_section, Mapping):
        asr_section = {}
    if "graceful_stop" not in asr_section:  # [asr] wins when both set
        normalized["asr"] = {**asr_section, "graceful_stop": out_section["graceful_stop"]}
    return normalized


@dataclass
class VoiceTypingConfig:
    """Top-level config aggregating all PRD §4.5 sub-sections."""

    asr: AsrConfig = field(default_factory=AsrConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    cancel: CancelConfig = field(default_factory=CancelConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    feedback: FeedbackConfig = field(default_factory=FeedbackConfig)
    filter: FilterConfig = field(default_factory=FilterConfig)
    log: LogConfig = field(default_factory=LogConfig)

    # NOTE (P1.M1.T1.S1): VoiceTypingConfig carried a cross-section __post_init__ enforcing
    # bulk-text's precondition triple (output.streaming=true, asr.graceful_stop=false,
    # cancel.keypress_action="disarm"). delivery="bulk-text" is now retired and rejected in
    # OutputConfig.__post_init__ (the earliest boundary — it fires for direct construction
    # AND the from_toml overlay), so the triple was unreachable dead code and was REMOVED
    # along with this method; the dataclass needs no top-level __post_init__.

    # --- construction from parsed TOML / files ---

    @classmethod
    def from_toml(cls, data: Mapping[str, Any]) -> VoiceTypingConfig:
        """Build a config from an already-parsed TOML mapping.

        Each table ([asr]/[output]/[cancel]/[audio]/[feedback]/[filter]/[log]) overlays its
        dataclass defaults — only present keys override; missing tables/keys keep
        defaults. Unknown keys raise ValueError naming the section, the key(s) and the
        known set (BUG-005) so a typo'd config key surfaces loudly in the friendly
        [section] shape instead of being silently ignored. Unknown
        top-level TABLES raise ValueError the same way (BUG-006): a typo'd section
        header like [outpt] would otherwise silently disable an entire feature.
        Malformed TOML is caught upstream by tomllib (TOMLDecodeError); a scalar where
        a table is expected raises TypeError via the Mapping check here.
        A deprecated `[output].graceful_stop` is accepted as an alias of `[asr].graceful_stop`
        — moved, applied, and warned once (P1.M3.T1.S2).
        """
        # BUG-006 fail-fast gate BEFORE any overlay runs: reject typo'd section names.
        # Difference (not a whitelist match) so {} and known subsets stay valid; table
        # CONTENT validation stays with each section's own __init__/__post_init__.
        unknown = set(data) - _KNOWN_TABLES
        if unknown:
            raise ValueError(
                f"unknown config table(s): {', '.join(f'[{t}]' for t in sorted(unknown))}; "
                f"known tables: {', '.join(sorted(_KNOWN_TABLES))}"
            )

        # Deprecated [output].graceful_stop → [asr] BEFORE the unknown-key gate (P1.M3.T1.S2).
        data = _absorb_deprecated_output_graceful_stop(data)

        def _overlay(section_cls, table_name):
            section = data.get(table_name, {})
            if not isinstance(section, Mapping):
                raise TypeError(
                    f"[{table_name}] must be a TOML table, got {type(section).__name__}"
                )
            # BUG-005 fail-fast gate BEFORE the dataclass call: a typo'd key must surface in the
            # friendly [section] shape with the known set, never as a raw "unexpected keyword
            # argument" TypeError. ValueError (not TypeError): the container is right, a NAME is
            # wrong — the asr.device bad-VALUE precedent. Only KEY NAMES are printed (never values).
            # Isolated block on purpose: P1.M3.T1.S2 carves the deprecated [output].graceful_stop
            # alias out right here.
            known = [f.name for f in fields(section_cls)]
            unknown = set(section) - set(known)
            if unknown:
                raise ValueError(
                    f"[{table_name}] unknown key(s) {', '.join(sorted(unknown))} "
                    f"(known: {', '.join(known)})"
                )
            return section_cls(**section)

        return cls(
            asr=_overlay(AsrConfig, "asr"),
            output=_overlay(OutputConfig, "output"),
            cancel=_overlay(CancelConfig, "cancel"),
            audio=_overlay(AudioConfig, "audio"),
            feedback=_overlay(FeedbackConfig, "feedback"),
            filter=_overlay(FilterConfig, "filter"),
            log=_overlay(LogConfig, "log"),
        )

    @classmethod
    def from_toml_file(cls, path: str | os.PathLike[str]) -> VoiceTypingConfig:
        """Read + parse a TOML file → config. tomllib requires BINARY mode."""
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
        return cls.from_toml(data)

    @classmethod
    def load(cls, path: str | os.PathLike[str] | None = None) -> VoiceTypingConfig:
        """Load from `path`, or via the PRD §4.5 search order when path is None.

        Search order (first EXISTING file wins):
          1. $XDG_CONFIG_HOME/voice-typing/config.toml (unset/empty → ~/.config/...)
          2. <repo>/config.toml (module-relative: parent dir of voice_typing/)
          3. built-in dataclass defaults (no candidate exists)
        An explicit path= bypasses the search and loads that one file.
        """
        if path is not None:
            return cls.from_toml_file(path)
        for candidate in _candidate_paths():
            if os.path.isfile(candidate):
                return cls.from_toml_file(candidate)
        return cls()  # built-in defaults


# ---------------------------------------------------------------------------
# Search-order helpers (module-level so tests can monkeypatch them for hermeticity)
# ---------------------------------------------------------------------------

def _xdg_config_path() -> str:
    """$XDG_CONFIG_HOME/voice-typing/config.toml (XDG unset/empty → ~/.config/...)."""
    xdg_config = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if not xdg_config:
        xdg_config = os.path.expanduser("~/.config")
    return os.path.join(xdg_config, "voice-typing", "config.toml")


def _repo_config_path() -> str:
    """<repo>/config.toml — module-relative so it resolves regardless of CWD.

    voice_typing/config.py → parent = voice_typing/ → parent = repo root.
    config.toml is NOT packaged in the wheel (packages=["voice_typing"]); for
    installed runs this candidate won't exist — install.sh copies it to XDG.
    """
    return str(Path(__file__).resolve().parent.parent / "config.toml")


def _candidate_paths() -> list[str]:
    """Ordered search candidates: XDG first, then repo. Defaults are the fallback."""
    return [_xdg_config_path(), _repo_config_path()]


def load(path: str | os.PathLike[str] | None = None) -> VoiceTypingConfig:
    """Module-level convenience wrapper around VoiceTypingConfig.load()."""
    return VoiceTypingConfig.load(path)

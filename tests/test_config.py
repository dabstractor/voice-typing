"""Unit tests for voice_typing.config (PRD §4.5 — config schema + search order).

Pure-Python: no network, no GPU, no audio. Run:
    cd /home/dustin/projects/voice-typing
    .venv/bin/python -m pytest tests/test_config.py -v

These are the project's FIRST unit tests; they establish the pytest pattern every
downstream test task (test_textproc, typing-backend tests, P1.M7 suite) reuses.
"""
from __future__ import annotations

import os

import pytest

import voice_typing.config as cfgmod
from voice_typing import typing_backends
from voice_typing.config import (
    AsrConfig,
    CancelConfig,
    FeedbackConfig,
    FilterConfig,
    OutputConfig,
    VoiceTypingConfig,
)

# PRD §4.5 authoritative blocklist (pinned verbatim, incl. trailing periods).
# VT-006: the bare "you" entry was removed from the defaults — it is a common word users want to
# type as a standalone utterance, not a Whisper silence hallucination.
_PRD_BLOCKLIST = [
    "thank you.",
    "thanks for watching.",
    "bye.",
    "thank you for watching",
]


# ---------------------------------------------------------------------------
# Defaults (PRD §4.5) — the single source of truth these tests pin
# ---------------------------------------------------------------------------

def test_defaults_match_prd_4_5():
    """A bare VoiceTypingConfig() must equal PRD §4.5 defaults exactly."""
    cfg = VoiceTypingConfig()
    # [asr]
    assert cfg.asr.lite_model == "small.en"   # the SINGLE model (Rev 2 single-mode collapse)
    assert cfg.asr.language == "en"
    assert cfg.asr.device == "cuda"
    assert cfg.asr.post_speech_silence_duration == 0.6
    assert cfg.asr.lite_post_speech_silence_duration == 0.8  # PRD §4.2quater: endpointer only delays COMMIT under streaming
    assert cfg.asr.context_prompt is True  # PRD §4.2quater: rolling committed-context conditioning
    assert cfg.asr.realtime_processing_pause == 0.15
    assert cfg.asr.auto_stop_idle_seconds == 30.0
    assert cfg.asr.auto_unload_idle_seconds == 1800.0  # P1.M3.T1.S1: idle-unload knob (PRD §4.2bis)
    # [output]
    assert cfg.output.backend == "wtype"
    assert cfg.output.append_space is True
    assert cfg.output.streaming is True  # PRD §4.2quater: live partial typing + revise in place
    assert cfg.output.delivery == "stream-edit"  # P1.M3.T3.S1 §4.2sexies: opt-in until G6 graduation
    # [cancel]
    assert cfg.cancel.on_backspace is True  # PRD §4.2quater: Alt+Super+Backspace cancel gesture
    assert cfg.cancel.devices == []
    # [feedback]
    assert cfg.feedback.state_file == ""
    assert cfg.feedback.hypr_notify is True
    assert cfg.feedback.notify_ms == 2500
    assert cfg.feedback.notify_on_final is True
    # [filter]
    assert cfg.filter.min_chars == 2
    assert cfg.filter.blocklist == _PRD_BLOCKLIST


def test_defaults_match_cuda_check():
    """Drift guard: the asr single-model/device defaults must equal cuda_check.CUDA_DEFAULTS.

    config holds the DESIRED value; cuda_check holds the same value for its CUDA
    path. If these drift, the daemon's cuda_check override (P1.M4.T1.S1) would
    contradict the config default. Single-model contract (Rev 2 / P1.M1.T2.S1):
    cuda_check resolves exactly {device, compute_type, model}; config's
    lite_model is THE model and must equal CUDA_DEFAULTS["model"]; the CPU
    substitute is tiny.en.
    """
    from voice_typing.cuda_check import CPU_FALLBACK, CUDA_DEFAULTS

    assert set(CUDA_DEFAULTS) == {"device", "compute_type", "model"}
    assert AsrConfig().lite_model == CUDA_DEFAULTS["model"]
    assert AsrConfig().device == CUDA_DEFAULTS["device"]
    assert CPU_FALLBACK["model"] == "tiny.en"  # the approved CPU substitute


def test_field_types_are_tomllib_natural_types():
    """Defaults carry the Python types tomllib yields (float for 0.6, int, bool)."""
    cfg = VoiceTypingConfig()
    assert isinstance(cfg.asr.post_speech_silence_duration, float)  # 0.6, not int 0
    assert isinstance(cfg.asr.lite_post_speech_silence_duration, float)  # 0.8, not int 0 (PRD §4.2quater)
    assert isinstance(cfg.asr.realtime_processing_pause, float)
    assert isinstance(cfg.filter.min_chars, int)
    assert isinstance(cfg.feedback.notify_ms, int)
    assert isinstance(cfg.output.append_space, bool)
    assert isinstance(cfg.asr.context_prompt, bool)
    assert isinstance(cfg.output.streaming, bool)
    assert isinstance(cfg.cancel.on_backspace, bool)
    assert isinstance(cfg.filter.blocklist, list)
    assert isinstance(cfg.cancel.devices, list)


def test_blocklist_not_shared_between_instances():
    """default_factory must give each FilterConfig its OWN list (no shared state)."""
    a = FilterConfig()
    b = FilterConfig()
    a.blocklist.append("mutated")
    assert "mutated" not in b.blocklist
    assert b.blocklist == _PRD_BLOCKLIST


# ---------------------------------------------------------------------------
# from_toml / from_toml_file
# ---------------------------------------------------------------------------

def test_from_toml_partial_table_keeps_other_defaults():
    """A TOML with only one overridden key keeps every other default."""
    cfg = VoiceTypingConfig.from_toml(
        {"asr": {"language": "es"}, "cancel": {"on_backspace": False}}
    )
    assert cfg.asr.language == "es"                  # overridden
    assert cfg.asr.lite_model == "small.en"          # same-section default kept
    assert cfg.output.backend == "wtype"             # other section untouched
    assert cfg.filter.min_chars == 2                 # other section untouched
    assert cfg.cancel.on_backspace is False          # overridden
    assert cfg.cancel.devices == []                  # same-section default kept


def test_from_toml_empty_dict_is_all_defaults():
    """An empty TOML mapping yields pure defaults (no tables present)."""
    assert VoiceTypingConfig.from_toml({}) == VoiceTypingConfig()


def test_from_toml_unknown_key_raises():
    """A typo'd key must surface as a friendly ValueError, not be silently ignored."""
    with pytest.raises(ValueError, match=r"\[output\] unknown key\(s\) bakcend"):
        VoiceTypingConfig.from_toml({"output": {"bakcend": "wtype"}})


def test_from_toml_section_not_a_table_raises():
    """A scalar where a TOML table is expected must raise (not silently default)."""
    with pytest.raises(TypeError):
        VoiceTypingConfig.from_toml({"asr": "not-a-table"})


# ---------------------------------------------------------------------------
# from_toml — wrong-TYPED values raise TypeError at load (bugfix Issue 4 / PRD §4.5)
#
# Unknown keys already raise ValueError (test_from_toml_unknown_key_raises). A wrong TYPE
# (e.g. auto_stop_idle_seconds = "thirty") used to load silently and break the feature at
# runtime (a TypeError the _idle_watchdog swallowed -> auto-stop silently died).
# AsrConfig/FeedbackConfig __post_init__ (P1.M3.T1.S1) now validates types at construction
# (= load time). These pin that fail-fast contract.
# ---------------------------------------------------------------------------


def test_string_for_float_field_raises():
    """A string where a float is expected raises TypeError naming the field + bad value."""
    with pytest.raises(TypeError) as excinfo:
        VoiceTypingConfig.from_toml({"asr": {"auto_stop_idle_seconds": "thirty"}})
    assert "auto_stop_idle_seconds" in str(excinfo.value)
    assert "thirty" in str(excinfo.value)


def test_bool_for_float_field_raises():
    """A bool where a float is expected raises TypeError (the isinstance(True, int) gotcha)."""
    with pytest.raises(TypeError, match="post_speech_silence_duration"):
        VoiceTypingConfig.from_toml({"asr": {"post_speech_silence_duration": True}})


def test_int_for_string_field_raises():
    """An int where a str is expected raises TypeError naming the field."""
    with pytest.raises(TypeError, match="device"):
        VoiceTypingConfig.from_toml({"asr": {"device": 123}})


# ---------------------------------------------------------------------------
# Rev 2 streaming-dictation knobs (PRD §4.2quater): asr.context_prompt, output.streaming,
# [cancel] (on_backspace + devices). The bool fields must be GENUINE bools — int is
# rejected (the mirror of the numeric guards rejecting bool); devices must be a list of
# str (FilterConfig.blocklist guard style); unknown [cancel] keys raise ValueError via
# the BUG-005 gate.
# ---------------------------------------------------------------------------

_REV2_BOOL_FIELDS = (
    ("asr", "context_prompt"),
    ("output", "streaming"),
    ("cancel", "on_backspace"),
    # BUG-007: these four were annotated bool but never checked — a quoted TOML
    # `"false"` parsed as a truthy str and silently INVERTED the written intent.
    ("asr", "graceful_stop"),
    ("output", "append_space"),
    ("feedback", "hypr_notify"),
    ("feedback", "notify_on_final"),
)


def test_bool_fields_reject_int():
    """int is NOT a valid bool for the Rev 2 flag fields (context_prompt=1 is a typo)."""
    for section, key in _REV2_BOOL_FIELDS:
        with pytest.raises(TypeError, match=key):
            VoiceTypingConfig.from_toml({section: {key: 1}})
        with pytest.raises(TypeError, match=key):
            VoiceTypingConfig.from_toml({section: {key: 0}})


def test_bool_fields_reject_non_bool_types():
    """str/float/None/list are likewise rejected for the Rev 2 bool fields."""
    for section, key in _REV2_BOOL_FIELDS:
        for bad in ("yes", 1.0, None, [True]):
            with pytest.raises(TypeError, match=key):
                VoiceTypingConfig.from_toml({section: {key: bad}})


def test_bool_fields_round_trip_through_toml():
    """Genuine bools — including false — round-trip through TOML for the Rev 2 flags."""
    cfg = VoiceTypingConfig.from_toml(
        {
            "asr": {"context_prompt": False},
            "output": {"streaming": False},
            "cancel": {"on_backspace": False},
        }
    )
    assert cfg.asr.context_prompt is False
    assert cfg.output.streaming is False
    assert cfg.cancel.on_backspace is False


# --- BUG-007: the four unchecked bool flags (quoted-TOML repro + both paths) ---------


def test_bool_fields_reject_quoted_toml_boolean(tmp_path):
    """THE literal BUG-007 repro: a QUOTED `"false"` in a real TOML file parses as str
    (tomllib converts only bare true/false) — a non-empty str is truthy, so it silently
    inverted the written intent. Every bool key must raise a TypeError naming the key,
    on a quoted "false" AND on a quoted "true"."""
    cases = [
        ("asr", "graceful_stop", "false"),
        ("output", "append_space", "false"),
        ("feedback", "hypr_notify", "false"),
        ("feedback", "notify_on_final", "false"),
        ("asr", "graceful_stop", "true"),
        ("output", "append_space", "true"),
        ("feedback", "hypr_notify", "true"),
        ("feedback", "notify_on_final", "true"),
    ]
    for section, key, quoted in cases:
        f = tmp_path / "c.toml"
        f.write_text(f'[{section}]\n{key} = "{quoted}"\n', encoding="utf-8")
        with pytest.raises(TypeError, match=key):
            VoiceTypingConfig.from_toml_file(f)


def test_bool_fields_bare_toml_false_true_round_trip(tmp_path):
    """BARE false/true keep working: tomllib yields genuine bools and the flags take
    the written value identity-exactly (is False / is True) on a real TOML file."""
    false_file = tmp_path / "false.toml"
    false_file.write_text(
        "[asr]\ngraceful_stop = false\n"
        "[output]\nappend_space = false\n"
        "[feedback]\nhypr_notify = false\nnotify_on_final = false\n",
        encoding="utf-8",
    )
    cfg = VoiceTypingConfig.from_toml_file(false_file)
    assert cfg.asr.graceful_stop is False
    assert cfg.output.append_space is False
    assert cfg.feedback.hypr_notify is False
    assert cfg.feedback.notify_on_final is False

    true_file = tmp_path / "true.toml"
    true_file.write_text(
        "[asr]\ngraceful_stop = true\n"
        "[output]\nappend_space = true\n"
        "[feedback]\nhypr_notify = true\nnotify_on_final = true\n",
        encoding="utf-8",
    )
    cfg = VoiceTypingConfig.from_toml_file(true_file)
    assert cfg.asr.graceful_stop is True
    assert cfg.output.append_space is True
    assert cfg.feedback.hypr_notify is True
    assert cfg.feedback.notify_on_final is True


def test_bool_fields_direct_construction_rejects_non_bool():
    """The guard lives in __post_init__, so DIRECT dataclass construction rejects a
    quoted boolean too — no TOML involved, same field-qualified TypeError."""
    with pytest.raises(TypeError, match="graceful_stop"):
        AsrConfig(graceful_stop="false")
    with pytest.raises(TypeError, match="append_space"):
        OutputConfig(append_space="false")
    with pytest.raises(TypeError, match="hypr_notify"):
        FeedbackConfig(hypr_notify="false")
    with pytest.raises(TypeError, match="notify_on_final"):
        FeedbackConfig(notify_on_final="false")


def test_bool_fields_reject_other_truthy_types():
    """Beyond the sibling list: any other truthy-looking type is NOT a flag either —
    2, "False", "0", {}, [] all raise (isinstance(x, bool) accepts ONLY True/False)."""
    for section, key in _REV2_BOOL_FIELDS:
        for bad in (2, "False", "0", {}, []):
            with pytest.raises(TypeError, match=key):
                VoiceTypingConfig.from_toml({section: {key: bad}})


def test_bool_fields_defaults_unchanged():
    """The guards must not flip a default: omitted keys keep the exact shipped values
    (regression pin while editing the __post_init__ neighborhood)."""
    cfg = VoiceTypingConfig()
    assert cfg.asr.graceful_stop is False
    assert cfg.output.append_space is True
    assert cfg.feedback.hypr_notify is True
    assert cfg.feedback.notify_on_final is True


def test_cancel_devices_wrong_type_raises():
    """[cancel] devices must be a list of str; a bare str/int/set or non-str element raises."""
    for bad in ("event3", 3, {"event3"}, ["ok", 3], [None]):
        with pytest.raises(TypeError, match="devices"):
            VoiceTypingConfig.from_toml({"cancel": {"devices": bad}})


def test_cancel_devices_round_trips_through_toml():
    """[cancel] devices accepts a list of str and keeps it verbatim."""
    cfg = VoiceTypingConfig.from_toml({"cancel": {"devices": ["/dev/input/event3"]}})
    assert cfg.cancel.devices == ["/dev/input/event3"]


def test_cancel_devices_not_shared_between_instances():
    """default_factory gives each CancelConfig its OWN devices list (mirrors blocklist)."""
    a = CancelConfig()
    b = CancelConfig()
    a.devices.append("/dev/input/event9")
    assert b.devices == []


def test_cancel_unknown_key_raises():
    """A typo'd [cancel] key (on_backspce) surfaces as a friendly ValueError, not silent ignore."""
    with pytest.raises(ValueError, match=r"\[cancel\] unknown key\(s\) on_backspce"):
        VoiceTypingConfig.from_toml({"cancel": {"on_backspce": True}})


# ---------------------------------------------------------------------------
# [audio] media-ducking keys (PRD §4.2quinquies / D1): duck_mode + duck_volume_pct.
# duck_mode is a closed enum (the CancelConfig.keypress_action guard style);
# duck_volume_pct is a genuine int (bool rejected — the notify_ms guard style).
# ---------------------------------------------------------------------------

def test_duck_mode_rejects_unknown_value():
    # validation Issue 5 (2026-11-29): a correct TYPE with an invalid VALUE raises
    # ValueError (the asr.device / output.backend precedent), not TypeError.
    with pytest.raises(ValueError, match="duck_mode"):
        VoiceTypingConfig.from_toml({"audio": {"duck_mode": "loud"}})

def test_duck_mode_accepts_all_three_values():
    for v in ("off", "mpris", "volume"):
        assert VoiceTypingConfig.from_toml({"audio": {"duck_mode": v}}).audio.duck_mode == v

def test_duck_volume_pct_rejects_bool():
    with pytest.raises(TypeError, match="duck_volume_pct"):
        VoiceTypingConfig.from_toml({"audio": {"duck_volume_pct": True}})

def test_duck_volume_pct_rejects_non_int():
    for bad in ("15", 15.0, None, [15]):
        with pytest.raises(TypeError, match="duck_volume_pct"):
            VoiceTypingConfig.from_toml({"audio": {"duck_volume_pct": bad}})

def test_audio_defaults_mpris():
    """P1.M2.T4 flipped the default: duck_mode ships "mpris" (ducker landed, PRD §4.2quinquies)."""
    a = VoiceTypingConfig().audio
    assert a.duck_mode == "mpris" and a.duck_volume_pct == 15


# ---------------------------------------------------------------------------
# BUG-006: unknown top-level TABLES are rejected exactly like unknown keys
# ---------------------------------------------------------------------------

def test_unknown_top_level_table_raises():
    """A typo'd section header ([outpt]) must raise ValueError naming the table (BUG-006)."""
    with pytest.raises(ValueError, match="outpt"):
        VoiceTypingConfig.from_toml({"outpt": {"backend": "ydotool"}})


def test_unknown_table_alongside_known_raises():
    """Mixed known + unknown tables raise: the real-world typo from BUG-006's repro."""
    with pytest.raises(ValueError, match="cancell"):
        VoiceTypingConfig.from_toml(
            {"asr": {"device": "cuda"}, "cancell": {"on_backspace": True}}
        )


def test_unknown_table_empty_mapping_content_raises():
    """A bare typo'd section with NO keys still fails — the header itself is the typo."""
    with pytest.raises(ValueError, match="typo"):
        VoiceTypingConfig.from_toml({"typo": {}})


def test_unknown_table_error_names_known_set():
    """The message lists the known tables so the fix is actionable from journalctl alone."""
    with pytest.raises(ValueError, match="known tables.*\\blog\\b"):
        VoiceTypingConfig.from_toml({"outpt": {}})


# ---------------------------------------------------------------------------
# BUG-005: unknown keys/tables fail with the friendly [section] ValueError shape;
# wrong-TYPED values keep their TypeError contract (above); the daemon journal gets
# ONE friendly line (tests/test_daemon.py pins the log shape).
# ---------------------------------------------------------------------------

def test_prd_sample_output_graceful_stop_names_section_key_and_known_set():
    """S1's pre-alias PRD repro pin — after the P1.M3.T1.S2 alias lands the PRD-sample SHAPE
    LOADS (pinned by the alias tests below); this pin now guards the genuinely-unknown-key
    variant (graceful_stopp) so S1's gate coverage survives the alias: friendly error, never
    a raw TypeError."""
    with pytest.raises(ValueError) as e:
        VoiceTypingConfig.from_toml({"asr": {"language": "en"}, "output": {"graceful_stopp": False}})
    m = str(e.value)
    assert "[output]" in m and "graceful_stopp" in m
    assert "known: backend, append_space, streaming, stream_chunks, delivery, tmux_pane_seed" in m


def test_asr_langauge_typo_names_known_set():
    """The message names the typo'd key AND the known set (language is the real key)."""
    with pytest.raises(ValueError) as e:
        VoiceTypingConfig.from_toml({"asr": {"langauge": "en"}})
    m = str(e.value)
    assert "[asr] unknown key(s) langauge" in m
    assert "language" in m


def test_multiple_unknown_keys_are_listed_sorted():
    """Several stray keys are listed deterministically (sorted); the known set stays in field order."""
    with pytest.raises(ValueError) as e:
        VoiceTypingConfig.from_toml({"output": {"zeta": 1, "alpha": 2}})
    assert "alpha, zeta" in str(e.value)


def test_unknown_key_error_does_not_leak_value():
    """Key NAMES only — a stray key's value is never printed (the daemon's privacy posture)."""
    with pytest.raises(ValueError) as e:
        VoiceTypingConfig.from_toml({"output": {"secret_key": "hunter2"}})
    assert "hunter2" not in str(e.value)


def test_unknown_key_via_load_file_names_section(tmp_path):
    """The genuinely-unknown-key repro through the FILE path (load → from_toml) fails the same
    way — converted from S1's pre-alias PRD repro (graceful_stop), which the P1.M3.T1.S2 alias
    now loads (pinned by the alias tests below)."""
    f = tmp_path / "c.toml"
    f.write_text('[asr]\nlanguage = "en"\n[output]\ngraceful_stopp = false\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[output\] unknown key\(s\) graceful_stopp"):
        VoiceTypingConfig.load(str(f))


# ---------------------------------------------------------------------------
# Deprecated [output].graceful_stop → [asr].graceful_stop alias (P1.M3.T1.S2 / BUG-005 follow-up)
# PRD §4.5's sample places graceful_stop under [output]; the alias keeps it loading with ONE warning.
# ---------------------------------------------------------------------------


def test_output_graceful_stop_alias_loads_with_one_warning():
    with pytest.warns(DeprecationWarning) as rec:
        cfg = VoiceTypingConfig.from_toml({"asr": {"language": "en"}, "output": {"graceful_stop": False}})
    assert cfg.asr.graceful_stop is False            # applied onto [asr]
    assert cfg.output == OutputConfig()              # no stray attribute on [output]
    assert len(rec) == 1                             # exactly ONE warning
    msg = str(rec[0].message)
    assert "[output].graceful_stop is deprecated" in msg and "[asr].graceful_stop" in msg, msg


def test_output_graceful_stop_alias_via_prd_sample_file(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('[asr]\nlanguage = "en"\n[output]\ngraceful_stop = false\n', encoding="utf-8")
    with pytest.warns(DeprecationWarning) as rec:
        cfg = VoiceTypingConfig.load(str(f))
    assert cfg.asr.graceful_stop is False
    assert len(rec) == 1


def test_output_graceful_stop_alias_asr_wins_when_both_set():
    with pytest.warns(DeprecationWarning) as rec:
        cfg = VoiceTypingConfig.from_toml({"asr": {"graceful_stop": True}, "output": {"graceful_stop": False}})
    assert cfg.asr.graceful_stop is True             # [asr] wins
    assert cfg.output == OutputConfig()              # the [output] copy is dropped
    assert len(rec) == 1                             # same single warning


def test_output_graceful_stop_alias_no_warning_when_neither_set():
    import warnings as _w
    with _w.catch_warnings(record=True) as rec:
        _w.simplefilter("always")
        cfg = VoiceTypingConfig.from_toml({"asr": {"language": "en"}, "output": {"backend": "ydotool"}})
    assert cfg.output.backend == "ydotool"
    assert [w for w in rec if issubclass(w.category, Warning)] == []   # zero warnings of any kind


def test_output_graceful_stop_alias_wrong_type_still_raises():
    # The moved value is validated by AsrConfig.__post_init__ exactly like asr.graceful_stop (BUG-007).
    with pytest.warns(DeprecationWarning):
        with pytest.raises(TypeError, match="graceful_stop"):
            VoiceTypingConfig.from_toml({"asr": {}, "output": {"graceful_stop": "false"}})


def test_output_graceful_stop_alias_does_not_mask_non_table_output():
    with pytest.raises(TypeError, match="must be a TOML table"):
        VoiceTypingConfig.from_toml({"asr": {}, "output": "not-a-table"})


def test_output_graceful_stop_alias_does_not_mutate_caller_mapping():
    data = {"asr": {"language": "en"}, "output": {"graceful_stop": False, "backend": "ydotool"}}
    with pytest.warns(DeprecationWarning):
        VoiceTypingConfig.from_toml(data)
    assert "graceful_stop" in data["output"]         # the caller's mapping is untouched
    assert data["output"]["backend"] == "ydotool"
    assert "graceful_stop" not in data["asr"]


def test_all_known_tables_load():
    """All six known tables together load fine and honor one override each."""
    cfg = VoiceTypingConfig.from_toml(
        {
            "asr": {"device": "cuda"},
            "output": {"backend": "null"},
            "cancel": {"on_backspace": True},
            "feedback": {"hypr_notify": False},
            "filter": {"min_chars": 3},
            "log": {"level": "DEBUG"},
        }
    )
    assert cfg.asr.device == "cuda"
    assert cfg.output.backend == "null"
    assert cfg.cancel.on_backspace is True
    assert cfg.feedback.hypr_notify is False
    assert cfg.filter.min_chars == 3
    assert cfg.log.level == "DEBUG"


def test_empty_mapping_still_defaults():
    """from_toml({}) -> pure defaults (the check must be a difference, not a whitelist)."""
    cfg = VoiceTypingConfig.from_toml({})
    assert cfg == VoiceTypingConfig()


def test_known_subset_loads():
    """A single known table loads; every other section keeps its defaults."""
    cfg = VoiceTypingConfig.from_toml({"log": {"level": "DEBUG"}})
    assert cfg.log.level == "DEBUG"
    assert cfg.output.backend == OutputConfig().backend
    assert cfg.filter.min_chars == FilterConfig().min_chars


def test_lite_post_speech_silence_duration_default_and_round_trip_08():
    """PRD §4.2quater: the commit silence default rises to 0.8 and 0.8 round-trips."""
    assert VoiceTypingConfig().asr.lite_post_speech_silence_duration == 0.8
    cfg = VoiceTypingConfig.from_toml({"asr": {"lite_post_speech_silence_duration": 0.8}})
    assert cfg.asr.lite_post_speech_silence_duration == 0.8


# ---------------------------------------------------------------------------
# asr.device enum validation (VT-005): only "cuda" | "cpu" are valid. A value typo such as
# "gpu" or "cud" is a valid str (passes the type guard above) but would otherwise flow into
# _resolve_device_config -> AudioToTextRecorder(device=…) and fail noisily at construction
# (force-CPU retry) FAR from the config mistake. Reject it at load time with a clear ValueError.
# ValueError (not TypeError): the TYPE is correct, the VALUE is not.
# ---------------------------------------------------------------------------


def test_invalid_device_value_raises():
    """VT-005: a device value outside {cuda, cpu} is rejected at load with a ValueError naming it."""
    for bad in ("gpu", "cud", "CUDA", "cuda ", "auto", ""):
        with pytest.raises(ValueError, match="device"):
            VoiceTypingConfig.from_toml({"asr": {"device": bad}})


def test_valid_device_values_load():
    """VT-005: 'cuda' and 'cpu' are the accepted device values and round-trip through TOML."""
    for good in ("cuda", "cpu"):
        cfg = VoiceTypingConfig.from_toml({"asr": {"device": good}})
        assert cfg.asr.device == good


# ---------------------------------------------------------------------------
# output.backend enum validation (bugfix Issue 3 / VT-005 precedent): only "wtype" |
# "ydotool" | "null" are valid. A typo such as "wtyp" is a valid str but would otherwise
# flow into typing_backends.make_backend() and raise there — under systemd a
# Restart=on-failure crash-loop. Reject at load with a clear ValueError (TYPE correct,
# VALUE not — mirrors asr.device). make_backend() keeps its own ValueError as a 2nd gate.
# ---------------------------------------------------------------------------


def test_invalid_backend_value_raises():
    """bugfix Issue 3: a backend value outside {wtype, ydotool, auto, null} is rejected at load with a ValueError naming it."""
    for bad in ("wtyp", "xterm", "WTYPE", "", "gpu"):
        with pytest.raises(ValueError, match="backend"):
            VoiceTypingConfig.from_toml({"output": {"backend": bad}})


def test_valid_backend_values_load():
    """'wtype', 'ydotool', 'auto' and 'null' are the accepted backend values and round-trip through TOML."""
    for good in ("wtype", "ydotool", "auto", "null"):
        cfg = VoiceTypingConfig.from_toml({"output": {"backend": good}})
        assert cfg.output.backend == good


def test_legacy_tmux_backend_loads_as_ydotool():
    """BUG-001 / PRD 'Current output scope': legacy backend="tmux" loads as "ydotool" with
    NO tmux operations (never the "auto" focus router / TmuxBackend)."""
    cfg = VoiceTypingConfig.from_toml({"output": {"backend": "tmux"}})
    assert cfg.output.backend == "ydotool"
    # dispatch-level proof of "no tmux operations" (construction is pure: the ydotool
    # client object resolves its socket path only — no subprocess at construction).
    assert type(typing_backends.make_backend(cfg.output)).__name__ == "YdotoolBackend"
    # the alias can never satisfy the router-only seed: tmux + tmux_pane_seed=true raises
    # (the mapping runs first, so backend is already "ydotool" when the cross-field rule fires).
    with pytest.raises(ValueError, match="tmux_pane_seed"):
        VoiceTypingConfig.from_toml({"output": {"backend": "tmux", "tmux_pane_seed": True}})


def test_tmux_pane_seed_defaults_off():
    """Opt-in default: the pane seed is OFF — ordinary starts never read terminal output
    (PRD §4.8.1 A)."""
    assert VoiceTypingConfig().output.tmux_pane_seed is False


def test_tmux_pane_seed_rejects_non_bool():
    """BUG-007 class: a quoted "false"/"true" (str) or an int is not a bool — a truthy
    quoted string would silently invert the written intent. TypeError naming the key."""
    for bad in ("false", "true", 0, 1):
        with pytest.raises(TypeError, match="tmux_pane_seed"):
            OutputConfig(backend="auto", tmux_pane_seed=bad)


def test_tmux_pane_seed_requires_auto_backend():
    """Cross-field rule: tmux_pane_seed=true is only meaningful with the explicit focus
    router — any other backend raises a ValueError naming BOTH keys ("tmux" maps to
    "ydotool" first, so the alias can never satisfy the router-only seed)."""
    for backend in ("wtype", "ydotool", "null", "tmux"):
        with pytest.raises(ValueError, match="tmux_pane_seed") as excinfo:
            VoiceTypingConfig.from_toml(
                {"output": {"backend": backend, "tmux_pane_seed": True}}
            )
        assert 'backend = "auto"' in str(excinfo.value)


def test_tmux_pane_seed_true_with_auto_loads():
    """The opt-in pairing loads: backend="auto" + tmux_pane_seed=True keeps the flag set."""
    cfg = VoiceTypingConfig.from_toml({"output": {"backend": "auto", "tmux_pane_seed": True}})
    assert cfg.output.tmux_pane_seed is True


def test_tmux_pane_seed_false_with_any_backend_loads(tmp_path):
    """Explicit false round-trips through a real TOML file on a non-auto backend (the
    default path stays byte-identical) — mirrors the tmp_path bool neighbors above."""
    f = tmp_path / "c.toml"
    f.write_text('[output]\nbackend = "wtype"\ntmux_pane_seed = false\n', encoding="utf-8")
    cfg = VoiceTypingConfig.from_toml_file(f)
    assert cfg.output.tmux_pane_seed is False
    assert cfg.output.backend == "wtype"


# ---------------------------------------------------------------------------
# [output] delivery key (P1.M3.T3.S1; retired P1.M1.T1.S1, PRD §4.2sexies superseded):
# the ONLY accepted value is "stream-edit" (or the key omitted). The retired "bulk-text"
# experiment gets its own actionable migration ValueError at load (OutputConfig.__post_init__
# — the earliest boundary: it fires for BOTH direct construction and the from_toml overlay,
# before any daemon arming or backend construction). The old precondition triple
# (output.streaming/asr.graceful_stop/cancel.keypress_action) died with the value — its
# top-level gate was removed as unreachable dead code.
# ---------------------------------------------------------------------------


def test_invalid_delivery_value_raises():
    """A delivery value outside {stream-edit} is rejected at load with a ValueError naming it.

    Note the two distinct error classes: the exact retired token "bulk-text" gets the
    migration message (see test_bulk_text_is_rejected_with_migration_guidance); every OTHER
    unknown string is the plain typo-class error pinned here.
    """
    for bad in ("Bulk-Text", "stream", "bulk", "paste", "", "STREAM-EDIT"):
        with pytest.raises(ValueError, match="delivery"):
            VoiceTypingConfig.from_toml({"output": {"delivery": bad}})


def test_delivery_rejects_non_str():
    """A non-str delivery is a TYPE error (string-field precedent — bool fields reject int)."""
    for bad in (True, 1, 2.0, None, ["bulk-text"]):
        with pytest.raises(TypeError, match="delivery"):
            VoiceTypingConfig.from_toml({"output": {"delivery": bad}})


def test_valid_delivery_values_load():
    """delivery round-trips: "stream-edit" loads; the retired "bulk-text" now RAISES."""
    cfg = VoiceTypingConfig.from_toml({"output": {"delivery": "stream-edit"}})
    assert cfg.output.delivery == "stream-edit"
    with pytest.raises(ValueError, match="bulk-text"):
        VoiceTypingConfig.from_toml({"output": {"delivery": "bulk-text"}})


def test_default_delivery_is_stream_edit():
    """Default delivery is "stream-edit" (the only supported value; absent key behaves the same)."""
    assert VoiceTypingConfig().output.delivery == "stream-edit"


def test_bulk_text_is_rejected_with_migration_guidance():
    """bulk-text is RETIRED: the load-time ValueError names the value, says "retired", and
    gives BOTH remedies (remove the key / set "stream-edit") — actionable, not a bare typo
    error. This is the message a stale ~/.config config sees under systemd."""
    with pytest.raises(ValueError) as excinfo:
        VoiceTypingConfig.from_toml({"output": {"delivery": "bulk-text"}})
    msg = str(excinfo.value)
    assert "bulk-text" in msg
    assert "retired" in msg
    assert "remove" in msg
    assert "stream-edit" in msg


def test_bulk_text_rejected_as_direct_output_config():
    """The rejection lives in OutputConfig.__post_init__: DIRECT section construction (not
    just the from_toml overlay) cannot admit the retired value either — no construction
    path may produce a bulk-text OutputConfig."""
    with pytest.raises(ValueError, match="retired"):
        OutputConfig(delivery="bulk-text")


def test_bulk_text_rejected_even_with_former_valid_companions():
    """The old 'bulk-text + all-default companions' input (the precondition triple's happy
    path) now raises — the retirement is unconditional; the triple is moot."""
    with pytest.raises(ValueError, match="retired"):
        VoiceTypingConfig.from_toml({"output": {"delivery": "bulk-text"}})


def test_loader_boundary_never_builds_a_backend_for_retired_delivery(monkeypatch):
    """Boundary proof (fakes only — no subprocess, no daemon): a rejected config raises at
    LOAD, before any backend construction. The daemon's main() reaches
    typing_backends.make_backend() only AFTER VoiceTypingConfig.load() succeeds, so a
    make_backend recorder that would fail the test if invoked is never invoked."""
    import voice_typing.typing_backends as tb

    calls: list = []

    def _fail_backend(cfg):
        calls.append(cfg)
        raise AssertionError("make_backend must never be reached for a rejected config")

    monkeypatch.setattr(tb, "make_backend", _fail_backend, raising=True)
    with pytest.raises(ValueError, match="retired"):
        VoiceTypingConfig.from_toml({"output": {"delivery": "bulk-text"}})
    assert calls == []


def test_stream_edit_ignores_all_violations():
    """stream-edit loads with every former bulk precondition "violated" — the retirement
    rejects ONLY the exact retired token (no over-rejection of supported configs)."""
    cfg = VoiceTypingConfig.from_toml(
        {
            "output": {"delivery": "stream-edit", "streaming": False},
            "asr": {"graceful_stop": True},
            "cancel": {"keypress_action": "freeze"},
        }
    )
    assert cfg.output.delivery == "stream-edit"
    assert cfg.output.streaming is False
    assert cfg.asr.graceful_stop is True
    assert cfg.cancel.keypress_action == "freeze"


# ---------------------------------------------------------------------------
# [filter] load-time validation (validation Issue 4 / PRD §4.5 robustness).
# FilterConfig was the lone sub-config with no __post_init__; wrong-typed values crashed at runtime
# inside textproc.clean (called from on_final) instead of at load. Mirrors device/backend guards.
# ---------------------------------------------------------------------------


def test_filter_min_chars_wrong_type_raises():
    """validation Issue 4: a non-int [filter] min_chars is rejected at load with a TypeError naming it.

    Before the fix, min_chars = "two" loaded silently and textproc.clean raised
    TypeError: '<' not supported between 'int' and 'str' on EVERY final inside on_final.
    """
    for bad in ("two", 2.0, True, None, [2]):
        with pytest.raises(TypeError, match="min_chars"):
            VoiceTypingConfig.from_toml({"filter": {"min_chars": bad}})


def test_filter_blocklist_wrong_element_type_raises():
    """validation Issue 4: a non-str blocklist element is rejected at load with a TypeError naming the index.

    Before the fix, blocklist = [123] loaded silently and textproc.clean raised
    AttributeError: 'int' object has no attribute 'lower' on the blocklist check.
    """
    for bad in ([123], ["ok", 45], [True], [None]):
        with pytest.raises(TypeError, match=r"blocklist\["):
            VoiceTypingConfig.from_toml({"filter": {"blocklist": bad}})


def test_filter_valid_values_load():
    """validation Issue 4: valid [filter] values round-trip through TOML (regression guard for the new guard)."""
    cfg = VoiceTypingConfig.from_toml(
        {"filter": {"min_chars": 3, "blocklist": ["bye.", "thanks"]}}
    )
    assert cfg.filter.min_chars == 3
    assert cfg.filter.blocklist == ["bye.", "thanks"]



# ---------------------------------------------------------------------------
# [asr] lite_model (Rev 2 single-mode) — THE model: loaded once for partials + finals.
# Pinned here for parity with the other [asr] fields above: it is a PRD §4.5 default AND a
# __post_init__-validated str field.
# ---------------------------------------------------------------------------


def test_lite_model_round_trips_through_toml():
    """[asr] lite_model parses from TOML and overrides the default (Rev 2 single-mode)."""
    cfg = VoiceTypingConfig.from_toml({"asr": {"lite_model": "tiny.en"}})
    assert cfg.asr.lite_model == "tiny.en"               # overridden
    assert cfg.asr.language == "en"                      # other defaults kept


def test_lite_model_wrong_type_raises():
    """A non-string lite_model is rejected at load (mirrors the device type guard)."""
    for bad in (123, 12.0, True, None, ["small.en"]):
        with pytest.raises(TypeError, match="lite_model"):
            VoiceTypingConfig.from_toml({"asr": {"lite_model": bad}})


def test_lite_post_speech_silence_duration_round_trips_through_toml():
    """[asr] lite_post_speech_silence_duration parses from TOML and overrides the default (PRD §4.2ter)."""
    cfg = VoiceTypingConfig.from_toml({"asr": {"lite_post_speech_silence_duration": 0.3}})
    assert cfg.asr.lite_post_speech_silence_duration == 0.3   # overridden (0.8 default -> 0.3)


def test_lite_post_speech_silence_duration_wrong_type_raises():
    """A non-numeric lite_post_speech_silence_duration is rejected at load (mirrors the
    post_speech_silence_duration numeric guard; bool/str/None/list all raise TypeError)."""
    for bad in [True, "0.5", None, [0.5]]:
        with pytest.raises(TypeError, match="lite_post_speech_silence_duration"):
            VoiceTypingConfig.from_toml({"asr": {"lite_post_speech_silence_duration": bad}})


def test_none_for_float_field_raises():
    """None is not a valid numeric value -> TypeError (a common real-world wrong value)."""
    with pytest.raises(TypeError, match="auto_unload_idle_seconds"):
        VoiceTypingConfig.from_toml({"asr": {"auto_unload_idle_seconds": None}})


def test_valid_types_still_load():
    """Correctly-typed values load fine and override the defaults (no false positives)."""
    cfg = VoiceTypingConfig.from_toml(
        {"asr": {"auto_stop_idle_seconds": 30.0, "post_speech_silence_duration": 0.6}}
    )
    assert cfg.asr.auto_stop_idle_seconds == 30.0
    assert cfg.asr.post_speech_silence_duration == 0.6


def test_int_accepted_for_float():
    """A bare int is acceptable for a float field (TOML allows bare integers); not coerced."""
    cfg = VoiceTypingConfig.from_toml({"asr": {"auto_stop_idle_seconds": 30}})
    assert cfg.asr.auto_stop_idle_seconds == 30
    assert isinstance(cfg.asr.auto_stop_idle_seconds, int)  # accepted as-is, not coerced to float


def test_notify_ms_wrong_type_raises():
    """FeedbackConfig.notify_ms: a float/bool/str is rejected at load (same Issue 4 fix); int OK."""
    for bad in (2500.0, True, "2500"):
        with pytest.raises(TypeError, match="notify_ms"):
            VoiceTypingConfig.from_toml({"feedback": {"notify_ms": bad}})
    cfg = VoiceTypingConfig.from_toml({"feedback": {"notify_ms": 9999}})
    assert cfg.feedback.notify_ms == 9999


def test_from_toml_file_reads_toml(tmp_path):
    """from_toml_file parses a real TOML file (binary mode — tomllib requirement)."""
    f = tmp_path / "c.toml"
    f.write_text(
        '[asr]\nlanguage = "fr"\n[output]\nbackend = "null"\n',
        encoding="utf-8",
    )
    cfg = VoiceTypingConfig.from_toml_file(f)
    assert cfg.asr.language == "fr"
    assert cfg.output.backend == "null"


def test_invalid_toml_propagates(tmp_path):
    """Malformed TOML raises tomllib.TOMLDecodeError (fail loud, not silent default)."""
    import tomllib

    f = tmp_path / "bad.toml"
    f.write_text('bad = "unterminated string\n', encoding="utf-8")
    with pytest.raises(tomllib.TOMLDecodeError):
        VoiceTypingConfig.from_toml_file(f)


# ---------------------------------------------------------------------------
# load(path=None) — the PRD §4.5 search order
# ---------------------------------------------------------------------------

def test_load_with_explicit_path_bypasses_search(tmp_path):
    """load(path=...) loads that one file and skips the search order."""
    f = tmp_path / "explicit.toml"
    f.write_text('[asr]\ndevice = "cpu"\n', encoding="utf-8")
    cfg = VoiceTypingConfig.load(f)
    assert cfg.asr.device == "cpu"
    assert cfg.asr.lite_model == "small.en"  # non-overridden default kept


def test_search_order_xdg_wins_over_repo(tmp_path, monkeypatch):
    """PRD §4.5: XDG config wins over repo config when BOTH exist."""
    xdg_file = tmp_path / "xdg.toml"
    repo_file = tmp_path / "repo.toml"
    xdg_file.write_text('[asr]\nlanguage = "de"\n', encoding="utf-8")   # XDG marker
    repo_file.write_text('[asr]\nlanguage = "ja"\n', encoding="utf-8")  # repo marker
    monkeypatch.setattr(cfgmod, "_xdg_config_path", lambda: str(xdg_file))
    monkeypatch.setattr(cfgmod, "_repo_config_path", lambda: str(repo_file))
    cfg = VoiceTypingConfig.load(None)
    assert cfg.asr.language == "de"  # XDG won


def test_search_order_repo_used_when_xdg_absent(tmp_path, monkeypatch):
    """When the XDG candidate does not exist, the repo candidate is used."""
    repo_file = tmp_path / "repo.toml"
    repo_file.write_text('[asr]\nlanguage = "ja"\n', encoding="utf-8")
    monkeypatch.setattr(cfgmod, "_xdg_config_path", lambda: str(tmp_path / "missing-xdg.toml"))
    monkeypatch.setattr(cfgmod, "_repo_config_path", lambda: str(repo_file))
    cfg = VoiceTypingConfig.load(None)
    assert cfg.asr.language == "ja"


def test_search_order_missing_file_falls_back_to_defaults(tmp_path, monkeypatch):
    """No candidate exists → built-in dataclass defaults (NOT an error)."""
    monkeypatch.setattr(cfgmod, "_xdg_config_path", lambda: str(tmp_path / "no-xdg.toml"))
    monkeypatch.setattr(cfgmod, "_repo_config_path", lambda: str(tmp_path / "no-repo.toml"))
    cfg = VoiceTypingConfig.load(None)
    assert cfg == VoiceTypingConfig()  # pure defaults


def test_xdg_config_path_falls_back_to_home_when_unset(monkeypatch):
    """XDG_CONFIG_HOME unset/empty → ~/.config/voice-typing/config.toml (XDG spec)."""
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    expected = os.path.join(os.path.expanduser("~/.config"), "voice-typing", "config.toml")
    assert cfgmod._xdg_config_path() == expected


def test_xdg_config_path_respects_env(monkeypatch):
    """XDG_CONFIG_HOME set → used verbatim (with the voice-typing/config.toml suffix)."""
    monkeypatch.setenv("XDG_CONFIG_HOME", "/custom/xdg")
    assert cfgmod._xdg_config_path() == "/custom/xdg/voice-typing/config.toml"


# ---------------------------------------------------------------------------
# FeedbackConfig.resolved_state_file() — lazy XDG_RUNTIME_DIR resolution
# ---------------------------------------------------------------------------

def test_resolved_state_file_uses_xdg_runtime_dir(monkeypatch):
    """Empty state_file + XDG_RUNTIME_DIR set → <RUNTIME>/voice-typing/state.json."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    assert FeedbackConfig().resolved_state_file() == "/run/user/1000/voice-typing/state.json"


def test_resolved_state_file_explicit_path_returned_as_is():
    """Non-empty state_file is returned verbatim (no XDG resolution)."""
    fb = FeedbackConfig(state_file="/tmp/custom-state.json")
    assert fb.resolved_state_file() == "/tmp/custom-state.json"


def test_resolved_state_file_raises_when_xdg_runtime_unset(monkeypatch):
    """Empty state_file + XDG_RUNTIME_DIR unset → RuntimeError (no safe default)."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    with pytest.raises(RuntimeError):
        FeedbackConfig().resolved_state_file()


# ---------------------------------------------------------------------------
# Module-level load() wrapper
# ---------------------------------------------------------------------------

def test_module_level_load_matches_classmethod(tmp_path, monkeypatch):
    """voice_typing.config.load() is a thin wrapper over VoiceTypingConfig.load()."""
    monkeypatch.setattr(cfgmod, "_xdg_config_path", lambda: str(tmp_path / "x.toml"))
    monkeypatch.setattr(cfgmod, "_repo_config_path", lambda: str(tmp_path / "r.toml"))
    assert cfgmod.load() == VoiceTypingConfig()


# ---------------------------------------------------------------------------
# [log] config (P1.M4.T1.S3 — daemon logging verbosity)
# ---------------------------------------------------------------------------

def test_log_config_default_and_override():
    """LogConfig.level defaults to INFO and round-trips through TOML (PRD §4.2)."""
    from voice_typing.config import LogConfig, VoiceTypingConfig
    assert VoiceTypingConfig().log.level == "INFO"
    assert LogConfig(level="DEBUG").level == "DEBUG"
    # round-trips through TOML
    cfg = VoiceTypingConfig.from_toml({"log": {"level": "DEBUG"}})
    assert cfg.log.level == "DEBUG"


# ---------------------------------------------------------------------------
# Numeric RANGE validation (BUG-007 / P1.M2.T2.S2) — type guard first, range second.
#
# The defect: correctly-TYPED but invalid VALUES loaded silently (duck_volume_pct=500,
# a negative silence duration, inf/nan, notify_ms=-1) and flowed into wpctl / the
# endpointer / hyprctl notify far from the config mistake. The fix: ValueError naming
# section + key + accepted range, AFTER each field's existing TypeError guard —
# mirroring the in-file device VALUE precedent (VT-005). No clamping, no coercion:
# values are rejected, not repaired; int durations stay int; 15.0 stays a TypeError.
# ---------------------------------------------------------------------------


def test_duck_volume_pct_range_rejects():
    """duck_volume_pct outside 0..100 raises a field-qualified ValueError (BUG-007)."""
    from voice_typing.config import AudioConfig

    for bad in (500, -5, 101, -1):
        with pytest.raises(ValueError, match="duck_volume_pct"):
            AudioConfig(duck_volume_pct=bad)
        with pytest.raises(ValueError, match="duck_volume_pct"):
            VoiceTypingConfig.from_toml({"audio": {"duck_volume_pct": bad}})


def test_duck_volume_pct_boundaries_load():
    """0 and 100 are valid percentages and are preserved exactly."""
    from voice_typing.config import AudioConfig

    assert AudioConfig(duck_volume_pct=0).duck_volume_pct == 0
    assert AudioConfig(duck_volume_pct=100).duck_volume_pct == 100
    cfg = VoiceTypingConfig.from_toml({"audio": {"duck_volume_pct": 100}})
    assert cfg.audio.duck_volume_pct == 100


def test_post_speech_durations_reject_negative_inf_nan():
    """Both ASR silence durations reject negatives AND inf/-inf/nan (math.isfinite)."""
    for key in ("post_speech_silence_duration", "lite_post_speech_silence_duration"):
        for bad in (-0.5, -1, float("inf"), float("-inf"), float("nan")):
            with pytest.raises(ValueError, match=key):
                AsrConfig(**{key: bad})


def test_post_speech_durations_boundaries_load_types_preserved():
    """0 / 0.5 / 1 / 2.5 load; an int duration stays int (no coercion — Critical #3)."""
    asr = AsrConfig(
        post_speech_silence_duration=0,
        lite_post_speech_silence_duration=2.5,
    )
    assert asr.post_speech_silence_duration == 0
    assert isinstance(asr.post_speech_silence_duration, int)  # never coerced to float
    assert asr.lite_post_speech_silence_duration == 2.5
    # int 1 for the lite duration too (accepted int/float convention kept):
    assert AsrConfig(lite_post_speech_silence_duration=1).lite_post_speech_silence_duration == 1


def test_durations_have_no_upper_bound():
    """An intentionally long gate is legitimate — only finiteness+nonnegativity checked."""
    AsrConfig(post_speech_silence_duration=3600.0, lite_post_speech_silence_duration=7200)


def test_notify_ms_range_rejects():
    """notify_ms < 0 raises a field-qualified ValueError; 0 is a valid 'no duration'."""
    for bad in (-1, -2500):
        with pytest.raises(ValueError, match="notify_ms"):
            FeedbackConfig(notify_ms=bad)
        with pytest.raises(ValueError, match="notify_ms"):
            VoiceTypingConfig.from_toml({"feedback": {"notify_ms": bad}})
    assert FeedbackConfig(notify_ms=0).notify_ms == 0


def test_type_guard_precedes_range_check():
    """Wrong types raise the EXISTING TypeError and never reach the range comparison."""
    from voice_typing.config import AudioConfig

    with pytest.raises(TypeError, match="post_speech_silence_duration"):
        AsrConfig(post_speech_silence_duration="x")  # never reaches isfinite
    with pytest.raises(TypeError, match="post_speech_silence_duration"):
        AsrConfig(post_speech_silence_duration=None)
    with pytest.raises(TypeError, match="duck_volume_pct"):
        AudioConfig(duck_volume_pct=True)  # bool is an int subclass — still rejected
    with pytest.raises(TypeError, match="duck_volume_pct"):
        AudioConfig(duck_volume_pct=15.0)  # float stays rejected — type NOT widened
    with pytest.raises(TypeError, match="notify_ms"):
        FeedbackConfig(notify_ms="2500")
    with pytest.raises(TypeError, match="notify_ms"):
        FeedbackConfig(notify_ms=True)


def test_range_repro_through_toml_file(tmp_path):
    """The literal TOML repro (research §1): the typo'd file now fails at load."""
    f = tmp_path / "c.toml"
    f.write_text("[audio]\nduck_volume_pct = 500\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duck_volume_pct"):
        VoiceTypingConfig.from_toml_file(f)
    f.write_text("[asr]\npost_speech_silence_duration = -0.5\n", encoding="utf-8")
    with pytest.raises(ValueError, match="post_speech_silence_duration"):
        VoiceTypingConfig.from_toml_file(f)
    f.write_text("[feedback]\nnotify_ms = -1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="notify_ms"):
        VoiceTypingConfig.from_toml_file(f)


def test_defaults_unchanged_by_range_validation():
    """The four shipped defaults are all IN range and unchanged: 15 / 0.6 / 0.8 / 2500."""
    cfg = VoiceTypingConfig()
    assert cfg.audio.duck_volume_pct == 15
    assert cfg.asr.post_speech_silence_duration == 0.6
    assert cfg.asr.lite_post_speech_silence_duration == 0.8
    assert cfg.feedback.notify_ms == 2500


def test_disabled_sentinels_untouched():
    """auto_stop_idle_seconds=0 / auto_unload_idle_seconds=0 ('disabled') still load. A NEGATIVE
    auto-stop is now rejected: BUG-004 (P1.M2.T1.S2) consolidated the five-duration range guard
    — this test previously pinned the old 'no check' boundary; the boundary moved with the PRD
    (a typo'd -1 must surface loudly at load, not as a runtime failure)."""
    AsrConfig(auto_stop_idle_seconds=0, auto_unload_idle_seconds=0)
    with pytest.raises(ValueError, match="auto_stop_idle_seconds"):
        AsrConfig(auto_stop_idle_seconds=-1)


def test_realtime_processing_pause_still_typed_not_ranged():
    """realtime_processing_pause keeps its type guard, and since BUG-004 (P1.M2.T1.S2) it ALSO
    carries the uniform five-duration range guard (finite, >= 0 — the earlier task's 'no range
    rule here' boundary moved when the consolidation landed; the TYPE check is unchanged)."""
    AsrConfig(realtime_processing_pause=0.15)
    with pytest.raises(TypeError, match="realtime_processing_pause"):
        AsrConfig(realtime_processing_pause="0.15")
    with pytest.raises(ValueError, match="realtime_processing_pause"):
        AsrConfig(realtime_processing_pause=-0.15)


# ---------------------------------------------------------------------------
# BUG-004 (P1.M2.T1.S1): [feedback] state_file type + [filter] min_chars range
# ---------------------------------------------------------------------------

def test_state_file_wrong_type_raises():
    """A non-str [feedback] state_file is rejected at LOAD with a TypeError naming it — including
    FALSEY non-strings (False/0/[]), which a truthiness check would wave through. '' stays valid."""
    for bad in (123, 1.5, True, False, [], ["/tmp/x"]):
        with pytest.raises(TypeError, match="state_file"):
            FeedbackConfig(state_file=bad)
        with pytest.raises(TypeError, match="state_file"):
            VoiceTypingConfig.from_toml({"feedback": {"state_file": bad}})
    with pytest.raises(TypeError, match="state_file"):  # None is not a TOML value — direct only
        FeedbackConfig(state_file=None)


def test_state_file_empty_string_still_lazy_and_nonempty_verbatim(monkeypatch):
    """Valid strings are unchanged: '' -> lazy XDG resolution (RuntimeError when unset); nonempty -> verbatim."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    assert FeedbackConfig(state_file="").resolved_state_file() == "/run/user/1000/voice-typing/state.json"
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    with pytest.raises(RuntimeError):
        FeedbackConfig(state_file="").resolved_state_file()
    assert FeedbackConfig(state_file="/tmp/custom.json").resolved_state_file() == "/tmp/custom.json"


def test_min_chars_negative_raises_value_error():
    """min_chars < 0 is a correct TYPE with a disallowed VALUE -> field-named ValueError; 0 stays valid."""
    for bad in (-1, -999):
        with pytest.raises(ValueError, match="min_chars"):
            FilterConfig(min_chars=bad)
        with pytest.raises(ValueError, match="min_chars"):
            VoiceTypingConfig.from_toml({"filter": {"min_chars": bad}})
    assert FilterConfig(min_chars=0).min_chars == 0
    assert VoiceTypingConfig.from_toml({"filter": {"min_chars": 0}}).filter.min_chars == 0


def test_min_chars_type_guard_precedes_range():
    """Wrong types raise the EXISTING TypeError and never reach the range comparison."""
    for bad in ("two", 2.0, True):
        with pytest.raises(TypeError, match="min_chars"):
            VoiceTypingConfig.from_toml({"filter": {"min_chars": bad}})


def test_state_file_and_min_chars_repro_through_toml_file(tmp_path):
    """The actual from_toml_file boundary: two invalid files fail with field-named errors; a valid one loads."""
    def _load(text):
        p = tmp_path / "c.toml"
        p.write_text(text, encoding="utf-8")
        return VoiceTypingConfig.from_toml_file(p)
    with pytest.raises(TypeError, match="state_file"):
        _load('[feedback]\nstate_file = 123\n')
    with pytest.raises(ValueError, match="min_chars"):
        _load("[filter]\nmin_chars = -1\n")
    ok = _load('[feedback]\nstate_file = ""\n[filter]\nmin_chars = 0\n')
    assert ok.feedback.state_file == "" and ok.filter.min_chars == 0


# --- BUG-004 (P1.M2.T1.S2): ALL five ASR durations are finite nonnegative ----------------------
# The two post-speech silence fields were already guarded (BUG-007); the three cadence/idle
# fields were not — realtime_processing_pause = -0.15 / auto_stop_idle_seconds = nan /
# auto_unload_idle_seconds = inf all LOADED and failed at runtime (nan makes every idle
# comparison false-y → immediate auto-stop). One uniform contract: int or float (bool excluded
# — the type loop above), FINITE and NONNEGATIVE, no upper bound; zero is valid (0 disables the
# idle clocks). Finiteness is INT-AWARE: an int is finite by definition, so a very large TOML
# integer must load (math.isfinite(10**400) would raise OverflowError).

_ALL_DURATIONS = (
    "post_speech_silence_duration",
    "lite_post_speech_silence_duration",
    "realtime_processing_pause",
    "auto_stop_idle_seconds",
    "auto_unload_idle_seconds",
)


@pytest.mark.parametrize("key", _ALL_DURATIONS)
@pytest.mark.parametrize("bad", [-0.5, -1, float("inf"), float("-inf"), float("nan")])
def test_all_durations_reject_negative_inf_nan(key, bad):
    """A correct TYPE with a bad VALUE → field-named ValueError, direct AND from_toml (BUG-004 item 2)."""
    with pytest.raises(ValueError, match=key):
        AsrConfig(**{key: bad})
    with pytest.raises(ValueError, match=key):
        VoiceTypingConfig.from_toml({"asr": {key: bad}})


@pytest.mark.parametrize("key", _ALL_DURATIONS)
@pytest.mark.parametrize("literal", ["nan", "inf", "-inf", "-0.5"])
def test_all_durations_reject_through_real_toml_file(tmp_path, key, literal):
    """The ACTUAL from_toml_file boundary: TOML-native nan/inf/-inf and a negative literal are rejected."""
    p = tmp_path / "c.toml"
    p.write_text(f"[asr]\n{key} = {literal}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=key):
        VoiceTypingConfig.from_toml_file(p)


@pytest.mark.parametrize("key", _ALL_DURATIONS)
def test_duration_type_guard_precedes_range(key):
    """bool/str (and None, direct only) raise the EXISTING field-named TypeError — never reach the range check."""
    for bad in (True, "thirty", None):
        with pytest.raises(TypeError, match=key):
            AsrConfig(**{key: bad})
    for bad in (True, "thirty"):  # None is not a TOML value
        with pytest.raises(TypeError, match=key):
            VoiceTypingConfig.from_toml({"asr": {key: bad}})


@pytest.mark.parametrize("key", _ALL_DURATIONS)
def test_all_durations_accept_zero_positive_int_and_float(key):
    """0 (idle-disable), 0.0, 1, 2.5, 3600, 1800.0 load; int values stay int (never coerced)."""
    for good in (0, 0.0, 1, 2.5, 3600, 1800.0):
        asr = AsrConfig(**{key: good})
        assert getattr(asr, key) == good and type(getattr(asr, key)) is type(good)
    assert VoiceTypingConfig.from_toml({"asr": {key: 0}}).asr.__dict__[key] == 0  # zero-disable kept


def test_duration_very_large_int_loads_without_overflow_error(tmp_path):
    """architecture/prompt_and_config.md: 'Very large int conversion should not leak an unexpected
    OverflowError' — an int is finite BY DEFINITION; math.isfinite(10**400) would raise OverflowError."""
    huge = 10 ** 400
    assert AsrConfig(auto_unload_idle_seconds=huge).auto_unload_idle_seconds == huge  # direct
    p = tmp_path / "c.toml"
    p.write_text(f"[asr]\nauto_unload_idle_seconds = {huge}\n", encoding="utf-8")  # real TOML integer
    assert VoiceTypingConfig.from_toml_file(p).asr.auto_unload_idle_seconds == huge


def test_all_durations_have_no_upper_bound():
    """An intentionally long gate/idle is legitimate — only finiteness + nonnegativity are checked."""
    AsrConfig(
        post_speech_silence_duration=3600.0,
        lite_post_speech_silence_duration=7200,
        realtime_processing_pause=10.0,
        auto_stop_idle_seconds=86400.0,
        auto_unload_idle_seconds=1e9,
    )


# ---------------------------------------------------------------------------
# asr.compute_type / asr.language enum validation (BUG-004 part 4 / P1.M2.T1.S3):
# version-sourced static vocabularies — CTranslate2 4.8.1 compute types (docs +
# the runtime parser alias `float`) and faster-whisper 1.2.1 _LANGUAGE_CODES
# (verbatim, incl. `yue`) ∪ {""} for auto-detection. A typo is a valid str (it
# passes the type guard above) that used to fail at FIRST ARM inside
# faster-whisper/CTranslate2 — far from the config mistake. Reject at load with a
# field-named ValueError (TYPE correct, VALUE not — the asr.device precedent),
# AFTER the TypeError guards. No trimming, no case-folding, no `auto` language
# alias: "" is the only auto-detection spelling (prompt_engine forwards
# `language or None`).
# ---------------------------------------------------------------------------


def test_compute_type_valid_spellings_load():
    """All 11 CTranslate2 4.8.1 compute-type spellings load, incl. the docs-omitted
    runtime parser alias `float`."""
    for good in (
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
        "float",
    ):
        cfg = VoiceTypingConfig.from_toml({"asr": {"compute_type": good}})
        assert cfg.asr.compute_type == good


def test_compute_type_invalid_values_rejected():
    """A mistyped/unknown compute_type is rejected at load with a ValueError naming
    [asr] compute_type (bounded hint — a few examples, not the whole list). No
    trimming, no case-folding."""
    for bad in ("float8", "zzz", "float16 ", "Float16", "fp16", ""):
        with pytest.raises(ValueError, match=r"\[asr\] compute_type"):
            VoiceTypingConfig.from_toml({"asr": {"compute_type": bad}})


def test_language_valid_codes_load():
    """faster-whisper 1.2.1 language codes load (incl. `yue`, which ISO-639-1-only
    lists omit); "" is valid = auto-detection and round-trips verbatim."""
    for good in ("en", "yue", "de", "af", "zh", ""):
        cfg = VoiceTypingConfig.from_toml({"asr": {"language": good}})
        assert cfg.asr.language == good


def test_language_invalid_values_rejected():
    """A non-code language value is rejected at load with a ValueError naming
    [asr] language. No `auto` alias, no trimming, no case-folding."""
    for bad in ("zzz", "auto", "EN", " en", "english"):
        with pytest.raises(ValueError, match=r"\[asr\] language"):
            VoiceTypingConfig.from_toml({"asr": {"language": bad}})


def test_enum_value_errors_cite_source_versions():
    """The bounded hints name the source versions (CTranslate2 4.8.1 /
    faster-whisper 1.2.1) so an operator knows which vocabulary applies."""
    with pytest.raises(ValueError, match=r"CTranslate2 4\.8\.1"):
        VoiceTypingConfig.from_toml({"asr": {"compute_type": "float8"}})
    with pytest.raises(ValueError, match=r"faster-whisper 1\.2\.1"):
        VoiceTypingConfig.from_toml({"asr": {"language": "zzz"}})


def test_type_errors_still_precede_enum_value_errors():
    """(c) ORDER: a non-str value for either field still raises the existing
    TypeError (the type guard loop) — never the new ValueError."""
    with pytest.raises(TypeError, match="compute_type"):
        VoiceTypingConfig.from_toml({"asr": {"compute_type": 123}})
    with pytest.raises(TypeError, match="language"):
        VoiceTypingConfig.from_toml({"asr": {"language": None}})


def test_config_validation_imports_no_asr_packages(monkeypatch):
    """CRITICAL #4: load-time validation uses STATIC tables — faster_whisper /
    ctranslate2 must never be imported to discover vocabulary (valid AND
    invalid loads both stay import-pure)."""
    import sys

    for bad in ({"compute_type": "float8"}, {"language": "zzz"}, {"compute_type": "float16"}):
        monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
        try:
            VoiceTypingConfig.from_toml({"asr": dict(bad)})
        except ValueError:
            pass  # the rejection path must stay import-pure too
    assert "faster_whisper" not in sys.modules
    assert "ctranslate2" not in sys.modules


def test_shipped_config_toml_passes_enum_validation():
    """(d) PARITY: the repo's shipped config.toml (en + float16) loads unchanged
    under the new guards."""
    cfg = VoiceTypingConfig.from_toml_file(cfgmod._repo_config_path())
    assert cfg.asr.language == "en"
    assert cfg.asr.compute_type == "float16"

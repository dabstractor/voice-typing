"""Unit tests for voice_typing.daemon — cfg_to_kwargs + build_recorder wiring (P1.M4.T1.S1).

NO real RealtimeSTT / NO model load / NO CUDA / NO real feedback.py dependency:
  - cfg_to_kwargs is tested directly (pure dict; cuda_check.resolve_device_and_models is mocked).
  - _construct (build_recorder's testable core) is tested with a _FakeRecorder that captures **kwargs.
  - _filter_kwargs_to_signature is tested with strict fakes (drop path) + a **kwargs fake (accept-all).
  - callbacks are tested by calling _build_callbacks(_FakeFeedback())[name](...) and asserting state.

Decoupled from the in-progress feedback.py (P1.M3.T2.S1): a _FakeFeedback stub records calls instead
of importing voice_typing.feedback. Decoupled from RealtimeSTT: _construct takes a fake recorder class.

Run:
    cd /home/dustin/projects/voice-typing
    .venv/bin/python -m pytest tests/test_daemon.py -v
"""

from __future__ import annotations

import logging
import re
from typing import Callable

import pytest

from voice_typing import daemon
from voice_typing.config import AsrConfig, VoiceTypingConfig

from conftest import hermetic_cfg  # P1.M1.T1.S2: shared hermetic cfg builder (config-only)


# ---------------------------------------------------------------------------
# Stubs — duck-typed stand-ins so tests never import RealtimeSTT or feedback.py.
# ---------------------------------------------------------------------------


class _FakeFeedback:
    """Records update_partial/set_phase/notify calls. Matches the Feedback contract S1+ wires."""

    def __init__(self) -> None:
        self.partials: list[str] = []
        self.phases: list[str] = []
        self.notifies: list[str] = []
        self.modes: list[str] = []

    def update_partial(self, text: str) -> None:
        self.partials.append(text)

    def set_phase(self, phase: str) -> None:
        self.phases.append(phase)

    def snapshot(self) -> dict:  # mirror Feedback.snapshot (status_snapshot reads it)
        return {"phase": self.phases[-1] if self.phases else "unloaded"}

    def set_models_loaded(
        self, loaded: bool
    ) -> None:  # P1.M2.T2.S1: mirror Feedback contract (no-op stub)
        pass

    def set_mode(
        self, mode: str
    ) -> None:  # PRD §4.2ter: mirror Feedback.set_mode (no-op stub)
        self.modes.append(mode)

    def notify(self, msg: str) -> None:  # cold-load UX popup (mirrors Feedback.notify)
        self.notifies.append(msg)


class _FakeRecorder:
    """Accepts ANY kwargs (VAR_KEYWORD) and captures them. Filter returns all verbatim."""

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = dict(kwargs)


class _StrictFakeRecorder:
    """Explicit param list (no **kwargs) missing most of our kwargs -> exercises the DROP path."""

    # Accepts only these three of our kwargs; everything else must be filtered out.
    def __init__(self, model: str = "", language: str = "", device: str = "") -> None:
        self.kwargs = {"model": model, "language": language, "device": device}


class _PlainPartialFakeRecorder:
    """Explicit signature INCLUDING the plain partial key (no **kwargs): the filter KEEPS it
    (the partial_source='plain' build-success case — build ⟹ the key survived)."""

    def __init__(
        self,
        model: str = "",
        on_realtime_transcription_update: "Callable[[str], None] | None" = None,
    ) -> None:
        self.kwargs = {
            "model": model,
            "on_realtime_transcription_update": on_realtime_transcription_update,
        }


class _StabilizedOnlyFakeRecorder:
    """Explicit signature WITHOUT the plain key (no **kwargs): the filter DROPS
    on_realtime_transcription_update — the ineffective-selection rejection case."""

    def __init__(
        self,
        model: str = "",
        on_realtime_transcription_stabilized: "Callable[[str], None] | None" = None,
    ) -> None:
        self.kwargs = {
            "model": model,
            "on_realtime_transcription_stabilized": on_realtime_transcription_stabilized,
        }


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _cuda_resolve(monkeypatch, mapping: dict[str, str]) -> None:
    """Force voice_typing.cuda_check.resolve_device_and_models onto a deterministic path.

    Faithfully emulates the real function's contract so cfg-derived values still flow
    through on the cuda path:
      - cuda path (mapping is CUDA_DEFAULTS): echo the caller's `defaults` (built from cfg),
        exactly as the real function does when is_cuda_available() is True. This is what lets
        the passthrough test observe custom model/device values.
      - cpu path (mapping is CPU_FALLBACK): ignore `defaults` and return CPU_FALLBACK verbatim,
        exactly as the real function does when CUDA is absent (the PRD §4.4 hard override).
    """
    is_fallback = mapping is daemon.cuda_check.CPU_FALLBACK

    def _resolve(defaults=None):
        if is_fallback:
            return dict(mapping)
        # cuda path: the real function returns dict(defaults) — honor cfg-derived values.
        return dict(defaults) if defaults is not None else dict(mapping)

    monkeypatch.setattr(daemon.cuda_check, "resolve_device_and_models", _resolve)


@pytest.fixture
def cfg() -> VoiceTypingConfig:
    return VoiceTypingConfig()


# ---------------------------------------------------------------------------
# cfg_to_kwargs — keys + model/timing identity
# ---------------------------------------------------------------------------


def test_cfg_to_kwargs_keys_are_exactly_the_non_callback_set(cfg, monkeypatch):
    _cuda_resolve(
        monkeypatch, daemon.cuda_check.CUDA_DEFAULTS
    )  # hermetic: avoid the real cuda_check probe
    kw = daemon.cfg_to_kwargs(cfg)
    # No on_* callbacks here (they are wired in build_recorder).
    assert not any(k.startswith("on_") for k in kw), sorted(kw)
    expected = {
        "model",
        "realtime_model_type",
        "language",
        "device",
        "compute_type",
        "realtime_processing_pause",
        "post_speech_silence_duration",
        "enable_realtime_transcription",
        "use_main_model_for_realtime",
        "min_length_of_recording",
        "min_gap_between_recordings",
        "silero_sensitivity",
        "webrtc_sensitivity",
        "silero_backend",
        "spinner",
        "use_microphone",
        "ensure_sentence_starting_uppercase",
        "ensure_sentence_ends_with_period",
        "no_log_file",
    }
    assert set(kw) == expected, sorted(set(kw) ^ expected)


def test_cfg_to_kwargs_single_model_fills_both_slots(cfg):
    """Rev 2 single-mode (PRD §4.2quater): ONE model fills BOTH the model + realtime_model_type slots.

    cfg_to_kwargs maps resolved["model"] (cuda_check's resolution) to BOTH slots and sets
    use_main_model_for_realtime=True — verified against RealtimeSTT v1.0.2 to SKIP the separate
    realtime-engine init, so the single model is the only one ever constructed. The endpointer
    silence gate is cfg.asr.lite_post_speech_silence_duration. Passing resolved= skips the
    cuda_check probe, so this is deterministic with NO CUDA and NO monkeypatch.
    """
    kw = daemon.cfg_to_kwargs(
        cfg, resolved={"device": "cuda", "compute_type": "float32", "model": "small.en"}
    )
    assert kw["model"] == "small.en"
    assert kw["realtime_model_type"] == "small.en"
    assert (
        kw["use_main_model_for_realtime"] is True
    )  # skips the separate realtime engine
    assert (
        kw["post_speech_silence_duration"] == cfg.asr.lite_post_speech_silence_duration
    )
    assert kw["device"] == "cuda" and kw["compute_type"] == "float32"
    assert kw["language"] == cfg.asr.language


def test_cfg_to_kwargs_cuda_path(cfg, monkeypatch):
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    kw = daemon.cfg_to_kwargs(cfg)
    assert kw["device"] == "cuda"
    assert kw["compute_type"] == "float16"  # the shipped AsrConfig.compute_type default (config.py)
    assert kw["model"] == "small.en"
    assert kw["realtime_model_type"] == "small.en"


def test_cfg_to_kwargs_cpu_fallback(cfg, monkeypatch):
    _cuda_resolve(monkeypatch, daemon.cuda_check.CPU_FALLBACK)
    kw = daemon.cfg_to_kwargs(cfg)
    assert kw["device"] == "cpu"
    assert kw["compute_type"] == "int8"
    assert kw["model"] == "tiny.en"
    assert kw["realtime_model_type"] == "tiny.en"


def test_cfg_to_kwargs_cpu_resolved_tiny_en_both_slots(cfg):
    """CPU resolved → tiny.en fills BOTH slots (P1.M1.T2.S2 end state).

    The CPU substitute (tiny.en) comes from cuda_check's CPU_FALLBACK wholesale override — the
    daemon maps resolved["model"] to both slots verbatim. Passing resolved=CPU_FALLBACK skips
    the cuda_check probe, so this is deterministic with NO CUDA and NO monkeypatch.
    use_main_model_for_realtime stays True (one-model guarantee holds on CPU too).
    """
    kw = daemon.cfg_to_kwargs(cfg, resolved=dict(daemon.cuda_check.CPU_FALLBACK))
    assert kw["model"] == "tiny.en" and kw["realtime_model_type"] == "tiny.en"
    assert kw["device"] == "cpu" and kw["compute_type"] == "int8"
    assert kw["use_main_model_for_realtime"] is True


def test_cfg_to_kwargs_never_discriminates_model_on_device(cfg):
    """The CPU mapping lives ONLY in cuda_check's CPU_FALLBACK — never in the daemon.

    cfg_to_kwargs fills both slots from resolved["model"] VERBATIM; it must NOT swap the model
    based on resolved["device"] (the old daemon-side tiny.en-if-cpu discrimination is deleted).
    An inconsistent-but-possible resolved dict (device=cpu, model=small.en) flows through as-is.
    """
    kw = daemon.cfg_to_kwargs(
        cfg, resolved={"device": "cpu", "compute_type": "int8", "model": "small.en"}
    )
    assert kw["model"] == "small.en" and kw["realtime_model_type"] == "small.en"


def test_cfg_to_kwargs_uses_lite_post_speech_silence_duration(cfg, monkeypatch):
    """§4.2quater: the single recorder's endpointer silence gate IS lite_post_speech_silence_duration.

    Pins: (a) the default (0.8) reaches the kwargs (post_speech_silence_duration stays in
    config.toml for §4.6 schema stability but is no longer consumed here); (b) an override flows
    through.
    """
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    # (a) default:
    assert (
        daemon.cfg_to_kwargs(cfg)["post_speech_silence_duration"]
        == cfg.asr.lite_post_speech_silence_duration
        == 0.8
    )
    # (b) override flows through (cfg fixture is function-scoped -> safe to mutate):
    cfg.asr.lite_post_speech_silence_duration = 0.3
    assert daemon.cfg_to_kwargs(cfg)["post_speech_silence_duration"] == 0.3


def test_cfg_to_kwargs_fixed_values(cfg, monkeypatch):
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    kw = daemon.cfg_to_kwargs(cfg)
    assert kw["enable_realtime_transcription"] is True
    assert (
        kw["use_main_model_for_realtime"] is True
    )  # Rev 2: the ONE model also serves partials
    assert kw["min_length_of_recording"] == 0.3
    assert kw["min_gap_between_recordings"] == 0.0
    assert kw["silero_sensitivity"] == 0.4
    assert kw["webrtc_sensitivity"] == 3
    assert kw["spinner"] is False
    assert kw["use_microphone"] is True


def test_cfg_to_kwargs_no_log_file_suppresses_realtimesst_log(cfg, monkeypatch):
    """bugfix Issue 1: no_log_file=True is fixed so the production daemon never opens
    realtimesst.log (PRD §4.2 sole log path is stderr → journald; parity with the
    tests/test_feed_audio.py G-NOLOGFILE override)."""
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    kw = daemon.cfg_to_kwargs(cfg)
    assert "no_log_file" in kw, sorted(kw)
    assert kw["no_log_file"] is True


def test_cfg_to_kwargs_silero_correction(cfg, monkeypatch):
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    kw = daemon.cfg_to_kwargs(cfg)
    # item correction (a): explicit silero_backend="auto"; legacy silero_use_onnx dropped.
    assert kw["silero_backend"] == "auto"
    assert "silero_use_onnx" not in kw


def test_cfg_to_kwargs_textproc_owns_cleanup(cfg, monkeypatch):
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    kw = daemon.cfg_to_kwargs(cfg)
    # item correction (b): both False so textproc is authoritative.
    assert kw["ensure_sentence_starting_uppercase"] is False
    assert kw["ensure_sentence_ends_with_period"] is False


def test_cfg_to_kwargs_no_device_index_overrides(cfg, monkeypatch):
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    kw = daemon.cfg_to_kwargs(cfg)
    # PRD §4.4: leave input_device_index unset (PipeWire default); gpu_device_index defaults to 0.
    assert "input_device_index" not in kw
    assert "gpu_device_index" not in kw


def test_cfg_to_kwargs_passes_through_config_values(monkeypatch):
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    custom = VoiceTypingConfig(
        asr=AsrConfig(
            language="es",
            lite_post_speech_silence_duration=0.9,
            realtime_processing_pause=0.2,
            lite_model="large-v3-turbo",
            device="cuda",
        )
    )
    kw = daemon.cfg_to_kwargs(custom)
    assert kw["language"] == "es"
    assert kw["post_speech_silence_duration"] == 0.9
    assert kw["realtime_processing_pause"] == 0.2
    # the model flows cfg.asr.lite_model -> resolve defaults -> BOTH slots (cuda path echoes it):
    assert kw["model"] == "large-v3-turbo"
    assert kw["realtime_model_type"] == "large-v3-turbo"


def test_cfg_to_kwargs_calls_resolve_with_cfg_defaults(cfg, monkeypatch):
    """cfg_to_kwargs builds cuda_check defaults FROM cfg (respects an explicit device='cpu')."""
    seen: list[dict] = []

    def fake(defaults=None):
        seen.append(dict(defaults) if defaults else {})
        return dict(daemon.cuda_check.CUDA_DEFAULTS)

    monkeypatch.setattr(daemon.cuda_check, "resolve_device_and_models", fake)
    daemon.cfg_to_kwargs(cfg)
    assert seen, "resolve_device_and_models was not called"
    d = seen[0]
    assert set(d) == {
        "device",
        "compute_type",
        "model",
    }  # 3-key Rev 2 resolve contract (S1)
    assert d["model"] == cfg.asr.lite_model
    assert d["device"] == cfg.asr.device
    assert d["compute_type"] == "float16"  # derived from device=='cuda' via CUDA_DEFAULTS (float16 shipped)


# ---------------------------------------------------------------------------
# _build_callbacks — wiring
# ---------------------------------------------------------------------------


def test_build_callbacks_keys():
    cb = daemon._build_callbacks(_FakeFeedback())
    assert set(cb) == {
        "on_realtime_transcription_stabilized",
        "on_vad_detect_start",
        "on_vad_start",
        "on_vad_stop",
    }


def test_callback_partial_updates_feedback():
    fb = _FakeFeedback()
    daemon._build_callbacks(fb)["on_realtime_transcription_stabilized"]("hello world")
    assert fb.partials == ["hello world"]
    assert fb.phases == []


@pytest.mark.parametrize(
    "attr,phase",
    [
        ("on_vad_detect_start", "listening"),
        ("on_vad_start", "speaking"),
        ("on_vad_stop", "listening"),
    ],
)
def test_callback_vad_phases(attr, phase):
    fb = _FakeFeedback()
    daemon._build_callbacks(fb)[attr]()
    assert fb.phases == [phase]
    assert fb.partials == []


# ---------------------------------------------------------------------------
# _filter_kwargs_to_signature — defensive drop
# ---------------------------------------------------------------------------


def test_filter_keeps_kwargs_in_signature():
    kw = {"model": "x", "language": "en", "device": "cpu"}
    out = daemon._filter_kwargs_to_signature(kw, _StrictFakeRecorder)
    assert out == kw  # all three are accepted params of _StrictFakeRecorder


def test_filter_drops_unknown_kwargs(caplog):
    kw = {
        "model": "x",
        "language": "en",
        "device": "cpu",
        "bogus_kw": 1,
        "also_bogus": 2,
    }
    with caplog.at_level(logging.WARNING, logger="voice_typing.daemon"):
        out = daemon._filter_kwargs_to_signature(kw, _StrictFakeRecorder)
    assert out == {"model": "x", "language": "en", "device": "cpu"}
    # the two unknown kwargs are named in a WARNING log line
    joined = " ".join(rec.getMessage() for rec in caplog.records)
    assert "bogus_kw" in joined and "also_bogus" in joined


def test_filter_accepts_all_when_var_keyword():
    # _FakeRecorder declares **kwargs -> VAR_KEYWORD -> accept everything.
    kw = {"model": "x", "anything": 1, "on_vad_start": lambda: None}
    out = daemon._filter_kwargs_to_signature(kw, _FakeRecorder)
    assert out == kw


# ---------------------------------------------------------------------------
# _construct — end-to-end wiring through the testable seam (no RealtimeSTT)
# ---------------------------------------------------------------------------


def test_construct_passes_filtered_kwargs_to_recorder(cfg, monkeypatch):
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    rec = daemon._construct(cfg, _FakeFeedback(), _FakeRecorder)
    kw = rec.kwargs
    # cfg values present
    assert kw["model"] == "small.en"
    assert kw["device"] == "cuda"
    assert kw["language"] == "en"
    # callbacks present
    assert "on_realtime_transcription_stabilized" in kw
    assert "on_vad_detect_start" in kw and "on_vad_start" in kw and "on_vad_stop" in kw


def test_construct_callbacks_are_live(cfg, monkeypatch):
    """A callback captured by the constructed recorder actually drives the feedback."""
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    fb = _FakeFeedback()
    rec = daemon._construct(cfg, fb, _FakeRecorder)
    rec.kwargs["on_vad_start"]()  # simulate RealtimeSTT firing on_vad_start
    rec.kwargs["on_realtime_transcription_stabilized"]("live partial")
    assert fb.phases == ["speaking"]
    assert fb.partials == ["live partial"]


def test_construct_drops_kwargs_not_in_strict_recorder(cfg, monkeypatch, caplog):
    """A strict recorder (no **kwargs) forces the defensive drop of most of our kwargs — and
    since P1.M2.T1.S1 (PRD §4.2sexies R.8) the PARTIAL key is FATAL to lose: the default
    'stabilized' selection whose key the filter dropped REJECTS the build (a no-partial recorder
    is broken, not drift — never a silent no-partial construction). The log-and-drop WARNING
    for the OTHER kwargs still fires before the rejection."""
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    with caplog.at_level(logging.WARNING, logger="voice_typing.daemon"):
        with pytest.raises(ValueError, match="on_realtime_transcription_stabilized"):
            daemon._construct(cfg, _FakeFeedback(), _StrictFakeRecorder)
    assert any("dropping" in r.getMessage() for r in caplog.records)


def test_construct_wires_on_speech_into_partial_callback(cfg, monkeypatch):
    """on_speech (idle auto-stop reset hook) fires on a realtime partial, and ONLY then."""
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    fired = []
    rec = daemon._construct(
        cfg, _FakeFeedback(), _FakeRecorder, on_speech=lambda: fired.append(1)
    )
    rec.kwargs["on_realtime_transcription_stabilized"]("a partial")  # partial -> fires
    assert fired == [1]
    rec.kwargs["on_vad_start"]()  # VAD-only -> does NOT fire
    assert fired == [1]


# ---------------------------------------------------------------------------
# build_recorder — the production entry is a thin lazy-import wrapper (smoke only)
# ---------------------------------------------------------------------------


def test_build_recorder_is_callable_and_documented():
    # We do NOT call build_recorder() here (it would import RealtimeSTT + load models — heavy,
    # and that is P1.M7.T2.S1's job via feed_audio). We only assert the contract surface exists.
    assert callable(daemon.build_recorder)
    assert daemon.build_recorder.__doc__, "build_recorder must have a docstring"


# ===========================================================================
# P1.M2.T1.S1 (BUG-002 remediation / PRD §4.2sexies R.8) — the partial_source
# SELECTOR: exactly ONE upstream partial callback per build, chosen at
# construction and carried as PICKLABLE DATA across the recorder-spawn
# boundary. RealtimeSTT 1.0.2 fires BOTH legacy callbacks in the same eligible
# decode, and multiprocessing spawn gives the child a fresh interpreter — so a
# parent-side monkeypatch of _PARTIAL_CALLBACK_ATTR is not an experiment. The
# selector travels VoiceTypingDaemon -> RecorderHost -> spawn args ->
# _worker_main -> build_recorder/_construct/_build_callbacks (both the normal
# AND the force_cpu CPU-fallback builds). Default "stabilized" is byte-
# identical to the pre-selector dict (the hardcoded-key pins above stay
# green); invalid/ineffective selections REJECT — never a silent no-partial
# build. Additive — everything above is unchanged.
# ===========================================================================


def test_partial_sources_map_pins_exactly_one_key_per_source():
    """_PARTIAL_SOURCES maps each selector to ONE upstream key; the retained constant IS the
    default resolved key (the 8+ hardcoded stabilized-key pins above depend on it)."""
    assert daemon._PARTIAL_SOURCES == {
        "plain": "on_realtime_transcription_update",
        "stabilized": "on_realtime_transcription_stabilized",
    }
    assert daemon._PARTIAL_CALLBACK_ATTR == "on_realtime_transcription_stabilized"
    assert daemon._PARTIAL_SOURCES["stabilized"] == daemon._PARTIAL_CALLBACK_ATTR


def test_build_callbacks_default_is_todays_stabilized_keyset():
    """The DEFAULT (and an explicit 'stabilized') returns today's dict key-set byte-identically."""
    fb = _FakeFeedback()
    default = daemon._build_callbacks(fb)
    explicit = daemon._build_callbacks(fb, partial_source="stabilized")
    expected = {
        daemon._PARTIAL_CALLBACK_ATTR,
        "on_vad_detect_start",
        "on_vad_start",
        "on_vad_stop",
    }
    assert set(default) == expected
    assert set(default) == set(explicit)


def test_build_callbacks_plain_swaps_the_key_and_closure_still_fires():
    """'plain' registers on_realtime_transcription_update INSTEAD of stabilized; the closure
    semantics (update_partial + note_partial + on_speech) are unchanged — only the key varies."""
    fb = _FakeFeedback()
    speech: list[int] = []
    cb = daemon._build_callbacks(
        fb, partial_source="plain", on_speech=lambda: speech.append(1)
    )
    assert "on_realtime_transcription_update" in cb
    assert "on_realtime_transcription_stabilized" not in cb
    cb["on_realtime_transcription_update"]("hello")
    assert fb.partials == ["hello"]
    assert speech == [1]  # on_speech still fires from the SAME closure
    assert fb.phases == []


@pytest.mark.parametrize(
    "source,partial_key",
    [
        ("plain", "on_realtime_transcription_update"),
        ("stabilized", "on_realtime_transcription_stabilized"),
    ],
)
def test_build_callbacks_exactly_one_partial_key(source, partial_key):
    """EXACTLY ONE partial key per build — never both ('no two callbacks delivering to one
    consumer'); the three VAD keys are always present alongside it."""
    other = (
        "on_realtime_transcription_stabilized"
        if partial_key == "on_realtime_transcription_update"
        else "on_realtime_transcription_update"
    )
    cb = daemon._build_callbacks(_FakeFeedback(), partial_source=source)
    assert partial_key in cb and other not in cb
    assert set(cb) == {partial_key, "on_vad_detect_start", "on_vad_start", "on_vad_stop"}


@pytest.mark.parametrize("bad", ["loud", "STABILIZED", "PLAIN", "", "off"])
def test_build_callbacks_invalid_partial_source_raises(bad):
    """An invalid value raises ValueError at the callback build (a bad ARGUMENT, not TOML —
    no case folding, no silent fallback to the default)."""
    with pytest.raises(ValueError, match="partial_source"):
        daemon._build_callbacks(_FakeFeedback(), partial_source=bad)


def test_construct_rejects_ineffective_partial_selection(cfg, monkeypatch):
    """A selection whose key the signature filter DROPS -> ValueError naming the key: a
    no-partial build is broken, not drift — refuse it. The log-and-drop filter stays lenient
    for OTHER kwargs; the partial key is the one kwarg whose loss is fatal."""
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    with pytest.raises(ValueError, match="on_realtime_transcription_update"):
        daemon._construct(
            cfg, _FakeFeedback(), _StabilizedOnlyFakeRecorder, partial_source="plain"
        )


def test_construct_plain_selection_builds_when_the_fake_accepts_the_key(cfg, monkeypatch):
    """A fake whose signature accepts the plain key builds, the filtered kwargs carry the key,
    and the installed callback drives the feedback (build success ⟹ the key survived)."""
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    fb = _FakeFeedback()
    rec = daemon._construct(cfg, fb, _PlainPartialFakeRecorder, partial_source="plain")
    assert "on_realtime_transcription_update" in rec.kwargs
    rec.kwargs["on_realtime_transcription_update"]("live")
    assert fb.partials == ["live"]


def test_partial_source_is_on_the_build_surface_with_stabilized_default():
    """partial_source (default 'stabilized') is on the build_recorder AND _construct surface."""
    import inspect

    for fn in (daemon.build_recorder, daemon._construct):
        p = inspect.signature(fn).parameters["partial_source"]
        assert p.default == "stabilized"


def test_daemon_stores_private_partial_source_seam():
    """VoiceTypingDaemon takes a private keyword-only partial_source (default 'stabilized')
    and stores it (the feed_input lab-seam precedent; NOT a config/env/CLI knob)."""
    d, _fb, _rec, _be = _make_daemon()
    assert d._partial_source == "stabilized"
    d2 = daemon.VoiceTypingDaemon(
        hermetic_cfg(VoiceTypingConfig()),
        _DaemonFakeFeedback(),
        recorder=None,
        host_factory=None,
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
        partial_source="plain",
    )
    assert d2._partial_source == "plain"


def test_load_host_passes_partial_source_to_the_real_host_only(monkeypatch):
    """_load_host forwards partial_source to the REAL RecorderHost call ONLY — the injected
    host_factory fake keeps the old surface (the is_listening/feed_input precedent)."""
    seen: list[dict] = []

    class _ProbeHost:
        device = {"device": "cpu", "compute_type": "int8", "model": "tiny.en"}

        def __init__(self, *args: object, **kwargs: object) -> None:
            seen.append(dict(kwargs))

        def spawn(self) -> bool:
            return True

        def stop(self) -> None:
            pass

    monkeypatch.setattr(daemon, "RecorderHost", _ProbeHost)
    d = daemon.VoiceTypingDaemon(
        hermetic_cfg(VoiceTypingConfig()),
        _DaemonFakeFeedback(),
        recorder=None,
        host_factory=None,  # the REAL-host path (factory = the monkeypatched module global)
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
        partial_source="plain",
    )
    assert d._load_host() is True
    assert len(seen) == 1
    assert seen[0].get("partial_source") == "plain"

    # The injected-fake path is UNCHANGED: fakes never receive the new kwarg.
    captured: list[dict] = []
    base_factory = _fake_host_factory(spawn_result=True)

    def _capturing_factory(cfg2, feedback, latency, on_final, on_partial, on_speech, **kw):
        captured.append(dict(kw))
        return base_factory(cfg2, feedback, latency, on_final, on_partial, on_speech, **kw)

    d2 = daemon.VoiceTypingDaemon(
        hermetic_cfg(VoiceTypingConfig()),
        _DaemonFakeFeedback(),
        recorder=None,
        host_factory=_capturing_factory,
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
        partial_source="plain",
    )
    assert d2._load_host() is True
    assert captured and "partial_source" not in captured[0]


# ===========================================================================
# P1.M4.T1.S2 — VoiceTypingDaemon: listen-forever loop + on_final + gate + toggle
# (ADDITIVE — everything above is S1; do not change it.)
# ===========================================================================
import threading  # noqa: E402 (mid-file: S2 section imports; module top is S1 above)
import time as _time  # noqa: E402


class _DaemonFakeFeedback(_FakeFeedback):
    """Extends S1's _FakeFeedback with record_final + set_listening (S2's contract)."""

    def __init__(self) -> None:
        super().__init__()
        self.finals: list[str] = []
        self.listening_states: list[bool] = []
        self.toasts: list[str] = []  # P1.M1.T1.S2: notify() recorder (the cue surface)

    def record_final(self, text: str) -> None:
        self.finals.append(text)

    def notify(self, msg: str) -> None:
        self.toasts.append(msg)
        super().notify(msg)  # keep the base cold-load recorder (self.notifies) working

    def set_listening(self, listening: bool) -> None:
        self.listening_states.append(listening)


class _StubRecorder:
    """Runtime stand-in for AudioToTextRecorder (held by VoiceTypingDaemon as an INSTANCE).
    Distinct from S1's _FakeRecorder (which captures **kwargs for construction). text() returns
    immediately so the loop spins fast when listening (loop-test friendliness — research §5)."""

    def __init__(self) -> None:
        self.text_calls = 0
        self.last_callback = None
        self.mic: list[bool] = []
        self.aborts = 0
        self.shutdowns = 0

    def text(self, on_transcription_finished=None):
        self.text_calls += 1
        self.last_callback = on_transcription_finished
        return ""  # mimic RealtimeSTT: returns "" when interrupted/idle; loop re-enters

    def set_microphone(self, microphone_on=True):
        self.mic.append(microphone_on)

    def abort(self):
        self.aborts += 1

    def shutdown(self):
        self.shutdowns += 1


class _FakeBackend:
    """Records type_text calls; optionally raises to test on_final error handling."""

    def __init__(self, *, raise_on: str | None = None) -> None:
        self.typed: list[str] = []
        self._raise_on = raise_on

    def type_text(self, text: str) -> None:
        if self._raise_on is not None and text == self._raise_on:
            raise RuntimeError("boom (test)")
        self.typed.append(text)

    def press_backspace(self, n: int) -> None:
        # P1.M2.T7.S1: recorded alongside typed text with an ('bs', n) tag — the existing
        # string-only assertions (typed == ["..."]) keep passing since cancel tests are additive.
        self.typed.append(("bs", n))


def _ok_probe():
    """Hermetic mic-probe stub for daemon-constructing tests (bugfix Issue 2 / P1.M1.T2.S1).

    Returns a healthy mic so __init__/_arm never touch real PyAudio. Probe-specific tests
    inject their own probers (or mock pyaudio via sys.modules) to exercise _probe_mic directly.
    """
    return (True, None)


def _wait_for(predicate, timeout=2.0, interval=0.01):
    """Poll until predicate() is truthy or timeout (s). Returns True if predicate became truthy."""
    deadline = _time.monotonic() + timeout
    while _time.monotonic() < deadline:
        if predicate():
            return True
        _time.sleep(interval)
    return predicate()


# P1.M3.T2.S2 (re-plan): the recorder now lives in a RecorderHost child. The lazy-load tests inject
# a FAKE host factory (host_factory=) so _load_host stays CUDA-free + fast. _FakeHost mirrors the
# real RecorderHost's surface (spawn/set_microphone/abort/text/stop/device) but never spawns a child.
# It wraps a _StubRecorder so the existing assertions on rec.mic/rec.aborts/rec.text_calls still work,
# and it records spawn()/stop() calls so the single-flight + idle-unload tests can assert on them.


class _FakeHost:
    """A fake RecorderHost for the lazy-load / idle-unload tests (CUDA-free, fast).

    spawn() returns a configurable result (default True) + sets a fake device dict so _load_host can
    seed _resolved_device_cache. set_microphone/abort/text proxy to the wrapped _StubRecorder so the
    existing assertions (rec.mic / rec.aborts / rec.text_calls) hold. stop() records the call + a
    bounded join on the wrapped recorder's shutdown() (mirrors the legacy adapter's force-cleanup).
    """

    def __init__(
        self,
        cfg,
        feedback,
        latency,
        on_final,
        on_partial,
        on_speech,
        *,
        force_cpu=False,
        is_listening=None,
        mode="normal",
    ):
        # Mirror the real RecorderHost.__init__ signature so host_factory=lambda *a, **k: _FakeHost(*a, **k)
        # works. Store the callbacks (the tests do not exercise them, but the daemon wires them).
        self.cfg = cfg
        self.feedback = feedback
        self.latency = latency
        self.on_final = on_final
        self.on_partial = on_partial
        self.on_speech = on_speech
        self.force_cpu = force_cpu
        self.is_listening = is_listening
        self.mode = mode  # PRD §4.2ter: the mode this fake child was built for
        self.recorder = _StubRecorder()  # the wrapped stub the tests assert on
        self.spawn_calls = 0
        self.spawn_result = True
        self.stop_calls = 0
        self.device = {"device": "cuda", "compute_type": "float32", "model": "small.en"}
        self._alive = False
        # P1.M2.T7.S1: cancel surface mirroring the real RecorderHost (cancel records the call and
        # rides the abort path; _cancel_mark mirrors the reader-side marked-sentinel flag that
        # consume_cancel_mark() returns-and-clears).
        self.cancel_calls = 0
        self._cancel_mark = False

    def spawn(self, timeout=180.0):
        self.spawn_calls += 1
        self._alive = bool(self.spawn_result)
        return self.spawn_result

    @property
    def is_alive(self):
        return self._alive

    @property
    def pid(self):
        return None

    def set_microphone(self, on):
        self.recorder.set_microphone(on)

    def abort(self):
        self.recorder.abort()

    def cancel(self):
        """P1.M2.T7.S1: record the cancel (mirrors the real host: it rides the abort path)."""
        self.cancel_calls += 1
        self.recorder.abort()

    def consume_cancel_mark(self):
        """Read-and-clear the marked-sentinel flag, exactly like RecorderHost.consume_cancel_mark."""
        marked = self._cancel_mark
        self._cancel_mark = False
        return marked

    def mark_cancel_sentinel(self):
        """Test seam: simulate the child's MARKED sentinel arriving (the real reader thread sets
        this flag right before relaying that final to the daemon's on_final)."""
        self._cancel_mark = True

    def text(self, on_final):
        self.recorder.text(on_final)

    def stop(self, timeout=5.0):
        self.stop_calls += 1
        self._alive = False
        # bounded best-effort shutdown of the wrapped stub (mirrors the legacy adapter).
        import threading as _t

        done = _t.Event()

        def _do():
            try:
                self.recorder.shutdown()
            except Exception:
                pass
            finally:
                done.set()

        th = _t.Thread(target=_do, daemon=True)
        th.start()
        done.wait(timeout=timeout)


def _fake_host_factory(spawn_result=True, device=None):
    """Build a host_factory callable returning a _FakeHost with the given spawn() result + device.

    (_load_host passes NO mode since the P1.M1.T2.S2 single-path collapse; the _FakeHost ctor's
    vestigial mode default is retained — fakes may keep the attr — but tests never force it.)
    """

    def _factory(cfg, feedback, latency, on_final, on_partial, on_speech, **kw):
        host = _FakeHost(cfg, feedback, latency, on_final, on_partial, on_speech, **kw)
        host.spawn_result = spawn_result
        if device is not None:
            host.device = dict(device)
        return host

    return _factory


def _make_daemon(
    *, recorder=None, recorder_host=None, host_factory=None, backend=None, cfg=None
):
    cfg = hermetic_cfg(cfg)  # P1.M1.T1.S2: duck off + private state for EVERY caller
    fb = _DaemonFakeFeedback()
    rec = recorder if recorder is not None else _StubRecorder()
    be = backend if backend is not None else _FakeBackend()
    d = daemon.VoiceTypingDaemon(
        cfg,
        fb,
        recorder=rec,
        recorder_host=recorder_host,
        host_factory=host_factory,
        backend=be,
        mic_prober=_ok_probe,
    )
    return d, fb, rec, be


def test_make_daemon_helpers_are_media_hermetic():
    """P1.M1.T1.S2: the ordinary constructor helpers build media-hermetic daemons —
    _ducker None, duck off, state private; an arm/disarm cycle spawns no duck threads
    (BUG-001: no default-config daemon may reach busctl --user or the operator's state)."""
    import threading

    d, _fb, _rec, _be = _make_daemon()
    dl, _fbl = _make_lazy_daemon()
    for d_ in (d, dl):
        assert d_._ducker is None  # dispatch path no-ops; no busctl child is even possible
        assert d_._cfg.audio.duck_mode == "off"
        sf = d_._cfg.feedback.state_file
        assert sf and "/run/user/" not in sf  # private, not the operator's runtime dir
    d.start()  # behavioral: the arm/disarm cycle must not spawn a duck worker/heal thread
    d.stop()
    assert not any(
        t.name.startswith(("vt-ducking", "vt-duck-heal")) for t in threading.enumerate()
    )


# --- boot: no hot-mic (PRD §4.9) ---


def test_fresh_daemon_not_listening():
    d, _, _, _ = _make_daemon()
    assert d.is_listening() is False


# --- on_final: gate / happy / append_space / reject / typing-error ---


def test_on_final_gate_when_not_listening():
    d, fb, rec, be = _make_daemon()
    # listening is False at boot → on_final drops everything
    d.on_final("hello world")
    assert be.typed == []
    assert fb.finals == []


def test_on_final_happy_path_appends_space():
    d, fb, rec, be = _make_daemon()
    d.start()  # arm
    d.on_final("hello world")
    # P1.M2.T6.S2: streaming (default) commits through the engine. Rev 3c/3d: the
    # trailing space is GLUED into the payload (never a lone-space spawn), so ONE call.
    assert be.typed == ["hello world "]
    assert fb.finals == ["hello world"]


def test_on_final_append_space_false():
    cfg = VoiceTypingConfig()
    cfg.output.append_space = False
    d, fb, rec, be = _make_daemon(cfg=cfg)
    d.start()
    d.on_final("hello world")
    assert be.typed == ["hello world"]
    assert fb.finals == ["hello world"]


def test_on_final_rejects_hallucination():
    d, fb, rec, be = _make_daemon()
    d.start()
    d.on_final("thank you.")  # blocklist entry → textproc.clean returns None
    assert be.typed == []
    assert fb.finals == []


def test_on_final_typing_raises_is_caught_and_record_still_happens():
    d, fb, rec, be = _make_daemon(backend=_FakeBackend(raise_on="boom "))  # the GLUED payload (Rev 3d)
    d.start()
    d.on_final("boom")  # commit's single type_text("boom ") matches raise_on → raises
    assert be.typed == []  # nothing typed (it raised)
    assert fb.finals == [
        "boom"
    ]  # record_final STILL called (recognition is final regardless)


# --- graceful-stop drain: a premature stop lets the FINAL model finish, then disarms ---
# stop()/toggle-off do NOT abort an in-flight utterance (that would kill the large model + drop its
# text). When speech is pending (_final_pending) and the run loop is inside text() (_text_in_flight),
# _request_stop sets _drain; the run loop disarms once text() returns the natural final. A watchdog
# (_drain_timeout) aborts the rare no-final case so the drain can't hang. Idle stops disarm at once.


def test_stop_drains_when_utterance_in_flight():
    """stop() mid-utterance does NOT abort — it drains: lets the final finish, THEN disarms."""
    d, fb, rec, be = _make_daemon()
    d._cfg.asr.graceful_stop = True  # drain is opt-in since 2026-10
    d.start()
    d._touch_speech()  # speech happened -> _final_pending=True
    d._text_in_flight.set()  # simulate the run loop blocked inside text()
    d.stop()  # graceful stop -> drain (NOT abort)
    assert d._drain is True  # draining
    assert (
        d.is_listening() is True
    )  # still listening — the final model is still working
    assert rec.aborts == 0  # NOT aborted: the large model is allowed to finish
    # The run loop would let text() return the final then complete the drain; simulate that:
    d._text_in_flight.clear()
    d._complete_drain()
    assert d.is_listening() is False  # now disarmed
    assert d._drain is False


def test_toggle_off_drains_when_utterance_in_flight():
    """toggle-off (the hotkey) mid-utterance drains, exactly like stop()."""
    d, fb, rec, be = _make_daemon()
    d._cfg.asr.graceful_stop = True  # drain is opt-in since 2026-10
    d.start()
    d._touch_speech()
    d._text_in_flight.set()
    d.toggle()  # listening -> disarm branch -> _request_stop -> drain
    assert d._drain is True
    assert rec.aborts == 0


def test_stop_disarms_immediately_when_idle():
    """stop() when idle (no utterance in flight) disarms immediately — nothing to wait for."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d.stop()  # no _final_pending, not in text() -> immediate disarm
    assert d.is_listening() is False
    assert d._drain is False


def test_stop_aborts_immediately_when_text_idle_no_speech():
    """stop() while text() is blocked but no speech is pending -> immediate disarm + abort."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._text_in_flight.set()  # loop in text(), idle-waiting for the next utterance
    d.stop()  # _final_pending False -> immediate path
    assert d.is_listening() is False
    assert d._drain is False
    assert rec.aborts == 1  # aborted (no utterance to finish)


def test_drain_timeout_aborts_blocked_text():
    """If no final fires during a drain, the watchdog aborts so the stop completes (no hang)."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._touch_speech()
    d._text_in_flight.set()
    d._begin_drain()
    assert rec.aborts == 0
    d._drain_timeout()  # simulate the watchdog firing (final never came)
    assert rec.aborts == 1  # aborted the blocked text()
    assert d._drain is True  # still set until the run loop completes the drain


def test_on_final_clears_final_pending():
    """A real final clears _final_pending (the utterance is finalized) and types its text."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._touch_speech()
    assert d._final_pending is True
    d.on_final("hello world")
    assert d._final_pending is False
    assert be.typed == ["hello world "]  # commit: final with the GLUED space (Rev 3d)


def test_arm_resets_stale_final_pending_from_prior_session():
    """Issue 2: a fresh _arm() clears stale speech state (_final_pending + _utterance_finalized) left
    over from a prior session, so the next stop disarms immediately (no spurious 5s drain). Before
    the fix _arm() never reset _final_pending.

    (validation Issue 2 note: a stray post-final partial no longer re-arms _final_pending at all —
    _touch_speech gates on _utterance_finalized — so the stale-True state this test originally
    constructed can no longer arise from a partial. We force the stale state directly to keep
    exercising the _arm() reset as defense-in-depth.)"""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._touch_speech()  # speech -> _final_pending=True
    d.on_final(
        "hello world"
    )  # final -> _final_pending=False, _utterance_finalized=True, text typed
    d._final_pending = (
        True  # force the stale state (a stray partial can no longer produce it)
    )
    assert d._utterance_finalized is True
    d.stop()  # disarm (ends the prior session)
    # re-arm: _arm() must reset both flags (the fix) — no utterance is in flight yet
    d.start()
    assert d._final_pending is False  # CLEAN SLATE (fails before the fix: still True)
    assert d._utterance_finalized is False  # fresh session: no final yet


def test_disarm_clears_final_pending():
    """Issue 2 (defense in depth): _disarm() clears _final_pending so a stray partial around the disarm doesn't leave it
    stale True into the next session/stop."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._touch_speech()  # _final_pending=True
    assert d._final_pending is True
    d.stop()  # -> _disarm() (under _lock via stop)
    assert d._final_pending is False  # the fix in _disarm cleared it


def test_stop_after_stray_partial_in_fresh_session_disarms_immediately():
    """Issue 2 end-to-end: after a re-arm (clean slate), a stop with text() idle but NO speech in THIS session disarms
    immediately (no drain) — the stale flag from the prior session was cleared by _arm(). Before the fix this drained 5s."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._touch_speech()
    d.on_final("hello world")
    d._touch_speech()  # stray stale partial (prior session)
    d.stop()  # end prior session
    d.start()  # re-arm -> _arm() resets _final_pending=False (the fix)
    d._text_in_flight.set()  # run loop blocked in text(), idle-waiting for the next utterance
    d.stop()  # no speech in THIS session -> immediate disarm + abort (NOT a drain)
    assert d.is_listening() is False
    assert d._drain is False
    assert rec.aborts == 1  # immediate abort (before the fix: 0 — it drained instead)


def test_stop_within_session_stray_partial_after_final_disarms_immediately():
    """Validation Issue 2 (within-session residual): the PRD's own repro is WITHIN one armed session —
    arm → speak → final lands & is typed → a STRAY post-final realtime partial fires (re-setting
    _final_pending) → user presses stop, with NO intervening arm/disarm. The arm/disarm resets
    cannot touch this. _touch_speech now refuses to re-arm _final_pending once on_final set
    _utterance_finalized for this text() invocation, so the stop disarms immediately instead of
    draining ~5s on the watchdog.

    Before the within-session fix this drained 5.0s (the _DRAIN_TIMEOUT_S watchdog abort).
    """
    d, fb, rec, be = _make_daemon()
    d.start()
    d._touch_speech()  # speech -> _final_pending=True (utterance not yet finalized)
    assert d._final_pending is True
    d._text_in_flight.set()  # run loop blocked inside text()
    d.on_final(
        "hello world"
    )  # final lands + is typed; _final_pending=False, _utterance_finalized=True
    assert be.typed == ["hello world "]  # commit: final with the GLUED space (Rev 3d)
    assert d._utterance_finalized is True
    # run loop re-enters text() for the next utterance (still blocked inside text()); _utterance_finalized
    # stays True until the loop resets it on the NEXT text() entry — but a stray partial fires FIRST:
    d._text_in_flight.set()
    d._touch_speech()  # STRAY in-session partial — must NOT re-arm _final_pending
    assert (
        d._final_pending is False
    )  # the within-session fix: utterance already finalized
    assert d._text_in_flight.is_set() is True
    d.stop()
    assert (
        d.is_listening() is False
    )  # immediate disarm (before the fix: stayed listening ~5s)
    assert d._drain is False  # did NOT drain (before the fix: True)
    assert rec.aborts == 1  # immediate abort (before the fix: 0)


def test_stop_within_session_new_speech_after_final_drains():
    """Validation Issue 2 regression guard: the within-session fix must NOT suppress a GENUINE new
    utterance. arm → speak → final → run loop re-enters text() (resets _utterance_finalized) → a
    NEW utterance's partial fires → stop must still drain so the second final isn't dropped.
    """
    d, fb, rec, be = _make_daemon()
    d._cfg.asr.graceful_stop = True  # drain is opt-in since 2026-10
    d.start()
    d._touch_speech()
    d._text_in_flight.set()
    d.on_final("first phrase")  # final lands; _utterance_finalized=True
    # run loop re-enters text() for the next utterance: resets _utterance_finalized=False
    d._utterance_finalized = False
    d._text_in_flight.set()
    d._touch_speech()  # NEW utterance's partial -> _final_pending re-armed (genuinely in flight)
    assert d._final_pending is True
    d.stop()
    assert d._drain is True  # genuinely in flight -> drains (lets the 2nd final finish)
    assert d.is_listening() is True
    assert rec.aborts == 0


# --- idle auto-stop (asr.auto_stop_idle_seconds) ---
# _idle_watchdog ticks ~1s and calls _maybe_auto_stop(); here we call it directly for deterministic
# logic tests (no real timing). _touch_speech (wired into the partial callback via on_speech) and
# _arm refresh _last_speech_monotonic; _disarm clears it. Default threshold 30.0; 0 disables.


def test_auto_stop_disarms_when_idle_beyond_threshold():
    d, _fb, _rec, _be = _make_daemon()
    d.start()  # arm -> _last_speech_monotonic = now
    assert d.is_listening() is True
    d._last_speech_monotonic = _time.monotonic() - 31.0  # 31s silent (> 30.0 default)
    d._maybe_auto_stop()
    assert d.is_listening() is False  # disarmed by the idle timeout


def test_auto_stop_keeps_alive_with_recent_speech():
    d, _fb, _rec, _be = _make_daemon()
    d.start()
    d._last_speech_monotonic = _time.monotonic() - 5.0  # only 5s silent
    d._maybe_auto_stop()
    assert d.is_listening() is True


def test_touch_speech_resets_the_idle_clock():
    d, _fb, _rec, _be = _make_daemon()
    d.start()
    d._last_speech_monotonic = _time.monotonic() - 60.0  # would be idle
    d._touch_speech()  # a partial arrived -> clock reset
    d._maybe_auto_stop()
    assert d.is_listening() is True


def test_auto_stop_disabled_when_threshold_zero():
    cfg = VoiceTypingConfig()
    cfg.asr.auto_stop_idle_seconds = 0.0
    d, _fb, _rec, _be = _make_daemon(cfg=cfg)
    d.start()
    d._last_speech_monotonic = _time.monotonic() - 9999.0  # absurdly idle
    d._maybe_auto_stop()
    assert d.is_listening() is True  # 0 disables -> never auto-stops


def test_auto_stop_noop_when_not_listening():
    d, _fb, _rec, _be = _make_daemon()
    assert d._last_speech_monotonic is None  # boot state
    d._maybe_auto_stop()  # must be a clean no-op (no error)
    assert d.is_listening() is False


def test_disarm_clears_the_idle_clock():
    d, _fb, _rec, _be = _make_daemon()
    d.start()
    assert d._last_speech_monotonic is not None
    d.stop()
    assert d._last_speech_monotonic is None  # cleared -> stale watchdog tick is a no-op


def test_idle_watchdog_actually_disarms_in_background():
    """The real watchdog thread (started as run() does) disarms after the threshold elapses."""
    cfg = VoiceTypingConfig()
    cfg.asr.auto_stop_idle_seconds = 1.0  # 1s for a fast test
    d, _fb, _rec, _be = _make_daemon(cfg=cfg)
    d.start()
    threading.Thread(target=d._idle_watchdog, name="test-idle", daemon=True).start()
    assert _wait_for(lambda: not d.is_listening(), timeout=4.0, interval=0.1), (
        "watchdog did not disarm within 4s of a 1.0s idle threshold"
    )


# --- on_final serialization (P1.M2.T2.S1 / bugfix Issue 5) ---
# RealtimeSTT fires on_final in a NEW thread per final without joining, so two finals can overlap.
# _on_final_lock serializes the clean->type->record->log body. threading + time (as _time) are
# module-level (lines 334-335); _wait_for is at line 402. No new import needed.


def test_on_final_has_dedicated_serialization_lock():
    """The lock exists, is a SEPARATE object from self._lock, and is a working mutex."""
    d, _, _, _ = _make_daemon()
    assert hasattr(d, "_on_final_lock"), "daemon must expose self._on_final_lock"
    assert d._on_final_lock is not d._lock, "must be a SEPARATE lock from self._lock"
    # It is a real, working mutex: acquires uncontended; reports locked().
    assert d._on_final_lock.acquire(blocking=False) is True
    assert d._on_final_lock.locked() is True
    d._on_final_lock.release()
    assert d._on_final_lock.locked() is False


def test_on_final_lock_held_across_type_text():
    """The lock is held for the whole clean->type->record->log body, so a second on_final cannot
    interleave its type_text. Deterministic: while a worker is blocked INSIDE type_text (holding the
    lock), the lock is locked(); once on_final returns, it is not. No fixed sleeps."""
    started = threading.Event()
    release = threading.Event()

    class _BlockingBackend:
        def __init__(self):
            self.typed = []

        def type_text(self, text):
            started.set()  # signal: we are inside type_text
            release.wait(
                timeout=2.0
            )  # hold so the probe can observe the lock being held
            self.typed.append(text)

    probe = _BlockingBackend()
    d, _, _, _ = _make_daemon(backend=probe)
    d.start()
    worker = threading.Thread(target=d.on_final, args=("hello world",))
    worker.start()
    assert _wait_for(started.is_set), "type_text never started (worker stalled)"
    assert d._on_final_lock.locked() is True, "lock must be held while type_text runs"
    release.set()  # let the worker finish
    worker.join(timeout=2.0)
    assert not worker.is_alive(), "on_final worker did not finish"
    assert d._on_final_lock.locked() is False, (
        "lock must be released once on_final returns"
    )
    assert probe.typed == ["hello world "]  # commit: final with the GLUED space (Rev 3d)


def test_on_final_serializes_two_concurrent_callbacks():
    """Two on_final callbacks fired concurrently run strictly sequentially: type_text calls never
    overlap (max in-flight == 1) and both texts are typed. In a no-lock (buggy) build the second
    worker enters type_text during the gate window and max_in_flight becomes 2 -> this asserts fail."""
    gate = threading.Event()

    class _ConcurrencyBackend:
        def __init__(self):
            self.typed = []
            self.max_in_flight = 0
            self._in_flight = 0
            self._guard = threading.Lock()

        def type_text(self, text):
            with self._guard:
                self._in_flight += 1
                if self._in_flight > self.max_in_flight:
                    self.max_in_flight = self._in_flight
            gate.wait(
                timeout=2.0
            )  # a second call WOULD overlap here if on_final were unserialized
            with self._guard:
                self._in_flight -= 1
            self.typed.append(text)

    probe = _ConcurrencyBackend()
    d, _, _, _ = _make_daemon(backend=probe)
    d.start()
    t1 = threading.Thread(target=d.on_final, args=("alpha",))
    t2 = threading.Thread(target=d.on_final, args=("bravo",))
    t1.start()
    t2.start()
    # Wait until one worker is blocked inside type_text (holding the lock), then give the second a
    # clear window to (wrongly) enter. Under the lock the second is blocked on _on_final_lock.
    assert _wait_for(lambda: probe.max_in_flight >= 1), "no worker reached type_text"
    _time.sleep(0.2)  # let the second worker attempt entry
    assert probe.max_in_flight == 1, (
        "type_text calls overlapped — on_final is not serialized"
    )
    gate.set()  # release the blocked worker(s)
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)
    assert not t1.is_alive() and not t2.is_alive(), "workers did not finish"
    assert sorted(probe.typed) == ["alpha ", "bravo "]  # text+space GLUED per commit (Rev 3d)


# --- start / stop / toggle ---


def test_start_arms():
    d, fb, rec, be = _make_daemon()
    d.start()
    assert d.is_listening() is True
    assert rec.mic == [True]
    assert fb.listening_states == [True]


def test_stop_disarms_and_aborts_when_text_in_flight():
    d, fb, rec, be = _make_daemon()
    d.start()
    d._text_in_flight.set()  # simulate the run() loop blocked inside recorder.text()
    d.stop()
    assert d.is_listening() is False
    assert rec.mic == [True, False]
    assert rec.aborts >= 1  # text() was in flight -> abort() is the correct nudge
    assert fb.listening_states == [True, False]


def test_stop_skips_abort_when_no_text_in_flight():
    # validation Issue 1: abort() blocks forever on was_interrupted.wait() when no thread is in
    # text() (set ONLY inside text()). stop() must NOT call abort() in that case — the listening
    # Event gate + set_microphone(False) already guarantee the instant disarm; abort() is a no-op
    # here and skipping it eliminates the voicectl stop/toggle/quit hang.
    d, fb, rec, be = _make_daemon()
    d.start()
    assert not d._text_in_flight.is_set()  # boot: no thread in text()
    d.stop()
    assert d.is_listening() is False
    assert rec.aborts == 0  # no thread in text() -> abort() correctly skipped


def test_toggle_off_to_on_arms():
    d, fb, rec, be = _make_daemon()
    assert d.is_listening() is False
    d.toggle()
    assert d.is_listening() is True
    assert rec.mic == [True]


def test_toggle_on_to_off_disarms():
    d, fb, rec, be = _make_daemon()
    d.start()
    d._text_in_flight.set()  # run() loop blocked inside recorder.text() -> abort() is valid
    d.toggle()
    assert d.is_listening() is False
    assert rec.mic == [True, False]
    assert rec.aborts >= 1


def test_toggle_is_an_invololution():
    d, _, _, _ = _make_daemon()
    before = d.is_listening()
    d.toggle()
    d.toggle()  # noqa: E702 (involution: two toggles == identity)
    assert d.is_listening() is before


def test_stop_never_calls_recorder_shutdown():
    d, fb, rec, be = _make_daemon()
    d.start()
    d.stop()  # noqa: E702 (compact arm-then-disarm setup)
    assert rec.shutdowns == 0  # Critical #3: shutdown() is ONLY for quit (P1.M4.T2.S2)


# --- request_shutdown ---


def test_request_shutdown_sets_event_aborts_and_tears_down_child():
    # BUG-1 fix: request_shutdown() now ALSO tears down the recorder-host child (so a run() loop
    # blocked in host.text() unblocks via child death, not just a racy "final"). This mirrors the
    # voicectl quit path. _shutdown is set, abort() wakes any in-flight text(), AND the child is
    # torn down (host.stop() -> rec.shutdown() via the legacy adapter).
    d, fb, rec, be = _make_daemon()
    d._text_in_flight.set()  # run() loop blocked inside recorder.text() -> abort() wakes it
    d.request_shutdown()
    assert d._shutdown.is_set() is True
    assert rec.aborts >= 1  # in-flight text() -> abort() wakes it
    assert (
        rec.shutdowns >= 1
    )  # BUG-1: child teardown so host.text() unblocks on child death


def test_request_shutdown_skips_abort_but_tears_down_when_no_text_in_flight():
    # validation Issue 1: when no thread is blocked in text(), abort() would hang forever on
    # was_interrupted.wait() (set only inside text()). _shutdown.set() is the real signal the
    # run() loop re-checks on its next 0.05s tick; abort() is correctly skipped when idle.
    # BUG-1: the child is STILL torn down (host.stop()) regardless — it's belt-and-suspenders
    # for the idle case but required for the in-text() case, and harmless/idempotent either way.
    d, fb, rec, be = _make_daemon()
    assert not d._text_in_flight.is_set()
    d.request_shutdown()
    assert d._shutdown.is_set() is True
    assert rec.aborts == 0  # no thread in text() -> abort() skipped (would deadlock)
    assert (
        rec.shutdowns >= 1
    )  # BUG-1: child teardown runs regardless (idempotent vs quit path)


# --- validation Issue 2: `voicectl quit` on an UNLOADED daemon lost its reply -----------------
# The quit worker (a ControlServer connection thread) runs request_shutdown() -> on_quit=
# shutdown(). With _host is None, request_shutdown() returned WITHOUT claiming _shutdown_done
# or signalling _teardown_done; main()'s racing shutdown() (run() had exited on _shutdown)
# claimed instead, then hit its own `host is None` early return — which bypassed the
# try/finally that signals _teardown_done. The worker resumed, saw already_claimed=True, and
# blocked in _teardown_done.wait(_TEARDOWN_WAIT_TIMEOUT) on an event that would never fire;
# process exit then killed the daemon-thread worker before it wrote the reply -> the client
# saw EOF ("daemon closed the connection without replying") and exited 1.


class _SlowStopKeyListener:
    """KeyListener double whose FIRST stop() is slow (the real evdev listener closes N keyboard
    fds + joins N reader threads — hundreds of ms); later calls are instant (the idempotent
    second call main()'s finally makes)."""

    def __init__(self, first_stop_s: float = 0.3) -> None:
        self._first_stop_s = first_stop_s
        self.stops = 0

    def stop(self) -> None:
        self.stops += 1
        if self.stops == 1:
            _time.sleep(self._first_stop_s)


def test_quit_unloaded_request_shutdown_claims_and_signals_teardown():
    """request_shutdown() with no host must CLAIM _shutdown_done and SET _teardown_done.

    The old bare `if self._host is None: return` left both untouched, so the concurrent
    main-thread shutdown() claimed and early-returned without signalling — the lost-reply
    deadlock's root (validation Issue 2)."""
    d, _fb = _make_lazy_daemon()
    assert d._host is None
    d.request_shutdown()
    assert d._shutdown.is_set() is True
    assert getattr(d, "_shutdown_done", False) is True
    assert d._teardown_done.is_set()  # the signal whose absence lost the quit reply
    d.shutdown()  # must return immediately (no _TEARDOWN_WAIT_TIMEOUT burn on a set event)


def test_quit_unloaded_shutdown_signals_teardown_on_early_return():
    """shutdown() with no host must SET _teardown_done even on its early-return path.

    The early return sat BEFORE the try/finally that signals the event, so a shutdown() that
    claimed the teardown and then found no host left waiters stranded (validation Issue 2)."""
    d, _fb = _make_lazy_daemon()
    assert d._host is None
    d.shutdown()
    assert getattr(d, "_shutdown_done", False) is True  # claimed
    assert d._teardown_done.is_set()  # and signalled


def test_quit_unloaded_reply_race_worker_not_stranded(monkeypatch):
    """The exact reported interleaving, deterministically.

    Worker: request_shutdown() then on_quit shutdown() whose key_listener.stop() is slow (the
    real evdev cost). Main: shutdown() from the run()-exited finally, which claims and
    early-returns on host None. Post-fix, the worker's request_shutdown() claims + signals
    FIRST, so main's shutdown() and the worker's own shutdown() both see the set event and
    return at once — the reply window survives process exit. (Pre-fix the worker burned the
    full _TEARDOWN_WAIT_TIMEOUT and this assert fires at the 2s deadline.)"""
    monkeypatch.setattr(daemon, "_TEARDOWN_WAIT_TIMEOUT", 5.0)  # pre-fix this blocks 5s
    cfg = hermetic_cfg(VoiceTypingConfig())
    fb = _DaemonFakeFeedback()
    d = daemon.VoiceTypingDaemon(
        cfg,
        fb,
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
        key_listener=_SlowStopKeyListener(first_stop_s=0.3),
    )
    assert d._host is None

    done = threading.Event()

    def _quit_worker() -> None:
        d.request_shutdown()  # what ControlServer._dispatch("quit") does first
        d.shutdown()  # on_quit — slow first stop() mirrors the real evdev listener
        done.set()

    t = threading.Thread(target=_quit_worker, name="quit-worker", daemon=True)
    t.start()
    _time.sleep(0.05)  # let the worker enter its slow key_listener.stop()
    d.shutdown()  # main()'s finally — claims / early-returns on host None (the old bug)
    assert done.wait(timeout=2.0), (
        "quit worker still blocked 2s after main's shutdown(): _teardown_done was not "
        "signalled (validation Issue 2 regression — the voicectl reply would be lost)"
    )
    assert d._teardown_done.is_set()


# --- validation Issue 1: abort()-deadlock regression (run-loop integration) ---
# RealtimeSTT's abort() blocks on was_interrupted.wait(), set ONLY inside text(). When the run()
# loop is disarmed/idle (in time.sleep(0.05)) nothing sets that event, so an unconditional abort()
# blocks FOREVER — that hung voicectl stop/toggle(off)/quit intermittently. _safe_abort() gates
# abort() on _text_in_flight (set by run() around recorder.text()), so a stop while the loop is
# IDLE returns instantly (no abort) instead of hanging. These pin both halves of that fix.


def test_stop_while_run_loop_idle_does_not_abort_and_does_not_hang(monkeypatch):
    """voicectl stop while the loop is disarmed/idle must return instantly (validation Issue 1).

    The run() loop is NOT in text() (not listening), so abort() would block forever. _safe_abort()
    skips it; stop() returns. A bounded wait proves it doesn't hang.
    """
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    d, fb, rec, be = _make_daemon()
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        _wait_for(lambda: d._start_monotonic is not None, timeout=2.0)  # run() booted
        assert not d.is_listening()  # disarmed at boot
        assert not d._text_in_flight.is_set()  # loop idle in time.sleep(0.05)
        done = threading.Event()

        def _stop():
            d.stop()
            done.set()

        threading.Thread(target=_stop, daemon=True).start()
        assert done.wait(timeout=3.0), "stop() hung >3s (abort() deadlock regression)"
        assert rec.aborts == 0  # idle -> abort() correctly skipped
    finally:
        d.request_shutdown()
    assert _wait_for(lambda: not t.is_alive(), timeout=2.0), "run() thread did not exit"
    t.join(timeout=2.0)


def test_quit_while_run_loop_idle_returns_promptly(monkeypatch):
    """voicectl quit while the loop is disarmed/idle must not hang (validation Issue 1).

    Mirrors the stop() regression: request_shutdown() skips abort() when no thread is in text();
    _shutdown.set() is the real signal the loop re-checks on its 0.05s tick. A bounded wait proves
    the quit path (the one that intermittently dropped the reply -> exit 1) returns promptly.
    """
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    d, fb, rec, be = _make_daemon()
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        _wait_for(lambda: d._start_monotonic is not None, timeout=2.0)
        assert not d._text_in_flight.is_set()  # idle
        done = threading.Event()

        def _quit():
            d.request_shutdown()
            done.set()

        threading.Thread(target=_quit, daemon=True).start()
        assert done.wait(timeout=3.0), (
            "request_shutdown() hung >3s (abort() deadlock regression)"
        )
        assert rec.aborts == 0  # idle -> abort() skipped
    finally:
        d.request_shutdown()
    assert _wait_for(lambda: not t.is_alive(), timeout=2.0)
    t.join(timeout=2.0)


def test_stop_while_text_in_flight_aborts_and_unblocks_loop(monkeypatch):
    """The happy half of the fix: when the loop IS blocked in text(), stop() must still abort().

    _safe_abort() only skips abort() when _text_in_flight is clear; when it is set (the loop is
    inside recorder.text()) abort() is the correct nudge that unblocks text() so the loop can
    re-check _listening and exit. A stub recorder whose text() blocks until aborted proves the
    loop unblocks.
    """
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)

    class _BlockingRecorder(_StubRecorder):
        """text() blocks until abort() is called, then returns (mimics RealtimeSTT)."""

        def __init__(self):
            super().__init__()
            self._abort_event = threading.Event()

        def text(self, on_transcription_finished=None):
            self.text_calls += 1
            self.last_callback = on_transcription_finished
            self._abort_event.wait(timeout=5.0)  # block until abort() (or 5s safety)
            return ""

        def abort(self):
            self.aborts += 1
            self._abort_event.set()  # unblock the in-flight text()

    rec = _BlockingRecorder()
    d, fb, _rec, be = _make_daemon(recorder=rec)
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        d.start()
        assert _wait_for(lambda: d._text_in_flight.is_set(), timeout=2.0), (
            "loop did not enter text()"
        )
        done = threading.Event()

        def _stop():
            d.stop()
            done.set()

        threading.Thread(target=_stop, daemon=True).start()
        assert done.wait(timeout=3.0), "stop() hung >3s"
        assert rec.aborts >= 1  # text() was in flight -> abort() fired
    finally:
        d.request_shutdown()
    assert _wait_for(lambda: not t.is_alive(), timeout=2.0)
    t.join(timeout=2.0)


def test_request_shutdown_unblocks_loop_when_abort_does_not_fire_final(monkeypatch):
    """BUG-1 regression: SIGTERM while listening must exit promptly even when the aborted
    recorder.text() does NOT fire a final.

    The real failure: while the run() loop is blocked in host.text(), the SIGTERM handler calls
    request_shutdown(). The child's aborted recorder.text() does NOT always emit a "final" (it
    returns silently ~40% of the time), so _safe_abort() alone leaves host.text()'s wait-loop
    stranded -> the run() loop never re-checks _shutdown -> main()'s finally never runs -> systemd
    SIGKILLs after TimeoutStopSec. The fix: request_shutdown() ALSO tears down the child
    (host.stop()), so host.text()'s wait-loop detects child death and returns within ~0.5s.

    This stub mimics the REAL RecorderHost.text() loop: it blocks on a final-event until either a
    final arrives OR the host is stopped (child death). Pre-fix (abort-only, no stop()) this hung
    indefinitely because abort() never produced a final; post-fix the loop exits within the
    bounded wait because stop() marks the host dead.
    """
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)

    class _StrandingHost(_FakeHost):
        """Mimics RecorderHost.text(): blocks on a final-event OR host death (stop()).

        abort() sets the child abort event (as in production) but the recorder does NOT fire a
        final on abort (the racy ~40% path). Only stop() (child teardown) unblocks text().
        """

        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._final_evt = threading.Event()
            self._dead = False

        def text(self, on_final):
            self.recorder.text_calls += 1
            self.recorder.last_callback = on_final
            # Mirror RecorderHost.text()'s wait loop: return on final OR death.
            while not self._final_evt.wait(timeout=0.05):
                if self._dead:
                    return

        def abort(self):
            self.recorder.abort()  # set, but NO final fires (the race) -> text() stays blocked

        def stop(self, timeout=5.0):
            self._dead = True  # child death -> host.text()'s loop returns
            super().stop(timeout=timeout)

    factory = _fake_host_factory()
    _orig_factory = factory

    def _wrap(*a, **k):
        h = _orig_factory(*a, **k)
        # rebuild as a _StrandingHost sharing the same cfg/callbacks
        s = _StrandingHost(*a, **k)
        s.recorder = h.recorder
        s.device = h.device
        return s

    d, fb = _make_lazy_daemon(host_factory=_wrap)
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        d.start()  # first arm lazily spawns the host
        assert _wait_for(lambda: d._text_in_flight.is_set(), timeout=2.0), (
            "loop did not enter text()"
        )
        # SIGTERM path: request_shutdown() must unblock host.text() via child teardown (BUG-1 fix).
        d.request_shutdown()
        assert _wait_for(lambda: not t.is_alive(), timeout=3.0), (
            "BUG-1: run() thread did not exit within 3s — request_shutdown() failed to unblock "
            "a stranded host.text() (child teardown missing?)"
        )
    finally:
        d.request_shutdown()
        _wait_for(lambda: not t.is_alive(), timeout=2.0)
    t.join(timeout=2.0)
    assert not t.is_alive()


# ===========================================================================
# P1.M1.T2.S3 — concurrent request_shutdown + shutdown (SIGTERM double-teardown race)
# End-to-end regression for bugfix Issue 1: drives the REAL run() loop + lazy host spawn on
# arm, runs request_shutdown (signal thread) + shutdown (main-thread finally) CONCURRENTLY,
# and asserts exactly ONE host.stop() (single-flight), wall < 8s, clean run-thread exit.
# (S1's _CountingHost/_GatedHost unit tests above prove the mechanics WITHOUT the run loop;
#  THIS test wires them through the real lifecycle — bug_analysis.md §Test Gap.)
# ===========================================================================


def test_concurrent_request_shutdown_and_shutdown_only_one_stop(monkeypatch):
    """SIGTERM-path regression (bugfix Issue 1 / P1.M1.T2.S3).

    The real SIGTERM race: the signal-handler thread runs request_shutdown() (tears the child
    down via _bounded_shutdown() -> host.stop()) WHILE main()'s finally-block runs
    daemon.shutdown() CONCURRENTLY. Pre-fix (pre-P1.M1.T2.S1) BOTH called _bounded_shutdown()
    -> host.stop() TWICE -> the double teardown that blew systemd's 15s TimeoutStopSec -> SIGKILL.
    Post-fix, shutdown() WAITS on _teardown_done instead of a 2nd teardown, so exactly ONE
    host.stop() runs.

    This is the END-TO-END proof (vs S1's unit-level _GatedHost test above): real run()
    loop in a thread + real lazy host spawn on arm (host_factory) + concurrent request_shutdown
    (thread A) + shutdown (thread B). bug_analysis.md §Test Gap: 'No existing test exercises
    the concurrent request_shutdown() + shutdown() path (the SIGTERM path) ... with a real
    _FakeHost' — this is that test.

    The default _FakeHost.stop() returns INSTANTLY (_StubRecorder.shutdown() is a counter++),
    so it gives no concurrency-overlap window. _GatedFakeHost.stop() blocks on a release Event
    to GUARANTEE the in-flight window during which shutdown() is observed WAITING (not starting
    a 2nd stop). Its text() mirrors RecorderHost.text() (blocks until final or child death), so
    run() is genuinely listening when the SIGTERM fires (same shape as the _StrandingHost test).
    """
    _cuda_resolve(
        monkeypatch, daemon.cuda_check.CUDA_DEFAULTS
    )  # hermetic (belt-and-suspenders)

    class _GatedFakeHost(_FakeHost):
        """A _FakeHost whose stop() blocks on a release gate (the in-flight teardown window)
        and whose text() blocks until child death — so a concurrent shutdown() can be observed
        WAITING on _teardown_done instead of starting a 2nd host.stop(). Full _FakeHost surface
        preserved so run()/_load_host/arm work unchanged."""

        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._final_evt = threading.Event()
            self._dead = False
            self.stop_entered = threading.Event()
            self.stop_release = threading.Event()

        def text(self, on_final):
            self.recorder.text_calls += 1
            self.recorder.last_callback = on_final
            # Mirror RecorderHost.text()'s wait loop: return on final OR child death (stop()).
            while not self._final_evt.wait(timeout=0.05):
                if self._dead:
                    return  # child death -> host.text() returns -> run() re-checks _shutdown

        def stop(self, timeout=5.0):
            self.stop_calls += 1
            self._alive = False
            self._dead = True  # child death -> any blocked text() returns (run() exits)
            self.stop_entered.set()  # tell the test we are INSIDE the teardown
            self.stop_release.wait(
                timeout=5.0
            )  # in-flight teardown window (bounded; never hangs)

    def _factory(*a, **k):
        return _GatedFakeHost(*a, **k)

    d, _fb = _make_lazy_daemon(host_factory=_factory)
    t_run = threading.Thread(target=d.run, daemon=True)
    t_run.start()
    wall_start = _time.monotonic()
    host = None
    t_sig = None
    t_main = None
    main_done = threading.Event()
    try:
        _wait_for(lambda: d._start_monotonic is not None, timeout=2.0)  # run() booted
        d.start()  # first arm lazily spawns the gated host (_load_host -> factory -> _arm)
        assert _wait_for(lambda: d._text_in_flight.is_set(), timeout=2.0), (
            "loop did not enter text()"
        )
        host = d._host
        assert isinstance(host, _GatedFakeHost), "arm did not spawn the gated host"

        # --- Thread A: the SIGTERM signal-handler analog ---
        t_sig = threading.Thread(
            target=d.request_shutdown, name="sigterm-sig", daemon=True
        )
        t_sig.start()
        # request_shutdown claimed _shutdown_done + is INSIDE host.stop() (blocked on stop_release).
        assert host.stop_entered.wait(timeout=2.0), (
            "request_shutdown did not reach host.stop()"
        )
        assert d._shutdown_done is True  # the single-flight CLAIM
        assert not d._teardown_done.is_set()  # teardown still in flight

        # --- Thread B: main()'s finally-block analog (runs CONCURRENTLY with A) ---
        def _main_shutdown():
            d.shutdown()
            main_done.set()

        t_main = threading.Thread(
            target=_main_shutdown, name="sigterm-main", daemon=True
        )
        t_main.start()
        _time.sleep(0.2)  # let shutdown() reach _teardown_done.wait()

        # CORE REGRESSION ASSERT: B is WAITING, NOT starting a 2nd host.stop().
        assert host.stop_calls == 1, (
            f"shutdown() started a SECOND host.stop() (double teardown!) stop_calls={host.stop_calls}"
        )
        assert not main_done.is_set(), (
            "shutdown() returned before the in-flight teardown finished"
        )

        # Release the in-flight teardown -> A finishes -> _teardown_done set -> B's wait returns.
        host.stop_release.set()
        assert _wait_for(main_done.is_set, timeout=5.0), (
            "shutdown() did not return after release"
        )
        t_sig.join(timeout=5.0)
        t_main.join(timeout=5.0)
        assert not t_sig.is_alive() and not t_main.is_alive(), (
            "shutdown threads did not finish"
        )

        # run() exits: request_shutdown set _shutdown first; text() saw _dead -> returned.
        assert _wait_for(lambda: not t_run.is_alive(), timeout=3.0), (
            "run() thread did not exit cleanly"
        )

        # FINAL regression asserts: still exactly ONE teardown; bounded wall time.
        assert host.stop_calls == 1, (
            f"double teardown after release! stop_calls={host.stop_calls}"
        )
        wall = _time.monotonic() - wall_start
        assert wall < 8.0, (
            f"total wall time {wall:.2f}s >= 8s (bounded-teardown regression?)"
        )
    finally:
        # ALWAYS release + signal + join so no thread is left blocked (test isolation).
        if host is not None:
            host.stop_release.set()
        d.request_shutdown()  # idempotent under S1's _shutdown_done guard; re-sets _shutdown
        if t_sig is not None:
            t_sig.join(timeout=5.0)
        if t_main is not None:
            t_main.join(timeout=5.0)
        _wait_for(lambda: not t_run.is_alive(), timeout=3.0)
        t_run.join(timeout=3.0)
    assert not t_run.is_alive(), "run() thread still alive after teardown"


# --- run() loop ---


def test_run_loop_not_listening_does_not_call_text(monkeypatch):
    _cuda_resolve(
        monkeypatch, daemon.cuda_check.CUDA_DEFAULTS
    )  # hermetic: run()->_log_resolved_device() probes cuda
    d, fb, rec, be = _make_daemon()
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        _wait_for(lambda: True, timeout=0.2)  # let it sleep-loop a moment
        assert rec.text_calls == 0  # not listening → never calls text()
    finally:
        d.request_shutdown()
        _wait_for(lambda: not t.is_alive(), timeout=2.0)
        t.join(timeout=2.0)  # noqa: E702
    assert not t.is_alive()


def test_run_closes_capture_stream_at_boot_while_not_listening(monkeypatch):
    # Regression: validation Issue 2. The recorder is constructed with use_microphone=True so
    # RealtimeSTT opens the PyAudio capture stream in __init__. The "listening" Event is cleared
    # at boot but that gate only suppresses recorder.text() OUTPUT — it does NOT close the physical
    # capture stream, so without an explicit set_microphone(False) in run() the mic stays
    # hot-capturing (PipeWire: an uncorked source-output) while voicectl status reports listening:
    # off. run() must match the device capture state to the listening gate from boot.
    _cuda_resolve(
        monkeypatch, daemon.cuda_check.CUDA_DEFAULTS
    )  # hermetic: run()->_log_resolved_device() probes cuda
    d, fb, rec, be = _make_daemon()
    assert rec.mic == []  # pre-run: no set_microphone calls yet
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        # wait for the boot-time set_microphone(False) (the recorder is resident before the loop)
        assert _wait_for(lambda: False in rec.mic, timeout=1.0), rec.mic
    finally:
        d.request_shutdown()
        _wait_for(lambda: not t.is_alive(), timeout=2.0)
        t.join(timeout=2.0)  # noqa: E702
    assert not t.is_alive()
    assert rec.mic[-1] is False  # boot left the capture stream closed (not listening)
    assert rec.text_calls == 0  # and text() was never entered (not listening)


def test_run_loop_calls_text_when_listening_then_exits_on_shutdown(monkeypatch):
    _cuda_resolve(
        monkeypatch, daemon.cuda_check.CUDA_DEFAULTS
    )  # hermetic: run()->_log_resolved_device() probes cuda
    d, fb, rec, be = _make_daemon()
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        d.start()
        assert _wait_for(lambda: rec.text_calls >= 2, timeout=2.0), rec.text_calls
    finally:
        d.request_shutdown()
    assert _wait_for(lambda: not t.is_alive(), timeout=2.0), "run() thread did not exit"
    t.join(timeout=2.0)
    assert not t.is_alive()


def test_run_sets_uptime_after_start(monkeypatch):
    _cuda_resolve(
        monkeypatch, daemon.cuda_check.CUDA_DEFAULTS
    )  # hermetic: run()->_log_resolved_device() probes cuda
    d, fb, rec, be = _make_daemon()
    assert d.uptime_s == 0.0  # not started yet
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        _wait_for(
            lambda: d.uptime_s >= 0.0 and d._start_monotonic is not None, timeout=1.0
        )
        assert d.uptime_s >= 0.0
    finally:
        d.request_shutdown()
        _wait_for(lambda: not t.is_alive(), timeout=2.0)
        t.join(timeout=2.0)  # noqa: E702


# ===========================================================================
# P1.M4.T1.S3 — Per-utterance latency logging (LatencyLog + structured log line + device log)
# (ADDITIVE — everything above is S1+S2; do not change it.)
# ===========================================================================
# NOTE: `re` + `time as _time` are imported at module top (S1/S2 sections) — reused here.


# --- LatencyLog unit tests ---


def test_latencylog_partial_count_and_reset():
    lat = daemon.LatencyLog()
    lat.note_partial("a")
    lat.note_partial("b")
    rec = lat.finalize_utterance(text="ab", t_final_ready=10.0, t_typed=10.05)
    assert rec["partials"] == 2
    # reset: a new finalize with no partials between reads 0
    rec2 = lat.finalize_utterance(text="x", t_final_ready=11.0, t_typed=11.01)
    assert rec2["partials"] == 0


def test_latencylog_speech_end_and_deltas():
    lat = daemon.LatencyLog()
    t0 = _time.monotonic()
    lat.note_speech_end()
    rec = lat.finalize_utterance(
        text="hi", t_final_ready=t0 + 0.600, t_typed=t0 + 0.634
    )
    assert rec["t_speech_end"] is not None
    assert rec["speech_end_to_final_ms"] == 600.0  # 0.600s -> 600.0ms (rounded 0.1)
    assert rec["final_to_typed_ms"] == 34.0  # 0.034s -> 34.0ms
    assert rec["total_ms"] == 634.0


def test_latencylog_no_speech_end_yields_na_deltas():
    lat = daemon.LatencyLog()
    rec = lat.finalize_utterance(text="hi", t_final_ready=5.0, t_typed=5.02)
    assert rec["t_speech_end"] is None
    assert rec["speech_end_to_final_ms"] is None
    assert rec["total_ms"] is None
    assert rec["final_to_typed_ms"] == 20.0  # always present


def test_latencylog_ring_buffer_bounded_and_snapshot_copy():
    lat = daemon.LatencyLog(ring_size=3)
    for i in range(5):
        lat.finalize_utterance(
            text=str(i), t_final_ready=float(i), t_typed=float(i) + 0.01
        )
    snap = lat.snapshot()
    assert [r["text"] for r in snap] == ["2", "3", "4"]  # oldest evicted; newest last
    snap.append("mutate")  # snapshot is a copy
    assert len(lat.snapshot()) == 3


# --- _build_callbacks(fb, latency) wiring ---


def test_build_callbacks_threads_latency_into_partial_and_vad_stop():
    fb = _FakeFeedback()
    lat = daemon.LatencyLog()
    cb = daemon._build_callbacks(fb, lat)
    cb["on_realtime_transcription_stabilized"]("hello")
    cb["on_realtime_transcription_stabilized"]("hello world")
    cb["on_vad_stop"]()
    assert fb.partials == ["hello", "hello world"]  # feedback still driven
    assert fb.phases == ["listening"]  # set_phase still driven
    rec = lat.finalize_utterance(text="hello world", t_final_ready=1.0, t_typed=1.02)
    assert rec["partials"] == 2
    assert rec["t_speech_end"] is not None  # note_speech_end fired


def test_build_callbacks_latency_none_is_noop():
    # S1 behavior preserved: latency=None -> no extra side effect; phases/partials unchanged.
    fb = _FakeFeedback()
    cb = daemon._build_callbacks(fb, None)
    cb["on_realtime_transcription_stabilized"]("hi")
    cb["on_vad_stop"]()
    assert fb.partials == ["hi"]
    assert fb.phases == ["listening"]


# --- on_final emits the structured latency line + populates the ring buffer ---


def _grep_latency_line(messages):
    for m in messages:
        if m.startswith(daemon._LATENCY_LOG_PREFIX) and "event=utterance_final" in m:
            return m
    return None


def test_on_final_emits_structured_latency_line(caplog):
    d, fb, rec, be = _make_daemon()
    d._latency.note_speech_end()
    _time.sleep(0.001)
    with caplog.at_level(logging.INFO, logger="voice_typing.daemon"):
        d.start()
        d.on_final("hello world")
    line = _grep_latency_line([r.getMessage() for r in caplog.records])
    assert line is not None, "no latency line emitted"
    assert line.startswith("voice-typing latency: event=utterance_final")
    assert "final_to_typed_ms=" in line and "total_ms=" in line and "partials=" in line
    assert "speech_end_to_final_ms=" in line and "ts_epoch=" in line
    assert "text='hello world'" in line  # %r of cleaned text
    # total_ms is a number (t_speech_end was set) -> not n/a
    assert re.search(r"total_ms=\d", line)
    # S2 behavior preserved (commit emits the latency line on the streaming path too):
    assert be.typed == ["hello world "] and fb.finals == ["hello world"]  # glued space (Rev 3d)


def test_on_final_latency_line_na_when_no_vad_stop(caplog):
    d, fb, rec, be = _make_daemon()
    with caplog.at_level(logging.INFO, logger="voice_typing.daemon"):
        d.start()
        d.on_final("quick")  # no note_speech_end -> t_speech_end None
    line = _grep_latency_line([r.getMessage() for r in caplog.records])
    assert line is not None
    assert "speech_end_to_final_ms=n/a" in line
    assert "total_ms=n/a" in line
    assert re.search(r"final_to_typed_ms=\d", line)  # always numeric
    # ring buffer still got a record
    snap = d._latency.snapshot()
    assert len(snap) == 1 and snap[0]["text"] == "quick"


def test_on_final_populates_ring_buffer_snapshot():
    d, _, _, _ = _make_daemon()
    d._latency.note_speech_end()
    d.start()
    d.on_final("one")
    d._latency.note_speech_end()
    d.on_final("two")
    snap = d._latency.snapshot()
    assert [r["text"] for r in snap] == ["one", "two"]


def test_on_final_rejected_hallucination_emits_no_latency_line(caplog):
    d, _, _, _ = _make_daemon()
    with caplog.at_level(logging.INFO, logger="voice_typing.daemon"):
        d.start()
        d.on_final("thank you.")  # blocklist -> clean() None -> early return
    line = _grep_latency_line([r.getMessage() for r in caplog.records])
    assert line is None
    assert d._latency.snapshot() == []


# --- run() logs the resolved device/models at startup ---


def test_run_logs_resolved_device_at_startup(monkeypatch, caplog):
    # The daemon NEVER probes cuda_check itself (VT-001): the startup line prints the cached
    # UN-PROBED config (device=cfg.asr.device + model=cfg.asr.lite_model) until a child arms.
    d, _, _, _ = _make_daemon()
    import threading

    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        _wait_for(
            lambda: any("device resolved" in r.getMessage() for r in caplog.records)
            if caplog.records
            else False,
            timeout=2.0,
        ) or None
        msgs = [r.getMessage() for r in caplog.records]
    finally:
        d.request_shutdown()
        _wait_for(lambda: not t.is_alive(), timeout=2.0)
        t.join(timeout=2.0)
    assert any("voice-typing device resolved:" in m for m in msgs), msgs
    dev_line = next(m for m in msgs if "device resolved" in m)
    assert "device=cuda" in dev_line and "model=small.en" in dev_line


# ===========================================================================
# P1.M4.T2.S1 — VoiceTypingDaemon.status_snapshot() + _resolved_device() (ADDITIVE)
# (status_snapshot reads the LIVE in-memory Feedback state + caches the cuda_check probe once.
#  Uses a REAL Feedback so .snapshot() exists; reuses S2's _StubRecorder/_FakeBackend for the
#  daemon's recorder/backend slots, and S1's _cuda_resolve to force the device path hermetically.)
# ===========================================================================
from voice_typing.config import FeedbackConfig  # noqa: E402 (mid-file: T2.S1 section import)
from voice_typing.feedback import Feedback  # noqa: E402


def _make_daemon_with_feedback(tmp_path, monkeypatch, *, cuda=True):
    """A real VoiceTypingDaemon whose _feedback is a real Feedback (has .snapshot()).

    cuda_check.resolve_device_and_models is monkeypatched (via S1's _cuda_resolve) for hermetic
    device values. state_file lives under tmp_path so the Feedback write never touches the OS
    runtime dir. Returns (daemon, feedback).
    """
    _cuda_resolve(
        monkeypatch,
        daemon.cuda_check.CUDA_DEFAULTS if cuda else daemon.cuda_check.CPU_FALLBACK,
    )
    cfg = hermetic_cfg(
        VoiceTypingConfig(feedback=FeedbackConfig(state_file=str(tmp_path / "state.json")))
    )  # non-empty private tmp state PRESERVED (P1.M1.T1.S2 precedence)
    fb = Feedback(cfg.feedback)
    rec = _StubRecorder()
    be = _FakeBackend()
    return daemon.VoiceTypingDaemon(
        cfg, fb, recorder=rec, backend=be, mic_prober=_ok_probe
    ), fb


def test_status_snapshot_keys_and_cuda_values(tmp_path, monkeypatch):
    # VT-001: the daemon must NEVER call cuda_check.resolve_device_and_models for status (that
    # would import ctranslate2/torch + touch the CUDA driver in the DAEMON process, breaking the
    # recorder-host subprocess architecture's core invariant). Assert it is not invoked.
    calls = {"n": 0}

    def _resolve(defaults=None):
        calls["n"] += 1
        return dict(daemon.cuda_check.CUDA_DEFAULTS)

    monkeypatch.setattr(daemon.cuda_check, "resolve_device_and_models", _resolve)
    d, fb = _make_daemon_with_feedback(tmp_path, monkeypatch, cuda=True)
    fb.update_partial("hello")
    fb.record_final("world")
    s = d.status_snapshot()
    assert (
        set(s)
        == {
            "listening",
            "mode",
            "output_mode",  # 2026-11-27: per-session block/stream (additive)
            "phase",
            "models_loaded",
            "load_error",
            "partial",
            "last_final",
            "uptime_s",
            "device",
            "compute_type",
            "model",
            "mic_ok",
            "mic_error",
            "context_prompt",
            "delivery_mode",  # P1.M3.T3.S2: bulk-delivery status surface (R.5), additive
            "delivery_state",
            "delivery_reason",
            "last_confirmed_op",
            "native",  # P1.M1.T4.S6: the native editor session block (additive, always present)
            "vocabulary_profile",  # P1.M4.T3.S2: PRD §4.11 vocabulary status (additive —
            "vocabulary_hints",  # counts/codes only, never entries)
        }
    )  # P1.M1.T2.S2: ONE 'model' key (Rev 2); + context_prompt (P1.M2.T5.S2, additive label); + 4 delivery keys (P1.M3.T3.S2); + 2 vocabulary keys (P1.M4.T3.S2)
    assert (
        s["listening"] is False
        and s["partial"] == "world"
        and s["last_final"] == "world"
    )  # record_final writes the final into partial so the status matches the screen
    assert (
        s["phase"] == "idle" and s["models_loaded"] is True and s["load_error"] == ""
    )  # P1.M2.T2.S1: injected recorder -> loaded
    assert s["mode"] == "lite"  # Rev 2: the CONSTANT mode (§4.6 schema stable)
    # device/compute_type/model come from the UN-PROBED config (VT-001) until the child reports
    # its actual resolved device on arm. These mirror the config<->cuda_check shared defaults
    # (float16 since bcfd171 — the Ampere RTX 3080 Ti daily-driver default), so this also pins
    # that the config<->cuda_check defaults have not drifted.
    assert s["device"] == "cuda" and s["compute_type"] == "float16"
    assert s["model"] == "small.en"
    assert (
        s["mic_ok"] is True and s["mic_error"] == ""
    )  # S1's _ok_probe via _make_daemon_with_feedback
    # P1.M3.T3.S2: delivery keys come from the LIVE Feedback snapshot; with nothing wired
    # they read as the seeds (surface unwired until P1.M6.T2.S1).
    assert (
        s["delivery_mode"] == "stream-edit"
        and s["delivery_state"] == "inactive"
        and s["delivery_reason"] == ""
        and s["last_confirmed_op"] == ""
    )
    assert calls["n"] == 0, (
        "status_snapshot must NOT call cuda_check.resolve_device_and_models (VT-001)"
    )


def test_status_snapshot_reflects_live_delivery_surface(tmp_path, monkeypatch):
    """P1.M3.T3.S2 (repinned P1.M1.T1.S2): the delivery keys read the LIVE in-memory Feedback
    state — the setters flow into the very next status_snapshot() (no disk). The generic
    surface is 'stream-edit' (bulk-text is rejected at config load; only the feedback-side
    value can differ, and status renders whatever the feedback holds)."""
    d, fb = _make_daemon_with_feedback(tmp_path, monkeypatch)
    assert d.status_snapshot()["delivery_state"] == "inactive"  # seeded default
    fb.set_delivery_mode("stream-edit")
    fb.set_delivery_state("fault", "op-deadline")
    fb.record_confirmed_op("insert seq=7 rev=12 41ms")
    s = d.status_snapshot()
    assert s["delivery_mode"] == "stream-edit"
    assert s["delivery_state"] == "fault"
    assert s["delivery_reason"] == "op-deadline"
    assert s["last_confirmed_op"] == "insert seq=7 rev=12 41ms"
    fb.set_delivery_state("active")  # re-arm clears the stale reason (live)
    s = d.status_snapshot()
    assert s["delivery_state"] == "active" and s["delivery_reason"] == ""


def test_daemon_has_no_bulk_surface():
    """P1.M1.T1.S2: the retired bulk-text path (PRD §4.2sexies) is fully detached from the
    daemon — no routing, no activation, no injection seam; native editor routing is a
    separate future surface, not an output.delivery backend (PRD §4.5)."""
    import inspect

    from voice_typing import daemon
    from voice_typing.config import VoiceTypingConfig

    params = inspect.signature(daemon.VoiceTypingDaemon.__init__).parameters
    assert "bulk_target_factory" not in params
    assert not hasattr(daemon.VoiceTypingDaemon, "_bulk_mode")
    assert not hasattr(daemon.VoiceTypingDaemon, "_bulk_ctrl")
    assert not hasattr(daemon, "_build_default_bulk_target")
    assert not hasattr(daemon, "_BulkTargetBundle")
    with pytest.raises(ValueError, match="retired"):
        VoiceTypingConfig.from_toml({"output": {"delivery": "bulk-text"}})


def test_status_snapshot_reflects_listening_toggle(tmp_path, monkeypatch):
    d, _fb = _make_daemon_with_feedback(tmp_path, monkeypatch)
    assert d.status_snapshot()["listening"] is False
    d.start()
    assert d.status_snapshot()["listening"] is True


def test_status_snapshot_reports_configured_device_when_not_loaded(
    tmp_path, monkeypatch
):
    """VT-001: before a child reports its resolved device, status reflects the CONFIGURED asr.device
    (here cpu) — NOT a cuda_check probe. The daemon must stay CUDA-free; the authoritative
    cuda-vs-cpu-fallback decision is made by the CHILD on arm (see
    test_load_recorder_cpu_fallback_on_cuda_failure). compute_type is derived from the configured
    device (int8 for cpu). Models are the CONFIGURED final/realtime models, not CPU_FALLBACK's.
    """
    calls = {"n": 0}
    monkeypatch.setattr(
        daemon.cuda_check,
        "resolve_device_and_models",
        lambda defaults=None: calls.__setitem__("n", calls["n"] + 1)
        or dict(daemon.cuda_check.CPU_FALLBACK),
    )
    cfg = VoiceTypingConfig(
        asr=AsrConfig(device="cpu"),
        feedback=FeedbackConfig(state_file=str(tmp_path / "state.json")),
    )
    cfg = hermetic_cfg(cfg)
    fb = Feedback(cfg.feedback)
    d = daemon.VoiceTypingDaemon(
        cfg,
        fb,
        recorder=_StubRecorder(),
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
    )
    s = d.status_snapshot()
    assert (
        s["device"] == "cpu" and s["compute_type"] == "int8"
    )  # UN-PROBED configured values
    assert (
        s["model"] == "small.en"
    )  # the CONFIGURED lite_model, NOT CPU_FALLBACK's tiny.en
    assert calls["n"] == 0, "status_snapshot must NOT call cuda_check (VT-001)"


def test_status_snapshot_reflects_mic_health(tmp_path, monkeypatch):
    """bugfix Issue 2 / P1.M1.T2.S2: status_snapshot surfaces self._mic_ok/_mic_error (S1's probe).

    Sets the attrs directly (decoupled from S1's probe mechanics) and asserts they appear in the
    snapshot with the right types (mic_ok bool, mic_error coerced from None -> '').
    """
    d, _fb = _make_daemon_with_feedback(tmp_path, monkeypatch)
    # healthy (default from _ok_probe):
    assert d.status_snapshot()["mic_ok"] is True
    assert d.status_snapshot()["mic_error"] == ""
    # unhealthy — set directly to test the SURFACING (S2's job), not the probe (S1's job):
    d._mic_ok = False
    d._mic_error = "no PyAudio input devices available"
    s = d.status_snapshot()
    assert s["mic_ok"] is False
    assert s["mic_error"] == "no PyAudio input devices available"
    # mic_error None coerces to "" even if a probe ever stores None on a False result:
    d._mic_error = None
    assert d.status_snapshot()["mic_error"] == ""


def test_resolved_device_never_calls_cuda_check(tmp_path, monkeypatch):
    """VT-001: status_snapshot() must NEVER call cuda_check.resolve_device_and_models — not once,
    not ever (the daemon process must stay CUDA-free). Previously this probed + cached; now the
    cache is seeded in __init__ from the un-probed config and replaced only by the child on arm.
    """
    calls = {"n": 0}

    def _resolve(defaults=None):
        calls["n"] += 1
        return dict(daemon.cuda_check.CUDA_DEFAULTS)

    monkeypatch.setattr(daemon.cuda_check, "resolve_device_and_models", _resolve)
    cfg = VoiceTypingConfig(
        feedback=FeedbackConfig(state_file=str(tmp_path / "state.json"))
    )
    cfg = hermetic_cfg(cfg)
    d = daemon.VoiceTypingDaemon(
        cfg,
        Feedback(cfg.feedback),
        recorder=_StubRecorder(),
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
    )
    d.status_snapshot()
    d.status_snapshot()
    assert calls["n"] == 0  # NEVER probed (the cache is seeded from config in __init__)


def test_resolved_device_unaffected_by_cuda_check_failure(tmp_path, monkeypatch):
    """VT-001: a cuda_check failure must have NO effect on status — the daemon never invokes it, so
    it cannot raise into status. Status reports the configured device; it does not degrade to
    'unknown' (that fallback was part of the now-removed probe path).
    """

    def boom(defaults=None):
        raise RuntimeError("cuda exploded")

    monkeypatch.setattr(daemon.cuda_check, "resolve_device_and_models", boom)
    cfg = VoiceTypingConfig(
        feedback=FeedbackConfig(state_file=str(tmp_path / "state.json"))
    )
    cfg = hermetic_cfg(cfg)
    d = daemon.VoiceTypingDaemon(
        cfg,
        Feedback(cfg.feedback),
        recorder=_StubRecorder(),
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
    )
    s = d.status_snapshot()
    assert (
        s["device"] == "cuda"
    )  # configured value; cuda_check never called, so no 'unknown'
    assert s["compute_type"] == "float16"  # the shipped AsrConfig.compute_type default


def test_status_snapshot_does_not_import_cuda_stack(tmp_path, monkeypatch):
    """VT-008: the daemon process must NEVER import ctranslate2/torch (or otherwise touch the CUDA
    driver) on a status query — the recorder-host subprocess architecture's core invariant
    (recorder_host.py: "the daemon process NEVER imports RealtimeSTT/torch/ctranslate2").
    status_snapshot() on a never-armed daemon must not ADD either to sys.modules. This is the
    automated guard VT-001 added so the invariant cannot regress (a future status field /
    diagnostic / logging path that re-introduces a CUDA import would fail here).
    """
    import sys  # noqa: E402 (local; test lives above the mid-file `import sys` in the T3 section)

    # The daemon may legitimately resolve its device cache from the config, but it must NEVER go
    # through cuda_check (which imports ctranslate2 + calls get_cuda_device_count()).
    monkeypatch.setattr(
        daemon.cuda_check,
        "resolve_device_and_models",
        lambda defaults=None: (_ for _ in ()).throw(
            AssertionError(
                "status_snapshot must NOT call cuda_check.resolve_device_and_models (VT-001/VT-008)"
            )
        ),
    )
    before = {m for m in ("ctranslate2", "torch") if m in sys.modules}
    cfg = VoiceTypingConfig(
        feedback=FeedbackConfig(state_file=str(tmp_path / "state.json"))
    )
    cfg = hermetic_cfg(cfg)
    d = daemon.VoiceTypingDaemon(
        cfg,
        Feedback(cfg.feedback),
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
    )  # never-armed: recorder=None (lazy boot, the cold-cache path VT-001 reproduced)
    snap = d.status_snapshot()
    assert snap["device"] in (
        "cuda",
        "cpu",
    )  # a non-probing value (the configured device)
    added = {m for m in ("ctranslate2", "torch") if m in sys.modules} - before
    assert not added, (
        f"status_snapshot imported the CUDA stack into the daemon process: {added} "
        "(VT-001/VT-008: the daemon must stay CUDA-free)"
    )


# ===========================================================================
# P1.M4.T2.S2 — clean-shutdown wiring: VoiceTypingDaemon.shutdown() + SIGTERM/SIGINT handlers
# (ADDITIVE — everything above is S1/S2/S3/(S1-of-T2); do not change it.)
# ===========================================================================
# Reuses _make_daemon() / _StubRecorder / _wait_for from earlier in this file.
# `daemon` and `logging` are already imported at module top.
import signal as _signal  # noqa: E402 (mid-file: T2.S2 section import)


# --- Layer A: VoiceTypingDaemon.shutdown() ------------------------------------------------


def test_shutdown_calls_recorder_shutdown_once():
    d, fb, rec, be = _make_daemon()
    assert rec.shutdowns == 0
    d.shutdown()
    assert rec.shutdowns == 1


def test_shutdown_is_idempotent():
    d, fb, rec, be = _make_daemon()
    d.shutdown()
    d.shutdown()
    d.shutdown()
    # our _shutdown_done flag (RealtimeSTT's own guard is also idempotent) -> exactly one call
    assert rec.shutdowns == 1


class _RaisingRecorder(_StubRecorder):
    """shutdown() always raises — proves daemon.shutdown() is defensive (best-effort)."""

    def shutdown(self):
        self.shutdowns += 1
        raise RuntimeError("boom (test)")


def test_shutdown_swallows_recorder_failure(caplog):
    d, fb, rec, be = _make_daemon(recorder=_RaisingRecorder())
    with caplog.at_level(logging.ERROR, logger="voice_typing.daemon"):
        d.shutdown()  # must NOT raise
    assert rec.shutdowns == 1  # it was called once
    assert any("recorder.shutdown() failed" in r.getMessage() for r in caplog.records)


def test_stop_and_toggle_never_shutdown_but_request_shutdown_does():
    # Regression proof: shutdown() is a distinct path; stop/toggle keep NOT tearing down the
    # recorder (models stay resident for instant re-arm). request_shutdown() (BUG-1 fix) now DOES
    # tear down the child so a SIGTERM while listening unblocks the run loop — that is the fix,
    # not a regression.
    d, fb, rec, be = _make_daemon()
    d.start()
    d.stop()
    d.toggle()
    assert rec.shutdowns == 0  # stop/toggle NEVER tear down (models resident)
    d.request_shutdown()
    assert (
        rec.shutdowns >= 1
    )  # BUG-1: request_shutdown tears down (SIGTERM-path unblock)


# P1.M1.T1.S2 — bounded teardown: _bounded_shutdown force-cleans on timeout (ADDITIVE).
# Reuses _make_daemon / _StubRecorder / threading / time-as-_time from earlier in this file.


class _FakeProcess:
    """Stand-in for an mp.Process: .is_alive() True, .terminate() records the call."""

    def __init__(self) -> None:
        self.terminated = False

    def is_alive(self) -> bool:
        return True

    def terminate(self) -> None:
        self.terminated = True


class _FakeSlowRecorder(_StubRecorder):
    """shutdown() blocks forever — simulates the RealtimeSTT ~90s wedge.

    Adds the force-cleanup attrs the real recorder has (transcript_process, reader_process,
    is_shut_down, realtime_transcription_model) so the timeout branch can act on them.
    """

    def __init__(self) -> None:
        super().__init__()
        self.transcript_process = _FakeProcess()
        self.reader_process = _FakeProcess()
        self.is_shut_down = False
        self.realtime_transcription_model = object()  # non-None sentinel

    def shutdown(self):  # type: ignore[override]
        # Blocks forever; never returns, never increments .shutdowns. Runs in a daemon thread
        # inside _bounded_shutdown, so it dies with the test process (no hang).
        threading.Event().wait()


def test_bounded_shutdown_force_cleans_on_timeout():
    d, _fb, rec, _be = _make_daemon(recorder=_FakeSlowRecorder())
    start = _time.monotonic()
    d._bounded_shutdown(timeout=0.3)  # MUST return despite shutdown() blocking forever
    elapsed = _time.monotonic() - start
    assert elapsed < 2.0, (
        f"bounded teardown took {elapsed:.2f}s (expected < ~0.3s + slack)"
    )
    assert rec.transcript_process.terminated, (
        "transcript_process not force-terminated (VRAM leak)"
    )
    assert rec.reader_process.terminated, (
        "reader_process not force-terminated (VRAM leak)"
    )
    assert rec.is_shut_down is True, "is_shut_down not set (idempotency marker)"
    assert rec.realtime_transcription_model is None, "realtime model ref not released"


def test_shutdown_delegates_to_bounded_shutdown():
    # Proves shutdown() routes through _bounded_shutdown (not a leftover direct recorder.shutdown()).
    d, _fb, _rec, _be = _make_daemon()
    calls: list[float] = []
    d._bounded_shutdown = lambda timeout=5.0: calls.append(timeout)
    d.shutdown()
    assert calls == [5.0], (
        f"shutdown() did not delegate to _bounded_shutdown(): {calls}"
    )


def test_shutdown_is_noop_when_recorder_is_none():
    # M2 lazy-load prep: if the recorder was never built, shutdown() must not raise / not touch it.
    d, _fb, _rec, _be = _make_daemon()
    d._recorder = None
    d.shutdown()  # must NOT raise


# ===========================================================================
# P1.M1.T2.S1 — daemon-level single-flight shutdown coordination (bugfix Issue 1)
# (_shutdown_done claim + _teardown_done Event; request_shutdown + shutdown concurrency.)
# ===========================================================================


class _CountingHost:
    """Minimal host for shutdown-coordination tests: counts stop() calls. The daemon calls no
    other host method in the teardown path (only host.stop()), so this suffices."""

    def __init__(self) -> None:
        self.stop_calls = 0

    def stop(self, timeout: float | None = None) -> None:
        self.stop_calls += 1


class _GatedHost:
    """Host whose stop() BLOCKS until the test releases it — simulates an in-flight teardown so
    a concurrent shutdown() can be observed WAITING (not starting its own stop)."""

    def __init__(self) -> None:
        self.stop_calls = 0
        self.entered = threading.Event()
        self.release = threading.Event()

    def stop(self, timeout: float | None = None) -> None:
        self.stop_calls += 1
        self.entered.set()
        self.release.wait(
            timeout=5.0
        )  # block until the test releases (bounded — no hang)


def test_request_shutdown_claims_and_signals_teardown_done():
    """request_shutdown claims _shutdown_done + signals _teardown_done (the SIGTERM-path contract)."""
    host = _CountingHost()
    d, *_ = _make_daemon(recorder_host=host)
    assert not d._teardown_done.is_set()
    d.request_shutdown()
    assert d._shutdown_done is True
    assert d._teardown_done.is_set()  # finally fired
    assert host.stop_calls == 1  # exactly one teardown


def test_shutdown_does_own_teardown_when_called_first():
    """Normal/called-first path: shutdown() claims + does the teardown + signals _teardown_done."""
    host = _CountingHost()
    d, *_ = _make_daemon(recorder_host=host)
    assert not d._teardown_done.is_set()
    d.shutdown()
    assert d._shutdown_done is True
    assert d._teardown_done.is_set()
    assert host.stop_calls == 1


def test_shutdown_waits_for_inflight_teardown_no_second_stop():
    """SIGTERM path (core fix): while request_shutdown's teardown is in flight, a concurrent
    shutdown() WAITS on _teardown_done and does NOT start a second host.stop()."""
    host = _GatedHost()
    d, *_ = _make_daemon(recorder_host=host)
    # Thread A (signal thread): request_shutdown -> host.stop() blocks on `release`.
    ta = threading.Thread(target=d.request_shutdown, name="sig")
    ta.start()
    assert host.entered.wait(timeout=2.0), "request_shutdown did not reach host.stop()"
    # Claim is made; teardown in flight; _teardown_done NOT yet set.
    assert d._shutdown_done is True
    assert not d._teardown_done.is_set()
    # Thread B (main-thread finally analog): shutdown() must WAIT, not start a 2nd host.stop().
    main_done = threading.Event()

    def _main_shutdown():
        d.shutdown()
        main_done.set()

    tm = threading.Thread(target=_main_shutdown, name="main", daemon=True)
    tm.start()
    _time.sleep(0.2)  # let shutdown() reach _teardown_done.wait()
    assert host.stop_calls == 1, (
        "shutdown() started a 2nd host.stop() while it should WAIT"
    )
    assert not main_done.is_set(), (
        "shutdown() returned before the in-flight teardown finished"
    )
    # Release the in-flight teardown -> request_shutdown finishes -> _teardown_done set ->
    # shutdown()'s wait returns -> main_done set. Exactly ONE host.stop().
    host.release.set()
    ta.join(timeout=5.0)
    tm.join(timeout=5.0)
    assert main_done.is_set(), "shutdown() did not return after the teardown finished"
    assert host.stop_calls == 1, (
        "exactly ONE host.stop() — shutdown() waited, no double-teardown"
    )


def test_shutdown_returns_immediately_when_teardown_already_done():
    """Quit path (sequential): after request_shutdown finishes, shutdown() sees _teardown_done
    already set and returns immediately (no second host.stop())."""
    host = _CountingHost()
    d, *_ = _make_daemon(recorder_host=host)
    d.request_shutdown()  # teardown done + _teardown_done set
    assert host.stop_calls == 1
    d.shutdown()  # the on_quit call, strictly after
    assert host.stop_calls == 1, "shutdown() re-tore-down on the sequential quit path"


def test_request_shutdown_idempotent_vs_second_call():
    """A second request_shutdown (double signal / quit+signal overlap) returns without
    re-tearing-down (single-flight)."""
    host = _CountingHost()
    d, *_ = _make_daemon(recorder_host=host)
    d.request_shutdown()
    d.request_shutdown()  # second call — must no-op
    assert host.stop_calls == 1, "second request_shutdown re-tore-down"
    assert d._teardown_done.is_set()


def test_shutdown_falls_back_to_own_teardown_on_wait_timeout(monkeypatch):
    """If the in-flight teardown doesn't signal within the wait timeout (signal thread died),
    shutdown() logs a warning and falls back to its OWN _bounded_shutdown(). Safe via _stop_lock
    (P1.M1.T1.S1) on a real host; here we assert the fallback PATH fires (host.stop called twice:
    the in-flight one + the fallback one). The wait timeout is shrunk to keep the test fast."""
    monkeypatch.setattr(
        daemon, "_TEARDOWN_WAIT_TIMEOUT", 0.2
    )  # CRITICAL #4: fast fallback
    host = _GatedHost()
    d, *_ = _make_daemon(recorder_host=host)
    ta = threading.Thread(target=d.request_shutdown, name="sig", daemon=True)
    ta.start()
    assert host.entered.wait(
        timeout=2.0
    )  # request_shutdown's host.stop() in flight (blocked)
    main_done = threading.Event()

    def _main_shutdown():
        d.shutdown()
        main_done.set()

    tm = threading.Thread(target=_main_shutdown, name="main", daemon=True)
    tm.start()
    # shutdown() waits 0.2s, times out, logs, falls back to its OWN host.stop() (stop_calls=2).
    assert _wait_for(lambda: host.stop_calls >= 2, timeout=3.0), (
        f"fallback did not fire (stop_calls={host.stop_calls})"
    )
    # release both host.stop() calls (the in-flight + the fallback) so threads can finish
    host.release.set()
    ta.join(timeout=5.0)
    tm.join(timeout=5.0)
    assert main_done.is_set()
    assert host.stop_calls == 2, (
        "fallback must run its own host.stop() (the wait timed out)"
    )


# --- Layer B: install_shutdown_signal_handlers() -------------------------------------------


def test_install_registers_handler_for_sigterm_and_sigint():
    d, _, _, _ = _make_daemon()
    prev_term = _signal.getsignal(_signal.SIGTERM)
    prev_int = _signal.getsignal(_signal.SIGINT)
    try:
        restore = daemon.install_shutdown_signal_handlers(d)
        assert _signal.getsignal(_signal.SIGTERM) is not _signal.SIG_DFL
        assert _signal.getsignal(_signal.SIGINT) is not _signal.SIG_DFL
        restore()
        assert _signal.getsignal(_signal.SIGTERM) is prev_term
        assert _signal.getsignal(_signal.SIGINT) is prev_int
    finally:
        _signal.signal(_signal.SIGTERM, prev_term)
        _signal.signal(_signal.SIGINT, prev_int)


def test_handler_invocation_requests_shutdown_via_spawned_thread():
    d, _, rec, _ = _make_daemon()
    d._text_in_flight.set()  # simulate run() blocked in text() -> request_shutdown's abort() is valid
    prev = _signal.getsignal(_signal.SIGUSR1)
    try:
        daemon.install_shutdown_signal_handlers(d, signals=(_signal.SIGUSR1,))
        handler = _signal.getsignal(_signal.SIGUSR1)
        handler(
            _signal.SIGUSR1, None
        )  # invoke directly (no real signal) — spawns a thread
        assert _wait_for(
            lambda: d._shutdown.is_set() and rec.aborts >= 1, timeout=2.0
        ), (d._shutdown.is_set(), rec.aborts)
    finally:
        _signal.signal(_signal.SIGUSR1, prev)


def test_handler_is_idempotent_vs_reentry():
    d, _, rec, _ = _make_daemon()
    prev = _signal.getsignal(_signal.SIGUSR1)
    try:
        daemon.install_shutdown_signal_handlers(d, signals=(_signal.SIGUSR1,))
        handler = _signal.getsignal(_signal.SIGUSR1)
        handler(_signal.SIGUSR1, None)
        assert _wait_for(lambda: d._shutdown.is_set(), timeout=2.0)
        aborts_after_first = rec.aborts
        handler(_signal.SIGUSR1, None)  # _shutdown already set -> no new thread
        handler(_signal.SIGUSR1, None)
        _time.sleep(0.1)
        assert rec.aborts == aborts_after_first  # no further abort spawned
    finally:
        _signal.signal(_signal.SIGUSR1, prev)


def test_install_custom_signals_set_honored():
    d, _, _, _ = _make_daemon()
    prev_usr2 = _signal.getsignal(_signal.SIGUSR2)
    prev_term = _signal.getsignal(_signal.SIGTERM)
    try:
        restore = daemon.install_shutdown_signal_handlers(d, signals=(_signal.SIGUSR2,))
        assert _signal.getsignal(_signal.SIGUSR2) is not _signal.SIG_DFL
        # SIGTERM NOT touched (custom set honored)
        assert _signal.getsignal(_signal.SIGTERM) is prev_term
        restore()
        assert _signal.getsignal(_signal.SIGUSR2) is prev_usr2
    finally:
        _signal.signal(_signal.SIGUSR2, prev_usr2)
        _signal.signal(_signal.SIGTERM, prev_term)


# ===========================================================================
# P1.M4.T3.S1 — daemon main() entry point: _resolve_log_level / _setup_logging /
# main() lifecycle + the if __name__ == "__main__" guard.
# (ADDITIVE — everything above is S1/S2/S3/(S1-of-T2)/(T2.S2); do not change it.)
# ===========================================================================
import ast  # noqa: E402 (mid-file: T3 section imports)
import sys  # noqa: E402
from pathlib import Path  # noqa: E402


# --- Layer A: _resolve_log_level ---------------------------------------------------------


def test_resolve_log_level_valid_names():
    assert daemon._resolve_log_level("INFO") == logging.INFO
    assert daemon._resolve_log_level("DEBUG") == logging.DEBUG
    assert daemon._resolve_log_level("warning") == logging.WARNING  # case-insensitive
    assert daemon._resolve_log_level("  debug  ") == logging.DEBUG  # stripped


def test_resolve_log_level_invalid_falls_back_to_info():
    assert (
        daemon._resolve_log_level("VERBOSE") == logging.INFO
    )  # getLevelName -> "Level VERBOSE"
    assert daemon._resolve_log_level("") == logging.INFO
    assert daemon._resolve_log_level(None) == logging.INFO  # non-str
    assert daemon._resolve_log_level(20) == logging.INFO  # non-str


# --- Layer B: _setup_logging (monkeypatch basicConfig — hermetic) -------------------------


def test_setup_logging_configures_stderr_at_level(monkeypatch):
    captured = {}

    def _capture(**kw):
        captured.update(kw)

    monkeypatch.setattr(logging, "basicConfig", _capture)
    daemon._setup_logging("DEBUG")
    assert captured["stream"] is sys.stderr
    assert captured["level"] == logging.DEBUG
    assert "asctime" in captured["format"] and "message" in captured["format"]


def test_setup_logging_passes_resolved_level(monkeypatch):
    captured = {}

    def _capture(**kw):
        captured.update(kw)

    monkeypatch.setattr(logging, "basicConfig", _capture)
    daemon._setup_logging("not-a-level")  # invalid -> INFO
    assert captured["level"] == logging.INFO


# --- Layer C: main() lifecycle orchestration (all components monkeypatched) ----------------


class _MainFakeFeedback:
    def __init__(self, cfg):
        self.cfg = cfg


class _MainFakeDaemon:
    def __init__(self, cfg, fb, **kw):
        self.cfg, self.fb = cfg, fb
        self.run_called = False
        self.shutdown_calls = 0

    def run(self):  # return immediately (NO block, NO recorder)
        self.run_called = True

    def shutdown(self):
        self.shutdown_calls += 1

    # on_quit is wired to this bound method; ControlServer must receive it AS-IS


class _MainFakeServer:
    def __init__(self, d, *, on_quit=None, **kw):
        self.daemon = d
        self.on_quit = on_quit
        self.start_calls = 0
        self.stop_calls = 0

    def start(self):
        self.start_calls += 1

    def stop(self):
        self.stop_calls += 1


def _patch_main_lifecycle(
    monkeypatch,
    *,
    daemon_cls=_MainFakeDaemon,
    server_cls=_MainFakeServer,
    feedback_cls=_MainFakeFeedback,
):
    refs = {}
    monkeypatch.setattr(
        daemon,
        "VoiceTypingConfig",
        type("C", (), {"load": classmethod(lambda cls: VoiceTypingConfig())}),
    )
    monkeypatch.setattr(daemon, "VoiceTypingDaemon", daemon_cls)
    monkeypatch.setattr(daemon, "ControlServer", server_cls)
    monkeypatch.setattr("voice_typing.feedback.Feedback", feedback_cls)
    restored = {"called": False}

    def _install(d, *, signals=None):
        refs["install_arg"] = d

        def _restore():
            restored["called"] = True

        return _restore

    monkeypatch.setattr(daemon, "install_shutdown_signal_handlers", _install)
    monkeypatch.setattr(
        logging, "basicConfig", lambda **kw: None
    )  # don't touch real root
    return refs, restored


def test_main_runs_full_lifecycle_and_returns_zero(monkeypatch):
    refs, restored = _patch_main_lifecycle(monkeypatch)
    code = daemon.main()
    assert code == 0
    assert daemon.VoiceTypingDaemon is _MainFakeDaemon  # sanity: patch active
    assert (
        refs["install_arg"] is not None
    )  # install_shutdown_signal_handlers got a daemon


def test_main_calls_run_start_stop_and_restore(monkeypatch):
    bag = {}

    class D(_MainFakeDaemon):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            bag["d"] = self

    class S(_MainFakeServer):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            bag["s"] = self

    refs, restored = _patch_main_lifecycle(monkeypatch, daemon_cls=D, server_cls=S)
    assert daemon.main() == 0
    assert bag["d"].run_called is True
    assert bag["s"].start_calls == 1 and bag["s"].stop_calls == 1
    assert bag["d"].shutdown_calls == 1  # finally called shutdown() (no quit here)
    assert restored["called"] is True  # restore() ran in finally


def test_main_config_error_logs_one_line_no_traceback(monkeypatch, caplog):
    """BUG-005: a config ValueError/TypeError → ONE friendly line, no traceback in the journal."""
    def _boom(*a, **k):
        raise ValueError("[output] unknown key(s) graceful_stop (known: backend)")

    monkeypatch.setattr(daemon.VoiceTypingConfig, "load", _boom)
    caplog.set_level(logging.ERROR, logger="voice_typing")
    rc = daemon.main()
    assert rc == 1
    recs = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(recs) == 1
    assert recs[0].exc_info is None
    assert recs[0].getMessage() == (
        "failed to load config: [output] unknown key(s) graceful_stop (known: backend)"
    )


def test_main_unexpected_config_load_error_keeps_traceback(monkeypatch, caplog):
    """Negative control: any other exception keeps the traceback form (the split is enforced)."""
    def _boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(daemon.VoiceTypingConfig, "load", _boom)
    caplog.set_level(logging.ERROR, logger="voice_typing")
    rc = daemon.main()
    assert rc == 1
    recs = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(recs) == 1
    assert recs[0].exc_info is not None
    assert recs[0].getMessage() == "failed to load config; exiting"


def test_main_wires_on_quit_to_daemon_shutdown(monkeypatch):
    bag = {}

    class D(_MainFakeDaemon):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            bag["d"] = self

    class S(_MainFakeServer):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            bag["s"] = self

    _patch_main_lifecycle(monkeypatch, daemon_cls=D, server_cls=S)
    daemon.main()
    # ControlServer MUST have been built with on_quit == the daemon's shutdown bound method.
    assert bag["s"].on_quit == bag["d"].shutdown


def test_main_passes_config_feedback_to_daemon(monkeypatch):
    bag = {}

    class D(_MainFakeDaemon):
        def __init__(self, cfg, fb, **k):
            super().__init__(cfg, fb, **k)
            bag["cfg"], bag["fb"] = cfg, fb

    _patch_main_lifecycle(monkeypatch, daemon_cls=D)
    daemon.main()
    assert isinstance(bag["cfg"], VoiceTypingConfig)
    assert (
        isinstance(bag["fb"], _MainFakeFeedback)
        and bag["fb"].cfg is bag["cfg"].feedback
    )


# --- Layer E: fatal path -> return 1, no None-deref ---------------------------------------


def test_main_returns_one_on_daemon_construction_failure(monkeypatch):
    class BoomDaemon:
        def __init__(self, *a, **k):
            raise RuntimeError("recorder init failed")

        def run(self):
            pass

        def shutdown(self):
            pass

    # P1.M2.T1.S1: main() no longer retries construction (lazy load — the CPU fallback moved to _load_recorder).
    # BoomDaemon raises in __init__ -> main()'s outer except -> return 1. (No GPU/build_recorder hermeticity needed:
    # construction is model-free now.) The == 1 assertion is unchanged.
    _patch_main_lifecycle(monkeypatch, daemon_cls=BoomDaemon)
    assert daemon.main() == 1  # caught, logged, returns 1 (systemd Restart)


def test_main_returns_one_on_config_load_failure(monkeypatch):
    def _boom(cls):
        raise RuntimeError("bad toml")

    monkeypatch.setattr(
        daemon,
        "VoiceTypingConfig",
        type("C", (), {"load": classmethod(_boom)}),
    )
    monkeypatch.setattr(logging, "basicConfig", lambda **kw: None)
    assert daemon.main() == 1


# --- Layer F: the __main__ guard (AST — hermetic, no subprocess) --------------------------


def test_main_guard_present_and_calls_main():
    tree = ast.parse(Path("voice_typing/daemon.py").read_text())
    guard = None
    for node in tree.body:
        if isinstance(node, ast.If) and isinstance(node.test, ast.Compare):
            t = node.test
            if (
                isinstance(t.left, ast.Name)
                and t.left.id == "__name__"
                and any(isinstance(o, ast.Eq) for o in t.ops)
                and any(
                    isinstance(c, ast.Constant) and c.value == "__main__"
                    for c in t.comparators
                )
            ):
                guard = node
                break
    assert guard is not None, "no `if __name__ == '__main__':` guard at module level"
    # body references main (either `main()` or `sys.exit(main())`).
    names = set()
    for stmt in guard.body:
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            call = stmt.value
            if isinstance(call.func, ast.Name):  # main()
                names.add(call.func.id)
            elif isinstance(call.func, ast.Attribute):  # sys.exit(...)
                names.add(call.func.attr)
            for arg in call.args:
                if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name):
                    names.add(arg.func.id)  # exit(main())
    assert "main" in names, "guard body does not call main()"


def test_main_is_callable():
    assert callable(daemon.main)


# ===========================================================================
# bugfix P1.M1.T2.S1 — mic health probe: _probe_mic / _refresh_mic_status / __init__ / _arm
# (ADDITIVE — mocks pyaudio via sys.modules + injects probers; ZERO real PyAudio I/O.)
# ===========================================================================


def _install_fake_pyaudio(
    monkeypatch, *, device_input_channels, capture_fails=False, open_blocks_for=0.0
):
    """Install a fake 'pyaudio' module in sys.modules; _probe_mic's `import pyaudio` binds to it.

    device_input_channels: list of maxInputChannels per device index (the probe keeps those >0).
    capture_fails: open() of the default input raises, as PortAudio does when nothing will route.
    open_blocks_for: seconds open() sleeps first, to model a wedged audio stack.
    """

    class _Dev(dict):
        pass

    devices = [_Dev(maxInputChannels=ch, defaultSampleRate=48000) for ch in device_input_channels]

    class _Stream:
        def read(self, frames, exception_on_overflow=True):
            return b"\0\0" * frames

        def close(self):
            pass

    class _PA:
        def get_device_count(self):
            return len(devices)

        def get_device_info_by_index(self, i):
            return devices[i]

        def get_default_input_device_info(self):
            for i, dev in enumerate(devices):
                if dev["maxInputChannels"] > 0:
                    return _Dev(index=i, **dev)
            raise OSError("No default input device")

        def open(self, **kwargs):
            if open_blocks_for:
                _time.sleep(open_blocks_for)
            if capture_fails:
                raise OSError(-9999, "Unanticipated host error")
            return _Stream()

        def terminate(self):
            pass

    fake = type("M", (), {"PyAudio": _PA, "paInt16": 8})
    monkeypatch.setitem(sys.modules, "pyaudio", fake)
    return fake


def test_probe_mic_ok_when_input_device_present(tmp_path, monkeypatch):
    _install_fake_pyaudio(
        monkeypatch, device_input_channels=[0, 2, 0]
    )  # index 1 is an input
    d, *_ = (
        _make_daemon()
    )  # _ok_probe used at init (no real pyaudio); we call _probe_mic directly
    ok, err = d._probe_mic()
    assert ok is True and err is None


def test_probe_mic_fails_when_no_input_devices(tmp_path, monkeypatch):
    _install_fake_pyaudio(monkeypatch, device_input_channels=[0, 0])  # outputs only
    d, *_ = _make_daemon()
    ok, err = d._probe_mic()
    assert ok is False and isinstance(err, str) and err


def test_probe_mic_unavailable_when_default_input_will_not_capture(monkeypatch):
    # 2026-12-21: the default mic was unplugged. Every remaining source enumerated fine, but
    # WirePlumber routed nothing to it ('no target node available') and each open failed --
    # which used to be reported as 'mic: ok'.
    _install_fake_pyaudio(monkeypatch, device_input_channels=[0, 2, 0], capture_fails=True)
    d, *_ = _make_daemon()
    ok, err = d._probe_mic()
    assert ok is False and err == (
        "default input device 1 will not capture ([Errno -9999] Unanticipated host error)"
    )


def test_probe_mic_reports_a_wedged_capture_without_waiting(monkeypatch):
    # A blocked PortAudio open must not hold self._lock: bounded join, degraded, never raises.
    _install_fake_pyaudio(monkeypatch, device_input_channels=[2], open_blocks_for=0.5)
    monkeypatch.setattr(daemon, "_MIC_CAPTURE_PROBE_TIMEOUT_S", 0.05)
    d, *_ = _make_daemon()
    ok, err = d._probe_mic()
    assert ok is False and err == "default input device probe timed out after 0.05s"


def test_probe_mic_raises_when_pyaudio_unavailable(monkeypatch):
    # `import pyaudio` raises ImportError when sys.modules["pyaudio"] is None.
    monkeypatch.setitem(sys.modules, "pyaudio", None)
    d, *_ = _make_daemon()
    with pytest.raises(ImportError):
        d._probe_mic()  # _probe_mic itself raises; _refresh_mic_status is what catches it


def test_refresh_mic_status_catches_probe_exception():
    # An injected prober that raises -> _mic_ok=False, _mic_error=str(exc); never propagates.
    def boom():
        raise RuntimeError("portaudio exploded")

    d, *_ = _make_daemon()
    d._mic_prober = boom
    d._refresh_mic_status(
        force=True
    )  # force: bypass TTL cache so the swapped prober actually runs
    assert d._mic_ok is False and "portaudio exploded" in (d._mic_error or "")


def test_refresh_mic_status_stores_probe_result():
    d, *_ = _make_daemon()
    d._mic_prober = lambda: (False, "no devices")
    d._refresh_mic_status(
        force=True
    )  # force: bypass TTL cache so the swapped prober actually runs
    assert d._mic_ok is False and d._mic_error == "no devices"


def test_init_initializes_mic_status_and_calls_probe():
    calls = []
    cfg = hermetic_cfg(VoiceTypingConfig())
    d = daemon.VoiceTypingDaemon(
        cfg,
        _DaemonFakeFeedback(),
        recorder=_StubRecorder(),
        backend=_FakeBackend(),
        mic_prober=lambda: (calls.append(1), (True, None))[1],
    )
    assert d._mic_ok is True and d._mic_error is None
    assert len(calls) == 1  # __init__ probed exactly once


def test_arm_refreshes_mic_status():
    calls = []
    d = daemon.VoiceTypingDaemon(
        hermetic_cfg(VoiceTypingConfig()),
        _DaemonFakeFeedback(),
        recorder=_StubRecorder(),
        backend=_FakeBackend(),
        mic_prober=lambda: (calls.append(1), (True, None))[1],
    )
    assert len(calls) == 1  # init (force=True)
    d.start()  # -> _arm -> _refresh_mic_status (TTL-cached within 30s)
    assert (
        len(calls) == 1
    )  # arm within TTL -> probe CACHED, not re-run (bugfix Issue 3)


def test_mic_probe_cached_within_ttl(monkeypatch):
    """P1.M2.T2.S1 / bugfix Issue 3: _arm's mic probe is TTL-cached.

    _refresh_mic_status skips the probe within _MIC_PROBE_TTL_S and re-runs it after the window.
    Deterministic via _fixed_clock. NOTE: the base clock MUST be non-zero — _mic_probe_at uses 0.0
    as the 'never' sentinel, so freezing the clock to exactly 0.0 would stamp _mic_probe_at=0.0 and
    collide with the sentinel (the within-TTL cache would never hit). Use a clearly-non-zero base.
    """
    calls = []

    def counting_probe():
        calls.append(1)
        return (True, None)

    _fixed_clock(
        monkeypatch, 1000.0
    )  # non-zero base: avoid the 0.0 'never' sentinel collision
    d = daemon.VoiceTypingDaemon(
        hermetic_cfg(VoiceTypingConfig()),
        _DaemonFakeFeedback(),
        recorder=_StubRecorder(),
        backend=_FakeBackend(),
        mic_prober=counting_probe,
    )
    assert len(calls) == 1  # __init__ force-probed; _mic_probe_at == 1000.0

    _fixed_clock(monkeypatch, 1005.0)  # within TTL (5s < 30s)
    d.start()  # _arm -> _refresh_mic_status -> CACHED
    assert len(calls) == 1, "arm within TTL must NOT re-probe"

    _fixed_clock(monkeypatch, 1000.0 + daemon._MIC_PROBE_TTL_S + 5.0)  # past TTL (35s)
    d.start()  # _arm -> _refresh_mic_status -> re-probe
    assert len(calls) == 2, "arm past TTL MUST re-probe"


def test_make_daemon_injection_is_hermetic_no_real_pyaudio():
    # Guard against regression: the factory must inject _ok_probe (no real pyaudio in tests).
    d, *_ = _make_daemon()
    assert d._mic_prober is _ok_probe
    assert d._mic_ok is True  # the stub reported healthy
    assert (
        "pyaudio" not in sys.modules or True
    )  # (informational; other tests may have imported it)


# ===========================================================================
# bugfix P1.M1.T2.S3 — rate-limit RealtimeSTT mic-retry traceback spam
# (MicRetryRateLimitFilter + _install_mic_retry_rate_limiter + _setup_logging wiring.
#  ADDITIVE: pure filter-logic unit tests (deterministic daemon.time.monotonic) + an
#  idempotent-install integration test + a chokepoint test. ZERO real RealtimeSTT/mic/CUDA.)
# ===========================================================================


def _mic_retry_record(
    msg="Microphone connection failed: boom. Retrying...",
    level=logging.ERROR,
    exc_info=None,
):
    return logging.LogRecord(
        name="realtimestt",
        level=level,
        pathname=__file__,
        lineno=1,
        msg=msg,
        args=(),
        exc_info=exc_info,
    )


def _fixed_clock(monkeypatch, t):
    """Freeze daemon.time.monotonic at t (deterministic dedup-window tests)."""
    monkeypatch.setattr(daemon.time, "monotonic", lambda: t)


def test_mic_retry_filter_passes_unrelated_records_untouched():
    f = daemon.MicRetryRateLimitFilter()
    rec = _mic_retry_record(msg="Microphone connected and validated (device index: 2)")
    assert f.filter(rec) is True  # transparent
    assert f._count == 0  # unrelated records do NOT increment the counter
    assert rec.levelno == logging.ERROR  # record untouched


def test_mic_retry_filter_first_occurrence_passes_through_unchanged(monkeypatch):
    _fixed_clock(monkeypatch, 0.0)
    f = daemon.MicRetryRateLimitFilter()
    rec = _mic_retry_record()
    assert f.filter(rec) is True
    assert rec.levelno == logging.ERROR  # level preserved (full error once)
    assert "Microphone connection failed" in rec.getMessage()  # message preserved
    assert f._count == 1


def test_mic_retry_filter_first_occurrence_preserves_traceback(monkeypatch):
    _fixed_clock(monkeypatch, 0.0)
    f = daemon.MicRetryRateLimitFilter()
    try:
        raise RuntimeError("portaudio exploded")
    except RuntimeError:
        exc_info = sys.exc_info()
    rec = _mic_retry_record(
        msg="Microphone connection failed: portaudio exploded. Retrying...",
        exc_info=exc_info,
    )
    assert f.filter(rec) is True
    assert rec.exc_info is exc_info  # traceback preserved on the first pass
    assert rec.exc_text is None  # not yet formatted/cached
    assert rec.levelno == logging.ERROR


def test_mic_retry_filter_suppresses_repeats_within_window(monkeypatch):
    f = daemon.MicRetryRateLimitFilter(dedup_seconds=60, summary_every=20)
    _fixed_clock(monkeypatch, 0.0)
    assert f.filter(_mic_retry_record()) is True  # count=1: first (pass)
    for i in range(2, 20):  # every ~3s, well within the 60s window
        _fixed_clock(monkeypatch, (i - 1) * 3.0)
        assert f.filter(_mic_retry_record()) is False  # count=2..19: suppressed
    assert f._count == 19


def test_mic_retry_filter_summary_on_nth_occurrence(monkeypatch):
    f = daemon.MicRetryRateLimitFilter(dedup_seconds=60, summary_every=20)
    _fixed_clock(monkeypatch, 0.0)
    assert f.filter(_mic_retry_record()) is True  # count=1: first (full error)
    for i in range(2, 20):
        _fixed_clock(monkeypatch, (i - 1) * 3.0)
        assert f.filter(_mic_retry_record()) is False  # 2..19 suppressed
    _fixed_clock(monkeypatch, 19 * 3.0)  # 57s: within window, but count%20==0
    summary = _mic_retry_record()
    assert f.filter(summary) is True  # count=20: summary tick
    assert summary.levelno == logging.WARNING
    assert summary.levelname == "WARNING"
    assert summary.exc_info is None and summary.exc_text is None  # CRITICAL #2
    text = summary.getMessage()
    assert "Microphone still unavailable after 20 retry attempts" in text
    assert "last error: boom" in text
    assert f._count == 20


def test_mic_retry_filter_summary_after_dedup_window(monkeypatch):
    # summary_every huge so ONLY the elapsed-window triggers a summary
    f = daemon.MicRetryRateLimitFilter(dedup_seconds=60, summary_every=10_000)
    _fixed_clock(monkeypatch, 0.0)
    assert f.filter(_mic_retry_record()) is True  # count=1 @ t=0
    _fixed_clock(monkeypatch, 3.0)
    assert f.filter(_mic_retry_record()) is False  # count=2 suppressed
    _fixed_clock(monkeypatch, 70.0)  # > 60s since last emitted record
    summary = _mic_retry_record()
    assert f.filter(summary) is True  # window elapsed -> summary
    assert summary.levelno == logging.WARNING
    assert "after 3 retry attempts" in summary.getMessage()


def test_mic_retry_filter_count_is_cumulative(monkeypatch):
    # dedup_seconds=0 -> window always elapsed -> every attempt past the first is a summary
    f = daemon.MicRetryRateLimitFilter(dedup_seconds=0.0, summary_every=10_000)
    _fixed_clock(monkeypatch, 0.0)
    assert f.filter(_mic_retry_record()) is True  # 1: first
    _fixed_clock(monkeypatch, 1.0)
    s = _mic_retry_record()  # noqa: E702 (clock-set + record-build)
    assert f.filter(s) is True and "after 2 retry attempts" in s.getMessage()
    _fixed_clock(monkeypatch, 2.0)
    s = _mic_retry_record()  # noqa: E702
    assert f.filter(s) is True and "after 3 retry attempts" in s.getMessage()


def test_extract_mic_retry_error_parses_message():
    assert (
        daemon._extract_mic_retry_error(
            "Microphone connection failed: Selected device validation failed. Retrying..."
        )
        == "Selected device validation failed"
    )
    assert (
        daemon._extract_mic_retry_error(
            "Microphone connection failed: boom. Retrying..."
        )
        == "boom"
    )
    assert (
        daemon._extract_mic_retry_error("something else") == "something else"
    )  # fallback


def test_setup_logging_attaches_exactly_one_rate_limit_filter(monkeypatch):
    rt = logging.getLogger("realtimestt")
    saved = list(rt.filters)
    try:
        monkeypatch.setattr(
            logging, "basicConfig", lambda **kw: None
        )  # don't touch root
        rt.filters[:] = []  # start clean
        daemon._setup_logging("INFO")
        matches = [
            f for f in rt.filters if isinstance(f, daemon.MicRetryRateLimitFilter)
        ]
        assert len(matches) == 1
        # idempotent: a second call must NOT double-register (CRITICAL #4)
        daemon._setup_logging("DEBUG")
        matches = [
            f for f in rt.filters if isinstance(f, daemon.MicRetryRateLimitFilter)
        ]
        assert len(matches) == 1
    finally:
        rt.filters[:] = saved  # restore global state


def test_rate_limit_filter_is_logger_level_chokepoint():
    captured = []

    class _Cap(logging.Handler):
        def emit(self, record):
            captured.append(record)

    name = "voice_typing.test.micretry.chokepoint"
    log = logging.getLogger(name)
    log.handlers = [_Cap()]
    log.propagate = False
    log.setLevel(logging.DEBUG)
    log.addFilter(daemon.MicRetryRateLimitFilter(dedup_seconds=60, summary_every=20))
    for _ in range(25):
        log.error("Microphone connection failed: boom. Retrying...")
    # first occurrence (count=1) + summary at count=20 = exactly 2 records reach the handler
    assert len(captured) == 2
    assert captured[0].levelno == logging.ERROR  # the first (full)
    assert "Microphone connection failed" in captured[0].getMessage()
    assert captured[1].levelno == logging.WARNING  # the summary
    assert "after 20 retry attempts" in captured[1].getMessage()


# ===========================================================================
# bugfix P1.M1.T3.S1 — force_cpu capability on _construct / build_recorder / cfg_to_kwargs
# (ADDITIVE: the force_cpu path builds CPU kwargs WITHOUT calling _resolve_device_config/cuda_check.
#  Uses S1's _FakeRecorder (VAR_KEYWORD → captures kwargs) + _FakeFeedback + _cuda_resolve. ZERO
#  real CUDA/RealtimeSTT/model-load — force_cpu LOGIC is tested via the _construct seam.)
# ===========================================================================
import inspect  # noqa: E402 (kept local to this section to match the file's additive-section style)


def test_construct_force_cpu_uses_cpu_fallback(cfg):
    """force_cpu=True builds the exact PRD §4.4 CPU config regardless of cfg.asr.device."""
    # P1.M1.T2.S1 single-mode collapse: RED-TRANSIENT until P1.M1.T2.S2 rewires
    #  cfg_to_kwargs to map resolved['model'] to both model= and realtime_model_type=. Do NOT shim.
    rec = daemon._construct(cfg, _FakeFeedback(), _FakeRecorder, force_cpu=True)
    kw = rec.kwargs
    assert kw["device"] == "cpu"
    assert kw["compute_type"] == "int8"
    assert kw["model"] == "tiny.en"
    assert (
        kw["realtime_model_type"] == "tiny.en"
    )  # single model fills BOTH slots (P1.M1.T2.S2)


def test_construct_force_cpu_skips_resolve(cfg, monkeypatch):
    """force_cpu=True NEVER calls _resolve_device_config (the cuda_check probe is skipped)."""

    def _boom(_cfg=None):
        raise AssertionError(
            "_resolve_device_config must NOT be called when force_cpu=True"
        )

    monkeypatch.setattr(daemon, "_resolve_device_config", _boom)
    # force_cpu=True: no raise -> the skip works (cfg_to_kwargs used the injected resolved dict)
    rec = daemon._construct(cfg, _FakeFeedback(), _FakeRecorder, force_cpu=True)
    assert rec.kwargs["device"] == "cpu"
    # force_cpu=False (default): _resolve_device_config IS called -> the AssertionError fires
    with pytest.raises(AssertionError):
        daemon._construct(cfg, _FakeFeedback(), _FakeRecorder)


def test_construct_force_cpu_overrides_cuda_path(cfg, monkeypatch):
    """force_cpu wins even when cuda_check is monkeypatched to the CUDA path."""
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)  # force cuda
    rec = daemon._construct(cfg, _FakeFeedback(), _FakeRecorder, force_cpu=True)
    assert rec.kwargs["device"] == "cpu"  # force_cpu overrides the cuda verdict
    assert rec.kwargs["model"] == "tiny.en"
    assert (
        rec.kwargs["realtime_model_type"] == "tiny.en"
    )  # single model fills BOTH slots


def test_construct_force_cpu_keeps_non_device_kwargs(cfg):
    """force_cpu overrides ONLY device/models; language/timing/_FIXED_KWARGS still come from cfg."""
    rec = daemon._construct(cfg, _FakeFeedback(), _FakeRecorder, force_cpu=True)
    kw = rec.kwargs
    # non-device tunables from cfg (default cfg):
    assert kw["language"] == "en"
    assert kw["realtime_processing_pause"] == 0.15
    assert (
        kw["post_speech_silence_duration"] == 0.8
    )  # §4.2quater: lite_post is THE duration
    # _FIXED_KWARGS survive (P1.M1.T1.S1's no_log_file + the silero correction):
    assert kw["no_log_file"] is True
    assert kw["silero_backend"] == "auto"
    assert kw["use_microphone"] is True
    assert kw["enable_realtime_transcription"] is True
    # _construct ALSO wires the on_* callbacks (built-in behavior, unaffected by force_cpu):
    assert "on_realtime_transcription_stabilized" in kw
    assert "on_vad_detect_start" in kw and "on_vad_start" in kw and "on_vad_stop" in kw


def test_construct_force_cpu_false_is_default_behavior(cfg, monkeypatch):
    """force_cpu=False (explicit) and omitted behave exactly as the pre-change code (cuda path)."""
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    explicit = daemon._construct(cfg, _FakeFeedback(), _FakeRecorder, force_cpu=False)
    omitted = daemon._construct(cfg, _FakeFeedback(), _FakeRecorder)
    # callbacks are fresh closures each call (never equal by identity), so compare the NON-callback
    # kwargs that force_cpu controls — device/models/timing/_FIXED_KWARGS must be identical:
    _cb = {k for k in explicit.kwargs if k.startswith("on_")}
    assert {k for k in omitted.kwargs if k.startswith("on_")} == _cb
    non_cb_explicit = {
        k: v for k, v in explicit.kwargs.items() if not k.startswith("on_")
    }
    non_cb_omitted = {
        k: v for k, v in omitted.kwargs.items() if not k.startswith("on_")
    }
    assert non_cb_explicit == non_cb_omitted
    assert omitted.kwargs["device"] == "cuda"  # the normal cuda path, untouched
    assert omitted.kwargs["model"] == "small.en"


def test_cfg_to_kwargs_accepts_resolved_override(cfg, monkeypatch):
    """cfg_to_kwargs(resolved=...) uses the injected dict and skips _resolve_device_config."""

    def _boom(_cfg=None):
        raise AssertionError("must not resolve when resolved= is given")

    monkeypatch.setattr(daemon, "_resolve_device_config", _boom)
    # P1.M1.T2.S1 single-mode collapse: RED-TRANSIENT until P1.M1.T2.S2 rewires
    #  cfg_to_kwargs to map resolved['model'] to both model= and realtime_model_type=. Do NOT shim.
    kw = daemon.cfg_to_kwargs(
        cfg, resolved={"device": "cpu", "compute_type": "int8", "model": "tiny.en"}
    )
    assert kw["device"] == "cpu" and kw["model"] == "tiny.en"
    assert kw["realtime_model_type"] == "tiny.en" and kw["compute_type"] == "int8"


def test_build_recorder_and_construct_force_cpu_in_signature():
    """force_cpu (default False) + on_speech (default None) are on the public surface. (Smoke.)"""
    sb = inspect.signature(daemon.build_recorder).parameters
    assert "force_cpu" in sb and sb["force_cpu"].default is False
    assert "on_speech" in sb and sb["on_speech"].default is None
    # extra_kwargs (P1.M2.T5.S1): the CHILD-side injection point for the context-prompt
    # transcription executors — defaulted None so the daemon path is unchanged; cfg_to_kwargs
    # stays executor-free (asserted below).
    assert "extra_kwargs" in sb and sb["extra_kwargs"].default is None
    # partial_source (P1.M2.T1.S1 / R.8): the ONE upstream partial callback to register —
    # constructor DATA that rides the spawn args (spawn discards parent module state).
    assert "partial_source" in sb and sb["partial_source"].default == "stabilized"
    assert list(sb) == [
        "cfg",
        "feedback",
        "latency",
        "force_cpu",
        "on_speech",
        "extra_kwargs",
        "partial_source",
    ], list(sb)
    sc = inspect.signature(daemon._construct).parameters
    assert "force_cpu" in sc and sc["force_cpu"].default is False
    assert "on_speech" in sc and sc["on_speech"].default is None
    assert "extra_kwargs" in sc and sc["extra_kwargs"].default is None
    assert "partial_source" in sc and sc["partial_source"].default == "stabilized"
    assert list(sc) == [
        "cfg",
        "feedback",
        "recorder_cls",
        "latency",
        "force_cpu",
        "on_speech",
        "extra_kwargs",
        "partial_source",
    ], list(sc)
    # cfg_to_kwargs kept the keyword-only resolved injection point (default None); the single-path
    # collapse (P1.M1.T2.S2) removed the old two-mode flag:
    sk = inspect.signature(daemon.cfg_to_kwargs).parameters
    assert "resolved" in sk and sk["resolved"].default is None
    assert sk["resolved"].kind is inspect.Parameter.KEYWORD_ONLY
    assert list(sk) == ["cfg", "resolved"], list(sk)


def test_log_resolved_device_reads_cache_after_cpu_fallback(caplog):
    """_log_resolved_device reports the SEEDED cpu cache, not a fresh driver probe (CRITICAL #4)."""
    d, *_ = _make_daemon()  # _ok_probe; no cache set
    d._resolved_device_cache = dict(
        daemon.cuda_check.CPU_FALLBACK
    )  # simulate main()'s seed
    with caplog.at_level(logging.INFO, logger="voice_typing.daemon"):
        d._log_resolved_device()
    line = next(
        (m for m in (r.getMessage() for r in caplog.records) if "device resolved" in m),
        None,
    )
    assert line is not None, "no device-resolved line"
    # P1.M1.T2.S1 single-mode collapse: RED-TRANSIENT until P1.M1.T2.S2 rewires
    #  _log_resolved_device to print the 3-key resolved dict. Do NOT shim.
    assert "device=cpu" in line and "compute_type=int8" in line
    assert "model=tiny.en" in line


# ===========================================================================
# P1.M2.T1.S1 — lazy load: _load_recorder() single-flight + CPU-fallback migration
# (The CPU fallback MOVED here from main(); main() no longer retries on construction. These tests
#  build a recorder=None daemon + monkeypatch daemon.build_recorder — ZERO real CUDA/models.)
# ===========================================================================


def _make_lazy_daemon(cfg=None, host_factory=None):
    """A daemon with NO injected recorder: self._host is None, _models_loaded False (the lazy boot state).

    Mirrors production lazy boot. Tests that exercise _load_host inject a host_factory (so the spawn
    stays hermetic — no real child). P1.M3.T2.S2 re-plan: "loading" is now host.spawn()."""
    cfg = cfg or VoiceTypingConfig()
    cfg = hermetic_cfg(cfg)  # P1.M1.T1.S2
    fb = _DaemonFakeFeedback()
    return daemon.VoiceTypingDaemon(
        cfg,
        fb,
        recorder=None,
        host_factory=host_factory,
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
    ), fb


def test_lazy_daemon_boots_unloaded_with_no_recorder():
    """A recorder-less daemon boots lazy: _host None, _models_loaded False (§4.2bis)."""
    d, _fb = _make_lazy_daemon()
    assert d._host is None
    assert d._recorder is None  # back-compat property (None when no legacy adapter)
    assert d._models_loaded is False
    assert d._loading is False
    assert d._load_error is None


def test_load_host_success_loads_and_marks_loaded(monkeypatch):
    """_load_host() spawns via host_factory + flips _models_loaded; returns True."""
    factory = _fake_host_factory(spawn_result=True)
    d, fb = _make_lazy_daemon(host_factory=factory)
    assert d._load_host() is True
    assert d._host is not None and d._host.spawn_calls == 1
    assert d._models_loaded is True
    assert d._load_error is None
    assert fb.phases[-1] == "idle"  # phase driven to 'idle' on success


def test_load_host_is_noop_once_loaded(monkeypatch):
    """A second _load_host() after success does NOT spawn again (resident, single path)."""
    factory = _fake_host_factory(spawn_result=True)
    d, _fb = _make_lazy_daemon(host_factory=factory)
    assert d._load_host() is True
    assert d._load_host() is True  # resident -> no-op
    assert d._host.spawn_calls == 1  # spawn called exactly ONCE


def test_load_host_seeds_cache_from_child_device(monkeypatch, caplog):
    """The child owns the cuda_check resolution: a spawn that reports a CPU device (the child fell
    back) seeds _resolved_device_cache from the child's 3-key 'ready' device dict — so status
    reports device=cpu WITHOUT the daemon probing CUDA."""
    cpu_device = {"device": "cpu", "compute_type": "int8", "model": "tiny.en"}
    factory = _fake_host_factory(spawn_result=True, device=cpu_device)
    d, _fb = _make_lazy_daemon(host_factory=factory)
    assert d._load_host() is True
    assert d._host is not None and d._models_loaded is True
    assert (
        d._resolved_device()["device"] == "cpu"
    )  # cache seeded from the host's (child's) device


def test_load_host_total_failure_stays_unloaded(monkeypatch):
    """A spawn that returns False -> _load_host stays unloaded, NO half-built host, _load_error set (§4.2bis)."""
    factory = _fake_host_factory(spawn_result=False)
    d, _fb = _make_lazy_daemon(host_factory=factory)
    assert d._load_host() is False
    assert d._host is None  # NO half-built host
    assert d._models_loaded is False
    assert d._load_error is not None


def test_load_host_feedback_failure_clears_loading_and_does_not_wedge(monkeypatch):
    """Validation 2026-12-16 Issue 1 (MAJOR): a feedback raise while MARKING the load must
    clear _loading (a stuck flag made every later arm wait on _load_cond forever — the
    first-arm wedge: rc=124 on every subsequent toggle, zero tracebacks) and return False
    honestly; a second attempt with a working feedback must NOT hang."""
    factory = _fake_host_factory(spawn_result=True)
    d, fb = _make_lazy_daemon(host_factory=factory)

    class _BadFeedback:
        def __getattr__(self, _name):
            def _raise(*_a, **_k):
                raise RuntimeError("state write exploded")
            return _raise

    d._feedback = _BadFeedback()
    assert d._load_host() is False
    assert d._loading is False               # NOT stuck -> no wedge
    assert d._load_error is not None
    assert d._host is None                   # the load aborted before any spawn
    d._feedback = fb                         # recover
    assert d._load_host() is True            # does NOT hang on _load_cond
    assert d._models_loaded is True


def test_start_on_lazy_daemon_triggers_load_then_arms(monkeypatch):
    """start() on an unloaded daemon spawns the host, then arms (set_microphone True)."""
    factory = _fake_host_factory(spawn_result=True)
    d, _fb = _make_lazy_daemon(host_factory=factory)
    d.start()
    assert d._models_loaded is True
    assert d.is_listening() is True
    assert d._host.recorder.mic == [True]  # armed (proxied to the fake host's stub)


def test_cold_first_arm_fires_loading_toast(monkeypatch):
    """A COLD first arm (models not loaded) shows a 'Loading…' toast before the model load.

    The lazy model load blocks ~1–3 s; to make the hotkey's effect visible the daemon fires a
    'Loading…' hyprctl toast (_load_host -> Feedback.notify) BEFORE spawning the host. The arm
    then fires the normal 'Recording' start toast (set_listening). This pins that 'Loading…' fires
    exactly once on a cold arm (the start toast's wording is pinned in test_feedback.py).
    """
    factory = _fake_host_factory(spawn_result=True)
    d, fb = _make_lazy_daemon(host_factory=factory)
    d.start()
    assert d.is_listening() is True
    assert fb.notifies == ["Loading…"]  # fired once, before the spawn


def test_warm_arm_fires_no_loading_toast(monkeypatch):
    """A WARM arm (models already resident) fires NO 'Loading…' toast.

    Resident arms reply in ms — there is no model load to announce, so 'Loading…' never fires; only
    the 'Recording' start toast (set_listening) does. This is the every-arm-after-the-first case.
    """
    d, fb, _rec, _be = (
        _make_daemon()
    )  # injected recorder -> _models_loaded True at boot
    d.start()
    assert d.is_listening() is True
    assert fb.notifies == []  # no cold load -> no 'Loading…' toast


# --- Rev 2 single path (P1.M1.T2.S2): ONE recorder; start/toggle arm it, stop disarms ---


def test_start_arms_single_construction_and_sets_lite_mode():
    """start() arms the ONE single-model recorder exactly once + publishes the constant mode.

    Rev 2 (PRD §4.2quater): a single construction path — one spawn, no reload machinery — and the
    armed mode published to state.json is the CONSTANT "lite" (§4.6 schema stability; ctl.py
    renders it untouched). The daemon carries no _mode attribute at all.
    """
    spawns: list = []
    d, fb = _make_lazy_daemon(host_factory=_spawning_factory(spawns))
    d.start()
    assert d.is_listening() and len(spawns) == 1  # ONE construction
    assert not hasattr(d, "_mode")  # the two-mode daemon attr is gone
    assert d.status_snapshot()["mode"] == "lite"  # constant on the status surface
    assert fb.modes == ["lite"]  # published to state.json via set_mode


def test_toggle_is_involution_single_mode():
    """toggle() is a pure on/off involution: idle→arm, armed→disarm, disarmed→arm — ONE spawn.

    Re-arms while resident never reload (the resident+alive host short-circuits _load_host), and
    there is no cross-mode switching to reload into.
    """
    spawns: list = []
    d, _fb = _make_lazy_daemon(host_factory=_spawning_factory(spawns))
    d.toggle()  # idle → arm
    assert d.is_listening() is True
    d.toggle()  # armed → disarm (bare-listening condition)
    assert d.is_listening() is False
    host1 = d._host
    d.toggle()  # disarmed → arm (resident → instant, no reload)
    assert d.is_listening() is True
    assert d._host is host1  # SAME host object (no teardown/respawn)
    assert len(spawns) == 1


def test_status_snapshot_has_single_model_key():
    """status_snapshot: the CONSTANT mode 'lite' + ONE 'model' key (no two-model pair).

    18 keys since P1.M2.T5.S2 added the additive 'context_prompt' state label and
    P1.M3.T3.S2 added the 4 bulk-delivery surface keys (PRD §4.2sexies R.5).
    """
    factory = _fake_host_factory(spawn_result=True)
    d, _fb = _make_lazy_daemon(host_factory=factory)
    snap = d.status_snapshot()
    assert snap["mode"] == "lite"  # constant before AND after arming
    assert "model" in snap
    assert "final_model" not in snap and "realtime_model" not in snap
    assert len(snap) == 22  # + 'output_mode' (2026-11-27: per-session block/stream);
    # + 'native' (P1.M1.T4.S6: the native editor session block, additive + always present);
    # + 'vocabulary_profile'/'vocabulary_hints' (P1.M4.T3.S2: PRD §4.11 vocabulary status,
    # additive — counts/codes only, never entries)
    d.start()
    assert d.status_snapshot()["mode"] == "lite"


def test_start_after_idle_unload_reloads():
    """P1.M1.T2.S2 (single-path rename): after idle-unload (no resident), start() reloads.

    Mirrors test_cold_arm_after_idle_unload_refires_loading_toast's idle-unload trigger verbatim
    (the _idle_unload_watchdog only starts in run(), which the fast suite never calls; the tests
    force the condition via the -9999.0 _disarmed_monotonic trick + _maybe_idle_unload()).
    """
    spawns: list = []
    d, _fb = _make_lazy_daemon(host_factory=_spawning_factory(spawns))
    d.start()  # load + arm
    assert len(spawns) == 1
    d.stop()  # disarm -> _disarmed_monotonic stamped
    # Force the idle-UNLOAD condition (the _idle_unload_watchdog thread only starts in run(),
    # which these unit tests never call); mirror test_cold_arm_after_idle_unload's -9999.0 trick.
    d._disarmed_monotonic = _time.monotonic() - 9999.0
    d._maybe_idle_unload()
    assert (
        d._models_loaded is False and d._host is None
    )  # host torn down -> next arm is cold again
    d.start()  # reload after idle-unload
    assert len(spawns) == 2 and d._host is spawns[1] and d.is_listening()


def test_cold_arm_after_idle_unload_refires_loading_toast(monkeypatch):
    """After an idle-unload tears the host down, the next arm is cold AGAIN -> 'Loading…' refires.

    A session that idle-unloads (PRD §4.2bis) returns to _models_loaded=False, so the subsequent arm
    pays the load again and must re-announce it (the user should not see a silent gap on re-arm).
    """
    factory = _fake_host_factory(spawn_result=True)
    d, fb = _make_lazy_daemon(host_factory=factory)
    d.start()  # cold arm #1: 'Loading…'
    assert fb.notifies == ["Loading…"]
    d.stop()  # disarm -> _disarmed_monotonic stamped
    # Force the idle-UNLOAD condition (the _idle_unload_watchdog thread only starts in run(),
    # which these unit tests never call); mirror test_arm_resets_idle_unload_clock's -9999.0 trick.
    d._disarmed_monotonic = _time.monotonic() - 9999.0
    d._maybe_idle_unload()
    assert d._models_loaded is False  # host torn down -> next arm is cold again
    d.start()  # cold arm #2 (reloaded): refires 'Loading…'
    assert fb.notifies == ["Loading…", "Loading…"]


def test_start_suppressed_when_load_fails(monkeypatch):
    """A failed spawn -> start() returns without arming (stays not-listening, §4.2bis)."""
    factory = _fake_host_factory(spawn_result=False)
    d, _fb = _make_lazy_daemon(host_factory=factory)
    d.start()
    assert d._models_loaded is False
    assert d.is_listening() is False  # stayed unarmed


def test_injected_recorder_is_loaded_at_construction():
    """A pre-injected recorder (the _make_daemon pattern) -> _models_loaded True at boot (no lazy)."""
    d, _fb, _rec, _be = _make_daemon()
    assert d._recorder is not None
    assert d._models_loaded is True  # tests that inject get a loaded daemon immediately


def test_load_host_single_flight_one_build_under_concurrency(monkeypatch):
    """Two concurrent _load_host() calls -> exactly ONE host spawn (the 2nd waits, §4.2bis)."""
    import threading as _t

    started = _t.Event()
    release = _t.Event()
    spawn_count = {"n": 0}

    class _SlowFakeHost(_FakeHost):
        def spawn(self, timeout=180.0):
            spawn_count["n"] += 1
            started.set()
            release.wait(
                2.0
            )  # make the spawn slow so the 2nd caller arrives while _loading
            return super().spawn(timeout)

    def factory(cfg, feedback, latency, on_final, on_partial, on_speech, **kw):
        return _SlowFakeHost(
            cfg, feedback, latency, on_final, on_partial, on_speech, **kw
        )

    d, _fb = _make_lazy_daemon(host_factory=factory)
    results = []

    def caller():
        results.append(d._load_host())

    t1 = _t.Thread(target=caller)
    t2 = _t.Thread(target=caller)
    t1.start()
    assert started.wait(2.0)  # ensure the loader is mid-spawn before the 2nd starts
    t2.start()
    release.set()  # let the spawn finish
    t1.join(2.0)
    t2.join(2.0)
    assert spawn_count["n"] == 1  # exactly ONE spawn (single-flight)
    assert results == [True, True]  # both callers see success (2nd waited for the 1st)


# P1.M3.T1.S2 — teardown-vs-load race safety (PRD §4.2bis). Unit tests using fakes; NO CUDA.
#
# Verifies: an arm (start) racing an in-flight idle-unload teardown BLOCKS on the SAME single-flight
# self._lock the teardown holds, waits, then loads a FRESH recorder (it can never see a half-torn-down
# recorder); the wait is bounded (the teardown routes through _bounded_shutdown). Reuses _StubRecorder
# / _make_daemon / _wait_for / module-level threading + _time defined earlier in this file.


class _ControllableShutdownRecorder(_StubRecorder):
    """shutdown() blocks until `release` is set, signalling `started` on entry.

    Lets a test hold _unload_recorder() inside the REAL _bounded_shutdown() (and thus holding
    self._lock) for a controlled window, then release it. release.wait(5.0) is a belt-and-suspenders
    safety so a test bug never hangs the suite (the real _bounded_shutdown also caps at 10s and its
    worker thread is daemon=True -> dies with the process).
    """

    def __init__(self, started, release):
        super().__init__()
        self._started = started
        self._release = release

    def shutdown(self):  # type: ignore[override]
        self._started.set()  # signal: _bounded_shutdown is now running under _lock
        self._release.wait(
            5.0
        )  # bounded: never hang the suite on a forgotten release.set()
        self.shutdowns += 1


def _idle_unloaded_loaded_daemon(*, recorder=None, threshold=0.001, host_factory=None):
    """A LOADED daemon, DISARMED, with _disarmed_monotonic far in the past + a tiny threshold.

    So _unload_recorder()'s re-check passes when called DIRECTLY (the idle-unload fire condition,
    PRD §4.2bis) WITHOUT sleeping: time.monotonic() - 0.0 is huge vs any tiny positive threshold.
    threshold must be > 0 (0 disables idle-unload -> _unload_recorder aborts). host_factory= lets
    the race tests inject a fake for the post-unload reload (P1.M3.T2.S2 re-plan).
    """
    cfg = VoiceTypingConfig()
    cfg.asr.auto_unload_idle_seconds = threshold
    d, _fb, _rec, _be = _make_daemon(
        recorder=recorder, host_factory=host_factory, cfg=cfg
    )
    with d._lock:
        d._disarm()  # clears _listening; stamps _disarmed_monotonic (P1.M3.T1.S1)
        d._disarmed_monotonic = (
            0.0  # push the stamp far into the past -> time re-check passes NOW
        )
    assert d._models_loaded is True
    assert d.is_listening() is False
    return d


def test_arm_racing_unload_waits_then_loads_fresh(monkeypatch):
    """Clause (a)+(b): an arm (start) racing an in-flight idle-unload teardown BLOCKS on self._lock
    until _unload_host releases it, then _load_host() spawns a FRESH host and arms. PRD §4.2bis."""
    started = threading.Event()
    release = threading.Event()
    original = _ControllableShutdownRecorder(started, release)
    # The post-unload reload uses a fake host factory (the unload tears down the legacy adapter).
    d = _idle_unloaded_loaded_daemon(
        recorder=original, host_factory=_fake_host_factory()
    )
    assert d._recorder is original

    # U: the idle-unload teardown. Acquires _lock, runs the REAL _bounded_shutdown (whose adapter
    # stop() blocks because recorder.shutdown() blocks on `release`) -> HOLDS _lock.
    def unload():
        d._unload_recorder()

    t_u = threading.Thread(target=unload, name="test-unload", daemon=True)
    t_u.start()
    assert started.wait(2.0), (
        "unload never entered _bounded_shutdown (lock not held yet)"
    )

    # S: a racing arm. start() -> _load_host() -> `with self._lock:` BLOCKS (U holds it).
    armed = threading.Event()

    def arm():
        d.start()
        armed.set()

    t_s = threading.Thread(target=arm, name="test-arm", daemon=True)
    t_s.start()
    _time.sleep(0.15)  # clear window: an unblocked arm would have armed by now
    assert not armed.is_set(), (
        "arm proceeded while teardown still held the lock (race not serialized)"
    )
    assert t_s.is_alive(), (
        "arm thread should still be blocked on the single-flight lock"
    )
    assert d._lock.locked(), "the single-flight lock must be held by the teardown"

    # Release the teardown -> U nulls the host + frees the lock -> S spawns a FRESH host + arms.
    release.set()
    assert armed.wait(3.0), "arm did not complete after teardown released the lock"
    t_u.join(2.0)
    t_s.join(2.0)
    assert not t_u.is_alive() and not t_s.is_alive(), "threads did not finish"

    # Clause (b): a FRESH host is resident (the fake factory's _FakeHost), models loaded, listening on.
    assert d._host is not None
    assert d._host is not original, "the torn-down legacy adapter must NOT be resident"
    assert d._models_loaded is True
    assert d.is_listening() is True


def test_recorder_never_half_torn_down_during_race(monkeypatch):
    """Clause (c): throughout the unload->reload race, self._host is ALWAYS either None or a
    fully-built host — never a partial/garbage value. CPython attribute reads are atomic; only
    None + complete host-factory results are ever assigned."""
    started = threading.Event()
    release = threading.Event()

    # A SLOW fake host factory: spawn() sleeps briefly to WIDEN the None window (between U's
    # _host=None and the fresh host assignment) so the 1ms sampler reliably observes it.
    class _SlowFakeHost(_FakeHost):
        def spawn(self, timeout=180.0):
            _time.sleep(0.05)
            return super().spawn(timeout)

    def slow_factory(cfg, feedback, latency, on_final, on_partial, on_speech, **kw):
        return _SlowFakeHost(
            cfg, feedback, latency, on_final, on_partial, on_speech, **kw
        )

    d = _idle_unloaded_loaded_daemon(
        recorder=_ControllableShutdownRecorder(started, release),
        host_factory=slow_factory,
    )

    samples = []
    stop = threading.Event()

    def sampler():
        while not stop.is_set():
            samples.append(d._host)  # atomic attribute read
            _time.sleep(0.001)

    t_poll = threading.Thread(target=sampler, name="test-sampler", daemon=True)
    t_poll.start()

    def unload():
        d._unload_recorder()

    t_u = threading.Thread(target=unload, name="test-unload2", daemon=True)
    t_u.start()
    assert started.wait(2.0)
    release.set()  # let the blocking shutdown() return so the unload completes quickly
    d.start()  # racing arm (spawns fresh after the unload)
    assert _wait_for(lambda: any(h is None for h in samples), timeout=3.0), (
        "sampler never observed the torn-down None state"
    )
    _time.sleep(
        0.1
    )  # let the reload land + the sampler observe the fresh resident host
    stop.set()
    t_poll.join(1.0)

    assert samples, "sampler never observed the host"
    for host in samples:
        assert host is None or (
            callable(getattr(host, "set_microphone", None))
            and callable(getattr(host, "abort", None))
            and callable(getattr(host, "text", None))
            and callable(getattr(host, "stop", None))
        ), f"observed a non-None, non-complete host: {host!r}"
    assert any(h is None for h in samples), "never saw the torn-down None state"
    assert any(h is not None for h in samples), "never saw a resident host"


def test_load_and_unload_serialize_on_the_same_single_flight_lock():
    """Clause (a) mechanism: _load_host()'s FIRST action is `with self._lock:` — the SAME lock
    _unload_recorder() holds during teardown. So while the lock is held, a load physically CANNOT
    proceed. Proven directly, without timing."""
    d, _fb, _rec, _be = _make_daemon()  # loaded, not listening (injected _StubRecorder)
    assert d._models_loaded is True

    # Hold the single-flight lock from the test (simulating an in-flight teardown holding it).
    assert d._lock.acquire(blocking=False) is True

    proceeded = threading.Event()

    def load():
        d._load_host()  # first line is `with self._lock:` -> blocks here
        proceeded.set()

    t = threading.Thread(target=load, name="test-load-blocked", daemon=True)
    t.start()
    _time.sleep(0.15)
    assert not proceeded.is_set(), "_load_host proceeded without the single-flight lock"
    assert t.is_alive(), "load must be blocked on the lock the teardown holds"

    d._lock.release()  # teardown releases -> load proceeds (resident -> immediate True)
    assert proceeded.wait(2.0), "load did not proceed after the lock was released"
    t.join(2.0)
    assert d._models_loaded is True  # resident -> load is a no-op True


def test_unload_routes_through_bounded_shutdown_so_arm_wait_is_bounded(monkeypatch):
    """Clause (d): _unload_host() tears down via _bounded_shutdown() (bounded <=5s; the host's stop()
    joins the child for ~5s then SIGKILLs the group). So a racing arm's wait is bounded by THAT
    teardown, never the legacy ~90s recorder.shutdown() wedge (PRD §8). Asserts routing + a bounded
    completion window."""
    d = _idle_unloaded_loaded_daemon()
    real = d._bounded_shutdown
    calls = []

    def recording_bounded(timeout=10.0):
        calls.append(timeout)
        return real(
            timeout
        )  # delegate so the host is actually torn down (stays hermetic)

    monkeypatch.setattr(d, "_bounded_shutdown", recording_bounded)

    start = _time.monotonic()
    d._unload_recorder()
    elapsed = _time.monotonic() - start

    assert calls == [5.0], (
        f"_unload_host did not route through _bounded_shutdown(5.0): {calls}"
    )
    assert elapsed < 2.0, (
        f"unload took {elapsed:.2f}s (a racing arm would wait this long)"
    )
    assert d._models_loaded is False and d._host is None, "unload did not complete"


def test_armed_state_aborts_unload_via_listening_recheck():
    """Reverse race (PRD §4.2bis + S1 Critical #2): if an arm wins the race to the lock, _unload_recorder's
    `_listening.is_set()` re-check (under the lock) ABORTS the unload — the armed state wins and the
    recorder stays resident. The other half of 'an arm can never see a half-torn-down recorder'."""
    d = _idle_unloaded_loaded_daemon()
    # An arm wins the race JUST BEFORE the unload acquires the lock -> listening is now ON.
    with d._lock:
        d._arm()
    assert d.is_listening() is True

    d._unload_recorder()  # re-check sees _listening.is_set() -> abort

    assert d._models_loaded is True, (
        "unload must abort when an arm raced in (listening is on)"
    )
    assert d._host is not None, "the host must stay resident (unload aborted)"


# ===========================================================================
# P1.M3.T2.S1 — idle-unload lifecycle + start-level single-flight (PRD §4.2bis)
# Unit tests using the existing _StubRecorder fake — NO CUDA, NO RealtimeSTT.
#
# Pins _maybe_idle_unload()'s fire/disable/reset behavior (P1.M3.T1.S1):
#   (e) FIRES after auto_unload_idle_seconds DISARMED -> recorder torn down, phase 'unloaded';
#   (f) threshold<=0 DISABLES (no-op even when absurdly past);
#   (g) any _arm() RESETS the idle-unload clock (_disarmed_monotonic -> None).
# Plus two lifecycle gap-fills the P1.M2.T1.S1 section left:
#   (a) lazy boot drives phase='unloaded' (existing boot test checks attrs, not phase);
#   (c) two concurrent start() calls build the recorder exactly ONCE (existing is _load_host-level).
# Mirrors the auto-stop section (~480-560): inline setup, direct _maybe_idle_unload() call, pushed
# _disarmed_monotonic timestamp. Asserts via fb.phases[-1] / d._recorder / d._models_loaded /
# rec.shutdowns (the fakes have NO snapshot() — do NOT call d.status_snapshot() here).
# ===========================================================================


def test_lazy_boot_records_unloaded_phase():
    """Clause (a) gap: a lazy boot (recorder=None) drives the lifecycle phase to 'unloaded'.
    The existing test_lazy_daemon_boots_unloaded_with_no_recorder checks _recorder/_models_loaded/
    _loading/_load_error but NOT the phase — this pins it (the §4.2bis boot state)."""
    d, fb = _make_lazy_daemon()
    assert d._recorder is None
    assert d._models_loaded is False
    assert (
        fb.phases[-1] == "unloaded"
    )  # __init__ -> feedback.set_phase("unloaded") for a lazy boot


def test_concurrent_start_calls_build_recorder_once(monkeypatch):
    """Clause (c) gap: two concurrent start() calls spawn the host EXACTLY ONCE (single-flight
    through the start() entry point). The existing test_load_recorder_single_flight_one_build_under_
    concurrency proves it at the _load_host level; this proves start()'s load-then-arm does not
    undermine it (and both calls arm)."""
    started = threading.Event()
    release = threading.Event()
    spawn_count = {"n": 0}

    class _SlowFakeHost(_FakeHost):
        def spawn(self, timeout=180.0):
            spawn_count["n"] += 1
            started.set()
            release.wait(
                2.0
            )  # slow the spawn so the 2nd start() arrives while _loading
            return super().spawn(timeout)

    def factory(cfg, feedback, latency, on_final, on_partial, on_speech, **kw):
        return _SlowFakeHost(
            cfg, feedback, latency, on_final, on_partial, on_speech, **kw
        )

    d, _fb = _make_lazy_daemon(host_factory=factory)
    errors = []

    def starter():
        try:
            d.start()
        except Exception as exc:  # never swallow silently — surface to the test
            errors.append(exc)

    t1 = threading.Thread(target=starter, name="test-start-a", daemon=True)
    t2 = threading.Thread(target=starter, name="test-start-b", daemon=True)
    t1.start()
    assert started.wait(2.0), "first start() never spawned the host"
    t2.start()
    release.set()  # let the in-flight spawn finish
    t1.join(2.0)
    t2.join(2.0)
    assert not errors, errors
    assert spawn_count["n"] == 1, (
        f"single-flight violated: {spawn_count['n']} spawns under two concurrent start()s"
    )
    assert d._models_loaded is True
    assert d.is_listening() is True  # armed (both starts armed; the load is shared)


# --- idle-unload lifecycle: _maybe_idle_unload() fire / disable / reset (PRD §4.2bis) ---
# Mirrors the auto-stop section: inline _make_daemon() -> start() -> stop() -> push
# _disarmed_monotonic into the past -> _maybe_idle_unload(). Default auto_unload_idle_seconds=1800.0.


def test_idle_unload_fires_when_disarmed_beyond_threshold():
    """Clause (e): after auto_unload_idle_seconds (default 1800) DISARMED, _maybe_idle_unload() tears
    the recorder down -> _recorder None, _models_loaded False, phase 'unloaded' (PRD §4.2bis)."""
    d, fb, rec, _be = _make_daemon()  # injected _StubRecorder -> loaded
    d.start()  # arm  -> _disarmed_monotonic = None
    d.stop()  # disarm -> _disarmed_monotonic = now
    d._disarmed_monotonic = (
        _time.monotonic() - 1801.0
    )  # past the 1800s default threshold
    d._maybe_idle_unload()
    assert d._recorder is None  # torn down
    assert d._models_loaded is False
    assert fb.phases[-1] == "unloaded"  # _unload_recorder drove phase to 'unloaded'
    assert rec.shutdowns == 1  # the recorder was shut down via _bounded_shutdown


def test_idle_unload_keeps_resident_within_threshold():
    """Clause (e) negative: well WITHIN the threshold -> _maybe_idle_unload() is a no-op (resident)."""
    d, _fb, rec, _be = _make_daemon()
    d.start()
    d.stop()
    d._disarmed_monotonic = _time.monotonic() - 100.0  # 100s << 1800s default
    d._maybe_idle_unload()
    assert d._recorder is rec
    assert d._models_loaded is True
    assert rec.shutdowns == 0


def test_idle_unload_disabled_when_threshold_zero():
    """Clause (f): auto_unload_idle_seconds=0 DISABLES idle-unload -> no-op even when absurdly past
    (PRD §4.2bis '0 disables'). The recorder MUST stay resident."""
    cfg = VoiceTypingConfig()
    cfg.asr.auto_unload_idle_seconds = 0.0
    d, _fb, rec, _be = _make_daemon(cfg=cfg)
    d.start()
    d.stop()
    d._disarmed_monotonic = _time.monotonic() - 9999.0  # would fire, but 0 disables
    d._maybe_idle_unload()
    assert d._recorder is rec  # stayed resident
    assert d._models_loaded is True
    assert rec.shutdowns == 0


def test_idle_unload_noop_when_listening():
    """Guard: _maybe_idle_unload() MUST NOT fire while LISTENING (armed) — firing then would tear the
    recorder down mid-dictation (the §4.2bis / §8 half-torn-down hazard). The _listening.is_set() guard
    in the lock-free pre-check aborts it."""
    d, _fb, rec, _be = _make_daemon()
    d.start()  # armed -> listening ON
    d._disarmed_monotonic = _time.monotonic() - 9999.0  # would fire by time alone...
    d._maybe_idle_unload()
    assert d._recorder is rec  # ...but listening aborts the unload
    assert d._models_loaded is True
    assert d.is_listening() is True


def test_idle_unload_noop_when_never_disarmed():
    """Guard: at boot _disarmed_monotonic is None (never disarmed) -> _maybe_idle_unload() is a clean
    no-op (no error, recorder resident)."""
    d, _fb, rec, _be = _make_daemon()  # boot: _disarmed_monotonic is None
    assert d._disarmed_monotonic is None
    d._maybe_idle_unload()
    assert d._recorder is rec
    assert d._models_loaded is True


def test_idle_unload_noop_when_not_loaded():
    """Guard: a LAZY daemon (no recorder resident) -> _maybe_idle_unload() is a no-op (nothing to
    unload; the not-_models_loaded guard short-circuits)."""
    d, _fb = _make_lazy_daemon()  # lazy: _models_loaded False, _recorder None
    d._disarmed_monotonic = _time.monotonic() - 9999.0
    d._maybe_idle_unload()
    assert d._recorder is None  # still nothing resident
    assert d._models_loaded is False


def test_arm_resets_idle_unload_clock():
    """Clause (g): any _arm() RESETS the idle-unload clock (_disarmed_monotonic -> None), so a re-arm
    CANCELS a pending idle-unload that would otherwise fire (PRD §4.2bis 'resets on any arm')."""
    d, _fb, rec, _be = _make_daemon()
    d.start()  # arm -> _disarmed_monotonic = None
    assert d._disarmed_monotonic is None
    d.stop()  # disarm -> stamps _disarmed_monotonic
    assert d._disarmed_monotonic is not None
    d._disarmed_monotonic = _time.monotonic() - 9999.0  # would fire...
    d.start()  # ...but a re-arm RESETS the clock
    assert d._disarmed_monotonic is None  # armed -> idle-unload clock inactive
    # The reset cancels the pending unload: _maybe_idle_unload is now a no-op.
    d._maybe_idle_unload()
    assert d._recorder is rec  # stayed resident (arm reset cancelled it)
    assert d._models_loaded is True


# ===========================================================================
# P1.M2.T1.S2 — phase returns to 'idle' after disarm (stop / toggle-off / auto-stop)
# Regression for Issue 2: _disarm() now calls feedback.set_phase("idle") (P1.M2.T1.S1),
# publishing the 'loaded / not listening' lifecycle state to state.json + voicectl status
# (PRD §4.2bis/§4.6). Without that one line these tests FAIL (fb.phases[-1] stays at the
# last VAD value 'listening'/'speaking'). Synchronous unit tests — no run loop, no GPU.
# ===========================================================================
import json  # noqa: E402  (state.json read in the _make_daemon_with_feedback test below)


def test_disarm_resets_phase_to_idle():
    """stop() -> _disarm() -> phase 'idle' (the 'loaded / not listening' state, PRD §4.2bis/§4.6)."""
    d, fb, _rec, _be = _make_daemon()
    d.start()  # arm (set_microphone True, listening on)
    d._feedback.set_phase("listening")  # simulate the child's VAD advancing phase
    assert d.is_listening() is True
    d.stop()  # -> _disarm() -> set_listening(False) + set_phase("idle")
    assert d.is_listening() is False
    assert fb.phases[-1] == "idle", f"phase after stop = {fb.phases[-1]!r}"


def test_toggle_off_resets_phase_to_idle():
    """toggle() while listening disarms -> phase 'idle'."""
    d, fb, _rec, _be = _make_daemon()
    d.start()
    d._feedback.set_phase("speaking")  # VAD had reached 'speaking' before the toggle
    assert d.is_listening() is True
    d.toggle()  # listening -> disarm branch -> _disarm()
    assert d.is_listening() is False
    assert fb.phases[-1] == "idle", f"phase after toggle-off = {fb.phases[-1]!r}"


def test_auto_stop_resets_phase_to_idle():
    """The 30s idle auto-stop (_maybe_auto_stop -> _disarm) resets phase to 'idle'."""
    d, fb, _rec, _be = _make_daemon()
    d.start()  # arm -> _last_speech_monotonic = now
    d._feedback.set_phase("speaking")
    # Idle > 30.0s default threshold (mirrors test_auto_stop_disarms_when_idle_beyond_threshold @583):
    d._last_speech_monotonic = _time.monotonic() - 31.0
    d._maybe_auto_stop()  # -> _disarm() -> set_phase("idle")
    assert d.is_listening() is False
    assert fb.phases[-1] == "idle", f"phase after auto-stop = {fb.phases[-1]!r}"


def test_state_json_phase_idle_after_stop(tmp_path, monkeypatch):
    """The REAL Feedback writes phase 'idle' to state.json on disarm (on-disk contract, PRD §4.6)."""
    d, fb = _make_daemon_with_feedback(tmp_path, monkeypatch)
    d.start()
    fb.set_phase("listening")  # real Feedback.set_phase (writes state.json)
    assert fb.snapshot()["phase"] == "listening"
    d.stop()  # _disarm -> set_phase("idle") -> atomic state.json write
    state = json.load(
        open(tmp_path / "state.json")
    )  # _make_daemon_with_feedback writes here
    assert state["phase"] == "idle", state
    assert state["listening"] is False


# ---------------------------------------------------------------------------
# Regression for Issue 3 (P1.M2.T2.S3): dead recorder-host child detection,
# recovery on next arm, and status correctness. Exercises run()'s liveness
# check + _handle_dead_host() (S1, daemon.py:750/778) and _load_host()'s is_alive
# guard (S2, daemon.py:654) via a _FakeHost whose is_alive flips to False
# (simulating a CUDA-OOM / segfault / OOM-killer child crash).
# ---------------------------------------------------------------------------


def test_run_loop_detects_dead_host_and_transitions_to_unloaded(monkeypatch):
    """A crashed recorder-host child is detected by run() and the daemon resets to 'unloaded'.

    Arms (start -> _load_host spawns a _FakeHost via host_factory -> _alive=True), then flips
    host._alive=False to simulate the child dying. run()'s liveness check fires _handle_dead_host():
    _host=None, _models_loaded=False, _listening cleared, phase 'unloaded', _load_error set.
    """
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    factory = _fake_host_factory(spawn_result=True)
    # recorder=None => lazy boot (self._host is None, _models_loaded False) so start()'s _load_host()
    # spawns a _FakeHost via the factory (_alive=True). A non-None recorder would be wrapped in a
    # _LegacyRecorderHostAdapter (is_alive always True -> undetectable death). Mirrors _make_lazy_daemon.
    fb = _DaemonFakeFeedback()
    d = daemon.VoiceTypingDaemon(
        hermetic_cfg(VoiceTypingConfig()),
        fb,
        recorder=None,
        host_factory=factory,
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
    )
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        _wait_for(lambda: d._start_monotonic is not None, timeout=2.0)  # run() booted
        d.start()  # _load_host spawns _FakeHost (_alive=True) + _arm
        assert _wait_for(lambda: d._models_loaded, timeout=2.0), "host did not load+arm"
        assert d.is_listening() and d._host is not None
        d._host._alive = False  # simulate the child crashing
        assert _wait_for(
            lambda: d._host is None and "died" in (d._load_error or ""), timeout=2.0
        ), "run() did not detect the dead host within 2s"
        assert d._host is None
        assert d._models_loaded is False
        assert d.is_listening() is False  # _listening cleared (died WHILE listening)
        assert "died" in (d._load_error or ""), d._load_error
        assert fb.phases[-1] == "unloaded"  # _handle_dead_host -> set_phase("unloaded")
        assert fb.listening_states[-1] is False
    finally:
        d.request_shutdown()
    assert _wait_for(lambda: not t.is_alive(), timeout=2.0), "run() thread did not exit"
    t.join(timeout=2.0)


def test_load_host_respawns_after_dead_child(monkeypatch):
    """After a dead-child cleanup, the next arm re-spawns a FRESH host (recovery).

    Recovery (_handle_dead_host) clears _models_loaded=False, so _load_host()'s
    `if self._models_loaded and ... is_alive` guard (S2) does NOT short-circuit -> the factory
    builds a NEW _FakeHost and spawn() runs again. Proves Issue 3 self-heals on re-arm.
    """
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    factory = _fake_host_factory(spawn_result=True)
    # recorder=None => lazy boot so start()'s _load_host() spawns a _FakeHost (see test (a)).
    fb = _DaemonFakeFeedback()
    d = daemon.VoiceTypingDaemon(
        hermetic_cfg(VoiceTypingConfig()),
        fb,
        recorder=None,
        host_factory=factory,
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
    )
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        _wait_for(lambda: d._start_monotonic is not None, timeout=2.0)
        d.start()
        assert _wait_for(lambda: d._models_loaded, timeout=2.0)
        old_host = d._host  # capture before killing
        old_host._alive = False  # child crashes
        assert _wait_for(lambda: d._host is None and d._load_error, timeout=2.0), (
            "dead host not cleaned up"
        )
        assert d._models_loaded is False
        d.start()  # re-arm -> _load_host spawns a FRESH host
        assert _wait_for(lambda: d._models_loaded, timeout=2.0), "host did not re-spawn"
        assert d._host is not old_host, (
            "re-arm reused the dead host instead of spawning a new one"
        )
        assert d._host.spawn_calls == 1, "the new host was not spawned exactly once"
        assert d._models_loaded is True
        assert d.is_listening() is True  # recovery: listening again
    finally:
        d.request_shutdown()
    assert _wait_for(lambda: not t.is_alive(), timeout=2.0), "run() thread did not exit"
    t.join(timeout=2.0)


def test_status_reports_unloaded_after_child_death(tmp_path, monkeypatch):
    """status_snapshot() surfaces the crash (listening off / phase unloaded / models not loaded / load_error).

    Uses a REAL Feedback (not _DaemonFakeFeedback) because status_snapshot() reads phase/models_loaded
    from feedback.snapshot(), which the fake lacks. Asserts the §7.6 status contract.
    """
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    cfg = VoiceTypingConfig(
        feedback=FeedbackConfig(state_file=str(tmp_path / "state.json"))
    )
    fb = Feedback(cfg.feedback)
    factory = _fake_host_factory(spawn_result=True)
    cfg = hermetic_cfg(cfg)
    d = daemon.VoiceTypingDaemon(
        cfg,
        fb,
        recorder=None,
        host_factory=factory,
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
    )
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        _wait_for(lambda: d._start_monotonic is not None, timeout=2.0)
        d.start()
        assert _wait_for(lambda: d._models_loaded, timeout=2.0)
        d._host._alive = False  # child crashes
        assert _wait_for(
            lambda: d._host is None and "died" in (d._load_error or ""), timeout=2.0
        ), "dead host not cleaned up"
        snap = d.status_snapshot()
        assert snap["listening"] is False  # is_listening()
        assert snap["phase"] == "unloaded"  # real Feedback.set_phase("unloaded")
        assert snap["models_loaded"] is False  # real Feedback.set_models_loaded(False)
        assert "died" in snap["load_error"], snap["load_error"]  # self._load_error
    finally:
        d.request_shutdown()
    assert _wait_for(lambda: not t.is_alive(), timeout=2.0), "run() thread did not exit"
    t.join(timeout=2.0)


def test_status_device_reseeded_not_stale_after_child_death(tmp_path, monkeypatch):
    """VT-002: after the recorder-host child dies, the resolved-device cache must NOT retain the
    dead child's device. _handle_dead_host reseeds _resolved_device_cache to the UN-PROBED config,
    so status reports the CONFIGURED device (not a stale cuda/cpu-fallback for a recorder that no
    longer exists) alongside models_loaded=False / phase=unloaded / load_error.

    Setup: a child that reports device=cpu (it "fell back"), armed on a default device=cuda cfg
    (so the cache was seeded cpu from the child). Kill the child -> the cache must reseed to the
    configured cuda, NOT stay stale at cpu.
    """
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    cfg = VoiceTypingConfig(
        feedback=FeedbackConfig(state_file=str(tmp_path / "state.json"))
    )
    fb = Feedback(cfg.feedback)
    cpu_device = {"device": "cpu", "compute_type": "int8", "model": "tiny.en"}
    factory = _fake_host_factory(spawn_result=True, device=cpu_device)
    cfg = hermetic_cfg(cfg)
    d = daemon.VoiceTypingDaemon(
        cfg,
        fb,
        recorder=None,
        host_factory=factory,
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
    )
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    try:
        _wait_for(lambda: d._start_monotonic is not None, timeout=2.0)
        d.start()
        assert _wait_for(lambda: d._models_loaded, timeout=2.0)
        assert (
            d.status_snapshot()["device"] == "cpu"
        )  # cache seeded from the child's 'ready'
        d._host._alive = False  # child crashes
        assert _wait_for(lambda: d._host is None, timeout=2.0), (
            "dead host not cleaned up"
        )
        # _handle_dead_host publishes host=None and the VT-002 reseed under ONE _lock hold; the
        # unlocked poll above can observe host=None mid-hold, so wait for the reseed itself to land
        # (state.json writes sit between the two assignments inside the lock block).
        assert _wait_for(
            lambda: d._resolved_device_cache.get("device") == "cuda", timeout=2.0
        ), "VT-002 reseed did not land"
        # VT-002: reseeded to the CONFIGURED device (cuda), not stale at the dead child's cpu.
        snap = d.status_snapshot()
        assert snap["device"] == "cuda" and snap["compute_type"] == "float16"  # shipped default
        assert snap["phase"] == "unloaded" and snap["models_loaded"] is False
    finally:
        d.request_shutdown()
    assert _wait_for(lambda: not t.is_alive(), timeout=2.0), "run() thread did not exit"
    t.join(timeout=2.0)


def test_status_device_reseeded_not_stale_after_idle_unload(tmp_path, monkeypatch):
    """VT-002: after idle-unload tears the host down, the resolved-device cache is reseeded to the
    UN-PROBED config (not the torn-down child's device). Same setup as the death test but via
    _unload_host (the idle-unload path). Status then reports the configured device with
    models_loaded=False / phase=unloaded.
    """
    _cuda_resolve(monkeypatch, daemon.cuda_check.CUDA_DEFAULTS)
    cfg = VoiceTypingConfig(
        asr=AsrConfig(auto_unload_idle_seconds=0.001),  # fire immediately once disarmed
        feedback=FeedbackConfig(state_file=str(tmp_path / "state.json")),
    )
    cfg = hermetic_cfg(cfg)
    fb = Feedback(cfg.feedback)
    cpu_device = {"device": "cpu", "compute_type": "int8", "model": "tiny.en"}
    factory = _fake_host_factory(spawn_result=True, device=cpu_device)
    d = daemon.VoiceTypingDaemon(
        cfg,
        fb,
        recorder=None,
        host_factory=factory,
        backend=_FakeBackend(),
        mic_prober=_ok_probe,
    )
    d.start()  # arm -> _load_host seeds cache=cpu from child
    assert d._models_loaded is True
    assert d.status_snapshot()["device"] == "cpu"  # seeded from the child
    d.stop()  # disarm -> _disarmed_monotonic set
    # Force the idle-UNLOAD condition deterministically (the _idle_unload_watchdog thread only
    # starts in run(), which this test skips) — mirror the existing idle-unload tests' past-clock
    # trick instead of relying on real time elapsing past a 0.001s threshold.
    d._disarmed_monotonic = _time.monotonic() - 9999.0
    d._maybe_idle_unload()
    assert d._host is None and d._models_loaded is False, (
        "idle-unload did not tear the host down"
    )
    # VT-002: reseeded to the CONFIGURED device (cuda), not stale at the unloaded child's cpu.
    snap = d.status_snapshot()
    assert snap["device"] == "cuda" and snap["compute_type"] == "float16"  # shipped default
    assert snap["phase"] == "unloaded" and snap["models_loaded"] is False


# ===========================================================================
# Regression for validation Issue 1 — the idle-unload / dead-host-detector race.
#
# In production, _idle_unload_watchdog -> _unload_host() holds self._lock ACROSS
# _bounded_shutdown() while it kills the child (os.killpg). During that ~120-200ms
# window the run() loop's 50ms liveness check sees self._host still set (nulled only
# AFTER the shutdown returns) AND not host.is_alive (the child just died) -> it
# calls _handle_dead_host(), which blocks on the lock, then unconditionally set
# _load_error = "recorder-host child died unexpectedly" -> voicectl status shows a
# scary "load error" after ordinary idle behavior (every 30 min of idle). The mock
# _FakeHost.is_alive does not flip during _bounded_shutdown the way the real proc
# does, so the race never opens under the test harness — these tests pin the FIX
# INVARIANTS directly instead of reproducing the timing:
#   (1) _unload_host() clears _load_error on its successful path (an unload is not
#       a load failure).
#   (2) _handle_dead_host() is a NO-OP when another path already cleared the host
#       (host is None and not _models_loaded) -> a racing handler cannot clobber a
#       clean teardown.
# ===========================================================================


def test_idle_unload_clears_load_error():
    """Validation Issue 1 (fix 1): a successful idle-unload clears any stale _load_error.

    An idle-unload is NOT a load failure — voicectl status must NOT show a scary
    "load error" after ordinary idle behavior. Seeds a _load_error (as a failed arm
    would), then runs _maybe_idle_unload past the threshold and asserts the error is
    cleared alongside the teardown (host None, models_loaded False, phase unloaded).
    """
    d, fb, _rec, _be = _make_daemon()  # injected _StubRecorder -> loaded
    d.start()  # arm
    d.stop()  # disarm -> _disarmed_monotonic set
    d._load_error = "recorder host spawn failed"  # simulate a PRIOR failed arm's error
    assert d._load_error is not None
    d._disarmed_monotonic = (
        _time.monotonic() - 1801.0
    )  # past the 1800s default threshold
    d._maybe_idle_unload()
    assert d._host is None  # torn down
    assert d._models_loaded is False
    assert fb.phases[-1] == "unloaded"
    assert d._load_error is None, "idle-unload did not clear the stale _load_error"


def test_handle_dead_host_noop_when_host_already_cleared():
    """Validation Issue 1 (fix 2): _handle_dead_host() is a NO-OP if the host was already
    cleared by another path (a concurrent idle-unload, or a prior dead-host handling).

    Simulates the losing side of the race: _unload_host() has ALREADY run (host None,
    models_loaded False, _load_error cleared) and THEN the racing _handle_dead_host()
    fires. It must NOT clobber the clean teardown's state with the "died" message.
    """
    d, fb, _rec, _be = _make_daemon()
    d.start()
    d.stop()
    # Simulate the idle-unload path having already won the race: host torn down + error cleared.
    d._host = None
    d._models_loaded = False
    d._load_error = None
    fb.set_phase("unloaded")
    fb.set_models_loaded(False)
    d._handle_dead_host()  # the racing (losing) dead-host call
    assert d._host is None
    assert d._models_loaded is False
    assert d._load_error is None, (
        "racing _handle_dead_host clobbered a clean teardown with the 'died' error"
    )
    assert fb.phases[-1] == "unloaded"


# ===========================================================================
# P1.M1.T2.S2 — single-path toggle (Rev 2): one recorder, one key, no modes
# (toggle disarms iff listening; arms otherwise — one construction, no reloads.)
# ===========================================================================


def _spawning_factory(spawns):
    """A host_factory that appends each built _FakeHost to `spawns` (so arms are countable)."""

    def factory(cfg, feedback, latency, on_final, on_partial, on_speech, **kw):
        host = _FakeHost(cfg, feedback, latency, on_final, on_partial, on_speech, **kw)
        spawns.append(host)
        return host

    return factory


def test_toggle_while_idle_arms():
    """toggle while idle → arms (one spawn)."""
    spawns: list = []
    d, _fb = _make_lazy_daemon(host_factory=_spawning_factory(spawns))
    d.toggle()
    assert d.is_listening() is True
    assert len(spawns) == 1


def test_toggle_while_armed_disarms():
    """toggle while armed → disarms (the bare-listening condition; no reload on the disarm path)."""
    spawns: list = []
    d, _fb = _make_lazy_daemon(host_factory=_spawning_factory(spawns))
    d.start()  # arm
    d.toggle()  # armed → disarm
    assert d.is_listening() is False
    assert len(spawns) == 1


def test_dispatch_lite_commands_are_now_unknown():
    """Rev 2: the socket start-lite command is GONE — dispatch replies unknown-command.

    The daemon-side start-lite arm was deleted with the two-mode machinery; the generic
    unknown-command reply covers it. toggle-lite was likewise deleted, but survives as a
    deprecated migration alias for `toggle` (validation Issue 2): dispatch routes it down
    the exact same single arm/disarm path, so a stale wrapper arm actually arms.
    """
    d, _fb = _make_lazy_daemon(host_factory=_fake_host_factory(spawn_result=True))
    srv = daemon.ControlServer(d)
    resp = srv._dispatch(json.dumps({"cmd": "toggle-lite"}))
    assert resp["ok"] is True and resp["listening"] is True  # aliased -> armed like toggle
    assert d.is_listening() is True
    resp = srv._dispatch(json.dumps({"cmd": "start-lite"}))
    assert resp == {"ok": False, "error": "unknown command: 'start-lite'"}


def test_failed_toggle_stays_disarmed_and_status_is_honest():
    """A failed load on toggle leaves the daemon disarmed with an honest status snapshot.

    Single-path corollary of the old cross-mode stale-listening regression: toggle only attempts
    a load from IDLE, so a failure can never strand listening: on — but the honesty contract
    still holds (listening False, models_loaded False, _load_error surfaced).
    """
    d, _fb = _make_lazy_daemon(host_factory=_fake_host_factory(spawn_result=False))
    d.toggle()
    assert d.is_listening() is False
    assert d._host is None and d._models_loaded is False
    snap = d.status_snapshot()
    assert snap["listening"] is False
    assert snap["models_loaded"] is False
    assert snap["load_error"]


def test_dispatch_failed_toggle_returns_ok_false():
    """A toggle whose load failed surfaces ok:false + 'model load failed' on the wire."""
    d, _fb = _make_lazy_daemon(host_factory=_fake_host_factory(spawn_result=False))
    srv = daemon.ControlServer(d)
    resp = srv._dispatch(json.dumps({"cmd": "toggle"}))
    assert resp["ok"] is False
    assert "model load failed" in resp["error"]


# ===========================================================================
# P1.M2.T7.S1 — daemon.cancel(): Backspace-cancel (PRD §4.2quater)
# (socket 'cancel' cmd + voicectl + the SUPER ALT Backspace keybind share THIS entry point)
# ===========================================================================


class _FakeStream:
    """P1.M2.T6 streaming-seam stand-in: pending_tail_len() + reset_after_cancel() (T7.S1 lands
    standalone; T6 snaps onto the same seam)."""

    def __init__(self, tail_len: int = 0) -> None:
        self._tail_len = tail_len
        self.reset_calls = 0

    def pending_tail_len(self) -> int:
        return self._tail_len

    def reset_after_cancel(self) -> None:
        self.reset_calls += 1
        self._tail_len = 0


def _make_cancel_daemon():
    """An ARMED daemon with a resident _FakeHost and an in-flight text() — the cancel-ready state.

    _load_host() (fake factory) builds the host; _listening + _text_in_flight are set exactly as
    run() would leave them mid-utterance. No threads run; tests call cancel()/on_final() directly.
    """
    d, fb = _make_lazy_daemon(host_factory=_fake_host_factory(spawn_result=True))
    assert d._load_host() is True
    d._listening.set()
    d._text_in_flight.set()
    return d, fb


def test_cancel_with_pending_tail_presses_len_minus_1():
    """The physical keystroke deleted the FIRST tail char: compensate with max(len(tail)-1, 0)
    backspaces — never len(tail), NEVER a re-type of the fragment, and nothing recorded."""
    d, fb = _make_cancel_daemon()
    d._stream = _FakeStream(tail_len=8)
    resp = d.cancel()
    assert resp["ok"] is True and resp["listening"] is True
    assert d._backend.typed == [("bs", 7)], (
        d._backend.typed
    )  # exactly one backspace batch, n=len-1
    assert fb.finals == [], "the cancelled fragment must NOT be recorded"
    assert d._stream.reset_calls == 1, "the stream tail must be reset to a fresh one"


def test_cancel_without_tail_is_noop_on_the_backend():
    """Armed + in flight but NO pending tail (no _stream): no backspace, ok:true — and the
    in-flight utterance is still dropped (host.cancel() called)."""
    d, fb = _make_cancel_daemon()
    resp = d.cancel()
    assert resp["ok"] is True and resp["listening"] is True
    assert d._backend.typed == [], (
        f"no backspace without a pending tail; got {d._backend.typed!r}"
    )
    assert fb.finals == []
    assert (
        d._host.cancel_calls == 1
    )  # the in-flight utterance is discarded even with no tail


def test_cancel_len_1_tail_issues_no_backspace():
    """tail_len=1 -> n = max(0, 0) = 0: the keystroke already deleted the only char, so the daemon
    must not press Backspace again (guards the `if n > 0` contract at the call site)."""
    d, _fb = _make_cancel_daemon()
    d._stream = _FakeStream(tail_len=1)
    d.cancel()
    assert d._backend.typed == [], d._backend.typed


# BUG-004 (P1.M2.T1.S1, bugfix/003): the socket `voicectl cancel` path has NO keystroke —
# full len(tail) rewind. The gesture tests above stay verbatim as the GESTURE case.
def _socket_cancel(d):
    srv = daemon.ControlServer(d)
    return srv._dispatch(json.dumps({"cmd": "cancel"}))


def test_socket_cancel_rewinds_the_full_pending_tail():
    """BUG-004: `voicectl cancel` (socket) has NO keystroke — it must rewind the WHOLE pending
    fragment (len(tail)), not len(tail)-1; the reply shape is unchanged and nothing is recorded."""
    d, fb = _make_cancel_daemon()
    d._stream = _FakeStream(tail_len=9)
    resp = _socket_cancel(d)
    assert resp["ok"] is True and resp["listening"] is True
    assert d._backend.typed == [("bs", 9)], d._backend.typed
    assert d._stream.reset_calls == 1
    assert fb.finals == []


def test_socket_cancel_len_1_tail_erases_the_char():
    """A 1-char fragment over the socket is erased (bs 1) — no stray char, no belief desync."""
    d, _fb = _make_cancel_daemon()
    d._stream = _FakeStream(tail_len=1)
    _socket_cancel(d)
    assert d._backend.typed == [("bs", 1)], d._backend.typed


def test_socket_cancel_without_tail_issues_no_backspace():
    """Socket cancel with NO pending tail is still an idempotent no-op on the backend."""
    d, _fb = _make_cancel_daemon()
    resp = _socket_cancel(d)
    assert resp["ok"] is True
    assert d._backend.typed == [], d._backend.typed


def test_cancel_keystroke_flag_matches_the_path():
    """The kwarg is the seam: default = gesture (len-1); keystroke_deleted_char=False = full rewind."""
    d, _fb = _make_cancel_daemon()
    d._stream = _FakeStream(tail_len=8)
    d.cancel()
    assert d._backend.typed == [("bs", 7)]
    d2, _fb2 = _make_cancel_daemon()
    d2._stream = _FakeStream(tail_len=8)
    d2.cancel(keystroke_deleted_char=False)
    assert d2._backend.typed == [("bs", 8)]


def test_socket_cancel_under_native_owner_is_busy_with_no_side_effects(monkeypatch):
    """The busy gate precedes the flag: with a live native owner, BOTH paths reply busy and touch
    nothing — no backspace, no tail reset (Success Definition d). The owner is stubbed at the
    daemon's own seam (the test_daemon.py:6316 pattern); the real-reserve gesture-path twin is
    tests/test_editor_session.py::test_cancel_is_busy_without_side_effects_under_native_owner."""
    d, _fb = _make_cancel_daemon()
    d._stream = _FakeStream(tail_len=9)
    monkeypatch.setattr(d, "_native_owner_live_locked", lambda: True)
    for resp in (_socket_cancel(d), d.cancel(keystroke_deleted_char=False)):
        assert resp["ok"] is False and resp["busy"] is True and "native" in resp["error"]
    assert d._backend.typed == []        # the gate fired BEFORE any rewind
    assert d._stream.reset_calls == 0    # and BEFORE the tail reset


def test_cancel_when_disarmed_is_noop():
    """Disarmed: cancel is an idempotent no-op — ok:true, NO backspace, host.cancel NOT called
    (never touch the recorder while nothing is in flight — the _safe_abort wedge rule)."""
    d, fb = _make_cancel_daemon()
    d._stream = _FakeStream(tail_len=8)
    d._listening.clear()
    d._text_in_flight.clear()
    resp = d.cancel()
    assert resp["ok"] is True
    assert d._backend.typed == [], d._backend.typed
    assert d._host.cancel_calls == 0, "a disarmed cancel must never touch the host"


def test_cancel_twice_without_tail_is_idempotent():
    """cancel x2 with nothing pending: the second is a no-op too (PRD §4.2quater freeze-rule:
    further Backspaces are plain user edits, never compensated)."""
    d, _fb = _make_cancel_daemon()
    r1 = d.cancel()
    d._text_in_flight.clear()  # the first cancel unblocked text(); loop is between rounds
    r2 = d.cancel()
    assert r1["ok"] is True and r2["ok"] is True
    assert d._backend.typed == [], d._backend.typed


def test_cancel_suppression_drops_racing_final_and_clears_on_sentinel():
    """RACE-SAFETY (the documented double-type bug class): a REAL final emitted just before the
    cancel's abort took effect is DROPPED, the MARKED sentinel closes the window (flag cleared),
    and a subsequent normal final flows through the pipeline normally."""
    d, fb = _make_cancel_daemon()
    be = d._backend
    host = d._host
    d.cancel()  # arms _cancel_suppress_final + host.cancel()
    assert host.cancel_calls == 1
    d.on_final("racing tail")  # real final racing the cancel -> DROPPED
    assert be.typed == [] and fb.finals == []
    assert (
        d._cancel_suppress_final is True
    )  # still armed: the sentinel has not been seen
    host.mark_cancel_sentinel()  # reader relays the marked sentinel next
    d.on_final("")  # the sentinel itself -> DROPPED, window closes
    assert d._cancel_suppress_final is False, (
        "the marked sentinel must clear the suppression"
    )
    assert be.typed == [] and fb.finals == []  # sentinel typed/recorded nothing
    d._touch_speech()  # live flow: a partial precedes the final, lifting the drop-freeze
    d.on_final("fresh sentence")  # a NORMAL final afterwards flows through
    assert be.typed == ["fresh sentence "]  # commit: final with the GLUED space (Rev 3d)
    assert fb.finals == ["fresh sentence"]


def test_cancel_keeps_listening():
    """cancel does NOT disarm: the listening gate stays set, and the response/snapshot agree."""
    d, fb = _make_cancel_daemon()
    resp = d.cancel()
    assert d.is_listening() is True
    assert resp["listening"] is True
    assert d.status_snapshot()["listening"] is True


def test_arm_clears_stale_cancel_suppression():
    """Defense in depth: a cancel whose sentinel was LOST (child died mid-cancel) must not eat a
    later utterance's finals — a fresh arm re-arms the final pipeline."""
    d, _fb = _make_cancel_daemon()
    d._cancel_suppress_final = True  # simulate the lost-sentinel residue
    d.start()  # start() -> _load_host() no-op -> _arm() under the lock
    assert d._cancel_suppress_final is False
    assert d.is_listening() is True


# ===========================================================================
# P1.M1.T2.S2 — BUG-002 daemon level: post-cancel suppression lifts at next
# speech (_touch_speech -> stream.resume()); the re-said sentence streams live.
# (Replaces test_streaming_core.py:291's MANUAL reset_boundary() masking — the
#  daemon fires no boundary post-cancel; the sentinel final is dropped in
#  on_final BEFORE commit()/reset_boundary() ever runs.)
# ===========================================================================


def test_cancel_then_next_utterance_streams_live_daemon_level():
    """BUG-002 / P1.M1.T2.S2: after a Backspace-cancel, the NEXT utterance's partials type live
    again (a delta lands BEFORE any commit) — suppression lifts at the daemon's next-speech
    signal (_touch_speech -> stream.resume()), not at a boundary the daemon never fires
    post-cancel (the sentinel final is dropped in on_final BEFORE commit()).

    Mirrors the live flow: partials type live -> cancel (in flight) -> [stale window: late
    partials of the CANCELLED utterance type nothing] -> next speech (the host reader fires
    _touch_speech on the child's 'speech' event, BEFORE the re-said partials — faithful event
    order) -> the re-said sentence streams live. Drives the daemon's own seams
    (_on_partial/cancel/_touch_speech) with the REAL StreamingOutput so deltas flow to
    _FakeBackend — replacing test_streaming_core.py:291's manual reset_boundary() masking, an
    event no daemon code path fires post-cancel. Doubles only; no CUDA; no threads (as the
    T7.S1 section notes, tests call cancel()/on_final() directly). P1.M2.T7.S1 will extend the
    same suppression branch (stop-after-cancel) — it must keep this test green.
    """
    d, fb = _make_cancel_daemon()  # armed + resident _FakeHost + _text_in_flight set
    be = d._backend
    host = d._host

    # Live typing before the cancel: a fresh fragment streams as ONE additive delta (never
    # rate-limited — streaming.py: 'additive and flicker-free by construction').
    d._on_partial("the quick brown")
    assert be.typed == ["the quick brown"]
    n_before_cancel = len(be.typed)

    # Backspace-cancel: the 15-char tail is compensated by 14 backspaces, host.cancel() drops
    # the in-flight utterance, the sentinel suppression window arms, and the stream resets
    # (fresh tail + engine _suppressed — the stale-window guard under test).
    resp = d.cancel()
    assert resp["ok"] is True and resp["listening"] is True
    assert be.typed[n_before_cancel:] == [("bs", 14)]
    assert d._cancel_suppress_final is True  # the sentinel window is armed (CRITICAL #2 leg)
    assert host.cancel_calls == 1
    n_after_cancel = len(be.typed)

    # STALE WINDOW: a late partial of the CANCELLED utterance must type NOTHING (the engine's
    # _suppressed holds — the new lift wiring does NOT weaken this guard).
    d._on_partial("late partial")
    assert len(be.typed) == n_after_cancel, (
        f"a stale post-cancel partial typed: {be.typed[n_after_cancel:]!r}"
    )

    # The daemon's next-utterance-start signal -> the ONE lift point (_touch_speech calls
    # stream.resume() FIRST, before the _final_pending guard).
    d._touch_speech()

    # The RE-SAID sentence streams live: ONE fresh-fragment delta, and NO commit is involved
    # anywhere after the cancel — this test sends NO on_final at all, so any type call here is
    # live-streaming by construction (committed stays '').
    d._on_partial("the quick brown fox")
    landing = be.typed[n_after_cancel:]
    assert landing == [" the quick brown fox"], (  # Rev 3: separator after cancel
        f"expected one live delta after resume; got {landing!r}"
    )
    # No commit() ever ran; cancel() cleared the tail BEFORE any reset_session, so
    # there was nothing to absorb — committed stays "". The separator lives only in
    # the typed stream (typed by reset_after_cancel's continuation flag).
    assert d._stream.committed == ""
    assert fb.partials[-1] == " the quick brown fox"  # mirror = screen truth (separator included)


# ===========================================================================
# P1.M2.T7.S1 — BUG-007 daemon level: stop right after a Backspace-cancel
# disarms immediately (the cancelled sentinel clears _final_pending).
# ===========================================================================


def test_stop_after_cancel_disarms_immediately():
    """BUG-007 / PRD Minor Issue 3: 'scratch that, done' must NOT pay the ~5s drain.

    Cancel-then-stop: after the cancelled sentinel is consumed, the cancelled utterance's
    real final can NEVER come (the child discarded its audio), so _final_pending must drop
    AT THE SENTINEL — _request_stop then takes the immediate idle path (disarm + one
    _safe_abort) instead of _begin_drain() (which would block the stop for _DRAIN_TIMEOUT_S
    waiting for a final that cannot arrive). Fails before the fix: on_final's suppression
    branch returned early WITHOUT clearing _final_pending, so stop() entered the drain.
    """
    d, fb = _make_cancel_daemon()  # armed + resident _FakeHost + _text_in_flight set
    host = d._host
    d._touch_speech()  # speech happened -> an utterance is pending (the pre-fix poisoned state)
    assert d._final_pending is True
    d.cancel()  # suppression window armed; host.cancel() rides the abort path (aborts: 0 -> 1)
    assert d._cancel_suppress_final is True
    assert host.cancel_calls == 1 and host.recorder.aborts == 1
    host.mark_cancel_sentinel()  # the reader thread marked the relayed sentinel
    d.on_final("")  # the sentinel itself -> dropped, window closes AND the bookkeeping finalizes
    assert d._cancel_suppress_final is False
    assert d._final_pending is False, (
        "the cancelled utterance can never produce a final; leaving _final_pending set "
        "poisons the stop heuristic (BUG-007)"
    )
    assert d._utterance_finalized is True
    d.stop()  # _text_in_flight is still set (the child's text() has not returned)
    assert d._drain is False, "stop after cancel must disarm immediately, not drain ~5s"
    assert d.is_listening() is False
    # exactly ONE more abort beyond cancel's: the immediate-stop _safe_abort() unblocking text()
    assert host.recorder.aborts == 2


def test_sentinel_consumption_blocks_stray_partial_rearm():
    """Validation-Issue-2 parity on the cancel path: after the sentinel is consumed, a stray
    late 'speech' of the CANCELLED utterance must NOT re-arm _final_pending (the
    _utterance_finalized guard) — otherwise the stale drain is recreated before the run loop
    even re-enters text()."""
    d, fb = _make_cancel_daemon()
    d._touch_speech()
    d.cancel()
    d._host.mark_cancel_sentinel()
    d.on_final("")  # sentinel consumed: window closed + _utterance_finalized True
    d._touch_speech()  # a stray late 'speech'/partial of the cancelled utterance
    assert d._final_pending is False, (
        "a post-sentinel stray speech must not resurrect the drain (_utterance_finalized)"
    )


def test_next_utterance_after_cancel_rearms_final_pending():
    """No over-fix: once the run loop re-enters text() for the next utterance (it resets
    _utterance_finalized), genuinely-new speech (the re-said sentence) re-arms
    _final_pending — a stop MID-re-said-utterance must still drain as always."""
    d, fb = _make_cancel_daemon()
    d._touch_speech()
    d.cancel()
    d._host.mark_cancel_sentinel()
    d.on_final("")  # sentinel consumed
    assert d._utterance_finalized is True
    d._utterance_finalized = False  # the run loop re-entered text() for the next utterance
    d._touch_speech()  # genuinely-new speech: the re-said sentence
    assert d._final_pending is True  # in flight again -> a stop now drains (unchanged semantics)


# ===========================================================================
# P1.M2.T6.S2 — streaming commit path + Rev 1 rollback hatch (daemon wiring)
# ===========================================================================


class _PromptRecordingHost(_FakeHost):
    """_FakeHost + a recorded set_prompt seam (P1.M2.T6.S2 context-prompt push)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.prompts = []

    def set_prompt(self, text):
        self.prompts.append(text)


def test_on_final_streaming_commit_types_via_engine():
    """streaming=True (the default): on_final routes through StreamingOutput.commit —
    the daemon itself never calls backend.type_text directly for the payload."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._on_partial("hello wor")  # routes through the engine: types the tail
    d.on_final("hello world")  # commit: extend delta "ld" with the space GLUED (Rev 3d)
    assert be.typed == ["hello wor", "ld "]
    assert d._stream.committed == "hello world "
    assert fb.finals == ["hello world"]


def test_on_final_streaming_revise_minimal_diff():
    """A final that differs from the tail: the engine backspaces EXACTLY the
    diverging suffix (len(tail) - k, k = the CI common prefix) and retypes only
    the corrected suffix + space (NOT rate-limited — commit is authoritative)."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._on_partial("hello world")
    d.on_final("hello there")               # k=6 -> bs 5, type "there " (space glued, Rev 3d)
    assert be.typed == ["hello world", ("bs", 5), "there "]
    assert d._stream.committed == "hello there "
    assert fb.finals == ["hello there"]


def test_on_final_streaming_false_is_verbatim_rev1_hatch():
    """output.streaming=False: the daemon types cleaned+space DIRECTLY (ONE call) and
    the engine makes ZERO backend calls — the rollback hatch is keystroke-identical
    to the pre-S2 path (engine partial handling is mirror-only)."""
    cfg = VoiceTypingConfig()
    cfg.output.streaming = False
    d, fb, rec, be = _make_daemon(cfg=cfg)
    d.start()
    d._on_partial("hello wor")  # engine mirror-only: NOTHING typed
    d.on_final("hello world")
    assert be.typed == ["hello world "]  # byte-identical Rev 1: one payload+space call
    assert fb.partials == ["hello wor"]  # raw partial still mirrored (via the engine)
    assert fb.finals == ["hello world"]
    assert d._stream.committed == ""  # the checkpoint never advances in Rev 1 mode


def test_on_final_streaming_rejected_final_freezes_tail_and_keeps_bookkeeping():
    """Rejected final (blocklist) under streaming: the tail freezes AS-IS (no rewind,
    no retype) and the drain/idle bookkeeping (_final_pending/_utterance_finalized)
    still runs so a pending drain can finish."""
    cfg = VoiceTypingConfig()
    cfg.filter.blocklist = ["hello"]
    d, fb, rec, be = _make_daemon(cfg=cfg)
    d.start()
    d._on_partial("hello world")  # typed tail on screen
    d.on_final("hello")  # blocklisted -> clean() -> None
    assert be.typed == ["hello world"]  # frozen as-is: NO rewind, NO retype, NO space
    assert d._stream.frozen is True
    # P1.M1.T1.S2 tree-drift note: the checkpoint assertion used to pin committed == ""
    # ("NOT advanced"). The engine's BUG-001 companion fix (reset_boundary while frozen
    # ABSORBS the tail into committed — keystroke-free) deliberately supersedes that:
    # the on-screen tail must not be orphaned from the checkpoint. Keystrokes still NONE.
    assert d._stream.committed == "hello world"  # tail absorbed, zero keystrokes
    assert d._final_pending is False  # bookkeeping ran despite the rejection
    assert d._utterance_finalized is True
    assert fb.finals == []


def test_on_final_streaming_false_rejected_final_is_plain_early_return():
    """Rev 1 rejected final: today's behavior byte-for-byte — no freeze interaction."""
    cfg = VoiceTypingConfig()
    cfg.output.streaming = False
    cfg.filter.blocklist = ["hello"]
    d, fb, rec, be = _make_daemon(cfg=cfg)
    d.start()
    d._on_partial("hello world")  # mirror-only (no typing in Rev 1)
    d.on_final("hello")
    assert be.typed == []
    assert d._stream.frozen is False  # the engine is never touched in Rev 1 mode
    assert fb.finals == []


def test_rejected_final_recovers_at_next_speech_with_cue(caplog):
    """BUG-001 / P1.M1.T1.S2 — the PRD h2.1/h3.0 repro at daemon level: a rejected final
    freezes the tail and cues the user (WARNING log + feedback.notify toast); a stray late
    partial of the REJECTED utterance stays mirror-only and does NOT lift the freeze —
    neither does its PAIRED ('speech', {}) event (production pairs one speech event with
    EVERY partial, so resume() must refuse the echo-guarded freeze — ISSUE-002); the
    first NON-echo partial (genuinely-new speech) unfreezes so it TYPES and the next
    final COMMITS (PRD h2.5: never a silent output death)."""
    cfg = VoiceTypingConfig()
    cfg.filter.blocklist = ["thank you."]
    d, fb, rec, be = _make_daemon(cfg=cfg)
    d.start()
    d._on_partial("Hello world")
    d.on_final("Hello world.")  # a normal utterance commits fine (sentence terminal: the
    # next utterance's leading capital survives the §4.2quater R1a casing guard)
    d._on_partial("thank you")  # the hallucination's on-screen tail
    with caplog.at_level(logging.WARNING, logger="voice_typing.daemon"):
        d.on_final("thank you.")  # blocklisted -> clean() -> None -> rejected branch
    assert d._stream.frozen is True  # session freeze as-is (byte-identical bookkeeping)
    assert any(
        r.levelno == logging.WARNING and "rejected" in r.message
        for r in caplog.records
    ), "no WARNING logged on streaming rejection"
    assert fb.toasts, "no user-visible cue on rejection"
    assert any("filtered" in t or "hallucin" in t for t in fb.toasts)
    n0 = len(be.typed)
    d._on_partial("ank you")  # stray late partial of the REJECTED utterance
    assert len(be.typed) == n0 and d._stream.frozen is True  # mirror-only, still frozen
    d._touch_speech()  # its PAIRED ('speech', {}) event — every partial fires one
    assert d._stream.frozen is True, (
        "a stray partial's paired speech event must not lift the echo-guarded freeze"
    )
    d._on_partial("The next real sentence")  # first NON-echo partial: genuinely new
    assert d._stream.frozen is False  # the engine lifted at the non-echo partial
    # Case-tolerant: the rejected final folds its unclean tail into the committed
    # context ("Hello world thank you" — no terminal), so §4.2quater R1a lowercases
    # the next fragment's first letter. The BEHAVIOR under test: typing resumed live.
    assert any(
        "the next real sentence" in t.lower() for t in be.typed
    )  # LIVE typing resumed
    d.on_final("The next real sentence")  # and the commit path still works
    assert d._stream.frozen is False
    assert (
        "the next real sentence" in d._stream.committed.lower()
    )  # checkpoint advanced


def test_user_keypress_freeze_survives_paired_speech_events():
    """ISSUE-001 (Rev-2 validation), daemon level, PRODUCTION event order: the host
    reader dispatches ('partial', text) FOLLOWED BY the paired ('speech', {}) for
    every stabilized partial, so the user-keypress freeze (PRD §4.2quater rule 5)
    must survive partial+speech cycles until this utterance's commit+boundary —
    never typing over the user's cursor."""
    d, fb, rec, be = _make_daemon()
    d._cfg.cancel.keypress_action = "freeze"  # legacy freeze path
    d.start()
    d._on_partial("hello wor")
    assert be.typed == ["hello wor"]
    d.note_user_keypress()  # a non-Backspace keypress over the pending tail
    assert d._stream.frozen is True
    d._on_partial("hello world")  # next partial: mirror-only (one cycle)
    d._touch_speech()  # ...and its PAIRED speech event — must NOT lift
    assert d._stream.frozen is True, (
        "the paired speech event lifted the user-keypress freeze (ISSUE-001)"
    )
    d._on_partial("hello world again")  # the cycle after: still mirror-only
    assert be.typed == ["hello wor"], (
        f"the engine typed over the user's edit: {be.typed!r}"
    )


def test_rejected_final_stray_pairs_stay_untyped_in_production_order():
    """ISSUE-002 (Rev-2 validation), daemon level, PRODUCTION event order: stray
    hallucination partials after a rejected final arrive as (partial, speech) PAIRS;
    neither element may lift the echo-guarded session freeze, so the blocklist text
    stays untyped — while a genuinely-new partial still recovers live (BUG-001)."""
    cfg = VoiceTypingConfig()
    cfg.filter.blocklist = ["thank you."]
    d, fb, rec, be = _make_daemon(cfg=cfg)
    d.start()
    d._on_partial("Real words")
    d.on_final("Real words")  # commits + types
    d.on_final("Thank you.")  # blocklist hallucination -> rejected -> freeze + guard
    assert d._stream.frozen is True
    n0 = len(be.typed)
    for _ in range(2):  # two hallucination cycles: (partial, paired speech) each
        d._on_partial("thank you")
        d._touch_speech()
    assert d._stream.frozen is True, "a stray pair lifted the rejected-final freeze"
    assert len(be.typed) == n0, f"stray hallucination text typed: {be.typed[n0:]!r}"
    d._on_partial("The next real sentence")  # genuinely new speech recovers live
    assert d._stream.frozen is False
    assert len(be.typed) > n0, "the next real utterance must stream live (BUG-001)"


def test_on_partial_routes_through_engine_in_streaming_mode():
    """_on_partial goes through the engine: the partial is TYPED and mirrored."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._on_partial("hello wor")
    assert be.typed == ["hello wor"]
    assert fb.partials == ["hello wor"]


def test_on_partial_streaming_false_mirror_only():
    """Rev 1 parity: the raw partial is mirrored verbatim, zero keystrokes."""
    cfg = VoiceTypingConfig()
    cfg.output.streaming = False
    d, fb, rec, be = _make_daemon(cfg=cfg)
    d.start()
    d._on_partial("hello wor")
    assert be.typed == []
    assert fb.partials == ["hello wor"]


def test_on_final_streaming_pushes_context_prompt_to_host():
    """After the commit, _refresh_context_prompt sends the formal rolling context
    (prompt_engine.rolling_context_prompt) to the host's set_prompt seam (P1.M2.T5.S2).
    The pre-built host reports context_prompt=True in its ready device dict — the
    daemon-side gate requires a capability-reporting child."""
    cfg = VoiceTypingConfig()
    host = _PromptRecordingHost(
        cfg, _DaemonFakeFeedback(), daemon.LatencyLog(), None, None, None
    )
    host.device["context_prompt"] = True  # S1's additive ready flag: executor armed
    host.spawn()  # mark the pre-built host alive so _load_host() fast-paths (keeps OUR host)
    d, fb, rec, be = _make_daemon(cfg=cfg, recorder_host=host)
    d.start()
    d._on_partial("First one. sec")
    d.on_final("First one. second")  # commit -> committed "First one. second "
    assert be.typed == ["First one. sec", "ond "]  # space glued to the delta (Rev 3d)
    assert host.prompts == [
        "",
        "second",
    ]  # arm-time clear, then text since the last '.'


def test_refresh_context_prompt_missing_host_seam_is_silent_noop():
    """A host WITHOUT set_prompt (the legacy recorder adapter here) is a silent DEBUG
    no-op — on_final must complete normally."""
    d, fb, rec, be = _make_daemon()  # legacy adapter host: no set_prompt attr
    d.start()
    d.on_final("hello world")  # commit + refresh: must not raise
    assert fb.finals == ["hello world"]
    assert be.typed == ["hello world "]  # glued space (Rev 3d)


def test_arm_and_disarm_reset_the_stream_session():
    """_arm/_disarm call reset_session(): committed/tail clear across sessions and a
    fresh arm re-arms the engine (a fresh arm legitimately unfreezes)."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._on_partial("hello")
    d.on_final("hello world")  # committed "hello world "
    assert d._stream.committed == "hello world "
    d._disarm()  # session over -> strings reset (tail stays typed)
    assert d._stream.committed == "" and d._stream.tail == ""
    d.start()  # fresh arm: the engine types again from scratch
    d._on_partial("Next")
    assert be.typed[-1] == "Next"  # fresh session start: case preserved, typed anew


# --- P1.M1.T2.S4: seed handoff — the §4.8.1 seed is recognition-only conditioning that is
# --- replaced EXACTLY ONCE, on the first ACCEPTED final, by THIS session's accepted-finals
# --- rolling context (never a skip, never the seed); rejected finals never consume it.
# --- Most tests set _seed_handoff_pending directly after d.start() (the fenced seam's hook
# --- is exercised by test_fenced_seed_arm_marks_handoff_pending, which reuses S3's
# --- _PrimeableFakeHost/_primeable_factory/_PrimeResult defined later in this file —
# --- module scope resolves at call time). Push-count note: on the handoff final BOTH the
# --- handoff AND the pre-existing _refresh_context_prompt fire; the refresh sources from
# --- the SAME accumulator, so the two pushes carry identical text.


def _seeded(cfg=None, *, context_prompt=True):
    """Started daemon on a _PromptRecordingHost with a seed marked resident.

    Mirrors the T6.S2 idiom (test_on_final_streaming_pushes_context_prompt_to_host), then
    sets _seed_handoff_pending AFTER d.start() — the fenced seam sets it beside _seed_active
    on an applied prime; driving the flag directly keeps these tests focused on the handoff
    semantics (the seam wiring has its own test below). Returns (d, fb, rec, be, host).
    """
    cfg = cfg if cfg is not None else VoiceTypingConfig()
    cfg.asr.context_prompt = context_prompt
    host = _PromptRecordingHost(
        cfg, _DaemonFakeFeedback(), daemon.LatencyLog(), None, None, None
    )
    host.device["context_prompt"] = True  # the child's ready payload: prompt lane armed
    host.spawn()  # alive so _load_host() fast-paths (keeps OUR host)
    d, fb, rec, be = _make_daemon(cfg=cfg, recorder_host=host)
    d.start()
    d._seed_handoff_pending = True  # a confirmed seed is resident (the seam's hook, simulated)
    return d, fb, rec, be, host


def test_seed_handoff_rejected_finals_keep_seed():
    """Rejected finals (blocklist / min_chars) return BEFORE the acceptance point: no
    handoff push, the seed stays pending ("say it again"), the accumulator stays empty."""
    d, fb, rec, be, host = _seeded()
    assert host.prompts == [""]  # arm-time legacy clear only
    d.on_final("thank you.")  # default blocklist -> clean() -> None -> rejected branch
    d.on_final("a")  # below min_chars (2) -> rejected
    assert host.prompts == [""]  # NO push from the handoff
    assert d._seed_handoff_pending is True  # the seed is NOT consumed
    assert d._seed_handoff_done is False
    assert d._session_accepted == []  # rejected finals never enter the accumulator
    assert fb.finals == []


def test_seed_handoff_first_accepted_pushes_session_only_rolling():
    """The FIRST accepted final replaces the seed exactly ONCE with
    rolling_context_prompt(accepted finals) — never the seed, never a skip. The third push
    is the pre-existing _refresh_context_prompt on the same final, sourcing from the SAME
    accumulator (identical text on this final — the handoff made it the refresh source)."""
    d, fb, rec, be, host = _seeded()
    d.on_final("First one. second")
    assert host.prompts == ["", "second", "second"]
    #        arm clear ^  handoff ^  refresh (accumulator source, same text) ^
    assert d._seed_handoff_pending is False
    assert d._seed_handoff_done is True
    assert d._session_accepted == ["First one. second"]  # accepted finals ONLY
    assert fb.finals == ["First one. second"]


def test_seed_handoff_is_once_then_refresh_uses_accumulator():
    """After the one-time handoff, later commits refresh from the accumulator ONLY: a
    GHOST tail poked into StreamingOutput.committed (the unaccepted-frozen-tail shape)
    must not leak into the prompt."""
    d, fb, rec, be, host = _seeded()
    d.on_final("First one. second")  # handoff + refresh (both "second")
    d._stream._committed = "GHOST tail "  # poison the display-engine mirror
    d.on_final("Third one")  # handoff is ONCE: this final only refreshes
    # rolling("First one. second Third one") -> text since the last '.' — accumulator
    # sourced, NOT the GHOST tail and NOT stream.committed.
    assert host.prompts == ["", "second", "second", "second Third one"]
    assert not any("GHOST" in p for p in host.prompts)
    assert d._session_accepted == ["First one. second", "Third one"]


def test_seed_handoff_with_rolling_disabled_clears_seed():
    """Config-off STILL replaces (skipping is the whole-session seed leak this task
    closes): the replacement is a known-EMPTY prompt push. The arm-time clear is
    config-gated, so the handoff's '' is the FIRST and ONLY push."""
    d, fb, rec, be, host = _seeded(context_prompt=False)
    assert host.prompts == []  # config-off: the arm-time clear does not push either
    d.on_final("First one. second")
    assert host.prompts == [""]  # exactly one push, and it is the known-empty prompt
    assert d._seed_handoff_pending is False and d._seed_handoff_done is True


def test_seed_handoff_runs_before_typing_failure():
    """The handoff precedes typing/commit: a raising backend cannot skip it (the engine's
    fail-safe freeze swallows the type error; record + refresh still run)."""
    d, fb, rec, be, host = _seeded()

    def _boom(payload):
        raise RuntimeError("backend exploded")

    be.type_text = _boom  # shared backend instance: the engine's commit raises inside
    d.on_final("First one. second")
    assert d._seed_handoff_pending is False and d._seed_handoff_done is True
    assert host.prompts[-1] == "second"  # the handoff push still happened
    assert fb.finals == ["First one. second"]  # record still happened


def test_seed_handoff_rev1_mode_uses_accumulator():
    """Rev 1 hatch (output.streaming=False): the same handoff semantics; the refresh
    sources from the accumulator (the Rev 1 committed mirror is bypassed for prompts)."""
    cfg = VoiceTypingConfig()
    cfg.output.streaming = False
    d, fb, rec, be, host = _seeded(cfg)
    d.on_final("First one. second")
    assert be.typed == ["First one. second "]  # Rev 1 hatch keystroke-identical
    assert host.prompts == ["", "second", "second"]  # arm clear, handoff, refresh
    assert d._seed_handoff_done is True


def test_seed_handoff_missing_set_prompt_seam_is_silent():
    """No set_prompt seam (plain _FakeHost): the handoff must not raise; the flags still
    advance (the replacement degrades to a harmless no-op on a seam-less host)."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._seed_handoff_pending = True
    d.on_final("hello world")  # must not raise
    assert d._seed_handoff_pending is False
    assert d._seed_handoff_done is True
    assert fb.finals == ["hello world"]


def test_seed_handoff_does_not_touch_status_feedback_recovery():
    """Privacy surfaces: the status context_prompt label is identical to a non-seeded
    run; feedback finals and the SessionRecovery draft hold ONLY dictated finals."""
    d, fb, rec, be, host = _seeded()
    d.on_final("First one. second")
    control, *_ = _seeded()  # identical construction, no final driven
    assert d.status_snapshot()["context_prompt"] == (
        control.status_snapshot()["context_prompt"]
    )
    assert fb.finals == ["First one. second"]
    assert d._session_recovery._draft_finals == ["First one. second"]
    assert d._session_accepted == ["First one. second"]


def test_seed_handoff_no_text_in_logs(caplog):
    """Log privacy: the handoff logs a WORD COUNT only — never the seed marker (and it
    never adds a text-bearing line beyond the pre-existing latency contract)."""
    d, fb, rec, be, host = _seeded()
    d._session_accepted = ["SEEDMARK forced sentence"]  # poison the accumulator
    with caplog.at_level(logging.DEBUG, logger="voice_typing.daemon"):
        d.on_final("Hello there.")  # accepted; handoff text rolls to "" (ends a sentence)
    assert "SEEDMARK" not in caplog.text
    assert not any("SEEDMARK" in p for p in host.prompts)  # never reaches the child lane here
    assert any("seed handed off" in r.getMessage() for r in caplog.records)


def test_seed_handoff_resets_next_session():
    """A fresh arm resets the per-session handoff state (accumulator + done); pending is
    the fenced seam's and is deliberately NOT reset in _arm."""
    d, fb, rec, be, host = _seeded()
    d.on_final("First one. second")  # handoff done
    assert d._seed_handoff_done is True and d._session_accepted
    d.start()  # fresh arm (the recording host has no prime channel: legacy re-arm path)
    assert d._session_accepted == []
    assert d._seed_handoff_done is False


def test_fenced_seed_arm_marks_handoff_pending():
    """S3 seam integration: an APPLIED seed arm sets _seed_handoff_pending beside
    _seed_active (BEFORE the _arm body runs — it survives the arm's resets); a plain arm
    on a fresh daemon leaves it False. Reuses S3's _PrimeableFakeHost +
    _primeable_factory + _PrimeResult (defined later in this file)."""
    host_box = {}

    def _script(h):
        host_box["h"] = h

    d, fb = _make_lazy_daemon(host_factory=_primeable_factory(_script))
    d.start()  # plain arm on a seedless daemon: the fence skips priming entirely
    h = host_box["h"]
    assert d._seed_handoff_pending is False
    assert d._seed_handoff_done is False
    assert h.prime_calls == []  # plain arm + channel + no prior seed -> no prime call
    d._disarm()
    outcome = d.start_with_seed("Editor pre-caret text")  # fenced seeded arm (applied)
    assert outcome.ok is True and outcome.reason == "seed-applied"
    assert outcome.context_seeded is True
    assert d._seed_active is True
    assert d._seed_handoff_pending is True  # awaits the first accepted final
    assert d._seed_handoff_done is False  # the arm reset it; pending survived (set BEFORE _arm)
    assert h.prompts == []  # a primed arm pushes NO legacy clear (the seed IS the prompt)
    assert h.prime_calls[-1][0] == "Editor pre-caret text"  # exactly one confirmed prime


# --- P1.M2.T6.S3: user-keypress seam + stranded-tail freeze wiring (PRD rules 4/5) ---


class _FakeKeypressStream(_FakeStream):
    """_FakeStream + the T6.S3 note_user_keypress seam (counts calls)."""

    def __init__(self, tail_len: int = 0) -> None:
        super().__init__(tail_len)
        self.keypress_notes = 0

    def note_user_keypress(self) -> None:
        self.keypress_notes += 1


def test_note_user_keypress_forwards_to_stream_while_listening():
    """Armed: the seam forwards to the engine's note_user_keypress (T7.S2's future call)."""
    d, fb = _make_cancel_daemon()
    d._cfg.cancel.keypress_action = "freeze"  # legacy freeze path (default: disarm, 2026-10)
    d._stream = _FakeKeypressStream(tail_len=8)
    d.note_user_keypress()
    assert d._stream.keypress_notes == 1


def test_note_user_keypress_disarmed_is_noop():
    """Disarmed: the _listening gate drops the note BEFORE touching the engine — a
    keypress while idle must never freeze engine state."""
    d, fb = _make_cancel_daemon()
    d._stream = _FakeKeypressStream(tail_len=8)
    d._listening.clear()
    d.note_user_keypress()
    assert d._stream.keypress_notes == 0


def test_note_user_keypress_without_stream_is_noop():
    """Defensive getattr seam style (_pending_tail_len): a missing stream must not raise."""
    d, fb = _make_cancel_daemon()
    d._cfg.cancel.keypress_action = "freeze"  # legacy freeze path
    del d._stream
    d.note_user_keypress()  # must not raise


def test_on_final_user_keypress_frozen_commit_absorbs_then_unfreezes():
    """End-to-end S3 sequence on the real engine: a keypress mid-utterance freezes the
    tail PER-UTTERANCE; the final's commit absorbs it with zero further keystrokes;
    the daemon's post-commit reset_boundary() lifts the freeze; the NEXT utterance
    streams normally."""
    d, fb, rec, be = _make_daemon()
    d._cfg.cancel.keypress_action = "freeze"  # legacy freeze path
    d.start()
    d._on_partial("hello wor")
    d.note_user_keypress()
    assert d._stream.frozen is True
    d.on_final("hello world")
    # Frozen-absorb (Rev 3c): ZERO further keystrokes — no separator spawn; the space
    # is carried lazily (committed still gains it: screen-truth accounting).
    assert be.typed == ["hello wor"]
    assert d._stream.committed == "hello wor"  # the post-commit boundary rstrips; the separator lives in the pending flag
    assert d._stream.frozen is False  # lifted at the boundary, after the commit
    d._on_partial("next")
    assert be.typed == ["hello wor", " next"]  # the next utterance types; separator glued


def test_drain_timeout_freezes_pending_tail_session_class():
    """PRD rule 4: the drain watchdog's abort kills the in-flight final — a typed tail
    can never be committed, so it freezes SESSION-class before the abort (a late
    partial mirrors, a racing final absorbs; nothing is ever rewound)."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._touch_speech()
    d._on_partial("hello wor")  # typed tail pending
    d._text_in_flight.set()
    d._begin_drain()
    d._drain_timeout()  # simulate the watchdog firing (final never came)
    assert rec.aborts == 1  # the watchdog still aborts (unchanged behavior)
    assert d._stream.frozen is True and d._stream.frozen_session is True
    assert be.typed == ["hello wor"]  # frozen as-is: nothing rewound or retyped


def test_drain_timeout_without_pending_tail_does_not_freeze():
    """No tail pending: the watchdog aborts exactly as before and the engine stays
    unfrozen (nothing on screen to strand)."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._touch_speech()
    d._text_in_flight.set()
    d._begin_drain()
    d._drain_timeout()
    assert rec.aborts == 1
    assert d._stream.frozen is False


def test_freeze_stranded_tail_gates():
    """_freeze_stranded_tail no-ops when streaming is off, when disarmed, and when no
    tail is pending; freezes session-class when all gates pass."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._on_partial("hello wor")
    d._freeze_stranded_tail("test")
    assert d._stream.frozen is True and d._stream.frozen_session is True
    d._stream.reset_session()
    # Gate 1: no pending tail -> no-op.
    d._freeze_stranded_tail("test")
    assert d._stream.frozen is False
    # Gate 2: disarmed -> no-op (the _listening gate inside _pending_tail_len).
    d._on_partial("tail again")
    d._listening.clear()
    d._freeze_stranded_tail("test")
    assert d._stream.frozen is False
    d._listening.set()
    # Gate 3: streaming disabled -> no-op.
    d._cfg.output.streaming = False
    d._freeze_stranded_tail("test")
    assert d._stream.frozen is False


def test_child_death_branch_freezes_pending_tail_before_handle_dead_host():
    """PRD rule 4: a recorder-host death mid-utterance strands the typed tail — frozen
    SESSION-class BEFORE _handle_dead_host() clears the listening gate; the tail then
    stays on screen across the state transition and NO keystrokes are ever sent for it
    (reset_session at the next arm sends no backspaces)."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._on_partial("hello wor")
    # The run-loop liveness branch, executed verbatim (run() holds no lock here):
    d._freeze_stranded_tail("recorder-host child died: stranded tail")
    d._handle_dead_host()
    assert d._listening.is_set() is False  # _handle_dead_host ran (gate cleared)
    assert d._stream.frozen is True and d._stream.frozen_session is True
    assert be.typed == ["hello wor"]  # zero keystrokes for the stranded tail
    d._disarm()  # the next disarm/arm cycle: engine strings reset, still no keystrokes
    assert be.typed == ["hello wor"]

# ===========================================================================
# P1.M1.T4.S1 — _on_partial listening gate (BUG-004): stale post-disarm partials
# (on_final gates its first line (the race guard); _on_partial did NOT — a partial
#  already in the IPC queue when the user toggles off typed AFTER the disarm. The
#  gate also stops the state.json partial mirror + the latency count while off.)
# ===========================================================================
def test_on_partial_gated_on_listening_stale_partial_after_stop_types_nothing():
    """A stray post-disarm partial neither types nor counts into latency (BUG-004).

    Daemon-level repro (PRD h2.2/h3.3): arm, a partial types through the engine; stop()
    clears the listening flag; a partial already computed/in the IPC queue arrives AFTER
    the disarm — it must NOT reach the backend (case-preserved fresh-session text was
    typed into the focused window before the gate) and must NOT reach the latency log.
    Mirrors on_final's first-line race guard (daemon.py on_final GATE).
    Side effect (intended, mirrors on_final): while toggled off the Feedback/state.json
    partial mirror also stays quiet — the mirror lives inside _stream.on_partial.
    """
    d, _fb, _rec, be = _make_daemon()
    d.start()
    assert d.is_listening() is True
    d._on_partial("hello there")            # armed: routed through the engine
    assert "hello there" in "".join(be.typed)
    d.stop()
    assert d.is_listening() is False
    before = list(be.typed)
    d._on_partial("stray words")            # stale partial AFTER the disarm
    assert be.typed == before, f"stale partial typed while toggled off: {be.typed!r}"


# ===========================================================================
# LOST-SENTINEL SELF-HEAL (Backspace stuck-suppression bug): a cancel whose
# marked sentinel never arrived (it landed while the recorder-host child sat
# BETWEEN text() cycles and was wiped by the fresh-marker clears — now fixed
# at the source in recorder_host) used to latch _cancel_suppress_final
# FOREVER: every later final was silently dropped (no commit, no
# reset_boundary), the streaming tail accumulated across utterances, and
# everything dictated after the Backspace kept rewinding to the edit point.
# The timeout bound is the daemon-side backstop.
# ===========================================================================


def test_lost_sentinel_self_heals_after_timeout():
    """Past _CANCEL_SUPPRESS_TIMEOUT_S with no marked sentinel, on_final force-closes the
    suppression window and PROCESSES the final (it cannot belong to the cancelled utterance —
    its audio was discarded at cancel time). Inside the bound the drop behavior is unchanged.
    """
    import time as _time

    d, fb = _make_cancel_daemon()
    be = d._backend
    d.cancel()  # latches the window + stamps _cancel_suppress_since
    assert d._cancel_suppress_final is True
    assert d._cancel_suppress_since is not None
    d.on_final("racing tail")  # immediate: inside the window -> DROPPED (unchanged)
    assert be.typed == [] and fb.finals == []
    # Age the stamp past the bound (poked directly — the same style
    # test_arm_clears_stale_cancel_suppression uses for the flag itself).
    d._cancel_suppress_since = _time.monotonic() - (
        daemon._CANCEL_SUPPRESS_TIMEOUT_S + 1.0
    )
    d._touch_speech()  # live flow: a partial precedes the final, lifting the drop-freeze
    d.on_final("fresh sentence")  # self-heal: processed like a normal final
    assert d._cancel_suppress_final is False and d._cancel_suppress_since is None
    assert be.typed == ["fresh sentence "]  # glued space (Rev 3d)
    assert fb.finals == ["fresh sentence"]


def test_sentinel_consume_clears_suppress_since():
    """The healthy path: the marked sentinel closes the window AND clears the self-heal stamp,
    so no later final can be mistaken for a lost-sentinel recovery."""
    d, fb = _make_cancel_daemon()
    host = d._host
    d.cancel()
    host.mark_cancel_sentinel()
    d.on_final("")  # sentinel consumed -> window closed, stamp cleared
    assert d._cancel_suppress_final is False
    assert d._cancel_suppress_since is None
    d._touch_speech()  # live flow: a partial precedes the final, lifting the drop-freeze
    d.on_final("next sentence")  # normal processing resumes immediately
    assert d._backend.typed == ["next sentence "]  # glued space (Rev 3d)
    assert fb.finals == ["next sentence"]


def test_fresh_arm_clears_suppress_since():
    """_arm() resets the self-heal stamp with the flag (a stale stamp from a pre-toggle cancel
    must not age an UNLATCHED window into a bogus self-heal log line)."""
    import time as _time

    d, _fb = _make_cancel_daemon()
    d._cancel_suppress_final = True  # simulate the lost-sentinel residue
    d._cancel_suppress_since = _time.monotonic() - 100.0
    d.start()  # _arm() under the lock
    assert d._cancel_suppress_final is False
    assert d._cancel_suppress_since is None


# ===========================================================================
# P1.M1.T4.S1 — suppression-window re-latch chain bound (D3.3)
# (every Backspace press re-latches + re-stamps the suppression window, so a
#  cancel -> re-speak -> cancel loop chained it open indefinitely when the
#  sentinel was lost — each re-said sentence's final dropped, no bound firing.
#  The bound: a cap on CONSECUTIVE dropped finals since the last HEALTHY close;
#  a re-press re-stamp does NOT restore the budget. See daemon.py on_final.)
# ===========================================================================
def test_cancel_suppression_drop_cap_force_closes_window_and_processes_final():
    """D3.3: with the sentinel lost, at most _CANCEL_SUPPRESS_MAX_DROPS consecutive finals
    are dropped; the next one force-closes the window (WARNING) and is PROCESSED — the
    silent 'missing sections' chain terminates."""
    d, fb = _make_cancel_daemon(); be = d._backend
    d.cancel()                      # latch; sentinel will be LOST
    d.on_final("first")             # drop 1
    d.on_final("second")            # drop 2
    assert be.typed == [] and fb.finals == []
    d.on_final("third")             # drop 3 == cap -> force-close + process
    assert d._cancel_suppress_final is False and d._cancel_suppress_drops == 0
    assert "third" in "".join(x for x in be.typed if isinstance(x, str))
    assert fb.finals == ["third"]

def test_cancel_suppression_repress_restamp_does_not_reset_drop_counter():
    """The CHAIN bound (the incident shape, minimal): a re-press re-stamps the window but
    does NOT restore the drop budget — only a healthy close does. press->drop->press->drop->
    third final processed."""
    d, fb = _make_cancel_daemon(); be = d._backend
    d.cancel(); d.on_final("one")           # drop 1
    d.cancel()                              # re-latch + re-stamp (counter SURVIVES)
    d.on_final("two")                       # drop 2
    assert be.typed == []
    d.on_final("three")                     # cap -> processed
    assert d._cancel_suppress_final is False
    assert "three" in "".join(x for x in be.typed if isinstance(x, str))

def test_cancel_suppression_drop_counter_resets_on_sentinel_close():
    """A healthy sentinel close restores the full drop budget (a subsequent lost-sentinel
    window starts from 0)."""
    d, _fb = _make_cancel_daemon(); host = d._host
    d.cancel(); d.on_final("one"); d.on_final("two")   # drops 1-2, sentinel lost
    assert d._cancel_suppress_drops == 2
    d.cancel(); host.mark_cancel_sentinel(); d.on_final("")  # healthy close
    assert d._cancel_suppress_final is False
    assert d._cancel_suppress_drops == 0


# ===========================================================================
# P1.M1.T4.S2 — D3.3 incident replay (the 2026-11-12..18 "dropped finals 4×"
# session): every Backspace re-latches AND re-stamps the cancel-suppression
# window (daemon.py cancel(): "refreshed per press"), so each re-said
# sentence's final lands <5 s after ITS OWN press — inside the timeout bound —
# and was dropped, chaining the window open indefinitely (4 missing sections
# in one session, with both 4640041 backstops live). P1.M1.T4.S1 bounds the
# chain: at most _CANCEL_SUPPRESS_MAX_DROPS (3) consecutive dropped finals
# since the last healthy close; a re-press re-stamp does NOT restore the
# budget. This replay pins the incident GREEN: the chain TERMINATES (the 3rd
# re-said final is force-closed and typed + recorded) and the boundary-reset
# invariant (every dropped final resets the utterance boundary — PRD
# §4.2quater) holds on every drop. Style: test_lost_sentinel_self_heals_
# after_timeout (:5142) — mock host, no CUDA, sentinel deliberately LOST.
# ===========================================================================
def test_incident_replay_chained_cancel_respeak_terminates_at_drop_cap():
    """D3.3 regression: arm → partial (tail pending) → Backspace → sentinel LOST →
    re-speak → final <5 s DROPPED → Backspace re-latch → ... — the exact PART D
    7-step sequence. Asserts: (1) finals 1-2 silently dropped with the window
    still latched and the boundary reset on each drop; (2) the 3rd consecutive
    dropped final hits the T4.S1 cap — window force-closed, final typed +
    recorded; (3) the per-press re-stamp fires (stamp strictly increases) while
    the drop budget does NOT reset; (4) full recovery on the next utterance
    (the incident's 4th drop is unreachable).
    """
    d, fb = _make_cancel_daemon()
    be = d._backend
    host = d._host

    # Step 1 — armed, text() in flight (harness sets _text_in_flight), tail pending.
    d._touch_speech()
    d._on_partial("bad fragment")
    assert "bad fragment" in "".join(x for x in be.typed if isinstance(x, str))

    # --- press #1: latch + stamp S1; the physical keystroke compensates the tail ---
    d.cancel()
    assert d.is_listening() is True          # cancel never disarms
    assert d._cancel_suppress_final is True
    stamp1 = d._cancel_suppress_since
    assert stamp1 is not None
    assert host.cancel_calls == 1
    assert any(isinstance(t, tuple) and t[0] == "bs" for t in be.typed)
    # sentinel LOST (PART D step 3): mark_cancel_sentinel() deliberately NEVER called.
    # Re-speak: speech event lifts engine suppression + the drop-freeze; partial types.
    d._touch_speech()
    d._on_partial("re-said one")
    assert d._stream.pending_tail_len() > 0   # tail grew — the invariant has teeth
    d.on_final("sentence one")                # <5 s after S1 -> DROP 1
    assert d._cancel_suppress_final is True   # still latched, within bound
    assert d._cancel_suppress_drops == 1
    assert fb.finals == [] and "sentence one" not in "".join(
        x for x in be.typed if isinstance(x, str)
    )
    assert d._stream.pending_tail_len() == 0  # boundary reset on EVERY drop

    # --- press #2: re-latch + RE-STAMP (the defect's fuel); budget NOT restored ---
    d.cancel()
    stamp2 = d._cancel_suppress_since
    assert stamp2 is not None and stamp2 > stamp1      # per-press re-stamp pinned
    assert d._cancel_suppress_drops == 1               # budget SURVIVES the re-press
    assert host.cancel_calls == 2
    d._touch_speech()
    d._on_partial("re-said two")
    assert d._stream.pending_tail_len() > 0
    d.on_final("sentence two")                # <5 s after S2 -> DROP 2
    assert d._cancel_suppress_final is True
    assert d._cancel_suppress_drops == 2
    assert fb.finals == [] and "sentence two" not in "".join(
        x for x in be.typed if isinstance(x, str)
    )
    assert d._stream.pending_tail_len() == 0

    # --- press #3: the chain TERMINATES at the cap — final 3 processed ---
    # LANDED SHAPE (daemon.py drop path, P1.M1.T4.S1): a PENDING tail at the cap
    # force-close would freeze the engine (drop path: freeze(session=True) runs
    # before the cap check) and the engine's frozen commit absorbs WITHOUT
    # keystrokes — "the force-closed final could never type" (daemon.py comment).
    # So the re-speak's speech event lifts the previous drop's freeze, but the
    # final lands with NO pending tail (the same shape as T4.S1's own cap test):
    # the force-closed commit then TYPES + RECORDS. The boundary-reset invariant
    # is asserted non-vacuously on the two real silent drops above; here the
    # landed design deliberately skips the freeze ("with no tail there is
    # nothing to absorb") — the tail is still 0 after the final.
    d.cancel()
    stamp3 = d._cancel_suppress_since
    assert stamp3 is not None and stamp3 > stamp2
    assert d._cancel_suppress_drops == 2
    assert host.cancel_calls == 3
    d._touch_speech()                          # re-speak begins: lifts the drop-freeze
    d.on_final("sentence three")              # 3rd consecutive drop == cap
    assert d._cancel_suppress_final is False  # force-closed
    assert d._cancel_suppress_since is None
    assert d._cancel_suppress_drops == 0      # healthy close restores the budget
    assert fb.finals == ["sentence three"]
    assert "sentence three" in "".join(x for x in be.typed if isinstance(x, str))
    assert d._stream.pending_tail_len() == 0

    # --- recovery: the would-be 4th incident utterance, NO press -> normal ---
    d._touch_speech()
    d._on_partial("kept speaking")
    d.on_final("sentence four")
    assert d._cancel_suppress_final is False and d._cancel_suppress_drops == 0
    assert fb.finals == ["sentence three", "sentence four"]
    assert "sentence four" in "".join(x for x in be.typed if isinstance(x, str))
    assert d.is_listening() is True


# ---------------------------------------------------------------------------
# Per-session output mode (2026-11-27): block vs stream is chosen by the ARM command
# (start-block / start-stream / toggle-*), not frozen in the config. Same daemon, same
# models; the config stays the default for plain start/toggle.
# ---------------------------------------------------------------------------


def test_start_block_arms_a_block_session_on_a_streaming_config():
    """`start(streaming=False)` (= start-block): the config says streaming, THIS session is
    block — partials still mirror to feedback but type nothing; the final is typed ONCE
    directly, the engine checkpoint never advances, status reports output_mode=block."""
    d, fb, rec, be = _make_daemon()  # hermetic cfg: streaming=True
    d.start(streaming=False)
    assert d.status_snapshot()["output_mode"] == "block"
    assert d._stream._streaming is False  # the engine agrees from the first partial on
    d._on_partial("hello wor")
    assert be.typed == []  # nothing on screen while speaking
    assert fb.partials == ["hello wor"]  # still mirrored for state.json / voicectl status
    d.on_final("hello world")
    assert be.typed == ["hello world "]  # the whole final, once (byte-identical Rev 1)
    assert d._stream.committed == ""  # engine checkpoint untouched in block mode


def test_plain_toggle_follows_the_configured_default_after_a_block_session():
    """The mode is per SESSION: a block arm, then a plain re-arm, is back to the config
    default (streaming) — and the engine was switched back with it."""
    d, fb, rec, be = _make_daemon()
    d.toggle(streaming=False)
    assert d._streaming_now() is False
    d.toggle()  # disarm (the arm-side argument is irrelevant on the disarm side)
    d.toggle()  # plain arm -> configured default
    assert d._streaming_now() is True and d._stream._streaming is True
    assert d.status_snapshot()["output_mode"] == "stream"
    d._on_partial("live part")
    assert be.typed == ["live part"]  # streaming again


def test_dispatch_block_and_stream_commands_pick_the_session_mode():
    """Socket surface: toggle-block/start-block arm in block, *-stream in stream, the plain
    commands keep the config default; every arm response carries output_mode."""
    d, _fb, _rec, _be = _make_daemon()
    srv = daemon.ControlServer(d)
    resp = srv._dispatch(json.dumps({"cmd": "toggle-block"}))
    assert resp["ok"] is True and resp["listening"] is True
    assert resp["output_mode"] == "block" and d._streaming_now() is False
    srv._dispatch(json.dumps({"cmd": "stop"}))
    resp = srv._dispatch(json.dumps({"cmd": "start-stream"}))
    assert resp["output_mode"] == "stream" and d._streaming_now() is True
    srv._dispatch(json.dumps({"cmd": "stop"}))
    resp = srv._dispatch(json.dumps({"cmd": "start"}))
    assert resp["output_mode"] == "stream"  # config default (hermetic cfg streams)
    srv._dispatch(json.dumps({"cmd": "stop"}))
    resp = srv._dispatch(json.dumps({"cmd": "toggle-stream"}))
    assert resp["output_mode"] == "stream"
    assert srv._dispatch(json.dumps({"cmd": "start-lite"})) == {
        "ok": False,
        "error": "unknown command: 'start-lite'",
    }


def test_stream_to_block_rearm_leaves_the_typed_tail_alone():
    """Switching stream -> block between sessions: the typed streaming tail is folded into
    the engine checkpoint with ZERO keystrokes (reset_session), and the block session's
    direct-typed final lands after it without the engine revising anything."""
    d, fb, rec, be = _make_daemon()
    d.start()
    d._on_partial("streamed words")
    assert be.typed == ["streamed words"]
    d.stop()
    d.start(streaming=False)
    assert be.typed == ["streamed words"]  # no rewind at the seam
    assert d._stream.tail == "" and d._stream.committed == "streamed words"
    d._on_partial("ignored partial")
    d.on_final("blocked sentence")
    assert be.typed == ["streamed words", "blocked sentence "]  # no ("bs", n) entries


# ===========================================================================
# P1.M1.T2.S3 — fenced start: capture gated on current priming (D3.1 mandate,
# system_context.md "Confirmed seed before capture"). The seam (_start_fenced)
# reserves the arm under _lock, runs load + the confirmed prime_prompt OUTSIDE
# it, and ATOMICALLY revalidates under _lock before the mic opens: a seed arm
# captures only on 'applied'; a plain arm after a seeded session captures only
# after a CONFIRMED clear (unconfirmable -> host isolated, never reused blind);
# the legacy no-channel path is byte-identical to the pre-seam sequence. A
# stop/shutdown/drain/newer reservation/dead host between prime and commit
# aborts the commit — stale results are harmless. Counts-only assertions; the
# fake mirrors S2's PrimeResult by attribute (never text in outcomes).
# ===========================================================================


class _PrimeResult:
    """Duck-typed recorder_host.PrimeResult (S2's contract), consumed by attribute."""

    def __init__(self, state, tokens, lanes, generation, reason):
        self.state = state
        self.tokens = tokens
        self.lanes = lanes
        self.generation = generation
        self.reason = reason


class _PrimeableFakeHost(_FakeHost):
    """_FakeHost + a scripted confirmed-prime seam (P1.M1.T2.S3).

    prime_prompt records every (text, timeout) call; an optional Event gate parks the caller
    (a delayed ACK / in-flight prime); prime_raise simulates a host violating S2's never-raise
    contract; prime_results scripts per-text outcomes (default: applied for a seed, clear for
    None). The gate HONORS the timeout kwarg (like the real host): a wait that times out returns
    the unconfirmed result instead of parking forever. device carries 'context_prompt': True so
    _load_host's ready-evidence gate sees the capability (like the real PromptedExecutor child).
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.prime_calls: list = []
        self.prime_gate = None  # threading.Event | None
        self.prime_raise = None
        self.prime_results = {}  # keyed by text (a seed string, or None for the clear)
        self.prompts: list = []  # set_prompt recording (the legacy clear must NOT fire here)
        self.device = {
            **self.device,
            "context_prompt": True,  # ready evidence: the confirmed channel is up
        }

    def set_prompt(self, text):
        self.prompts.append(text)

    def prime_prompt(self, text, *, timeout=5.0):
        self.prime_calls.append((text, timeout))
        if self.prime_gate is not None and not self.prime_gate.wait(timeout=timeout):
            return _PrimeResult("unconfirmed", None, 0, 1, "timeout")
        if self.prime_raise is not None:
            raise self.prime_raise
        res = self.prime_results.get(text)
        if res is None:
            res = _PrimeResult(
                state="applied" if text else "clear",
                tokens=7 if text else None,
                lanes=1 if text else 0,  # 0 lanes = KNOWN clear (S2 "no-lane")
                generation=1,
                reason="ok",
            )
        return res


def _primeable_factory(script=None):
    """host_factory returning a _PrimeableFakeHost, optionally scripted before the daemon sees it."""

    def _factory(cfg, feedback, latency, on_final, on_partial, on_speech, **kw):
        host = _PrimeableFakeHost(cfg, feedback, latency, on_final, on_partial, on_speech, **kw)
        if script is not None:
            script(host)
        return host

    return _factory


def test_seed_arm_cold_order_load_prime_then_mic():
    """COLD seed arm: load-complete -> prime_prompt(seed) -> set_microphone(True); NO set_prompt
    between prime and capture; ArmOutcome is ok/seed-applied/context_seeded=True/tokens — no text."""
    host_box = {}

    def _script(h):
        host_box["h"] = h

    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory(_script))
    out = d.start_with_seed("the quick brown fox")
    h = host_box["h"]
    assert out.ok is True and out.context_seeded is True and out.tokens == 7
    assert out.reason == "seed-applied"
    assert h.prime_calls == [("the quick brown fox", pytest.approx(5.0, abs=1.0))]  # load → prime
    assert h.recorder.mic == [True]  # capture opened AFTER the prime (single arm)
    assert h.prompts == []  # no legacy clear anywhere near a seeded arm
    assert d.is_listening() is True and d._seed_active is True
    assert "the quick brown fox" not in repr(out)  # ArmOutcome is text-free


def test_seed_arm_warm_reprime_no_clear_between_prime_and_mic():
    """WARM seed arm: plain start first (no prior seed -> NO prime call), disarm, then a seed arm
    re-primes the RESIDENT child (no reload) and only then opens the mic."""
    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory())
    d.start()
    assert d._host.prime_calls == []  # plain, no prior seed: nothing to confirm (legacy-free skip)
    d.stop()
    assert _wait_for(lambda: not d.is_listening(), 2.0)
    out = d.start_with_seed("seed text")
    h = d._host
    assert out.ok is True and out.context_seeded is True and out.reason == "seed-applied"
    assert h.prime_calls[-1][0] == "seed text"  # re-prime on the resident child
    assert h.recorder.mic[-1] is True  # capture AFTER the prime
    assert h.prompts == []  # a seeded arm never clears
    assert h.stop_calls == 0  # warm: no reload


def test_plain_arm_after_seed_confirms_clear_before_mic():
    """Plain arm after a seeded session must NOT inherit the seed: a CONFIRMED clear
    (prime_prompt(None) -> clear) precedes capture; _seed_active flips False."""
    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory())
    d.start_with_seed("seed text")
    assert d._seed_active is True
    d.stop()
    assert _wait_for(lambda: not d.is_listening(), 2.0)
    d.start()  # PLAIN arm — must not inherit
    h = d._host
    assert h.prime_calls[-1][0] is None  # CONFIRMED clear (prime_prompt(None))
    assert h.recorder.mic[-1] is True  # then capture
    assert d._seed_active is False and d.is_listening() is True


def test_plain_arm_unconfirmable_clear_isolates_host():
    """Plain arm with an UNCONFIRMABLE clear (unknown prompt in a resident child): the host is
    ISOLATED (dropped + bounded teardown, phase 'unloaded') — never captured, never reused blind."""
    def _script(h):
        h.prime_results[None] = _PrimeResult("unconfirmed", None, 1, 1, "executor-error")

    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory(_script))
    d.start_with_seed("seed text")
    d.stop()
    assert _wait_for(lambda: not d.is_listening(), 2.0)
    d.start()  # plain arm; the clear comes back unconfirmed
    assert d.is_listening() is False  # NO capture
    assert d._host is None and d._models_loaded is False  # host ISOLATED
    assert d._seed_active is False
    assert fb_phase(d) == "unloaded"
    assert "prompt-unconfirmed" in (d._load_error or "")


def fb_phase(d):
    """The phase string from the daemon's feedback mirror (test helper for the S3 section)."""
    return d._feedback.phases[-1]


def test_seed_arm_unconfirmed_fails_closed_no_capture():
    """Seed arm + unconfirmed prime (UNKNOWN prompt state): fail closed — no capture, ok=False,
    context_seeded=None, sanitized reason; the host stays idle-resident."""
    def _script(h):
        h.prime_results["seed text"] = _PrimeResult("unconfirmed", None, 1, 1, "timeout")

    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory(_script))
    out = d.start_with_seed("seed text")
    assert out.ok is False and out.context_seeded is None and out.reason == "seed-unconfirmed"
    assert d._host.recorder.mic == []  # mic NEVER opened
    assert d.is_listening() is False and d._seed_active is False
    assert d._load_error == "context seed unconfirmed"  # sanitized reason for _arm_response


def test_seed_arm_timeout_budget_bounded_no_capture():
    """The prime wait is bounded by the TOTAL start deadline: a gated prime past the budget returns
    unconfirmed within ~budget+slack; the mic never opens; no thread is left parked."""
    def _script(h):
        h.prime_gate = threading.Event()  # never released within the budget

    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory(_script))
    t0 = _time.monotonic()
    out = d.start_with_seed("s", timeout=0.4)  # SHORT total deadline (test seam)
    dt = _time.monotonic() - t0
    assert out.ok is False and out.reason == "seed-unconfirmed" and out.context_seeded is None
    assert dt < 3.0  # bounded by the 0.4 s deadline (+load), not the 5 s default
    assert d._host.recorder.mic == []  # no capture
    assert d.is_listening() is False
    d._host.prime_gate.set()  # release the fake (cleanup)


def test_stop_during_prime_aborts_commit_no_capture():
    """A stop landing between the prime and the commit aborts it: no capture, and the installed
    seed is CONFIRMED-cleaned (prime(None) -> clear) so nothing is left for the next arm."""
    def _script(h):
        h.prime_gate = threading.Event()

    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory(_script))
    t = threading.Thread(target=lambda: d.start_with_seed("s"), daemon=True)
    t.start()
    assert _wait_for(lambda: d._host is not None and len(d._host.prime_calls) == 1, 2.0)  # prime in flight (gated); P1.M4.T3.S2: the arm resolves the vocabulary BEFORE the load, so the host can be None for the first poll — the poll must tolerate it
    d.stop()  # the stop lands while the prime is parked (bumps the disarm marker)
    d._host.prime_gate.set()  # NOW the prime returns applied — too late: the commit is fenced
    t.join(3.0)
    assert not t.is_alive()
    assert d.is_listening() is False  # the fenced arm did NOT capture
    assert d._seed_active is False  # abort cleanup confirmed the clear
    assert d._host is not None and True not in d._host.recorder.mic  # mic never OPENED (stop's mic-off is fine)
    assert d._host.prime_calls[-1][0] is None  # the abort's confirmed-cleanup prime


def test_superseded_arm_stale_result_is_harmless():
    """A superseded arm's late prime result changes nothing: its commit fails revalidation and its
    installed seed is cleaned up (confirmed clear) — the stale arm never captures."""
    def _script(h):
        h.prime_gate = threading.Event()

    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory(_script))
    t = threading.Thread(target=lambda: d.start_with_seed("first"), daemon=True)
    t.start()
    assert _wait_for(lambda: d._host is not None and len(d._host.prime_calls) == 1, 2.0)  # P1.M4.T3.S2: None-tolerant poll (vocab resolves before the load)
    d._arm_seq += 1  # simulate the newer reservation superseding the in-flight arm
    d._host.prime_gate.set()  # the FIRST arm's prime returns applied AFTER it went stale
    t.join(3.0)
    assert not t.is_alive()
    assert d.is_listening() is False  # the stale arm did NOT capture
    assert d._seed_active is False  # and left no seed behind (confirmed cleanup)
    assert d._host.recorder.mic == []


def test_failed_load_makes_no_prime_call():
    """A failed load aborts the seam BEFORE any prime: no prime call, ok=False/load-failed."""
    host_box = {}

    def _script(h):
        host_box["h"] = h
        h.spawn_result = False

    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory(_script))
    out = d.start_with_seed("s")
    assert out.ok is False and out.reason == "load-failed"
    assert d._host is None  # _load_host dropped the half-spawned host
    assert host_box["h"].prime_calls == []  # the seam NEVER primed a dead host
    assert d.is_listening() is False


def test_host_prime_raising_fails_closed():
    """A host violating S2's never-raise contract must not crash the arm: the seam converts the
    raise into an unconfirmed fail-closed outcome (exception TYPE logged, never the text)."""
    def _script(h):
        h.prime_raise = RuntimeError("boom (fake contract violation)")

    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory(_script))
    out = d.start_with_seed("s")
    assert out.ok is False and out.reason == "seed-unconfirmed" and out.context_seeded is None
    assert d._host.recorder.mic == []  # no capture
    assert "boom" not in repr(out)  # sanitized outcome


# ===========================================================================
# P1.M1.T2.S5 — context starts (§4.8.1 A): VoiceTypingDaemon.start_context policy
# + the ATOMIC busy rejection inside S3's reserve block. Drives the daemon
# directly on S3's seam fakes (_PrimeableFakeHost) — NO real daemon / mic /
# CUDA; no sleeps (bounded joins / Events only).
# ===========================================================================

_CTX_SEED = "Hello world"


def test_start_context_seeded_confirms_then_captures(caplog):
    """Non-empty seed on a primeable host: load -> prime(seed) -> mic; the reply carries
    context_seeded + the opaque token count; the seed text reaches NO reply, status or log."""
    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory())
    with caplog.at_level(logging.DEBUG, logger="voice_typing.daemon"):
        reply = d.start_context(_CTX_SEED)
    h = d._host
    assert reply["ok"] is True and reply["context_seeded"] is True
    assert reply["context_tokens"] == 7 and reply["listening"] is True
    assert h.prime_calls[0][0] == _CTX_SEED
    assert h.recorder.mic == [True]  # capture opened AFTER the confirmed prime (S2/S3)
    assert d.is_listening() is True
    blob = json.dumps(reply) + json.dumps(d.status_snapshot()) + caplog.text
    assert _CTX_SEED not in blob  # the seed never reaches replies, status, or DEBUG logs


def test_start_context_block_and_stream_modes():
    """streaming=False/True arm the session in block/stream (same seam as start-block/-stream)."""
    d1, _ = _make_lazy_daemon(host_factory=_primeable_factory())
    assert d1.start_context("s", streaming=False)["ok"] is True
    assert d1._streaming_now() is False
    assert d1.status_snapshot()["output_mode"] == "block"
    d2, _ = _make_lazy_daemon(host_factory=_primeable_factory())
    assert d2.start_context("s", streaming=True)["ok"] is True
    assert d2._streaming_now() is True
    assert d2.status_snapshot()["output_mode"] == "stream"


def test_start_context_empty_and_whitespace_unseeded():
    """Empty / whitespace-only is VALID: unseeded plain fenced arm, reason 'empty',
    NO prime call, still armed (listening)."""
    for text in ("", "   \n  ", None):  # None is a legal wire value (str/None, CRITICAL #12)
        d, _fb = _make_lazy_daemon(host_factory=_primeable_factory())
        r = d.start_context(text)
        assert r["ok"] is True and r["context_seeded"] is False
        assert r["context_reason"] == "empty"
        assert d._host.prime_calls == []
        assert d.is_listening() is True


def test_start_context_disabled_by_config_unseeded():
    """asr.context_prompt=false -> unseeded 'disabled'; no prime; still armed."""
    cfg = VoiceTypingConfig()
    cfg.asr.context_prompt = False
    d, _fb = _make_lazy_daemon(cfg=cfg, host_factory=_primeable_factory())
    r = d.start_context(_CTX_SEED)
    assert r["ok"] is True and r["context_seeded"] is False
    assert r["context_reason"] == "disabled"
    assert d._host.prime_calls == []
    assert d.is_listening() is True


def test_start_context_unavailable_on_host_without_prime_channel():
    """CRITICAL #3: S3's seam reports context_seeded=True whenever want_seed, even on a host
    WITHOUT prime_prompt; the reply layer must DOWNGRADE that to 'unavailable' (a best-effort
    put is not confirmation) — never context_seeded:true."""
    d, _fb = _make_lazy_daemon(host_factory=_fake_host_factory(True))
    r = d.start_context(_CTX_SEED)
    assert r["ok"] is True and r["context_seeded"] is False
    assert r["context_reason"] == "unavailable"
    assert d.is_listening() is True  # armed UNSEEDED (plain fenced arm guarantees)
    assert d._seed_active is False  # no confirmed channel -> no seed ever resident
    assert _CTX_SEED not in json.dumps(r)


def test_start_context_busy_while_listening():
    """Busy while LISTENING: fixed error, no reservation, no prime, the live session is
    untouched (CRITICAL #2: the check is atomic inside S3's reserve block)."""
    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory())
    d.start()
    assert d.is_listening() is True
    r = d.start_context(_CTX_SEED)
    assert r["ok"] is False and r["context_seeded"] is False
    assert "busy" in r["error"]
    assert d._host.prime_calls == []  # NO new prime call
    assert d.is_listening() is True  # the live session is unaffected
    assert d._arming is None  # no reservation token was ever taken


def test_start_context_busy_while_arming():
    """Busy while an arm is IN FLIGHT (gated prime): the context start rejects; the in-flight
    arm then completes exactly as S3 specifies (no supersede, no interference)."""
    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory(
        lambda h: setattr(h, "prime_gate", threading.Event())))
    t = threading.Thread(target=lambda: d.start_with_seed("a"), daemon=True)
    t.start()
    try:
        assert _wait_for(lambda: d._host is not None and len(d._host.prime_calls) == 1, 2.0)  # the arm's prime is parked; P1.M4.T3.S2: None-tolerant poll (vocab resolves before the load)
        r = d.start_context("b")
        assert r["ok"] is False and "busy" in r["error"]
        assert len(d._host.prime_calls) == 1  # the context start NEVER primed
    finally:
        d._host.prime_gate.set()
    t.join(3.0)
    assert not t.is_alive()
    assert d.is_listening() is True and d._seed_active is True  # the first arm completed
    assert [c[0] for c in d._host.prime_calls] == ["a"]  # 'b' never reached the seam


def test_start_context_busy_while_draining():
    """Busy while DRAINING: fixed error, nothing armed or primed; the drain flag is reset."""
    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory())
    d.start()
    with d._lock:
        d._drain = True
    try:
        r = d.start_context(_CTX_SEED)
        assert r["ok"] is False and "busy" in r["error"]
        assert d.is_listening() is True
        assert d._host.prime_calls == []
    finally:
        with d._lock:
            d._drain = False


def test_start_fenced_native_owner_discriminator(monkeypatch):
    """BUG-005 seam: _start_fenced carries WHY it said busy — native_busy is True ONLY
    when the under-lock NATIVE-owner branch made the decision; generic contention keeps
    native_busy False (and the start-context reply stays the generic shape, no busy key)."""
    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory())
    seq0 = d._arm_seq
    # (N) a live native owner (stubbed at the daemon's own seam — read UNDER the lock):
    monkeypatch.setattr(d, "_native_owner_live_locked", lambda: True)
    out = d._start_fenced(None, reject_busy=True)
    assert out.ok is False and out.reason == "busy"
    assert out.native_busy is True  # THE discriminator (BUG-005)
    assert d._arm_seq == seq0  # nothing was ever reserved
    # (G) generic contention: the SAME reason code, but NOT the native discriminator
    monkeypatch.setattr(d, "_native_owner_live_locked", lambda: False)
    assert d.start().ok is True
    out = d._start_fenced(None, reject_busy=True)
    assert out.reason == "busy" and out.native_busy is False
    r = d.start_context(_CTX_SEED)
    assert r["ok"] is False and "busy" in r["error"] and r.get("busy") is None


def test_start_context_unconfirmed_seed_not_armed():
    """UNKNOWN prompt state (unconfirmed prime) -> ok:false, fixed error, NOT armed (§4.8.1 A:
    'If the child state is unknown, fail without arming')."""
    def _script(h):
        h.prime_results[_CTX_SEED] = _PrimeResult("unconfirmed", None, 1, 1, "timeout")

    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory(_script))
    r = d.start_context(_CTX_SEED)
    assert r["ok"] is False and r["context_seeded"] is False
    assert "unconfirmed" in r["error"]
    assert d._host.recorder.mic == []  # mic NEVER opened
    assert d.is_listening() is False


def test_start_context_normalizes_newest_4k():
    """The daemon re-normalizes the wire value: newest 4096 BYTES on a code-point boundary
    (server must not trust the client — CRITICAL #7)."""
    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory())
    assert d.start_context("x" * 6000)["ok"] is True
    assert d._host.prime_calls[0][0] == "x" * 4096  # the newest 4 KiB only
    d2, _fb2 = _make_lazy_daemon(host_factory=_primeable_factory())
    r2 = d2.start_context("日" * 3000)  # 9000 bytes of 3-byte chars
    assert r2["ok"] is True
    # The 4096-byte cut lands 1 byte into a char; the leading continuation byte is dropped:
    assert d2._host.prime_calls[0][0] == "日" * 1365
    assert _CTX_SEED not in json.dumps(r2)


def test_start_context_load_failed_reports_load_error():
    """A failed load -> ok:false with the 'model load failed: ...' fixed text; not armed."""
    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory(
        lambda h: setattr(h, "spawn_result", False)))
    r = d.start_context(_CTX_SEED)
    assert r["ok"] is False and r["context_seeded"] is False
    assert r["error"].startswith("model load failed")
    assert d.is_listening() is False


def test_start_context_after_seeded_session_reprimes():
    """A seeded start after a previous seeded session re-primes the resident child — S3's
    fence guarantees the new seed replaces the old one (no clear needed between seeds)."""
    d, _fb = _make_lazy_daemon(host_factory=_primeable_factory())
    assert d.start_context("first")["ok"] is True
    d.stop()
    assert _wait_for(lambda: not d.is_listening(), 2.0)
    r = d.start_context("new")
    assert r["ok"] is True and r["context_seeded"] is True
    assert [c[0] for c in d._host.prime_calls] == ["first", "new"]  # re-prime; no clear between

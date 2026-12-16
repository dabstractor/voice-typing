"""Unit tests for voice_typing.prompt_engine + the recorder_host context-prompt wiring.

P1.M2.T5.S1. PURE-PYTHON: no CUDA, no RealtimeSTT import, no model loads — faster_whisper is
monkeypatched with a fake module (sys.modules) whose WhisperModel records every constructor
arg and every transcribe() kwarg. Run:
    cd /home/dustin/projects/voice-typing
    timeout 600 .venv/bin/pytest tests/test_prompt_engine.py -q

Pins (PRD §4.2quater + PRD §8 degrade-not-fail):
  - trim_prompt keeps the NEWEST tokens under the 200-word cap (context tail matters most)
  - set_prompt stores trimmed text; None/"" clears; garbage input never raises
  - transcribe passes the CURRENT prompt as initial_prompt (partials AND finals path);
    language passthrough; use_prompt=False -> initial_prompt None
  - transcribe NEVER raises (model build or decode failure -> empty result)
  - warmup (the startup capability probe) RAISES on failure, succeeds once on health
  - recorder_host.augment_kwargs_with_executor: executor kwargs injected on success; stock
    kwargs untouched on config-off AND probe failure (identical degrade path); one INFO
    degrade line
  - _ready_payload: additive context_prompt flag, input not mutated
"""

from __future__ import annotations

import logging
import sys
import types

import pytest

from voice_typing import prompt_engine
from voice_typing.config import AsrConfig, VoiceTypingConfig
from voice_typing.prompt_engine import (
    PromptInstallResult,
    PromptProbeResult,
    PromptState,
    PromptedExecutor,
    fit_initial_prompt,
    probe_prompt_executor,
    prompt_token_budget,
    rolling_context_prompt,
    trim_prompt,
    utf8_suffix_within,
)
from voice_typing.recorder_host import (
    _prompt_targets,
    _ready_payload,
    augment_kwargs_with_executor,
)  # arm_bulk_realtime_executor moved to tools/lab-tests/ (P1.M1.T1.S2)

_RESOLVED_CUDA = {"device": "cuda", "compute_type": "float32", "model": "small.en"}
_LOG = logging.getLogger("prompt-engine-tests")


# ---------------------------------------------------------------------------
# Fake faster_whisper (installed into sys.modules; WhisperModel records everything)
# ---------------------------------------------------------------------------


class _FakeSegment:
    def __init__(self, text: str) -> None:
        self.text = text


def _install_fake_faster_whisper(
    monkeypatch: pytest.MonkeyPatch,
    *,
    segments: "list[_FakeSegment] | None" = None,
    info: "prompt_engine.TranscriptionInfo | None" = None,
    raise_on_init: "Exception | None" = None,
    raise_on_transcribe: "Exception | None" = None,
) -> "tuple[list[dict], list[dict]]":
    """Install a fake faster_whisper module; return (ctor_records, transcribe_kwarg_records)."""
    created: list[dict] = []
    calls: list[dict] = []

    class _Model:
        def __init__(
            self, model_size_or_path=None, device=None, compute_type=None, **kw
        ):
            if raise_on_init is not None:
                raise raise_on_init
            created.append(
                {
                    "model": model_size_or_path,
                    "device": device,
                    "compute_type": compute_type,
                }
            )

        def transcribe(self, audio, **kwargs):
            if raise_on_transcribe is not None:
                raise raise_on_transcribe
            calls.append(kwargs)
            segs = segments if segments is not None else [_FakeSegment(" hello world ")]
            info_obj = info or prompt_engine.TranscriptionInfo("en", 0.9)
            return iter(segs), info_obj

    monkeypatch.setitem(
        sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=_Model)
    )
    return created, calls


def _executor() -> PromptedExecutor:
    return PromptedExecutor(model_name="small.en", device="cpu", compute_type="int8")


def _cfg(context_prompt: bool = True) -> VoiceTypingConfig:
    return VoiceTypingConfig(asr=AsrConfig(context_prompt=context_prompt))


class _FakeExecutor:
    """Executor stand-in for augment_kwargs_with_executor (records warmup count)."""

    def __init__(self, model: str, device: str, compute_type: str) -> None:
        self.args = (model, device, compute_type)
        self.warmed = 0

    def warmup(self) -> None:
        self.warmed += 1


# ---------------------------------------------------------------------------
# trim_prompt (pure)
# ---------------------------------------------------------------------------


def test_trim_prompt_caps_and_keeps_tail():
    words = [f"w{i}" for i in range(250)]
    out = trim_prompt(" ".join(words))
    assert len(out.split()) == 200
    assert out.split() == words[-200:]  # newest kept, oldest dropped


def test_trim_prompt_normalizes_whitespace():
    assert trim_prompt("  hello \t world\n ") == "hello world"


def test_trim_prompt_under_cap_returns_all_tokens():
    assert trim_prompt("hello world") == "hello world"


def test_trim_prompt_empty_or_blank_is_empty():
    assert trim_prompt("") == ""
    assert trim_prompt("   ") == ""


def test_trim_prompt_nonpositive_cap_is_empty():
    assert trim_prompt("hello world", cap=0) == ""
    assert trim_prompt("hello world", cap=-1) == ""


# ---------------------------------------------------------------------------
# rolling_context_prompt (P1.M2.T5.S2 — the formal daemon-side computation)
# ---------------------------------------------------------------------------


def test_rolling_prompt_midstring_boundary_slices_in_progress_sentence():
    # Last '.' sits mid-string: the prompt is ONLY the text after it (whitespace-normalized).
    assert rolling_context_prompt("done first. now the second") == "now the second"
    # '!' and '?' are boundaries too.
    assert rolling_context_prompt("really! tell me more") == "tell me more"
    assert rolling_context_prompt("what now? I think") == "I think"


def test_rolling_prompt_ends_with_terminator_is_empty():
    # Committed ends at a boundary: fresh sentence — the decoder may capitalize.
    assert rolling_context_prompt("a full sentence.") == ""
    assert rolling_context_prompt("one. two!") == ""
    assert rolling_context_prompt("done? ") == ""


def test_rolling_prompt_no_terminator_is_whole_committed():
    # The T8c pause-join case (the thin seam's bug): an unpunctuated run conditions
    # the next decode with its WHOLE text, not "".
    assert (
        rolling_context_prompt("I want to test whether this system")
        == "I want to test whether this system"
    )


def test_rolling_prompt_run_on_over_cap_keeps_newest_200():
    words = [f"w{i}" for i in range(250)]  # 250-token run-on: no boundary anywhere
    out = rolling_context_prompt(" ".join(words))
    assert out.split() == words[-200:]  # newest kept, oldest dropped (trim_prompt)

    # Same cap applies after a boundary slice: 250 fresh tokens since the last '.'.
    tail_words = [f"t{i}" for i in range(250)]
    out2 = rolling_context_prompt("done. " + " ".join(tail_words))
    assert out2.split() == tail_words[-200:]


def test_rolling_prompt_normalizes_whitespace():
    assert rolling_context_prompt("done.  spaced \t out\n") == "spaced out"
    assert rolling_context_prompt("a\tb   c") == "a b c"


def test_rolling_prompt_empty_or_none_is_empty():
    assert rolling_context_prompt("") == ""
    assert rolling_context_prompt("   ") == ""
    assert rolling_context_prompt(None) == ""  # type: ignore[arg-type] — defensive degrade


# ---------------------------------------------------------------------------
# set_prompt / prompt property
# ---------------------------------------------------------------------------


def test_set_prompt_stores_trimmed():
    ex = _executor()
    ex.set_prompt(" ".join(["x"] * 500))
    assert ex.prompt is not None
    assert len(ex.prompt.split()) == prompt_engine._PROMPT_TOKEN_CAP


def test_set_prompt_clears_on_none_and_empty():
    ex = _executor()
    ex.set_prompt("hello there")
    assert ex.prompt == "hello there"
    ex.set_prompt(None)
    assert ex.prompt is None
    ex.set_prompt("hello there")
    ex.set_prompt("")
    assert ex.prompt is None


def test_set_prompt_garbage_never_raises():
    ex = _executor()
    ex.set_prompt("good prompt")
    ex.set_prompt(123)  # type: ignore[arg-type] — defensive: cmd payload coercion upstream
    assert ex.prompt == "good prompt"  # previous prompt kept on failure


# ---------------------------------------------------------------------------
# transcribe (the RealtimeSTT executor contract)
# ---------------------------------------------------------------------------


def test_transcribe_passes_initial_prompt_and_assembles_text(monkeypatch):
    created, calls = _install_fake_faster_whisper(monkeypatch)
    ex = _executor()
    ex.set_prompt("the context tail")
    result = ex.transcribe(b"audio-bytes")
    assert calls, "fake model.transcribe was not called"
    assert calls[0]["initial_prompt"] == "the context tail"
    assert calls[0]["language"] is None  # upstream default passthrough
    assert calls[0]["condition_on_previous_text"] is False
    assert result.text == "hello world"  # joined + stripped from fake segments
    assert result.info.language == "en"
    assert result.info.language_probability == pytest.approx(0.9)
    assert created == [{"model": "small.en", "device": "cpu", "compute_type": "int8"}]


def test_transcribe_language_passthrough(monkeypatch):
    _created, calls = _install_fake_faster_whisper(monkeypatch)
    ex = _executor()
    ex.transcribe(b"a", language="en")
    assert calls[0]["language"] == "en"


def test_transcribe_use_prompt_false_omits_prompt(monkeypatch):
    _created, calls = _install_fake_faster_whisper(monkeypatch)
    ex = _executor()
    ex.set_prompt("context")
    ex.transcribe(b"a", use_prompt=False)
    assert calls[0]["initial_prompt"] is None


def test_transcribe_never_raises_on_decode_failure(monkeypatch):
    _install_fake_faster_whisper(monkeypatch, raise_on_transcribe=RuntimeError("boom"))
    ex = _executor()
    ex.set_prompt("context")
    result = ex.transcribe(b"a")  # must not raise
    assert result.text == ""
    assert result.info.language is None


def test_transcribe_never_raises_on_model_build_failure(monkeypatch):
    _install_fake_faster_whisper(monkeypatch, raise_on_init=RuntimeError("no cuda"))
    result = _executor().transcribe(b"a")  # must not raise
    assert result.text == ""


# ---------------------------------------------------------------------------
# warmup / probe (the startup capability probe)
# ---------------------------------------------------------------------------


def test_warmup_success_builds_one_model_and_transcribes_once(monkeypatch):
    created, calls = _install_fake_faster_whisper(monkeypatch)
    _executor().warmup()
    assert len(created) == 1
    assert len(calls) == 1  # the 1 s zero-audio warmup pass


def test_warmup_failure_raises(monkeypatch):
    _install_fake_faster_whisper(
        monkeypatch, raise_on_transcribe=RuntimeError("cuda dead")
    )
    with pytest.raises(RuntimeError, match="cuda dead"):
        _executor().warmup()


def test_warmup_build_failure_raises(monkeypatch):
    _install_fake_faster_whisper(monkeypatch, raise_on_init=RuntimeError("cuda gone"))
    with pytest.raises(RuntimeError, match="cuda gone"):
        _executor().warmup()


def test_probe_prompt_executor_ok(monkeypatch):
    _install_fake_faster_whisper(monkeypatch)
    probe = probe_prompt_executor(_executor())
    assert probe == PromptProbeResult(ok=True, error=None)


def test_probe_prompt_executor_failure_folds_exception(monkeypatch):
    _install_fake_faster_whisper(monkeypatch, raise_on_init=RuntimeError("cuda broken"))
    probe = probe_prompt_executor(_executor())
    assert probe.ok is False
    assert probe.error is not None and "cuda broken" in probe.error


# ---------------------------------------------------------------------------
# recorder_host.augment_kwargs_with_executor (child wiring, CUDA-free via fake factory)
# ---------------------------------------------------------------------------


def test_executor_kwargs_injection_success():
    kwargs: dict = {"model": "small.en", "language": "en", "use_microphone": True}
    executor = augment_kwargs_with_executor(
        kwargs, _cfg(), _RESOLVED_CUDA, _LOG, executor_factory=_FakeExecutor
    )
    assert isinstance(executor, _FakeExecutor)
    assert executor.warmed == 1  # the capability probe ran exactly once
    assert executor.args == ("small.en", "cuda", "float32")
    assert kwargs["transcription_executor"] is executor
    assert (
        kwargs["realtime_transcription_executor"] is executor
    )  # SAME object = ONE model
    # Stock kwargs untouched:
    assert kwargs["model"] == "small.en" and kwargs["language"] == "en"
    assert kwargs["use_microphone"] is True


def test_executor_kwargs_config_off_is_stock_path():
    kwargs: dict = {"model": "small.en", "device": "cuda"}
    executor = augment_kwargs_with_executor(
        kwargs,
        _cfg(context_prompt=False),
        _RESOLVED_CUDA,
        _LOG,
        executor_factory=_FakeExecutor,
    )
    assert executor is None
    assert "transcription_executor" not in kwargs
    assert "realtime_transcription_executor" not in kwargs
    assert kwargs["device"] == "cuda"  # untouched


def test_executor_kwargs_probe_failure_degrades_with_one_info_line(caplog):
    class _BadExecutor:
        def __init__(self, *a: object) -> None:
            pass

        def warmup(self) -> None:
            raise RuntimeError("probe boom")

    kwargs: dict = {"model": "small.en", "device": "cuda"}
    with caplog.at_level(logging.INFO, logger="prompt-engine-tests"):
        executor = augment_kwargs_with_executor(
            kwargs, _cfg(), _RESOLVED_CUDA, _LOG, executor_factory=_BadExecutor
        )
    assert executor is None
    assert "transcription_executor" not in kwargs
    assert (
        kwargs["device"] == "cuda"
    )  # stock kwargs untouched — identical to config-off path
    infos = [
        r
        for r in caplog.records
        if r.levelno == logging.INFO and "probe failed" in r.getMessage()
    ]
    assert len(infos) == 1
    assert "degrading to context-free decoding" in infos[0].getMessage()
    assert "probe boom" in infos[0].getMessage()


# ---------------------------------------------------------------------------
# _ready_payload (additive context_prompt flag)
# ---------------------------------------------------------------------------


def test_ready_payload_flag_true_and_false():
    base = {"device": "cuda", "compute_type": "float32", "model": "small.en"}
    ready = _ready_payload(base, True)
    assert ready["context_prompt"] is True
    assert ready["model"] == "small.en"
    assert _ready_payload(base, False)["context_prompt"] is False
    assert "context_prompt" not in base  # input dict not mutated


def test_prompt_targets_single_executor_contract():
    """_prompt_targets (P1.M1.T1.S3): the ONE-executor contract — exactly the armed executor, or none."""
    main = _FakeExecutor("m", "d", "c")
    assert _prompt_targets(main) == [main]   # one object, one target
    assert _prompt_targets(None) == []       # nothing armed: no targets (the loop logs + ignores)


def test_recorder_host_has_no_bulk_lane_surface():
    """P1.M1.T1.S3: the Rev-4 bulk realtime-lane SPLIT is gone from recorder_host — ONE executor
    contract. No split helper exists, the module carries no bulk/beam wiring, augment arms the SAME
    object into both kwargs, the prompt fan-out reaches exactly that object, and the config layer
    (S1) rejects the only delivery value that could have requested a split."""
    import inspect

    import voice_typing.recorder_host as rh

    assert not hasattr(rh, "arm_bulk_realtime_executor")
    assert not hasattr(rh, "_default_bulk_realtime_executor_factory")
    src = inspect.getsource(rh)
    assert "bulk" not in src.lower() and "beam" not in src.lower(), "bulk/beam wiring survived"
    assert "extra_kwargs" not in inspect.signature(rh._prompt_targets).parameters  # 1-arg seam
    # the ONE object lands in BOTH kwargs (context-prompt on, fake factory)
    kwargs: dict = {"model": "small.en", "device": "cuda"}
    executor = rh.augment_kwargs_with_executor(
        kwargs,
        VoiceTypingConfig(asr=AsrConfig(context_prompt=True)),
        _RESOLVED_CUDA,
        _LOG,
        executor_factory=_FakeExecutor,
    )
    assert executor is not None
    assert kwargs["transcription_executor"] is executor
    assert kwargs["realtime_transcription_executor"] is executor   # SAME object — no split
    assert rh._prompt_targets(executor) == [executor]
    # S1's chain: no constructible config can request the retired lane
    with pytest.raises(ValueError, match="retired"):
        VoiceTypingConfig.from_toml({"output": {"delivery": "bulk-text"}})


# ---------------------------------------------------------------------------
# §4.8.1 initial-prompt seed (P1.M1.T2.S1): confirmed install + tokenizer-proven fit
# ---------------------------------------------------------------------------


_ASTRAL_MARK = 0x200000  # pair-start token for astral codepoints (see _FakeTokenizer)


class _FakeTokenizer:
    """Deterministic invertible tokenizer: a BMP codepoint encodes to 1 token (its codepoint);
    an astral codepoint encodes to 2 tokens (marker + offset) — so emoji/ZWJ sequences are
    genuinely multi-token and a naive token-list cut CAN split them. decode() inverts
    exactly; a SPLIT pair decodes to U+FFFD glue, so decode(prefix)+decode(suffix) !=
    decode(all) for a cut inside a codepoint — the exact property the fitter's alignment
    check relies on. encode() raises TypeError on non-str (the failure path)."""

    def encode(self, text):
        if not isinstance(text, str):
            raise TypeError("encode expects str")
        out = []
        for ch in text:
            cp = ord(ch)
            if cp < 0x10000:
                out.append(cp)
            else:
                out.append(_ASTRAL_MARK)
                out.append(cp - 0x10000)
        return out

    def decode(self, tokens):
        chars = []
        pending = False
        for t in tokens:
            if t == _ASTRAL_MARK:
                if pending:
                    chars.append("\ufffd")  # orphaned marker (a split pair)
                pending = True
            elif pending:
                chars.append(chr(0x10000 + t))
                pending = False
            else:
                chars.append(chr(t))
        if pending:
            chars.append("\ufffd")
        return "".join(chars)


class _WarmModel:
    """Just the attributes install_initial_prompt reads from a warmed faster-whisper model:
    the integer `.max_length` (448 on the installed faster-whisper) and a tokenizer exposing
    encode/decode. The REAL faster-whisper 1.x attribute name is `hf_tokenizer` — a real
    model has NO `.tokenizer`; `.tokenizer` remains the supported fallback shape for older
    doubles/wrappers (both are pinned by the tests below)."""

    def __init__(self, max_length=448, tokenizer=None):
        self.max_length = max_length
        self.tokenizer = _FakeTokenizer() if tokenizer is None else tokenizer


def _warm_executor(model=None) -> PromptedExecutor:
    ex = _executor()
    ex._model = _WarmModel() if model is None else model
    return ex


def _raw_hf_tokenizer():
    """A RAW HF `tokenizers.Tokenizer` — the exact shape the installed faster-whisper 1.x
    exposes at `model.hf_tokenizer` — built IN MEMORY (no download, no cache, no CUDA).

    Its API contract is the one BUG-001 is about: encode(str) -> an `Encoding` OBJECT
    (carry `.ids`, not list[int]) and decode(ids) -> str accepting only int IDs. The model
    is a reversible ByteLevel BPE: vocab = ByteLevel.alphabet(), NO merges,
    add_prefix_space=False, ByteLevel decoder — so encode -> decode round-trips EXACTLY
    (byte-transparent: punctuation/Unicode/multibyte survive verbatim) and ~1 byte = 1
    token, so ~224 bytes already exceed the 223 budget. `tokenizers` is installed and
    CPU-only: NO importorskip — CI must RUN this regression, never skip it. (The old
    regression wrapped faster-whisper's WRAPPER — list semantics — and its WordLevel+
    ByteLevel decode concatenated words, proving neither the raw object shape nor
    fidelity.)"""
    from tokenizers import Tokenizer, decoders, models, pre_tokenizers

    tok = Tokenizer(
        models.BPE(
            vocab={c: i for i, c in enumerate(pre_tokenizers.ByteLevel.alphabet())},
            merges=[],
        )
    )
    tok.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=False)
    tok.decoder = decoders.ByteLevel()
    return tok


def _raw_count(tok, text):
    """The raw-HF count on the model's LEADING-SPACE seed form (faster-whisper prepends
    a space to a stripped seed before encoding), with the wrapper's non-special
    convention. INDEPENDENT of the engine — the test's own oracle."""
    return len(tok.encode(" " + text, add_special_tokens=False).ids)


class _ListWrapperTokenizer:
    """A LIST-returning encode wrapper — faster-whisper's own tokenizer wrapper shape
    (faster_whisper.tokenizer.Tokenizer): encode(str) -> list[int] (it calls the inner
    HF tokenizer with add_special_tokens=False and extracts .ids), decode(ids) -> str."""

    def __init__(self, inner):
        self._inner = inner

    def encode(self, text):
        return list(self._inner.encode(text, add_special_tokens=False).ids)

    def decode(self, tokens):
        return self._inner.decode(list(tokens))


def test_install_initial_prompt_raw_hf_encoding_over_budget_applies_exact_newest_suffix():
    """REGRESSION (BUG-001, P1.M1.T1.S1): against a RAW HF `tokenizers.Tokenizer`
    (Encoding-returning encode), a seed over the 223-token budget used to fail closed
    ("empty fit" -> UNCONFIRMED -> daemon load_failed) because every sizing/slicing/
    decoding/counting operation raised TypeError on the Encoding object. The install
    must apply the EXACT newest suffix — byte-exact, punctuation/Unicode/multibyte
    intact — with the count proven on the model's LEADING-SPACE seed form (the same
    recomputation, independently, here in the test)."""
    raw = _raw_hf_tokenizer()
    ex = _warm_executor(types.SimpleNamespace(max_length=448, hf_tokenizer=raw))
    seed = (
        "meeting notes for the weekly sync "
        + " ".join(f"w{i}" for i in range(60))
        + ' tail: "café 中文 👨‍👩‍👧 — done."'
    )
    assert len(seed.encode("utf-8")) < 4096  # under the ADAPTER bound (PRD §4.8.1 A)
    res = ex.install_initial_prompt(seed)
    budget = 223  # 448 // 2 - 1 — the engine derives this at runtime; the oracle recomputes it
    assert res.state is prompt_engine.PromptState.APPLIED, res
    assert res.tokens is not None and 0 < res.tokens <= budget
    fitted = ex.prompt
    assert fitted
    # byte-exact round-trip through the RAW tokenizer (fidelity, incl. punctuation/Unicode)
    ids = raw.encode(fitted, add_special_tokens=False).ids
    assert raw.decode(ids) == fitted
    # the exact NEWEST suffix, recomputed independently: walk codepoint drops from the
    # FRONT; the first drop whose model-space form fits the budget AND round-trips is
    # the largest fitting suffix (the fitter refines downward to the same point).
    norm = " ".join(seed.split())

    def _space_form_fits(cand):
        ids = raw.encode(" " + cand, add_special_tokens=False).ids
        return len(ids) <= budget and raw.decode(ids) == " " + cand

    expected = ""
    for i in range(len(norm)):
        cand = norm[i:]
        if cand and _space_form_fits(cand):
            expected = cand
            break
    assert expected, "oracle found no fitting suffix — seed design broken"
    assert fitted == expected, (
        f"fitted {fitted!r} != expected newest suffix {expected!r}"
    )
    # the proven count equals the recomputed model-space form (leading-space boundary:
    # ByteLevel maps ' word' differently from 'word' — no off-by-one hides here)
    assert res.tokens == _raw_count(raw, fitted)


def test_install_initial_prompt_raw_hf_count_proven_on_model_space_form():
    """The raw-HF bound must be valid for the DECODE-SIDE window: faster-whisper prepends
    a space to the stripped seed, so a seed whose BARE form fits exactly at the budget
    but whose ' '+form is budget+1 cannot be reported with the bare count — the engine
    RE-FITS one token tighter so the installed suffix provably fits its space form
    (APPLIED with the recomputed count; a silently left-clipped prompt is impossible)."""
    raw = _raw_hf_tokenizer()
    ex = _warm_executor(types.SimpleNamespace(max_length=448, hf_tokenizer=raw))
    assert len(raw.encode("x" * 223, add_special_tokens=False).ids) == 223  # bare fits exactly
    assert _raw_count(raw, "x" * 223) == 224  # the space form does NOT (ByteLevel: ' x' adds one)
    res = ex.install_initial_prompt("x" * 223)
    assert res.state is prompt_engine.PromptState.APPLIED, res
    assert res.tokens == 223  # the SPACE-FORM count of the installed (tighter) suffix
    assert ex.prompt == "x" * 222  # re-fit one token tighter: newest suffix, space form fits
    assert res.tokens == _raw_count(raw, ex.prompt)  # oracle agrees with the proven count
    assert _raw_count(raw, "x" * 223) > 223  # the ORIGINAL seed's space form would have clipped


def test_install_initial_prompt_raw_hf_short_seed_control():
    """Control: a SHORT seed on the raw HF tokenizer installs verbatim (under budget,
    no trim) — the normalization must not change the short path."""
    raw = _raw_hf_tokenizer()
    ex = _warm_executor(types.SimpleNamespace(max_length=448, hf_tokenizer=raw))
    res = ex.install_initial_prompt("the quick brown fox")
    assert res.state is prompt_engine.PromptState.APPLIED
    assert ex.prompt == "the quick brown fox"
    assert res.tokens == _raw_count(raw, "the quick brown fox")


def test_install_initial_prompt_keeps_tokenizer_attribute_fallback():
    """`.tokenizer` remains supported as the fallback shape: a LIST-returning encode
    wrapper (faster-whisper's own wrapper contract) must keep working unchanged."""
    ex = _warm_executor(
        _WarmModel(max_length=448, tokenizer=_ListWrapperTokenizer(_raw_hf_tokenizer()))
    )
    assert ex.install_initial_prompt("the quick brown fox").state is prompt_engine.PromptState.APPLIED


def test_install_initial_prompt_unconfirmed_without_usable_tokenizer_attribute():
    """Neither hf_tokenizer nor tokenizer -> UNCONFIRMED + fail-closed prompt (§4.8.1 A)."""
    ex = _warm_executor(types.SimpleNamespace(max_length=448))
    res = ex.install_initial_prompt("the quick brown fox")
    assert res.state is prompt_engine.PromptState.UNCONFIRMED
    assert res.tokens is None and ex.prompt is None


def test_prompt_state_is_str_backed_and_result_carries_counts_only():
    assert PromptState.APPLIED == "applied"
    assert PromptState.CLEAR == "clear"
    assert PromptState.UNCONFIRMED == "unconfirmed"
    assert set(PromptInstallResult.__dataclass_fields__) == {  # counts/state only — NO text field
        "state", "tokens", "hotwords_state", "hotwords_applied", "hotwords_omitted"}
    assert PromptInstallResult(PromptState.APPLIED, 5).tokens == 5
    assert PromptInstallResult(PromptState.CLEAR).tokens is None


def test_prompt_token_budget_read_from_model_not_copied():
    assert prompt_token_budget(_WarmModel(max_length=448)) == 223  # the faster-whisper number
    assert prompt_token_budget(_WarmModel(max_length=450)) == 224  # derived, not a literal
    assert prompt_token_budget(_WarmModel(max_length=4)) == 1
    assert prompt_token_budget(_WarmModel(max_length=3)) is None  # formula floor: >= 1
    assert prompt_token_budget(_WarmModel(max_length=None)) is None
    assert prompt_token_budget(_WarmModel(max_length="448")) is None  # non-int
    assert prompt_token_budget(_WarmModel(max_length=True)) is None  # bool is not a length

    class _NoLen:
        pass

    assert prompt_token_budget(_NoLen()) is None  # missing attribute


def test_install_initial_prompt_applied_on_warm_installs_fitted_tail():
    ex = _warm_executor()
    seed = "meeting notes for the weekly sync " + " ".join(f"w{i}" for i in range(400))
    result = ex.install_initial_prompt(seed)
    assert result.state is PromptState.APPLIED
    assert result.tokens is not None and result.tokens <= 223  # 448 // 2 - 1, READ from the model
    fitted = ex.prompt
    assert fitted
    toks = _FakeTokenizer().encode(fitted)
    assert len(toks) <= 223  # the decode-side prompt window cannot clip it
    assert result.tokens == len(toks)
    assert fitted.endswith("w399")  # the NEWEST context survived the fit


def test_install_initial_prompt_under_budget_installs_normalized_verbatim():
    ex = _warm_executor()
    result = ex.install_initial_prompt("  hello \t world  ")
    assert result.state is PromptState.APPLIED
    assert result.tokens == 11  # the fake is char-per-token: "hello world" = 11 codepoints
    assert ex.prompt == "hello world"


def test_install_initial_prompt_clear_on_warm():
    ex = _warm_executor()
    ex._prompt = "previous"
    for blank in (None, "", "   "):
        result = ex.install_initial_prompt(blank)
        assert result.state is PromptState.CLEAR
        assert result.tokens is None
        assert ex.prompt is None


def test_install_initial_prompt_unconfirmed_when_cold_forces_prompt_none():
    ex = _executor()  # cold: warmup never built the model
    ex._prompt = "stale"
    result = ex.install_initial_prompt("seed text")
    assert result.state is PromptState.UNCONFIRMED
    assert result.tokens is None
    assert ex.prompt is None  # forced defensively — the decode degrades to context-free
    result2 = ex.install_initial_prompt(None)  # a cold CLEAR is just as unprovable
    assert result2.state is PromptState.UNCONFIRMED
    assert ex.prompt is None


def test_install_initial_prompt_unconfirmed_without_usable_budget_or_tokenizer():
    ex = _warm_executor(_WarmModel(max_length=None))
    assert ex.install_initial_prompt("seed").state is PromptState.UNCONFIRMED
    assert ex.prompt is None

    class _NoLen:  # no max_length attribute at all
        tokenizer = _FakeTokenizer()

    ex2 = _warm_executor(_NoLen())
    assert ex2.install_initial_prompt("seed").state is PromptState.UNCONFIRMED
    assert ex2.prompt is None

    class _NoTok:  # max_length fine, tokenizer missing (unexpected attribute shape)
        max_length = 448

    ex3 = _warm_executor(_NoTok())
    assert ex3.install_initial_prompt("seed").state is PromptState.UNCONFIRMED
    assert ex3.prompt is None


def test_install_initial_prompt_unconfirmed_when_tokenizer_raises():
    seed = "secret seed content " + "x" * 250  # > budget: the fit MUST call encode + decode

    class _BoomEncodeTok(_FakeTokenizer):
        def encode(self, text):
            raise RuntimeError(f"tokenize exploded on {text}")

    ex = _warm_executor(_WarmModel(tokenizer=_BoomEncodeTok()))
    result = ex.install_initial_prompt(seed)  # must NOT raise
    assert result.state is PromptState.UNCONFIRMED
    assert ex.prompt is None

    class _BoomDecodeTok(_FakeTokenizer):
        def decode(self, tokens):
            raise RuntimeError(f"decode exploded on {seed}")

    ex2 = _warm_executor(_WarmModel(tokenizer=_BoomDecodeTok()))
    result2 = ex2.install_initial_prompt(seed)  # failure inside the fitter
    assert result2.state is PromptState.UNCONFIRMED
    assert ex2.prompt is None

    # non-str input is a failure too (fail-closed), never a crash:
    ex3 = _warm_executor()
    assert ex3.install_initial_prompt(123).state is PromptState.UNCONFIRMED  # type: ignore[arg-type]
    assert ex3.prompt is None


def test_fit_initial_prompt_keeps_newest_tokens_under_budget():
    words = [f"w{i}" for i in range(400)]
    text = " ".join(words)
    tok = _FakeTokenizer()
    out = fit_initial_prompt(text, encode=tok.encode, decode=tok.decode, budget=223)
    out_toks = tok.encode(out)
    assert len(out_toks) <= 223
    assert out.endswith("w399")  # newest kept
    # In this fake every character is a token, so the newest-TOKEN tail may end mid-word —
    # the contract is token alignment, not word alignment. Assert a true suffix + tail-ness:
    assert text.endswith(out)
    assert len(out) < len(text)  # something was dropped from the OLDEST end


def test_fit_initial_prompt_never_splits_a_codepoint():
    emoji = "\U0001F469\u200D\U0001F4BB"  # 👩‍💻 ZWJ sequence: 2 + 1 + 2 = 5 tokens in the fake
    assert len(_FakeTokenizer().encode(emoji)) == 5  # genuinely multi-token
    tok = _FakeTokenizer()
    text = "context " + emoji * 120  # 8 + 840 tokens — well over the budget
    out = fit_initial_prompt(text, encode=tok.encode, decode=tok.decode, budget=223)
    assert out
    assert "\ufffd" not in out  # nothing decoded to replacement glue — no half codepoints
    assert out.endswith(emoji)  # the newest emoji survived WHOLE
    assert tok.decode(tok.encode(out)) == out  # round-trips exactly
    assert len(tok.encode(out)) <= 223


def test_fit_initial_prompt_ignores_sentence_boundaries():
    # Under budget, the '.' must NOT cut (the sentence cut is the ROLLING path's rule):
    tok = _FakeTokenizer()
    out = fit_initial_prompt("hello. world tail", encode=tok.encode, decode=tok.decode, budget=223)
    assert out == "hello. world tail"  # rolling_context_prompt would return only "world tail"


def test_utf8_suffix_within_is_codepoint_safe_and_bounded():
    emoji = "\U0001F600"  # 4 UTF-8 bytes
    text = "aaa" + emoji  # 3 + 4 = 7 bytes
    assert utf8_suffix_within(text, 7) == text
    assert utf8_suffix_within(text, 6) == "aa" + emoji  # the leading 'a' drops WHOLE
    big = emoji * 1200  # 4800 bytes
    out = utf8_suffix_within(big, 4096)
    assert len(out) == 1024 and len(out.encode("utf-8")) == 4096
    assert all(ch == emoji for ch in out)  # whole emoji only — never half
    mixed = ("aaa" + emoji) * 1000  # 7000 bytes
    out2 = utf8_suffix_within(mixed, 4096)
    assert len(out2.encode("utf-8")) <= 4096
    assert out2.endswith(emoji) and "\ufffd" not in out2
    assert mixed.endswith(out2)  # a true suffix
    assert utf8_suffix_within("ok", 4096) == "ok"
    assert utf8_suffix_within(mixed, 0) == ""
    assert utf8_suffix_within(None, 4096) == ""  # type: ignore[arg-type]


def test_install_initial_prompt_never_leaks_seed_into_logs_or_results(caplog):
    seed = "TOP SECRET dictation 👩‍💻 never log this " + "y" * 250  # > budget: fit decodes
    marker = "TOP SECRET"

    class _BoomDecodeTok(_FakeTokenizer):
        def decode(self, tokens):
            # the EXCEPTION ITSELF carries seed-derived content — fit swallows it to "" and
            # the caller must never log/propagate it (shape/counts only):
            raise RuntimeError(f"decode exploded on {seed}")

    caplog.set_level(logging.DEBUG, logger="voice_typing.prompt_engine")
    ex = _warm_executor()
    applied = ex.install_initial_prompt(seed)
    assert applied.state is PromptState.APPLIED  # even the success path must not log text
    unconfirmed = _warm_executor(_WarmModel(tokenizer=_BoomDecodeTok())).install_initial_prompt(seed)
    assert unconfirmed.state is PromptState.UNCONFIRMED
    cold = _executor().install_initial_prompt(seed)
    assert cold.state is PromptState.UNCONFIRMED
    clear = _warm_executor().install_initial_prompt(None)
    assert clear.state is PromptState.CLEAR
    nonstr = _warm_executor().install_initial_prompt(123)  # type: ignore[arg-type]
    assert nonstr.state is PromptState.UNCONFIRMED  # the except branch: exception TYPE logged
    # every captured log record: counts/shape/exception TYPE only — no seed text anywhere
    assert any("AttributeError" in r.getMessage() for r in caplog.records)  # type-only logging lives
    for rec in caplog.records:
        assert marker not in rec.getMessage()
        assert "👩" not in rec.getMessage()
    # results carry counts only — repr is safe by construction:
    for res in (applied, unconfirmed, cold, clear, nonstr):
        assert marker not in repr(res)


def test_set_prompt_remains_best_effort_word_proxy_distinct_from_install():
    # The ordinary rolling path is byte-identical: word-proxy cap, works cold, no tri-state.
    ex = _warm_executor()
    ex.set_prompt(" ".join(["x"] * 500))
    assert ex.prompt is not None
    assert len(ex.prompt.split()) == prompt_engine._PROMPT_TOKEN_CAP
    cold = _executor()
    cold.set_prompt("hello there")  # cold set_prompt: still best-effort, no UNCONFIRMED dance
    assert cold.prompt == "hello there"
    assert rolling_context_prompt("done first. now the second") == "now the second"


# ---------------------------------------------------------------------------
# P1.M4.T3.S1 — hotword hints (§4.11): budgeted fit, both lanes, honest states
# ---------------------------------------------------------------------------


def _hw_warm_model(max_length=448, transcribe=None):
    """_WarmModel + a transcribe method (the **kwargs shape probes as hotword-capable)."""
    m = _WarmModel(max_length=max_length)
    m.transcribe = transcribe if transcribe is not None else _hw_transcribe
    return m


def _hw_transcribe(audio, **kwargs):
    _hw_transcribe.calls.append(kwargs)
    return iter([_FakeSegment("ok")]), prompt_engine.TranscriptionInfo("en", 0.9)


_hw_transcribe.calls = []


class _NoHotWarmModel(_WarmModel):
    """Explicit signature WITHOUT `hotwords` and WITHOUT **kwargs — probes unavailable."""

    def transcribe(self, audio, *, language, initial_prompt, beam_size, vad_filter,
                   condition_on_previous_text):
        _NoHotWarmModel.calls.append((language, initial_prompt))
        return iter([_FakeSegment("ok")]), prompt_engine.TranscriptionInfo("en", 0.9)


_NoHotWarmModel.calls = []


def test_hints_on_both_lanes_prompted_and_context_free():
    _hw_transcribe.calls.clear()
    ex = _warm_executor(_hw_warm_model())
    res = ex.install_initial_prompt("editor seed", hotwords=["hyprland", "waybar"])
    assert res.state is PromptState.APPLIED
    assert res.hotwords_state == "applied" and res.hotwords_applied == 2
    ex.transcribe(b"a")                      # prompted lane
    ex.transcribe(b"a", use_prompt=False)    # context-free lane — hints still ride
    assert len(_hw_transcribe.calls) == 2
    assert _hw_transcribe.calls[0]["hotwords"] == "hyprland, waybar"
    assert _hw_transcribe.calls[1]["hotwords"] == "hyprland, waybar"  # CRITICAL #6: both lanes
    assert _hw_transcribe.calls[1]["initial_prompt"] is None


def test_warm_clear_none_seed_installs_hints_and_state_stays_clear():
    _hw_transcribe.calls.clear()
    ex = _warm_executor(_hw_warm_model())
    res = ex.install_initial_prompt(None, hotwords=["hyprland", "waybar"])
    assert res.state is PromptState.CLEAR          # the relay's "clear" verdict is unchanged
    assert res.tokens is None
    assert res.hotwords_state == "applied" and res.hotwords_applied == 2
    assert ex.prompt is None
    ex.transcribe(b"a")
    ex.transcribe(b"a", use_prompt=False)
    assert _hw_transcribe.calls[-2]["hotwords"] == "hyprland, waybar"
    assert _hw_transcribe.calls[-1]["hotwords"] == "hyprland, waybar"


def test_warm_clear_empty_string_seed_installs_hints_too():
    _hw_transcribe.calls.clear()
    ex = _warm_executor(_hw_warm_model())
    res = ex.install_initial_prompt("", hotwords=["a", "b"])
    assert res.state is PromptState.CLEAR
    assert res.hotwords_state == "applied" and res.hotwords_applied == 2
    ex.transcribe(b"a")
    assert _hw_transcribe.calls[-1]["hotwords"] == "a, b"


def test_hints_fit_drops_inherited_first_and_reports_omitted():
    # A seed sized so the hint room (96 - seed) fits EXACTLY ONE hint: own first ⇒
    # "own" applies, the inherited term is dropped and reported as a COUNT (never text).
    ex = _warm_executor(_hw_warm_model())
    seed = "word " * 18  # 90 tokens → room = 96 - 90 = 6 (" own" = 4 fits; the pair = 21 does not)
    res = ex.install_initial_prompt(seed, hotwords=["own", "inherited-extra"])
    assert res.state is PromptState.APPLIED
    assert res.hotwords_state == "applied"
    assert res.hotwords_applied == 1 and res.hotwords_omitted == 1
    assert ex._hotwords == "own"
    assert res.hotwords_applied + res.hotwords_omitted == 2


def test_seed_plus_hints_never_exceed_the_prompt_budget():
    ex = _warm_executor(_hw_warm_model())
    seed = "word " * 15  # 75 tokens → room 21: all three hints fit (JOINT check is meaningful)
    res = ex.install_initial_prompt(seed, hotwords=["alpha", "beta", "gamma"])
    assert res.state is PromptState.APPLIED and res.tokens is not None
    assert res.hotwords_applied == 3  # the hints actually rode — the bound is proven, not vacuous
    tok = ex._model.tokenizer
    hint_tokens = len(prompt_engine._encode_ids(tok, " " + ex._hotwords))
    assert res.tokens + hint_tokens <= prompt_engine.prompt_token_budget(ex._model)


def test_unavailable_model_omits_kwarg_and_dictation_continues():
    _NoHotWarmModel.calls.clear()
    ex = _warm_executor(_NoHotWarmModel())
    res = ex.install_initial_prompt("seed", hotwords=["hyprland"])
    assert res.state is PromptState.APPLIED            # the seed verdict is unaffected
    assert res.hotwords_state == "unavailable" and res.hotwords_applied == 0
    assert res.hotwords_omitted == 1
    assert ex._hotwords is None
    result = ex.transcribe(b"a")                        # dictation continues, kwarg omitted
    assert result.text == "ok"  # an explicit-signature fake would TypeError on hotwords=
    assert _NoHotWarmModel.calls, "the fake transcribe was never called"


def test_set_prompt_rolling_never_clears_hints():
    _hw_transcribe.calls.clear()
    ex = _warm_executor(_hw_warm_model())
    ex.install_initial_prompt(None, hotwords=["hyprland"])
    ex.set_prompt("rolling context update")
    assert ex._hotwords == "hyprland"                  # CRITICAL #9: rolling ≠ hints
    ex.transcribe(b"a")
    assert _hw_transcribe.calls[-1]["hotwords"] == "hyprland"


def test_hints_none_or_empty_report_none_and_omit_kwarg():
    _hw_transcribe.calls.clear()
    ex = _warm_executor(_hw_warm_model())
    res = ex.install_initial_prompt("seed", hotwords=None)
    assert res.state is PromptState.APPLIED
    assert (res.hotwords_state, res.hotwords_applied, res.hotwords_omitted) == ("none", 0, 0)
    res2 = ex.install_initial_prompt("seed", hotwords=[])
    assert res2.hotwords_state == "none"
    ex.transcribe(b"a")
    assert "hotwords" not in _hw_transcribe.calls[-1]  # OMITTED when none (criterion c/d)


def test_cold_executor_with_hints_reports_unavailable_without_caching():
    ex = _executor()  # cold: warmup never built the model
    res = ex.install_initial_prompt("seed", hotwords=["hyprland"])
    assert res.state is PromptState.UNCONFIRMED        # the cold path NEVER raises
    assert res.hotwords_state == "unavailable" and res.hotwords_omitted == 1
    assert ex._hotwords_ok is None                     # NOT cached on the cold path
    assert ex._hotwords is None


def test_no_tokenizer_with_hints_is_unavailable_no_fit_attempted():
    ex = _warm_executor(_WarmModel(max_length=None))   # budget None ⇒ no usable tokenizer path
    res = ex.install_initial_prompt("seed", hotwords=["hyprland"])
    assert res.state is PromptState.UNCONFIRMED
    assert res.hotwords_state == "unavailable" and res.hotwords_omitted == 1
    assert ex._hotwords is None


def test_hint_text_never_reaches_logs_or_result_repr(caplog):
    marker = "TOPSECRET-HINT"
    caplog.set_level(logging.DEBUG, logger="voice_typing.prompt_engine")
    ex = _warm_executor(_hw_warm_model())
    res = ex.install_initial_prompt("seed", hotwords=[marker])
    ex.transcribe(b"a")
    res2 = _warm_executor(_NoHotWarmModel()).install_initial_prompt("seed", hotwords=[marker])
    for r in (res, res2):
        assert marker not in repr(r)
    for rec in caplog.records:
        assert marker not in rec.getMessage()          # CRITICAL #4: counts/state only


# ===================== T11b (P1.M1.T3.S1) — joint budget, cap, seed, privacy =====================
#
# The hints path's five contract properties at the executor level, under the same doubles as
# §4.11 (a FAKE tokenizer/model — no torch, no CUDA, no RealtimeSTT import; the installed
# faster-whisper is importable for the REAL fit only, per this file's existing pattern).


def test_rolling_context_with_hints_stays_within_the_joint_budget():
    """§4.8.4 + §4.11: prompt + hints <= the model's prompt window — the JOINT bound, on the
    ROLLING path with an installed hint set. At HEAD set_prompt trims to a word cap and relies
    on faster-whisper's silent get_prompt clip, so a long dictation plus a fat hint set
    EXCEEDS the window (the research reproduced it: 1025 vs 223). The fix fits the rolling
    text to budget − hint_tokens so the pair always fits; the assertion is on the SUM."""
    hints = ["alpha", "beta", "gamma", "delta"]
    model = _hw_warm_model()
    ex = _warm_executor(model)
    ex.install_initial_prompt("seed context for the rolling update", hotwords=hints)
    budget = prompt_engine.prompt_token_budget(model)
    assert budget is not None                      # 448 // 2 - 1 == 223 on this double
    tok = ex._model.hf_tokenizer if hasattr(ex._model, "hf_tokenizer") else ex._model.tokenizer
    hint_tokens = len(prompt_engine._encode_ids(tok, " " + ", ".join(hints)))
    assert hint_tokens > 0
    # Grow the dictation until the UNFIT pair would overflow, then prove the fit keeps it in.
    words = 10
    while words < 199:
        ex.set_prompt("word " * words)
        p = ex.prompt or ""
        p_toks = len(prompt_engine._encode_ids(tok, p))
        assert p_toks + hint_tokens <= budget, f"joint overflow at {words} words"
        words += 5
    assert p_toks > budget // 2, "the control must be a NON-TRIVIAL fit, not an empty prompt"


def test_rolling_fit_uses_the_install_tokenizer_lookup():
    """CRITICAL #2 mirror: the rolling fit must resolve the tokenizer through the SAME
    `model_tokenizer` helper install uses (hf_tokenizer FIRST, .tokenizer fallback) — a
    .tokenizer-only lookup would silently skip the fit for real faster-whisper 1.x models.
    The discriminator: a model that exposes ONLY hf_tokenizer."""

    class _HfOnlyModel:
        max_length = 448

        def __init__(self):
            self.hf_tokenizer = _FakeTokenizer()

        def transcribe(self, audio, **kwargs):
            return iter([_FakeSegment("ok")]), prompt_engine.TranscriptionInfo("en", 0.9)

    ex = _warm_executor(_HfOnlyModel())
    ex.install_initial_prompt("seed context", hotwords=["alpha", "beta"])
    tok = ex._model.hf_tokenizer
    before = ex.prompt
    ex.set_prompt("word " * 60)
    p = ex.prompt or ""
    p_toks = len(prompt_engine._encode_ids(tok, p))
    hint_tokens = len(prompt_engine._encode_ids(tok, " " + ", ".join(["alpha", "beta"])))
    assert p != before, "the rolling update was applied (a skipped fit would pass `!= before`)"
    assert p_toks + hint_tokens <= prompt_engine.prompt_token_budget(ex._model)


def test_rolling_fit_without_hints_is_the_old_trim_unchanged():
    """CONTROL (no-op when no hints): the hint-free path stays byte-identical to trim_prompt —
    the fit must not touch the overwhelming majority of dictation updates."""
    ex = _warm_executor()
    ex.set_prompt("word " * 300)
    assert ex.prompt == prompt_engine.trim_prompt("word " * 300)
    assert ex.prompt is not None and len(ex.prompt.split()) <= 200


def test_hint_cap_bounds_hints_without_a_seed():
    """CRITICAL #3: a hint set cannot grow without bound — _HINT_TOKEN_CAP (96) bounds what
    install can accept even with NO seed competing (the seed path's room is cap − seed_tokens;
    with no seed the cap alone binds). The dropped tail is reported as an omitted COUNT."""
    hints = [f"h{i:02d}" for i in range(40)]     # 40 single tokens > the 96-token cap
    ex = _warm_executor(_hw_warm_model())          # hotword-capable double (transcribe **kwargs)
    res = ex.install_initial_prompt(None, hotwords=hints)
    assert res.state.value == "clear"              # a CLEAR request with hints: state stays clear
    assert res.hotwords_state == "applied"
    assert 0 < res.hotwords_applied < len(hints)
    assert res.hotwords_omitted == len(hints) - res.hotwords_applied
    tok = ex._model.tokenizer
    assert len(prompt_engine._encode_ids(tok, " " + ex._hotwords)) <= prompt_engine._HINT_TOKEN_CAP


def test_hints_never_clip_the_editor_seed():
    """CRITICAL #1: the seed survives INTACT even when the hint set is huge — hints carve out
    of the SAME window AFTER the seed fits; a seed that alone exceeds the budget is the seed
    path's own business (fit_initial_prompt), never the hints'."""
    seed = "word " * 15                            # ~74 tokens of the 223-token window
    hints = [f"term{i}" for i in range(12)]        # ~66 tokens — more than the remaining room
    ex1 = _warm_executor(_hw_warm_model())
    res = ex1.install_initial_prompt(seed, hotwords=hints)
    ex0 = _warm_executor(_hw_warm_model())
    without = ex0.install_initial_prompt(seed, hotwords=None)
    assert res.state.value == "applied"
    assert ex1.prompt == ex0.prompt, "the seed text was modified by hints"
    assert res.tokens == without.tokens
    assert res.hotwords_omitted > 0, "the control must be non-vacuous: hints DID get dropped"


def test_executor_hint_surface_is_counts_only(caplog):
    """PRP Success Criteria (5) at the executor level: the prompt/rolling surface logs counts
    and states — the hint TEXT never appears above DEBUG (the hints are the operator's
    vocabulary; the seed is the operator's code; both are user content)."""
    marker = "TOPSECRET-HINT"
    caplog.set_level(logging.DEBUG, logger="voice_typing.prompt_engine")
    hints = ["alpha", marker]
    ex = _warm_executor()
    ex.install_initial_prompt("secret seed text", hotwords=hints)
    ex.set_prompt("rolling secret text")
    for rec in caplog.records:
        assert marker not in rec.getMessage()
        assert "secret seed text" not in rec.getMessage()
        assert "rolling secret text" not in rec.getMessage()

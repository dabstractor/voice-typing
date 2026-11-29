# Research — offline validation of ASR language / compute_type spellings (BUG-004 part 4)

## Mandate
architecture/prompt_and_config.md :16-17 — existing `language`/`compute_type` checks are TYPE-only; add VALUE checks
using pure version-sourced vocabularies (no eager ASR imports, network, device probing, or model-capability checks).
- CTranslate2 v4.8.1 quantization doc (docs/quantization.md#L52-L103): `default`, `auto`, `int8`, `int8_float32`,
  `int8_float16`, `int8_bfloat16`, `int16`, `float16`, `float32`, `bfloat16`; the runtime parser `str_to_compute_type`
  (src/types.cc) ALSO accepts the alias `float` (direct source read). Reject `float8`, `zzz`, etc.
- faster-whisper v1.2.1 `_LANGUAGE_CODES` (faster_whisper/tokenizer.py#L219): the exact multilingual list (incl.
  `yue`, not merely ISO-639-1). Plus existing `''` = auto-detection (RealtimeSTT default; `prompt_engine.
  _transcribe_locked` already forwards `language or None`). Do NOT add an `auto` string alias, normalize case,
  enforce model/language combos, load model packages for vocabulary, or touch device fallback / CPU int8.
- Lock pins (uv.lock): CTranslate2 4.8.1, faster-whisper 1.2.1. Tests: pure tables + temp TOML; no ASR import.

## Current code (voice_typing/config.py)
- `AsrConfig` @:51; `language: str = "en"` @:57; `compute_type: str = "float16"` @:59 (comment: cuda_check applies
  it on the CUDA path).
- `__post_init__` @:86: numeric loop (durations; S2 extends finite/nonneg to all five); str loop @:125 over
  `("lite_model","language","device","compute_type")` → TypeError; bool guards; `device` value check @:156 →
  `ValueError(f'[asr] device must be "cuda" or "cpu", got {self.device!r}')` = the field-named ValueError precedent.
- S2 (in flight, parallel) edits ONLY the numeric duration loop. S3 appends AFTER the `device` check — disjoint.
- config.toml: `language` comment @:38 ("ISO-639-1 code, e.g. en/es/fr/de"), `compute_type` @:40.
- tests/test_config.py conventions: `test_invalid_device_value_raises` @:455, `test_valid_device_values_load`
  @:462 — mirror for language/compute_type.

## Design decisions
- Module-level frozensets in config.py: `_CT2_COMPUTE_TYPES` (10 doc values + `float`), `_FW_LANGUAGE_CODES`
  (verbatim faster-whisper 1.2.1 list). Comments cite version + source path; bump both when uv.lock bumps.
- `compute_type in _CT2_COMPUTE_TYPES` else ValueError; `language in _FW_LANGUAGE_CODES or language == ""`
  else ValueError. ValueError AFTER the TypeError guards (type right, value wrong). Field-named messages.
- Shipped config parity: `config.toml` defaults `en` + `float16` must validate (test).

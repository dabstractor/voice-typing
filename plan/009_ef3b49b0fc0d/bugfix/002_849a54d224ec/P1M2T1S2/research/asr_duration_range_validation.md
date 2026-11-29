# Research — P1.M2.T1.S2 (BUG-004): Enforce finite nonnegative ASR durations

> Verified at HEAD. Sources: `voice_typing/config.py` (`AsrConfig.__post_init__` :86-150),
> `config.toml` :41-46, `tests/test_config.py` :862-895 (the existing silence-boundary tests),
> `architecture/prompt_and_config.md` :15, the sibling contract `P1M2T1S1/PRP.md`, and live probes.

## 1. The gap (BUG-004 item 2)

`AsrConfig.__post_init__` has TWO numeric loops:
- **Type loop** (all five durations): `post_speech_silence_duration`,
  `lite_post_speech_silence_duration`, `realtime_processing_pause`, `auto_stop_idle_seconds`,
  `auto_unload_idle_seconds` → rejects bool / non-(int|float) with a field-named `TypeError`.
- **Range loop** (ONLY the two silence fields, from BUG-007 / P1.M2.T2.S2):
  `if not math.isfinite(_v) or _v < 0: raise ValueError("[asr] {name} must be a finite nonnegative
  number of seconds, got …")`.

So the three cadence/idle fields have a type guard but **no value guard**. Verified live today:
`[asr] realtime_processing_pause = nan`, `auto_stop_idle_seconds = inf`,
`auto_unload_idle_seconds = -0.5` all LOAD. Consequences (bug report): `auto_stop_idle_seconds = nan`
makes every idle comparison false-y in the wrong direction (immediate auto-stop arming); a negative
pause is handed to RealtimeSTT's sleep; `inf` never fires.

## 2. The prescription (prompt_and_config.md :15, verbatim)

"`AsrConfig`: all five duration fields in the current numeric type loop (…) require
finite/nonnegative int/float, excluding bool. Preserve units, zero idle-disable, defaults and no
arbitrary upper limit. Both silence fields are already guarded; consolidate with the same
field-aware error style. **Very large int conversion should not leak an unexpected `OverflowError`
from validation.**" + :18 "Assert actual TOML load boundaries in `tests/test_config.py`, preserving
`tests/test_config_repo_default.py` default parity."

## 3. The OverflowError trap (verified live) — the one non-obvious requirement

```python
>>> math.isfinite(10**400)
OverflowError: int too large to convert to float
```
`math.isfinite` coerces its argument to `float`; a Python `int` too large for a float raises
`OverflowError` — which is neither the `TypeError` nor the `ValueError` the contract promises, and
`daemon.py::main`'s config-load catch would surface it as an unexpected traceback class instead of a
clean field-named error. TOML can carry such a value (`auto_stop_idle_seconds = 1000000…(400 digits)`
is a valid TOML integer). **An `int` is finite by definition** — only floats can be `inf`/`nan` — so
the finiteness check must be **type-aware**:

```python
def _duration_ok(v) -> bool:            # int → finite by definition; float → math.isfinite
    return (isinstance(v, int) and v >= 0) or (isinstance(v, float) and math.isfinite(v) and v >= 0)
```
(Equivalently: `if isinstance(_v, float) and not math.isfinite(_v): raise …` then `if _v < 0: raise …`.
Either shape never calls `isfinite` on an int, so no `OverflowError` can leak. A huge int is a
legitimate "very long idle" (no upper limit) and must LOAD.)

## 4. TOML value space (verified)

`tomllib` natively parses `nan`, `inf`, `+inf`, `-inf` → Python `float`; `0`, `1` → Python `int`
(stay int — never coerced; the existing `test_post_speech_durations_boundaries_load_types_preserved`
pins int-ness). `None` is NOT a TOML value (direct construction only). `true` parses to `bool` — must
keep raising the EXISTING `TypeError` (type guard runs first). So real-TOML tests can exercise
negative, `nan`, `inf`, `-inf`, bool, zero (int AND float `0.0`), and positive (int AND float) values
through `from_toml_file`.

## 5. The fix (consolidate the range loop to all five, int-aware)

Replace the two-name range loop with a five-name loop using the same field-aware message:

```python
        # Duration RANGE validation (BUG-007 for the two silence fields; BUG-004 / P1.M2.T1.S2
        # consolidates ALL five durations): a correct TYPE with an invalid VALUE (negative, or
        # inf/nan) would poison the endpointer/cadence/idle clocks far from the config mistake.
        # ValueError (TYPE correct, VALUE not — the asr.device precedent). NO upper bound (a
        # deliberately long idle/gate is legitimate); zero is valid (0 disables the idle clocks).
        # int-aware: an int is finite by definition — never call math.isfinite on it (a very large
        # TOML int would raise OverflowError, leaking a non-contract exception from validation).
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
```
Message text is IDENTICAL to today's (the two existing silence tests `match=key` → still green; the
item: "the same validation boundary" for S3 to consume). The type loop above is UNCHANGED and still
runs FIRST (bool/"thirty" → `TypeError`).

## 6. Tests (pure config + real TOML via tmp_path; no clock/ASR/host)

Mirror the existing three silence tests (:862-895) and the S1 style (parametrized, direct +
`from_toml` + `from_toml_file`). New section in `tests/test_config.py`:

1. **`test_all_five_durations_reject_negative_inf_nan`** (parametrized over the 5 names × bad values
   `-0.5`, `-1`, `float("inf")`, `float("-inf")`, `float("nan")`): direct `AsrConfig(**{k: bad})` and
   `VoiceTypingConfig.from_toml({"asr": {k: bad}})` → `ValueError` matching the key. (RED today for the
   3 cadence/idle fields; already green for the 2 silence fields — fine, it's a superset pin.)
2. **`test_all_five_durations_reject_through_real_toml_file`** (parametrized): a tmp `.toml` with
   `nan` / `inf` / `-inf` / a negative literal → `ValueError` matching the key via `from_toml_file`
   (the actual load boundary the note mandates).
3. **`test_duration_bool_and_string_still_raise_type_error_first`**: `True`, `"thirty"`, `None`(direct)
   → `TypeError` matching the key for all five (type guard precedes range; the existing contract).
4. **`test_all_five_durations_accept_zero_and_positive_int_and_float`**: `0`, `0.0`, `1`, `2.5`,
   `3600`, `1800.0` load for every field; `0` stays int (idle-disable kept: `auto_stop_idle_seconds=0`
   and `auto_unload_idle_seconds=0` are the documented "disabled" values); types preserved.
5. **`test_duration_very_large_int_loads_without_overflow_error`**: `10**400` (direct) and a 400-digit
   TOML integer (file) → LOAD (no `OverflowError`, no `ValueError`) — the architecture note's explicit
   requirement. (RED if the consolidated loop naively calls `math.isfinite` on ints.)
6. **`test_durations_have_no_upper_bound`** — the existing test (extend it to all five names; or leave
   it and add the new fields to the new test 4).
7. Keep green: `test_post_speech_durations_reject_negative_inf_nan`,
   `test_post_speech_durations_boundaries_load_types_preserved`, the lite round-trip/wrong-type tests
   (:439, :658, :664), and `tests/test_config_repo_default.py` (defaults untouched → parity holds).
8. **Shipped defaults load**: `AsrConfig()` still yields 0.6 / 0.8 / 0.15 / 30.0 / 1800.0 (covered by
   `test_defaults_match_prd_4_5` + repo-default parity — run them, don't duplicate).

## 7. Docs (Mode A)

- `config.toml` :44-46: append to each of the three unguarded lines the same range note the two
  silence lines already carry (":41/:42" style): `Range: finite, >= 0 seconds — no upper bound;
  negatives/inf/nan are rejected at load.` — keep `0 disables` on the two idle lines; VALUES unchanged.
- `AsrConfig.__post_init__` docstring: state the uniform contract (all five durations: int/float,
  bool excluded, finite, nonnegative, no upper bound, zero valid; type guard → `TypeError`, value
  guard → `ValueError`; int-aware finiteness — no `OverflowError`).

## 8. Scope boundaries

- **S1 (parallel, "Implementing")**: edits `FeedbackConfig.__post_init__` (state_file str guard) and
  `FilterConfig.__post_init__` (min_chars ≥ 0) + their config.toml lines (:72, :80) + its test
  section. My edit is confined to `AsrConfig.__post_init__`'s range loop + config.toml :44-46 + a new
  test section. Disjoint methods, disjoint TOML lines, disjoint test sections (both append to
  tests/test_config.py — additive).
- **S3 (downstream)**: language/compute_type value validation in the SAME `__post_init__` (the string
  loop) — "consumes the same validation boundary without changing numeric behavior"; my change leaves
  the string/bool loops untouched.
- UNCHANGED: the type loop, `math` import (already present), the message text, defaults, `from_toml`/
  `from_toml_file`, `test_config_repo_default.py`.

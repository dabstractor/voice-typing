# Research — P1.M3.T1.S2: `[output].graceful_stop` as a deprecated alias of `[asr].graceful_stop`

Verified 2025-12-16 against the live tree. Baseline `tests/test_config.py`: 160 passed.

## 1. The facts (verified)

- **Real key:** `AsrConfig.graceful_stop: bool = False` (config.py:126); type-guarded as a GENUINE bool in
  `AsrConfig.__post_init__` (config.py:205-208 → `TypeError "[asr] graceful_stop expects bool, got …"`,
  BUG-007). README documents `asr.graceful_stop` (:102, :188, :368-373, :415, :614).
- **PRD §4.5 sample** (human-owned; DO NOT EDIT): `[output]` header at PRD.md:378, `graceful_stop = false`
  at :381 — a misplaced key. Copying it verbatim reaches the unknown-key gate.
- **No existing load-time warning channel** in `voice_typing/` (`grep -rn "import warnings\|warnings.warn\|
  DeprecationWarning"` → empty). The module uses `logging` elsewhere (`logger` in daemon.py), but config.py
  has NO logger and no warnings usage → the contract's default applies: **`warnings.warn(..., DeprecationWarning)`**.
- **`_overlay` today** (config.py:688-694): Mapping check (`TypeError`) → `section_cls(**section)`.
  S1 (P1.M3.T1.S1, in parallel) inserts the unknown-key `ValueError` gate right before `section_cls(**section)`
  and keeps it "an isolated block" explicitly so THIS task can carve the alias out "before the unknown-set
  computation".
- **`from_toml` structure:** the BUG-006 table gate runs FIRST (`set(data) - _KNOWN_TABLES`), then the
  nested `_overlay`, then `cls(asr=_overlay(AsrConfig,"asr"), output=_overlay(OutputConfig,"output"), …)`
  — `asr` is overlaid BEFORE `output` (evaluation order of the kwargs).
- **AsrConfig known set** (field order): `lite_model, language, device, compute_type,
  post_speech_silence_duration, lite_post_speech_silence_duration, context_prompt,
  realtime_processing_pause, auto_stop_idle_seconds, auto_unload_idle_seconds, graceful_stop`.
- **pyproject has `[tool.pytest.ini_options]` (:29) with NO `filterwarnings`** → DeprecationWarning is not
  an error; `pytest.warns(DeprecationWarning)` catches it regardless.

## 2. Where the alias handling goes (the S1 carve-out)

Put it in `from_toml` AFTER the BUG-006 table gate and BEFORE the `cls(asr=_overlay(...), ...)` call —
operating on a **normalized copy** of `data` (never the caller's mapping):

```python
data = _absorb_deprecated_output_graceful_stop(data)   # returns a plain dict copy
```
Then `_overlay` reads from the normalized dict, so the S1 gate (which computes `set(section) - set(known)`
inside `_overlay`) never sees `graceful_stop` under `[output]`. This keeps S1's gate byte-identical and
isolated — the carve-out happens upstream, not inside the gate.

Rules (the contract):
1. `[output]` has `graceful_stop` and `[asr]` does NOT → move the value onto `[asr]`, drop it from `[output]`,
   warn ONCE.
2. BOTH set → `[asr]` wins; drop the `[output]` copy; warn ONCE (same message).
3. `[output]` has it but `[output]` is not a Mapping → leave it for the existing Mapping `TypeError`
   (don't touch a malformed table; the alias must not mask that error).
4. Neither → no warning, no change.
5. The moved value is then validated by `AsrConfig.__post_init__` exactly like any `asr.graceful_stop`
   (a quoted `"false"` → the existing `TypeError`; a bare `false` → fine). If `[asr]` already had a
   wrong-typed value AND `[output]` had one, `[asr]`'s wins and is what raises.

Message (exactly ONE warning; wording from the contract):
`"[output].graceful_stop is deprecated; use [asr].graceful_stop — the value is applied"`
(`DeprecationWarning`, `stacklevel=2`).

## 3. Tests (tests/test_config.py; `pytest.warns`)

| Test | Input | Asserts |
|---|---|---|
| `test_output_graceful_stop_alias_loads_with_one_warning` | `{"asr": {"language": "en"}, "output": {"graceful_stop": False}}` (the PRD sample shape) | `cfg.asr.graceful_stop is False`; `cfg.output == OutputConfig()` (no stray attr); exactly ONE `DeprecationWarning` whose message contains `[output].graceful_stop is deprecated` and `[asr].graceful_stop` |
| `test_output_graceful_stop_alias_via_prd_sample_file` | tmp file with `[asr]\nlanguage="en"\n[output]\ngraceful_stop=false\n` → `VoiceTypingConfig.load(path)` | same value + ONE warning (the contract's OUTPUT: `load()` of the sample succeeds) |
| `test_output_graceful_stop_alias_asr_wins_when_both_set` | `{"asr": {"graceful_stop": True}, "output": {"graceful_stop": False}}` | `cfg.asr.graceful_stop is True`; ONE warning |
| `test_output_graceful_stop_alias_no_warning_when_neither_set` | `{"asr": {"language": "en"}, "output": {"backend": "ydotool"}}` + `warnings.catch_warnings(record=True)` + `simplefilter("always")` | zero warnings of any category from `from_toml` |
| `test_output_graceful_stop_alias_wrong_type_still_raises` | `{"output": {"graceful_stop": "false"}}` | `pytest.raises(TypeError, match="graceful_stop")` — the moved value is type-validated (BUG-007 path) |
| `test_output_graceful_stop_alias_does_not_mask_non_table_output` | `{"asr": {}, "output": "not-a-table"}` | `TypeError` matching `must be a TOML table` (the Mapping check still fires) |
| `test_output_graceful_stop_alias_does_not_mutate_caller_mapping` | build a dict, call `from_toml`, assert the dict is unchanged (`"graceful_stop" in d["output"]`) | the normalization works on a copy |

Note on counting: `pytest.warns(DeprecationWarning)` as a context yields `record`; assert `len(record) == 1`
so a double-warning regression (e.g. warning in both the both-set and move branches, or once per table
pass) fails the test.

## 4. Docs (Mode A) — README.md

The config-table row `| `asr.graceful_stop` | `false` | … |` is at README.md:614; the prose block
:368-373 ("Stop is IMMEDIATE by default (`asr.graceful_stop = false`, Rev 3) … `asr.graceful_stop`.")
is the "near the rows" anchor. Add ONE sentence after :373's paragraph: `[output].graceful_stop` is
accepted as a deprecated alias of `[asr].graceful_stop` and logs a warning. (Em-dash voice; backticks.)
Do NOT touch README:640-641 (S1 records the `TypeError`→`ValueError` note for P1.M5.T2.S1).

## 5. Scope

- EDIT: `voice_typing/config.py` (+ `import warnings`; the `_absorb_…` helper + ONE call in `from_toml`;
  docstring line), `tests/test_config.py` (+7 tests), `README.md` (+1 sentence).
- NOT: PRD.md (the :378-381 sample is human-owned — note in the subtask report), daemon.py, ctl.py,
  config.toml, test_daemon.py (S1's files), typing/textproc (M4).
- Coordination with S1 (parallel, same file `config.py`): S1 edits the import line (`fields`), the
  `_overlay` body (the gate), the table-gate exception, and the docstring. THIS task adds a SEPARATE
  import (`warnings`), a module-level helper ABOVE `VoiceTypingConfig`, ONE line in `from_toml` right
  before the `return cls(...)` (after the table gate), and ONE docstring sentence. If S1 has landed,
  apply on top; if not, the edits are non-overlapping anchors either way. Re-verify both after.

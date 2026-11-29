# PRP — P1.M2.T1.S3: Validate ASR language and compute-type spellings offline

## Goal

**Feature Goal**: Close the BUG-004 free-form-enum gap: `AsrConfig.language` and `AsrConfig.compute_type` are type-checked (`str`) but accept any value (`"float8"`, `"zzz"`) and only fail at first arm inside faster-whisper/CTranslate2. Add **load-time value validation from version-sourced static tables** — CTranslate2 **4.8.1** compute-type spellings (10 documented values + the parser alias `float`) and faster-whisper **1.2.1** `_LANGUAGE_CODES` (the exact multilingual list, incl. `yue`) plus the existing `""` auto-detection — rejecting anything else with a **field-named `ValueError`** placed **after** the existing `TypeError` guards. No `language="auto"` alias, no case normalization, no model-package loading, no model/language combination enforcement, no device-fallback change. Runtime selection is untouched.

**Deliverable** (1 source + 1 TOML-comment + 1 test file; TDD):
1. `voice_typing/config.py` — (a) module-level `_CT2_COMPUTE_TYPES: frozenset[str]` and `_FW_LANGUAGE_CODES: frozenset[str]` with comments citing version + upstream source path; (b) two value checks appended at the END of `AsrConfig.__post_init__` (after the `device` ValueError) — disjoint from S2's in-flight duration-loop edit; (c) Mode A docstrings on both fields (accepted spellings/source, `""` detection, hardware/CPU caveats).
2. `config.toml` — Mode A comment refresh on `language` (@:38) and `compute_type` (@:40).
3. `tests/test_config.py` — additive: representative aliases/codes accepted, typos rejected (field-named), `""` accepted, `"auto"` for language rejected, non-str still TypeError (ordering), shipped `config.toml` parity.

**Success Definition**:
- (a) `compute_type` ∈ `{default, auto, int8, int8_float32, int8_float16, int8_bfloat16, int16, float16, float32, bfloat16, float}` loads; `float8`, `zzz`, `"float16 "` (no trimming) → `ValueError` naming `[asr] compute_type`.
- (b) `language` ∈ faster-whisper 1.2.1 `_LANGUAGE_CODES` ∪ {`""`} loads (incl. `yue`, `en`); `zzz`, `auto`, `EN` → `ValueError` naming `[asr] language`.
- (c) A non-str value for either field still raises the existing `TypeError` (type check precedes value check).
- (d) The shipped `config.toml` (`en`, `float16`) loads unchanged; CPU int8 fallback, `cuda_check`, and `prompt_engine`'s `language or None` forwarding untouched; no ASR package imported at config load (test-pinned).
- (e) `timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q` green; only the 3 files change.

## User Persona

**Target User**: the operator editing `config.toml`; a typo now fails at daemon load with a clear message instead of at first arm inside faster-whisper.
**Use Case**: `compute_type = "float8"` → `ValueError: [asr] compute_type must be one of … (CTranslate2 4.8.1), got 'float8'` before any model/GPU work.
**Pain Points Addressed**: mistyped enums surfacing as runtime failures far from the config mistake (PRD §4.5 / BUG-004's load-time contract).

## Why

- **BUG-004 (Minor) part 4**: "Free-form enums `asr.compute_type`/`asr.language` accept arbitrary strings ('float8', 'zzz') and only fail at first arm inside faster-whisper."
- **Architecture prescription** (prompt_and_config.md :16-17): "Use pure version-sourced vocabularies, not eager imports of ASR libraries, network, device probing, or model-specific capability checks." CTranslate2 docs omit the parser alias `float`; Whisper's multilingual list includes `yue` — both must be accepted.
- **Cohesion**: S1/S2 close the other BUG-004 gaps in the same `__post_init__`; this item finishes the enum half without touching their regions.

## What

- Static frozensets in `config.py` (version-pinned, source-cited); two membership checks; `ValueError` with field name + accepted-set hint (bounded: name the source, not a giant list — e.g. "must be a CTranslate2 4.8.1 compute type (e.g. float16, int8, auto, float)").
- Everything else byte-identical: the str `TypeError` loop, `device` check, S2's duration guards, `cuda_check`, runtime selection.

### Success Criteria

- [ ] `_CT2_COMPUTE_TYPES` (11 values incl. `float`) and `_FW_LANGUAGE_CODES` (verbatim 1.2.1 list) exist with source comments.
- [ ] `__post_init__` rejects invalid `compute_type`/`language` with field-named `ValueError`, after the TypeError guards.
- [ ] `""` language accepted; `"auto"` language rejected; no trimming/case-folding.
- [ ] Tests cover accept/reject matrices, ordering, and shipped-config parity; no ASR import at load.
- [ ] `config.toml` comments + field docstrings updated (Mode A); only 3 files change.

## All Needed Context

### Context Completeness Check

_Pass._ The exact accepted spellings (with the two documented gotchas), the source anchors, the `__post_init__` layout and the `device` ValueError precedent, S2's disjoint region, the test conventions, and every preserved behavior are pinned.

### Documentation & References

```yaml
- url: https://github.com/OpenNMT/CTranslate2/blob/v4.8.1/docs/quantization.md#L52-L103
  why: "The 10 documented compute types: default, auto, int8, int8_float32, int8_float16, int8_bfloat16, int16,
        float16, float32, bfloat16."
  critical: "The docs OMIT the runtime parser alias `float` — accepted by str_to_compute_type in
             https://github.com/OpenNMT/CTranslate2/blob/v4.8.1/src/types.cc (confirmed by source read). Include it."
- url: https://github.com/SYSTRAN/faster-whisper/blob/v1.2.1/faster_whisper/tokenizer.py#L219
  why: "`_LANGUAGE_CODES` — the EXACT list to copy verbatim into the frozenset (NOT ISO-639-1-only)."
  critical: "Includes `yue`; copy the full list exactly — do not hand-write from memory."
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/prompt_and_config.md
  why: ":3 lock pins (CTranslate2 4.8.1, faster-whisper 1.2.1); :16-17 the prescription + both gotchas + the
        'do not' list (no auto alias, no normalization, no model-capability checks, no device changes)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M2T1S3/research/asr_spellings.md
  why: "Distilled current-code anchors, the device-ValueError precedent, S2's disjoint region, design decisions."
- file: voice_typing/config.py
  why: "AsrConfig @:51 (language @:57, compute_type @:59); __post_init__ @:86 — numeric loop (S2 edits),
        str TypeError loop @:125, device ValueError @:156 = the precedent to mirror; APPEND after it."
  gotcha: "ValueError must come AFTER the TypeError guards; do not touch the numeric loop (S2 in flight)."
- file: config.toml
  why: "language comment @:38, compute_type comment @:40 — Mode A refresh with accepted spellings + source."
- file: tests/test_config.py
  why: "test_invalid_device_value_raises @:455 / test_valid_device_values_load @:462 — mirror naming + the
        temp-TOML load pattern; existing wrong-type tests show the TypeError assertion style."
  gotcha: "Pure tables + temp TOML only; assert `sys.modules` has no faster_whisper/ctranslate2 after load."
- file: tests/test_config_repo_default.py
  why: "Shipped-config parity suite — must stay green (en + float16 validate)."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/config.py        # EDIT: 2 frozensets + 2 value checks + 2 field docstrings
config.toml                   # EDIT: language/compute_type comments (Mode A)
tests/test_config.py          # EDIT: additive accept/reject matrix + parity
```

### Desired Codebase tree with files to be added and responsibility of file

```bash
voice_typing/config.py        # + _CT2_COMPUTE_TYPES, _FW_LANGUAGE_CODES (version-pinned, source-cited)
                              # + compute_type/language ValueError checks at the END of AsrConfig.__post_init__
config.toml                   # comments: accepted spellings/source; '' detection; hardware/CPU caveat
tests/test_config.py          # + spelling matrix, ordering ('auto' lang rejected, TypeError first), parity
```

### Known Gotchas of our Codebase & Library Quirks

```python
# CRITICAL #1 — COPY THE LISTS, DON'T RECALL THEM. CTranslate2 4.8.1 docs list 10 values but the parser ALSO
#   accepts `float`; faster-whisper 1.2.1 includes `yue`. Missing either = a false rejection at load.
# CRITICAL #2 — '' IS VALID FOR language (auto-detection; prompt_engine forwards `language or None`). Do NOT
#   add an 'auto' string, trim, or case-fold — 'EN' and 'auto' must be REJECTED.
# CRITICAL #3 — ORDER: TypeError (non-str) fires first via the existing loop; the new ValueErrors go LAST in
#   __post_init__ (after the device check) so S2's duration-loop edit stays untouched.
# CRITICAL #4 — NO EAGER ASR IMPORTS. Pure frozensets in config.py; never import faster_whisper/ctranslate2
#   to discover vocabulary; no network/model/hardware probes. Test-pinned via sys.modules.
# CRITICAL #5 — DON'T TOUCH runtime selection: cuda_check/CPU int8 fallback, device check, model filename/
#   language combos are out of scope. Bump both tables when uv.lock bumps (comment says so).
# CRITICAL #6 — Field-named, bounded messages: name the field + the source version + a few examples; don't
#   dump the whole language list into the error string.
# Discipline: full paths + functional `timeout` on every command (AGENTS.md); pytest>=9.1.1; no ruff/mypy.
```

## Implementation Blueprint

### Data models and structure

```python
# voice_typing/config.py (module level, near AsrConfig)
_CT2_COMPUTE_TYPES = frozenset({  # CTranslate2 4.8.1 docs/quantization.md#L52-L103 …
    "default", "auto", "int8", "int8_float32", "int8_float16", "int8_bfloat16",
    "int16", "float16", "float32", "bfloat16",
    "float",  # …+ runtime parser alias (src/types.cc str_to_compute_type), omitted by the docs
})
_FW_LANGUAGE_CODES = frozenset({ ... })  # verbatim faster-whisper 1.2.1 tokenizer.py#L219 _LANGUAGE_CODES (incl. "yue")
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: ADD failing tests FIRST (RED) — additive section in tests/test_config.py (temp TOML via the existing
  pattern; mirror test_invalid_device_value_raises / test_valid_device_values_load naming).
  - compute_type ACCEPT: default, auto, int8, int8_float16, int16, float16, float32, bfloat16, float (alias),
    int8_bfloat16, int8_float32. REJECT (ValueError, message contains "[asr] compute_type"): float8, zzz,
    "float16 " (no trim), "Float16" (no case-fold).
  - language ACCEPT: en, yue, de, "" (auto-detect). REJECT (ValueError, "[asr] language"): zzz, auto, EN, " en".
  - ORDERING: compute_type=123 / language=None still raise TypeError (not ValueError).
  - PURITY: after VoiceTypingConfig.from_toml_file() assert "faster_whisper" not in sys.modules and
    "ctranslate2" not in sys.modules.
  - PARITY: the repo's shipped config.toml loads; asr.language=="en", asr.compute_type=="float16".
  - RUN (RED): timeout 300 .venv/bin/python -m pytest tests/test_config.py -q -k 'compute_type or language'
    → reject cases fail (no value checks today).

Task 2: EDIT voice_typing/config.py — tables + checks (GREEN).
  - Add the two frozensets (Task-blueprint text) with source-cited comments + "bump with uv.lock" note.
  - APPEND at the END of AsrConfig.__post_init__ (after the device ValueError):
      if self.compute_type not in _CT2_COMPUTE_TYPES:
          raise ValueError(f"[asr] compute_type must be a CTranslate2 4.8.1 compute type "
                           f"(e.g. float16, int8, auto, float), got {self.compute_type!r}")
      if self.language != "" and self.language not in _FW_LANGUAGE_CODES:
          raise ValueError(f"[asr] language must be a faster-whisper 1.2.1 language code (e.g. en, de, yue) "
                           f"or \"\" for auto-detection, got {self.language!r}")
  - Field docstrings/comments (Mode A) on `language` and `compute_type`.
  - DO NOT: touch the numeric loop (S2), the str TypeError loop, the device check, cuda_check, runtime paths.

Task 3: EDIT config.toml comments (Mode A) — language: accepted = faster-whisper 1.2.1 codes (e.g. en, es, fr,
  de, yue) or "" for auto-detection; compute_type: accepted = CTranslate2 4.8.1 set incl. the float alias; CPU
  path always int8 (cuda_check) regardless of this key.

Task 4: VALIDATE.
  - timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q
  - git status --short → ONLY voice_typing/config.py, config.toml, tests/test_config.py.
```

### Implementation Patterns & Key Details

```python
# PATTERN — mirror the device precedent (config.py:156): ValueError AFTER the TypeError loop; field-named.
if self.compute_type not in _CT2_COMPUTE_TYPES:          # type is str by here
    raise ValueError(f"[asr] compute_type must be a CTranslate2 4.8.1 compute type "
                     f"(e.g. float16, int8, auto, float), got {self.compute_type!r}")
if self.language != "" and self.language not in _FW_LANGUAGE_CODES:
    raise ValueError(f"[asr] language must be a faster-whisper 1.2.1 language code (e.g. en, de, yue) "
                     f'or "" for auto-detection, got {self.language!r}')
```

### Integration Points

```yaml
PARALLEL — P1.M2.T1.S2 (in flight): edits ONLY the numeric duration loop in __post_init__. This item appends
  after the device check — no overlapping lines. Find the device ValueError by its message text, not a line no.
UNCHANGED: cuda_check.py, prompt_engine.py (language or None), recorder_host/daemon runtime selection,
  device fallback, filter/feedback sections, every default value.
```

## Validation Loop

> Run from `/home/dustin/projects/voice-typing`. Full paths + functional `timeout` (AGENTS.md). Pure CPU, hermetic.

### Level 1: Syntax & shape

```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python -m py_compile voice_typing/config.py
grep -nE '^_(CT2_COMPUTE_TYPES|FW_LANGUAGE_CODES)' voice_typing/config.py        # both tables present
grep -nE '^import|^from' voice_typing/config.py | grep -iE 'faster_whisper|ctranslate2'  # EXPECTED: none
```

### Level 2: The contract (unit)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_config.py -q -k 'compute_type or language'
# Expected: all pass. A missing `float`/`yue` acceptance or a rejection of "" = wrong table / wrong guard.
```

### Level 3: No regression (neighbors)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q
# Expected: 0 failures — S1/S2 guards, device check, defaults, and shipped-config parity untouched.
```

### Level 4: Scope guard

```bash
cd /home/dustin/projects/voice-typing && git status --short
# Expected: ONLY voice_typing/config.py, config.toml, tests/test_config.py.
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: compiles; both tables present; no ASR imports in config.py.
- [ ] L2: spelling matrix green (11 compute types incl. `float`; languages incl. `yue` + `""`; typos rejected).
- [ ] L3: full config suites green (TypeError ordering, device, durations, parity).
- [ ] L4: only 3 files changed.

### Feature Validation
- [ ] `float8`/`zzz` → field-named `ValueError` at load; `float`/`yue`/`""` accepted; `auto`/`EN` for language rejected.
- [ ] Shipped `config.toml` loads unchanged; CPU int8 fallback and `language or None` forwarding untouched.

### Code Quality Validation
- [ ] Tables version-pinned with source comments + bump note; Mode A docstrings + config.toml comments updated.
- [ ] No trimming/case-folding/aliases; no model-capability or device logic; S2's region untouched.

## Anti-Patterns to Avoid

- ❌ Don't hand-write the lists from memory — copy `_LANGUAGE_CODES` verbatim and include CT2's `float` alias.
- ❌ Don't add `language="auto"`, trim whitespace, or case-fold — `""` is the only auto-detection spelling.
- ❌ Don't import faster-whisper/CTranslate2 (or probe devices/models/network) to validate config.
- ❌ Don't raise ValueError before the TypeError guards, or touch S2's duration loop / the device check.
- ❌ Don't enforce model-name/language combinations or alter cuda_check/CPU fallback.
- ❌ Don't run pytest without `timeout`; don't dump the full language list into error strings.

## Confidence Score

**9/10** — a two-table, two-guard append with verbatim upstream sources, both documented gotchas (`float`,
`yue`), the exact `__post_init__` layout, the `device` precedent, and the test conventions pinned; S2's
parallel edit is provably disjoint. The −1: the faster-whisper list must be transcribed exactly (≈100 codes)
— the PRP says copy verbatim from the pinned URL and test-pins `yue` + several codes, but an unnoticed
transcription slip in an untested code would surface as a false rejection.

# PRP — P1.M2.T1.S2 (BUG-004): Enforce finite nonnegative ASR durations

## Goal

**Feature Goal**: Close the BUG-004 duration gap: `AsrConfig.__post_init__` validates the TYPE of all five numeric duration fields but enforces finite/nonnegative VALUES only for the two post-speech silence fields — so `[asr] realtime_processing_pause = -0.15`, `auto_stop_idle_seconds = nan`, `auto_unload_idle_seconds = inf` all LOAD today and surface as runtime failures (`nan` makes every idle comparison false-y → immediate auto-stop; a negative pause goes to RealtimeSTT's sleep; `inf` never fires). Consolidate the range guard to **all five** durations (`post_speech_silence_duration`, `lite_post_speech_silence_duration`, `realtime_processing_pause`, `auto_stop_idle_seconds`, `auto_unload_idle_seconds`): consistently enforce **finite, nonnegative int/float, bool excluded**, with a field-named `ValueError` (type guard stays first → `TypeError`), and — the one non-obvious requirement — an **int-aware finiteness check so a very large TOML integer never leaks an `OverflowError`** from validation. Preserve units, zero (idle-disable), normal ints/floats (never coerced), the shipped defaults, no upper bound, and the exact existing error message (so S3 consumes the same boundary).

**Deliverable** (2 source/doc files + 1 test file; TDD):
1. `voice_typing/config.py` — `AsrConfig.__post_init__`: replace the two-name range loop with a five-name loop using the int-aware check `(isinstance(_v, float) and not math.isfinite(_v)) or _v < 0` and the IDENTICAL message text; update the comment + docstring (Mode A). The type loop, string loop, and bool guards are untouched.
2. `config.toml` — the three cadence/idle lines (:44-46) gain the same inline range note the two silence lines already carry (Mode A); values unchanged.
3. `tests/test_config.py` — an additive "BUG-004 (P1.M2.T1.S2): all five durations" section: parameterized real-TOML negative / `nan` / `±inf` / bool / zero / positive cases through direct construction, `from_toml`, AND `from_toml_file`, plus the very-large-int no-`OverflowError` case; existing silence-boundary coverage kept green.

**Success Definition**:
- (a) For EACH of the five fields: negative (`-0.5`, `-1`), `float("nan")`, `float("inf")`, `float("-inf")` → `ValueError` whose message names the field — via direct `AsrConfig(**{k: bad})`, `from_toml`, and a real `from_toml_file` on a tmp `.toml` containing `nan`/`inf`/`-inf`/a negative literal.
- (b) `True`, `"thirty"`, `None` (direct only) → the EXISTING field-named `TypeError` for all five (type guard precedes range).
- (c) `0`, `0.0`, `1`, `2.5`, `3600`, `1800.0` load for every field; `0` stays `int` (never coerced); `auto_stop_idle_seconds = 0` / `auto_unload_idle_seconds = 0` remain the documented "disabled" values.
- (d) `10**400` (direct) and a 400-digit TOML integer (file) LOAD — no `OverflowError`, no `ValueError` (ints are finite by definition; no upper bound).
- (e) The message text `"[asr] {name} must be a finite nonnegative number of seconds, got {v!r}"` is byte-identical to today's; the two existing silence tests (`test_post_speech_durations_reject_negative_inf_nan`, `test_post_speech_durations_boundaries_load_types_preserved`, `test_durations_have_no_upper_bound`) stay green unchanged.
- (f) `timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q` → 0 failures (S1's additions included); only `voice_typing/config.py`, `config.toml`, `tests/test_config.py` change (S1 edits the same files' OTHER regions — coordinate; see Boundaries).

## User Persona

**Target User**: the user who typos `config.toml` (e.g. `auto_stop_idle_seconds = nan` or a negative pause). **Use Case**: `systemctl --user start voice-typing` after a config edit. **Pain Points Addressed**: today the daemon starts "fine" and the mistake surfaces far away (immediate auto-stop arming, a negative sleep handed to RealtimeSTT, an idle clock that never fires); after this, `daemon.py::main`'s existing config-load catch reports a clear field-named `ValueError` at startup. DOCS: Mode A — the `config.toml` inline comments (the user-facing reference) + the `AsrConfig` validation docstring.

## Why

- **PRD §4.5 / BUG-007's contract**: "a typo'd config must surface loudly at load." The per-key fuzz (BUG-004 item 2) found the three cadence/idle fields still accept `nan`/`inf`/negatives; the architecture note prescribes: "all five duration fields … require finite/nonnegative int/float, excluding bool. Preserve units, zero idle-disable, defaults and no arbitrary upper limit. Both silence fields are already guarded; consolidate with the same field-aware error style."
- **`nan` is actively dangerous, not just wrong**: `time.monotonic() - ts < nan` is always False, so `_maybe_auto_stop` disarms on its very first tick after arm — a silent "dictation stops instantly" failure with no error anywhere.
- **The `OverflowError` leak is real**: `math.isfinite(10**400)` raises `OverflowError: int too large to convert to float` (verified live). A naive consolidation (calling `isfinite` on all five) would turn a legitimate "very long idle" TOML integer into an unexpected exception class that `main`'s catch does not present as a config error. The note calls this out explicitly; the fix must be int-aware.
- **S3 depends on this boundary**: "P1.M2.T1.S3 consumes the same validation boundary without changing numeric behavior" — S3 adds language/compute_type value checks in the same `__post_init__`; the numeric loop must be final and uniform first.

## What

One loop body change in `AsrConfig.__post_init__` (two names → five, int-aware), three config.toml comments, one additive test section. No default, type, unit, or coercion change.

### Success Criteria

- [ ] All five durations reject negative/`nan`/`inf`/`-inf` with a field-named `ValueError` (direct + `from_toml` + real `from_toml_file`).
- [ ] Bool/str/None still raise the field-named `TypeError` first for all five.
- [ ] Zero (int + float), positive ints/floats, and very large ints load; int-ness preserved; zero idle-disable kept; no upper bound.
- [ ] No `OverflowError` can escape validation for any int input (the `10**400` test).
- [ ] Error message text unchanged; existing silence tests + repo-default parity green; defaults 0.6/0.8/0.15/30.0/1800.0 unchanged.
- [ ] config.toml :44-46 carry the range note; docstring documents the uniform contract (Mode A).
- [ ] Both config suites green; only the 3 files change.

## All Needed Context

### Context Completeness Check

_Pass._ The exact current `__post_init__` loops (verbatim, with line numbers), the verbatim prescription, the empirically verified `OverflowError` trap and its int-aware remedy, the TOML value space (`nan`/`inf`/`-inf`/`+inf` native floats; ints stay int; `None` not a TOML value), the existing tests to mirror/keep green, the replacement loop code, and the S1/S3 boundaries are all below + in the research note.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M2T1S2/research/asr_duration_range_validation.md
  why: "§1 the gap (which loop guards what; live repro). §2 the prescription. §3 THE OverflowError trap (verified) +
        the int-aware remedy. §4 the TOML value space. §5 the verbatim replacement loop. §6 the test matrix. §7 docs.
        §8 scope."
  section: "§3, §5, §6 are load-bearing."
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/prompt_and_config.md
  why: ":15 the authoritative line (quoted in Why) incl. 'Very large int conversion should not leak an unexpected
        OverflowError from validation' and 'Preserve units, zero idle-disable, defaults and no arbitrary upper limit';
        :18 'Assert actual TOML load boundaries in tests/test_config.py, preserving tests/test_config_repo_default.py'."
- file: voice_typing/config.py
  why: "AsrConfig @51; __post_init__ @86-150: the TYPE loop @104-114 (all five names — UNCHANGED, runs first); the
        RANGE loop @120-125 (ONLY the two silence names — REPLACE with the five-name int-aware loop); the string loop
        @127-133 and the context_prompt/graceful_stop bool guards @135-150 (UNCHANGED — S3 edits the string loop's
        VALUE checks later). `math` is already imported (used by the current range loop)."
  critical: "Keep the message f-string byte-identical: f\"[asr] {_name} must be a finite nonnegative number of seconds,
             got {_v!r}\". Do NOT call math.isfinite on an int (OverflowError). Do NOT reorder: type loop → range loop
             → string loop."
  gotcha: "The type loop already excludes bool, so by the time the range loop runs _v is a genuine int/float — the
           int-aware check is safe. `None` never reaches the range loop (TypeError first)."
- file: config.toml
  why: ":41 post_speech_silence_duration and :42 lite_post_speech_silence_duration ALREADY carry 'Range: finite, >= 0
        seconds — no upper bound; negatives/inf/nan are rejected at load (BUG-007).' :44 realtime_processing_pause,
        :45 auto_stop_idle_seconds (ends '0 disables.'), :46 auto_unload_idle_seconds (ends '0 disables (models stay
        resident until quit).') carry NO range note — append the same note (cite BUG-004); keep '0 disables'; keep the
        VALUES 0.15 / 30.0 / 1800.0 byte-identical (test_config_repo_default parity)."
- file: tests/test_config.py
  why: "The existing silence tests to MIRROR and keep green: test_post_speech_durations_reject_negative_inf_nan (:862),
        test_post_speech_durations_boundaries_load_types_preserved (:870 — pins int-ness), test_durations_have_no_
        upper_bound (:883), the lite round-trip/wrong-type tests (:439/:658/:664). S1's new section (state_file/min_chars)
        uses the same parametrized direct+from_toml+file style — mirror it. AsrConfig/VoiceTypingConfig are imported."
  pattern: "for key in ALL_FIVE: for bad in (-0.5, -1, float('inf'), float('-inf'), float('nan')): with pytest.raises(
            ValueError, match=key): AsrConfig(**{key: bad}); VoiceTypingConfig.from_toml({'asr': {key: bad}}) — plus a
            from_toml_file leg via tmp_path for the TOML-native literals."
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M2T1S1/PRP.md   # THE SIBLING CONTRACT (parallel, Implementing)
  why: "S1 edits FeedbackConfig.__post_init__ (state_file str guard), FilterConfig.__post_init__ (min_chars >= 0),
        config.toml :72/:80, and APPENDS a test section. It explicitly says: 'no AsrConfig edits (durations/language/
        compute_type are S2/S3)'. Its Integration Points name THIS task as the durations sibling."
  critical: "Same three FILES, disjoint REGIONS: S1 = Feedback/Filter __post_init__ + toml :72/:80; S2 (this) = AsrConfig
             __post_init__ range loop + toml :44-46. Both append test sections — additive, no overlap. Find the range
             loop by its text anchor (the two-name tuple), not by line number (S1 shifts lines)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/prd_snapshot.md   # h2.3/h3.3 Issue 2 (BUG-004) item (2) — the repro
```

### Current Codebase tree (relevant slice)

```bash
/home/dustin/projects/voice-typing/
├── voice_typing/config.py    # EDIT: AsrConfig.__post_init__ range loop (2 names → 5, int-aware) + comment/docstring.
│                             #   Type loop, string loop, bool guards, Feedback/Filter __post_init__ (S1's) UNTOUCHED.
├── config.toml               # EDIT: :44-46 inline range notes (Mode A). Values UNCHANGED.
└── tests/test_config.py      # EDIT (append): the "all five durations" section. Existing silence tests UNTOUCHED.
# tests/test_config_repo_default.py UNTOUCHED (defaults unchanged → parity holds automatically).
```

### Desired Codebase tree with files to be changed

```bash
voice_typing/config.py    # EDIT — AsrConfig.__post_init__: consolidated five-field int-aware range loop + docs.
config.toml               # EDIT — :44/:45/:46 comments gain the range note (no value change).
tests/test_config.py      # APPEND — BUG-004 S2 duration section (parametrized; direct/from_toml/from_toml_file).
# NOTHING ELSE. (Feedback/Filter guards + toml :72/:80 = S1; language/compute_type values = S3.)
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — NEVER CALL math.isfinite ON AN INT. math.isfinite(10**400) raises OverflowError ("int too large to
#   convert to float") — a non-contract exception that main's config catch would surface as a raw traceback. An int is
#   finite BY DEFINITION; only floats can be inf/nan. Use the int-aware form:
#       if (isinstance(_v, float) and not math.isfinite(_v)) or _v < 0: raise ValueError(...)
#   (The type loop already guarantees _v is int|float here; bool was rejected.) A huge int LOADS (no upper bound).

# CRITICAL #2 — TYPE GUARD FIRST, THEN RANGE. The existing five-name TYPE loop stays above the range loop, unchanged:
#   True / "thirty" / None must keep raising the field-named TypeError; only a genuine int/float with a bad value
#   raises ValueError. Do NOT merge the loops (the message classes differ by design — the asr.device precedent).

# CRITICAL #3 — KEEP THE MESSAGE BYTE-IDENTICAL. "[asr] {_name} must be a finite nonnegative number of seconds, got {_v!r}"
#   — the two existing silence tests `match=key` and S3 "consumes the same validation boundary". Only the NAME LIST grows.

# CRITICAL #4 — ZERO IS VALID AND STAYS int. auto_stop_idle_seconds = 0 and auto_unload_idle_seconds = 0 are the DOCUMENTED
#   "disabled" values; realtime_processing_pause = 0 is legal. Never coerce, never reject 0/0.0. TOML ints arrive as
#   Python int (test_post_speech_durations_boundaries_load_types_preserved pins int-ness).

# CRITICAL #5 — TOML VALUE SPACE: tomllib natively parses `nan`, `inf`, `+inf`, `-inf` (→ float) and large integer
#   literals (→ int). So the from_toml_file tests can use the REAL literals — that is the "actual TOML load boundary" the
#   note mandates. `None` is NOT a TOML value → test it only via direct construction. `true` → bool → TypeError (type loop).

# CRITICAL #6 — NO UPPER BOUND. Do not add a maximum (a 3600 s gate / 7200 s idle / 10**400 idle are legitimate); only
#   finiteness + nonnegativity. test_durations_have_no_upper_bound must stay green.

# CRITICAL #7 — SAME FILES AS S1 (PARALLEL), DISJOINT REGIONS. S1 edits FeedbackConfig/FilterConfig __post_init__ +
#   config.toml :72/:80 + its test section. This task edits ONLY AsrConfig.__post_init__'s range loop + config.toml
#   :44-46 + a new test section. Anchor edits by text (the two-name tuple `("post_speech_silence_duration",
#   "lite_post_speech_silence_duration")` in the RANGE loop — note the SAME two names also appear in the TYPE loop's
#   five-name tuple; the range loop is the one whose body raises ValueError with "finite nonnegative").

# GOTCHA #8 — Pure config + tmp TOML only; no clock, ASR, host, or desktop. Full paths + functional `timeout`
#   (AGENTS.md); pytest>=9.1.1; no ruff/mypy; never bare python/pytest (zsh aliases).
```

## Implementation Blueprint

### Data models and structure

No schema change. One loop body in `AsrConfig.__post_init__`:

```python
# BUG-004 / P1.M2.T1.S2 — consolidated duration RANGE loop (replaces the two-silence-names loop):
for _name in (
    "post_speech_silence_duration",
    "lite_post_speech_silence_duration",
    "realtime_processing_pause",
    "auto_stop_idle_seconds",
    "auto_unload_idle_seconds",
):
    _v = getattr(self, _name)
    if (isinstance(_v, float) and not math.isfinite(_v)) or _v < 0:   # int-aware: never isfinite(int)
        raise ValueError(
            f"[asr] {_name} must be a finite nonnegative number of seconds, got {_v!r}"
        )
```

### Implementation Tasks (ordered by dependencies — TDD)

```yaml
Task 0: PREFLIGHT (read-only)
  - Read config.py AsrConfig.__post_init__ (:86-150): confirm the TYPE loop covers all five names (:104-114) and the
    RANGE loop covers only the two silence names (:120-125). Confirm `import math` is present. Note config.toml :41-46.
  - Check S1's progress: if its Feedback/Filter edits have landed, the file has shifted — locate the range loop by TEXT.
  - RUN the repro (RED baseline): a tmp TOML with `realtime_processing_pause = nan` / `auto_unload_idle_seconds = -0.5`
    loads today. EXPECTED: confirmed; no files modified.

Task 1: ADD the failing tests FIRST (RED) — tests/test_config.py, new section beside the silence tests (:862-895):
    # --- BUG-004 (P1.M2.T1.S2): ALL five ASR durations are finite nonnegative -------------------------
    _ALL_DURATIONS = (
        "post_speech_silence_duration", "lite_post_speech_silence_duration",
        "realtime_processing_pause", "auto_stop_idle_seconds", "auto_unload_idle_seconds",
    )

    @pytest.mark.parametrize("key", _ALL_DURATIONS)
    @pytest.mark.parametrize("bad", [-0.5, -1, float("inf"), float("-inf"), float("nan")])
    def test_all_durations_reject_negative_inf_nan(key, bad):
        """A correct TYPE with a bad VALUE -> field-named ValueError, direct AND from_toml (BUG-004 item 2)."""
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
        for bad in (True, "thirty"):          # None is not a TOML value
            with pytest.raises(TypeError, match=key):
                VoiceTypingConfig.from_toml({"asr": {key: bad}})

    @pytest.mark.parametrize("key", _ALL_DURATIONS)
    def test_all_durations_accept_zero_positive_int_and_float(key):
        """0 (idle-disable), 0.0, 1, 2.5, 3600, 1800.0 load; int values stay int (never coerced)."""
        for good in (0, 0.0, 1, 2.5, 3600, 1800.0):
            asr = AsrConfig(**{key: good})
            assert getattr(asr, key) == good and type(getattr(asr, key)) is type(good)
        assert VoiceTypingConfig.from_toml({"asr": {key: 0}}).asr.__dict__[key] == 0   # zero-disable kept

    def test_duration_very_large_int_loads_without_overflow_error(tmp_path):
        """architecture/prompt_and_config.md: 'Very large int conversion should not leak an unexpected OverflowError'
        — an int is finite BY DEFINITION; math.isfinite(10**400) would raise OverflowError."""
        huge = 10 ** 400
        assert AsrConfig(auto_unload_idle_seconds=huge).auto_unload_idle_seconds == huge   # direct
        p = tmp_path / "c.toml"
        p.write_text(f"[asr]\nauto_unload_idle_seconds = {huge}\n", encoding="utf-8")     # real TOML integer
        assert VoiceTypingConfig.from_toml_file(p).asr.auto_unload_idle_seconds == huge

    def test_all_durations_have_no_upper_bound():
        """An intentionally long gate/idle is legitimate — only finiteness + nonnegativity are checked."""
        AsrConfig(post_speech_silence_duration=3600.0, lite_post_speech_silence_duration=7200,
                  realtime_processing_pause=10.0, auto_stop_idle_seconds=86400.0, auto_unload_idle_seconds=1e9)
  - RUN (RED): timeout 300 .venv/bin/python -m pytest tests/test_config.py -q -k "all_durations or duration_type_guard
    or very_large_int" → the realtime_processing_pause/auto_stop/auto_unload negative/inf/nan cases FAIL (they load
    today); the two silence fields' cases pass already (superset pin — fine). the very_large_int test passes TODAY
    (the current loop never touches ints) but will FAIL if the consolidation naively calls isfinite — it is the guard.

Task 2: EDIT voice_typing/config.py (GREEN) — AsrConfig.__post_init__
  - FIND the RANGE loop by text: the block whose tuple is ("post_speech_silence_duration",
    "lite_post_speech_silence_duration") and whose body raises ValueError("…finite nonnegative…"). REPLACE the tuple
    with the five names and the condition with the int-aware form (see Data models). Keep the f-string byte-identical.
  - Replace the comment above it with the consolidated note (BUG-007 → BUG-004/P1.M2.T1.S2; five fields; int-aware —
    never isfinite on an int, a very large TOML int must not raise OverflowError; no upper bound; zero valid/disable).
  - Extend the __post_init__ docstring: "All five durations: int or float (bool excluded), FINITE and NONNEGATIVE,
    no upper bound; zero is valid (0 disables the idle clocks). Wrong type -> TypeError; bad value -> ValueError
    (field-named). Finiteness is int-aware (an int is finite by definition), so a very large integer loads."
  - DO NOT: touch the type loop / string loop / bool guards; add an upper bound; coerce ints; change the message;
    edit Feedback/Filter __post_init__ (S1) or the language/compute_type VALUE checks (S3).

Task 3: EDIT config.toml (Mode A) — :44/:45/:46
  - :44 realtime_processing_pause: append ` Range: finite, >= 0 seconds — no upper bound; negatives/inf/nan are
    rejected at load (BUG-004).`
  - :45 auto_stop_idle_seconds: append the same note after `0 disables.` (keep that phrase).
  - :46 auto_unload_idle_seconds: append the same note after `0 disables (models stay resident until quit).`
  - VALUES unchanged (0.15 / 30.0 / 1800.0) → tests/test_config_repo_default.py parity holds.

Task 4: VALIDATE — the Validation Loop below. No git commit unless directed.
  Message if committed: "P1.M2.T1.S2/BUG-004: all five ASR durations finite nonnegative (consolidated int-aware range
  guard; no OverflowError on huge ints; zero/disable, defaults, types, message unchanged)".
```

### Implementation Patterns & Key Details

```python
# PATTERN — one uniform duration contract; TypeError for wrong TYPE (existing loop above), ValueError for bad VALUE.
# int-aware finiteness: only a float can be inf/nan; calling math.isfinite on a huge int would raise OverflowError.
for _name in ("post_speech_silence_duration", "lite_post_speech_silence_duration",
              "realtime_processing_pause", "auto_stop_idle_seconds", "auto_unload_idle_seconds"):
    _v = getattr(self, _name)                                    # guaranteed int|float here (type loop ran)
    if (isinstance(_v, float) and not math.isfinite(_v)) or _v < 0:
        raise ValueError(f"[asr] {_name} must be a finite nonnegative number of seconds, got {_v!r}")

# ANTI-PATTERN — the naive consolidation:  if not math.isfinite(_v) or _v < 0:   # OverflowError on 10**400
# ANTI-PATTERN — the current gap: only the two silence names in the range loop → pause=nan / stop=inf / unload=-0.5 LOAD.
```

### Integration Points

```yaml
UPSTREAM — daemon.py::main's config-load catch (UNCHANGED): from_toml_file failures are logged + exit 1 before
  feedback/daemon construction — these ValueErrors surface at startup with the field name.
DOWNSTREAM — consumers (unchanged for every valid config): recorder_host cfg_to_kwargs (pause + silence → RealtimeSTT),
  daemon._maybe_auto_stop (auto_stop_idle_seconds; 0 disables), daemon._maybe_idle_unload (auto_unload_idle_seconds;
  0 disables). Invalid values can no longer reach them.
DOWNSTREAM — P1.M2.T1.S3 (language/compute_type VALUE checks) edits the STRING loop of the SAME __post_init__ — the
  numeric loop is final after this task; S3 must not change numeric behavior.
PARALLEL — P1.M2.T1.S1 (state_file/min_chars): FeedbackConfig/FilterConfig __post_init__ + toml :72/:80 + its test
  section. Disjoint regions of the same three files; both test sections additive.
UNCHANGED: defaults (0.6/0.8/0.15/30.0/1800.0), from_toml/from_toml_file, tests/test_config_repo_default.py, daemon.
```

## Validation Loop

> Full paths + functional `timeout` on every command (AGENTS.md). Pure config + tmp TOML; no clock/ASR/host/desktop.
> pytest>=9.1.1; no ruff/mypy.

### Level 1: the mechanism is in place (static)

```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python -m py_compile voice_typing/config.py && echo "L1 PASS: py_compile" || echo "L1 FAIL"
# the range loop now names all five; the condition is int-aware; the message is unchanged:
grep -nE 'must be a finite nonnegative number of seconds' voice_typing/config.py          # exactly one f-string
sed -n "$(grep -n 'must be a finite nonnegative number of seconds' voice_typing/config.py | cut -d: -f1 | head -1)p" voice_typing/config.py
grep -nB12 'must be a finite nonnegative number of seconds' voice_typing/config.py | grep -cE '"(post_speech_silence_duration|lite_post_speech_silence_duration|realtime_processing_pause|auto_stop_idle_seconds|auto_unload_idle_seconds)"'   # expect 5
grep -nE 'isinstance\(_v, float\) and not math\.isfinite\(_v\)' voice_typing/config.py      # the int-aware guard
# no upper bound, no coercion, defaults intact:
grep -nE '^(realtime_processing_pause|auto_stop_idle_seconds|auto_unload_idle_seconds)' config.toml | grep -E '0\.15|30\.0|1800\.0'
```

### Level 2: the new tests + the existing silence coverage (the contract)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_config.py -q -k "all_durations or duration_type_guard or very_large_int or post_speech_durations or no_upper_bound"
# Expected: all pass — the 5×5 parametrized rejects (direct+from_toml), the 5×4 real-TOML rejects, the type-guard-first
# cases, the zero/positive/int-ness cases, the 10**400 no-OverflowError case, AND the three pre-existing silence tests.
```

### Level 3: no regression (both config suites + consumers)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q   # 0 failures (incl. S1's)
timeout 120 .venv/bin/python -m pytest tests/test_textproc.py -q                                   # min_chars consumer (S1) sanity
# The BUG-004 repros now fail at load (throwaway inline — NOT a committed test):
timeout 60 .venv/bin/python - <<'PY'
import tempfile, os
from voice_typing.config import VoiceTypingConfig
for body in ("[asr]\nrealtime_processing_pause = -0.15\n", "[asr]\nauto_stop_idle_seconds = nan\n", "[asr]\nauto_unload_idle_seconds = inf\n"):
    p = tempfile.mktemp(suffix=".toml"); open(p, "w").write(body)
    try:
        VoiceTypingConfig.from_toml_file(p); print("L3 FAIL: loaded", body.strip())
    except ValueError as e:
        print("L3 PASS:", e)
    finally:
        os.remove(p)
PY
```

### Level 4: scope guard

```bash
cd /home/dustin/projects/voice-typing
git status --short
# Expected (shared files with S1): voice_typing/config.py, config.toml, tests/test_config.py — and NOTHING else from
# this task. Verify YOUR config.py diff is confined to AsrConfig.__post_init__'s range loop + its comment/docstring:
git diff voice_typing/config.py | grep -E '^[+-]' | grep -vE '^(\+\+\+|---)' | grep -nE 'state_file|min_chars' || echo "L4 PASS: no overlap with S1's Feedback/Filter guards"
git diff config.toml | grep -E '^[+-]' | grep -vE '^(\+\+\+|---)' | grep -E '^\+' | grep -cE 'Range: finite' | xargs echo "config.toml lines gaining the range note (expect 3):"
git diff tests/test_config_repo_default.py --stat | tail -1   # expect: empty (untouched)
```

## Final Validation Checklist

### Technical Validation
- [ ] Range loop covers all five durations; int-aware condition; message byte-identical; type loop first.
- [ ] L2: all new parametrized cases + the three existing silence tests pass; the `10**400` case passes (no `OverflowError`).
- [ ] L3: both config suites green; the three BUG-004 repros raise field-named `ValueError` at load.
- [ ] L4: only `config.py`/`config.toml`/`tests/test_config.py`; no overlap with S1's regions; repo-default parity untouched.

### Feature Validation
- [ ] negative / `nan` / `inf` / `-inf` rejected for every duration (direct, `from_toml`, real `from_toml_file`).
- [ ] bool/str/None → `TypeError` first; zero (int+float), positives, huge ints load; int-ness preserved; zero-disable kept.
- [ ] Defaults 0.6/0.8/0.15/30.0/1800.0 unchanged; no upper bound.

### Code Quality Validation
- [ ] Consolidated loop mirrors the existing field-aware style; comment/docstring document the uniform contract + the int-aware rule (Mode A).
- [ ] config.toml :44-46 carry the range note; values byte-identical.
- [ ] Pure-config hermetic tests; full paths + `timeout`; no ruff/mypy.

### Documentation & Deployment
- [ ] `AsrConfig.__post_init__` docstring states the five-field contract (type→TypeError, value→ValueError, int-aware finiteness, no upper bound, zero valid).
- [ ] No env/CLI/daemon changes; `test_config_repo_default.py` untouched.

---

## Anti-Patterns to Avoid

- ❌ Don't call `math.isfinite` on an int — `math.isfinite(10**400)` raises `OverflowError` (a non-contract exception); use the int-aware form (an int is finite by definition).
- ❌ Don't merge the type and range loops or reorder them — bool/str/None must keep raising the field-named `TypeError` first.
- ❌ Don't change the ValueError message text — the existing silence tests `match=key` and S3 consumes the same boundary.
- ❌ Don't add an upper bound, coerce ints to floats, or reject `0`/`0.0` — zero is the documented idle-disable and int-ness is pinned.
- ❌ Don't test `None` through TOML (not a TOML value) — direct construction only; DO test `nan`/`inf`/`-inf`/large-int literals through a real `from_toml_file`.
- ❌ Don't edit the type/string/bool loops, `FeedbackConfig`/`FilterConfig` (S1), the language/compute_type value checks (S3), `tests/test_config_repo_default.py`, or the defaults.
- ❌ Don't use clock/ASR/host/desktop in tests; no pytest without `timeout`; no bare python/pytest (zsh aliases); no ruff/mypy.

---

## Confidence Score

**10/10** — the gap is pinned to the exact loop (two names guarded, three not; live repro loads `pause=nan`/`stop=inf`/`unload=-0.5`), the prescription is quoted verbatim, the one subtle requirement (no `OverflowError` on huge ints) was verified empirically (`math.isfinite(10**400)` raises) and has an explicit int-aware remedy plus a dedicated test, the TOML value space (`nan`/`inf`/`-inf`/big-int literals) is confirmed for the real-file tests, the message-identity and type-first constraints are pinned against the existing silence tests, and the S1/S3 boundaries map to disjoint regions of the same three files. No residual uncertainty.

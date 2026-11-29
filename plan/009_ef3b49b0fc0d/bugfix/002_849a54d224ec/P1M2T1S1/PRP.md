# PRP — P1.M2.T1.S1 (BUG-004): Validate state-file type and minimum character range

## Goal

**Feature Goal**: Close two load-time validation gaps from **BUG-004** (Minor): (1) `[feedback] state_file` accepts any type (`123`, `true`, `[]`, `1.5` all load; a truthy non-string is returned verbatim by `resolved_state_file()` and the first state write raises `TypeError: 'int' object is not callable` far from the config mistake) → reject non-string values — **including falsey booleans/arrays/numbers** — with a field-named `TypeError`; (2) `[filter] min_chars` accepts negatives (`-1`/`-999` load) → reject `min_chars < 0` with a field-named `ValueError` placed AFTER the existing non-bool-int type guard (zero remains valid). Empty-string lazy XDG resolution and nonempty string paths stay unchanged; no existence/absolute-path tightening; blocklist/filter semantics untouched.

**Deliverable** (3 files, TDD):
1. `tests/test_config.py` — additive guard tests: `state_file` wrong types (direct + `from_toml` + real `from_toml_file`), valid-string controls, `min_chars` negative → `ValueError` (direct + `from_toml` + file), zero-valid control, type-guard-precedes-range. Verbatim below.
2. `voice_typing/config.py` — `FeedbackConfig.__post_init__`: a `str` type guard for `state_file` (top of the method); `FilterConfig.__post_init__`: a `>= 0` range guard after the int guard; both docstrings updated (Mode A).
3. `config.toml` — the `state_file` (:72) and `min_chars` (:80) inline comments gain the type/range note (Mode A).

**Success Definition**:
- (a) `VoiceTypingConfig.from_toml({"feedback": {"state_file": 123}})` (and `true`, `false`, `[]`, `["/tmp/x"]`, `1.5`) → `TypeError` whose message names `state_file`; direct `FeedbackConfig(state_file=None)` likewise.
- (b) `VoiceTypingConfig.from_toml({"filter": {"min_chars": -1}})` (and `-999`) → `ValueError` naming `min_chars`; `0` loads; `"two"`/`True` still raise the existing `TypeError` (type guard first).
- (c) `""` → lazy `$XDG_RUNTIME_DIR/voice-typing/state.json` (and `RuntimeError` when unset); `"/tmp/custom-state.json"` → verbatim — the three existing `test_resolved_state_file_*` tests stay green byte-identically.
- (d) `timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q` → 0 failures (baseline 87 passed + the new tests); the repo-default parity test is untouched and green.
- (e) Only the 3 files changed; no `AsrConfig` edits (durations/language/compute_type are S2/S3), no Feedback writer changes, no desktop.

## User Persona

**Target User**: the maintainer/user who typos `config.toml` (e.g. `state_file = 123` or `min_chars = -1`). **Use Case**: `systemctl --user start voice-typing` after a config edit. **Pain Points Addressed**: today the daemon starts "fine" and the failure surfaces far away (a `TypeError` on the first state write, or a silently never-rejecting filter); after this, `daemon.py::main`'s existing config-load catch reports a clear field-named error at startup. DOCS: Mode A — the config.toml inline comments (the user-facing reference) + the two validation docstrings.

## Why

- **PRD §4.5 / BUG-007's own contract**: "a typo'd config must surface loudly at load." The per-key fuzz (BUG-004) found these two remaining gaps; the architecture note prescribes exactly these guards at the dataclass boundary (`__post_init__` runs through BOTH direct construction and `from_toml_file()`).
- **The falsey trap is the point**: a naive `if not state_file: …` treats `""` (valid: lazy XDG) and `0`/`False`/`[]` (invalid: non-string) alike. An `isinstance(str)` check rejects the invalid falsey non-strings while keeping `""` valid — the exact distinction the contract calls out.
- **Range checks follow the repo's established shape**: `notify_ms`'s guard (TypeError first, then `ValueError` for a valid type with a bad value) is the precedent; `min_chars` gets the identical treatment.

## What

Two guards at the dataclass boundary + docstrings + config.toml comments + tests. No behavior change for valid configs.

### Success Criteria

- [ ] `FeedbackConfig.__post_init__` raises `TypeError("[feedback] state_file expects str, got …")` for any non-`str` (incl. `False`, `0`, `[]`).
- [ ] `FilterConfig.__post_init__` raises `ValueError("[filter] min_chars must be a nonnegative integer, got …")` for `< 0`, AFTER the int TypeError guard; `0` valid.
- [ ] Lazy XDG resolution + verbatim nonempty path + `RuntimeError`-when-unset unchanged (existing tests green).
- [ ] New tests pass; both config suites green; repo-default parity untouched; only 3 files changed.

## All Needed Context

### Context Completeness Check

_Pass._ Both `__post_init__` bodies are captured verbatim (with the exact insertion points), the precedent tests are quoted (`test_notify_ms_range_rejects`, `test_filter_min_chars_wrong_type_raises`, `test_type_guard_precedes_range_check`, `test_range_repro_through_toml_file`), the valid-behavior tests that must stay green are identified, the TOML-value nuance (`None` is not a TOML value; `false` is) is called out, and the baseline (87 passed) is recorded. An agent new to the repo can apply the patch from this PRP alone.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M2T1S1/research/state_file_min_chars_validation.md
  why: "§1 the two gaps (verbatim docstring admission 'state_file is still validated only at file-open').
        §2 the fix with exact insertion points + the falsey-trap rationale. §3 the precedent test shapes.
        §4 the 5 tests incl. the TOML None nuance. §5 scope/parallel."
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/prompt_and_config.md
  why: "§'BUG-004 — validate at dataclass boundaries' (lines 11-18): 'field-named TypeError for wrong Python
        types, ValueError for valid type with disallowed value… daemon.py::main already catches config load failure
        before constructing feedback/daemon; do not rework startup logging. FeedbackConfig.state_file must be a str even
        when falsey; '' still triggers lazy XDG resolution, nonempty strings are still returned verbatim. No existence/
        absolute-path tightening. FilterConfig.min_chars: preserve non-bool int type guard and add >= 0 (zero works)…
        Assert actual TOML load boundaries in tests/test_config.py, preserving tests/test_config_repo_default.py.'"
  critical: "S2/S3 (durations, language/compute_type) are LATER subtasks — do NOT touch AsrConfig here."
- file: voice_typing/config.py
  why: "FeedbackConfig.__post_init__ — insert the state_file guard at the TOP (before `_v = self.notify_ms`);
        its docstring's last sentence ('state_file is still validated only at file-open…') must be rewritten.
        FilterConfig.__post_init__ — after the existing min_chars TypeError block (`if isinstance(_v, bool) or not
        isinstance(_v, int): raise TypeError(...)`), add the `< 0` ValueError; docstring gains the range note.
        resolved_state_file() (unchanged): `if self.state_file: return self.state_file` → lazy XDG → RuntimeError."
  gotcha: "Use isinstance(self.state_file, str) — NOT `if not self.state_file` (which would conflate '' with 0/False/[]).
           The min_chars ValueError must come AFTER the TypeError block so a wrong type still raises TypeError."
- file: tests/test_config.py
  why: "Imports already include FeedbackConfig/FilterConfig/VoiceTypingConfig/cfgmod (verify FilterConfig is imported;
        add it if not). Precedents: test_notify_ms_range_rejects (:888), test_filter_min_chars_wrong_type_raises (:605),
        test_type_guard_precedes_range_check (:898), test_range_repro_through_toml_file (:916), test_resolved_state_file_*
        (:785-803 — must stay green)."
  pattern: "for bad in (...): with pytest.raises(TypeError|ValueError, match='<field>'): both direct construction AND
            from_toml; then the valid control. Add a from_toml_file leg via tmp_path."
- file: config.toml
  why: ":72 `state_file  = \"\"        # \"\" (empty) -> resolved at runtime to $XDG_RUNTIME_DIR/voice-typing/state.json …`
        — append 'Must be a string (a number/bool/array is rejected at load).'
        :80 `min_chars = 2           # finals shorter than this many characters are dropped …` — append
        'Nonnegative integer (0 types everything); negative values are rejected at load.'"
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/prd_snapshot.md  # h2.3/h3.3 Issue 2 (BUG-004) — items (1) and (3)
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M1T4S2/PRP.md  # parallel: integrations/pi/session.ts — zero overlap
```

### Known Gotchas

```python
# CRITICAL #1 — `isinstance(self.state_file, str)`, never a truthiness check. "" is VALID (lazy XDG);
#   0 / False / [] are INVALID (non-strings) even though falsey — the contract's exact distinction.
# CRITICAL #2 — min_chars: TYPE guard FIRST (the existing non-bool-int TypeError), THEN the `< 0` ValueError.
#   A `True` or "two" must still raise TypeError; only a genuine negative int raises ValueError. 0 is valid.
# CRITICAL #3 — No path tightening: do NOT check existence/absoluteness of state_file (contract). Do NOT touch
#   resolved_state_file() or the Feedback writer.
# CRITICAL #4 — TOML value space: None is NOT a TOML value — test None only via direct FeedbackConfig(state_file=None);
#   `false`, `0`, `[]`, `[\"/tmp/x\"]`, `1.5`, `123` ARE valid TOML and go through from_toml / from_toml_file.
# CRITICAL #5 — Do NOT edit AsrConfig (durations/language/compute_type = S2/S3) or tests/test_config_repo_default.py
#   (defaults unchanged → parity holds automatically).
# GOTCHA #6 — Hermetic: tmp_path + monkeypatched XDG env only; no Feedback writer, no desktop. Full paths + functional
#   `timeout` (AGENTS.md); pytest>=9.1.1; no ruff/mypy.
```

## Implementation Blueprint

### Data models and structure

No schema change. Two guards inside existing `__post_init__` methods:

```python
# FeedbackConfig.__post_init__ — TOP of method:
if not isinstance(self.state_file, str):
    raise TypeError(
        f"[feedback] state_file expects str, got "
        f"{type(self.state_file).__name__}: {self.state_file!r}"
    )
# FilterConfig.__post_init__ — AFTER the existing min_chars TypeError block:
if _v < 0:
    raise ValueError(f"[filter] min_chars must be a nonnegative integer, got {_v}")
```

### Implementation Tasks (ordered — TDD)

```yaml
Task 1: ADD the failing tests FIRST (RED) — tests/test_config.py, beside the notify_ms/min_chars guard tests.
  Ensure `FilterConfig` is imported (add to the `from voice_typing.config import (...)` block if missing). Append:
    # --- BUG-004 (P1.M2.T1.S1): state_file type + min_chars range -------------------------------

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
  - RUN (RED): `timeout 300 .venv/bin/python -m pytest tests/test_config.py -q -k "state_file_wrong or
    min_chars_negative or repro_through_toml_file"` → the wrong-type/negative cases FAIL (they load today).

Task 2: EDIT voice_typing/config.py (GREEN)
  - 2a FeedbackConfig.__post_init__: insert the state_file guard at the TOP (see Data models). Rewrite the docstring's
    last sentence to: "state_file must be a str (BUG-004): a number/bool/array is rejected at LOAD — '' still resolves
    lazily to $XDG_RUNTIME_DIR, nonempty strings are returned verbatim (no existence/absolute-path tightening)."
  - 2b FilterConfig.__post_init__: after the existing min_chars TypeError block add `if _v < 0: raise ValueError(...)`
    (see Data models) + a comment mirroring the notify_ms range note. Docstring: add "min_chars must be nonnegative
    (0 valid); a negative threshold is a correct type with a disallowed value -> ValueError (BUG-004)."
  - DO NOT: touch resolved_state_file(), AsrConfig, the Feedback writer, or the defaults.

Task 3: EDIT config.toml inline comments (Mode A)
  - :72 append to the state_file comment: `Must be a string — a number/bool/array is rejected at load.`
  - :80 append to the min_chars comment: `Nonnegative integer (0 = type everything); negative values are rejected at load.`
  - Values UNCHANGED (`state_file = ""`, `min_chars = 2`) → test_config_repo_default parity holds.

Task 4: VALIDATE.
  - `timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q` → 0 failures.
  - `timeout 120 .venv/bin/python -m pytest tests/test_feedback.py -q` → green (consumes FeedbackConfig).
  - `git status --short` → ONLY voice_typing/config.py, config.toml, tests/test_config.py.
  - Message if committed: "P1.M2.T1.S1/BUG-004: state_file must be str (TypeError incl. falsey non-strings); min_chars
    must be >= 0 (ValueError after the type guard); lazy XDG + verbatim paths unchanged".
```

### Implementation Patterns & Key Details

```python
# PATTERN — TypeError for wrong TYPE, ValueError for right type / disallowed VALUE; type guard first (the notify_ms precedent).
if not isinstance(self.state_file, str):            # "" valid; 0/False/[] invalid — NOT a truthiness check
    raise TypeError(f"[feedback] state_file expects str, got {type(self.state_file).__name__}: {self.state_file!r}")
...
if isinstance(_v, bool) or not isinstance(_v, int): # existing
    raise TypeError(f"[filter] min_chars expects int, got {type(_v).__name__}: {_v!r}")
if _v < 0:                                          # NEW — only a genuine negative int reaches here
    raise ValueError(f"[filter] min_chars must be a nonnegative integer, got {_v}")
```

### Integration Points

```yaml
UPSTREAM — daemon.py::main's config-load catch (UNCHANGED): a from_toml_file failure is already logged + exits 1
  before feedback/daemon construction — so these load-time errors surface at startup with the field name.
DOWNSTREAM — consumers of FeedbackConfig.state_file / FilterConfig.min_chars (feedback.py, textproc.clean): unchanged
  for every valid config; invalid configs can no longer reach them.
SIBLINGS (later, NOT this task): P1.M2.T1.S2 (finite nonnegative ASR durations), P1.M2.T1.S3 (language/compute_type
  spellings) — both edit AsrConfig; do not start them here.
PARALLEL — P1.M1.T4.S2: integrations/pi/session.ts + tests/docs — zero overlap.
```

## Validation Loop

> Full paths + functional `timeout` on every command (AGENTS.md). Hermetic (tmp_path + monkeypatched XDG only).

```bash
cd /home/dustin/projects/voice-typing
# RED first (Task 1): the wrong-type / negative cases load today → the new assertions FAIL.
timeout 300 .venv/bin/python -m pytest tests/test_config.py -q -k "state_file_wrong or min_chars_negative or repro_through_toml_file"  # GREEN after Task 2
timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q   # 0 failures (baseline 87 + new)
timeout 120 .venv/bin/python -m pytest tests/test_feedback.py -q                                  # consumer still green
git status --short   # ONLY voice_typing/config.py, config.toml, tests/test_config.py
```

## Final Validation Checklist

### Technical Validation
- [ ] `state_file` non-str (incl. `False`/`0`/`[]`) → `TypeError` naming `state_file`, direct + `from_toml` + `from_toml_file`.
- [ ] `min_chars < 0` → `ValueError` naming `min_chars` AFTER the int TypeError; `0` valid; `"two"`/`True` → TypeError.
- [ ] Lazy XDG / verbatim / RuntimeError-when-unset unchanged (existing `test_resolved_state_file_*` green).
- [ ] Both config suites green; `test_feedback.py` green; repo-default parity untouched; only 3 files changed.

### Feature Validation
- [ ] The BUG-004 repros (`state_file = 123`, `min_chars = -1`) now fail at load with clear field-named errors.
- [ ] No existence/absolute-path tightening; no blocklist/filter semantic change; no AsrConfig edits.

### Code Quality Validation
- [ ] Guards mirror the notify_ms precedent (type-first, then range; same message style).
- [ ] Docstrings (Mode A) + config.toml comments updated; defaults byte-identical.
- [ ] Hermetic tests; full paths + `timeout`; no ruff/mypy.

---

## Anti-Patterns to Avoid

- ❌ Don't validate `state_file` with `if not self.state_file` — that conflates `""` (valid) with `0`/`False`/`[]` (invalid); use `isinstance(..., str)`.
- ❌ Don't add existence/absolute-path checks on `state_file` (contract: no tightening) or touch `resolved_state_file()` / the Feedback writer.
- ❌ Don't put the `min_chars` range check BEFORE the type guard (a `True`/`"two"` must still raise TypeError), and don't reject `0`.
- ❌ Don't test `None` through TOML (not a TOML value) — direct construction only; do test `false`/`0`/`[]` through TOML.
- ❌ Don't edit AsrConfig (durations/language/compute_type = S2/S3), `tests/test_config_repo_default.py`, or the Pi adapter (parallel task).
- ❌ No pytest without `timeout`; no bare python/pytest (zsh aliases); no ruff/mypy.

---

## Confidence Score

**10/10** — both `__post_init__` bodies and insertion points are captured verbatim, the architecture note prescribes exactly these guards, the precedent tests are quoted and mirrored verbatim, the falsey-trap and type-before-range pitfalls are explicit, the valid-behavior tests that must stay green are identified, the baseline (87 passed) is recorded, and the parallel/sibling boundaries are clean. No residual uncertainty.

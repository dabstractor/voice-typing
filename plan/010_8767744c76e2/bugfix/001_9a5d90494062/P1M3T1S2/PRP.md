# PRP — P1.M3.T1.S2: Accept `[output].graceful_stop` as a deprecated alias of `[asr].graceful_stop`

## Goal

**Feature Goal**: Keep the PRD §4.5 sample config loading. The real key is `[asr].graceful_stop`
(`AsrConfig.graceful_stop: bool = False`, config.py:126; README :102/:188/:368-373/:415/:614), but the
human-owned PRD sample places `graceful_stop = false` under `[output]` (PRD.md:378-381, validation
Issue 3). After P1.M3.T1.S1 lands its unknown-key gate, copying that sample yields the friendly
`[output] unknown key(s) graceful_stop (known: …)` error (a boot failure under `Restart=on-failure`).
This task makes `from_toml` absorb the misplaced key BEFORE the gate runs: move the value onto `[asr]`
when `[asr]` didn't set it, always drop the `[output]` copy, and emit exactly ONE deprecation warning.
The moved value is then type-validated exactly like any `asr.graceful_stop` (the existing `TypeError` path).

**Deliverable** (2 source/test files + 1 Mode A doc edit; no new files):
1. `voice_typing/config.py` — `import warnings`; a module-level `_absorb_deprecated_output_graceful_stop(data)`
   helper (returns a normalized plain-dict copy; never mutates the caller's mapping); ONE call in
   `from_toml` after the BUG-006 table gate and before the `return cls(...)` overlays; one docstring sentence.
2. `tests/test_config.py` — 7 new tests (alias loads + ONE warning; via a real file `load()`; both-set →
   `[asr]` wins; neither → zero warnings; wrong type still `TypeError`; non-table `[output]` still `TypeError`;
   caller mapping not mutated).
3. `README.md` (Mode A) — ONE sentence near the `asr.graceful_stop` rows (after the :368-373 paragraph):
   `[output].graceful_stop` is accepted as a deprecated alias of `[asr].graceful_stop`; the value is applied
   and a `DeprecationWarning` is emitted once (shown with `PYTHONWARNINGS=default` or `-W default`; Python
   hides `DeprecationWarning` by default). It must NOT claim the warning is logged or reaches the journal.

**Success Definition**:
- (a) `VoiceTypingConfig.from_toml({"asr": {"language": "en"}, "output": {"graceful_stop": False}})` (the PRD
  sample shape) → `cfg.asr.graceful_stop is False`, `cfg.output == OutputConfig()` (no stray attribute),
  and exactly ONE `DeprecationWarning` whose message contains `[output].graceful_stop is deprecated` and
  `[asr].graceful_stop`. The S1 gate never fires for this input.
- (b) `VoiceTypingConfig.load(<file with the PRD §4.5 sample>)` succeeds with that single warning (the
  contract's OUTPUT). Under the shipped daemon's default warning filters the warning is SILENT (no
  `warnings`→`logging` bridge exists; `DeprecationWarning` is hidden unless attributed to `__main__`);
  it is visible only with `PYTHONWARNINGS=default` / `-W default`. The README sentence must say so
  (it must NOT claim the warning is logged or reaches the journal).
- (c) Both tables set it → `[asr]` wins (`cfg.asr.graceful_stop == <asr value>`), the `[output]` copy is
  dropped, ONE warning (same message). Neither set → no warning at all (zero warnings of any category).
- (d) The moved value is type-validated by `AsrConfig.__post_init__`: `{"output": {"graceful_stop": "false"}}`
  → `TypeError` matching `graceful_stop` (the BUG-007 path, unchanged).
- (e) Guard rails preserved: `{"output": "not-a-table"}` still raises the Mapping `TypeError`
  (`must be a TOML table`) — the alias never masks a malformed table; any OTHER unknown `[output]` key
  still hits S1's gate; the caller's `data` mapping is not mutated.
- (f) `timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_daemon.py -q` → 0 failed
  (S1's moved/new tests included); the hermetic sweep → 0 failed.
- (g) Only the 3 files change. NOT PRD.md (the sample is human-owned — note it in the subtask report),
  NOT daemon.py/ctl.py/config.toml/test_daemon.py (S1's), NOT typing/textproc (M4), NOT README:640-641
  (S1 records that `TypeError`→`ValueError` note for P1.M5.T2.S1 — do not edit it here).

## User Persona

**Target User**: the operator who copies the PRD §4.5 sample `config.toml` verbatim into
`~/.config/voice-typing/`.

**Use Case**: `[output] graceful_stop = false` (the PRD's placement). Before: a boot failure with the
friendly-but-fatal unknown-key line. After: the daemon boots, the value is applied to `[asr]`, and the
journal carries one deprecation warning pointing at the right key.

**User Journey**: write config → `systemctl --user restart voice-typing` → daemon up, immediate stop in
effect (the alias is applied silently — see the visibility note below) → a maintainer running the daemon
with `PYTHONWARNINGS=default` (or `-W default`) sees one stderr line, `[output].graceful_stop is deprecated;
use [asr].graceful_stop — the value is applied`, and moves the key.

**Visibility note (verified live)**: `voice_typing/` has NO `warnings`→`logging` bridge (no
`logging.captureWarnings`, no `filterwarnings`, no `PYTHONWARNINGS`, no `-W` in the venv entry point), and
Python's default filter ignores a `DeprecationWarning` not attributed to `__main__`. With `stacklevel=2`
the warning is attributed to `voice_typing.config.from_toml` (a library module), so under the shipped
console-script daemon it is emitted and **silently dropped** — it does NOT reach the journal. Surfacing it
in the journal would need a bridge, which is OUT OF SCOPE here (the contract fixes the mechanism as
`warnings.warn(..., DeprecationWarning)`). The docs below are worded to match this real behavior.

**Pain Points Addressed**: a documented sample that takes the daemon down; a deprecated spelling with no
migration path.

## Why

- **The documented sample must load.** validation Issue 3 is filed PRD-side (human-owned; not fixed in the
  fix round). The alias is the code-side mitigation that keeps the sample working while the spec is
  corrected — exactly the PRD's own "Suggested direction" for BUG-005.
- **Cheap, surgical, stdlib-only.** One helper, one call, one import; no new deps; no protocol/key change.
- **Ordered after S1 by design.** S1's gate is "an isolated block right before `section_cls(**section)`"
  and explicitly reserves this carve-out. This task normalizes the mapping upstream so the gate stays
  byte-identical and still catches every other unknown key.
- **No interface consumed downstream** — the alias is consumed inside `from_toml`; nothing else changes.

## What

A pre-gate normalization step in `VoiceTypingConfig.from_toml` that relocates a deprecated
`[output].graceful_stop` to `[asr]` (unless `[asr]` already set it), drops the `[output]` copy, and emits
one `DeprecationWarning` — followed by the unchanged overlay/type validation. Plus tests and one README line.

### Success Criteria

- [ ] `import warnings` present; `_absorb_deprecated_output_graceful_stop(data) -> dict` exists and is called in `from_toml` after the table gate, before the overlays.
- [ ] The helper never mutates `data`; it returns a new dict with new `asr`/`output` sub-dicts only when it moves a key (otherwise a shallow copy is fine).
- [ ] Exactly ONE `DeprecationWarning` with the contract wording in both the move and the both-set cases; ZERO warnings when neither table sets it.
- [ ] The PRD-sample file loads via `VoiceTypingConfig.load(path)` with `cfg.asr.graceful_stop is False`.
- [ ] Wrong-typed moved value → `TypeError` (BUG-007); non-table `[output]` → the Mapping `TypeError`; other unknown `[output]` keys → S1's `ValueError` gate.
- [ ] 7 new tests pass; S1's tests remain green; the hermetic sweep is green.
- [ ] README gains ONE sentence near the `asr.graceful_stop` rows, worded as "a `DeprecationWarning` is emitted once (shown with `PYTHONWARNINGS=default` or `-W default`; Python hides `DeprecationWarning` by default)" — NO "logged" / journal claim (Level 3's silent run proves the default is silent); README:640-641 untouched.
- [ ] Level 3 runs TWICE: with `-W always` → exactly one stderr line; WITHOUT any `-W`/`PYTHONWARNINGS` → silent success (value still applied). Both outcomes are asserted.
- [ ] `git status --short` → exactly `config.py`, `tests/test_config.py`, `README.md` (+ S1's files if it lands in the same working tree — distinguish by diff).

## All Needed Context

### Context Completeness Check

_Pass._ The real key, the PRD sample's exact placement (:378-381), the absence of any existing warning
channel (so the contract's `warnings.warn` default applies), the current `from_toml`/`_overlay` code
verbatim, S1's carve-out contract, the `AsrConfig` field order, pytest's warning config, the README
anchors, and the S1 file-overlap coordination are all pinned from the live tree; the helper + tests +
README sentence are given verbatim and the helper was syntax-checked. The only ordering variable (S1
landed or not) has a non-overlapping-anchor design and a re-verify step.

### Documentation & References

```yaml
# MUST READ — the decision record: facts, where the carve-out goes, the rules, the tests, docs, scope
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M3T1S2/research/graceful_stop_alias.md
  why: "§1 the facts (real key config.py:126 + BUG-007 bool guard :205-208; PRD sample :378-381; NO existing
        warning channel → warnings.warn/DeprecationWarning; _overlay today; asr overlaid BEFORE output;
        AsrConfig field order; pytest has no filterwarnings). §2 WHERE the carve-out goes (a normalized
        copy, after the table gate, before the overlays — never inside S1's gate) + the 5 rules + the
        exact message. §3 the 7 tests. §4 the README anchor. §5 scope + the S1 same-file coordination."
  section: "ALL load-bearing — §2 is the spec."

# MUST READ — the file being edited (verbatim anchors below)
- file: voice_typing/config.py
  why: "Imports :38-41 (S1 adds `fields` here — add `import warnings` as its OWN line in the stdlib block).
        AsrConfig.graceful_stop :126; its bool guard :205-208. _KNOWN_TABLES :641. from_toml :666-703:
        the BUG-006 table gate :681-686, the nested _overlay :688-694 (S1 inserts its ValueError gate
        before :694), the `return cls(asr=_overlay(...), output=_overlay(...), ...)` :696-703."
  critical: "Insert the helper ABOVE `@dataclass class VoiceTypingConfig` (module level, after _KNOWN_TABLES).
             Insert the ONE call in from_toml AFTER the table gate's `raise` block and BEFORE `def _overlay`
             — rebinding `data` so _overlay reads the normalized dict. Do NOT edit S1's gate or the Mapping
             check. Do NOT mutate the caller's mapping."

# MUST READ — the parallel S1 contract (the gate this task carves out of; same file)
- file: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M3T1S1/PRP.md
  why: "S1 adds `from dataclasses import dataclass, field, fields`; inserts in _overlay right before
        `section_cls(**section)`: known=[f.name for f in fields(section_cls)]; unknown=set(section)-set(known);
        `raise ValueError(f\"[{table_name}] unknown key(s) {', '.join(sorted(unknown))} (known: {', '.join(known)})\")`;
        switches the table gate to ValueError; rewrites the docstring; edits test_config.py (moves 6 tests,
        adds test_prd_sample_output_graceful_stop_names_section_key_and_known_set) + test_daemon.py."
  critical: "S1's NEW tests `test_prd_sample_output_graceful_stop_names_section_key_and_known_set` (dict
             form) AND `test_unknown_key_via_load_file_names_section` (file form — writes `[output]\ngraceful_stop
             = false` and asserts `ValueError` via `load()`) BOTH pin the PRD-sample shape and assert it
             RAISES — both FAIL (DID NOT RAISE) once this alias lands. They are S1's pre-alias pins; after
             S2 the correct pins are THIS task's `test_output_graceful_stop_alias_loads_with_one_warning` and
             `test_output_graceful_stop_alias_via_prd_sample_file`. Resolution: convert BOTH to a
             genuinely-unknown-key variant (`graceful_stopp`), and say so in the subtask report — it is the
             intended sequencing (S1 = 'the PRD sample stays rejected until the alias lands'). Keep S1's
             `[asr] langauge` typo + no-value-leak + multi-key tests; convert BOTH S1 tests that use
             `[output] graceful_stop`. (`tests/test_daemon.py:2991` raises the message from a monkeypatched
             stub directly — unaffected, NO edit.)"

# MUST READ — the test file (idioms + where S1's tests live)
- file: tests/test_config.py
  why: "Imports: pytest, AsrConfig/FeedbackConfig/FilterConfig/OutputConfig/VoiceTypingConfig, cfgmod.
        Existing graceful_stop tests :242-292 (incl. `pytest.raises(TypeError, match='graceful_stop')` for
        AsrConfig(graceful_stop='false') at :291 — the BUG-007 path to reuse). Unknown-key test :138.
        NO existing pytest.warns usage — this task introduces it (stdlib idiom; no plugin needed)."
  critical: "Use `with pytest.warns(DeprecationWarning) as rec: ...; assert len(rec) == 1` for the
             exactly-once pin, and `warnings.catch_warnings(record=True) + simplefilter('always')` for the
             zero-warning case. Place the new tests next to S1's unknown-key tests."

# MUST READ — the Mode A anchor
- file: README.md
  why: "The config-table row `| `asr.graceful_stop` | `false` | … |` :614; the prose block :368-373
        ('Stop is IMMEDIATE by default (`asr.graceful_stop = false`, Rev 3) … `asr.graceful_stop`.') —
        add the alias sentence right after that paragraph. :640-641 is S1's note — DO NOT touch."
  critical: "README voice: em-dash, backticks, terse. ONE sentence."

# CONTEXT — the PRD sample (READ-ONLY; note in the report)
- file: PRD.md
  why: ":378 `[output]` header; :381 `graceful_stop = false`. Human-owned spec — the alias exists precisely
        so this sample keeps loading until the sample is fixed."
  critical: "Do NOT edit PRD.md. Record 'PRD.md:381 places graceful_stop under [output]; the deprecated
             alias keeps it loading' in the subtask report."

# CONTEXT — pytest config
- file: pyproject.toml
  why: "[tool.pytest.ini_options] :29 with NO filterwarnings → DeprecationWarning is not an error and
        pytest.warns catches it regardless."
  critical: "Add no pytest config. The warning must not be emitted under `pytest -W error` paths used
             elsewhere — verify the sweep has no `-W error` (it does not today)."
```

### Current Codebase tree (excerpt)

```bash
voice_typing/config.py      # <-- EDIT: +import warnings; +_absorb_deprecated_output_graceful_stop; +1 call in from_toml; +1 docstring sentence
tests/test_config.py        # <-- EDIT: +7 alias tests; remove S1's pre-alias PRD-repro pin (superseded)
README.md                   # <-- EDIT (Mode A): +1 sentence after :373
# NOT edited: PRD.md (sample :378-381 is human-owned), daemon.py, ctl.py, config.toml, test_daemon.py, README:640-641
```

### Desired Codebase tree

```bash
voice_typing/config.py    # MODIFIED
tests/test_config.py      # MODIFIED
README.md                 # MODIFIED
# NOTHING ELSE.
```

### Known Gotchas

```python
# CRITICAL #1 — NO EXISTING WARNING CHANNEL → USE warnings.warn(..., DeprecationWarning). config.py has no
#   logger and voice_typing/ never imports `warnings` (verified). The contract's default applies. Do NOT
#   invent a logging-based channel or a new ConfigWarning class. stacklevel=2 so the warning points at the
#   caller of from_toml (the daemon's load), not at the helper.

# CRITICAL #2 — EXACTLY ONE WARNING, IN BOTH BRANCHES. The move case AND the both-set case each warn ONCE
#   with the SAME message. A naive implementation that warns inside a loop over tables, or warns once per
#   key occurrence, or warns in both the "absorb" and the "drop" steps, produces two warnings — the tests
#   pin `len(rec) == 1`. Compute the warning from a single `if "graceful_stop" in output_section:` block.

# CRITICAL #3 — NEVER MUTATE THE CALLER'S MAPPING. `from_toml(data)` receives tomllib's dict (or a test's
#   dict). Build NEW dicts for `asr`/`output` (`dict(...)`), leave every other table reference as-is, and
#   return a NEW top-level dict. The mutation test pins it (and `from_toml_file`/`load` stay side-effect free).

# CRITICAL #4 — NORMALIZE UPSTREAM OF S1's GATE, NOT INSIDE IT. S1's `_overlay` computes
#   `set(section) - set(known)` for the `output` table. If `graceful_stop` is still in the `output` section
#   when `_overlay` runs, the gate raises ValueError and the alias never applies. Hence the helper runs
#   BEFORE `_overlay` is called (rebind `data`), and the `output` sub-dict it produces has NO graceful_stop.
#   Do NOT add a special case inside `_overlay` — that would violate S1's "isolated block" contract and
#   apply to every table.

# CRITICAL #5 — A NON-TABLE [output] IS LEFT ALONE. If `data["output"]` is not a Mapping (e.g. a string),
#   the helper must NOT touch it — the existing `_overlay` Mapping check raises the `must be a TOML table`
#   TypeError. Checking `isinstance(out, Mapping)` before reading `graceful_stop` avoids both a TypeError
#   on `.get`/`in` for a str and masking the real error. (A str HAS no 'graceful_stop' key but `'x' in 'abc'`
#   is substring semantics — a Mapping check is the only correct guard.)

# CRITICAL #6 — [asr] WINS, AND [asr]'S TYPE ERROR IS THE ONE THAT SURFACES. In the both-set case the
#   `[output]` copy is simply dropped; the `[asr]` value (even if wrong-typed) is what reaches
#   `AsrConfig.__post_init__`. In the move case the moved value is validated identically. Do NOT validate
#   the value inside the helper (no isinstance checks there) — reuse the existing TypeError path.

# CRITICAL #7 — S1's TWO PRE-ALIAS PIN TESTS WILL BREAK — THAT IS THE INTENDED SEQUENCING. S1 adds TWO
#   tests that use `[output] graceful_stop` (the PRD-sample shape) and assert it RAISES ValueError:
#     (1) `test_prd_sample_output_graceful_stop_names_section_key_and_known_set` — dict form,
#         `from_toml({"asr": {"language": "en"}, "output": {"graceful_stop": False}})`;
#     (2) `test_unknown_key_via_load_file_names_section` — FILE form: writes `[asr]\nlanguage = "en"\n[output]\n
#         graceful_stop = false` and asserts `pytest.raises(ValueError, match=r"\[output\] unknown key\(s\) graceful_stop")`
#         through `VoiceTypingConfig.load(str(f))`.
#   Once the alias lands, BOTH inputs load, so both fail with DID NOT RAISE — a red Level 2 focused run and
#   a red hermetic sweep (success criterion (f)). Convert BOTH to a genuinely-unknown-key variant so S1's
#   contract stays pinned without depending on the alias's absence:
#     (1) → `from_toml({"asr": {"language": "en"}, "output": {"graceful_stopp": False}})` and assert
#         "[output]" in m and "graceful_stopp" in m (keep the exact known-set assertion byte-identical);
#     (2) → file body `[asr]\nlanguage = "en"\n[output]\ngraceful_stopp = false\n`, match
#         r"\[output\] unknown key\(s\) graceful_stopp".
#   (Deleting either instead of converting is acceptable, but converting keeps S1's coverage.) Record BOTH
#   conversions in the subtask report. Keep S1's `[asr] langauge` typo + no-value-leak + multi-key tests
#   (they use genuinely unknown keys — untouched). `tests/test_daemon.py:2991` raises the message from a
#   monkeypatched stub directly — unaffected, NO edit. If S1 has NOT landed yet, add the `graceful_stopp`
#   variants yourself and leave a note for the sweep — never leave a test that contradicts the alias.

# CRITICAL #8 — THE MESSAGE IS THE CONTRACT WORDING, VERBATIM:
#   "[output].graceful_stop is deprecated; use [asr].graceful_stop — the value is applied"
#   (em-dash U+2014). Tests match on substrings `[output].graceful_stop is deprecated` and `[asr].graceful_stop`.

# CRITICAL #9 — ORDER IN from_toml: TABLE GATE → ALIAS → OVERLAYS. The BUG-006 gate must run first so a typo'd
#   TABLE (e.g. [outpt]) still fails before any alias logic; the alias must run before the overlays so the
#   gate inside _overlay sees the normalized output table. Do not place the call inside the `cls(...)`
#   expression.

# GOTCHA #10 — FULL PATHS/TIMEOUTS. `.venv/bin/python`; inner `timeout 300` on the focused run (bash 360);
#   `timeout 1500` on the hermetic sweep (bash 1560) with `--ignore=tests/test_feed_audio.py
#   --ignore=tests/test_streaming.py`. mypy N/A; ruff optional (/home/dustin/.local/bin/ruff).
```

## Implementation Blueprint

### Data models and structure

No data-model change. One pure helper:

```python
def _absorb_deprecated_output_graceful_stop(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return a normalized copy of `data` with a deprecated [output].graceful_stop moved to [asr]."""
```
Postconditions: never mutates `data`; if `data["output"]` is a Mapping carrying `graceful_stop`, the returned
`output` lacks it and (if `asr` didn't set it) the returned `asr` carries it; exactly one `DeprecationWarning`
in that case; otherwise returns `dict(data)` unchanged with no warning.

### Implementation Tasks (ordered)

```yaml
Task 0: PREFLIGHT (no mutation)
  - RUN: grep -n "graceful_stop" voice_typing/config.py | head        # :126 field, :205-208 guard
         grep -n "^import \|^from " voice_typing/config.py             # the stdlib import block (S1 adds `fields`)
         grep -n "_KNOWN_TABLES\|def from_toml\|def _overlay\|return cls(" voice_typing/config.py
         grep -n "def test_prd_sample_output_graceful_stop\|def test_from_toml_unknown_key_raises" tests/test_config.py
         sed -n '368,374p' README.md
  - EXPECTED: anchors located. If S1 has landed, `_overlay` already contains the ValueError gate and
    test_config.py contains BOTH `test_prd_sample_output_graceful_stop_names_section_key_and_known_set` AND
    `test_unknown_key_via_load_file_names_section` (to convert, Critical #7). If not, proceed — anchors are
    non-overlapping; re-run both suites at the end.

Task 1: EDIT voice_typing/config.py — import
  - ANCHOR: the stdlib import block (e.g. `import tomllib` line). ADD `import warnings` as its own line
    in alphabetical position (S1's `fields` edit is on the `from dataclasses import ...` line — different line).

Task 2: EDIT voice_typing/config.py — the helper (module level, after `_KNOWN_TABLES = frozenset(...)`,
        BEFORE `@dataclass class VoiceTypingConfig`) — see "Task 2 SOURCE".

Task 3: EDIT voice_typing/config.py — the call in from_toml
  - ANCHOR: the end of the BUG-006 gate block:
            if unknown:
                raise TypeError(          # (S1: ValueError) — DO NOT touch this raise
                    f"unknown config table(s): ..."
                )

        def _overlay(section_cls, table_name):
  - INSERT between them:  `data = _absorb_deprecated_output_graceful_stop(data)`
    (+ a one-line comment: "# Deprecated [output].graceful_stop → [asr] BEFORE the unknown-key gate (P1.M3.T1.S2).")
  - DOCSTRING: add one sentence after the unknown-keys sentence: "A deprecated `[output].graceful_stop` is
    accepted as an alias of `[asr].graceful_stop` — moved, applied, and warned once (P1.M3.T1.S2)."

Task 4: EDIT tests/test_config.py — +7 tests (see "Task 4 SOURCE"); convert BOTH of S1's pre-alias pins
        that use `[output] graceful_stop` (`test_prd_sample_output_graceful_stop_names_section_key_and_known_set`
        + `test_unknown_key_via_load_file_names_section`) to the `graceful_stopp` unknown-key variants (Critical #7).
        After this task NO test in the file may feed `[output] graceful_stop` through `from_toml`/`load`
        expecting a raise: `grep -n 'graceful_stop = false\\|"graceful_stop": False' tests/test_config.py`
        must show ONLY the alias tests (which expect success) — the check that can fail.

Task 5: EDIT README.md — ONE sentence after the :368-373 paragraph (see "Task 5 SOURCE").

Task 6: VALIDATE — focused run; hermetic sweep; scope guard; report the PRD.md:381 note + the S1-test replacement.
```

#### Task 2 SOURCE — the helper (verbatim; syntax-checked)

```python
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
```

> Note `Mapping` is already imported in config.py (`from typing import Any, Mapping` — used by the
> `_overlay` check), so no new typing import is needed. Verify at preflight; add `Mapping` to the import
> only if absent.

#### Task 4 SOURCE — tests (append near the unknown-key tests)

```python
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
```

> The both-set test's `cfg.asr.graceful_stop is True` relies on `[asr]` being overlaid from the
> normalized dict — `asr_section` in the helper is the ORIGINAL `asr` (which has `graceful_stop: True`);
> the helper does not add to it, so `normalized["asr"]` stays the original reference — correct.

#### Task 5 SOURCE — README.md (Mode A)

After the paragraph ending with `` `asr.graceful_stop`. `` (README.md:373), add as its own short paragraph:

```markdown
`[output].graceful_stop` (the placement used by an older sample config) is accepted as a deprecated
alias of `[asr].graceful_stop` — the value is applied and a `DeprecationWarning` is emitted once (shown
with `PYTHONWARNINGS=default` or `-W default`; Python hides `DeprecationWarning` by default).
```

> ACCURACY RULE (preflight defect, resolved): do NOT write "logged" / "a warning is logged" / anything
> implying the journal. There is no `warnings`→`logging` bridge in `voice_typing/`, and the default filter
> drops a `DeprecationWarning` attributed to a library module (verified live with the real call shape:
> console-script entry → `config.load` → `from_toml` → helper with `stacklevel=2` → silent). The
> sentence above is the checked wording; Level 3's two runs prove both halves of it.

### Implementation Patterns & Key Details

```python
# THE CARVE-OUT — normalize upstream of the gate, never inside it (Critical #4/#9):
if unknown:                                   # BUG-006 table gate (S1: raises ValueError) — untouched
    raise ...
data = _absorb_deprecated_output_graceful_stop(data)   # <-- HERE: before _overlay reads anything
def _overlay(section_cls, table_name): ...

# THE HELPER'S SHAPE (Critical #2/#3/#5/#6):
out = data.get("output")
if not isinstance(out, Mapping) or "graceful_stop" not in out:   # non-table left alone; nothing to do
    return dict(data)
warnings.warn("<contract message>", DeprecationWarning, stacklevel=2)   # exactly once
normalized = dict(data); normalized["output"] = {k: v for k, v in out.items() if k != "graceful_stop"}
if "graceful_stop" not in asr_section:                                 # [asr] wins when both set
    normalized["asr"] = {**asr_section, "graceful_stop": out["graceful_stop"]}
return normalized
```

### Integration Points

```yaml
CONFIG (voice_typing/config.py):
  - import: "+import warnings"
  - new helper: "_absorb_deprecated_output_graceful_stop(data) -> dict (module level, before VoiceTypingConfig)"
  - from_toml: "+one call after the table gate, before the overlays; +one docstring sentence"
  - unchanged: "S1's _overlay ValueError gate, the Mapping TypeError, the __post_init__ bool guard (TypeError)"
WARNING CHANNEL: "warnings.warn(..., DeprecationWarning, stacklevel=2) — none existed before (verified)"
CONSUMERS: "none new — absorbed inside from_toml; from_toml_file/load inherit it"
DOCS: "README.md +1 sentence after :373 (Mode A): alias accepted; a DeprecationWarning is emitted once;
             visible with PYTHONWARNINGS=default / -W default; hidden by default. NOT 'logged', NOT 'journal'.
             README:640-641 = S1's note for P1.M5.T2.S1 — untouched"
WARNING VISIBILITY: "NO warnings->logging bridge in voice_typing/ (verified live). Under the shipped daemon
             the warning is emitted and silently dropped (attributed to voice_typing.config.from_toml, not
             __main__; the default filter hides DeprecationWarning). Journal visibility is NOT wired and is
             OUT OF SCOPE — report 'journal visibility: not wired, out of scope' in the subtask report."
PRD: "PRD.md:378-381 sample is human-owned — NOT edited; noted in the subtask report"
```

## Validation Loop

> FULL PATHS; two timeouts (AGENTS.md). No pipeline checks are configured — this loop is the gate.

### Level 1: Syntax + the contract, live (immediate)
```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python -m py_compile voice_typing/config.py && echo "L1 py_compile OK"
grep -n "^import warnings\|_absorb_deprecated_output_graceful_stop" voice_typing/config.py   # import + def + 1 call
.venv/bin/python - <<'PY'
import warnings
from voice_typing.config import VoiceTypingConfig, OutputConfig
with warnings.catch_warnings(record=True) as rec:
    warnings.simplefilter("always")
    cfg = VoiceTypingConfig.from_toml({"asr": {"language": "en"}, "output": {"graceful_stop": False}})
assert cfg.asr.graceful_stop is False and cfg.output == OutputConfig(), (cfg.asr, cfg.output)
assert len(rec) == 1 and issubclass(rec[0].category, DeprecationWarning), rec
assert "[output].graceful_stop is deprecated" in str(rec[0].message)
print("L1 OK (PRD sample shape loads; ONE DeprecationWarning):", rec[0].message)
with warnings.catch_warnings(record=True) as rec2:
    warnings.simplefilter("always")
    VoiceTypingConfig.from_toml({"asr": {"language": "en"}})
assert rec2 == [], rec2
print("L1 OK (no warning when neither is set)")
try:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        VoiceTypingConfig.from_toml({"asr": {}, "output": {"graceful_stop": "false"}})
    raise SystemExit("L1 FAIL: wrong type not rejected")
except TypeError as e:
    assert "graceful_stop" in str(e); print("L1 OK (moved value is type-validated):", e)
PY
```

### Level 2: Focused tests (THE gate)
```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_daemon.py -q      # bash-tool timeout 360
# Expected: 0 failed. Includes the 7 alias tests, S1's moved/new tests (with its PRD-repro pin replaced
# by the graceful_stopp variant — Critical #7), and the UNCHANGED TypeError tests.
timeout 120 .venv/bin/python -m pytest tests/test_config.py -q -k "graceful_stop_alias" -v   # 7 passed
```

### Level 3: The PRD sample file end-to-end (real file, no daemon) — run TWICE (checks the doc wording)
```bash
cd /home/dustin/projects/voice-typing
printf '[asr]\nlanguage="en"\n[output]\ngraceful_stop=false\n' > /tmp/vt_sample.toml

# 3a — WITH -W always: exactly ONE stderr line, value applied, no traceback/ValueError.
.venv/bin/python -W always -c "from voice_typing.config import VoiceTypingConfig; c=VoiceTypingConfig.load('/tmp/vt_sample.toml'); print('asr.graceful_stop =', c.asr.graceful_stop)" 2>/tmp/vt_sample.err
#   EXPECT stdout: asr.graceful_stop = False
#   EXPECT /tmp/vt_sample.err: exactly ONE line matching 'DeprecationWarning: [output].graceful_stop is deprecated'
#          and NO 'Traceback' / 'ValueError' in it.
grep -c 'DeprecationWarning: \[output\]\.graceful_stop is deprecated' /tmp/vt_sample.err     # → 1
grep -qE 'Traceback|ValueError' /tmp/vt_sample.err && echo 'L3 FAIL: raised' || echo 'L3 ok: no error'

# 3b — WITHOUT any -W / PYTHONWARNINGS (the shipped daemon's default filters): SILENT success.
env -u PYTHONWARNINGS .venv/bin/python -c "from voice_typing.config import VoiceTypingConfig; c=VoiceTypingConfig.load('/tmp/vt_sample.toml'); print('asr.graceful_stop =', c.asr.graceful_stop)" 2>/tmp/vt_sample.err2
#   EXPECT stdout: asr.graceful_stop = False   (the value IS applied)
#   EXPECT /tmp/vt_sample.err2: EMPTY (wc -c → 0) — the DeprecationWarning is emitted and dropped by the
#          default filter (attributed to voice_typing.config.from_toml, not __main__; no warnings->logging
#          bridge exists in voice_typing/). This run is what makes the README wording checkable: if the
#          stderr is NON-empty here, the "hidden by default" clause is false — fix the sentence, not the code.
test "$(wc -c < /tmp/vt_sample.err2)" -eq 0 && echo 'L3 ok: silent under default filters (doc claim holds)' || { echo 'L3 FAIL: not silent — README wording is wrong'; cat /tmp/vt_sample.err2; }

rm -f /tmp/vt_sample.toml /tmp/vt_sample.err /tmp/vt_sample.err2
# NOTE: neither run uses a daemon; the shipped entry point (voice_typing.daemon:main) applies the same
# default filters — 3b reproduces its behavior (no PYTHONWARNINGS, no -W, no captureWarnings in voice_typing/).
```

### Level 4: Hermetic sweep + scope guard + the two report notes
```bash
cd /home/dustin/projects/voice-typing
timeout 1500 .venv/bin/python -m pytest tests -q --tb=short -p no:cacheprovider \
  --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py      # bash-tool timeout 1560
# Expected: 0 failed. (Any other suite that loaded the PRD sample and pinned a rejection would surface here — none known.)
git status --short      # config.py, tests/test_config.py, README.md (+ S1's daemon.py/test_daemon.py if in the same tree)
git diff README.md | grep -cE '^\+[^+]'   # EXPECT 3 — the ONE added paragraph (the 3-line alias sentence); :640-641 untouched.
                                           # (The old `'^\+'` form also matched the `+++ b/README.md` header → 4; `[^+]` excludes it.)
git diff README.md | grep -E '^\+[^+]' | grep -ciE 'logged|journalctl' && echo 'L4 FAIL: README claims logging/journal' || echo 'L4 ok: README wording matches real behavior'
git diff voice_typing/config.py | grep -E '^[-+]' | grep -vE '^(\+\+\+|---)' | grep -E 'raise|fields\(' && echo "NOTE: touching S1's gate — must be empty" || echo "OK: S1's gate lines untouched by this task"
# REPORT (not a gate): "PRD.md:378-381 places graceful_stop under [output]; the deprecated alias keeps it loading.
#   S1's TWO pre-alias pins were converted to graceful_stopp unknown-key variants (intended sequencing):
#   test_prd_sample_output_graceful_stop_names_section_key_and_known_set (dict form) AND
#   test_unknown_key_via_load_file_names_section (file form). S1's langauge/no-value-leak/multi-key tests
#   untouched; tests/test_daemon.py:2991 is a stub — unaffected.
#   journal visibility: not wired, out of scope — voice_typing/ has no warnings->logging bridge; under the
#   daemon the DeprecationWarning is emitted and silently dropped (default filter). README says so."
# Doc-claim check (the false 'logged'/journal claim must be gone):
grep -nEi 'logged once|warning is logged|journalctl.*deprecat' README.md && echo 'L4 FAIL: README claims journal/logging' || echo 'L4 ok: README wording matches real behavior'
```

## Final Validation Checklist

### Technical Validation
- [ ] py_compile OK; `import warnings` + the helper + ONE call present; L1 live probes all print OK.
- [ ] Focused run green (7 alias tests + S1's tests); hermetic sweep 0 failed.
- [ ] L3: the PRD sample file loads via `load()` with one `DeprecationWarning` line on stderr, no traceback.

### Feature Validation
- [ ] PRD-sample shape → `asr.graceful_stop is False`, `output == OutputConfig()`, exactly ONE warning with the contract wording.
- [ ] Both-set → `[asr]` wins, copy dropped, ONE warning; neither → zero warnings.
- [ ] Moved value type-validated (`"false"` → `TypeError` naming `graceful_stop`).
- [ ] Non-table `[output]` → Mapping `TypeError`; other unknown `[output]` keys → S1's `ValueError`; caller mapping unmutated.

### Code Quality Validation
- [ ] The carve-out is upstream of S1's gate (a normalized copy); S1's gate, the Mapping check and the bool guard are byte-identical.
- [ ] Stdlib only (`warnings`); no new deps; no new pytest config.
- [ ] Only the 3 files changed by this task.

### Documentation & Deployment
- [ ] `from_toml` docstring + helper docstring document the alias (Mode A); README +1 sentence after :373.
- [ ] PRD.md:381 misplacement + the S1-test replacement + 'journal visibility: not wired, out of scope' are recorded in the subtask report (PRD untouched).
- [ ] The README sentence claims ONLY what Level 3 proves: emitted once; visible with `PYTHONWARNINGS=default`/`-W default`; hidden by default. No "logged"/journal wording (Level 4 grep is empty).
- [ ] The warning is a `DeprecationWarning` with `stacklevel=2` — visible under `-W always`/default pytest, not an error.

## Anti-Patterns to Avoid

- ❌ Don't special-case `graceful_stop` inside `_overlay` or S1's gate — normalize the mapping upstream (Critical #4).
- ❌ Don't mutate the caller's `data` — build new dicts (Critical #3).
- ❌ Don't warn more than once (per branch, per key, or per table pass) — the tests pin `len(rec) == 1` (Critical #2).
- ❌ Don't validate the value inside the helper — let `AsrConfig.__post_init__` raise the existing `TypeError` (Critical #6).
- ❌ Don't touch a non-Mapping `[output]` — the Mapping check must still raise (Critical #5).
- ❌ Don't use a logger or a custom warning class — none exists; the contract says `warnings.warn(..., DeprecationWarning)` (Critical #1).
- ❌ Don't claim the warning is "logged" or reaches `journalctl` — there is no `warnings`→`logging` bridge and the default filter drops a library-attributed `DeprecationWarning`; the README must say "shown with `PYTHONWARNINGS=default` or `-W default`; hidden by default" (Level 3b proves the silence). Wiring journal visibility is out of scope — report it, don't build it.
- ❌ Don't run Level 3 only with `-W always` — that masks the silent-by-default truth the docs must match; run 3b WITHOUT any flag and assert empty stderr.
- ❌ Don't run the alias before the BUG-006 table gate (Critical #9).
- ❌ Don't leave S1's pre-alias pin test asserting the PRD repro raises — replace it with a genuinely-unknown-key variant (Critical #7).
- ❌ Don't edit PRD.md (human-owned sample), README:640-641 (S1's note), daemon.py, ctl.py, config.toml, or test_daemon.py.
- ❌ Don't drop the em-dash from the warning message (Critical #8).

---

**Confidence Score: 9/10** — the facts (real key, PRD sample placement, no existing warning channel,
current `from_toml` code, S1's carve-out contract, field order, pytest config) are all verified from the
live tree; the helper, tests and README sentence are given verbatim and the helper is syntax-checked;
and every rule has a test that fails when violated (one-warning count, mutation, type validation,
non-table passthrough, zero-warning control). The −1 reserves the parallel same-file coordination with
S1 (non-overlapping anchors, but S1's own pre-alias PRD-repro pin must be replaced when it lands — an
intended sequencing step spelled out in Critical #7) and the small chance `Mapping` is not yet imported
in config.py (checked at preflight).

# PRP — P1.M3.T1.S1: Reject unknown config keys/tables with a friendly `[section]` error; one-line daemon log (BUG-005)

## Goal

**Feature Goal**: Make a typo'd config key or table fail with the repo's **friendly `[section] …` error** instead of a raw dataclass `TypeError`, and make the daemon's boot failure a **single friendly journal line** instead of a traceback. Today `from_toml._overlay` calls `section_cls(**section)` unchecked → `TypeError: OutputConfig.__init__() got an unexpected keyword argument 'graceful_stop'`; `daemon.main()` logs it via `logger.exception` and returns 1, so under `Restart=on-failure` a one-key typo is a boot crash-loop with an unfriendly journal (the PRD §4.5 sample itself triggers it). Fix: an unknown-key gate in `_overlay` raising `ValueError("[<table>] unknown key(s) a, b (known: …)")`, the same `ValueError` for unknown top-level tables (keeping the known-set wording), and a `(TypeError, ValueError)` branch in `daemon.main()` that logs ONE `logger.error("failed to load config: %s", exc)` line. Wrong-typed values keep raising `TypeError` exactly as today.

**Deliverable** (2 source files + 2 test files; no new files):
1. `voice_typing/config.py` — import `fields`; in `_overlay` reject unknown keys with the friendly `ValueError` BEFORE `section_cls(**section)`; change the unknown-TABLE gate from `TypeError` to `ValueError` (wording kept); update the `from_toml` docstring.
2. `voice_typing/daemon.py` — `main()`'s config-load `except`: a `(TypeError, ValueError)` branch logging one `logger.error` line (no traceback) + `return 1`; keep `logger.exception` for anything else.
3. `tests/test_config.py` — MOVE the six pinned tests (`TypeError` → `ValueError`, keeping their `match=` strings); fix two stale comments; ADD the PRD-sample repro, an `[asr] langauge` typo case, a no-value-leak case, and a file-based `load()` repro.
4. `tests/test_daemon.py` — ADD the one-line-log test (and a negative control proving the split is enforced).

**Success Definition**:
- (a) `VoiceTypingConfig.from_toml({"asr": {"language": "en"}, "output": {"graceful_stop": False}})` (the PRD §4.5 repro) raises `ValueError` whose message names `[output]`, `graceful_stop`, and the known set `backend, append_space, streaming, stream_chunks, delivery, tmux_pane_seed` — never a raw `TypeError`.
- (b) Any unknown key in any table → `ValueError` `[<table>] unknown key(s) <keys> (known: <fields in declaration order>)`; unknown top-level tables → `ValueError` with the existing `unknown config table(s): [x]; known tables: …` wording.
- (c) Wrong-TYPED values still raise `TypeError` naming the field + value (the `__post_init__` guards are untouched; their tests stay green byte-identical); a scalar-where-a-table-is-expected still raises `TypeError`.
- (d) `daemon.main()` with a config `ValueError`/`TypeError` returns 1 and logs exactly ONE ERROR record with `exc_info is None` and message `failed to load config: <message>`; any other exception keeps the traceback form (`exc_info` set).
- (e) `timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_daemon.py -q` → 0 failed; the hermetic sweep (`--ignore` the two real-model suites) → 0 failed.
- (f) Only the 4 files change. NOT README.md (record its stale line for the docs sweep — §Gotcha), NOT PRD.md (the sample is human-owned), NOT ctl.py/config.toml.

## User Persona

**Target User**: the operator who hand-edits `~/.config/voice-typing/config.toml` (or copies the PRD sample verbatim) and then reads `journalctl --user -u voice-typing` to find out why the daemon won't stay up.

**Use Case**: `[output] graceful_stop = false` (the PRD's own placement; the real key is `[asr].graceful_stop`). Today: a dataclass traceback every 2 s. After: one line — `failed to load config: [output] unknown key(s) graceful_stop (known: backend, append_space, streaming, stream_chunks, delivery, tmux_pane_seed)` — actionable from the journal alone.

**Pain Points Addressed**: an unreadable crash-loop journal; a Python-internal error naming a dataclass instead of the user's section and key; no hint of what the valid keys are.

## Why

- **PRD §4.5 fail-fast posture + the repo's own convention**: every other config error is `[section] key …`. The unknown-key path is the lone raw-`TypeError` outlier — and the PRD sample triggers it (validation Issue 3, PRD-side).
- **Crash-loop hygiene (§4.9 `Restart=on-failure`)**: the daemon MUST return 1 on a config error (it does); the fix makes the journal *useful* rather than changing the policy.
- **Unblocks P1.M3.T1.S2**: the deprecated `[output].graceful_stop` alias task carves the alias out of THIS gate — so the gate must be an isolated, obvious block before `section_cls(**section)`.
- **Small, surgical, pure-stdlib**: `dataclasses.fields` + a set difference + a logging branch. No new deps, no protocol/config change.

## What

An unknown-key gate in `from_toml._overlay` (friendly `ValueError`, known set in field order), the unknown-table gate switched to `ValueError` (wording kept), a `(TypeError, ValueError)` one-line-log branch in `daemon.main()`, and the test moves/additions that pin all of it.

### Success Criteria

- [ ] `fields` is imported in config.py; `_overlay` raises `ValueError(f"[{table_name}] unknown key(s) {…} (known: {…})")` before `section_cls(**section)`.
- [ ] Unknown top-level tables raise `ValueError` with the existing wording (`cancell` / `typo` / `known tables: … log` still match).
- [ ] The six pinned tests now use `pytest.raises(ValueError, match=…)`; the two stale comments say ValueError; the section-not-a-table + wrong-type tests are untouched and still pass.
- [ ] New tests: PRD-sample `[output] graceful_stop` repro (names section/key/known set); `[asr] langauge` typo; no-value-leak; file-based `load()` repro.
- [ ] `daemon.main()` logs ONE line (no `exc_info`) for config `ValueError`/`TypeError` and keeps the traceback for anything else — both pinned by tests.
- [ ] Focused run + hermetic sweep green; `git status --short` == the 4 files.

## All Needed Context

### Context Completeness Check

_Pass._ The defect is confirmed at the source with verbatim code for both edit sites; the one missing import (`fields`) is identified; every pinned test is located with its current `match=` strings and classified MOVE vs KEEP; the friendly-message format and the live `OutputConfig` field order are pinned; the `tomllib.TOMLDecodeError ⊂ ValueError` consequence is verified; the README discrepancy with the contract's premise is surfaced with a resolution; and the downstream S2 carve-out shape is stated.

### Documentation & References

```yaml
# MUST READ — verbatim code, the fix, the pinned-test MOVE/KEEP set, new tests, README note, scope
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M3T1S1/research/friendly_config_errors.md
  why: "§1 the defect at exact lines (config.py _overlay; daemon.py :6865-6869). §2 the verbatim
        current code of both sites + the import gap (`fields` NOT imported). §3 THE FIX: the
        _overlay gate, the table-gate TypeError→ValueError (wording kept), the daemon split
        (one-line for (TypeError, ValueError), traceback otherwise), the docstring rewrite, and
        the verified TOMLDecodeError⊂ValueError consequence. §4 the pinned tests to MOVE (:138,
        :341, :382, :388, :396, :402) vs KEEP as TypeError (:144, :160-171), the two stale comments
        (:153, :185), and the NEW tests incl. the daemon one-line-log test + its negative control.
        §5 the README:640-641 discrepancy + resolution. §6 downstream S2 carve-out + scope."
  section: "ALL load-bearing — §3 and §4 are the spec."

# MUST READ — the file being edited (verbatim anchors in research §2)
- file: voice_typing/config.py
  why: "Imports :38-41 (`from dataclasses import dataclass, field` → add `fields`). from_toml
        (~:672-712): the BUG-006 table gate (`raise TypeError(f\"unknown config table(s): … known
        tables: …\")`), the nested `_overlay` with the Mapping TypeError (KEEP) and
        `return section_cls(**section)` (:694 — insert the gate right before it), and the docstring
        promising TypeError. Friendly precedents to mirror: `[asr] auto_stop_idle_seconds expects …`
        (:160), `[asr] device must be \"cuda\" or \"cpu\"` (:218, ValueError-for-bad-value)."
  critical: "Do NOT touch the __post_init__ type guards (TypeError naming the field is the contract
             for wrong TYPES). Do NOT change the Mapping check (TypeError). Keep the table message
             wording (pinned matches). Keep the gate an isolated block right before section_cls()
             — P1.M3.T1.S2 carves the deprecated [output].graceful_stop alias out of it."

# MUST READ — the daemon catch site (verbatim anchor in research §2)
- file: voice_typing/daemon.py
  why: "main() :6842; the config-load try/except at :6865-6869 (`except Exception: _setup_logging(
        \"INFO\"); logger.exception(\"failed to load config; exiting\"); return 1`). `VoiceTypingConfig`
        is the name used for the load call (monkeypatch target for the test)."
  critical: "Insert the (TypeError, ValueError) branch BEFORE the generic except; both call
             _setup_logging(\"INFO\") first (logging may not be configured yet) and return 1. Keep
             the generic branch's logger.exception for non-config errors."

# MUST READ — the pinned tests (MOVE these; KEEP the others)
- file: tests/test_config.py
  why: "MOVE → ValueError: :138 test_from_toml_unknown_key_raises, :341 test_cancel_unknown_key_raises,
        :382 test_unknown_top_level_table_raises, :388 (:match \"cancell\"), :396 (match \"typo\"),
        :402 (match \"known tables.*\\\\blog\\\\b\"). KEEP as TypeError: :144 section-not-a-table,
        :160-171 wrong-type tests. STALE COMMENTS to fix: :153, :185. Add the new tests next to the
        existing unknown-key tests."
  critical: "Keep each moved test's existing match= string verbatim (all still present in the new
             messages). Never 'fix' a wrong-type test to ValueError."

# MUST READ — where the daemon test goes (pattern)
- file: tests/test_daemon.py
  why: "`daemon.main()` is already exercised around :2959-3016 with lifecycle fakes
        (_patch_main_lifecycle). The config-failure path returns BEFORE any lifecycle object is
        built, so the new test needs only `monkeypatch.setattr(daemon.VoiceTypingConfig, \"load\",
        raiser)` + caplog — no fakes."
  critical: "Assert exactly ONE record, exc_info is None, and the exact message; add the negative
             control (RuntimeError → traceback form) so the split cannot silently collapse."

# CONTEXT — the README line the contract's grep surfaces (DO NOT EDIT here; record for the sweep)
- file: README.md
  why: ":640-641 — 'The config loader (`config.py`) rejects unknown keys — and unknown top-level
        tables — with `TypeError`…'. It NAMES the exception type, so the contract's premise ('README
        documents keys, not error formats') does not hold for this line; it becomes stale after the
        change."
  critical: "Per the contract, NO README edit in this task. Record the one-word fix (`TypeError` →
             `ValueError` at README:640-641) in the result for P1.M5.T2.S1 (README staleness sweep).
             Level 4 greps + reports it; it never fails the gate."

# CONTEXT — the parallel task (disjoint)
- file: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M2T3S1/PRP.md
  why: "P1.M2.T3.S1 (IN PARALLEL) removes the redundant format_usage() in ctl.py's parse_argv +
        tests/test_voicectl.py. Zero overlap with config.py/daemon.py/test_config.py/test_daemon.py."
  critical: "No conflict."
```

### Current Codebase tree (excerpt)

```bash
voice_typing/
  config.py            # <-- EDIT: +fields import; _overlay unknown-key gate; table gate → ValueError; docstring
  daemon.py            # <-- EDIT: main() config-load except → one-line (TypeError, ValueError) branch
tests/
  test_config.py       # <-- EDIT: move 6 pinned tests to ValueError; fix 2 comments; +4 new tests
  test_daemon.py       # <-- EDIT: +1 one-line-log test +1 negative control
README.md             # NOT edited (record :640-641 `TypeError` → `ValueError` for P1.M5.T2.S1)
PRD.md / config.toml / ctl.py   # NOT edited
```

### Desired Codebase tree

```bash
voice_typing/config.py    # MODIFIED
voice_typing/daemon.py    # MODIFIED
tests/test_config.py      # MODIFIED
tests/test_daemon.py      # MODIFIED
# NOTHING ELSE.
```

### Known Gotchas

```python
# CRITICAL #1 — WRONG TYPES KEEP TypeError. The __post_init__ guards ([asr] x expects str, got …) are
#   a DIFFERENT contract (the TYPE of a known key is wrong). Only UNKNOWN keys/tables move to
#   ValueError (the container is right, a NAME is wrong — the asr.device/backend bad-VALUE precedent).
#   tests/test_config.py:144 and :160-171 MUST stay TypeError and stay green untouched.

# CRITICAL #2 — `fields` IS NOT IMPORTED. config.py:41 is `from dataclasses import dataclass, field`.
#   Add `fields` or the gate NameErrors at import time (every test in the suite would fail).

# CRITICAL #3 — KEEP THE TABLE MESSAGE WORDING. The three table tests match "cancell", "typo", and
#   "known tables.*\blog\b" — all present in the existing message; only the exception class changes.
#   Rewriting the message (e.g. dropping "known tables:") breaks them for no reason.

# CRITICAL #4 — KNOWN SET IN FIELD ORDER, NOT SORTED. `[f.name for f in fields(section_cls)]` mirrors
#   config.toml's reading order (backend, append_space, streaming, stream_chunks, delivery,
#   tmux_pane_seed for OutputConfig — verified live). Sort the UNKNOWN keys (deterministic), not the
#   known list. The PRD-repro test pins this exact order.

# CRITICAL #5 — THE MESSAGE NAMES THE KEY, NEVER THE VALUE. A stray key's value may be a secret-
#   looking string; print only key names + the known set (the daemon's transcript/privacy posture).
#   The no-value-leak test pins it.

# CRITICAL #6 — THE DAEMON SPLIT IS TWO BRANCHES, ORDER MATTERS. `except (TypeError, ValueError)
#   as exc: … logger.error("failed to load config: %s", exc)` FIRST, then the generic `except
#   Exception: … logger.exception(...)`. Reversed, the generic branch swallows everything and the
#   one-line form never fires. Both must call _setup_logging("INFO") first and return 1 (keep the
#   Restart=on-failure contract: a bad config is still fatal).

# CRITICAL #7 — TOMLDecodeError IS A ValueError (verified). Malformed TOML now also gets the
#   one-line form (tomllib's own message is user-facing). This is an acceptable, friendlier
#   consequence — record it in the result; do NOT special-case it.

# CRITICAL #8 — THE GATE IS AN ISOLATED BLOCK RIGHT BEFORE section_cls(**section). P1.M3.T1.S2 will
#   pop the deprecated [output].graceful_stop alias before the unknown-set computation. Do not fold
#   the gate into the Mapping check or the dataclass call.

# GOTCHA #9 — THE README NAMES `TypeError` (README.md:640-641). The contract says no README edit; the
#   dedicated docs sweep (P1.M5.T2.S1) owns README staleness. Record the one-word fix in the result.
#   Level 4 reports it (never fails).

# GOTCHA #10 — FULL PATHS (.venv/bin/python); inner `timeout 300` on the focused run (bash 360) and
#   `timeout 1500` on the sweep (bash 1560); `--ignore=tests/test_feed_audio.py --ignore=tests/
#   test_streaming.py` (real-model suites). mypy N/A; ruff optional (/home/dustin/.local/bin/ruff).
```

## Implementation Blueprint

### Data models and structure

No data-model change. One import (`fields`) and one new raise-site in `_overlay`; one new `except` branch in `main()`. The error message format is the contract:

```python
# unknown KEY:   f"[{table_name}] unknown key(s) {', '.join(sorted(unknown))} (known: {', '.join(known)})"
# unknown TABLE: unchanged wording: f"unknown config table(s): [x]; known tables: asr, audio, …"  (now ValueError)
```

### Implementation Tasks (ordered)

```yaml
Task 0: REPRODUCE (RED) — no mutation
  - RUN: .venv/bin/python -c "from voice_typing.config import VoiceTypingConfig;
    VoiceTypingConfig.from_toml({'asr': {'language': 'en'}, 'output': {'graceful_stop': False}})"
  - EXPECTED (pre-fix): TypeError: OutputConfig.__init__() got an unexpected keyword argument 'graceful_stop'.
    Also: .venv/bin/python -c "from dataclasses import fields; from voice_typing.config import OutputConfig;
    print(', '.join(f.name for f in fields(OutputConfig)))"  → backend, append_space, streaming, stream_chunks,
    delivery, tmux_pane_seed (the known set the PRD-repro test pins).

Task 1: EDIT voice_typing/config.py — import + the _overlay gate
  - ANCHOR (:41): `from dataclasses import dataclass, field`  → `from dataclasses import dataclass, field, fields`
  - ANCHOR (in _overlay): `            return section_cls(**section)`
  - NEW (insert BEFORE that line; keep the Mapping TypeError above it unchanged):
            # BUG-005 fail-fast gate BEFORE the dataclass call: a typo'd key must surface in the
            # friendly [section] shape with the known set, never as a raw "unexpected keyword
            # argument" TypeError. ValueError (not TypeError): the container is right, a NAME is
            # wrong — the asr.device bad-VALUE precedent. Only KEY NAMES are printed (never values).
            # Isolated block on purpose: P1.M3.T1.S2 carves the deprecated [output].graceful_stop
            # alias out right here.
            known = [f.name for f in fields(section_cls)]
            unknown = set(section) - set(known)
            if unknown:
                raise ValueError(
                    f"[{table_name}] unknown key(s) {', '.join(sorted(unknown))} "
                    f"(known: {', '.join(known)})"
                )
            return section_cls(**section)

Task 2: EDIT voice_typing/config.py — table gate → ValueError + docstring
  - ANCHOR: the table gate's `raise TypeError(` (the `unknown config table(s): …` raise) → `raise ValueError(`.
    MESSAGE UNCHANGED.
  - DOCSTRING anchors: "Unknown keys raise TypeError (dataclass __init__ rejects them) so a" →
    "Unknown keys raise ValueError naming the section, the key(s) and the known set (BUG-005) so a";
    "top-level TABLES raise TypeError the same way (BUG-006)" → "top-level TABLES raise ValueError
    the same way (BUG-006)". Leave "a scalar where a table is expected raises TypeError via the
    Mapping check here" as-is (still true).

Task 3: EDIT voice_typing/daemon.py — the one-line branch
  - ANCHOR (:6865-6869):
        try:
            cfg = VoiceTypingConfig.load()
        except Exception:
            _setup_logging("INFO")
            logger.exception("failed to load config; exiting")
            return 1
  - NEW:
        try:
            cfg = VoiceTypingConfig.load()
        except (TypeError, ValueError) as exc:
            # A user config error (unknown key/table, wrong type, malformed TOML — TOMLDecodeError
            # is a ValueError): ONE friendly, actionable line — no traceback in the journal
            # (BUG-005). Still fatal (return 1) so Restart=on-failure keeps its contract.
            _setup_logging("INFO")
            logger.error("failed to load config: %s", exc)
            return 1
        except Exception:
            _setup_logging("INFO")
            logger.exception("failed to load config; exiting")
            return 1

Task 4: EDIT tests/test_config.py — MOVE the 6 pinned tests; fix 2 comments
  - :138 → `with pytest.raises(ValueError, match=r"\[output\] unknown key\(s\) bakcend"):`
  - :341 → `with pytest.raises(ValueError, match=r"\[cancel\] unknown key\(s\) on_backspce"):`
  - :382, :388, :396, :402 → `pytest.raises(TypeError, …)` → `pytest.raises(ValueError, …)` with each
    existing match= string UNCHANGED ("cancell", "typo", "known tables.*\\blog\\b").
  - Update the docstrings of the moved tests ("loud TypeError" → "friendly ValueError").
  - :153 comment → "Unknown keys already raise ValueError (test_from_toml_unknown_key_raises). A wrong TYPE";
    :185 comment → "unknown [cancel] keys raise ValueError via the BUG-005 gate".
  - DO NOT touch :144 or :160-171.

Task 5: ADD to tests/test_config.py — the new tests
  - test_prd_sample_output_graceful_stop_names_section_key_and_known_set:
      with pytest.raises(ValueError) as e: from_toml({"asr": {"language": "en"}, "output": {"graceful_stop": False}})
      m = str(e.value); assert "[output]" in m and "graceful_stop" in m
      assert "known: backend, append_space, streaming, stream_chunks, delivery, tmux_pane_seed" in m
  - test_asr_langauge_typo_names_known_set: match r"\[asr\] unknown key\(s\) langauge" and "language" in m.
  - test_multiple_unknown_keys_are_listed_sorted: {"output": {"zeta": 1, "alpha": 2}} → "alpha, zeta".
  - test_unknown_key_error_does_not_leak_value: {"output": {"secret_key": "hunter2"}} → "hunter2" not in m.
  - test_unknown_key_via_load_file_names_section (tmp_path): write the PRD repro to c.toml;
      VoiceTypingConfig.load(str(f)) → ValueError matching r"\[output\] unknown key\(s\) graceful_stop".

Task 6: ADD to tests/test_daemon.py — the one-line log test + negative control
  - test_main_config_error_logs_one_line_no_tracebook: monkeypatch.setattr(daemon.VoiceTypingConfig,
      "load", lambda *a, **k: (_ for _ in ()).throw(ValueError("[output] unknown key(s) graceful_stop
      (known: backend)"))); caplog.set_level(logging.ERROR, logger="voice_typing"); rc = daemon.main();
      assert rc == 1; recs = [r for r in caplog.records if r.levelno == logging.ERROR]; assert len(recs) == 1;
      assert recs[0].exc_info is None; assert recs[0].getMessage() == "failed to load config: [output]
      unknown key(s) graceful_stop (known: backend)".
  - test_main_unexpected_config_load_error_keeps_traceback: load raises RuntimeError("boom") → rc == 1,
      one ERROR record WITH exc_info, message "failed to load config; exiting".
  - (Place near the other main() tests; `import logging` if not already imported.)

Task 7: VALIDATE — focused run, then the hermetic sweep (see loop). Record the README:640-641 note
        for P1.M5.T2.S1 in the result. No git commit unless directed.
```

### Implementation Patterns & Key Details

```python
# The gate (Critical #2/#4/#5/#8) — isolated, right before the dataclass call:
known = [f.name for f in fields(section_cls)]          # field order (config.toml reading order)
unknown = set(section) - set(known)
if unknown:
    raise ValueError(f"[{table_name}] unknown key(s) {', '.join(sorted(unknown))} (known: {', '.join(known)})")
return section_cls(**section)                          # wrong TYPES still raise TypeError inside

# The daemon split (Critical #6) — specific branch FIRST, generic second:
except (TypeError, ValueError) as exc:                 # user config error → one line
    _setup_logging("INFO"); logger.error("failed to load config: %s", exc); return 1
except Exception:                                      # anything else → traceback
    _setup_logging("INFO"); logger.exception("failed to load config; exiting"); return 1

# The one-line-log test (the check that CAN FAIL): assert exactly one record AND exc_info is None —
# a collapsed `except Exception` with logger.exception would produce exc_info set → test fails.
```

### Integration Points

```yaml
CONFIG (voice_typing/config.py):
  - import: "from dataclasses import dataclass, field, fields"
  - from_toml._overlay: "+unknown-key ValueError gate before section_cls(**section)"
  - from_toml table gate: "TypeError → ValueError (wording unchanged)"
  - docstring: "[Mode A] unknown keys/tables → ValueError naming section/keys/known set"
DAEMON (voice_typing/daemon.py main):
  - config-load except: "+(TypeError, ValueError) → logger.error one-liner; generic → logger.exception; both return 1"
CONSUMERS:
  - P1.M3.T1.S2: "carves the deprecated [output].graceful_stop alias out of the _overlay gate"
  - P1.M5.T2.S1: "README:640-641 `TypeError` → `ValueError` (recorded in the result; not edited here)"
UNCHANGED: wrong-type __post_init__ guards (TypeError), Mapping check (TypeError), ctl.py, config.toml, PRD.md
```

## Validation Loop

### Level 1: Syntax + the contract, live (immediate)
```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python -m py_compile voice_typing/config.py voice_typing/daemon.py && echo "L1 py_compile OK"
grep -nE 'from dataclasses import' voice_typing/config.py                 # must include `fields`
.venv/bin/python - <<'PY'
from voice_typing.config import VoiceTypingConfig
try:
    VoiceTypingConfig.from_toml({"asr": {"language": "en"}, "output": {"graceful_stop": False}})
    raise SystemExit("L1 FAIL: no error raised")
except ValueError as e:
    m = str(e)
    assert "[output]" in m and "graceful_stop" in m, m
    assert "known: backend, append_space, streaming, stream_chunks, delivery, tmux_pane_seed" in m, m
    print("L1 OK (PRD repro):", m)
except TypeError as e:
    raise SystemExit(f"L1 FAIL: still a raw TypeError: {e}")
# wrong TYPE must STILL be TypeError:
try:
    VoiceTypingConfig.from_toml({"asr": {"auto_stop_idle_seconds": "thirty"}}); raise SystemExit("L1 FAIL")
except TypeError as e:
    assert "auto_stop_idle_seconds" in str(e); print("L1 OK (wrong type still TypeError)")
PY
```

### Level 2: Focused tests (THE gate for the move + the new tests)
```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_daemon.py -q      # bash-tool timeout 360
# Expected: 0 failed. Includes: the 6 moved ValueError tests, the 4+ new config tests, the 2 new
# daemon tests, and the UNCHANGED TypeError tests (:144, :160-171) still green.
timeout 120 .venv/bin/python -m pytest tests/test_config.py -q -k "unknown or wrong_type or string_for_float or bool_for_float or section_not_a_table" -v
# Expected: all ValueError tests are the unknown-key/table ones; every wrong-type test still raises TypeError.
```

### Level 3: The daemon log shape, end-to-end (real file, no daemon run)
```bash
cd /home/dustin/projects/voice-typing
printf '[asr]\nlanguage="en"\n[output]\ngraceful_stop=false\n' > /tmp/vt_bad.toml
.venv/bin/python - <<'PY'
import logging, io, sys
from voice_typing import daemon
stream = io.StringIO()
logging.basicConfig(stream=stream, level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
daemon.VoiceTypingConfig.load = lambda *a, **k: (_ for _ in ()).throw(
    ValueError("[output] unknown key(s) graceful_stop (known: backend, append_space, streaming, stream_chunks, delivery, tmux_pane_seed)"))
rc = daemon.main()
out = stream.getvalue()
assert rc == 1, rc
assert out.count("failed to load config") == 1, out
assert "Traceback" not in out and "unknown key(s) graceful_stop" in out, out
print("L3 OK: one friendly line, no traceback:\n" + out.strip())
PY
rm -f /tmp/vt_bad.toml
# Expected: prints "L3 OK" with the single ERROR line.
```

### Level 4: Hermetic sweep + scope guard + the README note
```bash
cd /home/dustin/projects/voice-typing
timeout 1500 .venv/bin/python -m pytest tests -q --tb=short -p no:cacheprovider \
  --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py      # bash-tool timeout 1560
# Expected: 0 failed (no other consumer pinned the raw TypeError — verified: none outside test_config.py).
git status --short      # this task: exactly config.py, daemon.py, test_config.py, test_daemon.py
# README note for the docs sweep (REPORT ONLY — never fails this task; do NOT edit README here):
grep -nE 'rejects unknown keys.*$|unknown top-level tables.*with `TypeError`' README.md \
  && echo "NOTE for P1.M5.T2.S1: README.md:640-641 says TypeError — change to ValueError" || true
```

## Final Validation Checklist

### Technical Validation
- [ ] py_compile OK; `fields` imported; L1 live probe: PRD repro → friendly `ValueError` with the exact known set; wrong type still `TypeError`.
- [ ] Focused run green; the 6 moved tests + new tests pass; :144/:160-171 untouched and green.
- [ ] L3: `daemon.main()` → rc 1, exactly ONE "failed to load config" line, no Traceback.
- [ ] Hermetic sweep 0 failed; only the 4 files changed.

### Feature Validation
- [ ] Unknown key → `[<table>] unknown key(s) <sorted keys> (known: <fields in order>)`; values never printed.
- [ ] Unknown table → `ValueError` with the existing wording.
- [ ] Daemon: `(TypeError, ValueError)` → one-liner; any other exception → traceback (both pinned).
- [ ] `from_toml` docstring updated (Mode A).

### Code Quality Validation
- [ ] The gate is an isolated block before `section_cls(**section)` (S2 carve-out point).
- [ ] No new deps; stdlib only (`dataclasses.fields`).
- [ ] No edits to README.md, PRD.md, ctl.py, config.toml, the `__post_init__` guards, or the Mapping check.

### Documentation & Deployment
- [ ] `from_toml` docstring reflects ValueError for unknown keys/tables.
- [ ] The README:640-641 `TypeError` → `ValueError` note is recorded in the result for P1.M5.T2.S1.
- [ ] The TOMLDecodeError-is-ValueError consequence is recorded in the result.

## Anti-Patterns to Avoid

- ❌ Don't change the `__post_init__` type guards or the Mapping check to ValueError — wrong TYPES stay `TypeError` (Critical #1).
- ❌ Don't forget the `fields` import — the gate NameErrors at import time otherwise (Critical #2).
- ❌ Don't rewrite the unknown-table message — the pinned matches depend on its wording (Critical #3).
- ❌ Don't sort the known list (field order is the contract) or print unknown-key VALUES (Critical #4/#5).
- ❌ Don't collapse the daemon split into one `except Exception` — the one-line form needs its own branch first (Critical #6).
- ❌ Don't fold the gate into the Mapping check or the dataclass call — S2 carves the alias out of it (Critical #8).
- ❌ Don't edit README.md in this task (contract) — record the one-word fix for P1.M5.T2.S1 instead (Gotcha #9).
- ❌ Don't edit PRD.md's §4.5 sample (`graceful_stop` under `[output]`) — human-owned; the deprecated alias is S2's job.
- ❌ Don't run pytest without the inner timeout / a bash timeout below the contract's (300→360, 1500→1560).

---

**Confidence Score: 9.5/10** — both edit sites are reproduced verbatim, the one hidden trap (missing `fields` import) is caught, every pinned test is classified MOVE vs KEEP with its `match=` string, the friendly format and the live `OutputConfig` field order are pinned, the daemon split has a test that fails if it collapses, the `TOMLDecodeError ⊂ ValueError` consequence is verified and disclosed, and the README discrepancy with the contract's premise is surfaced with a scope-respecting resolution. The −0.5 reserves only the S2 carve-out (the PRD sample stays rejected, now with a friendly line, until the alias lands — the intended order).

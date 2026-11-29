# Research: state_file type + min_chars range validation (P1.M2.T1.S1 / BUG-004 parts 1+3)

## 1. The gaps (verified at HEAD; baseline `test_config.py + test_config_repo_default.py` = 87 passed)

- **`[feedback] state_file`** — `FeedbackConfig.__post_init__` validates `notify_ms` (type + range)
  and the two bools, but its own docstring says "state_file is still validated only at file-open".
  So `state_file = 123` / `true` / `[]` / `1.5` all LOAD; `resolved_state_file()` returns a truthy
  non-string verbatim → the first state write raises `TypeError: 'int' object is not callable`
  far from the config mistake.
- **`[filter] min_chars`** — `FilterConfig.__post_init__` has the non-bool-int guard (TypeError)
  but NO range check: `min_chars = -1` / `-999` loads (a negative threshold never rejects
  anything — harmless-looking but a typo'd config must fail loudly per PRD §4.5 / BUG-007).

## 2. The fix (prompt_and_config.md §"BUG-004", verbatim intent)

"field-named `TypeError` for wrong Python types, `ValueError` for valid type with disallowed value.
`daemon.py::main` already catches config load failure before constructing feedback/daemon; do not
rework startup logging. `FeedbackConfig.state_file` must be a `str` even when falsey; `''` still
triggers lazy XDG resolution, nonempty strings are still returned verbatim. No existence/absolute-
path tightening. `FilterConfig.min_chars`: preserve non-bool int type guard and add `>= 0` (zero
works); do not change blocklist/filter semantics."

- **state_file**: add at the TOP of `FeedbackConfig.__post_init__` (before the notify_ms guard):
  `if not isinstance(self.state_file, str): raise TypeError(f"[feedback] state_file expects str, got {type(self.state_file).__name__}: {self.state_file!r}")`.
  `isinstance(..., str)` rejects False/0/[]/1.5/None uniformly — including FALSEY non-strings, which
  a naive `if not self.state_file` check would wave through. `""` stays valid (lazy XDG). No
  path-existence/absoluteness tightening.
- **min_chars**: AFTER the existing non-bool-int TypeError guard, add
  `if _v < 0: raise ValueError(f"[filter] min_chars must be a nonnegative integer, got {_v}")`.
  Zero stays valid. Type guard first (a wrong type still raises the TypeError).
- Docstrings (Mode A): FeedbackConfig's "state_file is still validated only at file-open" sentence →
  now type-checked at load; FilterConfig's docstring gains the range note. config.toml inline
  comments (:72 state_file, :80 min_chars) gain a short "must be a string / nonnegative" note.

## 3. Precedents to mirror (exact shapes)

- `FeedbackConfig.notify_ms` range guard + `test_notify_ms_range_rejects` (test_config.py:888):
  `for bad in (-1, -2500): pytest.raises(ValueError, match="notify_ms")` on BOTH direct
  construction and `from_toml`; the zero-valid control.
- `test_filter_min_chars_wrong_type_raises` (:605): `for bad in ("two", 2.0, True, None, [2])`.
- `test_type_guard_precedes_range_check` (:898): wrong type → the TypeError, never the range branch.
- `test_range_repro_through_toml_file(tmp_path)` (:916): the actual `from_toml_file` boundary.
- `test_resolved_state_file_*` (:785-803): the lazy-XDG / verbatim / RuntimeError behaviors that
  must stay byte-identical for VALID inputs.

## 4. Tests to add (tests/test_config.py, beside the notify_ms/min_chars guards)

1. `test_state_file_wrong_type_raises` — `for bad in (123, 1.5, True, False, [], ["/tmp/x"], None)`
   → `TypeError(match="state_file")` on direct `FeedbackConfig(state_file=bad)` AND
   `from_toml({"feedback": {"state_file": bad}})`. (Falsey non-strings False/0/[]/None included.)
   NOTE TOML: `None`/`False` are not TOML values — `from_toml` can't carry None; keep None for the
   direct-construction leg only; `false` IS valid TOML.
2. `test_state_file_valid_strings_unchanged` — `""` (lazy XDG: with `XDG_RUNTIME_DIR` monkeypatched →
   `<RUNTIME>/voice-typing/state.json`; unset → RuntimeError) and `"/tmp/custom-state.json"`
   (returned verbatim). (The existing `test_resolved_state_file_*` already pin this — keep them
   green; add one combined control if desired, do not duplicate.)
3. `test_min_chars_negative_raises_value_error` — `for bad in (-1, -999)` → `ValueError(match="min_chars")`
   on direct + `from_toml`; controls: `0` valid (`FilterConfig(min_chars=0)`), `2` default unchanged.
4. `test_min_chars_type_guard_precedes_range` — `True`/`"two"` → `TypeError(match="min_chars")`
   (never the range branch).
5. `test_state_file_and_min_chars_repro_through_toml_file(tmp_path)` — two real files:
   `[feedback]\nstate_file = 123\n` → TypeError naming state_file; `[filter]\nmin_chars = -1\n` →
   ValueError naming min_chars; a third file with `state_file = ""` + `min_chars = 0` loads clean.

## 5. Scope + parallel

- Files: `voice_typing/config.py` (two guards + docstrings), `config.toml` (two inline comments),
  `tests/test_config.py` (additive). `tests/test_config_repo_default.py` untouched (defaults
  unchanged → parity holds).
- Parallel P1.M1.T4.S2: `integrations/pi/session.ts` + its tests/docs — zero overlap.
- Sibling S2/S3 (later): ASR durations finite/nonnegative; language/compute_type spellings — NOT
  this task (do not touch AsrConfig).
- pytest>=9.1.1; full paths + functional `timeout` (AGENTS.md). Hermetic: tmp_path + monkeypatched
  XDG env only; no Feedback writer, no desktop.

# Research — P1.M3.T1.S1 Friendly unknown-key/table rejection + one-line daemon config log (BUG-005)

Ground truth verified 2026-12-30 at HEAD by reading voice_typing/config.py (from_toml/_overlay +
the typed-error precedents + imports), voice_typing/daemon.py (main's config-load try/except), the
pinned tests in tests/test_config.py, README.md:638-642, and by probing tomllib/dataclasses live.

---

## 1. The defect, confirmed at the source

`config.py::from_toml._overlay` does `return section_cls(**section)` with no key check → a typo'd key
surfaces as the RAW `TypeError: OutputConfig.__init__() got an unexpected keyword argument
'graceful_stop'` — a Python traceback naming a dataclass, not the repo's friendly `[section] key …`
format (typed errors use `[asr] auto_stop_idle_seconds expects …`). Unknown top-level TABLES already
raise TypeError at the BUG-006 gate but in a non-`[section]` shape. `daemon.main()` (:6865-6869)
catches `Exception`, calls `logger.exception('failed to load config; exiting')` (full traceback) and
returns 1 → under the shipped unit's `Restart=on-failure`, a one-key typo is a boot crash-loop with
an unfriendly journal. The PRD §4.5 SAMPLE itself triggers it (`graceful_stop = false` under
`[output]`; the real key is `[asr].graceful_stop` — validation Issue 3, PRD-side, not ours to edit).

## 2. The code regions (verbatim)

`from_toml` (config.py ~:672-712): the BUG-006 table gate first (`unknown = set(data) - _KNOWN_TABLES;
if unknown: raise TypeError(f"unknown config table(s): {', '.join(f'[{t}]' for t in sorted(unknown))};
known tables: {', '.join(sorted(_KNOWN_TABLES))}")`), then the nested `_overlay(section_cls,
table_name)`: Mapping check (TypeError — a scalar where a table is expected; KEEP as TypeError),
then `return section_cls(**section)`. Docstring promises "Unknown keys raise TypeError" + "Unknown
top-level TABLES raise TypeError the same way (BUG-006)".
Imports (:38-41): `os, tomllib, math` + `from dataclasses import dataclass, field` — **`fields` is
NOT imported** (must add).

`daemon.main()` (:6865-6869):
```
    try:
        cfg = VoiceTypingConfig.load()
    except Exception:
        _setup_logging("INFO")
        logger.exception("failed to load config; exiting")
        return 1
```

## 3. The fix

### config.py
- Add `fields` to the dataclasses import.
- `_overlay`: BEFORE `section_cls(**section)`:
  ```
  known = [f.name for f in fields(section_cls)]
  unknown = set(section) - set(known)
  if unknown:
      raise ValueError(f"[{table_name}] unknown key(s) {', '.join(sorted(unknown))} (known: {', '.join(known)})")
  ```
  (ValueError: the TYPE of the container is right, the VALUE — a stray key — is not; mirrors the
  repo's asr.device/backend ValueError-for-bad-value precedent.) Known list in FIELD ORDER (matches
  config.toml's reading order — actionable from journalctl alone).
- Table gate: change `TypeError` → `ValueError`, KEEP the wording (`unknown config table(s):
[cancell]; known tables: asr, audio, …` — the pinned tests match on `cancell`, `typo`, and
`known tables.*\blog\b`, all preserved). Note the existing message already renders `[section]`.
- Mapping check stays `TypeError` (`test_from_toml_section_not_a_table_raises` :144 stays).
- Wrong-TYPE value errors (the `__post_init__` guards) are UNCHANGED — still TypeError naming the
  field (tests :160-171 pin `TypeError` + field name + value; must stay green untouched).
- Docstring: "Unknown keys raise TypeError (dataclass __init__ rejects them)" → "Unknown keys raise
  ValueError naming the section, the key(s) and the known set (BUG-005)"; same for the table sentence.

### daemon.py (:6865-6869)
```
    try:
        cfg = VoiceTypingConfig.load()
    except (TypeError, ValueError) as exc:      # a user config error — one friendly line, no traceback
        _setup_logging("INFO")
        logger.error("failed to load config: %s", exc)
        return 1
    except Exception:                            # anything else — keep the traceback
        _setup_logging("INFO")
        logger.exception("failed to load config; exiting")
        return 1
```
NOTE (intentional consequence): `tomllib.TOMLDecodeError` IS a `ValueError` subclass (verified), so
malformed TOML now also gets the one-line form (tomllib's message is already user-facing: "Expected
'=' after a key …"). Acceptable and friendlier; record it in the result.

## 4. Tests — pinned set to MOVE (TypeError → ValueError, add match=)

tests/test_config.py: :138 `test_from_toml_unknown_key_raises` (output/bakcend), :341
`test_cancel_unknown_key_raises` (on_backspce), :382 `test_unknown_top_level_table_raises` (outpt),
:388 `test_unknown_table_alongside_known_raises` (match "cancell"), :396
`test_unknown_table_empty_mapping_content_raises` (match "typo"), :402
`test_unknown_table_error_names_known_set` (match "known tables.*\blog\b"). Each: `pytest.raises(TypeError…)`
→ `pytest.raises(ValueError…)`; keep the existing `match=` strings (still present in the new message);
add a `match=` to the two key tests (e.g. `match=r"\[output\] unknown key\(s\) bakcend"`).
Also update the two STALE COMMENTS (:153 "Unknown keys already raise TypeError", :185 "unknown
[cancel] keys raise TypeError via") to say ValueError.
MUST STAY TypeError (do not touch): :144 section-not-a-table; :160-171 wrong-type tests.

ADD (tests/test_config.py):
- `test_prd_sample_output_graceful_stop_names_section_key_and_known_set`: `from_toml({"asr":
  {"language": "en"}, "output": {"graceful_stop": False}})` → ValueError matching `\[output\]`,
  `graceful_stop`, and `known: backend, append_space, streaming, stream_chunks, delivery,
  tmux_pane_seed` (the live OutputConfig field order — verified).
- `test_asr_langauge_typo_names_known_set`: `{"asr": {"langauge": "en"}}` → ValueError matching
  `\[asr\] unknown key\(s\) langauge` and `language` in the known list.
- `test_unknown_key_error_does_not_leak_value` (privacy posture — message names the KEY, prints no
  value): assert the bad VALUE string is absent from the message.
- A file-based round trip through `VoiceTypingConfig.load(tmp_path/"c.toml")` (the PRD repro form) →
  ValueError with the `[output]` message.

ADD (tests/test_daemon.py) — the one-line-log check that CAN FAIL:
- `test_main_config_error_logs_one_line_no_traceback`: monkeypatch `daemon.VoiceTypingConfig.load`
  to raise `ValueError("[output] unknown key(s) graceful_stop (known: backend, …)")`; `rc =
  daemon.main()`; assert `rc == 1`; with `caplog.at_level(logging.ERROR)`: exactly ONE record,
  `record.exc_info is None`, `record.getMessage() == "failed to load config: [output] unknown
  key(s) graceful_stop (known: …)"`. main() returns right after config load — no lifecycle fakes
  needed (unlike the :2970 pattern). Negative control: a `RuntimeError` from load still yields the
  traceback form (`exc_info` set) — pin that too so the split is enforced.

## 5. The README discrepancy (contract says "no README change" — the grep says otherwise)

README.md:640-641: "The config loader (`config.py`) rejects unknown keys — and unknown top-level
tables — with `TypeError`, so a stray key … makes the daemon fail to load". It NAMES the exception
type, which becomes false after this change. The contract's premise ("README documents keys, not
error formats") does not hold for this line. Resolution: honor the contract's scope (NO README edit
in this task — a dedicated docs sweep P1.M5.T2.S1 owns README staleness) but RECORD the exact
one-word fix (`TypeError` → `ValueError` at README:640-641) in the subtask result for P1.M5.T2.S1.
Level 4 greps it and REPORTS (never fails) so it cannot be lost.

## 6. Downstream consumer + scope

- P1.M3.T1.S2 (deprecated `[output].graceful_stop` alias) carves the alias out of THIS gate: keep
  the gate an isolated, obvious block right before `section_cls(**section)` so S2 can pop the alias
  key before the unknown-set computation. (Until S2 lands, the PRD sample config is rejected —
  with the friendly one-liner instead of a traceback. That is the intended order.)
- Parallel P1.M2.T3.S1 edits ctl.py (parse_argv usage) + tests/test_voicectl.py — disjoint.
- Files: voice_typing/config.py, voice_typing/daemon.py, tests/test_config.py, tests/test_daemon.py.
  NOT README.md, PRD.md, ctl.py, config.toml.
- Validation: `timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_daemon.py -q`
  (bash 360); then the hermetic sweep `timeout 1500 … --ignore test_feed_audio.py --ignore
  test_streaming.py` (bash 1560) → 0 failed. Full paths; mypy N/A; ruff optional.

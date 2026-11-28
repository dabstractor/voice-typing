# Research — BUG-007 bool guards for the four unchecked flags (P1.M2.T2.S1)

The PRP (../PRP.md) is the runbook. This note pins the live reproduction, the exact
edit sites, the sibling pattern, the test idiom to extend, and the scope boundary.

## 1. The defect (BUG-007, Minor) — REPRODUCED LIVE at HEAD

`[asr] graceful_stop`, `[output] append_space`, `[feedback] hypr_notify`,
`[feedback] notify_on_final` are annotated `bool` but NEVER type-checked, while their
siblings (`context_prompt`, `streaming`, `on_backspace`) raise `"[section] key expects
bool, got …"`. A quoted TOML boolean parses as **str** (tomllib conversion table:
only bare `true`/`false` → bool), so:

```
BUG  [asr] graceful_stop="false"      -> loaded, value='false' (truthy=True)
BUG  [output] append_space="false"    -> loaded, value='false' (truthy=True)
BUG  [feedback] hypr_notify="false"   -> loaded, value='false' (truthy=True)
BUG  [feedback] notify_on_final="false" -> loaded, value='false' (truthy=True)
CTRL [output] streaming="false"       -> TypeError: [output] streaming expects bool, got str: 'false'
```
Impact: `graceful_stop = "false"` silently turns the Rev 3 "Stop is IMMEDIATE" default
into the opt-in drain; `hypr_notify = "false"` still pops toasts; `append_space =
"false"` still types trailing spaces; `notify_on_final = "false"` still pops finals.
PRD §4.5 / config.py: a typo'd config must surface loudly at LOAD.

## 2. Exact edit sites (voice_typing/config.py)

| field | dataclass | line | `__post_init__` to extend |
|---|---|---|---|
| `graceful_stop: bool = False` | AsrConfig | :80 | AsrConfig.__post_init__ :85 — add right AFTER the `context_prompt` guard (:122-126), BEFORE the device VALUE validation (:127+) |
| `append_space: bool = True` | OutputConfig | :145 | OutputConfig.__post_init__ :160 — add right AFTER the `streaming` guard (:177-181) |
| `hypr_notify: bool = True` | FeedbackConfig | :296 | FeedbackConfig.__post_init__ :304 — add AFTER the `notify_ms` guard (end of method) |
| `notify_on_final: bool = True` | FeedbackConfig | :298 | same |

The SIBLING PATTERN (copy verbatim, change section/key):
```python
        if not isinstance(self.streaming, bool):
            raise TypeError(
                f"[output] streaming expects bool, got "
                f"{type(self.streaming).__name__}: {self.streaming!r}"
            )
```
`isinstance(x, bool)` is the exact right test: it accepts only `True`/`False`, rejects
int (`1`/`0` — "a typo, not a flag"), str (`"false"`/`"true"`/`"yes"`), float, None,
list. No coercion ("reject quoted strings by name and do not coerce" — core.md).

## 3. ★ Docstring that ENCODES the bug (must change) ★

`FeedbackConfig.__post_init__`'s docstring (:305-313) literally rationalizes the gap:
*"Only notify_ms is validated here — the other fields are out of scope (a wrong-typed
state_file fails at file-open with a clear error; **a wrong-typed bool is merely
truthy**)."* — update to state that `hypr_notify`/`notify_on_final` are validated as
genuine bools (BUG-007), keeping the `state_file` sentence. The AsrConfig bool-comment
("the bools REJECT int") and OutputConfig's streaming comment are fine; add a short
"graceful_stop / append_space likewise" note at each new guard.

## 4. Test idiom to extend (tests/test_config.py :181-225)

`_REV2_BOOL_FIELDS = (("asr","context_prompt"),("output","streaming"),("cancel","on_backspace"))`
drives three parametrized tests: `test_bool_fields_reject_int`, `test_bool_fields_
reject_non_bool_types`, `test_bool_fields_round_trip_through_toml` (uses
`pytest.raises(TypeError, match=key)`). **Extend the tuple with the four new
(section, key) pairs** → all three tests automatically cover them (int, "yes"/1.0/None/
[True], and a `False` round-trip). Then ADD the item-mandated specifics:
- `test_bool_fields_reject_quoted_toml_boolean` — a REAL temp TOML file
  (`from_toml_file`) with each key set to the quoted `"false"` → TypeError naming the
  key (the literal BUG-007 repro); plus quoted `"true"`.
- `test_bool_fields_bare_toml_false_true_round_trip` — a real temp TOML with bare
  `false`/`true` for all four → exact `is False`/`is True` (tomllib → bool).
- `test_bool_fields_direct_construction_rejects_non_bool` — `AsrConfig(graceful_stop="false")`,
  `OutputConfig(append_space="false")`, `FeedbackConfig(hypr_notify="false")`,
  `FeedbackConfig(notify_on_final="false")` → TypeError (direct dataclass path, no TOML).
- `test_bool_fields_defaults_unchanged` — `VoiceTypingConfig()` defaults:
  `graceful_stop is False`, `append_space is True`, `hypr_notify is True`,
  `notify_on_final is True` (the item: "keep the true/false and omitted defaults exactly").
- Other truthy types beyond the sibling list: `2`, `"False"`, `"0"`, `{}` — one loop.
Fixtures: `tmp_path` TOML files + plain dicts ONLY — never the operator's config.

## 5. config.toml (Mode A) — the "bare booleans" clarification

Header (:22-24) already says wrong-typed values raise TypeError; add one sentence:
"Booleans must be BARE (`true`/`false`): a quoted `"false"` is a string and is
REJECTED for every bool key (graceful_stop, append_space, hypr_notify,
notify_on_final, context_prompt, streaming, on_backspace) — never silently truthy."
Per-key comments (:31, :48, :69, :71) stay; optionally append "(bare true/false)" to
each of the four. Key-set/drift guards (`tests/test_config_repo_default.py`) assert
values equal defaults — comments don't affect parsing, so they stay green.

## 6. Scope boundary

- S1 (THIS): the four BOOL guards + tests + Mode A notes. S2 (next): the NUMERIC
  ranges (duck_volume_pct 0..100, post-speech durations finite ≥0, notify_ms ≥0) —
  do NOT add range checks here (S2 owns them; the item says "no settings or defaults added").
- Parallel P1.M2.T1.S3 edits `voice_typing/ctl.py` + `tests/test_voicectl_session.py` —
  disjoint from config.py / test_config.py / config.toml. P1.M3.T4.S1 owns the
  top-level README configuration guidance (don't touch README).
- No new keys, no default changes, no coercion, no range checks.

## 7. Tooling

`timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q`
(fast, pure); the wider fast sweep for safety. Full paths (zsh aliases).

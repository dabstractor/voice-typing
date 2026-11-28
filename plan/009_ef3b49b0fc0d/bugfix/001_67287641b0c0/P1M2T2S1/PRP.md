# PRP — P1.M2.T2.S1: Require actual booleans for the four unchecked flags (BUG-007)

**Plan:** `plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0` · **Parent:** P1.M2.T2 (Reject invalid dictation configuration values) · **PRD:** §4.5 (config; wrong-typed values raise at load) · **Sibling contract:** this item lands the bool guards + the field-specific typed-validation test pattern consumed by **P1.M2.T2.S2** (numeric ranges). Parallel **P1.M2.T1.S3** edits `ctl.py`/`test_voicectl_session.py` only — disjoint.

---

## Goal

**Feature Goal**: Close BUG-007's boolean half: `[asr] graceful_stop`, `[output] append_space`, `[feedback] hypr_notify` and `[feedback] notify_on_final` are annotated `bool` but never type-checked, so a quoted TOML boolean (`graceful_stop = "false"` — parsed by `tomllib` as **str**, not bool) loads silently and, being a non-empty string, is **truthy** — inverting the written intent (`"false"` enables the drain, pops toasts, types trailing spaces). Add the same `isinstance(x, bool)` guard their siblings (`context_prompt`, `streaming`, `on_backspace`) already enforce, raising a **field-qualified `TypeError`** at LOAD time (both the TOML path and direct dataclass construction), with **no coercion** and **defaults unchanged**.

**Deliverable** (3 files; TDD):
1. `voice_typing/config.py` — four guards: `AsrConfig.__post_init__` (`graceful_stop`, after the `context_prompt` guard), `OutputConfig.__post_init__` (`append_space`, after the `streaming` guard), `FeedbackConfig.__post_init__` (`hypr_notify` + `notify_on_final`, after `notify_ms`); rewrite `FeedbackConfig.__post_init__`'s docstring, which currently rationalizes the gap ("a wrong-typed bool is merely truthy").
2. `tests/test_config.py` — extend `_REV2_BOOL_FIELDS` with the four pairs (three existing parametrized tests then cover them) + five new tests: quoted-TOML-`"false"`/`"true"` via a real temp file (the literal repro), bare `false`/`true` round-trip, direct dataclass construction, extra truthy types, defaults unchanged.
3. `config.toml` — [Mode A] one header sentence: booleans must be BARE `true`/`false`; a quoted `"false"` is a string and is REJECTED for every bool key.

**Success Definition**:
- (a) `VoiceTypingConfig.from_toml_file(tmp/"c.toml")` with any of the four keys set to quoted `"false"` (or `"true"`) → `TypeError` whose message names the key (`"[asr] graceful_stop expects bool, got str: 'false'"` shape — identical to the sibling guards).
- (b) Bare `false` / `true` round-trip exactly (`is False` / `is True`); omitted keys keep the defaults exactly: `graceful_stop=False`, `append_space=True`, `hypr_notify=True`, `notify_on_final=True`.
- (c) Direct construction `AsrConfig(graceful_stop="false")` / `OutputConfig(append_space="false")` / `FeedbackConfig(hypr_notify="false")` / `FeedbackConfig(notify_on_final="false")` → `TypeError`; ints (`1`/`0`), floats, `None`, lists, and other truthy strings (`"yes"`, `"False"`, `"0"`) are rejected too.
- (d) `timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q` → 0 failed (the repo-default lockstep/drift tests stay green — only comments change in config.toml); the fast sweep shows no new failures.
- (e) No settings or defaults added; no range checks (S2's); no README edits (P1.M3.T4.S1's); `git status --short` == the 3 files.

**Confidence Score**: 10/10 — the bug is reproduced live for all four keys, the sibling control raises the exact expected error, every edit site has exact line anchors, the test idiom to extend is identified, and the fix is a verbatim copy of an in-file pattern.

---

## User Persona

**Target User**: the operator editing `~/.config/voice-typing/config.toml` who quotes a boolean (a natural TOML mistake).

**Use Case**: The operator writes `hypr_notify = "false"`. Today it loads silently and still pops toasts; after this fix the daemon refuses to load with `TypeError: [feedback] hypr_notify expects bool, got str: 'false'` — discoverable via `journalctl` under `Restart=on-failure`, exactly like every other typo'd key.

**Pain Points Addressed**: the four silent-inversion foot-guns (`graceful_stop = "false"` → drain instead of immediate stop; `append_space`/`hypr_notify`/`notify_on_final` likewise) and the inconsistency with the three already-guarded siblings.

## Why

- **PRD §4.5 / config.py's own contract**: "a typo'd config must surface loudly" at LOAD. Four bool keys violate it; the three siblings already honor it — this is consistency, not new policy.
- **The failure is inverted semantics, not a crash** — the worst kind: `graceful_stop = "false"` *enables* the behavior the user explicitly disabled. Under systemd nothing surfaces it.
- **The fix is tiny and proven**: the sibling guard is three lines, in-file, already test-covered by a parametrized idiom; extending that idiom gives int/str/float/None/list coverage for free.
- **Mode A doc correction**: `FeedbackConfig.__post_init__`'s docstring documents the bug as intended ("a wrong-typed bool is merely truthy") — it must change so a future reader doesn't "restore" the gap.

## What

Four `isinstance(..., bool)` guards mirroring `streaming`'s, placed in the three existing `__post_init__` methods; the rationalizing docstring rewritten; the parametrized bool test tuple extended; five targeted tests (quoted TOML via a real temp file, bare round-trip, direct construction, extra truthy types, defaults); one config.toml header sentence.

### Success Criteria

- [ ] All four keys reject non-bool with a `TypeError` naming the key, on BOTH the TOML and the direct-construction paths.
- [ ] Bare `false`/`true` and omitted defaults behave exactly as before (defaults unchanged).
- [ ] The three existing parametrized bool tests (`reject_int`, `reject_non_bool_types`, `round_trip_through_toml`) now also cover the four keys via the extended tuple.
- [ ] `FeedbackConfig.__post_init__` docstring no longer claims "a wrong-typed bool is merely truthy".
- [ ] config.toml header states the bare-boolean rule; repo-default lockstep tests green.
- [ ] `tests/test_config.py` + `tests/test_config_repo_default.py` → 0 failed.

## All Needed Context

### Context Completeness Check

_Pass._ The bug is reproduced live for all four keys with the sibling control raising the expected error (research §1); every edit site is pinned by dataclass/line/insertion-point with the verbatim sibling pattern to copy (research §2); the docstring that encodes the bug is quoted (research §3); the exact parametrized test idiom to extend is quoted with its three tests (research §4); the config.toml edit is one sentence (research §5); the scope boundary vs S2/parallel/README is drawn (research §6). No prior knowledge of the repo is needed.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M2T2S1/research/bug007_bool_guards.md
  why: "§1 the live repro (4 BUG lines + the CTRL TypeError). §2 the edit-site table (dataclass, field line,
        __post_init__ line, exact insertion point) + the verbatim sibling pattern. §3 the docstring that
        rationalizes the bug (must be rewritten). §4 the test idiom (_REV2_BOOL_FIELDS + 3 parametrized tests)
        to extend + the 5 new tests with exact shapes. §5 the config.toml sentence. §6 scope. §7 commands."
  section: "ALL load-bearing. §2 (edit sites), §3 (docstring), §4 (tests) are the core."
- file: voice_typing/config.py
  why: "The file being edited. Fields: graceful_stop :80 (AsrConfig), append_space :145 (OutputConfig),
        hypr_notify :296 + notify_on_final :298 (FeedbackConfig). __post_init__ bodies: AsrConfig :85-127
        (context_prompt guard :122-126 → insert graceful_stop AFTER it, BEFORE device VALUE validation :127+);
        OutputConfig :160-185 (streaming guard :177-181 → insert append_space AFTER it); FeedbackConfig :304-318
        (notify_ms guard → insert both AFTER it; rewrite the docstring :305-313)."
  critical: "isinstance(x, bool) is the exact test — it rejects int (1/0), str, float, None, list. Do NOT
             coerce ('false'→False); do NOT touch defaults; do NOT add range checks (S2)."
- file: tests/test_config.py
  why: "The idiom: _REV2_BOOL_FIELDS (:188-192) drives test_bool_fields_reject_int (:195),
        test_bool_fields_reject_non_bool_types (:204), test_bool_fields_round_trip_through_toml (:212) via
        pytest.raises(TypeError, match=key). Extend the tuple with the 4 pairs; add the 5 targeted tests
        next to them (real tmp_path TOML files + plain dicts only — never the operator's config)."
  critical: "pytest.raises(..., match=key) matches the key NAME in the message — keep the sibling message shape
             '[section] key expects bool, got …' so the match keeps working."
- file: config.toml
  why: "Header :22-24 already states wrong-typed values raise TypeError; add the bare-boolean sentence there.
        The four keys' lines: graceful_stop :31, append_space :48, hypr_notify :69, notify_on_final :71 (comments
        may gain '(bare true/false)'; values stay — tests/test_config_repo_default.py asserts equality with defaults)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/core.md
  why: "§BUG-007: 'Mirror boolean checks for asr.graceful_stop, output.append_space, feedback.hypr_notify,
        feedback.notify_on_final; reject quoted strings by name and do not coerce.' Also names S2's scope (ranges)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/external.md
  why: "tomllib conversion table: only bare true/false → bool; a quoted \"false\" is a str. Policy belongs in
        dataclass validation, not the parser (why the guard lives in __post_init__)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M2T1S3/PRP.md
  why: "The parallel item: edits voice_typing/ctl.py + tests/test_voicectl_session.py (+ a README line). It does
        NOT touch config.py / test_config.py / config.toml. Disjoint — no merge conflict."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/config.py        # EDIT: 4 bool guards + FeedbackConfig.__post_init__ docstring.
tests/test_config.py          # EDIT: extend _REV2_BOOL_FIELDS + 5 targeted tests.
config.toml                   # EDIT: header sentence (Mode A); optional per-key "(bare true/false)".
# README.md — P1.M3.T4.S1's. voice_typing/ctl.py — parallel P1.M2.T1.S3's. Untouched here.
```

### Known Gotchas

```python
# CRITICAL #1 — isinstance(x, bool), NOT bool(x) and NOT `type(x) is bool` + coercion. The sibling guard is
#   exactly `if not isinstance(self.streaming, bool): raise TypeError(f"[output] streaming expects bool, got
#   {type(...).__name__}: {...!r}")`. Copy it; change section/key. bool is an int subclass — isinstance(x, bool)
#   is True ONLY for True/False (1/0 are rejected) — that asymmetry is deliberate and already documented.
# CRITICAL #2 — MESSAGE SHAPE IS PART OF THE CONTRACT: "[section] key expects bool, got <type>: <repr>". The
#   parametrized tests match on the KEY NAME; the daemon's journal shows this line verbatim. Keep the shape.
# CRITICAL #3 — THE FEEDBACKCONFIG DOCSTRING ENCODES THE BUG ("a wrong-typed bool is merely truthy"). Rewrite it
#   (state_file sentence stays; the bool sentence becomes "hypr_notify/notify_on_final are validated as genuine
#   bools (BUG-007)") so nobody re-opens the gap by "restoring" documented behavior.
# CRITICAL #4 — BOTH PATHS MUST BE TESTED: from_toml_file on a REAL tmp_path TOML (the literal repro — quoted
#   "false" parses to str) AND direct dataclass construction (AsrConfig(graceful_stop="false")). __post_init__
#   fires for both, but the item names both explicitly; test both.
# CRITICAL #5 — DEFAULTS AND BARE VALUES ARE FROZEN: graceful_stop=False, append_space=True, hypr_notify=True,
#   notify_on_final=True; bare false/true round-trip is identity. Pin both in a test (regression guard against
#   an accidental default flip while editing the dataclass neighborhood).
# CRITICAL #6 — SCOPE: NO range checks (duck_volume_pct 0..100 / durations / notify_ms — S2's), NO new keys, NO
#   README edits (P1.M3.T4.S1), NO ctl.py (parallel). config.toml gets COMMENTS only (values untouched — the
#   repo-default lockstep tests assert parsed values == dataclass defaults).
# CRITICAL #7 — AGENTS.md: `timeout 300 .venv/bin/python -m pytest …` + bash-tool timeout. Never read or write
#   the operator's ~/.config/voice-typing/config.toml in tests — tmp_path only.
```

## Implementation Blueprint

### Data models and structure

No schema change. Four existing `bool` fields gain runtime validation in their sections' `__post_init__`; defaults untouched.

### Implementation Tasks (ordered; TDD — tests RED first)

```yaml
Task 1: EDIT tests/test_config.py — extend the parametrized tuple (RED)
  - _REV2_BOOL_FIELDS += ("asr","graceful_stop"), ("output","append_space"), ("feedback","hypr_notify"),
    ("feedback","notify_on_final")  → the 3 existing tests now cover them (they FAIL until Task 2).

Task 2: EDIT tests/test_config.py — add the 5 targeted tests (verbatim shapes in §Patterns below)
  - test_bool_fields_reject_quoted_toml_boolean (real tmp_path TOML, quoted "false" + "true", match=key)
  - test_bool_fields_bare_toml_false_true_round_trip (real tmp_path TOML, bare false/true → is False/is True)
  - test_bool_fields_direct_construction_rejects_non_bool (dataclass ctor path)
  - test_bool_fields_reject_other_truthy_types (2, "False", "0", {}, [])
  - test_bool_fields_defaults_unchanged (VoiceTypingConfig() → the four defaults)

Task 3: EDIT voice_typing/config.py — the four guards (GREEN)
  - AsrConfig.__post_init__: after the context_prompt guard → graceful_stop guard.
  - OutputConfig.__post_init__: after the streaming guard → append_space guard.
  - FeedbackConfig.__post_init__: after the notify_ms guard → hypr_notify + notify_on_final guards;
    REWRITE the docstring (drop "a wrong-typed bool is merely truthy").

Task 4: EDIT config.toml — header sentence (Mode A) + optional "(bare true/false)" on the 4 key comments.
  - Values untouched. Run tests/test_config_repo_default.py (lockstep) to confirm.

Task 5: VALIDATE — the two suites green; fast sweep no new failures; git status == 3 files.
```

### Implementation Patterns & Key Details

```python
# (1) The guard — copied from the streaming sibling, ×4 (config.py):
        if not isinstance(self.graceful_stop, bool):
            raise TypeError(
                f"[asr] graceful_stop expects bool, got "
                f"{type(self.graceful_stop).__name__}: {self.graceful_stop!r}"
            )
        # OutputConfig: f"[output] append_space expects bool, got …"  (after the streaming guard)
        # FeedbackConfig: f"[feedback] hypr_notify expects bool, got …" + f"[feedback] notify_on_final expects bool, got …"

# (2) The literal repro as a test (real TOML — quoted "false" is a str to tomllib):
def test_bool_fields_reject_quoted_toml_boolean(tmp_path):
    for section, key, quoted in [("asr","graceful_stop","false"), ("output","append_space","false"),
                                 ("feedback","hypr_notify","false"), ("feedback","notify_on_final","false"),
                                 ("asr","graceful_stop","true"), ("feedback","notify_on_final","true")]:
        f = tmp_path / "c.toml"
        f.write_text(f'[{section}]\n{key} = "{quoted}"\n', encoding="utf-8")
        with pytest.raises(TypeError, match=key):
            VoiceTypingConfig.from_toml_file(f)

# (3) Defaults + bare round-trip pins:
def test_bool_fields_defaults_unchanged():
    cfg = VoiceTypingConfig()
    assert cfg.asr.graceful_stop is False and cfg.output.append_space is True
    assert cfg.feedback.hypr_notify is True and cfg.feedback.notify_on_final is True

# (4) Rewritten FeedbackConfig docstring tail (Critical #3):
        """…
        (notify_ms guard as today). hypr_notify / notify_on_final are validated as GENUINE bools
        (BUG-007): a quoted TOML "false" parses as str and is truthy — it would silently INVERT the
        written intent (toasts still pop), so it is rejected at load like every sibling bool key.
        state_file is still validated only at file-open (a wrong type fails there with a clear error).
        """
```

### Integration Points

```yaml
CONFIG (no new keys):
  - validated: "asr.graceful_stop, output.append_space, feedback.hypr_notify, feedback.notify_on_final → TypeError
                unless isinstance(x, bool), on the TOML and direct-construction paths"
  - unchanged: "defaults (False/True/True/True); bare true/false; every other key; S2's numeric ranges"
DOCS (Mode A):
  - config.toml: "header: 'Booleans must be BARE true/false — a quoted \"false\" is a string and is REJECTED for
                  every bool key (…list…) — never silently truthy.'"
CONSUMED-BY:
  - P1.M2.T2.S2: "the field-specific typed-validation test pattern (parametrized tuple + tmp_path TOML + direct ctor)"
```

## Validation Loop

### Level 1–2 (the gate)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -v -k "bool or defaults"
timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q     # 0 failed
timeout 600 .venv/bin/python -m pytest tests/ --ignore=tests/test_feed_audio.py -q                    # no new failures
# Optional: /home/dustin/.local/bin/ruff check voice_typing/config.py tests/test_config.py
```

### Level 3 (the live repro, now fixed)

```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python - <<'PY'
from voice_typing.config import VoiceTypingConfig, AsrConfig, OutputConfig, FeedbackConfig
for sec, key in [("asr","graceful_stop"), ("output","append_space"), ("feedback","hypr_notify"), ("feedback","notify_on_final")]:
    try:
        VoiceTypingConfig.from_toml({sec: {key: "false"}}); raise SystemExit(f"STILL BUGGY: {sec}.{key}")
    except TypeError as e:
        assert key in str(e), e
for ctor, kw in [(AsrConfig, {"graceful_stop": "false"}), (OutputConfig, {"append_space": "false"}),
                 (FeedbackConfig, {"hypr_notify": "false"}), (FeedbackConfig, {"notify_on_final": "false"})]:
    try:
        ctor(**kw); raise SystemExit(f"STILL BUGGY (direct): {kw}")
    except TypeError: pass
cfg = VoiceTypingConfig()
assert cfg.asr.graceful_stop is False and cfg.output.append_space is True
assert cfg.feedback.hypr_notify is True and cfg.feedback.notify_on_final is True
print("OK: all four reject quoted booleans by name on both paths; defaults unchanged")
PY
```

### Level 4 (scope guard)

```bash
git status --short   # == voice_typing/config.py, tests/test_config.py, config.toml — nothing else
git diff config.toml | grep '^[-+][^-+]' | grep -v '^[-+]\s*#'   # expect ONLY comment lines (no value changes)
```

## Final Validation Checklist

### Technical Validation
- [ ] Both suites green under `timeout`; fast sweep no new failures.
- [ ] Level-3 repro prints OK (four keys reject on both paths; defaults intact).
- [ ] `git diff config.toml` shows comment-only changes.

### Feature Validation
- [ ] Quoted `"false"`/`"true"` → `TypeError` naming the key (real TOML file path).
- [ ] Bare `false`/`true` and omitted defaults unchanged (pinned by test).
- [ ] Int/float/None/list/"yes"/"False"/"0"/`{}` rejected; direct construction rejected.
- [ ] The 3 existing parametrized bool tests cover the four keys via the extended tuple.

### Code Quality Validation
- [ ] Guards are verbatim copies of the sibling pattern (message shape identical).
- [ ] `FeedbackConfig.__post_init__` docstring rewritten (no "merely truthy").
- [ ] Only the 3 files changed; no range checks / new keys / README / ctl.py.

### Documentation & Deployment
- [ ] config.toml header states the bare-boolean rule (Mode A); per-key comments optionally note "(bare true/false)".
- [ ] S2 consumes the field-specific test pattern; top-level README guidance left to P1.M3.T4.S1.

---

## Anti-Patterns to Avoid

- ❌ Don't coerce (`"false"` → `False`) or use `bool(x)` / `type(x) is bool` tricks — `isinstance(x, bool)` exactly, like the siblings (Critical #1).
- ❌ Don't change the message shape — `"[section] key expects bool, got <type>: <repr>"` (tests match the key; journals show it) (Critical #2).
- ❌ Don't leave the "a wrong-typed bool is merely truthy" docstring in place (Critical #3).
- ❌ Don't test only the TOML path — direct dataclass construction must raise too (Critical #4).
- ❌ Don't flip a default or reject bare `false` (Critical #5).
- ❌ Don't add range checks (S2), new keys, README/ctl.py edits, or value changes in config.toml (Critical #6).
- ❌ Don't touch the operator's `~/.config` in tests; don't run un-timed commands (Critical #7).

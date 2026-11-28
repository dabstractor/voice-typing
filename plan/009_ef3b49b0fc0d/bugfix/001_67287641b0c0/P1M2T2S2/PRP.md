# PRP — P1.M2.T2.S2: Validate the reported percent and duration ranges (BUG-007)

**Plan:** `plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0` · **Parent:** P1.M2.T2 (Reject invalid dictation configuration values) · **PRD:** §4.5 (config; a typo'd config surfaces loudly) · **Sibling contract:** S1 (parallel) lands the four bool guards; this item lands the numeric RANGE half on the same `__post_init__` surface — disjoint anchors (see Critical #1).

---

## Goal

**Feature Goal**: Close BUG-007's numeric half: four config fields accept correctly-typed but **invalid values** silently — `audio.duck_volume_pct = 500` / `-5`, `asr.post_speech_silence_duration = -0.5` / `inf` / `nan`, `asr.lite_post_speech_silence_duration = -1`, `feedback.notify_ms = -1` all LOAD today (reproduced live) and flow into wpctl / the recorder's endpointer / `hyprctl notify`. After the existing **type** checks, add **range** checks that raise a **field-qualified `ValueError`** at LOAD (TOML path AND direct dataclass construction): `duck_volume_pct` integer **0..100**; both ASR durations **finite, nonnegative seconds** (no upper bound); `notify_ms` **nonnegative integer milliseconds**. Preserve zero, the accepted int/float conventions, every default, and the existing `TypeError` for wrong types. **No clamping, no coercion, no change to the live ducker's restore logic.**

**Deliverable** (3 files; TDD):
1. `voice_typing/config.py` — `import math`; three range checks placed **immediately after their matching type guard**: `AsrConfig.__post_init__` (both durations, after the numeric loop :98-110), `AudioConfig.__post_init__` (`duck_volume_pct`, after the guard :284-288), `FeedbackConfig.__post_init__` (`notify_ms`, after the guard :314-318 — the guard S1 keeps, NOT the docstring S1 rewrites).
2. `tests/test_config.py` — ~12 tests covering boundaries, negatives, ASR `inf`/`-inf`/`nan`, shipped defaults, type-before-value ordering, and the untouched unrelated sentinels.
3. `config.toml` — [Mode A] a `Range:` note appended to the comment of each of the four fields (:37, :38, :63, :70).

**Success Definition**:
- (a) Each out-of-range value raises `ValueError` whose message names the section + key and the accepted range (e.g. `"[audio] duck_volume_pct must be an integer percentage 0..100, got 500"`), for BOTH `VoiceTypingConfig.from_toml_file(...)` and direct construction.
- (b) Boundaries load and are preserved exactly: `duck_volume_pct` 0 and 100; durations `0`, `0.5`, `1` (int stays int), `2.5`; `notify_ms = 0`.
- (c) Wrong types still raise the pre-existing `TypeError` and NEVER reach the range check (a str/None/bool cannot produce a confusing comparison error).
- (d) Defaults unchanged (15 / 0.6 / 0.8 / 2500); the repo `config.toml` still loads; `tests/test_config_repo_default.py` lockstep stays green (only comments changed in config.toml).
- (e) Unrelated sentinels untouched: `auto_stop_idle_seconds=0` / `auto_unload_idle_seconds=0` ("disabled") still load — and a negative auto-stop value is NOT newly rejected (out of scope; a test documents the boundary).
- (f) `timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q` → 0 failed; the fast sweep shows no new failures; `git status --short` == the 3 files. No ducker (`audio_ducking.py`) edit; no README edit (P1.M3.T4.S1); no `output.stream_chunks` change.

## User Persona

**Target User**: the operator editing `config.toml` (or constructing `VoiceTypingConfig` programmatically) — and the downstream consumers: the wpctl volume tier (a 500% target is nonsense), the recorder endpointer (a negative/NaN silence gate poisons the VAD), `hyprctl notify` (a negative duration), and P1.M3.T4.S1 (documents the checked snapshot).

**Use Case**: A typo (`duck_volume_pct = 500`, a stray `-`, an `inf` from a computed value) is caught at daemon load with a line-precise error instead of surfacing as a broken duck/endpointer minutes later.

**Pain Points Addressed**: silent misconfiguration flowing into runtime; the PRD's own "a typo'd config must surface loudly" being unmet for numeric ranges.

## Why

- **BUG-007 names the gap explicitly**: "Numeric ranges are likewise unchecked (`audio.duck_volume_pct = 500` or `-5`, `asr.post_speech_silence_duration = -0.5`, `feedback.notify_ms = -1` all load)". The recommendation: "range-check the numeric keys."
- **The scoped policy is already decided** (architecture/core.md:23): 0..100 for the *configured* duck target (never clamp the live sink restore), finite nonnegative seconds for both durations, nonnegative int ms for `notify_ms`, no invented upper bounds, no unrelated-knob changes. This task implements that policy verbatim — no design questions remain.
- **Same file, same idiom**: the file already has the exact precedent — `device` raises `ValueError` for a correctly-typed invalid value (config.py:127-137), and the tests already use `pytest.raises(ValueError, match=...)` through `from_toml` (test_config.py:362-373). The fix is an in-file pattern copy.
- **Parallel-safe with S1**: S1 adds bool guards and rewrites the `FeedbackConfig.__post_init__` docstring; S2 anchors every edit on existing type-guard lines S1 leaves intact, so both land cleanly.

## What

Three small range checks (after their type guards) + `import math`, a ~12-test matrix, and four `Range:` comment notes. Nothing else: no coercion, no clamping, no defaults moved, no ducker change, no README change.

### Success Criteria

- [ ] `AudioConfig(duck_volume_pct=500 | -5 | 101 | -1)` → `ValueError` naming `duck_volume_pct`; 0 / 100 load.
- [ ] `AsrConfig(post_speech_silence_duration=-0.5 | inf | -inf | nan)` and the same for `lite_post_speech_silence_duration` → `ValueError` naming the key; 0 / 0.5 / 1 / 2.5 load (types preserved).
- [ ] `FeedbackConfig(notify_ms=-1 | -2500)` → `ValueError` naming `notify_ms`; 0 loads.
- [ ] Wrong types still raise `TypeError` first (str/None/bool/float-for-int never reach the range check).
- [ ] Defaults + repo config.toml unchanged; lockstep test green.
- [ ] Sentinels `auto_stop_idle_seconds=0` / `auto_unload_idle_seconds=0` still load; no new check on them.
- [ ] config.toml carries a `Range:` note on each of the four fields; config.py carries a one-line note per check.

## All Needed Context

### Context Completeness Check

_Pass._ A developer new to this repo gets: the live-reproduced defect table (research §1), the verbatim scoped policy (§2), the exact anchors with the S1-collision avoidance rule (§3), the message shapes (§4), the one-call finiteness idiom (§5), the enumerated 12-test matrix with the two file idioms to mirror (§6), the doc lines (§7), and the gotchas (§8). The `config.py` regions (:98-110, :284-288, :314-318) were read this session and are quoted below.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M2T2S2/research/numeric_range_validation.md
  why: "§1 the live-reproduced defect table. §2 the scoped policy (0..100 configured-only / finite
        nonneg seconds / nonneg int ms / no upper bounds / sentinels untouched). §3 the EXACT edit
        anchors incl. the S1-collision rule (anchor on the notify_ms TypeError guard, never the
        docstring). §4 message shapes. §5 math.isfinite covers inf/-inf/nan. §6 the 12-test matrix
        (VT-005 device idiom + the tmp_path TOML idiom). §7 the four config.toml lines + config.py
        notes. §8 gotchas."
  critical: "§3 anchors + §8 no-clamp/no-coercion are load-bearing."

- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/core.md   # :23
  why: "The contract's research note: 'constrain audio.duck_volume_pct to integer 0..100 (configured
        target only, do not clamp real sink snapshots/restore), both ASR post-speech durations to
        finite nonnegative seconds, and feedback.notify_ms to nonnegative integer milliseconds;
        retain zero, accepted int/float conventions and defaults. Don't impose invented upper
        bounds on durations or change unrelated sentinel knobs.'"
  critical: "The lite duration is the ACTIVE endpointer; the legacy post_speech_silence_duration
             remains loadable and validated too (both, not one)."

- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M2T2S1/PRP.md
  why: "The parallel sibling: S1 adds the four bool guards (graceful_stop/append_space/hypr_notify/
        notify_on_final) and REWRITES FeedbackConfig.__post_init__'s docstring + appends bool checks
        after the notify_ms guard. S2's edit region is the SAME method — anchor only on the notify_ms
        TypeError guard's code (which S1 keeps)."
  critical: "Do not touch the four bool fields; do not rewrite the docstring; do not add bool guards."

- file: voice_typing/config.py
  why: "The three edit sites: AsrConfig.__post_init__ numeric loop :98-110 (keep; add the duration
        range check AFTER it, before the '# String fields' loop :111); AudioConfig.__post_init__
        duck_volume_pct TypeError guard :284-288 (add the 0..100 check after); FeedbackConfig.
        __post_init__ notify_ms TypeError guard :314-318 (add the >=0 check after). The device
        VALUE precedent :127-137 (ValueError for a correct type, wrong value). Imports :36-42
        (no math yet → add 'import math' after 'import tomllib')."
  critical: "Type check FIRST, range check SECOND — every range check sits immediately after its
             type guard so str/None/bool never reach '< 0' / isfinite."

- file: tests/test_config.py
  why: "The idioms to mirror: the VT-005 device ValueError tests :362-373 (pytest.raises(ValueError,
        match=...) via VoiceTypingConfig.from_toml); the temp TOML idiom :612-613 (tmp_path /
        'c.toml' + write_text); the numeric/bool type tests :160-200. Append the new section at EOF
        (after test_log_config_default_and_override)."
  critical: "Use pytest.raises(ValueError, match='<key>') so the field-qualification is asserted."

- file: config.toml
  why: "The four fields to annotate (Mode A): :37 post_speech_silence_duration, :38
        lite_post_speech_silence_duration, :63 duck_volume_pct, :70 notify_ms — append a 'Range:'
        clause to each existing comment; change NOTHING else (lockstep test)."
  critical: "Comments only. Never a value change."

- file: voice_typing/audio_ducking.py
  why: "READ-ONLY confirmation: the volume tier's compare-before-restore (:149-170) is intentional;
        core.md forbids clamping it. S2 changes nothing here."
  critical: "Do NOT edit; do NOT clamp the live snapshot/restore."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/config.py        # EDIT: import math; 3 range checks (Asr/Audio/Feedback __post_init__).
tests/test_config.py          # EDIT: append ~12 range tests at EOF.
config.toml                   # EDIT: 4 'Range:' comment clauses (Mode A).
# audio_ducking.py (restore untouched), README.md (P1.M3.T4.S1), output.stream_chunks — UNCHANGED.
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — S1 COLLISION. S1 (parallel) also edits FeedbackConfig.__post_init__ (docstring
#   rewrite + 4 bool guards appended after the notify_ms guard). Anchor S2's notify_ms range check
#   ONLY on the existing TypeError guard's closing lines (config.py:314-318), never on the
#   docstring or on S1's new lines. Apply as one small edit; both tasks then merge cleanly.
# CRITICAL #2 — TYPE BEFORE VALUE. Every range check sits AFTER its type guard. A str/None/bool
#   must raise the EXISTING TypeError; if it reached `< 0` Python would raise a different
#   TypeError from the comparison ('<' not supported) with a confusing message. Test pins this.
# CRITICAL #3 — NO CLAMPING / COERCION. Reject with ValueError; never max(0,x), never float(x),
#   never int(x). An int duration (1) stays int; 0.5 stays float; duck_volume_pct stays int-only
#   (the existing guard rejects 15.0 — do not widen the TYPE here, only add the RANGE).
# CRITICAL #4 — FINITENESS: `not math.isfinite(v)` is False for inf, -inf AND nan (one call). Add
#   `import math` (config.py has none; stdlib; place after `import tomllib`).
# CRITICAL #5 — NO UPPER BOUND ON DURATIONS (core.md: "don't impose invented upper bounds"). Only
#   duck_volume_pct has an upper bound (100). Do not add one to the ASR durations or notify_ms.
# CRITICAL #6 — ZERO IS VALID everywhere: duck 0%, durations 0.0, notify_ms 0. Use `< 0`, never
#   `<= 0`. The unrelated "disabled" sentinels (auto_stop_idle_seconds=0, auto_unload_idle_seconds=0)
#   are OUT OF SCOPE — leave them; a test documents that a negative auto-stop is NOT newly rejected.
# CRITICAL #7 — DO NOT TOUCH THE DUCKER. audio_ducking.py's compare-before-restore is the product
#   rule; core.md: "do not clamp real sink snapshots/restore". Validation is config-load-time only.
# CRITICAL #8 — LOCKSTEP TEST: tests/test_config_repo_default.py pins config.py ↔ config.toml
#   key sets (28 keys) and tolerates comment changes — config.toml edits are comments ONLY.
# CRITICAL #9 — AGENTS.md: every pytest under `timeout N` (inner) + the outer bash-tool timeout;
#   full paths (.venv/bin/python -m pytest). No real audio/PipeWire/notification access (contract
#   MOCKING: temporary TOML/dict inputs only).
```

## Implementation Blueprint

### Data models and structure

No new fields/types. Three checks on existing dataclass fields; one new stdlib import.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: EDIT voice_typing/config.py — import math
  - ADD `import math` after `import tomllib` (:39). Nothing else in the import block.

Task 2: EDIT voice_typing/config.py — AsrConfig durations range check (after the numeric loop :98-110)
  - ADD (verbatim below): for BOTH post_speech_silence_duration and lite_post_speech_silence_duration,
    `if not math.isfinite(_v) or _v < 0: raise ValueError(f"[asr] {_name} must be a finite nonnegative
    number of seconds, got {_v!r}")`. Same loop shape as the existing numeric loop (one message template).
  - PRESERVE: the numeric TYPE loop, the string loop, the bool/device checks, S1's graceful_stop guard.

Task 3: EDIT voice_typing/config.py — AudioConfig duck_volume_pct range (after :284-288)
  - ADD: `if not 0 <= self.duck_volume_pct <= 100: raise ValueError(f"[audio] duck_volume_pct must be an
    integer percentage 0..100, got {self.duck_volume_pct}")`.

Task 4: EDIT voice_typing/config.py — FeedbackConfig notify_ms range (after :314-318 — Critical #1)
  - ADD: `if _v < 0: raise ValueError(f"[feedback] notify_ms must be a nonnegative integer number of
    milliseconds, got {_v}")` — reusing the guard's `_v` local; anchor on the guard's closing lines.

Task 5: EDIT tests/test_config.py — append the ~12-test section at EOF (research §6; TDD: write first)
Task 6: EDIT config.toml — four `Range:` clauses (Mode A; comments only)
```

### Edits — verbatim

#### Edit A — `voice_typing/config.py` import (after line 39)

`oldText`: `import tomllib\nfrom dataclasses import dataclass, field`
`newText`: `import tomllib\nimport math\nfrom dataclasses import dataclass, field`

#### Edit B — `voice_typing/config.py` `AsrConfig.__post_init__` (after the numeric loop)

`oldText` (the loop's close + the next comment; unique):
```
                    f"[asr] {_name} expects a number (int or float), "
                    f"got {type(_v).__name__}: {_v!r}"
                )
        # String fields: must be str.
```
`newText`:
```
                    f"[asr] {_name} expects a number (int or float), "
                    f"got {type(_v).__name__}: {_v!r}"
                )
        # Duration RANGE validation (bugfix Issue 2 / BUG-007, P1.M2.T2.S2): the two post-speech
        # silence durations are SECONDS fed to the recorder's endpointer. A correct TYPE with an
        # invalid VALUE (negative, or inf/nan from a computed config) would poison the VAD far
        # from the config mistake. ValueError (TYPE is correct, VALUE is not — the asr.device
        # precedent). NO upper bound (an intentionally long gate is legitimate); zero is valid.
        # The lite duration is the active endpointer; the legacy value stays loadable + validated.
        for _name in ("post_speech_silence_duration", "lite_post_speech_silence_duration"):
            _v = getattr(self, _name)
            if not math.isfinite(_v) or _v < 0:
                raise ValueError(
                    f"[asr] {_name} must be a finite nonnegative number of seconds, got {_v!r}"
                )
        # String fields: must be str.
```

#### Edit C — `voice_typing/config.py` `AudioConfig.__post_init__` (after the type guard)

`oldText`:
```
        if isinstance(self.duck_volume_pct, bool) or not isinstance(self.duck_volume_pct, int):
            raise TypeError(
                f"[audio] duck_volume_pct expects int, got "
                f"{type(self.duck_volume_pct).__name__}: {self.duck_volume_pct!r}"
            )
```
`newText`:
```
        if isinstance(self.duck_volume_pct, bool) or not isinstance(self.duck_volume_pct, int):
            raise TypeError(
                f"[audio] duck_volume_pct expects int, got "
                f"{type(self.duck_volume_pct).__name__}: {self.duck_volume_pct!r}"
            )
        # RANGE validation (BUG-007 / P1.M2.T2.S2): the CONFIGURED duck target is a percentage
        # 0..100. ValueError for a correct TYPE with an invalid VALUE (the asr.device precedent).
        # This validates the config value ONLY — the ducker's live sink snapshot/restore is
        # compare-before-restore by design and is NEVER clamped (architecture/core.md).
        if not 0 <= self.duck_volume_pct <= 100:
            raise ValueError(
                f"[audio] duck_volume_pct must be an integer percentage 0..100, "
                f"got {self.duck_volume_pct}"
            )
```

#### Edit D — `voice_typing/config.py` `FeedbackConfig.__post_init__` (after the type guard — Critical #1)

`oldText` (the notify_ms guard's code — S1 keeps this; NOT the docstring):
```
        _v = self.notify_ms
        if isinstance(_v, bool) or not isinstance(_v, int):
            raise TypeError(
                f"[feedback] notify_ms expects int, got {type(_v).__name__}: {_v!r}"
            )
```
`newText`:
```
        _v = self.notify_ms
        if isinstance(_v, bool) or not isinstance(_v, int):
            raise TypeError(
                f"[feedback] notify_ms expects int, got {type(_v).__name__}: {_v!r}"
            )
        # RANGE validation (BUG-007 / P1.M2.T2.S2): milliseconds passed to `hyprctl notify`.
        # Nonnegative; zero is a valid "no duration". ValueError for a correct TYPE with an
        # invalid VALUE (the asr.device precedent). Sits AFTER the type guard so a wrong type
        # still raises the TypeError above.
        if _v < 0:
            raise ValueError(
                f"[feedback] notify_ms must be a nonnegative integer number of milliseconds, got {_v}"
            )
```

### Implementation Patterns & Key Details

```python
# (1) The three checks share ONE shape — type guard (existing) THEN range (new):
#     isinstance/== type check  ->  TypeError   (S0/S1, unchanged)
#     isfinite / < 0 / 0..100   ->  ValueError  (S2, field-qualified message)
# (2) Finiteness in one call (covers inf, -inf, nan):
if not math.isfinite(_v) or _v < 0:          # durations
# (3) Test idiom (mirror test_config.py:362-373):
with pytest.raises(ValueError, match="duck_volume_pct"):
    VoiceTypingConfig.from_toml({"audio": {"duck_volume_pct": 500}})
with pytest.raises(ValueError, match="notify_ms"):
    FeedbackConfig(notify_ms=-1)
# (4) The literal TOML repro (mirror :612-613):
f = tmp_path / "c.toml"; f.write_text('[audio]\nduck_volume_pct = 500\n', encoding="utf-8")
with pytest.raises(ValueError, match="duck_volume_pct"): VoiceTypingConfig.from_toml_file(f)
# (5) Type-before-value pin:
with pytest.raises(TypeError, match="post_speech_silence_duration"):
    AsrConfig(post_speech_silence_duration="x")     # never reaches isfinite
```

### Integration Points

```yaml
CONFIG VALIDATION (load-time; TOML path + direct construction agree):
  - asr.post_speech_silence_duration:   "finite, >= 0 seconds (no upper bound)"
  - asr.lite_post_speech_silence_duration: "finite, >= 0 seconds (no upper bound)"
  - audio.duck_volume_pct:              "integer 0..100 (configured target; live restore NEVER clamped)"
  - feedback.notify_ms:                 "integer >= 0 ms"
CONSUMED-BY:
  - runtime: "the existing VoiceTypingConfig snapshot — unchanged shape, now checked"
  - P1.M3.T4.S1: "documents the accepted ranges/units in the README configuration overview"
UNTOUCHED:
  - audio_ducking.py restore; output.stream_chunks; auto_stop/auto_unload sentinels; README
```

## Validation Loop

### Level 1: Syntax & Style

```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python -c "import voice_typing.config as c; print(c.VoiceTypingConfig().audio.duck_volume_pct, 'import OK')"
timeout 60 .venv/bin/python -c "import voice_typing.config as c, tomllib; c.VoiceTypingConfig.from_toml_file('config.toml'); print('repo config.toml loads')"
```

### Level 2: Unit Tests (THE gate)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py -q   # 0 failed
timeout 300 .venv/bin/python -m pytest tests/test_config.py -q -k "range or duck_volume_pct or notify_ms or duration or sentinel"  # the new slice
timeout 600 .venv/bin/python -m pytest tests/ --ignore=tests/test_feed_audio.py -q                 # no NEW failures
```

### Level 3: Behavior spot-check (the live repro, now fixed)

```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python - <<'PY'
from voice_typing.config import AudioConfig, AsrConfig, FeedbackConfig, VoiceTypingConfig
def expect(exc, fn):
    try: fn(); print("FAIL: loaded"); return
    except exc as e: print("OK:", type(e).__name__, "-", e)
expect(ValueError, lambda: AudioConfig(duck_volume_pct=500))
expect(ValueError, lambda: AsrConfig(post_speech_silence_duration=float("nan")))
expect(ValueError, lambda: FeedbackConfig(notify_ms=-1))
expect(TypeError, lambda: AsrConfig(post_speech_silence_duration="x"))      # type first
AudioConfig(duck_volume_pct=0); AsrConfig(lite_post_speech_silence_duration=0); FeedbackConfig(notify_ms=0)
print("OK: boundaries load; defaults:", VoiceTypingConfig().asr.post_speech_silence_duration)
PY
# Expected: 3 ValueError lines naming the keys, 1 TypeError (type-before-value), then the OK line.
```

### Level 4: Scope guard

```bash
git status --short   # == voice_typing/config.py + tests/test_config.py + config.toml ONLY
# (If S1 has landed concurrently, its edits to config.py/config.toml/test_config.py appear too —
#  expected; the two tasks' hunks are disjoint by anchor.)
git diff config.toml | grep -E '^[+-]' | grep -vE '^[+-]{3}|#' || echo "config.toml: comment-only changes ✓"
```

## Final Validation Checklist

### Technical Validation
- [ ] `tests/test_config.py` + `tests/test_config_repo_default.py` green under `timeout`; fast sweep no new failures.
- [ ] config.toml diff is comment-only; repo config.toml loads.

### Feature Validation
- [ ] All four fields reject out-of-range values with field-qualified `ValueError` (TOML + direct).
- [ ] Boundaries (0 / 100 / int-for-float) load and are preserved exactly; defaults unchanged.
- [ ] Wrong types still raise the existing `TypeError` first.
- [ ] `inf`/`-inf`/`nan` rejected for BOTH durations; no upper bound added.

### Code Quality Validation
- [ ] Mirrors the in-file `device` ValueError precedent and the existing loop/message shapes.
- [ ] No clamping/coercion; no ducker edit; no bool-field edits (S1); no README edit (P1.M3.T4.S1).
- [ ] Only the 3 files changed.

### Documentation & Deployment
- [ ] `Range:` clauses on the four config.toml fields (Mode A); one-line notes beside each check in config.py.
- [ ] `output.stream_chunks` behavior untouched.

---

## Anti-Patterns to Avoid

- ❌ Don't clamp or coerce (`max(0, x)`, `float(x)`, `int(x)`) — reject with `ValueError` (Critical #3).
- ❌ Don't put a range check BEFORE its type guard — a str would raise a confusing comparison error (Critical #2).
- ❌ Don't anchor the `notify_ms` edit on the docstring S1 rewrites — anchor on the TypeError guard's code (Critical #1).
- ❌ Don't touch the ducker's restore or clamp the live sink snapshot (Critical #7).
- ❌ Don't add upper bounds to durations/notify_ms, reject zero, or touch the `*_idle_seconds=0` sentinels (Criticals #5/#6).
- ❌ Don't widen `duck_volume_pct` to accept floats (15.0 stays rejected by the existing guard) — this task adds RANGE only.
- ❌ Don't edit the four bool fields, README, or `output.stream_chunks`; don't access real audio/PipeWire/notification services (Critical #9).

---

## Confidence Score

**10/10** — the defect is reproduced live for every case (incl. `inf`/`nan`), the scoped policy is already decided verbatim in `architecture/core.md`, the fix is a copy of the file's own `ValueError`-for-value precedent with exact line anchors, the S1 collision is resolved by anchoring on code S1 leaves intact, and the 12-test matrix mirrors two existing file idioms.

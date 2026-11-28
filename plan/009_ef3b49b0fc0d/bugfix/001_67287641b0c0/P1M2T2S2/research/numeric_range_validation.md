# Research — Validate percent/duration ranges, BUG-007 numeric half (P1.M2.T2.S2)

Verified live this session (HEAD): all four target fields load out-of-range values silently;
boundaries (0 / 100) and accepted types (int for a float field) must keep loading.

## 1. The defect (reproduced live)

| Input | Today | Required |
|---|---|---|
| `AudioConfig(duck_volume_pct=500)` / `(-5)` | LOADS | `ValueError` (0..100) |
| `AsrConfig(post_speech_silence_duration=-0.5)` | LOADS | `ValueError` (finite, ≥0) |
| `AsrConfig(post_speech_silence_duration=inf)` / `nan` | LOADS | `ValueError` (finite) |
| `AsrConfig(lite_post_speech_silence_duration=-1)` | LOADS | `ValueError` (finite, ≥0) |
| `FeedbackConfig(notify_ms=-1)` | LOADS | `ValueError` (≥0 int) |
| Boundaries: `duck_volume_pct=0/100`, `durations=0`, `notify_ms=0` | LOAD | keep loading |
| `post_speech_silence_duration=1` (int for a float field) | LOADS | keep (accepted type) |
| Shipped defaults 15 / 0.6 / 0.8 / 2500 | — | unchanged |

The existing guards are TYPE-only (`isinstance(.., (int, float))` at config.py:98-110;
`isinstance(.., int)` at :284-288 and :314-318). A correctly-typed but invalid VALUE passes.

## 2. The scoped policy (architecture/core.md:23 — the contract's research note, verbatim intent)

- `audio.duck_volume_pct`: **integer 0..100** — the *configured target only*; **do not clamp
  real sink snapshots/restore** (the ducker's compare-before-restore is intentional and untouched).
- Both ASR post-speech durations: **finite nonnegative seconds**; **no invented upper bounds**.
- `feedback.notify_ms`: **nonnegative integer milliseconds** (zero allowed — 0 is a valid
  "no duration" setting for `hyprctl notify`).
- Retain zero, the accepted int/float conventions, and the defaults. Don't change unrelated
  sentinel knobs (`asr.auto_stop_idle_seconds=0` / `auto_unload_idle_seconds=0` = "disabled"
  sentinels — NOT in scope; leave them and all other fields exactly as they are).
- `output.stream_chunks` behavior unchanged (contract DOCS clause).
- Error class: **`ValueError`** for correctly-typed invalid values (the TYPE is right, the VALUE
  is not) — the file's own documented precedent (config.py:127-137 device; OutputConfig backend).

## 3. Exact edit sites (anchors that S1 does NOT touch)

S1 (parallel, Implementing) adds four bool guards and REWRITES `FeedbackConfig.__post_init__`'s
docstring + appends bool checks after the `notify_ms` guard. To stay disjoint, S2 anchors on
**existing code S1 leaves intact**, and places each range check **immediately AFTER the matching
type guard** so ordering is "type first, then value":

1. `AsrConfig.__post_init__` — the numeric loop at :98-110 stays; ADD after the loop (before the
   string loop at :111): a finite/nonnegative check for `post_speech_silence_duration` and
   `lite_post_speech_silence_duration`. Anchor oldText: the closing of the numeric loop
   (`f"got {type(_v).__name__}: {_v!r}"\n                )`) + the `# String fields` comment line.
2. `AudioConfig.__post_init__` — ADD after the `duck_volume_pct` TypeError guard (:284-288): the
   0..100 range check. Anchor: the guard's closing lines.
3. `FeedbackConfig.__post_init__` — ADD after the `notify_ms` TypeError guard (:314-318, which S1
   keeps): the `>= 0` check. **Anchor on the `notify_ms` guard's closing lines, NOT the docstring**
   (S1 rewrites that). S1's new bool checks append AFTER this region; both edits apply cleanly.

`math` is NOT imported in config.py today (`from __future__`, `os`, `tomllib`, `dataclasses`,
`pathlib`, `typing` at :36-42) → S2 adds `import math` (stdlib, alphabetic after `tomllib`).

## 4. Message shape (field-qualified; mirrors the device precedent)

```
[audio] duck_volume_pct must be an integer percentage 0..100, got 500
[audio] duck_volume_pct must be an integer percentage 0..100, got -5
[asr] post_speech_silence_duration must be a finite nonnegative number of seconds, got -0.5
[asr] post_speech_silence_duration must be a finite nonnegative number of seconds, got inf
[asr] lite_post_speech_silence_duration must be a finite nonnegative number of seconds, got nan
[feedback] notify_ms must be a nonnegative integer number of milliseconds, got -1
```
Each names the section + key (so `pytest.raises(..., match="duck_volume_pct")` works and a user
sees exactly which line of config.toml to fix). The loop over the two durations uses the same
`getattr`/f-string shape as the existing numeric loop so both keys share one message template.

## 5. Finiteness: `math.isfinite` covers inf, -inf AND nan in one call

`math.isfinite(x)` is `False` for `inf`, `-inf`, `nan` → `not math.isfinite(v)` rejects all three;
combine with `v < 0` for negativity. For ints `isfinite` is always True (arbitrary precision).

## 6. Tests (tests/test_config.py — mirror the VT-005 device idiom :362-373 + the tmp_path TOML idiom :612)

Cases (~12 tests, parametrized where natural):
1. `test_duck_volume_pct_range` — 500, -5, 101, -1 → `ValueError` naming `duck_volume_pct`; 0, 1,
   15, 99, 100 load with the exact value preserved.
2. `test_duck_volume_pct_rejects_out_of_range_via_toml_file` — the literal repro through a real
   temp TOML (`[audio]\nduck_volume_pct = 500`).
3. `test_asr_durations_reject_negative` — both keys at -0.5 / -1 → `ValueError` naming the key.
4. `test_asr_durations_reject_inf_and_nan` — `float("inf")`, `float("-inf")`, `float("nan")` for
   BOTH keys → `ValueError` (direct construction; TOML has no inf/nan literal, so this is the
   dataclass path — note in the docstring).
5. `test_asr_durations_accept_zero_and_numbers` — 0, 0, 0.5, 1 (int), 2.5 for both keys → load,
   value preserved (int stays int — no coercion).
6. `test_asr_duration_type_check_still_precedes_range_check` — `post_speech_silence_duration="x"`
   → still `TypeError` (S1's/S0's guard runs FIRST; a str never reaches the range check — it would
   otherwise raise on `< 0` with a confusing TypeError from the comparison).
7. `test_notify_ms_rejects_negative` — -1, -2500 → `ValueError` naming `notify_ms`.
8. `test_notify_ms_zero_allowed` — 0 loads (`== 0`, is int).
9. `test_notify_ms_type_check_still_precedes_range_check` — `notify_ms="2500"` / `1.5` / `True` →
   `TypeError` (unchanged).
10. `test_shipped_defaults_pass_range_validation` — `VoiceTypingConfig()` and
    `from_toml({})` load; values are 15 / 0.6 / 0.8 / 2500; plus the REPO config.toml loads
    (`test_config_repo_default.py` already pins lockstep — re-run it).
11. `test_unrelated_sentinels_unchanged` — `auto_stop_idle_seconds=0`, `auto_unload_idle_seconds=0`
    still load (the "disabled" sentinels are untouched); a NEGATIVE auto-stop value is out of
    scope and NOT rejected (assert it still loads — documents the scope boundary, don't "fix" it).
12. `test_range_errors_are_valueerror_not_typeerror` — the class contract (ValueError subclass
    check) for one case per field.

## 7. Docs (Mode A) — beside the fields (config.toml :37, :38, :63, :70) + config.py notes

- config.toml:37 `post_speech_silence_duration` — append `Range: finite seconds, >= 0 (validated at load).`
- config.toml:38 `lite_post_speech_silence_duration` — same range note.
- config.toml:63 `duck_volume_pct` — append `Range: integer 0..100 (validated at load; the live sink
  restore is never clamped).`
- config.toml:70 `notify_ms` — append `Range: integer ms, >= 0 (validated at load).`
- config.py: a one-line "Range validation" note beside each new check (the VT-005-style comment).

## 8. Gotchas

- **S1 collision**: both tasks edit `FeedbackConfig.__post_init__`. Anchor S2's check on the
  `notify_ms` TypeError guard's code (:314-318), never on the docstring or on S1's new lines.
- **Type-before-value ordering**: every range check sits AFTER its type guard, so a wrong-typed
  value raises the existing `TypeError` and never reaches `< 0` / `isfinite` (which would raise a
  different, confusing error for str/None).
- **No clamping/coercion**: reject, never `max(0, x)`, never `float(x)`, never `int(x)`. An int
  duration stays an int; a float stays a float.
- **No upper bound on durations** (core.md: "don't impose invented upper bounds").
- **Don't touch the ducker** (`audio_ducking.py`) — the restore is compare-before-restore by design.
- **`test_config_repo_default.py`** pins config.py ↔ config.toml lockstep (28 keys, comments
  allowed to change) — only comments change in config.toml, so it stays green.
- AGENTS.md: every pytest under `timeout` + the outer bash-tool timeout; `.venv/bin/python -m pytest`.

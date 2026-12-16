# Pin the round-004 live-correction fix — research notes (P1.M1.T3.S3)

## 1. On-disk state (HEAD 68e3de5, this session)
- Fix commit `62ac79a` ("round-004 fixes: editor counting, live vocab, lint"): `streaming.py` gained
  `self.correction_rules: tuple = ()` (:265, set by the daemon's arm sync `_sync_preferred_terms`), the
  pending-candidate HOLD in the EXTEND path (:678-681, `vocabulary.pending_tail_start`) and in the
  fresh-start path (:722-724), and `_is_correction_divergence` (:802-812) which bypasses
  `_REVISION_DEBOUNCE_S = 2.0` (:100) for a pure-correction divergence (:751-767).
- `vocabulary.pending_tail_start(text, rules)` (:612): leftmost original index of a heard match ending
  exactly at text end; `len(text)` when nothing is held. Mirrors `correct(right_closed=False)`.
- Engine construction in the daemon (daemon.py:1679-1685): `StreamingOutput(backend, feedback,
  cfg.output.streaming, append_space=…, stream_chunks=cfg.output.stream_chunks)` → the debounce and the
  clock are the ctor defaults (2.0, time.monotonic); `stream_chunks` default "char" (config.py:255).
  ⇒ "production defaults" == `_make_stream(clock=FakeClock(...), revision_debounce_s=2.0)` +
  `stream.correction_rules = tuple(RULES)`.
- **Correction:** `62ac79a` touched ONLY `tests/test_daemon_vocab_partial.py` (+93 lines); the casing
  suite was NOT changed by it (git shows no diff). Its 4 production tests (:281-:386) already pin the
  item's cases (a)(b)(c) in substance and the debounce control for (d):
  - `test_production_hold_a_live_correction_never_stalls_or_rewinds` — the exact repro
    ('open the Hyperland' → 'open the Hyperland config'): held → pure extend, zero bs, commit confirms.
  - `test_production_straddling_candidate_correction_lands_immediately` — 'use Hyperlan' → 'use
    Hyperland' → 'use Hyperland to': bs 6 + 'rland to' NOW (window fresh at 0.0 < 2.0).
  - `test_production_hold_retract_never_typed_never_rewound` — retract to 'open the hyper': extend, 0 bs.
  - `test_production_debounce_holds_the_edit_until_the_divergence_persists` — engine WITHOUT
    correction_rules + daemon WITH rules: raw displayed, mirror-only until 3.0 − 0.0 ≥ 2.0, then bs 6.
  - `test_no_rules_is_byte_identical_to_the_baseline` (:198) — no rules anywhere, at ZERO debounce.
- Both suites green at HEAD: `tests/test_daemon_vocab_partial.py tests/test_streaming_vocab_casing.py`
  → 28 passed (17 + 11). The fix is valid; **no engine change is needed**.
- P1.M1.T1.S2 (complete) re-observed the three "never re-observed" round-004 legs green
  (regression_baseline.md:66-72).

## 2. The gaps (what the existing tests do NOT pin) — all PROBED, exact values in §3
- G1 **Window re-arm after an immediate correction.** The straddling test stops right after the
  correction. If the correction left `_diverged_since` stale (0.0), the NEXT ordinary wobble would land
  at once (3.0 − 0.0 ≥ 2.0) as an extra mid-utterance rewind — exactly the PRD §4.2quater violation.
  Pin: after the correction, a wobble ('use Hyprland two') is mirror-only, then re-converges as an extend.
- G2 **"Promptly, well under the 2 s debounce" as a clock fact.** The repro test's FakeClock(0.0, 3.0)
  cannot distinguish "typed promptly" from "typed after a 3 s jump" if a regression ever moved the
  correction onto a clock-sampling path. Pin: realistic cadence clock (0.0, 0.25, 0.5, …) with a
  recording wrapper; the correction lands on partial 2 while every sample the engine takes reads < 2.0.
- G3 **Retraction variants.** Only 'open the hyper' (a prefix of the heard) is pinned. Pin: retract to a
  DIFFERENT word ('open the door' → pure extend, 0 bs) and a FULL retraction ('open the' → nothing more
  typed) followed by completion ('open the Hyperland config' → the corrected form extends, 0 bs).
- G4 **`correction_rules=()` is the no-hold baseline, at production debounce.** :198 runs at zero
  debounce. Pin: engine with `correction_rules = ()` (and the default) types the raw candidate on
  partial 1 exactly like the rules-free engine, under the same 2.0 s debounce/clock.

## 3. Probe results (hermetic, real StreamingOutput + real daemon `_on_partial`/`correct`)
- G1: after correction `['type use Hyperlan', 'type d', 'bs 6', 'type rland to']`, tail 'use Hyprland
  to'; wobble → calls UNCHANGED, window since 3.0 (fresh); re-converge → +'type  edit'. bs == [6].
- G2: `['type open the ', 'type hyprland config']`; wobble ×2 → unchanged, samples [0.0, 0.25];
  re-converge → +'type  and'. bs == [].
- G3: 'open the door' → +'type door', 0 bs, commit +' now ' → committed 'open the door now ';
  'open the' → nothing, 'open the Hyperland config' → +'type hyprland config', 0 bs, commit +' please '.
- G4: rules-free engine partial 1 == engine with `correction_rules=()` == `['type use Hyperland']`;
  `_make_stream()` default `correction_rules == ()`.

## 4. Decisions
- D1 New file `tests/test_streaming_vocab_debounce.py` (5 tests) importing `FakeClock`, `_make_stream`
  (test_streaming_core) and `RULES`, `_host`, `_on_partial` (test_daemon_vocab_partial). S2 (parallel)
  APPENDS to test_daemon_vocab_partial.py at EOF — a new file has zero merge contact and leaves S2's
  58→64 count and the existing production tests byte-identical.
- D2 No `voice_typing/` change (all probes green; "no engine behavior change unless a case fails").
- D3 Matrix untouched: S1 (hint rows) and S2 (correction rows) edit it in parallel; DOCS: none.

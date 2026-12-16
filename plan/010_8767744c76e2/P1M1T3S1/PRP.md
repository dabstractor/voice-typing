# PRP — P1.M1.T3.S1: Hints path — both lanes, budget, unavailable fallback, privacy (T11b, PRD §4.11)

## Goal

**Feature Goal**: Close the **hints half of T11b** ("Recognition and delivery contract", PRD §4.11): for each of the five contract properties, verify an asserting test exists with a FAKE decoder/recorder only and add what is missing — (1) bounded hints reach **both** the partial and the final lane; (2) under a tight token budget the profile's **own** terms are kept first and dropped inherited terms are reported as an **omitted COUNT, never text**; (3) `hotwords_state='unavailable'` (a `transcribe` without `hotwords`) leaves **dictation AND explicit `--instead-of` corrections** fully working; (4) hints coexist with an editor seed and the rolling context prompt **without clipping the seed (joint overflow)**; (5) status, replies and logs carry **counts and codes only — no term text**. Research at HEAD shows (1), (2) and the *dictation* half of (3) already pinned at the executor level; the real gaps are the **corrections-with-unavailable** path, the **joint overflow on the rolling-context path** (a reproduced defect), the **child-level two-lane aggregation**, the **`_HINT_TOKEN_CAP` bound with no seed**, the **seed-unclipped assertion**, and the **end-to-end privacy sweep**. Failing test first; fixes confined to `voice_typing/prompt_engine.py`, `voice_typing/recorder_host.py`, `voice_typing/daemon.py`.

**Deliverable** (≤1 source file fixed, 2 test files appended, 1 test file created, 1 matrix edited):
1. `voice_typing/prompt_engine.py` — **one fix** in `PromptedExecutor.set_prompt()`: when hints are installed, fit the rolling prompt to `budget − hint_tokens` newest tokens so prompt + hints never exceed the model's prompt window (today the rolling path leaves the joint bound to faster-whisper's silent `get_prompt` clip). Nothing else changes.
2. `tests/test_prompt_engine.py` — APPEND (executor level): `_HINT_TOKEN_CAP` bound with no seed; seed-never-clipped; rolling joint-overflow (RED → the fix); plus the **hf_tokenizer-lookup regression** — a model exposing the tokenizer ONLY the way install finds it (RED on a `.tokenizer`-only sketch, which would silently drop every rolling update while hints are installed).
3. `tests/test_recorder_host.py` — APPEND (child level): `prime` with `hotwords` across **two** executors aggregates `hotwords_applied/omitted` over BOTH lanes; a non-list `hotwords` payload degrades to `none` without touching the seed path.
4. `tests/test_daemon_vocab_hints.py` — **NEW** (daemon level, reusing `tests/test_daemon_vocab.py`'s doubles): corrections still apply when hotwords are `unavailable`; own-before-inherited hint order on the wire; the end-to-end privacy sweep (status snapshot, control-socket `status` reply, all logs).
5. `plan/010_8767744c76e2/architecture/t11_coverage_matrix.md` — the six T11b hint/privacy rows selected by TEXT (L77, L78, L79, L80, L91, L102 at HEAD) get named tests + a "Closed in P1.M1.T3.S1" note. T2.S1's store/CLI rows (L1-72) and the `--instead-of` rows (L81-83) stay byte-identical — proven by the L4 hunk-range guard (which owns exactly those six rows).

**Success Definition**:
- (a) **Both lanes, child level:** `("prime", {…, "hotwords": ["a","b"]})` handled over two distinct executors → ack `hotwords_state == "applied"`, `hotwords_applied == 4` (2 lanes × 2), `hotwords_omitted` summed; a STRING `hotwords` payload → `"none"`, 0/0, the seed verdict unchanged.
- (b) **Cap bound:** with an empty seed and a budget ≥ 96, 40 single-token hints → `len(_encode_ids(tok, " " + ex._hotwords)) <= 96` and `applied + omitted == 40`.
- (c) **Own first, count only:** pinned by the existing `test_hints_fit_drops_inherited_first_and_reports_omitted`; the new wire-order test asserts the daemon sends the profile's OWN hints before inherited ones (`["own1", "in1", "in2"]`).
- (d) **Unavailable keeps dictation AND corrections:** host acks `hotwords_state="unavailable"` → `d.start().ok`, `d._vocab.state == "unavailable"`, `d._vocab.rules` non-empty and mirrored onto `stream.correction_rules`; `d.on_final("I use Hyperland daily")` types exactly `"I use hyprland daily "` — the `--instead-of` correction landed with zero hotwords; `status["vocabulary_hints"]["state"] == "unavailable"`.
- (e) **Seed never clipped:** the same editor seed installed WITH and WITHOUT hints yields an identical prompt (same text, same `res.tokens`); hints fitted only in the room the seed left.
- (f) **Rolling joint bound (RED today → GREEN after the fix):** after `install_initial_prompt(seed, hotwords=[…])` then `set_prompt(<long rolling text>)` where the text alone fits the budget but `text + hints` does not: `prompt_tokens + hint_tokens <= prompt_token_budget(model)`, `ex._hotwords` unchanged; the SAME text with NO hints installed stays byte-identical to `trim_prompt(text)` (no behavior change on the hint-free path).
- (g) **Privacy:** distinctive markers `TOPSECRET-HINT` (a store term) and `TOPSECRET-SEED` (an editor seed) appear in NO log record (DEBUG, root logger — covers `voice_typing.prompt_engine`, `voice_typing.recorder_host`, `voice_typing.daemon`), NOT in `status_snapshot()`/`_vocab_status()`, NOT in a real ControlServer `status` reply; the prime ack carries counts only.
- (h) `timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py tests/test_recorder_host.py tests/test_daemon_vocab_hints.py tests/test_daemon_vocab.py tests/test_context_prompt_refresh.py -q` → all green; `tests/test_daemon.py` failure NAMES unchanged vs `tests/G1_BASELINE.md`'s CPU addendum; the conftest heavy-import blocker stays in force (no torch/CUDA/mic/live socket).
- (i) The interface consumed by P1.M1.T3.S2 (`_VocabSession.rules` → `stream.correction_rules`) is byte-identical; `git diff --name-only` ⊆ `{voice_typing/prompt_engine.py, tests/test_prompt_engine.py, tests/test_recorder_host.py, tests/test_daemon_vocab_hints.py, plan/010_8767744c76e2/architecture/t11_coverage_matrix.md}` (+ `README.md` only if status wording changed — not expected).

> **REPRODUCED (this PRP's research, on the suite's own fakes):** install with 4 hints (26 hint tokens) then `set_prompt("word " * 300)` leaves prompt+hints at **1025 tokens against a 223 budget**; hints are kept verbatim, the rolling prompt is only WORD-capped (`_PROMPT_TOKEN_CAP = 200` words), and nothing reserves hint room. faster-whisper's `get_prompt` clips the prompt newest-first downstream — so the seed loses its OLDEST context silently. The new RED test makes that local and the `set_prompt` fix closes it. Baseline: `tests/test_prompt_engine.py` 60 tests, `tests/test_daemon_vocab.py` 24 — green.

## User Persona

**Target User**: the dictation user who taught names (`voicectl vocab add hyprland`) and is dictating into an editor with a long rolling context. **Use Case**: (1) their model lacks `hotwords` support → hints are `unavailable` but their `--instead-of Hyperland → hyprland` corrections must still land; (2) they dictate a long paragraph → the rolling prompt grows and must not silently crowd out the context or the hints; (3) their vocabulary terms are private → never in `status`/logs. **Pain Points Addressed**: T11b rows the coverage matrix marks `?` — "hints unavailable → dictation + corrections keep working", "coexist with editor seed + rolling context (joint overflow)", "vocabulary entries and editor seeds are not logged".

## Why

- **PRD §4.11 recognition contract is normative**: "pass a bounded set of preferred terms to both partial and final decoding … They coexist with editor seeding and rolling context … Prioritize the selected profile's terms if the model's budget is tight; make omissions discoverable … If hints are unavailable, keep dictation and explicit corrections working." T11b names exactly these checks "with a fake decoder".
- **The coverage matrix says `?` for the load-bearing rows.** The executor suite pins lanes/fit/privacy at the prompt-engine level, but nothing asserts: corrections surviving `unavailable` (the daemon's `rules` hand-off is independent of hotwords by construction — untested), the child's two-lane count aggregation, the `_HINT_TOKEN_CAP` bound in isolation, the seed remaining unclipped, or an end-to-end privacy sweep over status/replies/logs.
- **The rolling path has a reproduced joint-overflow gap.** `_fit_hotwords` protects the seed AT INSTALL TIME (hints carve from the same 96-token sub-window), but `set_prompt` replaces the prompt wholesale with only a word cap. faster-whisper's `get_prompt` then trims the PROMPT (oldest first) to make room for the hotwords — the context loses old sentences silently and the bound is enforced by an upstream internal rather than by us. Reserving hint room in `set_prompt` (same `fit_initial_prompt` primitive, `budget − hint_tokens`) makes the invariant local, deterministic and testable, and leaves the hint-free path byte-identical.
- **Privacy is a PRD guarantee, not a nicety** ("Vocabulary entries and editor seeds are not logged"). The existing privacy test covers `voice_typing.prompt_engine` only; the daemon's `_VocabSession` docstring promises "COUNTS and CODES ONLY" and the matrix row for "terms/seeds absent from logs and status metadata" has suite `—`.
- **Scope discipline.** No `--instead-of` matching-rule work (T3.S2), no store/CLI (T2.S1 — which edits `tests/test_vocabulary_store.py` and the matrix's store/CLI rows (L1-72) only, and keeps `EffectiveVocabulary.hints/.rules` byte-identical), no adapter parity (T4.S1). The `rules` hand-off interface is untouched.

## What

Add the missing asserting tests (failing first) and one `set_prompt` fix; record the named tests in the matrix.

### Success Criteria

- [ ] `tests/test_prompt_engine.py` gains `test_hint_cap_bounds_hints_without_a_seed`, `test_hints_never_clip_the_editor_seed`, `test_rolling_context_with_hints_stays_within_the_joint_budget` (RED before the fix, GREEN after), `test_rolling_fit_without_hints_is_unchanged` (control), and `test_rolling_fit_uses_the_install_tokenizer_lookup` (the BUG-001 accessor regression: RED on a `.tokenizer`-only sketch).
- [ ] `tests/test_recorder_host.py` gains `test_child_prime_hotwords_aggregate_across_both_lanes` and `test_child_prime_non_list_hotwords_degrades_to_none`.
- [ ] `tests/test_daemon_vocab_hints.py` exists with `test_unavailable_hotwords_keep_dictation_and_instead_of_corrections_working`, `test_own_profile_hints_ride_before_inherited_on_the_wire`, `test_hint_and_seed_markers_never_reach_status_replies_or_logs`.
- [ ] `set_prompt` reserves hint room (fix) — the hint-free rolling path byte-identical.
- [ ] Matrix T11b hint/privacy rows (L77-80, L91, L102 at HEAD) name the tests; T2.S1's L1-72 and the `--instead-of` rows (L81-83) untouched — proven by the L4 hunk-range guard (not a word grep), whose `owned` set is built from exactly those SIX row texts.
- [ ] All gates green; diff ⊆ the five paths.

## All Needed Context

### Context Completeness Check

_Pass._ Every code site is cited with line numbers and quoted where load-bearing; every existing hint test is enumerated and classified (pins / partial); the gap list is derived from the matrix's own `?` rows and confirmed by reading the assertions; the joint-overflow defect is REPRODUCED on the suite's fakes with numbers; the doubles to reuse (`_warm_executor`, `_hw_warm_model`, `_NoHotWarmModel`, `_VocabFakeHost`, `_daemon_with`) are named with their files; the parallel sibling's file set is verified disjoint. No torch/CUDA/mic/live socket anywhere.

### Documentation & References

```yaml
# MUST READ — the matrix whose '?' rows this task closes (edit ONLY the T11b hint rows)
- docfile: plan/010_8767744c76e2/architecture/t11_coverage_matrix.md
  why: "At HEAD: '## Recognition and delivery contract' is L73; the hint rows are L77 'bounded preferred terms
        on BOTH partial and final decoding' (Test cell 'test_prompt_engine, test_daemon_vocab'), L78 'soft hints;
        coexist with editor seed + rolling context' (`? per case`), L79 'profile terms prioritized under tight
        budget; omissions discoverable' (`?`), L80 'hints unavailable → dictation + corrections keep working'
        (`?`), and L91 'vocabulary entries and editor seeds are not logged' (`?`); '## T11b named inputs' is L93 and its row L102 is 'terms/seeds absent from logs and status
        metadata | — | ?'. T2.S1 owns L1-72 (incl. '## Use the right list' L44-58 and '## Save locally; apply
        on the next start' L59-72) — byte-identical here. SELECT ROWS BY THEIR TEXT, never by a remembered
        line number: T2.S1 edits this file in parallel and the lines already shifted once during planning."
  critical: "Replace ONLY the six named rows' Test cells with the NEW test name(s) + ' (closed P1.M1.T3.S1)'.
            Do NOT touch T2.S1's L1-72 or the `--instead-of` rows L81-83 (T3.S2). Same file as T2.S1 —
            disjoint rows; the L4 hunk-range guard proves no other row changed."

# THE CODE UNDER TEST (fix confined here)
- file: voice_typing/prompt_engine.py
  why: "_HINT_TOKEN_CAP = 96 :196 ('leaves >=127 of the 223-token window'); _supports_hotwords :270 (name OR
        VAR_KEYWORD); _fit_hotwords :290-306 (room = max(0, min(96, budget) - seed_tokens); hints in ORDER;
        returns (applied, omitted_count)); PromptInstallResult.hotwords_state/applied/omitted :191-193;
        install_initial_prompt(text, *, hotwords=None) :474 (tokenizer/budget access :522-527; the fit loop
        :567-571 uses fit_initial_prompt(text, encode=_enc_ids, decode=dec, budget=…)); _install_hotwords
        :606-625 (counts/state only in logs); set_prompt :458-473 (trim_prompt WORD cap only — THE FIX SITE);
        prompt_token_budget :199 (ml//2 - 1 = 223); _PROMPT_TOKEN_CAP = 200 words :57; _encode_ids :260."
  pattern: "Mirror install's token access EXACTLY: `tok = model_tokenizer(model)` (hf_tokenizer FIRST, .tokenizer
            fallback — prompt_engine.py:216, :523) and `enc = getattr(tok, 'encode', None)` / `dec = getattr(tok,
            'decode', None)` (:524-525); NEVER `self._model.tokenizer` — the real faster-whisper 1.x model exposes
            `hf_tokenizer`, not `.tokenizer` (the P1.M1.T1.S1 BUG-001 boundary). Then its fit
            primitive (fit_initial_prompt at :567-571) — newest-token tail, token-boundary-safe, never raises."
  gotcha: "room = min(96, budget) - seed_tokens means a seed ≥ 96 tokens leaves ZERO hint room by design (all
           hints omitted, reported as a count). Build the seed-unclipped test with a seed of ~60 tokens so the
           fit is non-vacuous. The suite's fake tokenizer yields ~3.3 tokens/word (999 for 300 words) — size
           fixtures in TOKENS via _encode_ids, never in words."

# THE CHILD (test-only here unless a defect surfaces)
- file: voice_typing/recorder_host.py
  why: "Payload contract :21 ('prime' {token, generation, text, hotwords}); ack fields :53-54, :231-233;
        set_prompt → ('prime', {…, 'hotwords': list(hotwords) if hotwords else None}) :577-578; ack mapping
        :609-611; child handler :1576-1673: validates list[str] (filters non-str members; non-list → None)
        :1603-1605, installs on EVERY _prompt_targets executor with kw={'hotwords': hints} only when hints
        is not None :1627-1628, aggregates hw_applied/hw_omitted by SUM and state by applied > unavailable
        :1640-1673; the except path logs TYPE NAME only :1644-1647."
  pattern: "Existing child-prime tests in tests/test_recorder_host.py (:1542-1736: test_child_prime_dedupes_
            aliased_executors, test_child_prime_zero_lanes_is_known_clear, test_child_prime_partial_failure_
            is_unconfirmed) — mirror that harness (fake executors under _prompt_targets) for the two-lane case."
  gotcha: "The state aggregation is 'applied' if ANY lane applied, else 'unavailable' if any lane is unavailable —
           pin it as-is (existing behavior; the contract does not ask to change it)."

# THE DAEMON (test-only here)
- file: voice_typing/daemon.py
  why: "_VocabSession :1320-1345 (profile/state/reason/hints_total/applied/omitted/rules — 'COUNTS and CODES
        ONLY'); _start_probed :3781-3838 (kw['hotwords'] built conditionally :3796-3805; ack counts mirrored
        into the session :3816-3831); the rules hand-off :3040-3043 (stream.correction_rules = rules —
        INDEPENDENT of hotwords_state); _apply_vocabulary :3045; _vocab_status :5437 (state/applied/omitted)."
  gotcha: "rules are handed off regardless of state — that is WHY corrections must survive 'unavailable'; the
           test proves it end-to-end through on_final."

# THE EXISTING TESTS (pins to keep green; doubles to reuse)
- file: tests/test_prompt_engine.py
  why: "Hint section :895-1020 — PINNED: test_hints_on_both_lanes_prompted_and_context_free (both lanes, executor
        level), test_hints_fit_drops_inherited_first_and_reports_omitted (own first, omitted COUNT),
        test_seed_plus_hints_never_exceed_the_prompt_budget (joint bound at INSTALL — proves hints rode, NOT that
        the seed was unclipped), test_unavailable_model_omits_kwarg_and_dictation_continues (dictation half of
        property 3), test_set_prompt_rolling_never_clears_hints (hints survive rolling — NOT the joint bound),
        test_hint_text_never_reaches_logs_or_result_repr (prompt_engine logger only). Doubles: _warm_executor,
        _hw_warm_model (VAR_KEYWORD transcribe recording hotwords), _NoHotWarmModel (explicit signature, no
        hotwords), _WarmModel(max_length=None)."
- file: tests/test_daemon_vocab.py
  why: "Doubles to import: _VocabFakeHost(counts=…, hotwords_state=…) whose prime_calls records (text, timeout,
        extra) and whose ack can report 'unavailable'; _daemon_with(host); the store fixtures
        (VocabularyStore(vocabulary_mod.store_path()) with tmp_path); test_host_reports_hotwords_unavailable_arm_
        proceeds :314 (arm proceeds — but NO correction is asserted); test_status_armed_vs_idle :377
        (vocabulary_hints shape {state, applied, omitted}). Final-correction harness: tests/test_daemon_vocab_final.py."
  gotcha: "Do NOT edit either file's existing tests; append to test_prompt_engine.py only; put daemon-level
           tests in the NEW file so T2.S1's test_vocabulary_store.py edit stays disjoint."

# THE PARALLEL SIBLING — disjoint files, same matrix file
- docfile: plan/010_8767744c76e2/P1M1T2S1/PRP.md
  why: "T2.S1 (implementing) completes the matrix's store/CLI tables (L1-72 at HEAD: '## Common workflow' L21,
        '## Manage and undo' L31, '## Use the right list' L44, '## Save locally; apply on the next start' L59),
        edits tests/test_vocabulary_store.py (+ one new test) and, only if a defect forces it,
        vocabulary.py/ctl.py. It states that the T11b/T11c tables are left byte-identical (P1.M1.T3 / P1.M2 own
        them) and that 'EffectiveVocabulary.hints/.rules stay byte-identical'."
  critical: "This task edits ONLY the six rows selected by TEXT (L77-80, L91, L102 at HEAD). Different rows in the
            same file merge cleanly. Never touch vocabulary.py (the own-first ORDER lives in
            EffectiveVocabulary.hints — if the wire-order test is RED, record it as a store finding for T2.S1;
            do not fix it here)."

# THE SPEC
- file: PRD.md
  why: "§4.11 'Recognition and delivery contract' (quoted in the PRD context): bounded terms on both lanes; coexist
        with editor seeding and rolling context; own terms first under a tight budget; omissions discoverable
        without counting tokens; unavailable → dictation + explicit corrections keep working; 'Vocabulary entries
        and editor seeds are not logged'. T11b: 'With a fake decoder, assert bounded hints on both decode paths,
        preservation of editor-seed and rolling-context behavior, and graceful fallback with hints unavailable.'"
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/prompt_engine.py     # _HINT_TOKEN_CAP :196; _fit_hotwords :290; install_initial_prompt :474; set_prompt :458 (WORD cap only). ← EDIT (one fix)
voice_typing/recorder_host.py     # prime payload :577; child handler :1603-1673 (list[str] validation; per-lane install; SUM aggregation). (tests only)
voice_typing/daemon.py            # _VocabSession :1320; _start_probed :3796-3831; rules hand-off :3040-3043; _vocab_status :5437. (tests only)
tests/test_prompt_engine.py       # 60 tests; hint section :895-1020 (13 pins).                                             ← APPEND
tests/test_recorder_host.py       # child-prime tests :1542-1736 (harness to mirror).                                       ← APPEND
tests/test_daemon_vocab.py        # 24 tests; doubles _VocabFakeHost/_daemon_with.                                         (import only)
tests/test_daemon_vocab_hints.py  #                                                                                          ← CREATE
plan/010_8767744c76e2/architecture/t11_coverage_matrix.md   # hint/privacy rows L77-80, L91 + named-input row L102 (`?`).  ← EDIT (those six rows only)
# T2.S1 (parallel): matrix L1-72 (store/CLI) + tests/test_vocabulary_store.py — DISJOINT rows.
```

### Desired Codebase tree with files to be changed

```bash
voice_typing/prompt_engine.py                  # EDIT: set_prompt reserves hint room (fit to budget − hint_tokens when _hotwords is set).
tests/test_prompt_engine.py                    # APPEND: 4 executor-level tests (cap bound; seed unclipped; rolling joint bound RED→GREEN; hint-free control).
tests/test_recorder_host.py                    # APPEND: 2 child-level tests (two-lane aggregation; non-list → none).
tests/test_daemon_vocab_hints.py               # CREATE: 3 daemon-level tests (unavailable + corrections; own-first wire order; privacy sweep).
plan/010_8767744c76e2/architecture/t11_coverage_matrix.md   # EDIT: T11b hint rows → named tests.
# Nothing else. No vocabulary.py / ctl.py / adapters / README (unless status wording changed — not expected).
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — THE ROLLING JOINT OVERFLOW IS REAL; FIX set_prompt, NOT _fit_hotwords. Reproduced: install with 4
# hints (26 tokens) then set_prompt("word " * 300) → prompt 999 + hints 26 = 1025 vs budget 223. trim_prompt caps
# WORDS (200), never tokens, and reserves nothing for hints; faster-whisper's get_prompt then clips the PROMPT
# oldest-first to make room. The fix belongs in set_prompt (the rolling path): when self._hotwords is set, fit the
# trimmed text with fit_initial_prompt to max(1, prompt_token_budget(model) − hint_tokens) — reusing install's
# EXACT accessors: `tok = model_tokenizer(model)` (hf_tokenizer first, .tokenizer fallback; :523) — NEVER
# `self._model.tokenizer`: the real faster-whisper 1.x model exposes hf_tokenizer, so a .tokenizer sketch raises
# inside set_prompt's try, the outer `except Exception` swallows it and the PREVIOUS prompt is kept → EVERY rolling
# update is silently dropped while hints are installed (invisible to the suite fakes, which expose .tokenizer).
# Primitive :567-571. _fit_hotwords already protects the EDITOR SEED at install; leave it.

# CRITICAL #2 — THE FIX MUST BE A NO-OP ON THE HINT-FREE PATH. Only when self._hotwords is truthy does the budget
# shrink. Assert it: the same long rolling text with NO hints installed stays byte-identical to trim_prompt(text).

# CRITICAL #3 — room = max(0, min(96, budget) − seed_tokens). A seed ≥ 96 tokens leaves ZERO hint room BY DESIGN
# (every hint omitted, reported as a count). The seed-unclipped test needs a seed of ~60 tokens so the fit is
# non-vacuous (room 36) — and asserts the prompt is IDENTICAL with and without hints.

# CRITICAL #4 — SIZE FIXTURES IN TOKENS VIA _encode_ids, NEVER IN WORDS. The suite's fake tokenizer gives ~3.3
# tokens/word (999 for 300 words). For the rolling test, grow the word count until `alone <= budget` AND
# `alone + hint_tokens > budget` (compute both with _encode_ids) — that is the discriminating RED condition.

# CRITICAL #5 — CORRECTIONS ARE DAEMON-SIDE; THE UNAVAILABLE TEST MUST GO THROUGH on_final. The executor knows
# nothing about rules. Use tests/test_daemon_vocab_final.py's harness (store add + instead_of, _VocabFakeHost with
# hotwords_state='unavailable', d.start(), d.on_final(...)) and assert BOTH the typed text AND that
# d._vocab.rules reached stream.correction_rules with state == 'unavailable'.

# CRITICAL #6 — PRIVACY SWEEP MUST COVER THE ROOT LOGGER AT DEBUG AND A REAL STATUS REPLY. caplog.set_level(
# logging.DEBUG) on the root (so voice_typing.prompt_engine + voice_typing.recorder_host + voice_typing.daemon
# are all captured); assert the markers absent from every rec.getMessage(), from json.dumps(status_snapshot()),
# from _vocab_status(), and from a ControlServer 'status' reply over a private tmp_path socket. The prime PAYLOAD
# legitimately carries the hint text to the child (IPC to the model) — privacy is about logs/status/replies/acks.

# GOTCHA #7 — THE CHILD AGGREGATION SEMANTICS ARE EXISTING BEHAVIOR: state 'applied' if ANY lane applied, else
# 'unavailable' if any lane is unavailable, else 'none'; counts are SUMS. Pin, don't redesign. A non-list
# `hotwords` (e.g. a string) → hints None → kw omitted → the seed path proceeds → ack 'none'/0/0.

# GOTCHA #8 — MATRIX EDIT IS ROW-SELECTED BY TEXT, NOT BY A REMEMBERED RANGE. T2.S1 edits the store/CLI
# tables (L1-72 at HEAD) of the SAME file in parallel and its edits SHIFT line numbers (this file already moved
# once between research and planning: 'Recognition and delivery contract' was L54 then, L73 now). Edit ONLY
# these SIX rows, found by their text: 'bounded preferred terms on BOTH partial and final decoding' (L77), 'soft
# hints; coexist with editor seed + rolling context' (L78), 'profile terms prioritized under tight budget;
# omissions discoverable' (L79), 'hints unavailable → dictation + corrections keep working' (L80), 'vocabulary
# entries and editor seeds are not logged' (L91), and 'terms/seeds absent from logs and status metadata' (L102).
# Leave the `--instead-of` rows (L81-83, T3.S2) and
# every L1-72 row byte-identical. The L4 hunk-range guard (git diff -U0 … | '^@@' parsed per old line) proves it
# — a word grep cannot (a reworded T2.S1 row body would sail through).

# GOTCHA #9 — OWN-FIRST ORDER LIVES IN EffectiveVocabulary.hints (vocabulary.py — T2.S1 keeps it byte-identical).
# The wire-order test is a PIN expected green at HEAD; if RED, record it in the matrix as a store finding for
# T2.S1 — do NOT edit vocabulary.py (outside this task's allowed files).

# GOTCHA #10 — FULL PATHS + two timeouts: `timeout 300 .venv/bin/python -m pytest <files> -q` (bash-tool ≥ 360);
# tests/test_daemon.py: `timeout 500`, FAILED-NAME set-diff vs the G1 CPU addendum. The conftest heavy-import
# blocker stays in force — never import torch/ctranslate2/RealtimeSTT; no mic, no live socket, no systemd.
```

## Implementation Blueprint

### Data models and structure

No schema/config/API change. `_VocabSession`, `PromptInstallResult`, the `prime`/`prime_ack` payloads keep their fields. The only logic change is inside `set_prompt` (a conditional token fit).

### Implementation Tasks (ordered by dependencies — failing tests FIRST)

```yaml
Task 1: RED TESTS — executor level (APPEND to tests/test_prompt_engine.py under a banner "T11b hints — P1.M1.T3.S1")
  - test_hint_cap_bounds_hints_without_a_seed:
        ex = _warm_executor(_hw_warm_model()); tok = ex._model.tokenizer
        hints = [f"h{i:02d}" for i in range(40)]
        res = ex.install_initial_prompt(None, hotwords=hints)        # empty seed → full room min(96, budget)
        assert res.hotwords_state == "applied"
        assert len(prompt_engine._encode_ids(tok, " " + ex._hotwords)) <= prompt_engine._HINT_TOKEN_CAP
        assert res.hotwords_applied + res.hotwords_omitted == 40 and res.hotwords_omitted > 0   # the cap BIT
  - test_hints_never_clip_the_editor_seed:
        seed = "word " * 15                                        # ~50 tokens with the fake tokenizer → room > 0
        hints = [f"term{i}" for i in range(12)]                    # more hint tokens than room → the fit must drop some
        with_h = _warm_executor(_hw_warm_model()).install_initial_prompt(seed, hotwords=hints)
        ex0 = _warm_executor(_hw_warm_model()); without = ex0.install_initial_prompt(seed, hotwords=None)
        ex1 = _warm_executor(_hw_warm_model()); with_h = ex1.install_initial_prompt(seed, hotwords=hints)
        assert ex1.prompt == ex0.prompt and with_h.tokens == without.tokens      # the SEED is byte-identical
        assert 0 < with_h.hotwords_applied < 12 and with_h.hotwords_omitted == 12 - with_h.hotwords_applied  # non-vacuous fit
  - test_rolling_context_with_hints_stays_within_the_joint_budget:   # RED at HEAD — CRITICAL #1/#4
        ex = _warm_executor(_hw_warm_model()); tok = ex._model.tokenizer; budget = prompt_engine.prompt_token_budget(ex._model)
        ex.install_initial_prompt("short seed", hotwords=["alpha", "beta", "gamma", "delta"])
        hint_toks = len(prompt_engine._encode_ids(tok, " " + ex._hotwords))
        words = 1
        while True:                                                # grow the rolling text until it fits ALONE but not WITH hints
            text = "word " * words; alone = len(prompt_engine._encode_ids(tok, prompt_engine.trim_prompt(text)))
            if alone + hint_toks > budget: break
            words += 1
        assert alone <= budget                                     # precondition: fits without hints
        ex.set_prompt(text)
        p_toks = len(prompt_engine._encode_ids(tok, ex.prompt)) if ex.prompt else 0
        assert ex._hotwords == "alpha, beta, gamma, delta"          # hints intact (existing guarantee)
        assert p_toks + hint_toks <= budget, (p_toks, hint_toks, budget)   # JOINT bound — the fix makes this hold
  - test_rolling_fit_without_hints_is_unchanged:                   # control: CRITICAL #2
        ex = _warm_executor(_hw_warm_model()); text = "word " * 300
        ex.set_prompt(text); assert ex.prompt == prompt_engine.trim_prompt(text)   # byte-identical (WORD cap only)
  - test_rolling_fit_uses_the_install_tokenizer_lookup:              # the BUG-001 accessor regression — CAN fail
        class _HfOnlyModel:                                           # tokenizer ONLY as hf_tokenizer (the REAL 1.x shape)
            max_length = 448
            def __init__(self): self.hf_tokenizer = _FakeTokenizer(); self.calls = []
            def transcribe(self, audio, **kw):                        # VAR_KEYWORD → _supports_hotwords True; never called
                self.calls.append(kw); return iter([]), None
        model = _HfOnlyModel(); assert not hasattr(model, "tokenizer")
        ex = _warm_executor(model)
        ex.install_initial_prompt("short seed", hotwords=["alpha", "beta"])
        tok = prompt_engine.model_tokenizer(model); budget = prompt_engine.prompt_token_budget(model)
        hint = len(prompt_engine._encode_ids(tok, " " + ex._hotwords)); before = ex.prompt; words = 1
        while True:
            text = "word " * words; alone = len(prompt_engine._encode_ids(tok, prompt_engine.trim_prompt(text)))
            if alone + hint > budget: break
            words += 1
        ex.set_prompt(text)
        assert ex.prompt != before, "the update was DROPPED: sizing raised inside try → previous prompt kept"
        p = len(prompt_engine._encode_ids(tok, ex.prompt)); assert p + hint <= budget, (p, hint, budget)
        assert ex._hotwords == "alpha, beta"
        # Discrimination (probed on the suite fakes): HEAD → `!= before` passes, joint bound FAILS (RED). A
        # `.tokenizer`-only sketch is RED either way — WITHOUT the inner try the outer except drops the update
        # (`!= before` fails); WITH it, sizing raises and the fallback leaves the prompt un-fitted (joint bound
        # fails). Only the correct model_tokenizer() fit is GREEN on both.
  - RUN (expect exactly TWO reds at HEAD — the joint-bound test and the hf-tokenizer-lookup test): timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py -q -k "T11b or cap_bounds or never_clip or joint_budget or rolling_fit_without or install_tokenizer_lookup"

Task 2: THE FIX — voice_typing/prompt_engine.py, PromptedExecutor.set_prompt (the ONLY source edit)
  - In set_prompt, after `trimmed = trim_prompt(text) if text else None`, reserve hint room when hints are installed:
        if trimmed and self._hotwords:
            # T11b (P1.M1.T3.S1): hints carve out of the SAME window as the rolling prompt. The
            # install path fits hints against the SEED; the rolling path must give the hints their
            # room back or faster-whisper's get_prompt left-clips the prompt oldest-first, silently.
            # Same primitive as install (fit_initial_prompt: newest tokens, token-boundary-safe) and the SAME
            # tokenizer lookup (BUG-001 boundary): hf_tokenizer first, .tokenizer fallback — never .tokenizer directly.
            model = self._model
            budget = prompt_token_budget(model) if model is not None else None
            tok = model_tokenizer(model) if model is not None else None
            enc = getattr(tok, "encode", None)
            dec = getattr(tok, "decode", None)
            if budget and callable(enc) and callable(dec):
                hint_tokens = len(_encode_ids(tok, " " + self._hotwords))   # sized with the SAME tok the fit uses
                fitted = fit_initial_prompt(trimmed, encode=enc, decode=dec, budget=max(1, budget - hint_tokens))
                if fitted:                     # fit_initial_prompt returns "" on failure — never trade a prompt for ""
                    trimmed = fitted
        except Exception:                     # sizing/fit failed → KEEP the un-fitted trim_prompt(text): the update is
            pass                              # never dropped (the outer except would keep the PREVIOUS prompt instead)
        self._prompt = trimmed
    (keep the existing try/except + DEBUG word-count log; never log text; cold model → unchanged behavior)
  - Docstring: add "With §4.11 hints installed the rolling prompt is fitted to `budget − hint_tokens` newest tokens so prompt + hints stay within the model window (T11b joint bound); hint-free updates are byte-identical to trim_prompt."
  - DO NOT: touch _fit_hotwords, install_initial_prompt, _install_hotwords, the result fields, or the hint-free path.

Task 3: CHILD-LEVEL TESTS — APPEND to tests/test_recorder_host.py (mirror the harness of test_child_prime_dedupes_aliased_executors :1723)
  - test_child_prime_hotwords_aggregate_across_both_lanes: two DISTINCT fake executors under _prompt_targets, each
    reporting hotwords_state='applied', applied=2, omitted=1 for a ('prime', {token, generation, text, hotwords:
    ["a","b","c"]}) command → ack hotwords_state == "applied", hotwords_applied == 4, hotwords_omitted == 2, and each
    executor received kw {'hotwords': ["a","b","c"]} exactly once; the seed verdict is the existing lane rule.
  - test_child_prime_non_list_hotwords_degrades_to_none: hotwords="a,b" (a STRING) → hints None → each executor
    called WITHOUT the kwarg; ack hotwords_state == "none", applied 0, omitted 0; seed path unchanged. Also a list
    with a non-str member [“a”, 7] → filtered to ["a"].
  - Both: caplog at DEBUG for "voice_typing.recorder_host" — no hint text in any record.

Task 4: DAEMON-LEVEL TESTS — CREATE tests/test_daemon_vocab_hints.py (import doubles from tests/test_daemon_vocab.py)
  - test_unavailable_hotwords_keep_dictation_and_instead_of_corrections_working:   # CRITICAL #5
        st = VocabularyStore(vocabulary_mod.store_path()); st.add("hyprland"); st.add("hyprland", instead_of="Hyperland")
        host = _VocabFakeHost(hotwords_state="unavailable"); d = _daemon_with(host)
        assert d.start().ok and d._vocab.state == "unavailable"
        assert d._vocab.rules, "the store yielded the --instead-of rule"
        # the hand-off (daemon.py:3034/:3043) stores tuple(sess.rules) on the StreamingOutput while _vocab.rules is a
        # list — compare like-for-like (tuple != list would fail at HEAD for a harness reason, not a defect).
        assert tuple(getattr(d._stream, "correction_rules", ())) == tuple(d._vocab.rules)   # handed off regardless of state
        # (if this is empty on the lazy _daemon_with daemon, drive the hand-off the way tests/test_daemon_vocab_final.py
        #  does — test-only; NEVER edit daemon.py to make it pass. The typed-text assertion below is the primary observable.)
        d.on_final("I use Hyperland daily")                       # the heard spelling
        assert <typed text> == "I use hyprland daily "            # corrected exactly, with ZERO hotwords applied
        assert d.status_snapshot()["vocabulary_hints"]["state"] == "unavailable"
    (mirror tests/test_daemon_vocab_final.py's harness for the typed-text capture)
  - test_own_profile_hints_ride_before_inherited_on_the_wire:                      # pin — CRITICAL/#9
        st.add("in1"); st.add("in2"); st.add("own1", profile="linux"); st.use("linux")
        d.start(); assert host.prime_calls[-1][2]["hotwords"] == ["own1", "in1", "in2"]
  - test_hint_and_seed_markers_never_reach_status_replies_or_logs:                # CRITICAL #6
        st.add("TOPSECRET-HINT"); host = _VocabFakeHost(); d = _daemon_with(host)
        caplog.set_level(logging.DEBUG)                           # ROOT: every voice_typing.* logger
        assert d.start_with_seed("TOPSECRET-SEED").ok
        srv = ControlServer(d, socket_path=str(tmp_path / "ctl.sock")); srv.start()
        reply = <one JSON-line {"cmd":"status"} round trip>       # private socket; close + srv.stop() in finally
        blob = json.dumps(d.status_snapshot()) + json.dumps(d._vocab_status()) + json.dumps(reply)
        for marker in ("TOPSECRET-HINT", "TOPSECRET-SEED"):
            assert marker not in blob
            assert not any(marker in r.getMessage() for r in caplog.records)
        # daemon-emitted surface only: nothing the DAEMON logged during the arm carries either marker. (The
        # child→parent ack is covered by Task 3's caplog on voice_typing.recorder_host. NEVER assert on the
        # fake's own constructor args — _VocabFakeHost has no ack field; that cannot detect a daemon leak.)
        assert not any(m in r.getMessage() for r in caplog.records
                       if r.name.startswith("voice_typing.daemon")
                       for m in ("TOPSECRET-HINT", "TOPSECRET-SEED"))

Task 5: MATRIX — plan/010_8767744c76e2/architecture/t11_coverage_matrix.md — ONLY the six rows selected by TEXT (L77, L78, L79, L80, L91, L102 at HEAD; L81-83 and L1-72 untouched)
  - "soft hints; coexist with editor seed + rolling context" → `test_seed_plus_hints_never_exceed_the_prompt_budget;
    test_hints_never_clip_the_editor_seed; test_rolling_context_with_hints_stays_within_the_joint_budget (closed P1.M1.T3.S1)`
  - "profile terms prioritized under tight budget; omissions discoverable" → `test_hints_fit_drops_inherited_first_and_
    reports_omitted; test_hint_cap_bounds_hints_without_a_seed; test_own_profile_hints_ride_before_inherited_on_the_wire (closed P1.M1.T3.S1)`
  - "hints unavailable → dictation + corrections keep working" → `test_unavailable_model_omits_kwarg_and_dictation_continues;
    test_unavailable_hotwords_keep_dictation_and_instead_of_corrections_working (closed P1.M1.T3.S1)`
  - "bounded preferred terms on BOTH partial and final decoding" → add `test_child_prime_hotwords_aggregate_across_both_lanes`
  - "vocabulary entries and editor seeds are not logged" + the named-input row "terms/seeds absent from logs and status
    metadata" → `test_hint_text_never_reaches_logs_or_result_repr; test_hint_and_seed_markers_never_reach_status_replies_or_logs (closed P1.M1.T3.S1)`
  - Add a one-line "Defect closed in P1.M1.T3.S1" note: `set_prompt` now reserves hint room (joint overflow on the rolling path).

Task 6: VERIFY (L1–L4). If committing: "P1.M1.T3.S1: T11b hints — rolling-path joint-overflow fix in set_prompt; both-lane
  child aggregation, cap bound, seed-unclipped, unavailable+corrections, privacy sweep tests; matrix rows closed".
```

### Implementation Patterns & Key Details

```python
# PATTERN — the ONE fix (set_prompt), mirroring install's own primitive. Hint-free path untouched (CRITICAL #2).
trimmed = trim_prompt(text) if text else None
if trimmed and self._hotwords:
    try:                                                  # sizing must never drop the update
        model = self._model
        budget = prompt_token_budget(model) if model is not None else None
        tok = model_tokenizer(model) if model is not None else None   # hf_tokenizer FIRST, .tokenizer fallback (:523) — NEVER self._model.tokenizer
        enc = getattr(tok, "encode", None); dec = getattr(tok, "decode", None)
        if budget and callable(enc) and callable(dec):
            hint_tokens = len(_encode_ids(tok, " " + self._hotwords))
            fitted = fit_initial_prompt(trimmed, encode=enc, decode=dec, budget=max(1, budget - hint_tokens))
            if fitted:
                trimmed = fitted
    except Exception:
        pass                                              # keep the un-fitted trim_prompt(text)
self._prompt = trimmed

# INVARIANS ASSERTED: install: seed_tokens + hint_tokens <= budget (existing) ; rolling: prompt_tokens + hint_tokens
# <= budget (NEW) ; hint-free rolling: prompt == trim_prompt(text) (unchanged) ; _hotwords never altered by set_prompt.
```

### Integration Points

```yaml
DOWNSTREAM — P1.M1.T3.S2 (corrections path): consumes the SAME `d._vocab.rules -> stream.correction_rules` hand-off
  (daemon.py:3040-3043) — byte-identical here; the unavailable+corrections test is the seam T3.S2 builds on.
PARALLEL — P1.M1.T2.S1 (store/CLI): matrix L1-72 (the store/CLI tables) + tests/test_vocabulary_store.py; keeps
  EffectiveVocabulary.hints/.rules byte-identical. This task: ONLY the six text-selected rows (L77-80, L91, L102);
  no vocabulary.py/ctl.py edits.
UPSTREAM / UNCHANGED: _fit_hotwords, install_initial_prompt, _install_hotwords, PromptInstallResult fields, the prime/
  prime_ack payload shape, the child handler, _VocabSession, _vocab_status, the rules hand-off.
README: only if status wording changed (not expected) — the 'Hints and corrections' paragraph README.md:546-553.
```

## Validation Loop

> Full paths; two timeouts (inner `timeout 300`, bash-tool ≥ 360). pytest only. The conftest heavy-import blocker
> stays in force — no torch/CUDA/mic/live socket; the only socket is a private tmp_path ControlServer.

### Level 1: The edits landed (and only where intended)

```bash
cd /home/dustin/projects/voice-typing
grep -nE 'def test_(hint_cap_bounds|hints_never_clip|rolling_context_with_hints|rolling_fit_without|rolling_fit_uses_the_install)' tests/test_prompt_engine.py
grep -nE 'def test_child_prime_(hotwords_aggregate|non_list_hotwords)' tests/test_recorder_host.py
grep -nE 'def test_(unavailable_hotwords_keep|own_profile_hints_ride|hint_and_seed_markers)' tests/test_daemon_vocab_hints.py
grep -nE 'budget - hint_tokens|hint_tokens' voice_typing/prompt_engine.py | head -3      # the fix inside set_prompt
.venv/bin/python -m py_compile voice_typing/prompt_engine.py && echo "compiles"
git diff voice_typing/prompt_engine.py | grep -E '^-' | grep -vE '^---|^\-\s*$' | grep -vE 'self._prompt = trimmed|"""' || echo "L1 PASS: set_prompt edit is additive"
```

### Level 2: RED → GREEN + the surrounding suites

```bash
cd /home/dustin/projects/voice-typing
# (run BEFORE Task 2 to confirm exactly TWO reds — the joint-bound test and the hf-tokenizer-lookup test)
timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py -q -k "joint_budget or rolling_fit_without or cap_bounds or never_clip or install_tokenizer_lookup" 2>&1 | tail -3
# after the fix + all tests:
timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py tests/test_recorder_host.py tests/test_daemon_vocab_hints.py tests/test_daemon_vocab.py tests/test_context_prompt_refresh.py -q 2>&1 | tail -3
# Expected: all green (60 + appended; recorder_host appended; 3 new daemon tests; existing vocab/context suites intact).
```

### Level 3: The behavioral proof (hermetic inline — the research probe, post-fix)

```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python - <<'PY'
import sys; sys.path.insert(0, "tests"); import test_prompt_engine as t
from voice_typing import prompt_engine
ex = t._warm_executor(t._hw_warm_model()); tok = ex._model.tokenizer; budget = prompt_engine.prompt_token_budget(ex._model)
ex.install_initial_prompt("short seed", hotwords=["alpha","beta","gamma","delta"])
hint = len(prompt_engine._encode_ids(tok, " " + ex._hotwords))
words = 1
while True:
    text = "word " * words; alone = len(prompt_engine._encode_ids(tok, prompt_engine.trim_prompt(text)))
    if alone + hint > budget: break
    words += 1
ex.set_prompt(text); p = len(prompt_engine._encode_ids(tok, ex.prompt)) if ex.prompt else 0
assert ex._hotwords == "alpha, beta, gamma, delta" and p + hint <= budget, (p, hint, budget)
ex2 = t._warm_executor(t._hw_warm_model()); ex2.set_prompt("word " * 300); assert ex2.prompt == prompt_engine.trim_prompt("word " * 300)
print(f"L3 PASS: rolling joint bound holds ({p}+{hint}<={budget}); hint-free path unchanged")
PY
```

### Level 4: No daemon regression + scope guards

```bash
cd /home/dustin/projects/voice-typing
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no 2>&1 | grep '^FAILED' | sed 's/FAILED //;s/ - .*//' | sort > /tmp/vt_d.txt
# diff vs the G1 CPU-addendum names — NO new names; rm /tmp/vt_d.txt
git diff --name-only    # ⊆ {voice_typing/prompt_engine.py, tests/test_prompt_engine.py, tests/test_recorder_host.py, tests/test_daemon_vocab_hints.py, plan/.../t11_coverage_matrix.md}
git diff --exit-code -- voice_typing/daemon.py voice_typing/recorder_host.py voice_typing/vocabulary.py voice_typing/ctl.py && echo "L4 PASS: daemon/child/store/cli untouched" || echo "L4 CHECK: a forced fix — record it in the matrix"
# HUNK-RANGE GUARD — parses every `git diff -U0` hunk's OLD-side line span and requires EACH old line to be an
# owned row (re-located by TEXT, because T2.S1 shifts numbers). A word grep cannot do this: a reworded T2.S1
# row body would pass it. T2.S1's own uncommitted store/CLI hunks (old line < the contract header) are
# reported as notes, not failures — they are not this task's edits.
M=plan/010_8767744c76e2/architecture/t11_coverage_matrix.md
owned=" $(grep -nE 'bounded preferred terms on BOTH|soft hints; coexist with editor seed|profile terms prioritized under tight budget|hints unavailable → dictation \+ corrections|vocabulary entries and editor seeds are not logged|terms/seeds absent from logs and status metadata' "$M" | cut -d: -f1 | sort -n | tr '\n' ' ')"
hdr=$(grep -n '^## Recognition and delivery contract' "$M" | cut -d: -f1)
echo "owned rows (by text):$owned | contract header at L$hdr"
git diff -U0 "$M" | awk -v owned="$owned" -v hdr="$hdr" '
  /^@@/ { s=$2; sub(/^-/,"",s); split(s,r,","); a=r[1]+0; n=(r[2]==""?1:r[2]+0);
          for (i=0;i<n;i++){ l=a+i;
            if (index(owned, " " l " ")>0) continue;
            if (l<hdr) { print "note: old line " l " is a T2.S1 store/CLI row (parallel, uncommitted) — not this task\047s edit"; continue }
            print "L4 FAIL: old line " l " changed but is NOT an owned row (--instead-of / T11c / header)"; fail=1 } }
  END { if (!fail) print "L4 PASS: every this-task matrix hunk is inside the owned rows (L1-72 and L81-83 untouched)"; exit fail }'
grep -rnE 'import torch|import ctranslate2|from RealtimeSTT' tests/test_daemon_vocab_hints.py || echo "L4 PASS: hermetic (no heavy imports)"
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: the 4 executor tests, 2 child tests, 3 daemon tests exist; `set_prompt` reserves hint room; compiles; additive.
- [ ] L2: exactly one RED before the fix (joint bound); all five suites green after.
- [ ] L3: inline proof — rolling prompt + hints ≤ budget; hint-free rolling byte-identical.
- [ ] L4: `test_daemon.py` names unchanged; diff ⊆ the five paths; matrix edit confined to T11b rows; hermetic.

### Feature Validation
- [ ] (1) Both lanes: executor-level pinned + child two-lane SUM aggregation asserted; non-list → none.
- [ ] (2) Own-first + omitted COUNT: pinned + cap bound + own-before-inherited wire order.
- [ ] (3) Unavailable: dictation continues (pinned) AND `--instead-of` corrections land end-to-end with zero hotwords.
- [ ] (4) Seed never clipped by hints; rolling context + hints within the joint budget (the reproduced defect fixed).
- [ ] (5) Markers absent from logs (root, DEBUG), status snapshot, `_vocab_status`, and a real `status` reply; acks count-only.

### Code Quality / Scope Validation
- [ ] Fix confined to `set_prompt` and a no-op without hints; `_fit_hotwords`/install/result fields/payloads untouched.
- [ ] `rules` hand-off byte-identical (T3.S2's input); no vocabulary.py/ctl.py/adapter edits; matrix L1-72 and L81-83 untouched (hunk-range guard).
- [ ] Failing-test-first honored; no existing test weakened; new daemon tests in a NEW file (disjoint from T2.S1).

### Documentation & Deployment
- [ ] Matrix T11b hint rows name the tests with a closure note; `set_prompt` docstring states the joint bound; README only if status wording changed (not expected).

---

## Anti-Patterns to Avoid

- ❌ Don't "fix" the joint overflow in `_fit_hotwords` or by capping hints lower — the install path is correct; the rolling path is the gap. Fix `set_prompt`. (CRITICAL #1.)
- ❌ Don't shrink the rolling prompt when NO hints are installed — the hint-free path must stay byte-identical (assert it). (CRITICAL #2.)
- ❌ Don't build the seed-unclipped test with a ≥ 96-token seed (zero hint room by design → vacuous) or size fixtures in words (~3.3 tokens/word in the fake). (CRITICAL #3/#4.)
- ❌ Don't test "unavailable keeps corrections" at the executor level — rules are daemon-side; go through `on_final`. (CRITICAL #5.)
- ❌ Don't scope `caplog` to one logger — the sweep must cover every `voice_typing.*` logger at DEBUG plus a real status reply. (CRITICAL #6.)
- ❌ Don't redesign the child's applied/unavailable aggregation or the non-list degradation — pin existing behavior. (GOTCHA #7.)
- ❌ Don't edit T2.S1's matrix rows (L1-72) or the `--instead-of` rows (L81-83), and don't select rows by a remembered line number — select by text (the file shifts under parallel edits). No `vocabulary.py`, `ctl.py`, adapter, or existing-test edits. (GOTCHAS #8/#9.)
- ❌ Don't assert privacy on the test fake's own constructor args (e.g. a nonexistent `last_ack_fields`) — assert on what the DAEMON emits (caplog records from `voice_typing.daemon`, status snapshot, the real `status` reply); a tautology cannot fail.
- ❌ Don't import torch/ctranslate2/RealtimeSTT, open a mic, or touch the live socket/service; don't run pytest without both timeouts; don't invent ruff/mypy gates. (GOTCHA #10.)

---

## Confidence Score

**9/10** for one-pass implementation success. The gap set is derived from the matrix's own `?` rows and confirmed by reading every existing assertion; the one real defect (rolling-path joint overflow) is **reproduced with numbers** (1025 vs 223) and its fix is a contained, pattern-reusing change with a discriminating RED test and a no-op control; the doubles to reuse are named with files and line numbers; the parallel sibling's files are verified disjoint (same matrix file, different line ranges). The −1 reflects that the child-level and daemon-level test bodies must be fitted to harnesses (`test_child_prime_dedupes_aliased_executors`, `test_daemon_vocab_final`) whose exact helper signatures the implementer should mirror rather than transcribe — the L2 five-suite gate and the "exactly one RED" check catch any mismatch immediately. No torch, CUDA, mic, live socket, or systemd anywhere.

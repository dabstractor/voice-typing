# PRP — P1.M2.T1.S1: Add the corrections-enabled alias arm and round-agnostic output defaults (T11c harness)

## Goal

**Feature Goal**: Extend `tools/asr-lab/t11c_replay.py` so it can produce the COMPLETE T11c record. (1) A third arm **`"alias"`**: the SAME pinned 12-utterance set decoded with a profile whose recurring domain term carries an `--instead-of` alias (hints ON **and** corrections enabled — `correct(final, rules, right_closed=True)`, the daemon's own final-acceptance correction), reporting per utterance whether the final spells the configured term EXACTLY (configured casing) and how often the raw heard variant appeared in the hints-on/corrections-off arm. (2) **Round-agnostic output defaults**: `--out` defaults under the gitignored `tools/asr-lab/results/` (today it points at the PRIOR round's plan directory — a default run would misfile this round's record); a committed copy only via explicit `--out`/`--copy-to`. Exit-code contract (0/1/2/3), the bounded RAM-backed scratch, the heavy-import law and the rule that deterministic replacements NEVER count as recognition improvement are all preserved — structurally, the alias arm never reaches `verdict()` or term-recall.

**Deliverable** (3 files, TDD):
1. `tests/test_t11c_replay.py` — additive pure-helper + CLI cases (never torch).
2. `tools/asr-lab/t11c_replay.py` — the alias arm (`ArmResult.arm` gains `"alias"`; a separate hint+alias profile store; `--alias TERM:HEARD`, default `hyprland:Hyperland`; a pure `alias_rows()` helper + `AliasSummary` + record section; dry-run table column), new `--out`/`--copy-to` defaults, docstring.
3. `tools/asr-lab/README.md` :20-21 and :40 — the third arm + the new default output path (Mode A).

**Success Definition**:
- (a) `build_profile(scratch, terms, alias=("hyprland", "Hyperland"))` → hints == terms AND exactly one rule mapping the heard variant → the term; the existing no-alias call still yields `rules == []` (the hint-only profile stays rule-free — `test_profile_has_terms_and_no_rules` green, unedited).
- (b) `alias_rows(utts, on_results, alias_results, "hyprland", "Hyperland")` → per-utterance `exact` is CASE-SENSITIVE (`"Hyprland"` → False, `"hyprland"` → True); `heard_in_on` == the heard-variant count in the ON final (0 when absent).
- (c) `verdict()`'s signature and output are untouched by alias data (its parameter list has no alias argument — pinned).
- (d) Default `--out` resolves under `tools/asr-lab/results/` with NO `plan/` path component; default `--copy-to` is `None`; `--help` shows both.
- (e) `--dry-run` (subprocess, EMPTY PATH) prints the alias arm and the new default path and still imports nothing heavy (`"HEAVY-LEAK: []"`); a forced NOT RUN record carries the alias section as not-run.
- (f) `timeout 300 .venv/bin/python -m pytest tests/test_t11c_replay.py -q` → 0 failed (baseline 7 passed + new); only the 3 files changed.

## User Persona

**Target User**: the maintainer producing the T11c evidence for PRD acceptance #15, and downstream P1.M2.T2.S1 (the GPU-gated run) / P1.M2.T3.S1 (the claim gate). **Use Case**: run the harness on an idle GPU → `tools/asr-lab/results/t11c/t11c_results.md` holds off vs on (term accuracy, unwanted substitutions, partial/final latency) AND the alias confirmation table; commit a copy only by passing `--copy-to` explicitly. **Pain Points Addressed**: today the harness cannot confirm "a recurring alias yields the exact final spelling with corrections enabled" on real speech (T11b uses a fake decoder), and its defaults write into the previous round's plan directories.

## Why

- **PRD T11c requires it**: "Confirm a recurring alias yields the exact final spelling with corrections enabled." The harness docstring scopes corrections out, and neither the hint-only real-speech harness nor T11b (fake decoder) covers that on real speech — the acceptance-#15 claim cannot be evidenced without this arm.
- **Round-agnostic defaults prevent misfiling**: `--out`/`--copy-to` hardcode `plan/009_…/bugfix/003_60b4123602a1/…`; a default run this round would write into the old round's tree. `tools/asr-lab/results/` is already gitignored (`.gitignore:33`).
- **The evidence rule is structural**: deterministic replacements must never be counted as recognition improvement — so the alias arm is reported separately and `verdict()` (off/on-only signature) is left alone.

## What

A third replay arm reported in its own record section + new output defaults + README alignment. No daemon/vocabulary code changes; no GPU work in this subtask (the run is P1.M2.T2.S1).

### Success Criteria

- [ ] `--alias TERM:HEARD` (default `hyprland:Hyperland`); a separate alias profile (hints + the one `instead_of` rule) in its own scratch XDG dir; the hint-only profile unchanged (`rules == []`).
- [ ] Alias arm decodes the same utterance set with hints ON and applies `correct(final, rules, right_closed=True)`; rows report `final`, `exact` (case-sensitive configured spelling), `heard_in_on`.
- [ ] `verdict()`/term-recall untouched by alias data; the record's alias section states replacements are not recognition evidence.
- [ ] Defaults: `--out` → `tools/asr-lab/results/t11c/`; `--copy-to` → None; docstring + README updated; exit codes/scratch/dry-run/heavy-import law preserved.
- [ ] Hermetic suite green (7 + new); only the 3 files changed.

## All Needed Context

### Context Completeness Check

_Pass_. The harness's arm model, lane functions, profile builder (and its pinned no-rules assertion), verdict signature, exit/scratch/dry-run contracts, the old default paths, the vocabulary API (`add(term, instead_of=None, profile=…)`, `compile_rules`, `correct(text, rules, *, right_closed)`), the hermetic test patterns (subprocess + runpy + empty PATH + `"HEAVY-LEAK: []"`), the README lines, and the baseline (7 passed) are all verified below + in the research note.

### Documentation & References

```yaml
- docfile: plan/010_8767744c76e2/P1M2T1S1/research/t11c_alias_arm.md
  why: "§1 verified facts with line anchors; §2 the design (separate alias store, correct() at final acceptance,
        alias_rows, structural evidence rule, new defaults); §3 invariants; §4 tests; §5 scope."
- file: tools/asr-lab/t11c_replay.py
  why: "ArmResult.arm :139-140 ('off' | 'on'); run_paced_lane :541 (arm = 'on' if hints else 'off';
        executor.install_initial_prompt(None, hotwords=...)); run_final_lane :602; build_profile :307 (XDG store
        under scratch; PROHIBITION comment; asserts on.rules == []); verdict :239 (off/on-only signature);
        CategoryStats :149; count_ngram/norm_tokens :172/:162; --out/--copy-to defaults in the docstring :18-23
        (plan/009_… paths); --dry-run :40; exit codes :46-47; scratch mkdtemp :38."
  critical: "Do NOT add instead_of to the HINT-ONLY profile (test_profile_has_terms_and_no_rules pins rules == []).
             Build the alias profile in a SEPARATE store dir (scratch/xdg-alias). Do NOT change verdict()'s signature."
- file: voice_typing/vocabulary.py
  why: "VocabularyStore.add(self, term, instead_of=None, profile='default') :423; compile_rules(entries, *, …) :195;
        correct(text, rules, *, right_closed) :562 — the daemon's final-acceptance correction (right_closed=True
        on finals). Use these; do not reimplement matching."
- file: tests/test_t11c_replay.py
  why: "harness fixture :34 (imports the module as 't11c_under_test'); test_module_import_is_light :51
        (_HEAVY_ROOTS); --help :69; forced NOT RUN :80 (--scratch-root/--out tmp_path); --dry-run :100 (runpy
        wrapper, EMPTY PATH, asserts 'HEAVY-LEAK: []' :123); test_profile_has_terms_and_no_rules :138;
        test_metrics :148; test_verdict_rules :181. Mirror these; never import torch."
  gotcha: "Correctness note for the test: check the module's actual --copy-to handling — if it treats None
           differently from an absent flag, assert the parsed default (None) rather than a printed string."
- file: tools/asr-lab/README.md
  why: ":20-21 the t11c bullet ('hotword hints off vs on with corrections disabled; writes t11c_results.md …');
        :40 'timeout 600 ../../.venv/bin/python t11c_replay.py   # T11c evidence (exit 3 = NOT RUN)'."
- file: PRD.md  # §6 T11c (incl. 'Confirm a recurring alias yields the exact final spelling with corrections
  #  enabled') and §4.11 (the canonical example `voicectl vocab add hyprland --instead-of Hyperland`)
- file: .gitignore  # :33 tools/asr-lab/results/ — the round-agnostic default is gitignored
- docfile: plan/010_8767744c76e2/P1M1T4S1/PRP.md  # parallel: integrations/pi + integrations/neovim + shared fixture — zero overlap
```

### Known Gotchas

```python
# CRITICAL #1 — TWO PROFILES, TWO STORE DIRS. The off/on profile stays HINT-ONLY (its rules == [] is pinned).
#   The alias profile is a second XDG store under the SAME bounded scratch (scratch/xdg-alias): every term
#   added as a hint, plus st.add(TERM, instead_of=HEARD, profile="t11c-alias") for the recurring term.
# CRITICAL #2 — CORRECT WITH THE DAEMON'S FUNCTION, NOT A REIMPLEMENTATION: correct(final, rules, right_closed=True)
#   from voice_typing.vocabulary (the P1.M1.T3.S2 final-acceptance contract). Never count the replacement as
#   recognition: the alias arm is a SEPARATE table + AliasSummary; verdict() and CategoryStats see off/on only.
# CRITICAL #3 — "EXACT" IS CASE-SENSITIVE. PRD: "exact final spelling … configured casing" — `term in final`
#   with the configured spelling ("hyprland"); "Hyprland" is NOT exact. heard_in_on counts the HEARD spelling in
#   the ON-arm final via count_ngram(norm_tokens(...)) (case-insensitive), 0 when absent.
# CRITICAL #4 — KEEP EVERY EXIT/SCRATCH/DRY-RUN CONTRACT: 0 RUN / 1 failure / 2 usage / 3 NOT RUN; ONE mkdtemp
#   scratch (RAM-backed /tmp, <= ~5 MB, finally + atexit); --dry-run bypasses the VRAM preflight and must import
#   nothing heavy; NOT RUN writes the same record with the alias section marked not-run (never fabricated rows).
# CRITICAL #5 — NEW DEFAULTS ARE ROUND-AGNOSTIC: --out default = tools/asr-lab/results/t11c (gitignored);
#   --copy-to default = None (no copy unless explicit). A .md --out path is still the record FILE. Nothing under
#   plan/ is written by default.
# GOTCHA #6 — Do NOT run the real harness in this subtask (GPU-gated; P1.M2.T2.S1). Tests run it only via
#   --help / --dry-run / forced-NOT-RUN subprocesses with an EMPTY PATH where needed. Full paths + functional
#   `timeout` (AGENTS.md). pytest>=9.1.1; no ruff/mypy.
```

## Implementation Blueprint

### Data models and structure

Additive dataclasses (same style as `ArmResult`/`CategoryStats`):

```python
ArmResult.arm: str            # "off" | "on" | "alias"   (gains the third value)
class AliasRow:               # one domain utterance x (on arm, alias arm)
    uid: str; category: str
    on_final: str             # hints ON, corrections OFF
    alias_final: str          # hints ON + correct(final, rules, right_closed=True)
    exact: bool               # TERM in alias_final, CASE-SENSITIVE (configured spelling)
    heard_in_on: int          # count_ngram(norm_tokens(on_final), norm_tokens(HEARD))
class AliasSummary: term: str; heard: str; domain_utts: int; exact: int; heard_total_on: int
```

### Implementation Tasks (ordered — TDD)

```yaml
Task 1: ADD failing tests FIRST (RED) — tests/test_t11c_replay.py (append; reuse the `harness` fixture)
  - (a) test_alias_profile_adds_exactly_one_rule: `h.build_profile(scratch, ("hyprland", "kitty"),
      alias=("hyprland", "Hyperland"))` -> hints == list(terms), `len(rules) == 1`, and
      `h.vocabulary.correct("I use Hyperland daily", rules, right_closed=True) == "I use hyprland daily"`
      (import `correct` from voice_typing.vocabulary — stdlib-only). The no-alias call still returns rules == [].
  - (b) test_alias_rows_exact_is_case_sensitive_and_heard_counted: build 3 fake domain Utterances + on/alias
      ArmResults: alias_final "hyprland rocks" -> exact True, heard_in_on 1 (on_final "Hyperland rocks");
      alias_final "Hyprland rocks" -> exact False; on_final with no heard variant -> heard_in_on 0;
      non-domain utterances are excluded from the rows.
  - (c) test_verdict_signature_has_no_alias_argument: `inspect.signature(h.verdict).parameters` has exactly
      (rec_off, rec_on, subs_off, subs_on, lag_off, lag_on); calling it with only off/on numbers works.
  - (d) test_default_out_is_round_agnostic_and_copy_to_none: the module's parsed defaults (expose
      DEFAULT_OUT / DEFAULT_COPY_TO constants, or parse `[]` via the real parser) -> DEFAULT_OUT ends with
      "tools/asr-lab/results/t11c", contains no "plan" component, and `"tools/asr-lab/results/" in
      .gitignore`; DEFAULT_COPY_TO is None.
  - (e) test_help_documents_alias_and_defaults: `--help` (subprocess) contains "--alias", "hyprland:Hyperland",
      "tools/asr-lab/results/", and no "plan/009".
  - (f) test_dry_run_table_includes_alias_arm: extend the existing runpy/EMPTY-PATH dry-run case (or add a
      sibling) -> stdout contains the alias arm marker (e.g. "alias" and "hyprland <- Hyperland") and the new
      default out path, and still `"HEAVY-LEAK: []"`.
  - (g) test_forced_not_run_record_has_alias_section: the existing forced-NOT-RUN case's record contains the
      alias section header with a not-run marker.
  - RUN (RED): `timeout 300 .venv/bin/python -m pytest tests/test_t11c_replay.py -q --tb=no -k "alias or
    round_agnostic or help_documents or includes_alias or has_alias_section"` -> the new cases FAIL.

Task 2: EDIT tools/asr-lab/t11c_replay.py (GREEN)
  - 2a Constants + docstring: `DEFAULT_OUT = REPO_ROOT / "tools/asr-lab/results/t11c"`, `DEFAULT_COPY_TO = None`;
      argparse defaults follow; rewrite the docstring's --out/--copy-to lines and the "corrections are out of
      scope" sentence (Mode A): the OFF/ON arms stay correction-free; the ALIAS arm confirms the configured
      spelling with corrections enabled; replacements are never recognition evidence.
  - 2b `--alias TERM:HEARD` (default "hyprland:Hyperland"; malformed -> usage error exit 2). `build_profile(scratch,
      terms, alias=None)`: when alias is given, build the SECOND profile in `scratch / "xdg-alias"` — every term
      `st.add(term, profile="t11c-alias")` plus `st.add(TERM, instead_of=HEARD, profile="t11c-alias")`; return its
      hints + `compile_rules(...)` rules (use the store's effective-vocabulary API the same way the daemon does).
      The no-alias path is byte-identical (rules == [] assertion stays).
  - 2c The arm: after the ON pass, run the SAME utterances with the alias hints (reuse the ON lane code path) and
      `final = correct(raw_final, alias_rules, right_closed=True)` -> `ArmResult(arm="alias", ...)`. ArmResult.arm's
      comment gains "alias". Lanes keep `--lane` semantics (final and/or paced; partial correction with
      right_closed=False is optional and NOT reported as exact — finals only).
  - 2d Pure helper `alias_rows(utts, on_results, alias_results, term, heard) -> list[AliasRow]` (domain utterances
      only) + `AliasSummary`; `exact = term in alias_final` (case-sensitive); `heard_in_on = count_ngram(...)`.
      `verdict()` / CategoryStats untouched.
  - 2e Record: a new "Alias confirmation (corrections enabled)" section — a table of rows + the summary + the
      sentence "Deterministic replacements are not evidence that recognition improved; see the OFF/ON sections
      for that." On NOT RUN the section is present and marked not-run. `--dry-run` prints the arm in its table.
  - DO NOT: change exit codes, the scratch lifecycle, the preflight, the heavy-import law, verdict(), or the
      hint-only profile; run the real harness here.

Task 3: EDIT tools/asr-lab/README.md :20-21 and :40 (Mode A)
  - :20-21 bullet -> "…hints off vs on with corrections disabled, PLUS a corrections-enabled alias arm that
      confirms the configured spelling (`--alias TERM:HEARD`, default hyprland:Hyperland); writes
      `tools/asr-lab/results/t11c/t11c_results.md` by default (NOT RUN + reason when the GPU is busy); a
      committed copy only via an explicit --out/--copy-to".
  - :40 -> keep the `timeout 600` example; append "# default record: tools/asr-lab/results/t11c/ (gitignored)".

Task 4: VALIDATE.
  - `timeout 300 .venv/bin/python -m pytest tests/test_t11c_replay.py -q` -> 0 failed (7 + new).
  - `timeout 120 .venv/bin/python tools/asr-lab/t11c_replay.py --dry-run --scratch-root "$(mktemp -d)" --out "$(mktemp -d)"`
      -> prints the table incl. the alias arm; exit 0; the scratch dir is removed.
  - `git status --short` -> ONLY tools/asr-lab/t11c_replay.py, tests/test_t11c_replay.py, tools/asr-lab/README.md.
  - Message if committed: "P1.M2.T1.S1: T11c corrections-enabled alias arm (--alias TERM:HEARD) + round-agnostic
    output defaults (tools/asr-lab/results/t11c; no default copy)".
```

### Implementation Patterns & Key Details

```python
# PATTERN — the alias arm = hints ON + the daemon's own final-acceptance correction; reported SEPARATELY.
alias_hints, alias_rules = build_profile(scratch, terms, alias=("hyprland", "Hyperland"))  # second store dir
raw = run_final_lane(executor, utt, alias_hints, ...)          # same lane code as the ON arm
final = correct(raw.final, alias_rules, right_closed=True)      # voice_typing.vocabulary — never a reimplementation
row = AliasRow(uid=utt.uid, category=utt.category, on_final=on.final, alias_final=final,
               exact=("hyprland" in final),                     # CASE-SENSITIVE configured spelling
               heard_in_on=count_ngram(norm_tokens(on.final), norm_tokens("Hyperland")))
verdict(rec_off, rec_on, subs_off, subs_on, lag_off, lag_on)     # UNCHANGED — alias data never enters
# Defaults: DEFAULT_OUT = REPO_ROOT / "tools/asr-lab/results/t11c"  (gitignored); DEFAULT_COPY_TO = None
```

### Integration Points

```yaml
UPSTREAM CONSUMED (unchanged): voice_typing/vocabulary.py (VocabularyStore.add, compile_rules, correct);
  PromptedExecutor + AudioToTextRecorder wiring (the real decode path).
DOWNSTREAM — consumers of this OUTPUT: P1.M2.T2.S1 (the GPU-gated T11c run: A/B + alias arm -> the record);
  P1.M2.T3.S1 (applies the acceptance-#15 claim gate to the recorded evidence, incl. the alias confirmation).
UNCHANGED: voice_typing/*, integrations/*, exit codes, scratch lifecycle, preflight, verdict(), the hint-only profile.
PARALLEL — P1.M1.T4.S1: integrations/pi + integrations/neovim + shared fixture — zero overlap.
```

## Validation Loop

> Full paths + functional `timeout` on every command (AGENTS.md). Hermetic — the real harness is NOT run here
> (GPU-gated; P1.M2.T2.S1). The pipeline declares no checks of its own; this loop is the gate.

```bash
cd /home/dustin/projects/voice-typing
# RED first (Task 1), then GREEN after Task 2:
timeout 300 .venv/bin/python -m pytest tests/test_t11c_replay.py -q -k "alias or round_agnostic or help_documents or includes_alias or has_alias_section"
timeout 300 .venv/bin/python -m pytest tests/test_t11c_replay.py -q            # 0 failed (baseline 7 passed + new)
# Real-script smoke that needs no GPU: dry-run bypasses the preflight and must stay light.
T=$(mktemp -d); O=$(mktemp -d)
timeout 120 env PATH=/nonexistent .venv/bin/python tools/asr-lab/t11c_replay.py --dry-run --scratch-root "$T" --out "$O" | grep -E "alias|hyprland|results/t11c"
ls "$T"   # scratch removed (empty); rm -rf "$T" "$O"
timeout 60 .venv/bin/python tools/asr-lab/t11c_replay.py --help | grep -E "\-\-alias|hyprland:Hyperland|asr-lab/results" && ! timeout 60 .venv/bin/python tools/asr-lab/t11c_replay.py --help | grep -q "plan/009"
git status --short   # ONLY t11c_replay.py, tests/test_t11c_replay.py, tools/asr-lab/README.md
```

## Final Validation Checklist

### Technical Validation
- [ ] Alias profile: hints == terms, exactly one rule heard→term; the hint-only profile still `rules == []`.
- [ ] `alias_rows`: case-sensitive `exact`; `heard_in_on` counted on the ON final; non-domain utterances excluded.
- [ ] `verdict()` signature unchanged (off/on only); alias data never feeds term-recall or the verdict.
- [ ] Defaults: `--out` → `tools/asr-lab/results/t11c` (no `plan/` component; gitignored), `--copy-to` → None; `--help` documents them.
- [ ] `--dry-run` (EMPTY PATH) prints the alias arm + new default, imports nothing heavy; forced NOT RUN record has the alias section.
- [ ] Exit codes 0/1/2/3, bounded scratch removal, preflight behavior unchanged; suite green (7 + new); only 3 files changed.

### Feature Validation
- [ ] The harness can now produce the complete T11c record (off vs on term accuracy/substitutions/latency + alias confirmation) — the alias section states replacements are not recognition evidence.
- [ ] No default write under `plan/`; a committed record requires an explicit `--out`/`--copy-to`.

### Code Quality Validation
- [ ] Uses `voice_typing.vocabulary` (`add(instead_of=…)`, `compile_rules`, `correct`) — no reimplementation.
- [ ] Mirrors the existing dataclass/helper/record style; README + docstring truthful (Mode A).
- [ ] Hermetic tests; full paths + `timeout`; no ruff/mypy; no torch import in tests.

---

## Anti-Patterns to Avoid

- ❌ Don't add `instead_of` to the hint-only profile or change its `rules == []` assertion — build the alias profile in a separate store dir.
- ❌ Don't fold alias results into `verdict()`/term-recall or present the replacement as recognition improvement.
- ❌ Don't implement alias matching by hand — call `correct()` (the daemon's final-acceptance correction, `right_closed=True`).
- ❌ Don't make `exact` case-insensitive (the PRD says configured casing) or count the heard variant in the ALIAS final (count it in the ON final).
- ❌ Don't leave a `plan/…` default in `--out`/`--copy-to`, change exit codes, grow/unbind the scratch, or break the dry-run preflight bypass / heavy-import law.
- ❌ Don't run the real harness in this subtask (GPU work is P1.M2.T2.S1); don't import torch in tests; no pytest without `timeout`; no bare python/pytest (zsh aliases); no ruff/mypy.

---

## Confidence Score

**9/10** — the harness's arm model, profile builder (and its pinned no-rules assertion), verdict signature, exit/scratch/dry-run contracts, old default paths, the vocabulary API, the hermetic test patterns and the baseline (7 passed) are all verified with line anchors; the design keeps the evidence rule structural. The −1: the exact shape of the store's effective-vocabulary call used to obtain compiled rules (vs. `compile_rules` directly) is a one-line lookup at implementation time — the PRP names both and the alias-profile test pins the resulting rule regardless.

# Research: T11c corrections-enabled alias arm + round-agnostic output defaults (P1.M2.T1.S1)

## 1. Verified facts (HEAD; hermetic baseline `tests/test_t11c_replay.py` = 7 passed)

- `tools/asr-lab/t11c_replay.py`: two arms only — `ArmResult.arm: "off" | "on"` (:139-140);
  `run_paced_lane` :541 (`arm = "on" if hints else "off"`; hints switched per utterance via
  `executor.install_initial_prompt(None, hotwords=...)`), `run_final_lane` :602. `build_profile(scratch,
  terms)` :307 writes a HINT-ONLY profile into an XDG store under the scratch dir with a PROHIBITION
  comment ("NEVER a correction kwarg") and asserts `on.rules == []` — pinned by
  `test_profile_has_terms_and_no_rules` (:138). `verdict(rec_off, rec_on, subs_off, subs_on, lag_off,
  lag_on)` :239 takes ONLY off/on numbers. Exit contract 0 RUN / 1 failure / 2 usage / 3 NOT RUN;
  ONE bounded `mkdtemp(prefix="t11c-")` scratch (finally + atexit); `--dry-run` prints the utterance
  table and bypasses the VRAM preflight; `--out` default = `plan/009_…/bugfix/003_60b4123602a1/P1M4T6S1`,
  `--copy-to` default = `…/architecture` (the PRIOR round — a default run would misfile this round's
  record). Docstring scopes corrections OUT; PRD T11c requires the alias confirmation.
- `voice_typing/vocabulary.py`: `VocabularyStore.add(self, term, instead_of=None, profile="default")`
  (:423), `compile_rules(entries, *, …)` (:195), `correct(text, rules, *, right_closed)` (:562),
  `Rule` (:91), `EffectiveVocabulary(hints, rules, …)` (:109).
- `tests/test_t11c_replay.py`: NO torch; `harness` fixture imports the module as `t11c_under_test`
  (:34); `test_module_import_is_light` (:51, the BUG-006 heavy-import law — `_HEAVY_ROOTS`), CLI cases
  run the script in a bounded SUBPROCESS (`--help` :69; forced NOT RUN :80; `--dry-run` via a runpy
  wrapper with an EMPTY PATH :100, asserting `"HEAVY-LEAK: []"` :123); pure-helper cases `test_metrics`
  (:148), `test_verdict_rules` (:181).
- `tools/asr-lab/results/` IS gitignored (`.gitignore:33`) → a safe round-agnostic default.
- `tools/asr-lab/README.md` :20-21 (the t11c bullet: "hints off vs on with corrections disabled") and
  :40 (`timeout 600 … t11c_replay.py   # T11c evidence (exit 3 = NOT RUN)`).
- Parallel P1.M1.T4.S1 is confined to `integrations/pi`, `integrations/neovim`, and the shared fixture —
  zero overlap.

## 2. Design

**Third arm `"alias"`** — SAME utterance set, a SECOND profile in its own XDG store dir under the same
scratch (`scratch/xdg-alias`): every term added as a hint AND the recurring domain term carries the
alias (`st.add(term, instead_of=HEARD, profile="t11c-alias")` — HEARD = the configured confusable
spelling, e.g. `hyprland` ← `Hyperland`, PRD §4.11's canonical example; selectable via a new
`--alias TERM:HEARD`, default `hyprland:Hyperland`). Decode with hints ON (the ON-arm code path), then
apply the daemon's own final-acceptance correction `correct(final, rules, right_closed=True)` — the
SAME function the daemon runs at the final acceptance point (P1.M1.T3.S2 contract). Report per
utterance: alias-arm final, `exact` = `term in final` (case-SENSITIVE substring of the configured
spelling — the PRD: "exact final spelling … configured casing"), and `heard_in_on` = `count_ngram(
norm_tokens(on_final), norm_tokens(HEARD))` (how often the raw variant appeared in hints-on /
corrections-off). Summary: `exact` count / domain utterances, plus the heard-variant totals.

**The rule is structural**: the alias arm's numbers NEVER reach `verdict()` (which keeps its off/on-only
signature) nor `CategoryStats` term_recall; they go to a separate `AliasSummary` + table. A pure helper
`alias_rows(utts, on_results, alias_results, term, heard)` makes this testable without torch.

**Output defaults**: `--out` default → `tools/asr-lab/results/t11c/` (gitignored, round-agnostic;
record at `…/t11c_results.md`); `--copy-to` default → `None` (a committed copy only when explicit).
Docstring + README updated; `--terms-file` help still says hint-only for the off/on arms.

## 3. Invariants to keep

- Hint-only profile stays rule-free (`test_profile_has_terms_and_no_rules` green) — the alias profile
  is a SEPARATE store dir.
- Exit codes, bounded scratch (RAM-backed /tmp, ≤ ~5 MB, removed on exit), `--dry-run` preflight bypass,
  the heavy-import law, "never runs/stops the daemon", "never fabricates".
- `--dry-run` table gains the alias arm (arm column / an alias profile summary line).
- NOT RUN path: the record template carries the alias section as "not run" (no fabricated rows).

## 4. Tests (extend tests/test_t11c_replay.py; never import torch)

Pure helpers (via `harness`): `alias_rows` — exact spelling is case-sensitive (`"Hyprland"` ≠
`"hyprland"`); `heard_in_on` counts the heard variant in the ON final, 0 when absent; `verdict()`
signature/behavior untouched by alias data (call it and assert the alias arm is not an argument);
`build_profile(..., alias=(term, heard))` yields `hints == terms` AND one rule mapping heard→term,
while the no-alias call still yields `rules == []`; default `--out` contains no `plan/` component and
lives under `tools/asr-lab/results/`; default `--copy-to is None`. CLI (subprocess): `--dry-run` output
contains the alias arm + the new default path, with the existing `"HEAVY-LEAK: []"` assertion; forced
NOT RUN record includes the alias section.

## 5. Consumers / scope

OUTPUT → P1.M2.T2.S1 (the GPU-gated run) and P1.M2.T3.S1 (claim gate). Files: `tools/asr-lab/t11c_replay.py`,
`tests/test_t11c_replay.py`, `tools/asr-lab/README.md` (:20-21, :40). No daemon/vocabulary/integrations
edits. Full paths + functional `timeout` (AGENTS.md).

# Research — README/asr-lab README alignment with the T11c outcome (plan 010, P1.M2.T3.S1)

Verified at HEAD `58460a8`. Mode A doc sync: `README.md` + `tools/asr-lab/README.md` only.

## §1 Current text (stale) — exact anchors

`README.md:554-560` (verbatim):
```
- **Real-speech evidence (T11c).** The hotword A/B replay (hints off vs on,
  corrections disabled) is driven by `tools/asr-lab/t11c_replay.py`; results are
  recorded per run in `tools/asr-lab/README.md` (NOT RUN when the GPU is busy). No
  numbers are quoted here.
```
Stale: the record is NOT in the asr-lab README. Default run record =
`tools/asr-lab/results/t11c/t11c_results.md` (gitignored); the committed evidence copy that
P1.M2.T2.S1 produces = `plan/010_8767744c76e2/architecture/t11c_results.md`. No claim decided.

`tools/asr-lab/README.md:20-24` (verbatim, already names the default path + alias arm):
```
- `t11c_replay.py` — PRD §4.11 T11c replay on the daemon's own model: hotword hints off vs
  on with corrections disabled, PLUS a corrections-enabled alias arm that confirms the
  configured spelling (`--alias TERM:HEARD`, default `hyprland:Hyperland`); writes
  `tools/asr-lab/results/t11c/t11c_results.md` by default (NOT RUN + reason when the GPU is
  busy); a committed copy only via an explicit `--out`/`--copy-to`
```
Lines 43-44: run command + "default record: tools/asr-lab/results/t11c/ (gitignored)".

## §2 The record (harness-written; `tools/asr-lab/t11c_replay.py`)

Shape: `Status: RUN | NOT RUN`; NOT RUN adds `reason:` + `detail:`; `- GPU:` line; `- generated:`
ISO timestamp; `_RECORD_MAX_LINES = 300`. RUN adds: per-category (domain / confusable /
unrelated) term accuracy hints off vs on, unwanted-substitution counts, partial and final
latency reported SEPARATELY, an auto-`verdict`, and the alias-confirmation table (`final` /
`exact` per utterance for `--alias hyprland:Hyperland`).

`verdict()` (t11c_replay.py:310-328, computed not judged):
- **HARMFUL** iff `subs_on > subs_off + 1` OR final-lag `median(on) > max(1.25*median(off),
  median(off)+0.25 s)`.
- **BENEFIT** iff domain recall gain `rec_on − rec_off ≥ +0.10` AND `subs_on ≤ subs_off + 1`
  (lag bound not exceeded).
- else **NO MEASUREABLE BENEFIT**. Missing recall ⇒ never BENEFIT. Missing lag (paced lane not
  run) ⇒ latency clause UNEVALUABLE (treated as satisfied; a caveat says so).

Prior record = NOT RUN (`plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/t11c_results.md`:
`reason: gpu_busy`). The harness never fabricates; exit 3 = NOT RUN.

## §3 The claim gate (contract LOGIC) — decide ONLY from the recorded numbers

The harness verdict is RELATIVE; PRD §6 sets ABSOLUTE latency targets (partial cadence ≤ 300 ms
while speaking; final ≤ 1.5 s after end of utterance, of which 0.6 s is the segmentation pause).
README may state "demonstrated on this model" ONLY if ALL hold in the record:
1. `Status: RUN` (not NOT RUN);
2. `verdict` == BENEFIT (term accuracy up ≥ +0.10 on domain sentences; unwanted substitutions
   not materially up: `subs_on ≤ subs_off + 1` in EVERY category);
3. absolute latency within PRD targets (partial cadence ≤ 300 ms; final ≤ 1.5 s) — and the paced
   lane actually ran (no "lag unevaluable" caveat);
4. alias arm: recurring alias yields the exact configured spelling (`exact` for the alias rows).
Otherwise (NOT RUN / NO MEASUREABLE BENEFIT / HARMFUL / latency outside targets / lane missing)
README MUST say the hint benefit is NOT demonstrated on this model yet; explicit `--instead-of`
corrections remain fully supported and tested (T11a/T11b); state exactly what is still needed.
Quote figures VERBATIM from the record (never round, never derive new numbers). Per-utterance
exact/heard rows are raw detail — do not re-aggregate them into new claims.

## §4 Scope

- EDIT: `README.md` bullet @554-560 (replace whole bullet); `tools/asr-lab/README.md` T11c
  lines (@20-24 bullet + the record-location notes @43-44) → consistent outcome + record paths.
- `tests/ACCEPTANCE.md` has no #15 row — owned by P1.M3.T1.S1 (planned sweep). Do NOT add it here.
- Spec concerns → `plan/010_8767744c76e2/architecture/findings.md` (append); never edit PRD.md.
- Precondition: `plan/010_8767744c76e2/architecture/t11c_results.md` exists (P1.M2.T2.S1,
  parallel). If absent/incomplete (RUN without alias section) → STOP and report blocked; do not
  decide from the old NOT RUN record under plan/009.

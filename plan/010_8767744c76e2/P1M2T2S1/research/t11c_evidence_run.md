# Research — T11c evidence run (A/B + alias arm) (P1.M2.T2.S1)

The PRP (../PRP.md) is the runbook. This note pins the live environment state, the
harness contract, the two QA findings about the item's exact command, and the
decision tree for RUN vs NOT RUN.

## 1. ★ Live environment (verified at research time) ★

```
$ nvidia-smi --query-gpu=memory.used,memory.total,memory.free --format=csv
11715 MiB, 12288 MiB, 214 MiB          → free 214 MiB  ≪ required 3072 MiB
compute apps: strata pid 2563556 (9432 MiB) + several brave/chrome gpu-processes (37-266 MiB each)
systemctl --user is-active voice-typing → active; pgrep recorder_host → none (models UNLOADED)
```
The card is STILL held by the unrelated `strata --serve` process. **The harness's own
rule** (docstring RULE + the prior record): never stop the daemon or kill anything to
free VRAM — freeing is the operator's decision. So at this moment the correct outcome
of the item's command is a **NOT RUN (gpu_busy)** record, exit 3 — recorded, never
fabricated. If the operator frees VRAM before the run, the same command yields RUN.

## 2. Harness contract at HEAD (tools/asr-lab/t11c_replay.py) — verified

- Usage from the repo root: `timeout 600 .venv/bin/python tools/asr-lab/t11c_replay.py
  [options]`. Exit codes: **0** RUN (or `--dry-run`); **1** harness/model failure
  (>50% empty finals in an arm, hotwords unavailable, wedged paced lane, missing
  espeak/sox); **2** argparse usage; **3** NOT RUN (`gpu_busy | cuda_unavailable`), the
  record carries the reason.
- Preflight (:286-300): `nvidia-smi` under a 15 s timeout; `free = total - used`; below
  `--min-free-mib` (default **3072**) → `reason=gpu_busy`, `detail="free N MiB <
  required 3072 MiB (used U / total T)"`. NEVER kills anything. If the preflight passes
  but the model warmup fails → `cuda_unavailable`, record written, exit 3 (:922-930).
- `--out DIR` (record at `DIR/t11c_results.md`; a `.md` path = the file) and `--copy-to
  DIR` (best-effort copy; a `.md` path is the file; failure prints `not copied: …`,
  never fatal) (:780-803). At HEAD the DEFAULTS still point at the PRIOR round's plan
  tree (`plan/009_…/003_60b4123602a1/…`) — the parallel **P1.M2.T1.S1** is landing
  round-agnostic defaults (`tools/asr-lab/results/t11c/`, gitignored at `.gitignore:33`)
  + the **alias arm**. Either way the item's command passes BOTH paths EXPLICITLY, so
  the record lands in THIS round's `architecture/` regardless of which default is live.
- Scratch: one `mkdtemp(prefix="t11c-")` (XDG store + ≤5 MB WAVs), removed `finally +
  atexit`. Heavy imports only after the preflight passes (the "heavy-import law").
- Record shape (prior NOT RUN, the template): `# T11c — hotword hint replay (hints OFF
  vs ON)` / `Status: NOT RUN` / `reason:` / `detail:` / the "Required free VRAM … never
  fabricated" paragraph / `- GPU: <name>  used/total/free: …` / `- generated:
  <ISO>Z`. The RUN record adds: per-category term accuracy off vs on, unwanted
  substitutions, partial/final latency separately, the verdict, and (after S1) the
  **alias confirmation table** (`final`, `exact` case-sensitive, `heard_in_on`) with the
  "deterministic replacements are not recognition evidence" statement.
- Runtime: paced lane ≈ clip + 1.6 s + ≤1.5 s final per utterance per arm; 12 utts ×
  2 arms ≈ 3.5 min + cold cuDNN/model load; the alias arm adds a third pass → fits
  `timeout 600` with headroom per the docstring.

## 3. ★ Two QA findings about the item's EXACT command ★

The item's command passes `--out plan/010_8767744c76e2/architecture --copy-to
plan/010_8767744c76e2/architecture` — the SAME directory for both.

**(a) Self-copy is harmless, not fatal.** `_write_record` writes the record FIRST, then
`shutil.copyfile(path, copy_to / path.name)` with src == dst → `SameFileError`.
Verified live: `SameFileError` is an **`OSError` subclass**, and the copy is wrapped in
`except OSError` → prints `t11c: not copied: … and … are the same file` and continues.
So the item's command WORKS (record written; exit code correct) — only a cosmetic
"not copied" line appears. The PRP keeps the item's command verbatim as the primary
(it is the contract) and documents the expected cosmetic line so the implementer does
not misread it as a failure. Cleaner equivalent if desired: pass ONLY `--out
plan/010_8767744c76e2/architecture` (no copy needed — the record is already in the
committed tree). Do NOT edit the harness to "fix" this (S1 owns it; harmless).

**(b) Dry-run at HEAD is healthy**: exit 0; 12-utterance balanced set (6 domain / 3
confusable / 3 unrelated); `rules_on=0 rules_off=0`; espeak/sox synthesis works. So a
NOT RUN today would be purely the GPU gate, not a broken harness.

## 4. The decision tree (what the implementer does)

1. Check: `timeout 15 nvidia-smi --query-gpu=memory.used,memory.total,memory.free
   --format=csv`. If free < 3072 → the item says ASK THE OPERATOR to free VRAM (do NOT
   kill pid 2563556 or anything; do NOT lower `--min-free-mib`). Asking is a
   user-clarification step; if the operator cannot/will not free it, run the command
   anyway — the harness records NOT RUN (exit 3) itself, which IS a valid deliverable.
2. Run the item's command ONCE (bash timeout ≥ 900). Do NOT arm the daemon (no
   `voicectl start`) while it runs — the harness owns the GPU during the lanes.
3. Exit 3 → read the record's `reason`/`detail`; record and STOP. **Never retry in a
   loop.** Exit 1 → read the record's failure reason; fix the HARNESS (or the
   environment, e.g. missing espeak-ng), never the model. Exit 0 → a RUN record exists.
4. Verify `plan/010_8767744c76e2/architecture/t11c_results.md` exists and is well-formed
   (Status line + generated timestamp + GPU line); for RUN also check the off/on tables
   + (if S1 landed) the alias section are present.

## 5. Scope boundary
- Parallel **P1.M2.T1.S1** edits `tools/asr-lab/t11c_replay.py` +
  `tests/test_t11c_replay.py` + `tools/asr-lab/README.md`. THIS task edits NO source
  file — its only output is the record `architecture/t11c_results.md` (plus the
  gitignored `tools/asr-lab/results/` scratch copy if defaults are used).
- **P1.M2.T3.S1** consumes the record to apply the acceptance-#15 claim gate
  (README/asr-lab README wording — NOT this task's).
- Never: stop/restart the daemon, kill any process, lower `--min-free-mib`, fabricate a
  RUN, count `--instead-of` replacements as recognition improvement, edit
  voice_typing/ or integrations/.

## 6. Tooling
All commands under `timeout` (AGENTS.md two-timeout rule). `.venv/bin/python` full path.
The harness imports nothing heavy before the preflight; `--dry-run` works on a busy GPU.

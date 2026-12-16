# Findings and spec observations — round 010 (PRD §4.11 Personal vocabulary)

The PRD is owned by the human. Nothing below edits it; these are observations for the human and
constraints for implementing agents. Everything here was read first-hand at HEAD `62ac79a` unless marked.

## A. Spec observations (no task created — product decisions are the human's)

1. **Case-only normalization cannot be requested on its own.** §4.11: "A term with a correction also
   normalizes case variants of its preferred spelling." But `voicectl vocab add Linux --instead-of linux`
   is refused with `same_as_term` (case-insensitive; `vocabulary.py:70` `_CODES`), so a user who only wants
   `linux` → `Linux` cannot get it — the self-rule activates only alongside some other correction. The
   PRD is silent on this. Current behavior is a defensible default (it avoids a trivially redundant
   mapping); recorded so the human can decide whether to specify it.

2. **T11c's second clause has no tooling.** "Confirm a recurring alias yields the exact final spelling
   with corrections enabled" is explicitly out of `tools/asr-lab/t11c_replay.py`'s scope by its own
   docstring ("correction spellings are T11b's evidence"), and T11b uses a fake decoder — so no real-speech
   path ever proves that the alias the user configures matches what the model actually *hears* from real
   audio. This is a genuine gap against T11c, not a spec defect → task P1.M2.T1.S1 + P1.M2.T2.S1.

3. **Acceptance #15's claim gate is currently unmet and un-stated.** The only T11c record is
   `NOT RUN / gpu_busy`. README quotes no numbers, which is correct, but it also does not say the hint
   benefit is undemonstrated. → P1.M2.T3.S1.

## B. Code/tooling observations that drive tasks

4. **`tools/asr-lab/t11c_replay.py` defaults write into the PRIOR round's directories.** `--out` defaults to
   `plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T6S1` and `--copy-to` to `.../architecture`. A default
   invocation would file this round's evidence under the old round. → made round-agnostic in P1.M2.T1.S1;
   until then always pass `--out`/`--copy-to` explicitly (P1.M2.T2.S1).

5. **Round-004 fixes are unverified.** The last validation report still lists BUG-001..004 as open and its
   final gate ran nothing; commit `62ac79a` is the fix. Vocabulary suites pass (185); everything else is
   unknown. → P1.M1.T1.S1/S2/S3.

6. **Stale README pointer.** README "Real-speech evidence (T11c)" says results "are recorded per run in
   `tools/asr-lab/README.md`"; the record is actually `t11c_results.md` (a per-run file). → P1.M2.T3.S1.

7. **`tests/ACCEPTANCE.md` has no row for acceptance #15 / T11a–c.** → P1.M3.T1.S1.

8. **The harness must never free VRAM itself.** At research time an unrelated `strata --serve` process
   (pid 2563556, ~9.4 GiB) held the GPU (~215 MiB free). The harness's rule — NOT RUN (exit 3), never stop
   the daemon or kill a process — is correct and binding on P1.M2.T2.S1.

## C. Research limitations (be honest with downstream agents)

9. The three read-only audit delegates and the background whole-directory sweep launched during the
   breakdown were **killed by a session reload** before reporting. Consequently the adapter code
   (`integrations/pi`, `integrations/neovim`) was not read line-by-line, and sentence-level test coverage
   was not enumerated. `architecture/t11_coverage_matrix.md` marks every such cell `?`; the audit subtasks
   (P1.M1.T2.S1, P1.M1.T3.S1/S2, P1.M1.T4.S1) must establish the facts before changing code.

## D. Things that are fine as shipped (do not "fix")

- No `config.toml` key for vocabulary — §4.5 says store-only; README says so.
- `--vocab` is not accepted on native editor sessions (they take `vocabulary_profile`) — README states it.
- An old daemon refuses an `editor-start` frame carrying `vocabulary_profile` with `invalid_request`
  (closed wire schema) — README documents it as the upgrade path.
- Lab material under `tools/` is excluded from pytest by `norecursedirs` and is never product acceptance.

# PRP — P1.M3.T1.S1: Sweep README, acceptance tracker and adapter docs (§4.11 personal-vocabulary changeset)

## Goal

**Feature Goal**: Mode B changeset-level sync for the personal-vocabulary delta (PRD §4.11, T11, acceptance #15): make every changeset-level doc state exactly what the code and the evidence records support — the README §Personal vocabulary end-to-end, a NEW acceptance row #15 in `tests/ACCEPTANCE.md` (T11a / T11b / T11c status with evidence paths, in the tracker's own row format and Status vocabulary), the four adapter docs (`integrations/pi/README.md`, `integrations/pi/docs/client-api.md`, `integrations/neovim/README.md`, `integrations/neovim/doc/voice_typing.txt`), and a confirmation that `config.toml` advertises NO vocabulary key (PRD §4.5: store-only). **The gating fact:** T11c is `NOT RUN (gpu_busy)` in `t11c_results.md`, so the hint-benefit claim is **NOT demonstrated** and row #15 must read **PARTIAL** — never "T11 PASS". Any PRD/spec inconsistency is appended to `findings.md`; PRD.md is never edited.

**Deliverable** (markdown only; no code, no tests, no new files):
1. `tests/ACCEPTANCE.md` — **REQUIRED**: insert criteria row **#15** after row #14 in the existing `| # | Criterion | Status | Evidence |` format using the closed Status vocabulary (`PARTIAL — …`); fix the stale header "criteria 1–13" → "1–15" (row 14 already exists).
2. `README.md` §Personal vocabulary (:509-560) — verify end-to-end against the code; edit ONLY a verified stale statement. **Do NOT touch the "Real-speech evidence (T11c)" bullet (:554-560)** — the parallel P1.M2.T3.S1 owns it (contract: it rewrites that bullet from `t11c_results.md` and fixes the stale `tools/asr-lab/README.md` pointer). If the rest of the section is accurate (verified at PRP time), record a NO-CHANGE verdict.
3. The four adapter docs — verify each `vocabulary_profile` claim against the code; edit only a contradiction; otherwise record NO-CHANGE verdicts (they already document the contract thoroughly — :427/:575-582, client-api :33/:42-56/:84, neovim README :455, help :92-98).
4. `config.toml` — CONFIRM (no edit) that the only vocabulary text is the "NO config key by design" comment (:31-34) and there is no `[vocabulary]` table or key.
5. `plan/010_8767744c76e2/architecture/findings.md` — APPEND the sweep's spec observations (or an explicit "no new inconsistency" line).

**Success Definition**:
- (a) `tests/ACCEPTANCE.md` has a row `| 15 |` whose Status is `PARTIAL — T11a PASS · T11b PASS … · T11c NOT RUN (gpu_busy) …`, whose Evidence cell cites `plan/010_8767744c76e2/architecture/t11_coverage_matrix.md` (T11a/b) and `…/t11c_results.md` (T11c) by path, and which contains NO "T11 PASS"/"hint path works" claim and NO metric absent from a record.
- (b) `grep -nE 'criteria 1–13' tests/ACCEPTANCE.md` → no match (header updated to 1–15).
- (c) README §Personal vocabulary: every CLI example in the PRD §4.11 workflow block runs as documented (verified: all exit 0 daemon-less; `--vocab` parses on all six arm commands → exit 2 not 64) and no stale statement remains outside the S1-owned T11c bullet; the T11c bullet is byte-untouched by this task.
- (d) The four adapter docs still carry their `vocabulary_profile` documentation (grep-present) and any contradiction found is fixed or recorded in `findings.md`.
- (e) `grep -niE 'vocab|hotword' config.toml` matches ONLY the "NO config key by design" comment block.
- (f) `git diff --stat` is confined to: `tests/ACCEPTANCE.md`, `README.md` (only if a non-T11c stale line was fixed), any adapter doc actually corrected, `findings.md`. NOT `PRD.md`, NOT `tools/asr-lab/README.md` (S1's), NOT `config.toml`, NOT any source/test, NOT `tasks.json`.

## User Persona

**Target User**: the release reader of README.md / the acceptance tracker deciding whether vocabulary hints can be relied on, and the maintainer auditing PRD §7 #15.

**Use Case**: "Is personal vocabulary done?" — the tracker answers per sub-criterion with evidence paths: store/CLI (T11a) PASS, recognition/delivery contract (T11b) PASS, real-speech hint benefit (T11c) NOT RUN — so the honest status is PARTIAL, with explicit corrections fully working regardless.

**User Journey**: read the #15 row → follow the two record paths → see the matrix's sentence-to-test citations and the NOT RUN record → re-run T11c when VRAM frees (never fabricated).

**Pain Points Addressed**: a tracker that stops at #14 while the PRD defines #15; a doc that could over-claim the hint benefit from a NOT RUN record; a README pointer to a file that holds no numbers (S1 fixes that bullet; this task inherits its wording for the row).

## Why

- **PRD §7 #15 is a definition-of-done item with a claim gate**: "T11c must demonstrate a recognition benefit … before claiming the hint path works on that model." The record says NOT RUN → the docs must say so.
- **AGENTS.md / acceptance discipline**: evidence is quoted verbatim from records, never rounded or derived; NOT RUN is a first-class outcome.
- **Mode B boundary**: per-file doc updates rode with the implementing subtasks (P1.M1.T2/T3/T4, P1.M2.T1/T2). This task is the cross-cutting sweep — one tracker row, verification verdicts, and a findings append.
- **Parallel-safe by construction**: the only overlapping file is README.md, and the overlap is excluded by line range (S1 owns :554-560).

## What

Verification-driven sweep: run/verify the §4.11 workflow against the real CLI (bounded, isolated HOME), read each doc surface against the code and the matrix, add the #15 row, record verdicts, append findings. Signatures and the public interface are unchanged.

### Success Criteria

- [ ] Row #15 present in `tests/ACCEPTANCE.md` after row #14, 4-column format, Status vocabulary (`PARTIAL — …`), evidence paths to `t11_coverage_matrix.md` + `t11c_results.md`.
- [ ] Header updated to "criteria 1–15" (row 14 exists; the "1–13" text is stale).
- [ ] No "T11 PASS" / "works on this model" claim anywhere in the #15 row; every figure quoted appears verbatim in a record.
- [ ] README §Personal vocabulary verified: the PRD workflow examples run (exit 0 daemon-less); the six arm commands parse `--vocab` (exit 2 daemon-less, not 64); NO-CHANGE verdict recorded for the non-T11c bullets unless a stale line is fixed; the T11c bullet untouched by this task.
- [ ] Adapter docs: `vocabulary_profile` present on all five surfaces (grep list in §Research 4); any contradiction fixed or appended to findings.
- [ ] `config.toml` vocabulary text = only the "NO config key by design" block.
- [ ] `findings.md` appended (observations or an explicit no-new-inconsistency line).
- [ ] `git diff --stat` confined to the allowed files.

## All Needed Context

### Context Completeness Check

_Pass._ The gating fact (T11c NOT RUN) is read from the record; the tracker's exact row format and closed Status vocabulary are quoted; the README section was read in full and its CLI examples were RUN against the real binary; the adapter surfaces are located by line with their claims; config.toml's vocabulary text is quoted; the parallel task's README ownership is pinned by line range; and the validation is grep/diff-based and executable.

### Documentation & References

```yaml
# MUST READ — the gating fact, the row draft, the README verdict, adapter/config verdicts, scope
- docfile: plan/010_8767744c76e2/P1M3T1S1/research/vocab_docs_sweep.md
  why: "§1 T11c NOT RUN → #15 is PARTIAL (never 'T11 PASS'); T11a/T11b every matrix row V with cited
        tests. §2 the parallel S1 owns README :554-560 + tools/asr-lab/README.md — do NOT touch.
        §3 the §4.11 workflow VERIFIED to run (all exit 0; --vocab on six arm commands → exit 2
        daemon-less); README non-T11c bullets accurate → NO-CHANGE verdict. §4 adapter docs already
        document vocabulary_profile (five surfaces w/ line numbers) → verify, don't rewrite; :310
        'vocabulary' is the SPLICE vocabulary (unrelated). §5 config.toml :31-34 correct. §6 the #15
        row draft + header fix. §7 findings candidates. §8 scope."
  section: "ALL — §1, §2, §6 are load-bearing."

# MUST READ — the evidence records (quote verbatim; never derive)
- docfile: plan/010_8767744c76e2/architecture/t11_coverage_matrix.md
  why: "The sentence-to-test matrix for T11a (store/CLI) + T11b (recognition/delivery): every row V
        with a cited test (test_vocabulary_store, test_voicectl_vocab, test_vocabulary_correct,
        test_prompt_engine, test_daemon_vocab, test_recorder_host, test_native_vocab_profile). The
        #15 row's T11a/T11b evidence cell cites this file."
  critical: "Quote test names/paths as written. Do not invent counts."
- docfile: plan/010_8767744c76e2/architecture/t11c_results.md
  why: "Status: NOT RUN, reason: gpu_busy (free 573 MiB < required 3072 MiB), generated
        2026-12-16T19:23:17Z; alias confirmation 'Not run — no record was produced'. The #15 row's
        T11c clause + evidence cell cite this file."
  critical: "NEVER write a benefit claim. 'Re-run when VRAM is free; NOT RUN is recorded, never
             fabricated' — mirror that posture."
- docfile: plan/010_8767744c76e2/architecture/findings.md
  why: "Append target (§A spec observations / §D fine-as-shipped). §D already records 'No config.toml
        key for vocabulary' and the old-daemon invalid_request behavior — consistent with this sweep."
  critical: "APPEND only. Never edit PRD.md."

# MUST READ — the tracker being edited (row format + Status vocabulary)
- file: tests/ACCEPTANCE.md
  why: "Header :3 ('criteria 1–13 plus the §4.2quinquies media-ducking row' — STALE, row 14 exists);
        criteria table rows end at :47 (row 14, 4 columns `| # | Criterion | Status | Evidence |`,
        bold criterion label, bold Status); Status vocabulary :556-558 (`PASS (@<HEAD>, <date>,
        <evidence ref>)` · `FAIL (…)` · `PENDING (…)`); the T10d rows show PARTIAL/PENDING usage."
  critical: "Insert #15 immediately after row 14 (:47), BEFORE the '### Evidence block' heading. Match
             the 4-column pipe format and bold-label style exactly. Use `PARTIAL — …` (the vocabulary
             the row-14 Status already uses). Take HEAD via `git rev-parse --short HEAD`."

# MUST READ — README §Personal vocabulary (verify; T11c bullet is S1's)
- file: README.md
  why: ":509-560 — workflow block :516-522, Profiles :524-529, Per-session choice :533-538, Precedence
        :539-544, Store :540-543 (NO config.toml key), Hints and corrections :544-551, Old daemons
        :552-555, Real-speech evidence (T11c) :554-560 (the S1-owned bullet with the stale asr-lab
        pointer)."
  critical: "Do NOT edit :554-560 (parallel P1.M2.T3.S1). Every other line was verified accurate at PRP
             time — edit only a line you re-verify as stale."

# CONTEXT — the parallel task CONTRACT (README T11c bullet owner)
- file: plan/010_8767744c76e2/P1M2T3S1/PRP.md
  why: "P1.M2.T3.S1 (IN PARALLEL) replaces README.md's T11c bullet (:554-560) + tools/asr-lab/README.md
        with wording decided STRICTLY from t11c_results.md (NOT RUN → 'not demonstrated yet', what's
        still needed, both record paths). Its PRP says P1.M3.T1.S1 'inherits this wording' into the
        acceptance tracker."
  critical: "Inherit its STATUS (not demonstrated / NOT RUN) and record paths into row #15. If the
             bullet still shows the stale asr-lab pointer at implementation time, S1 hasn't landed —
             leave it untouched and note the dependency in the result."

# CONTEXT — the adapter docs (verify; edit only a contradiction)
- file: integrations/pi/README.md
  why: ":427 wire shape `,\"vocabulary_profile\":\"<name>\"`; :575-582 the `vocabularyProfile` setting
        bullet (beats saved `vocab use`; explicit `--vocab` still wins; only-when-set; trimmed;
        byte-identical default; native sessions take the field, not the flag)."
- file: integrations/pi/docs/client-api.md
  why: ":33 `start({context, vocabularyProfile?})` row; :42-56 'The optional vocabulary_profile field'
        (trim in index.ts; non-string/empty ignored with ONE warning; precedence; old daemon
        invalid_request = documented loss, no retry without the field); :84 rule 7 byte-identical."
- file: integrations/neovim/README.md
  why: ":455 the `vocabulary_profile` setup option row (trim, beats saved selection, `--vocab` CLI
        wins, caret badge `vocab:<name>` = REQUESTED profile, mis-typed → warn once + ignore, unknown
        profile/old daemon → invalid_request named). :310 'vocabulary' = the SPLICE failure-matrix
        vocabulary — unrelated; leave."
- file: integrations/neovim/doc/voice_typing.txt
  why: ":92-98 the help entry for `vocabulary_profile` (only when set, trimmed, same names as
        `voicectl start --vocab`, beats saved selection, badge)."
  critical: "All five surfaces describe the SAME contract as the matrix (adapter parity closed by
             P1.M1.T4.S1). Expected verdict: NO-CHANGE on each. Verify against code (trim/badge), fix
             only a contradiction, and record verdicts."

# CONTEXT — config.toml (confirm; no edit)
- file: config.toml
  why: ":31-34 '# VOCABULARY — Personal vocabulary has NO config key by design — it lives in its own
        CLI-managed store (…vocabulary.json; manage with `voicectl vocab`, pick per session with
        `voicectl start --vocab` or an adapter's `vocabulary_profile`).' Matches PRD §4.5."
  critical: "Confirm `grep -niE 'vocab|hotword' config.toml` shows ONLY this block. No edit (the
             key-set drift test pins the schema)."
```

### Current Codebase tree (excerpt)

```bash
README.md                                   # VERIFY §Personal vocabulary (:509-560); T11c bullet = S1's
tests/ACCEPTANCE.md                         # <-- EDIT: header 1–13 → 1–15; add row #15 after :47
integrations/pi/README.md                   # VERIFY :427/:575-582 (edit only a contradiction)
integrations/pi/docs/client-api.md          # VERIFY :33/:42-56/:84
integrations/neovim/README.md               # VERIFY :455 (:310 unrelated)
integrations/neovim/doc/voice_typing.txt    # VERIFY :92-98
config.toml                                 # CONFIRM :31-34 only (no edit)
plan/010_8767744c76e2/architecture/findings.md   # <-- APPEND sweep observations
plan/010_8767744c76e2/architecture/{t11_coverage_matrix,t11c_results}.md   # READ (evidence)
tools/asr-lab/README.md                     # S1's — DO NOT TOUCH
```

### Desired Codebase tree

```bash
tests/ACCEPTANCE.md                 # MODIFIED: header "1–15"; + row #15 (PARTIAL; evidence paths)
README.md                           # UNCHANGED by this task unless a non-T11c stale line is verified+fixed
adapter docs (×4)                   # UNCHANGED unless a contradiction is verified+fixed
plan/.../architecture/findings.md   # APPENDED (observations or explicit no-new-inconsistency line)
# NOTHING ELSE. No PRD.md, no config.toml, no tools/asr-lab/README.md, no source/test edits.
```

### Known Gotchas

```python
# CRITICAL #1 — ROW #15 IS "PARTIAL", NEVER "PASS". T11c is NOT RUN (gpu_busy). The PRD #15 claim gate
#   ("must demonstrate a recognition benefit … before claiming the hint path works on that model") is
#   unmet. Status: T11a PASS · T11b PASS · T11c NOT RUN. State plainly that explicit --instead-of
#   corrections remain fully supported and tested, and that T11c is re-run when VRAM frees (never
#   fabricated). Grep your row for "T11 PASS" / "works on this model" → must be absent.

# CRITICAL #2 — DO NOT EDIT README :554-560 (the T11c bullet) NOR tools/asr-lab/README.md. The parallel
#   P1.M2.T3.S1 owns both (contract). Inherit its status/record paths into row #15. If the bullet still
#   has the stale "recorded per run in tools/asr-lab/README.md" pointer, S1 hasn't landed — leave it.

# CRITICAL #3 — QUOTE RECORDS VERBATIM; INVENT NOTHING. Test names/paths exactly as the matrix writes
#   them; the T11c status/reason/date exactly as t11c_results.md writes them. No counts you did not read.
#   Take HEAD with `git rev-parse --short HEAD` for the row's evidence reference.

# CRITICAL #4 — MATCH THE TRACKER'S FORMAT EXACTLY. 4 pipe columns; bold criterion label
#   (**Personal vocabulary (§4.11):** …); bold Status in the closed vocabulary (`PARTIAL — …`, as row 14
#   does); insert AFTER row 14 (:47) and BEFORE the `### Evidence block` heading. Fix the header
#   "criteria 1–13" → "criteria 1–15" (row 14 already exists — the header is stale independently).

# CRITICAL #5 — THE REST OF README §PERSONAL VOCABULARY IS ACCURATE (verified): the PRD §4.11 workflow
#   examples all run daemon-less (exit 0), the six arm commands parse --vocab (exit 2 daemon-less, NOT
#   64), profiles/precedence/store/no-config-key/hints/corrections/old-daemon bullets match the code +
#   matrix. Do NOT rewrite working prose. Record a NO-CHANGE verdict unless you re-verify a stale line.
#   (PRD shows `vocab add 'CTranslate2' --profile linux` — the quoting is shell syntax, not CLI; not a
#   doc defect. README omits an --profile add EXAMPLE — cosmetic; may note in findings, not a fix.)

# CRITICAL #6 — ADAPTER DOCS: VERIFY, DON'T REWRITE. All five surfaces already document vocabulary_profile
#   consistently (parity closed P1.M1.T4.S1). Edit only a claim that contradicts the code. neovim README
#   :310 "vocabulary" is the SPLICE failure-matrix term — unrelated; leave it.

# CRITICAL #7 — config.toml IS CORRECT. It advertises the ABSENCE of a key (:31-34), per PRD §4.5. No
#   edit; the key-set drift test pins the schema. Confirm with grep (only the comment block matches).

# GOTCHA #8 — CLI VERIFICATION IS BOUNDED + ISOLATED. Use a throwaway HOME + XDG_CONFIG_HOME and
#   `timeout 20` per command; the vocab group is daemon-less. For the six arm commands set
#   XDG_RUNTIME_DIR to a nonexistent dir (daemon-less) and expect exit 2 — proving the flag parsed
#   (an unaccepted flag would be 64). Clean up the temp HOME. Never start the daemon (AGENTS.md).

# GOTCHA #9 — MARKDOWN HAS NO TEST GATE. Validation = the greps in the loop + `git diff --stat`
#   confinement + the bounded CLI re-run. Full paths (.venv/bin/voicectl). mypy N/A.
```

## Implementation Blueprint

### Data models and structure

Not applicable — markdown edits + verification verdicts + a findings append.

### Implementation Tasks (ordered)

```yaml
Task 0: PREFLIGHT — capture facts (no mutation)
  - RUN: git rev-parse --short HEAD                                  # for the row's evidence ref
    grep -nE 'criteria 1–13|^\| *1[45] *\|' tests/ACCEPTANCE.md       # header stale?; row 15 absent?
    sed -n '554,560p' README.md                                       # the T11c bullet — S1 landed? (stale asr-lab pointer = not yet)
    grep -nE '^Status:|^reason:|^generated:' plan/010_8767744c76e2/architecture/t11c_results.md
    grep -nE 'vocab|hotword' config.toml                              # expect only :31-34
    grep -nE 'vocabulary_profile|vocabularyProfile' integrations/pi/README.md integrations/pi/docs/client-api.md integrations/neovim/README.md integrations/neovim/doc/voice_typing.txt
  - EXPECTED: header says 1–13; no row 15; T11c Status NOT RUN; config.toml only the comment block;
    all five adapter surfaces present. Note whether S1's README bullet has landed.

Task 1: VERIFY the README §4.11 workflow against the real CLI (bounded, isolated)
  - RUN (throwaway env; never the daemon):
      H=$(mktemp -d); export HOME="$H" XDG_CONFIG_HOME="$H/.cfg"
      for c in "vocab add hyprland" "vocab add hyprland --instead-of Hyperland" "vocab add CTranslate2 --profile linux" \
               "vocab list" "vocab remove hyprland --instead-of Hyperland" "vocab use linux" "vocab use default" \
               "vocab use off" "vocab list --profile linux" "vocab --help"; do
        timeout 20 .venv/bin/voicectl $c >/dev/null 2>&1; echo "exit=$? voicectl $c"; done   # expect all exit=0
      for c in start start-block start-stream toggle toggle-block toggle-stream; do
        XDG_RUNTIME_DIR="$H/nonexistent" timeout 20 .venv/bin/voicectl $c --vocab linux >/dev/null 2>&1; echo "exit=$? $c --vocab"; done   # expect all exit=2 (NOT 64)
      rm -rf "$H"
  - EXPECTED: all vocab commands 0; all six arm commands 2. Any deviation = a real README/code gap →
    fix the README line (outside :554-560) or append to findings if it is a code/spec issue.

Task 2: EDIT tests/ACCEPTANCE.md — row #15 (REQUIRED) + header
  - HEADER anchor (:3): "This document records the verified evidence for PRD §7 criteria 1–13 plus the
    §4.2quinquies media-ducking row" → "…criteria 1–15 plus the §4.2quinquies media-ducking row".
  - ROW: insert immediately after the row-14 line (:47), before `### Evidence block`:
    | 15 | **Personal vocabulary (§4.11):** a single command saves a term; the next session uses it without restart/reload/seed; optional corrections produce the chosen spelling in accepted finals; profile scope and opt-out are easy to inspect and change; T11a–b must pass and T11c must demonstrate a recognition benefit on representative domain speech before claiming the hint path works on that model | **PARTIAL — T11a PASS · T11b PASS (automated, hermetic) · T11c NOT RUN (gpu_busy) — hint benefit NOT demonstrated on this model; explicit `--instead-of` corrections fully supported and tested** | T11a/T11b: every §4.11 sentence → cited test in `plan/010_8767744c76e2/architecture/t11_coverage_matrix.md` (`tests/test_vocabulary_store.py`, `tests/test_voicectl_vocab.py`, `tests/test_vocabulary_correct.py`, `tests/test_prompt_engine.py`, `tests/test_daemon_vocab.py`, `tests/test_recorder_host.py`, `tests/test_native_vocab_profile.py`; adapter parity closed P1.M1.T4.S1). T11c: `plan/010_8767744c76e2/architecture/t11c_results.md` — `Status: NOT RUN`, `reason: gpu_busy` (free 573 MiB < required 3072 MiB), generated 2026-12-16; alias confirmation not run. Re-run when VRAM frees — never fabricated. README §Personal vocabulary + adapter docs describe the shipped CLI/`vocabulary_profile` contract; `config.toml` carries NO vocabulary key (§4.5 store-only). (@<HEAD>, <today's date>) |
  - Replace <HEAD>/<date> with the Task-0 values. Verify every test file name exists (ls tests/…).

Task 3: VERIFY README §Personal vocabulary (non-T11c bullets) + adapter docs + config.toml
  - README :516-553: compare each bullet to Task-1 results + the matrix. Accurate → NO-CHANGE verdict.
    Stale line found → minimal fix (never :554-560).
  - Adapter docs: check each vocabulary_profile claim against code — trim (integrations/pi index.ts
    `vocabularyProfile` handling; neovim setup), badge `vocab:<name>` (neovim statusline/caret code),
    only-when-set byte-identical frame (TS codec; Lua codec). Contradiction → minimal fix; else NO-CHANGE.
  - config.toml: confirm only :31-34 matches `vocab|hotword`. No edit.

Task 4: APPEND plan/010_8767744c76e2/architecture/findings.md
  - Append under "## A. Spec observations" (or a new `## E. P1.M3.T1.S1 sweep (<date>)` subsection):
    the sweep verdicts (README non-T11c: accurate/no-change; adapters: five surfaces consistent;
    config.toml: no key), any contradiction found + how resolved, and any PRD/spec note (e.g. the PRD
    workflow's `--profile` add example has no README counterpart — cosmetic). If nothing new: an explicit
    "no new spec inconsistency" line. NEVER edit PRD.md.
  - THE APPENDED ENTRY MUST CARRY THE LITERAL TAG `P1.M3.T1.S1` (in its heading or its first line) —
    Level 3 greps the WHOLE file for that tag to prove the sweep was recorded; an untagged mid-file
    append (the file is short; `## A.` sits at line 6, far from the tail) cannot be verified otherwise.

Task 5: VALIDATE (see loop) — greps + diff confinement + bounded CLI re-run.
```

### Implementation Patterns & Key Details

```markdown
<!-- Row format (4 pipe columns; bold label; bold Status in the closed vocabulary) — mirror row 14: -->
| 15 | **Personal vocabulary (§4.11):** … | **PARTIAL — T11a PASS · T11b PASS (automated, hermetic) ·
T11c NOT RUN (gpu_busy) — hint benefit NOT demonstrated on this model; explicit `--instead-of`
corrections fully supported and tested** | T11a/T11b: … `plan/010_8767744c76e2/architecture/
t11_coverage_matrix.md` …; T11c: `…/t11c_results.md` — `Status: NOT RUN`, `reason: gpu_busy` … |

<!-- Evidence discipline: quote the record's own tokens (Status/reason/date), cite test FILES by path,
     invent no counts. The row's status is the claim gate applied: two PASS + one NOT RUN = PARTIAL. -->
```

### Integration Points

```yaml
DOCS ONLY:
  - tests/ACCEPTANCE.md: "header 1–13 → 1–15; + row #15 (PARTIAL; matrix + record paths)"
  - README.md: "verified; NO-CHANGE unless a non-T11c stale line is fixed; :554-560 is P1.M2.T3.S1's"
  - adapter docs ×4: "verified against code; NO-CHANGE unless a contradiction is fixed"
  - config.toml: "CONFIRMED no vocabulary key (no edit)"
  - findings.md: "APPENDED sweep verdicts/observations"
CONSUMED (records): t11_coverage_matrix.md (T11a/b), t11c_results.md (T11c NOT RUN)
PARALLEL: P1.M2.T3.S1 owns README :554-560 + tools/asr-lab/README.md — disjoint by line range/file
```

## Validation Loop

> Markdown has no test gate; validation is greps + diff confinement + a bounded CLI re-run. Full paths.

### Level 1: The required edit landed (row #15 + header)
```bash
cd /home/dustin/projects/voice-typing
grep -nE '^\| *15 *\|' tests/ACCEPTANCE.md                 # expect exactly one row
grep -nE 'criteria 1–13' tests/ACCEPTANCE.md && echo "FAIL: stale header" || echo "OK: header updated"
grep -nE '^\| *15 *\|' tests/ACCEPTANCE.md | grep -E 'PARTIAL' >/dev/null && echo "OK: PARTIAL" || echo "FAIL: status must be PARTIAL"
# Over-claim gate, scoped to the STATUS CELL (pipe column 4) — NOT the whole row. The Criterion cell
# legitimately QUOTES the PRD ("…before claiming the hint path works on that model"), so a whole-row
# grep for 'hint path works' / 'demonstrated on this model' false-fails the correct row.
STATUS=$(grep -E '^\| *15 *\|' tests/ACCEPTANCE.md | awk -F'|' '{print $4}')
printf '%s\n' "$STATUS" | grep -qiE 'T11 PASS|works on this model|benefit demonstrated|is demonstrated' && echo "FAIL: over-claim in Status" || echo "OK: no over-claim in Status"
# Positive half — the Status cell MUST state the negation (do NOT reword it away):
printf '%s\n' "$STATUS" | grep -q 'NOT demonstrated' && echo "OK: NOT-demonstrated statement present" || echo "FAIL: row #15 lost its 'NOT demonstrated' statement"
# Self-test of the gate (proves it CAN fail): an over-claiming status must trip both halves —
BAD='**PASS — T11c PASS; the hint path works on this model**'; printf '%s\n' "$BAD" | grep -qiE 'T11 PASS|works on this model|benefit demonstrated|is demonstrated' || echo "FAIL: gate cannot detect an over-claim"
grep -nE '^\| *15 *\|' tests/ACCEPTANCE.md | grep -q 't11_coverage_matrix.md' && grep -nE '^\| *15 *\|' tests/ACCEPTANCE.md | grep -q 't11c_results.md' && echo "OK: both record paths"
```

### Level 2: The record is quoted faithfully (no invented figures)
```bash
cd /home/dustin/projects/voice-typing
grep -nE '^Status: NOT RUN|^reason: gpu_busy' plan/010_8767744c76e2/architecture/t11c_results.md   # the tokens the row quotes
for t in test_vocabulary_store test_voicectl_vocab test_vocabulary_correct test_prompt_engine test_daemon_vocab test_recorder_host test_native_vocab_profile; do
  ls tests/$t.py >/dev/null 2>&1 && echo "OK $t" || echo "FAIL: cited test file missing: $t"; done
```

### Level 3: README / adapters / config.toml verdicts hold
```bash
cd /home/dustin/projects/voice-typing
sed -n '554,560p' README.md | grep -q 'tools/asr-lab/README.md' && echo "NOTE: S1's T11c bullet not landed yet — untouched by this task (correct)" || echo "OK: S1 bullet landed or updated"
git diff README.md | grep -E '^[-+]' | grep -vE '^(\+\+\+|---)' | grep -nE 'T11c|Real-speech|asr-lab' && echo "FAIL: this task touched the T11c bullet" || echo "OK: T11c bullet untouched"
grep -cE 'vocabulary_profile|vocabularyProfile' integrations/pi/README.md integrations/pi/docs/client-api.md integrations/neovim/README.md integrations/neovim/doc/voice_typing.txt   # all > 0
grep -niE 'vocab|hotword' config.toml     # expect ONLY the :31-34 "NO config key by design" block
grep -q 'P1.M3.T1.S1' plan/010_8767744c76e2/architecture/findings.md && echo "OK: findings appended (tag found)" || echo "FAIL: findings.md has no P1.M3.T1.S1 entry"
```

### Level 4: Bounded CLI re-verification + scope guard
```bash
cd /home/dustin/projects/voice-typing
H=$(mktemp -d); HOME="$H" XDG_CONFIG_HOME="$H/.cfg" timeout 20 .venv/bin/voicectl vocab add hyprland --instead-of Hyperland >/dev/null 2>&1; echo "exit=$? (expect 0)"
HOME="$H" XDG_CONFIG_HOME="$H/.cfg" timeout 20 .venv/bin/voicectl vocab list >/dev/null 2>&1; echo "exit=$? (expect 0)"
XDG_RUNTIME_DIR="$H/none" HOME="$H" timeout 20 .venv/bin/voicectl toggle-stream --vocab linux >/dev/null 2>&1; echo "exit=$? (expect 2 — flag parsed, daemon absent)"; rm -rf "$H"
git status --short      # ONLY: tests/ACCEPTANCE.md, findings.md, (+ README.md / an adapter doc IF a verified fix was made)
# Any M to PRD.md / tools/asr-lab/README.md / config.toml / source / tests/*.py = SCOPE VIOLATION.
```

## Final Validation Checklist

### Technical Validation
- [ ] Row #15 present (exactly one), Status `PARTIAL — …`, both record paths cited, no over-claim.
- [ ] Header "criteria 1–15"; stale "1–13" gone.
- [ ] Every cited test file exists; T11c tokens match the record verbatim.
- [ ] Bounded CLI re-run: vocab commands exit 0; arm `--vocab` exit 2 (not 64).

### Feature Validation
- [ ] #15 reads T11a PASS · T11b PASS · T11c NOT RUN (gpu_busy); hint benefit NOT demonstrated; corrections fully supported.
- [ ] README §Personal vocabulary verified accurate (non-T11c); T11c bullet untouched by this task.
- [ ] Adapter docs: five `vocabulary_profile` surfaces consistent with code (verdicts recorded).
- [ ] config.toml: no vocabulary key advertised (only the "NO config key" block).

### Code Quality Validation
- [ ] Tracker row matches the existing 4-column format + Status vocabulary exactly.
- [ ] Evidence quoted verbatim; no derived figures; HEAD/date captured at implementation time.
- [ ] `git diff --stat` confined to the allowed files; no PRD/config/source edits.

### Documentation & Deployment
- [ ] findings.md appended with the sweep verdicts (or an explicit no-new-inconsistency line).
- [ ] No README/adapter rewrite of working prose (minimal diffs only where verified stale).

## Anti-Patterns to Avoid

- ❌ Don't write "T11 PASS" / "the hint path works" in row #15 — T11c is NOT RUN; the status is PARTIAL (Critical #1).
- ❌ Don't edit README :554-560 or tools/asr-lab/README.md — the parallel P1.M2.T3.S1 owns them (Critical #2).
- ❌ Don't invent, round, or derive figures — quote the matrix and the record verbatim (Critical #3).
- ❌ Don't break the tracker's row format or Status vocabulary; don't leave the stale "1–13" header (Critical #4).
- ❌ Don't rewrite accurate README/adapter prose — verify, record a NO-CHANGE verdict, fix only verified staleness (Critical #5/#6).
- ❌ Don't add or "document" a config.toml vocabulary key — §4.5 is store-only; the file is correct (Critical #7).
- ❌ Don't edit PRD.md or tasks.json — append spec observations to findings.md instead.
- ❌ Don't start the daemon or hit the live socket for CLI verification — isolated HOME + `timeout 20` (Gotcha #8).

---

**Confidence Score: 9/10** — the gating fact (T11c NOT RUN) and the tracker's exact format/vocabulary are read from the sources; the README section was verified by actually running every PRD workflow example and all six `--vocab` arm forms; the adapter and config.toml verdicts are grounded in located lines; the one overlapping file (README) is disjoint from the parallel task by line range; and validation is deterministic greps + a bounded CLI re-run. The −1 reserves the implementer's judgment in the adapter verify pass (a contradiction could surface) and the possibility that S1's README bullet has not yet landed at implementation time — both handled by explicit verdict/dependency recording rather than forced edits.

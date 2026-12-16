# Research — P1.M3.T1.S1 Sweep README, acceptance tracker and adapter docs (§4.11 changeset)

Mode B changeset-level sync. Ground truth verified 2026-12-23 at HEAD by reading README.md:509-560,
tests/ACCEPTANCE.md (row format + Status vocabulary), the four adapter docs, config.toml:31-34, the
architecture records (t11_coverage_matrix.md, t11c_results.md, findings.md), and by RUNNING the PRD
§4.11 workflow examples against the real CLI (isolated HOME/XDG, daemon-less).

---

## 1. THE GATING FACT: T11c is NOT RUN → acceptance #15 is PARTIAL

`t11c_results.md`: `Status: NOT RUN`, `reason: gpu_busy` (free 573 MiB < required 3072 MiB), generated
2026-12-16T19:23:17Z. Alias confirmation: "Not run — no record was produced". → The PRD §7 #15 clause
"T11c must demonstrate a recognition benefit … before claiming the hint path works on that model" is
NOT satisfied. T11a (store + CLI) and T11b (recognition/delivery contract) ARE satisfied: every row of
`t11_coverage_matrix.md` is `V` with a cited test (store/CLI: test_vocabulary_store + test_voicectl_vocab;
hints: test_prompt_engine + test_daemon_vocab + test_recorder_host; corrections: test_vocabulary_correct +
test_daemon_vocab_partial; adapters: test_native_vocab_profile — parity closed by P1.M1.T4.S1).

→ The #15 row status must read (Status vocabulary: `PASS (@<HEAD>, <date>, <evidence ref>)` /
`PARTIAL — …` / `PENDING`): **PARTIAL — T11a PASS, T11b PASS, T11c NOT RUN (gpu_busy); the hint-benefit
claim is NOT demonstrated on this model** — explicit `--instead-of` corrections remain fully supported
and tested. Evidence cells cite the matrix + record paths. NEVER write "T11 PASS".

## 2. The parallel task owns the README T11c bullet (CONTRACT — do not collide)

P1.M2.T3.S1 (IN PARALLEL) edits README.md's "Real-speech evidence (T11c)" bullet (:554-560) AND
tools/asr-lab/README.md. Its PRP: it replaces that bullet with wording decided STRICTLY from
t11c_results.md (NOT RUN → "not demonstrated yet" + what's still needed) and fixes the stale pointer
("results are recorded per run in `tools/asr-lab/README.md`" is FALSE — the record is
`plan/010_8767744c76e2/architecture/t11c_results.md`). Its Deliverable lists "P1.M3.T1.S1 (acceptance-
tracker sweep) which inherits this wording."

→ THIS task's README edits MUST NOT touch the T11c bullet (:554-560) — S1's contract delivers it.
This task EDITS the rest of §Personal vocabulary only if a stale statement is found there, and
INHERITS the T11c wording into ACCEPTANCE.md row #15 (same status vocabulary; same record paths).
Preflight: if the T11c bullet still shows the stale asr-lab pointer at implementation time, the
parallel task hasn't landed — leave it; record the dependency in the result.

## 3. The PRD §4.11 workflow examples — VERIFIED TO RUN (daemon-less, isolated HOME)

All exit 0: `vocab add hyprland`; `add hyprland --instead-of Hyperland`; `add CTranslate2
--profile linux` (quoted in PRD — shell quoting, not CLI syntax); `list`; `remove hyprland
--instead-of Hyperland`; `use linux`; `use default`; `use off`; `list --profile linux`; `vocab --help`.
The six arm commands (`start start-block start-stream toggle toggle-block toggle-stream`) accept
`--vocab linux` — with no daemon they exit **2** (daemon-not-running), NOT 64 (usage) → the flag
parses on all six. README's "Per-session choice" bullet (:533-538) matches exactly.
→ README §Personal vocabulary's workflow block and semantics are ACCURATE as shipped. Stale-statement
hunt in that section found: NONE (profiles/precedence/store/no-config-key/hints/corrections/old-daemon
all match the code + matrix). The ONLY stale text in the section is the T11c bullet — owned by S1.

## 4. Adapter docs — ALREADY DOCUMENT vocabulary_profile; verify, don't rewrite

- integrations/pi/README.md: :427 (wire shape `,"vocabulary_profile":"<name>"`), :575-582 (the
  `vocabularyProfile` setting bullet — precedence, trim, only-when-set, byte-identical default).
- integrations/pi/docs/client-api.md: :33 (`start({context, vocabularyProfile?})` row), :42-56
  ("The optional vocabulary_profile field" section — trim, precedence, old-daemon invalid_request),
  :84 (rule 7: default frame byte-identical).
- integrations/neovim/README.md: :455 (the `vocabulary_profile` setup option row — full semantics
  incl. the `vocab:<name>` caret badge, mis-typed-value warning-once, old-daemon refusal). (:310
  "vocabulary" is about the SPLICE failure-matrix vocabulary — unrelated, leave it.)
- integrations/neovim/doc/voice_typing.txt: :92-98 (the help entry).
→ All five surfaces describe the SAME contract as the matrix (adapter parity closed P1.M1.T4.S1).
VERDICT per surface = NO-CHANGE expected; the sweep VERIFIES each against the code (trim in index.ts;
badge in statusline.lua) and records no-change verdicts. Edit only if a claim contradicts the code.

## 5. config.toml — CORRECT (advertises the ABSENCE of a key)

config.toml:31-34: "# VOCABULARY — Personal vocabulary has NO config key by design — it lives in its
own CLI-managed store (…vocabulary.json; manage with `voicectl vocab`, pick per session with
`voicectl start --vocab` or an adapter's `vocabulary_profile`)." → matches PRD §4.5 ("vocabulary has
its own local store"). NO-CHANGE. Verify `grep -niE 'vocab|hotword' config.toml` shows only this
comment block (no `[vocabulary]` table, no key).

## 6. ACCEPTANCE.md row #15 — the ONE required edit

Insert after row #14 (:47) in the criteria table, SAME 4-column format (`| # | Criterion | Status |
Evidence |`), Status vocabulary per :556-558. Header (:3) says "criteria 1–13 plus the §4.2quinquies
media-ducking row" — stale (row 14 exists); update to "1–15". Draft:
`| 15 | **Personal vocabulary (§4.11):** … | **PARTIAL — T11a PASS · T11b PASS (automated, hermetic) · T11c NOT RUN (gpu_busy) — hint benefit NOT demonstrated on this model; explicit --instead-of corrections fully supported/tested** | T11a/T11b: every §4.11 sentence → test in plan/010_8767744c76e2/architecture/t11_coverage_matrix.md (test_vocabulary_store, test_voicectl_vocab, test_vocabulary_correct, test_prompt_engine, test_daemon_vocab, test_recorder_host, test_native_vocab_profile); T11c: plan/010_8767744c76e2/architecture/t11c_results.md (Status NOT RUN, reason gpu_busy, 2026-12-16; re-run when VRAM frees — NEVER fabricated) |`
Numbers/HEAD: take `git rev-parse --short HEAD` at implementation time; quote NO metric not in a record.

## 7. findings.md — append-only, only for PRD/spec inconsistencies found

Candidates to record (NOT fix — PRD is read-only): (a) PRD §4.11 workflow block shows
`voicectl vocab add 'CTranslate2' --profile linux` — README omits the `--profile` add example
(cosmetic; code supports it). (b) Any adapter-doc claim found contradicting the code during the
verify pass. If none: append a short "P1.M3.T1.S1 sweep: no new spec inconsistency" line so the
record shows the sweep happened.

## 8. Scope / disjointness

Files this task MAY edit: README.md (§Personal vocabulary EXCLUDING the T11c bullet :554-560),
tests/ACCEPTANCE.md (header + row #15), the four adapter docs (only on a verified contradiction),
plan/010_8767744c76e2/architecture/findings.md (append). NOT: PRD.md, tools/asr-lab/README.md (S1's),
config.toml (correct; and the key-set test pins it), any source/test file, tasks.json.
Validation: markdown — greps (row present; stale header gone; no "T11 PASS"; no vocab key in config.toml;
the five adapter surfaces still present) + `git diff --stat` confined to the intended files + an optional
re-run of the CLI examples under isolated HOME (bounded `timeout 20` each).

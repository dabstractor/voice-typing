# PRP — P1.M3.T3.S1: Reconcile README release behavior and hermetic test guidance

## Goal

**Feature Goal**: Make the root `README.md` the authoritative, truthful repo overview of the LANDED
bugfix-002 behavior (M1 + M2 Complete) and the hermetic CI leg (P1.M3.T2.S1, contract). Reconcile four
sections — **Dictation commands**, **Editor dictation**, **Configuration**, **Running the tests** — so
that: (1) seeded Start is described as newest-4 KiB-suffix → model token budget (223 for small.en) with
fail-closed `load_failed`; (2) the native-busy reply (`busy:true`, now uniform incl. `start-context`) is
documented; (3) native **Stop** (drains, splices, ends `stopped`) vs **Cancel** (discards the in-flight
utterance — NOT recoverable) vs **loss** (revokes, drains in-flight words into recovery-only,
`recoverable:true`) vs **shutdown** (`recoverable:false`, no hint, nothing survives restart) are stated
correctly with truthful restart guidance; (4) stricter config validation is documented; (5) reproducible
bounded CI/local test commands, tool requirements and test SCOPE are given without claiming mic/CUDA or
full-Pi qualification. Remove every stale unconditional-recovery promise; preserve valid unrelated claims.

**Deliverable**: `README.md` (ONLY this file), edited in the four sections above. No requirement source,
adapter doc, help text or `config.toml` is touched (those were Mode A with their owning work).

**Success Definition**:
- (a) Stale-phrase grep → zero: `ISO-639-1 code`; Cancel grouped with loss as "stay recoverable"; any
  "recover after restart"-style promise; any test claim of mic/CUDA/full-Pi qualification.
- (b) Presence grep → hits: `busy`, `4 KiB`, `223`, `load_failed`, `recoverable`, `finite`, `yue`,
  `native-editor-hermetic`, `VT_NVIM_PTY`, `VT_PI_NET`, `timeout -k`, `journey-driver`.
- (c) Every command/flag/file named in README exists and matches the landed interfaces (`ls` checks;
  `.venv/bin/voicectl --help` shows `--context-stdin`, `recover`, `session`).
- (d) Intra-README anchors resolve; tables/fences well-formed.
- (e) `git status --porcelain` → ` M README.md` only.

## User Persona / Why / What

**Target User**: the operator reading README to run editor dictation and the tests. **Pain**: README
currently implies Cancel keeps words recoverable, calls `language` "ISO-639-1", never documents the
`busy:true` reply or the shutdown non-durability, and has no CI/adapter-suite guidance. **Why**: this is
the changeset-level Mode B doc sync; PRD §4.8.1 C ("Do not claim text was definitely unapplied", "No
durable recovery promised after daemon restart") is a documentation contract too.

**What** — apply research §1 (items 1-5) and §2 to the line ranges in research §0:
- L97-103 bullet: keep `recover`/`session`/`--context-stdin`; add the uniform native-busy envelope and
  the seed-fit rule (4 KiB → 223-token newest suffix, no sentence cut, `load_failed` without arming,
  `send_context=false` workaround).
- L109-120: split the Stop/Cancel/loss sentence into three explicit behaviors + a shutdown sentence
  (`ended{shutdown, recoverable:false}`, no hint, memory-only recovery — "start again here"; restart
  does not bring words back).
- Configuration table L366-392 + validation note ~L399-423: fix `asr.language` row (faster-whisper
  codes incl. `yue`, `""` auto); extend `asr.compute_type` row with the accepted spellings + `float`
  alias; note durations finite/≥0, `min_chars ≥ 0`, `state_file` must be a string; state the
  TypeError/ValueError-at-load contract.
- Running the tests L629-640: ADD a "Hermetic CI and adapter suites" subsection per research §2
  (workflow, three legs with exact commands, local repro, tool pins, scope disclaimer) and the two
  adapter suite commands.

### Success Criteria
- [ ] (a)-(e) above all hold.
- [ ] Cancel is described as discarding the in-flight utterance; loss as recovery-only drain; shutdown as non-durable.
- [ ] Test section states scope: real clients vs production ControlServer + fake recorder host; no mic/CUDA/full Pi TUI.

## All Needed Context

### Context Completeness Check
_Pass._ Research §0 maps the exact line ranges; §1 enumerates each landed behavior with its source;
§2 gives the verbatim CI contract; §3 gives grep/`ls`/anchor gates. The implementer edits prose only.

### Documentation & References
```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M3T3S1/research/readme_reconciliation.md
  section: "ALL (§0 line map, §1 behaviors, §2 CI contract, §3 gates)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/native_lifecycle.md
  why: "Stop/Cancel/loss-drain/shutdown-hint semantics (BUG-002/003/005) — the prose source of truth."
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/prompt_and_config.md
  why: "4 KiB→223-token newest-suffix fit (BUG-001); the exact validation rules + CT2 compute-type
        spellings + faster-whisper language codes (BUG-004)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/hermetic_ci.md
  why: "What the journeys do and do NOT qualify (scope wording)."
- file: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M3T2S1/PRP.md
  why: "CONTRACT for the CI workflow: file name, timeout-minutes 20, three legs + env flags +
        `timeout -k 30s 300s`, deps (pytest/evdev/tokenizers only), Neovim 0.12.6 sha pin, Node 24,
        junit gate. README must match it verbatim."
  critical: "P1.M3.T2.S1 may still be landing — document its CONTRACT; preflight `ls` the files and
             if absent note it as 'lands with P1.M3.T2.S1' is NOT allowed in README; instead verify at
             implement time and only then keep the CI subsection."
- file: README.md  # the ONLY file edited (sections at L80, L107, L355, L627)
- file: voice_typing/config.py; voice_typing/ctl.py  # READ ONLY: confirm rules/flags before writing
```

### Current / Desired tree
`README.md` — MODIFIED only. No new files. No other edits.

### Known Gotchas
```
# CRITICAL #1 — README.md ONLY. config.toml comments, adapter READMEs, ctl --help were Mode A elsewhere.
# CRITICAL #2 — CANCEL ≠ LOSS. Cancel discards the in-flight utterance (not recoverable); loss drains
#   it recovery-only. Verify in voice_typing/daemon.py (native_cancel vs native_lost) before writing.
# CRITICAL #3 — NO UNCONDITIONAL RECOVERY PROMISES. Shutdown/restart = recoverable:false, memory wiped.
# CRITICAL #4 — DON'T OVERCLAIM TESTS. Scope: production ControlServer + fake recorder host + tripwire
#   backend; never "mic/CUDA verified" or "full Pi app qualified".
# CRITICAL #5 — VERIFY EVERY COMMAND/Filename AGAINST DISK before documenting (ls / --help, under timeout).
# GOTCHA #6 — anchor links: GitHub-style slugs (lowercase, punctuation dropped) — keep existing style.
```

## Implementation Tasks
```yaml
Task 1: PREFLIGHT — read README L80-145, L355-423, L627-end; grep daemon.py for native_cancel/
  native_lost/recoverable handling; `.venv/bin/voicectl --help` under timeout 15; ls the CI files
  (.github/workflows/native-editor-hermetic.yml, tests/test_native_editor_journeys.py,
  integrations/pi/test/journey-driver.ts, integrations/neovim/tests/journey_pty.lua). Record facts.
Task 2: EDIT Dictation commands (L97-103): busy envelope + seed-fit rule + load_failed + workaround.
Task 3: EDIT Editor dictation (L109-120): Stop / Cancel / loss / shutdown — four explicit behaviors,
  truthful restart guidance, daemon-authoritative notices.
Task 4: EDIT Configuration: fix language + compute_type rows; add validation paragraph (state_file str,
  durations finite ≥0, min_chars ≥0, TypeError/ValueError at load). Cross-check each rule with config.py.
Task 5: EDIT Running the tests: add "Hermetic CI and adapter suites" subsection (workflow, three legs
  with exact commands, local repro, pins, junit gate) + `npm test` / `run.sh` lines + scope disclaimer;
  keep the existing pytest hermeticity paragraph; restate "never bare pytest".
Task 6: VALIDATE (below). Iterate until clean.
```

## Validation Loop
```bash
cd /home/dustin/projects/voice-typing
# L1 stale (expect no output):
grep -nE 'ISO-639-1 code|Cancel[^.]*recoverable|recover[^.]*after (a )?restart' README.md
# L2 presence (expect hits):
grep -cE 'busy|4 KiB|223|load_failed|recoverable|finite|yue|native-editor-hermetic|VT_NVIM_PTY|VT_PI_NET|timeout -k|journey-driver' README.md
# L3 commands/files exist:
ls .github/workflows/native-editor-hermetic.yml tests/test_native_editor_journeys.py integrations/pi/test/journey-driver.ts
timeout 15 .venv/bin/voicectl --help | grep -E 'context-stdin|recover|session'
# L4 fences balanced (even) + anchors:
[ $(( $(grep -c '```' README.md) % 2 )) -eq 0 ] && echo fences-ok
grep -oE '\]\(#[a-z0-9-]+\)' README.md | sort -u   # eyeball vs headings
# L5 scope:
git status --porcelain   # only " M README.md"
```

## Final Validation Checklist
- [ ] L1 zero stale; L2 hits; L3 files/flags exist; L4 fences/anchors ok; L5 README only.
- [ ] Four behaviors (Stop/Cancel/loss/shutdown) each stated once, correctly.
- [ ] CI subsection matches P1M3T2S1 contract verbatim (timeouts, env flags, deps, pins, junit gate).
- [ ] Scope disclaimer present; no mic/CUDA/full-Pi claims.

## Anti-Patterns
- ❌ Don't edit anything but README.md. ❌ Don't promise recovery after restart or for Cancel.
- ❌ Don't invent commands — every flag/file verified on disk. ❌ Don't claim hardware/full-app qualification.
- ❌ Don't document CI legs if their files are absent at implement time — report instead.

**Confidence: 8/10.** Pure prose over fully-sourced facts; −2 for the CI files possibly still landing
in parallel and for minor judgment in wording/anchor slugs.

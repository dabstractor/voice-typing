# PRP — P1.M2.T4.S1: Refresh README.md across the changeset

## Goal

**Feature Goal**: Reconcile the top-level `README.md` into ONE consistent, honest release document
for the delta-009 changeset (opt-in contextual editor dictation). The README is **~90% fresh from
the prior delta** (bulk already labelled "retired lab archive"; `session`/`recover`/`hotkey`/
`--context-stdin`/block-vs-stream and media ducking already documented), so this is a **targeted
reconciliation sweep — NOT a rewrite** — fixing the twelve verified defects (D1–D12, research §2)
and adding the missing orientation/attribution/verification-status material that
`architecture/verification.md`'s Mode-B bullet mandates.

**Deliverable** (Mode B — `README.md` ONLY; no other file):
1. **Fix the command inventory** (D1/D2): thirteen commands incl. `hotkey`; `install.sh` prints a
   usage *subset* — this README is the full list.
2. **Distro-neutral prerequisites + optional systemd** (D3/D4/D10): daemon prerequisites stated
   neutrally (PortAudio, PipeWire, `uv`, Wayland `wtype` for default delivery, optional NVIDIA/CUDA
   with CPU fallback); the systemd user session is required only for the *supplied installer/service*
   (manual `voice-typing-daemon` runs are supported); `wl-copy` is needed ONLY for `session --copy`.
3. **One orientation list — "Four ways text reaches a field"** (D8/D9): generic stream / generic
   block (final-only, not paste) / focus context-only (`--context-stdin`, bounded fail-closed seed) /
   pinned native editors (Pi, Neovim, `voicectl hotkey` + `backend="auto"`), each linking to its
   detail section; plus a one-paragraph **recover vs session** contrast.
4. **"Verification status" subsection** (D6): the T10a/b/c/d ledger BY REFERENCE to
   `tests/ACCEPTANCE.md` — automated/hermetic PASS, Pi + stock Pi-Bolt PTY-qualified PASS, **T10c
   Neovim pending, T10d operator opt-in pending (checklist published by P1.M2.T3.S4)**. Verified
   behavior is distinguished from pending hardware/operator checks; no over-claiming.
5. **"Attribution and references" subsection** (D5): the two adapters reuse adapted UI pieces from
   **pi-voice-stt** (MIT, commit `1e134b9`) and **whisper.nvim** (MIT, commit `43b9317`; the
   reference is MIT OR Apache-2.0, MIT option relied on) as **development references only** — no
   reference checkout is required at install or runtime, license/attribution notices are preserved in
   `integrations/*/THIRD_PARTY_NOTICES.md`, and **system-wide dictation is separate from both**.
6. **De-time the test-count claim** (D7): phrase `test_daemon.py` as "expected to pass clean;
   compare any FAILED names to `tests/G1_BASELINE.md`'s CPU addendum" and cite the dated source
   instead of asserting a bare number.
7. **Bulk section** (D12): keep as migration + archived-lab links; verify every link resolves and no
   "how to enable bulk" instruction survives.

**Success Definition**:
- (a) `README.md` command inventory == `voice_typing/ctl.py::_COMMANDS` exactly (13 names, same
  spelling); `hotkey` appears in both the commands section and the upgrade note.
- (b) The five contract distinctions (generic stream, generic block, context-only, pinned native
  editors, recover-vs-`session --copy`) each have a locateable paragraph/list item.
- (c) Attribution statement present with both repo names, licenses, and "development reference only /
  not required at install or runtime"; a sentence that system-wide dictation stays separate.
- (d) Verification status mirrors `tests/ACCEPTANCE.md` row #14 cell-for-cell on PASS/pending (exact
      lowercase `pending` spelling); T10c
  Neovim and T10d are PENDING, never PASS.
- (e) Static checks all green: every intra-README anchor resolves; every backticked repo path
  exists; `timeout 15 .venv/bin/voicectl --help` lists the same commands the README documents;
  zero hits for stale terms (`enable bulk`, `delivery = "bulk-text"` as an instruction,
  `start-lite` as a working command).
- (f) `git status --short` shows ONLY `README.md` (plus `plan/`): no `tests/ACCEPTANCE.md`
  (S4 owns it), no `integrations/*/README.md` (Mode A per-feature), no `voice_typing/*`,
  `install.sh`, `config.toml`, or `PRD.md`. No service/config/binding was mutated and no
  socket-touching `voicectl` command was run.

## User Persona

**Target User**: (1) a new user deciding whether/how to install; (2) an existing user with Rev-1
(two-mode) bindings migrating; (3) a Pi/Neovim user wanting editor-scoped dictation; (4) the
maintainer reading release status honestly.

**Use Case**: Install → first dictation → (optional) adopt an editor adapter → understand what is
verified vs still pending on real hardware.

**User Journey**: Read prerequisites (neutral, with optional CUDA/systemd) → `./install.sh` →
`voicectl toggle` → read the orientation list to pick a delivery route → optionally install the Pi
or Neovim adapter → check "Verification status" before trusting a claim.

**Pain Points Addressed**: stale command lists (12 vs 13), systemd framed as mandatory, no
attribution for reused UI pieces, no single place explaining the four delivery routes or
recover-vs-session, and acceptance status that lives only in `tests/ACCEPTANCE.md`.

## Why

- **PRD §7 #14 + verification.md Mode-B**: "Mode B must run last … explicit distinctions for generic
  stream/block, focus context-only, pinned native editors, recovery vs ordinary copy, and label lab
  material as archive." The README is the release's single top-level overview.
- **Honesty gate**: T10c Neovim and T10d are pending; a README that implies "works everywhere"
  would violate PRD R.7's "never claim 'works on Wayland' from one row".
- **License hygiene**: adapted UI pieces from two MIT reference projects require preserved notices
  and a clear statement that no reference checkout is needed (already true in the THIRD_PARTY files;
  the top-level README must say so).

## What

Doc-only edits to `README.md` per Deliverable items 1–7 and research §2 D1–D12. The five contract
distinctions are added as an orientation list (research §3). Static checks only (research §4).

### Success Criteria

- [ ] D1/D2 fixed: "thirteen commands", `hotkey` listed; `install.sh` described as printing a subset.
- [ ] D3/D4/D10 fixed: neutral prerequisites; systemd optional; `wl-copy` scoped to `session --copy`.
- [ ] D8/D9 fixed: orientation list + recover-vs-session contrast present.
- [ ] D6 fixed: "Verification status" subsection mirroring ACCEPTANCE row #14 (Neovim + T10d `pending`).
- [ ] D5 fixed: "Attribution and references" subsection (pi-voice-stt, whisper.nvim, MIT, dev-only).
- [ ] D7 fixed: no timeless bare test-count assertion.
- [ ] Optional systemd stop + user-owned mappings verified-and-kept (L83-84, L114), cross-linked from
      Install/requirements, and consistent with the `voicectl --help` epilog.
- [ ] D-config/troubleshooting: `## Configuration` (every key ↔ config.toml, Default column equal;
      delivery only `stream-edit`, `bulk-text` retired) and `## Troubleshooting` (incl. Bulk delivery
      (retired), wedged-socket stop) reviewed — "reviewed, N edits" recorded in the task notes.
- [ ] D11/D12 verified-clean: no `hypr-binds.conf` refs; bulk = migration + archive links, all resolve.
- [ ] All static checks green (Success Definition e); only `README.md` modified.

## All Needed Context

### Context Completeness Check

_Pass._ The research note lists every defect with README line numbers and the fix, the exact T10
ledger to mirror, the five distinctions to write, the two attribution sources (with licenses and
commits from the live THIRD_PARTY files), and runnable static checks. A writer with no repo
knowledge can apply each fix from the note alone.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/P1M2T4S1/research/readme_reconciliation_findings.md
  why: "§2 D1-D12 defect table (line-numbered fixes). §1 the T10 ledger to mirror. §3 the five
        distinctions. §4 static checks. §5 do-not list."
  section: "ALL."

- file: README.md                       # THE file being edited (737 lines, 30 headings)
  why: "L11-18 Requirements; L20-44 Install; L80-115 commands (fix count/hotkey); L117-160 editor
        dictation (add orientation list + attribution + verification status); L163-200 hotkey
        router; L204-224 upgrade note (add hotkey; keep toggle-lite/start-lite migration text);
        L361-394 bulk archive + session recovery (verify links); L698-737 tests (de-time the count)."
  gotcha: "Do NOT restructure headings that other docs deep-link (#editor-dictation-integrationspi-
           integrationsneovim, #bulk-text-delivery-retired-lab-archive, #session-recovery-voicectl-
           session, #streaming-dictation, #wrong-microphone, #model-lifecycle--vram,
           #backspace-cancel-erase-the-in-flight-fragment, #dictation-commands-and-optional-shortcuts,
           #media-ducking-while-listening). Keep the slugs stable."

- file: voice_typing/ctl.py            # READ-ONLY: _COMMANDS @107-120 = the 13-name inventory
  why: "Single source of truth for the command list. Also _ALIASES @134 ('toggle-lite' → 'toggle'),
        deliberately undocumented; 'start-lite' is NOT an alias → exit 64."
  gotcha: "`hotkey` is a real command (@109) — the README's 'twelve' is wrong."

- file: tests/ACCEPTANCE.md            # READ-ONLY (S4 owns the T10d section + row #14)
  why: "Row #14 is the ledger README mirrors: T10a 311/311, T10b 167/167 PASS; T10c Pi + Pi-Bolt
        PASS (S2); T10c Neovim pending (S3); T10d pending — checklist published (S4). Reference the
        section names, never re-count."
  critical: "Mirror PASS/PENDING wording; never upgrade a PENDING. If S4's T10d section is not yet
             on disk, describe T10d as 'operator checklist (P1.M2.T3.S4), pending' by reference."

- file: integrations/pi/THIRD_PARTY_NOTICES.md      # READ-ONLY: attribution source
  why: "pi-voice-stt (MIT, commit 1e134b9, v0.11.0); 'development reference only — not required at
        install or at runtime, and no code path reads it'."
- file: integrations/neovim/THIRD_PARTY_NOTICES.md  # READ-ONLY: attribution source
  why: "whisper.nvim (commit 43b9317; MIT OR Apache-2.0, MIT relied on); same dev-only statement,
        tripwire-enforced by tests/ui_test.lua."

- file: install.sh                     # READ-ONLY
  why: "L209-213: the installer prints an 8-command usage SUBSET (toggle|start|stop|status|cancel|
        session|recover|quit) + session/recover notes. README must say the installer prints a
        subset and this file is the full list (D2)."

- docfile: plan/009_ef3b49b0fc0d/architecture/verification.md   # the Mode-B mandate
  why: "Final bullet: the exact distinctions and installation-guidance split this task implements."
- docfile: plan/009_ef3b49b0fc0d/P1M2T3S4/PRP.md               # the PARALLEL CONTRACT
  why: "Produces the T10d checklist section + row #14 in tests/ACCEPTANCE.md. Consume by
        reference; never edit that file."

# CONTEXT — verified-clean, no fix needed: hypr-binds.conf is gone and unreferenced (D11); the bulk
# section is already migration + archive (D12). DO NOT TOUCH: tests/ACCEPTANCE.md,
# integrations/*/README.md, PRD.md, voice_typing/*, install.sh, config.toml.
```

### Current Codebase tree (relevant slice)

```bash
README.md                                  # EDIT (the only file this task writes)
voice_typing/ctl.py                        # READ: _COMMANDS (13) @107-120, _ALIASES @134
tests/ACCEPTANCE.md                        # READ: row #14 (the T10 ledger)
integrations/pi/THIRD_PARTY_NOTICES.md     # READ: pi-voice-stt MIT @1e134b9
integrations/neovim/THIRD_PARTY_NOTICES.md # READ: whisper.nvim MIT @43b9317
integrations/{pi,neovim}/README.md         # READ (Mode A, per-feature — NOT edited here)
install.sh                                 # READ: L209-213 usage subset
plan/009_ef3b49b0fc0d/architecture/verification.md   # READ: Mode-B mandate
```

### Desired Codebase tree

```bash
README.md   # MODIFIED in place: D1-D12 fixes + 3 new subsections (orientation, verification
            # status, attribution). Headings that are deep-link anchors keep their slugs.
# Nothing else changes.
```

### Known Gotchas of our codebase & Library Quirks

```bash
# CRITICAL #1 — DO NOT run `voicectl status` or ANY socket command: AGENTS.md Rule 2 assumes a
#   live operator service. The ONLY safe CLI check is `timeout 15 .venv/bin/voicectl --help`
#   (argparse-only, no socket). Never start/stop/restart the unit; never edit config.toml or
#   any binding file. This task mutates NOTHING but README.md.
#
#   UNTRACKED FILES FROM PARALLEL TASKS ARE EXPECTED AND ARE NOT YOURS: `integrations/neovim/tests/*`
#   (e.g. t10c_wired.lua), `tests/nvim_t10c_pty.py`, `tests/test_neovim_adapter_limits.py`, and
#   `plan/…/agents/impl-*.json` belong to the S3/S4 tasks running concurrently. NEVER rm, stash,
#   `git add`, or `git clean` them. The scope guard (Level 4) filters out `??` lines for exactly
#   this reason — judge yourself only on TRACKED modifications.

# CRITICAL #2 — Anchor stability: other docs deep-link README slugs (e.g.
#   #editor-dictation-integrationspi-integrationsneovim, #bulk-text-delivery-retired-lab-archive,
#   #session-recovery-voicectl-session). Add NEW content as subsections (###) or paragraphs; do
#   NOT rename existing headings. GitHub slugs: lowercased, spaces→'-', punctuation dropped — so
#   "Editor dictation (integrations/pi, integrations/neovim)" → ...integrationspi-integrationsneovim.

# CRITICAL #3 — The command count is 13, not 12: ctl.py _COMMANDS @107-120 includes `hotkey`
#   (@109). Fix L209-212 ("twelve commands in total") AND the commands section. `toggle-lite` is
#   a migration ALIAS (undocumented by design, may be removed); `start-lite` exits 64 — keep that
#   text exactly (L218-222).

# CRITICAL #4 — tests/ACCEPTANCE.md is owned by the parallel S4 (T10d section + row #14) and S3
#   (Neovim T10c). READ it; NEVER edit it. README cites it by section name. T10c Neovim = pending,
#   T10d = pending — never write PASS for either. Never cite Rev-4 G5/G6 lab logs as T10 evidence.
#   The ledger prints LOWERCASE `pending` inside a bold status cell (row #14: "**PARTIAL — T10a/b
#   PASS …; T10c Neovim pending (S3); T10d pending (S4)**"). The README status cells MUST use that
#   exact spelling (PASS / pending) so the Level-3b case-sensitive, row-anchored greps can fail.

# CRITICAL #5 — Attribution facts come ONLY from the two THIRD_PARTY_NOTICES.md files (licenses,
#   commits). Quote them; do not paraphrase licenses. State: dev reference only; not required at
#   install or runtime; notices preserved; system-wide dictation is separate from both adapters.

# CRITICAL #6 — De-time test counts: do not assert "N passed" as a standing fact. Say test_daemon.py
#   is expected clean and that any FAILED name is compared to tests/G1_BASELINE.md's CPU addendum;
#   cite the dated ACCEPTANCE section for numbers.

# CRITICAL #7 — Full paths + timeouts even for doc checks: `timeout 15 .venv/bin/voicectl --help`.
#   zsh aliases bare python/pytest. No ruff/mypy exist; pytest is not needed for a docs-only task
#   (the static checks below ARE the gate).

# GOTCHA #8 — Every backticked repo path in README must exist (static check). Currently all do,
#   including tests/D1_DUCK_EVIDENCE.md, tests/G6_GRADUATION.md, tests/g6_assessment.py,
#   tools/lab-tests/rev4, voice_typing/focus.py, voice_typing/status.sh. Any NEW path you cite
#   (tests/ACCEPTANCE.md, integrations/*/THIRD_PARTY_NOTICES.md) exists too — keep it that way.
```

## Implementation Blueprint

### Data models and structure

None (documentation only).

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: FIX command inventory (D1/D2) — README L80-115 + L204-224
  - Commands section: ensure all 13 are named: toggle, hotkey, start, toggle-block, toggle-stream,
    start-block, start-stream, stop, status, quit, cancel, session, recover (cross-check ctl.py
    _COMMANDS @107-120). Add a one-line `voicectl hotkey` entry (router: nvim native | tmux |
    keystrokes — link #one-key-for-tmux-and-nvim-voicectl-hotkey--backend-auto).
  - Upgrade note L209-212: "twelve commands in total (...)" → "thirteen commands in total" and add
    `hotkey` to the parenthesized list. Keep the toggle-lite alias / start-lite exit-64 text as is.
  - Add one sentence: `install.sh` prints a short usage subset; this README is the full list.

Task 2: PREREQUISITES + install framing (D3/D4/D10) + user-owned mappings & optional out-of-band stop
        — README L11-44, L83-84, L114
  - Requirements: lead with distro-neutral items (Linux; PipeWire; PortAudio system lib; `uv`;
    `wtype` + a compositor with virtual-keyboard-v1 for default delivery; optional NVIDIA/CUDA with
    automatic CPU fallback). Then: "systemd user session — only for the supplied installer/service;
    you can also run `.venv/bin/voice-typing-daemon` directly." Add: "`wl-copy` — only if you use
    `voicectl session --copy`."
  - Install step 1: keep Arch's `pacman -Q portaudio` as ONE example, phrased as an example.
  - OPTIONAL SYSTEMD STOP + USER-OWNED MAPPINGS (item LOGIC; content ALREADY present — verify, keep,
    and cross-link, do not rewrite): (a) L83-84 "The project does not ship or modify desktop
    keybindings" — bindings are user-owned: bind `voicectl` commands in your own compositor/launcher;
    (b) L114 "If the control socket stops responding, `systemctl --user stop voice-typing` bypasses
    it" — the optional out-of-band stop for a wedged socket (and `start` to resume). Add ONE sentence
    to the Install/requirements text linking both ideas (bindings are user-owned; the out-of-band stop
    exists). Cross-check against the `voicectl --help` epilog, which already prints:
    `keybinds are user-owned: this tool installs no shortcut — bind commands in your` and
    `systemctl --user stop voice-typing stops the installed user unit out of band` (read it live
    with `timeout 15 .venv/bin/voicectl --help` — argparse-only, no socket).
  - Also verify D2's statement lands here: `install.sh` step 7 "does not install keyboard bindings" and
    prints a usage SUBSET (8 commands, install.sh L209-213); this README is the full list.

Task 3: ORIENTATION LIST (D8/D9) — add as the FIRST paragraph(s) of "## Editor dictation" (after
        the heading, before the current intro), keeping the heading slug stable
  - "Four ways text reaches a field" numbered list (research §3 items 1-5), each linking to its
    detail section: #streaming-dictation, the commands section, the context-stdin paragraph,
    #editor-dictation…, and the hotkey router table.
  - One recover-vs-session contrast paragraph (recover = unconfirmed words of an ENDED native
    session, memory-only, no --copy; session = last COMPLETED generic dictation, --copy needs wl-copy).

Task 4: VERIFICATION STATUS (D6) — add "### Verification status" subsection at the END of
        "## Editor dictation" (after the hotkey router, before "## Upgrading")
  - A compact table mirroring ACCEPTANCE row #14 with ONE gate per row and the status cell spelled
    EXACTLY as the ledger prints it — `PASS` / `pending` (lowercase) inside `**…**`, `|`-delimited:
    T10a **PASS** (hermetic) · T10b **PASS** (hermetic) · T10c Pi + stock Pi-Bolt **PASS** (isolated
    PTYs) · T10c Neovim **pending** (P1.M2.T3.S3) · T10d operator opt-in **pending** — checklist
    published in tests/ACCEPTANCE.md (P1.M2.T3.S4). Level 3b asserts this table case-sensitively
    (positive + negative), so do not paraphrase the cell (no "PENDING", no "not yet run").
  - One sentence: automated/hermetic + PTY evidence does not equal operator-hardware acceptance;
    see tests/ACCEPTANCE.md for the dated record and the opt-in checklist.
  - Scope L142 "Verified on upstream Pi and Pi-Bolt" to the isolated-PTY T10c evidence.

Task 5: ATTRIBUTION (D5) — add "### Attribution and references" subsection right after
        Verification status
  - pi-voice-stt (MIT, commit 1e134b9) → integrations/pi; whisper.nvim (MIT, commit 43b9317;
    reference dual-licensed MIT OR Apache-2.0, MIT relied on) → integrations/neovim. "Development
    reference only — no reference checkout is required at install or runtime; license/attribution
    notices are preserved in integrations/*/THIRD_PARTY_NOTICES.md. System-wide dictation is
    separate from both adapters and works without them."

Task 6: TESTS section de-time (D7) — README L698-710
  - Replace the bare "291 passed / 0 failed as of 2026-11-28" with: expected to pass clean; compare
    any FAILED name to tests/G1_BASELINE.md's CPU addendum; dated numbers live in
    tests/ACCEPTANCE.md (T10a/b + generic regression gate section). Keep the hermetic-CI section.

Task 7: CONFIG + TROUBLESHOOTING SWEEP (item LOGIC: "requirements/install/commands/CONFIG/
        TROUBLESHOOTING/tests") — README L416-494 (`## Configuration` + `### Voice-activity constants
        are NOT config keys`) and L522-592 (`## Troubleshooting`, incl. `### Bulk delivery (retired)`
        L579). These are reviewed for drift; EDIT ONLY IF A STATEMENT IS STALE, otherwise leave
        unchanged. Checks:
  - Every key in the config table resolves to a real field: for each `section.key` in the table,
    confirm it exists in `config.toml` (the self-documenting default) and that the README's Default
    column equals the value in `config.toml` (the lockstep pair is tested by
    `tests/test_config_repo_default.py`; the README is the third copy and can drift).
    `grep -nE '^\| `[a-z]+\.[a-z_]+`' README.md` lists the table rows; compare to
    `grep -nE '^[a-z_]+ *=' config.toml` per section.
  - `output.delivery`: README says ONLY `"stream-edit"` is accepted and `"bulk-text"` is RETIRED
    (config-load `ValueError`, daemon refuses to start). Confirm the table row and the
    `### Bulk delivery (retired)` troubleshooting entry both say this and that NO row instructs the
    reader to set `delivery = "bulk-text"`.
  - Context-start exit rules: the README's `--context-stdin` paragraph (fail-closed `load_failed`,
    `recoverable:false`, 4 KiB / 223-token bounds) matches `voicectl --help`.
  - Wedged-socket guidance in Troubleshooting agrees with L114 and the epilog: the out-of-band stop is
    `systemctl --user stop voice-typing` (then `start` to resume).
  - RECORD in the task notes which sections were reviewed (Configuration, Voice-activity constants,
    Troubleshooting × each ###, Bulk delivery (retired)) and the edit count (expected: 0–small).

Task 8: VERIFY D11/D12 + STATIC CHECKS (research §4) — run all; fix anything red
  - Anchor check, repo-path check, `timeout 15 .venv/bin/voicectl --help` vs README commands,
    stale-term grep, the row-by-row ledger diff (Level 3b), and the TRACKED-modification scope guard
    (Level 4 — foreign untracked files are NOT yours; never remove them).
```

### Implementation Patterns & Key Details

```markdown
<!-- Orientation list shape (Task 3) — keep the H2 slug unchanged -->
## Editor dictation (integrations/pi, integrations/neovim)

**Four ways text reaches a field** (pick one; details in the sections linked):
1. **Generic stream** — `toggle` / `start` / `toggle-stream` / `start-stream`: system-wide
   injection, live typed partials, minimal-diff revision → [Streaming dictation](#streaming-dictation)
2. **Generic block** — `toggle-block` / `start-block`: same injection, FINAL-ONLY typing (not paste).
3. **Focus context-only** — `voicectl start… --context-stdin <file>`: generic injection, but the
   ASR context is seeded from a file/stdin (for editors without an adapter). Bounded 4 KiB read,
   trimmed to the model's prompt budget; fail-closed (`load_failed`) if the seed can't be proven to fit.
4. **Pinned native editors** — `integrations/pi`, `integrations/neovim`, or `voicectl hotkey` with
   `backend = "auto"`: the editor owns the session; verified, undoable splices at the caret;
   Stop always drains, Cancel discards, target loss is recovery-only.

**Recover vs session:** `voicectl recover [ID]` prints the UNCONFIRMED words of an ENDED native
editor session (memory-only, never re-inserted, no `--copy`). `voicectl session` prints the last
COMPLETED generic dictation; `--copy` stages it to the Wayland clipboard (needs `wl-copy`).
```

### Integration Points

```yaml
DOCS (Mode B):
  - README.md ONLY. Deep-link anchor slugs preserved (CRITICAL #2).
CONSUMED (read-only):
  - voice_typing/ctl.py::_COMMANDS (13 names) — the inventory lockstep.
  - tests/ACCEPTANCE.md row #14 + the S4 T10d section — the verification ledger (by reference).
  - integrations/{pi,neovim}/THIRD_PARTY_NOTICES.md — attribution facts.
  - install.sh L209-213 — the usage subset statement.
NOT TOUCHED:
  - tests/ACCEPTANCE.md (S4), integrations/*/README.md (Mode A), PRD.md, voice_typing/*,
    install.sh, config.toml, systemd unit, any bindings. No service action; no socket CLI calls.
```

## Validation Loop

> Docs-only: the gate is STATIC checks (no pytest, no service, no socket). Full paths + timeouts.

### Level 1: Command inventory lockstep

```bash
cd /home/dustin/projects/voice-typing
timeout 15 .venv/bin/voicectl --help        # argparse-only; safe. Lists the real command set.
grep -nE "thirteen|twelve" README.md         # → "thirteen", no "twelve"
grep -c "hotkey" README.md                   # ≥ 3 (commands section, upgrade note, router)
```

### Level 2: Links, anchors, and cited paths

```bash
cd /home/dustin/projects/voice-typing
# (a) every backticked repo path exists:
grep -oE '`(tests|voice_typing|tools|integrations|systemd)/[A-Za-z0-9_./-]+`' README.md | tr -d '`' | sort -u \
  | while read p; do [ -e "$p" ] || echo "MISSING $p"; done          # → no output
# (b) every intra-README anchor resolves to a heading slug:
grep -oE '\]\(#[a-z0-9-]+\)' README.md | sed -E 's/\]\(#(.*)\)/\1/' | sort -u > /tmp/vt_anchors.txt
grep -E '^#+ ' README.md | sed -E 's/^#+ //' | tr 'A-Z' 'a-z' | sed -E 's/[^a-z0-9 -]//g; s/ /-/g' > /tmp/vt_slugs.txt
while read a; do grep -qx "$a" /tmp/vt_slugs.txt || echo "BROKEN ANCHOR #$a"; done < /tmp/vt_anchors.txt
rm -f /tmp/vt_anchors.txt /tmp/vt_slugs.txt                                 # tmpfs hygiene
# → no MISSING, no BROKEN ANCHOR
```

### Level 3: Content assertions (the contract distinctions + honesty)

```bash
cd /home/dustin/projects/voice-typing
F=README.md
grep -qiE "pi-voice-stt" $F && grep -qiE "whisper\.nvim" $F && grep -qiE "development reference" $F && echo "attribution OK"
grep -qiE "not required at (install|the install)|no reference checkout" $F && echo "dev-only OK"
grep -qiE "system-wide dictation is separate|separate from both" $F && echo "separation OK"
grep -qiE "wl-copy" $F && grep -qiE "session --copy" $F && echo "clipboard dep OK"
grep -qiE "systemd user session.*(only|optional)|run .*voice-typing-daemon directly" $F && echo "systemd optional OK"
grep -qiE "final-only" $F && grep -qiE "context-stdin" $F && grep -qiE "recover" $F && echo "distinctions OK"
# user-owned mappings + optional out-of-band stop (Task 2):
grep -qE 'user-owned|does not ship or modify desktop keybindings' $F \
  && grep -qE 'systemctl --user stop voice-typing' $F && echo "mappings + oob stop OK"
# NO stale terms:
grep -nE "enable bulk|set .*delivery *= *\"bulk-text\" *to|start-lite.*(works|alias)" $F     # → no output
```

### Level 3b: Verification-status ledger lockstep (each check CAN fail — case-SENSITIVE, row-anchored)

The README's prose already contains 5 case-insensitive hits for `pending` (e.g. "drops the pending
fragment") and 0 uppercase `PENDING`. So NEVER use `-i pending` as the assertion — it is satisfied
before Task 4 is written. The ledger (`tests/ACCEPTANCE.md` row #14, line 47) prints **lowercase
`pending`** inside a `**…**` status cell. Therefore: normalize BOTH sides to one spelling by
writing the README table cells EXACTLY as the ledger prints them (the README status column MUST use
`PASS` / `pending` — lowercase — inside a `**…**` bold cell, one gate per row, `|`-delimited),
and match case-sensitively on that exact form.

```bash
cd /home/dustin/projects/voice-typing
F=README.md

# (1) POSITIVE — the two pending rows exist, row-anchored, case-sensitive. Both must print OK.
#     Shape required in the README table:  | T10d — operator opt-in | **pending** — checklist published … |
#     and                                | T10c Neovim | **pending** (P1.M2.T3.S3) |
grep -qE 'T10d[^|]*\| *\**pending' $F \
  && grep -qE 'T10c[^|]*Neovim[^|]*\| *\**pending' $F && echo "pending rows OK"
#     (If you chose a different exact spelling in the README cell, change BOTH greps to match it —
#      the point is a case-sensitive, row-anchored match that fails the moment the cell is removed
#      or flipped. Do NOT relax to -i.)

# (2) NEGATIVE — MUST PRINT NOTHING. Any output = a pending gate was written as PASS (over-claim):
grep -nE '(T10c[^|]*Neovim|T10d)[^|]*\| *\**PASS' $F

# (3) POSITIVE — the three PASS gates are present as PASS (a PENDING flip here would be a regression
#     against the landed evidence):
grep -qE 'T10a[^|]*\| *\**PASS' $F && grep -qE 'T10b[^|]*\| *\**PASS' $F \
  && grep -qE 'T10c[^|]*Pi[^|]*\| *\**PASS' $F && echo "pass rows OK"

# (4) MECHANICAL ROW-BY-ROW DIFF vs the ledger — print BOTH for an expected-vs-actual comparison and
#     paste the output into the task notes. The README's per-gate cells must agree gate-by-gate with
#     this status cell (PASS/pending per T10a, T10b, T10c-Pi, T10c-Neovim, T10d):
echo "--- LEDGER (tests/ACCEPTANCE.md row 14 status cell) ---"; sed -n '47p' tests/ACCEPTANCE.md | awk -F'|' '{print $4}'
echo "--- README verification-status rows ---"; grep -nE 'T10[abcd]' $F
#     Note: line 47 is the ledger row at research time; if S4 reflows ACCEPTANCE.md, re-locate it with
#     grep -nE '^\| 14 \|' tests/ACCEPTANCE.md and use that line. Mirror, never re-count.
```

### Level 4: Scope guard — TRACKED modifications ONLY (foreign untracked files are NOT yours)

```bash
cd /home/dustin/projects/voice-typing
# Drop ALL untracked entries (?? lines): parallel tasks (S3 Neovim T10c, S4 T10d) legitimately add
# untracked files — e.g. integrations/neovim/tests/t10c_wired.lua, tests/nvim_t10c_pty.py,
# tests/test_neovim_adapter_limits.py, plan/…/agents/impl-*.json — and more may appear while they run.
# ONLY the tracked-modification set is yours:
git status --short | grep -v '^??' | grep -v ' plan/'
# → EXACTLY one line:  " M README.md"   (nothing else)
# Confirm NO service/config/code mutation by this task:
git diff --stat -- config.toml systemd install.sh voice_typing tests integrations   # → empty
# NEVER rm, stash, git add, or git clean any untracked file you did not create. This task creates
# NO new files outside plan/; it only modifies README.md.
```

## Final Validation Checklist

### Technical Validation
- [ ] Level 1: `voicectl --help` agrees with README; "thirteen" commands; `hotkey` present.
- [ ] Level 2: no MISSING cited path; no BROKEN anchor (all 9 existing deep-link slugs preserved).
- [ ] Level 3: all content assertions print OK (incl. mappings + out-of-band stop); stale-term grep empty.
- [ ] Level 3b: both `pending` rows match case-sensitively; the negative PASS grep prints NOTHING;
      the three PASS rows are present; the row-by-row ledger diff (expected vs actual) is pasted
      into the task notes.
- [ ] Level 4: TRACKED modifications == exactly ` M README.md`; no diff under config/systemd/install/
      code; no foreign untracked file was removed, stashed, added, or cleaned.

### Feature (Documentation) Validation
- [ ] D1/D2: 13-command inventory; installer described as printing a subset.
- [ ] D3/D4/D10: distro-neutral prerequisites; systemd optional; `wl-copy` scoped to `session --copy`.
- [ ] D8/D9: orientation list (generic stream / block / context-only / native editors) + recover-vs-session.
- [ ] D6: Verification status mirrors ACCEPTANCE row #14 cell-for-cell (PASS / pending spelling); T10c
      Neovim and T10d are `pending`, never PASS (Level 3b negative grep is empty); no over-claim.
- [ ] D5: Attribution (pi-voice-stt MIT, whisper.nvim MIT; dev reference only; system-wide separate).
- [ ] D7: no timeless bare test count; G1_BASELINE comparison rule stated.
- [ ] D11/D12: no `hypr-binds.conf`; bulk = migration + archive, links resolve.

### Code Quality / Scope Validation
- [ ] Only `README.md` modified; headings that are anchors kept their slugs; new content is added
      as subsections/paragraphs, not renames.
- [ ] No service start/stop/restart; no socket `voicectl` call; no config/binding mutation.
- [ ] No foreign untracked file (parallel S3/S4 work) was removed, stashed, added, or cleaned.

### Forbidden-Operations Compliance
- [ ] `PRD.md`, `**/tasks.json`, `**/prd_snapshot.md`, `.gitignore` NOT modified.
- [ ] `tests/ACCEPTANCE.md` (S4) and `integrations/*/README.md` (Mode A) NOT modified.

---

## Anti-Patterns to Avoid

- ❌ Don't rewrite the README from scratch — it is ~90% fresh; apply the D1–D12 fixes surgically.
- ❌ Don't rename existing headings — other docs deep-link their slugs (CRITICAL #2).
- ❌ Don't say "twelve commands" or omit `hotkey` — the inventory is 13 (CRITICAL #3).
- ❌ Don't claim `install.sh` prints the full command list — it prints an 8-command subset.
- ❌ Don't write PASS for T10c Neovim or T10d, or cite Rev-4 G5/G6 lab logs as T10 evidence. The
  README status cells must spell the ledger exactly (`PASS` / `pending`) so the case-sensitive
  Level-3b checks can fail — never use `-i pending` as an assertion (README prose already matches it 5×).
- ❌ Don't rm, stash, `git add`, or `git clean` untracked files you did not create — the Neovim T10c
  (`integrations/neovim/tests/*`, `tests/nvim_t10c_pty.py`, `tests/test_neovim_adapter_limits.py`) and
  `plan/…/agents/impl-*.json` files belong to parallel tasks. The scope guard counts TRACKED mods only.
- ❌ Don't skip the Configuration and Troubleshooting sections — item LOGIC names them explicitly;
  review every key against config.toml and every troubleshooting step against `voicectl --help`,
  record "reviewed, N edits", and change nothing that is still accurate.
- ❌ Don't edit `tests/ACCEPTANCE.md` or the adapter READMEs — S4 / Mode A own them.
- ❌ Don't run `voicectl status` or any socket command, or start/stop the unit — only
  `voicectl --help` is safe (CRITICAL #1).
- ❌ Don't paraphrase licenses or invent attribution facts — quote the THIRD_PARTY notices.
- ❌ Don't assert a standing test count ("291 passed") — state the comparison rule + dated source.
- ❌ Don't frame systemd, CUDA, or `wl-copy` as hard requirements — each is optional/scoped.
- ❌ Don't add external services or new external links beyond the two already-licensed reference repos.

---

**Confidence Score: 9/10**. Every defect is located with line numbers and a concrete fix, the T10
ledger to mirror is read verbatim from the live `tests/ACCEPTANCE.md`, the attribution facts come
straight from the on-disk notices, and the validation is fully static (anchor/path/help greps) with
zero risk to the operator's service. Residual risk (−1): the parallel S3/S4 may land
Neovim-T10c/T10d text between research and implementation — the PRP handles this by mirroring
PASS/pending **by reference** and re-reading row #14 at implementation time before writing.

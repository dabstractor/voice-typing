# T10d record — inputs gathered for P1.M2.T3.S4 (2026-11-28)

Doc-only task. Sources read (all read-only): PRD.md L587 (T10d law) + L606 (§7 #14),
plan/009_ef3b49b0fc0d/architecture/verification.md (T10d opt-in row + bounds),
tests/ACCEPTANCE.md (394 lines; criteria table rows at L29-48; S1 section at L293-394),
sibling PRPs P1M2T3S1/S2/S3 (Goal/Deliverable), README.md L97-132 (operator commands).

## Law (verbatim sources)
- PRD L587 T10d checks: Pi mid-draft Stop+Undo; external-editor open during delayed final →
  loss warning, no write either editor, recover if accepted; Neovim after unsaved edits →
  insertion stays, not auto-saved; close Neovim mid-dictation → late final cannot land in Pi,
  warning/recover; explicit Pi restart; tmux pane isolation; same resident recorder on a warm
  Pi→Neovim sequence. "Installed service used for this opt-in smoke only; no automatic restart."
- verification.md T10d row: record in tests/ACCEPTANCE.md; if no hardware/operator run, mark
  exact checks pending + status of automated evidence; don't claim acceptance; don't run Rev 4
  gates/GPU/desktop labs (test_idle_and_gpu.sh, e2e_virtual_mic.sh, G5/G6, paste-lab, im-lab).
- PRD §7 #14: "T10a–c must pass and T10d results (including any unverified hardware
  acceptance) must be reported before claiming completion."

## Existing ACCEPTANCE.md state (HEAD 48e339f)
- Row #14 (single table line) Status cell today: `**PARTIAL — T10a/b PASS (automated, hermetic);
  T10c/d pending**`. S2 AND S3 both edit this same row (T10c clause) and both append a dated
  T10c section → S4 must be cell-append + EOF-append, re-reading the file right before editing.
- S1 section heading (exists): `## T10a/b + generic regression gate (P1.M2.T3.S1, 2026-11-28 @
  HEAD `8ab3fb3`)` — T10a 311/311, T10b 167/167, GEN 125/127 (2 stale install.sh doc-pin
  needles in test_systemd_unit.py, classified non-blocking, owner = next installer-docs task),
  daemon 271/291 = exact G1 20-name inventory, zero NEW/GONE/skips. S4 cites by heading,
  never re-runs, never restates counts as its own.
- S2/S3 T10c sections: PLANNED, not landed at research time (dirs untracked, S2 Implementing,
  S3 Ready). S4 must reference them by planned title with an "if absent → 'not yet recorded'"
  rule and must never invent their results.

## Operator surfaces the checklist cites (README L97-132)
- `voicectl recover [ID]` — unconfirmed text of an ENDED native session.
- `timeout 15 .venv/bin/voicectl status` — only liveness poll; phase/models_loaded.
- Pi adapter: `voice-start`/`voice-stop`/`voice-cancel`, `[start]`/`[stop]`/`[cancel]` border
  controls, opt-in shortcuts; `/voice-stop` only in an empty draft; external-editor action is
  the user's own `app.editor.external` keybinding (S2 PRP gotcha #4).
- Neovim adapter: `:VoiceTyping` command + user-owned `<Plug>VoiceTyping*` mappings, no defaults.
- Native Stop always drains (one undoable edit); Cancel/target loss apply nothing, words recoverable.

## Decision
Default status for every T10d row = `PENDING (operator run not performed)`. Operator evidence
flips a row only when explicitly supplied in the impl brief or a file under research/.
No subagents used: inputs were fully located by direct reads within the tool budget.

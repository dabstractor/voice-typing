# PRP — P1.M5.T1.S1: Sync README.md, adapter manuals and config comments to the shipped changeset (Mode-B docs)

## Goal

**Feature Goal**: Make the user-facing documentation **consistent with HEAD** after bug-fix round
003: document the personal-vocabulary feature (PRD §4.11, BUG-005), the `voicectl` usage table and
exit-code contract (0/1/2/**64**, BUG-009), the socket-cancel full rewind (BUG-004), the focus-router
rules and refusals (legacy `backend="tmux"` → `"ydotool"`, opt-in `output.tmux_pane_seed`, ambiguity +
socket-less nvim + Normal-mode refusals — BUG-001/002/003/007/008), in the five docs that are the
product's only reference material. Docs ONLY — no code, no tests.

**Deliverable** (MODIFY exactly these 5 files; nothing else):
1. `README.md` — NEW `## Personal vocabulary` section; usage table gets `vocab` subcommands,
   `--vocab`, exit codes incl. 64, `tmux_pane_seed`; cancel paragraph de-tangled (two clean paths);
   router section cross-checked (no "recommended"; limitations present).
2. `integrations/neovim/README.md` — `vocabulary_profile` row gets precedence + old-daemon note;
   hotkey rules (Normal-mode refusal w/ NO mode change, ambiguity, socket-less nvim) verified vs HEAD.
3. `integrations/pi/README.md` — same cross-check for its `vocabulary_profile` prose + rules.
4. `integrations/pi/docs/client-api.md` — the adapter wire manual (the item's "docs/client-api.md";
   there is NO top-level `docs/`). The field is ALREADY documented at HEAD (API row
   `start({context, vocabularyProfile?})` at :33; rule 7 at :68-72: default frame byte-identical,
   `vocabulary_profile` only when set, key appended LAST). **EXTEND, do not add or restate**: keep
   the :33 row and rule 7 untouched; add only the field's semantics (`name|default|off`), its
   precedence (beats the saved `voicectl vocab use` selection, loses to `--vocab`; native editor
   sessions take `vocabulary_profile` because `--vocab` is not accepted on them), the old-daemon
   note, and the version note. No hotkey rules here — the Pi adapter has no hotkey.
5. `config.toml` — every shipped key documented in its section comment (`output.tmux_pane_seed` is
   already there at :56 — verify wording); state that vocabulary is CLI/store-only (no config key).

**Success Definition**:
- (a) `timeout 30 grep -n -i 'vocab' README.md | head` finds the new section + usage-table rows.
- (b) Every `voicectl <cmd>` token the README names appears in `--help` — EXCEPT the two deliberate
  migration notes `toggle-lite` (hidden alias, ctl.py `_ALIASES`) and `start-lite` (unknown-command,
  exit 64) at README :316-:319, which stay documented and are pinned to code instead (Level 2).
  The README command list is generated from `--help`'s epilog `subcommands:` line + the
  per-session output-mode paragraph — the `cmd` positional help line is a PARTIAL list.
- (c) Every documented behaviour matches live code: exit codes probed (usage error → 64, daemon down → 2),
  socket cancel = full `len(tail)` rewind, evdev = `len(tail) − 1`; `backend="tmux"` loads as ydotool;
  pane seed only with `backend="auto"` AND `tmux_pane_seed=true`.
- (d) Scope is a DELTA against a pre-edit `git status --porcelain` capture (Task 0): every
  added/changed entry is one of the 5 doc paths and no pre-existing entry disappears. The tree
  ALREADY holds entries this task does NOT own and must never stash, delete or revert to make a
  check green — `plan/…` (pipeline-owned: tasks.json, P1M4T6S1/, P1M5T1S1/, agents/*),
  `.pi/plan-p1m4t6s1.md` and `tools/asr-lab/t11c_replay.py` (the parallel P1.M4.T6.S1 artifacts)
  — so an absolute "only N files" filter is NOT the check. tasks.json's `git diff --stat` is
  byte-identical to the capture. NO test, source, PRD.md, TEST_RESULTS.md, AGENTS.md changes.

## User Persona

**Target User**: (1) the dictation user reading README.md (the user manual: features, `voicectl`
usage table, router rules, config table); (2) adapter authors reading the Neovim/Pi manuals +
`integrations/pi/docs/client-api.md` (the wire contract); (3) the final-sweep leaf **P1.M5.T1.S2**,
which runs the hermetic/adapter/CLI sweeps against a tree whose docs must not contradict them.

**Use Case**: a user teaches dictation their names (`voicectl vocab add …`), arms with
`voicectl start --vocab linux`, reads the profile in `voicectl status`; a script maps exit 2 →
"daemon down" and 64 → "my typo" and needs the README to say exactly that.

**Pain Points Addressed**: README has **zero** vocabulary mentions while `--help` already advertises
`vocab` (help is generated from ctl.py); the Pi wire manual lacks `vocabulary_profile`; the cancel
paragraph's rewind rule is a tangled parenthetical; docs must not re-promise the retired "recommended
auto router".

## Why

- The changeset shipped 9 bug fixes + a whole feature (P1.M1–M4, Complete); their user-facing
  contract lives only in docs. Stale docs = wrong scripts (exit 2 misread) and an undiscoverable feature.
- PRD acceptance #15 (vocabulary) and the round's "align hint and docs" items require it; this is the
  plan's declared Mode-B docs task; S2's final sweep starts from a consistent tree.
- `--help` is generated from `ctl.py` → the README must MATCH `--help` (never the reverse).

## What

Doc edits per the Deliverable list. No behaviour change. Where a doc line and the code disagree, the
code wins; where the code is ambiguous, probe it (commands below) rather than guess.

### Success Criteria

- [ ] README `## Personal vocabulary` covers: `vocab add|list|remove|use` syntax, profiles,
      precedence (`--vocab` > adapter `vocabulary_profile` > saved `vocab use`; `off` = opt-out),
      store path, snapshot-at-arm, hotword hints on both decode lanes, `--instead-of` whole-word rule,
      status fields, old-daemon note, T11c pointer.
- [ ] Usage table: `vocab`, `--vocab` (six arm commands), exit codes 0/1/2/64 with "2 = daemon not
      running ONLY", `tmux_pane_seed`; command list at :51 fixed (missing `hotkey`, `vocab`) — enforced by Level 2's REVERSE loop: every
      command and flag `--help` advertises must appear in README (fails today on `vocab` / `--vocab`).
- [ ] Cancel: two explicit bullets (evdev `len(tail) − 1`; socket/keybind `len(tail)`, no keystroke).
- [ ] Router section: no "recommended"; ambiguity, socket-less nvim, Normal-mode refusal all stated.
- [ ] Adapter manuals + client-api.md carry `vocabulary_profile` + version note; config.toml complete.
- [ ] Only the 5 files changed; probes (a)–(d) pass.

## All Needed Context

### Context Completeness Check

_Pass._ Ground truth was read live this session: file sizes/line anchors, what each doc already
contains vs. lacks, the real `--help` surface, and the architecture notes that define the feature.

### Documentation & References

```yaml
# MUST READ — this session's live ground truth (what each doc has / lacks, with line anchors).
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M5T1S1/research/docs_sync_ground_truth.md
  why: "§1 per-file state; §2 gap → landing spot map; §3 rules."

# The design notes (the authoritative description of WHAT shipped — document these, not aspirations).
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/personal_vocabulary.md
  why: ":7-24 CLI + store + precedence + correction rules; :73-74 store_path(); :95-112 daemon arm
        resolution and status keys (vocabulary_profile; counts never entries)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/focus_router.md
  why: "refusal kinds ('ambiguous', 'nvim-unreachable'), legacy mapping, pane-seed cut."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/cancel_cli_and_suite.md
  why: "cancel(keystroke_deleted_char=…): full rewind on the socket path, −1 for evdev."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/decisions_and_open_items.md
  why: "decisions that constrain wording (output scope, exit-64 contract)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/system_context.md
  why: "layout: which file is which manual."

# The five files to edit (line anchors verified this session; re-grep before each edit).
- file: README.md
  why: ":51 command list (stale: no hotkey/vocab); :95-:140 usage section; :214-:268 router (rules
        :249-:268 already carry ambiguity + socket-less + Normal refusal); :387-:413 cancel (the
        rewind parenthetical at :390-:393 is the tangle); :489-:490 session exit codes; :517-:563
        config table (backend :540, tmux_pane_seed :541). Insert the new H2 immediately BEFORE the
        `## Feedback surfaces` heading (:497)."
  gotcha: "the router prose was realigned by P1.M1.T6.S1 — cross-check only; edit a line solely when
           it contradicts HEAD. Keep GitHub anchors stable (do not rename existing headings)."
- file: voice_typing/ctl.py
  why: "READ ONLY — source of truth for the usage table: `_build_parser` (commands, --vocab on the six
        arm commands, --copy/--context-stdin, `vocab` is daemon-less) and `parse_argv` (usage → 64)."
  gotcha: "do NOT edit it; generate the table FROM `--help`."
- file: integrations/neovim/README.md
  why: ":455 `vocabulary_profile` setup row (extend with precedence + old-daemon note); :512
        Normal-mode rule; :524-:528 ambiguity + socket-less nvim. Verify wording = refusal, NO mode change."
- file: integrations/pi/README.md
  why: ":427 wire snippet with vocabulary_profile; :575-578 profile precedence prose — cross-check vs
        Neovim wording (parity), add old-daemon + version note."
- file: integrations/pi/docs/client-api.md
  why: "the wire manual. ALREADY documents the field: row `start({context, vocabularyProfile?})`
        :33 and rule 7 :68-72 ('The default frame is byte-identical; vocabulary_profile only when
        set'; exact default frame string; key appended LAST). MISSING and to add: semantics
        (`name|default|off`), precedence (beats saved `vocab use`, loses to `--vocab`; native editor
        sessions take this field because `--vocab` is not accepted on them — ctl.py epilog: 'Native
        editor sessions take vocabulary_profile instead'), old-daemon note, version note.
        Hotkey rules do NOT belong in this file (the Pi adapter has no hotkey)."
  gotcha: "do NOT restate rule 7 or the :33 row — an implementer following an 'add the field' brief
           duplicates them."
- file: config.toml
  why: "the config reference (no docs/ dir). :56 `tmux_pane_seed` exists; `[output]` backend comment
        :51 must say tmux loads as ydotool with no tmux operations. Add a short comment that
        vocabulary has no config key (CLI store only)."

# Parallel context (in flight; zero overlap) + PRD.
- file: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T6S1/PRP.md
  why: "T11c replay harness: writes tools/asr-lab/README.md + t11c_results.md and explicitly NOT the
        root README. README's vocabulary section POINTS to tools/asr-lab/README.md for the run line
        and says results are recorded per run (hints off vs on; NOT RUN when the GPU is busy)."
  critical: "do NOT quote T11c numbers (the record may be NOT RUN); do not touch tools/asr-lab/."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/prd_snapshot.md
  why: "§4.11 (vocabulary), acceptance #12/#13/#14/#15, 'Current output scope' header — the wording
        the docs must not contradict."
```

### Current Codebase tree (relevant slice)

```bash
README.md                              # 840 lines — user manual; NO vocab text yet
integrations/neovim/README.md          # 567 — vocabulary_profile row :455; router rules :512-:528
integrations/pi/README.md              # 698 — vocabulary_profile :427, :575-578
integrations/pi/docs/client-api.md     # wire manual (no top-level docs/) — vocabulary_profile wire rule present (:33, :68-72); semantics/precedence/old-daemon note missing
config.toml                            # 96 — config reference; tmux_pane_seed :56; no vocab key (by design)
voice_typing/ctl.py                    # READ ONLY — generates --help (commands, --vocab, exit 64)
```

### Desired Codebase tree with files to be modified

```bash
README.md                              # + ## Personal vocabulary; usage table; cancel bullets; cross-checks
integrations/neovim/README.md          # vocabulary_profile notes; rules verified
integrations/pi/README.md              # vocabulary_profile notes; version note
integrations/pi/docs/client-api.md     # + optional vocabulary_profile field on editor-start
config.toml                            # comment completeness (pane seed wording; vocab = CLI-only note)
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL — `--help` is GENERATED from ctl.py. README's command list must equal it; never "fix"
#   ctl.py to match prose. Pull the list live: XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl --help
# CRITICAL — exit codes: 0 success; 1 logical failure; 2 = daemon NOT RUNNING ONLY; 64 = EVERY usage
#   error (argparse included — BUG-009 fixed via parse_argv). Probe: `status --bogus` → 64, daemon down → 2.
# CRITICAL — AGENTS.md: every voicectl call under `timeout` (control socket has none), bash timeout
#   above it; XDG_RUNTIME_DIR=/nonexistent keeps probes off the real daemon. Never start the daemon.
# CRITICAL — docs describe HEAD. Router prose was already realigned (P1.M1.T6.S1): cross-check, don't rewrite.
# GOTCHA — the client API manual lives at integrations/pi/docs/client-api.md (no top-level docs/).
# GOTCHA — vocabulary has NO config.toml key (CLI + $XDG_CONFIG_HOME store). Do not invent one.
# GOTCHA — keep existing README heading text unchanged (anchors are linked from other docs).
# GOTCHA — Normal-mode hotkey = visible REFUSAL, no mode change (BUG-008); check all three places say so.
# GOTCHA — no PRD.md / TEST_RESULTS.md / AGENTS.md edits; no test changes (S2 owns the sweep).
```

## Implementation Blueprint

### Data models and structure

N/A (docs). The documented protocol facts: store
`$XDG_CONFIG_HOME/voice-typing/vocabulary.json` (fallback `~/.config/voice-typing/`);
`vocabulary_profile` ∈ profile name | `default` | `off`; status shows profile + counts, never entries.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: CAPTURE live truth (no edits).
  - RUN: H=$(XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl --help); echo "$H"
         XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl status --bogus; echo "exit=$?"   # 64
         XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl status; echo "exit=$?"           # 2
         XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl vocab list; echo "exit=$?"      # daemon-less
         XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl vocab --help                    # sub syntax
         grep -nE 'tmux|ydotool|pane_seed' config.toml | head;   grep -rn 'version' integrations/pi/package.json integrations/neovim/lua/voice_typing/*.lua 2>/dev/null | head -5
  - CAPTURE the scope baseline BEFORE any edit (two tiny files under /tmp — a tmpfs; torn down in Level 4):
         git status --porcelain | sort > /tmp/vt_status_before.txt
         git diff --stat -- plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/tasks.json > /tmp/vt_tasks_before.txt   # pipeline-owned; must stay byte-identical
  - USE the output verbatim for the usage table, exit codes, and the adapter version notes.

Task 1: README.md — add `## Personal vocabulary` BEFORE `## Feedback surfaces`; extend the usage
        table (vocab, --vocab, 0/1/2/64, tmux_pane_seed); fix the :51 command list; split the cancel
        rewind into two bullets; cross-check router section (edit only contradictions); add a pointer
        to tools/asr-lab/README.md for T11c (no numbers).
Task 2: integrations/neovim/README.md + integrations/pi/README.md — vocabulary_profile precedence +
        old-daemon note + version note; verify Normal-mode / ambiguity / socket-less wording = HEAD.
Task 3: integrations/pi/docs/client-api.md — EXTEND only: keep the :33 row + rule 7 (:68-72)
        untouched; add semantics (`name|default|off`), precedence (beats saved `vocab use`; loses to
        `--vocab`; native editor sessions take this field since `--vocab` is not accepted on them),
        the old-daemon note (pre-changeset daemon ignores the key, no error), the version note.
        No hotkey rules in this file.
Task 4: config.toml — confirm every key commented; backend comment states tmux → ydotool, no tmux
        operations; add the "vocabulary is CLI-only" note.
Task 5: VALIDATE (below). No commit unless directed; if asked: "P1.M5.T1.S1: docs sync to the
        round-003 changeset (vocabulary, usage/exit codes, cancel, router)".
```

### Implementation Patterns & Key Details

```text
Usage-table exit-code row (wording): "0 success · 1 logical failure (daemon answered ok:false / no
completed session) · 2 daemon not running (this code is reserved for that case alone) · 64 usage
error — unknown command or flag, bad arguments, argparse included".
Vocabulary precedence (wording): "an explicit `--vocab` beats the adapter's `vocabulary_profile`,
which beats the saved `voicectl vocab use` selection; `off` opts this session out."
Old-daemon note (wording): "adapters send `vocabulary_profile` as an OPTIONAL field; a daemon from
before this changeset ignores it (no error) — upgrade the daemon to apply a profile."
```

### Integration Points

```yaml
CONSUMES (read-only): voice_typing/ctl.py (--help), architecture/*.md (feature notes), prd_snapshot.md
PRODUCES: 5 consistent docs — the input contract for P1.M5.T1.S2's final sweep
DOES NOT TOUCH: source, tests, PRD.md, TEST_RESULTS.md, AGENTS.md, tasks.json, .pi/ and tools/asr-lab/ (parallel P1.M4.T6.S1 artifacts)
```

## Validation Loop

### Level 1: Syntax & Style

```bash
timeout 30 grep -n -i 'vocab' README.md | head                 # section + table rows present
timeout 30 grep -nE '^#{2,3} ' README.md | tail -25             # heading set unchanged + 1 new H2
timeout 30 grep -n 'recommended' README.md || echo "ok: none"
```

### Level 2: Docs ↔ `--help` agreement (the contract's probe)

```bash
H=$(XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl --help)   # bash timeout 60
# Token check — toggle-lite/start-lite are DELIBERATE migration notes (README :316-:319), absent
# from --help by design; they are pinned to code below instead of being flagged:
for c in $(grep -oE 'voicectl [a-z-]+' README.md | awk '{print $2}' | sort -u | grep -vxE 'start-lite|toggle-lite'); do
  echo "$H" | grep -q -- "$c" && echo "ok $c" || echo "MISSING-IN-HELP $c"; done   # expect all ok
# Positive pins for the two migration notes (must hold; README :316-:319 stays unchanged):
grep -n '"toggle-lite": "toggle"' voice_typing/ctl.py                       # hidden alias present
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl start-lite; echo "exit=$?"   # 64
# Generation rule: README's command list comes from the epilog 'subcommands:' line (adds
# `vocab add|list|remove|use`) PLUS the 'per-session output mode' paragraph (toggle-block |
# start-block | toggle-stream | start-stream) — NOT from the `cmd` positional help, which is a
# PARTIAL list. `--vocab` is a GLOBAL option (`usage: voicectl [-h] [--copy] [--context-stdin]
# [--vocab NAME|default|off] [cmd] [id]`) honoured only on the six arm commands its help text names.

# REVERSE direction (symmetric — the DOCS contract: --help must match the README command list): every
# command/flag --help advertises must appear in README. TODAY this fails on `vocab` and `--vocab`:
for c in toggle hotkey start stop status quit cancel session vocab toggle-block start-block toggle-stream start-stream --vocab --copy --context-stdin; do
  grep -q -- "$c" README.md && echo "ok $c" || echo "MISSING-IN-README $c"; done          # expect all ok
grep -q 'voicectl vocab' README.md && echo "ok vocab examples" || echo "MISSING-IN-README 'voicectl vocab' examples"
# The "First run" command list (today README :51; keep its trailing phrase as the anchor) must name both:
CL=$(grep -n 'plus session/recover notes' README.md | head -1 | cut -d: -f1)
sed -n "${CL}p" README.md | grep -q -- 'hotkey' && sed -n "${CL}p" README.md | grep -q -- 'vocab' && echo "ok first-run list" || echo "FIX first-run list (add hotkey, vocab)"
```

### Level 3: Behaviour claims vs code (probe, don't trust prose)

```bash
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl status --bogus; echo "exit=$?"  # 64
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl status;           echo "exit=$?"  # 2
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl vocab --help >/dev/null; echo "exit=$?"  # 0
grep -n 'keystroke_deleted_char' voice_typing/daemon.py | head -3            # cancel rule source
grep -n 'tmux_pane_seed' config.toml README.md | head                        # documented in both
```

### Level 4: Scope audit

```bash
git diff --stat -- plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/tasks.json | diff - /tmp/vt_tasks_before.txt && echo "ok: tasks.json untouched" || echo "FAIL: tasks.json changed"
# SCOPE = DELTA vs the Task 0 capture — the authoritative check. An absolute "only N files" filter
# CANNOT pass on a correct tree: it already holds entries this task does NOT own (plan/… pipeline
# files, .pi/plan-p1m4t6s1.md, tools/asr-lab/t11c_replay.py). NEVER stash/delete/revert those.
diff /tmp/vt_status_before.txt <(git status --porcelain | sort) > /tmp/vt_scope_delta.txt; true
sed -n 's/^>//p' /tmp/vt_scope_delta.txt                                              # every added/changed entry, for the record
grep '^<' /tmp/vt_scope_delta.txt | grep -vE '^< ... (plan/|\.pi/|tools/asr-lab/)' && echo "FAIL: a pre-existing entry disappeared" || echo "ok: nothing removed"
grep '^>' /tmp/vt_scope_delta.txt | grep -vE '^> ... (plan/|\.pi/|tools/asr-lab/)' | grep -vE '^> ... (README\.md|integrations/neovim/README\.md|integrations/pi/README\.md|integrations/pi/docs/client-api\.md|config\.toml)$' && echo "FAIL: out-of-scope path touched" || echo "ok: only the 5 doc paths"
for f in README.md integrations/neovim/README.md integrations/pi/README.md integrations/pi/docs/client-api.md config.toml; do grep -qE "^> ... $f\$" /tmp/vt_scope_delta.txt && echo "ok $f" || echo "NOT EDITED $f"; done
rm -f /tmp/vt_scope_delta.txt /tmp/vt_status_before.txt /tmp/vt_tasks_before.txt   # scratch torn down
git status --porcelain | grep -E 'tests/|voice_typing/|PRD.md|TEST_RESULTS.md|AGENTS.md' || echo "ok: docs only"
git diff --stat                                                       # sanity: prose-sized diffs
```

## Final Validation Checklist

### Technical Validation
- [ ] L1–L4 pass; README command tokens present in `--help` (toggle-lite/start-lite pinned to code instead); no "recommended".
- [ ] Exit-code matrix probed (64 / 2 / 0) and matches the table.

### Feature Validation
- [ ] Vocabulary section complete (workflow, precedence, store, hints, corrections, status, old-daemon, T11c pointer).
- [ ] Cancel: two explicit rewind rules; router: refusals + pane-seed gating + legacy mapping stated.
- [ ] Adapter manuals + client-api.md carry `vocabulary_profile`; config.toml comments complete.

### Code Quality Validation
- [ ] Scope delta vs the Task 0 capture: all 5 doc paths added/changed, no out-of-scope path added/changed, nothing removed (plan/, .pi/, tools/asr-lab/ entries untouched); tasks.json diff byte-identical; /tmp scratch removed; no heading renames; wording mirrors `--help` and the architecture notes.
- [ ] Level 2 passes in BOTH directions: every README `voicectl` token is in `--help` (lite migration notes pinned to code) AND every command/flag `--help` advertises is in README, incl. the first-run list naming `hotkey` + `vocab`.

### Documentation & Deployment
- [ ] Docs describe HEAD (no aspirations, no unshipped promises, no T11c numbers).

## Anti-Patterns to Avoid

- ❌ Don't edit ctl.py/source/tests to make docs true; don't touch PRD.md/TEST_RESULTS.md/AGENTS.md.
- ❌ Don't write the usage table from memory — generate it from live `--help`.
- ❌ Don't call exit 2 a usage error, or 64 "daemon down" (the whole point of BUG-009).
- ❌ Don't reintroduce "recommended" for `backend="auto"`, or promise the pane seed by default.
- ❌ Don't document a vocabulary config key (CLI store only) or quote T11c results.
- ❌ Don't rename README headings (anchors); don't run voicectl without `timeout`.
- ❌ Don't stash, delete or revert files you don't own (plan/… pipeline files, .pi/plan-p1m4t6s1.md,
  tools/asr-lab/t11c_replay.py) to make the scope check green — scope is a DELTA vs the Task 0 capture.
- ❌ Don't check README → --help only: the reverse loop (every advertised command/flag named in README) is
  the check that catches the very gap this task fixes.

## Confidence Score

**9/10** — pure docs task with live-verified ground truth (file states, line anchors, real `--help`),
an unambiguous gap list, a generated-source rule for the usage table, and probe-based checks that
fail when a claim is wrong. Residual −1: adapter "version notes" need the implementer to read the
live plugin/extension version constants (named in Task 0), and the router prose may have shifted by
a few lines since this session's grep.

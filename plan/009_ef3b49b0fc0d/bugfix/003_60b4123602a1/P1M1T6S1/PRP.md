# PRP — P1.M1.T6.S1: Align README.md and the Neovim README with the shipped router behaviour

## Goal

**Feature Goal**: Make every router-related sentence in `README.md` and
`integrations/neovim/README.md` state exactly what the code shipped in P1.M1.T1–T4 does — no more,
no less. `backend = "auto"` is presented as an OPT-IN outside the PRD's committed output scope (never
"recommended"); legacy `backend = "tmux"` is documented as loading as `"ydotool"` with no tmux
operations; the tmux pane seed is documented as opt-in (`output.tmux_pane_seed = true`, off by
default, physical screen rows before the caret, never after); the two-clients/two-nvims-under-one-window
limitation is documented (hotkey refuses; tmux paste falls back to keystrokes; use separate windows);
and the already-correct Insert-only / socket-less-nvim sentences are kept (now also true for bare/GUI
nvim after T4).

**Deliverable** (2 files edited, nothing else):
1. `README.md` — six edit sites: the `voicectl hotkey` CLI bullet (:104-106), the router section intro
   (:215-217), the surface table (:219-223), the seed paragraph (:246-248), the hotkey paragraph
   (:249-251, kept + one conditional phrase), ONE new limitation paragraph after :251; the
   `output.backend` row (:521) rewritten + ONE new `output.tmux_pane_seed` row right after it.
2. `integrations/neovim/README.md` — the hotkey section :513-514 (pane-seed opt-in wording + the
   two-nvims / two-tmux-clients refusal); :512 and :514-515 kept verbatim.

**Success Definition**:
- (a) `timeout 30 grep -n 'recommended' README.md` prints NOTHING (the only hit today is the :521 row);
  `grep -n 'load as `"auto"`' README.md` prints nothing; `grep -n 'Legacy `"tmux"`' README.md` shows
  `load as `"ydotool"`` and "no tmux operations".
- (b) `timeout 30 grep -nE 'cut at the pane cursor|on every plain' README.md` prints nothing;
  `grep -c tmux_pane_seed README.md` ≥ 3 (CLI bullet, seed paragraph, tunables row).
- (c) Both READMEs contain the limitation: `grep -nE 'TWO tmux clients' README.md` and
  `grep -nE 'ambiguous focus' README.md integrations/neovim/README.md` each hit.
- (d) Hermetic code↔doc probes pass: legacy `"tmux"` → `ydotool`, default `tmux_pane_seed` → `False`,
  `tmux_pane_seed=true` with `backend="wtype"` → `ValueError`.
- (e) Markdown tables stay well-formed (every row of the router table and of the tunables table has
  the same `|`-field count as its header).
- (f) `tests/test_config.py` and `tests/test_voicectl_hotkey.py` still pass (they pin the behaviour
  the docs now describe); `git diff --name-only` lists exactly the two READMEs as this item's changes.
- (g) The Insert-only sentence (README :249-250, nvim README :512) and the socket-less sentence
  (nvim README :514-515: "is an error (`exit 1`, with the restart hint), never a keystroke toggle")
  are unchanged in meaning.

## User Persona

**Target User**: the dictation user deciding whether to bind `voicectl hotkey` and set
`backend = "auto"`, and the user who still has the legacy `backend = "tmux"` from the 2026-11-27
experiment in `config.toml`.
**Use Case**: reading the README to learn what the router does on a plain start, what the pane seed
reads, and why a split terminal refuses the hotkey.
**Pain Points Addressed**: the README currently recommends a path the PRD header does not admit,
promises a seed on every plain start (the PRD forbids: ordinary starts never read terminal output),
says legacy `"tmux"` loads as `"auto"` (it loads as `"ydotool"`), and never mentions the ambiguity
refusals — so a user with two splits sees `error: ambiguous focus` with no documented explanation.

## Why

- BUG-001 (hunt §2.2/1): "README.md:521 lists `"auto"` as 'recommended' and README.md:213-262
  promises 'ONE atomic `tmux paste-buffer`' and the pane seed, which the PRD says must not be
  promised." The code side is fixed (T1.S1/S2, T2.S1, T3.S1-S3, T4.S1/S2, all on HEAD ≤ ad219d2);
  this item is the docs side ("Mode B for the router section") so P1.M5.T1.S1's final sweep finds
  nothing left to reconcile here.
- The architect's decision (architecture/focus_router.md, Decision 1): keep the router as an explicit,
  non-recommended opt-in; README stops recommending/promise-language. The PRD header reserves
  `output.backend` for low-level injectors, so `"auto"` must be labelled as outside that committed
  scope. PRD.md is NEVER edited (open item for the PRD owner).

## What

### Success Criteria
- [ ] (a)–(g) above.
- [ ] **Not in scope**: `config.toml` (:51/:56 already aligned by T1.S1), `voice_typing/ctl.py`
  epilog + hints (:626-630 aligned by T3.S3; `_HOTKEY_HINTS` owned by T5.S1),
  `integrations/neovim/doc/voice_typing.txt` (T5.S1), any source/test file, PRD.md, TEST_RESULTS.md,
  tasks.json. The changeset-wide README/adapter-manual sweep is P1.M5.T1.S1 — this item owns ONLY
  router-related lines in the two READMEs.

## All Needed Context

### Context Completeness Check

_Pass._ Every edit site is pinned with its exact current text and its exact replacement text; every
behavioural claim in the new text cites the code anchor that ships it; every validation command is
this item's own and runs hermetically in seconds. A reader who knows nothing about the repo can apply
the edits with `edit` and run the gates without opening any source file.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T6S1/research/shipped_router_behaviour.md
  why: "Table of shipped-behaviour facts vs. what each README line currently says; validation facts."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/focus_router.md
  why: "Decision 1 (opt-in, non-recommended router) and the PRD header facts that bind the wording."
- file: README.md
  why: "THE file. :104-106 CLI bullet ('tmux paste + pane seed' — stale); :213 section title (KEEP
        verbatim — anchors); :215-217 intro; :219-223 surface table (:222 'ONE atomic tmux
        paste-buffer' + 'capture-pane cut at the pane cursor'; header 'ASR context seed (every
        session)'); :246-248 seed paragraph; :249-251 hotkey paragraph (keep); :521 output.backend
        row ('recommended — the FOCUS ROUTER', 'Legacy \"tmux\" values load as \"auto\"')."
  gotcha: "Markdown table rows: a cell may not contain '|'. Keep one row per line (the :521 row is a
           single ~600-char line; so is every row of the tunables table)."
- file: integrations/neovim/README.md
  why: ":503-515 hotkey section. :512 Insert-only sentence and :514-515 socket-less sentence are
        CORRECT (T5.S1 keeps :512; T4.S2 wrote :514-515) — do not touch. :513-514 'No nvim focused →
        … (tmux paste + pane seed via output.backend = \"auto\", or keystrokes elsewhere)' is stale."
- file: voice_typing/config.py
  why: "Anchors for the doc claims: :266 `tmux_pane_seed: bool = False`; :279-284 legacy \"tmux\" →
        \"ydotool\"; :336-341 non-bool rejected; :347-352 `true` with backend != \"auto\" → ValueError."
- file: voice_typing/focus.py
  why: ":273-288 tmux_text_before_caret = `capture-pane -p -t` (physical rows, no -J), cell-column cut;
        :206 tmux_focus → none/single/ambiguous; :428 Surface('ambiguous', detail='tmux'); :443
        detail='nvim'; :452 Surface('nvim-unreachable')."
- file: voice_typing/typing_backends.py
  why: ":299-322 TmuxBackend._pane(): 'ambiguous' → None → keystroke fallback + ONE WARNING per
        transition (the README's 'falls back to keystrokes' claim)."
- file: voice_typing/daemon.py
  why: ":1545-1553 seed probe armed only when `backend == \"auto\" and cfg.output.tmux_pane_seed`;
        :4550 _start_probed docstring (unconfirmed seed re-arms unseeded)."
- file: voice_typing/ctl.py
  why: ":716-721 _AMBIGUOUS_FOCUS texts ('error: ambiguous focus: several tmux clients share this
        window; focus exactly one (its own window) or use plain toggle' / nvim variant); :753-758 the
        refuse-before-generic-fallthrough order. Quote these strings, do not paraphrase them differently."
- file: config.toml
  why: ":51 and :56 are the ALREADY-ALIGNED wording (legacy \"tmux\" loads as \"ydotool\", no tmux
        operations; tmux_pane_seed OPT-IN) — mirror their phrasing in README.md so the two agree."
- file: tests/test_voicectl_hotkey.py
  why: ":126-167 pin the ambiguous and socket-less refusals (read-only; proves the documented
        behaviour is tested). No test reads README.md (grep verified)."
- file: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T5S1/PRP.md
  why: "Parallel contract. T5.S1 deletes hotkey.lua's InsertEnter pin / PIN_WINDOW_S and does NOT
        edit either README (its L4 gate asserts the READMEs are untouched by IT). Only interaction:
        README :249 says 'by its own pin-first rule' — see the conditional reword in Task 4."
```

### Current Codebase tree (relevant slice)

```bash
README.md                              # :104-106 bullet, :213-251 router section, :521 backend row   ← EDIT
integrations/neovim/README.md          # :503-515 hotkey section (:512, :514-515 correct)             ← EDIT (:513-514)
config.toml                            # :51, :56 already aligned                                         READ ONLY (mirror wording)
voice_typing/config.py                 # :266, :279-284, :336-352                                         READ ONLY (anchors)
voice_typing/focus.py                  # :206, :273-288, :428, :443, :452                                 READ ONLY (anchors)
voice_typing/typing_backends.py        # :299-322 keystroke fallback                                      READ ONLY (anchor)
voice_typing/daemon.py                 # :1545-1553 seed gating                                           READ ONLY (anchor)
voice_typing/ctl.py                    # :716-721 refusal texts                                           READ ONLY (quote)
tests/test_config.py                   # pins legacy mapping + tmux_pane_seed                              RUN
tests/test_voicectl_hotkey.py          # pins refusals                                                    RUN
```

### Desired Codebase tree

```bash
README.md                              # router section + :521 row + new tmux_pane_seed row match config.py/focus.py/daemon.py
integrations/neovim/README.md          # :513-514: pane seed opt-in; two-nvims/two-clients refusal; :512/:514-515 unchanged
```

### Known Gotchas

```python
# CRITICAL #1 — DOCS ONLY. Never edit PRD.md, TEST_RESULTS.md, tasks.json, any source/test/config
# file. If a doc line is right and the code is wrong, STOP and report — do not "fix" the code here.
# CRITICAL #2 — KEEP the section title README.md:213 verbatim ('### One key for tmux AND nvim: ...'):
# in-page anchors may link to it. KEEP nvim README :512 and :514-515 verbatim (T5.S1/T4.S2 own them).
# CRITICAL #3 — "recommended" must disappear from README.md entirely (count is 1 today = the :521 row).
# Do not move the word elsewhere; "opt-in" / "outside the PRD's committed output scope" replace it.
# CRITICAL #4 — Legacy mapping is "tmux" -> "ydotool" (config.py:284), NOT "auto". The seed is OFF by
# default and needs BOTH backend="auto" AND tmux_pane_seed=true (daemon.py:1553). Never write "every
# plain start" about the seed again. Seed text = PHYSICAL screen rows before the caret, cell-column
# cut, never after the caret (focus.py:273-288).
# CRITICAL #5 — Quote the refusal text from ctl.py:716-721 as-is. Ambiguity = REFUSE (hotkey starts
# nothing) + keystroke FALLBACK (TmuxBackend, one WARNING per transition) — "falls back" is for the
# paste path only; the hotkey never falls back to a toggle on ambiguity.
# CRITICAL #6 — Markdown tables: one row per line, no '|' inside cells, same field count as the header.
# CRITICAL #7 — PARALLEL T5.S1 (hotkey.lua/ui_test/run.sh/ctl hint/doc txt/test append) may have
# uncommitted changes in the same worktree. Record `git diff --name-only` BEFORE you start; touch only
# the two READMEs; never stash/revert/checkout anything. README :249 "by its own pin-first rule":
# reword to "by its own Insert-only rule" ONLY if T5.S1 has landed
# (`grep -c PIN_WINDOW_S integrations/neovim/lua/voice_typing/hotkey.lua` prints 0); else leave it.
# CRITICAL #8 — AGENTS.md: every non-trivial command under `timeout`, bash-tool timeout above it;
# .venv/bin/python (no bare python/pytest); no daemon, no GPU, no scratch under /tmp needed.
```

## Implementation Blueprint

### Implementation Tasks (ordered; all edits via the `edit` tool, exact-text)

```yaml
Task 0: PREFLIGHT (read-only):
  git log --oneline -1; git diff --name-only > /dev/null; git status --short | head      # note T5.S1's in-flight files
  timeout 30 grep -n 'recommended' README.md; timeout 30 grep -n 'tmux_pane_seed' README.md   # 1 hit; 0 hits
  timeout 10 grep -c PIN_WINDOW_S integrations/neovim/lua/voice_typing/hotkey.lua            # 0 => T5.S1 landed
  timeout 10 sed -n '213,251p;521p' README.md; timeout 10 sed -n '503,515p' integrations/neovim/README.md

Task 1: README.md :104-106 (CLI bullet). REPLACE
  'every other window is a plain toggle (tmux\n  paste + pane seed, or keystrokes). See'
  WITH 'every other window is a plain toggle (tmux\n  paste, or keystrokes; the pane seed is opt-in via `output.tmux_pane_seed = true`). See'
  and prefix the bullet with the opt-in note: '`voicectl hotkey` — the focus router\'s single bind
  (opt-in, `backend = "auto"`): a focused Neovim …'. Re-wrap the 3 lines ≤ 80 cols.

Task 2: README.md :215-217 (intro). KEEP line :213. REPLACE the paragraph
  '… all three surfaces\nlive at the same time, with ONE config value and no mode switch:'
  WITH:
  "Bind the compositor key to **`voicectl hotkey`** and set `output.backend = \"auto\"` — both are
  opt-in. The focus router (`voice_typing/focus.py`) then decides who owns the keyboard on every
  press: all three surfaces live at the same time, with ONE config value and no mode switch. The
  router is an extension OUTSIDE the PRD's committed output scope (there, `output.backend` selects
  only a low-level keyboard injector); the default `\"wtype\"` path never detects an application,
  routes to tmux, or reads the screen."

Task 3: README.md :219-223 (table). Header cell 'ASR context seed (every session)' → 'ASR context seed'.
  tmux row REPLACE
  '| a tmux pane (the tmux client runs under the focused window) | plain `toggle` | ONE atomic `tmux paste-buffer` | `tmux capture-pane` cut at the pane cursor |'
  WITH
  '| a tmux pane (ONE tmux client runs under the focused window) | plain `toggle` | ONE atomic `tmux paste-buffer` into its active pane; `wtype`→`ydotool` keystrokes when two clients share the window | OPT-IN `output.tmux_pane_seed = true`: the pane\'s PHYSICAL screen rows before the caret (`tmux capture-pane`, cut by cell column — never text after the caret) |'
  nvim row and 'anything else' row UNCHANGED.

Task 4: README.md :246-251. REPLACE
  'With\n`output.backend = "auto"` the daemon itself runs the tmux seed probe on every plain\n`start`/`toggle` (an unconfirmed seed re-arms unseeded — the probe never refuses an arm).'
  WITH
  "The tmux pane seed is OPT-IN and off by default: only with `output.backend = \"auto\"` AND
  `output.tmux_pane_seed = true` does the daemon read the focused pane's visible text before the
  caret on a plain `start`/`toggle` (physical screen rows, cut by cell column; never text after the
  caret). Ordinary starts never read terminal output. An unconfirmed seed re-arms unseeded — the
  probe never refuses an arm."
  KEEP 'Context is read, never typed: no select-all, no clipboard, zero keystrokes.' and the whole
  hotkey paragraph ('Neovim is Insert-only …never a blind keystroke toggle.') — apply the CRITICAL #7
  conditional reword of 'by its own pin-first rule' only if T5.S1 landed.

Task 5: README.md — INSERT the limitation paragraph immediately AFTER the hotkey paragraph (before
  '### Verification status'):
  "**Known limitation — one terminal window, several targets.** The compositor reports ONE pid per
  window and every split, tab or tmux client in it is that pid's child. When TWO tmux clients (two
  sessions attached in one window's splits) or TWO nvim processes sit under the focused window the
  router cannot tell which is focused and refuses to guess: `voicectl hotkey` answers
  `error: ambiguous focus: several tmux clients share this window …` / `… several nvim processes
  share this window …` and starts nothing; with `backend = \"auto\"` the atomic tmux paste falls
  back to `wtype`→`ydotool` keystrokes (they land in the focused split — the right target; one
  WARNING per transition in the journal). Run the second session or editor in its OWN window."

Task 6: README.md :521 (output.backend row). REPLACE the whole row WITH:
  '| `output.backend` | `"wtype"` | The system-wide keyboard injector — a low-level injector selector only, never an application-integration mechanism: `"wtype"` (Wayland virtual keyboard, default), `"ydotool"` (uinput), `"null"` (no typing), or `"auto"` (OPT-IN, outside the PRD\'s committed output scope — the focus router: a tmux client under the focused window gets ONE atomic `tmux paste-buffer` into its active pane, `wtype`→`ydotool` keystrokes when two clients share that window, everything else `wtype`→`ydotool`; the tmux pane seed needs the separate `output.tmux_pane_seed = true`). `wtype` can fall back to `ydotool`. Legacy `"tmux"` values load as `"ydotool"` (compatibility alias, no tmux operations). Neovim/Pi native sessions never use this selector. |'
  Then INSERT directly after it:
  '| `output.tmux_pane_seed` | `false` | OPT-IN tmux pane seed for the focus router. Needs `backend = "auto"`: `true` with any other backend is rejected at config load with `ValueError`, and the value must be a real TOML boolean (a quoted `"false"` is rejected). When on, a plain `start`/`toggle` seeds the first utterance with the focused tmux pane\'s visible text before the caret (physical screen rows, cell-column cut). Off by default: ordinary starts never read terminal output. |'

Task 7: integrations/neovim/README.md :513-514. KEEP :512. REPLACE
  'No nvim\nfocused → the command is exactly `toggle` (tmux paste + pane seed via `output.backend = "auto"`,\nor keystrokes elsewhere). A focused nvim that cannot answer — no client socket under'
  WITH
  "No nvim focused → the command is exactly `toggle` (with the opt-in `output.backend = \"auto\"`: a
  tmux paste — plus the pane seed only when `output.tmux_pane_seed = true` — or keystrokes
  elsewhere). Two nvim processes under ONE focused window (two splits or tabs of one terminal)
  cannot be told apart: the router refuses (`error: ambiguous focus: several nvim processes share
  this window; focus exactly one (its own window) or use plain toggle only in Insert mode`), starts
  neither and never falls back to a keystroke toggle — give each editor its own window. The same
  refusal applies to two tmux clients sharing one window (the daemon's paste then falls back to
  keystrokes). A focused nvim that cannot answer — no client socket under"
  Leave the rest of :515 ('… (plugin not loaded / opened before the install) or no reply — is an
  error (`exit 1`, with the restart hint), never a keystroke toggle.') untouched.
  RUN Level 1 + Level 2 gates; then Level 4.
```

### Implementation Patterns & Key Details

```python
# PATTERN: every behavioural claim in the new prose maps to ONE code anchor (cite it in your head,
# not in the README — the README stays user-facing):
#   legacy "tmux" -> "ydotool", no tmux ops ........ config.py:279-284, config.toml:51
#   seed needs auto AND tmux_pane_seed .............. daemon.py:1545-1553, config.py:347-352
#   physical rows, cell-column cut, never after .... focus.py:273-288
#   ambiguous -> hotkey refuses (fixed texts) ....... ctl.py:716-721, :753-754
#   ambiguous -> paste falls back to keystrokes ..... typing_backends.py:299-322
#   socket-less nvim -> error, exit 1, restart hint . ctl.py:745-755 (README :515 already says so)
# GOTCHA: "ASR context seed (every session)" header must lose "(every session)" — the tmux seed is
# per-opt-in, not per-session. The nvim cell "exact text before the caret (buffer API)" is a different
# mechanism and stays as is.
```

### Integration Points

```yaml
CONFIG:   none (config.toml :51/:56 already aligned — README mirrors their wording)
CODE:     none
DOCS:    README.md (router section + tunables rows), integrations/neovim/README.md (:513-514)
PLAN:    never PRD.md / TEST_RESULTS.md / tasks.json
```

## Validation Loop

### Level 1 — wording greps (seconds)
```bash
cd /home/dustin/projects/voice-typing
timeout 30 grep -n 'recommended' README.md                                   # NO output (exit 1)
timeout 30 grep -nE 'load as `"auto"`|cut at the pane cursor|on every plain|paste \+ pane seed,' README.md   # NO output
timeout 30 grep -n 'Legacy `"tmux"`' README.md                              # -> load as `"ydotool"` ... no tmux operations
timeout 30 grep -c 'tmux_pane_seed' README.md                               # >= 3
timeout 30 grep -nE 'TWO tmux clients|ambiguous focus' README.md            # both hit
timeout 30 grep -nE 'tmux_pane_seed|ambiguous focus' integrations/neovim/README.md   # both hit
timeout 30 grep -n 'refused VISIBLY outside Insert mode, never a mode change' integrations/neovim/README.md   # :512 intact
timeout 30 grep -n 'exit 1`, with the restart hint), never a keystroke toggle' integrations/neovim/README.md   # :515 intact
timeout 30 grep -n '^### One key for tmux AND nvim' README.md                # title intact
```

### Level 2 — markdown table integrity + hermetic code↔doc probes
```bash
# Every row of the router table and of the tunables table has the header's '|'-field count:
timeout 30 awk -F'|' '/^\| Focused surface/,/^\| anything else/ {print NF}' README.md | sort -u   # ONE number
timeout 30 awk -F'|' '/^\| `output\./ {print NF}' README.md | sort -u                             # ONE number
timeout 60 .venv/bin/python -c "from voice_typing.config import OutputConfig as O; print(O(backend='tmux').backend, O().tmux_pane_seed)"   # ydotool False
timeout 60 .venv/bin/python - <<'EOF'
from voice_typing.config import OutputConfig
try:
    OutputConfig(backend="wtype", tmux_pane_seed=True); print("NOT REJECTED (doc wrong?)")
except ValueError as e: print("rejected:", str(e)[:60])
EOF
timeout 30 grep -nE 'Surface\("ambiguous"|Surface\("nvim-unreachable"' voice_typing/focus.py       # anchors exist
timeout 30 grep -n 'backend == "auto" and cfg.output.tmux_pane_seed' voice_typing/daemon.py         # seed gated
timeout 30 grep -n '"capture-pane", "-p", "-t"' voice_typing/focus.py                               # no -J
```

### Level 3 — tests that pin the documented behaviour (hermetic, CPU only)
```bash
timeout 120 .venv/bin/python -m pytest tests/test_config.py tests/test_voicectl_hotkey.py -q 2>&1 | tail -3   # bash 180 — all pass
```

### Level 4 — scope
```bash
git diff --name-only            # this item's changes == README.md + integrations/neovim/README.md
                                # (any T5.S1 files listed were already modified at Task 0 — not yours, untouched)
git diff --stat -- README.md integrations/neovim/README.md
git diff --exit-code -- PRD.md plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/TEST_RESULTS.md && echo "L4 PASS: PRD untouched"
git diff -- README.md integrations/neovim/README.md | grep -E '^[-+]' | grep -vE '^(\+\+\+|---)' | wc -l   # sanity: only intended hunks
```

## Final Validation Checklist

- [ ] (a) no "recommended"; legacy `"tmux"` → `"ydotool"`, no tmux operations
- [ ] (b) seed is opt-in (`auto` AND `tmux_pane_seed = true`), physical rows before the caret, never after; `tmux_pane_seed` tunables row present
- [ ] (c) two-clients/two-nvims limitation in README.md; ambiguity refusal + pane-seed opt-in in nvim README
- [ ] (d) code probes: `ydotool False`; `true` + `wtype` rejected
- [ ] (e) table field counts uniform
- [ ] (f) test_config + test_voicectl_hotkey green; diff == the two READMEs
- [ ] (g) :213 title, nvim README :512 and :514-515 preserved; "pin-first" reword only if T5.S1 landed
- [ ] PRD.md, TEST_RESULTS.md, tasks.json, config.toml, all source/test files untouched

## Anti-Patterns to Avoid

- ❌ Recommending `"auto"` or calling it part of the PRD's committed scope
- ❌ Writing that legacy `"tmux"` loads as `"auto"`, or that the seed runs on every plain start
- ❌ "exact"/"cut at the pane cursor" for the tmux seed (it is physical rows, cell-column cut)
- ❌ Saying the hotkey "falls back to toggle" on ambiguity (it refuses; only the paste path falls back to keystrokes)
- ❌ Editing the section title, nvim README :512/:514-515, config.toml, ctl.py, or any plan/PRD file
- ❌ Touching T5.S1's in-flight files; bare `python`/`pytest`; commands without `timeout`

## Confidence Score

**9/10.** Every edit site is pinned with exact old/new text, each behavioural sentence is anchored to
committed code, and the gates are hermetic greps, table-shape checks and two fast test files. The −1
is the shared-worktree overlap with the parallel T5.S1 (handled by the Task 0 snapshot and the
conditional "pin-first" reword).

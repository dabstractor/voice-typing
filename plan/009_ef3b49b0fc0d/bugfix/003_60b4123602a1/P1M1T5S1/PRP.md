# PRP — P1.M1.T5.S1: hotkey.lua Normal-mode refusal; invert the ui_test tripwire; align hint and docs (BUG-008)

## Goal

**Feature Goal**: Make Neovim's global dictation key follow ONE rule everywhere — PRD §4.8.1 D "Start
refuses non-insert mode in v1": `require('voice_typing').hotkey()` (the `voicectl hotkey` RPC target)
starts a session ONLY in Insert mode; in Normal mode (and every other mode) it shows a WARN notification
`voice-typing: dictation starts from Insert mode only (now: n)`, returns `refused: unsupported_mode`,
changes no mode, creates no autocmd, and never calls `actions.start`. The `startinsert` relaxation,
its InsertEnter pin and `M.PIN_WINDOW_S` are deleted; the static ui_test tripwire again forbids
`startinsert`/`stopinsert` in hotkey.lua; a behavioural test pins the refusal; the voicectl hint and the
plugin manual say the same thing the READMEs already promise.

**Deliverable** (3 source/doc files edited, 3 test files touched, 1 test file created):
1. `integrations/neovim/lua/voice_typing/hotkey.lua` — one refusal branch for any `mode ~= "i"`; delete
   the Normal branch, the pin augroup/autocmd and `M.PIN_WINDOW_S`; rewrite the header "Dispatch"
   paragraph ([Mode A]).
2. `integrations/neovim/tests/ui_test.lua` — remove `ALLOW["hotkey.lua"]` (+ its comment); probe
   `hotkey.lua`+`startinsert` → `want = false`.
3. `integrations/neovim/tests/hotkey_test.lua` (new, self-terminating) + registration in `tests/run.sh` as its own
   Level 2h `nvim -S tests/hotkey_test.lua` invocation — behavioural
   refusal test with a stubbed `vim.api`/`vim.cmd`/`vim.notify` and fake `actions`.
4. `voice_typing/ctl.py` — `_HOTKEY_HINTS["unsupported_mode"]` → "Dictation starts from Insert mode
   only — press i, then the voice key again."
5. `integrations/neovim/doc/voice_typing.txt` :64-66 — Normal-mode sentence → visible refusal, no mode change.
6. `tests/test_voicectl_hotkey.py` — one appended wording pin (EOF).

**Success Definition**:
- (a) `hotkey()` in mode `n` returns `"refused: unsupported_mode"`, calls `actions.start` 0×, `vim.cmd`
  0×, `nvim_create_augroup`/`nvim_create_autocmd` 0×, and shows exactly one WARN notify whose text
  contains `Insert mode only` and `(now: n)`; mode `i` → `actions.start()`; `v`/`R`/`c` → same refusal
  with their mode letter; a live phase → `stop` regardless of mode (unchanged).
- (b) `hotkey.lua` contains neither `startinsert` nor `stopinsert` nor `PIN_WINDOW_S`;
  `grep -rn PIN_WINDOW_S integrations/neovim` is empty.
- (c) ui_test: the static forbidden-token scan passes with NO allow-list entry for hotkey.lua; the
  "allow-list matches the tree" probe for `hotkey.lua`+`startinsert` expects absence and passes.
- (d) `ctl._HOTKEY_HINTS["unsupported_mode"]` contains `Insert mode only` and not `Normal`; the
  existing refusal test (`reply="refused: unsupported_mode"` → exit 1, no toggle, WARN/critical notify
  with that hint) still passes.
- (e) `timeout 150 integrations/neovim/tests/run.sh` exits 0; `timeout 120 .venv/bin/python -m pytest
  tests/test_voicectl_hotkey.py -q` passes.
- (f) README.md:249-250 and integrations/neovim/README.md:512 are UNCHANGED (already correct);
  `git diff --name-only` lists EXACTLY the six tracked files: hotkey.lua, ui_test.lua, run.sh,
  voice_typing/ctl.py, doc/voice_typing.txt, tests/test_voicectl_hotkey.py, AND `git status --short`
  shows `?? integrations/neovim/tests/hotkey_test.lua` (untracked files never appear in `git diff`).

## User Persona

**Target User**: the dictation user pressing the global voice key while Neovim is in Normal mode.
**Use Case**: the key is pressed by habit in Normal mode; the docs promise a visible refusal and no
typed words — because in Normal mode dictated words run as commands (the mass-deletion class).
**Pain Points Addressed**: BUG-008 — today the plugin silently enters Insert and starts a live session,
contradicting both READMEs, PRD §4.8.1 D, and the ctl hint (three different behaviours on record).

## Why

- PRD §4.8.1 D: "Start refuses non-insert mode in v1." README.md:249-250: "a Normal-mode press is
  refused visibly and **nothing is typed** (words in Normal mode are commands)". neovim README:512:
  "refused VISIBLY outside Insert mode, never a mode change". The item's OUTPUT is "one rule across
  lua, READMEs and ctl".
- The relaxation was pinned as *intended* by ui_test's ALLOW list — inverting the tripwire is what
  stops it coming back.
- Scope: BUG-008 only. BUG-007 (socket-less nvim) is T4.S1/S2 (parallel); README router alignment is
  T6.S1; BUG-009 exit codes are P1.M2.T2.

## What

### Success Criteria
- [ ] (a)–(f) above.
- [ ] **Not in scope**: `actions.lua`, `focus.py`, `_hotkey_nvim`/call site (T4.S2), README.md and
  neovim README edits (T6.S1; :512 is already correct), `stopinsert` behaviour elsewhere (none exists),
  the daemon, config, plan/PRD files.

## All Needed Context

### Context Completeness Check

_Pass._ The exact lines to delete/replace, the exact new strings, the tripwire entries to flip, the
stub idiom to copy, the two verify commands, and the parallel-item file overlaps are all pinned below
with line anchors (HEAD; re-anchor by symbol after T4.S2 lands).

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T5S1/research/hotkey_normal_mode_refusal.md
  why: "§0 the defect line-by-line (hotkey.lua :17-23 header, :101 PIN_WINDOW_S, :117-121 refusal to
        reuse, :123-145 branch to delete; the three contradicting docs + ctl hint); §1 the ui_test
        tripwire entries (:95/:96 tokens, :112-120 ALLOW, :200-202 probes); §2 the actions_test stub
        idiom; §3 ctl hint + the key-lookup test that cannot catch wording drift."
- file: integrations/neovim/lua/voice_typing/hotkey.lua
  why: "THE file. :17-23 header 'Dispatch (hotkey)' paragraph (rewrite); :29 GROUP (STAYS — used at :61/:79/:84/:90); :91 dead teardown
        `pcall(vim.api.nvim_create_augroup, GROUP .. "Pin", { clear = true })` (DELETE with the pin); was: keep if used by
        lines 30-94 — Task 0 greps; only the '..Pin' group goes); :97-101 PIN_WINDOW_S + its comment
        (delete); M.hotkey() :103-146: :103-116 unchanged (not_mounted / live-phase → stop); :117-121
        the refusal to KEEP, generalized; :123-145 the Normal branch to DELETE."
  pattern: "Final shape: `local mode = vim.api.nvim_get_mode().mode; if mode == 'i' then return
            actions.start() and 'start' or 'refused' end; vim.notify('voice-typing: dictation starts
            from Insert mode only (now: ' .. tostring(mode) .. ')', vim.log.levels.WARN); return
            'refused: unsupported_mode'`."
  gotcha: "Keep the return string EXACTLY 'refused: unsupported_mode' — ctl.py's hotkey path keys the
           hint on it (tests/test_voicectl_hotkey.py:80-85). Do not add stopinsert/stop in Normal mode."
- file: integrations/neovim/tests/ui_test.lua
  why: "Forbidden tokens :95 startinsert / :96 stopinsert (comments are stripped before scanning, so
        the header's prose mention is fine — but do not leave the literal in code); ALLOW :112-120
        (delete the 3-line comment + the hotkey.lua entry); probes :200-202 (flip startinsert to
        want=false; keep stopinsert want=false)."
  pattern: "The existing 'static: allow-list matches the tree (stale entries fail)' case IS the
            'contains neither startinsert nor stopinsert' assertion once the exemption is gone."
- file: integrations/neovim/tests/actions_test.lua
  why: "Stub idiom to copy (:100-135): a module-local `vim.api` table over state `s`
        (`nvim_get_mode = function() return { mode = s.mode } end`); recorders as counters."
- file: integrations/neovim/tests/run.sh
  why: "THE registration point. run.lua loads ONLY vectors.lua + client_fake_test.lua inside ONE shared
        nvim instance; every other suite (actions, setup, ui, target_guard, splice, partial) is its OWN
        invocation at Levels 2b-2g: `timeout 60 \"$NVIM\" --headless -u NONE -i NONE -n -S tests/X_test.lua
        || status=1`. Add Level 2h after 2g the same way. NEVER register from run.lua: the hotkey suite
        stubs the global `vim` (api/cmd/notify/schedule/log) and would break run.lua's closing qa!."
  pattern: "echo \"== Level 2h: hotkey dispatch suite (P1.M1.T5.S1) ==\" ; timeout 60 \"$NVIM\" --headless
            -u NONE -i NONE -n -S tests/hotkey_test.lua || status=1"
- file: integrations/neovim/tests/actions_test.lua
  why: "Self-termination idiom to copy (:10-15 real `vim.defer_fn` watchdog → `nvim_command(\"1cq!\")`;
        `qa!` on green). hotkey_test.lua must capture the REAL vim in a local BEFORE installing its stub
        and terminate through that local, or nvim never exits (timeout 124 = red for the wrong reason)."
- file: voice_typing/ctl.py
  why: ":698-699 `_HOTKEY_HINTS`; the hotkey refusal path shows this hint for reply
        'refused: unsupported_mode'. T4.S2 (parallel) edits _hotkey_nvim/call site — disjoint lines."
- file: tests/test_voicectl_hotkey.py
  why: ":80-85 test_nvim_refusal_is_exit_1_without_toggle asserts via the KEY (cannot catch wording);
        append one test pinning the new wording at EOF (T4.S2 also appends here — re-read the tail)."
- file: integrations/neovim/doc/voice_typing.txt
  why: ":64-66 'Normal mode dictates at the caret: the plugin enters Insert, then pins under the
        unchanged Insert-only rule.' → replace with the refusal sentence."
- docfile: PRD.md
  why: "§4.8.1 D: 'Start refuses non-insert mode in v1.'"
```

### Current Codebase tree (relevant slice)

```bash
integrations/neovim/
├── lua/voice_typing/hotkey.lua     # M.hotkey :103-146; Normal→startinsert :123-145; PIN_WINDOW_S :101   ← EDIT
├── tests/ui_test.lua               # forbidden tokens :95-96; ALLOW :112-120; probes :200-202          ← EDIT
├── tests/hotkey_test.lua                                                                          ← CREATE
├── tests/run.lua                   # shared-instance runner (vectors + client_fake ONLY)           READ ONLY
├── tests/run.sh                     # Levels 2a-2g: one nvim -S per suite                                       ← EDIT (+Level 2h)
├── tests/actions_test.lua          # stub idiom                                                              READ ONLY
├── tests/run.sh                    # headless runner (timeout 20/60 nvim -u NONE -i NONE -n)            USE
├── doc/voice_typing.txt            # :64-66 stale Normal-mode sentence                                      ← EDIT
└── README.md                       # :512 already says refusal — UNCHANGED (T6.S1 owns the file)
voice_typing/ctl.py                 # _HOTKEY_HINTS :698-699                                                 ← EDIT (1 line)
tests/test_voicectl_hotkey.py       # :80-85 refusal test; append wording pin at EOF                        ← EDIT (append)
README.md                           # :249-250 already correct — UNCHANGED
```

### Desired Codebase tree

```bash
integrations/neovim/lua/voice_typing/hotkey.lua   # one refusal for mode ~= 'i'; no startinsert / PIN_WINDOW_S / pin autocmd
integrations/neovim/tests/ui_test.lua             # ALLOW without hotkey.lua; probe hotkey.lua+startinsert want=false
integrations/neovim/tests/hotkey_test.lua         # mode n/v/R → refused, 0 start, 0 vim.cmd, 1 WARN; mode i → start; live → stop
integrations/neovim/tests/run.sh                   # + Level 2h: nvim -S tests/hotkey_test.lua
integrations/neovim/doc/voice_typing.txt          # :64-66 refusal sentence
voice_typing/ctl.py                              # hint: "Dictation starts from Insert mode only — press i, then the voice key again."
tests/test_voicectl_hotkey.py                    # + test_unsupported_mode_hint_says_insert_only
```

### Known Gotchas

```python
# CRITICAL #1 — KEEP THE RETURN CODE 'refused: unsupported_mode'. ctl.py's hotkey path maps that reply to
# _HOTKEY_HINTS["unsupported_mode"] + exit 1 (test_voicectl_hotkey.py:80-85). Only the TEXT changes.
# CRITICAL #2 — ui_test STRIPS COMMENTS before scanning, but the header prose should not keep the literal
# 'startinsert' anyway (grep-clean is the proof in (b)). Write "entering Insert" in the new paragraph.
# CRITICAL #3 — GROUP STAYS (used at :61/:79/:84/:90). Delete the pin group/autocmd in hotkey() AND the
# now-dead teardown line :91 `pcall(vim.api.nvim_create_augroup, GROUP .. "Pin", { clear = true })`.
# CRITICAL #3b — REGISTER IN run.sh, NOT run.lua. run.lua shares one nvim instance with client_fake_test;
# our suite overwrites the global `vim` and would break its closing qa!. Self-terminate like
# actions_test.lua: `local real_vim = vim` BEFORE the stub; real_vim.defer_fn watchdog →
# real_vim.api.nvim_command("1cq!"); real_vim.api.nvim_command("qa!") on green.
# CRITICAL #4 — THE BEHAVIOURAL TEST MUST FAIL BEFORE THE FIX (TDD): against today's file, mode 'n'
# returns 'start' and calls vim.cmd('startinsert'). Run it RED first, then edit hotkey.lua → GREEN.
# CRITICAL #5 — STUB FAIL-LOUD, NOT SILENT: vim.api.nvim_create_augroup / nvim_create_autocmd and vim.cmd
# should raise (or count and be asserted 0) so a reintroduced pin cannot pass. Stub vim.log.levels.WARN,
# vim.notify (recorder), vim.schedule (run immediately), vim.loop only if the code path touches it
# (after the fix it must not).
# CRITICAL #6 — PARALLEL T4.S2 edits ctl.py (_hotkey_nvim, call site) and APPENDS to
# tests/test_voicectl_hotkey.py, and touches neovim README :514-515. Ours: ONE dict line (:699), one EOF
# append (re-read the tail at the new HEAD), README :512 UNCHANGED (already correct). No overlap.
# CRITICAL #7 — HEADLESS ONLY: run via `timeout 150 integrations/neovim/tests/run.sh` (it wraps
# `timeout 20/60 nvim --headless -u NONE -i NONE -n`). Never attach to a user nvim server; never
# `nvim --server` against a live instance. No scratch under /tmp.
# CRITICAL #8 — AGENTS.md: every command under `timeout`, bash-tool timeout above it
# (run.sh → 150/200; pytest → 120/180); .venv/bin/python; no bare python/pytest (zsh aliases).
# CRITICAL #9 — DO NOT edit README.md, integrations/neovim/README.md (T6.S1), focus.py/actions.lua
# (T4.S1 / sibling), daemon, config, plan files, PRD.md, tasks.json.
```

## Implementation Blueprint

### Implementation Tasks (TDD: tests first)

```yaml
Task 0: PREFLIGHT (read-only):
  git log --oneline -1; git status --short | head
  sed -n '25,100p' integrations/neovim/lua/voice_typing/hotkey.lua | grep -n "GROUP"     # other uses of GROUP?
  grep -nE "Level 2|nvim|-S tests" integrations/neovim/tests/run.sh | tail -8            # Level 2g line to append 2h after
  grep -rnE "PIN_WINDOW_S|startinsert" integrations/neovim --include=*.lua --include=*.txt --include=*.md | grep -v tests/
  timeout 150 integrations/neovim/tests/run.sh 2>&1 | tail -5                            # GREEN before (bash 200)
  timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q 2>&1 | tail -3  # GREEN before (bash 180)

Task 1: CREATE integrations/neovim/tests/hotkey_test.lua + register in run.sh (RED first).
  run.sh: after the Level 2g block add `echo "== Level 2h: hotkey dispatch suite (P1.M1.T5.S1) =="` and
  `timeout 60 "$NVIM" --headless -u NONE -i NONE -n -S tests/hotkey_test.lua || status=1`.
  Self-termination: `local real_vim = vim` before the stub; real_vim.defer_fn watchdog → "1cq!"; "qa!" on green.
  Harness: stub `vim = { api = { nvim_get_mode = function() return { mode = s.mode } end,
  nvim_create_augroup = fail, nvim_create_autocmd = fail }, cmd = recorder (fails the test on any call),
  notify = recorder, schedule = function(f) f() end, log = { levels = { WARN = 4 } } }`;
  `local M = dofile(<path to hotkey.lua>)` (or package.loaded dance as actions_test does);
  `M._actions = { state = function() return s.phase end, start = function() s.starts = s.starts + 1; return true end,
  stop = function() s.stops = s.stops + 1 end }`.
  CASES: (1) phase 'listening' + mode 'n' → 'stop', starts==0, stops==1, notify 0;
         (2) mode 'i' → 'start', starts==1, notify 0, cmd 0;
         (3) modes 'n','v','R','c' (loop) → 'refused: unsupported_mode', starts==0, stops==0, cmd==0,
             augroup/autocmd never called, exactly one notify at WARN whose msg matches
             "Insert mode only" and "(now: <mode>)";
         (4) static: hotkey.lua source contains neither 'startinsert' nor 'stopinsert' nor 'PIN_WINDOW_S'.
  RUN: timeout 150 integrations/neovim/tests/run.sh → case (3)/(4) RED.

Task 2: EDIT hotkey.lua. Replace :117-145 with the single refusal (final shape in the file entry above);
  delete :97-101 (PIN_WINDOW_S + its comment) and the pin group/autocmd; rewrite the header paragraph
  (:17-23) to: "Dispatch (hotkey): a live generation → stop (drain). Insert mode → the controller's own
  start(). Any other mode, Normal included, refuses VISIBLY (WARN) and changes nothing — words in
  Normal mode are commands, so Start is Insert-only in v1 (PRD §4.8.1 D). Also delete the dead :91 Pin teardown line; GROUP itself stays."  RUN: run.sh → GREEN.

Task 3: EDIT ui_test.lua: delete the 3-line comment + `["hotkey.lua"] = { startinsert = true },`;
  probe `{ f = "hotkey.lua", tok = "startinsert", want = false },`. RUN: run.sh → GREEN (static scan now
  enforces absence).

Task 4: EDIT ctl.py :699 → "Dictation starts from Insert mode only — press i, then the voice key again."
  APPEND to tests/test_voicectl_hotkey.py (EOF, after T4.S2's tests at the new HEAD):
    def test_unsupported_mode_hint_says_insert_only():
        h = ctl._HOTKEY_HINTS["unsupported_mode"]
        assert "Insert mode only" in h and "Normal" not in h
  RUN: timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q → GREEN.

Task 5: EDIT doc/voice_typing.txt :64-66: "Normal mode is refused with a visible warning and nothing
  is typed / no mode change (words in Normal mode are commands); press |i| first." Leave README.md:249-250
  and neovim README:512 untouched (already promise refusal). Then Level 2 gates + the Level 4 file check (six tracked + one untracked; do NOT stage files to make the diff show seven).
```

### Integration Points

```yaml
NEOVIM:  hotkey.lua is the only behaviour change; reply code 'refused: unsupported_mode' unchanged
CLI:     ctl.py one hint string; reply→hint→exit 1 mapping unchanged
DOCS:    doc/voice_typing.txt only; READMEs already correct (T6.S1 owns their files)
CONFIG:  none
```

## Validation Loop

### Level 1
```bash
cd /home/dustin/projects/voice-typing
grep -nE "startinsert|stopinsert|PIN_WINDOW_S|InsertEnter" integrations/neovim/lua/voice_typing/hotkey.lua || echo "L1 PASS: clean"
grep -rn "PIN_WINDOW_S" integrations/neovim voice_typing || echo "L1 PASS: PIN_WINDOW_S gone"
grep -n '"hotkey.lua"' integrations/neovim/tests/ui_test.lua                       # only the want=false probe
timeout 120 .venv/bin/python -m py_compile voice_typing/ctl.py tests/test_voicectl_hotkey.py && echo "L1 PASS"
```

### Level 2
```bash
timeout 150 integrations/neovim/tests/run.sh 2>&1 | tail -8                               # bash 200 — exit 0
timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q 2>&1 | tail -3    # bash 180 — all pass
```

### Level 3 (headless, no user server)
```bash
# Prove the tripwire is live: temporarily re-add a `vim.cmd("startinsert")` line → run.sh must FAIL the static
# case; revert. Then confirm the behavioural cases ran:
timeout 150 integrations/neovim/tests/run.sh 2>&1 | grep -iE "hotkey" | head
```

### Level 4
```bash
git diff --name-only    # == exactly SIX tracked: hotkey.lua, ui_test.lua, run.sh, voice_typing/ctl.py, doc/voice_typing.txt, tests/test_voicectl_hotkey.py
git status --short | grep hotkey_test.lua    # '?? integrations/neovim/tests/hotkey_test.lua' (untracked → never in git diff)
# (optional: `git add -N integrations/neovim/tests/hotkey_test.lua` makes `git diff --name-only` show all seven; do not stage otherwise)
git diff --exit-code -- README.md integrations/neovim/README.md && echo "L4 PASS: READMEs untouched"
grep -nE "Normal" integrations/neovim/doc/voice_typing.txt | head            # only the refusal sentence
```

## Final Validation Checklist

- [ ] (a) refusal in every non-Insert mode, 0 start/0 cmd/0 autocmd, one WARN with `(now: <mode>)`; Insert → start; live → stop
- [ ] (b) hotkey.lua free of startinsert/stopinsert/PIN_WINDOW_S/InsertEnter
- [ ] (c) ui_test static scan passes with no hotkey.lua exemption; probe want=false
- [ ] (d) hint wording pinned; existing refusal test green
- [ ] (e) both verify commands pass; (f) READMEs untouched; `git diff --name-only` == six tracked files (run.sh, not run.lua) + `?? hotkey_test.lua` in `git status --short`
- [ ] [Mode A] header paragraph + doc/voice_typing.txt updated; return code string unchanged

## Anti-Patterns to Avoid

- ❌ Refusing with `stopinsert`/any mode change, or "refusing" but still entering Insert
- ❌ Changing the reply code (`refused: unsupported_mode`) or the hint KEY
- ❌ Leaving the ALLOW entry / a `want=true` probe, or asserting absence only in the new test (the static scan must enforce it)
- ❌ Editing README.md / neovim README (already correct; T4.S2 is touching :514-515; T6.S1 owns alignment)
- ❌ Running nvim against a real user server; unbounded commands; bare python/pytest
- ❌ Touching actions.lua, focus.py, `_hotkey_nvim`, daemon, config, plan/PRD files

## Confidence Score

**9.5/10**. The defect, the tripwire and the hint are each pinned to exact lines with exact replacement
strings; the fix deletes code rather than adding it; the test seam (stubbed `vim.api` over state, fake
`actions`) is an existing idiom; both verify commands are the item's own. The −0.5 is only copy-fidelity of the
self-termination idiom (a missed qa! shows as timeout 124).

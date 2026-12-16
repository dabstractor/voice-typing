# PRP — P1.M1.T4.S2: ctl refuses with a hint when the focused nvim has no client socket (BUG-007)

## Goal

**Feature Goal**: `voicectl hotkey` with a socket-less Neovim focused (bare terminal / GUI / wrapper — no
`$XDG_RUNTIME_DIR/voice-typing/nvim/<pid>.sock`) refuses with a fixed, text-free error + the existing
hint, exit 1, and NEVER falls back to the generic `toggle` (whose keystrokes become Normal-mode commands).
Consumes `Surface.kind == "nvim-unreachable"` from P1.M1.T4.S1. Generic surfaces (no nvim process) still
toggle exactly as today.

**Deliverable** (3 files edited, no new files): `voice_typing/ctl.py` (one branch + one constant),
`tests/test_voicectl_hotkey.py` (append-only tests), `integrations/neovim/README.md` (:514-515 one clause).

**Success Definition**:
- (a) `Surface("nvim-unreachable", …)` → `ctl.main(["hotkey"]) == 1`, `sent == []` (no toggle), stdout has the
  error, `_notify` called once with urgency critical and hint `_HOTKEY_HINTS["no voice-typing client registered"]`.
- (b) `Surface("generic", …)` (no nvim process) → `sent == ["toggle"]`, calls `== []` — unchanged (`:51` pin).
- (c) Existing pins stay green: tmux+nvim error, ambiguous refusal, unreachable-reply, no-nvim toggle.
- (d) `timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q` → all pass; `git diff --name-only`
  == the 3 files.

## Why
BUG-007 (PRD §4.11/README :249-251): the guard exists only for `tmux` surfaces with "nvim" in the pane command
(ctl.py :747-750); every other non-nvim kind falls through `return None` (:751) → `cmd = "toggle"` (:864). With a
socket-less nvim in Normal mode the dictated words execute as edits (mass-deletion class). T4.S1 makes the router
detect the case; this task makes the CLI act on it.

## What
### Success Criteria
- [ ] `_hotkey_nvim` returns the new error for `kind == "nvim-unreachable"` (checked with the other refusals, BEFORE
      the generic fall-through); no other branch changes.
- [ ] Error text contains the existing hint key as a substring (so the call site's lookup applies the hint unchanged).
- [ ] Docs clause names the socket-less case; README.md untouched (T6.S1 owns router docs).

## All Needed Context
### Context Completeness Check
_Pass._ Both branches, the call site's hint lookup, the test helper's return shape, the template test and the doc
line are quoted with line numbers; the new constant and tests are verbatim.

### Documentation & References
```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T4S2/research/ctl_socketless_nvim.md
  why: "Line-numbered map of _hotkey_nvim (:726-765), the call site (:852-864), _HOTKEY_HINTS (:698-706), the test
        helper (:24) and both doc anchors."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/focus_router.md
  why: "Decision 4 (line ~62): ctl._hotkey_nvim handles 'nvim-unreachable' with a fixed error; line ~39: 'a focused
        nvim that cannot answer is an error, never a blind keystroke toggle'."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T4S1/PRP.md
  why: "CONTRACT: resolve() -> Surface('nvim-unreachable', window, None, None, detail='no socket') when exactly one
        nvim process is under the focused window pid and no socket. Its tests/test_focus.py adds are not ours."
  critical: "ctl ignores unknown kinds today (T4.S1's PRP says so) — THIS task adds the ctl branch."
- file: voice_typing/ctl.py
  why: "EDIT _hotkey_nvim only: insert the new branch right after the `ambiguous` check (:744-745) and BEFORE
        `if surface.kind != \"nvim\":` (:746). Add the constant next to _AMBIGUOUS_FOCUS (:711-720)."
  pattern: "Mirror _AMBIGUOUS_FOCUS: module-level fixed string, comment naming the BUG/PRP task, returned verbatim."
  gotcha: "Call site keys the hint on a SUBSTRING of the reply — the error MUST contain 'no voice-typing client
           registered' verbatim. Do not touch the tmux branch (:747-750), the except path, or main()."
- file: tests/test_voicectl_hotkey.py
  why: "APPEND after :88's test. `_wired(monkeypatch, surface, reply=...)` :24 returns (sent, calls, notes); notes are
        the captured _notify calls. Template :88-90: `sent, _, notes = _wired(...)`, `ctl.main(['hotkey']) == 1`,
        `sent == []`."
  gotcha: "Do not modify existing tests (the :51 generic->toggle pin MUST stay). Build the surface as
           focus.Surface('nvim-unreachable', WINDOW, None, None, detail='no socket') (WINDOW exists in the file)."
- file: integrations/neovim/README.md   # :514-515 the 'cannot answer' clause
- file: README.md                       # :249-251 already promises this — READ ONLY here (T6.S1 owns router docs)
```

### Current / Desired tree
```bash
voice_typing/ctl.py                       # _hotkey_nvim :726-765, _HOTKEY_HINTS :698, call site :852-864   ← EDIT
tests/test_voicectl_hotkey.py             # _wired :24; pins :51 :71 :80 :88                            ← EDIT (append)
integrations/neovim/README.md             # :514-515                                                      ← EDIT
# untouched: focus.py (T4.S1), typing_backends.py, hotkey.lua (T5.S1), README.md (T6.S1), any plan/PRD file
```

### Known Gotchas
```python
# CRITICAL #1 — DEPENDENCY GATE: `grep -n "nvim-unreachable" voice_typing/focus.py` must show the branch/constant;
#   if absent, STOP and report (T4.S1 not merged). The new tests construct Surface(...) directly, so they would
#   pass without T4.S1 — the gate is a static check, not a test.
# CRITICAL #2 — ORDER: the new branch goes with the refusals (after `ambiguous`), never after `return None`.
# CRITICAL #3 — HINT BY SUBSTRING: the error must contain 'no voice-typing client registered' exactly.
# CRITICAL #4 — EXIT CODE: the call site already returns 1 for replies starting with 'error' — do not add a new path.
# CRITICAL #5 — No checks.json is configured: the agent's own loop (below) is the gate. pytest under `timeout 120`,
#   bash-tool timeout 180, .venv/bin/python (zsh aliases shadow python3). No daemon, no desktop, no nvim process:
#   _wired monkeypatches focus.resolve/nvim_call and the socket sender.
# CRITICAL #6 — DO NOT edit focus.py, README.md, hotkey.lua, typing_backends.py, tasks.json, PRD.md, prd_snapshot.md.
```

## Implementation Blueprint
### Implementation Tasks (TDD: tests first)
```yaml
Task 0: PREFLIGHT — grep -n "nvim-unreachable" voice_typing/focus.py  (present, else STOP).

Task 1: APPEND to tests/test_voicectl_hotkey.py (RED: today the surface kind is ignored → toggle is sent):
  # P1.M1.T4.S2 — BUG-007: a socket-less nvim (bare terminal/GUI/wrapper) is REFUSED with the
  # existing 'no voice-typing client registered' hint — never the generic toggle.
  def test_socketless_nvim_is_refused_with_hint_not_blind_toggled(monkeypatch, capsys):
      surface = focus.Surface("nvim-unreachable", WINDOW, None, None, detail="no socket")
      sent, calls, notes = _wired(monkeypatch, surface)
      assert ctl.main(["hotkey"]) == 1
      assert sent == [] and calls == []          # no toggle, no nvim call
      out = capsys.readouterr().out
      assert "no voice-typing client registered" in out and "blind keystroke toggle refused" in out
      # _wired (:33) captures _notify as (summary, body, urgency): the key substring is in the SUMMARY,
      # the body IS the hint value, the urgency is critical (the :93 template form).
      assert len(notes) == 1 and "no voice-typing client registered" in notes[0][0]
      assert notes[0][1] == ctl._HOTKEY_HINTS["no voice-typing client registered"]
      assert notes[0][2] == "critical"

  def test_generic_without_any_nvim_process_still_toggles(monkeypatch):
      sent, calls, _notes = _wired(monkeypatch, focus.Surface("generic", WINDOW, None, None))
      assert ctl.main(["hotkey"]) == 0 and sent == ["toggle"] and calls == []
  (`notes` entries are `(summary, body, urgency)` per `_wired` :33 — the existing :71/:93 tests assert them.)
  RUN: timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q  → first test RED (sent == ["toggle"]).

Task 2: EDIT voice_typing/ctl.py
  - ADD next to _AMBIGUOUS_FOCUS (~:720):
      # BUG-007 / P1.M1.T4.S2: an nvim under the focused window with NO client socket (bare terminal/GUI/
      # wrapper, plugin absent or setup() not run). Refuse — a blind toggle types words into Normal mode
      # as commands. The phrase 'no voice-typing client registered' is the existing _HOTKEY_HINTS key.
      _NVIM_UNREACHABLE = ("error: this nvim has no voice-typing client registered "
                           "(no socket under $XDG_RUNTIME_DIR/voice-typing/nvim) - blind keystroke toggle "
                           "refused; start dictation from inside nvim or focus another window")
  - EDIT _hotkey_nvim, right after the `ambiguous` check and BEFORE `if surface.kind != "nvim":`:
      if surface.kind == "nvim-unreachable":  # BUG-007: socket-less nvim — refuse, never toggle
          return _NVIM_UNREACHABLE
  - Docstring: add one sentence ("A socket-less nvim (kind 'nvim-unreachable') is refused the same way
    (_NVIM_UNREACHABLE); only a surface with NO nvim process falls back to the generic toggle.").

Task 3: EDIT integrations/neovim/README.md :514-515 — replace "A focused nvim that cannot answer is an error
  (`exit 1`), never a keystroke toggle." with: "A focused nvim that cannot answer — no client socket under
  `$XDG_RUNTIME_DIR/voice-typing/nvim` (plugin not loaded / opened before the install) or no reply — is an
  error (`exit 1`, with the restart hint), never a keystroke toggle."

Task 4: VERIFY — timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q  (all green);
  git diff --name-only == the 3 files. Commit only if directed.
```

### Implementation Patterns & Key Details
```python
# Call site (UNCHANGED, :856-863): reply startswith "error" → hint = first _HOTKEY_HINTS value whose KEY is a
# substring of the reply → _notify("voice-typing: " + reply.removeprefix("error: "), hint, urgency="critical")
# → return 1. So the new string needs NO call-site change as long as it contains the hint key.
```

### Integration Points
```yaml
UPSTREAM: P1.M1.T4.S1 — focus.py emits kind "nvim-unreachable" (detail "no socket"). Static gate in Task 0.
SIBLINGS (disjoint): T5.S1 hotkey.lua Normal-mode refusal; T6.S1 README.md router docs (README :249-251 becomes
  true with this task — no edit here).
NO config / protocol / exit-code changes: exit 1 via the existing error path; exit 2/64 contracts untouched.
```

## Validation Loop
### Level 1 — static
```bash
cd /home/dustin/projects/voice-typing
grep -n "nvim-unreachable" voice_typing/focus.py voice_typing/ctl.py     # T4.S1 branch present + ours
grep -n "_NVIM_UNREACHABLE" voice_typing/ctl.py | head -3                   # constant + return site
.venv/bin/python -m py_compile voice_typing/ctl.py && echo "L1 PASS"
```
### Level 2 — tests (the gate; no checks.json configured)
```bash
timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q 2>&1 | tail -3     # bash timeout 180
# Expected: all pass — incl. :51 generic->toggle, :71 unreachable-reply, :80 refusal, :88 tmux template.
```
### Level 3 — scope
```bash
git diff --name-only     # == voice_typing/ctl.py, tests/test_voicectl_hotkey.py, integrations/neovim/README.md
git diff --exit-code -- voice_typing/focus.py README.md integrations/neovim/lua voice_typing/typing_backends.py && echo "L3 PASS"
git diff -- tests/test_voicectl_hotkey.py | grep -c "^-[^-]"     # 0 — append-only
```

## Final Validation Checklist
- [ ] (a)–(d) hold; T4.S1 gate passed; `nvim-unreachable` refused with hint, exit 1, nothing sent.
- [ ] Generic surface still toggles; no existing test or sibling file touched; docs clause widened.
- [ ] Hint lookup unaffected (substring key present); exit codes 2/64 semantics untouched.

## Anti-Patterns to Avoid
- ❌ Falling through to `toggle` for any nvim-bearing surface; ❌ a new hint key or call-site branch (reuse the
  substring lookup + existing error path); ❌ text from the surface/window in the error (fixed text only);
  ❌ editing focus.py / README.md / hotkey.lua; ❌ modifying the :51 pin; ❌ un-timed pytest or bare `python`.

## Confidence Score
**9/10** — small, fully mapped change; verbatim constant/tests; `_wired`'s `notes` shape `(summary, body,
urgency)` (:33) is verified and the assertions above index it accordingly (hint value in the body, critical).

# PRP — P1.M1.T3.S3: voicectl hotkey refuses an ambiguous focus target

## Goal

**Feature Goal**: Close the last blind spot of BUG-003 on the hotkey path. When `focus.resolve()`
reports the focused target as **ambiguous** — two or more tmux clients (`detail == "tmux"`) or nvim
processes (`detail == "nvim"`) under the ONE pid Hyprland reports for a split/tabbed terminal window —
`voicectl hotkey` must **refuse**: print one fixed, text-free error, raise a desktop notification with a
new actionable hint, and exit 1. It must **never** guess an editor, ask an nvim, or degrade to the generic
`toggle` (today `_hotkey_nvim` returns `None` for every `kind != "nvim"` and `main` blind-toggles).

**Deliverable** (1 source file edited, 1 test file appended; no new files):
1. `voice_typing/ctl.py` — `_HOTKEY_HINTS["ambiguous focus"]`; module constants `_AMBIGUOUS_FOCUS`
   (two fixed messages) + `_AMBIGUOUS_FOCUS_DEFAULT`; an `if surface.kind == "ambiguous": return …`
   branch as the FIRST check after `focus.resolve()` in `_hotkey_nvim` (+ accurate docstring); a 1-line
   stdout-label rule in `main`'s hotkey branch (nvim's own reply keeps `nvim: `, a router-side `error:`
   does not) + the hotkey comment.
2. `tests/test_voicectl_hotkey.py` — APPEND 4 tests (5 cases) under a banner; the existing 10 cases
   (`:44-:107`) stay green and unmodified.

**Success Definition**:
- (a) `Surface("ambiguous", …, detail="tmux")` and `detail="nvim"` → `ctl.main(["hotkey"]) == 1`; the
  socket recorder sees **no** command (no `toggle`); `focus.nvim_call` is **never** invoked; stdout is
  exactly `voice-typing: <message>\n`; `_notify` is called once with
  `("voice-typing: ambiguous focus: …", _HOTKEY_HINTS["ambiguous focus"], "critical")`.
- (b) An unknown/`None` `detail` still refuses with `_AMBIGUOUS_FOCUS_DEFAULT` (never a toggle).
- (c) The messages are fixed constants: start with `error: ` (main's refusal branch) and contain the
  hint key `ambiguous focus`; no pid, pane id, or recognized text.
- (d) Existing behaviour untouched: no-nvim → exactly `toggle`; a focused registered nvim answers for
  itself (`nvim: start` / `nvim: stop`); unreachable/refused/no-client → exit 1 as today; router crash →
  `toggle`. The 10 baseline cases pass unmodified.
- (e) `timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q` → **15 passed**
  (bash-tool 180). `git diff --name-only` == `{voice_typing/ctl.py, tests/test_voicectl_hotkey.py}`.

## User Persona

**Target User**: the opt-in `backend="auto"` / `voicectl hotkey` user with a split or tabbed terminal
(kitty, WezTerm, Ghostty, foot…) running two tmux sessions or two nvims in ONE window. **Use Case**: they
press the global dictation key while one split is focused. **Before**: the key silently toggles the
daemon — keystrokes/pastes may land in the wrong split, or words land in a Normal-mode nvim as commands.
**After**: a critical desktop notification tells them why nothing started and what to do (give each
editor its own window), and nothing is typed anywhere. **Pain Points Addressed**: BUG-003's hotkey half —
"starts dictation in … the wrong split's session/editor" — and the hunt's recommendation: "refuse
(visibly) when more than one tmux client or nvim is a descendant of the focused window pid instead of
guessing; document the limitation."

## Why

- **Decision 3** (`architecture/focus_router.md`): "`resolve()` returns `Surface(kind="ambiguous",
  detail=<fixed, text-free description>)` when >1 tmux client OR >1 nvim process sits under the focused
  window pid … `voicectl hotkey` refuses with an error." Decision 4: "`ctl._hotkey_nvim` handles …
  `kind == "ambiguous"` with fixed error strings + new `_HOTKEY_HINTS` entries; never `toggle`."
- **S1 (landed) deliberately left this to us**: its PRP states "an 'ambiguous' surface still
  blind-toggles TODAY — T3.S3 adds the refusal." S2 (parallel) makes `TmuxBackend` use keystrokes on the
  SAME signal — so the user who follows the hint "use plain toggle" gets a safe outcome.
- **A blind toggle into an ambiguous nvim target is the BUG-007 hazard** (words typed into Normal mode
  are commands). The refusal is the only safe default; the nvim message therefore qualifies the
  "plain toggle" escape with "only in Insert mode".
- **Scope discipline.** Only `ctl.py`'s hotkey leg + its tests. NOT: `focus.py` (S1), `typing_backends.py`
  (S2, parallel — disjoint files), `nvim-unreachable` (T4.S1 adds the kind; T4.S2 adds its refusal
  branch HERE — leave the seam obvious), README (T6.S1).

## What

An `ambiguous` surface from `focus.resolve()` makes `_hotkey_nvim` return a fixed `error: ambiguous
focus: …` string instead of `None`; `main`'s existing error branch prints it (unlabelled — it is not an
nvim reply), notifies with the new hint and exits 1. No new command, flag, or socket traffic.

### Success Criteria

- [ ] `_HOTKEY_HINTS` has key `"ambiguous focus"`; `_AMBIGUOUS_FOCUS` has exactly the keys `"tmux"`,
      `"nvim"` with the verbatim texts below; `_AMBIGUOUS_FOCUS_DEFAULT` exists.
- [ ] `_hotkey_nvim`: `kind == "ambiguous"` is checked FIRST (before `kind != "nvim"`), returns
      `_AMBIGUOUS_FOCUS.get(surface.detail or "", _AMBIGUOUS_FOCUS_DEFAULT)`, never `None`.
- [ ] `main`: `label = "" if reply.startswith("error: ") else "nvim: "`; exit 1 + critical notification
      with the hint for both variants; no `send_command`/`_send_command_with_loading_hint` call.
- [ ] Docstring of `_hotkey_nvim` states the ambiguity rule; the hotkey comment in `main` mentions it.
- [ ] 4 new tests (5 cases) pass; the 10 baseline cases pass unmodified; suite = 15 passed; diff = 2 files.

## All Needed Context

### Context Completeness Check

_Pass._ Both new messages, the hint, the branch, the label rule and all four test bodies are given
verbatim; the exact lines being edited (`:698-741`, `:821-835`) and the `_wired` recorder's API are
quoted; the upstream `Surface`/`resolve()` contract is on disk and cited by line; the two parallel
siblings' file boundaries are disjoint; the gate command was run at baseline (10 passed).

### Documentation & References

```yaml
# MUST READ — this task's research: live line numbers, the 10-case baseline, decisions D1–D5
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T3S3/research/hotkey_ambiguous_refusal_design.md
  why: "§1 the exact on-disk state of focus.py/ctl.py/tests (what blind-toggles today and where).
        §2 D1–D5: refusal flows through main's existing error branch; two messages + a default; the
        nvim variant qualifies 'plain toggle' (BUG-007 hazard); the stdout label rule and why the
        existing substring tests stay green; branch placement for T4.S2."
  critical: "D3: without the label rule the tmux refusal prints as 'voice-typing: nvim: error: ambiguous
            focus: several tmux clients…' — a hotkey user reading a terminal would think nvim is involved."

# THE DECISION (contract source)
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/focus_router.md
  why: "Decisions 3 and 4 (:52-63): the 'ambiguous' surface with a text-free detail code; 'voicectl
        hotkey refuses with an error'; 'fixed error strings + new _HOTKEY_HINTS entries; never toggle'."

# THE UPSTREAM CONTRACT — S1 (landed on disk)
- file: voice_typing/focus.py
  why: ":405-415 `Surface(kind, window, tmux, nvim, detail=None)` (frozen). :418-445 `resolve()`:
        `Surface('ambiguous', window, None, None, detail='tmux')` at :425 when tmux_focus() is
        'ambiguous' — checked BEFORE any nvim/tmux pick; `detail='nvim'` at :439 when
        len(nvim_processes(window_pid)) > 1. 'nvim-unreachable' exists only in docstrings (T4.S1)."
  pattern: "`detail` is a fixed CODE ('tmux' | 'nvim'), never a sentence, pid or text. Consumers switch
            on it; they never parse it."
  gotcha: "Do NOT add a 'nvim-unreachable' branch here — T4.S1 adds the kind and T4.S2 the refusal."

# THE PARALLEL SIBLING — disjoint files
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T3S2/PRP.md
  why: "TmuxBackend keystroke fallback on the SAME ambiguous signal. Its Integration Points: 'P1.M1.T3.S3
        (voicectl hotkey): refuses focus.resolve() kind ambiguous (ctl.py) — disjoint.' It edits only
        typing_backends.py + tests/test_typing_backends.py."
  critical: "Because S2 lands keystroke fallback, the tmux message's 'or use plain toggle' is a SAFE
            manual escape hatch (keystrokes reach the focused split). Keep it."

# THE FILE TO EDIT
- file: voice_typing/ctl.py
  why: "_HOTKEY_HINTS :698-705 (3 keys, inserted in order; main() picks the FIRST key that is a substring
        of the reply). _hotkey_nvim :708-741: `surface = focus.resolve(); if surface.kind != 'nvim': …
        return None` (:721-726) — the blind-toggle hole; the whole body sits in ONE try/except that
        degrades a router crash to toggle (:731-738). main hotkey branch :821-835: print, error branch
        (:828-833), `cmd = 'toggle'` (:834)."
  pattern: "Fixed text-free error strings + a `_HOTKEY_HINTS` entry whose KEY is a substring of the
            message (main's lookup is `next(h for key, h in … if key in reply)`)."

# THE TEST FILE (append-only)
- file: tests/test_voicectl_hotkey.py
  why: "`_wired(monkeypatch, surface, reply='start')` :22-41 returns `(sent, calls, notes)`: `sent` =
        commands through the arm transport (a list), `calls` = nvim_call invocations, `notes` =
        `(summary, body, urgency)` tuples from the patched `_notify`. `ctl.send_command` is pytest.fail.
        :44-:107 are the 10 baseline cases (10 passed at research time)."
  gotcha: "The file imports only `pytest`, `ctl`, `focus` at top — the new tests need nothing more. The
           module docstring's contract paragraph gains one sentence about ambiguity."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/focus.py             # S1 landed: Surface.detail, resolve() -> 'ambiguous' (detail 'tmux'|'nvim').  (read-only)
voice_typing/ctl.py               # _HOTKEY_HINTS :698; _hotkey_nvim :708 (kind != 'nvim' => None => toggle);  ← EDIT
                                  # main hotkey branch :821-835 (print label, error branch, toggle).
voice_typing/typing_backends.py   # S2 (parallel): keystroke fallback on ambiguity — DISJOINT file.       (do not touch)
tests/test_voicectl_hotkey.py     # 10 green cases; _wired recorder :22-41.                                 ← EDIT (append)
```

### Desired Codebase tree with files to be changed

```bash
voice_typing/ctl.py               # EDIT: +_HOTKEY_HINTS['ambiguous focus'], +_AMBIGUOUS_FOCUS/_DEFAULT, ambiguous branch in
                                  # _hotkey_nvim (+docstring), stdout label rule + comment in main.
tests/test_voicectl_hotkey.py     # APPEND 4 tests (5 cases) under a banner; docstring sentence. No existing line changed.
# Nothing else: no focus.py, no typing_backends.py, no README (T6.S1), no nvim-unreachable (T4.S1/S2).
```

### Known Gotchas of our Codebase & Library Quirks

```python
# CRITICAL #1 — CHECK 'ambiguous' BEFORE `kind != "nvim"`. The existing guard returns None for every
# other kind; a branch added below it is dead code. First statement after `surface = focus.resolve()`.

# CRITICAL #2 — THE HINT IS FOUND BY SUBSTRING. main() does `next((h for key, h in _HOTKEY_HINTS.items()
# if key in reply), "")` in dict order. The key "ambiguous focus" MUST appear verbatim in BOTH messages,
# and none of the existing keys ("unsupported_mode", "no voice-typing client registered",
# "did not answer") may appear in them. Verified: no collision.

# CRITICAL #3 — NEVER None FOR AN AMBIGUOUS SURFACE. None means "no nvim focused -> run toggle".
# Return the error string; main's `startswith(("error", "refused"))` branch then exits 1.

# CRITICAL #4 — THE STDOUT LABEL. main prints `voice-typing: nvim: {reply}` today for EVERY hotkey-leg
# message, including router-side errors. Apply the 1-line rule (label "" for a reply starting with
# "error: ") so the tmux refusal is not announced as nvim's. The baseline tests pin only "nvim: start" /
# "nvim: stop" and bare substrings of the router errors — all stay green.

# CRITICAL #5 — FIXED, TEXT-FREE MESSAGES. No pid, pane id, window title or recognized text in the
# error, the hint, or the notification (the repo's no-echo discipline). `detail` is a code, never a
# sentence to forward to the user.

# GOTCHA #6 — KEEP THE BRANCH INSIDE THE EXISTING try/except. A router crash must still degrade to
# toggle (pinned by test_router_crash_degrades_to_toggle :94-:105). The branch itself is a dict
# .get() — it cannot raise.

# GOTCHA #7 — 'nvim-unreachable' IS NOT YOURS. focus.py mentions it in docstrings only; T4.S1 adds the
# kind and T4.S2 adds its refusal in this same function. Do not add a stub for it.

# GOTCHA #8 — FULL PATHS + two timeouts: `timeout 120 .venv/bin/python -m pytest
# tests/test_voicectl_hotkey.py -q` (bash-tool 180). pytest only (no ruff/mypy). Never bare
# python/pytest/uv. The suite is hermetic (no socket, no nvim, no tmux, no compositor).

# GOTCHA #9 — PIPELINE CHECKS: none are configured (no .prd/checks.json). The item's required gate is
# the pytest command above; the orchestrator may run it after you exit. Never promise it is skipped.
```

## Implementation Blueprint

### Data models and structure

No schema/config change. One dict of two fixed strings (`_AMBIGUOUS_FOCUS: dict[str, str]`), one default
string, one `_HOTKEY_HINTS` entry, one local (`label`) in `main`.

### Implementation Tasks (ordered by dependencies — TDD)

```yaml
Task 0: PREREQUISITE GATE — S1 has landed
  - RUN: grep -c 'detail="tmux"\|detail="nvim"' voice_typing/focus.py ; grep -c 'detail: str | None = None' voice_typing/focus.py
  - EXPECT: first ≥ 2, second ≥ 1. Else STOP and report "P1.M1.T3.S1 not landed" (do not author focus.py).

Task 1: WRITE THE FAILING TESTS FIRST — APPEND at END of tests/test_voicectl_hotkey.py (verbatim), and add
        ONE sentence to the module docstring after "it is an error, exit 1.": "An AMBIGUOUS target (two
        tmux clients or two nvims under ONE terminal window) is refused the same way — never a guessed
        editor, never the generic toggle."
  - CONTENT:
    # === BUG-003 / P1.M1.T3.S3: an ambiguous focus target is refused — never a guessed editor, never toggle ===


    @pytest.mark.parametrize("surface, code", [
        (focus.Surface("ambiguous", WINDOW, None, None, detail="tmux"), "tmux"),
        (focus.Surface("ambiguous", WINDOW, None, None, detail="nvim"), "nvim"),
    ])
    def test_ambiguous_focus_is_refused_not_toggled(monkeypatch, capsys, surface, code):
        sent, calls, notes = _wired(monkeypatch, surface)
        assert ctl.main(["hotkey"]) == 1
        assert sent == [] and calls == []                      # no toggle over the socket, no nvim was asked
        assert capsys.readouterr().out == f"voice-typing: {ctl._AMBIGUOUS_FOCUS[code]}\n"
        assert notes == [("voice-typing: " + ctl._AMBIGUOUS_FOCUS[code].removeprefix("error: "),
                          ctl._HOTKEY_HINTS["ambiguous focus"], "critical")]


    def test_ambiguous_focus_messages_are_fixed_text_free_and_hintable():
        assert ctl._AMBIGUOUS_FOCUS == {
            "tmux": "error: ambiguous focus: several tmux clients share this window; "
                    "focus exactly one (its own window) or use plain toggle",
            "nvim": "error: ambiguous focus: several nvim processes share this window; "
                    "focus exactly one (its own window) or use plain toggle only in Insert mode",
        }
        for msg in (*ctl._AMBIGUOUS_FOCUS.values(), ctl._AMBIGUOUS_FOCUS_DEFAULT):
            assert msg.startswith("error: ") and "ambiguous focus" in msg   # main()'s two substring rules
            assert not any(ch in msg for ch in "%$")                       # no pane id / pid formatting
        assert "ambiguous focus" in ctl._HOTKEY_HINTS


    def test_ambiguous_focus_with_unknown_detail_still_refuses(monkeypatch, capsys):
        sent, calls, notes = _wired(monkeypatch, focus.Surface("ambiguous", WINDOW, None, None, detail=None))
        assert ctl.main(["hotkey"]) == 1 and sent == [] and calls == []
        assert f"voice-typing: {ctl._AMBIGUOUS_FOCUS_DEFAULT}\n" == capsys.readouterr().out
        assert notes[0][1] == ctl._HOTKEY_HINTS["ambiguous focus"] and notes[0][2] == "critical"


    def test_router_refusals_are_not_labelled_as_nvim_replies(monkeypatch, capsys):
        """nvim's own reply keeps the 'nvim:' label; an 'error:' produced by the router is not nvim's doing."""
        _wired(monkeypatch, focus.Surface("nvim", WINDOW, FRONT, ENTRY))
        assert ctl.main(["hotkey"]) == 0 and "voice-typing: nvim: start\n" in capsys.readouterr().out
        _wired(monkeypatch, focus.Surface("nvim", WINDOW, FRONT, ENTRY), reply=None)
        assert ctl.main(["hotkey"]) == 1 and "nvim:" not in capsys.readouterr().out   # "did not answer": router-side
  - RUN — EXPECT 5 RED (AttributeError: ctl has no _AMBIGUOUS_FOCUS / exit 0 + toggle) / 10 GREEN:
        timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q

Task 2: EDIT voice_typing/ctl.py (three disjoint edits — exact anchors)
  - (2a) _HOTKEY_HINTS: APPEND a fourth entry after the "did not answer" line:
        "ambiguous focus": (
            "Splits or tabs: two tmux clients or two nvim editors share ONE terminal window, so the "
            "key cannot tell which one you mean. Give each its own window. (Plain toggle types into "
            "the focused split — in nvim, only safe from Insert mode.)"
        ),
    }
    and ADD right AFTER the dict:
    # BUG-003 / P1.M1.T3.S3: focus.resolve() -> Surface(kind="ambiguous", detail="tmux"|"nvim") — two or
    # more tmux clients / nvim processes under ONE window pid (splits/tabs). The hotkey REFUSES with one
    # fixed text-free message per detail code; never a guessed editor, never the generic toggle. The
    # hint above is found by main() as a SUBSTRING of the message ("ambiguous focus").
    _AMBIGUOUS_FOCUS: dict = {
        "tmux": "error: ambiguous focus: several tmux clients share this window; "
                "focus exactly one (its own window) or use plain toggle",
        "nvim": "error: ambiguous focus: several nvim processes share this window; "
                "focus exactly one (its own window) or use plain toggle only in Insert mode",
    }
    _AMBIGUOUS_FOCUS_DEFAULT = ("error: ambiguous focus: several targets share this window; "
                                "focus exactly one (its own window)")
  - (2b) _hotkey_nvim: docstring — after the paragraph "An nvim that IS focused but unreachable …
        the reply is an error string instead." INSERT:
        An AMBIGUOUS target (two or more tmux clients, or nvim processes, under ONE window pid —
        splits/tabs of one terminal: BUG-003) is REFUSED the same way: a fixed text-free error
        string (_AMBIGUOUS_FOCUS, by the surface's detail code). The key never guesses an editor
        and never degrades to the generic toggle; the caller exits 1.
        BODY — make the FIRST statement after `surface = focus.resolve()`:
        if surface.kind == "ambiguous":  # BUG-003: refuse, never guess (checked BEFORE the generic fall-through)
            return _AMBIGUOUS_FOCUS.get(surface.detail or "", _AMBIGUOUS_FOCUS_DEFAULT)
        Leave the `if surface.kind != "nvim":` guard, the nvim_call and the except block byte-identical.
  - (2c) main, hotkey branch — REPLACE `print(f"voice-typing: nvim: {reply}")` with:
        # nvim's own reply is labelled "nvim:"; an "error:" is the router's own refusal
        # (ambiguous target, no client, no answer) and is not nvim's doing.
        label = "" if reply.startswith("error: ") else "nvim: "
        print(f"voice-typing: {label}{reply}")
    and extend the branch comment ("No nvim focused → this is exactly `toggle`") with: "An AMBIGUOUS
    target (BUG-003: two tmux clients or two nvims under ONE window pid) is an error, exit 1 — the key
    never guesses an editor."
  - DO NOT: edit focus.py / typing_backends.py / README; add a 'nvim-unreachable' branch; change the
    hint lookup, the notification urgency, or any existing message; return None for 'ambiguous'.

Task 3: VERIFY — `timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q` → 15 passed.
  If committing: "P1.M1.T3.S3: BUG-003 — voicectl hotkey refuses an ambiguous focus target (two tmux
  clients / two nvims under one window pid) with a fixed error + hint, exit 1; never a blind toggle".
```

### Implementation Patterns & Key Details

```python
# PATTERN 1 — refuse first, by detail CODE, with a fixed message (CRITICAL #1/#3/#5):
surface = focus.resolve()
if surface.kind == "ambiguous":
    return _AMBIGUOUS_FOCUS.get(surface.detail or "", _AMBIGUOUS_FOCUS_DEFAULT)
if surface.kind != "nvim":            # the pre-existing generic fall-through stays BELOW

# PATTERN 2 — main's existing error branch does the rest (no new control flow):
label = "" if reply.startswith("error: ") else "nvim: "
print(f"voice-typing: {label}{reply}")
if reply.startswith(("error", "refused")):
    hint = next((h for key, h in _HOTKEY_HINTS.items() if key in reply), "")   # "ambiguous focus" in both messages
    _notify("voice-typing: " + reply.removeprefix("error: ").removeprefix("refused: "), hint, urgency="critical")
    return 1

# PATTERN 3 — the test seam: _wired() replaces focus.resolve / focus.nvim_call / both socket transports /
# _notify; assertions are on the recorders (sent, calls, notes) and EXACT stdout — no real socket or nvim.
```

### Integration Points

```yaml
UPSTREAM CONSUMED — P1.M1.T3.S1 (landed): focus.Surface(kind="ambiguous", detail="tmux"|"nvim") from resolve().
DOWNSTREAM:
  - P1.M1.T4.S2 (refuse a socket-less nvim): adds its `kind == "nvim-unreachable"` branch at the SAME
    spot (first checks after focus.resolve()) and a `_HOTKEY_HINTS` entry whose key is a substring of its
    message; its "error: " string prints unlabelled under the label rule. This task is the refusal pattern.
  - P1.M1.T6.S1 (router docs): documents the refusal. Shipped text: stdout `voice-typing: error: ambiguous
    focus: …`; notification summary `voice-typing: ambiguous focus: …` + the hint body.
PARALLEL — P1.M1.T3.S2 (TmuxBackend keystroke fallback): typing_backends.py only. DISJOINT files.
UNCHANGED: focus.py, typing_backends.py, daemon.py, README.md, every other ctl command and exit code
  (usage-error exit codes are P1.M2.T2.S1's), hotkey.lua (P1.M1.T5.S1's).
```

## Validation Loop

> Full paths; two timeouts (inner `timeout 120`, bash-tool 180). pytest only (no ruff/mypy configured).
> No pipeline checks are configured (no `.prd/checks.json`): the pytest gate below is the item's required
> gate — the orchestrator may run it after you exit. Hermetic: no socket, nvim, tmux or compositor.

### Level 1: The edits landed

```bash
cd /home/dustin/projects/voice-typing
grep -nE '_AMBIGUOUS_FOCUS|"ambiguous focus"|label = "" if reply.startswith' voice_typing/ctl.py   # the dict, the default, the hint, the branch, the label
.venv/bin/python -m py_compile voice_typing/ctl.py tests/test_voicectl_hotkey.py && echo "L1 PASS: compiles"
.venv/bin/python - <<'PY'
from voice_typing import ctl
assert set(ctl._AMBIGUOUS_FOCUS) == {"tmux", "nvim"} and "ambiguous focus" in ctl._HOTKEY_HINTS
assert all(m.startswith("error: ") and "ambiguous focus" in m for m in (*ctl._AMBIGUOUS_FOCUS.values(), ctl._AMBIGUOUS_FOCUS_DEFAULT))
print("L1 PASS: refusal constants exported")
PY
```

### Level 2: The suite (new cases + the unmodified baseline)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q 2>&1 | tail -3      # Expected: 15 passed
git diff tests/test_voicectl_hotkey.py | grep -E '^-' | grep -vE '^---' || echo "L2 PASS: no deleted lines in the test file"
git diff voice_typing/ctl.py | grep -E '^-' | grep -vE '^---'   # Expected: ONLY the replaced `print(f"voice-typing: nvim: {reply}")` line
```

### Level 3: The behavioral proof (hermetic inline — the refusal, the no-toggle guarantee, the label)

```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python - <<'PY'
from voice_typing import ctl, focus
sent, notes = [], []
ctl._send_command_with_loading_hint = lambda path, cmd, extra=None: sent.append(cmd) or {"ok": True}
ctl.send_command = lambda *a, **k: (_ for _ in ()).throw(AssertionError("non-arm transport"))
ctl._notify = lambda s, b="", **kw: notes.append((s, kw.get("urgency")))
for code in ("tmux", "nvim", None):
    focus.resolve = lambda code=code: focus.Surface("ambiguous", {"pid": 1, "class": "x"}, None, None, detail=code)
    assert ctl.main(["hotkey"]) == 1 and sent == []                       # refused, never toggled
    assert notes[-1][1] == "critical" and notes[-1][0].startswith("voice-typing: ambiguous focus:")
assert "Insert mode" in ctl._AMBIGUOUS_FOCUS["nvim"] and "Insert mode" not in ctl._AMBIGUOUS_FOCUS["tmux"]
print("L3 PASS: ambiguous (tmux | nvim | unknown) -> exit 1, no socket traffic, critical notification")
PY
```

### Level 4: Scope guards

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only    # == voice_typing/ctl.py + tests/test_voicectl_hotkey.py
git diff --exit-code -- voice_typing/focus.py README.md voice_typing/daemon.py integrations \
  && echo "L4 PASS: focus.py/README/daemon/adapters untouched" || echo "L4 NOTE: another task's edit — verify none are yours"
grep -c 'nvim-unreachable' voice_typing/ctl.py     # 0 — T4.S1/S2 own that kind
grep -c 'toggle' voice_typing/ctl.py >/dev/null; grep -n 'cmd = "toggle"' voice_typing/ctl.py   # still exactly one fall-through, after the refusal returns
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: `_AMBIGUOUS_FOCUS` (2 keys), `_AMBIGUOUS_FOCUS_DEFAULT`, hint key, branch and label rule present; compiles.
- [ ] L2: 15 passed; no deleted lines in the test file; the only deleted ctl.py line is the old print.
- [ ] L3: inline proof — tmux / nvim / unknown detail → exit 1, zero socket traffic, critical notification.
- [ ] L4: diff == 2 files; no `nvim-unreachable` handling added; focus.py/README/daemon untouched.

### Feature Validation
- [ ] Ambiguous (both detail codes) → exit 1; `sent == []`, `calls == []`; exact stdout; notification = (summary, hint, "critical").
- [ ] Messages fixed, text-free, start with `error: `, contain the hint key; nvim variant qualifies "plain toggle".
- [ ] Never `None` for an ambiguous surface; the branch precedes the generic fall-through; a router crash still degrades to toggle.
- [ ] Baseline behavior unchanged: no-nvim → toggle; registered nvim → `nvim: start/stop`, socket closed; unreachable/refused/no-client → exit 1.

### Code Quality / Scope Validation
- [ ] Only `ctl.py` + its test file; no new dependency, command, flag, or socket traffic.
- [ ] Reuses `_wired` recorder pattern; no real socket/nvim/tmux in tests; existing tests unmodified.
- [ ] The refusal pattern is ready for T4.S2 (branch site + hint-by-substring + label rule).

### Documentation & Deployment
- [ ] Mode A: `_hotkey_nvim` docstring and the hotkey comment state the ambiguity rule; test module docstring updated.
- [ ] DOCS: none in README (T6.S1 owns the router section); the shipped stdout/notification texts are quoted in Integration Points for it.

---

## Anti-Patterns to Avoid

- ❌ Don't return `None` for an `ambiguous` surface — that IS the blind toggle (CRITICAL #3).
- ❌ Don't add the branch below `if surface.kind != "nvim"` — dead code (CRITICAL #1).
- ❌ Don't word the hint key so it isn't a substring of the message, or let an existing key match first (CRITICAL #2).
- ❌ Don't forward `surface.detail` or any pid/pane id to the user — fixed text-free messages only (CRITICAL #5).
- ❌ Don't leave the tmux refusal labelled `nvim:` on stdout (CRITICAL #4) — and don't change the `nvim: start/stop` label.
- ❌ Don't handle `nvim-unreachable` (T4.S1/T4.S2), edit focus.py/typing_backends.py/README, or touch usage-error exit codes (P1.M2.T2.S1).
- ❌ Don't modify an existing test, run pytest without both timeouts, or invent ruff/mypy gates.

---

## Confidence Score

**9.5/10** for one-pass implementation success. The change is small, every line is given verbatim, and
the gate was run at baseline (10 passed) so "15 passed" is a precise target. The two non-obvious points
— the hint-by-substring lookup (key must be inside the message and must not collide with existing keys)
and the misleading `nvim:` stdout label on a router-side refusal — are both pinned by explicit tests.
The −0.5 is the inherent chance a reviewer drops the label rule as "cosmetic" (its test catches that)
and the parallel S2 landing (disjoint files; no merge risk).

# PRP — P1.M1.T4.S1: focus.py — detect a socket-less nvim under the focused window (`'nvim-unreachable'`)

## Goal

**Feature Goal**: Fix **BUG-007** (Minor, round 003) at its root — in `voice_typing/focus.py`'s
`resolve()`. The nvim leg of the focus router discovers Neovim ONLY via published RPC sockets
(`nvim_servers()` :357-388 lists `$XDG_RUNTIME_DIR/voice-typing/nvim/<pid>.sock`). An nvim running
WITHOUT the plugin — a bare terminal, a GUI, a wrapper/appimage, XDG unset, or simply opened before
the install — publishes nothing, so `resolve()` falls through to `Surface("generic")` and
`voicectl hotkey` blind-toggles keystrokes into it. README.md:249-251 promises the opposite
("a focused nvim that cannot answer is an error, never a blind keystroke toggle"), and the PRD's
rationale is stark: words typed in Normal mode are commands (the mass-deletion class). The fix
(`architecture/focus_router.md` Decision 4): in the bare-terminal/GUI leg, when the by-server leg
finds NO server but **exactly one** nvim process descends from the focused window pid (via the
BUG-003 helper `nvim_processes`, by comm — not by socket), return a NEW surface kind
**`Surface("nvim-unreachable", window, None, None, detail="no socket")`**; only when NO nvim
descends → `'generic'`. The `>1` case stays `'ambiguous'` (BUG-003, precedence unchanged). The
sibling **P1.M1.T4.S2** makes `ctl._hotkey_nvim` refuse on this kind with a hint; this task lands
the detection only. Pure `focus.py` edit + patched-helper tests — no /proc scan, no nvim, no desktop.

**Deliverable** (1 source file edited, 1 test file appended; no new files):
1. `voice_typing/focus.py` — in `resolve()`'s bare-terminal/GUI leg: capture `nvim_processes(...)`
   ONCE into `procs`, keep the `>1 → ambiguous` check, keep the by-server leg byte-identical, then
   add `if procs: return Surface("nvim-unreachable", window, None, None, detail="no socket")`
   BEFORE the generic fall-through. Plus three docstring/comment touch-ups (resolve docstring;
   `Surface.kind` comment; `Surface` class docstring — one sentence on `'nvim-unreachable'` + the
   `'no socket'` detail code). Nothing else in the file changes.
2. `tests/test_focus.py` — APPEND one test, `test_resolve_socket_less_nvim_is_unreachable_not_generic`,
   with all helpers patched (`focused_window`, `tmux_clients`, `in_foreground`, `is_descendant`,
   `nvim_processes`); 4 steps (unreachable / server-wins / generic / ambiguous-precedence).

**Success Definition**:
- (a) `resolve(window=W, servers=[])` with `nvim_processes → [777]` → `kind == "nvim-unreachable"`,
  `detail == "no socket"`, `tmux is None`, `nvim is None`, `window is W`.
- (b) With `nvim_processes → [777]` AND a server whose pid is a descendant → `kind == "nvim"`,
  `nvim` is that entry (the by-server leg still wins).
- (c) With `nvim_processes → []` → `kind == "generic"` (a plain shell — unchanged).
- (d) With `nvim_processes → [11, 22]` → `kind == "ambiguous"`, `detail == "nvim"` (BUG-003 precedence kept).
- (e) The tmux leg (`front is not None`) is byte-identical: pane-tty match → `'nvim'`, else `'tmux'`.
- (f) `Surface` dataclass signature unchanged (`detail: str | None = None` last + defaulted); every
  existing 4-arg constructor still valid; `nvim_servers()`, `nvim_processes()`, `descendants()`,
  `is_descendant()`, `in_foreground()`, `tmux_focus()` unchanged.
- (g) `timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q` → **30 passed** (29 baseline +
  1 new); `tests/test_voicectl_hotkey.py` still green (ctl ignores unknown kinds today; T4.S2 adds the branch).
- (h) `git diff --name-only` == `{voice_typing/focus.py, tests/test_focus.py}`.

> **VERIFIED (this PRP's research):** `resolve()` at :418-446 read this round; the fall-through to
> `Surface("generic")` at :446 is the defect; `nvim_processes()`'s docstring (:391-395) ALREADY
> says "T4.S1 uses ==1 with no socket for 'nvim-unreachable'"; `Surface.kind`'s comment (:411)
> already anticipates the kind. Baseline `tests/test_focus.py` = **29 passed in 0.37s**. The
> existing resolve tests patch `nvim_processes → []` / `→ [11, 22]`, so they stay green.

## User Persona

**Target User**: the Neovim user who has NOT installed the plugin (or opened nvim before installing
it, or runs it via a wrapper/appimage, or in a GUI), and who has bound `voicectl hotkey`.
**Use Case / Journey**: user focuses a plain nvim in a bare terminal and presses the dictation key.
Today: `resolve()` → `'generic'` → `_hotkey_nvim` returns `None` → ctl falls back to `toggle` → the
daemon arms and types keystrokes into nvim; in Normal mode those keystrokes execute as edits. After
this task: `resolve()` → `'nvim-unreachable'` (the editor IS focused but CANNOT answer) — and once
T4.S2 lands, `voicectl hotkey` refuses with an actionable "no client socket" hint instead of toggling.
**Pain Points Addressed**: the exact blind-keystroke mass-deletion class README promises cannot happen.

## Why

- **README.md:249-251 is the public contract** ("a focused nvim that cannot answer is an error,
  never a blind keystroke toggle") and the bug report (h2.3 BUG-007) reproduces its violation by
  code path: `focus.resolve(window={'pid': 1, 'class': 'Alacritty'}, fronts=[], servers=[])` →
  `Surface('generic')` when an nvim is in fact focused.
- **The router already has the right primitive.** T3.S1 (complete) added `descendants()` +
  `nvim_processes()` (by comm, dead-pid-safe) and the `'ambiguous'` kind for `>1`. The socket-less
  single-nvim case is the one remaining fall-through — the helper's docstring literally reserves it
  for this task. No new /proc machinery is needed; one `if` after the server leg.
- **Ordering preserves every existing decision.** `>1` → ambiguous BEFORE anything (BUG-003); a
  published server still wins (the editor CAN answer); only the exact-`==1`-no-socket case is new;
  `0` → generic. The tmux leg (:428-436) is untouched (inside tmux the pane pty identifies nvim;
  T3.S3's ctl ambiguity guard + the `pane_current_command` check cover that branch).
- **Text-free, fixed codes** (`"nvim-unreachable"`, `"no socket"`) so the sibling T4.S2 can key its
  `_HOTKEY_HINTS` on them and the README (T6.S1) can describe one rule — and so nothing derived from
  /proc (a pid, a comm string) ever reaches an error surface.
- **Scope discipline.** T4.S1 owns ONLY `focus.py`'s resolve leg + its test. It does NOT touch
  `ctl.py` (T3.S3 parallel / T4.S2 sibling), `typing_backends.py`, `hotkey.lua` (T5.S1), or the
  READMEs (T6.S1). No config, no wire, no daemon.

## What

Add the `nvim-unreachable` branch to `resolve()`'s bare-terminal/GUI leg + 3 docstring touch-ups;
append one 4-step test. Nothing else.

### Success Criteria

- [ ] `resolve()` returns `Surface("nvim-unreachable", window, None, None, detail="no socket")` iff exactly one nvim process descends from `window["pid"]` AND no published server matches.
- [ ] `>1` nvim processes → `'ambiguous'`/`'nvim'` still takes precedence over everything.
- [ ] A matching published server → `'nvim'` still wins over the unreachable check.
- [ ] `0` nvim processes → `'generic'` (unchanged); tmux leg byte-identical.
- [ ] `Surface` signature unchanged; docstrings mention `'nvim-unreachable'` + `'no socket'`.
- [ ] New test green (RED before the edit on step 1); all 29 existing tests unchanged-green; `test_voicectl_hotkey.py` green.
- [ ] `git diff --name-only` == the 2 files.

## All Needed Context

### Context Completeness Check

_Pass._ The full `resolve()` body is quoted with line numbers (:418-446), the defect is reproduced
hermetically, the verbatim replacement block is given, the ordering argument is worked out for
every `procs`/`cands` combination, the helper docstrings that already reserve this behavior are
cited, the exact test (all helpers patched, 4 steps, RED→GREEN expectations) is written against the
file's existing conventions (:156, :508), the baseline count (29) is recorded, and the parallel
T3.S3 / sibling T4.S2 / later T6.S1 boundaries are disjoint. No /proc scan, no nvim, no desktop.

### Documentation & References

```yaml
# MUST READ — the quoted code, the fix block, the ordering argument, the test (this task's research)
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T4S1/research/focus_nvim_unreachable.md
  why: "§1 quotes resolve() :418-446 + the three helper facts (nvim_processes by comm, Surface's
        defaulted detail, descendants reads /PROC_ROOT so tests must patch). §2 is the hermetic
        repro. §3 is the verbatim replacement + the 3 docstring touch-ups + the per-case ordering
        argument. §4 is the 4-step test with RED→GREEN. §5 boundaries (T3.S3 disjoint; T4.S2 consumes
        the EXACT strings). §6 verify."
  critical: "§3's ordering: capture `procs` ONCE (the ambiguous check and the new check share one
            /proc sweep — do NOT call nvim_processes twice); the unreachable branch goes AFTER the
            server leg so a published server always wins; `>1` stays before both. The strings
            'nvim-unreachable' and 'no socket' are a contract with T4.S2 — copy them exactly."

# THE FILE TO EDIT — voice_typing/focus.py
- file: voice_typing/focus.py
  why: "resolve() :418-446 (the tmux leg :428-436; the bare-terminal/GUI leg :437-445 is the edit
        site; :446 is the fall-through defect). nvim_processes() :391-403 (by comm; docstring reserves ==1-no-socket
        for this task). Surface :406-415 (kind comment :411 already lists 'nvim-unreachable' as
        pending; detail LAST + defaulted). descendants() :139 reads PROC_ROOT — hence patched in tests."
  pattern: "Match the file's comment voice: one-line rationale citing the BUG id, fixed text-free
            detail CODES ('tmux' | 'nvim' | now 'no socket'). Surface construction is positional:
            Surface(kind, window, tmux, nvim, detail=...)."
  gotcha: "Do NOT touch the tmux leg (:428-436), nvim_servers(), nvim_processes(), descendants(),
           is_descendant(), in_foreground(), tmux_focus(), nvim_call(), or the seed helpers. Do NOT
           change the Surface dataclass fields/order. Do NOT add a registry file or any new I/O."

# THE TEST FILE — tests/test_focus.py
- file: tests/test_focus.py
  why: "522 lines, 29 tests (baseline). Imports `from voice_typing import focus` (:27). The resolve
        tests (:156 ordering; :508 ambiguous) patch focused_window / tmux_clients / _ppid /
        nvim_processes / in_foreground via monkeypatch.setattr(focus, ...) — the pattern to mirror.
        :166 'no real-/proc sweep in a unit test' is the rule. File ends at :522 (end of
        test_resolve_refuses_ambiguous_targets) — APPEND after it."
  pattern: "monkeypatch.setattr(focus, '<helper>', lambda ...: ...); call focus.resolve(servers=[...]);
            assert on the (kind, detail, tmux, nvim) tuple. Use literal string compares."
  critical: "Patch is_descendant too (step 1) so `cands` is provably empty even if the real /proc
             happens to hold pid 777 — hermetic by construction. Step (4) pins that ambiguous
             precedence survives."

# THE SPEC + PARALLEL
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/focus_router.md
  why: "Decision 4 (:60-62): 'Surface(kind=\"nvim-unreachable\", ...) when exactly one nvim
        descendant publishes no socket. Surface gains detail: str | None = None (default keeps
        existing constructors valid)' and '4. BUG-007 fix — ctl._hotkey_nvim handles
        kind == \"nvim-unreachable\" and kind == \"ambiguous\" with fixed error' (the ctl half is
        T4.S2 / T3.S3)."
  critical: "This task is the focus.py half of Decision 4 ONLY."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T3S3/PRP.md
  why: "PARALLEL (implementing): owns voice_typing/ctl.py + tests/test_voicectl_hotkey.py. Its PRP
        states focus.py is 'read-only' for it and \"'nvim-unreachable' IS NOT YOURS … T4.S1 adds
        the branch\". DISJOINT files — no merge conflict; T3.S3 greps focus.py for the T3.S1
        `detail=` lines (unchanged by this task)."
  critical: "Do NOT edit ctl.py or test_voicectl_hotkey.py."
- file: README.md
  why: ":249-251 — the public promise this task makes implementable ('a focused nvim that cannot
        answer is an error, never a blind keystroke toggle'). DOCS: none in this task; T6.S1 aligns
        the router prose after T4.S2 lands."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/focus.py       # resolve() :418-446 — bare-terminal leg (:437-445) falls through to 'generic' (:446) even when an nvim descends.   ← EDIT
tests/test_focus.py         # 29 tests (baseline); resolve tests :156 / :508 patch nvim_processes; EOF :522.                           ← APPEND 1 test
# Parallel T3.S3: voice_typing/ctl.py + tests/test_voicectl_hotkey.py — DISJOINT. Sibling T4.S2 (later): ctl consumes 'nvim-unreachable'.
```

### Desired Codebase tree with files to be changed

```bash
voice_typing/focus.py       # EDIT: resolve() bare-terminal leg (procs captured once + the 'nvim-unreachable' branch) + 3 docstrings.
tests/test_focus.py         # APPEND: test_resolve_socket_less_nvim_is_unreachable_not_generic (4 steps).
# (no new files; no other files)
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — TDD: APPEND THE TEST FIRST, RUN, CONFIRM RED on step (1): today resolve() returns
# ('generic', None, None, None) for one socket-less nvim → the tuple assert fails. Steps (2)-(4)
# pass before AND after (they are the regression guards). Then apply the resolve() edit → 30 passed.

# CRITICAL #2 — CALL nvim_processes ONCE PER RESOLVE. It sweeps <PROC_ROOT> (one pass, up to
# max_procs stat reads). Capture `procs = nvim_processes(window["pid"])` and use it for BOTH the
# `>1` ambiguous check and the new `if procs:` check. Calling it twice doubles the /proc work on the
# hotkey path (latency-sensitive: the hotkey fires on every key press).

# CRITICAL #3 — ORDER: ambiguous (>1) → by-server leg → nvim-unreachable (==1, no server) → generic (0).
# The unreachable branch MUST sit AFTER the server leg (a published socket means the editor CAN
# answer — 'nvim' wins) and BEFORE the generic return. Putting it before the server leg would
# misreport a reachable nvim as unreachable whenever exactly one nvim runs (the common case!).

# CRITICAL #4 — THE STRINGS ARE A CONTRACT. kind == "nvim-unreachable" and detail == "no socket"
# are fixed, text-free CODES that the sibling T4.S2 keys its ctl branch + _HOTKEY_HINTS on and
# T6.S1 documents. Copy them exactly (lowercase, hyphen, single space). Never put a pid/comm/path
# in `detail`.

# CRITICAL #5 — THE TMUX LEG IS NOT YOURS. When front is not None (:428-436) the pane pty identifies
# nvim; a socket-less nvim inside tmux resolves 'tmux' and T3.S3's ctl guard handles that branch.
# Do NOT add an unreachable check there — it would misfire for every shell pane whose command
# happens to be an editor wrapper.

# GOTCHA #6 — PATCH EVERY /proc-READING HELPER IN THE TEST. resolve() touches focused_window,
# tmux_clients (via tmux_focus), nvim_processes, is_descendant, in_foreground — all read /proc or
# the compositor. Patch all five (the existing :156 test patches four; add is_descendant so `cands`
# is provably empty for step (1)). A real /proc sweep in a unit test is forbidden (:166's rule).

# GOTCHA #7 — EXISTING TESTS STAY GREEN BY CONSTRUCTION: :176 asserts resolve(servers=[]) == 'generic'
# WITH nvim_processes patched to [] → still generic (0 nvims). :519 patches [11, 22] → still ambiguous.
# Do NOT edit either test; if one goes red, the ordering (Critical #3) is wrong.

# GOTCHA #8 — FULL PATHS + TIMEOUTS (AGENTS.md Rule 1): `.venv/bin/python -m pytest` (zsh aliases
# shadow python3/pip), wrapped in `timeout 120` + a bash-tool timeout of 180. pytest only — no
# ruff/mypy. No nvim, no compositor, no daemon: the test is pure monkeypatched Python.

# GOTCHA #9 — DO NOT edit ctl.py / test_voicectl_hotkey.py (T3.S3, parallel), typing_backends.py,
# daemon.py, hotkey.lua, README.md, integrations/*, PRD.md, tasks.json, prd_snapshot.md, .gitignore.
```

## Implementation Blueprint

### Data models and structure

None new. `Surface` keeps its 5 fields (`kind, window, tmux, nvim, detail=None`); the new kind is a
new VALUE of the existing `kind: str`, and `"no socket"` a new VALUE of the existing `detail` code
field. No dataclass change.

### Implementation Tasks (ordered by dependencies — TDD: test FIRST, then the fix)

```yaml
Task 1: APPEND the failing test FIRST (TDD red) — tests/test_focus.py
  - PLACE: after test_resolve_refuses_ambiguous_targets (EOF :522).
  - ADD (verbatim):
        def test_resolve_socket_less_nvim_is_unreachable_not_generic(monkeypatch):
            """BUG-007: an nvim that descends from the focused window but published NO socket (no
            plugin / pre-install / XDG unset / wrapper) is 'nvim-unreachable' — never 'generic' (which
            ctl would blind-toggle into). Only a window with NO nvim descendant is 'generic'."""
            w = {"pid": 4009566, "class": "Alacritty"}
            monkeypatch.setattr(focus, "focused_window", lambda: w)
            monkeypatch.setattr(focus, "tmux_clients", lambda: [])            # bare terminal / GUI
            monkeypatch.setattr(focus, "in_foreground", lambda pid: False)
            monkeypatch.setattr(focus, "is_descendant", lambda pid, anc: False)
            # (1) exactly one nvim process, no server -> unreachable, text-free detail code
            monkeypatch.setattr(focus, "nvim_processes", lambda pid: [777])
            s = focus.resolve(servers=[])
            assert (s.kind, s.detail, s.tmux, s.nvim) == ("nvim-unreachable", "no socket", None, None)
            assert s.window is w
            # (2) one nvim process WITH a published server -> still 'nvim' (the server leg wins)
            core = {"pid": 777, "tty": "/dev/pts/7", "server": "x"}
            monkeypatch.setattr(focus, "is_descendant", lambda pid, anc: pid == 777)
            s = focus.resolve(servers=[core])
            assert (s.kind, s.nvim) == ("nvim", core)
            # (3) no nvim process at all -> 'generic' (a plain shell)
            monkeypatch.setattr(focus, "nvim_processes", lambda pid: [])
            assert focus.resolve(servers=[]).kind == "generic"
            # (4) >1 nvim process -> 'ambiguous' still wins over everything (BUG-003 precedence kept)
            monkeypatch.setattr(focus, "nvim_processes", lambda pid: [11, 22])
            s = focus.resolve(servers=[])
            assert (s.kind, s.detail) == ("ambiguous", "nvim")
  - RUN (confirm RED):
      cd /home/dustin/projects/voice-typing
      timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q -k socket_less 2>&1 | tail -8
  - EXPECTED: FAIL at step (1): `('generic', None, None, None) != ('nvim-unreachable', 'no socket', None, None)`.
    (Steps 2-4 never run — the first assert raises.) This is the TDD baseline.

Task 2: EDIT voice_typing/focus.py — resolve()'s bare-terminal/GUI leg
  - FIND :437-446 (the `if window:` block at 4-space indent; its body at 8). The OLD/NEW blocks below
    are at the FILE's real indentation (verified this round) — paste them as-is (NO dedent needed):
    OLD:
    if window:  # bare terminal / GUI: an nvim under the focused window pid
        if len(nvim_processes(window["pid"])) > 1:  # two editors under ONE pid: refuse, never pick by pid
            return Surface("ambiguous", window, None, None, detail="nvim")
        cands = [e for e in servers if is_descendant(int(e.get("pid") or 0), window["pid"])]
        for entry in cands:  # a foreground tty owner first (an nvim started on its own tty)
            if in_foreground(int(entry["pid"])):
                return Surface("nvim", window, None, entry)
        if cands:  # else the newest instance (the --embed core of a TUI bridge has no tty)
            return Surface("nvim", window, None, max(cands, key=lambda e: int(e["pid"])))
    return Surface("generic", window, None, None)
    NEW:
    if window:  # bare terminal / GUI: an nvim under the focused window pid
        procs = nvim_processes(window["pid"])  # by comm, not by socket (BUG-003 helper; ONE sweep)
        if len(procs) > 1:  # two editors under ONE pid: refuse, never pick by pid
            return Surface("ambiguous", window, None, None, detail="nvim")
        cands = [e for e in servers if is_descendant(int(e.get("pid") or 0), window["pid"])]
        for entry in cands:  # a foreground tty owner first (an nvim started on its own tty)
            if in_foreground(int(entry["pid"])):
                return Surface("nvim", window, None, entry)
        if cands:  # else the newest instance (the --embed core of a TUI bridge has no tty)
            return Surface("nvim", window, None, max(cands, key=lambda e: int(e["pid"])))
        if procs:  # exactly ONE nvim descends but published NO socket (BUG-007): the editor is
            return Surface(  #  focused and CANNOT answer — never a blind keystroke toggle
                "nvim-unreachable", window, None, None, detail="no socket"
            )
    return Surface("generic", window, None, None)
    INDENTATION IS LOAD-BEARING (verified this round): `if window:` sits at 4 spaces, its body at 8.
    `if procs:` MUST be a SIBLING of `if cands:` (8 spaces) — nesting it under `if cands:` after that
    branch's `return` makes it DEAD CODE (the test stays RED with 'generic'; reproduced by preflight).
  - DO NOT touch the `front is not None` leg (:428-436) or any helper.

Task 3: EDIT voice_typing/focus.py — the three docstring touch-ups (Mode A)
  - resolve() docstring (:420-421): "nvim (native client) > tmux (paste + capture seed) > ambiguous
    (REFUSED: >1 tmux client or >1 nvim process under the focused window pid — BUG-003) >
    nvim-unreachable (REFUSED: exactly one nvim descendant, no published socket — BUG-007) >
    generic (keystrokes)."
  - Surface.kind comment (:411): `"nvim" | "tmux" | "generic" | "ambiguous" | "nvim-unreachable"`.
  - Surface class docstring (:407-409): append one sentence: "'nvim-unreachable': exactly one nvim
    process descends from the focused window pid but published no client socket (BUG-007) — the
    editor is focused and cannot answer; detail 'no socket'."

Task 4: VERIFY — TDD green + consumers + compile
  - RUN:
      cd /home/dustin/projects/voice-typing
      timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q 2>&1 | tail -3
      timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q 2>&1 | tail -3
      .venv/bin/python -m py_compile voice_typing/focus.py && echo compiles
  - EXPECTED: "30 passed" (29 + 1); test_voicectl_hotkey.py unchanged-green (ctl ignores the new
    kind until T4.S2); compiles.

Task 5: VALIDATE — the Validation Loop L1–L4 below. No git commit unless the orchestrator directs it.
  If asked, message: "P1.M1.T4.S1: focus.resolve() now returns Surface('nvim-unreachable',
  detail='no socket') when exactly one nvim descends from the focused window but published no
  socket (BUG-007 root); ambiguous/server/generic precedence unchanged; 30 focus tests green."
```

### Implementation Patterns & Key Details

```python
# PATTERN — ONE sweep, ordered legs, text-free codes (the file's existing voice):
procs = nvim_processes(window["pid"])          # by comm — the only /proc work in this leg
if len(procs) > 1:  return Surface("ambiguous", window, None, None, detail="nvim")   # BUG-003
cands = [e for e in servers if is_descendant(int(e.get("pid") or 0), window["pid"])]
... (by-server leg byte-identical: foreground tty owner, else newest) ...
if procs:  return Surface("nvim-unreachable", window, None, None, detail="no socket")  # BUG-007
return Surface("generic", window, None, None)

# WHY THIS IS THE ROOT FIX (not a ctl patch): the router is the ONE place that knows an nvim is
# focused. Reporting the fact ('unreachable') lets every consumer decide — T4.S2 refuses the hotkey;
# T3.S2's TmuxBackend and any future consumer get the same truth. Patching ctl alone would leave
# resolve() lying ('generic') to everyone else.
```

### Integration Points

```yaml
DELTA ACCEPTANCE (bugfix h2.3 BUG-007; README.md:249-251; focus_router.md Decision 4):
  - The focus router can no longer mistake a focused, socket-less nvim for a plain shell. The
    'nvim-unreachable' kind is the input T4.S2 needs to make `voicectl hotkey` refuse with a hint
    instead of blind-toggling — closing the README promise end-to-end once T4.S2 lands.

CONSUMERS:
  - P1.M1.T4.S2 (sibling, next): ctl._hotkey_nvim branches on kind == "nvim-unreachable" (detail
    "no socket") → fixed error + _HOTKEY_HINTS["no client socket"] + exit 1; never toggle.
  - P1.M1.T3.S3 (parallel): ctl branches on kind == "ambiguous" — disjoint.
  - P1.M1.T6.S1 (later): README router prose — describes the single rule; DOCS none here.

PARALLEL — P1.M1.T3.S3 (implementing): voice_typing/ctl.py + tests/test_voicectl_hotkey.py — DISJOINT.
  (T3.S3's PRP preflight greps focus.py for `detail="tmux"`/`detail="nvim"` and `detail: str | None
  = None` — all preserved by this task.)

NO INTERFACE / CONFIG CHANGES: Surface signature unchanged; no wire, config, daemon, or ctl edits.
```

## Validation Loop

> Full paths (zsh aliases shadow python3/pip); inner `timeout 120` on every pytest/py_compile
> invocation (AGENTS.md Rule 1) + the bash-tool timeout above it (≥ 180). pytest only (no ruff/mypy).
> All tests monkeypatch every /proc- and compositor-reading helper — no nvim, no desktop, no daemon.

### Level 1: The branch is in place (static)

```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python -m py_compile voice_typing/focus.py && echo "L1 PASS: compiles"
echo "--- the new branch + ONE nvim_processes call in resolve + the precedence ---"
grep -nE 'procs = nvim_processes\(window\["pid"\]\)|if len\(procs\) > 1|if procs:|"nvim-unreachable", window, None, None, detail="no socket"' voice_typing/focus.py
echo "--- nvim_processes is called exactly once inside resolve (between 'def resolve' and 'def nvim_call') ---"
sed -n '/^def resolve/,/^def nvim_call/p' voice_typing/focus.py | grep -c 'nvim_processes(' 
# Expected: compiles; 4 grep hits; the count is 1 (Critical #2). The Surface dataclass line
# `detail: str | None = None` still present (T3.S3's preflight depends on it).
```

### Level 2: TDD red→green + the focus suite + the consumer suite

```bash
cd /home/dustin/projects/voice-typing
PY=.venv/bin/python
echo "--- the new test (GREEN after Task 2; RED per Task 1 before) ---"
timeout 120 "$PY" -m pytest tests/test_focus.py -q -k socket_less 2>&1 | tail -2
echo "--- the whole focus suite (baseline 29 → 30) ---"
timeout 120 "$PY" -m pytest tests/test_focus.py -q 2>&1 | tail -2
echo "--- the hotkey consumer (unchanged today; must not regress) ---"
timeout 120 "$PY" -m pytest tests/test_voicectl_hotkey.py -q 2>&1 | tail -2
# Expected: 1 passed / 30 passed / the hotkey suite's existing count, 0 failed.
```

### Level 3: The three-way truth, empirically (hermetic, patched)

```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python - <<'PY'
from voice_typing import focus
w = {"pid": 4009566, "class": "Alacritty"}
focus.focused_window = lambda: w
focus.tmux_clients = lambda: []
focus.in_foreground = lambda pid: False
focus.is_descendant = lambda pid, anc: False
focus.nvim_processes = lambda pid: [777]        # an nvim IS focused, no socket
s = focus.resolve(servers=[])
assert (s.kind, s.detail) == ("nvim-unreachable", "no socket"), s
focus.nvim_processes = lambda pid: []            # a plain shell
assert focus.resolve(servers=[]).kind == "generic"
print("L3 PASS: socket-less nvim -> nvim-unreachable; no nvim -> generic")
PY
# Expected: PASS — the BUG-007 code-path repro from the PRD now yields the refusal surface.
```

### Level 4: Scope guards — only the 2 in-scope files changed

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only
# Expected: exactly voice_typing/focus.py + tests/test_focus.py (T3.S3's ctl.py/test_voicectl_hotkey.py may
# appear as ITS in-flight diff — not this task's; do not touch them).
git diff --exit-code -- voice_typing/ctl.py voice_typing/typing_backends.py voice_typing/daemon.py README.md integrations PRD.md && echo "L4 PASS: ctl/backends/daemon/README/adapters/read-only untouched by this task" || echo "L4 NOTE: ctl.py/test_voicectl_hotkey.py diffs belong to the PARALLEL T3.S3 — verify they are not yours"
echo "--- EYEBALL the whole focus.py diff. EXPECT ONLY: (1) the resolve() docstring clause, (2) the"
echo "    Surface kind-comment + class-docstring lines, (3) the if-window block rewrite (procs captured once,"
echo "    'nvim-unreachable' branch added). NO helper, dataclass-field, tmux-leg, or import lines. ---"
git diff voice_typing/focus.py
# Mechanical cross-checks (STRUCTURE, not text filters — each must stay true):
# (a) the tmux leg is byte-identical to HEAD. TEXT-ANCHORED (not line numbers): Task 3 lengthens
#     the resolve() + Surface docstrings ABOVE this leg, so it shifts down in the working tree — a
#     fixed :428-436 range would compare the wrong lines and false-FAIL.
test "$(git show HEAD:voice_typing/focus.py | sed -n '/^    if front is not None:/,/^        return Surface("tmux"/p')" = "$(sed -n '/^    if front is not None:/,/^        return Surface("tmux"/p' voice_typing/focus.py)" \
  && echo "L4 PASS: tmux leg byte-identical" || echo "L4 FAIL: tmux leg changed"
# (b) no def/class was added or removed (helpers + Surface untouched).
test "$(git show HEAD:voice_typing/focus.py | grep -cE '^def |^class ')" = "$(grep -cE '^def |^class ' voice_typing/focus.py)" \
  && echo "L4 PASS: no def/class added or removed" || echo "L4 FAIL: a def/class was added or removed"
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: compiles; `procs` captured once; `>1` ambiguous; `if procs:` unreachable after the server leg; exactly ONE `nvim_processes(` call in `resolve`.
- [ ] L2: new test GREEN (RED first per Task 1); `tests/test_focus.py` 30 passed; `test_voicectl_hotkey.py` unchanged-green.
- [ ] L3: the empirical probe yields `('nvim-unreachable', 'no socket')` for a socket-less nvim and `'generic'` for no nvim.
- [ ] L4: exactly `focus.py` + `test_focus.py` changed; ctl/backends/daemon/README/adapters/read-only untouched by this task.

### Feature Validation
- [ ] Exactly one nvim descendant + no server → `'nvim-unreachable'` / `'no socket'`; `tmux`/`nvim` None; `window` preserved.
- [ ] A published server → `'nvim'` still wins; `>1` → `'ambiguous'`/'nvim' still first; `0` → `'generic'`.
- [ ] The tmux leg is byte-identical.
- [ ] `Surface` signature unchanged; every existing constructor valid.

### Code Quality / Scope Validation
- [ ] Docstrings updated (resolve, Surface.kind comment, Surface class) with the new kind + `'no socket'` code.
- [ ] Fixed text-free codes; no pid/comm/path in `detail`.
- [ ] Test patches all five /proc/compositor helpers; existing tests unmodified.

### Documentation & Deployment
- [ ] DOCS: none (README already promises the behavior; T6.S1 aligns router prose after T4.S2).
- [ ] No config/wire/daemon/ctl changes.

---

## Anti-Patterns to Avoid

- ❌ Don't place the unreachable check BEFORE the by-server leg — a reachable single nvim (the common case) would be misreported as unreachable (Critical #3).
- ❌ Don't call `nvim_processes()` twice — it sweeps /proc; capture once (Critical #2 — the hotkey path is latency-sensitive).
- ❌ Don't add the check to the tmux leg (`front is not None`) — the pane pty identifies nvim there and T3.S3's ctl guard covers it; an editor-wrapper shell pane would misfire (Critical #5).
- ❌ Don't invent new strings (`"unreachable"`, `"no-socket"`, `"nvim_no_socket"`) — `"nvim-unreachable"` and `"no socket"` are the contract with T4.S2/T6.S1 (Critical #4).
- ❌ Don't change the `Surface` dataclass fields/order or the existing 4-arg constructors.
- ❌ Don't run the test against real /proc — patch `focused_window`, `tmux_clients`, `nvim_processes`, `is_descendant`, `in_foreground` (Gotcha #6).
- ❌ Don't edit the existing resolve tests (:156, :508) to make them pass — if one goes red, the ordering is wrong (Gotcha #7).
- ❌ Don't touch `ctl.py` / `test_voicectl_hotkey.py` (T3.S3 parallel), `typing_backends.py`, `daemon.py`, `hotkey.lua`, READMEs, or read-only files (Gotcha #9).
- ❌ Don't run pytest without `timeout 120` / with bare `python`, and don't invent ruff/mypy gates (Gotcha #8).

---

## Confidence Score

**9.5/10** for one-pass implementation success. The defect is verified in source with line numbers (:445 fall-through), the exact replacement block is given and its ordering argued for every `procs`/`cands` combination, the helper docstring ALREADY reserves this exact behavior for T4.S1, the `Surface` dataclass needs no change (`detail` is last + defaulted), the 4-step test is written against the file's own monkeypatch conventions with a worked-out RED→GREEN, the baseline count (29) is recorded, and the parallel T3.S3 owns disjoint files while explicitly deferring this branch to T4.S1. The −0.5 residual is the small chance the implementer places the new branch before the server leg — which step (2) of the test and Critical #3 catch immediately. No /proc scan, nvim, compositor, or daemon is involved.

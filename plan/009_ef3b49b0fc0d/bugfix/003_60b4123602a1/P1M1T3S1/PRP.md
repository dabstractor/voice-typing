# PRP — P1.M1.T3.S1: focus.py — `tmux_focus` / `descendants` / `nvim_processes` + `'ambiguous'` Surface kind (BUG-003)

## Goal

**Feature Goal**: Make the focus router **refuse instead of guess** when more than one tmux client or more than one nvim process sits under the ONE pid Hyprland reports for the focused terminal window (splits/tabs). Today `focus.focused_tmux` returns the FIRST attached client in `list-clients` order and `resolve()` picks the first foreground nvim else `max(cands, key=pid)` — so `TmuxBackend` pastes into, and `voicectl hotkey` starts dictation in, the WRONG split's session/editor (PRD §4.8.1 C "output may reach only that draft"; acceptance #14 "no writes to any other target"). Deliver: (a) `descendants(ancestor, *, max_procs=4096) -> set[int]` — ONE pass over `<PROC_ROOT>/[0-9]*/stat` building a ppid map, then BFS; (b) `tmux_focus(window=None, fronts=None) -> tuple[str, TmuxFront | None]` → `('none' | 'single' | 'ambiguous', front-when-single)` over ALL attached clients whose `client_pid` descends from the window pid, with `focused_tmux()` reduced to a wrapper that returns the front ONLY when `'single'`; (c) `nvim_processes(window_pid) -> list[int]` — descendants whose comm starts with `nvim`; (d) `Surface` gains a trailing defaulted `detail: str | None = None` (every existing constructor stays valid) and `resolve()` returns `Surface('ambiguous', window, None, None, detail='tmux')` when >1 tmux client, and `detail='nvim'` when >1 nvim process sits under the focused window pid — checked BEFORE the nvim-by-server leg picks one.

**Deliverable** (1 source file + 1 test file edited, no new files):
1. `voice_typing/focus.py` — `PROC_ROOT` module constant; `descendants()`; `tmux_focus()`; `focused_tmux()` wrapper; `nvim_processes()`; `Surface.detail`; the `resolve()` ordering; Mode A docstrings (module header item 2, `focused_tmux`, `descendants`, `tmux_focus`, `nvim_processes`, `Surface`, `resolve`).
2. `tests/test_focus.py` — APPEND four tests under a banner (fake-/proc `descendants`; `tmux_focus` states; `nvim_processes`; `resolve` ambiguity) + ONE surgical additive line in the existing `resolve` test for hermeticity.

**Success Definition**:
- (a) `descendants(ancestor)`: one `listdir(PROC_ROOT)` pass; numeric dirs only; ppid parsed with the split-after-last-`)` rule (comm may contain spaces/parens); BFS from `ancestor`; skips garbage/unreadable stat entries and non-numeric names without raising; `max_procs` bounds how many stat files are read; a missing ancestor → `set()`.
- (b) `tmux_focus`: two attached clients descending from the window pid → `('ambiguous', None)`; exactly one → `('single', front)`; none → `('none', None)`; no window → `('none', None)`. `focused_tmux(w, fronts)` returns that front only for `'single'` and `None` otherwise — the EXISTING `_ppid`-patched `focused_tmux` test passes UNCHANGED.
- (c) `nvim_processes(window_pid)`: sorted descendant pids whose comm starts with `nvim` (a comm like `nvim (x)` counts; a dead pid whose comm read raises `OSError` is skipped); reads through `PROC_ROOT` + the existing `_proc_comm_tty` seam so both are patchable.
- (d) `resolve()`: >1 tmux client under the window → `Surface(kind='ambiguous', detail='tmux')` with `tmux is None and nvim is None` — even when a published server would match a pane tty; no tmux client but >1 nvim process under the window → `Surface(kind='ambiguous', detail='nvim')` with `nvim is None` (no server picked); `Surface('generic', w, None, None).detail is None`.
- (e) Unchanged: every pre-existing `resolve()` outcome (pane-tty nvim > tmux > ancestry nvim > generic), `is_descendant`/`_ppid`, `tmux_clients`, `tmux_text_before_caret`, `nvim_servers`, `nvim_call`; `TmuxBackend._pane()` still yields `None` → keystroke fallback on ambiguity (via the wrapper); the daemon seed probe gets `None` → no seed.
- (f) `timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q` (bash-tool 180) → all green (the 23 baseline + the 4 new + whatever T2.S2 appended).
- (g) `git diff --name-only` == `{voice_typing/focus.py, tests/test_focus.py}`.

> **PROBE-VALIDATED (this PRP's research):** every helper was exercised in-memory against a fake `/proc` tree (comm with a space+paren, a non-numeric entry, a garbage stat, a dead pid, the `max_procs` bound) AND the existing `focused_tmux` scenarios were re-run through the new functions — all green. The probe caught one real design decision: **`PROC_ROOT` must be a module constant looked up at call time** — as a function-default parameter, `nvim_processes()` silently consulted the REAL `/proc` and returned `[]` in the fake-tree test. Baseline `tests/test_focus.py` = **23 passed**.

## User Persona

**Target User**: the dictation user with a split/tabbed terminal (kitty/WezTerm/Ghostty/foot) running two tmux sessions or two nvims in one window, using the opt-in `backend="auto"` router or `voicectl hotkey`. **Use Case**: they focus split B and dictate; today words are pasted into split A's session / the wrong editor starts a session. After: the tmux route falls back to plain keystrokes (which reach the focused split) and the hotkey refuses with a fixed error (T3.S2/T3.S3 wire those) — never a write to the wrong target. **Pain Points Addressed**: BUG-003 — "dictated words are pasted into the non-focused session (and the Rev-3 backspace rewinds can delete characters in a pane the engine never typed); with two nvims in two splits, the non-focused editor starts a session and splices text into a buffer the user is not looking at."

## Why

- **PRD §4.8.1 C / acceptance #14**: output may reach only the focused draft — never another target. Ancestry from one window pid CANNOT disambiguate two children; the only safe answer is refusal, which is exactly the bug report's recommendation: "refuse (visibly) when more than one tmux client or nvim is a descendant of the focused window pid instead of guessing."
- **`architecture/focus_router.md` Decision 3 is the contract**: new `tmux_focus` with the three states, `focused_tmux` as a wrapper, `descendants` as ONE /proc pass (cheaper than per-pid upward walks), `nvim_processes`, `Surface.detail`, and the `ambiguous` kind with a fixed text-free `detail`. This task implements that decision verbatim.
- **The wrapper change alone closes the tmux paste path immediately.** `TmuxBackend._pane()` (typing_backends.py:287-293) already maps a `None` front to `None` → keystroke fallback into the focused window, and the daemon's seed probe maps `None` → no seed. No consumer breaks; T3.S2 then makes the fallback explicit.
- **The hotkey path still needs T3.S3.** `ctl._hotkey_nvim` (ctl.py:719-740) sends `surface.kind != "nvim"` → `None` → plain toggle — so an `ambiguous` surface would still blind-toggle until T3.S3 adds the refusal. This task must NOT touch ctl.py; it only makes `resolve()` TELL THE TRUTH.
- **Scope discipline.** No `nvim-unreachable` kind (T4.S1 / BUG-007), no ctl/typing_backends/daemon edits (T3.S2/S3), no README (T6.S1). Parallel T2.S2 appends a `private_tmux` fixture + 2 tests to the SAME test file — append-only discipline, and the one mid-file insertion is textually disjoint from an END append.

## What

Add the helpers and the kind; reorder `resolve()` so ambiguity is checked before any guess; append tests.

### Success Criteria

- [ ] `focus.PROC_ROOT == "/proc"` exists and is read at call time inside `descendants()` (patching `focus.PROC_ROOT` redirects every read).
- [ ] `descendants()` / `tmux_focus()` / `nvim_processes()` exist with the exact signatures above; `focused_tmux(window=None, fronts=None)` is the wrapper.
- [ ] `Surface` has `detail: str | None = None` as its LAST field; `resolve()` returns the two `ambiguous` surfaces with `detail` `'tmux'` / `'nvim'`.
- [ ] Existing `test_focused_tmux_is_the_client_under_the_window_pid` passes UNCHANGED; the existing `resolve` test gains the one hermeticity line and passes; 4 new tests pass.
- [ ] `timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q` → green; `git diff --name-only` == the two files.

## All Needed Context

### Context Completeness Check

_Pass._ The verbatim implementation of every new symbol is given; the exact `resolve()` reordering is given; the existing tests' seams (`_ppid`, `tmux_clients`, `focused_window`, `in_foreground`, `servers=`) are enumerated with their line numbers and classified (green unchanged / one additive line); the consumers (`_pane`, `_hotkey_nvim`, the daemon probe) are quoted with their current `None`/unknown-kind behavior; the parallel sibling's file overlap is identified with an append-only rule; the design was probed against a fake `/proc`. Pure stdlib; no compositor, tmux server, nvim, or desktop needed for any gate.

### Documentation & References

```yaml
# MUST READ — the probed design, the PROC_ROOT lesson, the test census, the exact test bodies (this task's own research)
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T3S1/research/bug003_ambiguous_focus.md
  why: "§1 the defect with line numbers (first-client order; cands[0]/max(pid) guess; no child enumerator; one pid per
        window). §2 the design → code: PROC_ROOT as a module constant (PROBE-CAUGHT — a function default made
        nvim_processes read the real /proc), descendants (one pass, rfind(')') parse, BFS, skips, max_procs),
        tmux_focus (per-client is_descendant so the _ppid patch stays the seam), the wrapper, nvim_processes
        (sorted, dead pid skipped), Surface.detail, and the exact resolve() ordering with the slot T4.S1 will use.
        §3 the existing-test census (focused_tmux test green UNCHANGED; resolve test needs ONE additive line).
        §4 the four test bodies. §5 scope/parallel/downstream (ctl still toggles on 'ambiguous' until T3.S3)."
  critical: "§2(a) and §2(c) are load-bearing: PROC_ROOT must be a module global read at call time; tmux_focus must
            keep the per-client is_descendant path (not descendants()) or the existing _ppid-patched test breaks."

# THE DECISION (the contract's source)
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/focus_router.md
  why: "Decision 3 (lines ~49-57): 'never guess. New focus.tmux_focus(window=None, fronts=None) -> (state, front) with
        state ∈ {none,single,ambiguous} (all attached clients whose client_pid descends from the window pid);
        focused_tmux() becomes a wrapper returning the front only when single. … New focus.descendants(ancestor) ->
        set[int] (ONE /proc pass building a ppid map, then BFS — cheaper than per-pid upward walks) and
        focus.nvim_processes(window_pid) -> list[int] (descendants whose comm starts with nvim). resolve() returns
        Surface(kind=\"ambiguous\", detail=<fixed, text-free description>) when >1 tmux client OR >1 nvim process …
        Surface gains detail: str | None = None (default keeps existing constructors valid).'"
  critical: "The `nvim-unreachable` kind in the same decision is BUG-007 / T4.S1 — NOT this task. Leave the slot after
            the >1 check free for it."

# THE FILE TO EDIT
- file: voice_typing/focus.py
  why: "_ppid :106-113 (the split-after-last-')' parse to reuse); is_descendant :116-124 (stays); TmuxFront :133-143;
        tmux_clients :145-158; focused_tmux :161-171 (becomes the wrapper); _stat_fields/in_foreground :215-244;
        nvim_servers :246-271; _proc_comm_tty :274-277 (the comm seam nvim_processes reuses); Surface :280-287
        (frozen dataclass — add the defaulted field LAST); resolve :290-313 (reorder)."
  pattern: "Every helper is bounded and NEVER raises (module docstring contract) — descendants/nvim_processes/tmux_focus
            follow it: unreadable /proc → empty, no window → ('none', None)."
  gotcha: "`Surface` is frozen=True: a new field MUST come after the existing four and carry a default, or every
           existing 4-arg construction (focus.py, tests, ctl) breaks."

# THE TEST FILE (shared with the parallel sibling — append-only)
- file: tests/test_focus.py
  why: "263 lines, 23 tests. Seam idiom: `monkeypatch.setattr(focus, '_run', …)` / `_ppid` / `focused_window` /
        `tmux_clients` / `in_foreground` / `_stat_fields`. `test_focused_tmux_is_the_client_under_the_window_pid`
        (:37-45) patches `_ppid` with {4009648: 4009566, 4009566: 3834070, 5000: 7} and passes `fronts` — stays
        green UNCHANGED. `test_resolve_nvim_by_pane_tty_then_tmux_then_ancestry_then_generic` (:146-172) patches
        `_ppid` :155 and `in_foreground` :156 — needs ONE added line (see Task 2b). `test_is_descendant_on_the_real_
        proc_tree` (:49) and `test_real_proc_stat_fields_shape` (:259) already read the real /proc (precedent)."
  pattern: "APPEND at END under a banner 'BUG-003 / P1.M1.T3.S1 — ambiguity refusal'. P1.M1.T2.S2 (parallel) ALSO
            appends a `private_tmux` fixture + 2 tests at the END — separate banner, never reorder/rewrite."
  gotcha: "Do NOT patch `_ppid` to test `descendants()` — it reads PROC_ROOT directly (that is the point). Patch
           `focus.PROC_ROOT` to a tmp_path tree of `<pid>/stat` files, and `focus._proc_comm_tty` for nvim_processes."

# THE CONSUMERS (read-only here; they define what must keep working)
- file: voice_typing/typing_backends.py
  why: "_focused_tmux :363-367 calls focus.focused_tmux(); TmuxBackend._pane :287-293 → `front.pane_id if front is
        not None else None` — a None front ALREADY means keystroke fallback. With the wrapper returning None on
        'ambiguous', the fallback falls out without touching this file (T3.S2 makes it explicit via tmux_focus)."
- file: voice_typing/ctl.py
  why: "_hotkey_nvim :719-740: `surface = focus.resolve(); if surface.kind != 'nvim': … return None` → the caller
        toggles. So an 'ambiguous' surface still blind-toggles TODAY — T3.S3 adds the refusal. This task must not
        edit ctl.py; it must not crash it either (resolve never raises; `surface.tmux` is None → the `and` short-circuits)."
- file: voice_typing/daemon.py
  why: ":1243 `front = focus.focused_tmux()` — the pane-seed probe; None → no seed (safe on ambiguity)."

# THE PARALLEL SIBLING — same test file, disjoint edits
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T2S2/PRP.md
  why: "T2.S2 (implementing) edits ONLY tests/test_focus.py: a `private_tmux` fixture + two `-k private` tests,
        appended; 'focus.py/daemon.py untouched'. Its gate: the full tests/test_focus.py stays green — which is
        also this task's gate, so both land on a green file."
  critical: "Both append at END: use a distinct banner; if T2.S2 landed first, append AFTER it. The one mid-file
            insertion in the resolve test (~:156) is textually disjoint from any END append — git merges cleanly."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/focus.py             # focused_tmux :161 (first-client guess); resolve :290 (cands[0]/max(pid) guess);
                                  # is_descendant :116 (upward only); Surface :280; _ppid :106; _proc_comm_tty :274.
voice_typing/typing_backends.py   # _focused_tmux :363 → focus.focused_tmux(); _pane :287 (None ⇒ fallback).   (read-only)
voice_typing/ctl.py               # _hotkey_nvim :719 → focus.resolve(); kind != 'nvim' ⇒ None ⇒ toggle.       (read-only; T3.S3)
voice_typing/daemon.py            # :1243 focus.focused_tmux() seed probe (None ⇒ no seed).                       (read-only)
tests/test_focus.py               # 23 tests; seams _run/_ppid/focused_window/tmux_clients/in_foreground.       ← EDIT (append + 1 line)
# T2.S2 (parallel) appends private_tmux + 2 tests to tests/test_focus.py.
```

### Desired Codebase tree with files to be changed

```bash
voice_typing/focus.py             # EDIT: +PROC_ROOT; +descendants(); +tmux_focus(); focused_tmux → wrapper;
                                  #       +nvim_processes(); Surface +detail; resolve() reordered; Mode A docstrings.
tests/test_focus.py               # APPEND: 4 tests (banner section at END); INSERT: 1 hermeticity line in the resolve test.
# No new files. No ctl.py / typing_backends.py / daemon.py / README changes (T3.S2, T3.S3, T6.S1).
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — PROC_ROOT IS A MODULE CONSTANT READ AT CALL TIME (probe-caught). descendants() must do
# `os.listdir(PROC_ROOT)` / `open(os.path.join(PROC_ROOT, name, "stat"))` with PROC_ROOT resolved from the module
# global INSIDE the function. A function-default parameter (`def descendants(a, root="/proc")`) leaves nvim_processes()
# and resolve() reading the REAL /proc even when a test patched the constant — the probe returned [] from a fake tree
# for exactly this reason. Tests patch `monkeypatch.setattr(focus, "PROC_ROOT", str(tmp_path))`.

# CRITICAL #2 — tmux_focus KEEPS THE PER-CLIENT is_descendant PATH (do NOT switch it to descendants()).
# is_descendant(front.client_pid, window["pid"]) walks upward through `_ppid`, which is the seam the existing
# `test_focused_tmux_is_the_client_under_the_window_pid` patches; replacing it with a /proc sweep breaks that test
# and adds nothing (a handful of clients needs no map). `descendants()` exists for nvim_processes()/resolve().

# CRITICAL #3 — Surface IS frozen=True: ADD `detail` AS THE LAST FIELD WITH A DEFAULT. Existing 4-arg constructions
# (focus.py resolve(), tests, any consumer) must stay valid. Never insert it before `nvim`.

# CRITICAL #4 — resolve() ORDER: tmux-ambiguous FIRST (before nvim_servers(), before the pane-tty match), then the
# single-tmux branch unchanged, THEN nvim-process-ambiguous BEFORE the `cands` (nvim-by-server) leg, then the legacy
# cands/foreground/newest logic, then generic. A pane-TTY match inside a SINGLE tmux client is exact — never ambiguous.
# Leave the slot between the >1 check and the cands leg free for T4.S1's `nvim-unreachable`.

# CRITICAL #5 — detail TOKENS ARE FIXED AND TEXT-FREE: "tmux" and "nvim" (never a sentence, never a pid, never text).
# They are codes for T3.S3/T4.S2 to map to hint strings.

# GOTCHA #6 — THE EXISTING resolve TEST NEEDS ONE HERMETICITY LINE. After the new `nvim_processes(window["pid"])`
# call, that test (which patches `_ppid` but not the /proc) would sweep the REAL /proc for pid 4009566 — green on
# this machine (no such subtree) but slow (up to 4096 stat reads) and non-hermetic. Insert ONE line right after its
# `_ppid` patch (~:156): `monkeypatch.setattr(focus, "nvim_processes", lambda pid: [])`. Mid-file, disjoint from the
# parallel END append. Do not alter any of its assertions.

# GOTCHA #7 — descendants() MUST NEVER RAISE AND MUST BE BOUNDED: skip non-numeric dir names (`/proc/cpuinfo`,
# `/proc/stat`), unparseable stat content, unreadable/dead pids; stop after `max_procs` stat reads; a missing
# ancestor → set(). Reuse the `data[data.rfind(")") + 2:].split()` rule (comm may contain spaces AND parens —
# probed with `nvim (x)`).

# GOTCHA #8 — nvim_processes() RETURNS A SORTED LIST (deterministic for tests and for T4.S1's "exactly one" check)
# and SKIPS a pid whose `_proc_comm_tty` raises OSError (dead between the stat pass and the comm read).

# GOTCHA #9 — ctl STILL TOGGLES ON 'ambiguous' UNTIL T3.S3. That is expected and out of scope here; this task's job
# is to make resolve() report it. Do NOT edit ctl.py to "help" — T3.S3 owns the refusal and its hints.

# GOTCHA #10 — FULL PATHS + two timeouts: `timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q`
# (bash-tool 180). pytest only (no ruff/mypy configured). Never bare python/pytest/uv. No compositor/tmux/nvim needed.

# GOTCHA #11 — DOCS: none (README limitation text is T6.S1). Only docstrings change here.
```

## Implementation Blueprint

### Data models and structure

One constant, two functions, one wrapper, one list function, one dataclass field. No schema/config change.

```python
PROC_ROOT: str = "/proc"        # module constant, read at CALL time (tests point it at a fake tree) — CRITICAL #1

@dataclass(frozen=True)
class Surface:
    kind: str                  # "nvim" | "tmux" | "generic" | "ambiguous"   (T4.S1 adds "nvim-unreachable")
    window: dict | None
    tmux: TmuxFront | None
    nvim: dict | None
    detail: str | None = None  # NEW — LAST, defaulted: "tmux" | "nvim" when kind == "ambiguous"; codes only
```

### Implementation Tasks (ordered by dependencies — TDD)

```yaml
Task 1: WRITE THE FAILING TESTS FIRST — tests/test_focus.py (APPEND at END, own banner)
  - BANNER + 4 tests (verbatim):
        # === BUG-003 / P1.M1.T3.S1: refuse an ambiguous tmux/nvim target under ONE window pid ============
        def _fake_proc(root, *rows):
            """rows = (pid, comm, ppid); writes <root>/<pid>/stat exactly like /proc (comm may have spaces/parens)."""
            for pid, comm, ppid in rows:
                d = root / str(pid); d.mkdir()
                (d / "stat").write_text(f"{pid} ({comm}) S {ppid} 0 0 0\n", encoding="ascii")

        def test_descendants_bfs_over_a_fake_proc_root(tmp_path, monkeypatch):
            _fake_proc(tmp_path, (100, "kitty", 1), (200, "tmux", 100), (300, "zsh", 100),
                       (201, "nvim (x)", 200), (202, "nvim", 200), (301, "bash", 300), (999, "unrelated", 1))
            (tmp_path / "cpuinfo").write_text("junk")                       # non-numeric entry: skipped
            (tmp_path / "777").mkdir(); (tmp_path / "777" / "stat").write_text("garbage")  # unparseable: skipped
            monkeypatch.setattr(focus, "PROC_ROOT", str(tmp_path))
            assert focus.descendants(100) == {200, 300, 201, 202, 301}
            assert focus.descendants(200) == {201, 202}
            assert focus.descendants(999) == set() and focus.descendants(12345) == set()
            assert focus.descendants(100, max_procs=1) == set()          # bounded: one stat read, no raise
            assert len(focus.descendants(100, max_procs=3)) <= 3

        def test_tmux_focus_none_single_ambiguous(monkeypatch):
            parents = {4009648: 4009566, 4009649: 4009566, 5000: 7}
            monkeypatch.setattr(focus, "_ppid", lambda pid: parents.get(pid, 0))
            a = focus.TmuxFront(4009648, "main", "%3", "/dev/pts/7", "zsh", 0, 0)
            b = focus.TmuxFront(4009649, "other", "%4", "/dev/pts/8", "zsh", 0, 0)
            other = focus.TmuxFront(5000, "x", "%9", "/dev/pts/9", "zsh", 0, 0)
            w = {"pid": 4009566, "class": "Alacritty"}
            assert focus.tmux_focus(w, [a, b]) == ("ambiguous", None)     # two splits, ONE pid: refuse
            assert focus.focused_tmux(w, [a, b]) is None
            assert focus.tmux_focus(w, [a, other]) == ("single", a) and focus.focused_tmux(w, [a, other]) is a
            assert focus.tmux_focus(w, [other]) == ("none", None)
            monkeypatch.setattr(focus, "focused_window", lambda: None)
            assert focus.tmux_focus() == ("none", None) and focus.focused_tmux() is None

        def test_nvim_processes_are_the_nvim_descendants(tmp_path, monkeypatch):
            _fake_proc(tmp_path, (100, "kitty", 1), (201, "nvim (x)", 100), (202, "nvim", 100), (301, "bash", 100))
            monkeypatch.setattr(focus, "PROC_ROOT", str(tmp_path))
            comms = {201: ("nvim (x)", "/dev/pts/7"), 301: ("bash", None)}
            def fake(pid):
                if pid == 202:
                    raise OSError(202)                                   # died between the stat pass and the comm read
                return comms[pid]
            monkeypatch.setattr(focus, "_proc_comm_tty", fake)
            assert focus.nvim_processes(100) == [201]                    # sorted; dead skipped; non-nvim excluded

        def test_resolve_refuses_ambiguous_targets(monkeypatch):
            w = {"pid": 4009566, "class": "Alacritty"}
            monkeypatch.setattr(focus, "focused_window", lambda: w)
            monkeypatch.setattr(focus, "_ppid", lambda pid: {4009648: 4009566, 4009649: 4009566}.get(pid, 0))
            a = focus.TmuxFront(4009648, "main", "%3", "/dev/pts/7", "nvim", 0, 0)
            b = focus.TmuxFront(4009649, "other", "%4", "/dev/pts/8", "zsh", 0, 0)
            core = {"pid": 2950857, "tty": "/dev/pts/7", "server": "x"}
            monkeypatch.setattr(focus, "tmux_clients", lambda: [a, b])
            s = focus.resolve(servers=[core])
            assert (s.kind, s.detail, s.tmux, s.nvim) == ("ambiguous", "tmux", None, None)  # even though a server matches pane a's tty
            monkeypatch.setattr(focus, "tmux_clients", lambda: [])
            monkeypatch.setattr(focus, "nvim_processes", lambda pid: [11, 22])
            s = focus.resolve(servers=[core])
            assert (s.kind, s.detail, s.nvim) == ("ambiguous", "nvim", None)                 # no server picked
            assert focus.Surface("generic", w, None, None).detail is None                   # default keeps constructors valid
  - RUN (expect RED — no descendants/tmux_focus/nvim_processes/detail yet):
        timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q -k "descendants or tmux_focus or nvim_processes or refuses_ambiguous"

Task 2: EDIT voice_typing/focus.py
  - (2a) Add `PROC_ROOT` right after the `_TMUX_CLIENT_FMT` block:
        PROC_ROOT = "/proc"   # module constant, read at CALL time so tests can point it at a fake tree
  - (2b) After `is_descendant` add, verbatim:
        def descendants(ancestor: int, *, max_procs: int = 4096) -> set[int]:
            """Every pid whose parent chain reaches `ancestor` (transitive children) — BUG-003 (focus_router
            Decision 3). ONE pass over <PROC_ROOT>/[0-9]*/stat builds a ppid map (same split-after-last-')'
            rule as _ppid: comm may contain spaces/parens), then BFS — cheaper than per-pid upward walks.
            Bounded: at most `max_procs` stat reads. NEVER raises: non-numeric names, unparseable stat content
            and unreadable (dead) pids are skipped; a missing ancestor yields set()."""
            kids: dict[int, list[int]] = {}
            try:
                names = os.listdir(PROC_ROOT)
            except OSError:
                return set()
            read = 0
            for name in names:
                if not name.isdigit():
                    continue
                if read >= max_procs:
                    break
                read += 1
                try:
                    with open(os.path.join(PROC_ROOT, name, "stat"), encoding="ascii", errors="replace") as fh:
                        data = fh.read()
                    ppid = int(data[data.rfind(")") + 2:].split()[1])
                except (OSError, ValueError, IndexError):
                    continue
                kids.setdefault(ppid, []).append(int(name))
            out: set[int] = set()
            stack, seen = [ancestor], {ancestor}
            while stack:
                for child in kids.get(stack.pop(), ()):
                    if child not in seen:
                        seen.add(child); out.add(child); stack.append(child)
            return out
  - (2c) Replace `focused_tmux` with `tmux_focus` + the wrapper:
        def tmux_focus(window: dict | None = None, fronts: list[TmuxFront] | None = None) -> tuple[str, TmuxFront | None]:
            """(state, front) for the tmux clients running under the focused window pid — BUG-003: NEVER guess.
            state: 'none' (no client / no compositor answer), 'single' (exactly one — front set), 'ambiguous'
            (two or more attached clients descend from the window pid: two tmux sessions in the splits of ONE
            terminal. hyprctl reports ONE pid per window, so ancestry cannot tell them apart; the caller must
            refuse — TmuxBackend falls back to keystrokes (which reach the focused split), the hotkey refuses).
            Every attached client is checked through is_descendant (the _ppid seam), independent of list order."""
            window = window if window is not None else focused_window()
            if not window:
                return "none", None
            if fronts is None:
                fronts = tmux_clients()
            hits = [f for f in fronts if is_descendant(f.client_pid, window["pid"])]
            if len(hits) == 1:
                return "single", hits[0]
            return ("ambiguous", None) if hits else ("none", None)

        def focused_tmux(window: dict | None = None, fronts: list[TmuxFront] | None = None) -> TmuxFront | None:
            """The ONE client under the focused window pid, or None — INCLUDING when the target is ambiguous
            (two clients under one pid: refusal, not a guess; BUG-003). Use tmux_focus() to tell 'none' from
            'ambiguous'."""
            state, front = tmux_focus(window, fronts)
            return front if state == "single" else None
  - (2d) After `_proc_comm_tty` add:
        def nvim_processes(window_pid: int) -> list[int]:
            """nvim processes among the descendants of `window_pid` — by comm, NOT by published socket (BUG-003).
            Sorted (deterministic). >1 under one terminal pid is ambiguous for resolve(); T4.S1 uses ==1 with
            no socket for 'nvim-unreachable'. A pid that dies between the stat pass and the comm read is skipped."""
            out: list[int] = []
            for pid in sorted(descendants(window_pid)):
                try:
                    if _proc_comm_tty(pid)[0].startswith("nvim"):
                        out.append(pid)
                except OSError:
                    continue
            return out
  - (2e) `Surface`: add `detail: str | None = None` as the LAST field + docstring line
        ("'ambiguous': two or more tmux clients (detail 'tmux') or nvim processes (detail 'nvim') under ONE
        window pid — refuse, never guess (BUG-003). detail is a fixed text-free CODE.").
  - (2f) `resolve()` — reorder (verbatim):
        window = window if window is not None else focused_window()
        state, front = tmux_focus(window, fronts) if window else ("none", None)
        if state == "ambiguous":        # two tmux clients under ONE pid: refuse before anything is picked (BUG-003)
            return Surface("ambiguous", window, None, None, detail="tmux")
        if servers is None:
            servers = nvim_servers()
        if front is not None:
            …existing pane-tty loop → Surface("nvim", …) / Surface("tmux", window, front, None)…
        if window:  # bare terminal / GUI
            if len(nvim_processes(window["pid"])) > 1:   # two editors under ONE pid: refuse, never pick by pid
                return Surface("ambiguous", window, None, None, detail="nvim")
            …existing cands / in_foreground / max(cands, key=pid)…
        return Surface("generic", window, None, None)
        + docstring: "nvim (native client) > tmux (paste + capture seed) > ambiguous (REFUSED: >1 tmux client or
          >1 nvim process under the focused window pid — BUG-003) > generic (keystrokes)."
  - (2g) Module docstring item 2: mention `tmux_focus`'s three states and that `focused_tmux` returns None on
        ambiguity; item 3: mention the >1-nvim refusal.
  - DO NOT: add `nvim-unreachable` (T4.S1); change is_descendant/_ppid/tmux_clients/tmux_text_before_caret/
    nvim_servers; raise anywhere.

Task 3: EDIT the existing resolve test — ONE hermeticity line (tests/test_focus.py, right after the `_ppid` patch ~:156):
        monkeypatch.setattr(focus, "nvim_processes", lambda pid: [])  # BUG-003: no real-/proc sweep in a unit test
  - Keep every assertion of that test unchanged (its outcomes are identical under the new ordering).

Task 4: VERIFY — `timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q` → green (bash-tool 180).
  If committing: "P1.M1.T3.S1: BUG-003 — focus.py refuses ambiguous tmux/nvim targets (tmux_focus/descendants/
  nvim_processes, Surface.detail, resolve ordering) + tests".
```

### Implementation Patterns & Key Details

```python
# PATTERN 1 — one pass + BFS (descendants). The ONLY place that enumerates children; everything else keeps the
# upward is_descendant walk. Reads PROC_ROOT at call time (CRITICAL #1) and never raises (module contract).
kids: dict[int, list[int]] = {}      # ppid -> [pid]
... for name in os.listdir(PROC_ROOT): if name.isdigit(): ppid = int(stat_after_last_paren.split()[1]) ...
# BFS from ancestor with a `seen` set (pid reuse / loops cannot loop forever).

# PATTERN 2 — refuse instead of guess (resolve): the ambiguous return is placed BEFORE any selection leg so no
# server/pane is ever picked when the target is unclear; detail is a code ("tmux" / "nvim") for T3.S3/T4.S2.
if state == "ambiguous":
    return Surface("ambiguous", window, None, None, detail="tmux")
if len(nvim_processes(window["pid"])) > 1:
    return Surface("ambiguous", window, None, None, detail="nvim")
```

### Integration Points

```yaml
DOWNSTREAM CONSUMERS (the contract's OUTPUT):
  - P1.M1.T3.S2 (TmuxBackend): `_pane()` switches to `tmux_focus()` and logs the 'ambiguous' state explicitly;
    the keystroke fallback already falls out via the `focused_tmux()` wrapper returning None.
  - P1.M1.T3.S3 (voicectl hotkey): `_hotkey_nvim` refuses on `kind == "ambiguous"` with a per-`detail` hint
    ("tmux" → two tmux sessions in one terminal; "nvim" → two editors in one terminal). Today it still toggles.
  - P1.M1.T4.S1 (BUG-007): inserts `Surface("nvim-unreachable", …)` for `len(nvim_processes(pid)) == 1` with no
    published socket, between the >1 check and the cands leg — the slot is deliberately left free.
PARALLEL — P1.M1.T2.S2 (implementing): appends `private_tmux` + 2 tests to tests/test_focus.py ONLY. Both append
  at END under distinct banners; the one mid-file insertion (~:156) is disjoint from an END append.
UPSTREAM / UNCHANGED: is_descendant, _ppid, tmux_clients, TmuxFront, tmux_text_before_caret (T2.S1's rewrite),
  nvim_servers, nvim_call, in_foreground; typing_backends.py, ctl.py, daemon.py, README.
```

## Validation Loop

> Full paths; two timeouts (inner `timeout 120`, bash-tool 180). pytest only (no ruff/mypy). No compositor,
> tmux server, nvim, or desktop is needed — every gate is hermetic.

### Level 1: The edits landed (and only where intended)

```bash
cd /home/dustin/projects/voice-typing
grep -nE '^PROC_ROOT = "/proc"|^def descendants|^def tmux_focus|^def focused_tmux|^def nvim_processes|detail: str \| None = None' voice_typing/focus.py
.venv/bin/python -m py_compile voice_typing/focus.py && echo "compiles"
.venv/bin/python -c "from voice_typing import focus; s=focus.Surface('generic',None,None,None); assert s.detail is None; print('Surface default OK')"
grep -c 'nvim-unreachable' voice_typing/focus.py   # 0 — T4.S1's kind must NOT be here yet
```

### Level 2: The new tests + the whole file (incl. T2.S2's appends)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q -k "descendants or tmux_focus or nvim_processes or refuses_ambiguous" 2>&1 | tail -3
timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q 2>&1 | tail -3
# Expected: the 4 new tests pass; the FULL file is green (23 baseline + 4 + T2.S2's private_tmux tests if landed).
# test_focused_tmux_is_the_client_under_the_window_pid and the resolve test must be green (the former UNCHANGED).
```

### Level 3: The behavioral proof (hermetic inline — the research probe, post-fix)

```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python - <<'PY'
import os, tempfile, pathlib, shutil
from voice_typing import focus
tmp = pathlib.Path(tempfile.mkdtemp(dir="/tmp", prefix="vt-focus-"))
try:
    for pid, comm, ppid in [(100,"kitty",1),(200,"tmux",100),(201,"nvim (x)",200),(202,"nvim",200),(301,"bash",100)]:
        d = tmp / str(pid); d.mkdir(); (d / "stat").write_text(f"{pid} ({comm}) S {ppid} 0 0 0\n")
    focus.PROC_ROOT = str(tmp)
    assert focus.descendants(100) == {200,201,202,301} and focus.descendants(12345) == set()
    focus._proc_comm_tty = lambda pid: {201:("nvim (x)",None),202:("nvim",None),301:("bash",None),200:("tmux",None)}[pid]
    assert focus.nvim_processes(100) == [201,202]
    focus._ppid = lambda pid: {10:100, 11:100}.get(pid, 0)
    a = focus.TmuxFront(10,"main","%3","/dev/pts/7","zsh",0,0); b = focus.TmuxFront(11,"other","%4","/dev/pts/8","zsh",0,0)
    w = {"pid":100,"class":"kitty"}
    assert focus.tmux_focus(w,[a,b]) == ("ambiguous",None) and focus.focused_tmux(w,[a,b]) is None
    assert focus.tmux_focus(w,[a]) == ("single",a)
    print("L3 PASS: BFS, nvim_processes, ambiguous refusal, wrapper")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
PY
```

### Level 4: Scope guards

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only    # == voice_typing/focus.py + tests/test_focus.py
git diff --exit-code -- voice_typing/ctl.py voice_typing/typing_backends.py voice_typing/daemon.py README.md && echo "L4 PASS: consumers untouched" || echo "L4 FAIL"
git diff voice_typing/focus.py | grep -E '^-' | grep -vE '^---' | grep -vE '^\-\s*$|^\-\s*#|^\-\s*"""|first attached|client whose|for front in fronts|is_descendant\(front|return front$|return None$|def focused_tmux|return Surface\("generic"|nvim \(native client\)|else the newest|cands\[0\]' || echo "L4 PASS: no unrelated deletions"
# (the only removed lines are the old focused_tmux body / the old resolve docstring+ordering — nothing else)
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: PROC_ROOT / descendants / tmux_focus / focused_tmux-wrapper / nvim_processes / Surface.detail present; compiles; no `nvim-unreachable`.
- [ ] L2: 4 new tests green; the FULL `tests/test_focus.py` green; the `_ppid`-patched `focused_tmux` test green UNCHANGED.
- [ ] L3: inline proof — BFS over a fake tree, sorted `nvim_processes`, `('ambiguous', None)` + wrapper None, `('single', a)`.
- [ ] L4: diff == the two files; consumers untouched; only the two replaced bodies deleted.

### Feature Validation
- [ ] >1 tmux client under one pid → `('ambiguous', None)` / wrapper None / `Surface('ambiguous', detail='tmux')` even with a tty-matching server.
- [ ] >1 nvim process under one pid (no tmux) → `Surface('ambiguous', detail='nvim')`, no server picked, checked BEFORE the cands leg.
- [ ] Exactly one → unchanged nvim/tmux outcomes; none → generic; `Surface` 4-arg constructors valid.
- [ ] `descendants` bounded, never raises, robust to comm spaces/parens, garbage stats, non-numeric names; `nvim_processes` sorted, dead pid skipped.

### Code Quality / Scope Validation
- [ ] `PROC_ROOT` read at call time; `tmux_focus` keeps the `is_descendant`/`_ppid` seam; `detail` last + defaulted.
- [ ] No `nvim-unreachable`, no ctl/typing_backends/daemon/README edits (T4.S1 / T3.S2 / T3.S3 / T6.S1).
- [ ] Append-only on the shared test file; the one mid-file insertion is disjoint from T2.S2's END append; no existing assertion changed.

### Documentation & Deployment
- [ ] Mode A docstrings on the module header, `focused_tmux`, `descendants`, `tmux_focus`, `nvim_processes`, `Surface`, `resolve` describe the states, the bound, and the refusal. No README change.

---

## Anti-Patterns to Avoid

- ❌ Don't make the /proc root a function-default parameter — `nvim_processes()`/`resolve()` would read the REAL /proc while a test patches the constant. Module constant, read at call time. (CRITICAL #1.)
- ❌ Don't switch `tmux_focus` to `descendants()` — the existing `_ppid`-patched test is the contract's seam and must stay green unchanged. (CRITICAL #2.)
- ❌ Don't insert `detail` before `nvim` or without a default — `Surface` is frozen and every 4-arg construction must stay valid. (CRITICAL #3.)
- ❌ Don't check ambiguity AFTER picking a server/pane, and don't apply the >1-nvim check inside a single tmux client (a pane-tty match is exact). (CRITICAL #4.)
- ❌ Don't put sentences/pids/text in `detail` — it is a fixed code for T3.S3/T4.S2. (CRITICAL #5.)
- ❌ Don't add `nvim-unreachable` (T4.S1) or edit ctl.py/typing_backends.py/daemon.py (T3.S2/T3.S3) — the hotkey still toggling on `ambiguous` is EXPECTED until T3.S3. (Gotchas #9.)
- ❌ Don't skip the one hermeticity line in the existing resolve test (real-/proc sweep in a unit test) or alter any of its assertions. (Gotcha #6.)
- ❌ Don't let `descendants()` raise on garbage/unreadable/non-numeric entries, and don't read unboundedly — `max_procs`. (Gotcha #7.)
- ❌ Don't rewrite/reorder `tests/test_focus.py` or T2.S2's appended section — append-only under a distinct banner.
- ❌ Don't run pytest without both timeouts; don't invent ruff/mypy gates; don't require a compositor/tmux/nvim.

---

## Confidence Score

**9.5/10** for one-pass implementation success. Every helper's code is given verbatim and was **probed in-memory against a fake `/proc` tree** (including the comm-with-parens parse, garbage/non-numeric entries, a dead pid, and the `max_procs` bound), and the existing `focused_tmux` scenarios were re-run through the new functions to prove they stay green. The probe surfaced the one non-obvious design decision (`PROC_ROOT` as a call-time module constant) that a naive implementation would get wrong, now CRITICAL #1. The test census is complete (one test unchanged, one needs a single additive line), the consumers' current behavior is quoted so nothing breaks silently, and the parallel sibling's shared file has an explicit append-only rule with a disjoint mid-file insertion. The −0.5 is the small chance of a merge-order tangle with T2.S2's concurrent append or a typo in the fake-/proc fixture — both caught immediately by the L2 full-file gate.

# Research — P1.M1.T4.S1: focus.py — detect a socket-less nvim ('nvim-unreachable')

> BUG-007 (Minor, round 003): `focus.resolve()` lists only PUBLISHED nvim sockets
> (`$XDG_RUNTIME_DIR/voice-typing/nvim/<pid>.sock`). An nvim WITHOUT the plugin — bare terminal,
> GUI, wrapper/appimage, XDG unset, or opened before install — is invisible, so resolve() returns
> `Surface('generic')` and `voicectl hotkey` blind-toggles keystrokes into it (README.md:249-251
> promises "a focused nvim that cannot answer is an error, never a blind keystroke toggle"; PRD
> rationale: words in Normal mode are commands — the mass-deletion class).
> Fix (focus_router.md Decision 4): when the nvim-by-server leg finds NO server but exactly ONE
> nvim process descends from the focused window pid → `Surface('nvim-unreachable', window, None,
> None, detail='no socket')`; only when NO nvim descends → 'generic'. The sibling T4.S2 makes ctl
> refuse on that kind. Pure `focus.py` change + patched-helper tests; no /proc scan, no nvim.

## §1 — The code at HEAD (verified this round; line numbers from the live file)

`resolve()` — voice_typing/focus.py:418-445:

```python
def resolve(window=None, fronts=None, servers=None) -> Surface:
    window = window if window is not None else focused_window()
    state, front = tmux_focus(window, fronts) if window else ("none", None)
    if state == "ambiguous":                                   # BUG-003 (T3.S1)
        return Surface("ambiguous", window, None, None, detail="tmux")
    if servers is None:
        servers = nvim_servers()
    if front is not None:                                      # tmux leg (unchanged by this task)
        for entry in servers:
            if entry.get("tty") and entry["tty"] == front.tty:
                return Surface("nvim", window, front, entry)
        return Surface("tmux", window, front, None)
    if window:  # bare terminal / GUI: an nvim under the focused window pid
        if len(nvim_processes(window["pid"])) > 1:             # BUG-003: >1 → ambiguous  (KEEP)
            return Surface("ambiguous", window, None, None, detail="nvim")
        cands = [e for e in servers if is_descendant(int(e.get("pid") or 0), window["pid"])]
        for entry in cands:
            if in_foreground(int(entry["pid"])):
                return Surface("nvim", window, None, entry)
        if cands:
            return Surface("nvim", window, None, max(cands, key=lambda e: int(e["pid"])))
    return Surface("generic", window, None, None)              # ← DEFECT: a socket-less nvim lands here
```

Key facts:
- `nvim_processes(window_pid) -> list[int]` (:391-403): nvim processes among the DESCENDANTS of
  `window_pid`, **by comm** (not by socket), sorted, dead-pid-safe. Its docstring ALREADY says:
  "T4.S1 uses ==1 with no socket for 'nvim-unreachable'". The ambiguous check consumes it ONCE
  (`len(...) > 1`).
- `Surface` (:406-415): frozen dataclass; `kind` comment: `"nvim" | "tmux" | "generic" |
  "ambiguous"  (T4.S1 adds "nvim-unreachable")`; `detail: str | None = None` is LAST + defaulted
  ("a fixed text-free CODE (not a sentence, never a pid/text)") — so
  `Surface("nvim-unreachable", window, None, None, detail="no socket")` constructs without any
  dataclass change. Existing 4-arg constructors stay valid.
- `descendants()` (:139) reads `<PROC_ROOT>/[0-9]*/stat` — tests MUST patch `nvim_processes`
  (the existing resolve test at test_focus.py:166 does exactly that: "no real-/proc sweep").
- The tmux leg (`front is not None`) is UNTOUCHED: inside tmux the pane pty identifies nvim; a
  socket-less nvim inside tmux still resolves 'tmux' (and T3.S3's ctl ambiguity logic + the
  `pane_current_command` guard at ctl.py:722-726 cover that branch — out of scope here).

## §2 — The defect, demonstrated (hermetic, no /proc)

```
focus.resolve(window={'pid': 1, 'class': 'Alacritty'}, fronts=[], servers=[])
  → with nvim_processes → [777]  (an nvim runs there, no socket):  Surface(kind='generic')  ← BUG-007
  → with nvim_processes → []     (a plain shell):                   Surface(kind='generic')  ← correct
```
Today both cases are indistinguishable to the caller; ctl falls back to `toggle` for both.

## §3 — The verbatim fix (one edit in resolve()'s bare-terminal/GUI leg)

Replace the block from `if len(nvim_processes(window["pid"])) > 1:` through `return Surface("generic", …)`
with a version that captures the process list ONCE and consults it after the server leg fails:

```python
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
```

Ordering is load-bearing: `len(procs) > 1` → ambiguous BEFORE the server leg (unchanged); the
`nvim-unreachable` check AFTER the server leg (a published server still wins even if a second,
socket-less nvim also descends — no: wait, with procs == [A, B] the ambiguous branch fires first;
with procs == [A] and A's socket published, `cands` is non-empty → 'nvim'; with procs == [A] and
no socket, `cands` is empty → 'nvim-unreachable'). Correct in every case.

Also update: the `resolve()` docstring (one clause: "> nvim-unreachable (REFUSED: exactly one nvim
descendant, no socket — BUG-007) > generic"), the `Surface.kind` comment
(`"nvim" | "tmux" | "generic" | "ambiguous" | "nvim-unreachable"`), and the `Surface` class
docstring (one sentence for 'nvim-unreachable' + the 'no socket' detail code).

## §4 — TDD tests (tests/test_focus.py — append ONE test; patched helpers, no /proc, no nvim)

Baseline this round: `timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q` → **29 passed
in 0.37s**. The existing `test_resolve_nvim_by_pane_tty_then_ancestry_then_generic` (:156) patches
`nvim_processes → []` and asserts `resolve(servers=[]).kind == "generic"` — it stays GREEN under
the new logic (no nvim process → generic). `test_resolve_refuses_ambiguous_targets` (:508) patches
`nvim_processes → [11, 22]` → 'ambiguous' — also unchanged.

Append at the END (after :522):

```python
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
```

RED→GREEN: before the fix, step (1) returns `("generic", None, None, None)` → the tuple assert
FAILS. After → GREEN. Steps (2)-(4) pass before AND after (regression guards for the server leg
and the BUG-003 precedence). `is_descendant` is patched in (1) to guarantee `cands` is empty even
if a real /proc happens to contain pid 777 (hermetic by construction).

## §5 — Boundaries

- **Parallel T3.S3** (ctl hotkey refuses 'ambiguous'): owns `voice_typing/ctl.py` +
  `tests/test_voicectl_hotkey.py`; its PRP says focus.py is "read-only" and "nvim-unreachable is
  NOT YOURS". DISJOINT from this task (focus.py + test_focus.py).
- **Sibling T4.S2** (ctl refuses 'nvim-unreachable' with a hint): CONSUMES this Surface kind +
  `detail == "no socket"`. This task must land the EXACT kind string `"nvim-unreachable"` and
  detail `"no socket"` (fixed, text-free codes) so T4.S2's `_HOTKEY_HINTS` key and message match.
- **T6.S1** (docs alignment): README.md:249-251 already promises the behavior; the Neovim/README
  router text is T6.S1's. DOCS: none here.
- No typing_backends.py, daemon.py, hotkey.lua, README changes.

## §6 — Verify

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q 2>&1 | tail -3   # bash timeout 180
# expected: 30 passed (29 baseline + 1 new)
timeout 120 .venv/bin/python -m pytest tests/test_voicectl_hotkey.py -q 2>&1 | tail -3   # consumers unaffected (ctl ignores unknown kinds today)
.venv/bin/python -m py_compile voice_typing/focus.py && echo compiles
```

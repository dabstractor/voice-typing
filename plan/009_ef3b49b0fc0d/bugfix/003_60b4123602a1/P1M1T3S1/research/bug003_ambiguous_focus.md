# Research: BUG-003 — ambiguous tmux/nvim refusal in focus.py (DESIGN PROBED)

**Status:** Verified against live `voice_typing/focus.py` (HEAD), `tests/test_focus.py` (baseline **23 passed**),
`architecture/focus_router.md` Decision 3, and the consumers (`typing_backends._pane`, `ctl._hotkey_nvim`,
`daemon` seed probe). The proposed helpers were exercised as in-memory probes against a fake /proc root
(no source edits). Load-bearing source for `P1M1T3S1/PRP.md`.

## 1. The defect, exactly (focus.py today)

- `focused_tmux(window, fronts)` (:161-171): returns the **FIRST** attached client for which
  `is_descendant(front.client_pid, window["pid"])` holds — `tmux list-clients` order (client creation),
  not focus. Two tmux sessions attached in two splits of ONE terminal (same window pid) → always the first.
- `resolve(window, fronts, servers)` (:290-313): in the bare-terminal/GUI leg takes the first FOREGROUND
  nvim among `servers` descending from the window pid, else `max(cands, key=pid)` — a guess when two nvims
  sit under one terminal (splits/tabs).
- `is_descendant(pid, ancestor)` (:116-124) walks UPWARD via `_ppid` per pid — there is NO child enumerator.
- `hyprctl -j activewindow` yields ONE pid per Wayland window (Decision 3 / the bug report) — so ancestry alone
  cannot split two children of the same terminal.

## 2. The design (Decision 3 verbatim → code), PROBED

### (a) `PROC_ROOT = "/proc"` — a MODULE constant read at call time (probe-caught decision)
`descendants()` and everything above it read `<PROC_ROOT>/<pid>/stat` so tests do
`monkeypatch.setattr(focus, "PROC_ROOT", str(tmp_path))`. **Probe finding:** with the root as a function
*default parameter*, `nvim_processes()` silently consulted the REAL /proc and returned `[]` in the fake-tree
test. The constant must be looked up at call time inside the function (module global), never defaulted per call.

### (b) `descendants(ancestor: int, *, max_procs: int = 4096) -> set[int]`
ONE `os.listdir(PROC_ROOT)` pass over numeric entries, reading `<pid>/stat`, parsing ppid with the
SAME split-after-last-`)` rule as `_ppid` (comm may contain spaces/parens — probed with `nvim (x)`), building
`kids: dict[ppid -> [pid]]`, then BFS from `ancestor`. Skips: non-numeric names (`cpuinfo`), unparseable/garbage
stat, unreadable (dead) pids. `max_procs` caps how many stat files are read (4096). Missing ancestor → `set()`.
NEVER raises. Probe: tree 100→{200,300}, 200→{201,202}, 300→{301}, 999 unrelated → `descendants(100) ==
{200,300,201,202,301}`; `descendants(200) == {201,202}`; `descendants(999) == set()`; `descendants(12345) ==
set()`; `max_procs=1` → `set()` (bounded); garbage stat skipped without raising.

### (c) `tmux_focus(window=None, fronts=None) -> tuple[str, TmuxFront | None]`
```
window = window if window is not None else focused_window()
if not window: return "none", None
if fronts is None: fronts = tmux_clients()
hits = [f for f in fronts if is_descendant(f.client_pid, window["pid"])]   # per-client, _ppid-patchable
return ("single", hits[0]) if len(hits) == 1 else ("ambiguous", None) if hits else ("none", None)
```
WHY per-client `is_descendant` and not `descendants(window_pid)`: (1) the contract's MOCKING list names
`focus._ppid` — only on the path if `is_descendant` stays; (2) the EXISTING `test_focused_tmux_is_the_client_
under_the_window_pid` patches `_ppid` only and passes `fronts` — it stays GREEN UNCHANGED (probe re-ran its
four scenarios through the new functions: W→FRONT, ancestor→FRONT, unrelated→None, None window→None);
(3) a handful of clients needs no /proc sweep. The BUG-003 case: two clients under one pid →
`("ambiguous", None)`.
`focused_tmux(window=None, fronts=None)` becomes the wrapper: `state, front = tmux_focus(...)`; return the
front ONLY when `state == "single"`. (Consumers keep working: `TmuxBackend._pane()` → None ⇒ keystroke
fallback into the focused window ALREADY falls out; the daemon seed probe → None ⇒ no seed.)

### (d) `nvim_processes(window_pid: int) -> list[int]`
`sorted(descendants(window_pid))` filtered by `_proc_comm_tty(pid)[0].startswith("nvim")`; a pid whose
`_proc_comm_tty` raises OSError (dead) is skipped. Sorted ⇒ deterministic. Probe: `{201:"nvim (x)",
202:"nvim"(dead), 301:"bash"}` → `[201]`; on the real /proc for a pid with no nvim children → `[]`, no raise.

### (e) `Surface` + `resolve()` ordering
`Surface` gains a trailing defaulted field `detail: str | None = None` — every existing 4-arg constructor
stays valid (probe: `Surface("generic", w, None, None).detail is None`).
```
window = ... ; state, front = tmux_focus(window, fronts) if window else ("none", None)
if state == "ambiguous": return Surface("ambiguous", window, None, None, detail="tmux")     # BEFORE anything else
servers = ... (if None: nvim_servers())
if front is not None: …existing pane-tty → nvim / tmux… (a tty match is EXACT → never ambiguous inside tmux)
if window:
    if len(nvim_processes(window["pid"])) > 1:                                          # BEFORE the nvim-by-server leg
        return Surface("ambiguous", window, None, None, detail="nvim")
    …existing cands / foreground / newest…
return Surface("generic", window, None, None)
```
`detail` tokens are fixed and text-free: `"tmux"` / `"nvim"`. T4.S1 later inserts `nvim-unreachable`
(exactly one nvim descendant, no socket) between the >1 check and the `cands` leg.

## 3. Existing tests — census (what stays green, what needs ONE additive line)

- `test_focused_tmux_is_the_client_under_the_window_pid` (:37) — stays green UNCHANGED (probe-verified; `_ppid`
  patch is still the seam).
- `test_resolve_nvim_by_pane_tty_then_tmux_then_ancestry_then_generic` (:146) — stays green on this machine
  (real `/proc` has no nvim children under pid 4009566), BUT the new `nvim_processes(4009566)` call would sweep
  the REAL /proc (up to 4096 stat reads) during a unit test — non-hermetic and slow. Add ONE line inside that
  test after the `_ppid` patch: `monkeypatch.setattr(focus, "nvim_processes", lambda pid: [])` — a surgical
  insertion at ~:156, textually DISJOINT from T2.S2's END-of-file append, so the shared file merges cleanly.
- All other tests untouched. Baseline 23 passed.

## 4. New tests (append at END under a banner; T2.S2 appends its `private_tmux` fixture + 2 tests too)

1. `test_descendants_bfs_over_a_fake_proc_root(tmp_path, monkeypatch)` — the probe tree incl. a comm with a
   space+paren, a non-numeric entry, a garbage stat; the exact sets above; `max_procs` bound; missing ancestor.
2. `test_tmux_focus_none_single_ambiguous(monkeypatch)` — `_ppid` patch; two clients under one pid →
   `("ambiguous", None)`; one → `("single", front)`; none → `("none", None)`; no window → `("none", None)`;
   the wrapper returns the front only for "single".
3. `test_nvim_processes_are_the_nvim_descendants(monkeypatch, tmp_path)` — fake `PROC_ROOT` + `_proc_comm_tty`
   map (one dead pid raises OSError → skipped; `nvim (x)` counts) → sorted `[201]`.
4. `test_resolve_refuses_ambiguous_targets(monkeypatch)` — (a) two tmux clients under the window →
   `kind == "ambiguous"`, `detail == "tmux"`, `tmux is None`, `nvim is None` — even when a server would match a
   pane tty; (b) no tmux + `nvim_processes` → two pids → `kind == "ambiguous"`, `detail == "nvim"`, `nvim is None`
   (no server picked); (c) `Surface("generic", w, None, None).detail is None` (default keeps constructors valid).

## 5. Scope / parallel / downstream

- Files: `voice_typing/focus.py` (PROC_ROOT, descendants, tmux_focus, focused_tmux wrapper, nvim_processes,
  Surface.detail, resolve ordering, Mode A docstrings) + `tests/test_focus.py` (append 4 tests + the one
  additive hermeticity line). DOCS: none (README limitation = T6.S1).
- Parallel T2.S2 edits ONLY `tests/test_focus.py` (appends `private_tmux` + 2 tests) — append-only discipline;
  the one mid-file insertion is disjoint from an END append.
- Downstream: T3.S2 reworks `TmuxBackend._pane()` explicitly on `tmux_focus` (the None-fallback already falls
  out via the wrapper); T3.S3 makes `ctl._hotkey_nvim` REFUSE on `kind == "ambiguous"` — today an "ambiguous"
  surface falls into `kind != "nvim"` → returns None → **toggle** (so T3.S3 is REQUIRED for the hotkey path;
  this task must not touch ctl.py); T4.S1 adds `nvim-unreachable` in the slot after the >1 check.
- Verify: `timeout 120 .venv/bin/python -m pytest tests/test_focus.py -q` (bash 180) → green (23 + new + T2.S2's).

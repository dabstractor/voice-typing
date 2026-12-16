# PRP — P1.M1.T3.S2: TmuxBackend keystroke fallback when the tmux target is ambiguous

## Goal

**Feature Goal**: Make `TmuxBackend` **never address a guessed tmux pane**. When the focus router reports
the tmux target as ambiguous (two or more tmux clients under the ONE pid Hyprland reports for a split/
tabbed terminal window — BUG-003), `type_text` and `press_backspace` must use the keystroke fallback
(`_WtypeWithFallback`: keystrokes land in the focused split — the correct target) instead of pasting into
/ backspacing the first-listed client's pane. The ambiguity is logged clearly **once per transition** (not
per delta). The single-target paste argv stays byte-identical, and fallback-on-failure is kept.

**Deliverable** (1 source file + 1 test file edited; no new files):
1. `voice_typing/typing_backends.py` — `TmuxBackend.__init__` gains a keyword-only `focus_state` seam
   (default: new module-level `_tmux_focus()` → `focus.tmux_focus()` at call time); `_pane()` keeps the
   existing `focused_tmux` seam as the **sole pane source** and consults `focus_state` only to classify a
   `None` as `'ambiguous'` (→ one rate-limited WARNING) vs `'none'` (silent); `self._ambiguity_logged`
   transition flag; Mode A docstrings (class + `_pane`).
2. `tests/test_typing_backends.py` — APPEND six tests under a banner + ONE additive hermeticity line in the
   existing `:213` test (no assertion changed).

**Success Definition**:
- (a) `focus.tmux_focus()` → `('ambiguous', None)` (and `focused_tmux()` → `None`): `type_text("x")` →
  exactly `("wtype","-d","12","--","x")`; `press_backspace(4)` → exactly `("wtype","-d","12") + ("-k",
  "Backspace",)*4`. **No** `tmux load-buffer` / `paste-buffer` / `send-keys` argv is ever recorded.
- (b) Exactly ONE `"tmux target ambiguous"` WARNING per ambiguous transition; three deltas → one line;
  a later `'none'`/`'single'` re-arms it; `'none'` logs nothing.
- (c) The pane can ONLY come from the `focused_tmux` seam: a classifier returning `('single', B)` while
  the seam returns front `A` → pane `%A`; a classifier returning `('single', X)` while the seam returns
  `None` → keystrokes (never `%X`). The classifier cannot address a pane.
- (d) A raising classifier is swallowed → keystrokes, no crash (same posture as a raising probe today).
- (e) `test_auto_tmux_paste_into_the_focused_pane_else_keystrokes` (:213-:236),
  `test_auto_tmux_failure_falls_back_once_per_call` (:238), `test_auto_probe_bug_never_blocks_typing`
  (:249) pass with their assertions UNCHANGED (the first gains one hermeticity line).
- (f) `timeout 120 .venv/bin/python -m pytest tests/test_typing_backends.py -q` (bash-tool 180) → 0 failures
  (48 baseline + 6 new = 54).
- (g) `git diff --name-only` == `{voice_typing/typing_backends.py, tests/test_typing_backends.py}`.

> **PROBE-VALIDATED (this PRP's research):** the exact `_pane()` algorithm below was executed against a
> stand-in `focus.tmux_focus` and verified for all six properties — ambiguous → keystrokes only; one
> WARNING per transition; the pane always from the seam; a `'single'` classifier + `None` seam →
> keystrokes; a raising classifier → keystrokes; `none` silent + re-arm on return to ambiguous.

## User Persona

**Target User**: the opt-in `backend="auto"` user with a split/tabbed terminal (kitty/WezTerm/Ghostty/foot)
running two tmux sessions in one window. **Use Case**: they focus split B and dictate; today every delta is
pasted into split A's session and a Rev-3 rewind (`send-keys BSpace`) deletes characters in a pane the
engine never typed. After: plain keystrokes reach the focused split and the journal says why (one line).
**Pain Points Addressed**: BUG-003 — "dictated words are pasted into the non-focused session (and the Rev-3
backspace rewinds can delete characters in a pane the engine never typed)". PRD §4.8.1 C: "output may reach
only that draft, never the newly focused target"; acceptance #14: "no writes to any other target".

## Why

- **Ancestry cannot disambiguate.** `hyprctl -j activewindow` yields ONE pid per Wayland window; every
  split's tmux client is a child of that pid. The old `focused_tmux` returned the FIRST attached client in
  `list-clients` order (client creation, not focus) — a guess. S1 (P1.M1.T3.S1, the parallel contract)
  replaces the guess with `tmux_focus()` → `'none' | 'single' | 'ambiguous'` and makes `focused_tmux()` a
  wrapper that returns a front ONLY when `'single'`. This task is the consumer half: the backend must treat
  anything but `'single'` as "no pane" and say so.
- **Keystrokes are the correct fallback.** With no trustworthy pane, the only safe target is the window
  that actually has keyboard focus — which is exactly what `_WtypeWithFallback` does. The bug report's
  recommendation: "refuse (visibly) when more than one tmux client … is a descendant of the focused
  window pid instead of guessing."
- **The existing tests pin the seam, not the function.** All three current tmux tests patch
  `focus.focused_tmux` via `make_backend(OutputConfig(backend="auto"))`. A naive "switch `_pane()` to
  `tmux_focus()`" would make them call the REAL router (hyprctl + the user's real tmux server) and ignore
  the patch → red/flaky on a dev box. The design keeps `focused_tmux` as the pane source, so they stay
  green with zero assertion edits.
- **Scope discipline.** Only `TmuxBackend` + its tests. `focus.py` is S1's; `ctl._hotkey_nvim` is T3.S3's;
  the daemon's seed probe (daemon.py:1243 `focus.focused_tmux()`) already gets `None` on ambiguity through
  S1's wrapper — no seed, nothing to do. DOCS: none (README limitation text is T6.S1).

## What

`_pane()` returns a pane id only from a non-`None` front supplied by the `focused_tmux` seam; when the
front is `None` it asks the new `focus_state` seam whether the state is `'ambiguous'` and, if so, logs ONE
WARNING per transition before returning `None`. `type_text`/`press_backspace` are unchanged: `None` pane →
`self._fallback` (keystrokes). Fallback-on-failure unchanged.

### Success Criteria

- [ ] `TmuxBackend.__init__(fallback=None, *, resolve=None, runner=None, focus_state=None)` — `focus_state`
      keyword-only, LAST, default the module-level `_tmux_focus` (calls `focus.tmux_focus()` at call time).
- [ ] `_tmux_focus` module function exists next to `_focused_tmux` (same call-time-import idiom).
- [ ] Ambiguous (`tmux_focus` → `('ambiguous', None)`, seam → `None`): only wtype argv for both
      `type_text` and `press_backspace`; zero tmux argv.
- [ ] One `"tmux target ambiguous"` WARNING per transition (3 deltas → 1); `'none'` silent; re-armed after
      a pane/`'none'`.
- [ ] Pane provenance: seam front wins over a classifier front; classifier `'single'` + seam `None` → None.
- [ ] Raising classifier → keystrokes; raising seam → keystrokes with the existing "tmux focus probe raised".
- [ ] The three existing tmux tests pass UNCHANGED (one added hermeticity line in the :213 test).
- [ ] `timeout 120 .venv/bin/python -m pytest tests/test_typing_backends.py -q` → 54 passed; diff == 2 files.

## All Needed Context

### Context Completeness Check

_Pass._ The exact new `_pane()`, constructor, module seam and docstrings are given verbatim and were
executed as a probe; the three existing tests that constrain the design are quoted with line numbers and
their seams; the recorder fixture's API (`argvs`, `calls`, `raise_on`) is documented; S1's interface is
pinned by its PRP (with a Task 0 gate since it lands in parallel); every gate is hermetic (no compositor,
tmux, nvim, or subprocess). Pure stdlib.

### Documentation & References

```yaml
# MUST READ — the probed design, the seam-vs-classifier hazard, the hermeticity analysis, the test list
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T3S2/research/tmux_ambiguous_fallback_design.md
  why: "§2 live code with line numbers (constructor seams, _pane, the two fallback blocks, make_backend).
        §3 the three existing tests and WHY a naive switch to tmux_focus() breaks them. §4 the locked design
        D1-D5 (seam = pane source; classifier explains None; once-per-transition log; kw-only last param;
        fallback-on-failure untouched). §5 hermeticity of the default classifier + the one additive line."
  critical: "D1 is load-bearing: the PANE may only come from the focused_tmux seam (front.pane_id); the
            classifier can only turn a None into a LOG LINE, never into a pane."

# THE UPSTREAM CONTRACT — S1 (parallel; provides focus.tmux_focus and the focused_tmux wrapper)
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T3S1/PRP.md
  why: "Defines `tmux_focus(window=None, fronts=None) -> ('none'|'single'|'ambiguous', front|None)` and
        `focused_tmux()` as a wrapper returning the front only when 'single' (None otherwise). Its
        Integration Points: 'P1.M1.T3.S2 (TmuxBackend): _pane() switches to tmux_focus() and logs the
        ambiguous state explicitly; the keystroke fallback already falls out via the wrapper returning None.'"
  critical: "S1 was NOT on disk at research time (grep tmux_focus focus.py → absent). Task 0 gates on it.
            NOTE the deliberate refinement: this task keeps focused_tmux as the PANE source (so the three
            existing tests stay green) and uses tmux_focus only to CLASSIFY a None — same outcome S1 wants
            ('never addresses a guessed pane'), without breaking the pinned seam."

# THE DECISION (the contract's source)
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/focus_router.md
  why: "Decision 3: three states; 'never guess'; TmuxBackend falls back to keystrokes (which reach the
        focused split) on ambiguity."

# THE FILE TO EDIT
- file: voice_typing/typing_backends.py
  why: "TmuxBackend :260-328 (class docstring :260-274; __init__ :276-284; _pane :287-293; type_text
        :295-313; press_backspace :315-328); make_backend :336-355 (builds TmuxBackend(fallback=…));
        _focused_tmux :363-367 (the call-time-import idiom to mirror for _tmux_focus)."
  pattern: "Constructor seams are keyword-only injectable callables bound to module-level default functions
            that import `focus` INSIDE the call (so `monkeypatch.setattr(focus, 'tmux_focus', …)` is seen).
            _pane() wraps every probe in try/except Exception with a WARNING — 'a probe bug must never
            block typing'."
  gotcha: "`self._resolve` defaults to the module-level `_focused_tmux` FUNCTION (not focus.focused_tmux
           directly) — tests patch `focus.focused_tmux` and the indirection looks it up at call time.
           Mirror exactly for `_tmux_focus`. Do NOT import focus at module top (import purity)."

# THE TEST FILE (append-only + one additive line)
- file: tests/test_typing_backends.py
  why: "48 tests, all green at baseline. `recorder` fixture :96-100 (wraps `_Recorder` :56-88: `.argvs`
        list of tuples, `.calls` [(argv, kwargs)], `.raise_on(argv0, exc)`, `.calls.clear()`); it patches
        `subprocess.run` so no real keystroke/tmux is ever spawned. Existing tmux tests :213/:238/:249 patch
        `focus.focused_tmux` and build via make_backend(OutputConfig(backend='auto'))."
  pattern: "Append a banner section at END: 'BUG-003 / P1.M1.T3.S2 — ambiguous tmux target → keystroke
            fallback'. Build backends with make_backend(...auto) (real seams) and patch BOTH
            `focus.focused_tmux` and `focus.tmux_focus`; use caplog at WARNING on logger 'voice_typing.typing_backends'."
  gotcha: "The file imports `from voice_typing import focus` and `typing_backends as tb_mod` at top — reuse
           them; do not add imports beyond what the banner needs (`logging` is already imported)."

# THE OTHER CONSUMERS (read-only — they define what must keep working)
- file: voice_typing/daemon.py
  why: ":1243 `front = focus.focused_tmux()` — the tmux pane-seed probe (behind tmux_pane_seed, T1.S2).
        With S1's wrapper it is None on ambiguity → no seed. Nothing to change here."
- file: voice_typing/ctl.py
  why: "`_hotkey_nvim` → focus.resolve(); the 'ambiguous' surface refusal is T3.S3 — NOT this task."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/typing_backends.py   # TmuxBackend :260-328; _pane :287-293 (None ⇒ fallback already);        ← EDIT
#                                 # _focused_tmux :363-367 (call-time focus import); make_backend :351 'auto'.
voice_typing/focus.py             # focused_tmux :162 (S1, parallel, adds tmux_focus + wrapper).           (read-only)
voice_typing/daemon.py            # :1243 seed probe via focused_tmux (None ⇒ no seed).                    (read-only)
tests/test_typing_backends.py     # 48 green; recorder fixture :96; tmux tests :213/:238/:249.             ← EDIT (append + 1 line)
# No README change (DOCS: none; T6.S1 owns router docs). No ctl.py (T3.S3). No new files.
```

### Desired Codebase tree with files to be changed

```bash
voice_typing/typing_backends.py   # EDIT TmuxBackend: +focus_state kw-only seam, +_tmux_focus module fn,
#                                 # _pane() ambiguity classification + once-per-transition WARNING, docstrings.
tests/test_typing_backends.py     # APPEND 6 tests (banner at END); INSERT 1 hermeticity line in the :213 test.
# Nothing else.
```

### Known Gotchas of our Codebase & Library Quirks

```python
# CRITICAL #1 — THE PANE COMES ONLY FROM THE focused_tmux SEAM. _pane() must keep `front = self._resolve()`
# and return `front.pane_id` solely for a non-None front. The new focus_state classifier may ONLY decide
# whether a None is LOGGED as ambiguous — it must never yield a pane. (Probe #2/#3: a classifier claiming
# 'single' with front B while the seam says A → %A; classifier 'single' + seam None → keystrokes.)

# CRITICAL #2 — DO NOT SWITCH _pane() TO tmux_focus() FOR THE PANE. The three existing tmux tests patch
# `focus.focused_tmux`; a tmux_focus-based pane lookup would call the REAL router (hyprctl + the user's real
# tmux server) and ignore the patch → red/flaky. Keeping the seam is what makes ":212-:236 stay green" true.

# CRITICAL #3 — focus_state IS KEYWORD-ONLY AND LAST. Signature:
#   def __init__(self, fallback=None, *, resolve=None, runner=None, focus_state=None)
# make_backend calls TmuxBackend(fallback=_WtypeWithFallback()) — must stay valid. Default = the module-level
# `_tmux_focus` FUNCTION (call-time `from voice_typing import focus; return focus.tmux_focus()`), mirroring
# `_focused_tmux` — never `focus.tmux_focus` bound at import (import purity + patchability).

# CRITICAL #4 — BOTH PROBES ARE GUARDED. A raising seam already logs "tmux focus probe raised" + None. A
# raising classifier is treated as 'none' (silent) — never a crash, never a WARNING storm. (Probe #4.)

# CRITICAL #5 — LOG ONCE PER TRANSITION. Streaming emits a delta every ~150 ms; a WARNING per delta is the
# journal-storm class BUG-001/T2.S3 fought. `self._ambiguity_logged` (False in __init__): set True when the
# WARNING fires; reset False whenever _pane() returns a pane OR sees a non-ambiguous state. (Probe #1/#5/#6:
# 3 deltas → 1 line; none → 0 lines; back to ambiguous → 1 new line.)

# CRITICAL #6 — THE WARNING TEXT IS FIXED AND TEXT-FREE: "tmux target ambiguous (two or more tmux clients
# under the focused window); using keystrokes into the focused window". No pids, pane ids, or recognized
# text (the same no-echo discipline as the cancel/focus code).

# GOTCHA #7 — EMPTY TEXT / n<=0 SHORT-CIRCUIT BEFORE _pane() (probe-verified): `type_text("")` and
# `press_backspace(0)` never probe. Keep the early returns where they are (first lines of both methods).

# GOTCHA #8 — FALLBACK-ON-FAILURE STAYS BYTE-IDENTICAL. The two `except (CalledProcessError, OSError,
# TimeoutExpired)` blocks (:306-313, :323-328) are untouched; test_auto_tmux_failure_falls_back_once_per_call
# pins ["tmux","wtype","tmux","wtype"].

# GOTCHA #9 — S1 LANDS IN PARALLEL. Task 0 gates on `grep -c '^def tmux_focus' voice_typing/focus.py` ≥ 1.
# If absent, STOP and report (do not author focus.py). The daemon seed probe needs nothing from this task.

# GOTCHA #10 — ONE HERMETICITY LINE IN THE :213 TEST. Its second leg sets `state["front"] = None` and
# expects wtype argv; with this task the None leg reaches the DEFAULT classifier → the real `tmux_focus()`.
# On a dev box with Hyprland that may run `tmux list-clients` against the user's real server (read-only, but
# non-hermetic; on a tmux-less CI it is 'none'). Add right after the `focused_tmux` patch (:218):
#   monkeypatch.setattr(focus, "tmux_focus", lambda *a, **k: ("none", None))  # BUG-003: hermetic classifier
# No assertion changes.

# GOTCHA #11 — FULL PATHS + two timeouts: `timeout 120 .venv/bin/python -m pytest tests/test_typing_backends.py -q`
# (bash-tool 180). pytest only (no ruff/mypy). Never bare python/pytest/uv. No compositor/tmux needed.
```

## Implementation Blueprint

### Data models and structure

No config/schema change. One new keyword-only constructor seam (`focus_state: Callable[[], tuple[str,
object | None]] | None`), one boolean transition flag (`_ambiguity_logged`), one module-level default
function (`_tmux_focus`). The state vocabulary is S1's: `'none' | 'single' | 'ambiguous'`.

### Implementation Tasks (ordered by dependencies — TDD)

```yaml
Task 0: PREREQUISITE GATE — S1 has landed
  - RUN: grep -c '^def tmux_focus' voice_typing/focus.py ; grep -c 'return front if state == "single"' voice_typing/focus.py
  - EXPECT: both ≥ 1. Else STOP and report "P1.M1.T3.S1 not landed" (do not author focus.py).

Task 1: WRITE THE FAILING TESTS FIRST — tests/test_typing_backends.py (APPEND at END) + the one hermeticity line
  - (1a) INSERT in test_auto_tmux_paste_into_the_focused_pane_else_keystrokes, right after
         `monkeypatch.setattr(focus, "focused_tmux", lambda: state["front"])` (:218):
        monkeypatch.setattr(focus, "tmux_focus", lambda *a, **k: ("none", None))  # BUG-003: hermetic classifier
  - (1b) APPEND at END of file:
        # === BUG-003 / P1.M1.T3.S2: an ambiguous tmux target uses keystrokes, never a guessed pane ==========
        _AMBIG = "tmux target ambiguous"


        def _amb_backend(monkeypatch, *, seam_front, focus_state):
            """make_backend('auto') with BOTH focus seams patched: focused_tmux (pane source) + tmux_focus."""
            monkeypatch.setattr(focus, "focused_tmux", lambda: seam_front)
            monkeypatch.setattr(focus, "tmux_focus", lambda *a, **k: focus_state)
            return make_backend(OutputConfig(backend="auto"))


        def test_ambiguous_tmux_target_uses_keystrokes_not_a_guessed_pane(recorder, monkeypatch):
            """Two tmux clients under ONE window pid: no load-buffer/paste-buffer/send-keys; wtype only."""
            b = _amb_backend(monkeypatch, seam_front=None, focus_state=("ambiguous", None))
            b.type_text("hello")
            b.press_backspace(4)
            assert recorder.argvs == [
                ("wtype", "-d", "12", "--", "hello"),
                ("wtype", "-d", "12", "-k", "Backspace", "-k", "Backspace", "-k", "Backspace", "-k", "Backspace"),
            ]
            assert not any(argv[0] == "tmux" for argv in recorder.argvs)


        def test_ambiguous_backspace_never_sends_tmux_send_keys(recorder, monkeypatch):
            """The destructive half of BUG-003: a Rev-3 rewind must not BSpace a pane the engine never typed."""
            b = _amb_backend(monkeypatch, seam_front=None, focus_state=("ambiguous", None))
            b.press_backspace(9)
            assert recorder.argvs == [("wtype", "-d", "12") + ("-k", "Backspace",) * 9]


        def test_ambiguous_warning_is_logged_once_per_transition(recorder, monkeypatch, caplog):
            state = {"s": ("ambiguous", None)}
            b = _amb_backend(monkeypatch, seam_front=None, focus_state=None)
            monkeypatch.setattr(focus, "tmux_focus", lambda *a, **k: state["s"])
            with caplog.at_level(logging.WARNING, logger="voice_typing.typing_backends"):
                b.type_text("a"); b.type_text("b"); b.type_text("c")      # 3 deltas, still ambiguous
                assert sum(_AMBIG in r.getMessage() for r in caplog.records) == 1
                state["s"] = ("none", None); b.type_text("d")               # left ambiguity: silent, re-arms
                state["s"] = ("ambiguous", None); b.type_text("e")          # ambiguous again: ONE new line
                assert sum(_AMBIG in r.getMessage() for r in caplog.records) == 2
            assert recorder.argvs == [("wtype", "-d", "12", "--", t) for t in "abcde"]


        def test_none_state_is_silent(recorder, monkeypatch, caplog):
            b = _amb_backend(monkeypatch, seam_front=None, focus_state=("none", None))
            with caplog.at_level(logging.WARNING, logger="voice_typing.typing_backends"):
                b.type_text("x")
            assert recorder.argvs == [("wtype", "-d", "12", "--", "x")]
            assert not any(_AMBIG in r.getMessage() for r in caplog.records)


        def test_pane_comes_from_the_seam_never_from_the_classifier(recorder, monkeypatch):
            a = focus.TmuxFront(1, "a", "%A", None, "zsh", 0, 0)
            other = focus.TmuxFront(2, "b", "%B", None, "zsh", 0, 0)
            # The classifier claims a DIFFERENT single client: the seam's front is the pane.
            b = _amb_backend(monkeypatch, seam_front=a, focus_state=("single", other))
            b.type_text("x")
            assert recorder.argvs == [("tmux", "load-buffer", "-"), ("tmux", "paste-buffer", "-d", "-t", "%A")]
            # The classifier claims 'single' but the seam says None: keystrokes, never %B.
            recorder.calls.clear()
            b = _amb_backend(monkeypatch, seam_front=None, focus_state=("single", other))
            b.type_text("y")
            assert recorder.argvs == [("wtype", "-d", "12", "--", "y")]


        def test_focus_state_classifier_bug_never_blocks_typing(recorder, monkeypatch, caplog):
            def boom():
                raise RuntimeError("classifier")
            b = _amb_backend(monkeypatch, seam_front=None, focus_state=None)
            monkeypatch.setattr(focus, "tmux_focus", boom)
            with caplog.at_level(logging.WARNING, logger="voice_typing.typing_backends"):
                b.type_text("x")                     # must not raise
            assert recorder.argvs == [("wtype", "-d", "12", "--", "x")]
  - RUN — EXPECT EXACTLY 1 RED / 5 GREEN at baseline (this is the correct TDD starting point):
        timeout 120 .venv/bin/python -m pytest tests/test_typing_backends.py -q -k "ambiguous or once_per_transition or none_state or never_from_the_classifier or classifier_bug"
    WHY only one is red: the baseline `_pane()` returns None the moment the `focused_tmux` seam returns
    None and NEVER consults any classifier. So the keystroke-only argv (tests 1, 2), the silent `none`
    (test 4), the seam-wins provenance (test 5 — the classifier is never invoked) and the raising
    classifier (test 6 — likewise never invoked) all pass UNMODIFIED. The ONE red is
    `test_ambiguous_warning_is_logged_once_per_transition`: it needs the new WARNING, which does not exist
    yet. Treat the 5 green tests as REGRESSION PINS: they must STILL be green after Task 2 (they prove the
    fallback/probe behavior was not broken), and the 1 red must turn green. Do NOT alter any test to force
    a failure.

Task 2: EDIT voice_typing/typing_backends.py
  - (2a) Class docstring — extend the paragraph "When a tmux client running under the FOCUSED Hyprland
    window owns the keyboard (focus.focused_tmux: an ANCESTRY match …)" with (Mode A):
        The pane comes ONLY from focus.focused_tmux(), which returns a front ONLY when exactly ONE tmux
        client runs under the focused window pid. With two or more (splits/tabs of ONE terminal: BUG-003)
        the target is AMBIGUOUS and no pane is ever guessed: text and backspaces go to the injected
        keystroke fallback (which lands in the focused split — the correct target) and ONE WARNING per
        transition is logged. focus_state (default focus.tmux_focus) is consulted only to classify a None
        as 'ambiguous' vs 'none'; it can never supply a pane.
    and the "Constructor seams" sentence → "Constructor seams (unit tests inject): resolve() ->
    focus.TmuxFront | None (default focus.focused_tmux), focus_state() -> (state, front) (default
    focus.tmux_focus; used only to explain a None), and runner (default subprocess.run)."
  - (2b) __init__ → verbatim:
        def __init__(
            self,
            fallback: "TypingBackend | None" = None,
            *,
            resolve: Callable[[], object | None] | None = None,
            runner: Callable[..., Any] | None = None,
            focus_state: "Callable[[], tuple[str, object | None]] | None" = None,
        ) -> None:
            self._fallback = fallback if fallback is not None else _WtypeWithFallback()
            self._resolve = resolve if resolve is not None else _focused_tmux
            self._runner = runner if runner is not None else subprocess.run
            # BUG-003 / P1.M1.T3.S2: classifies a None front as 'ambiguous' vs 'none' (never yields a pane).
            self._focus_state = focus_state if focus_state is not None else _tmux_focus
            self._ambiguity_logged = False   # one WARNING per ambiguous transition, not per delta
  - (2c) _pane → verbatim (PROBE-VALIDATED):
        def _pane(self) -> str | None:
            """The focused client's pane id, or None (-> keystroke fallback). NEVER a guessed pane (BUG-003).

            The pane comes only from the resolve seam (focus.focused_tmux), which yields a front ONLY when
            exactly one tmux client runs under the focused window pid. On None, focus_state says why:
            'ambiguous' (two or more clients under ONE window pid — splits/tabs) logs ONE WARNING per
            transition; 'none' is silent. A raising probe or classifier means "not tmux-focused".
            """
            try:
                front = self._resolve()
            except Exception:  # noqa: BLE001 — a probe bug must never block typing
                logger.warning("tmux focus probe raised", exc_info=True)
                return None
            if front is not None:
                self._ambiguity_logged = False
                return front.pane_id
            try:
                state, _front = self._focus_state()
            except Exception:  # noqa: BLE001 — a classifier bug must never block typing either
                state = "none"
            if state == "ambiguous":
                if not self._ambiguity_logged:
                    logger.warning(
                        "tmux target ambiguous (two or more tmux clients under the focused "
                        "window); using keystrokes into the focused window"
                    )
                    self._ambiguity_logged = True
            else:
                self._ambiguity_logged = False
            return None
  - (2d) Module-level default, right AFTER `_focused_tmux` (same idiom):
        def _tmux_focus() -> "tuple[str, object | None]":
            """Default focus_state seam of TmuxBackend: focus.tmux_focus() -> ('none'|'single'|'ambiguous', front).

            Bound at CALL time so tests can patch focus.tmux_focus; consulted only to CLASSIFY a None
            front (BUG-003 / P1.M1.T3.S2) — the pane itself always comes from the resolve seam."""
            from voice_typing import focus

            return focus.tmux_focus()
  - DO NOT: change type_text/press_backspace bodies or their except blocks; change make_backend; import
    focus at module top; return a pane from the classifier; log per delta; touch focus.py/ctl.py/daemon.py.

Task 3: VERIFY — `timeout 120 .venv/bin/python -m pytest tests/test_typing_backends.py -q` → 54 passed.
  If committing: "P1.M1.T3.S2: BUG-003 — TmuxBackend never addresses a guessed pane: ambiguous focus →
  keystroke fallback (once-per-transition WARNING); focus_state seam; tests".
```

### Implementation Patterns & Key Details

```python
# PATTERN 1 — seam is the pane source; classifier only explains a None (CRITICAL #1/#2):
front = self._resolve()                      # focus.focused_tmux (S1 wrapper: front only when 'single')
if front is not None:
    self._ambiguity_logged = False
    return front.pane_id                     # the ONLY place a pane id is produced
state, _front = self._focus_state()          # ('ambiguous', None) | ('none', None) | ('single', front-ignored)
# → ONE WARNING per transition on 'ambiguous'; None either way → self._fallback (keystrokes)

# PATTERN 2 — call-time binding (import purity + patchability), mirroring _focused_tmux:
def _tmux_focus():
    from voice_typing import focus
    return focus.tmux_focus()

# PATTERN 3 — unchanged delivery: None pane → keystrokes; tmux op failure → keystrokes once (byte-identical).
```

### Integration Points

```yaml
UPSTREAM CONSUMED — P1.M1.T3.S1 (parallel): focus.tmux_focus() and the focused_tmux() wrapper.
  This task is the backend consumer: 'ambiguous' → keystrokes + one WARNING. Task 0 gates on S1.

DOWNSTREAM — P1.M1.T3.S3 (voicectl hotkey): refuses focus.resolve() kind 'ambiguous' (ctl.py) — disjoint.
  P1.M1.T6.S1 (router docs): documents the "two tmux sessions in one terminal → keystrokes" behavior.

UNCHANGED: focus.py (S1), daemon.py (:1243 seed probe → None on ambiguity via the wrapper → no seed),
  ctl.py (T3.S3), make_backend, _WtypeWithFallback, every other backend, README (DOCS: none).
```

## Validation Loop

> Full paths; two timeouts (inner `timeout 120`, bash-tool 180). pytest only (no ruff/mypy). The recorder
> fixture mocks `subprocess.run`; both focus seams are patched — NO compositor, tmux, nvim, or real keystroke.

### Level 1: The edits landed (and only where intended)

```bash
cd /home/dustin/projects/voice-typing
grep -nE 'focus_state|_tmux_focus|_ambiguity_logged|tmux target ambiguous' voice_typing/typing_backends.py
.venv/bin/python -m py_compile voice_typing/typing_backends.py tests/test_typing_backends.py && echo "L1 PASS: compiles"
.venv/bin/python - <<'PY'
import inspect
from voice_typing import typing_backends as tb
p = inspect.signature(tb.TmuxBackend.__init__).parameters
assert list(p) == ["self", "fallback", "resolve", "runner", "focus_state"], list(p)
assert p["focus_state"].kind is inspect.Parameter.KEYWORD_ONLY and p["focus_state"].default is None
assert p["resolve"].kind is inspect.Parameter.KEYWORD_ONLY and p["runner"].kind is inspect.Parameter.KEYWORD_ONLY
assert callable(tb._tmux_focus) and callable(tb._focused_tmux)
from voice_typing.config import OutputConfig
assert isinstance(tb.make_backend(OutputConfig(backend="auto")), tb.TmuxBackend)   # make_backend still valid
print("L1 PASS: signature (focus_state kw-only, last), _tmux_focus present, make_backend('auto') OK")
PY
grep -c '^from voice_typing import focus\|^import voice_typing.focus' voice_typing/typing_backends.py   # 0 — no module-top focus import
```

### Level 2: The new tests + the whole file (existing tests UNCHANGED)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_typing_backends.py -q -k "ambiguous or once_per_transition or none_state or never_from_the_classifier or classifier_bug" 2>&1 | tail -3
timeout 120 .venv/bin/python -m pytest tests/test_typing_backends.py -q 2>&1 | tail -3
# Expected: 6 new pass; FULL file 54 passed (48 baseline + 6). The three pre-existing tmux tests must be
# green with their assertions untouched (verify: git diff tests/test_typing_backends.py shows exactly ONE
# added line above the END banner — the hermeticity line — and no '-' lines inside any test body).
git diff tests/test_typing_backends.py | grep -E '^-' | grep -vE '^---' || echo "L2 PASS: no deleted lines in the test file"
```

### Level 3: The behavioral proof (hermetic inline — the research probe, post-fix)

```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python - <<'PY'
import subprocess
from voice_typing import focus, typing_backends as tb
from voice_typing.config import OutputConfig
rec = []
subprocess.run = lambda argv, **kw: (rec.append(tuple(argv)), subprocess.CompletedProcess(args=list(argv), returncode=0))[1]
A = focus.TmuxFront(1, "a", "%A", None, "zsh", 0, 0); B = focus.TmuxFront(2, "b", "%B", None, "zsh", 0, 0)
def build(seam, state):
    focus.focused_tmux = lambda: seam; focus.tmux_focus = lambda *a, **k: state
    rec.clear(); return tb.make_backend(OutputConfig(backend="auto"))
b = build(None, ("ambiguous", None)); b.type_text("x"); b.press_backspace(2)
assert rec == [("wtype","-d","12","--","x"), ("wtype","-d","12","-k","Backspace","-k","Backspace")], rec
b = build(A, ("single", B)); b.type_text("y")          # classifier disagrees: the SEAM's pane wins
assert rec == [("tmux","load-buffer","-"),("tmux","paste-buffer","-d","-t","%A")], rec
b = build(None, ("single", B)); b.type_text("z")       # classifier 'single', seam None: keystrokes, never %B
assert rec == [("wtype","-d","12","--","z")], rec
print("L3 PASS: ambiguous -> keystrokes; pane from the seam only; classifier never addresses a pane")
PY
```

### Level 4: Scope guards

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only    # == voice_typing/typing_backends.py + tests/test_typing_backends.py
git diff --exit-code -- voice_typing/focus.py voice_typing/daemon.py voice_typing/ctl.py README.md voice_typing/config.py \
  && echo "L4 PASS: consumers/README/config untouched" || echo "L4 NOTE: focus.py may be S1's parallel edit — not this task's"
git diff voice_typing/typing_backends.py | grep -E '^-' | grep -vE '^---' | grep -E 'except|fallback\.(type_text|press_backspace)|send-keys|load-buffer|paste-buffer' \
  && echo "L4 FAIL: a fallback/tmux delivery line was changed" || echo "L4 PASS: delivery + fallback-on-failure lines untouched"
grep -c 'return focus\.tmux_focus()' voice_typing/typing_backends.py   # exactly 1 — the single call site, inside _tmux_focus only
# (Count the CALL SITE, not the bare substring: the verbatim _tmux_focus DOCSTRING legitimately mentions
#  `focus.tmux_focus()` too, so a plain `grep -c 'tmux_focus()'` reads 2 = 1 docstring + 1 call — that is
#  the expected file, not a mistake. The pane must never be looked up via tmux_focus() in _pane().)
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: `focus_state` kw-only + last; `_tmux_focus` present; `make_backend('auto')` still builds; no module-top focus import; compiles.
- [ ] L2: 6 new tests green; full file 54 passed; the three pre-existing tmux tests green with no deleted lines in the test file.
- [ ] L3: inline proof — ambiguous → keystrokes only; seam's pane wins over the classifier; classifier `'single'` + seam None → keystrokes.
- [ ] L4: diff == 2 files; no delivery/fallback line changed; `tmux_focus()` referenced only in `_tmux_focus`.

### Feature Validation
- [ ] Ambiguous target: `type_text`/`press_backspace` → wtype argv only; zero tmux argv (no paste into, no BSpace into, a guessed pane).
- [ ] ONE `"tmux target ambiguous"` WARNING per transition; `'none'` silent; re-armed after a pane/`'none'`.
- [ ] Pane provenance: only a non-None `focused_tmux` front yields a pane; the classifier can never address one.
- [ ] Raising seam or classifier → keystrokes, no crash; empty text / n≤0 never probe.
- [ ] Single-target argv unchanged (`load-buffer -`, `paste-buffer -d -t`, `send-keys … BSpace`); fallback-on-failure once per call.

### Code Quality / Scope Validation
- [ ] Seams keyword-only and call-time bound (mirrors `_focused_tmux`); no new imports at module top; no new dependency.
- [ ] No focus.py / ctl.py / daemon.py / make_backend / README changes (S1 / T3.S3 / T6.S1).
- [ ] Test file is append-only plus exactly one hermeticity line; no existing assertion modified.

### Documentation & Deployment
- [ ] Mode A docstrings (class + `_pane` + `_tmux_focus`) state the ambiguity rule, the fallback target, and once-per-transition logging. DOCS: none (no README).

---

## Anti-Patterns to Avoid

- ❌ Don't look the pane up through `tmux_focus()` — the three existing tests patch `focused_tmux`; keep the seam as the pane source. (CRITICAL #1/#2.)
- ❌ Don't let the classifier return a pane (a `'single'` classifier + `None` seam must mean keystrokes). (CRITICAL #1.)
- ❌ Don't log per delta — one WARNING per ambiguous transition (journal storms are the BUG-001/T2.S3 class). (CRITICAL #5.)
- ❌ Don't add `focus_state` positionally or before `runner` — keyword-only, LAST; `make_backend` must stay valid. (CRITICAL #3.)
- ❌ Don't bind `focus.tmux_focus` at import time or import `focus` at module top — call-time import inside `_tmux_focus`. (CRITICAL #3.)
- ❌ Don't change `type_text`/`press_backspace` bodies, their `except` blocks, or `make_backend`. (Gotcha #8.)
- ❌ Don't put pids/pane ids/recognized text in the WARNING. (CRITICAL #6.)
- ❌ Don't edit focus.py (S1), ctl.py (T3.S3), daemon.py, or README (T6.S1); don't skip the Task-0 gate.
- ❌ Don't alter any existing assertion; don't run pytest without both timeouts; don't invent ruff/mypy gates.

---

## Confidence Score

**9.5/10** for one-pass implementation success. The exact `_pane()` algorithm was **executed as a probe**
against a stand-in `tmux_focus` and verified for all six properties, including the two that a naive
implementation gets wrong (keeping the `focused_tmux` seam as the pane source so the three pinned tests stay
green; making the classifier incapable of addressing a pane). The constructor/typing-on-failure code that
must stay byte-identical is enumerated with line numbers and guarded by an L4 grep. The −0.5 is the
dependency on S1 landing first (Task 0 gates it; S1's wrapper already makes the `None` leg behave today)
and the small chance a reviewer "simplifies" `_pane()` back to a single `tmux_focus()` call — which the
existing tests and the L2 no-deleted-lines check catch immediately.

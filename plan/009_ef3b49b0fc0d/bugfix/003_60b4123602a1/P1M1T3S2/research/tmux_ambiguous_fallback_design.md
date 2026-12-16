# T3.S2 research — TmuxBackend keystroke fallback when the tmux target is ambiguous

## 1. Inputs consumed (contracts, verified)

- **S1 (P1.M1.T3.S1, parallel — NOT on disk at research time; `grep tmux_focus focus.py` → absent)**:
  adds `focus.tmux_focus(window=None, fronts=None) -> ('none'|'single'|'ambiguous', front|None)` and reduces
  `focused_tmux()` to a wrapper returning the front ONLY when `'single'` (None otherwise, incl. ambiguous).
  Its Integration Points name this task: "`_pane()` switches to `tmux_focus()` and logs the 'ambiguous'
  state explicitly; the keystroke fallback already falls out via the wrapper returning None."
- architecture/focus_router.md Decision 3 (quoted in S1's PRP): the three states + "never guess".
- The item contract: `_pane()` returns None whenever `tmux_focus()` is not 'single' → keystroke fallback;
  keep fallback-on-failure; tests in tests/test_typing_backends.py patch `focus.tmux_focus`/`focused_tmux`;
  single → paste argv unchanged (:212-:236 stay green). DOCS: none.

## 2. Live code (typing_backends.py, HEAD 05a562c)

- `TmuxBackend.__init__(fallback=None, *, resolve=None, runner=None)` (:276-284): `self._resolve` defaults to
  the module-level `_focused_tmux` (:363-367) which imports `focus` and calls `focus.focused_tmux()` —
  **bound at CALL time** (probe: patching `focus.focused_tmux` after construction is seen). `self._runner`
  defaults to `subprocess.run`.
- `_pane()` (:287-293): `front = self._resolve()` in `try/except Exception` → `logger.warning("tmux focus
  probe raised", exc_info=True)` + `return None`; else `front.pane_id if front is not None else None`.
- `type_text` (:295-313): empty → return; `pane = self._pane()`; None → `self._fallback.type_text(text)`;
  else `tmux load-buffer -` + `tmux paste-buffer -d -t <pane>` under `_runner`; on
  `(CalledProcessError, OSError, TimeoutExpired)` → WARNING + `self._fallback.type_text(text)`.
- `press_backspace` (:315-328): `n<=0` → return; same shape with `tmux send-keys -t <pane> BSpace…`.
- `make_backend(OutputConfig(backend="auto"))` → `TmuxBackend(fallback=_WtypeWithFallback())` (:351-352).
- Probes: empty text / n≤0 short-circuit BEFORE `_pane()` (no probe at all); a raising resolve seam →
  fallback with one WARNING; constructor seams `resolve`/`runner`/`fallback` are injectable.

## 3. The existing tests that MUST stay green UNMODIFIED (tests/test_typing_backends.py, 48 passed)

All three tmux tests patch **`focus.focused_tmux`** — NOT `tmux_focus`:
- :213 `test_auto_tmux_paste_into_the_focused_pane_else_keystrokes` — `lambda: state["front"]` (front, then
  None → wtype argv). Pins the single-pane argv EXACTLY: `load-buffer -`, `paste-buffer -d -t %12`,
  `send-keys -t %12 BSpace BSpace`, and the fallback `("wtype","-d","12","--","world")` / `-k Backspace`×3.
- :238 `test_auto_tmux_failure_falls_back_once_per_call` — front patched; `recorder.raise_on("tmux", …)`.
- :249 `test_auto_probe_bug_never_blocks_typing` — `focused_tmux` raises → wtype only.
They build the backend via `make_backend(OutputConfig(backend="auto"))` (real `_focused_tmux` seam).

**THE HAZARD (probe-confirmed reasoning):** if `_pane()` simply switched to `focus.tmux_focus()`, these three
tests would call the REAL `tmux_focus` → `focused_window()` → `hyprctl` on the developer's desktop (non-
hermetic, machine-dependent) and ignore the `focused_tmux` patch → RED or flaky. The item says ":212-:236
stay green" — so the implementation must keep honoring the `focused_tmux` seam for the PANE decision.

## 4. Design (locked)

**D1 — `_pane()` keeps `self._resolve()` (the `focused_tmux` seam) as the PANE source, and adds a separate
ambiguity classifier consulted ONLY to explain/confirm a `None`.** New constructor seam
`focus_state: Callable[[], tuple[str, object|None]] | None = None` (default: the module-level `_tmux_focus`
which calls `focus.tmux_focus()` at call time). Algorithm:

```
front = self._resolve()                      # existing seam; None on none/ambiguous (S1 wrapper)
if front is not None:
    return front.pane_id                     # single — unchanged argv
state = self._focus_state() (guarded)        # 'none' | 'ambiguous' (or '' if the classifier raises)
if state == "ambiguous":
    logger.warning("tmux target ambiguous (two or more tmux clients under the focused window); "
                   "using keystrokes into the focused window")   # once per transition, not per delta
return None
```

Why this shape: (a) the three existing tests never reach the classifier with a non-None front, and when
they DO reach it (front=None case at :229) the default classifier would call the real `tmux_focus` → to
keep that hermetic, **the default classifier is itself guarded** (`except Exception → "none"`) AND the
backend treats a classifier that raises as `'none'`; additionally the real `tmux_focus()` is hermetic-safe
because S1's `focused_window()` swallows a missing hyprctl (`_run` returns None → `('none', None)`).
PROBE-CHECK: `focus.focused_window()` uses `_run` which never raises (returns None on failure) → on a
box without Hyprland the default classifier returns `'none'` without touching anything dangerous. (Verified
in §5.) So even the unpatched default is safe; the existing tests stay green with zero edits.
(b) A pane can ONLY ever come from `front.pane_id` with a non-None front — and S1 guarantees the wrapper
never returns a front when ambiguous. **TmuxBackend never addresses a guessed pane.**

**D2 — "Ambiguous" log is rate-limited to once per transition.** Streaming sends a delta every ~150 ms; a
WARNING per delta is exactly the journal-storm class BUG-001/T2.S3 fought. Keep `self._ambiguity_logged:
bool`; set True when the WARNING fires; reset to False whenever `_pane()` returns a pane or sees `'none'`.
So: one line when the target becomes ambiguous, silence while it stays so, re-arm on change.

**D3 — `focus_state` is a KEYWORD-ONLY constructor param appended LAST** (after `runner`), so
`TmuxBackend(fallback=…)` (make_backend) and every existing positional/kw call stay valid. The
module-level default `_tmux_focus()` mirrors `_focused_tmux()` (call-time import of `focus` so tests patch
`focus.tmux_focus`).

**D4 — Fallback-on-failure is untouched.** The `except (CalledProcessError, OSError, TimeoutExpired)` →
fallback blocks stay byte-identical (:306-313, :323-328). `test_auto_tmux_failure_falls_back_once_per_call`
stays green.

**D5 — Mode A docstrings** (DOCS: none = no README; class + `_pane` docstrings updated): the class docstring
currently says "focus.focused_tmux: an ANCESTRY match" — extend with the ambiguity rule and the fallback
target (keystrokes land in the focused split — the correct target).

## 5. Hermeticity verification of the default classifier (probe)

`focus.focused_window()` → `_run([...hyprctl...])`; `_run` catches `OSError`/`CalledProcessError` and
returns None → `focused_window()` returns None → `tmux_focus(window=None)` → S1 returns `('none', None)`.
On this dev box hyprctl EXISTS but may return a window (a real Hyprland session) — then `tmux_clients()`
would run `tmux list-clients` against the user's REAL tmux server: a read-only probe, but non-hermetic.
Therefore the NEW tests ALWAYS patch `focus.tmux_focus` (never rely on the default), and — for the existing
`:229` None-leg — the default classifier is only reached AFTER `focused_tmux` returned None; with S1's
wrapper that is the real probe. To make the existing test fully hermetic regardless of desktop state, the
PRP adds ONE additive hermeticity line to that test (patch `focus.tmux_focus` → `('none', None)`), which
does not alter any assertion. (Task 3b.)

## 6. Tests to ADD (banner at END of tests/test_typing_backends.py)

Use the `recorder` fixture + `monkeypatch.setattr(focus, "tmux_focus", …)` and `focused_tmux`:
1. `test_ambiguous_tmux_target_uses_keystrokes_not_a_guessed_pane` — `tmux_focus` → `('ambiguous', None)`,
   `focused_tmux` → None: type_text + press_backspace produce ONLY wtype argv; NO `tmux load-buffer` /
   `paste-buffer` / `send-keys` anywhere; the exact `-k Backspace`×n argv.
2. `test_ambiguous_warning_is_logged_once_per_transition` (caplog) — 3 deltas → exactly ONE "ambiguous"
   WARNING; then `tmux_focus` → `('single', front)` + `focused_tmux` → front → paste argv; back to
   ambiguous → ONE new WARNING.
3. `test_pane_never_comes_from_the_classifier` — classifier says `('single', FRONT_B)` but the `focused_tmux`
   seam returns a DIFFERENT front A → pane is A's (the seam is the pane source); classifier `('single', X)`
   with seam None → None (keystrokes). Proves the classifier can't address a pane.
4. `test_focus_state_classifier_bug_never_blocks_typing` — classifier raises → keystrokes, no crash.
5. `test_none_state_is_silent` — `('none', None)` → keystrokes with NO ambiguity WARNING.
6. `test_ambiguous_backspace_never_sends_tmux_send_keys` — the destructive case from the bug report.

## 7. Scope

IN: typing_backends.py (TmuxBackend.__init__, _pane, `_tmux_focus` module fn, docstrings),
tests/test_typing_backends.py (append + 1 hermeticity line). OUT: focus.py (S1), ctl.py (T3.S3),
daemon.py seed probe (:1243 — already None on ambiguity via the wrapper), README (T6.S1), make_backend.

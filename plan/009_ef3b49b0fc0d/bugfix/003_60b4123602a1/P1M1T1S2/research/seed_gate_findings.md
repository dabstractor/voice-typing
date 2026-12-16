# Research Note: gating the tmux pane seed behind tmux_pane_seed (P1.M1.T1.S2)

**Status:** EMPIRICALLY VERIFIED against the live repo at HEAD `cb7e4b0`. S1 (P1.M1.T1.S1) was **NOT yet landed** at research time (`config.py:273-276` still maps `tmux → auto`; no `tmux_pane_seed` key exists). This PRP consumes S1's CONTRACT; Task 0 verifies it landed.

## §1. The daemon seam (the edit site) — live, line-verified

`voice_typing/daemon.py:1544-1550` (ctor):
```python
        # 2026-11-30 focus seed probe: with backend "auto" a plain start/toggle seeds the first
        # decode with the focused tmux pane's text up to the caret (the §4.8.1 A context prompt,
        # delivered with ZERO keystrokes). None for every other backend; `seed_probe` injects.
        self._seed_probe = (
            seed_probe if seed_probe is not None
            else (_tmux_seed_probe if cfg.output.backend == "auto" else None)
        )
```
→ becomes `... if cfg.output.backend == "auto" and cfg.output.tmux_pane_seed else None`. The `seed_probe` injection branch stays first (tests inject through it). This is the ONLY `backend == "auto"` consumer in daemon.py (grep-verified: :96 is a docstring; :1549 is the gate).

`_tmux_seed_probe` (:1234-1246): lazy `focus` import; `focused_tmux()` → `tmux_text_before_caret(front)`; swallow-all → None. No change (BUG-002's cut correctness is P1.M1.T2, not here).

`_start_probed` (:4542-4563): `if self._seed_probe is None: return self._start_fenced(None, ...)` — the no-probe path ALREADY arms unseeded with ONE fenced call. So gating the ctor to `None` makes every plain `start`/`toggle` take exactly that branch — no `_start_probed` logic change, only its DOCSTRING (currently says "With backend 'auto' and a tmux client … the pane text … seeds" → must say opt-in, off by default, reads terminal output). Callers :4497/:4540 → `_start_probed(streaming=...)` unchanged.

**Why ctor-level gating suffices:** `_seed_probe` is the single source; `_start_probed` is its only reader; the evdev/cancel/disarm paths never consult it. `backend='auto'` WITHOUT the key ⇒ `_seed_probe is None` ⇒ `_start_fenced(None)` ⇒ no `tmux capture-pane`, no `focused_tmux()` call at all.

## §2. Test inventory (live)

**tests/test_daemon_focus_seed.py** (6 tests) — harness `_daemon(probe)` builds `VoiceTypingDaemon.__new__(...)` and ASSIGNS `d._seed_probe = probe` directly. It therefore **never exercises the ctor gate**. The contract asks the seeding cases to set `cfg.output.tmux_pane_seed = True` on "the fake cfg" — but there is NO cfg in this harness (the daemon is built without `__init__`). So the realign is: (a) leave the `__new__` behavioral tests as they are (they pin `_start_probed`'s contract, independent of config); (b) ADD a ctor-gate test that constructs a REAL daemon through the normal ctor (via test_daemon's hermetic `_make_daemon(cfg=...)`) and asserts `_seed_probe` is None / set per the key. The contract's "no-probe case covers backend='auto' without the key" maps to this new ctor test. (Do not force a cfg onto the `__new__` harness — it would be dead state.)

**tests/test_typing_backends.py** — `:205 test_legacy_tmux_config_resolves_to_the_focus_router` asserts `cfg.backend == "auto"` and `TmuxBackend` → FLIP to legacy `tmux → YdotoolBackend` (S1's contract). The `test_auto_*` argv pins (:212-246, :248, :255) already construct `OutputConfig(backend="auto")` → `TmuxBackend` with the exact paste argv — they ARE the "'auto' → TmuxBackend (argv unchanged)" pin; verify they stay green (they need no edit). The `recorder` fixture (:96) is the argv recorder.

**ctl.py:630** (`_build_parser` epilog, line 26 of the 605-655 window): `"itself; every other window is a plain toggle (tmux paste + pane seed, or keystrokes).\n"` → rewrite per contract. Grep for any other "pane seed" mention in ctl.py/daemon docstrings.

## §3. S1's contract consumed (not re-implemented)

- `OutputConfig.tmux_pane_seed: bool = False` (after `delivery`); bool TypeError guard; `True` + non-`auto` backend → ValueError naming both keys; legacy `tmux → ydotool`; `auto` stays allowed. S1 also extends `test_config_repo_default` (28→29 keys) + config.toml. S2 touches NONE of these.
- Consequence for S2's test: the ctor-gate test's `auto` + `tmux_pane_seed=True` config is constructible ONLY after S1 lands (Task 0 verifies `grep -n 'tmux_pane_seed' voice_typing/config.py`).

## §4. Fakes available (MOCKING line)

`tests/test_daemon.py`: `_make_daemon(cfg=...)` (hermetic via `hermetic_cfg`; `_StubRecorder`, `_FakeBackend`, `_ok_probe`) — constructing with `backend="auto"` builds a real `TmuxBackend(fallback=_WtypeWithFallback())` via `make_backend` (pure object construction; no subprocess at construction — TmuxBackend spawns only on `type_text`). The ctor-gate test must NOT arm (no `_start`), only inspect `d._seed_probe`. Alternatively pass `backend=_FakeBackend()` to `_make_daemon` so no TmuxBackend is even built — cleaner.

## §5. Downstream
- **P1.M1.T2** (probe correctness, BUG-002): operates on `focus.tmux_text_before_caret` + proves it on a private tmux server — unaffected by the gate (they test the probe function directly).
- **P1.M1.T6.S1** (README alignment): owns README de-recommendation; S2 owns only the ctl.py epilog + daemon docstrings.
- AGENTS.md: `timeout 120 .venv/bin/python -m pytest tests/test_daemon_focus_seed.py tests/test_typing_backends.py -q` with bash 180 (the contract's verify line); never run the daemon/tmux.

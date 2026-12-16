# PRP — P1.M1.T1.S2: Gate the tmux pane seed behind `tmux_pane_seed` and realign consumers

## Goal

**Feature Goal**: Make the daemon's tmux pane-seed probe **opt-in**: `VoiceTypingDaemon._seed_probe` is `_tmux_seed_probe` ONLY when `cfg.output.backend == "auto" AND cfg.output.tmux_pane_seed` (S1's new key); `backend="auto"` without the key arms with NO probe (`_start_fenced(None)` — no `tmux capture-pane`, no focus lookup). Realign the consumers to BUG-001's restored contract: flip the typing-backends pin (legacy `tmux → YdotoolBackend`; `auto → TmuxBackend` argv unchanged), add the missing **ctor-gate** test (today none exists — the focus-seed harness bypasses the ctor), and rewrite the two docstrings + the `voicectl` epilog that still promise an always-on pane seed (Mode A: opt-in, reads terminal output, off by default).

**Deliverable**: Four files: `voice_typing/daemon.py` (the :1547-1550 gate + the :1544 comment + the `_start_probed` docstring), `voice_typing/ctl.py` (all THREE stale "pane seed" mentions: the `toggle` help :20-21, the epilog :630, the `_hotkey_nvim` comment :825), `tests/test_typing_backends.py` (:205 flip + keep the `auto` argv pins), `tests/test_daemon_focus_seed.py` (+ ctor-gate tests). No config/README/focus.py changes (S1 / T6 / T2 own those).

**Success Definition**: (a) `backend="auto"` + `tmux_pane_seed=False` (or absent) → `d._seed_probe is None`; `backend="auto"` + `tmux_pane_seed=True` → `d._seed_probe is _tmux_seed_probe`; any non-`auto` backend → `None` (S1 rejects the `True`+non-auto combination at load, so that case is unreachable by construction); (b) `_start_probed()` with no probe still produces exactly one `_start_fenced(None)` (the existing `__new__` tests unchanged-green); (c) `tests/test_typing_backends.py`: legacy `tmux` → `YdotoolBackend` (no `TmuxBackend`); `auto` → `TmuxBackend` with the exact paste argv pins unchanged; (d) `timeout 120 .venv/bin/python -m pytest tests/test_daemon_focus_seed.py tests/test_typing_backends.py -q` green (bash 180); (e) only the four files change.

## User Persona

**Target User**: (1) The operator who chose `backend="auto"` for the focus router but does NOT want their terminal screen (prompts, command output) silently fed to the decoder — the PRD (§4.8.1 A) forbids reading terminal output for the seed by default; (2) the power user who explicitly wants the pane seed and now sets `tmux_pane_seed = true`.

**Use Case**: `backend = "auto"` (paste into the focused tmux pane) → a plain `voicectl toggle` arms with NO seed; the pane seed happens only when `tmux_pane_seed = true` is also set. Legacy `backend = "tmux"` → ydotool keystrokes (S1), never the router.

**Pain Points Addressed**: BUG-001's part (2) — "with that backend every PLAIN start/toggle silently seeds the ASR prompt with `tmux capture-pane` of the focused pane — i.e. the pane's terminal output" — contradicts PRD "Ordinary starts do not inherit an editor seed" / "Do not read … terminal output … for the seed".

## Why

- **S1 provides the key; S2 wires it.** S1 (P1.M1.T1.S1) adds `OutputConfig.tmux_pane_seed: bool = False` with the cross-field rule (`True` requires `backend="auto"`), retargets legacy `tmux → ydotool`, and keeps `auto` allowed as an explicit opt-in (architect Decision 1). The daemon is the ONLY consumer of the key: `daemon.py:1547-1550` gates `_seed_probe` on `backend == "auto"` alone today — S2 adds the `and cfg.output.tmux_pane_seed`.
- **Ctor-level gating is sufficient and minimal.** `_seed_probe` has exactly one reader (`_start_probed`, :4550) whose `None` branch already performs the plain unseeded arm; no other code path consults it. Gating at construction means a non-opted `auto` daemon never calls `focused_tmux()`/`capture-pane` at all.
- **The consumers are stale against BUG-001's restored mapping.** `test_typing_backends.py:205` still pins `tmux → auto/TmuxBackend` (S1 flips the config; this pin must follow or it goes red); the daemon comment (:1544), `_start_probed`'s docstring (:4543), and `ctl.py`'s epilog ("tmux paste + pane seed, or keystrokes") still describe an always-on seed.
- **A ctor-gate test is genuinely missing.** `tests/test_daemon_focus_seed.py` builds the daemon via `__new__` and assigns `_seed_probe` directly — it pins `_start_probed`'s behavior but can NEVER catch a regression in the ctor gate. S2 adds the real-constructor assertions.

## What

One boolean conjunct in the daemon ctor gate; the flipped/added tests; three doc rewrites. No behavior change for `backend != "auto"`, no change to `_tmux_seed_probe` (BUG-002 = P1.M1.T2), no change to `TmuxBackend`/`make_backend`.

### Success Criteria

- [ ] `daemon.py` ctor: `self._seed_probe = seed_probe if seed_probe is not None else (_tmux_seed_probe if cfg.output.backend == "auto" and cfg.output.tmux_pane_seed else None)`; the injection branch stays first.
- [ ] `daemon.py:1544` comment + `_start_probed` docstring rewritten: opt-in (`output.tmux_pane_seed = true`, requires `backend="auto"`), reads the focused pane's terminal output before the caret, OFF by default (PRD §4.8.1 A).
- [ ] `tests/test_daemon_focus_seed.py`: new ctor-gate tests via a REAL daemon (`_make_daemon`-style, fake recorder/backend/mic; no arm) asserting `_seed_probe` None for `auto` without the key, `_tmux_seed_probe` for `auto` + key, None for `wtype`/`ydotool`/`null`; the injected `seed_probe=` param still wins. Existing `__new__` behavioral tests unchanged.
- [ ] `tests/test_typing_backends.py:205` flipped: legacy `tmux` → `YdotoolBackend` (rename the test + cite the PRD output scope); the `test_auto_*` argv pins unchanged-green.
- [ ] `ctl.py`: ALL three "pane seed" mentions rewritten — `:20-21` toggle help (user-visible), `:630` epilog, `:825` comment — so that `grep -n "pane seed" voice_typing/ctl.py` hits ONLY lines containing `tmux_pane_seed=true` (no always-on claim remains).
- [ ] `timeout 120 .venv/bin/python -m pytest tests/test_daemon_focus_seed.py tests/test_typing_backends.py -q` → green (bash 180); `tests/test_daemon.py` stays green (ctor consumers).
- [ ] Only `daemon.py`, `ctl.py`, `test_typing_backends.py`, `test_daemon_focus_seed.py` change.

## All Needed Context

### Context Completeness Check

_Pass._ The exact gate lines, the single-reader proof, the existing harness's ctor-bypass (and why a new ctor test is needed), the pin to flip with the pins to keep, the epilog sentence, S1's contract, and the hermetic construction pattern are all verified below with line numbers.

### Verified Current State (re-verified this session; S1 NOT yet landed — Task 0 checks)

**`voice_typing/daemon.py`:**
- Ctor gate (:1544-1550) — verbatim:
  ```python
          # 2026-11-30 focus seed probe: with backend "auto" a plain start/toggle seeds the first
          # decode with the focused tmux pane's text up to the caret (the §4.8.1 A context prompt,
          # delivered with ZERO keystrokes). None for every other backend; `seed_probe` injects.
          self._seed_probe = (
              seed_probe if seed_probe is not None
              else (_tmux_seed_probe if cfg.output.backend == "auto" else None)
          )
  ```
  ← the ONLY `backend == "auto"` consumer in daemon.py (grep-verified; :96 is a docstring).
- `_tmux_seed_probe` (:1234-1246) — lazy `focus` import; best-effort → None. NO CHANGE.
- `_start_probed` (:4542-4563): docstring "With backend 'auto' and a tmux client under the focused window, the pane text up to the caret seeds the FIRST decode …" ← rewrite; body `if self._seed_probe is None: return self._start_fenced(None, streaming=streaming)` ← unchanged (it IS the unseeded arm). Callers :4497/:4540 unchanged.

**`tests/test_daemon_focus_seed.py`** (6 tests): harness `_daemon(probe)` = `VoiceTypingDaemon.__new__(VoiceTypingDaemon); d._seed_probe = probe; d._start_fenced = fenced` — pins `_start_probed` behavior only. `test_no_probe_is_the_plain_arm` (:31) asserts `calls == [(None, True)]`. NO cfg exists in the harness → the ctor gate is untested today.

**`tests/test_typing_backends.py`:** `:205 test_legacy_tmux_config_resolves_to_the_focus_router` asserts `OutputConfig(backend="tmux").backend == "auto"` and `isinstance(make_backend(cfg), TmuxBackend)` ← FLIP (S1 retargets to ydotool). `:212 test_auto_tmux_paste_into_the_focused_pane_else_keystrokes` pins `make_backend(OutputConfig(backend="auto"))` → argv `[("tmux","load-buffer","-"), ("tmux","paste-buffer","-d","-","%12"), ("tmux","send-keys","-t","%12","BSpace","BSpace")]` then wtype fallback ← KEEP unchanged (this IS the "`auto` → TmuxBackend, argv unchanged" pin). `:248`/`:255` failure-fallback pins ← KEEP. `recorder` fixture (:96) records argvs.

**`voice_typing/ctl.py`** — THREE always-on "pane seed" mentions (grep-verified `grep -n "pane seed" voice_typing/ctl.py` → :21, :630, :825), ALL stale against the opt-in contract and ALL edit sites for S2:
- `:20-21` — the **user-visible `toggle` command help** (shown by `voicectl --help`): `...a tmux pane\n or any other window gets plain toggle (the daemon's "auto" backend: tmux paste +\n pane seed, else keystrokes). ONE key for tmux AND nvim AND everything else` ← rewrite (Mode A).
- `:630` — the `_build_parser` **epilog**: `"itself; every other window is a plain toggle (tmux paste + pane seed, or keystrokes).\n"` ← rewrite (the contract's exact text).
- `:825` — a **code comment** above `_hotkey_nvim()`: `# exactly \`toggle\` (the daemon's "auto" backend routes tmux paste + pane seed itself).` ← rewrite.

**`voice_typing/typing_backends.py:352-353`** (READ-ONLY): `if backend == "auto": return TmuxBackend(fallback=_WtypeWithFallback())`; `ydotool` → `YdotoolBackend(client=YdotoolClient())` (lazy import; no subprocess at construction). `TmuxBackend.__init__` (:276) is a pure object build.

**S1's contract (P1.M1.T1.S1):** `OutputConfig.tmux_pane_seed: bool = False` after `delivery`; bool TypeError guard; `True` + non-`auto` → ValueError naming both; legacy `tmux → ydotool`; `auto` still allowed; config.toml key `false`; `test_config_repo_default` 28→29 keys. S2 touches NONE of those files.

### Documentation & References

```yaml
# THE INPUT CONTRACT (S1 — provides the key S2 wires)
- file: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T1S1/PRP.md
  why: Defines OutputConfig.tmux_pane_seed (bool, default False, requires backend="auto"), the legacy
        tmux→ydotool retarget, and names the daemon gate (daemon.py:1547-1550) as S2's seam.
  critical: "S2 reads cfg.output.tmux_pane_seed ONLY at the daemon ctor gate. If S1 hasn't landed
        (no 'tmux_pane_seed' in config.py), STOP — the input contract is unmet."

# THE DESIGN DECISION
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/focus_router.md
  why: Decision 1(b): pane seed OFF by default behind output.tmux_pane_seed=true requiring
        backend="auto"; (a) legacy tmux → ydotool; (c) README de-recommendation is T6's.
  critical: "Keep 'auto' allowed. Do not edit PRD.md (the header/opt-in-router contradiction is an
        OPEN ITEM for the PRD owner)."

# THE BUG
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/prd_snapshot.md
  why: h2.2/h3.0 BUG-001 part (2): with backend="auto" every plain start/toggle silently seeds from
        tmux capture-pane (terminal output) — vs PRD §4.8.1 A "Do not read … terminal output … for
        the seed" and "Ordinary starts do not inherit an editor seed".
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/system_context.md
  why: Round context (hermetic discipline, the ctor-gate seam, downstream T2/T6 boundaries).

# THE EDIT SITES
- file: voice_typing/daemon.py
  why: :1544-1550 the gate (add `and cfg.output.tmux_pane_seed`); :1544 comment rewrite;
        :4543 _start_probed docstring rewrite. Body of _start_probed and _tmux_seed_probe UNCHANGED.
  gotcha: "Keep `seed_probe if seed_probe is not None` FIRST — the injection seam tests rely on it."
- file: voice_typing/ctl.py
  why: THREE stale always-on "pane seed" mentions — the `toggle` command help :20-21 (user-visible via
        `voicectl --help`), the `_build_parser` epilog :630, and the `_hotkey_nvim` comment :825. Rewrite ALL
        three (Mode A) so `grep -n "pane seed" ctl.py` hits only lines containing `tmux_pane_seed=true`.
        Leaving :20-21 would keep the user-facing help promising an always-on seed — the exact stale claim
        this task removes.
- file: tests/test_typing_backends.py
  why: :205 FLIP (legacy tmux → YdotoolBackend; rename + cite PRD "Current output scope"); :212/:248/:255 KEEP.
  pattern: "`recorder` fixture records argvs; `make_backend(OutputConfig(backend=...))` is the ctor seam."
- file: tests/test_daemon_focus_seed.py
  why: The `__new__` harness (ctor-bypassing) — keep its 6 behavioral tests verbatim; ADD ctor-gate tests
        that construct a real daemon (fake recorder/backend/mic; never arm).
  gotcha: "Constructing with backend='auto' via make_backend builds a real TmuxBackend object — pure
           construction, no subprocess — but pass backend=_FakeBackend() to keep the ctor test about
           the gate only."
- file: tests/test_daemon.py
  why: Source of the hermetic construction pattern (_make_daemon, hermetic_cfg, _StubRecorder,
        _FakeBackend, _ok_probe) to reuse in the ctor-gate tests; also the suite that must stay green.
  pattern: "daemon.VoiceTypingDaemon(cfg, fb, recorder=_StubRecorder(), backend=_FakeBackend(),
            mic_prober=_ok_probe) — no arm, inspect d._seed_probe."

# THIS SUBTASK'S RESEARCH NOTE
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T1S2/research/seed_gate_findings.md
  why: §1 the single-reader proof (why ctor gating suffices); §2 the test inventory incl. the
        ctor-bypass finding; §3 S1's contract; §4 the fake-construction pattern; §5 downstream.
  section: "§1 and §2 are load-bearing."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/daemon.py                 # ctor gate :1544-1550; _tmux_seed_probe :1234; _start_probed :4542-4563  ← EDIT
voice_typing/ctl.py                    # epilog ~:630                                                        ← EDIT
voice_typing/config.py                 # S1's tmux_pane_seed + tmux→ydotool (NOT landed yet)                 ← READ-ONLY (Task 0 check)
voice_typing/typing_backends.py        # make_backend :352 (auto→TmuxBackend, ydotool→YdotoolBackend)       ← READ-ONLY
tests/test_typing_backends.py          # :205 FLIP; :212/:248/:255 KEEP                                       ← EDIT
tests/test_daemon_focus_seed.py        # __new__ harness (6 tests) + NEW ctor-gate tests                      ← EDIT
tests/test_daemon.py                   # hermetic construction pattern (reuse)                                ← READ-ONLY gate
```

### Desired Codebase tree with files to be changed

```bash
voice_typing/daemon.py            # MODIFY: gate += `and cfg.output.tmux_pane_seed`; comment + _start_probed docstring
voice_typing/ctl.py               # MODIFY: epilog sentence
tests/test_typing_backends.py     # MODIFY: :205 flipped to tmux→YdotoolBackend; auto argv pins kept
tests/test_daemon_focus_seed.py   # MODIFY: + ctor-gate tests (real ctor, fakes)
# NOTHING ELSE. config.py/config.toml/test_config*/README/focus.py = S1/T6/T2.
```

### Known Gotchas of our Codebase & Library Quirks

```python
# CRITICAL #1 — S2 DEPENDS ON S1. Task 0: grep -n 'tmux_pane_seed' voice_typing/config.py must hit
# (field + guards). If absent, S1 is still in flight — STOP (do not add the key yourself; that is
# S1's file). Also confirm the legacy retarget landed (config.py `self.backend = "ydotool"`) or the
# :205 flip has nothing to assert.

# CRITICAL #2 — THE `__new__` HARNESS HAS NO CFG. Do NOT bolt a fake cfg onto tests/
# test_daemon_focus_seed.py's `_daemon(probe)` — it assigns `_seed_probe` directly and would never
# read it. The contract's "no probe case covers backend='auto' without the key" is satisfied by a NEW
# real-constructor test, not by editing the existing behavioral tests. Leave those 6 untouched.

# CRITICAL #3 — KEEP THE INJECTION SEAM FIRST. `seed_probe if seed_probe is not None else (...)` — the
# explicit parameter must still win (tests inject through it). Add the conjunct only in the else-branch.

# CRITICAL #4 — DON'T TOUCH _start_probed's BODY OR _tmux_seed_probe. The None-branch already arms
# unseeded via one `_start_fenced(None)`; the probe's cut correctness (BUG-002) is P1.M1.T2's.

# CRITICAL #5 — THE `auto` ARGV PINS ARE THE "argv unchanged" PROOF. test_auto_tmux_paste_into_the_
# focused_pane_else_keystrokes (:212) already constructs OutputConfig(backend="auto") → TmuxBackend
# and pins the exact paste/send-keys argv. Do NOT edit it; just confirm it stays green. The only
# typing-backends edit is the :205 flip.

# CRITICAL #6 — CONSTRUCTOR IS PURE FOR "auto". make_backend("auto") builds TmuxBackend(fallback=
# _WtypeWithFallback()) with NO subprocess (spawns only on type_text). Still, pass backend=_FakeBackend()
# in the ctor-gate tests so the test is about the gate, not the backend.

# GOTCHA #7 — S1 MAKES `True` + NON-AUTO UNREACHABLE (ValueError at load). The ctor-gate test for
# non-auto backends asserts `_seed_probe is None` with tmux_pane_seed defaulting False — do NOT try to
# construct `wtype` + `True` (it raises in S1's __post_init__).

# GOTCHA #8 — DOC REWRITES (Mode A) — ctl.py has THREE stale sites, not one. State opt-in + "reads the
# focused pane's terminal output before the caret" + "off by default (PRD §4.8.1 A)" + requires
# backend="auto". In ctl.py rewrite ALL of: :20-21 (the user-visible `toggle` help — leaving it would
# keep `voicectl --help` promising an always-on seed), :630 (epilog, exact contract text), :825 (comment).
# The acceptance grep `grep -n "pane seed" voice_typing/ctl.py` must hit ONLY lines containing
# `tmux_pane_seed=true`. README is T6's — don't.

# GOTCHA #9 — TIMEOUTS (AGENTS.md): the contract's verify line `timeout 120 .venv/bin/python -m pytest
# tests/test_daemon_focus_seed.py tests/test_typing_backends.py -q` with bash-tool timeout 180; also
# run tests/test_daemon.py (timeout 300) since it constructs daemons through the changed ctor. Never
# the daemon, never tmux, never CUDA suites.
```

## Implementation Blueprint

### Data models and structure

No schema change (S1 owns `OutputConfig.tmux_pane_seed`). The daemon's `_seed_probe` contract narrows: `Callable[[], str|None] | None`, populated from config only when `backend == "auto" and tmux_pane_seed`.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: PRECHECK — S1 landed.
  - RUN: grep -n 'tmux_pane_seed' voice_typing/config.py ; grep -n 'self.backend = "ydotool"' voice_typing/config.py
  - EXPECT: both hit. If not, STOP (Critical #1).

Task 1: EDIT voice_typing/daemon.py — the ctor gate.
  - FIND :1547-1550. REPLACE with:
        self._seed_probe = (
            seed_probe if seed_probe is not None
            else (
                _tmux_seed_probe
                if cfg.output.backend == "auto" and cfg.output.tmux_pane_seed
                else None
            )
        )
  - REWRITE the :1544 comment:
        # Focus seed probe (OPT-IN, P1.M1.T1.S2 / BUG-001): only with backend "auto" AND
        # output.tmux_pane_seed=true does a plain start/toggle seed the first decode with the
        # focused tmux pane's TERMINAL OUTPUT up to the caret (§4.8.1 A context prompt, zero
        # keystrokes). Off by default — ordinary starts never read the pane (PRD §4.8.1 A).
        # None for every other backend/config; the `seed_probe` parameter injects (tests).
  - REWRITE the `_start_probed` docstring (:4543-4549):
        """Plain start/toggle with the (opt-in) focus seed probe. With backend "auto" AND
        output.tmux_pane_seed=true (P1.M1.T1.S2), the focused tmux pane's text up to the caret
        seeds the FIRST decode — best-effort: a probe that is absent, fails, or returns "" arms
        exactly as before (one unseeded fenced start); a seed the recognizer child cannot CONFIRM
        re-arms unseeded (the probe must never refuse an arm). Off by default: with the key unset
        `_seed_probe` is None and this is the plain arm."""
  - Body UNCHANGED.

Task 2: EDIT voice_typing/ctl.py — ALL THREE stale "pane seed" mentions (verify first: `grep -n "pane seed" voice_typing/ctl.py` → :21, :630, :825).
  - (a) :20-21 — the user-visible `toggle` command help. FIND:
            `or any other window gets plain toggle (the daemon's "auto" backend: tmux paste +`
            ` pane seed, else keystrokes). ONE key for tmux AND nvim AND everything else`
        REPLACE the two lines with (keep the surrounding help text + indentation intact):
            `or any other window gets plain toggle (the daemon's "auto" backend: tmux paste or`
            ` keystrokes; pane seed only with tmux_pane_seed=true). ONE key for tmux AND nvim AND everything else`
  - (b) :630 — the `_build_parser` epilog. FIND:
            `"itself; every other window is a plain toggle (tmux paste + pane seed, or keystrokes).\n"`
        REPLACE: `"itself; every other window is a plain toggle (tmux paste or keystrokes; pane seed only with tmux_pane_seed=true).\n"`
  - (c) :825 — the comment above `reply = _hotkey_nvim()`. FIND:
            `# exactly \`toggle\` (the daemon's "auto" backend routes tmux paste + pane seed itself).`
        REPLACE: `# exactly \`toggle\` (the daemon's "auto" backend routes tmux paste itself; pane seed only with tmux_pane_seed=true).`
  - VERIFY: `grep -n "pane seed" voice_typing/ctl.py` → every hit contains `tmux_pane_seed=true`; no always-on claim remains.

Task 3: EDIT tests/test_typing_backends.py — flip :205.
  - REPLACE test_legacy_tmux_config_resolves_to_the_focus_router with:
        def test_legacy_tmux_backend_loads_as_ydotool():
            """BUG-001 / PRD 'Current output scope': legacy backend="tmux" loads as "ydotool" with
            NO tmux operations (never the "auto" focus router / TmuxBackend)."""
            cfg = OutputConfig(backend="tmux")
            assert cfg.backend == "ydotool"
            assert isinstance(make_backend(cfg), YdotoolBackend)
  - KEEP :212 / :248 / :255 verbatim (they pin `auto` → TmuxBackend argv unchanged).

Task 4: EDIT tests/test_daemon_focus_seed.py — add the ctor-gate tests.
  - KEEP the module's 6 `__new__` tests verbatim. ADD (needs the hermetic construction pieces):
        import pytest
        from voice_typing import daemon as _daemon_mod
        from voice_typing.config import VoiceTypingConfig
        from voice_typing.typing_backends import TypingBackend
        from tests.conftest import hermetic_cfg   # or `from conftest import hermetic_cfg` per test_daemon's style
        # minimal fakes mirroring test_daemon's (or import them: import test_daemon as td)
        def _ctor(cfg):
            cfg = hermetic_cfg(cfg)
            fb = _FakeFeedback()          # set_phase/update_partial/record_final/set_listening/notify no-ops
            return _daemon_mod.VoiceTypingDaemon(
                cfg, fb, recorder=_StubRecorder(), backend=_FakeBackend(), mic_prober=lambda: (True, None)
            )
        def test_ctor_auto_without_key_has_no_probe():
            """backend="auto" alone (the default tmux_pane_seed=False) arms UNSEEDED — no pane read."""
            d = _ctor(VoiceTypingConfig.from_toml({"output": {"backend": "auto"}}))
            assert d._seed_probe is None
        def test_ctor_auto_with_key_gets_the_tmux_probe():
            d = _ctor(VoiceTypingConfig.from_toml({"output": {"backend": "auto", "tmux_pane_seed": True}}))
            assert d._seed_probe is _daemon_mod._tmux_seed_probe
        @pytest.mark.parametrize("backend", ["wtype", "ydotool", "null"])
        def test_ctor_non_auto_has_no_probe(backend):
            d = _ctor(VoiceTypingConfig.from_toml({"output": {"backend": backend}}))
            assert d._seed_probe is None
        def test_ctor_injected_probe_wins():
            probe = lambda: "$ x"
            cfg = hermetic_cfg(VoiceTypingConfig())   # wtype: no config probe
            d = _daemon_mod.VoiceTypingDaemon(cfg, _FakeFeedback(), recorder=_StubRecorder(),
                                              backend=_FakeBackend(), mic_prober=lambda: (True, None),
                                              seed_probe=probe)
            assert d._seed_probe is probe
  - PREFER `import test_daemon as td` and reuse `td._FakeFeedback/td._StubRecorder/td._FakeBackend/td._ok_probe`
    (precedent: test_session_recovery imports test_daemon) over redefining fakes. Never arm.
  - Note the ctor's `seed_probe=` kwarg: confirm its exact name in VoiceTypingDaemon.__init__ (:~978) first.

Task 5: VERIFY (gates below). No git commit unless the orchestrator directs. If asked:
  "P1.M1.T1.S2: gate the tmux pane seed behind output.tmux_pane_seed; realign tmux/auto pins + docs".
```

### Implementation Patterns & Key Details

```python
# The whole behavior change is one conjunct at the single construction-time source:
#   before: _tmux_seed_probe if backend == "auto" else None        # every auto arm scrapes the pane
#   after:  _tmux_seed_probe if backend == "auto" and cfg.output.tmux_pane_seed else None
# Why nothing else needs to change: _start_probed (:4550) reads `self._seed_probe is None` and
# performs the plain unseeded arm itself; no other path consults the probe. So `auto` without the
# key ⇒ `_start_fenced(None)` ⇒ zero `focused_tmux()`/`capture-pane` calls.
# Invariants: (1) injected `seed_probe=` still wins; (2) `_tmux_seed_probe`/`_start_probed` bodies
# untouched (BUG-002 = T2); (3) `make_backend("auto")` still builds TmuxBackend with the pinned argv
# — the ROUTER stays; only its SEED becomes opt-in.
```

### Integration Points

```yaml
CONFIG (S1 — READ-ONLY): OutputConfig.tmux_pane_seed (default False; requires backend="auto");
  legacy tmux→ydotool; config.toml key; 29-key drift guard. S2 reads the key at one site.
DAEMON: _seed_probe gate (daemon.py:1547-1550) — consumed by _start_probed (:4550) on every plain
  start/toggle (:4497/:4540). Non-auto backends and non-opted auto: unchanged unseeded arm.
CTL: epilog text only (Mode A). README de-recommendation = P1.M1.T6.S1.
DOWNSTREAM: P1.M1.T2 (BUG-002 cut correctness + private-tmux proof) tests focus.py directly —
  unaffected by the gate. P1.M1.T3 (ambiguous targets) touches focus.py/TmuxBackend — unaffected.
```

## Validation Loop

> AGENTS.md: `timeout 120 .venv/bin/python -m pytest ...` with bash-tool timeout 180 (the contract's numbers); `timeout 300`/bash 360 for test_daemon.py. `.venv/bin/python` full path. No daemon, no tmux server, no CUDA.

### Level 0: S1 landed (precondition)

```bash
cd /home/dustin/projects/voice-typing
grep -n 'tmux_pane_seed' voice_typing/config.py | head -3     # EXPECT: field + guards
grep -n 'self.backend = "ydotool"' voice_typing/config.py      # EXPECT: legacy retarget
# Absent → STOP (S1 in flight).
```

### Level 1: The gate landed (one-off, hermetic)

```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python - <<'PY'
import sys; sys.path.insert(0, "tests")
import test_daemon as td
from voice_typing import daemon as dm
from voice_typing.config import VoiceTypingConfig
def ctor(toml):
    cfg = td.hermetic_cfg(VoiceTypingConfig.from_toml(toml))
    return dm.VoiceTypingDaemon(cfg, td._DaemonFakeFeedback(), recorder=td._StubRecorder(),
                                backend=td._FakeBackend(), mic_prober=td._ok_probe)
assert ctor({"output": {"backend": "auto"}})._seed_probe is None                 # L1a: auto w/o key
assert ctor({"output": {"backend": "auto", "tmux_pane_seed": True}})._seed_probe is dm._tmux_seed_probe  # L1b
for b in ("wtype", "ydotool", "null"):
    assert ctor({"output": {"backend": b}})._seed_probe is None                  # L1c
print("L1 PASS: seed probe is opt-in (auto+key) and None otherwise")
PY
grep -n "and cfg.output.tmux_pane_seed" voice_typing/daemon.py && echo "L1d PASS: conjunct present"
grep -n "pane seed only with tmux_pane_seed=true" voice_typing/ctl.py | wc -l | xargs echo "opt-in mentions:"
# L1e PASS iff the opt-in wording appears at all three sites (:21, :630, :825) → expect 3
# L1f: every remaining "pane seed" hit carries the opt-in qualifier — no always-on claim remains:
test "$(grep -n 'pane seed' voice_typing/ctl.py | grep -vc 'tmux_pane_seed=true')" -eq 0 && echo "L1f PASS: no always-on pane-seed claim in ctl.py" || { echo "L1f FAIL: stale always-on mention(s):"; grep -n 'pane seed' voice_typing/ctl.py | grep -v 'tmux_pane_seed=true'; }
```

### Level 2: The owned suites (the contract's verify line)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_daemon_focus_seed.py tests/test_typing_backends.py -q 2>&1 | tail -4
# bash-tool timeout 180. Expected: all passed — the 6 __new__ tests + 4-6 new ctor tests; the flipped
# :205; the unchanged auto argv pins. If :205 fails with backend == "auto", S1's retarget isn't landed.
```

### Level 3: The ctor consumers stay green + the gate is real (no pane read when not opted in)

```bash
cd /home/dustin/projects/voice-typing
echo "--- test_daemon.py constructs through the changed ctor ---"
timeout 300 .venv/bin/python -m pytest tests/test_daemon.py -q 2>&1 | tail -3      # bash 360
echo "--- behavioral: a non-opted auto daemon never calls the focus probe on a plain start ---"
.venv/bin/python - <<'PY'
import sys; sys.path.insert(0, "tests")
import test_daemon as td
from voice_typing import daemon as dm, focus
from voice_typing.config import VoiceTypingConfig
calls = []
focus.focused_tmux = lambda: calls.append(1) or None          # spy: any probe invocation is recorded
cfg = td.hermetic_cfg(VoiceTypingConfig.from_toml({"output": {"backend": "auto"}}))
d = dm.VoiceTypingDaemon(cfg, td._DaemonFakeFeedback(), recorder=td._StubRecorder(),
                         backend=td._FakeBackend(), mic_prober=td._ok_probe)
d._start_fenced = lambda seed, *, streaming=None: calls.append(("fenced", seed)) or True
d._start_probed()
assert calls == [("fenced", None)], calls          # unseeded arm, zero focus calls
print("L3 PASS: non-opted auto start performs one unseeded fenced arm; focus never consulted")
PY
```

### Level 4: Scope

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only
git diff --name-only | grep -vE 'voice_typing/(daemon|ctl)\.py|tests/test_(typing_backends|daemon_focus_seed)\.py' | grep -E '\.py$|\.toml$|\.md$' && echo "L4 FAIL: out of scope" || echo "L4 PASS: only the 4 files"
git diff voice_typing/config.py voice_typing/typing_backends.py voice_typing/focus.py README.md | grep -q . && echo "L4 FAIL: sibling scope touched" || echo "L4 PASS: config/typing_backends/focus/README untouched"
```

## Final Validation Checklist

### Technical Validation
- [ ] L0: S1 landed (`tmux_pane_seed` field + guards; `tmux → ydotool`).
- [ ] L1: `_seed_probe` None for `auto` without the key / `wtype`/`ydotool`/`null`; `_tmux_seed_probe` for `auto` + key; conjunct present; ALL THREE ctl.py sites (:20-21 help, :630 epilog, :825 comment) rewritten — every `pane seed` hit carries `tmux_pane_seed=true`.
- [ ] L2: `test_daemon_focus_seed.py` + `test_typing_backends.py` green under `timeout 120` (bash 180).
- [ ] L3: `test_daemon.py` green (`timeout 300`); behavioral proof: non-opted `auto` start → one unseeded fenced arm, zero focus calls.
- [ ] L4: only the four files changed; config/typing_backends/focus/README untouched.

### Feature Validation
- [ ] `backend="auto"` without `tmux_pane_seed` arms with NO probe — no `tmux capture-pane`, no focus lookup (PRD §4.8.1 A).
- [ ] `backend="auto"` + `tmux_pane_seed=true` keeps the pane seed (opt-in preserved).
- [ ] Injected `seed_probe=` still wins; `_start_probed`'s unseeded/failed/unconfirmed contract unchanged (6 tests).
- [ ] Legacy `tmux` → `YdotoolBackend` pinned; `auto` → `TmuxBackend` paste argv pinned unchanged.

### Code Quality Validation
- [ ] One conjunct at the single source; `_start_probed`/`_tmux_seed_probe` bodies untouched.
- [ ] Docstrings/comment/epilog (Mode A) state opt-in + terminal-output + off-by-default + requires auto.
- [ ] New tests reuse test_daemon's fakes (precedent) and never arm; the `__new__` harness left verbatim.

### Scope Boundary Validation
- [ ] No config.py/config.toml/test_config*/README/focus.py/typing_backends.py edits (S1/T6/T2/T3).
- [ ] No daemon/tmux/CUDA touched; two-timeout discipline.

### Documentation & Deployment
- [ ] ctl.py epilog + daemon comment + `_start_probed` docstring updated; README is T6's.

---

## Anti-Patterns to Avoid

- ❌ Don't add the `tmux_pane_seed` key or the `tmux → ydotool` retarget yourself — that's S1's `config.py`; Task 0 verifies it landed, otherwise STOP.
- ❌ Don't bolt a fake cfg onto the `__new__` focus-seed harness — it assigns `_seed_probe` directly and would never read it; add real-constructor tests instead (Critical #2).
- ❌ Don't gate on `tmux_pane_seed` alone (a non-auto backend would then get a probe S1 says is impossible — but the ctor should still be safe) — the conjunct requires BOTH `auto` AND the key, mirroring S1's cross-field rule.
- ❌ Don't reorder the injection seam — `seed_probe if seed_probe is not None` stays first.
- ❌ Don't edit `_start_probed`'s body or `_tmux_seed_probe` (BUG-002's cut correctness is P1.M1.T2; the None-branch already arms unseeded).
- ❌ Don't touch the `test_auto_*` argv pins — they are the "auto → TmuxBackend, argv unchanged" proof; only `:205` flips.
- ❌ Don't construct `wtype` + `tmux_pane_seed=True` in a test — S1 rejects it at load (unreachable by design).
- ❌ Don't rewrite only the :630 epilog in ctl.py — the user-visible `toggle` help (:20-21) and the :825 comment ALSO promise an always-on pane seed; all three must carry `tmux_pane_seed=true` or the L1f grep fails and `voicectl --help` keeps lying.
- ❌ Don't edit README (T6) or PRD.md (the header/router contradiction is an OPEN ITEM for the PRD owner).
- ❌ Don't run the daemon, a tmux server, or the CUDA suites; keep `timeout 120`/bash 180 (and 300/360 for test_daemon.py).

---

## Confidence Score

**9.5/10** for one-pass success. The behavior change is a single conjunct at a verified, single-reader construction-time seam (the None-branch already performs the unseeded arm — no `_start_probed` logic change); the pins to flip (:205) and keep (:212/:248/:255) are identified verbatim; the ctor-bypass in the existing focus-seed harness is diagnosed with the correct remedy (real-constructor tests reusing test_daemon's fakes); the doc targets (daemon comment, `_start_probed` docstring, ctl epilog) are quoted; and S1's contract is consumed, not re-implemented. The −0.5: S1 had not landed at research time (Task 0 gates it), and the ctor's `seed_probe=` kwarg name plus test_daemon's exact fake names should be confirmed at edit time (both pinned by grep).

# PRP — P1.M1.T1.S1: Map legacy `backend="tmux"` → `"ydotool"` and add the opt-in `tmux_pane_seed` key

## Goal

**Feature Goal**: Restore the PRD-mandated output-scope mapping at the config boundary — **legacy `output.backend = "tmux"` must load as `"ydotool"` with NO tmux operations** (PRD header "Current output scope", line 5) instead of today's `"auto"` (which builds a `TmuxBackend` doing app-specific `tmux paste-buffer` + a pane seed that scrapes terminal output) — and add a new **opt-in** key `output.tmux_pane_seed: bool = False` that gates the pane seed: `True` with `backend != "auto"` raises an actionable `ValueError` in the existing style. Keep `"auto"` allowed (architect Decision 1: the router stays an explicit, non-recommended opt-in).

**Deliverable**: Three files:
1. `voice_typing/config.py` — `OutputConfig.__post_init__`: legacy `"tmux"` → `"ydotool"` (comment: keeps old configs usable, no tmux route); new field `tmux_pane_seed: bool = False` + validation (genuine bool; `True` requires `backend == "auto"`); updated field comment + error text; docstring comments (Mode A).
2. `config.toml` `[output]` — the backend comment says legacy tmux → ydotool (no "resolves to auto"); add `tmux_pane_seed = false` with a one-line comment (reads the focused tmux pane text before the caret; opt-in; off by default; requires backend="auto").
3. `tests/test_config.py` — flip the `:494` pin (`tmux → auto` → `tmux → ydotool`); add `tmux_pane_seed` cases (default False; bool guard; `True` + `wtype`/`ydotool`/`null` → ValueError naming both keys; `True` + `auto` → loads; legacy `tmux` + `tmux_pane_seed=true` → ValueError since it maps to ydotool); AND `tests/test_config_repo_default.py` — add `"tmux_pane_seed"` to the expected `output` key set (28 → 29 keys) so the drift guard stays green.

**Success Definition**: (a) `from_toml({"output": {"backend": "tmux"}})` → `backend == "ydotool"` and `type(make_backend(cfg.output)).__name__ != "TmuxBackend"`; (b) `VoiceTypingConfig().output.tmux_pane_seed is False`; (c) `tmux_pane_seed = true` with any non-`auto` backend raises `ValueError` naming `tmux_pane_seed` and `backend="auto"`; with `auto` it loads; (d) `wtype`/`ydotool`/`null`/`auto` all still load; invalid values still raise; (e) the repo `config.toml` loads to exactly the defaults (drift guard green, 29-key set); (f) `timeout 120 .venv/bin/python -m pytest tests/test_config.py -q` green (bash timeout 180); (g) only the listed files change.

## User Persona

**Target User**: (1) An operator whose `~/.config/voice-typing/config.toml` still says `backend = "tmux"` from the 2026-11-27 experiment — they must get ydotool keystrokes, never an app-specific tmux paste or a screen-scraped prompt seed; (2) the power user who deliberately wants the focus router AND its pane seed, who must now opt in explicitly.

**Use Case**: Load a config with the legacy `backend="tmux"` → the daemon injects keystrokes via ydotool; set `tmux_pane_seed = true` alongside `backend = "auto"` to opt into the pane seed; set it with `backend = "wtype"` → a load-time error telling you it requires `backend = "auto"`.

**Pain Points Addressed**: BUG-001 (Major): the legacy mapping contradicts the PRD and silently turns a compatibility alias into forbidden app-specific routing + terminal-output scraping on every plain start; and the pane seed (which reads terminal output) was never opt-in.

## Why

- **PRD header line 5 ("Current output scope", supersedes Rev 4):** "`output.backend` selects only a low-level keyboard injector or disables injection; it is not an application integration mechanism. Legacy `backend="tmux"` loads as `"ydotool"` for compatibility, with no tmux operations." Acceptance #13: "Neither detects the application, routes to tmux, or writes the clipboard." §4.8.1 A: "Do not read … terminal output … for the seed."
- **The fault (focus_router.md "Current code"):** `config.py:275-276` maps `"tmux"` → `"auto"`; `make_backend` builds a `TmuxBackend` for `"auto"` (typing_backends.py:352-353) that resolves the tmux client under the focused window per call and does ONE atomic `tmux load-buffer -` + `paste-buffer -d`; and with that backend every plain `start`/`toggle` seeds the ASR prompt from `tmux capture-pane` (daemon.py:1234/1547-1550/4542-4563). `config.toml:51` advertises the router and says 'Legacy "tmux" resolves to "auto"'.
- **Architect Decision 1:** keep the router as an explicit, non-recommended opt-in — so `"auto"` stays ALLOWED; what MUST change for the ordinary path is (a) legacy `tmux → ydotool`, (b) the pane seed OFF by default behind a new explicit key `output.tmux_pane_seed = true` (requires `backend="auto"`), (c) README de-recommendation (T6, not S1). The remaining header contradiction is an OPEN ITEM for the PRD owner — never edit PRD.md.
- **Fail fast at load:** a `tmux_pane_seed = true` with a non-auto backend would otherwise be silently meaningless (the daemon only arms the seed probe when `backend == "auto"`, daemon.py:1547-1550) — reject it with an actionable cross-field `ValueError`, mirroring the VT-005/BUG-007 posture.

## What

Config-only change: legacy alias retargeted to `ydotool`; new opt-in bool with a cross-field rule; `config.toml` comment + key line; pins flipped/added; drift-guard key set extended. No `focus.py`/`typing_backends.py`/`daemon.py` edits (S2 gates the seed behind the key; T2/T3 fix the seed/router).

### Success Criteria

- [ ] `OutputConfig.__post_init__`: `if self.backend == "tmux": self.backend = "ydotool"` with the compatibility comment (no tmux route).
- [ ] New field `tmux_pane_seed: bool = False` (after `delivery`), with a comment; `isinstance(..., bool)` TypeError guard (BUG-007 style); `True` and `backend != "auto"` → `ValueError` naming `tmux_pane_seed` and `backend = "auto"`.
- [ ] `config.toml [output]`: backend comment states legacy `tmux` → `ydotool` (no "resolves to auto"); `tmux_pane_seed = false` line with a one-line comment; VALUE `false` so the drift guard stays green.
- [ ] `tests/test_config.py`: `:494` pin flipped; new cases green (default/bool-guard/requires-auto/legacy-tmux+seed).
- [ ] `tests/test_config_repo_default.py`: `output` key set gains `"tmux_pane_seed"` (28 → 29); docstring count updated; green.
- [ ] `"wtype"`/`"ydotool"`/`"null"`/`"auto"` load; invalid backend/delivery/stream_chunks values still raise (existing pins green).

## All Needed Context

### Context Completeness Check

_Pass._ The exact current lines (field block, `__post_init__`, error text), the three test pins with their assertions, the drift-guard key set, the config.toml block, the `make_backend` consequence, and the daemon gate the new key will feed are all verified below. No prior knowledge of this codebase is required.

### Verified Current State (re-verified this session)

**`voice_typing/config.py` `OutputConfig` (:246-…):** fields `backend: str = "wtype"` (:249, comment `# "wtype" | "ydotool" | "null"`), `append_space` (:250), `streaming` (:251), `stream_chunks` (:253), `delivery: str = "stream-edit"` (:258-263, retired-bulk comment). `__post_init__` (:265-…):
```python
        # Legacy "tmux" (the 2026-11-27 tmux-first route) resolves to the focus router: ONE
        # backend now covers tmux, the nvim native client and every other window at once.
        if self.backend == "tmux":
            self.backend = "auto"                                            # ← FAULT (:275-276)
        if self.backend not in ("wtype", "ydotool", "null", "auto"):         # (:277)
            raise ValueError(
                f'[output] backend must be "wtype", "ydotool", "auto" or "null", got {self.backend!r}'  # (:279)
            )
```
then the streaming/append_space bool guards, `stream_chunks` guards, the `delivery` block (retired bulk-text rejection — keep). The backend check runs **before** the others — keep that order (a bad backend should fail first).

**`make_backend` consequence (typing_backends.py:352-353, READ-ONLY):** `if backend == "auto": return TmuxBackend(fallback=_WtypeWithFallback())`. So after the retarget, legacy `tmux` → `ydotool` → `YdotoolBackend` (no TmuxBackend, no tmux ops) — the PRD's exact requirement.

**Daemon gate (daemon.py:1547-1550, READ-ONLY — S2's seam):** `self._seed_probe = seed_probe if seed_probe is not None else (_tmux_seed_probe if backend=="auto" else None)` — today the seed fires for ANY `auto` backend. S2 ("Gate the tmux pane seed behind tmux_pane_seed") consumes `cfg.output.tmux_pane_seed` here. S1 only provides the validated key.

**`config.toml [output]` (:49-55):** `:51` backend comment ends '…Legacy "tmux" resolves to "auto". The daemon auto-falls-back…' ← rewrite; no `tmux_pane_seed` line exists anywhere (verified: absent in `voice_typing/`, `tests/`, `config.toml`, `README.md`).

**`tests/test_config.py` pins:** `:480 test_invalid_backend_value_raises` (bad set `("wtyp","xterm","WTYPE","","gpu")` → ValueError match "backend") — KEEP; `:487 test_valid_backend_values_load` (`wtype`,`ydotool`,`auto`,`null`) — KEEP; **`:494 test_legacy_tmux_backend_is_the_focus_router` asserts `cfg.output.backend == "auto"` — FLIP** (rename to e.g. `test_legacy_tmux_backend_loads_as_ydotool`). Neighbors use `tmp_path` TOML files (`:235-261`: `f = tmp_path / "c.toml"; f.write_text(...); VoiceTypingConfig.from_toml_file(f)`) — mirror for one `from_toml_file` case.

**`tests/test_config_repo_default.py`:** docstring says "only the 28 schema keys" (:28); expected `"output": {"backend","append_space","streaming","stream_chunks","delivery"}` (:47). Adding the key to config.toml REQUIRES adding `"tmux_pane_seed"` here (and 28 → 29) or the drift guard fails. The equals-defaults test requires config.toml's `false` == the dataclass default `False`.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/focus_router.md
  why: "Current code" maps config.py:245-327 (backend tmux→auto at :275-276; allowed set :277-280), config.toml
       [output] :49-56, daemon.py :1547-1550 (the seed gate S2 owns), typing_backends make_backend :352-353; "PRD facts"
       quotes header line 5 verbatim; "Decision 1" fixes the design: (a) legacy tmux → ydotool, (b) pane seed OFF by
       default behind output.tmux_pane_seed=true requiring backend="auto", (c) README de-recommendation (T6).
  critical: "Keep 'auto' allowed (explicit opt-in). Do not edit PRD.md — the header contradiction is an OPEN ITEM."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/prd_snapshot.md
  why: h2.2/h3.0 BUG-001 (the forbidden mechanism; the repro: backend="tmux" → 'auto' + TmuxBackend) and h2.5
        ("in every case restore the specified legacy mapping backend='tmux' → 'ydotool' with no tmux operations").
- file: voice_typing/config.py
  pattern: "VT-005/BUG-007 style — TypeError for a wrong TYPE (isinstance bool guard), ValueError for a wrong VALUE;
            messages name the [section] key and the accepted values; field comments are the in-code doc (Mode A)."
  gotcha: "The backend mapping/check runs FIRST in __post_init__ — the new tmux_pane_seed cross-field rule must run
           AFTER the backend normalization so 'tmux' is already 'ydotool' (legacy + seed=true must raise)."
- file: config.toml
  why: Mode A — the [output] comment is the user-facing doc; every key carries a one-line comment.
- file: tests/test_config_repo_default.py
  why: the drift guard — key set + equals-defaults; both must move with config.toml (28 → 29 keys).
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/config.py                   # OutputConfig :246; backend mapping :275-276; allowed set :277-280  ← EDIT
config.toml                              # [output] :49-55; backend comment :51  ← EDIT
tests/test_config.py                     # :480 / :487 keep; :494 FLIP; + tmux_pane_seed cases  ← EDIT
tests/test_config_repo_default.py        # :28 count; :47 output key set  ← EDIT
voice_typing/typing_backends.py          # make_backend :352-353  ← READ-ONLY (consequence check only)
voice_typing/daemon.py                   # :1547-1550 seed gate  ← READ-ONLY (S2 consumes the new key)
```

### Desired Codebase tree with files to be changed

```bash
voice_typing/config.py               # MODIFY: tmux→ydotool; +tmux_pane_seed field + guards; comments/error text
config.toml                          # MODIFY: backend comment; + tmux_pane_seed = false line
tests/test_config.py                 # MODIFY: flip :494; + tmux_pane_seed cases (+ one from_toml_file case)
tests/test_config_repo_default.py    # MODIFY: + "tmux_pane_seed" in output set; 28 → 29
# NOTHING ELSE: focus.py / typing_backends.py / daemon.py / README untouched (S2, T2/T3, T6).
```

### Known Gotchas of our Codebase & Library Quirks

```python
# CRITICAL #1 — THE DRIFT GUARD MAKES THIS A FOUR-FILE ATOMIC CHANGE. config.toml gains the key →
# test_config_repo_default.py's expected output set MUST gain "tmux_pane_seed" (and the docstring count
# 28 → 29) in the SAME change, and config.toml's value must equal the dataclass default (false == False).
# Skipping the test edit = a red drift guard; skipping config.toml = the default still loads but the key
# is undocumented (and the equals-defaults test stays green only because both sides default).

# CRITICAL #2 — ORDER: BACKEND NORMALIZATION FIRST, THEN THE CROSS-FIELD RULE. Keep `if self.backend ==
# "tmux": self.backend = "ydotool"` where it is (before the allowed-set check). Put the tmux_pane_seed
# validation AFTER the backend check so the legacy value is already ydotool — then `backend="tmux"` +
# `tmux_pane_seed=true` raises (it requires backend="auto", which the legacy alias can never satisfy).
# That is intentional: the legacy alias promises NO tmux operations.

# CRITICAL #3 — KEEP "auto" ALLOWED. The allowed set stays ("wtype","ydotool","null","auto"); only the
# LEGACY MAPPING target changes (auto → ydotool). Do not remove "auto" (Decision 1: explicit opt-in).

# CRITICAL #4 — ACTIONABLE CROSS-FIELD ERROR. `tmux_pane_seed = true` with backend != "auto" →
# ValueError naming BOTH: e.g. '[output] tmux_pane_seed=true requires backend = "auto" (the focus
# router), got backend="wtype"'. Run the bool TYPE guard first (quoted "false" → TypeError, BUG-007 style).

# CRITICAL #5 — FIELD PLACEMENT: add `tmux_pane_seed: bool = False` AFTER `delivery` (the last field),
# so positional construction order of existing fields is unchanged.

# GOTCHA #6 — THE :494 TEST MUST BE FLIPPED, NOT DELETED: rename + assert `== "ydotool"`, and (optional but
# valuable) add `type(typing_backends.make_backend(cfg.output)).__name__ == "YdotoolBackend"` — proving
# "no tmux operations" at the dispatch level without spawning anything (make_backend for ydotool imports
# ydotoold_client lazily and constructs a client object; no subprocess runs at construction).

# GOTCHA #7 — THE OLD TEST DOCSTRING SAYS "2026-11-30 … resolves to 'auto'". Replace it with the PRD
# header citation so a future reader doesn't re-flip it.

# GOTCHA #8 — CONFIG.TOML COMMENT: keep the "auto" description (the router still exists as opt-in) but
# (a) change the legacy sentence to 'Legacy "tmux" loads as "ydotool" (compatibility alias — no tmux
# operations)' and (b) do NOT add "recommended" (Decision 1(c); T6 owns the README sweep).

# GOTCHA #9 — TIMEOUTS (AGENTS.md): `timeout 120 .venv/bin/python -m pytest tests/test_config.py -q`
# with the bash-tool timeout at 180 (the contract's numbers). Also run the drift-guard file the same way.

# GOTCHA #10 — FULL-PATH DISCIPLINE: .venv/bin/python (zsh aliases python3/pip). Pure config — no CUDA,
# no daemon, no tmux server is touched by this subtask.
```

## Implementation Blueprint

### Data models and structure

The data-model change IS the task: `OutputConfig` gains `tmux_pane_seed: bool = False` (after `delivery`); the legacy alias retargets to `"ydotool"`. End state:

```python
@dataclass
class OutputConfig:
    backend: str = "wtype"        # "wtype" | "ydotool" | "null" | "auto" (explicit focus-router opt-in);
                                  # legacy "tmux" loads as "ydotool" (compatibility alias, NO tmux operations)
    append_space: bool = True
    streaming: bool = True
    stream_chunks: str = "char"
    delivery: str = "stream-edit"
    tmux_pane_seed: bool = False  # OPT-IN (PRD §4.8.1 A: terminal output is never read by default):
                                  # with backend="auto", seed the ASR prompt from the focused tmux pane
                                  # text before the caret. Requires backend="auto" (cross-field rule).
    # __post_init__: tmux→ydotool; allowed set; streaming/append_space bool guards; stream_chunks;
    #                delivery (retired bulk-text rejection kept); tmux_pane_seed bool guard + requires-auto.
```

### Implementation Tasks (ordered)

```yaml
Task 0: CONFIRM THE RED: .venv/bin/python -c "from voice_typing.config import VoiceTypingConfig as C;
  print(C.from_toml({'output': {'backend': 'tmux'}}).output.backend)"  → expect 'auto' today.

Task 1: EDIT voice_typing/config.py — the mapping.
  - REPLACE :273-276 with:
        # Legacy "tmux" (the 2026-11-27 tmux-first experiment) loads as "ydotool" for compatibility —
        # PRD "Current output scope": output.backend selects only a low-level keyboard injector; the
        # legacy alias performs NO tmux operations (bugfix BUG-001). The explicit focus router ("auto")
        # remains available as an opt-in value.
        if self.backend == "tmux":
            self.backend = "ydotool"
  - UPDATE the field comment at :249 to list "auto" (explicit opt-in) and the legacy alias.
  - The allowed set (:277) and error text (:279) stay ("wtype","ydotool","null","auto").

Task 2: EDIT voice_typing/config.py — the new field + validation.
  - ADD after `delivery` (:263):
        tmux_pane_seed: bool = False  # OPT-IN: with backend="auto", seed the ASR prompt from the focused
                                      # tmux pane's text before the caret. OFF by default (PRD §4.8.1 A:
                                      # ordinary starts never read terminal output). Requires backend="auto".
  - ADD at the END of __post_init__ (after the delivery block):
        # tmux_pane_seed must be a genuine bool (BUG-007 quoted-"false" class) …
        if not isinstance(self.tmux_pane_seed, bool):
            raise TypeError(f"[output] tmux_pane_seed expects bool, got {type(self.tmux_pane_seed).__name__}: {self.tmux_pane_seed!r}")
        # … and is only meaningful with the explicit focus router (the daemon arms the pane seed probe
        # only for backend="auto"); reject a silently-meaningless combination at load.
        if self.tmux_pane_seed and self.backend != "auto":
            raise ValueError(
                f'[output] tmux_pane_seed=true requires backend = "auto" (the focus router), got backend={self.backend!r}'
            )

Task 3: EDIT config.toml [output].
  - :51 backend comment: replace 'Legacy "tmux" resolves to "auto".' with 'Legacy "tmux" loads as "ydotool" (compatibility alias — no tmux operations).' Keep the rest (no "recommended").
  - ADD after the delivery line (:55):
        tmux_pane_seed = false  # OPT-IN (off by default; PRD §4.8.1 A never reads terminal output for the seed): with backend="auto", read the focused tmux pane text before the caret to seed the first utterance. Requires backend="auto"; true with any other backend is rejected at load.

Task 4: EDIT tests/test_config.py.
  - FLIP :494-497 →
        def test_legacy_tmux_backend_loads_as_ydotool():
            """BUG-001 / PRD 'Current output scope': legacy backend="tmux" loads as "ydotool" with NO tmux operations
            (never the "auto" focus router / TmuxBackend)."""
            cfg = VoiceTypingConfig.from_toml({"output": {"backend": "tmux"}})
            assert cfg.output.backend == "ydotool"
            assert type(typing_backends.make_backend(cfg.output)).__name__ == "YdotoolBackend"
            with pytest.raises(ValueError, match="tmux_pane_seed"):   # the alias can never satisfy the router-only seed
                VoiceTypingConfig.from_toml({"output": {"backend": "tmux", "tmux_pane_seed": True}})
  - ADD (same section):
        def test_tmux_pane_seed_defaults_off(): assert VoiceTypingConfig().output.tmux_pane_seed is False
        def test_tmux_pane_seed_rejects_non_bool():  # quoted "false"/"true", 0/1 -> TypeError naming the key
        def test_tmux_pane_seed_requires_auto_backend():  # True + wtype/ydotool/null -> ValueError naming tmux_pane_seed and "auto"
        def test_tmux_pane_seed_true_with_auto_loads():  # {"backend":"auto","tmux_pane_seed":True} -> True
        def test_tmux_pane_seed_false_with_any_backend_loads(tmp_path):  # from_toml_file with [output] tmux_pane_seed = false + backend = "wtype" -> False (mirrors the tmp_path neighbors :235-261)
  - KEEP :480 and :487 unchanged (still valid).

Task 5: EDIT tests/test_config_repo_default.py.
  - :47 expected output set → {"backend","append_space","streaming","stream_chunks","delivery","tmux_pane_seed"} (append a short comment).
  - :28 docstring "28 schema keys" → "29 schema keys".

Task 6: VERIFY (gates below). No git commit unless the orchestrator directs. If asked:
  "P1.M1.T1.S1: legacy backend=tmux -> ydotool (BUG-001); opt-in output.tmux_pane_seed key".
```

### Implementation Patterns & Key Details

```python
# Invariants after the change:
#  (1) Legacy "tmux" -> "ydotool" BEFORE the allowed-set check and BEFORE the cross-field rule — so the
#      alias can never arm the router or its seed (tmux + seed=true raises "requires backend = 'auto'").
#  (2) "auto" stays an accepted value (explicit opt-in); the default "wtype" path is byte-identical.
#  (3) tmux_pane_seed: bool guard first (TypeError), then the cross-field rule (ValueError naming both keys).
#  (4) config.toml value (false) == dataclass default (False) -> drift guard green; key set extended 28 -> 29.
# Consequence (no code change needed): make_backend(cfg.output) for the legacy alias now returns
# YdotoolBackend — "no tmux operations" holds at the dispatch level; S2 wires the daemon's seed gate.
```

### Integration Points

```yaml
DAEMON (READ-ONLY — P1.M1.T1.S2 "Gate the tmux pane seed behind tmux_pane_seed"): daemon.py:1547-1550
  `self._seed_probe = seed_probe if seed_probe is not None else (_tmux_seed_probe if backend=="auto" else None)`
  becomes `... if backend == "auto" and cfg.output.tmux_pane_seed else None` — S1 provides the validated key.
TYPING_BACKENDS (READ-ONLY): make_backend "auto" -> TmuxBackend (:352-353) unchanged; legacy alias no longer reaches it.
CONFIG.TOML: [output] comment + new key (Mode A). README de-recommendation = P1.M1.T6.S1.
OPEN ITEM (not S1's): the PRD header's contradiction with an opt-in router — for the PRD owner; never edit PRD.md.
```

## Validation Loop

> AGENTS.md two-timeout rule: inner `timeout 120` + bash-tool timeout 180 (the contract's numbers); `.venv/bin/python -m pytest`; pure config — no CUDA/daemon/tmux.

### Level 0: RED (before any change)

```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python -c "from voice_typing.config import VoiceTypingConfig as C; print(C.from_toml({'output': {'backend': 'tmux'}}).output.backend)"
# Expected TODAY: auto  (the bug). After Task 1: ydotool.
```

### Level 1: The mapping + the new key landed (one-off)

```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python - <<'PY'
from voice_typing import typing_backends
from voice_typing.config import VoiceTypingConfig as C, OutputConfig
cfg = C.from_toml({"output": {"backend": "tmux"}})
assert cfg.output.backend == "ydotool", cfg.output.backend
assert type(typing_backends.make_backend(cfg.output)).__name__ == "YdotoolBackend"   # no tmux operations
assert C().output.tmux_pane_seed is False
assert C.from_toml({"output": {"backend": "auto", "tmux_pane_seed": True}}).output.tmux_pane_seed is True
for bad in ("wtype", "ydotool", "null", "tmux"):
    try: C.from_toml({"output": {"backend": bad, "tmux_pane_seed": True}}); raise SystemExit(f"FAIL: {bad} accepted")
    except ValueError as e: assert "tmux_pane_seed" in str(e) and "auto" in str(e), e
try: OutputConfig(tmux_pane_seed="false"); raise SystemExit("FAIL: quoted bool accepted")
except TypeError as e: assert "tmux_pane_seed" in str(e)
for good in ("wtype", "ydotool", "null", "auto"):
    assert C.from_toml({"output": {"backend": good}}).output.backend == good
print("L1 PASS: tmux->ydotool (YdotoolBackend); seed key off/requires-auto/bool-guard; auto still allowed")
PY
```

### Level 2: The owned suites (the S1 gate)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_config.py -q 2>&1 | tail -4      # bash timeout 180
timeout 120 .venv/bin/python -m pytest tests/test_config_repo_default.py -q 2>&1 | tail -3
# Expected: both green (flipped :494 + new cases; drift guard green with the 29-key set; equals-defaults green).
```

### Level 3: Static proof of the doc/contract lines

```bash
cd /home/dustin/projects/voice-typing
grep -n 'self.backend = "ydotool"' voice_typing/config.py && echo "L3a PASS: legacy -> ydotool" || echo "L3a FAIL"
grep -n 'tmux_pane_seed: bool = False' voice_typing/config.py && echo "L3b PASS: field present" || echo "L3b FAIL"
grep -q 'tmux_pane_seed=true requires backend = "auto"' voice_typing/config.py && echo "L3c PASS: actionable cross-field error" || echo "L3c FAIL"
grep -n '^tmux_pane_seed = false' config.toml && echo "L3d PASS: config.toml key (off)" || echo "L3d FAIL"
grep -q 'resolves to "auto"' config.toml && echo "L3e FAIL: stale legacy sentence" || echo "L3e PASS: legacy comment updated"
grep -q '"tmux_pane_seed"' tests/test_config_repo_default.py && grep -q '29 schema keys' tests/test_config_repo_default.py && echo "L3f PASS: drift guard extended" || echo "L3f FAIL"
grep -q 'resolves to "auto"\|== "auto"' tests/test_config.py && echo "L3g CHECK: a test still asserts tmux->auto (review)" || echo "L3g PASS: no tmux->auto pin remains"
```

### Level 4: Scope

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only
git diff --name-only | grep -vE 'voice_typing/config\.py|config\.toml|tests/test_config\.py|tests/test_config_repo_default\.py' | grep -E '\.py$|\.toml$|\.md$|\.lua$|\.ts$' && echo "L4 FAIL: out of scope" || echo "L4 PASS: only the 4 files"
git diff voice_typing/focus.py voice_typing/typing_backends.py voice_typing/daemon.py README.md | grep -q . && echo "L4 FAIL: sibling scope touched" || echo "L4 PASS: focus/typing_backends/daemon/README untouched"
```

## Final Validation Checklist

### Technical Validation
- [ ] L0: RED reproduced (`backend="tmux"` → `auto` today).
- [ ] L1: `tmux → ydotool` + `YdotoolBackend`; `tmux_pane_seed` off/requires-auto/bool-guard; `auto` still allowed; legacy + seed=true raises.
- [ ] L2: `tests/test_config.py` (timeout 120 / bash 180) + `tests/test_config_repo_default.py` green.
- [ ] L3: field, mapping, cross-field error, config.toml key, updated comments, 29-key drift guard, no stale pin.
- [ ] L4: only the four files changed; focus/typing_backends/daemon/README untouched.

### Feature Validation
- [ ] Legacy `backend="tmux"` performs NO tmux operations (ydotool keystrokes) — PRD header line 5 restored.
- [ ] The pane seed is opt-in and only meaningful with `backend="auto"`; a meaningless combination fails at load with an actionable error.
- [ ] `wtype`/`ydotool`/`null`/`auto` and all existing guards unchanged; default path byte-identical.

### Code Quality Validation
- [ ] Field placed after `delivery`; cross-field rule after backend normalization; bool guard before the cross-field rule.
- [ ] Comments/error text follow the VT-005/BUG-007 style; config.toml key carries a one-line comment; no "recommended".

### Scope Boundary Validation
- [ ] No edits to `focus.py`/`typing_backends.py`/`daemon.py`/README/PRD.md; S2/T2/T3/T6 own those.
- [ ] No daemon/tmux/CUDA touched; tests pure.

---

## Anti-Patterns to Avoid

- ❌ Don't remove `"auto"` from the allowed set — Decision 1 keeps the router as an explicit opt-in; only the LEGACY alias retargets.
- ❌ Don't map legacy `tmux` → `auto` anywhere else (e.g. in `make_backend`) — the PRD forbids tmux operations for the alias; S1 fixes it at the config boundary only.
- ❌ Don't run the `tmux_pane_seed` cross-field check BEFORE the backend normalization — the legacy alias must be `ydotool` by then (so `tmux` + seed=true raises).
- ❌ Don't skip the bool TYPE guard (a quoted `"false"` would be truthy and invert the written intent — BUG-007 class).
- ❌ Don't forget the drift guard: adding the key to config.toml without adding it to `test_config_repo_default.py`'s output set (and the 28→29 count) turns the suite red.
- ❌ Don't delete the `:494` test — flip and rename it so the contract stays pinned.
- ❌ Don't write "recommended" into config.toml or README (Decision 1(c); T6 owns the README sweep).
- ❌ Don't touch `daemon.py`'s seed gate here — that's S2; S1 only provides the validated key.
- ❌ Don't edit PRD.md — the header/opt-in-router contradiction is an OPEN ITEM for the PRD owner.
- ❌ Don't run unwrapped pytest (use `timeout 120` + bash 180) or any daemon/tmux/CUDA command.

---

## Confidence Score

**9.5/10** for one-pass success. The exact lines to change (mapping :275-276, field block, error text), the three pins (keep/keep/flip), the drift-guard key set and count, the config.toml block, the `make_backend` consequence (YdotoolBackend = "no tmux operations"), and the daemon gate the key feeds are all verified against the live tree, and the architect's Decision 1 fixes the design unambiguously (keep auto; legacy → ydotool; seed opt-in requiring auto). The −0.5 is standard tree-drift risk on the cited line numbers plus the `make_backend(cfg.output)` construction in the new test (it builds a `YdotoolClient` object lazily — no subprocess at construction, but the implementer should confirm that on the installed code).

# S3 Research Findings — Run the three CI legs locally

## 0. Task restatement (one line)

Run the three hermetic CI legs from `.github/workflows/native-editor-hermetic.yml` at HEAD under
the two-timeout rule, prove the gate ("0 skipped and the exact pass counts") locally, prove
specifically that the round-004 focus fix did not regress the real-editor journeys, and APPEND a
dated results entry to `plan/010_8767744c76e2/architecture/regression_baseline.md`. Fix only NEW
failures (none expected — all three legs verified green during this research).

## 1. VERIFIED RESULTS (this session, HEAD `939f2c2`, 2026-12-16)

| Leg | Exact command (inner `timeout 300`) | Result | Exit |
|---|---|---|---|
| 1 raw tokenizer | `timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py -q -k raw_hf -p no:cacheprovider` | **3 passed, 57 deselected in 0.03s** | 0 |
| 2 Neovim PTY | `VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim -p no:cacheprovider` | **2 passed, 1 deselected, 2 warnings in 17.15s** | 0 |
| 3 Pi net client | `VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client -p no:cacheprovider` | **1 passed, 2 deselected, 1 warning in 7.52s** | 0 |

**0 skipped across all three** → the CI gate passes locally. Total wall time ≈ 25 s.

### Environment (matches the workflow's preflight pins)
- Node `v24.22.0` (pin `24.22.0`) ✓ — `node --version`
- Neovim `v0.12.6` (pin `0.12.6`) ✓ — `nvim --version | head -1`
- Python `3.12.10` (pin `3.12`) ✓ — `.venv/bin/python --version`
- `tokenizers 0.23.1` importable + `evdev` importable ✓ (the CI installs exactly pytest/evdev/tokenizers from uv.lock; the dev `.venv` already has them)

## 2. The CI gate (workflow lines ~131-151) — replayed locally

```python
expect = {"junit-tokenizer.xml": 3, "junit-neovim.xml": 1, "junit-pi.xml": 1}
# per junit file: skipped = testcase has <skipped>; errors = <error>/<failure>;
# passed = len(cases) - skipped - errors
# GATE FAIL if ANY skipped; GATE FAIL if errors or passed < minimum
```
- Minimums are `>=`: tokenizer ≥3, neovim ≥1, pi ≥1. **Locally leg 2 collects TWO tests** (CI runs
  the same `-k neovim`, so CI also collects 2): `test_neovim_pty_production_stack_journey` (:294) and
  `test_neovim_hotkey_focus_journey` (:418). Record 2 (the gate minimum of 1 is a floor).
- Leg 1's three `raw_hf` tests: `test_install_initial_prompt_raw_hf_encoding_over_budget_applies_exact_newest_suffix`
  (:555), `..._raw_hf_count_proven_on_model_space_form` (:604), `..._raw_hf_short_seed_control` (:622).
  `_raw_hf_tokenizer()` (:506) documents "NO importorskip — CI must RUN this regression, never skip it".
- Leg 3: ONE test `test_pi_net_client_production_stack_journey` (:864).

## 3. Skip hazards — exactly how a leg could SKIP (= gate failure)

Both journey tests carry TWO `skipif` markers (:292-293, :416-417, :862-863): env var unset
(`VT_NVIM_PTY`/`VT_PI_NET` != "1") OR binary absent (`shutil.which("nvim"/"node") is None`). The
contract's commands set the env; the binaries are present → no marker skip.

**The ONE internal skip (leg 3, :878-880):** `if _find_tokenizer() is None: pytest.skip("cached
tokenizer.json absent — seeded mode unavailable")`. `_find_tokenizer` (tests/native_editor_harness.py:92-99)
globs `_TOKENIZER_GLOB` for the cached small.en `tokenizer.json`. **VERIFIED PRESENT on this machine:**
`/home/dustin/.cache/huggingface/hub/models--Systran--faster-whisper-small.en/snapshots/d1d751a5f8271d482d14ca55d9e2deeebbae577f/tokenizer.json`.
If absent at run time, leg 3 SKIPS → record it as a GATE FAILURE with the reason; do NOT download
models (hermetic; AGENTS.md) and do NOT fake the cache.

Leg 1's PTY journey (:294) has no internal skip beyond the markers; the hotkey-focus journey (:418)
asserts the binary version (`NVIM v0.12` in `nvim --version`, :431-433) — a version mismatch is a
FAIL, not a skip.

## 4. Why leg 2 is the round-004 proof (the contract's specific claim)

`test_neovim_hotkey_focus_journey` (tests/test_native_editor_journeys.py:418-587) runs a REAL
`nvim --clean -u NONE -i NONE -n` in a `pty.fork()` child under a PRIVATE `XDG_RUNTIME_DIR`/`HOME`
(:424-447), then asserts the exact round-004 process model:
- `:544-556`: EXACTLY two `nvim` comms under the window pid (TUI + the setsid'ed `nvim --embed`
  core; core's ppid IS the TUI) — "the process model the router must count as ONE editor (round-004
  BUG-001)".
- `:563-567`: `focus.resolve()` (with `focused_window`/`tmux_clients` monkeypatched — NO compositor
  needed) returns `kind == "nvim"` with the CORE's pid — "was 'ambiguous' at HEAD (round-003 regression)".
- `:569-578`: `focus.nvim_call` lands (`"refused: unsupported_mode"` = the documented Normal-mode
  refusal) and `ctl._hotkey_nvim()` returns that reply — "never the 'ambiguous focus' error the
  round-003 process count produced for ONE editor".

That is precisely `voice_typing/focus.py:395 nvim_processes()` (raw process list by comm) +
`_is_nvim_core()` folding in `resolve()` (editor counting, module docstring :25-31). **Its PASS is
the proof the round-004 fix did not regress the real-editor journey.** The PTY production-stack
journey (:294) additionally covers the full daemon + ControlServer + shipped Lua adapter stack.

## 5. Stray-process discipline (a real hazard on this machine)

Pre-existing nvim processes observed BEFORE the legs (the operator's — NEVER kill):
`2103018 nvim /home/dustin/.local/state/strata` + its `--embed` core `2103020`; root-owned
`nvim-ghost-binary` ×2; an orphan `2936328 nvim --embed`. The journeys are unaffected (they count only
descendants of THEIR OWN window pid via `focus.descendants(pid)` and use a private runtime dir), but a
naive `pgrep -f 'nvim'` stray check is CONTAMINATED: it matches the checking shell's own command line
(the word "nvim" is in it) — observed this session as a phantom "new pid" with an empty `ps` output.
**Use exact-comm matching:** `pgrep -x nvim -a` and `pgrep -x node -a` before/after; the legs left no
new `nvim`/`node` process (teardown: finally + atexit + SIGTERM + per-leg watchdog → SIGKILL of the
process group; header :27-30). If a NEW stray appears after a leg, confirm its cmdline/tmp prefix
(`vt-nvim-hotkey.` / journey tmp) before killing it; never kill pre-existing pids.

## 6. The record file + the two sibling appenders

`plan/010_8767744c76e2/architecture/regression_baseline.md` research rows for the three CI legs say
"not run"; the empty section **"## Results appended by implementing subtasks"** is the append point.
**S1** appends the whole-directory pytest sweep; **S2** appends lint + adapter suites (its research
ran them green); **S3** appends the CI legs. Three appenders on ONE file → APPEND-ONLY discipline:
re-read the file immediately before the edit; anchor the insertion at the END of the "Results
appended" section (after the last existing entry, or after the placeholder line if none); never
rewrite research rows or sibling entries.

## 7. Warnings inventory (not failures)

Leg 2 reports 2 warnings, leg 3 reports 1 — count == tests collected in each. Hypothesis (verify at
run time by printing the warnings summary): `PytestUnknownMarkWarning` for the module-level
`pytestmark = [pytest.mark.native_editor]` (:53-55) — an unregistered mark name. A warning is NOT a
gate failure (the gate counts skipped/errors only). Record the text; do NOT add a markers config
(out of scope — S2's lint row is pyflakes F-rules only; a pytest.ini/markers change is a new surface).

## 8. Anti-patterns

- ❌ Don't run bare `pytest` or any selector other than the three contracted ones (workflow scope guard).
- ❌ Don't treat a SKIP as green — the gate says a skip is a failure; record it as such.
- ❌ Don't kill the operator's nvim/node processes; don't use `pgrep -f` for the stray check.
- ❌ Don't rewrite research rows or S1/S2 entries in regression_baseline.md — append only.
- ❌ Don't fix pre-existing/unrelated reds or weaken assertions; set-diff against this record (3/2/1
  green at 939f2c2) and fix only round-004-traceable NEW failures (none expected).
- ❌ Don't run install.sh, systemd start/stop, the hardware E2E scripts, test_feed_audio/test_streaming,
  or foreground the daemon; two timeouts on every leg (inner 300, bash tool ≥ 360).
- ❌ Don't download models or fabricate the tokenizer cache if leg 3's precondition is absent.

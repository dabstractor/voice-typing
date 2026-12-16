# PRP — P1.M3.T1.S1: Autouse heavy-import blocker in `tests/test_cuda_check.py` + patch `_ctranslate2_version` (BUG-006)

## Goal

**Feature Goal**: Make `tests/test_cuda_check.py` hermetic **by construction** so the whole-directory hermetic pytest sweep is green again. Today `test_main_cpu_verdict_exit_1_and_tiny_en` calls the real `cuda_check._main()` while patching only two of the three lazy probes — `_main()` still reaches `_ctranslate2_version()` → `import ctranslate2` (cuda_check.py:92) — and loads the heavy native stack into the pytest process. Later in the same session `tests/test_native_editor_harness.py::test_seeded_start_over_budget_applies_via_real_tokenizer` (:142-143) legitimately asserts `'torch' not in sys.modules` and `'ctranslate2' not in sys.modules` for the seeded-start path, so the full run reports `1 failed, 1657 passed` (order-dependent). Each file passes alone. Fix: an autouse fixture that plants `None` in `sys.modules` for `torch`/`ctranslate2`/`faster_whisper` (a `None` entry makes `import X` raise `ImportError`; cuda_check's probes already catch and degrade), plus patching `_ctranslate2_version` in the CPU test like its sibling. The harness assertion stays STRICT.

**Deliverable** (ONE file; no source changes):
- `tests/test_cuda_check.py` — add `import pytest`; add an `autouse` fixture `_block_heavy_imports(monkeypatch)` doing `monkeypatch.setitem(sys.modules, name, None)` for the three heavy modules; **add `test_blocker_degrades_unpatched_probes`, which calls the REAL unpatched probes under the fixture and asserts the degrade values — the one check that FAILS if the blocker is broken**; in `test_main_cpu_verdict_exit_1_and_tiny_en` add `monkeypatch.setattr(cuda_check, "_ctranslate2_version", lambda: "<not installed>")` and assert `"ctranslate2_version=<not installed>" in out` (determinism for the patched path only); update the module docstring to state the by-construction guarantee.

**Success Definition**:
- (a) `timeout 120 .venv/bin/python -m pytest tests/test_cuda_check.py tests/test_native_editor_harness.py -q` → all pass in ONE process in collection order (the previously failing sequence) — RED→GREEN.
- (b) The whole-directory hermetic sweep `timeout 1500 .venv/bin/python -m pytest tests -q --tb=short -p no:cacheprovider --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py` → **0 failed** (baseline was 1 failed / 1657 passed / 2 skipped in ~121 s). Any red in `tests/test_voicectl.py` belongs to the parallel in-flight P1.M2.T2.S1, not this task — record it, do not "fix" it here.
- (c) The blocker is effective regardless of which probe a test forgets to patch: a `None` sys.modules entry makes `import ctranslate2` raise `ImportError` (prove with a one-liner), and `_main()` still runs end-to-end through its degrade paths.
- (d) `tests/test_native_editor_harness.py` is UNCHANGED — its `_HEAVY` assertion (:142-143) remains strict (do not weaken it or spawn a fresh interpreter there).
- (e) `voice_typing/cuda_check.py` and `AGENTS.md` are UNCHANGED (the probes already degrade; the AGENTS.md hermetic claim simply becomes true again). No new deps.

## User Persona

**Target User**: Every maintainer and CI run executing the whole-directory hermetic sweep under AGENTS.md ("the daemon suite is expected CLEAN; any FAILED name is a new failure").

**Use Case**: `pytest tests --ignore test_feed_audio.py --ignore test_streaming.py` after any change — must be green so a genuinely reintroduced heavy import on the seeded-start path is visible instead of masked by this order-dependent noise.

**Pain Points Addressed**: A false failure that trains people to ignore the one red; a true regression that would hide behind it.

## Why

- **AGENTS.md's clean-sweep contract is currently violated** by an order-dependent false failure (BUG-006). The fix is file-local and structural rather than per-test diligence.
- **Hermetic by construction beats "remember to patch every probe."** The autouse `sys.modules` blocker protects every current and future test in the file, whereas patching `_ctranslate2_version` alone (the PRD's alternative) only fixes the one known leak.
- **The harness tripwire is right and must stay.** The seeded-start path must never load a model stack; weakening that assertion to accommodate pollution inverts the purpose of both files.
- **Zero production impact**: `cuda_check.py`'s lazy probes already degrade correctly — that is precisely what makes the blocker safe.

## What

Two additions to `tests/test_cuda_check.py` (imports + autouse fixture; the CPU-test patch + assertion) and a docstring sentence. Nothing else.

### Success Criteria

- [ ] `tests/test_cuda_check.py` imports `pytest` and defines an `autouse=True` fixture setting `sys.modules["torch"|"ctranslate2"|"faster_whisper"] = None` via `monkeypatch.setitem` (restored on teardown).
- [ ] `test_main_cpu_verdict_exit_1_and_tiny_en` patches `_ctranslate2_version` (sibling idiom) and asserts `ctranslate2_version=<not installed>` in the output; still asserts `rc == 1`, `VERDICT=cpu-fallback-required`, the tiny.en/int8/cpu resolution line.
- [ ] **The blocker has a check that FAILS when it is broken** (Success Criterion 3 — the by-construction claim is CHECKED, not asserted): a new test `test_blocker_degrades_unpatched_probes` calls the REAL, UNPATCHED probes under the autouse fixture and asserts the degrade values (`_ctranslate2_version() == "<not installed>"`, `_torch_cuda_available() is False`, `_cuda_device_count()[0] == 0`) AND that the three blocker entries `remain None in sys.modules` (`sys.modules.get("torch") is None and sys.modules.get("ctranslate2") is None and sys.modules.get("faster_whisper") is None` — key present, value None, i.e. no real module object loaded). NOTE: dict membership is by KEY, so `'torch' in sys.modules` is True under a correct fixture — the harness's `not in sys.modules` form must NOT be copied into this test. On this install the real imports SUCCEED, so the three probe assertions are RED if the fixture is missing, not `autouse`, misnamed, or uses `delitem` — they are the durable proof of Part A. (Task 3.)
- [ ] Focused run (cuda_check then harness, one process) green; whole-directory sweep 0 failed.
- [ ] `tests/test_native_editor_harness.py`, `voice_typing/cuda_check.py`, `AGENTS.md` unmodified; `git status --short` shows only `M tests/test_cuda_check.py`.

## All Needed Context

### Context Completeness Check

_Pass._ The defect is confirmed at the source (exact lines for the under-patched test, the real import site in `_main`, the sibling's full patch set); the victim assertion and its purpose are identified and declared out of scope; the `sys.modules[name] = None → ImportError` mechanism is stated and given a one-line proof; the verification commands are the contract's exact ones with expected baselines; and the parallel task's files are shown disjoint.

### Documentation & References

```yaml
# MUST READ — the defect at exact lines, the fix (both parts), the mechanism, verification, scope
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M3T1S1/research/cuda_check_hermetic_blocker.md
  why: "§1 the defect confirmed: test_main_cpu_verdict_exit_1_and_tiny_en :74-85 patches only
        _cuda_device_count/_torch_cuda_available; _main() :160-163 calls the REAL _ctranslate2_version
        (:92 import ctranslate2); the sibling :58-72 patches all three (the idiom to mirror). §2 the
        victim (_HEAVY :56, assertion :142-143) — keep strict. §3 THE FIX: Part A autouse
        monkeypatch.setitem(sys.modules, name, None) x3 (None entry → ImportError; probes degrade;
        restored on teardown); Part B patch _ctranslate2_version + assert '<not installed>'. §4 the
        exact verification commands + baselines. §5 scope."
  section: "ALL — §3 is the spec."

# MUST READ — the file being edited (verbatim anchors)
- file: tests/test_cuda_check.py
  why: "Imports :13-16 (`import subprocess`, `import sys`, `from voice_typing import cuda_check` —
        add `import pytest`). Sibling test :58-72 (patches all three probes incl.
        `monkeypatch.setattr(cuda_check, \"_ctranslate2_version\", lambda: \"4.x-test\")`). CPU test
        :74-85 (add the _ctranslate2_version patch after the _torch_cuda_available line; add the
        output assertion). Module docstring :1-11 (states the hermetic claim — make it true by
        construction). `test_module_import_stays_cuda_free` :87-96 (fresh interpreter; unchanged)."
  critical: "Use monkeypatch.setitem (restores the prior sys.modules entry on teardown — the blocker
             cannot leak into other test files). Place the autouse fixture after the imports, before
             the first test. sys is ALREADY imported (:15)."

# MUST READ — the production probes (READ-ONLY — already degrade; that is what makes the blocker safe)
- file: voice_typing/cuda_check.py
  why: "_cuda_device_count :66-86 (catches Exception → (0, 'get_cuda_device_count() raised: …')),
        _ctranslate2_version :89-95 (catches Exception → '<not installed>'), _torch_cuda_available
        :98-107 (catches → False); _main :145-168 calls them at :160/:161/:163."
  critical: "Do NOT edit. With a None sys.modules entry each probe raises ImportError internally and
             returns its degrade value — _main() still runs end-to-end."

# CONTEXT — the victim (DO NOT EDIT; keep strict)
- file: tests/test_native_editor_harness.py
  why: ":56 `_HEAVY = (\"torch\", \"ctranslate2\", \"RealtimeSTT\")`; :142-143 asserts each is absent
        from sys.modules after the seeded start (the P1.M3.T1.S1 plan-002 tripwire)."
  critical: "Leave the assertion strict. The sweep must pass because test_cuda_check no longer pollutes,
             NOT because the tripwire was weakened."

# CONTEXT — the parallel task (disjoint)
- file: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M2T2S1/PRP.md
  why: "P1.M2.T2.S1 (IN PARALLEL) adds ctl.parse_argv + tests/test_voicectl.py tests (usage errors → 64).
        It does not touch test_cuda_check.py or the harness. Its own noted pre-existing red
        (test_main_cancel_round_trip_returns_zero_and_routes, owned by the BUG-004 item) may appear in
        the sweep — not this task's concern."
  critical: "If the sweep shows a red in tests/test_voicectl.py, record it as the sibling's; do not edit
             that file."
```

### Current Codebase tree (excerpt)

```bash
tests/
  test_cuda_check.py             # <-- EDIT (the ONLY file): autouse blocker + CPU-test patch + docstring
  test_native_editor_harness.py  # READ-ONLY (victim; keep its _HEAVY assertion strict)
voice_typing/cuda_check.py       # READ-ONLY (probes already degrade)
AGENTS.md                        # READ-ONLY (its hermetic claim becomes true again)
```

### Desired Codebase tree

```bash
tests/test_cuda_check.py   # MODIFIED: +import pytest; +autouse _block_heavy_imports; CPU test patches
                           #   _ctranslate2_version + asserts '<not installed>'; docstring updated.
# NOTHING ELSE.
```

### Known Gotchas

```python
# CRITICAL #1 — A None ENTRY IN sys.modules MAKES `import X` RAISE ImportError. That is the whole
#   mechanism: `monkeypatch.setitem(sys.modules, "torch", None)` → `import torch` → ImportError inside
#   cuda_check's try/except → the degrade value. Prove it once: 
#   `.venv/bin/python -c "import sys; sys.modules['ctranslate2']=None; import ctranslate2"` → ImportError.
#   Do NOT use monkeypatch.delitem (a deleted entry lets the real import succeed again).

# CRITICAL #2 — USE monkeypatch.setitem (NOT a bare assignment). monkeypatch restores the previous
#   sys.modules entry on teardown, so (a) the blocker cannot leak into other files and (b) if a heavy
#   module was legitimately loaded earlier in the session (e.g. by a real-model suite), its entry is
#   restored intact afterwards.

# CRITICAL #3 — THE HARNESS ASSERTION STAYS STRICT. Do not edit tests/test_native_editor_harness.py,
#   do not relax `_HEAVY`, do not move the check into a subprocess there. The sweep goes green because
#   test_cuda_check stops polluting, not because the tripwire was weakened.

# CRITICAL #4 — PART B ALONE CANNOT PROVE PART A. With the blocker in place, patching _ctranslate2_version
#   in the CPU test is belt-and-suspenders: it (a) mirrors the sibling idiom and (b) makes the printed line
#   deterministic (`ctranslate2_version=<not installed>`). But asserting that literal in the CPU test does
#   NOT show the blocker took effect — the probe is PATCHED to return it. (Pre-existing trap: once Task 2
#   patches the probe, every other level is green even if the fixture is missing, not autouse, misnamed,
#   or uses delitem.) The ONLY check that can fail for a broken blocker is Task 3's
#   test_blocker_degrades_unpatched_probes, which calls the REAL unpatched probes under the fixture.
#   Do not skip Task 3; do not "simplify" it into the CPU test.

# CRITICAL #5 — TWO RED→GREEN STEPS, IN ORDER. (1) PART A: run the focused command after Task 1 ONLY
#   (before Task 2) — `pytest tests/test_cuda_check.py tests/test_native_editor_harness.py` in collection
#   order, ONE process, the exact failing sequence — it must ALREADY be GREEN (the blocker alone stops
#   the pollution; no probe patch needed). (2) PART B: Task 3's unpatched-probe test is RED before Task 1
#   (the real imports succeed on this install) and GREEN after it. Run the focused command again after
#   Tasks 2-3 — still green.

# CRITICAL #6 — THE SWEEP IS LONG (~2 min) AND MUST BE BOUNDED: inner `timeout 1500`, bash-tool
#   timeout 1560. `--ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py` (the two
#   real-model suites). Do not interrupt mid-run. FULL PATHS (.venv/bin/python).

# GOTCHA #7 — PARALLEL NOISE IS NOT YOURS. tests/test_voicectl.py is being edited by P1.M2.T2.S1
#   (and has a known pre-existing red owned by the BUG-004 item). If the sweep is red ONLY there,
#   record it in the result and keep going — this task's files are green. Do NOT edit test_voicectl.py.

# GOTCHA #8 — AGENTS.md SAYS DO NOT EDIT IT; its claim becomes true by virtue of this fix. ruff
#   optional (/home/dustin/.local/bin/ruff); mypy N/A.
```

## Implementation Blueprint

### Data models and structure

Not applicable — a test-only fixture + one test tweak. No production code changes.

### Implementation Tasks (ordered)

```yaml
Task 0: REPRODUCE (RED) — confirm the failing sequence before editing
  - RUN: timeout 120 .venv/bin/python -m pytest tests/test_cuda_check.py tests/test_native_editor_harness.py -q
    (bash-tool timeout 180)
  - EXPECTED (pre-fix): 1 failed — test_seeded_start_over_budget_applies_via_real_tokenizer
    ("torch must never load for a seeded start" / ctranslate2 variant). Also prove the mechanism:
    .venv/bin/python -c "import sys; sys.modules['ctranslate2']=None; import ctranslate2"  → ImportError.

Task 1: EDIT tests/test_cuda_check.py — imports + autouse blocker
  - RED→GREEN (PART A): BEFORE this edit, run the focused command (Task 0) → RED (1 failed, the
    harness assertion). AFTER this edit and BEFORE Task 2, run it again → must ALREADY be GREEN: the
    blocker alone stops the pollution (the CPU test's real `import ctranslate2` now raises ImportError
    inside `_ctranslate2_version` and degrades). If it is still red here, the fixture is wrong — fix
    it before proceeding (see Task 3 for the durable proof).
  - ANCHOR (imports, :13-16):
        import subprocess
        import sys

        from voice_typing import cuda_check
  - NEW:
        import subprocess
        import sys

        import pytest

        from voice_typing import cuda_check


        @pytest.fixture(autouse=True)
        def _block_heavy_imports(monkeypatch):
            """BUG-006: hermetic BY CONSTRUCTION. A None entry in sys.modules makes
            `import torch` / `import ctranslate2` / `import faster_whisper` raise ImportError in
            this process; cuda_check's lazy probes already catch that and degrade
            ('<not installed>' / 0 devices / False), so every test still runs the real code path
            with NO heavy module ever loaded — no matter which probe a test forgets to patch.
            monkeypatch restores the prior entries on teardown (cannot leak into other files)."""
            for name in ("torch", "ctranslate2", "faster_whisper"):
                monkeypatch.setitem(sys.modules, name, None)

Task 2: EDIT tests/test_cuda_check.py — CPU test: patch _ctranslate2_version + assert
  - ANCHOR (:74-85):
        def test_main_cpu_verdict_exit_1_and_tiny_en(monkeypatch, capsys):
            monkeypatch.setattr(
                cuda_check, "_cuda_device_count",
                lambda: (0, "no CUDA-capable device/driver visible to ctranslate2"),
            )
            monkeypatch.setattr(cuda_check, "_torch_cuda_available", lambda: False)
            rc = cuda_check._main()
            out = capsys.readouterr().out
            assert rc == 1
            assert "VERDICT=cpu-fallback-required" in out
            assert "resolved: device=cpu compute_type=int8 model=tiny.en" in out
  - NEW (insert the patch after the _torch_cuda_available line; add the output assertion):
        def test_main_cpu_verdict_exit_1_and_tiny_en(monkeypatch, capsys):
            monkeypatch.setattr(
                cuda_check, "_cuda_device_count",
                lambda: (0, "no CUDA-capable device/driver visible to ctranslate2"),
            )
            monkeypatch.setattr(cuda_check, "_torch_cuda_available", lambda: False)
            # BUG-006: patch the THIRD probe too (sibling idiom) — _main() otherwise reaches the
            # real `import ctranslate2`. The autouse blocker above makes this belt-and-suspenders.
            monkeypatch.setattr(cuda_check, "_ctranslate2_version", lambda: "<not installed>")
            rc = cuda_check._main()
            out = capsys.readouterr().out
            assert rc == 1
            assert "ctranslate2_version=<not installed>" in out  # the blocker + patch are effective
            assert "VERDICT=cpu-fallback-required" in out
            assert "resolved: device=cpu compute_type=int8 model=tiny.en" in out

Task 3: ADD tests/test_cuda_check.py — test_blocker_degrades_unpatched_probes (THE check that can fail)
  - PLACE: immediately after the autouse fixture (before the first existing test), so the fixture's
    contract is pinned right where it is defined.
  - ADD (verbatim):
        def test_blocker_degrades_unpatched_probes():
            """BUG-006 — the durable proof that the autouse _block_heavy_imports fixture WORKS.

            Calls the REAL, UNPATCHED lazy probes. On this install the real imports succeed (torch and
            ctranslate2 are installed), so this test FAILS if the blocker is missing, not autouse,
            misnamed, or uses delitem (a deleted entry lets the real import through again). Only the
            None-in-sys.modules mechanism can make these degrade without any monkeypatch on the probes.
            """
            assert cuda_check._ctranslate2_version() == "<not installed>"
            assert cuda_check._torch_cuda_available() is False
            assert cuda_check._cuda_device_count()[0] == 0
            # The blocker entries are PRESENT as None (dict membership is by key, so
            # `"torch" in sys.modules` is True here — do NOT copy the harness's `not in` form):
            # key present, value None ⇒ no real module object was loaded.
            assert sys.modules.get("torch") is None
            assert sys.modules.get("ctranslate2") is None
            assert sys.modules.get("faster_whisper") is None
  - NOTE: this test takes NO monkeypatch argument for the probes — only the autouse fixture applies.
    Do NOT patch anything inside it; do NOT move it into a subprocess (then it could not observe the
    fixture). The `sys.modules.get(...) is None` assertions prove the blocker entries remain None in
    sys.modules under the fixture (no real module object loaded as a side effect). Do NOT write
    `"torch" not in sys.modules` here — that form is the HARNESS's tripwire (which runs in a session
    where the key was never planted) and would FAIL on a correct fixture.
  - RED→GREEN (PART A durable): before Task 1 the three probe assertions are RED (the real version
    string / True / >=1 devices; and `sys.modules.get("torch")` is a real module object or absent,
    not None); after Task 1 all lines are GREEN.

Task 4: EDIT tests/test_cuda_check.py — module docstring (make the claim true by construction)
  - ANCHOR (:7-9): "All tests here are HERMETIC: the / probes (is_cuda_available / _cuda_device_count /
    _torch_cuda_available / _ctranslate2_version) are monkeypatched — a real ctranslate2/torch import is /
    never triggered in-process (AGENTS.md: heavy CUDA loads are minutes)."
  - NEW: keep the sentence, then add: "Enforced BY CONSTRUCTION: the autouse _block_heavy_imports
    fixture plants None in sys.modules for torch/ctranslate2/faster_whisper (BUG-006), so a forgotten
    probe patch can never leak a heavy import into the pytest process (which would trip
    test_native_editor_harness's 'torch must never load' assertion in a whole-directory run)."

Task 5: VERIFY (GREEN)
  - timeout 120 .venv/bin/python -m pytest tests/test_cuda_check.py tests/test_native_editor_harness.py -q   (bash 180)
    → all pass, incl. the new test_blocker_degrades_unpatched_probes (run it alone too:
    `timeout 120 .venv/bin/python -m pytest tests/test_cuda_check.py -q -k blocker_degrades`)
  - timeout 1500 .venv/bin/python -m pytest tests -q --tb=short -p no:cacheprovider --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py   (bash 1560) → 0 failed
  - git status --short == " M tests/test_cuda_check.py" only (plus any parallel-task files — not yours).
```

### Implementation Patterns & Key Details

```python
# The autouse blocker — THE fix (hermetic by construction):
@pytest.fixture(autouse=True)
def _block_heavy_imports(monkeypatch):
    for name in ("torch", "ctranslate2", "faster_whisper"):
        monkeypatch.setitem(sys.modules, name, None)      # None entry → `import name` raises ImportError

# Why it is safe: cuda_check's probes degrade on ANY exception:
def _ctranslate2_version():
    try:
        import ctranslate2          # raises ImportError under the blocker
        return getattr(ctranslate2, "__version__", "<unknown>")
    except Exception:
        return "<not installed>"    # _main() still prints + still resolves + still returns 1

# The CPU test now mirrors its sibling (all three probes patched) AND proves the blocker:
monkeypatch.setattr(cuda_check, "_ctranslate2_version", lambda: "<not installed>")
...
assert "ctranslate2_version=<not installed>" in out
```

### Integration Points

```yaml
TEST-ONLY:
  - tests/test_cuda_check.py: "+pytest import; +autouse _block_heavy_imports; CPU test patches all 3 probes + asserts"
PRODUCTION: UNCHANGED (voice_typing/cuda_check.py — its lazy try/except probes are what make the blocker safe)
VICTIM: UNCHANGED (tests/test_native_editor_harness.py — _HEAVY assertion stays strict)
DOCS: AGENTS.md UNCHANGED (its "never triggered in-process" claim becomes true); the test module docstring updated
PARALLEL: P1.M2.T2.S1 edits ctl.py + tests/test_voicectl.py — disjoint
```

## Validation Loop

### Level 1: Syntax + the mechanism (immediate)
```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python -m py_compile tests/test_cuda_check.py && echo "L1 py_compile OK"
.venv/bin/python -c "import sys; sys.modules['ctranslate2']=None
try:
    import ctranslate2; print('FAIL: import succeeded')
except ImportError as e: print('L1 mechanism OK:', e)"
# Expected: py_compile OK; "L1 mechanism OK: import of ctranslate2 halted; None in sys.modules"
```

### Level 2: The focused RED→GREEN proof (one process, collection order)
```bash
cd /home/dustin/projects/voice-typing
# (1) PART A — after Task 1 ONLY (fixture present, CPU probe still unpatched):
timeout 120 .venv/bin/python -m pytest tests/test_cuda_check.py tests/test_native_editor_harness.py -q     # bash-tool timeout 180
# Expected: ALREADY GREEN — the blocker alone stops the pollution. (Pre-fix this exact command is
# the RED reproduction: 1 failed, the harness 'torch must never load' assertion.)
# (2) The check that can FAIL for a broken blocker (Task 3) — run alone:
timeout 120 .venv/bin/python -m pytest tests/test_cuda_check.py -q -k blocker_degrades
# Expected: pass. Remove/neutralize the fixture (mentally: not autouse, delitem, wrong name) → this
# test goes RED (the real imports succeed on this install). That is the whole point.
# (3) After Tasks 2-4, re-run (1) → still all pass, incl. test_seeded_start_over_budget_applies_via_real_tokenizer.
```

### Level 3: The whole-directory hermetic sweep (THE gate — AGENTS.md expects CLEAN)
```bash
cd /home/dustin/projects/voice-typing
timeout 1500 .venv/bin/python -m pytest tests -q --tb=short -p no:cacheprovider \
  --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py     # bash-tool timeout 1560
# Expected: 0 failed, +1 passed vs the 1657-passed baseline (the new
# test_blocker_degrades_unpatched_probes), 2 skipped — i.e. 1658 passed / 0 failed / 2 skipped. If a red appears ONLY in tests/test_voicectl.py, it is the parallel
# P1.M2.T2.S1's in-flight state (or its documented pre-existing BUG-004 red) — record it; not this task.
```

### Level 4: Scope + no-leak guard + the mechanism on the REAL probe
```bash
cd /home/dustin/projects/voice-typing
git status --short          # this task: " M tests/test_cuda_check.py" ONLY (plus parallel-task files)
git diff --stat tests/test_native_editor_harness.py voice_typing/cuda_check.py AGENTS.md   # expect: empty
# The None-in-sys.modules mechanism applied to the REAL (unpatched) probe — no pytest, no capsys:
.venv/bin/python -c "import sys; [sys.modules.__setitem__(n, None) for n in ('torch','ctranslate2','faster_whisper')]; from voice_typing import cuda_check; print(cuda_check._ctranslate2_version())"
# Expected: prints exactly `<not installed>`. If it prints a real version (e.g. 4.x.x), the mechanism
# is misunderstood (a None entry did not stop the import) — STOP and fix before proceeding.
# (Do NOT use `pytest -s | grep`: the CPU test reads its output via capsys, so under `-s` the line
# never reaches stdout — that check can never pass. Task 2's in-test assertion covers the patched path.)
```

## Final Validation Checklist

### Technical Validation
- [ ] py_compile OK; the `None`-entry mechanism proven on the REAL probe (Level 4 one-liner prints `<not installed>`; Level 1 one-liner raises ImportError).
- [ ] `test_blocker_degrades_unpatched_probes` exists, takes no probe monkeypatch, and PASSES (Level 2 step 2).
- [ ] Focused run (cuda_check + harness, one process) green after Task 1 alone AND after Tasks 2-4.
- [ ] Whole-directory sweep: 0 failed (or the only reds are in the parallel task's test_voicectl.py — recorded).

### Feature Validation
- [ ] Autouse fixture present (autouse=True, named `_block_heavy_imports`, uses `monkeypatch.setitem`); CPU test patches all three probes and asserts `ctranslate2_version=<not installed>` (patched-path determinism only — NOT the blocker proof).
- [ ] **The blocker's own proof**: `test_blocker_degrades_unpatched_probes` asserts the three REAL probes degrade under the fixture and that the blocker entries remain None in sys.modules (`sys.modules.get(...) is None` ×3 — NOT `not in sys.modules`, which is False-by-key under a correct fixture).
- [ ] `rc == 1`, `VERDICT=cpu-fallback-required`, tiny.en/int8/cpu line still asserted.
- [ ] The harness `_HEAVY` assertion is untouched and passes in the combined run.

### Code Quality Validation
- [ ] Uses `monkeypatch.setitem` (restores prior entries; no leak).
- [ ] Only `tests/test_cuda_check.py` modified; harness/cuda_check.py/AGENTS.md unchanged.
- [ ] Module docstring states the by-construction guarantee.

### Documentation & Deployment
- [ ] No AGENTS.md edit (forbidden by the item); no README/ACCEPTANCE edits (item DOCS: none).

## Anti-Patterns to Avoid

- ❌ Don't weaken, move, or subprocess the harness's `_HEAVY` assertion — it is the legitimate tripwire (Critical #3).
- ❌ Don't rely on the CPU test's `ctranslate2_version=<not installed>` assertion as proof of the blocker — the probe is patched to return that literal; only Task 3's unpatched-probe test can fail for a broken fixture (Critical #4).
- ❌ Don't skip Task 3 or fold it into the CPU test — it is the ONLY check that fails when Part A is broken.
- ❌ Don't use `pytest -s | grep` to inspect capsys-captured output — it never reaches stdout (Level 4 note).
- ❌ Don't use `monkeypatch.delitem` or a bare `sys.modules[name] = None` — setitem is what restores on teardown (Critical #1/#2).
- ❌ Don't edit `voice_typing/cuda_check.py` to "fix" this — the probes already degrade; the leak is purely test-side.
- ❌ Don't edit AGENTS.md (explicitly forbidden; its claim becomes true by virtue of the fix).
- ❌ Don't skip the sweep because "the focused run passed" — the whole-directory run is the gate (Critical #6).
- ❌ Don't "fix" a red in tests/test_voicectl.py — it is the parallel task's (Gotcha #7).
- ❌ Don't run pytest without the inner timeout / with a bash timeout below the contract's (120→180, 1500→1560).

---

**Confidence Score: 9.5/10** — the defect, the exact under-patched lines, the real import site, the sibling idiom, and the victim assertion are all confirmed at the source; the fix is a ~15-line test-only change with a documented Python mechanism (`None` in `sys.modules` → `ImportError`) that the production probes already tolerate; and the verification is the contract's own RED→GREEN focused command plus the full sweep with a known baseline. The −0.5 reserves only the parallel task's possible in-flight red in `test_voicectl.py` appearing in the sweep, which the PRP explicitly scopes out.

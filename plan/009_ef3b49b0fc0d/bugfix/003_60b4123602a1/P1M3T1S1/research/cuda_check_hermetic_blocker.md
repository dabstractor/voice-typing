# Research — P1.M3.T1.S1 Autouse heavy-import blocker in tests/test_cuda_check.py + patch _ctranslate2_version (BUG-006)

Ground truth verified 2026-12-19 by reading tests/test_cuda_check.py (whole file, 96 lines),
voice_typing/cuda_check.py (_main + the three lazy probes), the victim assertion in
tests/test_native_editor_harness.py, and the parallel PRP.

---

## 1. The defect, confirmed at the source

`tests/test_cuda_check.py::test_main_cpu_verdict_exit_1_and_tiny_en` (:74-85):
```
    monkeypatch.setattr(cuda_check, "_cuda_device_count", lambda: (0, "no CUDA-capable ..."))
    monkeypatch.setattr(cuda_check, "_torch_cuda_available", lambda: False)
    rc = cuda_check._main()          # <- still calls the REAL _ctranslate2_version()
```
`cuda_check._main()` (:145-168) calls, in order: `_cuda_device_count()` :160 (patched),
`_ctranslate2_version()` :161 (NOT patched → `import ctranslate2` at :92 — REAL), `_torch_cuda_available()`
:163 (patched → never imports torch here), `_verdict()`, `resolve_device_and_models()`, `is_cuda_available()`.
So the ONLY real heavy import in this test is `import ctranslate2` (the PRD's teardown hook
attributes BOTH torch and ctranslate2 to this test — ctranslate2's package init is what pulls the
heavy native stack into the process; whichever it is, the blocker below makes it irrelevant).

The sibling `test_main_cuda_prints_verdict_and_single_model_line` (:58-72) patches ALL THREE probes
(incl. `monkeypatch.setattr(cuda_check, "_ctranslate2_version", lambda: "4.x-test")`) — the pattern to
mirror in the CPU test.

The file header (:1-11) and AGENTS.md CLAIM the file is hermetic ("a real ctranslate2/torch import is
never triggered in-process") — false for the CPU test today.

## 2. The victim (do NOT edit it — keep it strict)

`tests/test_native_editor_harness.py`:
- :56 `_HEAVY = ("torch", "ctranslate2", "RealtimeSTT")`
- :142-143 in `test_seeded_start_over_budget_applies_via_real_tokenizer` (:131-148):
  `for heavy in _HEAVY: assert heavy not in sys.modules, f"{heavy} must never load for a seeded start"`
This is a LEGITIMATE tripwire for the seeded-start path (P1.M3.T1.S1 of plan 002_849a54d224ec). It must
stay strict. Each file passes alone; the whole-directory sweep reports `1 failed, 1657 passed`
(order-dependent: test_cuda_check runs first, pollutes sys.modules). AGENTS.md says the daemon suite
must be CLEAN and any FAILED is a new failure — so a REAL reintroduced heavy import would be masked.

## 3. The fix (two parts, both in tests/test_cuda_check.py ONLY)

### Part A — autouse sys.modules blocker (hermetic by construction)
```python
import pytest   # (add to the imports)

@pytest.fixture(autouse=True)
def _block_heavy_imports(monkeypatch):
    """BUG-006: make the file hermetic BY CONSTRUCTION. A None entry in sys.modules makes
    `import torch` / `import ctranslate2` / `import faster_whisper` raise ImportError in this
    process; cuda_check's lazy probes already catch that and degrade ('<not installed>' / 0
    devices / False), so every test still exercises its real code path with NO heavy module
    ever loaded — regardless of which probe a test forgets to patch."""
    for name in ("torch", "ctranslate2", "faster_whisper"):
        monkeypatch.setitem(sys.modules, name, None)
```
Mechanism: `sys.modules["torch"] = None` → `import torch` raises `ImportError` (Python's documented
behavior: a None entry means "import failed"). `_ctranslate2_version` catches `Exception` → returns
`"<not installed>"`; `_cuda_device_count` catches → `(0, "...raised: ImportError(...)")`;
`_torch_cuda_available` catches → `False`. The real `_main()` still runs end-to-end. `monkeypatch.setitem`
restores the previous sys.modules entries on teardown (the blocker cannot leak into other files).
NOTE: if torch/ctranslate2 were ALREADY imported by an earlier test in the same session (e.g. a real
model suite), setitem replaces the entry with None for this file's tests and restores it — correct
either way.

### Part B — patch `_ctranslate2_version` in the CPU test (mirror the sibling; belt + suspenders)
```
    monkeypatch.setattr(cuda_check, "_ctranslate2_version", lambda: "<not installed>")
```
With Part A in place this is redundant for hermeticity, but it makes the CPU test's OUTPUT deterministic
(`ctranslate2_version=<not installed>`) and documents intent (the sibling's idiom). Add an assertion
`"ctranslate2_version=<not installed>" in out` so the test proves the blocker + the patch are effective.

### NOT in scope
- The harness assertion (:142-143) stays strict — do not weaken, move, or spawn a fresh interpreter
  there (the PRD offered that as the alternative; the blocker is the cleaner, file-local fix).
- cuda_check.py is UNCHANGED (its lazy probes already degrade correctly — that is what makes the
  blocker safe). AGENTS.md unchanged (its hermetic claim becomes TRUE again).
- The `test_module_import_stays_cuda_free` test (:87-96) already uses a fresh interpreter — unchanged.

## 4. Verification (the contract's commands — use exactly)

Focused (proves both files green together in ONE process, in collection order — the failing sequence):
```
timeout 120 .venv/bin/python -m pytest tests/test_cuda_check.py tests/test_native_editor_harness.py -q
```
(bash-tool timeout 180). Before the fix this reproduces the failure? Only if cuda_check runs first
AND the harness test asserts — yes: that's exactly the order given. So this command is RED→GREEN.

Prove the blocker works even for an UNPATCHED probe (the "by construction" claim):
``.venv/bin/python -c "import sys; sys.modules['ctranslate2']=None; import ctranslate2"`` → ImportError.

Whole-directory sweep (AGENTS.md: expect 0 failed; `--ignore` the two real-model suites):
```
timeout 1500 .venv/bin/python -m pytest tests -q --tb=short -p no:cacheprovider \
  --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py
```
(bash-tool timeout 1560). Expect `0 failed` (the PRD's baseline was 1 failed / 1657 passed / 2 skipped
in 121 s). Note the parallel task P1.M2.T2.S1 (ctl.py parse_argv) may have its own in-flight state in
tests/test_voicectl.py — if a red appears there, it is NOT this task's (record it; this task's files
are test_cuda_check.py and the unchanged harness).

## 5. Scope + disjointness
Files: tests/test_cuda_check.py ONLY (imports + autouse fixture + the CPU-test patch). The parallel
P1.M2.T2.S1 edits voice_typing/ctl.py + tests/test_voicectl.py — disjoint. The harness file is
NOT edited (its assertion stays strict). No source changes. ruff optional (/home/dustin/.local/bin/ruff);
mypy N/A.

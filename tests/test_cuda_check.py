"""P1.M1.T2.S1 — cuda_check single-model contract (Rev 2 §4.2ter/§4.2quater).

cuda_check resolves exactly {device, compute_type, model}: ONE model (the small
model) serves BOTH realtime partials and finals. CUDA path = small.en /
float32 / cuda; the PRD §4.4 CPU fallback = tiny.en / int8 / cpu, applied
REGARDLESS of any caller-supplied defaults. All tests here are HERMETIC: the
probes (is_cuda_available / _cuda_device_count / _torch_cuda_available /
_ctranslate2_version) are monkeypatched — a real ctranslate2/torch import is
never triggered in-process (AGENTS.md: heavy CUDA loads are minutes).
Enforced BY CONSTRUCTION: the autouse _block_heavy_imports fixture plants None
in sys.modules for torch/ctranslate2/faster_whisper (BUG-006), so a forgotten
probe patch can never leak a heavy import into the pytest process (which would
trip test_native_editor_harness's "torch must never load" assertion in a
whole-directory run).

Run: timeout 600 .venv/bin/python -m pytest tests/test_cuda_check.py -q
"""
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


def test_cuda_defaults_is_three_key_single_model():
    assert set(cuda_check.CUDA_DEFAULTS) == {"device", "compute_type", "model"}
    assert cuda_check.CUDA_DEFAULTS == {
        "device": "cuda",
        "compute_type": "float16",
        "model": "small.en",
    }


def test_cpu_fallback_is_three_key_single_model():
    assert set(cuda_check.CPU_FALLBACK) == {"device", "compute_type", "model"}
    assert cuda_check.CPU_FALLBACK == {
        "device": "cpu",
        "compute_type": "int8",
        "model": "tiny.en",
    }


def test_resolve_cuda_returns_fresh_copy_of_defaults(monkeypatch):
    monkeypatch.setattr(cuda_check, "is_cuda_available", lambda: True)
    r = cuda_check.resolve_device_and_models()
    assert r == cuda_check.CUDA_DEFAULTS and r is not cuda_check.CUDA_DEFAULTS
    r["model"] = "mutated"  # caller may mutate freely
    assert cuda_check.CUDA_DEFAULTS["model"] == "small.en"


def test_resolve_cpu_returns_fallback_regardless_of_defaults(monkeypatch):
    monkeypatch.setattr(cuda_check, "is_cuda_available", lambda: False)
    custom = {"device": "cuda", "compute_type": "float32", "model": "base.en"}
    assert cuda_check.resolve_device_and_models(custom) == cuda_check.CPU_FALLBACK
    assert cuda_check.resolve_device_and_models() == cuda_check.CPU_FALLBACK


def test_resolve_custom_defaults_pass_through_on_cuda(monkeypatch):
    monkeypatch.setattr(cuda_check, "is_cuda_available", lambda: True)
    custom = {"device": "cuda", "compute_type": "float32", "model": "base.en"}
    assert cuda_check.resolve_device_and_models(custom) == custom


def test_main_cuda_prints_verdict_and_single_model_line(monkeypatch, capsys):
    monkeypatch.setattr(
        cuda_check, "_cuda_device_count",
        lambda: (1, "1 cuda device(s) visible to ctranslate2"),
    )
    monkeypatch.setattr(cuda_check, "_torch_cuda_available", lambda: True)
    monkeypatch.setattr(cuda_check, "_ctranslate2_version", lambda: "4.x-test")
    rc = cuda_check._main()
    out = capsys.readouterr().out
    assert rc == 0
    assert "ctranslate2_version=4.x-test" in out and "cuda_device_count=1" in out
    assert "VERDICT=cuda-ok" in out
    assert "resolved: device=cuda compute_type=float16 model=small.en" in out
    assert "final_model" not in out and "realtime_model" not in out  # the collapse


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


def test_module_import_stays_cuda_free():
    # Hermetic: a fresh interpreter must be able to import the module without
    # ever loading ctranslate2 (the import stays lazy inside _cuda_device_count).
    code = (
        "import sys, voice_typing.cuda_check; "
        "sys.exit(0 if 'ctranslate2' not in sys.modules else 1)"
    )
    subprocess.run([sys.executable, "-c", code], check=True)

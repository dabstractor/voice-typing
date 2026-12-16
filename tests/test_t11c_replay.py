"""tests/test_t11c_replay.py — hermetic tests for tools/asr-lab/t11c_replay.py (P1.M4.T6.S1).

    timeout 60 .venv/bin/python -m pytest tests/test_t11c_replay.py -q

NO torch, NO model, NO GPU: the CLI cases run the harness in a SUBPROCESS (bounded), the
unit cases import the module and pin the pure helpers. The heavy-import law (BUG-006
lesson) is pinned twice: in-process (module load adds nothing heavy to sys.modules) and
in a dry-run subprocess with an EMPTY PATH (any nvidia-smi call would flip the dry run to
NOT RUN / exit 3 and fail the test).
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "asr-lab" / "t11c_replay.py"
PYTHON = sys.executable  # the venv python when run under `.venv/bin/python -m pytest`

_HEAVY_ROOTS = ("torch", "ctranslate2", "faster_whisper", "RealtimeSTT")
_HEAVY_EXACT = ("voice_typing.prompt_engine", "voice_typing.daemon")


def _heavy_keys(namespace: set[str] | None = None) -> list[str]:
    keys = namespace if namespace is not None else set(sys.modules)
    return [k for k in keys
            if k.split(".")[0] in _HEAVY_ROOTS or k in _HEAVY_EXACT]


@pytest.fixture(scope="module")
def harness():
    """Import the harness ONCE for the in-process cases (registered under a unique name so
    dataclasses' module lookup works; removed afterwards)."""
    before = set(sys.modules)
    spec = importlib.util.spec_from_file_location("t11c_under_test", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["t11c_under_test"] = mod
    try:
        spec.loader.exec_module(mod)
        leaked = _heavy_keys(set(sys.modules) - before)
        assert not leaked, f"importing the harness loaded heavy modules: {leaked}"
        yield mod
    finally:
        sys.modules.pop("t11c_under_test", None)


# --- (a) the heavy-import law (in-process) -------------------------------------------------------
def test_module_import_is_light():
    before = set(sys.modules)
    spec = importlib.util.spec_from_file_location("t11c_light_probe", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["t11c_light_probe"] = mod
    try:
        spec.loader.exec_module(mod)
        leaked = _heavy_keys(set(sys.modules) - before)
        assert not leaked, f"module load pulled in heavy modules: {leaked}"
        # the pure helpers must exist at module level (the test pins them below)
        for fn in ("norm_tokens", "count_ngram", "terms_in", "term_recall",
                   "unwanted_substitutions", "verdict", "build_profile"):
            assert callable(getattr(mod, fn)), fn
    finally:
        sys.modules.pop("t11c_light_probe", None)


# --- (b) --help ----------------------------------------------------------------------------------
def test_help_exits_zero():
    proc = subprocess.run([PYTHON, str(SCRIPT), "--help"], capture_output=True,
                          text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert "Usage" in proc.stdout
    assert "Mode A" in proc.stdout          # the [Mode A] usage header
    assert "NOT RUN" in proc.stdout         # exit codes documented
    assert "dry-run" in proc.stdout         # the preflight bypass documented


# --- (c) forced NOT RUN: record + reason + scratch teardown ---------------------------------------
def test_forced_not_run_writes_record_and_cleans_scratch(tmp_path):
    proc = subprocess.run(
        [PYTHON, str(SCRIPT), "--min-free-mib", "999999",
         "--scratch-root", str(tmp_path), "--out", str(tmp_path),
         "--copy-to", str(tmp_path / "copy")],
        capture_output=True, text=True, timeout=120)
    assert proc.returncode == 3, (proc.returncode, proc.stdout, proc.stderr)
    record = tmp_path / "t11c_results.md"
    assert record.exists(), "the NOT RUN record must land at the same output path"
    text = record.read_text(encoding="utf-8")
    assert "Status: NOT RUN" in text
    assert "reason:" in text
    assert "gpu_busy" in text or "cuda_unavailable" in text
    # scratch torn down: no t11c-* DIRECTORY under the scratch root (the record file itself
    # is named t11c_results.md and is expected)
    leftover = [p for p in tmp_path.iterdir() if p.name.startswith("t11c-") and p.is_dir()]
    assert not leftover, f"scratch left behind: {leftover}"


# --- (d) --dry-run bypasses the preflight entirely (empty PATH kills any nvidia-smi) --------------
def test_dry_run_bypasses_preflight(tmp_path):
    empty_bin = tmp_path / "emptybin"
    empty_bin.mkdir()
    wrapper = tmp_path / "wrapper.py"
    wrapper.write_text(
        "import runpy, sys\n"
        "sys.argv = ['t11c_replay.py', '--dry-run', '--scratch-root', "
        f"{str(tmp_path)!r}, '--out', {str(tmp_path)!r}, '--copy-to', "
        f"{str(tmp_path / 'copy')!r}]\n"
        "code = 0\n"
        "try:\n"
        f"    runpy.run_path({str(SCRIPT)!r}, run_name='__main__')\n"
        "except SystemExit as e:\n"
        "    code = e.code if isinstance(e.code, int) else 0\n"
        "bad = [k for k in sys.modules if k.split('.')[0] in "
        f"{_HEAVY_ROOTS!r} or k in {_HEAVY_EXACT!r}]\n"
        "print('HEAVY-LEAK:', bad)\n"
        "print('EXIT:', code)\n"
        "sys.exit(1 if bad else 0)\n",
        encoding="utf-8")
    proc = subprocess.run([PYTHON, str(wrapper)], capture_output=True, text=True,
                          timeout=90, env={"PATH": str(empty_bin), "HOME": str(tmp_path)})
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert "HEAVY-LEAK: []" in proc.stdout, "dry run must import nothing heavy"
    assert "EXIT: 0" in proc.stdout, (
        "dry run must exit 0 on a busy/GPU-less box — an nvidia-smi call would flip it "
        "to NOT RUN / exit 3")
    # the utterance table is printed: uid, category, source, derived terms per row
    assert "d01" in proc.stdout and "domain" in proc.stdout and "tts" in proc.stdout
    assert "PipeWire" in proc.stdout, "derived terms must be shown per row"
    # no record, no copy, no scratch
    assert not (tmp_path / "t11c_results.md").exists(), "dry run writes NO record"
    assert not (tmp_path / "copy").exists(), "dry run writes NO copy"
    leftover = [p for p in tmp_path.iterdir() if p.name.startswith("t11c-") and p.is_dir()]
    assert not leftover, f"dry run left scratch behind: {leftover}"


# --- (e) the profile is terms-only -----------------------------------------------------------------
def test_profile_has_terms_and_no_rules(harness, tmp_path):
    terms = ("Hyprland", "PipeWire", "faster-whisper")
    hints, counts = harness.build_profile(tmp_path, terms)
    assert hints == list(terms)
    assert counts["rules_on"] == 0, "a term added WITHOUT a correction spelling yields no rule"
    assert counts["rules_off"] == 0
    assert counts["terms"] == len(terms)


# --- (f) the metric law: normalized, whole-word, never substrings ----------------------------------
def test_metrics(harness):
    terms = harness.DEFAULT_TERMS
    # confusable: "highland" is NOT a profile term
    assert harness.terms_in("We hiked across the highland hills in the rain.", terms) == ()
    # normalization: "faster whisper" matches "faster-whisper"; case-insensitive
    assert harness.terms_in("faster whisper runs on CUDA", ("faster-whisper",)) == ("faster-whisper",)
    assert harness.terms_in("I use HYPRLAND daily", ("Hyprland",)) == ("Hyprland",)
    # whole-word boundaries only: "tmux" must NOT match inside "tmuxinator"
    assert harness.terms_in("tmuxinator is great", ("tmux",)) == ()
    # recall: PipeWire heard exactly; WirePlumber split into two tokens -> 1 of 2 occurrences
    rec = harness.term_recall(
        [("I restarted PipeWire and WirePlumber.", "I restarted PipeWire and Wire Plumber.")],
        terms)
    assert rec == 0.5, rec
    # a confusable reference carries NO term occurrences -> recall is None (renders "—")
    assert harness.term_recall(
        [("We hiked across the highland hills.", "We hiked across the Hyprland hills.")],
        terms) is None
    # unwanted substitutions: hyp "Hyprland" against a ref without it -> exactly 1
    assert harness.unwanted_substitutions(
        [("We hiked across the highland hills.", "We hiked across the Hyprland hills.")],
        terms) == 1
    # unrelated sentence: ANY term in the hypothesis counts
    assert harness.unwanted_substitutions(
        [("Please pick up bread, milk, and apples.", "Please pick up PipeWire and apples.")],
        terms) == 1
    # a faithful hypothesis adds no substitutions
    assert harness.unwanted_substitutions(
        [("I restarted PipeWire and WirePlumber.", "I restarted PipeWire and WirePlumber.")],
        terms) == 0


# --- (g) the verdict rule: three synthetic stat sets ------------------------------------------------
def test_verdict_rules(harness):
    v = harness.verdict
    # BENEFIT: recall +0.20 >= +0.10, subs 2 <= 2+1, lag 1.1 <= max(1.25*1.0, 1.25) = 1.25
    assert v(0.5, 0.7, 2, 2, 1.0, 1.1) == "BENEFIT"
    # HARMFUL via substitutions: 5 > 2+1
    assert v(0.5, 0.7, 2, 5, 1.0, 1.1) == "HARMFUL"
    # HARMFUL via latency: bound = max(1.25*0.5, 0.5+0.25) = 0.75; 2.0 exceeds it
    assert v(0.5, 0.7, 2, 2, 0.5, 2.0) == "HARMFUL"
    # NO MEASUREABLE BENEFIT: recall gain 0.05 < 0.10
    assert v(0.5, 0.55, 2, 2, 1.0, 1.1) == "NO MEASUREABLE BENEFIT"
    # missing lag (paced lane not run): latency clause unevaluable, recall still decides
    assert v(0.5, 0.7, 2, 2, None, None) == "BENEFIT"
    assert v(0.5, 0.55, 2, 2, None, None) == "NO MEASUREABLE BENEFIT"
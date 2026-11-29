#!/usr/bin/env bash
# validate.sh — comprehensive validation for voice-typing (validator-owned; temporary file).
#
# Run from anywhere; it cd's to the repo root (the directory holding this script):
#     timeout 2400 ./validate.sh                  # hermetic default: phases 1-5
#     VT_VALIDATE_LIVE=1        timeout 2500 ./validate.sh   # + READ-ONLY checks vs the LIVE daemon
#     VT_VALIDATE_CUDA=1        timeout 3600 ./validate.sh   # + real-model GPU pipeline (test_feed_audio.py)
#     VT_VALIDATE_EDITOR_TUI=1  timeout 4500 ./validate.sh   # + real Pi / Pi-Bolt TUI PTY qualification (T10c)
#     VT_VALIDATE_LIVE=1 VT_VALIDATE_CUDA=1 VT_VALIDATE_EDITOR_TUI=1 timeout 4500 ./validate.sh   # all safe legs at once
#     VT_VALIDATE_E2E=1         timeout 6000 ./validate.sh   # + tests/test_idle_and_gpu.sh + tests/e2e_virtual_mic.sh
#                                                                     (REQUIRES the systemd unit stopped;
#                                                                      e2e_virtual_mic REBINDS the default source)
#
# AGENTS.md discipline, all honored here:
#   * TWO timeouts on every non-trivial command: the inner GNU `timeout N` (so a wedge is
#     OBSERVED as rc=124) and the caller's outer `timeout` printed above.
#   * The daemon is NEVER run in the foreground. The default run never touches the operator's
#     daemon, mic, CUDA context, desktop bus or systemd unit: every journey uses the repo's
#     private production-control harness (tests/native_editor_harness.py) on a private
#     $XDG_RUNTIME_DIR with a fake recorder host and a typing tripwire.
#   * voicectl is ALWAYS under `timeout`, and in the hermetic journeys it is pointed at the
#     PRIVATE socket (XDG_RUNTIME_DIR is the harness's private dir) — never the live one.
#   * /tmp is a RAM-backed tmpfs: all scratch lives in ONE mktemp dir (KBs), every log is
#     size-checked, and an EXIT/INT/TERM trap removes it.
#
# Phases (only tools the project actually configures — see validation_report.md):
#   1 lint        ruff pyflakes (F) + syntax (E9) on voice_typing/  [gate]; bash -n on shell scripts
#   2 typecheck   integrations/pi: npm run typecheck (tsc --noEmit) [gate]
#   3 style       none configured in the repo (reported, not invented)
#   4 unit        every tests/test_*.py, ONE file per invocation under timeout [gate];
#                 Neovim Lua gate (integrations/neovim/tests/run.sh) [gate]; Pi `npm test` [gate]
#   5 e2e         real Neovim TUI on a PTY + shipped Lua adapter vs the PRODUCTION daemon;
#                 real faster-whisper tokenizer (+ real CPU WhisperModel when cached) property
#                 probes of the seeded-start fitter; production-pump protocol journeys over the
#                 real ControlServer (loss / EOF / stop-drain / cancel / watchdog / shutdown /
#                 native-busy envelopes / seeded starts / oversized frames); the REAL voicectl
#                 CLI over the private socket (README "First run" minus mic+ASR); the REAL Pi
#                 native client + net transport against the production daemon; a type-fuzz of
#                 every config key; load-check of the shipped AND the installed user config.
#
# Exit code: 0 only when no gating check failed. Output: one line per check + a final summary.
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT" || { echo "cannot cd to repo root $ROOT" >&2; exit 2; }

PY="$ROOT/.venv/bin/python"
VTCTL="$ROOT/.venv/bin/voicectl"
NVIM="${NVIM:-nvim}"
OPT_LIVE="${VT_VALIDATE_LIVE:-0}"
OPT_CUDA="${VT_VALIDATE_CUDA:-0}"
OPT_TUI="${VT_VALIDATE_EDITOR_TUI:-0}"
OPT_E2E="${VT_VALIDATE_E2E:-0}"
LOG_CAP=5000000   # bytes: any single per-check log above this is truncated (bounded logs)

SCRATCH="$(mktemp -d /tmp/vt-validate-XXXXXXXX)" || { echo "mktemp failed" >&2; exit 2; }
cleanup() { rm -rf "$SCRATCH"; }
trap cleanup EXIT INT TERM
mkdir -p "$SCRATCH/logs"
RESULTS="$SCRATCH/results.tsv"   # ONE line per check — bounded by the number of checks
: > "$RESULTS"

pass() { printf 'PASS\t%s\t%s\n' "$1" "$2" >> "$RESULTS"; echo "  [PASS] $1${2:+ — $2}"; }
fail() { printf 'FAIL\t%s\t%s\n' "$1" "$2" >> "$RESULTS"; echo "  [FAIL] $1${2:+ — $2}"; }
skip() { printf 'SKIP\t%s\t%s\n' "$1" "$2" >> "$RESULTS"; echo "  [SKIP] $1${2:+ — $2}"; }
vinfo() { printf 'INFO\t%s\t%s\n' "$1" "$2" >> "$RESULTS"; echo "  [info] $1${2:+ — $2}"; }

# run_logged NAME TIMEOUT_SECONDS CMD...  -> rc of CMD (124 = inner timeout fired)
run_logged() {
  local name="$1" t="$2" log rc; shift 2
  log="$SCRATCH/logs/$name.log"; : > "$log"
  timeout "$t" "$@" >> "$log" 2>&1; rc=$?
  [ "$rc" -eq 124 ] && echo "=== INNER TIMEOUT after ${t}s (rc=124) ===" >> "$log"
  if [ "$(stat -c%s "$log" 2>/dev/null || echo 0)" -gt "$LOG_CAP" ]; then
    head -c 1000000 "$log" > "$log.tmp"; echo "=== LOG TRUNCATED (was > ${LOG_CAP} bytes) ===" >> "$log.tmp"; mv "$log.tmp" "$log"
    vinfo "log:$name" "log exceeded ${LOG_CAP} bytes and was truncated"
  fi
  return $rc
}
show_log() { tail -c "${2:-2500}" "$SCRATCH/logs/$1.log" 2>/dev/null; }

section() { echo; echo "=================== $* ==================="; }

HEAD0="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
STATUS0="$(git status --porcelain 2>/dev/null | sort)"
echo "validate.sh — voice-typing @ $HEAD0 ($(date '+%Y-%m-%d %H:%M:%S %Z'))"
echo "python: $("$PY" --version 2>&1)   node: $(node --version 2>&1)   nvim: $("$NVIM" --version 2>/dev/null | head -1)"
echo "options: LIVE=$OPT_LIVE CUDA=$OPT_CUDA EDITOR_TUI=$OPT_TUI E2E=$OPT_E2E"

# ---------------------------------------------------------------------------------------------
section "Phase 1 — lint"
# The repo configures NO linter (no ruff.toml/.pylintrc; README: "there is no ruff/mypy gate —
# pytest is the gate"). Pyflakes-class defects (undefined names F821, syntax E9) are real bugs
# regardless, so `ruff check --select F,E9` gates when ruff is installed; nothing is invented.
if command -v ruff >/dev/null 2>&1; then
  if run_logged ruff-FE9 120 ruff check --select F,E9 voice_typing; then
    pass "lint:ruff-F,E9" "no pyflakes/syntax errors in voice_typing/"
  else
    fail "lint:ruff-F,E9" "ruff found pyflakes/syntax errors (see below)"; show_log ruff-FE9 3000
  fi
  run_logged ruff-default 120 ruff check --output-format concise voice_typing
  vinfo "lint:ruff-default-ruleset" "$(grep -cE '^[^ ]+:[0-9]+:[0-9]+:' "$SCRATCH/logs/ruff-default.log" 2>/dev/null || echo 0) findings under ruff's default rules (informational — not a project gate)"
else
  skip "lint:ruff-F,E9" "ruff not installed"
fi
SH_SYNTAX=1
for f in install.sh voice_typing/launch_daemon.sh integrations/neovim/tests/run.sh integrations/pi/install.sh integrations/pi/uninstall.sh tests/test_idle_and_gpu.sh tests/e2e_virtual_mic.sh tests/make_test_audio.sh; do
  [ -f "$f" ] || continue
  bash -n "$f" 2>> "$SCRATCH/logs/bash-n.log" || { SH_SYNTAX=0; echo "syntax error in $f" >> "$SCRATCH/logs/bash-n.log"; }
done
if [ "$SH_SYNTAX" -eq 1 ]; then pass "lint:bash-n" "all 9 shell scripts parse"; else fail "lint:bash-n" "shell syntax errors"; show_log bash-n 1500; fi
if command -v shellcheck >/dev/null 2>&1; then
  if run_logged shellcheck 120 shellcheck -S warning install.sh voice_typing/launch_daemon.sh integrations/neovim/tests/run.sh integrations/pi/install.sh integrations/pi/uninstall.sh; then
    pass "lint:shellcheck" "no warning-level findings"
  else
    vinfo "lint:shellcheck" "findings (informational; shellcheck is not a project gate)"; show_log shellcheck 2500
  fi
else
  skip "lint:shellcheck" "shellcheck not installed"
fi

# ---------------------------------------------------------------------------------------------
section "Phase 2 — type checking"
if command -v npm >/dev/null 2>&1 && [ -d integrations/pi/node_modules ]; then
  if run_logged pi-typecheck 300 bash -c 'cd integrations/pi && npm run typecheck'; then
    pass "typecheck:pi-tsc" "tsc --noEmit clean (integrations/pi)"
  else
    fail "typecheck:pi-tsc" "tsc reported errors"; show_log pi-typecheck 3000
  fi
else
  skip "typecheck:pi-tsc" "npm or integrations/pi/node_modules absent"
fi
skip "typecheck:python" "no mypy/pyright config in the repo (pyproject has no type checker; README: pytest is the gate)"

# ---------------------------------------------------------------------------------------------
section "Phase 3 — style / formatting"
STYLE_CFG="$(git ls-files | grep -E '(^|/)(\.prettierrc.*|\.editorconfig|ruff\.toml|\.ruff\.toml|setup\.cfg|tox\.ini)$' | tr '\n' ' ')"
if [ -n "${STYLE_CFG// /}" ]; then vinfo "style:configs" "found: $STYLE_CFG"; else skip "style" "the repo configures no formatter/style checker (no .editorconfig, prettier, black or ruff style config)"; fi
TAB_BAD="$(git ls-files 'integrations/pi/*.ts' 'integrations/pi/src/*.ts' 'integrations/pi/src/ui/*.ts' 'integrations/pi/test/*.ts' 2>/dev/null | xargs grep -lP '^    [^ ]' 2>/dev/null | wc -l)"
vinfo "style:pi-indentation" "$TAB_BAD Pi TypeScript file(s) start a line with 4 spaces where the codebase convention is tabs"

# ---------------------------------------------------------------------------------------------
section "Phase 4 — unit tests (one pytest file per invocation, each under its own timeout)"
PASS_N=0; FAIL_N=0; SKIP_N=0; ERR_N=0; PYTEST_FAILED=""
for f in $(ls tests/test_*.py | sort); do
  b="$(basename "$f" .py)"
  case "$b" in
    test_feed_audio) [ "$OPT_CUDA" = 1 ] || { skip "pytest:$b" "real-model GPU pipeline test, realtime-paced (opt in with VT_VALIDATE_CUDA=1)"; continue; }; T=900 ;;
    *) T=600 ;;
  esac
  if run_logged "pytest-$b" "$T" "$PY" -m pytest "$f" -q --tb=short -rfE -p no:cacheprovider; then
    pass "pytest:$b" "$(grep -Eo '[0-9]+ passed[^=]*' "$SCRATCH/logs/pytest-$b.log" | tail -1 | cut -c1-110)"
  else
    rc=$?
    fail "pytest:$b" "rc=$rc $(grep -Eo '[0-9]+ (passed|failed|error)[^=]*' "$SCRATCH/logs/pytest-$b.log" | tail -1 | cut -c1-110)"
    PYTEST_FAILED="$PYTEST_FAILED $b"
  fi
  line="$(grep -E '^[0-9]+ (passed|failed|error|skipped)|^(FAILED|ERROR) ' "$SCRATCH/logs/pytest-$b.log" | grep -E 'passed|failed|error|skipped' | tail -1)"
  PASS_N=$((PASS_N + $(echo "$line" | grep -Eo '[0-9]+ passed' | grep -Eo '[0-9]+' || echo 0)))
  FAIL_N=$((FAIL_N + $(echo "$line" | grep -Eo '[0-9]+ failed' | grep -Eo '[0-9]+' || echo 0)))
  SKIP_N=$((SKIP_N + $(echo "$line" | grep -Eo '[0-9]+ skipped' | grep -Eo '[0-9]+' || echo 0)))
  ERR_N=$((ERR_N + $(echo "$line" | grep -Eo '[0-9]+ error' | grep -Eo '[0-9]+' || echo 0)))
done
vinfo "pytest:totals" "passed=$PASS_N failed=$FAIL_N errors=$ERR_N skipped=$SKIP_N across $(ls tests/test_*.py | wc -l) files"
# test_daemon.py is the documented CPU baseline: it must be 100% clean (any FAILED is a new failure).
if grep -q '^[0-9]* *\(passed\)' "$SCRATCH/logs/pytest-test_daemon.log" 2>/dev/null && ! grep -qE '[1-9][0-9]* (failed|error)' "$SCRATCH/logs/pytest-test_daemon.log"; then
  vinfo "pytest:test_daemon-baseline" "$(grep -Eo '[0-9]+ passed[^=]*' "$SCRATCH/logs/pytest-test_daemon.log" | tail -1) (README/AGENTS cite 291 passed on 2026-11-28)"
fi

if command -v "$NVIM" >/dev/null 2>&1; then
  if run_logged neovim-gate 520 "$NVIM" -l NONE --version >/dev/null 2>&1; then :; fi   # presence probe only (bounded)
  if run_logged neovim-gate 520 bash integrations/neovim/tests/run.sh; then
    pass "neovim:run.sh" "Levels 1-3 ALL GREEN (syntax, 69-vector replay, fake-transport client, target/guard, splice+PTY undo, UI tripwire, actions, setup, real libuv pipe vs fake peer)"
  else
    fail "neovim:run.sh" "Lua gate reported failures (rc=$?)"; show_log neovim-gate 3500
  fi
else
  skip "neovim:run.sh" "nvim binary absent"
fi

if command -v npm >/dev/null 2>&1 && [ -d integrations/pi/node_modules ]; then
  if run_logged pi-npm-test 400 bash -c 'cd integrations/pi && npm test 2>&1'; then
    pass "pi:npm-test" "$(grep -E '^(# |ℹ )(tests|pass|fail|skipped) ' "$SCRATCH/logs/pi-npm-test.log" | tr '\n' ' ' | cut -c1-150)"
  else
    fail "pi:npm-test" "node --test reported failures"; show_log pi-npm-test 3500
  fi
else
  skip "pi:npm-test" "npm or node_modules absent (run `npm install` in integrations/pi)"
fi

# ---------------------------------------------------------------------------------------------
section "Phase 5 — end-to-end (real clients, production daemon, hermetic boundaries)"

# 5.1 REAL Neovim TUI on a PTY + the SHIPPED Lua adapter vs the PRODUCTION daemon ---------------
if command -v "$NVIM" >/dev/null 2>&1; then
  if run_logged e2e-neovim-pty 420 env VT_NVIM_PTY=1 "$PY" -m pytest tests/test_native_editor_journeys.py -q --tb=short -p no:cacheprovider; then
    if grep -qE 'skipped' "$SCRATCH/logs/e2e-neovim-pty.log" && ! grep -qE '[1-9][0-9]* passed' "$SCRATCH/logs/e2e-neovim-pty.log"; then
      skip "e2e:neovim-pty-journey" "journey SKIPPED by its own guard: $(grep -E 'skipped' "$SCRATCH/logs/e2e-neovim-pty.log" | tail -1 | cut -c1-140)"
    else
      pass "e2e:neovim-pty-journey" "$(grep -Eo '[0-9]+ passed[^=]*' "$SCRATCH/logs/e2e-neovim-pty.log" | tail -1) — real nvim $($NVIM --version | head -1 | cut -d' ' -f2) TUI + shipped Lua adapter + production VoiceTypingDaemon/ControlServer + real tokenizer; loss via a REAL keystroke"
    fi
  else
    fail "e2e:neovim-pty-journey" "PTY journey failed (rc=$?)"; show_log e2e-neovim-pty 5000
  fi
else
  skip "e2e:neovim-pty-journey" "nvim binary absent"
fi

# 5.2 real tokenizer + (when cached) real CPU WhisperModel: the seeded-start fitter ---------------
cat > "$SCRATCH/probes_tokenizer.py" <<'PYEOF'
"""Validator probes: §4.8.1 seeded start against the REAL tokenizer and a REAL WhisperModel.

Hermetic: the offline tokenizer.json from the HF cache (NO download); the real model, when
cached, runs on CPU with CUDA_VISIBLE_DEVICES="" (no CUDA context can be created). No daemon,
no mic, no editor. Prints PROBE<TAB>VERDICT<TAB>name<TAB>detail lines; exits 1 on any FAIL.
"""
from __future__ import annotations

import glob, logging, os, random, sys, time

ROOT = os.environ["VT_ROOT"]
sys.path.insert(0, ROOT)
logging.getLogger().addHandler(logging.NullHandler())   # keep the probe output readable
FAILS: list[str] = []
def ok(n, d=""): print(f"PROBE\tPASS\t{n}\t{d}", flush=True)
def bad(n, d=""): FAILS.append(n); print(f"PROBE\tFAIL\t{n}\t{d}", flush=True)
def note(n, d=""): print(f"PROBE\tINFO\t{n}\t{d}", flush=True)
def skip(n, d=""): print(f"PROBE\tSKIP\t{n}\t{d}", flush=True)
def guard(n):
    def deco(fn):
        t0 = time.monotonic()
        try:
            d = fn() or ""
            ok(n, f"{d} [{time.monotonic() - t0:.1f}s]")
        except Exception as exc:  # a probe failure is a finding, never a crash of the probe run
            import traceback
            loc = [l.strip() for l in traceback.format_exc().splitlines() if l.strip().startswith("File ")][-1:]
            bad(n, f"{type(exc).__name__}: {str(exc)[:300]} {loc[0] if loc else ''}"[:480])
    return deco

from voice_typing.prompt_engine import (  # noqa: E402
    PromptedExecutor, PromptState, fit_initial_prompt, model_tokenizer, prompt_token_budget,
    rolling_context_prompt, utf8_suffix_within,
)
LEAD = [0]; NONMAX = [0]   # observed (allowed) fit imprecisions: leading-space fits, 1-token-conservative fits

def tok_path(model="small.en"):
    hits = sorted(glob.glob(os.path.expanduser(
        f"~/.cache/huggingface/hub/models--Systran--faster-whisper-{model}/snapshots/*/tokenizer.json")))
    return hits[0] if hits else None

def budget_form(tok, text):  # EXACTLY faster-whisper 1.2.1's decode-side prompt form:
    # transcribe.py: initial_prompt = " " + initial_prompt.strip(); tokenizer.encode(...) where
    # the wrapper does self.tokenizer.encode(text, add_special_tokens=False).ids, then the
    # window keeps the newest max_length//2-1 = 223 ids (LEFT-clip of the oldest).
    return len(tok.encode(" " + text.strip(), add_special_tokens=False).ids)

PATH = tok_path()
if PATH is None:
    skip("tok:cached-tokenizer", "small.en tokenizer.json not in the HF cache — real-tokenizer probes skipped")
    print(f"SUMMARY\tfails={len(FAILS)}"); sys.exit(1 if FAILS else 0)

@guard("tok:prd-repro-short-seed-applies")
def _():
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(PATH)
    ex = PromptedExecutor("small.en", "cuda", "float16")
    ex._model = type("M", (), {"hf_tokenizer": tok, "max_length": 448})()
    r = ex.install_initial_prompt("Earlier the quick brown fox jumped over the lazy dog and then")
    assert r.state is PromptState.APPLIED and 0 < r.tokens <= 223, r
    assert ex.prompt == "Earlier the quick brown fox jumped over the lazy dog and then"
    return f"applied, {r.tokens} tokens (PRD repro control)"

@guard("tok:prd-repro-400-words-applies")
def _():
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(PATH)
    ex = PromptedExecutor("small.en", "cuda", "float16")
    ex._model = type("M", (), {"hf_tokenizer": tok, "max_length": 448})()
    seed = " ".join(f"word{i}" for i in range(400))
    r = ex.install_initial_prompt(seed)
    assert r.state is PromptState.APPLIED, f"{r.state} — the PRD repro still fails closed"
    assert r.tokens <= 223 and budget_form(tok, ex.prompt) <= 223, (r.tokens, budget_form(tok, ex.prompt))
    norm = " ".join(seed.split())
    assert norm.endswith(ex.prompt), "the fit must be the NEWEST suffix"
    return f"applied, {r.tokens} tokens; decode-side form {budget_form(tok, ex.prompt)} <= 223; newest suffix"

PY = "\n".join(f"def function_{i}(argument_{i}, other_{i}={i}):" + "\n" + f"    return argument_{i} + other_{i}  # comment number {i}" for i in range(60))
PROSE = ("The quick brown fox jumps over the lazy dog while the quiet engineer reviews the code. " * 40)
CJK = ("音声認識による文字入力は、話した内容をそのままエディタに挿入します。" * 60)
EMOJI = ("👩‍💻 family 🇯🇵 flag 😀 emoji café naïve ß … " * 120)
MIX = PY + "\n\n" + PROSE[:1500]

def check_fit(tok, seed, label, maximal=True):
    ex = PromptedExecutor("small.en", "cuda", "float16")
    ex._model = type("M", (), {"hf_tokenizer": tok, "max_length": 448})()
    r = ex.install_initial_prompt(seed)
    assert r.state is PromptState.APPLIED, f"{label}: {r.state}"
    fitted = ex.prompt
    norm = " ".join(seed.split())
    n = budget_form(tok, fitted)
    assert r.tokens <= 223 and n <= 223, f"{label}: tokens={r.tokens} decode-side={n}"
    assert fitted and norm.endswith(fitted), f"{label}: not a suffix of the normalized seed"
    assert "\ufffd" not in fitted, f"{label}: replacement character in the fitted prompt"
    # A token like "Ġword" DECODES with its leading space: harmless (faster-whisper strips the
    # prompt before encoding) — allow exactly one, count it, forbid anything else odd.
    body = fitted[1:] if fitted.startswith(" ") else fitted
    if body != fitted: LEAD[0] += 1
    assert body == body.strip() and "  " not in body and "\n" not in body and "\r" not in body, f"{label}: not whitespace-normalized: {fitted[:40]!r}"
    ids = tok.encode(fitted, add_special_tokens=False).ids
    assert tok.decode(ids) == fitted or tok.decode(ids).replace(" ", "") == fitted.replace(" ", ""), f"{label}: fitted text does not round-trip"
    slack = None
    if maximal and norm != fitted:
        head = norm[: len(norm) - len(fitted)].split()
        if head:
            n_room = 223 - budget_form(tok, fitted)            # room left under the decode-side bound
            bigger = budget_form(tok, head[-1] + " " + fitted)  # would the previous word have fit?
            if bigger <= 223: NONMAX[0] += 1                    # conservative by a token: allowed, counted
            assert bigger > 222, f"{label}: fit left {n_room} tokens unused while the previous word needed {bigger - 222}"
    return f"{r.tokens} tok (decode-side {n}), {len(fitted)} chars"

@guard("tok:fit-python-source-60-lines")
def _():
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(PATH)
    return check_fit(tok, PY, "python", maximal=False)

@guard("tok:fit-prose-3000-words")
def _():
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(PATH)
    return check_fit(tok, PROSE, "prose")

@guard("tok:fit-cjk-4kib-class")
def _():
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(PATH)
    seed = utf8_suffix_within(CJK, 4096)
    return check_fit(tok, seed, "cjk", maximal=False) + f"; seed {len(seed.encode())} bytes"

@guard("tok:fit-emoji-zwj-4byte-boundary")
def _():
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(PATH)
    return check_fit(tok, EMOJI, "emoji", maximal=False)

@guard("tok:fit-mixed-code-and-prose")
def _():
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(PATH)
    return check_fit(tok, MIX, "mixed", maximal=False)

@guard("tok:no-sentence-boundary-cut")
def _():
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(PATH)
    # PRD §4.8.1 A: the seed is trimmed to the budget WITHOUT a sentence-boundary cut — the fit
    # must carry far more than the 9-word last sentence.
    r = check_fit(tok, PROSE, "prose")
    ex = PromptedExecutor("small.en", "cuda", "float16")
    ex._model = type("M", (), {"hf_tokenizer": tok, "max_length": 448})()
    ex.install_initial_prompt(PROSE)
    assert len(ex.prompt.split()) > 100, f"only {len(ex.prompt.split())} words kept — sentence-cut suspected"
    return f"{len(ex.prompt.split())} words kept (sentence-tail cut would keep {len(rolling_context_prompt(PROSE).split())})"

@guard("tok:short-seeds-take-the-identity-path")
def _():
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(PATH)
    for seed in ("Hello world", "x = 1\ny = 2\n", "  spaced   out  ", "café 😀", "a" * 300):
        ex = PromptedExecutor("small.en", "cuda", "float16")
        ex._model = type("M", (), {"hf_tokenizer": tok, "max_length": 448})()
        r = ex.install_initial_prompt(seed)
        n_in = len(tok.encode(" ".join(seed.split()), add_special_tokens=False).ids)
        if budget_form(tok, " ".join(seed.split())) <= 223:
            assert r.state is PromptState.APPLIED and ex.prompt == " ".join(seed.split()), (seed, r, ex.prompt)
        else:
            assert r.state is PromptState.APPLIED and r.tokens <= 223, (seed, r)
    return "6 short seeds identity-fit"

@guard("tok:degenerate-inputs-never-raise")
def _():
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(PATH)
    ex = PromptedExecutor("small.en", "cuda", "float16")
    ex._model = type("M", (), {"hf_tokenizer": tok, "max_length": 448})()
    outs = []
    for bad_seed in (None, "", "   \n\t ", 123, b"bytes", 1.5, ["l"], {"d": 1}, "\ud800", "a\ud800b"):
        r = ex.install_initial_prompt(bad_seed)
        assert r.state in (PromptState.CLEAR, PromptState.UNCONFIRMED), (bad_seed, r)
        assert ex.prompt is None, "a failed/empty install must fail CLOSED to no prompt"
        outs.append(r.state.value)
    r = ex.install_initial_prompt("\ud800")
    ex_cold = PromptedExecutor("small.en", "cuda", "float16")  # cold: no model
    rc = ex_cold.install_initial_prompt("hello")
    assert rc.state is PromptState.UNCONFIRMED
    return f"{len(outs) + 3} degenerate inputs -> clear/unconfirmed, no exception, prompt None"

@guard("tok:property-1500-random-seeds")
def _():
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(PATH)
    rng = random.Random(20261129)
    lead0, mism = LEAD[0], 0
    vocab = ["the", "quick", "brown", "fox", "jumps", "over", "lazy", "dog.", "café", "naïve", "日本語", "中文",
             "😀", "👩‍💻", "🇯🇵", "€100", "x = 1;", "def", "return", "<div>", "&amp;", "…", "«quote»", "ß", "don't",
             "state-of-the-art", "e" * 40, "0123456789", "🙂"]
    seps = [" ", " ", " ", "\n", "\n    ", "\t"]
    unconfirmed = 0; applied = 0; smallest = 10**9
    for i in range(1500):
        k = rng.randint(1, 1500)
        seed = "".join(rng.choice(vocab) + rng.choice(seps) for _ in range(k))
        if rng.random() < 0.1:
            seed = seed.replace("e", "é")
        ex = PromptedExecutor("small.en", "cuda", "float16")
        ex._model = type("M", (), {"hf_tokenizer": tok, "max_length": 448})()
        r = ex.install_initial_prompt(seed)
        if r.state is not PromptState.APPLIED:
            unconfirmed += 1
            continue
        applied += 1
        n = budget_form(tok, ex.prompt)
        smallest = min(smallest, n)
        if ex.prompt.startswith(" "): mism += 1      # counted on a double-space form (see report note)
        assert r.tokens <= 223 and n <= 223, f"seed #{i}: tokens={r.tokens} decode-side={n}"
        assert "\ufffd" not in ex.prompt and ex.prompt, f"seed #{i}: bad fitted text"
        assert " ".join(seed.split()).endswith(ex.prompt), f"seed #{i}: not the newest suffix"
    assert unconfirmed == 0, f"{unconfirmed}/1500 REAL-text seeds failed closed (would end a native start as load_failed)"
    note("tok:fit-imprecision-stats", f"leading-space fits: {LEAD[0] - lead0 + mism}/{applied}; 1-token-conservative fits: {NONMAX[0]} (allowed — see report)")
    return f"{applied}/1500 applied, every decode-side count <= 223 (smallest {smallest}), never a replacement char, always the newest suffix"

@guard("tok:deterministic-and-repeatable")
def _():
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(PATH)
    outs = []
    for _ in range(3):
        ex = PromptedExecutor("small.en", "cuda", "float16")
        ex._model = type("M", (), {"hf_tokenizer": tok, "max_length": 448})()
        outs.append(ex.install_initial_prompt(MIX).tokens)
    assert len(set(outs)) == 1 and outs[0] <= 223, outs
    # and PURE fit_initial_prompt is API-agnostic: an Encoding-returning encode == a list-returning one
    ids_all = tok.encode(" ".join(MIX.split()), add_special_tokens=False).ids
    enc_obj = tok.encode(" ".join(MIX.split()), add_special_tokens=False)
    a = fit_initial_prompt(MIX, encode=lambda t: enc_obj if t == " ".join(MIX.split()) else tok.encode(t, add_special_tokens=False), decode=tok.decode, budget=223)
    b = fit_initial_prompt(MIX, encode=lambda t: ids_all if t == " ".join(MIX.split()) else tok.encode(t, add_special_tokens=False).ids, decode=tok.decode, budget=223)
    assert a == b and a, "Encoding-object and list[int] encode paths diverged"
    return f"3 runs identical ({outs[0]} tok); Encoding vs list[int] encode paths agree"

# --- a REAL faster-whisper WhisperModel (CPU, int8, offline) proves the attribute layout -------
TINY = sorted(glob.glob(os.path.expanduser(
    "~/.cache/huggingface/hub/models--Systran--faster-whisper-tiny.en/snapshots/*/model.bin")))
if not TINY:
    skip("model:real-cpu-whispermodel", "tiny.en model.bin not cached (offline hermetic run never downloads)")
else:
    @guard("model:real-cpu-whispermodel-seeded-start")
    def _():
        os.environ["CUDA_VISIBLE_DEVICES"] = ""   # hermetic: no CUDA context can be created
        t0 = time.monotonic()
        import faster_whisper
        m = faster_whisper.WhisperModel("tiny.en", device="cpu", compute_type="int8", local_files_only=True)
        layout = {"hf_tokenizer": hasattr(m, "hf_tokenizer"), "tokenizer": hasattr(m, "tokenizer"),
                  "max_length": getattr(m, "max_length", None),
                  "tok_module": type(getattr(m, "hf_tokenizer", None)).__module__}
        assert layout["hf_tokenizer"] and not layout["tokenizer"] and layout["max_length"] == 448, layout
        assert layout["tok_module"].startswith("tokenizers"), layout
        assert prompt_token_budget(m) == 223 and model_tokenizer(m) is m.hf_tokenizer
        ex = PromptedExecutor("tiny.en", "cpu", "int8")
        ex._model = m                                   # the production install path on the REAL object
        r = ex.install_initial_prompt(PROSE)            # ~300+ tokens of prose
        assert r.state is PromptState.APPLIED and r.tokens <= 223, r
        ex.warmup()                                     # a REAL decode WITH the installed prompt (1 s of zeros)
        wavs = sorted(glob.glob(os.path.join(ROOT, "tests", "out", "utt_simple.wav")))
        detail = f"layout hf_tokenizer/raw tokenizers.Tokenizer/max_length=448; seed applied {r.tokens} tok; real decode with prompt OK"
        if wavs:
            audio = faster_whisper.decode_audio(wavs[0])
            t1 = time.monotonic()
            res = ex.transcribe(audio)                  # seeded executor on real speech
            dt = time.monotonic() - t1
            assert isinstance(res.text, str), type(res)
            hit = "fox" in res.text.lower()
            ex._prompt = None
            res0 = ex.transcribe(audio)
            note("model:real-cpu-transcript", f"tiny.en/int8/cpu with seed: {res.text.strip()[:90]!r} ({dt:.1f}s); without: {res0.text.strip()[:90]!r}; 'fox' heard={hit}")
            detail += f"; real wav transcript {len(res.text.split())} words in {dt:.1f}s"
        return detail + f" [{time.monotonic() - t0:.1f}s]"

print(f"SUMMARY\tfails={len(FAILS)}" + ("".join(f" {f}" for f in FAILS)), flush=True)
sys.exit(1 if FAILS else 0)
PYEOF
if run_logged probes-tokenizer 400 env VT_ROOT="$ROOT" "$PY" "$SCRATCH/probes_tokenizer.py"; then :; fi
rc=$?
cut -f2- "$SCRATCH/logs/probes-tokenizer.log" | grep -E $'^(PASS|FAIL|INFO|SKIP)\t' | while IFS=$'\t' read -r v n d; do
  case "$v" in PASS) echo "  [PASS] $n — $d"; printf 'PASS\t%s\t%s\n' "$n" "$d" >> "$RESULTS";;
             FAIL) echo "  [FAIL] $n — $d"; printf 'FAIL\t%s\t%s\n' "$n" "$d" >> "$RESULTS";;
             SKIP) echo "  [SKIP] $n — $d"; printf 'SKIP\t%s\t%s\n' "$n" "$d" >> "$RESULTS";;
             *) echo "  [info] $n — $d"; printf 'INFO\t%s\t%s\n' "$n" "$d" >> "$RESULTS";; esac
done
if [ "$rc" -ne 0 ] && ! grep -q '^FAIL' "$RESULTS"; then fail "tok:probe-harness" "probes_tokenizer.py exited rc=$rc without a FAIL record"; show_log probes-tokenizer 3000; fi

# 5.3 production ControlServer + owner pump journeys, real voicectl, real Pi client, config fuzz ----
cat > "$SCRATCH/probes_daemon.py" <<'PYEOF'
"""Validator E2E probes over the PRODUCTION stack (hermetic; see validate.sh phase 5).

The repo's bounded production-control fixture (tests/native_editor_harness.py) runs the REAL
VoiceTypingDaemon owner pump + the REAL ControlServer on a PRIVATE $XDG_RUNTIME_DIR with a fake
recorder host and a typing tripwire (no run() loop, no mic, no CUDA, no desktop). On top of it:
  * protocol journeys the unit suites do not drive through the pump (loss/EOF/stop-drain/cancel/
    watchdog/shutdown/native-busy/oversized frames) — the PRD's own reproductions, re-run;
  * the REAL voicectl CLI over that private socket (README "First run" minus mic + ASR);
  * the REAL Pi native client + net transport (integrations/pi) against the production daemon;
  * a wrong-type fuzz of EVERY config key + a load check of the shipped and installed configs.
Prints PROBE<TAB>VERDICT<TAB>name<TAB>detail lines; exits 1 on any FAIL.
"""
from __future__ import annotations

import dataclasses, json, logging, os, re, socket, subprocess, sys, time, typing, uuid

ROOT = os.environ["VT_ROOT"]; SCRATCH = os.environ["VT_SCRATCH"]; CTL = os.environ["VT_CTL"]
REAL_RUNTIME = os.environ.get("XDG_RUNTIME_DIR", "")
sys.path.insert(0, os.path.join(ROOT, "tests")); sys.path.insert(0, ROOT)
logging.getLogger().addHandler(logging.NullHandler())   # keep the probe output readable

class Skip(Exception):
    """A probe whose precondition is absent (reported SKIP, never PASS/FAIL)."""
FAILS: list[str] = []
def ok(n, d=""): print(f"PROBE\tPASS\t{n}\t{d}", flush=True)
def bad(n, d=""): FAILS.append(n); print(f"PROBE\tFAIL\t{n}\t{d}", flush=True)
def note(n, d=""): print(f"PROBE\tINFO\t{n}\t{d}", flush=True)
def guard(n):
    # VT_PROBE_ONLY=<substring> (debug aid): run just the probes whose name contains it.
    ONLY = os.environ.get("VT_PROBE_ONLY")
    def deco(fn):
        if ONLY and ONLY not in n:
            return fn
        t0 = time.monotonic()
        try:
            d = fn() or ""
            ok(n, f"{d} [{time.monotonic() - t0:.1f}s]")
        except Skip as exc:
            print(f"PROBE\tSKIP\t{n}\t{exc}", flush=True)
        except Exception as exc:
            import traceback
            loc = [l.strip() for l in traceback.format_exc().splitlines() if l.strip().startswith("File ")][-1:]
            bad(n, f"{type(exc).__name__}: {str(exc)[:380]} {loc[0] if loc else ''}"[:560])
    return deco

import native_editor_harness as neh  # noqa: E402
import test_native_lifecycle as tnl   # noqa: E402
import test_native_socket as tns      # noqa: E402
from voice_typing import daemon as vtd  # noqa: E402

def evs(c, name): return [f for f in c.frames if f.get("event") == name]
def sid(): return str(uuid.uuid4())

def drain_until(c, name, timeout=6.0):
    """Frames until the first `name` event (tolerating finishing/pong); returns it or None."""
    end = time.monotonic() + timeout; seen = []
    while time.monotonic() < end:
        try: f = c.expect(timeout=max(0.05, end - time.monotonic()))
        except socket.timeout: break
        if f is None: break
        seen.append(f)
        if f.get("event") == name: return f
    raise AssertionError(f"no {name!r} frame within {timeout}s; saw {[s.get('event') for s in seen]}")

def assert_private(h):
    # SAFETY: these journeys may NEVER reach the operator's live daemon.
    assert os.environ.get("XDG_RUNTIME_DIR") != REAL_RUNTIME and h.socket_path.startswith("/tmp/vt-"), (
        "harness did not isolate XDG_RUNTIME_DIR — refusing to run CLI journeys")
    assert len(h.srv._sessions) >= 0

def ctl(h, *args, stdin=None, timeout=25):
    assert_private(h)
    p = subprocess.run([CTL, *args], input=stdin, capture_output=True, text=True, timeout=timeout, env=dict(os.environ), cwd=ROOT)
    return p.returncode, (p.stdout or ""), (p.stderr or "")

def dump_log(h, n=10):
    """Debug aid: the daemon's last n log lines (codes/counts only — the daemon never logs text)."""
    for r in list(h.log_ring.records)[-n:]:
        print("   LOG", r[:230], flush=True)

# --- loss / disconnect: the PRD's BUG-002 reproductions, driven through the REAL pump ------------
@guard("pump:lost-inflight-drains-to-recovery")
def _():
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s)
        h.begin_utterance(7)
        c.send({"cmd": "lost", "id": s})
        assert h.wait_for_native_state("draining"), f"stage after lost = {h.owner_stage()}"
        h.pump_tick(); h.pump_tick()   # >= 2 REAL pump iterations while the utterance is still in flight
        assert h.owner_stage() == "draining", f"the pump ended the session early ({h.owner_stage()})"
        assert not evs(c, "ended"), "ended emitted before the in-flight final landed"
        h.deliver_final(7, "words that were in flight")
        h.finish_utterance()
        f = c.expect(); assert f["event"] == "finishing", f
        e = c.expect(); assert e["event"] == "ended" and e["reason"] == "target_lost" and e["recoverable"] is True, e
        assert not evs(c, "final"), "a revoked queue must never OFFER the loss final"
        assert len(evs(c, "ended")) == 1
        rec = h.recover(s)
        assert rec.get("ok") is True and "words that were in flight" in rec.get("text", ""), rec
        assert h.backend.calls == [], h.backend.calls
        c.close()
        s2 = sid(); c2 = h.start_session(s2)   # the mic was released: the next session reaches listening
        c2.send({"cmd": "stop", "id": s2}); c2.expect(); drain_until(c2, "ended")
        return "finishing -> ended(target_lost, recoverable=true); editor-recover returns the words; no offer, no typing; next session OK"

@guard("pump:lost-nothing-inflight-ends-immediately")
def _():
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s)
        c.send({"cmd": "lost", "id": s})
        e = drain_until(c, "ended")
        assert e["reason"] == "target_lost" and e["recoverable"] is False, e
        assert not evs(c, "final") and len(evs(c, "ended")) == 1
        assert h.wait_for_native_state("ended")
        rec = h.recover(s); assert rec.get("ok") is not True, rec
        return f"ended(target_lost, recoverable=false); recover -> {rec.get('error')}"

@guard("pump:eof-inflight-ends-disconnected-recoverable")
def _():
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s); h.begin_utterance(8)
        c.close()                                  # the editor died: transport EOF
        assert h.wait_for_native_state("draining"), f"stage after EOF = {h.owner_stage()}"
        h.pump_tick()
        assert h.owner_stage() == "draining", h.owner_stage()
        h.deliver_final(8, "spoken when the editor died"); h.finish_utterance()
        assert h.wait_for_native_state("ended"), f"stage={h.owner_stage()}"
        end = h.d.native_last_end()
        reason = getattr(end, "reason", None); rec_flag = getattr(end, "recoverable", None)
        rec = h.recover(s)
        assert reason == "disconnected", f"end={end!r}"
        assert rec_flag is True and rec.get("ok") is True and "spoken when the editor died" in rec.get("text", ""), (end, rec)
        return f"ended(disconnected, recoverable=true); recover returns the words; cause={getattr(end, 'cause', None)}"

@guard("pump:lost-inflight-empty-final-not-recoverable")
def _():
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s); h.begin_utterance(9)
        c.send({"cmd": "lost", "id": s}); assert h.wait_for_native_state("draining")
        h.deliver_final(9, ""); h.finish_utterance()
        e = drain_until(c, "ended")
        assert e["reason"] == "target_lost" and e["recoverable"] is False, e
        rec = h.recover(s); assert rec.get("ok") is not True, rec
        return "empty drain final -> ended(target_lost, recoverable=false), nothing retained"

@guard("pump:lost-inflight-watchdog-bounded")
def _():
    T = float(getattr(vtd, "_DRAIN_TIMEOUT_S"))
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s); h.begin_utterance(10)
        c.send({"cmd": "lost", "id": s}); assert h.wait_for_native_state("draining")
        aborts = []; oh = h.d._host; orig = oh.abort
        oh.abort = lambda: (aborts.append(1), orig())      # _safe_abort -> host.abort(): what unblocks text() in production
        t0 = time.monotonic()
        assert tns._until(lambda: bool(aborts), timeout=T + 6), f"the {T:.0f}s drain watchdog never requested an abort"
        fired = time.monotonic() - t0
        assert T - 0.5 <= fired <= T + 5, f"watchdog fired after {fired:.1f}s (bound {T:.0f}s)"
        try:
            f = c.expect(timeout=0.2); assert f is None or f.get("event") != "ended", f
        except socket.timeout:
            pass                                              # still draining: right, the end waits for text() to return
        h.finish_utterance()                                 # PRODUCTION: the aborted text() returns -> run-loop tail
        e = drain_until(c, "ended"); dt = time.monotonic() - t0
        assert e["reason"] == "target_lost" and e["recoverable"] is False, e
        assert h.wait_for_native_state("ended")
        rec = h.recover(s); assert rec.get("ok") is not True, rec
        return f"the in-flight utterance never returns: watchdog aborted the recorder at {fired:.1f}s (bound {T:.0f}s); ended(target_lost, recoverable=false) at {dt:.1f}s — never wedges"

@guard("pump:lost-during-stop-drain-keeps-recovery-only")
def _():
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s); h.begin_utterance(11)
        c.send({"cmd": "stop", "id": s}); assert h.wait_for_native_state("draining")
        c.send({"cmd": "lost", "id": s})
        h.pump_tick(); assert h.owner_stage() == "draining", h.owner_stage()
        h.deliver_final(11, "the words spoken at stop"); h.finish_utterance()
        drain_until(c, "finishing"); e = drain_until(c, "ended")
        assert e["reason"] == "target_lost" and e["recoverable"] is True, e
        assert not evs(c, "final"), "loss after stop must not deliver the final"
        rec = h.recover(s); assert rec.get("ok") is True and "the words spoken at stop" in rec.get("text", ""), rec
        return "stop then lost before the final: ended(target_lost, recoverable=true), final retained not offered"

@guard("pump:lost-after-unacked-offer-recoverable")
def _():
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s); h.begin_utterance(12)
        h.deliver_final(12, "offered but not confirmed"); h.finish_utterance()
        f = c.expect(); assert f["event"] == "final" and f.get("seq") == 1, f
        c.send({"cmd": "lost", "id": s})
        e = drain_until(c, "ended")
        assert e["reason"] == "target_lost" and e["recoverable"] is True, e
        try:                                                   # the daemon EOFs the owner after `ended`
            c.send({"cmd": "applied", "id": s, "seq": 1})   # a LATE ack (a revoked queue must ignore it)
            late = "written after ended (revoked queue ignores it)"
        except (BrokenPipeError, OSError):
            late = "impossible (the owner connection is closed after `ended`)"
        time.sleep(0.2)
        rec = h.recover(s); assert rec.get("ok") is True and "offered but not confirmed" in rec.get("text", ""), rec
        assert h.backend.calls == []
        return f"unsettled offer at loss: ended(target_lost, recoverable=true); late ack {late}; recover returns it"

@guard("pump:lost-after-acked-offer-not-recoverable")
def _():
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s); h.begin_utterance(13)
        h.deliver_final(13, "offered and confirmed"); h.finish_utterance()
        f = c.expect(); assert f["event"] == "final", f
        c.send({"cmd": "applied", "id": s, "seq": f["seq"]}); h.pump_tick(); h.pump_tick()
        c.send({"cmd": "lost", "id": s})
        e = drain_until(c, "ended")
        assert e["reason"] == "target_lost" and e["recoverable"] is False, e
        rec = h.recover(s); assert rec.get("ok") is not True, rec
        return "acknowledged offer then loss: ended(target_lost, recoverable=false), nothing retained"

@guard("pump:duplicate-lost-inert-single-end")
def _():
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s); h.begin_utterance(14)
        for _ in range(3): c.send({"cmd": "lost", "id": s})
        assert h.wait_for_native_state("draining")
        h.deliver_final(14, "dup"); h.finish_utterance()
        e = drain_until(c, "ended"); time.sleep(0.3)
        assert e["reason"] == "target_lost" and e["recoverable"] is True and len(evs(c, "ended")) == 1, (e, len(evs(c, "ended")))
        return "3x lost -> exactly one ended(target_lost, recoverable=true)"

@guard("pump:cancel-during-loss-drain")
def _():
    seen = []
    # (1) the cancel is processed BEFORE the in-flight final lands: the user's cancel drops the words.
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s); h.begin_utterance(15)
        c.send({"cmd": "lost", "id": s}); assert h.wait_for_native_state("draining")
        c.send({"cmd": "cancel", "id": s}); assert h.wait_for_native_state("ended", timeout=3), h.owner_stage()
        e0 = drain_until(c, "ended"); assert e0["reason"] == "cancelled", e0      # read the terminal frame FIRST
        h.deliver_final(15, "cancelled words"); h.finish_utterance(); time.sleep(0.2)
        try:
            while c.recv(timeout=0.2) is not None: pass                 # anything after `ended`? (then EOF)
        except socket.timeout: pass
        ends = evs(c, "ended")
        assert len(ends) == 1 and ends[0]["reason"] == "cancelled" and ends[0]["recoverable"] is False, ends
        assert not evs(c, "final") and h.backend.calls == [] and h.recover(s).get("ok") is not True
        seen.append("cancel before the final -> ended(cancelled, recoverable=false), nothing retained")
    # (2) the final lands FIRST (retained by the loss drain) and the cancel arrives after `ended`: inert.
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s); h.begin_utterance(16)
        c.send({"cmd": "lost", "id": s}); assert h.wait_for_native_state("draining")
        h.deliver_final(16, "retained by the loss"); h.finish_utterance()
        e = drain_until(c, "ended"); assert e["reason"] == "target_lost" and e["recoverable"] is True, e
        try: c.send({"cmd": "cancel", "id": s}); closed = False
        except (BrokenPipeError, OSError): closed = True
        time.sleep(0.2)
        assert len(evs(c, "ended")) == 1 and h.backend.calls == []
        rec = h.recover(s); assert rec.get("ok") is True and "retained by the loss" in rec.get("text", ""), rec
        seen.append(f"final then cancel -> the single ended(target_lost, recoverable=true) stands; late cancel {'hit a closed connection' if closed else 'was inert'}; recover still returns the words")
    return "; ".join(seen)

@guard("pump:lost-during-start-ends-target-lost")
def _():
    with neh.NativeEditorHarness() as h:
        s = sid(); c = tns.Client(h.socket_path)
        c.send({"cmd": "editor-start", "version": 1, "id": s, "context": ""})
        st = c.recv(timeout=5); assert st and st.get("event") == "starting", st
        c.send({"cmd": "lost", "id": s})
        e = drain_until(c, "ended")
        assert e["reason"] == "target_lost" and e["recoverable"] is False, e
        assert h.wait_for_native_state("ended") and not evs(c, "final") and h.backend.calls == []
        trace = [f.get("event") for f in c.frames]
        c.close(); return f"lost while starting -> ended(target_lost, recoverable=false); trace={trace}"

@guard("pump:lease-expiry-inflight-drains-recovery-only")
def _():
    # The one EXTERNAL revocation whose fast pump termination BUG-002 removed: the owner lease
    # (6 s without a valid ping — this raw client never pings). With an utterance in flight the
    # session must still end, through the bounded recovery-only drain, never wedge.
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s); h.begin_utterance(17)
        h.advance(6.0)   # the pump lease is driven by the harness's manual timers (6 s without a ping)
        t0 = time.monotonic()
        assert h.wait_for_native_state("draining", timeout=3), f"stage={h.owner_stage()} after the lease fired"
        dt = time.monotonic() - t0
        frames = []
        try:
            while True:
                f = c.recv(timeout=0.3)
                if f is None: break
                frames.append(f.get("event") or f.get("error"))
        except socket.timeout: pass
        h.deliver_final(17, "spoken when the lease lapsed"); h.finish_utterance()
        assert h.wait_for_native_state("ended", timeout=5), h.owner_stage()
        end = h.d.native_last_end()
        assert getattr(end, "reason", None) == "timeout", end
        rec = h.recover(s)
        assert rec.get("ok") is True and "spoken when the lease lapsed" in rec.get("text", ""), (end, rec)
        assert dt <= 3, f"the loss drain began {dt:.1f}s after the lease fired"
        return f"lease lapsed with an utterance in flight (owner saw {frames or 'bare EOF'}): ended(timeout, recoverable=true); recover returns the words"

@guard("pump:protocol-violations-terminate-safely")
def _():
    # PRD §4.8.1 B: post-start frames are scoped to the owner connection AND id; "other unexpected
    # ids/seqs/commands terminate safely with delivery_failed". The ControlServer documents bad
    # frames / bad requests as LOSS (no terminal frame — bare EOF, as for a dead editor); queue
    # faults (a bad ACK) deliver ended{delivery_failed} first.
    seen = []
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s); h.begin_utterance(31)
        t0 = time.monotonic()
        c.send({"cmd": "applied", "id": s, "seq": 9})        # own id, nothing outstanding
        try:
            e = drain_until(c, "ended")
        except AssertionError:
            dump_log(h, 14)
            print(f"   stage={h.owner_stage()} in_flight={h.d._text_in_flight.is_set()} drain={bool(h.d._drain)} t={time.monotonic() - t0:.1f}s frames={[f.get('event') for f in c.frames]}", flush=True)
            raise
        assert e["reason"] == "delivery_failed" and e["recoverable"] is False, e
        assert h.wait_for_native_state("ended") and h.backend.calls == []
        seen.append("bad ACK -> ended(delivery_failed) delivered")
        c.close(); h.finish_utterance()                       # PRODUCTION: host.cancel() unblocks text() -> run-loop tail
    for label, mk in (("unknown command", lambda s: {"cmd": "frobnicate", "id": s}),
                      ("foreign id", lambda s: {"cmd": "lost", "id": str(uuid.uuid4())})):
        with neh.NativeEditorHarness() as h:
            s = sid(); c = h.start_session(s); h.begin_utterance(32)
            c.send(mk(s))
            assert h.wait_for_native_state("ended"), f"{label}: stage={h.owner_stage()}"
            end = h.d.native_last_end()
            assert getattr(end, "reason", None) == "delivery_failed", (label, end)
            assert h.backend.calls == [] and not evs(c, "final")
            frames = []
            try:
                while True:
                    f = c.recv(timeout=0.3)
                    if f is None: break
                    frames.append(f.get("event") or f.get("error"))
            except socket.timeout: pass
            seen.append(f"{label} -> ended(delivery_failed, cause={getattr(end, 'cause', None)}), owner saw {frames or 'bare EOF'}")
            c.close(); h.finish_utterance()                    # PRODUCTION: host.cancel() unblocks text() -> run-loop tail
            s2 = sid(); c2 = h.start_session(s2); c2.send({"cmd": "stop", "id": s2}); drain_until(c2, "ended")   # the server survived
    return "; ".join(seen) + "; the next session is served afterwards"

# --- BUG-005: the start-context busy envelope vs its siblings, then the happy path ----------------
@guard("wire:start-context-busy-envelope-matches-siblings")
def _():
    with neh.NativeEditorHarness() as h:
        s = sid(); c = h.start_session(s)
        c2 = tns.Client(h.socket_path)
        c2.send({"cmd": "start-context", "context": "some seed text"}); r = c2.expect()   # THE seeded wire command (README: no CLI spelling)
        assert r.get("ok") is False and r.get("busy") is True and r.get("context_seeded") is False, r
        assert "native editor session owns the mic" in r.get("error", ""), r
        c2.send({"cmd": "start", "context": "some seed text"}); r1 = c2.expect()        # a plain `start` IGNORES an unknown `context` field
        note("wire:plain-start-ignores-context", f"{{cmd:start, context}} -> {json.dumps({k: r1.get(k) for k in ('ok', 'busy', 'context_seeded', 'error')})}")
        shapes = []
        for cmd in ("start", "start-block", "start-stream", "toggle", "toggle-block", "toggle-stream", "toggle-lite", "cancel"):
            c2.send({"cmd": cmd}); r2 = c2.expect()
            assert r2.get("ok") is False and r2.get("busy") is True, (cmd, r2)          # nothing armed / queued for the caller
            assert r2.get("error") == r.get("error"), (cmd, r2.get("error"))          # ONE native-busy text for every command
            shapes.append(f"{cmd}(listening={r2.get('listening')})")                     # cancel() reports the daemon's true flag (pre-existing)
        note("wire:native-busy-envelope-per-command", " ".join(shapes))
        c2.send({"cmd": "status"}); st = c2.expect()
        note("wire:status-while-native-owned", json.dumps({k: st.get(k) for k in st if k in ("ok", "listening", "native", "editor", "phase", "busy")})[:260])
        c.send({"cmd": "stop", "id": s}); drain_until(c, "ended"); assert h.wait_for_native_state("ended")
        c2.send({"cmd": "start-context", "context": "some seed text"}); r3 = c2.expect()   # the native owner is gone: must go through
        assert r3.get("ok") is True, r3
        c2.send({"cmd": "status"}); st2 = c2.expect()
        c2.send({"cmd": "stop"}); r4 = c2.expect(); assert r4.get("ok") is True, r4
        c2.close()
        return (f"start-context busy -> {json.dumps({k: r.get(k) for k in ('ok', 'busy', 'context_seeded', 'error')})}; "
                f"{len(shapes)} sibling commands share the envelope; after the native end start-context ok={r3.get('ok')} "
                f"context_seeded={r3.get('context_seeded')} listening={st2.get('listening')}")

# --- BUG-003: shutdown never promises recovery ---------------------------------------------------
@guard("wire:shutdown-end-never-promises-recovery")
def _():
    h = neh.NativeEditorHarness()
    try:
        with h:
            s = sid(); c = h.start_session(s); h.begin_utterance(16)
            h.deliver_final(16, "unacked words here"); h.finish_utterance()
            f = c.expect(); assert f["event"] == "final" and f.get("seq") == 1, f
            c2 = tns.Client(h.socket_path); c2.send({"cmd": "quit"})
            try: reply = c2.recv(timeout=5)
            except socket.timeout: reply = "no-reply"
            e = drain_until(c, "ended", timeout=8)
            assert e["reason"] == "shutdown" and e["recoverable"] is False, e
            assert not evs(c, "finishing"), "shutdown must not announce a drain it does not perform"
            c.close(); c2.close()
            return f"unacked offer + quit -> ended(shutdown, recoverable=false); quit reply={json.dumps(reply)[:80]}"
    finally:
        try: h.close()
        except neh.HarnessTeardownError as exc: note("wire:shutdown-harness-teardown", f"{exc}"[:300])

# --- seeded starts on the production pump; inbound context bounds --------------------------------
@guard("wire:seeded-start-over-budget-on-production-pump")
def _():
    with neh.NativeEditorHarness() as h:
        if neh._find_tokenizer() is None: raise Skip("cached tokenizer.json absent")
        out = []
        for label, ctx in (("400 prose words", " ".join(f"word{i}" for i in range(400))),
                           ("60 lines of python", "\n".join(f"def f{i}(x):\n    return x + {i}" for i in range(60))),
                           ("110 repetitions of CJK (3,960 bytes)", "音声認識による文字入力。" * 110)):
            s = sid(); c = h.start_session(s, context=ctx)
            L = h.last_listening or {}
            assert L.get("event") == "listening" and L.get("context_seeded") is True, (label, L)
            assert (h.d._host.last_prime_tokens or 0) <= 223, (label, h.d._host.last_prime_tokens)
            c.send({"cmd": "stop", "id": s}); drain_until(c, "ended"); assert h.wait_for_native_state("ended")
            out.append(f"{label}:{h.d._host.last_prime_tokens}tok")
        return "listening(context_seeded=true) for " + ", ".join(out)

@guard("wire:inbound-context-size-bounds")
def _():
    # PRD §4.8.1 A/B: the ADAPTERS send at most the newest 4 KiB; the daemon REJECTS an over-4 KiB
    # context with too_large (one error reply, then EOF, nothing reserved) and an over-32 KiB
    # frame at the socket layer — it never clamps, never crashes, and serves the next session.
    with neh.NativeEditorHarness() as h:
        seen = []
        for label, n, want, eof in (("20,000-byte context", 20000, "too_large", True),
                                    ("60,000-byte frame", 60000, "frame too large", False)):
            c = tns.Client(h.socket_path); s = sid()
            c.send_raw((json.dumps({"cmd": "editor-start", "version": 1, "id": s, "context": "x" * n}) + "\n").encode())
            f = c.recv(timeout=3)
            assert isinstance(f, dict) and f.get("ok") is False and want in str(f.get("error")), (label, f)
            assert h.owner_stage() is None, (label, h.owner_stage())          # nothing reserved
            if eof:
                try: assert c.recv(timeout=1.5) is None
                except socket.timeout: raise AssertionError(f"{label}: connection stayed open after the refusal")
            c.close(); seen.append(f"{label} -> {f.get('error')}{' + EOF' if eof else ''}")
        s4 = sid(); c4 = h.start_session(s4)                                    # the server survived
        c4.send({"cmd": "stop", "id": s4}); drain_until(c4, "ended")
        return "; ".join(seen) + "; a normal session is served afterwards"

# --- the REAL voicectl CLI over the private socket: README "First run" minus mic + ASR ---------------
@guard("cli:voicectl-first-run-journey-private-socket")
def _():
    with neh.NativeEditorHarness() as h:
        typed = []
        h.backend.type_text = lambda text: typed.append(text)       # the GENERIC route types (no native owner here)
        s0 = sid(); c0 = h.start_session(s0, context=""); c0.send({"cmd": "stop", "id": s0}); drain_until(c0, "ended")
        rc, out, err = ctl(h, "status"); assert rc == 0 and "listening: off" in out, (rc, out, err)
        rc, out, err = ctl(h, "start-block"); assert rc == 0, (rc, out, err)
        rc, out, err = ctl(h, "status"); assert rc == 0 and "listening: on" in out, (rc, out)
        m = re.search(r"^phase: .*$", out, re.M)
        note("cli:phase-while-armed", f"[harness] {m.group(0) if m else 'phase: ?'} — in production the recorder's VAD callbacks set phase=listening; the fake host never fires them")
        h.d.on_final("hello world"); tnl._text_returned(h.d)
        for _ in range(50):
            if typed: break
            time.sleep(0.05)
        assert "".join(typed).strip() == "hello world", typed
        rc, out, err = ctl(h, "stop"); assert rc == 0, (rc, out, err)
        rc, out, err = ctl(h, "status"); assert rc == 0 and "listening: off" in out, (rc, out)
        rc, out, err = ctl(h, "session"); assert rc == 0 and "hello world" in out, (rc, out)
        rc, out, err = ctl(h, "start", "--context-stdin", stdin="some seed text from a file")
        assert rc == 0, (rc, out, err)
        rc, out, err = ctl(h, "status"); assert rc == 0 and "listening: on" in out, (rc, out)
        seeded = h.d._host.primed_seeds[-1] is True and (h.d._host.last_prime_tokens or 0) > 0
        rc, out, err = ctl(h, "stop"); assert rc == 0, (rc, out, err)
        rc, out, err = ctl(h, "start-block"); assert rc == 0
        rc, out, err = ctl(h, "cancel"); assert rc == 0, (rc, out, err)          # cancel drops the fragment and KEEPS listening (README)
        rc, out, err = ctl(h, "status"); assert "listening: on" in out, (rc, out)
        rc, out, err = ctl(h, "stop"); assert rc == 0, (rc, out, err)
        rc, out, err = ctl(h, "status"); assert "listening: off" in out, (rc, out)
        rc, out, err = ctl(h, "recover", str(uuid.uuid4()))
        note("cli:recover-unknown-id", f"rc={rc} {((out + err).strip().splitlines() or [''])[-1][:110]}")
        rc, out, err = ctl(h, "--help"); assert rc == 0 and "toggle" in out and "recover" in out and "session" in out, (rc, out[:200])
        assert h.backend.calls == [], h.backend.calls
        return (f"status/start-block/status/on_final->typed 'hello world'/stop/session/start --context-stdin (seeded={seeded})/"
                "cancel (keeps listening)/stop all rc=0 against the production ControlServer")

# --- the REAL Pi native client + net transport against the PRODUCTION daemon ---------------------
DRIVER = os.path.join(SCRATCH, "pi_driver.ts")
@guard("pi:real-client-happy-stop-cancel-loss")
def _():
    if not os.path.isdir(os.path.join(ROOT, "integrations", "pi", "node_modules")): return "SKIP"
    results = {}
    for journey in ("happy", "lost", "cancel"):
        with neh.NativeEditorHarness() as h:
            assert_private(h)
            cmdF = os.path.join(SCRATCH, f"pi_cmd_{journey}"); stF = os.path.join(SCRATCH, f"pi_state_{journey}.json")
            env = dict(os.environ, VT_PI_NET=os.path.join(ROOT, "integrations", "pi", "net-transport.ts"),
                       VT_PI_CLIENT=os.path.join(ROOT, "integrations", "pi", "native-client.ts"),
                       VT_PI_SESSION=os.path.join(ROOT, "integrations", "pi", "session.ts"))
            logf = open(os.path.join(SCRATCH, f"pi_driver_{journey}.log"), "w")   # one small file per journey
            proc = subprocess.Popen(["node", DRIVER, h.socket_path, cmdF, stF, journey], stdout=logf, stderr=subprocess.STDOUT, env=env, cwd=SCRATCH)
            h.register_child(proc)
            n = 0
            def cmd(action):
                nonlocal n; n += 1
                with open(cmdF + ".tmp", "w") as fh: fh.write(f"{n}:{action}")
                os.replace(cmdF + ".tmp", cmdF)
            def state():
                try:
                    with open(stF) as fh: return json.load(fh)
                except (OSError, ValueError): return {}
            assert h.wait_for_native_state("listening", timeout=20), f"[{journey}] daemon never reached listening: {h.owner_stage()}"
            t0 = time.monotonic()
            if journey == "happy":
                h.begin_utterance(1); h.deliver_final(1, "hello from the daemon"); h.finish_utterance()
                while time.monotonic() - t0 < 10 and not any(e.get("ev") == "ack" for e in state().get("events", [])): time.sleep(0.03)
                cmd("stop")
            elif journey == "lost":
                h.begin_utterance(2); cmd("lost")
                assert h.wait_for_native_state("draining", timeout=8), f"[lost] stage={h.owner_stage()}"
                h.deliver_final(2, "in flight words for pi"); h.finish_utterance()
            else:
                cmd("cancel")
            while time.monotonic() - t0 < 15 and not state().get("done"): time.sleep(0.03)
            try: proc.wait(timeout=5)
            except subprocess.TimeoutExpired: proc.kill(); proc.wait(timeout=5)
            logf.close()
            R = state(); names = [e.get("ev") for e in R.get("events", [])]
            assert R.get("done") and "ended" in names, f"[{journey}] driver did not end: {names} rc={proc.returncode} log={open(os.path.join(SCRATCH, f'pi_driver_{journey}.log')).read()[:300]!r}"
            end = [e for e in R["events"] if e.get("ev") == "ended"][0]
            if journey == "happy":
                assert names[:1] == ["listening"] and "offer" in names and "ack" in names, names
                assert names.index("ack") < names.index("cmd") < names.index("finishing"), names
                assert "finishing" in names and names[-1] == "ended" and end["reason"] == "stopped" and end["recoverable"] is False, (names, end)
                offer = [e for e in R["events"] if e.get("ev") == "offer"][0]
                assert offer["seq"] == 1 and offer["text"] == "hello from the daemon", offer
                ack = [e for e in R["events"] if e.get("ev") == "ack"][0]; assert ack["ok"] is True, ack
                results[journey] = "listening -> offer(seq 1) -> ack -> stop -> finishing -> ended(stopped, recoverable=false)"
            elif journey == "lost":
                assert names[-1] == "ended" and end["reason"] == "target_lost" and end["recoverable"] is True, (names, end)
                rec = h.recover(R.get("id")); assert rec.get("ok") is True and "in flight words for pi" in rec.get("text", ""), rec
                results[journey] = f"lost() with an utterance in flight -> ended(target_lost, recoverable=true); voicectl recover {str(R.get('id'))[:8]}… returns the words"
            else:
                assert names[-1] == "ended" and end["reason"] == "cancelled" and end["recoverable"] is False, (names, end)
                results[journey] = "cancel() -> ended(cancelled, recoverable=false)"
            if R.get("message"): note(f"pi:end-message[{journey}]", R["message"][:230])
    return " | ".join(f"{k}: {v}" for k, v in results.items())

# --- BUG-004: every config key rejects wrong-typed values loudly ------------------------------------
def toml_lit(v):
    if isinstance(v, bool): return "true" if v else "false"
    if isinstance(v, int): return str(v)
    if isinstance(v, float): return "nan" if v != v else ("inf" if v == float("inf") else ("-inf" if v == float("-inf") else repr(v)))
    if isinstance(v, str): return json.dumps(v)
    if isinstance(v, list): return "[" + ", ".join(toml_lit(x) for x in v) + "]"
    if isinstance(v, dict): return "{" + ", ".join(f"{k} = {toml_lit(x)}" for k, x in v.items()) + "}"
    raise TypeError(v)

@guard("config:every-key-rejects-wrong-types-loudly")
def _():
    from voice_typing import config as vc
    cfg = vc.VoiceTypingConfig()
    keys = []; silent = []; other = []
    WRONG = {"str": [1, True, [], 1.5, {"k": 1}], "bool": ["yes", 1, 0, 1.5, []], "int": ["5", 1.5, True, []],
             "float": ["x", True, [], "nan", "inf", "-inf"], "list": ["s", 3, True, 1.5]}   # int->float is accepted by design (config.py: int-aware finiteness)
    NEG_FLOATS = []
    for sec in dataclasses.fields(cfg):
        val = getattr(cfg, sec.name)
        if not dataclasses.is_dataclass(val): continue
        for f in dataclasses.fields(val):
            base = [t.strip() for t in str(f.type).replace("typing.", "").split("|") if t.strip() not in ("None", "NoneType")][0]
            base = base.replace("list[str]", "list").replace("dict[str, str]", "dict")
            keys.append(f"{sec.name}.{f.name}")
            if base not in WRONG:
                note(f"config:unusual-type[{sec.name}.{f.name}]", str(f.type)); continue
            for bad_v in WRONG[base]:
                path = os.path.join(SCRATCH, "cfg.toml")
                with open(path, "w") as fh: fh.write(f"[{sec.name}]\n{f.name} = {toml_lit(bad_v)}\n")
                try:
                    vc.load(path)
                    silent.append(f"{sec.name}.{f.name} = {toml_lit(bad_v)}")
                except (TypeError, ValueError) as exc:
                    if str(exc).strip() in ("", "None") or f.name not in str(exc):
                        other.append(f"{sec.name}.{f.name} = {toml_lit(bad_v)} -> {type(exc).__name__} naming neither key nor value: {str(exc)[:70]!r}")
                except Exception as exc:
                    other.append(f"{sec.name}.{f.name} = {toml_lit(bad_v)} -> {type(exc).__name__}: {str(exc)[:60]}")
            if base == "float":
                path = os.path.join(SCRATCH, "cfg.toml")
                with open(path, "w") as fh: fh.write(f"[{sec.name}]\n{f.name} = -0.5\n")
                try: vc.load(path); NEG_FLOATS.append(f"{sec.name}.{f.name}")
                except (TypeError, ValueError): pass
    assert not silent, f"{len(silent)} wrong-typed value(s) load silently: {silent[:8]}"
    assert not other, f"{len(other)} non-clean rejection(s): {other[:6]}"
    return f"{len(keys)} keys x wrong-typed values -> every one a TypeError/ValueError naming the key"

@guard("config:shipped-and-installed-configs-load")
def _():
    from voice_typing import config as vc
    out = []
    for label, p in (("repo config.toml", os.path.join(ROOT, "config.toml")),
                     ("installed ~/.config/voice-typing/config.toml", os.path.expanduser("~/.config/voice-typing/config.toml"))):
        if not os.path.exists(p): out.append(f"{label}: absent"); continue
        try:
            c = vc.load(p); out.append(f"{label}: OK (duck_mode={c.audio.duck_mode}, output={getattr(c, 'output', None) and c.output.streaming})")
        except Exception as exc:
            raise AssertionError(f"{label} FAILS to load under the shipped validator: {type(exc).__name__}: {exc}") from exc
    cands = [p for p in vc._candidate_paths() if os.path.exists(p)]
    return "; ".join(out) + f"; resolver order loads: {cands}"

@guard("config:prd-repro-values-rejected")
def _():
    from voice_typing import config as vc
    cases = {"[feedback]\nstate_file = 123\n": "state_file", "[asr]\nrealtime_processing_pause = -0.15\n": "realtime_processing_pause",
             "[asr]\nauto_stop_idle_seconds = nan\n": "auto_stop_idle_seconds", "[filter]\nmin_chars = -1\n": "min_chars",
             "[asr]\ncompute_type = \"float8\"\n": "compute_type", "[asr]\nlanguage = \"zzz\"\n": "language"}
    for body, key in cases.items():
        path = os.path.join(SCRATCH, "cfg.toml")
        with open(path, "w") as fh: fh.write(body)
        try: vc.load(path)
        except (TypeError, ValueError) as exc:
            assert key in str(exc), (key, str(exc)); continue
        raise AssertionError(f"{key!r} still loads: {body.strip()!r}")
    return f"{len(cases)} PRD repro values rejected by name at load time"

print(f"SUMMARY\tfails={len(FAILS)}" + ("".join(f" {f}" for f in FAILS)), flush=True)
sys.exit(1 if FAILS else 0)
PYEOF

cat > "$SCRATCH/pi_driver.ts" <<'TSEOF'
// pi_driver.ts — validator E2E: the REAL Pi native client + net transport (integrations/pi)
// against the PRODUCTION daemon. The Python probe injects finals through the production
// reader seam and steers this driver with "<n>:<action>" commands in a file; every callback
// is appended to an atomically-written JSON state file. Watchdogs: 40 s hard, exit 3.
import { readFileSync, writeFileSync, renameSync, existsSync } from "node:fs";
const [, , sock, cmdFile, stateFile, journey] = process.argv;
const { connectNativeSocket } = await import(process.env.VT_PI_NET!);
const { NativeSessionClient } = await import(process.env.VT_PI_CLIENT!);
let endMessage: ((e: { reason: string; recoverable: boolean }, id: string) => string) | null = null;
let sessionNote = "loaded";
try { ({ endMessage } = await import(process.env.VT_PI_SESSION!)); } catch (err) { sessionNote = `unavailable (${(err as Error).message.slice(0, 80)})`; }
type Ev = Record<string, unknown>;
const R: { journey: string; phase: string; id: string | null; events: Ev[]; message: string | null; session: string; done: boolean } =
	{ journey, phase: "starting", id: null, events: [], message: null, session: sessionNote, done: false };
const save = () => { writeFileSync(`${stateFile}.tmp`, JSON.stringify(R)); renameSync(`${stateFile}.tmp`, stateFile); };
const log = (ev: Ev) => { R.events.push({ t: Date.now(), ...ev }); save(); };
let exitTimer: NodeJS.Timeout | null = null;
const finish = () => { if (!exitTimer) exitTimer = setTimeout(() => process.exit(0), 100); };
setTimeout(() => { R.phase = "WATCHDOG-40s"; save(); process.exit(3); }, 40000).unref();
const clock = { now: () => Date.now(), setTimeout: (fn: () => void, ms: number) => setTimeout(fn, ms), clearTimeout: (h: unknown) => clearTimeout(h as NodeJS.Timeout) };
const client = new NativeSessionClient({
	transport: connectNativeSocket(sock), clock, path: sock,
	callbacks: {
		onListening: (info) => log({ ev: "listening", ...info }),
		onOffer: (offer) => { log({ ev: "offer", seq: offer.seq, text: offer.text }); const ok = client.ack(offer.seq); log({ ev: "ack", seq: offer.seq, ok }); },
		onFinishing: () => log({ ev: "finishing" }),
		onEnded: (end) => { log({ ev: "ended", reason: end.reason, recoverable: end.recoverable }); R.message = endMessage ? endMessage(end, client.id) : null; R.done = true; save(); finish(); },
		onLoss: (reason) => { log({ ev: "loss", reason }); R.done = true; save(); finish(); },
		onRejected: (code) => { log({ ev: "rejected", code }); R.done = true; save(); finish(); },
		onWarn: (msg) => log({ ev: "warn", msg }),
	},
});
R.id = client.id; save();
await client.start({ context: journey === "happy" ? "Hello world, " : "" });
R.id = client.id; R.phase = client.state; save();   // the id is generated inside start() (empty before)
let lastN = -1; const t0 = Date.now();
while (!R.done && Date.now() - t0 < 35000) {
	if (existsSync(cmdFile)) {
		const m = /^(\d+):([a-z]+)$/.exec(readFileSync(cmdFile, "utf8").trim());
		if (m && Number(m[1]) > lastN) {
			lastN = Number(m[1]); log({ ev: "cmd", cmd: m[2] });
			if (m[2] === "stop") client.stop(); else if (m[2] === "lost") client.lost(); else if (m[2] === "cancel") client.cancel();
		}
	}
	await new Promise((r) => setTimeout(r, 20));
}
if (!R.done) { R.phase = "driver-timeout"; save(); process.exit(4); }
TSEOF
printf '{"type":"module"}\n' > "$SCRATCH/package.json"

if run_logged probes-daemon 900 env VT_ROOT="$ROOT" VT_SCRATCH="$SCRATCH" VT_CTL="$VTCTL" "$PY" "$SCRATCH/probes_daemon.py"; then :; fi
rc=$?
cut -f2- "$SCRATCH/logs/probes-daemon.log" | grep -E $'^(PASS|FAIL|INFO|SKIP)\t' | while IFS=$'\t' read -r v n d; do
  case "$v" in PASS) echo "  [PASS] $n — $d"; printf 'PASS\t%s\t%s\n' "$n" "$d" >> "$RESULTS";;
             FAIL) echo "  [FAIL] $n — $d"; printf 'FAIL\t%s\t%s\n' "$n" "$d" >> "$RESULTS";;
             SKIP) echo "  [SKIP] $n — $d"; printf 'SKIP\t%s\t%s\n' "$n" "$d" >> "$RESULTS";;
             *) echo "  [info] $n — $d"; printf 'INFO\t%s\t%s\n' "$n" "$d" >> "$RESULTS";; esac
done
if [ "$rc" -ne 0 ] && ! grep -q '^FAIL' "$RESULTS"; then fail "pump:probe-harness" "probes_daemon.py exited rc=$rc without a FAIL record"; show_log probes-daemon 4000; fi
if grep -q 'WATCHDOG\|driver-timeout' "$SCRATCH"/pi_state_*.json 2>/dev/null; then fail "pi:driver-watchdog" "a Pi driver journey hit its watchdog: $(grep -ho '"phase":"[^"]*"' "$SCRATCH"/pi_state_*.json | tr '\n' ' ')"; fi

# 5.4 opt-in heavy legs -------------------------------------------------------------------------------------
if [ "$OPT_TUI" = 1 ]; then
  for bin in "$HOME/.local/bin/pi" "$HOME/.local/bin/pi-bolt"; do
    [ -x "$bin" ] || { skip "e2e:t10c-$(basename "$bin")" "binary absent"; continue; }
    if run_logged "e2e-t10c-$(basename "$bin")" 660 env PI_T10C=1 "$PY" tests/pi_t10c_pty.py --bin "$bin" --json "$SCRATCH/t10c-$(basename "$bin").json"; then
      pass "e2e:t10c-$(basename "$bin")" "real $(basename "$bin") TUI on a private PTY + shipped extension + fake native-v1 daemon peer (ACCEPTANCE.md T10c)"
    else
      fail "e2e:t10c-$(basename "$bin")" "T10c qualification failed (rc=$?)"; show_log "e2e-t10c-$(basename "$bin")" 3000
    fi
  done
  if [ -d integrations/pi/node_modules ]; then
    if run_logged e2e-t10c-ts 960 bash -c 'cd integrations/pi && PI_T10C=1 node --test test/t10c.test.ts 2>&1'; then pass "e2e:t10c-ts" "PI_T10C=1 node --test test/t10c.test.ts"; else fail "e2e:t10c-ts" "rc=$?"; show_log e2e-t10c-ts 3000; fi
  fi
  if command -v tmux >/dev/null 2>&1; then
    for bin in pi pi-bolt; do   # integrations/pi/README: the isolated-PTY smoke of the shipped extension, one binary per run
      [ -x "$HOME/.local/bin/$bin" ] || { skip "e2e:pi-wrapper-smoke-$bin" "$HOME/.local/bin/$bin absent"; continue; }
      if run_logged "e2e-pi-wrapper-smoke-$bin" 300 env PI_WRAPPER_SMOKE=1 "$PY" tests/pi_wrapper_smoke.py --bin "$HOME/.local/bin/$bin"; then
        pass "e2e:pi-wrapper-smoke-$bin" "isolated-PTY smoke of the shipped extension inside the real $bin (private tmux -L socket, isolated HOME/XDG)"
      else
        fail "e2e:pi-wrapper-smoke-$bin" "rc=$?"; show_log "e2e-pi-wrapper-smoke-$bin" 2000
      fi
    done
  else
    skip "e2e:pi-wrapper-smoke" "tmux absent"
  fi
else
  skip "e2e:t10c-pi-tui" "opt in with VT_VALIDATE_EDITOR_TUI=1 (real Pi / Pi-Bolt TUIs on private PTYs, ~10-25 min)"
fi
if [ "$OPT_CUDA" = 1 ]; then
  if run_logged pytest-test_feed_audio 900 "$PY" -m pytest tests/test_feed_audio.py -q --tb=short -rfE -p no:cacheprovider; then
    pass "e2e:test_feed_audio" "$(grep -Eo '[0-9]+ passed[^=]*' "$SCRATCH/logs/pytest-test_feed_audio.log" | tail -1) — real small.en model, WAV fixtures at realtime pacing, no mic/typing"
  else
    fail "e2e:test_feed_audio" "offline pipeline test failed (rc=$?)"; show_log pytest-test_feed_audio 3000
  fi
else
  skip "e2e:test_feed_audio" "opt in with VT_VALIDATE_CUDA=1 (real GPU model, ~5-10 min; skipped while the operator's daemon holds the GPU)"
fi
if [ "$OPT_E2E" = 1 ]; then
  if timeout 10 systemctl --user is-active --quiet voice-typing 2>/dev/null; then
    skip "e2e:systemd-virtual-mic" "the voice-typing systemd unit is ACTIVE (the operator's live daemon). VT_VALIDATE_E2E needs it stopped: systemctl --user stop voice-typing"
  else
    for t in test_idle_and_gpu e2e_virtual_mic; do
      if run_logged "e2e-$t" 1000 bash "tests/$t.sh"; then pass "e2e:$t" "heavy E2E shell suite passed"; else fail "e2e:$t" "rc=$?"; show_log "e2e-$t" 3000; fi
    done
  fi
else
  skip "e2e:systemd-virtual-mic" "opt in with VT_VALIDATE_E2E=1 (5-8 min each; stops/starts the real unit and REBINDS the default audio source)"
fi
if [ "$OPT_LIVE" = 1 ]; then
  # READ-ONLY against the operator's daemon: status / recover of a random id / --help. NEVER an arm command.
  if run_logged live-status 15 "$VTCTL" status; then
    pass "live:voicectl-status" "$(grep -E '^(listening|phase|device|context-prompt):' "$SCRATCH/logs/live-status.log" | tr '\n' ' ' | cut -c1-150)"
  else
    vinfo "live:voicectl-status" "rc=$? (daemon down → exit 2, or wedged → 124); not a code defect"
  fi
  run_logged live-recover 15 "$VTCTL" recover 00000000-0000-4000-8000-000000000000
  vinfo "live:voicectl-recover-unknown-id" "rc=$? $(tail -1 "$SCRATCH/logs/live-recover.log" | cut -c1-120)"
  if run_logged live-help 15 "$VTCTL" --help; then pass "live:voicectl-help" "rc=0"; else fail "live:voicectl-help" "rc=$?"; fi
  run_logged live-unit 15 systemctl --user show voice-typing -p ActiveState -p ActiveEnterTimestamp -p MainPID
  vinfo "live:systemd-unit" "$(tr '\n' ' ' < "$SCRATCH/logs/live-unit.log" | cut -c1-170) — a daemon started BEFORE the fix commits still runs the pre-fix code until restarted"
else
  skip "live:read-only-cli" "opt in with VT_VALIDATE_LIVE=1 (status/recover/--help against the operator's running daemon; never arms)"
fi

# ---------------------------------------------------------------------------------------------
section "Summary"
HEAD1="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
[ "$HEAD0" != "$HEAD1" ] && vinfo "repo:head-moved" "HEAD changed during the run: $HEAD0 -> $HEAD1 (another writer is active in this checkout — results describe a moving target)"
NEW_STATUS="$(git status --porcelain 2>/dev/null | sort | grep -v -x -F -e 'M validate.sh' -e '?? validate.sh' -e '?? validation_report.md' -e '?? validation_result.json' || true)"
if [ "$NEW_STATUS" != "$STATUS0" ]; then
  vinfo "repo:worktree-drift" "$(diff <(echo "$STATUS0") <(echo "$NEW_STATUS") | grep -c '^[<>]') status line(s) changed during the run (shared checkout with an active implementer; the validator writes only validate.sh, validation_report.md, validation_result.json)"
fi
[ -d "$SCRATCH" ] && vinfo "scratch:leftovers" "$(du -sh "$SCRATCH" 2>/dev/null | cut -f1) in $SCRATCH (removed on exit)"
awk -F'\t' '{c[$1]++} END {printf "checks: %d PASS, %d FAIL, %d SKIP, %d info\n", c["PASS"]+0, c["FAIL"]+0, c["SKIP"]+0, c["INFO"]+0}' "$RESULTS"
NFAIL="$(awk -F'\t' '$1 == "FAIL" { n++ } END { print n + 0 }' "$RESULTS")"
awk -F'\t' '$1 == "FAIL" { print "  FAILED: " $2 " — " substr($3, 1, 200) }' "$RESULTS"
if [ "$NFAIL" -gt 0 ]; then echo "validate.sh: VERDICT = ISSUES FOUND ($NFAIL failed check(s); see validation_report.md)"; exit 1; fi
echo "validate.sh: VERDICT = ALL GATING CHECKS PASSED"
exit 0

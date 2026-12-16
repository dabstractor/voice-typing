#!/usr/bin/env bash
# validate.sh — round-004 comprehensive validation for voice-typing (validator-owned; temporary).
#
#   Run from anywhere (the script cd's to the repo root = the directory holding this file):
#       timeout 2700 ./validate.sh                 # hermetic default: phases 1-5
#       VT_VALIDATE_LIVE=1 timeout 2700 ./validate.sh   # + ONE read-only `voicectl status`
#                                                        # against the operator's live daemon
#       VT_VALIDATE_CUDA=1 timeout 3600 ./validate.sh   # + the two real-model GPU suites
#                                                        # (test_feed_audio / test_streaming)
#
# AGENTS.md discipline, honored throughout:
#   * TWO timeouts on every non-trivial command: the inner GNU `timeout -s KILL N` (a wedge is
#     OBSERVED as rc=137/124) and the caller's outer `timeout` printed above.
#   * The daemon is NEVER run in the foreground. The production control server is exercised
#     only through the repo's private harness (tests/native_editor_harness.py) on a private
#     $XDG_RUNTIME_DIR with a fake recorder host; the operator's unit/mic/GPU are untouched.
#   * Every voicectl invocation runs under `timeout`; in journeys it is pointed at a PRIVATE
#     socket / PRIVATE config — never the live one (except the opt-in read-only status).
#   * /tmp is a RAM-backed tmpfs: all scratch lives in ONE mktemp dir (KBs), logs are written
#     by `head -c`-bounded captures, and an EXIT/INT/TERM trap removes everything.
#   * Process polls use the bracket trick / artifact polling, always under `timeout`.
#
# Phases (only tools the project actually configures — see validation_report.md):
#   1 lint        ruff pyflakes (F) + syntax (E9) on voice_typing/ + tests/; bash -n on scripts
#   2 typecheck   integrations/pi: npm run typecheck (tsc --noEmit)
#   3 style       none configured (reported, not invented)
#   4 unit        the whole-directory hermetic pytest sweep (the two real-model suites opt-in)
#   5 end-to-end  real clients + production daemon + documented user journeys:
#                   5a CI legs  (raw tokenizer, real Neovim PTY, real Pi net client)
#                   5b adapter suites (Neovim Lua gate, Pi TypeScript)
#                   5c `voicectl hotkey` against a REAL Neovim v0.12 in a pty (one editor)
#                   5d vocabulary: CLI workflow, live-typing journey, profile precedence
#                   5e tmux focus router: caret seed on a PRIVATE tmux server, ambiguity
#                   5f cancel journeys on the production daemon fixture (socket vs evdev)
#                   5g `voicectl` over the private PRODUCTION control socket (status/start/stop)
#
# Exit code: 0 when every gate passed, 1 otherwise. Every check prints PASS/FAIL/SKIP/INFO.

set -u
cd "$(dirname "$0")" || exit 2
ROOT="$PWD"
PY="$ROOT/.venv/bin/python"
VOICECTL="$ROOT/.venv/bin/voicectl"
export PYTHONDONTWRITEBYTECODE=1

SCRATCH="$(mktemp -d /tmp/vt-validate-XXXXXXXX)"
cleanup() { rm -rf "$SCRATCH"; }
trap cleanup EXIT INT TERM
mkdir -p "$SCRATCH/logs" "$SCRATCH/cfg" "$SCRATCH/rt"
chmod 700 "$SCRATCH/rt"

FAILS=(); PASSES=(); SKIPS=(); INFOS=()
FAIL_N=0
section() { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }
pass()   { PASSES+=("$1"); printf 'PASS  %s — %s\n' "$1" "$2"; }
fail()   { FAILS+=("$1"); FAIL_N=$((FAIL_N + 1)); printf 'FAIL  %s — %s\n' "$1" "$2"; }
skip()   { SKIPS+=("$1"); printf 'SKIP  %s — %s\n' "$1" "$2"; }
info()   { INFOS+=("$1"); printf 'INFO  %s\n' "$*"; }
show_log() { # bounded tail of a log: show_log <name> <bytes>
  [ -f "$SCRATCH/logs/$1.log" ] && head -c "${2:-2000}" "$SCRATCH/logs/$1.log"
  echo
}
run_logged() { # run_logged <name> <timeout-s> <cmd...>  -> rc of `timeout -s KILL <t> cmd`
  local name="$1" t="$2"; shift 2
  timeout -s KILL "$t" "$@" > "$SCRATCH/logs/$name.log" 2>&1
  local rc=$?
  # every log is bounded: keep the newest 256 KiB only
  if [ -f "$SCRATCH/logs/$name.log" ] && [ "$(stat -c%s "$SCRATCH/logs/$name.log")" -gt 262144 ]; then
    tail -c 262144 "$SCRATCH/logs/$name.log" > "$SCRATCH/logs/$name.log.tmp" && mv "$SCRATCH/logs/$name.log.tmp" "$SCRATCH/logs/$name.log"
  fi
  return $rc
}
# run_py <name> <timeout-s> : runs a python heredoc (stdin) under both timeouts, logs it
run_py() {
  local name="$1" t="$2"; shift 2
  timeout -s KILL "$t" "$PY" -u - > "$SCRATCH/logs/$name.log" 2>&1
  local rc=$?
  if grep -q '^CHECK-FAIL' "$SCRATCH/logs/$name.log"; then return 1; fi
  return $rc
}

[ -x "$PY" ] || { echo "validate.sh: $PY missing (run: uv sync)"; exit 2; }
[ -x "$VOICECTL" ] || { echo "validate.sh: $VOICECTL missing"; exit 2; }
info "repo $(git rev-parse --short HEAD 2>/dev/null), scratch $SCRATCH"

# ---------------------------------------------------------------------------------------------
section "Phase 1 — lint"
# The repo configures NO linter (README: "no ruff/mypy gate — pytest is the gate"). Pyflakes-class
# defects (undefined names F821, unused imports F401, syntax E9) are real defects regardless, so
# ruff gates on F,E9 when it is installed; nothing is invented.
if command -v ruff >/dev/null 2>&1; then
  if run_logged ruff-FE9 120 ruff check --select F,E9 voice_typing tests tools/asr-lab; then
    pass "lint:ruff-F,E9" "no pyflakes/syntax errors in voice_typing/ tests/ tools/asr-lab/"
  else
    fail "lint:ruff-F,E9" "ruff found pyflakes/syntax errors"; show_log ruff-FE9 3000
  fi
  run_logged ruff-default 120 ruff check --output-format concise voice_typing tests
  info "lint:ruff-default-ruleset: $(grep -cE '^[^ ]+:[0-9]+:[0-9]+:' "$SCRATCH/logs/ruff-default.log" 2>/dev/null || echo 0) findings under ruff's default rules (informational — not a project gate)"
else
  skip "lint:ruff-F,E9" "ruff not installed"
fi
SH_OK=1
for f in install.sh voice_typing/launch_daemon.sh voice_typing/status.sh integrations/neovim/tests/run.sh integrations/pi/test/install_smoke.sh integrations/pi/install.sh integrations/pi/uninstall.sh tests/test_idle_and_gpu.sh tests/e2e_virtual_mic.sh tests/make_test_audio.sh tests/d1_duck_evidence.sh; do
  [ -f "$f" ] || continue
  bash -n "$f" 2>> "$SCRATCH/logs/bash-n.log" || { SH_OK=0; echo "syntax error in $f" >> "$SCRATCH/logs/bash-n.log"; }
done
if [ "$SH_OK" -eq 1 ]; then pass "lint:bash-n" "all shell scripts parse"; else fail "lint:bash-n" "shell syntax errors"; show_log bash-n 1500; fi

# ---------------------------------------------------------------------------------------------
section "Phase 2 — type checking"
if command -v npm >/dev/null 2>&1 && [ -d integrations/pi/node_modules ]; then
  if run_logged pi-typecheck 300 sh -c 'cd integrations/pi && npm run typecheck'; then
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
if git ls-files | grep -Eq '(^|/)(\.prettierrc.*|\.editorconfig|ruff\.toml|\.ruff\.toml|setup\.cfg|tox\.ini)$'; then
  info "style:configs: $(git ls-files | grep -E '(^|/)(\.prettierrc.*|\.editorconfig|ruff\.toml|\.ruff\.toml|setup\.cfg|tox\.ini)$' | tr '\n' ' ')"
else
  skip "style" "the repo configures no formatter/style checker (no .editorconfig, prettier, black or ruff style config)"
fi

# ---------------------------------------------------------------------------------------------
section "Phase 4 — unit tests (whole-directory hermetic sweep, one invocation)"
# The gate the PRD itself uses ("full hermetic pytest sweep excluding the two real-model suites").
# test_feed_audio.py / test_streaming.py construct REAL recorders (CUDA + minutes): opt-in only.
if run_logged pytest-hermetic 1500 "$PY" -m pytest tests -q -p no:cacheprovider -rs --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py; then
  pass "unit:hermetic-sweep" "$(grep -E '^[0-9]+ passed' "$SCRATCH/logs/pytest-hermetic.log" | tail -1)"
else
  fail "unit:hermetic-sweep" "hermetic pytest sweep is red (rc=$?)"; show_log pytest-hermetic 6000
fi
if grep -q '^SKIPPED' "$SCRATCH/logs/pytest-hermetic.log"; then
  info "unit:skips (bounded): $(grep '^SKIPPED' "$SCRATCH/logs/pytest-hermetic.log" | cut -c1-110 | sort | uniq -c | sort -rn | head -8 | tr '\n' ';')"
fi
if [ "${VT_VALIDATE_CUDA:-0}" = "1" ]; then
  if run_logged pytest-feed-audio 1500 "$PY" -m pytest tests/test_feed_audio.py -q -p no:cacheprovider; then
    pass "unit:real-model-T1" "$(grep -E '^[0-9]+ passed' "$SCRATCH/logs/pytest-feed-audio.log" | tail -1)"
  else
    fail "unit:real-model-T1" "test_feed_audio.py failed/timed out"; show_log pytest-feed-audio 4000
  fi
  if run_logged pytest-streaming 1500 "$PY" -m pytest tests/test_streaming.py -q -p no:cacheprovider; then
    pass "unit:real-model-T8" "$(grep -E '^[0-9]+ passed' "$SCRATCH/logs/pytest-streaming.log" | tail -1)"
  else
    fail "unit:real-model-T8" "test_streaming.py failed/timed out"; show_log pytest-streaming 4000
  fi
else
  skip "unit:real-model-T1/T8" "real-model GPU suites not run (opt in with VT_VALIDATE_CUDA=1; needs free VRAM)"
fi

# ---------------------------------------------------------------------------------------------
section "Phase 5 — end-to-end (real clients, production daemon, hermetic boundaries)"
section "5a — CI legs (.github/workflows/native-editor-hermetic.yml)"
if run_logged leg-tokenizer 300 "$PY" -m pytest tests/test_prompt_engine.py -q -k raw_hf -p no:cacheprovider; then
  pass "ci:raw-tokenizer" "$(grep -E '^[0-9]+ passed' "$SCRATCH/logs/leg-tokenizer.log" | tail -1)"
else
  fail "ci:raw-tokenizer" "raw tokenizer regression leg failed"; show_log leg-tokenizer 3000
fi
if [ -x /usr/bin/nvim ] || command -v nvim >/dev/null 2>&1; then
  if VT_NVIM_PTY=1 run_logged leg-nvim-pty 300 env VT_NVIM_PTY=1 "$PY" -m pytest tests/test_native_editor_journeys.py -q -k neovim -p no:cacheprovider; then
    if grep -q ' skipped' "$SCRATCH/logs/leg-nvim-pty.log" && ! grep -qE '[1-9][0-9]* passed' "$SCRATCH/logs/leg-nvim-pty.log"; then
      fail "ci:neovim-pty-journey" "leg SKIPPED (a missing tool must never produce a green job)"
    else
      pass "ci:neovim-pty-journey" "$(grep -E '^[0-9]+ passed' "$SCRATCH/logs/leg-nvim-pty.log" | tail -1) — $(nvim --version | head -1)"
    fi
  else
    fail "ci:neovim-pty-journey" "real Neovim PTY journey vs the production ControlServer failed"; show_log leg-nvim-pty 4000
  fi
else
  skip "ci:neovim-pty-journey" "nvim not installed"
fi
if command -v node >/dev/null 2>&1; then
  if run_logged leg-pi-net 300 env VT_PI_NET=1 "$PY" -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client -p no:cacheprovider; then
    if grep -q ' skipped' "$SCRATCH/logs/leg-pi-net.log" && ! grep -qE '[1-9][0-9]* passed' "$SCRATCH/logs/leg-pi-net.log"; then
      fail "ci:pi-net-client-journey" "leg SKIPPED (a missing tool must never produce a green job)"
    else
      pass "ci:pi-net-client-journey" "$(grep -E '^[0-9]+ passed' "$SCRATCH/logs/leg-pi-net.log" | tail -1)"
    fi
  else
    fail "ci:pi-net-client-journey" "real Pi client over node:net vs the production ControlServer failed"; show_log leg-pi-net 4000
  fi
else
  skip "ci:pi-net-client-journey" "node not installed"
fi

section "5b — adapter suites"
if command -v nvim >/dev/null 2>&1; then
  if run_logged nvim-lua-suite 280 sh integrations/neovim/tests/run.sh; then
    pass "adapter:neovim-lua" "ALL GREEN — $(grep -oE '[0-9]+ (pass|assertions|checks)' "$SCRATCH/logs/nvim-lua-suite.log" | tr '\n' ',' | cut -c1-120)"
  else
    fail "adapter:neovim-lua" "integrations/neovim/tests/run.sh is red"; show_log nvim-lua-suite 3000
  fi
else
  skip "adapter:neovim-lua" "nvim not installed"
fi
if command -v npm >/dev/null 2>&1 && [ -d integrations/pi/node_modules ]; then
  if run_logged pi-npm-test 300 sh -c 'cd integrations/pi && npm test'; then
    pass "adapter:pi-typescript" "$(grep -E 'ℹ (pass|fail|skipped) ' "$SCRATCH/logs/pi-npm-test.log" | tr '\n' ' ')"
  else
    fail "adapter:pi-typescript" "npm test is red"; show_log pi-npm-test 3000
  fi
else
  skip "adapter:pi-typescript" "npm or node_modules absent"
fi

section "5c — `voicectl hotkey` against a REAL Neovim in a pty (one editor under one window pid)"
# README "One key for tmux AND nvim": a focused nvim WITH its client (published socket) is
# started/stopped natively over RPC. The journey pins NOTHING about the process model: it runs the
# real editor binary the way a terminal emulator does (child of a "window" process) and asks the
# production router + the production `_hotkey_nvim` what they see.
if command -v nvim >/dev/null 2>&1; then
  cat > "$SCRATCH/j_hotkey.py" <<'PY'
import atexit, os, pty, re, signal, subprocess, sys, time
os.environ.pop("TMUX", None)
REPO = os.getcwd()
from voice_typing import focus, ctl
RT = sys.argv[1]
def check(name, cond, detail=""):
    print(("CHECK-PASS " if cond else "CHECK-FAIL ") + name + (" — " + detail if detail else ""), flush=True)
def spawn(cmd):
    pid, fd = pty.fork()
    if pid == 0:
        os.environ["TERM"] = "xterm-256color"; os.environ["XDG_RUNTIME_DIR"] = RT
        os.execvp("bash", ["bash", "-c", cmd])
    os.set_blocking(fd, False)   # drained non-blocking below: a full pty buffer would stall the editor
    return pid, fd
def drain(fd):
    try:
        while os.read(fd, 65536): pass
    except (BlockingIOError, OSError): pass
def wait_for(fd, pred, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        drain(fd)
        if pred(): return True
        time.sleep(0.05)
    return False
def procs(window_pid):
    rows = []
    for p in sorted(focus.descendants(window_pid)):
        try: rows.append("%d %s %s" % (p, open("/proc/%d/comm" % p).read().strip(), open("/proc/%d/cmdline" % p, "rb").read().replace(b"\0", b" ").decode()[:40]))
        except OSError: pass
    return rows
def sockets():
    d = os.path.join(RT, "voice-typing", "nvim")
    return [n for n in os.listdir(d) if n.endswith(".sock")] if os.path.isdir(d) else []

# --- Journey 1: ONE nvim (plugin loaded, socket published) in a bare terminal -------------
lua = 'set rtp+=%s/integrations/neovim | lua require("voice_typing").setup{}' % REPO
w1, fd1 = spawn("nvim --clean -u NONE -c '%s'; sleep 120" % lua)
atexit.register(lambda: os.killpg(w1, signal.SIGKILL) if os.path.exists("/proc/%d" % w1) else None)
os.environ["XDG_RUNTIME_DIR"] = RT
published = wait_for(fd1, lambda: bool(sockets()), 15)
drain(fd1)
print("editor binary: " + subprocess.run(["nvim", "--version"], capture_output=True, text=True, timeout=5).stdout.splitlines()[0])
print("process tree under the window pid:", *procs(w1), sep="\n  ")
check("hotkey:one-nvim-publishes-socket", published, "the plugin published $XDG_RUNTIME_DIR/voice-typing/nvim/<pid>.sock: %r" % sockets())
# the compositor's answer for this terminal window: the window pid is the editor's ANCESTOR
focus.focused_window = lambda: {"pid": w1, "class": "Alacritty"}
focus.tmux_clients = lambda: []           # bare terminal: no tmux
s = focus.resolve()
print("focus.resolve() ->", s)
check("hotkey:one-nvim-resolves-to-nvim", s.kind == "nvim", "resolve()=%r (ONE editor must never be 'ambiguous': README promises its native session)" % (s.kind,))
reply = ctl._hotkey_nvim()
print("ctl._hotkey_nvim() ->", repr(reply))
check("hotkey:one-nvim-reaches-the-editor", reply is not None and not reply.startswith("error: ambiguous focus"),
      "ONE real nvim was refused as ambiguous — the global key can neither start nor stop its native session" if (reply or "").startswith("error: ambiguous") else repr(reply))
os.killpg(w1, signal.SIGKILL)
drain(fd1)
try: os.waitpid(w1, 0)
except OSError: pass
PY
  if run_py e2e-hotkey 120 "$SCRATCH/rt" < "$SCRATCH/j_hotkey.py"; then
    pass "e2e:hotkey-real-nvim" "one real nvim under one window pid resolves to nvim and the hotkey reaches it"
  else
    fail "e2e:hotkey-real-nvim" "the focus router mis-identifies ONE real Neovim (see report)"; show_log e2e-hotkey 3000
  fi
else
  skip "e2e:hotkey-real-nvim" "nvim not installed"
fi

section "5d — personal vocabulary (PRD §4.11)"
# 5d.1 — the documented CLI workflow, through the installed console script, with no daemon.
export VT_CFG="$SCRATCH/cfg"
cat > "$SCRATCH/j_vocab_cli.sh" <<'SH'
set -u
export XDG_CONFIG_HOME="$VT_CFG" XDG_RUNTIME_DIR=/nonexistent
rm -rf "$XDG_CONFIG_HOME/voice-typing"                      # the journey starts from an EMPTY store
V="timeout 20 $VOICECTL"; ST="$XDG_CONFIG_HOME/voice-typing/vocabulary.json"
f=0
ck() { if [ "$2" = "$3" ]; then echo "CHECK-PASS $1"; else echo "CHECK-FAIL $1 — rc=$2 expected $3: $4"; f=$((f+1)); fi; }
o=$($V vocab list 2>&1); ck "vocab:list-empty-creates-nothing" "$?" "0" "$o"; [ ! -e "$XDG_CONFIG_HOME/voice-typing" ] && echo "CHECK-PASS vocab:empty-store-leaves-no-file" || { echo "CHECK-FAIL vocab:empty-store-leaves-no-file"; f=$((f+1)); }
o=$($V vocab add hyprland 2>&1); ck "vocab:add-hint" "$?" "0" "$o"
o=$($V vocab add hyprland --instead-of Hyperland 2>&1); ck "vocab:add-correction" "$?" "0" "$o"
o=$($V vocab add hyprland --instead-of Hyperland 2>&1); case "$o" in unchanged*) echo "CHECK-PASS vocab:add-is-idempotent";; *) echo "CHECK-FAIL vocab:add-is-idempotent — $o"; f=$((f+1));; esac
o=$($V vocab add 'Hypr Land' --instead-of Hyperland 2>&1); ck "vocab:conflict-in-one-list-refused" "$?" "1" "$o"
o=$($V vocab add CTranslate2 --profile linux 2>&1); ck "vocab:add-creates-profile" "$?" "0" "$o"
o=$($V vocab list --profile linux 2>&1); case "$o" in *CTranslate2*hyprland*"inherited"*) echo "CHECK-PASS vocab:list-profile-shows-own-and-inherited";; *) echo "CHECK-FAIL vocab:list-profile-shows-own-and-inherited — $o"; f=$((f+1));; esac
o=$($V vocab remove hyprland --instead-of Hyperland 2>&1); ck "vocab:remove-correction-keeps-hint" "$?" "0" "$o"
o=$($V vocab list 2>&1); case "$o" in *$'\n  hyprland') echo "CHECK-PASS vocab:term-kept-as-bare-hint";; *) echo "CHECK-FAIL vocab:term-kept-as-bare-hint — $o"; f=$((f+1));; esac
o=$($V vocab use linux 2>&1); ck "vocab:use" "$?" "0" "$o"
o=$($V vocab use off 2>&1); ck "vocab:use-off" "$?" "0" "$o"; o=$($V vocab use default 2>&1); ck "vocab:use-default" "$?" "0" "$o"
o=$($V vocab use nope 2>&1); ck "vocab:unknown-profile-is-error-1" "$?" "1" "$o"
o=$($V vocab add '' 2>&1); ck "vocab:empty-term-refused" "$?" "1" "$o"
o=$($V vocab add hyprland --instead-of HYPRland 2>&1); ck "vocab:same-as-term-refused" "$?" "1" "$o"
o=$($V start --vocab nosuch 2>&1); ck "cli:vocab-unknown-profile-64" "$?" "64" "$o"
o=$($V start --vocab linux 2>&1); ck "cli:vocab-known-profile-daemon-down-2" "$?" "2" "$o"
o=$($V stop --vocab linux 2>&1); ck "cli:vocab-only-on-arm-commands-64" "$?" "64" "$o"
o=$($V vocab --help >/dev/null 2>&1); ck "cli:vocab-help-exit-0" "$?" "0" "$o"
printf '{"version": 1, "selected": "default", "profiles": {"default": {"x": "notalist"}}}' > "$ST"; before=$(head -c 200 "$ST")
o=$($V vocab add foo 2>&1); ck "vocab:malformed-store-refuses-write" "$?" "1" "$o"; [ "$(head -c 200 "$ST")" = "$before" ] && echo "CHECK-PASS vocab:malformed-store-byte-identical" || { echo "CHECK-FAIL vocab:malformed-store-byte-identical"; f=$((f+1)); }
rm -f "$ST" "$ST.lock"
[ -s "$ST" ] && { echo "CHECK-FAIL vocab:scratch-cleaned"; f=$((f+1)); } || echo "CHECK-PASS vocab:scratch-cleaned"
exit $f
SH
if run_logged e2e-vocab-cli 200 bash "$SCRATCH/j_vocab_cli.sh" && ! grep -q CHECK-FAIL "$SCRATCH/logs/e2e-vocab-cli.log"; then
  pass "e2e:vocab-cli-workflow" "$(grep -c CHECK-PASS "$SCRATCH/logs/e2e-vocab-cli.log") checks — add/list/remove/use, exit taxonomy, malformed store"
else
  fail "e2e:vocab-cli-workflow" "the documented `voicectl vocab` workflow has a failing check"; show_log e2e-vocab-cli 3000
fi

# 5d.2 — LIVE typing journey: a corrected term in the middle of a sentence must not stall the
# stream. Default production settings (stream_chunks="char", revision debounce 2.0 s), the real
# StreamingOutput + the real correction engine, exactly as daemon.on_partial orders them.
cat > "$SCRATCH/j_vocab_live.py" <<'PY'
import sys
from voice_typing import streaming, vocabulary
class Screen:
    def __init__(s): s.calls = []; s.screen = ""
    def type_text(s, t): s.calls.append(("type", t)); s.screen += t
    def press_backspace(s, n): s.calls.append(("bs", n)); s.screen = s.screen[:-n]
class F:
    def update_partial(s, t): pass
t = [0.0]; b = Screen()
eng = streaming.StreamingOutput(b, F(), True, append_space=True, clock=lambda: t[0])   # production defaults
rules = vocabulary.compile_rules({"hyprland": ["hyperland"]})
# the decoder's stabilized partials every 200 ms: the raw word is on screen before its right
# boundary exists; the NEXT partial already carries the correction (right_closed=False).
seq = [(0.0, "open the Hyperland"), (0.2, "open the Hyperland config"), (0.4, "open the Hyperland config and"),
       (0.6, "open the Hyperland config and edit"), (0.8, "open the Hyperland config and edit it"),
       (1.0, "open the Hyperland config and edit it now")]
stalled_at = None
for ts, raw in seq:
    t[0] = ts
    eng.on_partial(vocabulary.correct(raw, rules, right_closed=False))
    print("t=%3.1f screen=%r" % (ts, b.screen))
    if ts >= 0.6 and "hyprland" not in b.screen and stalled_at is None:
        stalled_at = ts
ok_live = "hyprland config" in b.screen and "Hyperland" not in b.screen
print(("CHECK-PASS " if ok_live else "CHECK-FAIL ") + "vocab:live-correction-without-stall — screen 1.0 s after the correction became known: %r" % b.screen)
# and the final still lands corrected exactly once (the authoritative commit)
t[0] = 1.2
eng.commit(vocabulary.correct("open the Hyperland config and edit it now", rules, right_closed=True))   # the authoritative commit (never debounced)
print("after commit: screen=%r" % b.screen)
ok_final = b.screen == "open the hyprland config and edit it now "
print(("CHECK-PASS " if ok_final else "CHECK-FAIL ") + "vocab:final-corrected-once — %r" % b.screen)
sys.exit(0 if ok_live and ok_final else 1)
PY
if run_py e2e-vocab-live 60 < "$SCRATCH/j_vocab_live.py"; then
  pass "e2e:vocab-live-correction" "a mid-sentence corrected term appears live without a stall and the commit is exact"
else
  fail "e2e:vocab-live-correction" "live typing stalls on a mid-sentence vocabulary correction (see report)"; show_log e2e-vocab-live 3000
fi

# 5d.3 — profile precedence: "Named profiles add to the default list and override its rule for the
# same heard spelling" (PRD §4.11). A store built ONLY with valid CLI commands must compile.
cat > "$SCRATCH/j_vocab_prec.py" <<'PY'
import os, sys
os.environ["XDG_CONFIG_HOME"] = sys.argv[1]
from voice_typing import ctl, vocabulary
ctl.main(["vocab", "add", "hyperland", "--instead-of", "hyper land"])        # default: term + correction
ctl.main(["vocab", "add", "hyprland", "--instead-of", "Hyperland", "--profile", "linux"])  # linux maps the same heard spelling elsewhere
ctl.main(["vocab", "use", "linux"])
store = vocabulary.default_store()
try:
    ev = store.effective("linux")
    heard = {r.heard.casefold(): r.term for r in ev.rules}
    print("effective(linux).rules:", ev.rules)
    ok = heard.get("hyperland") == "hyprland" and heard.get("hyper land") == "hyperland"
    print(("CHECK-PASS " if ok else "CHECK-FAIL ") + "vocab:profile-overrides-default-rule — heard 'hyperland' -> %r (PRD: the profile's rule wins)" % heard.get("hyperland"))
except vocabulary.VocabularyError as e:
    print("CHECK-FAIL vocab:profile-overrides-default-rule — the saved selection cannot even be compiled: %s" % e)
rc = ctl.main(["start", "--vocab", "linux"])   # XDG_RUNTIME_DIR is unset/invalid below -> a healthy store answers exit 2
print("voicectl start --vocab linux -> rc", rc)
print(("CHECK-PASS " if rc != 1 else "CHECK-FAIL ") + "vocab:explicit-profile-start-not-refused")
sys.exit(0)
PY
if run_py e2e-vocab-precedence 60 env XDG_RUNTIME_DIR=/nonexistent "$SCRATCH/cfg2" < "$SCRATCH/j_vocab_prec.py" && ! grep -q CHECK-FAIL "$SCRATCH/logs/e2e-vocab-precedence.log"; then
  pass "e2e:vocab-profile-precedence" "a named profile overrides a default rule for the same heard spelling"
else
  fail "e2e:vocab-profile-precedence" "a CLI-built profile that overrides a default term cannot be compiled"; show_log e2e-vocab-precedence 3000
fi

section "5e — tmux focus router on a PRIVATE tmux server (seed cut + ambiguity)"
if command -v tmux >/dev/null 2>&1; then
  cat > "$SCRATCH/j_tmux.py" <<'PY'
import fcntl, os, pty, signal, struct, subprocess, sys, termios, time
SOCKET_DIR = sys.argv[1]
os.environ.pop("TMUX", None)                   # never the operator's server
os.environ["TMUX_TMPDIR"] = SOCKET_DIR         # the PRIVATE server's socket lives under our scratch
TMUX = "/usr/bin/tmux"; NAME = "vtvalidate"
fail = 0
def check(name, cond, detail=""):
    global fail
    print(("CHECK-PASS " if cond else "CHECK-FAIL ") + name + (" — " + detail if detail else ""), flush=True)
    if not cond: fail += 1
def run(*a):
    return subprocess.run([TMUX, "-L", NAME, *a], capture_output=True, text=True, timeout=10, env={**os.environ, "TMUX": ""}).stdout
BASH_MM = subprocess.run(["bash", "-c", "echo ${BASH_VERSION:0:3}"], capture_output=True, text=True, timeout=5).stdout.strip()
run("new-session", "-d", "-s", "work", "-x", "40", "-y", "14", "env", "TERM=xterm-256color", "bash", "--noprofile", "--norc", "-i")
server_pid = int(run("display-message", "-p", "#{pid}").strip() or 0)
os.environ["TMUX"] = "%s/tmux-%d/%s,%d,0" % (SOCKET_DIR, os.getuid(), NAME, server_pid)   # what a pane's shell inherits
from voice_typing import focus, typing_backends
PANE = "%0"
def cur():
    return run("display-message", "-p", "-t", PANE, "#{cursor_x} #{cursor_y}").split()
def pane_cmd():
    return run("display-message", "-p", "-t", PANE, "#{pane_current_command}").strip()
def settle(running=None):                       # bounded: (optionally) wait for the command to RUN, then for a still cursor
    end = time.monotonic() + 10
    if running:                                  # e.g. "sleep": the shell must be INSIDE the command
        while time.monotonic() < end and pane_cmd() != running: time.sleep(0.03)
    last = None
    while time.monotonic() < end:
        now = cur(); time.sleep(0.15)
        if now and now == last and pane_cmd() == (running or "bash"): return now   # still cursor AND the expected foreground command
        last = now
    return last or ["0", "0"]
def case(label, keys, expect_last_row, forbidden=(), running=None):
    run("send-keys", "-t", PANE, "-l", keys); run("send-keys", "-t", PANE, "Enter")
    cx, cy = map(int, settle(running))
    f = focus.TmuxFront(0, "work", PANE, None, "bash", cx, cy)
    seed = focus.tmux_text_before_caret(f); rows = seed.split("\n")
    ok = rows[-1] == expect_last_row and not any(x in rows[-1] for x in forbidden)   # the CARET row must be EXACTLY the pre-caret text
    check(label, ok, "cursor=(%d,%d) caret row=%r expected %r" % (cx, cy, rows[-1], expect_last_row))
    return seed
settle()
case("tmux:seed-ascii-cut-at-caret", "printf 'Abcdef\\x1b[3D'; sleep 3", "Abc", ("def",), running="sleep")
settle()
case("tmux:seed-wide-chars-cut-by-cell", "printf 'A🐍🐍bcdef\\x1b[3D'; sleep 3", "A🐍🐍bc", ("def",), running="sleep")
settle()
# the round-003 repro: a wrapped line ABOVE the caret must not shift the cut; text AFTER the caret never leaks
long = "LONG-" + "x" * 49
s = case("tmux:seed-wrapped-line-above-caret", "printf '%s\\nLINE1\\nLINE2_BELOW_CARET\\n\\x1b[2A\\x1b[3C\\n'" % long, "bash-%s$" % BASH_MM, ("W_CARET", "LINE2"))
check("tmux:seed-keeps-rows-above", "LINE1" in s and "x" * 30 in s, "rows above the caret are part of the seed; seed=%r" % s[-160:])
# ambiguity: ONE attached client under the window pid -> 'single'; TWO -> 'ambiguous' (never a guess)
run("new-session", "-d", "-s", "other", "-x", "40", "-y", "14", "env", "TERM=xterm-256color", "bash", "--noprofile", "--norc", "-i")
def attach(sess):
    pid, fd = pty.fork()
    if pid == 0:
        os.environ["TERM"] = "xterm"
        os.execvp(TMUX, [TMUX, "-L", NAME, "attach-session", "-t", sess])
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 20, 40, 0, 0))
    os.set_blocking(fd, False)
    return pid, fd
def wait_clients(n):
    end = time.monotonic() + 8
    while time.monotonic() < end:
        for _fd in fds:
            try:
                while os.read(_fd, 65536): pass
            except OSError: pass
        if len([l for l in run("list-clients", "-F", "#{client_pid}").splitlines() if l.strip()]) >= n: return True
        time.sleep(0.05)
    return False
fds = []
k1 = attach("work"); fds.append(k1[1]); wait_clients(1)
me = {"pid": os.getpid(), "class": "Alacritty"}       # BOTH clients are children of this process = one terminal window
st, fr = focus.tmux_focus(me)
check("tmux:focus-single-client", st == "single" and fr is not None and fr.pane_id == PANE, "state=%r front=%r" % (st, fr))
k2 = attach("other"); fds.append(k2[1]); wait_clients(2)
st2, fr2 = focus.tmux_focus(me)
check("tmux:focus-two-clients-is-ambiguous", st2 == "ambiguous" and fr2 is None, "state=%r front=%r (two attached clients under ONE pid)" % (st2, fr2))
for pid, fd in (k1, k2):
    try: os.killpg(pid, signal.SIGKILL)
    except OSError: pass
    try: os.waitpid(pid, 0)
    except OSError: pass
# the typing backend must never guess in the ambiguous case (no real injector is spawned: the
# keystroke fallback is a recorder here)
tmux_ops = []; keys = []
class Runner:                                    # stands in for subprocess.run: NO real tmux op
    def __call__(self, cmd, **k): tmux_ops.append(cmd); return None
class Keys:                                      # the keystroke fallback as a recorder: NO injector spawn
    def type_text(self, x): keys.append(("type", x))
    def press_backspace(self, n): keys.append(("bs", n))
be = typing_backends.TmuxBackend(fallback=Keys(), resolve=lambda: None, focus_state=lambda: ("ambiguous", None), runner=Runner())
be.type_text("word"); be.press_backspace(3)
check("tmux:backend-ambiguous-uses-keystrokes-not-a-guessed-pane", tmux_ops == [] and keys == [("type", "word"), ("bs", 3)], "tmux ops=%r keystrokes=%r" % (tmux_ops, keys))
run("kill-server")                              # the PRIVATE server only; the bash side verifies it is gone
sys.exit(fail)
PY
  if run_py e2e-tmux-router 120 "$SCRATCH/tmux" < "$SCRATCH/j_tmux.py" && ! grep -q CHECK-FAIL "$SCRATCH/logs/e2e-tmux-router.log"; then
    pass "e2e:tmux-focus-router" "caret-accurate seed (ASCII, wide chars, wrapped rows) and ambiguity refusal on a private server"
  else
    fail "e2e:tmux-focus-router" "a private-tmux journey failed"; show_log e2e-tmux-router 4000
  fi
  # bounded teardown of the PRIVATE server only (never the operator's default server)
  [ -S "$SCRATCH/tmux/tmux-$(id -u)/vtvalidate" ] && timeout 10 /usr/bin/tmux -S "$SCRATCH/tmux/tmux-$(id -u)/vtvalidate" kill-server >/dev/null 2>&1
  if timeout 10 pgrep -f '^/usr/bin/tmux -L vtvalidate' >/dev/null 2>&1; then
    fail "e2e:tmux-private-server-teardown" "a private vtvalidate tmux server survived the journey"
    timeout 10 pkill -KILL -f '^/usr/bin/tmux -L vtvalidate'
  fi
else
  skip "e2e:tmux-focus-router" "tmux not installed"
fi

section "5f — cancel journeys on the production daemon fixture (evdev gesture vs socket)"
cat > "$SCRATCH/j_cancel.py" <<'PY'
import sys
sys.path.insert(0, "tests")
import test_daemon as t
from voice_typing.streaming import StreamingOutput
class Screen:
    def __init__(s): s.calls = []; s.screen = ""
    def type_text(s, x): s.calls.append(("type", x)); s.screen += x
    def press_backspace(s, n): s.calls.append(("bs", n)); s.screen = s.screen[:-n]
fail = 0
def check(name, cond, detail=""):
    global fail
    print(("CHECK-PASS " if cond else "CHECK-FAIL ") + name + (" — " + detail if detail else ""))
    if not cond: fail += 1
d, fb = t._make_cancel_daemon(); scr = Screen(); d._backend = scr
d._stream = StreamingOutput(scr, d._feedback, True, append_space=True)
d._stream.on_partial("hello wor")
r = d.cancel(keystroke_deleted_char=False)                       # `voicectl cancel` / socket "cancel"
check("cancel:socket-rewinds-whole-tail", scr.screen == "" and scr.calls[-1] == ("bs", 9) and r["ok"] and r["listening"], "screen=%r calls=%r" % (scr.screen, scr.calls))
check("cancel:nothing-recorded", fb.finals == [], "the cancelled fragment is excluded from recovery")
r = d.cancel(keystroke_deleted_char=False)                       # idempotent: no tail -> no backspace
check("cancel:idempotent-no-extra-backspace", len(scr.calls) == 2 and r["ok"], "calls=%r" % (scr.calls,))
d2, _ = t._make_cancel_daemon(); s2 = Screen(); d2._backend = s2
d2._stream = StreamingOutput(s2, d2._feedback, True, append_space=True)
d2._stream.on_partial("hello wor"); s2.screen = s2.screen[:-1]   # the PHYSICAL Backspace deleted one char
d2.cancel()                                                      # the evdev gesture (default)
check("cancel:evdev-gesture-compensates-minus-1", s2.screen == "" and s2.calls[-1] == ("bs", 8), "screen=%r calls=%r" % (s2.screen, s2.calls))
sys.exit(fail)
PY
if run_py e2e-cancel 90 < "$SCRATCH/j_cancel.py" && ! grep -q CHECK-FAIL "$SCRATCH/logs/e2e-cancel.log"; then
  pass "e2e:cancel-rewind-accounting" "socket cancel rewinds len(tail); the evdev gesture keeps the −1 compensation; idempotent"
else
  fail "e2e:cancel-rewind-accounting" "a cancel journey failed"; show_log e2e-cancel 3000
fi

section "5g — `voicectl` over the private PRODUCTION control socket"
cat > "$SCRATCH/j_socket.py" <<'PY'
import os, subprocess, sys
cfg = sys.argv[1]
os.environ["XDG_CONFIG_HOME"] = cfg
sys.path.insert(0, "tests")
from voice_typing import ctl, vocabulary
ctl.main(["vocab", "add", "hyprland", "--instead-of", "Hyperland"])   # a real saved store (default list)
import native_editor_harness as nh
fail = 0
def check(name, cond, detail=""):
    global fail
    print(("CHECK-PASS " if cond else "CHECK-FAIL ") + name + (" — " + detail if detail else ""))
    if not cond: fail += 1
def vc(*args):
    p = subprocess.run(["timeout", "20", ".venv/bin/voicectl", *args], capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr
with nh.NativeEditorHarness() as h:
    rt = os.environ["XDG_RUNTIME_DIR"]
    rec = []
    class Backend:                                                 # a recorder instead of the tripwire
        def type_text(self, x): rec.append(("type", x))
        def press_backspace(self, n): rec.append(("bs", n))
    h.d._backend = Backend()
    rc, out, err = vc("status")
    check("ctl:status-idle-over-socket", rc == 0 and "listening: off" in out and "vocabulary:" in out, "rc=%d %r" % (rc, [l for l in out.splitlines() if l.startswith("vocabulary")]))
    rc, out, err = vc("start", "--vocab", "off")
    check("ctl:start-vocab-off-arms", rc == 0 and "listening: on" in out, "rc=%d out=%r err=%r" % (rc, out.strip()[:80], err.strip()[:80]))
    rc, out, err = vc("status")
    check("ctl:status-armed-shows-active-profile", rc == 0 and "listening: on" in out and "vocabulary: off" in out, "%r" % [l for l in out.splitlines() if l.startswith("vocabulary")])
    rc, out, err = vc("cancel")                                    # nothing pending: ok, no backspace
    check("ctl:cancel-no-tail-is-noop", rc == 0 and rec == [], "rc=%d rec=%r" % (rc, rec))
    rc, out, err = vc("stop")
    check("ctl:stop-disarms", rc == 0, "rc=%d %r" % (rc, out.strip()[:60]))
    rc, out, err = vc("status", "--bogus")
    check("ctl:argparse-usage-error-64", rc == 64, "rc=%d" % rc)
    rc, out, err = vc("toggle", "extra")
    check("ctl:extra-positional-64", rc == 64, "rc=%d" % rc)
    rc, out, err = vc("recover", "not-a-uuid", "extra")
    check("ctl:recover-extra-64", rc == 64, "rc=%d" % rc)
sys.exit(fail)
PY
if run_py e2e-ctl-socket 120 "$SCRATCH/cfg3" < "$SCRATCH/j_socket.py" && ! grep -q CHECK-FAIL "$SCRATCH/logs/e2e-ctl-socket.log"; then
  pass "e2e:voicectl-production-socket" "status/start/stop/cancel + usage-error taxonomy over the production ControlServer"
else
  fail "e2e:voicectl-production-socket" "a voicectl journey over the production socket failed"; show_log e2e-ctl-socket 4000
fi

# opt-in, READ-ONLY: the operator's live daemon (one bounded status; never start/stop/toggle/quit)
if [ "${VT_VALIDATE_LIVE:-0}" = "1" ]; then
  if run_logged live-status 15 "$VOICECTL" status; then
    pass "live:voicectl-status" "$(head -c 300 "$SCRATCH/logs/live-status.log" | tr '\n' ' ')"
  else
    fail "live:voicectl-status" "live daemon did not answer `voicectl status` within 15 s (rc=$?) — a wedge per AGENTS.md"
  fi
else
  skip "live:voicectl-status" "not requested (VT_VALIDATE_LIVE=1 for one read-only status)"
fi

# ---------------------------------------------------------------------------------------------
section "Summary"
printf 'passed: %d  failed: %d  skipped: %d\n' "${#PASSES[@]}" "$FAIL_N" "${#SKIPS[@]}"
if [ "$FAIL_N" -gt 0 ]; then
  echo "failed checks:"; for f in "${FAILS[@]}"; do echo "  - $f"; done
  echo "logs (bounded) kept under $SCRATCH/logs until exit; details are in validation_report.md"
  exit 1
fi
echo "ALL GATES GREEN"
exit 0

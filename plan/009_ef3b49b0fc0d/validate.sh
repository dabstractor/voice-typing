#!/usr/bin/env bash
# validate.sh — comprehensive validation for the voice-typing repository.
#
# A phase is a hard GATE only where the repo itself owns that tooling; everything else is
# advisory (WARN/INFO).  Exit 0 iff every GATE passed.
#
#   0 preflight     interpreter/tool versions vs the CI pins, lockfile in sync, Python AST
#                   syntax (no files written), shell `bash -n`/`sh -n`, repo-state baseline
#   1 lint          ruff critical rules (E9,F63,F7,F82 — syntax + undefined names) over the
#                   package, tests and adapters; ShellCheck `-S error`; conflict markers.
#                   (README: "there is no ruff/mypy gate" — ruff's default rules are ADVISORY.)
#   2 type check    integrations/pi `npm run typecheck` (tsc --noEmit). No Python type
#                   checker is configured in the repo (reported, not fabricated).
#   3 style         no formatter/linter config exists -> reported as not-configured.
#   4 unit          EVERY hermetic pytest file, ONE FILE PER CALL under GNU timeout (README:
#                   "Never run bare pytest"). A file that fails under the parallel load is
#                   re-run once sequentially; only a sequential failure is a GATE failure.
#   5 adapters      the three hermetic CI legs (env flags SET — a skip there is a FAIL),
#                   integrations/pi `npm test` + hermetic install/uninstall smoke,
#                   integrations/neovim tests/run.sh (levels 1-3).
#   6 journeys      the user's real workflows, end to end, with NO desktop side effects:
#                   6.1  CLI vs. no daemon (exit 2, usage errors)   6.2 wedged-daemon timeout
#                   6.3  PRODUCTION daemon + control socket + state file on a private
#                        $XDG_RUNTIME_DIR, driven ONLY by the real `voicectl` binary and raw
#                        v1 editor frames (stream / revise / cancel / stop / block / session /
#                        native editor session / recover / context seed / quit)
#                   6.4  config-loader journeys (XDG precedence, invalid values, migration)
#                   6.5  docs <-> code (README commands/flags/config keys, CI legs)
#                   6.6  PRD contract pins (output scope, vocabulary, v1 native scope)
#                   6.7  static tripwires (daemon import purity, no EVIOCGRAB, offline)
#                   6.8  status.sh (tmux status line)      6.9 install.sh / systemd unit
#                   6.10 read-only `voicectl status` of the live daemon (never gates)
#                   6.11 scope guard: repo state unchanged, no leftover process
#   7 heavy         OPT-IN (VT_VALIDATE_HEAVY=1): real-CUDA T1 pipeline + T8 streaming
#                   (no mic, no keystrokes), a PRIVATE real-GPU/real-mic daemon lifecycle
#                   (lazy load -> VRAM -> immediate stop -> idle unload; backend=null, no
#                   toasts, no evdev, no ducking, private socket/config), a 12x stress loop of
#                   the CI leg that a native-Cancel race once flaked, and the real-editor T10c
#                   matrices (upstream Pi, stock Pi-Bolt, Neovim — isolated PTYs).
#
# NOT RUN by this script (they mutate the operator's desktop and need the unit stopped):
#   tests/test_idle_and_gpu.sh, tests/e2e_virtual_mic.sh, tests/d1_duck_evidence.sh.
#
# Usage:   bash validate.sh                      # phases 0-6 (hermetic)
#          VT_VALIDATE_HEAVY=1 bash validate.sh  # + phase 7
#          VT_VALIDATE_PHASES="0 4 6" …          # only these phases
#          VT_VALIDATE_JOBS=4                    # parallel pytest files (default 4)
#          VT_VALIDATE_MAX_SECONDS=2400          # global watchdog (default 40 min; 60 with heavy)
#
# AGENTS.md discipline, honoured throughout:
#   * TWO timeouts on every non-trivial command: inner GNU `timeout` here; the CALLER owns the
#     outer one — run this script as `timeout <N> bash validate.sh` (N > MAX_SECONDS + 120).
#   * The daemon is NEVER run in the foreground; the heavy phase's private daemon is
#     `setsid`-detached, wrapped in its own `timeout`, and signalled BY PID / SESSION ID.
#   * No process is ever located by a name pattern (pkill -f would hit the operator's live
#     systemd daemon AND this script's own command line). Children carry VT_VALIDATE_RUN in
#     their environment; leftovers are found through /proc/<pid>/environ and killed by pid.
#   * `voicectl` is ALWAYS wrapped in `timeout` (the control socket has no server deadline).
#   * /tmp is a RAM-backed tmpfs: every log is size-capped WHILE it is written (tee | head -c),
#     the whole scratch tree lives under one mktemp -d, TMPDIR points into it, and an
#     EXIT/INT/TERM trap removes it (the removal is verified).
#   * The live daemon is never armed/stopped/reconfigured; the only contact is a bounded,
#     read-only `voicectl status`. No real keystrokes, no real clipboard, no MPRIS/volume
#     writes, no systemd start/stop, no model download (HF_HUB_OFFLINE=1 everywhere).
#   * Never `pytest` bare; never a PATH shim that execs a bare name.
#
# NOTE: do not edit this file while it is running (bash reads scripts by byte offset).
set -u -o pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || exit 1
export REPO
cd "$REPO" || exit 1
PY="$REPO/.venv/bin/python"
VOICECTL="$REPO/.venv/bin/voicectl"
JOBS="${VT_VALIDATE_JOBS:-4}"
PHASES="${VT_VALIDATE_PHASES:-0 1 2 3 4 5 6 7}"
HEAVY="${VT_VALIDATE_HEAVY:-0}"
[ "$HEAVY" = "1" ] || PHASES="$(printf '%s\n' $PHASES | tr ' ' '\n' | grep -vx 7 | tr '\n' ' ')"
MAX_SECONDS="${VT_VALIDATE_MAX_SECONDS:-$([ "$HEAVY" = "1" ] && echo 3600 || echo 2400)}"
PER_LOG_CAP=$((1024 * 1024))   # 1 MiB per captured log — bounded WHILE written
TIMEOUT_BIN="$(command -v timeout)" || { echo "validate.sh: GNU timeout is required" >&2; exit 1; }
MODE="${VT_VALIDATE_MODE:-}"   # optional suffix for report files (unused by default)

PASS_N=0; FAIL_N=0; WARN_N=0
FAILS=(); WARNS=(); DURATIONS=()
SWEEP_KILLED=""

say()  { printf '%s\n' "$*"; }
hdr()  { printf '\n======== PHASE %s =======\n' "$*"; }
ok()   { PASS_N=$((PASS_N + 1)); printf '  [PASS] %s\n' "$*"; }
bad()  { FAIL_N=$((FAIL_N + 1)); FAILS+=("$*"); printf '  [FAIL] %s\n' "$*"; }
warn() { WARN_N=$((WARN_N + 1)); WARNS+=("$*"); printf '  [WARN] %s\n' "$*"; }
info() { printf '  [INFO] %s\n' "$*"; }
want() { case " $PHASES " in *" $1 "*) return 0 ;; esac; return 1; }

# ---------------------------------------------------------------- scratch + safety
SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/vt-validate.XXXXXX")" || { echo "validate.sh: cannot create scratch dir" >&2; exit 1; }
chmod 700 "$SCRATCH"
mkdir -p "$SCRATCH/logs" "$SCRATCH/res" "$SCRATCH/tmp" "$SCRATCH/home"
export TMPDIR="$SCRATCH/tmp"           # every mktemp our children make lands in OUR tree
export VT_VALIDATE_RUN="$SCRATCH"      # environ marker for the leftover-process sweep
export PYTHONDONTWRITEBYTECODE=1       # validate: never write __pycache__ into the checkout
export HF_HUB_OFFLINE=1                # no model download, ever
export TOKENIZERS_PARALLELISM=false
REAL_XDG="${XDG_RUNTIME_DIR:-}"
mkdir -p "$SCRATCH/rt" && export XDG_RUNTIME_DIR="$SCRATCH/rt"   # hermetic default: no test can reach the live daemon's socket/state (6.10 restores the real one)
GIT_BEFORE="$(git status --porcelain 2>/dev/null | grep -vE ' (validate\.sh|validation_report\.md|validation_result\.json)$')"

sweep_children() {  # TERM (then KILL) every process whose environ carries OUR marker, except us
  local me=$$ envf pid hit=""
  for envf in /proc/[0-9]*/environ; do
    pid="${envf#/proc/}"; pid="${pid%/environ}"
    [ "$pid" = "$me" ] && continue
    grep -qz '^State:[[:space:]]*Z' "/proc/$pid/status" 2>/dev/null && continue   # a zombie is already dead
    if tr '\0' '\n' 2>/dev/null < "$envf" | grep -qx "VT_VALIDATE_RUN=$SCRATCH"; then hit="$hit $pid"; fi
  done
  [ -z "$hit" ] && return 0
  SWEEP_KILLED="$SWEEP_KILLED$hit"
  kill -TERM $hit 2>/dev/null
  local i; for i in 1 2 3 4 5 6 7 8 9 10; do sleep 0.2; kill -0 $hit 2>/dev/null || return 0; done
  kill -KILL $hit 2>/dev/null
  return 0
}

cleanup() {
  local rc=$?
  trap - EXIT INT TERM
  if [ -n "${WD_PID:-}" ]; then  # the watchdog's `sleep` first (killing the subshell alone orphans it)
    for c in $(pgrep -P "$WD_PID" 2>/dev/null); do kill "$c" 2>/dev/null; done
    kill "$WD_PID" 2>/dev/null
  fi
  sweep_children
  local removed=0
  if [ -d "$SCRATCH" ]; then rm -rf "$SCRATCH"; [ ! -e "$SCRATCH" ] && removed=1; fi
  [ -n "$SWEEP_KILLED" ] && warn "leftover child processes were swept by pid (pid:command):$(for p in $SWEEP_KILLED; do printf ' %s:%s' "$p" "$(tr '\0' ' ' 2>/dev/null < "/proc/$p/cmdline" | cut -c1-60)"; done)"
  [ "$removed" = 1 ] || warn "scratch tree NOT fully removed: $SCRATCH"
  say ""
  say "================ SUMMARY ================"
  say "  gates passed: $PASS_N   gates FAILED: $FAIL_N   warnings: $WARN_N"
  local i f
  for i in "${!FAILS[@]}"; do say "  FAIL  $((i + 1)). ${FAILS[$i]}"; done 2>/dev/null
  for i in "${!WARNS[@]}"; do say "  WARN  $((i + 1)). ${WARNS[$i]}"; done 2>/dev/null
  say "  elapsed: ${DURATIONS[*]:-}s total=${SECONDS}s"
  if [ "$FAIL_N" -eq 0 ]; then say "VERDICT: PASS"; else say "VERDICT: FAIL ($FAIL_N gate(s))"; fi
  [ "$rc" -eq 0 ] && [ "$FAIL_N" -gt 0 ] && rc=1
  exit "$rc"
}
trap cleanup EXIT
trap 'echo "validate.sh: interrupted" >&2; exit 130' INT TERM

( sleep "$MAX_SECONDS" 2>/dev/null; echo "validate.sh: GLOBAL WATCHDOG fired after ${MAX_SECONDS}s" >&2; kill -TERM $$ 2>/dev/null ) &
WD_PID=$!

# bexec <logfile> <cmd...>   combined output bounded to $PER_LOG_CAP WHILE written (tee keeps
# draining after head exits, so the command under test never sees SIGPIPE). Returns cmd's rc.
bexec() {
  local log="$1"; shift
  "$@" 2>&1 </dev/null | tee /dev/null 2>/dev/null | head -c "$PER_LOG_CAP" > "$log"
  return "${PIPESTATUS[0]}"
}
# run <label> <inner-timeout-seconds> <cmd...>  -> RC, RC_SECONDS, $SCRATCH/logs/<label>.log
bexecin() {  # same bound, stdin PRESERVED (heredoc-fed python)
  local log="$1"; shift
  "$@" 2>&1 | tee /dev/null 2>/dev/null | head -c "$PER_LOG_CAP" > "$log"
  return "${PIPESTATUS[0]}"
}
run() {
  local label="$1" tmo="$2"; shift 2
  local t0=$SECONDS
  bexec "$SCRATCH/logs/$label.log" timeout --kill-after=15 "$tmo" "$@" </dev/null
  RC=$?; RC_SECONDS=$((SECONDS - t0))
}
show_log() {  # <label> [lines]
  [ -f "$SCRATCH/logs/$1.log" ] || return 0
  tail -n "${2:-25}" "$SCRATCH/logs/$1.log" | cut -c1-230 | sed 's/^/      | /'
}
gate_run() {  # <label> <timeout> <cmd...> : PASS on rc 0, FAIL otherwise (log tail shown)
  run "$@"
  if [ "$RC" -eq 0 ]; then ok "$1 (rc=0, ${RC_SECONDS}s)"; else bad "$1 (rc=$RC, ${RC_SECONDS}s)"; show_log "$1"; fi
}
log_truncated() { [ -f "$SCRATCH/logs/$1.log" ] && [ "$(wc -c < "$SCRATCH/logs/$1.log")" -ge "$PER_LOG_CAP" ]; }

# Find the pid of a direct child of $1 whose executable basename is $2 (no name-pattern kill).
child_pid() { local p; for p in $(pgrep -P "$1" 2>/dev/null); do [ "$(readlink -f "/proc/$p/exe" 2>/dev/null | sed 's#.*/##')" = "$2" ] && echo "$p"; done; }

say "validate.sh: repo=$REPO"
say "  phases: $PHASES  heavy=$HEAVY  jobs=$JOBS  watchdog=${MAX_SECONDS}s  scratch=$SCRATCH"

# ============================================================================ PHASE 0
if want 0; then hdr 0; T0=$SECONDS
  [ -x "$PY" ] || { bad ".venv/bin/python is missing (run: uv sync)"; }
  [ -x "$VOICECTL" ] || { bad ".venv/bin/voicectl console script is missing (run: uv sync)"; }
  if [ -x "$PY" ]; then
    if bexec "$SCRATCH/logs/pyver.log" "$PY" -c 'import sys; assert sys.version_info[:2] == (3,12), sys.version; print(sys.version.split()[0])'; then
      ok "interpreter: .venv Python $(tail -n1 "$SCRATCH/logs/pyver.log") (pyproject: >=3.12,<3.13)"
    else bad ".venv Python is not 3.12"; fi
    if bexec "$SCRATCH/logs/pytest.log" "$PY" -c 'import pytest, evdev; print(pytest.__version__)'; then
      ok "pytest $(tail -n1 "$SCRATCH/logs/pytest.log") + evdev importable in .venv"
    else bad "pytest/evdev not importable in .venv"; fi
  fi
  # CI pins live in the workflow file — compare, but a local mismatch is a WARN (CI's own gate fails there)
  WF=".github/workflows/native-editor-hermetic.yml"
  if [ -f "$WF" ]; then
    pin() { grep -oE "$1: *\"[^\"]+\"" "$WF" | head -n1 | sed -E 's/.*"([^"]+)"/\1/'; }
    NODE_PIN="$(pin NODE_VERSION)"; NVIM_PIN="$(pin NVIM_VERSION)"
    if command -v node >/dev/null 2>&1; then
      v="$(node --version)"; [ "v$NODE_PIN" = "$v" ] && ok "node $v == CI pin" || warn "node $v != CI pin v$NODE_PIN (adapter results are not the CI's exact toolchain)"
    else bad "node is not installed (integrations/pi cannot be type-checked or tested)"; fi
    if command -v nvim >/dev/null 2>&1; then
      v="$(nvim --version | head -n1 | awk '{print $2}')"; [ "v$NVIM_PIN" = "$v" ] && ok "nvim $v == CI pin" || warn "nvim $v != CI pin v$NVIM_PIN"
    else bad "nvim is not installed (the Neovim adapter cannot be qualified)"; fi
  fi
  UV="$(command -v uv 2>/dev/null || true)"
  if [ -n "$UV" ]; then
    if run uv-lock 120 "$UV" lock --check --offline; then ok "uv.lock is in sync with pyproject.toml"; else warn "uv lock --check did not pass (rc=$RC)"; show_log uv-lock 6; fi
  else info "uv not on PATH: lockfile sync not checked"; fi
  # Python syntax via ast.parse (no .pyc written) over the product, its tests and the adapters
  if bexecin "$SCRATCH/logs/ast.log" "$PY" - <<'PYEOF'
import ast, pathlib, sys
roots = ["voice_typing", "tests", "integrations/pi", "integrations/neovim"]
bad = 0; n = 0
for r in roots:
    for p in pathlib.Path(r).rglob("*.py"):
        if "node_modules" in p.parts: continue
        n += 1
        try: ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        except SyntaxError as e: bad += 1; print(f"SYNTAX {p}:{e.lineno}: {e.msg}")
        except Exception as e: bad += 1; print(f"READ   {p}: {type(e).__name__}: {e}")
print(f"parsed={n} bad={bad}"); sys.exit(1 if bad else 0)
PYEOF
  then ok "python syntax: $(tail -n1 "$SCRATCH/logs/ast.log")"; else bad "python syntax errors:"; show_log ast 15; fi
  # Shell syntax with the interpreter named by each shebang
  sh_bad=0; sh_n=0
  while IFS= read -r f; do
    sh_n=$((sh_n + 1))
    case "$(head -n1 "$f")" in *bash*) timeout 20 bash -n "$f" 2>"$SCRATCH/logs/sh.err" ;; *) timeout 20 sh -n "$f" 2>"$SCRATCH/logs/sh.err" ;; esac
    if [ $? -ne 0 ]; then sh_bad=$((sh_bad + 1)); bad "shell syntax: $f: $(head -n1 "$SCRATCH/logs/sh.err")"; fi
  done < <(git ls-files '*.sh' 'voice_typing/status.sh')
  [ "$sh_bad" -eq 0 ] && ok "shell syntax: $sh_n scripts parse (bash -n / sh -n)"
  info "repo state before: $(printf '%s' "$GIT_BEFORE" | grep -c . || true) modified/untracked path(s) (excluding the 3 report files)"
  DURATIONS+=("0:$((SECONDS - T0))")
fi

# ============================================================================ PHASE 1
if want 1; then hdr 1; T0=$SECONDS
  if command -v ruff >/dev/null 2>&1; then
    RUFF="$(command -v ruff)"
    if bexec "$SCRATCH/logs/ruff-critical.log" "$RUFF" check --isolated --no-cache --select E9,F63,F7,F82 \
          voice_typing tests integrations/pi integrations/neovim --exclude node_modules; then
      ok "ruff critical (E9,F63,F7,F82: syntax + undefined names) over voice_typing/ tests/ adapters — clean"
    else bad "ruff critical findings (undefined name / syntax):"; show_log ruff-critical 20; fi
    "$RUFF" check --isolated --no-cache --select F --statistics --output-format concise \
          voice_typing tests integrations/pi integrations/neovim --exclude node_modules > "$SCRATCH/logs/ruff-advisory.log" 2>&1
    if grep -qE '^[^ ]' "$SCRATCH/logs/ruff-advisory.log" 2>/dev/null && [ -s "$SCRATCH/logs/ruff-advisory.log" ] && ! grep -q 'All checks passed' "$SCRATCH/logs/ruff-advisory.log"; then
      warn "ruff advisory (project default rules are not a gate): $(tr '\n' ';' < "$SCRATCH/logs/ruff-advisory.log" | cut -c1-220)"
    else ok "ruff default F rules: no other findings"; fi
  else warn "ruff is not installed: the lint gate could not run"; fi
  if command -v shellcheck >/dev/null 2>&1; then
    mapfile -t SH_FILES < <(git ls-files '*.sh' 'voice_typing/status.sh')
    if bexec "$SCRATCH/logs/shellcheck.log" shellcheck -S error "${SH_FILES[@]}"; then
      ok "ShellCheck -S error over ${#SH_FILES[@]} shell scripts — clean"
    else bad "ShellCheck errors:"; show_log shellcheck 20; fi
    bexec "$SCRATCH/logs/shellcheck-warn.log" shellcheck -S warning "${SH_FILES[@]}" || true
    n="$(grep -c '^In ' "$SCRATCH/logs/shellcheck-warn.log" 2>/dev/null || echo 0)"
    [ "$n" -gt 0 ] && warn "ShellCheck advisory: $n warning-level finding(s) (see shellcheck -S warning)" || ok "ShellCheck -S warning: clean"
  else info "shellcheck is not installed: shell lint skipped (bash -n/sh -n ran in phase 0)"; fi
  if git grep -nE '^(<<<<<<<|>>>>>>>) ' -- ':!node_modules' > "$SCRATCH/logs/conflict.log" 2>&1; then
    bad "merge-conflict markers in tracked files:"; show_log conflict 10
  else ok "no merge-conflict markers in tracked files"; fi
  DURATIONS+=("1:$((SECONDS - T0))")
fi

# ============================================================================ PHASE 2
if want 2; then hdr 2; T0=$SECONDS
  if [ -x integrations/pi/node_modules/.bin/tsc ]; then
    if run tsc 240 npm --prefix integrations/pi run typecheck; then
      ok "integrations/pi: npm run typecheck (tsc --noEmit) — clean (${RC_SECONDS}s)"
    else bad "integrations/pi: tsc --noEmit reported errors (rc=$RC)"; show_log tsc 25; fi
  else bad "integrations/pi/node_modules/typescript is missing — run `npm install` there (type check impossible)"; fi
  if git ls-files --error-unmatch mypy.ini pyrightconfig.json >/dev/null 2>&1 || grep -qE '^\[tool\.(mypy|pyright)' pyproject.toml 2>/dev/null; then
    warn "a Python type-checker config exists but this script has no runner for it"
  else info "Python type checking: not configured in this repo (no my.ini/pyright/[tool.mypy]) — nothing to run"; fi
  DURATIONS+=("2:$((SECONDS - T0))")
fi

# ============================================================================ PHASE 3
if want 3; then hdr 3; T0=$SECONDS
  STYLE_CFG=0
  for f in .editorconfig .prettierrc .prettierrc.json prettier.config.js prettier.config.mjs integrations/pi/.prettierrc \
           .eslintrc .eslintrc.json .eslintrc.cjs integrations/pi/eslint.config.js integrations/pi/eslint.config.mjs \
           ruff.toml .ruff.toml integrations/neovim/stylua.toml integrations/neovim/.stylua.toml \
           integrations/neovim/.luacheckrc integrations/neovim/selene.toml; do
    [ -e "$f" ] && { STYLE_CFG=1; warn "style config $f exists but this script has no runner for it"; }
  done
  grep -qE '^\[tool\.(ruff\.format|black|isort)' pyproject.toml 2>/dev/null && STYLE_CFG=1
  [ "$STYLE_CFG" -eq 0 ] && info "style: no formatter/linter config exists in the repo (no prettier/eslint/editorconfig/black/ruff-format/stylua) — not a gate"
  # Advisory hygiene that needs no config: tabs-vs-spaces noise is style; conflict markers are phase 1.
  n="$(git grep -nIE '[[:blank:]]+$' -- 'voice_typing/*.py' 'tests/*.py' 'integrations/pi/*.ts' 'integrations/neovim/lua/*.lua' 2>/dev/null | grep -vE '^\S+:[0-9]+:\s*(#|//|--)' | wc -l | tr -d '[:space:]')"; n=${n:-0}
  if [ "$n" -gt 300 ]; then warn "trailing whitespace on $n source lines (advisory; no formatter is configured)"; else ok "trailing whitespace: $n source lines (advisory threshold 300)"; fi
  DURATIONS+=("3:$((SECONDS - T0))")
fi

# ============================================================================ PHASE 4
pytest_file() {  # <file> <timeout> <suffix> -> $SCRATCH/res/<base><suffix>.txt  (line 1: "RC=<n> T=<s>")
  local f="$1" tmo="$2" sfx="${3:-}" base t0 rc
  base="$(basename "$f" .py)"; t0=$SECONDS
  bexec "$SCRATCH/res/$base$sfx.raw" timeout --kill-after=15 "$tmo" "$PY" -m pytest "$f" -q -p no:cacheprovider -rf --tb=short
  rc=$?
  { printf 'RC=%s T=%s\n' "$rc" "$((SECONDS - t0))"; cat "$SCRATCH/res/$base$sfx.raw"; } > "$SCRATCH/res/$base$sfx.txt"
  rm -f "$SCRATCH/res/$base$sfx.raw"
  UNIT_OUT="$SCRATCH/res/$base$sfx.txt"; UNIT_RC="$rc"
}
summary_of() {  # <resfile> -> sets S_PASS S_FAIL S_ERR S_SKIP S_TOTAL (empty when unavailable)
  local last; last="$(grep -E '([0-9]+ (passed|failed|error|errors|skipped|xfailed|xpassed|no tests ran))' "$1" | tail -n1)"
  S_PASS="$(grep -oE '[0-9]+ passed' <<<"$last" | awk '{print $1}')"; S_PASS=${S_PASS:-0}
  S_FAIL="$(grep -oE '[0-9]+ (failed|failures)' <<<"$last" | awk '{print $1}')"; S_FAIL=${S_FAIL:-0}
  S_ERR="$(grep -oE '[0-9]+ errors?' <<<"$last" | awk '{print $1}')"; S_ERR=${S_ERR:-0}
  S_SKIP="$(grep -oE '[0-9]+ skipped' <<<"$last" | awk '{print $1}')"; S_SKIP=${S_SKIP:-0}
  S_TOTAL=$((S_PASS + S_FAIL + S_ERR + S_SKIP)); S_LAST="$last"
}
if want 4; then hdr 4; T0=$SECONDS
  say "  one file per call under GNU timeout, never bare pytest; ${JOBS} files in parallel; a failure is re-run once sequentially"
  HERMETIC=()
  for f in tests/test_*.py; do
    case "$(basename "$f")" in
      test_feed_audio.py|test_streaming.py) continue ;; esac   # real-CUDA suites: opt-in phase 7 only
    HERMETIC+=("$f")
  done
  for f in "${HERMETIC[@]}"; do
    while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n 2>/dev/null; done
    tmo=300; [ "$(basename "$f")" = "test_daemon.py" ] && tmo=500
    ( pytest_file "$f" "$tmo" ) &
  done
  wait
  U_FILES=0; U_PASS=0; U_FAIL=0; U_SKIP=0; U_ERR=0; FLAKES=(); U_FAILED_FILES=()
  for f in "${HERMETIC[@]}"; do
    base="$(basename "$f" .py)"; tmo=300; [ "$base" = "test_daemon" ] && tmo=500
    [ -f "$SCRATCH/res/$base.txt" ] || { bad "$f: no result (runner crashed)"; U_FAILED_FILES+=("$f"); continue; }
    summary_of "$SCRATCH/res/$base.txt"
    rc="$(head -n1 "$SCRATCH/res/$base.txt" | sed -E 's/^RC=([0-9]+).*/\1/')"
    if [ "$rc" -ne 0 ] || [ "$S_FAIL" -gt 0 ] || [ "$S_ERR" -gt 0 ]; then
      say "  .. $f failed under the parallel load (rc=$rc ${S_LAST:-no summary}) — re-running alone"
      pytest_file "$f" "$tmo" ".seq"
      summary_of "$SCRATCH/res/$base.seq.txt"
      rc="$(head -n1 "$SCRATCH/res/$base.seq.txt" | sed -E 's/^RC=([0-9]+).*/\1/')"
      if [ "$rc" -eq 0 ] && [ "$S_FAIL" -eq 0 ] && [ "$S_ERR" -eq 0 ]; then FLAKES+=("$f")
      else U_FAILED_FILES+=("$f"); fi
    fi
    U_FILES=$((U_FILES + 1)); U_PASS=$((U_PASS + S_PASS)); U_FAIL=$((U_FAIL + S_FAIL)); U_SKIP=$((U_SKIP + S_SKIP)); U_ERR=$((U_ERR + S_ERR))
    if [ "$rc" -eq 0 ] && [ "$S_FAIL" -eq 0 ] && [ "$S_ERR" -eq 0 ] && [ "$S_TOTAL" -gt 0 ]; then
      if [ "$S_SKIP" -gt 0 ]; then info "$f: $S_PASS passed, $S_SKIP skipped"; else ok "$f: $S_PASS passed"; fi
    elif [ "$S_TOTAL" -eq 0 ] && [ "$rc" -eq 0 ]; then warn "$f: rc=0 but no test summary parsed"
    else
      bad "$f: rc=$rc — ${S_LAST:-no summary}"
      names="$(grep -E '^(FAILED|ERROR) ' "$SCRATCH/res/$base.seq.txt" "$SCRATCH/res/$base.txt" 2>/dev/null | sed -E 's/^[^:]*:,(FAILED|ERROR) /\1 /; s/ - .*//' | sort -u | head -n 12)"
      [ -n "$names" ] && printf '%s\n' "$names" | cut -c1-200 | sed 's/^/        /'
    fi
  done
  say "  --- unit totals: $U_FILES files, $U_PASS passed, $U_FAIL failed, $U_ERR errors, $U_SKIP skipped"
  [ "${#U_FAILED_FILES[@]}" -eq 0 ] && ok "hermetic pytest: every file passed sequentially-clean (${U_FAILED_FILES[*]:-})" || bad "hermetic pytest: ${#U_FAILED_FILES[@]} file(s) failing: ${U_FAILED_FILES[*]:-}"
  [ "${#FLAKES[@]}" -gt 0 ] && warn "passed only on the sequential re-run (possible timing flake under -P$JOBS): ${FLAKES[*]:-}"
  DURATIONS+=("4:$((SECONDS - T0))")
fi

# ============================================================================ PHASE 5
if want 5; then hdr 5; T0=$SECONDS
  leg() {  # <label> <selector> <env assignments...>
    local label="$1" sel="$2"; shift 2
    run "$label" 300 env "$@" "$PY" -m pytest tests/test_native_editor_journeys.py -q -p no:cacheprovider "$sel" -rf --tb=short
    summary_of "$SCRATCH/logs/$label.log"
    if [ "$RC" -eq 0 ] && [ "$S_FAIL" -eq 0 ] && [ "$S_PASS" -ge 1 ] && [ "$S_SKIP" -eq 0 ]; then ok "$label: $S_PASS passed, 0 skipped (${RC_SECONDS}s)"
    else bad "$label: rc=$RC — ${S_LAST:-no summary} (a SKIP is a FAIL: the tool is missing or mismatched)"; show_log "$label" 15; fi
  }
  run ci-leg1-raw-tokenizer 300 "$PY" -m pytest tests/test_prompt_engine.py -q -p no:cacheprovider -k raw_hf -rf --tb=short
  summary_of "$SCRATCH/logs/ci-leg1-raw-tokenizer.log"
  if [ "$RC" -eq 0 ] && [ "$S_FAIL" -eq 0 ] && [ "$S_PASS" -ge 3 ] && [ "$S_SKIP" -eq 0 ]; then ok "CI leg 1: raw HF tokenizer regression — $S_PASS passed (${RC_SECONDS}s)"; else bad "CI leg 1 (raw_hf): rc=$RC — ${S_LAST:-no summary}"; show_log ci-leg1-raw-tokenizer 15; fi
  leg ci-leg2-neovim-pty "-k neovim" VT_NVIM_PTY=1
  leg ci-leg3-pi-net-client "-k pi_net_client" VT_PI_NET=1
  if [ -x integrations/pi/node_modules/.bin/tsc ]; then
    if run npm-test 300 npm --prefix integrations/pi test; then
      tp="$(grep -oE '^(#|ℹ) pass [0-9]+' "$SCRATCH/logs/npm-test.log" | awk '{print $3}')"; tf="$(grep -oE '^(#|ℹ) fail [0-9]+' "$SCRATCH/logs/npm-test.log" | awk '{print $3}')"; ts="$(grep -oE '^(#|ℹ) skipped [0-9]+' "$SCRATCH/logs/npm-test.log" | awk '{print $3}')"
      if [ "${tf:-1}" -eq 0 ] && [ "${tp:-0}" -gt 0 ]; then ok "integrations/pi: npm test — ${tp} pass, ${tf} fail, ${ts:-0} skipped (env-gated T10c)"; else bad "integrations/pi: npm test — pass=${tp:-?} fail=${tf:-?}"; fi
    else bad "integrations/pi: npm test runner failed (rc=$RC)"; show_log npm-test 30; fi
    if run pi-install-smoke 180 bash integrations/pi/test/install_smoke.sh; then ok "integrations/pi: hermetic install/uninstall smoke — rc=0 (${RC_SECONDS}s)"; else bad "integrations/pi: install smoke failed (rc=$RC)"; show_log pi-install-smoke 20; fi
  else bad "integrations/pi: node_modules missing — npm test and install smoke not run"; fi
  if run neovim-run-sh 200 sh integrations/neovim/tests/run.sh; then
    grep -q 'run.sh: ALL GREEN' "$SCRATCH/logs/neovim-run-sh.log" && ok "integrations/neovim: tests/run.sh levels 1-3 — ALL GREEN (${RC_SECONDS}s)" || { bad "integrations/neovim: run.sh rc=0 without ALL GREEN"; show_log neovim-run-sh 15; }
  else bad "integrations/neovim: tests/run.sh failed (rc=$RC)"; show_log neovim-run-sh 25; fi
  [ -S integrations/neovim/tests/.pipe_test.sock ] && warn "stray socket left behind: integrations/neovim/tests/.pipe_test.sock" || ok "no stray test socket under integrations/neovim/tests"
  DURATIONS+=("5:$((SECONDS - T0))")
fi

# ============================================================================ PHASE 6
if want 6; then
# ---- 6.1 CLI without a daemon -------------------------------------------------------------
hdr "6.1 CLI vs. no daemon"; T0=$SECONDS
NOD="$SCRATCH/nodemon"; mkdir -p "$NOD"
for c in status toggle start start-block start-stream toggle-block toggle-stream stop cancel session recover hotkey; do
  t0=$SECONDS
  bexec "$SCRATCH/logs/nodemon-$c.log" env XDG_RUNTIME_DIR="$NOD" PATH="/nonexistent" "$TIMEOUT_BIN" 30 "$VOICECTL" "$c" </dev/null; rc=$?
  if [ "$rc" -eq 2 ] && [ $((SECONDS - t0)) -lt 10 ]; then ok "no daemon: voicectl $c -> exit 2 in <$((SECONDS - t0 + 1))s"; else bad "no daemon: voicectl $c -> rc=$rc (expected 2)"; show_log "nodemon-$c" 5; fi
done
t0=$SECONDS; bexec "$SCRATCH/logs/nodemon-copy.log" env XDG_RUNTIME_DIR="$NOD" timeout 30 "$VOICECTL" session --copy </dev/null; rc=$?
[ "$rc" -eq 2 ] && ok "no daemon: voicectl session --copy -> exit 2 (clipboard never touched)" || bad "no daemon: session --copy rc=$rc (expected 2)"
t0=$SECONDS; bexec "$SCRATCH/logs/nodemon-unset.log" env -u XDG_RUNTIME_DIR timeout 30 "$VOICECTL" status </dev/null; rc=$?
if [ "$rc" -eq 2 ] && grep -q 'XDG_RUNTIME_DIR' "$SCRATCH/logs/nodemon-unset.log"; then ok "XDG_RUNTIME_DIR unset -> exit 2 with a message naming it"; else bad "XDG_RUNTIME_DIR unset: rc=$rc"; show_log nodemon-unset 5; fi
for args in "bogus" "recover --copy" "status --bogus-flag"; do
  bexec "$SCRATCH/logs/usage.log" env XDG_RUNTIME_DIR="$NOD" timeout 30 "$VOICECTL" $args </dev/null; rc=$?
  if [ "$rc" -ne 0 ] && [ "$rc" -ne 124 ] && [ "$rc" -ne 127 ]; then ok "usage error: voicectl $args -> rc=$rc: $(tail -n1 "$SCRATCH/logs/usage.log" | cut -c1-110)"; else bad "usage error: voicectl $args -> rc=$rc (expected non-zero, non-timeout)"; fi
done
bexec "$SCRATCH/logs/vocab.log" env XDG_RUNTIME_DIR="$NOD" timeout 30 "$VOICECTL" start --vocab linux </dev/null; rc=$?
info "OBS: PRD §4.11 'voicectl start --vocab <profile>' -> rc=$rc: $(tail -n1 "$SCRATCH/logs/vocab.log" | cut -c1-120)  (judged in 6.6)"
DURATIONS+=("6.1:$((SECONDS - T0))")

# ---- 6.2 a wedged daemon must not hang voicectl (PRD Rev 3: bounded socket timeout) ------
hdr "6.2 wedged daemon"; T0=$SECONDS
WED="$SCRATCH/wedge"; mkdir -p "$WED/voice-typing"
"$PY" - "$WED/voice-typing/control.sock" <<'PYEOF' > "$SCRATCH/logs/wedge-srv.log" 2>&1 &
import os, socket, sys, time
p = sys.argv[1]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.bind(p); s.listen(8)
end = time.monotonic() + 60            # self-terminates: a server that ACCEPTS, reads, and then
while time.monotonic() < end:             # HOLDS the connection open without ever replying
    s.settimeout(1.0)
    try:
        c, _ = s.accept()
    except socket.timeout:
        continue
    c.settimeout(0.2); hold = min(end, time.monotonic() + 30)
    try:
        while time.monotonic() < hold:     # a true wedge: no reply, no close, until the client gives up
            try:
                if not c.recv(65536): break
            except socket.timeout: pass
    except OSError: pass
    c.close()
PYEOF
WEDGE_SRV=$!
for _ in $(seq 1 50); do [ -S "$WED/voice-typing/control.sock" ] && break; sleep 0.1; done
[ -S "$WED/voice-typing/control.sock" ] && info "wedged peer listening (accepts, never replies)" || bad "wedged test peer never bound its socket"
t0=$SECONDS
bexec "$SCRATCH/logs/wedged-status.log" env XDG_RUNTIME_DIR="$WED" VOICECTL_TIMEOUT=2 timeout 40 "$VOICECTL" status </dev/null; rc=$?; el=$((SECONDS - t0))
if [ "$rc" -ne 0 ] && [ "$rc" -ne 124 ] && [ "$el" -le 8 ]; then ok "wedged daemon: voicectl status gave up by itself in ~${el}s (rc=$rc) — no hang"
else bad "wedged daemon: voicectl status rc=$rc after ${el}s (VOICECTL_TIMEOUT=2 ignored)"; fi
t0=$SECONDS
bexec "$SCRATCH/logs/wedged-toggle.log" env XDG_RUNTIME_DIR="$WED" timeout 40 "$VOICECTL" toggle </dev/null; rc=$?; el=$((SECONDS - t0))
if [ "$rc" -ne 0 ] && [ "$rc" -ne 124 ] && [ "$el" -le 20 ]; then ok "wedged daemon: voicectl toggle bounded by the default VOICECTL_TIMEOUT (~${el}s, rc=$rc)"
else bad "wedged daemon: voicectl toggle rc=$rc after ${el}s"; fi
kill "$WEDGE_SRV" 2>/dev/null; wait "$WEDGE_SRV" 2>/dev/null
DURATIONS+=("6.2:$((SECONDS - T0))")

# ---- 6.3 the production stack, driven ONLY through the real voicectl binary ---------------
hdr "6.3 production-stack journeys (private daemon, real voicectl)"
cat > "$SCRATCH/vt_journey.py" <<'PYEOF'
"""vt-validate journey driver — the PRODUCTION stack, driven like a user.

REAL:  VoiceTypingDaemon.run() loop + ControlServer + Feedback (atomic state.json) on a PRIVATE
       $XDG_RUNTIME_DIR, torn down in daemon.main()'s order; the installed `.venv/bin/voicectl`
       console script (voice_typing.ctl:main) as REAL subprocesses; raw JSON-lines frames as the
       v1 native editor owner.
FAKED: recorder host (tests' HarnessHost; text() parks like the real recorder), typing backend
       (RECORDING — never wtype/ydotool), desktop toasts (Feedback._notify patched), the
       notify-send sink, mic probe, key listener, media ducking (off).
       No CUDA, no mic, no keystrokes, no clipboard, no live socket, no systemd.
Exit: 0 iff every check passed.  Every line: "  [PASS|FAIL] <check> — <evidence>".
"""
import contextlib, dataclasses, io, json, os, shutil, socket, subprocess, sys, tempfile, threading, time, uuid

REPO, VOICECTL = sys.argv[1], sys.argv[2]
sys.path[:0] = [os.path.join(REPO, "tests"), REPO]
os.environ.pop("XDG_RUNTIME_DIR", None)  # the private dir below is the ONLY runtime dir
import test_daemon as td  # noqa: E402,F401
import test_native_lifecycle as tnl  # noqa: E402
import test_native_socket as tns  # noqa: E402
import native_editor_harness as neh  # noqa: E402
from conftest import hermetic_cfg  # noqa: E402
from voice_typing import daemon as vtd, feedback as vtf  # noqa: E402
from voice_typing.recorder_host import _CaptureBoundary  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""), flush=True)


def observe(name, detail):
    print(f"  [OBS] {name} — {detail}", flush=True)


class RecBackend:
    """Recording injector: records every call; spawns nothing (never touches a keyboard)."""

    def __init__(self):
        self.calls = []

    def type_text(self, text):
        self.calls.append(("type_text", text))

    def press_backspace(self, n):
        self.calls.append(("press_backspace", n))


class NoopKeys:
    started = False
    device_count = 1

    def start(self):
        return []

    def stop(self):
        pass


TOASTS = []
vtf.Feedback._notify = lambda self, msg: TOASTS.append(msg)  # never hyprctl on the real desktop

rt = tempfile.mkdtemp(prefix="vt-validate-rt-")
os.chmod(rt, 0o700)
os.environ["XDG_RUNTIME_DIR"] = rt
for k in neh._DESKTOP_VARS:
    os.environ.pop(k, None)
os.environ["HOME"] = os.path.join(rt, "home")
os.makedirs(os.environ["HOME"])
sock_path = os.path.join(rt, "voice-typing", "control.sock")
os.makedirs(os.path.dirname(sock_path), 0o700)
state_path = os.path.join(rt, "voice-typing", "state.json")
base = hermetic_cfg(state_file=state_path)  # duck_mode off, private state file
cfg = dataclasses.replace(base, feedback=dataclasses.replace(base.feedback, hypr_notify=True, notify_on_final=True))
backend = RecBackend()


def _main_like_host_factory(*a, **k):
    """HarnessHost, but text() PARKS like the real recorder (returns only after a short idle
    wait or an utterance) — never a hot spin loop."""

    def text(on_final):
        time.sleep(0.25)
        return ""

    h = neh.HarnessHost(*a, **k)
    h.text = text
    return h


d = vtd.VoiceTypingDaemon(
    cfg, vtf.Feedback(cfg.feedback), backend=backend,
    host_factory=_main_like_host_factory, mic_prober=lambda: (True, None),
    key_listener=NoopKeys(),
)
d._native_warning_sink = lambda msg: None  # never notify-send on the real desktop
fc, mt = tnl.FakeClock(), tnl.ManualTimers()  # native lease/ACK deadlines fire only on advance()
d._native_clock, d._native_timers = fc.now, mt
srv = vtd.ControlServer(d, socket_path=sock_path, on_quit=d.shutdown, accept_timeout=0.05)
srv.start()


def _main_like():
    """daemon.main()'s sequence after server.start(): run() BLOCKS until quit/signal, then the
    finally tears down (daemon.shutdown + ControlServer.stop = socket unlink)."""

    try:
        d.run()
    finally:
        d.shutdown()
        srv.stop()


run_thread = threading.Thread(target=_main_like, name="vt-validate-run", daemon=True)
run_thread.start()


def vt(*args, stdin=None, timeout=30, env=None):
    e = dict(os.environ)
    e.update(env or {})
    r = subprocess.run([VOICECTL, *args], input=stdin, capture_output=True, text=True, timeout=timeout, env=e)
    return r.returncode, r.stdout, r.stderr


def one_line(out):
    return " | ".join(l for l in out.splitlines() if l.strip())


def utter(uid):
    """Exactly what the real reader thread reports for a new utterance: the LIVE host generation
    and THIS session's arm generation (a stale identity is rejected — PRD §4.8.1 B)."""
    d._text_in_flight.set()
    h = d._host
    gen, arm = h.generation, h.arm_seq
    h.capture_boundary = _CaptureBoundary(gen, arm, 1, uid)
    h.relay_event = tnl._ev(uid, gen=1, host_gen=gen, arm=arm)


def collect(c, n=8, timeout=5.0):
    """Read frames until EOF (None), an error, or `ended` (+ one more read: EOF proof)."""
    out = []
    for _ in range(n):
        try:
            e = c.recv(timeout=timeout)
        except Exception as ex:  # noqa: BLE001
            out.append({"event": f"<{type(ex).__name__}>"})
            break
        out.append(e)
        if e is None or (isinstance(e, dict) and e.get("event") == "ended"):
            if e is not None:
                try:
                    out.append(c.recv(timeout=2.0))
                except Exception as ex:  # noqa: BLE001
                    out.append({"event": f"<{type(ex).__name__}>"})
            break
    return out


def last_dict(evs):
    return next((e for e in reversed(evs) if isinstance(e, dict)), {})


def typed(calls):
    return "".join(c[1] for c in calls if c[0] == "type_text")


def state():
    return json.load(open(state_path))


try:
    print("== J1 boot: lazy, not listening, not loaded ==")
    rc, out, err = vt("status")
    check("voicectl status exit 0", rc == 0, one_line(out)[:230])
    check("boot: listening off + phase unloaded (lazy boot, ~0 VRAM)", "listening: off" in out and "phase: unloaded" in out)
    st = state()
    check("state.json at boot: listening=false, models_loaded=false, phase=unloaded",
          st.get("listening") is False and st.get("models_loaded") is False and st.get("phase") == "unloaded", str(st)[:170])

    print("== J2 stream session through the real CLI ==")
    rc, out, err = vt("start")
    check("voicectl start -> exit 0, listening on", rc == 0 and "listening: on" in out, one_line(out + err)[:200])
    check("toasts: 'Loading…' then 'Recording'", TOASTS[:2] == ["Loading…", "Recording"], str(TOASTS)[:120])
    n0 = len(backend.calls)
    utter(1)
    d._on_partial("hello wor")
    check("live partial typed as spoken (ZERO backspaces)", backend.calls[n0:] == [("type_text", "hello wor")], str(backend.calls[n0:]))
    rc, out, err = vt("status")
    check("voicectl status shows the live partial", "partial: hello wor" in out, one_line(out)[:200])
    n0 = len(backend.calls)
    d._on_partial("hello world")
    check("extending partial types ONLY the delta 'ld'", backend.calls[n0:] == [("type_text", "ld")], str(backend.calls[n0:]))
    n0 = len(backend.calls)
    d.on_final("hello world")
    tnl._text_returned(d)
    check("commit == tail: NO rewind, NO keystroke (the trailing separator is lazy)", backend.calls[n0:] == [], str(backend.calls[n0:]))
    rc, out, err = vt("status")
    check("status shows the committed final", "last: hello world" in out, one_line(out)[:200])
    check("state.json last_final mirrors the typed final", state().get("last_final") == "hello world")

    print("== J3 revise in place: minimal diff + persistence debounce (real clock) ==")
    n0 = len(backend.calls)
    utter(2)
    d._on_partial("the quick br")
    d._on_partial("the quick brown fox")
    check("pure extension inside an utterance: delta only, no backspaces",
          all(c[0] == "type_text" for c in backend.calls[n0:]) and typed(backend.calls[n0:]) == " the quick brown fox", str(backend.calls[n0:]))
    d.on_final("the quick brown fox")
    tnl._text_returned(d)
    n0 = len(backend.calls)
    utter(7)
    d._on_partial("hello wor")
    n1 = len(backend.calls)
    d._on_partial("hxllo wor")  # diverges at index 1 (common prefix k = 1)
    check("FRESH divergence: extend-only — no rewind while the debounce window is young",
          all(c[0] == "type_text" for c in backend.calls[n1:]), str(backend.calls[n1:]))
    time.sleep(2.4)  # >= the 2.0 s persistence window (code constant _REVISION_DEBOUNCE_S)
    n1 = len(backend.calls)
    d._on_partial("hxllo wor")
    want = [("press_backspace", len("hello wor") - 1), ("type_text", "xllo wor")]
    check("SUSTAINED divergence: rewinds EXACTLY len(tail)-k = 8, then types only the suffix",
          backend.calls[n1:] == want, str(backend.calls[n1:]))
    n0 = len(backend.calls)
    d.on_final("hxllo wor")
    tnl._text_returned(d)
    check("commit == revised tail: no further keystroke", backend.calls[n0:] == [], str(backend.calls[n0:]))

    print("== J4 Backspace-cancel fallback: voicectl cancel ==")
    n0 = len(backend.calls)
    utter(3)
    d._on_partial("scratch that")
    check("the next fragment leads with the lazy separator inside the SAME payload",
          backend.calls[n0:] == [("type_text", " scratch that")], str(backend.calls[n0:]))
    n1 = len(backend.calls)
    rc, out, err = vt("cancel")
    check("voicectl cancel -> exit 0 and STILL listening", rc == 0 and "listening: on" in out, one_line(out + err)[:160])
    check("rewinds EXACTLY len(on-screen payload)-1 = 12 (the physical key deleted 1; separator removed too)",
          backend.calls[n1:] == [("press_backspace", 12)], str(backend.calls[n1:]))
    n1 = len(backend.calls)
    rc, out, err = vt("cancel")
    check("second cancel is a no-op (idempotent)", rc == 0 and backend.calls[n1:] == [], str(backend.calls[n1:]))
    tnl._text_returned(d)
    n0 = len(backend.calls)
    d.on_final("cancelled utterance final")  # the dropped utterance's late final
    tnl._text_returned(d)
    check("the cancelled utterance's final NEVER commits",
          backend.calls[n0:] == [] and "cancelled utterance" not in state().get("last_final", ""), str(backend.calls[n0:]))

    print("== J5 immediate stop (Rev 3): the racing final is dropped ==")
    t0 = time.monotonic()
    rc, out, err = vt("stop")
    dt = time.monotonic() - t0
    check("voicectl stop -> exit 0, listening off, immediate", rc == 0 and "listening: off" in out and dt < 2.0, f"{dt:.2f}s " + one_line(out)[:80])
    check("toasts: '✔ <final>' per commit + 'Recording Stopped' on disarm",
          "✔ hello world" in TOASTS and "Recording Stopped" in TOASTS, str(TOASTS)[-170:])
    n0 = len(backend.calls)
    d._on_partial("after stop partial")
    d.on_final("after stop final")
    tnl._text_returned(d)
    check("partial + final arriving AFTER stop type NOTHING", backend.calls[n0:] == [], str(backend.calls[n0:]))

    print("== J6 session recovery: voicectl session / --copy (hermetic clipboard) ==")
    expect = "hello world the quick brown fox hxllo wor"
    rc, out, err = vt("session")
    check("voicectl session prints the completed session text", rc == 0 and out == expect + "\n", f"rc={rc} out={out!r}")
    shim = os.path.join(rt, "shim")
    os.makedirs(shim)
    clip = os.path.join(shim, "clip.bin")
    with open(os.path.join(shim, "wl-copy"), "w") as f:  # records stdin (<= 1 MiB); never touches a clipboard
        f.write('#!/bin/sh\nhead -c 1048576 > "' + clip + '"\nexit 0\n')
    with open(os.path.join(shim, "wl-paste"), "w") as f:  # echoes it back; adds a newline unless --no-newline
        f.write('#!/bin/sh\ncase " $* " in *" --no-newline "*) cat "' + clip + '";; *) cat "' + clip + '"; echo;; esac\n')
    for n in ("wl-copy", "wl-paste"):
        os.chmod(os.path.join(shim, n), 0o755)
    import voice_typing.ctl as ctl
    ctl._WL_COPY, ctl._WL_PASTE = os.path.join(shim, "wl-copy"), os.path.join(shim, "wl-paste")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        rc = ctl.main(["session", "--copy"])
    staged = open(clip, "rb").read() if os.path.exists(clip) else b""
    check("session --copy stages EXACTLY the session bytes (no added newline), round-trip verified",
          rc == 0 and staged == expect.encode("utf-8"), f"rc={rc} staged={staged!r} out={buf.getvalue()!r}")

    print("== J7 block mode: no partials reach the injector ==")
    rc, out, err = vt("start-block")
    check("voicectl start-block -> listening on", rc == 0 and "listening: on" in out)
    n0 = len(backend.calls)
    utter(4)
    d._on_partial("block part")
    tnl._text_returned(d)
    check("block: a partial types NOTHING", backend.calls[n0:] == [], str(backend.calls[n0:]))
    n0 = len(backend.calls)
    d.on_final("block final")
    tnl._text_returned(d)
    check("block: the accepted final is typed ONCE (+ trailing space)", backend.calls[n0:] == [("type_text", "block final ")], str(backend.calls[n0:]))
    rc, out, err = vt("stop")
    check("voicectl stop after block", rc == 0 and "listening: off" in out)

    print("== J7b text hygiene + hallucination filter + freeze recovery (stream session) ==")
    rc, out, err = vt("start")
    check("fresh stream session armed", rc == 0 and "listening: on" in out)
    n0 = len(backend.calls)
    utter(8)
    d._on_partial("héllo wörld \U0001f600 ok")
    check("Unicode partial typed verbatim in ONE payload (the lazy continuation separator leads it)",
          len(backend.calls[n0:]) == 1 and backend.calls[n0][0] == "type_text" and backend.calls[n0][1].strip() == "héllo wörld \U0001f600 ok", str(backend.calls[n0:]))
    d.on_final("héllo wörld \U0001f600 ok")
    tnl._text_returned(d)
    n0 = len(backend.calls)
    utter(9)
    d._on_partial("good\nbreak here")  # a decoder partial that embeds a newline
    payload = typed(backend.calls[n0:])
    check("a NEWLINE inside a live partial is NEVER typed (would press Enter in the focused window)",
          "\n" not in payload and "\r" not in payload and "\t" not in payload, repr(backend.calls[n0:]))
    d.on_final("good break here")
    tnl._text_returned(d)
    n0 = len(backend.calls)
    utter(10)
    d.on_final("line one\nline two\n\ttabbed\n")
    tnl._text_returned(d)
    payload = typed(backend.calls[n0:])
    check("final with newlines/tabs: collapsed to spaces, no Enter/Tab keystroke",
          payload.strip() == "line one line two tabbed", repr(backend.calls[n0:]))
    for bad in ("Thank you.", "bye.", "I"):
        n0 = len(backend.calls)
        utter(11)
        d.on_final(bad)
        tnl._text_returned(d)
        check(f"filter drops final {bad!r} (blocklist / min_chars)", backend.calls[n0:] == [], repr(backend.calls[n0:]))
    check("the user is told: 'filtered hallucination — not typed; keep dictating'", any("not typed" in t for t in TOASTS), str(TOASTS)[-160:])
    n0 = len(backend.calls)
    utter(12)
    d._on_partial("yes indeed")
    check("typing RESUMES at the first non-echo partial after the freeze", typed(backend.calls[n0:]).strip() == "yes indeed", repr(backend.calls[n0:]))
    n0 = len(backend.calls)
    d.on_final("yes indeed.")
    tnl._text_returned(d)
    check("its final commits with no whole-tail rewind", all(c[0] == "type_text" for c in backend.calls[n0:]) and "yes indeed" in state().get("last_final", ""), repr(backend.calls[n0:]))
    utter(13)
    d.on_final("bye.")  # rejected -> session freeze
    tnl._text_returned(d)
    n0 = len(backend.calls)
    toasts0 = len(TOASTS)
    utter(14)
    d.on_final("quiet words")  # accepted, but NO partial preceded it
    tnl._text_returned(d)
    observe("after a rejected final, an ACCEPTED final with no preceding partial",
            f"typed={backend.calls[n0:]!r} state.last_final={state().get('last_final')!r} new_toasts={TOASTS[toasts0:]!r}")
    rc, out, err = vt("stop")
    check("stop after the hygiene session", rc == 0 and "listening: off" in out)

    print("== J7c clean session start keeps sentence case; mid-sentence join is guarded ==")
    rc, out, err = vt("start")
    n0 = len(backend.calls)
    utter(15)
    d.on_final("and that is all")
    tnl._text_returned(d)
    check("after re-arm the stream types again (freeze cleared by the fresh arm)", typed(backend.calls[n0:]).strip() == "and that is all", repr(backend.calls[n0:]))
    vt("stop")
    rc, out, err = vt("start")
    check("clean re-arm", rc == 0 and "listening: on" in out)
    n0 = len(backend.calls)
    utter(16)
    d.on_final("First words")
    tnl._text_returned(d)
    check("session start: the first word's CAPITAL is preserved", typed(backend.calls[n0:]) == "First words ", repr(backend.calls[n0:]))
    n0 = len(backend.calls)
    utter(17)
    d.on_final("The cat sat.")
    tnl._text_returned(d)
    check("mid-sentence join: first word lower-cased + one spurious trailing period stripped",
          typed(backend.calls[n0:]) == "the cat sat ", repr(backend.calls[n0:]))
    rc, out, err = vt("stop")
    check("stop after casing session", rc == 0 and "listening: off" in out)

    print("== J7d concurrent CLI clients while streaming ==")
    vt("start")
    procs = [subprocess.Popen([VOICECTL, "status"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(12)]
    outs = [p.communicate(timeout=30) for p in procs]
    check("12 concurrent `voicectl status` all succeed while armed",
          all(p.returncode == 0 and "listening: on" in o for p, (o, _) in zip(procs, outs)), str([p.returncode for p in procs]))
    n0 = len(backend.calls)
    utter(18)
    d._on_partial("concurrent")
    check("streaming is unaffected by the burst (exactly one delta payload)",
          len(backend.calls[n0:]) == 1 and typed(backend.calls[n0:]).strip() == "concurrent", repr(backend.calls[n0:]))
    d.on_final("concurrent")
    tnl._text_returned(d)
    vt("stop")

    print("== J8 control protocol robustness ==")
    c = tns.Client(sock_path)
    c.send({"cmd": "bogus"})
    r = c.recv(timeout=5)
    check("unknown cmd -> {ok:false, error}", isinstance(r, dict) and r.get("ok") is False and "error" in r, str(r)[:110])
    c.close()
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(5)
    s.connect(sock_path)
    s.sendall(b'{"cmd":"status","pad":"' + b"x" * (32 * 1024 + 64) + b'"}\n')
    try:
        data = s.recv(4096)
    except OSError as ex:
        data = repr(ex).encode()
    s.close()
    check("oversized (> 32 KiB) frame rejected without unbounded buffering", b"too large" in data.lower() or data == b"", data[:110])
    rc, out, err = vt("status")
    check("the server keeps serving after the bad frames", rc == 0)
    c = tns.Client(sock_path)
    c.send({"cmd": "editor-start", "version": 1, "id": "not-a-uuid", "context": ""})
    r = c.recv(timeout=5)
    check("editor-start with a non-UUIDv4 id -> error code, no arm",
          isinstance(r, dict) and r.get("ok") is False and r.get("error") in ("invalid_request", "duplicate_id"), str(r)[:110])
    c.close()

    print("== J9 native editor session v1 (raw owner) + real voicectl ==")
    sid = str(uuid.uuid4())
    c = tns.Client(sock_path)
    c.send({"cmd": "editor-start", "version": 1, "id": sid, "context": "Prior sentence for seed."})
    f1, f2 = c.recv(timeout=10), c.expect(timeout=10)
    check("editor-start -> 'starting' then 'listening'", f1.get("event") == "starting" and f2.get("event") == "listening", f"{f1} {f2}")
    seeded = f2.get("context_seeded") is True
    if not seeded and f2.get("context_reason") == "unavailable":
        observe("tokenizer cache absent on this machine: start reported context_seeded:false/unavailable (fail-closed, correct)", "")
        seeded = True
    check("listening frame reports the seed outcome (context_seeded:true via the real offline tokenizer, or an explicit reason)",
          seeded, str({k: v for k, v in f2.items() if k != "id"}))
    rc, out, err = vt("start")
    check("legacy `voicectl start` while a native owner is reserved -> busy (never queued)",
          rc != 0 and "busy" in (out + err).lower(), f"rc={rc} {one_line(out + err)[:150]}")
    rc, out, err = vt("toggle")
    check("legacy `voicectl toggle` likewise refused", rc != 0 and "busy" in (out + err).lower(), f"rc={rc} {one_line(out + err)[:120]}")
    n0 = len(backend.calls)
    utter(5)
    d.on_final("native words")
    evs = collect(c)
    fin = next((e for e in evs if isinstance(e, dict) and e.get("event") == "final"), None)
    check("accepted final OFFERED to the owner (seq 1, id-scoped)",
          fin is not None and fin.get("seq") == 1 and fin.get("text") == "native words" and fin.get("id") == sid, str(evs)[:220])
    check("native final NEVER reaches the generic keyboard injector", backend.calls[n0:] == [], str(backend.calls[n0:]))
    check("no native transcript in state.json", "native words" not in open(state_path).read())
    c.send({"cmd": "applied", "id": sid, "seq": 1})
    tnl._text_returned(d)
    c.send({"cmd": "stop", "id": sid})
    evs = collect(c)
    names = [e.get("event") for e in evs if isinstance(e, dict)]
    last = last_dict(evs)
    check("stop -> 'finishing' ... 'ended'(reason=stopped), then EOF",
          "finishing" in names and last.get("event") == "ended" and last.get("reason") == "stopped" and evs[-1] is None, str(names))
    c.close()
    rc, out, err = vt("recover", sid)
    check("voicectl recover after a VERIFIED edit: nothing retained (error exit, empty stdout)",
          rc != 0 and out.strip() == "", f"rc={rc} out={out!r} err={one_line(err)[:120]}")

    print("== J10 native cancel: the unacknowledged final is kept for recovery, never typed ==")
    sid2 = str(uuid.uuid4())
    c = tns.Client(sock_path)
    c.send({"cmd": "editor-start", "version": 1, "id": sid2, "context": ""})
    c.recv(timeout=10)
    l2 = c.expect(timeout=10)
    check("unseeded start: context_seeded:false + context_reason:'empty'",
          l2.get("event") == "listening" and l2.get("context_seeded") is False and l2.get("context_reason") == "empty",
          str({k: v for k, v in l2.items() if k != "id"}))
    n0 = len(backend.calls)
    utter(6)
    d.on_final("keep me please")
    evs = collect(c, n=4)
    check("final seq 1 offered", any(isinstance(e, dict) and e.get("event") == "final" for e in evs), str(evs)[:200])
    c.send({"cmd": "cancel", "id": sid2})
    evs = collect(c)
    names = [e.get("event") for e in evs if isinstance(e, dict)]
    last = last_dict(evs)
    check("cancel -> 'ended'(reason=cancelled) with NO 'finishing' drain",
          last.get("event") == "ended" and last.get("reason") == "cancelled" and "finishing" not in names, str(names))
    c.close()
    rc, out, err = vt("recover", sid2)
    check("voicectl recover <id> prints the unacknowledged final", rc == 0 and out == "keep me please\n", f"rc={rc} out={out!r} err={one_line(err)[:160]}")
    rc, out, err = vt("recover")
    check("voicectl recover (latest) selects the same retained session", rc == 0 and out == "keep me please\n", f"rc={rc} out={out!r}")
    rc, out, err = vt("recover", "00000000-0000-4000-8000-000000000000")
    check("recover unknown id -> error exit, empty stdout", rc != 0 and out.strip() == "", f"rc={rc} err={one_line(err)[:120]}")
    d.on_final("late native straggler")  # a straggler of the cancelled utterance
    tnl._text_returned(d)
    check("straggler after native cancel NEVER typed via the keyboard path", backend.calls[n0:] == [], str(backend.calls[n0:]))
    rc, out, err = vt("status")
    check("status carries a transcript-free native end block + recovery hint",
          rc == 0 and "native" in out and "cancelled" in out and "keep me" not in out and "native words" not in out, one_line(out)[-220:])

    print("== J11 context-only start (--context-stdin) ==")
    rc, out, err = vt("start", "--context-stdin", stdin="The quick brown fox")
    check("start --context-stdin arms with the seed", rc == 0 and "listening: on" in out, f"rc={rc} {one_line(out + err)[:200]}")
    rc, out, err = vt("stop", "--context-stdin")
    check("--context-stdin on a non-arm command is a usage error (no socket I/O)", rc != 0 and "context-stdin" in (out + err), f"rc={rc} {one_line(err)[:120]}")
    rc, out, err = vt("status")
    check("daemon still healthy after the usage error", rc == 0 and "listening: on" in out)
    vt("stop")

    print("== J12 quit: clean shutdown, socket removed ==")
    c = tns.Client(sock_path)
    c.send({"cmd": "quit"})
    r = c.recv(timeout=5)
    c.close()
    gone = False
    for _ in range(250):
        if not os.path.exists(sock_path):
            gone = True
            break
        time.sleep(0.02)
    run_thread.join(timeout=5.0)
    check("quit -> ok reply, run() returns, socket file unlinked (main() teardown order)",
          isinstance(r, dict) and r.get("ok") is True and gone and not run_thread.is_alive(),
          f"{r} gone={gone} run_alive={run_thread.is_alive()}")
    rc, out, err = vt("status")
    check("after quit: voicectl status -> exit 2 (daemon not running)", rc == 2, f"rc={rc} {one_line(err)[:120]}")
finally:
    try:
        srv.stop()
    except Exception:  # noqa: BLE001
        pass
    try:
        d.shutdown()
    except Exception:  # noqa: BLE001
        pass
    shutil.rmtree(rt, ignore_errors=True)
    os.environ.pop("XDG_RUNTIME_DIR", None)

print(f"\nJOURNEY RESULT: {sum(RESULTS)}/{len(RESULTS)} checks passed", flush=True)
sys.exit(0 if RESULTS and all(RESULTS) else 1)

PYEOF
# the driver fakes the recorder host, the injector, toasts, mic, keys and media; nothing here can
# reach a keyboard, a clipboard, the live socket or the desktop.
run vt-journey 240 "$PY" "$SCRATCH/vt_journey.py" "$REPO" "$VOICECTL"
JLOG="$SCRATCH/logs/vt-journey.log"
grep -E '^\s*\[(PASS|FAIL|OBS)\]|^== |^JOURNEY RESULT' "$JLOG" | cut -c1-210 | sed 's/^/  /'
jf="$(grep -cE '^\s*\[FAIL\]' "$JLOG" 2>/dev/null || true)"; jf=${jf:-0}
if [ "$RC" -eq 0 ] && [ "$jf" -eq 0 ]; then ok "production-stack journeys ($(grep -oE '[0-9]+/[0-9]+ checks passed' "$JLOG" | tail -n1)) via the real voicectl binary — all passed (${RC_SECONDS}s)"
else bad "production-stack journeys: driver rc=$RC, $jf failing check(s) (see [FAIL] lines above)"; fi
if grep -q 'Traceback (most recent call last)' "$JLOG"; then bad "unhandled exception escaped a daemon/control thread during the journeys:"; grep -nE 'Traceback|Error|Exception' "$JLOG" | head -n 8 | cut -c1-200 | sed 's/^/        /'; else ok "no unhandled exception in any daemon/control thread during the journeys"; fi
[ -n "$(find "$SCRATCH" -maxdepth 2 -name 'vt-validate-rt-*' 2>/dev/null)" ] && warn "journey driver left its private runtime dir behind" || ok "journey driver removed its private runtime dir"
DURATIONS+=("6.3:$((SECONDS - T0))")

# ---- 6.4 config-loader journeys ----------------------------------------------------------
hdr "6.4 config loader"; T0=$SECONDS
XDG_CONFIG_HOME="$SCRATCH/xdg-config" HOME="$SCRATCH/home" bexecin "$SCRATCH/logs/config-journey.log" timeout 60 "$PY" - <<'PYEOF'
import dataclasses, os, sys, tomllib
REPO = os.environ["REPO"]; sys.path.insert(0, REPO)
from voice_typing import config as vc
P = os.path.join(os.environ["XDG_CONFIG_HOME"], "voice-typing", "config.toml"); os.makedirs(os.path.dirname(P), exist_ok=True)
R = []
def check(name, okd, detail=""):
    R.append(bool(okd)); print(f"  [{'PASS' if okd else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""), flush=True)
def load(p=None): return vc.VoiceTypingConfig.load(p)
def raises(body, *needles):
    open(P, "w").write(body)
    try:
        load(); return False, "NO error raised"
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"; return all(n in msg for n in needles), msg[:170]
if os.path.exists(P): os.remove(P)
c0 = load()
repo = tomllib.load(open(os.path.join(REPO, "config.toml"), "rb"))
check("no user config -> the repo config.toml is the effective config",
      c0.output.backend == repo["output"]["backend"] and c0.asr.lite_model == repo["asr"]["lite_model"], f"backend={c0.output.backend} lite_model={c0.asr.lite_model}")
check("shipped defaults: backend=wtype (PRD §4.3), streaming=true, delivery=stream-edit, keypress_action=disarm, graceful_stop=false",
      c0.output.backend == "wtype" and c0.output.streaming is True and c0.output.delivery == "stream-edit"
      and c0.cancel.keypress_action == "disarm" and c0.asr.graceful_stop is False)
open(P, "w").write('[output]\nbackend = "null"\n[asr]\nauto_stop_idle_seconds = 0\n')
c = load()
check("$XDG_CONFIG_HOME/voice-typing/config.toml overrides the repo config", c.output.backend == "null" and c.asr.auto_stop_idle_seconds == 0)
check("keys absent from the user file keep their shipped values", c.output.streaming == c0.output.streaming and c.feedback.notify_ms == c0.feedback.notify_ms)
os.remove(P)
for body, needles, label in [
    ('[output]\nbackend = "bogus"\n', ("backend",), "invalid backend value -> clear load-time error"),
    ('[output]\ndelivery = "bulk-text"\n', ("bulk-text", "stream-edit"), "retired delivery=bulk-text -> migration error naming the replacement (never silent keystrokes)"),
    ('[audio]\nduck_mode = "loud"\n', ("duck_mode",), "invalid duck_mode -> clear error"),
    ('[cancel]\nkeypress_action = "explode"\n', ("keypress_action",), "invalid keypress_action -> clear error"),
    ('[asr]\nauto_stop_idle_seconds = "soon"\n', ("auto_stop_idle_seconds",), "wrong value TYPE -> clear error"),
    ('[output]\nstreaming = 1\n', ("streaming",), "int where a bool is required -> error"),
    ('[output\nbackend = "null"\n', ("TOML",), "malformed TOML -> decode error"),
    ('[output]\nstream_chunks = "paragraph"\n', ("stream_chunks",), "invalid stream_chunks -> error"),
]:
    okd, msg = raises(body, *needles); check(label, okd, msg)
sections = {"asr": vc.AsrConfig, "output": vc.OutputConfig, "cancel": vc.CancelConfig, "audio": vc.AudioConfig,
            "feedback": vc.FeedbackConfig, "filter": vc.FilterConfig, "log": vc.LogConfig}
for sec, cls in sections.items():
    check(f"config.toml [{sec}] keys == {cls.__name__} fields", set(repo.get(sec, {})) == {f.name for f in dataclasses.fields(cls)},
          f"toml={sorted(repo.get(sec, {}))} dataclass={sorted(f.name for f in dataclasses.fields(cls))}")
check("config.toml sections == dataclass sections", set(repo) == set(sections), f"{sorted(repo)}")
print(f"CONFIG RESULT: {sum(R)}/{len(R)}"); sys.exit(0 if R and all(R) else 1)
PYEOF
crc=$?
grep -E '^\s*\[(PASS|FAIL)\]|CONFIG RESULT' "$SCRATCH/logs/config-journey.log" | cut -c1-210 | sed 's/^/  /'
cf="$(grep -cE '^\s*\[FAIL\]' "$SCRATCH/logs/config-journey.log" 2>/dev/null || true)"; cf=${cf:-0}
if [ "$crc" -eq 0 ] && [ "$cf" -eq 0 ]; then ok "config loader journeys — all passed"; else bad "config loader journeys: rc=$crc, $cf failing"; show_log config-journey 12; fi
DURATIONS+=("6.4:$((SECONDS - T0))")

# ---- 6.5 docs <-> code -------------------------------------------------------------------
hdr "6.5 docs <-> code"; T0=$SECONDS
bexecin "$SCRATCH/logs/docs-check.log" timeout 60 "$PY" - <<'PYEOF'
import os, re, sys, tomllib
REPO = os.getcwd(); sys.path.insert(0, REPO)
from voice_typing import ctl
R = []
def check(name, okd, detail=""):
    R.append(bool(okd)); print(f"  [{'PASS' if okd else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""), flush=True)
readme = open("README.md", encoding="utf-8").read()
alts = set(re.findall(r"voicectl\s+((?:[a-z][a-z-]*)(?:\|[a-z][a-z-]*)*)", readme))
flat = {c for a in alts for c in a.split("|")}
unknown = sorted(flat - set(ctl._COMMANDS))
# a name outside _COMMANDS is fine only if the CLI still ACCEPTS it (documented deprecated alias):
# with no daemon an accepted command reaches "daemon not running" (exit 2); an unknown one is a usage error (64)
import subprocess
import tempfile
NOD = os.path.join(tempfile.gettempdir(), "vt-nodaemon"); os.makedirs(NOD, exist_ok=True)
def accepted(name):
    r = subprocess.run([os.path.join(REPO, ".venv/bin/voicectl"), name], capture_output=True, text=True, timeout=30,
                       env={**os.environ, "XDG_RUNTIME_DIR": NOD})
    return r.returncode == 2
aliases = {n for n in unknown if accepted(n)}
removed = {n for n in unknown if re.search(r"voicectl " + re.escape(n) + r"`?[^.\n]{0,80}fails with exit 64", readme)}  # documented as REMOVED
check("every `voicectl <cmd>` shown in README is a real subcommand, an accepted alias, or documented as removed",
      not (set(unknown) - aliases - removed), f"rejected={sorted(set(unknown) - aliases - removed)} aliases={sorted(aliases)} documented-removed={sorted(removed)}")
ctlsrc = open("voice_typing/ctl.py", encoding="utf-8").read()
missing_flags = [f for f in ("--context-stdin", "--copy") if f in readme and f not in ctlsrc]
check("README's voicectl flags exist in the CLI", not missing_flags, f"missing={missing_flags}")
undocumented = sorted(c for c in ctl._COMMANDS if not re.search(r"voicectl\s+" + re.escape(c) + r"\b|`" + re.escape(c) + r"`", readme))
check("every real subcommand is documented in README", not undocumented, f"undocumented={undocumented}")
repo = tomllib.load(open("config.toml", "rb"))
miss = [f"{s}.{k}" for s, sec in repo.items() for k in sec if f"`{s}.{k}`" not in readme and f"`{k}`" not in readme]
check("every shipped config.toml key is documented in README", not miss, f"undocumented={miss}")
wf = open(".github/workflows/native-editor-hermetic.yml", encoding="utf-8").read()
for needle in ("tests/test_prompt_engine.py", "-k raw_hf", "VT_NVIM_PTY=1", "VT_PI_NET=1", "tests/test_native_editor_journeys.py"):
    check(f"README documents CI selector `{needle}` exactly as the workflow runs it", needle in readme and needle in wf)
print(f"DOCS RESULT: {sum(R)}/{len(R)}"); sys.exit(0 if R and all(R) else 1)
PYEOF
drc=$?
grep -E '^\s*\[(PASS|FAIL)\]|DOCS RESULT' "$SCRATCH/logs/docs-check.log" | cut -c1-210 | sed 's/^/  /'
df="$(grep -cE '^\s*\[FAIL\]' "$SCRATCH/logs/docs-check.log" 2>/dev/null || true)"; df=${df:-0}
if [ "$drc" -eq 0 ] && [ "$df" -eq 0 ]; then ok "README <-> CLI/config/CI consistency — all passed"; else bad "docs <-> code: rc=$drc, $df inconsistency(ies)"; show_log docs-check 12; fi
DURATIONS+=("6.5:$((SECONDS - T0))")

# ---- 6.6 PRD contract pins (the requirement document is the authority) --------------------
hdr "6.6 PRD contract pins"; T0=$SECONDS
bexecin "$SCRATCH/logs/prd-pins.log" timeout 60 "$PY" - <<'PYEOF'
import os, re, subprocess, sys
REPO = os.getcwd(); sys.path.insert(0, REPO)
from voice_typing import config as vc, typing_backends as tb, ctl, editor_protocol as ep
R = []
def check(name, okd, detail=""):
    R.append(bool(okd)); print(f"  [{'PASS' if okd else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""), flush=True)
def grep_files(paths, pat):
    hits = []
    for p in paths:
        try: lines = open(p, encoding="utf-8", errors="replace").read().splitlines()
        except OSError: continue
        hits += [f"{p}:{i + 1}:{l.strip()[:95]}" for i, l in enumerate(lines) if re.search(pat, l) and not re.match(r"\s*(#|//|--|\*)", l)]
    return hits
def ls(pat):
    return subprocess.run(["git", "ls-files", pat], capture_output=True, text=True).stdout.split()
T = os.path.join(os.environ.get("TMPDIR", "/tmp"), "prd-pin.toml")
def cfg(body):
    open(T, "w").write(body); return vc.VoiceTypingConfig.load(T)
# (1) Current output scope: "Legacy backend=tmux loads as ydotool for compatibility, with no tmux operations."
c = cfg('[output]\nbackend = "tmux"\n')
check("PRD 'Current output scope': legacy backend=\"tmux\" loads as \"ydotool\" (no tmux operations)", c.output.backend == "ydotool", f"resolved backend={c.output.backend!r}")
# (2) "output.backend selects only a low-level keyboard injector or disables injection; it is not an application mechanism"
src = open("voice_typing/config.py", encoding="utf-8").read()
m = re.search(r"self\.backend not in \(([^)]*)\)", src); accepted = re.findall(r'"([a-z]+)"', m.group(1)) if m else []
kinds = {b: type(tb.make_backend(vc.OutputConfig(backend=b))).__name__ for b in accepted}
injectors = {"_WtypeWithFallback", "WtypeBackend", "YdotoolBackend", "NullBackend"}
check("PRD 'Current output scope' + acceptance #13: output.backend selects ONLY a keyboard injector (no focus-routed application path)",
      set(accepted) <= {"wtype", "ydotool", "null"} and set(kinds.values()) <= injectors, f"accepted={accepted} make_backend->{kinds}")
# (3) §4.11 / acceptance #15: personal vocabulary
check("PRD §4.11 / acceptance #15: `voicectl vocab` exists (add/list/remove/use) and `--vocab` on start",
      "vocab" in ctl._COMMANDS, f"commands={ctl._COMMANDS}")
# (4) §4.8.1 D: "Live partial writes, seamless handoff, automatic context refresh, and broad app discovery are
#     explicitly out of scope for v1" (v1 = finals only, one native edit per accepted final)
psrc = open("voice_typing/editor_protocol.py", encoding="utf-8").read()
plines = [f"editor_protocol.py:{i + 1}:{l.strip()[:90]}" for i, l in enumerate(psrc.splitlines()) if re.match(r'^\s*"partial"\s*:', l)]
check("PRD §4.8.1 D: the v1 native wire carries no live `partial` writes (out of scope for v1)", not plines, f"{len(plines)} hit(s): {plines[:2]}")
nv = ls("integrations/neovim/lua/*.lua") + ls("integrations/neovim/plugin/*.lua")
hk = grep_files(nv, r"serverstart\(|sockconnect\(|startserver")
check("PRD §4.8.1 D: the Neovim adapter ships no RPC-socket app-discovery surface for a focus router (out of scope for v1)",
      not hk, f"{len(hk)} hit(s): {hk[:2]}")
# (5) §4.8.1 D: adapters have "no compositor, display server, terminal emulator, tmux ... dependency" and
#     must not require wtype/ydotool/clipboard tools
ad = [p for p in ls("integrations/pi/*.ts") + ls("integrations/pi/src/*.ts") + nv if "/test/" not in p]
dep = grep_files(ad, r"\b(hyprctl|tmux|wtype|ydotool|wl-copy|wl-paste|xclip|xsel|ydotool)\b")
check("PRD §4.8.1 D: adapters never depend on hyprctl/tmux/wtype/ydotool/clipboard tools", not dep, f"{len(dep)} hit(s): {dep[:3]}")
# (6) §4.10: "It does not ship, install, or source desktop/compositor bindings."
conf = [p for p in ls("*.conf") + ls("*.conf.*") if "node_modules" not in p]
binds = grep_files(conf, r"^\s*bind[a-z]*\s*=") if conf else []
check("PRD §4.10: no desktop/compositor bindings are shipped", not binds, f"{binds[:2]}")
# (7) Rev 3 (3d): injector pacing + serialized spawns on BOTH keyboard backends
tsrc = open("voice_typing/typing_backends.py", encoding="utf-8").read()
gap = re.search(r"_MIN_SPAWN_GAP_S\s*=\s*([0-9.]+)", tsrc)
check("PRD Rev 3(3d): ~12 ms/char pacing + >=25 ms serialized inter-spawn floor on both keyboard backends",
      gap and float(gap.group(1)) >= 0.025 and tsrc.count('"-d", "12"') >= 1 and '"--key-delay", "12"' in tsrc and "_SPAWN_LOCK" in tsrc,
      f"floor={gap.group(1) if gap else None}")
# (8) Rev 3 (4): voicectl bounded by a socket timeout (default 10 s, VOICECTL_TIMEOUT)
check("PRD Rev 3(4): voicectl socket timeout defaults to 10 s and is overridable via VOICECTL_TIMEOUT",
      getattr(ctl, "_SOCKET_TIMEOUT_S", None) == 10.0 and "VOICECTL_TIMEOUT" in open("voice_typing/ctl.py", encoding="utf-8").read())
# (9) §4.9 unit contract
unit = open("systemd/voice-typing.service", encoding="utf-8").read()
need = ["KillMode=mixed", "TimeoutStopSec=15", "WantedBy=graphical-session.target", "PartOf=graphical-session.target", "ExecStart=__REPO__/voice_typing/launch_daemon.sh"]
check("PRD §4.9: systemd unit carries the contract lines", all(n in unit for n in need), f"missing={[n for n in need if n not in unit]}")
print(f"PRD RESULT: {sum(R)}/{len(R)}"); sys.exit(0 if R and all(R) else 1)
PYEOF
prc=$?
grep -E '^\s*\[(PASS|FAIL)\]|PRD RESULT' "$SCRATCH/logs/prd-pins.log" | cut -c1-230 | sed 's/^/  /'
pf="$(grep -cE '^\s*\[FAIL\]' "$SCRATCH/logs/prd-pins.log" 2>/dev/null || true)"; pf=${pf:-0}
if [ "$prc" -eq 0 ] && [ "$pf" -eq 0 ]; then ok "PRD contract pins — all satisfied"; else bad "PRD contract: $pf pin(s) violated"; [ "$pf" -eq 0 ] && show_log prd-pins 12; fi
DURATIONS+=("6.6:$((SECONDS - T0))")

# ---- 6.7 static tripwires ----------------------------------------------------------------
hdr "6.7 static tripwries"; T0=$SECONDS
if bexecin "$SCRATCH/logs/purity.log" timeout 60 "$PY" - <<'PYEOF'
import sys
import voice_typing.daemon, voice_typing.ctl, voice_typing.feedback, voice_typing.streaming, voice_typing.typing_backends
import voice_typing.key_listener, voice_typing.editor_protocol, voice_typing.editor_session, voice_typing.session_recovery
import voice_typing.prompt_engine, voice_typing.config, voice_typing.textproc, voice_typing.focus, voice_typing.cuda_check
import voice_typing.audio_ducking, voice_typing.ducking_heal, voice_typing.recorder_host
bad = sorted({m.split(".")[0] for m in sys.modules if m.split(".")[0] in {"torch", "ctranslate2", "realtimestt", "faster_whisper", "pyaudio"}})
print(f"heavy modules imported by the daemon-side package: {bad or 'none'}"); sys.exit(1 if bad else 0)
PYEOF
then ok "daemon import purity: the daemon-side package imports no torch/ctranslate2/RealtimeSTT/faster_whisper/pyaudio (CUDA lives only in the recorder child)"
else bad "daemon import purity violated:"; show_log purity 5; fi
if bexecin "$SCRATCH/logs/grab.log" timeout 60 "$PY" - <<'PYEOF'
import ast, pathlib, sys
hits = []  # CODE only (comments/docstrings are not code): an evdev grab or the EVIOCGRAB ioctl anywhere
for p in sorted(pathlib.Path("voice_typing").glob("*.py")):
    tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in ("grab", "EVICCGRAB", "EVIOCGRAB", "grab_async"):
            hits.append(f"{p}:{node.lineno}: .{node.attr}")
        if isinstance(node, ast.Name) and node.id == "EVIOCGRAB":
            hits.append(f"{p}:{node.lineno}: EVIOCGRAB")
print("\n".join(hits) if hits else "no grab in code"); sys.exit(1 if hits else 0)
PYEOF
then ok "no evdev grab anywhere in package code (read-only listener; EVIOCGRAB appears only in comments)"; else bad "evdev grab (exclusive device lock) in the package code:"; show_log grab 5; fi
grep -qE '^export HF_HUB_OFFLINE=1' voice_typing/launch_daemon.sh && ok "launch_daemon.sh exports HF_HUB_OFFLINE=1 (no runtime network)" || bad "launch_daemon.sh does not export HF_HUB_OFFLINE=1"
if grep -nE '^\s*(import|from)\s+(requests|urllib|httpx|aiohttp)\b' voice_typing/*.py | grep -v 'voice_typing/prefetch.py' > "$SCRATCH/logs/net.log"; then bad "runtime network client imported outside install-time prefetch.py:"; show_log net 5; else ok "no network client is imported by the runtime package (only install-time prefetch.py may download models)"; fi
if grep -nE '"(Return|Enter|KP_Enter|Linefeed)"|\\x0a|\\r' voice_typing/typing_backends.py | grep -vE '^\S+:[0-9]+:\s*#' > "$SCRATCH/logs/enter.log"; then warn "typing backends mention an Enter/newline key or literal (review):"; show_log enter 6; else ok "typing backends never synthesize Enter/newline"; fi
DURATIONS+=("6.7:$((SECONDS - T0))")

# ---- 6.8 status.sh (the tmux status line) -------------------------------------------------
hdr "6.8 status.sh"; T0=$SECONDS
SS="$SCRATCH/status"; mkdir -p "$SS"
run_status() { bexec "$SCRATCH/logs/status-out.log" env VOICE_TYPING_STATE_FILE="$1" VOICE_TYPING_STATUS_MAX="${2:-60}" timeout 10 sh voice_typing/status.sh </dev/null; local r=$?; STATUS_OUT="$(cat "$SCRATCH/logs/status-out.log")"; return $r; }
printf '{"listening": true, "partial": "live words here"}' > "$SS/on.json"
if run_status "$SS/on.json" && [ "$STATUS_OUT" = "🎤 live words here" ]; then ok "status.sh: listening -> '🎤 <live partial>'"; else bad "status.sh: listening state printed '$STATUS_OUT'"; fi
if run_status "$SS/missing.json" && [ -z "$STATUS_OUT" ]; then ok "status.sh: missing state file -> empty output, exit 0"; else bad "status.sh: missing state file -> rc=$? out='$STATUS_OUT'"; fi
printf 'not json {' > "$SS/bad.json"
if run_status "$SS/bad.json" && [ -z "$STATUS_OUT" ]; then ok "status.sh: corrupt state file -> empty output, exit 0"; else bad "status.sh: corrupt state file -> out='$STATUS_OUT'"; fi
printf '{"listening": false, "partial": "stale"}' > "$SS/off.json"
if run_status "$SS/off.json" && [ -z "$STATUS_OUT" ]; then ok "status.sh: disarmed -> empty output"; else bad "status.sh: disarmed state printed '$STATUS_OUT'"; fi
printf '{"listening": true, "partial": "a\\nb\\tc"}' > "$SS/nl.json"
if run_status "$SS/nl.json" && [ "$STATUS_OUT" = "🎤 a b c" ] && [ "$(printf '%s\n' "$STATUS_OUT" | wc -l)" -eq 1 ]; then ok "status.sh: newlines/tabs in a partial collapse to one status line"; else bad "status.sh: control characters not collapsed: '$STATUS_OUT'"; fi
printf '{"listening": true, "partial": "0123456789abcdefghijklmnopqrstuvwxyz"}' > "$SS/long.json"
if run_status "$SS/long.json" 10 && [ "${#STATUS_OUT}" -le 10 ]; then ok "status.sh: VOICE_TYPING_STATUS_MAX truncates to ${#STATUS_OUT} chars"; else bad "status.sh: max-width truncation failed (${#STATUS_OUT} chars)"; fi
DURATIONS+=("6.8:$((SECONDS - T0))")

# ---- 6.9 install.sh / systemd unit (static only — never executed) -------------------------
hdr "6.9 install.sh + systemd unit (static)"; T0=$SECONDS
grep -q '__REPO__' systemd/voice-typing.service && grep -nE 'sed .*__REPO__|__REPO__.*REPO|REPO.*__REPO__' install.sh > /dev/null && ok "unit ships a __REPO__ placeholder that install.sh substitutes" || bad "__REPO__ placeholder/substitution missing"
grep -qE 'voice_typing\.prefetch|prefetch' install.sh && ok "install.sh prefetches models (no first-arm download)" || bad "install.sh does not prefetch models"
grep -qE 'daemon-reload' install.sh && ok "install.sh reloads the user manager after installing the unit" || bad "install.sh never runs daemon-reload"
if grep -nE '(^|[^-])pkill -f|killall' install.sh systemd/voice-typing.service voice_typing/launch_daemon.sh > "$SCRATCH/logs/pkill.log"; then warn "name-pattern process kill in a shipped script:"; show_log pkill 5; else ok "no shipped script kills processes by name pattern"; fi
if grep -rnE '/home/[a-z]+' install.sh systemd/voice-typing.service config.toml voice_typing/*.py voice_typing/*.sh integrations/pi/*.ts integrations/neovim/lua/voice_typing/*.lua 2>/dev/null | grep -vE ':[0-9]+:\s*(#|//|--|\*)' > "$SCRATCH/logs/homepath.log"; then warn "hard-coded home path in a shipped (non-comment) line:"; show_log homepath 6; else ok "no hard-coded home/username path in shipped code"; fi
[ -x voice_typing/launch_daemon.sh ] && ok "launch_daemon.sh is executable (the unit's ExecStart)" || bad "voice_typing/launch_daemon.sh is not executable"
DURATIONS+=("6.9:$((SECONDS - T0))")

# ---- 6.10 the operator's live daemon: read-only --------------------------------------------
hdr "6.10 live daemon (read-only)"; T0=$SECONDS
if [ -n "$REAL_XDG" ]; then
  bexec "$SCRATCH/logs/live-status.log" env XDG_RUNTIME_DIR="$REAL_XDG" timeout 15 "$VOICECTL" status </dev/null; lrc=$?
  if [ "$lrc" -eq 0 ]; then info "live daemon answers: $(tr '\n' '|' < "$SCRATCH/logs/live-status.log" | cut -c1-260)"; else warn "live daemon: read-only `voicectl status` rc=$lrc (124 = wedged; never retried, never touched)"; fi
else info "no real XDG_RUNTIME_DIR in this environment: live daemon not consulted"; fi
DURATIONS+=("6.10:$((SECONDS - T0))")

# ---- 6.11 scope guard --------------------------------------------------------------------
hdr "6.11 scope guard"; T0=$SECONDS
left="$(find "$SCRATCH/rt" -mindepth 1 2>/dev/null | head -n 5)"
if [ -n "$left" ]; then warn "a test resolved the DEFAULT XDG runtime dir (private here — on a bare run it would touch the operator's \$XDG_RUNTIME_DIR/voice-typing): $left"; else ok "no test resolved the default XDG runtime dir (the live daemon's socket/state were unreachable)"; fi
GIT_AFTER="$(git status --porcelain 2>/dev/null | grep -vE ' (validate\.sh|validation_report\.md|validation_result\.json)$')"
if [ "$GIT_BEFORE" = "$GIT_AFTER" ]; then ok "repository state is unchanged by the validation (git status identical, excluding the 3 report files)"
else bad "validation modified the checkout:"; diff <(printf '%s\n' "$GIT_BEFORE") <(printf '%s\n' "$GIT_AFTER") | head -n 10 | sed 's/^/        /'; fi
DURATIONS+=("6.11:$((SECONDS - T0))")
fi  # want 6

# ============================================================================ PHASE 7 (opt-in)
if [ "$HEAVY" = "1" ] && want 7; then
  # ---- 7.1/7.2 real-CUDA model suites (feed_audio: no mic, no keystrokes) ------------------
  hdr "7.1 real-CUDA model suites"
  for spec in "tests/test_feed_audio.py:900" "tests/test_streaming.py:900"; do
    f="${spec%%:*}"; tmo="${spec##*:}"; base="$(basename "$f" .py)"; t0=$SECONDS
    run "heavy-$base" "$tmo" "$PY" -m pytest "$f" -q -p no:cacheprovider -rf --tb=short
    summary_of "$SCRATCH/logs/heavy-$base.log"
    if [ "$RC" -eq 0 ] && [ "$S_FAIL" -eq 0 ] && [ "$S_PASS" -ge 1 ]; then ok "$f (real model, CUDA): $S_PASS passed, $S_SKIP skipped ($((SECONDS - t0))s)"
    else bad "$f (real model): rc=$RC — ${S_LAST:-no summary}"; show_log "heavy-$base" 20; fi
  done
  # ---- 7.3 a PRIVATE real-GPU / real-mic daemon lifecycle (T6 compressed) -------------------
  hdr "7.3 private real-GPU/real-mic daemon lifecycle (lazy load -> VRAM -> stop -> idle unload)"
  HV="$SCRATCH/hv"; RT="$HV/rt"; CF="$HV/config"; mkdir -p "$RT/voice-typing" "$CF/voice-typing"
  cat > "$CF/voice-typing/config.toml" <<'EOF'
[output]
backend = "null"
[feedback]
hypr_notify = false
notify_on_final = false
[audio]
duck_mode = "off"
[cancel]
on_backspace = false
[asr]
auto_stop_idle_seconds = 0
auto_unload_idle_seconds = 8
EOF
  SMI="$(command -v nvidia-smi 2>/dev/null || true)"
  gpu_pids() { [ -n "$SMI" ] || { echo ""; return 0; }; timeout 15 "$SMI" --query-compute-apps=pid,used_memory --format=csv,noheader,nounits 2>/dev/null | tr -d ' '; }
  sid_of() { ps -o sid= -p "$1" 2>/dev/null | tr -d ' '; }
  hv_pid() {  # the python daemon of THIS run: environ marker + cmdline, read from /proc (no name-pattern kill)
    local envf pid
    for envf in /proc/[0-9]*/environ; do
      pid="${envf#/proc/}"; pid="${pid%/environ}"
      if tr '\0' '\n' 2>/dev/null < "$envf" | grep -qx "VT_VALIDATE_HV=$RT" && tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q 'voice_typing\.daemon'; then echo "$pid"; return 0; fi
    done
    return 1
  }
  gpu_in_tree() {  # nvidia-smi compute pids whose session == the private daemon's session
    local dp="$1" sid p; [ -n "$dp" ] || { echo ""; return 0; }; sid="$(sid_of "$dp")"; [ -n "$sid" ] || { echo ""; return 0; }
    for p in $(gpu_pids | cut -d, -f1); do [ "$(sid_of "$p")" = "$sid" ] && echo "$p"; done
  }
  hvvt() { bexec "$SCRATCH/logs/hvctl-$1.log" env XDG_RUNTIME_DIR="$RT" XDG_CONFIG_HOME="$CF" ${HVENV:-} timeout "${3:-30}" "$VOICECTL" "$2" </dev/null; }
  # detached (own session), hard-bounded, log capped WHILE written. backend=null: it can NEVER type.
  ( setsid env VT_VALIDATE_HV="$RT" XDG_RUNTIME_DIR="$RT" XDG_CONFIG_HOME="$CF" TMPDIR="$SCRATCH/tmp" \
        timeout --kill-after=5 300 bash "$REPO/voice_typing/launch_daemon.sh" 2>&1 | tee /dev/null | head -c "$PER_LOG_CAP" > "$SCRATCH/logs/hv-daemon.log" ) &
  HV_SOCK="$RT/voice-typing/control.sock"; got=0
  for _ in $(seq 1 100); do [ -S "$HV_SOCK" ] && { got=1; break; }; sleep 0.2; done
  DP=""; for _ in $(seq 1 50); do DP="$(hv_pid)" && [ -n "$DP" ] && break; sleep 0.2; done
  if [ "$got" = 1 ] && [ -n "$DP" ]; then ok "private daemon booted detached (pid $DP) on its own socket (never the foreground, never the live unit)"
  else bad "private daemon did not come up (socket=$got pid=${DP:-none})"; show_log hv-daemon 20; fi
  if [ -n "$DP" ]; then
    if hvvt boot status 15 && grep -q 'phase: unloaded' "$SCRATCH/logs/hvctl-boot.log" && grep -q 'listening: off' "$SCRATCH/logs/hvctl-boot.log"; then
      ok "boot: not listening + models unloaded — lazy load (PRD §4.2bis)"
    else bad "boot state is not unloaded/not-listening:"; show_log hvctl-boot 8; fi
    g="$(gpu_in_tree "$DP")"; [ -z "$g" ] && ok "T6(a): no CUDA process of the private daemon at boot (~0 VRAM)" || bad "T6(a): GPU already occupied at boot by pid(s): $g"
    t0=$SECONDS
    if HVENV="VOICECTL_TIMEOUT=160" hvvt start start 170 && grep -q 'listening: on' "$SCRATCH/logs/hvctl-start.log"; then ok "first arm: voicectl start -> listening on in $((SECONDS - t0))s (cold model load into VRAM)"
    else bad "first arm failed (rc=$?)"; show_log hvctl-start 12; show_log hv-daemon 15; fi
    g="$(gpu_in_tree "$DP")"
    [ -n "$SMI" ] || info "nvidia-smi not available: VRAM residency asserted through daemon status only"
    if [ -z "$SMI" ] || [ -n "$g" ]; then ok "T6(b): after arm the recorder child holds the GPU (${g:+pid $g})"
    else bad "T6(b): no CUDA process of the private daemon after a successful arm"; fi
    if hvvt armed status 15; then
      if grep -qE 'mic: ok' "$SCRATCH/logs/hvctl-armed.log"; then ok "real default microphone opened: status reports mic ok — $(grep -oE 'device: [^(]+\([a-z0-9]+\)' "$SCRATCH/logs/hvctl-armed.log" | head -n1)"
      else warn "mic status: $(grep -oE 'mic: .*' "$SCRATCH/logs/hvctl-armed.log" | head -n1)"; fi
    else bad "status while armed failed"; show_log hvctl-armed 8; fi
    sleep 4   # the real mic is open: 4 s of room noise must not produce a typed/hallucinated final
    if hvvt idle status 15 && grep -qE '^last: *$' "$SCRATCH/logs/hvctl-idle.log"; then ok "4 s armed on the real mic with no speech: no hallucinated final (blocklist/VAD guard)"
    else warn "a final appeared while armed on room noise: $(grep -oE 'last: .*' "$SCRATCH/logs/hvctl-idle.log" | head -n1 | cut -c1-120)"; fi
    t0=$SECONDS
    if hvvt stop stop 30 && grep -q 'listening: off' "$SCRATCH/logs/hvctl-stop.log"; then ok "stop: immediate disarm (Rev 3) in $((SECONDS - t0))s"
    else bad "stop failed/hung (rc=$?)"; show_log hvctl-stop 8; fi
    g="$(gpu_in_tree "$DP")"; [ -z "$SMI" ] || [ -n "$g" ] && ok "T6(c): models stay resident right after stop (instant re-arm)" || bad "T6(c): GPU process vanished immediately after stop"
    unloaded=0; for _ in $(seq 1 80); do
      if bexec "$SCRATCH/logs/hvctl-unload.log" env XDG_RUNTIME_DIR="$RT" XDG_CONFIG_HOME="$CF" timeout 15 "$VOICECTL" status </dev/null 2>/dev/null && grep -q 'phase: unloaded' "$SCRATCH/logs/hvctl-unload.log"; then unloaded=1; break; fi; sleep 0.5; done
    [ "$unloaded" = 1 ] && ok "T6(d): idle-unload after ${auto_unload_idle_seconds:-8}s disarmed -> phase unloaded" || bad "T6(d): daemon never returned to 'unloaded' after the idle period"
    g="$(gpu_in_tree "$DP")"; [ -z "$SMI" ] || [ -z "$g" ] && ok "T6(d): VRAM reclaimed — no CUDA process of the private daemon after idle-unload" || bad "T6(d): CUDA process $g still holds the GPU after idle-unload"
    grep -qE 'idle-unload' "$SCRATCH/logs/hv-daemon.log" && ok "journal line: 'voice-typing idle-unload: …s disarmed; unloading models'" || warn "no idle-unload journal line captured"
    t0=$SECONDS
    if HVENV="VOICECTL_TIMEOUT=160" hvvt rearm start 170 && grep -q 'listening: on' "$SCRATCH/logs/hvctl-rearm.log"; then ok "re-arm after unload reloads the model in $((SECONDS - t0))s"; else bad "re-arm after idle-unload failed"; show_log hvctl-rearm 10; fi
    hvvt quit quit 30 && grep -q '"ok": true\|ok' "$SCRATCH/logs/hvctl-quit.log" && info "quit sent: $(tr '\n' ' ' < "$SCRATCH/logs/hvctl-quit.log" | cut -c1-100)"
    for _ in $(seq 1 100); do kill -0 "$DP" 2>/dev/null || break; sleep 0.2; done
    if kill -0 "$DP" 2>/dev/null; then bad "private daemon did not exit within 20 s of quit — killing its session"; kill -TERM -- "-$(sid_of "$DP")" 2>/dev/null; sleep 3; kill -KILL -- "-$(sid_of "$DP")" 2>/dev/null
    else ok "quit: private daemon exited cleanly (bounded teardown, no SIGKILL needed)"; fi
    if grep -qE 'Traceback \(most recent call last\)' "$SCRATCH/logs/hv-daemon.log"; then bad "private daemon logged an unhandled exception:"; grep -nE 'Traceback|Error' "$SCRATCH/logs/hv-daemon.log" | head -n 8 | cut -c1-200 | sed 's/^/        /'; else ok "private daemon log: no unhandled exception"; fi
    [ -S "$HV_SOCK" ] && warn "private daemon left its socket file behind" || ok "private daemon removed its socket on exit"
  fi
  # ---- 7.4 native-Cancel race stress: the CI leg a late final once flaked (12x) -------------
  hdr "7.4 CI leg-3 stress (native Cancel race) x12"
  s_fail=0
  for i in $(seq 1 12); do
    run "stress-$i" 300 env VT_PI_NET=1 "$PY" -m pytest tests/test_native_editor_journeys.py -q -p no:cacheprovider -k pi_net_client --tb=short
    summary_of "$SCRATCH/logs/stress-$i.log"
    if ! { [ "$RC" -eq 0 ] && [ "$S_FAIL" -eq 0 ] && [ "$S_PASS" -ge 1 ] && [ "$S_SKIP" -eq 0 ]; } then s_fail=$((s_fail + 1)); warn "stress iteration $i failed: ${S_LAST:-rc=$RC}"; show_log "stress-$i" 12; fi
    rm -f "$SCRATCH/logs/stress-$i.log"
  done
  [ "$s_fail" -eq 0 ] && ok "CI leg 3 (real Pi client vs the production ControlServer): 12/12 iterations passed, 0 skipped" || bad "CI leg-3 stress: $s_fail/12 iterations failed"
  # ---- 7.5 real-editor T10c matrices in isolated PTYs -------------------------------------
  hdr "7.5 real-editor T10c (isolated PTYs, fake daemon)"
  W="$SCRATCH/t10c"; mkdir -p "$W"
  for spec in "pi:$HOME/.local/bin/pi" "pi-bolt:$HOME/.local/bin/pi-bolt"; do
    name="${spec%%:*}"; bin="${spec#*:}"
    if [ -x "$bin" ]; then
      run "t10c-$name" 600 env PI_T10C=1 "$PY" tests/pi_t10c_pty.py --bin "$bin" --json "$W/$name.json"
      if [ "$RC" -eq 0 ] && [ -s "$W/$name.json" ]; then ok "T10c real $name (isolated PTY): $(grep -oE '"(status|verdict)": *"[A-Za-z]+"' "$W/$name.json" | sort | uniq -c | tr '\n' ' ' | cut -c1-110) ($RC_SECONDS$s)"
      else bad "T10c real $name: rc=$RC"; show_log "t10c-$name" 20; fi
    else warn "T10c: $bin not installed — $name matrix not run (record as unverified)"; fi
  done
  NV="$(command -v nvim 2>/dev/null || true)"
  if [ -n "$NV" ]; then
    run t10c-nvim 300 env NVIM_T10C=1 "$PY" tests/nvim_t10c_pty.py --bin "$NV" --json "$W/nvim.json"
    if [ "$RC" -eq 0 ] && [ -s "$W/nvim.json" ]; then ok "T10c real Neovim (isolated PTY): $(grep -oE '"(status|verdict)": *"[A-Za-z]+"' "$W/nvim.json" | sort | uniq -c | tr '\n' ' ' | cut -c1-110) ($RC_SECONDS$s)"
    else bad "T10c real Neovim: rc=$RC"; show_log t10c-nvim 20; fi
  else warn "T10c: nvim not installed — Neovim matrix not run"; fi
  say "  T10c verdict files: $(for j in "$W"/*.json; do [ -f "$j" ] && printf '%s ' "$(basename "$j")"; done)"
fi

# The EXIT trap (cleanup) sweeps children, removes the scratch tree, prints the summary and exits.

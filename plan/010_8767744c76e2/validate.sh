#!/usr/bin/env bash
# validate.sh — comprehensive validation for the voice-typing repo (validator-owned; temporary).
#
# WHAT IT DOES (phases; pick a subset with VALIDATE_PHASES="static unit ci cli e2e"):
#   static  syntax (bash/ast), ruff F+E9 gate, shellcheck error gate, tsc typecheck, systemd unit
#           pins + `systemd-analyze verify`, PRD layout pins, git hygiene, test-asset format
#   unit    the hermetic pytest suite ONE FILE PER CALL (AGENTS.md rule), adapter suites
#           (integrations/pi `npm test`, integrations/neovim `tests/run.sh`, pi install smoke)
#   ci      the three hermetic CI legs from .github/workflows/native-editor-hermetic.yml + its
#           junit gate (0 skipped, >= 3/1/1 passed)
#   cli     daemon-less user journeys from README/PRD §4.8/§4.11: --help, exit codes 0/1/2/64,
#           the personal-vocabulary workflow, every documented config-rejection rule
#   e2e     the REAL daemon (control socket, state file, run loop) driven by the REAL voicectl,
#           with ONLY the recorder-host child replaced by an in-process scripted host (no mic, no
#           model, no GPU): README "First run" journey, protocol shapes, cancel/stop/session/quit,
#           streaming probes (extension = zero rewinds, debounced revision = one exact rewind, lazy
#           continuation separator, state-file throttle), crash + stale-socket recovery,
#           late-final-after-disarm gate, the voicectl socket-timeout wedge guard, state-file write
#           failures at boot / at the first arm / while armed, the REAL binary un-armed via
#           launch_daemon.sh (lazy-load guarantee, offline flags, bounded quit), live unit (read-only)
#   heavy   OPT-IN hardware suites: real-GPU model suites (test_feed_audio/test_streaming),
#           tests/test_idle_and_gpu.sh, tests/e2e_virtual_mic.sh, tests/d1_duck_evidence.sh.
#           Not in the default set: they load models, open the REAL mic, rebind the default audio
#           source and/or pause live media (AGENTS.md "heavy E2E shell scripts").
#
# TIMEOUT DISCIPLINE (AGENTS.md Rule 1): every non-trivial command below runs under an inner GNU
# `timeout`; the CALLER owns the outer backstop.  Suggested outer budgets:
#     default phases : bash-tool timeout >= 2400 s        VALIDATE_PHASES=heavy : >= 4200 s
#   Every `voicectl` call is wrapped (`timeout`), and no daemon is EVER run in the foreground:
#   each one is `setsid`-detached, idempotently torn down by its journey AND by the EXIT trap.
#
# SCRATCH / LOG DISCIPLINE (AGENTS.md Rule 3): ONE `mktemp -d` under /tmp (a RAM-backed tmpfs),
# tiny by construction, removed by an EXIT/INT/TERM trap (teardown verified on exit). Every log is
# bounded by construction: daemon stdout/stderr pass through an in-process byte cap
# (VT_E2E_LOG_CAP, default 256 KiB) and every captured command output is cut with tail/cut before
# it is stored or printed. Nothing appends in a loop without a cap.
#
# SAFETY: nothing here types into your desktop (every daemon uses output.backend = "null"), opens
# your microphone, loads a model onto the GPU, writes the system clipboard, or rebinds audio. The
# live systemd unit is only READ (status / nvidia-smi / proc) — never armed, stopped or restarted.
#
# Usage:
#   bash validate.sh                                   # static unit ci cli e2e
#   VALIDATE_PHASES="cli e2e" bash validate.sh         # a subset (heavy = opt-in hardware suites)
#   VALIDATE_PYTEST_TIMEOUT=300 VALIDATE_UNIT_BUDGET=1500 bash validate.sh
#   VALIDATE_PYTEST_FILES="test_config.py test_voicectl.py" VALIDATE_PHASES=unit bash validate.sh   # debug subset
#   VALIDATE_E2E_LOG_LEVEL=DEBUG VALIDATE_PHASES=e2e bash validate.sh                             # richer daemon logs
# Exit: 0 iff no FAIL was recorded (SKIP/INFO do not fail). A phase that records nothing, an e2e
# journey that stops early, or a subshell that exits abnormally are recorded as FAILs (never a
# silent all-clear).

set -u -o pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || exit 2
cd "$ROOT" || exit 2
PY="$ROOT/.venv/bin/python"
VTCTL="$ROOT/.venv/bin/voicectl"
[ -x "$PY" ] || { echo "validate.sh: $PY missing (run: uv sync)" >&2; exit 2; }
[ -x "$VTCTL" ] || { echo "validate.sh: $VTCTL missing (run: uv sync)" >&2; exit 2; }

PHASES="${VALIDATE_PHASES:-static unit ci cli e2e}"
PT_TIMEOUT="${VALIDATE_PYTEST_TIMEOUT:-300}"      # per pytest FILE
UNIT_BUDGET="${VALIDATE_UNIT_BUDGET:-1500}"       # whole pytest loop
LOG_CAP="${VALIDATE_LOG_CAP:-262144}"             # per daemon log, in-process cap (bytes)

SCRATCH="$(mktemp -d /tmp/vt-validate.XXXXXX)" || exit 2
RESULTS="$SCRATCH/results.tsv"; : > "$RESULTS"    # bounded: one line per check (< 400 lines)
PIDS="$SCRATCH/pids";     : > "$PIDS"             # bounded: <= ~12 pids
GIT_BEFORE="$SCRATCH/git-before.txt"
timeout 30 git status --porcelain > "$GIT_BEFORE" 2>/dev/null || : > "$GIT_BEFORE"

# ----------------------------------------------------------------------------- helpers
section() { printf '\n%s\n' "$*"; }
trim() { printf '%s' "$1" | tr '\n' ' ' | tr -s ' ' | cut -c1-"${2:-320}"; }
want() { case " $PHASES " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }
note() {  # note SEVERITY PHASE ID [DETAIL]  -> console + results file
  printf '%-4s %-6s %s%s\n' "[$1]" "$2" "$3" "${4:+ — $4}" | cut -c1-600
  printf '%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "${4:-}" >> "$RESULTS"
}
ok()   { note PASS "$@"; }
bad()  { note FAIL "$@"; }
skip() { note SKIP "$@"; }
info() { note INFO "$@"; }
until_ok() {  # until_ok SECS CMD...  poll (250 ms) until CMD succeeds or SECS elapse
  local end=$(( SECONDS + $1 )); shift
  while :; do "$@" && return 0; (( SECONDS >= end )) && return 1; sleep 0.25; done
}
count_of() {  # count_of FILE_ID -> number of results rows with that severity
  awk -F'\t' -v s="$1" '$1 == s' "$RESULTS" | wc -l; }

cleanup() {
  local p n=0
  [ -d "$SCRATCH" ] || return 0
  while IFS= read -r p; do [ -n "$p" ] && kill -TERM "$p" 2>/dev/null; done < "$PIDS"
  while (( n < 12 )); do
    local alive=0
    while IFS= read -r p; do [ -n "$p" ] && kill -0 "$p" 2>/dev/null && alive=1; done < "$PIDS"
    [ "$alive" = 0 ] && break
    sleep 0.5; n=$(( n + 1 ))
  done
  while IFS= read -r p; do
    [ -n "$p" ] || continue
    kill -0 "$p" 2>/dev/null && kill -KILL "$p" 2>/dev/null
  done < "$PIDS"
  rm -rf "$SCRATCH"
  if [ -e "$SCRATCH" ]; then
    echo "validate.sh: WARNING — scratch teardown INCOMPLETE: $SCRATCH" >&2
  else
    echo "validate.sh: scratch torn down ($SCRATCH removed)"
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# ============================================================== Phase: static
if want static; then
  section "== Phase: static (syntax, lint, types, unit file, layout, git hygiene) =="

  # 1. Shell syntax
  mapfile -t SH < <(timeout 20 bash -c 'ls install.sh voice_typing/*.sh tests/*.sh integrations/neovim/tests/*.sh integrations/pi/*.sh integrations/pi/test/*.sh 2>/dev/null')
  badsyn=""
  for f in "${SH[@]}"; do timeout 20 bash -n "$f" 2>/dev/null || badsyn="$badsyn $f"; done
  if [ -z "$badsyn" ]; then ok static shell-syntax "bash -n clean on ${#SH[@]} scripts"; else bad static shell-syntax "syntax errors in:$badsyn"; fi

  # 2. Python syntax via ast (no .pyc written into the tree)
  out="$(timeout 90 "$PY" - <<'EOF' 2>&1
import ast, pathlib, sys
bad = []
for d in ("voice_typing", "tests"):
    for p in sorted(pathlib.Path(d).glob("*.py")):
        try:
            ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        except SyntaxError as e:
            bad.append(f"{p}:{e.lineno}: {e.msg}")
print("\n".join(bad) if bad else "AST_OK")
EOF
)"
  if [ "$out" = "AST_OK" ]; then ok static python-syntax "ast.parse clean (voice_typing + tests)"; else bad static python-syntax "$(trim "$out")"; fi

  # 3. ruff — hard gate on pyflakes + syntax (F, E9); style debt reported informationally
  if command -v ruff >/dev/null 2>&1; then
    out="$(timeout 180 ruff check --select F,E9 voice_typing tests 2>&1)"; rc=$?
    if [ $rc -eq 0 ]; then ok static ruff-F-E9 "no pyflakes/syntax findings in voice_typing + tests"
    else bad static ruff-F-E9 "$(trim "$(printf '%s' "$out" | tail -n 12)" 400)"; fi
    out="$(timeout 180 ruff check --select E7 --statistics voice_typing tests 2>&1 | tail -n 6 | tr '\n' ';')"
    info static ruff-style "E7 style debt (NO lint gate in repo — README: 'pytest is the gate'): $(trim "$out" 200)"
  else skip static ruff "ruff not installed"; fi

  # 4. shellcheck — error severity is a gate; warnings informational
  if command -v shellcheck >/dev/null 2>&1; then
    out="$(timeout 180 shellcheck -S error "${SH[@]}" 2>&1)"; rc=$?
    if [ $rc -eq 0 ]; then ok static shellcheck-errors "no error-severity findings on ${#SH[@]} scripts"
    else bad static shellcheck-errors "$(trim "$(printf '%s' "$out" | grep -E '^In |SC[0-9]+' | head -n 12)" 300)"; fi
    out="$(timeout 180 shellcheck -S warning "${SH[@]}" 2>&1 | grep -E '^In ' | sed 's/^In //' | tr '\n' ';')"
    info static shellcheck-warnings "warning-severity findings: $(trim "$out" 260)"
  else skip static shellcheck "shellcheck not installed"; fi

  # 5. TypeScript typecheck (integrations/pi/tsconfig.json — the only type checker in the repo)
  if [ -x integrations/pi/node_modules/.bin/tsc ]; then
    out="$(cd integrations/pi && timeout 240 npm run typecheck 2>&1)"; rc=$?
    if [ $rc -eq 0 ]; then ok static tsc "integrations/pi 'tsc --noEmit' clean"; else bad static tsc "$(trim "$(printf '%s' "$out" | tail -n 12)" 400)"; fi
  else skip static tsc "integrations/pi/node_modules missing (npm install)"; fi

  # 6. systemd unit — PRD §4.9 pins + systemd-analyze verify + installed-unit drift
  pins=('^KillMode=mixed$' '^TimeoutStopSec=15$' '^Restart=on-failure$' '^RestartSec=2$' '^After=.*graphical-session.target' \
        '^PartOf=graphical-session.target$' '^WantedBy=graphical-session.target$' '^ExecStart=__REPO__/voice_typing/launch_daemon.sh$' \
        '^ExecStopPost=__REPO__/.venv/bin/python -m voice_typing.ducking_heal$')
  miss=""
  for p in "${pins[@]}"; do grep -qE "$p" systemd/voice-typing.service || miss="$miss $p"; done
  if [ -z "$miss" ]; then ok static unit-pins "systemd/voice-typing.service carries every PRD §4.9 + ExecStopPost pin"
  else bad static unit-pins "missing pins:$miss"; fi
  if grep -qE '^Environment=LD_LIBRARY_PATH=' systemd/voice-typing.service; then bad static unit-ldpath "baked Environment=LD_LIBRARY_PATH (goes stale on uv sync — PRD §4.4)"
  else ok static unit-ldpath "no baked Environment=LD_LIBRARY_PATH"; fi
  sed "s|__REPO__|$ROOT|g" systemd/voice-typing.service > "$SCRATCH/voice-typing.service"
  timeout 60 systemd-analyze --user verify "$SCRATCH/voice-typing.service" > "$SCRATCH/verify.txt" 2>&1; rc=$?
  out="$(grep -v '^$' "$SCRATCH/verify.txt" | head -n 8)"
  if [ $rc -eq 0 ] && [ -z "$out" ]; then ok static unit-verify "systemd-analyze --user verify: clean"
  else info static unit-verify "systemd-analyze rc=$rc output: $(trim "$out" 300)"; fi
  inst="$HOME/.config/systemd/user/voice-typing.service"
  if [ -f "$inst" ]; then
    if diff -q <(grep -vE '^\s*(#|$)' "$SCRATCH/voice-typing.service" | sed 's/[[:space:]]*$//') \
                <(grep -vE '^\s*(#|$)' "$inst" | sed 's/[[:space:]]*$//') >/dev/null 2>&1; then
      ok static unit-installed-drift "installed unit == repo unit (modulo __REPO__ substitution + comments)"
    else bad static unit-installed-drift "installed unit differs from repo unit: $(trim "$(diff <(grep -vE '^\s*(#|$)' "$SCRATCH/voice-typing.service") <(grep -vE '^\s*(#|$)' "$inst") | head -n 8)" 300)"; fi
  else skip static unit-installed-drift "no installed unit at $inst"; fi

  # 7. PRD §4.1 layout pins
  miss=""
  for f in PRD.md README.md pyproject.toml uv.lock config.toml install.sh systemd/voice-typing.service \
           voice_typing/__init__.py voice_typing/daemon.py voice_typing/recorder_host.py voice_typing/cuda_check.py \
           voice_typing/config.py voice_typing/typing_backends.py voice_typing/feedback.py voice_typing/textproc.py \
           voice_typing/ctl.py voice_typing/prefetch.py voice_typing/launch_daemon.sh tests/make_test_audio.sh \
           tests/test_feed_audio.py tests/e2e_virtual_mic.sh tests/test_textproc.py; do
    [ -f "$f" ] || miss="$miss $f"
  done
  if [ -z "$miss" ]; then ok static prd-layout "every PRD §4.1 path exists"; else bad static prd-layout "missing:$miss"; fi
  out="$(timeout 30 "$PY" -c 'import tomllib;print(" ".join(tomllib.load(open("pyproject.toml","rb"))["project"]["scripts"]))' 2>&1)"
  case "$out" in *"voicectl"*"voice-typing-daemon"*) ok static entry-points "console scripts voicectl + voice-typing-daemon declared" ;; *) bad static entry-points "$out" ;; esac

  # 8. Test assets (tests/out/*.wav: 16 kHz mono per PRD §6) — read-only format probe
  if command -v soxi >/dev/null 2>&1; then
    wout=""
    for w in tests/out/utt_simple.wav tests/out/utt_pause.wav tests/out/utt_multi.wav tests/out/utt_punct.wav; do
      if [ -f "$w" ]; then wout="$wout $(basename "$w"):$(timeout 10 soxi -r "$w" 2>/dev/null)Hz/$(timeout 10 soxi -c "$w" 2>/dev/null)ch"
      else wout="$wout $(basename "$w"):MISSING"; fi
    done
    case "$wout" in *"16000Hz/1ch"*"16000Hz/1ch"*"16000Hz/1ch"*"16000Hz/1ch"*) ok static test-assets "espeak WAV assets present, all 16 kHz mono (PRD §6):$wout" ;; *"MISSING"*) info static test-assets "generated WAVs absent (run tests/make_test_audio.sh):$wout" ;; *) bad static test-assets "unexpected WAV format:$wout" ;; esac
  else skip static test-assets "soxi not installed"; fi

  # 9. Git hygiene (acceptance #7 "everything committed"; .gitignore must never hide PRD/plan/tasks)
  hid=""
  for p in PRD.md plan tasks.json; do timeout 20 git check-ignore -q "$p" 2>/dev/null && hid="$hid $p"; done
  if [ -z "$hid" ]; then ok static gitignore-clean "PRD.md / plan / tasks.json are not git-ignored"; else bad static gitignore-clean "git-ignored:$hid"; fi
  big="$(timeout 60 bash -c 'git ls-files -z | xargs -0 du -k 2>/dev/null | sort -rn | head -n 3' | awk '$1 > 5120 {printf "%s(%dK) ", $2, $1}')"
  info static git-large-tracked "tracked files > 5 MiB: ${big:-none}"
  unt="$(grep '^??' "$GIT_BEFORE" | sed 's/^?? //' | grep -vE '^(validate\.sh|validation_report\.md|validation_result\.json)$' | tr '\n' ' ')"
  info static git-untracked "untracked paths before validation (excl. the validator's own files): ${unt:-none}"
fi

# ============================================================== Phase: unit
if want unit; then
  section "== Phase: unit (hermetic pytest — ONE FILE PER CALL under timeout; adapter suites) =="
  gpu_suites="test_feed_audio.py test_streaming.py"    # AGENTS.md: REAL-model suites → opt-in 'heavy'
  if [ -n "${VALIDATE_PYTEST_FILES:-}" ]; then  # debug aid: an explicit file list instead of the default sweep
    mapfile -t FILES < <(for f in $VALIDATE_PYTEST_FILES; do echo "tests/$f"; done)
  else
    mapfile -t FILES < <(ls tests/test_*.py | sort)
  fi
  u_start=$SECONDS; u_files=0; u_pass=0; u_fail=0; u_skip=0; u_to=0; p_sum=0; f_sum=0; s_sum=0
  daemon_line=""
  for f in "${FILES[@]}"; do
    b="$(basename "$f")"
    case " $gpu_suites " in *" $b "*) skip unit "pytest:$b" "real-model GPU suite — opt-in via VALIDATE_PHASES=heavy"; continue ;; esac
    if (( SECONDS - u_start > UNIT_BUDGET )); then skip unit "pytest:$b" "unit budget ${UNIT_BUDGET}s exhausted"; continue; fi
    u_files=$(( u_files + 1 ))
    out="$(timeout -k 20 "$PT_TIMEOUT" "$PY" -m pytest "$f" -q --tb=line -rfE -p no:cacheprovider 2>&1)"; rc=$?
    summ="$(printf '%s\n' "$out" | grep -E 'passed|failed|skipped|error|no tests ran' | tail -n 1)"
    p=0; fl=0; sk=0
    [[ "$summ" =~ ([0-9]+)\ passed ]] && p="${BASH_REMATCH[1]}"
    [[ "$summ" =~ ([0-9]+)\ (failed|errors?) ]] && fl="${BASH_REMATCH[1]}"
    [[ "$summ" =~ ([0-9]+)\ skipped ]] && sk="${BASH_REMATCH[1]}"
    p_sum=$(( p_sum + p )); f_sum=$(( f_sum + fl )); s_sum=$(( s_sum + sk ))
    if [ $rc -eq 124 ]; then u_to=$(( u_to + 1 )); bad unit "pytest:$b" "TIMED OUT after ${PT_TIMEOUT}s (AGENTS.md: a wedge, not a retry)"
    elif [ $rc -eq 0 ]; then u_pass=$(( u_pass + 1 )); ok unit "pytest:$b" "${p} passed, ${sk} skipped"
    else u_fail=$(( u_fail + 1 ))
      names="$(printf '%s\n' "$out" | grep -E '^(FAILED|ERROR) ' | sed 's/ - .*//' | head -n 12 | tr '\n' ' ')"
      bad unit "pytest:$b" "rc=$rc; ${p} passed, ${fl} failed, ${sk} skipped; $(trim "$names" 360)"; fi
    [ "$b" = "test_daemon.py" ] && daemon_line="${p} passed, ${fl} failed, ${sk} skipped"
  done
  info unit pytest-totals "files=$u_files clean=$u_pass failed=$u_fail timeouts=$u_to; tests passed=$p_sum failed=$f_sum skipped=$s_sum; wall=$(( SECONDS - u_start ))s"
  info unit baseline-daemon "tests/test_daemon.py (AGENTS.md expects a CLEAN run, 292 passed / 0 failed as of 2026-11-29): ${daemon_line:-not run}"

  if [ -n "${VALIDATE_PYTEST_FILES:-}" ]; then
    skip unit adapter-suites "subset run (VALIDATE_PYTEST_FILES) — adapter suites not run"
  else
  # Adapter suites (README "Hermetic CI and adapter suites")
  if [ -x integrations/pi/node_modules/.bin/tsc ] && command -v npm >/dev/null 2>&1; then
    out="$(cd integrations/pi && timeout 240 npm test 2>&1)"; rc=$?
    summ="$(printf '%s' "$out" | grep -E '^(#|ℹ) (tests|pass|fail|skipped) ' | tr '\n' ' ')"
    if [ $rc -eq 0 ]; then ok unit pi-npm-test "integrations/pi npm test: $(trim "$summ" 120)"
    else bad unit pi-npm-test "rc=$rc $(trim "$summ" 120) :: $(trim "$(printf '%s' "$out" | grep -E 'not ok|Error' | head -n 6)" 300)"; fi
  else skip unit pi-npm-test "integrations/pi/node_modules or npm missing"; fi
  if command -v nvim >/dev/null 2>&1; then
    out="$(timeout 200 sh integrations/neovim/tests/run.sh 2>&1)"; rc=$?
    if [ $rc -eq 0 ]; then ok unit neovim-suite "integrations/neovim tests/run.sh rc=0: $(trim "$(printf '%s' "$out" | grep -iE 'pass|ok|fail' | tail -n 3)" 200)"
    else bad unit neovim-suite "rc=$rc :: $(trim "$(printf '%s' "$out" | tail -n 10)" 400)"; fi
  else skip unit neovim-suite "nvim not installed"; fi
  if [ -f integrations/pi/test/install_smoke.sh ]; then
    out="$(timeout 150 bash integrations/pi/test/install_smoke.sh 2>&1)"; rc=$?
    if [ $rc -eq 0 ]; then ok unit pi-install-smoke "integrations/pi/test/install_smoke.sh (hermetic tmp HOME): rc=0, $(printf '%s' "$out" | grep -c '^ok:') ok-lines, last: $(printf '%s' "$out" | grep -E 'ALL GREEN|FAIL' | tail -n 1 | cut -c1-60)"
    else bad unit pi-install-smoke "rc=$rc :: $(trim "$(printf '%s' "$out" | tail -n 8)" 300)"; fi
  fi
  fi
fi

# ============================================================== Phase: ci
if want ci; then
  section "== Phase: ci (the 3 hermetic CI legs + junit gate from native-editor-hermetic.yml) =="
  leg() {  # leg NAME FILE ENV_ASSIGN SELECTOR
    local name="$1" file="$2" envs="$3" sel="$4" xml="$SCRATCH/junit-$1.xml" out rc
    out="$(env $envs timeout -k 30s 300 "$PY" -m pytest "$file" -q -k "$sel" -p no:cacheprovider -rsx --junitxml="$xml" 2>&1)"; rc=$?
    if [ $rc -eq 0 ]; then ok "ci" "$name" "rc=0 $(trim "$(printf '%s' "$out" | tail -n 1)" 100)"
    else bad "ci" "$name" "rc=$rc :: $(trim "$(printf '%s' "$out" | tail -n 6)" 400)"; fi
  }
  if ! command -v nvim >/dev/null 2>&1 || ! command -v node >/dev/null 2>&1; then
    skip ci ci-legs "nvim/node missing — CI legs 2/3 cannot run locally"
  else
    leg leg1-raw-tokenizer tests/test_prompt_engine.py "VT_NONE=1" raw_hf
    leg leg2-neovim-pty tests/test_native_editor_journeys.py "VT_NVIM_PTY=1" neovim
    leg leg3-pi-net-client tests/test_native_editor_journeys.py "VT_PI_NET=1" pi_net_client
    out="$(timeout 60 "$PY" - "$SCRATCH" <<'EOF' 2>&1
import sys, pathlib, xml.etree.ElementTree as ET
rt = pathlib.Path(sys.argv[1]); expect = {"junit-leg1-raw-tokenizer.xml": 3, "junit-leg2-neovim-pty.xml": 1, "junit-leg3-pi-net-client.xml": 1}
bad = []
for name, minimum in expect.items():
    path = rt / name
    if not path.exists():
        bad.append(f"{name}: missing"); continue
    cases = list(ET.parse(path).getroot().iter("testcase"))
    skipped = [c for c in cases if c.find("skipped") is not None]
    errors = [c for c in cases if c.find("error") is not None or c.find("failure") is not None]
    passed = len(cases) - len(skipped) - len(errors)
    if skipped or errors or passed < minimum:
        bad.append(f"{name}: passed={passed} skipped={len(skipped)} failed={len(errors)} (need >= {minimum}, 0 skipped)")
print("GATE_OK" if not bad else "GATE_FAIL " + "; ".join(bad))
EOF
)"
    if [ "$out" = "GATE_OK" ]; then ok ci junit-gate "0 skipped and >= 3/1/1 passed (CI gate replicated)"
    else bad ci junit-gate "$(trim "$out" 300)"; fi
  fi
fi

# ============================================================== Phase: cli
if want cli; then
  section "== Phase: cli (daemon-less user journeys: help, exit codes, vocabulary, config rules) =="
  CFGH="$SCRATCH/cli-cfg"; RUN="$SCRATCH/cli-run"; mkdir -p "$CFGH" "$RUN"
  (  # subshell: the private XDG env + unset desktop vars must not leak into the later phases
  export XDG_CONFIG_HOME="$CFGH" XDG_RUNTIME_DIR="$RUN"
  unset DBUS_SESSION_BUS_ADDRESS WAYLAND_DISPLAY DISPLAY HYPRLAND_INSTANCE_SIGNATURE

  # --- documented exit-code contract (README "Exit codes": 0 ok, 1 logical, 2 daemon down, 64 usage)
  cli_case() {  # cli_case ID EXPECTED_RCS DESCRIPTION CMD...
    local id="$1" rcs="$2" desc="$3"; shift 3
    local out rc
    out="$(timeout -k 5 40 "$VTCTL" "$@" 2>&1)"; rc=$?
    if printf ' %s ' "$rcs" | grep -q " $rc " && ! printf '%s' "$out" | grep -q 'Traceback'; then
      ok cli "$id" "$desc (rc=$rc)"
    else bad cli "$id" "expected rc in {$rcs}, got $rc :: $(trim "$out" 240)"; fi
    LAST_OUT="$out"; LAST_RC="$rc"
  }
  out="$(timeout -k 5 40 "$VTCTL" --help 2>&1)"; rc=$?
  miss=""
  for c in toggle hotkey start stop status quit cancel session recover vocab toggle-block toggle-stream start-block start-stream; do
    printf '%s' "$out" | grep -qw -- "$c" || miss="$miss $c"
  done
  if [ $rc -eq 0 ] && [ -z "$miss" ]; then ok cli help-14-commands "--help documents all 14 commands (README claim)"
  else bad cli help-14-commands "rc=$rc; missing from --help:${miss:-none}"; fi
  printf '%s' "$out" | grep -qE '^ *cmd +toggle \| hotkey \| start \| stop \| status \| quit \|$' \
    && info cli help-cmd-line "positional 'cmd:' help line lists only 9 of 14 commands (block/stream/vocab appear only in the epilog prose)"
  cli_case exit-64-unknown-cmd "64" "unknown command → usage error 64 (not daemon-down 2)" bogus-command
  cli_case exit-2-daemon-down "2" "daemon down → exit 2 (reserved)" status
  cli_case exit-64-copy-misuse "64" "'--copy' with a non-session command → 64" status --copy
  cli_case exit-64-start-lite "64" "legacy 'start-lite' → 64 (README upgrade note)" start-lite
  cli_case recover-daemon-down "2" "recover with the daemon down → exit 2 (daemon-down is reserved and exclusive)" recover

  # --- PRD §4.11 / README "Personal vocabulary" workflow (daemon-less, private store)
  STORE="$CFGH/voice-typing/vocabulary.json"
  cli_case vocab-empty-list "0" "vocab list on an empty store" vocab list
  cli_case vocab-add "0" "vocab add hyprland" vocab add hyprland
  [ -s "$STORE" ] && timeout 20 jq -e . "$STORE" >/dev/null 2>&1 && ok cli vocab-store-valid "store created and is valid JSON at \$XDG_CONFIG_HOME/voice-typing/vocabulary.json" \
    || bad cli vocab-store-valid "store missing or invalid JSON: $STORE"
  cli_case vocab-add-correction "0" "vocab add hyprland --instead-of Hyperland" vocab add hyprland --instead-of Hyperland
  cli_case vocab-add-profile "0" "vocab add CTranslate2 --profile linux" vocab add CTranslate2 --profile linux
  cli_case vocab-list-profile "0" "vocab list --profile linux" vocab list --profile linux
  if printf '%s' "$LAST_OUT" | grep -q 'CTranslate2' && printf '%s' "$LAST_OUT" | grep -qi 'hyprland'; then ok cli vocab-profile-inherits "named profile lists its own term AND inherits the default list"
  else bad cli vocab-profile-inherits "expected CTranslate2 + hyprland in: $(trim "$LAST_OUT" 200)"; fi
  cli_case vocab-remove-correction "0" "vocab remove hyprland --instead-of Hyperland (keeps the hint)" vocab remove hyprland --instead-of Hyperland
  out="$(timeout -k 5 40 "$VTCTL" vocab list 2>&1)"
  if printf '%s' "$out" | grep -qi 'hyprland' && ! printf '%s' "$out" | grep -q 'Hyperland'; then ok cli vocab-remove-keeps-term "term survives, correction gone"
  else bad cli vocab-remove-keeps-term "$(trim "$out" 220)"; fi
  cli_case vocab-use-linux "0" "vocab use linux" vocab use linux
  out="$(timeout -k 5 40 "$VTCTL" vocab list 2>&1)"
  printf '%s' "$out" | grep -q 'linux' && ok cli vocab-use-selected "list shows the selected profile" || bad cli vocab-use-selected "$(trim "$out" 220)"
  cli_case vocab-use-default "0" "vocab use default" vocab use default
  cli_case vocab-use-off "0" "vocab use off" vocab use off
  cli_case vocab-use-back "0" "vocab use default (restore)" vocab use default
  cli_case vocab-unknown-profile-arm "64" "arm with --vocab nope → 64 BEFORE the daemon is contacted (daemon is down here)" start --vocab nope
  cli_case vocab-known-profile-arm "2" "arm with --vocab linux validates, then reports daemon down (2)" toggle --vocab linux
  cli_case vocab-add-empty "1 64" "vocab add '' → clear error" vocab add ""
  cli_case vocab-use-unknown "1 64" "vocab use nope → clear error" vocab use nope
  cli_case vocab-remove-missing-arg "64" "vocab remove without a term → usage error 64" vocab remove
  cli_case vocab-copy-misuse "64" "vocab list --copy → 64" vocab list --copy
  # broken store must NOT be silently overwritten and must not traceback
  printf '{not json' > "$STORE"
  out="$(timeout -k 5 40 "$VTCTL" vocab list 2>&1)"; rc=$?
  if [ $rc -ne 0 ] && ! printf '%s' "$out" | grep -q 'Traceback' && [ "$(cat "$STORE")" = '{not json' ]; then
    ok cli vocab-broken-store "malformed store: clear non-traceback error (rc=$rc), store left byte-identical"
  else bad cli vocab-broken-store "rc=$rc; traceback or store rewritten: $(trim "$out" 200)"; fi
  cli_case vocab-broken-add "1 64" "vocab add on a malformed store is refused (no silent overwrite)" vocab add zzzterm
  [ "$(cat "$STORE")" = '{not json' ] && ok cli vocab-broken-untouched "refused add left the malformed store untouched" || bad cli vocab-broken-untouched "store was rewritten"
  rm -f "$STORE"

  # --- every documented config-rejection rule (README "Configuration", "bulk delivery retired")
  out="$(timeout 120 "$PY" - "$ROOT" "$SCRATCH" <<'EOF' 2>&1
import os, sys, pathlib, dataclasses
sys.path.insert(0, sys.argv[1])
from voice_typing import config as C
repo = pathlib.Path(os.path.join(sys.argv[1], "config.toml")).read_text()
tmp = pathlib.Path(sys.argv[2]) / "cfg-case.toml"
rows = []
def run(name, text, expect):
    tmp.write_text(text, encoding="utf-8")
    try:
        cfg = C.VoiceTypingConfig.load(tmp)
        got = ("ok", None)
    except Exception as e:  # noqa: BLE001
        got = ("raises", type(e).__name__, str(e))
    good = False; detail = ""
    if expect[0] == "ok":
        good = got[0] == "ok" and (expect[1] is None or expect[1](cfg))
        detail = "" if good else f"expected ok, got {got}"
    else:
        good = got[0] == "raises" and (expect[1] is None or got[1] == expect[1]) and (expect[2] is None or expect[2].lower() in got[2].lower())
        detail = "" if good else f"expected {expect[1]}, got {got[0]} {got[1] if len(got) > 1 else ''}: {got[2][:120] if len(got) > 2 else ''}"
    rows.append(("PASS" if good else "FAIL", name, detail))
import re
def mut(text, key, value):  # replace the value of the FIRST `key = ...` line (inline comment included)
    new, n = re.subn(rf"(?m)^(\s*{re.escape(key)}\s*=\s*).*$", rf"\g<1>{value}", text, count=1)
    assert n == 1, f"key not found in repo config.toml: {key}"
    return new
run("repo-config-loads", repo, ("ok", None))
run("bulk-text-migration-error", mut(repo, "delivery", '"bulk-text"'), ("raises", "ValueError", None))
run("unknown-key", repo.replace("[asr]", "[asr]\nno_such_key = 1"), ("raises", "TypeError", "no_such_key"))
run("unknown-section", repo + "\n[no_such_section]\nx = 1\n", ("raises", "TypeError", None))
run("duration-string", mut(repo, "auto_stop_idle_seconds", '"thirty"'), ("raises", "TypeError", None))
run("device-number", mut(repo, "device", "123"), ("raises", "TypeError", None))
run("backend-typo", mut(repo, "backend", '"wtyp"'), ("raises", "ValueError", None))
run("device-typo", mut(repo, "device", '"gpu"'), ("raises", "ValueError", None))
run("legacy-tmux-alias", mut(repo, "backend", '"tmux"'), ("ok", lambda c: c.output.backend == "ydotool"))
run("pane-seed-needs-auto", mut(repo, "tmux_pane_seed", "true"), ("raises", "ValueError", None))
run("pane-seed-string-bool", mut(repo, "tmux_pane_seed", '"false"'), ("raises", "TypeError", None))
run("quoted-bool-append-space", mut(repo, "append_space", '"false"'), ("raises", "TypeError", None))
run("quoted-bool-graceful-stop", mut(repo, "graceful_stop", '"false"'), ("raises", "TypeError", None))
run("negative-duration", mut(repo, "lite_post_speech_silence_duration", "-1"), ("raises", "ValueError", None))
run("nan-duration", mut(repo, "lite_post_speech_silence_duration", "nan"), ("raises", "ValueError", None))
run("duck-pct-range", mut(repo, "duck_volume_pct", "101"), ("raises", "ValueError", None))
run("min-chars-negative", mut(repo, "min_chars", "-1"), ("raises", "ValueError", None))
run("min-chars-string", mut(repo, "min_chars", '"2"'), ("raises", "TypeError", None))
run("state-file-number", mut(repo, "state_file", "123"), ("raises", "TypeError", None))
run("compute-type-typo", mut(repo, "compute_type", '"fp16"'), ("raises", "ValueError", None))
run("language-typo", mut(repo, "language", '"zzz"'), ("raises", "ValueError", None))
run("stream-chunks-typo", mut(repo, "stream_chunks", '"letter"'), ("raises", "ValueError", None))
run("keypress-action-typo", mut(repo, "keypress_action", '"halt"'), ("raises", None, None))
run("duck-mode-typo", mut(repo, "duck_mode", '"pause"'), ("raises", None, None))
run("cancel-devices-string", mut(repo, "devices", '"/dev/input/event3"'), ("raises", None, None))
d = C.VoiceTypingConfig()
want = {"output.backend": "wtype", "output.streaming": True, "output.delivery": "stream-edit", "asr.graceful_stop": False,
        "cancel.keypress_action": "disarm", "audio.duck_mode": "mpris", "asr.lite_model": "small.en", "asr.context_prompt": True}
vals = {"output.backend": d.output.backend, "output.streaming": d.output.streaming, "output.delivery": d.output.delivery,
        "asr.graceful_stop": d.asr.graceful_stop, "cancel.keypress_action": d.cancel.keypress_action,
        "audio.duck_mode": d.audio.duck_mode, "asr.lite_model": d.asr.lite_model, "asr.context_prompt": d.asr.context_prompt}
diff = {k: (vals[k], v) for k, v in want.items() if vals[k] != v}
rows.append(("PASS" if not diff else "FAIL", "built-in-defaults", "" if not diff else str(diff)))
for sev, name, detail in rows:
    print(f"CASE\t{sev}\t{name}\t{detail}")
EOF
)"
  n_cfg=0
  while IFS=$'\t' read -r tag sev name detail; do
    [ "$tag" = "CASE" ] || continue
    n_cfg=$(( n_cfg + 1 ))
    if [ "$sev" = "PASS" ]; then ok cli "config:$name" "$(trim "${detail:-as documented}" 160)"; else bad cli "config:$name" "$(trim "$detail" 300)"; fi
  done <<< "$out"
  # PRD §4.5's sample places graceful_stop under [output] while §4.2/README say asr.graceful_stop
  out="$(timeout 60 "$PY" - "$ROOT" "$SCRATCH" <<'EOF' 2>&1
import sys, pathlib, re
sys.path.insert(0, sys.argv[1])
from voice_typing import config as C
repo = pathlib.Path(sys.argv[1], "config.toml").read_text()
text = re.sub(r"graceful_stop = false[^\n]*\n", "", repo)   # drop it from [asr]
text = text.replace("[output]", '[output]\ngraceful_stop = false   # PRD §4.5 sample placement', 1)
p = pathlib.Path(sys.argv[2], "cfg-prd-sample.toml"); p.write_text(text)
try:
    C.VoiceTypingConfig.load(p); print("ACCEPTED")
except Exception as e:
    print(f"REJECTED {type(e).__name__}: {str(e)[:120]}")
EOF
)"
  case "$out" in
    REJECTED*) info cli config-prd-sample-section "PRD §4.5 sample puts graceful_stop under [output]; code follows §4.2/README ([asr]) — the PRD sample placement is $out" ;;
    *) ok cli config-prd-sample-section "PRD §4.5 sample placement of graceful_stop loads" ;;
  esac
  )
fi

# ============================================================== Phase: e2e
if want e2e; then
  section "== Phase: e2e (REAL daemon + REAL voicectl; scripted recorder host; no mic/model/GPU/typing) =="

  # The scripted recorder host: the daemon's REAL socket/state/loop with only the ASR child replaced.
  # Events arrive over a FIFO as JSON lines: {"kind":"partial"|"speech","text":...} (delivered only
  # while the mic is on, like the real child) and {"kind":"final","text":...} (ALWAYS delivered —
  # a final racing a disarm must still be dropped by the daemon's listening gate, PRD acceptance #4).
  cat > "$SCRATCH/fake_daemon.py" <<'PYEOF'
import json, logging, os, sys, threading, time

ROOT = os.environ["VT_E2E_ROOT"]; FIFO = os.environ["VT_E2E_FIFO"]
PIDFILE = os.environ["VT_E2E_PIDFILE"]; RCFILE = os.environ["VT_E2E_RCFILE"]
CAP = int(os.environ.get("VT_E2E_LOG_CAP", "262144"))


class Capped:
    """Bounded stream sink (AGENTS.md Rule 3): discards everything past CAP bytes."""
    def __init__(self, raw, cap): self._raw, self._left = raw, cap
    def write(self, s):
        if self._left > 0:
            n = min(len(s), self._left); self._left -= n
            self._raw.write(s[:n])
        return len(s)
    def flush(self):
        try: self._raw.flush()
        except Exception: pass
    def isatty(self): return False
    def fileno(self): return self._raw.fileno()
    @property
    def encoding(self): return "utf-8"


sys.stderr = Capped(sys.stderr, CAP)
sys.stdout = Capped(sys.stdout, CAP)
with open(PIDFILE, "w") as fh: fh.write(str(os.getpid()))
sys.path.insert(0, ROOT)
import voice_typing.daemon as d  # noqa: E402


class ScriptHost:
    """RecorderHost stand-in: the daemon-facing surface + the child's VAD phase relay.

    Mirrors recorder_host._dispatch: a 'speech' event is on_vad_start -> feedback phase
    'speaking'; a 'final' follows on_vad_stop -> phase 'listening' BEFORE on_final runs; an
    explicit {"kind":"vad","phase":...} replays any other VAD transition. Patches/speech are
    delivered only while the mic is on (like the real child); a FINAL is always delivered."""
    def __init__(self, cfg, feedback, latency, on_final, on_partial, on_speech, *a, **k):
        self.device = {"device": "cpu", "compute_type": "int8", "model": "fake.en"}
        self.feedback = feedback
        self._cb_final, self._cb_partial, self._cb_speech = on_final, on_partial, on_speech
        self._alive = False; self.mic_on = False; self._final_evt = threading.Event()
        self.counts = {"spawn": 0, "text": 0, "abort": 0, "cancel": 0}
    def spawn(self, timeout=180.0):
        self.counts["spawn"] += 1; self._alive = True
        threading.Thread(target=self._reader, daemon=True, name="vt-e2e-reader").start()
        return True
    @property
    def is_alive(self): return self._alive
    @property
    def pid(self): return os.getpid()
    def set_microphone(self, on): self.mic_on = bool(on)
    def abort(self): self.counts["abort"] += 1; self._final_evt.set()
    def cancel(self): self.counts["cancel"] += 1; self.abort()
    def consume_cancel_mark(self): return False
    def text(self, on_final):
        self.counts["text"] += 1; self._cb_final = on_final
        self._final_evt.clear()
        while not self._final_evt.wait(0.2):
            if not self._alive: return
    def stop(self, timeout=5.0): self._alive = False; self._final_evt.set()
    def _reader(self):
        while self._alive:
            try:
                with open(FIFO, "rb") as fh:
                    for raw in fh:
                        try: ev = json.loads(raw.decode("utf-8", "replace"))
                        except ValueError: continue
                        kind = ev.get("kind")
                        try:  # mirrors recorder_host._read_loop: a dispatch error is logged + ignored
                            if kind == "final":
                                if self.mic_on: self.feedback.set_phase("listening")
                                self._cb_final(str(ev.get("text", "")))
                            elif self.mic_on and kind == "partial": self._cb_partial(str(ev.get("text", "")))
                            elif self.mic_on and kind == "speech":
                                self.feedback.set_phase("speaking"); self._cb_speech()
                            elif self.mic_on and kind == "vad": self.feedback.set_phase(str(ev.get("phase", "listening")))
                        except Exception:  # noqa: BLE001
                            logging.getLogger("vt_e2e.reader").exception("recorder host reader: dispatch error for %r (ignored)", kind)
                        if kind == "final": self._final_evt.set()
            except OSError:
                time.sleep(0.05)


_orig = d.VoiceTypingDaemon.__init__
def _patched(self, cfg, feedback, *a, **k):
    k.setdefault("host_factory", lambda *aa, **kk: ScriptHost(*aa, **kk))
    _orig(self, cfg, feedback, *a, **k)
d.VoiceTypingDaemon.__init__ = _patched
rc = d.main()
with open(RCFILE, "w") as fh: fh.write(str(rc))
sys.exit(rc)
PYEOF

  cat > "$SCRATCH/wedge_server.py" <<'PYEOF'
# A control socket that ACCEPTS and never replies (a wedged daemon): bounds the client-side guard.
import socket, sys, time
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); srv.bind(sys.argv[1]); srv.listen(4); srv.settimeout(1)
end = time.time() + 60
while time.time() < end:
    try:
        c, _ = srv.accept()
        try: c.recv(4096)
        except OSError: pass
    except socket.timeout:
        pass
PYEOF

  write_daemon_config() {  # backend=null, duck off, no toasts, no evdev, no auto-stop/unload
    cat > "$1" <<TOML   # unquoted delimiter: only ${VALIDATE_E2E_LOG_LEVEL} is expanded (debug aid)
[asr]
lite_model = "small.en"
lite_post_speech_silence_duration = 0.8
context_prompt = true
realtime_processing_pause = 0.15
auto_stop_idle_seconds = 0.0
auto_unload_idle_seconds = 0.0

[output]
backend = "null"
append_space = true
streaming = true

[cancel]
keypress_action = "disarm"
on_backspace = false

[feedback]
state_file = ""
hypr_notify = false
notify_on_final = false

[filter]
min_chars = 2

[log]
level = "${VALIDATE_E2E_LOG_LEVEL:-INFO}"

[audio]
duck_mode = "off"
TOML
  }

  (
    export HOME="$SCRATCH/home"; mkdir -p "$HOME"
    unset DBUS_SESSION_BUS_ADDRESS WAYLAND_DISPLAY DISPLAY HYPRLAND_INSTANCE_SIGNATURE TMUX
    vt() { timeout -k 5 30 "$VTCTL" "$@"; }                    # AGENTS.md: voicectl ALWAYS under timeout
    vtq() { timeout -k 5 30 "$VTCTL" status >/dev/null 2>&1; }  # quiet readiness poll
    inject() {  # inject KIND [TEXT] -> FIFO (bounded write; fails if the reader is gone)
      local json
      if [ "$1" = "vad" ]; then json="$("$PY" -c 'import json,sys; print(json.dumps({"kind": "vad", "phase": sys.argv[1]}))' "${2:-listening}")"
      else json="$("$PY" -c 'import json,sys; print(json.dumps({"kind": sys.argv[1], "text": sys.argv[2] if len(sys.argv) > 2 else ""}))' "$1" "${2:-}")"; fi
      timeout -k 2 10 bash -c 'printf "%s\n" "$1" > "$2"' _ "$json" "$FIFO"
    }
    dpid() { cat "$SCRATCH/$1/pid" 2>/dev/null; }
    dalive() { local p; p="$(dpid "$1")"; [ -n "$p" ] && kill -0 "$p" 2>/dev/null; }
    dlog() { tail -n "${2:-12}" "$SCRATCH/$1/daemon.log" 2>/dev/null | cut -c1-200; }
    rewinds() { grep -c 'streaming rewind:' "$SCRATCH/fake/daemon.log" 2>/dev/null || true; }   # count of rewind ops the engine logged
    sandbox() {  # sandbox TAG -> fresh runtime/config dirs + config; sets RUN/CFGH/STATE/SOCK
      RUN="$SCRATCH/$1/run"; CFGH="$SCRATCH/$1/cfg"
      mkdir -p "$RUN/voice-typing" "$CFGH/voice-typing"; chmod 700 "$RUN/voice-typing"
      write_daemon_config "$CFGH/voice-typing/config.toml"
      STATE="$RUN/voice-typing/state.json"; SOCK="$RUN/voice-typing/control.sock"
      export XDG_RUNTIME_DIR="$RUN" XDG_CONFIG_HOME="$CFGH"
    }
    boot() {  # boot TAG  (detached, new session; pid/rc files written by the launcher)
      local tag="$1"
      rm -f "$SCRATCH/$tag/pid" "$SCRATCH/$tag/rc"
      # Launched from a NESTED subshell so the daemon is never a job of this shell (no 'Killed'
      # banners); its pid arrives via the pidfile and teardown goes through $PIDS (EXIT trap).
      ( VT_E2E_ROOT="$ROOT" VT_E2E_FIFO="$FIFO" VT_E2E_PIDFILE="$SCRATCH/$tag/pid" VT_E2E_RCFILE="$SCRATCH/$tag/rc" \
        VT_E2E_LOG_CAP="$LOG_CAP" setsid "$PY" "$SCRATCH/fake_daemon.py" > "$SCRATCH/$tag/daemon.log" 2>&1 < /dev/null & )
      until_ok 20 bash -c "[ -s '$SCRATCH/$tag/pid' ]" || return 1
      local p; p="$(dpid "$tag")"; [ -n "$p" ] && echo "$p" >> "$PIDS"; dalive "$tag"
    }
    wait_gone() {  # wait_gone TAG SECS -> 0 once the process exited
      local end=$(( SECONDS + $2 ))
      while dalive "$1"; do (( SECONDS >= end )) && return 1; sleep 0.25; done; return 0
    }
    st() { jq -r "$1" "$STATE" 2>/dev/null; }
    phase_is() { vt status 2>/dev/null | grep -qxE "phase: $1"; }
    T="fake"; sandbox "$T"
    FIFO="$SCRATCH/events.fifo"; mkfifo "$FIFO"

    # ---- A2 (pre-boot): a STALE socket left by a crashed previous run must not block startup
    timeout 20 "$PY" -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.close()' "$SOCK"
    if boot "$T" && until_ok 20 vtq; then ok e2e boot "daemon boots over a STALE socket file and answers status within 20s"
    else bad e2e boot "daemon did not come up / stale socket not recovered :: $(trim "$(dlog "$T" 12)" 400)"; fi
    mode="$(stat -c '%a' "$RUN/voice-typing" 2>/dev/null)"; [ "$mode" = "700" ] && ok e2e socket-dir-perms "runtime dir mode 0700" || bad e2e socket-dir-perms "runtime dir mode ${mode:-?} (PRD §4.2: mkdir 0700)"
    [ -S "$SOCK" ] && ok e2e socket-bound "control.sock is a live socket at \$XDG_RUNTIME_DIR/voice-typing/control.sock" || bad e2e socket-bound "no socket at $SOCK"

    # ---- A1: boot state = un-armed, unloaded (PRD §4.9, acceptance #6)
    out="$(vt status 2>&1)"; rc=$?
    if [ $rc -eq 0 ] && printf '%s' "$out" | grep -qxE 'listening: off' && printf '%s' "$out" | grep -qxE 'phase: unloaded' \
       && printf '%s' "$out" | grep -qxE 'mode: lite' && [ "$(st '.models_loaded')" = "false" ]; then
      ok e2e boot-unarmed "boot: listening off, phase unloaded, models_loaded false, mode lite"
    else bad e2e boot-unarmed "rc=$rc :: $(trim "$out" 300) :: models_loaded=$(st '.models_loaded')"; fi

    # ---- A3: protocol shapes (PRD §4.2 #3)
    j="$(timeout -k 5 20 "$PY" -c 'import json,socket,sys; s=socket.socket(socket.AF_UNIX); s.settimeout(10); s.connect(sys.argv[1]); s.sendall((json.dumps({"cmd":sys.argv[2]})+"\n").encode()); print(s.recv(65536).decode().split("\n")[0])' "$SOCK" status 2>&1)"
    miss=""
    for k in ok listening partial uptime_s mode; do printf '%s' "$j" | jq -e "has(\"$k\")" >/dev/null 2>&1 || miss="$miss $k"; done
    [ -z "$miss" ] && ok e2e protocol-status "status reply carries ok/listening/partial/uptime_s/mode" || bad e2e protocol-status "missing keys:${miss:-?} :: $(trim "$j" 200)"
    j="$(timeout -k 5 20 "$PY" -c 'import json,socket,sys; s=socket.socket(socket.AF_UNIX); s.settimeout(10); s.connect(sys.argv[1]); s.sendall((json.dumps({"cmd":sys.argv[2]})+"\n").encode()); print(s.recv(65536).decode().split("\n")[0])' "$SOCK" no-such-cmd 2>&1)"
    if printf '%s' "$j" | jq -e '.ok == false and (.error | type == "string")' >/dev/null 2>&1; then ok e2e protocol-unknown-cmd "unknown cmd -> {ok:false,error:...}"
    else bad e2e protocol-unknown-cmd "$(trim "$j" 200)"; fi

    # ---- A4..A7: README "First run" — arm, watch live partials, commit, all via the state file
    out="$(vt toggle 2>&1)"; rc=$?
    if [ $rc -eq 0 ] && [ "$(st '.listening')" = "true" ] && [ "$(st '.models_loaded')" = "true" ]; then
      ok e2e arm "voicectl toggle -> listening on (state.json mirrors; models_loaded true)"
    else bad e2e arm "rc=$rc :: $(trim "$out" 240) :: listening=$(st '.listening')"; fi
    inject vad listening     # the real child's on_vad_detect_start once the mic is open
    phase_is listening && ok e2e phase-listening "VAD relay -> phase listening while armed" || bad e2e phase-listening "phase=$(vt status 2>/dev/null | grep '^phase:')"
    inject speech; inject partial "Hello there"          # decoder partials arrive capitalized
    if until_ok 5 bash -c "jq -e '.partial == \"Hello there\"' '$STATE' >/dev/null 2>&1"; then ok e2e partial-live "state.json partial mirrors the live typed tail within 5s"
    else bad e2e partial-live "partial=$(st '.partial') :: $(trim "$(dlog "$T" 8)" 300)"; fi
    printf '%s' "$(vt status 2>/dev/null)" | grep -qxE 'phase: speaking' && ok e2e phase-speaking "phase -> speaking while a fragment is pending" || info e2e phase-speaking "phase while pending: $(vt status 2>/dev/null | grep '^phase:')"
    sleep 0.2                                                   # respect the documented >=10 Hz state-file throttle
    rew0="$(rewinds)"
    inject partial "Hello there friend"
    if until_ok 5 bash -c "jq -e '.partial == \"Hello there friend\"' '$STATE' >/dev/null 2>&1" && [ "$(rewinds)" = "$rew0" ]; then ok e2e partial-extend "partial extension lands in state.json with ZERO rewinds (T8a: pure extension types only the delta)"
    else bad e2e partial-extend "partial='$(st '.partial')' rewinds $(rewinds) (was $rew0) :: log: $(trim "$(dlog "$T" 8)" 400)"; fi
    inject final "Hello there friend."
    if until_ok 5 bash -c "jq -e '.last_final == \"Hello there friend.\"' '$STATE' >/dev/null 2>&1"; then ok e2e commit "final commits: last_final recorded (PRD §4.6)"
    else bad e2e commit "last_final='$(st '.last_final')' :: $(trim "$(dlog "$T" 8)" 300)"; fi
    [ "$(rewinds)" = "$rew0" ] && ok e2e commit-extends-no-rewind "a commit that only EXTENDS the typed tail rewinds nothing (T8b)" \
      || bad e2e commit-extends-no-rewind "commit rewound the tail for a pure extension: log: $(trim "$(dlog "$T" 6)" 300)"
    [ "$(st '.partial')" = "Hello there friend." ] && ok e2e commit-partial-overwrite "record_final writes the committed text back into partial (PRD §4.6)" \
      || info e2e commit-partial-overwrite "partial after commit: '$(st '.partial')' (PRD §4.6: overwritten with the committed text)"

    # ---- A8: session never prints a moving draft
    out="$(vt session 2>/dev/null)"; rc=$?; err="$(vt session 2>&1 >/dev/null)"
    if [ $rc -eq 1 ]; then
      if [ -z "$(printf '%s' "$out" | tr -d '[:space:]')" ]; then ok e2e session-draft-refused "session during an open session -> exit 1, empty stdout; stderr: $(trim "$err" 100)"
      else info e2e session-draft-refused "session during an open session -> exit 1, but the error line is on STDOUT (not stderr): stdout='$(trim "$out" 100)' stderr='$(trim "$err" 60)' — a 'voicectl session | <clipboard tool>' pipeline would copy the error text"; fi
    else bad e2e session-draft-refused "rc=$rc stdout='$(trim "$out" 160)'"; fi

    # ---- A9: cancel rewinds the pending fragment and keeps the mic hot
    inject partial "scratch this"; sleep 0.5
    out="$(vt cancel 2>&1)"; rc=$?
    ph="$(vt status 2>/dev/null | grep '^phase:' | awk '{print $2}')"
    if [ $rc -eq 0 ] && [ "$(st '.listening')" = "true" ] && { [ "$ph" = "listening" ] || [ "$ph" = "speaking" ]; }; then ok e2e cancel "voicectl cancel: exit 0, still listening (phase $ph)"
    else bad e2e cancel "rc=$rc :: $(trim "$out" 240) :: listening=$(st '.listening')"; fi
    [ "$(st '.partial')" = "" ] && ok e2e cancel-rewind "pending fragment rewound (partial cleared)" || info e2e cancel-rewind "partial after cancel: '$(st '.partial')'"

    # ---- A10: stop is immediate; phase returns to idle (loaded, disarmed)
    t0=$SECONDS; out="$(vt stop 2>&1)"; rc=$?; dt=$(( SECONDS - t0 ))
    if [ $rc -eq 0 ] && [ "$(st '.listening')" = "false" ] && phase_is idle && [ "$(st '.models_loaded')" = "true" ]; then
      ok e2e stop "voicectl stop -> listening off, phase idle, models stay resident (${dt}s)"
    else bad e2e stop "rc=$rc :: $(trim "$out" 240) :: phase=$(vt status 2>/dev/null | grep '^phase:')"; fi

    # ---- A19: a final racing the disarm is DROPPED (acceptance #4: nothing while toggled off)
    inject final "LATE FINAL MUST NOT LAND"; sleep 1
    [ "$(st '.last_final')" = "Hello there friend." ] && ok e2e late-final-dropped "final delivered after disarm is not recorded" \
      || bad e2e late-final-dropped "last_final became '$(st '.last_final')' while disarmed"

    # ---- A11: session prints the completed session exactly as delivered
    out="$(vt session 2>&1)"; rc=$?
    if [ $rc -eq 0 ] && [ "$out" = "Hello there friend." ]; then ok e2e session-completed "session prints exactly the completed dictation, no newline"
    else bad e2e session-completed "rc=$rc out='$(printf '%s' "$out" | od -c | head -n 2 | tr -s ' ' | tr '\n' ' ')'"; fi
    out="$(vt session --copy 2>&1)"; rc=$?     # no Wayland display here: wl-copy cannot reach a compositor => clean failure, clipboard untouched
    if [ $rc -eq 1 ] && ! printf '%s' "$out" | grep -q Traceback; then ok e2e session-copy-fail-clean "session --copy without a Wayland display fails cleanly (rc=1), clipboard untouched: $(trim "$out" 120)"
    else bad e2e session-copy-fail-clean "rc=$rc :: $(trim "$out" 200)"; fi
    out="$(vt recover 2>&1)"; rc=$?; out2="$(vt recover 00000000-0000-4000-8000-000000000000 2>&1)"; rc2=$?
    if [ $rc -eq 1 ] && [ $rc2 -eq 1 ] && ! printf '%s%s' "$out" "$out2" | grep -q Traceback; then ok e2e recover-none "recover with no native session (latest + unknown id) → exit 1, no traceback: $(trim "$out" 100) / $(trim "$out2" 100)"
    else bad e2e recover-none "rc=$rc/$rc2 :: $(trim "$out $out2" 240)"; fi

    # ---- P (streaming probes, PRD §4.2quater rule 1 + §4.6): a second arm session on the warm host
    out="$(vt toggle 2>&1)"; rc=$?
    if [ $rc -eq 0 ] && [ "$(st '.listening')" = "true" ]; then ok e2e rearm-instant "re-arm on the resident host (rc=0)"; else bad e2e rearm-instant "rc=$rc :: $(trim "$out" 200)"; fi
    # P1 — mid-utterance REVISION is debounced (>= 2 s of sustained divergence), then ONE minimal rewind
    rew0="$(rewinds)"; inject speech; inject partial "the quick brown"
    until_ok 5 bash -c "jq -e '.partial == \"the quick brown\" or .partial == \" the quick brown\"' '$STATE' >/dev/null 2>&1" || info e2e p1-setup "partial='$(st '.partial')'"
    p1="$(st '.partial')"; tlen="${#p1}"; sep=0
    case "$p1" in " "*) sep=1; info e2e lead-separator "first fragment of the new session leads with the lazy continuation separator (Rev 3c)" ;; esac
    info e2e p1-tail "typed tail before the divergent partial: '$p1' (${tlen} chars)"
    inject partial "a completely different phrase"; sleep 0.6
    if [ "$(rewinds)" = "$rew0" ]; then ok e2e revision-debounced "fresh divergence (0.6 s): NO rewind yet — extend-only while the divergence is young"
    else bad e2e revision-debounced "rewound a fresh divergence: $(trim "$(dlog "$T" 4)" 240)"; fi
    sleep 2.2; inject partial "a completely different phrase now"
    until_ok 5 bash -c "jq -e '.partial == \"a completely different phrase now\" or .partial == \" a completely different phrase now\"' '$STATE' >/dev/null 2>&1" || true
    p1b="$(st '.partial')"; lastrew="$(grep 'streaming rewind:' "$SCRATCH/$T/daemon.log" | tail -n 1 | sed 's/^[^:]*: //')"
    want="$([ $sep = 1 ] && printf ' ')a completely different phrase now"
    if [ "$p1b" = "$want" ] && [ "$(rewinds)" -gt "$rew0" ]; then
      ok e2e revision-after-debounce "sustained divergence (>= 2 s): one correction lands, tail '$p1b'"
    else bad e2e revision-after-debounce "partial='$p1b' (wanted '$want') rewinds $rew0->$(rewinds)"; fi
    # zero common prefix => the rewind deletes the WHOLE pending tail (the synthesized separator, if any, is KEPT)
    grep -q "streaming rewind: $(( tlen - sep )) char(s) (tail was ${tlen})" "$SCRATCH/$T/daemon.log" && ok e2e revision-minimal-diff "the rewind deleted EXACTLY the engine's own pending tail ($(( tlen - sep )) of $tlen chars; separator kept=$sep) — the Rev 3 accounting invariant" \
      || bad e2e revision-minimal-diff "expected 'streaming rewind: $(( tlen - sep )) char(s) (tail was ${tlen})'; last: $lastrew"
    inject final "A completely different phrase now."
    until_ok 5 bash -c "jq -e '.last_final == \"A completely different phrase now.\"' '$STATE' >/dev/null 2>&1" && ok e2e revision-commit "the diverged utterance commits" || bad e2e revision-commit "last_final='$(st '.last_final')'"
    # P2 — case-form correction at commit (observation): a tail whose CASE differs from the final
    rew1="$(rewinds)"; inject partial "lower case tail"; sleep 0.2; inject final "Lower case tail."
    until_ok 5 bash -c "jq -e '.last_final == \"Lower case tail.\"' '$STATE' >/dev/null 2>&1" && ok e2e commit-case-form "case-differing final commits" || bad e2e commit-case-form "last_final='$(st '.last_final')'"
    lastrew="$(grep 'streaming rewind:' "$SCRATCH/$T/daemon.log" | tail -n 1 | sed 's/^[^:]*: //')"
    case "$(( $(rewinds) - rew1 ))" in
      0) info e2e commit-case-form-rewind "case-only difference at commit: no rewind" ;;
      *) info e2e commit-case-form-rewind "case-only difference at commit (tail 'lower case tail' vs final 'Lower case tail.'): WHOLE-TAIL rewind — '$lastrew' — by design (streaming.commit: 'the screen must show the guarded target, never a stale case form'), while PRD §4.2quater #2 says only the diverging suffix is ever rewound" ;;
    esac
    # P3 — state-file throttle (observation): two partials < 100 ms apart; does state.json lag the live tail?
    inject partial "throttle one"; inject partial "throttle one two"; sleep 0.6
    mem="$(vt status 2>/dev/null | grep '^partial:' | sed 's/^partial: //')"
    if [ "$mem" = "$(st '.partial')" ]; then ok e2e state-throttle-consistent "state.json partial == voicectl status partial after back-to-back partials"
    else info e2e state-throttle-consistent "back-to-back partials: voicectl status shows '$mem' but state.json still shows '$(st '.partial')' — Feedback.update_partial is a DROP-style 10 Hz throttle (no trailing-edge flush); the file catches up only at the next event"; fi
    inject final "Throttle one two."
    until_ok 5 bash -c "jq -e '.last_final == \"Throttle one two.\"' '$STATE' >/dev/null 2>&1" && ok e2e probe-commit "final after back-to-back partials commits" || bad e2e probe-commit "last_final='$(st '.last_final')'"
    vt stop >/dev/null 2>&1
    out="$(vt session 2>/dev/null)"; rc=$?
    info e2e session-multi-final "multi-final session output (rc=$rc): '$(trim "$out" 200)'"

    # ---- A13..A18: the rest of the documented command surface
    out="$(vt toggle-block 2>&1)"; rc=$?
    if [ $rc -eq 0 ] && [ "$(st '.listening')" = "true" ] && vt status 2>/dev/null | grep -qxE 'output: block'; then ok e2e toggle-block "toggle-block arms in BLOCK mode (status: output: block)"
    else bad e2e toggle-block "rc=$rc :: $(trim "$out" 200) :: $(vt status 2>/dev/null | grep '^output:')"; fi
    inject partial "block must not type me"; sleep 0.7
    inject final "Block final."; until_ok 5 bash -c "jq -e '.last_final == \"Block final.\"' '$STATE' >/dev/null 2>&1" \
      && ok e2e block-final "block mode commits an accepted final through the same path" || bad e2e block-final "last_final='$(st '.last_final')'"
    vt stop >/dev/null 2>&1
    out="$(vt toggle-stream 2>&1)"; rc=$?
    if [ $rc -eq 0 ] && vt status 2>/dev/null | grep -qxE 'output: stream'; then ok e2e toggle-stream "toggle-stream arms in STREAM mode"
    else bad e2e toggle-stream "rc=$rc :: $(trim "$out" 200)"; fi
    vt stop >/dev/null 2>&1
    out="$(vt toggle-lite 2>&1)"; rc=$?; lit="$(st '.listening')"; vt stop >/dev/null 2>&1
    if [ $rc -eq 0 ] && [ "$lit" = "true" ]; then ok e2e toggle-lite-alias "deprecated 'toggle-lite' still arms (README upgrade note)"
    else bad e2e toggle-lite-alias "rc=$rc listening=$lit :: $(trim "$out" 200)"; fi
    out="$(vt start 2>&1)"; rc1=$?; out2="$(vt start 2>&1)"; rc2=$?; lit="$(st '.listening')"
    if [ $rc1 -eq 0 ] && [ $rc2 -eq 0 ] && [ "$lit" = "true" ]; then ok e2e start-idempotent "start arms only; a second start never disarms"
    else bad e2e start-idempotent "rc=$rc1/$rc2 listening=$lit :: $(trim "$out $out2" 240)"; fi
    out="$(vt cancel 2>&1)"; rc3=$?
    if [ $rc3 -eq 0 ] && [ "$(st '.listening')" = "true" ]; then ok e2e cancel-noop "cancel with nothing in flight is a no-op (still listening)"
    else bad e2e cancel-noop "rc=$rc3 listening=$(st '.listening') :: $(trim "$out" 200)"; fi
    out="$(vt hotkey 2>&1)"; rc=$?; hk_listening="$(st '.listening')"; vt stop >/dev/null 2>&1
    if { [ $rc -eq 0 ] || [ $rc -eq 1 ]; } && ! printf '%s' "$out" | grep -q Traceback; then ok e2e hotkey-no-compositor "hotkey with no compositor/nvim: clean rc=$rc, no traceback: $(trim "$out" 140)"
    else bad e2e hotkey-no-compositor "rc=$rc :: $(trim "$out" 240)"; fi
    out="$(vt toggle --vocab default 2>&1)"; rc=$?; lit="$(st '.listening')"; vt stop >/dev/null 2>&1
    if [ $rc -eq 0 ] && [ "$lit" = "true" ]; then ok e2e arm-vocab-profile "--vocab <known profile> arms"
    else bad e2e arm-vocab-profile "rc=$rc listening=$lit :: $(trim "$out" 200)"; fi
    out="$(vt toggle --vocab nope 2>&1)"; rc=$?
    [ $rc -eq 64 ] && ok e2e arm-vocab-unknown "--vocab nope -> 64 against a LIVE daemon" || bad e2e arm-vocab-unknown "rc=$rc :: $(trim "$out" 200)"

    # ---- --context-stdin (PRD §4.8.1 A): the scripted host has no prompt executor — robustness only
    out="$(printf 'The quick brown fox' | vt start --context-stdin 2>&1)"; rc=$?; lit="$(st '.listening')"; vt stop >/dev/null 2>&1
    seedleak="$(grep -c 'quick brown fox' "$SCRATCH/$T/daemon.log" 2>/dev/null)"
    if { [ $rc -eq 0 ] || [ $rc -eq 1 ]; } && ! printf '%s' "$out" | grep -q Traceback && [ "${seedleak:-0}" = "0" ] && vt status >/dev/null 2>&1; then
      ok e2e context-stdin-robust "--context-stdin with a prompt-less host: rc=$rc (armed=${lit}), daemon responsive, seed never logged"
    else bad e2e context-stdin-robust "rc=$rc armed=${lit} seed-in-log=${seedleak:-?} :: $(trim "$out" 260)"; fi
    out="$(vt toggle 2>&1)"; rc=$?; lit="$(st '.listening')"; vt stop >/dev/null 2>&1
    [ $rc -eq 0 ] && [ "$lit" = "true" ] && ok e2e plain-arm-after-context "a plain arm after the context attempt still works" || bad e2e plain-arm-after-context "rc=$rc listening=$lit :: $(trim "$out" 200)"

    # ---- A-crash: SIGKILL while armed, then reboot over the stale socket (crash recovery)
    vt toggle >/dev/null 2>&1; inject partial "crash me"; sleep 0.5
    kill -KILL "$(dpid "$T")" 2>/dev/null; wait_gone "$T" 10 || bad e2e crash-kill "daemon survived SIGKILL?"
    out="$(vt status 2>&1)"; rc=$?
    [ $rc -eq 2 ] && ok e2e crash-daemon-down "after a crash voicectl reports daemon down (exit 2)" || bad e2e crash-daemon-down "rc=$rc :: $(trim "$out" 200)"
    [ -S "$SOCK" ] && info e2e crash-stale-socket "stale socket file left behind by the crash (expected; next boot must clear it)"
    if boot "$T" && until_ok 20 vtq && printf '%s' "$(vt status 2>/dev/null)" | grep -qxE 'listening: off'; then
      ok e2e crash-reboot "daemon restarts over its own stale socket, un-armed"
    else bad e2e crash-reboot "reboot after crash failed :: $(trim "$(dlog "$T" 12)" 400)"; fi
    out="$(vt session 2>&1)"; rc=$?
    info e2e crash-session-after-reboot "session after crash+reboot: rc=$rc out='$(trim "$out" 120)' (memory-only store; cleared at exit)"

    # ---- A20: quit while ARMED — bounded teardown, exit 0, socket removed (PRD §4.2bis)
    vt toggle >/dev/null 2>&1; inject partial "still talking"; sleep 0.3
    t0=$SECONDS; out="$(vt quit 2>&1)"; rc=$?
    if wait_gone "$T" 15; then
      drc="$(cat "$SCRATCH/$T/rc" 2>/dev/null)"
      if [ $rc -eq 0 ] && [ "$drc" = "0" ] && [ ! -e "$SOCK" ]; then ok e2e quit "quit while armed: reply rc=0, process exit 0 in $(( SECONDS - t0 ))s, socket unlinked"
      else bad e2e quit "reply rc=$rc, process exit=${drc:-none}, socket present=$([ -e "$SOCK" ] && echo yes || echo no) :: $(trim "$out" 200)"; fi
    else bad e2e quit "daemon still alive 15s after quit :: $(trim "$(dlog "$T" 10)" 400)"; fi
    out="$(vt status 2>&1)"; rc=$?
    [ $rc -eq 2 ] && ok e2e post-quit-down "status after quit -> exit 2" || bad e2e post-quit-down "rc=$rc :: $(trim "$out" 200)"
    grep -q 'Traceback' "$SCRATCH/$T/daemon.log" 2>/dev/null && bad e2e daemon-log-traceback "Traceback in the fake daemon's log :: $(trim "$(grep -A4 Traceback "$SCRATCH/$T/daemon.log" | head -n 12)" 400)" \
      || ok e2e daemon-log-traceback "no traceback in the daemon log across the whole journey"
    grep -qiE 'error|exception' "$SCRATCH/$T/daemon.log" 2>/dev/null && info e2e daemon-log-errors "error-level lines in the daemon log: $(trim "$(grep -iE 'error|exception' "$SCRATCH/$T/daemon.log" | head -n 5)" 400)" \
      || ok e2e daemon-log-errors "no error-level lines in the daemon log"

    # ---- B: the voicectl socket-timeout wedge guard (PRD Rev 3 invariant; default 10s, VOICECTL_TIMEOUT)
    sandbox wedge; W="$SCRATCH/wedge"; mkdir -p "$W"
    setsid "$PY" "$SCRATCH/wedge_server.py" "$SOCK" > /dev/null 2>&1 < /dev/null & echo $! >> "$PIDS"
    until_ok 5 bash -c "[ -S '$SOCK' ]"
    t0=$SECONDS; out="$(VOICECTL_TIMEOUT=2 timeout -k 5 40 "$VTCTL" status 2>&1)"; rc=$?; dt=$(( SECONDS - t0 ))
    if [ $rc -eq 1 ] && [ $dt -le 8 ] && printf '%s' "$out" | grep -q 'wedged'; then ok e2e voicectl-wedge-guard "wedged daemon: status returns in ~${dt}s with rc=1 and names the out-of-band stop"
    else bad e2e voicectl-wedge-guard "rc=$rc after ${dt}s :: $(trim "$out" 240)"; fi
    t0=$SECONDS; VOICECTL_TIMEOUT=2 timeout -k 5 40 "$VTCTL" stop >/dev/null 2>&1; rc=$?; dt=$(( SECONDS - t0 ))
    [ $rc -ne 0 ] && [ $dt -le 8 ] && ok e2e voicectl-wedge-guard-stop "same guard on 'stop' (${dt}s)" || bad e2e voicectl-wedge-guard-stop "stop rc=$rc after ${dt}s"

    # ---- C: a transient state-file write failure at BOOT must not take the daemon down
    #         (journal 2026-12-03: ENOSPC on state.json -> 'fatal error during daemon lifecycle' ->
    #          Restart=on-failure crash-loop, 185x 'Failed with result exit-code' -> start-limit-hit)
    sandbox ro; RO="$SCRATCH/ro-dir"; mkdir -p "$RO"
    sed -i "s|^state_file = \"\"|state_file = \"$RO/state.json\"|" "$CFGH/voice-typing/config.toml"
    chmod 555 "$RO"
    boot ro >/dev/null 2>&1
    if until_ok 15 vtq && dalive ro; then ok e2e boot-state-write-failure "daemon stays up and answers status when state.json cannot be written"
      vt quit >/dev/null 2>&1; wait_gone ro 10
    else
      wait_gone ro 5; drc="$(cat "$SCRATCH/ro/rc" 2>/dev/null)"
      bad e2e boot-state-write-failure "daemon DIED at boot because the state file was unwritable (exit=${drc:-?}); systemd Restart=on-failure would crash-loop :: $(trim "$(dlog ro 6 | grep -iE 'error|OSError|No space|Permission' | head -n 3)" 300)"
    fi
    chmod 755 "$RO" 2>/dev/null

    # ---- C2: the runtime dir becomes UNWRITABLE while disarmed, then the user arms (tmpfs
    #          full / XDG_RUNTIME_DIR perms). Desired (post Issue-1 fix): the FIRST arm SUCCEEDS
    #          as an in-memory arm — no wedge, one clean reply — the daemon stays healthy, and
    #          arming keeps working once the dir is writable again. The post-arm assertion reads
    #          the toggle#1 REPLY + `status` (the live view): with the dir unwritable, state.json
    #          cannot be persisted, so the STATE FILE is not a valid source for toggle#1.
    sandbox c2; boot c2 >/dev/null 2>&1; chmod 555 "$RUN/voice-typing"
    out="$(timeout -k 2 12 "$VTCTL" toggle 2>&1)"; rc=$?
    # post-arm truth = the daemon's LIVE status flags (raw socket, the A3 idiom) + its phase.
    # NOT the state file (dir is 555 -> cannot be persisted) and NOT the `listening` PHASE: after a
    # successful arm the phase is `idle` (loaded, awaiting VAD); `listening` is set only by the VAD
    # callbacks, which fire on an explicit `inject vad` that this block deliberately does not do.
    j1="$(timeout -k 5 20 "$PY" -c 'import json,socket,sys; s=socket.socket(socket.AF_UNIX); s.settimeout(10); s.connect(sys.argv[1]); s.sendall((json.dumps({"cmd":sys.argv[2]})+"\n").encode()); print(s.recv(65536).decode().split("\n")[0])' "$SOCK" status 2>&1)"
    arm1="$(printf '%s' "$j1" | jq -r '(.listening == true) and (.models_loaded == true) and (.load_error == "")' 2>/dev/null || echo false)"
    ph1="$(printf '%s' "$j1" | jq -r '.phase // "?"' 2>/dev/null)"; [ "$ph1" = "?" ] && ph1="$(vt status 2>/dev/null | grep '^phase:' | awk '{print $2}')"
    chmod 755 "$RUN/voice-typing"
    out2="$(timeout -k 2 8 "$VTCTL" toggle 2>&1)"; rc2=$?; ph2="$(vt status 2>/dev/null | grep '^phase:' | awk '{print $2}')"; lit2="$(st '.listening')"
    tb2="$(grep -c Traceback "$SCRATCH/c2/daemon.log" 2>/dev/null || true)"
    if [ $rc -eq 0 ] && printf '%s' "$out" | grep -q 'listening: on' \
       && [ "$arm1" = "true" ] && printf '%s' "$ph1" | grep -qxE 'idle' && dalive c2 \
       && [ $rc2 -eq 0 ] && [ "$lit2" = "false" ] && [ "${tb2:-0}" -eq 0 ]; then
      ok e2e first-arm-write-failure "unwritable state at first arm: toggle#1 rc=0 '$(trim "$out" 80)' phase=$ph1 status.listening/models_loaded=true load_error='' (in-memory arm, no wedge); daemon healthy; toggle#2 rc=0 '$(trim "$out2" 80)' phase=$ph2 listening=$lit2 — clean toggle-off once writable; tracebacks=0"
    else
      bad e2e first-arm-write-failure "unwritable state at the FIRST ARM: toggle#1 rc=$rc '$(trim "$out" 90)' phase='$ph1' status.flags_ok='$arm1' (expected rc=0 + 'listening: on' + phase idle + listening/models_loaded true); daemon alive=$(dalive c2 && echo yes || echo NO); after chmod 755 toggle#2 rc=$rc2 '$(trim "$out2" 90)' phase='$ph2' listening='$lit2' (expected rc=0 + listening=false); tracebacks=${tb2:-?} :: $(trim "$(dlog c2 6 | grep -iE 'error|OSError|Permission|Traceback' | head -n 3)" 300)"
    fi
    timeout -k 2 8 "$VTCTL" stop >/dev/null 2>&1; p="$(dpid c2)"; kill -TERM "$p" 2>/dev/null; wait_gone c2 8 || { kill -KILL "$p" 2>/dev/null; bad e2e first-arm-teardown "daemon would not exit on SIGTERM after the wedged arm"; }

    # ---- C3: the failure strikes WHILE ARMED (state.json becomes unwritable mid-dictation)
    sandbox c3; boot c3 >/dev/null 2>&1; vt toggle >/dev/null 2>&1; inject vad listening; inject speech; inject partial "before the failure"; sleep 0.3
    chmod 555 "$RUN/voice-typing"
    inject final "Before the failure."; sleep 0.4; inject speech; inject partial "during the failure"; sleep 0.3; inject final "During the failure."; sleep 0.4
    alive3="$(dalive c3 && echo yes || echo no)"; st3="$(vt status >/dev/null 2>&1; echo $?)"; last3="$(st '.last_final')"
    out="$(vt stop 2>&1)"; rc3=$?; lit3="$(vt status 2>/dev/null | grep '^listening:' | awk '{print $2}')"   # in-memory truth (the file is stale by construction here)
    tb3="$(grep -c Traceback "$SCRATCH/c3/daemon.log" 2>/dev/null)"
    chmod 755 "$RUN/voice-typing"
    r4="$(vt toggle >/dev/null 2>&1; echo $?)"; inject vad listening; inject speech; inject partial "after the failure"; sleep 0.3; inject final "After the failure."; sleep 0.4
    last4="$(st '.last_final')"
    if [ "$alive3" = "yes" ] && [ $st3 -eq 0 ] && [ $rc3 -eq 0 ] && [ "$lit3" = "off" ] && [ "$last4" = "After the failure." ] && [ "$last3" = "During the failure." ]; then
      ok e2e armed-write-failure "unwritable state while armed: daemon survives, finals are still recorded, stop still replies rc=0, dictation recovers ($tb3 logged tracebacks)"
    else
      bad e2e armed-write-failure "unwritable state while armed: alive=$alive3 status_rc=$st3; finals during the failure NOT recorded (last_final='$last3'); voicectl stop -> rc=$rc3 '$(trim "$out" 100)' (listening after=$lit3); recovery arm rc=$r4 last_final='$last4'; tracebacks logged=$tb3"
    fi
    vt stop >/dev/null 2>&1; vt quit >/dev/null 2>&1; wait_gone c3 10 || { kill -KILL "$(dpid c3)" 2>/dev/null; bad e2e armed-write-teardown "daemon did not quit within 10s after the armed-failure session"; }

    # ---- D: the REAL binary, un-armed, through the production wrapper (no GPU/mic/typing)
    sandbox real
    # boot log: an un-armed real daemon logs a few hundred bytes at INFO over a < 60 s life; read only via tail
    setsid bash -c 'echo $$ > "'"$SCRATCH/real/pid"'"; exec bash "'"$ROOT"'/voice_typing/launch_daemon.sh"' > "$SCRATCH/real/daemon.log" 2>&1 < /dev/null &
    until_ok 10 bash -c "[ -s '$SCRATCH/real/pid' ]"; rp="$(dpid real)"; [ -n "$rp" ] && echo "$rp" >> "$PIDS"
    if [ -n "$rp" ] && until_ok 30 vtq; then
      out="$(vt status 2>&1)"
      printf '%s' "$out" | grep -qxE 'phase: unloaded' && ok e2e real-boot-unloaded "real daemon (launch_daemon.sh): phase unloaded at boot" || bad e2e real-boot-unloaded "$(trim "$out" 240)"
      printf '%s' "$out" | grep -q '^mic: ok' && info e2e real-mic-line "mic probe reached a PulseAudio server even under a private XDG_RUNTIME_DIR: $(printf '%s' "$out" | grep '^mic:')" \
        || info e2e real-mic-line "$(printf '%s' "$out" | grep '^mic:') (private runtime dir => no default source reachable; expected)"
      envraw="$(tr '\0' '\n' < "/proc/$rp/environ" 2>/dev/null | grep -E '^(HF_HUB_OFFLINE|TRANSFORMERS_OFFLINE|LD_LIBRARY_PATH)=')"
      if printf '%s' "$envraw" | grep -q '^HF_HUB_OFFLINE=1$' && printf '%s' "$envraw" | grep -qi 'cublas' && printf '%s' "$envraw" | grep -qi 'cudnn'; then
        ok e2e real-wrapper-env "wrapper exports HF_HUB_OFFLINE=1 + cuBLAS/cuDNN LD_LIBRARY_PATH (PRD §4.4, criterion #8)"
      else bad e2e real-wrapper-env "env: $(trim "$envraw" 300)"; fi
      if command -v nvidia-smi >/dev/null 2>&1; then
        fam=" $(pgrep -P "$rp" 2>/dev/null | tr '\n' ' ') "
        gpu_pids="$(timeout 20 nvidia-smi --query-compute-apps=pid --format=csv,noheader 2>/dev/null | tr -d ' ' | tr '\n' ' ')"
        hit=""
        for g in $gpu_pids; do [ "$g" = "$rp" ] && hit="$rp"; case "$fam" in *" $g "*) hit="$hit $g" ;; esac; done
        [ -z "$hit" ] && ok e2e real-lazy-load "un-armed real daemon + children are ABSENT from nvidia-smi (T6a: ~0 VRAM until first arm)" \
          || bad e2e real-lazy-load "VRAM held while un-armed by pids:$hit (T6a lazy-load violation)"
      else skip e2e real-lazy-load "nvidia-smi not installed"; fi
      t0=$SECONDS; out="$(vt quit 2>&1)"; rc=$?
      if [ $rc -eq 0 ] && wait_gone real 15; then ok e2e real-quit "real daemon quits cleanly in $(( SECONDS - t0 ))s (bounded teardown)"
      else bad e2e real-quit "rc=$rc; exited=$([ "$(dalive real)" ] && echo no || echo yes) after $(( SECONDS - t0 ))s"; fi
      grep -q 'Traceback' "$SCRATCH/real/daemon.log" 2>/dev/null && bad e2e real-log-traceback "Traceback in the real daemon's boot log :: $(trim "$(grep -A5 Traceback "$SCRATCH/real/daemon.log" | head -n 8)" 360)" \
        || ok e2e real-log-traceback "no traceback in the real daemon's boot log"
    else
      bad e2e real-boot-unloaded "real daemon via launch_daemon.sh did not answer status in 30s :: $(trim "$(tail -n 8 "$SCRATCH/real/daemon.log" 2>/dev/null)" 400)"
      kill -TERM "$rp" 2>/dev/null
    fi
    exit 0
  ); rc=$?
  [ $rc -eq 0 ] || bad e2e e2e-harness "the e2e subshell exited abnormally (rc=$rc) — results above are INCOMPLETE"

  # ---- E: the user's LIVE systemd unit — READ-ONLY (never armed / stopped / restarted here)
  if timeout 15 systemctl --user is-active --quiet voice-typing 2>/dev/null; then
    mpid="$(timeout 15 systemctl --user show voice-typing -p MainPID --value 2>/dev/null)"
    out="$(timeout -k 5 20 "$VTCTL" status 2>&1)"; rc=$?
    lphase="$(printf '%s' "$out" | grep '^phase:' | awk '{print $2}')"
    [ $rc -eq 0 ] && ok e2e live-status "live unit active; voicectl status answers (phase=$lphase): $(trim "$(printf '%s' "$out" | grep -E '^(listening|mode|output|device|mic|context-prompt):' | tr '\n' ' ')" 200)" \
      || bad e2e live-status "unit active but status rc=$rc :: $(trim "$out" 240)"
    if [ "$lphase" = "unloaded" ]; then
      fam=" $mpid $(pgrep -P "$mpid" 2>/dev/null | tr '\n' ' ') "
      gpu_pids="$(timeout 20 nvidia-smi --query-compute-apps=pid --format=csv,noheader 2>/dev/null | tr -d ' ' | tr '\n' ' ')"
      hit=""; kids=""
      for g in $gpu_pids; do case "$fam" in *" $g "*) hit="$hit $g" ;; esac; done
      for k in $(pgrep -P "$mpid" 2>/dev/null); do kids="$kids $(tr '\0' ' ' < "/proc/$k/cmdline" 2>/dev/null | cut -c1-60)"; done
      [ -z "$hit" ] && ok e2e live-unloaded-no-vram "phase unloaded: no daemon process holds VRAM (T6d) — children:${kids:- none}" \
        || bad e2e live-unloaded-no-vram "phase unloaded but VRAM held by:$hit"
      printf '%s' "$out" | grep -qxE 'device: cuda (float16)' && info e2e live-stale-device-line "phase is 'unloaded' yet status still prints 'device: cuda (float16)' from a previous load (stale resolved-device cache after idle-unload)"
    fi
    started="$(timeout 15 systemctl --user show voice-typing -p ExecMainStartTimestamp --value 2>/dev/null)"
    head_ts="$(timeout 20 git log -1 --format=%ct 2>/dev/null)"; start_ts="$(timeout 10 date -d "$started" +%s 2>/dev/null)"
    if [ -n "$head_ts" ] && [ -n "$start_ts" ] && [ "$start_ts" -lt "$head_ts" ]; then
      info e2e live-predates-head "running daemon started $started — BEFORE the last commit ($(date -d @"$head_ts" 2>/dev/null | cut -c1-19)); HEAD code is not what is live until a restart"
    fi
    nerr="$(timeout 40 journalctl --user -u voice-typing --since "-2d" -p err -o cat --no-pager 2>/dev/null | grep -c .)"
    info e2e live-journal "error-priority journal lines in the last 2 days: ${nerr:-?}"
  else skip e2e live-status "voice-typing user unit not active on this machine"; fi
fi

# ============================================================== Phase: heavy (opt-in)
if want heavy; then
  section "== Phase: heavy (OPT-IN hardware suites) =="
  free_mib="$(timeout 20 nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits 2>/dev/null | head -n 1 | tr -d ' ')"
  for s in test_feed_audio.py test_streaming.py; do
    if [ -n "$free_mib" ] && [ "$free_mib" -ge 3072 ] 2>/dev/null; then
      out="$(timeout -k 30 900 "$PY" -m pytest "tests/$s" -q --tb=line -rfE -p no:cacheprovider 2>&1)"; rc=$?
      if [ $rc -eq 0 ]; then ok heavy "pytest:$s" "$(trim "$(printf '%s' "$out" | tail -n 1)" 120)"; else bad heavy "pytest:$s" "rc=$rc :: $(trim "$(printf '%s' "$out" | grep -E '^(FAILED|ERROR) ' | head -n 8)" 360)"; fi
    else skip heavy "pytest:$s" "real-model GPU suite: free VRAM ${free_mib:-?} MiB < required 3072 MiB (same blocker as T11c gpu_busy)"; fi
  done
  if timeout 15 systemctl --user is-active --quiet voice-typing 2>/dev/null; then
    skip heavy test_idle_and_gpu.sh "needs the voice-typing unit STOPPED (its preflight refuses otherwise); validation never stops the user's unit"
    skip heavy e2e_virtual_mic.sh "rebinds the system-wide default audio source; validation never does that"
  else
    skip heavy test_idle_and_gpu.sh "not run by the validator (5-8 min, real mic + CUDA); run by hand per AGENTS.md"
    skip heavy e2e_virtual_mic.sh "not run by the validator (rebinds the default audio source); run by hand per AGENTS.md"
  fi
  skip heavy d1_duck_evidence.sh "pauses LIVE MPRIS players on the session bus; not run by the validator (re-runnable by hand: timeout 900 bash tests/d1_duck_evidence.sh)"
  skip heavy t11c-real-speech "T11c real-speech hotword A/B: needs >= 3 GiB free VRAM (free ${free_mib:-?} MiB) — recorded NOT RUN in plan/010 (gpu_busy)"
fi

# ============================================================== summary
section "== Tree hygiene =="
timeout 30 git status --porcelain > "$SCRATCH/git-after.txt" 2>/dev/null || : > "$SCRATCH/git-after.txt"
new="$(diff "$GIT_BEFORE" "$SCRATCH/git-after.txt" | grep '^>' | sed 's/^> //' | grep -vE 'validate\.sh|validation_report\.md|validation_result\.json' | head -n 8 | tr '\n' ' ')"
if [ -z "$new" ]; then ok hygiene tree-clean "validation left the git tree exactly as it found it"
else bad hygiene tree-clean "validation changed the tree: $(trim "$new" 300)"; fi

section "== Summary =="
for ph in $PHASES; do      # a phase that produced no rows is a harness fault, never a silent all-clear
  rows="$(awk -F'\t' -v p="$ph" '$2 == p' "$RESULTS" | wc -l)"
  [ "$rows" -gt 0 ] || bad summary "phase-empty:$ph" "phase '$ph' ran but recorded no results"
done
# e2e must be COMPLETE: the journey records >= 50 rows when it runs end to end
if want e2e; then
  rows="$(awk -F'\t' '$2 == "e2e"' "$RESULTS" | wc -l)"
  [ "$rows" -ge 50 ] || bad summary e2e-incomplete "only $rows e2e rows recorded (expected >= 50) — the journey did not run to completion"
fi
for sev in FAIL PASS SKIP INFO; do printf '%-5s %s\n' "$sev" "$(count_of "$sev")"; done
if [ "$(count_of FAIL)" -gt 0 ]; then
  printf '%s\n' "--- FAILS ---"; awk -F'\t' '$1 == "FAIL" {print "  [" $2 "] " $3 " — " substr($4, 1, 300)}' "$RESULTS"
fi
n_fail="$(count_of FAIL)"
echo "VALIDATION RESULT: $n_fail failed, $(count_of PASS) passed, $(count_of SKIP) skipped, $(count_of INFO) info"
[ "$n_fail" -eq 0 ]

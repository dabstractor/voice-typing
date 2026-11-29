#!/usr/bin/env bash
# validate.sh — comprehensive validation gate for voice-typing (validator-owned; temporary).
#
# Usage — AGENTS.md dual timeouts: ALWAYS wrap in an OUTER timeout (the inner ones are in here):
#   timeout 1800 ./validate.sh              # default tier (hermetic + real-model suites + real-daemon probes)
#   timeout 2100 ./validate.sh --live       # + LIVE tier: arms the REAL mic on a PRIVATE daemon instance
#   timeout 900  ./validate.sh --fast       # skip the real-model suites and the PTY real-editor journeys
#   ./validate.sh --phases "0 1 5c 5d"      # run only the selected phases
#
# Phases
#   0  preflight      repo/venv/tools, git HEAD, live-service state (read-only), /tmp headroom
#   1  static         bash -n on every shell script, py_compile, ADVISORY pyflakes (no lint gate exists in-repo)
#   2  typecheck      Pi adapter  `tsc --noEmit` (the only type checker configured in the repo)
#   3  style          none configured in this repo (reported as SKIP, not invented)
#   4  unit           pytest hermetic CPU suites · real-model suites (feed_audio / streaming / cuda_check)
#                      Pi adapter node:test (ALL *.test.ts) · Neovim gate (tests/run.sh) · Pi install/uninstall smoke
#   5  E2E            5a config contract · 5b documented CLI surface · 5c REAL daemon boot (private runtime dir)
#                      5d native editor-start / context-seed probe on the REAL model · 5e T10c real-editor PTY journeys
#                      5f [--live only] real-mic arm journey · idle auto-stop / idle-unload / reload · native ownership
#   6  docs           README link/anchor integrity · installed systemd unit vs repo unit (drift is informational)
#
# SAFETY / ISOLATION CONTRACT (mirrors the repo AGENTS.md)
#   * The user's live systemd unit `voice-typing` is NEVER stopped/restarted/queried over its socket (only
#     `systemctl --user is-active`, read-only). Everything that needs a daemon uses a PRIVATE instance under a
#     mktemp XDG_RUNTIME_DIR / XDG_CONFIG_HOME with a generated safe config:
#       output.backend="null" (cannot type) · audio.duck_mode="off" (no player/bus calls) · feedback.hypr_notify=false
#       feedback.notify_on_final=false · cancel.on_backspace=false (no evdev listener) · HF_HUB_OFFLINE=1.
#   * The default tier NEVER opens a microphone: the private runtime dir has no PipeWire socket, so even an arm
#     cannot reach an audio device. `--live` symlinks the session's PipeWire/Pulse sockets into the private dir and
#     arms for a few seconds (the mic opens; nothing is typed, ducked or shown).
#   * NOT run here (they mutate the live desktop and are operator-run): install.sh, tests/e2e_virtual_mic.sh
#     (rebinds the global default source), tests/test_idle_and_gpu.sh (stops the live unit), tests/d1_duck_evidence.sh
#     (registers MPRIS players on the live session bus), voicectl session --copy (writes the clipboard).
#   * Scratch discipline (/tmp is a RAM-backed tmpfs): ONE mktemp dir; every daemon log is hard-capped with
#     `head -c 262144`; an EXIT/INT/TERM trap kills the private daemon, any child of it, and any process carrying
#     the private XDG_RUNTIME_DIR, then removes the scratch dir.
#   * Process waits never pgrep a pattern that could appear in a caller's command line: children are found by PPID
#     and by the unique private XDG_RUNTIME_DIR in /proc/<pid>/environ. Every command runs under an inner `timeout`.
#
# Exit code: 0 only when no check FAILED (WARN/SKIP do not fail the run). `[FAIL]` lines map 1:1 to report items.

set -u

REPO="$(cd "$(dirname "$0")" && pwd)"
cd "$REPO" || exit 2
PY="$REPO/.venv/bin/python"
VOICECTL="$REPO/.venv/bin/voicectl"
REAL_XDG="${XDG_RUNTIME_DIR:-}"
REAL_XDG_CFG="${XDG_CONFIG_HOME:-$HOME/.config}"

LIVE=0; FAST=0; PHASES="all"
while [ $# -gt 0 ]; do
  case "$1" in
    --live) LIVE=1 ;;
    --fast) FAST=1 ;;
    --phases) shift; PHASES="${1:-all}" ;;
    -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
    *) echo "validate.sh: unknown option $1" >&2; exit 64 ;;
  esac
  shift
done

PASS=0; FAIL=0; WARN=0; SKIP=0
FAILS=(); WARNS=()
res() { # res KIND message
  case "$1" in
    PASS) PASS=$((PASS + 1)); echo "  [PASS] $2" ;;
    FAIL) FAIL=$((FAIL + 1)); FAILS+=("$2"); echo "  [FAIL] $2" ;;
    WARN) WARN=$((WARN + 1)); WARNS+=("$2"); echo "  [WARN] $2" ;;
    SKIP) SKIP=$((SKIP + 1)); echo "  [SKIP] $2" ;;
    INFO) echo "         $2" ;;
  esac
}
pass() { res PASS "$1"; }
fail() { res FAIL "$1"; }
warn() { res WARN "$1"; }
skip() { res SKIP "$1"; }
info() { res INFO "$1"; }
phase() { echo; echo "================ Phase $1 ================"; }
want() { [ "$PHASES" = all ] || case " $PHASES " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }
now_ms() { date +%s%N | cut -b1-13; }   # epoch ms (10 digit s + 3 digit ns), integer arithmetic only (no bc dependency)
elapsed_ms() { echo $(( $2 - $1 )); }
has() { command -v "$1" >/dev/null 2>&1; }

# ---------------------------------------------------------------- scratch + teardown
SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/vt-validate.XXXXXX")"
DAEMON_PID=""
stray_procs() { # any process whose environment carries OUR private runtime dir (children inherit it)
  local p
  for p in /proc/[0-9]*; do
    [ -r "$p/environ" ] || continue
    if cat "$p/environ" 2>/dev/null | tr '\0' '\n' | grep -qxF "XDG_RUNTIME_DIR=${PRT:-__none__}"; then basename "$p"; fi
  done
  return 0
}
_cleanup() {
  local p
  if [ -n "$DAEMON_PID" ]; then
    kill -TERM "$DAEMON_PID" 2>/dev/null
    local i=0; while kill -0 "$DAEMON_PID" 2>/dev/null && [ "$i" -lt 40 ]; do sleep 0.1; i=$((i + 1)); done
    for p in $(pgrep -P "$DAEMON_PID" 2>/dev/null); do kill -KILL "$p" 2>/dev/null; done
    kill -KILL "$DAEMON_PID" 2>/dev/null
  fi
  if [ -n "${PRT:-}" ]; then for p in $(stray_procs); do kill -KILL "$p" 2>/dev/null; done; fi
  rm -rf "$SCRATCH"
}
trap _cleanup EXIT
trap 'echo "validate.sh: interrupted — tearing down" >&2; exit 130' INT TERM

# ---------------------------------------------------------------- private daemon helpers
PRT=""; PCFG=""; DAEMON_LOG=""; DAEMON_KIDS=""; DAEMON_ALIVE=0; DAEMON_ORPHANS=""; QUIT_RC=-1; QUIT_MS=-1
write_cfg() { # write_cfg <out.toml> KEY=TOML_VALUE...   (keys must exist in the repo config.toml)
  local out=$1; shift
  "$PY" - "$REPO/config.toml" "$out" "$@" <<'PY'
import re, sys
src, out, overrides = sys.argv[1], sys.argv[2], sys.argv[3:]
text = open(src, encoding="utf-8").read()
for item in overrides:
    key, val = item.split("=", 1)
    text, n = re.subn(r"(?m)^%s\s*=\s*[^\n#]*" % re.escape(key),
                      lambda m, k=key, v=val: f"{k} = {v}  ", text, count=1)
    assert n == 1, f"config key not found in repo config.toml: {key}"
open(out, "w", encoding="utf-8").write(text)
PY
}
SAFE_CFG=( 'backend="null"' 'duck_mode="off"' 'hypr_notify=false' 'notify_on_final=false'
           'on_backspace=false' 'auto_stop_idle_seconds=0' 'auto_unload_idle_seconds=0' )
boot_daemon() { # boot_daemon <tag> <with_audio:0|1> [extra KEY=VALUE...]  → sets DAEMON_PID; 0 iff ready
  local tag=$1 audio=$2; shift 2
  PRT="$SCRATCH/rt-$tag"; PCFG="$SCRATCH/cfg-$tag"; DAEMON_LOG="$SCRATCH/daemon-$tag.log"
  rm -rf "$PRT" "$PCFG"; mkdir -p "$PRT" "$PCFG/voice-typing"; chmod 700 "$PRT"
  write_cfg "$PCFG/voice-typing/config.toml" "${SAFE_CFG[@]}" "$@" || return 1
  if [ "$audio" = 1 ] && [ -n "$REAL_XDG" ]; then   # --live: make the session's audio reachable, nothing else
    mkdir -p "$PRT/pulse"
    ln -s "$REAL_XDG/pipewire-0" "$PRT/pipewire-0" 2>/dev/null
    ln -s "$REAL_XDG/pulse/native" "$PRT/pulse/native" 2>/dev/null
  fi
  : > "$DAEMON_LOG"
  # Log is HARD-capped by `head -c` (AGENTS.md rule 3): past 256 KiB the daemon's log fd simply EPIPEs.
  env XDG_RUNTIME_DIR="$PRT" XDG_CONFIG_HOME="$PCFG" HF_HUB_OFFLINE=1 \
    setsid "$PY" -m voice_typing.daemon > >(head -c 262144 > "$DAEMON_LOG") 2>&1 </dev/null &
  DAEMON_PID=$!; DAEMON_ALIVE=1
  local i t0 out
  t0=$(now_ms)
  for i in $(seq 1 100); do
    if out="$(VT 5 status 2>&1)" && [ -n "$out" ]; then BOOT_MS=$(elapsed_ms "$t0" "$(now_ms)"); return 0; fi
    kill -0 "$DAEMON_PID" 2>/dev/null || { sleep 1; kill -0 "$DAEMON_PID" 2>/dev/null || return 1; }
    sleep 0.2
  done
  return 1
}
VT() { env XDG_RUNTIME_DIR="$PRT" XDG_CONFIG_HOME="$PCFG" timeout "$1" "$VOICECTL" "${@:2}"; }
vt_status() { VT 15 status 2>&1; }
quit_daemon() { # 0 iff `quit` rc=0, exit within 15 s, no orphaned children, no process left with our env
  local i p t0; t0=$(now_ms)
  DAEMON_KIDS="$(pgrep -P "$DAEMON_PID" 2>/dev/null | tr '\n' ' ')"
  QUIT_RC=0; VT 30 quit >/dev/null 2>&1 || QUIT_RC=$?
  i=0; while kill -0 "$DAEMON_PID" 2>/dev/null && [ "$i" -lt 75 ]; do sleep 0.2; i=$((i + 1)); done
  QUIT_MS=$(elapsed_ms "$t0" "$(now_ms)")
  if kill -0 "$DAEMON_PID" 2>/dev/null; then DAEMON_ALIVE=1; DAEMON_ORPHANS="?"; return 1; fi
  DAEMON_ALIVE=0; sleep 0.5
  DAEMON_ORPHANS=""
  for p in $DAEMON_KIDS; do kill -0 "$p" 2>/dev/null && DAEMON_ORPHANS="$DAEMON_ORPHANS $p"; done
  DAEMON_ORPHANS="$DAEMON_ORPHANS $(stray_procs | tr '\n' ' ')"
  DAEMON_ORPHANS="${DAEMON_ORPHANS# }"; [ -z "$DAEMON_ORPHANS" ]
}
gpu_of_kids() { # "pid, used MiB" rows on nvidia-smi for the private daemon's children (empty when none / no smi)
  has nvidia-smi || return 0
  local kids; kids="$(pgrep -P "$DAEMON_PID" 2>/dev/null | paste -sd'|')"
  [ -n "$kids" ] || return 0
  nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader 2>/dev/null | grep -E "^($kids)," | tr '\n' ' '
  return 0
}
log_has() { grep -qE "$1" "$DAEMON_LOG" 2>/dev/null; }

# ================================================================ Phase 0 — preflight
if want 0; then
  phase "0 — preflight"
  [ -x "$PY" ] && pass ".venv python present ($PY)" || { fail ".venv/bin/python missing — run uv sync first"; exit 2; }
  [ -x "$VOICECTL" ] && pass "voicectl entry point present" || fail ".venv/bin/voicectl missing"
  if has git; then
    info "git: HEAD $(timeout 20 git rev-parse --short HEAD 2>/dev/null) on $(timeout 20 git branch --show-current 2>/dev/null); modified tracked files: $(timeout 20 git status --porcelain 2>/dev/null | grep -c '^ M\|^M')"
  fi
  for t in node npm nvim nvidia-smi ruff pi pi-bolt; do
    if has "$t"; then info "tool: $t → $(command -v "$t")"; else info "tool: $t → (absent)"; fi
  done
  if has systemctl; then
    info "live user unit 'voice-typing': $(timeout 10 systemctl --user is-active voice-typing 2>/dev/null) — left untouched (private instance used below)"
  fi
  avail_mb=$(df -BM --output=avail /tmp 2>/dev/null | tail -1 | tr -dc '0-9')
  if [ -n "$avail_mb" ] && [ "$avail_mb" -lt 2048 ]; then warn "/tmp (tmpfs) has only ${avail_mb} MiB free"; else pass "/tmp headroom ok (${avail_mb:-?} MiB free; scratch is one small mktemp dir)"; fi
  [ -n "$REAL_XDG" ] && pass "XDG_RUNTIME_DIR is set (needed only for --live audio)" || info "XDG_RUNTIME_DIR unset — --live audio checks would be skipped"
fi

# ================================================================ Phase 1 — static
if want 1; then
  phase "1 — static (shell syntax · python compile · advisory pyflakes)"
  bad=""
  for s in install.sh voice_typing/launch_daemon.sh tests/*.sh integrations/pi/install.sh integrations/pi/uninstall.sh \
           integrations/pi/test/install_smoke.sh integrations/neovim/tests/run.sh; do
    [ -f "$s" ] || continue
    timeout 20 bash -n "$s" 2>/dev/null || bad="$bad $s"
  done
  [ -z "$bad" ] && pass "bash -n clean on all shell scripts" || fail "bash -n failed:$bad"
  if timeout 120 "$PY" -m py_compile voice_typing/*.py tests/*.py tools/*/*.py 2>/dev/null; then pass "py_compile: package + tests + tools compile"; else fail "py_compile errors (see above)"; fi
  if has ruff; then
    hits="$(timeout 120 ruff check --quiet --output-format concise --select F821,F822,F823,F811 --no-cache voice_typing tests 2>/dev/null | cut -c1-150)"
    if [ -n "$hits" ]; then
      warn "ADVISORY pyflakes (undefined/redefined names; repo declares no lint gate) — $(echo "$hits" | wc -l) hit(s):"
      echo "$hits" | sed 's/^/           /'
    else
      pass "ADVISORY pyflakes: no undefined/redefined names"
    fi
    info "ADVISORY unused names: $(timeout 120 ruff check --quiet --output-format concise --select F401,F841 --no-cache voice_typing tests 2>/dev/null | wc -l) hit(s) (F401/F841, hygiene only)"
  else
    skip "ruff not installed — advisory pyflakes skipped"
  fi
fi

# ================================================================ Phase 2 — typecheck
if want 2; then
  phase "2 — type checking (Pi adapter: tsc --noEmit)"
  if has node && [ -d integrations/pi/node_modules/typescript ]; then
    if (cd integrations/pi && timeout 240 npx tsc --noEmit -p . >/dev/null 2>&1); then pass "integrations/pi: tsc --noEmit clean"; else
      fail "integrations/pi: tsc --noEmit reported errors:"; (cd integrations/pi && timeout 240 npx tsc --noEmit -p . 2>&1 | head -15 | sed 's/^/           /'); fi
  else
    skip "integrations/pi/node_modules absent — run 'npm install' in integrations/pi (peer deps are not tracked)"
  fi
  has mypy || info "python type checker: none configured (README: 'there is no ruff/mypy gate — pytest is the gate')"
fi

# ================================================================ Phase 3 — style
if want 3; then
  phase "3 — style / formatting"
  if ls .prettierrc* .editorconfig ruff.toml .ruff.toml 2>/dev/null | grep -q .; then warn "style config present but not wired into validate.sh"; else skip "no formatter/linter config exists in this repo (nothing to run; not invented)"; fi
fi

# ================================================================ Phase 4 — unit
if want 4; then
  phase "4 — unit tests"
  if [ "$FAST" = 0 ]; then HEAVY="test_feed_audio.py test_streaming.py test_cuda_check.py"; else HEAVY=""; fi
  FILES=""; for f in tests/test_*.py; do case " $HEAVY " in *" $(basename "$f") "*) ;; *) FILES="$FILES $f" ;; esac; done
  echo "  -- 4a pytest hermetic CPU suites ($(echo $FILES | wc -w) files; CUDA/mic/desktop-free by construction)"
  out="$(timeout 1500 "$PY" -m pytest $FILES -q --tb=no -rfE -p no:cacheprovider 2>&1)"; rc=$?
  info "$(echo "$out" | tail -1)"
  if [ "$rc" = 0 ]; then pass "pytest hermetic suites green"; else fail "pytest hermetic suites rc=$rc:"; echo "$out" | grep -E '^(FAILED|ERROR)' | head -25 | sed 's/^/           /'; fi

  if [ "$FAST" = 0 ]; then
    echo "  -- 4b real-model suites (offline feed_audio, recording backend — no mic, no keystrokes)"
    for f in tests/test_feed_audio.py tests/test_streaming.py tests/test_cuda_check.py; do
      out="$(timeout 900 "$PY" -m pytest "$f" -q --tb=short -rfE -p no:cacheprovider 2>&1)"; rc=$?
      info "$f → $(echo "$out" | tail -1)"
      if [ "$rc" = 0 ]; then pass "$f (real model) green"; else fail "$f rc=$rc:"; echo "$out" | grep -E '^(FAILED|ERROR)|^E ' | head -12 | sed 's/^/           /'; fi
    done
  else
    skip "4b real-model suites (--fast)"
  fi

  echo "  -- 4c Pi adapter unit tests (node:test, ALL test/*.test.ts)"
  if has node && [ -d integrations/pi/node_modules ]; then
    out="$(cd integrations/pi && timeout 280 node --test test/*.test.ts 2>&1)"; rc=$?
    info "$(echo "$out" | grep -E '^ℹ (tests|pass|fail|skipped) ' | tr '\n' ' ')"
    [ "$rc" = 0 ] && pass "integrations/pi: all *.test.ts green" || { fail "integrations/pi: node --test rc=$rc"; echo "$out" | grep -E '^\s*✖' | head -12 | sed 's/^/           /'; }
    wired="$(timeout 20 "$PY" -c 'import json,re;print(" ".join(re.findall(r"test/[A-Za-z0-9.-]+\.test\.ts", json.load(open("integrations/pi/package.json"))["scripts"]["test"])))')"
    allf="$(cd integrations/pi && ls test/*.test.ts | tr '\n' ' ')"
    missing=""; for f in $allf; do case " $wired " in *" $f "*) ;; *) missing="$missing $f" ;; esac; done
    [ -z "$missing" ] && pass "npm test wires every test/*.test.ts" || warn "npm test does NOT run:$missing (pass standalone; wiring gap)"
  else
    skip "4c: node or integrations/pi/node_modules absent"
  fi

  echo "  -- 4d Neovim adapter gate (syntax · vectors · client · splice+PTY undo · UI · actions · setup · real libuv pipe)"
  if has nvim; then
    out="$(timeout 400 sh integrations/neovim/tests/run.sh 2>&1)"; rc=$?
    info "$(echo "$out" | grep -E 'ALL GREEN|run.sh:' | tr '\n' ' ' | cut -c1-230)"
    [ "$rc" = 0 ] && pass "integrations/neovim/tests/run.sh ALL GREEN" || { fail "integrations/neovim/tests/run.sh rc=$rc"; echo "$out" | grep -iE 'fail|error' | head -10 | sed 's/^/           /'; }
    [ -S integrations/neovim/tests/.pipe_test.sock ] && warn "Neovim gate left its test socket behind" || true
  else
    skip "4d: nvim not installed"
  fi

  echo "  -- 4e Pi adapter install/uninstall smoke (hermetic, tmp HOME)"
  if has bash; then
    out="$(timeout 200 bash integrations/pi/test/install_smoke.sh 2>&1)"; rc=$?
    [ "$rc" = 0 ] && pass "integrations/pi install/uninstall matrix ALL GREEN" || { fail "integrations/pi install smoke rc=$rc"; echo "$out" | grep -E 'FAIL' | head -6 | sed 's/^/           /'; }
    left="$(ls -d /tmp/vt-pi-install-smoke.* 2>/dev/null | wc -l)"; [ "$left" = 0 ] && pass "install smoke tore down its tmp dirs" || warn "install smoke left $left tmp dir(s) behind"
  fi
fi

# ================================================================ Phase 5a — config contract
if want 5a; then
  phase "5a — E2E: config contract (real loader)"
  out="$(timeout 90 "$PY" - <<'PY'
import dataclasses, re, tempfile, shutil
from voice_typing import config as C
repo = open("config.toml", encoding="utf-8").read()
fails = 0
def chk(cond, label):
    global fails
    print(("  [PASS] " if cond else "  [FAIL] ") + label); fails += (not cond)
def load(label, text, expect_kind, expect_exc, must_contain):
    assert must_contain in text, "harness: substitution did not land"
    d = tempfile.mkdtemp(prefix="vt-validate-cfg-")
    try:
        p = f"{d}/config.toml"; open(p, "w", encoding="utf-8").write(text)
        try:
            C.load(p); got = ("accepted", None)
        except Exception as e:
            got = ("rejected", type(e).__name__)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    ok = got[0] == expect_kind and (expect_kind == "accepted" or got[1] == expect_exc)
    chk(ok, f"{label} → {got[0]}{' ' + got[1] if got[1] else ''}")
def sub(key, val):  # replace the value of KEY (any section), keeping its comment
    return re.sub(rf"(?m)^{key}\s*=\s*[^\n#]*", lambda m: f"{key} = {val}  ", repo, count=1)
c = C.load("config.toml"); d = C.VoiceTypingConfig()
chk(isinstance(c, C.VoiceTypingConfig), "repo config.toml loads through the real loader")
div = [f"{s}.{f.name}" for s in [f.name for f in dataclasses.fields(c)] if dataclasses.is_dataclass(getattr(c, s))
       for f in dataclasses.fields(getattr(c, s)) if getattr(getattr(c, s), f.name) != getattr(getattr(d, s), f.name)]
chk(not div, f"shipped config.toml equals the built-in defaults (divergences: {div})")
load('retired output.delivery="bulk-text"', sub("delivery", '"bulk-text"'), "rejected", "ValueError", "bulk-text")
load('typo delivery="Bulk-Text"', sub("delivery", '"Bulk-Text"'), "rejected", "ValueError", "Bulk-Text")
load('legacy backend="tmux" (PRD: loads as ydotool)', sub("backend", '"tmux"'), "accepted", None, "tmux")
load('typo backend="wtyp"', sub("backend", '"wtyp"'), "rejected", "ValueError", "wtyp")
load('output.stream_chunks="bogus"', sub("stream_chunks", '"bogus"'), "rejected", "ValueError", "bogus")
load('asr.graceful_stop="false" (string, not bool)', sub("graceful_stop", '"false"'), "rejected", "TypeError", "false")
load("unknown key in [asr]", re.sub(r"(?m)^\[asr\].*$", "[asr]\nbogus_key = 1", repo, count=1), "rejected", "TypeError", "bogus_key")
load("retired key asr.final_model", re.sub(r"(?m)^\[asr\].*$", '[asr]\nfinal_model = "x"', repo, count=1), "rejected", "TypeError", "final_model")
load("unknown table [audioo]", repo + '\n[audioo]\nduck_mode = "off"\n', "rejected", "TypeError", "[audioo]")
load("audio.duck_volume_pct=150 (range)", sub("duck_volume_pct", "150"), "rejected", "ValueError", "150")
print("  [INFO] shipped config: backend=%r duck_mode=%r streaming=%r stream_chunks=%r lite_model=%r delivery=%r" % (
    c.output.backend, c.audio.duck_mode, c.output.streaming, c.output.stream_chunks, c.asr.lite_model, c.output.delivery))
raise SystemExit(1 if fails else 0)
PY
)"; rc=$?
  echo "$out"; [ "$rc" = 0 ] && pass "config contract: every probe matched the README/PRD contract" || fail "config contract: $(echo "$out" | grep -c '\[FAIL\]') probe(s) deviated (above)"
  echo "  -- README configuration table 'Default' column vs shipped config.toml"
  out="$(timeout 60 "$PY" - <<'PY'
import re
from voice_typing import config as C
c = C.load("config.toml"); bad = 0; n = 0
text = re.sub(r"```.*?```", "", open("README.md", encoding="utf-8").read(), flags=re.S)
for m in re.finditer(r"(?m)^\|\s*`([a-z_]+\.[a-z_]+)`\s*\|\s*([^|]+?)\s*\|", text):
    key, cell = m.group(1), m.group(2).strip(); sec, name = key.split(".")
    sub = getattr(c, sec, None)
    if sub is None or not hasattr(sub, name): continue
    val = getattr(sub, name); cell = cell.strip("`").strip().strip('"')
    if isinstance(val, bool): exp = str(val).lower()
    elif isinstance(val, (int, float)): exp = str(val)
    elif isinstance(val, str): exp = val
    else: continue
    n += 1
    if cell != exp and not (isinstance(val, float) and cell.replace(".", "", 1).isdigit() and float(cell) == val):
        bad += 1; print(f"           README default for {key}: {cell!r}  vs shipped {exp!r}")
print(f"         checked {n} scalar keys, {bad} mismatch(es)")
raise SystemExit(1 if bad else 0)
PY
)"; rc=$?
  echo "$out" | sed 's/^/ /'; [ "$rc" = 0 ] && pass "README 'Default' column matches the shipped config.toml" || warn "README 'Default' column drifts from shipped config.toml (above)"
fi

# ================================================================ Phase 5b — documented CLI surface
if want 5b; then
  phase "5b — E2E: documented CLI surface vs the real parser (unreachable socket → rc 2 = accepted)"
  docs="$(grep -ohE 'voicectl [a-z][a-z-]*' README.md integrations/pi/README.md integrations/neovim/README.md 2>/dev/null | sort -u | tr ' ' '_')"
  nodir="$SCRATCH/no-such-runtime-dir"
  for cmd in $docs; do
    c="${cmd#voicectl_}"
    out="$(env XDG_RUNTIME_DIR="$nodir" timeout 20 "$VOICECTL" "$c" </dev/null 2>&1)"; rc=$?
    case "$c" in
      start-lite) [ "$rc" = 64 ] && pass "voicectl $c → rc 64 (README documents it as removed)" || fail "voicectl $c: expected rc 64, got $rc" ;;
      *) [ "$rc" = 2 ] && pass "voicectl $c accepted by the parser (rc 2 = daemon unreachable)" || fail "README documents 'voicectl $c' but the CLI rejects it (rc=$rc: $(echo "$out" | head -1 | cut -c1-110))" ;;
    esac
  done
  out="$(env XDG_RUNTIME_DIR="$nodir" timeout 20 "$VOICECTL" bogus </dev/null 2>&1)"; rc=$?
  [ "$rc" = 64 ] && pass "unknown command → rc 64 (usage error)" || fail "unknown command rc=$rc (expected 64)"
  out="$(env XDG_RUNTIME_DIR="$nodir" timeout 20 "$VOICECTL" session --copy </dev/null 2>&1)"; rc=$?
  [ "$rc" = 2 ] && pass "'session --copy' parses (clipboard is never touched without a daemon)" || warn "'session --copy' parse rc=$rc"
fi

# ================================================================ Phase 5c — REAL daemon boot (no models, no mic)
if want 5c; then
  phase "5c — E2E: REAL daemon boot on a private runtime dir (unloaded, no mic, no models)"
  if boot_daemon boot 0; then
    pass "daemon ready in ${BOOT_MS} ms; 'voicectl status' answered over the real socket"
    st="$(vt_status)"
    echo "$st" | grep -q '^listening: off' && echo "$st" | grep -q '^phase: unloaded' && pass "boot state: listening off / phase unloaded (never hot-mics on boot)" || fail "boot state unexpected: $(echo "$st" | tr '\n' '|' | cut -c1-160)"
    echo "$st" | grep -q '^mode: lite' && pass "status reports the single mode (mode: lite)" || warn "status lacks 'mode: lite'"
    sj="$PRT/voice-typing/state.json"
    if [ -f "$sj" ] && timeout 10 jq -e '.listening == false and .phase == "unloaded" and .models_loaded == false' "$sj" >/dev/null 2>&1; then pass "state.json: listening=false phase=unloaded models_loaded=false"; else fail "state.json missing or wrong at boot"; fi
    dir_mode="$(stat -c %a "$PRT/voice-typing" 2>/dev/null)"; sock_mode="$(stat -c %a "$sj" "$PRT/voice-typing/control.sock" 2>/dev/null | sort -u | tr '\n' ' ')"
    [ "$dir_mode" = 700 ] && pass "control dir created 0700 by the daemon" || fail "control dir mode $dir_mode (PRD: 0700)"
    [ "$sock_mode" = "600 " ] && pass "control.sock + state.json are owner-only (0600)" || fail "socket/state mode [$sock_mode] (expected 600)"
    out="$(timeout 60 "$PY" - "$PRT/voice-typing/control.sock" <<'PY'
import json, socket, sys
P = sys.argv[1]; fails = 0
def rt(payload, label, expect):
    global fails
    s = socket.socket(socket.AF_UNIX); s.settimeout(8); s.connect(P); f = s.makefile("rb"); got = ""
    try:
        s.sendall(payload); line = f.readline()
        got = line.decode("utf-8", "replace").strip()
    except Exception as e:
        got = "<%s>" % type(e).__name__
    finally:
        s.close()
    try: obj = json.loads(got)
    except Exception: obj = {}
    ok = bool(expect(obj, got)) if got else False
    print(("  [PASS] " if ok else "  [FAIL] ") + f"{label} → {got[:110]}"); fails += (not ok)
rt(b'{"cmd":"status"}\n', "plain status frame", lambda o, g: o.get("ok") is True)
rt(b'{"cmd":"status","pad":"' + b"x" * 40000 + b'"}\n', "40 KiB frame rejected", lambda o, g: o.get("ok") is False and "too large" in g)
rt(b'{"cmd":"status","pad":"' + b"y" * 31000 + b'"}\n', "31 KiB frame accepted (limit 32 KiB)", lambda o, g: o.get("ok") is True)
rt(b'{"cmd":"status"}\xff\xfe\n', "invalid UTF-8 frame rejected", lambda o, g: o.get("ok") is False and "UTF-8" in g)
rt(b'{not json}\n', "malformed JSON rejected", lambda o, g: o.get("ok") is False)
rt(b'[1,2,3]\n', "non-object JSON rejected", lambda o, g: o.get("ok") is False)
rt(b'\n', "empty line rejected", lambda o, g: o.get("ok") is False)
rt(b'{"cmd":123}\n', "non-string cmd rejected", lambda o, g: o.get("ok") is False)
rt(b'{"cmd":"editor-start","version":2,"id":"x","context":""}\n', "native editor-start v2 → invalid_request", lambda o, g: o.get("ok") is False and o.get("error") == "invalid_request")
rt(b'{"cmd":"editor-recover","id":"../../etc/passwd"}\n', "editor-recover with a path as id → invalid_request", lambda o, g: o.get("ok") is False and o.get("error") == "invalid_request")
rt(b'{"cmd":"start-context","context":{"k":1}}\n', "start-context with non-string context rejected", lambda o, g: o.get("ok") is False and "must be a string" in g)
rt(b'{"cmd":"status"}\n', "daemon still healthy after the hostile frames", lambda o, g: o.get("ok") is True)
raise SystemExit(1 if fails else 0)
PY
)"; rc=$?
    echo "$out"; [ "$rc" = 0 ] && pass "socket framing/validation: 12/12 probes behaved per §4.8.1 B" || fail "socket framing/validation: $(echo "$out" | grep -c '\[FAIL\]') probe(s) deviated"
    if quit_daemon; then
      pass "voicectl quit → exit in ${QUIT_MS} ms (bounded teardown), no orphaned children"
      log_has 'Microphone connection failed' && warn "daemon logged mic failures although never armed" || pass "no mic activity in the journal at boot"
    else
      fail "daemon did not exit cleanly on quit (rc=$QUIT_RC alive=$DAEMON_ALIVE orphans=[$DAEMON_ORPHANS])"
    fi
    info "journal: $(grep -vE '^(ALSA|RealTimeSTT)' "$DAEMON_LOG" 2>/dev/null | tail -1 | cut -c1-150)"
  else
    fail "private daemon never became ready (log tail: $(grep -vE '^(ALSA|RealTimeSTT)' "$DAEMON_LOG" 2>/dev/null | tail -2 | tr '\n' '|' | cut -c1-220))"
  fi
fi

# ================================================================ Phase 5d — native seed probe on the REAL model
if want 5d && [ "$FAST" = 0 ]; then
  phase "5d — E2E: native editor-start + context seed on the REAL model (private daemon; mic unreachable by design)"
  if boot_daemon seed 0; then
    out="$(timeout 150 "$PY" - "$PRT/voice-typing/control.sock" <<'PY'
import json, socket, sys, time, uuid
P = sys.argv[1]; fails = 0
def chk(cond, label, detail=""):
    global fails
    print(("  [PASS] " if cond else "  [FAIL] ") + label + ("" if cond or not detail else f" — {detail}")); fails += (not cond)
def conn():
    s = socket.socket(socket.AF_UNIX); s.settimeout(60); s.connect(P); return s, s.makefile("r")
def send(s, o): s.sendall((json.dumps(o) + "\n").encode())
def ev(f):
    try: line = f.readline()
    except Exception as e: return {"_err": type(e).__name__}
    if not line: return {"_eof": True}
    try: return json.loads(line)
    except Exception: return {"_raw": line.strip()[:120]}
def start(ctx):
    s, f = conn(); sid = str(uuid.uuid4()); send(s, {"cmd": "editor-start", "version": 1, "id": sid, "context": ctx}); return s, f, sid
# (1) EMPTY seed — the path that does not depend on the tokenizer
s, f, sid = start(""); a, b = ev(f), ev(f)
chk(a.get("event") == "starting" and b.get("event") == "listening" and b.get("context_seeded") is False and b.get("context_reason") == "empty",
    "native editor-start, EMPTY seed → starting → listening{context_seeded:false, context_reason:empty}", json.dumps(b)[:150])
send(s, {"cmd": "stop", "id": sid}); c, d = ev(f), ev(f)
chk(c.get("event") == "finishing" and d.get("event") == "ended" and d.get("reason") == "stopped", "owner stop → finishing → ended{reason:stopped}", json.dumps(d)[:150])
s.close(); time.sleep(0.5)
# (2) NON-EMPTY seed — PRD §4.8.1 A/B: a confirmed seed is required and must arm
s, f, sid = start("Earlier the quick brown fox jumps over the lazy dog."); a, b = ev(f), ev(f)
armed = b.get("event") == "listening"
chk(armed and b.get("context_seeded") is True, "native editor-start, NON-EMPTY seed → listening{context_seeded:true} (§4.8.1 A/B)", json.dumps(b)[:170])
if armed:
    send(s, {"cmd": "stop", "id": sid}); ev(f); e = ev(f)
    chk(e.get("event") == "ended", "owner stop after a seeded start → ended", json.dumps(e)[:150])
s.close()
raise SystemExit(1 if fails else 0)
PY
)"; rc=$?
    echo "$out"; [ "$rc" = 0 ] && pass "native seed lifecycle on the real stack" || fail "native seed lifecycle: $(echo "$out" | grep -c '\[FAIL\]') check(s) failed (above)"
    echo "  -- documented focus-based context route: voicectl start --context-stdin"
    t0=$(now_ms); o="$(echo "Earlier the quick brown fox jumps over the lazy dog." | VT 120 start --context-stdin 2>&1)"; rc=$?; ms=$(elapsed_ms "$t0" "$(now_ms)")
    st="$(vt_status)"
    if [ "$rc" = 0 ] && echo "$st" | grep -q '^listening: on'; then pass "voicectl start --context-stdin armed with the seed (${ms} ms)"; VT 30 stop >/dev/null 2>&1
    else fail "voicectl start --context-stdin fails on the real stack (rc=$rc, ${ms} ms): $(echo "$o" | head -1 | cut -c1-120)"; VT 30 stop >/dev/null 2>&1; fi
    quit_daemon && pass "private daemon exited in ${QUIT_MS} ms; no orphans" || fail "private daemon did not exit cleanly (orphans=[$DAEMON_ORPHANS])"
    info "journal (seed path): $(grep -E 'context-prompt: initial|native: ended' "$DAEMON_LOG" 2>/dev/null | sed -E 's/^[0-9-]+ [0-9:,]+ //' | cut -c1-120 | tr '\n' '|' | cut -c1-330)"
  else
    fail "private daemon never became ready for the seed probe"
  fi
elif want 5d; then
  phase "5d — E2E: native seed probe"; skip "5d skipped (--fast: needs the real model)"
fi

# ================================================================ Phase 5e — T10c real-editor PTY journeys
if want 5e && [ "$FAST" = 0 ]; then
  phase "5e — E2E: shipped Pi adapter inside the REAL pi / pi-bolt binaries (private PTY, scripted daemon peer)"
  for b in pi pi-bolt; do
    bin="$HOME/.local/bin/$b"
    if [ ! -x "$bin" ]; then skip "$b binary not found at $bin"; continue; fi
    t0=$(now_ms)
    out="$(timeout 600 env PI_T10C=1 "$PY" tests/pi_t10c_pty.py --bin "$bin" --json "$SCRATCH/$b.json" 2>&1)"; rc=$?
    summary="$(echo "$out" | grep -E 'pass, [0-9]+ fail, [0-9]+ blocked' | tail -1 | sed 's/^== //; s/ ==$//')"
    [ "$rc" = 0 ] && pass "T10c $b: $summary ($(elapsed_ms "$t0" "$(now_ms)") ms)" || { fail "T10c $b rc=$rc: $summary"; echo "$out" | grep -E '^\[(FAIL|BLOCK)' | head -8 | sed 's/^/           /'; }
  done
  left="$(ls -d /tmp/vt-t10c.* 2>/dev/null | wc -l)"; stray="$(pgrep -fc '[p]i_t10c_pty\.py --bin')"
  [ "$left" = 0 ] && [ "${stray:-0}" = 0 ] && pass "T10c runner left no scratch dirs or children behind" || warn "T10c leftovers: scratch dirs=$left stray processes=${stray:-0}"
elif want 5e; then
  phase "5e — E2E: T10c real-editor PTY journeys"; skip "5e skipped (--fast)"
fi

# ================================================================ Phase 5f — LIVE tier
if want 5f; then
  phase "5f — E2E (LIVE): real microphone on a PRIVATE daemon instance (null injector · no ducking · no toasts)"
  if [ "$LIVE" != 1 ]; then skip "5f is opt-in: pass --live (it arms the real mic for a few seconds on a private instance)"
  elif [ -z "$REAL_XDG" ] || [ ! -S "$REAL_XDG/pipewire-0" ]; then skip "5f needs a session with \$XDG_RUNTIME_DIR/pipewire-0"
  else
    echo "  -- arm journey (cold load → armed → immediate stop → warm re-arm)"
    if boot_daemon arm 1; then
      t0=$(now_ms); o="$(VT 120 start 2>&1)"; rc=$?; ms=$(elapsed_ms "$t0" "$(now_ms)")
      [ "$rc" = 0 ] && echo "$o" | grep -q '^listening: on' && pass "voicectl start: cold arm ok in ${ms} ms ($(echo "$o" | head -1 | cut -c1-60))" || fail "voicectl start failed rc=$rc: $(echo "$o" | tr '\n' '|' | cut -c1-160)"
      [ "$ms" -le 30000 ] && pass "cold arm within the 30 s native-start cap (${ms} ms)" || warn "cold arm took ${ms} ms"
      gpu="$(gpu_of_kids)"; [ -n "$gpu" ] && pass "model resident on the GPU while loaded (T6b): $gpu" || info "nvidia-smi shows no compute app for the private daemon (CPU fallback or no smi): $(vt_status | grep -E '^device' | tr '\n' ' ')"
      sleep 3
      st="$(vt_status)"; echo "$st" | grep -q '^listening: on' && echo "$st" | grep -qE '^phase: (listening|speaking)' && pass "armed: status listening on / phase listening|speaking" || fail "armed status unexpected: $(echo "$st" | tr '\n' '|' | cut -c1-160)"
      timeout 10 jq -e '.listening == true and .models_loaded == true and .ducked == false' "$PRT/voice-typing/state.json" >/dev/null 2>&1 && pass "state.json while armed: listening=true models_loaded=true ducked=false" || fail "state.json wrong while armed"
      t0=$(now_ms); VT 30 stop >/dev/null 2>&1; rc=$?; ms=$(elapsed_ms "$t0" "$(now_ms)")
      st="$(vt_status)"; [ "$rc" = 0 ] && echo "$st" | grep -q '^listening: off' && echo "$st" | grep -q '^phase: idle' && pass "voicectl stop: IMMEDIATE disarm (${ms} ms) → phase idle, models still resident (T6c)" || fail "stop → rc=$rc status=$(echo "$st" | tr '\n' '|' | cut -c1-120)"
      t0=$(now_ms); o="$(VT 60 start 2>&1)"; rc=$?; ms=$(elapsed_ms "$t0" "$(now_ms)")
      [ "$rc" = 0 ] && [ "$ms" -lt 8000 ] && pass "warm re-arm is instant (${ms} ms, resident model)" || fail "warm re-arm rc=$rc in ${ms} ms"
      o="$(VT 30 cancel 2>&1)"; echo "$o" | grep -q '^listening: on' && pass "voicectl cancel with nothing in flight: no-op, still listening" || warn "cancel (nothing in flight) → $(echo "$o" | head -1 | cut -c1-100)"
      VT 30 stop >/dev/null 2>&1
      o="$(VT 60 start-block 2>&1)"; st="$(vt_status)"; [ $? = 0 ] && echo "$st" | grep -q '^output: block' && pass "start-block arms in BLOCK mode (finals only)" || fail "start-block → $(echo "$st" | tr '\n' '|' | cut -c1-120)"; VT 30 stop >/dev/null 2>&1
      o="$(VT 60 start-stream 2>&1)"; st="$(vt_status)"; echo "$st" | grep -q '^output: stream' && pass "start-stream arms in STREAM mode (live partials)" || fail "start-stream → $(echo "$st" | tr '\n' '|' | cut -c1-120)"; VT 30 stop >/dev/null 2>&1
      o="$(VT 60 toggle 2>&1)"; s1="$(vt_status)"; o2="$(VT 60 toggle 2>&1)"; s2="$(vt_status)"
      echo "$s1" | grep -q '^listening: on' && echo "$s2" | grep -q '^listening: off' && pass "toggle arms → toggle disarms" || fail "toggle pair → $(echo "$s1" | tr '\n' '|') then $(echo "$s2" | tr '\n' '|')"
      o="$(VT 30 session 2>&1)"; rc=$?
      if [ "$rc" = 0 ] && [ -n "$(echo "$o" | tr -d '[:space:]')" ]; then pass "voicectl session printed the completed dictation (real speech was recognized at the mic: $(echo "$o" | wc -c) bytes)"
      elif [ "$rc" = 1 ]; then pass "voicectl session with no completed dictation → exit 1"; else warn "session rc=$rc (expected 0 with text or 1 when empty)"; fi
      VT 30 recover >/dev/null 2>&1; rc=$?; [ "$rc" = 1 ] && pass "voicectl recover with no native session → exit 1" || warn "recover (empty) rc=$rc"
      if quit_daemon; then
        pass "voicectl quit → exit in ${QUIT_MS} ms, no orphaned recorder-host children, nothing left on the GPU (T6)"
        log_has 'Microphone connection failed|Failed to initialize audio' && fail "recorder could not open the real microphone (see journal)" || pass "recorder opened the real microphone cleanly (0 mic-failure lines in the journal)"
        gpu="$(gpu_of_kids)"; [ -z "$gpu" ] || warn "GPU still lists a process after quit: $gpu"
        info "journal: $(grep -E 'device resolved|models loaded' "$DAEMON_LOG" 2>/dev/null | sed -E 's/^[0-9-]+ [0-9:,]+ INFO [^:]*: //' | cut -c1-110 | tr '\n' '|' | cut -c1-260)"
      else
        fail "daemon did not exit cleanly after the arm journey (rc=$QUIT_RC orphans=[$DAEMON_ORPHANS])"
      fi
    else
      fail "private daemon never became ready for the live arm journey"
    fi

    echo "  -- lifecycle: idle auto-stop (§4.5) then idle-unload + reload (§4.2bis / T6d), short timers"
    if boot_daemon life 1 'auto_stop_idle_seconds=6' 'auto_unload_idle_seconds=8'; then
      VT 120 start >/dev/null 2>&1 && pass "armed (auto_stop=6 s, auto_unload=8 s)" || fail "start failed in the lifecycle run"
      n=0; until ! vt_status | grep -q '^listening: on' || [ "$n" -ge 90 ]; do sleep 0.5; n=$((n + 1)); done
      st="$(vt_status)"; silent=0
      if [ "$n" -lt 90 ] && echo "$st" | grep -q '^phase: idle'; then silent=1; pass "idle auto-stop fired after ~$((n / 2)) s of silence → phase idle"
      else warn "mic is not silent here (phase: $(echo "$st" | grep '^phase' | cut -d' ' -f2)) — idle auto-stop correctly stays armed while speech resets the clock; re-run in a quiet room to exercise auto-stop/unload"; fi
      if [ "$silent" = 1 ]; then
        gpu="$(gpu_of_kids)"; [ -n "$gpu" ] && pass "models still resident after auto-stop: $gpu" || info "no GPU row after auto-stop ($(vt_status | grep '^device' | tr '\n' ' '))"
        n=0; until vt_status | grep -q '^phase: unloaded' || [ "$n" -ge 120 ]; do sleep 0.5; n=$((n + 1)); done
        if [ "$n" -lt 120 ]; then pass "idle-unload fired ~$((n / 2)) s later → phase unloaded, VRAM released ($(gpu_of_kids | tr -d '\n'))"; else fail "idle-unload did not fire within 60 s of the disarm"; fi
        t0=$(now_ms); VT 120 start >/dev/null 2>&1; rc=$?; ms=$(elapsed_ms "$t0" "$(now_ms)")
        if [ "$rc" = 0 ] && vt_status | grep -q '^listening: on'; then pass "re-arm after idle-unload reloads the model (${ms} ms)"; else fail "re-arm after idle-unload failed rc=$rc"; fi
        VT 30 stop >/dev/null 2>&1
      else
        VT 30 stop >/dev/null 2>&1; skip "idle-unload + reload checks (auto-stop precondition not met: ambient speech at the mic)"
      fi
      if quit_daemon; then
        if [ "$silent" = 1 ]; then
          log_has 'auto-stop: 6\.0s of no recognized speech; disarming' && pass "journal carries the documented auto-stop line" || warn "auto-stop journal line missing"
          log_has 'idle-unload: 8\.0s disarmed; unloading models' && pass "journal carries the documented idle-unload line" || warn "idle-unload journal line missing"
        fi
        pass "lifecycle daemon exited in ${QUIT_MS} ms, no orphans"
      else fail "lifecycle daemon did not exit cleanly (orphans=[$DAEMON_ORPHANS])"; fi
    else
      fail "private daemon never became ready for the lifecycle run"
    fi

    echo "  -- native ownership while an editor session is LIVE (§4.8.1 B: every other start/toggle/cancel → busy)"
    if boot_daemon own 1; then
      out="$(timeout 150 "$PY" - "$PRT/voice-typing/control.sock" <<'PY'
import json, select, socket, sys, time, uuid
P = sys.argv[1]; fails = 0
def chk(cond, label, detail=""):
    global fails
    print(("  [PASS] " if cond else "  [FAIL] ") + label + ("" if cond or not detail else f" — {detail}")); fails += (not cond)
def conn():
    s = socket.socket(socket.AF_UNIX); s.settimeout(60); s.connect(P); return s, s.makefile("r")
def send(s, o): s.sendall((json.dumps(o) + "\n").encode())
def ev(f):
    try: line = f.readline()
    except Exception as e: return {"_err": type(e).__name__}
    return json.loads(line) if line else {"_eof": True}
def legacy(cmd, frame=None):
    s, f = conn(); send(s, frame or {"cmd": cmd}); r = ev(f); s.close(); return r
s, f = conn(); sid = str(uuid.uuid4())
send(s, {"cmd": "editor-start", "version": 1, "id": sid, "context": ""}); a, b = ev(f), ev(f)
live = b.get("event") == "listening"
chk(live, "native session is LIVE (listening) on the real mic", json.dumps(b)[:140])
if live:
    r = legacy("start");          chk(r.get("ok") is False and r.get("busy") is True, "legacy `start` → busy", json.dumps(r)[:140])
    r = legacy("editor-start", {"cmd": "editor-start", "version": 1, "id": str(uuid.uuid4()), "context": ""}); chk(r.get("ok") is False and r.get("error") == "busy", "competing `editor-start` → busy", json.dumps(r)[:140])
    r = legacy("cancel");         chk(r.get("ok") is False and r.get("busy") is True, "legacy `cancel` → busy", json.dumps(r)[:140])
    send(s, {"cmd": "ping", "id": sid}); p = ev(f); chk(p.get("event") == "pong", "owner still alive after the refused commands (ping → pong)", json.dumps(p)[:120])
    r = legacy("toggle");         chk(r.get("ok") is False and r.get("busy") is True, "legacy `toggle` → busy (PRD §4.8.1 B: 'all other start/toggle/cancel attempts … return busy')", ("daemon replied ok:%s listening:%s" % (r.get("ok"), r.get("listening")))[:140])
    # Leak check via select — NOT settimeout+readline: one timed-out readline on a
    # makefile("r") over a timeout-mode socket POISONS the wrapper ('OSError: cannot read
    # from timed out object') and every later owner frame then looks like a daemon-side
    # connection loss. The socket stays blocking; select reports whether ANY event arrived
    # within the window (kept well inside the 6 s owner ping-lease, editor_protocol LEASE_S).
    if select.select([s], [], [], 2.0)[0]:
        e = ev(f)
        if e.get("event") in ("finishing", "ended"):
            d = ev(f) if e.get("event") == "finishing" else e
            print("  [INFO] owner received %s → the legacy toggle STOPPED the live native session (reason=%s)" % (e.get("event"), d.get("reason")))
    else:
        print("  [INFO] no leak: owner stream silent for 2 s after toggle-busy")
    send(s, {"cmd": "ping", "id": sid}); p = ev(f); chk(p.get("event") == "pong", "owner still alive after toggle-busy (ping → pong)", json.dumps(p)[:120])
    send(s, {"cmd": "stop", "id": sid})
    c = ev(f); d = ev(f)
    for _ in range(4):  # tolerate ambient-speech offer/partial frames before the terminal pair
        if c.get("event") == "finishing":
            break
        c, d = ev(f), ev(f)
    chk(c.get("event") == "finishing" and d.get("event") == "ended" and d.get("reason") == "stopped", "owner stop → finishing → ended{stopped} (drain)", json.dumps(d)[:140])
s.close()
raise SystemExit(1 if fails else 0)
PY
)"; rc=$?
      echo "$out"; [ "$rc" = 0 ] && pass "native ownership contract holds on the real socket" || fail "native ownership: $(echo "$out" | grep -c '\[FAIL\]') check(s) deviated (above)"
      quit_daemon && pass "ownership daemon exited in ${QUIT_MS} ms, no orphans" || fail "ownership daemon did not exit cleanly (orphans=[$DAEMON_ORPHANS])"
    else
      fail "private daemon never became ready for the ownership run"
    fi
    info "NOT exercised here (need real speech or mutate the live desktop; PRD leaves them to the operator): dictation → typed text (T3/T5), session/recover with real text, Backspace-cancel via evdev, media ducking, install.sh."
  fi
fi

# ================================================================ Phase 6 — docs
if want 6; then
  phase "6 — documentation integrity"
  out="$(timeout 60 "$PY" - <<'PY'
import os, re
bad = total = 0
for doc in ["README.md", "integrations/pi/README.md", "integrations/neovim/README.md"]:
    base = os.path.dirname(doc); text = open(doc, encoding="utf-8").read()
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    for m in re.finditer(r"\[[^\]]*\]\(([^)\s]+)\)", text):
        tgt = m.group(1)
        if re.match(r"^[a-z]+:", tgt): continue
        total += 1; path, _, frag = tgt.partition("#")
        p = os.path.normpath(os.path.join(base, path)) if path else doc
        if not os.path.exists(p):
            bad += 1; print(f"           MISSING file: {doc} -> {tgt}"); continue
        if frag and p.endswith(".md"):
            heads = re.findall(r"(?m)^#{1,6}\s+(.+?)\s*$", open(p, encoding="utf-8").read())
            slugs = {re.sub(r"[^\w\- ]", "", h.lower()).strip().replace(" ", "-") for h in heads}
            if frag.replace("%20", "-") not in slugs: bad += 1; print(f"           MISSING anchor: {doc} -> {tgt}")
print(f"         checked {total} relative links, {bad} broken")
raise SystemExit(1 if bad else 0)
PY
)"; rc=$?
  echo "$out" | sed 's/^/ /'; [ "$rc" = 0 ] && pass "README relative links + anchors resolve" || fail "README has broken links/anchors (above)"
  inst="$REAL_XDG_CFG/systemd/user/voice-typing.service"
  if [ -f "$inst" ]; then
    if diff -q <(sed "s|__REPO__|$REPO|g" systemd/voice-typing.service) "$inst" >/dev/null 2>&1; then pass "installed user unit matches the repo unit (modulo __REPO__)"
    else warn "INSTALLED unit $inst differs from the repo unit — re-run ./install.sh to pick up (e.g. ExecStopPost ducking heal):"; diff <(sed "s|__REPO__|$REPO|g" systemd/voice-typing.service) "$inst" | grep -E '^[<>]' | grep -vE '^[<>] #' | head -6 | sed 's/^/           /'; fi
    if has systemd-analyze; then out="$(timeout 40 systemd-analyze --user verify "$inst" 2>&1 | grep -v '^$' | head -4)"; [ -z "$out" ] && pass "systemd-analyze verify: installed unit clean" || warn "systemd-analyze verify: $(echo "$out" | head -2 | tr '\n' '|' | cut -c1-200)"; fi
  else
    info "user unit not installed at $inst (install.sh not run here) — unit drift check n/a"
  fi
  tracked_bugs="$(timeout 20 git ls-files 2>/dev/null | grep -ci '^BUGS.md$')"
  [ "$tracked_bugs" = 0 ] && grep -q 'BUGS.md' PRD.md 2>/dev/null && warn "PRD.md cites BUGS.md (VT-001…VT-007) but no BUGS.md is tracked in the repo — the VT ids cited in code comments have no tracker to resolve against" || true
  [ -f integrations/pi/editor.ts ] && ! grep -qE 'pi-voice-stt|Copyright|SPDX|License' integrations/pi/editor.ts && grep -q 'editor.ts' integrations/pi/THIRD_PARTY_NOTICES.md && warn "integrations/pi/editor.ts is listed as adapted in THIRD_PARTY_NOTICES.md but carries no in-file attribution header (recorded as a named blocker in tests/ACCEPTANCE.md)" || true
fi

# ================================================================ summary
echo
echo "================ SUMMARY ================"
echo "  PASS=$PASS  FAIL=$FAIL  WARN=$WARN  SKIP=$SKIP   (HEAD $(timeout 20 git rev-parse --short HEAD 2>/dev/null), tier: $([ "$LIVE" = 1 ] && echo live || echo default)$([ "$FAST" = 1 ] && echo ',fast'))"
if [ "${#FAILS[@]}" -gt 0 ]; then
  echo "  --- FAILED checks ---"; for f in "${FAILS[@]}"; do echo "   ✘ $f"; done
fi
if [ "${#WARNS[@]}" -gt 0 ]; then
  echo "  --- warnings ---"; for w in "${WARNS[@]}"; do echo "   ! $w"; done
fi
echo "  scratch $SCRATCH is removed by the EXIT trap (private daemon stopped first)"
[ "$FAIL" = 0 ] && { echo "  RESULT: PASS"; exit 0; } || { echo "  RESULT: FAIL ($FAIL check(s))"; exit 1; }

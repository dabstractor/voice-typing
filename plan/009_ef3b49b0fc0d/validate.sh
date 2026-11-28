#!/usr/bin/env bash
# validate.sh — comprehensive validation for voice-typing
# (HEAD 7412b56-era: retired Rev-4 bulk delivery, native v1 editor sessions, Pi + Neovim adapters)
#
# Validates the checkout at the current HEAD against the PRD and the repo's own documented
# test methodology:
#   * every pure pytest suite runs ONE FILE PER CALL under a GNU timeout, and every red is
#     set-diffed against the named G1 baseline inventories (tests/G1_BASELINE.md) — a NEW red
#     is a FAIL, a baselined legacy red is a NOTE (never silently "expected");
#   * the adapter gates: Pi `npm run typecheck` + `npm test`, Neovim `tests/run.sh`;
#   * product-contract probes (config migration error for retired bulk-text, shipped defaults,
#     PRD Rev 3(3d) injector pacing, daemon import purity, README-vs-code drift);
#   * read-only live E2E against the systemd user unit (never arms, never restarts, never types);
#   * hermetic real-editor journeys: the repo's two-binary PTY smoke, plus an embedded
#     "real Pi + fake v1 daemon" journey (start → finals inserted → ACK → stop → undo).
#
# SAFETY CONTRACT (AGENTS.md):
#   * NEVER spawns, arms, restarts or quits the voice-typing daemon. Live checks are READ-ONLY
#     (status / session-without-copy / recover / usage exit codes / journal).
#   * NEVER mutates the desktop: no typing injection (subprocess.run is monkeypatched in the
#     pacing probe), no busctl/wpctl/pactl, no clipboard (session --copy is never run).
#   * Every non-trivial command is wrapped in an inner GNU `timeout` (exit 124 = wedged = FAIL);
#     the caller supplies the outer backstop (run as: timeout 1500 ./validate.sh).
#   * Scratch is a mktemp -d under /tmp (a RAM tmpfs) removed by an EXIT/INT/TERM trap; captured
#     logs are bounded (tail -n) and one line per suite is printed. Nothing unbounded is written.
#   * Heavy desktop/GPU harnesses (CUDA + real-ASR suites, virtual-mic E2E, duck evidence, G5 lab)
#     are OPT-IN via env flags and OFF by default — see Phase 6.
#
# Usage:
#   ./validate.sh                 # default: phases 0-5 (~8-10 min)
#   STRICT=1 ./validate.sh        # escalate WARNs (stale live daemon, drift) to FAILs
#   RUN_CUDA=1 ./validate.sh      # + real CUDA / real-ASR suites (T1/T7/T8; GPU, ~10-25 min)
#   RUN_MIC_E2E=1 ./validate.sh   # + tests/e2e_virtual_mic.sh (REBINDS the default audio source!)
#   SKIP_LIVE=1 ./validate.sh     # skip Phase 4 (no systemd unit on this machine)
#   SKIP_PTY=1 ./validate.sh      # skip Phase 5 (no pi / pi-bolt / tmux on this machine)

set -u

PY=.venv/bin/python
V=.venv/bin/voicectl
FAILS=0
WARNS=0
NOTES=0
TOT_PASS=0
TOT_FAIL=0
SCRATCH=$(mktemp -d /tmp/vt-validate.XXXXXX)
trap 'rm -rf "$SCRATCH"' EXIT INT TERM
export PYTHONDONTWRITEBYTECODE=1

say()  { printf '%s\n' "$*"; }
pass() { printf 'PASS  %s\n' "$*"; }
note() { NOTES=$((NOTES+1)); printf 'NOTE  %s\n' "$*"; }
warn() { WARNS=$((WARNS+1)); printf 'WARN  %s\n' "$*"; if [ "${STRICT:-0}" = "1" ]; then FAILS=$((FAILS+1)); fi; }
fail() { FAILS=$((FAILS+1)); printf 'FAIL  %s\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

# ---------------------------------------------------------------------------
say "=== voice-typing validation — $(date '+%F %T') — HEAD $(timeout 20 git rev-parse --short HEAD 2>/dev/null || echo '?') ==="

# --- Phase 0: preflight ------------------------------------------------------
say "--- Phase 0: preflight"
[ -x "$PY" ] || { fail "$PY missing (run the repo's install first: ./install.sh or uv sync)"; exit 1; }
if timeout 30 $PY -c "import sys; assert sys.version_info[:2] == (3, 12), sys.version" 2>/dev/null; then
  pass "python 3.12 venv (.venv)"
else
  fail "venv python is not 3.12 (pyproject: requires-python >=3.12,<3.13)"
fi
say "scratch: $SCRATCH (trap-cleaned; bounded logs; /tmp is a RAM tmpfs)"
# AGENTS.md Rule 3: /tmp is a RAM-backed tmpfs — a giant scratch/log file is a memory hazard.
# Size-only check (never read such a file); anything > 1 GiB is reported for deletion on sight.
GIANT=$(timeout 20 find /tmp -maxdepth 2 -type f -size +1G -printf '%s %p\n' 2>/dev/null | head -5)
[ -z "$GIANT" ] && pass "no scratch/log file > 1 GiB under /tmp (RAM-tmpfs hygiene)" \
  || warn "giant scratch under the RAM-backed /tmp — rm on sight, do not read: $(echo "$GIANT" | awk '{printf "%.1fG %s; ", $1/1073741824, $2}' | cut -c1-160)"

# --- Phase 1: static + adapter gates -----------------------------------------
say "--- Phase 1: static (no ruff/mypy/black config ships — README: 'pytest is the gate')"
if timeout 120 $PY -m compileall -q voice_typing >"$SCRATCH/compile.log" 2>&1; then
  pass "compileall voice_typing (syntax)"
else
  fail "compileall reported errors:"; head -20 "$SCRATCH/compile.log" | sed 's/^/        /'
fi
if have ruff; then
  # Informational static pass: ONLY the hard-defect classes (syntax errors, undefined names,
  # return/break outside function, duplicate argument). An undefined name is exactly the class
  # of the historic "missing import time" crash in the child abort handler.
  if timeout 120 ruff check voice_typing --select E9,F63,F7,F82,F821,F822,F823 \
       --output-format concise >"$SCRATCH/ruff.log" 2>&1; then
    pass "ruff hard-defect classes clean (E9,F63,F7,F82,F821-F823)"
  else
    fail "ruff found hard-defect-class issues:"; head -12 "$SCRATCH/ruff.log" | sed 's/^/        /'
  fi
else
  note "ruff not on PATH — skipped the informational undefined-name scan"
fi

# 1b. Pi adapter: typecheck + unit tests (the repo's own npm scripts).
PI_DIR=integrations/pi
if have npm && [ -d "$PI_DIR/node_modules/typescript" ]; then
  if (cd "$PI_DIR" && timeout 240 npm run typecheck >"$SCRATCH/pi-tsc.log" 2>&1); then
    pass "integrations/pi: npm run typecheck (tsc --noEmit)"
  else
    fail "integrations/pi typecheck FAILED:"; tail -12 "$SCRATCH/pi-tsc.log" | sed 's/^/        /'
  fi
  if (cd "$PI_DIR" && timeout 300 npm test >"$SCRATCH/pi-test.log" 2>&1); then
    pass "integrations/pi: npm test — $(grep -E '^ℹ (pass|fail|skipped) ' "$SCRATCH/pi-test.log" | tr -s ' ' | tr '\n' ';')"
  else
    fail "integrations/pi npm test FAILED:"; grep -E '^(✖|not ok)|^ℹ (pass|fail) ' "$SCRATCH/pi-test.log" | head -12 | sed 's/^/        /'
  fi
else
  warn "integrations/pi toolchain unavailable (npm or node_modules/typescript missing — run: cd integrations/pi && npm install); TS gate skipped"
fi

# 1c. Neovim adapter: the Lua gate (syntax + 69-vector replay + fakes + real libuv pipe + PTY undo).
if have nvim; then
  if (cd integrations/neovim && timeout 420 sh tests/run.sh >"$SCRATCH/nvim.log" 2>&1); then
    pass "integrations/neovim: tests/run.sh — $(tail -n 1 "$SCRATCH/nvim.log")"
  else
    fail "integrations/neovim tests/run.sh FAILED:"; grep -E 'FAIL|Error|assert' "$SCRATCH/nvim.log" | head -10 | sed 's/^/        /'
  fi
else
  warn "nvim not on PATH — Neovim adapter gate skipped"
fi

# --- Phase 2: Python unit suites (one file per call, GNU timeout per file) ---
say "--- Phase 2: pure pytest suites (one file per call; reds set-diffed vs G1_BASELINE.md)"
HEAVY='test_feed_audio.py|test_streaming.py|test_cuda_check.py|test_recorder_host.py'
mkdir -p "$SCRATCH/seen"
: >"$SCRATCH/suites.txt"
for f in $(ls tests/test_*.py | sort); do
  b=$(basename "$f")
  if echo "$b" | grep -qE "^($HEAVY)$"; then continue; fi   # GPU / real-ASR: Phase 6
  case "$b" in
    tests/test_daemon.py) TMO=500;;        # CPU-only, ~16 s; wedge backstop per AGENTS.md
    *)                    TMO=300;;
  esac
  timeout "$TMO" $PY -m pytest "$f" -q --tb=no -rfs -p no:cacheprovider >"$SCRATCH/$b.out" 2>&1
  rc=$?
  tail -n 120 "$SCRATCH/$b.out" >"$SCRATCH/$b.tail"
  last=$(tail -n 1 "$SCRATCH/$b.tail" | cut -c1-110)
  p=$(grep -o '[0-9]* passed'  <<<"$last" | grep -o '[0-9]*'); p=${p:-0}
  x=$(grep -o '[0-9]* failed'  <<<"$last" | grep -o '[0-9]*'); x=${x:-0}
  TOT_PASS=$((TOT_PASS+p)); TOT_FAIL=$((TOT_FAIL+x))
  grep -E '^FAILED' "$SCRATCH/$b.tail" | sed "s/^FAILED tests\/$b:://; s/ - .*//" | sort >"$SCRATCH/seen/$b"
  echo "$b :: rc=$rc :: passed=$p failed=$x :: $last" >>"$SCRATCH/suites.txt"
  [ "$rc" = "124" ] && fail "suite $b TIMED OUT ($TMO s) — wedge vector (AGENTS.md)"
done

# The named G1 inventories (tests/G1_BASELINE.md: "Failure inventory" + "G1 CPU addendum"), embedded
# verbatim so a baseline-file edit can never silently widen what counts as "expected".
base() { printf '%s\n' "$2" | sort >"$SCRATCH/base.$1"; }
base test_streaming_commit "test_commit_advances_checkpoint_next_partial_diffs_against_empty_tail
test_commit_checkpoint_guard_context_is_screen_truth
test_commit_empty_delta_types_only_the_space
test_commit_extend_applies_casing_guard_to_the_delta
test_commit_extend_strips_spurious_mid_sentence_period
test_commit_frozen_absorbs_tail_and_types_separator
test_commit_shorter_final_backspaces_only_the_extra
test_commit_space_type_failure_keeps_checkpoint_at_boundary
test_frozen_commit_space_type_failure_absorbs_nothing
test_reset_session_clears_everything_including_frozen"
base test_streaming_core "test_mid_sentence_capitalized_partials_extend_case_insensitively
test_no_separator_after_clean_commit"
base test_streaming_freeze "test_cancel_then_resume_restores_live_delta_typing
test_note_user_keypress_frozen_commit_absorbs_then_boundary_lifts_and_next_types
test_rejected_final_freeze_lives_until_resume_then_next_utterance_types
test_session_frozen_tail_late_commit_absorbs_plus_separator_and_stays_frozen"
base test_daemon "test_cancel_suppression_drops_racing_final_and_clears_on_sentinel
test_cfg_to_kwargs_calls_resolve_with_cfg_defaults
test_cfg_to_kwargs_cuda_path
test_lost_sentinel_self_heals_after_timeout
test_on_final_clears_final_pending
test_on_final_emits_structured_latency_line
test_on_final_happy_path_appends_space
test_on_final_lock_held_across_type_text
test_on_final_serializes_two_concurrent_callbacks
test_on_final_streaming_commit_types_via_engine
test_on_final_streaming_pushes_context_prompt_to_host
test_on_final_streaming_revise_minimal_diff
test_on_final_typing_raises_is_caught_and_record_still_happens
test_on_final_user_keypress_frozen_commit_absorbs_then_unfreezes
test_refresh_context_prompt_missing_host_seam_is_silent_noop
test_resolved_device_unaffected_by_cuda_check_failure
test_sentinel_consume_clears_suppress_since
test_status_device_reseeded_not_stale_after_child_death
test_status_device_reseeded_not_stale_after_idle_unload
test_stop_within_session_stray_partial_after_final_disarms_immediately"

BASELINED=0; NEW_REDS=0; GONE=0
for trio in test_streaming_commit test_streaming_core test_streaming_freeze test_daemon; do
  news=$(comm -13 "$SCRATCH/base.$trio" "$SCRATCH/seen/$trio.py")
  gone=$(comm -23 "$SCRATCH/base.$trio" "$SCRATCH/seen/$trio.py")
  BASELINED=$((BASELINED + $(wc -l <"$SCRATCH/base.$trio")))
  if [ -n "$news" ]; then
    NEW_REDS=$((NEW_REDS + $(printf '%s\n' "$news" | wc -l)))
    fail "NEW unbaselined red(s) in tests/$trio.py:"; printf '%s\n' "$news" | sed 's/^/        /'
  fi
  if [ -n "$gone" ]; then
    GONE=$((GONE + $(printf '%s\n' "$gone" | wc -l)))
    note "baselined red(s) now GREEN in tests/$trio.py (demonstrated fix — add a dated row to tests/G1_BASELINE.md):"
    printf '%s\n' "$gone" | sed 's/^/        /'
  fi
done
# Every OTHER file must be fully green (no baseline exists for it).
while IFS= read -r line; do
  b=${line%% ::*}; [ -f "$SCRATCH/seen/$b" ] || continue
  case "$b" in test_streaming_commit.py|test_streaming_core.py|test_streaming_freeze.py|test_daemon.py) continue;; esac
  if [ -s "$SCRATCH/seen/$b" ]; then
    n=$(wc -l <"$SCRATCH/seen/$b"); NEW_REDS=$((NEW_REDS+n))
    fail "tests/$b: $n red test(s), none baselined:"; sed 's/^/        /' "$SCRATCH/seen/$b"
  fi
done <"$SCRATCH/suites.txt"
SKIPS=$(cat "$SCRATCH"/*.tail 2>/dev/null | grep -c '^SKIPPED' || true)
say "pure suites: $(wc -l <"$SCRATCH/suites.txt") files, $TOT_PASS passed, $TOT_FAIL failed ($BASELINED baselined legacy reds, $NEW_REDS new), $SKIPS skipped"
[ "$NEW_REDS" = "0" ] && pass "set-diff: every red is in the G1 baseline inventory (0 new)"
[ "$BASELINED" != "0" ] && note "$BASELINED legacy reds remain baselined (lazy-separator / compute-type drift) — reconciliation per PRD R.7 G1 is still open"
[ "$SKIPS" != "0" ] && warn "$SKIPS skipped test(s) in the pure suites (see 'SKIPPED' lines) — skips hide unverified claims"

# --- Phase 3: product-contract probes (hermetic; nothing here touches the desktop) ---
say "--- Phase 3: product-contract probes"
C3=$(timeout 60 $PY - <<'EOF'
import sys
from voice_typing.config import VoiceTypingConfig
out = []
def rej(**tbl):
    try:
        VoiceTypingConfig.from_toml(tbl); return "loaded"
    except ValueError as e:
        return "rejected" if "retired" in str(e) else "rejected-other"
r1 = rej(output={"delivery": "bulk-text"})
r2 = rej(output={"delivery": "bulk-text", "streaming": True}, asr={"graceful_stop": False}, cancel={"keypress_action": "disarm"})
c = VoiceTypingConfig()
tm = VoiceTypingConfig.from_toml({"output": {"backend": "tmux"}})
out.append(f"bulk_bare={r1}"); out.append(f"bulk_triple={r2}")
out.append(f"defaults={c.cancel.keypress_action},{c.asr.graceful_stop},{c.output.streaming},{c.output.delivery},{c.audio.duck_mode}")
out.append(f"tmux_alias={tm.output.backend}")
repo = VoiceTypingConfig.from_toml_file("config.toml")
out.append(f"repo_toml={repo.cancel.keypress_action},{repo.asr.graceful_stop},{repo.output.streaming},{repo.output.delivery},{repo.audio.duck_mode}")
print(" ".join(out))
EOF
)
echo "      $C3"
if grep -q 'bulk_bare=rejected bulk_triple=rejected' <<<"$C3"; then
  pass "retired output.delivery=bulk-text is a migration error at load — with AND without the old precondition triple (PRD 'Current output scope')"
else fail "bulk-text migration gate drift: $C3"; fi
if grep -q 'defaults=disarm,False,True,stream-edit,mpris' <<<"$C3" && grep -q 'repo_toml=disarm,False,True,stream-edit,mpris' <<<"$C3"; then
  pass "shipped defaults = PRD Rev 3: keypress HALT (disarm), IMMEDIATE stop (graceful_stop=false), streaming on, stream-edit, duck mpris (config.py == config.toml)"
else fail "shipped-default drift (config.py vs config.toml vs PRD): $C3"; fi
grep -q 'tmux_alias=ydotool' <<<"$C3" \
  && pass "legacy backend=\"tmux\" loads as \"ydotool\" (compat alias, no tmux operations)" \
  || fail "tmux compat alias drift: $C3"

# Daemon import purity (PRD §4.2bis): the daemon process must never import the ASR stack.
IMP=$(timeout 90 $PY -c "
import sys, voice_typing.daemon, voice_typing.ctl
bad = sorted({m.split('.')[0] for m in sys.modules if m.split('.')[0] in ('realtimestt','torch','ctranslate2','faster_whisper','pyaudio')})
print(','.join(bad) or 'NONE')" 2>&1 | tail -1)
[ "$IMP" = "NONE" ] \
  && pass "daemon/ctl import purity: no realtimestt/torch/ctranslate2/faster_whisper/pyaudio in the daemon process (~0 VRAM at boot)" \
  || fail "daemon import purity broken — heavy modules imported: $IMP"

# PRD Rev 3 (3d) injector pacing MUST (~12 ms/char; sub-2 ms press/release bursts get dropped).
# SAFETY (NEW-002 follow-up): make_backend("ydotool") injects a LIVE ydotoold SOCKET client —
# press_backspace via that client sends REAL uinput events (no subprocess, so the argv
# recorder cannot see OR stop it; the original probe injected 3 real backspaces into the
# operator's focused window). The ydotool leg therefore constructs YdotoolBackend() DIRECTLY
# (client=None keeps the CLI path — no socket, no real events) and the socket route's pacing
# is asserted from the client's module constants instead.
PACE=$(timeout 60 $PY - 2>&1 <<'EOF' | tail -c 400
import voice_typing.typing_backends as tb
from voice_typing.config import VoiceTypingConfig
calls = []
tb.subprocess.run = lambda cmd, check=True: calls.append(cmd)      # NO real keystrokes, ever
import dataclasses
import voice_typing.ydotoold_client as yc
def out_cfg(backend):
    return dataclasses.replace(VoiceTypingConfig().output, backend=backend)
for name in ("wtype", "ydotool", "null"):
    calls.clear()
    if name == "ydotool":
        b = tb.YdotoolBackend()          # client=None -> CLI path (never a live socket client)
    else:
        b = tb.make_backend(out_cfg(name))
    b.type_text("abc"); b.press_backspace(3)
    t = next((c for c in calls if c[0] != "ydotool" or c[1] == "type"), None)
    k = next((c for c in calls if c[:2] == ["ydotool", "key"]), None)
    if k is None and calls and "-d" in calls[-1]:
        k = calls[-1]        # wtype's own backspace argv carries its -d (same pace as type)
    def opt(c, flag):
        if c and flag in c:
            try: return float(c[c.index(flag) + 1])
            except (ValueError, IndexError): pass
        return 0.0
    dt = opt(t, "-d") if (t and "-d" in t) else opt(t, "--key-delay")
    dk = opt(k, "-d")
    print(f"{name}_type_ms={dt:g} {name}_key_ms={dk:g} {name}_spawns={len(calls)} ", end="")
print(f"socket_contact_s={yc._CONTACT_GAP_S:g} socket_char_gap_s={yc._CHAR_GAP_S:g}")
EOF
)
echo "      $PACE"
WT=$(grep -o 'wtype_type_ms=[0-9.]*' <<<"$PACE" | cut -d= -f2); YT=$(grep -o 'ydotool_type_ms=[0-9.]*' <<<"$PACE" | cut -d= -f2); YK=$(grep -o 'ydotool_key_ms=[0-9.]*' <<<"$PACE" | cut -d= -f2)
SC=$(grep -o 'socket_contact_s=[0-9.]*' <<<"$PACE" | cut -d= -f2); SG=$(grep -o 'socket_char_gap_s=[0-9.]*' <<<"$PACE" | cut -d= -f2)
if awk -v a="$WT" -v b="$YT" -v c="$YK" 'BEGIN{exit !(a<12 || b<12 || c<6)}'; then
  fail "PRD Rev 3(3d) injector pacing MUST (~12 ms/char; >=6 ms press->release contact) not met: wtype -d $WT ms, ydotool --key-delay $YT ms, ydotool key -d $YK ms"
else
  pass "injector pacing meets PRD Rev 3(3d): $PACE"
fi
if awk -v c="$SC" -v g="$SG" 'BEGIN{exit !(c<0.006 || g<0.012)}'; then
  fail "ydotoold socket-client pacing below the Rev 3(3d) pace: contact ${SC}s (<0.006) / inter-char ${SG}s (<0.012) — the 18 ms/char socket route would drop bursts too"
else
  pass "ydotoold socket-client pacing meets Rev 3(3d): contact ${SC}s + inter-char ${SG}s = 18 ms/char"
fi
grep -q 'null_spawns=0' <<<"$PACE" && pass "null backend spawns no injector process (headless-safe)" || fail "null backend spawned a process: $PACE"

# voicectl usage contract (argparse-only: none of these contacts the daemon or arms anything).
for args in "" "definitely-not-a-command" "start-lite" "recover --copy" "session --copy status"; do
  timeout 15 $V $args >/dev/null 2>"$SCRATCH/usage.err"; rc=$?
  [ "$rc" = "64" ] || fail "voicectl [$args] -> exit $rc (want 64 usage): $(head -1 "$SCRATCH/usage.err" | cut -c1-120)"
done
pass "voicectl usage contract: no cmd / unknown cmd / start-lite / misplaced --copy and id -> exit 64"
H=$(timeout 15 $V --help 2>&1); for k in toggle-block toggle-stream start-block start-stream cancel session recover; do
  grep -q -- "$k" <<<"$H" || fail "voicectl --help does not list '$k'"
done
grep -q -- '--context-stdin' <<<"$H" || fail "voicectl --help does not document --context-stdin (start-context)"
pass "voicectl --help lists the PRD §4.8.1 command surface (block/stream, cancel, session, recover, --context-stdin)"

# README-vs-code drift pins (the top-level README is the user-facing contract).
say "--- Phase 3b: README drift pins (user-facing docs vs shipped behavior)"
readme_has() { grep -q -F -- "$1" README.md; }
readme_has 'opt-in bulk delivery' && readme_has 'Requires `output.streaming=true`' \
  && fail "README documents output.delivery=\"bulk-text\" as opt-in with a precondition triple — code rejects it unconditionally with a migration error (config.py)" \
  || pass "README no longer presents retired bulk-text as opt-in"
readme_has 'Any other keypress freezes the fragment instead' \
  && fail "README says a non-Backspace keypress FREEZES the fragment — shipped default is cancel.keypress_action=\"disarm\" (Rev 3 HALT); README never documents the key" \
  || pass "README matches the Rev 3 keypress HALT default"
readme_has 'the graceful drain lets the in-flight commit land first' \
  && fail "README says a stop drains the in-flight commit first — shipped default is asr.graceful_stop=false (IMMEDIATE stop, Rev 3); README never documents the key" \
  || pass "README matches the Rev 3 immediate-stop default"
readme_has 'rate-limited (≥300 ms apart' \
  && fail "README says rewind cycles are rate-limited >=300 ms — code: streaming._REVISION_DEBOUNCE_S = 2.0 (PRD: >=2 s persisted divergence)" \
  || pass "README matches the 2 s revision-debounce constant"
readme_has 'Super+Alt+Backspace' \
  && fail "README presents a shipped 'Super+Alt+Backspace' bind (voicectl cancel) while also stating the project ships no bindings; install.sh installs none (PRD §4.10)" \
  || pass "README does not claim a shipped keybind"
miss=""; for k in 'voicectl recover' 'context-stdin' 'integrations/pi' 'integrations/neovim'; do readme_has "$k" || miss="$miss $k"; done
[ -z "$miss" ] && pass "README documents the native-recovery / context-start commands and both editor adapters" \
  || fail "README (P1.M2.T4.S1 README sync is still Planned) does not mention:$miss"

# --- Phase 4: live E2E (READ-ONLY; never arms, never restarts, never types) --
if [ "${SKIP_LIVE:-0}" = "1" ]; then
  warn "SKIP_LIVE=1 — Phase 4 (read-only live E2E) skipped"
else
say "--- Phase 4: live E2E (read-only against the systemd user unit)"
if timeout 15 systemctl --user is-active voice-typing >/dev/null 2>&1; then
  pass "systemd user unit voice-typing is active"
else
  fail "systemd user unit voice-typing is NOT active (README 'First run' journey broken)"
fi
STATUS=$(timeout 15 $V status 2>"$SCRATCH/status.err"); SRC=$?
if [ "$SRC" = "0" ]; then
  miss=""; for k in "^listening: " "^mode: " "^phase: " "^device: " "^mic: " "^context-prompt: " "^delivery: "; do
    grep -q "$k" <<<"$STATUS" || miss="$miss $k"
  done
  [ -z "$miss" ] && pass "voicectl status serves the documented field set" || fail "voicectl status missing fields:$miss"
  echo "$STATUS" | grep -v -E '^(partial|last):' | sed 's/^/      /'
else
  fail "voicectl status exited $SRC (124 = wedged daemon): $(head -2 "$SCRATCH/status.err")"
fi
SESS=$(timeout 15 $V session 2>"$SCRATCH/sess.err"); SRC=$?
if [ "$SRC" = "0" ] && [ -n "$SESS" ]; then pass "voicectl session: prints the last completed session (rc=0, no clipboard use)"
elif [ "$SRC" = "1" ]; then pass "voicectl session: no completed session yet (rc=1, contract) — $(head -1 "$SCRATCH/sess.err" | cut -c1-100)"
else fail "voicectl session unexpected rc=$SRC: $(head -1 "$SCRATCH/sess.err")"; fi
REC=$(timeout 15 $V recover 2>&1); RC=$?
if [ "$RC" = "0" ] || { [ "$RC" = "1" ] && ! grep -qi 'traceback\|unknown command' <<<"$REC"; }; then
  pass "voicectl recover contract (rc=$RC): $(head -1 <<<"$REC" | cut -c1-110)"
else fail "voicectl recover unexpected rc=$RC: $(head -2 <<<"$REC" | tr '\n' ' ' | cut -c1-160)"; fi
timeout 15 journalctl --user -u voice-typing -n 3 --no-pager >/dev/null 2>&1 && pass "daemon journal readable" || warn "journalctl could not read the unit journal"
# Stale-daemon detection: the running process must not predate the code it is serving.
MP=$(timeout 15 systemctl --user show voice-typing -p MainPID --value 2>/dev/null)
if [ -n "${MP:-}" ] && [ "$MP" != "0" ]; then
  START=$(ps -o lstart= -p "$MP" 2>/dev/null); START_S=$(date -d "$START" +%s 2>/dev/null || echo 0)
  NEWEST=$(ls -t voice_typing/*.py | head -1); CODE_S=$(stat -c%Y "$NEWEST")
  if [ "$START_S" -lt "$CODE_S" ]; then
    warn "LIVE DAEMON IS STALE: MainPID $MP started $START, before $NEWEST was modified ($(date -d @"$CODE_S" '+%F %T')) — editor-start/recover are rejected until: systemctl --user restart voice-typing (operator action; NOT done by this script)"
  else
    pass "live daemon ($MP, started $START) is newer than every voice_typing/*.py source"
  fi
fi
INST="$HOME/.config/systemd/user/voice-typing.service"
if [ -f "$INST" ]; then
  if grep -q '^ExecStopPost=.*voice_typing.ducking_heal' "$INST"; then
    pass "installed unit carries the ExecStopPost ducking crash-heal (README 'Media ducking')"
  else
    warn "installed unit $INST lacks ExecStopPost=… ducking_heal (repo unit + README promise it) — re-run ./install.sh; with audio.duck_mode=volume a crash can leave the sink ducked"
  fi
  if grep -q 'ExecStart=.*launch_daemon.sh' "$INST"; then
    pass "installed unit ExecStart is the LD_LIBRARY_PATH wrapper (launch_daemon.sh)"
  else
    fail "installed unit ExecStart is not launch_daemon.sh (cuDNN libs would not resolve — PRD §4.4/§4.9)"
  fi
else
  warn "no installed unit at $INST (install.sh not run on this machine)"
fi
fi

# --- Phase 5: hermetic real-editor E2E (isolated tmux socket/HOME/XDG; no live daemon) --
if [ "${SKIP_PTY:-0}" = "1" ]; then
  warn "SKIP_PTY=1 — Phase 5 (real-editor journeys) skipped"
elif ! have tmux; then
  warn "tmux not on PATH — Phase 5 skipped"
else
say "--- Phase 5: hermetic real-editor journeys (dedicated tmux -L vtwrap, isolated HOME/XDG, bounded)"
PI_UP="${PI_SMOKE_BIN_UPSTREAM:-$HOME/.local/bin/pi}"; PI_BOLT="${PI_SMOKE_BIN_BOLT:-$HOME/.local/bin/pi-bolt}"
BINS=""; [ -x "$PI_UP" ] && BINS="$BINS $PI_UP"; [ -x "$PI_BOLT" ] && BINS="$BINS $PI_BOLT"
[ -z "$BINS" ] && warn "neither $PI_UP nor $PI_BOLT exists — Phase 5 skipped"
for bin in $BINS; do
  # 5a. The repo's own two-binary smoke (mount / preserved keys / mock peer / invoke / reload).
  timeout 240 env PI_WRAPPER_SMOKE=1 $PY tests/pi_wrapper_smoke.py --bin "$bin" >"$SCRATCH/smoke.log" 2>&1; rc=$?
  np=$(grep -c '^\s*\[PASS\]' "$SCRATCH/smoke.log"); nf=$(grep -c '^\s*\[FAIL\]' "$SCRATCH/smoke.log")
  if [ "$rc" = "0" ]; then
    pass "$(basename "$bin"): repo PTY smoke exit 0 ($np PASS legs)"
  else
    fail "$(basename "$bin"): tests/pi_wrapper_smoke.py exits $rc ($np PASS / $nf FAIL legs) — integrations/pi/README.md claims 'both binaries, exit 0'; first red: $(grep -m1 '\[FAIL\]' "$SCRATCH/smoke.log" | cut -c1-150)"
  fi
done
# 5b. Embedded journey: REAL pi + a FAKE v1 daemon peer (PRD §4.8.1 B). Proves the wire protocol
#     end-to-end on the actual editor: context-seeded Start -> listening -> two finals spliced at a
#     mid-draft caret with §C spacing -> verified ACKs -> Stop -> finishing/ended -> one Undo per final.
cat >"$SCRATCH/journey.py" <<'PYEOF'
import importlib.util, json, os, shutil, socket, subprocess, sys, tempfile, threading, time
REPO = os.getcwd()
spec = importlib.util.spec_from_file_location("h", os.path.join(REPO, "tests", "pi_wrapper_smoke.py"))
h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)
pi_bin = os.path.abspath(os.path.expanduser(sys.argv[1]))
scratch = tempfile.mkdtemp(prefix="vtjourney-")
xdg, home, proj = (os.path.join(scratch, n) for n in ("xdg", "home", "proj"))
sock = os.path.join(xdg, "voice-typing", "control.sock")
for d in (os.path.dirname(sock), home, proj): os.makedirs(d)
lock = threading.Lock(); rx = []; state = {"applied": [], "ended": False, "ctx": None}
def send(f, conn):
    try: conn.sendall((json.dumps(f) + "\n").encode())
    except OSError: pass
def handle(conn):
    buf = b""; sid = ""
    while True:
        try: data = conn.recv(65536)
        except OSError: break
        if not data: break
        buf += data
        while b"\n" in buf:
            raw, buf = buf.split(b"\n", 1)
            if not raw.strip(): continue
            m = json.loads(raw); c = m.get("cmd") or m.get("event"); sid = m.get("id", sid)
            if not c: continue
            with lock: rx.append((c, m.get("seq")))
            if c == "editor-start":
                state["ctx"] = m.get("context")
                send({"event": "starting", "id": sid}, conn)            # daemon _EVENT_SPECS: no "ok" key
                time.sleep(0.4); send({"event": "listening", "id": sid, "context_seeded": True}, conn)
                time.sleep(0.8); send({"event": "final", "id": sid, "seq": 1, "text": "there"}, conn)
            elif c == "ping": send({"event": "pong", "id": sid}, conn)
            elif c == "applied":
                with lock: state["applied"].append(m.get("seq"))
                if m.get("seq") == 1:
                    time.sleep(0.6); send({"event": "final", "id": sid, "seq": 2, "text": "friends"}, conn)
            elif c == "stop":
                send({"event": "finishing", "id": sid}, conn)
                time.sleep(0.3); send({"event": "ended", "id": sid, "reason": "stopped", "recoverable": False}, conn)
                with lock: state["ended"] = True
                time.sleep(0.5); break
    try: conn.close()
    except OSError: pass
def serve():
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); srv.bind(sock); srv.listen(8)
    while True:
        conn, _ = srv.accept(); threading.Thread(target=handle, args=(conn,), daemon=True).start()
threading.Thread(target=serve, daemon=True).start(); time.sleep(0.3)
try:
    env_cmd = ["env", "TERM=xterm-256color", f"XDG_RUNTIME_DIR={xdg}", f"HOME={home}",
               f"PATH={os.environ.get('PATH','')}", pi_bin, "-e", h.EXT]
    r = h.tmux("-f", "/dev/null", "new-session", "-d", "-s", h.SESS, "-x", "170", "-y", "40", "-c", proj, " ".join(env_cmd))
    assert r.returncode == 0, r.stderr
    h.dismiss_trust_prompt()
    assert h.wait_until(lambda: "[start]" in h.capture_pane(), h.SETTLE_S), "mount"
    h.send_keys("hello , world"); time.sleep(0.6)
    for _ in range(8): h.send_keys("Left")        # caret -> after "hello", before " , world"
    time.sleep(0.5)
    pane = h.capture_pane(); row, _ = h.find_border_line(pane); line = pane.splitlines()[row]
    cur = h.tmux("display-message", "-p", "-t", h.SESS, "#{cursor_x}").stdout.strip()
    def click(label):
        col = line.find(f"[{label}]") + 2
        h.send_keys("-l", f"\x1b[<0;{col+1};{row+1}M"); h.send_keys("-l", f"\x1b[<0;{col+1};{row+1}m")
    def draft(): return (h.draft_row(h.capture_pane()) or "").rstrip()
    d0 = draft()
    click("start"); time.sleep(4.5); d1 = draft()
    click("stop"); time.sleep(2.5); d2 = draft()
    h.send_keys("C--"); time.sleep(1.2); d3 = draft()      # tui.editor.undo = ctrl+-
    h.send_keys("C--"); time.sleep(1.2); d4 = draft()
    checks = [
        ("editor-start received", ("editor-start", None) in rx),
        ("context seed = pre-caret text", state["ctx"] == "hello"),
        ("ACK watermark applied=[1,2]", state["applied"] == [1, 2]),
        ("finals spliced at mid-draft caret", d1 == "hello there friends , world"),
        ("stop -> finishing/ended(stopped)", state["ended"] and ("stop", None) in rx),
        ("draft preserved across Stop", d2 == d1),
        ("one Undo removes exactly the last final", d3 == "hello there , world"),
        ("second Undo restores the original draft", d4 == d0 == "hello , world"),
        ("caret started mid-draft", cur == "5"),
    ]
    bad = [n for n, ok in checks if not ok]
    print(f"      cursor_x={cur} rx={rx} draft_after={d1!r}")
    print(f"JOURNEY {'PASS' if not bad else 'FAIL'} checks={len(checks)-len(bad)}/{len(checks)}" + (f" failed={bad}" if bad else ""))
    sys.exit(1 if bad else 0)
finally:
    subprocess.run(["tmux", "-L", h.TMUX_SOCK, "kill-server"], capture_output=True, timeout=15)
    shutil.rmtree(scratch, ignore_errors=True)
PYEOF
for bin in $BINS; do
  out=$(timeout 150 $PY "$SCRATCH/journey.py" "$bin" 2>&1); rc=$?
  echo "$out" | grep -v -E 'BrokenPipe|Traceback|File "|sendall' | tail -3 | sed 's/^/      /' | cut -c1-260
  if [ "$rc" = "0" ]; then pass "$(basename "$bin"): real-editor journey vs fake v1 daemon (seeded Start, 2 spliced finals, ACKs, Stop, Undo×2)"
  else fail "$(basename "$bin"): real-editor journey FAILED (rc=$rc): $(grep -m1 'JOURNEY FAIL' <<<"$out" | cut -c1-200)"; fi
done
fi

# --- Phase 6: opt-in heavy harnesses (OFF by default; each loads CUDA or mutates audio) --
if [ "${RUN_CUDA:-0}" = "1" ]; then
  say "--- Phase 6a: CUDA / real-ASR suites (RUN_CUDA=1; feed_audio, no mic)"
  printf '%s\n' test_a_delta_cadence test_b_commit_rewind_exact test_f_user_key_freeze test_g_stranded_tail | sort >"$SCRATCH/base.test_streaming"
  for f in test_cuda_check test_recorder_host test_feed_audio test_streaming; do
    timeout 900 $PY -m pytest "tests/$f.py" -q --tb=no -rf -p no:cacheprovider >"$SCRATCH/heavy_$f.out" 2>&1; rc=$?
    last=$(tail -n 1 "$SCRATCH/heavy_$f.out" | cut -c1-110)
    [ "$rc" = "124" ] && { fail "$f TIMED OUT (900 s) — wedge vector"; continue; }
    [ "$rc" = "0" ] && { pass "$f: $last"; continue; }
    grep '^FAILED' "$SCRATCH/heavy_$f.out" | sed "s/^FAILED tests\/$f.py:://; s/ - .*//" | sort >"$SCRATCH/seen/heavy_$f"
    if [ "$f" = "test_streaming" ]; then
      # T8: only the G1 watch set (tests/G1_BASELINE.md 'Watch set') is baselined.
      news=$(comm -13 "$SCRATCH/base.test_streaming" "$SCRATCH/seen/heavy_$f")
      gone=$(comm -23 "$SCRATCH/base.test_streaming" "$SCRATCH/seen/heavy_$f")
      [ -z "$news" ] && note "$f: $last — all reds are in the G1 watch set (T8 legacy lazy-separator pins)" \
                || { fail "$f: NEW red(s) outside the G1 watch set:"; printf '%s\n' "$news" | sed 's/^/        /'; }
      [ -n "$gone" ] && note "$f: watch-set red(s) now GREEN: $(echo "$gone" | tr '\n' ' ')"
    else
      fail "$f: $last"; sed 's/^/        /' "$SCRATCH/seen/heavy_$f"
      [ "$f" = "test_feed_audio" ] && note "test_feed_audio reds are ORDER-DEPENDENT (they pass with -k in isolation): suspect shared state from the session-scoped fixture (_DEPS)"
    fi
  done
fi
if [ "${RUN_MIC_E2E:-0}" = "1" ]; then
  say "--- Phase 6b: virtual-mic E2E (RUN_MIC_E2E=1; REBINDS the default audio source — trap restores it)"
  out=$(timeout 900 bash tests/e2e_virtual_mic.sh 2>&1 | tail -3); note "E2E tail: $out"
fi

# --- verdict -----------------------------------------------------------------
say "=== SUMMARY: FAILS=$FAILS WARNS=$WARNS NOTES=$NOTES ==="
if [ "$FAILS" = "0" ]; then
  say "VERDICT: PASS — pure suites match the G1 baselines with 0 new reds, adapter gates green, contracts hold, live read-only E2E and real-editor journeys green."
  exit 0
else
  say "VERDICT: FAIL — $FAILS gating failure(s). See the FAIL lines above."
  exit 1
fi

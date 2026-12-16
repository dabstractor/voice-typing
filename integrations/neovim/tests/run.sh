#!/bin/sh
# tests/run.sh — the Neovim Lua client gate (PRP P1.M2.T2.S1).
#
# Level 1: loadfile syntax on every module (headless nvim, the authoritative LuaJIT parser).
# Level 2: the 69-vector replay + fake-transport client suite (one nvim instance).
# Level 3: the real libuv-pipe suite vs the Python fake peer (its own nvim instance).
#
# AGENTS.md two-timeout rule: every command below is wrapped in an inner `timeout`;
# the CALLER (CI/agent) wraps this script in its own outer timeout (>= 150 s).
# The socket lives under tests/ and is removed on exit (a stray socket would pollute
# `git status` — the PRP's Level-4 scope guard wants ONLY source files there).
set -u

cd "$(dirname "$0")/.." # integrations/neovim/

NVIM="${NVIM:-nvim}"
REPO_ROOT="$(cd ../.. && pwd)"
PYTHON="$REPO_ROOT/.venv/bin/python"
[ -x "$PYTHON" ] || PYTHON=python3

status=0

echo "== Level 1: loadfile syntax =="
for f in lua/voice_typing/*.lua; do
  SYNTAX_FILE="$f" timeout 20 "$NVIM" --headless -u NONE -i NONE -n \
    -c 'lua assert(loadfile(os.getenv("SYNTAX_FILE"))); print("OK " .. os.getenv("SYNTAX_FILE"))' \
    -c 'qa!' >/dev/null 2>&1 || {
    echo "SYNTAX FAIL $f"
    status=1
  }
done

echo "== Level 2: vectors + client fake suite =="
timeout 60 "$NVIM" --headless -u NONE -i NONE -n -S tests/run.lua || status=1

echo "== Level 2b: target/guard suite (P1.M2.T2.S2) =="
timeout 60 "$NVIM" --headless -u NONE -i NONE -n -S tests/target_guard_test.lua || status=1

echo "== Level 2c: splice suite (P1.M2.T2.S3; includes the real-runtime PTY undo case) =="
timeout 120 "$NVIM" --headless -u NONE -i NONE -n -S tests/splice_test.lua || status=1

echo "== Level 2d: UI tripwire suite (P1.M2.T2.S5) =="
timeout 60 "$NVIM" --headless -u NONE -i NONE -n -S tests/ui_test.lua || status=1

echo "== Level 2e: actions controller suite (P1.M3.T2.S1) =="
timeout 60 "$NVIM" --headless -u NONE -i NONE -n -S tests/actions_test.lua || status=1

echo "== Level 2f: setup/command/plugs surface suite (P1.M3.T2.S2) =="
timeout 60 "$NVIM" --headless -u NONE -i NONE -n -S tests/setup_test.lua || status=1

echo "== Level 2g: native streaming (partial) suite =="
timeout 60 "$NVIM" --headless -u NONE -i NONE -n -S tests/partial_test.lua || status=1

echo "== Level 2h: hotkey dispatch suite (P1.M1.T5.S1) =="
timeout 60 "$NVIM" --headless -u NONE -i NONE -n -S tests/hotkey_test.lua || status=1

echo "== Level 3: real pipe suite =="
SOCK="$PWD/tests/.pipe_test.sock"
rm -f "$SOCK"
timeout 90 "$PYTHON" tests/fake_peer.py --path "$SOCK" &
peer=$!
i=0
while [ ! -S "$SOCK" ] && [ "$i" -lt 50 ]; do # bounded readiness poll (<= 5 s)
  i=$((i + 1))
  sleep 0.1
done
if [ ! -S "$SOCK" ]; then
  echo "PIPE FAIL: fake peer never bound $SOCK"
  status=1
else
  VT_PIPE_TEST_SOCK="$SOCK" timeout 60 "$NVIM" --headless -u NONE -i NONE -n \
    -S tests/transport_pipe_test.lua || status=1
fi
kill "$peer" 2>/dev/null
wait "$peer" 2>/dev/null
rm -f "$SOCK"

if [ "$status" -eq 0 ]; then
  echo "run.sh: ALL GREEN"
else
  echo "run.sh: FAILURES (status=$status)"
fi
exit "$status"

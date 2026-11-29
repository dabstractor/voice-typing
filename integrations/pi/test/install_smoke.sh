#!/usr/bin/env bash
# integrations/pi/test/install_smoke.sh — the install/uninstall matrix in a tmp
# HOME (P1.M2.T1.S5). Hermetic: NOTHING outside the tmp tree is touched; the
# scripts under test resolve targets from flags/env only (no fixed paths, no
# display/compositor/tmux/systemd). Run: timeout 120 bash test/install_smoke.sh
#
# Matrix: symlink install · copy install (+ marker, no node_modules) · idempotent
# re-run (symlink + copy) · --dest override · refuse-foreign (byte-identical
# afterwards) · uninstall removes only our entry · uninstall absent → exit 0 ·
# dry-run writes nothing · bash -n clean on both scripts.
set -eu
cd "$(dirname "$0")/.."   # integrations/pi/

fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { echo "ok: $*"; }

TMP="$(mktemp -d "${TMPDIR:-/tmp}/vt-pi-install-smoke.XXXXXX")"
cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT
HOME="$TMP/home"
mkdir -p "$HOME"

# --- 0. syntax gate ----------------------------------------------------------------
timeout 30 bash -n install.sh || fail "install.sh: bash -n"
timeout 30 bash -n uninstall.sh || fail "uninstall.sh: bash -n"
pass "bash -n clean (install.sh, uninstall.sh)"

# --- 1. default symlink install into the tmp HOME's global dir ---------------------
timeout 30 env HOME="$HOME" PI_AGENT_DIR="$HOME/.pi/agent" ./install.sh \
	>/dev/null || fail "symlink install exited nonzero"
T="$HOME/.pi/agent/extensions/voice-typing-pi-integration"
[ -L "$T" ] || fail "default install is not a symlink"
[ "$(readlink -f "$T")" = "$(pwd -P)" ] || fail "symlink does not point at the package dir"
pass "default install: symlink into \${PI_AGENT_DIR:-\$HOME/.pi/agent}/extensions"

# --- 2. idempotent re-run (symlink survives, still ours) ----------------------------
timeout 30 env HOME="$HOME" PI_AGENT_DIR="$HOME/.pi/agent" ./install.sh \
	>/dev/null || fail "idempotent symlink re-run exited nonzero"
[ -L "$T" ] && [ "$(readlink -f "$T")" = "$(pwd -P)" ] || fail "re-run broke the symlink"
pass "idempotent re-run (symlink)"

# --- 3. --dest override + copy mode -------------------------------------------------
DEST="$(mktemp -d "$TMP/dest.XXXXXX")"
timeout 30 ./install.sh --dest "$DEST" --copy >/dev/null || fail "copy install exited nonzero"
C="$DEST/voice-typing-pi-integration"
[ -d "$C" ] && [ ! -L "$C" ] || fail "copy install did not produce a directory"
[ -f "$C/.voice-typing-marker" ] || fail "copy install missing our marker"
[ -f "$C/index.ts" ] || fail "copy install missing index.ts"
[ -d "$C/node_modules" ] && fail "copy install leaked node_modules"
pass "--dest override + copy mode (marker present, node_modules pruned)"

# --- 4. idempotent copy re-run -------------------------------------------------------
BEFORE="$(ls -d "$C")"
timeout 30 ./install.sh --dest "$DEST" --copy >/dev/null || fail "copy re-run exited nonzero"
[ -d "$C" ] || fail "copy re-run removed our entry"
pass "idempotent re-run (copy)"

# --- 5. refuse-foreign: a foreign dir at the target is left byte-identical ----------
FOREIGN="$(mktemp -d "$TMP/foreign.XXXXXX")"
mkdir -p "$FOREIGN/voice-typing-pi-integration"
echo "precious" >"$FOREIGN/voice-typing-pi-integration/data.txt"
SUM_BEFORE="$(cd "$FOREIGN" && find . -type f -exec sha256sum {} \; | sort | sha256sum)"
RC=0
timeout 30 ./install.sh --dest "$FOREIGN" >/dev/null 2>&1 || RC=$?
[ "$RC" = "3" ] || fail "foreign dir not refused (rc=$RC, want 3)"
SUM_AFTER="$(cd "$FOREIGN" && find . -type f -exec sha256sum {} \; | sort | sha256sum)"
[ "$SUM_BEFORE" = "$SUM_AFTER" ] || fail "foreign dir was modified"
pass "refuse-foreign (rc 3, foreign dir byte-identical)"

# --- 6. uninstall removes ONLY our entry ---------------------------------------------
timeout 30 ./uninstall.sh --dest "$DEST" >/dev/null || fail "uninstall exited nonzero"
[ -e "$C" ] && fail "uninstall left our copy behind"
[ -d "$DEST" ] || fail "uninstall removed the extensions dir itself"
[ -L "$T" ] || fail "uninstall touched a DIFFERENT target (the global symlink survived)"
pass "uninstall removes only our entry"

# --- 7. uninstall when absent → exit 0 ------------------------------------------------
timeout 30 ./uninstall.sh --dest "$DEST" >/dev/null || fail "uninstall (absent) exited nonzero"
pass "uninstall when absent exits 0"

# --- 8. uninstall refuses a foreign entry ---------------------------------------------
RC=0
timeout 30 ./uninstall.sh --dest "$FOREIGN" >/dev/null 2>&1 || RC=$?
[ "$RC" = "3" ] || fail "uninstall did not refuse the foreign dir (rc=$RC)"
[ -f "$FOREIGN/voice-typing-pi-integration/data.txt" ] || fail "uninstall removed a foreign dir"
pass "uninstall refuses foreign entries"

# --- 9. dry-run writes nothing ----------------------------------------------------------
DRY_DEST="$(mktemp -d "$TMP/dry.XXXXXX")"
OUT="$(timeout 30 ./install.sh --dest "$DRY_DEST" --dry-run)" || fail "dry-run exited nonzero"
echo "$OUT" | grep -q "dry-run — nothing written" || fail "dry-run did not announce itself"
[ -z "$(ls -A "$DRY_DEST")" ] || fail "dry-run wrote into the target dir"
[ -e "$DRY_DEST/voice-typing-pi-integration" ] && fail "dry-run created the entry"
pass "dry-run prints the plan and writes nothing"

# --- 10. the extension name is the contract --------------------------------------------
timeout 30 env HOME="$HOME" PI_AGENT_DIR="$HOME/.pi/agent" ./install.sh --dry-run | \
	grep -q "voice-typing-pi-integration" || fail "install plan does not name our extension"
pass "target name is voice-typing-pi-integration"

echo "install_smoke: ALL GREEN"

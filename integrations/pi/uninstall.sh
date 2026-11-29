#!/usr/bin/env bash
# integrations/pi/uninstall.sh — remove ONLY the voice-typing Pi extension
# (P1.M2.T1.S5). The mirror of install.sh: same target resolution, same
# refuse-foreign discipline, same "print the plan first" shape.
#
# Removes exactly ONE entry — the symlink/directory named
# `voice-typing-pi-integration` at the resolved target — and nothing else.
# A foreign entry at that path is REFUSED untouched (exit 3); when our entry is
# absent the script exits 0 with a note (idempotent uninstall).
#
# Target resolution (identical to install.sh; no hard-coded user paths):
#   1. --dest DIR            the exact extensions directory (must exist)
#   2. $PI_EXTENSIONS_DIR    an explicit extensions-directory override (must exist)
#   3. --project DIR         project-local: DIR/.pi/extensions (DIR must exist)
#   4. ${PI_AGENT_DIR:-$HOME/.pi/agent}/extensions   the documented global form
#
# Usage: ./uninstall.sh [--dest DIR | --project DIR] [--dry-run]
# Exit codes: 0 removed (or already absent / dry-run plan) · 1 usage error ·
# 3 refused (the entry at the target path is not ours).
set -eu

NAME="voice-typing-pi-integration"
DRY_RUN=0
DEST=""
PROJECT=""

print_usage() {
	echo "usage: $0 [--dest DIR | --project DIR] [--dry-run]" >&2
}

while [ "$#" -gt 0 ]; do
	case "$1" in
	--dest)
		[ "$#" -ge 2 ] || { print_usage; exit 1; }
		DEST="$2"
		shift 2
		;;
	--project)
		[ "$#" -ge 2 ] || { print_usage; exit 1; }
		PROJECT="$2"
		shift 2
		;;
	--dry-run)
		DRY_RUN=1
		shift
		;;
	-h | --help)
		print_usage
		exit 0
		;;
	*)
		echo "uninstall.sh: unknown argument: $1" >&2
		print_usage
		exit 1
		;;
	esac
done

# --- target resolution (identical to install.sh) ----------------------------------
if [ -n "${DEST:-}" ]; then
	[ -d "$DEST" ] || {
		echo "uninstall.sh: --dest directory does not exist: $DEST" >&2
		exit 1
	}
	DEST="$DEST/$NAME"
elif [ -n "${PI_EXTENSIONS_DIR:-}" ]; then
	[ -d "$PI_EXTENSIONS_DIR" ] || {
		echo "uninstall.sh: PI_EXTENSIONS_DIR does not exist: $PI_EXTENSIONS_DIR" >&2
		exit 1
	}
	DEST="$PI_EXTENSIONS_DIR/$NAME"
elif [ -n "${PROJECT:-}" ]; then
	[ -d "$PROJECT" ] || {
		echo "uninstall.sh: --project directory does not exist: $PROJECT" >&2
		exit 1
	}
	DEST="$PROJECT/.pi/extensions/$NAME"
else
	AGENT_DIR="${PI_AGENT_DIR:-$HOME/.pi/agent}"
	DEST="$AGENT_DIR/extensions/$NAME"
fi

echo "uninstall.sh: target  : $DEST"
echo "uninstall.sh: dry-run : $([ "$DRY_RUN" = 1 ] && echo yes || echo no)"

if [ ! -e "$DEST" ] && [ ! -L "$DEST" ]; then
	echo "uninstall.sh: nothing to remove — no entry at $DEST"
	exit 0
fi

# --- refuse to remove a foreign entry (only ours, only this name) ------------------
if [ -L "$DEST" ]; then
	: # a symlink named $NAME is ours by construction (we never link others)
elif [ -d "$DEST" ] && [ -f "$DEST/.voice-typing-marker" ]; then
	: # our copy (marker present)
else
	echo "uninstall.sh: REFUSED — $DEST exists and is not ours (remove it manually if you really mean it)" >&2
	exit 3
fi

if [ "$DRY_RUN" = 1 ]; then
	echo "uninstall.sh: dry-run — nothing removed. The plan:"
	echo "  rm -rf '$DEST'"
	echo "uninstall.sh: done (dry-run)."
	exit 0
fi

rm -rf "$DEST"
echo "uninstall.sh: removed. Reload pi (/reload) to drop the mounted extension."

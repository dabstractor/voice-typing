#!/usr/bin/env bash
# integrations/pi/install.sh — install the voice-typing Pi extension (P1.M2.T1.S5).
#
# Installs THIS directory as the extension named `voice-typing-pi-integration` —
# either as a SYMLINK (default; edits to this checkout hot-apply on /reload) or as
# a COPY (--copy; a frozen snapshot). Idempotent: re-running replaces ONLY our own
# entry; a foreign directory at the target path is refused untouched (exit 3).
#
# Target resolution (first match wins; no hard-coded user paths anywhere):
#   1. --dest <dir>            the exact directory to install into (created if missing)
#   2. $PI_EXTENSIONS_DIR      an explicit extensions-directory override
#   3. --project <dir>         project-local: <dir>/.pi/extensions (the dir must exist;
#                              pi trust-gates project-local extensions)
#   4. ${PI_AGENT_DIR:-$HOME/.pi/agent}/extensions   the documented global form
#
# Nothing outside the resolved target directory is ever written; no pi config,
# keybindings, or settings file is touched. No compositor/display/tmux/systemd
# dependency; no pi-voice-stt checkout required.
#
# Usage:
#   ./install.sh [--dest DIR | --project DIR] [--copy] [--dry-run]
#
# Exit codes: 0 installed (or a dry-run plan printed) · 1 usage/target error ·
# 3 refused (the target path exists and is not ours).
set -eu

NAME="voice-typing-pi-integration"
SRC="$(cd "$(dirname "$0")" && pwd -P)"
MODE="symlink"
DRY_RUN=0
DEST=""
PROJECT=""
USER_TARGET_ARGS=""   # echoed back as the matching uninstall command

print_usage() {
	echo "usage: $0 [--dest DIR | --project DIR] [--copy] [--dry-run]" >&2
	echo "  --dest DIR    install into DIR (created if missing)" >&2
	echo "  --project DIR install into DIR/.pi/extensions (DIR must exist; trust-gated by pi)" >&2
	echo "  --copy        copy this directory instead of symlinking (frozen snapshot)" >&2
	echo "  --dry-run     print the plan, write nothing" >&2
}

while [ "$#" -gt 0 ]; do
	case "$1" in
	--dest)
		[ "$#" -ge 2 ] || { print_usage; exit 1; }
		DEST="$2"
		USER_TARGET_ARGS="--dest '$2'"
		shift 2
		;;
	--project)
		[ "$#" -ge 2 ] || { print_usage; exit 1; }
		PROJECT="$2"
		USER_TARGET_ARGS="--project '$2'"
		shift 2
		;;
	--copy)
		MODE="copy"
		shift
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
		echo "install.sh: unknown argument: $1" >&2
		print_usage
		exit 1
		;;
	esac
done

# --- target resolution (first match wins; Critical #5: derived, never fixed) -----
if [ -n "${DEST:-}" ]; then
	# An explicit --dest may be created (the smoke matrix uses fresh tmp dirs);
	# its PARENT must exist so a typo cannot build a deep wrong tree.
	DEST_PARENT="$(dirname "$DEST")"
	[ -d "$DEST_PARENT" ] || {
		echo "install.sh: --dest parent does not exist: $DEST_PARENT" >&2
		exit 1
	}
	DEST="$DEST/$NAME"
elif [ -n "${PI_EXTENSIONS_DIR:-}" ]; then
	[ -d "$PI_EXTENSIONS_DIR" ] || {
		echo "install.sh: PI_EXTENSIONS_DIR does not exist: $PI_EXTENSIONS_DIR" >&2
		exit 1
	}
	DEST="$PI_EXTENSIONS_DIR/$NAME"
elif [ -n "${PROJECT:-}" ]; then
	[ -d "$PROJECT" ] || {
		echo "install.sh: --project directory does not exist: $PROJECT" >&2
		exit 1
	}
	DEST="$PROJECT/.pi/extensions/$NAME"
else
	AGENT_DIR="${PI_AGENT_DIR:-$HOME/.pi/agent}"
	DEST="$AGENT_DIR/extensions/$NAME"
fi
DEST_DIR="$(dirname "$DEST")"

echo "install.sh: source  : $SRC"
echo "install.sh: target  : $DEST ($MODE)"
echo "install.sh: dry-run : $([ "$DRY_RUN" = 1 ] && echo yes || echo no)"

# --- foreign-target refusal (Gotcha #11: never touch anything not ours) ----------
# Ours means: a symlink resolving to $SRC, or a directory carrying our marker.
if [ -e "$DEST" ] || [ -L "$DEST" ]; then
	ours=0
	if [ -L "$DEST" ] && [ "$(readlink -f "$DEST")" = "$SRC" ]; then
		ours=1
	elif [ -d "$DEST" ] && [ -f "$DEST/.voice-typing-marker" ]; then
		ours=1
	fi
	if [ "$ours" = 0 ]; then
		echo "install.sh: REFUSED — $DEST exists and is not ours (a foreign extension would be overwritten)" >&2
		exit 3
	fi
	echo "install.sh: existing entry is ours — replacing it (idempotent re-run)"
fi

if [ "$DRY_RUN" = 1 ]; then
	echo "install.sh: dry-run — nothing written. The plan:"
	if [ "$MODE" = "symlink" ]; then
		echo "  mkdir -p '$DEST_DIR' && ln -sfn '$SRC' '$DEST'"
	else
		echo "  mkdir -p '$DEST_DIR' && rm -rf '$DEST' && cp -a '$SRC' '$DEST'"
	fi
	echo "install.sh: done (dry-run)."
	exit 0
fi

# --- install (only inside the resolved target dir) ---------------------------------
mkdir -p "$DEST_DIR"
if [ "$MODE" = "symlink" ]; then
	ln -sfn "$SRC" "$DEST"
else
	cp -a "$SRC" "$DEST"
	# A runtime install needs no dev tree: drop node_modules (peer deps resolve
	# from the RUNNING app via jiti; tests belong to the checkout, not the copy).
	rm -rf "$DEST/node_modules"
	: >"$DEST/.voice-typing-marker"
fi

echo "install.sh: installed."
echo "install.sh: next steps:"
echo "  1. Open pi (or /reload a running one) — the widget line"
echo "     '○ voice-typing: Start · Stop · Cancel' appears above the editor."
echo "  2. Start/Stop/Cancel from the widget actions or the exposed callables —"
echo "     typing a /command into a NONEMPTY draft changes that draft; the widget"
echo "     and callables never do. Zero shortcuts are registered by default."
echo "  3. Optional mappings (you own the keys — see integrations/pi/README.md):"
echo "     import { createVoiceTypingExtension } from 'voice-typing-pi-integration/index.ts';"
echo "     export default function (pi) { createVoiceTypingExtension(pi, { mappings: [{ action: \"stop\", shortcut: \"ctrl+alt+v\" }] }); }"
echo "  4. Uninstall: uninstall.sh $([ -n "$USER_TARGET_ARGS" ] && echo "$USER_TARGET_ARGS")"

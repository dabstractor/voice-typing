#!/bin/sh
# voice_typing/status.sh — the tmux status-line helper (PRD §4.6; restored 2026-11-30).
#
# Prints ONE line for tmux's status-right `#(...)` substitution, read from the daemon's
# state.json: "" while idle, "🎤 <live partial>" while listening — so every tmux pane (a
# shell, a TUI, nvim, anything) carries the same listening indicator, with the words as they
# are spoken. A native editor session (nvim) also sets `listening`, so the mic shows there
# too; its own caret ghost carries the words. Called every `status-interval` (1 s).
#
#   set -g status-interval 1
#   set -g status-right "#(/path/to/voice-typing/voice_typing/status.sh)"
#
# POSIX sh + jq only. NO `set -e`: a missing (jq exit 2) or corrupt (5) state.json prints
# NOTHING and still exits 0 — a dead daemon must never put an error string in a status line.
# Truncated to MAX codepoints with a trailing "…" on overflow; `tmux set-environment
# VOICE_TYPING_STATUS_MAX 80` widens it. VOICE_TYPING_STATE_FILE overrides the state file
# (tests, or a non-default feedback.state_file).
STATE="${VOICE_TYPING_STATE_FILE:-${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/voice-typing/state.json}"
MAX="${VOICE_TYPING_STATUS_MAX:-60}"
jq -r --arg max "$MAX" '
  (if (.listening // false)
     then "🎤 " + (.partial // "" | gsub("[\\n\\r\\t]"; " "))  # one status line, always
     else "" end) as $line
  | ($max | tonumber) as $m
  | if ($line | length) > $m then $line[:($m - 1)] + "…" else $line end
' "$STATE" 2>/dev/null
exit 0

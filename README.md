# voice-typing

Fully-local voice typing for Linux. Speak into your mic and the recognized text is
typed into whatever window has focus. Built on RealtimeSTT
(faster-whisper / CTranslate2 on CUDA or CPU). The default focus-based typing backend
targets Wayland. The recognizer runs on your machine; nothing is sent to a cloud.
Offline mode is enforced: the launch wrapper (`launch_daemon.sh`) sets `HF_HUB_OFFLINE=1`,
so models load from the local cache with zero runtime network calls (the install prefetches
them).

## Requirements

- Linux with PipeWire (the daemon records the system default source).
- PortAudio (PyAudio dependency; install it with your distro's package manager).
- `uv` (the installer uses it to create/refresh `.venv/`).
- For default focus-based delivery: `wtype` and a Wayland compositor that supports its
  virtual keyboard protocol. Existing `hyprctl` toasts are optional, not a requirement.
- Optional: an NVIDIA GPU with CUDA drivers. The daemon falls back to CPU (slower).
- `wl-copy` — needed ONLY for `voicectl session --copy` (Wayland clipboard staging).
- systemd user session — required ONLY for the supplied installer/service
  (`./install.sh` installs and manages `voice-typing.service`). Running
  `.venv/bin/voice-typing-daemon` directly is supported without the unit. Keybindings
  are user-owned either way (this project does not ship or modify desktop keybindings —
  bind the `voicectl` commands in your own compositor config, see
  [Dictation commands](#dictation-commands-and-optional-shortcuts)), and when the unit
  is in use a wedged control socket can be stopped out of band with
  `systemctl --user stop voice-typing` (then `start` to resume).

## Install

From the repo root:

```
./install.sh
```

The script is idempotent and re-runnable. It does, in order:

1. Checks that `portaudio` (PyAudio's system dependency) is installed — phrased per
   distro where it can be: e.g. on Arch it runs `pacman -Q portaudio`, and if that fails
   it aborts with the exact `sudo pacman -S --noconfirm portaudio` command and asks you
   to re-run `./install.sh`. Hosts without `pacman` get a warning and continue (install
   portaudio yourself with your package manager).
2. `uv sync` (creates or refreshes `.venv/`).
3. A CUDA smoke that prints `VERDICT=cuda-ok` or `VERDICT=cpu-fallback-required`.
4. Prefetches the whisper models into `~/.cache/huggingface` (warn-only on miss).
5. Installs, daemon-reloads, enables, and restarts the systemd user unit.
6. Copies `config.toml` to `~/.config/voice-typing/config.toml` if absent (never
   overwrites an existing one).
7. Prints CLI usage and troubleshooting commands — a short usage SUBSET
   (`toggle|start|stop|status|cancel|session|recover|quit` plus session/recover notes); this README documents the full list — that subset plus `hotkey`, `vocab`, and the block/stream mode variants, fourteen commands in total (`voicectl --help` is the generated source of truth). It does not install keyboard
   bindings — keybindings are user-owned (bind the `voicectl` commands in your own
   compositor config; see
   [Dictation commands](#dictation-commands-and-optional-shortcuts)).

When install.sh finishes, the daemon is **running, NOT listening, and NOT loaded**
(~0 VRAM). It never hot-mics on boot and loads no models until the first
`voicectl toggle` (~1-3s). Run `voicectl toggle` (or the hotkey) to arm the mic.

## First run

A real-microphone smoke you run by hand. Use `voicectl` from your `PATH`, or run
`.venv/bin/voicectl` from the checkout if the launcher isn't on your `PATH`.

The first `voicectl toggle` (or `start`) each session takes ~1-3s to load the model —
`voicectl` prints `loading models… (first arm, ~1–3 s)` to stderr while it loads.
Subsequent arms are instant (the model stays resident until `quit` or 30 min disarmed;
see [Model lifecycle & VRAM](#model-lifecycle--vram)).

```
systemctl --user start voice-typing
voicectl toggle   # arms the mic
# speak. Words are typed into the focused window LIVE, revised in place as you talk.
# Watch the hyprctl toasts, or poll `voicectl status` / `state.json` for the live tail:
#   the first arm shows "Loading…" then "Recording"; later arms just "Recording";
#   disarming shows "Recording Stopped" (the ✔ final popup is optional — see feedback.notify_on_final).
voicectl toggle   # disarms
```

Expected behavior while listening: hyprctl toasts track Recording / Recording Stopped,
and stabilized text is typed into the focused window **as you speak** and revised in
place (see [Streaming dictation](#streaming-dictation)). A pause triggers the
commit/correction pass on the typed tail (plus the trailing space) but does **not** end
the session — the recognizer keeps listening; only `voicectl stop` (or toggle off)
disarms the mic. **Backspace** while a fragment is in flight cancels it. Arming also
pauses any playing MPRIS media (music/video) and your stop resumes it — media ducking is on
by default; see [Media ducking while listening](#media-ducking-while-listening) or set
`duck_mode = "off"`.

If the mic never arms or no text appears, the two knobs to reach for are the
microphone default source (Troubleshooting) and `asr.lite_post_speech_silence_duration`
(Configuration).

## Dictation commands and optional shortcuts

Run these commands directly or bind them in your own desktop or launcher configuration.
The project does not ship or modify desktop keybindings. If an older setup sourced a
shortcut file from this checkout, remove that source line and keep any desired shortcuts
in your own configuration.

- `voicectl toggle` arms or immediately stops dictation using `[output] streaming`
  (stop is IMMEDIATE by default — see `asr.graceful_stop` in the config table).
- `voicectl hotkey` — the focus router's single bind (opt-in, `backend = "auto"`):
  a focused Neovim with its client starts/stops its NATIVE session itself; every
  other window is a plain toggle (tmux paste, or keystrokes; the pane seed is opt-in
  via `output.tmux_pane_seed = true`). See
  [One key for tmux AND nvim](#one-key-for-tmux-and-nvim-voicectl-hotkey--backend--auto).
- The rest of the surface: `voicectl start` / `start-block` / `start-stream` arm only
  (never disarm); `voicectl stop` disarms only; `voicectl status` prints the live state;
  `voicectl quit` shuts the daemon down. `install.sh` prints only a short usage subset —
  this README is the full list (fourteen commands, the same set `voicectl --help`
  documents).
- `voicectl vocab add|list|remove|use …` teaches dictation your names and corrects
  recurring mishearings — daemon-less (works with the daemon stopped; see
  [Personal vocabulary](#personal-vocabulary)). Every arm command — `start`,
  `start-block`, `start-stream`, `toggle`, `toggle-block`, `toggle-stream` — also takes
  `--vocab NAME|default|off` to use that profile for THIS session instead of the saved
  selection (validated against the store before the daemon is contacted; unknown name →
  exit 64).
- **Exit codes** (every `voicectl` command): `0` success · `1` logical failure (daemon
  answered `ok:false` / no completed session) · `2` daemon not running (this code is
  reserved for that case alone) · `64` usage error — unknown command or flag, bad
  arguments, argparse included.
- `voicectl toggle-block` / `start-block` type only finalized text; `toggle-stream` /
  `start-stream` also type live partials. Both use system-wide keyboard injection by
  default: **block means final-only, not paste**. `voicectl status` reports the active mode
  as `output: stream|block`.
- `voicectl cancel` drops the current fragment in either mode. See
  [Backspace-cancel](#backspace-cancel-erase-the-in-flight-fragment).
- `voicectl session` prints the most recent completed dictation exactly as delivered
  (`--copy` stages it to the Wayland clipboard).
- `voicectl recover [ID]` prints an ENDED NATIVE EDITOR session's unconfirmed text — the
  recovery route for the editor integrations below (when a splice could not be verified,
  the words stay on the daemon, never typed). `voicectl start|start-block|start-stream
  --context-stdin <file>` arms dictation with the context seeded from stdin/a file instead
  of the focused editor — the CLI route for editors without an adapter (on the control
  socket this rides the `start-context` wire command; that name has deliberately no CLI
  spelling). Seed handling is bounded and fail-closed: the adapter/CLI reads at most the
  newest 4 KiB before your caret, and the daemon trims that to the model's prompt budget
  (223 tokens for `small.en`), keeping the NEWEST suffix without cutting mid-sentence; if
  the seed cannot be proven to fit the budget, the start FAILS with `load_failed`
  (`recoverable:false`) and nothing is armed — retry without context
  (`send_context=false`, or omit `--context-stdin`). While a native editor session owns
  the mic, EVERY start route — `start`, `start-block`, `start-stream`, `toggle`,
  `toggle-block`, `toggle-stream`, `toggle-lite`, `cancel`, and the `start-context` wire
  command — is rejected with the same native-busy envelope:
  `{ok:false, listening:false, busy:true, error:"busy: a native editor session owns the
  mic"}` (the context route adds `context_seeded:false`).
- If the control socket stops responding, `systemctl --user stop voice-typing` bypasses it.
  This intentionally stops the service; run `systemctl --user start voice-typing` to resume.

## Editor dictation (integrations/pi, integrations/neovim)

**Four ways text reaches a field** (pick one; details in the sections linked):

1. **Generic stream** — `toggle` / `start` / `toggle-stream` / `start-stream`:
   system-wide injection, live typed partials, minimal-diff revision →
   [Streaming dictation](#streaming-dictation).
2. **Generic block** — `toggle-block` / `start-block`: same system-wide injection,
   FINAL-ONLY typing (not paste) →
   [Dictation commands](#dictation-commands-and-optional-shortcuts).
3. **Focus context-only** — `voicectl start` / `start-block` / `start-stream
   --context-stdin <file>`: generic injection, but the ASR context is seeded from a
   file/stdin (the route for editors WITHOUT an adapter). Bounded 4 KiB read, trimmed
   to the model's prompt budget; fail-closed (`load_failed`) if the seed can't be proven
   to fit → the `--context-stdin` paragraph in
   [Dictation commands](#dictation-commands-and-optional-shortcuts).
4. **Pinned native editors** — `integrations/pi`, `integrations/neovim`, or
   `voicectl hotkey` with `backend = "auto"`: the editor owns the session; verified,
   undoable splices at the caret; Stop always drains, Cancel discards, target loss is
   recovery-only → the adapter bullets below and
   [One key for tmux AND nvim](#one-key-for-tmux-and-nvim-voicectl-hotkey--backend--auto).

**Recover vs session:** `voicectl recover [ID]` prints the UNCONFIRMED words of an ENDED
native editor session (memory-only, never re-inserted, no `--copy`). `voicectl session`
prints the last COMPLETED generic dictation; `--copy` stages it to the Wayland clipboard
(needs `wl-copy`).

System-wide injection types into whatever window has focus. For editors that can cooperate,
the native v1 editor-session protocol (PRD §4.8.1) scopes dictation to the editor itself:
the daemon seeds the session with the text before your caret, splices every accepted final
at the live caret with a per-final undo boundary, and — if a splice cannot be VERIFIED —
refuses to write and keeps the words recoverable via `voicectl recover`.

In a native editor session the release semantics differ from the generic route above:
**Stop** always drains — the daemon emits `finishing`, offers the in-flight final, and
the adapter splices + ACKs it (one native undoable edit) before the session ends
`stopped` — regardless of `asr.graceful_stop`. **Cancel** applies nothing and DISCARDS
the in-flight utterance: it is not retained, nothing is recoverable, and the session
ends `cancelled` (`recoverable:false`) — prior edits are untouched. **Target loss /
disconnect** revokes delivery first, then drains the in-flight words RECOVERY-ONLY
(nothing is inserted): the session ends `target_lost`/`disconnected` with
`recoverable:true`, and `voicectl recover <id>` returns those words exactly. **Daemon
shutdown** (quit or `systemctl --user stop`) during a session ends it
`shutdown`/`recoverable:false` with NO recover hint: recovery was memory-only and is
wiped at exit — unconfirmed words do NOT survive a restart; start again. End-of-session
notices are daemon-authoritative (the `recoverable` flag + session id; they never claim
what was or was not typed), keyed to the session id.

- **`integrations/pi`** — the [Pi](https://github.com/earendil-works/pi) coding agent:
  an opt-in extension loaded with `pi -e integrations/pi/index.ts` (or `pi-bolt`;
  `install.sh` does not install it). Verified on upstream Pi and Pi-Bolt — isolated-PTY
  T10c evidence only (see [Verification status](#verification-status)). Surface:
  `voice-start`/`voice-stop`/`voice-cancel` commands, `[start]`/`[stop]`/`[cancel]`
  border controls, opt-in shortcuts via the mappings API (a registered Stop/Cancel
  shortcut dispatches without revoking the pinned target), and typed commands — in a
  genuinely empty prompt `/voice-stop` or `/voice-cancel` + Enter stages in the border
  for up to 2 s, then dispatches without touching the draft (a mistype or timeout
  mid-token is ordinary input, ending the session like any keystroke; with a non-empty
  draft `/` is ordinary input). Loss notices are conditional — what the session actually
  inserted, the `recover` hint keyed to the session id. See `integrations/pi/README.md`.
- **`integrations/neovim`** — a Neovim Lua client speaking the same wire contract, with
  splice/undo verified against a real libuv (`vim.uv`) pipe.
  `require("voice_typing").setup(opts)` registers the `:VoiceTyping` user command, the
  four opt-in `<Plug>` hooks `VoiceTypingStart`/`VoiceTypingStop`/`VoiceTypingCancel`/
  `VoiceTypingToggle` (Toggle in both normal and insert mode), the Lua actions
  `start()`/`stop()`/`cancel()`, and a statusline feed — options `command`, `plugs`,
  `statusline` all default `true`, and NO keymaps are created: map the `<Plug>` hooks
  yourself. Install = put `integrations/neovim` on your `runtimepath` (any plugin
  manager works; `install.sh` does not install it). See `integrations/neovim/README.md`.

Both adapters are opt-in — install nothing and dictation keeps working system-wide.

### One key for tmux AND nvim: `voicectl hotkey` + `backend = "auto"`

Bind the compositor key to **`voicectl hotkey`** and set `output.backend = "auto"` — both are
opt-in. The focus router (`voice_typing/focus.py`) then decides who owns the keyboard on every
press: all three surfaces live at the same time, with ONE config value and no mode switch. The
router is an extension OUTSIDE the PRD's committed output scope (there, `output.backend` selects
only a low-level keyboard injector); the default `"wtype"` path never detects an application,
routes to tmux, or reads the screen.

| Focused surface | Start | Text delivery | ASR context seed |
|---|---|---|---|
| Neovim with its client (`$XDG_RUNTIME_DIR/voice-typing/nvim/<pid>.sock`) | the nvim starts/stops its **native** session over its RPC socket | verified, undoable splices at the caret | exact text before the caret (buffer API) |
| a tmux pane (ONE tmux client runs under the focused window) | plain `toggle` | ONE atomic `tmux paste-buffer` into its active pane; `wtype`→`ydotool` keystrokes when two clients share the window | OPT-IN `output.tmux_pane_seed = true`: the pane's PHYSICAL screen rows before the caret (`tmux capture-pane`, cut by cell column — never text after the caret) |
| anything else | plain `toggle` | `wtype`→`ydotool` keystrokes | none |

**Native sessions stream too (2026-11-30).** The daemon sends each realtime hypothesis to the
editor owner as a `partial` event (`{"event":"partial","id":…,"text":…}`; `""` = nothing in
flight) whenever no final is unsettled — display-only, no seq, no ACK, never text to apply.
Neovim shows it as a dim ghost at the caret and replaces it with the verified final; the
Pi adapter receives it through the optional `onPartial` callback (not rendered yet). The
protocol vectors (`tests/fixtures/editor_v1.json`) pin the event in all three codecs.

**The listening indicator in tmux.** Every tmux pane shares one status line, so that is where
the indicator lives — restored 2026-11-30 (the helper was dropped on 2026-09-10 while tmux
configs kept calling it, so the segment went blank):

    set -g status-interval 1
    set -g status-right "#(/path/to/voice-typing/voice_typing/status.sh)"

`voice_typing/status.sh` reads the daemon's state file (jq): "" while idle, "🎤 <live partial>"
while listening — so a shell, a TUI or nvim all show the mic, and generic sessions show the
words as they are spoken. A native nvim session shows the mic there and the words at the
caret. A missing or corrupt state file prints nothing and exits 0. `tmux set-environment
VOICE_TYPING_STATUS_MAX 80` widens it. The `[feedback] hypr_notify` toasts still mark
start/final/stop of generic sessions.

Context is read, never typed: no select-all, no clipboard, zero keystrokes. The tmux pane seed
is OPT-IN and off by default: only with `output.backend = "auto"` AND
`output.tmux_pane_seed = true` does the daemon read the focused pane's visible text before the
caret on a plain `start`/`toggle` (physical screen rows, cut by cell column; never text after
the caret). Ordinary starts never read terminal output. An unconfirmed seed re-arms unseeded —
the probe never refuses an arm.
Neovim is Insert-only by its own Insert-only rule: a Normal-mode press is refused visibly and
**nothing is typed** (words in Normal mode are commands); a focused nvim that cannot answer is
an error, never a blind keystroke toggle. Discovery needs no registry file: a UI nvim only
opens its RPC socket, and the router lists that directory plus `/proc`.

**Known limitation — one terminal window, several targets.** The compositor reports ONE pid per
window and every split, tab or tmux client in it is that pid's child. When TWO tmux clients (two
sessions attached in one window's splits) or TWO nvim processes sit under the focused window the
router cannot tell which is focused and refuses to guess: `voicectl hotkey` answers
`error: ambiguous focus: several tmux clients share this window …` / `… several nvim processes
share this window …` and starts nothing; with `backend = "auto"` the atomic tmux paste falls back
to `wtype`→`ydotool` keystrokes (they land in the focused split — the right target; one WARNING
per transition in the journal). Run the second session or editor in its OWN window.

### Verification status

The T10 acceptance ledger is `tests/ACCEPTANCE.md` (row #14 + its dated per-gate sections);
this table mirrors it gate-for-gate — it is the README's only status claim:

| Gate | Status |
| --- | --- |
| T10a — priming/compatibility (automated, hermetic) | **PASS** |
| T10b — native v1 lifecycle/recovery (automated, hermetic) | **PASS** |
| T10c — Pi + stock Pi-Bolt (isolated PTYs, 8/8 per binary) | **PASS** |
| T10c — Neovim (isolated PTYs, 9/9; named undo-granularity deviation OBS-2) | **PASS** |
| T10d — operator opt-in checklist | **pending** — checklist published in `tests/ACCEPTANCE.md` (P1.M2.T3.S4) |

Automated/hermetic and isolated-PTY evidence does not equal operator-hardware acceptance;
`tests/ACCEPTANCE.md` is the dated record (counts are cited there, never re-counted here),
and the T10d opt-in checklist remains for an operator to run.

### Attribution and references

The two adapters adapt UI pieces from two MIT-licensed reference projects, used strictly as
development references:

- **pi-voice-stt** (MIT, commit `1e134b9`, v0.11.0) → `integrations/pi`.
- **whisper.nvim** (MIT, commit `43b9317`; the reference is dual-licensed MIT OR
  Apache-2.0 and we rely on the MIT option) → `integrations/neovim`.

Both are **development reference only — no reference checkout is required at install or
at runtime**, and no code path reads them; the license/attribution notices are preserved
in `integrations/pi/THIRD_PARTY_NOTICES.md` and
`integrations/neovim/THIRD_PARTY_NOTICES.md`. System-wide dictation is separate from both
adapters and works without them.

## Upgrading from Rev 1 (two-mode builds)

Rev 2 collapsed the two ASR modes into one streaming model, and the CLI shrank to six
commands: `toggle`, `start`, `stop`, `status`, `cancel`, `quit` (Rev 4 later added
`session` — prints the last completed dictation; see
[Session recovery](#session-recovery-voicectl-session) — and the native editor
integration added `recover` plus the `start-context`/`--context-stdin` route, and the
per-session mode commands `toggle-block`/`toggle-stream`/`start-block`/`start-stream`
landed: thirteen commands at that point (`toggle`, `hotkey`, `start`, `toggle-block`,
`toggle-stream`, `start-block`, `start-stream`, `stop`, `status`, `quit`, `cancel`,
`session`, `recover`); personal vocabulary then added `vocab`, for fourteen in total, see [Dictation commands](#dictation-commands-and-optional-shortcuts)
and [Editor dictation](#editor-dictation-integrationspi-integrationsneovim)). If you have
custom shortcuts that predate the change:

- A bind ending in `voicectl toggle-lite` still works — `toggle-lite` is accepted as a
  deprecated migration alias for `toggle`. Rebind it to plain `voicectl toggle` when
  convenient; the alias is undocumented and may be removed in a future release.
- A bind ending in `voicectl start-lite` now fails with exit 64 (usage error) and must be
  changed to `voicectl start` (or `toggle`).
- `state.json` and `voicectl status` always report `mode: lite`; there is no normal mode
  any more.

## Streaming dictation

Rev 2 has exactly one dictation mode: a single resident model (`asr.lite_model`, default
`small.en`) produces BOTH the live text and the committed finals. Dictation is
phone-style: **words are typed into the focused window as they are spoken, revised in
place, and the mic never pauses for decoding.**

While you speak:

- **Partials are typed live, revised with minimal diffs.** Each stabilized partial
  is diffed against what is on screen: an extension types only the delta; a
  revision backspaces only the diverging suffix — the text after the longest
  common prefix, matched case-insensitively (so a casing-corrected fragment
  still extends by clean deltas) and counted on the original characters — then
  retypes just the corrected remainder. Only a genuinely prefix-free rewrite
  ever rewinds the whole tail. Revision cycles that include a backspace are
  debounced: a rewind only fires after the divergence has PERSISTED for
  `streaming._REVISION_DEBOUNCE_S` (a code constant, `2.0` s — not a config
  key), so a wobbling decode cannot flicker.
- **Silence trips the commit/correction pass.** After `asr.lite_post_speech_silence_duration`
  (default `0.8` s) of silence, the model re-decodes the complete utterance; if the
  correction differs from what is on screen, the tail is revised with the same
  minimal-diff rule (only the diverging suffix is rewound and retyped), then the
  trailing space is appended (`output.append_space`). Under streaming, the silence
  gate only delays this commit — the words are already visible.
- **Continuations read coherently.** Every decode is conditioned on the rolling committed
  context (`asr.context_prompt`, back to the last sentence boundary, ~200-token cap), so
  a mid-paragraph fragment doesn't start capitalized or gain a spurious trailing period.
  The guards key on the committed text alone at commit time, so an utterance that ends a
  sentence keeps its terminal `.`/`!`/`?` and the next sentence starts capitalized; only a
  fragment that continues the current sentence is lower-cased and stripped of a spurious
  period.
- **A pause never ends the session.** Only `voicectl stop` (or toggle off) disarms the
  mic — and while disarmed, nothing is ever typed: stale partials are gated exactly like
  finals. Stop is IMMEDIATE by default (`asr.graceful_stop = false`, Rev 3): the mic drops
  now and the racing final is discarded — the tail stays exactly as typed. Opt into the
  old drain (`asr.graceful_stop = true`) to wait for the in-flight commit to land first.
  This key governs only the system-wide `voicectl stop`/`toggle` route; in a native editor
  session (below) Stop always finishes the in-flight utterance regardless of
  `asr.graceful_stop`.

`[output].graceful_stop` (the placement used by an older sample config) is accepted as a deprecated
alias of `[asr].graceful_stop` — the value is applied and a `DeprecationWarning` is emitted once (shown
with `PYTHONWARNINGS=default` or `-W default`; Python hides `DeprecationWarning` by default).

Safety rails:

- **Stranded tails freeze, never auto-delete.** If a commit can never land (a crash, an
  aborted teardown), the typed tail stays on screen exactly as last shown. The only thing
  that ever deletes typed text is an explicit cancel (below).
- **Rejected finals recover.** A hallucination caught by `filter.blocklist` (or a final
  below `filter.min_chars`) is not typed: that utterance's fragment freezes on screen as
  last shown, a journal warning (and, if notifications are on, a brief toast) says
  `filtered hallucination — not typed; keep dictating`, and live typing resumes with
  your next words.
- **Control characters never reach the keyboard.** Independently of the blocklist, every typed
  text is stripped of control and bidi characters (C0/C1 controls, zero-width space, bidi
  overrides) before it reaches the typing backend, and `voicectl vocab add` rejects such
  characters in terms and heard spellings.
- **Your keystrokes win.** Any real keypress while dictation is armed HALTS dictation
  entirely by default (`cancel.keypress_action = "disarm"`, Rev 3): the mic disarms
  immediately — no late keystrokes, no typing over your cursor; re-arm with your hotkey
  to resume. The gentler per-utterance freeze (below) is the opt-in legacy:
  `cancel.keypress_action = "freeze"`. Modifier-only presses are not keypresses, and the
  hotkey's own chord is ignored for a 1.5 s grace after arming.
- **Opt-in legacy freeze.** With `cancel.keypress_action = "freeze"`, a non-Backspace
  keypress while a fragment is pending freezes it immediately and stops revising that
  utterance — the daemon never types over your cursor.
- **Rollback hatch:** `output.streaming = false` restores append-only behavior (only
  finalized text typed, one append per utterance).

### Backspace-cancel (erase the in-flight fragment)

While dictating — a tentative fragment on screen — a physical **Backspace** press cancels
it: the fragment is erased, the buffered audio of the in-flight utterance is dropped,
and the mic stays hot — just say the sentence again; the re-said words type live again
from their first words (the post-cancel pause lifts as soon as you speak). Two rewind
rules, one per route:

- **evdev Backspace gesture:** the keystroke itself already deleted one character, so
  the rewind compensates `len(tail) − 1`.
- **socket / keybind `voicectl cancel`:** this route issues NO keystroke, so it rewinds
  the whole pending fragment — `len(tail)` — the same cancellation with evdev
  unavailable (PRD acceptance #12).

- **Idempotent:** Backspace presses with no pending fragment are plain user edits and are
  never compensated; `voicectl cancel` with nothing in flight is a no-op.
- **Stop after a cancel is instant.** `voicectl stop` right after a cancel disarms
  immediately — the cancelled utterance's audio is already gone, so there is nothing in
  flight to wait for even with `asr.graceful_stop = true`.
- The listener is a passive, read-only evdev watcher over keyboard nodes exposing
  KEY_BACKSPACE. `[cancel].devices` overrides the auto-detection (e.g.
  `["/dev/input/event3"]`); virtual uinput/ydotool devices are always excluded, so the
  daemon's own typing can never self-cancel.
- If no keyboard node is readable, the daemon logs ONE journal warning at the first arm
  and stays silent after that.
- Fallback: `voicectl cancel` runs the identical cancel path regardless of evdev, and
  doubles as the automated-test seam. The project ships NO keybindings (PRD §4.10;
  `install.sh` installs none) — if you want cancel on a key, add your own compositor
  bind that runs `voicectl cancel`.

## Media ducking while listening

Arming the mic pauses your playing media; your stop resumes it. This is ON by default
(`audio.duck_mode = "mpris"`) — if your music "mysteriously" paused when you started
dictating, this is the feature, not a bug. Set `duck_mode = "off"` to get the old,
never-touch-media behavior back.

At arm with `duck_mode = "mpris"`, every MPRIS player in the `Playing` state pauses. The
pause lands ~107 ms after the arm command returns (the engage is async — arm latency is
unchanged). At every disarm path — `voicectl stop` / toggle-off, the 30 s auto-stop, a
keypress HALT disarm, `quit` — the paused players resume. Backspace-cancel is NOT a disarm
(the mic stays hot), so ducking persists through it.

**Sovereignty (the contract).** At release the daemon resumes only players (a) WE paused,
(b) that were `Playing` before we paused, and (c) that are still `Paused` now. A player you
resumed mid-dictation is never fought; a player you paused yourself stays paused; a volume
you changed mid-dictation is never overwritten.

| `duck_mode` | behavior at arm | behavior at stop |
| --- | --- | --- |
| `"mpris"` (default) | pause every MPRIS player in `Playing` state | resume exactly the ledger — what we paused, only if still paused |
| `"volume"` | duck the default sink to `audio.duck_volume_pct` (15) | restore — but only if the volume is still what we set (compare-before-restore); your manual change wins |
| `"off"` | nothing; no audio subprocess is ever spawned | nothing (byte-identical to pre-ducking builds) |

The journal lines (verbatim from the evidence run; `vtdummy*` are the script's dummy
players):

```
INFO voice_typing.audio_ducking: ducking: paused MPRIS player(s): org.mpris.MediaPlayer2.brave.instance2729297, org.mpris.MediaPlayer2.vtdummy1, org.mpris.MediaPlayer2.vtdummy2
INFO voice_typing.audio_ducking: ducking: resumed MPRIS player(s): org.mpris.MediaPlayer2.brave.instance2729297, org.mpris.MediaPlayer2.vtdummy1
INFO voice_typing.audio_ducking: ducking: sink volume 40% -> 15%
INFO voice_typing.audio_ducking: ducking: volume was changed mid-dictation (60%); keeping user value
INFO voice_typing.audio_ducking: ducking: restored sink volume 40%
```

(The resumed list is one player short: vtdummy2 was resumed by the user mid-dictation, so
rule (a) keeps it out of the release ledger.)

Crash safety: `state.json` carries a `ducked` flag. If the daemon dies mid-dictation, the
next boot self-heals with a best-effort release, and the systemd unit runs
`ExecStopPost=… .venv/bin/python -m voice_typing.ducking_heal` on every stop — it resumes
paused MPRIS players and warns if the sink was left at duck volume (it never guesses a
volume restore), and no-ops on every clean stop.

Evidence: scripted 12/12 PASS — `tests/D1_DUCK_EVIDENCE.md` (re-runnable:
`timeout 900 bash tests/d1_duck_evidence.sh`).

## Bulk text delivery (retired lab archive)

**Retired — configuring it is a hard error.** The Rev-4 `output.delivery = "bulk-text"`
experiment (whole-field IME/clipboard delivery with its own decode lane) never graduated
(`tests/G6_GRADUATION.md` still reads `G6 DECISION: STAY OPT-IN`) and has been DISCONNECTED
from the product: any `delivery` value other than the default `"stream-edit"` is rejected
at config load with a single migration `ValueError` naming every violation — the daemon
refuses to start until the key is removed. There is no precondition that re-enables it.

The lab evidence stays readable for the record: the field-class matrix, the failing G5
timing rounds and the clipboard/IME-seat contracts live in `tests/G6_GRADUATION.md`,
`tests/G5_TIMING_EVIDENCE.md`, `tests/G3 registers` (`tests/g6_assessment.py` re-derives
the verdict) and the archived modules/lab harnesses (`tools/lab-tests/rev4/`,
`tools/lab-tests/*.py` — the retired bulk/IME/clipboard runtime modules and their G3/G4/G5
harnesses, not collected by the repo's pytest gates). None of it is reachable from the
shipped daemon. Editor-scoped delivery — the direction that superseded bulk — is the
native editor protocol: see
[Editor dictation](#editor-dictation-integrationspi-integrationsneovim).

### Session recovery (voicectl session)

`voicectl session` prints the most recent COMPLETED dictation
session exactly as delivered; `voicectl session --copy` stages it to the Wayland clipboard
with no added newline and prints `copied N chars`. Any retained snapshot within the store
cap prints/copies in full (BUG-001: the reply travels over the same bounded 7 MiB write as
`voicectl recover` and must arrive complete; an over-cap or truncated wire
reply fails cleanly with exit 1, a fixed-words stderr line, empty stdout, and the clipboard
untouched — nothing partial is ever printed or copied). Exit codes: `0` on success; `1` when no
completed session exists (the clipboard is untouched); `64` when `--copy` is used with any
other command (usage error). If the store was truncated, the warning goes to stderr —
stdout is exactly the text. The recovery memory keeps the last nonempty arm→disarm session
(≤ 2 sessions × 1 MiB) and is cleared at daemon exit. For the editors' own unconfirmed
native sessions, use `voicectl recover` instead — see
[Editor dictation](#editor-dictation-integrationspi-integrationsneovim).

## Personal vocabulary

Dictation knows your names and jargon. The vocabulary is a personal, local store —
no account, no network, no retraining — managed entirely from the CLI. Every
`voicectl vocab` subcommand is daemon-less: it works with the daemon stopped and
never opens the mic.

```
voicectl vocab add <term>                          teach a name/jargon term (hotword hint)
voicectl vocab add <term> --instead-of HEARD       correct a word the recognizer keeps mishearing
voicectl vocab list [--profile NAME]               own vs inherited entries + the selected profile
voicectl vocab remove <term> [--instead-of HEARD] [--profile NAME]
voicectl vocab use NAME|default|off                select the profile for future starts (off = none)
```

- **Profiles.** The store holds the `default` profile plus any named ones you create
  with `--profile NAME`. A named profile ADDS to the default list and OVERRIDES its
  rule for the same heard spelling. `use off` disables the vocabulary until you
  re-select a profile (nothing is deleted). Changes apply on the NEXT start — the
  effective list is snapshotted at arm, so edits never alter in-flight text, and no
  daemon restart or model reload is needed.
- **Per-session choice.** Any arm command — `start`, `start-block`, `start-stream`,
  `toggle`, `toggle-block`, `toggle-stream` — takes `--vocab NAME|default|off`: that
  session uses the named profile instead of the saved selection (`off` = none). The
  name is validated against the store BEFORE the daemon is contacted (unknown →
  exit 64).
- **Precedence.** an explicit `--vocab` beats the adapter's `vocabulary_profile`
  setting (see `integrations/neovim/README.md` and `integrations/pi/README.md`),
  which beats the saved `voicectl vocab use` selection; `off` opts this session out.
  Native editor sessions take `vocabulary_profile` instead — `--vocab` is not
  accepted on them.
- **Store.** `$XDG_CONFIG_HOME/voice-typing/vocabulary.json` (fallback
  `~/.config/voice-typing/`), portable, atomic writes. There is NO config.toml key
  for any of this — it is CLI/store-only by design.
- **Hints and corrections.** Terms reach the recognizer as bounded hotword hints on
  BOTH decode lanes (live partials and finals) — soft hints that coexist with editor
  seeding and rolling context; when the prompt budget is tight the profile's own
  terms are kept first, and `voicectl status` reports whether hints were unavailable
  or some did not fit (counts/codes only — status never prints your entries). A
  correction added with `--instead-of HEARD` is explicit, not a hint: a literal,
  case-insensitive WHOLE-word/phrase match (never a substring) that preserves your
  punctuation and emits the term's exact casing.
- **Old daemons.** Adapters send `vocabulary_profile` as an OPTIONAL field; a daemon
  from before this changeset refuses a start frame carrying it with `invalid_request`
  (the wire schema is closed — unknown keys are invalid). Upgrade the daemon to apply
  a profile; an unconfigured session's frames are byte-identical either way.
- **Real-speech evidence (T11c).** The hotword hint benefit is NOT demonstrated on
  this model yet: the latest recorded run is `Status: NOT RUN` (`reason: gpu_busy` —
  `free 573 MiB < required 3072 MiB`, i.e. `used 11715 / total 12288`), so no A/B
  accuracy, latency, or alias figures exist to quote. Explicit `--instead-of HEARD`
  corrections remain fully supported and tested (T11a/T11b) and do not depend on
  this result. Still needed: a run with the harness's required free VRAM available
  (the harness never stops the daemon or kills processes to free it — that is the
  operator's decision). Record: `plan/010_8767744c76e2/architecture/t11c_results.md`
  (harness `tools/asr-lab/t11c_replay.py`; per-run default output
  `tools/asr-lab/results/t11c/`).

## Feedback surfaces

The daemon publishes its live state to a JSON file, written atomically on every change:

- **State file** — `$XDG_RUNTIME_DIR/voice-typing/state.json` (override with
  `feedback.state_file`). Fields: `listening`, `phase` (`unloaded`/`loading`/`idle`/
  `listening`/`speaking`), `models_loaded`, `mode` (always `"lite"` — a fixed constant;
  Rev 2 has a single dictation mode), `partial` (mirrors the live typed tail; overwritten
  with the committed text when an utterance finalizes), `last_final`, `ts`, `ducked` (bool —
  media ducking engaged; the boot crash self-heal reads it), `delivery_mode`
  (always `"stream-edit"` — the Rev-4 `"bulk-text"` bookkeeping is retired),
  `delivery_state` (`inactive`/`active`/`unsupported`/`fault` — inert retired-lab
  bookkeeping), `delivery_reason` (one sanitized reason, when set), and `last_confirmed_op`
  (retired-lab bookkeeping — never recognition text). Poll it
  with `jq` for your own UI (waybar, conky, …).
- **`voicectl status`** — human-readable one-shot of the same state (adds the resolved
  device/compute type, mic health, and the context-prompt line).
- **hyprctl toasts** — `Loading…` on a cold first arm, `Recording` / `Recording
  Stopped` on arm/disarm, and (optional, `feedback.notify_on_final`) `✔ <text>` per final.

## Configuration

The config file lives at `~/.config/voice-typing/config.toml` (install.sh copies
the repo default there if it is missing). Edit it, then restart the daemon:

```
systemctl --user restart voice-typing
```

Real tunable keys (every key below is a real field in `voice_typing/config.py`):

| Section.key | Default | Effect |
| --- | --- | --- |
| `asr.lite_model` | `"small.en"` | the SINGLE transcription model (Rev 2): loaded once, used for BOTH the live typed partials AND the committed finals. |
| `asr.lite_post_speech_silence_duration` | `0.8` | THE silence gate — seconds of silence before the commit/correction pass. Under streaming this only delays the commit (words are already typed live), so 0.8 halves mid-thought cuts for +0.3 s commit latency. `0.5` = razor-snappy (may split a brief pause); `1.0` = near-zero cuts. |
| `asr.post_speech_silence_duration` | `0.6` | UNCONSUMED legacy key (kept so old configs load): the daemon never reads it — the `lite_` key above is THE silence gate, so tuning this changes nothing. Must be a finite number ≥ 0 or config load fails. |
| `asr.context_prompt` | `true` | condition every decode on the rolling committed context (back to the last sentence boundary, ~200-token cap) so continuations read coherently. `false` = decode each utterance blind. |
| `asr.realtime_processing_pause` | `0.15` | cadence of the live partial previews. Lower is more responsive; higher uses less CPU. |
| `asr.auto_stop_idle_seconds` | `30.0` | auto-disarm (stop listening) after this many seconds with no recognized speech — partials reset the clock while you talk, so it only fires when you truly go silent (a forgotten hot-mic guard, not a mid-thought cut). `0` disables. Fires the normal `Recording Stopped` toast + a journal line. |
| `asr.auto_unload_idle_seconds` | `1800.0` | after this many seconds DISARMED (models loaded, not listening), tear down the recorder to free VRAM (~0). The clock starts on disarm (manual stop, toggle-off, or the 30s auto-stop) and resets on any arm; time listening doesn't count. `0` disables (models then stay resident until `quit`). The next arm reloads (~1-3s). See [Model lifecycle & VRAM](#model-lifecycle--vram). |
| `asr.device` | `"cuda"` | `"cuda"` or `"cpu"`. Auto-falls-back to `cpu` if no CUDA device is visible. |
| `asr.compute_type` | `"float16"` | ctranslate2 compute type on the CUDA path: one of the CTranslate2 4.8.1 spellings (`default`, `auto`, `int8`, `int8_float32`, `int8_float16`, `int8_bfloat16`, `int16`, `float16`, `float32`, `bfloat16`, plus the `float` alias) — anything else is rejected at config load with `ValueError`. `"float16"` = Ampere+ native (~2x faster decode than float32 on large models). `"float32"` = for cards without usable fp16 (e.g. Maxwell 940MX). Always `"int8"` on the CPU path (config value ignored there). |
| `asr.language` | `"en"` | a faster-whisper 1.2.1 language code (the full multilingual set, e.g. `en`, `de`, `yue` — broader than ISO-639-1) or `""` for auto-detection; anything else is rejected at config load with `ValueError`. |
| `output.backend` | `"wtype"` | The system-wide keyboard injector — a low-level injector selector only, never an application-integration mechanism: `"wtype"` (Wayland virtual keyboard, default), `"ydotool"` (uinput), `"null"` (no typing), or `"auto"` (OPT-IN, outside the PRD's committed output scope — the focus router: a tmux client under the focused window gets ONE atomic `tmux paste-buffer` into its active pane, `wtype`→`ydotool` keystrokes when two clients share that window, everything else `wtype`→`ydotool`; the tmux pane seed needs the separate `output.tmux_pane_seed = true`). `wtype` can fall back to `ydotool`. Legacy `"tmux"` values load as `"ydotool"` (compatibility alias, no tmux operations). Neovim/Pi native sessions never use this selector. |
| `output.tmux_pane_seed` | `false` | OPT-IN tmux pane seed for the focus router. Needs `backend = "auto"`: `true` with any other backend is rejected at config load with `ValueError`, and the value must be a real TOML boolean (a quoted `"false"` is rejected). When on, a plain `start`/`toggle` seeds the first utterance with the focused tmux pane's visible text before the caret (physical screen rows, cell-column cut). Off by default: ordinary starts never read terminal output. |
| `output.append_space` | `true` | append one trailing space after each commit. |
| `output.streaming` | `true` | type stabilized partials live + revise in place as the utterance grows. `false` = append-only finals (rollback hatch to the pre-Rev-2 typing behavior). |
| `output.stream_chunks` | `"char"` | Live-stream flush granularity, ONLY while `output.streaming = true`: `"char"` types each stabilized partial's delta letter-by-letter; `"word"` holds the delta until the next non-word character and then types the whole word-chunk at once (steadier reading, slightly later text). Any other value is rejected at config load with `ValueError` (`[output] stream_chunks must be "char" or "word"`). Ignored when `streaming = false`. |
| `asr.graceful_stop` | `false` | stop = IMMEDIATE disarm (mic off now; the racing final is dropped, the tail stays typed as-is). `true` = the old drain: wait up to ~5 s for the in-flight final to land before disarming (opt-in, Rev 3: "all the way, no exceptions"). The older `[output].graceful_stop` placement is accepted as a deprecated alias (applied, one `DeprecationWarning`). |
| `output.delivery` | `"stream-edit"` | RETIRED — any other value (`"bulk-text"`, the Rev-4 lab experiment) is rejected at config load with a migration `ValueError`; the daemon refuses to start until the key is removed. See [Bulk text delivery](#bulk-text-delivery-retired-lab-archive). |
| `cancel.on_backspace` | `true` | enable the physical-Backspace cancel gesture while a fragment is pending (the fragment is erased and the utterance's audio dropped; see [Backspace-cancel](#backspace-cancel-erase-the-in-flight-fragment)). |
| `cancel.keypress_action` | `"disarm"` | what a real (non-modifier) keypress while armed does: `"disarm"` = HALT dictation entirely (Rev 3 default — mic off, no late keystrokes; re-arm with the hotkey); `"freeze"` = the legacy per-utterance freeze (the pending fragment stops revising; typing resumes at the boundary). |
| `cancel.devices` | `[]` | keyboard device node(s) to watch for the Backspace gesture, e.g. `["/dev/input/event3"]`. Empty list = auto-detect keyboards exposing KEY_BACKSPACE (uinput/ydotool virtual devices always excluded). Nothing readable → one journal warning at the first arm; `voicectl cancel` still works (bind it yourself — no bindings ship). |
| `audio.duck_mode` | `"mpris"` | `"mpris"` = pause playing MPRIS players at arm, resume-at-stop only what we paused and only if still paused; `"volume"` = duck the default sink to `duck_volume_pct`; `"off"` = pre-ducking behavior, no audio subprocess. See [Media ducking while listening](#media-ducking-while-listening). |
| `audio.duck_volume_pct` | `15` | target sink volume % for the `"volume"` tier. Restore is compare-before-restore — a manual mid-dictation change wins. |
| `feedback.state_file` | `""` | path of the JSON state file (`voicectl status` reads it; editor integrations poll it). `""` resolves lazily at write time to `$XDG_RUNTIME_DIR/voice-typing/state.json`. Must be a string or config load fails. |
| `feedback.notify_on_final` | `true` | also pop a hyprctl popup with each commit's text (`✔ <text>`). Set `false` to keep only the brief `Recording` / `Recording Stopped` toasts — the text is already typed into the focused window, so the popup is redundant. |
| `feedback.notify_ms` | `2500` | how long hyprctl popups stay on screen (ms). Lower for a brief start/stop flash. |
| `feedback.hypr_notify` | `true` | master on/off for ALL hyprctl popups. `false` suppresses the start/stop toasts too (`notify_on_final` only adds the per-final ✔ popup; this is the global kill switch). |
| `filter.min_chars` | `2` | commits shorter than this are dropped. |
| `filter.blocklist` | list | exact, case-insensitive phrases dropped (classic Whisper silence hallucinations). |
| `log.level` | `"INFO"` | `"INFO"` (per-utterance latency line) or `"DEBUG"` (raw timestamps). |

`asr.post_speech_silence_duration` still exists in `config.toml`/`config.py`, but the
daemon does not consume it — the `lite_` key above is THE silence gate. Tuning the base
key changes nothing.

### Voice-activity constants are NOT config keys

`silero_sensitivity`, `webrtc_sensitivity`, `min_length_of_recording`,
`min_gap_between_recordings`, and `silero_backend` are **not** config keys. They are
constants in `voice_typing/daemon.py` (the `_FIXED_KWARGS` dict).

To change VAD sensitivity, edit `daemon.py` and restart the daemon. Do **not** add
these names to `config.toml`. The config loader (`config.py`) rejects unknown keys —
and unknown top-level tables — with a `ValueError` naming the table and the key(s)
(`[asr] unknown key(s) graceful_stopp (known: …)`), and the daemon logs that one line
(`failed to load config: …`) — so a stray key *or a mistyped section
name* makes the daemon fail to load and systemd's `Restart=on-failure` loops it
forever. A value of the **wrong type** is rejected the same way: `auto_stop_idle_seconds = "thirty"` (a string where a number is expected)
or `device = 123` (a number where a string is expected) raises `TypeError` at load
with a message naming the field, rather than loading silently and breaking the
feature at runtime. Bare integers are accepted for numeric fields; a `true`/`false`
bool is not. A value outside a field's allowed set is rejected the same way — for
example `output.backend = "wtyp"` or `asr.device = "gpu"` raises `ValueError` at
load (the type is valid, the value is not), so a typo fails fast at startup instead
of crash-looping later. Every boolean key requires a real unquoted `true`/`false` too —
the quoted string `"false"` raises `TypeError` (e.g. `[asr] graceful_stop expects bool,
got str`); the guarded keys include `asr.graceful_stop`, `output.append_space`,
`feedback.hypr_notify`, and `feedback.notify_on_final` (the four that used to load
silently). Numeric ranges are validated as well: `asr.post_speech_silence_duration` /
`asr.lite_post_speech_silence_duration` must be finite and ≥ 0, and `audio.duck_volume_pct`
must be an integer percentage 0..100. The same load-time contract covers the remaining
guarded fields: all five `[asr]` duration fields (the two above plus
`realtime_processing_pause`, `auto_stop_idle_seconds`, `auto_unload_idle_seconds`) must be
finite numbers ≥ 0 (`nan`/`inf`/negative rejected with `ValueError`, non-numbers with
`TypeError`); `filter.min_chars` must be an int ≥ 0 (non-int → `TypeError`, negative →
`ValueError`); `feedback.state_file` must be a string (`""` = resolved lazily from
`$XDG_RUNTIME_DIR`); and the value-set fields `asr.compute_type` / `asr.language` accept
only the spellings listed in the table above. Every rejection names the field, so a bad
value fails fast at startup instead of crash-looping later.

## CPU-only mode

There are three ways the daemon ends up on CPU.

1. You force it. Set `[asr] device = "cpu"` in `config.toml` and restart. The daemon
   derives `compute_type="int8"` and runs your configured `asr.lite_model` (the single
   model) on CPU with int8 quantization.
2. Auto-fallback. When `ctranslate2` sees zero CUDA devices at startup, the daemon
   overrides to `device="cpu"`, `compute_type="int8"`, and the smaller CPU-substitute
   model `tiny.en` (the single model, substituted in one place), regardless of config.
3. Construction-failure fallback. The check in #2 only asks whether `ctranslate2` can
   *see* a GPU; it does not load cuDNN. If a GPU is visible but CUDA/cuDNN init then fails
   while building the recorder (for example a missing `libcudnn_ops.so.9` after a stale
   `uv sync`), the daemon retries once on the same CPU config as #2 and keeps running
   instead of crash-looping. `journalctl --user -u voice-typing` shows
   `CUDA recorder construction failed (...); falling back to CPU ... — degraded but
   functional` then `daemon started in degraded CPU mode`, and `voicectl status` reports
   `device: cpu (int8)`. Fix the library path (see the cuDNN section under Troubleshooting)
   and restart to return to the GPU.

`voicectl status` reports the resolved device and compute type (see Logs below), so you
can tell which path you are on:

```
/home/<you>/projects/voice-typing/.venv/bin/voicectl status
```

## Troubleshooting

### cuDNN load error (`libcudnn_ops.so.9`)

Symptom: the daemon log shows `cannot open shared object file: libcudnn_ops.so.9`
(or `libcudnn.so.9`, `libcublas.so.12`). cuDNN 9 ships split sub-libs with no
`RUNPATH`, so the dynamic linker needs them on `LD_LIBRARY_PATH` at process start.
The daemon's `ExecStart` runs `voice_typing/launch_daemon.sh`, which exports
`LD_LIBRARY_PATH` from the live nvidia wheels before exec'ing python. Do not bake
`Environment=LD_LIBRARY_PATH=` into the systemd unit; it goes stale on `uv sync`.

Triage, fastest first:

```
journalctl --user -u voice-typing -e
LD_DEBUG=libs /home/<you>/projects/voice-typing/voice_typing/launch_daemon.sh 2>&1 | grep -i cudnn
ldd /home/<you>/projects/voice-typing/.venv/lib/python3.12/site-packages/nvidia/cudnn/lib/libcudnn.so.9
systemctl --user restart voice-typing
```

After any fix, restart with `systemctl --user restart voice-typing` so the wrapper
recomputes the library paths.

If cuDNN still cannot be loaded at daemon startup, the daemon now degrades to CPU
automatically instead of crash-looping under `Restart=on-failure`: the journal shows the
`falling back to CPU ... degraded but functional` line and `voicectl status` reports
`device: cpu (int8)`. Transcription keeps working (slower); fix the library path above and
restart to get back on the GPU.

### Wrong microphone

The daemon records the PipeWire / PulseAudio **default source**. There is no config
key for the input device. List sources, set the default, and restart:

```
pactl list short sources
pactl set-default-source <source_name>
systemctl --user restart voice-typing
```

If speech yields nothing, check the mic health line FIRST — `voicectl status` prints a `mic:`
line (`mic: ok` when the default source is reachable, `mic: unavailable (<reason>)` when the
daemon's PyAudio probe found no input device). This surfaces a dead or changed default source
immediately, without digging into `journalctl`. After fixing the source, arm again with
`voicectl toggle`. The mic-health probe is cached for ~30 s to keep arming instant, so for an
immediate re-probe restart the daemon (`systemctl --user restart voice-typing`).

### wtype vs ydotool

`wtype` is the default backend (Wayland virtual keyboard, full Unicode). If `wtype`
fails on a given window, the daemon logs a warning and retries once with `ydotool`
(uinput). `ydotool` needs `ydotoold` running; on this machine it is an enabled user
service.

To force a single backend, set `[output] backend = "ydotool"` (or `"null"` to disable
typing entirely — finals still appear in the state file). Restart the daemon after editing.

### Bulk delivery (retired)

The Rev-4 bulk/IME/clipboard routes are retired — `output.delivery = "bulk-text"` is
rejected at config load, so these surfaces can never engage (see
[Bulk text delivery](#bulk-text-delivery-retired-lab-archive) for the archived lab
record). Two notes that still matter on a live desktop:

- **The input-method seat:** the shipped daemon never spawns an input-method child and
  never fights your IME (fcitx5/ibus keep working; the archived IME manager documented
  spawning against the user's fcitx5 as forbidden).
- **The clipboard:** dictation never writes the clipboard on its own; only `voicectl
  session --copy` stages text (via `wl-copy`) when you ask it to. The archived clipboard fallback
  contract (refuse while a history watcher runs; preserve formats byte-exactly; never
  touch PRIMARY) remains the reference for any future clipboard work.
## Logs, status, stopping

Follow the daemon log:

```
journalctl --user -u voice-typing -f
```

At `log.level = "INFO"`, each typed utterance prints one structured latency line.
At `"DEBUG"`, the raw monotonic timestamps are also logged.

If the configured mic is unreachable, RealtimeSTT retries it roughly every 3 seconds. The
daemon rate-limits that `Microphone connection failed ... Retrying` ERROR so the journal
shows the full traceback once, then a single `WARNING` summary roughly once per minute
(`Microphone still unavailable after N retry attempts (last error: ...)`). The retry itself
still happens; only the repeated traceback log line is throttled. See
[Wrong microphone](#wrong-microphone) and `voicectl status`'s `mic:` line to fix the source.

Check live state and the resolved device:

```
/home/<you>/projects/voice-typing/.venv/bin/voicectl status
```

Typical CUDA output while dictating:

```
listening: on
mode: lite
output: stream
phase: speaking
partial: this is what i am say
last: Previous sentence.
uptime: 42.3s
device: cuda (float16)
mic: ok
context-prompt: on
delivery: stream-edit (inactive)
```

`mode:` is always `lite` — a fixed daemon constant; Rev 2 has exactly one dictation mode.
`phase:` is `unloaded` at boot (nothing loaded), `loading` on the first arm, then
`idle`/`listening` (`speaking` while a fragment is pending). On CPU fallback, `device`
shows `cpu (int8)` and the journal's `voice-typing device resolved:` line names the
substituted model (`tiny.en`). `context-prompt:` is `on`, or one of:
`off (disabled by config)` (you set `asr.context_prompt = false`),
`off (models not loaded)` (before the first arm),
`off (degraded — context-free decoding)` (the rolling-context arm failed; decoding
continues without it), or `unknown` (an older daemon without the field).
If the mic is unavailable, the mic line reads `mic: unavailable (<reason>)`
instead. `delivery:` always reads `stream-edit` — the Rev-4 `bulk-text` value is
rejected at config load (see
[Bulk text delivery](#bulk-text-delivery-retired-lab-archive));
`delivery_state`/`delivery_reason`/`last_confirmed_op` in `state.json` are inert
retired-lab bookkeeping.

### Model lifecycle & VRAM

At boot the daemon is **unloaded**: no recorder, no CUDA context, **~0 VRAM** — nothing
loads at boot. The first `voicectl start`/`toggle` (or hotkey) each session loads the
single model (`small.en` on CUDA; `tiny.en` after a CPU fallback) onto the GPU (~1-3s);
`voicectl` prints `loading models… (first arm, ~1–3 s)` to stderr while it loads. After
that first arm the recorder stays **resident** (~0.5-3 GB VRAM) so later arms are
instant. It is torn down on `quit`/shutdown AND after `asr.auto_unload_idle_seconds`
(default 1800s = 30 min) DISARMED — so the load cost is paid once per ~30 min of actual
use, not once per boot. The clock starts on disarm (manual stop, toggle-off, or the 30s
auto-stop) and resets on any arm; time listening doesn't count. The next arm then
reloads (~1-3s) like a session's first arm.

`voicectl status` surfaces the lifecycle: `phase:` is `unloaded` (boot /
idle-unloaded), `loading` (first arm), `idle` (loaded, disarmed), or `listening`
(armed). Disarming the mic — a manual `stop`, a `toggle` off, or the 30 s auto-stop —
transitions `phase` back to **`idle`** (loaded, not listening), so a stopped daemon never
reports a stale `listening`/`speaking` while `listening:` is off. The journal logs
`voice-typing device resolved: device=… compute_type=… model=…` at startup,
`voice-typing models loaded (recorder-host child ready); resident` on load, and
`voice-typing idle-unload: 1800.0s disarmed; unloading models` on idle teardown.

Check VRAM by state:

```
nvidia-smi --query-compute-apps=pid,used_memory --format=csv
```

At boot / after idle-unload this lists nothing (~0 VRAM); while loaded it shows
the daemon's process tree (~0.5-3 GB).

Stop or disable the daemon:

```
systemctl --user stop voice-typing
systemctl --user disable voice-typing
```

`voicectl quit` and `systemctl --user stop` (and any session logout, which systemd
signals with SIGTERM) complete in seconds. Teardown is **single-flight and
bounded**: `RecorderHost.stop()` joins the recorder-host child for up to 5 s, then
SIGKILLs its process group, so VRAM is force-released even when
`recorder.shutdown()` wedges in RealtimeSTT's thread joins. One teardown therefore
takes a few seconds — comfortably under the unit's `TimeoutStopSec=15`, so there is
no systemd `Failed with result 'timeout'` / SIGKILL. The teardown is single-flight
under a lock, so the SIGTERM signal-handler thread and the main-thread `finally`
block no longer race a second, parallel teardown (that double-teardown was what blew
the 15 s budget on `systemctl stop` while armed).

### Sharing CUDA memory with a local Strata server (optional)

Strata's `--vram-elastic` enables resizing, but it doesn't detect Whisper's
allocations. To borrow expert-cache space only while Whisper is resident, add a
`systemctl --user edit voice-typing` drop-in (use the IPv4 address and port
Strata actually listens on, on this same machine):

```ini
[Service]
Environment=VOICE_TYPING_STRATA=127.0.0.1:31490
Environment=VOICE_TYPING_STRATA_RESERVE_MIB=1536
```

In `[asr]`, try `lite_model = "small.en"`, `device = "cuda"`,
`compute_type = "int8_float16"` and `auto_unload_idle_seconds = 5.0`. Restart
`voice-typing` after editing. Shorter idle time gives the cache back sooner but
makes the next arm cold. The target (default 1536 MiB) is **total free memory**,
not memory added to Strata's baseline; cache segments limit its precision.

On cold load, the daemon posts only `reserve_mib` to local `/v1/vram`. On recorder
exit it sends `null` to restore Strata's startup reserve. This assumes one cache
manager. A stopped server needs no handoff. A busy server resizes between requests;
if it doesn't answer in five seconds, the arm fails and a reset is requested.
Check the `Strata VRAM` journal lines for actual free memory and expert slots. Strata frees a
target only down to its expert-cache floor, so it can report less than asked; the daemon then
logs a `Strata VRAM shortfall` warning and loads anyway.
Unset `VOICE_TYPING_STRATA` to disable the integration (the default).

## Running the tests

The pytest suite is hermetic: daemon-constructing tests build against a fake media ducker via
`tests/conftest.py` (`hermetic_daemon_media` / `hermetic_cfg()`), so running pytest never
touches your live session bus or pauses your playing media, and the subprocess-recorder tests
stay order-independent. `tests/test_daemon.py` is CPU-only (~16 s — no CUDA, no model load)
and is expected to pass CLEAN: compare any FAILED name against `tests/G1_BASELINE.md`'s
CPU addendum (the named inventory, closed by its dated note) — a FAILED name not in that
addendum is a new failure. Dated pass counts live in `tests/ACCEPTANCE.md`'s T10a/b +
generic regression gate section; cite that record rather than a standing number. Run one test file per call under
GNU `timeout`, e.g. `timeout 300 .venv/bin/python -m pytest tests/test_daemon.py -q`; there is
no ruff/mypy gate — pytest is the gate. Never run bare `pytest` (full discovery collects the
GPU/audio suites).

### Hermetic CI and adapter suites

`.github/workflows/native-editor-hermetic.yml` runs three REAL-stack legs hermetically on
every PR/push (Linux, `timeout-minutes: 20`, concurrency-cancelled per ref; Python 3.12,
Node v24.22.0, Neovim v0.12.6 pinned with a sha256-verified download; a fresh `uv venv`
with ONLY `pytest`, `evdev`, and `tokenizers` at their `uv.lock` versions — no `uv sync`,
no ASR stack, no GPU, mic, desktop, or model cache; a missing or mismatched tool FAILS the
job — it can never skip-green). Every leg runs under `timeout -k 30s 300s` with
`-p no:cacheprovider`, writes junit XML, and a final junit gate FAILS the job on any
skipped test or a short pass count (expected: 3 + 1 + 1):

```bash
# leg 1 — raw tokenizer regression (real in-memory HF tokenizers; the over-budget seed fit):
timeout -k 30s 300s .venv/bin/python -m pytest tests/test_prompt_engine.py -q -k raw_hf -p no:cacheprovider
# leg 2 — the shipped Neovim Lua adapter over a real PTY vs the production ControlServer:
VT_NVIM_PTY=1 timeout -k 30s 300s .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim -p no:cacheprovider
# leg 3 — the real Pi client over node:net (spawns integrations/pi/test/journey-driver.ts):
VT_PI_NET=1 timeout -k 30s 300s .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client -p no:cacheprovider
```

The same three commands reproduce the CI legs locally from the repo root (the env flags
are opt-in by design: unset, the journey tests skip). SCOPE: these journeys qualify the
REAL clients (Neovim + the Pi net client) against the PRODUCTION `ControlServer` with a
fake recorder host and a tripwire typing backend — they do NOT exercise a microphone,
CUDA, models, or the full Pi/Pi-Bolt TUI; hardware qualification stays with the guarded
E2E scripts. Adapter unit suites: `cd integrations/pi && timeout 180 npm test` and
`timeout 150 sh integrations/neovim/tests/run.sh`.

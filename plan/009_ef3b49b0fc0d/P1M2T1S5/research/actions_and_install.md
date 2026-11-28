# S5 research — Expose editor-local Pi actions and opt-in installation

Verified in-tree at HEAD (integrations/pi, post-S1/S2; S3/S4 treated as contracts).

## 1. Landed surface S5 builds on (READ-ONLY)

- `integrations/pi/index.ts` (174 lines): `installVoiceEditor(pi, ctx)` wraps
  `ctx.ui.getEditorComponent()` (line 71) and calls `ctx.ui.setEditorComponent(factory)` (100)
  inside `session_start`; `invokeAction(action, source) -> {notify, sent}` (line ~63) is the
  existing action entry (`ctx.ui.notify(...)` on the result, line 95); `voiceTypingPiExtension`
  default export (103); `session_shutdown` (154) releases everything idempotently;
  `setNotifySink((msg, level) => ctx.ui.notify(msg, level))` (146) is THE feedback channel;
  line 172 comment: "No registerShortcut mappings by default: shortcuts are opt-in and
  user-chosen (S5". S4 PRP adds `applySplice` via `session.ts:onOffer` — S5 composes, never edits.
- `session.ts` (226): the native session state machine (Start/Stop/Cancel/lost/ended, ping/pong,
  ACK deadline). `native-client.ts` (557), `protocol.ts` (409), `net-transport.ts` (143, node:net
  over XDG), `runtime.ts` (142, timers), `editor.ts` (193, the mounted wrapper).
- `package.json`: `name: voice-typing-pi-integration`, 0.1.0; `test` = explicit `node --test`
  file list (wrapper/smoke/protocol/client/net-transport); `typecheck` = `tsc --noEmit -p .`;
  peerDependencies pin `@earendil-works/pi-coding-agent` 1.7.0 + `@earendil-works/pi-tui` 1.7.0
  (jiti resolves from the running app — NO runtime deps). No `license` field yet.
- `README.md` (183): `## Install (S5 will polish)` (:72) is the placeholder S5 owns;
  `## Mounted wrapper API` (:39); `## Tests` (:177). No `## Actions`, `## Uninstall`,
  `## Privacy`, `## Attribution` sections yet.
- Candidates on this machine: `/home/dustin/.local/bin/pi`, `/home/dustin/.local/bin/pi-bolt`
  (architecture/editor_apis.md: upstream 1.7.0, pi-bolt 1.7.0 / Pi-Bolt 1.3.2). These are
  CANDIDATES for qualification — README must say "verified minimums" only after S6/T10c.

## 2. The invocation caveat (why actions, not slash commands)

editor_apis.md: "a slash command typed into the pinned draft changes/submits it, so `/voice-stop`
alone is not proof of an actionable native Stop, and a slash-only Start cannot use a nonempty
draft. Expose the same editor-local callable actions to a non-shortcut UI control that acts
without writing the draft … and optional user mappings." PRD §4.8.1 D: "A Start invoked by a
command must not replace the draft with its command text; expose an editor-native action or UI
picker for invocation from a nonempty draft." §4.10: user-owned shortcuts only.

## 3. Action surface design

Three editor-local callables on the extension API object, each routed through the existing
`invokeAction` + the S3/S4 session path, each returning a fixed reason code:
- `start(source)` — fresh explicit Start: snapshot seed (S3 pin), connect, `editor-start`.
  Busy/unsupported/ ineligible → visible notify, never a queue.
- `stop()` — graceful: `finishing` shown, at most the in-flight final lands (S4 splice), `ended`.
- `cancel()` — local revoke FIRST (sticky, before the frame is written), abort in-flight audio.
State → UI mapping: `starting` → "Starting…", `listening` → "Listening", `finishing` →
"Finishing", ended/abnormal → cleared indicator + one actionable hint
("Dictation stopped: <reason>. Start again here. Unconfirmed text: `voicectl recover <id>`").
Loss never auto-restarts; a new Start is explicit.

Non-shortcut control (no draft write, works from a nonempty draft): a status-bar/footer
**widget** via `ctx.ui.setWidget(name, place, render)` (public, documented) showing
`● Starting… | ● Listening | ● Finishing | ○ voice-typing: Start / Stop / Cancel` — the
public mouse component route is S6/T10c's to prove; S5 ships the always-visible textual
status + the callables and documents the mouse/pointer candidate honestly as unverified.
Optional mappings: `pi.registerShortcut(key, {handler})` + `pi.registerCommand(name, {handler})`
wrapped in a user-owned opt-in — NOTHING is registered by default; README shows the exact
snippets (user copies into their own extension/config). Commands documented with the caveat.

## 4. Install/uninstall packaging (no fixed paths)

`integrations/pi/install.sh` + `uninstall.sh`: resolve target from `$PI_EXTENSIONS_DIR` override
else `${XDG_CONFIG_HOME:-$HOME/.config}/pi/agent/extensions/` (hmm — verify: the S1 README says
`~/.pi/agent/extensions/` global or `<project>/.pi/extensions/` project-local; use
`${PI_AGENT_DIR:-$HOME/.pi/agent}/extensions/` default + `--project <dir>` option; document
both). ACTION = symlink (default) | copy; `--dest` override; never touch `~/.pi/agent/` config,
settings, keybindings, or any other extension; refuse to overwrite a non-voice-typing dir;
idempotent; print the exact uninstall command. Uninstall removes ONLY the symlink/dir named
voice-typing-pi-integration and reports if absent (exit 0). `npx tsc --noEmit` + `npm test` run
from the package; no build step, no daemon installer dependency (PRD D: "independently
installable with no daemon installer dependency"). No compositor/tmux/systemd/display var is
read at install or runtime (only `$XDG_RUNTIME_DIR` for the socket — the daemon's canonical
rule; a missing runtime dir is a clear setup error, never `/tmp`).

## 5. UI reference adaptation (PRD §4.8.1 E, Mode A attribution)

Reference: `https://github.com/cgarrot/pi-voice-stt` — MIT (`/home/dustin/src/pi-voice-stt/LICENSE`,
`package.json` "license": "MIT"). Pieces: prompt-border indicator `src/ui/input-indicator.ts`;
configurable shortcut + command patterns `src/index.ts` (`pi.registerCommand("stt", …)` :270;
`pi.registerShortcut(<profileKeybind>)` :524, :534); cancel feedback (cancel UX in the
controller). S6 adapts these three into our states. S5 ships the notices scaffolding:
`integrations/pi/THIRD_PARTY_NOTICES.md` (MIT text + copyright line, filled by S6 when the
first lines are copied/adapted) and the README "Attribution" section stating borrowed-vs-
adapted and that the checkout is NOT required at install or runtime. S5 must NOT copy UI code
itself (S6's scope) — it must make the LICENSE plumbed so S6's copy is compliant on day one.

## 6. Tests (hermetic, node --test, no PTY)

`test/actions.test.ts`: fake `pi` (records registerShortcut/registerCommand calls, notify sink),
fake session (scripted events) → assert: start/stop/cancel route to the right frames; local
revoke precedes the cancel frame write; indicator text per state; loss → cleared + hint with
the id; fresh Start after loss works; nothing registered by default; opt-in flag registers
exactly the user's mappings. `test/install.test.ts` (or a bash `test/install_smoke.sh` under
timeout): symlink+copy+idempotent+refuse-overwrite+uninstall-removes-only-own in a tmp HOME.
Mocked client/harness actions only — no shell injection surfaces (install.sh quotes everything,
validates `--dest`, no `eval`), no persistent drafts (extension writes nothing to disk).

## 7. External references

- Pi extensions API (registerShortcut/registerCommand/setWidget/notify, session_shutdown):
  https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/docs/extensions.md
- Keybindings / user-owned mapping semantics:
  https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/docs/keybindings.md
- CustomEditor: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/src/modes/interactive/components/custom-editor.ts
- pi-voice-stt (MIT reference): https://github.com/cgarrot/pi-voice-stt
- XDG Base Dir (config home rule for the default install target):
  https://specifications.freedesktop.org/basedir-spec/latest/

# voice-typing — Pi integration (PRD §4.8.1 D)

Opt-in contextual dictation for [Pi](https://github.com/earendil-works/pi) via a **mounted
editor wrapper**. This is the P1.M2.T1.S1 foundation: the wrapper, the public runtime seam,
and the editor-local invocation surface — proven on stock upstream Pi and stock Pi-Bolt.
The native voice-typing session wiring lands in S2; nothing here types on your behalf yet.

## Compatibility & prerequisites (VERIFIED FACTS ONLY)

Verified on this machine (2026-11, isolated-PTY smoke `tests/pi_wrapper_smoke.py`,
`PI_WRAPPER_SMOKE=1`, both binaries, exit 0):

| Fact | Value |
|---|---|
| Upstream Pi | **1.7.0** (`@earendil-works/pi-coding-agent`) — mount / no-orphan / preserved keys / mock-peer socket round-trip / pointer invoke on a nonempty draft (byte-identical) / `/reload` remount: **PASS** |
| Pi-Bolt | **1.7.0 (Pi-Bolt 1.3.2, linux-x64, JIT off)** — same matrix: **PASS** (no patch, no JIT switch, no terminal-key simulation) |
| Node | v24.22.0 (older nodes untested — Pi itself runs the extension via jiti, so the Node requirement is only for the repo's own unit tests) |
| Runtime deps | `node:` builtins only (`node:net` for the smoke transport). No python-dbus / GPU / compositor / clipboard / display dependency in the editor path. |
| XDG | `$XDG_RUNTIME_DIR` must be set to resolve the control socket path (systemd user sessions set it). Missing dir → clear `RuntimeSeamError`, never a guessed `/tmp` path. |

**Limits (stated as such — do not assume more):**

- The **invocation surface**: the editor-local pointer control (click zones on the editor's
  top border — public `Editor.handleMouse` surface, no `MouseRegion` wrap needed since the
  wrapper IS the mounted editor) was **qualified in real PTYs on BOTH binaries**: a left
  click on `[start]`/`[stop]`/`[cancel]` fires the action and leaves the draft byte-identical.
  What is NOT yet proven: mouse-mode enablement across OTHER terminals/multiplexers (the
  smoke used tmux with default mouse off; the app's own mouse handling relayed our clicks),
  and touch/trackpad gesture variance. Slash commands (`/voice-start` etc.) exist as a
  convenience route but are NOT the native surface: typing them into a NONEMPTY draft
  changes/submits the draft (editor_apis.md caveat) — the pointer control is the draft-safe
  route; a `registerShortcut` mapping (opt-in, S5) is the next route.
- The **runtime seam**: S1 ships the interface + XDG path rule + a mock peer (the peer is
  mocked; the transport is real). The REAL `node:net` EditorRuntime + native voice-typing
  session protocol is **S2** — frames used here are the throwaway smoke schema.
- Not yet proven (later subtasks): insertion into the draft (S4), target pinning/revoke
  (S3), installer/packaging (S5). Anything outside the table above is unproven.

## Mounted wrapper API

**Composition contract** (docs/extensions.md:3165-3173; the orphan-editor rule):

```ts
const previous = ctx.ui.getEditorComponent();            // capture — NEVER invoked here
ctx.ui.setEditorComponent((tui, theme, keybindings) => {
  const base = previous ? previous(tui, theme, keybindings) : undefined; // created HERE, once
  const editor = new VoiceEditor(tui, theme, keybindings, { base });
  mounted = editor;                                      // module-level ownership
  return editor;                                         // same instance mounted
});
```

- `VoiceEditor extends CustomEditor` — app keybindings intact; `super.handleInput(data)` for
  every key we don't consume (we consume none; pure observation).
- `onChange`/`onSubmit` are **property-intercepted** (`Object.defineProperty` accessors): the
  app assigns them AFTER the factory returns — assignments chain (our observer first, then
  the app's/previous handler), never clobber.
- **Fail closed**: slot replacement by another extension → sticky `unsupported` (visible
  warning, never re-claimed — no race to seize the slot). Non-TUI modes install nothing.
  Paste-marker ambiguity in the draft → `eligibility()` refuses.
- **Lifecycle**: resources (the runtime seam) start in `session_start` — never in the
  extension factory — and `session_shutdown` releases them idempotently. `/reload` re-runs
  the wave; ownership state is module-level.
- **Actions**: `voice-start` / `voice-stop` / `voice-cancel` via `pi.registerCommand` AND the
  editor-local border control (fixed columns, see `editor.ts` `VOICE_BORDER_ZONES`). S1 stubs
  report "no native session yet"; S2 wires them to the real session over the runtime seam.
- **Runtime seam** (`runtime.ts`): `EditorRuntime` (`connect/send/onEvent/close`), the
  canonical `xdgControlSocketPath()` (`$XDG_RUNTIME_DIR/voice-typing/control.sock`),
  `MockRuntime` (in-memory, unit tests), and `SocketPeerRuntime` (smoke-only real transport;
  superseded by S2).

## Install (S5 will polish)

- Try without installing: `pi -e integrations/pi/index.ts` (from the repo root), or
  `pi-bolt -e ...` for the Bolt build.
- Install: copy/symlink this directory into `~/.pi/agent/extensions/` (global) or
  `<project>/.pi/extensions/` (project-local, trust-gated). The `package.json` next to
  `index.ts` pins the verified minimums as `peerDependencies`
  (`@earendil-works/pi-coding-agent` 1.7.0, `@earendil-works/pi-tui` 1.7.0) — pi's jiti
  resolves them from the running app. `/reload` hot-reloads after edits.

## Development

```bash
cd integrations/pi
npm install        # dev types only (@types/node, typescript); peers resolve via symlinks
npm run typecheck  # tsc --noEmit
npm test           # hermetic unit tests (node --test; mocked ExtensionAPI/ui + mock peer)
# Two-binary isolated-PTY smoke (env-gated; mirrors tests/pi_seam_lab.py isolation):
timeout 240 env PI_WRAPPER_SMOKE=1 .venv/bin/python tests/pi_wrapper_smoke.py --bin /home/dustin/.local/bin/pi
timeout 240 env PI_WRAPPER_SMOKE=1 .venv/bin/python tests/pi_wrapper_smoke.py --bin /home/dustin/.local/bin/pi-bolt
```

NOTE for `npm install`: the `@earendil-works/*` peers resolve to the globally installed Pi
via `node_modules/@earendil-works/*` symlinks (npm normalizes them to relative links on
install). If the links are missing, recreate:

```bash
mkdir -p node_modules/@earendil-works
ln -s ../../../../.local/lib/node_modules/@earendil-works/pi-coding-agent node_modules/@earendil-works/pi-coding-agent
ln -s ~/.local/lib/node_modules/@earendil-works/pi-coding-agent/node_modules/@earendil-works/pi-tui node_modules/@earendil-works/pi-tui
```

jiti cache gotcha: after editing the extension, a stale compile can be served from
`/tmp/jiti` — clear it if a change doesn't take.

# PRP — P1.M2.T1.S1: Establish mounted wrapper and stock runtime compatibility

## Goal

**Feature Goal**: Establish `integrations/pi/` as an **opt-in TypeScript extension** that loads, mounts
and runs identically on **upstream Pi 1.7.0** (Node build) and **stock non-JIT Pi-Bolt 1.3.2**
(`1.7.0 (Pi-Bolt 1.3.2, linux-x64, JIT off)`), built only on public Pi APIs, with four pieces:

1. **Mounted wrapper** — exactly ONE base editor is created, *inside the factory Pi actually invokes*,
   and that same returned instance is what Pi mounts, focuses and re-wires. Default-editor behavior
   and the app's hooked callbacks (`onSubmit`/`onChange`, copied action handlers) are preserved; a
   previous extension's factory is composed, never orphaned; nothing seizes the editor slot.
2. **Public socket runtime** — a `node:net` Unix-socket client over the daemon's canonical
   `$XDG_RUNTIME_DIR/voice-typing/control.sock` rule, with bounded strict-UTF-8 JSONL framing, one
   writer and timers, proven by a real connect/read/write/timer round trip against a **mock peer**
   from inside the real extension process on **both** binaries.
3. **Editor-local invocation surface** — one dispatcher behind three **explicit** actions
   `start` / `stop` / `cancel`, reachable from (a) optional user-configured shortcuts, (b) slash
   commands, and (c) a **visible pointer control row in the editor's top border** that acts on a
   **nonempty draft without changing it**.
4. **Bounded isolated-PTY smoke** — proves mounting, socket runtime and all three invocation routes on
   both binaries with stock defaults, touching no user config, daemon, mic, clipboard or desktop.

**Deliverable** (new files only; nothing under `voice_typing/` changes):

| Path | Responsibility |
|---|---|
| `integrations/pi/package.json` | name, `"pi": {"extensions": ["./index.ts"]}` manifest, dev/peer deps (types only), no runtime deps |
| `integrations/pi/tsconfig.json` | strict, `noEmit`, `erasableSyntaxOnly`, `.ts` import extensions |
| `integrations/pi/index.ts` | **only** module that imports from `@earendil-works/pi-coding-agent` / `pi-tui` |
| `integrations/pi/src/wrapper.ts` | the mounted wrapper (factory, base-once, callback fan-out, mounted check, dispose) |
| `integrations/pi/src/surface.ts` + `src/ansi.ts` | top-border control row: render, spans, click hit-test; ANSI-aware width/splice |
| `integrations/pi/src/actions.ts` | `start`/`stop`/`cancel` dispatcher, `ActionSink` port, `DraftFacts` |
| `integrations/pi/src/config.ts` | opt-in shortcut config (JSON file + env override), validation, no default chords |
| `integrations/pi/src/socket.ts` | `SocketRuntime`: connect deadline, 32 KiB JSONL framing, 64-line writer queue, timer service, loss |
| `integrations/pi/src/trace.ts` | bounded diagnostic trace (no text content), opt-in via `VOICE_TYPING_PI_TRACE` |
| `integrations/pi/test/*.test.ts` | `node --test` unit tests (host-free modules) |
| `integrations/pi/README.md` | [Mode A] compatibility/prerequisites (verified facts + limits only), mounted wrapper API, blockers |
| `tests/pi_adapter_smoke.py` | bounded PTY smoke; **not** collected by pytest |
| `tests/pi_adapter_smoke_support.py` | PTY wrapper, minimal screen model, mock peer (stdlib only) |
| `tests/test_pi_adapter_smoke_support.py` | pytest for the support module (CPU, hermetic) |
| `tests/test_pi_adapter_unit.py` | pytest shim running `node --test` (skips with a reason when Node ≥ 24 is absent) |

**Success Definition**:

- (a) **Loads on both stock runtimes.** `pi -ne -e <abs>/integrations/pi/index.ts` and
  `pi-bolt -ne -e …` (each `-ne` run has no other extension) mount the wrapper; trace order is
  `loaded → session_start(mode=tui) → base-created(kind=stock) [exactly 1] → shortcut-registered ×N →
  command-registered ×3 → mounted-check(ok=true)`.
- (b) **One base, created in the app-invoked factory.** Pi's own call `factory(this.ui,
  getEditorTheme(), this.keybindings)` is the only place the base is constructed; a second invocation
  of our factory returns the same instance; `previous` is captured but never called outside that
  factory (unit-proven with a counting double; the orphan-editor bug cannot recur).
- (c) **Hooked callbacks preserved.** After the app assigns `onSubmit`/`onChange` post-factory, each is
  invoked exactly once with identical arguments; our observers run after; an existing accessor
  descriptor on the instance is chained, not replaced (unit-proven).
- (d) **Pass-through input.** `handleInput` reaches the base byte-identical and exactly once; no key
  is intercepted in this item; the app's copied `actionHandlers` (incl. `app.editor.external`) are
  untouched.
- (e) **Pointer control acts on a nonempty draft without changing it.** In fullscreen TUI (default
  `tuiMode`) on both binaries, a synthesized SGR click on `start`, `stop`, `cancel` dispatches exactly
  one action with `draftBytes > 0` and the draft still visible and unchanged afterwards; a click on a
  non-control cell dispatches nothing.
- (f) **Shortcut and command routes.** Configured chords dispatch `start`/`stop`/`cancel`; typed
  `/voice-start` + Enter dispatches once and the command text does not remain in the draft.
- (g) **Real socket runtime.** From the extension process on both binaries: connect to the mock peer
  at `<private XDG_RUNTIME_DIR>/voice-typing/control.sock`, write `{"cmd":"status"}`, read the reply
  line, close; absent socket → `daemon_unreachable`; silent peer → `timeout` loss inside the deadline;
  the peer's log holds exactly the frames we traced.
- (h) **Lifecycle.** `/reload` re-mounts cleanly (one new base, one action per click, one control row);
  Ctrl+D exits code 0 with `shutdown` traced, sockets closed, no stray process, scratch removed.
- (i) **Fail closed.** Non-TUI mode, missing `getEditorComponent`/`setEditorComponent`, missing editor
  primitives, or a factory installed after ours → inactive with one setup message, never a guess.
- (j) **No forbidden dependency or behavior.** No import from `/home/dustin/src/pi-voice-stt`; no audio,
  provider or Enter-to-send code; no private Pi API, JIT switch, local patch, slot takeover, key/escape
  injection, clipboard, compositor, tmux or desktop tool.
- (k) **Docs.** `integrations/pi/README.md` states only facts verified by (a)–(h), the prerequisites
  separately for daemon and adapter, the limits, any blocker, and the mounted wrapper API.
- (l) `git diff --name-only` ⊆ `integrations/pi/**` ∪ `tests/pi_adapter_smoke*.py` ∪
  `tests/test_pi_adapter_*.py`; `integrations/pi/node_modules/` stays ignored.

## User Persona

**Target User**: the dictation user who runs Pi's interactive TUI (upstream or Pi-Bolt) and wants
editor-local Start / Stop / Cancel for native dictation — with no required key chord.
**Use Case**: a nonempty draft is in the prompt; the user clicks `▶ start` in the prompt's top border
(or a chord they chose, or types `/voice-start` on an empty draft). In this item the action reaches the
dispatcher and probes the daemon socket; from P1.M2.T1.S2 on it opens the native session.
**User Journey**: install (opt-in) → Pi starts → control row visible in the prompt border →
Start/Stop/Cancel by pointer, chord or command → status text reports what happened.
**Pain Points Addressed**: no v1 adapter exists; the old lab orphaned a second editor; nothing was
proven on current Pi/Bolt 1.7.0; a slash-only Start cannot be used from a nonempty draft.

## Why

- PRD §4.8.1 D (Pi): "`integrations/pi/` is an opt-in TypeScript extension for upstream Pi's
  interactive TUI and compatible Pi-Bolt builds … Use the shared public UI/extension APIs and
  documented package resolution (no private imports or checkout-relative imports); publish the minimum
  versions actually verified … Expose editor-local Start/Stop/Cancel actions and optional
  `registerShortcut` mappings plus UI status/notifications. A Start invoked by a command must not
  replace the draft with its command text; expose an editor-native action or UI picker for invocation
  from a nonempty draft. Wrap the existing editor factory (or use a `CustomEditor` subclass for the
  stock editor), preserve normal key handling and other extensions … Use `session_shutdown` for
  quit/reload/session switch and release all hooks, timers, and socket resources. Incompatible
  editor/mode … must report unsupported; prove it works on stock upstream Pi and stock Pi-Bolt
  without a special patch or terminal-key simulation for delivery. Unsupported versions fail closed
  with a setup message."
- `architecture/editor_apis.md`: "Create the base at most once *inside* the app-invoked factory and
  instrument the same component returned for mounting. The app rewires `onSubmit`/`onChange` after the
  factory returns, and copies default app handlers. Preserve those chains/properties, normal special
  handlers and extension composition … no race to seize the editor slot from other extensions."
  "Bolt documents interpreted extensions on the stock non-JIT build … that is not proof of the public
  wrapper + chosen Unix-socket runtime on stock. Keep TS and socket dependency surface minimal
  (candidate `node:net` over XDG); early private-PTY smoke both binaries with stock defaults, including
  real connect/read/write/timers, mounting … No local patches, JIT switch, simulated paste or private
  app internals as fallback. Unsupported APIs fail closed; record blockers before claiming support."
  "Invocation caveat: a slash command typed into the pinned draft changes/submits it … Expose the same
  editor-local callable actions to a non-shortcut UI control that acts without writing the draft
  (candidate: visible pointer controls via the public component mouse surface in fullscreen terminal
  UI; prove on both versions, document conditions)".
- PRD §4.8.1 E: pi-voice-stt is a development-only UI reference — "borrow the prompt-border indicator,
  configurable shortcut and command patterns, and cancel feedback. Adapt them to our Starting /
  Listening / Finishing states and explicit Start / Stop / Cancel actions. Do not adopt its audio
  capture, transcription providers, or Enter-to-send behavior." "The local checkouts are development
  references only, never required paths for the adapters."
- Siblings consume this item's seams: S2 (session client), S3 (pin/revoke), S5 (install + mappings),
  S6 (border indicator + cancel feedback). Handoff table under **All Needed Context**.

## What

### Success Criteria

- [ ] Wrapper mounts on upstream Pi 1.7.0 and stock Pi-Bolt 1.3.2 with one base created in the
      app-invoked factory; previous factory composed when present; app callbacks preserved.
- [ ] `SocketRuntime` performs a real connect → `status` write → reply read → close on both binaries
      against a mock peer on a private XDG runtime dir; three failure modes map to named losses.
- [ ] One dispatcher serves three explicit actions via pointer control row, configured chords and
      slash commands; the pointer and chord routes leave a nonempty draft unchanged.
- [ ] Non-TUI / missing-API / replaced-factory cases fail closed with one setup message.
- [ ] `session_shutdown` releases factory, status, timers and socket; `/reload` and quit are clean.
- [ ] `tests/pi_adapter_smoke.py --bin all` passes on both binaries; unit tests green; typecheck green.
- [ ] `integrations/pi/README.md` compatibility/prerequisites + mounted wrapper API written from
      verified facts only.
- [ ] **Not in scope**: opening a native session or any v1 protocol frame other than the generic
      read-only `status` probe (S2); target pinning/revocation on edit/caret/external-editor (S3);
      text mutation and Undo (S4); install/uninstall docs and mapping docs (S5); indicator and cancel
      feedback styling from pi-voice-stt (S6); anything under `voice_typing/`, `config.toml`,
      `.pi/extensions/` (lab), root `README.md`, `AGENTS.md`.

## All Needed Context

### Context Completeness Check

_Pass._ Below: the exact app-side mount sequence, every public signature used, `CustomEditor`'s real
dispatch order, the mouse model, the module/loader rules for both runtimes, the verified PTY recipe,
the daemon's socket rule and the one generic frame this item sends, pi-voice-stt's patterns and the
exclusion list, the lab's orphan-editor lesson, the toolchain state and every residual unknown with
the command that resolves it. Line numbers are for the installed packages named below; nothing is
inferred where a fact was observed.

### Documentation & References

```yaml
- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/docs/extensions.md
  why: ctx.mode/hasUI guards, registerCommand, registerShortcut, session_start/session_shutdown, ctx.ui editor factories
  critical: "Local copy with exact lines: /home/dustin/.local/lib/node_modules/@earendil-works/pi-coding-agent/docs/extensions.md
             :1161-1178 (ctx.mode 'tui' guard; hasUI is also true in RPC), :1737-1770 (registerCommand; duplicate names get
             numeric suffixes), :1865-1878 (registerShortcut), :473-483 (session_start), :601-633 (session_shutdown),
             :2903-3002 (setStatus/setWidget/setEditorComponent usage), :120-185 (locations, available imports, 'Node.js
             built-ins are also available'), :186-213 (jiti loading)"
- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/src/modes/interactive/interactive-mode.ts
  why: setCustomEditorComponent — the ONLY place the factory runs and callbacks are rewired
  critical: "Installed JS: dist/modes/interactive/interactive-mode.js:2381-2456 (sequence quoted below); :2255-2261
             (ctx.ui wiring: setEditorComponent -> setCustomEditorComponent, getEditorComponent -> editorComponentFactory);
             :481-484 default editor construction; :1880-1934 extension shortcut dispatch; :2608-2645 default handlers"
- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/src/modes/interactive/components/custom-editor.ts
  why: CustomEditor public props and handleInput order
  critical: "Installed: dist/modes/interactive/components/custom-editor.js:51-136 (handleInput), custom-editor.d.ts:1-33.
             Bolt's copy is NOT byte-identical: it adds borderStatus/statusBorderSuffix caches (custom-editor.ts:17-19,46-47,74-77)"
- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/tui/src/components/editor.ts
  why: Editor public API, handleMouse, click synthesis
  critical: "Installed: node_modules/@earendil-works/pi-tui/dist/components/editor.d.ts:33-137 (public members), editor.js:492-552
             (handleMouse: border rows y<=0 are consumed; left click on a text row moves the caret). Undo is PRIVATE (d.ts:214-224).
             No public onPaste / onExternalEditor / setFocus / snapshot."
- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/tui/src/components/mouse-region.ts
  why: why NOT to use MouseRegion for our control row
  critical: "mouse-region.js:1-18: child gets the event FIRST; an editor click consumed by the child never reaches the region callback.
             MouseRegion is only a Component, not an EditorComponent."
- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/docs/keybindings.md
  why: chord format for configured shortcuts
  critical: "Local docs/keybindings.md:38 'Function: f1-f12'. None of the 133 defaultKeys in dist/core/keybindings.d.ts is an F-key.
             Reserved ids extensions may never override: dist/core/extensions/runner.js:7-49 (includes app.editor.external,
             app.interrupt, app.exit, tui.input.submit). A chord colliding with a reserved builtin is SKIPPED with a warning diagnostic
             (runner.js:455-483); the extension cannot query host chords (KeybindingHints exists only on render contexts)."
- url: https://github.com/opensec-git/Pi-Bolt/blob/pi-bolt/docs/PLUGINS.md
  why: stock non-JIT Bolt's extension model
  critical: "Bolt = /home/dustin/.local/bin/pi-bolt -> /home/dustin/.pi-bolt/pi-bolt-linux-x64/pi (ELF, ~235 MiB). Extensions are
             interpreted TS via jiti + Babel (bytecode interpreter, JIT off); PIBOLT_VARIANT=jit is a different build and MUST NOT be
             used. No sandbox/allowlist: node:net/fs/os/path are importable. Same -e / -ne / --mode flags."
- url: https://github.com/opensec-git/Pi-Bolt/blob/pi-bolt/packages/coding-agent/src/core/extensions/loader.ts
  why: Bolt's loader (jiti.import with virtualModules, tryNative:false)
  critical: "Lines ~654-682. Upstream Node build instead uses { alias: getAliases() } (dist/core/extensions/loader.js:487-516). In both,
             '@earendil-works/pi-coding-agent' and '@earendil-works/pi-tui' resolve to the HOST's copies, never to our node_modules."
- url: https://nodejs.org/api/test.html
  why: node:test runner for the host-free unit tests (Node v24.22.0 installed)
  critical: "Run: node --test integrations/pi/test/ . Files must use only erasable TS syntax."
- url: https://nodejs.org/api/typescript.html
  why: native type stripping that makes .ts testable without a build step
  critical: "Requires explicit './x.ts' relative import specifiers; no enums, namespaces or parameter properties.
             Verify unflagged on v24.22.0 in Task 0 (the flagged form was verified: prints 1)."
- url: https://nodejs.org/api/net.html
  why: net.createConnection(path) Unix socket client, 'connect'/'error'/'close'/'data' events, write callbacks
  critical: "Enforce our own deadlines — net sockets have none. setNoDelay(true); never write from more than one place."
- url: https://invisible-island.net/xterm/ctlseqs/ctlseqs.html
  why: SGR (1006) mouse encoding the smoke injects, DECSET 1000/1002/1003/1006, alt-screen 1049, bracketed paste 2004
  critical: "Press ESC [ < 0 ; X ; Y M, release ESC [ < 0 ; X ; Y m, X/Y one-based. Pi synthesizes a 'click' when press and release
             land on the same cell without movement (editor.js comment)."
- url: https://specifications.freedesktop.org/basedir-spec/latest/
  why: XDG_RUNTIME_DIR semantics mirrored by the socket rule and the config file location
  critical: "The daemon fails when XDG_RUNTIME_DIR is unset and never guesses /tmp. So must we."

- file: /home/dustin/.local/lib/node_modules/@earendil-works/pi-coding-agent/dist/modes/interactive/interactive-mode.js
  why: the exact mount sequence the wrapper must survive (lines 2381-2456)
  pattern: "factory(...) -> newEditor.onSubmit = defaultEditor.onSubmit -> newEditor.onChange = defaultEditor.onChange ->
            newEditor.setText(currentText) -> copy borderColor/padding/autocomplete -> if duck-typed CustomEditor: fill missing
            onEscape/onCtrlD/onPasteImage/onExtensionShortcut and copy every default actionHandlers entry ->
            this.editor = newEditor -> editorContainer.addChild(this.editor) -> setFocus -> requestRender"
  gotcha: "onSubmit/onChange are OVERWRITTEN after the factory returns. Callbacks assigned inside the factory do not survive;
          interposition must be an instance accessor installed before returning."

- file: /home/dustin/.local/lib/node_modules/@earendil-works/pi-coding-agent/examples/extensions/border-status-editor.ts
  why: shipped pattern for drawing into the editor's top/bottom border
  pattern: "class BorderStatusEditor extends CustomEditor { render(width) { const lines = super.render(width); if (lines.length < 2) return lines;
            ... lines[0] = fitBorder(topLeft, topRight, width, (t) => this.borderColor(t)); return lines; } }"
  gotcha: "The examples REPLACE the factory with a fresh subclass and never compose getEditorComponent(). We must compose."

- file: /home/dustin/.local/lib/node_modules/@earendil-works/pi-coding-agent/examples/extensions/commands.ts
  why: registerCommand shape (description, optional getArgumentCompletions, handler(args, ctx))
  pattern: "pi.registerCommand(name, { description, handler: async (args, ctx) => { ctx.ui.notify(...) } })"

- file: /home/dustin/src/pi-voice-stt/src/index.ts
  why: REFERENCE ONLY — configurable shortcut + command registration and factory capture (never a dependency)
  pattern: ":581-607 capture previous = getEditorComponent() only if callable; install createVoiceEditorFactory(previousFactory, ...);
            :524-542 pi.registerShortcut(chord as KeyId, { description, handler: async (ctx) => { if (!ctx.hasUI) return; ... } });
            :270 pi.registerCommand('stt', ...); config chord from a JSON file or env, read at load (README.md:100-111)"
  gotcha: "It targets Pi ^0.75.5 (package.json devDependencies) — its API usage is NOT truth for 1.7.0. It also intercepts keys in
          handleInput (src/ui/input-indicator.ts:140-164) and sends on Enter (src/index.ts:623, submitOnStop). Adopt none of that."

- file: .pi/extensions/voice-editor.ts
  why: lab-only evidence of the orphan-editor bug and its fix (never edit, never import)
  pattern: ":404-406 capture previousFactory but never call it; :412-415 create the editor ONLY inside the app-invoked factory and
            instrument that same instance; :113-123 intercept later onChange assignment via defineProperty"
  gotcha: "plan/008_a47116bb2b79/architecture/pi_seam_proof.md:66-71 — calling the captured factory built a second hidden editor:
          socket writes reached the orphan while keys reached the mounted one. That proof ran on Pi 1.0.2; re-prove everything on 1.7.0."

- file: tests/pi_g3_row_lab.py
  why: reusable subprocess hygiene for an isolated launch (do not reuse its tmux/ghostty launch or its verdict)
  pattern: ":138-161 isolated env (private XDG_RUNTIME_DIR/XDG_CONFIG_HOME/TMPDIR, DISPLAY/WAYLAND_DISPLAY removed);
            :588-597 start_new_session + reverse-order os.killpg(SIGKILL); :959-969 2 s joins; :1005-1029 TemporaryDirectory"
  gotcha: ":627-632 redirects pi.err to a file with NO size cap — a new harness must bound every artifact."

- file: voice_typing/daemon.py
  why: canonical socket rule and the one generic frame this item sends
  pattern: "_default_control_socket_path() = $XDG_RUNTIME_DIR/voice-typing/control.sock, RuntimeError when unset (:934-957);
            ControlServer.start() creates the dir 0700 and chmods the socket 0600 (:4891-4924); generic {\"cmd\":\"status\"} ->
            {\"ok\":true,\"listening\":...,\"native\":{state,id,reason,recoverable,hint}} — status is always allowed, even under a live owner"
  gotcha: "voicectl/control socket has no read timeout of its own (AGENTS.md). Our client owns every deadline. NEVER run the daemon for
          this item — the smoke uses a mock peer."

- file: voice_typing/editor_protocol.py
  why: framing bounds to mirror in the TS codec (protocol semantics belong to S2)
  pattern: "MAX_FRAME_BYTES = 32 KiB per frame INCLUDING the newline (:81); strict UTF-8; one JSON object per line; outbound queue 64 (:459)"
  gotcha: "Read-only. Do not import Python; mirror the constants and cite them in a comment."

- file: tests/test_native_socket.py
  why: hermetic test conventions (real production pieces + fakes, no live daemon, no subprocess)
  pattern: "autouse _forbid_subprocess (:57-69); explicit private socket path (:203-205); frame traces asserted exactly (:294-326)"

- docfile: plan/009_ef3b49b0fc0d/P1M2T1S1/research/pi_extension_api.md
  why: every Pi 1.7.0 signature and source line quoted verbatim (2266 lines)
  section: "§3 interactive-mode sequence, §4 CustomEditor dispatch order, §5 Editor + mouse, §6 loader/module policy, §8 gotchas"
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S1/research/pi_bolt_runtime_and_pty_harness.md
  why: pi-bolt identity, loader, code-path differences, lab harness inventory, toolchain
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S1/research/v1_wire_and_conventions.md
  why: daemon wire grammar and socket/status facts (for S2 handoff and README limits)
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S1/research/RESEARCH_INDEX.md
  why: probe output, pi-voice-stt patterns/exclusions, extra pins
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S1/research/pty_probe.py
  why: the verified isolated-PTY launch recipe (seed of the smoke harness)
```

### Current codebase tree (relevant parts)

```bash
# /home/dustin/projects/voice-typing  (voice_typing/ is READ-ONLY for this item)
integrations/pi/
└── node_modules/            # ONLY this exists; untracked (.gitignore:11 node_modules/)
    ├── .bin/{pi,tsc}        # tsc --version -> 7.0.2 ; node is v24.22.0
    ├── @earendil-works/pi-coding-agent/   # 1.7.0  (types + node --test only; runtime uses the HOST copy)
    ├── @earendil-works/pi-tui/            # 1.7.0
    ├── typescript/            # 7.0.2
    └── @types/node/           # 24.19.4
tests/
├── pi_seam_lab.py, pi_seam_support.py, pi_g3_row_lab.py, pi_g3_row_support.py   # lab evidence; hygiene only
├── test_pi_editor.py, test_pi_seam_support.py, test_pi_g3_row_support.py        # lab unit tests
└── test_native_socket.py …                                                     # hermetic daemon-side suites
.pi/extensions/voice-editor.ts                   # LAB-ONLY; leave untouched
voice_typing/pi_editor.py                        # LAB-ONLY; leave untouched
# pytest collects tests/test_*.py only; node_modules and tools are excluded (pyproject.toml)
```

### Desired codebase tree with files to be added and responsibility of file

```bash
integrations/pi/
├── package.json                 # name "voice-typing-pi", private, "type": "module" (Task 0 h), "pi": {"extensions": ["./index.ts"]},
│                                # devDeps: pi-coding-agent 1.7.0, pi-tui 1.7.0, typescript ^7.0.2, @types/node ^24.19.4
│                                # peerDeps: pi-coding-agent >=1.7.0, pi-tui >=1.7.0   — NO "dependencies"
├── package-lock.json            # committed; node_modules stays ignored
├── tsconfig.json
├── index.ts                     # default (pi: ExtensionAPI): reads config, registers commands + shortcuts, wires
│                                #   wrapper/actions/socket/trace, owns session_start / session_shutdown
├── src/
│   ├── ansi.ts                  # host-free: visibleWidth(), spliceColumns() (SGR/OSC-aware), pure
│   ├── surface.ts               # host-free: ControlSurface — labels for state, spans(width,state), hitTest(event), decorate(line)
│   ├── actions.ts               # host-free: ActionName, ActionSource, DraftFacts, ActionSink port, createDispatcher()
│   ├── config.ts                # host-free: loadShortcutConfig(), chord validation, no defaults
│   ├── socket.ts                # node:net only: createSocketRuntime() (connect deadline, framing, writer queue, timer)
│   ├── trace.ts                 # node:fs only: bounded trace sink (<= 256 lines x <= 600 bytes, 0600, ids/lengths only)
│   └── wrapper.ts               # host-free: mountVoiceEditor(ctxLike, deps) — stock base injected by index.ts
└── test/
    ├── ansi.test.ts  surface.test.ts  actions.test.ts  config.test.ts  socket.test.ts  wrapper.test.ts
integrations/pi/README.md
tests/pi_adapter_smoke.py            # runner: scenarios S0..S10 per binary
tests/pi_adapter_smoke_support.py    # PtyChild, Screen (minimal cell model), MockPeer, private_env()
tests/test_pi_adapter_smoke_support.py
tests/test_pi_adapter_unit.py
```

### Known Gotchas of our codebase & Library Quirks

```text
PI 1.7.0 (observed in the installed package; see research/pi_extension_api.md)
# CRITICAL: names differ from the architecture note's wording. Real API: EditorFactory, EditorComponent,
#   pi.registerShortcut(chord, {description, handler(ctx)}), pi.registerCommand(name, {...}),
#   ctx.mode ("tui" | "rpc" | "json" | "print"), TuiMouseEvent / TuiMouseEventResult.
#   There is NO ctx.keybindings.register, NO when-expression, NO ctx.ui.alert, NO setEditorComponent return value.
# CRITICAL: ctx.hasUI is TRUE in RPC mode, where setEditorComponent is a silent no-op (dist/modes/rpc/rpc-mode.js:198-209)
#   and getEditorComponent() returns undefined. Guard on ctx.mode === "tui", not hasUI.
# CRITICAL: the app overwrites instance.onSubmit and instance.onChange AFTER the factory returns
#   (interactive-mode.js:2398-2399). Install accessor properties on the instance BEFORE returning it.
# CRITICAL: Pi's transfer uses getExpandedText() then setText() on the new instance — never call the captured
#   previous factory yourself "to read its text"; that is the orphan-editor bug.
# CRITICAL: extension shortcuts collide with reserved builtins by being SKIPPED (runner.js:470-472) and the
#   extension cannot see host chords. Ship no default chord; document reserved ids; the smoke uses f6/f7/f8.
# CRITICAL: avoid ctrl+shift+<letter> defaults — pi-tui misparses Kitty modifier 5 (pi-voice-stt src/index.ts:545-560).
# CRITICAL: MouseRegion delegates to its child FIRST (mouse-region.js:12-15); an editor consumes border clicks
#   (editor.js:515-517). Put hit-testing in an instance-level handleMouse override that runs BEFORE the base.
# CRITICAL: render(width) may return a CACHED array ("callers must not modify it") — copy before editing line 0.
# CRITICAL: undo/undoStack are private; Editor has no public setFocus/onPaste/snapshot (editor.d.ts:214-224).
#   Do not reach for them in this item (S4 will need a public route or a blocker).
# CRITICAL: host packages resolve to the HOST's copies under jiti (alias / virtualModules). Never rely on identity
#   with integrations/pi/node_modules; duck-type exactly like the app does:
#   "actionHandlers" in editor && editor.actionHandlers instanceof Map.

PI-BOLT 1.3.2 (observed)
# CRITICAL: its custom-editor is not byte-identical (borderStatus/statusBorderSuffix caches); interactive-mode is an
#   embedded transformed bundle. Source keeps `newEditor.onChange = this.defaultEditor.onChange` (interactive-mode.ts:3503).
#   Treat the mount sequence as the same contract, but PROVE it on the binary — never infer from upstream.
# CRITICAL: `pi-bolt` on this machine already is the JIT-off build. Never set PIBOLT_VARIANT.

NODE / TYPESCRIPT
# CRITICAL: relative imports must carry the ".ts" extension ("./actions.ts") for node --test; jiti accepts it.
# CRITICAL: erasable syntax only (no enums, namespaces, parameter properties, import-equals); tsconfig erasableSyntaxOnly.
# CRITICAL: only index.ts imports from @earendil-works/pi-* so unit tests never load the host package graph.

VOICE-TYPING REPO
# CRITICAL (AGENTS.md): every non-trivial command under GNU `timeout` plus a larger bash-tool timeout; never run the
#   daemon or `voicectl start|stop|toggle`; /tmp is RAM — bound every file; PATH shims must exec the real binary.
# CRITICAL: tests/pi_adapter_smoke.py is NOT named test_*.py on purpose — it spawns real Pi binaries and must not run
#   in the default pytest suite.
# CRITICAL: the real control socket has no timeout and a wedged daemon blocks forever. This item never connects to it;
#   the mock peer lives under a PRIVATE XDG_RUNTIME_DIR.
```

## Implementation Blueprint

### Data models and structure

```ts
// ---- src/actions.ts (host-free) ----
export type ActionName = "start" | "stop" | "cancel";            // explicit only: no toggle, no send
export type ActionSource = "pointer" | "shortcut" | "command";
export type AdapterState = "inactive" | "idle" | "busy" | "unreachable";  // S6 may extend
export interface DraftFacts { readonly bytes: number; readonly nonEmpty: boolean }  // NEVER the text itself
export interface ActionSink {                                   // S2 replaces the default sink with the session client
  readonly state: AdapterState;
  onAction(name: ActionName, source: ActionSource, draft: DraftFacts, ui: UiPort): Promise<void> | void;
}
export interface UiPort { setStatus(text: string | undefined): void; notify(text: string, kind: "info" | "warning" | "error"): void }

// ---- src/socket.ts (node:net only; transport, no v1 semantics) ----
export const MAX_FRAME_BYTES = 32768;      // mirrors voice_typing/editor_protocol.py:81 (incl. newline)
export const MAX_QUEUED_LINES = 64;        // mirrors editor_protocol.py:459
export type LossReason = "too_large" | "bad_utf8" | "bad_json" | "overflow" | "timeout" | "eof" | "io";
export interface SocketEvents {
  onConnected(): void;  onFrame(obj: unknown): void;  onLoss(reason: LossReason, detail: string): void;  onClosed(): void;
}
export interface SocketRuntime { connect(): void; send(obj: unknown): boolean; destroy(): void; readonly connected: boolean }
// injectable: createConnection, setTimeout/clearTimeout, setInterval/clearInterval, now()  -> unit-testable without I/O

// ---- src/wrapper.ts (host-free) ----
export interface EditorLike {                 // the subset of EditorComponent this item relies on; verified at mount
  getText(): string; handleInput(data: string): void; render(width: number): readonly string[];
  handleMouse?(event: unknown): unknown; onSubmit?(t: string): void; onChange?(t: string): void;
}
export interface MountDeps {
  createStockBase(tui: unknown, theme: unknown, keybindings: unknown): EditorLike;   // index.ts: new CustomEditor(...)
  surface: ControlSurface; dispatch(name: ActionName, source: ActionSource): void;
  observe?: { onChange?(text: string): void; onInput?(data: string): void }        // seam for S3
  trace(ev: string, data?: Record<string, string | number | boolean>): void;
}
export interface Mount {                       // the handoff object for S2/S3/S5/S6
  readonly factory: (tui: unknown, theme: unknown, keybindings: unknown) => EditorLike;
  instance(): EditorLike | undefined;          // undefined until Pi invoked the factory
  valid(): boolean;                            // sticky false after replacement / shutdown / non-TUI
  checkMounted(): boolean;                     // ctx.ui.getEditorComponent() === factory, re-evaluated on every call
  draft(): DraftFacts;                         // via instance().getText(); bytes + nonEmpty only
  dispose(): void;                             // restore previous factory ONLY if ours is still installed
}
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: VERIFY residual unknowns (bounded, <= 20 min; record results in research/decisions.md — one line each)
  - RUN (bash timeout 60): timeout 30 integrations/pi/node_modules/.bin/tsc --version        # expect 7.0.2
  - RUN: create a scratch .ts with `const x: number = 1` under a mktemp -d dir and
         `timeout 30 node --test <file>` UNFLAGGED; if Node rejects .ts, note that `--experimental-strip-types` is required
  - READ dist/modes/interactive/interactive-mode.js:481-486 and copy the default-editor option literal verbatim
         (it includes embedWorkingStatus: true; interactive-mode.js:100-101 embeds status in the border only then)
  - RUN: timeout 20 pi --version   -> must start with "1.7.0"
         timeout 20 /home/dustin/.local/bin/pi-bolt --version -> must equal "1.7.0 (Pi-Bolt 1.3.2, linux-x64, JIT off)"
         readlink -f /home/dustin/.local/bin/pi-bolt ; readlink -f "$(command -v pi)"
  - GREP docs/settings.md for the settings file path (expected ~/.pi/agent/settings.json) and docs/slash-commands.md
         for /reload; GREP types.d.ts for any version accessor (diagnostic only; NOT a gate)
  - PROVE "type": "module" in integrations/pi/package.json loads under jiti in BOTH binaries (smoke Task 7);
         if it fails on either, drop the field (Node still detects ESM syntax) and record it
  - PRINT the editor's top border row from the smoke's Screen model on both binaries (corner characters, where the
         embedded status goes) BEFORE finalizing surface.ts; surface must not assume upstream's border layout
  - STOP-AND-DOCUMENT (README "Blockers") instead of forcing: no public mouse path in regular tuiMode; Bolt border
         layout that cannot host the control row; settings-route load failure on either binary

Task 1: CREATE integrations/pi/package.json, package-lock.json, tsconfig.json
  - IMPLEMENT: package.json — name "voice-typing-pi", "private": true, "type": "module" (per Task 0),
    "pi": {"extensions": ["./index.ts"]} (docs/packages.md:67-72), devDependencies exactly
    "@earendil-works/pi-coding-agent": "1.7.0", "@earendil-works/pi-tui": "1.7.0", "typescript": "^7.0.2",
    "@types/node": "^24.19.4"; peerDependencies ">=1.7.0" for both host packages; NO "dependencies"
    ("Do not list the host-provided packages above in dependencies" — docs/extensions.md Available Imports)
  - IMPLEMENT: tsconfig.json — "strict", "noEmit", "target"/"lib" es2023, "module"/"moduleResolution" nodenext,
    "allowImportingTsExtensions", "verbatimModuleSyntax", "erasableSyntaxOnly", "types": ["node"], "skipLibCheck"
  - RUN: cd integrations/pi && timeout 120 npm install --no-audit --no-fund   (keeps the already-installed versions)
  - NAMING/PLACEMENT: as in the desired tree; `npm ls` must print the pinned versions

Task 2: CREATE src/trace.ts, src/ansi.ts, src/config.ts (+ their tests)
  - IMPLEMENT trace.ts: createTrace(path?) — inactive unless path given; appendFileSync, 0o600,
    HARD CAP 256 lines then stops; each line {"t":ms,"ev":...,...} <= 600 bytes; values are ids/counts/booleans,
    never draft text. index.ts passes process.env.VOICE_TYPING_PI_TRACE.
  - IMPLEMENT ansi.ts: visibleWidth(s) (skips CSI/OSC sequences; width 1 per code point, 0 for combining marks,
    2 for wide ranges); spliceColumns(s, col, insert) that cuts at a visible column, keeps every SGR token,
    and re-emits the remainder. PURE, no pi-tui import.
  - IMPLEMENT config.ts: loadShortcutConfig(env) -> { start?, stop?, cancel? } reading
    $VOICE_TYPING_PI_CONFIG, else ${XDG_CONFIG_HOME:-$HOME/.config}/voice-typing/pi.json,
    shape {"shortcuts":{"start":"f6","stop":"f7","cancel":"f8"}}; missing file -> no chords; a chord is accepted only
    if it matches /^[a-z0-9]+(\+(ctrl|alt|shift|meta|[a-z0-9]+))*$/ after trim+lowercase and names start|stop|cancel;
    invalid entries are dropped and RETURNED as warnings (shown once at session_start) — never thrown
  - FOLLOW pattern: pi-voice-stt src/index.ts:524-542 (chord resolved at load; restart or /reload to apply)
  - TEST: test/ansi.test.ts (widths, SGR preserved, narrow widths), test/config.test.ts (valid, invalid, missing, env override)
  - RUN: timeout 120 node --test integrations/pi/test/

Task 3: CREATE src/actions.ts (+ test)
  - IMPLEMENT: createActionDispatcher(sink: ActionSink, guard: () => boolean, draft: () => DraftFacts, trace)
    .dispatch(name, source, ui): if !guard() -> trace("refused",{reason}) + ui.setStatus("voice-typing: inactive") and
    return; else trace("action",{name,source,draftBytes,draftChanged:false}) then sink.onAction(...)
  - IMPLEMENT: RecordingSink (used ONLY by unit tests) and, in index.ts, the DefaultSink for this item:
    start -> connect the runtime, send {"cmd":"status"} (generic, read-only, always allowed on the daemon), on reply
    setStatus("voice-typing: daemon reachable") then destroy; on loss -> setStatus by reason
    ("voice-typing: daemon unreachable" | "voice-typing: daemon did not answer"); stop/cancel ->
    ui.notify("voice-typing: no dictation session is open", "info")
  - NAMING: exactly three ActionName values; NO toggle, NO send/submit, NO Esc handling
  - TEST: test/actions.test.ts — refusal path never calls the sink; success path calls it exactly once with draft facts;
    DraftFacts carries no text property (assert Object.keys)

Task 4: CREATE src/socket.ts (+ test)
  - IMPLEMENT: createSocketRuntime({ socketPath, events, inject }): connect() = net.createConnection(socketPath),
    3 s connect deadline -> onLoss("timeout"); on 'connect' -> onConnected; 'data' -> buffer, split on 0x0A,
    a line longer than MAX_FRAME_BYTES (newline included) -> onLoss("too_large") + destroy; decode with
    new TextDecoder("utf-8", {fatal:true}) (-> "bad_utf8"), JSON.parse (-> "bad_json"); 'close'/'end' -> onLoss("eof")
    once; 'error' -> onLoss("io", code). send(obj) -> false when disconnected or queue full (-> onLoss("overflow"));
    otherwise queue JSON.stringify(obj) + "\n" and write strictly one line at a time (write callback pops the next).
    reply deadline 3 s per expected frame, armed by index.ts via inject timers. destroy() idempotent: clear timers,
    remove listeners, socket.destroy(). All timers unref()'d.
  - SOCKET PATH: resolveSocketPath(env) = `${env.XDG_RUNTIME_DIR}/voice-typing/control.sock`; unset/empty XDG_RUNTIME_DIR
    -> throw Error("voice-typing: XDG_RUNTIME_DIR is not set") BEFORE any connect. No /tmp fallback, no env override —
    the smoke isolates by setting XDG_RUNTIME_DIR itself.
  - TEST: test/socket.test.ts with an injectable fake socket — frames split across chunks; \r tolerated; oversize;
    invalid UTF-8 bytes; queue overflow at 65; sequential writes in order; timers cleared on destroy; loss reported once
  - FOLLOW pattern (tests): tests/test_native_socket.py:57-69 — no real network, no subprocess

Task 5: CREATE src/surface.ts (+ test)
  - IMPLEMENT: ControlSurface with labels for the three actions, all three ALWAYS visible in this item
    (start ▶, stop ■, cancel ✕; ASCII fallback allowed), each rendered as " ▶ start " etc. via base.borderColor
    spans(width, state) -> [{name, col0, col1}] right-aligned, leaving the LAST cell (border corner) untouched;
    returns [] when width < minWidth -> row is display-only
    hitTest(event, width) -> ActionName | undefined only for type "click", button "left", y === 0, x inside a span
    decorate(line0, width) -> spliceColumns(line0, width - total - 1, labels)
  - GOTCHA: editor.js:515-517 consumes border clicks and returns {handled:true, focus:true}; our override must run FIRST
    and return {handled:true, focus:true, render:true} for a hit, else delegate to the base with the original event
  - TEST: test/surface.test.ts — spans on plain and SGR-laden lines; corner preserved; narrow width hides; hit test
    rejects y!=0, right button, press/release/move types

Task 6: CREATE src/wrapper.ts (+ test) — the mounted wrapper
  - IMPLEMENT mountVoiceEditor(ctxLike, deps) exactly in this order:
      1. guard: ctxLike.mode === "tui" and typeof getEditorComponent/setEditorComponent === "function"
         and getEditorComponent() !== undefined-or-factory sanity; else trace("inactive",{reason}) and return a Mount
         with valid()===false (caller shows ONE setup message)
      2. const previous = ctxLike.getEditorComponent()        // captured, NEVER called here
      3. let base; const factory = (tui, theme, kb) => {
             if (!base) { base = previous ? previous(tui, theme, kb) : deps.createStockBase(tui, theme, kb);
                          instrument(base); trace("base-created",{kind: previous ? "previous" : "stock"}); }
             return base; }                                  // the SAME instance every time
      4. ctxLike.setEditorComponent(factory); trace("installed")
      5. instrument(base): verify primitives (getText, handleInput, render are functions) else sticky-invalidate with
         reason "unsupported-editor"; then define own-property overrides on the INSTANCE:
           render(w)      -> lines = baseRender.call(base, w); if (!valid() || lines.length < 2) return lines;
                            out = lines.slice(); out[0] = surface.decorate(lines[0], w, base.borderColor); return out
           handleMouse(e) -> hit = valid() && surface.hitTest(e, e.width); if (hit) { deps.dispatch(hit,"pointer");
                              return {handled:true, focus:true, render:true}; } return baseHandleMouse.call(base, e)
           handleInput(d) -> deps.observe?.onInput?.(d); return baseHandleInput.call(base, d)   // byte-identical, once
           onSubmit/onChange -> accessor properties: setter stores the app-assigned fn; getter returns a stable
                              chain fn that calls the previous descriptor's getter result (if any), then the stored fn,
                              then our observers — each exactly once. Install BEFORE returning the instance.
      6. checkMounted(): ok = ctxLike.getEditorComponent() === factory; if (!ok) { sticky false; trace("replaced") }
         evaluate once via setTimeout(0) after installation AND on every dispatch (a later extension may replace us)
      7. dispose(): if (ctxLike.getEditorComponent() === factory) ctxLike.setEditorComponent(previous)  // never clobber
         a later extension's factory; sticky false; trace("disposed")
  - FOLLOW pattern: .pi/extensions/voice-editor.ts:404-419 (correct composition) — reimplemented, not imported
  - NAMING: mountVoiceEditor / Mount; PLACEMENT: src/wrapper.ts; NO import of pi packages here
  - TEST: test/wrapper.test.ts with a fake ctxLike + counting previous factory + duck-typed base:
         (1) Pi-like caller invokes the factory twice -> same instance, previous called once;
         (2) caller assigns onSubmit/onChange after the factory -> each called once with identical args, observers after;
         (3) base with an existing accessor descriptor -> chained; (4) handleInput passthrough identical;
         (5) render leaves the base's cached array unmodified and returns it unchanged when invalid;
         (6) replaced factory -> checkMounted false -> dispatch refuses; dispose leaves the replacement alone;
         (7) dispose restores previous only when ours is installed

Task 7: CREATE index.ts — the only host-facing module
  - IMPLEMENT default (pi: ExtensionAPI):
      const trace = createTrace(process.env.VOICE_TYPING_PI_TRACE); trace("loaded")
      const cfg = loadShortcutConfig(process.env)
      pi.registerCommand("voice-start" | "voice-stop" | "voice-cancel", { description, handler: async (_a, ctx) =>
          dispatcher.dispatch(name, "command", port(ctx)) })     // trace("command-registered",{name})
      for each configured chord: pi.registerShortcut(chord, { description: "voice-typing: <name>",
          handler: async (ctx) => dispatcher.dispatch(name, "shortcut", port(ctx)) })   // trace("shortcut-registered",{chord})
      pi.on("session_start", (_e, ctx) => { trace("session_start",{mode: ctx.mode}); if (ctx.mode !== "tui") return;
          mount = mountVoiceEditor(ctx.ui, {...createStockBase: (t, th, kb) => new CustomEditor(t, th, kb, <literal from Task 0>)});
          if (!mount.valid()) ctx.ui.notify(setupMessage, "warning"); else ctx.ui.setStatus("voice-typing", "idle — click ▶ start in the prompt border") })
      pi.on("session_shutdown", () => { runtime.destroy(); mount?.dispose(); ctx.ui.setStatus("voice-typing", undefined);
          trace("shutdown"); mount = undefined })     // every resource released; module state reset for /reload
  - GOTCHA: createStockBase constructs the STOCK class with the SAME option literal Pi uses for its default editor
    (interactive-mode.js:481-486) so behavior is unchanged when no other factory exists
  - RUN: timeout 120 integrations/pi/node_modules/.bin/tsc --noEmit -p integrations/pi

Task 8: CREATE tests/pi_adapter_smoke_support.py + tests/test_pi_adapter_smoke_support.py
  - IMPLEMENT PtyChild: pty.fork() (child is a new session), TIOCSWINSZ 40x120, non-blocking reads with select,
    in-memory RING buffer <= 256 KiB, write(bytes), wait(predicate, timeout), killpg(SIGKILL) + waitpid in close()
  - IMPLEMENT private_env(root) -> dict: HOME, XDG_CONFIG_HOME, XDG_RUNTIME_DIR, XDG_CACHE_HOME, TMPDIR under root
    (dirs 0700); TERM=xterm-256color; LANG=C.UTF-8; PATH=/usr/bin:/bin; DROP DISPLAY, WAYLAND_DISPLAY, TMUX, STY,
    ZELLIJ, PIBOLT_VARIANT and every VOICE_TYPING_PI_* from the parent; then set
    VOICE_TYPING_PI_CONFIG=<root>/voice-typing-pi.json (f6/f7/f8) and VOICE_TYPING_PI_TRACE=<root>/trace.jsonl
  - IMPLEMENT Screen: minimal cell model over a rows x cols grid — CSI H/f (CUP), A/B/C/D (cursor), J (ED), K (EL),
    S/T (scroll), m (ignore), ?...h/l (ignore), ESC 7/8, ESC D, ESC M, CR, LF (scroll at bottom), TAB, BEL (ignore),
    OSC/DCS/APC (skip to BEL/ST), printable (width 1; 2 for U+1100-115F, U+2E80-A4CF, U+AC00-D7AF; combining -> append);
    unknown sequences ignored. text() -> list of row strings; find(needle) -> (row, col) 0-based or None
  - IMPLEMENT MockPeer(path): AF_UNIX stream socket; mkdir voice-typing 0700, socket chmod 0600; accept loop with
    deadline; per-connection reader (lines <= 32 KiB) appending to a bounded list (<= 200); scenario handlers:
    "status-ok" (reply one {"ok":true,"listening":false,...} line), "silent" (accept, never reply), "garbage"
    (reply b"\xff\xfe\n"), "close" (accept then close); EOF tracked; close() removes the socket file
  - SAFETY: no file under /tmp is unbounded; TemporaryDirectory with ignore_cleanup_errors; signal.alarm in the runner
  - TEST (pytest, hermetic): Screen against synthetic sequences (CUP+text, ED, EL, SGR ignored, LF scroll, OSC skip);
    private_env drops the listed variables; MockPeer round-trip on a tmp_path socket

Task 9: CREATE tests/pi_adapter_smoke.py — bounded isolated-PTY smoke (stdlib only; run explicitly)
  - CLI: --bin {upstream|bolt|all} --timeout <per-scenario s, default 30>; exit 0 PASS, 1 FAIL, 2 environment
    (binary missing -> that binary reports SKIP with reason; a version MISMATCH is a FAIL, never a skip)
  - BINARIES (identified, never substituted): upstream = readlink -f "$(command -v pi)" with --version starting
    "1.7.0"; bolt = /home/dustin/.local/bin/pi-bolt resolving to /home/dustin/.pi-bolt/pi-bolt-linux-x64/pi with
    --version == "1.7.0 (Pi-Bolt 1.3.2, linux-x64, JIT off)"
  - LAUNCH (per scenario; from research/pty_probe.py): cwd=<root>/home/proj; argv `<bin> -ne -e <abs>/integrations/pi/index.ts`;
    scenario S10 instead writes <root>/home/.pi/agent/settings.json = {"extensions":["<abs>/integrations/pi/index.ts"]}
    and launches `<bin>` with no flags
  - SCENARIOS (each = fresh child + fresh peer state; all waits bounded; a missing needle FAILS with the rendered
    grid + trace dumped, bounded):
      S0 preflight versions
      S1 mount: trace order loaded -> session_start(mode=tui) -> base-created(kind=stock) x1 -> shortcut-registered x3
         -> command-registered x3 -> mounted-check(ok=true); Screen row with "start" AND "stop" AND "cancel"; no
         "replaced" event
      S2 chord + socket: type "hello draft" -> visible; send f6 "\x1b[17~" -> trace action{name:start,source:shortcut,
         draftBytes:11,draftChanged:false} -> socket-connect -> socket-frame-out{cmd:"status"} -> socket-frame-in{ok:true}
         -> socket-close; peer log == ['{"cmd":"status"}']; Screen still shows "hello draft"; status text "daemon reachable"
      S3 pointer: find the "stop" label -> SGR click press+release at its (col,row) -> action{stop,pointer} once;
         same for "cancel"; click "start" -> action{start,pointer, draftBytes:11, draftChanged:false}; draft unchanged;
         click a cell inside the draft row -> NO action traced
      S4 command: ctrl+c (\x03) clears the draft; type "/voice-start\r" (Enter is \r) -> action{start,command} once;
         Screen no longer contains "/voice-start"
      S5 daemon absent (no peer, no socket file): click "start" -> socket-error{code:"ENOENT"} -> status "daemon unreachable"
      S6 silent peer: click "start" -> socket-loss{reason:"timeout"} within deadline+2 s -> status "did not answer";
         a second click still works (runtime reusable after destroy)
      S7 garbage peer: loss "bad_utf8"; no crash; UI alive
      S8 reload: type "/reload\r" -> second session_start + mounted-check(ok=true); base-created total == 2; click
         "start" -> exactly ONE action; Screen shows exactly one row carrying the labels
      S9 quit: "\x04" twice -> exit code 0 within 5 s; trace has shutdown; peer saw EOF on every connection
      S10 settings route: launch without flags -> mounted-check(ok=true); click "start" -> one action
  - TEARDOWN: try/finally -> killpg every child, peer.close(), TemporaryDirectory cleanup; after the run assert
    no process matches the run token and `ls /tmp | grep -c '^vt-pi-smoke-'` is 0 (the run token is in argv)
  - RUN: timeout 420 .venv/bin/python tests/pi_adapter_smoke.py --bin all      (bash timeout 480)

Task 10: CREATE tests/test_pi_adapter_unit.py
  - IMPLEMENT: one test that runs `node --test <abs>/integrations/pi/test/` via subprocess with timeout=120,
    asserts returncode == 0 and prints the tail on failure; pytest.skip("node >= 24 not available") when
    `node --version` is missing or < 24, and skip when integrations/pi/node_modules is absent
  - GOTCHA: pass cwd=<repo> and an absolute test path; never `shell=True`

Task 11: WRITE integrations/pi/README.md  [Mode A] — verified facts and limits ONLY
  - SECTIONS: "Compatibility" (exact versions and binaries verified, by which smoke scenario; "other versions are
    unverified and the adapter reports itself inactive when a required public API is missing");
    "Prerequisites" — daemon side (running voice-typing daemon, XDG_RUNTIME_DIR set, socket rule) and adapter side
    (Pi build exposing ctx.ui.getEditorComponent/setEditorComponent/registerCommand/registerShortcut, Node not
    required by the user; no compositor, display server, tmux, GPU, distro or systemd dependency in the editor path)
    as separate lists; "Verified load routes" (-e path, settings.json extensions); "Limits" (pointer controls need
    tuiMode "fullscreen" — the default — and an SGR-1006 terminal; in "regular" tuiMode the row is display-only;
    slash commands consume the draft line so use them only on an otherwise-empty draft; chords are opt-in, read at
    load, restart or /reload to apply; reserved builtin chords are skipped by Pi with a warning; avoid
    ctrl+shift+letter; a factory installed after ours deactivates the adapter — order extensions so voice-typing
    is last; inactive in rpc/json/print); "Blockers" (only what was observed); "Mounted wrapper API" (the Mount
    object, ActionSink, SocketRuntime, ControlSurface, config shape, trace env var)
  - RULE: every sentence must be backed by a passing smoke scenario, a unit test, or a cited source line.
    Anything unverified is labelled "not verified" or omitted

Task 12: FULL GATES (Validation Loop below) + scope check
  - RUN all levels; `git status --short` must show only the desired tree; nothing under voice_typing/ changed
```

### Implementation Patterns & Key Details

```ts
// THE FACTORY — one base, created by Pi's own call, returned every time (wrapper.ts)
const previous = ctxLike.getEditorComponent();            // captured only
let base: EditorLike | undefined;
const factory = (tui, theme, keybindings) => {
  if (!base) {
    base = previous ? previous(tui, theme, kb) : deps.createStockBase(tui, theme, keybindings);
    instrument(base);                                     // accessors + overrides, BEFORE Pi rewires
    trace("base-created", { kind: previous ? "previous" : "stock" });
  }
  return base;                                            // Pi does: newEditor.onSubmit/onChange = ..., setText, addChild, setFocus
};
ctxLike.setEditorComponent(factory);
// PATTERN (pi_seam_proof.md:66-71): calling `previous` anywhere else builds a second hidden editor. Never.

// CALLBACK FAN-OUT — the app overwrites onSubmit/onChange after the factory returns (interactive-mode.js:2398-2399)
function interpose(instance: object, key: "onSubmit" | "onChange", observer?: (t: string) => void) {
  const prior = Object.getOwnPropertyDescriptor(instance, key);   // data prop, another extension's accessor, or absent
  let assigned: ((t: string) => void) | undefined = prior?.get ? undefined : prior?.value;   // data property case
  const chain = (t: string) => {
    if (prior?.get) { prior.get.call(instance)?.(t); }     // accessor case: the earlier extension's chain runs once
    else if (assigned) { assigned(t); }                   // data case: exactly one stored callback, once
    observer?.(t);                                        // our observer always runs last
  };
  Object.defineProperty(instance, key, { configurable: true,
    get: () => chain,
    set: (fn) => { if (prior?.set) prior.set.call(instance, fn); else assigned = fn; } });
}
// CRITICAL: exactly ONE of the two branches stores/calls the app-assigned callback — never both. The unit test pins
// "once, identical args, observers last" for the data case, the accessor case, and the no-prior case.

// POINTER CONTROL — our override runs BEFORE the base consumes the border click (editor.js:515-517)
base.handleMouse = (event) => {
  const hit = mount.valid() && surface.hitTest(event, event.width);     // only type "click", left button, y === 0
  if (hit) { deps.dispatch(hit, "pointer"); return { handled: true, focus: true, render: true }; }
  return baseHandleMouse.call(base, event);                             // caret positioning, autocomplete, selection
};

// TOP BORDER — right-aligned labels, last cell (corner) kept; never mutate a cached array
base.render = (width) => {
  const lines = baseRender.call(base, width);
  if (!mount.valid() || lines.length < 2) return lines;
  const out = lines.slice();
  out[0] = surface.decorate(lines[0], width, base.borderColor);          // spliceColumns keeps every SGR token
  return out;
};

// STOCK BASE — same class and SAME option literal as Pi's default editor (interactive-mode.js:481-486)
createStockBase: (tui, theme, keybindings) => new CustomEditor(tui, theme, keybindings, { /* literal from Task 0 */ })

// EXPLICIT ACTIONS — three names, three routes, one dispatcher (actions.ts / index.ts)
pi.registerCommand("voice-start", { description: "voice-typing: start dictation",
  handler: async (_args, ctx) => dispatcher.dispatch("start", "command", port(ctx)) });
pi.registerShortcut(chord, { description: "voice-typing: start",
  handler: async (ctx) => dispatcher.dispatch("start", "shortcut", port(ctx)) });
// NO toggle. NO submit on stop. NO Esc-to-cancel. Enter is never intercepted. (PRD §4.8.1 E exclusions)

// SOCKET RUNTIME — transport only; one writer; our deadlines (socket.ts)
const socket = net.createConnection(socketPath);        // $XDG_RUNTIME_DIR/voice-typing/control.sock, nothing else
// GOTCHA: TextDecoder must be fatal:true — the daemon emits strict UTF-8; a bad byte is loss, not a replacement char.
// GOTCHA: timers unref()'d so a forgotten runtime never keeps Pi alive; session_shutdown destroys it anyway.
```

```yaml
INTEGRATION POINTS:
  SOCKET:   none new — client of the existing $XDG_RUNTIME_DIR/voice-typing/control.sock (daemon untouched);
            in this item only the generic read-only {"cmd":"status"} probe is sent, and only to the mock peer in tests
  CONFIG:   none in config.toml. Adapter-owned optional file ${XDG_CONFIG_HOME:-$HOME/.config}/voice-typing/pi.json
            ({"shortcuts":{...}}); env overrides VOICE_TYPING_PI_CONFIG (path) and VOICE_TYPING_PI_TRACE (diagnostics)
  PI:       loaded as an extension (opt-in): -e <path> or settings.json "extensions"; manifest "pi.extensions" for S5
  PYTHON:   no new runtime or dev dependency (pyproject untouched); smoke + support are stdlib-only

HANDOFF SEAMS (what each sibling takes over — do not remove or rename without updating them):
  S2 session client:   socket.ts createSocketRuntime (connect/send/onFrame/onLoss/timers)  +  actions.ts ActionSink
                       (replace DefaultSink)  +  DraftFacts; wire grammar in research/v1_wire_and_conventions.md
  S3 pin + revoke:     wrapper.ts observe.onChange / observe.onInput (runs BEFORE base handleInput), Mount.valid(),
                       Mount.checkMounted(), Mount.draft(), Mount.instance() (getLines()/getCursor() live on it)
  S5 actions + install: config.ts shortcut config, index.ts command/shortcut registration, README load routes,
                       package.json "pi" manifest
  S6 UI pieces:        surface.ts labels/state mapping + base.borderColor use, UiPort.setStatus key "voice-typing",
                       dispatcher trace("action") as the feedback hook — adapt pi-voice-stt's border tint
                       (src/ui/input-indicator.ts:120-123) and toast-on-cancel (src/index.ts:55) there
```

## Validation Loop

### Level 1: Syntax & Style (Immediate Feedback)

```bash
# Typecheck with the pinned compiler (TypeScript 7.0.2). erasableSyntaxOnly + verbatimModuleSyntax are the style gates.
timeout 150 integrations/pi/node_modules/.bin/tsc --noEmit -p integrations/pi && echo "L1 PASS"     # bash timeout 180
# Python syntax of the harness (no ruff/mypy is configured in pyproject — do not add one)
timeout 60 .venv/bin/python -m py_compile tests/pi_adapter_smoke.py tests/pi_adapter_smoke_support.py \
    tests/test_pi_adapter_smoke_support.py tests/test_pi_adapter_unit.py && echo "L1 PY PASS"
# Expected: zero errors. No formatter config exists for this repo — match the surrounding file style.
```

### Level 2: Unit Tests (Component Validation)

```bash
# TS unit tests (host-free modules) — both forms; the second is the documented fallback if unflagged stripping fails
timeout 120 node --test integrations/pi/test/                                              # bash timeout 150
timeout 120 node --experimental-strip-types --test integrations/pi/test/                  # only if the unflagged run errored
# Python: hermetic support tests + the node shim
timeout 200 .venv/bin/python -m pytest tests/test_pi_adapter_smoke_support.py tests/test_pi_adapter_unit.py -q   # bash 240
# Expected: all green. The daemon-side suites are NOT run: nothing under voice_typing/ changed (verify with
# `git status --short voice_typing/` printing nothing) — so the G1 baseline cannot have moved.
```

### Level 3: Integration Testing (System Validation)

```bash
# The real proof: both identified binaries, isolated PTYs, private XDG, mock peer. NEVER the live daemon.
timeout 420 .venv/bin/python tests/pi_adapter_smoke.py --bin all            # bash timeout 480
timeout 420 .venv/bin/python tests/pi_adapter_smoke.py --bin upstream       # when iterating on one runtime
timeout 420 .venv/bin/python tests/pi_adapter_smoke.py --bin bolt
# Expected: S0..S10 PASS on both; "SKIP" only for an absent binary; exit 0.
# After the run — nothing left behind:
pgrep -af 'vt-pi-smoke' || echo "no stray processes"            # must print the fallback
ls /tmp | grep -c '^vt-pi-smoke-' || true                        # must be 0
timeout 15 .venv/bin/voicectl status 2>/dev/null | head -3 || true   # informational ONLY: confirms the real daemon
#   state is untouched (do NOT start/stop it; a 124 here means "wedged", per AGENTS.md — not a test failure)
```

### Level 4: Creative & Domain-Specific Validation

```bash
# Negative matrix — each must FAIL the smoke (proves the oracles are real), then restore the code:
#   (1) make the factory call `previous` a second time            -> S8/S1 "base-created" count != expected
#   (2) drop the accessor interposition                            -> wrapper.test.ts "exactly once" fails
#   (3) swallow the click instead of returning {handled:true}      -> S3 draft caret moves / action missing
#   (4) point resolveSocketPath at /tmp when XDG_RUNTIME_DIR unset  -> config/socket unit test fails, S5 changes message
timeout 420 .venv/bin/python tests/pi_adapter_smoke.py --bin all    # after restoring: green again

# Privacy audit of everything this item writes (trace, status, notifications, peer log):
grep -nE 'hello draft' <(timeout 20 cat "$TRACE_FROM_LAST_RUN" 2>/dev/null) && echo "LEAK" || echo "no draft text in trace"
#   (run inside the smoke as an assertion instead: the trace must contain draftBytes only — S2 already checks it)

# Scope audit:
git status --short | grep -vE '^\?\? (integrations/pi/|tests/pi_adapter_smoke|tests/test_pi_adapter_)' ; git diff --name-only
# Expected: nothing outside integrations/pi/** and the three new test files; node_modules/ not listed (ignored).
timeout 60 git diff --stat -- voice_typing/ config.toml .pi/ README.md AGENTS.md     # Expected: empty
```

## Final Validation Checklist

### Technical Validation
- [ ] `tsc --noEmit` clean with `erasableSyntaxOnly`; `node --test` green; support pytest + shim green
- [ ] `tests/pi_adapter_smoke.py --bin all` → S0–S10 PASS on upstream Pi 1.7.0 and stock Pi-Bolt 1.3.2 (JIT off)
- [ ] Negative matrix (1)–(4) each fails, then green after restore
- [ ] No stray processes, sockets or scratch after the smoke; no file under `/tmp` unbounded
- [ ] `git diff --name-only` ⊆ allowed paths; `voice_typing/`, `config.toml`, `.pi/`, root README untouched

### Feature Validation
- [ ] (a)–(l) of Success Definition hold; evidence = smoke scenario ids named in README
- [ ] One base created in Pi's own factory call; same instance mounted; previous factory composed, never orphaned
- [ ] App-assigned `onSubmit`/`onChange` each fire exactly once; input passes through byte-identical
- [ ] Pointer `start`/`stop`/`cancel` act on a nonempty draft and leave it unchanged; non-control click dispatches nothing
- [ ] Connect → `status` → reply → close proven on both binaries; absent / silent / garbage peer each map to one named loss
- [ ] Non-TUI, missing API, replaced factory → one setup message, inactive
- [ ] `/reload` and quit are clean (one base per session, `shutdown` traced, exit 0)

### Code Quality Validation
- [ ] Only `index.ts` imports host packages; `src/*` is host-free and unit-tested
- [ ] No runtime dependencies; host packages only as dev/peer deps; `.ts` import extensions everywhere
- [ ] No default chord; reserved-chord and Kitty caveats documented
- [ ] Logs/traces carry ids, counts, lengths — never draft text

### Documentation & Deployment
- [ ] `integrations/pi/README.md`: compatibility + prerequisites (daemon vs adapter) + verified load routes + limits +
      blockers + mounted wrapper API, each statement backed by a scenario, test or cited line
- [ ] New env vars documented: `VOICE_TYPING_PI_CONFIG`, `VOICE_TYPING_PI_TRACE`
- [ ] Root `README.md` untouched (P1.M2.T4.S1); installer untouched (no daemon dependency)

## Anti-Patterns to Avoid

- ❌ Calling the captured previous factory outside Pi's own factory call (orphan editor — `pi_seam_proof.md:66-71`)
- ❌ Returning a *different* object than the base (a wrapper around it) so Pi rewires the wrapper, not the editor
- ❌ Assigning `onSubmit`/`onChange` inside the factory and expecting them to survive
- ❌ Guarding on `ctx.hasUI` (true in RPC, where editor factories are silent no-ops)
- ❌ `ctx.keybindings.register`, when-expressions, `setEditorComponent()` return value, `ctx.ui.alert` — none exist in 1.7.0
- ❌ `instanceof CustomEditor` across module boundaries — the app itself duck-types (`actionHandlers instanceof Map`)
- ❌ Wrapping the editor in `MouseRegion` for the control row (child-first delegation swallows the click)
- ❌ Mutating the array returned by the base `render()`
- ❌ A toggle, Enter-to-send, Esc-to-cancel, or any second action name; any key interception in this item
- ❌ Reaching for private `undo()`/`undoStack`, raw escape-sequence writes, or a JIT switch / local patch as a fallback
- ❌ Importing from `/home/dustin/src/pi-voice-stt` or from `.pi/extensions/`; copying its audio/provider/submit code
- ❌ Running the live daemon or `voicectl start|stop|toggle` for a test; connecting to the real control socket
- ❌ Running the smoke under default pytest collection, or without GNU `timeout` + `killpg` teardown
- ❌ Substituting another binary for a missing/unqualified one, or treating a version mismatch as a skip
- ❌ Guessing `/tmp` for the socket, logging draft text, or leaving an unbounded log in the RAM-backed `/tmp`
- ❌ Editing `voice_typing/`, `config.toml`, `tasks.json`, `PRD.md`, `AGENTS.md`, the lab files, or the root README

---

**Confidence Score: 7 / 10** — The mount sequence, API names, dispatch order, mouse model, loader rules, socket rule
and PTY launch recipe are all observed facts (including a live isolated-PTY probe of both binaries). The remaining
risk sits in four places the smoke is designed to expose early: the minimal screen model's correctness (mitigated by
its own unit tests and by dumping the grid on a miss), the exact top-border layout on Bolt (Task 0 prints it before
`surface.ts` is finalized), the `"type": "module"` / jiti interplay (Task 0 + S1), and the settings-route load (S10,
reported as a blocker rather than forced). Every one of them has a documented fail-closed path, so a wrong guess costs
a documented limit, not a wrong implementation.

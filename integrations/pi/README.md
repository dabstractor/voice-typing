# voice-typing — Pi integration (PRD §4.8.1 D)

Opt-in contextual dictation for [Pi](https://github.com/earendil-works/pi) via a **mounted
editor wrapper**. The wrapper, the editor-local invocation surface,
AND the native v1 editor-session client (P1.M2.T1) are all shipped here: a click on the
border `[start]` control starts a real daemon session seeded with the pre-caret draft, each
accepted final is spliced at the live caret with a per-final undo boundary, and every
anomaly revokes locally with one visible warning. Proven on stock upstream Pi and stock
Pi-Bolt; the Neovim adapter (`integrations/neovim`) speaks the same wire contract.

## Compatibility & prerequisites (VERIFIED FACTS ONLY)

Verified on this machine (**2026-11-28**, isolated-PTY smoke `tests/pi_wrapper_smoke.py`,
`PI_WRAPPER_SMOKE=1`, both binaries, **exit 0, every leg PASS** — re-run after retargeting
the INVOKE leg at the native v1 wire):

| Fact | Value |
|---|---|
| Upstream Pi | **1.7.0** (`@earendil-works/pi-coding-agent`) — mount (marker once) / preserved keys with **ZERO socket traffic** (startup, `/reload`, ordinary input: no connection opened, no frames sent) / **pointer `[start]` on a nonempty draft opens EXACTLY ONE native v1 connection whose `editor-start` carries the draft prefix as `context`, draft byte-identical** / the connection is **released at shutdown** (peer-close observed) and a `/reload` remount does NOT reconnect: **PASS** |
| Pi-Bolt | **1.7.0 (Pi-Bolt 1.4.0, linux-x64, JIT off)** — same matrix: **PASS** (no patch, no JIT switch, no terminal-key simulation). Version recorded from the binary 2026-11-28 (T10c) — the binary moved past the 1.3.2 candidate pin; stock ELF provenance re-verified |
| T10c qualification (2026-11-28, `tests/pi_t10c_pty.py`, `PI_T10C=1`) | **PASS on BOTH binaries — 8/8 scenarios each, no blockers**: nonempty-draft pointer Start/Stop/Cancel (draft byte-identical; context = pre-caret draft); exact text/caret + ONE undo per final (applied ACKs = byte-exact read-backs; undo peels exactly one §C-padded splice, incl. the shared Unicode pad vector `"wörld 😀"` — REAL-EDITOR UNDO QUALIFIED); Stop vs Cancel (`ended{stopped}` vs `ended{cancelled}`, no post-cancel write); edit-and-return sticky loss (`lost` + one target-loss warning; later finals never written); REMAPPED external-editor chord (`keybindings.json` → `ctrl+e`) revokes BEFORE the fake child launches (timestamp order); no-daemon Start fails closed with NOTHING typed (PATH-shim tripwire empty all run) |
| Unit suites (same day) | `npm run typecheck` clean; `npm test` 192 passed / 0 failed (2 env-gated/deferred skips) |
| Session journey (same day) | `validate.sh` Phase 5's embedded real-Pi + fake-v1-daemon journey passed on BOTH binaries: seeded `editor-start` from a mid-draft caret → `starting`/`listening` → two finals spliced in place → `applied` ACKs → stop → `ended` → one undo per final |
| Node | v24.22.0 (older nodes untested — Pi itself runs the extension via jiti, so the Node requirement is only for the repo's own unit tests) |
| Runtime deps | `node:` builtins only (`node:net` for the transport). No python-dbus / GPU / compositor / clipboard / display dependency in the editor path. |
| XDG | `$XDG_RUNTIME_DIR` must be set to resolve the control socket path (systemd user sessions set it). Missing dir → clear `RuntimeSeamError`, never a guessed `/tmp` path. |

**Limits (stated as such — do not assume more):**

- The **invocation surface**: the editor-local pointer control (click zones on the editor's
  top border — public `Editor.handleMouse` surface, no `MouseRegion` wrap needed since the
  wrapper IS the mounted editor) is **PTY-proven for the `[start]` route on BOTH binaries**:
  a left click on `[start]` with a nonempty draft sends the native v1 `editor-start`
  (context = the pre-caret draft) and leaves the draft byte-identical. The `[stop]`/`[cancel]`
  clicks share the same fixed-zone mechanism (`editor.ts` `VOICE_BORDER_ZONES`, unit-pinned)
  and are NOW PTY-asserted by T10c (`tests/pi_t10c_pty.py`, 2026-11-28: `[stop]`/`[cancel]`
  clicks drive `stop`/`cancel` frames → `ended{stopped}`/`ended{cancelled}` on BOTH
  binaries). What is STILL not proven: mouse-mode enablement across
  OTHER terminals/multiplexers (the smoke used tmux with default mouse off; the app's own
  mouse handling relayed our clicks; T10c ran raw PTYs under xterm-256color), and
  touch/trackpad gesture variance. Slash commands
  (`/voice-start` etc.) exist as a convenience route but are NOT the native surface: typing
  them into a NONEMPTY draft changes/submits the draft (editor_apis.md caveat) — the pointer
  control is the draft-safe route; a `registerShortcut` mapping (opt-in) is the next route.
- The **smoke's mock peer speaks the throwaway S1 schema** (it logs `peer-connect` /
  `peer-frame` / `peer-close` entries and pongs every line): the v1 client that the
  `[start]` click spins up is therefore revoked by the pong moments after the request —
  the smoke asserts the REQUEST wire (exactly one connection, draft untouched) and the
  release (peer-close), NOT a full session journey. The journey evidence lives in
  `validate.sh` Phase 5 (real Pi + a fake v1 daemon).
- Not yet proven: packaging/installer polish (the copy/symlink install below works but is
  manual). Anything outside the table above is unproven.

## Mounted wrapper API

### Shortcuts (opt-in, confirmed dispatch) (P1.M3.T3.S2; BUG-005)

By default the extension registers **zero** shortcuts — no key claims, no env
var, no daemon setting (adding one by default would collide with other
extensions' keys). To bind Stop/Cancel to keys, write a tiny wrapper extension
that imports the NAMED factory and passes mappings:

```ts
// ~/.pi/agent/extensions/my-voice-keys.ts
import { createVoiceTypingExtension } from "<path-to-voice-typing>/integrations/pi/index.ts";
export default function (pi) {
	createVoiceTypingExtension(pi, {
		mappings: [
			{ action: "stop", shortcut: "ctrl+alt+s", description: "stop dictation (drain)" },
			{ action: "cancel", shortcut: "alt+c", description: "cancel dictation" },
		],
	});
}
```

How a registered key behaves while dictation is live (the confirmed-dispatch
contract):

- Pi dispatches extension shortcuts INSIDE the editor's input handling
  (1.7.0: the public `onExtensionShortcut` seam is checked first; the handler
  runs synchronously). A key that exactly matches one of YOUR registered
  stop/cancel chords opens a one-turn confirmation window around the host
  dispatch. If OUR registered handler actually ran in that window, the key is
  NOT treated as user input: Stop drains (the in-flight final is spliced and
  ACKed — same as the border control), Cancel discards the pending utterance.
- If Pi gives the chord to ANOTHER extension (collision resolution), a
  restricted built-in conflict swallows it, or anything consumes it without
  calling our handler — the chord stays ORDINARY INPUT and the session is lost
  exactly as before (`user_input` target-loss, fail shut). Configured keys are
  never proof of ownership; the synchronous dispatch is the only proof.
- A "shortcut" whose handler also edits or submits the draft still revokes
  through the normal edit/submit observers.
- Start shortcuts are idle-only by design (there is no live target to protect
  while idle); a Start chord pressed mid-session revokes as ordinary input.
- Registered keys are matched with pi-tui's own chord normalization against
  the canonical key ids produced by the validated parser (case-insensitive,
  modifier-ordered, e.g. `Ctrl+Alt+S` → `ctrl+alt+s`); keys without a
  modifier are rejected at registration (they would swallow normal typing).

### Typed slash commands (empty prompt, live session) (P1.M3.T3.S3; BUG-005)

While a dictation session is LIVE and the prompt is GENUINELY EMPTY (no text,
cursor at 0,0, no autocomplete, no selection), typing one of the eligible
tokens — `/voice-stop`, `/voice-cancel`, or a registered alias command name
(`mappings: [{ action: "stop", command: "vs" }]`) — is STAGED by the mounted
editor, OFF the pinned draft: the characters never reach the draft, the guard,
or any observer. The staged token is shown right-aligned in the top border
(`/voice-st▏`). Pressing Enter while the buffer EXACTLY equals a token runs
the SAME adapter action as the border control (Stop drains: the in-flight
final is spliced and ACKed on the same client; Cancel discards the pending
utterance — no edit, no ACK). The two built-in tokens are ON by default; no
config, no env var, no daemon setting. Aliases ride the opt-in `mappings`
option above (command names, never shadowing a built-in).

Everything else keeps today's fail-closed behavior:

- a strict prefix (`/voice-s` + Enter) or 2 s of typing idle REPLAYS the held
  keys, in order, through the ordinary observe-before-delegate path on the
  SAME mount — the session is lost exactly as before (`user_input`, recovery
  hint) and the typed characters land in the draft as ordinary text;
- paste, movement keys, Ctrl chords, other slash commands (`/help`), and any
  key with a NONEMPTY draft are never staged — with text in the draft use the
  `[stop]`/`[cancel]` border controls or a registered shortcut (both
  draft-safe, S2);
- `/voice-start` is NEVER staged: from idle it stays Pi's own native command,
  and during a live session it is ordinary input (loss);
- a replaced/unmounted editor during staging DROPS the held keys — nothing is
  ever replayed into a replacement or a new session (the draft stays empty);
- replay never recounts keystrokes, and the idle timer NEVER confirms — it
  only replays (or drops on a gone mount).

This route only intercepts printable `/`-prefixed input that would otherwise
be a guaranteed `user_input` loss, so it cannot collide with host keybindings.

### State indicator (P1.M2.T1.S6)

While dictation is active the prompt's top border is tinted and carries a
right-aligned state label (render-only decoration — no keys are consumed, the
draft is never read or written by the indicator; the mechanics are Adapted from
pi-voice-stt — see Attribution):

| Session event | Border | Label |
|---|---|---|
| Start sent | accent tint | `•  Starting…` spinner (120 ms/frame) |
| daemon `listening` | red tint | `● Listening` / `○ Listening` blink (480 ms) |
| Stop sent / daemon `finishing` | orange tint | `•  Finishing` spinner |
| Cancel sent | cleared immediately (before the cancel frame is written) | none |
| ended / target lost / rejected | cleared | none |
| session shutdown | cleared, timer disposed | none |

Cancel acknowledges with ONE transcript-free info line (or one info line when
nothing is running — never an error); end/loss notices warn exactly when the
user must act (target lost, disconnect, timeout, delivery/load failure,
shutdown) and stay info for clean endings. Recognition text never appears in
any notice.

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
- **Lifecycle**: the ONE production resource — the native v1 client — is created in
  `session_start` and dials LAZILY on the first eligible Start (never at startup:
  startup, `/reload` waves and ordinary input produce ZERO socket traffic — BUG-008);
  `session_shutdown` releases it idempotently. `/reload` re-runs the wave; ownership
  state is module-level.
- **Actions**: `voice-start` / `voice-stop` / `voice-cancel` via `pi.registerCommand` AND the
  editor-local border control (fixed columns, see `editor.ts` `VOICE_BORDER_ZONES`) — all
  wired to the real native session over the transport (see the client section below).
- **Runtime doubles** (`runtime.ts`, TEST-ONLY): `EditorRuntime`
  (`connect/send/onEvent/close`), `MockRuntime` (in-memory, unit tests), and
  `SocketPeerRuntime` (smoke-only real transport) — NONE of them is used by the
  production entry path (BUG-008 removed the S1 telemetry seam). The production exports
  are the canonical `xdgControlSocketPath()` (`$XDG_RUNTIME_DIR/voice-typing/control.sock`)
  and `RuntimeSeamError`, consumed by `session.ts`'s lazy native dial.

## Install

Three ways to run this extension, from the least to the most permanent. The
`package.json` next to `index.ts` pins the candidate minimums as
`peerDependencies` (`@earendil-works/pi-coding-agent` 1.7.0, `@earendil-works/pi-tui`
1.7.0) — pi's jiti resolves them from the running app, so no build step and no
`npm install` are needed.

1. **Try without installing** (from the repo root):

   ```bash
   timeout 300 pi -e integrations/pi/index.ts        # or: pi-bolt -e ...
   ```

   This is the DEFAULT extension: it registers **zero** shortcuts and **zero**
   commands-by-default-policy beyond the three `voice-*` commands S2 wired
   (those exist on the extension itself; no host keybindings are claimed).
2. **Install (independent of this checkout's location):**

   ```bash
   integrations/pi/install.sh                # symlink into ~/.pi/agent/extensions/
   integrations/pi/install.sh --dry-run      # print the plan, write nothing
   integrations/pi/install.sh --copy         # frozen snapshot instead of a symlink
   integrations/pi/install.sh --project /path/to/project   # project-local (trust-gated by pi)
   PI_EXTENSIONS_DIR=/custom/extdir integrations/pi/install.sh
   PI_AGENT_DIR=/custom/agentdir integrations/pi/install.sh
   ```

   The target resolves as `--dest` > `$PI_EXTENSIONS_DIR` > `--project` →
   `<dir>/.pi/extensions` > `${PI_AGENT_DIR:-$HOME/.pi/agent}/extensions` (the
   documented global form `<dir>/index.ts`). The entry is always named
   `voice-typing-pi-integration`; an existing foreign directory at that path is
   refused untouched (exit 3). Re-running is idempotent (replaces only our own
   entry). `/reload` hot-applies symlinked edits. No daemon installer
   dependency, no fixed paths, no compositor/display/tmux/systemd requirement.
3. **Uninstall:**

   ```bash
   integrations/pi/uninstall.sh              # same target resolution as install.sh
   integrations/pi/uninstall.sh --dest /custom/extdir
   integrations/pi/uninstall.sh --dry-run
   ```

   Removes ONLY the entry named `voice-typing-pi-integration`; exits 0 when it
   is already absent; refuses (exit 3) to remove a foreign directory. Reload pi
   afterwards.

## Actions (the non-shortcut route)

Dictation is invoked through **editor-local callables** — exposed on the
extension (`voiceActions()` from `integrations/pi/index.ts`) and reflected in
the always-visible status widget:

- `start(source)` — pins the live editor (S3), snapshots its pre-caret context,
  and starts a native session. **Never mutates or submits the draft**: the first
  thing that touches the draft is S4's verified splice, which lands as one
  undoable edit. Works from a NONEMPTY draft.
- `stop()` — graceful: the indicator shows `Finishing`, at most the in-flight
  final lands, then the session ends. The editor stays the delivery sink until
  `ended` (never revoked early).
- `cancel()` — discards the pending utterance: the pinned target is invalidated
  LOCALLY FIRST (sticky — queued callbacks and in-flight splices abort), then
  the cancel frame is written. Completed edits stay.

State → widget text (registered once per session, cleared on shutdown):

| state | widget line |
| --- | --- |
| idle | `○ voice-typing: Start · Stop · Cancel` |
| starting | `● Starting…` |
| listening | `● Listening` |
| finishing | `● Finishing` |
| ended | (widget cleared) |

**The typed-slash-command caveat** (architecture/editor_apis.md, verbatim
spirit): a slash command typed into the pinned draft changes/submits it, so
`/voice-stop` alone is not proof of an actionable native Stop, and a slash-only
Start cannot use a nonempty draft. The widget/callables above are the primary
route; typed commands are a convenience for the EMPTY-prompt case (S2's command
descriptions say the same).

## Optional user-owned mappings

NOTHING is registered by default — no shortcuts, no default chords, no env
opt-outs (PRD §4.10). To map keys or extra commands, write YOUR OWN tiny wrapper
extension and pass `mappings` to the named factory:

```ts
// ~/.pi/agent/extensions/my-voice-keys/index.ts
import { createVoiceTypingExtension } from "voice-typing-pi-integration/index.ts";
export default function (pi) {
	createVoiceTypingExtension(pi, {
		mappings: [
			{ action: "stop", shortcut: "ctrl+alt+v", command: "dictate-stop" },
			{ action: "cancel", shortcut: "ctrl+alt+x" },
		],
	});
}
```

Exactly the mappings you list are registered — each handler routes through the
same callables (start mappings dispatch only from idle; stop/cancel chords pass
the confirming-dispatch check, so a host that does not run our handler
synchronously fails SHUT and the chord stays ordinary input). Keybinds are
validated against pi 1.7.0's documented KeyId grammar (at least one modifier).

## Privacy

- The start seed is the editor's pre-caret context snapshot (≤4 KiB, S3) — read
  once per Start, held only in daemon memory for the session, never written to
  disk.
- No transcript, seed, or raw frame text ever appears in the widget, the
  indicator, the action results, or the hints: widget lines and hints carry
  FIXED strings plus, at most, a reason code and the session id.
- Recovery (`voicectl recover <id>`) reads daemon memory for THAT session id and
  is only ever suggested as text for the user to run — never executed here, and
  the hint wording stays conditional (this adapter cannot know what the daemon
  retained).
- Nothing persists after shutdown: no drafts, no state files, no logs beyond
  pi's own console.

## Warnings & recovery

When a session ends abnormally, the widget clears and exactly ONE actionable
notice appears (the session layer's loss/end wording — sanitized the same way:
fixed reason code + session id, conditional recovery). The shared template this
package's surfaces use (`actions.ts:recoveryHint`):

```
Dictation stopped: <reason>. Start again here. Unconfirmed text: `voicectl recover <id>`
```

- "Possibly applied" means: an edit was SENT for verification but its ACK did
  not land before the loss — it may or may not be visible in the editor; check
  before re-running recovery output. Verified inserts STAY in the editor (no
  compensating rewrite is ever attempted).
- There is NO automatic restart, retry, or handoff. After any loss, dictation
  resumes only when YOU invoke Start again (fresh session, fresh id; a terminal
  session is never resumed).
- The daemon's authoritative `ended` frame decides the terminal wording, per
  reason: shutdown ends NEVER print a `voicectl recover` command (even against
  an older daemon sending `recoverable: true` — the recovery store is wiped at
  exit) and never claim the words were unapplied (they may be in the editor);
  `target_lost` explains that dictation stopped (draft/caret changed) and to
  start again; for every other reason the ID hint follows ONLY the daemon's
  `recoverable` flag — never a local offer count.
- The daemon busy? Start reports a fixed `busy` reason and stops — nothing is
  queued; retry when the other session is stopped.

## Prerequisites

Separate concerns — the adapter and the daemon install independently (PRD D:
"independently installable with no daemon installer dependency"):

- **Daemon** (voice-typing itself): Python + uv, CUDA or CPU ASR stack per the
  repo README; runs the owner-only control socket at
  `$XDG_RUNTIME_DIR/voice-typing/control.sock` (missing runtime dir ⇒ a clear
  setup error — never a fallback path).
- **Pi adapter** (this directory): a pi build exposing the 1.7.0 extension API
  surface this package uses (`session_start/session_shutdown`, `ctx.ui.notify`,
  `ctx.ui.setWidget`, `ctx.ui.get/setEditorComponent`, `pi.registerCommand`,
  `pi.registerShortcut`). Node ships the test runner; no other runtime deps.

## Versions (candidate ≠ verified)

Candidate minimums (NOT verified claims): pi **1.7.0**, pi-bolt **1.7.0**
(Pi-Bolt **1.3.2**). Verified status is recorded by P1.M2.T3.S2 (T10c) — until
then these pins are what the peerDependencies declare and what the hermetic
tests type-check against, nothing more.

## Attribution

The UI pieces this integration adapts come from
[pi-voice-stt](https://github.com/cgarrot/pi-voice-stt) (MIT) — see
`THIRD_PARTY_NOTICES.md` for the license text, the adapted-pieces table, and
the statement that the reference checkout is NOT required at install or at
runtime. The cancel wording/levels and the shortcut/command registration
patterns are the two adaptations landed so far (P1.M2.T1.S6); S6 owns any
further adaptation and keeps that table current.

## Development

```bash
cd integrations/pi
npm install        # dev types only (@types/node, typescript); peers resolve via symlinks
npm run typecheck  # tsc --noEmit
npm test           # hermetic unit tests (node --test; mocked ExtensionAPI/ui + counting peer)
# Two-binary isolated-PTY smoke (env-gated): zero socket traffic on startup/reload/ordinary
# input; EXACTLY ONE native connection on the [start] click (v1 editor-start wire, draft
# untouched); released at shutdown, remount does not reconnect (BLOCKED invoke still exits 0).
timeout 240 env PI_WRAPPER_SMOKE=1 .venv/bin/python tests/pi_wrapper_smoke.py --bin pi
timeout 240 env PI_WRAPPER_SMOKE=1 .venv/bin/python tests/pi_wrapper_smoke.py --bin pi-bolt
```

> The production-stack journey (`node test/journey-driver.ts`, driven by
> `tests/test_native_editor_journeys.py`) is documented under [Tests](#tests) — it is
> the only Pi suite that talks to the real daemon.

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

# Native session client (P1.M2.T1.S2)

The Pi extension speaks the daemon's **native v1 editor protocol** (PRD §4.8.1 B — the
same wire contract implemented by `voice_typing/editor_protocol.py` and pinned by the
shared oracle `tests/fixtures/editor_v1.json`, which the TS test suite replays case by
case). The client is the editor side of one session: it reserves the daemon's dictation,
keeps the lease alive, surfaces each accepted final as an OFFER (verified + applied by
P1.M2.T1.S4), and — on ANY anomaly — revokes locally first and ends with a visible loss.

## Modules

| Module | Role |
|---|---|
| `protocol.ts` | Pure v1 protocol: constants, closed-schema `validateRequest`/`validateEvent`, `encodeLine` (≤ 32 KiB incl. newline), code-point-safe `truncateUtf8`, **bytes-only** `FrameSplitter` (32 KiB raw-byte cap, resync-through-newline, `eof` terminal; NEVER decodes — `frame.invalid-utf8` must pass through verbatim). No I/O. |
| `net-transport.ts` | `connectNativeSocket(path)` → a `SocketLike` over `node:net.createConnection` (bytes passthrough; bounded 2 s writes; `onClose` exactly once). |
| `native-client.ts` | `NativeSessionClient` — the fail-closed state machine (injectable transport + clock) with the loss/offer callbacks. |
| `session.ts` | `wireVoiceActions`/`runVoiceAction`/`ensureVoiceClient` — drives the client from the `voice-start`/`voice-stop`/`voice-cancel` surface; renders the visible warnings. |

## Wire contract (v1)

One newline-framed JSON line per message, each ≤ 32 KiB UTF-8 **including the newline**.

- **First frame** (client→daemon): `{"cmd":"editor-start","version":1,"id":"<UUIDv4>","context":"…"}` —
  the id is generated BEFORE connecting (a retained/active id ⇒ `duplicate_id`); context is
  clamped to 4 KiB UTF-8, code-point aligned. Optionally `,"vocabulary_profile":"<name>"` —
  present ONLY when the extension option is set (default frames are byte-identical to before
  §4.11; P1.M4.T5.S2).
- **Daemon→editor events**: `starting` → `listening` (with `context_seeded`[/`context_reason`]) →
  `final {seq,text}` (ONE outstanding at a time, text ≤ 4 KiB) → `pong` → `finishing` →
  `ended {reason,recoverable}` (LAST; the daemon then EOFs).
- **Editor→daemon after start**: `applied {seq}` (the ACK — see below), `ping` (lease),
  `stop`/`cancel`/`lost`.
- **The stop-family law** (§4.8.1; BUG-002): `stop` drains, retaining the editor as sink —
  the outstanding offer keeps its ACK window, valid next-seq drain offers (incl. daemon-initiated
  `finishing`) are still offered and ACKed exactly once, then `ended{stopped}` arrives promptly;
  no recovery warning. `cancel`/`lost` invalidate local delivery BEFORE the wire — also while
  finishing (after a Stop) — write at most ONE terminal frame, and never reopen delivery. A
  stop-family command is never the first physical frame: one racing the `editor-start` write is
  parked and applied in order after it.
- A rejection of the start arrives as `{"ok":false,"error":…}`: `busy`/`duplicate_id` are
  reported as-is; an OLD daemon's `unknown command: …` is surfaced as `unsupported` — a
  setup error, never retried.

## Timers (all enforced; all proven by the fake-clock suite)

| Timer | Bound | On expiry |
|---|---|---|
| Ping interval | every 2 s while reserved (incl. load + drain) | — |
| Lease | 6 s without a valid pong | loss |
| Start cap | 30 s without `listening` | loss |
| ACK deadline | 5 s from the offer write (the verified-edit hook) | loss |
| Write cap | 2 s per whole line | loss (write ambiguity) |

## The failure law — **no automatic fallback**

The client **fails closed**: a malformed/unexpected frame, wrong seq, a final outside
Listening/Finishing, invalid UTF-8, duplicate final, lease/ACK/start timeout, EOF, or a
stalled write each **revokes locally first** (timers cleared, delivery disabled, transport
closed — synchronously) and produces exactly ONE visible warning:

> `voice-typing: dictation stopped (<reason>).` — then exactly one STATUS sentence and
> one CONDITIONAL recovery hint, keyed to the lost session's id `<id>`:
>
> - Nothing inserted here (a loss before `listening` adds `The session never reached
>   listening.`):
>   `Nothing was inserted into this editor by this session.` · `If the daemon kept any
>   words for this session, \`voicectl recover <id>\` prints them.`
> - Verified insert(s) — the text STAYS (no undo, no compensating rewrite):
>   `The <n> passage(s) already inserted into this editor stay there.` · `If the daemon
>   still holds unconfirmed words for this session, \`voicectl recover <id>\` prints
>   them — they may include a passage already in the editor, so check before using them.`
> - A stalled `applied` write (`write:*`):
>   `The daemon may not have received the confirmation of the last passage:
>   \`voicectl recover <id>\` may list it again — check before using it.`
>
> A `connect:` failure keeps its own setup line (the daemon never saw that session — no
> id, no hint). The daemon-authoritative `ended {recoverable}` notice is a distinct,
> unchanged path.
>
> A stale/older daemon's `recoverable: true` on an `ended {reason: "shutdown"}` frame is
> IGNORED: shutdown never advertises recovery and never claims the words were unapplied.

The notice states only what THIS adapter established (listening reached, verified
inserts, uncertain edits). It never claims what the daemon retained, and once a passage
may be in the editor it never asserts the draft is untouched — every retention/apply
clause is phrased as a condition the user can check, and the hint is TEXT the user runs
(the adapter never issues a recovery request).

There is **no reconnect, no replay, no retry, no backoff, and no typing/clipboard
fallback** — an expired deadline is loss, never permission to send text anywhere else
(PRD §4.8.1 B/C). `ack(seq)` is callable ONLY for the outstanding offer and ONLY by the
verifier (P1.M2.T1.S4, after a verified native edit); the client never auto-ACKs and
never resends.

## Prerequisites

- The daemon with the native v1 route (the P1.M1 build) listening at
  `$XDG_RUNTIME_DIR/voice-typing/control.sock` (owner-only); a missing/empty
  `XDG_RUNTIME_DIR` is a clear setup error — no guessed path.
- Node ≥ 24 (tested on v24.22.0); **Node built-ins only** (`node:net`, `node:crypto`) —
  the modules are plain TS interpreted by stock Pi/Pi-Bolt via jiti, no build step, no
  runtime npm dependencies.
- No new environment variables; nothing is claimed beyond what the hermetic suites prove.

## Tests

```bash
cd integrations/pi
timeout 180 npm test            # shared vectors + client laws + wrapper (BUG-008 contract: zero idle traffic, ONE native connection on Start) + runtime-double units + S3 target/guard + S4 splice + S6 UI (indicator/mappings/tripwire) + S5 actions/widget/opt-in seam
timeout 120 npx tsc --noEmit -p .   # the type gate
timeout 120 bash test/install_smoke.sh   # the install/uninstall matrix (tmp HOME; no fixed paths)
```

### Production-net-client journey (P1.M3.T1.S3 — real `session.ts` + `node:net`, production daemon)

The `npm test` suites above are **fake-peer** suites: `FakeTransport` + `FakeClock` behind
`setVoiceIoForTest`. The real-TUI Pi/Pi-Bolt PTY suites (`tests/pi_t10c_pty.py` with its
scripted peer `tests/pi_t10c_fake_daemon.mjs`, and `tests/pi_wrapper_smoke.py`) qualify the
editor binaries. The case below is a third class — **opt-in locally**:

```sh
VT_PI_NET=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k pi_net_client
```

- **Real:** `runVoiceAction` and the session callbacks (`session.ts`), `NativeSessionClient`,
  the `node:net` transport (`connectNativeSocket`), the `TargetGuard`, `applySplice`, real
  timers (ping/pong, 5 s ACK deadline), the canonical `$XDG_RUNTIME_DIR/voice-typing/control.sock`
  resolved by `xdgControlSocketPath()`, the **production** `VoiceTypingDaemon` + `ControlServer`
  (`tests/native_editor_harness.py`), and the real tokenizer for one over-budget seed prime.
  Driver: `test/journey-driver.ts` (Node **24.22.0**, type stripping; not in `npm test`).
- **Controlled:** the editor object (a `MockEditor` subclass behind the `SpliceEditor` surface
  and the guard's observation hooks — not Pi's editor component), the notification sink,
  ASR/audio/desktop/typing (the fixture's fakes and tripwires). `setVoiceIoForTest` is never
  called; `index.ts`/`editor.ts` are never imported.
- **Proves:** seeded Start → `listening — context seeded`; a byte-exact Unicode final spliced
  at the caret with a verified ACK on the wire; **Stop** with an utterance in flight delivers
  the drained final and ends `stopped`; **Cancel** discards it (`editor-recover` → `not_found`);
  a user-style draft mutation observed by the **real guard** ends `target_lost` with ONE
  warning naming `voicectl recover <id>`, nothing inserted, and `editor-recover` returning the
  exact drain words — with zero generic typing/desktop calls.
- **Skips** (never fails) when `VT_PI_NET` is unset or `node` is absent; CI makes it mandatory
  and asserts the Node pin. Bounds: JSON-lines IPC with 64 KiB line cap and bounded queues,
  10 s per request, 60 s journey deadline and driver watchdog → SIGKILL of the process group,
  teardown on every path.
- **Limits:** finals arrive through the fixture's production `on_final` relay (no microphone);
  this qualifies the Pi **client** against the daemon — it does **not** replace `npm test`,
  the Pi/Pi-Bolt TUI PTY suites, or the EOF/protocol-fault/shutdown coverage in
  `tests/test_native_socket.py`.

## Target pinning, context opt-out and target-loss triggers (P1.M2.T1.S3)

At an explicit Start the pinned-target guard snapshots the ACTUAL editor in one
synchronous turn — identity (reference), revision, caret, supported mode — and
derives the §4.8.1 A context seed: the newest ≤ 4 KiB pre-caret UTF-8 suffix
across lines (`getLines()` joined with `\n` plus the caret line's `[0, col)`
slice, truncated on a code-point boundary by `protocol.truncateUtf8`). That
4 KiB cap is the ADAPTER/IPC input bound only: the daemon additionally trims
the seed to the MODEL's prompt token budget (runtime-derived from the loaded
faster-whisper — `max_length // 2 - 1`, i.e. 223 tokens at `max_length` 448),
keeping the newest suffix — a long seed is trimmed, never rejected.

- **Eligibility (fail closed, refuse visibly, never fall back).** A Start is
  refused with ONE concise reason — paste-marker segment pending, active
  selection, unsupported mode (only Pi's prompt editor is supported), missing
  `getLines`/`getCursor` on the actual instance, or an unmounted/replaced slot —
  and NOTHING is written to the socket. `getExpandedText()` is used only as a
  paste-marker eligibility signal, never as an offset space.
- **Context opt-out.** `send_context:false` (per the §4.8.1 A option) still pins
  the target but seeds `""`; whitespace-only drafts seed `""` too (the daemon
  reports `context_seeded:false`). The seed is never logged and never includes
  selection, after-caret text, history, or terminal output; nothing is mutated
  to gather it.
- **Vocabulary profile (`vocabularyProfile` / `vocabulary_profile`, P1.M4.T5.S2).**
  A profile name from `voicectl vocab list`, `default`, or `off` — the same semantics
  as `voicectl start --vocab`; it BEATS the saved `voicectl vocab use` selection for
  this extension's sessions, while an explicit `--vocab` still wins. (`--vocab`
  applies to generic starts only — native editor sessions take this field
  instead; the CLI flag is not accepted on them.) Sent on
  `editor-start` ONLY when set (an unconfigured session's first frame stays
  byte-identical). The value is TRIMMED before it rides the frame (`" linux "` sends
  `linux`); mis-typed (non-string, empty, or whitespace-only after trim) ⇒ ONE warning,
  ignored — dictation keeps working. Vocabulary selection NEVER changes delivery routing;
  the session's status surface shows the REQUESTED profile (the daemon's active one is in
  `voicectl status`). DAEMON-VERSION NOTE: an unknown profile name — or a daemon older
  than P1.M4.T3 — refuses the start with `invalid_request` (shown as a session loss;
  never retried without the field); update the daemon or unset the option.
- **Target-loss triggers (revoke BEFORE delegation/mutation, sticky).** Every
  one of these marks the checkpoint invalid FIRST (`client.lost()` — local
  delivery dead synchronously), then the user's input/action proceeds byte-
  unchanged: a user key, the external-editor chord (`app.editor.external` as
  resolved by the KEYBINDINGS matcher — remaps included — intercepted before
  the base/matcher dispatch), any external edit (including edit-and-return
  where text+caret end at the pinned state), a caret move (keyboard or a
  caret-positioning mouse fall-through), a paste marker appearing, submit,
  a selection or mode change, slot replacement (`Mount.valid()` false),
  `session_shutdown`, and client end/loss. Only the own-mutation bracket
  (S4's verified splice) is exempt; only a re-pin after a verified edit
  advances the checkpoint, once. Revocation never un-revokes — a new explicit
  Start builds a fresh guard; on a guard that lost its target, `pin()` refuses.
  ONE key exception (P1.M3.T3.S2): a key whose chord exactly matches an
  adapter-REGISTERED stop/cancel shortcut is not ordinary input once the host
  actually dispatches our handler (the confirmed-dispatch contract above);
  a chord Pi resolves to another extension, a restricted built-in, or anything
  consumed without dispatch keeps the ordinary-input loss — collisions fail
  shut, never silently no-op and never double-fire. ONE further exception
  (P1.M3.T3.S3): typing `/` in a GENUINELY EMPTY prompt while a session is
  live opens bounded command staging (see "Typed slash commands" above) — the
  staged characters never reach the draft, and Enter on an exact token routes
  the action without any observer seeing the keys; every deviation (prefix
  break, non-printable key, timeout, lost liveness) replays the held keys
  through the ordinary loss path on the SAME mount. With a nonempty draft,
  use the `[stop]`/`[cancel]` border controls or a registered shortcut (both
  draft-safe).

Modules: `src/target.ts` (checkpoint contract, `pinTarget`, `readContextSeed`,
`isCheckpointLive`, pure `eligibilityOf`), `src/guard.ts` (`TargetGuard`:
pin/revoke/assertLive + own-mutation bracket). S1's factory/mount composition
is untouched; S2's client is untouched (only session.ts's Start path and
loss/shutdown callbacks were wired to the guard).

## Splice verification — one undoable final (P1.M2.T1.S4)

A `final` offer is spliced and verified in ONE synchronous UI turn
(`src/splice.ts:applySplice`): re-check the pinned checkpoint, compute the §C
padding from the adjacent Unicode scalars (the code-point mirror of the Python
`splice_padding` oracle — the shared `tests/fixtures/editor_v1.json` pad
vectors are the oracle), make EXACTLY ONE `insertTextAtCursor` call, verify
the ENTIRE resulting text and caret by read-back, advance the checkpoint
ONCE, refresh rendering, and only then `ack(seq)` — ack is LAST and exactly
once.

- **Undo.** One insert = one undo snapshot: the final appears as a single
  undo step, the user's words around it are untouched, and `undo()` restores
  the exact pre-splice text and caret. Whole-buffer setters, simulated paste
  and caret re-placement are forbidden on this path (the test fixture makes
  them throw). Real-editor Undo QUALIFIED by T10c (P1.M2.T3.S2, 2026-11-28: one undo per
  final on BOTH binaries, incl. the shared Unicode pad vector; each splice peels as exactly
  one undo step, verified via the next session's context length against the shared
  `splice_padding` oracle); the
  unit fixture models pi-tui's semantics by contract, not by source.
- **Refusals before mutation.** Payloads the primitive cannot insert
  byte-exactly are refused with ZERO editor calls and the offer is
  `lost()`ed — never acked, never "cleaned up" adapter-side: C0/C1 controls
  (incl. CR, LF, TAB), U+2028/2029, lone surrogates, or a caret that no
  longer addresses an existing line/col.
- **Uncertainty revokes.** Any mismatch between the read-back and the exact
  prediction (text, UTF-16 caret, or the neighbours on the caret line), a
  thrown insert, a failed re-pin, or an `ack()` refusal ⇒ ONE concise
  warning + revoke — NO retry, NO undo, NO compensating rewrite. A thrown
  mutation whose read-back EXACTLY matches is `applied` (the read-back alone
  decides). Comparisons are code-point exact; never NFC/NFD-folded.
- **No replay.** `ack(seq)` is called exactly once, only for the outstanding
  seq, only after a verified edit; a false ack warns and revokes
  (`client_lost`) — the daemon MAY retain the unconfirmed recognition; the
  operator can check with `voicectl recover <id>`, which prints whatever the
  daemon still lists as unconfirmed (it never types).
- **Outcome contract** (`SpliceOutcome`): `applied` (verified + acked, with
  the final UTF-16 caret) · `zero_diff` (empty text: acked, no mutation) ·
  `refused` (`not_insertable` | `caret_out_of_range` | `re_pin_failed`) ·
  `uncertain` (revoked, no ack) · `revoked` (checkpoint not live at offer
  time). The S3 revocation vocabulary gained the three splice reasons
  (`not_insertable`, `caret_out_of_range`, `uncertain`) additively; no S3
  behavior changed.

Modules: `src/splice.ts` (`splicePadding`, `isInsertableExactly`,
`utf16Len`, `planSplice`, `applySplice`), `test/mock-editor.ts` (the editor
fixture: UTF-16 cols, one undo snapshot per programmatic op, call counters,
whole-buffer setter throws), `test/splice.test.ts` (the full contract
matrix). session.ts's `onOffer` routes through `applySplice` with the live
guard, the bound client ack, `ctx.ui.notify` warnings and the mounted
editor's `tui.requestRender()`; Start/Stop/cancel paths are untouched.

## Attribution (P1.M2.T1.S6)

The prompt-border indicator, the validated shortcut/command mapping pattern and
the cancel-feedback shape are adapted from the MIT-licensed reference
[pi-voice-stt](https://github.com/cgarrot/pi-voice-stt) (commit `1e134b9`,
v0.11.0). The full notice, the borrowed-vs-adapted-vs-not-adopted table and the
deliberate do-not-adopt list live in
[THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md); every adapted source file
carries the header notice. The reference checkout is a development reference
only — it is not required at install or runtime, and no code path reads it.

Borrowed nearly verbatim: the border-tint state colors (accent/red/orange), the
4-frame spinner, the blinking listening dot, the 120 ms animation tick, the
registerShortcut/registerCommand shapes, and the cancel-then-confirm feedback
pattern. Adapted: our three PRD states, the render-only decorator seam on the
existing border row (the reference re-renders the whole first line), validated
keybinds against pi 1.7.0's documented grammar, strictly opt-in registration
(nothing registered by default), and the transcript-free wording law.
Deliberately not adopted: audio capture, transcription providers, Enter-to-send
/ Escape-to-cancel key interception, live-partial rendering, i18n/profiles, and
any timer-driven insertion.

S5 may adopt `src/ui/mappings.ts` `registerMappings` for its opt-in mapping
seam (validated `{action, shortcut?, command?, description?}` descriptors; the
slash-command hazard is baked into every command description). The mapping
validator accepts exactly pi 1.7.0's documented key syntax (see
pi-voice-stt's `src/utils/keybind.ts` for the reference this replaces, and
`docs/keybindings.md` for the grammar).


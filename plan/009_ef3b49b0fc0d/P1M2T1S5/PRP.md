# PRP — P1.M2.T1.S5: Expose editor-local Pi actions and opt-in installation

## Goal

**Feature Goal**: Make the Pi integration **invocable and installable**. Ship three editor-local
callables — `start` / `stop` / `cancel` — that act on the **actual mounted editor** through the
existing `invokeAction` → S3 pin → S4 splice path, **without requiring a draft rewrite or a
shortcut** (a typed slash command mutates/submits the pinned draft, so it is never the primary
route). Surface Starting / Listening / Finishing plus **actionable sanitized loss/recovery hints**
through a non-blocking status widget (the indicator/shortcut/cancel-feedback *visual* pieces are
S6's adaptation of pi-voice-stt; S5 ships the state→text contract and feedback plumbing they
attach to). Shortcut/command mappings are **opt-in and user-owned** — nothing is registered by
default. Package it for **independent install/uninstall** with no fixed paths, compositor, tmux or
systemd; plumb **license notices** for the S6-copied reference code; require **no pi-voice-stt
checkout, import or path** at install or runtime. Mocked client/harness actions only; no shell
injection surfaces; no persistent drafts.

**Deliverable** (3 new, 3 edited — all under `integrations/pi/`):
1. `integrations/pi/actions.ts` — NEW: `createActions(deps)` → `{start(source), stop(), cancel()}`
   returning fixed reason codes; local-revoke-before-send ordering; state→indicator-text mapping
   (`idle|starting|listening|finishing|ended`); loss/recovery hint builder (sanitized: reason
   code + session id only, never text).
2. `integrations/pi/status-widget.ts` — NEW: `renderWidget(state, opts)` → `string[]` lines for
   `ctx.ui.setWidget("voice-typing", lines)`; install/clear helpers; no draft writes.
3. `integrations/pi/install.sh` + `integrations/pi/uninstall.sh` — NEW, POSIX bash, `set -eu`:
   target = `--dest` > `$PI_EXTENSIONS_DIR` > `${PI_AGENT_DIR:-$HOME/.pi/agent}/extensions`
   (the documented global directory form `<dir>/index.ts`); `--project <dir>` → `<dir>/.pi/extensions`;
   `--copy` else symlink; idempotent; refuses to touch anything not named
   `voice-typing-pi-integration`; prints the matching uninstall command.
4. `integrations/pi/index.ts` — EDIT: wire `createActions` into the mounted-extension object
   returned to pi (actions exposed on the extension's public object), install the status widget
   in `session_start`, clear it in `session_shutdown` (idempotent, existing release path), and
   add the **opt-in mapping seam** (`registerMappings(pi, userMappings)` — called ONLY with a
   user-supplied list; default = no registrations).
5. `integrations/pi/THIRD_PARTY_NOTICES.md` — NEW: MIT notice scaffold for pi-voice-stt
   (copyright line + MIT text; "nothing copied yet — S6 fills the adaptation table"), and a
   statement that the reference checkout is not required.
6. `integrations/pi/README.md` — EDIT (Mode A): replace `## Install (S5 will polish)` with
   Install / Uninstall / Actions (non-shortcut first) / Optional user-owned mappings / Privacy /
   Warnings & recovery / Prerequisites (daemon vs adapter, separately) / Candidate & verified
   versions / Attribution. Update `## Tests`.
7. `integrations/pi/test/actions.test.ts` + `integrations/pi/test/install_smoke.sh` — NEW
   hermetic tests (fake `pi`, scripted session); appended to `package.json`'s explicit
   `node --test` list / documented `timeout` command. Add `"license": "MIT"` to `package.json`
   only if the repo's root license is MIT — otherwise match the root (verify, don't guess).

**Success Definition**:
- (a) `start()` from a **nonempty draft** works via the widget/action path with ZERO draft
      mutation (fake editor asserts no `setText`/no insertion before the first verified splice);
      `stop()` permits the in-flight final to land then ends; `cancel()` revokes locally BEFORE
      the cancel frame is written and aborts; after `lost`, a fresh explicit `start()` succeeds.
- (b) Indicator shows `Starting…` / `Listening` / `Finishing`; on abnormal end it clears and ONE
      hint appears of the form "Dictation stopped: <reason>. Start again here. Unconfirmed text:
      `voicectl recover <id>`" — reason is a fixed code, the only variable is the id.
- (c) By default `pi.registerShortcut`/`registerCommand` are **never called**; with user-supplied
      mappings, exactly those are registered; the widget itself is always registered.
- (d) `install.sh` into a tmp HOME: symlink + copy + idempotent re-run + `--dest` override +
      refuse-overwrite (a foreign dir is left byte-identical) + `uninstall.sh` removes only our
      entry and exits 0 when absent; nothing outside the target dir is written; no `eval`.
- (e) `timeout 120 npx tsc --noEmit -p .` clean; `timeout 180 npm test` green (existing suites
      untouched + new); `timeout 120 bash test/install_smoke.sh` green; `git status` shows only
      `integrations/pi/**`.

## User Persona

**Target User**: the Pi operator who wants opt-in contextual dictation in the prompt.
**Use Case**: open Pi with a half-written prompt → invoke Start from the extension's action
(a status line / a mapping they chose themselves) → words appear at the caret as one undoable
edit per utterance → Stop to finish, Cancel to drop → if something goes wrong they see why and
how to recover, and must press Start again explicitly.
**Pain Points Addressed**: `/voice-start` overwriting a drafted prompt; needing a key chord;
no visible state; silent loss with no recovery hint; install instructions that hard-code paths.

## Why

- **Architecture/editor_apis.md (invocation caveat)**: "a slash command typed into the pinned
  draft changes/submits it, so `/voice-stop` alone is not proof of an actionable native Stop,
  and a slash-only Start cannot use a nonempty draft. Expose the same editor-local callable
  actions to a non-shortcut UI control … and optional user mappings."
- **PRD §4.8.1 D**: actions + optional `registerShortcut` mappings + UI status/notifications;
  "A Start invoked by a command must not replace the draft"; Linux portability list (no
  compositor/display/tmux/systemd/GPU/distro dependency; no fixed checkout/username/path);
  "independently installable with no daemon installer dependency". **§4.8.1 E**: adapt small UI
  pieces, preserve license notices, checkouts never required. **§4.10**: user-owned shortcuts.
- **C**: nonblocking Starting/Listening/Finishing; visible loss warning with the recover hint;
  "No automatic restart, handoff…"; busy shown and let the user retry explicitly.
- **Downstream**: S6 (UI adaptation) needs the state contract + notice plumbing; T10c/T10d
  (P1.M2.T3.S2/S4) need the real invocation path; README.md overview (P1.M2.T4.S1) cites this
  package's README for install.

## What

### Success Criteria

- [ ] `actions.ts` exports `createActions`, `indicatorText(state)`, `recoveryHint(reason, id)`,
      and the `ActionReason` union (`started|busy|unsupported|ineligible|not_active|stopped|
      cancelled|already_stopped`); every public function documented (Mode A).
- [ ] Ordering law pinned by test: `cancel()` flips the local invalidation flag BEFORE the
      transport write; `stop()` never revokes the editor as sink until `ended`.
- [ ] `status-widget.ts` lines: idle → `○ voice-typing: Start · Stop · Cancel`; active →
      `● <state>`; abnormal end → cleared widget + notify hint (one notify, not per tick).
- [ ] `index.ts` exposes the actions on the extension object; `session_shutdown` clears the
      widget and releases mappings (idempotent — S1's existing release law).
- [ ] Default registration count = 0 shortcuts / 0 commands; widget = 1.
- [ ] `install.sh`/`uninstall.sh` pass the tmp-HOME matrix; both print what they will do before
      doing it (`--dry-run` supported).
- [ ] README: Install/Uninstall/Actions/Mappings/Privacy/Warnings/Prerequisites/Versions/
      Attribution complete; candidate versions labelled "candidate (unverified)" until T10c.
- [ ] `THIRD_PARTY_NOTICES.md` present with the MIT scaffold and the not-required statement.
- [ ] tsc clean, npm test green, install smoke green; only `integrations/pi/**` changed.

## All Needed Context

### Context Completeness Check

_Pass._ The landed extension surface (exact symbols/lines), the S3/S4 contracts, the invocation
caveat, the Pi API names verified against the installed 1.7.0 docs, the install-target rule, the
reference project's license and piece locations, the action/reason contract and the test matrix
are all specified with anchors; the research note carries the verified details.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S5/research/actions_and_install.md
  why: "Verified landed surface with line anchors; action/reason design; install-target rule;
        pi-voice-stt MIT + piece locations (src/ui/input-indicator.ts; src/index.ts :270/:524/:534);
        test matrix; external URLs."
  section: "all"
- docfile: plan/009_ef3b49b0fc0d/architecture/editor_apis.md
  why: "§ Pi — the invocation caveat (actions, not slash-only), the public-API/no-private-imports
        rule, fail-closed unsupported versions, release-all-hooks-on-session_shutdown, candidate
        version pins (upstream 1.7.0; pi-bolt 1.7.0 / Pi-Bolt 1.3.2) that are NOT claims."
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S4/PRP.md
  why: "THE contract S5 composes with: `applySplice` + `SpliceOutcome` (applied/zero_diff/
        refused/uncertain/revoked), `session.ts:onOffer` → guard+splice → `ack(seq)`; S5 never
        edits splice/session — only routes actions into the same session API and renders state."
  critical: "S4 edits session.ts in parallel. Touch index.ts/actions.ts/widget only; consume
             session.ts's existing public methods by name — do not restructure them."
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S3/PRP.md
  why: "The pinned-target guard + sticky invalidation that `cancel()`/`lost` must trigger before
        any frame write; eligibility refusal codes surfaced as `unsupported|ineligible`."
- file: integrations/pi/index.ts
  why: "THE edit site. installVoiceEditor (:60-101): getEditorComponent :71, invokeAction call :94,
        setEditorComponent :100; default export voiceTypingPiExtension :103; session_start :104
        (mount + notify :126; 'HERE in session_start' comment :130); setNotifySink :146;
        session_shutdown :154; 'No registerShortcut mappings by default … (S5' comment :172;
        resetStateForTest :50."
  pattern: "idempotent release in session_shutdown; notify sink as the single feedback channel;
            everything installed in session_start, never in the factory."
  gotcha: "S3/S4 edit this file's neighborhood in parallel — keep your edits additive and
           anchor on the named symbols above, re-grep before editing."
- file: integrations/pi/session.ts
  why: "READ-ONLY consumer: the Start/Stop/Cancel/lost/ended state machine + ping/pong + ACK
        deadline. Actions call its public start/stop/cancel/lost entry points and subscribe to
        its state transitions for the widget. Do not modify."
- file: integrations/pi/package.json
  why: "Explicit `node --test` file list (:8) — append the new test; typecheck script (:9);
        peerDependencies 1.7.0 pins (:11-14) = the 'candidate versions' the README cites; add
        `license` only if it matches the repo root license."
- file: integrations/pi/README.md
  why: "`## Install (S5 will polish)` :72-80 is the placeholder to replace; `## Mounted wrapper
        API` :39; `## Prerequisites` :167; `## Tests` :177 — extend, don't duplicate."
- file: integrations/pi/test/wrapper.test.ts
  why: "The fake-`pi` harness pattern to reuse (recorded ctx.ui calls, notify sink) — build
        actions.test.ts on the same fixture style so the suites stay uniform."
- file: /home/dustin/src/pi-voice-stt/LICENSE   # MIT — copy the notice text into
  #      THIRD_PARTY_NOTICES.md (attribution only; S6 copies the code lines and fills the table)
- url: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/docs/extensions.md
  why: "Verified against the installed copy: global discovery `~/.pi/agent/extensions/<name>/index.ts`
        (table :131-132); `ctx.ui.setWidget(name, lines)` (:200); `pi.registerCommand` (:106/:205);
        `pi.registerShortcut` (:206); `session_shutdown` semantics. The only APIs S5 may call."
- url: https://specifications.freedesktop.org/basedir-spec/latest/
  why: "XDG_CONFIG_HOME/HOME fallback rule used by install.sh (never a hard-coded /home/<user>)."
- url: https://github.com/cgarrot/pi-voice-stt
  why: "MIT reference (PRD §4.8.1 E). S5 attributes; S6 adapts. Never a dependency."
```

### Current Codebase tree (relevant slice)

```bash
integrations/pi/
├── index.ts            # EDIT: expose actions, install/clear widget, opt-in mapping seam
├── session.ts          # READ-ONLY (S3/S4 — the state machine actions route into)
├── native-client.ts / protocol.ts / net-transport.ts / runtime.ts / editor.ts   # READ-ONLY
├── package.json        # EDIT: test list + license (if root is MIT)
├── README.md           # EDIT: full install/actions/privacy/attribution doc
├── docs/client-api.md  # READ-ONLY
└── test/{wrapper,smoke,protocol,client,net-transport}.test.ts   # must stay green
```

### Desired Codebase tree with files to be added and responsibility of file

```bash
integrations/pi/
├── actions.ts              # NEW: createActions / indicatorText / recoveryHint / ActionReason
├── status-widget.ts        # NEW: renderWidget + install/clear helpers (ctx.ui.setWidget)
├── install.sh              # NEW: idempotent symlink|copy into the Pi global/project extension dir
├── uninstall.sh            # NEW: removes ONLY our entry; exit 0 when absent
├── THIRD_PARTY_NOTICES.md  # NEW: MIT scaffold for pi-voice-stt + not-required statement
├── index.ts                # +actions on the extension object; +widget lifecycle; +opt-in mappings
├── package.json            # +test/actions.test.ts in the node --test list; +license (if root MIT)
├── README.md               # Install/Uninstall/Actions/Mappings/Privacy/Warnings/Prereqs/Versions/Attribution
└── test/
    ├── actions.test.ts     # NEW: action routing, ordering law, widget text, opt-in mappings
    └── install_smoke.sh    # NEW: tmp-HOME install/uninstall matrix (under timeout)
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — A TYPED SLASH COMMAND IS NOT AN ACTION. It mutates/submits the pinned draft.
#   Commands may be OFFERED as opt-in mappings but the README must lead with the non-shortcut
#   path (widget + callables) and state the caveat verbatim.
# CRITICAL #2 — LOCAL REVOKE PRECEDES THE WIRE. cancel() must flip the sticky invalidation
#   flag (S3) BEFORE writing the cancel frame; lost() likewise. Test pins the call order.
# CRITICAL #3 — NOTHING REGISTERED BY DEFAULT. No registerShortcut/registerCommand unless the
#   user passes mappings. Never edit keybindings.json or any pi config file (PRD D / §4.10).
# CRITICAL #4 — SANITIZED HINTS ONLY. Hints carry a fixed reason code + the session id; never
#   text, never raw frames/exceptions (seeds and transcripts are ephemeral, PRD A/C).
# CRITICAL #5 — NO PATHS, NO DESKTOP. install.sh derives everything from flags/env/HOME; the
#   extension reads only $XDG_RUNTIME_DIR (socket). Never DISPLAY/WAYLAND_DISPLAY/hyprctl/
#   tmux/systemd at install or runtime. Missing runtime dir ⇒ clear setup error, never /tmp.
# CRITICAL #6 — DO NOT EDIT session.ts / native-client.ts / protocol.ts / splice.ts — S3/S4
#   own them in parallel. Consume their public names; if a needed entry point is missing,
#   STOP and report rather than re-implementing.
# CRITICAL #7 — LICENSE HONESTY. pi-voice-stt is MIT; S5 ships the NOTICE scaffold and the
#   attribution section, and must NOT copy UI code (S6's job). package.json `license` only if
#   it matches the repo root — check `ls LICENSE*` at the repo root first.
# CRITICAL #8 — VERSIONS ARE CANDIDATES, NOT CLAIMS. README says "candidate: pi 1.7.0,
#   pi-bolt 1.7.0 (Pi-Bolt 1.3.2) — verified status is recorded by P1.M2.T3.S2 (T10c)". Do not
#   write "verified" anywhere S5 hasn't run it.
# GOTCHA #9 — Tests are `node --test` over an EXPLICIT file list; a new test file is invisible
#   until appended. tsc runs with `-p .` on the whole package — keep types strict-clean.
# GOTCHA #10 — Every command under functional `timeout` (AGENTS.md two-timeout law); no PTY, no
#   compositor, no daemon, no mic in this item's tests; the two-binary PTY smoke is T10c's.
# GOTCHA #11 — install.sh must refuse to overwrite a foreign directory and must `set -eu`,
#   quote every path, validate --dest/--project exist, and support --dry-run. Uninstall touches
#   only the entry named voice-typing-pi-integration.
```

## Implementation Blueprint

### Data models and structure

```ts
// integrations/pi/actions.ts
export type ActionReason =
  | "started" | "busy" | "unsupported" | "ineligible"   // start outcomes
  | "stopped" | "cancelled" | "not_active";             // stop/cancel outcomes
export type ActionName = "start" | "stop" | "cancel";
export interface ActionResult { action: ActionName; ok: boolean; reason: ActionReason; id?: string }
export type SessionUiState = "idle" | "starting" | "listening" | "finishing" | "ended";
export interface EndInfo { reason: string; recoverable: boolean; id: string }

export function indicatorText(state: SessionUiState): string;         // "○ …" / "● Starting…" …
export function recoveryHint(end: EndInfo): string;                    // fixed template, id only
export function createActions(deps: {
  session: { start(seed: string, source: string): Promise<ActionResult>;
             stop(): ActionResult; cancel(): void; lost(): void;
             onState(cb: (s: SessionUiState) => void): void;
             onEnd(cb: (e: EndInfo) => void): void };   // bound to session.ts's existing API
  revokeLocal(): void;                                   // S3 sticky invalidation flag
  notify(msg: string, level: "info"|"warning"|"error"): void;
}): { start(source: "widget"|"mapping"|"command"): Promise<ActionResult>;
     stop(): ActionResult; cancel(): ActionResult }

// integrations/pi/status-widget.ts
export function renderWidget(state: SessionUiState): string[];
export function installWidget(ui: { setWidget(name: string, lines: string[]): void }): void;
export function clearWidget(ui: { setWidget(name: string, lines: string[]): void }): void; // []
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: VERIFY (blocking gate).
  - grep -n 'invokeAction\|setEditorComponent\|session_shutdown' integrations/pi/index.ts
  - grep -n 'export function applySplice\|onOffer' integrations/pi/{splice,session}.ts   # S4 in-tree or in flight
  - grep -n 'setWidget\|registerShortcut\|registerCommand' ~/.local/lib/node_modules/@earendil-works/pi-coding-agent/docs/extensions.md
  - ls LICENSE* at repo root → decide package.json "license" (Critical #7).
  - If session.ts exposes no start/stop/cancel/lost entry points S5 can call: STOP and report.

Task 1: CREATE test/actions.test.ts FIRST (RED). Reuse test/wrapper.test.ts's fake-pi fixture.
  - FAKES: fake ui (setWidget recorder, notify recorder), fake session (scripted state/end
    events, records call order), fake revoke recorder.
  - CASES: (1) start routes to session.start with the source tag; ineligible/unsupported/
    busy → notify once, widget stays idle, ok=false. (2) state sequence starting→listening→
    finishing→ended drives widget text exactly. (3) cancel: revoke record precedes the
    session.cancel record (order law). (4) stop: revoke NOT called before ended. (5) end with
    recoverable=true → ONE notify containing "voicectl recover <id>" and the reason code, no
    other text; widget cleared. (6) after lost/ended, start() succeeds again (fresh id).
    (7) default: zero registerShortcut/registerCommand; with user mappings: exactly N
    registered, each handler bound to the action. (8) hints never contain arbitrary strings
    passed through (fuzz a marker string through end.reason → not echoed unless a known code).

Task 2: CREATE actions.ts (GREEN part 1) per the data model. Mode A docstrings on every export.
  - LAW: cancel() → revokeLocal() THEN session.cancel(). stop() → session.stop() only.
  - start(source) → session.start(seed from the mounted editor's pre-caret snapshot, source);
    map outcomes to ActionReason; never queue on busy (PRD: "let the user retry explicitly").

Task 3: CREATE status-widget.ts (GREEN part 2). renderWidget: idle → one line
  "○ voice-typing: Start · Stop · Cancel"; active → "● Starting…|Listening|Finishing";
  ended → [] (cleared). installWidget/clearWidget wrap ctx.ui.setWidget("voice-typing", lines).

Task 4: EDIT index.ts — wire actions + widget + opt-in seam (additive; anchor on symbols).
  - 4a: in session_start after the mount block (near :126-146): create actions bound to the
        live session + the S3 revoke; installWidget(ctx.ui); subscribe onState → setWidget;
        onEnd → clearWidget + ONE notify(recoveryHint) when abnormal/recoverable.
  - 4b: expose the actions on the extension's returned/public object (so a user extension or
        a UI picker can call them) — keep S1's export shape additive.
  - 4c: add registerMappings(pi, mappings: {shortcut?: string; command?: string; action:
        ActionName}[]) — ONLY invoked from a user-supplied list (e.g. an exported helper the
        user's own extension calls, or an env/opt-in flag documented in README). Default path
        registers nothing. Command handlers carry the caveat in their description.
  - 4d: session_shutdown: clearWidget + release mappings + existing release (idempotent).
  - DO NOT edit session.ts/splice.ts; DO NOT change the mount/factory logic.

Task 5: CREATE install.sh + uninstall.sh.
  - Resolution order: --dest > $PI_EXTENSIONS_DIR > (--project <dir> → <dir>/.pi/extensions)
    else ${PI_AGENT_DIR:-$HOME/.pi/agent}/extensions. Name: voice-typing-pi-integration.
  - --copy (default symlink -sfn to the package dir resolved via cd "$(dirname "$0")" && pwd -P);
    --dry-run; idempotent (re-run replaces our own symlink / refreshes copy); REFUSE if the
    target path exists and is not ours (compare readlink or a marker file
    integrations/pi/.voice-typing-marker). Uninstall: remove ours only; exit 0 if absent.
  - Print next steps: open pi, the widget line, the optional mapping snippet, the uninstall cmd.

Task 6: CREATE THIRD_PARTY_NOTICES.md + EDIT README.md (Mode A).
  - Notices: pi-voice-stt MIT (copyright line from its LICENSE) + "Adaptation table — filled
    by P1.M2.T1.S6: prompt-border indicator / shortcut+command patterns / cancel feedback";
    statement: not required at install or runtime; no import/path.
  - README sections (replace :72-80): Install (try-without-install, global symlink, project-
    local trust note, --copy, --dry-run, re-load via /reload), Uninstall, Actions (widget +
    callables FIRST; slash-command caveat verbatim), Optional user-owned mappings (snippet the
    user puts in THEIR config/extension), Privacy (seed pre-caret ≤4 KiB, ephemeral; no
    transcript in logs/status/state; recovery in daemon memory only), Warnings & recovery
    (the hint template; what "possibly applied" means; no auto-restart), Prerequisites (daemon:
    Python/uv/CUDA-or-CPU, socket; adapter: pi ≥ candidate version, node:net — SEPARATELY),
    Versions (candidate vs verified — verified deferred to P1.M2.T3.S2), Attribution.
    Keep existing sections; extend ## Tests with the two new commands.

Task 7: EDIT package.json — append test/actions.test.ts to the node --test list; add
  test/install_smoke.sh invocation to README Tests (not to npm test — it's a bash matrix).
  Add "license" only per Task 0.

Task 8: VALIDATE (loop below). Commit: "P1.M2.T1.S5: editor-local Pi actions, status widget,
  opt-in mappings and independent install/uninstall (license scaffold)".
```

### Implementation Patterns & Key Details

```ts
// PATTERN — the ordering law (Critical #2): revoke locally BEFORE the wire write
cancel(): ActionResult {
  this.deps.revokeLocal();          // sticky invalidation — queued callbacks recheck it
  this.deps.session.cancel();       // only now abort in-flight audio
  return { action: "cancel", ok: true, reason: "cancelled" };
}

// PATTERN — one sanitized hint on abnormal end (Critical #4)
onEnd((e) => {
  clearWidget(ui);
  if (e.reason !== "stopped" && e.reason !== "idle" && e.reason !== "cancelled" || e.recoverable)
    notify(recoveryHint(e), "warning");   // "Dictation stopped: <reason>. Start again here.
});                                        //  Unconfirmed text: `voicectl recover <id>`"

// PATTERN — opt-in mappings, never by default (Critical #3)
export function registerMappings(pi, user: Mapping[]) {
  for (const m of user) {                 // empty by default → zero registrations
    if (m.shortcut) pi.registerShortcut(m.shortcut, { description, handler: () => act(m.action) });
    if (m.command)  pi.registerCommand(m.command,  { description, handler: () => act(m.action) });
  }
}
```

```bash
# PATTERN — install.sh target resolution (Critical #5; no fixed paths, refuse foreign dirs)
DEST="${OPT_DEST:-${PI_EXTENSIONS_DIR:-${PI_AGENT_DIR:-$HOME/.pi/agent}/extensions}}"
SRC="$(cd "$(dirname "$0")" && pwd -P)"; NAME=voice-typing-pi-integration; T="$DEST/$NAME"
[ -e "$T" ] && [ ! -L "$T" -o "$(readlink -f "$T")" != "$SRC" ] && { echo "refuse: $T not ours"; exit 3; }
mkdir -p "$DEST"; ln -sfn "$SRC" "$T"     # --copy ⇒ rm -rf ours && cp -a "$SRC" "$T"
```

### Integration Points

```yaml
CONSUMES (read-only): S1 mounted wrapper + notify sink + session_shutdown release; S2/S3
  session.ts start/stop/cancel/lost + sticky revoke; S4 applySplice via onOffer (untouched).
FEEDS — P1.M2.T1.S6: the state contract (SessionUiState), indicatorText/recoveryHint templates,
  THIRD_PARTY_NOTICES scaffold + README Attribution table to fill when it adapts the three
  pi-voice-stt pieces (src/ui/input-indicator.ts; src/index.ts :270/:524/:534).
FEEDS — P1.M2.T3.S2 (T10c): the real invocation path (widget + actions) to drive in private
  PTYs on pi and pi-bolt; install.sh to stage the extension into the disposable HOME.
FEEDS — P1.M2.T4.S1 (README overview): cites integrations/pi/README.md for install/actions.
UNTOUCHED: session.ts, splice.ts, native-client.ts, protocol.ts, net-transport.ts, runtime.ts,
  editor.ts, docs/client-api.md, voice_typing/**, .pi/extensions/voice-editor.ts (lab-only),
  any pi config/keybindings file, the live desktop.
```

## Validation Loop

> Run from `/home/dustin/projects/voice-typing/integrations/pi`. Functional `timeout` on every
> command (AGENTS.md two-timeout law). No PTY/compositor/daemon/mic in this item's validation.

### Level 1: Syntax & types

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 120 npx tsc --noEmit -p .                         # Expected: clean
timeout 30 bash -n install.sh uninstall.sh                # Expected: clean
# Expected: zero errors. Read and fix before proceeding.
```

### Level 2: Unit tests

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 180 npm test                                      # all suites incl. test/actions.test.ts
# Expected: green; existing suites unchanged. A failure in wrapper/smoke/protocol/client/
# net-transport means you touched a read-only module — revert.
```

### Level 3: Install matrix (tmp HOME, no fixed paths)

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 120 bash test/install_smoke.sh                    # symlink/copy/idempotent/refuse/uninstall
timeout 30 env HOME=/nonexistent HOME_TMP=1 ./install.sh --dest "$(mktemp -d)" --dry-run  # prints plan, writes nothing
# Expected: matrix green; dry-run writes nothing; a foreign dir is left byte-identical.
```

### Level 4: Docs & scope guard

```bash
cd /home/dustin/projects/voice-typing
grep -n 'S5 will polish' integrations/pi/README.md          # EXPECTED: 0 (placeholder gone)
grep -c 'pi-voice-stt' integrations/pi/README.md integrations/pi/THIRD_PARTY_NOTICES.md   # attribution present
grep -rn 'earendil-works/pi/' integrations/pi/*.ts | grep -v '^.*://' | head   # EXPECTED: no private/checkout imports
git status --short                                           # EXPECTED: only integrations/pi/**
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: tsc clean; `bash -n` clean. L2: npm test green (new + existing). L3: install matrix green.
- [ ] L4: placeholder gone; attribution present; no private imports; only `integrations/pi/**`.

### Feature Validation
- [ ] start/stop/cancel act on the live mounted editor via the existing session path; no draft
      rewrite; works from a nonempty draft (fake-editor assertion).
- [ ] Ordering law: cancel revokes locally before the wire; stop keeps the editor as sink until ended.
- [ ] Widget shows Starting/Listening/Finishing; abnormal end → cleared + ONE sanitized hint.
- [ ] Fresh explicit Start after loss; busy never queues.
- [ ] Default: 0 shortcuts / 0 commands; widget: 1. Opt-in mappings register exactly the user's.
- [ ] install/uninstall independent, path-agnostic, idempotent, refuse-foreign, dry-run; no
      compositor/tmux/systemd/display dependency; no pi-voice-stt path anywhere.

### Code Quality Validation
- [ ] Mode A docstrings on every new export; README sections complete and honest (candidates
      ≠ verified; daemon vs adapter prerequisites separate).
- [ ] No edits to session/splice/client/protocol/transport/runtime/editor; no config edits.
- [ ] Hints sanitized (reason code + id only); no shell-injection surfaces (quoted, set -eu).

### Scope Boundary Validation
- [ ] voice_typing/**, tests/**, .pi/extensions/**, pi config/keybindings, README.md root
      (P1.M2.T4.S1 owns it) untouched; no live desktop/PTY/daemon exercised.

## Anti-Patterns to Avoid

- ❌ Don't make a slash command the primary invocation, and don't let any Start path replace
  the draft with command text — the widget/callables are the non-shortcut route.
- ❌ Don't register any shortcut/command by default or edit pi's keybindings/config files.
- ❌ Don't write the cancel/lost frame before the local revoke; don't auto-restart after loss.
- ❌ Don't echo transcripts, seeds, raw frames or exception text in hints/logs (fixed codes + id).
- ❌ Don't hard-code `/home/<user>`, `~/.pi` without an env/flag override, or read DISPLAY/
  WAYLAND_DISPLAY/hyprctl/tmux/systemd in the adapter or installer.
- ❌ Don't import from a pi checkout or from pi-voice-stt; don't copy UI code in this item
  (S6 adapts; S5 only plumbs the MIT notice). Don't claim "verified" versions (T10c does).
- ❌ Don't edit S3/S4's modules in parallel; don't run a PTY/compositor/daemon here.

---

## Confidence Score

**8/10** — the landed surface, the Pi 1.7.0 API names (verified against the installed docs:
global `<dir>/index.ts` discovery, `setWidget`, `registerShortcut/Command`), the invocation
caveat, the reference license and piece locations, and the install-target rule are all
verified; the action/reason contract and the install matrix are pure, mockable logic with the
ordering law pinned by test. The −2: (a) S3/S4 land in parallel — the exact public entry points
on `session.ts` may be named slightly differently than assumed (mitigated by Task 0's stop-and-
report gate and the additive, symbol-anchored index.ts edits); (b) whether a visible, clickable
pointer control via the public mouse surface is viable on BOTH binaries is unproven — this PRP
deliberately ships the textual status + callables now and documents the pointer route as S6/
T10c's to verify, rather than inventing a claim.

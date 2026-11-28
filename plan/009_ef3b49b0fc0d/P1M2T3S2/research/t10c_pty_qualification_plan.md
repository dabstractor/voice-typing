# Research Note — P1.M2.T3.S2: Qualify Pi and stock Pi-Bolt in private PTYs (T10c)

> Pre-verified research for the T10c Pi/Bolt qualification. Produces the reusable isolated PTY
> runner (`tests/pi_t10c_pty.py`), its env-gated node test wrapper, the ACCEPTANCE record, and
> the pi README version sync. Static-scan limits on §4.8.1 E included.

## §0 — VERIFIED FACTS (live tree, 2026-11-24)

| # | Fact | Evidence |
|---|---|---|
| F1 | Binaries + provenance: `pi` → `/home/dustin/.local/bin/pi` (upstream `@earendil-works/pi-coding-agent` **1.7.0**); `pi-bolt` → `/home/dustin/.local/bin/pi-bolt` → symlink to `/home/dustin/.pi-bolt/pi-bolt-linux-x64/pi` (an ELF binary; `--version` = `1.7.0 (Pi-Bolt 1.3.2, linux-x64, JIT off)` — STOCK non-JIT). node v24.22.0. Matches editor_apis.md's candidate pins exactly. | `command -v`, `--version` under timeout |
| F2 | Existing S1 real-binary harness: `tests/pi_wrapper_smoke.py` (374 lines) driven by `integrations/pi/test/smoke.test.ts` (env-gated `PI_WRAPPER_SMOKE=1`, 240 s child timeout, both binaries). It uses a **dedicated tmux -L vtwrap server** + isolated HOME + empty cwd + tmp `$XDG_RUNTIME_DIR` + `tests/…/mock-peer.mjs` + bounded waits + teardown on every exit. | pi_wrapper_smoke.py:1-60, 175-230, 356 |
| F3 | **T10c must NOT reuse tmux**: verification.md T10c row — "`pi_seam_support.py`/`pi_seam_lab.py` are evidence and sources of reusable assertions/subprocess hygiene only; lab launches via tmux and uses the opposite-direction experimental socket, verdict cannot carry forward. Use isolated PTY/private XDG + fake protocol server/ASR … remove DISPLAY/WAYLAND_DISPLAY, exclude desktop-tool PATH entries." The item LOGIC repeats: "No DISPLAY, tmux, desktop tools, models or real service." | verification.md T10c row |
| F4 | `pyte` is NOT installed; stdlib `pty`/`os`/`select`/`termios` ARE. → The T10c runner drives the real editor through a **stdlib PTY** (fork + `os.openpty`/`pty.fork`, master read with monotonic-bounded select loops) and proves text/caret **from the editor's own read-back**, not screen scraping: the extension's verified splice compares the ENTIRE text + UTF-16 caret and `ack(seq)` is the proof token (ack happens only after a byte-exact read-back). The mock peer's JSONL frame log = the observation channel. | `.venv/bin/python -c "import pyte"` → ModuleNotFoundError |
| F5 | The mock peer (`integrations/pi/test/mock-peer.mjs`): a real `node:net` UNIX server at a given socket path, logging JSONL to a file; usage `node mock-peer.mjs <socket-path> <log-file>`; answers `ping`→`pong`; SIGTERM/SIGINT → clean exit. For T10c it must additionally speak the **native v1 daemon role** (`editor-start` → `starting` → `listening{context_seeded}` → `final{seq,text}` → await `applied{seq}` → `pong` → `finishing` → `ended{reason,recoverable}`) — the CURRENT peer echoes/pongs only. A T10c-specific fake daemon (new, under tests/) is needed; do NOT edit the S1 peer (smoke contract). | mock-peer.mjs:10-85; pi README "Wire contract (v1)" |
| F6 | Wire contract (v1): JSON lines ≤32 KiB; first frame `{"cmd":"editor-start","version":1,"id":UUIDv4,"context":…}`; events `starting`/`listening`/`final{seq,text}`/`pong`/`finishing`/`ended{reason,recoverable}`; client→daemon `applied{seq}`/`ping`/`stop`/`cancel`/`lost`. Timers: ping 2 s, lease 6 s, start cap 30 s, ACK 5 s, write cap 2 s. Client fails closed with ONE warning: `voice-typing: dictation stopped (<reason>) — nothing was typed. Your last words are safe on the daemon: run \`voicectl recover <id>\`.` | pi README "Wire contract"/"Timers"/"failure law" |
| F7 | Extension install without touching the user's `~/.pi`: `pi -e integrations/pi/index.ts` (and `pi-bolt -e …`). Project-local install = `<project>/.pi/extensions/` (trust-gated). The runner uses `-e` with an isolated HOME so the user's real `~/.pi/agent/extensions` and settings are untouched. jiti cache gotcha: `/tmp/jiti` (RAM) — isolated HOME avoids pollution; note it. | pi README "Install (S5 will polish)" + jiti note |
| F8 | Actions: `voice-start`/`voice-stop`/`voice-cancel` via `pi.registerCommand` AND the **editor-local border control** (`VOICE_BORDER_ZONES` in editor.ts — fixed columns, pointer) — "the draft-safe route"; slash commands typed into a NONEMPTY draft change/submit it, so **a nonempty-draft Start must be proven via the pointer zone**, not `/voice-start`. No `registerShortcut` by default (opt-in `registerMappings` in `src/ui/mappings.ts`, actions `start|stop|cancel`). | index.ts:88-110, 245-247; mappings.ts:20-30; editor_apis.md "Invocation caveat" |
| F9 | Target guard revoke triggers (S3): user key, the external-editor chord (`voiceKeybindings.matches(data, "app.editor.external")` — remap-aware, intercepted BEFORE base/matcher dispatch), any external edit incl. **edit-and-return**, caret move, paste marker, submit, selection/mode change, slot replacement, `session_shutdown`, client end/loss. Only the own-mutation bracket (verified splice) is exempt; sticky — never un-revokes. | pi README "Target pinning…"; guard.ts:1-100, 170-175 |
| F10 | Splice (S4): ONE `insertTextAtCursor` per final, verify ENTIRE text+caret by read-back, advance checkpoint once, `ack(seq)` LAST exactly once; one insert = one undo snapshot; `undo()` restores exact pre-splice text/caret (unit fixture models pi-tui by contract — **real-editor Undo qualification is T10c = THIS task**). | pi README "Splice verification" |
| F11 | §4.8.1 E limits (item): borrow ONLY prompt-border indicator, shortcut/command patterns, cancel feedback; FORBID audio capture, transcription providers, Enter-to-send. Static-scan targets: no `getUserMedia`/`mediaDevices`/`arecord`/`sox`/`ffmpeg`/whisper/`RealtimeSTT`/provider SDK imports; no `onSubmit` interception that sends; `editor.ts` observes onSubmit (revoke BEFORE the app chain) and chains through — it must NOT suppress/alter submit. Attribution: `THIRD_PARTY_NOTICES.md` (MIT, pi-voice-stt commit `1e134b9` v0.11.0) + per-file headers; reference checkout NOT required at runtime. | pi README "Attribution"; THIRD_PARTY_NOTICES.md |
| F12 | pi README already states the S1 smoke matrix as PASS on both binaries with the exact version strings (lines 15-17). T10c ADDS: nonempty-draft actionable Start/Stop/Cancel, exact text/caret/one-Undo, Stop vs Cancel, edit-and-return sticky loss, remapped external-editor revoke-before-launch, version/provenance — synchronized into the version/status table. | integrations/pi/README.md:5, 12-17 |
| F13 | ACCEPTANCE.md: criteria table rows 1-13 exist (very long single lines); S1 (parallel) adds row #14 + a dated "T10a/b + generic regression gate" section with T10c marked pending (S2/S3). THIS task APPENDS its own dated T10c section + updates row #14's T10c clause only (exact-anchor edit). | tests/ACCEPTANCE.md grep; S1 PRP |
| F14 | Bolt's remapped external editor: the matcher resolves `app.editor.external` from the user's keybindings — a remap is supplied via Pi's settings/keybindings file in the ISOLATED HOME (not a CLI flag); the fake child command for the external editor is configured there too. Exact settings file name/format must be confirmed from the pinned docs (`docs/keybindings.md` @ v1.7.0) at impl time — do not guess. | guard.ts:7-10; editor_apis.md Pi section |
| F15 | Hermeticity law: verification.md "Bounds": private short socket paths (Unix 108-byte limit), bounded artifacts, deterministic barriers not sleeps, process-group teardown on EVERY exit, never the production unit/PipeWire/clipboard/evdev, never a live `voicectl`. `/tmp` is RAM — bounded scratch + EXIT trap. AGENTS.md dual timeouts. | verification.md "Bounds and regression procedure" |

## §1 — THE T10C RUNNER DESIGN (`tests/pi_t10c_pty.py`, NEW; reusable by S3)

**Process model (per binary):**
```
runner (python, .venv) ──fork──► child: setsid + exec <bin> -e <repo>/integrations/pi/index.ts
   │  stdin/stdout/stderr = PTY slave (80x24); cwd = empty tmp project; env =
   │  {HOME: tmp, XDG_RUNTIME_DIR: tmp/xdg, XDG_CONFIG_HOME/XDG_CACHE_HOME/XDG_STATE_HOME: tmp/*,
   │   XDG_DATA_HOME: tmp/*, PATH: /usr/bin:/bin (NO desktop tools), TERM=xterm-256color,
   │   NO DISPLAY, NO WAYLAND_DISPLAY, NO DBUS_SESSION_BUS_ADDRESS, LANG/LC_ALL=C.UTF-8}
   ├─ fake daemon v1 peer: node tests/pi_t10c_fake_daemon.mjs <sock> <log>  (node:net, JSONL log)
   └─ master PTY: write keys (canonical bytes), read with select + monotonic deadline;
      assertions come from (a) the peer's frame log, (b) the extension's ack (proof of
      byte-exact read-back), (c) the PTY byte stream ONLY for the indicator/warning lines
      (bounded ring buffer; grep-able ANSI-stripped), never for text/caret positions.
```
Teardown: `finally` → SIGTERM pgid → join(5) → SIGKILL pgid; peer SIGTERM; `shutil.rmtree(scratch)`;
`atexit` + signal handlers. Every wait = `wait_until(pred, timeout)` with 0.05 s polls.

**Fake daemon (NEW `tests/pi_t10c_fake_daemon.mjs`)** — scripted native v1 role:
accepts ONE connection; on `editor-start` → `starting` → `listening{context_seeded}` (echo
whether context non-empty — NEVER log the seed text; log only its byte length) → then waits for
a control file (`<scratch>/script.jsonl`, one command per line: `final <text>` / `finish` /
`never-ack`) so the runner can inject finals deterministically; on `applied{seq}` → `pong` →
(next scripted) `finishing` → `ended{reason,recoverable:true}` then EOF. Records every frame
with a monotonic timestamp. Also records `stop`/`cancel`/`lost` frames verbatim.

**Scenario matrix (each a function; run for BOTH binaries; each step barrier-gated):**
1. **version/provenance**: `<bin> --version` captured (bounded) + `readlink -f` + ELF magic check
   for Bolt (stock provenance: must be the Pi-Bolt ELF, JIT off string present).
2. **Nonempty-draft actionable actions**: type a draft `hello world` (canonical keystrokes);
   Start via the **pointer border zone** — emit the terminal's mouse click escape sequence at
   the zone's fixed column/row (the S6 UI test pins the zone columns; confirm the mouse-report
   encoding Pi's TUI expects — SGR `\x1b[<0;<col>;<row>M` — from the pinned tui docs at impl
   time). Assert peer log: `editor-start` (context length > 0; `context_seeded:true`), `listening`.
   Draft stays byte-identical (no command text inserted) — proven by the splice read-back of the
   NEXT final matching `draft + final` exactly.
3. **Exact text/caret + one Undo per final next to user edits**: inject `final " alpha"` →
   expect `applied{seq}` (the read-back proof) within the 5 s ACK deadline; inject a second
   final `" beta"` → `applied`. Then press the editor's Undo key (default binding from the
   pinned keybindings doc) ONCE → the extension's own checkpoint/next read-back must show the
   exact pre-second-splice text (observable via the warning/none + the peer log showing NO
   `lost`); undo again → the draft alone. Caret exactness: after each splice the client ACK is
   only sent after a full UTF-16 text+caret read-back (S4 contract) — the ACK IS the caret proof;
   additionally exercise a Unicode final (CJK + combining + emoji from the shared
   `tests/fixtures/editor_v1.json` pad vectors) to exercise the padding oracle.
4. **Stop vs Cancel**: Start (listening) → inject an UN-acked final (`never-ack` mode) → Stop
   (pointer zone) → peer receives `stop`, daemon sends `ended{reason:"stopped"}`, warning none,
   draft frozen as-is. Re-arm → Cancel → peer receives `cancel`; `ended{reason:"cancelled"}`;
   cancel feedback line rendered (the S6 cancel-then-confirm shape); the pending final's text is
   ABSENT from the editor (no post-cancel write).
5. **Edit-and-return sticky loss**: Start → user types `X` then Backspace (text+caret return to
   the pinned state) → peer receives `lost` (reason `user_input`) BEFORE any further frame;
   a subsequent `final` from the fake daemon (client already closed) is never written; ONE
   warning rendered. Proves stickiness: no automatic re-pin.
6. **Remapped external-editor revoke BEFORE launch**: isolated-HOME keybindings remap
   `app.editor.external` to a free chord (e.g. `ctrl+g`) AND configure the external editor
   command to a **fake child script** (`<scratch>/fake-editor.sh` that touches a marker file and
   exits 0). Start → press the remapped chord → assert ORDER: peer log `lost{reason:"external_action"}`
   timestamp < marker-file mtime (revoke before launch); the fake child ran (marker exists);
   no system editor launched (PATH has no desktop tools; `EDITOR` unset).
7. **No system/server fallback / second target**: with the daemon absent (no peer), Start →
   `unsupported`/connect-failure warning, NOTHING written anywhere (tripwire: PATH excludes
   wtype/ydotool/wl-copy; a `subprocess` audit env shows no such exec — add a PATH-shim dir
   that records any invocation to a file and assert empty).
8. **Protocol/Unicode vectors agreement**: the adapter's npm suite already runs the shared
   `tests/fixtures/editor_v1.json` pad vectors (protocol/splice tests) — re-run `npm test` +
   `tsc --noEmit` as the vector-agreement evidence (no editor needed) and reference it.

**Static scan (§4.8.1 E) — a small pytest file `tests/test_pi_adapter_limits.py` (hermetic,
no PTY):** grep `integrations/pi/{index,editor,native-client,net-transport,protocol,runtime,session}.ts`
+ `src/**`: forbidden tokens must be ABSENT (`mediaDevices`, `getUserMedia`, `arecord`, `sox`,
`ffmpeg`, `whisper`, `RealtimeSTT`, `OpenAI`, `deepgram`, `assemblyai`, `anthropic`); Enter-to-send
interception ABSENT (no handler returning `true`/consumed for `\r`/`\n` in `handleInput`; `onSubmit`
only OBSERVED and chained — assert the chain calls through in `editor.ts`); attribution headers
PRESENT in the adapted files (`THIRD_PARTY`/`pi-voice-stt` header per file named in
THIRD_PARTY_NOTICES.md); `registerShortcut(` ABSENT from index.ts (opt-in only); no reference
to the pi-voice-stt checkout path at runtime (import graph has no `pi-voice-stt`). Plus: the
adapter LOADS with the pi-voice-stt checkout absent (it's absent on this machine — `npm test`
passing is the proof).

## §2 — DELIVERABLES
- `tests/pi_t10c_pty.py` — the reusable isolated PTY runner (argparse `--bin`, `--scenario all|<name>`,
  env-gated `PI_T10C=1`; emits a JSON verdict + human table; exit 0 only if all pass).
- `tests/pi_t10c_fake_daemon.mjs` — the scripted native v1 fake daemon (node:net).
- `integrations/pi/test/t10c.test.ts` — env-gated wrapper (`PI_T10C=1`) running the runner for
  both binaries (mirrors smoke.test.ts; 600 s child timeout).
- `tests/test_pi_adapter_limits.py` — the static §4.8.1 E scan (always on, hermetic, fast).
- `tests/ACCEPTANCE.md` — Mode A: dated "T10c — Pi + stock Pi-Bolt (P1.M2.T3.S2)" section
  (commands, versions/provenance, per-scenario PASS/FAIL + evidence pointers, limits-scan
  result) + row #14's T10c clause updated (exact-anchor edit).
- `integrations/pi/README.md` — Mode A: version/status table gains the T10c row(s) (same
  version strings; what T10c proved; Undo now real-editor-qualified or honestly pending).

## §3 — BOUNDS & PROHIBITIONS
- Dual timeouts everywhere (runner inner GNU timeout 300/binary; node test child 600 s; bash tool above).
- No tmux, no DISPLAY/WAYLAND_DISPLAY, PATH without desktop tools, no models/CUDA, no live
  daemon/`voicectl`/systemd/PipeWire/clipboard/evdev; non-default XDG everywhere; isolated HOME.
- Scratch: `mktemp -d` under /tmp (RAM) with `trap`/finally teardown; PTY ring buffer ≤ 64 KiB;
  peer log bounded (rotate/ceiling); every child in its own process group; SIGTERM→SIGKILL.
- Do NOT edit: the S1 harness/peer (smoke contract), adapter source (unless a T10c failure is a
  REAL adapter defect → then report as a named blocker for the owning task; a fix requires the
  owner's task, not this qualification), PRD/tasks/snapshots, the Neovim adapter (S3's scope).
- If a scenario cannot be driven on stock Bolt (API absent), record `blocked (<reason>)` honestly
  per editor_apis.md ("Unsupported APIs fail closed; record blockers before claiming support").

## §4 — VALIDATION COMMANDS
```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_pi_adapter_limits.py -q            # always-on static scan
timeout 600 env PI_T10C=1 .venv/bin/python tests/pi_t10c_pty.py --bin /home/dustin/.local/bin/pi --scenario all
timeout 600 env PI_T10C=1 .venv/bin/python tests/pi_t10c_pty.py --bin /home/dustin/.local/bin/pi-bolt --scenario all
(cd integrations/pi && timeout 180 npm test && timeout 120 npx tsc --noEmit -p .)       # vectors + type gate
git status --short   # ONLY: the 4 new test files, tests/ACCEPTANCE.md, integrations/pi/README.md (+ research)
ls /tmp | grep -cE 'vt-t10c|jiti'   # scratch gone
```

# PRP — P1.M2.T3.S2: Qualify Pi and stock Pi-Bolt in private PTYs (T10c)

## Goal

**Feature Goal**: Execute PRD §6 **T10c** for the Pi adapter: qualify the shipped production
extension (`integrations/pi/`) under the **actual upstream Pi 1.7.0** and the **stock non-JIT
Pi-Bolt 1.7.0 (Pi-Bolt 1.3.2, linux-x64, JIT off)** binaries, each driven in a **bounded private
PTY** with a **fake native-v1 daemon peer** — no tmux, no DISPLAY, no desktop tools, no models, no
real service, non-default XDG — proving: nonempty-draft actionable Start/Stop/Cancel via the
editor-local surface, exact UTF-16 text/caret and ONE Undo per final next to user edits, Stop vs
Cancel, edit-and-return **sticky** loss, a **remapped** external-editor chord that revokes
**before** launch (fake child command), version/provenance, and no system/server fallback. Plus
the **§4.8.1 E limits** static scan on the shipped adapter and an honest Mode A record.

**Deliverable** (4 new test files + 2 doc edits; no adapter source changes):
1. `tests/pi_t10c_pty.py` — NEW: the reusable isolated-PTY runner (stdlib `pty`; argparse
   `--bin`, `--scenario`; env-gated `PI_T10C=1`; JSON verdict + table; reusable by S3).
2. `tests/pi_t10c_fake_daemon.mjs` — NEW: scripted native-v1 fake daemon (`node:net`, JSONL log).
3. `integrations/pi/test/t10c.test.ts` — NEW: env-gated two-binary wrapper (mirrors `smoke.test.ts`).
4. `tests/test_pi_adapter_limits.py` — NEW: always-on hermetic §4.8.1 E static scan.
5. `tests/ACCEPTANCE.md` — EDIT (Mode A): dated T10c section + row #14's T10c clause.
6. `integrations/pi/README.md` — EDIT (Mode A): version/status table synchronized to verified T10c.

**Success Definition**:
- (a) Both binaries run the full scenario matrix under dual timeouts; every scenario is
      `PASS` or an honest `blocked (<reason>)` / `FAIL (<first failing step>)` — recorded with
      resolved version + stock provenance (Bolt = the Pi-Bolt ELF, JIT off).
- (b) Exactness is proven by the adapter's own contract, not screen scraping: each injected
      final yields `applied{seq}` (sent ONLY after a byte-exact full text+caret read-back), and
      the peer log shows `stop` vs `cancel` vs `lost{reason}` in the asserted ORDER.
- (c) The remapped external-editor chord produces `lost{reason:"external_action"}` BEFORE the
      fake child's launch marker (timestamp order asserted); the real system editor never runs.
- (d) §4.8.1 E static scan passes: indicator/mappings/cancel feedback render from session events
      only; NO Enter-to-send interception, audio-capture, or provider code; `registerShortcut`
      absent from index.ts (opt-in only); attribution headers present on adapted files; the
      adapter's `npm test` + `tsc --noEmit` pass with the pi-voice-stt checkout absent.
- (e) `tests/ACCEPTANCE.md` carries the T10c record and row #14 reflects T10c honestly; the pi
      README's version table matches the verified versions; system-wide dictation untouched
      (`git status --short` shows only the deliverables + research; no `voice_typing/*`).

## User Persona

**Target User**: the operator deciding whether the Pi integration is safe to opt into (PRD §7
#14: "T10a–c must pass and T10d results must be reported before claiming completion"), and
**P1.M2.T3.S3** (Neovim qualification), which reuses this task's isolated PTY runner.

**Use Case**: "If I press Start with a draft already typed, say a sentence, press Undo once, then
Stop — does EXACTLY my draft plus one undoable final sit in the editor, in both stock Pi and
stock Bolt, with nothing typed anywhere else, and does dictation die the instant I touch the
editor or fire my remapped external-editor chord?"

**Pain Points Addressed**: the prior lab (tmux + opposite-direction experimental socket) could
not carry a verdict forward (verification.md); S1's smoke proved mount/peer-roundtrip but NOT a
nonempty-draft actionable Start, real-editor Undo, sticky edit-and-return, or remap-aware
revoke-before-launch — and S4's Undo semantics are only *modeled* by a unit fixture ("real-editor
Undo qualification is T10c"). This task closes those gaps with re-runnable evidence.

## Why

- **T10c is a hard acceptance gate** (PRD §6, §7 #14; verification.md T10c row names exactly
  these checks: version/provenance, actionable Start/Stop/Cancel, exact UTF-16 text/caret and
  one Undo per final next to user edits, no edit after invalidation incl. edit-and-return,
  remapped external editor revoke-before-launch, no system fallback, non-default XDG, vector
  agreement).
- **The tmux lab is disqualified as evidence** (research F3): T10c must use an isolated PTY +
  private XDG + fake protocol server with DISPLAY/WAYLAND_DISPLAY removed and desktop tools
  excluded from PATH — a new runner, not a rerun of `pi_seam_lab.py`/`pi_wrapper_smoke.py`.
- **Stock Bolt provenance is a claim, not an assumption** (research F1, editor_apis.md):
  "installed Bolt must not stand in for an isolated genuine stock fixture if provenance
  differs" — the runner records `readlink -f`, ELF magic, and the `JIT off` version string.
- **§4.8.1 E is a shipped-code law**: the adapter may borrow only the indicator, mapping
  patterns and cancel feedback — never pi-voice-stt's audio capture, providers, or
  Enter-to-send. A static scan turns that law into a regression gate.
- **S3 depends on this runner**: verification.md says Neovim "can use isolated headless/PTY plus
  editor event barriers" — the item OUTPUT explicitly hands S3 "reusable isolated runner setup".

## What

Build the stdlib-PTY runner + scripted fake daemon + two-binary wrapper + static-scan test, run
the matrix on both binaries under dual timeouts, and record results Mode A. Observation model
(research §1): the PTY byte stream is used ONLY for indicator/warning lines (ANSI-stripped,
bounded ring buffer); text/caret exactness is proven by the adapter's verified-splice ACK and
the peer's frame log — `pyte` is not installed and screen scraping is not evidence.

### Success Criteria

- [ ] `tests/pi_t10c_pty.py` runs each binary in its own process group with an isolated
      HOME/XDG/cwd, env stripped of `DISPLAY`/`WAYLAND_DISPLAY`/`DBUS_SESSION_BUS_ADDRESS`,
      `PATH=/usr/bin:/bin`, and tears down (SIGTERM→SIGKILL pgid, peer SIGTERM, scratch rm)
      on every exit path.
- [ ] Scenario matrix executed for BOTH binaries: version/provenance; nonempty-draft pointer
      Start; two finals + one Undo each (incl. a Unicode final from the shared pad vectors);
      Stop vs Cancel; edit-and-return sticky loss; remapped external-editor revoke-before-launch;
      no-daemon Start writes nothing (PATH-shim tripwire empty).
- [ ] `tests/test_pi_adapter_limits.py` green (forbidden tokens absent; submit only observed +
      chained; headers present; `registerShortcut(` absent from index.ts; no runtime reference
      to the pi-voice-stt checkout).
- [ ] `cd integrations/pi && npm test && npx tsc --noEmit -p .` green (shared vector agreement).
- [ ] ACCEPTANCE.md T10c section + row #14 honest; pi README version table synchronized.
- [ ] No edits to adapter source, S1's harness/peer, PRD, tasks, snapshots, or `voice_typing/*`.

## All Needed Context

### Context Completeness Check

_Pass._ The research note supplies 15 verified facts with file:line (binaries + provenance, the
S1 harness and why it's disqualified, the `pyte`-absent observation model, the mock-peer surface
and the v1 wire contract/timers, `-e` loading with isolated HOME, the pointer-zone draft-safe
route, the revoke triggers, the splice/ACK contract, the §4.8.1 E scan targets, the README
version lines, ACCEPTANCE's structure, the remap mechanism, the bounds law), a complete runner
design (process model, fake-daemon script protocol, 8 scenarios with asserted evidence), the
deliverables list, prohibitions, and validation commands.

### Documentation & References

```yaml
# MUST READ — the runner design, scenario matrix, scan targets, bounds, validation.
- docfile: plan/009_ef3b49b0fc0d/P1M2T3S2/research/t10c_pty_qualification_plan.md
  why: "§0 F1-F15 verified facts. §1 ★ the runner process model (env, PTY, teardown), the
        fake-daemon script protocol, the 8 scenarios with their asserted evidence, the static
        §4.8.1 E scan. §2 deliverables. §3 bounds/prohibitions. §4 validation commands."
  section: "ALL load-bearing. §1 is the build spec."

# MUST READ — the gate definition + bounds (T10c row; Bounds and regression procedure).
- docfile: plan/009_ef3b49b0fc0d/architecture/verification.md
  why: "T10c row: tmux lab verdict cannot carry forward; isolated PTY/private XDG + fake
        protocol server; remove DISPLAY/WAYLAND_DISPLAY; exclude desktop-tool PATH; launch
        actual upstream Pi + stock non-JIT Bolt from identified binaries; the exact evidence
        list. 'Bounds': dual timeouts, process-group teardown, short socket paths, bounded
        artifacts, barriers not sleeps."
  critical: "Do NOT run pi_seam_lab.py / pi_wrapper_smoke.py as T10c evidence — hygiene source only."

# MUST READ — the API feasibility + the invocation/remap caveats.
- docfile: plan/009_ef3b49b0fc0d/architecture/editor_apis.md
  why: "§Local candidates (the exact version strings to record). §Pi and Pi-Bolt: Bolt stock
        provenance rule, 'early private-PTY smoke both binaries with stock defaults, including
        real connect/read/write/timers, mounting, remapped external action, mutation/Undo and
        lifecycle'; the invocation caveat (slash command in a nonempty draft changes/submits it
        → the pointer control is the draft-safe Start route); 'Unsupported APIs fail closed;
        record blockers before claiming support'."
  gotcha: "It 'lists version candidates only' (item RESEARCH NOTE) — versions become claims only
           when THIS task records them from the binaries it ran."

# MUST READ — the adapter under test (its own contract = the assertion vocabulary).
- docfile: integrations/pi/README.md
  why: "'Wire contract (v1)' + 'Timers' + 'failure law' (the exact warning text; no fallback);
        'Target pinning…' (eligibility refusals; the revoke trigger list incl. edit-and-return
        and the remap-aware external chord; sticky); 'Splice verification' (one insertTextAtCursor,
        full read-back, ack LAST exactly once, one undo snapshot — 'Real-editor Undo qualification
        is T10c'); 'Attribution' (§4.8.1 E borrowed/adapted/not-adopted lists); 'Install'
        (pi -e …; project-local trust); the version table lines 12-17 to synchronize."
- file: integrations/pi/index.ts
  why: "mountEditor factory (:99-165); invokeAction(:88); wireVoiceActions + the NO-default-
        registerShortcut rule (:245-247); session_start/shutdown lifecycle (:195-235)."
- file: integrations/pi/editor.ts
  why: "VOICE_BORDER_ZONES (the pointer control's fixed columns — the mouse-click target),
        onSubmitObserved/onChange chaining (:130-150 — observe + chain, never suppress),
        voiceKeybindings matcher for app.editor.external (:86-99)."
- file: integrations/pi/src/guard.ts
  why: "Revoke triggers + reasons vocabulary (user_input / external_action / …) and the
        revoke-BEFORE-delegation order (:170-175, :231-266) — the peer-log assertions."
- file: integrations/pi/src/ui/mappings.ts
  why: "Actions start|stop|cancel; registerMappings is opt-in (not called from index.ts)."

# MUST READ — the S1 real-binary harness + peer (hygiene source; do NOT edit or run as evidence).
- file: tests/pi_wrapper_smoke.py
  why: "Isolation pattern to GENERALIZE (isolated HOME/cwd/XDG, bounded wait_until, Peer class
        with wait_frame, wait_socket, teardown on every exit) — but it drives tmux; replace the
        tmux layer with a stdlib PTY (pty.fork / os.openpty + select) and drop its border-line
        screen scraping in favor of peer-log + ACK evidence."
- file: integrations/pi/test/mock-peer.mjs
  why: "The node:net UNIX-server skeleton (JSONL log, ping→pong, SIGTERM exit) to CLONE into
        tests/pi_t10c_fake_daemon.mjs with the native-v1 role added (editor-start→starting→
        listening→final→applied→pong→finishing→ended). Do not modify the original (smoke contract)."
- file: integrations/pi/test/smoke.test.ts
  why: "The env-gated two-binary wrapper pattern (binaries from env/defaults, spawnSync with
        child timeout, assert exit status) — mirror for t10c.test.ts."
- file: integrations/pi/test/mock-editor.ts
  why: "The unit fixture's undo semantics (one snapshot per programmatic op) — the REAL-editor
        T10c run must agree with what the fixture models."

# MUST READ — the docs being edited (Mode A).
- file: tests/ACCEPTANCE.md
  why: "Criteria table rows 1-13 + S1's (parallel) row #14 and 'T10a/b + generic regression gate'
        section. APPEND a dated 'T10c — Pi + stock Pi-Bolt (P1.M2.T3.S2, <date> @ <HEAD>)'
        section; update ONLY row #14's T10c clause by exact anchor."
  gotcha: "Rows are very long single lines — exact-anchor edits only; never rewrite other rows."
- file: integrations/pi/README.md   # version/status table lines 12-17 (synchronize)

# CONTEXT — the PRD law for the integration.
- docfile: PRD.md   # §4.8.1 A-E (E = reuse limits), §6 T10, §7 #14
  why: "§4.8.1 E fixes what may be borrowed (indicator, shortcut/command patterns, cancel
        feedback) and forbids audio capture, transcription providers and Enter-to-send; §6 T10c
        defines the gate; §7 #14 requires T10a-c pass + T10d reported."

# CONTEXT — the parallel CONTRACT (S1) + the consumer (S3).
- docfile: plan/009_ef3b49b0fc0d/P1M2T3S1/PRP.md
  why: "S1 lands ACCEPTANCE row #14 ('T10a/b PASS; T10c pending S2/S3; T10d pending S4') + the
        T10a/b section. THIS task consumes that row (updates its T10c clause) and shares NO files
        otherwise. If row #14 is not yet on disk, add it with the same honest shape and note the
        overlap for S1 to reconcile."
- docfile: plan/009_ef3b49b0fc0d/P1M2T3S3/PRP.md  # if present: Neovim consumer of the runner
```

### Current Codebase tree (relevant slice)

```bash
integrations/pi/               # READ (adapter under test; README edited)
├── index.ts editor.ts native-client.ts net-transport.ts protocol.ts runtime.ts session.ts
├── src/{guard,splice,target}.ts  src/ui/{indicator,mappings,feedback,session-state}.ts
├── test/{smoke.test.ts, mock-peer.mjs, mock-editor.ts, ...}   # READ: patterns to mirror
├── README.md                   # EDIT (version/status table)
└── THIRD_PARTY_NOTICES.md      # READ: attribution list for the static scan
tests/
├── pi_wrapper_smoke.py         # READ (hygiene source; tmux — NOT T10c evidence)
├── pi_t10c_pty.py              # CREATE — the isolated PTY runner (reusable by S3)
├── pi_t10c_fake_daemon.mjs     # CREATE — scripted native-v1 fake daemon
├── test_pi_adapter_limits.py   # CREATE — §4.8.1 E static scan (always on)
└── ACCEPTANCE.md               # EDIT — T10c section + row #14 clause
/home/dustin/.local/bin/{pi,pi-bolt}   # the identified binaries (Bolt → Pi-Bolt ELF, JIT off)
```

### Desired Codebase tree (what changes)

```bash
tests/pi_t10c_pty.py            # NEW  (~450 lines: env-isolated PTY, 8 scenarios, JSON verdict)
tests/pi_t10c_fake_daemon.mjs   # NEW  (~150 lines: native-v1 role + script.jsonl control)
tests/test_pi_adapter_limits.py # NEW  (~90 lines: static §4.8.1 E scan)
integrations/pi/test/t10c.test.ts  # NEW (~45 lines: env-gated two-binary wrapper)
tests/ACCEPTANCE.md             # EDIT (append T10c section; row #14 clause)
integrations/pi/README.md       # EDIT (version table rows)
# No adapter source changes; no voice_typing/* changes.
```

### Known Gotchas of our codebase & Library Quirks

```bash
# CRITICAL #1 — NO TMUX, NO DISPLAY: T10c's verdict is void if the editor runs under tmux or
#   sees DISPLAY/WAYLAND_DISPLAY (verification.md). Use a stdlib PTY (pty.fork) with env
#   stripped; PATH=/usr/bin:/bin (no wtype/ydotool/wl-copy/hyprctl/playerctl); DBUS unset.
# CRITICAL #2 — OBSERVATION MODEL (pyte is NOT installed): text/caret exactness is proven by the
#   adapter's own verified-splice ACK (`applied{seq}` is sent ONLY after a byte-exact full
#   text+UTF-16-caret read-back) + the fake daemon's frame log. The PTY byte stream is evidence
#   ONLY for indicator/warning lines (ANSI-stripped, ≤64 KiB ring). Never scrape positions.
# CRITICAL #3 — DRAFT-SAFE START: typing `/voice-start` into a NONEMPTY draft changes/submits
#   it. The nonempty-draft Start/Stop/Cancel MUST go through the editor-local POINTER border
#   control: emit the terminal mouse report (SGR `\x1b[<0;<col>;<row>M` — CONFIRM the encoding
#   Pi's TUI expects from the pinned pi-tui mouse docs at impl time) at VOICE_BORDER_ZONES'
#   fixed columns (editor.ts). Slash commands are a separate convenience case only.
# CRITICAL #4 — REMAP MECHANISM: `app.editor.external` is resolved by the KEYBINDINGS matcher
#   from the isolated HOME's settings — confirm the exact settings file name/format from the
#   pinned v1.7.0 docs (docs/keybindings.md) before writing it; do not guess. The fake external
#   editor is a script that touches a marker file; assert `lost{external_action}` is logged
#   BEFORE the marker's mtime.
# CRITICAL #5 — TEARDOWN ON EVERY EXIT: child in its own session/pgid; finally + atexit +
#   SIGINT/SIGTERM → SIGTERM pgid, join(5), SIGKILL; peer SIGTERM; scratch rm. `/tmp` is RAM:
#   mktemp -d + bounded files; the jiti cache lives in /tmp/jiti (isolated HOME keeps it clean).
# CRITICAL #6 — DUAL TIMEOUTS (AGENTS.md): GNU `timeout 600` around each binary run; the node
#   test's spawnSync child timeout 600_000; the bash tool timeout above. Never foreground the
#   daemon; never `systemctl`; never live `voicectl`.
# CRITICAL #7 — DO NOT EDIT THE S1 HARNESS/PEER OR ADAPTER SOURCE. A T10c failure that is a real
#   adapter defect is recorded as a NAMED BLOCKER for the owning task (P1.M2.T1.S*), never fixed
#   or papered over here; a stock-Bolt API gap is `blocked (<reason>)`, not a silent skip.
# CRITICAL #8 — SHORT SOCKET PATHS: Unix pathname limit ~108 bytes — mktemp -d /tmp/vt-t10c.XXXXXX
#   keeps `$XDG_RUNTIME_DIR/voice-typing/control.sock` well under it.
# CRITICAL #9 — BARRIERS NOT SLEEPS: every wait is wait_until(pred, deadline) over the peer log /
#   marker files / the PTY ring; the fake daemon is scripted via a control file so finals are
#   injected deterministically (never timed guesses).
# CRITICAL #10 — Full paths (.venv/bin/python); zsh aliases python3/pytest. The node wrapper
#   uses the repo .venv python like smoke.test.ts does.
# GOTCHA #11 — Bolt's `--version` already prints `JIT off`; also record `readlink -f` + the ELF
#   magic bytes as provenance (editor_apis.md: installed Bolt must be genuine stock).
# GOTCHA #12 — ACCEPTANCE rows are very long single lines; edit row #14's T10c clause by exact
#   unique anchor only. If S1 hasn't landed row #14 yet, add it in S1's stated shape.
```

## Implementation Blueprint

### Data models and structure

No product data models. The runner's evidence record (its JSON verdict) is the artifact:

```python
# tests/pi_t10c_pty.py — verdict record shape (emitted per binary; consumed by the ACCEPTANCE record)
Verdict = dict      # {"bin", "resolved", "version", "provenance": {"elf": bool, "jit_off": bool},
                    #  "scenarios": [{"name", "status": "pass|fail|blocked", "reason", "evidence"}],
                    #  "started", "ended", "head"}
Frame  = dict        # fake daemon log line: {"t": monotonic, "dir": "c->d|d->c", "frame": {...}}
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: CREATE tests/pi_t10c_fake_daemon.mjs (the scripted native-v1 daemon role)
  - CLONE mock-peer.mjs's node:net skeleton (usage: node pi_t10c_fake_daemon.mjs <sock> <log>).
  - ACCEPT ONE connection; parse JSONL; on `editor-start` → write `starting` → `listening
    {context_seeded: <bool>}` (log ONLY the context BYTE LENGTH, never the text) → then follow
    the control file `<scratch>/script.jsonl` (`final <text>` → `final{seq,text}` and WAIT for
    `applied{seq}` (or hold if `never-ack`); `finish` → `finishing` → `ended{reason,
    recoverable:true}` → EOF; `abort <reason>` → `ended{reason, recoverable:false}` → EOF).
  - Log every frame both directions with monotonic ms; pass through `stop`/`cancel`/`lost`
    verbatim (log them — they ARE the assertions). SIGTERM/SIGINT → exit 0.

Task 2: CREATE tests/pi_t10c_pty.py (the reusable isolated-PTY runner)
  - argparse: --bin (required), --scenario all|name (default all), --json <path>; env-gate
    PI_T10C=1 (else print usage + exit 2, like pi_wrapper_smoke.py).
  - Scratch: mktemp -d /tmp/vt-t10c.XXXXXX; subdirs home/, xdg/, cwd/, shim/; EXIT/INT/TERM
    handlers + atexit → teardown.
  - Spawn: startsid + pty.fork; child: os.setsid; os.environ = the stripped env (CRITICAL #1);
    exec `<bin> -e <repo>/integrations/pi/index.ts` in cwd/; parent keeps the master fd.
  - Peer: Popen node pi_t10c_fake_daemon.mjs; wait_socket() (clone from pi_wrapper_smoke.py).
  - PTY I/O: write keys (canonical bytes); read via select with a monotonic deadline into a
    64 KiB ring; ANSI-strip helper for indicator/warning greps.
  - Implement the 8 scenarios (research §1) as functions returning (status, reason, evidence):
    version_provenance; nonempty_draft_pointer_start; finals_and_undo (two finals + Unicode
    final; one Undo each — assert via applied ACKs and the absence of `lost`); stop_vs_cancel
    (never-ack hold; pointer Stop → `stop` frame → `ended{stopped}`; re-arm; Cancel → `cancel`
    frame → cancel-feedback line); edit_and_return_sticky (type X + Backspace → `lost
    {user_input}` arrives before any later frame; a later scripted final is never written;
    ONE warning); remapped_external_revoke_before_launch (isolated-HOME keybindings remap per
    CRITICAL #4 + fake-editor.sh marker; assert order); no_daemon_no_fallback (PATH-shim
    tripwire dir records any exec → assert empty; Start → unsupported warning, nothing typed);
    (vector agreement = the npm suite reference, Task 4).
  - Verdict: JSON + human table; exit 0 iff no `fail` (blocked is reported, not exit-nonzero,
    but listed in the summary).

Task 3: CREATE integrations/pi/test/t10c.test.ts (env-gated wrapper)
  - Mirror smoke.test.ts: gate `PI_T10C=1`; binaries from PI_T10C_BIN_UPSTREAM/PI_T10C_BIN_BOLT
    (defaults ~/.local/bin/pi, ~/.local/bin/pi-bolt); spawnSync(.venv python, [runner, --bin, b],
    {timeout: 600_000}); assert status 0 and the JSON verdict has no `fail`.

Task 4: CREATE tests/test_pi_adapter_limits.py (§4.8.1 E static scan; always on)
  - Read integrations/pi/{index,editor,native-client,net-transport,protocol,runtime,session}.ts
    + src/**/*.ts: assert forbidden tokens ABSENT (mediaDevices, getUserMedia, arecord, sox,
    ffmpeg, whisper, RealtimeSTT, OpenAI, deepgram, assemblyai, anthropic, "pi-voice-stt/" as an
    import); `registerShortcut(` ABSENT from index.ts; `onSubmit` only observed+chained in
    editor.ts (the observer calls the previous/app handler); no `handleInput` branch returns
    consumed for "\r"/"\n"; adapted files named in THIRD_PARTY_NOTICES.md carry the header.
  - Run: timeout 120 .venv/bin/python -m pytest tests/test_pi_adapter_limits.py -q.

Task 5: RUN the matrix on BOTH binaries (bounded) + the adapter suites
  - cd integrations/pi && timeout 180 npm test && timeout 120 npx tsc --noEmit -p .
    (vector agreement + type gate; pi-voice-stt checkout is absent on this machine → its passing
    proves the adapter loads without the reference).
  - timeout 600 env PI_T10C=1 .venv/bin/python tests/pi_t10c_pty.py --bin ~/.local/bin/pi --json <w>/pi.json
  - timeout 600 env PI_T10C=1 .venv/bin/python tests/pi_t10c_pty.py --bin ~/.local/bin/pi-bolt --json <w>/bolt.json
  - Classify every non-pass: FAIL (first failing step + first observed frame) vs BLOCKED (stock
    API absent — cite the doc) per CRITICAL #7; never edit the adapter to green.

Task 6: EDIT tests/ACCEPTANCE.md (Mode A) — append the T10c section
  - "## T10c — Pi + stock Pi-Bolt (P1.M2.T3.S2, <date> @ <HEAD>)": commands (verbatim),
    versions + provenance lines, per-binary scenario table (status + one-line evidence
    pointer), static-scan result, npm/tsc result, reproduction commands, named blockers.
  - Row #14: update ONLY the T10c clause (exact anchor): "T10c PASS (Pi + stock Pi-Bolt,
    isolated PTYs — <n>/<n> scenarios; blockers: <none|names>)".

Task 7: EDIT integrations/pi/README.md (Mode A) — synchronize the version/status table
  - Keep the exact version strings; add/adjust the T10c row(s): what T10c proved (nonempty-draft
    pointer Start/Stop/Cancel; exact text/caret via verified ACK; one-Undo per final incl.
    Unicode; Stop vs Cancel; sticky edit-and-return; remapped external-editor revoke-before-
    launch; no-fallback tripwire) and mark real-editor Undo as qualified (or honestly blocked).

Task 8: VALIDATE — research §4 commands; git status limited to the deliverables; scratch gone.
```

### Implementation Patterns & Key Details

```python
# The isolated child spawn (CRITICAL #1/#5/#8):
import os, pty, signal, subprocess, tempfile, time, shutil, select, re, json
SCRATCH = tempfile.mkdtemp(prefix="vt-t10c.", dir="/tmp")     # short path (socket <108B)
ENV = {"HOME": f"{SCRATCH}/home", "XDG_RUNTIME_DIR": f"{SCRATCH}/xdg", "XDG_CONFIG_HOME": f"{SCRATCH}/home/.config",
       "XDG_CACHE_HOME": f"{SCRATCH}/home/.cache", "XDG_STATE_HOME": f"{SCRATCH}/home/.local/state",
       "XDG_DATA_HOME": f"{SCRATCH}/home/.local/share", "PATH": "/usr/bin:/bin", "TERM": "xterm-256color",
       "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}          # NO DISPLAY / WAYLAND_DISPLAY / DBUS
pid, master = pty.fork()
if pid == 0:                                              # child
    os.setsid(); os.chdir(f"{SCRATCH}/cwd"); os.environ.clear(); os.environ.update(ENV)
    os.execv(BIN, [BIN, "-e", f"{REPO}/integrations/pi/index.ts"])
# parent: write keystrokes to `master`; read with select + monotonic deadline into a ring buffer.

# Evidence model (CRITICAL #2): assert on the fake daemon's frame log, not the screen:
def frame_index(log, predicate, since): ...                 # returns the index of the first matching frame
assert idx(log, lambda f: f["type"] == "applied" and f["seq"] == 1) > idx(log, lambda f: f["type"] == "final")
# Order proof for the remapped external editor (CRITICAL #4):
assert mtime(f"{SCRATCH}/editor-marker") > log_time(log, reason="external_action")

# Teardown on EVERY exit (CRITICAL #5):
def teardown():
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try: os.killpg(pid, sig)
        except ProcessLookupError: return
        time.sleep(0)  # then poll waitpid with a 5 s bound before escalating
    peer.terminate(); shutil.rmtree(SCRATCH, ignore_errors=True)
atexit.register(teardown); signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
```

### Integration Points

```yaml
CONSUMED (read-only): the adapter under test (integrations/pi/**, loaded via `pi -e`);
  mock-peer.mjs + pi_wrapper_smoke.py (patterns only); the shared pad vectors
  (tests/fixtures/editor_v1.json — exercised by the npm suite); the identified binaries.
PRODUCED: tests/pi_t10c_pty.py (reusable runner — S3 consumes), tests/pi_t10c_fake_daemon.mjs,
  integrations/pi/test/t10c.test.ts, tests/test_pi_adapter_limits.py; ACCEPTANCE T10c record +
  row #14 clause; pi README version table sync.
DOWNSTREAM: P1.M2.T3.S3 (Neovim qualification reuses the runner's PTY/env/teardown layer);
  P1.M2.T3.S4 (T10d checklist cites the T10c status); P1.M2.T4.S1 (README refresh cites versions).
DO NOT TOUCH: integrations/pi/** source (index/editor/src/*.ts), the S1 harness/peer
  (pi_wrapper_smoke.py, mock-peer.mjs, smoke.test.ts), integrations/neovim/** (S3/S5),
  voice_typing/*, config, PRD.md, tasks.json, prd_snapshot.md, .gitignore, the systemd unit.
```

## Validation Loop

### Level 1: Always-on static gates (fast, hermetic)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_pi_adapter_limits.py -q      # §4.8.1 E scan
(cd integrations/pi && timeout 180 npm test && timeout 120 npx tsc --noEmit -p .)   # vectors + types
# Expected: all green. A forbidden-token hit = a §4.8.1 E violation → BLOCKER for the owning task.
```

### Level 2: The T10c matrix on both binaries (bounded, isolated)

```bash
cd /home/dustin/projects/voice-typing
W=$(mktemp -d /tmp/t10c-run.XXXXXX); trap 'rm -rf "$W"' EXIT     # bounded scratch (RAM)
timeout 600 env PI_T10C=1 .venv/bin/python tests/pi_t10c_pty.py --bin "$HOME/.local/bin/pi"     --json "$W/pi.json"   | tail -n 120
timeout 600 env PI_T10C=1 .venv/bin/python tests/pi_t10c_pty.py --bin "$HOME/.local/bin/pi-bolt" --json "$W/bolt.json" | tail -n 120
# (bash tool timeout ≥ 660 each). Expected: per-scenario PASS; non-passes classified FAIL/BLOCKED
# with evidence — never silenced. Both JSON verdicts feed the ACCEPTANCE record.
timeout 900 env PI_T10C=1 bash -c 'cd integrations/pi && node --test test/t10c.test.ts' 2>&1 | tail -n 40
# Expected: the wrapper's single test passes for both binaries (or reports the failing one).
```

### Level 3: Hermeticity + teardown proof

```bash
ls /tmp | grep -cE 'vt-t10c\.'            # 0 — every scratch removed
pgrep -af 'integrations/pi/index.ts|pi_t10c_fake_daemon' || echo "no leftover children"   # nothing alive
ls "$HOME/.pi/agent/extensions" 2>/dev/null | grep -c voice || true   # the user's Pi untouched (0)
systemctl --user is-active voice-typing    # informational ONLY — never start/stop it
git status --short                         # ONLY the 4 new test files + ACCEPTANCE.md + pi README (+ research)
```

### Level 4: Creative & Domain-Specific

Not applicable beyond the above by design — the matrix IS the domain validation. No live desktop,
service, model, clipboard, or evdev may be exercised (verification.md Bounds; R.7).

## Final Validation Checklist

### Technical Validation
- [ ] Level 1 static gates green (§4.8.1 E scan; npm test; tsc).
- [ ] Level 2: both binaries ran the full matrix bounded; verdict JSONs captured; non-passes
      classified with evidence.
- [ ] Level 3: no leftover processes/scratch; the user's `~/.pi` untouched; git status scoped.

### Feature Validation
- [ ] Version/provenance recorded (upstream 1.7.0; Bolt = Pi-Bolt ELF, 1.3.2, JIT off).
- [ ] Nonempty-draft Start/Stop/Cancel actionable via the pointer surface; draft byte-identical.
- [ ] Exact text/caret + ONE Undo per final proven (applied ACKs; Unicode final included).
- [ ] Stop vs Cancel distinguished in the peer log; cancel feedback rendered; no post-cancel write.
- [ ] Edit-and-return sticky loss (`lost{user_input}` first; later final never written; one warning).
- [ ] Remapped external-editor revoke BEFORE launch (order asserted; fake child ran; no system editor).
- [ ] No-daemon Start writes nothing (PATH-shim tripwire empty; unsupported warning).
- [ ] ACCEPTANCE row #14 + T10c section honest; pi README version table synchronized.

### Code Quality / Scope
- [ ] No adapter/S1-harness/source edits; failures reported as named blockers (CRITICAL #7).
- [ ] Runner reusable (argparse `--bin/--scenario`, clean process/env/teardown layer) for S3.
- [ ] Scratch bounded (ring ≤64 KiB, mktemp dirs, EXIT traps); barriers not sleeps.

---

## Anti-Patterns to Avoid

- ❌ Don't run `pi_seam_lab.py`/`pi_wrapper_smoke.py` (tmux) as T10c evidence — their verdict
  cannot carry forward; use them only as hygiene/pattern sources (CRITICAL #1).
- ❌ Don't screen-scrape text/caret — the applied-ACK + peer frame log is the evidence (CRITICAL #2).
- ❌ Don't Start a nonempty draft via a typed slash command (it mutates the draft) — use the
  pointer border zone (CRITICAL #3).
- ❌ Don't guess the remap settings format or the mouse encoding — confirm from the pinned
  v1.7.0 docs at implementation time (CRITICAL #3/#4).
- ❌ Don't fix the adapter, edit the S1 peer, or skip a stock-Bolt gap silently — record
  `FAIL`/`blocked` with the first failing step (CRITICAL #7).
- ❌ Don't leave children/scratch behind, log recognition text (context length only), or run
  anything without dual timeouts (CRITICAL #5/#6).
- ❌ Don't touch `voice_typing/*`, the Neovim adapter, PRD/tasks/snapshots, or the user's `~/.pi`.
- ❌ Don't use bare python/pytest (zsh aliases); full paths under GNU timeout.

---

## Confidence Score

**8/10**. The binaries and their provenance are verified, the adapter's own contract supplies
the assertion vocabulary, the S1 harness/peer/wrapper provide concrete patterns to generalize,
and the observation model is grounded in a checked fact (no `pyte`). Residual risk (−2): (1) two
stock-TUI mechanics must be confirmed at implementation time from the pinned docs — the mouse
report encoding the pointer control expects and the isolated-HOME keybindings/remap file format;
(2) real-editor Undo/caret behavior on stock Bolt may surface an honest `blocked`/`FAIL`, which
this task must record rather than resolve — both are bounded by the runbook's confirm-first steps
and the no-edit-to-green law.

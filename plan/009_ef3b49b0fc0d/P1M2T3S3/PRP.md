# PRP — P1.M2.T3.S3: Qualify Neovim Insert behavior and isolation (T10c)

## Goal

**Feature Goal**: Execute the Neovim half of PRD §6 **T10c** (gate row
`plan/009_ef3b49b0fc0d/architecture/verification.md:10`): qualify the shipped Neovim adapter
(`integrations/neovim/`, the packaged output of P1.M2.T2.S1–S5) under the **real, identified binary
`/usr/bin/nvim` = NVIM v0.12.6**, driven in a **bounded private PTY with real typed keystrokes**
against the **scripted fake native-v1 daemon peer landed by P1.M2.T3.S2** — no tmux, no
DISPLAY/WAYLAND_DISPLAY, no desktop tools on PATH, no mic, no clipboard, no live service,
non-default XDG, shada/swap/user settings excluded — proving: Start/Stop/Cancel are actionable from
Insert in a **nonempty, modified, unsaved** buffer; each of **two finals** lands as **one undoable,
byte-exact edit with an exact byte caret** (incl. a Unicode/combining/emoji final) **next to user
edits**; **sticky** invalidation on caret move, edit-and-return, and window/buffer switch; **unsaved
external-editor-role buffer** and **second-window isolation** (nothing else touched, nothing written
to disk); no system/server fallback. Plus the **§4.8.1 E limits** verified on the shipped adapter as
an always-on static scan: **no default bindings, no `whisper-stream` child process, no model
download, no timer-driven insertion** (statusline driven by session events only); the adapter loads
and passes with **the whisper.nvim checkout absent from its runtime**, and **attribution notices**
are present for copied code.

**Deliverable** (3 new test files + 2 doc edits; no adapter source changes):
1. `tests/nvim_t10c_pty.py` — NEW: the isolated real-nvim PTY runner (env-gated `NVIM_T10C=1`;
   argparse `--bin`/`--scenario`/`--json`; JSON verdict + table).
2. `integrations/neovim/tests/t10c_wired.lua` — NEW: the fully-wired in-editor scenario script
   (real guard + client + actions + splice + statusline over the real pipe to the fake daemon).
3. `tests/test_neovim_adapter_limits.py` — NEW: always-on hermetic §4.8.1 E static scan.
4. `tests/ACCEPTANCE.md` — EDIT (Mode A): dated T10c Neovim section (version + per-scenario
   results) for P1.M2.T3.S4, + row #14's T10c clause (order-robust vs S2's edit).
5. `integrations/neovim/README.md` — EDIT (Mode A): Neovim T10c results/version (tick the
   "live-Insert proof is T10c's" checklist line with an evidence pointer).

**Success Definition**:
- (a) The identified binary runs the full scenario matrix under dual timeouts; every scenario is
  `pass` or an honest `blocked (<reason>)` / `fail (<first failing step>)`, recorded with
  `nvim --version` (`NVIM v0.12.6`) + `readlink -f` provenance.
- (b) Exactness is proven by the adapter's own contract inside the real editor, not screen
  scraping: each injected final yields `applied{seq}` (sent ONLY after a byte-exact full
  text+caret read-back), and the peer's frame log shows `stop` vs `cancel` vs `lost{reason}` in the
  asserted ORDER; the buffer text, byte caret, mode and undo steps are read via `nvim_buf_*`/
  `nvim_win_get_cursor` from inside the session and asserted by the runner.
- (c) Two finals are each removed by exactly ONE `u`, with the user's interleaved edit as its own
  undo step in between; the Unicode final's caret equals the byte length of the expected prefix.
- (d) §4.8.1 E static scan passes: no default bindings (only `<Plug>VoiceTyping*` + the
  `:VoiceTyping` command), no subprocess/download tokens, timers confined to the protocol seam
  (`client.lua`/`transport.lua`), buffer mutation confined to `splice.lua`, attribution headers
  present, notices file cites whisper.nvim `43b9317` MIT.
- (e) The session proves the whisper.nvim checkout is absent from `runtimepath`/`packpath` and
  `require("whisper")` fails, while the full scenario still passes.
- (f) No editor draft or user state is written: the draft file's bytes/mtime are unchanged, no
  swap/backup/undo/shada files exist under the isolated HOME, the desktop-tool tripwire file is
  empty, scratch is removed, no child process survives.
- (g) `tests/ACCEPTANCE.md` carries the Neovim T10c record and row #14 reflects it honestly; the
  Neovim README shows the verified version + T10c status; `git status --short` shows only the
  deliverables + research (no `voice_typing/*`, no adapter Lua, no user nvim config).

## User Persona

**Target User**: the operator deciding whether the Neovim integration is safe to opt into (PRD §7
#14: "T10a–c must pass and T10d results must be reported before claiming completion"), and
**P1.M2.T3.S4** (publishes the T10d opt-in checklist and results status from this evidence).

**Use Case**: "If I am mid-edit in an unsaved buffer, press my own mapping, say two sentences while
typing between them, press `u` once — does EXACTLY my text minus only the last final remain, is
the caret where the bytes say, does dictation die the instant I move/edit/switch windows, and does
nothing get saved, synced, typed elsewhere, or injected by a timer?"

**Pain Points Addressed**: the splice is proven only against a **thin probe guard with no socket**
(`splice_pty.lua`), the guard only headless against fakes, the statusline label only in a non-Insert
session — README defers the "live-Insert proof" to this task. No test today runs the **wired**
adapter in a real Insert session over the real pipe, proves sticky invalidation live, or proves
"nothing is written" on a real binary.

## Why

- **T10c is a hard acceptance gate** (PRD §6, §7 #14). The gate row names: identified binary +
  stock provenance, actionable Start/Stop/Cancel, exact UTF-8 text/caret and one Undo per final next
  to user edits, no edit after invalidation (incl. edit-and-return), unsaved Neovim target, no
  fallback or second-target touch, non-default XDG, vector agreement.
- **§4.8.1 E is a shipped-code law** (PRD.md:484-490): borrow only the recording-toggle mapping
  pattern and lualine/statusline presentation; never default bindings, the `whisper-stream`
  process, model downloads, or timer-driven insertion. A static scan turns the law into a gate; the
  reference checkout lives at `/home/dustin/src/whisper.nvim` on this machine, so "absent" must be
  proven structurally (F2), not assumed.
- **Only a PTY is honest for Insert** (F4): `nvim_input`/`feedkeys` do not produce a real Insert
  session; the S3-of-T2 driver recipe is verified on v0.12.6 and is generalized here.
- **S2 is the contract** (parallel): its `tests/pi_t10c_fake_daemon.mjs` is the scripted native-v1
  peer (same wire for both editors) and its runner's PTY/env/teardown layer is the pattern to
  mirror; the item INPUT explicitly names "private fixture/evidence setup from P1.M2.T3.S2".

## What

Build the isolated PTY runner + the wired in-editor script + the static scan, run the matrix on the
identified binary under dual timeouts, and record results Mode A. Observation model: the PTY byte
stream is used only for settle/answer and warning-line greps (ANSI-stripped, bounded ring); all
text/caret/mode/undo/statusline/maparg facts are read **inside** the session by the Lua script and
written as JSON rows the runner asserts; order proofs come from the peer's JSONL frame log.

### Success Criteria

- [ ] `tests/nvim_t10c_pty.py` runs nvim in its own session with isolated HOME/XDG/cwd, `PATH`
  limited to a private bin dir (nvim symlink + recording tripwire shims), env stripped of
  `DISPLAY`/`WAYLAND_DISPLAY`/`DBUS_SESSION_BUS_ADDRESS`/`EDITOR`/`VISUAL`, launched
  `-u NONE -i NONE -n` with swap/backup/shada off, and tears down (SIGTERM→SIGKILL pgid, peer
  SIGTERM, scratch rm) on every exit path.
- [ ] Scenario matrix executed: version_provenance; reference_absent_isolation; no_default_bindings;
  unsaved_target_start_stop_cancel; two_finals_individually_undoable_next_to_user_edits (Unicode
  final); sticky_invalidation (move / edit-and-return / window switch); target_and_window_isolation;
  no_fallback_tripwire; no_user_state_written.
- [ ] `tests/test_neovim_adapter_limits.py` green (§4.8.1 E); `integrations/neovim/tests/run.sh`
  still `ALL GREEN` (no existing gate regressed).
- [ ] ACCEPTANCE.md Neovim T10c section + row #14 honest; Neovim README version/status synchronized.
- [ ] No edits to adapter Lua, existing harness files, PRD, tasks, snapshots, or `voice_typing/*`.

## All Needed Context

### Context Completeness Check

_Pass._ The research note supplies 16 verified facts with file:line (binary + version, the
reference-checkout presence and the structural "absent" proof, the `/usr/bin`-only PATH trap, the
proven PTY driver recipe and its constants, what `splice_pty.lua` does and does not prove, the
socket-path resolution, S2's peer contract, the public surface and opt-in mapping path, timer and
subprocess scan results, attribution files, the README checklist line to tick, the existing gate
script, ACCEPTANCE's row #14 + S2's concurrent edit, the gate-row obligations, the caret unit), the
runner + in-editor script design with the 9 scenarios, the scan targets, bounds, and commands.

### Documentation & References

```yaml
# MUST READ — the runner/script design, scenarios, scan targets, bounds, commands.
- docfile: plan/009_ef3b49b0fc0d/P1M2T3S3/research/nvim_t10c_qualification_plan.md
  why: "§0 F1-F16 verified facts. §1 ★ the process model (env, PATH trap, argv, driver duties), the
        in-editor script's duties, the 9 scenarios with their asserted evidence, the static scan.
        §2 deliverables. §3 bounds/prohibitions (incl. the S2-peer-absent fallback). §4 commands."
  section: "ALL load-bearing. §1 is the build spec; F3 (PATH), F2 (reference absent), F14 (row #14 race)."

# MUST READ — the gate definition + bounds.
- docfile: plan/009_ef3b49b0fc0d/architecture/verification.md
  why: "Line 10 (T10c row): 'Neovim can use isolated headless/PTY plus editor event barriers; keep
        shada/swap/user settings out … launch … Neovim from identified binaries'; evidence list
        (version/provenance, actionable Start/Stop/Cancel, exact UTF-8 text/caret + one Undo per
        final next to user edits, no edit after invalidation incl. edit-and-return, unsaved Neovim
        target, no fallback/second target, non-default XDG, vector agreement). Lines 13-16 Bounds:
        process-group teardown on every exit, short private paths, bounded artifacts, barriers not
        sleeps, never the production unit/PipeWire/clipboard."
  critical: "The tmux-era Pi lab is disqualified — by extension never drive nvim under tmux."

# MUST READ — the adapter's own contract (the assertion vocabulary) + the doc being edited.
- docfile: integrations/neovim/README.md
  why: "'Compatibility' (:7-20, version line :9). 'Test suite' (:92-108 — run.sh levels). 'Target
        pinning & invalidation' (:118-203 — eligibility, seed, sticky revoke triggers incl.
        changedtick/edit_and_return, the checkpoint contract). 'Splice verification' (:204-277 —
        ONE zero-width boundary + set_text, caret inside the block, ack LAST, 'Verified on nvim
        v0.12.6', :245 names pty_undo_probe.py). 'UI pieces adapted from whisper.nvim' (:278-317).
        'Setup' (:318-404 — options command/plugs/statusline, the :VoiceTyping command, 'Opt-in
        mappings — there are NO default bindings'). 'T10c checklist' (:406-423 — the live-Insert
        line defers to THIS task)."
  gotcha: "Confirm the exact `setup{mappings=…}` entry shape from toggle.lua/setup_test.lua at
           implementation time before writing the opt-in mapping (do not guess the table schema)."

# MUST READ — the proven PTY driver (clone its terminal-handling recipe; do NOT edit it).
- file: integrations/neovim/tests/pty_undo_probe.py
  why: "The v0.12.6-verified real-PTY driver: pty.fork (child = session leader), isolated HOME +
       XDG dirs (:63-69), argv (:80-81), drain() answering Device Attributes ESC[c → ESC[?1;2c
       and CPR ESC[6n (:91-115), wait_results() barrier (:116-135), constants SETTLE_S=1.5 /
       UNDO_GAP_S=0.7 / DEADLINE_S=40 (:33-36), exit codes 0/1/3 (:17), killpg teardown (:187-192)."
  pattern: "Answer nvim's terminal queries before typing; wait on a results file the in-editor
            script writes; never trust sleeps beyond the two documented race guards."
  gotcha: "Its env inherits os.environ (:63) and uses `which nvim` — the T10c runner must build the
           env from scratch (no DISPLAY/DBUS/EDITOR) and restrict PATH (F3)."

- file: integrations/neovim/tests/splice_pty.lua
  why: "The in-editor half that already proves the SPLICE in a real PTY (sentinel `pre post USER `
       :118; state snapshot row/col/mode/tick :28-34; THIN probe guard :38-41 asserting mode=='i',
       changedtick, row/col). It is the shape to follow for state snapshots + phase machine, and
       the explicit gap T10c closes: 'no socket, no peer, not S2's guard'."
  gotcha: "It is NOT evidence of invalidation, Start/Stop/Cancel, statusline-in-Insert, or
           isolation — those are this task's wired scenarios."

# MUST READ — the adapter surface under test (read-only; the scan's targets).
- file: integrations/neovim/lua/voice_typing/init.lua
  why: "socket_path() :32-43 ($XDG_RUNTIME_DIR/voice-typing/control.sock, nil+reason when unset —
        no /tmp fallback); setup() deps :100-135 (socket_path override :135); the :VoiceTyping
        user command :161-179 (force=false refusal)."
- file: integrations/neovim/lua/voice_typing/toggle.lua
  why: "register(mappings) vim.keymap.set :71 (opt-in user mappings); <Plug>VoiceTypingToggle in
        n and i :92/:96; the four plug defs :131; dispatcher (:Toggle → Start/Stop only)."
- file: integrations/neovim/lua/voice_typing/client.lua
  why: "The only uv.new_timer in the client (:38) — protocol timers via the injectable
        {clock,set_timer,clear_timer} seam (README :77-90). on_offer → splice."
- file: integrations/neovim/lua/voice_typing/transport.lua
  why: "Real vim.uv pipe + the write-watchdog timer (:23)."
- file: integrations/neovim/lua/voice_typing/splice.lua
  why: "The ONLY module that mutates the buffer (nvim_buf_set_text) — one undoable block per
        accepted final; caret placed inside the block; mirrors integrations/pi/src/splice.ts."
- file: integrations/neovim/lua/voice_typing/guard.lua
  why: "TargetGuard — sticky revoke observers (changedtick inequality is THE signal; undo moves it;
        edit_and_return); generation law; start() on a live generation refuses."
- file: integrations/neovim/lua/voice_typing/statusline.lua
  why: "Zero timers; renders Starting/Listening/Finishing from v1 client callbacks only; header
        'PRD §4.8.1 C; P1.M2.T2.S5' (attribution scan target)."
- file: integrations/neovim/THIRD_PARTY_NOTICES.md
  why: "whisper.nvim commit 43b9317, MIT OR Apache-2.0 (MIT option), verbatim MIT text (:11-36),
        borrowed/adapted table (:37-43), NOT-adopted list incl. the whisper-stream jobstart child
        (:44-50). The static scan asserts these markers exist."

# MUST READ — the existing gate that must stay green (do not edit).
- file: integrations/neovim/tests/run.sh
  why: "Levels 1-3 incl. 2c splice_test.lua (which drives pty_undo_probe.py) and Level 3 the real
        pipe vs tests/fake_peer.py; prints `run.sh: ALL GREEN`; caller wraps ≥150 s."

# MUST READ — the parallel CONTRACT (S2) whose peer this task consumes.
- docfile: plan/009_ef3b49b0fc0d/P1M2T3S2/PRP.md
  why: "Task 1 = tests/pi_t10c_fake_daemon.mjs: node:net scripted native-v1 daemon — accepts ONE
        connection; on editor-start → starting → listening{context_seeded} (logs context BYTE
        LENGTH only) → follows `<scratch>/script.jsonl` (`final <text>` → final{seq,text} then WAIT
        applied{seq}; `finish` → finishing → ended{reason,recoverable:true}; `abort <reason>`;
        never-ack hold); logs every frame both directions with monotonic ms; passes through
        stop/cancel/lost verbatim; SIGTERM/SIGINT → exit 0. Task 2's runner is the PTY/env/
        teardown pattern (but Pi-specific: `--bin`, `pi -e`)."
  critical: "Its PATH design (`/usr/bin:/bin`) does NOT isolate nvim from desktop tools (F3) —
             reuse its env/teardown structure, NOT its PATH value."
- docfile: plan/009_ef3b49b0fc0d/P1M2T3S1/PRP.md   # row #14 shape (T10c pending S2/S3)

# MUST READ — the docs being edited (Mode A).
- file: tests/ACCEPTANCE.md
  why: "Row #14 at :47 (`**PARTIAL — T10a/b PASS (automated, hermetic); T10c/d pending**`, names
        T10c as S2/S3); S1's section at :293. APPEND a dated `## T10c — Neovim (P1.M2.T3.S3, <date>
        @ <HEAD>)` section; update row #14's T10c clause by exact anchor."
  gotcha: "S2 edits the SAME clause concurrently (CRITICAL #6). Re-read line 47 immediately before
           editing; never rewrite the row."
- file: integrations/neovim/README.md   # :9 version line; :92-108 test suite; :406-423 checklist

# CONTEXT — the PRD law.
- docfile: PRD.md   # §4.8.1 E (lines 484-490), §6 T10, §7 #14
  why: "§4.8.1 E: Neovim — borrow the recording toggle as an optional mapping pattern and the
        lualine/statusline presentation; do NOT adopt default bindings, the whisper-stream process,
        model downloads, or timer-driven insertion; local checkouts are development references
        only, never required paths; preserve license notices when copying code. Reused UI must
        keep pinned targets, one native undoable edit per accepted final, no automatic
        submission/save/clipboard use."
```

### Current Codebase tree (relevant slice)

```bash
integrations/neovim/
├── lua/voice_typing/{init,actions,client,transport,protocol,guard,target,splice,statusline,toggle}.lua  # READ (under test)
├── tests/{run.sh,run.lua,vectors.lua,fake_peer.py,pty_undo_probe.py,splice_pty.lua,*_test.lua}           # READ (patterns; run.sh = gate)
├── README.md                 # EDIT (Mode A)
└── THIRD_PARTY_NOTICES.md    # READ (scan target)
tests/
├── pi_t10c_pty.py            # (S2, parallel) pattern: env/PTY/teardown — mirror structure
├── pi_t10c_fake_daemon.mjs   # (S2, parallel) CONTRACT: the scripted native-v1 peer this task consumes
├── fixtures/editor_v1.json   # shared pad/Unicode vectors
├── nvim_t10c_pty.py          # CREATE
├── test_neovim_adapter_limits.py   # CREATE
└── ACCEPTANCE.md             # EDIT (row #14 clause + dated section)
/usr/bin/nvim                 # the identified binary (NVIM v0.12.6) — record readlink -f + version
/home/dustin/src/whisper.nvim # reference checkout EXISTS on this machine — prove absence structurally
```

### Desired Codebase tree (what changes)

```bash
tests/nvim_t10c_pty.py                      # NEW (~550 lines: private PATH, PTY, DA/CPR, scenarios, JSON verdict)
integrations/neovim/tests/t10c_wired.lua    # NEW (~400 lines: isolation asserts, opt-in mappings, phase machine, JSON rows)
tests/test_neovim_adapter_limits.py         # NEW (~110 lines: §4.8.1 E static scan)
tests/ACCEPTANCE.md                         # EDIT (append Neovim T10c section; row #14 clause)
integrations/neovim/README.md               # EDIT (version/T10c status; test-suite entry points)
# No adapter Lua changes; no voice_typing/* changes.
```

### Known Gotchas of our codebase & Library Quirks

```bash
# CRITICAL #1 — PATH TRAP: every desktop tool (wtype, ydotool, wl-copy, hyprctl, playerctl, pactl,
#   tmux) lives in /usr/bin together with nvim. `PATH=/usr/bin:/bin` (S2's value) does NOT isolate
#   nvim. Build <scratch>/bin containing ONLY a `nvim` symlink → /usr/bin/nvim plus tripwire shims
#   named for each tool (append argv to <out>/tripwire.log, exit 97); PATH=<scratch>/bin. Assert
#   the tripwire log is absent/empty at the end. Strip DISPLAY, WAYLAND_DISPLAY,
#   DBUS_SESSION_BUS_ADDRESS, EDITOR, VISUAL from the child env.

# CRITICAL #2 — REAL INSERT NEEDS A PTY: nvim_input after startinsert is dropped and headless
#   feedkeys loses keys (verified in T2.S3). Use pty.fork; the driver must answer nvim's Device
#   Attributes query (ESC[c → ESC[?1;2c) and CPR (ESC[6n) before typing (clone pty_undo_probe.py
#   :91-115). Read all text/caret/mode facts INSIDE nvim via the Lua script — never scrape the PTY.

# CRITICAL #3 — DRAFT-SAFE ACTIONS FROM INSERT: typing `:VoiceTyping start` from Insert leaves
#   Insert and is fine for the cmdline scenario, but the live-Insert Start/Stop/Cancel must use
#   USER-OWNED opt-in mappings supplied by the scenario's own `setup{mappings=…}` (there are NO
#   default bindings by law). Confirm the mappings table schema from toggle.lua/setup_test.lua
#   before writing it. The same test then proves "no default bindings" by `maparg` BEFORE the
#   opt-in setup (only <Plug>VoiceTyping* in n and i).

# CRITICAL #4 — SOCKET IS XDG-BOUND: init.socket_path() = $XDG_RUNTIME_DIR/voice-typing/control.sock
#   (no /tmp fallback). The peer binds exactly there under the short mktemp scratch (<108 bytes).
#   Do not inject a socket_path override — T10c must exercise the real resolution.

# CRITICAL #5 — THE REFERENCE CHECKOUT IS PRESENT (/home/dustin/src/whisper.nvim): "loads with the
#   checkout absent" is proven INSIDE the session — `&runtimepath`/`&packpath` contain no
#   "whisper.nvim", `package.loaded.whisper == nil`, `pcall(require, "whisper")` is false — while
#   the full scenario passes under `-u NONE --clean -i NONE -n`. Never rename or touch ~/src.

# CRITICAL #6 — ROW #14 RACE WITH S2: S2 appends `## T10c — Pi + stock Pi-Bolt …` AND edits row
#   #14's T10c clause. S3 appends its OWN `## T10c — Neovim (P1.M2.T3.S3, …)` section (at EOF, after
#   S2's if present) and updates the SAME clause order-robustly: re-read line 47 right before the
#   edit; if S2's "T10c PASS (Pi + stock Pi-Bolt…" text is already there, append "; Neovim PASS
#   (nvim v0.12.6, isolated PTY — n/n scenarios; blockers: …)" after it; if the row still says
#   "T10c/d pending", replace just that token span with the Neovim result and leave a note that S2
#   merges the Pi half. Exact-anchor edits only; rows are very long single lines.

# CRITICAL #7 — TEARDOWN ON EVERY EXIT: nvim in its own session (pty.fork makes it leader);
#   finally + atexit + SIGINT/SIGTERM → SIGTERM pgid, bounded wait, SIGKILL pgid; peer SIGTERM;
#   rmtree(scratch). Per-scenario watchdog 40 s (pty_undo_probe DEADLINE_S); GNU `timeout 300`
#   outer; bash tool timeout above. /tmp is RAM: bounded ring (≤64 KiB), bounded peer log.

# CRITICAL #8 — NO WRITES LAWFULLY ENFORCED, NOT ASSUMED: launch with `-n` (no swap) + `-i NONE`
#   (no shada) + `--cmd 'set noswapfile nobackup nowritebackup noundofile'`; draft files only under
#   scratch; at the end assert `find <scratch>/home -type f` is empty, the draft file's bytes and
#   mtime are unchanged, and no `*.sw?`, `~`, `.undo`, `shada/*` exist next to drafts. A start/stop
#   must never save, submit, or touch the clipboard (clipboard= is left empty by --clean; assert
#   `&clipboard` is empty inside the session).

# CRITICAL #9 — BARRIERS NOT SLEEPS: the Lua script writes a JSON row per phase to
#   $NVIM_T10C_RESULTS; the runner waits until the row appears (deadline-bounded). Finals are
#   injected by appending to `<scratch>/script.jsonl` (S2 peer contract) — never timed guesses.
#   Keep pty_undo_probe's two race guards (SETTLE_S after the DA answer, UNDO_GAP_S after `u`).

# CRITICAL #10 — UNDO SEMANTICS ON A REAL BINARY: each final = ONE undo block (undolevels
#   boundary + set_text in one block); a user keystroke run between finals is its OWN block.
#   Assert the exact sequence of buffer texts after each `u`: [after final2 removed] → [after
#   user's `mid ` removed] → [after final1 removed]. Undo is pressed in Normal mode (`ESC`, `u`),
#   then return to Insert with `A` only if a later step needs it; record mode each time.

# CRITICAL #11 — DO NOT EDIT THE ADAPTER OR THE EXISTING HARNESS. A failure that is a real adapter
#   defect is a NAMED BLOCKER for the owning task (P1.M2.T2.S1-S5 / P1.M3.T2.S1-S2), never fixed
#   here; a binary limitation is `blocked (<reason>)`. Existing gate `run.sh` must stay green.

# CRITICAL #12 — S2 PEER ABSENCE FALLBACK: if tests/pi_t10c_fake_daemon.mjs is not on disk when
#   this task runs, still land the static scan + the runner + the script, run the gate, and record
#   the wired scenarios as `blocked (scripted v1 peer absent — P1.M2.T3.S2)`. Do not hand-roll a
#   second daemon role inside integrations/neovim/.

# GOTCHA #13 — Full paths (.venv/bin/python); zsh aliases python3/pytest. Never bare `nvim` in the
#   runner without resolving to /usr/bin/nvim (record `readlink -f`). nvim needs no PATH entries
#   beyond itself for this scenario (no providers, no :!, no jobstart by law).
# GOTCHA #14 — nvim's caret col is a 0-based BYTE index (nvim_win_get_cursor) — "exact byte caret"
#   is directly assertable; use the shared Unicode vector (CJK + combining + emoji) from
#   tests/fixtures/editor_v1.json / tests/vectors.lua for the padding case.
```

## Implementation Blueprint

### Data models and structure

No product data models. The artifacts are evidence records:

```python
# tests/nvim_t10c_pty.py — verdict shape (one per binary; feeds the ACCEPTANCE record)
Verdict = dict   # {"bin", "resolved", "version", "scenario_rows": [{"name", "status": "pass|fail|blocked",
                 #   "reason", "evidence"}], "tripwire_hits": [...], "files_written_outside_scratch": [...],
                 #   "started", "ended", "head"}
Row    = dict    # written by t10c_wired.lua per phase: {"phase", "text", "caret": {"row","col"},
                 #   "mode", "tick", "statusline", "maps": {lhs: {mode, rhs}}, "checks": {name: bool}}
Frame  = dict    # S2 peer log line: {"t": monotonic_ms, "dir": "c->d|d->c", "frame": {...}}
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: CREATE integrations/neovim/tests/t10c_wired.lua (the in-editor scenario script)
  - HEADER: attribution-neutral test file (no borrowed code); loads via package.path to ../lua.
  - ISOLATION asserts (first row): &runtimepath/&packpath have no "whisper.nvim"; package.loaded
    .whisper == nil; pcall(require,"whisper") false; &clipboard == ""; &swapfile==0; &undofile==0;
    'modified' is true on the draft buffer; record nvim.version().
  - NO-DEFAULT-BINDINGS row (BEFORE any opt-in mapping): run require("voice_typing").setup{…} with
    default command/plugs/statusline and NO mappings; collect maparg for every n/i lhs whose lhs or
    rhs contains "VoiceTyping": assert exactly the four <Plug>VoiceTyping{Toggle,Start,Stop,Cancel}
    in n AND i, no other lhs; :VoiceTyping exists (exists(":VoiceTyping") == 2).
  - OPT-IN MAPPINGS (CRITICAL #3): re-run setup with the scenario's user mappings in Insert:
    <M-d>→Toggle, <M-s>→Stop, <M-x>→Cancel (confirm the schema from toggle.lua/setup_test.lua).
  - STATE SNAPSHOT helper (follow splice_pty.lua:28-34): line 1 text, nvim_win_get_cursor, mode,
    changedtick, nvim_eval_statusline label, maparg table → append a JSON row to
    $NVIM_T10C_RESULTS (plain string concat; no external JSON lib — nvim has vim.json: use
    vim.json.encode).
  - PHASE MACHINE driven by real keystrokes: `startinsert`; on typed sentinel `pre ` → row
    `draft`; emit rows after each of: Start key, listening (client state callback), final 1
    applied (client on_offer → splice → ack), user `mid `, final 2 applied (Unicode), `ESC u` x3
    (after each), Stop via cmdline, Cancel key, invalidation steps (Left key; X+BS; <C-w>s +
    second file), and a final `summary` row.
  - SECOND WINDOW: `:rightbelow vnew <sentinel file>` pre-filled; snapshot its text+cursor before
    and after; the second window must stay byte-identical.

Task 2: CREATE tests/nvim_t10c_pty.py (the isolated real-nvim PTY runner)
  - argparse: --bin (default /usr/bin/nvim), --scenario all|name, --json; env gate NVIM_T10C=1
    (else usage + exit 2); resolve readlink -f; capture `--version` under timeout.
  - Scratch: mktemp -d /tmp/vt-nvimc.XXXXXX; bin/ (nvim symlink + 7 tripwire shims), home/, xdg/
    {config,cache,data,state}, xdg-runtime/, cwd/, draft/COMMIT_EDITMSG (pre-populated, mtime
    recorded), out/. Teardown handlers + atexit.
  - Peer: Popen `node tests/pi_t10c_fake_daemon.mjs <xdg-runtime>/voice-typing/control.sock
    <out>/peer.jsonl`; wait_socket(); if the script is absent → CRITICAL #12 blocked path.
  - Spawn (CRITICAL #1/#2): pty.fork; child setsid + chdir cwd + env = the stripped dict; exec
    nvim -u NONE --clean -i NONE -n --cmd 'set noswapfile nobackup nowritebackup noundofile'
    -S integrations/neovim/tests/t10c_wired.lua <draft>/COMMIT_EDITMSG.
  - Driver: drain() answering DA/CPR (clone pty_undo_probe :91-115); SETTLE then type `pre `;
    write finals by appending to <scratch>/script.jsonl; wait for JSON rows with deadline 40 s
    per phase; PTY ring ≤64 KiB for warning-line greps only.
  - Assertions per scenario (research §1 #2-#9) from rows + peer log order; verdict JSON + table;
    exit 0 iff no `fail` (blocked reported in the summary).

Task 3: CREATE tests/test_neovim_adapter_limits.py (§4.8.1 E static scan; always on)
  - Read lua/voice_typing/*.lua: FORBIDDEN absent (jobstart, vim.system, io.popen, os.execute,
    systemlist, curl, wget, download, huggingface, whisper-stream, whisper_stream, `require(
    "whisper"`, `require "whisper"`); TIMERS (`uv.new_timer|timer_start|deferred_fn`) only in
    client.lua/transport.lua; BUFFER WRITES (`nvim_buf_set_text|nvim_buf_set_lines`) only in
    splice.lua; statusline.lua + toggle.lua contain no `nvim_buf_set`; `vim.keymap.set(` in
    toggle.lua only with a `<Plug>VoiceTyping` literal or inside register(); init.lua registers
    exactly one user command; attribution: statusline.lua + toggle.lua carry an S5/§4.8.1 header;
    THIRD_PARTY_NOTICES.md contains "whisper.nvim", "43b9317", "MIT License".
  - Run: timeout 120 .venv/bin/python -m pytest tests/test_neovim_adapter_limits.py -q.

Task 4: RUN the existing gate + the scan (bounded)
  - timeout 150 integrations/neovim/tests/run.sh   → must print `run.sh: ALL GREEN`.
  - timeout 120 .venv/bin/python -m pytest tests/test_neovim_adapter_limits.py -q → green.

Task 5: RUN the matrix on the identified binary (bounded, isolated)
  - W=$(mktemp -d /tmp/t10c-nvim.XXXXXX); trap 'rm -rf "$W"' EXIT
  - timeout 300 env NVIM_T10C=1 .venv/bin/python tests/nvim_t10c_pty.py --bin /usr/bin/nvim
    --json "$W/nvim.json" | tail -n 80   (bash tool timeout ≥ 360)
  - Classify every non-pass: FAIL (first failing step + first observed row/frame) vs BLOCKED
    (binary/API/peer limitation — cite the doc or the missing S2 artifact). Never edit to green.

Task 6: EDIT tests/ACCEPTANCE.md (Mode A) — append the Neovim T10c section
  - `## T10c — Neovim (P1.M2.T3.S3, <date> @ <HEAD>)`: commands (verbatim), version + provenance
    (NVIM v0.12.6, readlink -f, LuaJIT), per-scenario table (status + one-line evidence pointer),
    static-scan result, run.sh result, tripwire/no-write proof, reproduction commands, named blockers.
  - Row #14 (CRITICAL #6): re-read line 47; update ONLY the T10c clause.

Task 7: EDIT integrations/neovim/README.md (Mode A) — synchronize version/status
  - Compatibility: keep "verified live on nvim v0.12.6"; add "T10c (isolated PTY, real Insert):
    <n>/<n> scenarios PASS on NVIM v0.12.6 — see tests/ACCEPTANCE.md".
  - Test suite: add the two entry points (`NVIM_T10C=1 … tests/nvim_t10c_pty.py`,
    `pytest tests/test_neovim_adapter_limits.py`).
  - T10c checklist: tick "live-Insert proof" with the evidence pointer (or honestly `blocked`).

Task 8: VALIDATE — research §4 commands; hermeticity checks; git status scoped to deliverables.
```

### Implementation Patterns & Key Details

```python
# The isolated nvim spawn (CRITICAL #1/#2/#7/#8):
import os, pty, signal, tempfile, shutil, time
SCRATCH = tempfile.mkdtemp(prefix="vt-nvimc.", dir="/tmp")          # short path; RAM-backed → bounded
BIN = f"{SCRATCH}/bin"; os.mkdir(BIN); os.symlink("/usr/bin/nvim", f"{BIN}/nvim")
for tool in ("wtype","ydotool","wl-copy","hyprctl","playerctl","pactl","tmux"):   # tripwire shims
    write_shim(f"{BIN}/{tool}", f'#!/bin/sh\necho "{tool} $*" >> "{SCRATCH}/out/tripwire.log"; exit 97\n')
ENV = {"HOME": f"{SCRATCH}/home", "XDG_CONFIG_HOME": f"{SCRATCH}/xdg/config", "XDG_CACHE_HOME":
       f"{SCRATCH}/xdg/cache", "XDG_DATA_HOME": f"{SCRATCH}/xdg/data", "XDG_STATE_HOME":
       f"{SCRATCH}/xdg/state", "XDG_RUNTIME_DIR": f"{SCRATCH}/xdg-runtime", "PATH": BIN,
       "TERM": "xterm-256color", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
       "NVIM_T10C_RESULTS": f"{SCRATCH}/out/results.jsonl", "NVIM_T10C_DRAFT": DRAFT}
# NO DISPLAY / WAYLAND_DISPLAY / DBUS_SESSION_BUS_ADDRESS / EDITOR / VISUAL
pid, master = pty.fork()
if pid == 0:                                   # pty.fork already made the child the session leader
    os.chdir(f"{SCRATCH}/cwd"); os.environ.clear(); os.environ.update(ENV)
    os.execv(f"{BIN}/nvim", ["nvim", "-u", "NONE", "--clean", "-i", "NONE", "-n",
             "--cmd", "set noswapfile nobackup nowritebackup noundofile",
             "-S", f"{REPO}/integrations/neovim/tests/t10c_wired.lua", DRAFT])

# Evidence model: rows written INSIDE nvim + the peer frame log; PTY bytes only for queries/warnings.
def wait_row(phase, timeout=40.0): ...          # poll results.jsonl for {"phase": phase}
def frame_idx(pred, since=0): ...               # index into peer.jsonl (monotonic order)
assert frame_idx(lambda f: f.get("event") == "applied") > frame_idx(lambda f: f.get("event") == "final")
assert rows["after_u1"].text == EXP_AFTER_FINAL2_REMOVED       # ONE undo removes exactly final 2
assert rows["after_u2"].text == EXP_AFTER_USER_EDIT_REMOVED    # the next undo removes the user's edit
assert rows["final2"].caret.col == len(EXPECTED_PREFIX.encode())   # byte caret (0-based)

# Teardown on EVERY exit (CRITICAL #7):
def teardown():
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try: os.killpg(pid, sig)
        except ProcessLookupError: break
        waitpid_bounded(5.0)
    peer.terminate(); shutil.rmtree(SCRATCH, ignore_errors=True)
atexit.register(teardown)
```

### Integration Points

```yaml
CONSUMED (read-only): integrations/neovim/lua/voice_typing/*.lua (loaded by the real nvim via
  package.path); tests/pi_t10c_fake_daemon.mjs (S2 contract — the scripted native-v1 peer);
  tests/pi_t10c_pty.py (S2 — env/PTY/teardown PATTERN only); tests/fixtures/editor_v1.json +
  integrations/neovim/tests/vectors.lua (Unicode vectors); pty_undo_probe.py/splice_pty.lua
  (recipe only); /usr/bin/nvim (identified binary).
PRODUCED: tests/nvim_t10c_pty.py, integrations/neovim/tests/t10c_wired.lua,
  tests/test_neovim_adapter_limits.py; ACCEPTANCE Neovim T10c record + row #14 clause; Neovim
  README version/status sync.
DOWNSTREAM: P1.M2.T3.S4 (T10d checklist cites the Neovim T10c status); P1.M2.T4.S1 (README
  refresh cites the verified nvim version); T10d "unsaved Neovim edits then return to Pi" builds on
  the unsaved-target scenario.
DO NOT TOUCH: integrations/neovim/lua/**, integrations/neovim/tests/{run.sh,run.lua,fake_peer.py,
  pty_undo_probe.py,splice_pty.lua,*_test.lua,vectors.lua}, integrations/pi/**, tests/pi_* (S2's
  files), voice_typing/*, config, PRD.md, tasks.json, prd_snapshot.md, .gitignore, ~/src, user nvim
  config (~/.config/nvim).
```

## Validation Loop

### Level 1: Always-on static + existing gates (fast, hermetic)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_neovim_adapter_limits.py -q      # §4.8.1 E scan
timeout 150 integrations/neovim/tests/run.sh                                      # existing gate → "run.sh: ALL GREEN"
# (bash tool timeout ≥ 200). A forbidden-token hit = a §4.8.1 E violation → BLOCKER for the owning task.
```

### Level 2: The T10c matrix on the identified binary (bounded, isolated)

```bash
cd /home/dustin/projects/voice-typing
W=$(mktemp -d /tmp/t10c-nvim.XXXXXX); trap 'rm -rf "$W"' EXIT
timeout 300 env NVIM_T10C=1 .venv/bin/python tests/nvim_t10c_pty.py --bin /usr/bin/nvim --json "$W/nvim.json" | tail -n 80
# (bash tool timeout ≥ 360). Expected: per-scenario PASS with evidence; non-passes classified
# FAIL/BLOCKED with the first failing step — never silenced. The JSON verdict feeds ACCEPTANCE.
```

### Level 3: Hermeticity + teardown proof

```bash
ls /tmp | grep -cE 'vt-nvimc\.'                              # 0 — scratch removed
pgrep -af 't10c_wired|pi_t10c_fake_daemon' || echo "no leftover children"
ls -la ~/.config/nvim 2>/dev/null | head -3; git check-ignore -q x; echo "user config untouched (never written)"
systemctl --user is-active voice-typing                       # informational ONLY — never start/stop
git status --short                                            # ONLY the 3 new test files + ACCEPTANCE.md + neovim README (+ research)
```

### Level 4: Creative & Domain-Specific (the matrix IS the domain validation)

```bash
# Reproduce the undo law by hand from the recorded rows (one final = one undo step):
python3 - <<'EOF'
import json,sys
rows=[json.loads(l) for l in open(sys.argv[1])]
for k in ("final1","user_mid","final2","after_u1","after_u2","after_u3"):
    r=rows[-1]["checks"].get(k); print(k, "OK" if r else "MISSING")
EOF
# No live desktop, service, model, clipboard, or evdev is exercised (verification.md Bounds; R.7).
```

## Final Validation Checklist

### Technical Validation
- [ ] Level 1: static scan green; `run.sh` ALL GREEN.
- [ ] Level 2: identified binary ran the full matrix bounded; verdict JSON captured; non-passes
      classified with evidence.
- [ ] Level 3: no leftover processes/scratch; user config and `~/src` untouched; git status scoped.

### Feature Validation
- [ ] Version/provenance recorded (NVIM v0.12.6, LuaJIT, `readlink -f /usr/bin/nvim`).
- [ ] Start/Stop/Cancel actionable from Insert in a nonempty modified unsaved buffer (opt-in
      mappings; `:VoiceTyping` for the cmdline case); Stop vs Cancel distinguished in the peer log.
- [ ] Two finals each removed by exactly ONE `u`; the user's interleaved edit is its own step;
      Unicode final with exact byte caret; `applied{seq}` ACKs in order.
- [ ] Sticky invalidation live: caret move, edit-and-return, window switch each produce
      `lost{reason}` BEFORE the next frame; later final never written; one warning; no auto re-pin.
- [ ] Second window/file byte-identical; draft file bytes + mtime unchanged; no swap/backup/undo/
      shada under the isolated HOME; `&clipboard` empty.
- [ ] No-daemon Start writes nothing (tripwire log empty; one unsupported warning).
- [ ] Reference checkout absent from runtime (structural proof) while the scenario passes.
- [ ] ACCEPTANCE row #14 + Neovim T10c section honest; Neovim README version/status synchronized.

### Code Quality / Scope
- [ ] No adapter/existing-harness/source edits; failures reported as named blockers (CRITICAL #11).
- [ ] Scratch bounded; barriers not sleeps; dual timeouts everywhere; teardown on every exit.
- [ ] Logs carry context LENGTH only — never seed/final text beyond the assertion vectors.

### Forbidden-Operations Compliance
- [ ] `integrations/neovim/lua/**`, `voice_typing/*`, `tests/pi_*` (S2's) NOT modified.
- [ ] `PRD.md`, `**/tasks.json`, `**/prd_snapshot.md`, `.gitignore` NOT modified.
- [ ] S2's ACCEPTANCE section/row edit NOT overwritten (append + exact-anchor clause edit only).

---

## Anti-Patterns to Avoid

- ❌ Don't drive nvim under tmux or with `nvim_input`/headless `feedkeys` and call it an Insert
  proof — only PTY keystrokes are honest (CRITICAL #2).
- ❌ Don't reuse S2's `PATH=/usr/bin:/bin` for nvim — it leaves every desktop tool reachable
  (CRITICAL #1).
- ❌ Don't screen-scrape text/caret — rows read inside nvim + the peer frame log are the evidence.
- ❌ Don't add default bindings or a timer in the scenario to "make it work" — the opt-in mappings
  are the scenario's user config; a needed timer would be an adapter defect → BLOCKER.
- ❌ Don't rename/hide `~/src/whisper.nvim` to fake absence — assert the runtime facts instead.
- ❌ Don't fix the adapter, edit `fake_peer.py`/`pty_undo_probe.py`/`run.sh`, or skip a gap
  silently — record `fail`/`blocked` with the first failing step (CRITICAL #11/#12).
- ❌ Don't let nvim write anything: no swap/backup/undo/shada, no `:w`, drafts only under scratch;
  assert it (CRITICAL #8).
- ❌ Don't rewrite ACCEPTANCE row #14 or clobber S2's section — re-read, exact-anchor, append
  (CRITICAL #6).
- ❌ Don't use bare python/pytest; full paths under GNU timeout with the bash tool timeout above.

---

## Confidence Score

**8/10**. The binary and version are verified, the PTY driver recipe is proven on this exact nvim
build, the adapter's own contract supplies the assertion vocabulary, the socket path and the
opt-in mapping path are located, the static-scan surface is pre-scanned (0 subprocess hits; timers
confined to two files), the PATH trap and the reference-checkout presence are known and designed
around, and the S2 peer contract is explicit. Residual risk (−2): (1) the exact `setup{mappings}`
schema and real-binary undo/caret behavior at the keystroke level must be confirmed at
implementation time and may surface an honest `fail`/`blocked` that this task records rather than
resolves; (2) dependence on S2's `pi_t10c_fake_daemon.mjs` landing — bounded by the CRITICAL #12
fallback that still ships the scan, the runner, the script, and an honest record.

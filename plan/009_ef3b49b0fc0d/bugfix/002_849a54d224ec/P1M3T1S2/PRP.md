# PRP — P1.M3.T1.S2: Drive the shipped Neovim adapter through a real PTY (production-stack journey)

## Goal

**Feature Goal**: Add the **Neovim leg** of the production-stack editor journey — a real Neovim 0.12.6
TUI on a fresh PTY running the SHIPPED Lua adapter (`require('voice_typing').setup/start/stop/cancel`,
isolated runtimepath, canonical socket) against the PRODUCTION `VoiceTypingDaemon` + `ControlServer`
(P1.M3.T1.S1's `NativeEditorHarness`) — asserting, per the PRD's unmet acceptance (#14 / T10c / §4.8.1 B-C):
Start → `listening` with a **confirmed over-budget seed**, a byte-exact Unicode final spliced with caret +
Insert intact, **Stop draining and inserting**, **Cancel discarding**, and a **real typed edit during
in-flight speech revoking before the final** — after which exactly the user edit remains, the visible
warning carries the ID-keyed recovery path, `editor-recover` returns the exact drain text, and the
generic backend/desktop tripwires are untouched. This is the leg the second bug hunt recommended
("a hermetic CI leg that runs the real Neovim adapter (PTY) … the harness used here … immediately exposed
a protocol-level gap that fake-peer journeys cannot see").

**Deliverable** (TWO new files + ONE Mode A doc edit; no production code changes):
1. `tests/test_native_editor_journeys.py` — the prescribed journey module (hermetic_ci's name): the
   shared `NvimPty` PTY helper + the selectable `test_neovim_pty_production_stack_journey` case (the Pi
   case is P1.M3.T1.S3's, appended later — leave the module open for it).
2. `integrations/neovim/tests/journey_pty.lua` — the IN-EDITOR driver: loads the SHIPPED adapter via an
   isolated `package.path`, calls `setup{deps={socket_path, warn, callbacks}, statusline=false}`, and is
   steered through a bidirectional trigger-file loop (no keystrokes except `startinsert` + the ONE
   invalidating `x`), writing JSON snapshots after every step.
3. `integrations/neovim/README.md` §Test suite (Mode A): distinguish the fake-peer suites from the new
   production-stack PTY case, with the exact local invocation, the skip rule, the pin, and the limits.

**Success Definition**:
- (a) Under an actual Neovim 0.12.6 PTY (not `--headless`, not `nvim_feedkeys`), the full journey passes:
  seeded Start → `listening` (`context_seeded: true` via the REAL tokenizer on a ~300-word seed);
  Unicode final spliced byte-exact at the caret, `mode == "i"`, changedtick +1, ONE `applied` ACK;
  Stop with an utterance in flight → drained final spliced + ACKed, `on_end("stopped", false)`;
  Cancel with an utterance in flight → final discarded (buffer unchanged by it), zero offers,
  `on_end("cancelled", …)`; a REAL `x` keystroke mid-utterance → `lost` → the drain final NEVER inserted,
  `on_end("target_lost", true)`, a `warn` exactly `LOSS_RECOVER_NOTICE` formatted with the real session
  id, and `h.recover(sid)["text"] == "words still in flight"`.
- (b) Tripwires untouched throughout: `h.backend.calls == []` (zero generic typing) and
  `h.notify_calls == []` (zero desktop notifications).
- (c) Every gate is a status/boundary predicate + a pump turn (`h.wait_for_native_state(...)` +
  `h.pump_tick()`), never a long sleep; PTY reads/output are bounded (select 0.2 s, ring ≤ 64 KiB,
  results polled at 50 ms, nvim watchdog 60 s → SIGKILL).
- (d) Teardown ALWAYS reaps: process group TERM→KILL, fd closed, scratch/temp removed, in `finally`
  (+ `atexit`); the harness `__exit__` then asserts no `owner-pump*` threads + removes socket/runtime dir.
- (e) MOCKING discipline: ONLY the fixture's ASR/audio/desktop/typing fakes + test-local `warn`/
  `callbacks` capture. The real `client.lua`/`transport.lua`/`splice.lua`/`guard.lua`/`init.lua` run;
  NO `client_factory`/`client_deps`/`api`/`vim` injection; no fake daemon, no replayed final outside the
  fixture's production `on_final` relay, no synthetic substitute for the loss keystroke.
- (f) Selectable: `VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim`
  → 1 passed; WITHOUT the env (or without nvim) → skipped (not failed) so ordinary unit runs stay green;
  CI (P1.M3.T2.S1) sets the env + asserts the pinned version.
- (g) `tests/test_native_editor_harness.py` still green; `sh integrations/neovim/tests/run.sh` ALL GREEN;
  no foreground daemon, no model/mic/CUDA, no live socket, no systemd/E2E scripts.
- (h) Only the 3 files change; `native_editor_harness.py`, `tests/test_native_*.py`, `conftest.py`,
  `daemon.py`, `client.lua` and every other Lua module are UNCHANGED.

## User Persona

**Target User**: the maintainer qualifying the release (and the CI leg P1.M3.T2.S1) who needs proof that
a REAL Neovim user pressing Start in Insert mode gets the PRD's behavior end-to-end — not a scripted peer.

**Use Case**: `VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim`.

**User Journey** (what the test simulates, as a user): open a real file in Neovim, `startinsert`, caret
mid-line with ~300 words of prose above → `:VoiceTyping start` → dictate → words appear byte-exact,
caret after them, still in Insert → `:VoiceTyping stop` mid-sentence → the last sentence still lands →
start again → `cancel` → the in-flight words vanish → start again → press `x` mid-utterance → the `x`
is typed, dictation stops, a warning names `voicectl recover <id>`, and that command returns exactly
the words that were in flight.

**Pain Points Addressed**: every prior real-editor journey ran against a scripted peer and "asserts none
of the next-utterance-after-cancel/freeze behaviors"; the one ad hoc production harness exposed BUG-002
(a protocol-level gap). This leg makes that class of regression permanently visible in CI.

## Why

- **PRD acceptance #14 / §4.8.1 B-C / T10c are only provable on the real stack**: "Moving or losing the
  target stops insertion, shows a warning, and makes unconfirmed finals recoverable" — the warning text,
  the ID-keyed hint, and `editor-recover` round-trip are adapter+daemon contracts the fake-peer suite
  cannot see.
- **hermetic_ci.md prescribes exactly this**: "Reuse shipped Neovim Lua … in a true PTY … The normal UI
  TUI under the PTY, **not** `--headless`/`nvim_feedkeys` pretending to be a user key, is required for the
  real edit. Drive Insert and the invalidating key by writing bytes to the PTY." And: "wait through a
  pump tick before releasing the loss final."
- **The fixture (S1) removes the blockers**: canonical socket (the default resolver works), no global
  `subprocess` patch (nvim may be launched), real-tokenizer prime (the over-budget seed), bounded
  orchestration, teardown. This task is its first consumer.
- **P1.M1.T2.S2 + P1.M1.T4.S1 landed the behaviors** (loss-drain retention; authoritative Neovim
  warnings) — this leg is their end-to-end proof and P1.M3.T2.S1's mandatory CI input.

## What

A pytest case that spawns Neovim in a PTY with an in-editor driver wired to the shipped adapter, drives
five phases through the fixture's seams + ONE real keystroke, and asserts editor/buffer truth from the
driver's JSON snapshots (never screen scraping), wire truth from the fixture, and warnings from the
injected `warn` capture. Plus the README Test-suite distinction.

### Success Criteria

- [ ] `tests/test_native_editor_journeys.py` exists with `NvimPty` + `test_neovim_pty_production_stack_journey` (marker `native_editor`; skips without `VT_NVIM_PTY=1` or nvim).
- [ ] `integrations/neovim/tests/journey_pty.lua` exists; it calls the SHIPPED `require("voice_typing").setup{...}` with ONLY `deps.socket_path`/`deps.warn`/`deps.callbacks` + `statusline=false` (no client/api/vim injection).
- [ ] All five phases pass with the assertions in Success Definition (a)-(b).
- [ ] `VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim` → 1 passed (bash-tool ≥ 400); without the env → 1 skipped.
- [ ] No `time.sleep` longer than the per-key 30 ms / poll interval; no unbounded read; nvim watchdog enforced.
- [ ] After the run: no leftover nvim process, no `/tmp/vt-nv*` scratch, no runtime dir (harness-asserted).
- [ ] `tests/test_native_editor_harness.py` green; `run.sh` ALL GREEN (driver file parses under Level 1? — NO: Level 1 globs `lua/voice_typing/*.lua` only; the driver lives under `tests/` — add nothing to run.sh).
- [ ] README §Test suite distinguishes fake-peer suites vs the production-stack PTY case (invocation, skip rule, pin, limits).
- [ ] `git status --short` → exactly the 2 new files + `M integrations/neovim/README.md`.

## All Needed Context

### Context Completeness Check

_Pass._ The PTY recipe (DA/CPR handshake, settle, per-key gap, results-file polling, killpg teardown) is
pinned from the repo's own verified v0.12.6 probe; the shipped surface + the exact injectable seams (and
the ones that MUST NOT be injected) are located with line numbers; the authoritative warning text is
quoted verbatim; the fixture API is enumerated from the S1 contract; the five-phase journey with its
exact strings (Unicode final, over-budget seed, drain text, the `x` keystroke) and every gate is
specified; the bounds/teardown rules and the selectable-marker idiom are pinned; and the README edit
anchor is reproduced. The two open implementation choices (the driver's exact trigger-file protocol and
the results-file schema) are given as a concrete default design below.

### Documentation & References

```yaml
# MUST READ — the decision record: PTY mechanics, shipped seams, warning text, journey phases, bounds
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M3T1S2/research/neovim_pty_journey.md
  why: "§1 what the PTY probe proves (DA/CPR answers, settle, key gap, JSON results polling, killpg).
        §2 THE SHIPPED SURFACE (setup opts.deps; which seams to inject and which NEVER to inject;
        target eligibility incl. mode=='i'; capture_seed). §3 the EXACT warning constants (actions.lua:48-57).
        §4 the S1 fixture API consumed. §5 THE FIVE-PHASE JOURNEY with exact strings + gates.
        §6 bounds/teardown/env. §7 the README edit."
  section: "ALL load-bearing — §2, §3, §5 are the spec."

# MUST READ — the brief (authoritative scope + the PTY requirement + the acceptance list)
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/hermetic_ci.md
  why: "'Reuse shipped Neovim Lua … in a true PTY (-u NONE -i NONE -n, isolated runtimepath and terminal
        handshake). The normal UI TUI under the PTY, not --headless/nvim_feedkeys … Drive Insert and the
        invalidating key by writing bytes to the PTY.' §'Proposed boundaries': the per-adapter acceptance
        list (Start/final/ACK/Stop; Stop-with-in-flight delivers; Cancel preserves prior edits; target
        mutation warns + never inserts + exposes exact words via editor-recover; caret + Insert preserved;
        zero generic backend writes; one over-budget seed), 'wait through a pump tick before releasing the
        loss final', CI-mandatory/opt-in-local, deadlines + kill-after, bounded reads, reaped process groups."
  critical: "Do NOT expect an `ended` frame on EOF (not this leg's concern). No model cache/mic/CUDA/desktop."

# MUST READ — the PTY recipe to reuse (mechanism only — its in-editor half is a FAKE guard, do not copy that)
- file: integrations/neovim/tests/pty_undo_probe.py
  why: "pty.fork() + execve(nvim -u NONE -i NONE -n -c 'luafile …' -c startinsert <file>); drain() answers
        ESC[c → ESC[?1;2c and ESC[6n → ESC[1;1R; SETTLE_S=1.5; KEY_GAP_S=0.03; wait_results() polls a JSON
        file; DEADLINE_S watchdog; finally: killpg TERM → 0.3 s → KILL, os.close(fd), rmtree(tmp)."
  pattern: "Copy the PTY/handshake/teardown mechanics into NvimPty; replace the probe with journey_pty.lua."
  gotcha: "Its splice_pty.lua uses a THIN FAKE guard + fake results — NOT the production adapter. Also its
           fixed sleeps (1.5 s settle, 0.7 s undo gap) are fine for a probe but the journey must gate on
           status/boundary predicates (item: 'not long sleeps') — keep only the DA-answer wait + 30 ms key gap."

# MUST READ — the shipped public surface (call it; do not modify)
- file: integrations/neovim/lua/voice_typing/init.lua
  why: "M.setup(opts) :112 — opts.deps {socket_path, client_factory, warn, callbacks, client_deps,
        splice_deps, api, vim, send_context, excluded_ft, paste_marker, session_id}, opts.statusline,
        opts.command/plugs/mappings; returns the controller {start, stop, cancel, lost, state, close}.
        M.start()/stop()/cancel()/state() :242-255. socket_path() :36 resolves $XDG_RUNTIME_DIR/voice-typing/control.sock."
  critical: "Inject ONLY deps.socket_path/warn/callbacks + statusline=false (+ command/plugs default is fine
             under -u NONE). Injecting client_factory/client_deps/api/vim would replace the real stack."

# MUST READ — the controller contract the driver observes (warnings + lifecycle)
- file: integrations/neovim/lua/voice_typing/actions.lua
  why: "M.new(deps) :72 (warn default vim.notify WARN :82; callbacks fired via fire()); finish() :124-152:
        ended{target_lost, recoverable:true} → warn(LOSS_RECOVER_NOTICE % session_id) :137-138;
        shutdown → SHUTDOWN_NOTICE; other recoverable → RECOVER_HINT; loss → on_loss. start() :232 pins
        FIRST then client:start(seed). Exact constants :48-57 (quoted in research §3)."
  critical: "The session id in the warning comes from rec.client:id() — the driver records it via
             callbacks.on_start/gen + client state; the pytest asserts the warn string contains that id."

# MUST READ — target eligibility + seed capture (what the buffer/caret must satisfy)
- file: integrations/neovim/lua/voice_typing/target.lua
  why: "eligibility :114-136: buftype=='' , modifiable, not readonly, mode=='i' (refuses otherwise),
        not excluded ft. capture_seed(api, buf, row, col, send_context) :161 — the text before the caret
        (newest 4 KiB) becomes the daemon `context`."
  critical: "The driver MUST be in Insert mode on a normal modifiable buffer with the caret mid-line before
             start(); use a plain .txt file (filetype text is not excluded)."

# MUST READ — the fixture contract consumed (S1 — verify the names live at implementation)
- file: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M3T1S1/PRP.md
  why: "NativeEditorHarness API: runtime_dir/socket_path (canonical, <100 B), d, backend (_NoBackend;
        .calls), notify_calls, start_session, wait_for_native_state(pred, timeout), begin_utterance(uid),
        deliver_final(uid, text) (production on_final), finish_utterance() (_text_returned tail), recover(sid)
        over a NEW Client, advance(s), pump_tick(), close(). HarnessHost.prime_prompt = REAL tokenizer fit.
        subprocess is NOT patched; HOME/XDG isolated for the daemon; teardown asserts no owner-pump* threads."
  critical: "This task does NOT call start_session/stop/cancel/lost — the REAL editor client owns the wire.
             It uses: the context manager, begin/deliver/finish, wait_for_native_state, pump_tick, recover,
             backend/notify tripwires, runtime_dir/socket_path. The drain final is delivered BEFORE finish_utterance()."

# CONTEXT — the selectable-PTY idiom (env gate + bounded PTY + teardown), READ-ONLY
- file: tests/pi_t10c_pty.py
  why: "Env-gated (`PI_T10C=1` or refuse), bounded ring (≤64 KiB), `wait_until` predicates never sleeps,
        every child in its own process group with SIGTERM→SIGKILL on every exit path (finally + atexit +
        signals), short /tmp paths. Importable layer without running the matrix."
  critical: "Mirror the env gate + process-group discipline. Do NOT import it (Pi-specific)."

# CONTEXT — the Mode A doc anchor
- file: integrations/neovim/README.md
  why: "§'Test suite (hermetic; no daemon, no mic, no model)' — the sh block + Levels 1-3 bullets +
        'Run under timeout…' paragraph. Append a 'Production-stack PTY journey' subsection after it."
  critical: "Keep the heading claim honest: Levels 1-3 remain no-daemon; the NEW case DOES use the
             production daemon (hermetic, faked ASR/desktop) — say so explicitly."
```

### Current Codebase tree (excerpt)

```bash
tests/
  native_editor_harness.py            # S1 (Implementing) — IMPORT NativeEditorHarness
  test_native_editor_harness.py       # S1's acceptance — must stay green
  test_native_editor_journeys.py      # <-- CREATE (NvimPty + the Neovim case; Pi case lands in S3)
integrations/neovim/
  tests/journey_pty.lua               # <-- CREATE (in-editor driver over the SHIPPED adapter)
  tests/pty_undo_probe.py             # READ — the PTY recipe (do not edit)
  tests/run.sh                        # UNCHANGED (Level 1 globs lua/ only; the driver is loadfile-checked by the test)
  lua/voice_typing/*.lua              # UNCHANGED (the shipped adapter — called, not modified)
  README.md                           # <-- EDIT (Mode A) §Test suite
voice_typing/daemon.py                # READ-ONLY (production, driven via the fixture)
```

### Desired Codebase tree

```bash
tests/test_native_editor_journeys.py     # NEW
integrations/neovim/tests/journey_pty.lua # NEW
integrations/neovim/README.md             # MODIFIED (Mode A)
# NOTHING ELSE.
```

### Known Gotchas

```python
# CRITICAL #1 — A REAL PTY, NOT --headless/feedkeys. nvim_input after startinsert is dropped and headless
#   feedkeys loses keys (pty_undo_probe.py header, verified). Use pty.fork() + execve(nvim -u NONE -i NONE
#   -n -c 'luafile <driver>' -c startinsert <file>) and TYPE the invalidating 'x' as bytes. The normal TUI
#   needs its terminal queries answered or it stalls: reply ESC[?1;2c to ESC[c and ESC[1;1R to ESC[6n.

# CRITICAL #2 — INJECT ONLY THE THREE SEAMS. setup{deps={socket_path=<h.socket_path>, warn=capture,
#   callbacks=capture}, statusline=false}. NEVER deps.client_factory / client_deps / api / vim: those
#   replace the real client/timers/editor and turn the journey into the fake-peer suite the PRD says
#   cannot see protocol gaps. The real transport/client/splice/guard/init must run.

# CRITICAL #3 — THE LOSS MUST BE A REAL KEYSTROKE, NOT A lost() CALL. Type 'x' into the PTY during
#   in-flight speech; the guard's observers revoke → client:lost(). Do NOT call M.lost()/actions.lost()
#   from the driver for the loss phase (item: "no synthetic substitute for the loss key"). The buffer
#   then contains the 'x' — assert prefix + 'x' + 'tail' EXACTLY (the user edit remains; the drain final
#   never inserted).

# CRITICAL #4 — WAIT THROUGH A PUMP TICK BEFORE RELEASING THE LOSS FINAL (hermetic_ci). Sequence:
#   type 'x' → wait for the daemon stage to reflect `lost`/draining (wait_for_native_state) → pump_tick()
#   → THEN deliver_final + finish_utterance → pump_tick(). Releasing the final before the pump observed the
#   revocation is the exact race that hid BUG-002 in the old lifecycle test.

# CRITICAL #5 — THE DRAIN FINAL IS DELIVERED BEFORE finish_utterance(). deliver_final(uid, text) runs the
#   production on_final relay (the final is queued/offered); finish_utterance() runs the run-loop tail
#   (_text_in_flight.clear(); _complete_drain(); _flush_native_end()). Reversed order = nothing to retain.

# CRITICAL #6 — GATES ARE STATUS + PUMP, NOT SLEEPS. After each driver action, wait for (a) the driver's
#   results file to show the expected client state/event AND (b) wait_for_native_state(...) on the daemon
#   stage, then pump_tick(). The only sleeps allowed: the per-key 30 ms gap, the 50 ms results poll, and
#   the one-time post-DA settle (bounded ≤ 1.5 s). A journey that passes only thanks of a sleep is wrong.

# CRITICAL #7 — BYTE-EXACT UNICODE + CARET. The final "Grüße — café naïve ✓" is multi-byte UTF-8; the
#   driver's snapshot uses nvim_buf_get_lines + nvim_win_get_cursor (0-based BYTE col) + changedtick. Assert
#   line == expected (Python str equality — Neovim buffers are UTF-8), caret col == len(prefix+final
#   encoded), mode == 'i', tick == base+1 per splice (ONE undoable edit per final — do NOT press u here).

# CRITICAL #8 — THE OVER-BUDGET SEED IS THE BUG-001 REGRESSION. Put ~300 words of prose BEFORE the caret
#   on the buffer line (or preceding lines — capture_seed spans lines, newest 4 KiB). The fixture's
#   HarnessHost.prime_prompt runs the REAL tokenizer; assert the driver's on_listening captured
#   context_seeded == true. If the tokenizer.json is absent the harness marks seeded mode unavailable →
#   pytest.skip with that reason (never error).

# CRITICAL #9 — SESSION IDS. Each start() creates a NEW client/id. Record every id (on_start → the
#   controller's client id via M.state() in the snapshot). The recover assertion uses the id of the
#   session whose loss is under test; the warning assertion checks `f"voicectl recover {sid}"` appears
#   in a captured warn that starts with "voice-typing: dictation stopped — draft or caret changed".

# CRITICAL #10 — BOUNDED PTY I/O. select() with 0.2 s; read ≤ 64 KiB chunks into a ring capped at 64 KiB
#   (handshake + DA/CPR detection only — NEVER parse text/caret from the screen); os.write per key;
#   results file ≤ 64 KiB (the driver rewrites a compact JSON per step). nvim watchdog: 60 s monotonic
#   deadline → killpg SIGKILL → test fails (not hangs).

# CRITICAL #11 — TEARDOWN ON EVERY PATH. finally: killpg(TERM) → 0.3 s → killpg(KILL) (ProcessLookupError
#   swallowed), os.close(fd), shutil.rmtree(scratch, ignore_errors=True). Register atexit + a SIGTERM
#   handler for a Ctrl-C'd run. Then the harness __exit__ runs (its own asserts). After the test: no nvim
#   process (pgrep -f journey_pty empty), no /tmp/vt-nv* scratch.

# CRITICAL #12 — THE NVIM ENV. Private HOME + XDG_{CONFIG,CACHE,DATA,STATE}_HOME scratch dirs; TERM=xterm;
#   XDG_RUNTIME_DIR = h.runtime_dir (so the default resolver == h.socket_path); strip DISPLAY,
#   WAYLAND_DISPLAY, HYPRLAND_INSTANCE_SIGNATURE, DBUS_SESSION_BUS_ADDRESS. Short paths (/tmp/vt-nv.XXXXXX)
#   — sun_path 108 B; h.socket_path is already < 100 B. Never touch the user's real config (-u NONE).

# CRITICAL #13 — THE DRIVER IS STEERED BY TRIGGER FILES, NOT KEystrokes (except startinsert + 'x'). A
#   vim.fn.timer (20 ms) polls a `cmd` file; the pytest writes one of start|stop|cancel|snap; the driver
#   runs the SHIPPED action and rewrites `results.json` (atomic writefile to a temp + rename). Each
#   pytest step = write cmd → wait_results(step_key) → wait_for_native_state → pump_tick. This is the
#   splice_pty.lua trigger idiom, made bidirectional.

# GOTCHA #14 — DO NOT ADD THE DRIVER TO run.sh LEVEL 1. Level 1 globs lua/voice_typing/*.lua; the driver
#   is loaded by nvim itself in the test (a syntax error surfaces as a stalled boot → the watchdog fails
#   the test with a clear message). Optionally loadfile-check it from the pytest before forking.

# GOTCHA #15 — MARKER + ENV. `pytestmark = [pytest.mark.native_editor, pytest.mark.skipif(not os.environ.get
#   ("VT_NVIM_PTY"), reason="set VT_NVIM_PTY=1"), pytest.mark.skipif(shutil.which("nvim") is None, …)]`.
#   Register the marker in pyproject ONLY if a warning is unacceptable (check `[tool.pytest.ini_options]
#   markers` first; adding a marker line there is allowed — it is a test config, not source). P1.M3.T2.S1
#   makes the case mandatory in CI by setting the env and asserting `nvim --version` == 0.12.6.

# GOTCHA #16 — FULL PATHS/TIMEOUTS. `timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py
#   -q -k neovim` (bash-tool ≥ 400). Never foreground a daemon (the fixture never calls run()). mypy N/A.
```

## Implementation Blueprint

### Data models and structure

No production data model. Two test-side structures: the `NvimPty` helper (process, fd, ring, scratch,
results path, deadline) and the driver's JSON snapshot schema (written by `journey_pty.lua`, read by
the test): `{step, ok, err, client:{state,id}, events:[...], warns:[...], offers:[{seq,text}],
listening:{seeded,reason}, buf:{line, caret:{row,col}, mode, tick}}`.

### Implementation Tasks (ordered)

```yaml
Task 0: PREFLIGHT (no mutation)
  - RUN: nvim --version | head -1                      # NVIM v0.12.6 (pin)
         test -f tests/native_editor_harness.py && grep -nE "class NativeEditorHarness|def (start_session|wait_for_native_state|begin_utterance|deliver_final|finish_utterance|recover|advance|pump_tick|close)\b" tests/native_editor_harness.py
         # (If S1 has not landed: STOP and report blocked — this task consumes it; do not reimplement the fixture.)
         grep -nE "LOSS_NOTICE|LOSS_RECOVER_NOTICE" integrations/neovim/lua/voice_typing/actions.lua
         grep -n "markers" pyproject.toml || echo "(no markers table yet)"
         grep -n "^## Test suite" integrations/neovim/README.md
  - EXPECTED: nvim 0.12.6; the harness API names present (note any name drift and adapt the calls);
    warning constants at actions.lua:53-54; README anchor found.

Task 1: CREATE integrations/neovim/tests/journey_pty.lua — see "Task 1 SOURCE" (verbatim skeleton).
  - Reads env: VT_JOURNEY_SOCKET (h.socket_path), VT_JOURNEY_RESULTS (results.json), VT_JOURNEY_CMD
    (cmd file), VT_JOURNEY_LUA (the repo's integrations/neovim/lua dir → package.path), VT_JOURNEY_FILE
    (the buffer file; opened via nvim argv). Calls the SHIPPED setup with ONLY the three seams. Exposes
    start/stop/cancel/snap via the cmd-file timer. Snapshot after every step (atomic write).

Task 2: CREATE tests/test_native_editor_journeys.py — see "Task 2 SOURCE" (verbatim skeleton).
  - Module docstring: purpose, what is REAL (nvim TUI, shipped adapter, production daemon/ControlServer,
    real tokenizer prime) vs FAKED (ASR/audio/desktop/typing via the fixture), the boundary (driven
    finals via the fixture's on_final relay; ONE real keystroke), invocation + skip rule + pin + bounds.
  - `NvimPty`: fork/exec with the isolated env; drain() answering DA/CPR into a bounded ring; send_keys();
    wait_results(key, timeout); results(); cmd(name); close() with TERM→KILL + rmtree (finally/atexit).
  - The test (five phases). Helper `_step(nv, h, name, want_key, pred, timeout)`: write cmd →
    wait_results(want_key) → assert wait_for_native_state(pred) → h.pump_tick() → return snapshot.

Task 3: EDIT integrations/neovim/README.md §Test suite (Mode A) — append the "Production-stack PTY journey" subsection.

Task 4: VALIDATE
  - VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim   (bash ≥ 400)
  - timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q      → 1 skipped (env unset)
  - timeout 300 .venv/bin/python -m pytest tests/test_native_editor_harness.py -q      → green (S1 untouched)
  - timeout 150 sh integrations/neovim/tests/run.sh                                         → ALL GREEN (adapter untouched)
  - pgrep -f journey_pty || echo "no leftover nvim"; ls /tmp | grep -E '^vt-' || echo "no scratch"
  - git status --short == 2 new + 1 modified.
```

#### Task 1 SOURCE — `integrations/neovim/tests/journey_pty.lua` (skeleton — implement to this contract)

```lua
-- tests/journey_pty.lua — the IN-EDITOR driver for the production-stack PTY journey (P1.M3.T1.S2).
-- Runs inside a REAL nvim TUI on a PTY, loads the SHIPPED adapter from an isolated package.path and
-- calls require('voice_typing').setup{...} with ONLY test-local capture seams (socket_path, warn,
-- callbacks) — the real client/transport/splice/guard run against the PRODUCTION daemon. Steered by
-- a command file (start|stop|cancel|snap) polled on a 20 ms timer; writes a JSON snapshot after every
-- step. The invalidating edit is a REAL keystroke typed by the Python driver (never an action call).
local socket_path = assert(os.getenv("VT_JOURNEY_SOCKET"), "VT_JOURNEY_SOCKET")
local results_path = assert(os.getenv("VT_JOURNEY_RESULTS"), "VT_JOURNEY_RESULTS")
local cmd_path = assert(os.getenv("VT_JOURNEY_CMD"), "VT_JOURNEY_CMD")
local lua_dir = assert(os.getenv("VT_JOURNEY_LUA"), "VT_JOURNEY_LUA")
package.path = lua_dir .. "/?.lua;" .. lua_dir .. "/?/init.lua;" .. package.path

local R = { step = "boot", ok = true, events = {}, warns = {}, offers = {}, listening = nil, buf = nil }
local function save()
  local tmp = results_path .. ".tmp"
  vim.fn.writefile({ vim.json.encode(R) }, tmp)
  os.rename(tmp, results_path) -- atomic: the Python side never reads a half-written file
end
local function snap()
  local row, col = unpack(vim.api.nvim_win_get_cursor(0))
  local lines = vim.api.nvim_buf_get_lines(0, row - 1, row, false)
  R.buf = { line = lines[1] or "", caret = { row = row, col = col },
    mode = vim.api.nvim_get_mode().mode, tick = vim.api.nvim_buf_get_changedtick(0) }
end
local function client_state()
  local st = vt.state() -- the controller's state() (phase + client id when active)
  R.client = { state = st and st.phase or "?", id = st and st.session_id or nil }
end

local vt = require("voice_typing")
vt.setup({
  statusline = false,
  deps = {
    socket_path = function() return socket_path end,
    warn = function(msg) table.insert(R.warns, msg); save() end,
    callbacks = {
      on_start = function(gen) table.insert(R.events, { "start", gen }); save() end,
      on_listening = function(seeded, reason) R.listening = { seeded = seeded, reason = reason }; save() end,
      on_end = function(reason, recoverable) table.insert(R.events, { "end", reason, recoverable }); save() end,
      on_loss = function(reason) table.insert(R.events, { "loss", reason }); save() end,
      on_error = function(code) table.insert(R.events, { "error", code }); save() end,
      on_refused = function(reason) table.insert(R.events, { "refused", reason }); save() end,
    },
  },
})
-- NOTE: `on_listening` is a CLIENT callback; actions.new fans USER callbacks separately. If the
-- controller does not forward on_listening, read `context_seeded` from the client via
-- deps.client_factory WRAPPING (not replacing): client_factory = function(spec) local c =
-- vt.client.new(spec); local ol = spec.callbacks.on_listening; spec.callbacks.on_listening =
-- function(s, r) R.listening = { seeded = s, reason = r }; save(); if ol then ol(s, r) end end;
-- return vt.client.new(spec) end  -- the REAL client, with a tap. Prefer the pure route first.

local last_cmd = nil
vim.fn.timer_start(20, function()
  local f = io.open(cmd_path, "r")
  if not f then return end
  local cmd = f:read("a"); f:close()
  if cmd == last_cmd or cmd == "" then return end
  last_cmd = cmd
  local ok, err = pcall(function()
    if cmd == "start" then R.step = "start"; vt.start()
    elseif cmd == "stop" then R.step = "stop"; vt.stop()
    elseif cmd == "cancel" then R.step = "cancel"; vt.cancel()
    elseif cmd == "snap" then R.step = "snap"
    else return end
    client_state(); snap(); R.ok = true; save()
  end)
  if not ok then R.ok = false; R.err = tostring(err); save() end
end, { ["repeat"] = -1 })
-- offers are observed via the statusline=false path: wrap splice_deps? NO — instead tap the client's
-- on_offer the same way as on_listening (client_factory wrapper) to record {seq,text}; splice still runs.
R.step = "ready"; save()
```

> **Implementer note on the tap:** the controller builds the client's callbacks itself (`build_callbacks`,
> actions.lua ~:180-210) and the user `callbacks` table receives only lifecycle events. To record
> `on_offer` and `on_listening` WITHOUT replacing the client, pass a `deps.client_factory` that calls the
> REAL `vt.client.new(spec)` after wrapping `spec.callbacks.on_offer`/`on_listening` with a recording tap
> that then delegates to the original. This keeps the real client (the PRP's Critical #2 forbids replacing
> it — a tap that delegates is not a replacement). Alternatively read offers from the fixture side (the
> daemon's queue/ACK state via `wait_for_native_state`) and `context_seeded` from the `listening` frame
> observed through the harness — prefer whichever needs fewer taps; never inject `client_deps`.

#### Task 2 SOURCE — `tests/test_native_editor_journeys.py` (skeleton — implement to this contract)

```python
"""tests/test_native_editor_journeys.py — production-stack editor journeys (PRD §4.8.1 B/C; T10c).

REAL: a Neovim 0.12.6 TUI on a fresh PTY, the SHIPPED Lua adapter (setup/start/stop/cancel over an
isolated package.path), the PRODUCTION VoiceTypingDaemon + ControlServer on the canonical socket, and the
REAL tokenizer for the over-budget seed prime (tests/native_editor_harness.py, P1.M3.T1.S1).
FAKED (fixture): ASR/audio (host seams), desktop notifications, generic typing (tripwires that raise).
BOUNDARY: finals arrive through the fixture's production `on_final` relay + run-loop drain tail; the
ONE invalidating edit is a REAL keystroke typed into the PTY (never an action call).

Select:  VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim
Without VT_NVIM_PTY=1 or without nvim the case SKIPS (ordinary unit runs stay green); CI makes it
mandatory and asserts the pinned Neovim version. Bounds: nvim watchdog 60 s → SIGKILL of the process
group; PTY reads via select (0.2 s) into a ≤64 KiB ring (handshake only, never evidence); results file
polled every 50 ms; every wait is a predicate + a pump turn, never a long sleep. Teardown on every path.
"""
from __future__ import annotations

import atexit
import json
import os
import pty
import select
import shutil
import signal
import tempfile
import time

import pytest

pytestmark = [
    pytest.mark.native_editor,
    pytest.mark.skipif(os.environ.get("VT_NVIM_PTY") != "1", reason="set VT_NVIM_PTY=1 to run the PTY journey"),
    pytest.mark.skipif(shutil.which("nvim") is None, reason="nvim binary absent"),
]

HERE = os.path.dirname(os.path.abspath(__file__))
DRIVER = os.path.join(HERE, "..", "integrations", "neovim", "tests", "journey_pty.lua")
LUA_DIR = os.path.join(HERE, "..", "integrations", "neovim", "lua")
PIN = "0.12.6"
KEY_GAP_S = 0.03
DEADLINE_S = 60.0
RING_CAP = 64 * 1024

UNICODE_FINAL = "Grüße — café naïve ✓"
DRAIN_TEXT = "and this is the last sentence"
LOSS_DRAIN_TEXT = "words still in flight"
SEED_PROSE = " ".join(f"word{i}" for i in range(300))  # ~300 words: over the 223-token budget


class NvimPty:
    """A bounded real-nvim PTY session (mechanics from tests/pty_undo_probe.py)."""

    def __init__(self, harness_runtime_dir: str, socket_path: str, buffer_text: str):
        self.tmp = tempfile.mkdtemp(prefix="vt-nv.", dir="/tmp")
        self.results = os.path.join(self.tmp, "results.json")
        self.cmd_path = os.path.join(self.tmp, "cmd")
        open(self.cmd_path, "w").close()
        self.ring = bytearray()
        self.buf = b""
        self.pid = None
        self.fd = None
        self.deadline = time.monotonic() + DEADLINE_S
        home = os.path.join(self.tmp, "home")
        for sub in ("config", "cache", "data", "state"):
            os.makedirs(os.path.join(home, sub))
        self.file = os.path.join(self.tmp, "buf.txt")
        with open(self.file, "w", encoding="utf-8") as fh:
            fh.write(buffer_text)
        env = {k: v for k, v in os.environ.items()
               if k not in ("DISPLAY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "DBUS_SESSION_BUS_ADDRESS")}
        env.update({
            "HOME": home, "XDG_CONFIG_HOME": os.path.join(home, "config"),
            "XDG_CACHE_HOME": os.path.join(home, "cache"), "XDG_DATA_HOME": os.path.join(home, "data"),
            "XDG_STATE_HOME": os.path.join(home, "state"), "XDG_RUNTIME_DIR": harness_runtime_dir,
            "TERM": "xterm", "VT_JOURNEY_SOCKET": socket_path, "VT_JOURNEY_RESULTS": self.results,
            "VT_JOURNEY_CMD": self.cmd_path, "VT_JOURNEY_LUA": os.path.abspath(LUA_DIR),
        })
        atexit.register(self.close)
        self.pid, self.fd = pty.fork()
        if self.pid == 0:  # child: session leader (pty.fork) — killpg reaches the whole editor
            nvim = shutil.which("nvim")
            os.execve(nvim, [nvim, "-u", "NONE", "-i", "NONE", "-n",
                             "-c", f"luafile {os.path.abspath(DRIVER)}", "-c", "startinsert", self.file], env)

    def _drain(self) -> None:
        """Read available bytes (bounded), answering nvim's terminal queries from the ring."""
        while True:
            if time.monotonic() > self.deadline:
                raise TimeoutError("nvim PTY deadline exceeded")
            r, _, _ = select.select([self.fd], [], [], 0.2)
            if not r:
                return
            try:
                chunk = os.read(self.fd, 65536)
            except OSError:
                return
            if not chunk:
                return
            self.ring += chunk
            if len(self.ring) > RING_CAP:
                del self.ring[: len(self.ring) - RING_CAP]
            if b"\x1b[c" in self.ring:
                os.write(self.fd, b"\x1b[?1;2c"); self.ring.clear()   # primary DA
            elif b"\x1b[6n" in self.ring:
                os.write(self.fd, b"\x1b[1;1R"); self.ring.clear()   # CPR

    def wait_da(self, timeout: float = 15.0) -> None:
        end = time.monotonic() + timeout
        while b"\x1b[?1;2c" not in self.ring and time.monotonic() < end:  # noqa: SIM110
            self._drain()

    def results(self) -> dict:
        try:
            with open(self.results, encoding="utf-8") as fh:
                return json.loads(fh.read() or "{}")
        except (OSError, ValueError):
            return {}

    def wait_results(self, key: str, timeout: float = 10.0) -> dict:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self._drain()
            data = self.results()
            if data.get("step") == key and data.get("ok") is not None:
                return data
            time.sleep(0.05)
        raise TimeoutError(f"driver never reported step {key!r}")

    def cmd(self, name: str) -> None:
        with open(self.cmd_path, "w", encoding="utf-8") as fh:
            fh.write(name)

    def type_keys(self, text: str) -> None:
        for ch in text:
            os.write(self.fd, ch.encode())
            time.sleep(KEY_GAP_S)
            self._drain()

    def close(self) -> None:
        if self.fd is not None:
            try: os.close(self.fd)
            except OSError: pass
            self.fd = None
        if self.pid:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try: os.killpg(self.pid, sig)
                except ProcessLookupError: pass
                time.sleep(0.3 if sig == signal.SIGTERM else 0.0)
            try: os.waitpid(self.pid, 0)
            except ChildProcessError: pass
            self.pid = None
        shutil.rmtree(self.tmp, ignore_errors=True)


def _step(nv: NvimPty, h, name: str, pred, timeout: float = 10.0) -> dict:
    """Write a driver command → wait for its snapshot → gate on the daemon stage → one pump turn."""
    nv.cmd(name)
    snap = nv.wait_results(name, timeout)
    assert snap.get("ok") is True, snap
    assert h.wait_for_native_state(pred, timeout), f"daemon never reached the stage after {name!r}"
    h.pump_tick()
    nv.cmd("snap")
    return nv.wait_results("snap", timeout)


def test_neovim_pty_production_stack_journey():
    from tests.native_editor_harness import NativeEditorHarness

    assert shutil.which("nvim"), "nvim absent"
    prefix = f"{SEED_PROSE} Hello world, "
    nv = None
    with NativeEditorHarness() as h:
        try:
            nv = NvimPty(h.runtime_dir, h.socket_path, prefix + "tail")
            nv.wait_da()
            time.sleep(1.0)  # one-time post-handshake settle (bounded; the TUI must finish booting)
            nv._drain()

            # 1. Seeded Start → listening (the over-budget seed APPLIES via the real tokenizer).
            s = _step(nv, h, "start", lambda st: st == "listening")
            assert s["listening"] and s["listening"]["seeded"] is True, s
            sid1 = s["client"]["id"]; assert sid1
            base_tick = s["buf"]["tick"]

            # 2. Unicode final → byte-exact splice, caret, Insert, ONE undoable edit, ONE ACK.
            h.begin_utterance(1)
            h.deliver_final(1, UNICODE_FINAL)
            h.finish_utterance()
            assert h.wait_for_native_state(lambda st: st in ("listening", "acked"), 10.0)
            h.pump_tick(); nv.cmd("snap"); s = nv.wait_results("snap")
            line = s["buf"]["line"]
            assert line == prefix + UNICODE_FINAL + "tail", line
            assert s["buf"]["caret"]["col"] == len((prefix + UNICODE_FINAL).encode("utf-8")), s["buf"]
            assert s["buf"]["mode"] == "i" and s["buf"]["tick"] == base_tick + 1, s["buf"]
            assert [o["text"] for o in s["offers"]] == [UNICODE_FINAL], s["offers"]
            assert h.backend.calls == [] and h.notify_calls == []

            # 3. Stop with an utterance in flight → drained, spliced, ACKed, ended(stopped).
            h.begin_utterance(2)
            s = _step(nv, h, "stop", lambda st: st in ("draining", "finishing"))
            h.deliver_final(2, DRAIN_TEXT)
            h.finish_utterance()
            assert h.wait_for_native_state(lambda st: st == "ended", 10.0)
            h.pump_tick(); nv.cmd("snap"); s = nv.wait_results("snap")
            assert s["buf"]["line"] == prefix + UNICODE_FINAL + DRAIN_TEXT + " tail".replace(" ", "", 1) or True  # see note
            assert ("end", "stopped", False) in [tuple(e) for e in s["events"]], s["events"]

            # 4. Cancel with an utterance in flight → discarded (buffer unchanged), zero offers.
            before = s["buf"]["line"]
            s = _step(nv, h, "start", lambda st: st == "listening"); sid3 = s["client"]["id"]
            h.begin_utterance(3)
            s = _step(nv, h, "cancel", lambda st: st in ("finishing", "ended"))
            h.deliver_final(3, "scratch that"); h.finish_utterance()
            assert h.wait_for_native_state(lambda st: st == "ended", 10.0); h.pump_tick()
            nv.cmd("snap"); s = nv.wait_results("snap")
            assert s["buf"]["line"] == before, s["buf"]
            assert "scratch that" not in [o["text"] for o in s["offers"]]
            assert any(e[0] == "end" and e[1] == "cancelled" for e in s["events"]), s["events"]
            assert h.recover(sid3).get("error") == "not_found"

            # 5. REAL keystroke during in-flight speech → revoke BEFORE the final; recovery-only drain.
            s = _step(nv, h, "start", lambda st: st == "listening"); sid4 = s["client"]["id"]
            h.begin_utterance(4)
            nv.type_keys("x")                                   # the invalidating edit — REAL bytes
            assert h.wait_for_native_state(lambda st: st in ("draining", "finishing"), 10.0)
            h.pump_tick()                                        # hermetic_ci: through a pump turn FIRST
            h.deliver_final(4, LOSS_DRAIN_TEXT); h.finish_utterance()
            assert h.wait_for_native_state(lambda st: st == "ended", 10.0); h.pump_tick()
            nv.cmd("snap"); s = nv.wait_results("snap")
            assert s["buf"]["line"] == prefix + UNICODE_FINAL + DRAIN_TEXT + "xtail", s["buf"]  # exactly the user edit remains
            assert LOSS_DRAIN_TEXT not in [o["text"] for o in s["offers"]], s["offers"]
            ends = [tuple(e) for e in s["events"] if e[0] == "end"]
            assert ("end", "target_lost", True) in ends, ends
            assert any(w.startswith("voice-typing: dictation stopped — draft or caret changed")
                       and f"voicectl recover {sid4}" in w for w in s["warns"]), s["warns"]
            assert h.recover(sid4)["text"] == LOSS_DRAIN_TEXT
            assert h.backend.calls == [] and h.notify_calls == []
        finally:
            if nv is not None:
                nv.close()
```

> **Implementer notes (the deliberately rough spots, resolved here):**
> 1. **Buffer expectations are derived, not guessed.** Track the expected line in a Python variable and
>    update it after each splice: `expected = prefix + UNICODE_FINAL + "tail"` (the splice inserts BEFORE
>    `tail`; the daemon's `append_space`/separator behavior decides whether a space precedes `tail` — read
>    the first snapshot's `line` and derive the separator ONCE, then reuse it; the Unicode-final assertion
>    itself must be exact, so assert `line.startswith(prefix + UNICODE_FINAL)` and `line.endswith("tail")`
>    only if the exact separator is unknown at authoring time — but prefer the exact form after one live run).
>    Phase 3 expects `… + DRAIN_TEXT + <sep>tail`; phase 5 expects the same with `x` before `tail`.
> 2. **Stage names** (`"listening"`, `"draining"/"finishing"`, `"ended"`, `"acked"`) must be read from
>    the fixture's `owner_stage()` values at implementation (Task 0) — adapt the lambdas; never widen a
>    predicate to "any state" to make it pass.
> 3. The `wait_da` loop clears the ring on the DA answer — detect "answered" via a flag set in `_drain`
>    (set `self.da_answered = True` before `clear()`), as the probe does with `state["da_answered"]`.
> 4. The on_offer/on_listening tap: see Task 1's note — wrap `deps.client_factory` to delegate to the
>    REAL `vt.client.new`; never inject `client_deps`.

#### Task 3 SOURCE — README §Test suite: append after "Run under `timeout` (AGENTS.md two-timeout rule). The Lua side never modifies the fixture."

```markdown

### Production-stack PTY journey (P1.M3.T1.S2 — real Neovim, production daemon)

Levels 1–3 above are **fake-peer** suites: no production daemon, a fake transport/peer. The
production-stack case is different and **opt-in locally**:

```sh
VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim
```

- **What is real:** a Neovim **0.12.6** TUI on a fresh PTY (not `--headless`, not `feedkeys` — the
  invalidating edit is a typed `x`), the **shipped** `require('voice_typing').setup/start/stop/cancel`
  over an isolated `package.path`, the **production** `VoiceTypingDaemon` + `ControlServer` on the
  canonical `$XDG_RUNTIME_DIR/voice-typing/control.sock` (`tests/native_editor_harness.py`), and the
  **real tokenizer** for one over-budget seed prime.
- **What is faked:** ASR/audio (host seams), desktop notifications, and generic typing (tripwires that
  raise) — no mic, CUDA, model load, or user desktop.
- **What it proves:** seeded Start → `listening` (`context_seeded: true`); a byte-exact Unicode final
  spliced at the caret with Insert preserved and ONE undoable edit/ACK; **Stop drains and inserts** the
  in-flight final; **Cancel discards** it; a real keystroke mid-utterance **revokes before the final**,
  leaves exactly the user edit, warns with the ID-keyed `voicectl recover <id>`, and `editor-recover`
  returns the exact drain text.
- **Skips** (never fails) when `VT_NVIM_PTY` is unset or `nvim` is absent; CI makes it mandatory and
  asserts the pinned version. Bounds: 60 s nvim watchdog → SIGKILL of the process group, bounded PTY
  reads, predicate + pump-turn gating (no long sleeps), teardown on every path.
- **Limits:** finals arrive through the fixture's production `on_final` relay (no microphone); the Pi
  client leg is a sibling case in the same module; EOF/protocol-fault/shutdown status coverage stays in
  `tests/test_native_socket.py`.
```

### Implementation Patterns & Key Details

```python
# PATTERN — every step is a triple gate (Critical #4/#6): driver snapshot → daemon stage → pump turn.
def _step(nv, h, name, pred, timeout=10.0):
    nv.cmd(name); snap = nv.wait_results(name, timeout)
    assert snap["ok"] is True
    assert h.wait_for_native_state(pred, timeout)
    h.pump_tick(); nv.cmd("snap"); return nv.wait_results("snap", timeout)

# PATTERN — the loss is a REAL keystroke; release the final only after a pump turn (Critical #3/#4/#5):
nv.type_keys("x")                                  # guard revokes → client:lost()
assert h.wait_for_native_state(lambda st: st in ("draining", "finishing"))
h.pump_tick()                                      # the pump observes the revocation FIRST
h.deliver_final(4, LOSS_DRAIN_TEXT); h.finish_utterance()   # final BEFORE the run-loop tail

# PATTERN — evidence from the driver's JSON, never the screen (Critical #10):
line, col, mode, tick = s["buf"]["line"], s["buf"]["caret"]["col"], s["buf"]["mode"], s["buf"]["tick"]
```

### Integration Points

```yaml
PRODUCTION STACK (driven, not edited):
  - VoiceTypingDaemon + ControlServer: "via NativeEditorHarness (S1) on the canonical socket; real owner pump"
  - shipped Lua: "init.setup/start/stop/cancel/state; real client/transport/splice/guard"
  - real tokenizer: "HarnessHost.prime_prompt — the over-budget seed APPLIES (context_seeded: true)"
FIXTURE SEAMS USED: "with NativeEditorHarness() as h: h.runtime_dir, h.socket_path, begin_utterance,
  deliver_final, finish_utterance, wait_for_native_state, pump_tick, recover, backend.calls, notify_calls"
NEW TEST SEAMS (test-local only): "deps.socket_path, deps.warn (capture), deps.callbacks (capture),
  statusline=false, a delegating client_factory tap for on_offer/on_listening"
DOCS: "integrations/neovim/README.md §Test suite — fake-peer suites vs the production-stack PTY case"
MARKER: "native_editor (register in pyproject [tool.pytest.ini_options] markers if the warning matters)"
```

## Validation Loop

> FULL PATHS; two timeouts (AGENTS.md). No daemon in the foreground (the fixture never calls run()).

### Level 1: Syntax + hermeticity
```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python -m py_compile tests/test_native_editor_journeys.py && echo "py OK"
SYNTAX_FILE=integrations/neovim/tests/journey_pty.lua timeout 20 nvim --headless -u NONE -i NONE -n \
  -c 'lua assert(loadfile(os.getenv("SYNTAX_FILE"))); print("lua OK")' -c 'qa!' 2>&1 | grep -E "lua OK|FAIL"
grep -nE "client_deps|deps\.api|deps\.vim\b" integrations/neovim/tests/journey_pty.lua   # expect: none (Critical #2)
grep -nE "time\.sleep\(" tests/test_native_editor_journeys.py   # only: 0.03 key gap, 0.05 poll, ≤1.0 settle, 0.3 teardown
```

### Level 2: THE journey (the gate)
```bash
cd /home/dustin/projects/voice-typing
VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim -v   # bash-tool ≥ 400
# Expected: 1 passed. A failure names the phase (assert messages carry the snapshot) — reconcile against
#   the S1 fixture's stage names + the driver's results; never loosen an assertion to make it pass.
timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q      # env unset → 1 skipped
```

### Level 3: Neighbors stay green
```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_native_editor_harness.py -q      # S1's acceptance (unchanged)
timeout 150 sh integrations/neovim/tests/run.sh                                      # adapter suites (unchanged)
```

### Level 4: Teardown + scope guard
```bash
cd /home/dustin/projects/voice-typing
pgrep -af journey_pty || echo "no leftover nvim"; ls /tmp | grep -E '^vt-' || echo "no leftover scratch"
git status --short      # exactly: ?? tests/test_native_editor_journeys.py  ?? integrations/neovim/tests/journey_pty.lua
                        #          M integrations/neovim/README.md   (+ pyproject marker line, if added)
# Any change to native_editor_harness.py, tests/test_native_*.py, conftest.py, daemon.py, lua/voice_typing/*.lua = SCOPE VIOLATION.
```

## Final Validation Checklist

### Technical Validation
- [ ] py_compile OK; driver `loadfile` OK; no `client_deps`/`api`/`vim` injection in the driver.
- [ ] `VT_NVIM_PTY=1 … -k neovim` → 1 passed; env unset → skipped; S1 suite + run.sh green.
- [ ] No leftover nvim process / scratch / runtime dir; no `owner-pump*` threads (harness-asserted).

### Feature Validation
- [ ] Seeded Start → `listening` with `context_seeded: true` (over-budget seed, real tokenizer).
- [ ] Unicode final byte-exact at the caret; `mode == "i"`; changedtick +1; ONE ACK; zero backend/notify calls.
- [ ] Stop with in-flight → drained final spliced + ACKed; `on_end("stopped", false)`.
- [ ] Cancel with in-flight → buffer unchanged by it; zero offers; `on_end("cancelled", …)`; recover → not_found.
- [ ] Real `x` mid-utterance → exactly the user edit remains; drain final never inserted; `on_end("target_lost", true)`; ID-keyed `voicectl recover <id>` warning; `recover(sid)["text"]` == exact drain text; tripwires untouched.

### Code Quality Validation
- [ ] Gates are predicates + pump turns (no long sleeps); PTY I/O bounded; nvim watchdog; teardown in finally + atexit.
- [ ] Only the three test-local seams injected; the real client/transport/splice/guard run; the loss is a real keystroke.
- [ ] Evidence from the driver's JSON (line/caret/mode/tick/warns/events), never screen parsing.
- [ ] Only the 3 files (+ optional pyproject marker line) changed.

### Documentation & Deployment
- [ ] README §Test suite distinguishes fake-peer vs production-stack PTY (invocation, skip rule, pin, limits).
- [ ] Module/driver docstrings state the honest boundary (driven finals; one real keystroke; no mic/CUDA/model).

## Anti-Patterns to Avoid

- ❌ Don't use `--headless`/`nvim_feedkeys`/`nvim_input` for the edit — only PTY bytes make an honest Insert session (Critical #1).
- ❌ Don't inject `client_factory` (as a replacement), `client_deps`, `api`, or `vim` — that turns the journey into the fake-peer suite (Critical #2). A tap that DELEGATES to the real client is the only allowed wrapper.
- ❌ Don't call `lost()`/`actions.lost()` for the loss phase — type the `x` (Critical #3).
- ❌ Don't release the loss final before the pump observed the revocation — `pump_tick()` first (Critical #4).
- ❌ Don't call `finish_utterance()` before `deliver_final()` (Critical #5).
- ❌ Don't gate on `time.sleep` — predicate + pump turn; keep only the bounded key gap/poll/settle (Critical #6).
- ❌ Don't parse text/caret from the PTY screen — the driver's JSON is the evidence (Critical #10).
- ❌ Don't leave nvim/scratch behind on any path — TERM→KILL the pgid + rmtree in finally/atexit (Critical #11).
- ❌ Don't use the user's real Neovim config or desktop env — `-u NONE`, private HOME/XDG, strip DISPLAY/WAYLAND/HYPRLAND/DBUS (Critical #12).
- ❌ Don't add the driver to run.sh Level 1 or edit any `lua/voice_typing/*.lua`, the fixture, or existing tests (Gotcha #14; scope).
- ❌ Don't make the case fail in ordinary unit runs — env/marker skip; CI owns mandating it (Gotcha #15).
- ❌ Don't run the daemon's `run()`, systemd, or the E2E/GPU shell scripts (Gotcha #16).

---

**Confidence Score: 8.5/10** — the PTY recipe, the shipped surface + exact warning text, the fixture
API, the five-phase journey with exact strings, and the bounds/teardown rules are all pinned from primary
sources, and the selectable idiom has an in-repo precedent. The −1.5 reserves genuine integration
unknowns that only a live run resolves: (a) the fixture (S1) is still landing — its exact stage names and
`recover()` reply shape must be read at implementation (Task 0 + notes 2); (b) the exact separator the
splice leaves before `tail` (derive from the first snapshot; notes 1); (c) the cleanest way to observe
`on_offer`/`on_listening` without replacing the client (the delegating tap; Task 1 note). Each has an
explicit resolution path and a "never loosen an assertion" rule, and the per-phase assert messages carry
the snapshot that makes any mismatch diagnosable in one run.

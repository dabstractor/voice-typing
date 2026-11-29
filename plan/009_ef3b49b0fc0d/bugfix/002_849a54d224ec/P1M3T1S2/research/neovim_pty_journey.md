# Research — P1.M3.T1.S2: Drive the shipped Neovim adapter through a real PTY

Ground truth verified 2025-11-28 (nvim v0.12.6 present). Sources: `integrations/neovim/tests/pty_undo_probe.py`
(the PTY recipe), `architecture/hermetic_ci.md` (the brief), `lua/voice_typing/init.lua` + `actions.lua` +
`target.lua` (the shipped surface), `lua/voice_typing/client.lua` (the fixture-facing protocol), the S1
fixture PRP (the contract consumed), `tests/pi_t10c_pty.py` (the env-gated selectable idiom).

## 1. What the PTY probe proves about the mechanism (and what it does NOT)

`pty_undo_probe.py` is the repo's verified v0.12.6 recipe for an HONEST Insert session:
- `pty.fork()` → child is the session leader (killpg works); `execve(nvim, ["-u","NONE","-i","NONE","-n",
  "-c","luafile <probe>","-c","startinsert", file])`.
- nvim's terminal queries MUST be answered or keystrokes stall: primary DA `\x1b[c` → `\x1b[?1;2c`;
  CPR `\x1b[6n` → `\x1b[1;1R`. Then `SETTLE_S` before typing; per-key `KEY_GAP_S=0.03`.
- State comes from a JSON results file the in-editor Lua writes (`vim.fn.writefile`), polled by the
  driver — NOT screen scraping. A hard deadline SIGKILLs the session; TERM→KILL on the pgid in `finally`.
- It loads a PROBE Lua with a thin fake guard — no production client/daemon. Its header says so.
  THIS task keeps the driver mechanics but swaps the in-editor half for the SHIPPED adapter.

## 2. The shipped surface (what the driver calls — all public, nothing replaced)

`require('voice_typing').setup(opts)` (init.lua:112) → returns the controller `{start, stop, cancel,
lost, state, close}`; also `M.start()/stop()/cancel()/state()` wrappers (:242-255). Injected deps
(`opts.deps`, ALL optional): `socket_path` (fn → path), `client_factory(spec)`, `warn(msg)` (default
vim.notify WARN), `callbacks {on_start(gen), on_end(reason, recoverable), on_loss(reason),
on_error(code), on_refused(reason)}`, `client_deps`, `splice_deps`, `api`, `vim`, pin opts
(`send_context`, `excluded_ft`, `paste_marker`, `session_id`). `opts.statusline=false` disables the UI
feed. `:VoiceTyping start|stop|cancel` + `<Plug>` hooks are registered by setup.

**Use ONLY these seams** (item MOCKING: "test-local reporting/notification capture"): `deps.warn`
(capture notices), `deps.callbacks` (lifecycle events), `deps.socket_path` → the fixture's canonical
socket (equals `XDG_RUNTIME_DIR/voice-typing/control.sock`, so even the default resolver works — pass it
anyway for determinism), `opts.statusline=false`. NEVER inject `client_factory`/`client_deps`/`api`/
`vim` (those would replace the real client/timers/editor). The real `transport.lua` (libuv pipe) +
real `client.lua` + real `splice.lua` + real `guard.lua` all run.

Target eligibility (target.lua:114-136): `buftype == ""`, modifiable, not readonly, **mode == "i"**,
not excluded ft. Seed = text before the caret (`capture_seed`, :161) → the daemon's `context` on
editor-start. So the driver must: open a real file in a normal buffer, `startinsert`, place the caret.

## 3. Authoritative warnings (P1.M1.T4.S1 — actions.lua:48-57, exact text)

- `LOSS_RECOVER_NOTICE = "voice-typing: dictation stopped — draft or caret changed. Start again here.
  Unconfirmed text: `voicectl recover %s`"` — fired when `ended{reason:"target_lost", recoverable:true}`
  (actions.lua:137-138). `%s` = the client's session id.
- `LOSS_NOTICE` (no recover) when `target_lost` + `recoverable:false`; `SHUTDOWN_NOTICE` when reason
  `shutdown`; `RECOVER_HINT` for other recoverable ends.
The journey asserts: the captured `warn` list contains `LOSS_RECOVER_NOTICE` formatted with the REAL
session id (`client:id()` — surfaced via the driver's `M.state()` or captured from `on_start`), and that
`h.recover(sid)["text"]` equals the exact drain text. No synthetic loss key: the `x` keystroke is typed.

## 4. The S1 fixture contract consumed (treat as landed; re-verify names at implementation)

`from tests.native_editor_harness import NativeEditorHarness`: `with NativeEditorHarness() as h:` →
`h.runtime_dir`, `h.socket_path` (canonical, < 100 B), `h.d` (daemon), `h.backend` (NoBackend tripwire;
`h.backend.calls == []`), `h.notify_calls` (desktop tripwire), `h.start_session(sid, context) -> Client`
(NOT used by this task — the REAL client owns the session), `h.wait_for_native_state(pred, timeout)`,
`h.begin_utterance(uid)`, `h.deliver_final(uid, text)`, `h.finish_utterance()`, `h.recover(sid) -> dict`,
`h.advance(s)`, `h.pump_tick()`, `h.stop/cancel/lost(sid)` (NOT used — the editor sends them), `h.close()`.
Seeded: `HarnessHost.prime_prompt` runs the REAL tokenizer fit (over-budget ~400 words APPLIES).
IMPORTANT: `subprocess` is NOT patched → the test may `pty.fork()` nvim. HOME is isolated by the
harness for the daemon process; the nvim child needs its OWN env (HOME/XDG_* dirs, no desktop vars)
merged over `os.environ` PLUS `XDG_RUNTIME_DIR=h.runtime_dir` (so the default socket resolver agrees).

## 5. Journey design (one pytest module + one in-editor Lua driver)

**`tests/test_native_editor_journeys.py`** (the pytest leg; hermetic_ci's prescribed name — S3 Pi
appends its case later; this task adds ONLY the Neovim case + shared PTY helpers):
- Marker/env gate: `pytest.mark.skipif(shutil.which("nvim") is None)` + an explicit opt-in
  `VT_NVIM_PTY=1` env (or `-m native_editor`) so ordinary unit runs skip cleanly while CI (P1.M3.T2.S1)
  makes it mandatory by setting the env + asserting the pinned version (0.12.6) — "explicitly selectable".
- `NvimPty` helper class (import the mechanism, not the fake): `pty.fork()` + execve; answer DA/CPR;
  bounded `ring` (≤64 KiB) of PTY bytes for the handshake only (never text evidence); `send(text)` with
  KEY_GAP; `wait_results(key, timeout)` polling the driver's JSON; `deadline` watchdog; `close()` →
  TERM→KILL the pgid, close fd, rmtree scratch — in `finally` (+ `atexit`).
- `test_neovim_pty_production_stack_journey`: ONE nvim session, sequential phases (each gated on
  status/boundary + a pump turn, never long sleeps):
  1. **Seed + Start**: buffer `"<300 words prose> Hello world, ⟶tail"` (byte-exact Unicode `⟶` U+27F6,
     3 UTF-8 bytes), caret before `tail` (Insert). Driver: `require('voice_typing').setup{...}` then
     `start()`. Driver writes a `STATE` snapshot (`client:state()`, `on_listening` fired,
     `context_seeded`) → harness `wait_for_native_state(stage == "listening")` + `h.pump_tick()`. Assert
     `context_seeded == true` (the over-budget seed APPLIED via the real tokenizer — BUG-001 regression).
  2. **Final + ACK**: `h.begin_utterance(1)`; `h.deliver_final(1, "Grüße — café naïve ✓")`;
     `h.finish_utterance()`; `h.pump_tick()`. Driver snapshot after `on_offer` + splice: line ==
     seed-prefix + final + "tail", caret col == byte offset after the final, `mode == "i"`,
     changedtick == +1 (ONE undoable edit). Harness: `wait_for_native_state(acked)`; `h.backend.calls == []`.
  3. **Stop drains**: `h.begin_utterance(2)`; driver `stop()` → daemon `finishing`; `h.pump_tick()`;
     THEN `h.deliver_final(2, "and this is the last sentence")` + `h.finish_utterance()`. Assert the
     final is spliced at the caret, ONE `applied` ACK, `on_end("stopped", false)`, no loss.
  4. **Cancel discards**: new session (`start()` again — a NEW client/id); `h.begin_utterance(3)`;
     driver `cancel()`; `h.deliver_final(3, "scratch that")` + `finish_utterance()`; assert buffer
     unchanged by this final, ZERO offers, `on_end("cancelled", …)`, `h.recover(sid3)` not found.
  5. **Real keystroke during in-flight → revoke before final**: `start()`; `h.begin_utterance(4)`;
     type `x` through the PTY (real bytes, Insert) → guard revokes → `lost` frame; `h.pump_tick()`
     (P1.M1.T2.S2: the session stays DRAINING); `h.deliver_final(4, "words still in flight")` +
     `h.finish_utterance()`; `h.pump_tick()`. Assert: buffer == prefix + `x` + `tail` (exactly the user
     edit remains; the drain final NEVER inserted), driver captured `on_end("target_lost", true)` and a
     `warn` == `LOSS_RECOVER_NOTICE` % sid4 (ID-keyed), `h.recover(sid4)["text"] == "words still in flight"`
     (exact drain text), `h.backend.calls == []`, `h.notify_calls == []` (tripwires untouched).
- **`integrations/neovim/tests/journey_pty.lua`** (the in-editor driver — the ONLY production-stack
  consumer; loaded with `-u NONE`): adds `lua/?.lua` to `package.path` from an env var (isolated
  runtimepath — no plugin manager), calls the SHIPPED `setup{deps={socket_path=…, warn=capture,
  callbacks=capture}, statusline=false}`, exposes `start/stop/cancel/state/snapshot` to a trigger-file
  command loop (`vim.fn.timer` polling a `cmd` file every 20 ms — the SAME trigger-file idiom as
  `splice_pty.lua`'s `trig` dir, but bidirectional so the driver can be steered WITHOUT keystrokes;
  only the invalidating `x` is a real keystroke), and writes a JSON results file after each step
  (`snap()`: line/caret/mode/tick + client state + captured events/warnings/offers + session id).
  Keystrokes drive ONLY: `startinsert` (via `-c`) and `x`.

## 6. Bounds + teardown (AGENTS.md + hermetic_ci)

- Outer: `timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q` (bash-tool
  ≥ 400). Inner: nvim `DEADLINE_S=60` watchdog → SIGKILL pgid; every `wait_*` bounded; PTY reads via
  `select` with 0.2 s; ring ≤ 64 KiB; results file polled at 0.05 s.
- Env for nvim: `HOME/XDG_{CONFIG,CACHE,DATA,STATE}_HOME` → private scratch dirs; `XDG_RUNTIME_DIR =
  h.runtime_dir`; `TERM=xterm`; strip `DISPLAY/WAYLAND_DISPLAY/HYPRLAND_INSTANCE_SIGNATURE/DBUS_*`.
  Short paths (`/tmp/vt-nv.XXXXXX`) — sun_path 108 B; the harness already keeps the socket < 100 B.
- `finally`: killpg TERM → 0.3 s → KILL; `os.close(fd)`; rmtree scratch; the harness `__exit__` runs
  after (asserts no `owner-pump*` threads, removes socket/runtime dir). `atexit` belt for SIGTERM.
- Never call systemd, the E2E/GPU shell scripts, a real daemon, or a model (no CUDA/mic).

## 7. Docs (Mode A) — README "Test suite" section

Distinguish: Level 1-3 = fake-peer suites (fake transport/peer; NO production daemon) vs the NEW
production-stack PTY case (real nvim TUI + shipped adapter + PRODUCTION daemon/ControlServer on the
canonical socket + real tokenizer prime; ASR/audio/desktop faked). Add the exact local invocation
(`VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k
neovim`), the skip rule (no nvim / env unset), the pin (Neovim 0.12.6; CI makes it mandatory), and the
limits (no mic/CUDA/model; driven finals via the reader seam; one real keystroke; not the Pi leg).

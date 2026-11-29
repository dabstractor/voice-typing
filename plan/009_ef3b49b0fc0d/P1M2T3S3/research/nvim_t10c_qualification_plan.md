# Research Note — P1.M2.T3.S3: Qualify Neovim Insert behavior and isolation (T10c)

> Pre-verified research for the Neovim half of PRD §6 **T10c** (gate row:
> `plan/009_ef3b49b0fc0d/architecture/verification.md:10`; bounds: `:13-16`). Produces the
> isolated real-nvim PTY runner, the fully-wired in-editor scenario script, an always-on
> §4.8.1 E static scan, and the Mode A records (ACCEPTANCE + neovim README).

## §0 — VERIFIED FACTS (live tree, 2026-11-28)

| # | Fact | Evidence |
|---|---|---|
| F1 | **Binary + version:** the only nvim is `/usr/bin/nvim` = `NVIM v0.12.6`, build `RelWithDebInfo`, LuaJIT `2.1.1795119671` (root-owned, Oct 9). Record `readlink -f` + these strings as provenance. README already pins "Neovim ≥ 0.12 — verified live on nvim v0.12.6". | `nvim --version` under `timeout 10`; `integrations/neovim/README.md:9` |
| F2 | **The reference checkout IS on this machine:** `/home/dustin/src/whisper.nvim` (also `/home/dustin/src/pi-voice-stt`). "Loads with the whisper.nvim checkout absent" therefore cannot be shown by absence — prove it structurally: `-u NONE --clean -i NONE -n`, isolated HOME/XDG, then assert inside the session `&runtimepath`/`&packpath` contain no `whisper.nvim`, `package.loaded.whisper == nil`, `pcall(require, "whisper")` fails, and the adapter still runs the full scenario. Never touch/rename `~/src`. | `find / -maxdepth 6 -name whisper.nvim`; PRD §4.8.1 E ("never required paths") |
| F3 | **Desktop tools are ALL in `/usr/bin`** (wtype, ydotool, wl-copy, hyprctl, playerctl, pactl, tmux) — the Pi runner's `PATH=/usr/bin:/bin` would NOT exclude them here. Use a private bin dir containing ONLY a `nvim` symlink to `/usr/bin/nvim` + recording tripwire shims named for each tool (each appends its argv to a bounded file and exits 97); `PATH=<bin>` only. Assert the tripwire file is empty/absent at the end. | `command -v` for each tool → `/usr/bin/...` |
| F4 | **Honest Insert keystrokes require a PTY:** `nvim_input` after `startinsert` is dropped and headless `feedkeys` loses keys (verified in S3-of-T2). `integrations/neovim/tests/pty_undo_probe.py` (202 lines) is the proven v0.12.6 driver: `pty.fork` (child = session leader), isolated HOME + all four XDG dirs, `-u NONE -i NONE -n`, **answers nvim's Device Attributes query** (`ESC[c` → `ESC[?1;2c`) and CPR (`ESC[6n`), `SETTLE_S=1.5`, `UNDO_GAP_S=0.7`, `DEADLINE_S=40` watchdog, SIGTERM→SIGKILL `killpg`, exit `0` done / `1` fail / `3` SKIP. | `pty_undo_probe.py:2-17, 31-36, 39-192` |
| F5 | **What is already proven vs. NOT:** `splice_pty.lua` (152 lines, case 33 of `splice_test.lua`) proves the SPLICE in a real PTY — byte-exact landing, caret bytes, Insert preserved, `&l:undolevels` boundary, one undo step — but against a **THIN probe guard, no socket, no peer** ("the guard itself is S2's suite + T10c's fully-wired re-proof", `splice_pty.lua:6-9, 38-41`). So T10c Neovim = the **fully-wired** re-proof: real `guard.lua` + `client.lua` + `actions.lua` + `splice.lua` + `statusline.lua` over the real `vim.uv` pipe to a fake daemon, finals delivered by protocol, Start/Stop/Cancel via the real command/`<Plug>` surface. | `splice_pty.lua:1-11, 38-41`; README:242-245 |
| F6 | **Socket path is not injectable by env other than XDG:** `init.socket_path()` = `$XDG_RUNTIME_DIR/voice-typing/control.sock` ("never a /tmp fallback"), nil + reason when unset. The fake peer must therefore bind at `<scratch>/xdg/voice-typing/control.sock` (short mktemp prefix keeps it < 108 bytes). `setup{deps.socket_path}` can override, but T10c should use the real resolution. | `init.lua:32-43, 135`; `actions.lua:15, 52, 65-67, 224` |
| F7 | **Existing fake peer is a CLIENT-side transport peer, not a scripted daemon:** `integrations/neovim/tests/fake_peer.py` (189 lines) speaks split/coalesce/oversize/eof/invalid_utf8/write_watchdog/quit; its client handler echoes `starting`/`listening` then sends invalid UTF-8. It has no "scripted final → wait `applied{seq}` → ended" role. **S2 (parallel contract) lands `tests/pi_t10c_fake_daemon.mjs`** — a scripted native-v1 daemon (`node:net`, JSONL frame log, control file `script.jsonl`: `final <text>` / `finish` / `abort <reason>` / `never-ack`; logs `stop`/`cancel`/`lost` verbatim; ACK-wait). Same v1 wire as the Neovim client → S3 **consumes it as the contract** (item INPUT names "private fixture/evidence setup from P1.M2.T3.S2"). Do not edit `fake_peer.py` (T2.S1 smoke contract). | `fake_peer.py:5-20, 116-173`; S2 PRP Task 1 |
| F8 | **Public surface (S4):** `require("voice_typing").setup{}` registers `:VoiceTyping start\|stop\|cancel` (`command=true`, `force=false` refuses a foreign command), four `<Plug>VoiceTyping{Toggle,Start,Stop,Cancel}` hooks in n AND i, and the statusline feed — **NO default bindings**; user mappings come only via `setup{mappings=…}` (`toggle.lua:71`), `<Plug>` defs at `toggle.lua:92/96/131`. The T10c scenario supplies its OWN opt-in Insert-mode mapping in the isolated instance (user-owned) to press Start/Stop from Insert without leaving a nonempty draft. | `init.lua:161, 179`; `toggle.lua:71-131`; README:361-382 |
| F9 | **Timers:** `uv.new_timer` appears ONLY at `client.lua:38` and `transport.lua:23` (protocol ping/lease/start-cap/ACK/write-watchdog through the injectable `{clock,set_timer,clear_timer}` seam). `statusline.lua`, `toggle.lua`, `actions.lua`, `splice.lua`, `guard.lua`, `target.lua` have **zero** timers. "No timer-driven insertion" scan = timers confined to those two files AND buffer mutation confined to `splice.lua`, called only from the `on_offer` path. | grep `new_timer\|timer_start\|deferred_fn` over `lua/voice_typing/*.lua` |
| F10 | **No subprocess/download surface today:** grep for `jobstart|vim.system|io.popen|os.execute|systemlist|curl|wget|download|huggingface|whisper-stream` over the adapter Lua = **0 hits**. The notice file states the `whisper-stream` child (`audio.lua` `jobstart`) was "deliberately NOT adopted". Static scan turns this into a regression gate. | grep over `integrations/neovim/lua/voice_typing/*.lua`; `THIRD_PARTY_NOTICES.md:44-50` |
| F11 | **Attribution:** `THIRD_PARTY_NOTICES.md` (58 lines) cites whisper.nvim commit `43b9317`, MIT OR Apache-2.0 (MIT option), verbatim MIT text, a borrowed/adapted table (recording toggle mapping pattern; lualine/statusline presentation) and a NOT-adopted list. Adapted modules carrying headers: `statusline.lua` ("PRD §4.8.1 C; P1.M2.T2.S5") and `toggle.lua` ("PRD §4.10; P1.M2.T2.S5"). README checklist: "Attribution headers on both modules". | `THIRD_PARTY_NOTICES.md:3-6, 11, 37-50`; first lines of `statusline.lua`, `toggle.lua` |
| F12 | **README T10c checklist already ticks all pieces except one**, which defers to THIS task: "Label proven inside the real statusline engine (`nvim_eval_statusline`) in a real nvim session — **live-Insert proof is T10c's (P1.M2.T3.S3)**". README section "Test suite" documents `timeout 120 integrations/neovim/tests/run.sh` (Levels 1-3 incl. the PTY undo case) as the hermetic gate. | `README.md:92-108, 406-423` |
| F13 | **Existing gate must stay green:** `integrations/neovim/tests/run.sh` — Level 1 loadfile, Level 2 `run.lua` (69 vectors + fake client), 2b `target_guard_test.lua`, 2c `splice_test.lua` (drives `pty_undo_probe.py`), 2d `ui_test.lua`, 2e `actions_test.lua`, 2f `setup_test.lua`, Level 3 real pipe vs `fake_peer.py`; prints `run.sh: ALL GREEN`; inner timeouts per level, caller wraps ≥150 s. | `tests/run.sh:1-77` |
| F14 | **ACCEPTANCE state:** row #14 (`tests/ACCEPTANCE.md:47`) reads `**PARTIAL — T10a/b PASS (automated, hermetic); T10c/d pending**` and names "T10c (real editors in PTYs) is P1.M2.T3.S2/S3". S1's section is at `:293` (`## T10a/b + generic regression gate (P1.M2.T3.S1, 2026-11-28 @ HEAD `8ab3fb3`)`). **S2 (parallel) will also append a dated `## T10c — Pi + stock Pi-Bolt …` section and edit row #14's T10c clause** → S3 must be order-robust (CRITICAL #6). Rows are very long single lines → exact-anchor edits only. | `tests/ACCEPTANCE.md:47, 293`; S2 PRP Task 6 |
| F15 | **Gate row obligations (T10c), Neovim-relevant tail:** "…unsaved Neo[vim] target, no system/server fallback or touch of a second target, non-default XDG, and both editor clients agreeing on protocol/Unicode padding vectors"; setup: "isolated headless/PTY plus editor event barriers; keep shada/swap/user settings out … launch … Neovim from identified binaries"; evidence: resolved version + stock provenance, actionable Start/Stop/Cancel, exact UTF-8 text/caret and one Undo per final next to user edits, no edit after invalidation (incl. edit-and-return). Bounds: bounded shutdown + process-group teardown on every exit, short private runtime/socket paths, bounded artifacts, barriers not sleeps, never the production unit/PipeWire/clipboard. | `verification.md:10, 13-14` |
| F16 | **Caret unit:** `nvim_win_get_cursor`/`getcurpos()` col is a **0-based byte index** — "exact byte caret" is directly assertable; Unicode final vectors exist as the shared pad vectors (`tests/fixtures/editor_v1.json`, mirrored by `tests/vectors.lua`). | `splice_pty.lua:28-32, 86-93`; README:112 |

## §1 — THE T10C NEOVIM RUNNER DESIGN

**Process model (single binary):**
```
tests/nvim_t10c_pty.py (python, .venv; env-gated NVIM_T10C=1)
├─ scratch = mktemp -d /tmp/vt-nvimc.XXXXXX   (short: socket < 108 B; /tmp is RAM → bounded)
│   ├─ bin/nvim -> /usr/bin/nvim ; bin/{wtype,ydotool,wl-copy,hyprctl,playerctl,pactl,tmux} = tripwire shims
│   ├─ home/ xdg/{config,cache,data,state} xdg-runtime/ cwd/ draft/ out/
├─ peer: node tests/pi_t10c_fake_daemon.mjs <xdg-runtime>/voice-typing/control.sock <out>/peer.jsonl
└─ child (pty.fork → session leader): env = {HOME, XDG_* , XDG_RUNTIME_DIR, PATH=bin, TERM=xterm-256color,
     LANG/LC_ALL=C.UTF-8, NVIM_T10C_RESULTS=<out>/results.json, NVIM_T10C_DRAFT=<draft>/COMMIT_EDITMSG}
     NO DISPLAY / WAYLAND_DISPLAY / DBUS_SESSION_BUS_ADDRESS / EDITOR / VISUAL
     argv: nvim -u NONE --clean -i NONE -n --headless? NO — real PTY, so: -u NONE -i NONE -n
           --cmd 'set noswapfile nobackup nowritebackup undofile? shada=...' -S integrations/neovim/tests/t10c_wired.lua <draft>
```
Driver duties (clone from `pty_undo_probe.py`): answer DA/CPR, settle, **type real keystrokes**,
barrier on results-file phase markers (never sleeps beyond the settle/gap race guards), watchdog
40 s/scenario, teardown SIGTERM→SIGKILL pgid + peer SIGTERM + `rmtree(scratch)` on every exit.

**In-editor script `integrations/neovim/tests/t10c_wired.lua`** (new): the ONLY test code inside
nvim. It (1) asserts isolation (`runtimepath`/`packpath` free of `whisper.nvim`, `require"whisper"`
fails), (2) wires the REAL adapter: `require("voice_typing").setup{ statusline=true, mappings={
{i,"<M-d>",{plug="Toggle"}},{i,"<M-s>",{plug="Stop"}},{i,"<M-x>",{plug="Cancel"}} }` (opt-in
user mappings — confirm the exact `mappings` shape from `toggle.lua`/`setup_test.lua` at impl time),
(3) starts in Insert in a **nonempty, modified, unsaved** buffer whose file is on disk, (4) runs the
scenario list by phase machine writing JSON rows (buffer text via `nvim_buf_get_lines`, caret via
`nvim_win_get_cursor`, mode, changedtick, statusline via `nvim_eval_statusline`, maparg table).

**Scenario matrix (each → `pass|fail|blocked` + evidence pointer):**
1. `version_provenance` — `nvim --version`, `readlink -f`, "v0.12.6" recorded by the runner.
2. `reference_absent_isolation` — F2 assertions + full scenario still passes.
3. `no_default_bindings` — before the opt-in `setup{mappings}`, after `setup{}`: `maparg` over all
   n/i lhs containing `VoiceTyping` → only `<Plug>VoiceTyping{Toggle,Start,Stop,Cancel}`; `:VoiceTyping`
   exists; no other lhs. (The scan test re-proves this statically.)
4. `unsaved_target_start_stop_cancel` — type user draft `pre ` (buffer `modified`, file NOT
   rewritten: disk bytes + mtime unchanged at the end); `<M-d>` from Insert → peer log
   `editor-start` (context length > 0 — log LENGTH only) → `listening`; statusline shows
   `Listening` via `nvim_eval_statusline`; `:VoiceTyping stop` (cmdline; draft untouched) → peer
   `stop` → `ended{reason:"stopped"}`; re-arm; `<M-x>` → peer `cancel` → `ended{cancelled}`; held
   final's text ABSENT from the buffer.
5. `two_finals_individually_undoable_next_to_user_edits` — user types `pre `; final 1 `"alpha "` →
   `applied{1}` (sent only after byte-exact read-back); user types `mid `; final 2 (UNICODE vector
   with CJK + combining + emoji) → `applied{2}`; caret col == byte length; then `ESC`, `u` → buffer
   == state before final 2 (`…mid `, mode/Insert restored by `A`? assert text only), `u` → before
   user's `mid `, `u` → before final 1. One undo step per final — never two, never compensating
   rewrites (changedtick deltas recorded).
6. `sticky_invalidation_move_edit_lifecycle` — arm; (a) caret move (`<Left>` in Insert) → `lost`
   arrives BEFORE the next scripted frame; (b) edit-and-return: type `X` then BS → `lost
   {edit_and_return}`; (c) BufEnter/`<C-w>s` window or buffer switch to a second file → `lost`;
   (d) lifecycle: `:VoiceTyping cancel`-free `:qa!` path in a SEPARATE nvim instance → VimLeavePre
   sends `stop`/closes (peer sees EOF). In (a)-(c): a later scripted final is never written, ONE
   warning line, and NO automatic re-pin (sticky) — a new Start is required.
7. `target_and_window_isolation` — two windows (draft file left, sentinel file right, contents
   snapshotted); run finals in the left Insert; after Stop assert right window text + cursor
   byte-identical, right file untouched; after invalidation nothing further lands in either.
8. `no_fallback_tripwire` — with the peer NOT running: Start → one `unsupported`/connect-failure
   warning, buffer unchanged, **tripwire file empty** (no wtype/ydotool/wl-copy/… exec).
9. `no_user_state_written` — after all: no swap/backup/undo/shada files anywhere under `home/`
   (`find home -type f` empty) or next to the draft; `git status --short` clean of editor drafts.

**Static scan `tests/test_neovim_adapter_limits.py`** (always-on, hermetic, no nvim): forbidden
tokens absent from `integrations/neovim/lua/voice_typing/*.lua` (`jobstart`, `vim.system`,
`io.popen`, `os.execute`, `systemlist`, `curl`, `wget`, `download`, `huggingface`, `whisper-stream`,
`whisper_stream`, `require("whisper"`, `require 'whisper'`); `uv.new_timer|timer_start|deferred_fn`
only in `client.lua`/`transport.lua`; `nvim_buf_set_text|nvim_buf_set_lines` only in `splice.lua`;
`statusline.lua`/`toggle.lua` contain no `nvim_buf_*` writes; `nvim_buf_set_text(` reachability:
grep that `splice.apply`/`apply(` is invoked only from `actions.lua`'s offer path; default-binding
law: `vim.keymap.set(` in `toggle.lua` only with `<Plug>VoiceTyping` lhs or inside `register(mappings)`
(the opt-in path); `init.lua` creates exactly the `:VoiceTyping` user command; attribution headers
present in `statusline.lua` + `toggle.lua` and `THIRD_PARTY_NOTICES.md` carries `whisper.nvim`,
`43b9317`, `MIT`.

## §2 — DELIVERABLES
- `tests/nvim_t10c_pty.py` — NEW isolated real-nvim PTY runner (argparse `--bin` default
  `/usr/bin/nvim`, `--scenario all|name`, `--json`; `NVIM_T10C=1` gate; JSON verdict + table).
- `integrations/neovim/tests/t10c_wired.lua` — NEW fully-wired in-editor scenario script.
- `tests/test_neovim_adapter_limits.py` — NEW always-on §4.8.1 E static scan.
- `tests/ACCEPTANCE.md` — EDIT (Mode A): dated `## T10c — Neovim (P1.M2.T3.S3, <date> @ <HEAD>)`
  section (version/provenance, per-scenario table, scan result, reproduction commands, blockers) +
  row #14's T10c clause gains the Neovim result (order-robust vs S2).
- `integrations/neovim/README.md` — EDIT (Mode A): tick the live-Insert checklist line with the
  T10c evidence pointer; add a T10c results/version line (nvim v0.12.6) near the Compatibility
  section; mention the two new test entry points in "Test suite".

## §3 — BOUNDS & PROHIBITIONS
- Dual timeouts (inner GNU `timeout`, bash tool above); watchdog per scenario; SIGTERM→SIGKILL
  pgid; peer SIGTERM; `rmtree(scratch)` via finally/atexit/signal handlers.
- No tmux, DISPLAY, WAYLAND_DISPLAY, DBUS; `PATH=<private bin>` (nvim + tripwire shims only);
  no mic/model/CUDA; never `voicectl`, systemd, PipeWire, clipboard, evdev; non-default XDG.
- `nvim -u NONE -i NONE -n` + `noswapfile nobackup nowritebackup` + `shada=` off; draft files
  only under scratch; peer log + PTY ring bounded (≤64 KiB); log context LENGTH never text.
- Do NOT edit adapter Lua, `fake_peer.py`, `pty_undo_probe.py`, `splice_pty.lua`, `run.sh`
  (existing gates), `voice_typing/*`, config, PRD/tasks/snapshots, `.gitignore`, `~/src`, user nvim
  config. A real adapter defect → NAMED BLOCKER for the owning task (P1.M2.T2.S*), never fixed here.
- If S2's `tests/pi_t10c_fake_daemon.mjs` is not on disk when S3 runs: mark the wired scenarios
  `blocked (scripted v1 peer absent — P1.M2.T3.S2)` after running the static scan + existing gate;
  do not hand-roll a second daemon role inside the Neovim tree.

## §4 — VALIDATION COMMANDS
```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_neovim_adapter_limits.py -q         # static scan
timeout 150 integrations/neovim/tests/run.sh                                        # existing gate stays green
W=$(mktemp -d /tmp/t10c-nvim.XXXXXX); trap 'rm -rf "$W"' EXIT
timeout 300 env NVIM_T10C=1 .venv/bin/python tests/nvim_t10c_pty.py --bin /usr/bin/nvim --json "$W/nvim.json" | tail -n 60
ls /tmp | grep -cE 'vt-nvimc\.' ; pgrep -af 't10c_wired|pi_t10c_fake_daemon' || echo "no leftovers"
git status --short   # ONLY: 3 new test files, tests/ACCEPTANCE.md, integrations/neovim/README.md (+ research)
```

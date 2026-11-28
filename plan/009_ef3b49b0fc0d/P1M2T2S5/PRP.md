# PRP — P1.M2.T2.S5: Adapt whisper.nvim reference UI pieces

**Plan:** `plan/009_ef3b49b0fc0d` · **Parent:** P1.M2.T2 (Ship the Neovim adapter) · **PRD:** §4.8.1 C/D/E, §4.10, §6 T10c · **Consumes:** S1 client callbacks (landed), S2 target/guard + S3 splice (landed, read-only) · **Hands off to:** S4 (`actions.lua` — not yet landed; wires these pieces), P1.M2.T3.S3 (T10c Insert/PTY qualification), P1.M2.T4.S1 (README).

## Goal

**Feature Goal**: Lift exactly two small UI pieces from the MIT-licensed reference
[whisper.nvim](https://github.com/Avi-D-coder/whisper.nvim) (`/home/dustin/src/whisper.nvim`,
a development reference only) and adapt them to the native v1 session: (1) the **recording
toggle as an optional mapping pattern** → `lua/voice_typing/toggle.lua`, a pure Start/Stop
dispatcher bound only to user-supplied keys (plus an inert `<Plug>VoiceTypingToggle`); (2) the
**lualine/statusline presentation** → `lua/voice_typing/statusline.lua`, an event-fed
indicator rendering **Starting / Listening / Finishing** (PRD §4.8.1 C wording) and clearing
on every termination. Both are driven solely by S1's client callbacks, create **no timer**,
spawn **no process**, download nothing, never edit text, and never read the reference checkout
at runtime. A tripwire suite proves all of it.

**Deliverable** (additive, under `integrations/neovim/` only):
1. `lua/voice_typing/statusline.lua` — `M.new(deps)` indicator (`client_callbacks()`,
   `set_phase`, `render`, `lualine`, `statusline`) + module-level default instance
   (`M.render()` for `%{v:lua.require'voice_typing.statusline'.render()}`, `M.lualine`,
   `M.callbacks()`).
2. `lua/voice_typing/toggle.lua` — `dispatcher(actions)`, `register(actions, mappings)`,
   `unregister(bound)`, `register_plug(actions)` (`<Plug>VoiceTypingToggle` in `n` AND `i`).
3. `tests/ui_test.lua` — static tripwire scan + ~22 hermetic cases over a REAL `client.lua`
   with a fake pipe / queueing scheduler / fake clock, + 1 guarded real-runtime case.
4. `tests/run.sh` — additive "Level 2d" line. `README.md` — Mode A append. `THIRD_PARTY_NOTICES.md`
   — created (or appended when S4 already created it) with the verbatim MIT notice and the
   borrowed/adapted/not-adopted table.

**Success Definition**:
- (a) `statusline.render()` is `""` at idle, `🎙 Starting` on `connecting|starting`,
  `🎙 Listening` on `listening`, `🎙 Finishing` on `finishing`, `""` on `ended|lost|failed`;
  it changes ONLY inside client callbacks, requests `redrawstatus` only on a changed string,
  never shows recognition/seed text, and creates zero timers.
- (b) `toggle.register(actions, {})` binds nothing; `register(actions, {{mode="i",lhs="<C-g>"}})`
   binds exactly that; dispatcher: idle/ended/loss/failed → `actions.start()`, any active
  phase → `actions.stop()`; **never** `cancel()`; never touches buffers/mode/socket.
- (c) Tripwire green: no token from the do-not-adopt list and no reference path in any
  `lua/voice_typing/*.lua` outside its pre-existing allow-list; zero process/timer/edit/
  file-read calls observed during a scripted session.
- (d) `timeout 180 integrations/neovim/tests/run.sh` → `run.sh: ALL GREEN`; S1/S2/S3 suites
  unaffected; `git status --short` shows only the intended files.

## User Persona

**Target User**: a Neovim user dictating through the voice-typing daemon who wants a glanceable
state in their statusline/lualine and one optional key to start/stop — without a plugin that
hijacks keys, spawns `whisper-stream`, or downloads models. **Use Case**: map a key (or none) →
press it in Insert → `🎙 Listening` appears → finals splice (S3) → press again → `🎙 Finishing`
→ clears. **Pain Points**: reference plugins that bind `<C-g>` by default, insert text on a
timer, and replace user keymaps; status text that leaks transcript.

## Why

- PRD §4.8.1 E names whisper.nvim as the Neovim UI reference and fixes the boundary: borrow the
  toggle pattern and the statusline presentation; do NOT adopt default bindings, the
  `whisper-stream` process, model downloads, or timer-driven insertion.
- PRD §4.8.1 C requires nonblocking Starting / Listening / Finishing shown in-editor and cleared
  on termination; §4.10 makes every shortcut user-owned (opt-in mappings only).
- S1's README already reserves this seam: "S5 — consume `on_state`/`on_listening`/`on_finishing`/
  `on_ended`/`on_loss`". T10c lists "status" as a per-editor check.

## What

### Success Criteria
- [ ] Both modules carry the attribution header; `THIRD_PARTY_NOTICES.md` carries the verbatim
  MIT text (Copyright (c) 2025 Avi Dessauer), commit `43b9317`, the dual-license note, and the
  borrowed/adapted/not-adopted table; README append documents lualine, `statusline=` and
  opt-in mapping examples in plain Lua + a T10c checklist for these pieces.
- [ ] Zero default bindings; `<Plug>VoiceTypingToggle` exists in `n` and `i`; user mappings
  bind exactly what was supplied.
- [ ] Statusline driven only by v1 session events; no timer; no transcript; clears on
  `ended`/`lost`/`failed`; exposes `last_end`/`last_context`/`last_error` for S4's warnings.
- [ ] Tripwire suite green (static + dynamic); run.sh green; nothing outside
  `integrations/neovim/` modified.

## All Needed Context

### Context Completeness Check
_Pass._ Research note §0 lists every borrowed/not-adopted reference piece with file:line and the
token signature the tripwire forbids; §1 lists the landed seams (client callbacks, injectable
schedule/timers, run.sh levels, suite shape); §2 the Pi precedent to mirror; §3 the hazards
(S4 not landed, per-mode `<Plug>`, timerless refresh, `v:lua` form). A newcomer needs only this
PRP, the research note, `client.lua`'s callback table, and `tests/target_guard_test.lua` L1-45.

### Documentation & References
```yaml
- docfile: plan/009_ef3b49b0fc0d/P1M2T2S5/research/whisper_nvim_ui_adaptation.md
  why: "§0 reference facts (commit/license/borrowed pieces/do-not-adopt tokens), §1 landed seams, §2 Pi precedent, §3 hazards"
  critical: "§0's token table IS the static-tripwire spec; §3 #1–#5 are load-bearing"
- file: integrations/neovim/lua/voice_typing/client.lua          # S1 — READ-ONLY. callbacks table (on_state/on_listening/on_offer/on_finishing/on_ended/on_loss/on_error), _dispatch generation guard, deps.schedule/clock/set_timer/clear_timer seams
- file: integrations/neovim/README.md                            # callbacks table + "Sibling boundaries" (S5 contract); S5 APPENDS a section
- file: integrations/neovim/tests/target_guard_test.lua          # suite shape to copy: watchdog L18-21, package.path L23, T/ok helpers, injected fakes
- file: integrations/neovim/tests/client_fake_test.lua           # S1 fake-transport pattern for driving a REAL client (reuse its helpers if exported; else a ~30-line fake: connect/write/close recording, frame injection)
- file: integrations/neovim/tests/run.sh                         # additive "Level 2d" hook (one echo + one timeout line)
- file: integrations/pi/test/ui-tripwire.test.ts                 # STATIC scan design: strip full-line comments (attribution prose), forbidden-path list, per-file allow-list deviations
- file: integrations/pi/THIRD_PARTY_NOTICES.md                   # notices shape: verbatim MIT + borrowed/adapted/not-adopted table
- file: integrations/pi/src/ui/indicator.ts                      # header style + "borrowed mechanics → ours / NOT adopted" bullets
- file: /home/dustin/src/whisper.nvim/LICENSE-MIT                # copy VERBATIM at dev time (read-only); also lua/whisper/init.lua, config.lua, audio.lua L36-42, README L110-125
- url: https://neovim.io/doc/user/vimfn.html#v:lua
  why: "statusline entry form %{v:lua.require'voice_typing.statusline'.render()}"
  critical: "v:lua takes a function CALL expression; keep a module-level render() with no args"
- url: https://neovim.io/doc/user/api.html#nvim_eval_statusline()
  why: "guarded real-runtime proof that the %{…} string renders the label (nvim ≥ 0.10)"
- url: https://neovim.io/doc/user/map.html#%3CPlug%3E
  why: "<Plug> mappings are per-mode and inert until a user maps to them (remap=true)"
  critical: "define the plug in n AND i; an inoremap to a plug missing in i inserts the rhs literally"
- url: https://neovim.io/doc/user/various.html#:redrawstatus
  why: "event-driven statusline refresh after a phase change (no timer)"
- url: https://github.com/Avi-D-coder/whisper.nvim
  why: "reference README 'Lualine Integration' — the presentation being adapted"
- docfile: plan/009_ef3b49b0fc0d/architecture/editor_apis.md
  why: "L17-24 Neovim: vim.schedule for editor API from libuv; nvim v0.12.6 pin; optional mappings must not leave Insert"
```

### Current Codebase tree (relevant slice)
```bash
integrations/neovim/
├── lua/voice_typing/{init,protocol,transport,client,target,guard,splice}.lua   # S1/S2/S3 — READ-ONLY
├── tests/{run.sh,run.lua,vectors.lua,client_fake_test.lua,target_guard_test.lua,splice_test.lua,transport_pipe_test.lua,splice_pty.lua,pty_undo_probe.py,fake_peer.py}
└── README.md                                                                   # S5 APPENDS
# NOT present at research time: lua/voice_typing/actions.lua (S4), THIRD_PARTY_NOTICES.md
```

### Desired Codebase tree with files to be added
```bash
integrations/neovim/lua/voice_typing/statusline.lua   # event-fed Starting/Listening/Finishing indicator (lualine + statusline), zero timers
integrations/neovim/lua/voice_typing/toggle.lua       # Start/Stop toggle dispatcher + opt-in mappings + <Plug>VoiceTypingToggle
integrations/neovim/tests/ui_test.lua                 # static tripwire + scripted-session dynamic tripwire + guarded real case
integrations/neovim/tests/run.sh                     # + "Level 2d: UI tripwire suite (P1.M2.T2.S5)" line (additive)
integrations/neovim/THIRD_PARTY_NOTICES.md            # NEW (or APPEND if S4 created it): MIT notice + borrowed/adapted/not-adopted
integrations/neovim/README.md                        # APPEND "UI pieces adapted from whisper.nvim (P1.M2.T2.S5)" [Mode A]
```
Flat module names are deliberate: `run.sh` Level 1 only globs `lua/voice_typing/*.lua`.

### Known Gotchas of our codebase & Library Quirks
```lua
-- CRITICAL #1 — NO DEFAULT BINDING. register(actions, {}) / register(actions, nil) ⇒ zero keymaps. Only opts entries bind. <Plug>VoiceTypingToggle is inert by nature (n + i).
-- CRITICAL #2 — TOGGLE = START/STOP ONLY. Never dispatch cancel(); never inspect mode/buffer/caret yourself (actions.start refuses non-Insert with a visible reason).
-- CRITICAL #3 — STATUSLINE IS EVENT-FED. Phase changes happen ONLY inside client callbacks (or set_phase for tests). NO uv.new_timer / vim.defer_fn anywhere in these two files. Refresh = vim.cmd("redrawstatus") (pcall, injectable) and only when the string changed.
-- CRITICAL #4 — NO TRANSCRIPT. Labels are fixed strings. on_offer is NOT consumed; seed/partial/final text never reaches render() (PRD: transcript must not appear in status).
-- CRITICAL #5 — NOTHING FROM THE DO-NOT-ADOPT LIST: no jobstart/vim.system/io.popen/os.execute, no download/curl/huggingface, no new_timer/defer_fn, no nvim_buf_set_text/set_lines/nvim_put/feedkeys/normal!/startinsert, no setreg/clipboard, no keymap save/restore, no io.open. (Only splice.lua may set_text; only client/transport may use timers — pre-existing.)
-- CRITICAL #6 — NO REFERENCE PATH AT RUNTIME. Source headers name project + URL + commit only; "/home/dustin/src/whisper.nvim" appears ONLY in README/NOTICES prose. No require("whisper…") anywhere.
-- CRITICAL #7 — CALLBACKS RUN UNDER vim.schedule (client._dispatch, generation-guarded): calling vim.cmd/vim.api inside them is legal; do NOT wrap again. The indicator itself never schedules.
-- CRITICAL #8 — PHASE MAP: connecting→starting (render "Starting"), starting→starting, listening→listening, finishing→finishing, ended→ended, lost→loss, failed→failed. on_error(code) ⇒ phase failed + last_error=code. render "" for idle/ended/loss/failed.
-- CRITICAL #9 — <Plug> IS PER-MODE: define <Plug>VoiceTypingToggle with vim.keymap.set("n", …) AND ("i", …, {silent=true}); user binds via vim.keymap.set("i","<C-g>","<Plug>VoiceTypingToggle",{remap=true}) or via register().
-- CRITICAL #10 — S4 IS NOT LANDED: modules take a duck-typed actions={start,stop,state→{phase=…}}. Task 0 re-checks for actions.lua; if present, document the real wiring but keep the duck-typed contract.
-- CRITICAL #11 — SUITE DISCIPLINE: own file, own 45 s watchdog, `timeout 60 nvim --headless -u NONE -i NONE -n -S tests/ui_test.lua`; XDG/socket never touched (fake transport); AGENTS.md two-timeout rule on every nvim call.
-- CRITICAL #12 — MULTIBYTE ICON: "🎤" = 4 bytes / ~2 cells; keep labels ASCII, icon configurable (opts.icon), no width math in Lua (statusline/lualine handle it).
```

## Implementation Blueprint

### Data models and structure
```lua
-- statusline.lua (pure data)
M.PHASE = { IDLE="idle", STARTING="starting", LISTENING="listening", FINISHING="finishing", ENDED="ended", LOSS="loss", FAILED="failed" }
M.LABEL = { starting="Starting", listening="Listening", finishing="Finishing" }   -- PRD §4.8.1 C; everything else renders ""
local STATE_TO_PHASE = { connecting="starting", starting="starting", listening="listening", finishing="finishing", ended="ended", lost="loss", failed="failed" }
-- Indicator fields: phase, last_end = {kind="ended"|"loss"|"failed", reason=?, recoverable=?},
--                    last_context = {seeded=true|false|nil, reason=?}, last_error = string|nil
-- render(opts) → "" | (opts.icon or "🎤") .. " " .. LABEL[phase]
-- statusline() → "" | "%#VoiceTyping" .. Phase .. "#" .. render() .. "%*"   (hls defined once, default=true, pcall)
-- toggle.lua
-- dispatcher(actions): if actions.state().phase is idle/ended/loss/failed (or nil) → actions.start() else actions.stop()
-- register(actions, mappings) → bound = { {mode, lhs}, … }   -- mappings: array of {mode="i"|"n"|…, lhs="<C-g>", desc=?}
```

### Implementation Tasks (ordered by dependencies)
```yaml
Task 0: VERIFY SEAMS. Read client.lua Client.new/callbacks/_dispatch; confirm tests/run.sh shape; grep -l 'new_timer' lua/voice_typing/*.lua (expect client.lua + transport.lua only — record the set as the allow-list) and 'nvim_buf_set_text' (expect splice.lua only). Check for lua/voice_typing/actions.lua and THIRD_PARTY_NOTICES.md (create vs append). Absent client callbacks ⇒ STOP and report.
Task 1: CREATE lua/voice_typing/statusline.lua
  - IMPLEMENT M.new(deps) → Indicator with: set_phase(phase, detail) (records last_end/last_context/last_error; requests redraw when render() changes), client_callbacks() returning ONE table {on_state, on_listening, on_finishing, on_ended, on_loss, on_error} that maps via STATE_TO_PHASE (on_offer deliberately ABSENT), render(opts), lualine() (component fn), statusline(), active(), reset()
  - IMPLEMENT module-level default: M.default() (lazy singleton), M.render(opts), M.lualine, M.statusline(), M.callbacks() (= default:client_callbacks()), M.PHASE, M.LABEL
  - deps: { redraw = function() pcall(vim.cmd, "redrawstatus") end, icon = "🎤" } (tests inject spies)
  - HEADER: attribution + borrowed/adapted/not-adopted bullets (Critical #6 wording)
  - FOLLOW: integrations/pi/src/ui/indicator.ts header + "render-only" law; client.lua doc-comment style
Task 2: CREATE lua/voice_typing/toggle.lua
  - IMPLEMENT dispatcher(actions) (Critical #2), register(actions, mappings) → vim.keymap.set(mode, lhs, dispatcher, {silent=true, desc=desc or "Voice typing: start/stop dictation"}) per entry, validating mode ∈ {"n","i","v","s","x","o"} and non-empty lhs (error() loudly — a config mistake must not fail silently); unregister(bound) → vim.keymap.del; register_plug(actions) → <Plug>VoiceTypingToggle in "n" and "i" (Critical #9), returns true
  - HEADER: attribution — borrowed: whisper.nvim init.lua L11-16 keymap loop shape + audio.lua L36-42 toggle dispatcher; adapted: no default key/modes, Start/Stop instead of record toggle, no cancel, Insert-preserving Lua callback
Task 3: CREATE tests/ui_test.lua (research §1 suite shape; §0 token table)
  - STATIC: for each lua/voice_typing/*.lua read as text, strip comments (`--` to EOL when at line start or preceded by whitespace), assert forbidden tokens absent OUTSIDE the Task-0 allow-list: jobstart|vim.system|io.popen|os.execute|vim.fn.system ; download|curl|wget|huggingface ; new_timer|defer_fn ; nvim_buf_set_text|nvim_buf_set_lines|nvim_put|feedkeys|normal!|startinsert|stopinsert ; setreg|clipboard|"+|"* ; io.open|readfile ; /home/dustin|whisper-stream|require(%s*["']whisper|%f[%w]whisper%.nvim
  - DYNAMIC (real client.lua + fake transport + QUEUEING schedule + counting fake timers): scripted session editor-start → starting → listening → final(seq 1) → finishing → ended; flush after each frame; assert phase sequence + render strings + redraw count == number of distinct string changes + set_timer calls == client-only count + io.open/readfile spy == 0
  - cancel path: client:cancel() then inject `final` → no offer, phase finishing → ended("cancelled") → ""; loss path: lease fake-fire → phase loss, last_end.kind="loss" → ""; reject path: {"ok":false,"error":"busy"} → phase failed, last_error="busy"
  - toggle: fake actions recorder — idle→start only; starting/listening/finishing→stop only; cancel never called; register({}, …) binds 0; register(one) binds exactly one in that mode with silent; unregister removes; plug present in n AND i; real nvim_get_keymap shows no non-<Plug> VoiceTyping lhs after register(actions, {})
  - GUARDED REAL CASE: under real nvim (skip loudly otherwise) drive default instance to listening; vim.api.nvim_eval_statusline("%{v:lua.require'voice_typing.statusline'.render()}", {}).str contains "Listening"; statusline() highlight groups resolve (nvim_get_hl by name does not error)
Task 4: ADDITIVE hook in tests/run.sh: echo "== Level 2d: UI tripwire suite (P1.M2.T2.S5) ==" + `timeout 60 "$NVIM" --headless -u NONE -i NONE -n -S tests/ui_test.lua || status=1` (after Level 2c)
Task 5: DOCS — README.md APPEND "[Mode A] UI pieces adapted from whisper.nvim (P1.M2.T2.S5)": attribution paragraph; borrowed-vs-adapted-vs-not-adopted table; lualine snippet (`lualine_x = { require('voice_typing.statusline').lualine, … }`); `statusline` snippet (`set statusline+=…\%{v:lua.require'voice_typing.statusline'.render()}`); opt-in mapping examples (register + <Plug> + inoremap), "no default binding"; verified version nvim v0.12.6; "checkout not required at install/runtime"; T10c checklist for these pieces; note on S4 wiring (merge M.callbacks() into client.new). THIRD_PARTY_NOTICES.md per Task 0 (create/append) with LICENSE-MIT verbatim + dual-license note + table.
Task 6: VALIDATE (below) + scope guard.
```

### Implementation Patterns & Key Details
```lua
-- statusline.lua — the ONLY place phase changes happen: inside client callbacks
function Indicator:set_phase(phase, detail)
  detail = detail or {}
  local before = self:render()
  self.phase = phase
  if detail.kind then self.last_end = { kind = detail.kind, reason = detail.reason, recoverable = detail.recoverable } end
  if detail.context then self.last_context = detail.context end
  if detail.err then self.last_error = detail.err end
  if self:render() ~= before then self._redraw() end   -- pcall'd redrawstatus; zero timers
end
function Indicator:client_callbacks()
  return {
    on_state = function(s) self:set_phase(assert(STATE_TO_PHASE[s], "unknown client state: " .. tostring(s))) end,
    on_listening = function(seeded, why) self.last_context = { seeded = seeded, reason = why } end,
    on_finishing = function() end,                         -- on_state("finishing") already moved the phase
    on_ended = function(reason, recoverable) self.last_end = { kind = "ended", reason = reason, recoverable = recoverable } end,
    on_loss = function(reason) self.last_end = { kind = "loss", reason = reason } end,
    on_error = function(code) self:set_phase(M.PHASE.FAILED, { err = code }) end,
  }                                                        -- on_offer is intentionally NOT here (Critical #4)
end
-- toggle.lua — borrowed dispatcher shape (audio.lua L36-42), adapted to explicit Start/Stop
function M.dispatcher(actions)
  return function()
    local st = actions.state()
    local phase = type(st) == "table" and st.phase or st
    if phase == "starting" or phase == "listening" or phase == "finishing" then actions.stop() else actions.start() end
  end
end
```

### Integration Points
```yaml
WIRES (landed): 'client.new({callbacks = vim.tbl_extend("keep", statusline.callbacks(), other)}) — every callback already runs under vim.schedule with a generation guard'
HAND-OFF: 'S4 actions.setup() merges statusline.callbacks() and calls toggle.register(actions, opts.mappings) / toggle.register_plug(actions); P1.M2.T3.S3 proves the label in a real Insert PTY and that the mapping leaves Insert intact; P1.M2.T4.S1 refreshes the top-level README'
DOCS: 'README append [Mode A]; THIRD_PARTY_NOTICES.md (MIT verbatim, Copyright (c) 2025 Avi Dessauer, commit 43b9317, MIT OR Apache-2.0 — MIT relied upon)'
RUNNER: 'tests/run.sh Level 2d (additive); Level 1 glob already covers the two flat modules'
```

## Validation Loop

### Level 1: Syntax (after each file)
```bash
cd /home/dustin/projects/voice-typing
for f in statusline toggle; do SYNTAX_FILE=integrations/neovim/lua/voice_typing/$f.lua timeout 20 nvim --headless -u NONE -i NONE -n \
  -c 'lua assert(loadfile(os.getenv("SYNTAX_FILE"))); print("OK " .. os.getenv("SYNTAX_FILE"))' -c 'qa!'; done
# Expected: two "OK …" lines, exit 0
```

### Level 2: The new suite (hermetic; fake pipe, queueing scheduler, fake clock)
```bash
timeout 60 nvim --headless -u NONE -i NONE -n -S integrations/neovim/tests/ui_test.lua; echo "exit=$?"
# Expected: "ui_test: ALL GREEN (N pass, 0 fail)" incl. the static scan; exit=0; guarded real case PASS (or a loud SKIP outside nvim)
```

### Level 3: Default-install discipline (real nvim, no config)
```bash
timeout 30 nvim --clean --headless \
  -c 'set rtp+=integrations/neovim' \
  -c 'lua local T=require("voice_typing.toggle"); local a={start=function() end,stop=function() end,state=function() return {phase="idle"} end}; T.register(a, {}); T.register_plug(a); local leak=0; for _,m in ipairs(vim.api.nvim_get_keymap("n")) do if m.lhs:find("VoiceTyping") and m.lhs:sub(1,5)~="<Plug" then leak=leak+1 end end; assert(leak==0,"default binding leaked"); assert(#vim.api.nvim_get_keymap("i")==0,"insert binding leaked"); local b=T.register(a, {{mode="i",lhs="<C-g>"}}); assert(#vim.api.nvim_get_keymap("i")==1,"user mapping missing"); T.unregister(b); assert(#vim.api.nvim_get_keymap("i")==0,"unregister failed"); print("OK: no default bindings; <Plug>VoiceTypingToggle n+i; user mapping honored")' \
  -c qa! 2>&1 | tail -2
# Expected: "OK: no default bindings; <Plug>VoiceTypingToggle n+i; user mapping honored"
```

### Level 4: Full runner + scope guard
```bash
timeout 180 integrations/neovim/tests/run.sh 2>&1 | tail -3      # "run.sh: ALL GREEN"; Levels 1,2,2b,2c,2d,3 all pass
git status --short                                                # ONLY: statusline.lua, toggle.lua, tests/ui_test.lua (new), THIRD_PARTY_NOTICES.md (new/append), README.md (append), tests/run.sh (one additive block)
grep -nE 'jobstart|vim\.system|io\.popen|os\.execute|new_timer|defer_fn|download|curl|huggingface|whisper-stream|/home/dustin|nvim_put|feedkeys|setreg' \
  integrations/neovim/lua/voice_typing/statusline.lua integrations/neovim/lua/voice_typing/toggle.lua   # 0 hits (comments included — headers name project+URL only)
grep -c 'Copyright (c) 2025 Avi Dessauer' integrations/neovim/THIRD_PARTY_NOTICES.md                 # ≥1
```

## Final Validation Checklist

### Technical Validation
- [ ] Level 1 syntax OK for both modules; Level 2 suite green; Level 3 discipline check prints OK; Level 4 `run.sh: ALL GREEN`.
- [ ] Zero timers/processes/edits/file-reads/clipboard in `statusline.lua` and `toggle.lua` (static + dynamic).
- [ ] Phase sequence and render strings match Critical #8 exactly; redraw requested only on string change.

### Feature Validation
- [ ] No default binding; `<Plug>VoiceTypingToggle` in `n` and `i`; user mappings bind exactly; unregister works.
- [ ] Toggle dispatches only Start/Stop; never Cancel; never inspects the editor itself.
- [ ] Statusline never shows transcript/seed; clears on `ended`/`lost`/`failed`; `last_end`/`last_context`/`last_error` populated for S4.

### Code Quality / Documentation
- [ ] Attribution headers on both files; notices file with verbatim MIT + table; README append covers lualine, statusline, mappings, versions, checkout-not-required, T10c checklist.
- [ ] No edits to S1/S2/S3 modules, `voice_typing/*`, `integrations/pi/*`, user config; every nvim call under `timeout`.

---

## Anti-Patterns to Avoid
- ❌ Don't bind any default key or adopt `<C-g>`/`{n,i,v}` defaults (Critical #1/#9).
- ❌ Don't add a refresh timer, a blink animation, or any `defer_fn`/`new_timer` (Critical #3/#5).
- ❌ Don't render partial/final/seed text, "Processing…", or word counts (Critical #4).
- ❌ Don't make the toggle a Cancel, or let it check mode/buffer itself (Critical #2/#10).
- ❌ Don't read, `require`, `source`, or `runtime` anything from `/home/dustin/src/whisper.nvim` (Critical #6).
- ❌ Don't put modules in `lua/voice_typing/ui/` (Level 1 glob would skip them) or hook tests by editing existing suites (additive Level 2d only).

## Confidence Score
**8/10** — every borrowed and forbidden reference piece is pinned by file:line and token; the consumed seam (client callbacks) is landed and documented in the sibling README; the Pi adapter provides a 1:1 precedent for header, tripwire and notices; the suite shape to copy is in-repo. Residual risks: S4 not landed (handled by the duck-typed contract + Task 0 re-check) and the `v:lua` statusline form (proven by the guarded real case).

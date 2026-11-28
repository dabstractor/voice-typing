# PRP — P1.M3.T2.S2: Expose Neovim setup, Lua actions, `:VoiceTyping` command and opt-in plugs (BUG-004)

## Goal

**Feature Goal**: Make the Neovim adapter installable and usable as shipped (BUG-004 / PRD §4.8.1 D):
`require('voice_typing').setup(opts)` builds ONE controller (S1's `actions.new`) and exposes it through
every entry point — Lua `start/stop/cancel/state`, the `:VoiceTyping start|stop|cancel` user command
(registered non-overwriting, `force=false`), and mode-appropriate **opt-in** `<Plug>VoiceTypingStart/
Stop/Cancel/Toggle` hooks (defined in "n" and "i" as Lua callbacks; NO user keys by default). Stop
during Insert is **Insert-safe** (callback / `<Cmd>…<CR>`, never typed `:`); Start from Normal /
command-line **visibly refuses** the ineligible mode (never arms globally); loss on `InsertLeave` is NOT
relaxed. Setup/teardown is idempotent, tracks only what it owns (command, mappings, plugs, augroup) so
collisions/teardown can't clobber other plugins, and a re-setup never reloads over an active target
(old generation is stopped+closed first; stale closures can't splice against the new client).

**Deliverable** (FIVE files; all under `integrations/neovim/`):
1. `lua/voice_typing/init.lua` — EDIT: add `setup(opts)`, `start/stop/cancel/state`, `teardown()`; keep
   `protocol/transport/client` exports + `socket_path()` untouched; update the header comment.
2. `lua/voice_typing/toggle.lua` — EDIT (additive): `register_plug_actions(actions)` → owned list,
   `unregister_plugs(owned)`. Do NOT change `dispatcher`/`register`/`unregister`/`register_plug`.
3. `tests/setup_test.lua` — NEW (Level 2f): the 10-case matrix in research §3, fakes only.
4. `tests/run.sh` — EDIT: ONE line adding Level 2f after S1's 2e.
5. `README.md` — EDIT (Mode A): replace the placeholder mapping + "Wiring (S4)" sections with working
   setup/command/mapping examples, config/`deps` table and Insert-eligibility guidance.

**Success Definition**:
- (a) `timeout 150 sh integrations/neovim/tests/run.sh` → `run.sh: ALL GREEN` incl. Levels 2e (S1) and 2f.
- (b) `setup({})` in a clean headless Neovim registers exactly ONE `:VoiceTyping`, defines the four
  plugs in "n" AND "i", binds NO non-`<Plug>` key, and creates the augroup once (idempotent on re-run).
- (c) A pre-existing foreign `VoiceTyping` command is NOT overwritten (ONE warning, wiring skipped) and
  survives teardown; a foreign user mapping survives teardown; only owned mappings/plugs/command are removed.
- (d) `:VoiceTyping start` from Normal refuses visibly (warning, `client_factory` not called);
  `:VoiceTyping bogus` → usage notice, no controller call; `start|stop|cancel` all reach the same controller.
- (e) Stop via the i-mode `<Plug>VoiceTypingStop` callback while listening sends `stop` (NOT `lost`) and
  does not leave Insert; a `setup()` re-run while active stops+closes the old generation and the old
  `on_offer` closure never splices against the new client.
- (f) `VimLeavePre` → `close()` exactly once; after `teardown()` no stale command/plugs/augroup remain.
- (g) Only the five files changed; `actions.lua` (S1), client/guard/splice/target/statusline/protocol/
  transport, root README and daemon untouched.

## User Persona

**Target User**: a Neovim user who installs the plugin and wants dictation in an Insert-mode buffer with
their OWN keys; and P1.M3.T4.S1 (README sync) which summarizes this surface.

**Use Case**: `require('voice_typing').setup{ mappings = { { mode="i", lhs="<M-d>", desc="…" } } }` →
press `<M-d>` in Insert → dictation starts pinned to this buffer; press again (or `:VoiceTyping stop`, or
a `<Cmd>VoiceTyping stop<CR>` mapping) → graceful stop; `:VoiceTyping cancel` aborts. No keys bound
unless supplied.

**Pain Points Addressed**: At HEAD the Lua tree is unwired libraries — no `setup()`, no command, plugs
never registered, nothing calls `splice.apply`; the README advertises a `:VoiceTyping` surface that
doesn't exist. Also the classic trap: a mapping RHS `:VoiceTyping stop<CR>` TYPED in Insert leaves Insert
(`InsertLeave` → guard loss) — the docs must steer users to `<Cmd>`/callbacks.

## Why

- PRD §4.8.1 D requires "Lua Start/Stop/Cancel functions and opt-in insert-mode <Plug> actions";
  acceptance #14 requires the Neovim adapter to be "independently installable" with one native undoable
  edit per final. S1 provides the controller; THIS task is the surface users actually touch.
- architecture/adapters.md:17 prescribes exactly this: `toggle.dispatcher/register_plug/register` +
  statusline for `setup(opts)`, Lua entry points, `:VoiceTyping start|stop|cancel`, opt-in Insert plugs,
  Start refusing from the command line, callbacks/`<Cmd>` to avoid leaving Insert, idempotence and
  ownership tracking, `force=false`.
- It is pure Lua over S1's controller + fakes — hermetic, no daemon.

## What

Full design pinned in research §2 (API, opts, command registration, plugs, augroup, idempotence, scope).
Summary:

```lua
-- init.lua
M.setup(opts) -> actions   -- opts: mappings, deps (client_factory/socket_path/warn/vim/api/on_*), command=true, plugs=true, statusline=true
M.start() M.stop() M.cancel() M.state()   -- error() with a clear message if setup() was not called
M.teardown()               -- delete OWNED mappings/plugs/command/augroup; actions.close()
-- toggle.lua (additive)
toggle.register_plug_actions(actions) -> owned   -- <Plug>VoiceTypingStart/Stop/Cancel in "n" and "i", Lua callbacks
toggle.unregister_plugs(owned)
-- command
nvim_create_user_command("VoiceTyping", handler, { nargs=1, complete={"start","stop","cancel"}, force=false })  -- pcall; foreign ⇒ warn once, skip
-- augroup "VoiceTypingSetup" (clear=true): VimLeavePre → actions.close()
```

Laws: every entry point routes through the SAME controller instance; statusline callbacks are fanned
out explicitly per key with user callbacks (never a shallow table merge); `start()` from any non-Insert
context refuses via S1's pin-first rule with ONE visible warning; `stop` in Insert only via callback/
`<Cmd>` (typed `:` → InsertLeave → loss, by design); teardown deletes only what setup created.

### Success Criteria

- [ ] (a)–(g) under Success Definition all hold; Level 2f green inside `run.sh`.
- [ ] No default user key is bound by `setup({})`; all four plugs exist in "n" and "i".
- [ ] Foreign `VoiceTyping` command and foreign mappings are never clobbered; re-setup is idempotent.
- [ ] Insert-safe Stop proven on fakes (`stop` frame, not `lost`); Normal-mode Start refuses visibly.
- [ ] README's placeholder/"Until S4 lands" text replaced with working examples + Insert guidance.

## All Needed Context

### Context Completeness Check

_Pass._ The research note pins: S1's exact controller contract and deps keys (§0), every existing seam
with file:line (init exports, toggle API + T10c pins, guard's autocmd-based invalidation proving
Insert-safety, statusline.callbacks, run.sh level pattern, Neovim 0.12.6 `force` default) (§1), the full
API/registration/ownership/idempotence design (§2), the 10-case test matrix (§3) and the exact README
sections to replace (§4). A developer with no repo knowledge implements from it + S1's PRP.

### Documentation & References

```yaml
# MUST READ — the design, test matrix, README edit sites
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T2S2/research/neovim_setup_surface.md
  why: "§0 S1 contract + deps keys; §1 existing seams with line refs (Insert-safety proof, force=false);
        §2 pinned API/ownership/idempotence design; §3 the 10-case matrix; §4 README sections."
  section: "ALL load-bearing."

# MUST READ — the controller this task exposes (CONTRACT; lands first)
- file: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T2S1/PRP.md
  why: "actions.new(deps) → {start,stop,cancel,lost,state,close}; deps = vim/api/socket_path/warn/
        client_factory(spec)/on_*; state() → {phase,generation,pinned}; start() pins first + refuses
        with ONE warning; stop() graceful; close() idempotent; stale-closure law. S1 adds run.sh Level 2e
        and edits the README's actions section — S2 adds 2f and edits OTHER README sections."
  critical: "If actions.lua has not landed when you start: stop and report (do NOT vendor it). Read its
             client_factory(spec) call site (:568/:810) and build the default factory in the SAME spec shape."

# MUST READ — the seams being extended (read-only except the additive toggle edits)
- file: integrations/neovim/lua/voice_typing/init.lua
  why: "26 lines: protocol/transport/client exports + socket_path() (XDG or (nil,reason); never /tmp).
        KEEP everything; add setup/start/stop/cancel/state/teardown; update header :3-5."
- file: integrations/neovim/lua/voice_typing/toggle.lua
  why: "dispatcher :45; register :60 (returns bound); unregister :81; register_plug :90 (Toggle in n+i,
        returns true). T10c pins these — do NOT change them; ADD register_plug_actions/unregister_plugs."
  pattern: "vim.keymap.set(mode, '<Plug>…', callback, {silent=true, desc=…}) — the Insert-safe Lua-callback form."
- file: integrations/neovim/lua/voice_typing/guard.lua
  why: "Invalidation is AUTOCMD-based (CursorMovedI :342, InsertLeave :353, WinLeave :359, VimLeavePre
        :371); eligibility mode=='i' :151. No raw-key observer ⇒ callback/<Cmd> mappings keep Insert and
        do not revoke; typed ':' does. READ-ONLY."
- file: integrations/neovim/lua/voice_typing/statusline.lua
  why: "callbacks() :212 — fan out per key with user on_* (explicit, never a shallow merge). READ-ONLY."
- file: integrations/neovim/tests/run.sh
  why: "Levels = separate `timeout N nvim --headless -u NONE -i NONE -n -S tests/<file>` (:33-43). Add
        ONE Level 2f line after S1's 2e. PTY pattern (pty_undo_probe.py + splice_pty.lua) only if needed."

# MUST READ — the prescribed seams + the Neovim facts (force default; <Cmd> keeps Insert)
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/adapters.md
  why: ":15 fan-out law + keep init exports; :17 the exact surface prescription (setup, Lua entry points,
        :VoiceTyping, opt-in Insert plugs, Start refuses from command line, callbacks/<Cmd>, idempotence,
        ownership, verification list)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/external.md
  why: ":6 Neovim 0.12.6 nvim_create_user_command defaults force=true → use force=false; mapping
        callbacks or <Cmd>…<CR> retain Insert unlike typing ':'; <Plug> is mode-specific; vim.schedule
        is the libuv→UI bridge."
  critical: "URLs: https://neovim.io/doc/user/map.html#%3CCmd%3E · https://neovim.io/doc/user/lua.html#vim.keymap.set() · https://neovim.io/doc/user/api.html#nvim_create_user_command()"

# MUST EDIT (Mode A) — the README sections to replace
- file: integrations/neovim/README.md
  why: ":294-312 'Opt-in mappings' placeholder (<C-g> example) and :314-326 'Wiring (S4)' incl. 'Until S4
        lands, the modules stand alone' → working setup/command/mapping examples, deps/config table,
        Insert-eligibility guidance. Do NOT touch S1's actions section or root README (P1.M3.T4.S1)."

# CONTEXT — the bug being fixed
- docfile: PRD.md (bugfix PRD, Issue 4 / BUG-004)
  why: "'no setup(), no user command, register_plug/register never called outside tests… README.md:118
        promises a :VoiceTyping surface that does not exist.'"
  critical: "READ-ONLY."
```

### Current Codebase tree (excerpt)

```bash
integrations/neovim/
  lua/voice_typing/{init,toggle,guard,statusline,target,splice,client,protocol,transport}.lua   # init+toggle: EDIT; rest read-only
  lua/voice_typing/actions.lua        # ← S1 (parallel) — the controller; CONSUME
  tests/run.sh                        # EDIT: +Level 2f (S1 adds 2e)
  tests/{run.lua,vectors.lua,client_fake_test.lua,target_guard_test.lua,splice_test.lua,ui_test.lua,…}
  tests/setup_test.lua                # ← CREATE
  README.md                           # EDIT (Mode A)
```

### Desired Codebase tree

```bash
integrations/neovim/lua/voice_typing/init.lua     # MODIFIED: setup()/start/stop/cancel/state/teardown + header
integrations/neovim/lua/voice_typing/toggle.lua   # MODIFIED (additive): register_plug_actions/unregister_plugs
integrations/neovim/tests/setup_test.lua          # NEW: Level 2f (10 cases, fakes)
integrations/neovim/tests/run.sh                  # MODIFIED: +1 line (Level 2f after 2e)
integrations/neovim/README.md                     # MODIFIED: replace placeholder + S4 wiring sections
# NOTHING ELSE (no actions.lua/client/guard/splice/target/statusline/root README/daemon edits).
```

### Known Gotchas

```lua
-- CRITICAL #1 — S1 IS IN PARALLEL. If actions.lua has not landed, STOP and report; never vendor it.
--   Reconcile against the LANDED actions.lua (grep "function M.new", deps keys, client_factory(spec) call).
-- CRITICAL #2 — force=false ON THE INITIAL COMMAND REGISTRATION; pcall IT. A foreign :VoiceTyping must
--   survive setup AND teardown (command_owned=false ⇒ never nvim_del_user_command). Neovim 0.12.6
--   defaults force=true — omitting it silently clobbers another plugin.
-- CRITICAL #3 — INSERT-SAFE STOP MEANS LUA CALLBACK OR <Cmd>. Never document/emit a typed
--   ":VoiceTyping stop<CR>" RHS for Insert — typing ':' leaves Insert ⇒ InsertLeave ⇒ guard loss BEFORE
--   the command runs. Do NOT relax the guard's InsertLeave revoke to "fix" this.
-- CRITICAL #4 — START REFUSES OUTSIDE INSERT, VISIBLY. :VoiceTyping start in Normal/command-line mode
--   goes through S1's start() (pin first ⇒ pin_target refusal + ONE warning, no client). Never add a
--   "start from anywhere" path; the n-mode <Plug>VoiceTypingStart exists only so an nnoremap to it does
--   not insert the rhs literally — it refuses.
-- CRITICAL #5 — OWNERSHIP TRACKING. Record exactly what setup created: bound user mappings (register's
--   return), plugs (register_plug_actions' return), command_owned flag, augroup name. teardown deletes
--   ONLY those. Keep toggle.register/unregister/register_plug untouched (T10c pins their behavior).
-- CRITICAL #6 — FAN OUT, DON'T MERGE. For each on_* key: call statusline.callbacks()[on_x] then the
--   user's on_x. A shallow table merge with duplicate names silently drops cleanup or UI (adapters.md:15).
-- CRITICAL #7 — RE-SETUP NEVER RELOADS OVER AN ACTIVE TARGET. setup() while state().phase is active:
--   old actions.stop() (graceful, NOT cancel) → close() → rebuild. Old on_offer closures reference the
--   old generation and must never splice against the new client (S1's stale-closure law; test case 8).
-- CRITICAL #8 — NO DEFAULT KEYS. setup({}) binds nothing except <Plug> definitions. Any non-<Plug>
--   VoiceTyping lhs after setup({}) is a defect (test case 1).
-- CRITICAL #9 — DETERMINISTIC TESTS ON FAKES: inject deps.client_factory (frame recorder + phase dial),
--   socket_path stub, warn recorder; never a real socket/daemon. Headless mode is "n" — that IS the
--   Normal-mode Start case. Use vim.api.nvim_exec_autocmds("VimLeavePre", {}) to fire the hook.
-- GOTCHA #10 — run.sh: every level is its own `timeout N nvim --headless -u NONE -i NONE -n -S` line;
--   caller wraps the whole script in an outer timeout ≥150. Level 2f goes AFTER S1's 2e line.
-- GOTCHA #11 — statusline() reads the live client phase; keep opts.statusline default true but allow
--   false for users with their own UI. Do not edit statusline.lua.
```

## Implementation Blueprint

### Data models and structure

No new data model. Module-private `M._state = { actions, bound, plugs_owned, command_owned, augroup }`
in init.lua; `opts` table documented in research §2.1. Only stdlib Neovim API + the existing modules.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: PREFLIGHT (no mutation)
  - RUN: ls integrations/neovim/lua/voice_typing/actions.lua; grep -n "function M.new\|deps\.\|client_factory" it
         grep -n "Level 2e" integrations/neovim/tests/run.sh; timeout 150 sh integrations/neovim/tests/run.sh | tail -3
  - EXPECTED: actions.lua landed (else STOP + report); 2e present; run.sh ALL GREEN baseline recorded.

Task 2: EDIT toggle.lua (additive): register_plug_actions(actions) → owned list; unregister_plugs(owned).
  - Start/Stop/Cancel plugs in "n" and "i" via vim.keymap.set(mode, plug, callback, {silent, desc});
    i-mode Stop/Cancel callbacks call actions.stop()/cancel() directly (Insert-safe).
  - DO NOT touch dispatcher/register/unregister/register_plug.

Task 3: EDIT init.lua: setup(opts) (defaults per research §2.1; explicit on_* fan-out; pcall'd
        force=false command; plugs via Task 2; user mappings via toggle.register; augroup VimLeavePre →
        close()), start/stop/cancel/state (guard: error if no setup), teardown() (owned-only deletes +
        close(); safe when idle/not set up). Re-setup = teardown-then-rebuild with the active-target rule.
  - UPDATE the header comment (:3-5) to describe the landed surface.

Task 4: CREATE tests/setup_test.lua (research §3, cases 1-10) + add the Level 2f line to run.sh.

Task 5: EDIT README.md (Mode A): replace :294-312 and :314-326 with working setup/command/mapping
        examples (an i-mode <Cmd>VoiceTyping stop<CR> user mapping + a plug mapping), the opts/deps
        table, Insert-eligibility + "typed ':' leaves Insert" guidance; update the exported-API comments.

Task 6: VALIDATE (below). No commit unless directed.
```

### Implementation Patterns & Key Details

```lua
-- PATTERN 1 — non-overwriting command + ownership (research §2.2)
local ok = pcall(vim.api.nvim_create_user_command, "VoiceTyping", handler,
  { nargs = 1, complete = function() return { "start", "stop", "cancel" } end,
    desc = "voice-typing: start|stop|cancel dictation", force = false })
st.command_owned = ok
if not ok then warn("voice-typing: :VoiceTyping is already defined elsewhere — not overriding (command wiring skipped)") end
-- handler: exact "start"/"stop"/"cancel" → st.actions[k]() ; else vim.notify("voice-typing: usage: VoiceTyping start|stop|cancel", vim.log.levels.WARN)

-- PATTERN 2 — explicit fan-out (research §2.1; adapters.md:15)
local sl = opts.statusline ~= false and statusline.callbacks() or {}
local user = opts.deps or {}
local function fan(key) return function(...) if sl[key] then sl[key](...) end; if user[key] then user[key](...) end end end
-- deps.on_refused/on_start/on_ended/on_loss/on_error/on_offer = fan("on_…") — one line each, never a table merge.

-- PATTERN 3 — re-setup over an active target (research §2.4)
if M._state then local s = M._state; if ACTIVE[s.actions.state().phase] then s.actions.stop() end; M.teardown() end
-- (ACTIVE = starting|listening|finishing|pinning — mirror toggle.lua's ACTIVE_PHASES; stop, never cancel.)

-- PATTERN 4 — Insert-safe Stop plug (toggle.lua)
vim.keymap.set("i", "<Plug>VoiceTypingStop", function() actions.stop() end, { silent = true, desc = "Voice typing: stop (finish utterance)" })
vim.keymap.set("n", "<Plug>VoiceTypingStop", function() actions.stop() end, { silent = true, desc = "Voice typing: stop" })
-- User keys: vim.keymap.set("i", "<M-d>", "<Plug>VoiceTypingToggle", { remap = true })
--           vim.keymap.set("i", "<M-s>", "<Cmd>VoiceTyping stop<CR>", { silent = true })  -- <Cmd> keeps Insert

-- PATTERN 5 — teardown deletes only owned things
toggle.unregister(st.bound); toggle.unregister_plugs(st.plugs_owned)
if st.command_owned then pcall(vim.api.nvim_del_user_command, "VoiceTyping") end
pcall(vim.api.nvim_create_augroup, st.augroup, { clear = true }); st.actions.close(); M._state = nil
```

### Integration Points

```yaml
MODULE: "init.lua — M.setup/start/stop/cancel/state/teardown (+ private M._state)"
TOGGLE:  "toggle.lua — + register_plug_actions/unregister_plugs (additive)"
TESTS:   "tests/setup_test.lua (NEW) + run.sh Level 2f (after 2e)"
DOCS:    "README.md: replace :294-312 + :314-326 (Mode A)"
CONSUMED (read-only): "actions.lua (S1), client.lua, guard.lua, statusline.callbacks(), toggle.*, transport pipe"
LATER CONSUMERS: "P1.M3.T4.S1 (root README summary of this surface)"
```

## Validation Loop

### Level 1: Syntax (run.sh Level 1 covers every module)

```bash
cd /home/dustin/projects/voice-typing && timeout 150 sh integrations/neovim/tests/run.sh 2>&1 | grep -E "^== |ALL GREEN|FAIL|Error" | head -20
# Expected: every level incl. 2e and 2f prints OK; final "run.sh: ALL GREEN".
```

### Level 2: The new suite (fake-only, headless)

```bash
cd /home/dustin/projects/voice-typing/integrations/neovim && timeout 60 nvim --headless -u NONE -i NONE -n -S tests/setup_test.lua 2>&1 | tail -5
# Expected: "setup_test: N/N passed" (cases 1-10), no error.
```

### Level 3: Scope guard

```bash
cd /home/dustin/projects/voice-typing && git status --porcelain integrations/ | grep -vE "actions.lua|actions_test.lua|run.sh|README.md|init.lua|toggle.lua|setup_test.lua" && echo "L3 FAIL: extra file" || echo "L3 ok"
grep -c "register_plug_actions" integrations/neovim/lua/voice_typing/toggle.lua   # ≥1
grep -n "force = false" integrations/neovim/lua/voice_typing/init.lua             # must exist
```

### Level 4: Live smoke in a clean Neovim (optional but recommended)

```bash
cd /home/dustin/projects/voice-typing/integrations/neovim && timeout 30 nvim --headless -u NONE -i NONE -n \
  -c 'set rtp+=.' -c 'lua local m=require("voice_typing"); m.setup{}; print(vim.inspect(vim.api.nvim_get_commands({}).VoiceTyping ~= nil), vim.fn.maparg("<Plug>VoiceTypingStop","i") ~= "")' -c qa! 2>&1 | tail -3
# Expected: true  true. (No daemon contacted; no user key bound.)
```

## Final Validation Checklist

- [ ] run.sh ALL GREEN incl. 2e + 2f; only the five files changed.
- [ ] setup({}) → one `:VoiceTyping`, four plugs in n+i, no default key, augroup once; re-setup idempotent.
- [ ] Foreign command/mapping survive setup+teardown; owned items removed; VimLeavePre → close() once.
- [ ] Normal-mode Start refuses visibly (no client); bogus arg → usage notice; Lua API + command + plugs hit the same controller.
- [ ] i-mode Stop plug sends `stop` (not `lost`) and keeps Insert; re-setup over active stops+closes old gen; stale closure never splices.
- [ ] README placeholder/"Until S4 lands" replaced; `<Cmd>`/callback guidance present; exported-API comments updated.
- [ ] No edits to actions.lua, client/guard/splice/target/statusline, root README, daemon.

## Anti-Patterns to Avoid

- ❌ Don't register the command without `force=false` + pcall — it clobbers a foreign `:VoiceTyping` (Critical #2).
- ❌ Don't document or emit a typed `:VoiceTyping stop<CR>` for Insert, and don't relax the guard's InsertLeave revoke (Critical #3).
- ❌ Don't add a Start path that arms from Normal/command-line — refuse visibly via S1's pin-first rule (Critical #4).
- ❌ Don't shallow-merge statusline callbacks with user callbacks — fan out per key (Critical #6).
- ❌ Don't let teardown delete mappings/plugs/commands it didn't create, or change toggle's existing functions (Critical #5).
- ❌ Don't re-setup over an active target without stop()+close() of the old generation (Critical #7).
- ❌ Don't bind any non-`<Plug>` key by default (Critical #8).
- ❌ Don't use a real socket/daemon in tests — inject client_factory/socket_path/warn fakes (Critical #9).
- ❌ Don't vendor S1's actions.lua if it hasn't landed — stop and report (Critical #1).
- ❌ Don't edit root README.md (P1.M3.T4.S1) or statusline/guard/client to "make it work".

---

## Confidence Score

**8/10.** The surface is a thin, fully-prescribed layer over S1's controller (one setup function, one
pcall'd command, six plug definitions, one augroup, explicit fan-out) with the Insert-safety and
ownership laws proven from the landed guard/toggle code and the architecture notes, and a 10-case
fake-only matrix that matches every success criterion. The −2: (a) hard dependency on S1 landing
exactly as its PRP specifies (deps keys, `client_factory(spec)` shape) — gated by Task 1 preflight with
a stop-and-report rule rather than vendoring; (b) `nvim_create_user_command` `force=false` collision
behavior and `nvim_exec_autocmds("VimLeavePre")` are documented Neovim APIs but must be confirmed on the
installed 0.12.6 in Level 2/4 — both are one-line adjustments if the exact error/return shape differs.

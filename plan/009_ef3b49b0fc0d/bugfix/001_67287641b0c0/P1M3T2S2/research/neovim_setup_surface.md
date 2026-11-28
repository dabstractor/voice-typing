# Research — P1.M3.T2.S2: Neovim setup, Lua actions, `:VoiceTyping`, opt-in plugs (BUG-004)

Verified 2026-11-23 against `integrations/neovim/lua/voice_typing/{init,toggle,guard,statusline}.lua`,
`tests/{run.sh,run.lua}`, `integrations/neovim/README.md`, the S1 PRP (actions controller, IN PARALLEL =
CONTRACT) and `architecture/{adapters,external}.md`.

## 0. INPUT contract — S1's controller (assume it lands exactly as specified)
`integrations/neovim/lua/voice_typing/actions.lua`: `M.new(deps)` → `{start, stop, cancel, lost, state,
close}`. deps keys (S1 PRP :373-383, :568/:810): `vim`, `api`, `socket_path` (fn → path|nil,reason),
`warn(msg)`, `client_factory(spec)` (fresh client per generation), lifecycle `on_*` callbacks
(on_refused/on_start/on_ended/on_loss/on_error + on_offer fan-out). `state()` → table `{phase, generation,
pinned}` (phases pinning|active|closing|ended + client phase idle/listening/finishing/…). `start()` pins
FIRST (non-Insert/readonly/excluded → refuses with the pin_target reason, ONE warning, `on_refused`,
NO client). `stop()` graceful (guard stays live; drain offer still splices+ACKs). `cancel()`/`lost()`
terminal. `close()` idempotent. Stale-closure law per generation. S1 also edits run.sh (+Level 2e) and
the README's actions section — S2 edits DIFFERENT README sections (§6) and adds Level 2f.

## 1. Existing seams S2 builds on (read, do not break)
- `init.lua` (26 lines): exports `protocol/transport/client` + `socket_path()` (XDG or `(nil, reason)`;
  never a /tmp fallback). KEEP all exports (adapters.md:15). Add the public surface here.
- `toggle.lua` (103 lines): `dispatcher(actions)` :45 (pure; stop on active phase else start);
  `register(actions, mappings)` :60 (user entries `{mode,lhs,desc}` → `vim.keymap.set(mode,lhs,dispatcher,
  {silent,desc})`, returns `bound`); `unregister(bound)` :81 (pcall `vim.keymap.del`); `register_plug(actions)`
  :90 defines `<Plug>VoiceTypingToggle` in "n" AND "i" via Lua callbacks (`vim.keymap.set(mode, plug, fn)`)
  and returns true. T10c checklist (README :331-332) pins: no non-<Plug> lhs by default; Toggle present
  in n and i. → DO NOT change `register`/`unregister`/`register_plug` signatures/returns.
- `guard.lua`: invalidation is AUTOCMD-based — `CursorMovedI` :342, `InsertLeave` :353, `WinLeave` :359,
  `VimLeavePre` :371; eligibility `nvim_get_mode().mode == "i"` :151. There is NO raw-key observer →
  a mapping whose RHS is a Lua callback or `<Cmd>…<CR>` runs WITHOUT leaving Insert (external.md:6;
  map.txt) and therefore does NOT fire InsertLeave → Stop-during-Insert is feasible and loss-on-InsertLeave
  stays untouched. Typing `:` from Insert leaves Insert → InsertLeave → guard revoke (loss) BEFORE the
  command runs → by design; document, do not relax.
- `statusline.lua`: `M.callbacks()` :212 (the on_* table for UI) — must be FAN-DED-OUT with user
  callbacks, never shallow-merged (adapters.md:15; S1 Critical: duplicate names lose cleanup/UI).
- `tests/run.sh`: levels are separate `timeout N nvim --headless -u NONE -i NONE -n -S tests/<file>`
  invocations (:33-43); S1 adds 2e. S2 adds **Level 2f** after 2e. PTY pattern: `tests/pty_undo_probe.py`
  + `tests/splice_pty.lua` (Level 2c) — reuse "when needed".
- Neovim 0.12.6: `nvim_create_user_command` defaults `force=true` → pass `force=false` for the initial
  `:VoiceTyping` registration; a pre-existing foreign `VoiceTyping` must NOT be clobbered (external.md:6).

## 2. Design (pinned)
### 2.1 `init.lua` public surface (all route through ONE controller instance)
```lua
M.setup(opts)   -> actions   -- idempotent; re-run = teardown + rebuild (never reload over an active target: old gen stop()+close() first)
M.start() M.stop() M.cancel() M.state()   -- require the controller; error() if setup() not called
M.teardown()    -- delete OWNED mappings/plugs/command/augroup; actions.close()
M._state        -- private: {actions, bound, plugs_owned, command_owned, augroup}
```
`opts` (ALL optional, no defaults that bind keys): `mappings` (array for `toggle.register`), `deps`
(merged over the defaults for `actions.new`: `client_factory`, `socket_path`, `warn`, `vim`, `api`,
`on_*`), `command` (bool, default true), `plugs` (bool, default true), `statusline` (bool, default true —
fan `statusline.callbacks()` into every on_* alongside the user's).
Default `deps.socket_path = M.socket_path`. Default `deps.client_factory(spec)` = the production
`client.new({path, transport_factory = transport pipe, callbacks = merged on_*})` in the SAME spec shape
S1 calls it with (actions.lua :568/:810 — read it; do not invent a second shape).
Callback fan-out: for each `on_x`, `function(...) if sl and sl.on_x then sl.on_x(...) end; if user.on_x
then user.on_x(...) end end` — explicit per key, never a table merge.

### 2.2 `:VoiceTyping start|stop|cancel`
`pcall(vim.api.nvim_create_user_command, "VoiceTyping", handler, {nargs=1, complete=function() return
{"start","stop","cancel"} end, desc="voice-typing: start|stop|cancel dictation", force=false})`.
On pcall failure (foreign command exists): ONE warning `voice-typing: :VoiceTyping is already defined
elsewhere — not overriding (command wiring skipped)`; `command_owned=false`; teardown must NOT delete it.
Handler: exact `start`/`stop`/`cancel` → the controller; anything else → `vim.notify("voice-typing:
usage: VoiceTyping start|stop|cancel", WARN)` and no action. `:VoiceTyping start` in Normal → S1's
`start()` refuses visibly (pin_target reason, ONE warning) — never arms globally.

### 2.3 Opt-in `<Plug>` hooks — mode-appropriate, Lua callbacks (Insert-safe), NO user keys
Add `toggle.register_plug_actions(actions)` → owned list; defines via `vim.keymap.set(mode, plug, fn,
{silent=true, desc=…})`:
- `<Plug>VoiceTypingStart`  in **"i"** and **"n"** (n → start() refuses visibly; defining it in n prevents
  an `nnoremap` to it from inserting the rhs literally).
- `<Plug>VoiceTypingStop`   in **"i"** and **"n"** — i uses a CALLBACK (never `:VoiceTyping stop<CR>` typed;
  `<Cmd>VoiceTyping stop<CR>` is the documented RHS for user keys).
- `<Plug>VoiceTypingCancel` in **"i"** and **"n"**.
- `<Plug>VoiceTypingToggle` stays `register_plug` (untouched).
`toggle.unregister_plugs(owned)` deletes them (pcall). Setup tracks `plugs_owned`; teardown deletes only
those — a foreign mapping on any other lhs is never touched (collision/teardown cannot clobber).

### 2.4 Hooks, idempotence, teardown
Augroup `VoiceTypingSetup` (`nvim_create_augroup(..., {clear=true})`), owned: `VimLeavePre` →
`actions.close()`. `setup()` twice: teardown() then rebuild → exactly ONE `:VoiceTyping` entry in
`nvim_get_commands()`, no duplicate plug/keymap (`maparg` single), augroup recreated not stacked, and
the OLD generation's callbacks are dropped (stale-closure law: old on_offer closures reference the old
actions and never splice against the new client). setup() while ACTIVE: old `actions.stop()` (graceful,
not cancel) then `close()`; a later `start()` pins a fresh generation.

### 2.5 Scope
Files: `init.lua` (header comment + surface), `toggle.lua` (+register_plug_actions/unregister_plugs
only), `tests/setup_test.lua` (NEW), `tests/run.sh` (+Level 2f, ONE line), `README.md` (Mode A: replace
the placeholder mapping + "Wiring (S4)"/"Until S4 lands" sections; update exported-API comments). NOT
touched: actions.lua (S1), client/guard/splice/target/statusline/protocol/transport, root README
(P1.M3.T4.S1), daemon.

## 3. Test matrix — `tests/setup_test.lua` (Level 2f; fakes only, headless, deterministic)
Fakes: `client_factory` recording frames + exposing a controllable phase; `socket_path` stub; `warn`
recorder; `on_*` recorders; `vim.api` real (headless nvim). Cases:
1. `setup({})` → `:VoiceTyping` exists (1 entry), 4 plugs present in n AND i, NO non-<Plug> VoiceTyping lhs.
2. Idempotence: `setup()` ×2 → still 1 command, single `maparg` per plug, augroup has exactly one
   VimLeavePre handler (fire VimLeavePre → close called once).
3. Foreign command: pre-create `VoiceTyping` (force) → setup warns once, leaves it; teardown leaves it.
4. Foreign mapping survives: `vim.keymap.set("n","<M-z>",...)` + `setup({migrations…})` → teardown
   removes only the owned user mappings + plugs; `<M-z>` intact.
5. `:VoiceTyping start` (headless mode "n") → refused with a visible warning, `client_factory` NOT called.
6. `:VoiceTyping bogus` → usage notify, no controller call. `start|stop|cancel` reach the same controller
   (identity: the frame recorder sees start/stop/cancel exactly once each, in order).
7. Insert-safe Stop: with the fake in "listening", call the i-mode Stop plug's callback (via `maparg(
   "<Plug>VoiceTypingStop","i").callback`) → frame is `stop`, NOT `lost`; mode unchanged.
8. setup() while active → old generation receives `stop` then `close`; new `start()` pins a fresh
   generation; the old `on_offer` closure never splices against the new client (gen-2 acks == 0).
9. `M.start/stop/cancel/state` before `setup()` → clear error; after → route to the same controller.
10. No stale hooks: after teardown, `nvim_get_commands` lacks VoiceTyping (when owned), all plugs gone,
    augroup empty.
Smoke (only if needed): extend the PTY pattern (`pty_undo_probe.py`/`splice_pty.lua`) to map `<Cmd>
VoiceTyping stop<CR>` in Insert and assert one undo restores the pre-offer state.

## 4. Docs (Mode A) — README sections to replace
`:294-312` "Opt-in mappings — there are NO default bindings" (placeholder `<C-g>` example) and `:314-326`
"Wiring (S4)" incl. "Until S4 lands, the modules stand alone" → working `require('voice_typing').setup{…}`
+ `:VoiceTyping` + plug/`<Cmd>` mapping examples + config/`deps` table + Insert-eligibility guidance
(Start must be in Insert; `:` leaves Insert → loss; use `<Cmd>`/callbacks/plugs for Stop-in-Insert).
Also `init.lua:3-5` header (S2 lands the surface) and the "exported Lua API" comments. Do NOT edit S1's
actions section or root README.

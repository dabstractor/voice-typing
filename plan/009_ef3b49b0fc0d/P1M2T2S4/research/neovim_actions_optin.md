# Research Note — P1.M2.T2.S4: Neovim actions for independent opt-in use

## §0 — Landed seams (verified in tree, `integrations/neovim/lua/voice_typing/`)
- `init.lua` (26 L): `M.protocol/transport/client`, `M.socket_path()` → `(path|nil, reason)`; NO XDG fallback (clear setup error).
- `client.lua` (562 L, S1): `ack(seq)` :184, `on_offer` :351 (vim.schedule, generation-guarded), `lost` :177, `start/stop/cancel`-class session methods (fake-peer tested in tests/client_fake_test.lua). Never auto-ACKs, never resends.
- `target.lua` (229 L, S2): `new_checkpoint` :89, `eligibility(facts)` :108, `capture_seed(api,buf,row,col,send_context)` :161, `pin_target(deps,opts)` :180.
- `guard.lua` (395 L, S2): `TargetGuard.new(deps)` :53; sticky invalidation on change/move/mode-switch/detach; `assert_live`, `run_own_mutation` (S3's bracket).
- S3 (contract): `splice.lua` → `apply(guard, client, offer, deps)` runs inside the scheduled `on_offer` turn; revoke on any mismatch; ack once, last.
- README.md (184 L): sections "Compatibility & prerequisites" … "Target pinning & invalidation" … "Wiring". `tests/run.sh` (65 L) is the hermetic runner (loadfile glob Level 1 + per-suite Level 2b).
- Pi precedent (integrations/pi): `src/ui/mappings.ts` (NOTHING registered by default; user-supplied table), `indicator.ts`, `THIRD_PARTY_NOTICES.md` (MIT verbatim from pi-voice-stt; "checkout not required").

## §1 — The research-note hazard: command entry invalidates a pinned target
`editor_apis.md` L15/L22: a `:` command typed from Insert (Ctrl-O:) is a MODE CHANGE → S2's guard is sticky-invalidate → an armed session LOSES its target on Stop-by-command. Therefore:
- **Stop/Cancel must be Insert-safe**: plain Lua functions + `<Plug>VoiceTyping{Stop,Cancel}` mappings (bindable via `inoremap <silent>`), never `:cmd` from Insert. Document: "do NOT type `:VoiceTypingStop` while dictating — use the mapping".
- Start is normally issued from Normal/Insert *before* dictation; `:VoiceTypingStart` is fine there (target is pinned AFTER the command, by the action itself).
- `:VoiceTypingStart` must be usable with a NONEMPTY draft (unlike slash-only) — the seed is S2's `capture_seed`.

## §2 — Design: `lua/voice_typing/actions.lua` (S4) + state surface consumed by S5
```lua
local M = {}
M.STATE = { idle="idle", starting="starting", listening="listening", finishing="finishing", loss="loss" }
function M.new(deps)            -- deps: client (S1), guard factory (S2), splice apply (S3), ui notify fn, vim
function M.start(opts)          -- eligibility (target.eligibility) → pin_target → client:start{seed} → state=starting
function M.stop()               -- state=finishing → client:stop (drain per daemon) → idle on lost/finish
function M.cancel()             -- OPPOSITE semantics: drop in-flight fragment, KEEP listening (PRD §4.2quater)
function M.state()              -- {phase, session_id, last_error, hint}  (pure read; S5 statusline renders this)
function M.recover_hint()       -- actionable text: ":VoiceTypingRecover" / `voicectl recover [ID]` (P1.M1.T5.S2)
M.commands = { {"VoiceTypingStart",…}, {"VoiceTypingStop",…}, {"VoiceTypingCancel",…}, {"VoiceTypingState",…} }
M.plugs    = { "<Plug>VoiceTypingStart", "<Plug>VoiceTypingStop", "<Plug>VoiceTypingCancel" }
function M.setup(opts)          -- opts.mappings = { start={{"n","<C-x>v"},{"i",…}}, … } → vim.keymap.set ONLY for supplied entries
```
- **Nothing bound by default**: `setup()` with no `mappings` registers commands + `<Plug>` only (Pi S5 Critical #3 mirrored).
- State transitions drive UI text: Starting / Listening / Finishing; `loss` → `vim.notify` WARN with recovery hint (actionable loss); never raises.
- **Pi external-editor buffer**: works on the live modified/unsaved buffer; actions never call `:write`/`update`, never `setline`, never switch buffer/window, never force modes; only S3's splice mutates.
- **No timers drive insertion** (PRD E): the statusline/indicator refresh is event-driven (state changes) or an S5-owned low-rate poll of `state()` — S4 exposes no insertion timer.

## §3 — Recovery surface (input from P1.M1.T5.S2)
`voicectl recover [ID]` prints recovered text on stdout; warnings on stderr; exit 1 when nothing. S4's loss path shows the hint (`:VoiceTypingRecover` runs `voicectl recover <id>` read-only via `vim.system` under a 2 s timeout and prints into a scratch/preview buffer — optional; if omitted, the hint text alone suffices). Keep S4 minimal: hint text + an optional command is acceptable; do NOT implement re-insertion (never replay).

## §4 — Tests (`tests/actions_test.lua`, hermetic, fake client/guard/splice/vim)
1. default setup: commands + `<Plug>` exist, ZERO `vim.keymap.set` calls 2. with mappings: exactly N keymaps, modes honored 3. start with eligible target → starting → client.start called with seed 4. start with nonempty draft still starts 5. ineligible target → no start, WARN, idle 6. offer → finishing? (state on ack) 7. stop → finishing → idle; tail preserved (no splice/undo calls) 8. cancel → client.cancel called, state stays listening (opposite of stop) 9. loss → WARN with `voicectl recover` hint, phase=loss 10. nothing raises when client raises 11. no `:write`/`setline`/`bufload`/mode forcing in any action (vim spy) 12. Insert preserved on stop via inoremap path (real-runtime, guarded) 13. state() pure read; S5-style renderer consumes it 14. real-runtime PTY: start in Insert → stop via `<Plug>` → still Insert (guarded SKIP).

## §5 — Packaging / docs (Mode A) — README append + THIRD_PARTY_NOTICES.md
Install: add `integrations/neovim` to runtimepath (plugin manager or `:set rtp+=<checkout>/integrations/neovim`) + `require("voice_typing.actions").setup({})`. Uninstall: remove the rtp entry / plugin dir. Verified versions: nvim v0.12.6 (editor_apis.md). No desktop/tmux/systemd/fixed paths; no whisper.nvim checkout; no daemon bundling. Privacy: seed text leaves the editor to the local daemon only (§A). Warnings/recovery section. Attribution: S4 copies nothing; S5 records borrowed-vs-adapted (whisper.nvim toggle mapping + lualine presentation) + license in THIRD_PARTY_NOTICES.md (verify LICENSE from `/home/dustin/src/whisper.nvim` at S5 time — not asserted here).

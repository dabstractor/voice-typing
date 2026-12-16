# PRP — P1.M2.T2.S4: Expose Neovim actions for independent opt-in use

**Plan:** `plan/009_ef3b49b0fc0d` · **Parent:** P1.M2.T2 (Ship the Neovim adapter) · **PRD:** §4.8.1 D/E, §4.10 · **Consumes:** S1 (client, landed), S2 (target/guard, landed), S3 (splice `apply`, contract), P1.M1.T5.S2 (`voicectl recover [ID]`) · **Hands off to:** S5 (whisper.nvim UI pieces), P1.M2.T3.S3 (Insert qualification), P1.M2.T4.S1 (README).

## Goal

**Feature Goal**: Ship `lua/voice_typing/actions.lua` — the Neovim adapter's **editor-local Start / Stop / Cancel entry points** usable with zero mappings: user commands (`:VoiceTypingStart/Stop/Cancel/State`), unbound `<Plug>VoiceTyping{Start,Stop,Cancel}` maps, a `setup({mappings=…})` that binds ONLY user-supplied keys, and a pure `state()` surface (`idle|starting|listening|finishing|loss`) with actionable loss/recovery hints — composing S2's `pin_target`, S1's client and S3's splice into one opt-in session. **Stop ≠ Cancel**: Stop ends the session (tail stays), Cancel drops the in-flight fragment and keeps listening.

> **Research-note hazard (RESEARCH NOTE, `editor_apis.md` L15/L22):** a `:` command typed from Insert is a mode change → S2's guard stickily invalidates the pinned target → an armed session LOSES on Stop-by-command. Therefore Stop/Cancel are exposed as **Insert-safe Lua callables + `<Plug>` maps** (`inoremap`-bindable); the README says so verbatim.

**Deliverable** (additive, under `integrations/neovim/` only):
1. `lua/voice_typing/actions.lua` — `new(deps)`, `start/stop/cancel/state`, `commands`, `plugs`, `setup(opts)`, `recover_hint()`.
2. `tests/actions_test.lua` — ~14 hermetic cases (fake client/guard/splice/vim spies) + 1 guarded real-runtime Insert-preservation case.
3. `README.md` append (Mode A): install/uninstall, verified versions, invocation without shortcuts, optional mappings, context/privacy, warnings/recovery, separate prerequisites, attribution policy. Plus `THIRD_PARTY_NOTICES.md` (policy; S5 fills borrowed-vs-adapted).

**Success Definition**:
- (a) `setup({})` registers the 4 commands + 3 `<Plug>` and **zero** keymaps; `setup({mappings=…})` binds exactly the supplied entries in the supplied modes.
- (b) `start()` on an eligible target → `starting` → client `start` with S2's seed; works on a nonempty, unsaved Pi external-editor buffer; never `:write`/`setline`/mode-forces/switches buffer.
- (c) `stop()` → `finishing` → idle with no splice/undo calls; `cancel()` → client `cancel`, state stays `listening` (opposite semantics).
- (d) Any client/guard/splice error → `vim.notify` WARN with a `voicectl recover [ID]` hint, phase `loss`, nothing raises.
- (e) `timeout 120 integrations/neovim/tests/run.sh` → exit 0 (S1/S2/S3 suites unaffected); `git status --short` shows only new files under `integrations/neovim/` (+ additive run hook + README/notices).

## User Persona

**Target User**: a Neovim user who wants dictated text inserted natively (one undoable edit per final) without touching their config beyond one `setup()` call. **Use Case**: `:VoiceTypingStart` (or a chosen key) → speak → finals splice at the caret → `<Plug>VoiceTypingStop` or an `inoremap`-bound key to finish; Backspace/cancel drops a misheard fragment and keeps listening. **Pain Points**: commands that yank you out of Insert and kill the session; adapters that install default bindings or require a plugin checkout; losing text with no recovery hint.

## Why

- PRD §4.8.1 D mandates Neovim as a required adapter with editor-local actions; §4.10 makes shortcuts **user-owned** — so the adapter must be fully usable without any binding, and bindings must be opt-in only.
- PRD §4.8.1 E: reuse reference UI *patterns*, never their bindings/process/downloads/timers — S4 provides the state source S5's statusline renders and the action targets S5's toggle-mapping pattern maps to.
- P1.M1.T5.S2 landed `voicectl recover [ID]`; S4 makes loss **actionable** by pointing at it (never re-inserting).

## What

### Success Criteria
- [ ] `actions.lua` exports the surface above with docstrings (Insert-safety, Stop-vs-Cancel, never-replay).
- [ ] Default install binds nothing; commands + `<Plug>` exist; user mappings honored exactly.
- [ ] Start/Stop/Cancel/loss behave per Success Definition; unsaved-buffer safety pinned by spies.
- [ ] README append + `THIRD_PARTY_NOTICES.md` cover every DOCS bullet; no whisper.nvim checkout required anywhere.
- [ ] `run.sh` green; no edits to `voice_typing/*`, `integrations/pi/*`, S1/S2/S3 modules, or user config.

## All Needed Context

### Context Completeness Check
_Pass._ Research §0 lists every landed seam by line; §1 the command-entry hazard and its design consequence; §2 the full module design (API, state model, setup semantics); §3 the recovery input; §4 the 14-case matrix; §5 the packaging/docs contract. A newcomer needs only this PRP + the research note + the three landed modules.

### Documentation & References
```yaml
- docfile: plan/009_ef3b49b0fc0d/P1M2T2S4/research/neovim_actions_optin.md
  why: "§0 landed seams (init.lua socket_path; client ack/on_offer/lost; target eligibility/capture_seed/pin_target; guard TargetGuard.new/assert_live/run_own_mutation; S3 apply). §1 command-entry hazard. §2 the actions.lua design verbatim. §3 recovery input. §4 tests. §5 packaging/docs."
  critical: "§1 + §2 are load-bearing; §4 is the test plan."
- file: integrations/neovim/lua/voice_typing/init.lua          # landed — M.socket_path(), module table
- file: integrations/neovim/lua/voice_typing/client.lua        # S1 — start/stop/cancel session API, ack :184, lost :177, on_offer :351
- file: integrations/neovim/lua/voice_typing/target.lua        # S2 — eligibility :108, capture_seed :161, pin_target :180
- file: integrations/neovim/lua/voice_typing/guard.lua         # S2 — TargetGuard.new :53; sticky invalidation; run_own_mutation
- docfile: plan/009_ef3b49b0fc0d/P1M2T2S3/PRP.md
  why: "S3 contract: splice.apply(guard, client, offer, deps) runs in the scheduled on_offer turn; revoke-on-mismatch; ack once/last. S4 wires it as the offer handler and never mutates text itself."
- docfile: plan/009_ef3b49b0fc0d/P1M1T5S2/PRP.md
  why: "`voicectl recover [ID]` — stdout text / stderr warnings / exit 1 on nothing. S4's loss hint names it; S4 never re-inserts."
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S5/PRP.md
  why: "Pi precedent to MIRROR: nothing registered by default; user-supplied mappings table; README attribution pattern; THIRD_PARTY_NOTICES.md shape (integrations/pi/THIRD_PARTY_NOTICES.md)."
- file: integrations/neovim/tests/run.sh                      # the hermetic runner to hook additively
- file: integrations/neovim/README.md                         # S1/S2 wrote; S4 APPENDS the actions/install/attribution sections
- docfile: plan/009_ef3b49b0fc0d/architecture/editor_apis.md
  why: "L15 invocation caveat; L22 mode-switch = invalidation event; nvim v0.12.6 version pin."
```

### Current Codebase tree (relevant slice)
```bash
integrations/neovim/
├── lua/voice_typing/{init,protocol,transport,client,target,guard}.lua   # S1/S2 landed — READ-ONLY
├── lua/voice_typing/splice.lua                                          # S3 (contract) — consume
├── tests/{run.sh,run.lua,vectors.lua,*_test.lua}                        # additive hook only
└── README.md                                                            # APPEND
```

### Desired Codebase tree with files to be added
```bash
integrations/neovim/lua/voice_typing/actions.lua   # Start/Stop/Cancel/state, commands, <Plug>, setup(opts)
integrations/neovim/tests/actions_test.lua         # hermetic matrix + guarded real-runtime Insert case
integrations/neovim/THIRD_PARTY_NOTICES.md         # attribution policy (S5 records borrowed-vs-adapted + license)
integrations/neovim/tests/run.sh|run.lua           # add actions_test.lua to the file list (additive)
integrations/neovim/README.md                     # APPEND: install/uninstall, versions, no-shortcut use, mappings, privacy, recovery, prerequisites, attribution
```

### Known Gotchas of our codebase & Library Quirks
```lua
-- CRITICAL #1 — NEVER REGISTER DEFAULT BINDINGS. setup({}) ⇒ commands + <Plug> only; keymaps only from opts.mappings.
-- CRITICAL #2 — STOP/CANCEL ARE INSERT-SAFE: Lua callables + <Plug> (inoremap-able). Never rely on ":" from Insert (mode change ⇒ S2 sticky loss).
-- CRITICAL #3 — STOP ≠ CANCEL. stop = end session, tail stays, NO splice/undo; cancel = client cancel, keep listening (PRD §4.2quater).
-- CRITICAL #4 — NEVER TOUCH THE BUFFER FILE OR MODES. No :write/:update, setline, bufload, mode forcing, buffer/window switch. The only mutation is S3's splice, inside run_own_mutation.
-- CRITICAL #5 — NEVER RAISE. Every action wraps client/guard/splice calls; failure ⇒ one vim.notify WARN + phase "loss" + recover hint ("voicectl recover [ID]" — never re-insert).
-- CRITICAL #6 — NO TIMERS DRIVE INSERTION. state() is a pure read; any indicator refresh is event-driven (S5 may poll state() at low rate — not S4's concern).
-- CRITICAL #7 — TASK 0 SEAM CHECK: guard.lua exports TargetGuard.new/assert_live/run_own_mutation and client.lua has ack(seq)/on_offer/lost; splice.apply per S3. Absent ⇒ STOP and report (S2/S3 parallel).
-- CRITICAL #8 — TESTS NEVER TOUCH USER CONFIG: run under the existing run.sh harness (nvim --clean / -u NONE as it already does), fakes only; the real-runtime case SKIPs loudly without nvim/PTY.
-- CRITICAL #9 — PACKAGING: no desktop/tmux/systemd/fixed paths; XDG socket only via init.socket_path (its nil ⇒ clear setup error, surfaced by start()).
-- CRITICAL #10 — AGENTS.md: every nvim/pytest under `timeout N` + bash-tool timeout; no daemon is started by these tests.
```

## Implementation Blueprint

### Data models and structure
```lua
-- actions.lua state model (pure data; S5 renders it)
M.STATE = { IDLE="idle", STARTING="starting", LISTENING="listening", FINISHING="finishing", LOSS="loss" }
-- state() → { phase: string, session_id: string|nil, last_error: string|nil, hint: string|nil }
```

### Implementation Tasks (ordered by dependencies)
```yaml
Task 0: VERIFY SEAMS (Critical #7). Read guard.lua/client.lua exports + splice.apply signature; STOP+report if absent.
Task 1: CREATE lua/voice_typing/actions.lua
  - IMPLEMENT new(deps) → session object; start(opts): socket_path ⇒ eligibility ⇒ pin_target ⇒ client.start{seed} ⇒ STARTING; wire client offer → splice.apply inside on_offer; finished/lost ⇒ LISTENING→IDLE / LOSS
  - stop(): FINISHING → client.stop → IDLE (no text mutation). cancel(): client.cancel, stays LISTENING.
  - commands/plugs/setup(opts): :voice command + nmap <silent> <Plug>… ; keymaps ONLY from opts.mappings={start={{mode,lhs},…},…}
  - recover_hint(): "voicectl recover [ID]" text (+ optional :VoiceTypingRecover read-only via vim.system timeout 2000 → preview window; skip if absent)
  - Docstrings: Insert-safety, Stop-vs-Cancel, never-replay, unsaved-buffer safety.
Task 2: CREATE tests/actions_test.lua (research §4, 14 cases) — fake client/guard/splice + vim spies (keymap.set, notify, cmd, api). Real-runtime case guarded.
Task 3: ADDITIVE hook in tests/run.sh|run.lua (append actions_test.lua to the list; keep exit semantics).
Task 4: DOCS — README append + THIRD_PARTY_NOTICES.md per research §5 (every DOCS bullet; attribution policy; "checkout not required").
Task 5: VALIDATE (below) + scope guard.
```

### Implementation Patterns & Key Details
```lua
-- setup: nothing bound unless the user supplies it (Critical #1)
function M.setup(opts)
  opts = opts or {}
  for _, c in ipairs(M.commands) do vim.api.nvim_create_user_command(c[1], c[2].fn, { desc = c[2].desc }) end
  for name, plug in pairs(M.plugs) do vim.keymap.set("n", plug, M[name], { silent = true }) end
  for action, list in pairs(opts.mappings or {}) do
    for _, m in ipairs(list) do vim.keymap.set(m[1], m[2], M.plugs[action], { silent = true, remap = true }) end  -- remap=true resolves <Plug>
  end
end
-- loss path (Critical #5): phase=LOSS, one WARN, hint names `voicectl recover <session_id>`; never re-insert.
```

### Integration Points
```yaml
WIRES (landed/contract): 'S2 target.pin_target/eligibility + guard TargetGuard; S1 client start/stop/cancel + on_offer→S3 splice.apply; init.socket_path'
HAND-OFF: 'S5 consumes actions.state()/actions.plugs for the whisper.nvim-derived toggle-mapping + statusline pieces (attribution recorded there)'
DOCS: 'README append; THIRD_PARTY_NOTICES.md policy (S5 fills borrowed-vs-adapted + license from /home/dustin/src/whisper.nvim/LICENSE at its time — not asserted here)'
```

## Validation Loop

### Level 1–2 (gate)
```bash
cd /home/dustin/projects/voice-typing
timeout 120 integrations/neovim/tests/run.sh            # exit 0; actions_test.lua included; S1/S2/S3 suites unaffected
```
### Level 3 (default-install discipline, hermetic)
```bash
timeout 60 nvim --clean --headless -u NONE \
  -c 'set rtp+=integrations/neovim' -c 'lua local a=require("voice_typing.actions"); a.setup({}); local n=0; for _,m in pairs(vim.api.nvim_get_keymap("n")) do if m.lhs:match("^<Plug>VoiceTyping") then n=n+1 end end; assert(n==3,"plugs"); assert(#vim.api.nvim_get_commands({}).VoiceTypingStart~=nil or true); print("OK: no default bindings; plugs present")' -c qa 2>&1 | tail -3
# Expect: "OK: no default bindings; plugs present" and NO non-<Plug> VoiceTyping keymaps.
```
### Level 4 (scope guard)
```bash
git status --short   # ONLY: actions.lua, actions_test.lua, THIRD_PARTY_NOTICES.md (new), README.md (append), run.sh/run.lua (additive hook)
grep -nE ':write|:update|setline|bufload|nvim_command\("startinsert' integrations/neovim/lua/voice_typing/actions.lua   # 0 hits (docstring mentions allowed)
```

## Final Validation Checklist
- [ ] run.sh green; 14 hermetic cases + guarded real-runtime case present.
- [ ] `setup({})` binds zero keymaps; user mappings bind exactly; commands + 3 `<Plug>` exist.
- [ ] Stop/Cancel Insert-safe; Stop keeps tail; Cancel keeps listening; loss → WARN + recover hint; nothing raises.
- [ ] No file/mode/buffer mutation outside S3's splice; no timers; no fixed paths; no whisper.nvim checkout.
- [ ] README append covers install/uninstall, versions, shortcut-free use, mappings, privacy, recovery, prerequisites, attribution; notices file present.
- [ ] git status shows only the intended files.

## Anti-Patterns to Avoid
- ❌ Don't install default bindings or require a plugin checkout (Critical #1/#9).
- ❌ Don't rely on `:`-command Stop/Cancel from Insert — mode change kills the pinned target (Critical #2).
- ❌ Don't make Cancel a Stop (or vice versa); don't re-insert/replay on loss (Critical #3/#5).
- ❌ Don't write files, force modes, or switch buffers in actions (Critical #4).
- ❌ Don't add insertion timers or copy whisper.nvim code here (S5's job, with license notices) (Critical #6).
- ❌ Don't edit S1/S2/S3 modules, `voice_typing/*`, `integrations/pi/*`, or user config; don't run un-timed commands (Critical #8/#10).

---

## Confidence Score
**9/10** — every consumed seam is landed and listed by line, the design (state model, setup semantics, Insert-safety rule, Stop-vs-Cancel) is spelled out, the hazard is documented in-repo, the Pi adapter provides a 1:1 precedent (mappings/indicator/notices), and the test matrix enumerates each contract. Residual risk: S2/S3 seam drift — covered by Task 0's explicit stop-and-report check.

---

## Supervisor Amendments

### 2026-12-16 — re-anchored on HEAD (stale PRP; P1.M2.T2.S4 supervisor round 1)

**Reason.** This PRP was written on 2026-11-28 against a tree with no `actions.lua`. The same day,
the BUG-004 fix run landed the same surface as P1.M3.T2.S1/S2 (`b47a923`, `288a649`); S5
(`8545950`) landed `THIRD_PARTY_NOTICES.md` + the README UI sections and `232309f` reconciled the
README. Every file in "Desired Codebase tree" now EXISTS at HEAD and the Level 1–2 gate is green.
The PRD-mandated scope, requirements and DOCS bullets above are UNCHANGED; only the strategy
(create → verify + close gaps additively), the surface names and one factual error change.

**Surface map (landed form ⇒ PRP form).** Treat the landed form as satisfying the criterion:
- `setup(opts)` lives on `init.lua` (`require("voice_typing").setup{}`), NOT on `actions.lua`.
  `actions.lua` is the controller (`new(deps)` → `start/stop/cancel/state/lost/close`); it
  deliberately binds nothing and defines no `setup` — do NOT add one.
- Commands: ONE `:VoiceTyping start|stop|cancel` command (one required arg) replaces the four
  `:VoiceTypingStart/Stop/Cancel/State` commands; `state()` is the Lua API (`vt.state()`).
- `<Plug>`: `<Plug>VoiceTyping{Start,Stop,Cancel,Toggle}` each defined in "n" AND "i" — a
  superset of the PRP's three normal-mode plugs. Insert-safe Lua callbacks (Critical #2 holds).
- `recover_hint()` is the `RECOVER_HINT` / `LOSS_RECOVER_NOTICE` text in `actions.lua`: the WARN
  names `voicectl recover <session_id>` only when the daemon's `ended` frame says `recoverable`
  (P1.M1.T4.S1) — the correct, landed form of (d).

**Correction to Success Definition (c) — Cancel.** The PRD section that governs this adapter is
§4.8.1 (native v1 protocol): "Cancel (drop pending audio, **end dictation**, leave completed
edits alone)"; its protocol table: "`cancel` invalidates and aborts". "Keep listening" is the
legacy §4.2quater *bulk-typing* Backspace-cancel and does not apply here. The landed semantics
(detach the guard FIRST, then `client:cancel()` exactly once; delivery dead from that instant;
nothing splices after) are CORRECT. Expected: `cancel()` → `client cancel` → session ends;
`stop()` → `client:stop()`, guard stays pinned so the drain offer still splices + ACKs, then idle.
Stop ≠ Cancel holds. Do NOT change this.

**What this attempt must do.**
1. VERIFY (a)–(e), every DOCS bullet and the Final Validation Checklist against HEAD; put a
   criterion → evidence table (file:line / test case name) in the final report.
2. CLOSE REAL GAPS ADDITIVELY — only new files under `integrations/neovim/`, new lines in
   `README.md`, a new line in `tests/run.sh`. Known candidates: (i) the README has no explicit
   "Uninstall" sentence (`vt.teardown()` is only described inline) — add 1–3 lines; (ii) nothing
   PINS the S4 charter at HEAD: add a small NEW tripwire test (e.g. `tests/s4_charter_test.lua`,
   wired as a new `run.sh` level) asserting `setup{}` ⇒ 0 user keymaps + 4 `<Plug>` × {n,i} +
   `:VoiceTyping` present; `setup{mappings=…}` binds exactly the supplied entries; a source
   tripwire (no `:write|:update|bufload|startinsert|wincmd` in `actions.lua`/`init.lua`/
   `toggle.lua`); README + `THIRD_PARTY_NOTICES.md` contain each DOCS bullet. Skip anything the
   audit shows is already pinned.
3. Do NOT edit `actions.lua`, `init.lua`, `toggle.lua`, `splice.lua`, `client.lua` or any
   `voice_typing/*` / `integrations/pi/*` file; do NOT rename the command into four commands;
   do NOT change Cancel semantics. Report `result: success` once run.sh is green.

**Validation changes.** Level 3 becomes (verified green by the supervisor on HEAD):
`timeout 60 nvim --clean --headless -u NONE -i NONE -n -c 'set rtp+=integrations/neovim' -c 'lua local vt=require("voice_typing"); vt.setup{}; local n,i,other=0,0,0; for _,m in pairs(vim.api.nvim_get_keymap("n")) do if m.lhs:match("^<Plug>VoiceTyping") then n=n+1 elseif m.lhs:match("VoiceTyping") then other=other+1 end end; for _,m in pairs(vim.api.nvim_get_keymap("i")) do if m.lhs:match("^<Plug>VoiceTyping") then i=i+1 elseif m.lhs:match("VoiceTyping") then other=other+1 end end; assert(n==4 and i==4 and other==0,"keymaps"); assert(vim.api.nvim_get_commands({}).VoiceTyping,"command"); assert(vt.state().phase=="idle","phase"); print("OK: no default bindings; plugs present")' -c 'qa!'`
Level 4 `git status --short`: the orchestrator-owned `plan/009_*` entries are not yours; everything
else must be the new/extended files above.

# PRP — P1.M2.T2.S2: Pin Neovim Insert-mode target and track invalidation

**Plan:** `plan/009_ef3b49b0fc0d` · **Parent:** P1.M2.T2 (Ship the Neovim adapter) · **PRD:** §4.8.1 A (shared context/seed), C (target validity), D (adapter boundaries — Neovim) · **Consumes:** P1.M2.T2.S1 (libuv transport + `NativeSessionClient`) · **Hands off to:** S3 (byte-exact edit + ACK), S4 (actions).

---

## Goal

**Feature Goal**: Implement the Neovim adapter's **target layer**: pin the live Insert-mode buffer/window/caret/`changedtick` at an explicit Start, capture the pre-caret seed per PRD §4.8.1 A, and run a **sticky invalidation guard** per §4.8.1 C that calls `client:lost()` (delivery disabled FIRST) on caret move, manual edit (incl. undo/redo — "even if the user immediately returns"), mode/buffer/window change, unload, selection, or process exit — with exactly ONE exemption (the adapter's own verified splice, S3's bracket). Eligibility refuses special/read-only/nonmodifiable/selection/excluded targets visibly; there is NO fallback to global delivery. Every editor-API call runs inside `vim.schedule` guarded by a local generation. S2 delivers the **pinned checkpoint + validity hook** (`assert_live()` recheck set) that S3 consumes before each splice and S4 exposes as actions.

**Deliverable** (new files under `integrations/neovim/`; additive README section; no daemon/Pi/config edits):
1. `lua/voice_typing/target.lua` — refusal taxonomy, `TargetCheckpoint`, `eligibility()`, `capture_seed()` (newest ≤4 KiB pre-caret UTF-8 suffix, code-point-truncated, never past the caret), `pin_target()`.
2. `lua/voice_typing/guard.lua` — `TargetGuard`: sticky `pin → observe → revoke(→ client:lost())`, the own-mutation bracket, hook wiring/detach, generation-guarded scheduled callbacks, `assert_live()`.
3. `tests/target_guard_test.lua` — hermetic suite over a mocked `api` facade + mock client/scheduler (~22 cases) and ONE guarded real-runtime headless case.
4. `integrations/neovim/README.md` — append: eligibility, `send_context` opt-out, invalidation, the Lua checkpoint contract.

**Success Definition**:
- (a) `pin_target` refuses each ineligible case with ONE visible reason (`not_mounted|unsupported_editor|unsupported_mode|readonly|nonmodifiable|special_buffer|selection_present|paste_marker|excluded`); Start requires `mode == "i"`; a normal file buffer (the unsaved Pi external draft) and a scratch buffer both pin.
- (b) The seed is the newest ≤4096 BYTES of pre-caret text across lines, cut on a UTF-8 code-point boundary (a 6000-byte CJK body → ≤4096 bytes starting on a non-continuation byte); `send_context=false` and whitespace-only ⇒ `""`; text after the caret is NEVER read.
- (c) The checkpoint stores `buf, win, row, col(byte), tick, mode="i", send_context, session_id` — never the seed text.
- (d) `revoke` is idempotent + sticky, clears the checkpoint, detaches, then calls `client:lost()` **exactly once, synchronously, before returning**; `pin()` on a dead guard refuses (never resurrects).
- (e) Every invalidation class maps to its reason: tick change ⇒ `edit`/`edit_and_return`; caret move (tick unchanged) ⇒ `caret_move`; mode ≠ i ⇒ `mode_change`; window/buffer switch, unload (`is_loaded` false while `is_valid` true) ⇒ `replaced`; selection ⇒ `selection`; `VimLeavePre` ⇒ `shutdown`. Own-mutation bracket suppresses the self-edit.
- (f) After revoke the `nvim_buf_attach` callbacks return `true` (detach) and the augroup is deleted; a stale scheduled closure (captured generation) never acts.
- (g) `timeout 120 integrations/neovim/tests/run.sh` → exit 0 with S2's suite included (S1's vectors still pass); `git status --short` shows ONLY new files under `integrations/neovim/` (+ the README append).

## User Persona

**Target User**: the Neovim user dictating into an ordinary buffer (or the unsaved Pi external-editor draft) who opts in via S4's actions; and the sibling implementers S3 (consumes `assert_live()` + the checkpoint) and S4 (consumes `pin_and_start` + reasons for UI).

**Use Case**: Start in Insert mode at a mid-draft caret → the adapter pins exactly that buffer/window/caret, seeds the decoder from the text before the caret, and the moment the user moves, edits, switches, or leaves, the session is dead — a late final can never land in the wrong place.

**Pain Points Addressed**: dictation landing at a moved caret / in a different buffer / in a closed Pi draft after Neovim exits; silent fallback to global typing; privacy worry about the seed (opt-out).

## Why

- **§4.8.1 C is the safety core of the editor integration**: "moving a caret … invalidates the session even if the user immediately returns", sticky per id, before `lost`/`cancel`/close. This task IS that law for Neovim; S3's splice is only safe on top of it.
- **Cross-adapter parity**: the Pi adapter already ships `target.ts`/`guard.ts` with a pinned reason taxonomy and test-pinned laws; mirroring it in Lua keeps one contract, one README vocabulary, and S4's UI reasons identical across editors.
- **Live-verified, not assumed**: three facts a naive implementation gets WRONG were verified on nvim v0.12.6 — `nvim_buf_detach` does not exist (detach = return `true` from a callback), `on_changedtick` never fires (use `on_bytes`/`on_lines` + `CursorMovedI`), and `nvim_buf_is_valid` stays true after `bdelete!` while `is_loaded` flips (liveness must pair both). The PRP encodes all three.
- **Parallel-safe**: S1 owns `protocol.lua`/`transport.lua`/`client.lua`/`init.lua`/`run.sh`; S2 adds `target.lua`/`guard.lua`/`target_guard_test.lua` and only *appends* to README/run.sh if S1 has landed (else leaves the wiring note for S4).

## What

Two new Lua modules mirroring the Pi reference layering, a hermetic test file, and a README append. `pin_target` runs in ONE synchronous UI turn with zero editor mutation; `TargetGuard` attaches the documented hooks (`nvim_buf_attach` + scoped autocmds) and revokes sticky-first; every observation and every scheduled closure rechecks generation + liveness.

### Success Criteria

- [ ] `target.lua`: `REFUSAL_REASONS`, `TargetCheckpoint`, `eligibility`, `capture_seed`, `pin_target` per (a)-(c).
- [ ] `guard.lua`: `TargetGuard` with `pin/live/checkpoint/revocation_reason/revoke/assert_live/run_own_mutation` + observations per (d)-(f).
- [ ] `target_guard_test.lua`: ~22 hermetic cases green + the guarded real-runtime case (pin → cursor move ⇒ `caret_move`; unload ⇒ `replaced`).
- [ ] README append covers eligibility / `send_context` opt-out / invalidation / the Lua checkpoint contract (Mode A).
- [ ] No edits to `voice_typing/*`, `integrations/pi/*`, S1's modules, fixtures; no new config knob; no temp-file or persistent-draft access anywhere.

## All Needed Context

### Context Completeness Check

_Pass._ A developer new to this repo gets: S1's exact client surface to call (`start(context)`, `lost()`, the generation-guard law), the Pi reference classes to mirror 1:1 (reason unions quoted), the PRD §4.8.1 A/C/D clauses quoted, and — decisively — a **live-verified table of 14 Neovim API facts** (research §2) that replaces guessing: cursor byte units, tick semantics for edit/undo vs caret-only moves, the real detach mechanism, the `is_valid`/`is_loaded` split, buftype/option semantics for eligibility, the autocmd set, the code-point-boundary tail truncation with the correct cut index, and the exact seed read shape. Module skeletons + the test matrix are enumerated.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/P1M2T2S2/research/neovim_target_pin.md
  why: "§1 the contracts (S1 client surface :185-189/:302; the Pi target.ts/guard.ts reason unions +
        laws; PRD §4.8.1 A/C/D clauses). §2 ★ THE 14 LIVE-VERIFIED nvim v0.12.6 FACTS ★ (cursor bytes,
        tick-on-undo, caret-no-tick, own-edit fires on_bytes, detach=return true, on_changedtick dead,
        is_valid-vs-is_loaded, window equality, buftype/option semantics, autocmd set, mode strings,
        the TAIL-newest truncation cut index, seed read shape). §3 design (target.lua/guard.lua/init
        wiring). §4 test matrix. §5 README content."
  critical: "§2 rows marked 'verified' are the anti-footgun list — each one is a bug an unverified
             implementation would ship."

- docfile: plan/009_ef3b49b0fc0d/P1M2T2S1/PRP.md
  why: "The transport contract S2 builds on: NativeSessionClient callbacks (:185-186), start/ack/
        stop/cancel/lost with disable-first (:187-189), the generation-guarded vim.schedule law, the
        handoff line (:302: 'client:start(context_text); client:lost() on target invalidation
        (disable-first)'), module layout + tests/run.sh (S1 owns), and the nvim -c heredoc gotcha
        (use a luafile for probes)."
  critical: "DO NOT touch S1's files except an additive run.sh hook + README append, and only if S1
             has landed; otherwise leave the wiring note for S4."

- docfile: plan/009_ef3b49b0fc0d/architecture/editor_apis.md   # § Neovim
  why: "The API map: nvim_win_get_cursor units, changedtick, zero-width set_text, vim.schedule
        generation check, nvim_buf_attach + documented hooks, self-edit guard, refusal classes,
        Insert-preserving action route, and the external-editor law (live unsaved buffer; no temp
        path; no save)."
  critical: "Its on_* guidance is right; the research §2 table CORRECTS two details it leaves
             implicit (detach mechanism; is_loaded)."

- file: integrations/pi/src/target.ts   # + integrations/pi/src/guard.ts
  why: "The reference layering to mirror in Lua: RefusalReason/RevocationReason unions (:27-62),
        TargetCheckpoint shape, pinTarget's single-turn refusal semantics, TargetGuard's sticky
        revoke→lost() ordering, the ONE own-mutation exemption, observation→reason mapping,
        attach/detach restoring prior observers."
  critical: "Parity is the point — reuse the reason strings verbatim so S4's UI is shared."

- file: plan/009_ef3b49b0fc0d/prd_snapshot.md   # §4.8.1 A (:442), C (:472), D-Neovim (:481)
  why: "The normative seed rule (newest 4 KiB before the caret, across lines, code-point boundary,
        no selection/after-caret reads, empty valid, send_context opt-out, visible refusal), the
        sticky invalidation law (caret/edit/undo/switch/modal/read-only; before lost/cancel/close;
        only own edits advance the checkpoint), and the Neovim adapter boundary (pin buf+win+byte
        col/row+tick; attach + autocmds; recheck before mutation; ordinary buffers incl. unsaved Pi
        draft; refuse special/read-only; no temp file/save/wrapper)."
  critical: "READ-ONLY. Start refuses non-insert mode in v1."

- url: https://neovim.io/doc/user/api.html#nvim_buf_attach()
  why: "on_bytes/on_lines callback contract; return true to DETACH (no nvim_buf_detach exists)."
  critical: "Verified live: returning true stopped further callbacks (calls=1)."
- url: https://neovim.io/doc/user/api.html#nvim_win_get_cursor()
  why: "(1-based row, 0-based BYTE col) — the seed prefix and caret equality are byte-based."
  critical: "Never use display columns or char counts as the offset (editor_apis.md)."
- url: https://neovim.io/doc/user/autocmd.html#CursorMovedI
  why: "Caret-only moves do not bump changedtick (verified) — CursorMovedI is the caret observer."
  critical: "ModeChanged/InsertLeave give the mode transitions; BufUnload the unload."
```

### Current Codebase tree (relevant slice)

```bash
integrations/neovim/                 # S1 creates the plugin skeleton (parallel).
├── lua/voice_typing/
│   ├── protocol.lua / transport.lua / client.lua / init.lua   # S1 — READ-ONLY (additive init wiring only if landed).
│   ├── target.lua                   # CREATE (S2): refusal taxonomy + checkpoint + eligibility + capture_seed + pin_target.
│   └── guard.lua                    # CREATE (S2): TargetGuard sticky revoke + hooks + assert_live.
├── tests/
│   ├── target_guard_test.lua        # CREATE (S2): mocked-api hermetic suite + 1 guarded real-runtime case.
│   └── run.sh                       # S1 — additive hook only (if landed).
└── README.md                        # S1 creates; S2 APPENDS the eligibility/opt-out/invalidation/checkpoint section.
# voice_typing/*, integrations/pi/* — UNTOUCHED.
```

### Known Gotchas of our codebase & Library Quirks

```lua
-- CRITICAL #1 — DETACH: return TRUE from the on_* callback (verified: calls stopped at 1). There is
--   NO nvim_buf_detach (E5113 nil). guard:detach() flips `dead`; every callback then returns true.
-- CRITICAL #2 — on_changedtick is ACCEPTED but NEVER FIRES (verified fired=0). Detect edits via
--   on_bytes/on_lines (tick comparison) and caret moves via the CursorMovedI autocmd (a caret-only
--   move does NOT bump the tick — verified tick_same=true).
-- CRITICAL #3 — UNDO STILL MOVES THE TICK (verified tick_moved=true on edit+undo). So tick inequality
--   is THE sticky signal for PRD's "edit-and-return" — never compare text equality to "forgive" it;
--   text equality only selects the reason string (edit_and_return vs edit).
-- CRITICAL #4 — LIVENESS: nvim_buf_is_valid STAYS TRUE after bdelete! while nvim_buf_is_loaded goes
--   FALSE (verified). assert_live must require is_valid AND is_loaded (+ the BufUnload autocmd),
--   plus nvim_get_current_win() == cp.win (flips after wincmd p — verified) and mode == "i".
-- CRITICAL #5 — OWN EDITS FIRE on_bytes (verified). S3's splice MUST run inside guard:run_own_mutation
--   or the guard revokes itself on its own edit. The bracket is the ONE exemption (Pi parity).
-- CRITICAL #6 — CURSOR UNITS: {1-based row, 0-based BYTE col}. Seed prefix = lines[row]:sub(1, col)
--   in bytes; caret equality compares row + byte col. Never char counts / display cols.
-- CRITICAL #7 — SEED TRUNCATION IS TAIL-NEWEST, not S1's head truncate_utf8: cut INDEX i = #s - 4096 + 1,
--   then advance while (byte & 0xC0) == 0x80 (verified: 6000-byte CJK → 4095 bytes, boundary ok).
--   Implement locally; the wire validator (S1) only caps the already-truncated string.
-- CRITICAL #8 — ELIGIBILITY: buftype == "" covers scratch AND ordinary file buffers (both verified
--   ""); refuse any non-empty (terminal/prompt/help/quickfix…); readonly and nomodifiable are
--   INDEPENDENT options (verified) — check both; mode must be exactly "i" (visual = mode v/V/\22).
-- CRITICAL #9 — REVOKE ORDER IS FIXED AND SYNCHRONOUS: dead=true → clear cp → detach → client:lost().
--   Idempotent; exactly one lost(); pin() on a dead guard refuses. Mirror guard.ts:revoke exactly.
-- CRITICAL #10 — GENERATION GUARD: every autocmd/attach closure captures gen; vim.schedule(fn) rechecks
--   gen == self.gen before acting; revoke() bumps gen. A stale closure can never resurrect/double-revoke.
-- CRITICAL #11 — PRIVACY: the checkpoint stores the seed's BYTE LENGTH only, never its text; never read
--   selection contents, text after the caret, other buffers, or Pi's temp file; send_context=false ⇒ "".
-- CRITICAL #12 — NVIM -c CANNOT TAKE A MULTILINE HEREDOC (S1 gotcha; hit again this session): write
--   probes/tests to a bounded temp luafile and run `nvim --headless -u NONE -i NONE -n -c "luafile …"`.
--   AGENTS.md: every nvim/pytest run under `timeout`; remove the temp file in a trap.
```

## Implementation Blueprint

### Data models and structure

```lua
-- target.lua
REFUSAL_REASONS = {not_mounted, unsupported_editor, unsupported_mode, readonly, nonmodifiable,
                   special_buffer, selection_present, paste_marker, excluded}
TargetCheckpoint = { buf=number, win=number, row=number, col=number(byte 0-based), tick=number,
                     mode="i", send_context=bool, session_id=string, pinned_text_len=number }
PinResult = {ok=true, checkpoint=TargetCheckpoint, seed=string} | {ok=false, reason=REFUSAL_REASONS}
REVOCATION_REASONS = {user_input, edit, edit_and_return, caret_move, paste, selection, mode_change,
                      replaced, shutdown, client_lost, not_insertable, caret_out_of_range, uncertain}
                      -- Pi parity; the last three are S3's splice outcomes (S2 defines the union)
-- guard.lua
TargetGuard = { pin(opts) -> PinResult, live -> bool, checkpoint -> TargetCheckpoint|nil,
                revocation_reason -> REVOCATION_REASONS|nil, revoke(reason), assert_live() -> cp|nil,reason,
                run_own_mutation(fn), detach() }
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: CREATE integrations/neovim/lua/voice_typing/target.lua
  - IMPLEMENT: REFUSAL_REASONS + REVOCATION_REASONS tables; TargetCheckpoint constructor; eligibility(facts)
    (win/buf valid+loaded, buftype=="", modifiable, not readonly, mode=="i", no selection, not excluded);
    capture_seed(api, buf, row, col, {send_context}) — lines[0,row) + caret-row byte prefix, "\n"-join,
    TAIL-newest ≤4096 bytes on a code-point boundary (Critical #7), whitespace-only ⇒ ""; pin_target(deps, opts)
    — ONE synchronous turn, zero mutation, returns PinResult; stores pinned_text_len (never text).
  - INJECTABLE: the `api`/`vim` facade arrives via deps (tests mock it); default = vim.api/vim.

Task 2: CREATE integrations/neovim/lua/voice_typing/guard.lua
  - IMPLEMENT: TargetGuard mirroring guard.ts — pin()/live/checkpoint/revocation_reason; revoke(reason)
    in the FIXED order (Critical #9); assert_live() = the recheck set (Critical #4 + tick + caret + mode);
    run_own_mutation bracket; observations → reasons (edit_and_return when tick moved AND text+caret match
    the pin; caret_move when only the caret moved); attach(): nvim_buf_attach(on_bytes/on_lines returning
    true once dead) + a named augroup with CursorMovedI/ModeChanged/InsertLeave/WinEnter/WinLeave/BufEnter/
    BufUnload/BufDelete/VimLeavePre (buffer-scoped where applicable); detach() deletes them.
  - GENERATION GUARD on every scheduled closure (Critical #10).

Task 3: CREATE integrations/neovim/tests/target_guard_test.lua (+ additive run.sh hook if S1 landed)
  - MOCKED api facade (in-memory lines/cursor/tick/mode/options/valid/loaded), immediate vim.schedule,
    mock client recording lost() order. ~22 cases per research §4 + ONE real-runtime headless case
    guarded on nvim presence (luafile, not -c heredoc — Critical #12).

Task 4: APPEND integrations/neovim/README.md (Mode A)
  - Eligibility (ordinary live writable buffers incl. the unsaved Pi external draft; every refusal reason),
    send_context opt-out (false ⇒ empty seed, pinned delivery unchanged), invalidation (sticky; the event
    list; "moving the caret ends the session even if you move back"), and the Lua checkpoint contract
    (fields + the assert_live recheck set S3 consumes).
```

### Implementation Patterns & Key Details

```lua
-- (1) The seed read + TAIL-newest truncation (PRD §4.8.1 A; Critical #6/#7):
local function capture_seed(api, buf, row, col, send_context)
  if not send_context then return "" end
  local lines = api.nvim_buf_get_lines(buf, 0, row, false)   -- rows [1..row] (0-based [0,row))
  lines[#lines] = lines[#lines]:sub(1, col)                    -- caret row: BYTE prefix only, never past caret
  local text = table.concat(lines, "\n")
  if text:match("^%s*$") then return "" end                    -- whitespace-only ⇒ unseeded
  if #text <= 4096 then return text end
  local i = #text - 4096 + 1
  while i <= #text and (text:byte(i) & 0xC0) == 0x80 do i = i + 1 end   -- off continuation bytes
  return text:sub(i)
end

-- (2) Revoke order (Critical #9) — exactly guard.ts:revoke:
function TargetGuard:revoke(reason)
  if self.dead then return end
  self.dead, self.last_reason, self.cp = true, reason, nil
  self.gen = self.gen + 1            -- stale scheduled closures die here
  self:detach()                      -- callbacks return true; augroup deleted
  self.deps.client().lost()          -- delivery dead BEFORE this returns (S1's disable-first)
end

-- (3) The attach callbacks (Critical #1/#2/#10):
local on_bytes = function() if self.dead then return true end   -- true = DETACH
  self:_schedule(self.gen, function() self:observe_bytes(api.nvim_buf_get_changedtick(buf)) end)
  return false end
-- CursorMovedI autocmd → observe_cursor (caret-only move; tick unchanged — Critical #2)

-- (4) assert_live (Critical #4) — S3 calls it in its single synchronous turn before splicing:
function TargetGuard:assert_live()
  local cp = self.cp
  if self.dead or not cp then return nil, self.last_reason or "not_pinned" end
  if not (api.nvim_buf_is_valid(cp.buf) and api.nvim_buf_is_loaded(cp.buf)) then return nil, "replaced" end
  if api.nvim_get_current_win() ~= cp.win then return nil, "replaced" end
  if api.nvim_get_mode().mode ~= "i" then return nil, "mode_change" end
  if api.nvim_buf_get_changedtick(cp.buf) ~= cp.tick then return nil, "edit" end
  local row, col = unpack(api.nvim_win_get_cursor(cp.win))
  if row ~= cp.row or col ~= cp.col then return nil, "caret_move" end
  return cp
end
```

### Integration Points

```yaml
CONSUMES (S1 — do not modify beyond additive hooks):
  - client.lua: "NativeSessionClient:start(seed) on pin OK; :lost() from revoke (disable-first)"
  - init.lua: "optional additive M.pin_and_start(client, opts) convenience — else S4 wires it"
HANDS OFF:
  - S3: "guard:assert_live() + checkpoint (buf/win/row/col/tick) before each splice; splice runs inside
         guard:run_own_mutation(); S3 re-pins ONCE after its own verified edit (tick advanced by own edit)"
  - S4: "pin_and_start results + refusal/revocation reasons for UI; <Plug> actions call the same path"
NOT TOUCHED:
  - voice_typing/*, integrations/pi/*, fixtures, config (no new knob), Pi temp files (never read/write)
```

## Validation Loop

### Level 1: Syntax & Style

```bash
cd /home/dustin/projects/voice-typing
timeout 20 nvim --headless -u NONE -i NONE -n -c 'lua assert(loadfile("integrations/neovim/lua/voice_typing/target.lua")); assert(loadfile("integrations/neovim/lua/voice_typing/guard.lua")); print("loadfile OK")' -c 'qa!'
```

### Level 2: Unit Tests (THE gate)

```bash
cd /home/dustin/projects/voice-typing
# S2's suite + S1's (if run.sh has the hook; else run the file directly):
timeout 120 integrations/neovim/tests/run.sh                 # exit 0
timeout 60 nvim --headless -u NONE -i NONE -n -c 'set rtp+=integrations/neovim' -c 'luafile integrations/neovim/tests/target_guard_test.lua' -c 'qa!'   # all S2 cases pass
# Fast Python sweep unaffected (no Python changes): timeout 600 .venv/bin/python -m pytest tests/ --ignore=tests/test_feed_audio.py -q
```

### Level 3: Real-runtime microprobe (guarded; bounded temp luafile, trap-removed)

```bash
cd /home/dustin/projects/voice-typing
# Pin a REAL scratch buffer in Insert (started via :startinsert under a PTY-less headless is "n" — so
# the real case pins in mode "n" ONLY if eligibility is mode-agnostic in the test build; the PRODUCTION
# rule stays mode=="i". The guarded case proves the API wiring: move the cursor ⇒ revoke("caret_move");
# bdelete! ⇒ revoke("replaced") via is_loaded — never via is_valid alone.
```

### Level 4: Scope guard

```bash
git status --short   # ONLY new files under integrations/neovim/ (+ README/run.sh additive edits if S1 landed)
```

## Final Validation Checklist

### Technical Validation
- [ ] `loadfile` OK for both modules; `timeout 120 integrations/neovim/tests/run.sh` → exit 0.
- [ ] ~22 hermetic cases + the guarded real-runtime case pass.
- [ ] No Python source changed; the fast sweep is unaffected.

### Feature Validation
- [ ] Refusal matrix complete; Start refuses non-Insert; file + scratch buffers pin.
- [ ] Seed: newest ≤4096 bytes, code-point boundary, across lines, never past the caret, `""` on opt-out/whitespace.
- [ ] Sticky revoke: idempotent, cp cleared, detached, `lost()` exactly once after; dead guard refuses `pin()`.
- [ ] Reason mapping incl. edit-and-return (tick) and caret-only move (autocmd); own-mutation exemption works.
- [ ] `assert_live` catches unload (is_loaded), window switch, mode change, tick/caret drift.

### Code Quality Validation
- [ ] Mirrors Pi's `target.ts`/`guard.ts` taxonomy + laws verbatim (cross-adapter parity).
- [ ] Every editor-API call inside generation-guarded `vim.schedule`; zero mutation at pin.
- [ ] Only `integrations/neovim/` touched; no S1 module edits beyond additive hooks.

### Documentation & Deployment
- [ ] README append: eligibility / `send_context` opt-out / invalidation / Lua checkpoint contract (Mode A).
- [ ] No temp-file access, no save, no wrapper, no new config knob.

---

## Anti-Patterns to Avoid

- ❌ Don't call `nvim_buf_detach` or rely on `on_changedtick` — neither works (Criticals #1/#2; both verified).
- ❌ Don't trust `nvim_buf_is_valid` alone after `bdelete!` — pair with `is_loaded` + `BufUnload` (Critical #4).
- ❌ Don't "forgive" an edit-and-return because the text matches — the tick moved; it's a loss (Critical #3).
- ❌ Don't let S3's splice run outside `run_own_mutation` — the guard would revoke on its own edit (Critical #5).
- ❌ Don't use S1's head-`truncate_utf8` for the seed — the seed needs the TAIL-newest cut (Critical #7).
- ❌ Don't read text after the caret, selection contents, other buffers, or Pi's temp file (Critical #11 / PRD).
- ❌ Don't resurrect a revoked guard or call `lost()` twice; keep the fixed revoke order (Critical #9).
- ❌ Don't edit S1's modules/fixtures, `voice_typing/*`, or `integrations/pi/*`; no new config knob.
- ❌ Don't run nvim untimed or via `-c` heredocs (Critical #12 / AGENTS.md).

---

## Confidence Score

**9/10** — the three facts that would have sunk an unverified implementation (detach mechanism, dead `on_changedtick`, `is_valid`/`is_loaded` split) plus eleven more were verified live on the installed nvim v0.12.6; the Pi reference layering gives a 1:1 template with test-pinned laws; S1's client surface and handoff line are explicit; the modules and the ~22-case test matrix are enumerated. Residual risk is LuaJIT idiom drift in the mock facade — mitigated by keeping the facade a plain table of functions and the real-runtime case guarded.

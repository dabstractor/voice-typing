# Research — Pin Neovim Insert-mode target + track invalidation (P1.M2.T2.S2)

Verified live on **nvim v0.12.6** (`--headless -u NONE -i NONE -n`) + in-tree reads of the
Pi reference layering (`integrations/pi/src/target.ts`, `guard.ts`) + S1's contract
(`P1M2T2S1/PRP.md`) + `architecture/editor_apis.md` §Neovim + PRD §4.8.1 A/C/D.
**Locate by named symbol** — S1 lands in parallel and line numbers drift.

## 1. What S2 consumes (contracts)

### 1.1 S1's client interface (the transport + session state machine — DO NOT re-implement)
- `lua/voice_typing/init.lua` → `socket_path()`; `protocol.lua` (pure: `validate_request`,
  `encode_line`, `truncate_utf8`, constants `limits.context = 4096` bytes); `transport.lua`
  (libuv pipe, injectable `pipe`); `client.lua` → `NativeSessionClient`:
  - `callbacks = {on_state, on_listening(seeded, reason), on_offer({seq, text}), on_finishing,
    on_ended(reason, recoverable), on_loss(reason), on_error(code)}` (S1 PRP :185-186)
  - `client:start(context_text) -> boolean` (false if not idle — one session per lifetime)
  - `client:ack(seq)` (S3), `client:stop()/cancel()/lost()` — **lost/cancel disable delivery
    FIRST** (S1 PRP :187-189, :302)
  - Every UI/editor-API call happens ONLY inside `vim.schedule` guarded by a local generation.
- S2's handoff line from S1 (:302): **"client:start(context_text); client:lost() on target
  invalidation (disable-first)"**. S2 OWNS deciding *when* to call `lost()` and *what* context to pass.

### 1.2 The Pi reference layering to mirror in Lua (same reason taxonomy, cross-adapter parity)
`target.ts:27-62`: `RefusalReason = paste_marker|selection_present|unsupported_mode|
unsupported_editor|not_mounted|unsupported`; `RevocationReason = user_input|edit|edit_and_return|
caret_move|paste|submit|selection|external_action|replaced|mode_change|shutdown|client_lost|
not_insertable|caret_out_of_range|uncertain` (last three are S3's splice outcomes — S2 defines the
union; S3 adds). `TargetCheckpoint` pins editor identity + caret + revision (Pi) / here: buffer
handle, window handle, row/byte-col, `changedtick`.
`guard.ts`: TargetGuard = sticky pin → observe → revoke(→ `client.lost()`) with ONE exemption
(`runOwnMutation` bracket for the adapter's own verified splice — S3's), observations
`observeInput/observeSettled/observeChange/observeSubmit`, detach restores prior observers.
**S2 mirrors this class 1:1 in Lua as `target.lua` (pin) + `guard.lua` (sticky revoke).**

### 1.3 PRD §4.8.1 (normative)
- A (:442): snapshot the insertion point; send at most the newest 4 KiB **before** the caret,
  across lines, UTF-8 code-point-truncated; never read selection/after-caret/other buffers; no
  editor mutation to gather it; empty/whitespace-only is valid/unseeded; `send_context` option
  (default true); false ⇒ empty seed, still pinned delivery. Ineligible targets **refuse visibly**.
- C (:472): caret move, manual edit (incl. undo/redo/history completion), draft switch, losing
  the invoking surface/window, entering modal/selection/read-only ⇒ invalidate **even if the user
  immediately returns**; sticky per id, occurs BEFORE `lost`/`cancel`/close; queued callbacks
  recheck before editing. Only the adapter's own successful edit advances the checkpoint.
- D (:481, Neovim): Start refuses non-insert mode in v1; pin buffer + window handles, UTF-8 byte
  col/row, `nvim_buf_get_changedtick`; observe edits, cursor movement, mode/window/buffer exit,
  process exit (`nvim_buf_attach` + autocmds); recheck live handles/eligibility/tick immediately
  before mutation; distinguish own updates; ordinary modifiable buffers incl. the **live unsaved
  Pi draft**; refuse special/terminal/prompt/read-only/nonmodifiable/excluded; no temp-file
  access, no save, no wrapper.

## 2. ★ Live-verified Neovim API facts (nvim v0.12.6) — the load-bearing list ★

| Fact | Verified result | Consequence for S2 |
|---|---|---|
| `nvim_win_get_cursor` = `{one-based row, ZERO-based BYTE col}` | row=2 col=7 → `line:sub(1,7)` = `"héllo "` (7 bytes) | seed prefix = `lines[row]:sub(1, col)` in BYTES |
| `nvim_buf_get_changedtick` advances on `nvim_buf_set_text` (incl. zero-width) | `true` | tick is the edit detector |
| **Edit-and-return via `undo` still moves the tick** (`tick_moved=true`) | verified | tick comparison catches PRD's "even if the user immediately returns" — never rely on text equality |
| **Caret-only move does NOT move the tick** (`tick_same=true`) | verified | caret moves need `CursorMovedI` (autocmd), not on_bytes |
| `nvim_buf_attach` `on_bytes` fires for our OWN `set_text` too | `fired=1` | the self-edit guard (own-mutation bracket) is mandatory |
| **Detach = return `true` from an `on_*` callback** (`calls=1` then silence); `nvim_buf_detach` does NOT exist (E5113 nil) | verified | `detach()` sets a flag the callbacks read to return `true`; never call a detach API |
| `on_changedtick` option accepted but **never fires** (`fired=0`) | verified | do not use it; use `on_bytes`/`on_lines` |
| **After `bdelete!`: `nvim_buf_is_valid` stays TRUE while `nvim_buf_is_loaded` goes false** | verified | the liveness recheck must be `is_valid AND is_loaded` + a `BufUnload` autocmd; the handle check alone lies |
| `nvim_get_current_win() == pinned_win` flips after `wincmd p` (win still valid) | verified | window liveness = handle equality vs `nvim_get_current_win()`, + `WinEnter/WinLeave/BufEnter` autocmds |
| `buftype` = `""` for BOTH scratch/no-name and ordinary file buffers; `"terminal"` for terminal | verified | eligibility = `buftype == ""` (refuse `terminal/prompt/help/quickfix/nvimtree` etc. — any non-empty) + `modifiable` + not `readonly` |
| `setlocal readonly` ⇒ `readonly=true` (`modifiable` stays true); `setlocal nomodifiable` ⇒ `modifiable=false` | verified | check BOTH options; they are independent |
| Events exist: `CursorMovedI`, `ModeChanged`, `InsertLeave/InsertEnter`, `BufEnter/Leave/WinEnter/Leave`, `BufUnload/Delete`, `VimLeavePre` | all `exists=1` | the invalidation hook set |
| `nvim_get_mode().mode` = `"n"`/`"i"`/`"v"`/`"V"`/`"\22"`/`"R"`/…; visual detectable via `mode:find("v")` or blockmode | verified | Start requires `mode == "i"` (PRD: refuses non-insert in v1); any later mode ≠ "i" revokes (`mode_change`) |
| Newest-≤N-byte suffix on a code-point boundary | cut INDEX `i = #str - n + 1`, then advance while `(byte & 0xC0) == 0x80`; 6000-byte CJK → 4095 bytes, boundary ok | the seed truncation (S1's `truncate_utf8` is head-truncation for the WIRE; the SEED needs the TAIL-newest cut — implement locally) |
| Seed read shape | `get_lines(buf, 0, row)` then `lines[#lines] = lines[#lines]:sub(1, col)` → never past the caret | exact PRD §4.8.1 A read |

## 3. Design

### 3.1 `lua/voice_typing/target.lua` (pure over an injectable `api`/`uv` facade)
- `REFUSAL_REASONS` = Pi's set (parity): `not_mounted|unsupported_editor|paste_marker|
  selection_present|unsupported_mode|readonly|nonmodifiable|special_buffer|excluded`.
- `TargetCheckpoint = { buf, win, row, col(byte), tick, mode="i", send_context, session_id(local),
  pinned_lines_hash? }` — NO seed text retained beyond what `start()` consumed (privacy: the
  checkpoint stores the seed's byte length only, not the text).
- `eligibility(facts) -> ok | refusal`: cur win/buf valid+loaded; `buftype == ""`; `modifiable`;
  not `readonly`; mode == "i"; no visual/selection (`mode()` not v/V/CTRL-V, `vim.fn.mode(true)`);
  not excluded (`ft`/`buftype` denylist passed by caller; default `{}`).
- `capture_seed(api, buf, win, opts) -> string`: `send_context == false` ⇒ `""`; else read lines
  `[0, row)` + caret-row prefix `:sub(1,col)`, join with `"\n"`, take the newest ≤4096 bytes on a
  code-point boundary (§2), return; whitespace-only ⇒ `""`.
- `pin_target(deps, opts) -> {ok=true, checkpoint, seed} | {ok=false, reason}` — ONE synchronous
  UI turn, NO editor mutation.

### 3.2 `lua/voice_typing/guard.lua` (sticky revoke; mirrors guard.ts)
- `TargetGuard.new(deps)`; `guard:pin(opts)` (refuses on a dead guard — never resurrects);
  `guard.live`, `guard.checkpoint` (nil once revoked), `guard.revocation_reason`;
  `guard:revoke(reason)` — **idempotent, sticky**: `dead=true`, clear cp, `detach()`, then
  `deps.client().lost()` synchronously (delivery dead before return). `guard:assert_live()` →
  cp or `nil, reason` (Lua idiom instead of throw). `guard:run_own_mutation(fn)` = the ONE
  exemption bracket (S3's splice).
- Observations (public for tests): `observe_bytes(tick_now)` — if not `own`: tick ≠ cp.tick ⇒
  `edit` (the undo/edit-and-return case is covered: tick moved, reason `edit_and_return` when
  text+caret match the pinned snapshot — capture `pinned_text_hash`+caret at pin for the
  distinction); `observe_cursor()` — caret ≠ cp ⇒ `caret_move`; `observe_mode(mode)` — mode ≠
  "i" ⇒ `mode_change`; `observe_win_enter/leave/buf_enter` — cur win/buf ≠ pinned ⇒ `replaced`
  (target switch); `observe_unload(buf)` — buf == cp.buf ⇒ `replaced`; `observe_vimleave` ⇒
  `shutdown`; `observe_selection()` ⇒ `selection`.
- Hook wiring (attach): `api.nvim_buf_attach(buf, false, {on_bytes=…, on_lines=…})` (callbacks
  return `true` once `dead` to detach); `api.nvim_create_augroup` + `nvim_create_autocmd` for
  `CursorMovedI,ModeChanged,InsertLeave,WinEnter,WinLeave,BufEnter,BufUnload,BufDelete,VimLeavePre`
  with `buffer=buf` scoping where applicable; `detach()` deletes the augroup + autocmd ids and
  flips the callbacks to return `true`. Revoke order is FIXED: mark dead → detach → lost().
- The "scheduled generation check" (editor_apis.md): every autocmd/attach callback captures
  `gen` at schedule time; `vim.schedule(function() if gen ~= self.gen then return end … end)`;
  `revoke()` bumps `gen`. A stale scheduled closure can never resurrect or double-revoke.
- All observations are re-checked at splice time by `assert_live()` (S3 calls it in its
  single synchronous turn: `is_valid and is_loaded`, cur win == cp.win, mode == "i", tick == cp.tick,
  caret == cp.row/col).

### 3.3 `lua/voice_typing/init.lua` (additive, S1 owns the file)
`M.pin_and_start(client, opts) -> result` convenience: `pin_target` → on ok `client:start(seed)`
→ on refusal return the reason for visible surfacing (S4 renders). If S1's file is not yet
landed when S2 runs, S2 places this in its own `target.lua`/`guard.lua` and leaves the `init.lua`
wiring line to S4 (S4 owns actions) — record which.

## 4. Tests (`integrations/neovim/tests/target_guard_test.lua` + `run.sh` hook — S1 owns run.sh)
Mock the `api` facade (a table of functions over an in-memory buffer model: lines, cursor, tick,
mode, options, valid/loaded flags) + a mock `vim.schedule` (immediate queue) + a mock client
recording `lost()` order. Cases: (1) eligibility matrix — each refusal reason; (2) seed capture:
empty, whitespace-only ⇒ "", send_context=false ⇒ "", multiline, multibyte cut at 4096 boundary
(starts on a non-continuation byte, ≤4096), never reads past the caret (text after caret absent);
(3) pin stores buf/win/row/col/tick; (4) revoke is idempotent, sticky, calls `lost()` exactly
once AFTER clearing the cp, and `pin()` on a dead guard refuses; (5) every observation maps to its
reason incl. edit-and-return (tick moved, text restored) and caret-move (tick same); (6) own-mutation
bracket suppresses `observe_bytes`; (7) detach: callbacks return true after revoke; augroup
deleted; no stale scheduled closure acts (generation); (8) `assert_live` recheck fails on
unloaded-buffer (`is_valid` true, `is_loaded` false), window switch, mode change, tick/caret drift.
Plus ONE real-runtime headless case (guarded by `nvim` presence): pin a real scratch buffer,
move the cursor, assert revoke reason `caret_move`; unload, assert `replaced`.

## 5. Docs (Mode A) — `integrations/neovim/README.md` (S1 creates; S2 appends)
Eligibility (ordinary live writable buffers incl. the unsaved Pi external draft; refusals),
`send_context` opt-out (privacy: false ⇒ empty seed, pinned delivery unchanged), invalidation
(sticky; the event list; "moving the caret ends the session even if you move back"), and the
**Lua checkpoint contract** (fields + the `assert_live` recheck set S3 consumes).

# Research — byte-exact native Neovim edit with its own Undo (P1.M2.T2.S3 / PRD §4.8.1 C, D-Neovim)

The PRP (../PRP.md) references this note as its single source of truth. §2 is the decisive part:
the **live-verified Insert-mode behavior** that `architecture/editor_apis.md` explicitly left open
("not yet proof in Insert mode") is now proven on nvim v0.12.6, plus one **anti-footgun discovery**
(a silent UTF-8 corruption path) that the splice must defend against.

## 0. Inputs (contracts consumed; verified in-tree)

- **S1 (landed)** `integrations/neovim/lua/voice_typing/{protocol,transport,client,init}.lua` +
  `tests/{run.sh,run.lua,vectors.lua,fake_peer.py}`. Client surface used by S3 (client.lua):
  `Client:ack(seq) -> bool` (:184 — "callable ONLY after a verified native edit… never auto-ACKs,
  never resends"; false + NO wire write if the slot is gone), `on_offer` dispatch (:351, via
  `vim.schedule`, generation-guarded, dropped when `_delivery_disabled` :333), `lost()` (:177),
  `stop()`/`cancel()` (:164/:170), `ACK_DEADLINE_S` slot (:348).
- **S2 (parallel, Implementing)** `target.lua` (refusal taxonomy, `TargetCheckpoint`
  {buf,win,row,col(byte),tick,mode,send_context,session_id}, `capture_seed`, `pin_target`) +
  `guard.lua` (`TargetGuard`: `pin/live/checkpoint/revocation_reason/revoke/assert_live/
  run_own_mutation/detach`; the ONE own-mutation exemption; revoke order dead→clear→detach→
  `client:lost()` exactly once; generation-guarded scheduled closures). S2 defines
  `REVOCATION_REASONS` incl. S3's outcomes `not_insertable | caret_out_of_range | uncertain`.
  S2's `assert_live()` is the recheck set S3 calls in its single UI turn.
- **Shared vectors** `tests/fixtures/editor_v1.json`: 18 `kind:"pad"` cases (the padding oracle) —
  `voice_typing/editor_protocol.py:splice_padding` (:425-441), `OPEN_DELIMITERS="([{"`,
  `CLOSE_PUNCTUATION=")]},.!?;:"` (:207-208), `_is_ws` (:420: `str.isspace` ⇒ includes
  U+001C–U+001F). S1's `tests/vectors.lua` already loads this JSON for the wire vectors.
- **Pi precedent** `integrations/pi/src/splice.ts` (T1.S4): the exact contract to mirror —
  `SpliceOutcome = applied | zero_diff | refused | uncertain | revoked`; ORDER IS THE LAW:
  assertLive → plan/refuse → ONE native edit → read-back verify → re-pin ONCE → end own-mutation
  → render → `ack(seq)` LAST; never a second attempt, never compensation.
- **PRD §4.8.1 C**: "in one synchronous UI-thread operation, recheck the same live target,
  revision, mode, and caret; insert via native editing API only, verify the expected splice and new
  caret, and update the checkpoint before ACK. Only the adapter's own successful edit advances the
  checkpoint… If verification fails after a possible write, stop with uncertain delivery, never
  reapply or attempt destructive rollback." + "One ordinary Undo reverses that insertion alone."
  + "Never use `setEditorText`, synthetic paste/feedkeys for transcript delivery, or whole-buffer
  replacement." **§4.8.1 D-Neovim**: "use `nvim_buf_set_text` on that buffer with exact byte
  offsets, the native caret API and an undo boundary proven by tests."

## 1. ★ LIVE-VERIFIED on nvim v0.12.6 (this run) ★ — the Insert-mode Undo proof

Method: nvim over a **PTY** (isolated HOME/XDG dirs, own session, `killpg` teardown, GNU timeout),
**real typed keystrokes** into a genuine Insert session; splices fired from `vim.defer_fn` once the
buffer showed the typed text; dumps via `nvim_win_get_cursor`/`nvim_get_mode`/`nvim_buf_get_lines`.

```
B_AFTER_USER_TYPED_IN_INSERT  line='pre post USER '            caret=1,14  mode=i
C_AFTER_SPLICE1               line='pre post USER one '        caret=1,18  mode=i
D_AFTER_SPLICE2               line='pre post USER one two '    caret=1,22  mode=i
G_UNDO1  (after Esc, 'u')     line='pre post USER one '        caret=1,17  mode=n
H_UNDO2                       line='pre post USER '            caret=1,13  mode=n
I_UNDO3                       line=''                          caret=1,0   mode=n
```

**Conclusions (each pinned by a test in the PRP):**
1. A zero-width `nvim_buf_set_text(buf, r-1, c, r-1, c, {text})` at the live Insert caret, preceded
   by `vim.cmd("let &undolevels = &undolevels")`, followed by `nvim_win_set_cursor(0, {r, c + #text})`:
   lands **byte-exactly**, places the caret **after the insertion**, and **keeps Insert mode** (mode=i).
2. **One ordinary Undo reverses exactly ONE splice** (G removes only "two ", H only "one ") —
   independent native Undo per final, **not joined** to the user's typing. The third `u` (I)
   removes the user's whole typed block as ONE change — Nvim's own Insert-session grouping — proving
   the `undolevels` boundary cleanly separates our edits from the user's insert block.
3. No persistent option is changed: `let &undolevels = &undolevels` re-assigns the SAME value (the
   documented undo-block split; it only flushes the pending change). Verified `&undolevels` unchanged.
   (The item's "without changing persistent settings" is satisfied; `undolevels` is window-local in
   nvim ≥0.9 — scope the assignment to the current window with `let &l:undolevels = &l:undolevels`.)

### UTF-8 + changedtick + the ★ corruption footgun ★ (second probe, same harness)
```
B_TYPED                   line='日本語テキスト '                   caret=1,22  mode=i  tick=11
A_SPLICE_UTF8             pcall ok=true err=nil
A_AFTER_UTF8_SPLICE       line='日本語テキスト  — naïve 🫡 '      caret=1,39  mode=i  tick=12
C_NONBOUNDARY (col=1)     pcall ok=true err=nil      ← NO ERROR
C_AFTER_NONBOUNDARY       line='<U+FFFD>X<U+FFFD><U+FFFD>本語テキスト …'  caret=1,40  tick=13
```
4. **UTF-8 is byte-exact**: `#text` is the BYTE length (17) → caret 22 → 39 lands right after `🫡`.
   The payload may contain any valid UTF-8 (astral, combining, em dash); the caret math is bytes.
5. **The splice bumps `changedtick` by exactly 1** (11 → 12). ⇒ S2's guard WILL observe the splice
   as an edit; the splice MUST run inside `guard:run_own_mutation()` (S2 Critical #5) or the guard
   revokes itself on its own edit.
6. ★ **`nvim_buf_set_text` does NOT validate UTF-8 byte boundaries**: a non-boundary `start_col`
   returned success and **silently corrupted the buffer** (a 3-byte char replaced by 1 byte + 2
   orphan continuation bytes; nvim later renders U+FFFD). **There is no API error to catch.** The
   splice MUST verify, BEFORE mutation, that the caret byte col is on a code-point boundary of the
   live line (and that the live line's bytes at [col] are not a continuation byte `0x80–0xBF`); a
   mismatch ⇒ `refused(caret_out_of_range)` with ZERO API calls. (A caret from
   `nvim_win_get_cursor` is normally boundary-aligned, but a pinned checkpoint compared against a
   changed line, or a plugin-moved cursor, could violate it — fail closed.)

### Harness facts (what made the proof possible — reuse in the test)
- **Real keystrokes over the PTY are required** for an honest Insert session: `nvim_input("text")`
  after `startinsert` inside `defer_fn` was DROPPED (buffer stayed empty) and `nvim_get_mode()`
  reported `n`; `feedkeys(..., "xt")` in `--headless` lost keys (`"pre post"` → `"SER "`). Only
  bytes written to the PTY fd produced `mode=i` + the typed text.
- nvim emits a Device Attributes query (`\x1b[c`) at startup; the driver should answer it
  (`\x1b[?1;2c`) and any CPR (`\x1b[6n` → `\x1b[1;1R`) so nvim settles promptly.
- Arrow keys are NOT portable across terminals as raw bytes (`\x1b[D` was typed literally as
  digits/`[`). Don't rely on them in the driver; type a prefix and splice at the end-of-typing caret.
- The `-c` chain runs AFTER the file loads; `luafile X` must be its own `-c` (Lua `|` is not a
  command separator). `-u NONE -i NONE -n` + isolated `HOME`/`XDG_*` keep the user config untouched.
- `nvim --headless` CANNOT produce an Insert session by keystrokes (no real tty) — use it only for
  the mocked-API hermetic suite and pure functions; the real-runtime case needs the PTY driver.

## 2. The splice design (one synchronous UI turn; mirrors Pi T1.S4)

```lua
-- splice.lua (NEW)
SpliceOutcome = {kind="applied", seq=, caret={row=,col=}} | {kind="zero_diff", seq=}
              | {kind="refused", seq=, reason="not_insertable"|"caret_out_of_range"|"boundary"}
              | {kind="uncertain", seq=, reason=string} | {kind="revoked", seq=}

local function is_insertable_exactly(text)      -- refuse what cannot land exactly
  if text:find("[%z\1-\31\127-\159]") then return false end          -- C0/C1 controls (incl. \r \n \t)
  if text:find("\226\128\168") or text:find("\226\128\169") then return false end  -- U+2028/U+2029 (bytes)
  -- invalid UTF-8 / lone surrogates: nvim would mangle; validate with vim.fn.strdisplaywidth? NO —
  -- use a byte-scan: every lead byte must be followed by the right number of continuation bytes and
  -- decode to a scalar < 0xD800 or > 0xDFFF (ED A0..BF / EE 80..A0..BF patterns are surrogates).
  return utf8_valid(text)
end

splice_padding(before, text, after)  -- Lua code-point mirror of editor_protocol.splice_padding:
  -- whitespace = str.isspace semantics: "%s" in Lua is ASCII-only, so ALSO treat U+001C-001F and the
  -- Unicode White_Space set (NBSP U+00A0, U+1680, U+2000-200A, U+2028/2029, U+202F, U+205F, U+3000);
  -- iterate CODE POINTS (utf8.codes), never bytes; openers "([{" suppress left; closers ")]},.!?;:"
  -- suppress right; empty text ⇒ no pads. The 18 fixture vectors are the oracle.

function M.apply(guard, client, offer, deps)   -- deps = {buf_lines, set_text, get_cursor, set_cursor, warn}
  local cp, why = guard:assert_live()           -- S2's recheck set (tick/caret/mode/win/loaded)
  if not cp then return {kind="revoked", seq=offer.seq, reason=why} end   -- lost() already sent by S2
  if offer.text == "" then client:ack(offer.seq); return {kind="zero_diff", seq=offer.seq} end
  -- read the LIVE line in the same UI turn (not the pinned seed) for padding + boundary:
  local line = deps.get_lines(cp.buf, cp.row-1, cp.row)[1]               -- byte string
  if cp.col > #line or not on_codepoint_boundary(line, cp.col) then      -- ★ footgun #6 guard
    deps.warn("voice: caret is not on a character boundary"); guard:revoke("caret_out_of_range")
    return {kind="refused", seq=offer.seq, reason="boundary"} end
  if not is_insertable_exactly(offer.text) then
    deps.warn("voice: final contains characters that cannot be inserted exactly")
    guard:revoke("not_insertable"); return {kind="refused", seq=offer.seq, reason="not_insertable"} end
  local l, r = splice_padding(line:sub(1, cp.col), offer.text, line:sub(cp.col+1))
  local payload = l .. offer.text .. r
  local predicted = line:sub(1, cp.col) .. payload .. line:sub(cp.col+1)
  local ok_set = false
  guard:run_own_mutation(function()              -- the ONE exemption (S2)
    vim.cmd("let &l:undolevels = &l:undolevels") -- undo boundary BEFORE the edit (same value; no setting change)
    local ok, err = pcall(deps.set_text, cp.buf, cp.row-1, cp.col, cp.row-1, cp.col, { payload })
    ok_set = ok
    if ok then pcall(deps.set_cursor, 0, { cp.row, cp.col + #payload }) end
  end)
  -- READ-BACK is the only truth (text + caret + tick advanced by exactly our edit)
  local got = deps.get_lines(cp.buf, cp.row-1, cp.row)[1]
  local gr, gc = deps.get_cursor(0)
  local tick = deps.get_changedtick(cp.buf)
  local exact = ok_set and got == predicted and gr == cp.row and gc == cp.col + #payload
                and tick == cp.tick + 1
  if not exact then                               -- uncertainty REVOKES, never compensates
    deps.warn("voice: edit could not be verified — delivery stopped"); guard:revoke("uncertain")
    return {kind="uncertain", seq=offer.seq, reason="readback"} end
  local repin = guard:repin({row=cp.row, col=cp.col + #payload})   -- advance the checkpoint ONCE (S2 API)
  if not repin then deps.warn("voice: checkpoint lost"); guard:revoke("uncertain")
    return {kind="uncertain", seq=offer.seq, reason="re_pin_failed"} end
  if not client:ack(offer.seq) then deps.warn("voice: final could not be acknowledged")
    guard:revoke("client_lost"); return {kind="uncertain", seq=offer.seq, reason="ack"} end
  return {kind="applied", seq=offer.seq, caret={row=cp.row, col=cp.col + #payload}}
end
```
Order (verbatim, mirrors Pi): assert_live → zero-diff → boundary → insertable → padding/plan →
**inside run_own_mutation**: undolevels boundary → ONE `nvim_buf_set_text` → caret → **read-back
(text+caret+tick)** → re-pin ONCE → end bracket → `ack(seq)` LAST. ACK exactly once; never on
refused/uncertain/revoked. No retry, no undo, no compensating rewrite, no `nvim_buf_set_lines`
wholesale, no feedkeys/paste, no `:write`, no Pi temp file, no window/target switch.

**Re-pin API**: S2's PRP says "S3 re-pins ONCE after its own verified edit (tick advanced by own
edit)". Use whatever S2 shipped (`guard:repin(caret)` / `guard:pin()` again inside the bracket);
Task 0 verifies the exact name. The new checkpoint = same buf/win, caret after the insertion, the
NEW tick (read AFTER the edit), mode still "i".

**Where it runs**: `on_offer` already dispatches through `vim.schedule` (S1 :351) — the whole
`apply` body is synchronous inside that scheduled turn (no awaits; nvim API is synchronous), so
the compare-and-splice is ONE UI turn by construction.

## 3. Test matrix — `integrations/neovim/tests/splice_test.lua`

Hermetic (mocked `deps` + a hand-rolled guard/client recorder; NO nvim runtime for logic tests):
1-18. **All 18 `pad` fixture vectors** through `splice_padding` (load `tests/fixtures/editor_v1.json`
   via `vim.fn.json_decode` / `io.open` + the same path S1's `vectors.lua` uses).
19. Lua whitespace trap: `before` ending in `"\u001c"` ⇒ no left pad; `"\u00a0"` (NBSP) ⇒ no left
   pad; `"🫡"` ⇒ LEFT pad (astral neighbour is not whitespace); opener/closer suppression.
20. Code-point iteration: `before="日本"`, text `"x"`, after="" ⇒ left pad (byte iteration would
    read a continuation byte as the last char and crash/misjudge).
21. `is_insertable_exactly`: each of `"\r"`, `"\n"`, `"\t"`, `"\0"`, `"\x7f"`, `"\xc2\x85"`
    (U+0085), U+2028/2029, an overlong/lone-surrogate byte string ⇒ false; `"Zoë — naïve 🫡"` ⇒ true.
22. **Boundary guard**: caret col inside a multibyte run (mock line `"日"`, col 1) ⇒ `refused(boundary)`,
    ZERO `set_text` calls, `revoke("caret_out_of_range")` recorded.
23. **Applied path**: exact one `set_text` with `(buf, row-1, col, row-1, col, {payload})`; the caret
    call is `{row, col + #payload}` (BYTES); read-back equal ⇒ `applied`; `ack` called ONCE and LAST;
    the undolevels command recorded BEFORE `set_text` (order list).
24. **Undo boundary recorded**: the deps recorder asserts the `let &l:undolevels` command precedes
    every `set_text` (one boundary per final ⇒ one Undo per final — the real proof is the PTY case).
25. **Uncertainty**: `set_text` throws + read-back mismatch ⇒ `uncertain`, no ack, no second
    set_text, `revoke("uncertain")`; `set_text` throws but read-back EXACT ⇒ `applied` (read-back is
    the only truth — Pi parity); caret drift (mock `set_cursor` no-op) ⇒ `uncertain`; tick advanced
    by ≠1 (a plugin edited concurrently) ⇒ `uncertain`.
26. **Re-pin failure** ⇒ `uncertain(re_pin_failed)`, no ack.
27. **ack false** ⇒ ONE warn, `revoke("client_lost")`, ack called once, no second ack.
28. **Not live at offer** (guard `assert_live` ⇒ nil) ⇒ `revoked`, ZERO set_text, no ack.
29. **Empty text** ⇒ `zero_diff`, ack once, ZERO set_text, no re-pin.
30. **Not insertable** ⇒ `refused`, zero set_text, `revoke("not_insertable")`.
31. **Own-mutation bracket**: `set_text`/`set_cursor`/re-pin all occur between `run_own_mutation`
    begin/end (recorder order) — never outside.
32. **Two sequential offers** ⇒ two `set_text`, two acks, checkpoint advanced twice, caret cols
    accumulate by `#payload` each time (byte math across two finals).
33. **Real-runtime PTY case** (guarded on `nvim` presence; the §1 harness as a reusable driver
    `tests/pty_driver.py` or inline in `run.sh`): real typed Insert text → two splices via
    `apply` → Esc → `u` ×2 → assert exact lines (`…one ` then the pre-splice text) and that the
    third `u` removes the user block as one change. This is the T10c-grade proof of "one ordinary
    Undo reverses that insertion alone" in Insert mode. If `nvim` or a PTY is unavailable ⇒ skip
    with a printed `SKIP: real-runtime undo case (no nvim/tty)` — never a silent pass.

`tests/run.sh` (S1's; additive hook only if landed): add `splice_test.lua` to the file list.

## 4. Scope boundaries

DO: CREATE `lua/voice_typing/splice.lua` + `tests/splice_test.lua` (+ additive `run.sh`/`run.lua`
hook); APPEND README (Mode A) — edit semantics (byte-exact zero-width set_text), Undo (the
`undolevels` boundary; one Undo per final; proven in Insert over a PTY), recovery uncertainty
(revoked/refused/uncertain ⇒ stop, no retry, `voicectl recover <id>`), and the **splice
verification API** (`apply(guard, client, offer, deps)` + `SpliceOutcome` + the deps seam for tests).
HANDS OFF: S1's protocol/transport/client/init (read-only), S2's target/guard (read-only; consume),
`voice_typing/*`, `integrations/pi/*`, `tests/fixtures/editor_v1.json`, config. No wire messages.
S4 (actions) and P1.M2.T3.S3 (Neovim Insert qualification) consume `apply` as-is.

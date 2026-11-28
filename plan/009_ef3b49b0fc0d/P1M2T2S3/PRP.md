# PRP — P1.M2.T2.S3: Use a byte-exact native Neovim edit with its own Undo

**Plan:** `plan/009_ef3b49b0fc0d` · **Parent:** P1.M2.T2 (Ship the Neovim adapter) · **PRD:** §4.8.1 C (edit semantics), D-Neovim (adapter boundary) · **Consumes:** S1 (client/transport, landed), S2 (target pin + guard, parallel) · **Hands off to:** S4 (actions), P1.M2.T3.S3 (Insert qualification), T10c.

## Goal

**Feature Goal**: Implement the Neovim adapter's **verified splice** behind `on_offer`: in **ONE synchronous UI turn** re-check the pinned checkpoint (S2's `assert_live`), validate the live caret is on a UTF-8 code-point boundary and the payload is insertable exactly (refuse BEFORE any mutation), compute §C padding from the live line's adjacent code points (shared vectors), then — inside S2's own-mutation bracket — split the undo block (`let &l:undolevels = &l:undolevels`, same value, no setting change) and make **exactly one zero-width `nvim_buf_set_text`** at the pinned byte offsets, place the caret after the insertion by byte math, **verify by read-back** (exact line text + caret + `changedtick` advanced by exactly 1), advance the checkpoint **once**, and only then **`ack(seq)`** — once, last. Any mismatch/exception/re-pin failure/ack refusal **revokes**: no second attempt, no undo, no compensating rewrite, no buffer rewrite, no feedkeys/paste, no Pi temp file, no target switch. **The Undo law is proven live in a real Insert session over a PTY**: one ordinary `u` reverses exactly one final, never joined to the user's typing.

> **LIVE-VERIFIED this run (nvim v0.12.6, research §1)** — resolving the `editor_apis.md` open item ("not yet proof in Insert mode"): with prior user-typed text in Insert, two splices land byte-exactly with the caret placed after each (`1,18`, `1,22`) **and Insert preserved**; `u` ×2 removes exactly `"two "` then `"one "`; the third `u` removes the user's block as one change (clean separation). **Plus an anti-footgun discovery**: `nvim_buf_set_text` at a non-boundary byte column returns success and **silently corrupts the buffer** — there is no API error to catch, so the splice MUST validate the boundary itself before mutating (research §1 item 6).

**Deliverable** (new files under `integrations/neovim/`; additive test hook; README append; no daemon/Pi/config edits):
1. `lua/voice_typing/splice.lua` — `SpliceOutcome`, `utf8_valid`, `on_codepoint_boundary`, `is_insertable_exactly`, `splice_padding` (code-point mirror of the Python oracle), `apply(guard, client, offer, deps)`.
2. `tests/splice_test.lua` — ~33 hermetic cases over mocked `deps` + a recorder guard/client, including all 18 shared pad vectors, the boundary footgun, the failure matrix, and ONE guarded real-runtime PTY case (typed Insert text → two splices → Undo ×3) that skips loudly when no nvim/PTY.
3. `integrations/neovim/README.md` — append (Mode A): the edit, Undo, recovery uncertainty, and the **splice verification API**.

**Success Definition**:
- (a) An applied offer = exactly ONE `nvim_buf_set_text(buf, row-1, col, row-1, col, {payload})` preceded by the undo boundary, caret set to `{row, col + #payload}` (BYTES), read-back of the line text + caret + tick == prediction, checkpoint advanced once, `ack(seq)` exactly once and last.
- (b) Refusals BEFORE mutation with ZERO `set_text` calls: non-boundary caret col (the corruption footgun), non-insertable payload (C0/C1 controls, U+2028/9, invalid UTF-8/lone surrogates); empty text ⇒ zero edits + ack (`zero_diff`); not-live ⇒ `revoked`, no ack.
- (c) Uncertainty revokes: thrown `set_text` with mismatching read-back, caret drift, tick ≠ +1, re-pin failure, `ack()` false ⇒ ONE concise warning, `revoke(...)`, no retry/undo/compensation, ack at most once. (Thrown `set_text` with an EXACT read-back ⇒ `applied` — read-back is the only truth.)
- (d) `splice_padding` matches ALL 18 `kind:"pad"` vectors in `tests/fixtures/editor_v1.json` + the Lua traps (U+001C, NBSP, astral neighbour, CJK code-point iteration).
- (e) The real-runtime case proves in a genuine Insert session: two splices → `u` restores `…one ` → `u` restores the pre-splice text → `u` removes the user block once.
- (f) `timeout 120 integrations/neovim/tests/run.sh` → exit 0 (S1's vectors still pass; S2's suite unaffected); `git status --short` shows ONLY new files under `integrations/neovim/` (+ additive run.sh/run.lua hook + README append).

## User Persona

**Target User**: the Neovim operator dictating into an ordinary (or Pi external-draft) buffer via S4's opt-in actions — words appear at the caret with correct spacing as **one undo step each**, and anything unexpected stops delivery before text can land wrong. Secondary: S4 (calls `apply`), P1.M2.T3.S3 (re-runs the PTY proof as T10c), maintainers (README records the Undo + uncertainty contract).

**Use Case**: Start in Insert at a mid-draft caret → a final arrives → one byte-exact native edit, verified, acknowledged → the user presses `u` once to remove just that final; their own typing remains a separate undo step.

**Pain Points Addressed**: un-undoable or undo-joined dictation; sentence-level rewrites via `nvim_buf_set_lines`; caret jumps; ACKs claiming delivery the editor never performed; the silent UTF-8 corruption path.

## Why

- **Architecture mandate** (editor_apis.md § Neovim): "one compare-and-splice UI turn… zero-width `nvim_buf_set_text()` followed by exact cursor placement and read-back… Never use display column or unicode-character count as the byte offset… Undo transactions are a separate proof… show real insert session with prior typed changes… don't join user edits, modify persistent options, force modes or write files." This task delivers both the primitive and that separate proof.
- **PRD §4.8.1 C** is normative: "in one synchronous UI-thread operation, recheck… insert via native editing API only, verify the expected splice and new caret, and update the checkpoint before ACK… If verification fails after a possible write, stop with uncertain delivery, never reapply or attempt destructive rollback… One ordinary Undo reverses that insertion alone."
- **S2 made the bracket and `ack` the load-bearing seams**: the splice MUST run inside `run_own_mutation` (the splice bumps `changedtick` — verified +1), and `ack` is the verified-edit hook (S1: "never auto-ACKs, never resends").
- **The corruption footgun is real and undefended by the API** — without the boundary check, a stale/plugin-moved caret silently mangles a multibyte line. Fail closed is the only safe behavior.
- **Cross-adapter parity**: Pi's `splice.ts` contract (outcomes, ordering law, failure matrix) is mirrored 1:1 so T10 qualification and docs share one vocabulary.

## What

A new `splice.lua` with the pure helpers + the `apply` operation, a hermetic test file with the real-runtime PTY case, and a README append. `apply` runs entirely inside S1's scheduled `on_offer` turn (synchronous nvim API calls, no awaits), so compare-and-splice is one UI turn by construction.

### Success Criteria

- [ ] `splice.lua` exports the contract above with docstrings (undo, uncertainty, no replay, the boundary law).
- [ ] All 18 pad vectors pass; Lua whitespace/code-point traps pinned; insertability classes pinned.
- [ ] Boundary guard: non-boundary caret ⇒ `refused(boundary)`, zero `set_text`, `revoke("caret_out_of_range")`.
- [ ] Applied path order pinned by a recorder: `undolevels` boundary → `set_text` → `set_cursor` → read-back → re-pin → ack (inside `run_own_mutation`; ack last, once).
- [ ] Failure matrix green (thrown+mismatch, thrown+exact, caret drift, tick≠+1, re-pin fail, ack false, not-live, empty, not-insertable).
- [ ] Real-runtime PTY case green (or loud SKIP): two splices, Undo ×3 as specified; Insert preserved.
- [ ] README append present (Mode A); `run.sh` exit 0; only `integrations/neovim/**` changed.

## All Needed Context

### Context Completeness Check

_Pass._ A developer new to the repo gets: S1's client surface by line (`ack` :184, `on_offer` :351, `lost` :177), S2's guard/checkpoint contract and the `run_own_mutation` law (with a Task-0 seam check since S2 lands in parallel), the Pi `splice.ts` contract to mirror, the padding oracle location + Lua trap list, the **live-verified Insert-mode Undo proof with exact numbers**, the **UTF-8 corruption footgun** and the boundary guard it mandates, the tick +1 fact, the PTY harness recipe that works (and the three that DON'T: `nvim_input`, headless `feedkeys`, raw arrow bytes), the full `apply` skeleton, and the enumerated ~33-case test matrix.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/P1M2T2S3/research/neovim_splice_undo.md
  why: "§0 the contracts (S1 client lines; S2 guard/checkpoint; the 18-vector oracle; Pi splice.ts; PRD C/D).
        §1 ★ LIVE-VERIFIED nvim v0.12.6: the Insert-mode Undo proof (B/C/D/G/H/I rows), UTF-8 byte-exact
        caret, tick+1, and the ★ silent-corruption footgun at non-boundary cols; the harness facts (real
        PTY keystrokes required; answer DA/CPR; no raw arrow bytes; -c ordering). §2 the full apply()
        skeleton + ordering law. §3 the ~33-case test matrix. §4 scope."
  critical: "§1 items 1-6 are load-bearing (each is a bug an unverified implementation would ship); §2 is
             the verbatim design."
- docfile: plan/009_ef3b49b0fc0d/P1M2T2S2/PRP.md
  why: "S2's contract consumed: TargetGuard {pin, live, checkpoint, revoke, assert_live, run_own_mutation,
        detach}, TargetCheckpoint {buf,win,row,col(byte),tick,mode,...}, REVOCATION_REASONS incl.
        not_insertable|caret_out_of_range|uncertain, 'S3 re-pins ONCE after its own verified edit', and its
        Critical #5 (own edits fire on_bytes ⇒ the splice MUST run inside run_own_mutation)."
  critical: "S2 is Implementing in parallel — Task 0 verifies the shipped method names (repin vs pin-again)
             before writing apply(); never re-implement a guard."
- docfile: plan/009_ef3b49b0fc0d/P1M2T2S1/PRP.md
  why: "The transport/client contract: on_offer dispatch via vim.schedule (generation-guarded), ack(seq)
        verified-edit-only, the nvim -c heredoc gotcha (luafile), tests/run.sh ownership."
  critical: "Read-only on S1's modules; additive run.sh hook only."
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S4/PRP.md     # Pi precedent
  why: "The contract to mirror 1:1: SpliceOutcome union, ORDER IS THE LAW, read-back-is-the-only-truth,
        failure matrix (thrown+exact ⇒ applied; ack false ⇒ warn+revoke), README Mode A content."
  critical: "Parity keeps S4's UI and the T10 docs shared across editors."
- docfile: plan/009_ef3b49b0fc0d/architecture/editor_apis.md   # § Neovim
  why: "The mandate: byte columns, zero-width set_text, one compare-and-splice turn, read-back, undo
        boundary 'proven by tests' in a real insert session, no persistent option changes, no files."
  critical: "Its `undolevels` technique was 'not Insert-mode acceptance' — research §1 IS that acceptance."
- file: voice_typing/editor_protocol.py            # READ-ONLY oracle
  why: "splice_padding (:425-441), OPEN_DELIMITERS/CLOSE_PUNCTUATION (:207-208), _is_ws (:420, str.isspace)."
- file: tests/fixtures/editor_v1.json              # READ-ONLY shared vectors (18 pad cases)
  why: "The padding oracle; S1's tests/vectors.lua shows the load path from integrations/neovim/tests/."
- file: integrations/neovim/lua/voice_typing/client.lua   # S1 — READ
  why: "ack(seq) :184 (false ⇒ no wire write), on_offer :351, _delivery_disabled :333, lost() :177."
- url: https://neovim.io/doc/user/api.html#nvim_buf_set_text()
  why: "Zero-based line/byte col semantics; Strict mode indexing; NOTE: does NOT validate UTF-8 boundaries
        (verified live — research §1 item 6)."
  critical: "The API returning without error is NOT proof the offset was on a code-point boundary."
- url: https://neovim.io/doc/user/undo.html#undo-blocks
  why: "`let &undolevels = &undolevels` splits undo blocks — the documented boundary; same-value assignment
        changes no persistent option (verified)."
  critical: "Scope it window-local (`&l:`); issue it BEFORE the edit, inside the own-mutation bracket."
- url: https://neovim.io/doc/user/lua.html#vim.schedule()
  why: "on_offer already arrives via vim.schedule (S1) — apply() is synchronous inside that turn."
```

### Current Codebase tree (relevant slice)

```bash
integrations/neovim/
├── lua/voice_typing/
│   ├── protocol.lua transport.lua client.lua init.lua   # S1 (landed) — READ-ONLY
│   ├── target.lua guard.lua                             # S2 (parallel) — READ-ONLY; consume
│   └── splice.lua                                       # CREATE (S3)
├── tests/
│   ├── run.sh run.lua vectors.lua *_test.lua            # S1 — additive hook only
│   └── splice_test.lua                                  # CREATE (S3) — hermetic + guarded PTY case
└── README.md                                            # S1 creates; S3 APPENDS the splice section
# voice_typing/*, integrations/pi/*, tests/fixtures/editor_v1.json — UNTOUCHED.
```

### Desired Codebase tree with files to be added and responsibility of file

```bash
integrations/neovim/lua/voice_typing/splice.lua   # the verified native edit + Undo boundary + verification API
integrations/neovim/tests/splice_test.lua          # the contract matrix + the real-runtime Insert/Undo proof
integrations/neovim/README.md (+ section)          # edit / Undo / recovery uncertainty / verification API
integrations/neovim/tests/run.sh|run.lua (+hook)   # add splice_test.lua to the list (if S1 landed)
```

### Known Gotchas of our codebase & Library Quirks

```lua
-- CRITICAL #1 — ORDER IS THE LAW: assert_live → zero_diff → boundary → insertable → plan → [run_own_mutation:
--   undolevels boundary → ONE nvim_buf_set_text → set_cursor] → read-back (text+caret+tick==+1) → re-pin ONCE
--   → ack(seq) LAST and exactly once. Never ack on refused/uncertain/revoked.
-- CRITICAL #2 — ★ nvim_buf_set_text DOES NOT VALIDATE UTF-8 BOUNDARIES (live-verified): a start_col inside a
--   multibyte char returns OK and CORRUPTS the line (no error). BEFORE any mutation, check the live line's byte
--   at the caret col is not a continuation byte (0x80-0xBF) and col <= #line; else refused(boundary), zero calls.
-- CRITICAL #3 — BYTE MATH EVERYWHERE: cursor is {1-based row, 0-based BYTE col}; caret after = col + #payload
--   (# = bytes; verified: " — naïve 🫡 " = 17 bytes → 22→39). Never utf8.len/char counts for the caret.
-- CRITICAL #4 — THE SPLICE BUMPS changedtick BY EXACTLY 1 (verified). (a) It MUST run inside
--   guard:run_own_mutation() or S2's guard revokes on its own edit; (b) read-back must require tick == cp.tick+1
--   — anything else means a concurrent edit ⇒ uncertain.
-- CRITICAL #5 — UNDO BOUNDARY = `let &l:undolevels = &l:undolevels` (same value; window-local; NO persistent
--   setting change) issued BEFORE the set_text, once per final ⇒ one ordinary `u` per final (verified in a real
--   Insert session; the user's own typed block stays a SEPARATE single undo step).
-- CRITICAL #6 — NEVER A SECOND ATTEMPT: on any uncertainty no retry, no undo, no compensating rewrite, no
--   nvim_buf_set_lines wholesale, no feedkeys/paste, no :write, no Pi temp-file access, no window/target switch.
--   Text stays as-is; recovery is the daemon's (`voicectl recover <id>`).
-- CRITICAL #7 — READ-BACK IS THE ONLY TRUTH: a thrown set_text whose read-back EXACTLY matches ⇒ applied;
--   a successful call whose read-back differs ⇒ uncertain. Compare bytes exactly (no NFC/case folding).
-- CRITICAL #8 — REFUSE BEFORE MUTATION: C0/C1 controls (\r \n \t \0 \x7f, U+0080-009F), U+2028/U+2029, invalid
--   UTF-8 / lone surrogates can never land exactly ⇒ refused, zero set_text, revoke("not_insertable").
-- CRITICAL #9 — PADDING MIRRORS PYTHON: whitespace = str.isspace ⇒ Lua "%s" is ASCII-only, so ALSO treat
--   U+001C-001F + Unicode White_Space (NBSP U+00A0, U+1680, U+2000-200A, U+2028/9, U+202F, U+205F, U+3000).
--   Iterate CODE POINTS (utf8.codes) — never bytes (a byte scan reads continuation bytes as the "last char").
--   Openers "([{" suppress left; closers ")]},.!?;:" suppress right; empty text ⇒ no pads. Fixture = oracle.
-- CRITICAL #10 — REAL-RUNTIME PROOF NEEDS A PTY WITH REAL KEYSTROKES: nvim_input after startinsert (dropped,
--   mode stayed n) and headless feedkeys "xt" (lost keys) do NOT produce an honest Insert session. Write bytes
--   to the pty fd; answer nvim's DA query (\x1b[c → \x1b[?1;2c) and CPR (\x1b[6n → \x1b[1;1R); do NOT send raw
--   arrow-key bytes (typed literally). Isolated HOME/XDG_*, own session, killpg teardown, GNU timeout.
-- CRITICAL #11 — S2 IS PARALLEL: Task 0 verifies the shipped guard API (assert_live return shape; the re-pin
--   method name; run_own_mutation signature). Absent ⇒ STOP and report (never re-implement a guard).
-- CRITICAL #12 — AGENTS.md: every nvim/pytest/python run under GNU `timeout` + a larger bash-tool timeout;
--   bounded temp files with trap cleanup (tmpfs = RAM); never run nvim untimed or via `-c` heredocs (luafile).
```

## Implementation Blueprint

### Data models and structure

```lua
-- splice.lua
SpliceOutcome = {kind="applied", seq=n, caret={row=r, col=c}}
             | {kind="zero_diff", seq=n}
             | {kind="refused", seq=n, reason="not_insertable"|"boundary"}
             | {kind="uncertain", seq=n, reason="readback"|"caret"|"tick"|"re_pin_failed"|"ack"}
             | {kind="revoked", seq=n, reason=string}
SpliceDeps    = { get_lines(buf, s, e), set_text(buf, sr, sc, er, ec, lines), get_cursor(win),
                  set_cursor(win, {r,c}), get_changedtick(buf), cmd(str), warn(msg) }   -- injectable; default = vim.api/vim
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: VERIFY SEAMS. integrations/neovim/lua/voice_typing/guard.lua exports TargetGuard with
  assert_live() -> cp|nil,reason; run_own_mutation(fn); a re-pin entry (repin(caret) or pin() again); revoke(reason).
  client.lua has ack(seq) -> boolean. Absent/incomplete ⇒ S2 not landed: STOP and report.

Task 1: CREATE lua/voice_typing/splice.lua (pure helpers first)
  - utf8_valid(s) (byte scan: lead/continuation counts; reject overlong, >U+10FFFF, surrogates U+D800-DFFF);
    on_codepoint_boundary(line_bytes, col) (col<=#line and col==0 or byte(line,col) not in 0x80-0xBF and
    byte(line,col+1) not a continuation — i.e. the cut lands between characters);
    is_insertable_exactly(text); splice_padding(before, text, after) per Critical #9 (fixture = oracle).
Task 2: CREATE tests/splice_test.lua (RED): the ~33-case matrix (research §3) over a recorder-based
  fake deps + fake guard/client; the real-runtime PTY case guarded (loud SKIP without nvim/pty).
  RUN: timeout 120 integrations/neovim/tests/run.sh  (or luafile the test directly if run.sh lacks the hook)
Task 3: IMPLEMENT apply(guard, client, offer, deps) per research §2 verbatim (GREEN). Docstrings on every
  export: Undo (one boundary per final; proven in Insert), uncertainty (revokes; no replay), the boundary law.
Task 4: ADDITIVE hook: add tests/splice_test.lua to run.sh/run.lua's file list (only if S1's runner
  enumerates files; else document the direct luafile command in README).
Task 5: APPEND integrations/neovim/README.md (Mode A): "## Splice verification — one byte-exact, undoable
  final (P1.M2.T2.S3)": the edit (zero-width set_text at byte offsets; caret after; read-back), Undo
  (the &l:undolevels boundary; one u per final; Insert preserved; proven over a PTY, T10c re-proves),
  recovery uncertainty (refused/uncertain/revoked ⇒ stop; no retry; `voicectl recover <id>`), the
  verification API (apply signature, SpliceOutcome, the deps seam, the boundary footgun).
Task 6: VALIDATE (below) + scope guard.
```

### Implementation Patterns & Key Details

```lua
-- (1) The boundary guard (Critical #2) — BEFORE any mutation, on the LIVE line:
local function on_codepoint_boundary(line, col)
  if col < 0 or col > #line then return false end
  if col == 0 or col == #line then return true end
  local b = line:byte(col)          -- the byte BEFORE the cut must not be a continuation-only lead gap…
  local n = line:byte(col + 1)      -- …and the byte AFTER must start a character
  return (b & 0xC0) ~= 0x80 and (n & 0xC0) ~= 0x80
end
-- (2) The undo boundary + edit, INSIDE the bracket (Criticals #4/#5):
guard:run_own_mutation(function()
  deps.cmd("let &l:undolevels = &l:undolevels")                    -- same value; flushes the pending change
  local ok = pcall(deps.set_text, cp.buf, cp.row-1, cp.col, cp.row-1, cp.col, { payload })
  if ok then pcall(deps.set_cursor, 0, { cp.row, cp.col + #payload }) end   -- BYTES (Critical #3)
  set_ok = ok
end)
-- (3) Read-back decides (Critical #7): text + caret + tick == cp.tick + 1 (Critical #4):
local exact = set_ok and got_line == predicted and gr == cp.row and gc == cp.col + #payload and tick == cp.tick + 1
-- (4) Then re-pin ONCE (S2 API), THEN ack LAST: if not client:ack(offer.seq) → warn + revoke("client_lost").
-- (5) Lua whitespace for padding (Critical #9): %s OR bytes "\28"-\31" OR the White_Space set, by utf8.codes.
```

### Integration Points

```yaml
CONSUMES:
  - S1 client.lua: "on_offer({seq,text}) via vim.schedule (:351); ack(seq)->bool (:184); lost() via guard"
  - S2 guard.lua: "assert_live(); run_own_mutation(fn); re-pin once; revoke(reason) — the single liveness owner"
  - tests/fixtures/editor_v1.json: "18 pad vectors (oracle)"
FEEDS:
  - S4 (actions): "<Plug>/Lua actions call the same pin+apply path; UI shows warn() messages"
  - P1.M2.T3.S3 (T10c): "re-runs the PTY Insert/Undo proof against the real plugin load"
HANDS-OFF: S1 modules, S2 modules, voice_typing/*, integrations/pi/*, fixtures, config, Pi temp files.
```

## Validation Loop

> Hermetic (mocked deps) for logic; ONE guarded PTY case for the real-runtime proof. Every command timed.

### Level 1: Syntax & Style

```bash
cd /home/dustin/projects/voice-typing
timeout 20 nvim --headless -u NONE -i NONE -n -c 'lua assert(loadfile("integrations/neovim/lua/voice_typing/splice.lua")); print("loadfile OK")' -c 'qa!'
grep -nE "nvim_buf_set_lines|feedkeys|writefile|:w\b|io\.open.*pi" integrations/neovim/lua/voice_typing/splice.lua   # no matches
```

### Level 2: Unit Tests (THE gate)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 integrations/neovim/tests/run.sh                       # exit 0 (S1 vectors + S2 suite + S3's)
# or directly if the runner has no hook yet:
timeout 60 nvim --headless -u NONE -i NONE -n -c 'set rtp+=integrations/neovim' -c 'luafile integrations/neovim/tests/splice_test.lua' -c 'qa!'
# Expected: all S3 cases pass; the PTY case prints PASS or an explicit SKIP line (never silent).
```

### Level 3: Real-runtime Insert/Undo proof (the PTY case, standalone re-run)

```bash
cd /home/dustin/projects/voice-typing
# The exact shape that WORKED in research (real keystrokes; splices via defer_fn; Undo via real 'u'):
#   nvim -u NONE -i NONE -n -c "luafile <probe>" -c startinsert probe.txt   over pty.fork(), isolated HOME,
#   answer \x1b[c and \x1b[6n; type "pre post USER "; expect splices "one "/"two " at caret 14→18→22 (mode=i);
#   Esc; u→"…one "; u→"pre post USER "; u→"".
timeout 60 .venv/bin/python integrations/neovim/tests/pty_undo_probe.py   # if the case ships a driver; else it's inline in the test
```

### Level 4: Scope guard

```bash
cd /home/dustin/projects/voice-typing && git status --short
# Expected: ONLY integrations/neovim/** (splice.lua, splice_test.lua new; README append; run.sh/run.lua hook).
# No voice_typing/, no integrations/pi/, no tests/fixtures/, no config, no PRD/tasks/snapshot.
```

## Final Validation Checklist

### Technical Validation
- [ ] `loadfile` OK; `run.sh` exit 0 (or the direct luafile run green); no forbidden calls in splice.lua.
- [ ] All 18 pad vectors + Lua traps green; boundary/insertability classes pinned.
- [ ] Real-runtime PTY case PASS (or explicit SKIP with reason recorded).

### Feature Validation
- [ ] Applied = one `set_text`, undo boundary first, caret `col + #payload`, read-back (text+caret+tick+1), re-pin once, ack last/once.
- [ ] Refusals before mutation (boundary, not-insertable) with zero `set_text`; empty ⇒ zero_diff+ack; not-live ⇒ revoked, no ack.
- [ ] Uncertainty matrix: no retry/undo/compensation; exactly one warning; ack at most once.
- [ ] Everything inside S2's `run_own_mutation` bracket (recorder order pinned).

### Code Quality Validation
- [ ] Mirrors Pi `splice.ts` contract (outcomes, ordering, failure matrix) — cross-adapter parity.
- [ ] Docstrings on every export (Undo, uncertainty, no replay, boundary law); S1/S2 untouched.

### Documentation & Deployment
- [ ] README append: edit / Undo / recovery uncertainty / verification API (Mode A), honest that the
      PTY proof is mechanism evidence and T10c (P1.M2.T3.S3) is the qualification.
- [ ] No persistent option change (`&l:undolevels` same value), no files written, no temp-file access.

---

## Anti-Patterns to Avoid

- ❌ Don't call `nvim_buf_set_text` without the boundary check — the API corrupts silently at non-boundary byte cols (Critical #2).
- ❌ Don't compute the caret with `utf8.len`/char counts, or read display columns — bytes only (Critical #3).
- ❌ Don't run the edit outside `run_own_mutation`, or accept a read-back where tick ≠ +1 (Critical #4).
- ❌ Don't skip the `&l:undolevels` boundary (undo joins the user's typing) or change any persistent option (Critical #5).
- ❌ Don't retry, undo, rewrite, `nvim_buf_set_lines`, feedkeys, paste, `:write`, or touch Pi's temp file on uncertainty (Critical #6).
- ❌ Don't ack before read-back, ack twice, or ack on refused/uncertain/revoked (Criticals #1/#7).
- ❌ Don't use Lua `%s` alone or iterate bytes for padding — the fixture is the oracle (Critical #9).
- ❌ Don't build the real-runtime case on `nvim_input`/headless `feedkeys` or raw arrow bytes — real PTY keystrokes only (Critical #10).
- ❌ Don't re-implement S2's guard or edit S1/S2 modules, fixtures, `voice_typing/*`, `integrations/pi/*`, or config (Critical #11).
- ❌ Don't run nvim/python untimed or via `-c` heredocs (Critical #12 / AGENTS.md).

---

## Confidence Score

**9/10** — one-pass success likelihood. The central unknown (does the `undolevels` boundary give one independent Undo per final in a *real* Insert session with prior typed text?) is **resolved by live measurement** with exact caret/line/mode numbers, alongside byte-exact UTF-8 behavior and the tick+1 fact; the silent-corruption footgun and its guard are discovered and specified; the contract mirrors a shipped sibling (Pi `splice.ts`) 1:1; the padding oracle and the PTY harness recipe (including the three approaches that fail) are pinned. The −1 is S2's parallel landing (Task 0's seam check and the "pick what S2 shipped" note cover the method-name risk) plus LuaJIT idiom drift in the mock recorder.

# PRP — P1.M1.T4.S1: Use daemon-authoritative recovery in Neovim warnings

## Goal

**Feature Goal**: Make the Neovim actions controller (`integrations/neovim/lua/voice_typing/actions.lua`)
warn from the **daemon's authoritative `ended{reason, recoverable}` frame** instead of its local
`rec.offers_seen` bookkeeping. Today `finish()` gates EVERY recovery hint on `rec.offers_seen > 0`
(:46-56, :135-139) — wrong after two sibling fixes land: **P1.M1.T2.S2** makes a target loss drain the
in-flight final straight into recovery, so the daemon ends `target_lost, recoverable:true` while the
editor saw **zero offers** (the final was never offered — it went to recovery), and the controller
silently swallows the hint; **P1.M1.T3.S1** makes every `shutdown` end `recoverable:false`, so a quit
prints nothing at all. The fix (bugfix h2.2 BUG-002 adapter side + h2.3 BUG-003, architecture
`native_lifecycle.md:19`): on `ended`, (1) `shutdown` → a **separate shutdown notice** — no recovery
command, no claim the words were definitely unapplied; (2) `target_lost` → **always warn** ("draft or
caret changed. Start again here."), appending the ID-keyed `voicectl recover <id>` command when
`recoverable` is true **even with zero offers**; (3) any other `recoverable:true` → the hint regardless
of offers; (4) `recoverable:false` non-loss → no warning (unchanged). The **transport-local `on_loss`
path stays byte-identical** (offer-conditional hint; uncertainty, never a retention claim). Public
callback shapes (`on_end(reason, recoverable)`, `on_loss(reason)`, `on_error(code)`, statusline
fan-out), guard `detach`-never-revoke release, exactly-once termination, and no-auto-recover are
**unchanged** — P1.M3.T1.S2 (the PTY journey) depends on them.

**Deliverable** (3 files edited, no new files):
1. `integrations/neovim/lua/voice_typing/actions.lua` — 3 new message constants (`LOSS_NOTICE`,
   `LOSS_RECOVER_NOTICE`, `SHUTDOWN_NOTICE`) + the `ended` branch of `finish()` rewritten (verbatim
   below). The `loss` and `error` branches, `release()`, `fire()`, and every callback stay byte-identical.
2. `integrations/neovim/tests/actions_test.lua` — 5 NEW additive cases under a
   `-- 12. daemon-authoritative end warnings (P1.M1.T4.S1)` banner (zero-offer recoverable loss;
   zero-offer non-recoverable loss still warns; shutdown notice incl. exactly-once on a duplicate
   terminal frame; shutdown wins over a stale `recoverable:true`; transport loss with zero offers
   stays silent + distinct). Existing cases 8/9/10 unchanged (they remain the regression pins).
3. `integrations/neovim/README.md` — [Mode A] rewrite the :203-204 wiring sentence ("a `voicectl
   recover <id>` hint only when an offer was seen" — now false), one sentence in the :253-260
   "Recovery uncertainty" paragraph, and a short "Authoritative end & shutdown warnings" subsection.

**Success Definition**:
- (a) `ended{target_lost, true}` with `offers_seen == 0` → exactly ONE warning containing BOTH
  "Start again here" AND "voicectl recover <this session's id>"; `on_end("target_lost", true)` once.
- (b) `ended{target_lost, false}` (any offers) → exactly ONE warning with "Start again here" and NO
  "voicectl recover"; `on_end("target_lost", false)` once. Target loss is never silent.
- (c) `ended{shutdown, false}` → exactly ONE shutdown warning: mentions the shutdown, contains NO
  "voicectl recover", says recovery is unavailable, and contains no "definitely" unapplied claim;
  `on_end("shutdown", false)` once. A duplicate terminal frame → no second warning/callback.
- (d) `ended{shutdown, true}` (defensive, pre-T3.S1 daemon) → the shutdown notice, NO command.
- (e) `ended{X, true}` with offers seen (existing case 10 second half) → the hint (unchanged);
  `ended{stopped, false}` → 0 warnings (existing case 8, unchanged).
- (f) Transport `on_loss` with zero offers → 0 warnings, `on_loss` fired, `on_end` NOT fired
  (unchanged, pinned); with offers → the conditional hint (unchanged).
- (g) `timeout 60 nvim --headless -u NONE -i NONE -n -S tests/actions_test.lua` → `actions_test:
  ALL GREEN`; `loadfile` syntax OK; the full `integrations/neovim/tests/run.sh` gate green.
- (h) `git diff --name-only` == `{actions.lua, tests/actions_test.lua, README.md}` under
  `integrations/neovim/`.

> **VERIFIED (this PRP's research, read this round):** `finish()`'s two `offers_seen` gates are at
> actions.lua :135-139 (`ended`) and :141-143 (`loss`); `FakeClient:id()` returns a fixed UUID so the
> id-carrying assert is exact; `build()` captures `warn(msg)` into `s.warnings` and user callbacks
> into `user.ends/losses`; `emit("ended", reason, recoverable)` is the scheduled dispatch. T3.S1's
> contract: shutdown → `(False, NATIVE_HINT_NONE)` for every snapshot; T2.S2's: `ended(target_lost,
> recoverable:true)` after a zero-offer drain. The implementer transcribes proven code + tests.

## User Persona

**Target User**: the Neovim user dictating into a buffer (Insert mode) through the shipped adapter —
and the P1.M3.T1.S2 PTY journey that drives this controller against the production daemon.
**Use Case / Journey**: the user moves the caret mid-utterance → the guard revokes → `lost` → the
daemon (post-T2.S2) drains the words still being spoken into recovery and ends
`target_lost, recoverable:true`. Today: NOTHING appears — the words are held by the daemon and the
user never learns `voicectl recover <id>` exists. After: one notice "dictation stopped — draft or
caret changed. Start again here. Unconfirmed text: `voicectl recover <id>`". Or: the daemon is
stopped mid-session → today nothing (post-T3.S1) → after: "dictation stopped — the voice-typing
daemon shut down. Start the daemon and start dictation again. Unconfirmed text is not recoverable;
it may or may not have been typed."
**Pain Points Addressed**: silent loss of recoverable text (BUG-002's user-visible half); a
shutdown that ends dictation with no explanation; the old risk of a shutdown hint pointing at a
recovery command that can never succeed (BUG-003's adapter half).

## Why

- **PRD §4.8.1 C is normative**: "Target loss must show a visible warning (e.g. 'Dictation stopped:
  draft or caret changed. Start again here. Unconfirmed text: `voicectl recover <id>`.')" and
  "Do not claim text was definitely unapplied when an ACK may have been lost"; §4.8.1 B: "Shutdown/
  host failure clean up without promising a recoverable drain." The controller currently violates
  the first (silent zero-offer loss) and has no shutdown message at all.
- **The daemon is the authority on retention.** `recoverable` is computed by `native_end_hint()` from
  the actual recovery store (T3.S1 fixes shutdown there). `offers_seen` is the editor's local count
  of OFFERS — it says nothing about what the daemon RETAINED; after T2.S2 the first recovery-only
  final has zero offers by construction. Inferring retention from offers is a category error.
- **Keep transport-local loss distinct.** `on_loss` fires when the CLIENT's transport/lease/ACK
  deadline failed locally — the daemon's end frame may never arrive, so nothing is known about
  retention; the offer-conditional hint there is honest uncertainty ("text MAY be recoverable") and
  must stay exactly as-is (it is pinned by case 10's first half and the PRD's "never claim the
  daemon retained text").
- **Callbacks unchanged on purpose.** P1.M3.T1.S2 (real PTY journey) and the statusline consume
  `on_end(reason, recoverable)` / `on_loss(reason)` with these exact shapes; T4.S2 mirrors this work
  for Pi. Only the human-facing warning strings change.
- **Scope discipline.** T4.S1 owns ONLY the Neovim controller's warning policy + its tests + the
  Neovim README. It does NOT touch client/guard/splice/statusline (shapes and detach semantics are
  load-bearing), the Pi adapter (T4.S2 — sibling), or daemon.py (T3.S1 parallel / T2.S2 in flight).

## What

Rewrite the `ended` branch of `finish()` to a 4-way reason/flag dispatch with 3 new constants; add 5
tests; update the Neovim README. Nothing else changes.

### Success Criteria

- [ ] `actions.lua`: `LOSS_NOTICE`, `LOSS_RECOVER_NOTICE`, `SHUTDOWN_NOTICE` constants + the `ended` branch exactly as in the Blueprint; `loss`/`error` branches, `release`, `fire`, callbacks byte-identical.
- [ ] Zero-offer recoverable `target_lost` → ONE warning with the loss notice + `voicectl recover <id>`; `on_end` once with `(reason, recoverable)` unchanged.
- [ ] Zero-offer non-recoverable `target_lost` → ONE warning with the loss notice, no command.
- [ ] `shutdown` (false OR true) → ONE shutdown warning, no command, no "definitely" claim; duplicate terminal frame → nothing more.
- [ ] Transport `on_loss` path unchanged (zero offers silent; offers → hint); `on_end` NOT fired for transport loss.
- [ ] 5 new cases green; existing cases (esp. 8, 9, 10) unchanged and green; `run.sh` ALL GREEN.
- [ ] README Mode-A edits (wiring sentence, recovery-uncertainty sentence, new subsection).
- [ ] `git diff --name-only` == the 3 Neovim files.

## All Needed Context

### Context Completeness Check

_Pass._ The current `finish()` is quoted with line numbers, the defect is reproduced against the
two sibling contracts (T2.S2 zero-offer drain; T3.S1 shutdown→false), the full replacement code and
all 5 tests are given verbatim against the EXISTING harness (`build()`, `FakeClient:id()` fixed
UUID, `emit("ended", r, rec)`, `s.warnings`, `user.ends/losses` — all read this round), the exact
README lines to change are identified, and the sibling/parallel boundaries are disjoint. An agent
new to this repo can implement from this PRP alone. No daemon, no desktop — the controller suite
runs headless with fakes.

### Documentation & References

```yaml
# MUST READ — the decision table, verbatim fix, the 5 tests, README edits (this task's research)
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M1T4S1/research/neovim_authoritative_warnings.md
  why: "§1 quotes finish() with line numbers + the three concrete failures. §2 is the full
        decision table (kind × reason × recoverable × offers → warning). §3 is the verbatim
        replacement (3 constants + the ended branch). §4 is the 5 tests against the existing harness
        + which existing cases must stay green + the RED→GREEN expectations per test. §5 = README
        edits (3). §6 = verify commands + scope."
  critical: "§2 row 'loss (transport-local), 0 offers → NO warning' is the regression guard: the
            transport path is UNCERTAINTY and must stay byte-identical — do NOT 'fix' it to warn on
            zero offers. §3's reason-first ordering (shutdown BEFORE the recoverable checks) is what
            makes test 4 pass: a stale recoverable:true shutdown must still print no command."

# THE FILE TO EDIT — integrations/neovim/lua/voice_typing/actions.lua
- file: integrations/neovim/lua/voice_typing/actions.lua
  why: "RECOVER_HINT :46; finish() :127-150 (the ended branch :133-138 gates on `recoverable and
        rec.offers_seen > 0`; the loss branch :139-143 gates on `rec.offers_seen > 0` — KEEP); the
        header comment :29-31 ('a recovery hint only when an offer was seen') — update that sentence."
  pattern: "Exactly-once via the `rec.state == 'ended'` early return; `release(rec)` (guard:detach
            ONCE, never revoke) BEFORE any warning; ONE `warn()` call per finish; `fire()` fan-out
            AFTER. Keep the Lua style: locals uppercase for message constants, `string.format`,
            `tostring(reason)`."
  gotcha: "Do NOT touch the loss/error branches, build_callbacks, start/stop/cancel/lost/close, or
           the release() helper. Do NOT add a client call (no auto-recover, no retry). Do NOT change
           the `on_end(reason, recoverable)` values — only the warning text is new."

# THE TEST FILE — integrations/neovim/tests/actions_test.lua
- file: integrations/neovim/tests/actions_test.lua
  why: "715 lines; `build(over)` :351 returns (s, sl, user, actions) with s.warnings (warn capture
        :410-411), user.ends/losses (:371-377), s.clients (FakeClient list); FakeClient:id() returns
        '11111111-2222-4333-8444-555555555555' (:303-305); `c:emit(name, ...)` :303 is the scheduled
        dispatch — `flush(s)` runs it. Existing pins: case 8 (:470-487 stopped,false → 0 warnings),
        case 9 fan-out (:605-635), case 10 conditional_warnings (:642-665 — first half transport
        loss 0 offers → 0 warnings; second half ended timeout,true after an offer → 1 hint). The
        Report block is at the END (:700-715) — insert the new cases BEFORE it."
  pattern: "Mirror case 10's style: `local s, _, user, actions = build()`; `actions.start()`;
            `local c = s.clients[1]`; `c:emit('state','ended')`; `c:emit('ended', reason, recoverable)`;
            `flush(s)`; assert on `#s.warnings`, `s.warnings[1]:find(literal, 1, true)`, `user.ends`."
  critical: "Use PLAIN `find(..., 1, true)` (literal, no patterns). The zero-offer cases must NOT
            emit any 'offer' before the end. Case 3 emits an offer FIRST to prove shutdown wins even
            when the old code would have hinted. The duplicate-frame assert proves exactly-once."

# THE README — integrations/neovim/README.md
- file: integrations/neovim/README.md
  why: ":203-204 (Wiring → Controller wiring): 'Warnings are conditional (a `voicectl recover <id>`
        hint only when an offer was seen; never the transcript).' — now FALSE for authoritative ends.
        :253-260 (splice → Recovery uncertainty): 'recovery is the daemon's: `voicectl recover <id>`'
        — add how the controller surfaces it. :156-170 (Target pinning & invalidation) is the natural
        home for the 'always warn on target_lost' sentence."
  pattern: "Match the README's existing voice: bold lead-ins, PRD §-references, backticked identifiers.
            Add a '### Authoritative end & shutdown warnings (P1.M1.T4.S1)' subsection under Wiring
            with the three notices verbatim + the exactly-once rule + 'callbacks unchanged'."
  gotcha: "Do NOT document the Pi adapter (T4.S2) or daemon internals beyond 'the daemon's end frame
           is authoritative'. Do NOT change the callback table rows (:56-58) — the shapes are unchanged."

# THE PARALLEL CONTRACT — P1.M1.T3.S1 (in flight)
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M1T3S1/PRP.md
  why: "Makes `native_end_hint('shutdown', *) == (False, NATIVE_HINT_NONE)` so the owner receives
        exactly `{event:ended,id,reason:shutdown,recoverable:false}`. T4.S1 consumes that: the
        shutdown branch keys on REASON (not the flag) so it is correct both before and after T3.S1
        lands (test 4 pins the defensive recoverable:true case)."
  critical: "T3.S1 owns voice_typing/daemon.py + tests/test_native_socket.py + test_native_teardown.py.
             T4.S1 owns integrations/neovim/* only. DISJOINT — no merge conflict."

# THE UPSTREAM CONTRACT — P1.M1.T2.S2 (in flight; BUG-002)
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/native_lifecycle.md
  why: ":19 — 'Neovim actions.lua::finish currently gates even authoritative recovery on
        rec.offers_seen > 0 and can silently end after a first in-flight target loss. Separate
        authoritative ended (recoverable can be true with zero offers; target loss warning even if
        false) from transport-local on_loss (only a conditional hint, never a claim the daemon
        retained text). Both should explain shutdown in one warning, without a recovery command or
        claiming words were never applied; retain early local invalidation, verified edits and
        callback shapes.' :17 — the T3.S1 shutdown policy. This task IS that paragraph for Neovim."
  critical: "The bug report's own framing (h2.2): the adapters 'display the PRD's hint for a
             recoverable:true end' — but only when offers were seen; the drained final has none."

# THE SPEC — PRD §4.8.1 B/C
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/prd_snapshot.md
  why: "§4.8.1 B end reasons + 'Shutdown/host failure clean up without promising a recoverable
        drain'; §4.8.1 C target-loss warning example text + 'Do not claim text was definitely
        unapplied' + 'No durable recovery promised after daemon restart' + 'Never automatically
        replay'."
  critical: "The shutdown notice wording must satisfy 'no recovery command' AND 'no definitely-unapplied
             claim' simultaneously — hence 'it may or may not have been typed'."
```

### Current Codebase tree (relevant slice)

```bash
integrations/neovim/
├── lua/voice_typing/actions.lua   # finish() :127-150 — ended branch :133-138 gated on offers_seen (DEFECT); loss :139-143 (KEEP).   ← EDIT
├── tests/actions_test.lua         # 715 lines; build() :351; FakeClient:id() :303; case 10 :642; Report block :700.                 ← EDIT (5 cases before Report)
└── README.md                      # :203-204 wiring sentence (false now); :253-260 recovery uncertainty; Wiring section.              ← EDIT (Mode A)
# Parallel T3.S1: voice_typing/daemon.py + tests/test_native_socket.py + test_native_teardown.py — DISJOINT.
# Sibling T4.S2 (Pi): integrations/pi/* — DISJOINT. Upstream T2.S2: daemon.py — DISJOINT.
```

### Desired Codebase tree with files to be changed

```bash
integrations/neovim/lua/voice_typing/actions.lua   # EDIT: header sentence + 3 constants + the ended branch of finish().
integrations/neovim/tests/actions_test.lua         # EDIT: 5 additive cases (banner 12) before the Report block.
integrations/neovim/README.md                      # EDIT: wiring sentence, recovery-uncertainty sentence, new subsection.
# (no new files; no other files)
```

### Known Gotchas of our codebase & Library Quirks

```lua
-- CRITICAL #1 — TDD: ADD THE 5 CASES FIRST, RUN, CONFIRM RED. Expected before the edit: case 1 → 0
-- warnings (offers_seen gate) FAIL; case 2 → 0 warnings FAIL; case 3 → 0 warnings FAIL ("exactly ONE");
-- case 4 → the recover hint FAIL ("NEVER prints a command"); case 5 → PASSES (the transport guard).
-- Then apply the actions.lua edit → ALL GREEN. If case 1/2/3 pass before the edit, the asserts are wrong.

-- CRITICAL #2 — REASON-FIRST ORDERING IN THE ended BRANCH. Check `reason == "shutdown"` BEFORE the
-- recoverable checks, so a stale `recoverable:true` shutdown (pre-T3.S1 daemon, or any future
-- regression) still prints the shutdown notice and never a command (case 4). Then `target_lost`
-- (recoverable → combined notice; else → loss notice), then the generic `recoverable` hint.

-- CRITICAL #3 — DO NOT TOUCH THE loss BRANCH. Transport-local `on_loss` is uncertainty: zero offers
-- → NO warning (case 10 first half + new case 5 pin it). "Fixing" it to warn on zero offers would turn
-- an unknown into a false retention claim — the exact thing PRD §4.8.1 C forbids.

-- CRITICAL #4 — ONE warn() PER finish. Combine the loss notice + the command into ONE string
-- (LOSS_RECOVER_NOTICE = LOSS_NOTICE .. " Unconfirmed text: ..."). Never two notifications for one end.

-- CRITICAL #5 — CALLBACK SHAPES ARE FROZEN. `fire("on_end", reason, recoverable)` keeps the daemon's
-- values verbatim (recoverable true/false as received — do NOT force it false for shutdown; T3.S1 owns
-- the flag). P1.M3.T1.S2 + the statusline consume these exact shapes.

-- CRITICAL #6 — NO "definitely" IN THE SHUTDOWN NOTICE. An offer write may have been attempted; the
-- notice must say recovery is unavailable AND that the text "may or may not have been typed". Case 3
-- asserts the word "definitely" is absent and "not recoverable" is present.

-- CRITICAL #7 — LITERAL find() IN TESTS. Use `s.warnings[1]:find("voicectl recover", 1, true)` (plain=true).
-- A pattern find would treat "-" / "<" specially. The id assert uses the fake's fixed UUID
-- '11111111-2222-4333-8444-555555555555' via `s.clients[1]:id()`.

-- GOTCHA #8 — THE LUA GATE (AGENTS.md two-timeout rule): run
--   cd integrations/neovim && timeout 60 nvim --headless -u NONE -i NONE -n -S tests/actions_test.lua
-- (inner timeout) under a bash-tool timeout ≥ 90. The whole gate: `timeout 200 tests/run.sh` under a
-- bash-tool timeout ≥ 240. The suite has its own 45 s watchdog. Never run nvim without --headless.

-- GOTCHA #9 — THE TEST RUNNER EXIT: actions_test.lua prints "actions_test: ALL GREEN (N pass, 0 fail)"
-- and `qa!`s on success; on failure it names the case and exits 1. Capture the tail.

-- GOTCHA #10 — DO NOT edit client.lua / guard.lua / splice.lua / statusline.lua / toggle.lua (shapes,
-- detach semantics and the splice seam are load-bearing for P1.M3.T1.S2), integrations/pi/* (T4.S2),
-- voice_typing/daemon.py (T3.S1/T2.S2), tests/test_native_*.py, PRD.md, tasks.json, prd_snapshot.md,
-- .gitignore. Only the 3 Neovim files.
```

## Implementation Blueprint

### Data models and structure

None (Lua). Three string constants + a 4-way dispatch. No new state on `rec` (`offers_seen` is kept
for the transport-loss hint; it is simply no longer consulted for authoritative ends).

### Implementation Tasks (ordered by dependencies — TDD: tests FIRST, then the fix)

```yaml
Task 1: ADD the 5 failing cases FIRST (TDD red) — integrations/neovim/tests/actions_test.lua
  - PLACE: immediately BEFORE the "-- Report (ui_test style)" block (:~700), under the banner:
      -- ---------------------------------------------------------------------------
      -- 12. daemon-authoritative end warnings (P1.M1.T4.S1): the ended frame's recoverable flag is
      --     the retention truth (zero-offer drain after T2.S2; shutdown is always false after T3.S1).
      -- ---------------------------------------------------------------------------
  - ADD the 5 cases verbatim from the research note §4 (authoritative_zero_offer_target_loss_is_recoverable,
    authoritative_zero_offer_target_loss_not_recoverable_still_warns, shutdown_notice_has_no_command_and_no_unapplied_claim,
    shutdown_wins_over_a_stale_recoverable_flag, transport_loss_with_zero_offers_stays_silent_and_distinct).
  - RUN (confirm RED):
      cd /home/dustin/projects/voice-typing/integrations/neovim
      timeout 60 nvim --headless -u NONE -i NONE -n -S tests/actions_test.lua 2>&1 | tail -12
  - EXPECTED: cases 1-4 FAIL per Gotcha #1; case 5 passes; the suite reports "4 FAILURES". TDD baseline.

Task 2: EDIT integrations/neovim/lua/voice_typing/actions.lua — constants + the ended branch
  - HEADER COMMENT :29-31: replace "Warnings are conditional: a recovery hint only when an offer was
    seen this generation (text may have been in flight), never the transcript." with:
      Warnings follow the daemon's authoritative `ended` frame (recoverable flag + reason), never
      local offer bookkeeping; only the transport-local `on_loss` path keeps an offer-conditional
      hint (uncertainty, not a retention claim). Never the transcript.
  - AFTER `local RECOVER_HINT = ...` (:46) ADD (with the research §3 comment):
      local LOSS_NOTICE = "voice-typing: dictation stopped — draft or caret changed. Start again here."
      local LOSS_RECOVER_NOTICE = LOSS_NOTICE .. " Unconfirmed text: `voicectl recover %s`"
      local SHUTDOWN_NOTICE = "voice-typing: dictation stopped — the voice-typing daemon shut down. "
        .. "Start the daemon and start dictation again. Unconfirmed text is not recoverable; "
        .. "it may or may not have been typed."
  - REPLACE the ended branch of finish() (:133-138):
      OLD:
        if kind == "ended" then
          if recoverable and rec.offers_seen > 0 then
            warn(string.format(RECOVER_HINT, session_id(rec)))
          end
          fire("on_end", reason, recoverable)
      NEW:
        if kind == "ended" then
          -- AUTHORITATIVE end: warn from the daemon's flags, not from local offer bookkeeping.
          if reason == "shutdown" then
            -- PRD §4.8.1 B/C: no recoverable drain is promised at shutdown; never print a command
            -- and never claim the words were definitely unapplied (an offer write may have been tried).
            warn(SHUTDOWN_NOTICE)
          elseif recoverable and reason == "target_lost" then
            warn(string.format(LOSS_RECOVER_NOTICE, session_id(rec))) -- zero-offer recovery-only final
          elseif recoverable then
            warn(string.format(RECOVER_HINT, session_id(rec)))       -- authoritative; offers irrelevant
          elseif reason == "target_lost" then
            warn(LOSS_NOTICE)                                          -- never silent, even if nothing to recover
          end
          fire("on_end", reason, recoverable)
  - LEAVE the `loss` and `else` (error) branches, release(), fire(), session_id() byte-identical.

Task 3: VERIFY — TDD green + syntax + the full Neovim gate
  - RUN:
      cd /home/dustin/projects/voice-typing/integrations/neovim
      timeout 20 nvim --headless -u NONE -i NONE -n -c 'lua assert(loadfile("lua/voice_typing/actions.lua")); print("SYNTAX OK")' -c 'qa!'
      timeout 60 nvim --headless -u NONE -i NONE -n -S tests/actions_test.lua 2>&1 | tail -3
      cd /home/dustin/projects/voice-typing && timeout 200 integrations/neovim/tests/run.sh 2>&1 | tail -12
  - EXPECTED: SYNTAX OK; "actions_test: ALL GREEN (N pass, 0 fail)"; "run.sh: ALL GREEN" (the other
    suites — target/guard, splice, UI, setup, pipe — prove nothing else regressed; setup_test.lua
    drives this controller's wiring).

Task 4: EDIT integrations/neovim/README.md — [Mode A]
  - :203-204 REPLACE "Warnings are conditional (a `voicectl recover <id>` hint only when an offer was
    seen; never the transcript)." WITH: "Warnings follow the daemon's authoritative `ended` frame:
    `target_lost` always warns ('draft or caret changed. Start again here.') and appends
    `voicectl recover <id>` when the daemon reports `recoverable:true` — even with zero offers (the
    drain-after-loss final goes straight to recovery); `shutdown` shows a separate notice with no
    recovery command and no claim that words were definitely unapplied; only the transport-local
    `on_loss` path keeps an offer-conditional hint (uncertainty, not a retention claim). Never the
    transcript."
  - :253-260 (Recovery uncertainty) APPEND one sentence: "The controller surfaces that command from
    the daemon's end frame — not from local bookkeeping — and prints no command for `shutdown` ends."
  - ADD under "### Wiring" (after the controller paragraph): "#### Authoritative end & shutdown
    warnings (P1.M1.T4.S1)" listing the three notices verbatim (LOSS_NOTICE / LOSS_RECOVER_NOTICE /
    SHUTDOWN_NOTICE), the exactly-once rule (one warning per generation; a duplicate terminal frame
    changes nothing), and "callback shapes unchanged (`on_end(reason, recoverable)`, `on_loss(reason)`)".
  - In "### Invalidation" (:156+), add: "A daemon `ended{target_lost, …}` is NEVER silent — the
    controller warns even when nothing is recoverable."

Task 5: VALIDATE — the Validation Loop L1–L4 below. No git commit unless the orchestrator directs it.
  If asked, message: "P1.M1.T4.S1: Neovim warnings now follow the daemon's authoritative end frame —
  zero-offer recoverable target loss prints the ID-keyed recover command, target loss is never
  silent, shutdown gets its own notice with no command / no unapplied claim; transport-local loss
  unchanged; 5 controller cases added; README synced."
```

### Implementation Patterns & Key Details

```lua
-- PATTERN — reason-first dispatch on the AUTHORITATIVE end (the daemon's native_end_hint decides
-- retention; T3.S1 makes shutdown (False, NONE) for every snapshot):
if reason == "shutdown" then                      -- wins even over a stale recoverable:true
  warn(SHUTDOWN_NOTICE)
elseif recoverable and reason == "target_lost" then
  warn(string.format(LOSS_RECOVER_NOTICE, session_id(rec)))
elseif recoverable then
  warn(string.format(RECOVER_HINT, session_id(rec)))
elseif reason == "target_lost" then
  warn(LOSS_NOTICE)
end
fire("on_end", reason, recoverable)               -- values verbatim from the frame

-- CONTRAST — the transport-local path stays offer-conditional (UNCERTAINTY, byte-identical):
elseif kind == "loss" then
  if rec.offers_seen > 0 then warn(string.format(RECOVER_HINT, session_id(rec))) end
  fire("on_loss", reason)
```

### Integration Points

```yaml
DELTA ACCEPTANCE (bugfix h2.2 BUG-002 adapter half + h2.3 BUG-003 adapter half; PRD §4.8.1 B/C):
  - The Neovim UI now tells the truth the daemon already knows: recoverable text → command (zero
    offers or not); target loss → never silent; shutdown → explained, no false promise.
  - Together with T2.S2 (daemon drains the in-flight final) and T3.S1 (shutdown recoverable:false),
    the PRD §4.8.1 C warning example becomes literally what the user sees.

CONSUMERS (unchanged contracts this task preserves for them):
  - P1.M3.T1.S2 (real PTY journey through this adapter): on_end/on_loss shapes, guard detach, exactly-once.
  - integrations/pi (T4.S2, sibling): mirrors this policy in session.ts — not touched here.

PARALLEL — P1.M1.T3.S1 (in flight): voice_typing/daemon.py + tests/test_native_*.py — DISJOINT.
UPSTREAM — P1.M1.T2.S2 (in flight): daemon.py — DISJOINT. T4.S1 works with either state (reason-first).

NO INTERFACE CHANGES: no wire frames, no client/guard/splice APIs, no config, no daemon edits.
```

## Validation Loop

> Run from `integrations/neovim/` with `nvim --headless`; inner `timeout` on every nvim invocation
> (AGENTS.md two-timeout rule) + the bash-tool timeout above it. The controller suite is hermetic
> (mock nvim world + fake client; 45 s watchdog). No daemon, no desktop, no PTY needed here.

### Level 1: Syntax + the branch is in place (static)

```bash
cd /home/dustin/projects/voice-typing/integrations/neovim
timeout 20 nvim --headless -u NONE -i NONE -n -c 'lua assert(loadfile("lua/voice_typing/actions.lua")); print("L1 PASS: actions.lua loads")' -c 'qa!'
echo "--- the 3 constants + the reason-first ended branch ---"
grep -nE '^local (RECOVER_HINT|LOSS_NOTICE|LOSS_RECOVER_NOTICE|SHUTDOWN_NOTICE) =|reason == "shutdown"|recoverable and reason == "target_lost"|elseif reason == "target_lost"|rec.offers_seen > 0' lua/voice_typing/actions.lua
# Expected: loads; 4 constants; the ended branch has NO `rec.offers_seen` (only the loss branch does — one hit).
```

### Level 2: TDD red→green (the controller suite)

```bash
cd /home/dustin/projects/voice-typing/integrations/neovim
timeout 60 nvim --headless -u NONE -i NONE -n -S tests/actions_test.lua 2>&1 | tail -4
# Expected (after Tasks 1-2): "actions_test: ALL GREEN (N pass, 0 fail)" — N = previous pass count + ~20 new asserts.
# (Before Task 2 per Task 1: 4 FAILURES named — the TDD baseline.)
```

### Level 3: The whole Neovim gate (no regression in the libraries this controller composes)

```bash
cd /home/dustin/projects/voice-typing
timeout 200 integrations/neovim/tests/run.sh 2>&1 | grep -E "FAIL|ALL GREEN|run.sh:" 
# Expected: no FAIL lines; "run.sh: ALL GREEN" (vectors/client, target/guard, splice, UI, actions, setup, pipe).
```

### Level 4: Scope guards — only the 3 Neovim files changed

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only
# Expected: exactly integrations/neovim/lua/voice_typing/actions.lua, integrations/neovim/tests/actions_test.lua, integrations/neovim/README.md
git diff --exit-code -- integrations/neovim/lua/voice_typing/client.lua integrations/neovim/lua/voice_typing/guard.lua integrations/neovim/lua/voice_typing/splice.lua integrations/neovim/lua/voice_typing/statusline.lua integrations/pi voice_typing/daemon.py PRD.md && echo "L4 PASS: libraries / Pi / daemon / read-only untouched"
echo "--- the loss branch is byte-identical (only ONE offers_seen gate remains, in the loss branch) ---"
git diff integrations/neovim/lua/voice_typing/actions.lua | grep -E '^-.*rec\.offers_seen' && echo "L4 FAIL: the transport-loss gate was touched" || echo "L4 PASS: transport-loss gate untouched"
ls integrations/neovim/tests/.pipe_test.sock 2>/dev/null && echo "L4 NOTE: stray test socket — remove" || echo "L4 PASS: no stray socket"
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: actions.lua loads; 4 message constants; the `ended` branch consults no `offers_seen`; the `loss` branch still does.
- [ ] L2: `actions_test.lua` ALL GREEN (4 cases were RED before the edit per Task 1; the transport guard case was green throughout).
- [ ] L3: `run.sh` ALL GREEN (no regression in target/guard, splice, UI, setup, pipe).
- [ ] L4: exactly the 3 Neovim files changed; libraries/Pi/daemon/read-only untouched; no stray socket.

### Feature Validation
- [ ] Zero-offer recoverable `target_lost` → ONE warning with the loss notice + `voicectl recover <id>`; `on_end("target_lost", true)` once.
- [ ] Zero-offer non-recoverable `target_lost` → ONE warning with the loss notice, no command.
- [ ] `shutdown` → ONE shutdown notice (false OR true flag): no command, "not recoverable" present, no "definitely"; duplicate frame → nothing more.
- [ ] Transport `on_loss` (zero offers) → 0 warnings, `on_loss` fired, `on_end` not fired — unchanged.
- [ ] Existing cases 8/9/10 unchanged and green (callback shapes, fan-out, offer-conditional transport hint).

### Code Quality / Scope Validation
- [ ] `loss`/`error` branches, `release`, `fire`, `build_callbacks`, start/stop/cancel/lost/close byte-identical.
- [ ] No new client calls (no auto-recover/retry); no new `rec` state.
- [ ] Reason-first ordering (shutdown wins over a stale flag).
- [ ] Tests use literal `find(..., 1, true)`; the id assert uses the fake's fixed UUID.

### Documentation & Deployment
- [ ] [Mode A] README: wiring sentence rewritten (no longer "only when an offer was seen"); recovery-uncertainty sentence; new "Authoritative end & shutdown warnings" subsection; invalidation note that target loss is never silent.
- [ ] actions.lua header comment updated to match.
- [ ] No config/wire/daemon changes.

---

## Anti-Patterns to Avoid

- ❌ Don't "fix" the transport-local `loss` branch to warn on zero offers — it is honest uncertainty (the daemon's end may never arrive); a warning there would be a false retention claim (Gotcha #3, case 5 pins it).
- ❌ Don't check `recoverable` before `reason == "shutdown"` — a stale `recoverable:true` shutdown must still print no command (Gotcha #2, case 4).
- ❌ Don't fire two `warn()` calls for one end (loss notice + command) — combine into one string (Gotcha #4).
- ❌ Don't alter the `on_end`/`on_loss` values (e.g. forcing `recoverable=false` for shutdown) — T3.S1 owns the flag; the controller passes it through (Gotcha #5).
- ❌ Don't write "the text was not typed" / "definitely unapplied" in the shutdown notice — an offer write may have been attempted (Gotcha #6).
- ❌ Don't touch client.lua/guard.lua/splice.lua/statusline.lua, integrations/pi, or daemon.py (Gotcha #10).
- ❌ Don't use pattern `find()` in the tests, and don't skip the RED run (Gotcha #7 / #1).
- ❌ Don't run nvim without `--headless` or without an inner `timeout` (AGENTS.md two-timeout rule — Gotcha #8).

---

## Confidence Score

**9.5/10** for one-pass implementation success. The defect is verified in source with line numbers (both `offers_seen` gates), the two upstream contracts that make it a defect are read from their PRPs (T2.S2 zero-offer drain; T3.S1 shutdown→false), the replacement `ended` branch and all 5 tests are written verbatim against the existing harness whose seams (`build()`, `FakeClient:id()` fixed UUID, `emit("ended", r, rec)`, `s.warnings`, `user.ends/losses`) were confirmed this round, the RED→GREEN expectation per test is worked out, and the parallel T3.S1 / sibling T4.S2 / upstream T2.S2 own disjoint files. The −0.5 residual is the small chance that an existing case (e.g. case 9's `ended stopped,true` after zero offers) now emits a hint it previously suppressed — which is the INTENDED new behavior, but would require updating that case's `#s.warnings` assert if it has one (it does not; it asserts only fan-out args). No daemon, desktop, or PTY involved.

# Research — P1.M1.T4.S1: Use daemon-authoritative recovery in Neovim warnings (BUG-002/003 adapter side)

> The Neovim actions controller's `finish()` (integrations/neovim/lua/voice_typing/actions.lua)
> gates EVERY recovery hint on `rec.offers_seen > 0`. After P1.M1.T2.S2 (loss drains the in-flight
> final into recovery — the FIRST recovery-only final arrives with ZERO offers seen) and P1.M1.T3.S1
> (shutdown ends `recoverable:false`), the daemon's `ended{reason, recoverable}` frame is the
> AUTHORITY. The controller must trust it: a `target_lost` end warns even when nothing is recoverable
> (never a silent end), an authoritative `recoverable:true` prints the ID-keyed command with zero
> offers, and `shutdown` gets its OWN truthful notice — no recovery command, no "definitely unapplied"
> claim. Transport-local `on_loss` stays distinct (conditional hint only; never a retention claim).

## §1 — The defect, in source (actions.lua @HEAD)

```lua
local RECOVER_HINT = "voice-typing: unconfirmed text may be recoverable with `voicectl recover %s`"

local function finish(rec, kind, reason, recoverable)
  if rec.state == "ended" then return end          -- exactly-once (KEEP)
  rec.state = "ended"; rec.reason = reason
  release(rec)                                    -- guard:detach() ONCE (KEEP — never revoke)
  if kind == "ended" then
    if recoverable and rec.offers_seen > 0 then   -- ← DEFECT (a): authoritative recoverable gated on offers
      warn(string.format(RECOVER_HINT, session_id(rec)))
    end
    fire("on_end", reason, recoverable)           -- public callback shape (KEEP)
  elseif kind == "loss" then
    if rec.offers_seen > 0 then                   -- transport-local: conditional hint (KEEP as-is)
      warn(string.format(RECOVER_HINT, session_id(rec)))
    end
    fire("on_loss", reason)                       -- KEEP
  else
    warn("voice-typing: dictation failed (" .. tostring(reason) .. ")")
    fire("on_error", reason)                      -- KEEP
  end
end
```

Three concrete failures (bugfix h2.2 BUG-002 + h2.3 BUG-003, architecture native_lifecycle.md:19):

1. **Silent target loss.** Daemon `ended{target_lost, recoverable:false}` with zero offers (the
   pre-T2.S2 world; still valid for a loss with nothing in flight) → NO warning at all. PRD §4.8.1 C:
   "Target loss must show a visible warning … Start again here."
2. **First recovery-only final unrecoverable in the UI.** After T2.S2 the drained in-flight final is
   retained and the daemon ends `target_lost, recoverable:true` — but `offers_seen == 0` (the offer
   was never written; it went straight to recovery), so the controller swallows the hint. The user
   never learns `voicectl recover <id>` exists for text the daemon IS holding.
3. **Shutdown lies.** `ended{shutdown, recoverable:true}` used to print the recover hint; T3.S1 now
   makes the daemon send `recoverable:false`, so with the current code shutdown prints NOTHING —
   acceptable per the old rule but the user gets no explanation that dictation stopped because the
   daemon went away. The contract asks for a SEPARATE shutdown warning with no recovery command and
   no "definitely unapplied" claim (PRD §4.8.1 C "Do not claim text was definitely unapplied").

## §2 — The decision table (what `finish(kind="ended")` must do)

The daemon's frame is authoritative. `recoverable` comes from `native_end_hint()` (T3.S1: shutdown →
always False). The controller NEVER infers retention from `offers_seen` for `ended`.

| kind | reason | recoverable | offers_seen | warning |
|---|---|---|---|---|
| ended | shutdown | false (always, post-T3.S1) | any | **SHUTDOWN notice** — no command, no unapplied claim |
| ended | shutdown | true (pre-T3.S1 daemon / defensive) | any | **SHUTDOWN notice** (reason wins; still no command) |
| ended | target_lost | true | 0 | **RECOVER_HINT(id)** + the loss notice |
| ended | target_lost | false | any | **LOSS notice** ("draft or caret changed. Start again here."), NO command |
| ended | any other (timeout/disconnected/delivery_failed/…) | true | any (incl. 0) | **RECOVER_HINT(id)** |
| ended | any other | false | any | no warning (clean end — unchanged) |
| loss (transport-local) | any | n/a | 0 | NO warning (unchanged — uncertain, never a retention claim) |
| loss (transport-local) | any | n/a | >0 | RECOVER_HINT(id) (unchanged — conditional) |
| error | code | n/a | n/a | "dictation failed (code)" (unchanged) |

Exactly-once: at most ONE warning per generation per `finish` (the `rec.state == "ended"` guard stays).
For `target_lost + recoverable:true` the single warning COMBINES both facts in one string (one
`warn()` call): "voice-typing: dictation stopped — draft or caret changed. Start again here.
Unconfirmed text: `voicectl recover <id>`" (the PRD's own example wording).

## §3 — The verbatim implementation (actions.lua)

Replace the two message constants + the `finish` function body (the `ended` branch only; `loss` and
`error` branches byte-identical):

```lua
local RECOVER_HINT = "voice-typing: unconfirmed text may be recoverable with `voicectl recover %s`"
-- Daemon-authoritative end notices (P1.M1.T4.S1). The `ended` frame's `recoverable` flag IS the
-- retention truth (daemon native_end_hint; shutdown is always false after P1.M1.T3.S1); the
-- controller never infers retention from offers_seen on an authoritative end — the first
-- recovery-only final arrives with ZERO offers (P1.M1.T2.S2 drains it straight into recovery).
local LOSS_NOTICE = "voice-typing: dictation stopped — draft or caret changed. Start again here."
local LOSS_RECOVER_NOTICE = LOSS_NOTICE .. " Unconfirmed text: `voicectl recover %s`"
local SHUTDOWN_NOTICE = "voice-typing: dictation stopped — the voice-typing daemon shut down. "
  .. "Start the daemon and start dictation again. Unconfirmed text is not recoverable; "
  .. "it may or may not have been typed."
```

```lua
    if kind == "ended" then
      -- AUTHORITATIVE end: warn from the daemon's flags, not from local offer bookkeeping.
      if reason == "shutdown" then
        -- PRD §4.8.1 B/C: shutdown promises no recoverable drain; never print a command and never
        -- claim the words were definitely unapplied (an offer write may have been attempted).
        warn(SHUTDOWN_NOTICE)
      elseif recoverable and reason == "target_lost" then
        warn(string.format(LOSS_RECOVER_NOTICE, session_id(rec)))   -- zero-offer recovery-only final
      elseif recoverable then
        warn(string.format(RECOVER_HINT, session_id(rec)))           -- authoritative, offers irrelevant
      elseif reason == "target_lost" then
        warn(LOSS_NOTICE)                                            -- visible even if nothing is recoverable
      end
      fire("on_end", reason, recoverable)
```

Rules kept: `fire("on_end", reason, recoverable)` — the public callback signature and values are
UNCHANGED (P1.M3.T1.S2 and the statusline consume them). `release()` before the warning (guard
detached once, never revoked). No auto-recover, no retry, no `client` calls added.

## §4 — TDD tests (actions_test.lua — the `build()` harness, FakeClient `emit`, `s.warnings` capture)

The harness already records `warn(msg)` into `s.warnings` and user `on_end/on_loss` into
`user.ends`/`user.losses`. Fake dispatch is `c:emit("ended", reason, recoverable)` (scheduled; `flush(s)`).
Existing pins to KEEP green: case 8 `stopped,false → 0 warnings`; case 9 fan-out shapes; case 10
`conditional_warnings` — its FIRST half (zero-offer transport `loss` → 0 warnings) is unchanged by
design; its SECOND half (`ended timeout,true` after an offer → 1 warning naming voicectl recover)
still holds (falls into the `elseif recoverable` branch).

New cases (append before the Report block; banner `-- 12. daemon-authoritative end warnings (P1.M1.T4.S1)`):

```lua
case("authoritative_zero_offer_target_loss_is_recoverable", function()
  local s, _, user, actions = build()
  actions.start()
  local c = s.clients[1]
  c:emit("state", "ended")
  c:emit("ended", "target_lost", true)   -- the T2.S2 drain: retained, ZERO offers seen
  flush(s)
  eq(#s.warnings, 1, "exactly ONE warning for a zero-offer recoverable loss")
  ok(s.warnings[1]:find("Start again here", 1, true) ~= nil, "loss notice present")
  ok(s.warnings[1]:find("voicectl recover", 1, true) ~= nil, "command present despite zero offers")
  ok(s.warnings[1]:find(s.clients[1].id, 1, true) ~= nil, "command carries THIS session's id")
  eq(#user.ends, 1, "on_end once"); eq(user.ends[1][1], "target_lost", "reason"); eq(user.ends[1][2], true, "recoverable")
end)

case("authoritative_zero_offer_target_loss_not_recoverable_still_warns", function()
  local s, _, user, actions = build()
  actions.start()
  local c = s.clients[1]
  c:emit("state", "ended")
  c:emit("ended", "target_lost", false)  -- nothing in flight, nothing retained
  flush(s)
  eq(#s.warnings, 1, "target loss is NEVER silent")
  ok(s.warnings[1]:find("Start again here", 1, true) ~= nil, "loss notice present")
  ok(s.warnings[1]:find("voicectl recover", 1, true) == nil, "no command when nothing is recoverable")
  eq(user.ends[1][2], false, "recoverable=false passed through")
end)

case("shutdown_notice_has_no_command_and_no_unapplied_claim", function()
  local s, _, user, actions = build()
  actions.start()
  local c = s.clients[1]
  c:emit("offer", { seq = 1, text = " words" })  -- an offer WAS seen (the old code would hint)
  flush(s)
  c:emit("state", "ended")
  c:emit("ended", "shutdown", false)   -- T3.S1: always false
  flush(s)
  eq(#s.warnings, 1, "exactly ONE shutdown warning")
  ok(s.warnings[1]:find("shut down", 1, true) ~= nil, "explains the shutdown")
  ok(s.warnings[1]:find("voicectl recover", 1, true) == nil, "no recovery command at shutdown")
  ok(s.warnings[1]:find("not recoverable", 1, true) ~= nil, "says recovery is unavailable")
  ok(s.warnings[1]:find("definitely", 1, true) == nil, "no 'definitely unapplied' claim")
  eq(#user.ends, 1, "on_end once"); eq(user.ends[1][1], "shutdown", "reason"); eq(user.ends[1][2], false, "recoverable")
  -- exactly-once: a duplicate terminal frame changes nothing
  c:emit("ended", "shutdown", false); flush(s)
  eq(#s.warnings, 1, "no second warning"); eq(#user.ends, 1, "no second on_end")
end)

case("shutdown_wins_over_a_stale_recoverable_flag", function()
  local s, _, _, actions = build()      -- defensive: a pre-T3.S1 daemon sends recoverable:true
  actions.start()
  local c = s.clients[1]
  c:emit("state", "ended"); c:emit("ended", "shutdown", true); flush(s)
  eq(#s.warnings, 1, "one warning")
  ok(s.warnings[1]:find("voicectl recover", 1, true) == nil, "shutdown NEVER prints a command")
end)

case("transport_loss_with_zero_offers_stays_silent_and_distinct", function()
  local s, _, user, actions = build()   -- the unchanged transport-local path (on_loss)
  actions.start()
  local c = s.clients[1]
  c:emit("state", "lost"); c:emit("loss", "mode_change"); flush(s)
  eq(#s.warnings, 0, "uncertain transport loss: no retention claim, no warning")
  eq(#user.losses, 1, "on_loss fired"); eq(#user.ends, 0, "on_end NOT fired for transport loss")
  eq(actions.state().reason, "mode_change", "reason recorded")
end)
```

Check `FakeClient` exposes `.id` (the harness sets `session_id` via `deps.session_id` or a default);
if the fake has no `id`, assert the hint contains the literal `voicectl recover` only (drop the id
assert). Verify by reading the FakeClient constructor around :280-310 before writing test 1's id assert.

RED→GREEN: before the edit, test 1 yields 0 warnings (offers_seen==0 gate) — FAIL; test 2 yields 0
warnings — FAIL; test 3 yields 0 warnings (recoverable=false) — FAIL on the "exactly ONE" assert;
test 4 yields the recover hint (offers>0 + recoverable) — FAIL on "NEVER prints a command"; test 5
passes before AND after (the regression guard that the transport path is untouched).

## §5 — README (Mode A) — integrations/neovim/README.md

- :203-204 (Wiring, controller paragraph): "Warnings are conditional (a `voicectl recover <id>` hint
  only when an offer was seen; never the transcript)." → rewrite: on a daemon `ended` the controller
  warns from the daemon's authoritative `recoverable` flag (a recovery hint even with zero offers —
  the drain-after-loss final goes straight to recovery), always warns on `target_lost`, and shows a
  separate shutdown notice with no recovery command; only the transport-local `on_loss` path keeps
  the offer-conditional hint (it is uncertainty, not a retention claim). Never the transcript.
- :253-260 ("Recovery uncertainty" in splice): "recovery is the daemon's: `voicectl recover <id>`" —
  add one sentence that the controller surfaces that command from the daemon's end frame (not from
  local bookkeeping) and that shutdown ends print no command.
- Add a short "Authoritative end & shutdown warnings (P1.M1.T4.S1)" subsection under Wiring listing
  the three notices verbatim (LOSS_NOTICE / LOSS_RECOVER_NOTICE / SHUTDOWN_NOTICE) + the
  exactly-once rule + "callbacks unchanged".

## §6 — Verify + scope

```bash
cd /home/dustin/projects/voice-typing/integrations/neovim
timeout 60 nvim --headless -u NONE -i NONE -n -S tests/actions_test.lua   # the controller suite (run.sh Level 2e)
timeout 20 nvim --headless -u NONE -i NONE -n -c 'lua assert(loadfile("lua/voice_typing/actions.lua")); print("OK")' -c 'qa!'
```

(Or the whole gate: `timeout 200 integrations/neovim/tests/run.sh` from the repo root — inner
timeouts are per-level; wrap in the bash-tool timeout ≥ 240.)

Scope: `integrations/neovim/lua/voice_typing/actions.lua` (2 new constants + the `ended` branch of
`finish`), `integrations/neovim/tests/actions_test.lua` (5 additive cases), `integrations/neovim/README.md`
(3 Mode-A edits). NO client.lua / guard.lua / splice.lua / statusline.lua (callback shapes and guard
detach are UNCHANGED), NO integrations/pi (T4.S2 — parallel sibling), NO daemon.py (T3.S1/T2.S2).

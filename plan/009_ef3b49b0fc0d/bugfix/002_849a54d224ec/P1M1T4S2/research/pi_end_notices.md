# Research — P1.M1.T4.S2: Pi reason-specific terminal warnings (BUG-003 adapter side)

Sources: `architecture/native_lifecycle.md` (bugfix 002), `integrations/pi/session.ts`, `src/ui/feedback.ts`,
`test/loss-notice.test.ts`, `docs/client-api.md`, `README.md`; sibling PRP P1M1T4S1 (Neovim-only, DISJOINT).

## Facts (session.ts @ HEAD)
- `endMessage(end:{reason,recoverable}, id)` :170-173 — module-private. `!recoverable` →
  `voice-typing: dictation ended (${reason}).`; else `… ended (${reason}) — recover the text with \`voicectl recover ${id}\`.`
  This is the ONLY path that renders the daemon-authoritative end (BUG-003: shutdown+recoverable:true prints a hint
  that cannot succeed — T3.S1 now makes the daemon send recoverable:false for shutdown, but an older peer may send true).
- `onEnded` :255-262 — `currentTargetGuard()?.revoke("client_lost")`, `setSessionState("ended", {reason, recoverable})`,
  `notifyUser(endMessage(end, client?.id ?? ""), endFeedbackLevel(end.reason))`. KEEP all three; only the text changes.
- `onLoss` :263-270 — transport-local `lossMessage(reason, c.id, facts)` :151-168 (ledger-based, conditional hint). LEAVE ALONE.
- `endFeedbackLevel` (src/ui/feedback.ts:36-44): target_lost/disconnected/… → "warning", shutdown → "warning". Unchanged.
- Loss notices start with `voice-typing: dictation stopped (`; end notices with `voice-typing: dictation ended (`.
  The existing wiring test (:413) asserts ZERO "dictation stopped" on an authoritative end → the target_lost END text
  must keep the `dictation ended (target_lost)` head and explain after the dash.
- Existing pin (:413-436): `ended{timeout, recoverable:true}` → byte-exact
  `voice-typing: dictation ended (timeout) — recover the text with \`voicectl recover ${id}\`.` level "warning". UNCHANGED by this task.
- Test harness: `rig()` :266 — private XDG dir, `setNotifySink` capturing `[msg, level]` into `r.notes`, `FakeClock`,
  `FakeTransport` (`r.transport.pushJson(obj)` injects a daemon frame), `setVoiceIoForTest`, `MockEditor`;
  `r.warnings()`, `r.cleanup()`; `startToListening(r)` → id; `waitFor(...)`; `assertProtocolOnly`. Restores singletons.
- `npm test` = `node --test` over 18 files incl. `test/loss-notice.test.ts` (package.json:8).

## Design
- `export function endMessage(end, id)` (same signature; export for the pure-table tests):
  - `shutdown` (flag IGNORED): `voice-typing: dictation ended (shutdown) — the daemon is stopping. Unconfirmed words
    from this session may or may not have reached the editor and cannot be recovered after the daemon exits.`
    Truthful: no recover command, no "nothing was typed" claim.
  - `target_lost`: `voice-typing: dictation ended (target_lost) — the draft or caret changed, so dictation stopped here;
    start dictation again to continue.` + (`recoverable` ? ` Unconfirmed text: \`voicectl recover ${id}\`.` : ``).
    ID hint ONLY on the authoritative flag; no local offer/ledger gating (endMessage has no facts — keep it so).
  - every other reason: byte-identical to today.
- Docs: README.md `## Warnings & recovery` (:313) + `## The failure law` (:443); client-api.md `onEnded` row (:49).

# PRP — P1.M1.T4.S2: Give Pi reason-specific terminal warnings

## Goal

**Feature Goal**: Make the Pi adapter's daemon-authoritative end notice truthful per reason
(`integrations/pi/session.ts::endMessage`): a **shutdown** end never prints a `voicectl recover` command
(even if a stale/older daemon sends `recoverable:true`) and never claims the words were definitely not
applied; a **target_lost** end visibly says dictation stopped and to start again, and carries the
ID-keyed recovery hint **only** on the daemon's authoritative `recoverable` flag (no local offer-count
gating). All other reasons keep today's text byte-for-byte.

**Deliveriverable** (4 files edited, no new files):
1. `integrations/pi/session.ts` — `endMessage` exported, reason-specific (shutdown / target_lost), same signature.
2. `integrations/pi/test/loss-notice.test.ts` — extended: pure-table rows + wiring cases (severity, count, hint/no-hint).
3. `integrations/pi/README.md` — `## Warnings & recovery` (:313) and `## The failure law` (:443): shutdown truth + authoritative-flag rule.
4. `integrations/pi/docs/client-api.md` — `onEnded` row (:49): shutdown + authoritative recovery guidance.

**Success Definition**:
- (a) `ended{shutdown, recoverable:true}` → ONE "warning" notice, text has NO `voicectl recover`, no "nothing was typed" claim.
- (b) `ended{target_lost, recoverable:true}` → ONE "warning": explains dictation stopped + start again + `voicectl recover <id>`.
- (c) `ended{target_lost, recoverable:false}` → same explanation, NO recover hint.
- (d) `ended{timeout, recoverable:true}` and every non-shutdown/non-target_lost reason → text byte-identical to HEAD (the :413 pin stays green untouched).
- (e) Callback + guard semantics unchanged: `onEnded` still revokes the target guard, sets state, notifies once; `onLoss`/`lossMessage` untouched; no "dictation stopped" loss notice on an authoritative end.
- (f) `cd integrations/pi && timeout 300 npm test` → all pass; `git diff --name-only` == the 4 files above.

## User Persona
**Target User**: the Pi user dictating into the chat prompt. **Journey**: daemon stops or the draft/caret changes →
one terminal warning that tells the truth: whether to start again, and whether `voicectl recover <id>` can work.
**Pain**: a shutdown pointing at a recovery command that can never succeed (BUG-003); a target loss with no explanation.

## Why
BUG-003 (PRD §4.8.1 B/C): shutdown "clean[s] up without promising a recoverable drain"; "Do not claim text was
definitely unapplied". P1.M1.T3.S1 fixes the daemon's `recoverable` flag; this task makes the client truthful even
against an older peer and gives target loss its visible explanation (PRD §4.8.1 C). Output is consumed by
P1.M3.T1.S3 (real Pi client vs the daemon). Sibling P1.M1.T4.S1 owns `integrations/neovim/*` only — DISJOINT.

## What
### Success Criteria
- [ ] `endMessage` exported; shutdown ignores the flag; target_lost explains + conditional hint; others unchanged.
- [ ] Tests assert severity ("warning"), count (exactly one end notice, zero loss notices), hint/no-hint variants.
- [ ] README + client-api docs updated (Mode A). No changes to `feedback.ts`, `native-client.ts`, Neovim, daemon.

## All Needed Context
### Context Completeness Check
_Pass._ Both current `endMessage` strings, the `onEnded` body, the level classifier, the existing byte-exact pin, the
test rig (fake transport/clock/notify capture) and the doc anchors are quoted with line numbers; new texts are verbatim.

### Documentation & References
```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M1T4S2/research/pi_end_notices.md
  why: "Facts with line numbers (endMessage :170, onEnded :255-262, onLoss :263-270, lossMessage :151-168,
        endFeedbackLevel feedback.ts:36-44, the :413 pin, rig() :266) + the design."
  critical: "End notices start 'voice-typing: dictation ended ('; loss notices 'dictation stopped (' — the :413 test
            asserts ZERO 'dictation stopped' on an authoritative end, so target_lost keeps the 'ended' head."
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/native_lifecycle.md
  why: "'BUG-003 and adapter notifications': Pi endMessage/endFeedbackLevel already single-path + warning severity;
        use truthful reason-specific text, independent of earlier offers; separate authoritative ended from transport-local loss."
- file: integrations/pi/session.ts
  why: "EDIT :170-173 only (export + reason branches). KEEP onEnded :255-262 (revoke guard, setSessionState, notify
        with endFeedbackLevel) and onLoss/lossMessage/rejectMessage untouched."
  gotcha: "Do NOT gate the hint on facts/offer counts — endMessage takes no ledger by design."
- file: integrations/pi/test/loss-notice.test.ts
  why: "Reuse rig() :266, startToListening(r), r.transport.pushJson({...}), waitFor, r.notes, r.warnings(),
        assertProtocolOnly; mirror the :413-436 test for new wiring cases; PART A pure rows mirror :50-100."
  gotcha: "Do not modify existing tests; APPEND. Restore singletons via r.cleanup() in finally."
- file: integrations/pi/docs/client-api.md  (onEnded row :49)  and  integrations/pi/README.md (:313, :443)
  why: "Mode A doc anchors."  gotcha: "Sibling T4.S1 must not be documented here beyond 'the daemon's end frame is authoritative'."
```

### Current / Desired tree
```bash
integrations/pi/session.ts                 # endMessage :170-173                                  ← EDIT
integrations/pi/test/loss-notice.test.ts   # :413 pin untouched; append new tests                  ← EDIT
integrations/pi/README.md                  # :313 Warnings & recovery, :443 failure law           ← EDIT
integrations/pi/docs/client-api.md         # :49 onEnded row                                      ← EDIT
# untouched: src/ui/feedback.ts, native-client.ts, integrations/neovim/*, voice_typing/*
```

### Known Gotchas
```python
# CRITICAL #1 — SHUTDOWN IGNORES THE FLAG: an older daemon may still send recoverable:true; never print the command.
# CRITICAL #2 — NEVER say "nothing was typed" for shutdown: unconfirmed words MAY be in the editor (PRD §4.8.1 C).
# CRITICAL #3 — TARGET_LOST KEEPS THE "dictation ended (target_lost)" HEAD (loss-notice path detection, :413 assert).
# CRITICAL #4 — OTHER REASONS BYTE-IDENTICAL (the :413 pin). Export endMessage; do not change its signature.
# CRITICAL #5 — Node tests under `timeout` + bash-tool timeout; `cd integrations/pi && npm test` (node --test, 18 files).
#   No Pi runtime, daemon, or desktop: the rig's FakeTransport/FakeClock/MockEditor are the only doubles.
# CRITICAL #6 — DO NOT edit src/ui/feedback.ts (severity already right), native-client.ts, integrations/neovim/*,
#   daemon.py, plan files, PRD.md, tasks.json, root README.md.
```

## Implementation Blueprint
### Implementation Tasks (TDD: tests first)
```yaml
Task 0: PREFLIGHT — grep -n "function endMessage" integrations/pi/session.ts (exists at ~:170);
        grep -n "ended{timeout, recoverable}" integrations/pi/test/loss-notice.test.ts (:413 pin present).

Task 1: APPEND to integrations/pi/test/loss-notice.test.ts (RED: endMessage not exported / texts differ):
  PART A (pure, import { endMessage } — add to the import list at :31-39):
  - "pure end: shutdown ignores a stale recoverable:true — no recover command, no 'nothing was typed'":
      const a = endMessage({reason:"shutdown", recoverable:true}, "id-1"), b = endMessage({reason:"shutdown", recoverable:false}, "id-1");
      assert.equal(a, b); assert.doesNotMatch(a, /voicectl recover/); assert.doesNotMatch(a, /nothing was (typed|inserted)/i);
      assert.match(a, /dictation ended \(shutdown\)/);
  - "pure end: target_lost explains + start again; hint ONLY on the authoritative flag":
      const t = endMessage({reason:"target_lost", recoverable:true}, "id-2") → /dictation ended \(target_lost\)/, /start dictation again/, /`voicectl recover id-2`/
      const f = endMessage({reason:"target_lost", recoverable:false}, "id-2") → same minus the hint sentence (assert.equal(f, t minus hint) or doesNotMatch /recover/)
  - "pure end: every other reason is byte-identical to the S2 text": for reason in ["stopped","idle","cancelled",
    "disconnected","timeout","delivery_failed","load_failed"]: false → `voice-typing: dictation ended (${reason}).`;
    true → `… ended (${reason}) — recover the text with \`voicectl recover id-3\`.`
  PART B (wiring, mirror :413-436): pushJson ended{shutdown, recoverable:true} → exactly one "dictation ended" notice,
    level "warning", no "voicectl recover", zero "dictation stopped"; ended{target_lost, recoverable:true} (zero local
    offers — startToListening only, no final pushed) → one warning containing `voicectl recover ${id}` + "start dictation
    again"; ended{target_lost, recoverable:false} → one warning, no "voicectl recover". assertProtocolOnly each.
  RUN: cd integrations/pi && timeout 120 node --test test/loss-notice.test.ts   → RED on the new rows.

Task 2: EDIT integrations/pi/session.ts :170-173 →
  export function endMessage(end: { reason: EndReason; recoverable: boolean }, id: string): string {
    // BUG-003 / P1.M1.T4.S2: the daemon's end frame is authoritative. Shutdown NEVER advertises recovery
    // (an older daemon may still send recoverable:true; the store is wiped at exit) and never claims the
    // words were unapplied. target_lost visibly says dictation stopped + start again; the ID hint follows
    // ONLY the authoritative flag — never a local offer count. Other reasons: unchanged S2 text.
    if (end.reason === "shutdown") return SHUTDOWN_END;
    if (end.reason === "target_lost") return TARGET_LOST_END + (end.recoverable ? ` Unconfirmed text: \`voicectl recover ${id}\`.` : "");
    if (!end.recoverable) return `voice-typing: dictation ended (${end.reason}).`;
    return `voice-typing: dictation ended (${end.reason}) — recover the text with \`voicectl recover ${id}\`.`;
  }
  const SHUTDOWN_END = "voice-typing: dictation ended (shutdown) — the daemon is stopping. Unconfirmed words from this session may or may not have reached the editor and cannot be recovered after the daemon exits.";
  const TARGET_LOST_END = "voice-typing: dictation ended (target_lost) — the draft or caret changed, so dictation stopped here; start dictation again to continue.";

Task 3: DOCS — README.md: under "## Warnings & recovery" add a bullet ("shutdown ends never print a recover
  command and never claim the words were unapplied; target_lost explains that dictation stopped and how to start
  again; the ID hint follows only the daemon's recoverable flag"); under "## The failure law" add one line ("a
  stale/older daemon's recoverable:true at shutdown is ignored"). client-api.md onEnded row: same two sentences.

Task 4: VERIFY — timeout 300 npm test (all 18 files); timeout 120 node --test test/loss-notice.test.ts.
Task 5: VALIDATE L1–L3; commit only if directed. Report: "P1.M1.T4.S2: Pi end notices reason-specific — shutdown
  truthful without recovery, target_lost explains + authoritative hint; 3 pure rows + 3 wiring cases; docs synced."
```

### Implementation Patterns & Key Details
```ts
// onEnded stays EXACTLY: revoke("client_lost") → setSessionState("ended", {reason, recoverable}) →
// notifyUser(endMessage(end, client?.id ?? ""), endFeedbackLevel(end.reason))   // both reasons → "warning"
```

### Integration Points
```yaml
UPSTREAM: P1.M1.T3.S1 (daemon recoverable:false at shutdown) — this task is correct with either flag value.
DOWNSTREAM: P1.M3.T1.S3 drives the real client against the daemon — endMessage is exported PURE for its asserts.
NO protocol/config changes; no new files.
```

## Validation Loop
### Level 1 — static
```bash
cd /home/dustin/projects/voice-typing && grep -n "export function endMessage" integrations/pi/session.ts
git diff --name-only   # == the 4 files
git diff --exit-code -- integrations/pi/src/ui/feedback.ts integrations/pi/native-client.ts integrations/neovim voice_typing && echo "L1 PASS"
```
### Level 2 — tests
```bash
cd integrations/pi && timeout 120 node --test test/loss-notice.test.ts 2>&1 | tail -4
timeout 300 npm test 2>&1 | tail -6          # bash-tool timeout ≥ 360
```
### Level 3 — scope/behavior
```bash
grep -c "voicectl recover" integrations/pi/session.ts   # unchanged count: shutdown branch adds none
git diff -- integrations/pi/test/loss-notice.test.ts | grep -c "^-[^-]"   # 0 (append-only)
```

## Final Validation Checklist
- [ ] (a)–(f) hold; :413 pin untouched-green; all 18 node test files green.
- [ ] shutdown ignores the flag; no "nothing was typed"; target_lost explains + starts again; hint only on the flag.
- [ ] onEnded/onLoss/guard semantics unchanged; no new files; docs updated; nothing outside integrations/pi.

## Anti-Patterns to Avoid
- ❌ Printing `voicectl recover` for shutdown; ❌ claiming words were unapplied; ❌ gating the hint on local
  offer/insert counts; ❌ changing other reasons' text, `endFeedbackLevel`, `lossMessage`, or any existing test;
  ❌ using "dictation stopped" in the end notice; ❌ touching Neovim/daemon/feedback.ts; ❌ un-timed commands.

## Confidence Score
**9/10** — both current strings, the pin, the rig and the doc anchors are quoted; new texts are verbatim; the
sibling is disjoint. Residual: the exact README bullet placement (two headings given).

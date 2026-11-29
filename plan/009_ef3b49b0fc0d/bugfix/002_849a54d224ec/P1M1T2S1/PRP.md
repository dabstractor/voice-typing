# PRP — P1.M1.T2.S1: Preserve first revocation provenance in OfferQueue

## Goal

**Feature Goal**: Give `voice_typing/editor_session.py::OfferQueue` an explicit **first-revocation origin** so a revocation's *provenance* survives alongside its reason. Today `revoke(reason)` records only a sticky reason string, and **both** an ACK-deadline expiry and an external pump-lease loss use `"timeout"` — so `daemon.py::_NativeSession.step` cannot tell a queue that revoked *itself* (a fault: overflow, failed write, stale ACK, ACK deadline) from one revoked *by the lifecycle* (`native_lost`/`native_cancel`/settle). That ambiguity is the root of BUG-002: the pump terminates on ANY live revoked queue, ending a loss session before the in-flight words drain into recovery. This subtask adds a read-only `OfferQueue.revocation_origin` (`None | "queue_fault" | "external"`), recorded **atomically with the first reason**, sticky — so P1.M1.T2.S2 can restrict fail-fast termination to queue faults and let external (intentional-loss) revocations drain.

**Deliverable** (two files):
1. `voice_typing/editor_session.py` — `OfferQueue`: a private `_revoke(reason, origin)` core; the public `revoke(reason)` keeps its exact signature and semantics (lifecycle callers → `external`); the **8 internal** `self.revoke(...)` sites (enqueue invalid/overflow, begin_offer invalid event, finish_offer failed write, ack malformed/foreign/stale, check_deadline) route through a `_revoke_fault(reason)` → `queue_fault`; new read-only property `revocation_origin`; Mode A docstrings for the property and the **caller-lock / first-write** rule.
2. `tests/test_editor_offer_queue.py` — queue unit coverage for **both timeout origins** (ACK deadline → `queue_fault`; lifecycle `revoke("timeout")` → `external`), stickiness (later revokes never rewrite reason OR origin), and retained finals across revocation.

**Success Definition**:
- (a) `OfferQueue.revocation_origin` exists, read-only, is `None` until the first revocation, then exactly `"queue_fault"` or `"external"`.
- (b) Every internal fault path yields `queue_fault`: overflow (`MAX_UNSETTLED+1`), oversize/invalid text, `begin_offer` event `ProtocolError`, `finish_offer(False)`, `ack()` malformed / foreign id / stale seq, `check_deadline` at/after the deadline.
- (c) Every lifecycle `revoke(reason)` call yields `external` — including `revoke("timeout")` (the pump's external lease loss) — so the two `"timeout"` cases are now distinguishable by origin.
- (d) Sticky, first-write-wins: after the first revocation, `reason` and `origin` never change; later `revoke()` returns `None`; later faults (e.g. `check_deadline` on an already-revoked queue, `ack()` post-revoke) leave origin untouched.
- (e) Unchanged behavior: `revoked`, `revocation_reason`, retain-before-offer (`NativeRecovery` keeps the final), post-revoke no-offer (`begin_offer → None`) / no-settlement (`ack → IGNORED`), `close()` semantics, `EnqueueOutcome`/`AckOutcome` shapes, END_REASONS validation (`ValueError` on unknown reason — raised BEFORE any state write, so a bad-reason call does not set origin).
- (f) `timeout 300 .venv/bin/pytest tests/test_editor_offer_queue.py -q` → all green (existing + new); `git diff --name-only` == the two files. No public schema/wire change (internal contract only — no new fields on any frame).

## User Persona

**Target User**: The P1.M1.T2.S2 implementer (owner-pump fix: "only terminate on a queue SELF-revocation; a revocation made by native_lost must leave the session DRAINING") — they need the queue to say *who* revoked, not just *why*. And the end user who loses an in-flight utterance on target loss today.

**Use Case**: Owner sends `lost` mid-utterance → `native_lost` → `q.revoke("target_lost")` → origin `external` → S2's pump keeps the session in DRAINING → the in-flight final lands in recovery → `ended(target_lost, recoverable:true)`. Contrast: ACK deadline expires → `check_deadline` → origin `queue_fault` → the pump terminates immediately (correct — the screen state can't be trusted).

**Pain Points**: BUG-002's root ambiguity — the pump can't distinguish self-fault from intentional revocation because reason strings collide on `"timeout"` and `Stage.DRAINING` alone is insufficient (graceful stop can have a delivery fault while draining).

## Why

- **The arch note mandates exactly this shape** (native_lifecycle.md L10): "Give the queue an explicit first-revocation origin (`queue_fault` vs `external`, internal contract only); record it atomically with the reason. Keep unannotated `revoke(reason)` for lifecycle callers (loss/cancel/settle); internal queue errors use the queue-fault path. Later revokes must not rewrite origin/reason. Do not add protocol fields or modify retain/ACK/attempted-write semantics."
- **Minimal, surgical, unblocks S2 without touching the pump**: the queue is a lock-free leaf called under the daemon's `_lock`; adding provenance here is a pure additive state change with no wire/schema effect. S2 then reads `q.revocation_origin == "queue_fault"` in `step()`.
- **Atomically with the reason**: if origin were a separate setter, a revoke could land with a reason but no origin → the pump would see an ambiguous state (the exact bug class we're closing). One `_revoke(reason, origin)` write under the same call = no window.
- **Precedence preserved**: the arch note (L12) says "preserve … the precedence of an existing queue fault" — a queue that already self-revoked keeps `queue_fault` even if `native_lost` calls `revoke()` afterwards (sticky first-write gives this for free).

## What

Add provenance to OfferQueue. No daemon edits (S2), no wire changes, no retain/ACK/write-semantics changes.

### The contract (exact)

```python
class RevocationOrigin(str, enum.Enum):   # or module string constants — keep it internal
    QUEUE_FAULT = "queue_fault"   # the queue revoked ITSELF: invalid/overflow enqueue, invalid offer
                                   # event, failed/uncertain write, invalid/stale ACK, expired ACK deadline
    EXTERNAL = "external"          # a lifecycle caller invoked revoke(reason): loss / cancel / settle /
                                   # pump lease loss ("timeout") — intentional, not a delivery fault

# OfferQueue
def revoke(self, reason: str) -> str | None        # UNCHANGED signature → origin = EXTERNAL
def _revoke_fault(self, reason: str) -> str | None  # NEW private → origin = QUEUE_FAULT
def _revoke(self, reason: str, origin: RevocationOrigin) -> str | None   # NEW core; the ONLY writer
@property
def revocation_origin(self) -> RevocationOrigin | None   # NEW read-only
```

### Success Criteria

- [ ] `revocation_origin` is `None` on a fresh queue; `"queue_fault"` after any internal fault; `"external"` after any lifecycle `revoke()`.
- [ ] Both `"timeout"` paths are distinguishable: `check_deadline(now ≥ deadline)` → `("timeout", queue_fault)`; `revoke("timeout")` → `("timeout", external)`.
- [ ] All 8 internal `self.revoke(...)` call sites route via `_revoke_fault` (grep: zero bare `self.revoke(` left inside the class).
- [ ] Sticky: a second `revoke()`/fault never changes `revocation_reason` or `revocation_origin`; returns `None` / is inert.
- [ ] Unknown reason still raises `ValueError` and leaves `revoked=False`, origin `None` (validate before write).
- [ ] Retained finals survive every revocation origin exactly as before (`NativeRecovery` retains; `possibly_applied` preserved); `close()` still blocks enqueue.
- [ ] `tests/test_editor_offer_queue.py` green (existing + new); only the two files change.

## All Needed Context

### Context Completeness Check

_Pass._ The queue's full state block (:244-263), every internal revoke site with line numbers (:316/:319/:342/:354/:368/:374/:385/:394), the public `revoke` body (:400-414), the three daemon lifecycle callers (daemon.py:4103 `"timeout"`, :4140 `"cancelled"`, :4173 loss reason), the existing test fakes (`Clock`, `mk()`, `applied()`), and the sibling boundary (S2 owns `step()`/pump; T1.S1 owns prompt fitting) are all verified. Pure unit tests; no sockets/recorder/editor.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/native_lifecycle.md
  why: §BUG-002 L9-10 — the provenance contract verbatim (origin recorded atomically with the
       reason; unannotated revoke for lifecycle; queue-fault path for internal errors; later
       revokes never rewrite; NO protocol fields; retain/ACK/write semantics untouched). L11 —
       how S2 consumes it (restrict fail-fast to a current, token-matched queue fault).
  critical: "Do not modify retain/ACK/attempted-write semantics; no protocol fields (L10)."

- file: voice_typing/editor_session.py
  why: OfferQueue @213; __init__ state @244-263 (self._revoked=False, self._reason=None — add
        self._origin=None alongside); internal revoke sites @316 (enqueue oversize/invalid),
        @319 (overflow), @342 (begin_offer ProtocolError), @354 (finish_offer failed write),
        @368/:374/:385 (ack malformed / foreign id / stale seq), @394 (check_deadline "timeout");
        public revoke @400-414 (validates END_REASONS → raises ValueError; sticky first-reason).
  pattern: "Keep `revoke`'s docstring + signature byte-identical in behavior; route its body
            through `self._revoke(reason, RevocationOrigin.EXTERNAL)`. Replace each internal
            `self.revoke(x)` with `self._revoke_fault(x)` (x is already a valid END_REASONS code)."
  gotcha: "`revoke()` raises ValueError on an unknown reason — the validation must stay BEFORE
           any state write so a bad call cannot leave origin set. `_revoke` is the single writer."

- file: voice_typing/daemon.py
  why: The three lifecycle call sites: :4103 `q.revoke(\"timeout\")` (settle deadline — EXTERNAL
        per the contract: lifecycle caller), :4140 `q.revoke(\"cancelled\")`, :4173 `q.revoke(reason)`
        (native_lost, before the drain). These stay UNCHANGED (unannotated revoke → external).
        :574 is S2's pump line — DO NOT touch.
  critical: "No daemon edits in S1. The settle-deadline 'timeout' at :4103 is deliberately
            external: it is the caller's timer deciding to end, not a delivery fault (arch L11
            scopes fail-fast to 'failures discovered by finish_offer or check_deadline')."

- file: tests/test_editor_offer_queue.py
  why: Existing fakes: `Clock` (fake monotonic, `.advance()`), `mk() -> (queue, recovery, clock)`,
        `applied(seq)`. Existing tests pin sticky reason (`test_revoke_is_sticky_and_close_
        blocks_enqueue` :189-195), deadline revoke (:127), failed write (:141), overflow (:158),
        oversize (:175). Extend those with origin asserts; add the external-timeout + stickiness
        + retention cases.
  pattern: "Mirror the existing `q, recovery, clock = mk()` style; assert `q.revocation_origin`
            alongside `q.revocation_reason`."
```

### Current / Desired tree

```bash
voice_typing/editor_session.py     # ← EDIT: +RevocationOrigin, +_origin state, +_revoke core,
                                   #   +_revoke_fault, +revocation_origin property; 8 internal sites
                                   #   → _revoke_fault; docstrings. revoke(reason) unchanged externally.
tests/test_editor_offer_queue.py   # ← EDIT: +origin asserts on existing fault tests; +external-timeout,
                                   #   stickiness, retention tests.
# daemon.py — S2's. session_recovery.py — untouched. No wire/schema change.
```

### Known Gotchas

```python
# CRITICAL #1 — ATOMIC WRITE. `_revoke(reason, origin)` sets _revoked/_reason/_origin in ONE
# call (under the caller's daemon _lock — the queue is a lock-free leaf). Never a separate
# `set_origin()`: a revoke with a reason but no origin is exactly the ambiguity BUG-002 is about.

# CRITICAL #2 — VALIDATE BEFORE WRITE. Keep `if reason not in END_REASONS: raise ValueError`
# as the FIRST statement of _revoke (before the sticky check and before any state write), so an
# unknown-reason call leaves revoked=False and origin=None — a rejected call must not leave a
# half-recorded provenance. Test it.

# CRITICAL #3 — ALL 8 INTERNAL SITES USE _revoke_fault. Gate: `grep -c "self\.revoke(" editor_session.py`
# inside the OfferQueue class == 0 (only `self._revoke(` / `self._revoke_fault(` remain). Miss one
# and that fault path reports `external`, re-opening the ambiguity for S2.

# CRITICAL #4 — THE SETTLE-DEADLINE "timeout" (daemon.py:4103) IS EXTERNAL. It is the caller's
# lifecycle timer ending the session, not the queue's own ACK deadline. Only `check_deadline`
# (the queue-owned ACK deadline) is a queue_fault. Don't "fix" daemon.py:4103.

# CRITICAL #5 — STICKY ORIGIN, NOT JUST STICKY REASON. After a fault (queue_fault), a later
# lifecycle `revoke()` must NOT flip origin to external (precedence of an existing queue fault —
# arch L12), and vice versa. Later faults on a revoked queue are inert (check_deadline returns
# False; ack returns IGNORED) — they never reach _revoke; assert origin unchanged either way.

# GOTCHA #6 — NO WIRE/SCHEMA CHANGE. Do not add `origin` to any frame/event/ACK or to
# `OfferAttempt`; `revocation_origin` is a Python property only (internal contract).

# GOTCHA #7 — FULL PATHS + timeout (AGENTS.md): `timeout 300 .venv/bin/pytest
# tests/test_editor_offer_queue.py -q`. Fake clock + in-memory NativeRecovery; no sockets/
# threads/daemon import (the test file's header already guarantees this — keep it that way).
```

## Implementation Blueprint

### Data models and structure

```python
class RevocationOrigin(str, enum.Enum):
    QUEUE_FAULT = "queue_fault"
    EXTERNAL = "external"

# __init__: self._origin: RevocationOrigin | None = None   (next to self._reason)

def _revoke(self, reason: str, origin: RevocationOrigin) -> str | None:
    if reason not in END_REASONS:          # CRITICAL #2: validate first
        raise ValueError("unknown end reason")
    if self._revoked:                      # sticky: first reason AND origin win
        return None
    self._revoked = True
    self._reason = reason
    self._origin = origin                  # CRITICAL #1: atomic with the reason
    return reason

def _revoke_fault(self, reason: str) -> str | None:   # internal errors only
    return self._revoke(reason, RevocationOrigin.QUEUE_FAULT)

def revoke(self, reason: str) -> str | None:         # UNCHANGED signature; lifecycle callers
    return self._revoke(reason, RevocationOrigin.EXTERNAL)

@property
def revocation_origin(self) -> RevocationOrigin | None:
    return self._origin
```

### Tasks

```yaml
Task 1: EDIT voice_typing/editor_session.py — types + state + core
  - Add `RevocationOrigin` (str Enum) near the other module constants (after ACK_TIMEOUT_S/MAX_UNSETTLED).
  - __init__: add `self._origin: RevocationOrigin | None = None` after `self._reason`.
  - Add `_revoke`, `_revoke_fault`, and the `revocation_origin` property (blueprint above).
  - Re-point `revoke()`'s body to `self._revoke(reason, RevocationOrigin.EXTERNAL)`; keep its
    docstring, extend it: "Lifecycle callers (loss/cancel/settle/pump lease) → origin EXTERNAL."
Task 2: EDIT voice_typing/editor_session.py — route the 8 internal sites to `_revoke_fault`
  (:316, :319, :342, :354, :368, :374, :385, :394). Each `self.revoke(X)` → `self._revoke_fault(X)`.
  Gate: no `self.revoke(` remains inside the class. Mode A docstrings: the property ("None until
  the first revocation; queue_fault = the queue revoked itself …; external = a lifecycle caller …;
  recorded atomically with the sticky reason; later revokes never rewrite either") and the
  caller-lock/first-write rule ("OfferQueue is a lock-free leaf; every revoke path runs under the
  caller's daemon _lock; the first revocation's reason+origin are written together and win").
Task 3: EDIT tests/test_editor_offer_queue.py — coverage
  - Extend existing fault tests with `assert q.revocation_origin == "queue_fault"` (deadline :127,
    failed write :141, overflow :158, oversize :175; add for ack malformed/foreign/stale via
    `applied(seq, OTHER_ID)`, a non-validated dict, a never-offered seq).
  - New: `test_ack_deadline_timeout_is_queue_fault` (check_deadline at deadline → reason "timeout",
    origin queue_fault); `test_lifecycle_timeout_is_external` (`q.revoke("timeout")` → "timeout",
    external — the disambiguation); `test_origin_is_sticky_first_wins` (fault then revoke → stays
    queue_fault; revoke then fault → stays external; later calls return None / inert);
    `test_unknown_reason_raises_and_records_nothing`; `test_retained_finals_survive_revocation`
    (both origins: enqueue → revoke → the final is still in `recovery` with possibly_applied intact;
    post-revoke enqueue → REVOKED retained-only; begin_offer None; ack IGNORED);
    `test_fresh_queue_has_no_origin`.
Task 4: VALIDATE (Loop). Commit msg if asked: "P1.M1.T2.S1: OfferQueue first-revocation origin
  (queue_fault | external) recorded atomically with the sticky reason — unblocks BUG-002 pump fix".
```

### Integration Points

```yaml
DOWNSTREAM — P1.M1.T2.S2 (retain the fenced loss final without ending the owner early): reads
  `q.revocation_origin == "queue_fault"` (and token match) in _NativeSession.step to restrict
  fail-fast termination; external revocations (native_lost/lease/settle) keep DRAINING. S1 provides
  the provenance; S2 provides the pump behavior + production-pump tests.
UNCHANGED: daemon.py call sites (:4103/:4140/:4173 — unannotated revoke → external by contract);
  session_recovery.py; wire frames; OfferAttempt; END_REASONS; EnqueueOutcome/AckOutcome.
SIBLING — P1.M1.T1.S1 (parallel, prompt fitting): disjoint files (prompt_engine.py).
```

## Validation Loop

```bash
cd /home/dustin/projects/voice-typing
# L1 static:
.venv/bin/python - <<'PY'
from voice_typing.editor_session import OfferQueue, RevocationOrigin
from voice_typing.session_recovery import NativeRecovery
q = OfferQueue("0f8e7c2a-1b3d-4e5f-8a9b-0c1d2e3f4a5b", NativeRecovery(clock=lambda: 0.0), clock=lambda: 0.0)
assert q.revocation_origin is None and q.revocation_reason is None
assert q.revoke("timeout") == "timeout" and q.revocation_origin == RevocationOrigin.EXTERNAL
assert q.revocation_origin == "external"
print("L1 PASS")
PY
# gate: no bare internal revoke left
awk '/^class OfferQueue/,0' voice_typing/editor_session.py | grep -c "self\.revoke(" ; # expect 0
# L2 suite:
timeout 300 .venv/bin/pytest tests/test_editor_offer_queue.py -q 2>&1 | tail -2          # all pass
timeout 300 .venv/bin/pytest tests/test_editor_offer_queue.py -k "origin or timeout or sticky or retained" -q 2>&1 | tail -2
# L3 scope + no-wire:
git diff --name-only | grep -vE 'editor_session.py|test_editor_offer_queue.py' && echo "L3 FAIL" || echo "L3 PASS"
git diff --quiet voice_typing/daemon.py voice_typing/session_recovery.py && echo "L3 PASS (daemon/recovery untouched)"
git diff voice_typing/editor_session.py | grep -E '^\+.*(event\(\)|"origin"|origin=)' && echo "L3 CHECK: wire touched?" || echo "L3 PASS (no wire field added)"
```

## Final Validation Checklist

- [ ] L1: fresh queue origin None; lifecycle revoke → external; enum importable.
- [ ] Gate: zero `self.revoke(` inside OfferQueue (all 8 sites → `_revoke_fault`).
- [ ] L2: full test_editor_offer_queue.py green; new origin/timeout/sticky/retained tests green.
- [ ] L3: only the two files changed; daemon.py + session_recovery.py untouched; no wire field added.
- [ ] Both `"timeout"` origins distinguishable (check_deadline → queue_fault; revoke("timeout") → external).
- [ ] Sticky reason AND origin; unknown reason raises before any write; retention/ACK/write semantics unchanged.

## Anti-Patterns

- ❌ Don't add a separate `set_origin()`/second write — origin must land atomically with the reason (CRITICAL #1).
- ❌ Don't write state before validating the reason (CRITICAL #2).
- ❌ Don't leave any internal `self.revoke(` un-routed (CRITICAL #3), and don't "fix" daemon.py:4103's external timeout (CRITICAL #4).
- ❌ Don't let a later revoke/fault rewrite origin (CRITICAL #5).
- ❌ Don't add a wire/protocol/`OfferAttempt` field or touch retain/ACK/write semantics (CRITICAL from arch L10; GOTCHA #6).
- ❌ Don't edit daemon.py (S2) or prompt_engine.py (T1.S1).
- ❌ No bare pytest; `timeout 300` + `.venv/bin/pytest` (GOTCHA #7).

## Confidence Score

**9.5/10** — a pure additive state change on a lock-free leaf with all 8 internal sites and 3 lifecycle callers enumerated verbatim, the arch-note contract specifying the exact shape, and the existing test file providing ready fakes (`Clock`, `mk()`, `applied()`). The −0.5 is only the mechanical risk of missing one of the 8 sites — mitigated by the awk gate (zero `self.revoke(` inside the class) and the per-path origin asserts.

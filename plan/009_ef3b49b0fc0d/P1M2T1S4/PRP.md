# PRP — P1.M2.T1.S4: Splice and verify one undoable Pi final

## Goal

**Feature Goal**: Implement the **verified splice** behind `onOffer`: in **one synchronous UI turn**
re-check the pinned checkpoint (S3), compute §C padding from the adjacent Unicode scalars (shared
vectors), make **exactly one `insertTextAtCursor` call** (one undo snapshot), **verify the exact
entire text and resulting caret** by read-back, advance the checkpoint once, refresh rendering, and
only then **`ack(seq)`**. Unsplicable payloads are **refused before any mutation**; any mismatch,
exception or lost liveness **revokes** — no second attempt, no whole-buffer `setText`, no simulated
paste, no neighbour replacement, no compensating rewrite. Proven with a mock editor fixture
(undo stack + Unicode) and mocked wire/mutation failures — never a desktop/PTY.

**Deliverable** (2 new TS modules + 1 test + 2 small edits):
1. `integrations/pi/src/splice.ts` — pure `splicePadding` (code-point mirror of Python
   `splice_padding`), `isInsertableExactly`, `utf16Len`, `planSplice`, and the operation
   `applySplice(editor, guard, offer, deps) -> SpliceOutcome`.
2. `integrations/pi/test/mock-editor.ts` — reusable editor fixture: lines/cursor (UTF-16 cols),
   change counter, ONE undo snapshot per programmatic op, call counters, `setText` that fails the test.
3. `integrations/pi/test/splice.test.ts` — the contract matrix (below); appended to `package.json`'s
   explicit `node --test` file list.
4. `integrations/pi/session.ts` — minimal edit: `onOffer` → `applySplice(...)` with the S3 guard.
5. `integrations/pi/README.md` — Mode A: "Splice verification — one undoable final" (undo,
   uncertainty, no replay, the verification interface).

**Success Definition**:
- (a) An applied offer = exactly ONE `insertTextAtCursor(left_pad + text + right_pad)`; read-back of
  `getLines().join("\n")` and `getCursor()` equals the prediction exactly (UTF-16 col math incl.
  astral/combining cases); the checkpoint is advanced exactly once; `requestRender()` precedes a
  single `ack(seq)`.
- (b) Refusals BEFORE mutation: text with CR/LF/TAB/other C0–C1 controls, lone surrogates, or
  U+2028/2029 ⇒ zero editor calls, visible warning, `lost()`; empty text ⇒ zero edits + ack
  (zero-diff).
- (c) Uncertainty revokes: thrown mutation, read-back text/caret mismatch, failed re-pin, or
  `ack()` returning false ⇒ no retry, no `setText`, no undo/compensation; ONE concise warning.
- (d) Padding matches ALL 18 `kind:"pad"` vectors in `tests/fixtures/editor_v1.json`.
- (e) `timeout 120 npx tsc --noEmit` clean; `timeout 180 npm test` green (S1/S2 suites untouched +
  S3's); only `integrations/pi/**` changes.

## User Persona

**Target User**: the Pi operator using opt-in contextual dictation; downstream S5 (editor-local
actions/install) and T10c real-editor qualification (P1.M2.T3.S2).
**Use Case**: a final arrives → the words appear at the pinned caret with correct spacing, as one
undo step; anything unexpected stops delivery before text can land in the wrong place.
**Pain Points Addressed**: sentence-end rewrites via `setText`; caret jumps; un-undoable dictation;
ACKs that claim delivery the editor never performed.

## Why

- **Architecture mandate** (editor_apis.md § Pi): "Precompute and verify the full predicted text and
  caret for `insertTextAtCursor()`. Source calls one undo snapshot and normalizes CR and tabs;
  test/refuse payloads the primitive cannot insert exactly before any mutation. Preserve prefix and
  suffix, refresh rendering, only then send ACK… A mismatch or uncertainty revokes, never attempts a
  compensating rewrite." Plus: "Compare and splice in one synchronous UI turn."
- **PRD §4.8.1 C**: ownership-bounded edits, the padding rule, zero identical edits, `applied` only
  for a verified edit, no control bytes/tabs/newlines as input, no fallback to typing/paste.
- **S2 made `ack` the verified-edit hook**: "callable ONLY by S4 after a verified native edit… never
  auto-ACKs, never resends"; the 5 s ACK deadline starts at offer write.
- **S3's checkpoint exists to be spliced against**: "only S4's own verified edit advances the
  checkpoint, once"; the own-mutation bracket is the sole exemption from self-revocation.

## What

### The splice contract (normative)

```ts
export type SpliceOutcome =
  | { kind: "applied"; seq: number; caret: { line: number; col: number } }
  | { kind: "zero_diff"; seq: number }                       // empty text: no edit, ack
  | { kind: "refused"; seq: number; reason: RefusalReason }  // BEFORE mutation; lost()
  | { kind: "uncertain"; seq: number; reason: string }       // after/around mutation; revoke, no ack
  | { kind: "revoked"; seq: number };                        // checkpoint not live at offer time
export type RefusalReason = "not_insertable" | "caret_out_of_range" | "re_pin_failed";
export interface SpliceDeps { requestRender(): void; warn(msg: string): void }
```

**Padding** (`splicePadding(before, text, after) -> [left, right]`): mirror
`voice_typing/editor_protocol.py:splice_padding` exactly — `before` = full pre-caret text (lines
joined with `"\n"`), `after` = full post-caret text; per CODE POINT (`Array.from`), whitespace =
`\p{White_Space}` **or** U+001C–U+001F (Python `str.isspace`), openers `"([{"` suppress the left
pad, closers `)]},.!?;:` suppress the right pad, empty text ⇒ no pads. Never `/\s/` (U+FEFF trap),
never UTF-16 units (surrogate trap).

**Insertability** (`isInsertableExactly(text)`): false for any code point in U+0000–U+001F,
U+007F–U+009F, U+2028/U+2029, or a lone surrogate — the editor normalizes/splits on these, so an
exact landing is impossible. No NFC/NFD folding anywhere: comparison is code-point exact.

**Plan** (`planSplice(lines, caret, text)`): caret must address an existing line/col; payload =
`left + text + right`; predicted line = `line.slice(0,col) + payload + line.slice(col)` (line count
unchanged); predicted caret = `{line, col + utf16Len(payload)}`.

**Operation** (`applySplice`, one synchronous turn, no awaits):
1. `guard.assertLive()` / `isCheckpointLive(editor, cp)` fails ⇒ `revoked` (no editor call, no ack;
   the revoke already sent `lost()`).
2. Empty text ⇒ `zero_diff` → `ack(seq)`; no mutation, no re-pin.
3. Not insertable / caret out of range ⇒ `refused` → `deps.warn(...)`, `guard.revoke("…")`
   (→ `client.lost()`); NO mutation, NO ack.
4. `guard.beginOwnMutation()`; **one** `editor.insertTextAtCursor(payload)` (catch → fall through
   to read-back, which alone decides).
5. Read `getLines()`/`getCursor()`; compare entire joined text AND caret to the prediction (also
   compare prefix/suffix separately for the diagnostic string).
6. Exact match ⇒ `guard.pin()` once (revision+caret advanced; local — no socket write); a failed
   re-pin ⇒ `uncertain("re_pin_failed")`. Any mismatch/exception ⇒ `uncertain`.
7. `guard.endOwnMutation()`; on `uncertain`: `deps.warn(...)`, `guard.revoke("uncertain")`, return
   — text stays as-is, no undo, no retry, no ack.
8. `deps.requestRender()`; `ok = client.ack(seq)`; `false` ⇒ `deps.warn(...)`,
   `guard.revoke("client_lost")` (edit verified, daemon unconvinced; daemon retains recovery).

### Success Criteria

- [ ] `src/splice.ts` exports the contract above with docstrings (undo, uncertainty, no replay).
- [ ] All 18 fixture pad vectors pass through `splicePadding`; Unicode caret math pinned
      (`"Zoë — naïve 日本語 🫡"` → 36 units; combining marks not folded).
- [ ] Fixture tests: one insert call per applied offer; one undo entry; `undo()` restores exact
      pre-splice text+caret with neighbours intact; two offers ⇒ two undo entries; `setText` never
      called (fixture throws); zero editor calls on refused/revoked/zero_diff.
- [ ] Failure matrix: thrown mutation + matching read-back ⇒ `applied`; thrown + mismatch ⇒
      `uncertain`; caret drift ⇒ `uncertain`; `ack()` false ⇒ one warning + revoke, no second ack.
- [ ] `session.ts` routes `onOffer` through `applySplice` with the S3 guard; Start/Stop paths untouched.
- [ ] README section present; `tsc --noEmit` clean; `npm test` green; only `integrations/pi/**` changed.

## All Needed Context

### Context Completeness Check

_Pass._ The primitive's semantics (undo, caret, render, onChange), the S1/S2/S3 seams by name, the
padding oracle and its JS traps, the refusal classification, the ordering law, the fixture path,
the test-runner convention and the failure matrix are all pinned below and in the research note.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S4/research/pi_splice_seam.md
  why: "§1 primitive semantics; §2 S1 own-mutation seam; §3 S2 ack/lost surface (ack only for the
        outstanding seq; 5 s deadline; no non-terminal 'refused' reply); §4 S3 guard contract;
        §5 padding oracle + JS mirror traps + fixture path; §6 conventions."
- docfile: plan/009_ef3b49b0fc0d/architecture/editor_apis.md
  why: "§ Pi — precompute/verify full text+caret; one undo snapshot; CR/tab normalization ⇒ refuse
        uninsertable payloads before mutation; preserve prefix/suffix; render THEN ack; mismatch ⇒
        revoke, never compensate; one synchronous UI turn; no simulated paste / private internals."
- docfile: plan/008_a47116bb2b79/architecture/pi_seam_proof.md
  why: "Findings 1-3: insertTextAtCursor caret = end-of-insert; setText caret = end-of-buffer;
        requestRender suffices; onChange once per op. #2 Unicode round-trip (36 UTF-16 units)."
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S3/PRP.md
  why: "The in-flight contract consumed: TargetGuard {pin, revoke, assertLive, beginOwnMutation,
        endOwnMutation}, TargetCheckpoint, isCheckpointLive; 'S4 re-pins once after its verified
        edit'; own-mutation is the only exemption from self-revocation."
- docfile: plan/009_ef3b49b0fc0d/P1M2T1S2/PRP.md
  why: "Gotcha #3: ack(seq) is the verified-edit hook — outstanding seq only, never auto, never
        resent; 5 s deadline from offer write ⇒ loss. docs/client-api.md callback contract."
- file: voice_typing/editor_protocol.py            # READ-ONLY oracle
  why: "splice_padding (:425-441), OPEN_DELIMITERS/CLOSE_PUNCTUATION (:207-208), _is_ws (:420)."
- file: tests/fixtures/editor_v1.json              # READ-ONLY shared vectors (18 pad cases)
- file: .pi/extensions/voice-editor.ts             # LAB-ONLY reference; never import
  why: ":140-151 getLines/getCursor/insertTextAtCursor usage; :161 tui.requestRender(); :177 setText (forbidden)."
- file: integrations/pi/native-client.ts           # S2 — READ
  why: "onOffer({seq,text}) :68; ack(seq):boolean :210; lost() :203; ACK_DEADLINE_S :370."
- file: integrations/pi/editor.ts                  # S1 — READ
  why: "_ownMutation bracket :80/:98/:151-158; observer chained ahead of the app's onChange."
- file: integrations/pi/session.ts                 # S2 (+S3 in flight) — EDIT minimally
- file: integrations/pi/package.json               # EDIT: append test/splice.test.ts to the "test" list
- file: PRD.md                                     # §4.8.1 C (edit semantics, padding, ACK laws)
```

### Current Codebase tree (relevant slice)

```bash
integrations/pi/
├── index.ts editor.ts                 # S1 (landed) — READ
├── protocol.ts native-client.ts net-transport.ts session.ts   # S2 (landed); session.ts EDIT
├── src/target.ts src/guard.ts         # S3 (in flight) — READ/consume
├── test/{wrapper,smoke,protocol,client,net-transport}.test.ts mock-peer.mjs
├── docs/client-api.md  README.md package.json
tests/fixtures/editor_v1.json          # shared vectors (read-only)
```

### Desired Codebase tree with files to be added and responsibility of file

```bash
integrations/pi/
├── src/splice.ts        # NEW — splicePadding, isInsertableExactly, utf16Len, planSplice, applySplice
├── test/mock-editor.ts  # NEW — editor fixture (UTF-16 cols, undo stack, call counters, setText throws)
├── test/splice.test.ts  # NEW — vectors, Unicode/caret, undo adjacency, failure matrix, session wiring
├── session.ts           # EDIT — onOffer → applySplice (minimal)
├── package.json         # EDIT — test list += test/splice.test.ts
└── README.md            # EDIT — Mode A: undo / uncertainty / no replay / interface
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — ORDER IS THE LAW: assertLive → plan/refuse → ONE insertTextAtCursor → read-back
#   verify → re-pin once → endOwnMutation → requestRender → ack(seq). Ack is LAST and exactly once.
# CRITICAL #2 — NEVER A SECOND ATTEMPT. On any uncertainty: no retry, no setText, no undo, no
#   compensating rewrite. The text stays as-is; the daemon retains recoverable recognition
#   (P1.M1.T4.S1) and the operator recovers via `voicectl session` (P1.M1.T5).
# CRITICAL #3 — REFUSE BEFORE MUTATION. Controls/CR/LF/TAB/lone surrogates/U+2028-9 can never land
#   exactly (the editor normalizes/splits them) — zero editor calls, lost(). Never "clean up" the
#   payload adapter-side (that would be neighbour replacement by another name).
# CRITICAL #4 — READ-BACK IS THE ONLY TRUTH. A thrown mutation whose read-back EXACTLY matches the
#   prediction is `applied` (ack); a successful call whose read-back differs is `uncertain`. Never
#   fold NFC/NFD or case; compare code points and the UTF-16 caret exactly.
# CRITICAL #5 — JS MIRROR TRAPS. Whitespace = \p{White_Space} OR 0x1C-0x1F (Python isspace); NOT
#   /\s/ (U+FEFF). Iterate code points (Array.from), never UTF-16 units. The fixture is the oracle:
#   a divergence is fixed in the TS, never in tests/fixtures/editor_v1.json.
# CRITICAL #6 — OWN-MUTATION BRACKET. The insert AND the re-pin run inside guard.begin/endOwnMutation
#   (S1 suppresses the observer; S3 exempts it from self-revocation). Anything observed outside the
#   bracket is external and revokes — never "heal" by re-pinning over a mismatch.
# CRITICAL #7 — ONE UNDO STEP. Exactly one insertTextAtCursor per final (atomic for undo). setText
#   moves the caret to end-of-buffer and is whole-buffer — forbidden; the fixture makes it throw.
# GOTCHA #8 — ACK IS OUTSTANDING-SEQ ONLY (S2): ack(false) ⇒ warn + revoke, never a second ack.
#   grep native-client.ts/protocol.ts for a non-terminal 'refused' reply first; none found ⇒ an
#   unsplicable offer maps to lost().
# GOTCHA #9 — TEST RUNNER: package.json "test" is an explicit `node --test` file list — append the
#   new file or npm test silently skips it. Tests run .ts directly: erasable TS only (no enums,
#   parameter properties). Node built-ins only; no PTY/desktop/daemon in unit tests.
# GOTCHA #10 — FIXTURE PATH from integrations/pi/test/: ../../../tests/fixtures/editor_v1.json
#   (verify: `ls ../../tests/fixtures/editor_v1.json` from integrations/pi).
```

## Implementation Blueprint

### Data models and structure

See "The splice contract". No protocol/schema changes; no new wire messages; no config.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: VERIFY SEAMS. integrations/pi/src/guard.ts exports TargetGuard (pin/revoke/assertLive/
  beginOwnMutation/endOwnMutation) and isCheckpointLive; native-client ack(seq):boolean exists.
  Absent ⇒ S3/S2 not landed: STOP and report (do not re-implement a guard).

Task 1: CREATE test/mock-editor.ts (fixture).
  - State: lines[], cursor{line,col}, revision, undo: snapshot[] (one push per programmatic op),
    calls {insert, setText}; onChange hook (suppressed by a flag the test sets).
  - insertTextAtCursor(text): pi-tui semantics — refuses/misbehaves on "\n"/"\t"/"\r" by splitting
    or spacing (so a non-refused control would visibly desync), caret = end-of-insert, one snapshot.
  - getLines() returns a COPY; getCursor() returns {line,col}; setText() throws "forbidden";
    undo() restores the last snapshot.

Task 2: CREATE test/splice.test.ts (RED).
  - Load the fixture JSON; for every case with kind==="pad" assert splicePadding(before,text,after)
    equals expect. Add trap cases: before ending in "\u001c" (no left pad), "\ufeff" (LEFT pad),
    astral neighbour "🫡" (left pad), opener/closer suppression.
  - Unicode/caret: "Zoë — naïve 日本語 🫡" inserted at {0,0} → caret {0,36}; combining "e\u0301"
    vs "\u00e9" is a MISMATCH (uncertain) — never folded.
  - Undo adjacency: user-typed prefix + splice → undo() restores exact pre-splice text+caret;
    two offers → two snapshots; exactly one insert call per applied; zero calls on refused/revoked/
    zero_diff/uncertain-before-mutation; setText never called.
  - Failure matrix: thrown insert + exact read-back → applied+ack; thrown + mismatch → uncertain,
    no ack, no undo; caret drift after insert → uncertain; ack() false → one warn + revoke, ack
    called once; guard not live → revoked, zero editor calls; not-insertable texts (each class) →
    refused, zero editor calls, lost(); "" → zero_diff, ack, no insert.
  - Wiring: a session-level test (mock client from test/mock-peer or a hand-rolled fake) proves
    onOffer runs applySplice with the guard and that ack is called only on applied/zero_diff.
  - RUN (RED): timeout 180 node --test test/splice.test.ts

Task 3: CREATE src/splice.ts (GREEN): the contract above. Docstrings on every export stating undo
  (one insertTextAtCursor = one undo snapshot), uncertainty (read-back mismatch/exception/ack
  refusal ⇒ revoke), no replay (ack exactly once; no retry; recovery via the daemon).

Task 4: EDIT session.ts: in the client callbacks, onOffer: (o) => applySplice(editor, guard, o,
  { requestRender, warn }) — obtain `editor` from the S1 mount instance, `requestRender` from the
  same tui object the lab uses (:161; the public ctx surface the mount already holds), `warn` via
  the extension's public notify surface. No changes to Start/Stop/cancel paths.

Task 5: EDIT package.json ("test" += test/splice.test.ts) and README.md (Mode A): new
  "## Splice verification — one undoable final (P1.M2.T1.S4)" under the client section: undo;
  uncertainty; no replay; refusal classes; the SpliceOutcome interface; explicit note that
  real-editor Undo qualification is T10c (P1.M2.T3.S2), not this fixture.

Task 6: VALIDATE (below). If committed: "P1.M2.T1.S4: splice and verify one undoable Pi final
  (one insertTextAtCursor, exact read-back, checkpoint advance once, ack last; refuse before
  mutation, revoke on uncertainty, no replay)".
```

### Implementation Patterns & Key Details

```ts
// PATTERN — one synchronous turn; the read-back alone decides "applied".
export function applySplice(editor, guard, offer, deps): SpliceOutcome {
  if (!guard.assertLive()) return { kind: "revoked", seq: offer.seq };
  if (offer.text === "") { guard.ack(offer.seq); return { kind: "zero_diff", seq: offer.seq }; }
  const plan = planSplice(editor.getLines(), editor.getCursor(), offer.text);
  if (!plan.ok) { deps.warn(`voice: not inserted (${plan.reason})`); guard.revoke(plan.reason); return { kind: "refused", ... }; }
  guard.beginOwnMutation();
  let threw = false;
  try { editor.insertTextAtCursor(plan.payload); } catch { threw = true; }
  let exact = false;
  try { exact = editor.getLines().join("\n") === plan.text && sameCaret(editor.getCursor(), plan.caret); } catch {}
  if (!exact || !guard.pin().ok) { guard.endOwnMutation(); deps.warn("voice: splice unverified — delivery stopped"); guard.revoke("uncertain"); return { kind: "uncertain", ... }; }
  guard.endOwnMutation();
  deps.requestRender();
  if (!guard.ack(offer.seq)) { deps.warn("voice: final could not be acknowledged"); guard.revoke("client_lost"); }
  return { kind: "applied", seq: offer.seq, caret: plan.caret };
}
// GOTCHA — the guard may expose ack via the client; route it so the S3 guard stays the single
// owner of liveness (applySplice takes the client through `guard` or deps — pick what S3 shipped).

// PATTERN — code-point padding (mirror of Python; the fixture is the oracle):
const isWs = (cp: number, ch: string) => (cp >= 0x1c && cp <= 0x1f) || /\p{White_Space}/u.test(ch);
export function splicePadding(before: string, text: string, after: string): [string, string] {
  if (text === "") return ["", ""];
  const b = Array.from(before), a = Array.from(after);
  const left = b.length && !isWs(b.at(-1)!.codePointAt(0)!, b.at(-1)!) && !"([{".includes(b.at(-1)!) ? " " : "";
  const right = a.length && !isWs(a[0].codePointAt(0)!, a[0]) && !")]},.!?;:".includes(a[0]) ? " " : "";
  return [left, right];
}
```

### Integration Points

```yaml
CONSUMES: S3 TargetGuard/isCheckpointLive (own-mutation bracket, one re-pin); S2 onOffer/ack/lost;
  S1 mount instance + tui.requestRender surface; tests/fixtures/editor_v1.json pad vectors.
FEEDS — P1.M2.T1.S5: editor-local Start/Stop/Cancel actions compose with the same guard+splice path.
FEEDS — P1.M2.T3.S2 (T10c): the real-editor Undo/Unicode qualification exercises applySplice as-is.
UNCHANGED: protocol.ts (no new messages), native-client.ts, net-transport.ts, S1 mount composition,
  voice_typing/** (Python oracle untouched), tests/fixtures/editor_v1.json, .pi/** (lab only).
```

## Validation Loop

> Run from `/home/dustin/projects/voice-typing/integrations/pi`. Hermetic (mock editor/client); no
> PTY/desktop/daemon. Functional `timeout` on every command (AGENTS.md).

### Level 1: Syntax & Style

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 120 npx tsc --noEmit                                        # Expected: clean
grep -nE "setText|node:child_process|spawn|exec" src/splice.ts      # Expected: no matches
grep -nE '^import .* from "(?!node:|\./)' -P src/splice.ts          # Expected: no non-builtin imports
```

### Level 2: Unit Tests

```bash
cd /home/dustin/projects/voice-typing/integrations/pi
timeout 180 node --test test/splice.test.ts       # vectors, Unicode, undo adjacency, failure matrix
timeout 180 npm test                              # full package: S1/S2/S3 suites still green
# Expected: all green. A red in an S1/S2/S3 suite ⇒ an additive edit broke it — fix S4's code.
```

### Level 3: Oracle sanity (read-only)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol_vectors.py -q   # oracle unchanged
timeout 30 node -e "const d=require('./tests/fixtures/editor_v1.json');console.log(d.cases.filter(c=>c.kind==='pad').length)"  # 18
```

### Level 4: Scope guard

```bash
cd /home/dustin/projects/voice-typing && git status --short
# Expected: ONLY integrations/pi/** (src/splice.ts, test/mock-editor.ts, test/splice.test.ts,
# session.ts, package.json, README.md). No voice_typing/, no tests/fixtures/, no .pi/.
```

## Final Validation Checklist

### Technical Validation
- [ ] `tsc --noEmit` clean; `node --test test/splice.test.ts` + `npm test` green; only `integrations/pi/**`.
- [ ] No `setText`, no subprocess, no non-builtin imports in `src/splice.ts`; fixture untouched.

### Feature Validation
- [ ] Applied offer = one insert call, exact read-back (text + UTF-16 caret), one re-pin, render, one ack (last).
- [ ] Refusals before mutation with zero editor calls; empty text = zero edits + ack.
- [ ] Uncertainty (throw/mismatch/caret drift/re-pin failure/ack false) ⇒ warn + revoke, no retry/undo/compensation.
- [ ] Padding matches all 18 shared vectors incl. the JS trap cases.

### Code Quality Validation
- [ ] Docstrings on every export (undo, uncertainty, no replay); README section present and honest
      about fixture-vs-real-editor scope; S1/S2/S3 code paths untouched except the `onOffer` wiring.

---

## Anti-Patterns to Avoid

- ❌ Don't `setText` the whole buffer, re-place the caret afterwards, or simulate paste/typing.
- ❌ Don't retry, undo, or rewrite after an uncertain edit — revoke and stop.
- ❌ Don't ack before read-back verification, ack twice, or ack on refusal/uncertainty.
- ❌ Don't "normalize" the payload adapter-side or fold NFC/case in comparisons; refuse instead.
- ❌ Don't use `/\s/` or UTF-16 indexing for padding; don't edit the shared fixture to pass.
- ❌ Don't re-pin over a mismatch or outside the own-mutation bracket; don't resnapshot to "heal".
- ❌ Don't add wire messages, touch `protocol.ts`/`native-client.ts`, or run a desktop/PTY in unit tests.

## Confidence Score

**8/10** — the primitive's semantics are pinned by the seam proof and the lab reference, the S2/S3
surfaces and the padding oracle are verified in-tree with their JS traps named, the ordering law and
failure matrix are quoted from the architecture mandate, and the fixture-based tests need no live
surface. The −2: (a) S3 lands in parallel — the exact liveness/re-pin/ack method shapes may differ
slightly (Task 0 + the "pick what S3 shipped" note cover it); (b) the mock editor models pi-tui's
undo grouping by contract, not by source — real Undo adjacency is T10c's qualification, which the
README states explicitly.

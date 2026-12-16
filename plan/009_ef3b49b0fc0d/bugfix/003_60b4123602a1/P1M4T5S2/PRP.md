---
name: "P1.M4.T5.S2 — Pi extension: vocabulary_profile setting and TS codec field (default frames stay byte-identical)"
description: >
  PRD §4.11 / BUG-005, adapter parity with Neovim (T11a "the same choice from each adapter").
  architecture/personal_vocabulary.md contract 6, Pi half. P1.M4.T5.S1 (commit c1bb61f) already
  shipped the Python/Lua codecs, the Neovim `vocabulary_profile` setting and the 5 new shared
  vectors. This item is the TypeScript mirror: accept the optional field, emit it ONLY when the
  user configured it, record it for the UI status, document it.
---

## Goal

**Feature Goal**: The Pi extension speaks the same `editor-start` wire shape as Neovim for PRD §4.11:
`protocol.ts` accepts an optional string `vocabulary_profile`, and a user-configured
`vocabularyProfile` (alias `vocabulary_profile`) rides the editor-start frame — while a default
(unconfigured) session produces a byte-for-byte identical first frame to today's.

**Deliverable**:
- `integrations/pi/protocol.ts`: optional-string `vocabulary_profile` on `editor-start` (closed schema for every other cmd unchanged).
- `integrations/pi/native-client.ts`: `start({ context, vocabularyProfile? })` adds the key only when set.
- `integrations/pi/session.ts` + `index.ts` + `src/ui/session-state.ts`: the setting is threaded from `VoiceTypingExtensionOptions` to the frame and recorded in the UI session state.
- Tests in `test/protocol.test.ts` (shared vectors, counts fixed) and `test/client.test.ts` (present-only-when-configured).
- Docs: `integrations/pi/README.md` + `docs/client-api.md`.

**Success Definition**: `cd integrations/pi && timeout 300 npm test` and `npm run typecheck` are green; all 5 `vocab` vectors pass through the TS codec; the default editor-start line is string-identical to `{"cmd":"editor-start","version":1,"id":"<uuid>","context":"<ctx>"}\n`; nothing else on the wire changes.

## User Persona

**Target User**: A Pi user who keeps a personal vocabulary (names, jargon) via `voicectl vocab`.
**Use Case**: They selected a profile with `voicectl vocab use linux`, or want this editor to always use `linux` (or `off`) regardless of the saved selection.
**User Journey**: Set `vocabularyProfile: "linux"` in the extension options → press the session `[start]` control → the editor-start frame carries `"vocabulary_profile":"linux"` → the daemon arms with that profile → the indicator/status shows which profile is in effect.
**Pain Points Addressed**: "Neovim can pin a profile, Pi cannot" (adapter parity, acceptance #15 / T11a).

## Why

- PRD §4.11: "Pi and Neovim expose an optional `vocabulary_profile` setting with the same semantics. An explicit session choice wins over the saved choice."
- Contract 6 (architecture/personal_vocabulary.md): adapters emit the field ONLY when configured so default frames stay byte-identical; an OLD daemon answers `invalid_request` to a frame carrying it — document that in both adapter READMEs.
- Daemon side is DONE (P1.M4.T3.S2): precedence at arm = socket `--vocab` > adapter `vocabulary_profile` > saved selection. This item only has to deliver the adapter value to that seam.

## What

1. **Codec** — `validateRequest` accepts `{"cmd":"editor-start","version":1,"id":…,"context":…,"vocabulary_profile":"<any string, even ''>"}`; non-string ⇒ `ProtocolError("invalid_request")` (never coerced); the key on any other cmd ⇒ `invalid_request` (unknown field). No size limit on the field (type-only, like the Python peer); an unknown NAME is the daemon handshake's refusal, not the codec's.
2. **Frame builder** — `NativeSessionClient.start` takes optional `vocabularyProfile?: string`. Emits `vocabulary_profile` iff the value is a non-empty string; `undefined`/`null`/`""` ⇒ key absent. Key order in the JSON: `cmd, version, id, context, vocabulary_profile`.
3. **Setting** — `VoiceTypingExtensionOptions` gains `vocabularyProfile?: string` with documented alias `vocabulary_profile` (camelCase wins when both are set). Non-string or empty ⇒ ONE warning (`ctx.ui.notify`-style warning via the existing notify sink), ignored, dictation keeps working — Neovim parity (integrations/neovim/README.md:455).
4. **UI state** — `SessionUiDetail` gains `vocabularyProfile?: string`; emitted on the `starting` and `listening` transitions when a profile is in effect for this session (omitted otherwise).
5. **Docs** — README wire table + option section; client-api.md `start()` signature and a law line; both state the daemon-version note.

### Success Criteria

- [ ] All 39 request vectors in `tests/fixtures/editor_v1.json` pass through `validateRequest` (incl. `req.start.ok.vocab-profile`, `.vocab-off`, `.vocab-empty`, `req.start.bad.vocab-type`, `.bad.vocab-bool` → `invalid_request`).
- [ ] `protocol.test.ts` count pins updated: 39 request / **83** applicable (was 34/78).
- [ ] `validateRequest({cmd:"stop", id, vocabulary_profile:"x"})` throws `invalid_request` (closed schema outside editor-start).
- [ ] Default `start({context:"x"})` writes EXACTLY `{"cmd":"editor-start","version":1,"id":"<id>","context":"x"}\n` (string equality).
- [ ] `start({context:"x", vocabularyProfile:"linux"})` writes a frame whose parsed JSON has `vocabulary_profile === "linux"`; with `""` the key is absent.
- [ ] `VoiceTypingExtensionOptions.vocabularyProfile`/`vocabulary_profile` reaches the frame; a non-string option warns once and is ignored.
- [ ] `sessionUiDetail().vocabularyProfile === "linux"` after a start with the profile; `undefined` on a default start.
- [ ] README + client-api.md document the option, the semantics (`--vocab` wins, `off` = session opt-out, beats saved `vocab use`), and the old-daemon `invalid_request` consequence.
- [ ] `timeout 300 npm test` (all files) + `timeout 120 npm run typecheck` green; no other test modified except the count pins.

## All Needed Context

### Context Completeness Check

"No Prior Knowledge" test: the implementing agent needs (a) the exact wire contract and its arbiter — given below with file:line; (b) the two TS seams to change — `validateRequest` and `NativeSessionClient.start`; (c) how options flow from `index.ts` into `session.ts` — the `setNotifySink` pattern; (d) the test harness (`makeClient()` rig) — named; (e) the Neovim semantics to mirror — quoted. All present. External research: none needed (Node built-ins only; no library API involved).

### Documentation & References

```yaml
- file: integrations/pi/protocol.ts
  why: THE codec. REQUEST_FIELDS :137 ("editor-start": Set(cmd,version,id,context)); validateRequest editor-start branch :226-260.
  pattern: EVENT_OPTIONAL_FIELDS (~:165) + `rejectUnknown(obj, new Set([...spec, ...optional]))` — the existing OPTIONAL-field idiom; reuse it request-side as REQUEST_OPTIONAL_FIELDS = { "editor-start": new Set(["vocabulary_profile"]) }.
  gotcha: requireStr() already does string + lone-surrogate checks — use it; do NOT add the key to REQUEST_FIELDS (that would make it required-by-set only in appearance and break the "optional" intent elsewhere). Header comment "87 cases; 69 applicable" is stale → "101 cases; 83 applicable".

- file: integrations/pi/native-client.ts
  why: frame builder. `async start(opts: { context: string })` (~:143); the editor-start object literal at ~:187.
  pattern: build the object with a conditional spread AFTER context so JSON.stringify key order is cmd,version,id,context,vocabulary_profile.
  gotcha: _onReply (~:330): an old daemon's {"ok":false,"error":"invalid_request..."} is NOT busy/duplicate_id/"unknown command" ⇒ falls to _revoke("reject:invalid_request") ⇒ onLoss. That is the documented old-daemon behaviour — do NOT special-case or retry it (Failure Law: no fallback).

- file: integrations/pi/session.ts
  why: option threading + UI state. :322 `opts?: { sendContext?: boolean }`; :353 `guard.pin({ sendContext })`; :360 `void c.start({ context: pinned.context })`; :362 `setSessionState("starting")`; :226 `setSessionState("listening", { reason })`.
  pattern: setNotifySink (~:47-56) — module-level setter wired from index.ts. Add setVocabularyProfile(profile: string | undefined) the same way; read it at :360 and put it into both setSessionState details.
  gotcha: setSessionState ignores a same-state/sameReason re-emit — profile is carried as detail, never as its own transition.

- file: integrations/pi/index.ts
  why: config surface. VoiceTypingExtensionOptions :245; mount fn takes `options = {}` :262; the no-default policy :387-399 (ONLY explicit options reach the registry); default export :438.
  pattern: the options.mappings reader at :399 — explicit-only, nothing registered when unset.
  gotcha: "no env var, no daemon setting, no default claims" policy (:248, :387) — the profile must be opt-in only; never read VOICE_TYPING_VOCAB or similar.

- file: integrations/pi/src/ui/session-state.ts
  why: SessionUiDetail interface (reason/recoverable/local). Add `vocabularyProfile?: string` (documented: profile in effect for THIS session; absent ⇒ saved/default selection).

- file: integrations/pi/test/protocol.test.ts
  why: replays the shared oracle. Count pins at :5, :74-75 ("78"), :86 ("34") must become 83 / 39. The vocab vectors need NO new code — they are `kind:"request"` and already loop.
  gotcha: the fixture is READ-ONLY and cross-language (tests/test_editor_protocol_vectors.py, neovim tests/splice_test.lua). Never edit tests/fixtures/editor_v1.json here.

- file: integrations/pi/test/client.test.ts
  why: the native-client harness. FakeServerTransport + FakeClock (:19-110), `makeClient()` rig (:196), first-frame assertion style :199, pre-start ordering test :641.
  pattern: `rig.server.writes[0]` → JSON.parse / string compare. Append new tests HERE.
  gotcha: package.json "test" script lists test files EXPLICITLY — a new file would silently not run. Prefer appending to client.test.ts.

- file: tests/fixtures/editor_v1.json
  why: the 5 vectors S1 added (names above; counts request 39 / event 31 / pad 18 / truncate 8 / frame 5).

- file: voice_typing/editor_protocol.py
  why: the Python peer to mirror exactly. _REQUEST_OPTIONAL :328-333; the optional check :369-370 (`if "vocabulary_profile" in obj: _require_str(...)` placed AFTER context, BEFORE version-value and size).

- file: integrations/neovim/lua/voice_typing/client.lua
  why: parity reference. :546-549 — `if type(p) == "string" and p ~= "" then frame.vocabulary_profile = p`. init.lua :158 option precedence; README :455 wording to mirror ("a profile name from voicectl vocab list, default, or off — same semantics as voicectl start --vocab; beats the saved vocab use selection; --vocab still wins; sent ONLY when set; mis-typed ⇒ warn once, ignored; unknown profile or older daemon ⇒ start refused with invalid_request").

- file: integrations/pi/README.md
  why: wire contract table :421-426 (first frame line); config docs live in "Target pinning, context opt-out…" :550-568 (`send_context:false` bullet :568 is the template for a `vocabularyProfile` bullet).

- file: integrations/pi/docs/client-api.md
  why: "## API" :29 (start signature) and "## The laws" :54 (add the byte-identical-default law).

- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/personal_vocabulary.md
  why: contract 6 (wire) and "Ambiguities resolved by default" (--vocab beats adapter profile; both beat saved selection; "off" = session opt-out).
```

### Current Codebase tree (relevant slice)

```bash
integrations/pi/
├── protocol.ts            # pure codec: REQUEST_FIELDS :137, validateRequest :226
├── native-client.ts       # state machine; start() frame :187
├── session.ts             # runVoiceAction opts :322, c.start :360, setSessionState
├── index.ts               # VoiceTypingExtensionOptions :245, mount(options) :262, default export :438
├── src/ui/session-state.ts
├── test/protocol.test.ts  # shared vector replay (pins 78/34 — STALE)
├── test/client.test.ts    # makeClient() rig, FakeServerTransport/FakeClock
├── package.json           # explicit test file list; typecheck = tsc --noEmit
├── README.md              # wire contract :421, config :550-568
└── docs/client-api.md     # API :29, laws :54
tests/fixtures/editor_v1.json   # READ-ONLY shared oracle (request 39 / applicable 83)
```

### Desired Codebase tree with files to be added and responsibility of file

```bash
# NO new files. Modified only:
integrations/pi/protocol.ts                  # optional vocabulary_profile on editor-start
integrations/pi/native-client.ts             # start(opts.vocabularyProfile?) → conditional key
integrations/pi/session.ts                   # setVocabularyProfile(); pass to c.start + UI detail
integrations/pi/index.ts                     # options.vocabularyProfile | options.vocabulary_profile → setter (+ warn-once)
integrations/pi/src/ui/session-state.ts      # SessionUiDetail.vocabularyProfile?
integrations/pi/test/protocol.test.ts        # count pins 83/39
integrations/pi/test/client.test.ts          # + present/absent/byte-identical tests
integrations/pi/README.md, integrations/pi/docs/client-api.md
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL: default frames MUST stay byte-identical (contract 6). JSON.stringify key order = insertion
#   order; spread the optional key AFTER context. Assert with STRING equality, not deepEqual.
# CRITICAL: the field is TYPE-ONLY in the codec (any string, even ""), exactly like editor_protocol.py:369.
#   Do not add a length cap or a name pattern — divergence from the Python peer = a NAMED failing vector.
# CRITICAL: package.json "test" enumerates files; a new test file must be added there or it never runs.
# CRITICAL: AGENTS.md — every command under BOTH timeouts: inner `timeout N …`, outer bash timeout > N.
#   npm test here is hermetic (no socket/daemon/GPU); still: `timeout 300 npm test`, bash 360.
# CRITICAL: /tmp is RAM tmpfs — tests create no scratch; do not add unbounded logging.
# Neovim parity rule (client.lua:548): emit only when `type(v)=="string" and v ~= ""`.
# Old daemon + this field ⇒ {"ok":false,"error":"invalid_request: unknown field"} ⇒ client _revoke("reject:invalid_request")
#   ⇒ onLoss (a LOSS, by design). Document; never retry without the field.
# validateRequest is called by the client BEFORE encoding (native-client.ts:189) — the codec change is what makes the client's own frame legal.
```

## Implementation Blueprint

### Data models and structure

```ts
// protocol.ts
const REQUEST_OPTIONAL_FIELDS: Record<string, ReadonlySet<string>> = {
	"editor-start": new Set(["vocabulary_profile"]),
};

// native-client.ts
async start(opts: { context: string; vocabularyProfile?: string }): Promise<void>

// session.ts
let activeVocabularyProfile: string | undefined; // set by index.ts, read at start
export function setVocabularyProfile(profile: string | undefined): void

// index.ts
export interface VoiceTypingExtensionOptions {
	// …existing…
	/** Explicit vocabulary profile for this editor's sessions: a name from `voicectl vocab
	 * list`, "default", or "off". Alias: `vocabulary_profile`. Sent on editor-start ONLY when set. */
	vocabularyProfile?: string;
	vocabulary_profile?: string;
}

// src/ui/session-state.ts
export interface SessionUiDetail {
	reason?: string; recoverable?: boolean; local?: boolean;
	/** Profile in effect for this session (adapter setting); absent ⇒ daemon default/saved choice. */
	vocabularyProfile?: string;
}
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: MODIFY integrations/pi/protocol.ts — accept the optional field
  - IMPLEMENT: REQUEST_OPTIONAL_FIELDS (above, next to REQUEST_FIELDS :137); in validateRequest's
    editor-start branch: `rejectUnknown(obj, new Set([...allowed, ...REQUEST_OPTIONAL_FIELDS[cmd]]))`;
    after `requireStr(obj, "context")` add `if ("vocabulary_profile" in obj) requireStr(obj, "vocabulary_profile")`
    (BEFORE the version-value and size checks — the Python order :369-372).
  - DO NOT touch the non-editor-start path (`rejectUnknown(obj, REQUEST_FIELDS[cmd])` stays closed).
  - FIX header comment counts: "101 cases; 83 applicable here".
  - FOLLOW pattern: EVENT_OPTIONAL_FIELDS usage in validateEvent.

Task 2: MODIFY integrations/pi/test/protocol.test.ts — pins + closed-schema check
  - UPDATE :5 ("request 39 + event 31 + truncate 8 + frame 5 = 83"), :74-75 (78 → 83), :86 ("(39)").
  - ADD one test: validateRequest({cmd:"stop", id:<uuid>, vocabulary_profile:"x"}) throws
    ProtocolError code "invalid_request" (proves the key is editor-start-only).

Task 3: MODIFY integrations/pi/native-client.ts — conditional emission
  - IMPLEMENT: start(opts: { context: string; vocabularyProfile?: string }); frame literal:
      const profile = opts.vocabularyProfile;
      const req = { cmd: "editor-start", version: PROTOCOL_VERSION, id: this._id,
                    context: truncateUtf8(opts.context, MAX_CONTEXT_BYTES),
                    ...(typeof profile === "string" && profile !== "" ? { vocabulary_profile: profile } : {}) };
      line = encodeLine(validateRequest(req));
  - UPDATE the doc comment on start(): "vocabulary_profile rides the frame ONLY when set (P1.M4.T5.S2);
    a default frame stays byte-identical."
  - DEPENDENCIES: Task 1 (the client validates its own frame through the codec).

Task 4: MODIFY integrations/pi/src/ui/session-state.ts — SessionUiDetail.vocabularyProfile?
  - IMPLEMENT: the optional field with the doc comment above. No behaviour change (detail is opaque to the registry).

Task 5: MODIFY integrations/pi/session.ts — thread + record
  - IMPLEMENT: `let activeVocabularyProfile: string | undefined;` + `export function setVocabularyProfile(p)` (next to
    setNotifySink :47-56, same style). At :360: `void c.start({ context: pinned.context, ...(activeVocabularyProfile ? { vocabularyProfile: activeVocabularyProfile } : {}) })`;
    :362 → `setSessionState("starting", profile ? { vocabularyProfile: profile } : {})`;
    :226 → listening detail also carries vocabularyProfile when set.
  - NORMALISE in the setter: only a non-empty string is kept; undefined/null/"" → undefined.
  - DEPENDENCIES: Tasks 3, 4.

Task 6: MODIFY integrations/pi/index.ts — the setting (+ alias, warn-once)
  - IMPLEMENT: add both option keys to VoiceTypingExtensionOptions :245. In the mount function (options
    at :262), resolve `const profile = options.vocabularyProfile ?? options.vocabulary_profile` (camelCase
    wins). If `profile !== undefined && (typeof profile !== "string" || profile === "")` → ONE
    warning through the existing notify sink ("voice-typing: vocabularyProfile ignored — expected a non-empty profile name")
    and treat as unset; else `setVocabularyProfile(profile)`.
  - WIRE it where setNotifySink is wired (grep `setNotifySink(` in index.ts) so it refreshes on each session_start wave.
  - PRESERVE the no-default policy (:248, :387): nothing is sent when unset; NO env var.
  - DEPENDENCIES: Task 5.

Task 7: MODIFY integrations/pi/test/client.test.ts — present-only-when-configured
  - ADD (reuse makeClient() and rig.server.writes[0]):
    a) default: writes[0] === `{"cmd":"editor-start","version":1,"id":"${rig.client.id}","context":"x"}\n` (STRING equality — the byte-identical law)
    b) vocabularyProfile:"linux" → JSON.parse(writes[0]).vocabulary_profile === "linux" and the key order is cmd,version,id,context,vocabulary_profile (Object.keys deepEqual)
    c) vocabularyProfile:"" and undefined → "vocabulary_profile" not in parsed frame
    d) optional: old-daemon reply `pushJson({ok:false,error:"invalid_request: unknown field \"vocabulary_profile\""})` → onLoss called with reason starting "reject:invalid_request" (documents the daemon-version consequence as a pinned law)
  - COVERAGE: all three emission branches + the loss path.
  - PLACEMENT: append to client.test.ts (already in the npm test list).

Task 8: DOCS — integrations/pi/README.md + integrations/pi/docs/client-api.md
  - README :421-426 wire bullet: append "Optionally `,"vocabulary_profile":"<name>"` — present ONLY when the
    extension option is set (default frames are byte-identical to before §4.11)."
  - README in the :550-568 config section (next to send_context): a `vocabularyProfile` / `vocabulary_profile`
    bullet mirroring neovim/README.md:455: values = name from `voicectl vocab list` | `default` | `off`;
    semantics = `voicectl start --vocab`; beats the saved `voicectl vocab use`; `--vocab` still wins;
    mis-typed ⇒ warn once, ignored; DAEMON-VERSION NOTE: an unknown profile — or a daemon older than
    P1.M4.T3 — refuses the start with `invalid_request` (shown as a session loss); update the daemon or unset the option.
  - client-api.md :29 `start()` signature + one law line under :54 ("default frame byte-identical; field only when set").
```

### Implementation Patterns & Key Details

```ts
// protocol.ts — editor-start branch (after requireStr(obj, "context"))
if ("vocabulary_profile" in obj) requireStr(obj, "vocabulary_profile"); // type-only, "" allowed — mirrors editor_protocol.py:369

// native-client.ts — THE byte-identical rule
const profile = opts.vocabularyProfile;
const req: Record<string, unknown> = { cmd: "editor-start", version: PROTOCOL_VERSION, id: this._id,
  context: truncateUtf8(opts.context, MAX_CONTEXT_BYTES) };
if (typeof profile === "string" && profile !== "") req["vocabulary_profile"] = profile; // appended LAST ⇒ key order
line = encodeLine(validateRequest(req));

// session.ts — record for the UI status (detail, not a transition)
setSessionState("starting", activeVocabularyProfile ? { vocabularyProfile: activeVocabularyProfile } : {});

// client.test.ts — the law is pinned by STRING equality
assert.equal(rig.server.writes[0], `{"cmd":"editor-start","version":1,"id":"${rig.client.id}","context":"x"}\n`);
```

### Integration Points

```yaml
CONFIG:
  - add to: integrations/pi/index.ts VoiceTypingExtensionOptions
  - pattern: "vocabularyProfile?: string; vocabulary_profile?: string (alias) — explicit-only, no default"
WIRE:
  - editor-start: optional "vocabulary_profile" string (tests/fixtures/editor_v1.json, 5 vectors — READ-ONLY)
  - daemon seam (already shipped, P1.M4.T3.S2): explicit socket --vocab > adapter vocabulary_profile > saved selection
UI:
  - SessionUiDetail.vocabularyProfile → available to the indicator/status widget subscribers (no wording here)
DOCS:
  - integrations/pi/README.md (wire table + config bullet), integrations/pi/docs/client-api.md
```

## Validation Loop

### Level 1: Syntax & Style (Immediate Feedback)

```bash
cd integrations/pi && timeout 120 npm run typecheck      # tsc --noEmit -p .   (bash tool timeout 150)
# Expected: zero errors. The repo has no ruff/prettier step for this package — do not add one.
```

### Level 2: Unit Tests (Component Validation)

```bash
cd integrations/pi && timeout 180 npm test -- test/protocol.test.ts   # 83 applicable vectors, incl. 5 vocab
cd integrations/pi && timeout 180 npm test -- test/client.test.ts     # new present/absent/byte-identical tests
# Expected: all pass. A NAMED failing vocab vector = codec divergence from editor_protocol.py — fix protocol.ts, never the fixture.
```

### Level 3: Integration Testing (System Validation)

```bash
# The item's required gate — the WHOLE Pi suite (hermetic: fake transports, no daemon/GPU/desktop):
cd integrations/pi && timeout 300 npm test                              # bash tool timeout 360
# Optional cross-language sanity (the fixture is shared; S1 owns it — must stay green, do not edit):
timeout 300 .venv/bin/python -m pytest tests/test_editor_protocol_vectors.py -q   # from repo root; bash 360
# Expected: exit 0 for both. Do NOT run tests/test_idle_and_gpu.sh or e2e_virtual_mic.sh for this item.
```

### Level 4: Creative & Domain-Specific Validation

```bash
# Byte-identity proof against the pre-change frame (no daemon): the client test (a) is the automated form.
# Manual grep proofs that the no-default policy survived:
cd integrations/pi && grep -n 'vocabulary_profile' protocol.ts native-client.ts   # exactly: codec allow, requireStr, client emission
grep -n 'VOICE_TYPING_VOCAB\|process.env' index.ts session.ts | grep -i vocab      # EXPECT no output
grep -c 'vocabularyProfile' README.md docs/client-api.md                             # both > 0
```

## Final Validation Checklist

### Technical Validation
- [ ] `timeout 120 npm run typecheck` clean.
- [ ] `timeout 300 npm test` (all listed files) green; `timeout 300 .venv/bin/python -m pytest tests/test_editor_protocol_vectors.py -q` green.
- [ ] protocol.test.ts pins read 39 / 83 and the header comment in protocol.ts says 101 / 83.
- [ ] `tests/fixtures/editor_v1.json`, `tasks.json`, PRD files, Python/Lua sources untouched (`git status` shows only integrations/pi/* files).

### Feature Validation
- [ ] Default `start()` frame string-identical to the pre-§4.11 format (test a).
- [ ] Profile set → key present, last, correct value (test b); empty/undefined → absent (test c).
- [ ] Old-daemon `invalid_request` path pinned as a loss (test d) and documented.
- [ ] Option alias + warn-once-on-misuse implemented and documented.
- [ ] `sessionUiDetail().vocabularyProfile` reflects the session's profile.

### Code Quality Validation
- [ ] Follows EVENT_OPTIONAL_FIELDS idiom (codec), setNotifySink idiom (option threading), makeClient() rig (tests).
- [ ] No new files; no new dependencies (Node built-ins only — stock non-JIT runtime gate).
- [ ] Both-timeout rule honoured for every command run (AGENTS.md).

### Documentation & Deployment
- [ ] README wire bullet + config bullet; client-api.md `start()` + law line; daemon-version note in both.

## Anti-Patterns to Avoid

- ❌ Don't add `vocabulary_profile` to `REQUEST_FIELDS["editor-start"]` as a required key, and don't allow it on stop/cancel/ping/applied/lost (closed schema).
- ❌ Don't emit `"vocabulary_profile":""` or `null` — only a non-empty string is forwarded (Neovim parity; byte-identical default).
- ❌ Don't coerce numbers/booleans in the codec (`3`, `true` ⇒ `invalid_request`, pinned by vectors).
- ❌ Don't edit the shared fixture, the Python peer, or Neovim files — S1 owns them.
- ❌ Don't add env-var/config-file discovery for the profile (no-default policy) or any automatic retry without the field (Failure Law).
- ❌ Don't create a new test file without adding it to package.json's explicit `test` list — append to client.test.ts.
- ❌ Don't run the daemon, `voicectl`, or the E2E shell scripts for this item; don't modify tasks.json / prd_snapshot.md / source under voice_typing/.

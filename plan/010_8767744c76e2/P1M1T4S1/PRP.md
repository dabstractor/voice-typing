# PRP — P1.M1.T4.S1: Audit and test `vocabulary_profile` in both adapters via shared vectors

## Goal

**Feature Goal**: Close PRD §4.11's "Pi and Neovim expose an optional `vocabulary_profile` setting
with the same selection semantics" to **proven, identical semantics** across both adapters and the
shared vector oracle. The contract warned the adapter side was UNVERIFIED; this PRP's research
AUDITED it (read this round, file:line in the research note). **Verdict:** the emission path is
PRESENT and partly tested in both — Pi (`index.ts:266-268, :330-341`; `native-client.ts`;
`session.ts:55-58, :238/375/380` → status) and Neovim (`init.lua:115-158`; `actions.lua:50-57,
:108-116, :254-255`; `client.lua:98, :546-549`) — but FIVE gaps remain: **(G1)** no `default`
selection vector anywhere (the fixture has `linux` / `off` / `""` only, `editor_v1.json:80-118`);
**(G2)** Pi has no test that an invalid value produces NO frame key and still starts, nor the
`default` wire case; **(G3)** Neovim renders the profile NOWHERE (`indicator.lua`/`statusline.lua`
have no profile text — a Neovim user cannot see which list is active; Pi can); **(G4)** BOTH the Neovim `vectors.lua:84` AND the Pi `protocol.test.ts:76` pin "exactly 83 applicable
cases" — both must move to 84 when the `default` vector lands, or both suites false-fail; **(G5 — daemon-side, RECORD ONLY)** the v1 `listening` frame
(`_EVENT_KEYS["listening"]` = `{event,id,context_seeded[,context_reason]}`, `daemon.py:760-768`)
carries NO active-profile field, so "the ACTIVE profile the daemon reports" is not available in-editor
without a closed-schema wire change — out of scope for an adapter task; the adapters show the profile
they REQUESTED (which IS the active one whenever the daemon accepted the start, since acceptance ⇒
the explicit choice won `_resolve_vocab` precedence, `daemon.py:3619-3690`).

**Deliverable** (edits confined to `integrations/pi`, `integrations/neovim`, the shared fixture, and
the one architecture record the contract names):
1. `tests/fixtures/editor_v1.json` — ADD `req.start.ok.vocab-default` (the missing T11a selection).
2. `integrations/neovim/tests/vectors.lua` AND `integrations/pi/test/protocol.test.ts` — bump the
   applicable pin 83 → 84 in BOTH consumers (Lua `:84`, TS `:76`) + their messages.
3. `integrations/pi/index.ts` — ONE-line trim: resolve the raw option, then `.trim()` it when it is
   a string (keep the non-string warn branch; a whitespace-only value becomes `""` and takes the
   existing ignored-and-warned path). This makes Pi match Neovim's `actions.lua:109-116` trim exactly
   — without it the adapters DIVERGE for the same setting (`"  "`: Neovim ignores + arms unprofiled,
   Pi sends `"  "` and the daemon refuses as an unknown name; `" linux "`: Neovim sends `linux`,
   Pi sends the padded string and is refused). `integrations/pi/test/client.test.ts` — ADD: `default`
   rides the frame verbatim (key LAST); padded `" linux "` → frame key `linux` (the trim);
   invalid values (`42`, `""`, `"  "`, explicit `undefined`) → NO key + start still proceeds (+ one
   'vocabularyProfile ignored' warning for the non-empty-invalid ones); status line rows for
   `default`/`off`/`linux`/unset. `integrations/pi/test/protocol.test.ts` — bump the applicable
   pin (Deliverable 2) + ADD one named test over the three ok-vectors (`profile`/`off`/`default`)
   accepted + returned unchanged.
4. `integrations/neovim/lua/voice_typing/actions.lua` — `on_listening` fans out a THIRD argument
   `profile` (the normalised `vocabulary_profile` the closure already holds) to BOTH the statusline
   callback AND the indicator callback (mirroring `on_state`'s `sl` + `ind` dual fan-out at `:197-202`
   — without the `ind.` branch the indicator never receives the profile in production). `indicator.lua` — the
   listening badge appends `" · vocab:<profile>"` ONLY when a profile is set (unset ⇒ byte-identical
   `"🎤 Listening"`, which `ui_test.lua:442` pins).
5. `integrations/neovim/tests/actions_test.lua` — `build()` gains TWO wiring lines
   (`vocabulary_profile = over.vocabulary_profile` and `indicator = over.indicator` in its deps
   table, so the setting reaches actions.lua's normaliser and a fake indicator can be injected);
   ADD the fan-out case (`default`/`off`/`linux` → `sl.on_listening_args[3]`; unset/invalid → nil +
   one `VOCAB_PROFILE_IGNORED` + no spec profile) AND a fake-indicator wiring assertion (a
   `deps.indicator` whose `client_callbacks()` returns an `on_listening` recorder receives
   `args[3] == "linux"` on the listening event — proves the PRODUCTION fan-out, not just the indicator
   in isolation). `integrations/neovim/tests/ui_test.lua` — ADD the indicator text case (`"🎤 Listening · vocab:linux"`
   when set; identical baseline when unset).
6. [Mode A] Docs: `integrations/pi/README.md`, `integrations/pi/docs/client-api.md`,
   `integrations/neovim/README.md`, `integrations/neovim/doc/voice_typing.txt` — setting name, allowed
   values (`default` | `off` | a named profile), precedence, "never changes delivery routing", the
   status-line semantics (requested profile), and the invalid-value rule.
7. `plan/010_8767744c76e2/architecture/t11_coverage_matrix.md` — APPEND the G5 finding row (the
   contract's named record for daemon-side defects; text given verbatim below). No daemon/wire patch.

**Success Definition**:
- (a) The shared fixture carries all THREE selection vectors (`default`/`off`/`linux`) and all THREE
  consumers prove them: Python `test_editor_protocol_vectors.py` 123 → 124 passed; Pi
  `protocol.test.ts` (fixture loop + the named test) green; Neovim `vectors.lua` green with the
  pin at 84. Identical wire bytes across languages (same fixture).
- (b) Pi: `vocabularyProfile:"default"` → `parsed.vocabulary_profile === "default"`, key LAST;
   padded `" linux "` → frame key `linux` (trimmed — Neovim parity); invalid (`42`/`""`/`"  "`)
   → NO `vocabulary_profile` key AND the start frame IS written (ignore-and-warn; never a silent
   no-arm); explicit `undefined` → no key, no warning; `sessionUiDetail().vocabularyProfile` is
   `default`/`off`/`linux` for the three rows and `undefined` when unset.
- (c) Neovim: `sl.on_listening_args[3]` is `default`/`off`/`linux` for the three rows, `nil` when
   unset, `nil` + ONE ignored-warning + no spec profile for `42`/`""`/`"  "`; a fake indicator's
   `on_listening` (via `deps.indicator`) receives `args[3] == "linux"` (production fan-out proven);
   the indicator shows
  `"🎤 Listening · vocab:<profile>"` when set and EXACTLY `"🎤 Listening"` when unset.
- (d) `timeout 300 npm test` (integrations/pi) green; `timeout 200 integrations/neovim/tests/run.sh`
  → `run.sh: ALL GREEN`; `timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol_vectors.py -q`
  → 124 passed.
- (e) No source change to `voice_typing/*` (daemon/editor_protocol/streaming/vocabulary — parallel
  T3.S3 owns daemon.py/streaming.py/vocabulary.py; disjoint). The G5 daemon-side finding is
  RECORDED in t11_coverage_matrix.md, not patched.
- (f) `git diff --name-only` ⊆ the files listed in Deliverables 1-7.

> **AUDITED (this PRP's research):** every emission/validation/status site quoted with file:line;
> the five gaps identified with evidence; the exact Neovim indicator seam (`TEXT[state]` :19,
> render :139; `ui_test.lua:442` pins the listening text); baselines recorded (Python vectors 123
> passed; Pi `client.test.ts:747-982` + `protocol.test.ts:107` already cover `linux`/absent).

## User Persona

**Target User**: a Pi or Neovim user who sets `vocabulary_profile` (editor/project config) to use a
named list, the default list, or no list for editor sessions; and the maintainer who must trust BOTH
adapters speak the SAME wire for the same setting.
**Use Case / Journey**: user sets `vocabulary_profile = "linux"` in Neovim setup / Pi extension
options → Start → the adapter sends `{"cmd":"editor-start",…,"vocabulary_profile":"linux"}` → the
daemon resolves `linux` (explicit beats saved) → the editor's status line shows `vocab:linux` → the
user sees the right list is active. Sets `"default"` → the saved selection is used; `"off"` → no
vocabulary. A typo'd non-string (`42`) → a fixed-word warning, dictation keeps working, no key sent.
An unknown NAME → the daemon refuses `invalid_request` → the adapter names the cause, never arms.
**Pain Points Addressed**: no `default` parity proof (G1); Pi's invalid-value path untested (G2);
Neovim users blind to the active profile (G3); a stale vector count that would false-fail a correct
change (G4).

## Why

- **PRD §4.11 is normative**: "Pi and Neovim expose an optional `vocabulary_profile` setting with
  the same selection semantics … An explicit session choice wins over the saved choice … Vocabulary
  selection never changes delivery routing." The T11 coverage matrix row (`t11_coverage_matrix.md:52,
  :108-112`) marks the adapter parity "(default / off / named) identically for both adapters: **?**
  (P1.M1.T4.S1)". This task turns that `?` into named, green tests.
- **One oracle, three consumers.** `tests/fixtures/editor_v1.json` is the cross-language arbiter
  (Python now; TS + Lua adapters). A `default` vector added once is proven three times — the only
  way to guarantee "identical semantics" without three hand-written interpretations.
- **Audit before assuming.** The breakout could not read the adapters; this round did. Most of the
  contract is ALREADY implemented (emission in both, Neovim validation+notices, Pi status). The PRP
  adds ONLY what the audit found missing — no rewrites, no new patterns.
- **The status-line clause needs an honest scope.** The daemon's `listening` frame carries no profile
  (closed v1 schema). The adapters can only show what they requested — which equals the daemon's
  active value on every accepted start. Patching the wire from an adapter task would violate the
  closed schema and the "record, don't patch a daemon defect" rule; so G5 is recorded.
- **Scope discipline.** Edits confined to `integrations/pi`, `integrations/neovim`, the fixture, and
  the named record. NOT `voice_typing/*` (parallel T3.S3: daemon.py/streaming.py/vocabulary.py;
  T3.S1/S2 done), NOT the Python vectors test (iterates the fixture — self-adjusts), no daemon, no
  nvim PTY, no pi process.

## What

Add the `default` vector + bump the Lua pin; add Pi wire/invalid/status tests; thread the profile
into Neovim's `on_listening` fan-out and indicator; add Neovim fan-out + indicator tests; sync the
four docs; record the G5 finding.

### Success Criteria

- [ ] `editor_v1.json` has `req.start.ok.vocab-default`; Python 124 passed; Pi fixture loop green; Neovim `vectors.lua` green at 84.
- [ ] Pi: `default` on the wire (LAST key); `" linux "` → `linux` (trimmed); invalid (`42`/`""`/`"  "`) → no key + start written; `undefined` → no key, no warning; status rows `default`/`off`/`linux`/unset.
- [ ] Neovim: `on_listening(seeded, why, profile)` fanned to BOTH `sl` and `ind`; `args[3]` per row; a fake indicator receives `args[3] == "linux"`; invalid → nil + one warning + no spec profile; indicator `"🎤 Listening · vocab:<p>"` when set, `"🎤 Listening"` when unset.
- [ ] Pi `npm test` green (TS pin at 84); Neovim `run.sh` ALL GREEN (Lua pin at 84); no `voice_typing/*` change.
- [ ] 4 docs updated (Mode A); G5 finding appended to t11_coverage_matrix.md.

## All Needed Context

### Context Completeness Check

_Pass._ Both adapters' emission, validation, and status sites are quoted with line numbers (read
this round); the shared fixture's existing vectors and all three consumers' iteration mechanics
are identified (incl. the Lua count pin); the exact Neovim indicator seam and its existing pin are
located; every gap has a verbatim test or edit; baselines are recorded; the parallel/sibling
boundaries are disjoint; the one daemon-side finding is written verbatim for the record. An agent
new to this repo can implement from this PRP alone. No daemon/nvim-PTY/pi-process — all tests use
fake servers/transports and headless nvim.

### Documentation & References

```yaml
# MUST READ — the audit (file:line), the gap table, the edits, the finding text (this task's research)
- docfile: plan/010_8767744c76e2/P1M1T4S1/research/vocab_profile_adapter_audit.md
  why: "§1 is the audit: daemon contract (editor_protocol:333/369; _resolve_vocab precedence; the
        listening frame has NO profile field), the shared vectors (existing 5 cases, the 3 consumers,
        the Lua 83-pin), Pi (emission, validation, status — what exists, what's missing), Neovim
        (emission, validation+notices, NO status). §2 is the selection-semantics table. §3 is the
        itemised edits (fixture, Lua pin, Pi tests, Neovim actions/indicator + tests, docs). §4 is
        the G5 finding text verbatim for t11_coverage_matrix.md. §5 verify + scope."
  critical: "§1 'Shared vectors' — the Neovim vectors.lua:84 pin MUST be bumped 83→84 in the SAME
            change as the fixture, or the Neovim suite false-fails. §1 Neovim GAP — the profile is
            rendered NOWHERE; the indicator seam is TEXT[state] (:19) + render (:139); ui_test.lua:442
            pins '🎤 Listening' so the unset case must stay byte-identical. §4 — the listening-frame
            gap is RECORDED, never patched from here."

# THE SHARED ORACLE
- file: tests/fixtures/editor_v1.json
  why: "The cross-language vectors. Existing vocab cases at :80-91 (linux), :94-104 (off), :107-118
        (empty), :427-449 (bad type/bool). ADD `req.start.ok.vocab-default` right after
        `req.start.ok.vocab-off`, reusing the fixture's id `123e4567-e89b-42d3-a456-426614174000`."
  pattern: "Same shape as the sibling cases: name, kind:'request', frame{cmd,version,id,context,
            vocabulary_profile}, expect{ok:true}."
  gotcha: "Do NOT change existing cases; the Python test iterates everything and the TS/Lua loops
           assert returned-unchanged. The empty-string case (`ok:true`) is intentional: the daemon
           treats '' as no choice (editor_protocol only type-checks)."
- file: tests/test_editor_protocol_vectors.py
  why: "Python consumer — iterates every fixture case; self-adjusts to 124. READ-ONLY in this task."
- file: integrations/pi/test/protocol.test.ts
  why: "Pi consumer: readFileSync of the fixture (:36), byKind('request') loop; **:74-77 pins
        `applicable === 83`** (MUST become 84 with the fixture — Critical #1); closed-schema test
        at :107-115. ADD the named 3-vector test after :115."
- file: integrations/neovim/tests/vectors.lua
  why: "Lua consumer. :84 `T.eq(applicable, 83, …)` — the pin. Bump to 84 and the message to
        '+6 editor-start vocabulary_profile vectors (default|off|named, P1.M1.T4.S1)'. The request
        loop validates every case via protocol.lua automatically."

# PI ADAPTER
- file: integrations/pi/index.ts
  why: "Validation at :330-341: `profile = options.vocabularyProfile ?? options.vocabulary_profile`;
        non-string or '' ⇒ warn ONCE (:335) + setVocabularyProfile(undefined); else set. **Today Pi
        does NOT trim** (no `.trim()` anywhere in index.ts/native-client.ts/session.ts — verified),
        while Neovim actions.lua:109-116 does. EDIT :330 to trim a string option (ONE line) so a
        whitespace-only value falls into the existing ignored-and-warned branch and `" linux "`
        rides as `linux`. Any non-empty string rides the frame (no client whitelist — the daemon owns
        profile existence)."
- file: integrations/pi/native-client.ts
  why: "Frame assembly: `vocabulary_profile` LAST, only when set (client.test.ts:761-769 pins key
        order cmd,version,id,context,vocabulary_profile)."
- file: integrations/pi/session.ts
  why: "`activeVocabularyProfile` (:55-58) → setSessionState('listening', {…, vocabularyProfile})
        at :238/:375/:380 → sessionUiDetail().vocabularyProfile. READ-ONLY."
- file: integrations/pi/test/client.test.ts
  why: "The vocab block :747-982: `vocabRig()` (:810-832) builds FakeServerTransport + xdg tmp +
        cleanup; :850-864 'linux' rides + key order + status; :886-908 unset/'' ⇒ absent + status
        undefined; :915-982 the index.ts option harness (`createVoiceTypingExtension(pi, opts)` +
        `handlers['session_start']`, `runVoiceAction('start')`, `startFrame(server)`, the
        `notes` warning capture) incl. `42` → 'vocabularyProfile ignored' and the `vocabulary_profile`
        alias. ADD after :982 (or inside the block): the `default` case, the `" linux "` → `linux`
        trim case, the whitespace-only `"  "` → no key + one warning + start written case, and the
        `off` status row."
  pattern: "Use vocabRig(); `await rig.client.start({context:'x', vocabularyProfile:'default'})`;
            read the first frame from the fake server; `JSON.parse`; assert field/key order. For the
            TRIM and the whitespace-only cases you MUST go through the index.ts option harness
            (:915-982: createVoiceTypingExtension → session_start handler → runVoiceAction('start')
            → startFrame(server)) — native-client.ts alone does not normalise; index.ts does. Cleanup
            in try/finally (the rig returns cleanup(); the option harness uses resetStateForTest() +
            releaseVoiceClient() in its finally)."
  critical: "The trim/whitespace tests go through index.ts's option path — a `client.start({vocabularyProfile:'  '})`
             against native-client.ts directly would NOT exercise the trim (it lives in index.ts)."

# NEOVIM ADAPTER
- file: integrations/neovim/lua/voice_typing/actions.lua
  why: "Normalise ONCE at :108-116 (trimmed non-empty kept; else warn VOCAB_PROFILE_IGNORED, unset);
        :254-255 invalid_request-with-profile ⇒ VOCAB_REJECTED_NOTICE; :324 spec.vocabulary_profile.
        `build_callbacks` (:182-188) builds `sl` = statusline_callbacks() and `ind` = `deps.indicator`
        and `indicator.client_callbacks(indicator)` or {}; `on_state` (:193-202) fans to BOTH `sl`
        and `ind` — the pattern to mirror. `on_listening` (:212-219) passes `(seeded, why)` to `sl`
        ONLY → ADD the 3rd arg AND an `ind.on_listening` branch (without it the indicator's callback
        is dead code in production)."
  pattern: "`on_listening = function(seeded, why) if stale() then return end; if sl.on_listening then
            sl.on_listening(seeded, why, vocabulary_profile) end; if ind.on_listening then
            ind.on_listening(seeded, why, vocabulary_profile) end end` — `vocabulary_profile` is the
            closure-local normalised value (nil when unset/invalid). Additive; existing 2-arg
            consumers ignore the third."
- file: integrations/neovim/lua/voice_typing/indicator.lua
  why: "`TEXT[state]` (:19) maps state → badge text ('🎤 Listening'); render at :136-146 uses
        `TEXT[state]`. `client_callbacks()` installs the client callbacks (on_state drives redraw).
        on_listening is NOT consumed here today."
  pattern: "Store the profile on the instance in an `on_listening = function(_seeded, _why, profile)
            self._vocab_profile = profile end` callback (inside client_callbacks), and at render
            (:139) use `local badge = TEXT[state]; if state == 'listening' and self._vocab_profile then
            badge = badge .. ' · vocab:' .. self._vocab_profile end`. Clear `_vocab_profile` in
            clear()/on_state(ended). Unset ⇒ the exact baseline string."
  gotcha: "ui_test.lua:442 `eq(redraws[2], '🎤 Listening', …)` MUST stay green — additive text only
           when a profile is set. Keep every HL group unchanged."
- file: integrations/neovim/tests/actions_test.lua
  why: "build(over) (:346) takes ONE table and returns (s, sl, user, actions); sl.on_listening records
        args into `sl.on_listening_args`; `c:emit('listening', true, 'seeded')` + flush(s) drives it;
        s.warnings captures warn(). **The deps table (~:406-414) has NO `vocabulary_profile` wiring**
        — actions.lua:109 reads `deps.vocabulary_profile`, so build() MUST gain
        `vocabulary_profile = over.vocabulary_profile` (ONE line) or every profiled build is silently
        unprofiled. The deps table also has no `indicator` key — pass a fake via `over.indicator`
        (add `indicator = over.indicator` the same way) to prove the production fan-out."
  pattern: "`local s, sl, _, a = build({ vocabulary_profile = v })` (ONE table — there is no `s.sl`);
            read `sl.on_listening_args[3]`. For the indicator case:
            `local ind = { client_callbacks = function() return { on_listening = function(...) ind.args = {...} end } end }`
            then `build({ vocabulary_profile = 'linux', indicator = ind })` → after the listening event
            `ind.args[3] == 'linux'`."
- file: integrations/neovim/tests/ui_test.lua
  why: ":396 builds an indicator env with callback name mapping; :415 feeds a `listening` event;
        :442 pins '🎤 Listening'. ADD: feed the profile via the indicator's on_listening (3-arg) and
        assert '🎤 Listening · vocab:linux'; the existing :442 stays the unset baseline."

# THE RECORD (contract-named)
- docfile: plan/010_8767744c76e2/architecture/t11_coverage_matrix.md
  why: ":52 marks adapter parity 'adapters ? → P1.M1.T4.S1'; :108-112 'T11a same choice from each
        adapter … (default / off / named) identically: ?'. APPEND a dated row with the G5 finding
        (research §4) + a line noting T4.S1 closed the adapter parity (vectors + tests)."
  critical: "This is the ONLY file under plan/ (besides the PRP/research) the contract authorises;
             append only — do not rewrite existing rows."

# THE PARALLEL CONTRACT — P1.M1.T3.S3 (in flight)
- docfile: plan/010_8767744c76e2/P1M1T3S3/PRP.md
  why: "Owns voice_typing/streaming.py, vocabulary.py, daemon.py (1 line) + tests/test_streaming_*,
        test_daemon_vocab_partial.py. T4.S1 touches NO voice_typing/* file. DISJOINT."
  critical: "If a daemon-side defect surfaces (e.g. `default` not resolving to the saved selection),
             RECORD it in t11_coverage_matrix.md — do not patch daemon.py."

# THE SPEC
- docfile: plan/010_8767744c76e2/prd_snapshot.md
  why: "§4.11 'Use the right list' — the vocabulary_profile sentence (same selection semantics;
        explicit wins over saved; never changes delivery routing). §4.8.1 B — the closed v1 schema
        (why the listening frame cannot gain a field here). §6 T10c — 'Use shared protocol vectors'."
```

### Current Codebase tree (relevant slice)

```bash
tests/fixtures/editor_v1.json                  # 5 vocab vectors (linux/off/""/bad-type/bad-bool); NO default.        ← EDIT (+1)
integrations/neovim/tests/vectors.lua          # :84 applicable pin = 83.                                             ← EDIT (→84)
integrations/pi/
├── index.ts                                   # :330 validation — NO trim today (Neovim trims).           ← EDIT (ONE-line trim)
├── native-client.ts / session.ts             # emission + status — PRESENT (read-only).
├── test/protocol.test.ts                      # fixture loop; **:76 applicable pin = 83**; closed-schema :107.   ← EDIT (→84, +1 named test)
├── README.md (:575-578), docs/client-api.md (:33, :42-46, :80)                                                             ← EDIT (Mode A)
integrations/neovim/
├── lua/voice_typing/actions.lua               # :108-116 normalise; :212-219 on_listening(seeded, why) — NO profile. ← EDIT (3rd arg)
├── lua/voice_typing/indicator.lua             # TEXT[state] :19; render :139 — NO profile text.                  ← EDIT (badge suffix)
├── tests/actions_test.lua, tests/ui_test.lua  # fan-out harness / indicator harness (:442 pins '🎤 Listening').    ← EDIT (+1 each)
├── README.md (:455), doc/voice_typing.txt (:92)                                                                           ← EDIT (Mode A)
plan/010_8767744c76e2/architecture/t11_coverage_matrix.md  # :52 / :108-112 adapter parity '?'.                                 ← APPEND (G5 + closure)
# Parallel T3.S3: voice_typing/{streaming,vocabulary,daemon}.py — DISJOINT. Python vectors test: read-only (iterates the fixture).
```

### Desired Codebase tree with files to be changed

```bash
tests/fixtures/editor_v1.json                              # + req.start.ok.vocab-default
integrations/neovim/tests/vectors.lua                      # pin 83→84
integrations/pi/index.ts                                 # ONE-line trim of a string option (Neovim parity)
integrations/pi/test/protocol.test.ts                      # pin 83→84 (:76) + named 3-vector test
integrations/pi/test/client.test.ts                        # + default wire / padded→trimmed / invalid-never-keyed-and-starts / off+default status rows
integrations/pi/README.md, integrations/pi/docs/client-api.md           # Mode A
integrations/neovim/lua/voice_typing/actions.lua           # on_listening(seeded, why, profile) → BOTH sl and ind
integrations/neovim/lua/voice_typing/indicator.lua         # ' · vocab:<p>' suffix when set
integrations/neovim/tests/actions_test.lua                 # build(): +vocabulary_profile/+indicator wiring; + fan-out + fake-indicator cases
integrations/neovim/tests/ui_test.lua                      # + indicator text case
integrations/neovim/README.md, integrations/neovim/doc/voice_typing.txt  # Mode A
plan/010_8767744c76e2/architecture/t11_coverage_matrix.md # + G5 finding row + T4.S1 closure line
# (no voice_typing/* change; no new files)
```

### Known Gotchas of our codebase & Library Quirks

```bash
# CRITICAL #1 — BOTH LUA AND TS PIN THE APPLICABLE COUNT. vectors.lua:84 asserts EXACTLY 83
# applicable cases AND protocol.test.ts:76 asserts `applicable === 83`. Adding
# `req.start.ok.vocab-default` makes 84. Bump BOTH pins (and both messages) in the same change as
# the fixture, or Neovim's run.sh Level 2 AND Pi's `npm test` false-fail a correct change. Only the
# Python consumer self-adjusts (iterates the fixture; 123 → 124).

# CRITICAL #2 — NO CLIENT-SIDE WHITELIST. `default` and `off` are DAEMON-reserved names resolved by
# _resolve_vocab; a named profile's existence is the DAEMON's call (unknown → invalid_request →
# the adapter's rejection notice). The adapters validate only "non-empty string AFTER TRIM" and send
# the trimmed value verbatim. Pi does NOT trim at HEAD (index.ts:330-341) — this task adds the ONE-line
# trim so both adapters agree; without it `"  "` and `" linux "` resolve DIFFERENTLY in the two
# editors (Neovim ignores/sends `linux`; Pi sends the padded string and the daemon refuses). Do NOT
# add a `default|off|<known>` whitelist to either adapter — it would diverge from the daemon and
# break the "identical semantics" claim for future profile names.

# CRITICAL #3 — INVALID ≠ REFUSE-TO-ARM (adapter) vs UNKNOWN-NAME = REFUSE (daemon). A non-string /
# empty / whitespace-only setting is IGNORED with a fixed-word warning and dictation proceeds unprofiled
# (README:455, Pi index.ts:335 — and, after this task's trim, Pi treats `"  "` exactly like Neovim). An unknown NAME is SENT and the daemon refuses invalid_request; the
# adapter names the cause and never arms (actions.lua:254-255; Pi onRejected). Tests must cover BOTH;
# do not "fix" the adapter to pre-refuse unknown names.

# CRITICAL #4 — THE LISTENING FRAME HAS NO PROFILE (RECORD, DO NOT PATCH). _EVENT_KEYS["listening"]
# is a closed set; adding `vocabulary_profile` is a v1 wire change owned by the daemon side. The
# adapters display the REQUESTED profile (= active on every accepted start). The finding goes to
# t11_coverage_matrix.md verbatim (research §4). Do NOT edit editor_protocol.py or daemon.py.

# CRITICAL #5 — THE NEOVIM INDICATOR'S UNSET CASE MUST BE BYTE-IDENTICAL. ui_test.lua:442 pins
# "🎤 Listening". Append " · vocab:<p>" ONLY when a profile is set. Keep HL groups untouched. Clear
# the stored profile on clear()/ended so a later unprofiled session never shows a stale one.

# CRITICAL #5b — THE INDICATOR CALLBACK IS DEAD WITHOUT THE FAN-OUT. actions.lua's build_callbacks
# delivers on_state to BOTH `sl` and `ind` (:197-202) but on_listening to `sl` ONLY. Adding an
# on_listening to indicator.lua's client_callbacks() changes NOTHING in production unless actions.lua
# ALSO calls `ind.on_listening(seeded, why, vocabulary_profile)`. ui_test.lua calls the indicator's
# callback DIRECTLY, so it stays green even when the wiring is missing — hence the fake-indicator
# assertion in actions_test.lua (a deps.indicator recorder must receive args[3]) is the test that
# actually proves the production path. Do not skip it.

# CRITICAL #6 — TDD PER CASE, HERMETIC. Pi: vocabRig() (FakeServerTransport, xdg tmp) — cleanup in
# try/finally. Neovim: actions_test build()/FakeClient/flush(s); ui_test env. No daemon, no nvim
# PTY, no pi process, no network. Write each test FIRST (RED), then the minimal edit.

# GOTCHA #7 — FULL PATHS + TIMEOUTS (AGENTS.md Rule 1): `.venv/bin/python -m pytest` under
# `timeout 120`; Pi `npm test` under `timeout 300` (node --test, 18 files); Neovim
# `integrations/neovim/tests/run.sh` under `timeout 200` (it wraps each level in its own timeout;
# caller wraps the script). Bash-tool timeout above each. pytest/node/lua — no ruff/mypy.

# GOTCHA #8 — npm test RUNS FROM integrations/pi (cd there); run.sh cds to integrations/neovim
# itself. Both create tmp dirs under os.tmpdir()/tests — bounded; the pipe socket is removed on exit.

# GOTCHA #9 — DO NOT edit voice_typing/* (parallel T3.S3), tests/test_editor_protocol_vectors.py
# (iterates the fixture; changing it is out of scope), tests/test_native_vocab_profile.py (daemon
# side), PRD.md, tasks.json, prd_snapshot.md, .gitignore. The ONLY plan/ file besides the PRP and
# research/ is the contract-named t11_coverage_matrix.md (append only). In integrations/pi/index.ts
# the ONLY permitted change is the ONE-line trim at :330 (no refactor of the warn branch).
```

## Implementation Blueprint

### Data models and structure

None new. A fixture case (JSON), a Lua count literal, test functions, a 3rd callback argument, a
badge suffix. No schema, wire, or config change.

### Implementation Tasks (ordered by dependencies — TDD per case)

```yaml
Task 1: SHARED VECTORS — add `default` + bump the Lua pin (all three consumers prove it)
  - EDIT tests/fixtures/editor_v1.json: insert after the `req.start.ok.vocab-off` case (ends ~:104):
      {
       "name": "req.start.ok.vocab-default",
       "kind": "request",
       "frame": {
        "cmd": "editor-start",
        "version": 1,
        "id": "123e4567-e89b-42d3-a456-426614174000",
        "context": "x",
        "vocabulary_profile": "default"
       },
       "expect": { "ok": true }
      },
  - RUN (RED first on Neovim): cd integrations/neovim && timeout 60 nvim --headless -u NONE -i NONE -n -S tests/vectors.lua 2>&1 | tail -3
    → expect FAIL "expected exactly 83 applicable cases" (84 now). Python: timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol_vectors.py -q → 124 passed (self-adjusts; run from repo root).
  - EDIT integrations/neovim/tests/vectors.lua:84: `T.eq(applicable, 84, "expected exactly 84 applicable cases (request+event+truncate+frame; +6 editor-start vocabulary_profile vectors (default|off|named), P1.M1.T4.S1)")`
  - EDIT integrations/pi/test/protocol.test.ts:76-77: `applicable === 84,` and the message
    `expected exactly 84 applicable cases (request+event+truncate+frame; +6 editor-start vocabulary_profile vectors), got ${applicable}`
    (the TS pin fails the SAME way — Critical #1: both consumers pin a literal).
  - RE-RUN vectors.lua → ALL GREEN. Then Pi: cd integrations/pi && timeout 120 node --test test/protocol.test.ts → green.

Task 2: PI — named 3-vector test + wire/invalid/status cases
  - EDIT integrations/pi/index.ts:330 — the ONE-line trim (keep the :331-341 warn branch byte-identical):
      OLD:  const profile = options.vocabularyProfile ?? options.vocabulary_profile;
      NEW:  const raw = options.vocabularyProfile ?? options.vocabulary_profile; // P1.M1.T4.S1: trim like Neovim (actions.lua) — "  " ⇒ ignored+warned, " linux " ⇒ "linux"
            const profile = typeof raw === "string" ? raw.trim() : raw;
    (a whitespace-only value becomes "" and falls into the existing `profile === ""` ignored-and-warned
    branch; a non-string is untouched and still hits the `typeof !== "string"` branch.)
  - EDIT integrations/pi/test/protocol.test.ts — after the closed-schema test (:115), ADD:
      test("T11a: default | off | named ride editor-start identically (shared vectors)", () => {
        for (const name of ["req.start.ok.vocab-default", "req.start.ok.vocab-off", "req.start.ok.vocab-profile"]) {
          const c = cases.find((x) => x.name === name); assert.ok(c, name);
          const out = validateRequest(c.frame); assert.deepEqual(out, c.frame, name);
          assert.equal(out.vocabulary_profile, c.frame.vocabulary_profile, name);
        }
      });
    (use the file's existing `cases`/`byKind` binding names — read :30-50 first).
  - EDIT integrations/pi/test/client.test.ts — in the vocab block, ADD three tests (vocabRig harness):
      (2a) test("vocabularyProfile 'default' rides the frame verbatim, LAST (T11a parity)") —
           start({context:"x", vocabularyProfile:"default"}); parsed.vocabulary_profile === "default";
           Object.keys(parsed) deep-equals ["cmd","version","id","context","vocabulary_profile"].
      (2b) test("padded ' linux ' is TRIMMED to linux on the wire (Neovim parity)") — via the index.ts
           option harness (:915-982 style): createVoiceTypingExtension(pi,{vocabularyProfile:" linux "});
           session_start; runVoiceAction("start"); startFrame(server) → vocabulary_profile === "linux";
           ZERO 'ignored' warnings.
      (2c) test("invalid vocabularyProfile sends NO key AND the start still proceeds") — same harness:
           {vocabularyProfile:42} → frame has NO vocabulary_profile AND cmd === "editor-start" + ONE
           'vocabularyProfile ignored' warning. Repeat for "" and "  " (the whitespace-only row mirrors
           Neovim's `"   "` row: NO key, ONE warning, start written). {vocabularyProfile:undefined}
           → NO key, ZERO warnings (unset is not a misuse).
      (2d) test("status line shows default / off / linux and nothing when unset") — for each of the
           three values: start → rig.server.pushJson({ok:true,event:"starting",id}) → pushJson({event:"listening",id,context_seeded:true})
           → sessionUiDetail().vocabularyProfile === value; unset → undefined.
  - RUN (TDD: write 2b/2c FIRST → RED on `" linux "` (frame carries the padded string) and on `"  "`
    (frame carries the key) → apply the index.ts trim → GREEN): cd integrations/pi && timeout 300 npm test 2>&1 | tail -15 → all green.

Task 3: NEOVIM — thread the profile through on_listening to BOTH sinks + the indicator (TDD)
  - EDIT integrations/neovim/tests/actions_test.lua — FIRST give build() the two wiring lines in its
    deps table (~:406-414, beside `statusline_callbacks`):
        vocabulary_profile = over.vocabulary_profile,   -- P1.M1.T4.S1: reach actions.lua's normaliser
        indicator = over.indicator,                     -- P1.M1.T4.S1: fake indicator for the fan-out proof
    (without the first, EVERY profiled build is silently unprofiled — the loop would pass for the
    wrong reason / fail for the wrong reason; without the second, the production fan-out is unprovable)
  - THEN ADD the case (before the Report block):
      case("vocabulary_profile_fans_out_on_listening", function()
        for _, v in ipairs({ "default", "off", "linux" }) do
          local s, sl, _, a = build({ vocabulary_profile = v })          -- ONE table; no s.sl
          a.start(); local c = s.clients[1]
          eq(c.spec.vocabulary_profile, v, "spec carries " .. v)          -- sent on the wire
          c:emit("listening", true, "seeded"); flush(s)
          eq(sl.on_listening_args[3], v, "statusline sees " .. v)
        end
        local s, sl, _, a = build()                                        -- unset
        a.start(); s.clients[1]:emit("listening", true, "seeded"); flush(s)
        eq(sl.on_listening_args[3], nil, "unset → nil")
        for _, bad in ipairs({ 42, "", "   " }) do                       -- invalid
          local s2, sl2, _, a2 = build({ vocabulary_profile = bad })
          a2.start(); eq(s2.clients[1].spec.vocabulary_profile, nil, "invalid never sent")
          eq(#s2.warnings, 1, "ONE ignored warning")
          ok(s2.warnings[1]:find("vocabulary_profile", 1, true) ~= nil, "fixed words")
          s2.clients[1]:emit("listening", true, "seeded"); flush(s2)
          eq(sl2.on_listening_args[3], nil, "invalid → nil profile")
        end
        -- PRODUCTION WIRING: a fake indicator receives the profile through actions.lua
        local ind = { args = nil }
        ind.client_callbacks = function() return { on_listening = function(...) ind.args = { ... } end } end
        local s3, _, _, a3 = build({ vocabulary_profile = "linux", indicator = ind })
        a3.start(); s3.clients[1]:emit("listening", true, "seeded"); flush(s3)
        ok(ind.args ~= nil, "indicator on_listening FIRED (the ind. fan-out exists)")
        eq(ind.args[3], "linux", "indicator receives the requested profile")
      end)
  - EDIT integrations/neovim/lua/voice_typing/actions.lua:212-219 — fan to BOTH sinks (mirror on_state :197-202):
      on_listening = function(seeded, why)
        if stale() then return end
        if sl.on_listening then
          sl.on_listening(seeded, why, vocabulary_profile) -- P1.M1.T4.S1: the REQUESTED profile (the v1 listening frame carries none)
        end
        if ind.on_listening then -- the caret badge needs it too — without this branch the indicator's callback is dead code
          ind.on_listening(seeded, why, vocabulary_profile)
        end
      end,
  - EDIT integrations/neovim/tests/ui_test.lua — ADD: build the indicator env; call its on_listening
    with ("x", nil, "linux") (3 args) then feed the `listening` state event; assert the redraw text
    is "🎤 Listening · vocab:linux". Leave :442 as the unset baseline.
  - EDIT integrations/neovim/lua/voice_typing/indicator.lua: in client_callbacks() add
      on_listening = function(_seeded, _why, profile) self._vocab_profile = profile end,
    in the render (:139): local badge = TEXT[state]; if state == "listening" and self._vocab_profile
      and badge then badge = badge .. " · vocab:" .. self._vocab_profile end
    and reset self._vocab_profile = nil in clear() (and on on_state("ended")).
    Mode A comment at the render: why the suffix is conditional (:442 pin) and that the profile is
    the adapter's request (= daemon-active on every accepted start; the frame itself carries none).
  - RUN: cd integrations/neovim && timeout 60 nvim --headless -u NONE -i NONE -n -S tests/actions_test.lua 2>&1 | tail -3
         timeout 60 nvim --headless -u NONE -i NONE -n -S tests/ui_test.lua 2>&1 | tail -3 → ALL GREEN.

Task 4: RUN THE FULL ADAPTER GATES (the contract's "both adapters green on identical vectors")
  - cd /home/dustin/projects/voice-typing/integrations/pi && timeout 300 npm test 2>&1 | tail -15
  - cd /home/dustin/projects/voice-typing && timeout 200 integrations/neovim/tests/run.sh 2>&1 | grep -E "FAIL|ALL GREEN|run.sh:"
  - cd /home/dustin/projects/voice-typing && timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol_vectors.py -q 2>&1 | tail -1
  - EXPECTED: Pi all green (node --test summary: 0 fail); "run.sh: ALL GREEN"; "124 passed".

Task 5: DOCS (Mode A) — four files, the SAME facts
  - integrations/pi/README.md (:575-578 region): name (`vocabularyProfile` / `vocabulary_profile`),
    allowed values (`default` | `off` | a named profile from `voicectl vocab list`; non-empty,
    TRIMMED — a whitespace-only value is ignored with a warning), precedence (this setting > saved
    `voicectl vocab use`; `--vocab` still wins), "never changes delivery routing", the status line
    shows the REQUESTED profile (the daemon's active one is in `voicectl status`), invalid → ignored
    with a once-per-process warning, dictation keeps working. (This text is TRUE only once the
    index.ts trim lands — Deliverable 3.)
  - integrations/pi/docs/client-api.md (:33, :42-46, :80): add `default` to the allowed values;
    note the key is sent verbatim AFTER TRIM (the extension option is trimmed in index.ts); the
    invalid-value rule (non-string / empty / whitespace-only → ignored + warned once).
  - integrations/neovim/README.md (:455 row): add `default` is accepted like `off`; the indicator
    shows `vocab:<name>` while listening; invalid → one fixed-word warning + ignored.
  - integrations/neovim/doc/voice_typing.txt (:92): same four facts in the help text.

Task 6: RECORD the daemon-side finding (contract-named; append only)
  - APPEND to plan/010_8767744c76e2/architecture/t11_coverage_matrix.md (after the T11a section
    ~:108-112), dated, this row + the closure line (verbatim from research §4):
      | "an in-editor status line shows the ACTIVE profile the daemon reports" | adapters show the
      REQUESTED profile; the v1 `listening` frame (`_EVENT_KEYS["listening"]`) carries no
      `vocabulary_profile`, so the daemon-resolved value (e.g. what `default` resolved to, or a
      store-fallback "off" on a broken store) is not visible in-editor. | daemon-side wire gap —
      record only; candidate for a v2 frame field. Not patched in T4.S1 (closed schema). |
      T4.S1 closure: adapter parity (default|off|named) proven via editor_v1.json + Pi/Neovim
      tests; the "?" at :52/:112 is resolved for the adapter side.
  - Do NOT edit any existing row.

Task 7: VALIDATE — the Validation Loop L1–L4. No git commit unless the orchestrator directs it.
  If asked, message: "P1.M1.T4.S1: vocabulary_profile parity proven — `default` vector added to the
  shared oracle (Python 124 / Pi / Neovim 84 all green); Pi wire+invalid+status tests added; Neovim
  on_listening fans out the profile and the indicator shows `vocab:<p>`; 4 docs synced; the
  listening-frame gap recorded in t11_coverage_matrix.md (not patched)."
```

### Implementation Patterns & Key Details

```lua
-- Neovim actions.lua (3rd argument; BOTH sinks — without the ind. branch the badge is dead code):
on_listening = function(seeded, why)
  if stale() then return end
  if sl.on_listening then sl.on_listening(seeded, why, vocabulary_profile) end
  if ind.on_listening then ind.on_listening(seeded, why, vocabulary_profile) end  -- mirrors on_state :197-202
end,

-- Neovim indicator.lua (unset stays byte-identical — ui_test.lua:442):
local badge = TEXT[state]
if state == "listening" and self._vocab_profile and badge then
  badge = badge .. " · vocab:" .. self._vocab_profile
end
```

```ts
// Pi: the key rides LAST, only when set (key order is pinned at client.test.ts:769):
assert.deepEqual(Object.keys(parsed), ["cmd", "version", "id", "context", "vocabulary_profile"]);
// invalid → the frame is STILL an editor-start, just without the key:
assert.equal(parsed.cmd, "editor-start"); assert.ok(!("vocabulary_profile" in parsed));
```

### Integration Points

```yaml
DELTA ACCEPTANCE (PRD §4.11 "same selection semantics"; T11a adapter row):
  - default | off | named proven identical across Python, TypeScript and Lua through ONE fixture.
  - Pi + Neovim status surfaces show the requested profile; invalid values never silently no-arm.

CONSUMERS:
  - P1.M1.T3.S3 (parallel): streaming/vocabulary/daemon — disjoint; a daemon-side finding goes to
    t11_coverage_matrix.md for that task / P1.M2.T3.S1 (acceptance gate) to consume.
  - P1.M3.T1.S1 (docs sweep): these four Mode-A edits are the adapter-side input it reconciles.

PARALLEL — P1.M1.T3.S3 (in flight): voice_typing/{streaming,vocabulary,daemon}.py — DISJOINT.

NO WIRE / DAEMON / CONFIG CHANGE: the v1 schema is untouched (the listening-frame gap is recorded,
not patched). Both adapters' emission bytes for existing cases are unchanged (only tests + a
status suffix + an additive callback argument change).
```

## Validation Loop

> Full paths; inner `timeout` on every command (AGENTS.md Rule 1) + the bash-tool timeout above it.
> Hermetic: fake servers/transports, headless nvim. No daemon, no PTY, no pi process, no network.

### Level 1: Static — the fixture/pin/edits are in place

```bash
cd /home/dustin/projects/voice-typing
echo "--- fixture: all three selection vectors present ---"
grep -nE '"name": "req.start.ok.vocab-(default|off|profile)"' tests/fixtures/editor_v1.json
echo "--- Lua + TS pins bumped (BOTH consumers pin a literal) ---"; grep -n "applicable, 84" integrations/neovim/tests/vectors.lua; grep -n 'applicable === 84' integrations/pi/test/protocol.test.ts
echo "--- Pi: the ONE-line trim (Neovim parity) ---"; grep -nE 'raw\.trim\(\)|typeof raw === "string"' integrations/pi/index.ts
echo "--- Neovim: 3rd arg fanned to BOTH sl and ind + conditional suffix ---"
grep -nE "sl.on_listening\(seeded, why, vocabulary_profile\)|ind.on_listening\(seeded, why, vocabulary_profile\)" integrations/neovim/lua/voice_typing/actions.lua; grep -n "vocab:" integrations/neovim/lua/voice_typing/indicator.lua
echo "--- no voice_typing/* change ---"; git diff --name-only -- voice_typing/ | grep . && echo "L1 FAIL: daemon files changed" || echo "L1 PASS: voice_typing untouched"
# Expected: 3 vector names; BOTH pins at 84; the index.ts trim (one `raw.trim()` hit); BOTH fan-out calls (sl. AND ind.) + the "vocab:" suffix; voice_typing untouched.
```

### Level 2: The three consumers + the adapter suites (the deliverable)

```bash
cd /home/dustin/projects/voice-typing
echo "--- Python consumer (124) ---"; timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol_vectors.py -q 2>&1 | tail -1
echo "--- Pi (fixture loop + new tests) ---"; (cd integrations/pi && timeout 300 npm test 2>&1 | tail -12)
echo "--- Neovim (all levels; vectors at 84, actions fan-out, ui suffix) ---"
timeout 200 integrations/neovim/tests/run.sh 2>&1 | grep -E "FAIL|ALL GREEN|run.sh:"
# Expected: 124 passed; Pi "… fail 0"; "run.sh: ALL GREEN".
```

### Level 3: Identical bytes across languages (the oracle does the proving)

```bash
cd /home/dustin/projects/voice-typing
echo "--- the default vector validates identically in Python ---"
timeout 60 .venv/bin/python - <<'PY'
import json, sys
sys.path.insert(0, ".")
from voice_typing.editor_protocol import validate_request
V = json.load(open("tests/fixtures/editor_v1.json"))
c = next(x for x in V["cases"] if x["name"] == "req.start.ok.vocab-default")
out = validate_request(c["frame"])
assert out == c["frame"] and out["vocabulary_profile"] == "default"
print("L3 PASS: Python accepts default verbatim")
PY
echo "--- and the same fixture is what TS and Lua load ---"
grep -n "editor_v1.json" integrations/pi/test/protocol.test.ts integrations/neovim/tests/vectors.lua | head -3
# Expected: PASS; both adapters read the SAME file (one oracle).
```

### Level 4: Scope guards

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only
# Expected ⊆ {tests/fixtures/editor_v1.json, integrations/neovim/tests/vectors.lua,
#   integrations/pi/index.ts, integrations/pi/test/{client,protocol}.test.ts, integrations/pi/README.md, integrations/pi/docs/client-api.md,
#   integrations/neovim/lua/voice_typing/{actions,indicator}.lua, integrations/neovim/tests/{actions,ui}_test.lua,
#   integrations/neovim/README.md, integrations/neovim/doc/voice_typing.txt,
#   plan/010_8767744c76e2/architecture/t11_coverage_matrix.md}
git diff --exit-code -- voice_typing/ tests/test_editor_protocol_vectors.py tests/test_native_vocab_profile.py PRD.md plan/010_8767744c76e2/tasks.json plan/010_8767744c76e2/prd_snapshot.md .gitignore && echo "L4 PASS: daemon/python-vectors/read-only untouched"
# index.ts: ONLY the trim lines may change (the warn branch :331-341 is byte-identical).
git diff integrations/pi/index.ts | grep -E '^[-+]' | grep -vE '^[-+]{3}|raw|trim|P1.M1.T4.S1' && echo "L4 FAIL: index.ts changed beyond the trim" || echo "L4 PASS: index.ts trim-only"
git diff --stat -- plan/010_8767744c76e2/architecture/t11_coverage_matrix.md | tail -1   # additions only (append)
git diff plan/010_8767744c76e2/architecture/t11_coverage_matrix.md | grep -E '^-[^-]' && echo "L4 FAIL: a matrix row was removed/changed" || echo "L4 PASS: matrix append-only"
ls integrations/neovim/tests/.pipe_test.sock 2>/dev/null && echo "L4 NOTE: stray test socket — remove" || echo "L4 PASS: no stray socket"
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: three selection vectors in the fixture; BOTH pins (Lua :84, TS :76) at 84; the Pi `index.ts` trim; Neovim on_listening fanned to BOTH `sl` and `ind` + conditional `vocab:` suffix; `voice_typing/*` untouched.
- [ ] L2: Python 124 passed; Pi `npm test` 0 fail; Neovim `run.sh: ALL GREEN`.
- [ ] L3: `default` validates verbatim in Python; TS + Lua load the same fixture file.
- [ ] L4: diff ⊆ the listed files (incl. `integrations/pi/index.ts`); daemon/Python-vectors/read-only untouched; `index.ts` trim-only; matrix append-only; no stray socket.

### Feature Validation
- [ ] Pi: `default` rides the frame verbatim (LAST key); `" linux "` → `linux` (trimmed — Neovim parity); invalid (`42`/`""`/`"  "`) → NO key AND the start frame is still written (+ one warning); status rows `default`/`off`/`linux`/unset.
- [ ] Neovim: `on_listening(seeded, why, profile)`; `args[3]` per row; invalid → nil + ONE fixed-word warning + no spec profile; indicator `"🎤 Listening · vocab:<p>"` when set, `"🎤 Listening"` when unset (:442 still green).
- [ ] Existing behaviour unchanged: an unset setting emits a frame byte-identical to a pre-vocabulary client (Pi :774 / Neovim case 28 still green).
- [ ] G5 recorded in t11_coverage_matrix.md; not patched.

### Code Quality / Scope Validation
- [ ] No client-side whitelist of profile names (daemon owns existence) — Critical #2.
- [ ] Pi and Neovim agree on whitespace (both trim; whitespace-only → ignored + warned) — the ONE-line index.ts trim.
- [ ] Invalid-setting vs unknown-name paths both tested and distinct — Critical #3.
- [ ] Additive changes only (3rd callback arg; conditional badge text); existing pins green.
- [ ] No daemon/PTTY/pi-process in any test; cleanup in try/finally.

### Documentation & Deployment
- [ ] [Mode A] 4 docs state: setting name, allowed values (`default`|`off`|named), precedence, never-changes-routing, status-line semantics, invalid-value rule.
- [ ] No config/wire/daemon changes.

---

## Anti-Patterns to Avoid

- ❌ Don't add a `default|off|<known>` whitelist to either adapter — the daemon owns profile existence; a client whitelist diverges from the daemon and breaks parity for future names (Critical #2).
- ❌ Don't document Pi as trimming OR ship the padded-value parity claim without landing the ONE-line `index.ts` trim — at HEAD Pi sends `" linux "` verbatim and the daemon refuses it while Neovim sends `linux` (Critical #2). Don't refactor the warn branch while adding the trim.
- ❌ Don't pre-refuse an unknown profile NAME client-side — send it; the daemon refuses `invalid_request` and the adapter names the cause (Critical #3).
- ❌ Don't "fix" the adapter to refuse to arm on a non-string/empty setting — the documented contract is ignore-and-warn, dictation keeps working (README:455; Pi index.ts:335).
- ❌ Don't patch the `listening` frame or daemon.py to carry the active profile — closed v1 schema; record in t11_coverage_matrix.md (Critical #4; Gotcha #9).
- ❌ Don't forget the count pins — the fixture and BOTH the Lua (vectors.lua:84) and TS (protocol.test.ts:76) literals move together (Critical #1).
- ❌ Don't add the indicator's `on_listening` without the `ind.on_listening` fan-out in actions.lua — ui_test drives the indicator directly and would stay green while the badge is dead in production (Critical #5b).
- ❌ Don't change the Neovim indicator's unset text — `"🎤 Listening"` is pinned (Critical #5).
- ❌ Don't touch `tests/test_editor_protocol_vectors.py` (iterates the fixture; self-adjusts) or `voice_typing/*` (parallel T3.S3).
- ❌ Don't run the adapters' suites without inner timeouts / from the wrong cwd (Gotcha #7/#8); don't invent ruff/mypy gates.

---

## Confidence Score

**9/10** for one-pass implementation success. The audit is first-hand (every emission, validation, status, vector and indicator site quoted with line numbers read this round), the five gaps are concrete, the shared-oracle mechanics (incl. the Lua literal pin) are mapped, the Neovim indicator seam and its existing pin are located, the Pi test harness (`vocabRig`, the index.ts option harness) is identified with the exact case to add, and the parallel T3.S3 owns disjoint files. The −1 residual is the one place the contract's wording exceeds the wire: "the ACTIVE profile the daemon reports" cannot be shown in-editor without a schema change — this PRP resolves it honestly (requested-profile display + a recorded finding) rather than pretending, and the implementing agent must resist the temptation to patch the daemon (Critical #4). No daemon, PTY, or pi process involved.

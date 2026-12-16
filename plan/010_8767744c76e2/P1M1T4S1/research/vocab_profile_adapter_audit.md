# Research — P1.M1.T4.S1: Audit + test `vocabulary_profile` in both adapters via shared vectors

> The contract warned adapter coverage was UNVERIFIED (breakout delegates were killed). This round
> AUDITED both adapters and the three vector consumers. Verdict: the emission paths are PRESENT and
> partly tested in both; the GAPS are (G1) no `default` selection vector anywhere (only `linux` /
> `off` / `""`), (G2) Pi lacks an invalid-value-never-arms test, (G3) Neovim has NO active-profile
> status line at all, (G4) Pi's status line shows the ADAPTER-CONFIGURED profile, not the daemon's
> active one — and the daemon's `listening` frame carries NO profile field (a wire change → record,
> not patch). (G5) the Neovim `vectors.lua` "83 applicable" pin must move when vectors are added.

## §1 — Audit findings (file:line, read this round)

### Daemon side (DONE per the contract; verified read-only)
- `editor_protocol.py:333` — `"editor-start": {"vocabulary_profile"}` OPTIONAL key (closed schema:
  `:369-370` `_require_str`, non-string ⇒ `invalid_request`, never coerced). Other cmds: unknown key.
- `daemon.py:3619-3690` `_resolve_vocab(vocab, vocabulary_profile)`: precedence explicit `vocab` >
  adapter `vocabulary_profile` > saved selection; `"off"` ⇒ no store read; unknown profile ⇒ refusal
  `"vocab-unknown"` (the owner gets `invalid_request` + the adapter may warn).
- **`listening` frame = `{event, id, context_seeded[, context_reason]}`** (`daemon.py:760-768`;
  `editor_protocol.py` `_EVENT_KEYS["listening"]`). **NO `vocabulary_profile` field.** The daemon
  reports the ACTIVE profile only in `status_snapshot()` (`daemon.py:5453-5496` → `voicectl status`).
  ⇒ "an in-editor status line shows the ACTIVE profile the daemon reports" cannot be satisfied
  literally without a v1 wire change (closed schema). **Record in t11_coverage_matrix.md; do NOT
  patch the daemon or the wire from an adapter task.** The adapters show the profile they REQUESTED
  (which IS the active one whenever the daemon accepted the start: acceptance ⇒ the explicit choice
  won the precedence; a `default` choice resolves to the saved selection — not knowable client-side).

### Shared vectors (`tests/fixtures/editor_v1.json` — the ONE oracle, 3 consumers)
- Existing vocab cases: `req.start.ok.vocab-profile` (`"linux"`, :80-91), `req.start.ok.vocab-off`
  (`"off"`, :94-104), `req.start.ok.vocab-empty` (`""`, :107-118), `req.start.bad.vocab-type` (`3`,
  :427), `req.start.bad.vocab-bool` (`true`, :442). **No `default` case.**
- Consumers: Python `tests/test_editor_protocol_vectors.py` (iterates every case);
  Pi `integrations/pi/test/protocol.test.ts` (`readFileSync(... editor_v1.json)` :36; iterates
  `byKind("request")`); Neovim `integrations/neovim/tests/vectors.lua` (**pins the applicable count
  to 83** at :84 with a message that already counts "+5 editor-start vocabulary_profile vectors" —
  adding a `default` case makes it 84 → that pin MUST be bumped in lockstep, or the Neovim suite
  goes red on a correct change).

### Pi adapter (`integrations/pi/`) — EMISSION PRESENT, validation partial
- `index.ts:266-268` — `options.vocabularyProfile?: string` + alias `vocabulary_profile`;
  `index.ts:330-341` — `profile = options.vocabularyProfile ?? options.vocabulary_profile`;
  non-string or `""` ⇒ warns ONCE "vocabularyProfile ignored — expected a non-empty profile name"
  and `setVocabularyProfile(undefined)`; else `setVocabularyProfile(profile)`. **No trimming, no
  `default`/`off`/named distinction — any non-empty string rides the frame** (correct: the daemon
  validates profile existence; an unknown one → `invalid_request` → Pi warns, see below).
- `native-client.ts` — `setVocabularyProfile` (imported at `index.ts:32`); frame assembly puts
  `vocabulary_profile` LAST only when set (tests `client.test.ts:761-808`: key order, absent when
  undefined/`""`, old-daemon `invalid_request` unknown-field handling).
- **Status**: `session.ts:55-58` `activeVocabularyProfile` (set by `setVocabularyProfile`);
  rendered in `setSessionState("listening", {..., vocabularyProfile})` at `:238`, `:375`, `:380` →
  `src/ui/session-state.ts:27`. Tests `client.test.ts:850-908` assert it appears when set and is
  `undefined` when unset. ⇒ **Pi status line EXISTS** (adapter-requested profile).
- **GAP (Pi)**: no test that an invalid value (non-string / empty) NEVER produces a frame carrying
  the key AND that start still proceeds unprofiled (the "visible setup error and never arms" clause
  is interpreted per README:455 "ignored, dictation keeps working" — the adapters do NOT refuse to
  arm on a bad setting; they ignore + warn. The contract's "fails with a visible setup error and
  never arms" matches the DAEMON-side unknown-profile path: the frame is sent, the daemon refuses
  `invalid_request`, the adapter never arms and warns. Both paths must be TESTED.)

### Neovim adapter (`integrations/neovim/`) — EMISSION PRESENT, validation good, status MISSING
- `init.lua:115-116, :158` — `vocabulary_profile = opts.vocabulary_profile or deps.vocabulary_profile`.
- `actions.lua:50-57, :108-116` — normalise ONCE: trimmed non-empty string kept; anything else warns
  ONCE `VOCAB_PROFILE_IGNORED` (fixed words, no value echoed) and is unset. `:254-255` — on
  `invalid_request` WITH a profile set ⇒ `VOCAB_REJECTED_NOTICE` (unknown to the daemon / old daemon).
- `client.lua:98, :546-549` — `frame.vocabulary_profile = self._vocabulary_profile` only when a
  non-empty string. `client_fake_test.lua:801-825` case 28 (absent / `"linux"` on the wire /
  non-string+empty never sent). `setup_test.lua:504-512` (setting reaches the client spec).
- **GAP (Neovim)**: `indicator.lua` / `statusline.lua` / `actions.lua` `on_listening(seeded, why)`
  — **NOWHERE is the profile rendered**. A Neovim user cannot see which profile is active. Pi can.

## §2 — What "identical semantics" means here (the T11a row `default | off | named`)

| selection | frame | daemon resolves | adapter status shows |
|---|---|---|---|
| `default` | `vocabulary_profile:"default"` | saved selection (store) | `"default"` |
| `off` | `vocabulary_profile:"off"` | no store read, hints off | `"off"` |
| named (e.g. `linux`) | `vocabulary_profile:"linux"` | that profile (or `invalid_request`) | `"linux"` |
| unset | NO key (byte-identical to pre-vocab client) | saved selection | nothing |

Both adapters must: validate the three selection values as plain non-empty strings (no client-side
whitelist — the daemon owns profile existence; `default`/`off` are daemon-reserved names), send
verbatim (after trim), omit when unset, and expose the sent profile to their status surface. The
shared fixture gains `req.start.ok.vocab-default` so all three consumers prove the SAME wire bytes.

## §3 — The edits (TDD per case; confined to integrations/pi, integrations/neovim, shared vectors)

**Shared vectors**
1. `tests/fixtures/editor_v1.json` — ADD after `req.start.ok.vocab-off`:
   `{"name":"req.start.ok.vocab-default","kind":"request","frame":{"cmd":"editor-start","version":1,
   "id":"123e4567-e89b-42d3-a456-426614174000","context":"x","vocabulary_profile":"default"},
   "expect":{"ok":true}}` (the fixture's existing UUID — reuse it; ids are per-case opaque).
2. `integrations/neovim/tests/vectors.lua:84` — bump `83` → `84` and the message
   `"+5 …"` → `"+6 editor-start vocabulary_profile vectors (default|off|named, P1.M1.T4.S1)"`.
3. Python + Pi consumers iterate the fixture — no code change; their counts self-adjust (verify by run).

**Pi — close the gaps**
4. `integrations/pi/test/client.test.ts` — ADD (next to the :747-808 block):
   (a) `default` rides the frame verbatim (`vocabularyProfile:"default"` → `parsed.vocabulary_profile
   === "default"`, key LAST) — the T11a parity case; (b) invalid values (`42`, `""`, `undefined`
   explicit) → frame has NO key and start STILL proceeds (the ignore-and-warn contract, README:455);
   (c) the status line: after `onListening`, `sessionUiDetail().vocabularyProfile` equals each of
   `default` / `off` / `linux` and is `undefined` when unset. Reuse `vocabRig()` (:810) —
   it builds a FakeServerTransport + xdg tmp + cleanup. Each test `try/finally` cleanup.
   (Most of (c) exists at :850-908 for `linux`/unset — ADD the `default` + `off` rows.)
5. `integrations/pi/test/protocol.test.ts` — ADD one test asserting the THREE ok-vectors by name
   (`req.start.ok.vocab-profile` / `-off` / `-default`) are each accepted AND returned unchanged
   with `vocabulary_profile` intact (belt-and-suspenders: the fixture loop already covers it; the
   named test documents the T11a row).

**Neovim — close the gaps**
6. `integrations/neovim/lua/voice_typing/actions.lua` — in `build_callbacks`, `on_listening(seeded,
   why)` currently fans out `(seeded, why)` only. ADD a THIRD argument `profile` = the controller's
   normalised `vocabulary_profile` (the closure already holds it, :108-116) and pass it to
   `sl.on_listening(seeded, why, profile)`. Keep the signature EXTENDED (additive; existing 2-arg
   consumers ignore the third). Mode A comment: "the profile the adapter REQUESTED — the daemon's
   `listening` frame carries none (v1 wire); acceptance implies this choice won precedence."
7. `integrations/neovim/lua/voice_typing/indicator.lua` — extend the listening render to include the
   profile when non-nil: e.g. the listening badge text gains `" · vocab:" .. profile` (or the
   statusline detail). Read `indicator.lua` `M.new(deps)` / the `on_listening` callback it installs
   (`M.callbacks()` :214) and thread the 3rd arg through to the rendered text. Keep every existing
   group/face unchanged; additive text only when a profile is set (unset ⇒ byte-identical indicator).
8. `integrations/neovim/tests/actions_test.lua` — ADD a case: `build(nil, {vocabulary_profile="default"})`
   → after `c:emit("listening", true, "seeded")`, `sl.on_listening_args[3] == "default"`; repeat for
   `"off"` and `"linux"`; unset ⇒ `args[3] == nil`. Plus invalid (`42`, `""`, `"  "`) ⇒ `args[3] == nil`
   AND one `VOCAB_PROFILE_IGNORED` warning AND the client spec carries NO profile.
   Also assert the fan-out to the indicator callback (if `ui_test.lua` has an indicator harness,
   ADD there: listening text contains `"vocab:linux"` when set; identical to the baseline text when unset).
9. `integrations/neovim/tests/vectors.lua` — the count bump (item 2) IS the Neovim shared-vector test;
   the fixture loop validates `default` through `protocol.lua` `validate_request` automatically.

**Docs (Mode A)**
10. `integrations/pi/README.md`, `integrations/pi/docs/client-api.md`, `integrations/neovim/README.md`,
    `integrations/neovim/doc/voice_typing.txt` — in the `vocabulary_profile` setting text (Pi
    README:455 region; Neovim README `setup()` opts), state: allowed values = `default` | `off` | a
    named profile (non-empty; trimmed); precedence = explicit session choice > saved selection
    (daemon `_resolve_vocab`); the setting never changes delivery routing; the status line shows the
    requested profile (the daemon reports the active one via `voicectl status`); an invalid value is
    ignored with a warning (Neovim: fixed words; Pi: once per process) — dictation still works.

## §4 — Recording the daemon-side finding (NOT patched here)

Append to `plan/010_8767744c76e2/architecture/t11_coverage_matrix.md` — hmm: the contract says a
daemon-side defect is "recorded in t11_coverage_matrix.md". That file is under `plan/` and the
FORBIDDEN list allows writing only the PRP + research/. The contract's explicit OUTPUT exception
names that file, but the outer rules say "Do not modify any other files … under plan/ other than
this PRP". **Resolution: the implementing agent appends the finding row to t11_coverage_matrix.md
(the work item's own contract names it as the record); this RESEARCH note carries the finding text
verbatim so it can be pasted. The finding:**

> | "an in-editor status line shows the ACTIVE profile the daemon reports" | adapters show the
> | REQUESTED profile; the v1 `listening` frame (`_EVENT_KEYS["listening"]`) carries no
> | `vocabulary_profile`, so the daemon-resolved value (e.g. what `default` resolved to, or a
> | store-fallback "off" on a broken store) is not visible in-editor. | daemon-side wire gap —
> | record only; candidate for a v2 frame field. Not patched in T4.S1 (closed schema). |

## §5 — Verify + scope

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol_vectors.py -q          # +1 case
cd integrations/pi && timeout 300 npm test 2>&1 | tail -15                               # node --test
cd integrations/neovim && timeout 200 tests/run.sh 2>&1 | grep -E "FAIL|ALL GREEN|run.sh:" # inner timeouts per level
```

Scope: integrations/pi (tests + README + docs/client-api.md), integrations/neovim (actions.lua,
indicator.lua, tests, README, doc/voice_typing.txt), tests/fixtures/editor_v1.json. NOT
editor_protocol.py / daemon.py (parallel T3.S3 owns daemon.py/streaming.py/vocabulary.py — disjoint),
NOT the Python vectors test (iterates the fixture). No daemon, no nvim PTY, no pi process.

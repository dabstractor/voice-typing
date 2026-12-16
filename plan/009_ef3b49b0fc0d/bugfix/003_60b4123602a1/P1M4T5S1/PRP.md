---
name: "P1.M4.T5.S1 — vocabulary_profile on editor-start (Python + Lua codecs, shared vectors) + the Neovim setup setting"
description: >
  Optional wire field `vocabulary_profile` on the native v1 `editor-start` request in the Python and
  Lua closed schemas + 5 shared vector cases; the daemon passes an adapter's profile to the arm as the
  session's explicit choice (refusing an unknown name at the handshake); Neovim `setup{ vocabulary_profile }`
  sends it ONLY when set. Docs (Mode A): Neovim help + README settings.
---

## Goal

**Feature Goal**: A Neovim user can pin a personal-vocabulary profile per editor
(`require('voice_typing').setup{ vocabulary_profile = 'linux' }`) and every native session that editor
starts arms with that profile as the session's EXPLICIT choice — the same semantics as
`voicectl start --vocab linux` (PRD §4.11): explicit choice > saved `voicectl vocab use` selection;
`"off"` = session opt-out; `"default"` = the default list. An editor that does not configure it produces a
byte-identical `editor-start` frame (an older daemon must never see a new key by default).

**Deliverable**:
1. `voice_typing/editor_protocol.py`: `vocabulary_profile` = OPTIONAL string field on `editor-start`
   (absent → unchanged; non-string → `invalid_request`), via the module's existing optional-field pattern.
2. `integrations/neovim/lua/voice_typing/protocol.lua`: the identical rule (same verdicts on the same frames).
3. `tests/fixtures/editor_v1.json`: +5 `request` vectors (3 accepted, 2 refused); every existing case byte-identical.
4. `voice_typing/daemon.py`: the native handshake carries the field to `begin_native_start` → worker →
   `_start_fenced(vocabulary_profile=…)`; an UNKNOWN profile is refused at the handshake BEFORE anything is
   reserved (`{"ok":false,"error":"invalid_request"}` + EOF); arm-time `vocab-unknown` ends promptly (backstop).
5. Neovim: `setup{ vocabulary_profile = … }` stored like `send_context`, normalised in `actions.new`, put on the
   editor-start frame by `client.lua` ONLY when set; a start refusal names the cause.
6. Tests: Python codec/vectors + a hermetic native-handshake suite; Lua vectors replay (count 78 → 83), client
   fake suite, setup/actions suite.
7. Docs: `integrations/neovim/doc/voice_typing.txt` (SETUP options) + `integrations/neovim/README.md` settings.

**Success Definition**: all Validation Loop commands green under AGENTS.md dual timeouts; the default Neovim
frame still has exactly `cmd/version/id/context`; a frame with `"vocabulary_profile":"linux"` is accepted by
both codecs and arms with `voicectl status` reporting the `linux` profile; a frame with `3`/`true` is refused
`invalid_request` by both codecs; an unknown name is refused before reservation; no adapter manual claims more
than the code does.

## User Persona

**Target User**: a Neovim user who dictates names/jargon specific to one editor instance (e.g. a `linux`
profile in a systemd-unit buffer, a `rust` profile in another nvim) and does not want to switch the global
`voicectl vocab use` selection per session.

**Use Case**: `setup{ vocabulary_profile = 'linux' }` once; every `:VoiceTyping start` / `<Plug>` /
`voicectl hotkey` start in that editor uses the `linux` profile without touching other editors or the CLI.

**User Journey**: setup → start → pin → client connects → `editor-start{…,"vocabulary_profile":"linux"}` →
daemon handshake accepts → `starting` → arm resolves `linux` (hints + corrections, P1.M4.T3/T4) →
`listening` → dictation with the profile's terms. Misconfiguration: unknown name → immediate
`{"ok":false,"error":"invalid_request"}` + EOF → Neovim warns "dictation failed (invalid_request)" AND
"… while vocabulary_profile=\"linux\" was set — the profile is unknown to it (`voicectl vocab list`) or the
daemon is too old for this setting …". Mis-TYPED setting (`3`, `""`) → one warning at setup, ignored, dictation
works with the normal selection.

**Pain Points Addressed**: PRD §4.11 "Pi and Neovim expose an optional `vocabulary_profile` setting" and
acceptance #15 (`vocabulary_profile` in both adapters) — the Neovim half is absent (BUG-005). Without it the
only way to pick a profile is the saved selection (global) or a CLI flag per arm.

## Why

- Completes the adapter half of the vocabulary feature for Neovim (the daemon side landed in P1.M4.T3.S2 with
  `vocabulary_profile=None  # adapter profiles arrive in T5` hard-coded at the native worker).
- Keeps the wire contract honest: three codecs, one fixture — a divergence is a NAMED failing vector.
- Protects default users: no key unless configured ⇒ an older daemon's closed schema is never tripped.

## What

- Wire (v1, `editor-start`): `vocabulary_profile` is optional. Present and a JSON string (any string, even
  `""`) → accepted. Present and not a string (number, bool, array, object) → `invalid_request`. Absent → the
  frame validates exactly as before. Shape errors keep precedence over version (`unsupported_version`) and
  size (`too_large`).
- Daemon: the handshake resolves the name against the store BEFORE reserving: unknown → refuse
  `invalid_request` (nothing reserved, no worker, no load). `"off"`/`"default"` → no store read. A broken or
  unreadable store never refuses (the arm proceeds vocabulary-off with its existing one codes-only warning).
  Accepted → the name is the arm's explicit choice (precedence unchanged: socket `vocab` > adapter
  `vocabulary_profile` > saved selection).
- Neovim: `setup{ vocabulary_profile = <string> }` (also honoured under `deps.vocabulary_profile` as the
  injection seam). Normalised ONCE: a non-empty string (trimmed) is sent on every start; anything else warns
  once with fixed words and is treated as unset. The frame carries the key only when set.
- Docs: help SETUP block + README settings table/paragraph: optional `vocabulary_profile`, names shown by
  `voicectl vocab list` | `default` | `off`, same semantics as `--vocab`, beats the saved selection, an older
  daemon answers `invalid_request` (update the daemon or remove the setting).

### Success Criteria

- [ ] `validate_request` (Python) and `M.validate_request` (Lua) return identical verdicts for all 101 fixture cases.
- [ ] New vectors pass: `req.start.ok.vocab-profile`, `req.start.ok.vocab-off`, `req.start.ok.vocab-empty` accepted;
  `req.start.bad.vocab-type`, `req.start.bad.vocab-bool` → `invalid_request`.
- [ ] `git diff --numstat -- tests/fixtures/editor_v1.json` shows insertions only (0 deletions): 96 → 101 cases.
- [ ] A native `editor-start` with `"vocabulary_profile":"linux"` makes the real daemon arm with
  `_vocab.profile == "linux"`; the same frame without the field arms with the saved selection (unchanged).
- [ ] A native `editor-start` with an unknown profile gets `{"ok":false,"error":"invalid_request"}` + EOF and
  leaves the daemon with no reservation (`_native is None`), no host spawn.
- [ ] `"off"` and `"default"` are accepted with no store file present; a garbage store file does NOT refuse.
- [ ] Arm-time `vocab-unknown` on a native token ends the session promptly with `load_failed` (no Start-cap wait).
- [ ] Neovim default frame: no `vocabulary_profile` substring, exactly 4 keys. With the setting: the frame
  carries `"vocabulary_profile":"linux"` and validates. `3`/`""` are never sent.
- [ ] `setup{ vocabulary_profile = 3 }` → exactly one warning mentioning `vocabulary_profile`, client spec has no profile.
- [ ] `on_error("invalid_request")` with a profile set → one warning naming the profile.
- [ ] `integrations/pi/test/protocol.test.ts` is NOT modified (see Known cross-item effect).

## All Needed Context

### Context Completeness Check

Someone who knows nothing about this codebase has: the exact schemas and functions to edit with line anchors,
the existing optional-field pattern to mirror in each codec, the fixture's shape/indentation and the exact JSON
to insert, the daemon call chain (handshake → reserve → begin → worker → `_start_fenced`) and the semantics
already implemented by `_resolve_vocab`, the Neovim data flow (setup → actions.new → spec → Client.new →
`_on_connected`), the test harnesses to reuse (named helpers with line anchors), the validation commands with
timeouts, and the explicit list of what must NOT be touched.

### Documentation & References

```yaml
- file: voice_typing/editor_protocol.py
  why: the Python closed-schema codec for editor-start. _REQUEST_SPECS ~:318, validate_request editor-start
       branch ~:338-358, _reject_unknown, _require_str (type + lone-surrogate; allow_empty default True),
       _EVENT_OPTIONAL ~:385 and its use in validate_event (`optional = _EVENT_OPTIONAL.get(event, set())`;
       `_reject_unknown(obj, spec | optional)`) — the PATTERN to mirror as _REQUEST_OPTIONAL.
  pattern: required set stays unchanged; an optional set is unioned in for the unknown-key check; the optional
           field is type-checked only when present, inside Layer 1 (shape).
  gotcha: request_kind() and other code read _REQUEST_SPECS keys — do not change the dict's keys/values.
          Never echo field values in ProtocolError.detail (privacy law; test_errors_never_echo_field_values).

- file: integrations/neovim/lua/voice_typing/protocol.lua
  why: the Lua peer codec. M.REQUEST_FIELDS :62-69 (to_set), M.EVENT_OPTIONAL_FIELDS :98-100 (the optional
       pattern), reject_unknown :199, require_str :231 (type + surrogates, NO empty check),
       M.validate_request :243-284 (editor-start branch :250-268). Header comment :4 "(87 cases; 69 applicable
       here)" is STALE — refresh while editing.
  pattern: add M.REQUEST_OPTIONAL_FIELDS = { ["editor-start"] = to_set({ "vocabulary_profile" }) }; build
           M.REQUEST_ALLOWED[cmd] = union(required, optional) ONCE at module load; reject_unknown(obj,
           M.REQUEST_ALLOWED[cmd]); `if obj["vocabulary_profile"] ~= nil then require_str(obj, "vocabulary_profile") end`
           right after require_str(obj, "context") and BEFORE the version-value check.
  gotcha: vim.json.decode turns a JSON null-valued key into nil (= absent) — null is deliberately NOT pinned
          by a vector (the Python codec is the wire authority and rejects it; no adapter can emit it).
          Lua has no set-union operator; never mutate M.REQUEST_FIELDS in place (it is shared).

- file: tests/fixtures/editor_v1.json
  why: the cross-language oracle consumed by tests/test_editor_protocol_vectors.py (parametrises every case),
       integrations/neovim/tests/vectors.lua and integrations/pi/test/protocol.test.ts.
  pattern: indent=1 JSON (array items at 2 spaces, keys at 3, frame keys at 4), real Unicode, ONLY \ud800
           escapes. Append new case objects as a TEXT edit between existing objects; never regenerate the file.
  gotcha: the request-event count is pinned: vectors.lua `T.eq(applicable, 78, …)` and TS `applicable === 78`.
           96 cases today = request 34 + event 31 + truncate 8 + frame 5 + pad 18; applicable = 78.

- file: voice_typing/daemon.py
  why: _NATIVE_START_FAILURE :565 (ArmOutcome.reason → ended.reason; unmapped reasons end NOTHING in
       _native_start_worker :4882-4925 — they assume "someone ended us already"); _resolve_vocab :3607-3674
       (off → no store read; non-str or unknown_profile for an EXPLICIT name → refusal "vocab-unknown"; any
       other store failure → vocabulary off, arm proceeds); _start_fenced :3677 (kwargs vocab,
       vocabulary_profile); begin_native_start :4224-4262 (spawns the worker with a fixed kwargs dict);
       ControlServer._native_handshake :6360-6437 (validate_request :6376 → write_reject | reserve_native
       :6381 → `starting` → begin_native_start :6427).
  pattern: "validate → write_reject(code) + log + return None | reserve" is the handshake's refusal law;
           nothing may be reserved before every refusal check has passed.
  gotcha: a refusal that leaves the reservation in STARTING parks until the 30 s Start cap and reports
          `timeout` — that is why the unknown-profile refusal belongs at the handshake AND the arm refusal
          needs the _NATIVE_START_FAILURE backstop. Never log or echo the profile name (codes only).

- file: voice_typing/vocabulary.py
  why: VocabularyStore.effective(choice) :361 raises VocabularyError("unknown_profile") :351 for an unknown
       name; add(term, instead_of=None, profile="default") :388 creates a profile; default_store() :134
       resolves XDG_CONFIG_HOME at CALL time.
  gotcha: use `exc.code == "unknown_profile"` — a broken_store/io_error must NOT refuse the handshake.

- file: integrations/neovim/lua/voice_typing/client.lua
  why: Client.new(deps) :91-125 stores deps; start(context_text) :139 → transport connect →
       _on_connected :535-545 builds the editor-start table; _encode_request :573 VALIDATES via
       P.validate_request before encoding.
  gotcha: the Lua codec must accept the field BEFORE the client sends it, else `_revoke("encode:invalid_request")`.

- file: integrations/neovim/lua/voice_typing/actions.lua
  why: M.new(deps) :71 (pin_opts :90, default warn :84); build_callbacks :163 (on_error :220 →
       finish(rec,"error",code,nil) which warns "voice-typing: dictation failed (<code>)" :155; for
       kind=="ended" only shutdown/target_lost/recoverable warn — ended{load_failed} is SILENT); start() builds
       `spec` from deps.client_deps + path + callbacks :288-298 then deps.client_factory(spec).
  pattern: normalise optional settings ONCE in new() (as send_context is); the client spec is a plain table.
  gotcha: every callback closure must keep its `stale()` guard; do not add a second warning path for ended.

- file: integrations/neovim/lua/voice_typing/init.lua
  why: M.setup(opts) :117; the opts doc comment :93-112; the actions_mod.new({...}) table :135-170 with
       `send_context = deps.send_context` :155 and `indicator = (opts.indicator ~= false and deps.indicator ~= false)…`
       — the top-level-option-plus-deps-injection precedent.
  pattern: `vocabulary_profile = opts.vocabulary_profile ~= nil and opts.vocabulary_profile or deps.vocabulary_profile`.

- file: tests/test_native_socket.py
  why: the hermetic native harness: _PrimeHost :74 (prime_prompt(self, seed, timeout=1.0) — NO **kw),
       _until :107, Client :116, _build_env(tmp_path, monkeypatch, *, cfg=None, host_cls=_BHost) :187,
       _editor_start(e, sid=SID, context="") :228, the refusal helper used at :421-448 (_refusal_case).
  pattern: production daemon + ControlServer on a private socket, fake clock/timers, no subprocess.
  gotcha: a profile WITH terms makes the arm pass `hotwords=` to prime_prompt — define a `**kw` subclass of
           _PrimeHost in the new test file. Import helpers with `import test_native_socket as tns`
           (cross-test-module import is the suite's pattern: tests/test_daemon_vocab.py `import test_daemon as td`).

- file: tests/test_control_socket.py
  why: the `xdg_store` fixture :510 — setenv XDG_CONFIG_HOME to tmp_path BEFORE building the daemon, then
       `vocabulary.default_store().add("systemd", profile="linux")`.
  pattern: copy the fixture (do not import it) into the new test file.

- file: tests/test_editor_protocol.py
  why: direct unit tests for the validators (no fixture); add the optional-field tests here.

- file: integrations/neovim/tests/vectors.lua
  why: replays the fixture against protocol.lua; `T.eq(applicable, 78, …)` ~:84 and the comment
       "request vectors (34)" must become 83 / 39.
- file: integrations/neovim/tests/client_fake_test.lua
  why: build(callbacks, opts) :112 creates Client.new with a fake transport; `env.ft.writes[1].line` is the
       first physical frame (asserted with string:find, plain=true). Sections are numbered "1." … "24.".
- file: integrations/neovim/tests/setup_test.lua
  why: make_factory(s) :107 records fake clients as s.clients[n].spec; s.warnings :77 collected by
       warn :168; a start is driven at :276-278. Level 2f in tests/run.sh.
- file: integrations/neovim/tests/actions_test.lua
  why: records client specs via `client_factory = function(spec)` :390. Level 2e.
- file: integrations/neovim/tests/run.sh
  why: the Lua gate (Levels 1-3, each with an inner timeout); its "69-vector" comments are stale (optional fix).
- file: integrations/neovim/doc/voice_typing.txt
  why: SETUP block :82-96 — the options list to extend (vim:tw=78:ts=8 — wrap at 78 columns, tab-indented).
- file: integrations/neovim/README.md
  why: settings section — the `setup` option table :450-456 and the prose above it; extend with a row + paragraph.
- file: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/personal_vocabulary.md
  why: contract 6 (wire) and contract 4 (precedence) this item implements; "Ambiguities resolved by default".
- file: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T5S1/research/research-notes.md
  why: verified line anchors, the decisions, and the handoff table for P1.M4.T5.S2.

- url: https://neovim.io/doc/user/lua.html#vim.json.decode()
  why: strict JSON decoding used by the vectors replay and the tests (rejects \ud800 escapes — the fixture text
       is preprocessed; null-valued keys vanish).
  critical: assertions on decoded frames must use vim.json.decode on the WRITTEN line, never on the fixture text.
```

### Current Codebase tree (relevant slice; run `tree` at the repo root for the full picture)

```bash
voice_typing/
├── editor_protocol.py          # Python v1 codec: _REQUEST_SPECS, _EVENT_SPECS, _EVENT_OPTIONAL, validate_request
├── daemon.py                   # _native_handshake, reserve_native, begin_native_start, _native_start_worker,
│                               # _resolve_vocab, _start_fenced, _NATIVE_START_FAILURE
├── vocabulary.py               # VocabularyStore.effective / add, default_store, VocabularyError(code)
└── ctl.py                      # voicectl (vocab group, --vocab) — NOT touched
integrations/neovim/
├── lua/voice_typing/{protocol,client,actions,init}.lua   # edited: protocol, client, actions, init
├── tests/{run.sh,run.lua,vectors.lua,client_fake_test.lua,setup_test.lua,actions_test.lua}
├── doc/voice_typing.txt
└── README.md
integrations/pi/protocol.ts     # TS codec — NOT touched (P1.M4.T5.S2)
tests/
├── fixtures/editor_v1.json     # +5 request vectors
├── test_editor_protocol.py     # + direct optional-field tests
├── test_editor_protocol_vectors.py   # unchanged (parametrised over the fixture)
└── test_native_socket.py       # unchanged; its helpers are imported by the new file
```

### Desired Codebase tree with files to be added and responsibility of file

```bash
tests/test_native_vocab_profile.py   # NEW (hermetic): handshake refusal / acceptance / backstop for the wire field
# MODIFIED: voice_typing/editor_protocol.py, voice_typing/daemon.py,
#            integrations/neovim/lua/voice_typing/{protocol,client,actions,init}.lua,
#            integrations/neovim/tests/{vectors.lua,client_fake_test.lua,setup_test.lua or actions_test.lua},
#            tests/fixtures/editor_v1.json, tests/test_editor_protocol.py,
#            integrations/neovim/doc/voice_typing.txt, integrations/neovim/README.md
# UNTOUCHED: integrations/pi/** (protocol.ts, protocol.test.ts — P1.M4.T5.S2), voice_typing/ctl.py,
#            README.md (root — P1.M5.T1.S1), any tasks.json / prd_snapshot.md / PRD.md
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL: AGENTS.md — EVERY non-trivial command needs BOTH an inner GNU `timeout` and the bash-tool
# `timeout` parameter set above it. `voicectl` always under `timeout 30`. Never run the daemon in the
# foreground. This item needs NO daemon, NO GPU, NO mic: every test below is hermetic (fake hosts/transport).
# CRITICAL: /tmp is a RAM-backed tmpfs — do not write unbounded scratch/logs. Pytest's tmp_path is fine.
# CRITICAL: never `rg`/`grep` across tests/fixtures/editor_v1.json to the terminal — its hex lines are huge
# (one grep flooded a 50 KB tool output). Inspect it with python -c 'import json; …' or sed -n ranges.
# CRITICAL: the native wire is a CLOSED schema — the daemon's Python codec is the authority. The three codecs
# must agree on every fixture case; TS is updated by P1.M4.T5.S2, NOT here.
# CRITICAL: privacy law (daemon + adapters): logs and errors carry CODES and COUNTS only — never a profile
# name, a hint entry or editor text. The Neovim warnings may name the profile the USER configured (it is the
# user's own config, shown once, never a transcript).
# CRITICAL: _native_start_worker ends the reservation only for reasons present in _NATIVE_START_FAILURE.
# An unmapped refusal parks until the 30 s Start cap → `ended{reason:"timeout"}`. Add the backstop mapping.
# CRITICAL: Lua client._encode_request validates outgoing frames with the Lua codec — update protocol.lua
# first or every Neovim start revokes with "encode:invalid_request".
# CRITICAL: vim.json.decode: JSON null ⇒ nil ⇒ the key is ABSENT in Lua. Do not pin null with a vector.
# CRITICAL: in Lua only nil/false are falsy — `""` is truthy, so an `or` chain does not filter empty strings;
# the client checks `~= ""` explicitly.
# CRITICAL: fixture counts are pinned in TWO consumers (vectors.lua 78, protocol.test.ts 78). Bump the Lua one;
# leave the TS one failing until P1.M4.T5.S2 (see Known cross-item effect).
# GOTCHA: .venv has pytest only — no ruff/mypy. The gates are pytest + the Neovim run.sh gate.
# GOTCHA: tests/test_native_socket.py's _PrimeHost.prime_prompt has no **kw; a profile with hints makes the arm
# pass hotwords= — subclass with `def prime_prompt(self, seed, timeout=1.0, **kw)`.
```

## Implementation Blueprint

### Data models and structure

No new classes. Wire shape (v1 `editor-start`, all keys after `context` optional):

```json
{"cmd":"editor-start","version":1,"id":"<uuidv4>","context":"<≤4 KiB UTF-8>","vocabulary_profile":"<name>|default|off"}
```

```python
# voice_typing/editor_protocol.py — REQUIRED set unchanged; the optional field registered apart (mirrors _EVENT_OPTIONAL)
_REQUEST_SPECS: dict = {
    "editor-start": {"cmd", "version", "id", "context"},
    "ping": {"cmd", "id"}, "applied": {"cmd", "id", "seq"}, "stop": {"cmd", "id"},
    "cancel": {"cmd", "id"}, "lost": {"cmd", "id"},
}
# OPTIONAL request fields — allowed by validate_request when present, never required (P1.M4.T5.S1; PRD §4.11).
# `vocabulary_profile` = the adapter's explicit session choice (same names as `voicectl start --vocab`).
# TYPE-ONLY here (any JSON string, even ""); the DAEMON decides what a name means (an unknown name is
# refused at the native handshake with invalid_request — the answer an older daemon gives the field).
_REQUEST_OPTIONAL: dict = {
    "editor-start": {"vocabulary_profile"},
}
```

```lua
-- protocol.lua
M.REQUEST_OPTIONAL_FIELDS = { ["editor-start"] = to_set({ "vocabulary_profile" }) }
local function union(a, b)  -- new set = a ∪ b; NEVER mutate M.REQUEST_FIELDS
  local out = {}
  for k, _ in pairs(a) do out[k] = true end
  for k, _ in pairs(b or {}) do out[k] = true end
  return out
end
M.REQUEST_ALLOWED = {}  -- required ∪ optional: what reject_unknown checks
for cmd, required in pairs(M.REQUEST_FIELDS) do
  M.REQUEST_ALLOWED[cmd] = union(required, M.REQUEST_OPTIONAL_FIELDS[cmd])
end
```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: MODIFY voice_typing/editor_protocol.py (codec first — the daemon is the wire authority)
  - IMPLEMENT: _REQUEST_OPTIONAL as above (next to _REQUEST_SPECS); in validate_request's editor-start branch:
      _reject_unknown(obj, _REQUEST_SPECS["editor-start"] | _REQUEST_OPTIONAL.get(cmd, set()))
      … existing version/id/context checks …
      if "vocabulary_profile" in obj:            # OPTIONAL string: absent ⇒ unchanged
          _require_str(obj, "vocabulary_profile")   # non-string (3, true, null, [], {}) ⇒ invalid_request
    placed in Layer 1 (shape) BEFORE the version-value and context-size checks.
  - UPDATE: the validate_request docstring ("editor-start may carry an optional string vocabulary_profile").
  - PRESERVE: every existing verdict; request_kind(); _require_str's allow_empty default (do NOT add a
    non-empty rule — `""` is a vector-pinned ACCEPT).
  - NAMING/PLACEMENT: module-level `_REQUEST_OPTIONAL` directly below `_REQUEST_SPECS` / `_POST_START_CMDS`.

Task 2: MODIFY tests/fixtures/editor_v1.json (text edit; insertions only)
  - INSERT after the object of "req.start.ok.003" (its closing `  },`) three OK cases, and after the object of
    "req.start.bad.unknown-field" two BAD cases — exact JSON in "Implementation Patterns" below.
  - VERIFY: `timeout 30 .venv/bin/python -c "import json;d=json.load(open('tests/fixtures/editor_v1.json'));print(len(d['cases']))"`
    → 101; `git diff --numstat -- tests/fixtures/editor_v1.json` → `<N> 0` (zero deletions).
  - FORBIDDEN: regenerating the file with json.dump; touching $note/limits/codes/pad_tables or any existing case.

Task 3: MODIFY tests/test_editor_protocol.py (direct unit tests, no fixture)
  - ADD: test_editor_start_vocabulary_profile_optional_string (absent ⇒ ok; "linux"/"off"/"" ⇒ returned
    unchanged; 3, True, None, ["linux"], {} ⇒ ProtocolError code "invalid_request"; lone surrogate ⇒ invalid_request;
    detail never contains the value)
  - ADD: test_editor_start_vocabulary_profile_shape_error_precedes_version_and_size
    ({"vocabulary_profile":3,"version":2} ⇒ invalid_request, NOT unsupported_version; with a 5 KiB context too)
  - ADD: test_request_specs_editor_start_required_set_unchanged (the required set is still exactly
    {"cmd","version","id","context"}; _REQUEST_OPTIONAL["editor-start"] == {"vocabulary_profile"})

Task 4: MODIFY voice_typing/daemon.py (handshake → begin → worker → _start_fenced; refusal + backstop)
  - ADD to _NATIVE_START_FAILURE (:565): "vocab-unknown": "load_failed"  (comment: handshake already refuses an
    unknown adapter profile BEFORE reserving; this backstop only covers a profile vanishing between the
    handshake and the arm — end PROMPTLY, never park until the 30 s Start cap).
  - ADD method VoiceTypingDaemon.refuse_unknown_native_profile(self, profile: object) -> str | None (next to
    _resolve_vocab): "off"/"default" ⇒ None (no store read); self._vocabulary_store() is None ⇒ None;
    try store.effective(profile) — VocabularyError with code == "unknown_profile" ⇒ "invalid_request";
    ANY other VocabularyError / OSError / Exception ⇒ None (a broken store never refuses — the arm degrades
    with its one warning). Never raises, never logs the name.
  - MODIFY begin_native_start (:4224): new keyword-only param vocabulary_profile: str | None = None; add
    "vocabulary_profile": vocabulary_profile to the worker thread's kwargs dict.
  - MODIFY _native_start_worker (:4882): new kwarg vocabulary_profile: str | None = None; pass
    vocabulary_profile=vocabulary_profile to _start_fenced (REPLACE the hard-coded `vocabulary_profile=None  # …T5`).
  - MODIFY ControlServer._native_handshake (:6360): right after validate_request succeeds and BEFORE
    reserve_native: profile = obj.get("vocabulary_profile"); if profile is not None and
    d.refuse_unknown_native_profile(profile) is not None ⇒ write_reject(conn, "invalid_request");
    logger.info("voice-typing native: rejected first frame (%s)", "invalid_request"); return None.
    Pass vocabulary_profile=profile to d.begin_native_start(…).
  - CHECK: grep callers of begin_native_start / _native_start_worker in tests/ — keyword-only defaults keep them valid.

Task 5: CREATE tests/test_native_vocab_profile.py (hermetic; imports test_native_socket as tns)
  - FOLLOW: tns._build_env / tns.Client(e.path) + c.send(frame) (tns._editor_start :228 shows the 4 lines) /
    tns._until / the refusal helper at tns :421-448; xdg_store fixture copied from tests/test_control_socket.py:510.
  - IMPLEMENT tests:
      test_editor_start_profile_arms_with_it          (store with "linux"; frame carries it; `starting` then
        `listening`; e.d._vocab.profile == "linux"; a recorder around e.d._start_fenced saw vocabulary_profile="linux")
      test_editor_start_without_profile_passes_none   (recorder sees vocabulary_profile None / absent)
      test_editor_start_unknown_profile_refused_before_reserve ({"ok": False, "error": "invalid_request"} + EOF;
        e.d._native is None; no worker; host never spawned)
      test_editor_start_off_and_default_need_no_store (fresh XDG dir, no file ⇒ `starting` for both)
      test_editor_start_broken_store_does_not_refuse  (garbage JSON store + "linux" ⇒ `starting`/`listening`)
      test_native_arm_vocab_unknown_ends_promptly     (monkeypatch e.d.refuse_unknown_native_profile → None;
        unknown "nope" ⇒ `ended` reason "load_failed" WITHOUT firing the Start-cap timer)
  - HOST: class _KwPrimeHost(tns._PrimeHost) with prime_prompt(self, seed, timeout=1.0, **kw) recording
    len(kw.get("hotwords") or []) — counts only.
  - PLACEMENT: tests/ root beside the other native suites; header: "NO real model / NO CUDA / NO mic".

Task 6: MODIFY integrations/neovim/lua/voice_typing/protocol.lua (Lua codec; vectors.lua depends on it)
  - IMPLEMENT: M.REQUEST_OPTIONAL_FIELDS + union + M.REQUEST_ALLOWED as above (after M.REQUEST_CMDS);
    reject_unknown(obj, M.REQUEST_ALLOWED[cmd]) in BOTH places of M.validate_request;
    after require_str(obj, "context") and BEFORE `if version ~= M.PROTOCOL_VERSION`:
      if obj["vocabulary_profile"] ~= nil then require_str(obj, "vocabulary_profile") end
  - UPDATE header :4 to "(101 cases; 83 applicable here)". PRESERVE the event side and error vocabulary.

Task 7: MODIFY integrations/neovim/tests/vectors.lua
  - UPDATE: T.eq(applicable, 83, "expected exactly 83 applicable cases (request+event+truncate+frame; +5 editor-start vocabulary_profile vectors, P1.M4.T5.S1)")
    and the comment "request vectors (34)" → "(39)". Nothing else.

Task 8: MODIFY integrations/neovim/lua/voice_typing/client.lua then actions.lua then init.lua (setting plumbing)
  - client.lua: Client.new stores `_vocabulary_profile = deps.vocabulary_profile`; _on_connected builds
    `local frame = {cmd=…, version=…, id=…, context=…}` then adds frame.vocabulary_profile ONLY when
    type(self._vocabulary_profile) == "string" and self._vocabulary_profile ~= ""; update the start() comment.
  - actions.lua: in M.new after pin_opts normalise deps.vocabulary_profile ONCE (trimmed non-empty string ⇒
    keep; otherwise `warn(VOCAB_PROFILE_IGNORED)` once and nil); in start() `spec.vocabulary_profile = vocabulary_profile`
    (nil ⇒ no key); in build_callbacks' on_error, after finish(...), when code == "invalid_request" and a
    profile is set ⇒ warn(string.format(VOCAB_REJECTED_NOTICE, vocabulary_profile)). Add both constants beside
    RECOVER_HINT; add the dep to the header's deps list.
  - init.lua: `vocabulary_profile = opts.vocabulary_profile ~= nil and opts.vocabulary_profile or deps.vocabulary_profile`
    in the actions_mod.new table (next to send_context :155); document `vocabulary_profile` in the opts comment.

Task 9: MODIFY integrations/neovim/tests/client_fake_test.lua (+ setup_test.lua or actions_test.lua)
  - client_fake_test.lua: build(callbacks, opts) forwards `vocabulary_profile = opts and opts.vocabulary_profile or nil`
    into Client.new; NEW section "25. vocabulary_profile rides editor-start ONLY when set" (cases in
    "Implementation Patterns").
  - setup_test.lua (Level 2f) or actions_test.lua (Level 2e): setup/new with vocabulary_profile = "linux" ⇒
    s.clients[1].spec.vocabulary_profile == "linux"; with 3 and with "" ⇒ exactly one warning containing
    "vocabulary_profile" and spec.vocabulary_profile == nil; s.clients[1].spec.callbacks.on_error("invalid_request")
    with a profile set ⇒ one s.warnings entry containing 'vocabulary_profile="linux"'.

Task 10: DOCS (Mode A) — integrations/neovim/doc/voice_typing.txt + integrations/neovim/README.md
  - voice_typing.txt SETUP options: add a `vocabulary_profile` entry (wrap at 78 cols, tab-indented like `deps`).
  - README settings table: new row `vocabulary_profile` | `nil` | …; a short paragraph under the table.
  - STATE: optional; a profile name from `voicectl vocab list`, or `default`, or `off`; same semantics as
    `--vocab`; beats the saved `voicectl vocab use` selection; `voicectl start --vocab` still wins; sent on
    every start ONLY when set; an unknown profile or an older daemon ⇒ the daemon refuses the start with
    `invalid_request` and Neovim says so — update the daemon or remove the setting. No numbers the code
    does not enforce (no hint counts, no latency claims).

Task 11: RUN the Validation Loop (all levels) and fix at the first red.
```

### Implementation Patterns & Key Details

**Exact fixture insertions** (indent exactly as shown; the id is the fixture's canonical one):

```json
  {
   "name": "req.start.ok.vocab-profile",
   "kind": "request",
   "frame": {
    "cmd": "editor-start",
    "version": 1,
    "id": "123e4567-e89b-42d3-a456-426614174000",
    "context": "x",
    "vocabulary_profile": "linux"
   },
   "expect": {
    "ok": true
   }
  },
  {
   "name": "req.start.ok.vocab-off",
   "kind": "request",
   "frame": {
    "cmd": "editor-start",
    "version": 1,
    "id": "123e4567-e89b-42d3-a456-426614174000",
    "context": "",
    "vocabulary_profile": "off"
   },
   "expect": {
    "ok": true
   }
  },
  {
   "name": "req.start.ok.vocab-empty",
   "kind": "request",
   "frame": {
    "cmd": "editor-start",
    "version": 1,
    "id": "123e4567-e89b-42d3-a456-426614174000",
    "context": "x",
    "vocabulary_profile": ""
   },
   "expect": {
    "ok": true
   }
  },
```

```json
  {
   "name": "req.start.bad.vocab-type",
   "kind": "request",
   "frame": {
    "cmd": "editor-start",
    "version": 1,
    "id": "123e4567-e89b-42d3-a456-426614174000",
    "context": "x",
    "vocabulary_profile": 3
   },
   "expect": {
    "ok": false,
    "code": "invalid_request"
   }
  },
  {
   "name": "req.start.bad.vocab-bool",
   "kind": "request",
   "frame": {
    "cmd": "editor-start",
    "version": 1,
    "id": "123e4567-e89b-42d3-a456-426614174000",
    "context": "x",
    "vocabulary_profile": true
   },
   "expect": {
    "ok": false,
    "code": "invalid_request"
   }
  },
```

**Python codec** (editor-start branch, shape layer):

```python
    if cmd == "editor-start":
        _reject_unknown(obj, _REQUEST_SPECS["editor-start"] | _REQUEST_OPTIONAL.get(cmd, set()))
        if "version" not in obj:
            raise ProtocolError("invalid_request", "missing field 'version'")
        if type(obj["version"]) is not int:
            raise ProtocolError("invalid_request", "field 'version': expected int")
        _require_id(obj)
        context = _require_str(obj, "context")
        if "vocabulary_profile" in obj:  # OPTIONAL string (P1.M4.T5.S1): absent ⇒ unchanged
            _require_str(obj, "vocabulary_profile")  # non-string ⇒ invalid_request (never coerced)
        # Layer 2 — protocol version; Layer 3 — context size: UNCHANGED below this line
```

**Daemon** — refusal at the handshake and the carrier to the arm:

```python
    def refuse_unknown_native_profile(self, profile: object) -> str | None:
        """P1.M4.T5.S1 (PRD §4.11): may an editor-start carrying THIS adapter profile reserve?
        Called BEFORE reserve_native: an unknown EXPLICIT name is refused with ONE
        {"ok":false,"error":"invalid_request"} line and NOTHING reserved — the same answer an
        older daemon gives the field, so adapters handle one case. "off"/"default" never touch
        the store; a broken/unreadable store NEVER refuses (the arm proceeds vocabulary-off with
        its one warning). Never raises; never logs the name."""
        if not isinstance(profile, str) or profile in ("off", "default"):
            return None
        store = self._vocabulary_store()
        if store is None:
            return None
        try:
            store.effective(profile)
        except VocabularyError as exc:
            return "invalid_request" if exc.code == "unknown_profile" else None
        except Exception:  # OSError or a misbehaving store: refuse nothing (codes-only rule stands)
            return None
        return None
```

```python
        # in _native_handshake, after `obj = validate_request(peek)` and its except block:
        profile = obj.get("vocabulary_profile")  # OPTIONAL (P1.M4.T5.S1): absent ⇒ no adapter choice
        if profile is not None and d.refuse_unknown_native_profile(profile) is not None:
            write_reject(conn, "invalid_request")
            logger.info("voice-typing native: rejected first frame (%s)", "invalid_request")
            return None
        res = d.reserve_native(conn, obj["id"], on_end=None)
        …
        sess.started = d.begin_native_start(
            sess.token, seed=seed, on_committed=sess.on_committed, vocabulary_profile=profile
        )
```

**Neovim client** (frame builder; default stays byte-identical):

```lua
function Client:_on_connected(context_text)
  if self._terminal then return end
  self:_set_state("starting")
  local frame = {
    cmd = "editor-start",
    version = P.PROTOCOL_VERSION,
    id = self._id,
    context = P.truncate_utf8(context_text or "", P.MAX_CONTEXT_BYTES),
  }
  -- P1.M4.T5.S1: the adapter's explicit vocabulary profile rides the start frame ONLY when
  -- configured — a default frame stays byte-identical (an older daemon rejects unknown keys).
  if type(self._vocabulary_profile) == "string" and self._vocabulary_profile ~= "" then
    frame.vocabulary_profile = self._vocabulary_profile
  end
  local line, err = self:_encode_request(frame)
  … (unchanged)
```

**Neovim actions** (normalise once; name the cause on the one refusal a profile can draw):

```lua
local VOCAB_PROFILE_IGNORED = "voice-typing: vocabulary_profile must be a non-empty profile name — setting ignored"
local VOCAB_REJECTED_NOTICE = "voice-typing: the daemon rejected the start (invalid_request) while vocabulary_profile=%q was set "
  .. "— the profile is unknown to it (`voicectl vocab list`) or the daemon is too old for this setting (update it, or remove the setting)"

-- in M.new(deps), after pin_opts:
local vocabulary_profile = nil
local raw_profile = deps.vocabulary_profile
if raw_profile ~= nil then
  local trimmed = type(raw_profile) == "string" and raw_profile:match("^%s*(.-)%s*$") or nil
  if trimmed and trimmed ~= "" then
    vocabulary_profile = trimmed
  else
    warn(VOCAB_PROFILE_IGNORED) -- ONCE, fixed words, no value echoed
  end
end
-- in start(), after spec.callbacks = build_callbacks(rec):
spec.vocabulary_profile = vocabulary_profile -- nil ⇒ no key on the spec
-- in build_callbacks, on_error:
on_error = function(code)
  if stale() then return end
  if sl.on_error then sl.on_error(code) end
  finish(rec, "error", code, nil)
  if code == "invalid_request" and vocabulary_profile then
    warn(string.format(VOCAB_REJECTED_NOTICE, vocabulary_profile))
  end
end,
```

**Lua client test (section 25)**:

```lua
do
  local env = build(nil, {})
  env.start_ok("hello")
  local line = env.ft.writes[1].line
  T.ok(line:find("vocabulary_profile", 1, true) == nil, "25: default frame has NO vocabulary_profile")
  local frame = vim.json.decode(line)
  local n = 0; for _ in pairs(frame) do n = n + 1 end
  T.eq(n, 4, "25: default editor-start keeps exactly cmd/version/id/context")
  T.ok(select(1, P.validate_request(frame)), "25: default frame validates")

  local env2 = build(nil, { vocabulary_profile = "linux" })
  env2.start_ok("hello")
  local line2 = env2.ft.writes[1].line
  T.ok(line2:find('"vocabulary_profile":"linux"', 1, true) ~= nil, "25: set profile is on the wire")
  T.ok(select(1, P.validate_request(vim.json.decode(line2))), "25: the frame passes the codec")

  for _, bad in ipairs({ 3, true, "" }) do
    local e3 = build(nil, { vocabulary_profile = bad })
    e3.start_ok("x")
    T.ok(e3.ft.writes[1].line:find("vocabulary_profile", 1, true) == nil, "25: non-string/empty never sent")
  end
end
```

### Integration Points

```yaml
WIRE:
  - schema: "editor-start gains the OPTIONAL string vocabulary_profile (Python _REQUEST_OPTIONAL, Lua
             M.REQUEST_OPTIONAL_FIELDS; TS in P1.M4.T5.S2). No event changes. No new error codes."
  - precedence: "socket `vocab` > adapter `vocabulary_profile` > saved selection — unchanged (_resolve_vocab)"
DAEMON:
  - handshake: "unknown explicit profile ⇒ {ok:false,error:invalid_request} + EOF before reserve_native"
  - backstop: "_NATIVE_START_FAILURE['vocab-unknown'] = 'load_failed'"
CONFIG: none (no new config.toml key; the setting lives in the adapter)
NEOVIM:
  - setup option: "vocabulary_profile (string|nil); deps.vocabulary_profile = injection seam"
  - client spec: "spec.vocabulary_profile → Client._vocabulary_profile → editor-start frame (only when set)"
DOCS:
  - integrations/neovim/doc/voice_typing.txt: "SETUP options list"
  - integrations/neovim/README.md: "settings table + paragraph"
CROSS-ITEM:
  - "integrations/pi/test/protocol.test.ts will report exactly 4 failing assertions after this item
     (count 78→83 and the three req.start.ok.vocab-* cases) until P1.M4.T5.S2 lands the TS codec field.
     EXPECTED. Do not edit protocol.ts/protocol.test.ts and do not weaken the vectors."
```

## Validation Loop

### Level 1: Syntax & Style (Immediate Feedback)

```bash
# No linters in .venv (pytest only). Syntax of every edited Python file:
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python -m py_compile voice_typing/editor_protocol.py voice_typing/daemon.py tests/test_editor_protocol.py tests/test_native_vocab_profile.py   # bash timeout 90
# Lua syntax of every module (the run.sh Level-1 form):
for f in integrations/neovim/lua/voice_typing/*.lua; do SYNTAX_FILE="$f" timeout 20 nvim --headless -u NONE -i NONE -n \
  -c 'lua assert(loadfile(os.getenv("SYNTAX_FILE")))' -c 'qa!' || echo "SYNTAX FAIL $f"; done   # bash timeout 120
# Fixture integrity:
timeout 30 .venv/bin/python -c "import json;d=json.load(open('tests/fixtures/editor_v1.json'));print(len(d['cases']))"   # → 101
git diff --numstat -- tests/fixtures/editor_v1.json                              # second column MUST be 0
# Expected: no output from the loops, 101, and insertions-only. Fix before proceeding.
```

### Level 2: Unit Tests (Component Validation)

```bash
# Codec + shared vectors (the contract's gate):
timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol_vectors.py tests/test_editor_protocol.py -q    # bash timeout 180
# New native handshake suite + the landed vocabulary daemon suite (regression of _start_fenced):
timeout 180 .venv/bin/python -m pytest tests/test_native_vocab_profile.py tests/test_daemon_vocab.py -q --tb=short   # bash timeout 240
# Native suites that exercise the handshake/worker (regression — all hermetic, fake hosts):
timeout 300 .venv/bin/python -m pytest tests/test_native_socket.py tests/test_native_lifecycle.py tests/test_native_teardown.py \
  tests/test_native_stop_drain.py tests/test_native_recover.py -q --tb=short                                           # bash timeout 360
# Daemon regression (AGENTS.md: expected 292 passed / 0 failed; ~16 s):
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no                                                 # bash timeout 560
# Expected: all pass. Any FAILED name is a NEW failure — fix the implementation, never the assertion's intent.
```

### Level 3: Integration Testing (System Validation)

```bash
# The Neovim Lua gate (Levels 1-3 incl. the real libuv-pipe suite vs the Python fake peer):
timeout 150 integrations/neovim/tests/run.sh                                                                               # bash timeout 200
# Expected: exit 0; Level 2 prints "vectors 83/83 OK (18 pad cases skipped …)" and "client fake suite OK";
# Levels 2c-2h print their own OK lines. If a level wedges, its inner timeout fires — see Cleanup below.
```

No live daemon is needed for this item. A MANUAL end-to-end check is optional and only if the systemd unit is
already up: `timeout 15 .venv/bin/voicectl status` (bash 30) for liveness, then in a headless nvim with
`setup{ vocabulary_profile = 'linux' }` (profile created via `timeout 30 .venv/bin/voicectl vocab add systemd
--profile linux`) run `vt.start()` and read `timeout 15 .venv/bin/voicectl status` → the vocabulary line shows
the `linux` profile. Do NOT start a daemon for this; skip the check if none is running.

### Level 4: Creative & Domain-Specific Validation

```bash
# Cross-language parity of the NEW cases only (each codec, one process, no suite):
timeout 60 .venv/bin/python -c "
from voice_typing import editor_protocol as ep
i='123e4567-e89b-42d3-a456-426614174000'
ok=lambda p:{**{'cmd':'editor-start','version':1,'id':i,'context':'x'},'vocabulary_profile':p}
for p in ('linux','off',''): assert ep.validate_request(ok(p))
for p in (3,True,None,['linux'],{}):
    try: ep.validate_request(ok(p)); raise SystemExit('ACCEPTED %r'%p)
    except ep.ProtocolError as e: assert e.code=='invalid_request'
print('python codec OK')"                                                                                               # bash timeout 90
# Default-frame byte-identity guard in the Lua sources (no key unless set):
grep -n 'vocabulary_profile' integrations/neovim/lua/voice_typing/client.lua   # only inside the `if type(...) == "string" and ... ~= ""` guard
# Scope guard — ONLY the intended files changed:
git status --short          # expected: the files in "Desired Codebase tree" + the new test file; NOTHING under integrations/pi/
# Privacy guard — no profile-name/entry logging in daemon.py's new code:
grep -n 'refuse_unknown_native_profile' -A18 voice_typing/daemon.py | grep -n 'profile!' || echo "OK: name never formatted into a log"
# Expected: all pass. Pi suite: NOT run here (see Known cross-item effect).
```

**Cleanup** (only if a timed command came back `124` or the repo is left in a bad state — each under timeout):

```sh
timeout 30 .venv/bin/voicectl quit 2>/dev/null || true; systemctl --user stop voice-typing 2>/dev/null || true
pkill -TERM -f 'voice-typing-daemon|recorder_host' 2>/dev/null || true; pkill -KILL -f 'voice-typing-daemon|recorder_host' 2>/dev/null || true
rm -f integrations/neovim/tests/.pipe_test.sock     # run.sh removes it itself; a stray one pollutes git status
```

## Final Validation Checklist

### Technical Validation

- [ ] Level 1: py_compile clean, every Lua module loads, fixture = 101 cases, numstat deletions = 0
- [ ] Level 2: `tests/test_editor_protocol_vectors.py` + `tests/test_editor_protocol.py` green (bash 180)
- [ ] Level 2: `tests/test_native_vocab_profile.py` + `tests/test_daemon_vocab.py` green (bash 240)
- [ ] Level 2: the five native suites green (bash 360); `tests/test_daemon.py` 292 passed / 0 failed (bash 560)
- [ ] Level 3: `integrations/neovim/tests/run.sh` exit 0, "vectors 83/83 OK" (bash 200)
- [ ] `git status --short` shows no file under `integrations/pi/`, no `tasks.json`/`prd_snapshot.md`/`PRD.md`

### Feature Validation

- [ ] Every Success Criterion above is met and is backed by a test that FAILS when the behaviour is wrong
- [ ] Default Neovim frame still exactly `cmd/version/id/context`; profile on the wire only when configured
- [ ] Unknown profile refused before reservation; `off`/`default` need no store; broken store never refuses
- [ ] Arm-time `vocab-unknown` ends promptly (`load_failed`), never a 30 s park
- [ ] Mis-typed Neovim setting: one warning, dictation still works

### Code Quality Validation

- [ ] Optional-field pattern mirrored (Python `_REQUEST_OPTIONAL` ↔ `_EVENT_OPTIONAL`; Lua
      `M.REQUEST_OPTIONAL_FIELDS` ↔ `M.EVENT_OPTIONAL_FIELDS`); required sets unchanged
- [ ] No new error codes, no event schema change, no config key, no root-README edit
- [ ] Logs/errors: codes and counts only; Neovim warnings name only the user's own configured profile
- [ ] File placement matches the Desired tree; `stale()` guards kept on every client callback closure

### Documentation & Deployment

- [ ] `voice_typing.txt` SETUP options + README settings table/paragraph describe the option exactly as shipped
- [ ] The "older daemon answers invalid_request" behaviour is documented and matches the code
- [ ] No environment variable added

---

## Anti-Patterns to Avoid

- ❌ Do not add `vocabulary_profile` to the REQUIRED set or make `""` invalid — the codec is type-only; vectors pin it
- ❌ Do not regenerate `editor_v1.json` with `json.dump`, or reorder/reformat any existing case
- ❌ Do not pin JSON `null` with a vector (Lua cannot see the key)
- ❌ Do not validate the profile only at arm time — a native session would park 30 s and report `timeout`
- ❌ Do not refuse the handshake on a broken/unreadable store — "a broken store must not block plain dictation"
- ❌ Do not put the Neovim key on the frame unconditionally (`vocabulary_profile = nil` on a Lua table is fine
      only because it creates no key — never send a literal null or "")
- ❌ Do not `error()` on a mis-typed setup option — it would abort the whole `setup()` (no command, no plugs)
- ❌ Do not touch `integrations/pi/**`, `voice_typing/ctl.py`, the root `README.md`, or any orchestrator file
- ❌ Do not "fix" the expected interim Pi failures by weakening vectors or editing `protocol.ts`
- ❌ Do not log or echo a profile name from the daemon; do not log hint entries anywhere
- ❌ Do not run a command without both timeouts; do not grep the fixture to the terminal

---

**Confidence Score**: 8/10 — the codecs, fixture, harnesses and daemon call chain are anchored and verified by
reading; the handshake refusal and the arm-time backstop close a real wedge this wire path would otherwise
introduce. Residual risk: the exact shape of `setup_test.lua`'s state helpers (the implementer adapts the
assertions to its `s.clients`/`s.warnings` collectors), and the one-item window in which the Pi vector suite is
red by design until P1.M4.T5.S2.

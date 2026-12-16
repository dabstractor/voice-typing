# P1.M4.T5.S1 — research notes (HEAD 6272483, 2026-12-16)

Facts verified by reading the code (no daemon, no GPU, no long-running command).

## What exists today

- `voice_typing/editor_protocol.py`: `_REQUEST_SPECS["editor-start"] = {"cmd","version","id","context"}` (~:318),
  `validate_request` editor-start branch (~:338-358) does `_reject_unknown` → version type → `_require_id` →
  `_require_str(context)` → version value → context size. The module ALREADY has an optional-field pattern for
  events: `_EVENT_OPTIONAL` (~:385) consumed as `optional = _EVENT_OPTIONAL.get(event, set())` +
  `_reject_unknown(obj, spec | optional)` — the template to mirror for requests (`_REQUEST_OPTIONAL`).
- `integrations/neovim/lua/voice_typing/protocol.lua`: `M.REQUEST_FIELDS` :62-69 (closed sets via `to_set`),
  `M.EVENT_OPTIONAL_FIELDS` :98-100 (the same pattern), `reject_unknown` :199, `M.validate_request` :243-284.
  Header comment says "87 cases; 69 applicable here" — STALE (fixture has 96 cases, 78 applicable).
- `tests/fixtures/editor_v1.json`: 96 cases = request 34 + event 31 + truncate 8 + frame 5 + pad 18.
  indent=1 JSON, real Unicode, the only escapes are `\ud800` (masked by the Lua consumers). NO per-case
  applicability marker — every language consumes every `request` case.
- Count assertions pinned to 78: `integrations/neovim/tests/vectors.lua` (`T.eq(applicable, 78, …)`, comment
  "request vectors (34)") and `integrations/pi/test/protocol.test.ts` ("all 69 applicable vector kinds …",
  `applicable === 78`). Adding N request vectors ⇒ both must become 78+N (Lua here, TS in P1.M4.T5.S2).
- `integrations/neovim/tests/client_fake_test.lua`: `build(callbacks, opts)` (:112) constructs `Client.new{…}`
  with a fake transport whose `writes[1].line` is the first physical frame (asserted with `string:find`).
- `integrations/neovim/tests/setup_test.lua`: `make_factory(s)` :107 records fake clients in `s.clients[n].spec`;
  `s.warnings` collected by `warn` (:168). `actions_test.lua` records specs via `client_factory = function(spec)` :390.
- `client.lua`: `Client.new(deps)` :91 stores deps fields; `start(context_text)` :139 → transport connect →
  `_on_connected(context_text)` :535 builds the editor-start table; `_encode_request` :573 VALIDATES via
  `P.validate_request` before encoding ⇒ the Lua codec must accept the field or the client revokes with
  "encode:invalid_request".
- `actions.lua`: `M.new(deps)` :71 — `pin_opts = { send_context = deps.send_context ~= false, … }` :90;
  `start()` builds `spec` from `deps.client_deps` + `path` + `callbacks` (:288-298) → `deps.client_factory(spec)`
  → `rec.client:start(seed_text)`. `build_callbacks(rec)` :163 fans callbacks out; `on_error(code)` :220 →
  `finish(rec, "error", code, nil)` which warns `"voice-typing: dictation failed (<code>)"` :155.
  For `kind == "ended"` only shutdown / target_lost / recoverable cases warn — `ended{load_failed}` is silent.
- `init.lua`: `M.setup(opts)` :117; `send_context = deps.send_context` :155 inside `actions_mod.new({...})`.
- Daemon: `_native_start_worker` :4882 calls `_start_fenced(..., vocabulary_profile=None)  # adapter profiles
  arrive in T5` (:4900-4908) — the hard-coded None this item replaces. `begin_native_start(token, *, seed,
  streaming, on_committed)` :4224 spawns the worker with a fixed kwargs dict. `ControlServer._native_handshake`
  :6360: `validate_request(peek)` → `write_reject` | `reserve_native` → `starting` → `begin_native_start`.
- `_resolve_vocab` :3607 already implements: explicit str "off" → no store read; non-str → "vocab-unknown";
  `store.effective(name)` raising `unknown_profile` for an EXPLICIT name → "vocab-unknown" (refusal); any
  other store failure → vocabulary off + one codes-only warning, arm proceeds.
- `_NATIVE_START_FAILURE` :565 maps only load-failed / seed-unconfirmed / prompt-unconfirmed → `load_failed`.
  In `_native_start_worker`, an unmapped `out.reason` ends NOTHING (assumes "someone ended us already") ⇒ an
  arm refused with "vocab-unknown" would park in STARTING until the 30 s Start cap → `ended{reason:"timeout"}`.
  This item introduces the first wire path that can produce it for a native session ⇒ add the backstop.
- `vocabulary.py`: `VocabularyStore.effective(choice)` :361 raises `VocabularyError("unknown_profile", …)` :351;
  `default_store()` resolves XDG_CONFIG_HOME at CALL time (fixture `xdg_store`, tests/test_control_socket.py:510).
- Native test harness: `tests/test_native_socket.py` — `_build_env(tmp_path, monkeypatch, *, cfg=None,
  host_cls=_BHost)` :187 (production daemon + ControlServer on a private socket, fake clock/timers),
  `_editor_start(e, sid=SID, context="")` :228 = `Client(e.path)` + `c.send({...})`, `_PrimeHost` :74
  (`prime_prompt(self, seed, timeout=1.0)` — NO `**kw`, so a profile with hints needs a `**kw` subclass),
  `_until(fn)` :107. Cross-module import pattern: `import test_daemon as td` (tests/test_daemon_vocab.py).
- Tooling: `.venv/bin` has pytest only (no ruff/mypy). `nvim` v0.12.6 present. Pi suite runs via
  `node --test test/…` in `integrations/pi` (package.json "test") — NOT this item's gate.

## Decisions taken (PRD line 13 rule: an open decision is settled by the stated default)

1. Codec is TYPE-ONLY: any JSON string (incl. `""`) passes all three codecs; the DAEMON decides what a name
   means. Mirrors the landed generic wire field `"vocab"` (type check, daemon re-validates).
2. JSON `null` for the optional field is NOT pinned by a vector: `vim.json.decode` turns a null-valued key
   into nil (= absent) in Lua, so Lua cannot distinguish it; Python (and TS) reject it. Harmless: the daemon's
   Python codec is the wire authority and no adapter can emit it (nil keys are never encoded).
3. Unknown explicit profile on editor-start → refused at the HANDSHAKE, before `reserve_native`, with the
   one-line `{"ok":false,"error":"invalid_request"}` + EOF — the SAME answer an older daemon gives the unknown
   field, so adapters handle exactly one refusal. `"off"`/`"default"` never touch the store; a broken store
   never refuses (arm proceeds vocabulary-off). Backstop: arm-time `vocab-unknown` maps to a prompt
   `load_failed` end instead of parking until the Start cap.
4. Neovim normalizes the setting in `actions.new`: a non-empty string (trimmed) is sent; anything else warns
   ONCE with fixed words and is treated as unset (an optional enhancement never blocks dictation).
5. `setup({ vocabulary_profile = … })` is the documented top-level form; `deps.vocabulary_profile` is honoured
   as the injection seam (same relationship `opts.indicator`/`deps.indicator` already has).

## Handoff to P1.M4.T5.S2 (Pi) — KNOWN interim state after this item lands

The shared fixture gains 5 `request` vectors (34 → 39; applicable 78 → 83; total 96 → 101):

| vector | frame field | expect |
|---|---|---|
| `req.start.ok.vocab-profile` | `"vocabulary_profile": "linux"` | ok |
| `req.start.ok.vocab-off` | `"vocabulary_profile": "off"` | ok |
| `req.start.ok.vocab-empty` | `"vocabulary_profile": ""` | ok (type-only codec) |
| `req.start.bad.vocab-type` | `"vocabulary_profile": 3` | invalid_request |
| `req.start.bad.vocab-bool` | `"vocabulary_profile": true` | invalid_request |

Until S2 lands the TS codec field, `integrations/pi/test/protocol.test.ts` fails on exactly 4 assertions:
the `applicable === 78` count (now 83) and the three `req.start.ok.vocab-*` cases (TS rejects the key as
unknown today). S2 must: add the optional field to the TS closed schema (type-only, mirror
`EVENT_OPTIONAL_FIELDS`), bump its count to 83, refresh the stale "(87 cases; 69 applicable here)" header in
`integrations/pi/protocol.ts:4`, and emit the field ONLY when the Pi setting is configured. Do NOT "fix" the
interim by weakening vectors or by editing protocol.ts in this item.

## Paths not taken

- Validating the profile only at arm time (`_resolve_vocab`): leaves a native session parked for 30 s on a
  typo and reports `timeout` — rejected; the handshake refusal is immediate and specific enough once the
  adapter names the cause (it knows what it sent).
- Extending `ended` with a detail field for a clearer reason: widens the event schema in three codecs and the
  vectors for a case the handshake now prevents — out of scope.
- Refusing a mis-typed Neovim setting with `error()`: would abort the whole `setup()` (no command, no plugs).

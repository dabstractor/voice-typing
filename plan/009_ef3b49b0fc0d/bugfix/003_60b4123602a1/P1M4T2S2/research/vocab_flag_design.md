# Research — P1.M4.T2.S2: `--vocab NAME|default|off` on the six arm commands

Verified against the live tree (ctl.py / daemon.py / vocabulary.py at HEAD, before P1.M4.T2.S1 merges).
S1 is treated as a contract: it adds `vocab` to `_COMMANDS`, a `vocab_args` REMAINDER positional AFTER
`id`, `_run_vocab`, and a `vocab` intercept as the FIRST check of main()'s validate block.

## §1 What exists (consumed, never rebuilt)

- `ctl._build_parser()` :611 — one optional positional `cmd` (:662), one optional positional `id`
  (:665, `recover [ID]`), `--copy`, `--context-stdin` (:677). `parse_argv` :687 maps argparse's own
  SystemExit(2) → 64 (a missing option value for `--vocab` therefore exits 64 for free).
- `ctl.main` :803 — validate block :846-883 (`--copy`, `--context-stdin` command pairing, `id`/recover),
  the `hotkey` branch, socket resolution :908, the send block: `extra = {"copy": True} if … else None`,
  the `context_route` block builds `extra = {"context": text_in}` (+ `mode`), arm commands go through
  `_send_command_with_loading_hint(socket_path, wire_cmd, extra=extra)` (:521-544).
- Wire: `send_command` :486 sends `json.dumps({"cmd": cmd, **(extra or {})})` — `extra["vocab"]` rides as
  the TOP-LEVEL request field `"vocab"`. No protocol change needed.
- `daemon.ControlServer._dispatch` :5467 — toggle group (:5478-5497) and start group (:5498-5508) each
  do `toggle()` / `toggle(streaming=mode)`; `start-context` :5509-5521 rejects with fixed shapes that
  include `"context_seeded": False`. `_cmd_streaming(cmd)` → None for plain toggle/start, False for the
  `-block` names, True for the `-stream` names.
- Real daemon signatures: `start(self, streaming=None)` :4492, `toggle(self, streaming=None)` :4518,
  `start_context(self, context, *, streaming=None, timeout=…)` :4425 — NONE accepts `vocab` yet (that is
  P1.M4.T3.S2's edit; see §5).
- `VocabularyStore.effective(choice)` :361 — `"off"` → empty; `"default"` → default list (works with NO
  store file); a NAME must be a key of `profiles`, else `VocabularyError("unknown_profile", …)`. Reads go
  through `_read_state` :304 — "LOCK_SH read when the store exists; else the empty schema, creating
  NOTHING", so validating on a fresh install leaves no file/`.lock` behind. A malformed file raises
  `VocabularyError("broken_store", …)`. Codes: `unknown_profile | conflict | same_as_term | invalid_term |
  invalid_profile | broken_store | io_error`. Module is stdlib-only (json/os/tempfile/fcntl/…).

## §2 Design decisions (pinned)

1. **Exit code for a bad name = 64** (usage error: the name is an argument), per the item contract and
   architecture contract 7 — NOT 1 like `vocab use <unknown>` (a store mutation = logical failure). The
   asymmetry is deliberate; do not "harmonize". Store failures (`broken_store`, OSError) on `--vocab` =
   exit **1** (environment fault, same class as the `vocab` command's store errors). 64 wins over 2: with
   XDG_RUNTIME_DIR unset an unknown name still exits 64, never "daemon not running".
2. **Every value is validated through the store**, including `off`/`default` — no short-circuit. A broken
   store then reports exit 1 for any explicit `--vocab` (consistent with `vocab list` → 1, "never
   overwritten"); a plain `start` is unaffected.
3. **Order in main()**: pure-usage pairing (`--vocab` on a non-arm command → 64, NO store read) right
   after the `--context-stdin` pairing check; the store check AFTER all pure-usage checks and BEFORE the
   `hotkey` branch / socket resolution (:908) — "validated before any I/O" for the socket.
4. **`extra["vocab"]` is merged AFTER the `context_route` block**, so `start --context-stdin --vocab X`
   sends `{"cmd":"start-context","context":…[, "mode":…],"vocab":"X"}`.
5. **Daemon re-validation refuses only an UNKNOWN name (and a non-string)** with the pinned reply. A
   store that cannot be read does NOT refuse the arm: the request passes through and the arm path resolves
   it to "vocabulary off + warning" (architecture contracts 1/4 — P1.M4.T3.S2). The refusal happens
   BEFORE any state change, so `toggle` with a bad name never disarms an armed daemon.
6. **`start-context` is handled symmetrically** (same helper; its rejection adds `"context_seeded": False`
   like every other start-context refusal) because the six commands include the three that may carry a
   seed, and architecture contract 4 resolves the explicit name "at EVERY arm in `_start_fenced`".
7. A kwarg is passed to the daemon ONLY when the request carries it — existing duck-typed stubs
   (`toggle(self)`) keep working and the no-field wire path is byte-identical.

## §3 argparse facts (Py 3.12, verified shape)

- `start --vocab linux` → cmd='start', vocab='linux', id=None. `--vocab linux start` also parses
  (interspersed). `start --vocab linux extra` → id='extra' → the existing "an id applies only to
  'recover'" 64. `--vocab` with no value → argparse error → `parse_argv` → 64.
- With S1's REMAINDER positional, `vocab add --vocab linux` → `--vocab` is swallowed into `vocab_args`
  (args.vocab None) → S1's intercept → the sub-parser reports unrecognized arguments → 64. Both paths
  agree; no ordering constraint between S1's intercept and the `--vocab` pairing check.
- `toggle-lite --vocab X` → `_ALIASES` remaps to `toggle` BEFORE validation → valid (alias behaves
  exactly like toggle, :5482-5486).

## §4 Test surfaces to reuse

- `tests/test_voicectl.py`: `running_server` (:247, builds `_StubDaemon()` whose `toggle(self)`/`start(self)`
  take NO kwargs — so `--vocab` round-trips need a kwargs-recording stub or wire capture). The
  `--context-stdin` section (:827+) is the template: send paths monkeypatched to `raise AssertionError`
  prove "usage error BEFORE any socket I/O".
- `tests/test_control_socket.py`: `_StubDaemon` :27 (same no-kwarg shape), `server` fixture :121,
  `_disp()` :131 calls `ControlServer(_StubDaemon())._dispatch(json.dumps(msg))`.
- Hermetic store: `monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))`;
  `default_store().add("systemd", profile="linux")` auto-creates the profile `linux`.

## §5 Handoff to P1.M4.T3.S2 (the consumer)

`_dispatch` now calls `toggle(**kw)` / `start(**kw)` / `start_context(context, **kw)` where `kw` may
contain `vocab`. T3.S2 MUST add `vocab: str | None = None` to all three `VoiceTypingDaemon` methods and
thread it to the arm (`_start_fenced`), with precedence explicit `vocab` > adapter `vocabulary_profile` >
saved selection, broken store → off + warning. Until T3.S2 lands, a `vocab` request against the REAL daemon
raises TypeError in the connection worker (the `_dispatch` call site only catches OSError) → the client
gets no reply line → ctl's ValueError path → exit 1. That is an honest failure, never a silent ok; no
landed test or script sends the field, so nothing regresses in the window.

## §6 References

- `plan/…/architecture/personal_vocabulary.md` — contracts 1, 4, 6, 7 + "Ambiguities resolved by default"
  (`--vocab` beats an adapter `vocabulary_profile`; both beat the saved selection; `"off"` = opt-out).
- `plan/…/P1M4T2S1/PRP.md` — the parallel contract (intercept placement, REMAINDER/`id` behaviour).
- `voice_typing/vocabulary.py` :103 (`EffectiveVocabulary`), :304 (`_read_state`), :361 (`effective`).
- `voice_typing/ctl.py` :486, :521-544, :611-685, :803-990. `voice_typing/daemon.py` :5467-5535.

# Personal vocabulary (PRD §4.11) — requirement digest, dependency facts, integration map, proposed contracts

Requirement source: PRD.md §4.11 ("### 4.11 Personal vocabulary", under §4), acceptance #15 (line ~634), T11a/b/c (lines
~610-615). None of it exists at HEAD (`voicectl vocab` → "invalid command", exit 64; `--vocab` unrecognized).

## Requirement digest (binding rules, compact)
- CLI: `voicectl vocab add <term|'phrase'> [--instead-of <heard>] [--profile NAME]`, `vocab list [--profile NAME]`, `vocab remove
  <term> [--instead-of <heard>] [--profile NAME]`, `vocab use <name>|default|off`; `vocab --help` shows the common workflow.
  `add` is idempotent and extends an entry with another `--instead-of`; `remove` without `--instead-of` drops term+corrections;
  both confirm "list changed" and say changes apply on the next start. Management works WITHOUT a running daemon, never opens the mic.
- Lists: default list initially empty; `--profile` creates a named list; `use` selects it for future starts; `use off` disables
  until re-selected (nothing deleted). A named profile ADDS to the default list and OVERRIDES its rule for the same heard
  spelling. Per-session override: `voicectl start --vocab linux` (also `toggle`, `toggle-stream`, `start-stream`, `toggle-block`,
  `start-block`); `--vocab off` opts that session out. Pi and Neovim expose an optional `vocabulary_profile` setting with the
  same semantics. An explicit session choice wins over the saved choice.
- Store: `$XDG_CONFIG_HOME/voice-typing/` (fallback `~/.config/voice-typing/`), portable, atomic writes, safe concurrent updates.
  Snapshot the effective list at arm; changes never alter in-flight text; no daemon restart or warm-model reload. `voicectl status`
  shows the active profile while armed or the saved selection when idle, plus whether hints are unavailable or some did not fit;
  status never prints entries. Invalid edits / unknown explicit profiles → clear error. A broken store is never silently
  overwritten and must not block plain dictation: start with vocabulary off + actionable warning.
- Recognition: bounded preferred terms to BOTH partial and final decoding (e.g. faster-whisper hotwords) — soft hints, coexist
  with editor seeding and rolling context, do not enable pre-caret capture. Profile's own terms first when the budget is tight;
  omissions discoverable. Hints unavailable → dictation and explicit corrections keep working. No network/retraining/extra model.
- Corrections (`--instead-of`): explicit, not a hint — literal, case-insensitive WHOLE words/phrases (never substrings), preserve
  surrounding punctuation, emit the user's exact casing. A term WITH a correction also normalizes case variants of its preferred
  spelling. Longest applicable match at a position; each match replaced once, no chaining; reject conflicting mappings in one
  list. Partials: correct only once the full match has a known right boundary; finals: utterance end is a boundary. Compare
  against the text actually displayed when revising a live tail; continuation casing guards must not undo preferred casing. The
  same corrected final feeds stream, block, native offers, their feedback and recovery. Keep filter / minimal-edit / cancel /
  stop / pinned-target guarantees (no editing previous commits, no extra rewrite of a tail left by immediate stop). Entries and
  seeds are never logged.
- Tests: T11a user workflow (hermetic), T11b recognition/output with a fake decoder (hermetic), T11c real-speech replay
  (hints off vs on; report term accuracy, unwanted substitutions, partial/final latency separately; GPU evidence, not a unit test).

## External dependency facts (verified in the venv, no torch import)
- Installed faster-whisper **1.2.1** (`.venv/lib/python3.12/site-packages/faster_whisper`, `ctranslate2 4.8.1` via uv.lock).
- `WhisperModel.transcribe(..., hotwords: Optional[str] = None)` transcribe.py:296; `BatchedInferencePipeline.transcribe` :788.
  Docstring :345: "Has no effect if prefix is not None" — `voice_typing/` never passes `prefix=` (grep confirmed), so hints apply.
- `get_prompt` :1532-1570: hotword tokens (`tokenizer.encode(" " + hotwords.strip())`) are prepended on EVERY decode window when
  `hotwords and not prefix`, clipped independently to `max_length // 2 - 1` (= 223 here), BEFORE `previous_tokens` (the seed /
  rolling context), which is clipped to the same bound on its own. Consequence: seed + hints can jointly exceed the decoder window
  → the daemon must fit hints to a budget that leaves the seed's tokens room (never rely on the library's independent clipping).
- `prompt_engine.prompt_token_budget(model)` (:~193) already derives 223 from the warmed model; `fit_initial_prompt` :263 is the
  tokenizer-based fit to mirror for hints.

## Integration map (file:line at HEAD)
- Decode: `prompt_engine.PromptedExecutor._transcribe_locked` :601-624 — the ONE `model.transcribe` call (initial_prompt +
  beam_size, vad_filter, `condition_on_previous_text=False`). `install_initial_prompt(text) -> PromptInstallResult(state, tokens)`
  :426 / :176-188 (counts only, never text). `set_prompt(text)` :410 = rolling context.
- IPC: `recorder_host.prime_prompt(text, *, timeout) -> PrimeResult` :533 — CONFIRMED priming (token/generation-fenced ack;
  counts only) → the carrier for hints. `set_prompt` :519 is fire-and-forget (rolling updates; must not clear hints).
- Daemon: `_start_fenced` :3389 (primer call :3445-3453; callers :4385 native worker, :4412 `start_context`, :4440, :4551-4563
  `_start_probed`). `ControlServer._dispatch` :5456: `toggle*` :5478-5497 and `start*` :5498-5508 call `self._daemon.toggle(streaming=)`
  / `start(streaming=)` (duck-typed stubs keep a no-arg contract → pass a new kwarg only when present); `start-context` :5509-5521.
  `status_snapshot()` :4736 — additive keys are the established pattern. Text choke points: `_on_partial` :2579 (before
  `self._stream.on_partial`), `on_final` acceptance :2152 (`cleaned = textproc.clean(...)`), `_native_on_final` :3705 / clean :3735;
  recovery `SessionRecovery.note_final` :190, `NativeRecovery.retain_final` :341 (session_recovery.py).
- CLI: `ctl.main` builds `extra` for arm requests (:873 `extra = {"context": ...}`; :904 `_send_command_with_loading_hint(socket_path,
  wire_cmd, extra=extra)` :521-544; :906 `send_command(socket_path, wire_cmd, extra=extra)`); usage-64 pattern :779-815; the
  `session`/`recover` commands are the structural template for a `vocab` group (validate BEFORE I/O; exit 1 on logical failure).
- Native wire (CLOSED schema, "unknown keys are invalid_request"): `editor_protocol._REQUEST_SPECS` :319 `"editor-start":
  {"cmd","version","id","context"}` + `_reject_unknown` :~350; `integrations/neovim/lua/voice_typing/protocol.lua`
  `M.REQUEST_FIELDS` :62-63 + `reject_unknown` :199; `integrations/pi/protocol.ts` :137. Frame builders: nvim
  `Client:_on_connected` client.lua :535-542 (`cmd="editor-start"`, `context=truncate_utf8(...)`), nvim settings plumbing
  `M.setup(opts)` init.lua :117 with `deps.send_context` :155 (template for an optional `vocabulary_profile` setting); Pi
  `native-client.ts` :187 (editor-start frame). Shared vector fixture `tests/fixtures/editor_v1.json` consumed by
  `tests/test_editor_protocol_vectors.py`, `integrations/pi/test/protocol.test.ts`, neovim `tests/splice_test.lua`.
- Paths/atomicity: XDG resolver pattern `config.py` :708-709; atomic write pattern `feedback.py` :336-352 (mkstemp in target dir +
  `os.replace`). No fcntl/flock use exists yet in `voice_typing/`. `textproc.clean(text, cfg.filter)` is the final filter+casing step.

## Proposed contracts (handoff names; existing symbols are the ones above)
1. `voice_typing/vocabulary.py` (stdlib only). `VocabularyError(code, message)` — fixed codes, no raw file content.
   `store_path(xdg_config_home=None, home=None) -> Path` → `$XDG_CONFIG_HOME/voice-typing/vocabulary.json` (fallback
   `~/.config/voice-typing/vocabulary.json`, same unset/empty rule as config.py:708). `default_store()`. File schema
   `{"version":1,"selected":"default","profiles":{"default":{"<term>":["<heard>",...]},"<name>":{...}}}` (ordered dicts →
   deterministic listing). `VocabularyStore(path)`: `load()`, `add(term, instead_of=None, profile="default") -> ChangeResult`,
   `remove(term, instead_of=None, profile="default") -> ChangeResult`, `use(name)`, `listing(profile=None)` (own vs inherited
   marks), `selection()`, `effective(choice=None) -> EffectiveVocabulary(profile, hints: list[str], own: int, inherited: int,
   rules: list[Rule])`, `compile_rules(...)`. `effective` precedence: `"off"` → empty; named profile = default entries + profile
   entries, the profile's rule winning for the same heard spelling; unknown explicit name → `VocabularyError("unknown_profile")`.
   Writes: mkdir 0o700, `fcntl.flock` on `<file>.lock` (LOCK_EX read-modify-write / LOCK_SH read), mkstemp + `os.replace`,
   file mode 0o600. Validation: single-line non-empty term/heard (strip), heard.casefold() != term.casefold(), a heard spelling
   already mapped to ANOTHER term in the effective list → `conflict`. Malformed JSON / wrong version → `VocabularyError("broken_store")`
   for the CLI (never overwritten); for the daemon → vocabulary off + actionable warning.
2. `correct(text, rules, *, right_closed: bool) -> str`. Word boundary = text start/end or a char that is not
   (`str.isalnum()` or `_`); casefold compare; rules sorted longest-first; one pass, each match once, no re-scan of output; a
   term with ≥1 correction also matches case variants of the term; with `right_closed=False` only matches whose right neighbour is
   a real non-word char qualify (utterance end is not a boundary); output preserves the term's exact casing and all other chars.
3. Hints through the confirmed seam: `PromptedExecutor.install_initial_prompt(text, *, hotwords: list[str] | None = None)`;
   fit hints with the real tokenizer into `max(0, min(_HINT_TOKEN_CAP, budget) - seed_tokens)` in deterministic order (own terms
   first, then inherited); store `self._hotwords: str | None`; `PromptInstallResult` gains `hotwords_state
   ("applied"|"unavailable"|"none")`, `hotwords_applied`, `hotwords_omitted` (ints only). Availability = the bound `transcribe`
   accepts `hotwords` (inspect signature); otherwise unavailable and the call omits it. `_transcribe_locked` passes
   `hotwords=self._hotwords` on BOTH prompted and context-free calls. `PrimeResult` carries the same counts across IPC.
4. Daemon: at EVERY arm in `_start_fenced`, `choice = explicit "vocab" (socket) > adapter "vocabulary_profile" > saved selection`;
   `vocabulary.effective(choice)` (broken → off + warning, logged as a code only); `primer(seed, hotwords=hints, ...)`; keep a
   `self._vocab` session object (rules + counts) for `_on_partial` / finals and for `status_snapshot` keys `vocabulary_profile`
   and `vocabulary_hints` (counts/codes only). Disarm keeps reporting the saved selection.
5. Corrections choke points: partials in `daemon._on_partial` BEFORE `StreamingOutput.on_partial` (diff corrected vs displayed);
   finals in ONE helper applied right after `textproc.clean` at :2152 and :3735 so typing, native offers, both recovery stores
   and feedback see the identical corrected final. Never touch previous commits or the tail left by immediate stop.
6. Wire: arm requests may carry `"vocab": "<name>|default|off"` (daemon re-validates; unknown → `ok:false` + fixed error);
   `editor-start` gains OPTIONAL `vocabulary_profile` — update the three closed schemas + `editor_v1.json` vectors (accepted with
   the field, invalid when non-string); adapters emit it ONLY when configured so default frames stay byte-identical; an OLD daemon
   answers `invalid_request` to a frame carrying it (document in both adapter READMEs).
7. `voicectl vocab` = a command group parsed by its own sub-parser through the M2 exit-code helper (usage → 64); store errors →
   exit 1 (logical) with a clear message; `--vocab` validated against the store BEFORE any socket I/O (unknown → 64).

## Ambiguities resolved by default (PRD line 13: "where a decision is left open, the default stated here is the decision")
- Hint string separator: `", "`.join(terms) (single deterministic format shared by both lanes and tests).
- `_HINT_TOKEN_CAP` = 96 tokens (leaves ≥127 of the 223 budget for the seed/rolling context; tune only with evidence from T11c).
- `--vocab` beats an adapter `vocabulary_profile`; both beat the saved selection. `vocabulary_profile: "off"` = session opt-out.
- T11c needs the real model + GPU: run only when VRAM is free, under AGENTS.md timeouts; if not runnable, record NOT RUN with the
  reason — never fabricate a recognition benefit (acceptance #15 gates on it).

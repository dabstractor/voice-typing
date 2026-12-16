# PRP — P1.M4.T2.S2: `--vocab NAME|default|off` on the six arm commands (validated before I/O, request field `vocab`)

## Goal

**Feature Goal**: Let the user override the saved vocabulary profile for ONE dictation session (PRD §4.11,
BUG-005; architecture contract 6/7): `voicectl start|start-block|start-stream|toggle|toggle-block|
toggle-stream --vocab NAME|default|off`. The value is validated against the store **before any socket
I/O** (unknown profile → exit **64**, clear message, no socket, no "daemon not running"), travels as the
top-level request field `"vocab"` (kept alongside `"context"` when `--context-stdin` is also used), and is
**re-validated in `ControlServer._dispatch`**, which passes `vocab=` to the daemon's arm methods only
when the field is present (unknown → the pinned `{ok:false, listening:false, error:"start rejected:
unknown vocabulary profile"}`, mic untouched).

**Deliverable** (2 source files MODIFIED, 2 test files APPENDED; nothing created):
1. `voice_typing/ctl.py` — ADD the `--vocab` option to `_build_parser()`; ADD `_VOCAB_ARM_COMMANDS` +
   `_validate_vocab_choice()`; ADD the usage-pairing check (64) and the store check (64/1) in `main()`;
   MERGE `extra["vocab"]`; ADD one epilog block + one docstring paragraph.
2. `voice_typing/daemon.py` — ADD `from voice_typing.vocabulary import VocabularyError, default_store`;
   ADD module constant `_VOCAB_ARM_CMDS`; ADD `ControlServer._vocab_rejection()` + `_arm_kwargs()`; EDIT
   the three arm branches of `_dispatch` (toggle group, start group, start-context) to use them.
3. `tests/test_voicectl.py` — APPEND a `--vocab` section. 4. `tests/test_control_socket.py` — APPEND a
   `vocab` request-field section.

**Success Definition**:
- (a) `timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py tests/test_control_socket.py -q`
  is green (bash timeout 180); the two suites' existing bodies are UNCHANGED.
- (b) **CLI**: `--vocab` is accepted ONLY on the six commands (`toggle`, `toggle-block`, `toggle-stream`,
  `start`, `start-block`, `start-stream`; `toggle-lite` via the alias). On any other command → stderr
  `voicectl: --vocab applies only to start, start-block, start-stream, toggle, toggle-block or
  toggle-stream`, exit 64, NO store read, NO socket. Missing value → 64 (argparse via `parse_argv`).
- (c) **Store check before I/O**: `default`/`off` always pass (no store file needed, nothing created);
  a NAME must exist → else stderr `voicectl: --vocab: unknown_profile: unknown profile 'X' (use a
  profile name from 'voicectl vocab list', 'default' or 'off')`, exit **64**, stdout empty, send paths and
  `_default_control_socket_path` never called — also when `XDG_RUNTIME_DIR` is unset (never 2). A broken
  store → `voicectl: --vocab: broken_store: <store message>`, exit **1**, file bytes unchanged. Every
  value goes through `VocabularyStore.effective()` (no short-circuit for `off`/`default`).
- (d) **Wire**: `extra["vocab"] = args.vocab` merged AFTER the `--context-stdin` block, so
  `start --context-stdin --vocab linux` sends `{"cmd":"start-context","context":<seed>,"vocab":"linux"}`
  and `start-block --context-stdin --vocab off` sends `…,"mode":"block","vocab":"off"`; plain arm
  commands send their own name with `{"vocab": …}` and still ride the loading-hint wrapper.
- (e) **Daemon `_dispatch`**: a request carrying `"vocab"` on an arm command is re-validated; an unknown
  name → `{"ok": False, "listening": False, "error": "start rejected: unknown vocabulary profile"}`
  (start-context adds `"context_seeded": False`) with the daemon method NOT called (state untouched);
  a non-string → `start rejected: 'vocab' must be a string`; an unreadable store does NOT refuse (passes
  through; T3.S2 degrades to vocabulary off + warning). Valid → `toggle(**kw)` / `start(**kw)` /
  `start_context(context, **kw)` where `kw` holds `streaming=` only with a wire mode and `vocab=` only
  when carried; with no field, `kw == {}` (duck-typed no-arg stubs keep working; the wire is unchanged).
- (f) `voicectl --help` (epilog, Mode A block) documents `--vocab NAME|default|off` for the six commands.
- (g) **Fenced**: NO daemon use of the value (P1.M4.T3.S2), NO status fields, NO hotwords/corrections,
  NO adapter field, NO edits to `vocabulary.py`, README, config, pyproject, or S1's `vocab` group code.

## User Persona

**Target User**: the operator dictating with a session-specific vocabulary (a Linux stint → `--vocab
linux`; a name-heavy call → `--vocab default`; a privacy-quiet session → `--vocab off`), bound to their
own compositor keys (the tool installs none). Downstream: P1.M4.T3.S2 consumes the field;
P1.M5.T1.S1 documents it.

**Use Case**: `voicectl toggle --vocab linux` → validated against `$XDG_CONFIG_HOME/voice-typing/
vocabulary.json` → one JSON line to the socket → the daemon arms with that profile for this session
only; the saved selection (`vocab use`) is untouched. A typo (`--vocab linx`) fails instantly with exit
64 and a hint — even when the daemon is not running.

**Pain Points Addressed**: BUG-005 — `voicectl start --vocab linux` is "unrecognized arguments" today.
This task closes the CLI half of acceptance #15's override; the recognizer half is T3.

## Why

- **PRD §4.11 + architecture contract 6/7** require the per-arm override, validated BEFORE any socket
  I/O, with a uniform exit taxonomy (BUG-009's rule: 2 is daemon-not-running only).
- **Client + daemon validation is belt-and-suspenders**: the CLI gives the fast, friendly error; the
  daemon never trusts a client (other clients can write the socket) and refuses an unknown name BEFORE
  any state change, so `toggle` with a bad name can never disarm an armed daemon.
- **A kwarg only when present** keeps every existing duck-typed stub and the no-field wire byte-identical
  — zero regression surface in `_dispatch`.

## What

### Success Criteria
- [ ] Six-command validity + 64 pairing error with no store read; missing value → 64.
- [ ] Unknown profile → 64 (never 2), no socket; broken store → 1, bytes unchanged; `default`/`off` work
      with no store file and create nothing.
- [ ] Wire field `"vocab"` present for all six (and `start-context` with `context`/`mode` kept).
- [ ] `_dispatch`: valid → `vocab=` passed only when present; unknown → pinned reply, method not called;
      non-string → fixed reply; broken store → passes through; no field → no kwargs.
- [ ] `--help` epilog documents the flag; both suites green; scope guard clean.

## All Needed Context

### Context Completeness Check
_Pass._ Every edit is pinned as exact old/new text against anchors that S1 does not touch; the store API
(`effective()`, `VocabularyError.code`), the wire encoding, and the test helpers are quoted; the argparse
behaviour with the merged S1 intercept (`vocab` taken by `argv[0]` before the top-level parse; no
REMAINDER positional) is worked out; the T3.S2 handoff is explicit.

### Documentation & References
```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T2S2/research/vocab_flag_design.md
  why: "§1 consumed surface with line anchors; §2 the seven pinned decisions (exit taxonomy, ordering,
        broken-store rule, start-context symmetry, kwarg-only-when-present); §3 argparse facts; §4 test
        surfaces; §5 the T3.S2 handoff + the interim behaviour on the real daemon."
        # SUPERSEDED IN THE NOTE: its §1/§3 assume an S1 `vocab_args` REMAINDER positional. The MERGED S1
        # has none, keeps "vocab" out of _COMMANDS, and intercepts `vocab` by argv[0] BEFORE the top-level
        # parse (ctl.py:943). Where the note conflicts with this PRP, this PRP wins.
  section: "ALL."
- file: voice_typing/ctl.py
  why: "MODIFY. _build_parser :615 (epilog anchor :645; --context-stdin :682); parse_argv :692; main :901 —
        context_route :970/:1042, hotkey :992, send block :1042-1080 (context_route REPLACES `extra`; the
        arm commands use _send_command_with_loading_hint, the loading-hint wrapper)."
  gotcha: "S1 is MERGED: it intercepts `vocab` by argv[0] (:943) BEFORE the top-level parse, adds NO
        `vocab_args` positional and deliberately keeps \"vocab\" out of _COMMANDS — never stop on either.
        `vocab add --vocab linux` → S1's sub-parser has no `--vocab` → parse_argv → 64. With no REMAINDER,
        `start --vocab linux` interleaves normally. Anchor every edit on stable text
        (--context-stdin blocks, `if cmd == \"hotkey\":`, `extra = {\"context\": text_in}`), never on line
        numbers. Do NOT edit S1's code or the two existing positionals."
- file: voice_typing/daemon.py
  why: "MODIFY, `_dispatch` ONLY (:5467): toggle group :5478-5497, start group :5498-5521, start-context
        :5509-5521. Fixed arm-rejection convention: {ok:False, listening:False, error:…} (+ context_seeded
        for start-context). Module-top voice_typing imports :132-190."
  gotcha: "Real VoiceTypingDaemon.start/toggle/start_context have NO `vocab` parameter yet (T3.S2 adds
        it). A duck-typed stub without the kwarg must never receive one → kwarg only when the field is
        present. The _dispatch call site catches ONLY OSError around the reply write — an exception from
        the daemon method drops the connection (see Gotcha #7)."
- file: voice_typing/vocabulary.py
  why: "READ-ONLY. VocabularyError(code, message) :69 (str == 'code: message'); effective(choice) :361 —
        'off' → empty, 'default' → default list (no file needed), NAME must be a profile key else
        unknown_profile; _read_state :304 creates NOTHING when the store is missing, raises broken_store
        on a malformed file. Codes: unknown_profile|conflict|same_as_term|invalid_term|invalid_profile|
        broken_store|io_error. default_store() :134 resolves XDG_CONFIG_HOME at call time."
  gotcha: "Do NOT edit (T1.S2 lands correct() in parallel). `effective()` does not clean/strip the name —
        ' linux' or '' is simply unknown_profile (rejected). Non-string values would raise TypeError in
        the store (unhashable) — the daemon must type-check BEFORE calling it."
- file: tests/test_voicectl.py
  why: "APPEND. Template = the --context-stdin section :827+ (send paths monkeypatched to raise prove
        'usage error before any socket I/O'); running_server :247 uses a _StubDaemon whose toggle/start
        take NO kwargs (so --vocab round-trips use wire capture or a kwargs-recording stub)."
- file: tests/test_control_socket.py
  why: "APPEND. _StubDaemon :27, server fixture :121, _disp :131. Mirror a kwargs-recording stub locally."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T2S1/PRP.md
  why: "Parallel contract: `vocab` group, argv[0] intercept before the top-level parse (no REMAINDER positional), exit taxonomy."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/personal_vocabulary.md
  why: "Contracts 1 (broken store: CLI → broken_store, daemon → off + warning), 4 (explicit vocab beats
        adapter profile and saved selection; resolved at EVERY arm), 6 (wire field + daemon re-validation),
        7 (--vocab validated before socket I/O; unknown → 64)."
```

### Current Codebase tree (excerpt)
```bash
voice_typing/ctl.py        # MODIFY (parser, helper, main validations, extra merge, epilog)
voice_typing/daemon.py     # MODIFY (_dispatch arm branches + 2 helpers + 1 import + 1 constant)
tests/test_voicectl.py     # APPEND --vocab section
tests/test_control_socket.py   # APPEND vocab request-field section
# NOT this task: vocabulary.py (T1), the `vocab` group (T2.S1), daemon use/status (T3), adapters (T5), README (M5)
```

### Desired Codebase tree
```bash
voice_typing/ctl.py        # +--vocab option, +_VOCAB_ARM_COMMANDS, +_validate_vocab_choice, +2 checks in main, +extra merge, +epilog
voice_typing/daemon.py     # +vocabulary import, +_VOCAB_ARM_CMDS, +ControlServer._vocab_rejection/_arm_kwargs, _dispatch uses them
tests/test_voicectl.py tests/test_control_socket.py   # appended sections
```

### Known Gotchas
```python
# CRITICAL #1 — EXIT 2 IS RESERVED FOR DAEMON-NOT-RUNNING. An unknown --vocab name is 64 even when
#   XDG_RUNTIME_DIR is unset / the socket is absent: the store check runs BEFORE socket resolution and
#   `_validate_vocab_choice` returns before `main` reaches `_default_control_socket_path()`.

# CRITICAL #2 — 64 (unknown name) vs 1 (store failure) is deliberate. `vocab use <unknown>` exits 1
#   because it MUTATES the store; `--vocab <unknown>` is an argument to a command → usage error 64
#   (item contract + architecture contract 7). broken_store / OSError → 1 (S1 parity). Never 2.

# CRITICAL #3 — PURE-USAGE CHECK BEFORE THE STORE READ. `status --vocab off` must exit 64 WITHOUT
#   touching the store (tests patch ctl.default_store to raise). Put the pairing check right after the
#   --context-stdin pairing check; put the store check after the recover-id checks, before `if cmd == "hotkey":`.

# CRITICAL #4 — VALIDATE EVERY VALUE THROUGH effective(); no short-circuit for 'off'/'default'.
#   effective('off') still reads the store when it exists → a broken store makes ANY explicit --vocab
#   exit 1 (the user still has a plain `start`). effective('default')/'off' need no store file and
#   _read_state creates NOTHING (no dir, no .lock) — assert that in the fresh-install test.

# CRITICAL #5 — MERGE extra["vocab"] AFTER the context_route block (which REPLACES `extra` with a new
#   dict). Merging before it would drop the vocab on --context-stdin starts.

# CRITICAL #6 — DAEMON: TYPE-CHECK BEFORE effective(). A list/dict/bool in "vocab" would raise
#   TypeError (unhashable) inside the store; refuse non-strings with the fixed start-context-style
#   message and never str()-coerce. Catch ONLY (VocabularyError, OSError) — the store's documented
#   failure classes — and refuse ONLY code == "unknown_profile". broken_store / OSError pass through
#   (architecture contract 1: for the daemon → vocabulary off + warning; T3.S2 owns that), logged as a
#   code only (never file content).

# CRITICAL #7 — INTERIM ON THE REAL DAEMON: VoiceTypingDaemon.start/toggle/start_context do not accept
#   `vocab` until P1.M4.T3.S2. Until then a vocab request raises TypeError in the connection worker and
#   the client sees a dropped reply (ctl → ValueError → exit 1). Honest, never a silent ok; no landed
#   test/script sends the field. Do NOT add a try/except TypeError fallback (that would silently drop the
#   profile = belief desync) and do NOT add the daemon parameters here (T3.S2's design: resolution at
#   every arm with precedence + status fields).

# CRITICAL #8 — KWARG ONLY WHEN PRESENT. Existing stubs are `def toggle(self)`. `_arm_kwargs(msg, mode)`
#   returns {} when the request has neither a wire mode nor "vocab" → `toggle(**{})` == `toggle()`.

# CRITICAL #9 — THE FIXED `listening: False` IN THE REJECTION IS THE ESTABLISHED CONVENTION (the busy and
#   start-context refusals hardcode it too); it means "not armed by this request", NOT a status read.
#   The refusal happens BEFORE any state change — assert the stub's state is untouched. Do not "fix" it.

# CRITICAL #10 — S1 intercepts `vocab` by argv[0] BEFORE the top-level parse (no vocab_args REMAINDER
#   positional; "vocab" is deliberately absent from _COMMANDS): `vocab add --vocab linux` → S1's
#   sub-parser defines no `--vocab` → parse_argv → 64. On the six commands `--vocab` interleaves normally.

# GOTCHA #11 — FULL PATHS + DUAL TIMEOUTS (AGENTS.md): `.venv/bin/python -m pytest` under `timeout 120`
#   (bash 180); CLI probes under `timeout 30` with `XDG_RUNTIME_DIR=/nonexistent` (no daemon, no GPU).
#   mypy is not installed; py_compile + pytest are the gates.
```

## Implementation Blueprint

### Data models
No new data model. One CLI constant, one daemon constant, transient kwargs:
```python
ctl._VOCAB_ARM_COMMANDS: tuple[str, ...]      # the six commands (ordering = the message's ordering)
daemon._VOCAB_ARM_CMDS: frozenset[str]        # six + "toggle-lite" (alias) + "start-context"
ControlServer._arm_kwargs(msg, mode) -> dict  # {"streaming": mode} and/or {"vocab": name}, else {}
```

### ctl.py — pinned edits

(1) `_build_parser()`, right after the `--context-stdin` `add_argument`:
```python
    parser.add_argument(
        "--vocab",
        default=None,
        metavar="NAME|default|off",
        help="with start | start-block | start-stream | toggle | toggle-block | toggle-stream: "
        "use that vocabulary profile for THIS session instead of the saved selection (PRD §4.11); "
        "a profile name, 'default' or 'off' — validated against the store before the daemon is contacted",
    )
```
Epilog (Raw formatter — literal lines; insert AFTER the "per-session output mode" paragraph, i.e. after
`"follow [output] streaming, so two keybinds can pick either mode on one daemon."`):
```python
            "\n"
            "per-session vocabulary (PRD §4.11): start | start-block | start-stream | toggle |\n"
            "toggle-block | toggle-stream --vocab NAME|default|off   use that vocabulary profile for\n"
            "  THIS session instead of the saved selection ('off' = none). Unknown name -> exit 64,\n"
            "  before the daemon is contacted. Native editor sessions take vocabulary_profile instead.\n"
```
(2) Module level, right after `parse_argv` (S1 already binds `VocabularyError` + `default_store` at
ctl.py:106 — REUSE that import; add a name only if one is missing):
```python
# P1.M4.T2.S2 (PRD §4.11): the commands that may carry --vocab (the six socket arm commands).
_VOCAB_ARM_COMMANDS: tuple[str, ...] = (
    "start", "start-block", "start-stream", "toggle", "toggle-block", "toggle-stream",
)


def _validate_vocab_choice(choice: str) -> int | None:
    """Check --vocab NAME against the store BEFORE any socket I/O (PRD §4.11; contract 6/7).

    Returns None when the name resolves ('default' and 'off' always do — no store file needed, and a
    missing store creates nothing). An UNKNOWN profile is a usage error → 64 (the name is an argument;
    `vocab use <unknown>` is 1 because it mutates the store). broken_store / OSError → 1 (environment
    fault, the `vocab` command's class). Never 2 (daemon-not-running only). Every value goes through
    effective() — no short-circuit — so a broken store is reported for any explicit --vocab.
    """
    try:
        default_store().effective(choice)
    except VocabularyError as exc:
        if exc.code == "unknown_profile":
            print(
                f"voicectl: --vocab: {exc} (use a profile name from 'voicectl vocab list', "
                "'default' or 'off')",
                file=sys.stderr,
            )
            return _EX_USAGE
        print(f"voicectl: --vocab: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"voicectl: --vocab: io_error: {exc}", file=sys.stderr)
        return 1
    return None
```
(3) `main()`, right AFTER the `--context-stdin` pairing check (`return _EX_USAGE` of "applies only to
start, start-block or start-stream"):
```python
    # P1.M4.T2.S2 (PRD §4.11): --vocab pairs only with the six arm commands. Usage error (64) BEFORE
    # the store is read or any socket I/O (mirrors --context-stdin).
    if args.vocab is not None and cmd not in _VOCAB_ARM_COMMANDS:
        print(
            "voicectl: --vocab applies only to start, start-block, start-stream, toggle, "
            "toggle-block or toggle-stream",
            file=sys.stderr,
        )
        return _EX_USAGE
```
and AFTER the recover-id validation block, BEFORE `if cmd == "hotkey":`:
```python
    # P1.M4.T2.S2: the profile must exist — store check still BEFORE socket resolution, so a bad name
    # is 64 even when the daemon is down (exit 2 stays daemon-not-running only).
    if args.vocab is not None:
        bad = _validate_vocab_choice(args.vocab)
        if bad is not None:
            return bad
```
(4) Send block, AFTER the `if context_route:` block (which ends with `extra["mode"] = "stream"`), BEFORE
the wire_cmd dispatch `if wire_cmd == "editor-recover":`:
```python
        if args.vocab is not None:  # P1.M4.T2.S2: top-level request field, kept with context/mode
            if extra is None:
                extra = {}
            extra["vocab"] = args.vocab
```
(5) `main()` docstring: one short paragraph (the six commands, 64/1/0 taxonomy, "before the daemon is
contacted", request field `vocab`).

### daemon.py — pinned edits

Import (module top, with the other `from voice_typing… import` lines): `from voice_typing.vocabulary import VocabularyError, default_store`.
Constant near `ControlServer`:
```python
# P1.M4.T2.S2 (PRD §4.11; contract 6): requests whose arm may carry an explicit "vocab" profile.
_VOCAB_ARM_CMDS: frozenset[str] = frozenset(
    ("toggle", "toggle-lite", "toggle-stream", "toggle-block",
     "start", "start-stream", "start-block", "start-context")
)
```
Two methods on `ControlServer` (before `_dispatch`):
```python
    _VOCAB_REJECT = {"ok": False, "listening": False,
                     "error": "start rejected: unknown vocabulary profile"}

    def _vocab_rejection(self, vocab: object) -> dict | None:
        """Validate the request field "vocab" -> a fixed-words {ok:false} reply, or None (P1.M4.T2.S2).

        Re-validated HERE — the daemon never trusts the client — BEFORE the arm is attempted, so an
        unknown name is refused with the state untouched. Only an UNKNOWN name (and a non-string; no
        str() coercion — a dict/number must never become a profile name) refuses. A store that cannot be
        read does NOT refuse: the request passes through and the arm resolves it to "vocabulary off +
        warning" (architecture contract 1/4 — P1.M4.T3.S2), like a start without --vocab on a broken
        store. `listening: False` is the fixed arm-rejection convention ("not armed by this request").
        """
        if not isinstance(vocab, str):
            return {"ok": False, "listening": False,
                    "error": "start rejected: 'vocab' must be a string"}
        try:
            default_store().effective(vocab)
        except VocabularyError as exc:
            if exc.code == "unknown_profile":
                return dict(self._VOCAB_REJECT)
            logger.warning("vocab request: store unusable (%s); arming with vocabulary off", exc.code)
        except OSError as exc:
            logger.warning("vocab request: store unreadable (%s); arming with vocabulary off",
                           type(exc).__name__)
        return None

    def _arm_kwargs(self, msg: dict, mode: bool | None) -> dict:
        """Kwargs for the daemon's toggle()/start()/start_context(): ONLY what the request carries
        (duck-typed daemons keep the no-arg contract): streaming=<mode> when the wire name sets a mode;
        vocab=<name> when the request carries "vocab" (P1.M4.T2.S2). {} when neither."""
        kw: dict = {}
        if mode is not None:
            kw["streaming"] = mode
        vocab = msg.get("vocab")
        if vocab is not None:
            kw["vocab"] = vocab
        return kw
```
`_dispatch` edits — after `mode = _cmd_streaming(cmd)`:
```python
        if msg.get("vocab") is not None and cmd in _VOCAB_ARM_CMDS and cmd != "start-context":
            bad = self._vocab_rejection(msg["vocab"])   # refused BEFORE any state change
            if bad is not None:
                return bad
```
toggle branch — replace
```python
            if mode is None:
                out = self._daemon.toggle()  # duck-typed daemons keep the no-arg contract
            else:
                out = self._daemon.toggle(streaming=mode)
```
with `out = self._daemon.toggle(**self._arm_kwargs(msg, mode))  # {} == the no-arg contract`.
start branch — replace the equivalent 4 lines with `out = self._daemon.start(**self._arm_kwargs(msg, mode))`.
start-context branch — replace the final two lines with:
```python
            streaming = None if mode_name is None else (mode_name == "stream")
            kw = self._arm_kwargs(msg, streaming)
            if "vocab" in kw:
                bad = self._vocab_rejection(kw["vocab"])
                if bad is not None:
                    return {**bad, "context_seeded": False}
            return self._daemon.start_context(msg["context"], **kw)
```
(Absent field → `start_context(context, streaming=…)`, identical to today.)

### Implementation Tasks
```yaml
Task 0: PREFLIGHT (no mutation; every command under `timeout`, bash timeout above it)
  - RUN:
      grep -nE "^def _run_vocab|argv\[0\] == \"vocab\"|^from voice_typing.vocabulary" voice_typing/ctl.py voice_typing/daemon.py
      grep -nE "class VocabularyError" -A 14 voice_typing/vocabulary.py | grep -nE "code|def __str__"
      grep -nE "^def _cmd_streaming" -A 8 voice_typing/daemon.py
      timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py tests/test_control_socket.py -q | tail -1     # bash 180
  - EXPECTED: ctl.py has `_run_vocab` (:759), the intercept `if argv and argv[0] == "vocab":` (:943)
    and `from voice_typing.vocabulary import ...` (:106); there is NO `vocab_args` positional and "vocab"
    is intentionally absent from `_COMMANDS` — do not stop on either. A missing `_run_vocab`/intercept
    IS a stop (this task builds on S1). VocabularyError exposes `.code`; _cmd_streaming maps
    -block → False, -stream → True; baseline count recorded (it must not drop).
Task 1: MODIFY voice_typing/daemon.py (import, constant, 2 helpers, 3 _dispatch edits). py_compile.
Task 2: APPEND tests/test_control_socket.py (D1–D11 below). Run: `timeout 120 .venv/bin/python -m pytest tests/test_control_socket.py -q`.
Task 3: MODIFY voice_typing/ctl.py (option, epilog, constant + helper, 2 main checks, extra merge, docstring). py_compile.
Task 4: APPEND tests/test_voicectl.py (V1–V12 below). Run the item's gate + the S1 suite
        `timeout 120 .venv/bin/python -m pytest tests/test_voicectl_vocab.py tests/test_vocabulary_store.py -q` (unregressed).
Task 5: VALIDATE L1–L4. If a commit is directed: "P1.M4.T2.S2: --vocab on the six arm commands —
        validated before I/O, request field vocab, re-validated in _dispatch".
```

#### Test matrix — `tests/test_control_socket.py` (APPEND; local `_KwargStubDaemon(_StubDaemon)` recording `arm_kwargs` with `toggle(self, **kw)`, `start(self, **kw)`, `start_context(self, context, *, streaming=None, vocab=None)`; fixture `xdg_store` = `setenv XDG_CONFIG_HOME=tmp_path` + `default_store().add("systemd", profile="linux")`)
- D1 `{"cmd":"toggle","vocab":"linux"}` → ok; `[("toggle", {"vocab": "linux"})]`.
- D2 `{"cmd":"start-block","vocab":"linux"}` → `("start", {"streaming": False, "vocab": "linux"})`.
- D3 `{"cmd":"toggle-stream","vocab":"off"}` → `("toggle", {"streaming": True, "vocab": "off"})`.
- D4 `{"cmd":"start","vocab":"default"}` → `("start", {"vocab": "default"})`.
- D5 `{"cmd":"toggle","vocab":"nope"}` → `{"ok": False, "listening": False, "error": "start rejected: unknown vocabulary profile"}`; `arm_kwargs == []` and `is_listening()` unchanged (arm an armed stub first to prove no disarm).
- D6 non-string (`["linux"]`, `42`, `True`) → `start rejected: 'vocab' must be a string`; not called.
- D7 `{"cmd":"start-context","context":"s","vocab":"nope"}` → rejection + `"context_seeded": False`; not called.
- D8 `{"cmd":"start-context","context":"s","vocab":"linux"}` → `("start-context", "s", None, "linux")` recorded.
- D9 broken store (write `b"{not json"` to `store_path()`) + `{"cmd":"toggle","vocab":"linux"}` → ok, `vocab="linux"` passed (NOT refused; warning logged, caplog code-only).
- D10 `{"cmd":"toggle"}` → `("toggle", {})` (the no-field wire is unchanged) and `_arm_kwargs({}, None) == {}`.
- D11 `{"cmd":"status","vocab":"nope"}` → ok True (field ignored on non-arm commands).

#### Test matrix — `tests/test_voicectl.py` (APPEND; `xdg_store` as above; `_boom` patches on `send_command`, `_send_command_with_loading_hint`, and for "no socket" cases `_default_control_socket_path`; `delenv XDG_RUNTIME_DIR`)
- V1 each of the six with `--vocab linux` → 0; recorded `cmd` is the command's own wire name; `extra == {"vocab": "linux"}`; the loading-hint wrapper is the one called.
- V2 `--vocab default` / `--vocab off` with NO store (XDG_CONFIG_HOME → an empty tmp dir) → 0; `extra["vocab"]` as given; `not (tmp_path / "voice-typing").exists()`.
- V3 `--vocab nope` → 64; stderr contains `unknown profile 'nope'` and `voicectl vocab list`; stdout empty; send paths + socket resolver not called; also with XDG_RUNTIME_DIR unset (still 64, never 2).
- V4 `--vocab off` on `status`, `stop`, `quit`, `cancel`, `session`, `hotkey`, `recover` → 64, the pinned pairing message, `ctl.default_store` patched to raise AssertionError (no store read), stdout empty.
- V5 `start --vocab` (no value) → 64.
- V6 broken store + `--vocab default` → 1; stderr has `broken_store`; file bytes unchanged; no socket.
- V7 `start --context-stdin --vocab linux` (stdin patched to the seed) → wire `start-context`, `extra == {"context": SEED, "vocab": "linux"}`; `start-block --context-stdin --vocab off` → `{"context": SEED, "mode": "block", "vocab": "off"}`.
- V8 `toggle-lite --vocab linux` → 0, wire `toggle` with vocab.
- V9 `recover --vocab linux` → 64 (id pairing still wins), no store read.
- V10 `--vocab linux start` (option first) → 0.
- V11 `--help` → SystemExit(0); output contains `--vocab NAME|default|off` and `per-session vocabulary`.
- V12 ONE real round-trip through a kwargs-recording stub (mirror `running_server` with the stub) → 0 and the stub recorded `vocab="linux"`.

### Integration Points
```yaml
WIRE (unchanged protocol; one new optional top-level request field):
  - '{"cmd":"<arm>","vocab":"NAME|default|off"}' on toggle|toggle-stream|toggle-block|start|start-stream|start-block
  - '{"cmd":"start-context","context":…[,"mode":…],"vocab":"…"}' when --context-stdin is combined
  - replies: the normal arm reply; refusal {"ok":false,"listening":false,"error":"start rejected: unknown vocabulary profile"}
HANDOFF (P1.M4.T3.S2 — NOT this task): add `vocab: str | None = None` to VoiceTypingDaemon.start/toggle/
  start_context and resolve it at every arm (explicit > adapter vocabulary_profile > saved selection;
  broken store → off + warning) + status fields. Until then the real daemon raises TypeError (exit 1 client-side).
DOCS: ctl.py --help epilog only (Mode A). README/adapter manuals = P1.M5.T1.S1. No config keys.
```

## Validation Loop

### Level 1: Syntax & purity
```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python -m py_compile voice_typing/ctl.py voice_typing/daemon.py tests/test_voicectl.py tests/test_control_socket.py && echo "L1 OK"
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/python -c "import voice_typing.ctl, voice_typing.daemon; print('import ok')"
```

### Level 2: Unit tests (the item's gate)
```bash
timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py tests/test_control_socket.py -q          # bash 180
timeout 120 .venv/bin/python -m pytest tests/test_voicectl_vocab.py tests/test_vocabulary_store.py -q | tail -1   # S1 + T1 unregressed
# Expected: 0 failed; the baseline count from Task 0 + ~23 new.
```

### Level 3: CLI probes (daemon-less; XDG_RUNTIME_DIR unset ⇒ a plain start would exit 2)
```bash
D=$(mktemp -d); trap 'rm -rf "$D"' EXIT        # bounded scratch, torn down
export XDG_CONFIG_HOME="$D"
env -u XDG_RUNTIME_DIR timeout 30 .venv/bin/voicectl start --vocab nope; echo "exit=$?"    # 64 + hint (NOT daemon-not-running)
env -u XDG_RUNTIME_DIR timeout 30 .venv/bin/voicectl status --vocab off;  echo "exit=$?"    # 64 pairing message
env -u XDG_RUNTIME_DIR timeout 30 .venv/bin/voicectl start --vocab;       echo "exit=$?"    # 64 (missing value)
printf '{not json' > "$D/voice-typing/vocabulary.json" 2>/dev/null || { mkdir -m 700 "$D/voice-typing"; printf '{not json' > "$D/voice-typing/vocabulary.json"; }
env -u XDG_RUNTIME_DIR timeout 30 .venv/bin/voicectl toggle --vocab default; echo "exit=$?" # 1 broken_store; file untouched
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl --help | grep -c -- "--vocab NAME|default|off"   # ≥ 1
```

### Level 4: Scope guards
```bash
git status --porcelain        # ONLY voice_typing/ctl.py, voice_typing/daemon.py, tests/test_voicectl.py, tests/test_control_socket.py
git diff --stat -- voice_typing/vocabulary.py README.md config.toml pyproject.toml | wc -l   # 0
timeout 30 git diff -U0 -- voice_typing/daemon.py | grep -cE '^[-+]' | xargs -I{} sh -c '[ {} -le 80 ] && echo "daemon diff is _dispatch-sized"'
```

## Final Validation Checklist
- [ ] L1–L4 green; both suites + S1/T1 suites unregressed; scope guard shows exactly the four files.
- [ ] Exit taxonomy exact: 64 (pairing, missing value, unknown name — never 2), 1 (broken store / io), 0 ok.
- [ ] Store check after pure-usage checks and before socket resolution; `extra["vocab"]` merged after `context_route`.
- [ ] `_dispatch`: pinned refusal, non-string refusal, broken store passes through, kwarg only when present.
- [ ] `--help` documents the flag; docstrings explain the 64-vs-1 asymmetry and the before-I/O rule.

## Anti-Patterns to Avoid
- ❌ Don't exit 1 for an unknown `--vocab` name (contract: 64) or 64 for a broken store (1); never 2.
- ❌ Don't read the store before the pure-usage pairing check; don't resolve the socket before the store check.
- ❌ Don't short-circuit `off`/`default` around `effective()`; don't create the store dir/`.lock` on validation.
- ❌ Don't merge `extra["vocab"]` before the `context_route` block (it replaces `extra`).
- ❌ Don't pass `vocab=`/`streaming=` unconditionally to the daemon (breaks the no-arg duck-typed contract).
- ❌ Don't `str()`-coerce a non-string `vocab` in the daemon; don't refuse on broken_store there.
- ❌ Don't add the daemon's `vocab` parameter, status fields, hotwords, corrections, adapter fields or README text.
- ❌ Don't edit S1's `vocab` group code, the two existing positionals, or `vocabulary.py`.

**Confidence Score: 9/10.** The store API, wire encoding, anchors and argparse behaviour are verified
against the live source; every edit is pinned as exact text; both test matrices are enumerated with the
hermetic seam. `VocabularyError.code` and the `_cmd_streaming` mapping are verified. −1: line numbers are
post-S1 and may shift again (Task 0 re-locates), and the real daemon lacks `vocab` parameters until T3.S2
(documented interim, Gotcha #7).

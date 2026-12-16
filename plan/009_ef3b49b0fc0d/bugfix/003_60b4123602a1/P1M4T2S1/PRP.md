# PRP — P1.M4.T2.S1: `voicectl vocab add|list|remove|use` (daemon-less; exit 64 on usage, 1 on store errors)

## Goal

**Feature Goal**: Add the **`vocab` command group** to `voicectl` (`voice_typing/ctl.py`) — the CLI surface
for PRD §4.11 personal vocabulary (BUG-005): `vocab add <term> [--instead-of HEARD] [--profile NAME]`,
`vocab list [--profile NAME]`, `vocab remove <term> [--instead-of HEARD] [--profile NAME]`,
`vocab use <name>|default|off`, and `vocab --help` printing the common workflow (the §4.11 shell block).
It is **daemon-less**: intercepted in `main()` BEFORE socket resolution, so it works with no daemon
running and never opens the mic/control socket. Usage errors exit **64** (through `parse_argv`);
store errors (`VocabularyError`: unknown_profile, conflict, broken_store, invalid_term, …) print a
fixed-words stderr line and exit **1** (the store file is untouched on failure). Consumes the landed
`VocabularyStore`/`default_store()`/`VocabularyError` from P1.M4.T1.S1.

**Deliverable** (1 modified source file + 1 new test file; everything else fenced):
1. `voice_typing/ctl.py` — MODIFY: register `"vocab"` in `_COMMANDS` (:107) + the `--help` epilog
   `subcommands:` line (:629); ADD `_build_vocab_parser()` + `_run_vocab(rest) -> int`; ADD the
   intercept `if cmd == "vocab": return _run_vocab(args.vocab_args)` as the FIRST check in main()'s
   validate-BEFORE-I/O block (before `_default_control_socket_path()` :908); the top-level parser gains
   `vocab` with `nargs=argparse.REMAINDER` (so the sub-parser's own argparse errors route through
   `parse_argv` → 64).
2. `tests/test_voicectl_vocab.py` — CREATE: in-process `ctl.main([...])` suite (T11a workflow + the
   exit-code matrix + the daemon-less proof + broken-store safety).

**Success Definition**:
- (a) `timeout 120 .venv/bin/python -m pytest tests/test_voicectl_vocab.py tests/test_voicectl.py
  tests/test_vocabulary_store.py -q` → green; `git status --porcelain` shows ONLY the 2 files.
- (b) **Daemon-less**: every vocab path returns BEFORE `_default_control_socket_path()`; the test
  suite patches `ctl._default_control_socket_path` to raise and `delenv("XDG_RUNTIME_DIR")` — no
  case trips it. `XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl vocab --help` exits 0.
- (c) **Exit codes**: missing verb / unknown flag / extra positional → **64** (argparse via
  `parse_argv`, never 2); `VocabularyError` → stderr `voicectl: vocab: <code>: <message>`, exit **1**;
  success → 0. `--help` → argparse `SystemExit(0)` propagates (exits 0). Exit 2 is NEVER produced by vocab.
- (d) **Output text** (pinned; T2.S2/M5 docs rely on it): add/remove → `changed: <term>[ -> <heard>]
  in profile <p>; applies on the next start` or `unchanged: <term> in profile <p>`; list → header
  `selected profile: <sel>`, rows `  <term>  -> <h1>, <h2>` (own) and `* <term> ... (inherited)`,
  `no entries` when empty; use → `using profile <name>; applies on the next start` / `unchanged ...`.
- (e) **Store semantics preserved end-to-end**: `remove --instead-of` on the LAST correction keeps the
  term as a bare hint (store rule); idempotent re-add/re-remove → `unchanged`; `add --profile NAME`
  auto-creates the profile; `use linux|default|off` work; `use <unknown>` → exit 1, file byte-identical;
  a broken store (garbage JSON) → exit 1, file byte-identical (store raises `broken_store` before any write).
- (f) `voicectl --help` lists `vocab`; `vocab --help` prints the §4.11 workflow (add a term; add a
  correction; list; use a profile; `use off`).
- (g) NO out-of-scope code: no `--vocab` on the six arm commands (P1.M4.T2.S2), no daemon/feedback/
  hotword/correction wiring (T3/T4), no adapter fields (T5), no edits to `vocabulary.py` (T1.S2 in
  flight), README/config/pyproject/systemd/hypr-binds untouched.

## User Persona

**Target User**: the operator teaching dictation names/jargon from a shell (and P1.M5.T1.S1, which
documents this surface). Secondary: P1.M4.T2.S2 (`--vocab` override) reuses the same exit-code and
message conventions.

**Use Case**: `voicectl vocab add hyprland` → "changed: hyprland in profile default; applies on the
next start". The recognizer keeps hearing "Hyperland": `voicectl vocab add hyprland --instead-of
Hyperland` → changed. Later a Linux-specific stint: `voicectl vocab add systemd --profile linux`,
`voicectl vocab use linux`, `voicectl vocab list --profile linux` (shows inherited vs own). Done:
`voicectl vocab use default` (or `off`). No daemon needed — works right after install.

**Pain Points Addressed**: BUG-005 — the §4.11 feature is wholly absent (`voicectl vocab …` → exit 64
"invalid command"; `vocab add` → argparse exit 2, colliding with daemon-not-running). This task ships
the user-facing command group with uniform 64/1/0 exit semantics and a helpful workflow `--help`.

## Why

- **PRD §4.11 + acceptance #15 require it**; T11a (the workflow test) is this task's gate.
- **Daemon-less by design**: vocabulary edits are config-file operations; requiring a running daemon
  would make `vocab` fail with exit 2 on a fresh install. Intercepting before socket resolution
  (the same validate-before-I/O discipline `session`/`recover` use) keeps exit 2 exclusive to
  daemon-not-running (BUG-009's hard-won rule).
- **Exit-code uniformity (BUG-009)**: the sub-parser MUST go through the existing `parse_argv`
  (whose docstring already reserves this reuse) — a bare `parse_args` would reintroduce exit 2.
- **Small, fenced, unblocks the milestone**: one command group + tests; `--vocab`, daemon application,
  corrections and adapters are separate planned tasks.

## What

### ctl.py edits (the only modified source file)

1. `_COMMANDS` (:107): add `"vocab",` (with a trailing comment: `# PRD §4.11 personal vocabulary —
   daemon-less (P1.M4.T2.S1)`). Epilog (:629): extend the `subcommands:` line with
   `vocab add|list|remove|use` and add one line: `vocab = personal vocabulary (daemon-less):
   add <term> [--instead-of HEARD] [--profile NAME] | list [--profile NAME] | remove ... | use NAME|default|off`.
2. `_build_parser()`: add `parser.add_argument("vocab_args", nargs=argparse.REMAINDER, help=argparse.SUPPRESS)`.
   **CRITICAL — the top-level parser has TWO `nargs="?"` positionals before it: `cmd` (:662) AND `id`
   (:665-668, the `recover [ID]` argument).** `id` is parsed BEFORE the REMAINDER and captures the FIRST
   word after `vocab` — the verb. Verified (Py 3.12.10, exact parser shape): `['vocab','add','hyprland',
   '--instead-of','Hyperland']` → `cmd='vocab', id='add', vocab_args=['hyprland','--instead-of','Hyperland']`;
   `['vocab','list']` → `id='list', vocab_args=[]`. So REMAINDER alone does NOT carry the verb — the
   intercept MUST re-join `id` (see §4).
3. New module-level functions (place near `_build_parser`):
```python
_VOCAB_WORKFLOW = (
    "workflow:\n"
    "  voicectl vocab add <term>                       teach a name/jargon term (hotword hint)\n"
    "  voicectl vocab add <term> --instead-of HEARD    correct a word the recognizer keeps mishearing\n"
    "  voicectl vocab list [--profile NAME]            show own vs inherited entries + the selected profile\n"
    "  voicectl vocab remove <term> [--instead-of HEARD] [--profile NAME]\n"
    "  voicectl vocab use NAME|default|off             select the profile for future starts (off = none)\n"
    "changes apply on the next start; stored under $XDG_CONFIG_HOME/voice-typing/ (portable, atomic writes)."
)

def _build_vocab_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="voicectl vocab", description="Personal vocabulary (PRD §4.11).",
                               epilog=_VOCAB_WORKFLOW, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="verb", required=True)
    a = sub.add_parser("add", help="add a term and/or a correction"); a.add_argument("term")
    a.add_argument("--instead-of", default=None); a.add_argument("--profile", default="default")
    l = sub.add_parser("list", help="list entries"); l.add_argument("--profile", default=None)
    r = sub.add_parser("remove", help="remove a correction or a whole term"); r.add_argument("term")
    r.add_argument("--instead-of", default=None); r.add_argument("--profile", default="default")
    u = sub.add_parser("use", help="select the profile for future starts"); u.add_argument("name")
    return p

def _run_vocab(rest: list[str]) -> int:
    """Daemon-less vocab group (PRD §4.11). 64 usage (via parse_argv), 1 store error, 0 ok. Never 2."""
    sub = parse_argv(_build_vocab_parser(), rest)
    if sub is None:
        return _EX_USAGE
    try:
        store = default_store()
        if sub.verb == "add":
            res = store.add(sub.term, sub.instead_of, sub.profile)
        elif sub.verb == "remove":
            res = store.remove(sub.term, sub.instead_of, sub.profile)
        elif sub.verb == "use":
            res = store.use(sub.name)
        else:  # list
            print(f"selected profile: {store.selection()}")
            rows = store.listing(sub.profile)
            if not rows: print("no entries")
            for term, heards, inherited in rows:
                mark = "* " if inherited else "  "
                tail = f"  -> {', '.join(heards)}" if heards else ""
                print(f"{mark}{term}{tail}{' (inherited)' if inherited else ''}")
            return 0
        if sub.verb == "use":
            print((f"using profile {res.profile}; applies on the next start") if res.changed
                  else f"unchanged: profile {res.profile}")
        else:
            pair = f"{res.term}" + (f" -> {sub.instead_of}" if sub.instead_of else "")
            print((f"changed: {pair} in profile {res.profile}; applies on the next start") if res.changed
                  else f"unchanged: {pair} in profile {res.profile}")
        return 0
    except VocabularyError as e:          # fixed-code, fixed-words message (never raw bytes)
        print(f"voicectl: vocab: {e}", file=sys.stderr); return 1
    except OSError as e:                  # io_error wording parity
        print(f"voicectl: vocab: io_error: {e}", file=sys.stderr); return 1
```
4. `main()`: FIRST line of the validate block (right after the `cmd not in _COMMANDS` 64 check,
   BEFORE the `args.copy`/`context_route`/`args.id` checks):
   `if cmd == "vocab": return _run_vocab(([args.id] if args.id is not None else []) + args.vocab_args)`
   — re-join the `id` positional (the verb) in front of the REMAINDER. Without this EVERY vocab
   invocation exits 64 (the sub-parser sees `['hyprland', …]` / `[]`).
5. Imports: `from voice_typing.vocabulary import VocabularyError, default_store` (lazy inside
   `_run_vocab` is acceptable if the module-top import would create a cycle — it does not; prefer top-level).

### Success Criteria
- [ ] Both files; suites green; `git status --porcelain` = exactly `voice_typing/ctl.py` (M) + the new test file.
- [ ] Exit matrix: 64 (missing verb, unknown flag, extra positional), 1 (VocabularyError incl. unknown profile on `use`, broken store, OSError), 0 (all successes), `--help` → 0. Never 2.
- [ ] Daemon-less proof: patched `_default_control_socket_path` never called; XDG_RUNTIME_DIR unset in every case.
- [ ] Output strings exactly as in Success Definition (d); T11a workflow passes end-to-end on a tmp XDG_CONFIG_HOME.
- [ ] Broken store / unknown profile → file bytes unchanged.
- [ ] `voicectl --help` mentions vocab; `vocab --help` prints the workflow (SystemExit 0).

## All Needed Context

### Context Completeness Check
_Pass._ The consumed store API is quoted with semantics; the ctl.py anchors (:107/:134/:151/:611/:629/:687/:803/:846-883/:908) are located; the full source for the new functions + the exact intercept placement are pinned; the test matrix is case-enumerated; validation commands are executable.

### Documentation & References
```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T2S1/research/voicectl_vocab_cli.md
  why: "§1 the consumed store API verbatim (add/remove/use/listing/selection semantics + VocabularyError codes), ctl.py anchors, parse_argv reuse; §2 design + pinned output text; §3 the test matrix."
  section: "ALL."
- file: voice_typing/vocabulary.py
  why: "READ-ONLY consumer contract: VocabularyError :67 (str == 'code: message'), ChangeResult :92, default_store :132, listing :337 (term, heards, inherited), add :386, remove :431 (last correction keeps the hint), use :458 (unknown_profile AFTER _read_strict → broken_store first, no write)."
  gotcha: "Do NOT edit (T1.S2 is modifying it in parallel). XDG seam = XDG_CONFIG_HOME env (store_path)."
- file: voice_typing/ctl.py
  why: "MODIFY. _COMMANDS :107, _EX_USAGE :151, _build_parser :611 + epilog :629, the TWO nargs='?' positionals cmd :662 and id :665-668 (recover [ID]), parse_argv :687 (docstring reserves the vocab reuse), main :803 with the validate block :846-883 and socket resolution :908. session/recover = the validate-before-I/O template."
  gotcha: "Intercept must precede :908. Use parse_argv for the sub-parser (never bare parse_args → would exit 2). Keep BOTH existing positionals (cmd, id) as-is; add a separate REMAINDER arg AFTER id — and re-join id in the intercept (id captures the verb)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T1S2/PRP.md
  why: "Parallel sibling: lands correct() in vocabulary.py; fences ctl.py → zero overlap with this task."
- docfile: PRD.md
  section: "§4.11 (the vocab command shapes, profiles, store location, the shell workflow block) + acceptance #15."
- docfile: AGENTS.md
  section: "Rules 1-2: GNU timeout + bash timeout; never foreground the daemon (vocab never needs it)."
```

### Current Codebase tree (excerpt)
```bash
voice_typing/ctl.py                 # MODIFY (the only source edit)
voice_typing/vocabulary.py          # LANDED (T1.S1); T1.S2 edits correct() in parallel — READ ONLY here
tests/test_voicectl.py tests/test_vocabulary_store.py   # regression spot-checks
tests/test_voicectl_vocab.py        # CREATE
# NOT this task: --vocab on arm cmds (T2.S2), daemon hints/corrections (T3/T4), adapters (T5)
```

### Desired Codebase tree
```bash
voice_typing/ctl.py                 # + "vocab" in _COMMANDS/epilog, + REMAINDER arg, + _VOCAB_WORKFLOW,
                                    #   _build_vocab_parser, _run_vocab, + the main() intercept
tests/test_voicectl_vocab.py        # CREATE: ~22 cases (T11a workflow, exit matrix, daemon-less, safety)
```

### Known Gotchas
```python
# CRITICAL #1 — EXIT 2 IS RESERVED FOR DAEMON-NOT-RUNNING. The sub-parser MUST be parsed via
#   parse_argv (argparse SystemExit(2) → None → 64). A bare parse_args reintroduces BUG-009 for vocab.
# CRITICAL #2 — DAEMON-LESS BY PLACEMENT. The intercept goes BEFORE _default_control_socket_path()
#   (:908) — with XDG_RUNTIME_DIR unset that function RAISES; the tests patch it to raise AssertionError
#   so any accidental socket resolution fails the suite loudly. Never touch the mic/socket in vocab.
# CRITICAL #3 — "unknown profile -> 64" in the contract means a USAGE error (missing/extra args).
#   `use <unknown>` and `add --profile <unknown>` are STORE operations: use → VocabularyError
#   unknown_profile → exit 1 (file untouched); add --profile AUTO-CREATES the profile → exit 0.
#   Do not "fix" the store's auto-create; it is T1.S1's documented semantics.
# CRITICAL #4 — THE STORE IS THE SOURCE OF TRUTH FOR SEMANTICS: removing the last correction keeps the
#   bare hint; bare add on an entry with corrections = unchanged; idempotent ops = unchanged. The CLI
#   only formats ChangeResult(changed, profile, term) — never re-implements rules.
# CRITICAL #5 — BROKEN STORE SAFETY: store.use/_read_strict raises broken_store BEFORE any write; the
#   CLI must not catch-and-retry, must not repair, must not create the file. Print str(e) (fixed words,
#   no raw bytes — the store guarantees this) and exit 1. Test asserts the file's bytes are unchanged.
# CRITICAL #6 — REMAINDER vs SUBPARSERS + THE `id` POSITIONAL: do NOT use the top-level parser's
#   add_subparsers (it would change exit codes/usage and `--help` for every command). The top-level parser
#   has TWO nargs='?' positionals — cmd (:662) and id (:665, `recover [ID]`) — and id is parsed BEFORE an
#   appended REMAINDER, so id CAPTURES THE VERB: `vocab list` → id='list', vocab_args=[]. The intercept
#   MUST pass `([args.id] if args.id is not None else []) + args.vocab_args`. Verified: without the re-join
#   every vocab command exits 64. Also `vocab --help` → id=None, vocab_args=['--help'] — the top-level help
#   action does NOT fire; the SUB-parser's --help (SystemExit(0) + workflow epilog) is what tests observe.
# CRITICAL #7 — --help MUST EXIT 0: parse_argv propagates SystemExit(0). Tests assert it via
#   pytest.raises(SystemExit) with code 0 (and capsys the workflow text).
# GOTCHA #8 — FULL PATHS + TIMEOUTS: `.venv/bin/python -m pytest` under `timeout 120` (bash 180);
#   the CLI probe `XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl vocab --help` (bash 60).
#   No daemon, no GPU, no mic anywhere in this task.
# GOTCHA #9 — hermetic test env: monkeypatch XDG_CONFIG_HOME → tmp_path (the store writes there);
#   delenv XDG_RUNTIME_DIR; never read the operator's real ~/.config store.
```

## Implementation Blueprint

### Data models
No new data models — the CLI consumes `ChangeResult`/`VocabularyError`/listing tuples from the store.

### Implementation Tasks
```yaml
Task 1: PREFLIGHT (no mutation)
  - RUN: grep -nE "^_COMMANDS|^_EX_USAGE|^def parse_argv|^def _build_parser|^def main" voice_typing/ctl.py
         grep -nE 'add_argument\("cmd"|add_argument\("id"|nargs="\?"' voice_typing/ctl.py   # BOTH positionals (:662 cmd, :665 id)
         test ! -e tests/test_voicectl_vocab.py && echo "ok: target free"
         timeout 60 .venv/bin/python -c "import voice_typing.ctl as c; n=c._build_parser().parse_args(['vocab','list']); print(n.cmd, repr(n.id), getattr(n,'vocab_args',None))"  # expect: vocab 'list' (None today)
  - EXPECTED: anchors at :107/:151/:687/:611/:803 (re-locate if shifted); the `id` positional present at :665; today 'list' lands in id; target free; suites green.
         timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py tests/test_vocabulary_store.py -q | tail -1
  - EXPECTED: anchors at :107/:151/:687/:611/:803 (re-locate if shifted); target free; suites green.

Task 2: WRITE tests/test_voicectl_vocab.py FIRST (RED). Fixtures per research §3 (XDG_CONFIG_HOME→tmp_path,
        _default_control_socket_path → raise, delenv XDG_RUNTIME_DIR). Cases: T11a workflow (add hyprland;
        add --instead-of Hyperland → changed; list shows "hyprland  -> Hyperland" + selected profile default);
        remove --instead-of (changed, hint kept per listing); remove --instead-of again (unchanged);
        remove term (changed); remove again (unchanged); list empty → "no entries"; add --profile linux +
        list --profile linux (own + inherited marks) + use linux / default / off (changed then unchanged);
        **VERB-SWALLOW GUARDS (the cases that expose the `id` capture): `ctl.main(['vocab','list'])` → 0
        (prints `selected profile: default` + `no entries`) and `ctl.main(['vocab','add','hyprland'])` → 0
        (prints `changed: hyprland …`); plus `ctl.main(['vocab','use','off'])` → 0;**
        missing verb → 64; `vocab add` (no term) → 64; `vocab bogus` → 64; `vocab list --nope` → 64;
        use unknown → 1 + file bytes unchanged; broken store (write b"{not json") → 1 + bytes unchanged;
        `vocab --help` → SystemExit(0) raised by the SUB-parser, with the workflow text in capsys (the
        top-level help action does NOT fire — REMAINDER takes `--help`); `--help` mentions vocab; daemon-less proof.

Task 3: MODIFY voice_typing/ctl.py per What (1-5). GREEN the suite. Run the existing voicectl suites.

Task 4: VALIDATE L1-L4. If a commit is directed:
  "P1.M4.T2.S1: voicectl vocab add|list|remove|use — daemon-less command group (64 usage / 1 store error)".
```

### Implementation Patterns & Key Details
```python
# PATTERN — daemon-less proof fixture (the contract's MOCKING clause):
@pytest.fixture
def hermetic(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    def _boom(*a, **k): raise AssertionError("vocab must never resolve the control socket")
    monkeypatch.setattr(ctl, "_default_control_socket_path", _boom)
    return tmp_path

# PATTERN — THE VERB RE-JOIN (the `id` positional captures the verb; REMAINDER holds the rest):
#   if cmd == "vocab": return _run_vocab(([args.id] if args.id is not None else []) + args.vocab_args)
# PATTERN — verb-swallow guards (fail if the re-join is missing):
assert ctl.main(["vocab", "list"]) == 0            # id='list' must reach the sub-parser as the verb
assert ctl.main(["vocab", "add", "hyprland"]) == 0 # id='add', REMAINDER=['hyprland']
# PATTERN — usage errors stay 64 (parse_argv returns None), store errors stay 1:
assert ctl.main(["vocab", "add"]) == 64            # argparse: missing 'term' → 64, not 2
assert ctl.main(["vocab", "use", "nope"]) == 1     # unknown_profile → stderr + 1
```

### Integration Points
```yaml
CLI SURFACE (consumed by users + P1.M5.T1.S1 docs; T2.S2 reuses the conventions):
  - "voicectl vocab add|list|remove|use — daemon-less; store under $XDG_CONFIG_HOME/voice-typing/"
  - "exit 0 ok | 64 usage | 1 store error (never 2)"
NO INTEGRATION TOUCHED: "no daemon/feedback/streaming/vocabulary.py edits; no socket protocol change;
                         no --vocab on arm commands (T2.S2); no README/config/pyproject changes."
```

## Validation Loop

### Level 1: Syntax & purity
```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python -m py_compile voice_typing/ctl.py tests/test_voicectl_vocab.py && echo "L1 OK"
env -u XDG_RUNTIME_DIR timeout 30 .venv/bin/python -c "import voice_typing.ctl; print('import ok')"
```

### Level 2: Unit tests (the gate)
```bash
timeout 120 .venv/bin/python -m pytest tests/test_voicectl_vocab.py -q          # bash timeout 180
timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py tests/test_voicectl_session.py \
  tests/test_voicectl_recover.py tests/test_vocabulary_store.py -q | tail -1    # unregressed
# Expected: 0 failed. A 2 from any vocab case = the sub-parser bypassed parse_argv (Critical #1).
```

### Level 3: CLI probes (daemon-less, no socket)
```bash
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl vocab --help; echo "exit=$?"   # bash 60; exit 0
D=$(mktemp -d); trap 'rm -rf "$D"' EXIT
XDG_CONFIG_HOME="$D" XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl vocab add hyprland; echo "exit=$?"
XDG_CONFIG_HOME="$D" XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl vocab use nope; echo "exit=$?"   # 1
XDG_CONFIG_HOME="$D" XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl vocab add; echo "exit=$?"       # 64
```

### Level 4: Scope guards
```bash
git status --porcelain    # ONLY voice_typing/ctl.py (M) + tests/test_voicectl_vocab.py (??)
git diff --stat voice_typing/vocabulary.py voice_typing/daemon.py voice_typing/feedback.py config.toml pyproject.toml README.md | wc -l   # 0
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl --help | grep -c vocab   # ≥ 1
```

## Final Validation Checklist
- [ ] L1-L4 green; new + existing voicectl/vocabulary suites pass; scope guard clean.
- [ ] Exit matrix 0/1/64 exact; never 2; `--help` exits 0 for both parsers.
- [ ] Daemon-less proven (socket resolver patched to raise; XDG_RUNTIME_DIR unset in every case).
- [ ] Output strings exactly as pinned; T11a workflow passes; broken store/unknown profile leave bytes unchanged.
- [ ] Docstring on `_run_vocab` states the exit taxonomy + the daemon-less placement rule; no new deps/config.

## Anti-Patterns to Avoid
- ❌ Don't parse the vocab sub-parser with bare `parse_args` (exit 2 leak — BUG-009 regression).
- ❌ Don't resolve the socket (or import daemon code) on the vocab path; don't place the intercept after :908.
- ❌ Don't re-implement store rules in the CLI; don't auto-repair a broken store or create the file on error.
- ❌ Don't add `--vocab` to arm commands, daemon hint/correction wiring, or adapter fields (later tasks).
- ❌ Don't change the top-level parser's shape (subparsers) — REMAINDER on a separate arg only.
- ❌ Don't print raw file bytes in errors; don't exit 2 from vocab.
- ❌ Don't run commands without GNU timeout + `.venv/bin/python`; no daemon/GPU/mic needed anywhere.

**Confidence Score: 9/10.** The store API is landed and quoted; the ctl.py anchors, the intercept
placement, the full new source, the pinned output strings, and the case-enumerated test matrix are all
specified; `parse_argv`'s docstring already reserves this exact reuse. −1: anchor line numbers may
shift (Task 1 re-locates), and the store's exact listing tuple for inherited rows should be confirmed
against `listing()` at preflight.

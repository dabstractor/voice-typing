# PRP — P1.M2.T2.S1: `parse_argv` helper — argparse usage errors → 64; keep 2 for daemon-not-running (BUG-009)

**Plan:** `plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1` · **Parent:** P1.M2.T2 (Usage errors exit 64 uniformly) · **PRD:** §4.8 exit-code contract (0 success / 1 logical failure / 2 daemon-not-running — EXCLUSIVE / 64 usage) · **Sibling contract:** this item exports `voice_typing.ctl.parse_argv` for **P1.M4.T2.S1** (the `vocab` sub-parser). Parallel **P1.M2.T1.S1** (BUG-004) edits `daemon.py`/`streaming.py`/README — disjoint from `ctl.py`/`test_voicectl.py`.

---

## Goal

**Feature Goal**: Close BUG-009: `voicectl`'s **argparse-level** usage errors — an unknown option (`status --bogus`) or a third positional (`recover <id> extra`, `vocab add hyprland`) — let argparse's `SystemExit(2)` escape `main()`, so a typo exits **2**, the code the module docstring, `main`'s docstring and `--help` reserve **exclusively** for daemon-not-running. A wrapper mapping `2 → "daemon down"` misdiagnoses a typo. Add one exported helper `parse_argv(parser, argv) -> argparse.Namespace | None` that catches `SystemExit`: code **2** → print the parser usage + a fixed "usage error (exit 64; exit 2 is reserved for daemon-not-running)" line to stderr and return `None` (caller returns `_EX_USAGE`); any other code (`0` for `--help`) → `raise` unchanged. Wire it at the single parse seam in `main()`. Every post-parse path (manual 64s, XDG-unset → 2, OSError → 2, success) is byte-identical.

**Deliverable** (2 files; TDD):
1. `voice_typing/ctl.py` — NEW module-level `parse_argv(parser, argv)` (exported, no underscore); `main()` uses it (`None → return _EX_USAGE`); [Mode A] `_build_parser` + `main` docstrings state that argparse's own usage errors now map to 64 and `--help`'s exit 0 propagates.
2. `tests/test_voicectl.py` — 6 in-process tests: unknown option → 64; third positional → 64; manual usage errors stay 64 (regression); `--help` still raises `SystemExit(0)`; daemon-not-running still 2; the helper's direct contract (Namespace / None / help / non-2 propagation).

**Success Definition**:
- (a) `ctl.main(["status", "--bogus"]) == 64`, `ctl.main(["recover", "<uuidv4>", "extra"]) == 64`, `ctl.main(["toggle", "extra", "more"]) == 64` — each with stderr containing `"usage error (exit 64"` and `"reserved for daemon-not-running"`, stdout empty.
- (b) `ctl.main(["toggle", "extra"]) == 64`, `ctl.main(["bogus"]) == 64`, `ctl.main([]) == 64` — the existing manual paths unchanged.
- (c) `ctl.main(["--help"])` raises `SystemExit` with `code == 0` (help on stdout, no usage-error line on stderr).
- (d) A valid command with the daemon down (`XDG_RUNTIME_DIR` unset, or socket absent) still returns **2**; the three existing exit-2 tests pass unchanged.
- (e) Field check: `XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl status --bogus; echo $?` → **64** (was 2).
- (f) `timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py -q` → **no NEW failures** (QA-verified: exactly one pre-existing red at HEAD, `test_main_cancel_round_trip_returns_zero_and_routes`, owned by the parallel BUG-004 item — identical with/without this change); `ctl.parse_argv` is importable by P1.M4.T2.S1; `git status --short` == the 2 files.

**Confidence Score**: 10/10 — the bug is reproduced live for all three argparse shapes with the controls, the helper's semantics are verified in-process against the real parser (Namespace / None / `SystemExit(0)` re-raised), the exact seam and its surrounding unchanged code are pinned by line, and the test idioms are quoted from the file.

---

## User Persona

**Target User**: the operator's keybind scripts/wrappers that branch on `voicectl`'s exit code (the documented contract: `2` = daemon not running).

**Use Case**: A wrapper runs `voicectl status --bogus` after a typo'd edit. Today it sees `2` and reports "daemon down" (maybe even restarts the service). After this fix it sees `64` — "usage error" — and surfaces the typo.

**Pain Points Addressed**: the exit-code contract violation that makes argparse typos indistinguishable from a dead daemon.

## Why

- **The documented contract is currently false.** Module docstring :9-10: `2 … — EXCLUSIVE`; `main` docstring :782-786: "NEVER raises on the usage path: every path returns an int … so usage errors map to 64 while 2 stays exclusive"; `--help` :624: "64 on a usage error". argparse-level errors violate all three.
- **One seam, one helper.** `main` has exactly one `parse_args` call (:817); argparse raises `SystemExit(2)` there after printing its own error. Catching that one exception maps the whole class (unknown flags, extra positionals — including future ones like `vocab add x`) without enumerating cases.
- **Reusable.** P1.M4.T2.S1's `vocab` sub-parser needs the identical mapping; exporting `parse_argv` makes that task a one-liner and keeps the exit-code law in one place.
- **`--help` must keep exiting 0** — it travels the same `SystemExit` seam with code 0, so the helper re-raises anything that is not 2 (verified live).

## What

Add `parse_argv` (catch `SystemExit`; 2 → usage + fixed line + `None`; else re-raise) and use it at the `main()` parse seam. Update the two docstrings whose claims become true. Add 6 tests.

### Success Criteria

- [ ] `parse_argv(parser, argv)` exists at module level in `ctl.py`; `main()` returns `_EX_USAGE` on `None`.
- [ ] Argparse-level errors (unknown option, 3rd positional) → 64 with the fixed stderr line; `--help` → `SystemExit(0)`; non-2/non-0 codes propagate.
- [ ] Manual 64s, exit-2 paths, aliases, `format_result`, `send_command` unchanged (existing tests green).
- [ ] `_build_parser` + `main` docstrings updated (Mode A); `--help` description stays accurate.
- [ ] `git status --short` == `voice_typing/ctl.py`, `tests/test_voicectl.py`.

## All Needed Context

### Context Completeness Check

_Pass._ The bug is reproduced live with all shapes + controls (research §1); the seam, argparse's pre-printed stderr, `format_usage()`, and `--help`'s `SystemExit(0)` are verified in-process (research §2); the helper's exact behavior is executed live (research §3, incl. the duplicate-usage nuance and the fixed-line-only test rule); the `main()` wiring and the unchanged tail are pinned by line (research §4); the six tests mirror quoted file idioms (research §5); docs + scope are explicit (research §6-7).

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M2T2S1/research/bug009_argparse_exit64.md
  why: "§1 live repro table (2s vs 64s vs help 0 vs daemon-down 2). §2 the seam: argparse prints usage+error to
        stderr THEN raises SystemExit(2); --help raises SystemExit(0); format_usage() exists. §3 the helper
        VERIFIED LIVE + the duplicate-usage nuance (assert on the fixed line only). §4 the main() wiring + why
        `toggle extra` is already 64 (manual check) and what is NEW (unknown option, 3rd positional). §5 the 6
        tests with idioms. §6 docstrings. §7 scope (export for M4.T2.S1; parallel item disjoint)."
  section: "ALL load-bearing. §2-§4 (seam + helper + wiring), §5 (tests) are the core."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/cancel_cli_and_suite.md
  why: "§BUG-009 (the item's RESEARCH NOTE): main :744/:773 lets SystemExit(2) escape; --help exits 0 via the
        same seam; manual 64s only after parsing; exit 2 reserved at :833-839/:907-911; existing tests' 64/2
        lines; DECISION: parse_argv catches SystemExit — 2 → usage + fixed line + signal 64, 0 → raise; apply
        at :773; the vocab sub-parser (M4) must reuse it."
- file: voice_typing/ctl.py
  why: "The file being edited. Module docstring exit table :7-10; _EX_USAGE :151; _build_parser :611-682
        (docstring :611-614; description :622-625; positionals cmd/id nargs='?'; --copy; --context-stdin); main
        :781+ (docstring :782-786; THE SEAM `args = _build_parser().parse_args(argv)` at :817 — the only
        parse_args call; then `cmd = args.cmd` :818, alias remap, the manual `cmd not in _COMMANDS` 64 block,
        XDG RuntimeError → 2, OSError → 2, the rest)."
  critical: "Replace ONLY the :817 line (plus the None check right after). The helper goes at module level near
             _build_parser. Do not touch _COMMANDS/_ALIASES/format_result/send_command or any post-parse logic."
- file: tests/test_voicectl.py
  why: "Idioms: in-process `assert ctl.main([...]) == 64` (test_lite_commands_are_rejected_as_usage_errors :77-83);
        exit-2 via monkeypatch.delenv('XDG_RUNTIME_DIR') (:300-301) / setenv to tmp_path with no socket (:284-291);
        help-content tests read format_help (:478-545). Use capsys for stderr; pytest.raises(SystemExit) for --help."
  critical: "Assert the FIXED LINE ('usage error (exit 64') — NOT the whole stderr (argparse prepends its own usage
             + error lines). Keep the three existing exit-2 tests untouched."
- file: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M2T1S1/PRP.md
  why: "The parallel item (BUG-004): daemon.py cancel + streaming.py comment + README. Does NOT touch ctl.py or
        test_voicectl.py. Disjoint — no merge conflict."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/ctl.py          # EDIT: +parse_argv (module level, exported); main() seam → None ⇒ 64; two docstrings.
tests/test_voicectl.py       # EDIT: +6 tests (in-process ctl.main); existing exit-code tests unchanged.
# daemon.py / streaming.py / README.md — parallel P1.M2.T1.S1's. Untouched here.
```

### Known Gotchas

```python
# CRITICAL #1 — ARGPARSE PRINTS BEFORE IT RAISES. On `status --bogus`, argparse writes its own
#   `usage: voicectl …` + `voicectl: error: unrecognized arguments: --bogus` to stderr and THEN raises
#   SystemExit(2). The helper's extra lines come AFTER. Implement the item's LOGIC literally
#   (format_usage() + the fixed line) and have tests assert ONLY on the fixed line — never on full stderr.
# CRITICAL #2 — RE-RAISE EVERYTHING THAT IS NOT 2. `--help` arrives as SystemExit(0) through the same seam;
#   it must keep propagating so `[project.scripts]`'s sys.exit(main()) yields exit 0 (main(['--help']) raises).
#   A hypothetical non-2/non-0 code also propagates — do not swallow it.
# CRITICAL #3 — `toggle extra` IS ALREADY 64 AND MUST STAY 64. argparse accepts two positionals (cmd, id); the
#   manual `id`-with-non-recover check returns 64 after parsing. The NEW cases are unknown options and a THIRD
#   positional. Don't "fix" the manual checks — add a regression test that they still fire.
# CRITICAL #4 — EXIT 2 MUST REMAIN EXCLUSIVE. The XDG-unset → 2 (:833-839) and OSError → 2 (:907-911) paths are
#   untouched; the three existing exit-2 tests must pass unchanged, and a valid command with the daemon down must
#   still return 2 (not 64) — the helper only converts argparse's own errors.
# CRITICAL #5 — EXPORT THE HELPER WITHOUT AN UNDERSCORE (`def parse_argv`): P1.M4.T2.S1 imports it for the vocab
#   sub-parser. Give it the exact signature `parse_argv(parser, argv) -> argparse.Namespace | None`.
# CRITICAL #6 — SCOPE: no new command/flag, no _COMMANDS/_ALIASES change, no format_result/send_command change, no
#   README edit (P1.M5.T1.S1 owns the docs sweep; the documented contract is what this task RESTORES).
# CRITICAL #7 — AGENTS.md: `timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py -q` (bash ≥180) and the
#   field check under `timeout 30`. In-process tests need no daemon; never touch the live one. Full paths.
```

## Implementation Blueprint

### Data models and structure

None. One pure function over `argparse.ArgumentParser`; `main()`'s return contract is unchanged (int in every non-help path; `--help` still raises `SystemExit(0)` as documented).

### Implementation Tasks (ordered; TDD — tests RED first)

```yaml
Task 1: EDIT tests/test_voicectl.py — the 6 tests (RED)
  - unknown option → 64; third positional → 64 (valid uuid + extra; toggle + 2 extras);
    manual usage errors stay 64 (toggle extra / bogus / []); --help raises SystemExit(0);
    daemon-down still 2 (delenv + socket-absent); parse_argv direct contract.

Task 2: EDIT voice_typing/ctl.py — parse_argv + the seam (GREEN)
  - Add `def parse_argv(parser, argv)` at module level right AFTER `_build_parser` (verbatim in Patterns).
  - Replace `args = _build_parser().parse_args(argv)` with the two-line seam (None → return _EX_USAGE).

Task 3: EDIT voice_typing/ctl.py — Mode A docstrings
  - `_build_parser` (:611-614) + `main` (:782-786): argparse's own usage errors now map to 64 via parse_argv;
    --help's exit 0 propagates. (The `--help` description :622-625 needs no change — it becomes true.)

Task 4: VALIDATE — the suite green; field check → 64; git status == 2 files.
```

### Implementation Patterns & Key Details

```python
# (1) The helper — module level, AFTER _build_parser (exported for P1.M4.T2.S1):
def parse_argv(parser: argparse.ArgumentParser, argv: list[str] | None
               ) -> argparse.Namespace | None:
    """parse_args that maps ARGPARSE's own usage errors to exit 64 (BUG-009 / PRD §4.8).

    argparse prints its usage + "error: …" to stderr and raises SystemExit(2) for an unknown
    option or an extra positional — the code voicectl reserves EXCLUSIVELY for daemon-not-
    running. Catch it: code 2 → print the usage + a fixed line and return None (the caller
    returns _EX_USAGE). Any other code propagates unchanged — --help's SystemExit(0) must keep
    exiting 0. The vocab sub-parser (P1.M4.T2.S1) reuses this for its own argparse errors.
    """
    try:
        return parser.parse_args(argv)
    except SystemExit as e:
        if e.code == 2:
            print(parser.format_usage(), end="", file=sys.stderr)
            print("voicectl: usage error (exit 64; exit 2 is reserved for daemon-not-running)",
                  file=sys.stderr)
            return None
        raise

# (2) The seam in main() — replace exactly this line:
    args = _build_parser().parse_args(argv)
# with:
    args = parse_argv(_build_parser(), argv)   # BUG-009: argparse-level usage errors → 64
    if args is None:
        return _EX_USAGE
# everything from `cmd: str | None = args.cmd` onward is UNCHANGED.

# (3) Test core (tests/test_voicectl.py):
def test_argparse_unknown_option_is_usage_error_64(monkeypatch, capsys):
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)   # a mis-routed path would surface as 2
    assert ctl.main(["status", "--bogus"]) == 64
    err = capsys.readouterr()
    assert "usage error (exit 64" in err.err and "reserved for daemon-not-running" in err.err
    assert err.out == ""

def test_help_still_exits_zero(capsys):
    with pytest.raises(SystemExit) as ei:
        ctl.main(["--help"])
    assert ei.value.code == 0
    out = capsys.readouterr()
    assert "Exits 0 on success" in out.out and "usage error" not in out.err
```

### Integration Points

```yaml
CLI (no new command/flag):
  - exit codes: "argparse-level usage errors (unknown option, extra positional) → 64; --help → 0;
                 daemon-not-running → 2 (still exclusive); everything else unchanged"
EXPORT:
  - ctl.parse_argv: "parser, argv -> Namespace | None (None ⇒ caller returns 64); reused by P1.M4.T2.S1 (vocab)"
DOCS (Mode A):
  - ctl.py: "_build_parser + main docstrings: argparse's own usage errors map to 64 via parse_argv; --help exit 0 propagates"
```

## Validation Loop

### Level 1–2 (the gate)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py -q                       # bash tool ≥180 s
timeout 300 .venv/bin/python -m pytest tests/test_voicectl_recover.py tests/test_voicectl_session.py tests/test_control_socket.py -q   # neighbors
# Optional: /home/dustin/.local/bin/ruff check voice_typing/ctl.py tests/test_voicectl.py
```

> **Known pre-existing red (QA-verified at HEAD, NOT yours):** `tests/test_voicectl.py::test_main_cancel_round_trip_returns_zero_and_routes`
> fails at pristine HEAD (`1 failed, 73 passed`) and identically with this change applied. It belongs to the
> parallel **P1.M2.T1.S1 (BUG-004)** cancel work (its daemon-side `cancel(keystroke_deleted_char=…)` change is
> in flight). Gate = **no NEW failures** vs HEAD (expect exactly that one name red until S1 lands); do NOT edit
> that test here.

### Level 3 (field check — the exact reproduction, now fixed)

```bash
cd /home/dustin/projects/voice-typing
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl status --bogus; echo $?            # → 64
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl recover 123e4567-e89b-42d3-a456-426614174000 extra; echo $?   # → 64
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl toggle extra; echo $?             # → 64 (unchanged)
XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl status; echo $?                  # → 2   (daemon down, still exclusive)
timeout 30 .venv/bin/voicectl --help >/dev/null; echo $?                                   # → 0
```

### Level 4 (scope guard)

```bash
git status --short   # == voice_typing/ctl.py tests/test_voicectl.py — nothing else
grep -n "parse_args(" voice_typing/ctl.py   # exactly ONE call site left: inside parse_argv
```

## Final Validation Checklist

### Technical Validation
- [ ] `tests/test_voicectl.py` green under `timeout 120`; neighbor CLI suites green.
- [ ] Level-3 field check: `status --bogus` → 64; `recover <uuid> extra` → 64; `toggle extra` → 64; `status` (down) → 2; `--help` → 0.
- [ ] Exactly one `parse_args(` call site remains (inside the helper); `git status` == 2 files.

### Feature Validation
- [ ] Unknown option / third positional → 64 with the fixed stderr line, stdout empty.
- [ ] `--help` raises `SystemExit(0)`; non-2/non-0 codes propagate (helper contract test).
- [ ] Manual 64s (`toggle extra`, `bogus`, `[]`) and all exit-2 paths unchanged (existing tests green).
- [ ] `ctl.parse_argv` exported for P1.M4.T2.S1.

### Code Quality Validation
- [ ] Helper is a single try/except at module level; `main()` change is the two-line seam only.
- [ ] No `_COMMANDS`/`_ALIASES`/`format_result`/`send_command`/post-parse changes; no README edit.
- [ ] Only the 2 files changed.

### Documentation & Deployment
- [ ] `_build_parser` + `main` docstrings updated (Mode A); `--help` description accurate ("64 on a usage error" is now true).
- [ ] No new env vars/keys/commands.

---

## Anti-Patterns to Avoid

- ❌ Don't swallow every `SystemExit` — only code 2 maps to 64; `--help`'s 0 (and anything else) must propagate (Critical #2).
- ❌ Don't assert on the full stderr in tests — argparse prepends its own usage + error line; assert the fixed line only (Critical #1).
- ❌ Don't touch the manual post-parse 64 checks or the exit-2 paths — `toggle extra` is already 64 and daemon-down must stay 2 (Critical #3/#4).
- ❌ Don't name the helper `_parse_argv` — P1.M4.T2.S1 imports the public name (Critical #5).
- ❌ Don't add commands/flags, change `_COMMANDS`/aliases, or edit README (Critical #6).
- ❌ Don't run un-timed commands or touch the live daemon (Critical #7 / AGENTS.md).

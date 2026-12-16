# Research — BUG-009: argparse usage errors → 64 (P1.M2.T2.S1)

The PRP (../PRP.md) is the runbook. This note pins the live reproduction, the exact
seam, the helper semantics verified in-process, the test plan, and the scope.

## 1. The defect (BUG-009, Minor) — REPRODUCED LIVE

```
$ env -u XDG_RUNTIME_DIR .venv/bin/voicectl status --bogus              ; echo $?   → 2
$ env -u XDG_RUNTIME_DIR .venv/bin/voicectl recover not-a-uuid extra    ; echo $?   → 2
$ env -u XDG_RUNTIME_DIR .venv/bin/voicectl vocab add hyprland          ; echo $?   → 2
$ env -u XDG_RUNTIME_DIR .venv/bin/voicectl toggle extra                ; echo $?   → 64  (post-parse manual check)
$ env -u XDG_RUNTIME_DIR .venv/bin/voicectl bogus                       ; echo $?   → 64  (post-parse manual check)
$ .venv/bin/voicectl --help                                              ; echo $?   → 0
$ XDG_RUNTIME_DIR=/nonexistent .venv/bin/voicectl status                 ; echo $?   → 2   (daemon genuinely down)
```
argparse-level errors (unknown option, a 3rd positional) exit **2** — the code the
module docstring (:7-10), `main`'s docstring (:782-786) and `--help` (:624) reserve
EXCLUSIVELY for daemon-not-running. A wrapper mapping `2 → "daemon down"` misdiagnoses
a typo. The manual 64s at :779-815 only fire AFTER a successful parse.

## 2. The seam (verified in-process)

- `main` :817: `args = _build_parser().parse_args(argv)` — argparse prints
  `usage: voicectl [-h] [--copy] [--context-stdin] [cmd] [id]` + `voicectl: error:
  unrecognized arguments: …` to **stderr**, then raises `SystemExit(2)`.
- `--help` raises `SystemExit(0)` through the SAME seam (after printing help to stdout).
- `parser.format_usage()` exists (returns the one-line usage).
- The parser has two `nargs='?'` positionals (`cmd`, `id`) + `--copy` +
  `--context-stdin`; `_EX_USAGE = 64` at :151.

## 3. The helper (semantics verified live)

```python
def parse_argv(parser: argparse.ArgumentParser, argv: list[str] | None
               ) -> argparse.Namespace | None:
    try:
        return parser.parse_args(argv)
    except SystemExit as e:
        if e.code == 2:
            # argparse has ALREADY printed its usage + "error: unrecognized arguments" to stderr.
            print(parser.format_usage(), end="", file=sys.stderr)   # item LOGIC (literal)
            print("voicectl: usage error (exit 64; exit 2 is reserved for daemon-not-running)",
                  file=sys.stderr)
            return None          # caller maps None -> _EX_USAGE
        raise                    # 0 for --help (and anything else): propagate unchanged
```
Verified: `status --bogus`, `recover <uuid> extra`, `toggle extra more` → `None` (with
stderr); `--help` → re-raised `SystemExit(0)` (so `main(['--help'])` still raises 0 —
the `[project.scripts]` wrapper `sys.exit(main())` keeps `--help` exit 0).

**NUANCE (document, don't fight):** argparse prints its own usage + error line BEFORE
the helper's lines, so stderr on an argparse error is 4 lines (argparse usage, argparse
error, format_usage, fixed line). The item's LOGIC names `parser.format_usage()` +
the fixed line literally — implement it as written; the duplicate one-liner usage is
harmless and keeps the item's contract exact. Tests assert on the FIXED LINE only
(`"usage error (exit 64" in err`), never on the full stderr text.

## 4. main() wiring

Replace :817 with:
```python
    args = parse_argv(_build_parser(), argv)
    if args is None:
        return _EX_USAGE            # BUG-009: argparse-level usage error (2 would collide with daemon-down)
```
Everything after (`cmd = args.cmd` … manual 64s … XDG → 2 … OSError → 2) is unchanged.
Note the manual checks still handle the single-extra-positional case (`toggle extra`
→ 64 today and stays 64 — argparse accepts 2 positionals, the manual `id`-with-non-
recover check fires). The NEW cases are: unknown option, and a THIRD positional.

## 5. Tests (in-process `ctl.main([...])`, tests/test_voicectl.py — the file's idiom)

Mirror the existing shapes: `test_lite_commands_are_rejected_as_usage_errors` (:77-83)
asserts `ctl.main([...]) == 64` directly; the exit-2 tests `monkeypatch.delenv(
"XDG_RUNTIME_DIR")` / `setenv` to a tmp_path (:284-301). Use `capsys` for stderr.

1. `test_argparse_unknown_option_is_usage_error_64(monkeypatch, capsys)`:
   `monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)` (so a mis-routed path would
   surface as 2, not a connect) → `ctl.main(["status", "--bogus"]) == 64`; stderr
   contains `"usage error (exit 64"` and `"reserved for daemon-not-running"`; stdout empty.
2. `test_argparse_third_positional_is_usage_error_64(monkeypatch, capsys)`:
   `ctl.main(["recover", "123e4567-e89b-42d3-a456-426614174000", "extra"]) == 64`
   (a valid UUID + extra); also `ctl.main(["toggle", "extra", "more"]) == 64`.
3. `test_manual_usage_errors_still_64` (regression): `ctl.main(["toggle", "extra"]) == 64`
   and `ctl.main(["bogus"]) == 64` and `ctl.main([]) == 64` — unchanged post-parse paths.
4. `test_help_still_exits_zero(monkeypatch, capsys)`: `with pytest.raises(SystemExit) as
   ei: ctl.main(["--help"])`; `ei.value.code == 0`; help text on stdout (contains
   `"Exits 0 on success"`); stderr has NO "usage error" line.
5. `test_daemon_not_running_still_exit_2(monkeypatch, tmp_path, capsys)`: existing
   `test_main_exit2_when_socket_absent` / `_when_xdg_runtime_dir_unset` already pin 2 —
   keep them; add one explicit assertion that a VALID command with the socket absent
   still returns 2 after the change (`ctl.main(["status"]) == 2` under delenv).
6. `test_parse_argv_helper_contract`: direct unit test of the helper —
   `parse_argv(p, ["status"])` → Namespace(cmd="status"); `parse_argv(p, ["status",
   "--bogus"])` is None; `parse_argv(p, ["--help"])` raises SystemExit(0); a parser whose
   `parse_args` raises `SystemExit(3)` re-raises (non-2 non-0 propagates). Exported name
   `ctl.parse_argv` (for P1.M4.T2.S1's vocab sub-parser).

## 6. Docs (Mode A)
- `_build_parser` docstring (:611-614): "choices validation is intentionally NOT done
  here — main() validates … so usage errors map to exit 64" → add: "argparse's own
  SystemExit(2) (unknown option / extra positional) is caught by parse_argv() and mapped
  to 64 too; --help's SystemExit(0) propagates."
- `main` docstring (:782-786): "NEVER raises on the usage path" is now actually true for
  argparse-level errors — add "(including argparse's own: unknown flags and extra
  positionals, via parse_argv)".
- `--help` description (:622-625) already says "64 on a usage error" — now truthful; no
  change needed (the existing help-content tests :478-545 keep it pinned).

## 7. Scope boundary
- Parallel P1.M2.T1.S1 (BUG-004) edits `daemon.py` (cancel) + `streaming.py` comment +
  README — NOT ctl.py. Disjoint.
- P1.M4.T2.S1 (vocab) will REUSE `parse_argv` — export it (module-level, no underscore).
- No new command, no change to `_COMMANDS`, aliases, `format_result`, `send_command`,
  or any post-parse logic. No README edit needed (the documented contract — 64 for usage,
  2 for daemon-down — is what this restores; P1.M5.T1.S1 owns README sync).

## 8. Tooling
`timeout 120 .venv/bin/python -m pytest tests/test_voicectl.py -q` (bash tool ≥180 s);
field check: `XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl status --bogus;
echo $?` → 64. Full paths (zsh aliases).

# Research — drop the duplicate usage block in `parse_argv` (BUG-004, P1.M2.T3.S1)

Verified at HEAD `98ed8df`. `voice_typing/ctl.py:741-759`:

```python
def parse_argv(parser: argparse.ArgumentParser, argv: list[str] | None ...
    """... Catch it: code 2 → print the usage + a fixed line and return None (the caller
    returns _EX_USAGE). Any other code propagates unchanged — --help's SystemExit(0) must keep
    exiting 0. The vocab sub-parser (P1.M4.T2.S1) reuses this for its own argparse errors."""
    try:
        return parser.parse_args(argv)
    except SystemExit as e:
        if e.code == 2:
            print(parser.format_usage(), end="", file=sys.stderr)          # ← REMOVE (redundant)
            print("voicectl: usage error (exit 64; exit 2 is reserved for daemon-not-running)",
                  file=sys.stderr)                                          # ← KEEP
            return None                                                      # ← KEEP
        raise                                                                # ← KEEP (SystemExit(0) from --help)
```
argparse's `error()` already wrote `usage: …` + `voicectl: error: …` to stderr before raising.

- **Shared**: top-level parser AND the vocab sub-parser (`_run_vocab`) both go through
  `parse_argv` — one fix covers `--bogus`, `start extra1 extra2`, `vocab`, `vocab add --instead-of X`.
- **Pinned tests** (`tests/test_voicectl.py`, section "BUG-009 (P1.M2.T2.S1)"): @1144
  `test_argparse_unknown_option_is_usage_error_64` (`ctl.main(["status","--bogus"]) == 64`),
  @1156 `test_argparse_third_positional_is_usage_error_64`, @1169
  `test_manual_usage_errors_still_64`, @1207 — each asserts `"usage error (exit 64"` and
  `"reserved for daemon-not-running"` in `err.err`, `err.out == ""`. Mocking pattern:
  `monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)` so a mis-route would surface as exit 2.
  All keep passing after the fix (the fixed line is untouched).
- **Robust "once" assertion**: argparse's usage block starts with the line `usage: …`; the kept
  fixed line starts with `voicectl: usage error` — so count line-starts, not substrings:
  `sum(ln.startswith("usage:") for ln in err.err.splitlines()) == 1`. Also assert the
  `voicectl: error:` line precedes the exit-64 line and the exit-64 line is LAST.
- **`--help`**: `parse_args` raises `SystemExit(0)`; must still propagate (exit 0). Pin with
  `pytest.raises(SystemExit) as ei; ei.value.code == 0` on `ctl.main(["--help"])` if no test does.
- **Parallel P1.M2.T2.S1** (chooser hints): adds `_CHOOSER` right after `_COMMANDS` (~:111-125)
  + 4 appended tests in the same test file. Disjoint code region (parse_argv @741); both tasks
  APPEND tests → anchor on the end of the BUG-009 section, expect line drift.

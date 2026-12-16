# Research — P1.M4.T2.S1: `voicectl vocab add|list|remove|use` (daemon-less CLI group)

## 1. Consumed contracts (verified at research time)

### `voice_typing/vocabulary.py` — LANDED (P1.M4.T1.S1; `correct()` lands via T1.S2 in parallel — NOT consumed here)
- `VocabularyError(code, message)`; `str(e) == f"{code}: {message}"`. `_CODES = ("invalid_term",
  "same_as_term", "conflict", "unknown_profile", "broken_store", "io_error")` (vocabulary.py:63-64).
  Messages never carry raw file bytes/JSON (privacy rule) → safe to print `str(e)` verbatim.
- `ChangeResult(changed: bool, profile: str, term: str)` frozen dataclass.
- `default_store() -> VocabularyStore` (= `VocabularyStore(store_path())`; `store_path` honors
  `XDG_CONFIG_HOME` — the test seam is `monkeypatch.setenv("XDG_CONFIG_HOME", tmp_path)`).
- `VocabularyStore`:
  - `add(term, instead_of=None, profile="default") -> ChangeResult` — idempotent; auto-creates the
    profile; bare add on an entry with corrections = no-op (`changed=False`).
  - `remove(term, instead_of=None, profile="default") -> ChangeResult` — drops a correction pair or
    the whole term; **removing the LAST correction keeps the term as a bare hint**; unknown → `changed=False`.
  - `use(name) -> ChangeResult` — `"default"`/`"off"` always valid; unknown → `VocabularyError("unknown_profile", ...)`
    raised under the write lock AFTER `_read_strict()` (so `broken_store` surfaces first, file untouched).
  - `listing(profile=None) -> list[tuple[str, list[str], bool]]` — `(term, heards, inherited)` rows.
  - `selection() -> str`; `effective(choice=None) -> EffectiveVocabulary` (daemon-side; not used by the CLI).
- Store writes: `_atomic_write` (mkstemp + os.replace, mirrors feedback.py) under an flock —
  "broken store → 1 and the file untouched" holds by construction (no write path before `_read_strict`).

### `voice_typing/ctl.py` — the file being MODIFIED (landed anchors, re-verify live)
- `_COMMANDS` :107-120 tuple (toggle…recover); `_ALIASES` :134; `_EX_USAGE = 64` :151.
- `parse_argv(parser, argv) -> Namespace | None` :687 — argparse's `SystemExit(2)` → prints usage +
  fixed line, returns `None` (caller returns 64); `--help`'s `SystemExit(0)` propagates (exits 0).
  **Docstring already names this task**: "The vocab sub-parser (P1.M4.T2.S1) reuses this for its own
  argparse errors." → the sub-parser MUST go through `parse_argv`, never bare `parse_args`.
- `_build_parser()` :611 — `epilog=` :629 (a multi-line string; the `subcommands:` line lists the group).
- `main()` :803 — order: `parse_argv` → alias remap (`_ALIASES.get`) → `cmd not in _COMMANDS` →
  64 (:846-857) → per-command validate-BEFORE-I/O checks (:858-883) → `_default_control_socket_path()`
  :908 → send. **The vocab intercept MUST sit in the validate block, before :908** — with
  `XDG_RUNTIME_DIR` unset `_default_control_socket_path()` raises, which is the proof the path is daemon-less.

### Structural templates (same file)
- `session`/`recover`: flags validated before any I/O (exit 64); logical failures exit 1 with a
  fixed-words stderr line; stdout carries only the payload. Error strings are fixed words (no raw bytes).

### Fences (T1.S2's PRP, in parallel): it edits `vocabulary.py` (`correct()`) + its tests and lists
`ctl.py` as fenced → zero overlap with this task. T2.S2 (`--vocab` on arm commands) is a LATER task.

## 2. Design decisions
- **Sub-parser**: a private `_build_vocab_parser()` with `add_subparsers(dest="verb", required=True)`;
  parsed via `parse_argv(sub, args.rest)` where the TOP-LEVEL parser accepts `vocab` with
  `argparse.REMAINDER` (`nargs=argparse.REMAINDER`) so unknown flags inside the group hit the
  sub-parser's argparse → 64 via `parse_argv`. `vocab --help` → argparse exits 0 with the workflow epilog
  (the §4.11 shell block: add a term; add a correction; list; use a profile; `use off`).
- **Placement**: `if cmd == "vocab": return _run_vocab(args.rest)` placed FIRST in the validate block.
- **Exit mapping**: `parse_argv` None → 64; `VocabularyError` → `print(f"voicectl: vocab: {e}", file=sys.stderr)` → 1;
  `OSError` → 1 (`io_error` wording); success → 0. NEVER 2 (no socket).
- **Output text** (pinned so T2.S2/docs/M5 can rely on it):
  - add/remove: `changed: <term> [-> <heard>] in profile <p>; applies on the next start` /
    `unchanged: <term> in profile <p>`.
  - list: header `selected profile: <sel>` then `  <term>  -> <h1>, <h2>` own rows, `* <term> ... (inherited)` for
    inherited rows; empty → `no entries` (profile filter shows only that profile's view via `listing(profile)`).
  - use: `using profile <name>; applies on the next start` (or `unchanged`).
- **--help epilog**: add `vocab add|list|remove|use` to the `subcommands:` line + one workflow line.

## 3. Test strategy — `tests/test_voicectl_vocab.py` (in-process `ctl.main([...])`)
Fixtures: `monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))`; **`monkeypatch.setattr(ctl,
"_default_control_socket_path", _boom)` raising AssertionError** (proves no socket path); `monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)`.
Cases: T11a workflow (add hyprland → add --instead-of Hyperland → list shows `hyprland -> Hyperland` →
use linux unknown → 64? NO → unknown profile on `use` is a STORE error = 1 (contract: unknown_profile → 1);
the contract's "unknown profile -> 64" refers to the T11a `add --profile`? Clarified in PRP §Gotcha: `add --profile nonexistent`
AUTO-CREATES (store semantics) so it exits 0; the "64" case is a USAGE error (missing verb / bad flag).
Cases enumerated: add bare; add --instead-of; remove correction (hint kept, changed); remove correction again
(unchanged); remove term (changed) then again (unchanged); list default; list --profile; use linux / default / off
(changed then unchanged); missing verb → 64; unknown flag → 64; `use` unknown profile → 1 + file untouched;
broken store (garbage file) → 1 + bytes unchanged; no socket ever (the `_boom` patch never fires);
`vocab --help` → SystemExit(0) via argparse; top-level `--help` mentions vocab.

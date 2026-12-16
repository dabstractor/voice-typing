# Research: vocabulary.py store (P1.M4.T1.S1)

Verified at HEAD (round 003 bugfix plan 009): `voice_typing/vocabulary.py` and
`tests/test_vocabulary_store.py` do NOT exist. No `fcntl`/`flock` use anywhere in `voice_typing/`.
Existing "vocab" hits are unrelated (static end-reason tables, log-level vocabulary).

## Anchors (re-grep symbols, numbers drift)
- XDG fallback: `voice_typing/config.py` `_xdg_config_path()` ~:735 —
  `os.environ.get("XDG_CONFIG_HOME","").strip()`; empty → `os.path.expanduser("~/.config")`.
- Atomic write: `voice_typing/feedback.py` `Feedback._write()` ~:336-352 — `os.makedirs(dir,
  exist_ok=True, mode=0o700)`, `tempfile.mkstemp(dir=directory, prefix=..., suffix=".tmp")`,
  `os.fdopen` + json.dump, `os.replace(tmp, path)`, unlink temp on BaseException. mkstemp gives 0o600.
- Error style: `ShowResult(str, Enum)` / `AcquireResult(frozen dataclass)` in `bulk_delivery.py`;
  dataclasses + `from __future__ import annotations` house style.

## Design pins (beyond the item contract)
- `VocabularyError(Exception)` with `.code` (str) and `.message`; `str(e) == f"{code}: {message}"`.
  Codes: `invalid_term`, `same_as_term`, `conflict`, `unknown_profile`, `broken_store`,
  `io_error`. Messages carry field names / profile name / heard spelling as typed by the user
  (that is user input, not file content) but NEVER raw file bytes/JSON excerpts.
- `broken_store`: JSON decode error, top-level not an object, `version != 1`, `profiles` not an
  object, a profile value not an object, a term value not a list of strings, `selected` not a str.
  The file is left byte-identical (load never writes).
- Lock: sidecar `<path>.lock` file (created 0o600 if absent), `fcntl.flock(fd, LOCK_EX)` for every
  mutating op (open the STORE inside the lock, re-read, modify, atomic replace, release) and
  `LOCK_SH` for read ops. The lock file is never deleted (avoids the unlink race).
- Concurrency proof: `multiprocessing.get_context("spawn")` with a module-level worker `_add_n(path,
  base, n)` that adds `n` distinct terms; two processes × 25 terms → 50 entries after. Use spawn so
  the test is robust under pytest's process model; skip if spawn is unavailable.
- Conflict rule: within one EFFECTIVE list a heard spelling maps to exactly one term (casefold
  compare). `add(term, instead_of=h)` where `h` is already mapped to another term (default or the
  same profile, after merge) → `conflict`. Same heard mapped to the SAME term → idempotent no-op.
  Also `add` on a profile whose term conflicts with a default rule: the profile OVERRIDES (per PRD),
  so that is allowed; but the profile cannot map the same heard to two of its own terms.
- Precedence in `effective(choice)`: `choice=None` → saved `selected` (a dangling saved name resolves to
  the `default` list; `selection()` still reports it; the CLI `use` can repair). The literal `"default"`
  → the DEFAULT LIST explicitly (`profile == "default"`) regardless of the saved selection (PRD §4.11;
  an explicit choice beats the saved one). `"off"` → empty (profile="off"). Named → default entries +
  profile entries; the profile's rule wins for the same heard spelling. Any other string → `unknown_profile`.
- `EffectiveVocabulary` frozen dataclass: `profile: str` ("default"|name|"off"), `hints: list[str]`
  (own terms first, then inherited, deterministic order = insertion order), `own: int`,
  `inherited: int`, `rules: list[Rule]`. Rule emission: a term yields the self-rule (heard = term,
  case-insensitive) ONLY when it has ≥1 correction (PRD: 'A term WITH a correction also normalizes
case variants'); a BARE term yields NO rule — hint only (so `correct()` never rewrites casing with
  no correction configured). Terms with corrections yield one rule per heard. `compile_rules`
  re-validates conflicts on the merged list (defense in depth) → `conflict`.
- `listing(profile=None)` returns ordered `list[tuple[term, list[heard], bool_inherited]]` — for a
  named profile, default-list terms are marked inherited; overridden heard rules are NOT listed as
  inherited (only the profile's).
- `ChangeResult(frozen)`: `changed: bool, profile: str, term: str`. `add` idempotent when the exact
  (term, heard) pair exists → changed False. `remove` unknown pair → changed False (not an error).
- Input validation: term/heard must be `str`, single-line, non-empty after strip; internal
  whitespace runs collapsed; heard.casefold() != term.casefold() → else `same_as_term`.
- `use(name)`: "default"/"off" always valid; other names must exist → `unknown_profile`. Persists
  `selected`.
- No file is created on read of a missing store: read ops check `path.exists()` FIRST and skip the
  sidecar lock entirely when the file is absent (no O_CREAT → no stray `.lock`), returning the empty
  default schema in memory; LOCK_SH only when the store exists. The first mutation creates dir + file.
  `selection()` on a missing store → "default".

## Consumers (do NOT build here): S2 `correct()`; T2.S1 `voicectl vocab`; T2.S2 `--vocab`;
T3.S1/S2 daemon; T4 corrections; T5 adapters; T6 replay. No README edit (P1.M5.T1.S1).

## Tooling
`.venv/bin/python -m pytest tests/test_vocabulary_store.py -q` under `timeout 120` (bash 180).
stdlib only (json, os, fcntl, tempfile, pathlib, dataclasses, typing, contextlib).

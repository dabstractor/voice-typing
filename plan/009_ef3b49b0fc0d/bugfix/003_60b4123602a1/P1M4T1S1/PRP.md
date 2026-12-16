# PRP — P1.M4.T1.S1: `vocabulary.py` store — schema, XDG path, atomic locked writes, profile precedence

## Goal

**Feature Goal**: Implement the PRD §4.11 personal-vocabulary **store** as a new stdlib-only module
`voice_typing/vocabulary.py`: the on-disk schema, the XDG path rule, atomic + `flock`-serialized
writes, profile precedence, and the `EffectiveVocabulary` hand-off that P1.M4.T1.S2 (`correct()`)
and T2/T3 consume. Nothing vocabulary-related exists at HEAD (BUG-005); this task builds the data
layer ONLY — no CLI, no daemon, no adapters, no README.

**Deliverable** (2 new files):
1. `voice_typing/vocabulary.py` — `VocabularyError`, `Rule`, `ChangeResult`, `EffectiveVocabulary`,
   `store_path()`, `default_store()`, `compile_rules()`, `VocabularyStore` (`load/add/remove/use/
   listing/selection/effective`), locked atomic writer.
2. `tests/test_vocabulary_store.py` — T11a (store part): persistence, idempotent add, remove
   variants, precedence, unknown profile, broken store untouched, two-process concurrency, bad input.

**Success Definition**:
- (a) `timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_store.py -q` → all pass (bash timeout 180).
- (b) Scoped status check: `git status --porcelain -- voice_typing tests` shows exactly
  `?? voice_typing/vocabulary.py` and `?? tests/test_vocabulary_store.py` (baseline HEAD 940bcfe is clean
  there); if a ` M tests/test_cuda_check.py` is present it belongs to P1.M3.T1.S1 — do not touch or revert it;
  `git diff --quiet -- voice_typing/config.py voice_typing/ctl.py voice_typing/daemon.py voice_typing/feedback.py
  README.md config.toml pyproject.toml` exits 0. No new deps — stdlib `fcntl` only.
- (c) Every acceptance behavior below has a test that FAILS when wrong (see §What).

## Why
- PRD §4.11 / acceptance #15 is wholly unimplemented (BUG-005, Major). Six downstream tasks
  (S2, T2.S1/S2, T3.S1/S2, T4, T5) all consume this store's contracts; nothing else can start.
- "A broken store is never silently overwritten" and "safe concurrent updates" are hard PRD rules →
  sidecar `flock` + `broken_store` code with the file untouched.
- The path rule mirrors `config.py` and the atomic write mirrors `feedback.py` (both proven in prod).

## What

```python
# voice_typing/vocabulary.py (stdlib only; mirrors house style: __future__ annotations, frozen dataclasses)
SCHEMA_VERSION = 1
class VocabularyError(Exception):  # .code, .message; str(e) == f"{code}: {message}"; never raw file content
    # codes: invalid_term | same_as_term | conflict | unknown_profile | broken_store | io_error
@dataclass(frozen=True) class Rule: term: str; heard: str
@dataclass(frozen=True) class ChangeResult: changed: bool; profile: str; term: str
@dataclass(frozen=True) class EffectiveVocabulary:
    profile: str; hints: list[str]; own: int; inherited: int; rules: list[Rule]
def store_path(xdg_config_home: str | None = None, home: str | None = None) -> Path
    # explicit args > $XDG_CONFIG_HOME (unset/EMPTY/whitespace → ~/.config) ; → <dir>/voice-typing/vocabulary.json
def default_store() -> VocabularyStore
def compile_rules(entries: dict[str, list[str]]) -> list[Rule]  # merged dict; conflict → VocabularyError("conflict")
class VocabularyStore:
    def __init__(self, path: Path)
    def load(self) -> None              # missing file → empty default schema in memory, creates nothing
    def add(self, term, instead_of=None, profile="default") -> ChangeResult
    def remove(self, term, instead_of=None, profile="default") -> ChangeResult
    def use(self, name: str) -> ChangeResult  # "default"/"off" always valid; else must exist
    def selection(self) -> str
    def listing(self, profile: str | None = None) -> list[tuple[str, list[str], bool]]  # (term, heards, inherited)
    def effective(self, choice: str | None = None) -> EffectiveVocabulary
```

**File schema** (ordered dicts; written with `json.dump(..., ensure_ascii=False, indent=2)` + `\n`):
`{"version":1,"selected":"default","profiles":{"default":{"<term>":["<heard>",...]}, ...}}`

**Rules (each pinned by a test):**
- Path: `XDG_CONFIG_HOME` unset/empty/blank → `~/.config/voice-typing/vocabulary.json`; set → that dir.
- Validation: term/heard must be str, non-empty after strip, single-line; internal whitespace collapsed;
  `heard.casefold() == term.casefold()` → `same_as_term`; malformed → `invalid_term`.
- `add`: idempotent for an existing (term, heard) pair → `changed=False`; `instead_of=None` adds a bare
  term = HINT ONLY, it yields NO rule. Auto-creates a named profile on first `add`. EDGE (PRD: `add` is
  'safe to repeat' and 'extends the same entry'): `add(term)` on a term that ALREADY has corrections is a
  NO-OP returning `ChangeResult(changed=False, ...)` and leaves the correction list byte-identical — use
  `setdefault(term, [])`, NEVER `profiles[p][term] = []` (assignment would silently wipe saved corrections).
- Conflict: within ONE effective list a heard spelling maps to exactly one term (casefold). Mapping a
  heard already owned by another term in the same profile → `conflict`. A profile MAY override a
  default-list rule for the same heard (PRD: named profile overrides) — allowed, no error.
- `remove`: with `instead_of` drops that pair only; without drops term+all corrections; unknown → `changed=False`.
  EDGE (PRD: 'Remove only the correction; keep the hint'): `remove(term, instead_of=<LAST correction>)` keeps
  the term as a bare hint — the file holds `{"<term>": []}`, `effective().hints` still contains it, its
  `rules` are empty — and returns `changed=True`. The term is deleted ONLY by `remove(term)` without
  `instead_of`.
- Precedence (`effective(choice)`): `choice=None` → the SAVED selection (dangling saved name resolves
  to the default list — documented); the literal `"default"` → the DEFAULT LIST explicitly
  (`profile == "default"`) regardless of the saved selection (PRD §4.11 'use default returns to the
  default list'; architecture contract 6: an explicit choice beats the saved one); `"off"` → empty
  (profile "off"); named → default entries + profile entries with the profile rule winning per heard;
  any other string → `unknown_profile`. `hints` = own terms first then inherited, insertion order;
  `own`/`inherited` are counts.
- `compile_rules`: a term yields the self-rule (heard = term, case-insensitive) ONLY when it has ≥1
  `instead_of` correction (PRD §4.11: 'A term WITH a correction also normalizes case variants'); a
  bare term yields NO rule (hint only — `correct()` must never rewrite 'Hyprland'→'hyprland' with no
  correction configured). Corrections add one rule each; sorted longest-heard-first; merged-list
  conflict → `conflict`.
- Broken store: bad JSON, non-object root, `version != 1`, wrong shapes → `broken_store`; the file
  is byte-identical afterwards; mutations on a broken store are REFUSED (`broken_store`), never overwrite.
- Writes: `mkdir 0o700` (parents ok), sidecar `<file>.lock` (0o600, never deleted), `fcntl.flock`
  LOCK_EX for mutations (open/re-read/modify/replace inside the lock), LOCK_SH for reads; mkstemp in
  the target dir + `os.replace` (0o600, inherits mkstemp); temp unlinked on failure.
- Reads WITHOUT side effects: every read op (`load/selection/listing/effective`) checks `path.exists()`
  FIRST and, when the store file is missing, returns the empty default schema WITHOUT opening the
  sidecar lock (no `O_CREAT` on the lock) — so a machine whose `~/.config/voice-typing/` exists but
  has no `vocabulary.json` never gets a stray `vocabulary.json.lock`. LOCK_SH is taken only when the
  store file exists.

### Success Criteria
- [ ] Persistence round-trip (add → new store instance → `listing` shows it; file parses; mode 0o600; dir 0o700).
- [ ] Idempotent add; auto-created named profile. EDGE: `add(term)` on an entry that already has
      corrections → `changed=False` and the correction list is byte-identical (never wiped).
- [ ] Remove both variants; unknown pair → changed False. EDGE: `remove(term, instead_of=<last>)` leaves
      `{"<term>": []}` in the file, `effective().hints` still contains the term, its `rules` are empty,
      `changed=True`; `remove(term)` alone deletes the term.
- [ ] Precedence: `choice=None` → saved; named adds+overrides; off → empty; explicit unknown →
      `unknown_profile`; AND the explicit-wins rule: save `use('linux')` then `effective('default').profile
      == 'default'`; save `use('off')` then `effective('default').profile == 'default'` and
      `effective(None).profile == 'off'`.
- [ ] `conflict` for duplicate heard in one profile; override across default→profile allowed.
- [ ] Rule emission: a bare term → `effective().rules == []`; a term with one correction → exactly the
      self-rule + that correction rule (2 rules).
- [ ] Broken store: `broken_store`, file untouched (byte compare), `add` refused.
- [ ] Concurrency: two spawned processes × 25 adds → 50 terms, no loss.
- [ ] Bad input (empty, multi-line, non-str, heard==term) → fixed codes.
- [ ] `effective("off")` rules empty; hints order own-then-inherited; counts correct.

## All Needed Context

### Context Completeness Check
_Pass._ The architecture note fixes every contract (schema, precedence, lock semantics, error codes);
the two in-repo anchors (XDG fallback, atomic write) are cited by symbol; the consumer fences and the
verified test command are explicit.

### Documentation & References
```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/personal_vocabulary.md
  why: "PRD §4.11 digest + proposed contract 1 (verbatim API) + resolved defaults."
  section: "Requirement digest; Integration map (Paths/atomicity); Proposed contract 1."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T1S1/research/vocabulary_store.md
  why: "This task's pins: error codes, broken-store shapes, sidecar-lock design, conflict rule, dangling
        selection decision, spawn-based concurrency test, ChangeResult semantics."
- file: voice_typing/config.py
  why: "`_xdg_config_path()` (~:735) — the unset/empty → ~/.config rule to mirror EXACTLY."
- file: voice_typing/feedback.py
  why: "`Feedback._write()` (~:336-352) — mkdir 0o700 + mkstemp(dir=...) + os.replace + temp cleanup."
- docfile: PRD.md
  section: "§4.11 + acceptance #15 + T11a (store rules quoted in the architecture note)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M3T1S1/PRP.md
  why: "Parallel task edits only tests/test_cuda_check.py — disjoint. Its autouse heavy-import blocker is
        file-local and does not affect this pure-stdlib suite."
```

### Current → Desired tree
```bash
voice_typing/vocabulary.py        # CREATE  tests/test_vocabulary_store.py  # CREATE
# NOTHING ELSE (no CLI/daemon/adapter/README/config changes).
```

### Known Gotchas
```python
# CRITICAL #1 — LOCK ORDER: take flock(LOCK_EX) FIRST, then open+re-read the store inside the lock.
#   Reading before the lock loses the concurrent writer's update (the exact bug the test proves absent).
# CRITICAL #2 — NEVER overwrite a broken store: mutations raise broken_store BEFORE any mkstemp/replace.
# CRITICAL #3 — Read ops on a missing path create NO file AND NO LOCK file: check path.exists() first and
#   skip the sidecar entirely (no O_CREAT) when the store is absent (daemon may arm before any `vocab add`).
# CRITICAL #4 — Error messages never embed raw file bytes/JSON excerpts (privacy rule; codes are fixed).
# CRITICAL #5 — casefold() everywhere for compare; store the user's exact casing; ordered dicts (no sort on write).
# CRITICAL #6 — Sidecar lock file is never unlinked (unlink-under-flock race). Lock is advisory; fine for CLI+daemon.
# CRITICAL #7 — Concurrency test uses multiprocessing "spawn" + a MODULE-LEVEL worker fn (picklable); skip if spawn unsupported.
# GOTCHA #8 — `.venv/bin/python -m pytest` under `timeout 120` (AGENTS.md Rule 1); no GPU/daemon/mic needed.
```

## Implementation Blueprint

### Tasks
```yaml
Task 1: PREFLIGHT — test ! -e voice_typing/vocabulary.py tests/test_vocabulary_store.py; grep -n '_xdg_config_path' voice_typing/config.py; grep -n 'def _write' voice_typing/feedback.py
Task 2: WRITE tests/test_vocabulary_store.py FIRST (TDD RED) per Success Criteria; use tmp_path for xdg/home; concurrency via spawn.
Task 3: CREATE voice_typing/vocabulary.py (GREEN). Module docstring documents the schema + precedence + lock design.
Task 4: VALIDATE (below); git status == the two files.
```

### Patterns
```python
# Mutating op: lock → re-read → validate → modify → atomic replace → release.
with self._lockedexclusive() as:  # contextmanager: open <path>.lock (0o600), flock(LOCK_EX)
    data = self._read_strict()          # broken_store raised here, before any write
    ... validate/modify ...
    self._atomic_write(data)
# Atomic write mirrors feedback.py: makedirs(dir, 0o700); mkstemp(dir=dir); os.fdopen/json.dump; os.replace; unlink on BaseException.
# Self rule: Rule(term=t, heard=t) plus Rule(term=t, heard=h) for each correction h; sort key (-len(heard), heard).
```

## Validation Loop
```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python -m py_compile voice_typing/vocabulary.py tests/test_vocabulary_store.py && echo L1 OK
timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_store.py -q          # the required gate (bash 180)
# L3 smoke (no daemon): default store round-trip + precedence
timeout 60 env XDG_CONFIG_HOME=/tmp/vt_vocab_smoke .venv/bin/python -c "
from voice_typing.vocabulary import default_store
s=default_store(); s.add('hyprland'); s.add('wlroots','roters',profile='linux'); s.use('linux')
e=s.effective(); assert e.profile=='linux' and 'hyprland' in e.hints and 'wlroots' in e.hints
assert s.effective('default').profile == 'default'; s.use('off'); assert s.effective('default').profile == 'default'
assert [r for r in e.rules if r.term=='hyprland'] == []; print('L3 OK')"
rm -rf /tmp/vt_vocab_smoke
# Scoped status: baseline HEAD 940bcfe is clean under voice_typing/ and tests/. If a
# ' M tests/test_cuda_check.py' shows up it belongs to P1.M3.T1.S1 — leave it alone.
git status --porcelain -- voice_typing tests   # expect exactly the two ?? new files
git diff --quiet -- voice_typing/config.py voice_typing/ctl.py voice_typing/daemon.py voice_typing/feedback.py README.md config.toml pyproject.toml && echo 'scope OK'
```

## Final Validation Checklist
- [ ] Gate green; L1/L3 OK; scoped status shows exactly the two new files (any ` M tests/test_cuda_check.py`
      is P1.M3.T1.S1's — untouched); `git diff --quiet` on the fenced files exits 0; no new deps.
- [ ] All Success Criteria have a failing-when-wrong test (esp. broken-store byte-identical, two-process no-loss, lock-before-read).
- [ ] Module docstring documents schema, precedence, lock, error codes. No README/CLI/daemon edits.

## Anti-Patterns
- ❌ Reading the store before acquiring the lock. ❌ Overwriting/normalizing a broken store.
- ❌ Raising on a dangling saved selection (resolve to default; explicit unknown only).
- ❌ Raw JSON in error messages. ❌ Editing consumers (CLI/daemon/adapters) or README here.
- ❌ Bare `python`/untimed commands (AGENTS.md).

---
**Confidence: 9/10.** Pure-stdlib greenfield module with a verbatim architecture contract, two proven
in-repo patterns to mirror, and pins for every ambiguity (codes, conflict scope, dangling selection,
lock order, spawn-based concurrency proof). −1: the flock/multiprocessing test is the one piece with
platform nuance; it is specified concretely and skippable only if spawn is unavailable.

# PRP — P1.M4.T3.S2: Daemon resolves the vocabulary profile at EVERY arm, snapshots hints, publishes vocabulary status fields

## Goal

**Feature Goal**: Make the daemon **apply a personal vocabulary at arm time** (PRD §4.11 / BUG-005;
architecture `personal_vocabulary.md` contract 4). At **every** arm in `_start_fenced` — native,
`start-context`, plain and the re-probe re-arms — resolve `choice = explicit "vocab" kwarg (socket
`--vocab`) > adapter "vocabulary_profile" > store.selection()`; `store.effective(choice)`; pass the
profile's bounded hints to the primer as `hotwords=` (S1's confirmed seam) and read back the three
count-only fields; keep a per-session `self._vocab` object (profile, state, counts, **rules** — the
hand-off for the P1.M4.T4 corrections) reset in `_arm`; publish two ADDITIVE `status_snapshot()` keys
(`vocabulary_profile`, `vocabulary_hints`) rendered by `voicectl status` and `status.sh` as **counts
and codes only — never entries**. Failure discipline: a **broken/unreadable store never blocks an
arm** (vocabulary off + ONE actionable warning, code only); an **unknown explicit profile refuses
the arm** with fixed words BEFORE any state change; `"off"` skips the store read entirely.

**Deliverable** (2 MODIFY source + 1 MODIFY/MAYBE script + 1 NEW test):
1. `voice_typing/daemon.py` — EVOLVE the arm seam: keyword-only `vocab`/`vocabulary_profile`
   plumbing on `start`/`toggle`/`start_context`/`_start_probed`/`_start_fenced`; a private
   `_VocabSession` dataclass + `self._vocab`; the resolution block (before load, outside the lock,
   never raises); the primer condition + `hotwords=`; count capture; `_arm` reset; 2 status keys.
2. `voice_typing/ctl.py` — RENDER the two keys in the `status` output (one line, counts only).
3. `voice_typing/status.sh` — ONLY IF it enumerates status fields in usage/help text (research:
   it does not — verify with the Task 0 grep; otherwise NO change).
4. `tests/conftest.py` — ADD the autouse `_hermetic_vocabulary_store` fixture (redirects
   `voice_typing.vocabulary.store_path` to `tmp_path`): required so the REAL-constructor tests
   (117 `_make_daemon` sites + native suites) never resolve the developer's real store.
5. `tests/test_daemon_vocab.py` — CREATE (~14 cases; real constructor + injected tmp store +
   recording fake host; no threads, no GPU).

**Success Definition**:
- (a) `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py tests/test_daemon_vocab.py
  tests/test_status_script.py -q --tb=no` → green (bash timeout 560).
- (b) **Every** arm resolves the profile: `store.use("linux")` on disk (no daemon call) → the NEXT
  arm primes with linux's hints on the SAME host object (no `_load_host` reload) — T11a pinned.
- (c) Precedence pinned: explicit `vocab="off"` > `vocabulary_profile="work"` > saved `"linux"`;
  `"off"` never touches the store.
- (d) Broken store (malformed JSON / wrong version / `OSError`) → arm proceeds (`ArmOutcome`
  armed), `self._vocab.state == "unavailable"`, exactly ONE warning whose text carries the CODE
  and no entries. Unknown explicit → the arm is REFUSED with a fixed-words reason; no load, no
  prime, `_vocab` not armed-active.
- (e) The primer receives `hotwords=<list>` (keyword) on warm unseeded arms too; the daemon reads
  `hotwords_state/hotwords_applied/hotwords_omitted` into `_vocab`. A host with no `prime_prompt`
  → state `unavailable`, arm proceeds.
- (f) `status_snapshot()["vocabulary_profile"]` = active choice while armed, saved selection while
  idle; `["vocabulary_hints"] == {"state": "ok|unavailable|off|none", "applied": int,
  "omitted": int}` (+ `"reason"` code when unavailable). `voicectl status` prints one
  `vocabulary:` line with counts only — pinned via `ctl.format_result('status', snap)` in
  `tests/test_daemon_vocab.py` (positive + negative case); `status.sh` unchanged in behaviour.
- (i) **Hermetic + backward compatible**: the existing strict fakes — `tests/test_daemon.py:6041`
  `def prime_prompt(self, text, *, timeout=5.0)` (33 uses) AND the native-path
  `tests/test_native_socket.py:80` / `tests/native_editor_harness.py:175`
  `def prime_prompt(self, seed, timeout=1.0)` — have NO `**kwargs`/`hotwords`; the daemon passes
  `hotwords=` ONLY when it actually has hints (never `hotwords=None`). Hermeticity is enforced by an
  **autouse fixture in `tests/conftest.py`** redirecting `voice_typing.vocabulary.store_path` to a
  per-test tmp path — this covers the REAL constructor path (`_make_daemon`, 117 call sites →
  `__init__` → `self._store = default_store()`), `_resolve_vocab`, `_vocab_rejection` and the idle
  `status_snapshot()` for EVERY suite, with no test-body changes. Without it the developer's REAL
  `~/.config/voice-typing/vocabulary.json` (once it has hints) makes strict-fake arms raise
  `TypeError` → swallowed → `'seed-unconfirmed'` → the existing suite goes RED (machine-dependent
  gate). Pinned by a REAL-constructor test (Task 1 HERMETIC-2).
- (g) `self._vocab.rules` is populated from `EffectiveVocabulary.rules` (consumer: P1.M4.T4.S1/S2
  — NOT applied here).
- (h) Fences: NO changes to `vocabulary.py`, `prompt_engine.py`, `recorder_host.py`, config,
  README; NO correction application; NO adapter/wire changes (`vocabulary_profile` is only
  plumbed as a default-None kwarg — the adapters arrive in P1.M4.T5).

## User Persona

**Target User**: End user dictating names/jargon (PRD §4.11); internal consumers:
**P1.M4.T4.S1/S2** read `self._vocab.rules`; **P1.M4.T5.S1/S2** supply `vocabulary_profile`;
**P1.M5.T1.S1** documents the fields.

**Use Case**: The user runs `voicectl vocab add hyprland --profile linux` then
`voicectl vocab use linux` (daemon-less, file only). The next keypress arms: `_start_fenced`
resolves `"linux"`, primes the already-resident recorder with linux's hints (no reload), and
`voicectl status` shows `vocabulary: linux · hints 3 applied, 0 omitted`. With a typo
(`--vocab linx`) the arm is refused with a fixed message naming no entries. With a corrupted
store the arm still works — vocabulary off, one warning in the journal.

**Pain Points Addressed**: `--vocab` already rides the wire and is validated by `_dispatch`, but
`toggle()`/`start()` do not accept the kwarg — every `--vocab` arm would raise `TypeError`. Hints
exist in the store but never reach the decoder; status cannot tell the user whether vocabulary is
active.

## Why

- Closes the daemon half of BUG-005: the store (T1) and CLI (T2) are landed; the primer seam (S1)
  is landing — this task is the glue that makes vocabulary actually affect recognition.
- Additive status keys follow the established `status_snapshot()` convention; the arm seam is
  single-funnelled through `_start_fenced`, so one resolution point covers all arm paths.
- T11a ("edits affect the next arm without reloading a warm model") is a PRD test-plan row.

## What

Per the research note (`research/daemon_vocab_arm_seam.md`) §1 anchors and §3 decisions. Source is
pinned in the Blueprint.

### Success Criteria

- [ ] Gate command green; `tests/test_daemon_vocab.py` covers: arm→profile A; warm re-arm with a
      file-only `use()` → new hints, same host (host `id()` unchanged, `_load_host` call count
      unchanged); precedence ×3; `off` (no store read — patch `effective` and assert not called);
      broken store → armed + unavailable + 1 warning (code only); unknown explicit → refused;
      primer `hotwords=` kwarg on a warm unseeded arm; counts captured; no-primer host →
      unavailable; status armed vs idle; `_vocab.rules` populated; `_arm` resets; **HERMETIC-1**
      (`__new__` daemon, no `_store` attribute → nothing read); **HERMETIC-2** (REAL constructor +
      strict fake + hints planted at the default path → seeded arm still `'seed-applied'`, fake saw
      no hotwords).
- [ ] `voicectl status` renders exactly one vocabulary line with counts only — pinned in
      `tests/test_daemon_vocab.py` against the PURE renderer `voice_typing.ctl.format_result('status',
      snap)` (ctl.py:247): one line `vocabulary: linux · hints 2 applied, 1 omitted`; no hint
      entry string present; keys absent ⇒ NO `vocabulary:` line. (NOT the status-script test —
      `tests/test_status_script.py` only runs status.sh over state.json and never imports ctl.py,
      so it cannot fail on the ctl line.)

## All Needed Context

### Context Completeness Check

_Pass._ Every consumed symbol is landed with a line anchor (store API, `_arm_kwargs`, the primer
call site, all `_start_fenced` callers, `_arm`, `status_snapshot`); the S1 primer contract is
stated verbatim with a preflight gate; the kwarg plumbing, precedence, failure taxonomy, status
schema and test seams are pinned; the verify command is the item's own.

### Documentation & References

```yaml
# MUST READ — this task's design record.
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T3S2/research/daemon_vocab_arm_seam.md
  section: "ALL — §1 landed anchors, §2 the S1 primer contract, §3 pinned decisions, §4 test seams, §5 gate."

# CONTRACT — the primer seam this task calls (assume landed; Task 0 verifies).
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T3S1/PRP.md
  why: "Integration Points: `primer(seed, hotwords=effective.hints, timeout=...) →
        result.hotwords_state/_applied/_omitted`; warm CLEAR + hints returns state CLEAR with
        counts. Fences name THIS task as the owner of arm-time resolution, snapshot and status."
  critical: "Pass `hotwords=` ONLY as a keyword; read counts with getattr(..., default) so an older
             PrimeResult (3 defaulted fields) still works. Never log text."

# MUST READ — the files being evolved.
- file: voice_typing/daemon.py
  why: "_start_fenced :3405-3408 (signature) + :3466-3470 primer block (`primer = getattr(host,
        'prime_prompt', None)`; `if callable(primer) and (want_seed or need_clear)`; the call);
        callers :4401 (native: add vocabulary_profile=None), :4428 (start_context), :4456,
        :4567-4579 (_start_probed); start :4497, toggle :4523; _arm :2378; status_snapshot :4752;
        __init__ seeds near :1469 (`self._seed_active = False`); import :195 already has
        VocabularyError + default_store; _arm_kwargs :5510-5519 (already emits vocab=)."
  gotcha: "Keyword-only params with defaults — duck-typed test daemons (`def toggle(self)`) must
           keep working through `_dispatch`. Resolution must run BEFORE `_load_host` and NEVER
           raise. Do not alter the post-prime seed bookkeeping (keys on want_seed)."
- file: voice_typing/vocabulary.py   # READ-ONLY
  why: "EffectiveVocabulary(profile, hints, own, inherited, rules) :103-115; selection() :335;
        effective(choice) :361; VocabularyError(code, message) :69 (codes unknown_profile,
        broken_store)."
- file: voice_typing/ctl.py
  why: "The status renderer — the PURE `format_result(cmd, response) -> tuple[str, int]` (:247;
        its `status` branch at :272 reads `response.get('mode', ...)`): add ONE vocabulary line,
        counts only, rendered only when the keys are present."
- file: voice_typing/status.sh
  why: "jq status-line helper — Task 0 greps it for an enumerated-fields usage/help text; none
        expected → NO change unless found."
- file: tests/conftest.py     # EVOLVE — one autouse fixture
  why: "`hermetic_cfg` (:22) isolates ONLY duck_mode + feedback.state_file (its existing
        `monkeypatch.setattr(...)` blocks :108/:120 are the pattern to copy). ADD an autouse
        fixture that redirects `voice_typing.vocabulary.store_path` to `tmp_path / 'vocabulary.json'`
        so `default_store()` — constructed by the REAL `__init__` in 117 `_make_daemon` sites — never
        touches the developer's real `~/.config/voice-typing/vocabulary.json`."
  gotcha: "The fixture must be AUTOUSE (no test opts in) and must patch the MODULE ATTRIBUTE
           `voice_typing.vocabulary.store_path` (what `default_store()` calls), not `os.environ` —
           no HOME/XDG env juggling, no test-body edits."
- file: tests/test_daemon.py
  pattern: "`_make_daemon(*, recorder=None, recorder_host=None, host_factory=None, backend=None,
            cfg=None)` (:904) runs the REAL constructor — importable from the new test file; it is
            the base for the green-path fixture (all ~19 `_arm` attributes + `_start_fenced`
            bookkeeping are seeded by `__init__`). Do NOT derive a `__new__` attribute list from the
            :6370 fixture — those tests return at the busy/superseded branch BEFORE `_load_host`,
            the primer or the real `_arm`."

# CONTEXT — PRD + architecture.
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/personal_vocabulary.md
  section: "Contract 4 (daemon arm-time resolution, precedence, broken-store rule, `_vocab` session
            object, status keys) + the integration map (file:line)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/system_context.md
  section: "The arm seam description."
```

### Current Codebase tree (excerpt)

```bash
voice_typing/daemon.py        # EVOLVE: arm seam (vocab resolution + hotwords + _vocab + status keys)
voice_typing/ctl.py           # EVOLVE: one status line (counts only)
voice_typing/status.sh        # UNCHANGED unless it enumerates fields (verify Task 0)
voice_typing/vocabulary.py    # LANDED (T1) — read-only
voice_typing/prompt_engine.py # S1 (in flight) — read-only
voice_typing/recorder_host.py # S1 (in flight) — read-only
tests/conftest.py             # EVOLVE: autouse hermetic vocabulary-store fixture
tests/test_daemon.py          # existing suite — bodies untouched (117 _make_daemon sites)
tests/test_daemon_vocab.py    # CREATE
tests/test_status_script.py   # existing — must stay green
```

### Desired Codebase tree

```bash
voice_typing/daemon.py        # + keyword-only vocab plumbing, _VocabSession, resolution block, status keys
voice_typing/ctl.py           # + vocabulary status line
tests/conftest.py             # + autouse _hermetic_vocabulary_store (store_path -> tmp_path)
tests/test_daemon_vocab.py    # NEW — the arm-time vocabulary matrix
```

### Known Gotchas

```python
# CRITICAL #1 — `toggle(**kw)` / `start(**kw)` ALREADY receive vocab= from _arm_kwargs (:5560).
#   They MUST accept it (keyword-only, default None) or every --vocab arm raises TypeError.
# CRITICAL #2 — RESOLVE BEFORE THE LOAD, OUTSIDE THE LOCK, NEVER RAISE. A broken store is the
#   USER's problem, not a reason to refuse dictation: off + ONE warning (CODE only) + arm proceeds.
# CRITICAL #3 — UNKNOWN EXPLICIT REFUSES THE ARM (fixed words, no entries, no load, no prime).
#   The socket layer already rejects unknown names for start/toggle; the daemon-level check is the
#   defence for start-context/native paths and for the adapter profile.
# CRITICAL #4 — "off" NEVER READS THE STORE (no warning on a broken store when the user chose off).
# CRITICAL #5 — WARM UNSEEDED ARMS SKIP THE PRIMER TODAY (want_seed=False, need_clear=False). The
#   condition MUST become `(want_seed or need_clear or bool(hints))` or hints are silently dropped
#   on the most common arm. Do NOT touch the seed bookkeeping.
# CRITICAL #5b — NEVER PASS `hotwords=None` TO THE PRIMER, AND NEVER PASS hotwords TO A HOST THAT
#   PREDATES IT. THREE strict fakes exist (no **kwargs): tests/test_daemon.py:6041
#   `def prime_prompt(self, text, *, timeout=5.0)` (33 uses) and the native-path
#   tests/test_native_socket.py:80 / tests/native_editor_harness.py:175 `def prime_prompt(self, seed,
#   timeout=1.0)`. An unconditional `primer(..., hotwords=None)` — or real hints reaching a strict
#   fake — raises TypeError inside the existing `except Exception` → result None → state
#   'unconfirmed' → seeded/clear arms return 'seed-unconfirmed'/'prompt-unconfirmed' → the EXISTING
#   suite goes RED. Build the kwargs CONDITIONALLY:
#       kw = dict(timeout=budget)
#       if want_hints and eff.hints: kw["hotwords"] = eff.hints
#       result = primer(seed if want_seed else None, **kw)
#   `hotwords=` is sent ONLY when a non-empty hint list exists. Guard the count read-back with
#   `"hotwords" in kw`. (Keeping the suite green ALSO needs #5c: strict fakes must never SEE real
#   hints — which requires that no existing test ever resolves a real store.)
# CRITICAL #5c — HERMETICITY MUST HOLD FOR THE REAL CONSTRUCTOR, NOT JUST `__new__` FIXTURES.
#   117 call sites of `_make_daemon` (tests/test_daemon.py:904) run the REAL `__init__` →
#   `self._store = default_store()` → `voice_typing.vocabulary.store_path()` → the developer's REAL
#   `$XDG_CONFIG_HOME`/`~/.config/voice-typing/vocabulary.json`. conftest's `hermetic_cfg` isolates
#   ONLY duck_mode + feedback.state_file — NOT the store. The gate is green today only because that
#   file does not exist yet; once the user's store has hints, every real-init warm arm primes with
#   hotwords against a strict fake → red. FIX (part of this task): an AUTOUSE fixture in
#   tests/conftest.py:
#       @pytest.fixture(autouse=True)
#       def _hermetic_vocabulary_store(monkeypatch, tmp_path):
#           monkeypatch.setattr("voice_typing.vocabulary.store_path",
#                               lambda *a, **k: tmp_path / "vocabulary.json")
#   (the established conftest pattern — see its existing `monkeypatch.setattr(...)` blocks :108/:120).
#   It covers `default_store()` in `__init__`, `_resolve_vocab`, `_vocab_rejection` (:5499) and the
#   idle `status_snapshot()` for every suite; no test-body changes. ALSO keep the daemon-side
#   guard: `__init__` constructs `self._store = default_store()` (NO file read); `_vocabulary_store()`
#   returns `getattr(self, "_store", None)`; None (a `__new__` fixture) ⇒ a `state="none"` session
#   with hints_total 0 and NO read. tests/conftest.py is IN scope for this task (L4 allows it).
# CRITICAL #6 — COUNTS ONLY, NEVER ENTRIES: logs, status, warnings. Read the three fields with
#   getattr defaults (an older PrimeResult has them defaulted) — and only when `"hotwords"` was sent.
# CRITICAL #7 — NO HOST prime_prompt (getattr → None) ⇒ state "unavailable", arm proceeds.
# CRITICAL #8 — STATUS: armed ⇒ the ACTIVE choice; idle ⇒ the SAVED selection (raw, even if
#   dangling — then hints state "unavailable" with the reason code; never silently "default").
# CRITICAL #9 — ONE install/reset MECHANISM (do not invent a second). `_start_fenced` stashes
#   `self._vocab_pending = sess` immediately BEFORE the commit's `_arm(...)` call; `_arm` (the
#   real one, under the lock) does `self._vocab = getattr(self, "_vocab_pending", None) or
#   _VocabSession(); self._vocab_pending = None`. Consequences: a refused/failed arm never
#   reaches `_arm` → no stale armed-active profile; a direct `_arm()` with nothing pending
#   installs fresh defaults. `_vocab_pending` is seeded to None in `__init__`. Tests use the REAL
#   `_arm` (inject the attributes it touches, as test_daemon.py does for its `_start_fenced`
#   (daemon.py:2378-2470) touches ~19 attributes (`_listening`, `_host`, `_stream`, `_rev`,
#   `_cancel_suppress_*`, `_session_*`, `_native_ended_gate`, `_native_open_capture_locked`,
#   `_armed/_disarmed/_last_speech_monotonic`, `_final_pending`, `_seed_handoff_done`,
#   `_utterance_finalized`, `_streaming_now`) + `_start_fenced` bookkeeping (`_lock`, `_arming`,
#   `_arm_seq`, `_stop_seq`, `_loading`, `_drain`, `_shutdown`, `_seed_active`, …) — so tests MUST
#   drive the REAL `_arm` on a REAL-CONSTRUCTOR daemon (`_make_daemon`), never a `__new__` fixture
#   with a hand-copied attribute list (AttributeError chains) and never a patched recorder.
# CRITICAL #10 — FENCES: no vocabulary.py / prompt_engine.py / recorder_host.py / config / README
#   edits; no correction application (T4); no wire/adapter changes (T5) — vocabulary_profile is a
#   default-None kwarg only.
# GOTCHA #11 — GNU timeout + .venv/bin/python on every command (AGENTS.md Rule 1; zsh aliases).
```

## Implementation Blueprint

### Data models and structure

```python
@dataclasses.dataclass
class _VocabSession:
    """Per-arm vocabulary snapshot (PRD §4.11; counts/codes only — never entries in status/logs)."""
    profile: str = ""            # the ACTIVE choice for this arm ("" when nothing was resolved)
    state: str = "none"          # ok | unavailable | off | none
    reason: str = ""             # fixed code when unavailable (broken_store / io_error / no_primer)
    hints_total: int = 0
    applied: int = 0
    omitted: int = 0
    rules: list = dataclasses.field(default_factory=list)   # P1.M4.T4.S1/S2 consume this
```

Daemon state (all seeded in `__init__` beside `self._seed_active`, :1469): `self._vocab =
_VocabSession()`, `self._vocab_pending = None`, `self._store = default_store()` (construction
ONLY — the store object is built, nothing is read). `_vocabulary_store()` returns
`getattr(self, "_store", None)`; `None` (the `__new__` fixtures) ⇒ a `state="none"` session with
no file access. Tests inject `d._store = VocabularyStore(tmp_path / "vocabulary.json")`.

### Implementation Tasks

```yaml
Task 0: PREFLIGHT (no mutation)
  - RUN: grep -n "def prime_prompt" voice_typing/recorder_host.py   # expect the hotwords kwarg (S1 landed)
         grep -n "hotwords_state" voice_typing/recorder_host.py | head -3
         grep -nE "usage|help|fields" voice_typing/status.sh          # DOCS check: any enumerated field list?
         timeout 500 .venv/bin/python -m pytest tests/test_daemon.py tests/test_status_script.py -q --tb=no | tail -1
  - EXPECTED: S1's prime_prompt(hotwords=...) present; status.sh has NO field-enumerating help
    (if it does, update its text — the DOCS deliverable); baseline counts recorded.
  - If S1 is NOT landed: still implement (read the three fields with getattr defaults); note it.

Task 1: ADD the autouse fixture to tests/conftest.py, THEN CREATE tests/test_daemon_vocab.py
        (TDD RED).
        FIXTURE — use the REAL constructor, not `__new__`: `from tests.test_daemon import _make_daemon`
        (tests/test_daemon.py:904; importable) → `d = _make_daemon(host_factory=..., cfg=...)` (or
        `daemon.VoiceTypingDaemon(hermetic_cfg(cfg), host_factory=...)`); `__init__` already seeds
        `_vocab`, `_vocab_pending`, `_store` AND the ~19 attributes the REAL `_arm` touches. Then
        inject `d._store = VocabularyStore(tmp_path/"vocabulary.json")` seeded with profiles "default"
        (term "zed") and "linux" (term "hyprland"); d._host = FakeHost whose `prime_prompt(self,
        text, *, timeout=5.0, **extra)` records `(text, timeout, extra)` and returns an object
        with state="clear", hotwords_state="applied", hotwords_applied=len(extra.get("hotwords")
        or []), hotwords_omitted=0; patch _load_host (returns True, counts), _abort_start
        (records). Cases:
        arm → primer called with extra == {"hotwords": ["zed"]} (keyword present),
          d._vocab.profile=="default", applied==1 (asserted on the REAL _arm's install);
        T11a: arm; store.use("linux") (file only); re-arm on the SAME host (id unchanged,
          _load_host count unchanged) → hotwords == ["hyprland"], profile=="linux";
        precedence: vocab="off" over vocabulary_profile="work" over saved "linux" (3 asserts);
        off: patch store.effective → assert NOT called; state=="off"; no primer hotwords;
        broken store (write "{" to the file) → arm ok, state unavailable, reason broken_store,
          caplog has exactly ONE warning containing "broken_store" and NOT "zed"/"hyprland";
        OSError (unreadable path) → unavailable, reason io_error, arm ok;
        unknown explicit (vocab="nope") → refused outcome, reason mentions the profile name only
          in fixed words, _load_host NOT called;
        adapter profile unknown (vocabulary_profile="nope") → refused;
        warm unseeded arm (seed=None, _seed_active=False) → primer STILL called with hotwords=;
        NO hotwords kwarg when there are no hints: a profile with zero terms + a STRICT fake
          `def prime_prompt(self, text, *, timeout=5.0)` (the tests/test_daemon.py:6041 shape)
          → seeded/clear arm succeeds and the fake records the call (no TypeError);
        HERMETIC-1: a `__new__` daemon with NO `_store` attribute + a store file planted where
          `store_path` points (the conftest tmp path) holding hints → the warm unseeded arm sends NO
          hotwords (never read);
        HERMETIC-2 (the real-constructor proof — FAILING-CAPABLE): with the autouse fixture ACTIVE,
          `_make_daemon(...)` (REAL `__init__` → `default_store()`), plant a hints-bearing store at
          the monkeypatched default path (`store_path()`), attach a STRICT fake `def prime_prompt(self,
          text, *, timeout=5.0)` (the tests/test_daemon.py:6041 shape — no **kwargs) and a seed;
          assert the seeded arm still returns 'seed-applied' (not 'seed-unconfirmed') and the fake
          recorded NO hotwords — i.e. the default path is never consulted on an ordinary arm;
        counts: fake returns applied=2 omitted=1 → _vocab mirrors; hotwords_state "unavailable"
          → state unavailable, arm ok;
        no prime_prompt on host (delattr) → unavailable, arm ok;
        status: armed → vocabulary_profile == active choice, hints {"state":"ok",2,1}; after a
          direct `d._arm()` (nothing pending) → d._vocab is fresh defaults and the idle snapshot
          reports the SAVED selection;
        `_vocab.rules == effective.rules` (non-empty when a profile has --instead-of entries);
        pending stash: a refused arm (unknown explicit) leaves `d._vocab_pending is None` and
          `d._vocab` unchanged;
        CTL RENDER (failing-capable): `voice_typing.ctl.format_result('status', snap)` with
          vocabulary_profile='linux' + vocabulary_hints={'state':'ok','applied':2,'omitted':1}
          → exactly ONE line matching `vocabulary: linux · hints 2 applied, 1 omitted`; assert the
          hint entry string 'hyprland' does NOT appear; NEGATIVE: both keys absent → no
          'vocabulary:' line at all.

Task 2: EVOLVE voice_typing/daemon.py
  a) signatures (keyword-only, default None): start, toggle, start_context (thread vocab through
     to _start_fenced), _start_probed(+vocabulary_profile), _start_fenced(+vocab,
     +vocabulary_profile); every _start_fenced call site in _start_probed/start_context forwards
     both.
  b) __init__ (beside _seed_active :1469): `self._vocab = _VocabSession()`;
     `self._vocab_pending = None`; `self._store = default_store()` — CONSTRUCTION ONLY, no file
     read. `_vocabulary_store()` returns `getattr(self, "_store", None)`; None ⇒ a `state="none"`
     session with hints_total 0 and NO read (the `__new__` fixtures). PIN: with no `_store`
     attribute the arm never touches `~/.config` (hermetic; conftest has no HOME/XDG isolation).
  c) _resolve_vocab(vocab, vocabulary_profile) -> tuple[_VocabSession, str|None]: implements
     precedence + the failure taxonomy (returns a refusal reason for unknown explicit, else a
     session). Called at the TOP of _start_fenced, before _load_host. Refusal → route through the
     existing abort path with a fixed-words reason; no load, no prime.
  d) primer block — CONDITIONAL kwargs (see the reference below): condition += bool(sess.hints_total);
     build `kw = dict(timeout=budget)` and add `kw["hotwords"] = eff.hints` ONLY when
     `want_hints and eff.hints`; call `primer(seed if want_seed else None, **kw)`; read the three
     count fields via getattr into the session ONLY when `"hotwords" in kw`. NEVER pass
     `hotwords=None` (the strict fake at tests/test_daemon.py:6041 would raise). Keep ALL existing
     seed bookkeeping byte-for-byte.
  e) `_start_fenced`: `self._vocab_pending = sess` immediately BEFORE the commit's `_arm(...)`;
     `_arm`: `self._vocab = getattr(self, "_vocab_pending", None) or _VocabSession();
     self._vocab_pending = None`.
  f) status_snapshot(): two additive keys built from self._vocab when armed, else from the saved
     selection — read through `_vocabulary_store()`; when it is None (or raises) report the
     saved-selection-independent `{"state": "none", "applied": 0, "omitted": 0}` with profile ""
     (never touch the real default path from a fixture).

Task 3: EVOLVE voice_typing/ctl.py — render one line in the status output:
        "vocabulary: <profile> · hints <applied> applied, <omitted> omitted" (or the state when
        not ok), only when the keys are present (older daemons). Count-only.
  - status.sh: change ONLY if Task 0 found an enumerated field list.
  - tests/conftest.py: the autouse `_hermetic_vocabulary_store` fixture (Task 1) is part of this
    task's deliverable — it keeps the 117 `_make_daemon` sites + the native strict fakes
    (tests/test_native_socket.py:80, tests/native_editor_harness.py:175) hermetic.

Task 4: VALIDATE (below). Commit if directed:
        "P1.M4.T3.S2: daemon applies vocabulary at every arm (hotwords via the primer, _vocab session, status fields)".
```

### `show`-level reference: the primer block after the change

```python
            primer = getattr(host, "prime_prompt", None) if host is not None else None
            ...
            want_hints = sess.hints_total > 0                      # P1.M4.T3.S2
            if callable(primer) and (want_seed or need_clear or want_hints):
                ...
                    # CONDITIONAL kwargs — a host that predates the kwarg must never see it
                    # (tests/test_daemon.py:6041: `def prime_prompt(self, text, *, timeout=5.0)`).
                    kw = dict(timeout=budget)
                    if want_hints and eff.hints:
                        kw["hotwords"] = eff.hints
                    result = primer(seed if want_seed else None, **kw)
                ...
                # --- vocabulary counts (counts only; never text) ---
                if "hotwords" in kw:
                    if result is None:
                        sess.state, sess.reason = "unavailable", "unconfirmed"
                    else:
                        hs = getattr(result, "hotwords_state", "unavailable")
                        sess.applied = int(getattr(result, "hotwords_applied", 0) or 0)
                        sess.omitted = int(getattr(result, "hotwords_omitted", 0) or 0)
                        sess.state = "ok" if hs == "applied" else ("none" if hs == "none" else "unavailable")
                        sess.reason = "" if sess.state == "ok" else str(hs)
            elif want_hints:
                sess.state, sess.reason = "unavailable", "no_primer"

# The commit, immediately before the real _arm(...) under the lock:
            self._vocab_pending = sess
            self._arm(streaming=streaming, native=native)
# and inside the REAL _arm (first lines):
            self._vocab = getattr(self, "_vocab_pending", None) or _VocabSession()
            self._vocab_pending = None
```

## Validation Loop

```bash
cd /home/dustin/projects/voice-typing
# L1 syntax + purity
timeout 60 .venv/bin/python -m py_compile voice_typing/daemon.py voice_typing/ctl.py tests/conftest.py tests/test_daemon_vocab.py && echo "L1 OK"
env -u WAYLAND_DISPLAY timeout 60 .venv/bin/python -c "import voice_typing.daemon as d; \
  assert hasattr(d, '_VocabSession'); print('pure import ok')"
# L2 focused (fast iterate)
timeout 120 .venv/bin/python -m pytest tests/test_daemon_vocab.py -q
# L3 THE ITEM GATE (bash timeout 560)
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py tests/test_daemon_vocab.py tests/test_status_script.py -q --tb=no
# L4 scope guard + no-text leak check
git status --porcelain    # ONLY: daemon.py(M), ctl.py(M), tests/conftest.py(M), [status.sh(M)], test_daemon_vocab.py(??)
git diff --stat voice_typing/vocabulary.py voice_typing/prompt_engine.py voice_typing/recorder_host.py config.toml README.md | wc -l   # 0
grep -nE "logger\.(warning|info|error)\(.*hints" voice_typing/daemon.py   # no log call interpolates hint TEXT
```

## Final Validation Checklist

- [ ] L1–L4 green; the item gate passes; fenced files untouched.
- [ ] Every arm resolves the profile; T11a (warm re-arm, same host) pinned.
- [ ] Precedence + `off` (no store read) + broken-store (arm ok, 1 code-only warning) + unknown
      explicit (refused, no load) pinned.
- [ ] `hotwords=` reaches the primer on warm unseeded arms; counts mirrored into `_vocab`.
- [ ] Status keys armed vs idle; ctl renders counts only; status.sh unchanged unless DOCS applies.
- [ ] HERMETIC-2 (real constructor + strict fake + planted hints → `'seed-applied'`, no hotwords)
      passes; the autouse conftest fixture is in place; the native strict-fake suites stay green.
- [ ] `_vocab.rules` populated; `_arm` resets.

## Anti-Patterns to Avoid

- ❌ Don't leave `toggle()`/`start()` without the `vocab` kwarg — `_dispatch` already passes it.
- ❌ Don't pass `hotwords=` (even None) to a host without hints to send — three strict fakes exist.
- ❌ Don't rely on the developer's real `~/.config` being empty — the autouse conftest fixture is
      the hermeticity guarantee, and the gate must stay green on a machine WITH a real store.
- ❌ Don't read the store inside the lock, after the load, or raise on a broken store.
- ❌ Don't prime only when a seed is wanted — warm unseeded arms need hints too.
- ❌ Don't log/print/profile entries; don't apply corrections (T4); don't touch the adapters (T5).
- ❌ Don't change the seed bookkeeping or existing test bodies; don't run commands without GNU
      timeout + `.venv/bin/python`.

---

**Confidence Score: 8/10.** All consumed symbols are landed with anchors and the S1 seam is
stated verbatim with getattr-defensive reads; the plumbing, precedence and failure taxonomy are
pinned and the test matrix is enumerated against the existing `__new__` seam. −2: S1 is landing in
parallel (mitigated by Task 0 + defensive reads), and the exact minimal attribute set a `__new__`
daemon needs for `_start_fenced` must be mirrored from `tests/test_daemon.py` at implementation
time (recorded as the first test-writing step).

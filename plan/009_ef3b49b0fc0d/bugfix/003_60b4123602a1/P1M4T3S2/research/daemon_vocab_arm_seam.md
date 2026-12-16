# Research — P1.M4.T3.S2: daemon resolves the vocabulary profile at every arm, snapshots hints, publishes vocabulary status fields

## §1. What already exists (live-verified anchors at HEAD)

| Surface | Anchor | State |
|---|---|---|
| `VocabularyStore.effective(choice=None) -> EffectiveVocabulary` | `vocabulary.py:361` | LANDED (P1.M4.T1.S1). `EffectiveVocabulary(profile, hints, own, inherited, rules)` (:103-115). Raises `VocabularyError(code, message)` with FIXED codes: `unknown_profile`, `broken_store` (contract 1); `OSError` possible on a read. |
| `default_store()` | `vocabulary.py:134`; daemon already imports it (`daemon.py:195`: `from voice_typing.vocabulary import VocabularyError, default_store`) | LANDED. |
| `ControlServer._arm_kwargs(msg, mode)` | `daemon.py:5510-5519` | LANDED (P1.M4.T2.S2): emits `kw["vocab"] = msg["vocab"]` ONLY when the request carries it; `{}` otherwise. |
| `_dispatch` arm call | `daemon.py:5560`: `self._daemon.toggle(**self._arm_kwargs(msg, mode))` | LANDED. **It already passes `vocab=<name>` positionally-by-keyword into the daemon's `toggle()`** — but `toggle(self, streaming=None)` / `start(self, streaming=None)` (:4523 / :4497) DO NOT ACCEPT IT yet → a `--vocab` arm would raise `TypeError` today. |
| `_vocab_rejection` | `daemon.py:5485-5499` | LANDED: validates the request field BEFORE any state change (`default_store().effective(vocab)`; non-string → `start rejected: 'vocab' must be a string`; unknown → `{ok:false, error}`). |
| `_start_fenced(seed, *, streaming, timeout, reject_busy, native_tok)` | `daemon.py:3405-3408` | The arm seam. Primer call at **:3470**: `result = primer(seed if want_seed else None, timeout=budget)`, guarded by `if callable(primer) and (want_seed or need_clear)`. Unseeded warm arms (`want_seed=False`, `need_clear=False`) currently SKIP the primer — so hints would be dropped there. |
| `_start_fenced` callers | `:4401` (native worker, `reject_busy`/`native_tok`), `:4428` (`start_context`), `:4456`, `:4567/:4574/:4575/:4579` (`_start_probed`) | Every arm path funnels here — the single resolution point. |
| `_arm(streaming=None, *, native=False)` | `daemon.py:2378` | Runs under the lock at the END of `_start_fenced`; the reset point for the session object. |
| `status_snapshot()` | `daemon.py:4752` | Additive keys are the established convention (context_prompt, 4 delivery keys, native). |
| `status.sh` | jq renders `.partial` etc.; no usage/help text enumerating fields | No help text to update (DOCS point: verify, likely none). |

## §2. The S1 contract being consumed (assume landed; preflight verifies)

`primer(seed, *, hotwords=None, timeout=...) -> PrimeResult` with `hotwords_state ("applied"|"unavailable"|"none")`,
`hotwords_applied: int`, `hotwords_omitted: int`. **Warm CLEAR + hints** (`text=None`/`""`) installs hints and
returns `PromptState.CLEAR` with the three counts. The daemon must pass `hotwords=` and read the three counts
(counts only — NEVER text).

## §3. Design decisions pinned for this task

1. **Kwarg plumbing**: `start(self, streaming=None, *, vocab=None)`, `toggle(...)`, `start_context(...)` (carries
   `vocab` through to `_start_fenced`), `_start_probed(*, streaming=None, vocab=None, vocabulary_profile=None)`,
   `_start_fenced(seed, *, streaming, timeout, reject_busy, native_tok, vocab=None, vocabulary_profile=None)`.
   All KEYWORD-ONLY with defaults → duck-typed test stubs keep the no-arg contract (same discipline as `_arm_kwargs`).
2. **Native worker path** (:4401): plumb `vocabulary_profile=None` now (adapters arrive in P1.M4.T5.S1/S2).
3. **Precedence** (contract 4): `explicit vocab kwarg > adapter vocabulary_profile > store.selection()`.
   `"off"` → vocabulary off, NO store read at all (no warning even on a broken store — the user asked for off).
4. **Resolution runs BEFORE the load** in `_start_fenced`, OUTSIDE the lock, never raises: unknown explicit →
   refuse the arm (`ArmOutcome` with reason `vocabulary`, `_load_error`-style message, fixed words, no entries);
   broken store / `OSError` → vocabulary off + ONE `logger.warning` with the CODE only, arm proceeds.
   An exception from the store itself → treated as `unavailable` (defensive; the arm still proceeds).
5. **Primer condition becomes** `callable(primer) and (want_seed or need_clear or bool(eff.hints))`, and the call
   passes `hotwords=eff.hints or None`. The post-prime seed bookkeeping is UNCHANGED (it keys on `want_seed`).
6. **Session object** `self._vocab` (a small `_VocabSession` dataclass: `profile, state, hints_total, applied,
   omitted, rules`), built at resolution, counts updated from the primer result, RESET in `_arm`.
   `self._vocab.rules` is the hand-off for P1.M4.T4.S1/S2 (corrections) — this task does NOT apply corrections.
7. **Status**: `vocabulary_profile` = the active choice while armed, else the saved selection (a dangling saved
   name is reported RAW with `vocabulary_hints.state="unavailable"` + reason — never silently "default");
   `vocabulary_hints` = `{state: ok|unavailable|off|none, applied: int, omitted: int}` (+ `reason` code when
   unavailable). Never entries.
8. **T11a**: the profile is resolved at EVERY `_start_fenced` (warm arms included) and priming happens on the
   already-resident host → `store.use('linux')` (file only) changes the next arm with NO reload (same host object).

## §4. Test seams available

`tests/test_daemon.py` already builds daemons via `VoiceTypingDaemon.__new__` + attribute injection (no threads,
no GPU). Pattern for ours: `__new__` daemon; `d._host = FakeHost()` with a recording `prime_prompt`; `d._store =
VocabularyStore(tmp_path / "vocabulary.json")`; patch `_load_host`/`_arm`/`_abort_start` with recorders. A fake
host lacking `prime_prompt` (None) exercises the `unavailable` branch (`callable(primer)` False → no counts).

## §5. Verify command (the item's gate)

`timeout 500 .venv/bin/python -m pytest tests/test_daemon.py tests/test_daemon_vocab.py tests/test_status_script.py -q --tb=no`
(bash timeout 560). Focused while iterating: `timeout 120 .venv/bin/python -m pytest tests/test_daemon_vocab.py -q`.

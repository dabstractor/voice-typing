# System context — round 010 (delta from 009): PRD §4.11 Personal vocabulary

 researched 2026-12-16 at HEAD `62ac79a` ("round-004 fixes: editor counting, live vocab, lint").

## 1. What this round's delta actually is

`diff plan/009_ef3b49b0fc0d/prd_snapshot.md plan/010_8767744c76e2/prd_snapshot.md` = **50 changed lines, all vocabulary**:

| Where | Change |
|---|---|
| §1 (h2.0) | new additional requirement: teach dictation names/jargon, save locally, reuse in context (§4.11) |
| §4.2quater (h3.4) | "Ordinary starts do not inherit an editor seed" + "Saved vocabulary (§4.11) is independent of this handoff and remains available throughout the session" |
| §4.5 (h3.9) | "Personal vocabulary has its own local store; routine vocabulary edits do not require changing config.toml or restarting the service" |
| §4.7 (h3.11) | "Apply opt-in vocabulary corrections (§4.11) before delivery, without resurrecting a final rejected by these filters" |
| **§4.11 (h3.15)** | the whole feature contract (new) |
| §6 T11 a/b/c (h2.5) | new test plan section |
| §7 #15 (h2.6) | new acceptance criterion incl. the T11c claim gate |
| §9 (h2.8) | vocabulary moved from future work to in scope; automatic learning stays out |

No other PRD section changed. Editor integrations (§4.8.1), ducking, streaming, etc. are NOT in this delta.

## 2. Reality check: the feature already exists at HEAD

The PRD change was absorbed mid-session by the prior round's bug-fix round
(`plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/`, tasks P1.M4 + P1.M5, all `Complete`), then patched
again by `62ac79a`. Evidence (all first-hand unless marked):

| Layer | File | Key symbols (line at HEAD) |
|---|---|---|
| Store + correction engine | `voice_typing/vocabulary.py` (649 ln) | `store_path` :123, `compile_rules(entries, *, retire_terms=())` :195, `_merge_profile_entries` :240 → `(merged, retired)`, `VocabularyStore` :294 (`_flock`/`_write_lock` :302-338, `add` :423, `remove` :478, `use` :505, `_atomic_write` :519), `correct(text, rules, *, right_closed)` :562, `pending_tail_start(text, rules)` :612; codes `_CODES` :70 = `invalid_term, same_as_term, conflict, unknown_profile, broken_store, io_error` |
| CLI | `voice_typing/ctl.py` | `--vocab` :714, `_VOCAB_ARM_COMMANDS` :746, help epilog `_VOCAB_WORKFLOW` :789, `vocab add/list/remove/use` parsers :805-819, "changed … applies on the next start" / "unchanged" :856-861; usage errors exit 64, broken store exit 1 |
| Daemon arm | `voice_typing/daemon.py` | `_VocabSession` :1320, install at `_arm` :2528-2533, `_resolve_vocab` :3619 (precedence explicit `vocab` > adapter `vocabulary_profile` > saved; broken store → vocabulary-off + warning, never refuses the arm), `hotwords` into the prime :3798-3805, status counts :3816-3838, native `vocabulary_profile` :4263/:4924/:5153, `--vocab` plumbing :4987-5099 |
| Partial corrections | `daemon.py` :2777-2780 | `correct(text, rules, right_closed=False)` BEFORE `self._stream.on_partial(text)` |
| Final corrections | `daemon.py` :3045 `_apply_vocabulary` | runs right after `textproc.clean` non-empty at BOTH acceptance points (:2333 generic, :4158 native), before handoff/typing/offer/feedback/recovery |
| Casing guard | `voice_typing/textproc.py` | `_begins_preferred_term` :85, `apply_streaming_guards` :99 |
| Live-correction hold (round-004 BUG-002) | `voice_typing/streaming.py` | `correction_rules` :~262, hold via `pending_tail_start` :663-680 / :716-724, `_is_correction_divergence` :802-812 bypassing `_REVISION_DEBOUNCE_S` :751-767 |
| Hints transport | `voice_typing/recorder_host.py` | `'prime'` payload `{token, generation, text, hotwords}` :21, `set_prompt(..., hotwords=)` :543-611, ack counts `hotwords_state/applied/omitted` :231-233, child install on BOTH lanes :1601-1673 |
| Hints fit | `voice_typing/prompt_engine.py` | `_supports_hotwords` :270, `_fit_hotwords` :290 (room = min(cap, budget) − seed tokens; own-profile first; omitted = COUNT), `PromptedExecutor.install(..., hotwords=)` :475 |
| Adapters | `integrations/pi/`, `integrations/neovim/` | `vocabulary_profile` setting (commits c1bb61f, b689bd6) — **not read first-hand, see §5** |
| Docs | `README.md` :509-560 | "Personal vocabulary" chapter; adapter READMEs |

Store: `$XDG_CONFIG_HOME/voice-typing/vocabulary.json` (fallback `~/.config/voice-typing/`), schema
`{"version":1,"selected":"default","profiles":{"default":{term:[heard,...]},...}}`, sidecar `flock`
(LOCK_EX before re-read) + `mkstemp`/`os.replace`; a broken store raises `broken_store` and is never
overwritten. No `config.toml` key exists for vocabulary (by design, §4.5).

## 3. Measured state at HEAD (breakdown research)

- `timeout 280 .venv/bin/python -m pytest <9 vocab suites> -q` → **185 passed in 2.98 s**
  (`test_vocabulary_store`, `test_vocabulary_correct`, `test_voicectl_vocab`, `test_daemon_vocab`,
  `test_daemon_vocab_partial`, `test_daemon_vocab_final`, `test_streaming_vocab_casing`,
  `test_native_vocab_profile`, `test_t11c_replay`).
- The round-004 fix commit `62ac79a` was **never re-validated**: the last validation report
  (`…/003_60b4123602a1/validation_report.md`) still lists BUG-001..004 as open, and its final gate
  (`checks/final-gate-post-fix.md`) says "Ran now: nothing … nothing was verified by the pipeline".
  Report text: "The whole-directory pytest sweep and CI legs were not observed".
- The whole-directory hermetic sweep launched during research was killed by a session reload before
  finishing — **the regression floor is unknown**; that is P1.M1.T1.S1.
- Last known whole-directory figure (earlier tree): `1930 passed, 2 skipped in 126.26 s`.
- **T11c evidence: NOT RUN** (`…/003_60b4123602a1/architecture/t11c_results.md`: `reason: gpu_busy`,
  free 574 MiB < 3072 MiB). At research time free VRAM was ~215 MiB; an unrelated
  `strata --serve` process (pid 2563556, ~9.4 GiB) holds the card. Daemon active under systemd,
  models unloaded (no `recorder_host` process).

## 4. What is genuinely open (drives the breakdown)

1. **Unverified regression state** after `62ac79a` (Python sweep, lint/BUG-004, adapter suites, 3 CI legs).
2. **Sentence-level test coverage unknown** for §4.11 / T11a / T11b — suites pass, but no one has
   mapped each PRD sentence to an asserting test; specific suspects are listed per subtask.
3. **T11c has two halves and only one is tooled**: the A/B hint replay exists but was never run;
   the clause "Confirm a recurring alias yields the exact final spelling with corrections enabled"
   is explicitly out of the harness's scope by its own docstring and is covered neither on real
   speech (harness) nor with a real decoder (T11b uses a fake one).
4. **`tools/asr-lab/t11c_replay.py` default `--out`/`--copy-to` point at the PRIOR round's plan
   directories** — a default run would write this round's record into `plan/009_…/bugfix/003_…/`.
5. **Docs**: README's T11c pointer is stale ("results are recorded per run in tools/asr-lab/README.md"
   — the record is `t11c_results.md`); `tests/ACCEPTANCE.md` has no row for acceptance #15 / T11.

## 5. Not verified by this research (delegates were killed) — audit before assuming

- Pi and Neovim `vocabulary_profile` implementation details and their tests (P1.M1.T4.S1 audits).
- Which T11b inputs (`Hyperland`, incomplete phrase, `Hyperlander`, overlapping/Unicode phrases,
  rejected/cancelled finals) already have asserting tests (P1.M1.T3.S1/S2 audit).
- Concurrency test for the store (two-process race) — the locking code exists; a racing test was not seen.

## 6. Operating constraints (from AGENTS.md — binding for every implementing agent)

- Two timeouts on every non-trivial command (inner GNU `timeout`, outer bash-tool timeout).
- `voicectl` always under `timeout 30`; never run the daemon in the foreground; never the E2E shell
  scripts unless the task is literally about them.
- `/tmp` is a RAM-backed tmpfs — bound every scratch file; tear down `mktemp -d` on exit.
- Hermetic sweep form: `timeout 1500 .venv/bin/python -m pytest tests -q -p no:cacheprovider -rs
  --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py` (the two real-model suites excluded).
- T11c: never stop the daemon or kill a process to free VRAM; NOT RUN (exit 3) is a first-class outcome.
- PRD.md is read-only for agents; spec concerns go to `architecture/findings.md`.

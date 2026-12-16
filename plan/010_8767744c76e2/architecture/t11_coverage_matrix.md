# §4.11 / T11 coverage matrix — state at HEAD 62ac79a (breakdown research, 2026-12-16)

Legend: **V** = seen first-hand in code by the breakdown research; **D** = documented in code/README but
not read line-by-line; **?** = not verified (audit task owns it). "Test" names a suite, not a proven
per-sentence assertion — filling that column is the job of P1.M1.T2.S1 / P1.M1.T3.S1 / P1.M1.T3.S2 /
P1.M1.T4.S1, who should turn this file into sentence → test-name rows.

Measured: the 9 vocabulary suites pass at HEAD — **185 passed in 2.98 s**.

## Common workflow

| PRD sentence | Code | State | Test suite |
|---|---|---|---|
| `voicectl vocab add <term>` / `--instead-of HEARD` / `--profile NAME` | ctl.py:805-819, vocabulary.py:423 `add` | V | test_voicectl_vocab, test_vocabulary_store |
| `voicectl vocab list` (entries + selected profile) | vocabulary.py:374 `listing`, :370 `selection` | V | test_voicectl_vocab |
| `voicectl vocab remove <term> --instead-of HEARD` | vocabulary.py:478 `remove` | V | test_voicectl_vocab |

## Manage and undo

| PRD sentence | Code | State | Test |
|---|---|---|---|
| `vocab --help` shows the common workflow | ctl.py:789 `_VOCAB_WORKFLOW` epilog | V | ? |
| `add` accepts word or quoted phrase; safe to repeat | `add` returns `ChangeResult.changed` | V | ? |
| another `--instead-of` extends the same entry | `add` :423 | V | ? |
| `remove` without `--instead-of` removes term + corrections | `remove` :478 | V | test_voicectl_vocab (test_remove_last_correction_keeps_bare_hint) |
| `add`/`remove` confirm change + "applies on the next start" | ctl.py:856-861 | V | ? |
| works without a daemon, never opens the mic | ctl.py:789-861 daemon-less group | V | test_voicectl_vocab |

## Use the right list

| PRD sentence | Code | State | Test |
|---|---|---|---|
| default list initially empty; `--profile` creates a named list | `_empty_schema` :160, `add(profile=)` | V | test_vocabulary_store |
| `use NAME` / `use default` / `use off` (off deletes nothing) | `use` :505, `effective(choice)` :396 | V | test_vocabulary_store |
| named profile ADDS to default and OVERRIDES same heard spelling (incl. a default term's implicit self-rule) | `_merge_profile_entries` :240 → `(merged, retired)`, `compile_rules(retire_terms=)` :195; `add` validates the merged view before writing | V (round-004 BUG-003 fix) | test_vocabulary_store (+98 ln in 62ac79a) — ? per case |
| `--vocab` on start/toggle + stream/block variants; `--vocab off` | ctl.py:714, :746 `_VOCAB_ARM_COMMANDS`; daemon.py:5077-5147 | V | test_voicectl_vocab, test_daemon_vocab |
| Pi and Neovim expose optional `vocabulary_profile` | integrations/pi, integrations/neovim; daemon.py:4263, :4924, :5153 | daemon V / adapters D | test_native_vocab_profile; adapters ? |
| explicit session choice wins over saved | `_resolve_vocab` :3639 | V | test_daemon_vocab |
| toggling an active generic session off still stops it | ctl.py toggle path | ? | ? |
| selection never changes routing / scans files / grants context | by construction | V (no such code path seen) | — |

## Save locally; apply on the next start

| PRD sentence | Code | State | Test |
|---|---|---|---|
| separate store under `$XDG_CONFIG_HOME/voice-typing/` (fallback `~/.config`) | `store_path` :123 | V | test_vocabulary_store |
| atomic writes + safe concurrent updates | sidecar flock, lock-before-read :302-338; `_atomic_write` :519 | V (code) | concurrency race test ? |
| snapshot at arm; no restart / no model reload | `_VocabSession` :1320 built once per arm before the load | V | test_daemon_vocab |
| `status`: active profile while armed / saved when idle / hints unavailable / did-not-fit | daemon.py:3816-3838 | V | test_daemon_vocab |
| status does not print entries | counts/codes only (CRITICAL #6 comments) | V | ? |
| invalid CLI edits / unknown explicit profile → clear error | `_CODES` :70; exit 64 | V | test_voicectl_vocab |
| broken store never silently overwritten; dictation proceeds vocabulary-off with warning | `broken_store` raised before mkstemp; daemon.py:3654-3669 | V (code) | ? |

## Recognition and delivery contract

| PRD sentence | Code | State | Test |
|---|---|---|---|
| bounded preferred terms on BOTH partial and final decoding (hotwords) | recorder_host.py:1601-1673; prompt_engine.py:475 | V | test_prompt_engine, test_daemon_vocab |
| soft hints; coexist with editor seed + rolling context; no pre-caret capture | `_fit_hotwords` prompt_engine.py:290 (joint budget with seed) | V (code) | ? per case |
| profile terms prioritized under tight budget; omissions discoverable | `_fit_hotwords` own-first; `hotwords_omitted` COUNT | V | ? |
| hints unavailable → dictation + corrections keep working | `_supports_hotwords` :270 → `hotwords_state='unavailable'` | V (code) | ? |
| `--instead-of`: literal, case-insensitive WHOLE word/phrase, not substring | `correct` :562, `_is_word_char` :557 | V | test_vocabulary_correct |
| preserve punctuation; exact configured spelling/casing | `correct` | V | test_vocabulary_correct |
| term with a correction also normalizes case variants of itself | self-rule in `compile_rules` :195 | V | test_vocabulary_store |
| longest match at a position; replace once; no chaining; reject conflicts in one list | `correct`, `conflict` code | V | test_vocabulary_correct — ? per case |
| partial: only after the full match has a known right boundary | `right_closed=False` at daemon.py:2779 | V | test_daemon_vocab_partial |
| final: utterance end is a boundary | `_apply_vocabulary` right_closed=True, daemon.py:3045 | V | test_daemon_vocab_final |
| compare against the text actually displayed when revising a live tail | correct BEFORE the diff (daemon.py:2744-2752 docstring) | V | test_streaming_vocab_casing |
| continuation casing guards do not undo preferred casing | textproc.py:85-119, `_sync_preferred_terms` daemon.py:3024 | V | test_streaming_vocab_casing |
| same corrected final for stream, block, native offers, feedback, recovery | `_apply_vocabulary` at both acceptance points (daemon.py:2333, :4158) | V (code) | test_daemon_vocab_final, test_native_vocab_profile — block ? |
| keep filter / minimal-edit / cancel / stop / pinned-target guarantees | `correct` never called on stop/drain/cancel | V (docstring) | ? |
| vocabulary entries and editor seeds are not logged | counts/codes only | V (code) | ? |

## T11b named inputs

| Input | Suite | State |
|---|---|---|
| `Hyperland` → configured term | test_vocabulary_correct | D (passing suite) |
| incomplete live phrase (`Hyperlan`) never rewritten | test_daemon_vocab_partial | D |
| neighbor `Hyperlander` untouched (no substring) | test_vocabulary_correct | D |
| overlapping + Unicode phrases | test_vocabulary_correct | ? |
| rejected / cancelled finals | test_daemon_vocab_final | ? |
| terms/seeds absent from logs and status metadata | — | ? |

## T11a "same choice from each adapter"

Shared vectors exist: `integrations/pi/test/protocol.test.ts`, `integrations/neovim/tests/vectors.lua`,
`tests/test_editor_protocol_vectors.py`. Whether they carry the three selection cases
(`default` / `off` / named) identically for both adapters: **?** (P1.M1.T4.S1).

## T11c

| Clause | Tooling | Evidence |
|---|---|---|
| hints off vs on, corrections disabled; term accuracy / unwanted substitutions / partial+final latency separately | `tools/asr-lab/t11c_replay.py` (pinned 12-utterance set) | **NOT RUN (gpu_busy)** |
| "Confirm a recurring alias yields the exact final spelling with corrections enabled" | **none** — harness docstring scopes corrections out | none |
| "Record unverified environments as such" | exit 3 + reason record | satisfied by design |

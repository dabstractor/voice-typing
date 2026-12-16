# §4.11 / T11 coverage matrix — state at HEAD 62ac79a (breakdown research, 2026-12-16)

Legend: **V** = seen first-hand in code by the breakdown research; **D** = documented in code/README but
not read line-by-line; **?** = not verified (audit task owns it). "Test" names a suite, not a proven
per-sentence assertion — filling that column is the job of P1.M1.T2.S1 / P1.M1.T3.S1 / P1.M1.T3.S2 /
P1.M1.T4.S1, who should turn this file into sentence → test-name rows.

Measured: the 9 vocabulary suites pass at HEAD — **185 passed in 2.98 s**.

> **store/CLI half completed P1.M1.T2.S1 (2026-12)**: the four store/CLI tables below now
> carry a named, body-verified asserting test per sentence (zero bare `?` in the L10-53 range
> at that point). Tests ADDED: L24 row extension (append path), L39 row (new test), L47 row
> (os.replace spy), L50 row (new test), e₂ row (new test). The other seven contract candidates
> (a, c, d, f, g, h, i) were already pinned at HEAD and are CITED, not duplicated. New tests
> were written first and observed: all three GREEN first-run (the behavior already existed —
> missing TESTS, not missing code); before-state per row = "row was '?'; test absent".
> No source defect was found; `vocabulary.py`/`ctl.py` untouched, T11b interfaces
> (`correct`/`compile_rules`/`EffectiveVocabulary`) byte-identical. The T11b/T11a/T11c tables
> below are UNTOUCHED (P1.M1.T3 / P1.M1.T4 / P1.M2 own them).

## Common workflow

| PRD sentence | Code | State | Test suite |
|---|---|---|---|
| `voicectl vocab add <term>` / `--instead-of HEARD` / `--profile NAME` | ctl.py:805-819, vocabulary.py:423 `add` | V | test_voicectl_vocab, test_vocabulary_store |
| `voicectl vocab list` (entries + selected profile) | vocabulary.py:374 `listing`, :370 `selection` | V | test_voicectl_vocab |
| `voicectl vocab remove <term> --instead-of HEARD` | vocabulary.py:478 `remove` | V | test_voicectl_vocab |

Defects (Common workflow): none — interfaces unchanged.

## Manage and undo

| PRD sentence | Code | State | Test |
|---|---|---|---|
| `vocab --help` shows the common workflow | ctl.py:789 `_VOCAB_WORKFLOW` epilog | V | test_voicectl_vocab.py::test_vocab_help_exits_0_with_workflow + ::test_top_level_help_mentions_vocab (closed P1.M1.T2.S1; row was '?'; tests existed, uncited) |
| `add` accepts word or quoted phrase; safe to repeat | `add` returns `ChangeResult.changed` | V | test_vocabulary_store.py::test_add_idempotent_bare + ::test_whitespace_collapsed_and_stripped + ::test_bad_term_raises_invalid_term (closed P1.M1.T2.S1; row was '?'; tests existed, uncited) |
| another `--instead-of` extends the same entry | `add` :423 | V | test_vocabulary_store.py::test_add_idempotent_pair_and_casefold (closed P1.M1.T2.S1; row was '?'; EXTENDED: now asserts a second distinct heard appends with changed=True — the append path was previously unasserted) |
| `remove` without `--instead-of` removes term + corrections | `remove` :478 | V | test_voicectl_vocab (test_remove_last_correction_keeps_bare_hint) |
| `add`/`remove` confirm change + "applies on the next start" | ctl.py:856-861 | V | test_voicectl_vocab.py::test_idempotent_ops_report_unchanged (exact "unchanged: …" strings) + ::test_t11a_workflow (closed P1.M1.T2.S1; row was '?'; tests existed, uncited) |
| works without a daemon, never opens the mic | ctl.py:789-861 daemon-less group | V | test_voicectl_vocab |

Defects (Manage and undo): none — interfaces unchanged.

## Use the right list

| PRD sentence | Code | State | Test |
|---|---|---|---|
| default list initially empty; `--profile` creates a named list | `_empty_schema` :160, `add(profile=)` | V | test_vocabulary_store |
| `use NAME` / `use default` / `use off` (off deletes nothing) | `use` :505, `effective(choice)` :396 | V | test_vocabulary_store |
| named profile ADDS to default and OVERRIDES same heard spelling (incl. a default term's implicit self-rule) | `_merge_profile_entries` :240 → `(merged, retired)`, `compile_rules(retire_terms=)` :195; `add` validates the merged view before writing | V (round-004 BUG-003 fix) | test_vocabulary_store (+98 ln in 62ac79a) — ? per case |
| `--vocab` on start/toggle + stream/block variants; `--vocab off` | ctl.py:714, :746 `_VOCAB_ARM_COMMANDS`; daemon.py:5077-5147 | V | test_voicectl_vocab, test_daemon_vocab |
| Pi and Neovim expose optional `vocabulary_profile` | integrations/pi, integrations/neovim; daemon.py:4263, :4924, :5153 | daemon V / adapters D | test_native_vocab_profile; adapters ? → P1.M1.T4.S1 (adapter parity via shared vectors; out of scope here — mixed cell, not a bare '?') |
| explicit session choice wins over saved | `_resolve_vocab` :3639 | V | test_daemon_vocab |
| toggling an active generic session off still stops it | ctl.py toggle path; daemon.py `_dispatch` toggle arm | V | test_voicectl.py::test_vocab_toggle_overrides_only_arming_and_still_stops_a_listening_session (closed P1.M1.T2.S1; row was '?', test ABSENT; LIVE ControlServer + LISTENING `_KwargStub`: wire cmd "toggle", override rides the wire, session flips OFF, stdout "listening: off") |
| selection never changes routing / scans files / grants context | by construction | V (no such code path seen) | — |

Defects (Use the right list): none — interfaces unchanged.

## Save locally; apply on the next start

| PRD sentence | Code | State | Test |
|---|---|---|---|
| separate store under `$XDG_CONFIG_HOME/voice-typing/` (fallback `~/.config`) | `store_path` :123 | V | test_vocabulary_store |
| atomic writes + safe concurrent updates | sidecar flock, lock-before-read :302-338; `_atomic_write` :519 | V | test_vocabulary_store.py::test_concurrent_adds_no_loss (spawn, 2 workers × 25 adds, exact term set) + ::test_write_is_newline_terminated_and_indent2 (closed P1.M1.T2.S1; os.replace swap now pinned via monkeypatch spy — previously unasserted) |
| snapshot at arm; no restart / no model reload | `_VocabSession` :1320 built once per arm before the load | V | test_daemon_vocab |
| `status`: active profile while armed / saved when idle / hints unavailable / did-not-fit | daemon.py:3816-3838 | V | test_daemon_vocab |
| status does not print entries | counts/codes only (CRITICAL #6 comments) | V | test_voicectl.py::test_status_renders_vocabulary_line_but_never_store_entries (closed P1.M1.T2.S1; row was '?', test ABSENT — test_daemon_vocab.py::test_status_armed_vs_idle only asserts the snapshot dict, never the RENDERED text; now pins the vocabulary line present + a stored term/heard absent) |
| invalid CLI edits / unknown explicit profile → clear error | `_CODES` :70; exit 64 | V | test_voicectl_vocab |
| broken store never silently overwritten; dictation proceeds vocabulary-off with warning | `broken_store` raised before mkstemp; daemon.py:3654-3669 | V | test_vocabulary_store.py::test_broken_store_raises_and_file_untouched + ::test_broken_store_add_refused_before_write + ::test_broken_store_error_never_embeds_file_content; test_voicectl_vocab.py::test_broken_store_exit_1_file_untouched; daemon half CITED (not re-tested here): test_daemon_vocab.py::test_broken_store_arms_with_one_code_warning (closed P1.M1.T2.S1; row was '?'; tests existed, uncited) |

Defects (Save locally; apply on the next start): none — interfaces unchanged.

## Recognition and delivery contract

| PRD sentence | Code | State | Test |
|---|---|---|---|
| bounded preferred terms on BOTH partial and final decoding (hotwords) | recorder_host.py:1601-1673; prompt_engine.py:475 | V | test_prompt_engine, test_daemon_vocab + test_recorder_host.py::test_child_prime_hotwords_aggregate_across_both_lanes (added P1.M1.T3.S1) |
| soft hints; coexist with editor seed + rolling context; no pre-caret capture | `_fit_hotwords` prompt_engine.py:290 (joint budget with seed) | V (code) | test_seed_plus_hints_never_exceed_the_prompt_budget; test_hints_never_clip_the_editor_seed; test_rolling_context_with_hints_stays_within_the_joint_budget (closed P1.M1.T3.S1) |
| profile terms prioritized under tight budget; omissions discoverable | `_fit_hotwords` own-first; `hotwords_omitted` COUNT | V | test_hints_fit_drops_inherited_first_and_reports_omitted; test_hint_cap_bounds_hints_without_a_seed; test_own_profile_hints_ride_before_inherited_on_the_wire (closed P1.M1.T3.S1) |
| hints unavailable → dictation + corrections keep working | `_supports_hotwords` :270 → `hotwords_state='unavailable'` | V (code) | test_unavailable_model_omits_kwarg_and_dictation_continues; test_unavailable_hotwords_keep_dictation_and_instead_of_corrections_working (closed P1.M1.T3.S1) |
| `--instead-of`: literal, case-insensitive WHOLE word/phrase, not substring | `correct` :562, `_is_word_char` :557 | V | test_vocabulary_correct |
| preserve punctuation; exact configured spelling/casing | `correct` | V | test_vocabulary_correct |
| term with a correction also normalizes case variants of itself | self-rule in `compile_rules` :195 | V | test_vocabulary_store |
| longest match at a position; replace once; no chaining; reject conflicts in one list | `correct`, `conflict` code | V | test_vocabulary_correct — per case D; daemon-level test_overlapping_phrases_longest_match_once_no_extra_revision (closed P1.M1.T3.S2) |
| partial: only after the full match has a known right boundary | `right_closed=False` at daemon.py:2779 | V | test_daemon_vocab_partial |
| final: utterance end is a boundary | `_apply_vocabulary` right_closed=True, daemon.py:3045 | V | test_daemon_vocab_final |
| compare against the text actually displayed when revising a live tail | correct BEFORE the diff (daemon.py:2744-2752 docstring) | V | test_streaming_vocab_casing |
| continuation casing guards do not undo preferred casing | textproc.py:85-119, `_sync_preferred_terms` daemon.py:3024 | V | test_streaming_vocab_casing |
| same corrected final for stream, block, native offers, feedback, recovery | `_apply_vocabulary` at both acceptance points (daemon.py:2333, :4158) | V (code) | test_daemon_vocab_final, test_native_vocab_profile (block pinned: test_block_final_is_corrected_and_typed); no extra revisions beyond the pending tail: test_boundary_correction_is_one_minimal_edit_then_pure_extension + the overlapping test (closed P1.M1.T3.S2) |
| keep filter / minimal-edit / cancel / stop / pinned-target guarantees | `correct` never called on stop/drain/cancel | V (docstring) | D (test_rejected_finals_are_never_corrected, test_cancelled_final_is_dropped_not_corrected, test_immediate_stop_never_rewrites_the_displayed_tail, test_min_chars_reject_is_not_rescued_by_vocabulary, test_min_chars_reject_with_a_longer_term_is_not_rescued, test_rejected_final_containing_a_term_is_not_resurrected, test_rejected_final_with_term_on_native_route_is_filtered_not_retained, test_reject_is_decided_on_heard_not_on_the_corrected_term (closed P1.M1.T3.S2)) |
| vocabulary entries and editor seeds are not logged | counts/codes only | V (code) | test_hint_text_never_reaches_logs_or_result_repr; test_hint_and_seed_markers_never_reach_status_replies_or_logs (closed P1.M1.T3.S1) |

Defect closed in P1.M1.T3.S1: `set_prompt` now reserves hint room (joint overflow on the rolling path).

## T11b named inputs

| Input | Suite | State |
|---|---|---|
| `Hyperland` → configured term | test_vocabulary_correct | D (passing suite) |
| incomplete live phrase (`Hyperlan`) never rewritten | test_daemon_vocab_partial | D |
| neighbor `Hyperlander` untouched (no substring) | test_vocabulary_correct | D |
| overlapping + Unicode phrases | test_vocabulary_correct, test_daemon_vocab_partial | D (daemon-level: test_overlapping_phrases_longest_match_once_no_extra_revision, test_unicode_accented_phrase_corrects_on_the_partial — closed P1.M1.T3.S2) |
| rejected / cancelled finals | test_daemon_vocab_final | D (cancelled: test_cancelled_final_is_dropped_not_corrected; rejected-with-term: test_rejected_final_containing_a_term_is_not_resurrected, test_rejected_final_with_term_on_native_route_is_filtered_not_retained, test_reject_is_decided_on_heard_not_on_the_corrected_term — closed P1.M1.T3.S2) |
| terms/seeds absent from logs and status metadata | test_daemon_vocab_hints.py::test_hint_and_seed_markers_never_reach_status_replies_or_logs | V (closed P1.M1.T3.S1) |

Audit P1.M1.T3.S2 (HEAD fc0c71a): corrections path has NO source defect; 9/12 inputs were pinned, the remaining 3 (rejected-with-term, overlapping on a partial, Unicode on a partial) closed here.

## T11a "same choice from each adapter"

Shared vectors exist: `integrations/pi/test/protocol.test.ts`, `integrations/neovim/tests/vectors.lua`,
`tests/test_editor_protocol_vectors.py`. Whether they carry the three selection cases
(`default` / `off` / named) identically for both adapters: **?** (P1.M1.T4.S1).

### P1.M1.T4.S1 record (2026-12-16) — G5 daemon-side finding + adapter-parity closure

| Clause | Finding | Disposition |
|---|---|---|
| "an in-editor status line shows the ACTIVE profile the daemon reports" | adapters show the REQUESTED profile; the v1 `listening` frame (`_EVENT_KEYS["listening"]`) carries no `vocabulary_profile`, so the daemon-resolved value (e.g. what `default` resolved to, or a store-fallback "off" on a broken store) is not visible in-editor. | daemon-side wire gap — record only; candidate for a v2 frame field. Not patched in T4.S1 (closed schema). |

T4.S1 closure: adapter parity (default|off|named) proven via editor_v1.json + Pi/Neovim tests;
the "?" at :52/:112 is resolved for the adapter side.

## T11c

| Clause | Tooling | Evidence |
|---|---|---|
| hints off vs on, corrections disabled; term accuracy / unwanted substitutions / partial+final latency separately | `tools/asr-lab/t11c_replay.py` (pinned 12-utterance set) | **NOT RUN (gpu_busy)** |
| "Confirm a recurring alias yields the exact final spelling with corrections enabled" | **none** — harness docstring scopes corrections out | none |
| "Record unverified environments as such" | exit 3 + reason record | satisfied by design |

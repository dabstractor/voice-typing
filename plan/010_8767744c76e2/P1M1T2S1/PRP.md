# PRP — P1.M1.T2.S1: Sentence-to-test matrix for the store and vocab CLI; close unpinned contracts

## Goal

**Feature Goal**: Complete the **store + CLI half** of `plan/010_8767744c76e2/architecture/t11_coverage_matrix.md` (sentence → test name) for PRD §4.11, replacing every `?` in the "Common workflow", "Manage and undo", "Use the right list", and "Save locally; apply on the next start" tables with a named, **verified** asserting test — and for every sentence with **no** asserting test, add one (failing test first). The contract listed nine "most likely unpinned" candidates (a)–(i); **verification at HEAD shows seven are already pinned** (a, c, d, f, g, h, i). Only **two are genuinely open**: (b) `voicectl toggle --vocab NAME` while a generic session is LISTENING still stops it — the override is for arming only; and (e)'s second half — `use` **repairs** a dangling saved selection (the first half, dangling → default list, is pinned). Fixes are confined to `voice_typing/vocabulary.py` and `voice_typing/ctl.py`; the interfaces consumed by P1.M1.T3.S1/S2 (`correct`, `compile_rules`, `EffectiveVocabulary.hints/.rules`) stay byte-identical.

**Deliverable** (three files):
1. `plan/010_8767744c76e2/architecture/t11_coverage_matrix.md` — the store/CLI tables completed: every `?` row gets `test_<name>` (from the verified list below) or a new test name; a "Closed in P1.M1.T2.S1" note per added test; a defect column entry ("none — interface unchanged") if a fix was needed.
2. `tests/test_voicectl.py` — **two new tests**: (b) `toggle --vocab linux` against a real `ControlServer` + a locally-defined kwarg-recording `_KwargStub(_StubDaemon)` (copy of the NESTED class at :1411-1418) that is **already LISTENING** → exit 0, the stub records `['start','toggle']` and ends NOT listening, the arm kwarg `{'vocab': 'linux'}` rode the wire, stdout `listening: off`; and (L50) `voicectl status` renders the vocabulary line but **never a store entry** (`vocabulary: linux · hints 2 applied, 0 omitted` present; the stored term absent).
3. `tests/test_vocabulary_store.py` — **one new test** for (e): after a dangling saved selection, `use("default")` repairs the persisted `selected` to `"default"` (changed=True) and `selection()` returns `"default"`; `use("ghost")` still raises `unknown_profile` (no repair by accident); a subsequent `effective()` returns the default list with `profile=="default"`.

**Success Definition**:
- (a) Every row of the four store/CLI tables in `t11_coverage_matrix.md` (L10-53) has a Test cell with a named, existing test; **zero bare `| ? |` Test cells remain in L10-53** (7 at HEAD: L22, L23, L24, L26, L39, L50, L52). The ONE mixed cell `test_native_vocab_profile; adapters ?` at **L37** ("Pi and Neovim expose optional `vocabulary_profile`"; find it by `grep 'adapters ?'`) is **explicitly out of scope here** — its adapter half is owned by P1.M1.T4.S1 (adapter parity via shared vectors) and is left in place with a scoped note `adapters ? → P1.M1.T4.S1`; it is not a bare `?` and is not counted. The T11b/T11c tables (L54+) are left byte-identical (P1.M1.T3 / P1.M2 own them).
- (b) `tests/test_voicectl.py::test_vocab_toggle_overrides_only_arming_and_still_stops_a_listening_session` passes: the override rides the wire but the toggle still flips a LISTENING generic session OFF.
- (b2) `tests/test_voicectl.py::test_status_renders_vocabulary_line_but_never_store_entries` passes (closes matrix row L50).
- (c) `tests/test_vocabulary_store.py::test_use_repairs_a_dangling_saved_selection` passes.
- (d) Both new tests were written FIRST and observed RED/absent → GREEN (record the before-state in the matrix note).
- (e) `timeout 300 .venv/bin/python -m pytest tests/test_vocabulary_store.py tests/test_vocabulary_correct.py tests/test_voicectl_vocab.py tests/test_voicectl.py -q` → all green (111 + new).
- (f) `git diff --name-only` == `t11_coverage_matrix.md` + the two test files, **plus** `vocabulary.py`/`ctl.py` ONLY if a defect forced a fix (then stated in the matrix). No interface change to `correct`/`compile_rules`/`EffectiveVocabulary`.
- (g) README.md 'Personal vocabulary' + the `--help` epilog are edited ONLY if a fix changed CLI output/exit codes/store behavior (none expected).

## User Persona

**Target User**: The P1.M1.T3.S1/S2 implementers (T11b hints/corrections) who must be able to trust the store/CLI substrate is fully pinned; and the acceptance-#15 reader who needs the matrix to be a complete, non-`?` audit trail.

**Use Case**: A future edit to `ctl.py`'s `--vocab` handling or `VocabularyStore.use` is checked against a complete sentence→test matrix; any regression fails a named test rather than slipping through an unenumerated sentence.

**Pain Points**: The breakdown research left sentence-level coverage un-enumerated ("? per case"); two real sentences had no asserting test at all — (b) a toggle with `--vocab` while listening could accidentally *re-arm with a profile instead of stopping*, and (e) a dangling selection could persist forever with `use` unable to repair it.

## Why

- **T11a mandates it**: "Verify persistence, profile precedence (default, named, per-start override, off) … and unchanged behavior with no vocabulary" — a matrix with `?` is not a verification.
- **The contract's own instruction**: "Most likely unpinned — **verify each**, add only what is missing." Verification at HEAD (2026-12, 111 passing tests across the three suites) found 7 of 9 already pinned; adding redundant tests would be churn, and *not* recording which tests pin which sentence would leave the matrix useless.
- **(b) is a real behavioral contract** (PRD: "Toggling an active generic session off still stops it; the override is for arming only"). No test starts a session LISTENING and toggles with `--vocab`; the existing `test_vocab_accepted_on_all_six_arm_commands` only checks the wire field with a fake sender (never a live server, never a listening state).
- **(e) is a real repair path**: `_resolve_vocab` already treats a dangling selection as `unavailable` at arm (daemon.py:3619-3677); the PRD says `use` "chooses it for future starts" — a user stuck on a ghost profile must be able to `use default` to get unstuck. The first half (dangling → default list) is pinned (`test_dangling_saved_selection_resolves_to_default`); the repair half is not.
- **Scope discipline**: the daemon arm-path rows (broken-store warning, explicit-wins, off-no-read) are already pinned in `tests/test_daemon_vocab.py` and are only *cited* here — not re-tested. T11b/T11c tables belong to P1.M1.T3 / P1.M2.

## What

Verify + transcribe the matrix; add exactly two tests; fix only if a test exposes a defect.

### The verified matrix (store/CLI rows → pinning tests at HEAD)

| Contract item | Sentence | Status at HEAD | Pinning test (verified by name + body) |
|---|---|---|---|
| (a) | two real processes racing `add`; last writer re-reads inside the lock; neither lost | **PINNED** | `test_vocabulary_store.py::test_concurrent_adds_no_loss` — uses `multiprocessing.get_context("spawn")`, 2 workers × 25 adds, asserts the exact term set |
| (c) | broken store → `add/remove/use` fail `broken_store`, exit 1, file byte-identical; daemon arm proceeds vocabulary-off with warning | **PINNED** | `test_vocabulary_store.py::test_broken_store_raises_and_file_untouched`, `::test_broken_store_add_refused_before_write`, `::test_broken_store_error_never_embeds_file_content`; `test_voicectl_vocab.py::test_broken_store_exit_1_file_untouched`; `test_daemon_vocab.py::test_broken_store_arms_with_one_code_warning` (asserts `out.ok`, `reason=="broken_store"`, EXACTLY one warning) |
| (d) | `list --profile NAME` marks inherited vs own | **PINNED** | `test_vocabulary_store.py::test_listing_marks_inherited`, `::test_precedence_named_adds_and_marks_inherited`; `test_voicectl_vocab.py::test_profile_autocreate_and_inherited_listing` |
| (e₁) | dangling saved selection resolves to the default list | **PINNED** | `test_vocabulary_store.py::test_dangling_saved_selection_resolves_to_default` (asserts `selection()=="ghost"`, `effective().profile=="default"`, hints == default) |
| (e₂) | `use` **repairs** a dangling selection | **OPEN → add** | NEW `test_use_repairs_a_dangling_saved_selection` |
| (f) | `vocab --help` prints the common workflow | **PINNED** | `test_voicectl_vocab.py::test_vocab_help_exits_0_with_workflow` (SystemExit 0; "workflow:", "instead-of", "NAME\|default\|off"), `::test_top_level_help_mentions_vocab` |
| (g) | `add` idempotent on repeat, reports `unchanged` | **PINNED** | `test_vocabulary_store.py::test_add_idempotent_bare`, `::test_add_idempotent_pair_and_casefold`; `test_voicectl_vocab.py::test_idempotent_ops_report_unchanged` (exact `"unchanged: hyprland in profile default\n"`) |
| (h) | named profile overrides a default term's implicit self-rule; a store built from valid CLI commands always compiles (BUG-003) | **PINNED** | `test_vocabulary_store.py::test_profile_claim_retires_default_term_self_rule`, `::test_profile_term_name_claims_default_explicit_heard`, `::test_casefold_equal_terms_in_both_lists_compile`, `::test_add_refuses_a_self_rule_collision_at_add_time`, `::test_add_refuses_a_profile_self_rule_vs_explicit_heard`, `::test_add_still_allows_a_bare_profile_term_that_claims_nothing` |
| (i) | unknown explicit profile exits 64 before any socket I/O | **PINNED** | `test_voicectl.py::test_vocab_unknown_profile_is_64_before_any_io` (both send paths boomed; 64 never 2), `::test_vocab_flag_on_non_arm_commands_is_64_without_store_read`, `::test_vocab_missing_value_is_64` |
| (b) | `toggle --vocab NAME` while LISTENING still stops it | **OPEN → add** | NEW `test_vocab_toggle_overrides_only_arming_and_still_stops_a_listening_session` |

Remaining `?` rows in the four tables (verified, the 7 bare `| ? |` cells at HEAD): L22 `vocab --help shows the common workflow` → (f); L23 `add accepts word or quoted phrase; safe to repeat` → `test_add_idempotent_bare` + `test_whitespace_collapsed_and_stripped` + `test_bad_term_raises_invalid_term`; L24 `another --instead-of extends the same entry` → `test_add_idempotent_pair_and_casefold` (append path) — **verify** it asserts a second distinct heard is appended (changed=True); if it only asserts idempotence, add a 3-line case to that test; L26 `add/remove confirm change + applies on next start` → `test_idempotent_ops_report_unchanged` (exact strings) + `test_t11a_workflow`; L39 `toggling an active generic session off still stops it` → (b) NEW; L50 **`status` does not print vocabulary entries; listing is explicit** → NEW `test_status_renders_vocabulary_line_but_never_store_entries` (no existing test pins the RENDERED text: `test_daemon_vocab.py::test_status_armed_vs_idle` only asserts the snapshot dict); L52 `broken store never silently overwritten; dictation proceeds vocabulary-off with warning` → (c) tests. The L37 cell (Test column `test_native_vocab_profile; adapters ?`) is the adapter-parity half → P1.M1.T4.S1 (scoped note, out of scope here). Also: `atomic writes` → `test_write_is_newline_terminated_and_indent2` + `test_persistence_roundtrip` (verify "atomic" = mkstemp+os.replace is asserted or at least exercised; if not, add an assertion that `_atomic_write` replaces via `os.replace` using monkeypatch).

### Success Criteria

- [ ] The four store/CLI tables in `t11_coverage_matrix.md` have zero `?`; each row names a test that exists after this subtask.
- [ ] NEW `test_vocab_toggle_overrides_only_arming_and_still_stops_a_listening_session` passes (real ControlServer + `_StubDaemon` started LISTENING via `start()`, then `toggle --vocab linux` → stub records `toggle`, `is_listening()` False, wire `{"cmd":"toggle","vocab":"linux"}`, exit 0, stdout `listening: off`).
- [ ] NEW `test_use_repairs_a_dangling_saved_selection` passes (dangling `ghost` → `use("default")` → `changed=True`, on-disk `selected=="default"`, `selection()=="default"`, `effective().profile=="default"`; `use("ghost")` → `unknown_profile`, file untouched).
- [ ] Both were RED/absent before (recorded in the matrix note).
- [ ] `timeout 300 .venv/bin/python -m pytest tests/test_vocabulary_store.py tests/test_vocabulary_correct.py tests/test_voicectl_vocab.py tests/test_voicectl.py -q` → all green.
- [ ] `correct` / `compile_rules` / `EffectiveVocabulary.hints/.rules` signatures and semantics unchanged (diff shows no edit to them; if `use()` needed a fix, it is confined to `use()` and stated in the matrix).
- [ ] Diff ⊆ {`t11_coverage_matrix.md`, `tests/test_voicectl.py`, `tests/test_vocabulary_store.py`} (+ `vocabulary.py`/`ctl.py`/README/epilog ONLY on a proven defect).

## All Needed Context

### Context Completeness Check

_Pass._ Every "already pinned" claim above was verified at HEAD by reading the test name AND body (the concurrent test really spawns processes; the broken-store CLI test really checks exit 1 + byte-identical; the 64 test really booms both send paths). The two open items were verified absent by grep across all voicectl/daemon/store suites. The exact fakes needed for (b) (`_StubDaemon`, `ControlServer`, `_server_for`, `xdg_store`, the `--vocab` wire path) and the exact `use()` body for (e) are read verbatim below. Hermetic: no mic, no CUDA, no real daemon.

### Documentation & References

```yaml
- docfile: plan/010_8767744c76e2/architecture/t11_coverage_matrix.md
  why: THE deliverable (store/CLI half). 97 lines at HEAD 62ac79a; the four store/CLI tables
       ("Common workflow" L10, "Manage and undo" L18, "Use the right list" L29, "Save locally;
       apply on the next start" L42) carry `?` in their Test column. Leave "T11b named inputs"
       (L74), "T11a same choice from each adapter" (L85), "T11c" (L91) untouched.
  critical: "This PRP's verified-matrix table above is the source for the transcriptions — but
            RE-RUN the suite first (111 passed expected) so the recorded numbers are live."

- file: voice_typing/vocabulary.py
  why: use() :505-517 — `_write_lock` → `_read_strict` (broken_store before any write) →
        `unknown_profile` unless name in ("default","off") or in profiles → `changed =
        data["selected"] != name_n` → `_atomic_write` if changed. This ALREADY repairs a dangling
        selection (selected "ghost" → use("default") → changed=True → written). So (e₂) is a
        MISSING TEST, not a missing behavior — the test should pass first run; if it does not,
        the defect is in use() and the fix is confined to it.
        listing() :374-394 (own first, inherited=True for default-only, claimed heards removed);
        add() :423-476 (idempotent setdefault semantics; BUG-003 prospective compile before
        write); _merge_profile_entries :240 → (merged, retired); compile_rules :195.
  pattern: "Read-only for this subtask unless the new (e₂) test is RED — then fix use() only."
  gotcha: "Do NOT 'improve' add/compile_rules/_merge_profile_entries — they are the T11b
          interfaces (P1.M1.T3.S1/S2 consume them) and are already pinned by 6 BUG-003 tests."

- file: voice_typing/ctl.py
  why: --vocab :714; _VOCAB_ARM_COMMANDS :746 (the six arm commands incl. toggle);
        _validate_vocab_choice :751-777 (store checked BEFORE socket I/O; unknown → 64;
        broken/io → 1; never 2); main(): :1053 pairing guard, :1077 validation, :1148
        `extra["vocab"] = args.vocab` → the request rides `_send_command_with_loading_hint`.
        The toggle command itself is sent as cmd "toggle" with the vocab field; the DAEMON decides
        arm-vs-stop. So (b) is a CLI/wire contract: the CLI must send toggle (not start) even with
        --vocab, and the daemon's toggle flips a listening session OFF regardless of the field.
  critical: "The stub daemon's toggle() flips _listening — that is the observable for (b). No
            ctl.py change is expected; a RED (b) test means the CLI is translating toggle+vocab
            into a re-arm — fix in ctl.py only and note it."

- file: tests/test_voicectl.py
  why: The fakes for (b): _StubDaemon :195-225 (toggle() flips _listening; status_snapshot);
        _server_for(stub, monkeypatch, tmp_path) :398-402 builds a real ControlServer on a
        tmp socket; the `xdg_store` fixture (used by test_vocab_accepted_on_all_six_arm_commands
        :1222-1248, which is the fake-sender twin of the new test — mirror its assertions on
        wire/extra but through the LIVE server). _STATUS_ON :34.
  pattern: "stub = _KwargStub()  # NOT importable — it is NESTED in test_main_vocab_real_round_trip_records_the_kwarg
            (:1411-1418); define it locally in the new test (copy the 6-line class) or hoist it to module
            level right after _StubDaemon (:195) and point :1406 at it. srv, _sock = _server_for(stub, monkeypatch, tmp_path)  # TUPLE;
            ctl.main(['start']) → listening; ctl.main(['toggle','--vocab','linux']) → stub.calls
            == ['start','toggle'], not stub.is_listening(), stub.arm_kwargs == [{'vocab':'linux'}];
            finally srv.stop(). XDG_RUNTIME_DIR is already set by _server_for — no socket-path monkeypatch."
  gotcha: "The ControlServer thread dispatches on a worker thread — use the existing
          _server_for + the pattern the round-trip tests already use for cleanup (srv.stop())."

- file: tests/test_vocabulary_store.py
  why: test_dangling_saved_selection_resolves_to_default :241-249 writes
        {"version":1,"selected":"ghost","profiles":{"default":{"foo":[]}}} — reuse that exact
        fixture shape for the new (e₂) test; `use("ghost")` → unknown_profile is pinned at :501
        (test_use_unknown_profile_raises) — the new test asserts the SAME raise but adds that the
        file is byte-identical afterwards.
  pattern: "s = VocabularyStore(p) after writing the dangling doc; r = s.use('default');
            assert r.changed is True; re-read the JSON: selected == 'default'; s.selection()
            == 'default'; s.effective().profile == 'default'."

- docfile: plan/010_8767744c76e2/P1M1T1S3/PRP.md
  why: The PARALLEL item (three CI legs run locally) — it RUNS tests, changes no source/test
        files. No overlap. Its result is a useful sanity check that the 111-green baseline holds.
```

### Current / Desired tree

```bash
plan/010_8767744c76e2/architecture/t11_coverage_matrix.md   # ← EDIT: complete the 4 store/CLI tables (zero '?'), add "Closed in P1.M1.T2.S1" notes
tests/test_voicectl.py        # ← EDIT: +test_vocab_toggle_overrides_only_arming_and_still_stops_a_listening_session  (b)
tests/test_vocabulary_store.py # ← EDIT: +test_use_repairs_a_dangling_saved_selection  (e₂); possibly +3 lines to the "extends the same entry" test
# vocabulary.py / ctl.py — read-only unless a new test is RED (fix confined, stated in the matrix)
# README.md:509-560 / ctl.py:789 epilog — only if a fix changed output/exit codes/store behavior (none expected)
# tests/test_daemon_vocab.py, test_vocabulary_correct.py, T11b/T11c matrix tables — untouched (P1.M1.T3 / P1.M2)
```

### Known Gotchas

```python
# CRITICAL #1 — VERIFY, DON'T DUPLICATE. 7 of the 9 contract candidates are already pinned
# (table above). Adding near-copy tests for them is churn and dilutes the matrix. The only NEW
# tests are (b) and (e₂) (+ the tiny "extends the same entry" and "atomic replace" assertions
# IF the existing tests don't already cover them — check the bodies first).

# CRITICAL #2 — (b) MUST GO THROUGH A LIVE ControlServer, NOT a fake sender. The sentence is
# "toggling an active generic session off still stops it" — only a real dispatch to a stub
# daemon that is LISTENING proves the wire cmd is "toggle" (not a re-arm) AND that the daemon
# flips it OFF. The fake-sender twin (test_vocab_accepted_on_all_six_arm_commands) proves the
# field but not the stop. Assert ALL of: exit 0, stub.is_listening() False, 'toggle' in
# stub.calls, wire cmd "toggle", extra {"vocab":"linux"}, stdout "listening: off".

# CRITICAL #3 — (e₂) IS EXPECTED GREEN FIRST RUN. use() already writes when selected != name.
# If it is RED, the defect is in use() — fix ONLY use() and record it in the matrix ("defect:
# use() did not persist a repair of a dangling selection — fixed in P1.M1.T2.S1"). Do not touch
# add/compile_rules/_merge_profile_entries/correct (T11b interfaces).

# CRITICAL #4 — TDD ORDER IS OBSERVABLE: write each new test FIRST, run it, record the
# observed before-state in the matrix note ("absent" for a new test = the row was '?'; if a fix
# was needed record RED→GREEN). Do not record a green state you did not observe.

# CRITICAL #5 — THE MATRIX IS THE DELIVERABLE. Every bare `| ? |` Test cell in L10-53 (7 at HEAD)
# must become a real test name that exists after this subtask. The ONE mixed cell at L37
# ('test_native_vocab_profile; adapters ?' — locate by `grep 'adapters ?'`) is NOT a bare '?' and is OUT OF SCOPE here — the
# adapter half belongs to P1.M1.T4.S1; leave it with the scoped note 'adapters ? → P1.M1.T4.S1'.
# Leave T11b/T11c tables (L54+) byte-identical.

# CRITICAL #8 — THE LIVE FAKES HAVE SHAPES; A STUB TypeError IS NEVER A ctl.py DEFECT.
# `_server_for(...)` returns a TUPLE (srv, socket_path) — unpack it. `ControlServer` dispatch
# calls `daemon.toggle(**arm_kwargs)` (daemon.py:6307) — the plain `_StubDaemon.toggle(self)` takes
# NO kwargs and would TypeError through the live server; use a kwarg-recording stub. NOTE:
# `_KwargStub` is NESTED inside test_main_vocab_real_round_trip_records_the_kwarg (:1411-1418) — it
# is NOT nameable at module scope; `stub = _KwargStub()` from a new top-level test raises NameError. A RED caused by AttributeError ('tuple' has no 'stop') or TypeError
# (unexpected kwarg), or NameError (`_KwargStub` used without defining/hoisting it) is a
# TEST-SHAPE defect — fix the test, never ctl.py. Only a RED where the
# stub recorded 'start' instead of 'toggle', or the session stayed listening, is a ctl.py defect.

# GOTCHA #6 — FULL PATHS + timeouts (AGENTS.md): `timeout 300 .venv/bin/python -m pytest
# <files> -q` (bash-tool ≥ 360). No mic/CUDA/real daemon; the voicectl suite spins a real
# ControlServer on a tmp socket (fast, hermetic). No ruff/mypy needed.
# GOTCHA #7 — BROKEN-STORE ROW (c): the matrix should cite BOTH the store/CLI tests AND
# test_daemon_vocab.py::test_broken_store_arms_with_one_code_warning (the "dictation proceeds
# vocabulary-off with warning" half) — cite, do not re-test here (daemon file is not in scope).
```

## Implementation Blueprint

### Data models and structure

None. No schema change; store schema stays `{version:1, selected, profiles}`. The only artifacts are tests + the matrix.

### Tasks

```yaml
Task 1: BASELINE + VERIFY — re-run the three suites; confirm the 7 pinned rows by test name+body
  - RUN: timeout 300 .venv/bin/python -m pytest tests/test_vocabulary_store.py tests/test_vocabulary_correct.py tests/test_voicectl_vocab.py -q  → 111 passed
  - RUN: timeout 300 .venv/bin/python -m pytest tests/test_voicectl.py -q -k "vocab"  → green
  - OPEN the bodies of: test_concurrent_adds_no_loss (spawn), test_broken_store_exit_1_file_untouched,
    test_vocab_unknown_profile_is_64_before_any_io, test_listing_marks_inherited,
    test_vocab_help_exits_0_with_workflow, test_idempotent_ops_report_unchanged,
    test_profile_claim_retires_default_term_self_rule, test_dangling_saved_selection_resolves_to_default,
    test_add_idempotent_pair_and_casefold (does it assert a SECOND distinct heard is appended
    with changed=True? if NOT, plan the 3-line extension), test_write_is_newline_terminated_and_indent2
    (does anything assert os.replace? if NOT, plan the monkeypatch assertion).
  - Confirm by grep that NO test starts a LISTENING stub then toggles with --vocab, and NO test
    calls use() after a dangling selection.

Task 2: TDD (b) — ADD tests/test_voicectl.py::test_vocab_toggle_overrides_only_arming_and_still_stops_a_listening_session
  - PLACE: right after `test_main_vocab_real_round_trip_records_the_kwarg` (:1405-1418) — the closest live-server twin (it does NOT start LISTENING and does NOT assert the stop, so (b) is genuinely open).
  - SHAPE (use the file's REAL fakes verbatim — `_server_for` returns a TUPLE; `_KwargStub` accepts the arm kwargs the ControlServer passes):
        def test_vocab_toggle_overrides_only_arming_and_still_stops_a_listening_session(
            monkeypatch, tmp_path, capsys, xdg_store
        ):
            """PRD §4.11: 'Toggling an active generic session off still stops it; the override
            is for arming only.' A LISTENING session + `toggle --vocab linux` must send cmd
            "toggle" (never a re-arm), the daemon flips it OFF, and the vocab kwarg rides the
            wire for the (not-taken) arming half. (P1.M1.T2.S1 / matrix row L39.)"""
            class _KwargStub(_StubDaemon):            # COPY of the nested class at :1411-1418 (not importable)
                def __init__(self):
                    super().__init__(); self.arm_kwargs = []
                def toggle(self, **kw):
                    self.arm_kwargs.append(kw); return super().toggle()
            stub = _KwargStub()                       # def toggle(self, **kw) — records kw
            srv, _sock = _server_for(stub, monkeypatch, tmp_path)   # TUPLE: (srv, socket_path)
            try:
                assert ctl.main(["start"]) == 0 and stub.is_listening()
                capsys.readouterr()
                assert ctl.main(["toggle", "--vocab", "linux"]) == 0
                assert stub.calls == ["start", "toggle"]   # toggle reached the daemon, NOT start
                assert not stub.is_listening()               # the LISTENING session was STOPPED
                assert stub.arm_kwargs == [{"vocab": "linux"}]   # the override rode the wire
                assert capsys.readouterr().out == "listening: off\n"
            finally:
                srv.stop()
  - NOTE: `_server_for` already sets `XDG_RUNTIME_DIR` to the tmp dir, so ctl resolves
    `<tmp>/voice-typing/control.sock` — NO `_default_control_socket_path` monkeypatch is needed
    (do not add one). The `_KwargStub` at :1411-1418 is NESTED in its test function — NOT
    importable; the SHAPE above defines it locally (copy the nested class verbatim; read :1411-1418
    first and match its exact attribute name). A NameError here is a test-shape defect (CRITICAL #8).
  - RUN it: expect GREEN (the CLI sends "toggle"; the stub flips OFF). If RED → the CLI is
    turning toggle+vocab into a re-arm → fix in ctl.py only; record RED→GREEN in the matrix.

Task 2b: TDD (L50) — ADD tests/test_voicectl.py::test_status_renders_vocabulary_line_but_never_store_entries
  - PLACE: right after the (b) test.
  - SHAPE (format_result is the renderer at ctl.py:330-348; drive it through main with a fake
    sender so the exact stdout is asserted):
        def test_status_renders_vocabulary_line_but_never_store_entries(monkeypatch, capsys, xdg_store):
            """PRD §4.11: 'status … shows the active profile … plus whether word hints are
            unavailable or some did not fit. It does not print vocabulary entries; listing them
            is explicit.' (matrix row L50; P1.M1.T2.S1.)"""
            ctl.default_store().add("systemd")                    # ctl.default_store resolves XDG at CALL time
            ctl.default_store().add("systemd", "System D")            # (same seam xdg_store uses, :1212)
            reply = {**_STATUS_ON, "vocabulary_profile": "linux",
                     "vocabulary_hints": {"state": "ok", "applied": 2, "omitted": 0}}
            monkeypatch.setattr(ctl, "send_command", lambda *a, **k: dict(reply))
            assert ctl.main(["status"]) == 0
            out = capsys.readouterr().out
            assert "vocabulary: linux · hints 2 applied, 0 omitted" in out
            assert "systemd" not in out and "System D" not in out   # NEVER a store entry
  - RUN it: expect GREEN (the renderer only reads the profile + hint counts). If RED, the defect
    is a renderer printing entries → fix in ctl.py's status block only; record it.
  - NOTE: `xdg_store` is the file's existing fixture pointing the store at a tmp XDG dir (used by
    test_vocab_accepted_on_all_six_arm_commands) — reuse it. Use `ctl.default_store()` (the seam
    the fixture itself uses, :1212) or `vocabulary.default_store()` (imported at :1198 as
    `vocabulary`) — NOT `vocabulary_mod` (no such alias in this file).

Task 3: TDD (e₂) — ADD tests/test_vocabulary_store.py::test_use_repairs_a_dangling_saved_selection
  (unchanged from the contract: reuse the exact dangling-doc fixture at :241-249; expect GREEN
  first run; a RED means a use()-only defect — fix use() only, record RED→GREEN)
  - PLACE: right after test_dangling_saved_selection_resolves_to_default (:249).
  - SHAPE:
        def test_use_repairs_a_dangling_saved_selection(tmp_path):
            """PRD §4.11: `use default` 'returns to the default list' — and must REPAIR a
            persisted dangling selection (daemon treats it as 'unavailable' at arm). The first
            half (dangling → default list) is pinned above; this pins the repair. (P1.M1.T2.S1.)"""
            p = tmp_path / "vocab.json"
            p.write_text(json.dumps({"version": 1, "selected": "ghost",
                                     "profiles": {"default": {"foo": []}}}), encoding="utf-8")
            s = VocabularyStore(p)
            assert s.effective().profile == "default"          # dangling half (pinned above)
            r = s.use("default")
            assert r.changed is True and r.profile == "default"
            assert json.loads(p.read_text(encoding="utf-8"))["selected"] == "default"
            assert s.selection() == "default"
            assert s.effective().profile == "default" and s.effective().hints == ["foo"]
            # an unknown name never repairs by accident, and leaves the file byte-identical:
            before = p.read_bytes()
            with pytest.raises(VocabularyError) as ei:
                s.use("ghost")
            assert ei.value.code == "unknown_profile" and p.read_bytes() == before
  - RUN it: expect GREEN first run (use() already writes on change). If RED → fix use() only;
    record RED→GREEN in the matrix. (Also apply the two tiny conditional extensions from Task 1
    — "second distinct heard appended" and "os.replace used" — ONLY if the bodies lacked them.)

Task 4: COMPLETE THE MATRIX — edit plan/010_8767744c76e2/architecture/t11_coverage_matrix.md
  - Replace the 7 bare `| ? |` Test cells in L10-53 (L22, L23, L24, L26, L39, L50, L52) with the
    verified test name(s) from the table in this PRP's What section (re-verified in Task 1). For
    the THREE new tests (b, L50, e₂) add "(closed P1.M1.T2.S1)" and a one-line before-state
    ("row was '?'; test absent" / or "RED→GREEN: <defect>" if a fix was needed). For the mixed
    L37 cell (Test column reads `test_native_vocab_profile; adapters ?`; `grep 'adapters ?'`) — LEAVE IT, appending the scoped note
    `adapters ? → P1.M1.T4.S1 (adapter parity; out of scope here)`. Add a "Defects" line per
    table: "none — interfaces unchanged" unless Task 2/2b/3 fixed something.
  - DO NOT touch the T11b / adapter / T11c tables (P1.M1.T3 / P1.M2 own them). Do not change
    the header's HEAD hash note; add a dated sub-note "store/CLI half completed P1.M1.T2.S1".

Task 5: VALIDATE (Loop). Commit msg if asked: "P1.M1.T2.S1: T11a store/CLI coverage matrix
  complete; pin toggle+--vocab-still-stops and use()-repairs-dangling (tests only)".
```

### Integration Points

```yaml
DOWNSTREAM — P1.M1.T3.S1/S2 (T11b hints + corrections): consume correct()/compile_rules/
  EffectiveVocabulary UNCHANGED — this subtask edits no interface (a use()-only fix, if any,
  is not on their path). They own the T11b matrix tables.
DOWNSTREAM — P1.M2.T3.S1 (acceptance-#15 claim gate): cites the completed matrix as the T11a
  evidence ("T11a–b must pass").
UPSTREAM — P1.M1.T1.S1/S2/S3 (baseline, lint, CI legs): provide the 111-green + voicectl-green
  baseline this subtask re-verifies; S3 (parallel) runs suites only — no file overlap.
UNCHANGED: daemon.py (its broken-store/explicit-wins/off rows are already pinned in
  test_daemon_vocab.py — cited only), README/epilog (unless a fix changes behavior).
```

## Validation Loop

> No pipeline checks are configured (no .prd/checks.json); the orchestrator's post-exit gate is the required check. The foreground checks below are the implementing agent's own loop.

```bash
cd /home/dustin/projects/voice-typing
# L1 baseline (before edits): the three suites + voicectl vocab subset are green
timeout 300 .venv/bin/python -m pytest tests/test_vocabulary_store.py tests/test_vocabulary_correct.py tests/test_voicectl_vocab.py -q 2>&1 | tail -1   # 111 passed
timeout 300 .venv/bin/python -m pytest tests/test_voicectl.py -q -k vocab 2>&1 | tail -1                       # green
# L2 the two new tests (after writing them; TDD — record the observed before-state first)
timeout 300 .venv/bin/python -m pytest tests/test_voicectl.py::test_vocab_toggle_overrides_only_arming_and_still_stops_a_listening_session -q 2>&1 | tail -2
timeout 300 .venv/bin/python -m pytest tests/test_vocabulary_store.py::test_use_repairs_a_dangling_saved_selection -q 2>&1 | tail -2
# L3 the contract's verbatim gate (all four suites green, 111 + new)
timeout 300 .venv/bin/python -m pytest tests/test_vocabulary_store.py tests/test_vocabulary_correct.py tests/test_voicectl_vocab.py tests/test_voicectl.py -q 2>&1 | tail -1
# L4 matrix + scope (the check MUST be able to fail: 7 bare '?' cells exist at HEAD)
sed -n '10,53p' plan/010_8767744c76e2/architecture/t11_coverage_matrix.md | grep -cE '\| \? \|'   # expect 0 (7 at HEAD)
# prove the T11b/adapter/T11c tables are byte-identical to the pre-edit copy:
git show HEAD:plan/010_8767744c76e2/architecture/t11_coverage_matrix.md | sed -n '54,$p' > /tmp/m_tail_before.txt
sed -n '54,$p' plan/010_8767744c76e2/architecture/t11_coverage_matrix.md | diff - /tmp/m_tail_before.txt && echo "L4 PASS: L54+ unchanged"; rm -f /tmp/m_tail_before.txt
git diff --name-only | grep -vE 't11_coverage_matrix.md|tests/test_voicectl.py|tests/test_vocabulary_store.py' && echo "L4 CHECK: extra file changed (justify: a proven fix)" || echo "L4 PASS: 3 files only"
git diff --quiet voice_typing/vocabulary.py voice_typing/ctl.py && echo "L4 PASS: no source change (interfaces intact)" || git diff voice_typing/vocabulary.py voice_typing/ctl.py | grep -E '^[-+].*(def correct|def compile_rules|class EffectiveVocabulary|def hints|def rules)' && echo "L4 FAIL: T11b interface touched" || echo "L4 PASS: source fix confined (not an interface)"
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: 111 passed on the three suites; voicectl `-k vocab` green (baseline re-verified live).
- [ ] L2: both new tests pass; before-state recorded (absent / RED→GREEN) in the matrix note.
- [ ] L3: all four suites green (`test_vocabulary_store` + `test_vocabulary_correct` + `test_voicectl_vocab` + `test_voicectl`).
- [ ] L4: `sed -n '10,53p' … | grep -cE '\| \? \|'` == 0 (7 at HEAD); L37's 'adapters ?' left with the scoped note; L54+ byte-identical (diff); diff ⊆ the 3 files (source only on a proven, confined fix); no T11b interface touched.

### Feature Validation
- [ ] (b) LISTENING `_KwargStub` + `toggle --vocab linux` → `stub.calls == ['start','toggle']`, `not stub.is_listening()`, `arm_kwargs == [{'vocab':'linux'}]`, exit 0, `listening: off`.
- [ ] (L50) `status` stdout contains `vocabulary: linux · hints 2 applied, 0 omitted` and NOT the stored term/heard.
- [ ] (e₂) dangling `ghost` → `use("default")` persists the repair; `use("ghost")` → `unknown_profile`, file byte-identical.
- [ ] (a)(c)(d)(f)(g)(h)(i) cited to existing, body-verified tests — not duplicated.
- [ ] "extends the same entry" / "atomic write" rows: existing body asserted it, or the minimal extension was added.

### Code Quality Validation
- [ ] New tests mirror the file's established fakes (`_StubDaemon`/`_server_for`/`xdg_store`; the dangling-doc fixture shape).
- [ ] Every new test docstring cites the PRD sentence + the matrix row + P1.M1.T2.S1.
- [ ] Matrix rows cite file::test (primary + et al. where several apply); T11b/T11c tables untouched.

### Scope Boundary Validation
- [ ] `correct`/`compile_rules`/`EffectiveVocabulary` unchanged; any `use()` fix confined and stated.
- [ ] daemon.py, test_daemon_vocab.py, test_vocabulary_correct.py, adapters untouched.
- [ ] README.md / ctl.py epilog edited ONLY if a fix changed behavior (none expected).
- [ ] PRD.md, tasks.json, prd_snapshot.md, .gitignore untouched.

### Documentation & Deployment
- [ ] Matrix: zero bare `| ? |` cells in L10-53 (7 at HEAD); L37 'adapters ?' annotated → P1.M1.T4.S1 (left in place); dated "completed P1.M1.T2.S1" sub-note; defects line per table; L54+ unchanged.
- [ ] No README/epilog change unless a fix changed output/exit codes/store behavior.

## Anti-Patterns to Avoid

- ❌ Don't add tests for (a)(c)(d)(f)(g)(h)(i) — they are pinned (body-verified); cite them (CRITICAL #1).
- ❌ Don't prove (b) with a fake sender — the sentence is about the daemon STOPPING a listening session; use a live ControlServer + LISTENING stub (CRITICAL #2).
- ❌ Don't "fix" `use()` if (e₂) is green first run; if RED, fix only `use()` (CRITICAL #3). Never touch add/compile_rules/_merge/correct (T11b interfaces).
- ❌ Don't record a before-state you didn't observe (CRITICAL #4).
- ❌ Don't leave any `?` in the four store/CLI tables — and don't touch the T11b/adapter/T11c tables (CRITICAL #5).
- ❌ Don't re-test daemon rows (broken-store arm warning) — cite test_daemon_vocab.py (GOTCHA #7).
- ❌ No bare pytest; `timeout 300` + `.venv/bin/python -m pytest` (GOTCHA #6).

## Confidence Score

**9/10** — the audit is already done: 7 of 9 candidates are pinned by body-verified tests (111 green at HEAD), and exactly two real gaps remain, both with copy-ready test shapes built from the file's own fakes and verified store/CLI bodies. The −1 is the two conditional micro-extensions ("second distinct heard appended", "os.replace used") whose need is only determinable by reading the existing bodies at implementation time — the PRP tells the implementer exactly what to check and what to add if absent — plus the small chance that (b) exposes a genuine CLI re-arm bug (which would be a real finding, fixed in ctl.py only and recorded).

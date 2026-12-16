# Research: vocab list validates --profile before printing (P1.M2.T1.S1 / BUG-002)

## 1. The bug (verified at HEAD)

`_run_vocab`'s `else:  # list` branch (voice_typing/ctl.py ~:863-872):
```python
        else:  # list
            print(f"selected profile: {store.selection()}")     # :863 — stdout BEFORE validation
            rows = store.listing(sub.profile)                   # :864 — raises for an unknown profile
            if not rows:
                print("no entries")
            for term, heards, inherited in rows: ...
            return 0
    except VocabularyError as e:  # fixed-code, fixed-words message (never raw bytes)
        print(f"voicectl: vocab: {e}", file=sys.stderr)
        return 1
```
`VocabularyStore.listing(profile)` (vocabulary.py:374-386): `None` → the default-list rows; an
unknown name → `raise VocabularyError("unknown_profile", f"unknown profile {profile!r}")`. So
`voicectl vocab list --profile nope` writes `selected profile: default` (and would write the default
profile's rows) to stdout, THEN the error to stderr, rc=1 — a mixed error+data reply. PRD §4.11:
"unknown explicit profiles get a clear error". Repro: `XDG_CONFIG_HOME=$(mktemp -d) voicectl vocab
add hyprland --instead-of Hyperland; voicectl vocab list --profile nope; echo rc=$?` → stderr
`voicectl: vocab: unknown_profile: unknown profile 'nope'`, stdout `selected profile: default` + rows, rc=1.

## 2. The fix (swap two lines — no new error text, no API change)

```python
        else:  # list
            rows = store.listing(sub.profile)   # validate FIRST: unknown --profile raises before any stdout
            print(f"selected profile: {store.selection()}")
            ... (unchanged)
```
`listing()` is a pure read (`_read_state`) with no side effects, so hoisting it is safe. `--profile`
unset (`None`) behaves exactly as today. The existing `except VocabularyError` path produces the same
stderr line and rc=1 — now with EMPTY stdout. README.md:519 and `voicectl vocab --help` remain accurate.

## 3. Tests (tests/test_voicectl.py — same file as the other `test_main_*` CLI cases; capsys + `ctl.main([...])`)

- NEW `test_vocab_list_unknown_profile_prints_only_the_error` (monkeypatch `XDG_CONFIG_HOME` to
  tmp_path; `main(["vocab","add","hyprland","--instead-of","Hyperland"])` first so the store is
  non-empty — the case where the old code ALSO leaked rows): `main(["vocab","list","--profile","nope"])`
  → rc == 1, `out == ""`, err contains `unknown_profile` and `nope`.
- NEW `test_vocab_list_valid_profile_prints_header_and_rows` (same store): add a term in a named
  profile, `main(["vocab","list","--profile","linux"])` → rc == 0, out's first line
  `selected profile: default` (the header prints the SELECTION — existing semantics), and the term row
  present; plus `main(["vocab","list"])` (unset) → rc == 0, header + the default row.
- RED first: before the swap, the unknown-profile test fails on `out == ""`.

## 4. Scope

Files: `voice_typing/ctl.py` (two-line swap in the list branch) + `tests/test_voicectl.py` (2 new
tests). Do NOT change `vocabulary.py` (`listing`/`selection`), the error text, help, or README. Siblings
P1.M2.T2.S1 (chooser) / P1.M2.T3.S1 (usage block) edit other parts of ctl.py — disjoint. Parallel
P1.M1.T2.S1 edits only `plan/010_8767744c76e2/validate.sh`. Baseline `tests/test_voicectl.py -k vocab`
= 19 passed. Hermetic: tmp_path + monkeypatched XDG_CONFIG_HOME; full paths + functional `timeout`.

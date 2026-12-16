# Research — P1.M5.T2.S1: README.md staleness sweep (bugfix round 001)

All facts below verified LIVE at HEAD this session (grep/sed on README.md + source). No docs/ or
ai_docs/ dir exists; user-facing docs = README.md (905+ lines) + integrations/{neovim,pi}/README.md.

## §1 Shipped behavior (the oracle) — from source

| Change (subtask) | Shipped fact (file:line) |
|---|---|
| BUG-003 chooser | `ctl.py:132` `_CHOOSER = (*_COMMANDS, "vocab")`; both hints built from it (`:1054`, `:1059`) → 14 names incl. `vocab` |
| BUG-004 usage once | `parse_argv` no longer re-prints `format_usage()` (no hit in ctl.py) |
| BUG-005 unknown keys | `config.py:741` `raise ValueError("[{table}] unknown key(s) …")`; wrong TYPE still `TypeError` (`:729`); daemon logs ONE line `failed to load config: %s` (`daemon.py:6871`) |
| BUG-005 alias | `config.py:645-663` `_absorb_deprecated_output_graceful_stop` → applied + exactly ONE `DeprecationWarning` (hidden by default) |
| BUG-006 contractions | `vocabulary.py:578-632` `_is_inner_apostrophe`: `'`/`’` between alnums is a word char in `correct()` only |
| BUG-008 controls | `textproc.py:9-10` clean() deletes C0/C1, zero-width, bidi code points; `has_unsafe_controls`/`strip_unsafe_controls`; `vocabulary.py:151-160` `vocab add` REJECTS them (`invalid_term`, fixed words); applied at the streaming type_text choke point |

## §2 README.md audit vs contract (a)–(d) + extras

| # | Contract item | README location | Finding | Action |
|---|---|---|---|---|
| a | voicectl command list / error prose | L50-51, L110-112, L120-123, L322 | Says "fourteen commands, the same set `voicectl --help` documents"; never quotes the 13-name chooser; never describes the double usage block | **NO CHANGE** (grep evidence below) |
| b | vocab section vs contraction rule / control rejection | L513-568 | Zero hits for `whole|boundar|apostroph|contraction|control` in the section (only wire-schema lines 556-557) → no contradiction | **NO CHANGE** (leave accurate text alone) |
| c | config table carries `[output].graceful_stop` alias note | table row L618 (`asr.graceful_stop`) | Row has NO alias note (grep count 0). Note exists only in prose L375-377 (Streaming dictation) and is accurate vs `config.py:645-663` | **EDIT E1**: append a short cross-ref to row 618 |
| d | text-filter description mentions control/bidi strip | L384-385 ("Rejected finals recover"), rows L629-630 | "bidi" appears NOWHERE in README; "sanitiz" only L582 (delivery_reason, unrelated) | **EDIT E2**: one sentence near L384-385 |
| e | (extra staleness) unknown-key prose | L644-647 | Says unknown keys/tables rejected "with `TypeError`" — shipped is `ValueError` (`config.py:741`) with a friendly `[section] unknown key(s) …` message. L648 wrong-type `TypeError` is CORRECT (`config.py:729`) — leave. "loops forever" under `Restart=on-failure` still true (daemon returns 1) — leave | **EDIT E3**: fix the exception type + name the message format |

## §3 Adapter READMEs (conditional)

`integrations/neovim/README.md` (19 hits) and `integrations/pi/README.md` (21 hits) match broad
words (`vocab`, `usage`) — expected, not staleness. Narrow re-check at implementation:
`grep -nE 'unknown key|TypeError|graceful_stop|control char|bidi|choose from'` — edit ONLY on a
concrete stale hit (e.g. a quoted `TypeError` for unknown keys or a quoted 13-name chooser).

## §4 Grep-evidence commands for the "no changes needed" claims (a)/(b)

```bash
grep -c 'fourteen' README.md                                  # ≥3 (L51, L111, L322) — unchanged by edits
grep -nE 'choose from|thirteen|13 commands' README.md         # 0 hits → README never quotes the chooser
sed -n '513,568p' README.md | grep -cE 'whole|boundar|apostroph|contraction|control'   # 0 → (b) no contradiction
```

## §5 Fences

PRD.md is human-owned (its §4.5 sample still shows `[output] graceful_stop`; README already
documents the alias — do NOT touch PRD). Parallel P1.M5.T1.S1 runs sweeps and writes
`P1M5T1S1/sweep_results.md` — zero file overlap with README.md.

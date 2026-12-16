# T3.S2 research — corrections path coverage audit (T11b on partials + finals)

## 0. Inputs consumed (contracts, verified)

- **S1 (P1.M1.T3.S1, parallel — hints path)**: fixes `prompt_engine.set_prompt` only; leaves the
  `d._vocab.rules → stream.correction_rules` hand-off (daemon.py:3040-3052) and all four correction suites
  **byte-identical**. Its new `tests/test_daemon_vocab_hints.py` reuses `test_daemon_vocab_final.py`'s
  harness → my appends to that file must not disturb `_armed/_engine_final/_vocab/_HYPERLAND`.
- HEAD `fc0c71a`. Baseline of the four suites: **21 + 11 + 15 + 11 = 58 passed** (green).
- The item's T11b input list (the audit's checklist) — mapped below.

## 1. The correction path (verified live)

- `correct(text, rules, *, right_closed)` vocabulary.py:562 — per-char `_fold_map` (:540), `_is_word_char`
  (:557), longest-heard-first scan, left boundary = text start or non-word char, right boundary = non-word
  char OR (text end only when `right_closed`), each match replaced once, `pos` jumps past (no re-scan → no
  chaining). Term emitted verbatim (exact stored casing).
- Partials: `on_partial` daemon.py:2777-2780 calls `correct(..., right_closed=False)` BEFORE `self._stream.
  on_partial(text)` — the engine diffs corrected-vs-displayed. `pending_tail_start` (streaming) holds a
  trailing undecided candidate off-screen (round-004 fix; T3.S3's scope).
- Finals: `textproc.clean` (:2278 generic / :4154 native) → if non-empty → `_apply_vocabulary` (:3045,
  `right_closed=True`) at BOTH acceptance points (:2333, :4158) — before seed→rolling handoff, typing, the
  native offer, feedback, recovery. `correct` is never called from stop/drain/cancel (only 2 call sites:
  :2777 partial, :3053 final — verified by grep).
- Casing guard: `_sync_preferred_terms` (:3024-3039) mirrors the arm's term forms onto
  `stream.preferred_terms`; `apply_streaming_guards` (textproc.py:85-119) exempts a term at the first cased
  position; `_begins_preferred_term` :119.

## 2. Census — each T11b input vs the asserting test(s) at HEAD

| T11b input (item) | Pinned by | Verdict |
|---|---|---|
| `Hyperland` → configured term exactly | `test_vocabulary_correct::test_case_variant_of_heard_is_corrected`; `test_daemon_vocab_final::test_stream_final_is_corrected_and_typed`, `test_block_final_…` | ✅ closed |
| Incomplete live phrase `Hyperlan` NEVER rewritten on a partial | `test_daemon_vocab_partial::test_right_boundary_sequence_edits_only_once_neighbour_known` (bs list proves no rewrite until the neighbour) | ✅ closed |
| Neighbour `Hyperlander` untouched (no substring) | `test_substring_never_matches`; `test_daemon_vocab_final::test_final_without_applicable_rule_is_verbatim` (daemon-level `"Hyperlander rocks"`) | ✅ closed |
| Overlapping phrases: longest at a position, replace once, no chaining | `correct()` units: `test_longest_match_wins`, `test_rules_order_does_not_matter`, `test_no_chaining`, `test_each_occurrence_once` | ⚠️ engine only — **no partial/daemon-level drive** |
| Unicode phrases | `correct()` units: `test_unicode_accented_phrase`, `test_length_changing_casefold_*` | ⚠️ engine only — **no partial/daemon-level drive** (probed: works, see §3) |
| Rejected final (blocklist/min_chars) containing a term — not resurrected | `test_rejected_finals_are_never_corrected` feeds `"you"`; `test_min_chars_reject_is_not_rescued_by_vocabulary` feeds `"hi"` | ❌ **GAP**: neither rejected text CONTAINS a configured term. The literal input — a blocklisted HEARD form whose TERM is a valid word — is untested (probed: correct, typed nothing) |
| Cancelled final → no correction keystroke | `test_cancelled_final_is_dropped_not_corrected` (only `bs` keystrokes; no `hyprland` typed) | ✅ closed |
| Exact configured casing survives the continuation guard mid-sentence | `test_streaming_vocab_casing::test_mid_sentence_term_start_keeps_casing` + `test_daemon_vocab_final::test_mid_sentence_continuation_keeps_term_casing` | ✅ closed |
| SAME corrected final → stream, block, native offer, `record_final`, recovery | `test_stream_final_…`, `test_block_final_…`, `test_feedback_and_recovery_carry_the_identical_corrected_final`, `test_native_offer_and_retain_carry_the_corrected_final`, `test_harness_journey_…` | ✅ closed |
| No extra revision beyond the pending tail | `test_boundary_correction_is_one_minimal_edit_then_pure_extension` (ONE bs event, then pure extends) | ⚠️ pinned for the single-rule case; not for the overlapping/case-divergent case |
| Tail left by immediate stop never rewritten | `test_immediate_stop_never_rewrites_the_displayed_tail` | ✅ closed |

## 3. Probes (all on the suites' own harness; no edits)

- **P1 rejected-with-term (the gap):** `Rule(heard="you", term="Hyprland")`, `blocklist=["you"]`,
  `on_final("you")` → typed `[]`, `fb.finals == []`. Correct by construction (clean() rejects on the HEARD
  string before `_apply_vocabulary`) but **no test pins it**. Also the inverse: heard `Hyperland` NOT
  blocklisted, term `hyprland` blocklisted → the correction lands (`'hyprland '`) — reject is on HEARD, by
  design (PRD §4.7 "without resurrecting a final rejected by these filters"; a correction is not a filter
  evasion). Pin both directions so the boundary is explicit.
- **P2 overlapping on a PARTIAL (daemon level):** rules `New York`/`New York City`, partials
  `visit New York` → `visit New York City` → `visit New York City now`. `correct()` returns
  `'visit New York City now'` (longest wins — correct engine INPUT). The screen shows `visit New York city
  now` with ZERO backspaces: the user already SAW `City` (heard casing) on the prior partial, and the engine's
  case-insensitive minimal-diff ("compare against the text actually displayed") refuses a rewind for a
  case-only change. **By design** — the commit owns authoritative casing (pinned by the final suite). Pin it
  as the partial-level contract: exactly ONE longest match (never two `new york` + `City`), zero extra bs.
- **P3 Unicode on a PARTIAL:** `Rule(heard="café au lait", term="cafe au lait")` — partials `a Café Au Lait`
  (held, right_closed=False) → `a Café Au Lait, please` → corrected to `a cafe au lait, please`. Works. (An
  earlier probe read this as a failure; it was my harness building the Rule in the TERM direction — the
  dataclass is `Rule(term, heard)`. **No Unicode defect.**)
- **P4 no-extra-revision:** 4 partials through a single-rule correction → exactly one `('bs', 6)`; all later
  partials pure extends.

## 4. Decision

**No source change.** The correction path satisfies every T11b input; what is missing is ASSERTIONS for
three inputs at the level T11b names ("with a fake decoder" = the daemon/stream seam, not only `correct()`):
(a) a rejected final CONTAINING a term (both reject directions), (b) overlapping longest-match driven
through `on_partial` (one match, zero extra revisions), (c) a Unicode phrase driven through `on_partial`.
Fixes stay confined to the four suites (append-only), so S1's byte-identical guarantee holds.

## 5. Tooling

`timeout 120 .venv/bin/python -m pytest <file> -q` (bash ≥ 180). Hermetic: fake decoder/host doubles,
RecordingTypingBackend, no mic/CUDA/socket. `Rule(term, heard)` positional order — build rules with keywords.

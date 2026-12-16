# Research — P1.M4.T1.S2: `correct()` whole-word case-insensitive longest-match corrections

Verified against the live repo (HEAD, this plan) + a throwaway prototype (15/15 vectors pass).

## 1. Consumed contract — S1 (`plan/.../P1M4T1S1/PRP.md`, in parallel; NOT landed at research time)
- `voice_typing/vocabulary.py` defines `@dataclass(frozen=True) class Rule: term: str; heard: str` and
  `EffectiveVocabulary(profile, hints, own, inherited, rules: list[Rule])`.
- `compile_rules`: a term with ≥1 `--instead-of` emits a SELF-rule `Rule(term, term)` plus one
  `Rule(term, heard)` per correction; a bare term emits NOTHING. S1 sorts rules `(-len(heard), heard)`.
- Consequence for this task: the "has-correction flag" of the item's INPUT is ENCODED by the self-rule's
  presence — `correct()` needs no flag. "A term WITHOUT correction is never rewritten" falls out for free.
- Do NOT assume S1's sort: `correct()` re-sorts by casefolded length itself (robust to any caller).

## 2. Spec sources
- `architecture/personal_vocabulary.md` :24-27, :86 — corrections are literal, case-insensitive WHOLE
  words/phrases (never substrings); preserve surrounding punctuation; longest applicable match at a
  position; each match replaced once, no chaining; partials correct only once the full match has a known
  right boundary, finals' utterance end is a boundary; boundary = `str.isalnum()` or `_`; casefold compare;
  one pass, no re-scan of output.
- Item contract: `correct(text, rules, *, right_closed: bool) -> str` in vocabulary.py.

## 3. Design decisions pinned (and why)
- **Per-character casefold map** (`_fold_map`): `text.casefold()` can CHANGE LENGTH ('ß'→'ss', 'İ',
  ligatures). Slicing the original text with folded indices would desync. Map every folded position to
  its ORIGINAL char index; copy advances by `len(c.casefold())`. Same discipline as streaming's casing
  guard ("counted and sliced on the ORIGINAL characters"). Verified: 'STRAßE' → 'Strasse'.
- **Right-boundary rule**: a match qualifies iff (a) its right end is followed by a non-word char, or
  (b) it ends at text end AND `right_closed=True`. With `right_closed=False` (live partial) an
  end-of-text match waits ('Hyperland' stays until a boundary appears) and a word-char neighbour never
  qualifies ('Hyperlander' untouched).
- **Left boundary**: pos 0 or previous ORIGINAL char is a non-word char ('my_Hyperland' untouched).
- **Single pass**: on a hit append `rule.term` verbatim (user's exact casing) and jump past the match;
  the output is never re-scanned (no chaining: foo→bar, bar→baz gives 'bar').
- **Zero-width guard (CRITICAL)**: a rule with empty casefolded `heard` is dropped up front. Otherwise
  `startswith('', pos)` is True at a non-word char, `end == pos`, no advance → INFINITE LOOP.
- Empty text or no live rules → return `text` unchanged. No Unicode NFC/NFD normalisation (out of scope).
- Consumers: P1.M4.T4.S1 → `correct(partial, rules, right_closed=False)`;
  P1.M4.T4.S2 → `correct(final, rules, right_closed=True)`.

## 4. Verified vectors (prototype, 15/15 PASS)
'Hyperland'→'hyprland' (closed); 'Hyperlander' untouched; open partial 'Hyperland' waits; 'Hyperland is'
→ 'hyprland is' (open); self-rule 'HyprLand rocks'→'hyprland rocks'; rules=[] untouched; longest
('new york city'→'New York City'); accented 'Cafe Au Lait, please'→'café au lait, please'; ß map + ß copy;
'(Hyperland)'→'(hyprland)'; no chaining; empty-heard terminates; both occurrences replaced; underscore.

## 5. Conventions / gates
- Tests: plain pytest functions, `from __future__ import annotations` (mirrors tests/test_textproc.py).
- Gate (item): `timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_correct.py -q` (bash 180).
- AGENTS.md: dual timeouts, `.venv/bin/python`, no GPU/daemon/mic needed.

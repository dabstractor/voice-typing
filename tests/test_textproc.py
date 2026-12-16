"""Unit tests for voice_typing.textproc.clean (PRD §4.7 — PRD test T2).

Pure-Python: no network, no GPU, no audio. Run:
    cd /home/dustin/projects/voice-typing
    .venv/bin/python -m pytest tests/test_textproc.py -v

This is PRD test T2 (§6). It pins the text normalizer + hallucination filter
that every finalized utterance passes through before typing. Whisper's
silence-hallucination ("thank you." on silent audio) is a top-3 project risk
(PRD §8); VAD gating + this filter + PRD test T4 (idle stability) defend
against it together. Written FIRST (TDD) — it is RED until textproc.py lands.
"""
from __future__ import annotations

from voice_typing.config import FilterConfig
from voice_typing.textproc import (
    apply_streaming_guards,
    clean,
    has_unsafe_controls,
    strip_unsafe_controls,
)


# ---------------------------------------------------------------------------
# Whitespace normalization (PRD §4.7 step 1)
# ---------------------------------------------------------------------------

def test_collapses_internal_whitespace_runs():
    assert clean("Hello  world", FilterConfig()) == "Hello world"


def test_strips_leading_and_trailing_whitespace():
    assert clean("   Hello world   ", FilterConfig()) == "Hello world"


def test_drops_trailing_newlines_and_collapses():
    assert clean("Hello\n\nworld\n", FilterConfig()) == "Hello world"


def test_tabs_are_whitespace_too():
    assert clean("Hello\tworld", FilterConfig()) == "Hello world"


# ---------------------------------------------------------------------------
# min-length rejection (PRD §4.7 step 2)
# ---------------------------------------------------------------------------

def test_rejects_below_min_chars():
    # default min_chars == 2
    assert clean("A", FilterConfig()) is None


def test_accepts_at_min_chars_boundary():
    assert clean("Hi", FilterConfig()) == "Hi"


def test_rejects_empty_string():
    assert clean("", FilterConfig()) is None


def test_rejects_whitespace_only():
    # collapses to "" -> len 0 < min_chars
    assert clean("    \n  ", FilterConfig()) is None


def test_min_length_uses_cleaned_text_not_raw():
    # raw length 5 but cleaned length 1 -> rejected
    assert clean("  A  ", FilterConfig()) is None


def test_custom_min_chars():
    cfg = FilterConfig(min_chars=5, blocklist=[])
    assert clean("Hi", cfg) is None        # len 2 < 5
    assert clean("Hello", cfg) == "Hello"  # len 5 == 5


# ---------------------------------------------------------------------------
# Blocklist / hallucination filter (PRD §4.7 step 3) — case-insensitive
# ---------------------------------------------------------------------------

def test_rejects_default_blocklist_thank_you():
    assert clean("Thank you.", FilterConfig()) is None


def test_blocklist_is_case_insensitive():
    assert clean("THANK YOU.", FilterConfig()) is None
    assert clean("thank YOU", FilterConfig()) is None


def test_blocklist_matches_with_or_without_trailing_punct():
    # "bye." is in the default blocklist; "Bye"/"bye."/"BYE!" all normalize to "bye"
    assert clean("Bye", FilterConfig()) is None
    assert clean("bye.", FilterConfig()) is None
    assert clean("BYE!", FilterConfig()) is None  # "!" is in the strip class


def test_blocklist_entry_without_punctuation_matches():
    # A blocklist entry with NO trailing punctuation still matches (case-insensitively, with or
    # without trailing punct on the input). VT-006 removed the bare "you" from the DEFAULTS, so
    # exercise this with an explicit no-punctuation entry instead.
    cfg = FilterConfig(min_chars=2, blocklist=["you"])
    assert clean("you", cfg) is None
    assert clean("You.", cfg) is None


def test_blocklist_is_exact_not_substring():
    # An exact blocklist entry does NOT substring-match: "you" is blocked, but "yourself" must NOT
    # be dropped. Uses an explicit blocklist (VT-006 dropped "you" from the defaults).
    cfg = FilterConfig(min_chars=2, blocklist=["you"])
    assert clean("yourself", cfg) == "yourself"
    assert clean("you", cfg) is None


def test_empty_blocklist_never_rejects():
    cfg = FilterConfig(min_chars=2, blocklist=[])
    assert clean("thank you", cfg) == "thank you"


# ---------------------------------------------------------------------------
# Punctuation preserved (PRD §4.7 — return the cleaned text as-is)
# ---------------------------------------------------------------------------

def test_internal_punctuation_preserved():
    # the item's explicit success case: "Hello, world!" kept verbatim
    assert clean("Hello, world!", FilterConfig()) == "Hello, world!"


def test_question_mark_preserved():
    assert clean("Is this real?", FilterConfig()) == "Is this real?"


def test_period_preserved_when_not_blocklisted():
    assert clean("It works.", FilterConfig()) == "It works."


# ---------------------------------------------------------------------------
# Return-value contract
# ---------------------------------------------------------------------------

def test_never_appends_trailing_space():
    # clean() never adds a space; the daemon does (cfg.output.append_space)
    result = clean("Hello", FilterConfig())
    assert result == "Hello"
    assert not result.endswith(" ")


def test_returns_none_for_every_rejection_reason():
    assert clean("A", FilterConfig()) is None              # too short
    assert clean("Thank you.", FilterConfig()) is None     # blocklist
    assert clean("", FilterConfig()) is None               # empty


# ---------------------------------------------------------------------------
# apply_streaming_guards (PRD §4.2quater rule 1 — P1.M2.T6.S1)
# ---------------------------------------------------------------------------

def test_guards_mid_sentence_lowercases_first_word():
    # committed not ending in terminal punctuation -> fragment joins mid-sentence
    assert apply_streaming_guards("Then he said", "The") == "the"


def test_guards_preserve_case_after_sentence_terminal():
    assert apply_streaming_guards("Then he said.", "The") == "The"
    assert apply_streaming_guards("Wow!", "The") == "The"
    assert apply_streaming_guards("Really?", "The") == "The"


def test_guards_already_lowercase_fragment_unchanged():
    assert apply_streaming_guards("Then he said", "the") == "the"
    assert apply_streaming_guards("Then he said", "hello world") == "hello world"


def test_guards_strip_exactly_one_trailing_period():
    # mid-sentence waffle "Stop..." -> lowercase + strip ONE '.', keeping the rest
    assert apply_streaming_guards("Then he said", "Stop...") == "stop.."
    assert apply_streaming_guards("Then he said", "Stop.") == "stop"


def test_guards_keep_legitimate_period_after_terminal():
    # after a real sentence end a fragment's own period is legitimate
    assert apply_streaming_guards("Then he said.", "Stop.") == "Stop."


def test_guards_empty_committed_preserves_case():
    # session/utterance start: no casing context -> keep capitalization, keep periods
    assert apply_streaming_guards("", "Hello world") == "Hello world"
    assert apply_streaming_guards("", "Hello.") == "Hello."


def test_guards_empty_fragment_safe():
    assert apply_streaming_guards("Hello", "") == ""
    assert apply_streaming_guards("", "") == ""


def test_guards_committed_trailing_whitespace_rstripped():
    # trailing whitespace must not hide the sentence terminal (nor invent one)
    assert apply_streaming_guards("Then he said.   ", "The") == "The"
    assert apply_streaming_guards("Then he said   ", "The") == "the"


def test_guards_first_cased_char_is_lowercased_not_first_char():
    # a leading quote/paren/digit is skipped; the first CASED char is lowercased
    assert apply_streaming_guards("hi there", '"Quoted') == '"quoted'
    assert apply_streaming_guards("hi there", "(Also)") == "(also)"


def test_guards_no_cased_char_still_strips_mid_sentence_period():
    # rule (b) rides on the mid-sentence BRANCH, not on an actual case change:
    # a lone "." delta mid-sentence guards to "" (nothing typed) — kills the
    # "word." <-> "word and" waffle class at the source
    assert apply_streaming_guards("hi", ".") == ""
    assert apply_streaming_guards("hi", "5.") == "5"


# ---------------------------------------------------------------------------
# BUG-008 (P1.M4.T3.S1) — control-byte/bidi guard: strip_unsafe_controls /
# has_unsafe_controls + the clean() step-1 application. The set is ONE
# documented code-point set: C0 U+0000-U+001F, C1 U+0080-U+009F, zero-width
# U+200B-U+200D / U+2060 / U+FEFF, bidi U+202A-U+202E / U+2066-U+2069.
# ---------------------------------------------------------------------------

def test_strip_deletes_ansi_escape_sequence():
    # The item's flagship vector: a terminal color escape typed as VISIBLE text.
    assert strip_unsafe_controls("hello \x1b[31mworld") == "hello [31mworld"


def test_strip_deletes_nul_without_inserting_a_space():
    # DELETE, never replace: NUL is not a word separator (Critical #4).
    assert strip_unsafe_controls("nul\x00byte") == "nulbyte"


def test_strip_deletes_zero_width_space():
    assert strip_unsafe_controls("zero\u200bwidth") == "zerowidth"


def test_strip_deletes_bidi_override_and_pop():
    assert strip_unsafe_controls("a\u202Ecb\u202C") == "acb"


def test_strip_deletes_c1_controls_and_bel():
    assert strip_unsafe_controls("a\x85b\x9fc\x07d") == "abcd"  # NEL, APB, BEL


def test_strip_deletes_zwj_word_joiner_and_bom():
    assert strip_unsafe_controls("zw\u200dj\u2060word\ufeff") == "zwjword"


def test_strip_deletes_bidi_isolates():
    # U+2066 (LRI) iso U+2067 U+2068 U+2069 (RLI/FSI/PDI) x U+2069 → "isox"
    assert strip_unsafe_controls("\u2066iso\u2067\u2068\u2069x\u2069") == "isox"


def test_strip_is_identity_on_clean_text_including_empty():
    clean_text = "Hello, world! café naïve 🐍 — 42 facts (really)."
    assert strip_unsafe_controls(clean_text) == clean_text
    assert strip_unsafe_controls("") == ""


def test_has_unsafe_controls_true_for_every_range_group():
    for ch in ("\x00", "\x9f", "\u200b", "\u2060", "\ufeff", "\u202a", "\u2069"):
        assert has_unsafe_controls(ch), f"missed range group {ch!r}"
        assert has_unsafe_controls(f"before{ch}after")


def test_has_unsafe_controls_false_for_clean_unicode():
    assert not has_unsafe_controls("Hello, world!")
    assert not has_unsafe_controls("café naïve 🐍")
    assert not has_unsafe_controls("")


def test_has_unsafe_controls_tab_is_true_honest_c0():
    # Critical #7: a tab IS C0 — the predicate does NOT special-case whitespace.
    assert has_unsafe_controls("\t")
    assert has_unsafe_controls("line1\nline2")


def test_clean_applies_the_strip_to_the_item_vectors():
    cfg = FilterConfig()
    assert clean("hello \x1b[31mworld", cfg) == "hello [31mworld"
    assert clean("nul\x00byte", cfg) == "nulbyte"
    assert clean("zero\u200bwidth", cfg) == "zerowidth"
    assert clean("a\u202Ecb\u202C", cfg) == "acb"


def test_clean_min_chars_evaluates_the_stripped_result():
    # Critical #5: 'a\x00' strips to 'a' (1 char) — below the default min_chars=2.
    assert clean("a\x00", FilterConfig()) is None
    assert clean("ab\x00", FilterConfig()) == "ab"


def test_clean_blocklist_matches_after_stripping():
    # The default blocklist holds "bye." — 'bye\x00' strips to 'bye' and matches.
    assert clean("bye\x00", FilterConfig()) is None


def test_clean_whitespace_contract_survives_the_strip_order():
    # Critical #1 (join FIRST, strip SECOND): \t\n\r are C0 AND whitespace — the
    # join collapses them to spaces before the strip can delete them (no fusion).
    assert clean("Hello\tworld", FilterConfig()) == "Hello world"
    assert clean("one\n\ntwo\r\nthree", FilterConfig()) == "one two three"
    # Clean multi-word Unicode text is byte-identical through the whole pipeline.
    text = "café naïve 🐍 — hello, world!"
    assert clean(text, FilterConfig()) == text

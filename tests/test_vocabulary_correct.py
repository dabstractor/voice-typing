"""T11b vectors for voice_typing.vocabulary.correct (PRD §4.11; P1.M4.T1.S2). Pure function, no I/O.

Run:  timeout 120 .venv/bin/python -m pytest tests/test_vocabulary_correct.py -q
"""
from __future__ import annotations

from voice_typing.vocabulary import Rule, correct

H = [Rule("hyprland", "hyperland")]                      # one --instead-of correction
S = H + [Rule("hyprland", "hyprland")]                   # + the self-rule compile_rules emits


def test_case_variant_of_heard_is_corrected():
    assert correct("Hyperland", H, right_closed=True) == "hyprland"


def test_substring_never_matches():
    assert correct("Hyperlander", H, right_closed=True) == "Hyperlander"


def test_open_partial_waits_for_right_boundary():
    assert correct("Hyperland", H, right_closed=False) == "Hyperland"


def test_open_partial_corrects_once_boundary_known():
    assert correct("Hyperland is", H, right_closed=False) == "hyprland is"


def test_case_variant_of_term_with_correction_is_normalised():
    assert correct("HyprLand rocks", S, right_closed=True) == "hyprland rocks"


def test_term_without_correction_is_never_rewritten():
    assert correct("Hyperland", [], right_closed=True) == "Hyperland"


def test_longest_match_wins():
    rules = [Rule("New York", "new york"), Rule("New York City", "new york city")]
    assert correct("new york city", rules, right_closed=True) == "New York City"   # exact stored casing


def test_rules_order_does_not_matter():
    rules = [Rule("b", "aa"), Rule("c", "aaa")]
    assert correct("aaa aa", rules, right_closed=True) == "c b"


def test_unicode_accented_phrase():
    assert correct("Cafe Au Lait, please", [Rule("café au lait", "cafe au lait")], right_closed=True) \
        == "café au lait, please"


def test_length_changing_casefold_matches():
    assert correct("STRAßE x", [Rule("Strasse", "strasse")], right_closed=True) == "Strasse x"


def test_length_changing_casefold_copies_exactly():
    assert correct("äöß ü", [Rule("q", "zz")], right_closed=True) == "äöß ü"


def test_punctuation_preserved():
    assert correct("(Hyperland)", H, right_closed=True) == "(hyprland)"


def test_no_chaining():
    assert correct("foo", [Rule("bar", "foo"), Rule("baz", "bar")], right_closed=True) == "bar"


def test_each_occurrence_once():
    assert correct("Hyperland, Hyperland", H, right_closed=True) == "hyprland, hyprland"


def test_underscore_is_a_word_char():
    assert correct("my_Hyperland", H, right_closed=True) == "my_Hyperland"


def test_empty_heard_rule_terminates():
    assert correct("a,b", [Rule("x", "")], right_closed=True) == "a,b"


def test_empty_text_and_empty_rules_return_text():
    assert correct("", H, right_closed=True) == ""
    assert correct("abc", [Rule("x", "")], right_closed=False) == "abc"


# ---------------------------------------------------------------------------
# pending_tail_start — the live-streaming hold seam (round-004 BUG-002). It must
# mark EXACTLY what correct(right_closed=False) leaves raw at text end.
# ---------------------------------------------------------------------------

from voice_typing.vocabulary import pending_tail_start  # noqa: E402


def test_pending_marks_a_held_trailing_candidate():
    # "Hyperland" ends at text end, right boundary unknown → correct() HOLDS it →
    # the engine holds from its ORIGINAL start index.
    assert pending_tail_start("open the Hyperland", H) == 9
    assert pending_tail_start("Hyperland", H) == 0


def test_pending_is_len_when_nothing_is_held():
    text = "open the Hyperland rocks"
    # Boundary known (a real neighbour) → correct() applies → nothing held.
    assert pending_tail_start(text, H) == len(text)
    # Mid-word growth (the trailing text is SHORTER than the heard) → nothing held.
    assert pending_tail_start("open the Hyperlan", H) == len("open the Hyperlan")
    # A left boundary is required (the §4.11 rule): "xhyperland" is not a match start.
    assert pending_tail_start("xhyperland", H) == len("xhyperland")
    # No rules → nothing ever held.
    assert pending_tail_start("open the Hyperland", []) == len("open the Hyperland")
    assert pending_tail_start("", H) == 0


def test_pending_multi_word_heard_starts_at_the_phrase():
    two_word = [Rule("hyprland", "hyper land")]
    # The hold starts at the LEFTMOST match — the phrase's start, not its last word.
    assert pending_tail_start("open the hyper land", two_word) == 9


def test_pending_self_rules_hold_too():
    # A term with corrections normalizes case variants of ITS spelling (self-rule):
    # a trailing case variant is undecided too — held until the boundary is known.
    assert pending_tail_start("use HyprLand", S) == 4
    assert pending_tail_start("HyprLand rocks", S) == len("HyprLand rocks")


# ---------------------------------------------------------------------------
# BUG-006 (plan-010 round-001): an apostrophe between alphanumerics counts as a
# word character, so a taught stem is NOT a whole word inside a contraction.
# "won -> one" must never rewrite "I won't go". Edge apostrophes (one-sided,
# quoted words) stay boundaries; pending_tail_start's logic is pinned unchanged.
# ---------------------------------------------------------------------------

from voice_typing.vocabulary import compile_rules  # noqa: E402

ONE_WON = compile_rules({"one": ["won"]})      # self-rule + the correction rule
DONOT_DON = compile_rules({"do not": ["don"]})


def test_contraction_stem_not_corrected():
    # BUG-006 core reproduction: "won" is not a whole word in "won't".
    assert correct("I won't go", ONE_WON, right_closed=True) == "I won't go"


def test_contraction_stem_not_corrected_dont():
    assert correct("don't stop", DONOT_DON, right_closed=True) == "don't stop"


def test_plain_word_still_corrected():
    # The joiner rule must not break the plain whole-word case.
    assert correct("I won the race", ONE_WON, right_closed=True) == "I one the race"


def test_typographic_apostrophe_is_joiner():
    # U+2019 behaves like U+0027.
    assert correct("I won\u2019t go", ONE_WON, right_closed=True) == "I won\u2019t go"


def test_edge_apostrophe_is_boundary():
    # An apostrophe with only ONE alnum neighbour is a boundary (the joiner rule
    # needs BOTH sides): quoted words and trailing quotes still correct.
    assert correct("'won go", ONE_WON, right_closed=True) == "'one go"
    assert correct("I won' go", ONE_WON, right_closed=True) == "I one' go"
    # A lone trailing contraction is never corrected, even with the right open.
    assert correct("won't", ONE_WON, right_closed=False) == "won't"


def test_case_variant_heard_in_contraction():
    # Casefold must not smuggle a match into a case-variant contraction...
    assert correct("I WON'T GO", ONE_WON, right_closed=True) == "I WON'T GO"
    # ...while a plain case variant of the stem IS corrected (case-insensitive whole word).
    assert correct("I Won the race", ONE_WON, right_closed=True) == "I one the race"


def test_pending_tail_start_still_holds_on_contraction():
    # "I won" ends at text end -> still held; BUG-006 changes correct(), not the hold.
    assert pending_tail_start("I won", ONE_WON) == 2


def test_is_inner_apostrophe():
    # Direct unit test: True ONLY at an apostrophe with alnum on BOTH original sides.
    from voice_typing.vocabulary import _is_inner_apostrophe

    assert _is_inner_apostrophe("won't", 3) is True
    assert _is_inner_apostrophe("'won", 0) is False     # leading quote (text start)
    assert _is_inner_apostrophe("won'", 3) is False     # trailing quote (text end)
    assert _is_inner_apostrophe("a'", 1) is False       # apostrophe at text end
    assert _is_inner_apostrophe("'a", 0) is False       # apostrophe at text start
    assert _is_inner_apostrophe("o'(", 1) is False      # non-alnum right neighbour
    assert _is_inner_apostrophe("a b", 1) is False      # not an apostrophe at all

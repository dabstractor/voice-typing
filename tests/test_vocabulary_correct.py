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

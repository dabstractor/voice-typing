"""P1.M4.T4.S2 — the continuation casing guard never undoes a preferred term's casing.

Two layers, both hermetic (NO daemon, NO torch/ctranslate2/RealtimeSTT):

  1. UNITS on ``textproc.apply_streaming_guards(..., preferred_terms=...)`` — the
     default-off exemption: rule (a)'s lowercasing is skipped when the fragment's
     first cased char begins a preferred term (verbatim, at a word boundary); rule
     (b) (the mid-sentence trailing-'.' strip) is untouched.
  2. ENGINE via ``test_streaming_core._make_stream`` — ``StreamingOutput.preferred_terms``
     routes through the ONE ``_guard()`` choke point at commit; with no terms the
     engine is byte-identical (zero-diff proof).

PRD §4.11 contract 5: a mid-sentence continuation must not lowercase a preferred
term at the fragment start ("then he said" + "GraphQL is" stays "GraphQL is",
never "graphQL is"), while every pre-existing default call keeps its exact result.
"""

from __future__ import annotations

from voice_typing.textproc import apply_streaming_guards

from test_streaming_core import _make_stream


# === 1. units: the textproc exemption ==============================================


def test_mid_sentence_term_start_keeps_casing():
    # (1) the control WITHOUT terms mangles the preferred casing...
    assert apply_streaming_guards("then he said", "GraphQL is") == "graphQL is"
    # ...and the exemption lands it verbatim.
    assert (
        apply_streaming_guards(
            "then he said", "GraphQL is", preferred_terms=("GraphQL",)
        )
        == "GraphQL is"
    )


def test_term_mid_fragment_is_untouched():
    # (2) the exemption only concerns the FIRST cased char; a term later in the
    # fragment was never at risk (rule (a) already breaks after the first cased char).
    assert (
        apply_streaming_guards(
            "we deploy", "with GraphQL daily", preferred_terms=("GraphQL",)
        )
        == "with GraphQL daily"
    )


def test_rule_b_still_fires_with_exemption():
    # (3) the trailing-'.' strip (rule b) is independent of the casing exemption.
    assert (
        apply_streaming_guards("then he said", "GraphQL.", preferred_terms=("GraphQL",))
        == "GraphQL"
    )


def test_exemption_needs_the_term_at_the_first_cased_position():
    # (4) a term that is NOT at the first cased position gives no exemption:
    # already-lowercase start is a no-op either way...
    assert (
        apply_streaming_guards("x", "the GraphQL", preferred_terms=("GraphQL",))
        == "the GraphQL"
    )
    # ...and an UPPERCASE start that merely CONTAINS the term later is lowercased.
    assert (
        apply_streaming_guards("x", "The GraphQL", preferred_terms=("GraphQL",))
        == "the GraphQL"
    )


def test_substring_is_not_a_term_start():
    # (5) word boundary required: "GraphQLish" is not "GraphQL" at a boundary.
    assert (
        apply_streaming_guards("x", "GraphQLish", preferred_terms=("GraphQL",))
        == "graphQLish"
    )


def test_session_start_and_after_terminal_are_unchanged():
    # (6) rule (a) never fired there anyway — with or without terms, verbatim.
    assert (
        apply_streaming_guards("", "GraphQL is", preferred_terms=("GraphQL",))
        == "GraphQL is"
    )
    assert apply_streaming_guards("", "GraphQL is") == "GraphQL is"
    assert (
        apply_streaming_guards(
            "then he said.", "GraphQL is", preferred_terms=("GraphQL",)
        )
        == "GraphQL is"
    )
    assert (
        apply_streaming_guards("Wow!", "GraphQL is", preferred_terms=("GraphQL",))
        == "GraphQL is"
    )


def test_empty_terms_tuple_is_the_default():
    # (7) default kwarg == explicit (): every pre-existing test_textproc call keeps
    # its result (that whole file is re-run in the validation gate as the zero-diff proof).
    assert apply_streaming_guards("then he said", "The", preferred_terms=()) == "the"
    assert apply_streaming_guards("then he said", "The") == "the"


# === 2. engine: the _guard() choke point at commit =================================


def _typed_pieces(backend) -> list[str]:
    return [s for method, s in backend.calls if method == "type"]


def test_commit_after_mid_sentence_commit_keeps_term_casing():
    # (8) the daemon hands the engine the CORRECTED final (term casing verbatim);
    # mid-sentence committed context must not lowercase it, and the corrected
    # utterance stays a zero-backspace flow (no ("bs", n) recorded).
    stream, backend, _ = _make_stream()
    stream.commit("then he said")
    stream.preferred_terms = ("GraphQL",)
    stream.commit("GraphQL is great")
    assert not any(method == "bs" for method, _ in backend.calls), backend.calls
    pieces = _typed_pieces(backend)
    assert pieces[-1].rstrip() == "GraphQL is great", pieces
    assert not any("graphQL" in p for p in pieces), pieces


def test_commit_control_without_terms_lowercases():
    # (9) the SAME sequence with preferred_terms=() mangles the casing — this
    # pins that the exemption (not something else) is what lands the term.
    stream, backend, _ = _make_stream()
    stream.commit("then he said")
    stream.commit("GraphQL is great")
    pieces = _typed_pieces(backend)
    assert pieces[-1].rstrip() == "graphQL is great", pieces


def test_zero_diff_without_terms():
    # (10) preferred_terms=() ⇒ the two-commit backend.calls list is IDENTICAL to
    # a fresh engine whose attribute was never touched (default-off proof).
    stream_a, backend_a, _ = _make_stream()
    stream_a.commit("then he said")
    stream_a.preferred_terms = ()
    stream_a.commit("GraphQL is great")

    stream_b, backend_b, _ = _make_stream()
    stream_b.commit("then he said")
    stream_b.commit("GraphQL is great")

    assert backend_a.calls == backend_b.calls


def test_partial_paths_keep_term_casing():
    # (11) fresh start / extend / post-commit fresh start with the term at the
    # piece start: no typed piece ever contains the mangled form.
    # fresh start (session start)
    s1, b1, _ = _make_stream()
    s1.preferred_terms = ("GraphQL",)
    s1.on_partial("GraphQL is")
    # extend: delta " GraphQL is" — the term starts the delta
    s2, b2, _ = _make_stream()
    s2.preferred_terms = ("GraphQL",)
    s2.on_partial("then he said")
    s2.on_partial("then he said GraphQL is")
    # fresh start AFTER a commit: mid-sentence context, tail empty
    s3, b3, _ = _make_stream()
    s3.preferred_terms = ("GraphQL",)
    s3.commit("then he said")
    s3.on_partial("GraphQL is")

    for backend in (b1, b2, b3):
        pieces = _typed_pieces(backend)
        assert not any("graphQL" in p for p in pieces), (backend.calls,)
    assert any("GraphQL is" in p for p in _typed_pieces(b1)), b1.calls
    assert any("GraphQL is" in p for p in _typed_pieces(b3)), b3.calls

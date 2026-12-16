"""P1.M4.T1.S1 — voice_typing/vocabulary.py store (PRD §4.11 / acceptance #15, T11a store part).

Pure-stdlib suite: no daemon, no mic, no GPU, no network. Covers the pinned success
criteria: persistence round-trip + file/dir modes, idempotent add (incl. the no-wipe
EDGE), both remove variants (incl. the bare-hint-kept EDGE), precedence (saved /
explicit-default / off / named / unknown / dangling / explicit-wins), conflict + override,
rule emission (bare→[], correction→self+correction), broken-store-untouched + refused,
two-process spawn concurrency (no loss), bad-input codes, and read-side-effect-free
missing-store reads (no stray file/lock).
"""
from __future__ import annotations

import json
import multiprocessing
import os
import stat
from pathlib import Path

import pytest

from voice_typing.vocabulary import (
    ChangeResult,
    EffectiveVocabulary,
    Rule,
    VocabularyError,
    VocabularyStore,
    compile_rules,
    default_store,
    store_path,
)


# --- module-level worker (picklable for multiprocessing "spawn") -------------
def _concurrent_worker(path_str: str, base: int, count: int) -> None:
    from voice_typing.vocabulary import VocabularyStore

    store = VocabularyStore(Path(path_str))
    for i in range(count):
        store.add(f"term{base}_{i}")


# ---------------------------------------------------------------------------
# Path rule (mirrors config.py _xdg_config_path: unset/empty/blank → ~/.config)
# ---------------------------------------------------------------------------

def test_store_path_explicit_arg_wins(monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", "/from-env")
    assert store_path(xdg_config_home="/explicit") == Path("/explicit/voice-typing/vocabulary.json")


def test_store_path_env_used(monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", "/from-env")
    assert store_path() == Path("/from-env/voice-typing/vocabulary.json")


@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_store_path_env_blank_falls_back_to_home(monkeypatch, tmp_path, blank):
    monkeypatch.setenv("XDG_CONFIG_HOME", blank)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert store_path() == tmp_path / ".config" / "voice-typing" / "vocabulary.json"


def test_store_path_home_param(monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", "")
    assert store_path(home="/h") == Path("/h/.config/voice-typing/vocabulary.json")


def test_store_path_env_unset_falls_back_to_home(monkeypatch, tmp_path):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert store_path() == tmp_path / ".config" / "voice-typing" / "vocabulary.json"


def test_default_store_uses_store_path(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    s = default_store()
    assert s.path == tmp_path / "voice-typing" / "vocabulary.json"


# ---------------------------------------------------------------------------
# Persistence round-trip + modes
# ---------------------------------------------------------------------------

def test_persistence_roundtrip(tmp_path):
    root = tmp_path / "xdg"  # does NOT exist yet → first mutation must mkdir
    p = root / "voice-typing" / "vocabulary.json"
    s = VocabularyStore(p)
    r = s.add("hyprland")
    assert r == ChangeResult(changed=True, profile="default", term="hyprland")
    assert p.exists()
    # dir mode 0o700, file mode 0o600
    assert stat.S_IMODE(p.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data == {"version": 1, "selected": "default", "profiles": {"default": {"hyprland": []}}}
    # a FRESH instance sees it
    s2 = VocabularyStore(p)
    assert s2.listing() == [("hyprland", [], False)]
    assert s2.selection() == "default"


def test_write_is_newline_terminated_and_indent2(tmp_path, monkeypatch):
    p = tmp_path / "vocabulary.json"
    VocabularyStore(p).add("foo")
    raw = p.read_text(encoding="utf-8")
    assert raw.endswith("\n")
    assert "\n  " in raw  # indent=2
    # "atomic writes" (matrix row, P1.M1.T2.S1): the temp file is swapped in via
    # os.replace — never a direct write of the live path (a crash mid-write cannot
    # tear the store; mkstemp's 0o600 is inherited by the store file).
    replaced: list[tuple[str, str]] = []
    real_replace = os.replace

    def _spy_replace(src, dst, *a, **k):
        replaced.append((src, dst))
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", _spy_replace)
    assert VocabularyStore(p).add("bar").changed is True
    assert len(replaced) == 1 and replaced[0][1] == p  # the store path itself (Path)


# ---------------------------------------------------------------------------
# add: idempotence + auto-create + the no-wipe EDGE
# ---------------------------------------------------------------------------

def test_add_idempotent_bare(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    assert s.add("foo").changed is True
    assert s.add("foo").changed is False  # repeat is safe


def test_add_idempotent_pair_and_casefold(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    assert s.add("foo", instead_of="bar").changed is True
    assert s.add("foo", instead_of="bar").changed is False  # exact pair repeat
    assert s.add("foo", instead_of="BAR").changed is False  # casefold-owned → idempotent
    # "another --instead-of EXTENDS the same entry" (matrix row L24, P1.M1.T2.S1):
    # a second DISTINCT heard appends to the same term's correction list.
    assert s.add("foo", instead_of="baz").changed is True
    assert json.loads((tmp_path / "v.json").read_text(encoding="utf-8"))["profiles"]["default"]["foo"] == ["bar", "baz"]


def test_add_auto_creates_named_profile(tmp_path):
    p = tmp_path / "v.json"
    s = VocabularyStore(p)
    s.add("wlroots", instead_of="roters", profile="linux")
    data = json.loads(p.read_text(encoding="utf-8"))
    assert "linux" in data["profiles"]
    assert data["profiles"]["linux"] == {"wlroots": ["roters"]}
    assert data["selected"] == "default"  # add does NOT change the selection


def test_add_bare_on_existing_corrections_is_noop_no_wipe(tmp_path):
    """EDGE (PRD: add is 'safe to repeat' / 'extends the same entry'):
    add(term) on a term that ALREADY has corrections must NOT wipe them."""
    p = tmp_path / "v.json"
    s = VocabularyStore(p)
    s.add("foo", instead_of="bar")
    before = p.read_bytes()
    r = s.add("foo")  # bare add on an entry that has a correction
    assert r.changed is False
    assert p.read_bytes() == before  # correction list byte-identical (setdefault, never assign)
    assert json.loads(p.read_text(encoding="utf-8"))["profiles"]["default"]["foo"] == ["bar"]


# ---------------------------------------------------------------------------
# remove: both variants + EDGEs
# ---------------------------------------------------------------------------

def test_remove_pair_keeps_bare_hint_then_term_deleted(tmp_path):
    p = tmp_path / "v.json"
    s = VocabularyStore(p)
    s.add("foo", instead_of="bar")
    s.add("foo", instead_of="baz")
    # drop one correction → term survives with the other
    assert s.remove("foo", instead_of="bar").changed is True
    assert json.loads(p.read_text(encoding="utf-8"))["profiles"]["default"]["foo"] == ["baz"]
    # drop the LAST correction → term stays as a bare hint {"foo": []}
    assert s.remove("foo", instead_of="baz").changed is True
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["profiles"]["default"]["foo"] == []
    eff = s.effective()
    assert "foo" in eff.hints          # still a hint
    assert [r for r in eff.rules if r.term == "foo"] == []  # no rules for a bare term
    # remove(term) WITHOUT instead_of deletes the term entirely
    assert s.remove("foo").changed is True
    assert "foo" not in json.loads(p.read_text(encoding="utf-8"))["profiles"]["default"]
    assert s.remove("foo").changed is False  # now gone


def test_remove_unknown_changed_false(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    s.add("foo", instead_of="bar")
    assert s.remove("nope").changed is False
    assert s.remove("foo", instead_of="nothere").changed is False
    assert s.remove("nope", instead_of="bar").changed is False
    # removal from a nonexistent profile is a no-op, not an error
    assert s.remove("foo", profile="ghost").changed is False


# ---------------------------------------------------------------------------
# Precedence
# ---------------------------------------------------------------------------

def _seed(s: VocabularyStore):
    s.add("base")                       # default bare term
    s.add("linuxonly", profile="linux")  # named profile term


def test_precedence_explicit_default_wins_over_saved(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    _seed(s)
    s.use("linux")
    assert s.selection() == "linux"
    # explicit "default" beats the saved selection
    assert s.effective("default").profile == "default"
    assert "linuxonly" not in s.effective("default").hints


def test_precedence_off_is_empty_and_default_still_explicit(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    _seed(s)
    s.use("off")
    assert s.effective(None).profile == "off"
    off = s.effective(None)
    assert off.hints == [] and off.rules == [] and off.own == 0 and off.inherited == 0
    # explicit "default" still returns the default list even when saved is "off"
    assert s.effective("default").profile == "default"


def test_precedence_named_adds_and_marks_inherited(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    _seed(s)
    eff = s.effective("linux")
    assert eff.profile == "linux"
    # own (linux) terms first, then inherited (default), insertion order
    assert eff.hints == ["linuxonly", "base"]
    assert eff.own == 1 and eff.inherited == 1


def test_precedence_choice_none_uses_saved(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    _seed(s)
    s.use("linux")
    assert s.effective().profile == "linux"
    assert "linuxonly" in s.effective().hints


def test_precedence_unknown_explicit_raises(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    _seed(s)
    with pytest.raises(VocabularyError) as ei:
        s.effective("nope")
    assert ei.value.code == "unknown_profile"


def test_dangling_saved_selection_resolves_to_default(tmp_path):
    p = tmp_path / "v.json"
    p.write_text(json.dumps({"version": 1, "selected": "ghost",
                             "profiles": {"default": {"foo": []}}}), encoding="utf-8")
    s = VocabularyStore(p)
    assert s.selection() == "ghost"          # still reports the raw saved value
    eff = s.effective()                       # choice=None → dangling resolves to default
    assert eff.profile == "default"
    assert eff.hints == ["foo"]


def test_use_repairs_a_dangling_saved_selection(tmp_path):
    """PRD §4.11: `use default` 'returns to the default list' — and must REPAIR a
    persisted dangling selection (the daemon treats it as 'unavailable' at arm).
    The first half (dangling → default list) is pinned above; this pins the repair.
    (P1.M1.T2.S1 / matrix row e₂.)"""
    p = tmp_path / "vocab.json"
    p.write_text(json.dumps({"version": 1, "selected": "ghost",
                             "profiles": {"default": {"foo": []}}}), encoding="utf-8")
    s = VocabularyStore(p)
    assert s.effective().profile == "default"          # dangling half (pinned above)
    r = s.use("default")
    assert r.changed is True and r.profile == "default"
    assert json.loads(p.read_text(encoding="utf-8"))["selected"] == "default"  # persisted
    assert s.selection() == "default"
    assert s.effective().profile == "default" and s.effective().hints == ["foo"]
    # an unknown name never repairs by accident, and leaves the file byte-identical:
    before = p.read_bytes()
    with pytest.raises(VocabularyError) as ei:
        s.use("ghost")
    assert ei.value.code == "unknown_profile" and p.read_bytes() == before


# ---------------------------------------------------------------------------
# Conflict + override
# ---------------------------------------------------------------------------

def test_conflict_within_default_profile(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    s.add("a", instead_of="x")
    with pytest.raises(VocabularyError) as ei:
        s.add("b", instead_of="x")  # heard x already owned by a in the same profile
    assert ei.value.code == "conflict"


def test_conflict_within_named_profile(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    s.add("a", instead_of="x", profile="linux")
    with pytest.raises(VocabularyError) as ei:
        s.add("b", instead_of="x", profile="linux")
    assert ei.value.code == "conflict"


def test_profile_may_override_default_rule(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    s.add("a", instead_of="x")                 # default: x → a
    s.add("b", instead_of="x", profile="linux")  # linux: x → b (override allowed)
    eff = s.effective("linux")
    # the profile rule wins: heard x maps to b, not a
    x_rules = [r for r in eff.rules if r.heard.casefold() == "x"]
    assert [(r.term, r.heard) for r in x_rules] == [("b", "x")]
    # "a" is still an inherited hint even though its only correction was overridden
    assert "a" in eff.hints and "b" in eff.hints


# ---------------------------------------------------------------------------
# Rule emission + compile_rules
# ---------------------------------------------------------------------------

def test_bare_term_yields_no_rules(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    s.add("hyprland")
    assert s.effective().rules == []


def test_one_correction_yields_self_plus_correction(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    s.add("wlroots", instead_of="roters")
    rules = s.effective().rules
    assert len(rules) == 2
    assert {(r.term, r.heard) for r in rules} == {("wlroots", "wlroots"), ("wlroots", "roters")}


def test_rules_sorted_longest_heard_first(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    s.add("wlroots", instead_of="roters")
    rules = s.effective().rules
    assert rules[0].heard == "wlroots"  # 7 chars before "roters" (6)


def test_compile_rules_bare_contributes_nothing():
    assert compile_rules({"a": [], "b": []}) == []


def test_compile_rules_conflict_detected():
    with pytest.raises(VocabularyError) as ei:
        compile_rules({"a": ["x"], "b": ["x"]})
    assert ei.value.code == "conflict"


def test_compile_rules_self_rule_collision_is_conflict():
    # a's correction "b" collides with b's self-rule (heard "b")
    with pytest.raises(VocabularyError) as ei:
        compile_rules({"a": ["b"], "b": ["c"]})
    assert ei.value.code == "conflict"


# ---------------------------------------------------------------------------
# Broken store: never overwritten, mutations refused
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("payload", [
    "{not json",
    "[1, 2, 3]",
    json.dumps({"version": 2, "selected": "default", "profiles": {"default": {}}}),
    json.dumps({"version": 1, "selected": 5, "profiles": {"default": {}}}),
    json.dumps({"version": 1, "selected": "default", "profiles": []}),
    json.dumps({"version": 1, "selected": "default", "profiles": {"default": []}}),
    json.dumps({"version": 1, "selected": "default", "profiles": {"default": {"t": "notalist"}}}),
    json.dumps({"version": 1, "selected": "default", "profiles": {"default": {"t": [1]}}}),
])
def test_broken_store_raises_and_file_untouched(tmp_path, payload):
    p = tmp_path / "v.json"
    p.write_text(payload, encoding="utf-8")
    before = p.read_bytes()
    s = VocabularyStore(p)
    with pytest.raises(VocabularyError) as ei:
        s.load()
    assert ei.value.code == "broken_store"
    assert p.read_bytes() == before  # load never writes
    # reads also surface it
    with pytest.raises(VocabularyError):
        s.selection()
    with pytest.raises(VocabularyError):
        s.effective()


def test_broken_store_add_refused_before_write(tmp_path):
    p = tmp_path / "v.json"
    p.write_text("{ broken", encoding="utf-8")
    before = p.read_bytes()
    s = VocabularyStore(p)
    with pytest.raises(VocabularyError) as ei:
        s.add("foo")
    assert ei.value.code == "broken_store"
    assert p.read_bytes() == before  # mutation refused BEFORE any mkstemp/replace


def test_broken_store_error_never_embeds_file_content(tmp_path):
    p = tmp_path / "v.json"
    secret = "SECRET-TERMINAL-CONTENT"
    p.write_text('{"version": 1, "selected": "default", "profiles": '
                 f'{{"default": {{"{secret}": "notalist"}}}}}}', encoding="utf-8")
    with pytest.raises(VocabularyError) as ei:
        VocabularyStore(p).load()
    assert secret not in str(ei.value)  # privacy rule: no raw file content in messages


# ---------------------------------------------------------------------------
# Concurrency: two spawned processes × 25 adds → 50 terms, no loss
# ---------------------------------------------------------------------------

def test_concurrent_adds_no_loss(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    p = tmp_path / "v.json"
    procs = []
    for base in (0, 100):
        pr = ctx.Process(target=_concurrent_worker, args=(str(p), base, 25))
        procs.append(pr)
        pr.start()
    for pr in procs:
        pr.join(timeout=60)
        if pr.is_alive():
            pr.terminate()
            pytest.fail("concurrent worker hung")
        assert pr.exitcode == 0, f"worker exited {pr.exitcode}"
    s = VocabularyStore(p)
    terms = [t for t, _h, _i in s.listing()]
    expected = {f"term{b}_{i}" for b in (0, 100) for i in range(25)}
    assert len(terms) == 50
    assert set(terms) == expected  # nothing lost to a read-before-lock race


# ---------------------------------------------------------------------------
# Bad input → fixed codes
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["", "   ", "\t\n", "a\nb", "a\rb", 123, None, ["x"],
                                 # P1.M4.T3.S2: control/bidi values (the set is S1's
                                 # textproc.has_unsafe_controls — ESC, NUL, BEL, RLO, ZWSP,
                                 # and TAB: a tab is C0, so it is now rejected, never collapsed)
                                 "a\x1bb", "a\x00b", "a\x07b", "a\u202eb", "a\u200bb", "a\tb"])
def test_bad_term_raises_invalid_term(tmp_path, bad):
    s = VocabularyStore(tmp_path / "v.json")
    with pytest.raises(VocabularyError) as ei:
        s.add(bad)
    assert ei.value.code == "invalid_term"


def test_bad_heard_raises(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    with pytest.raises(VocabularyError) as ei:
        s.add("foo", instead_of="")
    assert ei.value.code == "invalid_term"
    with pytest.raises(VocabularyError) as ei:
        s.add("foo", instead_of=5)
    assert ei.value.code == "invalid_term"


def test_bad_heard_control_char_raises_invalid_term(tmp_path):
    """P1.M4.T3.S2: instead_of goes through the SAME validator (field name "instead-of")."""
    s = VocabularyStore(tmp_path / "v.json")
    for bad_heard in ("b\x1bar", "x\u202ey", "y\u200bz"):
        with pytest.raises(VocabularyError) as ei:
            s.add("foo", instead_of=bad_heard)
        assert ei.value.code == "invalid_term"
        assert "instead-of" in str(ei.value)  # the message names the field
        assert "\x1b" not in str(ei.value) and "\u202e" not in str(ei.value)  # never the bytes


def test_remove_rejects_control_char_in_fields(tmp_path):
    """P1.M4.T3.S2: remove() validates term AND instead_of before any write."""
    s = VocabularyStore(tmp_path / "v.json")
    s.add("foo", instead_of="bar")
    with pytest.raises(VocabularyError) as ei:
        s.remove("foo", instead_of="b\x00ar")  # NUL in the heard form
    assert ei.value.code == "invalid_term"
    with pytest.raises(VocabularyError) as ei:
        s.remove("f\x07oo", instead_of="bar")  # BEL in the term
    assert ei.value.code == "invalid_term"
    # The rejected removes changed NOTHING — the original entry is intact.
    assert s.listing() == [("foo", ["bar"], False)]


def test_control_char_message_is_fixed_words(tmp_path):
    """P1.M4.T3.S2: the rejection names the field, never echoes the raw bytes (a repr of
    a bidi override is itself an active bidi sequence in a terminal)."""
    s = VocabularyStore(tmp_path / "v.json")
    with pytest.raises(VocabularyError) as ei:
        s.add("a\u202eb")
    msg = str(ei.value)
    assert ei.value.code == "invalid_term"
    assert "term" in msg
    assert "control or bidi" in msg
    assert "a\u202eb" not in msg and "\u202e" not in msg


@pytest.mark.parametrize("heard", ["foo", "FOO", " foo ", "FoO"])
def test_heard_equal_to_term_casefold_raises_same_as_term(tmp_path, heard):
    s = VocabularyStore(tmp_path / "v.json")
    with pytest.raises(VocabularyError) as ei:
        s.add("foo", instead_of=heard)
    assert ei.value.code == "same_as_term"


def test_whitespace_collapsed_and_stripped(tmp_path):
    p = tmp_path / "v.json"
    s = VocabularyStore(p)
    s.add("  hello   world  ", instead_of="  HELLOW   WORLD ")
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["profiles"]["default"] == {"hello world": ["HELLOW WORLD"]}


# ---------------------------------------------------------------------------
# Read ops on a MISSING store create NOTHING (no file, no lock) — CRITICAL #3
# ---------------------------------------------------------------------------

def test_read_missing_store_creates_no_file_or_lock(tmp_path):
    d = tmp_path / "voice-typing"
    d.mkdir()  # the dir exists but there is no vocabulary.json
    p = d / "vocabulary.json"
    s = VocabularyStore(p)
    s.load()
    assert s.selection() == "default"
    assert s.listing() == []
    eff = s.effective()
    assert eff.profile == "default" and eff.hints == [] and eff.rules == []
    # the killer assertion: a read of a missing store leaves the dir pristine
    assert os.listdir(d) == []  # no vocabulary.json, no vocabulary.json.lock


def test_first_mutation_creates_dir_and_file(tmp_path):
    p = tmp_path / "deep" / "voice-typing" / "vocabulary.json"
    VocabularyStore(p).add("foo")
    assert p.exists()
    assert stat.S_IMODE(p.parent.stat().st_mode) == 0o700


# ---------------------------------------------------------------------------
# listing / use / selection / ChangeResult shape
# ---------------------------------------------------------------------------

def test_listing_marks_inherited(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    s.add("a")
    s.add("b", instead_of="x")
    s.add("c", profile="linux")
    assert s.listing() == [("a", [], False), ("b", ["x"], False)]
    assert s.listing("linux") == [("c", [], False), ("a", [], True), ("b", ["x"], True)]


def test_listing_unknown_profile_raises(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    s.add("a")
    with pytest.raises(VocabularyError) as ei:
        s.listing("ghost")
    assert ei.value.code == "unknown_profile"


def test_use_persists_and_is_idempotent(tmp_path):
    p = tmp_path / "v.json"
    s = VocabularyStore(p)
    s.add("a", profile="linux")
    assert s.use("linux").changed is True
    assert s.selection() == "linux"
    assert json.loads(p.read_text(encoding="utf-8"))["selected"] == "linux"
    assert s.use("linux").changed is False  # repeat is safe
    assert s.use("default").changed is True
    assert s.use("off").changed is True


def test_use_unknown_profile_raises(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    with pytest.raises(VocabularyError) as ei:
        s.use("ghost")
    assert ei.value.code == "unknown_profile"


def test_change_result_shape():
    r = ChangeResult(changed=True, profile="linux", term="foo")
    assert r.changed is True and r.profile == "linux" and r.term == "foo"


def test_effective_dataclass_shape(tmp_path):
    s = VocabularyStore(tmp_path / "v.json")
    s.add("a")
    eff = s.effective()
    assert isinstance(eff, EffectiveVocabulary)
    assert isinstance(eff.rules[0] if eff.rules else Rule("a", "a"), Rule)


# ---------------------------------------------------------------------------
# Error surface
# ---------------------------------------------------------------------------

def test_vocabulary_error_str_format():
    e = VocabularyError("conflict", "heard 'x' is taken")
    assert str(e) == "conflict: heard 'x' is taken"
    assert e.code == "conflict"
    assert e.message == "heard 'x' is taken"


# ---------------------------------------------------------------------------
# Round-004 BUG-003: a named profile's claim retires a default term's IMPLICIT
# SELF-RULE, and add() validates the prospective state (own list + merged view)
# before writing — a store built only from valid CLI commands always compiles.
# ---------------------------------------------------------------------------

def test_profile_claim_retires_default_term_self_rule(tmp_path):
    """The report's exact repro: default term 'hyperland' (with a correction → implicit
    self-rule heard 'hyperland') + profile term 'hyprland' explicitly claiming
    'Hyperland'. PRD §4.11: the profile overrides the default's rule for the same
    heard spelling — the implicit self-rule included. Previously: 'conflict' at arm
    time and the saved selection silently armed with vocabulary OFF."""
    s = VocabularyStore(tmp_path / "v.json")
    s.add("hyperland", instead_of="hyper land")                # default: self + correction
    s.add("hyprland", instead_of="Hyperland", profile="linux")  # profile claims 'Hyperland'
    eff = s.effective("linux")  # was: VocabularyError conflict
    heard_map: dict[str, str] = {}
    for r in eff.rules:
        heard_map.setdefault(r.heard.casefold(), r.term)
    assert heard_map["hyperland"] == "hyprland"    # the profile's claim wins
    assert heard_map["hyper land"] == "hyperland"  # the default's OTHER correction survives
    assert all(not (r.term == "hyperland" and r.heard.casefold() == "hyperland")
               for r in eff.rules)                  # the default self-rule is gone
    # the default term remains an inherited HINT (hints come from the raw entries)
    assert "hyperland" in eff.hints and "hyprland" in eff.hints


def test_profile_term_name_claims_default_explicit_heard(tmp_path):
    """Mirror case: a profile term whose NAME (with ≥1 correction → its self-rule)
    casefold-matches a DEFAULT term's explicit heard — the default's heard is claimed
    (the profile term's self-rule owns that spelling); the merged view compiles."""
    s = VocabularyStore(tmp_path / "v.json")
    s.add("a", instead_of="B")                        # default: heard 'B' → a
    s.add("b", instead_of="x", profile="linux")       # linux: 'b' claims 'B' via self-rule
    eff = s.effective("linux")  # was: conflict ('B' → a vs 'B' → b)
    heard_map: dict[str, str] = {}
    for r in eff.rules:
        heard_map.setdefault(r.heard.casefold(), r.term)
    assert heard_map["b"] == "b"        # the profile term's self-rule owns 'B'
    assert heard_map["x"] == "b"
    assert "a" in eff.hints             # 'a' is still an inherited hint (bare now)


def test_casefold_equal_terms_in_both_lists_compile(tmp_path):
    """default 'Hyperland' + profile 'hyperland' (casefold-equal names, both with
    corrections): the profile term's name claims the shared casefolded spelling →
    the default's self-rule is retired; every explicit correction survives."""
    s = VocabularyStore(tmp_path / "v.json")
    s.add("Hyperland", instead_of="hyper-land-1")
    s.add("Hyperland", instead_of="hyper-land-2")
    s.add("hyperland", instead_of="hyper-land-3", profile="linux")
    eff = s.effective("linux")  # was: conflict on the casefolded self-rules
    heard_map: dict[str, str] = {}
    for r in eff.rules:
        heard_map.setdefault(r.heard.casefold(), r.term)
    assert heard_map["hyper-land-1"] == "Hyperland"
    assert heard_map["hyper-land-2"] == "Hyperland"
    assert heard_map["hyper-land-3"] == "hyperland"
    assert heard_map["hyperland"] == "hyperland"   # the profile term's self-rule


def test_add_refuses_a_self_rule_collision_at_add_time(tmp_path):
    """The {A: [B], B: [C]} shape: B's heard collides with the self-rule A's heard
    already owns. The add-time validation catches it AT THE COMMAND (the store stays
    byte-identical) instead of at arm time."""
    s = VocabularyStore(tmp_path / "v.json")
    s.add("A", instead_of="B")
    with pytest.raises(VocabularyError) as ei:
        s.add("B", instead_of="C")
    assert ei.value.code == "conflict"
    assert s.listing(None) == [("A", ["B"], False)]  # the refused add wrote nothing


def test_add_refuses_a_profile_self_rule_vs_explicit_heard(tmp_path):
    """{P1: [h], P2: [g]} with casefold(P2) == casefold(h): P2's self-rule collides
    with P1's explicit heard inside the SAME profile — refused at add time."""
    s = VocabularyStore(tmp_path / "v.json")
    s.add("X", instead_of="abc", profile="linux")
    with pytest.raises(VocabularyError) as ei:
        s.add("abc", instead_of="xyz", profile="linux")  # 'abc' self-rule vs X's heard
    assert ei.value.code == "conflict"
    assert s.listing("linux") == [("X", ["abc"], False)]


def test_add_still_allows_a_bare_profile_term_that_claims_nothing(tmp_path):
    """A BARE profile term has no self-rule and claims nothing — the default list's
    rules (incl. self-rules) are untouched by it."""
    s = VocabularyStore(tmp_path / "v.json")
    s.add("hyperland", instead_of="hyper land")
    s.add("Hyperland", profile="linux")  # bare hint only
    eff = s.effective("linux")           # must compile
    heard_map: dict[str, str] = {}
    for r in eff.rules:
        heard_map.setdefault(r.heard.casefold(), r.term)
    assert heard_map["hyperland"] == "hyperland"   # the default self-rule SURVIVES
    assert "Hyperland" in eff.hints

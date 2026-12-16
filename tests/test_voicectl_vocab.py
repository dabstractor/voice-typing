"""In-process CLI tests for `voicectl vocab add|list|remove|use` (PRD §4.11, P1.M4.T2.S1).

Daemon-less by construction: the vocab group is intercepted in main() BEFORE the
top-level parse and any socket resolution — these tests patch
`_default_control_socket_path` to RAISE and delete XDG_RUNTIME_DIR, so any
accidental socket path fails the suite loudly. Exit taxonomy (BUG-009):
0 ok | 64 usage (argparse via parse_argv — NEVER 2) | 1 store error
(VocabularyError/OSError; the store file stays byte-identical on failure).

Store seam: XDG_CONFIG_HOME -> tmp_path (vocabulary.store_path honors the env at
call time), so every case writes a throwaway store and NEVER the operator's real
~/.config. The store is the source of truth for semantics (idempotence, last-
correction-keeps-hint, profile auto-create) — the CLI only formats ChangeResult.
"""
from __future__ import annotations

import pytest

from voice_typing import ctl


@pytest.fixture
def hermetic(monkeypatch, tmp_path):
    """Store under a tmp XDG_CONFIG_HOME; no runtime dir; socket resolver booby-trapped."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)

    def _boom(*a, **k):
        raise AssertionError("vocab must never resolve the control socket")

    monkeypatch.setattr(ctl, "_default_control_socket_path", _boom)
    return tmp_path


def _store_path(tmp_path):
    return tmp_path / "voice-typing" / "vocabulary.json"


# --- T11a: the §4.11 shell workflow, end to end ------------------------------------------------


def test_t11a_workflow(hermetic, capsys):
    assert ctl.main(["vocab", "add", "hyprland"]) == 0
    out = capsys.readouterr().out
    assert out == "changed: hyprland in profile default; applies on the next start\n"

    # the recognizer keeps hearing "Hyperland" -> teach the correction
    assert ctl.main(["vocab", "add", "hyprland", "--instead-of", "Hyperland"]) == 0
    out = capsys.readouterr().out
    assert out == "changed: hyprland -> Hyperland in profile default; applies on the next start\n"

    assert ctl.main(["vocab", "list"]) == 0
    out = capsys.readouterr().out
    assert out == "selected profile: default\n  hyprland  -> Hyperland\n"


def test_remove_last_correction_keeps_bare_hint(hermetic, capsys):
    """Store rule (CRITICAL #4): removing the LAST correction keeps the term a bare hint."""
    ctl.main(["vocab", "add", "hyprland", "--instead-of", "Hyperland"])
    capsys.readouterr()
    assert ctl.main(["vocab", "remove", "hyprland", "--instead-of", "Hyperland"]) == 0
    out = capsys.readouterr().out
    assert out == "changed: hyprland -> Hyperland in profile default; applies on the next start\n"
    ctl.main(["vocab", "list"])
    out = capsys.readouterr().out
    assert out == "selected profile: default\n  hyprland\n"  # bare hint kept


def test_idempotent_ops_report_unchanged(hermetic, capsys):
    ctl.main(["vocab", "add", "hyprland"])
    capsys.readouterr()
    assert ctl.main(["vocab", "add", "hyprland"]) == 0
    assert capsys.readouterr().out == "unchanged: hyprland in profile default\n"
    assert ctl.main(["vocab", "remove", "hyprland"]) == 0
    out = capsys.readouterr().out
    assert out == "changed: hyprland in profile default; applies on the next start\n"
    assert ctl.main(["vocab", "remove", "hyprland"]) == 0  # unknown term -> unchanged
    assert capsys.readouterr().out == "unchanged: hyprland in profile default\n"


def test_list_empty_shows_no_entries(hermetic, capsys):
    assert ctl.main(["vocab", "list"]) == 0
    out = capsys.readouterr().out
    assert out == "selected profile: default\nno entries\n"


def test_profile_autocreate_and_inherited_listing(hermetic, capsys):
    """`add --profile NAME` AUTO-CREATES the profile (documented store semantics, CRITICAL #3)."""
    ctl.main(["vocab", "add", "hyprland"])
    assert ctl.main(["vocab", "add", "systemd", "--profile", "linux"]) == 0  # auto-create
    capsys.readouterr()
    assert ctl.main(["vocab", "list", "--profile", "linux"]) == 0
    out = capsys.readouterr().out
    assert out == ("selected profile: default\n"
                   "  systemd\n"                 # own row (no heards)
                   "* hyprland (inherited)\n")   # inherited from default


def test_use_profile_lifecycle(hermetic, capsys):
    ctl.main(["vocab", "add", "systemd", "--profile", "linux"])
    capsys.readouterr()
    assert ctl.main(["vocab", "use", "linux"]) == 0
    assert capsys.readouterr().out == "using profile linux; applies on the next start\n"
    assert ctl.main(["vocab", "use", "linux"]) == 0  # idempotent
    assert capsys.readouterr().out == "unchanged: profile linux\n"
    assert ctl.main(["vocab", "use", "default"]) == 0
    assert capsys.readouterr().out == "using profile default; applies on the next start\n"
    assert ctl.main(["vocab", "use", "off"]) == 0
    assert capsys.readouterr().out == "using profile off; applies on the next start\n"


# --- verb-handling guards (the PRP's swallow cases: every shape must reach the sub-parser) -----


def test_verb_handling_guards(hermetic, capsys):
    assert ctl.main(["vocab", "list"]) == 0
    out = capsys.readouterr().out
    assert "selected profile: default" in out and "no entries" in out
    assert ctl.main(["vocab", "add", "hyprland"]) == 0
    assert "changed: hyprland" in capsys.readouterr().out
    assert ctl.main(["vocab", "use", "off"]) == 0
    assert "using profile off" in capsys.readouterr().out


# --- exit matrix: usage -> 64 (NEVER 2), store -> 1, success -> 0 ------------------------------


@pytest.mark.parametrize("argv", [
    ["vocab"],                    # missing verb
    ["vocab", "add"],             # missing term
    ["vocab", "bogus"],           # unknown verb
    ["vocab", "list", "--nope"],  # unknown flag
    ["vocab", "add", "a", "b"],   # extra positional
])
def test_usage_errors_exit_64_never_2(hermetic, capsys, argv):
    code = ctl.main(argv)
    assert code == 64, f"{argv} must be a 64 usage error, never 2 (BUG-009)"
    capsys.readouterr()


def test_use_unknown_profile_exit_1_file_untouched(hermetic, capsys):
    ctl.main(["vocab", "add", "hyprland"])
    capsys.readouterr()
    before = _store_path(hermetic).read_bytes()
    assert ctl.main(["vocab", "use", "nope"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("voicectl: vocab: unknown_profile: "), err
    assert _store_path(hermetic).read_bytes() == before  # refused BEFORE any write


def test_broken_store_exit_1_file_untouched(hermetic, capsys):
    """Garbage JSON -> broken_store BEFORE any write; the CLI never repairs or recreates."""
    p = _store_path(hermetic)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"{not json")
    before = p.read_bytes()
    assert ctl.main(["vocab", "list"]) == 1
    cap = capsys.readouterr()
    assert cap.out == ""  # the header never prints (selection() raises first)
    assert cap.err.startswith("voicectl: vocab: broken_store: "), cap.err
    assert p.read_bytes() == before
    assert ctl.main(["vocab", "use", "default"]) == 1  # still broken, still untouched
    capsys.readouterr()
    assert p.read_bytes() == before


def test_list_unknown_profile_exit_1(hermetic, capsys):
    assert ctl.main(["vocab", "list", "--profile", "ghost"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("voicectl: vocab: unknown_profile: "), err


def test_invalid_term_exit_1(hermetic, capsys):
    assert ctl.main(["vocab", "add", "   "]) == 1
    err = capsys.readouterr().err
    assert err.startswith("voicectl: vocab: invalid_term: "), err


# --- help surfaces -----------------------------------------------------------------------------


def test_vocab_help_exits_0_with_workflow(hermetic, capsys):
    """`vocab --help` is the SUB-parser's help: SystemExit(0) + the §4.11 workflow epilog."""
    with pytest.raises(SystemExit) as ei:
        ctl.main(["vocab", "--help"])
    assert ei.value.code == 0
    out = capsys.readouterr().out
    assert "workflow:" in out
    assert "instead-of" in out
    assert "NAME|default|off" in out


def test_top_level_help_mentions_vocab(hermetic, capsys):
    with pytest.raises(SystemExit) as ei:
        ctl.main(["--help"])
    assert ei.value.code == 0
    assert "vocab" in capsys.readouterr().out


# --- daemon-less proof ---------------------------------------------------------------------------


def test_daemon_less_every_path(hermetic, capsys):
    """XDG_RUNTIME_DIR is DELETED and the socket resolver is booby-trapped by the fixture:
    reaching socket resolution anywhere on the vocab path would raise AssertionError."""
    assert ctl.main(["vocab", "list"]) == 0
    capsys.readouterr()
    assert ctl.main(["vocab", "add", "x", "--instead-of", "y"]) == 0
    capsys.readouterr()
    assert ctl.main(["vocab", "use", "off"]) == 0
    capsys.readouterr()
    assert ctl.main(["vocab", "use", "nope"]) == 1   # error paths too
    capsys.readouterr()
    assert ctl.main(["vocab", "add"]) == 64          # usage errors too

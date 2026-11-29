"""tests/test_pi_adapter_limits.py — the always-on §4.8.1 E static scan (P1.M2.T3.S2).

PRD §4.8.1 E is a SHIPPED-CODE LAW: the Pi adapter may borrow only the prompt-border
indicator, the shortcut/command patterns, and the cancel feedback from pi-voice-stt — never
its audio capture, transcription providers, or Enter-to-send interception. This file turns
that law into a hermetic regression gate over the shipped TypeScript (no PTY, no editor, no
network — pure file reads):

  1. forbidden tokens ABSENT from every shipped .ts file (audio capture / sox / arecord /
     ffmpeg / whisper / RealtimeSTT / provider SDKs);
  2. NO import edge into a pi-voice-stt checkout (comments mentioning the attribution are
     fine — imports are not);
  3. `registerShortcut(` ABSENT from index.ts (the no-default-key policy: shortcuts are the
     opt-in registerMappings route only);
  4. Enter-to-send interception ABSENT: the wrapper's handleInput returns VOID (it observes
     and delegates — the host dispatches), and the onSubmit hook only OBSERVES then chains
     through to the app's handler (never suppresses, never sends);
  5. the adapted files named in THIRD_PARTY_NOTICES.md carry their attribution headers.

Failures here are §4.8.1 E violations — BLOCKERS for the owning task (P1.M2.T1.*), never
papered over (T10c CRITICAL #7).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ADAPTER = Path(__file__).resolve().parent.parent / "integrations" / "pi"

# The §4.8.1 E scan scope (PRP Task 4): the adapter's SHIPPED runtime files. The unit-test
# tree is deliberately NOT token-scanned: tests/test/ui-tripwire.test.ts legitimately
# ENUMERATES the forbidden tokens (it is the tripwire keeping them out of runtime code).
SHIPPED_FILES = [
    "index.ts",
    "editor.ts",
    "native-client.ts",
    "net-transport.ts",
    "protocol.ts",
    "runtime.ts",
    "session.ts",
]

FORBIDDEN_TOKENS = [
    "mediaDevices",
    "getUserMedia",
    "arecord",
    "sox",
    "ffmpeg",
    "whisper",
    "RealtimeSTT",
    "OpenAI",
    "deepgram",
    "assemblyai",
    "anthropic",
    "espeak",
]

# An import edge into the reference checkout (any module syntax; comments are fine).
IMPORT_STT_RE = re.compile(
    r"""(?:import\s[^;]*?|require\s*\(\s*|import\s*\(\s*|from\s+)["']pi-voice-stt""",
)


def _shipped_files() -> list[Path]:
    files: list[Path] = [ADAPTER / rel for rel in SHIPPED_FILES]
    files.extend(sorted((ADAPTER / "src").rglob("*.ts")))
    return [f for f in files if f.is_file()]


def _read(rel: str) -> str:
    return (ADAPTER / rel).read_text(encoding="utf-8")


def test_adapter_tree_exists() -> None:
    assert (ADAPTER / "index.ts").is_file(), "the shipped adapter is missing"
    assert (ADAPTER / "THIRD_PARTY_NOTICES.md").is_file(), "attribution doc is missing"


@pytest.mark.parametrize("token", FORBIDDEN_TOKENS)
def test_no_forbidden_token_anywhere(token: str) -> None:
    """No audio-capture / sox / ffmpeg / whisper / provider token in ANY shipped .ts file."""
    offenders: list[str] = []
    for f in _shipped_files():
        if token in f.read_text(encoding="utf-8", errors="replace"):
            offenders.append(str(f.relative_to(ADAPTER)))
    assert not offenders, f"§4.8.1 E violation: forbidden token {token!r} in {offenders}"


def test_no_import_edge_into_reference_checkout() -> None:
    """The import graph must not reference the pi-voice-stt checkout (comments only)."""
    offenders: list[str] = []
    for f in _shipped_files():
        if IMPORT_STT_RE.search(f.read_text(encoding="utf-8", errors="replace")):
            offenders.append(str(f.relative_to(ADAPTER)))
    assert not offenders, f"§4.8.1 E violation: runtime import edge into pi-voice-stt in {offenders}"


def test_no_registerShortcut_default_in_index_ts() -> None:
    """The no-default-key policy (§4.8.1 E + pi README 'Shortcuts (opt-in...)'): index.ts
    may call pi.registerShortcut ONLY inside the explicit opt-in guard (options.mappings);
    the default extension (empty options) must register NOTHING."""
    src = _read("index.ts")
    calls = [m.start() for m in re.finditer(r"pi\.registerShortcut\(", src)]
    assert calls, "opt-in shortcut route missing entirely (registerMappings wiring gone?)"
    guard = src.find("options.mappings?.length")
    assert guard != -1, "the opt-in guard (options.mappings?.length) is gone from index.ts"
    for pos in calls:
        assert pos > guard, "registerShortcut called BEFORE the options.mappings guard "
        "— a default key claim (§4.8.1 E violation)"


def test_handleInput_observes_and_delegates_never_consumes_enter() -> None:
    """No Enter-to-send interception: the wrapper's handleInput is VOID (it observes and
    delegates; the HOST dispatches submit), and bare "\n" is explicitly excluded from the
    staged-command Enter recognition (the base editor inserts it as a newline)."""
    src = _read("editor.ts")
    m = re.search(r"override handleInput\(data: string\):\s*void", src)
    assert m, "editor.ts handleInput must stay `: void` — a return type that can consume "
    "keys would enable Enter-to-send (§4.8.1 E forbidden path)"
    # The Enter matcher is the HOST's, REFERENCED not literal-called, and bare LF is
    # excluded so it can never confirm/submit.
    assert 'enterKeyMatcher(d, "enter") && d !== "\\n"' in src.replace("\\\\n", "\\n"), (
        "the staged-command isEnter must exclude bare \\n (never send on newline)"
    )


def test_onSubmit_only_observed_then_chained() -> None:
    """The onSubmit hook OBSERVES (revokes first) then CHAINS to the app's handler — it
    never suppresses submit, never sends anything itself (§4.8.1 E)."""
    src = _read("editor.ts")
    getter = re.search(
        r'get: \(\) => \(text: string\) => \{\s*\n\s*self\.onSubmitObserved\?\.\(text\);'
        r"[^}]*self\._appOnSubmit\?\.\(text\);",
        src,
    )
    assert getter, (
        "editor.ts onSubmit getter must call onSubmitObserved FIRST (revoke-before-submit) "
        "and then _appOnSubmit (chain through) — suppressing or replacing the app handler "
        "is the forbidden Enter-to-send path"
    )


def test_adapted_files_carry_attribution_headers() -> None:
    """The adapted src/ui/ units carry their pi-voice-stt attribution headers, and the
    notices table documents editor.ts's borrowed pieces.

    NAMED GAP (recorded, not fixed here — CRITICAL #7): the notices' indicator row names
    `editor.ts` among the adapted surfaces, but editor.ts carries no in-file header. The
    attribution lives in THIRD_PARTY_NOTICES.md for it; the header belongs to the owning
    task (P1.M2.T1.S6) and is recorded as a blocker in tests/ACCEPTANCE.md's T10c section.
    """
    notices = (ADAPTER / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for rel in ("src/ui/indicator.ts", "src/ui/feedback.ts", "src/ui/mappings.ts"):
        head = (ADAPTER / rel).read_text(encoding="utf-8", errors="replace")[:1200]
        assert "pi-voice-stt" in head, f"{rel} lost its attribution header"
    # editor.ts's borrowed pieces must stay DOCUMENTED in the notices table even though
    # its in-file header is the recorded gap.
    assert "editor.ts" in notices and "renderTopBorder" in notices, (
        "THIRD_PARTY_NOTICES.md stopped documenting editor.ts's borrowed indicator pieces"
    )


def test_indicator_and_cancel_feedback_are_the_borrowed_surface() -> None:
    """The borrowed surface is where §4.8.1 E allows it: the indicator and the cancel
    feedback live under src/ui/ with their attribution headers (structure lock)."""
    for rel in ("src/ui/indicator.ts", "src/ui/feedback.ts", "src/ui/mappings.ts"):
        head = (ADAPTER / rel).read_text(encoding="utf-8", errors="replace")[:1200]
        assert "pi-voice-stt" in head, f"{rel} lost its attribution header"

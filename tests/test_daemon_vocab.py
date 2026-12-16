"""tests/test_daemon_vocab.py — P1.M4.T3.S2: the daemon applies a personal vocabulary at EVERY
arm (PRD §4.11 / BUG-005; architecture contract 4).

Seam: REAL-constructor daemons (test_daemon._make_daemon) + a fake primable host through the
REAL _load_host/_start_fenced/_arm — no threads, no GPU, no real store. Hermeticity: the
conftest autouse `_hermetic_vocabulary_store` fixture redirects voice_typing.vocabulary.store_path
to a per-test tmp path, so the REAL __init__'s `default_store()` resolves there (never ~/.config)
and the strict-fake suites stay green on a machine WITH a real store.

Pinned rows (PRP Success Criteria (a)-(i)):
  * every arm resolves the profile; T11a — a FILE-ONLY store.use() changes the NEXT arm with the
    SAME host object (no _load_host reload);
  * precedence: explicit vocab > adapter vocabulary_profile > saved selection; "off" NEVER reads
    the store;
  * broken/unreadable store -> arm PROCEEDS (unavailable + ONE codes-only warning); unknown
    EXPLICIT -> arm REFUSED (fixed words, no load, no prime, no state advance);
  * hints ride the primer as a CONDITIONAL keyword (warm unseeded arms included; never
    hotwords=None; a strict fake never sees entries it cannot accept);
  * counts mirror into _vocab; no-primer host -> unavailable; status armed vs idle (raw dangling
    saved selection); _arm resets the session; _vocab.rules is the T4 hand-off;
  * HERMETIC-1 (__new__ daemon, no _store: nothing read) and HERMETIC-2 (real constructor
    resolves the fixture-redirected tmp path — the empty tmp store is exactly what keeps the
    117 _make_daemon sites + native strict fakes green, with a FAILING-CAPABLE negative control);
  * ctl renders ONE counts-only vocabulary line (positive + negative).
"""
from __future__ import annotations

import json
import logging

import test_daemon as td  # noqa: E402 — repo convention: sibling-fake imports
import voice_typing.daemon as daemon
import voice_typing.vocabulary as vocabulary_mod
from voice_typing.vocabulary import VocabularyStore


class _VocabPrimeResult:
    """Duck-typed PrimeResult + the S1 hotword count fields (consumed by attribute)."""

    def __init__(self, state, tokens=None, hotwords_state="none",
                 hotwords_applied=0, hotwords_omitted=0):
        self.state = state
        self.tokens = tokens
        self.hotwords_state = hotwords_state
        self.hotwords_applied = hotwords_applied
        self.hotwords_omitted = hotwords_omitted


class _VocabFakeHost:
    """Minimal primable host for the REAL _load_host/_start_fenced/_arm (no spawn, no CUDA).

    prime_prompt records (text, timeout, extra) — extra is how a row proves hotwords= rode as a
    KEYWORD. Counts: `counts=(state, applied, omitted)` overrides; by default applied mirrors the
    hints actually received (a row asserting applied==1 proves the WIRE carried exactly one).
    """

    def __init__(self, *, prime_state=None, counts=None, hotwords_state="applied"):
        self.device = {"context_prompt": True, "model": "fake-model"}
        self.is_alive = True
        self.mic: list[bool] = []
        self.prime_calls: list[tuple] = []
        self._prime_state = prime_state
        self._counts = counts
        self._hotwords_state = hotwords_state

    def spawn(self):
        return True

    def set_microphone(self, on):
        self.mic.append(bool(on))

    def prime_prompt(self, text, *, timeout=5.0, **extra):
        self.prime_calls.append((text, timeout, extra))
        if self._counts is not None:
            hs, ap, om = self._counts
        else:
            hs, ap, om = self._hotwords_state, len(extra.get("hotwords") or []), 0
        state = self._prime_state if self._prime_state is not None else (
            "applied" if text else "clear")
        return _VocabPrimeResult(state=state, tokens=7 if text else None,
                                 hotwords_state=hs, hotwords_applied=ap, hotwords_omitted=om)


class _StrictFakeHost:
    """tests/test_daemon.py:6041 shape — NO **kwargs: hotwords= must NEVER arrive (CRITICAL #5b).

    If the daemon ever sends hotwords= to this host, the call raises TypeError inside the fence's
    defensive except -> result None -> a seeded arm returns 'seed-unconfirmed' (fail-closed)."""

    def __init__(self):
        self.device = {"context_prompt": True}
        self.is_alive = True
        self.mic: list[bool] = []
        self.prime_calls: list[tuple] = []

    def spawn(self):
        return True

    def set_microphone(self, on):
        self.mic.append(bool(on))

    def prime_prompt(self, text, *, timeout=5.0):
        self.prime_calls.append((text, timeout))
        return _VocabPrimeResult(state="applied" if text else "clear",
                                 tokens=7 if text else None)


class _NoPrimerHost:
    """A host WITHOUT prime_prompt (CRITICAL #7): vocabulary unavailable, arm proceeds."""

    def __init__(self):
        self.device = {"context_prompt": False}
        self.is_alive = True
        self.mic: list[bool] = []

    def spawn(self):
        return True

    def set_microphone(self, on):
        self.mic.append(bool(on))


def _factory_for(host, spawns=None):
    """host_factory for _load_host (6 positional args — the test-fake branch); counts spawns."""

    def _factory(cfg, feedback, latency, on_final, on_partial, on_speech, **kw):
        if spawns is not None:
            spawns.append(1)
        return host

    return _factory


def _daemon_with(host, spawns=None):
    """A REAL-constructor daemon (hermetic cfg, LAZY boot — no injected recorder, so _load_host
    reaches the host_factory and the REAL _arm drives `host`; the __init__ seeds every attribute
    _arm touches — CRITICAL #9's real-constructor requirement, via the suite's lazy pattern)."""
    d, _fb = td._make_lazy_daemon(host_factory=_factory_for(host, spawns))
    return d


# --- the happy path: arm -> primer hints -> counts installed by the REAL _arm --------------


def test_arm_primes_with_default_profile_hints(tmp_path):
    VocabularyStore(vocabulary_mod.store_path()).add("zed")   # default profile: one term
    host = _VocabFakeHost()
    d = _daemon_with(host)
    out = d.start()                                           # warm UNSEEDED arm
    assert out.ok and out.reason == "ok"
    text, _timeout, extra = host.prime_calls[-1]
    assert text is None                                       # warm clear+hints (S1 contract)
    assert extra.get("hotwords") == ["zed"]                   # the KEYWORD rode the wire
    assert d._vocab.profile == "default"
    assert d._vocab.applied == 1                              # derived from the RECEIVED hints
    assert d._vocab.state == "ok" and d._vocab.reason == ""
    assert d._vocab.hints_total == 1


def test_t11a_file_only_use_changes_next_arm_same_host(tmp_path):
    """PRD test-plan T11a: store.use('linux') on disk (NO daemon call) changes the NEXT arm;
    the resident host is reused (same object, ONE spawn) — no _load_host reload."""
    st = VocabularyStore(vocabulary_mod.store_path())
    st.add("hyprland", profile="linux")                       # default stays EMPTY
    host = _VocabFakeHost()
    spawns: list = []
    d = _daemon_with(host, spawns)
    assert d.start().ok
    assert host.prime_calls == []                             # empty default: no primer at all
    st.use("linux")                                           # FILE ONLY — no daemon involvement
    assert d.start().ok
    _text, _timeout, extra = host.prime_calls[-1]
    assert extra.get("hotwords") == ["hyprland"]              # the NEW profile's hints
    assert d._vocab.profile == "linux"
    assert d._host is host                                    # SAME host object
    assert len(spawns) == 1                                   # NO reload/respawn


def test_precedence_explicit_over_profile_over_saved(tmp_path):
    st = VocabularyStore(vocabulary_mod.store_path())
    st.add("w1", profile="work")
    st.add("hyprland", profile="linux")
    st.use("linux")                                           # the saved selection
    host = _VocabFakeHost()
    d = _daemon_with(host)
    # 1. explicit vocab kwarg wins over the adapter profile
    assert d._start_fenced(None, vocab="work", vocabulary_profile="linux").ok
    assert host.prime_calls[-1][2]["hotwords"] == ["w1"]
    # 2. the adapter profile wins over the saved selection
    assert d._start_fenced(None, vocabulary_profile="work").ok
    assert host.prime_calls[-1][2]["hotwords"] == ["w1"]
    # 3. neither given: the saved selection resolves
    assert d._start_fenced(None).ok
    assert host.prime_calls[-1][2]["hotwords"] == ["hyprland"]


def test_off_never_reads_the_store(tmp_path):
    VocabularyStore(vocabulary_mod.store_path()).add("zed")
    VocabularyStore(vocabulary_mod.store_path()).add("hyprland", profile="linux")
    host = _VocabFakeHost()
    d = _daemon_with(host)

    def _boom(*a, **k):
        raise AssertionError("the store must NOT be consulted when the choice is 'off'")

    d._store.effective = _boom
    d._store.selection = _boom
    n_calls = len(host.prime_calls)
    out = d._start_fenced(None, vocab="off", vocabulary_profile="work")   # off wins over both
    assert out.ok
    assert d._vocab.state == "off" and d._vocab.profile == "off"
    assert d._vocab.hints_total == 0
    assert len(host.prime_calls) == n_calls                   # no primer: no hints to send


# --- failure taxonomy: broken store proceeds; unknown EXPLICIT refuses ----------------------


def test_broken_store_arms_with_one_code_warning(tmp_path, caplog):
    path = vocabulary_mod.store_path()
    VocabularyStore(path).add("zed")
    path.write_text("{not json", encoding="utf-8")            # malformed AFTER seeding
    host = _VocabFakeHost()
    d = _daemon_with(host)
    with caplog.at_level(logging.WARNING, logger="voice_typing.daemon"):
        out = d.start()
    assert out.ok                                             # the arm PROCEEDS (CRITICAL #2)
    assert d._vocab.state == "unavailable"
    assert d._vocab.reason == "broken_store"
    code_warns = [r for r in caplog.records if "broken_store" in r.getMessage()]
    assert len(code_warns) == 1                               # EXACTLY ONE warning
    joined = " ".join(r.getMessage() for r in caplog.records)
    assert "zed" not in joined and "hyprland" not in joined   # codes only, never entries


def test_unreadable_store_maps_io_error(tmp_path):
    host = _VocabFakeHost()
    d = _daemon_with(host)

    def _boom(*a, **k):
        raise OSError(5, "Input/output error")

    d._store.effective = _boom
    out = d.start()
    assert out.ok
    assert d._vocab.state == "unavailable" and d._vocab.reason == "io_error"


def test_unknown_explicit_refuses_without_load_or_state(tmp_path):
    VocabularyStore(vocabulary_mod.store_path()).add("zed")
    host = _VocabFakeHost()
    spawns: list = []
    d = _daemon_with(host, spawns)
    out = d.start(vocab="nope")
    assert out.ok is False
    assert out.reason == "vocab-unknown"                      # fixed words, no entries
    assert spawns == [] and d._host is None                   # NO load, no prime
    assert host.prime_calls == []
    assert d._vocab_pending is None                           # nothing stashed
    assert d._vocab.state == "none"                           # never armed-active


def test_unknown_adapter_profile_refuses(tmp_path):
    VocabularyStore(vocabulary_mod.store_path()).add("zed")
    host = _VocabFakeHost()
    spawns: list = []
    d = _daemon_with(host, spawns)
    out = d._start_fenced(None, vocabulary_profile="nope")
    assert out.ok is False and out.reason == "vocab-unknown"
    assert spawns == [] and d._vocab.state == "none"


def test_dangling_saved_selection_degrades_not_refuses(tmp_path):
    """A DANGLING saved name is not explicit: the arm PROCEEDS (unavailable + code), unlike an
    unknown explicit name (CRITICAL #2/#3)."""
    st = VocabularyStore(vocabulary_mod.store_path())
    st.add("hyprland", profile="linux")
    st.use("linux")
    data = json.loads(vocabulary_mod.store_path().read_text(encoding="utf-8"))
    data["selected"] = "ghost"                                # dangling saved selection
    vocabulary_mod.store_path().write_text(json.dumps(data), encoding="utf-8")
    host = _VocabFakeHost()
    d = _daemon_with(host)
    out = d.start()
    assert out.ok                                             # proceeds — not a refusal
    assert d._vocab.state == "unavailable"
    assert d._vocab.reason == "unknown_profile"


# --- the primer seam: conditional kwargs, strict fakes, counts ------------------------------


def test_no_hints_strict_fake_never_sees_hotwords(tmp_path):
    """A resolvable-but-EMPTY profile: zero hints -> NO hotwords kwarg at all -> the strict fake
    (no **kwargs) survives a SEEDED arm (CRITICAL #5b)."""
    VocabularyStore(vocabulary_mod.store_path())              # empty store: default -> no terms
    host = _StrictFakeHost()
    d = _daemon_with(host)
    out = d.start_with_seed("hello")
    assert out.ok and out.reason == "seed-applied"            # NOT 'seed-unconfirmed'
    assert host.prime_calls and host.prime_calls[-1][0] == "hello"
    assert d._vocab.hints_total == 0 and d._vocab.state == "ok"


def test_counts_mirror_into_vocab(tmp_path):
    VocabularyStore(vocabulary_mod.store_path()).add("zed")
    host = _VocabFakeHost(counts=("applied", 2, 1))
    d = _daemon_with(host)
    assert d.start().ok
    assert d._vocab.applied == 2 and d._vocab.omitted == 1
    assert d._vocab.state == "ok"


def test_host_reports_hotwords_unavailable_arm_proceeds(tmp_path):
    VocabularyStore(vocabulary_mod.store_path()).add("zed")
    host = _VocabFakeHost(hotwords_state="unavailable")
    d = _daemon_with(host)
    assert d.start().ok                                       # the arm PROCEEDS
    assert d._vocab.state == "unavailable"
    assert d._vocab.reason == "unavailable"                   # str(hotwords_state)


def test_no_primer_host_vocabulary_unavailable(tmp_path):
    VocabularyStore(vocabulary_mod.store_path()).add("zed")
    host = _NoPrimerHost()
    d = _daemon_with(host)
    assert d.start().ok                                       # CRITICAL #7: arm proceeds
    assert d._vocab.state == "unavailable" and d._vocab.reason == "no_primer"


# --- hermeticity: the conftest fixture + the daemon-side guard ------------------------------


def test_hermetic1_new_daemon_without_store_never_reads(tmp_path):
    """HERMETIC-1: a __new__ daemon (NO _store attribute) + a hints-bearing store planted WHERE
    store_path points -> resolution returns state "none" with EMPTY hints: nothing is read."""
    VocabularyStore(vocabulary_mod.store_path()).add("zed")   # planted at the fixture tmp path
    d = daemon.VoiceTypingDaemon.__new__(daemon.VoiceTypingDaemon)
    assert not hasattr(d, "_store")
    sess, hints, refusal = d._resolve_vocab(None, None)
    assert refusal is None
    assert sess.state == "none" and sess.hints_total == 0
    assert hints == []                                        # NEVER read the planted store


def test_hermetic2_real_constructor_resolves_fixture_path(tmp_path):
    """HERMETIC-2 (the real-constructor proof — corrected per the preflight defect): with the
    autouse fixture ACTIVE, the REAL __init__'s store IS the fixture-redirected tmp path (never
    ~/.config); with NO store planted, a strict-fake seeded arm still applies — the empty tmp
    store resolves to zero hints, so no hotwords kwarg is ever sent."""
    host = _StrictFakeHost()
    d = _daemon_with(host)
    # the real constructor resolved the REDIRECTED path — not the operator's real config
    assert d._store.path == vocabulary_mod.store_path()
    assert d._store.path == tmp_path / "vocabulary.json"
    assert not d._store.path.exists()                         # nothing planted: empty tmp store
    out = d.start_with_seed("hello")
    assert out.ok and out.reason == "seed-applied"            # NOT 'seed-unconfirmed'
    assert host.prime_calls[-1][0] == "hello"                 # strict fake survived: no hotwords


def test_hermetic2_negative_control_planted_store_reaches_strict_fake(tmp_path):
    """FAILING-CAPABLE control: plant a hints-bearing store at the SAME tmp default path -> the
    strict fake (no **kwargs) DOES receive hotwords -> TypeError -> 'seed-unconfirmed'. This is
    exactly what the fixture's empty tmp path prevents for the 117 _make_daemon sites + the
    native strict fakes (tests/test_native_socket.py:80, tests/native_editor_harness.py:175)."""
    VocabularyStore(vocabulary_mod.store_path()).add("zed")
    host = _StrictFakeHost()
    d = _daemon_with(host)
    out = d.start_with_seed("hello")
    assert out.ok is False and out.reason == "seed-unconfirmed"


# --- status: armed vs idle, the _arm reset, the T4 rules hand-off ---------------------------


def test_status_armed_vs_idle(tmp_path):
    st = VocabularyStore(vocabulary_mod.store_path())
    st.add("zed")
    st.add("hyprland", profile="linux")
    st.use("linux")
    host = _VocabFakeHost(counts=("applied", 2, 1))
    d = _daemon_with(host)
    # IDLE: the saved selection, resolved (counts 0 — nothing primed this session)
    snap = d.status_snapshot()
    assert snap["vocabulary_profile"] == "linux"
    assert snap["vocabulary_hints"] == {"state": "ok", "applied": 0, "omitted": 0}
    # ARMED: the ACTIVE choice + the primed counts from the committed session
    assert d.start().ok
    snap = d.status_snapshot()
    assert snap["vocabulary_profile"] == "linux"
    assert snap["vocabulary_hints"] == {"state": "ok", "applied": 2, "omitted": 1}


def test_status_idle_dangling_saved_is_raw_unavailable(tmp_path):
    """CRITICAL #8: a dangling saved name is reported RAW with state unavailable + its code —
    NEVER silently "default"."""
    st = VocabularyStore(vocabulary_mod.store_path())
    st.add("hyprland", profile="linux")
    st.use("linux")
    path = vocabulary_mod.store_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    data["selected"] = "ghost"
    path.write_text(json.dumps(data), encoding="utf-8")
    d = _daemon_with(_VocabFakeHost())
    snap = d.status_snapshot()
    assert snap["vocabulary_profile"] == "ghost"
    assert snap["vocabulary_hints"]["state"] == "unavailable"
    assert snap["vocabulary_hints"]["reason"] == "unknown_profile"


def test_direct_arm_installs_fresh_session(tmp_path):
    """CRITICAL #9 (one install/reset mechanism): a direct _arm() with nothing pending installs
    fresh defaults; the fenced commit is the ONLY stasher."""
    VocabularyStore(vocabulary_mod.store_path()).add("zed")
    host = _VocabFakeHost()
    d = _daemon_with(host)
    assert d.start().ok
    assert d._vocab.profile == "default"                      # installed by the fenced commit
    d._arm()                                                  # direct: nothing pending
    assert d._vocab.state == "none" and d._vocab.profile == ""
    assert d._vocab_pending is None


def test_vocab_rules_handoff_populated(tmp_path):
    """(g): _vocab.rules mirrors EffectiveVocabulary.rules — the P1.M4.T4.S1/S2 hand-off
    (correction application is T4's, NOT this task's)."""
    st = VocabularyStore(vocabulary_mod.store_path())
    st.add("hyprland", instead_of="hypreland", profile="linux")   # a correction entry
    st.use("linux")
    host = _VocabFakeHost()
    d = _daemon_with(host)
    assert d.start().ok
    eff = VocabularyStore(vocabulary_mod.store_path()).effective("linux")
    assert d._vocab.rules == eff.rules                        # the hand-off mirrors the store
    assert any(r.term == "hyprland" and r.heard == "hypreland" for r in d._vocab.rules)


# --- ctl rendering: ONE counts-only line (pure renderer, positive + negative) ---------------


def test_ctl_renders_vocabulary_line_counts_only():
    import voice_typing.ctl as ctl
    snap = {"ok": True, "listening": True, "vocabulary_profile": "linux",
            "vocabulary_hints": {"state": "ok", "applied": 2, "omitted": 1}}
    text, code = ctl.format_result("status", snap)
    assert code == 0
    lines = [ln for ln in text.splitlines() if ln.startswith("vocabulary:")]
    assert lines == ["vocabulary: linux · hints 2 applied, 1 omitted"]
    assert "hyprland" not in text                             # entries NEVER render


def test_ctl_no_vocabulary_line_when_keys_absent():
    import voice_typing.ctl as ctl
    text, code = ctl.format_result("status", {"ok": True, "listening": True})
    assert code == 0
    assert "vocabulary:" not in text                          # older daemon: no line at all


def test_ctl_off_and_unavailable_lines():
    import voice_typing.ctl as ctl
    text, _ = ctl.format_result("status", {"ok": True, "vocabulary_profile": "off",
                                           "vocabulary_hints": {"state": "off", "applied": 0,
                                                                "omitted": 0}})
    assert "vocabulary: off" in text
    text, _ = ctl.format_result("status", {"ok": True, "vocabulary_profile": "linux",
                                           "vocabulary_hints": {"state": "unavailable",
                                                                "applied": 0, "omitted": 0,
                                                                "reason": "broken_store"}})
    assert "vocabulary: unavailable (broken_store)" in text


def test_ctl_renders_real_daemon_snapshot(tmp_path):
    """Integration: the REAL daemon's armed snapshot flows through the PURE ctl renderer."""
    import voice_typing.ctl as ctl
    VocabularyStore(vocabulary_mod.store_path()).add("zed")
    host = _VocabFakeHost(counts=("applied", 1, 0))
    d = _daemon_with(host)
    assert d.start().ok
    text, code = ctl.format_result("status", {"ok": True, **d.status_snapshot()})
    assert code == 0
    assert "vocabulary: default · hints 1 applied, 0 omitted" in text

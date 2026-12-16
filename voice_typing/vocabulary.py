"""Personal-vocabulary store — PRD §4.11 data layer (P1.M4.T1.S1, BUG-005).

Stdlib only (json, os, fcntl, tempfile, pathlib, dataclasses, contextlib). The
store is a single JSON document; consumers (S2 `correct()`, the `voicectl vocab`
CLI, the daemon arm path, adapters) are fenced OUT of this module.

File schema (ordered dicts → deterministic listing; written with
``json.dump(..., ensure_ascii=False, indent=2)`` + a trailing newline)::

    {"version": 1,
     "selected": "default",
     "profiles": {"default": {"<term>": ["<heard>", ...]}, "<name>": {...}}}

A term with NO corrections is a HINT ONLY (it yields no rewrite rule — ``correct()``
must never rewrite casing with no correction configured). A term WITH ≥1 correction
also normalizes case variants of its preferred spelling (the self-rule, heard = term).

Precedence (``effective(choice)``):
  - ``choice=None`` → the SAVED ``selected``; a DANGLING saved name (profile gone)
    resolves to the default list (documented; ``selection()`` still reports the raw
    value so the CLI can repair it).
  - ``"default"`` → the DEFAULT LIST explicitly, regardless of the saved selection
    (an explicit choice beats the saved one).
  - ``"off"`` → empty vocabulary (profile "off"); nothing deleted.
  - a named profile → default entries + profile entries; the profile's rule WINS per
    heard spelling (a profile may override a default rule; it may not map one heard
    to two of its own terms — ``conflict``). Round-004 BUG-003: the profile's claim
    covers the profile terms' IMPLICIT SELF-RULES too — a spelling a profile term
    owns (explicit heard, or the term's own name when it has ≥1 correction) retires
    the default term's self-rule for that spelling, so a store built from valid CLI
    commands always compiles; ``add`` validates the profile's own list AND the merged
    view before writing (a conflict surfaces at the command, never at arm time).
  - any other string → ``unknown_profile``.

Locking / atomicity (sidecar design; mirrors feedback.py's proven write path):
  - Mutations: ``flock(LOCK_EX)`` on ``<file>.lock`` FIRST, then open + RE-READ the
    store INSIDE the lock, validate, modify, ``mkstemp`` (in the target dir, 0o600)
    + ``os.replace``. Reading before the lock would lose a concurrent writer's
    update — the lock-before-read order is the correctness contract.
  - Reads: ``LOCK_SH`` only when the store file EXISTS; a missing store returns the
    empty default schema WITHOUT creating the file or the sidecar lock (no O_CREAT),
    so a machine with an empty ``voice-typing/`` dir never gets a stray ``.lock``.
  - The sidecar lock file is never unlinked (unlink-under-flock race); it is advisory.
  - A BROKEN store (bad JSON, non-object root, ``version != 1``, wrong shapes) raises
    ``broken_store`` with the file byte-identical; mutations are refused BEFORE any
    mkstemp/replace — a broken store is never silently overwritten.

Error codes (``VocabularyError.code``; ``str(e) == f"{code}: {message}"``; messages
carry field/profile/heard names as typed by the user but NEVER raw file content):
``invalid_term`` | ``same_as_term`` | ``conflict`` | ``unknown_profile`` |
``broken_store`` | ``io_error``.
"""
from __future__ import annotations

import json
import os
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from collections.abc import Iterable

import fcntl

from voice_typing.textproc import has_unsafe_controls  # P1.M4.T3.S1: the ONE definition of the unsafe set

SCHEMA_VERSION = 1

# Fixed error codes (the set is part of the contract; see module docstring).
_CODES = ("invalid_term", "same_as_term", "conflict", "unknown_profile",
          "broken_store", "io_error")


class VocabularyError(Exception):
    """Fixed-code vocabulary fault. ``str(e) == f"{code}: {message}"``.

    Messages carry user-typed field/profile/heard names for actionability but NEVER
    raw file bytes or JSON excerpts (privacy rule — a broken store's content must not
    leak through an error string).
    """

    def __init__(self, code: str, message: str):
        if code not in _CODES:  # pragma: no cover - programming guard
            raise ValueError(f"unknown vocabulary error code {code!r}")
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class Rule:
    """One case-insensitive whole-word rewrite: heard → term (user's exact casing)."""

    term: str
    heard: str


@dataclass(frozen=True)
class ChangeResult:
    """Outcome of one mutating op (idempotent no-ops report ``changed=False``)."""

    changed: bool
    profile: str
    term: str


@dataclass(frozen=True)
class EffectiveVocabulary:
    """The resolved hand-off consumed by S2 (hints + rules) and status (counts).

    ``hints``: own (profile) terms first, then inherited (default-only) terms, in
    insertion order — the daemon feeds them to the hotword budget in this order so a
    tight budget drops inherited terms last. ``own``/``inherited`` are counts only.
    """

    profile: str
    hints: list[str] = field(default_factory=list)
    own: int = 0
    inherited: int = 0
    rules: list[Rule] = field(default_factory=list)


def store_path(xdg_config_home: str | None = None, home: str | None = None) -> Path:
    """``<base>/voice-typing/vocabulary.json``; explicit args > $XDG_CONFIG_HOME.

    XDG unset/EMPTY/whitespace → ``~/.config`` (the exact config.py rule); ``home``
    overrides ``~`` for the fallback (test seam).
    """
    base = xdg_config_home
    if base is None:
        base = os.environ.get("XDG_CONFIG_HOME", "")
    base = base.strip()
    if not base:
        home_dir = home if home is not None else os.path.expanduser("~")
        base = os.path.join(home_dir, ".config")
    return Path(base) / "voice-typing" / "vocabulary.json"


def default_store() -> VocabularyStore:
    """The store at the operator's default path."""
    return VocabularyStore(store_path())


def _clean_field(value, field_name: str) -> str:
    """Normalize a user-supplied term/heard/profile name.

    str, single-line, non-empty after strip; internal whitespace runs collapsed.
    Multi-line is rejected (a term is one line); ``"  a   b  "`` → ``"a b"``.
    Control and bidi characters (ESC/NUL/BEL, zero-width, bidi overrides — the set
    defined by ``textproc.has_unsafe_controls``) are REJECTED with a fixed-words
    message; a user-taught term is never silently stripped. Tabs are controls.
    """
    if not isinstance(value, str):
        raise VocabularyError("invalid_term", f"{field_name} must be a string")
    if "\n" in value or "\r" in value:
        raise VocabularyError("invalid_term", f"{field_name} must be single-line")
    if has_unsafe_controls(value):  # RAW value — before the collapse could hide tabs/controls
        raise VocabularyError("invalid_term", f"{field_name} must not contain control or bidi characters")
    cleaned = " ".join(value.split())
    if not cleaned:
        raise VocabularyError("invalid_term", f"{field_name} must not be empty")
    return cleaned


def _empty_schema() -> dict:
    return {"version": SCHEMA_VERSION, "selected": "default",
            "profiles": {"default": {}}}


def _parse_strict(raw: str) -> dict:
    """Validate the on-disk document; ``broken_store`` on ANY shape fault.

    Messages are generic (never interpolate file-derived values).
    """
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise VocabularyError("broken_store", "store file is not valid JSON")
    except UnicodeDecodeError:  # pragma: no cover - read_text decodes first
        raise VocabularyError("broken_store", "store file is not valid UTF-8")
    if not isinstance(data, dict):
        raise VocabularyError("broken_store", "store root must be a JSON object")
    if data.get("version") != SCHEMA_VERSION:
        raise VocabularyError("broken_store", "unsupported store version")
    if not isinstance(data.get("selected"), str):
        raise VocabularyError("broken_store", "'selected' must be a string")
    profiles = data.get("profiles")
    if not isinstance(profiles, dict):
        raise VocabularyError("broken_store", "'profiles' must be a JSON object")
    for entries in profiles.values():
        if not isinstance(entries, dict):
            raise VocabularyError("broken_store", "a profile value must be a JSON object")
        for heards in entries.values():
            if not isinstance(heards, list) or not all(isinstance(h, str) for h in heards):
                raise VocabularyError("broken_store",
                                      "a term must map to a list of string corrections")
    return data


def compile_rules(entries: dict[str, list[str]], *,
                  retire_terms: "Iterable[str]" = ()) -> list[Rule]:
    """Compile a term→corrections dict into sorted rewrite rules.

    A term yields the self-rule (heard = term, case-insensitive) ONLY when it has ≥1
    correction; a bare term yields NO rule (hint only). Corrections add one rule each.
    Within one effective list a heard spelling maps to exactly one term (casefold):
    a violation raises ``conflict`` (defense in depth — add/remove validate per
    profile; this re-validates the merged view). Sorted longest-heard-first, ties
    lexicographic.

    ``retire_terms`` (round-004 BUG-003) names terms whose IMPLICIT SELF-RULE must
    NOT compile: a named profile claimed that spelling (casefold) for a different
    term — PRD §4.11 "a profile overrides the default's rule for the same heard
    spelling" covers the implicit self-rule exactly like an explicit heard. Explicit
    corrections of retired terms are untouched.
    """
    retire = set(retire_terms)
    owner: dict[str, str] = {}  # casefold(heard) -> owning term
    candidates: list[Rule] = []
    for term, heards in entries.items():
        if heards and term not in retire:  # self-rule only for terms WITH corrections
            candidates.append(Rule(term=term, heard=term))
        candidates.extend(Rule(term=term, heard=h) for h in heards)
    for rule in candidates:
        key = rule.heard.casefold()
        prior = owner.get(key)
        if prior is not None and prior != rule.term:
            raise VocabularyError(
                "conflict",
                f"heard spelling {rule.heard!r} maps to both {prior!r} and {rule.term!r}")
        owner[key] = rule.term
    # de-dup redundant casefold-equal heard spellings within one term
    seen: set[str] = set()
    rules: list[Rule] = []
    for rule in candidates:
        key = rule.heard.casefold()
        if key in seen:
            continue
        seen.add(key)
        rules.append(rule)
    rules.sort(key=lambda r: (-len(r.heard), r.heard))
    return rules


def _merge_profile_entries(default_entries: dict[str, list[str]],
                           profile_entries: dict[str, list[str]]
                           ) -> tuple[dict[str, list[str]], set[str]]:
    """Merge default + named-profile entries for one effective list.

    Returns ``(merged, retired)``. A named profile ADDS to the default list and
    OVERRIDES the default's rule for the same heard spelling (casefold): default-owned
    heards claimed by a profile term are dropped (the profile's rule wins). A term
    present in BOTH unions its corrections (default heards another profile term
    claims still drop). A default term whose every correction was overridden leaves
    the merged rules (it remains an inherited HINT — hints are computed from the raw
    entries, not this).

    ``retired`` (round-004 BUG-003) names the default terms whose IMPLICIT SELF-RULE
    must not compile: a profile claim owns that spelling for a different term. A
    profile claim is an explicit heard OR a profile term's own name (when that term
    has ≥1 correction — the self-rule a term with corrections normalizes); a bare
    profile term claims nothing. Without this, a store built ONLY from valid CLI
    commands failed to compile (a default term's self-rule colliding with a profile
    claim) and the saved selection silently armed with vocabulary OFF.
    """
    # Profile claims: explicit heards + the profile terms' own self-rules.
    claimed: dict[str, str] = {}  # casefold(spelling) -> owning profile term
    for term, heards in profile_entries.items():
        if heards:
            claimed.setdefault(term.casefold(), term)  # the profile term's self-rule
        for h in heards:
            claimed.setdefault(h.casefold(), term)
    merged: dict[str, list[str]] = {}
    retired: set[str] = set()
    for term, heards in default_entries.items():
        owner = claimed.get(term.casefold())
        if owner is not None and owner != term:
            retired.add(term)  # the profile owns this spelling → retire the self-rule
        if term in profile_entries:
            continue  # the profile-owned union below carries this term
        kept = [h for h in heards if h.casefold() not in claimed]
        if kept:
            merged[term] = kept
        # else: fully overridden → no rules from this term (still an inherited HINT)
    for term, heards in profile_entries.items():
        if term in default_entries:
            # Same term in both → union: the profile's heards, then the default's that
            # no OTHER profile term claims (casefold-compare).
            have = {h.casefold() for h in heards}
            extra = [h for h in default_entries[term]
                     if h.casefold() not in have
                     and claimed.get(h.casefold()) in (None, term)]
            merged[term] = list(heards) + extra
        else:
            merged[term] = list(heards)
    return merged, retired


class VocabularyStore:
    """The on-disk personal-vocabulary store (see module docstring for the contract)."""

    def __init__(self, path: Path):
        self.path = Path(path)

    # ---- locking ------------------------------------------------------------
    @contextmanager
    def _flock(self, exclusive: bool) -> Iterator[None]:
        """Sidecar ``<file>.lock`` (0o600, never unlinked). Caller ensures the dir."""
        lock_path = self.path.with_name(self.path.name + ".lock")
        try:
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError as e:
            raise VocabularyError("io_error", f"cannot open store lock: {e}") from e
        try:
            fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        except OSError as e:
            os.close(fd)
            raise VocabularyError("io_error", f"cannot lock store: {e}") from e
        try:
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    @contextmanager
    def _read_lock(self) -> Iterator[None]:
        with self._flock(exclusive=False):
            yield

    @contextmanager
    def _write_lock(self) -> Iterator[None]:
        directory = os.path.dirname(self.path) or "."
        try:
            os.makedirs(directory, exist_ok=True)
            os.chmod(directory, 0o700)  # deterministic regardless of umask
        except OSError as e:
            raise VocabularyError("io_error", f"cannot create store directory: {e}") from e
        with self._flock(exclusive=True):
            yield

    # ---- reads (NO side effects on a missing store) ---------------------------
    def _read_state(self) -> dict:
        """LOCK_SH read when the store exists; else the empty schema, creating NOTHING.

        The ``path.exists()`` check precedes any lock open (no O_CREAT) so reads of a
        missing store never leave a stray file or ``.lock`` beside an empty dir.
        """
        if not self.path.exists():
            return _empty_schema()
        with self._read_lock():
            return self._read_strict()

    def _read_strict(self) -> dict:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:  # pragma: no cover - exists() gate races a delete
            return _empty_schema()
        except UnicodeDecodeError:
            raise VocabularyError("broken_store", "store file is not valid UTF-8")
        except OSError as e:
            raise VocabularyError("io_error", f"cannot read store: {e}") from e
        return _parse_strict(raw)

    # ---- public read API -------------------------------------------------------
    def load(self) -> None:
        """Validate the store (raises ``broken_store``); missing file → empty schema.

        Creates nothing. The parsed schema is stashed for introspection; every op
        re-reads under the lock (freshness over caching — this is a CLI-scale store).
        """
        self._loaded = self._read_state()

    def selection(self) -> str:
        """The saved profile name (``"default"`` on a missing store; raw even if dangling)."""
        return self._read_state()["selected"]

    def listing(self, profile: str | None = None) -> list[tuple[str, list[str], bool]]:
        """``(term, heards, inherited)`` rows. ``None`` → the default list.

        For a named profile: own terms first (``inherited=False``), then default-only
        terms (``inherited=True``) with the profile-claimed heards removed (overridden
        rules are not listed as inherited — only the profile's).
        """
        data = self._read_state()
        profiles = data["profiles"]
        if profile is None:
            return [(t, list(hs), False) for t, hs in profiles.get("default", {}).items()]
        if profile not in profiles:
            raise VocabularyError("unknown_profile", f"unknown profile {profile!r}")
        own = profiles[profile]
        claimed = {h.casefold() for heards in own.values() for h in heards}
        rows = [(t, list(hs), False) for t, hs in own.items()]
        for t, hs in profiles.get("default", {}).items():
            if t in own:
                continue
            rows.append((t, [h for h in hs if h.casefold() not in claimed], True))
        return rows

    def effective(self, choice: str | None = None) -> EffectiveVocabulary:
        """Resolve the effective vocabulary for ``choice`` (precedence: module docstring)."""
        data = self._read_state()
        profiles = data["profiles"]
        if choice is None:
            choice = data["selected"]
            if choice not in profiles and choice not in ("default", "off"):
                choice = "default"  # dangling saved name resolves to the default list
        if choice == "off":
            return EffectiveVocabulary(profile="off")
        if choice == "default":
            entries = profiles.get("default", {})
            terms = list(entries)
            return EffectiveVocabulary(profile="default", hints=terms, own=len(terms),
                                       inherited=0, rules=compile_rules(entries))
        if choice not in profiles:
            raise VocabularyError("unknown_profile", f"unknown profile {choice!r}")
        own_entries = profiles[choice]
        default_entries = profiles.get("default", {})
        own_terms = list(own_entries)
        inherited_terms = [t for t in default_entries if t not in own_entries]
        merged, retired = _merge_profile_entries(default_entries, own_entries)
        return EffectiveVocabulary(profile=choice, hints=own_terms + inherited_terms,
                                   own=len(own_terms), inherited=len(inherited_terms),
                                   rules=compile_rules(merged, retire_terms=retired))

    # ---- public mutating API (lock → re-read → validate → modify → replace) ----
    def add(self, term, instead_of=None, profile: str = "default") -> ChangeResult:
        """Add a term (hint) and/or a correction; idempotent; auto-creates the profile.

        ``instead_of=None`` adds a BARE term (hint only, no rule). On an entry that
        already has corrections, a bare ``add`` is a NO-OP (``changed=False``) and the
        correction list is left byte-identical (``setdefault`` semantics — never
        reassign, which would wipe saved corrections).
        """
        term_n = _clean_field(term, "term")
        profile_n = _clean_field(profile, "profile")
        heard_n = None if instead_of is None else _clean_field(instead_of, "instead-of")
        if heard_n is not None and heard_n.casefold() == term_n.casefold():
            raise VocabularyError("same_as_term",
                                  "the correction must differ from the term (case-insensitive)")
        with self._write_lock():
            data = self._read_strict()  # broken_store raised HERE, before any write
            entries = data["profiles"].setdefault(profile_n, {})
            if heard_n is not None:
                # Within ONE profile a heard spelling maps to exactly one term (casefold).
                # A profile MAY override a DEFAULT-list rule for the same heard (allowed);
                # it may NOT map one heard to two of its OWN terms → conflict, before write.
                for existing_term, heards in entries.items():
                    if existing_term == term_n:
                        continue  # same term → idempotent path below
                    if any(h.casefold() == heard_n.casefold() for h in heards):
                        raise VocabularyError(
                            "conflict",
                            f"heard spelling {heard_n!r} is already mapped to "
                            f"{existing_term!r} in profile {profile_n!r}")
            if term_n in entries:
                changed = False
                if heard_n is not None:
                    existing = entries[term_n]
                    if not any(h.casefold() == heard_n.casefold() for h in existing):
                        existing.append(heard_n)
                        changed = True
                    # casefold-owned already → idempotent no-op
                # bare add on an existing entry → NO-OP (never wipe corrections)
            else:
                entries[term_n] = [] if heard_n is None else [heard_n]
                changed = True
            if changed:
                # Round-004 BUG-003: validate the PROSPECTIVE state before the write —
                # the profile's OWN list and (for a named profile) the MERGED view must
                # both compile. A store built from valid CLI commands can then never
                # fail at arm time; the conflict surfaces HERE, with the store
                # byte-identical (no mkstemp/replace ran yet).
                compile_rules(entries)
                if profile_n != "default":
                    merged, retired = _merge_profile_entries(
                        data["profiles"].get("default", {}), entries)
                    compile_rules(merged, retire_terms=retired)
                self._atomic_write(data)
        return ChangeResult(changed=changed, profile=profile_n, term=term_n)

    def remove(self, term, instead_of=None, profile: str = "default") -> ChangeResult:
        """Drop a correction pair (``instead_of``) or the whole term; unknown → ``changed=False``.

        Removing the LAST correction keeps the term as a bare hint (``{"term": []}``);
        the term is deleted ONLY by ``remove(term)`` without ``instead_of``.
        """
        term_n = _clean_field(term, "term")
        profile_n = _clean_field(profile, "profile")
        heard_n = None if instead_of is None else _clean_field(instead_of, "instead-of")
        with self._write_lock():
            data = self._read_strict()  # broken_store raised HERE, before any write
            entries = data["profiles"].get(profile_n)
            changed = False
            if entries is not None and term_n in entries:
                if heard_n is None:
                    del entries[term_n]  # term + all corrections
                    changed = True
                else:
                    heards = entries[term_n]
                    kept = [h for h in heards if h.casefold() != heard_n.casefold()]
                    if len(kept) != len(heards):
                        entries[term_n] = kept  # may become [] (bare hint kept)
                        changed = True
            if changed:
                self._atomic_write(data)
        return ChangeResult(changed=changed, profile=profile_n, term=term_n)

    def use(self, name: str) -> ChangeResult:
        """Select a profile for future starts. ``"default"``/``"off"`` always valid."""
        name_n = _clean_field(name, "profile")
        with self._write_lock():
            data = self._read_strict()  # broken_store raised HERE, before any write
            if name_n not in ("default", "off") and name_n not in data["profiles"]:
                raise VocabularyError("unknown_profile", f"unknown profile {name_n!r}")
            changed = data["selected"] != name_n
            if changed:
                data["selected"] = name_n
                self._atomic_write(data)
        return ChangeResult(changed=changed, profile=name_n, term="")

    # ---- atomic write (mirrors feedback.py _write: mkstemp + os.replace) -------
    def _atomic_write(self, data: dict) -> None:
        directory = os.path.dirname(self.path) or "."
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".vocabulary.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.replace(tmp, self.path)  # mkstemp's 0o600 is inherited by the store file
        except BaseException:
            try:
                os.unlink(tmp)  # never litter the dir with a half-written temp
            except OSError:
                pass
            raise


# ---------------------------------------------------------------------------
# Correction engine (P1.M4.T1.S2, PRD §4.11 / architecture contract 2)
# ---------------------------------------------------------------------------


def _fold_map(text: str) -> "tuple[str, list[int]]":
    """Casefold `text` per CHARACTER, returning (folded, idx) where idx[p] is the ORIGINAL
    index of the character that produced folded position p (idx[len(folded)] == len(text)).

    Whole-string casefold changes length for some chars ('ß' -> 'ss'); slicing the original with
    folded indices would desync. Per-character folding keeps a position-exact map.
    """
    folded_parts: "list[str]" = []
    idx: "list[int]" = []
    for i, ch in enumerate(text):
        f = ch.casefold()
        folded_parts.append(f)
        idx.extend([i] * len(f))
    idx.append(len(text))
    return "".join(folded_parts), idx


def _is_word_char(ch: str) -> bool:
    """A word character per the §4.11 boundary rule: str.isalnum() or '_'.

    Kept pure — pending_tail_start and the documented §4.11 rule use it as-is. BUG-006:
    correct()'s boundary additionally treats an apostrophe BETWEEN alphanumerics as a
    word character (a contraction joiner, see _is_inner_apostrophe), so this predicate
    deliberately stays the plain rule rather than special-casing apostrophes.
    """
    return ch.isalnum() or ch == "_"


_APOSTROPHES = ("'", "\u2019")


def _is_inner_apostrophe(text: str, i: int) -> bool:
    """True when text[i] is ' or ’ AND both ORIGINAL neighbours are alnum (a contraction joiner).

    BUG-006: in "won't" the apostrophe joins two alnum neighbours, so it counts as a word
    character at correct()'s boundary checks — "won" is not a whole word inside a
    contraction, and the taught rule must not fire there. An apostrophe at a text edge or
    with a non-alnum neighbour ("'won", "won'", "o'(") is NOT a joiner and stays a boundary.
    Indexes ORIGINAL text (never folded positions — ß/ﬁ casefold length differences); the
    ``0 < i < len(text) - 1`` guard keeps text start/end in range.
    """
    return (0 < i < len(text) - 1 and text[i] in _APOSTROPHES
            and text[i - 1].isalnum() and text[i + 1].isalnum())


def correct(text: str, rules: "Iterable[Rule]", *, right_closed: bool) -> str:
    """Rewrite user-taught 'heard' spellings to their preferred terms (PRD §4.11).

    Whole words/phrases only (never substrings); case-insensitive via casefold; the user's exact
    stored casing is emitted; surrounding punctuation is preserved; the longest applicable match
    wins at each position; each occurrence is replaced once and the output is never re-scanned
    (no chaining). Boundary = text start/end or a char that is not (str.isalnum() or '_');
    additionally an apostrophe (' or ’) with alnum on BOTH sides does NOT form a boundary — a
    contraction joiner (BUG-006) — so a taught stem is never a whole word inside e.g. "won't"
    (while an edge apostrophe like "'won" or "won'" still is: the joiner needs both neighbours).

    right_closed: True when `text` ends at a known boundary (a final's utterance end) — a match
    ending at text end qualifies. False for a live partial — a match ending at text end WAITS
    until its right neighbour is known; only a real non-word right neighbour qualifies.

    Pure: no I/O, no Unicode normalisation. Returns `text` unchanged when empty or no live rule.
    """
    if not text:
        return text
    live = [r for r in rules if r.heard.casefold()]
    if not live:
        return text
    folded, idx = _fold_map(text)
    n = len(folded)
    # Longest heard first; do not rely on the caller's ordering. Term emitted verbatim.
    order = sorted(live, key=lambda r: (-len(r.heard.casefold()), r.heard.casefold()))
    out: "list[str]" = []
    pos = 0
    while pos < n:
        hit = None
        if pos == 0 or (not _is_word_char(text[idx[pos - 1]])
                        and not _is_inner_apostrophe(text, idx[pos - 1])):  # left boundary
            for rule in order:
                heard = rule.heard.casefold()
                if not folded.startswith(heard, pos):
                    continue
                end = pos + len(heard)
                if end < n:
                    if (_is_word_char(text[idx[end]])
                            or _is_inner_apostrophe(text, idx[end])):
                        continue                      # word char / contraction joiner → not a boundary
                elif not right_closed:
                    continue                                            # text end, boundary unknown
                hit = (rule, end)
                break
        if hit is None:
            ch = text[idx[pos]]                                        # copy ONE original char
            out.append(ch)
            pos += len(ch.casefold())
        else:
            out.append(hit[0].term)                                    # user's exact casing
            pos = hit[1]                                               # jump past; never re-scan
    return "".join(out)


def pending_tail_start(text: str, rules: "Iterable[Rule]") -> int:
    """Leftmost ORIGINAL index of a trailing correction candidate that
    ``correct(text, rules, right_closed=False)`` would HOLD — the start of a rule
    match ending exactly at text end (its right boundary is unknown); ``len(text)``
    when nothing is held.

    The live-streaming hold (round-004 BUG-002): a held candidate is an UNDECIDED
    spelling. Displaying it raw and correcting it on the next stabilized partial
    diverges the streaming engine's diff base, so every mid-sentence configured
    term paid the FULL revision debounce (a 2 s freeze, then a mid-utterance
    rewind) — PRD §1's "lag/stutter reduced to imperceptible levels" and §4.2quater's
    "zero mid-utterance rewinds". The engine holds the candidate off the screen
    instead: the next partial either extends past it (boundary known → the corrected
    form types as a pure extend) or retracts (nothing was displayed, nothing to
    rewind).

    Mirrors ``correct()``'s boundary rules — left boundary = text start or a non-word
    char (the §4.11 rule), whole-word casefolded match, ONLY a match ending at text end
    is held. BUG-006: correct() now also treats an apostrophe between alnum neighbours as
    a word char, so a heard starting INSIDE a contraction ("t" in "won't") is never
    corrected there; this function's left test stays the plain §4.11 rule (pinned
    unchanged), and a candidate held in that narrow case resolves on the next partial
    (extend or retract) — held candidates are never displayed, so the asymmetry cannot
    surface.
    A match ends at text end only when its length equals ``len(text) - start``, so
    the scan checks one heard length per position. Pure: no I/O.
    """
    if not text:
        return 0
    folded, idx = _fold_map(text)
    n = len(folded)
    by_len: dict[int, list[str]] = {}
    for r in rules:
        h = r.heard.casefold()
        if h:
            by_len.setdefault(len(h), []).append(h)
    for pos in range(n):
        if pos and _is_word_char(text[idx[pos - 1]]):
            continue  # not a left boundary — correct() would never start a match here
        for h in by_len.get(n - pos, ()):  # only THIS length can end exactly at text end
            if folded.startswith(h, pos):
                return idx[pos]  # the ORIGINAL start index (per-char folding keeps it exact)
    return n

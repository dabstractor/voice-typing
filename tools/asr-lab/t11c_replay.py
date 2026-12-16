"""[Mode A] T11c hotword-hint replay — PRD §4.11 / BUG-005, test plan T11c (PRD.md:614), acceptance #15.

Replays a pinned, category-balanced utterance set (domain terms in sentences / plausible
confusables / unrelated sentences) through the REAL daemon decode path (the shipped
PromptedExecutor + AudioToTextRecorder wiring) TWICE — hotword hints OFF vs ON with an EMPTY
correction set, so ONLY recognition differs — PLUS a third ALIAS arm that confirms a
recurring domain term's configured spelling with corrections ENABLED (the daemon's own
final-acceptance ``correct(..., right_closed=True)``; ``--alias TERM:HEARD``, default
``hyprland:Hyperland``). The OFF/ON arms stay correction-free; the alias arm's deterministic
replacements are reported in their own section and are NEVER counted as recognition
improvement. Writes one bounded evidence record (``t11c_results.md``). When the GPU is busy
or CUDA is unavailable it writes the same record with ``Status: NOT RUN`` and the reason, and
exits 3. NOT RUN is a first-class outcome: the harness never fabricates a benefit, never
counts deterministic ``--instead-of``-style replacements as recognition, never runs or stops
the daemon, and touches nothing under voice_typing/ or integrations/.

Usage:
    timeout 600 ../../.venv/bin/python t11c_replay.py [options]     # from tools/asr-lab
    timeout 600 .venv/bin/python tools/asr-lab/t11c_replay.py       # from the repo root

Options:
    --out DIR            record directory (record written as DIR/t11c_results.md). A path
                         ending in .md is taken as the record FILE itself.
                         Default: tools/asr-lab/results/t11c (gitignored — round-agnostic;
                         a committed copy only via an explicit --out/--copy-to)
    --copy-to DIR        best-effort copy of the record (e.g. architecture/). A .md path is
                         the file. Failure prints "not copied: ..." — never fatal.
                         Default: none (no copy unless the flag is passed explicitly)
    --alias TERM:HEARD   the ALIAS arm: a recurring domain term (TERM, the configured
                         spelling) plus the heard spelling it corrects (default
                         hyprland:Hyperland). The arm decodes the SAME utterances with
                         hints ON and applies the daemon's final-acceptance correction
                         (correct(final, rules, right_closed=True)); rows report whether the
                         final spells TERM exactly (case-sensitive) and how often the heard
                         variant appeared in the corrections-OFF arm. Replacements are never
                         recognition evidence. An empty value disables the arm.
    --min-free-mib N     preflight VRAM threshold (default 3072). free = total - used from
                         nvidia-smi; below threshold => NOT RUN (gpu_busy), exit 3.
    --max-utterances N   truncate category-balanced (default 12; hard cap 40; >40 is a usage
                         error). The default 12 is the pinned balanced set (6 domain /
                         3 confusable / 3 unrelated) and keeps the paced lane inside the
                         runtime budget.
    --lane both|paced|final
                         measurement lane(s) (default both). final = PromptedExecutor
                         decode only; paced = the T1 real-time feed pattern (partials +
                         finals + latency).
    --terms-file PATH    one term per line (replaces the PINNED default term list). Terms
                         only — the OFF/ON profiles stay hint-only; the corrections-enabled
                         confirmation is the ALIAS arm's job (``--alias``).
    --scratch-root DIR   parent of the scratch dir (default $TMPDIR or /tmp). ONE bounded
                         mkdtemp(prefix="t11c-") holds the XDG store + synthesized WAVs
                         (<= ~5 MB) and is removed on exit (finally + atexit).
    --dry-run            build the profile + utterance set, PRINT the utterance table,
                         exit 0. BYPASSES the GPU preflight entirely — the ONLY mode that
                         does: no nvidia-smi call, no heavy import, no record written.
                         Works on a busy-GPU or GPU-less box (it loads no model).

Exit codes:
    0  ran (Status: RUN) — or --dry-run printed its table
    1  harness/model failure (e.g. >50% empty finals in an arm, hotwords unavailable on
       this model, wedged paced lane, missing espeak-ng/sox)
    2  argparse usage error
    3  NOT RUN (gpu_busy | cuda_unavailable) — the record carries the reason

Runtime budget: paced lane ~= clip duration + 1.6 s trailing silence + <=1.5 s final per
utterance per arm; 12 utterances x 2 arms ~= 3.5 min + cold cuDNN/model load. The default
run fits `timeout 600`; keep the defaults unless you measured the headroom.

RULE: do NOT stop the daemon (or kill anything) to free VRAM for this harness. Freeing VRAM
is the operator's decision; the harness never lowers its own threshold. If the GPU is busy,
the correct outcome is the NOT RUN record (exit 3).
"""

import argparse
import atexit
import dataclasses
import importlib.util
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

# --- lab conventions (tools/asr-lab: not shipped, not imported by the daemon) ----------------
HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
# `common.py` is stdlib-only; load it under a unique name so it can never collide with a
# different "common" module already in sys.modules (whole-directory pytest sweeps).
_spec = importlib.util.spec_from_file_location("t11c_lab_common", HERE / "common.py")
common = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(common)
if str(REPO) not in sys.path:  # voice_typing.* imports (run path + profile build)
    sys.path.insert(0, str(REPO))

# --- PINNED inputs (do NOT "fix" these to chase scores — swap deliberately via --terms-file
#     or a reviewed commit, and record the change; mirrors tests/make_test_audio.sh:19-21) -----
DEFAULT_TERMS: tuple[str, ...] = (
    "Hyprland", "Wayland", "PipeWire", "WirePlumber", "ydotool", "Neovim",
    "voicectl", "tmux", "systemd", "faster-whisper", "RealtimeSTT", "WhisperX",
)

# (category, text) — PINNED utterance texts. espeak-ng is robotic; Whisper transcribes it
# imperfectly — that is WHY the OFF arm is the baseline.
PINNED_UTTERANCES: tuple[tuple[str, str], ...] = (
    ("domain",     "I restarted PipeWire and WirePlumber after the Hyprland update."),
    ("domain",     "Open the config in Neovim and then reload systemd."),
    ("domain",     "The voicectl status command talks to the daemon over a unix socket."),
    ("domain",     "faster-whisper runs on CUDA next to RealtimeSTT."),
    ("domain",     "WhisperX misread the pause, so we switched the decode lane."),
    ("domain",     "Wayland clients attach to the compositor, and tmux runs inside the terminal."),
    ("confusable", "We hiked across the highland hills in the rain."),                 # highland ~ Hyprland
    ("confusable", "The new vim plugin broke after the update."),                      # new vim ~ Neovim
    ("confusable", "Why do tools break whenever I change the keyboard layout?"),       # why-do-tool ~ ydotool
    ("unrelated",  "Please pick up bread, milk, and apples on your way home."),
    ("unrelated",  "The committee will meet on Thursday to discuss the budget."),
    ("unrelated",  "She painted the fence grey before the winter arrived."),
)

_TTS_VOICE = "en-us"   # make_test_audio.sh:43-50 constants (espeak-ng -v ... -s ...)
_TTS_WPM = 150
_RATE = 16000
_MAX_UTT_CAP = 40
_DEFAULT_MAX_UTT = 12
_CHUNK_S = 0.1          # feed granularity (mirrors common.CHUNK_S / T1 _feed_paced)
_TRAILING_SLICES = 16   # ~1.6 s of PACED zero slices (G-TRAILING-SILENCE)
_LOUD_MEAN = 200        # int16 mean-|sample| threshold for a "speech" slice (PRP metric law)
_FINAL_WAIT_S = 90.0    # per-utterance paced final wait; a timeout means WEDGED -> exit 1
_RECORD_MAX_LINES = 300
_FINAL_TRUNC = 60
# Round-agnostic output defaults (plan/010 P1.M2.T1.S1): the record lands under the
# GITIGNORED tools/asr-lab/results/ tree; a committed copy only via an explicit
# --out/--copy-to. Nothing under plan/ is written by default.
DEFAULT_OUT = REPO / "tools" / "asr-lab" / "results" / "t11c"
DEFAULT_COPY_TO = None
DEFAULT_ALIAS = "hyprland:Hyperland"


class HarnessFailure(Exception):
    """Exit 1: the harness or the model failed; no evidence can be produced."""


# --- data models ------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class Utterance:
    uid: str                 # "d01" | "c01" | "u01" | "v-<clipname>"
    category: str            # "domain" | "confusable" | "unrelated"
    text: str                # reference transcript
    terms: tuple[str, ...]   # DERIVED: profile terms present in `text` (normalized n-gram match)
    source: str              # "tts" | "voice:<name>"


@dataclasses.dataclass
class ArmResult:             # one utterance x one arm
    arm: str                 # "off" | "on" | "alias"
    final: str               # RAW hypothesis (never corrected) — for the ALIAS arm, the
                             # corrected final (the daemon's final-acceptance rewrite)
    decode_ms: float | None = None          # final lane
    first_partial_s: float | None = None    # paced lane: first partial - speech onset
    final_lag_s: float | None = None        # paced lane: final callback - last speech sample
    partial_churn: int | None = None        # paced lane: distinct partial texts


@dataclasses.dataclass
class CategoryStats:         # per category x arm — the numbers in the record
    n: int = 0
    term_recall: float | None = None
    wer: float | None = None
    unwanted_subs: int = 0
    decode_ms_med: float | None = None
    first_partial_med: float | None = None
    final_lag_med: float | None = None
    final_lag_p95: float | None = None
    churn_med: int | None = None


@dataclasses.dataclass(frozen=True)
class AliasRow:              # one DOMAIN utterance x (ON arm, ALIAS arm) — the T11c
    uid: str                 # confirmation table. exact is CASE-SENSITIVE (the PRD's
    category: str            # "exact final spelling … configured casing"); heard_in_on
    on_final: str            # counts the HEARD variant in the corrections-OFF final.
    alias_final: str         # hints ON + correct(final, rules, right_closed=True)
    exact: bool
    heard_in_on: int


@dataclasses.dataclass
class AliasSummary:
    term: str
    heard: str
    domain_utts: int = 0
    exact: int = 0
    heard_total_on: int = 0


# --- metric law: pure functions (the hermetic test pins these) ---------------------------------
def norm_tokens(text: str) -> list[str]:
    """casefold; every non-alphanumeric run -> one space; split.

    "faster-whisper" -> ["faster", "whisper"], so a hypothesis heard as "faster whisper"
    matches. Whole-word boundaries only (mirrors vocabulary._is_word_char semantics): a
    needle matches whole tokens, NEVER substrings ("tmux" must not match "tmuxinator").
    """
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).split()


def count_ngram(tokens: list[str], needle: list[str]) -> int:
    """Occurrences of the token sequence `needle` inside `tokens` (non-overlapping)."""
    if not needle or len(needle) > len(tokens):
        return 0
    n, m = len(tokens), len(needle)
    return sum(1 for i in range(n - m + 1) if tokens[i:i + m] == needle)


def terms_in(text: str, terms: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    """Terms whose normalized token sequence occurs in `text` (DERIVED, never hand-tagged)."""
    toks = norm_tokens(text)
    return tuple(t for t in terms if count_ngram(toks, norm_tokens(t)) > 0)


def _occ(pairs: list[tuple[str, str]], term: str) -> tuple[int, int]:
    """(ref occurrences, hyp occurrences) of one term across (ref, hyp) pairs."""
    needle = norm_tokens(term)
    r = h = 0
    for ref, hyp in pairs:
        r += count_ngram(norm_tokens(ref), needle)
        h += count_ngram(norm_tokens(hyp), needle)
    return r, h


def term_recall(pairs: list[tuple[str, str]], terms: tuple[str, ...] | list[str]) -> float | None:
    """Over all term occurrences in the REFERENCES, the fraction whose n-gram occurs in the
    hypothesis at least as many times as in the reference. None when no term occurs in the
    references (confusable/unrelated categories render "—")."""
    total = recalled = 0
    for ref, _hyp in pairs:
        for term in terms_in(ref, terms):
            occ = count_ngram(norm_tokens(ref), norm_tokens(term))
            total += occ
            if count_ngram(norm_tokens(_hyp), norm_tokens(term)) >= occ:
                recalled += occ
    return (recalled / total) if total else None


def unwanted_substitutions(pairs: list[tuple[str, str]],
                           terms: tuple[str, ...] | list[str]) -> int:
    """Term occurrences in the hypotheses with NO matching occurrence in the reference.

    Confusable: ref "highland", hyp "Hyprland" => 1. Unrelated: any term in the hyp counts.
    Reported as counts, never folded into recall. Deterministic replacement evidence
    (corrections) is NOT measured here — the profile is hint-only (rules == []).
    """
    total = 0
    for ref, hyp in pairs:
        for term in terms:
            r, h = _occ([(ref, hyp)], term)
            if h > r:
                total += h - r
    return total


def alias_rows(utts: list[Utterance], on_results: dict, alias_results: dict,
               term: str, heard: str) -> list[AliasRow]:
    """Per-DOMAIN-utterance alias confirmation rows (PRD T11c acceptance #15).

    exact = the configured spelling occurs in the CORRECTED final — CASE-SENSITIVE
    ("hyprland" in "hyprland rocks"; "Hyprland" is NOT exact). heard_in_on counts the
    HEARD variant in the corrections-OFF (ON-arm) final via normalized whole-word n-grams
    (0 when absent). Non-domain utterances carry no configured term -> excluded. Pure.
    """
    needle = norm_tokens(heard)
    rows: list[AliasRow] = []
    for u in utts:
        if u.category != "domain":
            continue
        on = on_results.get(u.uid)
        al = alias_results.get(u.uid)
        if on is None or al is None:
            continue
        rows.append(AliasRow(uid=u.uid, category=u.category,
                             on_final=on.final, alias_final=al.final,
                             exact=(term in al.final),
                             heard_in_on=count_ngram(norm_tokens(on.final), needle)))
    return rows


def summarize_alias(rows: list[AliasRow], term: str, heard: str) -> AliasSummary:
    """Pure aggregate of the alias rows (never feeds verdict()/term-recall)."""
    return AliasSummary(term=term, heard=heard, domain_utts=len(rows),
                        exact=sum(1 for r in rows if r.exact),
                        heard_total_on=sum(r.heard_in_on for r in rows))


def _median(vals: list[float]) -> float | None:
    return round(statistics.median(vals), 3) if vals else None


def _p95(vals: list[float]) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    return round(s[max(0, -(-len(s) * 95 // 100) - 1)], 3)  # ceil(0.95n)-th, clamped


# --- auto-verdict (computed, not judged) --------------------------------------------------------
def verdict(rec_off: float | None, rec_on: float | None,
            subs_off: int, subs_on: int,
            lag_off: float | None, lag_on: float | None) -> str:
    """BENEFIT iff domain recall gain >= +0.10 AND subs(on) <= subs(off)+1 across ALL
    categories AND final-lag median(on) <= max(1.25*median(off), median(off)+0.25 s).
    HARMFUL iff subs(on) > subs(off)+1 OR the lag bound is exceeded. Else NO MEASUREABLE
    BENEFIT. A missing lag (paced lane not run) makes the latency clause unevaluable
    (treated as satisfied; the record's caveats say so). A missing recall cannot support
    a BENEFIT claim."""
    if subs_on > subs_off + 1:
        return "HARMFUL"
    if lag_off is not None and lag_on is not None:
        bound = max(1.25 * lag_off, lag_off + 0.25)
        if lag_on > bound:
            return "HARMFUL"
    if rec_off is None or rec_on is None:
        return "NO MEASUREABLE BENEFIT"
    if rec_on - rec_off >= 0.10 and subs_on <= subs_off + 1:
        return "BENEFIT"
    return "NO MEASUREABLE BENEFIT"


# --- preflight (the ONLY thing that runs before any heavy import; bounded, never blocks) -------
def _nvidia(args: list[str], timeout: float = 15.0) -> str:
    out = subprocess.run(["nvidia-smi", *args], capture_output=True, text=True,
                         timeout=timeout)
    if out.returncode != 0:
        raise RuntimeError(f"nvidia-smi exit {out.returncode}: {out.stderr.strip()[:200]}")
    return out.stdout


def top_vram_consumers(limit: int = 5) -> list[str]:
    """Up to `limit` top VRAM consumers by process NAME only (never a PID command line)."""
    try:
        raw = _nvidia(["--query-compute-apps=process_name,used_memory",
                       "--format=csv,noheader,nounits"])
        rows = []
        for line in raw.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 2:
                rows.append((float(parts[1]), os.path.basename(parts[0])))
        rows.sort(reverse=True)
        return [f"{name} ({int(mib)} MiB)" for mib, name in rows[:limit]]
    except Exception:
        return []


def preflight(min_free_mib: int) -> tuple[bool, dict]:
    """nvidia-smi under a 15 s timeout; free = total - used. Never kills anything."""
    try:
        out = _nvidia(["--query-gpu=name,memory.used,memory.total,utilization.gpu",
                       "--format=csv,noheader,nounits"])
        name, used, total, util = [p.strip() for p in out.strip().splitlines()[0].split(",")]
    except Exception as exc:
        return False, {"reason": "cuda_unavailable", "detail": f"nvidia-smi failed: {exc!r}"}
    free = int(total) - int(used)
    env = {"gpu": name, "used_mib": int(used), "total_mib": int(total),
           "free_mib": free, "util_pct": int(util)}
    if free < min_free_mib:
        env["reason"] = "gpu_busy"
        env["detail"] = (f"free {free} MiB < required {min_free_mib} MiB "
                         f"(used {env['used_mib']} / total {env['total_mib']})")
        env["top_consumers"] = top_vram_consumers(5)
        return False, env
    return True, env


# --- profile build (REAL store code, scratch XDG) -----------------------------------------------
def build_profile(scratch: Path, terms: tuple[str, ...] | list[str],
                  alias: tuple[str, str] | None = None) -> tuple[list[str], dict]:
    """Build the hint-only "t11c" profile in a SCRATCH XDG and resolve both arms.

    PROHIBITION (PRD §4.11 / BUG-005): the OFF/ON terms are added WITHOUT ``instead_of=``
    (no correction spelling ever) — deterministic replacements are never recognition
    evidence. The OFF/ON arms never apply the correction pass; that profile is hint-only
    and ``rules == []`` is asserted below (the record states corrections: disabled
    (rules=0)).
    ``alias=(TERM, HEARD)`` (plan/010 P1.M2.T1.S1) builds a SECOND profile in a separate
    store dir (scratch/xdg-alias, profile "t11c-alias"): every term as a hint PLUS the
    recurring term's ``instead_of=HEARD`` correction — the daemon's own final-acceptance
    configuration (PRD §4.11 / acceptance #15). Its hints + compiled rules ride back in
    ``counts`` (alias/alias_hints/alias_rules); the ALIAS arm applies
    ``correct(final, rules, right_closed=True)`` and is reported SEPARATELY — verdict()
    and term-recall see off/on only. The no-alias path is byte-identical.
    Returns (on_arm_hints, counts). Hints travel as list[str], never a pre-joined string.
    """
    from voice_typing.vocabulary import VocabularyStore, store_path  # stdlib-only module

    st = VocabularyStore(store_path(xdg_config_home=str(scratch / "xdg")))
    for term in terms:
        st.add(term, profile="t11c")  # NEVER a correction kwarg (see PROHIBITION above)
    on = st.effective("t11c")
    off = st.effective("off")
    assert on.hints == list(terms), (on.hints, terms)
    assert on.rules == [], "hint-only profile must yield NO rewrite rules"
    assert off.hints == [], "the off arm must carry no hints"
    assert off.rules == [], "the off arm must carry no rules"
    counts: dict = {"terms": len(terms),
                    "rules_on": len(on.rules), "rules_off": len(off.rules)}
    if alias is None:
        return list(on.hints), counts
    # --- the ALIAS profile: a SEPARATE store dir; the hint-only store stays rule-free ---
    term, heard = alias
    sta = VocabularyStore(store_path(xdg_config_home=str(scratch / "xdg-alias")))
    for t in terms:
        sta.add(t, profile="t11c-alias")
    sta.add(term, instead_of=heard, profile="t11c-alias")
    eff = sta.effective("t11c-alias")
    # compile_rules adds an implicit SELF-rule for a term WITH corrections; pin that the
    # configured heard variant maps to the term exactly once.
    heard_rules = [r for r in eff.rules if r.heard.casefold() == heard.casefold()]
    assert len(heard_rules) == 1 and heard_rules[0].term == term, (eff.rules, alias)
    counts["alias"] = (term, heard)
    counts["alias_hints"] = list(eff.hints)
    counts["alias_rules"] = list(eff.rules)
    return list(on.hints), counts


# --- utterance set ------------------------------------------------------------------------------
def _select(utts: list[Utterance], max_n: int) -> list[Utterance]:
    """Category-balanced selection/truncation.

    The PINNED set (6/3/3) is the canonical balanced baseline and is kept intact whenever
    the budget allows (default max_n=12 == pinned count, so real clips only enter when the
    operator explicitly raises --max-utterances). Clips fill leftover slots round-robin by
    category; if the budget is below the pinned count, the pinned set itself is truncated
    round-robin by category.
    """
    if len(utts) <= max_n:
        return utts
    pinned = [u for u in utts if u.source == "tts"]
    clips = [u for u in utts if u.source != "tts"]
    if len(pinned) <= max_n:
        slots = max_n - len(pinned)
        by_cat: dict[str, list[Utterance]] = {}
        for c in clips:
            by_cat.setdefault(c.category, []).append(c)
        extra: list[Utterance] = []
        while slots > 0 and any(by_cat.values()):
            for cat in ("domain", "confusable", "unrelated"):
                if by_cat.get(cat) and slots > 0:
                    extra.append(by_cat[cat].pop(0))
                    slots -= 1
        return pinned + extra
    by_cat = {}
    for u in utts:
        by_cat.setdefault(u.category, []).append(u)
    out: list[Utterance] = []
    while len(out) < max_n and any(by_cat.values()):
        for cat in ("domain", "confusable", "unrelated"):
            if by_cat.get(cat) and len(out) < max_n:
                out.append(by_cat[cat].pop(0))
    return out


def build_utterances(terms: tuple[str, ...] | list[str], max_n: int) -> list[Utterance]:
    """PINNED_UTTERANCES + real voice clips (tools/asr-lab/voice/<name>.wav + .txt, via
    common.discover_wavs()). Clip categories are DERIVED: "domain" when the reference
    contains a profile term, else "unrelated". The lab's espeak FIXTURES are NOT real clips
    and are excluded (the pinned TTS set already covers synthetic audio; the record's
    caveat covers the synthetic voice)."""
    utts: list[Utterance] = []
    counts = {"d": 0, "c": 0, "u": 0}
    prefix = {"domain": "d", "confusable": "c", "unrelated": "u"}
    for cat, text in PINNED_UTTERANCES:
        counts[prefix[cat]] += 1
        utts.append(Utterance(uid=f"{prefix[cat]}{counts[prefix[cat]]:02d}", category=cat,
                              text=text, terms=terms_in(text, terms), source="tts"))
    for name, wav, ref in common.discover_wavs():
        if Path(wav).parent != Path(common.VOICE_DIR):  # real clips only (see docstring)
            continue
        stem = name[len("voice_"):] if name.startswith("voice_") else name
        cat = "domain" if terms_in(ref, terms) else "unrelated"
        utts.append(Utterance(uid=f"v-{stem}", category=cat, text=ref,
                              terms=terms_in(ref, terms), source=f"voice:{stem}"))
    return _select(utts, max_n)


def utt_wav(utt: Utterance, scratch: Path) -> Path:
    if utt.source == "tts":
        return scratch / "audio" / f"{utt.uid}.wav"
    stem = utt.source.split(":", 1)[1]
    return Path(common.VOICE_DIR) / f"{stem}.wav"


# --- synthesis (reuses tests/make_test_audio.sh:65-69 verbatim; run path only) ------------------
def synthesize(scratch: Path, utts: list[Utterance]) -> None:
    """espeak-ng -> sox into the scratch dir for every TTS utterance (bounded: one raw.wav
    at a time, overwritten). Verifies duration + 16 kHz mono s16le on the run path."""
    import soundfile as sf

    for tool in ("espeak-ng", "sox"):
        if shutil.which(tool) is None:
            raise HarnessFailure(f"{tool} is not on PATH — cannot synthesize the pinned set")
    audio_dir = scratch / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    raw = audio_dir / "raw.wav"
    for utt in utts:
        if utt.source != "tts":
            continue
        out = utt_wav(utt, scratch)
        try:
            subprocess.run(["espeak-ng", "-v", _TTS_VOICE, "-s", str(_TTS_WPM),
                            "-w", str(raw), utt.text],
                           capture_output=True, timeout=60, check=True)
            subprocess.run(["sox", str(raw), "-r", str(_RATE), "-c", "1",
                            "-e", "signed-integer", "-b", "16", str(out)],
                           capture_output=True, timeout=60, check=True)
        except subprocess.CalledProcessError as exc:
            raise HarnessFailure(f"synthesis failed for {utt.uid}: {exc!r}") from exc
        except subprocess.TimeoutExpired as exc:
            raise HarnessFailure(f"synthesis timed out for {utt.uid}") from exc
        if common.wav_duration(str(out)) <= 0.2:
            raise HarnessFailure(f"synthesized clip too short: {utt.uid}")
        info = sf.info(str(out))
        if info.samplerate != _RATE or info.channels != 1 or str(info.subtype) != "PCM_16":
            raise HarnessFailure(f"{utt.uid}: unexpected format {info!r} (need 16k mono s16le)")
        raw.unlink(missing_ok=True)


# --- paced-lane collector (T1 _Collector duck type, with final timestamps) ----------------------
class _PacedCollector:
    """Sink wired as the recorder callbacks. finals carry wall-clock stamps so the record
    can report the final-callback latency against the last speech sample."""

    def __init__(self) -> None:
        self.finals: list[str] = []
        self.finals_ts: list[float] = []
        self.partials: list[tuple[float, str]] = []
        self.t_speech_start: float | None = None
        self.t_speech_end: float | None = None

    def add_final(self, text: str) -> None:
        self.finals.append(text)
        self.finals_ts.append(time.monotonic())

    def add_partial(self, text: str) -> None:
        self.partials.append((time.monotonic(), text))

    def on_vad_start(self) -> None:
        self.t_speech_start = time.monotonic()

    def on_vad_stop(self) -> None:
        self.t_speech_end = time.monotonic()

    def reset(self) -> None:
        self.finals.clear()
        self.finals_ts.clear()
        self.partials.clear()
        self.t_speech_start = None
        self.t_speech_end = None


def _load_t1_helpers():
    """Lazy import of tests/test_feed_audio.py (module import is light; heavy imports live
    in its _load_deps). Reuses _consume / _feed_paced / _wait_for — the T1 pattern whose
    five invariants (G-PACE/G-ORDER/G-ABORT/G-SHUTDOWN/G-TRAILING-SILENCE) are
    load-bearing."""
    path = REPO / "tests" / "test_feed_audio.py"
    spec = importlib.util.spec_from_file_location("t11c_t1_helpers", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _purge_recorder(rec) -> None:
    """The production arm-time purge (NEW-005 hygiene): no stale final adoptable."""
    try:
        from voice_typing import recorder_host as rh
        rh._clear_recorder_audio(rec)
        rh._purge_final_transcription_results(rec)
        rh._discard_stale_final_results(rec)
    except Exception:
        pass  # a purge failure must never mask the measurement's outcome


def _safe_abort(rec) -> None:
    try:
        rec.abort()
    except Exception:
        pass


def _safe_shutdown(rec) -> None:
    try:
        rec.shutdown()
    except Exception:
        pass


def _loud_slice_window(samples) -> tuple[int, int]:
    """(first, last) 0.1 s slice indices whose mean |int16 sample| > _LOUD_MEAN.

    The PRP's speech-onset definition: the first fed slice whose mean |sample| > 200; the
    record's final-lag reference is the END of the last NON-SILENT slice (not the last fed
    slice — espeak output carries trailing silence). (-1, -1) when the clip is entirely
    silent: metrics degrade to None, never crash."""
    step = int(_RATE * _CHUNK_S)
    first = last = -1
    for i, start in enumerate(range(0, len(samples), step)):
        slc = samples[start:start + step]
        if len(slc) == 0:
            break
        if float(abs(slc.astype("float32")).mean()) > _LOUD_MEAN:
            if first < 0:
                first = i
            last = i
    return first, last


def _load_audio(wav: Path, dtype: str):
    """Load one clip as float32 (final lane) or int16 (paced lane), resampling linearly
    when a real voice clip is not 16 kHz (mirrors adapters/whisper_poll.load_audio_16k)."""
    import numpy as np
    import soundfile as sf

    data, sr = sf.read(str(wav), dtype=dtype)
    if sr != _RATE and len(data):
        n = int(len(data) * _RATE / sr)
        if dtype == "float32":
            data = np.interp(np.linspace(0, len(data) - 1, n),
                             np.arange(len(data)), data).astype("float32")
        else:
            data = data[(np.arange(n) * sr / _RATE).astype(int)]
    return data


def run_paced_lane(rec, executor, utt: Utterance, hints: list[str] | None,
                   lang: str, helpers, col: _PacedCollector, samples) -> tuple[ArmResult, object]:
    """One utterance x one arm on the paced lane (the T1 offline pattern).

    G-ORDER: the consume thread arms BEFORE the first feed. G-PACE/G-TRAILING-SILENCE: the
    feed sleeps each slice's duration (helpers._feed_paced, then 16 PACED zero slices).
    G-ABORT: abort() only from a HELPER thread. The hints are switched per utterance via
    install_initial_prompt — the same in-process seam the daemon's primer drives
    (recorder_host.py:21-24). Wall-clock anchors: feed_t0 is stamped INSIDE the feed thread
    just before the first slice; slice k is fed at ~feed_t0 + k*_CHUNK_S (the paced sleep
    dominates; overhead is milliseconds — noted in the record). Returns (ArmResult,
    PromptInstallResult) so the fit counts come from the REAL installs."""
    arm = "on" if hints else "off"
    res = executor.install_initial_prompt(None, hotwords=list(hints) if hints else None)
    if arm == "on" and res.hotwords_state != "applied":
        raise HarnessFailure(f"hotwords_state={res.hotwords_state!r} in the ON arm "
                             f"(state={res.state!r}) — evidence impossible on this model")
    col.reset()
    _purge_recorder(rec)

    stop = threading.Event()
    feed_t0 = time.monotonic()

    def _feed_target() -> None:
        nonlocal feed_t0
        feed_t0 = time.monotonic()
        helpers._feed_paced(rec, samples, stop=stop)

    cons = threading.Thread(target=helpers._consume, args=(rec, col, stop, 1), daemon=True)
    feed = threading.Thread(target=_feed_target, daemon=True)
    cons.start()   # G-ORDER: consume arms listening BEFORE feed
    feed.start()
    try:
        if not helpers._wait_for(lambda: len(col.finals) >= 1, timeout=_FINAL_WAIT_S):
            raise HarnessFailure(f"paced lane WEDGED on {utt.uid} ({arm} arm): no final "
                                 f"within {_FINAL_WAIT_S:.0f}s — clean up per AGENTS.md, "
                                 f"do not blindly retry")
        time.sleep(0.5)  # let any in-flight partial settle (T1 _run_utterance pattern)
    finally:
        stop.set()
        # G-ABORT: helper-thread abort + join (never from this thread), then join workers.
        abort_thread = threading.Thread(target=_safe_abort, args=(rec,), daemon=True)
        abort_thread.start()
        abort_thread.join(timeout=10.0)
        cons.join(timeout=5.0)
        feed.join(timeout=5.0)

    first_k, last_k = _loud_slice_window(samples)
    onset_wall = feed_t0 + first_k * _CHUNK_S if first_k >= 0 else feed_t0
    last_speech_wall = feed_t0 + last_k * _CHUNK_S if last_k >= 0 else feed_t0
    first_partial = (col.partials[0][0] - onset_wall) if col.partials else None
    final_lag = (col.finals_ts[0] - last_speech_wall) if col.finals_ts else None
    churn = len({t for _ts, t in col.partials}) if col.partials else 0
    final_text = col.finals[0] if col.finals else ""
    return ArmResult(arm=arm, final=final_text,
                     first_partial_s=round(first_partial, 3) if first_partial is not None else None,
                     final_lag_s=round(final_lag, 3) if final_lag is not None else None,
                     partial_churn=churn), res


# --- final lane (PromptedExecutor decode only) ---------------------------------------------------
def run_final_lane(executor, utt: Utterance, hints: list[str] | None,
                   lang: str, audio_f32) -> tuple[ArmResult, object]:
    """One utterance x one arm on the final lane. Returns (ArmResult, PromptInstallResult).

    install_initial_prompt(None, hotwords=...) is the arm switch; transcribe() NEVER raises
    (empty text on failure) — the caller polices empty-final rates. use_prompt=False keeps
    the decode context-free; the fitted hotwords ride BOTH lanes inside the executor."""
    arm = "on" if hints else "off"
    res = executor.install_initial_prompt(None, hotwords=list(hints) if hints else None)
    if arm == "on" and res.hotwords_state != "applied":
        raise HarnessFailure(f"hotwords_state={res.hotwords_state!r} in the ON arm "
                             f"(state={res.state!r}) — evidence impossible on this model")
    t0 = time.perf_counter()
    result = executor.transcribe(audio_f32, language=lang, use_prompt=False)
    decode_ms = (time.perf_counter() - t0) * 1000.0
    return ArmResult(arm=arm, final=result.text, decode_ms=round(decode_ms, 1)), res


def _build_paced_recorder(cfg):
    """ONE AudioToTextRecorder for the whole run, built exactly like the T1 fixture
    (tests/test_feed_audio.py:270-300): cfg_to_kwargs + use_microphone=False + no_log_file
    + the collector callbacks, signature-filtered. The harness executor is injected AFTER
    the filter (RealtimeSTT 1.0.2 declares both executor keys — daemon.py:1004 — so they
    survive; ONE faster-whisper model total, the executor's)."""
    from RealtimeSTT import AudioToTextRecorder
    from voice_typing import daemon

    col = _PacedCollector()
    kwargs = daemon.cfg_to_kwargs(cfg)
    kwargs["use_microphone"] = False  # THE override (PRD T1 feed path)
    kwargs.update({
        "on_realtime_transcription_stabilized": col.add_partial,
        "on_vad_start": col.on_vad_start,
        "on_vad_stop": col.on_vad_stop,
        "no_log_file": True,  # keep the repo clean (G-NOLOGFILE)
    })
    filtered = daemon._filter_kwargs_to_signature(kwargs, AudioToTextRecorder)
    return col, filtered, AudioToTextRecorder


def _merge_arm(arm: str, rf: ArmResult | None, rp: ArmResult | None) -> ArmResult:
    """One row per utterance x arm: recognition from the final lane, latency/churn from
    the paced lane (same decode path, same audio bytes; either lane may be absent)."""
    base = rf if rf is not None else rp
    return ArmResult(arm=arm, final=base.final,
                     decode_ms=rf.decode_ms if rf is not None else None,
                     first_partial_s=rp.first_partial_s if rp is not None else None,
                     final_lag_s=rp.final_lag_s if rp is not None else None,
                     partial_churn=rp.partial_churn if rp is not None else None)


# --- record rendering (bounded by construction: <= _RECORD_MAX_LINES, cells truncated) ----------
def _fmt(v, suffix: str = "", nd: int = 2) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{nd}f}{suffix}"
    return f"{v}{suffix}"


def _trunc(s: str) -> str:
    s = s or ""
    return (s[:_FINAL_TRUNC] + "…") if len(s) > _FINAL_TRUNC else (s or "∅")


def _render_alias_section(alias, arows, asummary, lane: str) -> list[str]:
    """The ALIAS confirmation section (PRD T11c acceptance #15). Structural evidence rule:
    deterministic replacements are reported HERE and never fed to verdict()/term-recall."""
    lines = ["", "## Alias confirmation (corrections enabled)", ""]
    if alias is None:
        lines += ["Not run — the alias arm is disabled (--alias \"\").", ""]
        return lines
    term, heard = alias
    if not arows:
        lines += [f"Not run — the {lane} lane produced no final-lane alias results.", ""]
        return lines
    lines += [f"Arm: the same utterances decoded with hints ON, then the daemon's own "
              f"final-acceptance correction ``correct(final, rules, right_closed=True)`` "
              f"(profile term {term!r} <- heard {heard!r}).", "",
              "| uid | cat | ON final (raw) | ALIAS final (corrected) | exact | heard in ON |",
              "|---|---|---|---|---|---|"]
    for r in arows:
        lines.append(f"| {r.uid} | {r.category} | {_trunc(r.on_final)} | "
                     f"{_trunc(r.alias_final)} | {'yes' if r.exact else 'no'} | "
                     f"{r.heard_in_on} |")
    lines += ["",
              f"Summary: {asummary.exact}/{asummary.domain_utts} domain utterances spell the "
              f"configured term EXACTLY (case-sensitive {term!r}); the heard variant {heard!r} "
              f"appeared {asummary.heard_total_on}x in the corrections-OFF (ON) finals.",
              "",
              "Deterministic replacements are not evidence that recognition improved; see "
              "the OFF/ON sections for that."]
    return lines


def render_not_run(env: dict, min_free_mib: int) -> list[str]:
    lines = ["# T11c — hotword hint replay (hints OFF vs ON) + alias confirmation", "",
             "Status: NOT RUN",
             f"reason: {env.get('reason', 'unknown')}",
             f"detail: {env.get('detail', '')}"]
    if env.get("top_consumers"):
        lines.append("top VRAM consumers (names only): " + "; ".join(env["top_consumers"]))
    lines += ["",
              f"Required free VRAM: {min_free_mib} MiB (--min-free-mib). The harness never "
              "stops the daemon or kills processes to free VRAM — that is the operator's "
              "decision. Re-run when VRAM is free; NOT RUN is recorded, never fabricated.",
              "",
              f"- GPU: {env.get('gpu', '?')}  used/total/free: {env.get('used_mib', '?')}/"
              f"{env.get('total_mib', '?')}/{env.get('free_mib', '?')} MiB",
              f"- generated: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}",
              "",
              "## Alias confirmation (corrections enabled)", "",
              "Not run — no record was produced (see Status above); alias rows are never "
              "fabricated.", ""]
    return lines[:_RECORD_MAX_LINES]


def render_record(env: dict, cfg, fit: dict, terms: tuple[str, ...], utts: list[Utterance],
                  rows: list[tuple[Utterance, ArmResult, ArmResult]], stats: dict,
                  verdict_text: str, caveats: list[str], fw_version: str | None,
                  git_head: str | None, unverified: list[str], mix: str, run_s: float,
                  lane: str, alias: tuple[str, str] | None = None,
                  arows: list | None = None,
                  asummary: "AliasSummary | None" = None) -> list[str]:
    lines = ["# T11c — hotword hint replay (hints OFF vs ON) + alias confirmation", "",
             "Status: RUN",
             f"PRD §4.11 / BUG-005, test plan T11c, acceptance #15. Lane: {lane}. "
             f"Wall time: {run_s:.0f}s.",
             "",
             "## Environment", "",
             f"- GPU: {env.get('gpu', '?')}  driver: {env.get('driver') or 'unverified'}  "
             f"VRAM used/total/free: {env.get('used_mib', '?')}/{env.get('total_mib', '?')}/"
             f"{env.get('free_mib', '?')} MiB  util: {env.get('util_pct', '?')}%",
             f"- Model: {getattr(cfg.asr, 'lite_model', '?')}  device: cuda (forced; a CPU "
             f"fallback is NOT evidence)  compute_type: "
             f"{getattr(cfg.asr, 'compute_type', '?')}  beam: 5 (executor default)",
             f"- faster-whisper: {fw_version or 'unverified'}  decode path: the daemon's own "
             "PromptedExecutor + AudioToTextRecorder wiring (T1 pattern)",
             f"- TTS voice: espeak-ng {_TTS_VOICE} @ {_TTS_WPM} wpm -> sox {_RATE} Hz mono "
             "s16le",
             f"- Audio source mix: {mix}",
             f"- git HEAD: {git_head or 'unverified'}  generated: "
             f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}"]
    if unverified:
        lines.append(f"- Unverified environment: {', '.join(unverified)}")
    lines += ["",
              "## Profile & hint fit", "",
              f"- Profile \"t11c\": {fit['terms']} terms, hint-only. "
              "corrections: disabled (rules=0)",
              f"- ON arm hotwords: state={','.join(fit['on_states']) or '—'}, "
              f"applied={fit['on_applied']}, omitted={fit['on_omitted']} (counts only — "
              "never entries; fitted with the real tokenizer into the _HINT_TOKEN_CAP "
              "budget)",
              f"- OFF arm hotwords: applied={fit['off_applied']} (state=none)",
              "- Every OFF/ON metric below is computed on the RAW hypothesis (corrections "
              "disabled); the corrections-enabled ALIAS arm is reported in its own section — "
              "deterministic replacements are never recognition evidence.",
              "",
              f"## Utterance set (n={len(utts)})", "",
              "| uid | category | source | derived terms | reference |",
              "|---|---|---|---|---|"]
    for u in utts:
        shown = ", ".join(u.terms) if u.source == "tts" else (
            f"{len(u.terms)} derived" if u.terms else "—")
        ref = u.text if u.source == "tts" else "(real clip — reference withheld)"
        lines.append(f"| {u.uid} | {u.category} | {u.source} | {shown} | {ref} |")
    lines += ["",
              "## Results — per category x arm", "",
              "T1 bars: first partial < 1.5 s; final lag <= 1.5 s (reported against them, "
              "not new bars).", "",
              "| category | arm | n | term recall | WER | unwanted subs | decode ms med | "
              "first partial med | final lag med | final lag p95 | churn med |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for cat in ("domain", "confusable", "unrelated"):
        for arm in ("off", "on"):
            s = stats.get((cat, arm))
            if s is None:
                continue
            lines.append(
                f"| {cat} | {arm} | {s.n} | {_fmt(s.term_recall)} | {_fmt(s.wer)} | "
                f"{s.unwanted_subs} | {_fmt(s.decode_ms_med, '', 0)} | "
                f"{_fmt(s.first_partial_med, ' s')} | {_fmt(s.final_lag_med, ' s')} | "
                f"{_fmt(s.final_lag_p95, ' s')} | {_fmt(s.churn_med, '', 0)} |")
    lines += ["",
              "## Per-utterance (finals truncated to 60 chars; RAW hypotheses)", "",
              "| uid | cat | ref terms | hit off->on | subs off->on | final (off) | final (on) |",
              "|---|---|---|---|---|---|---|"]
    for u, off, on in rows:
        hit_off = terms_in(off.final, u.terms)
        hit_on = terms_in(on.final, u.terms)
        subs_off = unwanted_substitutions([(u.text, off.final)], terms)
        subs_on = unwanted_substitutions([(u.text, on.final)], terms)
        if u.source == "tts":
            # Pinned texts are public: show the derived terms and per-term hit booleans.
            ref_terms = ", ".join(u.terms) or "—"
            hit_cell = ", ".join(f"{t}:{int(t in hit_off)}->{int(t in hit_on)}"
                                 for t in u.terms) or "—"
        else:
            # Real clips: term-hit booleans/counts only — never profile entries, never the
            # reference transcript.
            ref_terms = f"{len(u.terms)} derived" if u.terms else "—"
            hit_cell = f"{len(hit_off)}/{len(u.terms)} -> {len(hit_on)}/{len(u.terms)}"
        lines.append(f"| {u.uid} | {u.category} | {ref_terms} | {hit_cell} | "
                     f"{subs_off}->{subs_on} | {_trunc(off.final)} | {_trunc(on.final)} |")
    lines += _render_alias_section(alias, arows, asummary, lane)
    lines += ["",
              "## Verdict", "",
              f"{verdict_text}", "",
              "Caveats:",
              *(f"- {c}" for c in caveats),
              ""]
    return lines[:_RECORD_MAX_LINES]


# --- output plumbing ----------------------------------------------------------------------------
def _write_record(path: Path, copy_to: Path | None, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"t11c: record written: {path}")
    if copy_to is not None:
        try:
            copy_to.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, copy_to / path.name)
            print(f"t11c: record copied to: {copy_to / path.name}")
        except OSError as exc:
            print(f"t11c: not copied: {exc}")


def _record_path(out: str) -> Path:
    p = Path(out)
    return p if p.suffix == ".md" else p / "t11c_results.md"


def _copy_path(target: str | None) -> Path | None:
    """The copy target is always a DIRECTORY (the record lands inside it under its own
    name); no .md file semantics here (unlike --out)."""
    if not target:
        return None
    return Path(target)


def _load_terms(terms_file: str | None) -> tuple[str, ...]:
    if not terms_file:
        return DEFAULT_TERMS
    terms = []
    for line in Path(terms_file).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            terms.append(line)
    if not terms:
        raise HarnessFailure(f"terms file {terms_file!r} contains no terms")
    return tuple(terms)


def _rmtree_quiet(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


# --- environment probes (run path only; bounded; failures -> 'unverified') -----------------------
_FW_VERSION: list = [None]
_GIT_HEAD: list = [None]
_ENV_DRIVER: list = [None]


def _probe_environment() -> None:
    try:
        import importlib.metadata
        _FW_VERSION[0] = importlib.metadata.version("faster-whisper")
    except Exception:
        pass
    try:
        out = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0:
            _GIT_HEAD[0] = out.stdout.strip()
    except Exception:
        pass
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=driver_version",
                              "--format=csv,noheader"], capture_output=True, text=True,
                             timeout=15)
        if out.returncode == 0:
            _ENV_DRIVER[0] = out.stdout.strip().splitlines()[0].strip()
    except Exception:
        pass


# --- aggregation ----------------------------------------------------------------------------------
def _summarize(rows: list[tuple[Utterance, ArmResult, ArmResult]], terms: tuple[str, ...],
               env: dict):
    """Per-category x arm stats + the computed verdict + caveats. Pure aggregation."""
    stats: dict = {}
    for cat in ("domain", "confusable", "unrelated"):
        items = [(u, off, on) for u, off, on in rows if u.category == cat]
        if not items:
            continue
        for arm_idx, arm in ((1, "off"), (2, "on")):
            pairs, dec, fp, fl, ch, wers = [], [], [], [], [], []
            for u, off, on in items:
                r = off if arm_idx == 1 else on
                pairs.append((u.text, r.final))
                wers.append(common.wer(r.final, u.text))
                if r.decode_ms is not None:
                    dec.append(r.decode_ms)
                if r.first_partial_s is not None:
                    fp.append(r.first_partial_s)
                if r.final_lag_s is not None:
                    fl.append(r.final_lag_s)
                if r.partial_churn is not None:
                    ch.append(r.partial_churn)
            stats[(cat, arm)] = CategoryStats(
                n=len(items),
                term_recall=term_recall(pairs, terms),
                wer=round(sum(wers) / len(wers), 3) if wers else None,
                unwanted_subs=unwanted_substitutions(pairs, terms),
                decode_ms_med=_median(dec),
                first_partial_med=_median(fp),
                final_lag_med=_median(fl),
                final_lag_p95=_p95(fl),
                churn_med=int(statistics.median(ch)) if ch else None,
            )
    # pooled final-lag medians across ALL categories feed the verdict's latency clause
    lo = [off.final_lag_s for _u, off, _on in rows if off.final_lag_s is not None]
    ln = [on.final_lag_s for _u, _off, on in rows if on.final_lag_s is not None]
    lag_off, lag_on = _median(lo), _median(ln)
    d_off = stats.get(("domain", "off"))
    d_on = stats.get(("domain", "on"))
    subs_off = sum(s.unwanted_subs for (_c, a), s in stats.items() if a == "off")
    subs_on = sum(s.unwanted_subs for (_c, a), s in stats.items() if a == "on")
    verdict_text = verdict(d_off.term_recall if d_off else None,
                           d_on.term_recall if d_on else None,
                           subs_off, subs_on, lag_off, lag_on)
    caveats = [
        "synthetic espeak voice unless voice: clips were included (check the audio mix line)",
        f"n = {len(rows)} utterances",
        "OFF/ON arms: corrections disabled (rules=0) — the corrections-enabled alias "
        "confirmation is reported in its own section",
        "evidence for the PRD owner's judgement, not an automatic pass",
    ]
    if lag_off is None or lag_on is None:
        caveats.append("paced lane not run (or no finals): latency clause unevaluable")
    unverified = [k for k, v in (("driver", env.get("driver")),
                                 ("faster-whisper version", _FW_VERSION[0]),
                                 ("git HEAD", _GIT_HEAD[0])) if v is None]
    return stats, verdict_text, caveats, unverified


# --- the real run ---------------------------------------------------------------------------------
def _real_run(args, scratch: Path, terms: tuple[str, ...], env: dict) -> int:
    t_start = time.time()
    from voice_typing.config import VoiceTypingConfig
    from voice_typing.prompt_engine import PromptedExecutor

    cfg = VoiceTypingConfig.load()  # the daemon's own config (XDG -> repo search order)
    hints, fit = build_profile(scratch, terms, alias=args.alias)
    utts = build_utterances(terms, args.max_utterances)
    synthesize(scratch, utts)

    executor = PromptedExecutor(cfg.asr.lite_model, "cuda", cfg.asr.compute_type)
    try:
        executor.warmup()  # builds the model + a real decode; RAISES on CUDA failure
    except Exception as exc:
        env["reason"] = "cuda_unavailable"
        env["detail"] = f"model warmup failed after preflight passed: {exc!r}"
        _write_record(_record_path(args.out), _copy_path(args.copy_to),
                      render_not_run(env, args.min_free_mib))
        return 3
    lang = cfg.asr.language or "en"

    fit.update({"on_applied": 0, "on_omitted": 0, "on_states": [], "off_applied": 0})
    # ALIAS arm (plan/010 P1.M2.T1.S1): hints ON + the daemon's final-acceptance
    # correction, reported SEPARATELY — it never feeds verdict()/term-recall. Final lane
    # only (the confirmation is about spelling, not latency); a paced-only run skips it.
    alias = args.alias                      # (term, heard) | None
    alias_lane = alias is not None and args.lane in ("both", "final")
    arms = ("off", "on") + (("alias",) if alias is not None else ())
    empty = {a: 0 for a in arms}
    total = {a: 0 for a in arms}
    rows: list[tuple[Utterance, ArmResult, ArmResult]] = []
    on_by_uid: dict[str, ArmResult] = {}
    alias_by_uid: dict[str, ArmResult] = {}
    if alias is not None:
        from voice_typing.vocabulary import correct  # stdlib-only; the daemon's final pass
        alias_hints = fit.get("alias_hints") or []
        alias_rules = fit.get("alias_rules") or []

    rec = col = helpers = None
    if args.lane in ("both", "paced"):
        import numpy as np
        col, filtered, recorder_cls = _build_paced_recorder(cfg)
        helpers = _load_t1_helpers()
        helpers._DEPS = {"np": np}  # _feed_paced asserts its lazy-dep slot is populated
        # THE seam: the harness's executor rides the recorder (ONE faster-whisper model).
        filtered["realtime_transcription_executor"] = executor
        import inspect
        if "transcription_executor" in inspect.signature(recorder_cls.__init__).parameters:
            filtered["transcription_executor"] = executor
        try:
            rec = recorder_cls(**filtered)
        except Exception as exc:
            raise HarnessFailure(f"AudioToTextRecorder construction failed: {exc!r}") from exc

    def _check_off(res) -> None:
        if res.hotwords_applied != 0:
            raise HarnessFailure("OFF arm installed hotwords — arm integrity broken")

    try:
        # ORDER: per utterance final(off), final(on), paced(off), paced(on) — the arms are
        # interleaved so thermal/clock drift hits both equally. Utterance 0 is a discarded
        # warm-up (first clip, not timed).
        for i, utt in enumerate(utts):
            discard = i == 0
            r_fin_off = r_fin_on = res_fin_off = res_fin_on = None
            r_pac_off = r_pac_on = res_pac_off = res_pac_on = None
            r_fin_alias = None
            if args.lane in ("both", "final"):
                audio_f32 = _load_audio(utt_wav(utt, scratch), "float32")
                r_fin_off, res_fin_off = run_final_lane(executor, utt, None, lang, audio_f32)
                r_fin_on, res_fin_on = run_final_lane(executor, utt, hints, lang, audio_f32)
                _check_off(res_fin_off)
                if alias_lane:
                    r_raw, _res_alias = run_final_lane(executor, utt, alias_hints, lang,
                                                       audio_f32)
                    r_fin_alias = dataclasses.replace(
                        r_raw, arm="alias",
                        final=correct(r_raw.final, alias_rules, right_closed=True))
            if args.lane in ("both", "paced"):
                samples = _load_audio(utt_wav(utt, scratch), "int16")
                r_pac_off, res_pac_off = run_paced_lane(rec, executor, utt, None, lang,
                                                         helpers, col, samples)
                r_pac_on, res_pac_on = run_paced_lane(rec, executor, utt, hints, lang,
                                                      helpers, col, samples)
                _check_off(res_pac_off)
            if discard:
                continue
            off = _merge_arm("off", r_fin_off, r_pac_off)
            on = _merge_arm("on", r_fin_on, r_pac_on)
            rows.append((utt, off, on))
            on_by_uid[utt.uid] = on
            for arm in ("off", "on"):
                r = off if arm == "off" else on
                total[arm] += 1
                if not r.final.strip():
                    empty[arm] += 1
            if r_fin_alias is not None:
                alias_by_uid[utt.uid] = r_fin_alias
                total["alias"] += 1
                if not r_fin_alias.final.strip():
                    empty["alias"] += 1
            # hint-fit counts from the MEASURED installs (final lane preferred; paced when
            # the final lane did not run) — counts only, never entries.
            res_off = res_fin_off if res_fin_off is not None else res_pac_off
            res_on = res_fin_on if res_fin_on is not None else res_pac_on
            fit["on_applied"] += res_on.hotwords_applied
            fit["on_omitted"] += res_on.hotwords_omitted
            if res_on.hotwords_state not in fit["on_states"]:
                fit["on_states"].append(res_on.hotwords_state)
            fit["off_applied"] += res_off.hotwords_applied
    finally:
        if rec is not None:
            # G-SHUTDOWN: shutdown() on a HELPER thread (never abort() at teardown).
            shutdown_thread = threading.Thread(target=_safe_shutdown, args=(rec,), daemon=True)
            shutdown_thread.start()
            shutdown_thread.join(timeout=30.0)

    # transcribe() NEVER raises (empty on failure): >50% empty finals in an arm is a MODEL
    # failure, never data (PRP Known Gotchas).
    for arm in arms:
        if total[arm] and empty[arm] / total[arm] > 0.5:
            raise HarnessFailure(
                f">50% empty finals in the {arm!r} arm ({empty[arm]}/{total[arm]}) — model "
                "failure, not data")

    stats, verdict_text, caveats, unverified = _summarize(rows, terms, env)
    arows: list[AliasRow] = []
    asummary: AliasSummary | None = None
    if alias is not None:
        arows = alias_rows(utts, on_by_uid, alias_by_uid, alias[0], alias[1])
        asummary = summarize_alias(arows, alias[0], alias[1])
    mix = (f"{sum(1 for u in utts if u.source == 'tts')} pinned TTS + "
           f"{sum(1 for u in utts if u.source != 'tts')} real voice clips")
    lines = render_record(env, cfg, fit, terms, utts, rows, stats, verdict_text, caveats,
                          _FW_VERSION[0], _GIT_HEAD[0], unverified, mix,
                          time.time() - t_start, args.lane,
                          alias=alias, arows=arows, asummary=asummary)
    _write_record(_record_path(args.out), _copy_path(args.copy_to), lines)
    return 0


# --- CLI -----------------------------------------------------------------------------------------
def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="t11c_replay.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--out", default=str(DEFAULT_OUT),
                   help="record directory (DIR/t11c_results.md); a .md path is the file "
                        "(default: the gitignored tools/asr-lab/results/t11c)")
    p.add_argument("--copy-to", default=None,
                   help="best-effort copy target (e.g. an architecture/ dir); failure prints "
                        "a reason (default: none — no copy unless passed explicitly)")
    p.add_argument("--alias", default=DEFAULT_ALIAS, metavar="TERM:HEARD",
                   help="ALIAS arm: configured term + the heard spelling it corrects "
                        f"(default {DEFAULT_ALIAS}); decodes with hints ON and applies "
                        "correct(right_closed=True). Replacements are never recognition "
                        "evidence. An empty value disables the arm.")
    p.add_argument("--min-free-mib", type=int, default=3072,
                   help="preflight VRAM threshold (default 3072)")
    p.add_argument("--max-utterances", type=int, default=None,
                   help=f"category-balanced cap (default {_DEFAULT_MAX_UTT}; hard cap "
                        f"{_MAX_UTT_CAP})")
    p.add_argument("--lane", choices=("both", "paced", "final"), default="both",
                   help="measurement lane(s) (default both)")
    p.add_argument("--terms-file", default=None,
                   help="one term per line (replaces the PINNED default list)")
    p.add_argument("--scratch-root", default=os.environ.get("TMPDIR", "/tmp"),
                   help="parent of the bounded t11c-* scratch dir (default $TMPDIR or /tmp)")
    p.add_argument("--dry-run", action="store_true",
                   help="print the utterance table and exit 0; BYPASSES the GPU preflight "
                        "(no nvidia-smi, no heavy import, no record)")
    args = p.parse_args(argv)
    args.max_utterances = args.max_utterances or _DEFAULT_MAX_UTT
    if args.max_utterances > _MAX_UTT_CAP:
        p.error(f"--max-utterances above {_MAX_UTT_CAP} is the hard cap (runtime budget)")
    # --alias TERM:HEARD -> (term, heard); an EMPTY value disables the arm; malformed input
    # is a usage error (exit 2), never a runtime failure.
    if args.alias == "":
        args.alias = None
    else:
        parts = args.alias.split(":")
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            p.error("--alias must be TERM:HEARD (e.g. hyprland:Hyperland); "
                    "an empty value disables the arm")
        term, heard = parts[0].strip(), parts[1].strip()
        if term.casefold() == heard.casefold():
            p.error("--alias TERM and HEARD must differ (case-insensitive)")
        args.alias = (term, heard)
    return args


def _print_table(utts: list[Utterance], hints: list[str], counts: dict) -> None:
    print(f"# T11c dry run — profile \"t11c\": {counts['terms']} terms, "
          f"rules_on={counts['rules_on']} rules_off={counts['rules_off']} "
          "(corrections: disabled (rules=0))")
    if counts.get("alias") is not None:
        term, heard = counts["alias"]
        print(f"# alias arm: {term} <- {heard} (hints ON + corrections enabled via "
              "correct(right_closed=True); deterministic replacements are NOT recognition "
              "evidence)")
    print(f"# record default: {DEFAULT_OUT / 't11c_results.md'} (gitignored; --out "
          "overrides; no default copy)")
    print(f"# utterance set (n={len(utts)}); hints: {len(hints)} terms\n")
    print(f"{'uid':<8} {'category':<11} {'source':<16} derived terms | reference")
    for u in utts:
        terms = ", ".join(u.terms) if u.terms else "—"
        ref = u.text if u.source == "tts" else "(real clip — reference withheld)"
        print(f"{u.uid:<8} {u.category:<11} {u.source:<16} {terms} | {ref}")


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    scratch = Path(tempfile.mkdtemp(prefix="t11c-", dir=args.scratch_root))
    atexit.register(_rmtree_quiet, scratch)
    try:
        return _dispatch(args, scratch)
    finally:
        _rmtree_quiet(scratch)  # /tmp is RAM: bounded scratch, torn down on every path


def _dispatch(args, scratch: Path) -> int:
    try:
        terms = _load_terms(args.terms_file)
    except (OSError, HarnessFailure) as exc:
        print(f"t11c: FAILURE: {exc}", file=sys.stderr)
        return 1
    if args.dry_run:
        # THE only mode that bypasses the preflight: no nvidia-smi, no heavy import, no record.
        hints, counts = build_profile(scratch, terms, alias=args.alias)
        utts = build_utterances(terms, args.max_utterances)
        _print_table(utts, hints, counts)
        return 0
    ok, env = preflight(args.min_free_mib)
    if not ok:
        print(f"t11c: NOT RUN ({env.get('reason')}): {env.get('detail', '')}", file=sys.stderr)
        _write_record(_record_path(args.out), _copy_path(args.copy_to),
                      render_not_run(env, args.min_free_mib))
        return 3
    _probe_environment()
    if _ENV_DRIVER[0] is not None:
        env["driver"] = _ENV_DRIVER[0]
    try:
        return _real_run(args, scratch, terms, env)
    except HarnessFailure as exc:
        print(f"t11c: FAILURE: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
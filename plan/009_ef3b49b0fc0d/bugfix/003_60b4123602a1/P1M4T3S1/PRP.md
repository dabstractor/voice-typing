# PRP — P1.M4.T3.S1: Hotword hints through `PromptedExecutor.install_initial_prompt` / `prime_prompt` into both decode calls

## Goal

**Feature Goal**: Thread PRD §4.11 **hotword hints** (the profile's bounded preferred terms —
`EffectiveVocabulary.hints`, P1.M4.T1.S1) through the CONFIRMED prompt seam into **both** faster-
whisper decode lanes (prompted and context-free) via `transcribe(..., hotwords=...)` (faster-whisper
1.2.1, transcribe.py:296), with a deterministic token budget carved out of the SAME 223-token prompt
window the seed uses (`max(0, min(96, budget) - seed_tokens)`; own terms first, inherited dropped
first), honest count-only reporting (`hotwords_state` applied|unavailable|none + applied/omitted
ints — NEVER text), graceful degradation (a model without `hotwords` ⇒ dictation continues, state
`unavailable`), and hints that survive rolling-context updates (`set_prompt()` never clears them).
Extends the IPC `prime_prompt` → `("prime_ack")` relay so the counts cross the child boundary.

**Deliverable** (2 MODIFY source + 2 MODIFY tests; NO new files):
1. `voice_typing/prompt_engine.py` — ADD `import inspect` (stdlib — currently NOT imported; only
   enum/logging/threading are); `PromptInstallResult` +3 fields (defaulted); `PromptedExecutor __init__`
   `_hotwords=None` + `_hotwords_ok=None`; `install_initial_prompt(text, *, hotwords=None)` with a
   VAR_KEYWORD-aware availability probe (computed AFTER the cold check; cached only for a real model)
   + budgeted fit on the warm CLEAR and APPLIED paths; `_transcribe_locked` adds `hotwords=` to a
   kwargs dict ONLY when `self._hotwords_ok and self._hotwords` (omitted otherwise); module constant
   `_HINT_TOKEN_CAP = 96` + helpers `_supports_hotwords(model)` + `_fit_hotwords(tok, budget,
   seed_tokens, hints)` + method `_install_hotwords(...)`.
2. `voice_typing/recorder_host.py` — `PrimeResult` +3 defaulted fields; `prime_prompt(text, *,
   hotwords=None, timeout=...)` adds `"hotwords"` to the cmd payload; child relay (:1572-1630)
   reads/validates it, passes it to `install_initial_prompt`, and adds the three count fields to
   the ack; host maps them (:578-596). Header payload doc (:21, :51) updated.
3. `tests/test_prompt_engine.py` — APPEND the hints matrix (~8 cases; fake-model pattern).
4. `tests/test_recorder_host.py` — APPEND the IPC hints cases (~5).

**Success Definition**:
- (a) `timeout 120 .venv/bin/python -m pytest tests/test_prompt_engine.py tests/test_recorder_host.py -q`
  → green (bash timeout 180); existing test bodies UNCHANGED; both files stay hermetic (no
  torch/ctranslate2 import).
- (b) `install_initial_prompt(text, *, hotwords=None)`: availability = the bound `model.transcribe`
  signature has a `hotwords` parameter OR a `**kwargs` VAR_KEYWORD (so the repo's `**kwargs` fakes
  probe as available — no existing test body may need editing); probed AFTER the `model is None` cold
  check, cached on the executor ONLY when a real model object was probed (never cached False on the
  cold/no-tokenizer paths; reset to None at the `self._model =` assignment site :613); fit hints in
  `EffectiveVocabulary.hints` order with the REAL tokenizer into `max(0, min(96, budget) -
  seed_tokens)`; store `self._hotwords = ", ".join(applied) or None`; `PromptInstallResult(state,
  tokens, hotwords_state, hotwords_applied, hotwords_omitted)`. The seed verdict is unchanged by
  hints (computed first; hints fit into the space the seed left).
- (c) `_transcribe_locked` builds a kwargs dict and adds `hotwords=self._hotwords` ONLY when
  `self._hotwords_ok and self._hotwords` — on BOTH the prompted and the context-free call
  (test-pinned via two transcribe invocations); when unavailable/none the kwarg is OMITTED.
- (c2) **Warm CLEAR + hints** (`text` is None/"" on a warmed executor with hints — the COMMON arm
  case: empty buffer / new paragraph, what S2 sends as `primer(None, hotwords=...)`): the CLEAR
  early return (~:484, which fires AFTER tok/budget exist) runs `_fit_hotwords(tok, budget, 0, hints)`
  (seed_tokens = 0 → hints may use the full `min(96, budget)`), stores `self._hotwords`, and returns
  `PromptInstallResult(PromptState.CLEAR, None, "applied", applied, omitted)` — the seed state stays
  CLEAR (the relay's "clear" verdict is unchanged) while hints ARE installed; the next transcribe
  carries `hotwords=` on both lanes. Test-pinned for BOTH `None` and `""` seeds.
- (d) Unavailable model (bound signature has NO `hotwords` parameter AND no `**kwargs`) ⇒
  `hotwords_state="unavailable"`, `_hotwords=None`, the transcribe call OMITS the kwarg, dictation
  continues. `hotwords=None`/`[]` ⇒ `"none"`. Cold executor with hints ⇒ UNCONFIRMED + `"unavailable"`
  (reported for that call, NOT cached — `_hotwords_ok` stays None). No-tokenizer with hints ⇒
  UNCONFIRMED + `"unavailable"` (no fit attempted). The cold path NEVER raises.
- (e) `set_prompt()` (rolling) never clears `_hotwords`; the next decode still carries them.
- (f) `prime_prompt(text, *, hotwords=None, timeout=...)` carries `hotwords` in the `("prime")`
  payload; the child validates `list[str]` (else None), passes it through, and the ack carries the
  three fields; `PrimeResult` maps them; a legacy ack (no fields) defaults `"none"/0/0`.
- (g) Seed + hints never exceed the prompt budget (assert `seed_tokens + hint_tokens <= budget`).
- (h) No text in logs/acks/exceptions/reprs — counts and state strings only.
- (i) Fences: no vocabulary.py/daemon/ctl/config/README edits (T3.S2 owns arm-time resolution,
  snapshot, status; T4 owns corrections).

## User Persona

**Target User**: Internal — **P1.M4.T3.S2** (daemon) resolves the profile at each arm and calls
`primer(seed, hotwords=effective.hints, timeout=...)`, then reads `hotwords_state` /
`hotwords_applied` / `hotwords_omitted` for the `voicectl status` vocabulary fields. End users get
names/jargon recognized on both the live partials and the final pass (PRD §4.11, BUG-005).

**Use Case**: `voicectl vocab add hyprland` → arm with `--vocab default` → the daemon primes the
child with the editor seed + hints `["hyprland", …]` → the child fits what the 223-token window
allows after the seed → every decode window prepends those hotword tokens → "Hyprland" is
transcribed correctly in partials AND the final. A model lacking `hotwords` keeps dictating.

**Pain Points**: (1) §4.11 hints have no path to the decoder. (2) Unbounded hints would left-clip
the seed (joint overflow — `get_prompt` clips each independently to 223). (3) Hints must ride the
CONFIRMED channel with count-only reporting (privacy rule: seed/hints are user data).

## Why

- Closes the recognition half of BUG-005 (hints on both lanes is acceptance #15's core).
- The seam is proven: `install_initial_prompt` is the CONFIRMED seed primitive; `prime_prompt` the
  acknowledged IPC channel; `_transcribe_locked` the ONE transcribe call.
- The budget rule prevents the joint-overflow defect by construction.

## What

Per research §3-5. Exact code below.

### Success Criteria

- [ ] (a)–(i) above; the two suites green; no new files; hermetic.
- [ ] Hints on both lanes; budget drops inherited first and reports omissions; unavailable → continues.
- [ ] Rolling `set_prompt` leaves hints intact; IPC carries counts; legacy ack back-compat.

## All Needed Context

### Context Completeness Check

_Pass._ Every consumed seam is quoted with line anchors; the library facts (hotwords kwarg,
`get_prompt` independent 223 clip, no `prefix=` in this repo) are verified facts; the full
algorithm + field additions + test matrix are pinned; validation commands are executable.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T3S1/research/hotword_hints_design.md
  why: "§1 library facts (do not re-derive), §2 the budget rule, §3-5 the three seams with exact
        change points, §6 the S2 output contract, §7 the test matrix, §8 fences."
  section: "ALL"
- file: voice_typing/prompt_engine.py
  why: "PromptInstallResult :180-189 (frozen; append 3 defaulted fields). prompt_token_budget :192
        (223 from max_length//2-1). _encode_ids / model_tokenizer (raw-HF vs wrapper; leading-space
        form ' '+s is the decode-side count form :503-516). install_initial_prompt :426-528 —
        the ORDER of its early returns: cold `if model is None` :459 (UNCONFIRMED) → budget/tok/
        enc/dec :461-464 → no-tokenizer UNCONFIRMED :466 → the WARM CLEAR early return :484 (`if not
        (text or '').strip(): self._prompt=None; return PromptInstallResult(PromptState.CLEAR)`) →
        the fit loop :503-516 (APPLIED returns (PromptState.APPLIED, n) at :527 — capture n as
        seed_tokens) → the empty-fit/bound-not-proven/exception UNCONFIRMED paths (all set
        self._prompt=None). set_prompt :410 (must NOT touch _hotwords). _transcribe_locked :601-624
        (the ONE transcribe call; its lazy-build line `self._model = self._build_model()` :613 is
        the ONLY `self._model =` assignment site — reset _hotwords_ok=None there). `inspect` is NOT
        imported today (:44-46 = enum/logging/threading) — add it."
  gotcha: "Everything under self._lock; never raise with seed/hint text; counts only in logs. The
           CLEAR early return (:484) fires AFTER tok/budget exist, so the hints fit can run there."
- file: voice_typing/recorder_host.py
  why: "cmd payload doc :21 / ack doc :51. PrimeResult :200-215 (frozen; append 3 defaulted).
        prime_prompt :533-596 (payload put at :563; ack→PrimeResult mapping :578-596 — add
        int(ack.get('hotwords_applied') or 0) etc.). Child relay :1556-1630 (reads payload :1572-1576;
        install call :1593; ack build :1620-1630 — add the three fields)."
  gotcha: "Validate hotwords is list[str] else None; the child must NOT import prompt_engine."
- file: voice_typing/vocabulary.py
  why: "EffectiveVocabulary.hints :103-112 — own terms first, then inherited (:383). READ-ONLY."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/personal_vocabulary.md
  why: "External dependency facts (:35-43) + contract 3 (:89-96) + the _HINT_TOKEN_CAP=96 default (:111)."
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T2S2/PRP.md
  why: "Contract: `--vocab` rides as request field 'vocab' (validated in _dispatch). S2 resolves it
        to EffectiveVocabulary.hints and calls THIS task's primer(hotwords=...). No overlap."
```

### Current → Desired tree

```bash
voice_typing/prompt_engine.py   # MODIFY: PromptInstallResult +3, __init__ +2 attrs, install_initial_prompt(hotwords=), _transcribe_locked hotwords=, _HINT_TOKEN_CAP, _fit_hotwords
voice_typing/recorder_host.py   # MODIFY: PrimeResult +3, prime_prompt(hotwords=), child relay passthrough + ack fields, payload docs
tests/test_prompt_engine.py     # APPEND hints matrix (~8)
tests/test_recorder_host.py     # APPEND IPC hints (~5)
# NOTHING ELSE (no vocabulary/daemon/ctl/config/README changes; no new files)
```

### Known Gotchas

```python
# CRITICAL #1 — JOINT OVERFLOW. get_prompt clips hints and seed INDEPENDENTLY to 223 each, then
#   concatenates → seed can be left-clipped. The fit rule (seed_tokens + hint_tokens <= budget) is
#   the guard; prove it in a test with a seed large enough that only one hint fits.
# CRITICAL #2 — COUNT ON THE DECODE-SIDE FORM. faster-whisper encodes " " + hotwords.strip(); count
#   hints with _encode_ids(tok, " " + ", ".join(applied + [cand])) — the same leading-space form the
#   seed install proves its count on (:503-516). Never count on a bare string.
# CRITICAL #3 — AVAILABILITY BY SIGNATURE, VAR_KEYWORD-AWARE, PROBED AFTER THE COLD CHECK. The repo's
#   ONLY fake transcribe signatures are `**kwargs` (tests/test_prompt_engine.py:90, test_streaming.py:320),
#   so a NAME-only check would probe every default fake as "unavailable" and the both-lanes test could
#   never go GREEN without editing existing test bodies (forbidden). Pin:
#       sig = inspect.signature(model.transcribe)
#       ok = "hotwords" in sig.parameters or any(
#           p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
#   Compute this ONLY after `if model is None` returns — a None model has no .transcribe → AttributeError,
#   which is NOT in (TypeError, ValueError): an at-entry probe would RAISE on the existing cold path and
#   break test_prompt_engine.py :720/:727/:734/:834. Cache on self._hotwords_ok ONLY when a real model
#   object was probed — NEVER cache False on the cold/no-tokenizer paths (that would permanently disable
#   hints after warmup). Reset _hotwords_ok=None at the `self._model =` assignment (:613). Never send an
#   unknown kwarg to the real model (TypeError would kill the decode) — hence the kwargs-dict guard.
# CRITICAL #4 — PRIVACY. hotwords are user vocabulary: NEVER in logs, acks, exceptions, repr. The
#   ack carries ints + a state string. logger lines: counts only.
# CRITICAL #5 — SEED VERDICT IS PRIMARY. Compute the seed install exactly as today; hints fit into
#   the REMAINING space. An UNCONFIRMED seed (prompt None) leaves seed_tokens=0 → hints may use the
#   full min(96,budget) — still never more than the budget.
# CRITICAL #6 — BOTH LANES. `use_prompt` gates only initial_prompt; hotwords= is UNCONDITIONAL.
# CRITICAL #7 — BACK-COMPAT. New PromptInstallResult / PrimeResult fields are DEFAULTED so every
#   existing positional/keyword ctor and legacy ack keeps working. ack.get("hotwords_applied") or 0.
# CRITICAL #8 — HERMETIC. No real torch/ctranslate2 in either test file (per their headers); the
#   faster_whisper monkeypatch pattern (_Model.transcribe(**kwargs) recording) is the fake model.
# CRITICAL #9 — set_prompt() MUST NOT touch _hotwords (rolling context ≠ hints). Pin it.
# CRITICAL #11 — THE WARM CLEAR PATH IS THE COMMON ARM CASE. The existing early return :484 fires
#   BEFORE any fit work whenever the editor seed is empty (empty buffer / new paragraph) — exactly
#   what S2 will send as primer(None, hotwords=effective.hints). Leaving it returning the defaulted
#   ("none", 0, 0) passes every check (a)-(i) while silently dropping hints. On that path: run
#   _fit_hotwords(tok, budget, 0, hints) (seed_tokens = 0), store self._hotwords, and return
#   PromptInstallResult(PromptState.CLEAR, None, "applied", applied, omitted) — state stays CLEAR so
#   the relay's "clear" verdict is unchanged. Test BOTH None and "" seeds on a warm fake.
# GOTCHA #10 — GNU timeout (120) + .venv/bin/python -m pytest; bash timeout 180. No daemon runs.
```

## Implementation Blueprint

### Data models

```python
# prompt_engine.py
@dataclass(frozen=True)
class PromptInstallResult:
    state: PromptState
    tokens: int | None = None
    hotwords_state: str = "none"      # "applied" | "unavailable" | "none"
    hotwords_applied: int = 0
    hotwords_omitted: int = 0

_HINT_TOKEN_CAP = 96                  # leaves >=127 of 223 for the seed/rolling context

def _fit_hotwords(tok, budget: int, seed_tokens: int, hints: list[str]) -> tuple[list[str], int]:
    """Deterministic budgeted fit (research §2). Returns (applied, omitted)."""
    room = max(0, min(_HINT_TOKEN_CAP, budget) - seed_tokens)
    applied: list[str] = []
    for h in hints:                      # own first, inherited last → inherited dropped first
        cand = ", ".join(applied + [h])
        if len(_encode_ids(tok, " " + cand)) <= room:
            applied.append(h)
    return applied, len(hints) - len(applied)

def _supports_hotwords(model: Any) -> bool:
    """True iff the bound transcribe accepts `hotwords` — by name OR via **kwargs (VAR_KEYWORD).
    Never raises. Call ONLY with a real (non-None) model object (the cold path returns first)."""
    fn = getattr(model, "transcribe", None)
    if not callable(fn):
        return False
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError, AttributeError):
        return False
    return "hotwords" in sig.parameters or any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    )

# recorder_host.py
@dataclass(frozen=True)
class PrimeResult:
    ... existing fields ...
    hotwords_state: str = "none"
    hotwords_applied: int = 0
    hotwords_omitted: int = 0
```

### `install_initial_prompt` changes — path by path (existing seed logic UNCHANGED; only `_hotwords` + the 3 new result fields are added)

Normalize hints ONCE at entry (before the lock; pure):
`hints = [h for h in (hotwords or []) if isinstance(h, str) and h.strip()]`.

```python
# --- helper method on PromptedExecutor: the ONLY place hints are fitted/stored. Returns (state, applied, omitted).
    def _install_hotwords(self, tok, budget: int, seed_tokens: int, hints: list[str]) -> tuple[str, int, int]:
        if not self._hotwords_ok:                 # probed + cached for a REAL model (never on the cold path)
            self._hotwords = None
            if hints:
                logger.info("context-prompt: hotwords unavailable on this model (%d hints ignored)", len(hints))
            return ("unavailable", 0, len(hints)) if hints else ("none", 0, 0)
        if not hints:
            self._hotwords = None
            return ("none", 0, 0)
        applied, omitted = _fit_hotwords(tok, budget, seed_tokens, hints)
        self._hotwords = ", ".join(applied) or None
        logger.info("context-prompt: hotwords applied=%d omitted=%d (seed %d/%d)",
                    len(applied), omitted, seed_tokens, budget)
        return ("applied" if applied else "none", len(applied), omitted)   # budget exhaustion ≠ "unavailable"

# --- the method: EVERY return path sets self._hotwords and returns the 3 fields ----------------------
    with self._lock:
        model = self._model
        if model is None:                         # COLD (existing :459) — model is None: NEVER probe here
            self._prompt = None
            self._hotwords = None
            return PromptInstallResult(PromptState.UNCONFIRMED, None,
                                       "unavailable" if hints else "none", 0, len(hints))
        if self._hotwords_ok is None:             # probed AFTER the cold check → a real model object
            self._hotwords_ok = _supports_hotwords(model)
        budget = prompt_token_budget(model); tok = model_tokenizer(model); enc = ...; dec = ...   # as today
        if budget is None or not callable(enc) or not callable(dec):       # NO-TOKENIZER (existing :466)
            self._prompt = None
            self._hotwords = None                 # no usable tokenizer → hints cannot be fitted
            return PromptInstallResult(PromptState.UNCONFIRMED, None,
                                       "unavailable" if hints else "none", 0, len(hints))
        if not (text or "").strip():              # WARM CLEAR (existing early return :484) — the COMMON arm case
            self._prompt = None
            hw = self._install_hotwords(tok, budget, 0, hints)     # seed_tokens = 0 → full min(96, budget)
            return PromptInstallResult(PromptState.CLEAR, None, *hw)   # state STAYS CLEAR (relay "clear" unchanged)
        try:
            ... existing fit loop (:503-516) → fitted, n ...           # UNCHANGED
            if not fitted:                        # existing UNCONFIRMED (empty fit)
                self._prompt = None
                hw = self._install_hotwords(tok, budget, 0, hints)  # seed absent → hints get the whole budget
                return PromptInstallResult(PromptState.UNCONFIRMED, None, *hw)
            if n == 0 or n > budget:              # existing UNCONFIRMED (bound not proven)
                self._prompt = None
                hw = self._install_hotwords(tok, budget, 0, hints)
                return PromptInstallResult(PromptState.UNCONFIRMED, None, *hw)
            self._prompt = fitted
            hw = self._install_hotwords(tok, budget, n, hints)     # APPLIED: hints fit into what the seed LEFT
            logger.info("context-prompt: initial install applied (%d tokens, budget %d)", n, budget)
            return PromptInstallResult(PromptState.APPLIED, n, *hw)
        except Exception as exc:  # noqa: BLE001 — existing fail-closed path
            self._prompt = None
            self._hotwords = None                 # tokenizer misbehaved → fail closed for hints too
            return PromptInstallResult(PromptState.UNCONFIRMED, None,
                                       "unavailable" if hints else "none", 0, len(hints))
```

`self._hotwords` is set on EVERY path; `_hotwords_ok` is cached ONLY after the cold return (a real
model object). The seed verdict is computed exactly as today and never downgraded by hints.

### `_transcribe_locked` change (the kwargs-dict guard IS the primary code)

```python
            if self._model is None:
                self._model = self._build_model()
                self._hotwords_ok = None            # cache tied to the LIVE model object (:613 is the only site)
            kwargs = dict(
                language=language or None,
                initial_prompt=self._prompt if use_prompt else None,   # use_prompt gates ONLY this
                beam_size=self._beam_size, vad_filter=True,
                condition_on_previous_text=False,
            )
            if self._hotwords_ok and self._hotwords:
                kwargs["hotwords"] = self._hotwords   # BOTH lanes; OMITTED when unavailable/none (criterion d)
            segments, info = self._model.transcribe(audio, **kwargs)
```

### recorder_host changes

```python
# prime_prompt signature + payload:
    def prime_prompt(self, text, *, hotwords=None, timeout=_PRIME_TIMEOUT_S) -> PrimeResult:
        ...
            self._cmd_q.put(("prime", {"token": tok, "generation": gen, "text": text,
                                       "hotwords": list(hotwords) if hotwords else None}))
# host ack mapping (after `tokens = ...`):
        hw_state = str(ack.get("hotwords_state", "none") or "none")
        hw_app = int(ack.get("hotwords_applied", 0) or 0)
        hw_om = int(ack.get("hotwords_omitted", 0) or 0)
        # include in EVERY return (dead/stale → "none"/0/0; resolved → from ack)
# child relay:
    raw_hw = payload.get("hotwords")
    hints = [h for h in raw_hw if isinstance(h, str)] if isinstance(raw_hw, list) else None
    ... res = _exec.install_initial_prompt(text, hotwords=hints)
    ... ack dict += {"hotwords_state": getattr(res, "hotwords_state", "none"),
                     "hotwords_applied": int(getattr(res, "hotwords_applied", 0) or 0),
                     "hotwords_omitted": int(getattr(res, "hotwords_omitted", 0) or 0)}
    # the "clear" (no targets) ack: hotwords_state "none", 0, 0
```

### Implementation Tasks

```yaml
Task 0: PREFLIGHT —
  timeout 120 .venv/bin/python -m pytest tests/test_prompt_engine.py tests/test_recorder_host.py -q | tail -1
  grep -n "hotwords" voice_typing/prompt_engine.py voice_typing/recorder_host.py   # expect: none (free)
  grep -rn "prefix=" voice_typing/ | grep -v "^.*#" || echo "ok: no prefix= (hints will apply)"
Task 1: tests/test_prompt_engine.py — APPEND (TDD RED), using the EXISTING `_warm_executor` /
        `_WarmModel` fakes UNCHANGED (their `transcribe(self, audio, **kwargs)` probes as available):
        both-lanes hints (prompted + context-free transcribe calls both record `hotwords=`);
        WARM CLEAR + hints: `install_initial_prompt(None, hotwords=["a","b"])` AND
        `install_initial_prompt("", hotwords=["a","b"])` → state CLEAR, hotwords_state "applied",
        hotwords_applied == 2, and the next transcribe (both lanes) carries `hotwords=`;
        inherited dropped first (seed sized so only `own` fits → applied=1, omitted=1);
        unavailable model (a NEW explicit-signature fake: `transcribe(self, audio, *, language,
        initial_prompt, beam_size, vad_filter, condition_on_previous_text)` — no `hotwords`, no
        `**kwargs`) → state "unavailable", transcribe kwargs LACK `hotwords`, transcribe succeeds;
        seed+hints ≤ budget (assert n + hint_tokens ≤ budget); set_prompt("rolling") leaves
        `_hotwords` intact and the next transcribe still carries them; hotwords=None/[] → "none",
        kwarg absent; COLD executor with hints → no raise, UNCONFIRMED + "unavailable", and
        `_hotwords_ok` stays None (NOT cached).
Task 2: prompt_engine.py per Blueprint → GREEN.
Task 3: tests/test_recorder_host.py — APPEND (RED): payload carries hints (`hotwords=["a","b"]` in
        the ("prime") cmd; None when omitted); relay passthrough + ack fields (the fake executor's
        install_initial_prompt receives `hotwords=`; a fake returning CLEAR + hotwords applied → ack
        state "clear" WITH hotwords_state "applied"/N/M — the relay's "clear" verdict unchanged);
        PrimeResult mapping; legacy ack (no fields) defaults "none"/0/0; non-list payload → None;
        dead/stale → "none"/0/0.
Task 4: recorder_host.py per Blueprint → GREEN.
Task 5: VALIDATE (below). Commit if directed:
  "P1.M4.T3.S1: hotword hints through install_initial_prompt/prime_prompt into both decode calls".
```

### Integration Points

```yaml
DOWNSTREAM (P1.M4.T3.S2 — NOT this task):
  - "primer(seed, hotwords=effective.hints, timeout=...) → result.hotwords_state/_applied/_omitted"
NOT WIRED HERE: "no daemon arm-path resolution, no status fields, no corrections, no config."
```

## Validation Loop

```bash
cd /home/dustin/projects/voice-typing
# L1
timeout 60 .venv/bin/python -m py_compile voice_typing/prompt_engine.py voice_typing/recorder_host.py \
  tests/test_prompt_engine.py tests/test_recorder_host.py && echo "L1 OK"
# L2 — THE gate (bash timeout 180)
timeout 120 .venv/bin/python -m pytest tests/test_prompt_engine.py tests/test_recorder_host.py -q | tail -1
# L3 — hermeticity + contract spot-check (no compositor/GPU)
timeout 60 .venv/bin/python - <<'EOF'
import sys, types, inspect
import voice_typing.prompt_engine as pe
assert not any(m in sys.modules for m in ("torch", "ctranslate2")), "prompt_engine import pulled torch"
r = pe.PromptInstallResult(pe.PromptState.APPLIED, 5)
assert (r.hotwords_state, r.hotwords_applied, r.hotwords_omitted) == ("none", 0, 0)
# VAR_KEYWORD-aware probe: a **kwargs fake (the repo's shape) MUST probe available; an explicit
# no-hotwords fake MUST NOT.
class Kw:
    def transcribe(self, audio, **kwargs): ...
class NoHot:
    def transcribe(self, audio, *, language, initial_prompt, beam_size, vad_filter,
                   condition_on_previous_text): ...
assert pe._supports_hotwords(Kw()) is True and pe._supports_hotwords(NoHot()) is False
# Cold path must NOT raise, reports "unavailable", and must NOT cache:
import threading
ex = pe.PromptedExecutor.__new__(pe.PromptedExecutor)   # bypass __init__ (model construction lives in warmup)
ex._model = None; ex._lock = threading.Lock(); ex._prompt = None; ex._hotwords = None; ex._hotwords_ok = None
res = ex.install_initial_prompt(None, hotwords=["x"])
assert res.state is pe.PromptState.UNCONFIRMED and res.hotwords_state == "unavailable" and ex._hotwords_ok is None
import voice_typing.recorder_host as rh
p = inspect.signature(rh.RecorderHost.prime_prompt).parameters
assert "hotwords" in p and p["hotwords"].default is None
print("L3 OK")
EOF
# L4 — scope + privacy guards
git status --porcelain    # ONLY the 4 files
grep -nE "hotwords" voice_typing/prompt_engine.py voice_typing/recorder_host.py | grep -iE "logger\.(info|warning|debug)" \
  | grep -vE "%d|count|omitted|applied" || echo "ok: no hint text in log lines"
git diff --stat voice_typing/vocabulary.py voice_typing/daemon.py voice_typing/ctl.py config.toml README.md | wc -l   # 0
```

## Final Validation Checklist

- [ ] L1–L4 green; the two suites green under `timeout 120` (bash 180); existing tests unchanged.
- [ ] Hints on both lanes (with the existing `**kwargs` fakes UNCHANGED); budget drops inherited
      first + reports omissions; unavailable (explicit no-hotwords fake) → kwarg omitted, continues.
- [ ] WARM CLEAR + hints (None AND "" seeds): state CLEAR, hotwords_state "applied", next
      transcribe carries hints on both lanes; the relay ack stays "clear" with the counts.
- [ ] Cold path: no raise, UNCONFIRMED + "unavailable", `_hotwords_ok` NOT cached (stays None).
- [ ] Seed + hints ≤ budget proven; rolling `set_prompt` leaves hints; IPC counts; legacy ack back-compat.
- [ ] Privacy: counts/state only in logs/acks/exceptions. Fences held (no vocab/daemon/ctl/config).
- [ ] No new files; both test files hermetic.

## Anti-Patterns to Avoid

- ❌ Don't probe availability at method entry (the cold path's `model is None` has no `.transcribe` →
      AttributeError raises instead of UNCONFIRMED) and don't cache False on cold/no-tokenizer paths
      (hints would be permanently dead after warmup) — probe after the cold check, cache only for a
      real model.
- ❌ Don't check `hotwords` by parameter NAME only — the repo's fakes are `**kwargs`; count VAR_KEYWORD.
- ❌ Don't pass `hotwords=` to a model whose signature lacks it (TypeError kills the decode) — guard
      with `self._hotwords_ok and self._hotwords` on a kwargs dict.
- ❌ Don't leave the WARM CLEAR early return returning the defaulted ("none",0,0) when hints were
      requested — that silently drops hints on the common empty-seed arm; fit with seed_tokens=0.
- ❌ Don't fit hints against the full 223 — subtract the seed's proven tokens (joint overflow).
- ❌ Don't count tokens on a bare string — use the leading-space decode-side form.
- ❌ Don't log/ack/raise hint or seed text — ints + state strings only.
- ❌ Don't let `set_prompt()` clear hints; don't gate `hotwords=` on `use_prompt` (both lanes).
- ❌ Don't edit vocabulary.py/daemon/ctl/config/README or add files (T3.S2/T4/M5 own them).
- ❌ Don't break back-compat (defaulted fields; `ack.get(...) or 0`); don't import torch in tests.

---

**Confidence Score: 9/10.** All three seams are quoted with line anchors; the library facts are
verified (no re-derivation needed); the budget rule, field additions, and both test matrices are
pinned; validation is executable. −1: the `install_initial_prompt` body is a long multi-return
method — the implementer must thread the three hotword fields through EVERY return path (mitigated
by the explicit per-path instruction + the both-lanes/legacy-ack tests catching a miss).

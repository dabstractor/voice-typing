# P1.M4.T3.S1 — hotword hints through install_initial_prompt / prime_prompt (verified at HEAD)

All anchors re-grepped this round. Hermetic (no torch/ctranslate2) — facts below come from the
venv's faster-whisper 1.2.1 SOURCE (via architecture/personal_vocabulary.md §External dependency
facts, already verified) and the live prompt_engine.py / recorder_host.py.

## 1. The library facts (do not re-derive)

- `WhisperModel.transcribe(..., hotwords: Optional[str])` — transcribe.py:296. Docstring: "Has no
  effect if prefix is not None" — `voice_typing/` NEVER passes `prefix=` (grep-confirmed) ⇒ hints apply.
- `get_prompt` :1532-1570: hotword tokens (`tokenizer.encode(" " + hotwords.strip())`) are prepended
  on EVERY decode window when `hotwords and not prefix`, clipped INDEPENDENTLY to `max_length//2-1`
  (=223), BEFORE `previous_tokens` (the seed/rolling context). ⇒ seed + hints can JOINTLY overflow
  the 223 window: the seed gets left-clipped if hints are too large. Hence the fit rule below.
- `prompt_engine.prompt_token_budget(model)` (:192) already derives 223 from the warmed model's
  `max_length`; `fit_initial_prompt` (:263) fits the seed to it. The HINT budget must be carved
  OUT of the same number.

## 2. The budget rule (contract 3, deterministic)

`hint_budget = max(0, min(96, budget) - seed_tokens)` where `budget = prompt_token_budget(model)`
and `seed_tokens` = the count the APPLIED seed install proved (`n` at :527; 0 when no seed /
prompt None). Fit hints IN ORDER (`EffectiveVocabulary.hints`: own terms first, then inherited —
P1.M4.T1.S1, vocabulary.py:103-112/:383) by tokenizing `", ".join(applied + [candidate])` with the
REAL tokenizer (`_encode_ids(tok, " " + s)` — the leading-space decode-side form), keeping a hint
only while the count ≤ hint_budget. `hotwords_applied` = len(applied); `hotwords_omitted` =
len(hints) - applied. This drops INHERITED terms first (they're last in the order) and reports the
omission as a count — never text. `_HINT_TOKEN_CAP = 96` leaves ≥127 of 223 for the seed (arch note
"ambiguities resolved": the stated default).

## 3. Seam: `PromptedExecutor.install_initial_prompt` (prompt_engine.py:426-528)

Signature today: `(self, text: str | None) -> PromptInstallResult`. Under `self._lock`: cold → UNCONFIRMED
(:459); no tokenizer/budget → UNCONFIRMED (:467); the fit loop :503-516 proves `n` on the space form;
APPLIED returns `PromptInstallResult(PromptState.APPLIED, n)` at :527; `_prompt = fitted` :523.
`PromptInstallResult` (:180-189) is a frozen dataclass `(state: PromptState, tokens: int|None = None)`.

CHANGE: `install_initial_prompt(text, *, hotwords=None)`. `PromptInstallResult` gains three
defaults-appended fields (so existing positional ctor calls stay valid):
`hotwords_state: str = "none"` (`"applied"|"unavailable"|"none"`), `hotwords_applied: int = 0`,
`hotwords_omitted: int = 0`. Availability = `inspect.signature` of the BOUND `model.transcribe`
accepts `hotwords` (compute ONCE per model, cache on `self._hotwords_ok`; fake models with
`**kwargs` ⇒ available). Unavailable ⇒ state "unavailable", `self._hotwords=None`, dictation
continues (hints silently off — the contract's "an unavailable model → dictation continues").
Seed outcome is UNCHANGED by hints (hints fit into the space the seed LEFT; the seed's APPLIED/
UNCONFIRMED verdict is computed first and never downgraded by hints).

## 4. Seam: `_transcribe_locked` (prompt_engine.py:601-624)

The ONE transcribe call: `self._model.transcribe(audio, language=..., initial_prompt=self._prompt
if use_prompt else None, beam_size=..., vad_filter=True, condition_on_previous_text=False)`.
CHANGE: add `hotwords=self._hotwords` unconditionally (BOTH the prompted and the context-free call
— `use_prompt` only gates `initial_prompt`). When `_hotwords is None` pass None (harmless; fake
models record it). Constructor sets `self._hotwords = None`; `set_prompt()` (:410) NEVER touches
`_hotwords` (rolling context updates leave hints intact — test-pinned).

## 5. Seam: recorder_host IPC (prime_prompt :533 / PrimeResult :200 / child relay :1556-1630)

`prime_prompt(text, *, timeout=_PRIME_TIMEOUT_S) -> PrimeResult` puts `("prime", {token,
generation, text})` and waits on `_prime_evt`; the child's handler (:1572+) dedups targets, calls
`_exec.install_initial_prompt(text)` (:1593), collapses to state applied/clear/unconfirmed and emits
`("prime_ack", {token, generation, state, tokens, lanes})` (:1620-1630); host maps ack → PrimeResult
(:578-596). `PrimeResult` (frozen) fields: state, tokens, lanes, generation, reason.

CHANGE: `prime_prompt(text, *, hotwords=None, timeout=...)` adds `"hotwords": list(hotwords) if
hotwords else None` to the cmd payload (the "prime" payload key-set is documented at :21 — add it);
the child reads `payload.get("hotwords")`, validates `list[str]` (else None), passes it through, and
adds the three count fields to the ack (ints + a state string only — no text). `PrimeResult` gains
`hotwords_state: str = "none"`, `hotwords_applied: int = 0`, `hotwords_omitted: int = 0`
(defaults-appended; host fills from ack via `int(ack.get(...) or 0)`). Existing acks without the
fields default cleanly (back-compat with an older child).

## 6. Output for P1.M4.T3.S2

S2 calls `primer(seed, hotwords=effective.hints, timeout=...)` (the daemon's primer duck = host
`prime_prompt`) and reads `result.hotwords_state / .hotwords_applied / .hotwords_omitted` for the
status surface. S2 OWNS: resolving the profile at each arm, the snapshot, status fields.

## 7. Tests (hermetic fake-model pattern)

`tests/test_prompt_engine.py` — `_warm_executor(model)` (:500), `_WarmModel(max_length=448,
tokenizer=...)` (:495), `_ListWrapperTokenizer` / raw-HF tokenizer (:449-470, :548-551), the
faster_whisper monkeypatch `_Model.transcribe(self, audio, **kwargs)` recording kwargs (:90-92).
ADD: (a) hints present on the partial lane AND the final lane (two transcribe calls: `use_prompt`
True/False — assert `kwargs["hotwords"]` on both); (b) budget drops inherited terms first — seed
of N tokens + hints [own, inherited] sized so only `own` fits → applied=1 omitted=1; (c) a model
whose `transcribe(self, audio, *, language, initial_prompt, beam_size, vad_filter,
condition_on_previous_text)` has NO `hotwords` ⇒ state "unavailable", transcribe kwargs lack
`hotwords`, transcribe still succeeds (dictation continues); (d) seed + hints never exceed the
budget (assert `n + hint_tokens <= budget`); (e) `set_prompt("rolling")` after install leaves
`_hotwords` intact and the next transcribe still carries them; (f) `hotwords=None`/`[]` ⇒ state
"none", `hotwords` passed as None.
`tests/test_recorder_host.py` — fake-child/real-relay pattern: (g) `prime_prompt(text,
hotwords=["a","b"])` puts the field in the cmd; (h) the child relay passes hints to a fake executor
and the ack carries the three fields; (i) `PrimeResult` maps them; (j) a legacy ack without the
fields defaults to "none"/0/0; (k) non-list hotwords payload → None. Keep BOTH files torch-free.

## 8. Fences

No vocabulary.py edits (hints come from `EffectiveVocabulary.hints` — P1.M4.T1.S1, landed); no
daemon/ctl/status wiring (T3.S2); no corrections (T4); no config keys; no README. `_HINT_TOKEN_CAP
= 96` is a code constant (arch note default). No text in logs/acks/exceptions — counts only.

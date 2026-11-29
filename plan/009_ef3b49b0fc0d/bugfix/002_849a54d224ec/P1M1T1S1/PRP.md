# PRP — P1.M1.T1.S1: Normalize tokenizer outputs throughout initial prompt fitting (BUG-001)

## Goal

**Feature Goal**: Make `PromptedExecutor.install_initial_prompt` **token-API agnostic** so a seeded native Start applies for realistic editor content instead of failing closed as `ended{load_failed}`. The installed faster-whisper 1.2.1 exposes `model.hf_tokenizer` as a **raw HF `tokenizers.Tokenizer`** whose `encode()` returns an `Encoding` object (not `list[int]`) and whose `decode()` accepts only int IDs — so any seed over the 223-token budget (~25 lines of code above the caret in Neovim; ~200+ words in Pi) raises `TypeError` inside `fit_initial_prompt`, gets swallowed to `""`, and maps to UNCONFIRMED → the daemon (correctly) fails closed. Normalize to **IDs** at one shared boundary for sizing, slicing, decoding, candidate checks and the installed count; honor faster-whisper's raw-HF conventions (non-special IDs; the model's leading-space seed form) when proving the count; keep newest-suffix, codepoint-safe, sentence-cut-free fitting and the runtime-derived budget.

**Deliverable**: Four files:
1. `voice_typing/prompt_engine.py` — an ID normalizer at the shared boundary (encode result → `list[int]`, accepting `Encoding.ids` or `list[int]` wrappers), applied in `fit_initial_prompt` (sizing/slicing/decoding/candidates) AND `install_initial_prompt` (the proven installed count); raw-HF leading-space + non-special-token conventions for the proven count; docstrings updated (Mode A). `PromptInstallResult(APPLIED,count)`/`CLEAR`/`UNCONFIRMED`, `executor.prompt`, recorder IPC unchanged.
2. `tests/test_prompt_engine.py` — **replace** the misleading `_real_fw_tokenizer`-based regression (it wraps a real faster-whisper *wrapper* — list semantics — and its WordLevel+ByteLevel decode concatenates words, proving neither the raw object's shape nor fidelity) with a **reversible real in-memory `tokenizers.Tokenizer`** (ByteLevel BPE from `ByteLevel.alphabet()`, no merges, `add_prefix_space=False`, ByteLevel decoder) on a **genuine over-budget seed < 4 KiB**; assert the **exact newest suffix**, punctuation/Unicode fidelity, and a **recomputed bound** (with the leading-space boundary case); keep the list-fallback and short-seed controls.
3. `integrations/neovim/README.md` "The seed" + `integrations/pi/README.md` "Target pinning / context seed" — Mode A: distinguish the **adapter-side 4 KiB bound** from the **model suffix/token budget** (runtime-derived, 448 → 223).
4. (No daemon change: `daemon.py::_native_start_worker` keeps mapping unconfirmed prime → `load_failed`; the confirmed prime path is consumed by P1.M3.T1.S1.)

**Success Definition**: (a) against a raw `tokenizers.Tokenizer` (Encoding-returning encode) with a seed > budget, `install_initial_prompt` returns `APPLIED` with `count <= budget` and `executor.prompt` == the exact newest normalized suffix (byte-exact, punctuation/Unicode intact); (b) the installed count equals the recomputed count on the model's leading-space seed form (no off-by-one on the space boundary); (c) `list[int]`-returning wrappers and the pure `_FakeTokenizer` keep working (existing tests green); (d) genuinely invalid state (cold model, missing tokenizer, unprovable count) still yields UNCONFIRMED + `prompt=None` — the fail-closed start is NOT bypassed; (e) no seed text is logged or returned; (f) the raw-HF regression is NOT skipped in CI (tokenizers 0.23.1 is installed in `.venv`); (g) only the listed files change.

## User Persona

**Target User**: The Neovim/Pi user dictating into a real file (more than ~25 lines above the caret) or a long Pi prompt — today's default experience fails closed with `ended: load_failed` even though `send_context` defaults to true.

**Use Case**: `editor-start` carries the newest ≤4 KiB pre-caret seed → the daemon's prime path calls `install_initial_prompt` → the fit trims to the model's token budget (newest suffix) → APPLIED → listening.

**Pain Points Addressed**: BUG-001 (Critical): seeded native Start fails for realistic editor content in both adapters; the fix only reached short seeds because every suite exercised fakes with `list[int]` semantics.

## Why

- **PRD §4.8.1 A:** "Trim the seed to the existing model prompt budget using the newest suffix, WITHOUT cutting it at the last sentence boundary." The current fitter can't even reach the trim on raw HF objects.
- **The API mismatch (verified + architecture/prompt_and_config.md):** `fit_initial_prompt` does `toks = encode(norm)` (:260), `len(toks)` (:261), `decode(toks)` (:264), `toks[cut:]`/`toks[:cut]` (:267-294) — all `TypeError` on an `Encoding`; `install_initial_prompt` separately does `n = len(enc(fitted))` (:433) — also `TypeError` → caught → "bound not proven" → UNCONFIRMED. The bare `except Exception: return ""` (:295) hides it.
- **faster-whisper's own conventions (prompt_and_config.md, upstream-pinned):** the wrapper `faster_whisper.tokenizer.Tokenizer.encode` requests `add_special_tokens=False` and extracts `.ids`; the model **prepends a space to a stripped seed** and keeps the last `max_length // 2 - 1` IDs. So the raw HF path must count with non-special IDs and prove the bound on the model-space-prefixed form.
- **Why normalize at the shared boundary, not per-callsite:** both the fitter and the installer consume encode results; one normalizer (accepting `Encoding.ids` or `list[int]`) keeps every sizing/slicing/decoding/candidate/count operation in IDs while leaving the pure test callables untouched.
- **Why the test must change:** `_real_fw_tokenizer` wraps a real faster-whisper *wrapper* (list semantics) — it cannot reproduce the raw object shape; and its WordLevel+ByteLevel decode concatenates words, so the long case proves no fidelity. The regression must run against a real in-memory raw `tokenizers.Tokenizer` — and must not be skippable in CI.

## What

Token-API normalization (IDs everywhere) + raw-HF convention-aware count proof + docstrings; replace the misleading regression with a reversible real-tokenizer test on an over-budget <4 KiB seed; README Mode A clarifications. No daemon/IPC/adapter-cap changes.

### Success Criteria

- [ ] A single normalizer turns any encode result into `list[int]` (`getattr(enc, "ids", enc)` or equivalent), used for sizing, slicing, decoding, candidate re-encode checks, and the installed count.
- [ ] Raw-HF path: IDs exclude special tokens (match faster-whisper's `add_special_tokens=False`); the proven installed count is computed on the model's leading-space seed form so it is valid for the decode-side window.
- [ ] `prompt_token_budget` stays runtime-derived (`max_length // 2 - 1`; 448 → 223); newest suffix, whitespace normalization, codepoint-safe cut (no split emoji/multibyte), no sentence-boundary cut — all preserved.
- [ ] `list[int]` wrappers + `_FakeTokenizer` unchanged in behavior; existing prompt-engine tests stay green.
- [ ] Cold model / missing tokenizer / unprovable count → UNCONFIRMED with `prompt=None` (fail-closed preserved); no seed text in logs/results.
- [ ] The misleading `_real_fw_tokenizer` regression is replaced by a non-skipped raw `tokenizers.Tokenizer` regression asserting exact tail + punctuation/Unicode + recomputed bound on a genuine over-budget seed < 4 KiB; list-fallback and short-seed controls retained.
- [ ] Both adapter READMEs distinguish the 4 KiB adapter bound from the model suffix/token budget (Mode A); `prompt_engine.py` fitting/install docstrings updated.
- [ ] Only the listed files change.

## All Needed Context

### Context Completeness Check

_Pass._ The fitter/installer code paths and their exact failure lines, the upstream conventions, the misleading test and why it misleads, the available in-memory tokenizer library (tokenizers 0.23.1 is installed), the README anchors, and the repro are all verified below. The implementer reads two regions at edit time (pinned by line): `fit_initial_prompt` :231-296 and `install_initial_prompt` :407-447.

### Verified Current State (re-verified this session)

**`voice_typing/prompt_engine.py`:**
- `prompt_token_budget(model)` (:192-206): `ml = getattr(model,"max_length")`; rejects bool/non-int; `budget = ml // 2 - 1`; None if `< 1`. 448 → 223. **Preserve** (runtime-derived; the test `test_prompt_token_budget_read_from_model_not_copied` pins it).
- `model_tokenizer(model)` (:209-228): prefers `hf_tokenizer`, falls back to `.tokenizer`; returns None unless encode/decode callable. **Preserve** (both pinned).
- `fit_initial_prompt(text, *, encode, decode, budget)` (:231-296): normalizes whitespace; **`toks = encode(norm)`; `total = len(toks)`; short path returns `norm` if `total <= budget`; `full = decode(toks)`; `fits(cut)` slices `toks[cut:]`/`toks[:cut]`, decodes, checks `decode(prefix)+decode(suffix) == full` (codepoint safety) and `len(encode(decoded_suffix)) <= budget`; binary search + downward refinement; returns `decode(toks[cut:])`; bare `except Exception: return ""`** (:295). ← **FAULT (Encoding not subscriptable / not a Sequence).**
- `PromptedExecutor.install_initial_prompt` (:407-447): under `_lock`; cold → UNCONFIRMED + `prompt=None`; budget/tokenizer missing → UNCONFIRMED; blank → CLEAR; `fitted = fit_initial_prompt(...)` → empty → "unconfirmed (empty fit)" UNCONFIRMED; **`n = len(enc(fitted))`; `n == 0 or n > budget` → "bound not proven" UNCONFIRMED**; else `APPLIED, n`. Never logs seed text (counts/type names only). ← **second FAULT point (`len(enc(fitted))` on Encoding).**
- `PromptInstallResult(state, tokens)` — fields exactly `{state, tokens}` (no text) — pinned by `test_prompt_state_is_str_backed_and_result_carries_counts_only`.

**`tests/test_prompt_engine.py`:** `_FakeTokenizer` (:449-486; BMP → 1 token, astral → marker+offset; split pair → U+FFFD glue) and `_WarmModel(max_length=448, tokenizer=…)` with the **`.tokenizer`** attribute (:488-498); `_warm_executor(model)`; **`_real_fw_tokenizer()`** (:505-522) builds `faster_whisper.tokenizer.Tokenizer(WordLevel+Whitespace+ByteLevel decoder)` via `pytest.importorskip("faster_whisper")` — a *wrapper* (list semantics; concatenative decode) — **the misleading regression to replace** (`test_install_initial_prompt_finds_real_faster_whisper_hf_tokenizer` :527-545 uses it). **Keep:** `test_install_initial_prompt_keeps_tokenizer_attribute_fallback` (:548), `…_unconfirmed_without_usable_tokenizer_attribute` (:555), `test_prompt_token_budget_read_from_model_not_copied` (:570), `test_install_initial_prompt_applied_on_warm_installs_fitted_tail` (:587, `_FakeTokenizer`, ends with `w399`), plus the rolling/trim/transcribe suites.
- **Module purity note:** the file's header keeps the module CUDA-free (lazy/skippable imports). The replacement test must use `tokenizers` directly (installed: **tokenizers 0.23.1** in `.venv`) — **do NOT** `importorskip` it (CI must never skip the raw-HF regression); importing `tokenizers` is CPU-only.

**Upstream conventions (prompt_and_config.md, pinned to faster-whisper 1.2.1 / tokenizers 0.23.1):** WhisperModel sets `hf_tokenizer` to the raw HF tokenizer; wrapper `encode` uses `add_special_tokens=False` and extracts `.ids`; `decode` takes IDs; the model prepends a space to a stripped seed and keeps the last `max_length // 2 - 1` IDs.

**Repro (PRD h3.0, no CUDA):** `tok = Tokenizer.from_file(~/.cache/huggingface/hub/models--Systran--faster-whisper-small.en/snapshots/*/tokenizer.json)`; `ex._model = SimpleNamespace(hf_tokenizer=tok, max_length=448)`; short seed → `APPLIED, 15` (control); 400-word seed → **UNCONFIRMED** ("empty fit") = the bug. (The regression must NOT depend on this cache file — build the tokenizer in memory.)

**README anchors (Mode A):** `integrations/neovim/README.md:142-150` "The seed (capture_seed, PRD §4.8.1 A)" — "NEWEST ≤ 4096 BYTES of text BEFORE the caret"; `integrations/pi/README.md:504` (and :300, :416) "derives the §4.8.1 A context seed: the newest ≤ 4 KiB pre-caret UTF-8 suffix" / "Target pinning" section. Neither mentions the model token budget.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/prompt_and_config.md
  why: §"BUG-001 — initial prompt budget, not rolling prompt" is the design authority: the raw-vs-wrapper
       distinction with upstream line links; "Normalize the encode result at the shared boundary (IDs for
       every encode/candidate/verification) while still accepting list-returning wrappers and original
       pure test callables"; "Match faster-whisper's raw HF special-token setting"; "ensure the reported
       final bound is also valid for the model's observed leading-space convention"; the exact replacement
       test design (ByteLevel BPE from ByteLevel.alphabet(), no merges, add_prefix_space=False, ByteLevel
       decoder; newest words + punctuation + multibyte; a leading-space boundary; <4 KiB; recomputed
       count == result count); keep fail-closed; never log the seed; daemon mapping unchanged.
  critical: "This touches the first-utterance initial install only — NOT rolling context, public IPC, or
            the adapter-side newest-4 KiB cap."
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/prd_snapshot.md
  why: h2.1 BUG-001 (the fault, the measured thresholds, the repro) + h2.5 recommendation (normalize via
        getattr(enc_result,'ids',enc_result); add a real-tokenizer over-budget test asserting APPLIED <= budget).
- file: voice_typing/prompt_engine.py
  pattern: "Pure helper (`fit_initial_prompt`) never raises → caller degrades to UNCONFIRMED; installer
            fail-closed under _lock; logs counts/type names only. Keep that discipline; add the ID
            normalizer as a small pure helper used by BOTH the fitter and the installer."
  gotcha: "The installer's proven count must be computed on the SAME ID basis as the fitter, and on the raw
           HF path on the model's leading-space form — otherwise a seed that fits exactly at the boundary
           can be reported APPLIED yet be left-clipped by the decoder (the exact failure the bound exists
           to prevent)."
- file: tests/test_prompt_engine.py
  why: _FakeTokenizer/_WarmModel (keep); _real_fw_tokenizer (REPLACE); the install tests to keep. Header
        keeps the module CUDA-free — `import tokenizers` is fine; do not importorskip it.
- file: integrations/neovim/README.md   # :142-150 "The seed"
- file: integrations/pi/README.md       # :504 / Target pinning — context seed
  why: Mode A — add one sentence each distinguishing the 4 KiB adapter bound (IPC input cap) from the
        model token budget (runtime-derived suffix trim, 448 → 223 tokens on the installed model).
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/prompt_engine.py              # prompt_token_budget :192; model_tokenizer :209; fit_initial_prompt :231-296; install_initial_prompt :407-447  ← EDIT
tests/test_prompt_engine.py                # _FakeTokenizer :449; _WarmModel :488; _real_fw_tokenizer :505 (REPLACE); install tests :527-600  ← EDIT
integrations/neovim/README.md              # "The seed" :142-150  ← EDIT (Mode A)
integrations/pi/README.md                  # context seed :504 / Target pinning  ← EDIT (Mode A)
voice_typing/daemon.py                     # _native_start_worker load_failed mapping  ← READ-ONLY (unchanged)
```

### Desired Codebase tree with files to be changed

```bash
voice_typing/prompt_engine.py          # MODIFY: ID normalizer at the shared boundary; raw-HF conventions for the proven count; docstrings
tests/test_prompt_engine.py            # MODIFY: replace _real_fw_tokenizer regression with a raw in-memory tokenizers.Tokenizer regression (+ controls)
integrations/neovim/README.md          # MODIFY: seed section — 4 KiB bound vs model token budget
integrations/pi/README.md              # MODIFY: context-seed section — 4 KiB bound vs model token budget
# NOTHING ELSE: daemon.py, recorder IPC, adapters' 4 KiB cap, rolling context untouched.
```

### Known Gotchas of our Codebase & Library Quirks

```python
# CRITICAL #1 — NORMALIZE AT ONE SHARED BOUNDARY, EVERYWHERE. Every operation that today touches the
# encode result — `len(toks)`, `decode(toks)`, `toks[cut:]`/`toks[:cut]`, `len(encode(candidate))` in
# `fits`, and the installer's `len(enc(fitted))` — must consume IDs. Implement ONE helper, e.g.
#   def _token_ids(encode_result) -> list[int]: return list(getattr(encode_result, "ids", encode_result))
# (a raw Encoding -> .ids; a list[int] wrapper -> itself; a pure test callable's list -> itself).
# Missing even ONE site (e.g. the candidate re-encode inside `fits`) reproduces the TypeError.

# CRITICAL #2 — RAW-HF CONVENTIONS FOR THE PROVEN COUNT. On the raw `tokenizers.Tokenizer` path:
#   (a) IDs must exclude special tokens — faster-whisper's wrapper encodes with add_special_tokens=False
#       and takes .ids. Call `encode(text, add_special_tokens=False)` when the tokenizer accepts the
#       kwarg (probe by signature/try), else fall back to `.ids` of the default call and strip any
#       special ids if detectable — simplest robust route: wrap encode in a small adapter that passes
#       add_special_tokens=False on the raw-HF path and normalizes to .ids.
#   (b) The model PREPENDS A SPACE to a stripped seed before encoding; prove the installed count on
#       " " + fitted (the model-space-prefixed form) so a seed at the exact boundary can't be reported
#       APPLIED yet left-clipped by the decoder. Keep the STORED prompt as the fitted text (the model
#       adds the space itself).
# The proven count reported in PromptInstallResult must be THIS count (recomputed), and the test
# recomputes it independently.

# CRITICAL #3 — DON'T CHANGE THE PURE TEST CALLABLES' CONTRACT. `_FakeTokenizer.encode` returns
# list[int] and takes only `text`; the fitter is also called directly with `encode=`/`decode=` in
# tests. The normalizer must accept those lists unchanged; the add_special_tokens kwarg must only be
# passed where the tokenizer supports it (never break the fakes). Keep `fit_initial_prompt`'s signature.

# CRITICAL #4 — FAIL-CLOSED STAYS. Cold model, missing tokenizer/budget, empty fit, or an UNPROVABLE
# count → UNCONFIRMED + prompt=None. Do NOT bypass daemon.py's load_failed mapping; do not "arm
# anyway". Genuinely invalid state must remain invalid — normalization only removes the FALSE
# invalids caused by the API mismatch.

# CRITICAL #5 — NO SEED LEAKAGE. Logs carry counts/type names only; PromptInstallResult has no text
# field. Keep it that way (the test `..._result_carries_counts_only` pins the field set).

# CRITICAL #6 — THE REPLACEMENT TEST MUST NOT SKIP IN CI. tokenizers 0.23.1 is in .venv. Use
# `from tokenizers import Tokenizer, models, pre_tokenizers, decoders` directly (no importorskip; no
# faster_whisper import; no model cache/network). Build a reversible ByteLevel BPE: vocab from
# ByteLevel.alphabet(), no merges, add_prefix_space=False, ByteLevel decoder — encode->decode
# round-trips EXACTLY (unlike the WordLevel+ByteLevel mismatch, which concatenated words).

# GOTCHA #7 — THE OVER-BUDGET SEED MUST BE GENUINELY OVER BUDGET AND < 4 KiB. ByteLevel BPE with no
# merges yields ~1 token per byte, so ~224+ bytes already exceed a 223 budget; a ~300-1500-byte seed
# with distinctive NEWEST words, punctuation (.,!?;:), quotes, and multibyte chars (é, 中文, an emoji
# like 👨‍👩‍👧) is over budget and well under 4096 bytes. Include a case where the leading space
# changes the token count (ByteLevel maps ' word' differently from 'word').

# GOTCHA #8 — PRESERVE THE FIT'S LAWS: whitespace normalization; NEWEST suffix; codepoint-safe cut
# (the round-trip check `decode(prefix)+decode(suffix)==decode(all)` — ByteLevel no-merges makes
# every byte its own token, so a multibyte char IS multi-token and the alignment check is exercised);
# NO sentence-boundary cut (.?! carry no meaning here); budget runtime-derived (never paste 223).

# GOTCHA #9 — THE `.tokenizer` FALLBACK AND `model_tokenizer` STAY AS-IS (both pinned). Only the
# encode-result handling changes.

# GOTCHA #10 — AGENTS.md two-timeout rule on every pytest run; .venv/bin/python -m pytest; no CUDA,
# no model load, no daemon. The prompt-engine suite is pure CPU.
```

## Implementation Blueprint

### Data models and structure

No schema change. Add one small pure helper in `prompt_engine.py` (e.g. `_token_ids(result) -> list[int]`, plus an encode adapter for the raw-HF special-token/leading-space conventions). `PromptInstallResult{state, tokens}` unchanged; `executor.prompt` unchanged.

### Implementation Tasks (ordered — TDD)

```yaml
Task 0: CONFIRM THE RED with a raw in-memory tokenizer (no CUDA, no cache):
  - .venv/bin/python: build a ByteLevel-BPE Tokenizer (ByteLevel.alphabet(), no merges,
    add_prefix_space=False, ByteLevel decoder); ex = PromptedExecutor(...); ex._model = SimpleNamespace(
    hf_tokenizer=tok, max_length=448); install a ~400-byte seed -> expect UNCONFIRMED ("empty fit") today.

Task 1: WRITE the replacement regression in tests/test_prompt_engine.py (RED first):
  - ADD a module-level helper `_raw_hf_tokenizer()` building the reversible ByteLevel BPE (tokenizers
    only; NO importorskip; NO faster_whisper import).
  - REPLACE `test_install_initial_prompt_finds_real_faster_whisper_hf_tokenizer` (and delete
    `_real_fw_tokenizer`) with:
      * test_install_initial_prompt_raw_hf_encoding_over_budget_applies_exact_newest_suffix:
        seed (<4 KiB, > budget) ending in distinctive words + punctuation + multibyte (e.g.
        "... tail: \"café 中文 👨‍👩‍👧 — done.\""); ex._model = SimpleNamespace(hf_tokenizer=_raw_hf_tokenizer(),
        max_length=448); res = ex.install_initial_prompt(seed); assert res.state is APPLIED;
        fitted = ex.prompt; assert fitted == seed normalized (" ".join(seed.split())) sliced to the
        exact newest suffix — compute the EXPECTED suffix independently in the test by walking
        codepoints from the end while the recomputed token count of the model-space form fits 223;
        assert fitted == expected (byte-exact); assert res.tokens == recomputed count <= 223; assert
        res.tokens == count(" " + fitted) (leading-space form) — the boundary proof.
      * a leading-space boundary case: a seed whose " "+text count is exactly budget vs budget+1 →
        the installed count must reflect the model-space form (APPLIED only when it fits).
  - KEEP as controls: `test_install_initial_prompt_keeps_tokenizer_attribute_fallback` (list
    wrapper via .tokenizer — adapt to a list-returning wrapper if it referenced _real_fw_tokenizer),
    `..._unconfirmed_without_usable_tokenizer_attribute`, `test_prompt_token_budget_read_from_model_not_copied`,
    `test_install_initial_prompt_applied_on_warm_installs_fitted_tail` (short/_FakeTokenizer), and
    add a short-seed raw-HF control (seed under budget → APPLIED, text unchanged, count == recomputed).
  - RUN -> confirm the raw-HF over-budget test is RED (UNCONFIRMED today).

Task 2: EDIT voice_typing/prompt_engine.py — the shared normalizer + raw-HF conventions:
  - ADD a pure helper near model_tokenizer:
        def _token_ids(result: Any) -> list[int]:
            ids = getattr(result, "ids", result)        # raw HF Encoding -> .ids; list wrappers -> itself
            return list(ids)
    and an encode adapter used on the raw-HF path:
        def _encode_ids(tok, text):  # non-special IDs (faster-whisper's wrapper convention)
            try:    enc = tok.encode(text, add_special_tokens=False)
            except TypeError: enc = tok.encode(text)      # list-returning wrappers / pure test callables
            return _token_ids(enc)
  - fit_initial_prompt: replace `toks = encode(norm)` with `toks = _token_ids(encode(norm))` (keep the
    pure-callable signature: normalization happens INSIDE the fitter; the candidate re-encode
    `len(encode(decoded_suffix))` -> `len(_token_ids(encode(decoded_suffix)))`; all slicing/decoding
    then operate on list[int]). If the raw-HF special-token convention can be honored inside the
    fitter without breaking pure callables, prefer passing the adapter from the installer (see below)
    and keeping the fitter generic.
  - install_initial_prompt: build `enc` as the adapter (`lambda t: _encode_ids(tok, t)`) and `dec` as
    `tok.decode`; after the fit, compute the proven count on the model-space-prefixed form when the
    tokenizer is a raw HF Tokenizer (detect via `hasattr(tok, "encode") and type(tok).__module__.startswith("tokenizers")`
    or by the encode result type): `n = len(_encode_ids(tok, " " + fitted))`; keep `n == 0 or n > budget →
    UNCONFIRMED` (fail-closed). Keep CLEAR/UNCONFIRMED branches verbatim; keep "never log the seed".
  - UPDATE docstrings (Mode A): fit_initial_prompt (IDs normalized; accepts Encoding or list[int]);
    model_tokenizer (raw HF vs wrapper); install_initial_prompt (proven count on the model-space form;
    raw-HF non-special IDs).

Task 3: EDIT the adapter READMEs (Mode A):
  - integrations/neovim/README.md "The seed": add one sentence — the ≤4 KiB cap is the ADAPTER/IPC input
    bound; the daemon additionally trims the seed to the MODEL's prompt token budget (runtime-derived,
    448 → 223 tokens on the installed faster-whisper) keeping the newest suffix — a long seed is trimmed,
    never rejected.
  - integrations/pi/README.md context-seed passage: the same distinction.

Task 4: VERIFY (gates below). No git commit unless the orchestrator directs. If asked:
  "P1.M1.T1.S1: normalize tokenizer outputs in initial prompt fitting (raw HF Encoding -> IDs; BUG-001)".
```

### Implementation Patterns & Key Details

```python
# Invariants after the change:
#  (1) Every encode result is reduced to list[int] before ANY sizing/slicing/decoding/counting —
#      Encoding.ids for raw HF, identity for list wrappers and pure test callables.
#  (2) The raw-HF path encodes with add_special_tokens=False (faster-whisper's wrapper convention) and
#      proves the installed count on " "+fitted (the model's leading-space seed form).
#  (3) Fit laws unchanged: normalize whitespace; newest suffix; codepoint-safe (round-trip check);
#      no sentence cut; budget = max_length//2-1 read from the warmed model.
#  (4) Fail-closed unchanged: cold/missing/unprovable -> UNCONFIRMED + prompt=None; daemon maps to
#      load_failed; no seed text in logs/results.
# Why this fixes BUG-001 at the root: the TypeError was raised by the fitter's OWN list assumptions,
# not by anything invalid about the state — normalization removes the false "invalid" while leaving
# every genuinely invalid state failing closed.
```

### Integration Points

```yaml
PROMPT ENGINE: PromptedExecutor.install_initial_prompt / fit_initial_prompt / model_tokenizer /
  prompt_token_budget — same signatures and result contract; consumed by the recorder-host prime path
  and `voicectl start* --context-stdin` (unchanged).
DAEMON (READ-ONLY): daemon.py::_native_start_worker keeps mapping UNCONFIRMED prime -> load_failed.
  The confirmed-prime path is consumed by P1.M3.T1.S1 (hermetic production journeys).
ADAPTERS (READ-ONLY code; README Mode A only): the newest-4 KiB adapter cap (utf8_suffix_within) is
  a separate bound and is NOT changed.
UNTOUCHED: rolling_context_prompt / set_prompt / transcribe paths; recorder IPC; config.
```

## Validation Loop

> AGENTS.md two-timeout rule on every pytest run; `.venv/bin/python -m pytest`; no CUDA/model cache/network; the prompt-engine suite is pure CPU.

### Level 0: RED with a raw in-memory tokenizer (before the change)

```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python - <<'PY'
import types
from tokenizers import Tokenizer, models, pre_tokenizers, decoders
from voice_typing.prompt_engine import PromptedExecutor
tok = Tokenizer(models.BPE(vocab={c: i for i, c in enumerate(decoders.ByteLevel.alphabet())}, merges=[]))
tok.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=False)
tok.decoder = decoders.ByteLevel()
ex = PromptedExecutor.__new__(PromptedExecutor)   # avoid any model construction
# minimal state the installer reads:
import threading; ex._lock = threading.RLock(); ex._model = types.SimpleNamespace(hf_tokenizer=tok, max_length=448); ex._prompt = None
seed = " ".join(f"word{i}" for i in range(120)) + " tail: café 中文 done."
res = ex.install_initial_prompt(seed)
print("today:", res)   # expect UNCONFIRMED (the bug) -> RED baseline
PY
```

### Level 1: The engine change landed (one-off)

```bash
cd /home/dustin/projects/voice-typing
.venv/bin/python - <<'PY'
import types, threading
from tokenizers import Tokenizer, models, pre_tokenizers, decoders
from voice_typing import prompt_engine as pe
tok = Tokenizer(models.BPE(vocab={c: i for i, c in enumerate(decoders.ByteLevel.alphabet())}, merges=[]))
tok.pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=False) if False else None
tok.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=False); tok.decoder = decoders.ByteLevel()
ex = PromptedExecutor = pe.PromptedExecutor.__new__(pe.PromptedExecutor)
ex._lock = threading.RLock(); ex._model = types.SimpleNamespace(hf_tokenizer=tok, max_length=448); ex._prompt = None
seed = " ".join(f"word{i}" for i in range(120)) + ' tail: "café 中文 👨‍👩‍👧 — done."'
res = ex.install_initial_prompt(seed)
assert res.state is pe.PromptState.APPLIED and res.tokens <= 223, res
assert ex.prompt.endswith('"café 中文 👨‍👩‍👧 — done."'), ex.prompt   # exact newest suffix, Unicode intact
n_space = len(tok.encode(" " + ex.prompt, add_special_tokens=False).ids)
assert res.tokens == n_space, (res.tokens, n_space)                  # model-space form proven
assert pe.PromptedExecutor.__new__(pe.PromptedExecutor) is not None
print("L1 PASS: raw-HF over-budget seed APPLIED; exact suffix; recomputed bound", res.tokens)
PY
```

### Level 2: The prompt-engine suite + neighbors green (raw-HF regression NOT skipped)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_prompt_engine.py -q -rs 2>&1 | tail -5
# Expected: all passed; -rs shows NO skipped raw-HF test (the list-fallback/short-seed controls pass).
timeout 300 .venv/bin/python -m pytest tests/test_recorder_host.py -q 2>&1 | tail -3   # if classified CUDA-free by AGENTS.md; otherwise skip this line per AGENTS.md
```

### Level 3: Static proof that every encode site is normalized

```bash
cd /home/dustin/projects/voice-typing
echo "--- no bare len(encode(...)) / toks[...] on an un-normalized encode result in prompt_engine.py ---"
grep -n "encode(" voice_typing/prompt_engine.py | grep -vE "_token_ids|_encode_ids|def |#" || echo "L3a PASS: every encode() call is wrapped by the normalizer"
grep -c "_token_ids\|_encode_ids" voice_typing/prompt_engine.py | xargs -I{} sh -c 'test {} -ge 5 && echo "L3b PASS: normalizer used at sizing/slicing/candidate/count sites ({})" || echo "L3b CHECK: only {} normalizer references"'
grep -q "add_special_tokens=False" voice_typing/prompt_engine.py && echo "L3c PASS: raw-HF non-special convention present" || echo "L3c FAIL"
grep -q "importorskip" tests/test_prompt_engine.py && grep -n "importorskip(\"tokenizers\"" tests/test_prompt_engine.py && echo "L3d FAIL: raw-HF regression skippable" || echo "L3d PASS: raw-HF regression not skippable"
grep -q "_real_fw_tokenizer" tests/test_prompt_engine.py && echo "L3e FAIL: misleading regression still present" || echo "L3e PASS: misleading regression replaced"
```

### Level 4: Scope

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only
git diff --name-only | grep -vE 'voice_typing/prompt_engine\.py|tests/test_prompt_engine\.py|integrations/neovim/README\.md|integrations/pi/README\.md' | grep -E '\.py$|\.md$|\.toml$|\.lua$|\.ts$' && echo "L4 FAIL: out of scope" || echo "L4 PASS: only the 4 files"
git diff voice_typing/daemon.py voice_typing/recorder_host.py | grep -q . && echo "L4 FAIL: daemon/recorder_host touched" || echo "L4 PASS: daemon.py + recorder_host.py untouched"
```

## Final Validation Checklist

### Technical Validation
- [ ] L0: RED reproduced with a raw in-memory `tokenizers.Tokenizer` (UNCONFIRMED on an over-budget seed).
- [ ] L1: APPLIED with count ≤ budget; exact newest suffix; punctuation/Unicode intact; count == recomputed model-space form.
- [ ] L2: `tests/test_prompt_engine.py` green with the raw-HF regression NOT skipped; controls retained.
- [ ] L3: every encode site normalized; non-special convention present; no `importorskip("tokenizers")`; `_real_fw_tokenizer` gone.
- [ ] L4: only the four files changed; daemon/recorder_host untouched.

### Feature Validation
- [ ] Raw `Encoding` and `list[int]` wrappers both work; pure test callables unchanged.
- [ ] Newest suffix / whitespace normalization / codepoint-safe cut / no sentence cut / runtime budget preserved.
- [ ] Cold model / missing tokenizer / unprovable count → UNCONFIRMED + `prompt=None` (fail-closed preserved; daemon `load_failed` mapping untouched).
- [ ] No seed text logged or returned; `PromptInstallResult` fields unchanged.

### Code Quality Validation
- [ ] One shared normalizer; fitter signature unchanged; raw-HF conventions isolated in the adapter.
- [ ] Docstrings updated (Mode A) in `prompt_engine.py`; both READMEs distinguish 4 KiB vs token budget.

### Scope Boundary Validation
- [ ] Rolling context / set_prompt / transcribe untouched; recorder IPC unchanged; adapter 4 KiB cap unchanged.
- [ ] P1.M3.T1.S1's production-journey work not pre-empted.

---

## Anti-Patterns to Avoid

- ❌ Don't patch only `fit_initial_prompt`'s `toks` and forget the candidate re-encode inside `fits` or the installer's `len(enc(fitted))` — any un-normalized site reproduces the TypeError.
- ❌ Don't paste `223` as a constant — the budget stays runtime-derived (`max_length // 2 - 1`).
- ❌ Don't prove the installed count on the bare fitted text for the raw-HF path — the model prepends a space; count `" " + fitted`.
- ❌ Don't include special tokens in the raw-HF count (faster-whisper's wrapper uses `add_special_tokens=False`).
- ❌ Don't break the pure test callables by passing `add_special_tokens=` unconditionally — probe/try; fall back to the plain call.
- ❌ Don't bypass fail-closed: cold/missing/unprovable stays UNCONFIRMED; never arm on an unconfirmed prime; never touch daemon's `load_failed` mapping here.
- ❌ Don't keep `_real_fw_tokenizer` (wrapper semantics + concatenative decode) or make the raw-HF regression `importorskip`-able — CI must run it.
- ❌ Don't read the HF cache / import faster_whisper / load a model in the test — build the tokenizer in memory.
- ❌ Don't log or return the seed text; don't add a text field to `PromptInstallResult`.
- ❌ Don't touch rolling context, the recorder IPC, the adapters' 4 KiB cap, or the adapter code (README-only Mode A).
- ❌ Don't run unwrapped pytest, CUDA suites, or the daemon.

---

## Confidence Score

**9/10** for one-pass success. The two fault sites and every un-normalized operation are enumerated with line numbers; the upstream conventions (non-special IDs, leading-space seed, `max_length//2-1`) are pinned in the architecture note; the misleading test and its exact replacement design (reversible ByteLevel BPE, no merges, `add_prefix_space=False`, over-budget <4 KiB seed, recomputed bound) are specified; `tokenizers` 0.23.1 is confirmed installed so the regression can't be skipped. The −1 covers the two implementer judgment points the contract leaves open — the exact mechanism for honoring `add_special_tokens=False` without breaking pure callables (try/TypeError probe vs signature check) and the precise detection of the raw-HF path for the leading-space count — plus standard tree-drift on the cited line numbers.

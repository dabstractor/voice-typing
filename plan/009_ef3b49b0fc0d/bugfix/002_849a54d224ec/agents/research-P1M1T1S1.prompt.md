Create a PRP for Subtask P1.M1.T1.S1 of the PRD. Store it at plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M1T1S1/PRP.md.

SCOPE: Write ONLY this item's PRP (P1.M1.T1.S1). You were asked for ONE PRP. Writing PRPs for other items in this session is allowed ONLY after you clear the MULTI-PRP BATCHING POLICY in the prompt (full task tree + full PRD + thorough per-item research for EVERY PRP you write). When in doubt, write one.
<item_title>Normalize tokenizer outputs throughout initial prompt fitting</item_title>
<item_description>RESEARCH: Read plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/prompt_and_config.md. The locked WhisperModel.hf_tokenizer is raw HF, unlike the wrapper in tests/test_prompt_engine.py.
INPUT: voice_typing/prompt_engine.py model_tokenizer(), fit_initial_prompt(), prompt_token_budget(), and PromptedExecutor.install_initial_prompt(); encode may return HF Encoding.ids or list[int] from existing wrappers.
LOGIC: Normalize to IDs for sizing, slicing, decoding, candidate checks and installed count. For raw HF use non-special IDs and prove the count against faster-whisper's leading-space convention. Preserve normalized newest, codepoint-safe suffix with no sentence cut; derive the budget from model.max_length (448 gives 223). Preserve known-clear and UNCONFIRMED on genuinely invalid state; do not bypass the daemon's fail-closed start or leak prompt text. Replace the misleading regression in tests/test_prompt_engine.py with a reversible real in-memory tokenizers.Tokenizer on a genuine over-budget seed under 4 KiB; assert exact tail, punctuation/Unicode, and recomputed bound, and keep list-fallback and short-seed controls.
MOCKING: Stub only the warmed model object; no WhisperModel, model cache, network, CUDA, mic or recorder startup. Do not skip the raw-HF regression in the CI environment.
OUTPUT: Existing PromptInstallResult(APPLIED, count)/CLEAR/UNCONFIRMED and executor.prompt with unchanged recorder IPC; the confirmed prime path is consumed by P1.M3.T1.S1.
DOCS: [Mode A] Update prompt_engine.py fitting/install docstrings, integrations/neovim/README.md The seed and integrations/pi/README.md Target pinning/context seed to distinguish the 4 KiB adapter bound from the model suffix/token budget.</item_description>
<prd_selectors>["h2.0","h2.1","h3.0","h2.5"]</prd_selectors>
<selected_prd_content>
heading:h2.0:
## Overview

Creative end-to-end hunt on HEAD 3b6ca98 (after the first hunt's 10 fixes and the validator's 7 fixes), hermetic only (private control sockets, fake recorder host, tripwire typing backend, no mic/CUDA/desktop; inner+outer timeouts on every command). Verified the claimed fixes where cheap (README drift, attribution header, npm test glob, toggle busy across all toggle/start variants, 4 KiB final boundary incl. multi-byte, idle → ended(idle), native-busy coverage). Beyond the suites I (1) drove install\_initial\_prompt against the REAL faster-whisper tokenizer without CUDA and found the validator's critical Issue 1 is only fixed for short seeds — any seed over the 223-token budget (\~200 words of prose, \~25 lines of code) still fails closed as load\_failed; (2) built the first real-stack journey the validator listed as 'not exercised' — real Neovim 0.12.6 on a PTY with the shipped Lua adapter against the PRODUCTION daemon — where plain Start→final→Stop (byte-exact splice, caret, Insert preserved), Stop-with-drain and Cancel-with-in-flight all pass, but a REAL keystroke during an in-flight utterance exposes that the production owner pump ends a `lost`/EOF session before the PRD's recovery-only drain can retain the in-flight words; (3) property-tested the generic StreamingOutput state machine (char/word chunking, debounce on/off, random wobble, 2,700 commits) with corrected invariants — zero mirror desyncs, zero committed-text rewinds; (4) fuzzed all 28 config keys with wrong-typed values — remaining gaps are minor; (5) probed the native protocol on the production pump (wrong-id frames, early/stale ACKs, shutdown, cancel-during-drain) — tight, apart from the shutdown recovery hint and the start-context busy shape. Found 5 issues: 1 critical, 1 major, 3 minor.
heading:h2.1:
## Critical Issues (Must Fix)

Issues that prevent core functionality from working.

### Issue 1: Seeded native Start still fails closed (ended: load\_failed) whenever the pre-caret seed exceeds the model prompt budget — i.e. for realistic editor content in both adapters

**Severity**: Critical
**ID**: BUG-001
**Location**: voice\_typing/prompt\_engine.py:260

**Description**:
PRD §4.8.1 A: 'Trim the seed to the existing model prompt budget using the newest suffix, WITHOUT cutting it at the last sentence boundary', and the adapters send 'at most the newest 4 KiB of text before \[the caret], across lines if needed' with send\_context defaulting to true. The validator's Issue 1 fix (commit 3b6ca98) only renamed the tokenizer attribute (model.hf\_tokenizer); it did not adapt the token API. The installed faster-whisper 1.2.1 exposes model.hf\_tokenizer as an HF `tokenizers.Tokenizer`, whose encode() returns a `tokenizers.Encoding` object (not a list\[int]) and whose decode() only accepts a sequence of int ids. PromptedExecutor.install\_initial\_prompt (prompt\_engine.py:414-428) passes those bound methods into fit\_initial\_prompt (prompt\_engine.py:231-295). That function only takes the simple path (`total <= budget` → return norm) for SHORT seeds; as soon as the seed exceeds the budget (prompt\_token\_budget = 448//2-1 = 223 tokens) it runs `toks = encode(norm)` (line 260), `full = decode(toks)` (line 264) and slices `toks[cut:]` — all three raise TypeError on an Encoding ('tokenizers.Encoding object is not subscriptable'; "argument 'ids': 'Encoding' object is not an instance of 'Sequence'"). The bare `except Exception: return ""` swallows it, install\_initial\_prompt logs 'initial install unconfirmed (empty fit)' (line 431) and returns UNCONFIRMED, and the daemon — correctly failing closed per 'If the child state is unknown, fail without arming' — ends the session `ended{reason: load_failed, recoverable: false}`. Measured with the real tokenizer (no CUDA): prose seeds apply up to \~204 words / 219 tokens and fail from \~306 words; PYTHON SOURCE fails already at \~104 words / 263 tokens (\~25 lines of code above the caret). So in Neovim, dictating into any real file with more than \~25 lines above the caret fails, and in Pi any non-empty prompt longer than \~200 words fails — the default experience of both integrations (P1's headline feature). Generic system-wide dictation is unaffected; `send_context=false` works around it. `voicectl start|start-block|start-stream --context-stdin` shares the same install path. Every suite stays green because install\_initial\_prompt is only exercised against fakes exposing `.tokenizer` with list\[int] semantics (tests/test\_prompt\_engine.py, tests/test\_recorder\_host.py) and all real-editor journeys run against a scripted peer.

**Steps to Reproduce**:
Unit (no CUDA, real tokenizer): `.venv/bin/python` → `from tokenizers import Tokenizer; tok = Tokenizer.from_file(~/.cache/huggingface/hub/models--Systran--faster-whisper-small.en/snapshots/*/tokenizer.json)`; `ex = PromptedExecutor('small.en','cuda','float16'); ex._model = types.SimpleNamespace(hf_tokenizer=tok, max_length=448)`; `ex.install_initial_prompt('Earlier the quick brown fox jumped over the lazy dog and then')` → PromptInstallResult(applied, 15 tokens) \[control]; `ex.install_initial_prompt(' '.join(f'word{i}' for i in range(400)))` → UNCONFIRMED (journal: 'context-prompt: initial install unconfirmed (empty fit)'). End to end (real Neovim 0.12.6 on a PTY, shipped Lua adapter, production VoiceTypingDaemon+ControlServer on a private $XDG\_RUNTIME\_DIR, fake recorder host whose prime\_prompt runs the real install\_initial\_prompt on the tokenizer stub): buffer line 'Hello world, tail', caret before 'tail', Insert mode, M.start() → listening → final spliced → M.stop() → ended(stopped) \[control passes]. Same with 300 words of prose before the caret: M.start() → on\_end('load\_failed', false); daemon journal: 'context-prompt: initial install unconfirmed (empty fit)' → 'native: ended … reason=load\_failed cause=None recoverable=False'. Locations: voice\_typing/prompt\_engine.py:209-226 (model\_tokenizer), :260-264 (list\[int] assumptions), :428-433 (UNCONFIRMED mapping); voice\_typing/daemon.py:505-507 (load\_failed mapping per validation report).
heading:h3.0:
### Issue 1: Seeded native Start still fails closed (ended: load\_failed) whenever the pre-caret seed exceeds the model prompt budget — i.e. for realistic editor content in both adapters

**Severity**: Critical
**ID**: BUG-001
**Location**: voice\_typing/prompt\_engine.py:260

**Description**:
PRD §4.8.1 A: 'Trim the seed to the existing model prompt budget using the newest suffix, WITHOUT cutting it at the last sentence boundary', and the adapters send 'at most the newest 4 KiB of text before \[the caret], across lines if needed' with send\_context defaulting to true. The validator's Issue 1 fix (commit 3b6ca98) only renamed the tokenizer attribute (model.hf\_tokenizer); it did not adapt the token API. The installed faster-whisper 1.2.1 exposes model.hf\_tokenizer as an HF `tokenizers.Tokenizer`, whose encode() returns a `tokenizers.Encoding` object (not a list\[int]) and whose decode() only accepts a sequence of int ids. PromptedExecutor.install\_initial\_prompt (prompt\_engine.py:414-428) passes those bound methods into fit\_initial\_prompt (prompt\_engine.py:231-295). That function only takes the simple path (`total <= budget` → return norm) for SHORT seeds; as soon as the seed exceeds the budget (prompt\_token\_budget = 448//2-1 = 223 tokens) it runs `toks = encode(norm)` (line 260), `full = decode(toks)` (line 264) and slices `toks[cut:]` — all three raise TypeError on an Encoding ('tokenizers.Encoding object is not subscriptable'; "argument 'ids': 'Encoding' object is not an instance of 'Sequence'"). The bare `except Exception: return ""` swallows it, install\_initial\_prompt logs 'initial install unconfirmed (empty fit)' (line 431) and returns UNCONFIRMED, and the daemon — correctly failing closed per 'If the child state is unknown, fail without arming' — ends the session `ended{reason: load_failed, recoverable: false}`. Measured with the real tokenizer (no CUDA): prose seeds apply up to \~204 words / 219 tokens and fail from \~306 words; PYTHON SOURCE fails already at \~104 words / 263 tokens (\~25 lines of code above the caret). So in Neovim, dictating into any real file with more than \~25 lines above the caret fails, and in Pi any non-empty prompt longer than \~200 words fails — the default experience of both integrations (P1's headline feature). Generic system-wide dictation is unaffected; `send_context=false` works around it. `voicectl start|start-block|start-stream --context-stdin` shares the same install path. Every suite stays green because install\_initial\_prompt is only exercised against fakes exposing `.tokenizer` with list\[int] semantics (tests/test\_prompt\_engine.py, tests/test\_recorder\_host.py) and all real-editor journeys run against a scripted peer.

**Steps to Reproduce**:
Unit (no CUDA, real tokenizer): `.venv/bin/python` → `from tokenizers import Tokenizer; tok = Tokenizer.from_file(~/.cache/huggingface/hub/models--Systran--faster-whisper-small.en/snapshots/*/tokenizer.json)`; `ex = PromptedExecutor('small.en','cuda','float16'); ex._model = types.SimpleNamespace(hf_tokenizer=tok, max_length=448)`; `ex.install_initial_prompt('Earlier the quick brown fox jumped over the lazy dog and then')` → PromptInstallResult(applied, 15 tokens) \[control]; `ex.install_initial_prompt(' '.join(f'word{i}' for i in range(400)))` → UNCONFIRMED (journal: 'context-prompt: initial install unconfirmed (empty fit)'). End to end (real Neovim 0.12.6 on a PTY, shipped Lua adapter, production VoiceTypingDaemon+ControlServer on a private $XDG\_RUNTIME\_DIR, fake recorder host whose prime\_prompt runs the real install\_initial\_prompt on the tokenizer stub): buffer line 'Hello world, tail', caret before 'tail', Insert mode, M.start() → listening → final spliced → M.stop() → ended(stopped) \[control passes]. Same with 300 words of prose before the caret: M.start() → on\_end('load\_failed', false); daemon journal: 'context-prompt: initial install unconfirmed (empty fit)' → 'native: ended … reason=load\_failed cause=None recoverable=False'. Locations: voice\_typing/prompt\_engine.py:209-226 (model\_tokenizer), :260-264 (list\[int] assumptions), :428-433 (UNCONFIRMED mapping); voice\_typing/daemon.py:505-507 (load\_failed mapping per validation report).
heading:h2.5:
## Recommendations

* BUG-001: make fit\_initial\_prompt token-API agnostic — normalize the encode result to a list of int ids (`getattr(enc_result, 'ids', enc_result)`) before slicing/decoding, and add one test that runs install\_initial\_prompt against a real `tokenizers.Tokenizer` (or faster\_whisper WhisperModel tokenizer) with a seed over the budget, asserting APPLIED with tokens <= budget.
* BUG-002: in the owner pump's step(), only terminate on a queue SELF-revocation (overflow / stale-ACK / ACK-timeout); a revocation made by native\_lost must leave the session in DRAINING so the bounded ASR drain can retain the in-flight utterance, then end with recoverable per the retained text. Add a production-pump test: `lost`/EOF with an utterance in flight → ended(target\_lost, recoverable:true) and editor-recover returns the drained text (the current lifecycle test bypasses the pump).
* BUG-003: at shutdown either report recoverable:false (and give the adapters a truthful shutdown message) or stop expiring the native recovery store before the terminal frame's promise is fulfilled.
* BUG-004: type-check feedback.state\_file (and the other free-form string keys), reject non-finite floats (math.isfinite) and negatives for the pause/idle keys and min\_chars.
* BUG-005: return the same `{ok:false, busy:true, …}` envelope from the start-context busy branch as the other arm commands.
* Add a hermetic CI leg that runs the real Neovim adapter (PTY) and the real Pi client against the production ControlServer for Start/final/Stop/Cancel/loss — the harness used here took \~150 lines and immediately exposed a protocol-level gap that fake-peer journeys cannot see.
</selected_prd_content>
<prd_index>
h1.0 Bug Fix Requirements
 h2.0 Overview
 h2.1 Critical Issues (Must Fix)
  h3.0 Issue 1: Seeded native Start still fails closed (ended: load_failed) whenever the pre-caret seed exceeds the model prompt budget — i.e. for realistic editor content in both adapters
 h2.2 Major Issues (Should Fix)
  h3.1 Issue 1: Target loss / disconnect while an utterance is in flight ends the native session immediately — the in-flight words are NOT drained into recovery (ended: target_lost, recoverable:false; voicectl recover → not_found)
 h2.3 Minor Issues (Nice to Fix)
  h3.2 Issue 1: Daemon quit with an unacknowledged final reports ended{shutdown, recoverable:true} and the adapters tell the user to run voicectl recover <id> — but recovery is wiped at exit, so the hint can never succeed
  h3.3 Issue 2: Config loader still accepts mistyped values that surface as runtime failures instead of load-time errors (feedback.state_file non-string; NaN/inf/negative floats; negative filter.min_chars)
  h3.4 Issue 3: start-context returns its native-busy rejection in a different wire shape than every sibling arm command (no busy:true flag)
 h2.4 Testing Summary
 h2.5 Recommendations
---
para:19 list:2
</prd_index>
<issue_feedback>

</issue_feedback>
<plan_status>Task Status Summary
==================================================

P1: Native dictation bug-fix release - Planned
  P1.M1: Reliable seeded starts and native termination - Planned
    P1.M1.T1: Fit long seeds with the real tokenizer (BUG-001) - Researching
      P1.M1.T1.S1: Normalize tokenizer outputs throughout initial prompt fitting - Researching (2 points)
    P1.M1.T2: Keep loss drains recovery-only through the owner pump (BUG-002) - Planned
      P1.M1.T2.S1: Preserve first revocation provenance in OfferQueue - Planned (1 points)
      P1.M1.T2.S2: Retain the fenced loss final without ending the owner early - Planned (2 points)
    P1.M1.T3: Stop advertising recovery at shutdown (BUG-003) - Planned
      P1.M1.T3.S1: Suppress the shutdown recovery promise in the daemon end state - Planned (1 points)
    P1.M1.T4: Surface truthful loss and shutdown notices in both editors - Planned
      P1.M1.T4.S1: Use daemon-authoritative recovery in Neovim warnings - Planned (1 points)
      P1.M1.T4.S2: Give Pi reason-specific terminal warnings - Planned (1 points)
  P1.M2: Consistent validation and busy replies - Planned
    P1.M2.T1: Close load-time validation gaps (BUG-004) - Planned
      P1.M2.T1.S1: Validate state-file type and minimum character range - Planned (1 points)
      P1.M2.T1.S2: Enforce finite nonnegative ASR durations - Planned (1 points)
      P1.M2.T1.S3: Validate ASR language and compute-type spellings offline - Planned (2 points)
    P1.M2.T2: Unify the context-start native-owner rejection (BUG-005) - Planned
      P1.M2.T2.S1: Return the sibling native busy envelope on start-context - Planned (1 points)
  P1.M3: Qualify the production stack and synchronize documentation - Planned
    P1.M3.T1: Exercise both shipped clients against the production socket - Planned
      P1.M3.T1.S1: Build the bounded private production-control test fixture - Planned (2 points)
      P1.M3.T1.S2: Drive the shipped Neovim adapter through a real PTY - Planned (2 points)
      P1.M3.T1.S3: Drive the real Pi client and net transport against the daemon - Planned (2 points)
    P1.M3.T2: Make the hermetic journeys run in CI - Planned
      P1.M3.T2.S1: Add the pinned Linux native-editor workflow - Planned (1 points)
    P1.M3.T3: Sync changeset-level documentation - Planned
      P1.M3.T3.S1: Reconcile README release behavior and hermetic test guidance - Planned (1 points)</plan_status>

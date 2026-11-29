# PROJECT INITIATION

**INPUT DOCUMENTATION (PRD):**
# Bug Fix Requirements

## Overview
Creative end-to-end hunt on HEAD 3b6ca98 (after the first hunt's 10 fixes and the validator's 7 fixes), hermetic only (private control sockets, fake recorder host, tripwire typing backend, no mic/CUDA/desktop; inner+outer timeouts on every command). Verified the claimed fixes where cheap (README drift, attribution header, npm test glob, toggle busy across all toggle/start variants, 4 KiB final boundary incl. multi-byte, idle → ended(idle), native-busy coverage). Beyond the suites I (1) drove install_initial_prompt against the REAL faster-whisper tokenizer without CUDA and found the validator's critical Issue 1 is only fixed for short seeds — any seed over the 223-token budget (~200 words of prose, ~25 lines of code) still fails closed as load_failed; (2) built the first real-stack journey the validator listed as 'not exercised' — real Neovim 0.12.6 on a PTY with the shipped Lua adapter against the PRODUCTION daemon — where plain Start→final→Stop (byte-exact splice, caret, Insert preserved), Stop-with-drain and Cancel-with-in-flight all pass, but a REAL keystroke during an in-flight utterance exposes that the production owner pump ends a `lost`/EOF session before the PRD's recovery-only drain can retain the in-flight words; (3) property-tested the generic StreamingOutput state machine (char/word chunking, debounce on/off, random wobble, 2,700 commits) with corrected invariants — zero mirror desyncs, zero committed-text rewinds; (4) fuzzed all 28 config keys with wrong-typed values — remaining gaps are minor; (5) probed the native protocol on the production pump (wrong-id frames, early/stale ACKs, shutdown, cancel-during-drain) — tight, apart from the shutdown recovery hint and the start-context busy shape. Found 5 issues: 1 critical, 1 major, 3 minor.


## Critical Issues (Must Fix)
Issues that prevent core functionality from working.

### Issue 1: Seeded native Start still fails closed (ended: load_failed) whenever the pre-caret seed exceeds the model prompt budget — i.e. for realistic editor content in both adapters
**Severity**: Critical
**ID**: BUG-001
**Location**: voice_typing/prompt_engine.py:260

**Description**:
PRD §4.8.1 A: 'Trim the seed to the existing model prompt budget using the newest suffix, WITHOUT cutting it at the last sentence boundary', and the adapters send 'at most the newest 4 KiB of text before [the caret], across lines if needed' with send_context defaulting to true. The validator's Issue 1 fix (commit 3b6ca98) only renamed the tokenizer attribute (model.hf_tokenizer); it did not adapt the token API. The installed faster-whisper 1.2.1 exposes model.hf_tokenizer as an HF `tokenizers.Tokenizer`, whose encode() returns a `tokenizers.Encoding` object (not a list[int]) and whose decode() only accepts a sequence of int ids. PromptedExecutor.install_initial_prompt (prompt_engine.py:414-428) passes those bound methods into fit_initial_prompt (prompt_engine.py:231-295). That function only takes the simple path (`total <= budget` → return norm) for SHORT seeds; as soon as the seed exceeds the budget (prompt_token_budget = 448//2-1 = 223 tokens) it runs `toks = encode(norm)` (line 260), `full = decode(toks)` (line 264) and slices `toks[cut:]` — all three raise TypeError on an Encoding ('tokenizers.Encoding object is not subscriptable'; "argument 'ids': 'Encoding' object is not an instance of 'Sequence'"). The bare `except Exception: return ""` swallows it, install_initial_prompt logs 'initial install unconfirmed (empty fit)' (line 431) and returns UNCONFIRMED, and the daemon — correctly failing closed per 'If the child state is unknown, fail without arming' — ends the session `ended{reason: load_failed, recoverable: false}`. Measured with the real tokenizer (no CUDA): prose seeds apply up to ~204 words / 219 tokens and fail from ~306 words; PYTHON SOURCE fails already at ~104 words / 263 tokens (~25 lines of code above the caret). So in Neovim, dictating into any real file with more than ~25 lines above the caret fails, and in Pi any non-empty prompt longer than ~200 words fails — the default experience of both integrations (P1's headline feature). Generic system-wide dictation is unaffected; `send_context=false` works around it. `voicectl start|start-block|start-stream --context-stdin` shares the same install path. Every suite stays green because install_initial_prompt is only exercised against fakes exposing `.tokenizer` with list[int] semantics (tests/test_prompt_engine.py, tests/test_recorder_host.py) and all real-editor journeys run against a scripted peer.

**Steps to Reproduce**:
Unit (no CUDA, real tokenizer): `.venv/bin/python` → `from tokenizers import Tokenizer; tok = Tokenizer.from_file(~/.cache/huggingface/hub/models--Systran--faster-whisper-small.en/snapshots/*/tokenizer.json)`; `ex = PromptedExecutor('small.en','cuda','float16'); ex._model = types.SimpleNamespace(hf_tokenizer=tok, max_length=448)`; `ex.install_initial_prompt('Earlier the quick brown fox jumped over the lazy dog and then')` → PromptInstallResult(applied, 15 tokens) [control]; `ex.install_initial_prompt(' '.join(f'word{i}' for i in range(400)))` → UNCONFIRMED (journal: 'context-prompt: initial install unconfirmed (empty fit)'). End to end (real Neovim 0.12.6 on a PTY, shipped Lua adapter, production VoiceTypingDaemon+ControlServer on a private $XDG_RUNTIME_DIR, fake recorder host whose prime_prompt runs the real install_initial_prompt on the tokenizer stub): buffer line 'Hello world, tail', caret before 'tail', Insert mode, M.start() → listening → final spliced → M.stop() → ended(stopped) [control passes]. Same with 300 words of prose before the caret: M.start() → on_end('load_failed', false); daemon journal: 'context-prompt: initial install unconfirmed (empty fit)' → 'native: ended … reason=load_failed cause=None recoverable=False'. Locations: voice_typing/prompt_engine.py:209-226 (model_tokenizer), :260-264 (list[int] assumptions), :428-433 (UNCONFIRMED mapping); voice_typing/daemon.py:505-507 (load_failed mapping per validation report).


## Major Issues (Should Fix)
Issues that significantly impact user experience or functionality.

### Issue 1: Target loss / disconnect while an utterance is in flight ends the native session immediately — the in-flight words are NOT drained into recovery (ended: target_lost, recoverable:false; voicectl recover → not_found)
**Severity**: Major
**ID**: BUG-002
**Location**: voice_typing/daemon.py:574

**Description**:
PRD §4.8.1 B: '`lost` invalidates and drains for recovery only'; 'Loss/disconnect first revokes delivery, then gracefully drains at most the already-in-flight utterance into recovery only'; §4.8.1 C: 'Target loss must show a visible warning (e.g. "Dictation stopped: draft or caret changed. Start again here. Unconfirmed text: `voicectl recover <id>`.")'; acceptance #14: 'Moving or losing the target stops insertion, shows a warning, and makes unconfirmed finals recoverable'. VoiceTypingDaemon.native_lost (daemon.py:4154-4196) does the right first half on LISTENING: `q.revoke(reason)`, `r.begin_drain(reason)` (line 4179) and arms the bounded ASR drain. But the PRODUCTION owner pump's step() (daemon.py:536-585) treats ANY live queue revocation as 'terminate now': `if revoked and live: d.terminate_native(reason, cause="queue-revoked", token=…)` (lines 574-580, written for overflow/stale-ACK self-revocation, CRITICAL #12). It does not distinguish a queue that revoked ITSELF from one revoked by native_lost, so on the next tick it ends the session while the daemon still reports `_drain=True` and `_text_in_flight=True`. The owner receives `finishing` immediately followed by `ended{reason: target_lost, recoverable: false}`; the in-flight utterance's final, arriving during the drain, is refused by the closed queue (no retain) and `editor-recover` returns `not_found`. Same for transport loss (EOF) and, by the same code path, lease/IO loss. Net effect in the field: the words the user was still speaking at the moment they edited the draft / moved the caret / the editor died — exactly the words not yet inserted — are lost, while both adapters display the PRD's 'unconfirmed text may be recoverable with voicectl recover <id>' hint for a `recoverable:true` end. The only suite test of this contract, tests/test_native_lifecycle.py::test_lost_revokes_first_then_drains_recovery_only, calls d.native_lost() directly with no pump running, so the integration short-circuit is invisible; tests/test_native_socket.py::test_owner_lost_command covers `lost` only with nothing in flight.

**Steps to Reproduce**:
(a) Production ControlServer + pump (tests/test_native_socket.py::_build_env, fake host): owner to LISTENING via _owner_listening; set the utterance in flight (`d._text_in_flight.set(); d._host.capture_boundary = _CaptureBoundary(3,1,1,77); d._host.relay_event = _ev(77)`); send `{"cmd":"lost","id":SID}` → owner frames: `finishing` then IMMEDIATELY `ended{reason:'target_lost', recoverable:false}` (daemon: stage=ENDED while `_drain` is True and `_text_in_flight` is set); 0.3 s later deliver the drain final (`d.on_final('words that were in flight')`, then `_text_returned(d)`) → `{"cmd":"editor-recover","id":SID}` replies `{ok:false,error:'not_found'}`. Same outcome with `c.close()` (EOF) in place of `lost`. (b) Real stack: real Neovim 0.12.6 on a PTY, shipped Lua adapter, production daemon on a private $XDG_RUNTIME_DIR: 'Hello world, tail', Insert mode, M.start() → listening; utterance marked in flight; a REAL 'x' keystroke typed into the PTY → buffer 'Hello world, xtail', adapter sends `lost` → on_end('target_lost', false); daemon journal 'native: ended … reason=target_lost cause=queue-revoked recoverable=False hint=none'; the in-flight final is not retained; `editor-recover` → not_found. Controls on the same harness: Stop with an utterance in flight correctly drains (final spliced at caret byte 43, ended(stopped)); Cancel correctly discards (ended(cancelled)).


## Minor Issues (Nice to Fix)
Small improvements or polish items.

### Issue 1: Daemon quit with an unacknowledged final reports `ended{shutdown, recoverable:true}` and the adapters tell the user to run `voicectl recover <id>` — but recovery is wiped at exit, so the hint can never succeed
**Severity**: Minor
**ID**: BUG-003
**Location**: voice_typing/daemon.py:4397

**Description**:
PRD §4.8.1 B end reasons: 'Shutdown/host failure clean up without promising a recoverable drain'; §4.8.1 C: 'No durable recovery promised after daemon restart' and 'Do not claim text was definitely unapplied…'. VoiceTypingDaemon.request_shutdown (daemon.py:4360+) calls `self.terminate_native('shutdown', cause='shutdown')` (line 4392), which emits `ended{reason:'shutdown', recoverable:true}` whenever an offer is unacknowledged, and then IMMEDIATELY `self._native_expire_at_exit()` (line 4397) clears the whole native recovery store (the same pair at lines 4700-4701). The Pi adapter renders every `recoverable:true` end as 'voice-typing: dictation ended (shutdown) — recover the text with `voicectl recover <id>`.' (integrations/pi/session.ts:170-172 endMessage) and Neovim shows the equivalent RECOVER_HINT (integrations/neovim/lua/voice_typing/actions.lua:46). The user then runs the command against a daemon that has exited (exit 2) or restarted (`not_found`) — the unconfirmed words are gone and the UI pointed at a recovery path that cannot work. Narrow window (≤5 s ACK deadline, or `systemctl --user stop voice-typing` during an editor session), hence minor. Either report `recoverable:false` for shutdown (with a shutdown-specific, truthful message), or keep the retention promise by not expiring before the process actually exits / handing the text to the client in the terminal frame's channel.

**Steps to Reproduce**:
Production ControlServer + pump (tests/test_native_socket.py::_build_env): owner to LISTENING; deliver an accepted final and do NOT ack (`_emit_final(env, 7, 'unacked words here')` → owner receives final seq 1); on a second connection send `{"cmd":"quit"}` → owner receives `ended{id, reason:'shutdown', recoverable:true}`; request_shutdown then runs `_native_expire_at_exit()` (store cleared). Pi: with a fake server, session.ts endMessage() → 'dictation ended (shutdown) — recover the text with `voicectl recover <id>`.'

### Issue 2: Config loader still accepts mistyped values that surface as runtime failures instead of load-time errors (feedback.state_file non-string; NaN/inf/negative floats; negative filter.min_chars)
**Severity**: Minor
**ID**: BUG-004
**Location**: voice_typing/config.py:329

**Description**:
The BUG-007 fix added bool checks and some range checks, but a per-key fuzz of all 28 keys shows remaining gaps. (1) `[feedback] state_file` has no type check: `state_file = 123`, `true`, `[]` or `1.5` all load; a truthy non-string is returned verbatim by FeedbackConfig.resolved_state_file() (config.py:380-388) and the first state write raises `TypeError: 'int' object is not callable` on the feedback path instead of a clear config error. (2) Float keys `asr.realtime_processing_pause`, `asr.auto_stop_idle_seconds`, `asr.auto_unload_idle_seconds`, `asr.post_speech_silence_duration` accept `nan`, `inf` and (for realtime_processing_pause / auto_stop_*_seconds) negative values: `auto_stop_idle_seconds = nan` makes every idle comparison false-y in the wrong direction (immediate auto-stop arming), a negative pause is handed to RealtimeSTT's sleep. (3) `filter.min_chars = -1`/`-999` loads. (4) Free-form enums `asr.compute_type`/`asr.language` accept arbitrary strings ('float8', 'zzz') and only fail at first arm inside faster-whisper. PRD §4.5/BUG-007's own contract is that a typo'd config surfaces loudly at load. All fuzzer rejections that DO fire are clean TypeError/ValueError (no tracebacks).

**Steps to Reproduce**:
`VoiceTypingConfig.from_toml_file()` on `[feedback]\nstate_file = 123\n` → loads (state_file == 123); with `cfg.resolved_state_file = cfg.feedback.resolved_state_file()` (= 123) `Feedback(cfg).update_partial('hello')` raises TypeError. `[asr]\nrealtime_processing_pause = -0.15\n`, `[asr]\nauto_stop_idle_seconds = nan\n`, `[filter]\nmin_chars = -1\n`, `[asr]\ncompute_type = "float8"\n` → all load without error.

### Issue 3: `start-context` returns its native-busy rejection in a different wire shape than every sibling arm command (no `busy:true` flag)
**Severity**: Minor
**ID**: BUG-005
**Location**: voice_typing/daemon.py:4279

**Description**:
While a native editor session owns the mic, `start`, `start-block`, `start-stream`, `toggle`, `toggle-block`, `toggle-stream`, `toggle-lite` and `cancel` all reply `{"ok":false,"listening":false,"busy":true,"error":"busy: a native editor session owns the mic"}` (daemon.py ~5255-5306), and the README/ctl help tell users to key on that to learn that an editor session owns the mic. The context-only start takes a different branch (daemon.py:3279-3298 → 4279) and replies `{"ok":false,"listening":false,"context_seeded":false,"error":"start-context rejected: busy (arming, listening or draining)"}` with NO `busy` key. Behaviorally both are refused without arming (correct), but any caller/UI that branches on the `busy` flag treats the context-only busy as an ordinary failure. PRD §4.8.1 A/B only require rejection, so this is a consistency defect.

**Steps to Reproduce**:
Production ControlServer (tests/test_native_socket.py::_build_env), owner to LISTENING; second connection: `{"cmd":"start","context":"some seed text"}` → `{ok:false, busy:None, context_seeded:false, error:'start-context rejected: busy (arming, listening or draining)'}`; on the same connection `{"cmd":"start"}` → `{ok:false, busy:true, error:'busy: a native editor session owns the mic'}`.

## Testing Summary
- Total bugs found: 5
- Critical: 1
- Major: 1
- Minor: 3

## Recommendations
- BUG-001: make fit_initial_prompt token-API agnostic — normalize the encode result to a list of int ids (`getattr(enc_result, 'ids', enc_result)`) before slicing/decoding, and add one test that runs install_initial_prompt against a real `tokenizers.Tokenizer` (or faster_whisper WhisperModel tokenizer) with a seed over the budget, asserting APPLIED with tokens <= budget.
- BUG-002: in the owner pump's step(), only terminate on a queue SELF-revocation (overflow / stale-ACK / ACK-timeout); a revocation made by native_lost must leave the session in DRAINING so the bounded ASR drain can retain the in-flight utterance, then end with recoverable per the retained text. Add a production-pump test: `lost`/EOF with an utterance in flight → ended(target_lost, recoverable:true) and editor-recover returns the drained text (the current lifecycle test bypasses the pump).
- BUG-003: at shutdown either report recoverable:false (and give the adapters a truthful shutdown message) or stop expiring the native recovery store before the terminal frame's promise is fulfilled.
- BUG-004: type-check feedback.state_file (and the other free-form string keys), reject non-finite floats (math.isfinite) and negatives for the pause/idle keys and min_chars.
- BUG-005: return the same `{ok:false, busy:true, …}` envelope from the start-context busy branch as the other arm commands.
- Add a hermetic CI leg that runs the real Neovim adapter (PTY) and the real Pi client against the production ControlServer for Start/final/Stop/Cancel/loss — the harness used here took ~150 lines and immediately exposed a protocol-level gap that fake-peer journeys cannot see.


**PRD STRUCTURE INDEX:**
Use these selectors in `prd_selectors` to reference specific sections for each subtask.
Downstream PRP agents will only receive the selected sections, not the full PRD.

```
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
```

**INSTRUCTIONS:**
1.  **Analyze** the PRD above.
2.  **Spawn** subagents immediately to research the current codebase state and external documentation. validate that the PRD is feasible and identify architectural patterns to follow.
3.  **Store** your high-level research findings in the `plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/` directory. This is critical: the downstream PRP agents will rely on this documentation to generate implementation plans.
4.  **Decompose** the project into the JSON Backlog format defined in the System Prompt. Ensure your breakdown is grounded in the reality of the research you just performed.
5.  **Populate `prd_selectors`** for each subtask using selectors from the PRD STRUCTURE INDEX. Reference ALL relevant sections.
6.  **CRITICAL: Write the JSON to `./plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/tasks.json` (current working directory) using your file writing tools.** Do NOT output the JSON to the conversation. Do NOT search for or modify any existing tasks.json files in other directories. Create a NEW file at `./plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/tasks.json`. The file MUST exist when you are done.

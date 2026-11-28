Create a PRP for Subtask P1.M1.T1.S1 of the PRD. Store it at plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M1T1S1/PRP.md.

SCOPE: Write ONLY this item's PRP (P1.M1.T1.S1). You were asked for ONE PRP. Writing PRPs for other items in this session is allowed ONLY after you clear the MULTI-PRP BATCHING POLICY in the prompt (full task tree + full PRD + thorough per-item research for EVERY PRP you write). When in doubt, write one.
<item_title>Reconcile the displayed tail against the guarded whole final (BUG-003)</item_title>
<item_description>RESEARCH NOTE: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/core.md records the extend/revise fault, stale tests and T8 oracle limits.
INPUT: voice_typing/streaming.py StreamingOutput.commit(final_text), _committed, _tail, _lead_sep and _pending_leading_space; voice_typing/textproc.py apply_streaming_guards(committed, fragment).
LOGIC: Guard the entire whitespace-normalized final exactly once against prior committed context, keeping synthetic separators out of the language rule. Diff its resulting bytes/text against the displayed tail at character boundaries without guarding the delta again or retaining case-only mismatches that change the visible result. Preserve the correctly normalized zero-rewind extension case, minimal rewind of only divergent uncommitted text, no lone-space writes, deferred separator truth, append_space behavior, frozen/no-op/failure and repeated-final absorb branches; leave on_partial and nonstreaming delivery unchanged. Replace contradicted test_streaming_commit.py pins; assert extend/revise/punctuation-only, next sentence capital, real mid-paragraph guard against an earlier nonterminal commit, and independent seeded screen differentials across wobble/debounce. Tighten tests/test_streaming.py T8 commit-screen oracle to compare against actual cleaned finals plus prior committed context; cover a controlled three-terminator sequence, and run targeted utt_simple/utt_multi GPU qualification where CUDA/assets exist. Assert preservation only of model-supplied punctuation as allowed by the guard, never invent missing terminators; record explicit hardware/asset skip reason if unavailable.
MOCKING: Fake typing/backend screen, feedback, clock and deterministic partial/final inputs; only the bounded T8 qualification uses a real model with fed WAVs and a virtual screen, no mic or live desktop.
OUTPUT: The same commit(final_text) interface advances the finalized transcript and feedback from the corrected output, verified by exact screen assertions; P1.M3.T4.S1 summarizes the landed guard behavior.
DOCS: [Mode A] Update StreamingOutput.commit and textproc.apply_streaming_guards docstrings and README.md streaming correction paragraph if it misstates the guard. P1.M3.T4.S1 owns the overview sweep.</item_description>
<prd_selectors>["h2.0","h2.2","h3.2","h2.4","h2.5"]</prd_selectors>
<selected_prd_content>
heading:h2.0:
## Overview

Creative end-to-end hunt on HEAD d07e519 (post-fix), hermetic only (private control sockets + the repo's fake recorder host/tripwire backends; real Pi TS client over node:net; real Neovim client over fakes; two real-GPU T8 harness runs on the PRD's own WAV assets; property tests of the streaming state machine; exhaustive cross-language differentials for Unicode whitespace (29 cps, identical in Python/TS/Lua) and seed truncation (14 boundary cases, identical); config-loader fuzzing; CLI probes against a fake daemon). The standard validation's areas (unit suites, README pins, smoke legs) were deliberately not re-run. Found 10 issues the standard pass missed: (1) `voicectl session` dies with an unhandled FrameError for any session over \~32 KiB, stranding text the PRD caps at 1 MiB; (2) BOTH editor adapters drop the in-flight utterance on Stop (5 s Finishing hang + `ended(timeout, recoverable)` warning) — the PRD's 'Stop (finish the current utterance)' is unimplemented on the client side; (3) the default system-wide streaming mode strips sentence-final periods and cascades into lowercase run-on transcripts, confirmed with the real model on utt\_simple.wav/utt\_multi.wav, and pinned as 'intended' by a unit test; (4) the Neovim adapter has no Start/Stop/Cancel wiring at all while the README advertises a `:VoiceTyping` surface; (5) every keyboard Stop route in Pi self-revokes the session. Minor: non-first-frame `editor-start` handoff, four bool config keys that invert on a quoted "false", leftover per-keystroke telemetry to the live daemon, an over-asserting loss notice, and one undocumented config key. The daemon's native v1 protocol, recovery caps, lease/ACK timing, frame bounds, UUID/UTF-8 validation and the splice-padding/truncation parity across three languages held up under adversarial input.
heading:h2.2:
## Major Issues (Should Fix)

Issues that significantly impact user experience or functionality.

### Issue 1: `voicectl session` (and `session --copy`) fails with a killed connection whenever the recovered session exceeds \~32 KiB

**Severity**: Major
**ID**: BUG-001
**Location**: voice\_typing/daemon.py:5078

**Description**:
PRD §4.2sexies R.6 and README 'Session recovery' promise that daemon memory keeps 'at most two sessions × 1 MiB UTF-8' and that `voicectl session` prints / `--copy` copies that text. `VoiceTypingDaemon.session_reply()` (daemon.py:4475) does return the full snapshot (store cap `_MAX_SESSION_BYTES = 1 << 20`, session\_recovery.py:63), but `ControlServer._handle` encodes every reply except `editor-recover` with `encode_line()` — the 32 KiB NATIVE live-frame cap (editor\_protocol.py:157-162). For a session over that size `encode_line` raises `FrameError('frame-too-large')`, which is not an `OSError` and is not caught: the per-connection thread dies with an unhandled traceback and the client receives EOF with zero reply bytes. The CLI prints 'daemon closed the connection without replying' and exits 1 (ctl.py:487). The retained text is unreachable through every route (no print, no copy), so a long dictation session (roughly 5,500+ words in one arm→disarm session) silently loses its recovery path. The daemon itself keeps serving other connections.

**Steps to Reproduce**:

1. Build the production daemon + ControlServer on a private socket (pattern of tests/test\_native\_socket.py::\_build\_env with the repo fakes). 2) `d._session_recovery.open_session(); d._session_recovery.note_final(' '.join(f'word{i}' for i in range(12000))); d._session_recovery.close_session()` (\~90 KB, under the 1 MiB cap). 3) Connect and send `{"cmd":"session"}\n` → 0 bytes back; stderr shows `File "voice_typing/daemon.py", line 5078, in _handle / wfile.write(encode_line(response)) … editor_protocol.FrameError: frame-too-large`. Control: 3000 words (\~26 KB) returns a 26,053-byte reply. CLI: `XDG_RUNTIME_DIR=<dir> voicectl session` → 'voicectl: daemon closed the connection without replying', exit 1 (same for `session --copy`; clipboard untouched).

### Issue 2: Both editor adapters drop the in-flight utterance on Stop instead of finishing it (PRD: 'Stop (finish the current utterance)', 'stop drains, retaining the editor as sink')

**Severity**: Major
**ID**: BUG-002
**Location**: integrations/pi/native-client.ts:419

**Description**:
PRD §4.8.1 defines Stop as 'finish the current utterance'; the wire table says '`stop` drains, retaining the editor as sink'; the bullets say 'Stop (including idle auto-stop) accepts at most the already-in-flight final and allows queued offers to settle only while the original target remains valid'; T10c requires 'Prove Stop applies an eligible in-flight final while Cancel does not'. Only Cancel/Lost are specified to 'immediately disable local delivery'. The daemon side complies (on Stop it emits `finishing`, then offers the drained utterance as a `final`). But the Pi client (`_sendStopCmd` calls `_disableDelivery()` for stop exactly as for cancel/lost; the `final` handler then returns on `_deliveryDisabled`, native-client.ts:419-421 and :361) and the Neovim client (client.lua:394-407 `_disable_delivery()`, :336-337 drops the offer) never deliver or ACK that offer. User-visible result on BOTH adapters for an ordinary Stop pressed mid-sentence: the last utterance is NOT inserted (recover-only), the indicator sits in 'Finishing' for the full 5 s ACK deadline, and the session ends `ended{reason:'timeout', recoverable:true}` — so the editor shows a recovery warning ('dictation ended (timeout) — recover the text with voicectl recover <id>') on every normal Stop-with-pending-utterance. The Pi suite pins the drop as intended (test/client.test.ts:222-223 'finals during a stop-drain are dropped'); the Neovim README (line 72) still documents 'client:stop() | graceful drain (editor stays the sink)'. There is no Stop route in either adapter that applies the in-flight final.

**Steps to Reproduce**:
(a) End-to-end: production daemon on a private ControlServer with real timers (tests/test\_native\_socket.py::\_build\_env, fake recorder host, tripwire backend) + the REAL Pi `NativeSessionClient` over node:net: reach `listening`, put utterance 7 in flight (`_in_flight`), call `client.stop()`, then deliver the drain final (`host.relay_event = _ev(7); d.on_final('and this is the last sentence'); _text_returned(d)`). Daemon logs 'native final: queued pending=1' and writes the `final` frame; client `onOffer` count stays 0. (b) Raw client acting like the adapters (send `stop`, never ACK, keep pinging): frames received = `finishing` → `final seq=1` → 5.0 s idle → `ended reason=timeout recoverable=true` (session wall 5.3 s). (c) Neovim: drive the real `voice_typing.client` with the tests/client\_fake\_test.lua fakes: listening → `final seq 1` (acked) → `client:stop()` → `finishing` → `final seq 2 'and this is the last sentence'` → on\_offer fired 1 time only (seq 2 never surfaced).

### Issue 3: Streaming dictation strips the sentence-final period (guard uses the typed tail as casing context) — run-on unpunctuated output and lowercase sentence starts on the PRD's own test audio

**Severity**: Major
**ID**: BUG-003
**Location**: voice\_typing/streaming.py:874

**Description**:
PRD §4.2quater 'Deterministic guards' keys BOTH guards on `committed` ('Casing: if `committed` does not end a sentence (no terminal . ! ?), lowercase the fragment's first word'; 'Period: if the casing guard fired … strip one trailing `.`') and scopes the no-period rule to mid-paragraph fragments (acceptance #11, T8c); `committed` is empty at session start, so per the PRD the first sentence keeps its period. In `StreamingOutput.commit()` the correction suffix is passed through `textproc.apply_streaming_guards` with `_guard_context_delta()` / `_guard_context(self._tail[:keep_n])`, i.e. committed + the TYPED TAIL as the casing context (streaming.py:874-896 extend branch, revise branch above it, helpers at :930-943). The tail never ends in a terminator at that moment, so the guard always takes the mid-sentence branch and eats the final's `.`. Net effect in the default system-wide streaming mode: whenever the correction pass completes or changes the end of the utterance (the normal outcome — the final adds the period the last partial lacked, or fixes the last word), the sentence loses its period; because `committed` then has no terminator, the casing guard lowercases the NEXT utterance, cascading into an unpunctuated run-on transcript. The behavior is pinned as intended by `tests/test_streaming_commit.py:249-257` ('period eaten -> still mid-sentence'), so the unit suites are green while real output is corrupted; T1/T8 assertions are token-overlap based (case/punctuation-insensitive) and never notice.

**Steps to Reproduce**:
Engine level (deterministic): `so = StreamingOutput(field, fb, True)`; `so.on_partial('Hello there'); so.commit('Hello there.')` → screen `Hello there` (the final's `.` delta is typed as nothing). `on_partial('Hello there'); commit('Hello there friend.')` → `Hello there friend ` (period gone). Two/three such sentences → `Hello there second one`, `One two three four five six`. Real GPU with the repo's own T8 harness (tests/test\_streaming.py `stream_recorder` + `_run_streamed`, real small.en): utt\_simple.wav raw final 'The quick brown fox jumps over the lazy dog.' → SCREEN 'The quick brown fox jumps over the lazy dog ' (trace: `bs 8` then `type 'lazy dog '`, period stripped from the retype suffix); utt\_multi.wav raw finals \['The weather looks good today.', 'I need to buy some groceries', 'let us meet at the cafe'] → SCREEN 'the weather looks good today i need to buy some groceries let us meet at the cafe '. Property test (400 random utterance/wobble scenarios, debounce 0 vs 10 s): 734 final-screen mismatches, all of this class (zero over-rewinds).

### Issue 4: Neovim adapter is not usable as shipped: no Start/Stop/Cancel wiring (no actions module, no `:VoiceTyping` command, splice never invoked) despite README claims

**Severity**: Major
**ID**: BUG-004
**Location**: integrations/neovim/lua/voice\_typing/

**Description**:
PRD §4.8.1 D requires the Neovim plugin to 'Expose Lua Start/Stop/Cancel functions and opt-in insert-mode <Plug> actions'; acceptance #14 requires 'Both independently installable adapters use the same resident daemon, with one native undoable edit per final'. At HEAD the Lua tree is a set of unwired libraries: `target.lua`/`guard.lua`/`splice.lua`/`client.lua` exist, but no module builds a guard + client pipeline, no production code consumes `on_offer` or calls `splice.apply()` (nothing outside tests requires `voice_typing.splice`), `toggle.lua` dispatches over a duck-typed `actions = {start, stop, state}` table that nothing provides, and there is no `setup()`, no user command, and `register_plug`/`register` are never called outside tests. integrations/neovim/README.md concedes 'Until S4 lands, the modules stand alone', yet the top-level README.md:118-120 advertises 'a Neovim Lua client (`:VoiceTyping` surface) … with splice/undo verified'. A Neovim user following the docs cannot start dictation at all, and no dictated text can ever reach a buffer. (Backlog item P1.M2.T2.S4 is still Planned — the README must not claim the surface until it lands.)

**Steps to Reproduce**:
`grep -rn 'apply(\|setup\|user_command\|VoiceTyping' integrations/neovim/lua` → `splice.lua` defines `M.apply` but no module calls it; no `setup`/`nvim_create_user_command`; the only `VoiceTyping` symbol is `<Plug>VoiceTypingToggle`, defined by `toggle.register_plug`, which is never invoked outside tests. `grep -rn 'require("voice_typing\.' integrations/neovim/lua` shows splice/target/guard/toggle/statusline are leaves with no consumer. README.md:118 promises a `:VoiceTyping` surface that does not exist.

### Issue 5: Pi: every keyboard route to Stop (`/voice-stop` command and any registered shortcut) self-revokes the session before the Stop handler runs — only the mouse border control stops

**Severity**: Major
**ID**: BUG-005
**Location**: integrations/pi/src/guard.ts:173

**Description**:
`VoiceEditor.handleInput` fires `onKeyObserved(data)` BEFORE `super.handleInput(data)` (editor.ts:179-184), and Pi dispatches extension shortcuts/commands from inside `super.handleInput` (CustomEditor.handleInput checks `onExtensionShortcut` first; slash commands run from onSubmit). `TargetGuard.observeInput` (guard.ts:173-176) revokes on ANY key that is not the external-editor chord — reason `user_input` → `client.lost()`. So the first keystroke of `/voice-stop`, or the Stop shortcut chord itself, turns the session into `lost` (daemon: delivery revoked, in-flight utterance drained to recovery only, never inserted; UI: 'dictation ended (target\_lost) — recover the text with voicectl recover <id>') before `runVoiceAction('stop')` runs, which then no-ops on the already-finishing client. The adapter README lists `voice-start`/`voice-stop`/`voice-cancel` 'via pi.registerCommand AND the editor-local border control' and `mappings.ts` offers opt-in shortcuts; the command is described as 'stop dictation (drain + end the native session)' (session.ts:320). Neither keyboard route can ever drain-and-apply; only clicking `[stop]` on the border row does. PRD §4.8.1 D ('expose an editor-native action … Start/Stop/Cancel actions and optional registerShortcut mappings') and §C (Stop drains, retaining the editor as sink) are not met for the documented keyboard routes.

**Steps to Reproduce**:
Using the repo's fakes: `new TargetGuard({mount, editor: FakeEditor, client: mockClient})`, `guard.pin()` → live. Simulate the user typing the documented command: `editor.onKeyObserved('/')` → `guard.live === false`, `guard.revocationReason === 'user_input'`, mock client received `lost` and is in state `finishing`. Then `runVoiceAction('stop')` → `_sendStopCmd('stop')` returns immediately (`this._state === 'finishing'`) and tells the user 'voice-typing: stopping…'. Same for a registered Stop shortcut: the chord is observed by the wrapper before `super.handleInput` dispatches it.
heading:h3.2:
### Issue 3: Streaming dictation strips the sentence-final period (guard uses the typed tail as casing context) — run-on unpunctuated output and lowercase sentence starts on the PRD's own test audio

**Severity**: Major
**ID**: BUG-003
**Location**: voice\_typing/streaming.py:874

**Description**:
PRD §4.2quater 'Deterministic guards' keys BOTH guards on `committed` ('Casing: if `committed` does not end a sentence (no terminal . ! ?), lowercase the fragment's first word'; 'Period: if the casing guard fired … strip one trailing `.`') and scopes the no-period rule to mid-paragraph fragments (acceptance #11, T8c); `committed` is empty at session start, so per the PRD the first sentence keeps its period. In `StreamingOutput.commit()` the correction suffix is passed through `textproc.apply_streaming_guards` with `_guard_context_delta()` / `_guard_context(self._tail[:keep_n])`, i.e. committed + the TYPED TAIL as the casing context (streaming.py:874-896 extend branch, revise branch above it, helpers at :930-943). The tail never ends in a terminator at that moment, so the guard always takes the mid-sentence branch and eats the final's `.`. Net effect in the default system-wide streaming mode: whenever the correction pass completes or changes the end of the utterance (the normal outcome — the final adds the period the last partial lacked, or fixes the last word), the sentence loses its period; because `committed` then has no terminator, the casing guard lowercases the NEXT utterance, cascading into an unpunctuated run-on transcript. The behavior is pinned as intended by `tests/test_streaming_commit.py:249-257` ('period eaten -> still mid-sentence'), so the unit suites are green while real output is corrupted; T1/T8 assertions are token-overlap based (case/punctuation-insensitive) and never notice.

**Steps to Reproduce**:
Engine level (deterministic): `so = StreamingOutput(field, fb, True)`; `so.on_partial('Hello there'); so.commit('Hello there.')` → screen `Hello there` (the final's `.` delta is typed as nothing). `on_partial('Hello there'); commit('Hello there friend.')` → `Hello there friend ` (period gone). Two/three such sentences → `Hello there second one`, `One two three four five six`. Real GPU with the repo's own T8 harness (tests/test\_streaming.py `stream_recorder` + `_run_streamed`, real small.en): utt\_simple.wav raw final 'The quick brown fox jumps over the lazy dog.' → SCREEN 'The quick brown fox jumps over the lazy dog ' (trace: `bs 8` then `type 'lazy dog '`, period stripped from the retype suffix); utt\_multi.wav raw finals \['The weather looks good today.', 'I need to buy some groceries', 'let us meet at the cafe'] → SCREEN 'the weather looks good today i need to buy some groceries let us meet at the cafe '. Property test (400 random utterance/wobble scenarios, debounce 0 vs 10 s): 734 final-screen mismatches, all of this class (zero over-rewinds).
heading:h2.4:
## Testing Summary

* Total bugs found: 10
* Critical: 0
* Major: 5
* Minor: 5
heading:h2.5:
## Recommendations

* BUG-003 first: it corrupts the product's primary output. Give the commit's correction suffix the PRD casing context (`committed`, not committed+tail) — at minimum never strip a trailing '.' that the authoritative final itself produced — then flip tests/test\_streaming\_commit.py:249-257 to expect 'Done. ' and add a real-GPU assertion on utt\_multi.wav that the screen keeps three sentence terminators.
* BUG-002/005: make Stop keep local delivery enabled for the single in-flight offer (only Cancel/Lost disable it) in native-client.ts and client.lua, and exempt the registered Stop/Cancel shortcuts and slash-command keystrokes from `observeInput` (or dispatch Stop before the wrapper observes the key) so the documented keyboard routes drain-and-apply; update the Neovim README line 72 to match whichever behavior ships.
* BUG-001: route the `session` reply through the same bounded path as `editor-recover` (own byte bound ≥ the 1 MiB store cap with escaping, `send_line_capped`), or clip the text to the 32 KiB frame and report truncation; add a wire test with a >32 KiB session.
* BUG-004: land P1.M2.T2.S4 (actions/setup + `on_offer` → `splice.apply` → `ack`) or mark the Neovim section of README.md as not yet usable.
* BUG-007: validate the four bool keys with the same `isinstance(.., bool)` check as their siblings and range-check the numeric keys.
* Add a differential/property test for `StreamingOutput` (random partial wobble + finals, asserting screen == guard-adjusted transcript) and an end-to-end test that drives the real daemon against the real Pi client for Stop/Cancel/Lost; neither exists today, which is how (2), (3) and (5) stayed green.
</selected_prd_content>
<prd_index>
h1.0 Bug Fix Requirements
 h2.0 Overview
 h2.1 Critical Issues (Must Fix)
 h2.2 Major Issues (Should Fix)
  h3.0 Issue 1: voicectl session (and session --copy) fails with a killed connection whenever the recovered session exceeds ~32 KiB
  h3.1 Issue 2: Both editor adapters drop the in-flight utterance on Stop instead of finishing it (PRD: 'Stop (finish the current utterance)', 'stop drains, retaining the editor as sink')
  h3.2 Issue 3: Streaming dictation strips the sentence-final period (guard uses the typed tail as casing context) — run-on unpunctuated output and lowercase sentence starts on the PRD's own test audio
  h3.3 Issue 4: Neovim adapter is not usable as shipped: no Start/Stop/Cancel wiring (no actions module, no :VoiceTyping command, splice never invoked) despite README claims
  h3.4 Issue 5: Pi: every keyboard route to Stop (/voice-stop command and any registered shortcut) self-revokes the session before the Stop handler runs — only the mouse border control stops
 h2.3 Minor Issues (Nice to Fix)
  h3.5 Issue 1: editor-start on a non-first frame silently converts a generic lockstep connection into a native owner session
  h3.6 Issue 2: Four boolean config keys accept a quoted string and then behave as the opposite of what was written (graceful_stop = "false" enables the drain)
  h3.7 Issue 3: Pi extension connects to the live daemon's control socket on every session start and sends a telemetry frame per keystroke (S1 smoke leftover in the production entry path)
  h3.8 Issue 4: Pi loss notice asserts facts the adapter cannot know ('nothing was typed', 'your last words are safe on the daemon')
  h3.9 Issue 5: output.stream_chunks is missing from the README configuration table
 h2.4 Testing Summary
 h2.5 Recommendations
---
para:35 list:3
</prd_index>
<issue_feedback>

</issue_feedback>
<plan_status>Task Status Summary
==================================================

P1: Dictation correctness and editor recovery bugfix release - Planned
  P1.M1: Restore streaming transcript correctness - Researching
    P1.M1.T1: Correct authoritative streaming commits - Researching
      P1.M1.T1.S1: Reconcile the displayed tail against the guarded whole final (BUG-003) - Researching (2 points)
  P1.M2: Harden control routing, session recovery, and configuration - Planned
    P1.M2.T1: Separate control connection classification from bounded recovery replies - Planned
      P1.M2.T1.S1: Lock the native owner route to the first physical frame (BUG-006) - Planned (1 points)
      P1.M2.T1.S2: Send the full legacy session snapshot under a bounded write (BUG-001) - Planned (2 points)
      P1.M2.T1.S3: Read bounded session replies for print and clipboard (BUG-001) - Planned (1 points)
    P1.M2.T2: Reject invalid dictation configuration values - Planned
      P1.M2.T2.S1: Require actual booleans for the four unchecked flags (BUG-007) - Planned (1 points)
      P1.M2.T2.S2: Validate the reported percent and duration ranges (BUG-007) - Planned (1 points)
  P1.M3: Make native editor dictation usable and safe to stop - Planned
    P1.M3.T1: Honor graceful Stop in both native editor clients - Planned
      P1.M3.T1.S1: Retain verified Pi offer delivery through Stop (BUG-002) - Planned (2 points)
      P1.M3.T1.S2: Retain verified Lua offer delivery through Stop (BUG-002) - Planned (2 points)
    P1.M3.T2: Ship the Neovim native action and setup surface - Planned
      P1.M3.T2.S1: Compose Neovim actions with target pinning, verified splice and teardown (BUG-004) - Planned (2 points)
      P1.M3.T2.S2: Expose Neovim setup, Lua actions, command and opt-in plugs (BUG-004) - Planned (2 points)
    P1.M3.T3: Correct Pi input routing, socket lifecycle, and recovery notices - Planned
      P1.M3.T3.S1: Remove Pi production smoke telemetry and idle socket traffic (BUG-008) - Planned (2 points)
      P1.M3.T3.S2: Dispatch only confirmed Pi Stop/Cancel shortcuts ahead of ordinary-input loss (BUG-005) - Planned (2 points)
      P1.M3.T3.S3: Route typed Pi Stop/Cancel commands without editing the pinned draft (BUG-005) - Planned (2 points)
      P1.M3.T3.S4: Make Pi loss recovery hints conditional and truthful (BUG-009) - Planned (0.5 points)
    P1.M3.T4: Sync changeset-level documentation - Planned
      P1.M3.T4.S1: Sync README.md and document output.stream_chunks (BUG-010) - Planned (1 points)</plan_status>

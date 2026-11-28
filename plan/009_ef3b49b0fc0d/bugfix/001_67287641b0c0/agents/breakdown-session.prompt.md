# PROJECT INITIATION

**INPUT DOCUMENTATION (PRD):**
# Bug Fix Requirements

## Overview
Creative end-to-end hunt on HEAD d07e519 (post-fix), hermetic only (private control sockets + the repo's fake recorder host/tripwire backends; real Pi TS client over node:net; real Neovim client over fakes; two real-GPU T8 harness runs on the PRD's own WAV assets; property tests of the streaming state machine; exhaustive cross-language differentials for Unicode whitespace (29 cps, identical in Python/TS/Lua) and seed truncation (14 boundary cases, identical); config-loader fuzzing; CLI probes against a fake daemon). The standard validation's areas (unit suites, README pins, smoke legs) were deliberately not re-run. Found 10 issues the standard pass missed: (1) `voicectl session` dies with an unhandled FrameError for any session over ~32 KiB, stranding text the PRD caps at 1 MiB; (2) BOTH editor adapters drop the in-flight utterance on Stop (5 s Finishing hang + `ended(timeout, recoverable)` warning) — the PRD's 'Stop (finish the current utterance)' is unimplemented on the client side; (3) the default system-wide streaming mode strips sentence-final periods and cascades into lowercase run-on transcripts, confirmed with the real model on utt_simple.wav/utt_multi.wav, and pinned as 'intended' by a unit test; (4) the Neovim adapter has no Start/Stop/Cancel wiring at all while the README advertises a `:VoiceTyping` surface; (5) every keyboard Stop route in Pi self-revokes the session. Minor: non-first-frame `editor-start` handoff, four bool config keys that invert on a quoted "false", leftover per-keystroke telemetry to the live daemon, an over-asserting loss notice, and one undocumented config key. The daemon's native v1 protocol, recovery caps, lease/ACK timing, frame bounds, UUID/UTF-8 validation and the splice-padding/truncation parity across three languages held up under adversarial input.


## Critical Issues (Must Fix)
Issues that prevent core functionality from working.

None.


## Major Issues (Should Fix)
Issues that significantly impact user experience or functionality.

### Issue 1: `voicectl session` (and `session --copy`) fails with a killed connection whenever the recovered session exceeds ~32 KiB
**Severity**: Major
**ID**: BUG-001
**Location**: voice_typing/daemon.py:5078

**Description**:
PRD §4.2sexies R.6 and README 'Session recovery' promise that daemon memory keeps 'at most two sessions × 1 MiB UTF-8' and that `voicectl session` prints / `--copy` copies that text. `VoiceTypingDaemon.session_reply()` (daemon.py:4475) does return the full snapshot (store cap `_MAX_SESSION_BYTES = 1 << 20`, session_recovery.py:63), but `ControlServer._handle` encodes every reply except `editor-recover` with `encode_line()` — the 32 KiB NATIVE live-frame cap (editor_protocol.py:157-162). For a session over that size `encode_line` raises `FrameError('frame-too-large')`, which is not an `OSError` and is not caught: the per-connection thread dies with an unhandled traceback and the client receives EOF with zero reply bytes. The CLI prints 'daemon closed the connection without replying' and exits 1 (ctl.py:487). The retained text is unreachable through every route (no print, no copy), so a long dictation session (roughly 5,500+ words in one arm→disarm session) silently loses its recovery path. The daemon itself keeps serving other connections.

**Steps to Reproduce**:
1) Build the production daemon + ControlServer on a private socket (pattern of tests/test_native_socket.py::_build_env with the repo fakes). 2) `d._session_recovery.open_session(); d._session_recovery.note_final(' '.join(f'word{i}' for i in range(12000))); d._session_recovery.close_session()` (~90 KB, under the 1 MiB cap). 3) Connect and send `{"cmd":"session"}\n` → 0 bytes back; stderr shows `File "voice_typing/daemon.py", line 5078, in _handle / wfile.write(encode_line(response)) … editor_protocol.FrameError: frame-too-large`. Control: 3000 words (~26 KB) returns a 26,053-byte reply. CLI: `XDG_RUNTIME_DIR=<dir> voicectl session` → 'voicectl: daemon closed the connection without replying', exit 1 (same for `session --copy`; clipboard untouched).

### Issue 2: Both editor adapters drop the in-flight utterance on Stop instead of finishing it (PRD: 'Stop (finish the current utterance)', 'stop drains, retaining the editor as sink')
**Severity**: Major
**ID**: BUG-002
**Location**: integrations/pi/native-client.ts:419

**Description**:
PRD §4.8.1 defines Stop as 'finish the current utterance'; the wire table says '`stop` drains, retaining the editor as sink'; the bullets say 'Stop (including idle auto-stop) accepts at most the already-in-flight final and allows queued offers to settle only while the original target remains valid'; T10c requires 'Prove Stop applies an eligible in-flight final while Cancel does not'. Only Cancel/Lost are specified to 'immediately disable local delivery'. The daemon side complies (on Stop it emits `finishing`, then offers the drained utterance as a `final`). But the Pi client (`_sendStopCmd` calls `_disableDelivery()` for stop exactly as for cancel/lost; the `final` handler then returns on `_deliveryDisabled`, native-client.ts:419-421 and :361) and the Neovim client (client.lua:394-407 `_disable_delivery()`, :336-337 drops the offer) never deliver or ACK that offer. User-visible result on BOTH adapters for an ordinary Stop pressed mid-sentence: the last utterance is NOT inserted (recover-only), the indicator sits in 'Finishing' for the full 5 s ACK deadline, and the session ends `ended{reason:'timeout', recoverable:true}` — so the editor shows a recovery warning ('dictation ended (timeout) — recover the text with voicectl recover <id>') on every normal Stop-with-pending-utterance. The Pi suite pins the drop as intended (test/client.test.ts:222-223 'finals during a stop-drain are dropped'); the Neovim README (line 72) still documents 'client:stop() | graceful drain (editor stays the sink)'. There is no Stop route in either adapter that applies the in-flight final.

**Steps to Reproduce**:
(a) End-to-end: production daemon on a private ControlServer with real timers (tests/test_native_socket.py::_build_env, fake recorder host, tripwire backend) + the REAL Pi `NativeSessionClient` over node:net: reach `listening`, put utterance 7 in flight (`_in_flight`), call `client.stop()`, then deliver the drain final (`host.relay_event = _ev(7); d.on_final('and this is the last sentence'); _text_returned(d)`). Daemon logs 'native final: queued pending=1' and writes the `final` frame; client `onOffer` count stays 0. (b) Raw client acting like the adapters (send `stop`, never ACK, keep pinging): frames received = `finishing` → `final seq=1` → 5.0 s idle → `ended reason=timeout recoverable=true` (session wall 5.3 s). (c) Neovim: drive the real `voice_typing.client` with the tests/client_fake_test.lua fakes: listening → `final seq 1` (acked) → `client:stop()` → `finishing` → `final seq 2 'and this is the last sentence'` → on_offer fired 1 time only (seq 2 never surfaced).

### Issue 3: Streaming dictation strips the sentence-final period (guard uses the typed tail as casing context) — run-on unpunctuated output and lowercase sentence starts on the PRD's own test audio
**Severity**: Major
**ID**: BUG-003
**Location**: voice_typing/streaming.py:874

**Description**:
PRD §4.2quater 'Deterministic guards' keys BOTH guards on `committed` ('Casing: if `committed` does not end a sentence (no terminal . ! ?), lowercase the fragment's first word'; 'Period: if the casing guard fired … strip one trailing `.`') and scopes the no-period rule to mid-paragraph fragments (acceptance #11, T8c); `committed` is empty at session start, so per the PRD the first sentence keeps its period. In `StreamingOutput.commit()` the correction suffix is passed through `textproc.apply_streaming_guards` with `_guard_context_delta()` / `_guard_context(self._tail[:keep_n])`, i.e. committed + the TYPED TAIL as the casing context (streaming.py:874-896 extend branch, revise branch above it, helpers at :930-943). The tail never ends in a terminator at that moment, so the guard always takes the mid-sentence branch and eats the final's `.`. Net effect in the default system-wide streaming mode: whenever the correction pass completes or changes the end of the utterance (the normal outcome — the final adds the period the last partial lacked, or fixes the last word), the sentence loses its period; because `committed` then has no terminator, the casing guard lowercases the NEXT utterance, cascading into an unpunctuated run-on transcript. The behavior is pinned as intended by `tests/test_streaming_commit.py:249-257` ('period eaten -> still mid-sentence'), so the unit suites are green while real output is corrupted; T1/T8 assertions are token-overlap based (case/punctuation-insensitive) and never notice.

**Steps to Reproduce**:
Engine level (deterministic): `so = StreamingOutput(field, fb, True)`; `so.on_partial('Hello there'); so.commit('Hello there.')` → screen `Hello there` (the final's `.` delta is typed as nothing). `on_partial('Hello there'); commit('Hello there friend.')` → `Hello there friend ` (period gone). Two/three such sentences → `Hello there second one`, `One two three four five six`. Real GPU with the repo's own T8 harness (tests/test_streaming.py `stream_recorder` + `_run_streamed`, real small.en): utt_simple.wav raw final 'The quick brown fox jumps over the lazy dog.' → SCREEN 'The quick brown fox jumps over the lazy dog ' (trace: `bs 8` then `type 'lazy dog '`, period stripped from the retype suffix); utt_multi.wav raw finals ['The weather looks good today.', 'I need to buy some groceries', 'let us meet at the cafe'] → SCREEN 'the weather looks good today i need to buy some groceries let us meet at the cafe '. Property test (400 random utterance/wobble scenarios, debounce 0 vs 10 s): 734 final-screen mismatches, all of this class (zero over-rewinds).

### Issue 4: Neovim adapter is not usable as shipped: no Start/Stop/Cancel wiring (no actions module, no `:VoiceTyping` command, splice never invoked) despite README claims
**Severity**: Major
**ID**: BUG-004
**Location**: integrations/neovim/lua/voice_typing/

**Description**:
PRD §4.8.1 D requires the Neovim plugin to 'Expose Lua Start/Stop/Cancel functions and opt-in insert-mode <Plug> actions'; acceptance #14 requires 'Both independently installable adapters use the same resident daemon, with one native undoable edit per final'. At HEAD the Lua tree is a set of unwired libraries: `target.lua`/`guard.lua`/`splice.lua`/`client.lua` exist, but no module builds a guard + client pipeline, no production code consumes `on_offer` or calls `splice.apply()` (nothing outside tests requires `voice_typing.splice`), `toggle.lua` dispatches over a duck-typed `actions = {start, stop, state}` table that nothing provides, and there is no `setup()`, no user command, and `register_plug`/`register` are never called outside tests. integrations/neovim/README.md concedes 'Until S4 lands, the modules stand alone', yet the top-level README.md:118-120 advertises 'a Neovim Lua client (`:VoiceTyping` surface) … with splice/undo verified'. A Neovim user following the docs cannot start dictation at all, and no dictated text can ever reach a buffer. (Backlog item P1.M2.T2.S4 is still Planned — the README must not claim the surface until it lands.)

**Steps to Reproduce**:
`grep -rn 'apply(\|setup\|user_command\|VoiceTyping' integrations/neovim/lua` → `splice.lua` defines `M.apply` but no module calls it; no `setup`/`nvim_create_user_command`; the only `VoiceTyping` symbol is `<Plug>VoiceTypingToggle`, defined by `toggle.register_plug`, which is never invoked outside tests. `grep -rn 'require("voice_typing\.' integrations/neovim/lua` shows splice/target/guard/toggle/statusline are leaves with no consumer. README.md:118 promises a `:VoiceTyping` surface that does not exist.

### Issue 5: Pi: every keyboard route to Stop (`/voice-stop` command and any registered shortcut) self-revokes the session before the Stop handler runs — only the mouse border control stops
**Severity**: Major
**ID**: BUG-005
**Location**: integrations/pi/src/guard.ts:173

**Description**:
`VoiceEditor.handleInput` fires `onKeyObserved(data)` BEFORE `super.handleInput(data)` (editor.ts:179-184), and Pi dispatches extension shortcuts/commands from inside `super.handleInput` (CustomEditor.handleInput checks `onExtensionShortcut` first; slash commands run from onSubmit). `TargetGuard.observeInput` (guard.ts:173-176) revokes on ANY key that is not the external-editor chord — reason `user_input` → `client.lost()`. So the first keystroke of `/voice-stop`, or the Stop shortcut chord itself, turns the session into `lost` (daemon: delivery revoked, in-flight utterance drained to recovery only, never inserted; UI: 'dictation ended (target_lost) — recover the text with voicectl recover <id>') before `runVoiceAction('stop')` runs, which then no-ops on the already-finishing client. The adapter README lists `voice-start`/`voice-stop`/`voice-cancel` 'via pi.registerCommand AND the editor-local border control' and `mappings.ts` offers opt-in shortcuts; the command is described as 'stop dictation (drain + end the native session)' (session.ts:320). Neither keyboard route can ever drain-and-apply; only clicking `[stop]` on the border row does. PRD §4.8.1 D ('expose an editor-native action … Start/Stop/Cancel actions and optional registerShortcut mappings') and §C (Stop drains, retaining the editor as sink) are not met for the documented keyboard routes.

**Steps to Reproduce**:
Using the repo's fakes: `new TargetGuard({mount, editor: FakeEditor, client: mockClient})`, `guard.pin()` → live. Simulate the user typing the documented command: `editor.onKeyObserved('/')` → `guard.live === false`, `guard.revocationReason === 'user_input'`, mock client received `lost` and is in state `finishing`. Then `runVoiceAction('stop')` → `_sendStopCmd('stop')` returns immediately (`this._state === 'finishing'`) and tells the user 'voice-typing: stopping…'. Same for a registered Stop shortcut: the chord is observed by the wrapper before `super.handleInput` dispatches it.


## Minor Issues (Nice to Fix)
Small improvements or polish items.

### Issue 1: `editor-start` on a non-first frame silently converts a generic lockstep connection into a native owner session
**Severity**: Minor
**ID**: BUG-006
**Location**: voice_typing/daemon.py:5048

**Description**:
`ControlServer._handle`'s docstring (daemon.py:4978-4986) and PRD §4.8.1 B ('Editor → daemon, first frame') state that only the FIRST frame routes a connection: 'ONLY a first frame whose parsed object has cmd == editor-start turns this connection into an owner session'. The peek check actually runs on every loop iteration (daemon.py:5046-5058), so a generic client that sends `{"cmd":"status"}` and later `{"cmd":"editor-start",…}` on the same connection is handed to the owner pump mid-connection (`starting` is returned and the mic is reserved). No corruption was observed, but the documented invariant is false, and any further generic frames that client sends afterwards are parsed as native requests and end the session as `delivery_failed`.

**Steps to Reproduce**:
Private ControlServer (tests/test_native_socket.py::_build_env): `send({"cmd":"status"})` → ok reply; on the SAME connection `send({"cmd":"editor-start","version":1,"id":<uuidv4>,"context":""})` → `{"event":"starting","id":…}` and `len(srv._sessions) == 1`.

### Issue 2: Four boolean config keys accept a quoted string and then behave as the opposite of what was written (`graceful_stop = "false"` enables the drain)
**Severity**: Minor
**ID**: BUG-007
**Location**: voice_typing/config.py:80

**Description**:
`[asr] graceful_stop`, `[output] append_space`, `[feedback] hypr_notify` and `[feedback] notify_on_final` are declared `bool` but never type-checked, while their sibling bool keys (`context_prompt`, `streaming`, `on_backspace`) raise '[..] expects bool, got str'. A common TOML quoting mistake therefore loads silently and, being a non-empty string, is truthy: `graceful_stop = "false"` turns the Rev 3 'Stop is IMMEDIATE' default into the opt-in drain, `hypr_notify = "false"` still pops toasts, `append_space = "false"` still types trailing spaces. PRD §4.5/config.py state that a typo'd config must surface loudly. Numeric ranges are likewise unchecked (`audio.duck_volume_pct = 500` or `-5`, `asr.post_speech_silence_duration = -0.5`, `feedback.notify_ms = -1` all load).

**Steps to Reproduce**:
`VoiceTypingConfig.from_toml_file()` on a file containing `[asr]\ngraceful_stop = "false"` → loads; `bool(cfg.asr.graceful_stop)` is True. Same for `output.append_space`, `feedback.hypr_notify`, `feedback.notify_on_final`; control: `output.streaming = "false"` → TypeError '[output] streaming expects bool'.

### Issue 3: Pi extension connects to the live daemon's control socket on every session start and sends a telemetry frame per keystroke (S1 smoke leftover in the production entry path)
**Severity**: Minor
**ID**: BUG-008
**Location**: integrations/pi/index.ts:148

**Description**:
`index.ts` still constructs `SocketPeerRuntime(xdgControlSocketPath())` at `session_start` whenever the daemon socket exists and, from `editor.onKeyObserved`/`onTextChanged`, writes `{"type":"key","length":N}` and `{"type":"change","revision":N}` for every key press and text change. The daemon's generic handler parses each frame and answers `{"ok": false, "error": "unknown command: None"}`. runtime.ts documents this transport as 'SMOKE/TEST TRANSPORT … do not build on the frame shapes used here' and the adapter README calls it 'superseded by the native client for sessions', yet it ships in the shipped extension: undeclared per-keystroke traffic to the user's dictation daemon for the whole editing session, plus a persistent second connection to the owner-only socket. No content leaves the editor (lengths/counters only) and the daemon logs nothing, which is why it went unnoticed.

**Steps to Reproduce**:
Private ControlServer: one socket connection sending `{"type":"key","length":1}\n{"type":"change","revision":7}\n` → two `unknown command: None` replies. Code: integrations/pi/index.ts:146-155 (telemetry sends), :196-204 (connect at session_start).

### Issue 4: Pi loss notice asserts facts the adapter cannot know ('nothing was typed', 'your last words are safe on the daemon')
**Severity**: Minor
**ID**: BUG-009
**Location**: integrations/pi/session.ts:118

**Description**:
`lossMessage` (session.ts:113-119) is shown for every local revoke — lease timeout, EOF, ACK timeout, protocol breach — and always says 'dictation stopped (<reason>) — nothing was typed. Your last words are safe on the daemon: run voicectl recover <id>'. Both clauses can be false: earlier offers may have been spliced and ACKed (text WAS typed), and nothing may have been retained (e.g. a loss during `starting`, where `editor-recover` returns `not_found`). PRD §4.8.1 C: 'Do not claim text was definitely unapplied when an ACK may have been lost', and its example warning is conditional ('Unconfirmed text: voicectl recover <id>').

**Steps to Reproduce**:
Drive `NativeSessionClient` through session.ts with the repo's fake server: apply + ACK seq 1, then let the lease expire (no pong for 6 s on the fake clock) → `onLoss` → user sees 'nothing was typed. Your last words are safe on the daemon…' although 'first sentence' is in the editor and `recover` has nothing outstanding.

### Issue 5: `output.stream_chunks` is missing from the README configuration table
**Severity**: Minor
**ID**: BUG-010
**Location**: README.md:340

**Description**:
config.py and config.toml carry 28 keys in lockstep; the README 'Configuration' table documents 27. `output.stream_chunks` ("char" | "word" live-stream flush granularity, config.toml:50) is documented only in config.toml, so README readers cannot discover a setting that visibly changes how partial text lands word-by-word vs letter-by-letter.

**Steps to Reproduce**:
Enumerate dataclass fields of `VoiceTypingConfig` (28 keys) and diff against the `` `section.key` `` mentions in README.md → missing: `output.stream_chunks`.

## Testing Summary
- Total bugs found: 10
- Critical: 0
- Major: 5
- Minor: 5

## Recommendations
- BUG-003 first: it corrupts the product's primary output. Give the commit's correction suffix the PRD casing context (`committed`, not committed+tail) — at minimum never strip a trailing '.' that the authoritative final itself produced — then flip tests/test_streaming_commit.py:249-257 to expect 'Done. ' and add a real-GPU assertion on utt_multi.wav that the screen keeps three sentence terminators.
- BUG-002/005: make Stop keep local delivery enabled for the single in-flight offer (only Cancel/Lost disable it) in native-client.ts and client.lua, and exempt the registered Stop/Cancel shortcuts and slash-command keystrokes from `observeInput` (or dispatch Stop before the wrapper observes the key) so the documented keyboard routes drain-and-apply; update the Neovim README line 72 to match whichever behavior ships.
- BUG-001: route the `session` reply through the same bounded path as `editor-recover` (own byte bound ≥ the 1 MiB store cap with escaping, `send_line_capped`), or clip the text to the 32 KiB frame and report truncation; add a wire test with a >32 KiB session.
- BUG-004: land P1.M2.T2.S4 (actions/setup + `on_offer` → `splice.apply` → `ack`) or mark the Neovim section of README.md as not yet usable.
- BUG-007: validate the four bool keys with the same `isinstance(.., bool)` check as their siblings and range-check the numeric keys.
- Add a differential/property test for `StreamingOutput` (random partial wobble + finals, asserting screen == guard-adjusted transcript) and an end-to-end test that drives the real daemon against the real Pi client for Stop/Cancel/Lost; neither exists today, which is how (2), (3) and (5) stayed green.


**PRD STRUCTURE INDEX:**
Use these selectors in `prd_selectors` to reference specific sections for each subtask.
Downstream PRP agents will only receive the selected sections, not the full PRD.

```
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
```

**INSTRUCTIONS:**
1.  **Analyze** the PRD above.
2.  **Spawn** subagents immediately to research the current codebase state and external documentation. validate that the PRD is feasible and identify architectural patterns to follow.
3.  **Store** your high-level research findings in the `plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/` directory. This is critical: the downstream PRP agents will rely on this documentation to generate implementation plans.
4.  **Decompose** the project into the JSON Backlog format defined in the System Prompt. Ensure your breakdown is grounded in the reality of the research you just performed.
5.  **Populate `prd_selectors`** for each subtask using selectors from the PRD STRUCTURE INDEX. Reference ALL relevant sections.
6.  **CRITICAL: Write the JSON to `./plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/tasks.json` (current working directory) using your file writing tools.** Do NOT output the JSON to the conversation. Do NOT search for or modify any existing tasks.json files in other directories. Create a NEW file at `./plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/tasks.json`. The file MUST exist when you are done.

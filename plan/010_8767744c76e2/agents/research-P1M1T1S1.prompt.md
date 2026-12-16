Create a PRP for Subtask P1.M1.T1.S1 of the PRD. Store it at plan/010_8767744c76e2/P1M1T1S1/PRP.md.

SCOPE: Write ONLY this item's PRP (P1.M1.T1.S1). You were asked for ONE PRP. Writing PRPs for other items in this session is allowed ONLY after you clear the MULTI-PRP BATCHING POLICY in the prompt (full task tree + full PRD + thorough per-item research for EVERY PRP you write). When in doubt, write one.
<item_title>Hermetic whole-directory sweep at HEAD</item_title>
<item_description>CONTRACT DEFINITION:
1. RESEARCH NOTE: The last validation report (plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/validation_report.md, validated at a4e330b) listed 4 issues; commit 62ac79a then changed voice_typing/streaming.py, voice_typing/vocabulary.py, voice_typing/focus.py, voice_typing/daemon.py and 10+ test files WITHOUT a re-run (plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/checks/final-gate-post-fix.md: 'Ran now: nothing'). Breakdown research re-ran the 9 vocabulary suites at HEAD 62ac79a: 185 passed in 2.98 s. An earlier whole-directory run recorded 1930 passed, 2 skipped in 126 s.
2. INPUT: HEAD of main (62ac79a or later). AGENTS.md two-timeout rule applies to EVERY command (inner GNU timeout + bash tool timeout >= 1600): `timeout 1500 .venv/bin/python -m pytest tests -q -p no:cacheprovider -rs --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py`. The two REAL-MODEL suites stay excluded; never run the daemon in the foreground, never an untimed voicectl, never the E2E shell scripts.
3. LOGIC: Run the sweep once; record passed/skipped/failed counts and duration in plan/010_8767744c76e2/architecture/regression_baseline.md. Triage every FAILED by the repo's set-diff rule (AGENTS.md: tests/test_daemon.py expects a CLEAN run; any FAILED name is a NEW failure). Fix ONLY new failures traceable to the round-004 changes (streaming pending-candidate hold / pure-correction exemption in streaming.py; compile_rules retire_terms and _merge_profile_entries in vocabulary.py; editor counting in focus.py). A pre-existing failure is recorded with evidence, not silently patched. No blanket skips, no behavior changes to fake parity.
4. OUTPUT: A green hermetic sweep (or a documented list of pre-existing failures with evidence) plus regression_baseline.md — the known-good floor every later subtask in this phase relies on.
5. DOCS: none — no user-facing/config/API surface change; the baseline record lives under plan/010_8767744c76e2/architecture/.</item_description>
<prd_selectors>["h2.5","h3.15","h3.4","h2.6"]</prd_selectors>
<selected_prd_content>
heading:h2.5:
## 6. Test plan — ALL must pass before declaring success

Build test assets with `tests/make_test_audio.sh` using espeak-ng (150 wpm, voice `en-us`), 16 kHz mono via sox/ffmpeg resample:

* `utt_simple.wav`: "The quick brown fox jumps over the lazy dog."
* `utt_pause.wav`: "I want to test whether this system" + **3.0 s of pure silence** + "keeps listening after a pause." (concatenate with sox; the silence must be inside one file)
* `utt_multi.wav`: three sentences separated by 1.5 s silences.
* `utt_punct.wav`: "Hello, world! Does punctuation, like commas, question marks? It should."

Note: espeak-ng is robotic; Whisper handles it but expect imperfect words. Assertions therefore use fuzzy matching: ≥80% token overlap (case/punct-insensitive) for espeak audio. Do not chase 100% on synthetic voices.

**T1 — Offline pipeline test (`test_feed_audio.py`), no mic, no typing:** construct recorder with `use_microphone=False`, feed WAV chunks via `recorder.feed_audio()` in real-time pacing, collect partial-callback events and finals.
Assert: (a) partials start arriving < 1.5 s after speech onset and update at least every 500 ms while speaking; (b) `utt_pause.wav` yields the words *after* the 3 s pause (the exact whisperx failure) — both halves present across the finalized texts; (c) finals for `utt_multi.wav` = 3 non-empty utterances; (d) fuzzy accuracy ≥80% per utterance; (e) latency: final callback ≤ 1.5 s after last speech sample fed.

**T2 — textproc unit tests:** blocklist filtering, whitespace, min-length, punctuation preserved.

**T3 — Full E2E with virtual mic (`e2e_virtual_mic.sh`):**

1. `pactl load-module module-null-sink sink_name=vt_test media.class=Audio/Sink` → play into it with `pw-cat --playback --target vt_test`, and point the daemon at the monitor: run daemon with config override `input device = monitor of vt_test` (RealtimeSTT `input_device_index` — resolve the PyAudio index of `vt_test.monitor`; a helper that lists PyAudio devices and greps is required). Alternatively `pactl set-default-source vt_test.monitor` for the test and restore the original default after (record it first!).
2. Start daemon with `backend="null"` (types nothing, spawns no subprocess — an automated run can never keystroke into the developer's focused window); finals are verified through the state file instead.
3. `voicectl start`; play `utt_pause.wav` then `utt_multi.wav`; wait; `voicectl stop`.
4. Poll `state.json` (`last_final`) and fuzzy-match ALL segments incl. post-pause half; assert state.json showed partials (poll it during playback and record snapshots); assert the in-flight utterance's final IS recorded after `voicectl stop` (the graceful drain lets the final model finish — §4.2 #2), then assert no FURTHER final appears while playing one more WAV after the drain completes (toggle-off gates output once disarmed).
5. Cleanup: unload module, restore default source. Use `trap` — the test MUST NOT leave the user's default source switched.

**T4 — Idle stability:** with daemon listening and silence (no playback) for 120 s, assert: no new final in `state.json` (hallucination guard works — this catches Whisper's silence-hallucination), no crash, CPU of daemon process < 25% of one core on average (`pidstat` or /proc sampling).

**T5 — Real-hardware smoke (cannot be automated — leave to user):** README's "First run" section tells the user exactly: `systemctl --user start voice-typing`, `voicectl toggle`, speak (watch the hyprctl toasts / `voicectl status`), `voicectl toggle`. List expected behavior and the two tunables that matter (`post_speech_silence_duration`, `silero_sensitivity`).

**T6 — GPU lifecycle (lazy load):** (a) **idle, never armed:** right after daemon boot with no arm, `nvidia-smi --query-compute-apps=pid,used_memory --format=csv` MUST NOT list the daemon PID at all (\~0 VRAM — the lazy-load guarantee of §4.2bis). (b) **armed:** after `voicectl start`, the daemon PID appears with used\_memory \~1–5 GB. (c) **disarmed (not quit):** after `voicectl stop`, the PID + memory REMAIN resident (instant re-arm). (d) **disarmed then idle ≥ `auto_unload_idle_seconds`:** the PID disappears from `nvidia-smi` again (\~0 VRAM reclaimed); a later `voicectl start` reloads (\~1–3 s) and the PID reappears.

Latency targets (log-derived, from T1/T3): partial cadence ≤ 300 ms while speaking; final-typed ≤ 1.5 s after end-of-utterance (0.6 s of that is the deliberate segmentation pause). If finals exceed target on GPU, first check that both models are actually on CUDA (log it), then try `large-v3-turbo`. The \~1–3 s model load on the first arm of a session (§4.2bis) is a one-time startup cost and does NOT count against utterance latency.

**T7 — Lite mode (`test_feed_audio.py` lite variant + `voicectl`):** construct the lite recorder (`model = lite_model`, `realtime_model_type = lite_model`, `use_main_model_for_realtime = True`, `post_speech_silence_duration = lite_post_speech_silence_duration`) and feed `utt_simple.wav`: assert (a) exactly ONE model is resident (no `distil-large-v3` / large-model worker — grep the child log / check VRAM ≈ half of normal); (b) finals still arrive over the normal clean→type path and fuzzy-accuracy ≥70% (lower bar than normal mode's 80%, since `small.en` is the final model); (c) the lite kwargs carry the SHORTER `post_speech_silence_duration` (the silence gate — not the model — is the perceived bottleneck; without this lite feels no faster than normal — §4.2ter), and end-to-end stop→text latency is materially lower than normal mode on the same utterance. Then over the socket: `toggle-lite` arms with `mode:"lite"` in the response; `toggle-lite` again disarms; a subsequent `toggle` reloads into `mode:"normal"` (one reload); `status` reports the current `mode`.

**T8 — Streaming dictation (Rev 2 §4.2quater, `test_streaming.py`, no mic):** lite recorder child + a RecordingTypingBackend (records `type_text`/`press_backspace` calls; no real keystrokes). Feed WAVs via `feed_audio`.
Assert: (a) while speech streams, typing deltas arrive at least every 500 ms; a partial that extends the tail types ONLY the delta (zero backspaces), and a partial that revises the tail backspaces EXACTLY `len(tail) − k` (k = common-prefix length with the new partial) then types only the corrected suffix — a whole-tail rewind for a tail-only edit is a test FAILURE; (b) a differing commit backspaces exactly the non-common suffix (`len(tail) − k`) then types only the corrected final text (+ trailing space), and a commit that extends the tail rewinds nothing; (c) a single sentence split by a 3 s pause joins into ONE coherent commit — no mid-sentence capital, no spurious trailing period (context prompt + textproc guards); (d) the child's decodes carry `initial_prompt` = committed text back to the last sentence boundary, capped (assert via child log/kwargs); (e) `cancel` while a tail is pending → `press_backspace(len(tail)−1)`, the buffered audio is dropped (no commit for it later), listening stays on; a second cancel is a no-op; (f) a non-Backspace user key while a tail is pending → tail frozen, no further revision keystrokes for that utterance; (g) the stranded-tail path (forced drain-timeout) → text frozen on screen, not rewound. The evdev key-event parser is unit-tested separately with synthetic events (no real keyboard); real-Backspace behavior stays in the T5 manual smoke (add: press Backspace mid-fragment → the fragment disappears, dictation continues armed).

**Archived T9 — Rev 4 lab qualification (not an editor-integration release gate):** execute gates G1–G5 of §4.2sexies R.7 in order — G2 fake-target controller traces first, then the G3 real-field matrix (pi prompt in isolated Ghostty, a graphical editor, a browser field), G4 clipboard contract if a clipboard route is used, G5 timing on word-aligned real-voice replay. G6 (graduation/default flip) additionally requires the writing-session throughput evidence. Transport probes (`tools/paste-lab/`) support evidence but never substitute for G3/G5. No keystroke-fallback assertions from T8 apply in this mode.

**T10 — Contextual editor dictation (§4.8.1):** Run T10a–d. Use private sockets, fake ASR/events and isolated editors for automated tests; no mic, CUDA, global key injection, systemd changes, or clipboard/device rebinding. Put controllable barriers at load/seed ACK, final acceptance, edit and ACK to test races deterministically rather than with sleeps. Follow `AGENTS.md` timeouts and the daemon-suite baseline set-diff rule.

* **T10a — priming and compatibility:** Warm and cold starts use the same daemon recorder path; assert child ACK then capture, on both decode lanes, complete-sentence and multiline Unicode seeds, rejected first utterance then rolling handoff, empty/disabled/unavailable prompting, lost/late/failed priming with no late arm, and no prompt inheritance on plain re-arm. Cover context-only CLI on new/old daemon, 4 KiB/32 KiB boundaries, invalid UTF-8 and JSON, split/coalesced frames and partial EOF. A distinctive seed and distinct fake transcript prove the seed is absent from replies, logs, state, recovery, and delivery. Plain start/stop/stream/block retain their keyboard behavior outside owner sessions. Assert a plain block arm emits no partials to the injector, while its accepted final goes to the same injector as stream mode.
* **T10b — native lifecycle and recovery:** Competing editor and legacy starts in arming/listening/draining; warm/cold stop and disconnect; blocked receiver, lease/ACK timeout, wrong id/seq, duplicate/stale/identity-less finals, duplicate ACK, late callback after re-arm, exactly one bounded terminal transition, queue/byte caps, and cleanup of media/mic/ownership. Verify ordering of starting/listening/finishing/ended, one observed accepted final per offer, no transcript in general feedback, and **zero** calls to every global delivery path even on error. Verify explicit legacy `delivery="bulk-text"` config produces a migration error rather than keystrokes. Cover graceful Stop, Cancel, loss mid-utterance, loss during drain, shutdown, known acknowledged vs never-offered vs possibly applied recovery, id lookup and latest selection, truncation, and bounded retention. Simulate a native edit that completes just before the socket breaks: recovery may include it with a duplicate warning; replay never occurs.
* **T10c — each real editor with a fake socket server:** Use shared protocol vectors. Test live pre-caret capture (including unsaved/multibyte/multiline and 4 KiB boundary cases), privacy opt-out, status, unsupported targets, multiple finals with spacing and one undo per final, and no modifications outside the exact splice. Inject a final after caret movement, manual edit, undo, an edit-and-return, target switch/close, mode change, reload, and lost/duplicate/out-of-order frame; assert zero further writes and a visible warning. Prove Stop applies an eligible in-flight final while Cancel does not. Use released upstream Pi and stock Pi-Bolt in isolated PTYs to cover the mapped external-editor action (including remap), Pi submit and session switch; headless Neovim suffices for splice/undo tests, with a PTY for Insert controls and window/process exit. On both adapters run Start→final→Stop plus target loss with a non-default XDG runtime directory and without `DISPLAY`, `WAYLAND_DISPLAY`, `TMUX`, compositor helpers, injection/clipboard tools, or project paths on `PATH`. Verify in-editor warning and a transcript-free status hint when desktop notifications are unavailable. Record verified editor versions. A fake warning sink is sufficient for daemon desktop notification tests.
* **T10d — end-to-end smoke (record result, or mark hardware-dependent checks pending user run):** In Pi with real service, dictate at a mid-draft caret, Stop mid-phrase, and Undo. Start again and open Neovim via the external-editor action during a delayed final: expect loss warning, no write in either editor from that session, and recover text if accepted. Start in Neovim after unsaved manual edits, dictate and Stop; verify the insertion stays in that buffer and is not auto-saved. Close Neovim mid-dictation and check that the late final cannot land in Pi; verify warning/recovery. Restart dictation in Pi explicitly. Switch tmux panes while dictating and verify the other pane receives nothing. Verify that Pi and Neovim reused the same resident recorder on a warm sequence. The installed service is used for this opt-in smoke only; no automatic restart of the user's service.

**T11 — Personal vocabulary (§4.11):**

* **T11a — User workflow:** From an empty store, add `hyprland`, add/remove its correction, and inspect the result without running the service. Verify persistence, profile precedence (default, named, per-start override, off), the same choice from each adapter, and that edits affect the next arm without reloading a warm model. Verify atomic/concurrent updates, actionable bad-input and malformed-store handling, and unchanged behavior with no vocabulary.
* **T11b — Recognition and output:** With a fake decoder, assert bounded hints on both decode paths, preservation of editor-seed and rolling-context behavior, and graceful fallback with hints unavailable. Feed `Hyperland`, an incomplete live phrase, neighbors such as `Hyperlander`, overlapping and Unicode phrases, and rejected/cancelled finals. Assert exact configured casing, no substring or recursive rewrites, no extra revisions beyond the pending tail, and consistent accepted text in stream, block, native offers, and recovery. Verify terms and seeds do not appear in logs or vocabulary status metadata.
* **T11c — Real speech replay:** Compare hints off vs. on, with corrections disabled, using representative recordings of domain terms in sentences plus unrelated sentences and plausible confusables. Report term accuracy, unwanted substitutions, and partial/final latency separately; do not count deterministic replacements as evidence that recognition improved. Confirm a recurring alias yields the exact final spelling with corrections enabled. Record unverified environments as such.

***
heading:h3.15:
### 4.11 Personal vocabulary — teach dictation names and phrases

**Common workflow.** A user who keeps seeing “Hyperland” can teach dictation `hyprland` once and then keep speaking normally. Start with a preferred spelling. If the model still makes a predictable mistake, tell it which text to replace. The interface uses words and phrases, not prompt templates, weights, phonetics, or model-specific options.

```sh
voicectl vocab add hyprland                               # Prefer this spelling in ordinary dictation
voicectl vocab add hyprland --instead-of Hyperland          # Also correct this recurring transcription
voicectl vocab add 'CTranslate2' --profile linux            # Keep specialized terms in a named list
voicectl vocab list                                        # See saved entries and the selected profile
voicectl vocab remove hyprland --instead-of Hyperland       # Remove only the correction; keep the hint
```

* **Manage and undo.** `voicectl vocab --help` shows the common workflow. `add` accepts a word or quoted phrase and is safe to repeat; adding another `--instead-of` spelling extends the same entry. `remove` without `--instead-of` removes the term and its corrections from that list. `add` and `remove` confirm the list changed and say that changes apply on the next start. `list --profile NAME` shows what that profile uses and distinguishes inherited entries from its own. Management works without a running daemon and never opens the mic.
* **Use the right list.** With no setup, ordinary dictation uses the default list (initially empty). `--profile NAME` on `add` creates a named list if needed. `voicectl vocab use linux` chooses it for future starts; `use default` returns to the default list, and `use off` disables vocabulary until the user selects a list again, without deleting anything. Named profiles add to the default list and override its rule for the same heard spelling. For a one-session override, arm with `voicectl start --vocab linux` (also supported by `toggle` and the stream/block variants of both commands); `--vocab off` opts that session out. Pi and Neovim expose an optional `vocabulary_profile` setting with the same selection semantics, so users can set a profile in their editor or project configuration without changing their normal Start action. An explicit session choice wins over the saved choice. Toggling an active generic session off still stops it; the override is for arming only. Vocabulary selection never changes delivery routing, scans files or titles, or grants access to extra editor context.
* **Save locally; apply on the next start.** Keep a separate, portable store under `$XDG_CONFIG_HOME/voice-typing/` (fallback `~/.config/voice-typing/`), with atomic writes and safe concurrent updates. Snapshot the effective list at arm; changes do not alter in-flight text and require no daemon restart or warm-model reload. `voicectl status` shows the active profile while armed or the saved selection when idle, plus whether word hints are unavailable or some did not fit. It does not print vocabulary entries; listing them is explicit. Invalid CLI edits or unknown explicit profiles get a clear error. A broken store must not be silently overwritten or prevent plain dictation: start with vocabulary off and show an actionable warning.

**Recognition and delivery contract.** On supported models, pass a bounded set of preferred terms to both partial and final decoding (e.g. faster-whisper hotwords). These are soft hints, not guaranteed insertions. They coexist with editor seeding and rolling context and do not enable pre-caret capture when it is disabled. Prioritize the selected profile's terms if the model's budget is tight; make omissions discoverable without requiring users to count tokens. If hints are unavailable, keep dictation and explicit corrections working. No network calls, retraining, or extra model required.

`--instead-of` is an explicit correction, not another hint: match literal, case-insensitive whole words or phrases, not substrings; preserve surrounding punctuation and emit the user's exact spelling and casing. A term with a correction also normalizes case variants of its preferred spelling. Use the longest applicable match at a given position, replace each match once without chaining, and reject conflicting mappings within one list. Apply corrections within a single utterance: on a partial only after the full match has a known right boundary; on the final, the utterance end is also a boundary. Compare against the text actually displayed when revising a live tail, and do not let continuation casing guards undo preferred casing. Use the same corrected final for stream, block, native editor offers, and their corresponding feedback and recovery. Keep existing filter, minimal-edit, cancel, stop, and pinned-target guarantees: no editing previous commits and no extra rewrite of a tail left behind by immediate stop. Vocabulary entries and editor seeds are not logged.

***
heading:h3.4:
### 4.2quater Streaming dictation — typed partials, in-place revision, Backspace-cancel (Rev 2; small-model/lite path only)

The Rev 1 output model — partials visible only in the status display, one append per silence-triggered final, and a snug endpointer existing largely to force frequent visible output — is REPLACED on this path by phone-style dictation: **words are typed into the focused window as they are spoken, revised in place, and the mic never pauses for decoding.** Scope: the small-model recorder — the ONLY mode (normal mode removed, §1).

**Output state machine (daemon process).** The daemon tracks two strings per armed session:

* `committed` — finalized text, ending at the last commit checkpoint;
* `tail` — everything typed since that checkpoint (the current utterance: tentative, revisable, no trailing space while tentative).

1. **Partial typing (minimal-diff revision).** On each stabilized-partial event (existing IPC): compare the new partial against the currently typed `tail` and touch ONLY what changed. Compute `k` = length of the longest common prefix of the typed `tail` and the new partial (per-character, case-insensitive — the casing guard lowercases mid-sentence fragments while decoder partials stay capitalized — but counted and sliced on the ORIGINAL characters, so a casefold-length change can never desync the indices). Then `press_backspace(len(tail) − k)` — exactly the diverging suffix, NEVER the whole string — and type the corrected suffix (the new partial from offset `k`, through the deterministic guards with the on-screen prefix as casing context). Degenerate cases: pure extension (`k = len(tail)`) → type only the delta with ZERO backspaces; identical text → full no-op; a whole-tail rewind is correct ONLY when the partial genuinely shares no prefix with the tail (fresh start / total rewrite). Backspacing the entire string on every revision is a defect, not the design (user-reported against the first Rev 2 build; pinned by T8a/T8b). Mid-utterance revision is DEBOUNCED for smoothness (code constant, not config): partial typing is extend-only while divergence is fresh — momentary decoder wobble that grows back past the tail re-converges as a pure extension with zero backspaces — and a rewind fires only after the divergence has persisted ≥2 s, using the latest partial (one minimal-diff correction per sustained divergence; the window re-arms after each). The commit's correction is authoritative and never debounced; the common case is zero mid-utterance rewinds and exactly one correction, at the end of the utterance.
2. **Commit (silence trips).** The child's small.en re-decodes the complete utterance (the old "final", now a *correction pass*): if it differs from the typed `tail`, revise with the SAME minimal-diff rule as partial typing (backspace exactly `len(tail) − k` for common-prefix `k`, type only the corrected suffix — a commit that confirms most of the typed tail rewinds only the diverging suffix, and a commit that extends it rewinds nothing); append the trailing space (`output.append_space`); advance the checkpoint; refresh the rolling context prompt (below). Existing gates unchanged: `textproc.clean` (blocklist/min\_chars) and the `listening` gate; a rejected final freezes the `tail` as-is.
3. **Drain unchanged** (§4.2 #2) — an explicit stop mid-speech still lets the correction pass land before disarming.
4. **Stranded tail → FREEZE, never delete** (user decision). If no commit can ever land (drain-watchdog abort, child death), the tail stays on screen exactly as last shown. The ONLY thing that deletes typed text is an explicit cancel (below).
5. **User-typing protection (Rev 3 — HALT).** Any non-Backspace keypress observed while armed → DISARM dictation entirely: mic off, engine session reset, no drain, no late keystrokes; the tail stays typed as-is (re-arm with the hotkey). Modifier-only presses (Ctrl/Super/Alt/Shift/Caps etc. — they insert no text and are the arm chord's own keys) do not count, and a 1.5 s grace after arming absorbs the hotkey's own keystrokes. Legacy per-utterance freeze (lift at the next boundary) remains available as `cancel.keypress_action = "freeze"`.

**Typing backend additions.** `press_backspace(n)` MUST delete exactly n characters in an ordinary text field (wtype: repeat `-k Backspace`; ydotool: repeat the backspace keycode; batched so \~80 chars rewind in <150 ms). Revision correctness assumes the cursor sits at the end of our typed text and one keystroke deletes one character — the window where that can be false is closed by the Rev 3 HALT rule. **Accounting invariant (Rev 3):** a rewind MUST be clamped to the engine's own pending tail (never more chars than the engine typed since the checkpoint), every rewind is journaled (count + tail length), and every DROPPED final (cancel-suppression window, sentinel loss) MUST reset the utterance boundary — the tail never accumulates across dropped finals.

**Backspace-cancel.**

* **Listener:** a passive, read-only (never `EVIOCGRAB`) evdev listener thread in the daemon process over every keyboard `/dev/input/event*` node (auto-enumerate: EV\_KEY devices that expose KEY\_BACKSPACE; `[cancel].devices` overrides). The user is in the `input` group (§2) — no permission changes. `python-evdev` is the implementation dep.
* **Trigger:** KEY\_BACKSPACE press while armed AND a `tail` is pending → cancel: rewind `max(len(tail)−1, 0)` characters (the physical keystroke itself already deleted one — compensate by subtraction, never by re-typing), drop the child's in-flight utterance (host abort discards its buffered audio), keep listening — just say the sentence again. **Idempotent:** further Backspaces with no pending tail are plain user edits and are never compensated.
* **Fallback:** `voicectl cancel` (control-socket cmd, §4.2 #3) runs the identical path — keybind-able when no keyboard node is readable (log once at arm; §4.10) and the automated-test seam (T8e).

**Rolling context prompt.** Every decode is conditioned on the committed text **back to the last sentence boundary** (last `.`/`!`/`?`), capped at \~200 tokens (Whisper's \~224-token prompt budget — code constant): partial decodes via `initial_prompt_realtime`, commit decodes via `initial_prompt`. Both kwargs exist in the installed RealtimeSTT 1.0.2 but are constructor-static — the child MUST make them dynamic (update between utterances); if that fails, degrade to context-free decoding and log (never crash). This is the primary fix for mid-paragraph fragments starting capitalized or acquiring spurious trailing periods: the decoder is told it is *continuing*, not starting.

Ordinary starts do not inherit an editor seed. An opt-in integration can supply the initial prompt from existing editor text (§4.8.1); later utterances return to the normal rolling source. Saved vocabulary (§4.11) is independent of this handoff and remains available throughout the session.

**Deterministic guards (textproc, Rev 2).** Applied at typing time (pure, unit-tested):

* **Casing:** if `committed` does not end a sentence (no terminal `. ! ?`), lowercase the fragment's first word.
* **Period:** if the casing guard fired (we joined mid-sentence), strip one trailing `.` from the committed fragment — a decoder closing a sentence it was just told it was continuing is spurious by definition.
  Rev 1 `clean()` rules (blocklist, min\_chars, whitespace) are unchanged.

**Unchanged:** VAD segmentation (it now only triggers commits); feedback/state file/toasts (the `partial` field mirrors the live tail; `record_final` records the committed text); lazy load, idle unload, idle auto-stop, and the lite recorder construction (§4.2ter) including single-model `use_main_model_for_realtime=True`; `output.streaming=false` restores Rev 1 append-only behavior as a rollback hatch (§4.5).
heading:h2.6:
## 7. Acceptance criteria (definition of done)

1. T1–T4, T6 pass, demonstrated by actual command output (not claimed).
2. A pause mid-dictation of ≥3 s loses zero words and does not end the session (T1b, T3).
3. Live partials observable in `state.json` while audio plays (T3).
4. Only the daemon's typed output reaches the target — Rev 2: live partial text plus commits (§4.2quater); nothing typed while toggled off (the `listening` gates on partial and commit paths are unchanged).
5. Daemon survives ≥2 min of silence with no hallucinated output and trivial CPU use.
6. `voicectl toggle/start/stop/status/quit` all work; daemon runs as a systemd user service, starts un-armed (not listening) and **un-loaded** (\~0 VRAM until first arm, §4.2bis), auto-restarts on failure.
7. Everything committed to git; README documents: install, CLI and optional user-owned shortcuts, feedback surfaces, config tuning table, troubleshooting (cuDNN libs, PyAudio device, wtype vs ydotool), and how to switch to CPU-only mode.
8. No network access needed at runtime (models cached by install).
9. After `auto_unload_idle_seconds` of disarmed idle, the recorder unloads (\~0 VRAM, verified via `nvidia-smi`) and a later arm reloads it; the teardown is bounded (completes in seconds, no 90 s hang).
10. **Lite mode (§4.2ter):** `voicectl toggle-lite` arms in lite mode using ONLY `lite_model` (the large model never loads — verified \~half the VRAM of normal mode on `nvidia-smi`); `voicectl toggle` arms in normal mode; switching between them costs one bounded reload; `status` and `state.json` report `mode`; lite uses its own shorter `post_speech_silence_duration` (the silence gate is the perceived bottleneck — §4.2ter) so it is observably snappier end-to-end, not just faster at transcription; both modes honor the graceful drain (§4.2 #2).
11. **Streaming (§4.2quater):** while speaking, words are typed into the focused window continuously (≥1 update/500 ms, T8a); partials and commits revise in place with MINIMAL backspacing — only the diverging suffix after the longest common prefix is ever rewound, never the whole tail (T8a/T8b); a mid-paragraph fragment never starts with a capital nor ends with a spurious period (T8c); Backspace mid-fragment cancels it — text rewound, mic still armed (T8e); stranded fragments freeze, never auto-delete (T8g); `output.streaming=false` restores Rev 1 append-only behavior.
12. **Cancel fallback:** with evdev unavailable, `voicectl cancel` performs the same rewind over the socket (T8e) and the daemon logs the listener failure once at arm.
13. **System-wide delivery:** Stream and block use the same generic key injector; block sends no partials to the target. Neither detects the application, routes to tmux, or writes the clipboard. Native one-edit insertion is only offered by explicit application integrations. Rev 4 lab results are not a graduation or release gate.
14. **Editor integrations (§4.8.1):** Both independently installable adapters use the same resident daemon, with one native undoable edit per final and no writes to any other target. Moving or losing the target stops insertion, shows a warning, and makes unconfirmed finals recoverable; a new explicit Start captures fresh context. T10a–c must pass and T10d results (including any unverified hardware acceptance) must be reported before claiming completion.
15. **Personal vocabulary (§4.11):** A single command saves a new term; the next dictation session uses it without a service restart, model reload, or manual seed. Optional corrections produce the chosen spelling in accepted finals, and profile scope and opt-out are easy to inspect and change. T11a–b must pass; T11c must demonstrate a recognition benefit on representative domain speech without materially increasing false substitutions or breaking existing latency targets before claiming the hint path works on that model.
</selected_prd_content>
<prd_index>
h1.0 PRD: Fully-Local Voice Typing for Linux/Wayland — "voice-typing"
 h2.0 1. Problem statement (user's own framing)
 h2.1 2. Verified machine facts (already checked on this exact machine — do not re-derive, but trust these over stale docs)
 h2.2 3. Research summary and engine decision (completed July 6, 2026 — a light verification pass is fine, a full re-research is not needed)
 h2.3 4. Architecture
  h3.0 4.1 Repository layout
  h3.1 4.2 The daemon (daemon.py)
  h3.2 4.2bis Model lifecycle — lazy load on first arm
  h3.3 4.2ter Lite mode — small-model-only quick dictation
  h3.4 4.2quater Streaming dictation — typed partials, in-place revision, Backspace-cancel (Rev 2; small-model/lite path only)
  h3.5 4.2quinquies Media ducking while listening — pause/duck speakers at arm (spec'd 2026-11-18; implement next round)
  h3.6 4.2sexies Legacy bulk text delivery experiment (Rev 4 reference, superseded)
  h3.7 4.3 System-wide keyboard injection (typing_backends.py)
  h3.8 4.4 RealtimeSTT recorder configuration (exact starting values — tune only if tests fail)
  h3.9 4.5 Config (config.toml, parsed with stdlib tomllib into dataclasses)
  h3.10 4.6 Feedback (feedback.py)
  h3.11 4.7 Text processing (textproc.py)
  h3.12 4.8 voicectl (ctl.py)
   h4.0 4.8.1 Editor integrations — contextual dictation with pinned delivery (proposed)
    h5.0 A. Shared context and optional context-only CLI
    h5.1 B. Native wire protocol v1 (same owner-only Unix socket)
    h5.2 C. Target validity, edit semantics, and warnings
    h5.3 D. Required adapters and implementation boundaries
    h5.4 E. Existing UI references (reuse where it fits)
  h3.13 4.9 systemd user service (systemd/voice-typing.service)
  h3.14 4.10 User-owned shortcuts
  h3.15 4.11 Personal vocabulary — teach dictation names and phrases
 h2.4 5. Installation
 h2.5 6. Test plan — ALL must pass before declaring success
 h2.6 7. Acceptance criteria (definition of done)
 h2.7 8. Known risks & prescribed mitigations
 h2.8 9. Future work (explicitly out of scope now)
---
code:6 para:88 list:38 table:4
</prd_index>
<issue_feedback>

</issue_feedback>
<plan_status>Task Status Summary
==================================================

P1: Close out the personal-vocabulary delta (PRD §4.11, T11, acceptance #15) - Planned
  P1.M1: Verify the landed §4.11 implementation and close contract gaps - Planned
    P1.M1.T1: Regression baseline after the unvalidated round-004 fix commit - Planned
      P1.M1.T1.S1: Hermetic whole-directory sweep at HEAD - Researching (2 points)
      P1.M1.T1.S2: Lint and adapter unit suites at HEAD - Planned (1 points)
      P1.M1.T1.S3: Run the three CI legs locally - Planned (1 points)
    P1.M1.T2: T11a store and CLI contract: coverage audit and gap closure - Planned
      P1.M1.T2.S1: Sentence-to-test matrix for the store and vocab CLI; close unpinned contracts - Planned (2 points)
    P1.M1.T3: T11b recognition and delivery contract: coverage audit and gap closure - Planned
      P1.M1.T3.S1: Hints path: both lanes, budget, unavailable fallback, privacy - Planned (2 points)
      P1.M1.T3.S2: Corrections path: every T11b input on partials and finals, one corrected final for all consumers - Planned (2 points)
      P1.M1.T3.S3: Pin the round-004 live-correction fix (no 2 s freeze, minimal edit) - Planned (1 points)
    P1.M1.T4: Adapter vocabulary_profile parity (Pi and Neovim) - Planned
      P1.M1.T4.S1: Audit and test vocabulary_profile in both adapters via shared vectors - Planned (2 points)
  P1.M2: T11c real-speech evidence and the acceptance-#15 claim gate - Planned
    P1.M2.T1: Extend the T11c harness with the corrections-enabled alias arm - Planned
      P1.M2.T1.S1: Add the corrections-enabled alias arm and round-agnostic output defaults - Planned (2 points)
    P1.M2.T2: GPU-gated T11c evidence run - Planned
      P1.M2.T2.S1: Run T11c (A/B + alias arm) and record the result - Planned (2 points)
    P1.M2.T3: Apply the acceptance-#15 claim gate to the recorded evidence - Planned
      P1.M2.T3.S1: Align README and asr-lab README with the T11c outcome - Planned (1 points)
  P1.M3: Changeset documentation sync - Planned
    P1.M3.T1: Sync changeset-level documentation - Planned
      P1.M3.T1.S1: Sweep README, acceptance tracker and adapter docs - Planned (1 points)</plan_status>

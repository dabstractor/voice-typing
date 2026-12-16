# P1.M4.T6.S1 — research notes (T11c replay harness)

All facts below were verified in-session (file:line at HEAD c1bb61f) unless marked "not verified".

## Requirement text (PRD.md)
- T11c (PRD.md:614): "Compare hints off vs. on, with corrections disabled, using representative recordings of domain
  terms in sentences plus unrelated sentences and plausible confusables. Report term accuracy, unwanted substitutions,
  and partial/final latency separately; do not count deterministic replacements as evidence that recognition improved.
  Confirm a recurring alias yields the exact final spelling with corrections enabled. Record unverified environments as such."
- Acceptance #15 (PRD.md:634): "... T11c must demonstrate a recognition benefit on representative domain speech without
  materially increasing false substitutions or breaking existing latency targets before claiming the hint path works ..."
- Boundary: the "alias → exact spelling with corrections enabled" sentence is DETERMINISTIC and is T11b evidence
  (tests/test_vocabulary_correct.py, tests/test_daemon_vocab_partial.py, tests/test_daemon_vocab_final.py). This item
  runs with an EMPTY correction set and must NOT claim it.
- architecture/personal_vocabulary.md, last bullet: "T11c needs the real model + GPU: run only when VRAM is free, under
  AGENTS.md timeouts; if not runnable, record NOT RUN with the reason — never fabricate a recognition benefit".
  `_HINT_TOKEN_CAP = 96` is to be tuned "only with evidence from T11c".
- architecture/decisions_and_open_items.md:24, :33, :39, :50: T11c is the only real-model subtask; "real-model replay
  under timeout 600 (bash >= 900), GPU free; otherwise record NOT RUN".

## GPU snapshot at research time (timeout 15 nvidia-smi)
- memory.used 11714 MiB / 12288 MiB total (≈574 MiB free), util 0 %.
- Top consumers: `strata` (pid 2563556) 9432 MiB; brave 265 MiB; 3 chrome gpu processes ~140 MiB.
- No voice-typing process among compute apps; `systemctl --user is-active voice-typing` → active (unit up, model unloaded).
- Consequence: a real run today is NOT RUN by contract. Nothing in this item may kill `strata` or stop the daemon.

## Seams to drive (all shipped before this item)
- voice_typing/vocabulary.py (stdlib only; T1.S1/T1.S2): `store_path(xdg_config_home=None, home=None)` :118-133 →
  `<base>/voice-typing/vocabulary.json` (XDG unset/empty → ~/.config); `VocabularyStore(path)` :259;
  `add(term, instead_of=None, profile="default") -> ChangeResult` :388; `effective(choice=None) -> EffectiveVocabulary`
  :361 with fields `profile, hints: list[str], own, inherited, rules: list[Rule]` (:103-115; hints own-first);
  `correct(text, rules, *, right_closed)` :517 — identity when `rules == []`.
- voice_typing/prompt_engine.py (T3.S1, commit 1b40765): `PromptedExecutor(model_name, device, compute_type, beam_size=5)`
  :437-442; `install_initial_prompt(text, *, hotwords: list[str] | None = None) -> PromptInstallResult` :474-475;
  `PromptInstallResult.hotwords_state ("applied"|"unavailable"|"none"), hotwords_applied, hotwords_omitted` :191-193;
  `transcribe(audio, language=None, use_prompt=True, **_) -> TranscriptionResult(.text)` :654-660 (NEVER raises, empty on
  failure); `_transcribe_locked` :698-726 (language, initial_prompt, beam_size, vad_filter=True,
  condition_on_previous_text=False; `hotwords` passed on BOTH lanes only when available); `warmup()` :639 (propagates
  errors — use to build the model once before timing); `_supports_hotwords` :270; `_fit_hotwords` :290 (LEADING-SPACE form).
- Daemon seams (reference only — the harness does NOT import daemon internals for vocab): `_resolve_vocab` :3611
  (explicit `vocab` > adapter `vocabulary_profile` > saved selection); primer call with `hotwords` :3788-3823;
  `_VocabSession` :1323-1336 (COUNTS/CODES ONLY); partial correction :2774-2777, final correction :3027-3045.
- recorder_host.py: `prime` carries `hotwords` :21-24, :53-54; `PrimeResult.hotwords_state` :231.

## T1 offline harness pattern (tests/test_feed_audio.py) — the latency lane
- Header invariants :19-40: G-PACE (feed a slice, sleep its duration), G-ORDER (consume thread arms BEFORE first feed),
  G-ABORT (abort from a HELPER thread), G-SHUTDOWN (shutdown() on a helper thread, never abort), G-RAW, G-CPU
  (`daemon.cuda_check.is_cuda_available()`), G-NOLOGFILE (`no_log_file=True`), G-TRAILING-SILENCE (~1.6 s paced silence).
- `_Collector` :165-180 (partial/final timestamps via time.monotonic, t_speech_start/end); `_feed_paced` :186-231
  (`rec.feed_audio(slc, original_sample_rate=16000)`; zero-slice tail :228); `_consume` :233-243; `_wait_for` :244;
  `recorder` fixture :260-311 — `daemon.cfg_to_kwargs(cfg)` :275 → `daemon._filter_kwargs_to_signature` :287 →
  `AudioToTextRecorder(**filtered)` :293 → shutdown on helper thread :302-311; `_run_utterance` :368+
  (`sf.read(..., dtype="int16")` :380).
- Heavy imports live INSIDE `_load_deps` :84-125 (module import is light) → the module can be imported via importlib
  from a lab script without loading torch.

## Recorder executor wiring
- daemon.py:830 `cfg_to_kwargs`; :1004 "AudioToTextRecorder 1.0.2 declares transcription_executor /
  realtime_transcription_executor"; :1048 those objects are built in recorder_host._worker_main. Not verified whether
  cfg_to_kwargs itself installs a PromptedExecutor in-process → the PRP instructs: pass the harness's own
  `PromptedExecutor` as `realtime_transcription_executor` (and `transcription_executor` if declared).

## Fixture generators
- tests/make_test_audio.sh: `synth_sentence` :65-69 = `espeak-ng -v "$VOICE" -s "$WPM" -w raw.wav "$text"` →
  `sox raw.wav -r 16000 -c 1 -e signed-integer -b 16 out.wav`; constants :43-50 (VOICE en-us, WPM 150); scratch + cleanup
  :59-62; idempotent, OUT_DIR override; existing tests/out/utt_{simple,pause,multi,punct}.wav present.
- Tools present: /usr/bin/espeak-ng, /usr/bin/sox, /usr/bin/ffmpeg.
- tools/asr-lab: README (layout + run; "not shipped, not imported by the daemon"); common.py — `REPO` :27, `VOICE_DIR`
  :50 (name.wav + name.txt clips auto-included), `discover_wavs()` :53, `wav_duration` :70, `vram_mib()` :101-109
  (nvidia-smi timeout 10), `norm_words` :111, `similarity` :116, `wer` :124, `emit_json` :199. CUDA arms run under the
  daemon venv; README gives an LD_LIBRARY_PATH (cublas/cudnn) recipe if shared libs are not found.
- Model in use: config.toml [asr] lite_model="small.en" :37, device="cuda" :39, compute_type="float16" :40;
  auto_unload_idle_seconds=1800 :46. No beam_size key → executor default 5.

## faster-whisper dependency facts (verified in the venv by personal_vocabulary.md, v1.2.1)
- `WhisperModel.transcribe(..., hotwords=None)` transcribe.py:296; "Has no effect if prefix is not None" :345 (never
  passed in voice_typing/). `get_prompt` :1532-1570 prepends `tokenizer.encode(" " + hotwords.strip())` on EVERY decode
  window, clipped to `max_length // 2 - 1` (=223) independently of the seed.
- Reference (from training knowledge, NOT fetched in-session): https://github.com/SYSTRAN/faster-whisper/blob/v1.2.1/faster_whisper/transcribe.py

## Previous-item contract (P1.M4.T5.S2 PRP) — overlap check
- It modifies ONLY integrations/pi/* (protocol.ts, native-client.ts, session.ts, index.ts, session-state.ts, tests, README,
  client-api.md). Shared artifact: tests/fixtures/editor_v1.json (READ-ONLY). No overlap with this item; do not touch
  integrations/pi/* while it is in flight.

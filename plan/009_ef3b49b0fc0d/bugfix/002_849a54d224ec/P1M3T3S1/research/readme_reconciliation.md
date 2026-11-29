# Research — P1.M3.T3.S1: Reconcile README release behavior and hermetic test guidance

Docs-only (Mode B): README.md only. Sources: architecture/native_lifecycle.md, prompt_and_config.md,
hermetic_ci.md; the CI contract in P1M3T2S1/PRP.md; landed code (M1, M2 Complete).

## §0. README sections in scope (line numbers at HEAD)
- 80 `## Dictation commands and optional shortcuts` — L97-103 recover / `--context-stdin` bullet.
- 107 `## Editor dictation` — L109-113 overview (seed/recover), L115-120 Stop/Cancel/loss paragraph.
- 355 `## Configuration` — table L366-392 (L375 compute_type, L376 language "ISO-639-1 code", L371/
  L373 durations, L391 min_chars, state_file row ~L387), L399-423 validation notes (L420 partial).
- 627 `## Running the tests` — L629-640 only (pytest hermeticity; no CI, no adapter suites, no scope).

## §1. Landed behavior to reconcile (from architecture notes + PRD bugfix 002)
1. **Seed budget (BUG-001, fixed M1.T1):** adapters send at most the newest 4 KiB before the caret;
   the daemon trims it to the model's runtime-derived prompt budget (`max_length // 2 - 1` = 223 tokens
   for small.en) keeping the NEWEST suffix, never cutting at a sentence boundary; tokenizer output is
   normalized to ids (raw HF `tokenizers` Encoding). If the fit cannot be proven → session ends
   `load_failed` (recoverable:false) WITHOUT arming; `send_context=false` / no-seed start is the
   workaround. Shared by adapters and `voicectl start* --context-stdin`.
2. **Native-busy (BUG-005, fixed M2.T2):** while a native editor session owns the mic, `start`,
   `start-block`, `start-stream`, `toggle*`, `toggle-lite`, `cancel` AND `start-context` all reply
   `{ok:false, listening:false, busy:true, error:"busy: a native editor session owns the mic"}` (the
   context route adds `context_seeded:false`). README currently never mentions the `busy` flag.
3. **Stop vs Cancel vs loss (BUG-002, fixed M1.T2):**
   - Stop: always drains — `finishing`, offers the in-flight final, adapter splices+ACKs, ends `stopped`
     (regardless of `asr.graceful_stop`).
   - Cancel: applies nothing and DISCARDS the in-flight utterance — it is NOT retained for recovery
       (hermetic_ci: "Cancel … preserves prior edits and discards that final"). README L118-119 lumps
       Cancel with loss as "stay recoverable" → STALE for Cancel.
   - Target loss / disconnect with an utterance in flight: delivery revoked first, then the bounded
     drain retains the in-flight words recovery-only → `ended{target_lost|disconnected, recoverable:true}`,
     `voicectl recover <id>` returns them exactly; nothing inserted. Immediate end (nothing retained)
     only during STARTING / with nothing in flight / ACK-only settlement.
4. **Shutdown (BUG-003, fixed M1.T3/M1.T4):** daemon quit/`systemctl --user stop` during an editor
   session ends it with `recoverable:false` and NO recover hint; recovery is memory-only and wiped at
   exit — nothing is recoverable after a restart. Both adapters show a shutdown-specific warning with no
   recovery command. Truthful restart guidance: unconfirmed words at shutdown are gone; start again.
   Loss notices are daemon-authoritative (recoverable flag + session id), never claims of "nothing typed".
5. **Config validation (BUG-004, fixed M2.T1):** load-time `TypeError` (wrong type) / `ValueError`
   (wrong value) for: `feedback.state_file` must be a str ('' = lazy XDG); the five `[asr]` durations
   finite and ≥ 0 (nan/inf/negative rejected); `filter.min_chars` int ≥ 0; `asr.compute_type` ∈
   CTranslate2 4.8.1 set (`default, auto, int8, int8_float32, int8_float16, int8_bfloat16, int16,
   float16, float32, bfloat16`, alias `float`; CPU path still forces int8); `asr.language` ∈
   faster-whisper 1.2.1 `_LANGUAGE_CODES` (e.g. `yue` — not merely ISO-639-1) or `""` = auto-detect.
   README L376 "ISO-639-1 code" is STALE.

## §2. CI / test guidance to document (contract: P1M3T2S1/PRP.md)
- NEW `.github/workflows/native-editor-hermetic.yml`: required-in-workflow Linux leg, `timeout-minutes: 20`,
  `concurrency` cancel-in-progress, every command under `timeout -k 30s <N>s`; fresh `uv venv` with ONLY
  `pytest`/`evdev`/`tokenizers` at uv.lock versions (no `uv sync`, no ASR stack); pinned Neovim 0.12.6
  (sha256-verified download) + Node 24; junit gate (skipped < expected ⇒ fail).
- Legs (all `tests/test_native_editor_journeys.py -p no:cacheprovider`):
  - `-k raw_hf` → 3 passed (real in-memory `tokenizers.Tokenizer` over-budget seed fit);
  - `VT_NVIM_PTY=1 … -k neovim` → 1 passed (shipped Lua adapter, real PTY, production ControlServer);
  - `VT_PI_NET=1 … -k pi_net_client` → 1 passed (spawns `node integrations/pi/test/journey-driver.ts`).
  Each under `timeout -k 30s 300s`. Missing pinned tools FAIL (never skip-green).
- Local repro: same commands from the repo root with `.venv/bin/python -m pytest` + env flag + timeout.
- Scope statement: these qualify the real clients against the PRODUCTION ControlServer with a fake
  recorder host + tripwire typing backend. They do NOT exercise mic, CUDA, models, or the full Pi/Pi-
  Bolt TUI. Existing: `tests/test_daemon.py` CPU-only (~16 s, 291 passed); adapter suites
  `cd integrations/pi && timeout 180 npm test` and `timeout 150 sh integrations/neovim/tests/run.sh`.
- Never bare `pytest` (full discovery collects GPU/audio suites).

## §3. Validation approach
No test gate for prose. Gates: (a) grep for stale phrases → gone (`ISO-639-1 code`; Cancel described as
recoverable; any unconditional "recover after restart"); (b) presence of new terms (`busy`, `4 KiB`,
`223`, `load_failed`, `recoverable:false`, `finite`, `yue`, `native-editor-hermetic`, `VT_NVIM_PTY`,
`VT_PI_NET`, `timeout -k`); (c) every documented command is runnable/consistent with the landed files
(`ls .github/workflows/native-editor-hermetic.yml tests/test_native_editor_journeys.py
integrations/pi/test/journey-driver.ts`; `voicectl --help` names the flags); (d) `git status` → README.md only;
(e) markdown anchors resolve for intra-README links.

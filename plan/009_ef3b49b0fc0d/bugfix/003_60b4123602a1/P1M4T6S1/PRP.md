---
name: "P1.M4.T6.S1 — T11c replay harness and results record (hints off vs on; NOT RUN recorded when the GPU is busy)"
description: >
  PRD §4.11 / BUG-005, test plan T11c (PRD.md:614) and acceptance #15 (PRD.md:634). A bounded lab script under
  tools/asr-lab that replays a pinned, category-balanced utterance set (domain terms in sentences / plausible
  confusables / unrelated sentences) through the REAL daemon decode path twice — hotword hints OFF vs ON, with an
  EMPTY correction set so only recognition differs — and writes one bounded evidence record, t11c_results.md.
  When the GPU is busy or CUDA is unavailable it writes the same record with Status: NOT RUN and the reason. It never
  fabricates a benefit, never counts deterministic `--instead-of` replacements, never runs the daemon, and touches
  nothing under voice_typing/ or integrations/.
---

## Goal

**Feature Goal**: Give the PRD owner the T11c evidence acceptance #15 gates on, from the shipped hotword path
(P1.M4.T3.S1/S2, commits 1b40765 / 6af026c), measured on the daemon's own model and decode call, with term accuracy,
unwanted substitutions and partial/final latency reported SEPARATELY for hints off vs on — or an honest `NOT RUN`
record when the GPU cannot host the run.

**Deliverable**:
- `tools/asr-lab/t11c_replay.py` — the harness (stdlib + the repo's own modules; real model only on the run path).
- `tests/test_t11c_replay.py` — hermetic tests (no torch, no model, no GPU): `--help`, the forced-NOT-RUN path,
  the pure metric helpers, scratch teardown, and the "no heavy import at module load" law.
- One line in `tools/asr-lab/README.md` (layout + run). NOT README.md at repo root (owned by P1.M5.T1.S1).
- `plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T6S1/t11c_results.md` — the record, plus a copy at
  `plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/t11c_results.md` when that directory is writable.

**Success Definition**:
1. `timeout 30 .venv/bin/python tools/asr-lab/t11c_replay.py --help` exits 0 and prints the [Mode A] usage header.
2. `timeout 600 .venv/bin/python tools/asr-lab/t11c_replay.py` (bash tool timeout 900) exits **0** (ran; record has
   `Status: RUN`) or **3** (record has `Status: NOT RUN` + a concrete reason). Any other exit is a failure of this item.
3. The record never presents `--instead-of` corrections as recognition (the profile has terms only; the record states
   `corrections: disabled (rules=0)` and every metric is computed on the RAW hypothesis).
4. `timeout 60 .venv/bin/python -m pytest tests/test_t11c_replay.py -q` is green and imports no heavy module.
5. `git status --porcelain` shows only the files listed under "Desired codebase tree"; nothing under `voice_typing/`,
   `integrations/`, `tests/fixtures/`, `tasks.json`, `prd_snapshot.md` changed; no scratch left under /tmp.

## User Persona

**Target User**: the PRD owner / maintainer deciding whether the §4.11 hint path "works on this model" (acceptance #15),
and the engineer who must re-run the check after tuning `_HINT_TOKEN_CAP` (architecture/personal_vocabulary.md: "tune
only with evidence from T11c").
**Use Case**: One command, run when VRAM is free, produces a reviewable Markdown table; when VRAM is not free the same
command documents exactly why it did not run.
**User Journey**: `nvidia-smi` shows free VRAM → run the script → read `t11c_results.md` (environment, hint fit counts,
per-category metrics off vs on, per-utterance table, conservative auto-verdict + its caveats).
**Pain Points Addressed**: recognition claims with no evidence; evidence that silently counts deterministic replacements;
GPU-less machines producing fake or missing records; unbounded lab logs in a RAM-backed `/tmp`.

## Why

- Acceptance #15: "T11c must demonstrate a recognition benefit on representative domain speech without materially
  increasing false substitutions or breaking existing latency targets before claiming the hint path works". Without this
  record the claim cannot be made at all.
- The hint path is fully shipped (T3.S1: `PromptedExecutor.install_initial_prompt(..., hotwords=)` + `hotwords=` on
  both decode lanes; T3.S2: arm-time profile resolution and status keys). What is missing is only the measurement.
- Boundaries respected: corrections are shipped (T4.S1/S2) but are NOT measured here (PRD: "do not count deterministic
  replacements as evidence that recognition improved"); the alias→spelling confirmation is deterministic and belongs
  to T11b (`tests/test_vocabulary_correct.py`, `tests/test_daemon_vocab_final.py`).
- P1.M4.T5.S2 (in flight in parallel) modifies only `integrations/pi/*`; this item shares nothing with it except the
  read-only `tests/fixtures/editor_v1.json`, which neither touches.

## What

1. **Preflight (every mode except `--dry-run`; always before any model import)**: `nvidia-smi` under a 15 s subprocess timeout → `used`/`total` MiB.
   `free = total − used`. If `nvidia-smi` fails or CUDA is unavailable → NOT RUN (`reason: cuda_unavailable`). If
   `free < --min-free-mib` (default 3072) → NOT RUN (`reason: gpu_busy`, with used/total/free and up to 5 top VRAM
   consumers by process NAME only). The NOT RUN record is written to the same output path and the script exits 3.
   **Exception — `--dry-run` bypasses the preflight entirely**: no `nvidia-smi` call, no heavy import, no record
   written; it builds and prints the utterance table and exits 0 on ANY machine (busy GPU, no GPU driver, CPU-only),
   because it loads no model and VRAM is irrelevant to it. This is the only mode that skips the preflight.
2. **Profile build (real store code, scratch XDG)**: `VocabularyStore(store_path(xdg_config_home=<scratch>/xdg))`;
   `add(term, profile="t11c")` for each pinned term — NEVER `instead_of` — then `use("t11c")` is NOT required; the
   harness calls `effective("t11c")` for the ON arm (`hints` = terms, `rules == []` asserted) and `effective("off")`
   for the OFF arm (`hints == []` asserted). Hints are passed as `list[str]`, never as a pre-joined string.
3. **Utterance set**: PINNED in the script, category-balanced, deterministic (see Blueprint): 6 "domain" sentences,
   3 "confusable" sentences (a near-sounding non-term where the model must NOT produce a term), 3 "unrelated"
   sentences. Each utterance's reference terms are DERIVED (normalized n-gram match of the profile terms against the
   reference), never hand-tagged. Plus any `tools/asr-lab/voice/<name>.wav` with a `<name>.txt` (real clips;
   `common.discover_wavs()`), categorized by whether the reference contains a profile term. `--max-utterances`
   (default 12, hard cap 40) truncates category-balanced. Synthesis reuses the `tests/make_test_audio.sh` pipeline
   (`synth_sentence` :65-69: `espeak-ng -v en-us -s 150 -w raw.wav "<text>"` → `sox raw.wav -r 16000 -c 1 -e
   signed-integer -b 16 out.wav`) into the scratch dir.
4. **Two measurement lanes on the REAL decode path** (`--lane both|paced|final`, default `both`):
   - *final lane*: `PromptedExecutor(cfg.asr.lite_model, "cuda", cfg.asr.compute_type)` → `warmup()` → per utterance ×
     arm: `install_initial_prompt(None, hotwords=hints_or_None)` then `transcribe(audio_f32, language=cfg.asr.language
     or "en", use_prompt=False)` → raw text + decode ms.
   - *paced lane* (the T1 offline pattern of `tests/test_feed_audio.py`): ONE `AudioToTextRecorder(use_microphone=False)`
     built exactly like the fixture at :260-300, with the harness's executor passed as
     `realtime_transcription_executor` (and `transcription_executor` if the signature declares it — daemon.py:1004,
     :1048 document the names for 1.0.2); per utterance × arm: install hints, `_consume` thread, `_feed_paced`, wait
     for the final, record first-partial latency, partial churn, final latency.
   Hints are switched per utterance via `install_initial_prompt(None, hotwords=...)` — the same in-process seam the
   daemon's primer drives (recorder_host.py:21-24). No model rebuild between arms.
5. **Record** (`t11c_results.md`, ≤ 300 lines, every cell bounded): status, environment (GPU name/driver/VRAM, model,
   compute type, beam, faster-whisper version, device, TTS voice, audio source mix, git HEAD), hint fit
   (`hotwords_applied/omitted/state` — counts only, never entries), `corrections: disabled (rules=0)`, per-category
   × arm table (term recall, WER, unwanted substitutions, decode ms median, first-partial latency median, final latency
   median/p95 vs the T1 bars), per-utterance table (reference terms, hit off/on, substitution off/on, finals truncated
   to 60 chars), and an auto-verdict with its caveats. Never log profile entries or full transcripts of real clips.
6. **NOT RUN is a first-class outcome**: the same command, on a busy GPU, produces the record and exits 3. The script
   never kills processes, never stops the daemon, never lowers its threshold by itself.

### Success Criteria

- [ ] `--help` exits 0; header documents usage, exit codes (0 ran / 3 NOT RUN / 1 failure / 2 argparse usage), the
      VRAM threshold, the runtime budget, the "do not stop the daemon for this" rule, and the `--dry-run` preflight bypass.
- [ ] With `--min-free-mib 999999` the script writes a record containing `Status: NOT RUN` and `reason: gpu_busy`
      (or `cuda_unavailable` when nvidia-smi is absent), exits 3, loads no model, and leaves its scratch dir empty/removed.
- [ ] On a free GPU the run exits 0 within `timeout 600`, the record has `Status: RUN`, both arms present for every
      utterance, `hotwords_state == "applied"` in the ON arm, and the OFF arm reports `hotwords_applied == 0`.
- [ ] Every metric is computed on RAW hypotheses; the record states corrections are disabled; grep for `instead_of`
      in the script finds only the prohibition comment / the assertion that rules are empty.
- [ ] `tests/test_t11c_replay.py` green under `timeout 60`; importing the script loads none of `torch`, `ctranslate2`,
      `faster_whisper`, `RealtimeSTT`, `voice_typing.prompt_engine`, `voice_typing.daemon`.
- [ ] `t11c_results.md` exists in the task directory; the architecture copy exists OR the run printed why it was not copied.
- [ ] No file under `/tmp` named `t11c-*` survives any invocation (hermetic test asserts it).

## All Needed Context

### Context Completeness Check

"No Prior Knowledge" test — the implementer has: the requirement text verbatim (PRD.md:614/:634), the exact shipped
seams with file:line (vocabulary store, PromptedExecutor, recorder wiring), the T1 harness pattern and its five
load-bearing invariants, the fixture generator pipeline, the lab conventions, the GPU state at research time, the
metric definitions, the record schema, the exit-code contract, and the validation commands. External research: none
required — the only library behaviour that matters (hotwords prepend + independent clipping) is already verified
in-venv and restated below.

### Documentation & References

```yaml
- file: voice_typing/vocabulary.py
  why: The REAL store the harness uses to build the profile (no reimplementation of schema or precedence).
  pattern: "`store_path(xdg_config_home=<scratch>)` :118-133 → `VocabularyStore(path)` :259 → `add(term, profile='t11c')` :388 →
    `effective('t11c')` :361 → EffectiveVocabulary(profile, hints, own, inherited, rules) :103-115."
  gotcha: "std-lib only (safe to import in a hermetic test). `effective('off')` → empty hints. A term added WITHOUT
    instead_of yields NO Rule → `rules == []` → `correct()` :517 is the identity. NEVER call `add(..., instead_of=...)`."

- file: voice_typing/prompt_engine.py
  why: The ONE decode seam the daemon uses; the harness must drive exactly this object.
  pattern: "`PromptedExecutor(model_name, device, compute_type, beam_size=5)` :437-442; `warmup()` :639 (builds the model,
    propagates errors); `install_initial_prompt(text, *, hotwords: list[str] | None) -> PromptInstallResult` :474;
    `PromptInstallResult.hotwords_state/hotwords_applied/hotwords_omitted` :191-193; `transcribe(audio, language=None,
    use_prompt=True)` :654-660; `_transcribe_locked` :698-726 = the production kwargs."
  gotcha: "transcribe() NEVER raises — returns EMPTY text on failure; treat >50 % empty finals in either arm as a model
    failure (exit 1), never as data. `install_initial_prompt(None, hotwords=None)` on a warm model ⇒ `_hotwords = None`
    (the OFF arm). Hints are fitted with the real tokenizer into the `_HINT_TOKEN_CAP` budget (:290) — report
    hotwords_omitted; omissions must be visible, not hidden. CRITICAL: this module imports nothing heavy at import, but
    `warmup()`/`transcribe()` build a CUDA WhisperModel — keep those calls on the run path only."

- file: tests/test_feed_audio.py
  why: The T1 offline harness pattern to REUSE for the latency lane ( paced feed → partials + final timestamps ).
  pattern: "import via importlib from tools/ (module import is light: heavy imports live in `_load_deps` :84-125).
    `_Collector` :165-180, `_feed_paced` :186-231, `_consume` :233-243, `_wait_for` :244-256, recorder construction
    :270-300 (`daemon.cfg_to_kwargs(cfg)` :275 → `daemon._filter_kwargs_to_signature` :287 → `AudioToTextRecorder(**filtered)`
    :293 with `use_microphone=False`, `no_log_file=True`), teardown :302-311 (shutdown() on a HELPER thread)."
  gotcha: "Five invariants (:19-40) are load-bearing: G-PACE (feed a slice, sleep its duration — VAD and partial cadence
    are wall-clock), G-ORDER (consume thread arms BEFORE the first feed), G-ABORT (abort() only from a helper thread —
    direct call deadlocks), G-SHUTDOWN (shutdown() on a helper thread; never abort() at teardown), G-TRAILING-SILENCE
    (~1.6 s of PACED zero slices after the clip). Mirror them exactly or the lane wedges."

- file: tests/make_test_audio.sh
  why: The fixture generator the item says to reuse (same voice, same format).
  pattern: "`synth_sentence` :65-69: espeak-ng (-v en-us -s 150) → sox (-r 16000 -c 1 -e signed-integer -b 16); constants
    :43-50; scratch dir + cleanup :59-62. Tools present on this box: /usr/bin/espeak-ng, /usr/bin/sox."
  gotcha: "The script is a bash program, not a library — re-implement the two commands verbatim in Python
    (subprocess, 60 s timeout each). espeak-ng is robotic; Whisper transcribes it imperfectly — that is WHY the OFF
    arm is the baseline. Format asserted: 16 kHz mono s16le (soxi)."

- file: tools/asr-lab/common.py  +  tools/asr-lab/README.md
  why: Lab conventions to follow and helpers to reuse.
  pattern: "`REPO` :27, `VOICE_DIR` :50 (name.wav + name.txt), `discover_wavs()` :53, `wav_duration` :70, `vram_mib()`
    :101-109, `norm_words` :111, `similarity` :116, `wer` :124. README 'Layout' bullet list + 'Run' block = where the
    one-line docs go. Lab rule: 'not shipped, not imported by the daemon'."
  gotcha: "`vram_mib()` uses a 10 s timeout and returns -1 on failure — reuse it for the environment line, but compute
    free/total with `--query-gpu=memory.used,memory.total` under `timeout=15` yourself. Do NOT import the lab's own
    `.venv`; the real model runs under the repo's `.venv` (the CUDA arms in the README do). If WhisperModel raises a
    shared-library error for libcublas/libcudnn, apply the README's CUDA_LIBS → LD_LIBRARY_PATH recipe; do not debug
    torch."

- file: config.toml  (read via voice_typing.config.VoiceTypingConfig)
  why: Model identity for the run — the evidence must be about the daemon's own model, not a lab-chosen one.
  pattern: "`[asr]` lite_model = \"small.en\" :37, device = \"cuda\" :39, compute_type = \"float16\" :40; no beam_size key
    → executor default 5. `VoiceTypingConfig` defaults at voice_typing/config.py:93 (`lite_model`), :187 (names)."
  gotcha: "config.toml is user-editable; read the effective config the way tests do (VoiceTypingConfig.from_toml_file
    or the dataclass default) and RECORD the values in the environment block. Device is forced to 'cuda' for the run;
    a CPU fallback is NOT evidence — NOT RUN instead."

- file: voice_typing/daemon.py  (reference only — do not modify, do not import for vocab)
  why: Proves the harness measures the shipped seam. `cfg_to_kwargs` :830; executor kwarg names :1004/:1048;
    `_resolve_vocab` :3611 (explicit `vocab` > adapter `vocabulary_profile` > saved selection); primer with hotwords
    :3788-3823; `_VocabSession` :1323-1336 (COUNTS/CODES ONLY — copy that discipline: never entries in the record).
  gotcha: "Importing daemon in the harness is allowed only on the run path (it is needed by `cfg_to_kwargs` /
    `_filter_kwargs_to_signature`). It must not happen at module import (hermetic-test law)."

- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/personal_vocabulary.md
  why: Contract for T11c: "run only when VRAM is free, under AGENTS.md timeouts; if not runnable, record NOT RUN with
    the reason — never fabricate a recognition benefit"; `_HINT_TOKEN_CAP = 96` is tuned only with T11c evidence.
  section: "Ambiguities resolved by default" (last bullet) + "External dependency facts".

- url: https://github.com/SYSTRAN/faster-whisper/blob/v1.2.1/faster_whisper/transcribe.py
  why: `WhisperModel.transcribe(..., hotwords=None)` (:296) and `get_prompt` (:1532-1570): hotword tokens are prepended
    on EVERY decode window and clipped to max_length//2−1 independently of the seed. Line numbers were verified in the
    installed 1.2.1 wheel (personal_vocabulary.md); the URL itself was not fetched in-session.
  critical: "Has no effect if prefix is not None" (:345) — voice_typing never passes prefix. Hints are SOFT: they bias the
    decoder toward the terms, which is exactly why 'unwanted substitutions' on confusable/unrelated sentences must be
    measured alongside term recall."

- docfile: AGENTS.md (repo root)
  why: Dual timeouts on every command; /tmp is RAM; bound every file; teardown scratch; never foreground the daemon.
  critical: "Real-model runs only under `timeout 600` with bash tool timeout ≥ 900; `voicectl` always under `timeout 30`;
    check GPU first with `timeout 15 nvidia-smi`."
```

### Current Codebase tree (relevant slice, verified at HEAD c1bb61f)

```bash
voice_typing/
├── vocabulary.py          # store + correct()  (T1.S1/S2)  — used by the harness
├── prompt_engine.py       # PromptedExecutor, hotwords on both lanes (T3.S1) — driven by the harness
├── daemon.py              # cfg_to_kwargs :830, _resolve_vocab :3611, primer :3788  — reference only
└── recorder_host.py       # prime carries hotwords :21-24 — reference only
tests/
├── make_test_audio.sh     # synth_sentence :65-69 (espeak-ng → sox 16k mono s16)
├── test_feed_audio.py     # T1 offline harness pattern (:160-400) — reused by the paced lane
├── test_vocabulary_*.py, test_daemon_vocab_*.py   # T11a/b hermetic evidence (untouched)
└── fixtures/editor_v1.json                      # READ-ONLY shared vectors (untouched)
tools/asr-lab/
├── README.md              # Layout + Run  ← one line added
├── common.py              # discover_wavs, vram_mib, norm_words, wer, similarity
├── adapters/whisper_poll.py  # lab bake-off (not used; different purpose)
├── voice/                 # name.wav + name.txt (+ .words.json) clips — auto-included when present
└── results/               # bake-off JSONs (gitignored)
plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/
├── P1M4T6S1/{PRP.md, research/}                 ← t11c_results.md lands here
└── architecture/                                 ← copy of the record when writable
```

### Desired codebase tree with files to be added and responsibility of file

```bash
tools/asr-lab/t11c_replay.py     # NEW — the harness (usage header, preflight, profile build, utterance set,
                                 #        synthesis, final + paced lanes, metrics, record writer, exit codes)
tests/test_t11c_replay.py        # NEW — hermetic tests (no torch/model/GPU)
tools/asr-lab/README.md          # MODIFIED — one Layout bullet + one Run line
plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T6S1/t11c_results.md            # OUTPUT of the run
plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/t11c_results.md         # copy (when writable)
# NOTHING under voice_typing/, integrations/, tests/fixtures/, README.md (root), tasks.json, prd_snapshot.md
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL (AGENTS.md): /tmp is a RAM tmpfs. Scratch = ONE tempfile.mkdtemp(prefix="t11c-") holding the XDG store
#   (a few KB) and the synthesized WAVs (32 KB/s × ~4 s × ≤ 40 ≈ ≤ 5 MB). Remove it in a `finally` + atexit; never
#   write any other file; no `>> log` loops anywhere.
# CRITICAL: the ONLY file the script writes outside scratch is the record (≤ 300 lines; cells truncated).
# CRITICAL (BUG-006 lesson): tests/test_t11c_replay.py runs inside the whole-directory pytest sweep, where an
#   in-process torch import makes test_native_editor_harness's 'torch must never load' assertion fail. Therefore the
#   harness must import torch/ctranslate2/faster_whisper/RealtimeSTT/prompt_engine/daemon ONLY inside the run path
#   (after the GPU preflight), and the test pins that with a sys.modules assertion.
# CRITICAL: PromptedExecutor.transcribe NEVER raises — empty text on failure. >50 % empty finals in an arm ⇒ exit 1.
# CRITICAL: T1 invariants G-PACE / G-ORDER / G-ABORT / G-SHUTDOWN / G-TRAILING-SILENCE (tests/test_feed_audio.py:19-40).
#   Skipping the paced sleep or calling recorder.abort()/shutdown() from the main thread WEDGES the run; a 124 from the
#   outer timeout means "wedged" — clean up per AGENTS.md, do not blindly retry.
# CRITICAL: runtime budget. Paced lane ≈ clip duration + 1.6 s trailing silence + ≤1.5 s final per utterance per arm;
#   12 utterances × 2 arms ≈ 3.5 min + cold cuDNN/model load (minutes on a cold cache) ⇒ fits `timeout 600`. Defaults
#   stay at 12; > 16 utterances risks the budget and is refused unless `--max-utterances` is given explicitly.
# CRITICAL: never pass a pre-joined hotword string; the API takes list[str] and fits with the real tokenizer
#   (`_fit_hotwords`, LEADING-SPACE form). Record hotwords_applied / hotwords_omitted (counts only).
# CRITICAL: hints are measured on the RAW hypothesis. `correct()` is never called by the harness; the profile has
#   rules == [] (asserted); the record says "corrections: disabled (rules=0)". The alias→spelling confirmation is T11b.
# CRITICAL: exit contract — 0 ran, 3 NOT RUN (gpu_busy | cuda_unavailable), 1 harness/model failure, 2 argparse usage.
#   The implementing agent treats 3 as a VALID outcome of the real run, not as a failure to retry.
# CRITICAL: `--dry-run` BYPASSES the preflight (the single documented exception): no nvidia-smi call, no heavy import,
#   no record — it prints the utterance table and exits 0 on a busy-GPU or GPU-less box. The hermetic test pins this
#   with an EMPTY PATH, so any nvidia-smi call would turn the dry run into NOT RUN and fail the test.
# CRITICAL: the script never stops/kills anything to free VRAM. The daemon unit is `active` on this box by default;
#   `strata` (an unrelated app) held 9.4 GiB at research time. Freeing VRAM is the operator's decision.
# CRITICAL: metrics need normalized n-gram matching (casefold; non-alnum → space) — "faster-whisper" may be heard as
#   "faster whisper"; whole-word boundaries only (mirror vocabulary._is_word_char :512 semantics), never substrings
#   ("systemd" must not match inside "ecosystemd"… and "tmux" must not match "tmuxinator").
# CRITICAL: P1.M4.T5.S2 is being implemented in parallel under integrations/pi/* — do not touch that tree.
```

## Implementation Blueprint

### Data models and structure

```python
# tools/asr-lab/t11c_replay.py — module-level (stdlib only: argparse, json, os, subprocess, sys, tempfile, time,
#                                   dataclasses, statistics, pathlib, importlib.util, atexit, shutil, math, re)
DEFAULT_TERMS: tuple[str, ...] = (           # PINNED domain terms — owner may swap via --terms-file (one per line)
    "Hyprland", "Wayland", "PipeWire", "WirePlumber", "ydotool", "Neovim",
    "voicectl", "tmux", "systemd", "faster-whisper", "RealtimeSTT", "WhisperX",
)

@dataclass(frozen=True)
class Utterance:
    uid: str            # "d01" | "c01" | "u01" | "v-<clipname>"
    category: str       # "domain" | "confusable" | "unrelated"
    text: str           # reference transcript
    terms: tuple[str, ...]   # DERIVED: profile terms present in `text` (normalized n-gram match)
    source: str         # "tts" | "voice:<name>"

@dataclass
class ArmResult:        # one utterance × one arm
    arm: str            # "off" | "on"
    final: str          # RAW hypothesis (never corrected)
    decode_ms: float | None          # final lane
    first_partial_s: float | None    # paced lane: first partial − speech onset
    final_lag_s: float | None        # paced lane: final callback − last speech sample
    partial_churn: int | None        # paced lane: number of distinct partial texts

@dataclass
class CategoryStats:    # per category × arm — the numbers in the record
    n: int; term_recall: float | None; wer: float | None; unwanted_subs: int
    decode_ms_med: float | None; first_partial_med: float | None; final_lag_med: float | None; final_lag_p95: float | None

# Pinned utterance texts (PINNED like make_test_audio.sh's canonical strings; do NOT "fix" them to chase scores)
PINNED_UTTERANCES: tuple[tuple[str, str], ...] = (   # (category, text)
    ("domain",     "I restarted PipeWire and WirePlumber after the Hyprland update."),
    ("domain",     "Open the config in Neovim and then reload systemd."),
    ("domain",     "The voicectl status command talks to the daemon over a unix socket."),
    ("domain",     "faster-whisper runs on CUDA next to RealtimeSTT."),
    ("domain",     "WhisperX misread the pause, so we switched the decode lane."),
    ("domain",     "Wayland clients attach to the compositor, and tmux runs inside the terminal."),
    ("confusable", "We hiked across the highland hills in the rain."),                 # highland ≈ Hyprland
    ("confusable", "The new vim plugin broke after the update."),                       # new vim ≈ Neovim
    ("confusable", "Why do tools break whenever I change the keyboard layout?"),        # why-do-tool ≈ ydotool
    ("unrelated",  "Please pick up bread, milk, and apples on your way home."),
    ("unrelated",  "The committee will meet on Thursday to discuss the budget."),
    ("unrelated",  "She painted the fence grey before the winter arrived."),
)
```

**Metric definitions (deterministic; implement as pure functions so the hermetic test can pin them):**

- `norm_tokens(text) -> list[str]`: `casefold()`, every non-alphanumeric run → one space, split.
- `count_ngram(tokens, needle) -> int`: occurrences of the token sequence `needle` in `tokens`.
- `terms_in(text, terms) -> tuple[str, ...]`: terms whose normalized token sequence occurs in `norm_tokens(text)`.
- **term recall** (per category × arm): over all term occurrences in the references, the fraction whose n-gram occurs in
  the hypothesis at least as many times as in the reference. `None` when the category has no term occurrences
  (confusable/unrelated) — rendered `—`.
- **unwanted substitutions** (per category × arm): number of term occurrences in the hypothesis that have NO matching
  occurrence in the reference (confusable sentences: reference has "highland", hypothesis says "Hyprland" ⇒ 1;
  unrelated sentences: any term in the hypothesis ⇒ 1 each). Reported as counts, never folded into recall.
- **WER**: `common.wer(hyp, ref)`; similarity `common.similarity(hyp, ref)` (both exist in tools/asr-lab/common.py).
- **decode ms** (final lane): `perf_counter()` around `PromptedExecutor.transcribe`, median per category × arm.
- **first-partial latency** (paced lane): first partial timestamp − speech onset (first fed slice whose mean |sample|
  > 200). T1 bar: < 1.5 s.
- **final latency** (paced lane): final callback timestamp − last speech sample (end of the last non-silent slice).
  T1 bar (criterion e): ≤ 1.5 s. Report median and p95.
- **partial churn** (paced lane): count of distinct partial texts per utterance (median per arm) — a hint-induced rise
  here is "revision churn" and belongs in the record next to latency.
- **Auto-verdict** (text, conservative, computed not judged):
  `BENEFIT` iff domain term recall(on) − domain term recall(off) ≥ +0.10 AND unwanted substitutions(on) ≤
  unwanted substitutions(off) + 1 across ALL categories AND final-lag median(on) ≤ max(1.25 × median(off),
  median(off) + 0.25 s); `HARMFUL` iff unwanted substitutions(on) > unwanted substitutions(off) + 1 OR final-lag
  median(on) exceeds that bound; otherwise `NO MEASUREABLE BENEFIT`. Always followed by the caveats:
  "synthetic espeak voice unless `voice:` clips were included", "n = N utterances", "corrections disabled —
  alias→spelling is T11b evidence", "evidence for the PRD owner's judgement, not an automatic pass".

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: CREATE tools/asr-lab/t11c_replay.py — skeleton, usage header, CLI, preflight, exit codes
  - IMPLEMENT: [Mode A] usage header (docstring): purpose, PRD §4.11 T11c / acceptance #15, usage, options
    (--out DIR default plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T6S1, --copy-to DIR default
    …/architecture, --min-free-mib 3072, --max-utterances 12 (cap 40), --lane both|paced|final, --terms-file,
    --scratch-root DIR default $TMPDIR, --dry-run), exit codes, runtime budget, "never stop the daemon for this",
    and the `--dry-run` exception (bypasses the GPU preflight: no nvidia-smi, no model, no record, exit 0).
  - IMPLEMENT: preflight(): subprocess nvidia-smi --query-gpu=name,memory.used,memory.total,utilization.gpu
    --format=csv,noheader,nounits under timeout=15; compute free; NOT RUN on failure (cuda_unavailable) or
    free < min (gpu_busy; include up to 5 top consumers by name from --query-compute-apps=process_name,used_memory).
  - IMPLEMENT: main() order: parse args → if --dry-run: build_profile + build_utterances (no synthesis), print the
    utterance table (uid, category, source, derived terms, reference) and exit 0 — BEFORE preflight(); no nvidia-smi
    call, no heavy import, no record written. Otherwise: preflight() → NOT RUN record + exit 3, or the real run.
  - IMPLEMENT: write_record(path, copy_to, blocks) — bounded Markdown; copy wrapped in try/except OSError → print
    "not copied: …"; exit code mapping (0 / 3 / 1; argparse keeps its default 2).
  - IMPLEMENT: scratch = tempfile.mkdtemp(prefix="t11c-", dir=args.scratch_root); atexit + finally shutil.rmtree.
  - NAMING: snake_case module; functions preflight, build_profile, build_utterances, synthesize, run_final_lane,
    run_paced_lane, metrics (norm_tokens, count_ngram, terms_in, term_recall, unwanted_substitutions), verdict,
    render_record, main.
  - PLACEMENT: tools/asr-lab/t11c_replay.py
  - HEAVY-IMPORT LAW: no torch/ctranslate2/faster_whisper/RealtimeSTT/prompt_engine/daemon at module level.

Task 2: IMPLEMENT profile build + utterance set + synthesis (still stdlib-only besides voice_typing.vocabulary)
  - IMPLEMENT: build_profile(scratch, terms) → `from voice_typing.vocabulary import store_path, VocabularyStore`;
    st = VocabularyStore(store_path(xdg_config_home=<scratch>/xdg)); st.add(term, profile="t11c") for each;
    on = st.effective("t11c"); off = st.effective("off"); ASSERT on.hints == list(terms) and on.rules == []
    and off.hints == [] and off.rules == []. Return (on.hints, counts).
  - IMPLEMENT: build_utterances(terms, max_n, voice_dir) — PINNED_UTTERANCES + discover_wavs() clips (category
    "domain" if terms_in(ref) else "unrelated"); derive `terms`; truncate category-balanced (domain, confusable,
    unrelated round-robin) to max_n (ValueError → exit 64-style message? NO: argparse.error → 2).
  - IMPLEMENT: synthesize(scratch, utterances) — espeak-ng → sox exactly as make_test_audio.sh:65-69; verify with
    `soxi -D` (wav_duration) and assert 16000 Hz mono s16 via soundfile on the run path only; skip synthesis in --dry-run.
  - DEPENDENCIES: Task 1.

Task 3: IMPLEMENT the two lanes on the real decode path (run path only)
  - IMPLEMENT: run_final_lane(utt, executor, hints, lang): for arm in ("off","on"): res = executor.install_initial_prompt(
    None, hotwords=hints if arm=="on" else None); assert res.hotwords_state in ("applied","none"); text =
    executor.transcribe(audio_f32, language=lang, use_prompt=False).text; decode_ms. Model built once via
    executor.warmup() BEFORE the loop (not timed).
  - IMPLEMENT: run_paced_lane(rec, executor, utt, hints, lang, helpers): install hints for the arm; consume thread
    (helpers._consume), feed with helpers._feed_paced (paced + 1.6 s zero slices), wait final with helpers._wait_for
    (timeout 90 s per utterance → exit 1 "wedged"), then helper-thread abort + join as the fixture does.
  - IMPLEMENT: recorder construction copied from tests/test_feed_audio.py:270-300 with
    `filtered["realtime_transcription_executor"] = executor` and `transcription_executor` too when declared; ONE
    recorder for the whole run; teardown = shutdown() on a helper thread (:302-311).
  - ORDER: per utterance: final(off), final(on), paced(off), paced(on) — same WAV bytes; warm-up utterance before
    timing (first clip, discarded). Interleave arms per utterance so thermal/clock drift hits both arms equally.
  - DEPENDENCIES: Tasks 1-2; lazy imports of tests/test_feed_audio.py (importlib), voice_typing.prompt_engine,
    voice_typing.daemon (cfg_to_kwargs), RealtimeSTT, soundfile inside this function.
  - FAILURE: >50 % empty finals in an arm → exit 1 with the last warning; hotwords_state == "unavailable" → exit 1
    (the evidence cannot be produced on this model).

Task 4: IMPLEMENT metrics + verdict + record renderer
  - IMPLEMENT: the pure functions and definitions in "Data models"; render_record(env, fit, stats, rows, verdict)
    ≤ 300 lines: Status / Environment / Profile & hint fit / Corrections: disabled (rules=0) / Utterance set /
    per-category × arm table / per-utterance table (finals truncated to 60 chars, profile entries never printed for
    voice: clips — show term hit booleans only) / Verdict + caveats / "Unverified environment" line when any
    environment probe failed (PRD: "Record unverified environments as such").
  - DEPENDENCIES: Tasks 1-3.

Task 5: CREATE tests/test_t11c_replay.py — hermetic (NO torch, NO model, NO GPU needed)
  - IMPLEMENT (import the script with importlib.util.spec_from_file_location):
    a) test_module_import_is_light: after exec_module, no sys.modules key startswith torch/ctranslate2/faster_whisper/
       RealtimeSTT and neither voice_typing.prompt_engine nor voice_typing.daemon loaded.
    b) test_help_exits_zero: subprocess `.venv/bin/python tools/asr-lab/t11c_replay.py --help` → 0, "Usage" in stdout.
    c) test_forced_not_run_writes_record_and_cleans_scratch: `--min-free-mib 999999 --scratch-root <tmp> --out <tmp>`
       → exit 3 (or 3 with reason cuda_unavailable when nvidia-smi is absent); record contains "Status: NOT RUN" and
       "reason:"; `<tmp>` contains no `t11c-*` dir afterwards.
    d) test_dry_run_bypasses_preflight: run `--dry-run --scratch-root <tmp> --out <tmp>` with NO VRAM flag and with
       PATH set to an EMPTY temp dir (so any `nvidia-smi` call would fail) → exit 0, the utterance table is printed
       (uid/category/source/derived terms per row), no `t11c_results.md` is written, no `t11c-*` scratch is left, and
       no heavy module was imported (run through a `-c` wrapper that execs the script then asserts sys.modules).
       This test FAILS if the dry run calls nvidia-smi (it would turn into NOT RUN / exit 3) or writes a record.
    e) test_profile_has_terms_and_no_rules: build_profile in a tmp scratch → hints == terms, rules == [].
    f) test_metrics: term_recall / unwanted_substitutions / terms_in on toy cases — "highland"→"Hyprland" counts as
       1 unwanted sub and 0 recall; "faster whisper" matches "faster-whisper"; substring "tmux" in "tmuxinator" does
       NOT match; case-insensitive.
    g) test_verdict_rules: three synthetic stats → BENEFIT / NO MEASUREABLE BENEFIT / HARMFUL.
  - FOLLOW pattern: tests/test_voicectl_vocab.py / tests/test_status_script.py (subprocess + tmp_path style;
    `timeout` is NOT needed inside pytest for these hermetic cases — they never touch the GPU or model).
  - PLACEMENT: tests/test_t11c_replay.py

Task 6: DOCS — tools/asr-lab/README.md (one Layout bullet + one Run line)
  - ADD under "## Layout": "`t11c_replay.py` — PRD §4.11 T11c replay on the daemon's own model: hotword hints off vs
    on with corrections disabled; writes `t11c_results.md` (NOT RUN + reason when the GPU is busy)."
  - ADD under "## Run": `timeout 600 ../../.venv/bin/python t11c_replay.py   # T11c evidence (exit 3 = NOT RUN)`.
  - DO NOT touch README.md at repo root (P1.M5.T1.S1 owns the changeset docs).

Task 7: RUN — the real invocation (only after `timeout 15 nvidia-smi` shows free VRAM ≥ 3072 MiB)
  - RUN: `timeout 600 .venv/bin/python tools/asr-lab/t11c_replay.py` (bash tool timeout 900) from repo root.
  - IF exit 3: the NOT RUN record is the deliverable — report it; do NOT free VRAM by killing processes or stopping the
    daemon (not ours to kill). IF exit 124: wedged — AGENTS.md cleanup, inspect, fix the harness, re-run once.
  - VERIFY: the record exists at both output paths (or the copy was refused with a printed reason).
```

### Implementation Patterns & Key Details

```python
# PREFLIGHT — the ONLY thing that runs before any heavy import. Bounded, never blocks.
def preflight(min_free_mib: int) -> tuple[bool, dict]:
    try:  # AGENTS.md: nvidia-smi always under a timeout
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=15)
        name, used, total, util = [p.strip() for p in out.stdout.strip().splitlines()[0].split(",")]
    except Exception as exc:
        return False, {"reason": "cuda_unavailable", "detail": f"nvidia-smi failed: {exc!r}"}
    free = int(total) - int(used)
    env = {"gpu": name, "used_mib": int(used), "total_mib": int(total), "free_mib": free, "util_pct": int(util)}
    if free < min_free_mib:
        env["reason"] = "gpu_busy"; env["top_consumers"] = top_vram_consumers(5)   # names only
        return False, env
    return True, env

# DRY RUN — evaluated BEFORE preflight(): table only, exit 0, no nvidia-smi, no record (works on a busy/GPU-less box)
# OFF vs ON — the in-process seam the daemon's primer drives (recorder_host.py:21-24); same model, same audio.
res_on  = executor.install_initial_prompt(None, hotwords=hints)      # PromptInstallResult: state "applied", counts
res_off = executor.install_initial_prompt(None, hotwords=None)       # → executor._hotwords = None ("none")
assert res_on.hotwords_state == "applied", res_on.hotwords_state     # "unavailable" ⇒ exit 1: no evidence possible
text = executor.transcribe(audio_f32, language=lang, use_prompt=False).text   # RAW; correct() is NEVER called

# PACED LANE — mirror the T1 fixture (tests/test_feed_audio.py:260-311) with OUR executor installed
kwargs   = daemon.cfg_to_kwargs(cfg)
filtered = daemon._filter_kwargs_to_signature(kwargs, AudioToTextRecorder)
filtered["realtime_transcription_executor"] = executor           # 1.0.2 declares it (daemon.py:1004)
if "transcription_executor" in inspect.signature(AudioToTextRecorder.__init__).parameters:
    filtered["transcription_executor"] = executor
rec = AudioToTextRecorder(**filtered)                               # use_microphone=False, no_log_file=True
# per utterance: consume thread FIRST (G-ORDER) → _feed_paced (G-PACE + 1.6 s zero slices) → wait final →
#               helper-thread abort + join; at the end shutdown() on a helper thread (G-SHUTDOWN), never abort().

# METRIC LAW — whole-word, normalized, never substrings; recall and unwanted substitutions are separate numbers
def terms_in(text: str, terms: tuple[str, ...]) -> tuple[str, ...]:
    toks = norm_tokens(text)
    return tuple(t for t in terms if count_ngram(toks, norm_tokens(t)) > 0)
# "We hiked across the highland hills" → hyp "Hyprland": term_recall None (no term in ref), unwanted_subs +1.

# RECORD — bounded by construction
lines = render_record(...)                 # ≤ 300 lines; finals truncated to 60 chars; no profile entries for voice: clips
path.write_text("\n".join(lines) + "\n")   # --out; then copy to --copy-to inside try/except OSError
```

### Integration Points

```yaml
CONFIG:
  - read: voice_typing.config.VoiceTypingConfig (config.toml [asr]: lite_model, compute_type, language) — recorded, not changed
  - add to: nothing (no new keys; no env vars). Device is forced to "cuda" on the run path.
SCRATCH:
  - tempfile.mkdtemp(prefix="t11c-", dir=--scratch-root) under /tmp (RAM): XDG store + synthesized WAVs (≤ ~5 MB)
  - teardown: atexit + finally shutil.rmtree; verified by test (c)
OUTPUT:
  - plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T6S1/t11c_results.md   (--out)
  - plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/t11c_results.md (--copy-to; best effort)
DOCS:
  - tools/asr-lab/README.md (Layout bullet + Run line only)
DAEMON:
  - none — the harness never opens the control socket, the mic, or a typing backend; it does not need the daemon up
```

## Validation Loop

### Level 1: Syntax & Style (Immediate Feedback)

```bash
# The repo has no ruff/mypy config for tools/asr-lab; the project's Python style is enforced by review + py_compile.
timeout 60 .venv/bin/python -m py_compile tools/asr-lab/t11c_replay.py tests/test_t11c_replay.py   # bash 90
timeout 30 .venv/bin/python tools/asr-lab/t11c_replay.py --help                                    # bash 40; exit 0, usage printed
# Heavy-import law (BUG-006 lesson) — must print "clean":
timeout 60 .venv/bin/python -c "import sys, importlib.util as u; s=u.spec_from_file_location('t','tools/asr-lab/t11c_replay.py'); m=u.module_from_spec(s); s.loader.exec_module(m); bad=[k for k in sys.modules if k.split('.')[0] in ('torch','ctranslate2','faster_whisper','RealtimeSTT') or k in ('voice_typing.prompt_engine','voice_typing.daemon')]; assert not bad, bad; print('clean')"   # bash 90
# Expected: zero errors, "clean". Fix before proceeding.
```

### Level 2: Unit Tests (Component Validation) — hermetic, no GPU

```bash
timeout 60 .venv/bin/python -m pytest tests/test_t11c_replay.py -q            # bash 90 — must be green
timeout 60 .venv/bin/python -m pytest tests/test_t11c_replay.py -q -p no:cacheprovider   # if .pytest_cache is unwanted
# Expected: all pass on a CPU-only box too (NOT RUN path is exercised with --min-free-mib 999999 / absent nvidia-smi).
```

### Level 3: Integration Testing (the real run — only when VRAM is free)

```bash
# 0) GPU preflight (AGENTS.md): free VRAM must be ≥ 3072 MiB (used+total) — at research time it was ~574 MiB free.
timeout 15 nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader                # bash 30
# 1) Forced NOT RUN check (no model load, < 5 s) — proves the busy-GPU path end to end:
timeout 120 .venv/bin/python tools/asr-lab/t11c_replay.py --min-free-mib 999999 --out /tmp/t11c-forced.md --scratch-root /tmp   # bash 150 → exit 3
grep -n 'Status: NOT RUN\|reason:' /tmp/t11c-forced.md | head -3 ; rm -f /tmp/t11c-forced.md ; ls /tmp | grep -c '^t11c-'   # → 0
# 2) Dry run (bypasses the GPU preflight — no nvidia-smi, no model, no record; exits 0 even on this busy GPU):
timeout 60 .venv/bin/python tools/asr-lab/t11c_replay.py --dry-run                                 # bash 90
# 3) THE run — the deliverable. Exit 0 (RAN) or 3 (NOT RUN) are both valid; 124 = wedged (AGENTS.md cleanup).
timeout 600 .venv/bin/python tools/asr-lab/t11c_replay.py                                          # bash 900
# 4) Verify the outputs:
test -s plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T6S1/t11c_results.md && grep -n '^Status:' plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T6S1/t11c_results.md
wc -l plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T6S1/t11c_results.md                            # ≤ 300
test -s plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/t11c_results.md || echo "copy refused (must have been printed by the run)"
ls /tmp | grep -c '^t11c-'                                                                                # → 0 (scratch torn down)
# Expected: Status RUN with both arms for every utterance, or NOT RUN with reason; never exit 1; never leftover scratch.
```

### Level 4: Creative & Domain-Specific Validation

```bash
# Honesty checks on the record and the script:
grep -n -i 'instead_of\|correct(' tools/asr-lab/t11c_replay.py        # ONLY the prohibition/assertion — no call on hypotheses
grep -n 'rules == \[\]\|rules=0\|corrections: disabled' tools/asr-lab/t11c_replay.py   # the law is present
grep -c 'hotwords_applied\|hotwords_omitted' plan/.../P1M4T6S1/t11c_results.md           # fit counts reported (≥ 1 line)
grep -n -i 'verdict' plan/.../P1M4T6S1/t11c_results.md | head -2                          # verdict + caveats present
# Latency targets reported against the T1 bars (not new bars):
grep -n -i '1.5 s\|first.partial\|final lag' plan/.../P1M4T6S1/t11c_results.md | head -6
# Scope guard — nothing else changed:
git status --porcelain      # exactly: tools/asr-lab/t11c_replay.py, tools/asr-lab/README.md, tests/test_t11c_replay.py,
                             # plan/…/P1M4T6S1/t11c_results.md (+ research/), plan/…/architecture/t11c_results.md
# Optional regression (we changed nothing under voice_typing/, so this is a sanity check only):
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no       # bash 560 — expect 292 passed / 0 failed
```

## Final Validation Checklist

### Technical Validation
- [ ] `py_compile` clean; `--help` exits 0 with the [Mode A] header; heavy-import law prints `clean`.
- [ ] `tests/test_t11c_replay.py` green under `timeout 60` (hermetic; passes without a GPU).
- [ ] The real invocation under `timeout 600` (bash 900) exited 0 or 3; record present, ≤ 300 lines; copy present or refusal printed.
- [ ] No scratch under `/tmp` after any invocation; the only files written are the record(s).
- [ ] No command run without BOTH timeouts; no daemon spawned; `voicectl` never needed (and if ever used, under `timeout 30`).

### Feature Validation
- [ ] Record reports term recall, unwanted substitutions, and partial/final latency SEPARATELY, per category, per arm.
- [ ] ON arm: `hotwords_state == "applied"`, applied/omitted counts recorded; OFF arm: `hotwords_applied == 0`.
- [ ] Corrections disabled and stated (`rules == []` asserted; `correct()` never applied to a hypothesis).
- [ ] NOT RUN path produces a concrete reason (gpu_busy with MiB numbers + consumers, or cuda_unavailable).
- [ ] Verdict is computed by the stated rule and carries the caveats (synthetic voice, n, T11b boundary, owner's judgement).
- [ ] "Unverified environment" line present whenever an environment probe (driver, wheel version) failed.

### Code Quality Validation
- [ ] Lab conventions followed (tools/asr-lab/README: not shipped, never imported by the daemon; CLI usage header style of `adapters/whisper_poll.py:4`).
- [ ] Pinned strings/constants are marked PINNED with the "do not chase scores" note (mirrors make_test_audio.sh:19-21).
- [ ] No new dependencies (soundfile/RealtimeSTT/numpy are already in the daemon venv); no lab `.venv` usage.
- [ ] Nothing under `voice_typing/`, `integrations/`, `tests/fixtures/`, root README.md, tasks.json, prd_snapshot.md modified.

### Documentation & Deployment
- [ ] tools/asr-lab/README.md gained exactly one Layout bullet and one Run line.
- [ ] Usage header documents exit codes, the VRAM threshold, the runtime budget, "never stop the daemon for this",
      and the `--dry-run` preflight bypass.

---

## Anti-Patterns to Avoid

- ❌ Don't count `--instead-of` corrections as recognition, and don't add a "with corrections" arm to this harness —
  that is T11b's deterministic evidence and the PRD forbids counting it here.
- ❌ Don't run the model on CPU "just to get numbers", don't lower `--min-free-mib` to force a run, and don't kill
  `strata`/chrome or stop the `voice-typing` unit to free VRAM. NOT RUN is the correct outcome on a busy GPU.
- ❌ Don't run the daemon, `voice-typing-daemon`, `tests/test_idle_and_gpu.sh` or `tests/e2e_virtual_mic.sh` for this item.
- ❌ Don't import torch/RealtimeSTT/prompt_engine/daemon at module level — a hermetic test that pollutes the pytest
  process re-opens BUG-006 in the whole-directory sweep.
- ❌ Don't write unbounded logs under /tmp, don't skip the scratch `finally`/atexit teardown, don't `>>` in a loop.
- ❌ Don't call `recorder.abort()`/`shutdown()` from the main thread or feed without the paced sleep (G-PACE/G-ABORT/
  G-SHUTDOWN) — that is how the T1 lane wedges.
- ❌ Don't "fix" the pinned utterance texts or the term list to improve the verdict; swap them deliberately via
  `--terms-file`/a reviewed commit and record the change.
- ❌ Don't let `PromptedExecutor.transcribe`'s empty-on-failure results pass as data; don't continue when
  `hotwords_state == "unavailable"`.
- ❌ Don't touch `integrations/pi/*` (P1.M4.T5.S2 in flight), the shared `tests/fixtures/editor_v1.json`, or root README.md.

---

**Confidence Score**: 8/10 — the seams, line references, fixtures and exit contract are verified at HEAD; the two
residual risks are environmental (the GPU may stay busy → NOT RUN, which is a valid deliverable) and the cold-start
runtime margin (default 12 utterances keeps the paced lane inside `timeout 600`; a 124 is a wedge signal, not a reason
to raise the timeout).

# External dependencies and tooling — round 010

Verified on this machine 2026-12-16 (read-only probes only; nothing installed or changed).

## Runtime stack (unchanged by this delta)

- Python 3.12 in `.venv` (project `requires-python >=3.12,<3.13`); `uv` at `/home/dustin/.local/bin/uv`.
- `pyproject.toml` deps: `realtimestt[faster-whisper,silero-vad]`, `nvidia-cublas-cu12`, `nvidia-cudnn-cu12==9.*`,
  `huggingface_hub`, `evdev`. Dev group: `pytest>=9.1.1`.
- faster-whisper `hotwords=` is the hint mechanism; `PromptedExecutor._supports_hotwords`
  (`voice_typing/prompt_engine.py:270`) probes the bound `transcribe` by parameter name or `**kwargs`, so a
  model/CTranslate2 build without hotword support degrades to `hotwords_state='unavailable'` (dictation and
  explicit corrections keep working).
- Vocabulary store needs only the stdlib (`json`, `fcntl`, `tempfile`, `pathlib`).

## Editor adapter toolchain

| Tool | Version on this machine | Used by |
|---|---|---|
| Node | v24.22.0 | `integrations/pi` (`node --test`, `tsc --noEmit`); CI leg 3 |
| TypeScript / @types/node | in `integrations/pi/node_modules` (installed) | Pi typecheck |
| Pi peer deps | `@earendil-works/pi-coding-agent` 1.7.0, `@earendil-works/pi-tui` 1.7.0 | Pi adapter |
| Neovim | v0.12.6 | Neovim adapter tests; CI leg 2 (PTY journey) |
| LuaJIT | `/usr/bin/luajit` | `integrations/neovim/tests/run.sh` |

## Lint

- No `ruff.toml`/`[tool.ruff]` in the repo; a `.ruff_cache/` exists at the root, so ruff has been run ad hoc.
  The last validation reported "29 pyflakes findings in tests/ and tools/asr-lab/" (BUG-004) and `62ac79a`
  claims the fix — unverified. P1.M1.T1.S2 picks the invocation documented in README/CI, else
  `uvx ruff check --select F`.

## CI (`.github/workflows/native-editor-hermetic.yml`)

Job `native-editor-hermetic`, 20-minute timeout, three legs, gate = "0 skipped and the exact pass counts":

1. raw tokenizer regression — `tests/test_prompt_engine.py -k raw_hf`
2. real Neovim PTY journey vs the production ControlServer — `VT_NVIM_PTY=1 tests/test_native_editor_journeys.py -k neovim`
3. real Pi client over `node:net` vs the production ControlServer — `VT_PI_NET=1 tests/test_native_editor_journeys.py -k pi_net_client`

All hermetic: private sockets, no mic/GPU/systemd/clipboard; `norecursedirs` keeps `tools/` lab suites out of
every pytest run.

## GPU-gated evidence (T11c)

- `tools/asr-lab/t11c_replay.py`: `timeout 600` budget; default `--min-free-mib 3072`; exit 3 = NOT RUN.
- Speech clips: `tools/asr-lab/voice/{jargon,natural,noisy,pauses}.wav` (+ `.words.json`, `jargon.txt`).
- Scratch: one bounded `mkdtemp(prefix="t11c-")` under `$TMPDIR`/`/tmp` — a RAM-backed 32 GB tmpfs here, so
  every scratch file an agent writes under `/tmp` spends main memory; cap it and remove it on exit.
- Operator-owned constraint: the GPU may be held by unrelated processes (at research time `strata --serve`,
  ~9.4 GiB). Freeing VRAM is the operator's decision; agents never kill for it.

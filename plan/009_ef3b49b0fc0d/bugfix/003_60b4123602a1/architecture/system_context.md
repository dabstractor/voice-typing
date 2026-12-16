# System context — bug-fix round 003 (hunt on 5c03d9d, HEAD e0559c8 adds only the report)

Repo: `/home/dustin/projects/voice-typing` — CUDA faster-whisper daemon (foreground, never exits) + control socket + live mic.
Stdlib-only daemon code (`voice_typing/`), `uv`/`.venv`. Follow `AGENTS.md` (root) for EVERY command: inner `timeout` + outer
bash-tool timeout; never run the daemon in the foreground; `voicectl` always under `timeout 30`; `/tmp` is RAM.

## Layout (confirmed)
- `voice_typing/daemon.py` (6016 lines): `VoiceTypingDaemon` + `ControlServer` (`_dispatch` :5456, JSON lines). Arm seam
  `_start_fenced(seed, *, streaming, timeout=_START_DEADLINE_S, reject_busy, native_tok)` :3389; seed install via
  `host.prime_prompt(seed, timeout=min(_PRIME_BUDGET_S, remaining))` :3445-3453 (confirmed IPC ack); first-accepted-final
  handoff `_handoff_context_prompt` :2852-2902 (`host.set_prompt(rolling_context_prompt(...))`, fire-and-forget).
  `cancel()` :2968-3022; `status_snapshot()` :4736 (additive keys by convention); `on_final` :1993 (acceptance point
  `cleaned = textproc.clean(...)` :2152); `_on_partial` :2579; `_native_on_final` :3705 (clean :3735).
- `voice_typing/prompt_engine.py`: `PromptedExecutor` — `set_prompt` :410, `install_initial_prompt(text) -> PromptInstallResult`
  :426 (counts only, never text), `prompt_token_budget(model)` :~193 (448//2-1 = 223 on the installed faster-whisper),
  `fit_initial_prompt` :263, `trim_prompt` :111, `rolling_context_prompt` :128; the ONE `model.transcribe(...)` call is
  `_transcribe_locked` :601-624 (`initial_prompt=self._prompt if use_prompt else None`, `condition_on_previous_text=False`).
- `voice_typing/recorder_host.py`: `set_prompt` :519 (queue put `("prompt", {"text": ...})`), `prime_prompt(text, *, timeout)
  -> PrimeResult` :533 (token/generation-fenced ack), child relay `install_initial_prompt` ~:1556-1593.
- `voice_typing/streaming.py`: `StreamingOutput` :195 (`_tail` :254, `on_partial` :589, `commit` :781, `pending_tail_len` :329,
  `reset_after_cancel` :334-356, `_safe_backspace` :988-1015).
- `voice_typing/ctl.py` (986 lines): `voicectl`. `_COMMANDS` :107, `_ALIASES` :134, `_EX_USAGE` :151, `send_command` :443,
  `_send_command_with_loading_hint(socket_path, cmd, extra=...)` :521-544, `_build_parser` :611-682 (positionals `cmd`, `id`
  both `nargs="?"`), `_HOTKEY_HINTS` :698-705, `_hotkey_nvim` :708-741, `main` :744 (`parse_args` :773, 64s :779-815,
  hotkey :817-830, exit 2 :833-839/:907-911). Help epilog documents subcommands.
- `voice_typing/focus.py` (323 lines): see `focus_router.md`.
- `voice_typing/typing_backends.py`: `make_backend` :332-360, `TmuxBackend` :260-329, `YdotoolBackend`, `_WtypeWithFallback`.
- `voice_typing/config.py`: `OutputConfig` :245-327, XDG config path resolver :708-709 (pattern for a new XDG dir).
- `voice_typing/feedback.py`: atomic write pattern `tempfile.mkstemp(dir=<target dir>) + os.replace` :336-352 (reuse).
- `voice_typing/editor_protocol.py`: closed native schema `_REQUEST_SPECS` :319 (`"editor-start": {"cmd","version","id","context"}`),
  `_reject_unknown` :~350. Mirrors: `integrations/neovim/lua/voice_typing/protocol.lua` `M.REQUEST_FIELDS` :62-63 +
  `reject_unknown` :199; `integrations/pi/protocol.ts` :137. Shared vector fixture `tests/fixtures/editor_v1.json`
  (consumed by `tests/test_editor_protocol_vectors.py`, `integrations/pi/test/protocol.test.ts`, neovim `splice_test.lua`).
- nvim: `integrations/neovim/lua/voice_typing/{init,client,protocol,actions,hotkey,toggle}.lua`, tests `integrations/neovim/tests/
  {run.sh,run.lua,ui_test.lua,actions_test.lua,target_guard_test.lua,...}`; `run.sh` wraps `timeout 20/60 nvim --headless
  -u NONE -i NONE -n ... -S tests/<file>`; caller uses a ≥150 s outer timeout. Docs: `integrations/neovim/README.md`,
  `doc/voice_typing.txt`. Pi: `integrations/pi/*.ts`, `src/`, `test/*.test.ts` (npm suite), `README.md`, `docs/client-api.md`.

## Test conventions
- Hermetic python suites: `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no` (292 passed, clean);
  whole-directory hermetic sweep: `timeout 1500 .venv/bin/python -m pytest tests -q --tb=short -p no:cacheprovider
  --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py` (bash timeout ≥ 1560; ~121 s). Real-model suites
  (`test_feed_audio.py`, `test_streaming.py`) are NOT part of this round unless a subtask says so (GPU-gated, `timeout 600`).
- Daemon unit tests build the daemon via `__new__`/`_make_*` helpers (no threads, fake host/backend/stream). Control-socket
  tests: in-process `daemon.ControlServer(d)` + `srv._dispatch(json.dumps({...}))` (tests/test_daemon.py ~:4710), or
  `ctl.main([...])` against `daemon.ControlServer(_StubDaemon(), socket_path=tmp)` (tests/test_voicectl.py `running_server` :247).
- fakes: `_FakeBackend` tests/test_daemon.py :739-755 (`typed` list, `("bs", n)` tags), `_FakeStream(tail_len=)` :4750-4763,
  `_make_cancel_daemon` :4766-4776; typing-backend argv recorder `tests/test_typing_backends.py` :87-96 (monkeypatches
  `subprocess.run`); focus tests patch `focus._run/_ppid/focused_window/tmux_clients/in_foreground` (no real tmux/hyprctl/nvim).
- Every subtask implies: failing test → implement → pass. Never modify PRD.md or its companion `TEST_RESULTS.md`.

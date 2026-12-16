# Validation report — voice-typing (HEAD `fd84910`, 2026-12-16)

Validator: read-only validation agent. Artifacts written: `validate.sh`, this report, `validation_result.json`.
Nothing else in the repo was modified (checked by `validate.sh`'s tree-hygiene step after every run).

## 1. Verdict

**Issues found: 10** (1 major, 8 minor, 1 low). The hermetic test suite, the adapter suites, the
CI legs, the documented CLI/config/vocabulary contracts and the daemon journey all pass at HEAD.
The major finding is a robustness hole on the state-file write path that has already taken the
user's daemon down once (journal 2026-12-03) and, when it strikes at the first arm, silently
wedges every later arm. Several hardware/real-GPU acceptance tests could NOT be run (GPU busy /
intrusive by design) — they are listed separately in §4 and are not counted as issues.

## 2. Issues

### 1. [MAJOR] A failed `state.json` write is unhandled on the daemon's control paths — boot crash-loop, first-arm wedge, stop errors while armed

`Feedback._write()` re-raises by design (`voice_typing/feedback.py:335-352`, "Raises propagate"),
and its callers do not catch:

- `VoiceTypingDaemon.__init__` → `self._feedback.set_phase("idle" if loaded else "unloaded")`
  (`daemon.py:1648`, unguarded) → `main()` logs "fatal error during daemon lifecycle" and returns 1.
- `_load_host()` sets `self._loading = True` and then calls `set_phase("loading")` under `self._lock`
  (`daemon.py:1800-1803`); an exception there leaves `_loading` set forever and kills the
  control-socket worker silently.
- `_disarm()` / the `stop` handler: `set_listening(False)` raises → the client gets no reply.

Evidence:

- **Journal, 2026-12-03 18:17:27** (real incident, ENOSPC on the tmpfs runtime dir):
  `OSError: [Errno 28] No space left on device` raised from `feedback.py:_write` via
  `daemon.py:1498 set_phase("idle" if loaded else "unloaded")` → "fatal error during daemon
  lifecycle; exiting" → `Restart=on-failure` produced **185 × "Failed with result 'exit-code'"**
  and **2 × start-limit-hit** across that day.
- **Reproduced at HEAD** by `validate.sh` (e2e phase, real daemon + real `voicectl`, scripted ASR):
  - `boot-state-write-failure` — unwritable state file at boot: daemon **died with exit=1**
    (`PermissionError: .../.state.*.tmp`), i.e. exactly the crash-loop above.
  - `first-arm-write-failure` — runtime dir made unwritable while disarmed, first `voicectl toggle`:
    `rc=1 "voicectl: daemon closed the connection without replying"`, `phase` stuck at `loading`;
    **after the directory is writable again every further `toggle` hangs until the client timeout
    (rc=124)**; the daemon log contains **zero tracebacks** (silent handler death). Only
    `systemctl --user stop voice-typing` recovers — the wedge class AGENTS.md warns about.
  - `armed-write-failure` — unwritable while armed: finals are **not recorded** (`last_final`
    stays empty), `voicectl stop` → `rc=1 "daemon closed the connection without replying"`,
    4 reader tracebacks; the daemon itself survives and recovers once writable.

Impact: one transient write failure of a purely informational surface disables dictation until a
manual restart, and under systemd it crash-loops at boot. Suggested direction (not applied —
validator does not fix code): catch `OSError` in the feedback writers (one rate-limited warning),
make `_load_host` clear `_loading` in a `finally`, and guard the control-socket handlers.

### 2. [MINOR] `voicectl session` prints the daemon's error text on stdout

With no completed session, `voicectl session` exits 1 but prints `error: no completed session yet`
to **stdout** (stderr empty). `voicectl recover` deliberately routes its errors to stderr
(`ctl.py:1202-1215`: "every error row … leaves stdout completely EMPTY") and the README promises
"empty stdout" for session's over-cap failure; `session`'s "no session" case goes through
`format_result` (`ctl.py:267`) and is printed on stdout, so `voicectl session | <clipboard tool>`
would copy the error string. Evidence: e2e `session-draft-refused`.

### 3. [MINOR] PRD §4.5's sample config places `graceful_stop` under `[output]`; the code (and PRD §4.2 / README) require `[asr].graceful_stop`

Copying the PRD sample verbatim gives
`TypeError: OutputConfig.__init__() got an unexpected keyword argument 'graceful_stop'` at load —
i.e. the daemon refuses to start (and, under `Restart=on-failure`, crash-loops). The PRD is
read-only for this agent; its §4.5 block needs the key moved to `[asr]`. Evidence: cli
`config-prd-sample-section`.

### 4. [MINOR] `state.json` can lag the live typed tail until the next event

`Feedback.update_partial` (`feedback.py:157-168`) is a **drop-style** 10 Hz throttle: a partial that
arrives < 100 ms after the previous write is held in memory but never flushed to disk until some
later event. Observed with two back-to-back partials: `voicectl status` showed
`throttle one two` while `state.json` still showed the previous committed final. Affects
state-file consumers only (`voice_typing/status.sh` tmux segment, waybar); `voicectl status` is
always current. Evidence: e2e `state-throttle-consistent`.

### 5. [MINOR / design question] A commit that differs from the typed tail only in letter case rewinds the whole tail

Tail `lower case tail`, final `Lower case tail.` → `streaming rewind: 15 char(s) (tail was 15)`
(the entire tail), by design (`streaming.py` commit: "the screen must show the guarded target,
never a stale case form", pinned by `test_commit_case_only_visible_mismatch_is_reconciled_minimally`).
PRD §4.2quater #2 says only the diverging suffix after a *case-insensitive* common prefix is ever
rewound; when the case change is on the first letter (the common "i" → "I" shape) the two statements
disagree and the user sees a full erase/retype at utterance end. Owner decision needed (PRD wording
vs. code intent). Evidence: e2e `commit-case-form-rewind`. (With matching case, the pure-extension
commit rewinds nothing — verified, `commit-extends-no-rewind`.)

### 6. [MINOR] The shipped opt-in focus router is outside the PRD's "current output scope"

`output.backend = "auto"` + `voicectl hotkey` + `output.tmux_pane_seed` detect the focused
application (Hyprland window → tmux client / nvim), deliver via `tmux paste-buffer`, and read the
focused tmux pane's screen as an ASR seed. The PRD says "Do not promise a system-wide atomic paste
… or select an application-specific output path from compositor, terminal, or tmux focus", and
acceptance #13 says "Neither detects the application, routes to tmux, or writes the clipboard". The
README discloses the router as "an extension OUTSIDE the PRD's committed output scope"; the user's
live config uses `backend = "auto"`. Not a code defect — the PRD needs to be updated or the feature
formally scoped.

### 7. [MINOR] `voicectl --help` lists only 9 of the 14 commands on its `cmd:` usage line

README: "`voicectl --help` is the generated source of truth" and "fourteen commands … the same set
`voicectl --help` documents". The positional line reads
`toggle | hotkey | start | stop | status | quit | cancel | session | recover`; the block/stream
variants and `vocab` appear only in the epilog prose. Evidence: cli `help-14-commands` passes (all 14
names occur in the text) and `help-cmd-line` INFO.

### 8. [MINOR] `voicectl status` reports a stale `device:` line after idle-unload

Live unit at validation time: `phase: unloaded`, `context-prompt: off (models not loaded)` — yet
`device: cuda (float16)` (the resolved-device cache from the torn-down recorder). README presents
`status` as the lifecycle surface; a user reading `device: cuda (float16)` alongside `phase:
unloaded` cannot tell whether a model is resident.

### 9. [LOW] Journal/log hygiene

- The recorder-host child logs `faster_whisper: Processing audio…` / `VAD filter removed…` at INFO
  for every decode: **6,126 of 12,047** unit journal lines in 14 days.
- The PyAudio mic-health probe emits ~17 `ALSA lib pcm…` C-library warnings per probe
  (4,558 non-standard-format lines in 14 days).
- **Unexplained asymmetry in ducking logs:** 97 `ducking: restored sink volume` lines vs 35
  `ducking: sink volume … -> 15%` engage lines over 14 days, on every day with use (e.g. Dec 15:
  12 vs 28), while `HEAD` code pairs them 1:1 in every arm path I could drive (generic, rapid
  arm→disarm, cancel, seeded `--context-stdin`, native editor session; real `AudioDucker` +
  `WpctlVolumeBackend` under a `wpctl` shim: 19/19 paired). Either engage lines are lost or a
  real-`wpctl` path ducks without logging; behaviour looked correct (restores use
  compare-before-restore), so low severity — worth an owner look.
- `_release_volume` logs "restored sink volume" even when the restore `set` call fails
  (`audio_ducking.py:171-173` ignores the call's result).

### 10. [LOW] AGENTS.md's hang table is stale about `voicectl`

It states `ctl.py:send_command` "uses `sock.makefile("r")`, which is incompatible with `settimeout`"
and "will never time out on its own". At HEAD the client has `sock.settimeout` + `VOICECTL_TIMEOUT`
(verified: against a socket that accepts and never replies, `status`/`stop` return in ~2 s with
rc=1 and the out-of-band-stop hint). The two-timeout rule remains good practice; the text should
be corrected.

## 3. What was verified (evidence by execution)

Command: `VALIDATE_PHASES="static unit ci cli e2e heavy" bash validate.sh` (inner `timeout`s per
AGENTS.md; outer backstop via the harness). Summary of the full run:
**FAIL 3 · PASS 187+ · SKIP 9 · INFO 17** — the 3 FAILs are all Issue 1's three probes (plus, in
the first full run, one harness-side CI-leg bug that was fixed; the corrected leg passes).

- **static**: `bash -n` (11 scripts), `ast.parse` (voice_typing + tests), `ruff --select F,E9`
  clean (no pyflakes/syntax findings), `shellcheck -S error` clean, `tsc --noEmit` clean,
  `systemd-analyze --user verify` clean, every PRD §4.9 unit pin present (+`ExecStopPost`), no
  baked `Environment=LD_LIBRARY_PATH`, installed unit == repo unit, PRD §4.1 layout complete,
  test WAVs 16 kHz mono, `.gitignore` does not hide PRD/plan/tasks. Informational only: 214 ruff
  E7 style findings (repo has no lint gate by policy), 4 shellcheck warnings.
- **unit (hermetic pytest, one file per call)**: **61 files clean, 1,981 passed / 0 failed /
  3 skipped** (the opt-in journeys); `tests/test_daemon.py` **297 passed / 0 failed** (AGENTS.md
  baseline is a clean run; 292 on 2026-11-29). Adapter suites: Pi `npm test` **312 passed,
  0 failed, 3 skipped** (315), Neovim `tests/run.sh` ALL GREEN, Pi `install_smoke.sh` ALL GREEN.
- **ci**: the three workflow legs — raw tokenizer (`tests/test_prompt_engine.py -k raw_hf`, 3
  passed), Neovim PTY journey vs the production `ControlServer` (2 passed), Pi net client (1
  passed) — junit gate OK (0 skipped).
- **cli (daemon-less journeys)**: all 14 commands documented; exit codes 0/1/2/64 as documented
  (unknown cmd → 64, daemon down → 2, `--copy` misuse → 64, legacy `start-lite` → 64); the whole
  PRD §4.11 / README vocabulary workflow (add / `--instead-of` / profiles inheriting the default
  list / remove-keeps-term / use linux|default|off / unknown `--vocab` → 64 before the daemon is
  contacted / malformed store refused and never overwritten); 26 config-rejection cases exactly as
  documented (bulk-text migration `ValueError`, unknown key/section `TypeError`, wrong types,
  quoted booleans, enum typos, ranges, `tmux_pane_seed` needs `auto`, legacy `backend="tmux"` →
  `"ydotool"`) and the built-in defaults.
- **e2e (REAL daemon + REAL `voicectl`; only the recorder child replaced by a scripted host;
  `backend=null`, no mic/model/GPU/clipboard)**: boots over a stale socket; un-armed/un-loaded
  boot; status reply carries `ok/listening/partial/uptime_s/mode`; unknown cmd → `{ok:false,error}`;
  arm → `listening` → live partial mirrored in `state.json` within 5 s; pure extension = **zero
  rewinds**; commit extends with zero rewinds; debounced revision = **no rewind at 0.6 s, exactly
  the engine's own tail after ≥2 s** (15 of 16 chars — the lazy continuation separator is kept);
  cancel rewinds and keeps the mic hot; stop is immediate, phase → `idle`, models stay resident; a
  final delivered after disarm is dropped; `session` prints exactly the completed dictation, no
  newline; `session --copy` without a Wayland display fails cleanly (clipboard untouched);
  `recover` (latest + unknown id) → exit 1; block/stream toggles report `output:`; `toggle-lite`
  alias arms; `start` is idempotent; `hotkey` with no compositor is clean; `--vocab` on a live
  daemon; `--context-stdin` robust with a prompt-less host and the seed never logged; SIGKILL →
  status exit 2 → reboot over its own stale socket un-armed; quit while armed → exit 0, socket
  unlinked; socket-timeout wedge guard ~2 s; the REAL binary via `launch_daemon.sh`: `phase:
  unloaded`, absent from `nvidia-smi` (T6a), `HF_HUB_OFFLINE=1` + cuBLAS/cuDNN `LD_LIBRARY_PATH`
  exported, clean quit in ~1 s; live unit (read-only): `phase: unloaded`, no VRAM held, 0 error
  journal lines in 2 days, `NRestarts=0`.

## 4. Not verified in this validation (not counted as issues)

- **Real-GPU / real-mic suites not run**: T1 `tests/test_feed_audio.py`, T8 `tests/test_streaming.py`,
  T11c hotword A/B — the GPU had 214–573 MiB free of 12 GiB (an unrelated process holds 9.4 GB);
  the same blocker plan/010 records as `gpu_busy`. Acceptance #15's T11c claim therefore remains
  open, as the README already states.
- `tests/test_idle_and_gpu.sh` (T4/T6), `tests/e2e_virtual_mic.sh` (T3, rebinds the default audio
  source), `tests/d1_duck_evidence.sh` (pauses live MPRIS players): not run by the validator —
  they need an operator run per AGENTS.md. T5 real-hardware smoke and the T10d operator checklist
  remain manual/pending (README says so).
- Typed-keystroke cadence/latency targets (≥1 update/500 ms, 12 ms/char pacing) were exercised only
  through the `null` backend + unit tests, not against a real window.

## 5. Other observations (no action required)

- The live daemon was started 2026-12-15 17:50, before the 2026-12-16 commits (vocabulary
  corrections etc.) — HEAD is not live until `systemctl --user restart voice-typing`.
- The user's config runs `lite_model = "large-v3-turbo"` (journal: `device=cuda
  compute_type=float16 model=large-v3-turbo`), `backend = "auto"`, `duck_mode = "volume"`.
- Untracked `plan/010_8767744c76e2/{checks,validation}/` are pipeline artifacts; `plan/` holds
  1,761 tracked process files in the product repo (hygiene note only).
- Every `validate.sh` run left the git tree byte-identical (hygiene check) and tore its `/tmp`
  scratch down (trap verified).

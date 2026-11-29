# Validation Report — voice-typing

| | |
|---|---|
| **Repository** | `/home/dustin/projects/voice-typing` — branch `main`, HEAD `3e5766d` (working tree clean) |
| **Validated on** | 2026-11-28 · Arch Linux · i9-12900K · RTX 3080 Ti · Hyprland (Wayland) · PipeWire 1.6.x · faster-whisper 1.2.1 / RealtimeSTT in `.venv` · Node v24.22.0 · Neovim 0.12.6 · Pi `1.7.0` (upstream) and Pi-Bolt `1.4.0` (JIT off) |
| **Validator** | `./validate.sh` (this run: `timeout 2700 ./validate.sh --live`, ~9 min) — **exit 1**: `PASS=63 FAIL=4 WARN=6 SKIP=2` |
| **Verdict** | **Issues found: 7** — 1 Critical, 0 Major, 6 Minor. The generic system-wide dictation product is solid; the milestone's headline feature (contextual *editor* dictation with a seed) does not work on the real model stack. |

`validate.sh` never stops, restarts or queries the user's live `voice-typing` unit (it was `active`
throughout and was left untouched). Every daemon-level check ran a **private instance** under a
`mktemp` runtime dir with a generated safe config (`output.backend="null"` — cannot type;
`duck_mode="off"`; no toasts; no evdev listener; `HF_HUB_OFFLINE=1`). The default tier never opens
a microphone; the `--live` tier armed the real mic on that private instance for roughly 30 s in
total (ambient audio was transcribed **locally only**; nothing was typed, staged or kept).

---

## 1. Result at a glance

| Phase | What ran | Result |
|---|---|---|
| 1 static | `bash -n` on all 10 shell scripts · `py_compile` package+tests+tools · advisory pyflakes | PASS · PASS · 3 advisory hits (tests only → Issue 7) |
| 2 typecheck | Pi adapter `tsc --noEmit` | PASS |
| 3 style | none configured in repo | SKIP (nothing invented) |
| 4 unit | pytest hermetic CPU suites, 42 files · real-model suites (3 files) · Pi adapter `node --test` (all 16 files) · Neovim gate `tests/run.sh` · Pi install/uninstall smoke | **1473 / 1473 pytest passed** (1447 hermetic in 110 s; `test_feed_audio` 9, `test_streaming` 9, `test_cuda_check` 8) · **Pi 282 pass / 3 skip / 0 fail** · **Neovim ALL GREEN** (367+144+146+165+108+88 assertions + 21 real-pipe checks) · install smoke ALL GREEN, teardown verified |
| 5a config contract | 12 probes through the real loader + README "Default" column vs shipped `config.toml` | PASS 12/12 · 24/24 keys match |
| 5b CLI surface | every `voicectl <cmd>` the READMEs document vs the real parser | 12 of 13 PASS — **`start-context` FAIL** (Issue 3) |
| 5c real daemon boot | real binary on a private runtime dir: boot state, state file, 0700/0600 perms, 12 hostile socket frames, bounded quit | all PASS (ready 376 ms; quit 515 ms; no orphans) |
| 5d native seed probe | native `editor-start` + `start --context-stdin` on the **real model** | empty seed PASS · **non-empty seed FAIL** · **context-stdin FAIL** (Issue 1) |
| 5e real editors | shipped Pi adapter inside real `pi` / `pi-bolt` (private PTY, scripted peer) | 8/8 on both; no leftovers |
| 5f live (`--live`) | real mic on a private instance: arm journey · lifecycle · native ownership | arm journey all PASS (cold 3.1 s, 890 MiB, stop 219 ms, warm 142 ms, quit 2.0 s) · lifecycle SKIP (room not silent) · **`toggle` FAIL** (Issue 2) |
| 6 docs | README links/anchors · installed unit vs repo unit · tracker/attribution hygiene | 17/17 links · **installed unit stale** (Issue 5) · Issues 6, 3 sub-items |

---

## 2. Issues

### Summary table

| # | Severity | Area | Issue |
|---|---|---|---|
| 1 | **Critical** | prompt engine / native sessions | Contextual dictation cannot arm on the real model: seed confirmation reads a tokenizer attribute faster-whisper does not have |
| 2 | Minor | daemon / native ownership | Legacy `voicectl toggle` stops a live native editor session instead of returning `busy` |
| 3 | Minor | documentation | README documents a non-existent CLI command (`voicectl start-context`); four more doc-drift spots |
| 4 | Minor | Pi adapter tests | `npm test` silently skips 2 of 16 test files |
| 5 | Minor | deployment (this machine) | Installed systemd unit is stale — the documented `ExecStopPost` crash-safety hook is not active |
| 6 | Minor | licensing hygiene | `integrations/pi/editor.ts` is listed as adapted but carries no in-file attribution header |
| 7 | Minor | test hygiene | 3 pyflakes hits in `tests/test_daemon.py` (2 undefined names in annotations, 1 duplicate import) |

---

### Issue 1 — [Critical] Contextual dictation cannot arm on the real model stack

**What a user sees.** Start dictation from Pi or Neovim while there is *any text before the caret*
(the normal case — a non-empty prompt, a non-empty buffer, Pi's external-editor draft). The session
ends immediately:

```
→ {"cmd":"editor-start","version":1,"id":"…","context":"Earlier the quick brown fox …"}
← {"event": "starting", "id": "…"}
← {"event": "ended", "id": "…", "reason": "load_failed", "recoverable": false}      (+1.8–4.0 s cold host, +0.00 s warm host)
```

Pi shows `voice-typing: dictation ended (load_failed).` (`integrations/pi/session.ts:171`). The CLI
route fails the same way:

```
$ echo "Earlier the quick brown fox …" | voicectl start --context-stdin
error: start-context failed: context seed unconfirmed (not armed)        (exit 1, ~75 ms)
```

Only an **empty** seed works (`listening{context_seeded:false, context_reason:"empty"}`).

**Root cause.** `voice_typing/prompt_engine.py:392` looks for the tokenizer as `model.tokenizer`.
On the installed real model (`faster_whisper.WhisperModel`, faster-whisper 1.2.1) that attribute
does not exist — the tokenizer lives in `model.hf_tokenizer` (a `faster_whisper.tokenizer.Tokenizer`
with `encode`/`decode`). Probed directly against the warmed `small.en` model:

```
hasattr(model, "max_length")  → True (448)      prompt_token_budget(model) → 223
getattr(model, "tokenizer")   → <absent>         type(model.hf_tokenizer)  → Tokenizer
```

So `install_initial_prompt()` can only ever return `UNCONFIRMED` on a real model. The daemon then
does the *right* thing — PRD §4.8.1 A: "If the child state is unknown, fail without arming" — and
maps the unconfirmed seed to `ended{reason:"load_failed"}` (`voice_typing/daemon.py:505-507`).
Journal of the private instance:

```
INFO  voice_typing.recorder_host: voice-typing context-prompt: dynamic executor armed (model=small.en device=cuda compute_type=float16)
WARNING voice_typing.prompt_engine: context-prompt: initial install unconfirmed (no usable tokenizer/budget)
INFO  __main__: voice-typing native: ended owner token=1 from=starting reason=load_failed cause=None
```

**Why every suite is green.** `install_initial_prompt` is exercised only in
`tests/test_prompt_engine.py` and `tests/test_recorder_host.py`, against
`_WarmModel(max_length=448, tokenizer=_FakeTokenizer())` fakes (`tests/test_prompt_engine.py:493-495`)
that *do* expose `.tokenizer`. The real-model suites (`test_feed_audio.py`, `test_streaming.py`)
never call it. The real-editor T10c journeys (8/8 on `pi` and `pi-bolt`) run against a scripted
fake daemon that always replies `listening{context_seeded:true}`. No test crosses the
adapter → real daemon → real model seam with a non-empty seed.

**Impact.** This is the defining capability of the current milestone (plan P1: "private prompt
seeding and native pinned final-only dictation"; sub-tasks P1.M1.T2.S1–S4 are marked *Complete*).
Both adapters send the seed by default (`send_context` defaults to true —
`integrations/neovim/lua/voice_typing/actions.lua:77`, `integrations/pi/README.md:514`), so the
default experience of both integrations is a session that refuses to start whenever the editor is
not empty. Generic system-wide dictation is unaffected. The `load_failed` reason is also
misleading for the user (the model loaded fine; the *seed* was unconfirmed).

**Reproduce.** `timeout 400 ./validate.sh --phases 5d` (private instance, mic unreachable by design).
Reproduced in every run (≥6) across cold and warm hosts.

**Fix direction (not applied — validator only).** Read the tokenizer from `model.hf_tokenizer`
(keeping `.tokenizer` as a fallback for fakes/other versions), and add one test that runs
`install_initial_prompt` against a real `faster_whisper` model (or at least a real
`Tokenizer`); consider a dedicated `ended` reason / `context_reason:"unavailable"` + hint for a
seed that could not be confirmed, so the user is not told the model failed to load.

---

### Issue 2 — [Minor] Legacy `voicectl toggle` stops a live native editor session instead of returning `busy`

PRD §4.8.1 B: *"all other start/toggle/cancel attempts (including legacy ones) return busy while
the native reservation exists."* With a native session live and listening (real socket, real mic):

| legacy command while a native session is live | observed | expected |
|---|---|---|
| `start` | `{"ok":false,"busy":true,…}` | busy ✓ |
| `cancel` | `{"ok":false,"busy":true,…}` | busy ✓ |
| competing valid `editor-start` | `{"ok":false,"error":"busy"}` | busy ✓ |
| `toggle` | `{"ok":true,"listening":false,"phase":"idle"}` and the owner gets `finishing` → `ended{reason:"stopped"}` | **busy** ✗ |

`VoiceTypingDaemon.toggle()` (`voice_typing/daemon.py` ≈4325–4346, dispatch ≈5246–5265) reads the
generic `_listening` flag and takes the disarm branch; its docstring says "the disarm side
(toggle-off = a stop) is unchanged", so this is a deliberate implementation choice that diverges
from the PRD's exclusivity contract. Harm is low — it is a graceful stop with drain, identical in
effect to the documented emergency `voicectl stop` — but a user pressing a *global* toggle hotkey
(for example intending to start dictation elsewhere) silently ends the editor session.

**Reproduce.** `timeout 900 ./validate.sh --phases 5f --live` → "native ownership" block.

---

### Issue 3 — [Minor] Documentation drift (5 spots; the first breaks a documented workflow)

1. **`README.md:99` documents a command that does not exist:** *"`voicectl start-context
   --context-stdin <file>` (alias of `start --context-stdin`)"*. `start-context` is only the
   *wire* command; `_COMMANDS` in `voice_typing/ctl.py:100-112` does not contain it, so the
   documented line exits **64** (`invalid command 'start-context'`). The working form is
   `voicectl start|start-block|start-stream --context-stdin` — which is itself currently broken on
   the real stack (Issue 1).
2. **`README.md` "Typical CUDA output while dictating"** (≈ line 545) omits the `output: stream`
   line the daemon actually prints between `mode:` and `phase:`.
3. **`integrations/pi/README.md:375-376`** hardcodes `/home/dustin/.local/bin/pi` in example
   commands (PRD §4.8.1 D: no fixed home/checkout paths).
4. **`tests/ACCEPTANCE.md` §"Unresolved exception list (the honest reds this gate leaves open)"**
   (line 348) still lists two `tests/test_systemd_unit.py` tests as failing. Both pass now (the
   needles include `recover` at `tests/test_systemd_unit.py:227,249`; verified 2/2, full suite
   1473/1473) — the record over-states the reds.
5. **`PRD.md` cites `BUGS.md` (VT-001…VT-007)** and code comments carry those IDs
   (`voice_typing/daemon.py`, `systemd/voice-typing.service`), but no `BUGS.md` is tracked — the
   IDs cannot be resolved against any tracker.

---

### Issue 4 — [Minor] `npm test` skips 2 of the 16 Pi adapter test files

`integrations/pi/package.json` `scripts.test` enumerates 14 files; the directory has 16
`test/*.test.ts`. Not run by `npm test`: `test/shortcut-confirm.test.ts` and `test/t10c.test.ts`.
Both pass when run (all 16 by glob: 285 tests, 282 pass, 3 env-gated skips, 0 fail). `t10c` is
run separately in the acceptance recipe (`PI_T10C=1`), but `shortcut-confirm` is referenced by no
runner or document — a regression there would be invisible to the documented gate.

---

### Issue 5 — [Minor] The installed systemd unit on this machine is stale (crash-safety hook not active)

The repo unit `systemd/voice-typing.service` carries `ExecStopPost=__REPO__/.venv/bin/python -m
voice_typing.ducking_heal` (lines 53–59) — the PRD §4.2quinquies / README crash-safety restore for
media ducked when the daemon dies. The **installed** `~/.config/systemd/user/voice-typing.service`
(the unit the live daemon runs under) lacks that stanza:

```
< ExecStopPost=/home/dustin/projects/voice-typing/.venv/bin/python -m voice_typing.ducking_heal
```

So the README's claim that "the systemd unit runs `ExecStopPost=… ducking_heal` on every stop" is
not true on this machine until `./install.sh` is re-run (it is idempotent). The repo artifact is
correct; this is deployment drift (`systemd-analyze verify` is otherwise clean).

---

### Issue 6 — [Minor] Missing in-file attribution header in `integrations/pi/editor.ts`

`integrations/pi/THIRD_PARTY_NOTICES.md` names `editor.ts` among the surfaces adapted from
pi-voice-stt (the `renderTopBorder` label/border borrow), but the file carries no attribution
header (0 matches for `pi-voice-stt|Copyright|SPDX|License`). `tests/ACCEPTANCE.md` records this
as a "NAMED BLOCKER for P1.M2.T1.S6" while the plan marks that sub-task *Complete*. Attribution
exists in the notices file, so this is license hygiene rather than a missing notice — but the
static scan only pins the documented state.

---

### Issue 7 — [Minor] Advisory pyflakes hits in tests

The repo declares no lint gate (README: "there is no ruff/mypy gate — pytest is the gate"), so
this is advisory. Real-bug-class rules flag three spots, all in `tests/test_daemon.py`:

```
:90   F821 Undefined name `Callable`   (string annotation on a test fake — never evaluated)
:105  F821 Undefined name `Callable`   (same)
:4308 F811 `json` redefined (unused import at :19)
```

No undefined names anywhere in `voice_typing/`. 26 further F401/F841 unused-name hits
(unused variables/imports, concentrated in `test_native_teardown.py`, `test_native_lifecycle.py`)
are hygiene only.

---

## 3. Observations (not counted as issues)

- **O1 — one fused-word sample in a live partial.** During the live tier the room was not silent
  and the private instance transcribed ambient speech. One `voicectl status` sample read
  `partial: It could be as simple as a dropin or a switch from you knowI dont see it as an
  employee like …`. The `partial` field mirrors the engine's believed on-screen tail, and the tail
  is reset at every utterance boundary (`voice_typing/streaming.py:346,395`), so this is not a
  cross-fragment concatenation in the daemon; the same sample shows ordinary decode noise
  (`dropin`, `dont`), and a glued `knowI` is plausible small.en output on TV-style audio. It
  cannot be attributed either way from one noisy sample with a `null` injector. If it recurs with
  clean speech it would be the PRD Rev 3 (3c) separator class; the real-model T8 suite
  (`test_streaming.py`, lazy separators) passes.
- **O2 — `mic: ok` can be optimistic when the default device cannot be opened.** With the
  session's PipeWire/Pulse sockets unreachable (an artifact of a fully private runtime dir), the
  recorder logged `Microphone connection failed … Failed to initialize audio stream with all
  sample rates` and retried, while `voicectl start` returned `listening: on` and `voicectl status`
  reported `mic: ok`, `phase: listening`. The probe only checks that *some* input device
  enumerates (`daemon.py:3177-3205`) — consistent with the README's wording, but the README's
  "Wrong microphone" section sends users to that line first. Not reproduced in a normal session
  (0 mic-failure lines in all live runs with audio reachable); worth knowing, not a defect on
  this evidence.
- **O3 — ambient audio was processed during validation.** The live tier's private instance opened
  the real webcam mic for about 30 s in total. All recognition was local (`HF_HUB_OFFLINE=1`), the
  injector was `null`, and the scratch dir (state file, logs) was removed on exit.

---

## 4. What was verified working (highlights, all from real command output)

- **Generic dictation lifecycle on the real binary and real mic** (private instance): cold arm
  2.1–3.1 s with the `loading models…` hint · 890 MiB resident while loaded (`nvidia-smi`, T6b) ·
  `stop` immediate (68–219 ms) → `phase: idle`, models resident (T6c) · warm re-arm 66–142 ms ·
  `quit` exits in 1.0–2.2 s with no orphaned recorder-host children and nothing left on the GPU ·
  `start-block`/`start-stream` switch `output:` · `cancel` no-op while nothing is in flight ·
  `session`/`recover` empty-state exit codes.
- **Idle auto-stop and idle-unload** (short timers, earlier run while the room was silent):
  `voice-typing auto-stop: 6.0s of no recognized speech; disarming` → `phase: idle`, models
  resident; ~8 s later `voice-typing idle-unload: 8.0s disarmed; unloading models` → `phase:
  unloaded`, GPU row gone; re-arm reloaded in 2.06 s; teardown bounded (T6d). In the final scripted
  run the room was not silent, so the script correctly skipped these two checks (see WARN).
- **Boot state**: ready in ~0.4 s, `listening: off` / `phase: unloaded` / `models_loaded: false`,
  control dir `0700`, socket + state file `0600`, never touches the mic.
- **Socket hardening** (§4.8.1 B): 32 KiB frame limit, invalid UTF-8, malformed/non-object JSON,
  empty line, non-string cmd, unsupported version, malformed ids — all rejected with fixed-word
  errors; daemon healthy afterwards; native ownership busy for `start`/`cancel`/competing start.
- **Config contract**: shipped `config.toml` equals the built-in defaults and the README "Default"
  column (24 keys); retired `bulk-text`, typos, wrong types, unknown keys/tables, retired
  `final_model`, out-of-range values all rejected; legacy `backend="tmux"` loads as `ydotool`.
- **Real-model decode** (offline `feed_audio`, no mic): PRD T1 (9/9 incl. the 3 s-pause file) and
  T8 streaming (9/9) on `small.en`@CUDA.
- **Real editors**: shipped Pi adapter 8/8 scenarios in upstream `pi` 1.7.0 and stock Pi-Bolt 1.4.0
  (private PTYs, PATH-shim tripwire empty, no fallback when the daemon is absent); Neovim gate
  incl. real libuv pipe and PTY undo proof.
- **Docs**: 17/17 relative links and anchors resolve; `systemd-analyze verify` clean.

---

## 5. Not exercised (and why)

| Item | Why not | Covering evidence that does exist |
|---|---|---|
| Speech → typed text through a real injector (T3 `tests/e2e_virtual_mic.sh`, T5) | Rebinds the global default audio source / types into the focused window — mutates the live desktop; PRD leaves T5 to the operator | `test_feed_audio.py` + `test_streaming.py` on the real model with a recording backend; mic open verified live; a real final was recognized and returned by `voicectl session` |
| `tests/test_idle_and_gpu.sh`, `tests/d1_duck_evidence.sh`, `install.sh` | Stop/restart the live unit, register MPRIS players on the live bus, or reinstall the user's service | Private-instance lifecycle checks above; `test_ducking*.py` (unit); `test_systemd_unit.py` |
| `voicectl session --copy`, Backspace-cancel via evdev, media ducking live | Write the clipboard / need real key presses / pause the user's players | `test_voicectl_session.py`, `test_key_listener.py`, `test_ducking*.py` |
| Neovim adapter against the *real* daemon | Same daemon-side seed defect as Issue 1 applies (both adapters speak the same wire protocol; evidenced with a raw v1 client); an empty-buffer run would only re-show the passing empty-seed path | Neovim gate vs fake peer + real libuv pipe |
| ≥2 min silent-idle hallucination/CPU guard (T4), systemd auto-restart | Time/intrusiveness | `test_daemon.py` hallucination filter tests; unit has `Restart=on-failure` (not triggered) |

---

## 6. PRD §7 acceptance criteria — status

| # | Criterion | Status |
|---|---|---|
| 1 | T1–T4, T6 demonstrated | T1 ✓ (real model) · T2 ✓ · T3 not run (live desktop) · T4 not run · T6 ✓ (private instance) |
| 2 | ≥3 s pause loses zero words | ✓ `utt_pause.wav` in `test_feed_audio.py` (real model) |
| 3 | Live partials in `state.json` | ✓ state wiring verified; a live partial observed in `status` during the live tier |
| 4 | Only the daemon's typed output reaches the target; nothing while off | ✓ unit + real-model T8; gates unchanged |
| 5 | ≥2 min silence, no hallucination, trivial CPU | not run live; filter unit-tested |
| 6 | CLI works; service starts un-armed/un-loaded; auto-restart | ✓ 12 of 13 documented/sanity command checks pass (the only miss is the README's non-existent `start-context` name, Issue 3); ✓ un-armed/un-loaded; restart not triggered |
| 7 | Everything committed; README complete | ✓ committed at `3e5766d`; README has drift (Issue 3) |
| 8 | No network at runtime | ✓ offline run loaded from cache with `HF_HUB_OFFLINE=1` |
| 9 | Idle unload + bounded reload | ✓ (short-timer run; teardown 1.5–2.2 s, no 90 s hang) |
| 10 | Lite mode | N/A — removed by Rev 2 (`mode: lite` constant) |
| 11 | Streaming (T8a–g) | ✓ real-model suite; T8e physical Backspace remains manual (T5) |
| 12 | Cancel fallback over socket | ✓ unit + live no-op path |
| 13 | Stream/block share the injector; no clipboard; bulk retired | ✓ unit + live mode switch; `bulk-text` rejected at load |
| 14 | Editor integrations: T10a–c pass, T10d reported | T10a–c ✓ (unit + 8/8 both editors) — **but the seeded path is broken on the real daemon (Issue 1)** and T10d is operator-run: **cannot be claimed complete** |

---

## 7. Re-running the gate

```
timeout 1800 ./validate.sh            # default tier: hermetic + real-model suites + real-daemon probes (~8 min)
timeout 2100 ./validate.sh --live     # + real mic on a private instance (needs a quiet room for the auto-stop/unload checks)
timeout 900  ./validate.sh --fast     # skip real-model suites and PTY journeys
./validate.sh --phases "0 1 5c 5d"    # selected phases only
```

Exit code is 0 only when no check fails; today it is **1**, with the failing `[FAIL]` lines mapping
to Issues 1, 2 and 3. Every check runs under an inner `timeout`, the live unit is never touched,
and the scratch dir plus any private daemon process are torn down on every exit path (verified:
no `/tmp/vt-validate.*`, `/tmp/vt-t10c.*` or stray children after any run).

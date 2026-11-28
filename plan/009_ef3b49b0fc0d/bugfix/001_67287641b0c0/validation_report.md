# Validation Report — voice-typing @ `2d0cb55` (main)

**Scope.** Independent validation of the bug-fix release for PRD *"Bug Fix Requirements"* (10 issues,
BUG-001…BUG-010, found on `d07e519`). HEAD moved 17 commits past that baseline (`2d0cb55`); the fix
plan (`plan/009_…/tasks.json`) marks every subtask *Complete*. This pass (a) re-verifies each of the
ten fixes on the real code paths, (b) hunts for regressions and for what the unit suites do not
cover, using the documented user journeys end-to-end.

**Method in one line.** Everything ran through `./validate.sh` (kept in the checkout): lint
(informational), `tsc`, the per-file pytest sweep with the G1 set-diff rule, the Node and Neovim
suites, and an E2E phase that boots the **production daemon + ControlServer in its own process on a
private socket** (the repo's own hermetic doubles: fake recorder host, recording no-op typing
backend, fake feedback, subprocess tripwire) and drives it with **real `voicectl` processes, a raw
owner client, and the real Neovim plugin inside a PTY Neovim**, plus a randomized streaming oracle,
a config-loader fuzz, and the repo's real-GPU T8 harness on its own WAV fixtures.

| Phase | Result |
|---|---|
| 0 preflight / isolation | PASS — python 3.12, node 24, npm, nvim 0.12.6; checkout clean |
| 1 lint | INFORMATIONAL — `ruff` (default E/F): 250 findings; the repo has **no lint gate** by design |
| 2 typecheck | PASS — `integrations/pi`: `tsc --noEmit` |
| 3 style | nothing configured in the repo (no formatter config) |
| 4 unit | PASS apart from one timing flake — pytest 41 files: **1427/1427 passed** in three sweeps, `test_ydotoold_client` flaked in two others (VT-006); `test_daemon.py` 291/291; Node **256 pass / 2 skipped** (both env-gated PTY smokes); Neovim `run.sh` 7 suites green |
| 5 E2E | **8 failing checks — see issues**; everything else green (CLI journey 10/10, real Neovim 24/24, streaming oracle, config parity, GPU `test_feed_audio` 9/9, `test_cuda_check` 8/8) |
| **Total** | `VALIDATION SUMMARY: PASS=114 FAIL=9` → **6 distinct issues** (1 major, 5 minor) |

The 9 failing checks map to issues as follows: VT-001 ×3 (5.3), VT-002 ×1 (5.3), VT-003 ×3 (5.6),
VT-004 ×1 (phase 4), VT-006 ×1 (5.8). The second timing flake (VT-006, `test_ydotoold_client`)
passed in that run and recurred in a final re-run of phases 0–4 with the shipped script
(`PASS=51 FAIL=2`: that flake + VT-004). VT-005 is surfaced by the script as a NOTE.

---

## Re-verification of the PRD's ten issues

| ID | Claimed fix | Independently verified | Evidence |
|---|---|---|---|
| BUG-001 | `voicectl session` fails > 32 KiB | **Fixed** | real CLI: 12,000-word session returned whole (108,889 bytes, exit 0); `--copy` staged byte-exact text with no newline (clipboard tools redirected; the real clipboard was never touched) |
| BUG-002 | Stop drops the in-flight utterance | **Fixed** | real daemon over a real socket: `stop` → `finishing` → drain `final seq=1` → `applied` → `ended{stopped, recoverable:false}` in < 2 s; **real Neovim** `:VoiceTyping stop` ends `stopped`, editor stays in Insert; `cancel` ends in < 0.1 s and types nothing |
| BUG-003 | Sentence-final period stripped | **Fixed** | real GPU T8 `test_commit_punctuation_qualification_real_model` passes; real-daemon streaming transcript `Hello there. Second one. no period here next sentence third utt, revised ` (periods kept; guard fires only after a period-less final); my independent oracle: **1500 randomized trials, 0 real mismatches, 0 over-rewinds** (only the documented lazy trailing space) |
| BUG-004 | Neovim adapter unwired | **Fixed** | real PTY Neovim: `setup{}` registers `:VoiceTyping`, the four `<Plug>` hooks in *n* and *i*, binds **no** user keys; a real Insert session pins, listens, splices two finals (one undo entry each, padded correctly), a real `u` undoes exactly the last final |
| BUG-005 | Keyboard Stop self-revokes the Pi session | **Fixed at unit level** | Node suites 256/256 (arbiter-confirmed chord dispatch, staged `/voice-stop`–`/voice-cancel`, fail-shut otherwise). **Not exercised in a real Pi process** — the two-binary PTY smoke is env-gated (`PI_WRAPPER_SMOKE=1`) and was skipped |
| BUG-006 | Non-first-frame `editor-start` becomes owner | **Fixed** | raw generic connection: `status` → later `editor-start` → `{"ok": false, "error": "unknown command: 'editor-start'"}` → `status` still answers; no session created |
| BUG-007 | Quoted bools invert; ranges unchecked | **Fixed for the reported keys**; residual gaps → VT-003 | fuzz 28 keys × 24 bad values: 529 rejected **naming the key**; `graceful_stop`/`append_space`/`hypr_notify`/`notify_on_final` reject `"false"`; `duck_volume_pct`, `post_speech_silence_duration`, `notify_ms` ranges enforced |
| BUG-008 | Per-keystroke telemetry to the live daemon | **Fixed** | Node static guard + behaviour test: ordinary input opens no socket; an eligible Start opens exactly one native connection |
| BUG-009 | Over-asserting loss notice | **Fixed** | `loss-notice.test.ts` in the 256; Neovim side showed **no** notice when nothing was unconfirmed (conditional) |
| BUG-010 | `output.stream_chunks` undocumented | **Fixed** | 28 config keys ↔ README table ↔ `config.toml`: complete, defaults identical |

The lease/ACK timing, frame bounds, the route lock, recovery (`voicectl recover <id>` prints the
unconfirmed text, exit 0; idempotent re-read), second-owner refusal (`busy`) and the generic
lockstep (one reply per request, including blank lines) all held against the real daemon.

---

## Issues

### Critical
None.

### Major

#### VT-001 — A native session that ends through the `terminate_native` funnel never releases the microphone: later speech is typed system-wide, and every start is refused
**Location:** `voice_typing/daemon.py:574-580` (`_NativeSession.step`), `:5434-5445` (`_native_on_loss`), `:3931-3946` (`terminate_native`) — contrast `native_cancel` `:4106-4124`, which calls `_disarm()` "in the SAME hold", and `native_lost` `:4134+`.

**What happens.** When a native editor session ends by any path that goes through
`terminate_native()` instead of the disarm tail, `_listening` stays set and the recorder stays
armed:
- the **5 s ACK deadline** on an offered final (queue revocation → `step()` calls
  `terminate_native(reason, cause="queue-revoked")`) — the realistic case is an editor whose main
  thread freezes ≥ 5 s, or a splice that cannot be verified;
- the same `step()` branch for overflow / stale ACK;
- a **protocol breach** by the adapter (malformed frame → pump `REQUEST` loss → `delivery_failed`).

The editor is told the session is over (`ended{reason: timeout|delivery_failed}`), but on the
daemon:
1. **Subsequent speech is typed into whatever window has focus, system-wide.** With the native
   fence gone and `_listening` still set, `on_final` takes the generic route. Reproduced: after
   `ended`, the next utterance was handed to the system-wide typing backend (daemon log shows a
   normal `final_to_typed` latency line). This is precisely what the editor-scoped protocol exists
   to prevent.
2. `voicectl status` reports the contradiction **`listening: on`** together with
   **`native: ended (<id>)`**.
3. **Every start is refused** — `editor-start` from any editor gets `busy`, and `voicectl
   toggle`/`start` no-op — until the user runs `voicectl stop` or restarts the daemon. It does not
   self-heal (still reserved 40 s later); `run()` keeps re-listening.

Paths that release correctly (measured): `cancel` and clean `stop` → 0.0 s; plain disconnect and
lease expiry with nothing in flight → immediate.

**Reproduce** (hermetic; `validate.sh` 5.3 does it automatically): private daemon as in
`tests/test_native_socket.py::_build_env` but with real timers; `editor-start` → `listening`;
emit a final (`final seq=1`); **do not ACK and do not ping**; at 5.0 s the owner receives
`ended{reason:"timeout", recoverable:true}`; close the socket. Then:
`voicectl status` → `listening: on | native: ended (…) | native end: timeout`; emit another final
→ it is typed through the generic backend; `editor-start` → `{"ok": false, "error": "busy"}`;
`voicectl stop` → `listening: off`, after which a new session works. Variant: send
`{"cmd":"ack","id":"x","seq":1}` (an invalid frame) while listening → same leaked state with
`native end: delivery_failed`.

**Why the suites miss it.** `tests/test_native_socket.py::test_ack_timeout_revokes_then_late_ack_ignored`
asserts the `ended` frame, the EOF and "no replay", but never that the mic was released or that a
next session can start.

**Suggested direction (not applied — validation only):** in the `revoked and live` branch and in
`_native_on_loss`'s non-loss branch, mirror `native_cancel`: `if self._listening.is_set():
self._disarm()` in the same lock hold (or route these ends through `native_lost`), and add a
post-end assertion to the ACK-timeout and breach tests (`reserve_native` accepted again;
`_listening` cleared).

### Minor

#### VT-002 — `voicectl toggle|start|stop|cancel` silently discard the daemon's `busy` rejection and print a false state
**Location:** `voice_typing/ctl.py:357` (`format_result`, default branch); daemon reply
`daemon.py:5236-5238`, `:5251-5253` → `{"ok": false, "listening": false, "busy": true, "error":
"busy: a native editor session owns the mic"}`.
While a native editor session owns the mic — and throughout the VT-001 lockout — the user's primary
command prints `listening: off`, writes nothing to stderr and exits **0**. The daemon *is*
listening, so the line is also untrue. `start-context` renders the same condition as
`error: …`, exit 1 (`tests/test_voicectl.py:1002`); the arm commands should do the same (the
reply already carries the message, including the `cancel` hint documented in `ctl.py`'s own help
text).

#### VT-003 — Config validation gaps remain after BUG-007
**Location:** `voice_typing/config.py:401-450` (`FilterConfig`), `:455-463` (`LogConfig.level`);
consumer `voice_typing/textproc.py:68`.
Fuzzing 28 keys × 24 wrong-typed values: 529 rejections name the key; 41 wrong-typed values are
accepted, 38 of them the documented deferred `feedback.state_file`. The rest:
- `filter.blocklist = "you"` (a **str**, not a list) loads; `textproc.clean` iterates it, so the
  blocklist becomes `{"y","o","u"}` and single-letter finals are silently dropped. A table
  (`{a=1}`) is accepted the same way (keys iterated).
- `filter.blocklist = 5` / `= false` raises `'int' object is not iterable` /
  `'bool' object is not iterable` — unlike every sibling key, the message does not name the key
  or the expected type.
- `log.level` accepts any type (ints, lists, bools); it is caught later with a generic warning.
The original four bool keys and the numeric ranges are fixed.

#### VT-004 — Stale test documentation: the "20 legacy reds" no longer exist
**Location:** `README.md:629-636` ("Running the tests"), `AGENTS.md:93` (table row), and the
operative set-diff rule in `tests/G1_BASELINE.md:299-372`.
All three instruct readers to expect ~20 named failures in `tests/test_daemon.py` and to diff
against them. The file is now **291 passed / 0 failed** (three sweeps). By the baseline's own rule
("a GONE name is a fix — update this addendum (dated)") the addendum is out of date, and the
README tells a new contributor that a green run is unexpected. Same table row also still lists
`tests/test_recorder_host.py` among the CUDA suites although its header says it is hermetic
("NO RealtimeSTT/torch/ctranslate2, NO CUDA"; 74 tests, ~2 s).

#### VT-005 — The Neovim gate prints an editor error from an intentional failure path while reporting green
**Location:** `integrations/neovim/tests/setup_test.lua:288-295` ("foreign `:VoiceTyping`
survives") → `integrations/neovim/lua/voice_typing/init.lua:157-171`.
Level 2f of `tests/run.sh` emits
`Error in command line..script …/setup_test.lua: E174: Command already exists: add ! to replace
it: VoiceTyping` and then `setup_test: ALL GREEN`. The product behaviour is correct (the
`pcall`'d `nvim_create_user_command` must fail for a foreign command), but real error text inside
a green gate trains readers to ignore error text in that gate. `E174` should be expected and
silenced by the test (e.g. `vim.cmd('silent! call nvim_create_user_command(...)')`-style
expectation or asserting on `v:errmsg`), or the message captured.

#### VT-006 — Timing-sensitive tests flake under machine load (false reds)
- `tests/test_streaming.py::test_a_delta_cadence` (real GPU, real model): asserts ≥ 3 typed deltas
  before the commit. **Failed 1 of 3 runs** (`expected >=3 typed deltas before the commit, got 2`)
  — the partial cadence of the real model is not deterministic. The 8 other tests in the file
  passed every time, including the BUG-003 qualification.
- `tests/test_ydotoold_client.py::test_press_backspace_contact_gap_spacing`: asserts real
  press→release spacing (≥ ~4 ms) with real sleeps. **Failed 2 of 5 sweeps** (each time while
  other work was running on the machine), passed otherwise.
Neither indicates a product defect; both will produce spurious reds on a loaded machine.

---

## Observations (verified, not counted as issues)

- **`voicectl session` vs the screen.** In streaming mode `session` prints the unguarded finals
  (`… here Next sentence. Third …`) while the screen shows the guarded form (`… here next
  sentence third …`). This matches PRD R.6 ("accepted final per utterance"); the README phrase
  "exactly as delivered" is loose but not wrong.
- **Lease expiry transports as a bare EOF** (no `ended` frame) — documented and pinned by
  `test_lease_expiry_ends_session`; adapters treat EOF as loss. `voicectl recover <id>` is an
  idempotent re-read (prints the same text again, exit 0).
- **Neovim reports a guard-initiated loss via `on_end{reason="target_lost"}`**, not `on_loss`
  (the Pi adapter has `onLoss`); the README lists both callbacks without saying which fires when.
- **One unreproduced E2E miss.** In 13 runs of the real-Neovim journey, one (the first full run)
  saw the second final not spliced within 10 s; the other 12 were 24/24. Not attributable to
  either harness or product with the evidence available — flagged for awareness only.
- **Not covered here by design:** a real Pi process (the PTY smoke is env-gated and skipped), the
  real microphone/desktop/clipboard, `install.sh`, and the two heavy E2E shell scripts
  (`test_idle_and_gpu.sh`, `e2e_virtual_mic.sh` — 5–8 min each, the latter rebinds the global
  audio source).
- **Tooling gaps (informational):** no lint/format gate exists in the repo (ruff with default
  rules reports 250 findings in `voice_typing/` + `tests/`).

## Incident during validation (disclosed)

The **first** draft of `validate.sh` contained a backtick-quoted `` `voicectl quit` `` inside a
double-quoted status message. Bash executed it; because the script restores the real
`XDG_RUNTIME_DIR` after stopping its private daemon, the PATH `voicectl` sent `quit` to the
**live** systemd daemon, which exited cleanly at 16:27:51 EST (journal: `shutdown requested; run()
loop exiting`). I identified the cause with a logging decoy on the socket path, restarted the unit
(`systemctl --user start voice-typing`, same state as found: active, listening off, mic ok), and
hardened the script so the failure mode is structurally impossible: the whole script now runs
under a private `XDG_RUNTIME_DIR`, a guard `voicectl` stub is first on `PATH`, and the build
asserts that no message string contains a backtick. No dictated text was lost (the daemon was
disarmed and idle at the time). The two later full runs left the live service untouched.

## How to re-run

```sh
cd /home/dustin/projects/voice-typing
VT_PHASES="0,1,2,3,4,5" timeout 2400 ./validate.sh      # ~13 min with the GPU phase
VT_SKIP_GPU=1 VT_PHASES=5 timeout 900 ./validate.sh     # E2E only, ~3 min
```
Exit status is non-zero while any issue above is open (expected: VT-001, VT-002, VT-003, VT-004
deterministically; VT-005 is reported as a NOTE by the gate text, not a failure; VT-006 only when
a timing test flakes).

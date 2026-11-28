# Validation Report — voice-typing

**Validated**: 2026-11-28 10:38–11:10 EST · HEAD `7412b56` (code-identical to `8545950`; the one
commit between them adds only `tests/ACCEPTANCE.md` + plan files) · delta since the prior
validation (`2645673`, 2026-11-24): **43 commits / +19.8k lines** — the retired Rev‑4 bulk
delivery, the native v1 editor-session daemon surface (P1.M1.T1–T5), and the Pi + Neovim
adapters (P1.M2.T1, P1.M2.T2).

**Method**: `./validate.sh` (written by this validation; 6 phases, exit 0/1) plus direct
behavioural probes. Every command ran under the AGENTS.md two-timeout discipline; the daemon
was never spawned, armed, restarted or quit; every live check was read-only; no keystroke was
injected (the pacing probe monkeypatches `subprocess.run`); the clipboard was never written
(`session --copy` not run). Real-editor journeys ran in a dedicated `tmux -L vtwrap` server
with isolated `HOME`/`XDG_RUNTIME_DIR` and bounded waits. All scratch under `/tmp` was bounded
and trap-cleaned.

---

## What works (verified, with evidence)

| Area | Evidence |
|---|---|
| Pure pytest suites | **55 files, 1,823 passed**, one file per call under GNU timeout; **0 new reds** vs the named G1 inventories (36 legacy reds are name-identical to `tests/G1_BASELINE.md`); 0 skips; 0 wedges |
| Heavy suites (`RUN_CUDA=1`) | `test_cuda_check` 8 passed; `test_recorder_host` 76 passed; `test_streaming` (T8) 3 reds, all inside the G1 watch set (and `test_g_stranded_tail` — T8g, stranded tail freezes — is now **green**) |
| Pi adapter | `npm run typecheck` clean; `npm test` 190 passed / 0 failed (2 skipped: one env-gated smoke, one deferred padding vector) |
| Neovim adapter | `tests/run.sh` ALL GREEN: 260 + 144 + 146 + 164 assertions across vectors/client/target/splice/UI, incl. the real-runtime PTY undo proof, + 21 real libuv-pipe checks |
| **Real Pi + fake v1 daemon journey** (both upstream Pi 1.7.0 and stock Pi-Bolt 1.7.0) | mid-draft caret (`hello␣|,␣world`, cursor_x=5) → click `[start]` → `{"cmd":"editor-start","version":1,"id":<uuid>","context":"hello"}` (pre-caret seed captured) → `starting` → `listening` → final `there` spliced → `applied` seq 1 → final `friends` → `applied` seq 2 → draft **`hello there friends , world`** (§C spacing correct) → click `[stop]` → `finishing` → `ended(stopped)` → Undo ×1 removes exactly `friends`, Undo ×2 restores `hello , world`. Pings answered; frame order correct |
| Draft-safe pointer control | Clicking the real `[start]` border control on both binaries sends a genuine v1 `editor-start` and leaves the draft byte-identical |
| Config contract | `output.delivery="bulk-text"` is a migration `ValueError` at load — with AND without the old precondition triple; defaults = PRD Rev 3 (`keypress_action="disarm"`, `graceful_stop=False`, streaming on, `stream-edit`, `duck_mode="mpris"`); `config.toml` == `config.py`; legacy `backend="tmux"` loads as `"ydotool"` |
| Daemon architecture | `voice_typing.daemon` / `.ctl` import none of `realtimestt`/`torch`/`ctranslate2`/`faster_whisper`/`pyaudio` (the ~0‑VRAM-at-boot invariant, §4.2bis); `null` backend spawns no process; daemon has no top-level import of the retired bulk/IME modules |
| Static | `compileall` clean; `ruff` hard-defect classes (E9/F63/F7/F82/F821–F823 — the "missing `import time`" class) clean |
| Live read-only E2E | unit active; `voicectl status` serves the documented fields; `session` rc=0 with the last completed session; `recover` degrades with a clear message against the stale daemon; usage contract (no cmd / unknown cmd / `start-lite` / misplaced `--copy`/id → exit 64); `--help` lists block/stream, `cancel`, `session`, `recover`, `--context-stdin`; journal readable; installed `ExecStart` is the `launch_daemon.sh` wrapper |

---

## Issues found

### Critical Issues

None.

### Major Issues

#### Issue 1: The Pi adapter's only real-binary check is red on both binaries, and its "VERIFIED FACTS ONLY" README claims do not reproduce at HEAD
**Severity**: Major · **ID**: NEW-001
**Location**: `tests/pi_wrapper_smoke.py` (INVOKE leg, ≈lines 273–312), `integrations/pi/test/smoke.test.ts`, `integrations/pi/README.md` lines 10–27.

**Description**: `integrations/pi/README.md` opens with "Verified on this machine (2026-11,
isolated-PTY smoke … both binaries, **exit 0**) … pointer invoke on a nonempty draft
(byte-identical) … **PASS**". At HEAD the smoke exits **1 on both binaries** (24 PASS legs,
INVOKE leg FAIL). Bisect (via `git archive` into `/tmp`, no working-tree changes): the leg
**passes at `e7c2055` (S1)** and **fails from `f26e0e0` (S2) onward** — S2 replaced the stub
`invokeAction` (which sent the throwaway `{"type":"invoke"}` frame) with the real native v1
client, but the harness still clicks `[cancel]` (a no-op with no session) and waits for the
retired `invoke` frame. So the harness is a **stale assertion**, not evidence of a broken
control: a direct probe shows the pointer control works at HEAD (click `[start]` → real
`editor-start` with the seeded context, draft unchanged). Three defects follow: (a) the
env-gated `npm test` smoke (`PI_WRAPPER_SMOKE=1`) fails on both binaries; (b) the harness's
BLOCKER path prints "exit stays 0" but calls `check(…, False, …)`, so it exits 1 — the harness
contradicts its own documented contract; (c) the README's verified-facts table is false at HEAD
(the PRD's own rule for this section is "VERIFIED FACTS ONLY" / "never fabricate user
acceptance"). The PRD §4.8.1 D draft-safe invocation route ("an editor-native action or UI
picker for invocation from a nonempty draft") therefore has **no passing real-binary evidence
in the repo** even though it works. Cosmetic residue seen in the same journey: the user-visible
status line reads "voice-typing: voice editor mounted **(S1)**" — a subtask label leaking into
the UI on both binaries.

**Steps to Reproduce**: `timeout 240 env PI_WRAPPER_SMOKE=1 .venv/bin/python
tests/pi_wrapper_smoke.py --bin ~/.local/bin/pi` (and `--bin ~/.local/bin/pi-bolt`) → `exit=1`;
or `./validate.sh` Phase 5a. Bisect: extract `e7c2055` vs `f26e0e0` with `git archive <sha>
tests/pi_wrapper_smoke.py integrations/pi | tar -x -C <scratch>` and run the same command there.

#### Issue 2: Synthesized-keystroke pacing is below the PRD Rev 3 (3d) MUST, one pinning test has been deterministically red for 3 days, and the code's own comments still state the old values
**Severity**: Major · **ID**: NEW-002
**Location**: `voice_typing/typing_backends.py` (`wtype -d 1`, `ydotool type --key-delay 1`,
`ydotool key -d 0`), `voice_typing/ydotoold_client.py:40,43` (`EXPERIMENT 2026-11-25`),
`tests/test_ydotoold_client.py:216–226`, commit `ccaf08b` ("Cut keystroke delays for faster
corrections").

**Description**: The PRD (Rev 3, item 3d) states: "synthesized keystrokes **MUST** be spaced
(~12 ms/char) … the compositor's input path silently coalesces/drops sub-2 ms press/release
bursts under sustained dictation (the 'missing characters, worse the longer I use it' report;
single-keystroke payloads like a lone space are dropped first)". A behavioural probe
(`subprocess.run` patched; no real keystrokes) shows the shipped backends emit `wtype -d 1`,
`ydotool type --key-delay 1`, and — on the ydotoold-socket fallback path — `ydotool key -d 0`
(a 0 ms press→release contact gap, i.e. exactly the sub-2 ms burst class). Commit `ccaf08b`
(2026-11-25) deliberately cut 12→1 and 6→0 as "a dated experiment with its retreat clause
written beside the values", but: (a) the PRD was not updated, so code and spec conflict on a
MUST; (b) the "annotation beside the values" exists only in `ydotoold_client.py` — the comments
in `typing_backends.py` still read "--key-delay 12 … 12ms" and "-d 6 = 6ms/event, 2 events/char
= 12ms/char (Rev 3d)" directly above `1` and `0`; (c) `tests/test_typing_backends.py` was
re-pinned to the new values but `tests/test_ydotoold_client.py::test_server_killed_next_call_raises_and_backend_falls_back_to_cli`
still pins `-d 6` and has failed **6/6 runs** since — it is in neither the G1 baseline nor any
T10 gate group, so the repo's own gates never saw it. The experiment's stated retreat trigger
("characters merging into one another at the new pace") is precisely what the 0 ms CLI-fallback
backspace path risks.

**Steps to Reproduce**: `timeout 120 .venv/bin/python -m pytest tests/test_ydotoold_client.py -q
--tb=short` → `At index 0 diff: ('ydotool','key','-d','0',…) != ('ydotool','key','-d','6',…)`;
`./validate.sh` Phase 3 ("injector pacing" line); `grep -n -B2 '"-d", "0"\|"--key-delay", "1"'
voice_typing/typing_backends.py`.

#### Issue 3: The top-level README contradicts the shipped behaviour on five points and omits the entire new command surface
**Severity**: Major · **ID**: NEW-003
**Location**: `README.md` (sections "Streaming dictation", "Backspace-cancel", "Bulk text
delivery (opt-in, experimental)", "Configuration" table, "Upgrading from Rev 1").

**Description** (each pinned by `./validate.sh` Phase 3b):
1. Presents `output.delivery = "bulk-text"` as an **opt-in** mode that loads "unless all three
   hold: `output.streaming = true`, `asr.graceful_stop = false`,
   `cancel.keypress_action = "disarm"`" (10 mentions, three troubleshooting subsections). Code:
   rejected unconditionally with a migration error — even with the triple (probed).
2. "Any non-Backspace keypress while a fragment is pending **freezes** it" / "Any other keypress
   freezes the fragment instead". Shipped default: `cancel.keypress_action = "disarm"` (Rev 3
   HALT — disarm entirely). The `keypress_action` key is never documented as a tunable.
3. "the graceful drain lets the in-flight commit land first". Shipped default:
   `asr.graceful_stop = false` (Rev 3 IMMEDIATE stop). The key is never documented.
4. Rewind cycles "rate-limited (≥300 ms apart)". Code: `streaming._REVISION_DEBOUNCE_S = 2.0`
   (PRD: rewind only after ≥2 s of persisted divergence).
5. Twice presents a shipped **Super+Alt+Backspace** bind (`voicectl cancel`) as the evdev
   fallback, while the same README (and PRD §4.10, and `install.sh`) say the project ships no
   bindings.
6. Zero mention of `voicectl recover`, `--context-stdin` / `start-context`, `integrations/pi`,
   or `integrations/neovim` — the feature this round ships.

The README-sync task (P1.M2.T4.S1) is still Planned, but items 1–5 describe defaults that
shipped weeks ago or a mode that is now a hard error; a user following the README gets a
daemon that refuses to start on the bulk section, and mis-models stop/keypress behaviour.

**Steps to Reproduce**: `./validate.sh` (Phase 3b FAIL lines); `grep -n -F 'opt-in bulk
delivery' README.md`; the `VoiceTypingConfig.from_toml` probe in the script.

#### Issue 4: The test suite cannot go green — 41 known red tests, including the pins behind acceptance criterion #11
**Severity**: Major · **ID**: NEW-004 (carried: G1 legacy reds; carried: ACCEPTANCE "unresolved exception list")
**Location**: `tests/test_streaming_commit.py` (10), `tests/test_streaming_core.py` (2),
`tests/test_streaming_freeze.py` (4), `tests/test_daemon.py` (20), `tests/test_streaming.py`
(3 of the 4-name watch set), `tests/test_systemd_unit.py` (2); `tests/G1_BASELINE.md`;
`tests/ACCEPTANCE.md` §"Unresolved exception list".

**Description**: PRD §6 says "ALL must pass before declaring success". Today `pytest` on the
default suites yields 39 reds (36 name-identical to the G1 baseline, recorded 2026-10-25 /
11-23) plus 3 in the heavy T8 file and 2 in `test_systemd_unit.py`: 41 tests that can never
pass at HEAD. They are "baselined" rather than reconciled: per the repo's own classification
the streaming/daemon reds are tests still encoding the retired eager-separator contract (PRD
Rev 3c made the separator lazy) and three compute-type drifts (`float32` expected vs
`float16` shipped). The consequence is not cosmetic: PRD acceptance #11 ("partials and commits
revise in place with MINIMAL backspacing … never the whole tail (T8a/T8b)") is pinned by
`test_commit_shorter_final_backspaces_only_the_extra` and `test_b_commit_rewind_exact` — both
permanently red — so the guarantee currently has **no passing test evidence**, and a genuine
regression inside those four files is detectable only by name-diff. The two
`test_systemd_unit.py` reds (`test_install_sh_usage_is_generic_and_names_out_of_band_stop`,
`test_install_sh_documents_cli_without_desktop_bindings`) are stale needles that pin the
7-command CLI enumeration while `install.sh` correctly prints the 8-command one (with
`recover`) — recorded as "doc-pin drift to reconcile" at `8ab3fb3` and still red at HEAD.

**Steps to Reproduce**: `timeout 300 .venv/bin/python -m pytest tests/test_streaming_commit.py
-q --tb=no` → 10 failed; `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no`
→ 20 failed; `timeout 120 .venv/bin/python -m pytest tests/test_systemd_unit.py -q --tb=line`.

#### Issue 5: T1 (`tests/test_feed_audio.py`, a PRD acceptance gate) is order-dependent — 2–3 of 9 tests fail in a full-file run and pass in isolation
**Severity**: Major · **ID**: NEW-005
**Location**: `tests/test_feed_audio.py` (session-scoped fixture at ≈259–261 with `global
_DEPS`; the three failing tests are the file's last three: ≈565, 621, 721).

**Description**: Two full-file runs on the real GPU (cold cuDNN, `feed_audio`, no mic) gave
`3 failed / 6 passed` and `2 failed / 7 passed`; the same three tests selected with `-k` in a
fresh process give `3 passed`. Failing assertions: `no 'voice-typing latency:' line emitted
(P1.M4.T1.S3)` and `timestamps missing: t_last_speech=None t_final=…` (plus one
`test_single_model_construction` AssertionError in the first run only). The latency line is the
PRD §4.2 logging contract that the T1e/T3 latency targets are read from, so when this state
leaks, the latency evidence silently disappears. Whether the leak lives in the test fixture
(leftover recorder/VAD threads from the session fixture) or in the daemon path (speech-end
timestamp not captured after a prior recorder lifetime) is not yet determined — but a gate
that changes verdict with test order cannot back acceptance criterion #1.

**Steps to Reproduce**: `timeout 900 .venv/bin/python -m pytest tests/test_feed_audio.py -q
--tb=line` → 2 failed; then `timeout 400 .venv/bin/python -m pytest tests/test_feed_audio.py -q
--tb=line -k 'test_single_model or test_daemon_path'` → 3 passed. `./validate.sh RUN_CUDA=1`
Phase 6a reproduces the full-file reds.

### Minor Issues

#### Issue 6: The PRD's native wire table specifies a first frame that every shipped implementation rejects
**Severity**: Minor (spec/implementation mismatch; PRD is human-owned) · **ID**: NEW-006
**Location**: PRD §4.8.1 B table row `{"ok":true,"event":"starting","id":"..."}` vs
`voice_typing/editor_protocol.py` `_EVENT_SPECS["starting"] = {"event","id"}`, the TS
`validateEvent`/`_onReply`, the Lua client, and the shared oracle `tests/fixtures/editor_v1.json`.

**Description**: All three implementations agree on `{"event":"starting","id":"…"}` with **no
`ok` key** (the daemon never emits `ok:true` on the owner channel). A client written to the
PRD table is revoked by the shipped Pi client with reason `unexpected:ok-reply` (observed on
both binaries in the journey probe before the fake peer was corrected). Either the table row or
the daemon should change; today the spec and the code disagree on the very first frame of the
protocol.

**Steps to Reproduce**: send `{"ok":true,"event":"starting","id":X}` after `editor-start` to the
Pi adapter → status "dictation stopped (unexpected:ok-reply) — nothing was typed";
`grep -n '"starting"' voice_typing/editor_protocol.py`.

#### Issue 7: `integrations/pi/tsconfig.json` hard-codes the validator's home directory
**Severity**: Minor · **ID**: NEW-007
**Location**: `integrations/pi/tsconfig.json` lines 11–17 (`paths` →
`/home/dustin/.local/lib/node_modules/@earendil-works/…`); `node_modules/@earendil-works/*`
are untracked symlinks into the same directory.

**Description**: PRD §4.8.1 D requires "No fixed checkout, username, home/config path" in the
adapter. `tsc` does not fall back to `node_modules` when a `paths` substitution matches but
does not exist, so `npm run typecheck` cannot resolve on any other machine (the
`node --test` suites are unaffected). The Neovim side already carries a tripwire that forbids
exactly this pattern (`tests/ui_test.lua:103`).

**Steps to Reproduce**: `git grep -n '/home/dustin' -- integrations`.

#### Issue 8: `voice_typing/config.py` module docstring says `compute_type` is not a config field — it is
**Severity**: Minor · **ID**: NEW-008
**Location**: `voice_typing/config.py` lines 17–19 vs `AsrConfig.compute_type` (line 56).

**Description**: The docstring reads "`compute_type` is NOT a config field (it is a cuda_check
concern per §4.4); do not add it here." The field has existed since 2026-11-18, is documented in
the README config table, and is pinned by `test_config.py`. Misleading on the exact audit path
where config keys are added.

**Steps to Reproduce**: `grep -n 'compute_type' voice_typing/config.py`.

#### Issue 9: Retired Rev-4 bulk/IME/clipboard modules still ship in the product wheel and still consume test time
**Severity**: Minor · **ID**: NEW-009
**Location**: `voice_typing/bulk_controller.py` (48 KB), `bulk_delivery.py`,
`clipboard_target.py` (44 KB), `ime/`, `pi_editor.py` (37 KB); `pyproject.toml`
`packages = ["voice_typing"]`; `tests/clipboard_g4_lab.py`, `tests/ime_*_lab.py`,
`tests/test_ime_*`, `tests/test_clipboard_*`, `tests/g5_*`.

**Description**: The shipped daemon has no top-level import of any of them (verified) — the
public bulk route is correctly disconnected — but ≈222 KB (`du -cb`: 227,627 bytes) of
unreachable code is installed with every `uv sync`, and 18 test modules (582 tests collected,
≈30 s of each full sweep — `test_ime_manager.py` alone ≈20 s) still exercise retired lab
code. The PRD wants Rev 4 kept "as lab/reference material"; that argues for moving it under
`tools/lab-tests/` (already `norecursedirs`) rather than the runtime package.

**Steps to Reproduce**: `ls voice_typing | grep -E 'bulk|clipboard|ime|pi_editor'`; `grep -c
'bulk_\|clipboard_target\|ime\.' voice_typing/daemon.py` (1 hit, a comment).

#### Issue 10: Cosmetic residue
**Severity**: Minor · **ID**: NEW-010
**Location**: `integrations/pi/src/ui/*` (status text "voice editor mounted (S1)");
`voice_typing/editor_protocol.py:447` (F811: `json` redefined).

**Description**: A subtask label is shown to end users on every mount (seen on both binaries),
and the protocol module imports `json` twice (harmless; flagged by the static scan's wider
rule set, not by the hard-defect set).

**Steps to Reproduce**: run the Phase 5 journey and read the status line; `ruff check
voice_typing --select F811`.

---

## Operational observations (not counted — not codebase defects)

1. **The live daemon is stale.** MainPID 1030214 started 2026-11-28 00:38:59, before the
   native-session surface landed (`daemon.py` 06:04, `ctl.py` 06:32, `editor_protocol.py`
   06:05 …). HEAD's `voicectl recover` handles this correctly ("this daemon predates native
   recovery … restart the unit", rc=1); `editor-start` would be rejected the same way, so
   **neither editor adapter can be used against the running service until
   `systemctl --user restart voice-typing`**. Deliberately not restarted by the validator;
   `validate.sh` WARNs on it.
2. **The installed systemd unit is stale.** `~/.config/systemd/user/voice-typing.service`
   (Oct 3) lacks the `ExecStopPost=… voice_typing.ducking_heal` crash-heal that the repo unit
   and README promise — and the operator's config runs `audio.duck_mode = "volume"`, the mode
   where a crash mid-dictation leaves the sink at 15 % with no self-heal. Re-run `./install.sh`.
3. **HEAD moved during validation** (`8545950` → `7412b56` at 10:39; `tests/ACCEPTANCE.md` +
   plan files only, zero `voice_typing/`/`integrations/` delta — verified by `git diff --stat`).
   A parallel session has `P1.M2.T3.S2` in flight; all results apply to both commits.
4. Minor hygiene: empty leftover scratch dirs `integrations/pi/vtprobe-*` (untracked, invisible
   to `git status` because empty); the operator config's `backend = "tmux"` relies on the
   documented compat alias (works; resolves to `ydotool`).

---

## Testing summary

| Layer | What ran | Result |
|---|---|---|
| Static | `compileall`; `ruff` hard-defect classes (informational — no linter config ships) | clean |
| Adapter: Pi | `npm run typecheck`; `npm test` | typecheck clean; **190 passed / 0 failed** / 2 skipped |
| Adapter: Neovim | `tests/run.sh` (syntax, 69-vector replay, fakes, real libuv pipe, PTY undo) | **ALL GREEN** |
| Unit (pure) | **55 suites, one file per call**, GNU timeout per file; set-diff vs G1 | **1,823 passed / 39 failed** — 36 name-identical to the baseline, **3 new** (systemd ×2, ydotoold ×1); 0 skips, 0 wedges |
| Heavy (`RUN_CUDA=1`) | `test_cuda_check`, `test_recorder_host`, `test_feed_audio` (T1), `test_streaming` (T8) | 8✓, 76✓, **T1 2 failed (order-dependent)**, T8 3 reds (all in the watch set; one watch-set red now green) |
| Contract probes | bulk-text migration error; shipped defaults; tmux alias; daemon import purity; injector pacing; null backend; `voicectl` usage/`--help` | all hold **except injector pacing** (Issue 2) |
| README pins | 6 drift pins | **6 FAIL** (Issue 3) |
| Live E2E (read-only) | unit active; `status` fields; `session` rc; `recover` degradation; usage 64s; journal; installed `ExecStart` | all pass; 2 WARNs (stale daemon, stale unit) |
| Real-editor journeys | repo PTY smoke ×2 binaries; embedded real-Pi + fake-v1-daemon journey ×2 binaries | smoke **FAIL ×2** (Issue 1); journey **PASS ×2** |

`./validate.sh` final run: **`FAILS=12 WARNS=2 NOTES=4`, exit 1** (8 min 18 s with
`RUN_CUDA=1`; ~4 min by default). The 12 FAIL lines map to Issues 1 (2 lines), 2 (2), 3 (6),
4 (1), 5 (1).

**Totals**: **10 issues — 0 Critical, 5 Major, 5 Minor.**

## The validation script (`./validate.sh`)

- **Phase 0** preflight (venv 3.12; RAM-tmpfs hygiene — any `/tmp` file > 1 GiB is reported by
  size, never read).
- **Phase 1** static: `compileall`, `ruff` hard-defect classes; Pi `typecheck` + `npm test`;
  Neovim `tests/run.sh`.
- **Phase 2** every pure pytest suite, one file per call (per-file GNU timeout 300/500), with
  automatic **set-diff against the embedded G1 inventories** — new red = FAIL, baselined red
  turning green = NOTE; every non-baselined file must be fully green; skips are WARNed.
- **Phase 3** contract probes (bulk-text migration error, shipped defaults, tmux alias, daemon
  import purity, PRD Rev 3(3d) injector pacing via a patched `subprocess.run`, null backend,
  `voicectl` usage/`--help`) and **3b** README drift pins.
- **Phase 4** read-only live E2E incl. stale-daemon detection (MainPID start vs newest source
  mtime) and installed-unit drift (`ExecStopPost`, `ExecStart`).
- **Phase 5** hermetic real-editor journeys: the repo smoke on both binaries, then an embedded
  **real Pi + fake v1 daemon** journey (seeded Start → two finals spliced at a mid-draft caret
  → ACK watermark → Stop → `ended` → one Undo per final) with 9 named checks per binary.
- **Phase 6** (`RUN_CUDA=1`, `RUN_MIC_E2E=1`) opt-in heavy harnesses; `test_streaming` is
  set-diffed against its 4-name watch set.
- Flags: `STRICT=1` (WARN→FAIL), `SKIP_LIVE=1`, `SKIP_PTY=1`. AGENTS.md-compliant throughout.

## Recommendations

1. **Issue 1**: retarget the smoke's INVOKE leg at the v1 wire (click `[start]`, assert an
   `editor-start` frame carrying the draft prefix and a byte-identical draft), make the BLOCKER
   path's exit code match its contract (or drop the "exit stays 0" wording), and rewrite the
   README's verified-facts table from a fresh run. Drop the "(S1)" label from user-visible text.
2. **Issue 2**: decide the pacing policy in the PRD (ratify the 2026-11-25 experiment with its
   retreat clause, or restore 12/6), then make code, comments, `test_typing_backends.py`,
   `test_ydotoold_client.py` and the PRD agree — and add `test_ydotoold_client.py` to a gate
   group so a red there is visible.
3. **Issue 3**: execute P1.M2.T4.S1 now rather than after T10c — the five contradictory
   statements concern already-shipped defaults and a retired mode.
4. **Issue 4**: reconcile the 36 legacy reds to the lazy-separator contract (tests, not
   behaviour — PRD R.7 G1 forbids "legacy behavior changes to fake parity"), fix the two
   `install.sh` needles, and retire the three `float32` expectations so T8a/T8b once again
   provide passing evidence for acceptance #11.
5. **Issue 5**: isolate `test_feed_audio.py` (function-scoped recorder lifecycle, no `global
   _DEPS` recorder reuse) and confirm whether `t_last_speech` can be lost in the daemon path.
6. Issues 6–10: one-line doc/PRD fixes; move the Rev-4 modules under `tools/lab-tests/`.
7. Operator actions (not code): `systemctl --user restart voice-typing` to pick up the native
   surface; re-run `./install.sh` to refresh the unit's `ExecStopPost` heal.

# Validation report — voice-typing, round 004

- **HEAD validated:** `a4e330b` ("P1.M5.T1.S2: final sweep green, round 003 signed off"), 27 implementation commits after the round-003 base `5c03d9d`.
- **Input PRD:** round-003 bug-fix requirements (BUG-001 … BUG-009), plus the resolved `PRD.md` (§4.8.1, §4.11, acceptance #12–#15).
- **Validator-owned artifacts:** `validate.sh` (phases 1–5), this report, `validation_result.json`.
- **Discipline:** every command under the AGENTS.md two-timeout rule; the operator's daemon, mic, GPU, compositor and default tmux server were never touched (one read-only `voicectl status` in discovery: daemon `active`, `unloaded`, not listening).

## Verdict

**Issues found: 4 (0 critical, 2 major, 2 minor).**

All nine round-003 fixes are in place and were confirmed against real components (table below), **but two of the fixes regress user-visible behaviour on the components the project itself pins**, and the new vocabulary feature has a live-typing defect and a precedence defect:

| ID | Severity | One line |
|---|---|---|
| BUG-001 | Major | `voicectl hotkey` refuses ONE real Neovim v0.12.6 in a bare terminal as "ambiguous focus: several nvim processes" — the round-003 ambiguity fix counts Neovim 0.12's two-process editor (TUI + `nvim --embed` core) as two editors. |
| BUG-002 | Major | A `--instead-of` vocabulary correction on a mid-sentence word freezes live typing for the full 2 s revision debounce and then rewinds — every corrected term stalls the stream. |
| BUG-003 | Minor | A named profile cannot override a default term's implicit self-rule: a store built only from valid `voicectl vocab` commands fails to compile (`conflict`), so `--vocab linux` exits 1 and the saved selection silently arms with vocabulary off. |
| BUG-004 | Minor | 29 pyflakes findings (unused imports / assigned-but-unused locals) in `tests/` and `tools/asr-lab/` — product code `voice_typing/` is clean. |

## Major issues

### BUG-001 — `voicectl hotkey` refuses a single real Neovim in a bare terminal ("ambiguous focus")

**Location:** `voice_typing/focus.py:391` (`nvim_processes`), `voice_typing/focus.py:442` (`resolve`: `len(procs) > 1` → `ambiguous`), `voice_typing/ctl.py:940` (`_hotkey_nvim` refuses); contradicting `README.md:235` ("Neovim with its client … the nvim starts/stops its **native** session") and `README.md:271-277`.

**Introduced by:** the round-003 BUG-003 fix (`1c8350f` "focus refuses ambiguous split targets"): `resolve()` now counts every `nvim`-comm descendant of the focused window pid and refuses when there is more than one.

**Why it is wrong on the pinned editor:** Neovim 0.12 runs ONE editor as TWO processes whose `comm` is `nvim` — the TUI process and a setsid'ed `nvim --embed` core. The repository already documents this (`focus.py` `in_foreground` docstring; `tests/test_focus.py:259-265`), yet `nvim_processes()` counts both, so exactly one editor is "two nvim processes".

**Reproduction (real nvim v0.12.6, plugin loaded via `set rtp+=integrations/neovim | lua require("voice_typing").setup{}`, spawned under a pty as a child of a "window" bash process — the way a terminal emulator runs it; `focus.focused_window` → that pid, no tmux):**

```
editor binary: NVIM v0.12.6            (= the CI-pinned NVIM_VERSION and the only "verified live" version, integrations/neovim/README.md:35)
process tree under the window pid:
  846359 nvim  nvim --clean -u NONE -c set rtp+=…
  846361 nvim  nvim --embed --clean -u NONE -c set rtp+=…
CHECK-PASS hotkey:one-nvim-publishes-socket — ['$XDG_RUNTIME_DIR/voice-typing/nvim/846361.sock']
focus.resolve() -> Surface(kind='ambiguous', …, nvim=None, detail='nvim')
ctl._hotkey_nvim() -> 'error: ambiguous focus: several nvim processes share this window; focus exactly one (its own window) or use plain toggle only in Insert mode'
CHECK-FAIL hotkey:one-nvim-resolves-to-nvim
CHECK-FAIL hotkey:one-nvim-reaches-the-editor
```

**Controls (same live process tree):**
- Round-003 base `5c03d9d` `focus.py`: `Surface(kind='nvim', …)` and the RPC reached the editor (`'refused: unsupported_mode'` — the documented Insert-only refusal, proving the router connected).
- HEAD with only the `--embed` core counted: `resolve() -> nvim`.

**Impact:** with `voicectl hotkey` bound (README "One key for tmux AND nvim"), a Neovim opened in a plain terminal/GUI — the common case — can neither start nor stop its native session from the compositor key; the user gets a critical notification telling them to "focus exactly one" when there is exactly one. Under tmux it still works (the pane-tty match precedes the ancestry branch). The round-003 BUG-007 fix is also distorted: a socket-less 0.12 nvim is reported as "ambiguous" rather than "no voice-typing client registered" (still refused — no blind toggle — but the wrong diagnosis).

**Why the suite is green:** `tests/test_focus.py:496-505` (`test_nvim_processes_are_the_nvim_descendants`) and the ambiguity tests model "two nvims" as two `nvim`-comm processes and patch `nvim_processes` to return a single pid for the one-editor case — a process model that the real pinned editor does not have.

**Recommendation:** count EDITORS, not processes — e.g. treat a `nvim --embed` child whose RPC socket/pipes belong to a sibling TUI process as part of that editor (or resolve by the published socket's owner: with ≥1 published core under the window pid pick the foreground TUI's core), and add a real-nvim-in-a-pty journey to the hotkey tests.

### BUG-002 — A mid-sentence vocabulary correction stalls live typing for 2 s, then rewinds

**Location:** `voice_typing/daemon.py:2776-2779` (partial corrected with `right_closed=False` before `on_partial`), `voice_typing/streaming.py:723` (revision debounce: "type nothing this cycle"), `voice_typing/streaming.py:96` (`_REVISION_DEBOUNCE_S = 2.0`), default `output.stream_chunks = "char"` (`voice_typing/config.py:255`, `config.toml:60`).

**Mechanism:** with `right_closed=False` a heard word at the end of a partial is displayed RAW (its right boundary is unknown). The next stabilized partial (≈200 ms later) carries the correction, so it no longer extends the displayed tail — `StreamingOutput.on_partial` classifies it as a REVISION and, per the debounce, types nothing until the divergence has persisted 2 s, then backspaces and retypes. Every `--instead-of` term in the middle of an utterance therefore produces a visible 2-second freeze followed by a mid-utterance rewind.

**Reproduction (real `StreamingOutput` with production defaults + real `vocabulary.correct`, the exact call order of `daemon.on_partial`; clock injected):**

```
t=0.0 screen='open the Hyperland'          <- raw word displayed (no right boundary yet)
t=0.2 screen='open the Hyperland'          <- corrected partial 'open the hyprland config' arrives: DIVERGES
t=0.4 … t=1.0 screen='open the Hyperland'  <- nothing typed for every subsequent partial
t=2.1 screen='open the Hyperland'          <- still frozen (window opens at 0.2, 2.0 s debounce)
CHECK-FAIL vocab:live-correction-without-stall — screen 1.0 s after the correction became known: 'open the Hyperland'
after commit: screen='open the hyprland config and edit it now '
CHECK-PASS vocab:final-corrected-once
```

**Spec:** PRD §1 "partials updating every ~200 ms; lag/stutter/buffering reduced to imperceptible levels"; §4.2quater "the common case is zero mid-utterance rewinds and exactly one correction, at the end of the utterance". The correction contract (§4.11) is honoured to the letter — the final text is right — but the live stream regresses to exactly the stop-and-jump behaviour the user rejected in Rev 1. T11c measured latency "with corrections disabled", so this was not observed.

**Recommendation:** do not display a heard spelling that is a live correction candidate (hold the trailing word while it casefold-matches a rule and its right boundary is unknown — the `stream_chunks="word"` path already avoids it), or exempt a divergence whose only change is a configured correction from the debounce (apply it immediately as its own minimal edit).

## Minor issues

### BUG-003 — A named profile cannot override a default term's self-rule (store built by valid CLI commands fails to compile)

**Location:** `voice_typing/vocabulary.py:227` (`_merge_profile_entries` drops only the default's EXPLICIT corrections claimed by the profile, never the default term's implicit self-rule), `voice_typing/vocabulary.py:190` (`compile_rules` raises `conflict`), `voice_typing/daemon.py:3611` (`_resolve_vocab` degrades to vocabulary-off).

**PRD §4.11:** "Named profiles add to the default list and override its rule for the same heard spelling."

**Reproduction (real CLI, private `XDG_CONFIG_HOME`):**

```
voicectl vocab add hyperland --instead-of "hyper land"            -> changed (default list; term now has a self-rule)
voicectl vocab add hyprland  --instead-of Hyperland --profile linux -> changed
voicectl vocab use linux                                          -> using profile linux
voicectl vocab list --profile linux
  hyprland  -> Hyperland
* hyperland  -> hyper land (inherited)
voicectl start --vocab linux   -> voicectl: --vocab: conflict: heard spelling 'Hyperland' maps to both 'hyperland' and 'hyprland'  (exit 1)
store.effective("linux")        -> VocabularyError: conflict
voicectl start                  (saved selection linux) -> arms with vocabulary OFF, status "unavailable (conflict)"
```

`vocab add` validates conflicts only within one profile, so the user gets no error when creating the profile and discovers the failure at arm time. Explicit corrections claimed by a profile ARE overridden correctly; only a heard spelling that equals a default TERM (its self-rule) collides.

**Recommendation:** let a profile's claim also retire a default term's self-rule (drop the default term from the merged rules when the profile maps its casefolded name elsewhere), and validate the merged view at `add` time.

### BUG-004 — Pyflakes findings in test/lab code (product code is clean)

`ruff check --select F,E9 voice_typing tests tools/asr-lab` (the gate `validate.sh` phase 1 applies — the repo configures no linter, README: "pytest is the gate"): **`voice_typing/` 0 findings**; 29 in `tests/` and `tools/asr-lab/`: unused imports `F401` in `tests/test_editor_session.py:10`, `tests/test_native_lifecycle.py:28`, `tests/test_native_socket.py:34-35` (`WRITE_CAP_S`, `FinalClass`, `_RelayEvent`), `tests/test_typing_backends.py:29` (`TmuxBackend`), `tests/test_zero_diff_rewind.py:35-36`, `tools/asr-lab/adapters/{sherpa_stream,whisper_poll}.py`; assigned-but-unused locals `F841` in `tests/pi_t10c_pty.py:907`, `tests/test_daemon.py:5776`, `tests/test_editor_session.py:260,279`, `tests/test_native_lifecycle.py` (5), `tests/test_native_teardown.py` (7), `tests/test_voicectl_recover.py:224,233,241`. Dead code in tests can hide assertions that were meant to use the value (e.g. `tok`/`res` results of the call under test). Low risk, mechanical fix.

## Round-003 fixes — verification

| Round-003 ID | Status | Evidence (this session) |
|---|---|---|
| BUG-001 router vs output scope, legacy `backend="tmux"` | **Fixed** | `[output] backend="tmux"` → `cfg.output.backend=='ydotool'`, `make_backend` → `YdotoolBackend` (no tmux ops); `"auto"` → `TmuxBackend`; `tmux_pane_seed=true` with any non-auto backend → `ValueError`; quoted `"false"` → `TypeError`. README no longer calls `"auto"` recommended; seed is opt-in (`tmux_pane_seed=false` default). |
| BUG-002 seed misindexed joined rows | **Fixed** | Private tmux server journey: caret row exactly `Abc` (ASCII cut), `A🐍🐍bc` (two wide chars, cut by cell column), `bash-5.3$` with a wrapped 54-char line above the caret (round-003 repro) and no text after the caret; rows above kept. |
| BUG-003 ambiguous splits | **Fixed — with a regression (new BUG-001)** | Two pty-attached clients under one pid → `tmux_focus` `ambiguous` (one client → `single`); `TmuxBackend` with an ambiguous state issues keystroke-fallback calls only (no `load-buffer`/`paste-buffer`, no guessed pane). |
| BUG-004 socket cancel −1 | **Fixed** | Production daemon fixture + real `StreamingOutput`: `voicectl cancel` path → `press_backspace(9)` on a 9-char tail, screen clean, idempotent; evdev gesture keeps `press_backspace(8)` after the physical keystroke. |
| BUG-005 vocabulary unimplemented | **Implemented — with new BUG-002/003** | `voicectl vocab` workflow (23 checks green): empty store creates nothing, add/list/remove/use, idempotent repeat, in-list conflict refused, inherited marker, unknown profile → exit 1, malformed store refused byte-identical, `--vocab nosuch` → 64; daemon arms with `--vocab off`, `status` shows `vocabulary: off` armed / `default · hints 0 applied, 0 omitted` idle over the production `ControlServer`; Pi adapter carries `vocabularyProfile` on `editor-start`, Neovim `vocabulary_profile` likewise (adapter suites green). |
| BUG-006 whole-directory run red (torch pollution) | **Fixed by construction (not re-observed)** | `tests/test_cuda_check.py` plants `None` in `sys.modules` for torch/ctranslate2/faster_whisper (autouse) and patches `_ctranslate2_version`; a dedicated test proves the blocker. The whole-directory sweep itself did not complete in this session (see "Not observed"). |
| BUG-007 blind toggle into socket-less nvim | **Fixed for the single-process model; distorted on real 0.12.6** | `Surface(kind="nvim-unreachable")` is refused by `_hotkey_nvim`; on a real v0.12.6 editor without the plugin the surface is `ambiguous` instead (still refused, wrong message) — see BUG-001. |
| BUG-008 Normal-mode hotkey changes mode | **Fixed** | `hotkey.lua:113-116`: non-Insert mode → `vim.notify(... WARN)` + `refused: unsupported_mode`, no `startinsert`; `hotkey_test: ALL GREEN (52 pass)`; ctl hint "Dictation starts from Insert mode only". |
| BUG-009 argparse errors exit 2 | **Fixed** | `status --bogus`, `recover not-a-uuid extra`, `session --copy --extra`, `vocab add` (missing term), `vocab bogus` → 64; `toggle extra` → 64; `--help`/`vocab --help` → 0; daemon down → 2 only for a valid command. |

## What ran green (observed)

- **Type check:** `integrations/pi` `tsc --noEmit` clean.
- **Pi adapter:** `npm test` → 307 pass, 0 fail, 3 skipped (PTY journeys are opt-in).
- **Neovim adapter:** `integrations/neovim/tests/run.sh` → ALL GREEN (vectors + client fake suite, target/guard, splice incl. real PTY undo proof 146 assertions, UI tripwire 172, actions 135, setup 100, native partial 32, hotkey 52, real libuv pipe 21 checks).
- **Journeys over production code:** cancel rewind accounting (4 checks), `voicectl` over the private production control socket (8 checks: status/start/stop/cancel, active-vs-saved vocabulary line, usage-error taxonomy), `voicectl vocab` CLI (23 checks), private-tmux router (7 checks).
- **Lint:** `bash -n` on all shell scripts; `voice_typing/` clean under `ruff F,E9`.

## Not observed in this session (explicitly unverified)

- **Phase 4 whole-directory hermetic pytest sweep** (`pytest tests --ignore test_feed_audio.py --ignore test_streaming.py`) and the **three CI legs** (`test_prompt_engine.py -k raw_hf`, `VT_NVIM_PTY=1 … -k neovim`, `VT_PI_NET=1 … -k pi_net_client`): the background `validate.sh` run was interrupted during phase 4 and was **not re-run**; no result is claimed. `test_daemon.py` collects 297 tests (AGENTS.md still quotes the 2026-11-29 baseline of 292).
- **Real-model suites T1/T8** (`test_feed_audio.py`, `test_streaming.py`): deliberately not run — the GPU held 11.7 of 12 GiB in other processes, so a CUDA model load could not be made safely; `validate.sh` keeps them behind `VT_VALIDATE_CUDA=1`.
- **T11c real-speech benefit** of hotword hints: needs the GPU; unverified. Note also that T11c as scripted disables corrections, which is why BUG-002 was not seen.

## Notes (not counted as issues)

- `voicectl vocab add Linux --instead-of linux` is refused (`same_as_term`, case-insensitive), so a user cannot request case-only normalisation on its own; it only activates alongside some other correction. The PRD is silent on this — a product decision, recorded here for the owner.
- `focus.py` `tmux_clients()` still talks to whichever tmux server `$TMUX` names (the systemd daemon: the default server); named servers (`tmux -L work`) resolve to "not tmux-focused". Pre-existing, opt-in router; documented limitation candidate.

## Recommendations (priority order)

1. **BUG-001:** make `focus.resolve()` count editors, not `nvim` processes (pair each `nvim --embed` core with its TUI sibling / published socket), and add a real-nvim-in-a-pty hotkey journey so the pinned 0.12.6 structure is what the tests model.
2. **BUG-002:** never display a heard spelling that is a live correction candidate without a known right boundary, or apply a pure-correction divergence immediately (its own minimal edit) instead of debouncing it.
3. **BUG-003:** let a profile claim retire a default term's self-rule; validate the merged list at `add`.
4. **BUG-004:** remove the unused imports/locals in `tests/` and `tools/asr-lab/` (and either add `ruff --select F,E9` to the gate or leave it advisory, but decide).
5. Re-run `./validate.sh` end-to-end once the environment allows an uninterrupted ~6-minute run, and record the phase-4 sweep and CI-leg results in `tests/ACCEPTANCE.md`.

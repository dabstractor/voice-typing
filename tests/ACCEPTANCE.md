# Acceptance evidence — voice-typing (PRD §7 definition of done)

This document records the verified evidence for PRD §7 criteria 1–15 plus the §4.2quinquies
media-ducking row (D1 — a §4.2quinquies criterion, deliberately NOT numbered §7.14). It is the
human-readable record criterion 1 requires ("T1–T4, T6 pass, demonstrated by actual command output").

Regenerate the **5 / 6 / 8 / 9 / 10** block by running `./tests/test_idle_and_gpu.sh` and pasting its
`=== ACCEPTANCE EVIDENCE ===` output into the fenced block below. Criteria **1–4** are demonstrated
by the sibling test commands (T1/T2/T3); criterion **7** by `git status` + the README task.

## How to reproduce the 5 / 6 / 8 evidence

```bash
cd /home/dustin/projects/voice-typing
systemctl --user stop voice-typing 2>/dev/null || true   # preflight refuses if it is running
./tests/test_idle_and_gpu.sh                              # ~5–8 min (2 cold inits + 120 s idle + unload waits)
# → prints per-clause PASS/FAIL lines + an '=== ACCEPTANCE EVIDENCE ===' block. Exits 0: every
#   clause PASSES (T6 a/b/c/d lifecycle, T4/criterion 5, criterion 6/8, and the T7 single-model
#   block: one-model greps, mode: lite, VRAM ∈ [512,3072] MiB, armed no-op cancel smoke).
```

Preconditions: models prefetched (`./install.sh`), a CUDA GPU, `jq` +
`/usr/bin/nvidia-smi` present, and a **quiet room** (the test listens to ambient silence on the
real default mic — it does NOT swap the audio source, so ambient speech could produce a real final
and spuriously fail the "no finals" assertion).

> **Cross-checked dossier (single source of truth):** `plan/006_862ee9d6ef41/P1M5T5S1/acceptance_gate.md` — the P1.M5.T5.S1 go/no-go gate. Every row below is cross-referenced there with verdict + evidence + evidence-type (LIVE / STATIC / PAST-LIVE) + source artifact. **Overall verdict: GO — 9/10 PASS on substance; #7 PASS-on-substance (commit sign-off → the Final sign-off (P1.M7.T2.S3) section below); 17/17 source gap audits COMPLIANT; **424 LIVE-green test executions recorded that round (plan 006 dossier — superseded by the re-measured row-1 totals at HEAD `8778fb2` below)**.

## Criteria

| # | Criterion (PRD §7) | Status | Evidence |
|---|--------------------|--------|----------|
| 1 | T1–T4, T6 pass, demonstrated by actual command output | **PARTIAL — 21 NEW failures at HEAD, named in Evidence** (T4/T6 shell proof unchanged) | **LIVE re-measured 2026-11-23 @ HEAD `8778fb2`** (the plan-006 round's arithmetic was 9 + 196 + 219 = **424 LIVE-green** — recorded that round, now superseded): T1 `test_feed_audio.py` **6 passed / 3 failed** (147.2s, real models — `test_daemon_path_emits_latency_line_and_types_nothing` stable-RED at HEAD, NEW: `no 'voice-typing latency:' line emitted`; `test_single_model_construction` + `test_single_model_final_latency_within_budget` red once under machine load (fuzzy-overlap < 0.70 / `t_last_speech=None`), **green on the focused re-run** (117.4s) → FLAKY class, single observations prove nothing); T2 `test_textproc.py` **31/31** (0.02s — the 006 round's "unit 196" grouping is not reproducible, superseded by this standalone count); daemon+recorder mocked **267 passed / 20 failed** (15.5s) — **none of the 20 is G1-classified** (`tests/G1_BASELINE.md`'s 20-row table covers the streaming suites only): 15 fail on the eager-separator shape (expected a standalone `' '` op or trailing-space placement; e.g. `test_on_final_happy_path_appends_space`, `test_on_final_streaming_commit_types_via_engine`, `test_on_final_emits_structured_latency_line`) and 5 on compute-type/device expectations (`float16` vs `float32` — `test_cfg_to_kwargs_cuda_path`, `test_cfg_to_kwargs_calls_resolve_with_cfg_defaults`, `test_resolved_device_unaffected_by_cuda_check_failure`, `test_status_device_reseeded_not_stale_after_child_death`, `test_status_device_reseeded_not_stale_after_idle_unload`) → **all 21 (20 daemon + 1 stable T1, plus 2 T1 flakes green-on-rerun) are NEW failures: reported, escalated, never reconciled away**. Net this session: **304 passed / 23 failed** across the row-1 suites — NOT all-green at HEAD; the T4/T6 lifecycle shell evidence (STATIC, block below) is unaffected. **STATIC + past-live:** T4 + T6 (a/b/c/d lifecycle) via `./tests/test_idle_and_gpu.sh` (block below); T3 via `./tests/e2e_virtual_mic.sh`. Evidence-TYPE split (LIVE vs STATIC vs PAST-LIVE) in the dossier §2. |
| 2 | A pause mid-dictation of ≥3 s loses zero words and does not end the session | **PASS** | `test_pause_keeps_both_halves` **LIVE** real-model (T1b — PAUSE_A + PAUSE_B both transcribed across the 3.0s gap). Drain logic COMPLIANT + 29 mocked drain tests **LIVE**. E2E `utt_pause.wav` halves fuzzy-matched through the real mic **STATIC** (`./tests/e2e_virtual_mic.sh`). Drain-clause caveat: E2E stop lands after all finals → drain guard never fires (test-COVERAGE gap, not source). |
| 3 | Live partials observable in `state.json` while audio plays | **PASS** | `feedback.py` COMPLIANT (38 unit tests **LIVE**); E2E `partials.log` non-empty via `jq -r .partial` DURING playback **STATIC** (`./tests/e2e_virtual_mic.sh`). |
| 4 | Only the daemon's typed output reaches the target — Rev 2: live partial text plus commits (§4.2quater); nothing typed while toggled off (the `listening` gates on partial and commit paths are unchanged) | **PASS** (disarm gate + Rev 2 streaming typing) | Disarm gate: the `listening` flag gates BOTH the partial and commit paths — the commit gate is on_final's first line; the partial gate is `_on_partial`'s first line (BUG-004 / P1.M1.T4.S1), pinned by `test_on_partial_gated_on_listening_stale_partial_after_stop_types_nothing` (mocked **LIVE** in tests/test_daemon.py). E2E CRIT4 `before==after` after `voicectl stop` + one more WAV **STATIC** (`./tests/e2e_virtual_mic.sh`). Rev 2 streaming typing **LIVE** (CUDA-gated real model) — re-measured 2026-11-23 @ `8778fb2`: the suite is **3 passed / 4 failed** (row 11 has the full reconciliation); `test_a_delta_cadence` + `test_b_commit_rewind_exact` are now the **(ii) watch-set reds** of `tests/G1_BASELINE.md` (cadence/rewind properties — NOT typed-output regressions); the LIVE typed-content proof at HEAD is `test_c_pause_join` (typed pieces join fuzzy ≥ 0.80 across the 3 s pause; ends `screen == committed + tail`) + `test_e_cancel` (Backspace rewinds the already-typed text exactly). |
| 5 | Daemon survives ≥2 min of silence with no hallucinated output and trivial CPU use | **PASS** | `textproc.clean()` blocklist PASS (21 unit tests **LIVE**). T4 shell **STATIC = authoritative**: `IDLE_SECS=120`, no-finals double-signal, CPU `avg < 25%` of one core, `kill -0` no-crash (`./tests/test_idle_and_gpu.sh`). Mocked guard **LIVE** (`test_on_final_rejects_hallucination` L667). Past-live CPU **1.67–14 %** (< 25 %). Two-layer mitigation VAD + blocklist. (Block below.) |
| 6 | `voicectl toggle/start/stop/status/quit` all work; systemd user service; starts un-armed; auto-restarts on failure | **PASS** | socket (31) + voicectl (54) COMPLIANT, all **LIVE** unit tests (re-measured 2026-11-23 @ HEAD, G1 re-run — the plan-006 counts socket 35 / voicectl 32 / systemd 15 / status_sh 5 predate the delta tests and are round-attributed to the plan-006 dossier). systemd unit suite at HEAD = **15 passed / 1 failed** — the 1 is `test_hypr_binds_use_portable_home_launcher`, a **PRE-EXISTING red** (the Rev-3 halt bind `SUPER ALT, Escape → systemctl --user stop` landed pre-baseline in `0e7dd05` and invokes systemctl directly, so the every-bind-launches-voicectl assert trips; named + escalated in the sign-off, never reclassified, never "fixed" by a docs task). daemon lazy-boot/status/dead-child **mocked LIVE**. Unit `ExecStart → launch_daemon.sh` + `Restart=on-failure` **STATIC** grep in `./tests/test_idle_and_gpu.sh`. VT-003/VT-004 fixed in-source; VT-001 = doc-drift only (→ P1.M6.T1.S2). (Block below.) |
| 7 | Everything committed to git; README documents install / hotkey / config / troubleshooting / CPU-only mode | **PASS-on-substance** (commit sign-off → the `## Final sign-off (P1.M7.T2.S3)` section below) | README sections PRESENT + committed (line map re-swept at HEAD: Install :22, Hotkey :82, Upgrading-from-Rev-1 :117, Streaming :134, Media ducking :204, Bulk text delivery :251, Feedback :324, Configuration :343, CPU-only :405, Troubleshooting :432–531, Logs/status :532). Impl + tests committed (verify commits `361111a`…`d720df5`; the delta changeset sits on `main` — see the sign-off below). `git status --short`: tree clean of shipped impl/doc files. Formal "everything committed" sign-off: the `## Final sign-off (P1.M7.T2.S3)` section below (incl. this gate's deliverables). |
| 8 | No network access needed at runtime (models cached by install) | **PASS** | install/prefetch/launch_daemon COMPLIANT. `./tests/test_idle_and_gpu.sh` L455-458 greps daemon log (launched via production path — no pre-set env) for ZERO `HTTP Request: GET https://huggingface.co` lines (**non-circular**; offline vars from `launch_daemon.sh` exports L71/L72). HF cache 4 repos ≈3.69 GB live. (Block below.) |
| 9 | After `auto_unload_idle_seconds` of disarmed idle, the recorder unloads (~0 VRAM via `nvidia-smi`) and a later arm reloads; teardown is bounded (seconds, no 90 s hang) | **PASS** | lifecycle COMPLIANT (all 4 sub-audits). T6(d) 4-state **STATIC** = sole real-CUDA proof (`./tests/test_idle_and_gpu.sh`): daemon tree ABSENT after idle-unload (`total=0`), PRESENT again after re-arm reload. daemon idle-unload/bounded-shutdown/single-flight/concurrent-stop **mocked LIVE**. BUG-1 SIGTERM hang FIXED (`84f03e8`); teardown ≤~9s < `TimeoutStopSec=15`. (Block below.) |
| 10 | **Single-model arming (Rev 2, §4.2quater):** `voicectl toggle` arms the engine using ONLY `lite_model` — small.en is the sole model (it produces BOTH the live partial text and the finals; the large-model worker never loads, ~half the old two-model VRAM); there is no second mode and no mode switch; the silence gate is `asr.lite_post_speech_silence_duration` (Rev 2 default `0.8`); the graceful drain is unchanged; `status` + `state.json` report `mode` (constant `"lite"`) | **PASS** (unit + mocked LIVE + real-model LIVE; VRAM evidence REGENERATED — block below) | Single-model suite COMPLIANT (S1/S2 landed; S3 trimmed ctl to the then-5-command surface (Rev 2; seven commands today — `cancel` and `session` landed later)). Mocked **LIVE** (fast suite): `test_cfg_to_kwargs_single_model_fills_both_slots`, `test_cfg_to_kwargs_uses_lite_post_speech_silence_duration`, `test_start_arms_single_construction_and_sets_lite_mode`, `test_toggle_is_involution_single_mode`, `test_status_snapshot_has_single_model_key`, `test_dispatch_lite_commands_are_now_unknown` (all `tests/test_daemon.py`) + `test_repo_config_lite_model_comment_names_end_state_binds` (`tests/test_config_repo_default.py`). Real-model one-model invariant **LIVE** (CUDA-gated): `tests/test_feed_audio.py::test_single_model_construction` (filtered kwargs: `model == realtime_model_type`, `use_main_model_for_realtime=True` on the REAL recorder) + finals ≥ 0.70 fuzzy on small.en; `test_single_model_final_latency_within_budget` final ≤ 1500 ms best-of-3 (PRD §6 T1e; re-measured 2026-11-23 @ `8778fb2`: both tests red once under machine load — `test_single_model_construction` fuzzy-overlap, `test_single_model_final_latency_within_budget` `t_last_speech=None` — and **green on the focused re-run** (1 failed / 2 passed, 117.4s) → FLAKY class per the G1 discipline; row 1 names them). Real-process VRAM proof **REGENERATED (LIVE)** — the `./tests/test_idle_and_gpu.sh` T7 single-model block: startup line `voice-typing device resolved: device=cuda compute_type=float16 model=small.en` present, ZERO `distil-large-v3` anywhere in daemon.log (no large-model worker), `mode: lite` in status, armed VRAM **890 MiB** ∈ [512,3072] MiB (evidence block below). Silence gate = `asr.lite_post_speech_silence_duration` (default 0.8); graceful drain unchanged (29 mocked drain tests in `tests/test_daemon.py` — the shell test cannot prove drain without speech); `status` + `state.json` report `mode` (constant `"lite"`). The old T7 ≥70% finals bar is **subsumed** by `tests/test_streaming.py`'s ≥0.80 typed-screen-content asserts (same real small.en — stronger bar; that suite's 0.80 contract is untouched). |
| 11 | **Streaming (§4.2quater):** while speaking, words are typed into the focused window continuously (≥1 update/500 ms, T8a); commits revise in place (T8b); a mid-paragraph fragment never starts with a capital nor ends with a spurious period (T8c); Backspace mid-fragment cancels it — text rewound, mic still armed (T8e); stranded fragments freeze, never auto-delete (T8g); `output.streaming=false` restores Rev 1 append-only behavior | **PARTIAL — 2 NEW failures** (all other reds = the pre-classified `tests/G1_BASELINE.md` set; nothing hidden, nothing skipped) | Re-measured 2026-11-23 @ HEAD `8778fb2` — the row's former all-green claims ("7 of 7 streaming", "77 trio-green") were measured at an earlier HEAD and are **superseded**; every red is reconciled **by name** against `tests/G1_BASELINE.md`'s 20-row classification (no parity faking: no skips, no expectation edits). **CUDA-gated `tests/test_streaming.py` = 3 passed / 4 failed** (105.7s, real small.en — matches G1's 3-run flake-table baseline): `test_c_pause_join` / `test_d_decode_prompts` / `test_e_cancel` pass; `test_a_delta_cadence` (typed deltas ≥1 per 500 ms) + `test_b_commit_rewind_exact` (in-place revision) red = the two **(ii) watch-set** reds — stable red in ALL recorded G1 observations; `test_f_user_key_freeze` red = **(i)/F1** legacy lazy-separator (the deferred separator, got `[]`); `test_g_stranded_tail` red = **(i)/F5 FLAKY** class (5F/2P over the recorded population — single observations prove nothing). **Mocked trio** (`timeout 120 uv run pytest tests/test_streaming_commit.py tests/test_streaming_core.py tests/test_streaming_freeze.py -q --tb=line`) = **76 passed / 16 failed** (0.05s): the 16 reds are **exactly** G1's classified (i) fast set (commit×10, core×2, freeze×4; names match the 20-row table byte-for-byte) — zero NEW (the research note's predicted 76/18 did NOT reproduce at this HEAD; this session's measurement is authoritative). Rollback hatch (`output.streaming=false` → Rev 1 append-only) green: `test_on_final_streaming_false_is_verbatim_rev1_hatch` (`tests/test_daemon.py:4747`) + `test_commit_disabled_is_a_noop` (`tests/test_streaming_commit.py:329`). **Daemon `-k` regression run** (`timeout 300 uv run pytest tests/test_daemon.py -q -k "rejected_final_recovers or cancel_then_next_utterance or stop_after_cancel or on_partial_gated or user_keypress_frozen or cancel_suppression_drops or next_utterance_after_cancel" --tb=no`) = **5 passed / 2 failed**; the 2 reds are **NEW failures — not in G1's 20-row table** (G1 covers the streaming suites only), reported + escalated to the G1 owners, never reclassified here: `test_cancel_suppression_drops_racing_final_and_clears_on_sentinel` (expected `['fresh sentence', ' ']`, got `['fresh sentence ']`) + `test_on_final_user_keypress_frozen_commit_absorbs_then_unfreezes` (expected `['hello wor', ' ']`, got `['hello wor']`) — both eager-separator-shaped (HEAD's lazy separator glues the space into the next payload). Still green in that run: rejected-final recovery `test_rejected_final_recovers_at_next_speech_with_cue` + `test_on_final_streaming_rejected_final_freezes_tail_and_keeps_bookkeeping` (BUG-001; T8g tail frozen as-is, never auto-deleted, typing resumes at next speech); the re-said sentence after Backspace-cancel streams live — `test_cancel_then_next_utterance_streams_live_daemon_level` (BUG-002; T8a/T8e; the engine pins sit in the trio: `test_resume_clears_post_cancel_suppression` green, `test_cancel_then_resume_restores_live_delta_typing` (i)/F1 RED); extends-match case-insensitive pins `test_capitalized_partial_equal_length_case_only_diff_is_noop` (core) + `test_commit_extend_matches_case_insensitively` (commit) green (BUG-008; T8a; `test_mid_sentence_capitalized_partials_extend_case_insensitively` is (i)/F1 RED). The (i)-RED bugfix pins fail only on their eager-separator EXPECTATIONS, not their behaviors — e.g. `test_rejected_final_freeze_lives_until_resume_then_next_utterance_types` (`assert 3 > 3`: the post-resume empty-delta commit now types zero keystrokes by the lazy contract); reconciling them is G1's separately-decided change, never a side effect of a task. |
| 12 | **Cancel fallback:** with evdev unavailable, `voicectl cancel` performs the same rewind over the socket (T8e) and the daemon logs the listener failure once at arm | **PASS with 3 NEW daemon-level reds named in Evidence** (core cancel claims all green) | Same rewind over the socket: `tests/test_streaming.py::test_e_cancel` (cancel performs the identical rewind — `press_backspace(len(tail)−1)`, buffered audio dropped, `listening` stays on, a second cancel is a no-op) + socket surface `test_dispatch_cancel_routes_to_daemon_cancel_and_returns_shape` (`tests/test_control_socket.py:326`, green). Evdev-unavailable fallback: `voicectl cancel` armed no-op smoke — **REGENERATED shell evidence** (`[PASS] T7 cancel smoke` line + evidence block below; recorded run). Listener failure logged once at arm: `test_zero_keyboard_warning_fires_once_at_first_arm` (`tests/test_key_listener.py:459`, green). Re-said sentence after a cancel streams live (BUG-002): `test_cancel_then_next_utterance_streams_live_daemon_level` + `test_cancel_suppression_drops_racing_final_and_clears_on_sentinel` (tests/test_daemon.py, mocked **LIVE** — they drive `daemon.cancel()`, the same path `voicectl cancel` routes to). Cancel-then-stop disarms immediately — no ~5 s drain (BUG-007): `test_stop_after_cancel_disarms_immediately` + `test_next_utterance_after_cancel_rearms_final_pending` (tests/test_daemon.py); re-measured 2026-11-23 @ `8778fb2`: `timeout 300 uv run pytest tests/test_daemon.py -q -k "cancel_then_next_utterance or cancel_suppression_drops or stop_after_cancel or next_utterance_after_cancel"` → **3 passed / 1 failed** — the 1 is `test_cancel_suppression_drops_racing_final_and_clears_on_sentinel`, the NEW eager-separator-shaped red named in row 11. **D3 regression coverage (names verified at HEAD, re-measured)** — D3.2 auto-repeat compensation: `test_autorepeat_ignored` + `test_repeated_backspace_presses_route_one_cancel_each` (`tests/test_key_listener.py`, green); D3.3 suppression-window latch bound (the 4× incident sequence → drop-cap force-close + sentinel self-heal): `test_cancel_suppression_drop_cap_force_closes_window_and_processes_final`, `test_arm_clears_stale_cancel_suppression`, `test_fresh_arm_clears_suppress_since`, `test_cancel_suppression_repress_restamp_does_not_reset_drop_counter`, `test_cancel_suppression_drop_counter_resets_on_sentinel_close` (green); one re-run command: `timeout 300 uv run pytest tests/test_daemon.py tests/test_key_listener.py -q -k "autorepeat or suppression or sentinel or repeated_backspace" --tb=no` → **7 passed / 3 failed**; the 3 reds are **NEW failures, not in G1's table** (same eager-separator shape — the post-close/self-heal commit types the glued-separator payload instead of the eager standalone `' '` op), named + escalated, never reclassified: `test_cancel_suppression_drops_racing_final_and_clears_on_sentinel` (row 11's NEW red) + `test_lost_sentinel_self_heals_after_timeout` (the self-heal itself fired — `suppression window open >5.0s … closing the window and processing this final` WARNING logged — the typed-list assert carries the separator expectation) + `test_sentinel_consume_clears_suppress_since` (same shape). Core claims re-verified unchanged: socket rewind identical (`tests/test_streaming.py::test_e_cancel` green), second cancel a no-op (green), listener failure logged once at arm (`test_zero_keyboard_warning_fires_once_at_first_arm`, `tests/test_key_listener.py:459` — whole file green in the 2026-11-23 re-run: key_listener + control_socket = **64 passed**). |
| D1 | **Media ducking (§4.2quinquies — NOT a §7 row):** music playing → arm → pauses ≤~1 s and resumes at stop; `duck_mode="volume"` ducks to `duck_volume_pct` and restores exactly; user media/volume changes mid-dictation never overridden; `duck_mode="off"` byte-identical to pre-D1; flipped default engages with no `[audio]` key | **PASS** | Scripted-LIVE 2026-11-23 (HEAD `b9da1eb` at recording): `timeout 900 bash tests/d1_duck_evidence.sh` → exit 0, **12/12 scenario checks** — the five §4.2quinquies acceptance rows mapped to scripted checks incl. **107 ms** MPRIS pause after arm-return (resume at stop, also 107 ms) and the exact 40%→15%→40% volume cycle; sovereignty ×4 (user-resume honored, user-paused stays paused, mid-arm 60% kept); `off` = zero `ducking:` journal lines; default engages with `[audio]` omitted (post-flip default `mpris`). Evidence: `tests/D1_DUCK_EVIDENCE.md` (journal-line excerpts verbatim; re-runnable command above). Unit: mocked-backend `tests/test_ducking.py` + `test_ducking_mpris.py` + `test_ducking_volume.py` + `test_ducking_async.py` = **69 passed** (17.6s, re-measured @ `8778fb2`). |
| 13 | **Bulk text (§4.2sexies):** with `delivery="bulk-text"` every recognition update is visible in the focused field with no character-typing fallback; corrections replace verified owned text in one visible edit; unchanged results emit zero edits; any takeover/refusal/unknown stops delivery without retries or post-stop writes; `voicectl session [--copy]` recovers the last nonempty session; graduation to default requires G3+G6 — until then opt-in with claims reported unverified | **PASS-as-specified: shipped OPT-IN, claims reported UNVERIFIED** (G6: STAY OPT-IN) | Mode live behind `output.delivery="bulk-text"` (default `"stream-edit"` unchanged — the G6 consequence executed). Evidence (recorded lab registers, read-only): G2 controller gate **13/13** fake-target traces (`plan/008_a47116bb2b79/architecture/g2_gate_record.md`); G3 field matrix with honest rows — GTK-class full, pi-prompt **not verified** (visibility instrumentation absent; `passed:true` still counts unverified per R.2), browser insert-only (correction **REFUSED** by the ownership guard), `edit-count-law` **FAILED** ("warm-up overcount") (`g3_field_matrix.md`, `pi_row_verdicts.jsonl` 24 rows, `editor_browser_row_verdicts.jsonl` 17 rows); G4 clipboard gate L1 unprovable → refuse, L2–L6 verified (`g4_clipboard_verdicts.jsonl`); G5 timing BOTH routes failing — im-gtk backlog sustained (20 inserts / 0 corrections < 100 floor), pi-ghostty speech→visible 12.6 s median (`tests/G5_TIMING_EVIDENCE.md`); **`G6 DECISION: STAY OPT-IN (unmet: A-g3-matrix, B-integrity, C-g5-timing, D-sessions)`** — 0 of ≥3 operator writing sessions (`tests/G6_WRITING_SESSIONS.md`; decision line verbatim from `tests/G6_GRADUATION.md`); re-derive: `timeout 60 .venv/bin/python tests/g6_assessment.py`. `voicectl session [--copy]`: unit-tested (`tests/test_voicectl.py` session block), prints the recovered text exactly (no added newline), exit 1 when no completed session exists, `--copy` stages the Wayland clipboard + prints `copied N chars` and is a usage error (64) with any non-session command. |
| 14 | **Editor integrations (§4.8.1):** T10a–c must pass and T10d results reported before claiming completion — T10a priming/compatibility, T10b native v1 lifecycle/recovery on the control socket, T10c real-editor qualification, T10d operator opt-in checklist | **PARTIAL — T10a/b PASS (automated, hermetic); T10c PASS for Pi + stock Pi-Bolt (P1.M2.T3.S2, isolated PTYs); T10c Neovim PASS (P1.M2.T3.S3, isolated PTYs, 9/9 scenarios; named undo-granularity deviation OBS-2); T10d PENDING — opt-in checklist published (P1.M2.T3.S4)** | T10a **311/311** + T10b **167/167** + generic-migration **125/127** + daemon CPU baseline **271 passed / 20 failed** with the FAILED-name set **identical** to the `tests/G1_BASELINE.md` CPU addendum inventory (zero NEW, zero GONE, zero skips) — all **LIVE** 2026-11-28 @ HEAD `8ab3fb3` under AGENTS.md dual timeouts (inner GNU `timeout` + bounded capture). Commands, FAILED-name classifications and the unresolved list: the `## T10a/b + generic regression gate (P1.M2.T3.S1, 2026-11-28 @ HEAD 8ab3fb3)` section below. T10c (real editors in PTYs) for Pi + stock Pi-Bolt is **PASS** — P1.M2.T3.S2, isolated PTYs, 8/8 scenarios per binary, blockers none (the `## T10c — Pi + stock Pi-Bolt (P1.M2.T3.S2, 2026-11-28 @ HEAD 48e339f)` section below); T10c Neovim is P1.M2.T3.S3 — **PASS** (9/9 isolated-PTY scenarios on nvim v0.12.6; named deviation OBS-2 recorded in the `## T10c — Neovim` section below) and T10d (operator checklist) is P1.M2.T3.S4 — deliberately NOT run here (no desktop, editor, device, service, or model touched; hermeticity tripwires in the T10b suites all green). Generic-migration caveat: 2 `test_systemd_unit.py` reds named + classified in the section below (stale landed test needles vs install.sh's correct 8-command usage line; product surface correct, escalated to the owning task — never edited to green here). T10d: see "## T10d — operator opt-in checklist and T10 status (P1.M2.T3.S4, 2026-12-16 @ HEAD `e14867f`)" — D0–D6, all PENDING. |
| 15 | **Personal vocabulary (§4.11):** a single command saves a term; the next session uses it without restart/reload/seed; optional corrections produce the chosen spelling in accepted finals; profile scope and opt-out are easy to inspect and change; T11a–b must pass and T11c must demonstrate a recognition benefit on representative domain speech before claiming the hint path works on that model | **PARTIAL — T11a PASS · T11b PASS (automated, hermetic) · T11c NOT RUN (gpu_busy) — hint benefit NOT demonstrated on this model; explicit `--instead-of` corrections fully supported and tested** | T11a/T11b: every §4.11 sentence → cited test in `plan/010_8767744c76e2/architecture/t11_coverage_matrix.md` (`tests/test_vocabulary_store.py`, `tests/test_voicectl_vocab.py`, `tests/test_vocabulary_correct.py`, `tests/test_prompt_engine.py`, `tests/test_daemon_vocab.py`, `tests/test_recorder_host.py`, `tests/test_native_vocab_profile.py`; adapter parity closed P1.M1.T4.S1). T11c: `plan/010_8767744c76e2/architecture/t11c_results.md` — `Status: NOT RUN`, `reason: gpu_busy` (`free 573 MiB < required 3072 MiB`), generated 2026-12-16T19:23:17Z; alias confirmation "Not run — no record was produced". Re-run when VRAM frees — never fabricated. README §Personal vocabulary + adapter docs describe the shipped CLI/`vocabulary_profile` contract; `config.toml` carries NO vocabulary key (§4.5 store-only). (@`ddbaf1f`, 2026-12-16) |

### Evidence block — criteria 5, 6, 8, 9, 10 (verbatim from a passing `./tests/test_idle_and_gpu.sh`)

Captured on Arch Linux, kernel 7.2.7-arch1-1, NVIDIA GeForce RTX 3080 Ti (driver 615.71.09), all
faster-whisper repos prefetched under `~/.cache/huggingface/hub/` by `./install.sh`.

```
=== ACCEPTANCE EVIDENCE (paste into tests/ACCEPTANCE.md, criteria 5/6/8/9/10) ===
run1_daemon_log: /tmp/tmp.8OEnmIJcem/daemon.log
run2_daemon_log: /tmp/tmp.8OEnmIJcem/daemon2.log
idle_seconds: 120
cpu_avg_pct_of_one_core: 2.83
T6 (a) boot (absent):        0 
T6 (b) armed (present):      890 3099301
T6 (c) disarmed (present):   890 3099301
T6 (d) run2 boot (absent):   0 
T6 (d) active at stop:       890 3113149
T6 (d) after idle-unload:    0 
T6 (d) after re-arm reload:  890 3114222
T7 one-model grep:            2026-10-03 21:00:57,779 INFO __main__: voice-typing device resolved: device=cuda compute_type=float16 model=small.en (no distil-large-v3 in daemon.log)
T7 armed VRAM (single-model): 890 3099301
T7 mode:                      mode: lite
T7 cancel smoke:              ok (no-op, listening on)
voicectl_status (run 1 post-run):
  listening: off
  mode: lite
  phase: idle
  partial: 
  last: 
  uptime: 122.888s
  device: cuda (float32)
  mic: ok
  context-prompt: on
systemd_unit:
  ExecStart=__REPO__/voice_typing/launch_daemon.sh
  Restart=on-failure
offline_env: via launch_daemon.sh exports (HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1); daemon.log HF-request grep: CLEAN
=== END ACCEPTANCE EVIDENCE ===
```

Each `T6 (...)` line is `<total_MiB> <matched_pids_csv>` from `nvidia-smi --query-compute-apps`
filtered to the daemon's descendant tree: `total=0` (empty pids) = ABSENT (~0 VRAM); `total` in
[512, 3072] MiB = PRESENT (the ONE small.en model resident — Rev 2 single-mode; 890 MiB measured
this run). The `T7` lines are the single-model arming proof (criterion #10) + the armed no-op
cancel smoke (criterion #12's shell evidence); `voicectl status` NO LONGER prints a `models:`
line — the field order is listening / mode / phase / partial / last / uptime / device / mic /
context-prompt. (Regenerate with `./tests/test_idle_and_gpu.sh`.)

**T6(d-gone) PASSES via the subprocess recorder host (P1.M3.T2.S2 re-plan).** The daemon process
NEVER touches CUDA — the entire `AudioToTextRecorder` (final model + realtime model + VAD +
cuda_check) is constructed + owned in a managed CHILD subprocess (`voice_typing/recorder_host.py`
`RecorderHost`). The daemon spawns the child on first arm and terminates the child PROCESS GROUP
(`os.setsid` in the child + `os.killpg` in the daemon) on idle-unload/quit. Terminating the child
releases ALL VRAM (including the realtime-model CUDA primary context that previously stayed
resident on the daemon PID — the root cause of the 258 MiB residual). The daemon tree is therefore
ABSENT from nvidia-smi after idle-unload (`total = 0`) while the daemon keeps running, satisfying
PRD §7.9 + §6 T6(d). A re-arm respawns the child → reloads → PRESENT again.

Per-criterion PASS lines printed by the same run:

```
[PASS] T6 (a) boot: lazy-load ~0 VRAM: daemon tree ABSENT from nvidia-smi (~0 VRAM) [0 ]
[PASS] criterion 8 (no-network guard): daemon.log has ZERO 'HTTP Request: GET https://huggingface.co' lines (production path offline)
[PASS] criterion 6 (un-armed boot): daemon started NOT-listening
[PASS] criterion 6 (voicectl toggle): toggle on/off ok
[PASS] T6 (b) armed: resident: daemon tree PRESENT, total=890 MiB (512-3072) [890 3099301]
[PASS] criterion 5 (no hallucination): no finals, last_final unchanged across 120s
[PASS] criterion 5 (no crash): daemon alive after 120s
[PASS] criterion 5 (CPU): avg 2.83% of one core (< 25%)
[PASS] T6 (c) disarmed: still resident: daemon tree PRESENT, total=890 MiB (512-3072) [890 3099301]
[PASS] criterion 6 (unit ExecStart): ExecStart=__REPO__/voice_typing/launch_daemon.sh
[PASS] criterion 6 (unit Restart): Restart=on-failure
[PASS] criterion 8 (no network): daemon.log has ZERO 'HTTP Request: GET https://huggingface.co' lines (offline via launch_daemon.sh, not a test pre-set)
[PASS] T6 (boot, run 2): daemon tree ABSENT from nvidia-smi (~0 VRAM) [0 ]
[PASS] T6 (armed, run 2): daemon tree PRESENT, total=890 MiB (512-3072) [890 3113149]
[PASS] T6 (d) after 5s idle-unload: ~0 VRAM reclaimed (daemon still alive): daemon tree ABSENT from nvidia-smi (~0 VRAM) [0 ]
[PASS] T6 (d) re-arm reloads: resident again: daemon tree PRESENT, total=890 MiB (512-3072) [890 3114222]
[PASS] T7 one-model (log): device=cuda compute_type=float16 model=small.en
[PASS] T7 one-model: small.en sole model (no distil-large-v3 anywhere in daemon.log)
[PASS] T7 status: mode: lite (constant single-mode)
[PASS] T7 armed VRAM (single-model): 890 MiB in [512,3072] [890 3099301]
[PASS] T7 cancel smoke: voicectl cancel ok (no-op, no tail in flight), listening stays on
=== IDLE+GPU PASS (criteria 5, 6, 8; T6 a/b/c/d lifecycle; T7 single-model arming) ===
```

## Notes on the method

- **T4 CPU sampling** uses `/proc/<pid>/stat` (utime + stime, fields 14/15 via the last-`)` split,
  summed over the daemon's process tree, divided by `CLK_TCK` and elapsed wall-seconds). `pidstat`
  / `sysstat` is not installed; `/proc` is the zero-dependency path. The percentage is of **one**
  core (not divided by `nproc`) — PRD §6 T4 says "< 25 % of one core".
- **T6 GPU residency** is the **4-part lazy-load lifecycle** (PRD §6 T6 a/b/c/d + §4.2bis + §7.9),
  observed via `nvidia-smi --query-compute-apps=pid,used_memory` (a comma-safe 2-column query —
  `process_name` is deliberately omitted because it can contain commas) filtered to the daemon's
  **descendant process tree**: (a) at boot with NO arm the tree is **ABSENT** (~0 VRAM — the lazy-load
  guarantee; the recorder is built on the first arm, not at boot); (b) after `voicectl start` it is
  **PRESENT** with Σ used_memory ∈ [512, 3072] MiB (the ONE small.en model resident — Rev 2
  single-mode; 890 MiB measured on the regenerated run); (c) after `voicectl stop` it is
  **STILL PRESENT** (models stay resident for instant re-arm — stop does NOT unload); (d) after
  `auto_unload_idle_seconds` of disarmed idle it is **GONE** (~0 VRAM reclaimed), then a later
  `voicectl start` **reloads** → **PRESENT** again. PID presence/absence is the hard signal (the CUDA
  context); the memory range is secondary corroboration. The test runs **two daemon invocations**:
  run 1 uses the default 1800 s threshold (so T4's 120 s armed window never triggers unload and T6(c)
  stays resident) for T6(a/b/c) + T4; run 2 overrides `[asr] auto_unload_idle_seconds = 5.0` (a second
  `XDG_CONFIG_HOME` dir — only that one key differs, every other `[asr]` field inherits the same
  defaults) for T6(d). The GPU routinely hosts unrelated compute apps (e.g. a browser GPU process, or
  a parallel test daemon), so only rows whose PID is in the daemon tree are counted. The (d-gone)
  transition is **polled** (every 0.5 s up to a ~25 s ceiling), not a fixed `sleep 7` — the contract's
  literal "7 s" under-budgets the 1 s watchdog tick + 5 s threshold + ≤5 s single-flight teardown + driver
  accounting lag. T6(d-gone) relies on the daemon terminating the recorder-host CHILD PROCESS
  GROUP (the child owns ALL CUDA contexts — the daemon process never touches CUDA, so killing the
  child releases ALL VRAM while the daemon lives); if it ever FAILS, a grandchild orphaned — debug
  the process-group teardown (os.setsid/os.killpg in voice_typing/recorder_host.py), do NOT weaken
  the assertion.
- **T7 single-model arming (acceptance #10/#12)** re-arms the daemon after T6(c) and asserts the
  collapsed Rev 2 reality on the REAL host: the startup line `voice-typing device resolved:
  device=cuda compute_type=float16 model=small.en` (fires ONCE at startup via the cuda_check
  driver probe) with ZERO `distil-large-v3` matches anywhere in daemon.log (no large-model
  worker), `mode: lite` in `voicectl status` while armed (a Rev 2 constant — there is no second
  mode and no mode switch), armed VRAM inside the single-model [512, 3072] MiB window (one
  small.en ≈ 0.5–3 GB; the old two-model [1024, 5120] window would spuriously fail the low end
  and admit a two-model regression at the high end), and an armed no-op `voicectl cancel` smoke
  (cancel with no tail in flight returns ok and keeps `listening: on`, idempotent — PRD
  §4.2quater; acceptance #12's shell evidence).
- **Criterion 8** is a **non-circular** proof (bugfix Issue 1): the test does NOT pre-set the offline
  env vars. It launches the daemon via `launch_daemon.sh` (the production path — the wrapper exports
  `HF_HUB_OFFLINE=1`/`TRANSFORMERS_OFFLINE=1`), then greps the daemon log for
  `HTTP Request: GET https://huggingface.co` and fails if any are found. Because the test itself does
  not supply the variable, a regression that removes the wrapper exports surfaces here. (The earlier
  "ran under HF_HUB_OFFLINE=1" framing was circular — it passed only because the test set the variable
  production omitted.)
- **Cleanup** (`tests/test_idle_and_gpu.sh` trap) guarantees the daemon process is gone
  and the temp dir is removed on every exit path — PASS, error, and
  Ctrl-C (`SIGINT`). The default audio source is never touched (this test listens to ambient room
  silence on the real mic).

- **Regression-test coverage (bugfix Issues 1–3).** The SIGTERM/systemctl-stop teardown path now has
  explicit automated coverage — `test_concurrent_request_shutdown_and_shutdown_only_one_stop`
  (`tests/test_daemon.py`) drives `request_shutdown()` (the signal-handler thread) and `shutdown()`
  (the main-thread `finally`) **concurrently** against a live armed daemon and asserts that exactly
  ONE `host.stop()` runs and the teardown stays bounded in time (the daemon single-flight of
  P1.M1.T2.S1 + the ≤5 s per-call budget of P1.M1.T2.S2; the recorder-host-level single-flight is
  covered by `test_concurrent_stop_calls_share_one_teardown` in `tests/test_recorder_host.py`).
  Previously only the `voicectl quit` path was exercised — which is exactly why Issue 1 (the SIGTERM
  double-teardown hang → SIGKILL + `Failed with result 'timeout'`) slipped through. Issue 2 (`phase`
  stuck `listening`/`speaking` after disarm) and Issue 3 (silent recorder-host child crash leaving
  `listening: on`) likewise now have regression tests in `tests/test_daemon.py`:
  `test_disarm_resets_phase_to_idle`, `test_toggle_off_resets_phase_to_idle`, and
  `test_auto_stop_resets_phase_to_idle` (Issue 2); `test_run_loop_detects_dead_host_and_transitions_to_unloaded`,
  `test_load_host_respawns_after_dead_child`, and `test_status_reports_unloaded_after_child_death`
  (Issue 3).

## Final sign-off (P1.M7.T2.S3) — delta changeset consistency sweep

Recorded 2026-11-23/24 at HEAD `eb4cd58` (`git rev-parse --short HEAD`). Delta acceptance #4:
AGENTS.md discipline held (two-layer timeouts on every command; daemon never foregrounded;
bounded scratch, torn down); everything committed to `main` with sensible messages. Mode B:
this section verifies the doc sweep itself — every check below was executed this session and
is re-runnable as written.

### Surfaces walked (verdict per surface)

| Surface | Verdict | Checks performed (commands/files) |
|---|---|---|
| README.md | FIXED (3 claims) · rest CLEAN | config-table rows asserted against `config.py` dataclass defaults (duck_mode/duck_volume_pct/delivery/streaming — all match); ducking section vs `tests/D1_DUCK_EVIDENCE.md` (journal lines, 107 ms, sovereignty); bulk framing vs `G6_GRADUATION.md:27` verbatim; field-class matrix vs `g3_field_matrix.md:20-24` (versions intact, no row upgraded); CPU-only vs `daemon.py:279`/cuda_check; anchors re-validated; over-claim phrase grep clean. Fixes: `compute_type` "not a config key/float32-derived" prose corrected (IS `asr.compute_type`, default `"float16"` — `config.py:57`, consumed at `daemon.py:279`; stale story from the superseded 48a7eb9 era); honest `asr.compute_type` row added to the config table; status sample `cuda (float32)` → `cuda (float16)` (`ctl.py:173` format) |
| tests/ACCEPTANCE.md (14 rows) | FIXED (4) · rest CLEAN | row-claims vs cited evidence; totals round-attribution; LIVE/STATIC/PAST-LIVE typing intact; G6 line verbatim; stale-number greps clean. Fixes: row-7 sign-off pointer (dead plan-006 id) → this section (3 sites incl. header blockquote); row-7 README line map refreshed; row-6 counts re-measured (socket 31, voicectl 54) with the systemd red NAMED (below); row-10 "5-command surface" historical wording → seven-today |
| config.toml comments | CLEAN | key set + defaults lockstep vs `config.py` (pinned green by `test_config` 69 + `test_config_repo_default` 3 in the G1 re-run); no comment implies bulk-text is default or verified; `compute_type = "float16"` comment matches code; ZERO value edits |
| voicectl --help + install.sh usage | CLEAN | `timeout 15 .venv/bin/voicectl --help` enumerated vs `_COMMANDS` (`ctl.py:49`) — all 7 commands named, none invented; epilog (:333) matches; install.sh usage line (:209) lists all 7 + `session [--copy]` hint matching ctl semantics; PRP's "lite commands missing from epilog" suspect CLEARED — lite names are deliberately alias-only (`ctl.py:56-62`), correctly absent from help surfaces; `bash -n install.sh` pass |

### No-over-claiming audit

G6 decision line verbatim-checked in the dossier (exactly 1 occurrence, byte-identical to
`tests/G6_GRADUATION.md:27`); no G3-matrix register row upgraded anywhere (README matrix,
row 13, and the register agree: GTK full, pi-prompt unverified, browser insert-only +
correction REFUSED, foot/kitty insert-only, ghostty blocked→fallback, Hyprland relay
unverified). Stale-number greps (the old 7-of-7 streaming claim, the 77-passed trio claim,
bare 424 totals): zero live hits; the two 424 mentions are
round-attributed to the plan-006 dossier ("superseded"). Bulk-text framing stays
opt-in/unverified on every surface that mentions it ("Status: opt-in and unverified",
"unverified until G6"); over-claim phrase grep ("works on Wayland", "production-ready",
"fully verified") — zero hits.

### G1 watch set — no unexplained new failures

15-suite re-run at the sweep's code state (tree = `dbe7121`; identical code/test inputs at
HEAD `eb4cd58` — the sweep's deltas on top are doc/plan prose only), baseline-parity methodology (`timeout 300 uv run pytest
<file> -q --tb=line`, one file per call): **430 passed / 20 failed** (baseline 380/19).
**16 fast (i) reds = the exact named set** (commit×10, core×2, freeze×4 — 20-row table match,
byte-for-byte). Watch set (ii): `test_a_delta_cadence` + `test_b_commit_rewind_exact` red as
recorded (stable-red). `test_f_user_key_freeze` red (i)/F1 as recorded.
`test_g_stranded_tail` **FAILED this run — FLAKY class** (population now 5F/2P over 7
observations; a single flip proves nothing in either direction). **NEW failures: none.**
Drift explained: +51 passing tests = changeset-added tests (`git diff d78ff95..HEAD`: config
+15, voicectl +18, feedback +11, control_socket +4, key_listener +1, typing_backends +2);
19→20 failed delta is solely the `test_g_stranded_tail` flake flip. No
`tests/G1_BASELINE.md` addendum needed (addendum mechanism is for NEW failures) — file left
untouched, classifications untouched. Outside the G1 set (run once for row-6 accuracy):
`tests/test_systemd_unit.py` = 15 passed / 1 failed — see flagged list.

### Repo state

Branch `main`; `git status --porcelain` clean except the orchestrator's
`plan/008_a47116bb2b79/tasks.json` (left uncommitted by this task, per scope — flagged).
Commits this task: `eb4cd58` "Sync docs to landed behavior (P1.M7.T2.S3)" (+ the sign-off
commit, this one). Sibling commits on `main`: `dbe7121` (S2 — landed by the orchestrator
mid-sweep; it was staged-but-uncommitted at preflight, substantive sibling checks all
passed, so the sweep proceeded per the commit-discipline mandate), `18015e4` (S1).
`plan/008_a47116bb2b79/P1M7T2S{1,2,3}/` PRP+research dirs all committed. Not pushed
(criterion is committed, not pushed). Full evidence table:
`plan/008_a47116bb2b79/P1M7T2S3/research/sweep_matrix.md`.

### Fixes applied by this sweep

1. ACCEPTANCE row 7 + header blockquote: dead plan-006 sign-off pointer → this section
   (the mandatory known fix).
2. ACCEPTANCE row 6: stale plan-006 suite counts → this session's re-measured numbers;
   the pre-existing systemd-suite red named in the row instead of a silent green claim.
3. ACCEPTANCE row 10: "S3 trimmed ctl to the 5-command surface" → historically accurate
   wording (Rev 2's five; seven today with `cancel` + `session`).
4. README: `compute_type` prose corrected + `asr.compute_type` config-table row added +
   status sample `cuda (float32)` → `(float16)` (the drift S1 flagged for this task).

### Flagged, not fixed (code-side / orchestrator-side)

1. `voice_typing/ctl.py:56-58` — comment says "the documented Rev 2 surface stays the six
   commands above"; the tuple above it now holds seven (`session`, P1.M6.T2.S3). Stale
   source comment, zero behavior impact. Recommendation: reword to "seven commands".
   Owner: any future `ctl.py` touch (doc-level task must not edit source).
2. `tests/test_systemd_unit.py::test_hypr_binds_use_portable_home_launcher` — **PRE-EXISTING
   red at HEAD (15 passed / 1 failed)**, NOT a G1 failure (suite outside the G1 set) and NOT
   a changeset regression: the Rev-3 halt bind `SUPER ALT, Escape → systemctl --user stop`
   landed pre-baseline in `0e7dd05` and trips the pin's every-bind-launches-voicectl
   assertion (both bind and test present at baseline `d78ff95` — red there too; never
   surfaced because nothing outside the G1 protocol ran this suite). Recommendation: teach
   the pin to assert only binds that invoke voicectl (or exempt systemctl binds) — a
   one-line expectation-scoping change for a future CODE task; deliberately not done here
   (docs task; editing test expectations is forbidden by the G1 contract posture).
   Escalated here + named in ACCEPTANCE row 6.
3. ACCEPTANCE evidence block (criteria 5/6/8/9/10) retains `device: cuda (float32)` inside
   the verbatim 2026-10-03 run paste — historical record, left untouched; current claims
   rest on the 2026-11-23 re-measurements.
4. `plan/008_a47116bb2b79/tasks.json` — orchestrator-owned; carries an unstaged delta in
   the worktree. Left exactly as found; not staged, not committed by this task.


## T10a/b + generic regression gate (P1.M2.T3.S1, 2026-11-28 @ HEAD `8ab3fb3`)

Automated half of PRD §7 #14 (§4.8.1) recorded for P1.M2.T3.S2 (T10c), S3 (Neovim) and S4
(T10d). Everything below is **hermetic** (AGENTS.md + `plan/009_ef3b49b0fc0d/architecture/
verification.md` bounds): private temp sockets/XDG, fake host/feedback/backend, injected
monotonic clocks, Event barriers — no daemon/service started, no live `voicectl`, no CUDA/model
load, no mic/evdev/clipboard/media/display tool, no systemd unit start, no `integrations/`
edit (parallel P1.M2.T2.S5 owns it). Every command ran under the dual-timeout discipline
(inner GNU `timeout` + larger tool timeout) with output captured through a `tail -n` bound
into a `mktemp -d` scratch torn down by an EXIT trap (`/tmp` is RAM). Identity evidence is
the FAILED-NAME set, never counts (G1 operative rule).

### Per-group results (2026-11-28 @ HEAD `8ab3fb3`)

| Group | Files | Command (inner timeout) | Collected | Passed | Failed | Skipped | FAILED names | Classification |
|---|---|---|---|---|---|---|---|---|
| T10a — priming & compatibility | 7 | `timeout 400 .venv/bin/python -m pytest tests/test_prompt_engine.py tests/test_editor_protocol.py tests/test_editor_protocol_vectors.py tests/test_native_socket.py tests/test_control_socket.py tests/test_voicectl.py tests/test_voicectl_session.py -q --tb=short -rf` | 311 | 311 | 0 | 0 | none | GREEN (16.56 s) — ACK-before-capture, seeds, handoff, CLI bounds all hermetic-green |
| T10b — native lifecycle & recovery | 8 | `timeout 400 .venv/bin/python -m pytest tests/test_native_lifecycle.py tests/test_native_recovery.py tests/test_native_recover.py tests/test_native_teardown.py tests/test_native_final_route.py tests/test_editor_session.py tests/test_editor_offer_queue.py tests/test_editor_pump.py -q --tb=short -rf` | 167 | 167 | 0 | 0 | none | GREEN (44.96 s) — includes the monkeypatched-subprocess / forbidden-call tripwires: zero live-path leaks |
| GEN — generic migration | 4 | `timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py tests/test_typing_backends.py tests/test_systemd_unit.py -q --tb=short -rf` | 127 | 125 | 2 | 0 | `test_install_sh_usage_is_generic_and_names_out_of_band_stop`, `test_install_sh_documents_cli_without_desktop_bindings` | named + classified below (stale landed needles; NOT a runtime regression) |
| Daemon CPU baseline | 1 (test_daemon.py, mocked/hermetic) | `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no -rf` | 291 | 271 | 20 | 0 | the exact G1 20-case inventory (below) | set-diff: zero NEW, zero GONE, zero skips; stable across two runs same session (15.81 s / 15.57 s) |

Spot-asserts on the GEN group (names present, not counts): bulk-text retirement pins,
stream-edit default pins, and plain stream/block behavior pins are all among the passing
nodes (e.g. `test_config.py`'s delivery-default block, `test_config_repo_default.py`, the
`test_typing_backends.py` block pins).

### Daemon baseline set-diff vs the G1 CPU addendum (operative rule)

The 20 FAILED names captured this run (`-rf`, `sed 's/ - .*//'`, sorted) are **byte-identical
to the named 20-case inventory** in `tests/G1_BASELINE.md` § "G1 CPU addendum" → "The named
20-case inventory" (15 separator-class, 3 compute-type drift, 2 multi-field reseed tuple
asserts — same facet mix as recorded):

```
test_cancel_suppression_drops_racing_final_and_clears_on_sentinel   test_on_final_typing_raises_is_caught_and_record_still_happens
test_cfg_to_kwargs_calls_resolve_with_cfg_defaults                  test_on_final_user_keypress_frozen_commit_absorbs_then_unfreezes
test_cfg_to_kwargs_cuda_path                                        test_refresh_context_prompt_missing_host_seam_is_silent_noop
test_lost_sentinel_self_heals_after_timeout                        test_resolved_device_unaffected_by_cuda_check_failure
test_on_final_clears_final_pending                                 test_sentinel_consume_clears_suppress_since
test_on_final_emits_structured_latency_line                        test_status_device_reseeded_not_stale_after_child_death
test_on_final_happy_path_appends_space                             test_status_device_reseeded_not_stale_after_idle_unload
test_on_final_lock_held_across_type_text                           test_stop_within_session_stray_partial_after_final_disarms_immediately
test_on_final_serializes_two_concurrent_callbacks                  test_on_final_streaming_commit_types_via_engine
test_on_final_streaming_pushes_context_prompt_to_host              test_on_final_streaming_revise_minimal_diff
```

- **NEW names (`comm -13`): EMPTY** — no daemon regression introduced by the delta; release
  not blocked on this file. Pass growth vs the addendum's 218P @ `6ca9fee` (now 271P) is
  landed tests, never identity.
- **GONE names (`comm -23`): EMPTY** — no demonstrated fix, so `tests/G1_BASELINE.md` is
  deliberately **untouched** by this task (its addendum mechanism is for demonstrated fixes
  only).
- **SKIPPED:** none (291 = 271 + 20, the whole file). Nothing removed; nothing to record
  separately.

### Exception record — both historical reds RESOLVED (updated 2026-11-28 @ `3e5766d`)

The two entries below were this gate's "honest reds"; both now PASS and the section is
kept as the classification trail (validation Issue 3: until the needle fix landed, this
record over-stated the reds).

1. RESOLVED — `tests/test_systemd_unit.py::test_install_sh_usage_is_generic_and_names_out_of_band_stop`
   (was: needle `'toggle|start|stop|status|cancel|session|quit'` absent from install.sh,
   whose usage line (:207) is the 8-command enumeration
   `voicectl toggle|start|stop|status|cancel|session|recover|quit`).
2. RESOLVED — `tests/test_systemd_unit.py::test_install_sh_documents_cli_without_desktop_bindings`
   (was: same substring assert at `tests/test_systemd_unit.py:249`, same cause).

   **Classification (both, while they were red): stale landed test needles — NOT a runtime
   regression, NOT a daemon/G1 matter.** The two tests did not exist at the sign-off HEAD
   `eb4cd58` (verified: `git show eb4cd58:tests/test_systemd_unit.py` grep = 0); they
   landed in this delta's own `f2dee54` ("Retire bulk-delivery from installer/CLI",
   P1.M1.T1.S4, 2026-11-28) asserting the pre-`recover` 7-command enumeration, while the
   same delta's P1.M1.T5.S2 had already added `recover` to the CLI — install.sh's
   user-facing usage (the product surface) was CORRECT and current throughout; only the
   test pins had drifted by one command. The needles now include `recover`
   (`tests/test_systemd_unit.py:227,249`) and both tests PASS — verified 2/2 in the
   2026-11-28 validation gate (full hermetic suite 1473/1473 @ HEAD `3e5766d`).

   Related good news recorded for accuracy: the long-standing flagged red
   `test_hypr_binds_use_portable_home_launcher` (ACCEPTANCE row 6 + sign-off flagged list)
   **PASSES at this HEAD** (16-test systemd file: 14 passed / 2 failed — the only reds are
   the two above) after `d5df525` "Shift from keybinds to CLI-first workflow"; its flagged
   recommendation is now moot, resolved by that commit rather than by a pin edit.

### Reproduction commands (verbatim, 2026-11-28 @ `8ab3fb3`)

```bash
cd /home/dustin/projects/voice-typing
timeout 400 .venv/bin/python -m pytest tests/test_prompt_engine.py tests/test_editor_protocol.py tests/test_editor_protocol_vectors.py tests/test_native_socket.py tests/test_control_socket.py tests/test_voicectl.py tests/test_voicectl_session.py -q --tb=short -rf
timeout 400 .venv/bin/python -m pytest tests/test_native_lifecycle.py tests/test_native_recovery.py tests/test_native_recover.py tests/test_native_teardown.py tests/test_native_final_route.py tests/test_editor_session.py tests/test_editor_offer_queue.py tests/test_editor_pump.py -q --tb=short -rf
timeout 300 .venv/bin/python -m pytest tests/test_config.py tests/test_config_repo_default.py tests/test_typing_backends.py tests/test_systemd_unit.py -q --tb=short -rf
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no -rf
# set-diff (identity, never counts):
#   now: grep '^FAILED <capture>' | sed 's/ - .*//; s/^FAILED tests\/test_daemon.py:://' | sort -u
#   g1 : sed -n '/### The named 20-case inventory/,/### Future set-diff rule/p' tests/G1_BASELINE.md \
#        | grep -oE '::test_[a-z_0-9]+' | sed 's/^:://' | sort -u
#   comm -13 g1 now  → NEW (must be empty)   comm -23 g1 now → GONE (fixes → dated addendum)
```

Raw bounded run captures: `plan/009_ef3b49b0fc0d/P1M2T3S1/research/` (`t10a_run…`,
`t10b_run…`, `gen_run…`, `daemon_run…` `2026-11-28_head8ab3fb3.txt` + the two name lists).

## T10c — Pi + stock Pi-Bolt (P1.M2.T3.S2, 2026-11-28 @ HEAD `48e339f`)

**Scope.** PRD §6 T10c for the Pi adapter: the SHIPPED extension (`integrations/pi/index.ts`)
qualified under the actual upstream Pi and the stock non-JIT Pi-Bolt, each in a bounded
PRIVATE PTY (no tmux, no DISPLAY/WAYLAND_DISPLAY/DBUS, `PATH=<shim>:/usr/bin:/bin` — desktop
systemd tools shimmed into a tripwire, isolated HOME/XDG/cwd, non-default XDG) against a
scripted fake native-v1 daemon (`tests/pi_t10c_fake_daemon.mjs`). No live service, no model,
no desktop tool ran (the PATH-shim tripwire recorded ZERO execs across every scenario). The
tmux lab's verdict was NOT carried forward (verification.md); this is a new runner.

**Commands (verbatim, AGENTS.md dual timeouts):**

```
timeout 120 .venv/bin/python -m pytest tests/test_pi_adapter_limits.py -q
timeout 600 env PI_T10C=1 .venv/bin/python tests/pi_t10c_pty.py --bin "$HOME/.local/bin/pi"     --json <workdir>/pi.json
timeout 600 env PI_T10C=1 .venv/bin/python tests/pi_t10c_pty.py --bin "$HOME/.local/bin/pi-bolt" --json <workdir>/bolt.json
timeout 900 env PI_T10C=1 bash -c 'cd integrations/pi && node --test test/t10c.test.ts'
(cd integrations/pi && timeout 180 npm test && timeout 120 npx tsc --noEmit -p .)
```

**Versions + provenance (recorded from the binaries run — not from any candidate list):**

| Binary | Resolved | Version string | Provenance |
|---|---|---|---|
| `~/.local/bin/pi` | `~/.local/lib/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js` | `1.7.0` | upstream `@earendil-works/pi-coding-agent` (node bundle, non-ELF) |
| `~/.local/bin/pi-bolt` | `~/.pi-bolt/pi-bolt-linux-x64/pi` (readlink -f) | `1.7.0 (Pi-Bolt 1.4.0, linux-x64, JIT off)` | ELF magic `\x7fELF` verified; stock, no patch, JIT off |

NOTE (honest drift): the live Bolt binary reports **Pi-Bolt 1.4.0** — newer than the
`editor_apis.md` candidate pin (1.3.2) and the pre-T10c README rows. Recorded as resolved
per the item's law (versions are claims only when read off the binary that ran).

**Scenario matrix — 8/8 PASS on BOTH binaries (no FAIL, no BLOCKED):**

| # | Scenario | Evidence (adapter-contract, not screen scraping) |
|---|---|---|
| 1 | version_provenance | version strings + `readlink -f` + ELF magic above |
| 2 | nonempty_draft_pointer_start | `[start]` SGR click on a typed 11-byte draft → ONE `editor-start` whose context is EXACTLY the draft (byte length 11 logged by the peer; text redacted) → `listening{context_seeded:true}`; no slash command typed |
| 3 | finals_and_undo | finals ` alpha`/` beta` → `applied{1,2}` (each sent ONLY after a byte-exact full-text+UTF-16-caret read-back); ONE undo per final proven by re-Start context lengths 11 → 18 → 11 (expected lengths derived from the SHARED `voice_typing/editor_protocol.py:splice_padding` oracle — one undo peels exactly one §C-padded splice); each undo revokes (peer `lost` frame + visible `dictation ended (target_lost)` warning) |
| 4 | stop_vs_cancel | stop leg: drain final applied → `[stop]` click → wire `stop` → `ended{reason:"stopped",recoverable:true}` with NO loss warning; cancel leg: `[cancel]` click → wire `cancel` → `ended{reason:"cancelled"}`; a ghost final queued after the cancel was NEVER delivered |
| 5 | unicode_pad_vector | shared fixture `pad.unicode.text` (`"wörld 😀"`) spliced after `héllo` → `applied{1}` (padding-oracle read-back byte-exact incl. astral plane) → one undo peels exactly it (re-Start context 6) |
| 6 | edit_and_return_sticky | type `X` then Backspace (net-zero) → `lost` frame + target-loss warning; a later daemon final never delivered; no `applied` after the loss; sticky (no re-pin) |
| 7 | remap_revoke_before_launch | `app.editor.external` REMAPPED to `ctrl+e` via isolated-HOME `keybindings.json` (pinned v1.7.0 docs format); chord press → `lost` frame timestamp < fake-editor marker mtime (order asserted); fake child ran; no system editor (`EDITOR` pointed at the stub; `nano/vi/vim` shimmed) |
| 8 | no_daemon_no_fallback | with the peer killed: `[start]` → visible connect-failure warning; NOTHING typed anywhere (draft intact); PATH-shim tripwire EMPTY for the whole run |

**§4.8.1 E static scan** (`tests/test_pi_adapter_limits.py`, always-on): **19 passed** —
forbidden tokens (audio capture / sox / arecord / ffmpeg / whisper / RealtimeSTT / provider
SDKs) absent from all shipped sources; no import edge into a pi-voice-stt checkout;
`pi.registerShortcut` present ONLY inside the explicit `options.mappings?.length` opt-in
guard; `handleInput` stays `: void` (observe + delegate — never consumes Enter) with bare
`\n` excluded from the staged-command matcher; the onSubmit hook only OBSERVES then chains
to the app handler; adapted `src/ui/` files carry their attribution headers.

**Adapter suites**: `npm test` all green (2 env-gated/deferred skips — unchanged);
`tsc --noEmit -p .` clean. Both pass with the pi-voice-stt checkout ABSENT from this machine
(the adapter loads without the reference).

**Honest observations (recorded, not fixed — no adapter source was touched):**

1. RESOLVED (was a NAMED BLOCKER for P1.M2.T1.S6): `editor.ts` now carries the in-file
   pi-voice-stt attribution header (source repo + commit + license pointer to
   THIRD_PARTY_NOTICES.md) alongside the notices table.
2. The visible notice for a target-loss revocation (user key / external chord / edit) is
   `voice-typing: dictation ended (target_lost).` (warning level, session.ts endMessage) —
   the guard's finer reason (`user_input`/`external_action`/`edit_and_return`) is internal;
   the peer's `lost` frame is the per-loss authoritative count.
3. Bolt version drift (1.3.2 → 1.4.0) is recorded above; `editor_apis.md`/older README rows
   citing 1.3.2 are stale on this machine.

Raw verdict JSONs: captured per run via `--json` (scenario statuses + evidence strings);
re-derivable by re-running the commands above. Scratch teardown verified (`/tmp` carries no
`vt-t10c.*`; no leftover children; the user's `~/.pi` untouched; the production unit was
never started or stopped).


## T10c — Neovim (P1.M2.T3.S3, 2026-12-16 @ HEAD `8b47d66`)

**Scope.** PRD §6 T10c for the Neovim adapter: the SHIPPED `integrations/neovim/lua/voice_typing`
plugin wired end-to-end (real guard + client + actions + splice + statusline over the real pipe) in
a real `/usr/bin/nvim` Insert session over a real PTY, against the scripted fake native-v1 daemon
(`tests/pi_t10c_fake_daemon.mjs`, the S2 peer). No live service, no model, no mic, no clipboard, no
evdev, no desktop tool — hermeticity tripwires (private `PATH` bin dir: an `nvim` symlink + 7
recording shims) all empty. The whisper.nvim reference checkout is asserted ABSENT structurally
(runtimepath/packpath/`package.loaded`), never renamed or deleted.

**Binary + provenance.** `/usr/bin/nvim` (`readlink -f` → `/usr/bin/nvim`); `NVIM v0.12.6`,
Build type `RelWithDebInfo`, LuaJIT `2.1.1795119671`. In-session `nvim.version()` agrees (0.12.6).

**Commands (verbatim; AGENTS.md dual timeouts — inner GNU `timeout` + bounded `bash` tool timeout):**

```sh
# Level 1 — always-on static scan (§4.8.1 E) + the existing hermetic gate
timeout 120 .venv/bin/python -m pytest tests/test_neovim_adapter_limits.py -q   # 21 passed
timeout 150 integrations/neovim/tests/run.sh                                     # run.sh: ALL GREEN

# Level 2 — the T10c matrix on the identified binary (bounded, isolated scratch)
W=$(mktemp -d /tmp/t10c-nvim.XXXXXX); trap 'rm -rf "$W"' EXIT
timeout 300 env NVIM_T10C=1 .venv/bin/python tests/nvim_t10c_pty.py --bin /usr/bin/nvim --json "$W/nvim.json"
```

**Result: 9/9 scenarios PASS** (0 fail, 0 blocked). Per-scenario (status + one-line evidence):

| # | scenario | status | evidence |
|---|---|---|---|
| 1 | version_provenance | PASS | NVIM v0.12.6 @ /usr/bin/nvim; in-session 0.12.6 |
| 2 | reference_absent_isolation | PASS | runtimepath/packpath free of whisper.nvim; `package.loaded.whisper` nil; `require('whisper')` fails; swapfile=0 undofile=0 clipboard='' |
| 3 | no_default_bindings | PASS | after `setup{}` (no mappings): exactly 8 `<Plug>VoiceTyping*` lhs (n+i); no `<C-g>`; `:VoiceTyping` exists |
| 4 | unsaved_target_start_stop_cancel | PASS | `<M-d>` Start → listening (mode i, statusline 'vt 🎤 Listening', context 20B); `<M-s>` stop → ended{stopped}; re-arm → `<M-x>` cancel → ended{cancelled} |
| 5 | two_finals_individually_undoable_next_to_user_edits | PASS (see OBS-2) | final1 'alpha ' applied (caret 26); Unicode final 'wörld 😀' applied (byte caret 41); undo peels one block per `u`; interleaved edit revoked the session (OBS-2 below) |
| 6 | sticky_invalidation_move_edit_window | PASS | caret-move / edit-and-return / window-switch (`<C-o><C-w>w`) each → lost→ended{target_lost}, ghost dropped, one warning, no re-pin |
| 7 | target_and_window_isolation | PASS | second window byte-identical (text + cursor); sentinel file untouched on disk; finals landed only in the draft window |
| 8 | no_fallback_tripwire | PASS | no-daemon Start: loss_line(connect:ENOENT); buffer byte-stable; tripwire empty (OBS-1 below) |
| 9 | no_user_state_written | PASS | draft bytes+mtime unchanged; isolated HOME empty; no swap/backup/undo/shada; tripwire empty; no surviving child |

**Static scan (§4.8.1 E) + existing gate.** `tests/test_neovim_adapter_limits.py` → **21 passed**
(no forbidden subprocess/download token in `lua/voice_typing/*.lua`; timers confined to
client.lua/transport.lua; buffer writes confined to splice.lua; no default bindings; attribution
headers + `THIRD_PARTY_NOTICES.md` intact). `integrations/neovim/tests/run.sh` → **ALL GREEN**
(Levels 1, 2b–2g, 3 — no existing gate regressed).

**Hermeticity / no-write proof.** `ls /tmp | grep -cE 'vt-nvimc\.'` → 0 (scratch removed); no
leftover `t10c_wired|pi_t10c_fake_daemon` children; user `~/.config/nvim` never written; the
production `voice-typing` unit never started/stopped; `git status --short` scoped to the 3 new test
files + these 2 doc edits (+ pipeline-owned plan/ entries). Logs carry context LENGTH only.

**Named observations / blockers (recorded, never fixed here — CRITICAL #11):**
- **OBS-1 (silent connect loss).** A Start with NO daemon bound produces a visible `loss_line`
  (connect:ENOENT) but renders NO `vim.notify` warning — the zero-offer connect loss is silent in
  the shipped adapter. The visible signal is the loss line. (Adapter surface; owner P1.M2.T2.)
- **OBS-2 (undo-granularity deviation — named for P1.M2.T2.S3).** The PRP success criterion "the
  user's interleaved edit is its own undo step" does NOT hold on nvim v0.12.6: a user edit typed
  AFTER a splice JOINs that splice's undo block (the `undolevels` boundary isolates each splice from
  what PRECEDES it, but nothing isolates subsequent user input), and the sticky guard makes
  interleaved typing always land at the splice caret — so an interleaved final is peeled together
  with the following user edit in ONE `u`. Reproduced independently with a throwaway PTY probe
  (`abefcd` → one `u` → `ab`). Each final IS still one undo block relative to a preceding final /
  the pre-splice user block (u1 strips final2 alone; u3 strips the pre-splice block). NOT fixed
  here; named for the splice undo-law owner (P1.M2.T2.S3) to adjudicate (e.g. a trailing
  `undolevels` boundary after `set_text`) — never silenced.

**Reproduction.** The three commands above re-derive the whole record; the verdict JSON (`--json`)
carries per-scenario status + evidence strings. Scratch is RAM-backed (`/tmp` tmpfs) and torn down
on every exit (atexit + trap).

## T10d — operator opt-in checklist and T10 status (P1.M2.T3.S4, 2026-12-16 @ HEAD `e14867f`)

**Scope.** PRD §6 T10d (PRD.md L608): the end-to-end opt-in smoke on the OPERATOR's real desktop —
the installed service is used for this opt-in smoke only; no automatic restart of the user's
service (PRD.md L608; `architecture/verification.md`, "T10d opt-in" row). This section is the
published procedure plus the honest acceptance ledger. **The implementer executed none of these
rows**: no `voicectl` (not even `status`), no `systemctl` start/stop/restart, no tmux/Pi/Neovim
launch, no lab script (AGENTS.md Rules 1/2); the only commands run while writing this section were
`git`, `grep`, and the structural check. At stamp time `systemctl --user is-active voice-typing`
observed `active` (observation only — its state is untouched). `PENDING (operator run not
performed)` is the default and a legitimate status: with no hardware/operator run, the exact
checks stay pending and the automated evidence is cited by reference; acceptance is not claimed.

**Forbidden as T10d evidence:** the G5/G6 lab docs (`tests/G5_TIMING_EVIDENCE.md` and friends),
`tests/test_idle_and_gpu.sh`, `tests/e2e_virtual_mic.sh`, `tools/paste-lab`, `tools/im-lab`, or any
Rev 4 GPU/desktop lab log. T10d requires the operator's own live-desktop run; nothing retired counts.

**Status vocabulary (closed set):** `PENDING (operator run not performed)` ·
`PASS (@<HEAD>, <date>, <evidence ref>)` · `FAIL (@<HEAD>, <date>, <first failing step + evidence
ref>)` · `BLOCKED (<reason>)`. No row may read PASS/FAIL without a cited operator evidence source.

### Operator checklist (run top-to-bottom, in order)

| ID | Check (PRD.md L608 clause) | Operator steps | Expected | Status | Evidence |
|----|----------------------------|----------------|----------|--------|----------|
| D0 | Preflight + version capture | Confirm the installed service is already running and capture `timeout 15 .venv/bin/voicectl status` (shows models_loaded true/false and phase — the ONLY voicectl call in this checklist); confirm the adapters are installed opt-in (`pi -e integrations/pi/index.ts`, `require("voice_typing").setup(opts)`); capture `pi --version`, the first line of `nvim --version`, and `git rev-parse --short HEAD` (piped commands in the block below the table) | All three surfaces present; service already active (this checklist never starts or restarts it); versions recorded | PENDING (operator run not performed) | — (awaiting operator run) |
| D1 | Pi mid-draft Stop + Undo | In Pi, put the caret MID-draft (text on both sides). `voice-start` (or the `[start]` border control / your own opt-in shortcut). Dictate a long phrase; while still mid-phrase, `voice-stop` (or `[stop]`). Then invoke Pi's editor Undo once. | The insertion landed at the mid-draft caret (text after it intact); native Stop drained the in-flight final as ONE edit; ONE Undo removes exactly that final and nothing of the surrounding draft. | PENDING (operator run not performed) | — (awaiting operator run) |
| D2 | External-editor loss during a delayed final | `voice-start` in Pi; begin a phrase and, before the commit lands, trigger Pi's external-editor action (your own `app.editor.external` keybinding) so Neovim opens. Wait, then leave Neovim WITHOUT writing (`:q!`). Run `voicectl recover <id>` using the session id from the loss notice. | A loss warning in Pi (conditional wording, keyed to the session id); NO write in Pi and NO write in the Neovim buffer from that session; if a final had been accepted, `voicectl recover` prints exactly that unconfirmed text; exit 1 + clipboard untouched if none. | PENDING (operator run not performed) | — (awaiting operator run) |
| D3 | Neovim after unsaved manual edits | Open a file in Neovim; make manual edits and do NOT save; `:VoiceTyping start` (or your `<Plug>VoiceTyping*` mapping) in Insert mode; dictate; `:VoiceTyping stop`. | The insertion stays in THAT buffer at the caret with one undo step per final; buffer still modified (`:h modified`), file mtime unchanged (not auto-saved); no swap/undo file outside your normal config. | PENDING (operator run not performed) | — (awaiting operator run) |
| D4 | Close Neovim mid-dictation → late final cannot land in Pi | Start in Neovim as in D3; dictate; `:q!` while still speaking. Return focus to Pi. | Nothing appears in Pi's draft from the late final; Pi shows the loss/recover notice for that session id; `voicectl recover <id>` holds the unconfirmed words. Then EXPLICITLY `voice-start` in Pi — a new session with fresh context; dictate → lands in Pi. | PENDING (operator run not performed) | — (awaiting operator run) |
| D5 | tmux pane isolation | Dictation armed from Pi in tmux pane A; while speaking switch to pane B (any app); keep talking; stop from pane A's controls. | Pane B's program receives ZERO keystrokes/text (no system-wide fallback); all output stayed scoped to pane A's Pi editor. | PENDING (operator run not performed) | — (awaiting operator run) |
| D6 | Warm recorder reuse (Pi ↔ Neovim) | With the service already resident, run one full Pi session (D1), then immediately a Neovim session (D3). Between them poll `timeout 15 .venv/bin/voicectl status`; after both, filter the last 10 min of `journalctl --user -u voice-typing` for unload / loading / spawn lines (exact command in the block below). | `models_loaded: true` throughout; NO unload/reload/spawn line between the two sessions (same resident recorder); the second start was instant (no "Loading…" phase). | PENDING (operator run not performed) | — (awaiting operator run) |

Exact piped commands (D0 / D6) — kept out of the table because a raw `|` splits a row:

```bash
nvim --version | head -1
journalctl --user -u voice-typing --since "-10min" | grep -iE 'unload|loading|spawn'
timeout 15 .venv/bin/voicectl status          # phase + models_loaded; the ONLY voicectl call
```

### Automated evidence status (T10a–c)

By reference only — counts live in the cited sections; this record does not re-run or re-count them.

- **T10a + T10b + generic regression gate** — `## T10a/b + generic regression gate (P1.M2.T3.S1, 2026-11-28 @ HEAD `8ab3fb3`)`: T10a 311/311 GREEN, T10b 167/167 GREEN, generic migration 125/127 @ `8ab3fb3` (historical count; both `tests/test_systemd_unit.py` needles RESOLVED per its closure note), daemon CPU baseline 271 passed / 20 failed = the exact G1 20-name inventory, zero NEW, zero GONE, zero skips.
- **T10c (Pi + stock Pi-Bolt)** — `## T10c — Pi + stock Pi-Bolt (P1.M2.T3.S2, 2026-11-28 @ HEAD `48e339f`)`: "8/8 PASS on BOTH binaries (no FAIL, no BLOCKED)".
- **T10c (Neovim)** — `## T10c — Neovim (P1.M2.T3.S3, 2026-12-16 @ HEAD `8b47d66`)`: "Result: 9/9 scenarios PASS (0 fail, 0 blocked)", with the named undo-granularity deviation OBS-2 recorded there.

### Carried-forward items — S1 exception list in its CURRENT state

Re-read at edit time (2026-12-16 @ `e14867f`). S1's section carries the heading
`### Exception record — both historical reds RESOLVED (updated 2026-11-28 @ `3e5766d`)`
(formerly "Unresolved exception list"). Mirroring its CURRENT state: items 1–2 —
`test_install_sh_usage_is_generic_and_names_out_of_band_stop` and
`test_install_sh_documents_cli_without_desktop_bindings` (both in
`tests/test_systemd_unit.py`) — are **RESOLVED**: the needles now include `recover`; closure
2/2 PASS; full hermetic suite 1473/1473 @ HEAD `3e5766d`. S1's GEN results-table row 125/127
remains the HISTORICAL count @ `8ab3fb3` — it is not re-measured here.
Neither item is OPEN at this HEAD, so no owner is named.

Open rows at this edit — every checklist row is PENDING (operator run not performed):
D0, D1, D2, D3, D4, D5, D6.

### What P1.M2.T4.S1 may claim in README

- README may state the T10a–c automated status exactly as the cited sections above state it —
  nothing more, nothing less.
- README MUST describe T10d as an opt-in operator checklist and mark it PENDING until the D0–D6
  rows above are flipped with operator evidence.
- README must NOT say "T10 passed".

### How to flip a row

1. The operator runs that row's steps on their own desktop (the service is already installed;
   this checklist never starts, stops, or restarts it).
2. Record the outcome in the row's Status cell using the vocabulary above —
   `PASS (@<HEAD>, <date>, <evidence ref>)` or `FAIL (@<HEAD>, <date>, <first failing step +
   evidence ref>)` — where the evidence ref is a journal line, a screenshot path, or
   `voicectl recover` output.
3. Edit only that row's Status and Evidence cells; leave every other cell byte-for-byte untouched.
4. When all of D0–D6 are flipped, update criteria row #14's T10d clause, then let P1.M2.T4.S1
   sync the README.

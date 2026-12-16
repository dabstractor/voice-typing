# Decisions, assumptions and open items — bug-fix round 003

Scope: one Phase (bug-fix round), five milestones. The merged PRD is `TEST_RESULTS.md` (= the bug report) — never edit it or
`PRD.md`. Every bug is treated as stated (the repo owner's instructions: unhedged statements are verified facts); research here
only grounds the fixes in the real code.

## Decisions taken by the architect
1. **Focus router stays, as an explicit non-recommended opt-in** (focus_router.md §Decisions 1). The router is the repo owner's
   own post-plan commit (a20ff83, "Add focus router for one-key dictation everywhere", 2026-12-16) and the hunt's fixes for
   BUG-002/003/007/008 presuppose it. The PRD-mandated parts are non-negotiable: legacy `backend="tmux"` → `"ydotool"` with no
   tmux operations; README drops "recommended" and the promise language; the terminal-output pane seed is off by default behind
   `output.tmux_pane_seed = true`.
2. **Ambiguity is refused, never guessed** (BUG-003): one tmux client → tmux paste; none or several → low-level keystrokes into
   the focused window; `voicectl hotkey` refuses with a visible error when >1 tmux client or >1 nvim process is under the focused
   window pid, and when the single focused nvim publishes no client socket (BUG-007).
3. **Normal-mode hotkey = visible refusal, no mode change** (BUG-008): PRD §4.8.1 D + both READMEs + ctl's own hints (3 sources)
   outweigh the lua exemption; the tripwire allow-list entry is removed.
4. **Socket cancel rewinds the whole tail** (BUG-004) via a keyword on `cancel()`; evdev keeps −1.
5. **Usage errors → 64 uniformly** (BUG-009) through one `parse_argv` helper that the later `vocab` command group reuses.
6. **BUG-006 fixed at the pollution source** with an autouse heavy-import blocker in tests/test_cuda_check.py; the strict harness
   assertion stays.
7. **Vocabulary** (personal_vocabulary.md): stdlib `voice_typing/vocabulary.py`; hints ride the existing confirmed prompt seam
   (`install_initial_prompt` / `prime_prompt`) into the single `transcribe` call; corrections applied at two daemon choke points;
   `vocabulary_profile` added to the closed native schema in all three codecs + the shared vector fixture; T11c is GPU-gated
   evidence, reported honestly.

## OPEN ITEMS for the PRD owner (not tasks — the spec is theirs)
- The PRD header ("Current output scope") forbids selecting an output path from compositor/terminal/tmux focus and reading
  terminal output for a seed. After this round the DEFAULT product path complies, but the opt-in router + opt-in pane seed still
  contradict the header. Either amend the header to admit the explicit opt-in, or ask for a follow-up round that deletes
  `backend="auto"`, `TmuxBackend`, `focus.py`'s tmux leg and `_start_probed` (they are gated behind two config keys, so removal
  is small). Agents must NOT edit PRD.md to resolve this.
- Acceptance #15 requires T11c evidence ("demonstrate a recognition benefit") before claiming the hint path works on this model;
  the plan produces the harness + a results record, not a guarantee.

## Assumptions
- HEAD at implementation time may advance past e0559c8; line numbers in context_scope are anchors from the hunt target 5c03d9d
  (identical source files at e0559c8) — re-grep the symbol if a line drifted.
- CUDA was busy during the hunt; no subtask in this round requires the real model except the T11c evidence subtask.
- Exit codes: 0 ok, 1 logical failure, 2 daemon not running, 64 usage (existing contract). Vocabulary store errors are logical
  failures (1) for `vocab`, and "off + warning" for arming.

## Verification commands (always: inner `timeout` + bash-tool timeout above it; see AGENTS.md)
- `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py -q --tb=no` (bash 560) — must stay 292 passed / 0 failed.
- Single files while iterating: `timeout 120 .venv/bin/python -m pytest tests/<file>.py -q` (bash 180).
- Whole-directory hermetic sweep (BUG-006 gate, ~121 s): `timeout 1500 .venv/bin/python -m pytest tests -q --tb=short
  -p no:cacheprovider --ignore=tests/test_feed_audio.py --ignore=tests/test_streaming.py` (bash 1560).
- Neovim lua suites: `timeout 150 integrations/neovim/tests/run.sh` (bash 200; run.sh wraps each `nvim --headless` in 20-60 s).
- Pi adapter: `cd integrations/pi && timeout 300 npm test` (bash 360) — only for the two adapter subtasks.
- T11c only: real-model replay under `timeout 600` (bash ≥ 900), GPU free; otherwise record NOT RUN.
- CLI probes: `XDG_RUNTIME_DIR=/nonexistent timeout 30 .venv/bin/voicectl …; echo $?` — never an untimed voicectl.

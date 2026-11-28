# P1.M3.T4.S1 — README sync findings (BUG-010)

Mode B: only `README.md` edited. Preflight gate: commits `3367c60` (T3.S3 typed
commands) and `6bde743` (T3.S4 conditional notices) are present in this checkout →
full wording used.

## Before (baseline, recorded pre-edit)

- Anchor checker: `BROKEN 537 bulk-text-delivery-opt-in-experimental` (1 broken).
- Config diff: 28 code keys; MISSING = `asr.post_speech_silence_duration`,
  `feedback.state_file` (intended prose keys) + `output.stream_chunks` (the bug);
  0 DEFAULT-DIFF; 25 table rows.
- Forbidden-phrase grep: hits at 535 (`delivery: bulk-text (active)` …) and 537
  (the dead anchor).

## After (final validation)

- L1(a) anchors: **0 broken** ("anchors clean").
- L1(b) config diff: 28 code keys; MISSING = only the 2 intended prose keys;
  **0 DEFAULT-DIFF**; 26 table rows (`grep -c` = 26).
- L1(c) forbidden phrases: **none**.
- L2: `tests/test_systemd_unit.py tests/test_voicectl.py` → **89 passed in 6.24s**.
- L3 cross-checks: `daemon.py:2508` "independent of asr.graceful_stop" and `:3993`
  "REGARDLESS of cfg.asr.graceful_stop"; `mappings.ts:30` BUILTIN_COMMANDS =
  voice-start/stop/cancel; `toggle.lua` defines Toggle in "n" AND "i";
  `session.ts:157,165` "already inserted" / "still holds unconfirmed" (conditional,
  keyed to id).
- L4: every `output.*` row has 4 pipes (new row is the longest in the table at ~465
  chars — the PRP's R1 text is mandated verbatim, and existing rows already exceed
  400).
- `git status --porcelain` (tracked): only `README.md` modified
  (`plan/.../tasks.json` was already modified before this item started — untouched).
  Diff: 52 insertions, 15 deletions in README.md.

## Ground truth verified while writing

- `config.py:169` default `"char"`; `:210-219` TypeError/ValueError with the exact
  message `[output] stream_chunks must be "char" or "word", got …`; `config.toml:54`
  behavior comment (source of the row text); `streaming.py` `_chunk_words`;
  `daemon.py:1469` wiring.
- Bool guards exist for `context_prompt`, `graceful_stop`, `streaming`,
  `append_space`, `on_backspace`, `hypr_notify`, `notify_on_final` (README names the
  four from the PRP); ranges `config.py:118-124` (finite, ≥ 0) and `:317-323`
  (`duck_volume_pct` 0..100). `feedback.notify_ms` has no range check — not claimed.
- `textproc.py:82-94` apply_streaming_guards: commit uses PRIOR `committed` alone →
  R4 sentence.
- Pi: `pi -e integrations/pi/index.ts` install route (pi README "Install");
  `install.sh` has zero integration/neovim/extension mentions (verified by grep);
  typed-command rules from `command_stage.ts` (2000 ms idle, 33-char cap, Start never
  staged); loss notices `session.ts:156-165`.
- Neovim: `init.lua:23` COMMAND, `:104-111` setup opts defaults, `:160` user command,
  `:221-229` start/stop/cancel; `toggle.lua:87-120` plugs, no default keymaps;
  neovim README:9-10 runtimepath install, :17-18 `vim.uv` libuv pipe, S3 splice+undo.
  The old bullet's "and PTY" was dropped (Neovim README supports the libuv pipe form).
- Session recovery: `session_recovery.py:63` `_MAX_SESSION_BYTES = 1 << 20`;
  `daemon.py:393,401` 7 MiB reply bound shared by `session` and `recover`;
  `ctl.py:126` toggle-lite alias, `:346` start-context, `:158,552` wl-copy fork mode,
  `copied N chars` in the docstring/epilog.

## Stale text found elsewhere (reported, NOT edited — Mode B)

- `integrations/pi/README.md:188` — the Install heading still reads
  "Install (S5 will polish)", a pipeline placeholder left in a user-facing README.

## Success Criteria — ticked

- [x] `output.stream_chunks` row present; diff script: 0 undocumented (except the 2
  prose keys), 0 default mismatches.
- [x] Validation paragraph names the bool rule + both range checks; `notify_ms`
  not over-claimed.
- [x] Streaming bullet states sentence-final punctuation is kept (R4).
- [x] Stop semantics stated in both places; adapters' Stop/Cancel/Lost contract in
  Editor dictation.
- [x] Pi bullet: commands, border controls, shortcuts, typed-command rule (empty
  prompt, 2 s, mistype = ordinary input), conditional loss notices, install pointer;
  Neovim bullet: `setup()`, `:VoiceTyping`, `<Plug>` names, Lua actions, no default
  keymaps, runtimepath install.
- [x] Bulk-mode status sentence and dead anchor gone; clipboard sentence corrected.
- [x] Anchors 0 broken; forbidden phrases 0; only `README.md` modified.

Note: the Pi bullet runs ~13 wrapped lines vs the PRP's "≤ 8 lines" guideline —
every checklist-mandated element (commands, border controls, shortcuts, typed rule,
notices, install pointer, verified phrase) is kept at the cost of length.

Create a PRP for Subtask P1.M1.T1.S1 of the PRD. Store it at plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M1T1S1/PRP.md.

SCOPE: Write ONLY this item's PRP (P1.M1.T1.S1). You were asked for ONE PRP. Writing PRPs for other items in this session is allowed ONLY after you clear the MULTI-PRP BATCHING POLICY in the prompt (full task tree + full PRD + thorough per-item research for EVERY PRP you write). When in doubt, write one.
<item_title>Map legacy backend="tmux" to "ydotool" and add the opt-in tmux_pane_seed key</item_title>
<item_description>CONTRACT DEFINITION:
1. RESEARCH NOTE: architecture/focus_router.md (Current code, PRD facts, Decision 1). voice_typing/config.py OutputConfig.__post_init__ :273-280 currently does `if self.backend == 'tmux': self.backend = 'auto'`; the PRD header (PRD.md line 5) mandates that legacy `backend="tmux"` loads as `"ydotool"` with NO tmux operations. config.toml [output] :49-56 (comment :51) advertises the router.
2. INPUT: OutputConfig fields :249-259 (backend default 'wtype'), allowed set :277-280, error text :279; tests/test_config.py :480 (invalid backend), :487 (valid values), :494 (pins tmux -> auto; must flip).
3. LOGIC: (a) legacy 'tmux' -> 'ydotool' (comment: keeps old configs usable, no tmux route); keep 'auto' allowed; update the field comment and the error text. (b) add `tmux_pane_seed: bool = False`; True with backend != 'auto' raises an actionable ValueError in the existing style. config.toml [output]: comment says legacy tmux -> ydotool; add `tmux_pane_seed = false` with a one-line comment (reads the focused tmux pane text before the caret; opt-in; off by default).
4. OUTPUT: OutputConfig with `tmux_pane_seed: bool`; consumed by P1.M1.T1.S2 (daemon gate) and P1.M1.T3.S2.
5. MOCKING: pure config; tests use tmp_path TOML files like their neighbours.
6. DOCS: [Mode A] config.toml [output] comment + new key line; OutputConfig field comment. Verify: `timeout 120 .venv/bin/python -m pytest tests/test_config.py -q` (bash timeout 180).</item_description>
<prd_selectors>["h2.0","h2.2","h2.2/h3.0","h2.5"]</prd_selectors>
<selected_prd_content>
heading:h2.0:
## Overview

Creative end-to-end hunt on HEAD 5c03d9d (round 003). Hermetic only, under AGENTS.md dual timeouts: full hermetic pytest sweep excluding the two real-model suites (1657 passed, 1 failed — an order-dependent false failure, BUG-006); real tmux experiments against a private tmux server for the new focus router (seed extraction with wrapped lines and with two attached clients); a cancel repro through the production daemon fixture + real StreamingOutput with a recording backend; config-loader and voicectl CLI probes; code review of focus.py, typing\_backends.py (TmuxBackend), ctl.py hotkey, daemon.py seed/cancel paths and hotkey.lua. Real-GPU T1/T8 were deliberately not run (GPU was at 87% / 11.3 of 12 GiB in use by other processes), and previous-round fixes I could cheaply confirm are in place (commit-path period guard uses `committed` alone; Neovim/Pi Stop keeps delivering the drain offer; Pi telemetry transport removed; session reply cap). The never-hunted areas produced the findings: the post-plan focus router (`voicectl hotkey` + backend="auto") contradicts the PRD's output-scope decisions and maps legacy backend="tmux" to tmux operations instead of ydotool (BUG-001), its tmux seed misindexes joined capture-pane rows so it reads text after the caret (BUG-002), and it cannot disambiguate multiple surfaces under one terminal pid so it can paste into / start the wrong split (BUG-003); the socket/keybind cancel always subtracts the physical-Backspace character and leaves a stray char (BUG-004); PRD §4.11 personal vocabulary is wholly absent (BUG-005). Minor: the whole-directory suite is red from torch pollution (BUG-006), hotkey blind-toggles into a socket-less nvim outside tmux (BUG-007), Normal-mode hotkey changes mode contrary to PRD/README (BUG-008), argparse usage errors exit 2 (BUG-009).
heading:h2.2:
## Major Issues (Should Fix)

Issues that significantly impact user experience or functionality.

### Issue 1: The "auto" focus router contradicts the PRD's output scope (app-specific tmux paste chosen from compositor/tmux focus) and legacy `backend="tmux"` loads as "auto" instead of "ydotool"

**Severity**: Major
**ID**: BUG-001
**Location**: voice\_typing/config.py:275

**Description**:
PRD 'Current output scope' (header, supersedes Rev 4): "Do not promise a system-wide atomic paste, probe alternate registers, or select an application-specific output path from compositor, terminal, or tmux focus. The existing `output.backend` key selects only a low-level keyboard injector or disables injection; it is not an application integration mechanism. Legacy `backend="tmux"` loads as `"ydotool"` for compatibility, with no tmux operations." Acceptance #13: "Neither detects the application, routes to tmux, or writes the clipboard." §4.2quater: "Ordinary starts do not inherit an editor seed." §4.8.1 A: "Do not read selection contents, text after the caret, chat history, terminal output, or other buffers for the seed." The post-plan focus router (commit a20ff83, voice\_typing/focus.py + TmuxBackend) implements exactly the forbidden mechanism: (1) `OutputConfig.__post_init__` maps the legacy value `backend = "tmux"` to `"auto"` (config.py:273-276) and `make_backend` builds a `TmuxBackend` (typing\_backends.py:260, :352) that, per call, resolves the tmux client under the focused Hyprland window and delivers ONE atomic `tmux load-buffer -` + `tmux paste-buffer -d` into its active pane (application detection from compositor + tmux focus); (2) with that backend every PLAIN `start`/`toggle` silently seeds the ASR prompt with `tmux capture-pane` of the focused pane (daemon.py:1234 `_tmux_seed_probe`, :1549, :4545 `_start_probed`) — i.e. the pane's terminal output (prompts, command output, whatever is on screen); (3) README.md:521 lists `"auto"` as "recommended" and README.md:213-262 promises "ONE atomic `tmux paste-buffer`" and the pane seed, which the PRD says must not be promised. Default backend "wtype" stays compliant, so the default product path is unaffected, but a user with the documented legacy `backend="tmux"` from the 2026-11-27 experiment now gets tmux paste operations + screen scraping instead of the PRD-mandated ydotool keystrokes.

**Steps to Reproduce**:
`.venv/bin/python`: write a config with `[output]\nbackend = "tmux"`, `VoiceTypingConfig.from_toml_file(path)` → `cfg.output.backend == 'auto'` and `type(typing_backends.make_backend(cfg.output)).__name__ == 'TmuxBackend'` (PRD: 'ydotool', no tmux operations). Code: voice\_typing/config.py:273-276; voice\_typing/typing\_backends.py:260-330 (TmuxBackend.type\_text spawns `tmux load-buffer -` then `tmux paste-buffer -d -t <pane>`; press\_backspace = `tmux send-keys -t <pane> BSpace...`); :352. Seed probe: voice\_typing/daemon.py:1234-1246 and :4545-4566 (plain toggle arms with `_tmux_seed_probe()` when backend == 'auto'). README: README.md:213-262 ('One key for tmux AND nvim'), :521 ('"auto" (recommended — the FOCUS ROUTER ...').

### Issue 2: tmux context seed (`focus.tmux_text_before_caret`) indexes JOINED `capture-pane -J` rows with the PHYSICAL cursor row — any wrapped line on screen shifts the cut so the seed includes text after/below the caret (or silently drops the oldest lines)

**Severity**: Major
**ID**: BUG-002
**Location**: voice\_typing/focus.py:176

**Description**:
focus.tmux\_text\_before\_caret (focus.py:174-188) runs `tmux capture-pane -p -J -t <pane>` and then takes `rows[:cursor_y]` plus `rows[cursor_y][:cursor_x]`, where `cursor_y`/`cursor_x` come from `#{cursor_y}`/`#{cursor_x}` — PHYSICAL screen cell coordinates. `-J` joins wrapped lines, so every wrapped line above the caret removes one or more rows from `out.split("\n")` and the caret's row index no longer addresses the caret's row: the seed then spans MORE screen rows than intended (whole rows at/below the caret, i.e. text AFTER the caret) or, when the prompt sits on the last row, loses the oldest rows. README.md:218-220 promises the "exact" "`tmux capture-pane` cut at the pane cursor" and PRD §4.8.1 A forbids reading "text after the caret". In a shell this is common (any wrapped `ls`/build/log line above the prompt); with a TUI/editor in the pane, or a zsh autosuggestion ghost after the caret, the misaligned seed feeds the decoder text the user has not typed. Additionally `rows[cursor_y][:cursor_x]` slices by codepoint while `cursor_x` is a cell column, so wide characters (CJK/emoji, e.g. the 🐍 in this machine's own prompt) before the caret shift the cut by one codepoint each. The result is used as the Whisper `initial_prompt` for the whole first utterance of every plain `start`/`toggle` with backend="auto".

**Steps to Reproduce**:
Private tmux server (no desktop needed): `/usr/bin/tmux -L vtbug -f /dev/null new-session -d -x 40 -y 10 'bash --noprofile --norc -i'`; export `TMUX=<socket path>,<pid>,0` so focus.py's bare `tmux` calls hit THIS server; send-keys -l "printf 'LONG-<49 x>\nLINE1\nLINE2\_BELOW\_CARET\n\x1b\[2A\x1b\[3C\n'" + Enter (cursor ends on the prompt line at col 10 with text after it). Read `cursor_x cursor_y` via `display-message -p -t %0 '#{cursor_x} #{cursor_y}'`, build `focus.TmuxFront(client_pid=0, session='s', pane_id='%0', tty=None, command='bash', cursor_x=cx, cursor_y=cy)` and call `focus.tmux_text_before_caret(front)`. Observed (HEAD 5c03d9d): the seed ends with `"...LINE1\nbash-5.3$ W_CARET"` — `W_CARET` is text AFTER the caret (physical screen had the caret right after `bash-5.3$ `). Control without the wrapped line cuts correctly at the caret. Second observation: the same function called without `TMUX`/`-L` pinned captured a prompt line from the machine's real default tmux server (`-t %0`), i.e. the probe reads whichever tmux server the environment happens to point at.

### Issue 3: Focus router cannot tell two tmux clients / two nvims under ONE terminal process apart (splits, tabs) — `voicectl hotkey` + backend="auto" pastes into, or starts dictation in, the wrong split's session/editor

**Severity**: Major
**ID**: BUG-003
**Location**: voice\_typing/focus.py:168

**Description**:
`hyprctl -j activewindow` yields ONE pid per Wayland window. A terminal with splits/tabs (kitty, WezTerm, Ghostty, foot…) runs every split's shell/tmux client/nvim as a child of that same pid. focus.focused\_tmux (focus.py:161-171) returns the FIRST attached client for which `is_descendant(client_pid, window_pid)` holds — `tmux list-clients` order (client creation), not focus — and TmuxBackend pastes every delta into that client's active pane. focus.resolve (focus.py:290-310) similarly takes the first foreground nvim among ALL descendants of the window pid (else the highest pid), and `voicectl hotkey` then tells THAT nvim (via `nvim --server --remote-expr ... hotkey()`) to start its native session. So with two tmux sessions attached in two splits of one terminal, dictated words are pasted into the non-focused session (and the Rev-3 backspace rewinds can delete characters in a pane the engine never typed); with two nvims in two splits, the non-focused editor starts a session and splices text into a buffer the user is not looking at. PRD §4.8.1 C ("output may reach only that draft, never the newly focused target") / acceptance #14 ("no writes to any other target") and the Rev-3 rewind-accounting invariant are not upholdable in this configuration, and the README ("ONE config value keeps dictation working everywhere") does not mention the limitation.

**Steps to Reproduce**:
Private tmux server, two sessions `work` and `other` (bash each), then in one Python process open two ptys and `Popen(['/usr/bin/tmux','-L',S,'attach-session','-t',s], stdin=slave, stdout=slave, start_new_session=True)` for each — both clients are children of the same pid, exactly like two splits of one terminal window. With `TMUX=<socket>,<pid>,0`: `focus.focused_tmux({'pid': os.getpid(), 'class': 'terminal'})` → the client for session `work` (the first one listed) every time, regardless of which pty would be focused; `focus.tmux_clients()` shows both (`/dev/pts/6` and `/dev/pts/8`, matching `#{pane_tty}` of each session). Then `TmuxBackend().type_text('x')` pastes into `%0` (work) unconditionally. The nvim leg has the same shape by construction (`cands[0]` / `max(cands, key=pid)` in focus.py:298-307).

### Issue 4: `voicectl cancel` (the documented evdev-free keybind fallback) always rewinds `len(tail) − 1`, so it leaves the FIRST character of the cancelled fragment on screen and fuses it onto the next utterance

**Severity**: Major
**ID**: BUG-004
**Location**: voice\_typing/daemon.py:3004

**Description**:
VoiceTypingDaemon.cancel (daemon.py:3003-3006) is the single entry point for the evdev Backspace gesture, the socket `cancel` command and `voicectl cancel`, and it always issues `press_backspace(max(len(tail) − 1, 0))` because it assumes the physical Backspace keystroke already deleted one character. That assumption only holds for the evdev path. For `voicectl cancel` — which PRD acceptance #12 ("with evdev unavailable, `voicectl cancel` performs the same rewind over the socket") and README.md:391-394 ("add your own compositor bind that runs `voicectl cancel`") document as the keybind fallback — no character was deleted by a keystroke, so one stray character survives every cancel and the engine's tail resets to empty while the screen still holds it: the next dictation types directly after the stray char with no separator ("hgoodbye all"). For a one-character tail `n` is 0: the char stays AND the engine believes the screen is clean (belief desync — the class of defect Rev 3 (3) was written against). tests/test\_daemon.py::test\_cancel\_with\_pending\_tail\_presses\_len\_minus\_1 pins the −1 for this entry point by modelling the physical keystroke, so the suite is green while the documented fallback malfunctions.

**Steps to Reproduce**:
Using the repo's own fixtures (no GPU, no mic): `import test_daemon as t; d, fb = t._make_cancel_daemon(); scr = Screen()` (a backend that appends on type\_text and drops n chars on press\_backspace); `d._backend = scr; d._stream = StreamingOutput(scr, d._feedback, True, append_space=True); d._stream.on_partial('hello wor')` → screen `hello wor`, pending tail 9; `d.cancel()` → reply ok/listening, backend call `('bs', 8)`, screen `'h'`; `d._stream.on_partial('goodbye all')` → screen still `'h'` + nothing typed (suppressed until the next boundary) → in real use the re-said sentence lands as `hgoodbye all`. Same code path for TmuxBackend (`tmux send-keys ... BSpace` ×8). Keybind a non-Backspace key to `voicectl cancel` per README.md:394 and cancel any live fragment → one char remains.

### Issue 5: PRD §4.11 Personal vocabulary is entirely unimplemented: no `voicectl vocab` commands, no `--instead-of` corrections, no profiles, no `--vocab` session override, no local store, no tests, no README section

**Severity**: Major
**ID**: BUG-005
**Location**: voice\_typing/ctl.py:611

**Description**:
PRD §4.11 (added to the PRD in this plan's lifetime, commit 53f157e) specifies a user-facing feature with its own test plan (T11a–c) and acceptance criterion #15: `voicectl vocab add <term> [--instead-of <heard>] [--profile NAME]`, `vocab list`, `vocab remove`, `vocab use <name>|default|off`, a per-arm `--vocab` override on `start|toggle|start-block|…`, a portable store under `$XDG_CONFIG_HOME/voice-typing/` with atomic writes, bounded hotword hints on both decode lanes, deterministic `--instead-of` whole-word corrections on partials/finals/native offers/recovery, `vocabulary_profile` in both adapters, and status fields for the active profile. None of it exists at HEAD: `grep -ri vocab voice_typing/ integrations/ tests/ README.md config.toml install.sh` finds only unrelated uses of the word (config.py/feedback.py/daemon.py comments, Pi README prose); `voicectl vocab …` is rejected as an invalid command, `--vocab` is an unrecognized argument, `voicectl --help` lists no vocabulary command, config.toml has no vocabulary keys, and neither adapter has a `vocabulary_profile` setting. "Let users teach dictation names, jargon, and preferred spellings" is one of the three §1 'Additional requirements'. This is a missing feature rather than a regression, but it is a PRD-scoped deliverable whose absence the standard validation cannot have detected.

**Steps to Reproduce**:
`XDG_RUNTIME_DIR=/nonexistent .venv/bin/voicectl vocab list` → "voicectl: invalid command 'vocab'; choose from toggle, hotkey, start, toggle-block, toggle-stream, start-block, start-stream, stop, status, quit, cancel, session, recover" (exit 64); `.venv/bin/voicectl vocab add hyprland` → argparse usage error (exit 2); `.venv/bin/voicectl start --vocab linux` → "unrecognized arguments: --vocab"; `.venv/bin/voicectl --help | grep -ci vocab` → 0; `grep -rIl -i 'vocab\|hotword' voice_typing integrations/neovim/lua integrations/pi/*.ts config.toml README.md` → no feature code.
heading:h2.2/heading:h3.0:
### Issue 1: The "auto" focus router contradicts the PRD's output scope (app-specific tmux paste chosen from compositor/tmux focus) and legacy `backend="tmux"` loads as "auto" instead of "ydotool"

**Severity**: Major
**ID**: BUG-001
**Location**: voice\_typing/config.py:275

**Description**:
PRD 'Current output scope' (header, supersedes Rev 4): "Do not promise a system-wide atomic paste, probe alternate registers, or select an application-specific output path from compositor, terminal, or tmux focus. The existing `output.backend` key selects only a low-level keyboard injector or disables injection; it is not an application integration mechanism. Legacy `backend="tmux"` loads as `"ydotool"` for compatibility, with no tmux operations." Acceptance #13: "Neither detects the application, routes to tmux, or writes the clipboard." §4.2quater: "Ordinary starts do not inherit an editor seed." §4.8.1 A: "Do not read selection contents, text after the caret, chat history, terminal output, or other buffers for the seed." The post-plan focus router (commit a20ff83, voice\_typing/focus.py + TmuxBackend) implements exactly the forbidden mechanism: (1) `OutputConfig.__post_init__` maps the legacy value `backend = "tmux"` to `"auto"` (config.py:273-276) and `make_backend` builds a `TmuxBackend` (typing\_backends.py:260, :352) that, per call, resolves the tmux client under the focused Hyprland window and delivers ONE atomic `tmux load-buffer -` + `tmux paste-buffer -d` into its active pane (application detection from compositor + tmux focus); (2) with that backend every PLAIN `start`/`toggle` silently seeds the ASR prompt with `tmux capture-pane` of the focused pane (daemon.py:1234 `_tmux_seed_probe`, :1549, :4545 `_start_probed`) — i.e. the pane's terminal output (prompts, command output, whatever is on screen); (3) README.md:521 lists `"auto"` as "recommended" and README.md:213-262 promises "ONE atomic `tmux paste-buffer`" and the pane seed, which the PRD says must not be promised. Default backend "wtype" stays compliant, so the default product path is unaffected, but a user with the documented legacy `backend="tmux"` from the 2026-11-27 experiment now gets tmux paste operations + screen scraping instead of the PRD-mandated ydotool keystrokes.

**Steps to Reproduce**:
`.venv/bin/python`: write a config with `[output]\nbackend = "tmux"`, `VoiceTypingConfig.from_toml_file(path)` → `cfg.output.backend == 'auto'` and `type(typing_backends.make_backend(cfg.output)).__name__ == 'TmuxBackend'` (PRD: 'ydotool', no tmux operations). Code: voice\_typing/config.py:273-276; voice\_typing/typing\_backends.py:260-330 (TmuxBackend.type\_text spawns `tmux load-buffer -` then `tmux paste-buffer -d -t <pane>`; press\_backspace = `tmux send-keys -t <pane> BSpace...`); :352. Seed probe: voice\_typing/daemon.py:1234-1246 and :4545-4566 (plain toggle arms with `_tmux_seed_probe()` when backend == 'auto'). README: README.md:213-262 ('One key for tmux AND nvim'), :521 ('"auto" (recommended — the FOCUS ROUTER ...').
heading:h2.5:
## Recommendations

* Decide the focus router's status against the PRD: either retire backend="auto"/`voicectl hotkey`/the auto pane seed, or amend the PRD's output scope explicitly; in every case restore the specified legacy mapping `backend="tmux"` → `"ydotool"` with no tmux operations and drop "recommended" from the README.
* BUG-002: capture without `-J` (physical rows) and cut by cell columns (compute the caret's codepoint offset from the row's wide chars), or capture the logical line separately; add a wrapped-line + wide-char test. Never include text after the caret.
* BUG-003: refuse (visibly) when more than one tmux client or nvim is a descendant of the focused window pid instead of guessing; document the limitation.
* BUG-004: give the socket/keybind cancel path its own rewind of `len(tail)` (keep the −1 only for the evdev gesture), and add a test that models the socket path without a physical keystroke.
* BUG-005: implement §4.11 (store, `voicectl vocab`, hotwords + `--instead-of` corrections, `--vocab`, T11a/b) or remove the section and acceptance #15 from the PRD.
* BUG-006: monkeypatch `_ctranslate2_version` (and any other real import) in test\_main\_cpu\_verdict\_exit\_1\_and\_tiny\_en, or make the harness assertion spawn a fresh interpreter; keep the whole-directory hermetic run green.
* BUG-007/008: in `_hotkey_nvim`, detect an nvim descendant of the focused window pid even without a socket (via /proc comm) and refuse instead of toggling; align hotkey.lua's Normal-mode behaviour with one documented rule.
* BUG-009: validate unknown flags/positionals before argparse exits (catch SystemExit or use parse\_known\_args) so usage errors uniformly return 64.
</selected_prd_content>
<prd_index>
h1.0 Bug Fix Requirements
 h2.0 Overview
 h2.1 Critical Issues (Must Fix)
 h2.2 Major Issues (Should Fix)
  h3.0 Issue 1: The "auto" focus router contradicts the PRD's output scope (app-specific tmux paste chosen from compositor/tmux focus) and legacy backend="tmux" loads as "auto" instead of "ydotool"
  h3.1 Issue 2: tmux context seed (focus.tmux_text_before_caret) indexes JOINED capture-pane -J rows with the PHYSICAL cursor row — any wrapped line on screen shifts the cut so the seed includes text after/below the caret (or silently drops the oldest lines)
  h3.2 Issue 3: Focus router cannot tell two tmux clients / two nvims under ONE terminal process apart (splits, tabs) — voicectl hotkey + backend="auto" pastes into, or starts dictation in, the wrong split's session/editor
  h3.3 Issue 4: voicectl cancel (the documented evdev-free keybind fallback) always rewinds len(tail) − 1, so it leaves the FIRST character of the cancelled fragment on screen and fuses it onto the next utterance
  h3.4 Issue 5: PRD §4.11 Personal vocabulary is entirely unimplemented: no voicectl vocab commands, no --instead-of corrections, no profiles, no --vocab session override, no local store, no tests, no README section
 h2.3 Minor Issues (Nice to Fix)
  h3.5 Issue 1: Whole-directory hermetic pytest run is red: test_cuda_check imports torch/ctranslate2 in-process, so test_native_editor_harness's 'torch must never load' assertion fails in any full-suite run (order-dependent false failure)
  h3.6 Issue 2: voicectl hotkey blind-toggles keystrokes into a Neovim that has no client socket when nvim runs outside tmux (bare terminal/GUI, or under a wrapper command) — README promises this is 'an error, never a blind keystroke toggle'
  h3.7 Issue 3: Normal-mode hotkey silently switches Neovim to Insert and starts dictation, while both READMEs and PRD §4.8.1 D say Start refuses non-Insert mode with no mode change
  h3.8 Issue 4: voicectl argparse-level usage errors exit 2 — the code the CLI reserves for 'daemon not running'
 h2.4 Testing Summary
 h2.5 Recommendations
---
para:32 list:2
</prd_index>
<issue_feedback>

</issue_feedback>
<plan_status>Task Status Summary
==================================================

P1: Bug-fix round 003: PRD compliance, safe focus routing, CLI contracts and personal vocabulary - Planned
  P1.M1: Output scope and focus-router compliance (BUG-001, BUG-002, BUG-003, BUG-007, BUG-008) - Planned
    P1.M1.T1: Restore the PRD output-scope mapping and gate the tmux pane seed (BUG-001) - Planned
      P1.M1.T1.S1: Map legacy backend="tmux" to "ydotool" and add the opt-in tmux_pane_seed key - Researching (1 points)
      P1.M1.T1.S2: Gate the tmux pane seed behind tmux_pane_seed and realign consumers - Planned (1 points)
    P1.M1.T2: Cut the tmux pane seed on physical rows and cell columns (BUG-002) - Planned
      P1.M1.T2.S1: Rewrite tmux_text_before_caret: physical rows + cell-column cut - Planned (2 points)
      P1.M1.T2.S2: Prove the pane-seed cut against a private tmux server (pinned TMUX env) - Planned (1 points)
    P1.M1.T3: Refuse ambiguous tmux/nvim targets instead of guessing (BUG-003) - Planned
      P1.M1.T3.S1: focus.py: tmux_focus/descendants/nvim_processes + 'ambiguous' Surface kind - Planned (2 points)
      P1.M1.T3.S2: TmuxBackend: keystroke fallback when the tmux target is ambiguous - Planned (1 points)
      P1.M1.T3.S3: voicectl hotkey refuses an ambiguous focus target - Planned (1 points)
    P1.M1.T4: Refuse a socket-less Neovim on hotkey instead of blind-toggling (BUG-007) - Planned
      P1.M1.T4.S1: focus.py: detect a socket-less nvim under the focused window ('nvim-unreachable') - Planned (1 points)
      P1.M1.T4.S2: ctl: refuse with a hint when the focused nvim has no client socket - Planned (1 points)
    P1.M1.T5: Normal-mode hotkey refuses visibly with no mode change (BUG-008) - Planned
      P1.M1.T5.S1: hotkey.lua Normal-mode refusal; invert the ui_test tripwire; align hint and docs - Planned (2 points)
    P1.M1.T6: Router documentation alignment - Planned
      P1.M1.T6.S1: Align README.md and the Neovim README with the shipped router behaviour - Planned (1 points)
  P1.M2: Cancel and CLI exit-code contracts (BUG-004, BUG-009) - Planned
    P1.M2.T1: Socket cancel rewinds the full pending tail (BUG-004) - Planned
      P1.M2.T1.S1: cancel(keystroke_deleted_char=...) : full rewind for the socket path, -1 for evdev - Planned (1 points)
    P1.M2.T2: Usage errors exit 64 uniformly (BUG-009) - Planned
      P1.M2.T2.S1: parse_argv helper: argparse usage errors -> 64; keep 2 for daemon-not-running - Planned (1 points)
  P1.M3: Hermetic suite integrity (BUG-006) - Planned
    P1.M3.T1: Keep the whole-directory hermetic sweep green - Planned
      P1.M3.T1.S1: Autouse heavy-import blocker in tests/test_cuda_check.py + patch _ctranslate2_version - Planned (1 points)
  P1.M4: Personal vocabulary (PRD §4.11, BUG-005) - Planned
    P1.M4.T1: Vocabulary store module and correction engine - Planned
      P1.M4.T1.S1: vocabulary.py store: schema, XDG path, atomic locked writes, profile precedence - Planned (2 points)
      P1.M4.T1.S2: correct(): whole-word case-insensitive longest-match --instead-of corrections with the right-boundary rule - Planned (2 points)
    P1.M4.T2: voicectl vocab command group and --vocab session override - Planned
      P1.M4.T2.S1: voicectl vocab add|list|remove|use (daemon-less, exit 64 on usage, 1 on store errors) - Planned (2 points)
      P1.M4.T2.S2: --vocab NAME|default|off on the six arm commands, validated before I/O, carried as request field 'vocab' - Planned (1 points)
    P1.M4.T3: Daemon applies vocabulary at arm: bounded hints on both decode lanes, snapshot, status - Planned
      P1.M4.T3.S1: Hotword hints through PromptedExecutor.install_initial_prompt / prime_prompt into both decode calls - Planned (2 points)
      P1.M4.T3.S2: Daemon: resolve the profile at every arm, snapshot hints, publish vocabulary status fields - Planned (2 points)
    P1.M4.T4: Deterministic corrections on partials and finals - Planned
      P1.M4.T4.S1: Correct live partials before the minimal-edit diff (right-boundary rule) - Planned (2 points)
      P1.M4.T4.S2: Correct at the final acceptance point: typing, native offers, recovery and feedback share one corrected final - Planned (2 points)
    P1.M4.T5: Adapters expose vocabulary_profile (native wire field + Neovim and Pi settings) - Planned
      P1.M4.T5.S1: vocabulary_profile on editor-start (Python + Lua codecs, vectors) and the Neovim setup setting - Planned (2 points)
      P1.M4.T5.S2: Pi extension: vocabulary_profile setting and TS codec field (default frames stay byte-identical) - Planned (1 points)
    P1.M4.T6: T11c real-speech replay evidence - Planned
      P1.M4.T6.S1: T11c replay harness and results record (hints off vs on; NOT RUN recorded when the GPU is busy) - Planned (2 points)
  P1.M5: Changeset documentation and regression sweep - Planned
    P1.M5.T1: Sync changeset-level documentation - Planned
      P1.M5.T1.S1: Update README.md, adapter manuals and config comments to the shipped changeset - Planned (1 points)
      P1.M5.T1.S2: Final regression sweep: hermetic pytest, Neovim and Pi suites, CLI probes - Planned (1 points)</plan_status>

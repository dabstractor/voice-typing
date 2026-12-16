# Research — P1.M1.T5.S1: hotkey.lua Normal-mode refusal, ui_test tripwire inversion, hint/docs alignment (BUG-008)

## §0 — The defect (verified at HEAD)
`integrations/neovim/lua/voice_typing/hotkey.lua` `M.hotkey()` :103-146:
- :117-121 — `mode ~= "n"` → `vim.notify("voice-typing: dictation starts from Insert or Normal mode (now: X)", WARN)`
  + `return "refused: unsupported_mode"` (the existing refusal to REUSE).
- :123-145 — Normal branch: `nvim_create_augroup(GROUP.."Pin")`, a `once` InsertEnter autocmd that
  `vim.schedule(actions.start)` inside `M.PIN_WINDOW_S` (:101, 2.0 s), then `vim.cmd("startinsert")`,
  `return "start"`.
- :17-23 header "Dispatch (hotkey)" paragraph documents the relaxation; :23 says startinsert is allowed
  for THIS file only. `GROUP` ("VoiceTypingHotkey", :29) is also the prefix for the pin group; check
  whether GROUP has other uses (lines 30-94) before removing it — remove only the pin group usage.
- `M.PIN_WINDOW_S` and `startinsert`/`stopinsert` occur in NO other lua/md/txt file (grep).

Contradicts: PRD §4.8.1 D "Start refuses non-insert mode in v1"; README.md:249-250 ("a Normal-mode
press is refused visibly and **nothing is typed**"); integrations/neovim/README.md:512 ("refused
VISIBLY outside Insert mode, never a mode change"); doc/voice_typing.txt :64-66 ("Normal mode dictates
at the caret: the plugin enters Insert, then pins…") — the stale doc; ctl.py :699
`_HOTKEY_HINTS["unsupported_mode"] = "Dictation starts from Insert or Normal mode — press Esc or i, …"`
— a third wording.

## §1 — The tripwire that pinned the wrong behaviour
`integrations/neovim/tests/ui_test.lua`: forbidden tokens `startinsert` :95, `stopinsert` :96 (comments
stripped before scanning); `ALLOW` :112-120 with a 3-line comment and `["hotkey.lua"] = { startinsert = true }`;
"static: allow-list matches the tree" probes :200-202 (`hotkey.lua` + `startinsert` want=true;
`stopinsert` want=false; `toggle.lua` startinsert want=false). Removing the ALLOW entry + flipping the
probe to want=false re-arms the do-not-adopt tripwire for hotkey.lua at zero new mechanism.

## §2 — Behavioural test seam
`tests/actions_test.lua` :100-135 shows the idiom: a module-local `vim.api` stub table over an `s` state
(`nvim_get_mode = function() return { mode = s.mode } end`). For hotkey: set `package.loaded` / require
the real `hotkey.lua`, inject `M._actions = { state=…, start=…, stop=… }` recorders, stub `vim.cmd`,
`vim.notify`, `vim.log.levels`, `vim.api` (only `nvim_get_mode` + recorders that fail on
`nvim_create_augroup`/`nvim_create_autocmd`). `tests/run.lua` is the aggregator (Task 0: register the new
file exactly as the other `*_test.lua` files are). Runner: `timeout 150 integrations/neovim/tests/run.sh`
(headless `nvim -u NONE -i NONE -n` under `timeout 20/60`); never a user nvim server.

## §3 — ctl side
`voice_typing/ctl.py` :698-699 `_HOTKEY_HINTS`; `tests/test_voicectl_hotkey.py` :80-85 asserts
`notes[0][1] == ctl._HOTKEY_HINTS["unsupported_mode"]` (key lookup — cannot catch a wording regression →
add a wording pin). T4.S2 (parallel) edits `_hotkey_nvim`/call site in ctl.py and APPENDS to the same
test file + touches neovim README :514-515. Ours: ONE dict line (:699), one EOF append, README :512
unchanged (already correct; T6.S1 owns README alignment).

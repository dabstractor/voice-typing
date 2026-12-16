# voice-typing Neovim client (native editor v1 protocol)

## Install — it is an ordinary plugin

The repository root IS the plugin root (`lua/`, `plugin/`, `doc/`), so any
plugin manager installs it by URL and nothing else is required: `plugin/voice_typing.lua`
runs `setup()` with the defaults (`:VoiceTyping`, the `<Plug>` hooks, the statusline feed,
the caret badge, the hotkey RPC socket — NO key is bound). Give your own options through
`setup()`/`opts`; a second call rebuilds on the same controller.

```lua
-- lazy.nvim (main = the module: the plugin name has a dash, the module an underscore)
{ 'OWNER/voice-typing.nvim', main = 'voice_typing',
  opts = { mappings = { { mode = 'i', lhs = '<M-d>', desc = 'Start/stop dictation' } } } }

-- vim-plug
Plug 'OWNER/voice-typing.nvim'            " then: require('voice_typing').setup{...}
-- packer / mini.deps: the same URL; :helptags ALL is run by the manager
```

Without a manager: `git clone` it anywhere and `set runtimepath^=path/to/voice-typing.nvim`
(the `plugin/` file does the rest), then `:helptags path/to/voice-typing.nvim/doc`.

Requires Neovim ≥ 0.12 and the daemon in the same user session
(`systemctl --user start voice-typing`); without the daemon the commands load and refuse
with a clear message. Bind the compositor's dictation key to `voicectl hotkey` so ONE key
works in tmux, nvim and every other window (see "The global hotkey" below).

**[Mode A — runtime, socket and Lua transport documentation.]** The sibling tasks
(P1.M2.T2.S2–S5) build the Insert-mode target pinning, byte-exact edit + ACK, actions
and UI on the interfaces documented here.

## Compatibility & prerequisites

- **Neovim ≥ 0.12** — verified live on **nvim v0.12.6** (LuaJIT 2.1). **T10c (isolated PTY, real
  Insert): 9/9 scenarios PASS on NVIM v0.12.6 — see `tests/ACCEPTANCE.md` (`## T10c — Neovim`).**
  The tree is a
  standard runtimepath plugin root (`lua/`, `plugin/`, `doc/`): install it with any plugin
  manager (see "Install" above) or drop it on your `runtimepath` yourself.
- **The voice-typing daemon must be running** and listening on its owner-only control
  socket at `$XDG_RUNTIME_DIR/voice-typing/control.sock` (same user session as nvim).
- **`XDG_RUNTIME_DIR` must be set.** `socket_path()` returns a clear setup error when it
  is unset/empty — the client **never guesses `/tmp`** or any other fallback path (PRD
  §4.8.1 D).
- No compositor/display dependency exists in the editor path: the client is a plain
  `vim.uv` (libuv) Unix pipe + `vim.schedule`'d UI callbacks — portable to any nvim UI
  (terminal, GUI, remote).

## The wire (protocol v1, PRD §4.8.1 B)

One connection per dictation session. The client's **first frame** is the
`editor-start` request (`{"cmd":"editor-start","version":1,"id":"<uuidv4>","context":"<newest ≤4 KiB>"}`),
then newline-framed JSON both ways. Frames are bounded at **32 KiB including the
newline**; the byte-level splitter (bytes-only, never decodes) resyncs past an oversize
frame and surfaces strict `eof`/`frame-too-large` errors. Strict UTF-8 decoding is the
client's job (`vim.json.decode` is strict — invalid bytes are a **loss**, never a
crash). The shared cross-language vectors (`tests/fixtures/editor_v1.json`, 69
transport-applicable cases) are replayed by `tests/vectors.lua` — a divergence from the
Python/TypeScript peers is a NAMED failing vector.

## The client state machine

`idle → connecting → starting → listening → finishing → terminal (ended | lost | failed)`
— **one session per client lifetime** (a second `start()` is ignored and returns false).
`stop` is graceful (the drain offer still surfaces); `cancel`/`lost` revoke delivery instantly and irreversibly.

```lua
local vt = require("voice_typing")
local path = assert(vt.socket_path())
local client = vt.client.new({
  transport_factory = function() return vt.transport.new() end,
  path = path,
  callbacks = { --[[ the table below ]] },
})
client:start(context_text)  -- reserves the session (id generated BEFORE connecting)
```

### Lua transport callbacks (`callbacks`)

| callback | fires when | contract |
|---|---|---|
| `on_state(state)` | every state transition (`connecting`, `starting`, `listening`, `finishing`, `ended`, `lost`, `failed`) | UI phase feed (S5 indicator). |
| `on_listening(context_seeded, context_reason)` | the daemon committed the arm (start budget spent either way) | `context_reason` (`empty`/`disabled`/`unavailable`) is present only when `context_seeded == false`. |
| `on_offer({seq, text})` | a verified-shape final arrived | **ONE outstanding offer at a time.** S3 splices + verifies, then `client:ack(seq)`. Never fired twice without an ack; never after cancel/lost/terminal — **Stop still delivers the drain offer.** |
| `on_finishing()` | the daemon entered the drain (stop accepted, or server-initiated idle auto-stop) | ordered before any drain finals; fires once. |
| `on_ended(reason, recoverable)` | the daemon's clean `ended` (LAST event; EOF follows) | fires exactly once. |
| `on_loss(reason)` | lease/start-cap/ACK timeout, EOF, invalid frame/UTF-8, write ambiguity | **sticky loss** — terminal, exactly once; the session is never re-established and nothing is ever re-sent. |
| `on_error(code)` | a setup reject: `busy`/`duplicate_id` as-is; `unsupported` for an old daemon's `unknown command` | setup failure, not a delivery loss; never retried. |

Every callback runs inside `vim.schedule` (libuv callbacks never touch `vim.api`) and
carries a captured **local generation** rechecked at execution: a terminal transition
bumps the generation and drops every queued closure, so a late callback can never
mutate a buffer for a dead session.

### Methods (the sibling contract)

| method | contract |
|---|---|
| `client:start(context_text)` | reserve the session; context is clamped to 4 KiB code-point-safely. `false` unless idle. |
| `client:ack(seq)` | **the verified-edit hook (S3)** — accepted ONLY for the outstanding seq (after the verified native edit); writes `{"cmd":"applied",…}`; never auto-ACKs, never resends. Wrong/disabled/terminal ⇒ `false` with NO write. |
| `client:stop()` | **graceful finishing** — keeps the outstanding offer + its ACK deadline; valid next-seq drain offers keep surfacing while the target is valid (the editor stays the sink); the daemon drains and ends (`ended{stopped}`). Idempotent; no frame when idle/ended. |
| `client:cancel()` / `client:lost()` | disable local delivery FIRST (outstanding offer dead from that instant; late finals never surface), THEN write the command — also while already finishing (after a stop): at most ONE escalation frame; never reversed. A stop-family call before the start frame is parked until `editor-start` is written. |
| `client:close()` | teardown; idempotent; fires no callback; kills queued UI callbacks. |

### Timers (all monotonic, seconds — the daemon peer's values)

| timer | value | law |
|---|---|---|
| ping | every 2 s while reserved (incl. load + drain) | `{"cmd":"ping"}` |
| lease | loss 6 s after the last VALID pong | sticky loss |
| start cap | loss 30 s without `listening` | sticky loss |
| ACK deadline | loss 5 s from the offer (the verified-edit hook did not fire); survives `stop`, cleared by `cancel`/`lost` | sticky loss |
| write cap | at most 2 s per whole encoded line | stalled write ⇒ loss |

All timers go through the injectable `{clock, set_timer, clear_timer}` seam (defaults:
`uv.hrtime` + `uv.new_timer`); the test suite fires them manually on fakes. No fallback,
no reconnect, no resend — an expired deadline is loss, never permission to send text
anywhere else.

## Test suite (hermetic; no daemon, no mic, no model)

```sh
timeout 120 integrations/neovim/tests/run.sh
```

- **Level 1** — `loadfile` syntax on every module (headless nvim = the authoritative LuaJIT parser).
- **Level 2** — the 69-vector replay + the fake-transport state machine suite (14+ behaviors:
  handshake, ping cadence, lease/start-cap/ACK losses, ack ordering, overlap, disable-first,
  idempotent ended, generation guard, one session, EOF loss, rejects, write failure).
- **Level 3** — real `vim.uv` pipe vs `tests/fake_peer.py` (an AF_UNIX peer on a TEST
  socket — never the daemon's): split-frame reassembly, coalesced frames, EOF,
  invalid-UTF-8 loss verdict, oversize resync, and the 2 s write watchdog against a
  non-reading peer.

Run under `timeout` (AGENTS.md two-timeout rule). The Lua side never modifies the fixture.

Two T10c entry points live outside this hermetic gate:

```sh
# §4.8.1 E static scan — always on, no nvim spawn (part of the repo pytest run)
timeout 120 .venv/bin/python -m pytest tests/test_neovim_adapter_limits.py -q
# T10c qualification matrix — opt-in, isolated real-nvim PTYs (env-gated NVIM_T10C=1)
timeout 300 env NVIM_T10C=1 .venv/bin/python tests/nvim_t10c_pty.py --bin /usr/bin/nvim
```

### Production-stack PTY journey (P1.M3.T1.S2 — real Neovim, production daemon)

Levels 1–3 above are **fake-peer** suites: no production daemon, a fake transport/peer. The
production-stack case is different and **opt-in locally**:

```sh
VT_NVIM_PTY=1 timeout 300 .venv/bin/python -m pytest tests/test_native_editor_journeys.py -q -k neovim
```

- **What is real:** a Neovim **0.12.6** TUI on a fresh PTY (not `--headless`, not `feedkeys` — the
  invalidating edit is a typed `x`), the **shipped** `require('voice_typing').setup/start/stop/cancel`
  over an isolated `package.path`, the **production** `VoiceTypingDaemon` + `ControlServer` on the
  canonical `$XDG_RUNTIME_DIR/voice-typing/control.sock` (`tests/native_editor_harness.py`), and the
  **real tokenizer** for one over-budget seed prime.
- **What is faked:** ASR/audio (host seams), desktop notifications, and generic typing (tripwires that
  raise) — no mic, CUDA, model load, or user desktop.
- **What it proves:** seeded Start → `listening` (`context_seeded: true`); a byte-exact Unicode final
  spliced at the caret with Insert preserved and ONE undoable edit/ACK; **Stop drains and inserts** the
  in-flight final; **Cancel discards** it; a real keystroke mid-utterance **revokes before the final**,
  leaves exactly the user edit, warns with the ID-keyed `voicectl recover <id>`, and `editor-recover`
  returns the exact drain text.
- **Skips** (never fails) when `VT_NVIM_PTY` is unset or `nvim` is absent; CI makes it mandatory and
  asserts the pinned version. Bounds: 60 s nvim watchdog → SIGKILL of the process group, bounded PTY
  reads, predicate + pump-turn gating (no long sleeps), teardown on every path.
- **Limits:** finals arrive through the fixture's production `on_final` relay (no microphone); the Pi
  client leg is a sibling case in the same module; EOF/protocol-fault/shutdown status coverage stays in
  `tests/test_native_socket.py`.

## Sibling boundaries

- **S2** — Insert-mode target pinning/invalidation: calls `start(context)`, `lost()`.
- **S3** — byte-exact splice + undo + padding: consumes `on_offer`, calls `ack(seq)`.
- **S4** — actions/mappings/`<Plug>` + `VimLeavePre` teardown wiring: calls `stop()`/`cancel()`.
- **S5** — whisper.nvim UI pieces: consume `on_state`/`on_listening`/`on_finishing`/`on_ended`/`on_loss`.

---

## Target pinning & invalidation (P1.M2.T2.S2 — `target.lua` + `guard.lua`)

The Neovim adapter's safety core (PRD §4.8.1 A/C/D): an explicit Start pins the live
Insert-mode target; from that instant the session is valid ONLY at exactly that
buffer/window/caret/revision. This mirrors the Pi adapter's `target.ts`/`guard.ts` 1:1 so
S4 renders the SAME reasons in every editor.

### Eligibility (what Start accepts)

Ordinary LIVE writable buffers only — that includes an unsaved ordinary file buffer
(e.g. the Pi external-editor draft) and scratch/no-name buffers (both carry `buftype ""
— verified). Every ineligible case refuses with ONE visible reason and there is NO
fallback to global delivery:

- `not_mounted` — the adapter/deps are not wired;
- `unsupported_editor` — the editor lacks a required API surface;
- `unsupported_mode` — mode is not Insert (v1 rule: Start requires `mode == "i"`);
- `selection_present` — visual mode (v/V/CTRL-V) is a selection;
- `readonly` / `nonmodifiable` — independent options; BOTH are checked;
- `special_buffer` — non-empty `buftype` (terminal/prompt/help/quickfix/…) or a target
  that is not valid+loaded;
- `paste_marker` — caller-supplied fact (parity reason; no nvim detector in v1);
- `excluded` — the caller's filetype denylist matched.

### The seed (`capture_seed`, PRD §4.8.1 A)

At pin, the adapter reads the NEWEST ≤ 4096 BYTES of text BEFORE the caret, across lines,
cut on a UTF-8 code-point boundary (tail cut, the opposite of the wire codec's head
truncate). That 4 KiB cap is the ADAPTER/IPC input bound only: the daemon additionally
trims the seed to the MODEL's prompt token budget (runtime-derived from the loaded
faster-whisper — `max_length // 2 - 1`, i.e. 223 tokens at `max_length` 448), keeping the
NEWEST suffix — a long seed is TRIMMED to what the model can use, never rejected.
Text after the caret, selection contents, and other buffers are NEVER read;
gathering involves ZERO editor mutation. `send_context = false` (opt-out) and
whitespace-only pre-caret text both yield an EMPTY seed — the pin and pinned delivery are
unchanged; only the decoder starts unseeded. The seed text is consumed by
`client:start(seed)` and is NEVER retained: the checkpoint stores its byte length only.

### Invalidation (`TargetGuard`, PRD §4.8.1 C — sticky)

The moment any of these happens, the session is dead — EVEN IF the user immediately
returns: caret move (`CursorMovedI` — a caret-only move does not bump the tick), any
manual edit incl. undo/redo/history completion (`changedtick` inequality is THE signal —
undo still moves it; a restored-text edit reports `edit_and_return` but is equally a
loss), mode change / InsertLeave (`mode_change`; entering visual reports `selection`),
window or buffer switch / buffer unload (`replaced` — after `bdelete!` `is_valid` stays
true while `is_loaded` goes false, so liveness pairs BOTH), editor exit (`shutdown`). A
daemon `ended{target_lost, …}` is NEVER silent — the controller warns even when nothing is
recoverable.

Revocation is IDEMPOTENT and STICKY: mark dead → clear the checkpoint → detach the hooks
(attach callbacks return `true` — `nvim_buf_detach` does not exist; `on_changedtick`
never fires — both verified) → `client:lost()` synchronously before returning. Exactly
one `lost()` per session; `pin()` on a dead guard refuses (a new Start builds a NEW
guard). Every scheduled closure carries a generation; a stale closure can never act,
resurrect, or double-revoke. The ONE exemption is the adapter's own verified splice
(S3) running inside `guard:run_own_mutation(fn)`.

### The Lua checkpoint contract (`TargetCheckpoint` — what S3 consumes)

`{ buf, win, row (1-based), col (0-based BYTE), tick, mode="i", send_context, session_id,
pinned_text_len }` — editor identity + caret in `nvim_win_get_cursor` units (bytes, never
display columns) + the revision at pin. Before EACH splice S3 calls
`guard:assert_live()` which rechecks, in order: buffer `is_valid` AND `is_loaded`;
current window == `win`; mode == "i"; `changedtick` == `tick`; caret == `row`/`col`.
`assert_live` is pure — it returns `cp, nil` or `nil, reason` and leaves revocation to
the observers; a splice runs inside `guard:run_own_mutation` and S3 re-pins ONCE after
its own verified edit (the own edit advanced the tick).

### Wiring

`tests/run.sh` Level 2b runs `tests/target_guard_test.lua` (28 hermetic mocked-API cases
+ 1 guarded real-runtime case) alongside S1's suites; Level 1's loadfile glob covers the
new modules automatically.

**Controller wiring (`actions.lua`, P1.M3.T2.S1).** `actions.new(deps)` composes the libraries into
one generation at a time: `start()` pins FIRST via `target.pin_target` (eligibility + the context
seed unless `send_context=false`) and refuses with the exact reason BEFORE any network I/O — no
client exists on a refusal; on a successful pin a FRESH `client` + `TargetGuard` are created for that
generation on `init.socket_path()`'s canonical socket and `client:start(seed)` is called. The guard's
`deps.client` closure resolves only its own generation. `stop` is `client:stop()` alone — the target
stays pinned so the daemon's drain offer still verifies + ACKs; `cancel` marks the generation
closing, detaches the guard FIRST, then writes ONE cancel; `lost` is `guard:revoke("user")` (the
guard's own observers take the same path) — one terminal frame per generation, and `cancel` after a
guard-initiated revoke is a no-op. Release is `guard:detach()` (never `revoke`, which writes a lost
frame), exactly once on `ended` / loss / error / `close()`. Statusline callbacks, the controller's
handlers and user `callbacks` (`on_start`/`on_end`/`on_loss`/`on_error`/`on_refused`) are fanned out
explicitly per callback — never `tbl_extend`ed. Warnings follow the daemon's authoritative
`ended` frame: `target_lost` always warns ("draft or caret changed. Start again here.") and
appends `voicectl recover <id>` when the daemon reports `recoverable:true` — even with zero
offers (the drain-after-loss final goes straight to recovery); `shutdown` shows a separate
notice with no recovery command and no claim that words were definitely unapplied; only the
transport-local `on_loss` path keeps an offer-conditional hint (uncertainty, not a retention
claim). Never the transcript. No fallback, retry or resume: a second
`start()` on a live generation refuses. The public `setup()`/`:VoiceTyping`/`<Plug>` surface is the
next task (P1.M3.T2.S2) — `actions.new()` is internal until then.

#### Authoritative end & shutdown warnings (P1.M1.T4.S1)

On the daemon's authoritative `ended` frame the controller warns from the frame, never from
local offer bookkeeping (after a target loss the in-flight final is drained straight into
recovery, so the first recovery-only final arrives with ZERO offers):

- `target_lost`, `recoverable:true` — ONE warning: "voice-typing: dictation stopped — draft or
  caret changed. Start again here. Unconfirmed text: `voicectl recover <id>`".
- `target_lost`, `recoverable:false` — ONE warning: "voice-typing: dictation stopped — draft or
  caret changed. Start again here." (target loss is never silent).
- `shutdown` (either flag) — ONE notice: "voice-typing: dictation stopped — the voice-typing
  daemon shut down. Start the daemon and start dictation again. Unconfirmed text is not
  recoverable; it may or may not have been typed." — no recovery command, and no claim that
  the words were definitely unapplied.
- any other reason with `recoverable:true` — the recovery hint; `recoverable:false` — silent
  (a clean end).

Exactly one warning per generation (a duplicate terminal frame changes nothing). The
transport-local `on_loss` path is unchanged: an offer-conditional hint only — uncertainty,
never a retention claim. Callback shapes are unchanged (`on_end(reason, recoverable)`,
`on_loss(reason)`).

## Splice verification — one byte-exact, undoable final (P1.M2.T2.S3)

Every final offer is delivered by `lua/voice_typing/splice.lua:apply(guard, client,
offer, deps)` as ONE synchronous UI turn inside S1's scheduled `on_offer` dispatch
(no awaits — compare-and-splice is one turn by construction). It mirrors
`integrations/pi/src/splice.ts` 1:1: the same `SpliceOutcome` union
(`applied | zero_diff | refused | uncertain | revoked`), the same ordering law, the
same failure matrix — cross-adapter parity so S4's UI and the T10 docs share one
vocabulary.

**The edit (PRD §4.8.1 D-Neovim).** `assert_live` → empty text ⇒ `zero_diff` (acked,
zero edits) → byte-offset checks → padding → inside `guard:run_own_mutation`:
`let &l:undolevels = &l:undolevels` (undo boundary) → exactly ONE zero-width
`nvim_buf_set_text(buf, row-1, col, row-1, col, {payload})` → caret to
`{row, col + #payload}` (BYTES — `#` is the byte length; verified with a 17-byte
astral payload: 22→39) → read-back of the line text + caret + `changedtick` → advance
the checkpoint ONCE (in place: row/col/tick + fingerprint recapture — S2 shipped no
`repin`; the checkpoint field IS the shipped advance surface) → `ack(seq)` LAST,
exactly once. Never ack on refused/uncertain/revoked.

**The boundary law (live-verified footgun).** `nvim_buf_set_text` does NOT validate
UTF-8 byte boundaries: a start col inside a multibyte char returns success and
silently corrupts the line (no API error to catch). `on_codepoint_boundary` therefore
verifies, BEFORE any mutation, that neither the byte before the cut nor the byte at
the cut is a continuation byte (0x80-0xBF) — otherwise the offer is refused
(`refused("boundary")`, zero `set_text`, `revoke("caret_out_of_range")`).
`is_insertable_exactly` likewise refuses, before mutation, anything that cannot land
byte-exactly: C0/C1 controls (`\r \n \t \0 \x7f`, U+0080-009F), U+2028/U+2029, and
invalid UTF-8 / lone surrogates. Padding is `splice_padding` — the code-point mirror
of the Python oracle (`voice_typing/editor_protocol.py`), validated against all 18
`kind:"pad"` vectors in `tests/fixtures/editor_v1.json`; whitespace is `str.isspace`
semantics (Lua `%s` is ASCII-only, so U+001C-001F, U+0085, NBSP, U+2000-200A, etc.
are handled explicitly), and adjacency is iterated by CODE POINTS, never bytes.

**Undo (live-verified in a real Insert session over a PTY; research §1).** One
ordinary `u` reverses exactly ONE final; the user's own typed block stays a SEPARATE
single undo step. The `&l:undolevels` boundary (same value re-assigned, window-local
— NO persistent option change) is issued before every `set_text`, so each final is
its own undo block. Verified on nvim v0.12.6: typed `pre post USER ` in Insert,
two splices landed byte-exactly (carets 14→18→22, mode stayed `i`), then `u` removed
exactly `"two "`, `u` exactly `"one "`, and the third `u` removed the user block as
one change. The proof runs via `tests/pty_undo_probe.py` (real PTY keystrokes —
`nvim_input`/headless `feedkeys` do NOT produce an honest Insert session); T10c
(P1.M2.T3.S3) re-proved it against the fully wired plugin over a real PTY (9/9 scenarios —
`tests/ACCEPTANCE.md`), with one recorded deviation (OBS-2): a user edit typed AFTER a splice
joins that splice's undo block on nvim v0.12.6, so an interleaved final is not a standalone undo
step (named for P1.M2.T2.S3).

**Recovery uncertainty (PRD §4.8.1 C).** Any mismatch, exception, re-pin failure, or
ack refusal is UNCERTAINTY: ONE concise warning, `revoke(...)` — never a retry, never
an undo, never a compensating rewrite, no `nvim_buf_set_lines` wholesale, no
feedkeys/paste, no `:write`, no Pi temp-file access, no target switch. READ-BACK IS
THE ONLY TRUTH: a thrown `set_text` whose read-back exactly matches is `applied`; a
successful call whose read-back differs is `uncertain` (the tick must have advanced
by exactly 1 — anything else means a concurrent edit). Text stays as it is; recovery
is the daemon's: `voicectl recover <id>`. The controller surfaces that command from the
daemon's end frame — not from local bookkeeping — and prints no command for `shutdown` ends.

**The verification API.** `apply(guard, client, offer, deps)` returns a `SpliceOutcome`:
`{kind="applied", seq, caret={row, col}}` · `{kind="zero_diff", seq}` ·
`{kind="refused", seq, reason="not_insertable"|"boundary"}` ·
`{kind="uncertain", seq, reason="readback"|"caret"|"tick"|"re_pin_failed"|"ack"}` ·
`{kind="revoked", seq, reason}` (not live at offer time — S2 already sent `lost()`).
`deps` is the injectable seam (`get_lines`, `set_text`, `get_cursor`, `set_cursor`,
`get_changedtick`, `cmd`, `warn`; defaults = the real nvim API) — the hermetic suite
`tests/splice_test.lua` (run.sh Level 2c) pins the whole contract over a recorder
world, including the call ORDER (undo boundary → set_text → caret inside the
own-mutation bracket; read-back → advance → ack after it) and the failure matrix.
Honest scope note: the PTY proof is MECHANISM evidence for the Undo law; the
editor qualification is T10c's (P1.M2.T3.S3).

**Splice ownership.** `splice.apply` has exactly ONE production caller: the `on_offer` callback
built by `actions.lua` for each generation. It runs in the client's scheduled turn, re-checks its own
generation (`cur == rec`, state `active`) and the guard's liveness, then delegates — `apply` alone
verifies (text / caret / changedtick inside the own-mutation bracket) and ACKs, exactly once, last.
The controller never edits, pads or acknowledges on its own; a stale closure retained across a
restart never splices against the next client.

## UI pieces adapted from whisper.nvim (P1.M2.T2.S5) [Mode A]

Two small UI pieces are adapted from the MIT-licensed reference
[whisper.nvim](https://github.com/Avi-D-coder/whisper.nvim) (commit `43b9317`,
Copyright (c) 2025 Avi Dessauer, dual-licensed MIT OR Apache-2.0 — we rely on the
MIT option; see `THIRD_PARTY_NOTICES.md` for the verbatim notice and the
borrowed/adapted/not-adopted table). The reference checkout is a **development
reference only**: it is not required at install or at runtime, and no code path
reads, requires, sources or executes it (tripwire-enforced by `tests/ui_test.lua`).

| Piece | Borrowed | Adapted | NOT adopted |
|---|---|---|---|
| Recording toggle | keymap-loop shape; pure "recording → stop, else start" dispatcher | `toggle.lua`: Start/Stop only (never `cancel`), user-supplied mappings only, loud config errors, never inspects mode/buffer itself | `<C-g>` n/i/v defaults, keymap save/restore hijack, buffer-local trigger maps |
| Statusline/lualine indicator | plain function component returning `""`/icon+label | `statusline.lua`: Starting / Listening / Finishing (PRD §4.8.1 C), driven ONLY by v1 client callbacks, clears on `ended`/`lost`/`failed`, `redrawstatus` only on a changed string | `Recording`/`Processing...` labels, poll timer, transcript in status |

### Lualine

```lua
require("lualine").setup({
  sections = {
    lualine_x = {
      require("voice_typing.statusline").lualine,
      "encoding",
      "fileformat",
    },
  },
})
```

### Plain `statusline`

```lua
vim.opt.statusline:append(" %#VoiceTyping#%{v:lua.require'voice_typing.statusline'.statusline()}%*")
```

The module defines `VoiceTypingStarting` / `VoiceTypingListening` /
`VoiceTypingFinishing` once (`default=true`, so your colorscheme wins if it
defines them). Labels: `🎙 Starting` → `🎙 Listening` → `🎙 Finishing` → `""` on
every termination. No transcript is ever shown.

### Setup — `require("voice_typing").setup{ … }` (P1.M3.T2.S2)

One call builds ONE actions controller (`actions.new`) and wires every entry
point to it: the Lua API, the `:VoiceTyping` command, the `<Plug>` hooks and
the `VimLeavePre` teardown. `setup{}` binds **no user key** — only the four
`<Plug>` definitions (`Toggle`, `Start`, `Stop`, `Cancel`, each in normal AND
insert mode). Calling `setup` again is idempotent: teardown-then-rebuild, and
a still-active generation is stopped gracefully first so old-generation
closures can never splice into the new one.

```lua
-- the whole default surface (command + plugs + statusline indicator):
require("voice_typing").setup{}

-- with your own keys, and no statusline UI (you drive it via deps.callbacks):
require("voice_typing").setup{
  mappings = {                                  -- opt-in Start/Stop dispatcher keys
    { mode = "i", lhs = "<M-d>", desc = "Start/stop dictation" },
  },
  statusline = false,
}
```

The module API routes through the same controller:
`local vt = require("voice_typing"); vt.setup{}; vt.start(); vt.state();
vt.stop(); vt.cancel()` — calling any of them before `setup` raises a clear
error, and `vt.teardown()` removes ONLY what `setup` created (its mappings,
plugs, the command it registered, the augroup) and closes the session.

| `setup` option | Default | Meaning |
|---|---|---|
| `mappings` | `{}` | array of `{ mode, lhs, desc }` bound to the Start/Stop dispatcher (`toggle.register`) |
| `deps` | `{}` | injected into `actions.new(deps)`: `client_factory(spec)`, `socket_path`, `warn`, `callbacks` (`on_start` / `on_end` / `on_loss` / `on_error` / `on_refused`), `client_deps` (e.g. `transport_factory`), `splice_deps`, `api`, `vim`, pin opts (`send_context`, `excluded_ft`, `paste_marker`, `session_id`) |
| `command` | `true` | register `:VoiceTyping start\|stop\|cancel` — with `force = false`: a foreign `:VoiceTyping` is warned about once and never overwritten or deleted |
| `plugs` | `true` | define the four `<Plug>` hooks (Lua callbacks) |
| `vocabulary_profile` | `nil` | optional explicit vocabulary profile for this editor's sessions: a profile name from `voicectl vocab list`, `default`, or `off` — the same semantics as `voicectl start --vocab`. It beats the saved `voicectl vocab use` selection (`--vocab` on the command line still wins). Vocabulary selection never changes delivery routing. Sent on every start ONLY when set (trimmed — `" linux "` sends `linux`); a mis-typed value (non-string, empty, or whitespace-only) warns once and is ignored, dictation keeps working. While listening, the caret indicator appends `vocab:<name>` to its badge (the REQUESTED profile — the daemon's v1 `listening` frame carries none). An unknown profile — or an older daemon (pre-P1.M4.T3) — refuses the start with `invalid_request` and Neovim names the cause: update the daemon or remove the setting. |
| `statusline` | `true` | feed `statusline.callbacks()` into the client (fan-out lives in `actions.lua` — explicit per callback, never a `tbl_extend`) |

A profile pinned here is this editor's explicit choice: it applies to every
`:VoiceTyping start`, `<Plug>` start, and hotkey start in this instance, and
to nothing else — other editors and the CLI keep the saved selection. The
daemon resolves the name BEFORE reserving a session: an unknown name is
refused with one `invalid_request` answer (the same reply an older daemon
gives the field), so the adapter can handle exactly one case.

### The `:VoiceTyping` command

`start` / `stop` / `cancel` (one required argument; anything else prints the
usage). `start` refuses visibly outside an eligible Insert-mode target —
in Normal and from the command line it warns and pins nothing, ever.

### Opt-in mappings — there are NO default bindings

```lua
local vt = require("voice_typing")

-- 1) the four <Plug> hooks (defined in n AND i; Start/Stop/Cancel are Lua
--    callbacks, Toggle is the start/stop dispatcher):
vim.keymap.set("i", "<M-d>", "<Plug>VoiceTypingToggle", { remap = true })
vim.keymap.set("i", "<M-s>", "<Plug>VoiceTypingStop", { remap = true })

-- 2) Stop from Insert via a <Cmd> mapping is equally Insert-safe:
vim.keymap.set("i", "<M-s>", "<Cmd>VoiceTyping stop<CR>", { silent = true })

-- 3) or bind raw dispatcher mappings through setup (see `mappings` above);
--    `toggle.register(actions, mappings)` / `toggle.unregister(bound)` remain
--    available for hand-rolled wiring.
```

**Insert eligibility (read this before binding Stop keys).** `actions.start()`
pins the CURRENT Insert-mode buffer and refuses everywhere else with one
visible warning — including from Normal and the command line (the n-mode
`<Plug>VoiceTypingStart` exists only so an `nnoremap` to it does not insert
the rhs literally). Stop during Insert MUST go through a Lua callback or a
`<Cmd>…<CR>` mapping: both run without leaving Insert. Typing a literal `:`
leaves Insert first — the guard's `InsertLeave` revoke fires and the session
is lost before the command runs. That guard is deliberate (unconfirmed text
stays recoverable via `voicectl recover`); it is NOT relaxed for mappings.

### Streaming: the `partial` preview (2026-11-30)

The daemon streams every realtime hypothesis as a `partial` event while a session is live
and no final is unsettled. The client delivers it to `on_partial` (same state law as `final`:
Listening/Finishing only; outside them it is a sticky loss `event:partial-in-<state>`;
dropped once delivery is disabled). The caret badge turns into the words themselves — a dim
inline ghost at the live caret, with the pad rule the splice will apply (`VoiceTypingPartial`,
linked to `Comment`) — re-anchored after every splice; `""`, a `final` (`on_offer`) or any end
restores the badge or removes everything. The ghost is a decoration: no buffer text, no undo
entry, no changedtick bump; only the verified final is ever inserted. `tests/partial_test.lua`
(run.sh Level 2g) pins the codec, the state law and the ghost.

### The global hotkey lands here too (`voicectl hotkey`)

Bind the compositor key to `voicectl hotkey` (not `toggle`). On every press the daemon-side
focus router (`voice_typing/focus.py`) finds the nvim that owns the keyboard — by pane TTY
inside tmux (`#{pane_tty}` == this instance's `/proc/<pid>/fd/0`), by process ancestry in a
bare terminal or a GUI — and evaluates `require('voice_typing').hotkey()` over the RPC socket
`setup` opens at `$XDG_RUNTIME_DIR/voice-typing/nvim/<pid>.sock` (only an instance with a UI
opens it; `serverstop` removes it on exit; no registry file, no editor file I/O). That is the
`<Plug>VoiceTypingToggle` dispatch: a live generation stops (drain); otherwise the controller's
own `start()` — Insert-only, refused VISIBLY outside Insert mode, never a mode change. No nvim
focused → the command is exactly `toggle` (with the opt-in `output.backend = "auto"`: a tmux
paste — plus the pane seed only when `output.tmux_pane_seed = true` — or keystrokes elsewhere).
Two nvim processes under ONE focused window (two splits or tabs of one terminal) cannot be told
apart: the router refuses (`error: ambiguous focus: several nvim processes share this window;
focus exactly one (its own window) or use plain toggle only in Insert mode`), starts neither and
never falls back to a keystroke toggle — give each editor its own window. The same refusal
applies to two tmux clients sharing one window (the daemon's paste then falls back to
keystrokes). A focused nvim that cannot answer — no client socket under
`$XDG_RUNTIME_DIR/voice-typing/nvim` (plugin not loaded / opened before the install) or no reply —
is an error (`exit 1`, with the restart hint), never a keystroke toggle.

### Wiring

`require("voice_typing.statusline").callbacks()` returns the statusline's
client-callback table (`on_state`/`on_listening`/`on_finishing`/`on_ended`/
`on_loss`/`on_error`; NO `on_offer` — the transcript never reaches status).
`setup` hands it to `actions.new` as `statusline_callbacks`, and
`actions.lua` fans it out explicitly per callback alongside the controller's
handlers and your `deps.callbacks` — nothing is `tbl_extend`ed, so a duplicate
name can never silently drop the UI or your cleanup. Your lifecycle callbacks
(`on_start`/`on_end`/`on_loss`/`on_error`/`on_refused`) ride `deps.callbacks`;
`on_offer` has no user hook by design (splice ownership is the controller's
alone).

Verified against **nvim v0.12.6** (headless `--clean`). The guarded runtime case
in `tests/ui_test.lua` proves the `%{v:lua.require'voice_typing.statusline'.render()}`
form renders the label and that the highlight groups resolve.

### T10c checklist — these pieces (per-editor qualification lives in P1.M2.T3.S3)

- [x] No default binding: `register(actions, {})` and `nil` bind nothing; after
      `register(actions, {})`, no non-`<Plug>` VoiceTyping lhs exists in n or i.
- [x] `<Plug>VoiceTypingToggle` present in **n and i**; an `inoremap` to it resolves.
- [x] User mappings bind exactly what was supplied (mode, lhs, silent, desc), and
      `unregister` removes them.
- [x] Toggle dispatches Start/Stop only — `cancel()` never dispatched; no
      mode/buffer inspection in the modules.
- [x] Statusline renders Starting/Listening/Finishing from v1 client callbacks
      only; zero timers (tripwire: static token scan + dynamic fake-timer control);
      clears on `ended`/`lost`/`failed`; `redrawstatus` only on a changed string.
- [x] Transcript (seed/partial/final text) never appears in status (`on_offer`
      deliberately absent); proven by the scripted-session spy.
- [x] Label proven inside the real statusline engine (`nvim_eval_statusline`) in a
      real nvim session — live-Insert proof DONE (T10c, P1.M2.T3.S3: 9/9 isolated-PTY
      scenarios on nvim v0.12.6 — `tests/ACCEPTANCE.md` `## T10c — Neovim`).
- [x] Attribution headers on both modules; `THIRD_PARTY_NOTICES.md` carries the
      verbatim MIT text; nothing outside `integrations/neovim/` was touched.

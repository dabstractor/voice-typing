# Research — P1.M3.T2.S1: Neovim actions controller (target pinning, verified splice, teardown) — BUG-004

Verified against the live tree (nvim v0.12.6) on 2026-11-23. Authoritative for the PRP.

## 0. Baseline (live)

`timeout 150 sh integrations/neovim/tests/run.sh` → **ALL GREEN**: run.lua 267 assertions (71 vectors),
target_guard 144 (29 cases), splice 146 (+ PTY undo proof), ui 164, pipe 21. Suites run as SEPARATE
headless-nvim invocations (run.sh Levels 1/2/2b/2c/2d/3) — a NEW suite = one new Level line in run.sh.

## 1. The unwired modules and their EXACT APIs (what actions.lua composes)

| Module | API consumed | Shape (verified) |
|---|---|---|
| `init.lua` (26 l) | `socket_path()` | → `path` or `nil, reason` (XDG unset = setup error; NO /tmp fallback). init requires protocol/transport/client ONLY — actions may require init without a cycle (init must NOT require actions: S2 owns init). |
| `guard.lua` (395 l) | `new(deps)`, `:pin(opts)`, `:assert_live()`, `:revoke(reason)`, `:detach()`, fields `live`, `dead`, `gen` | `new` deps = `{api, vim\|nil (schedule), client = function -> client\|nil}` — ONLY `lost()` is consumed. `pin(opts)` → `{ok=true, checkpoint, seed}` or `{ok=false, reason}` (dead guard → `"unsupported"`); on success sets `live=true` + `attach()` (autocmd observers). `revoke(reason)` is STICKY: `dead=true`, `checkpoint=nil`, `gen+=1`, `detach()`, then `deps.client():lost()` (nil client → no call); a second revoke returns early. `assert_live()` → `cp,nil` \| `nil,reason` (pure). `detach()` at :378 (verify idempotence at preflight). Observers (:182-262: bytes/cursor/mode/window/bufenter/unload/vimleave/selection) call revoke → lost(). |
| `target.lua` (229 l) | `pin_target(deps, opts)` (via guard:pin) | deps = `{api, session_id?}`; opts = `{send_context (default true), excluded_ft, paste_marker}`; refusals: not_mounted / unsupported_editor / unsupported_mode / selection_visual / special_buffer / readonly / nonmodifiable / excluded. Success → `{ok=true, checkpoint, seed}`. |
| `splice.lua` (389 l) | `apply(guard, client, offer, deps)` | offer = `{seq, text}`; deps = `{get_lines, set_text, get_cursor, set_cursor, get_changedtick, cmd, warn}` (nil → real nvim API). Returns SpliceOutcome: applied/zero_diff/refused/uncertain/revoked. ORDER IS THE LAW: assert_live → zero_diff (acks) → boundary → insertable → [own-mutation bracket: undo boundary cmd → ONE set_text → caret] → read-back → advance checkpoint → ack LAST exactly once. Never acks on refused/uncertain/revoked. |
| `statusline.lua` (216 l) | `callbacks()` → default indicator's `client_callbacks()` | keys: `on_state(state)`, `on_listening(seeded, why)`, `on_finishing()`, `on_ended(reason, recoverable)`, `on_loss(reason)`, `on_error(code)` — NO `on_offer` (no transcript in status). README shows `vim.tbl_extend("keep", statusline.callbacks(), other)` — adapters.md FORBIDS shallow merging for the controller (duplicate names lose cleanup/UI) → fan out EXPLICITLY. |
| `client.lua` (566 l; parallel T1.S2 edits Stop semantics — signatures unchanged) | `new({path, transport_factory, clock?, set_timer?, clear_timer?, schedule?, callbacks})`, `:start(context_text)`, `:stop()`, `:cancel()`, `:lost()`, `:ack(seq)`, `:close()`, `:state()` | one session per client lifetime (`start` false unless idle); callbacks run under `vim.schedule` with a generation guard (`_dispatch` :220); `on_offer(offer)` fires only for a live next-seq offer. After T1.S2: Stop keeps the sink (drain offers still surface); cancel/lost disable delivery synchronously before the wire, escalate once. |
| `toggle.lua` (103 l) | `dispatcher(actions)` — pure | expects `actions = {start, stop, state}` with `state()` → phase string or `{phase=}`; starting/listening/finishing → stop(); else start(). (Plugs/mappings are S2's.) |

## 2. The laws (adapters.md BUG-004 + item) → design consequences

1. **Pin before network I/O.** `start()`: eligibility (Insert, modifiable, not excluded; `send_context=false` opt-out respected via `opts.send_context`) → on refusal NO client is created and nothing touches the pipe.
2. **A fresh client + guard per generation** on the existing XDG pipe; a guard's `deps.client` closure resolves ONLY its own generation's client (never the next one).
3. **splice.apply is the sole production caller in `on_offer`** (inside the client's scheduled turn) — it alone verifies + ACKs; no duplicate edit/padding/ACK logic. A retained closure resolves only its own generation (`cur == rec`) and never splices against the next client.
4. **Stop keeps the target pinned**: `stop()` = `client:stop()` only — the guard stays attached so the drain offer (T1.S2 contract) still verifies + ACKs; release happens on `ended`.
5. **Cancel/Lost disable + detach synchronously, no duplicate frames**: cancel = mark closing → `guard:detach()` FIRST (no observer can revoke afterwards) → `client:cancel()` once. lost = mark closing → `guard:revoke("user")` (sticky; itself writes `lost()` once). If the guard is already `dead` (an observer already sent lost), cancel is a no-op — exactly one terminal frame per generation.
6. **Release once** on end/loss/error/pin-rejection/exit: `release` = `guard:detach()` (NEVER `revoke` on a terminal wire — revoke writes lost) + mark ended + fire user lifecycle callbacks; guarded by `rec.state`.
7. **Explicit fan-out**: every client callback invokes BOTH the statusline callback (if present) and the controller's own handler; user `callbacks` (`on_start/on_end/on_loss/on_error/on_refused`) fired from the controller side. No `tbl_extend`.
8. **Warnings conditional, no transcript**: a recovery hint (`voicectl recover <id>`) only when at least one offer was seen this generation (text may have been in flight); setup errors warn once with the daemon's reason. No fallback, no auto-retry, no resume: `start()` while active refuses; after end a new `start()` makes a new generation.
9. **`state()`** returns `{phase = client:state() | "ended" | "idle", generation, pinned, reason}` — toggle.dispatcher-compatible.

## 3. Scope boundaries

- NEW: `lua/voice_typing/actions.lua`, `tests/actions_test.lua`; EDIT: `tests/run.sh` (+ one Level 2e line), `README.md` (Mode A: §Wiring under Target pinning; a splice-ownership paragraph under Splice verification). Do NOT claim `setup()`/`:VoiceTyping` (S2 = P1.M3.T2.S2 owns init.lua exports, toggle.register/plug, user commands).
- NOT edited: `client.lua` (parallel T1.S2), `guard/splice/target/statusline/toggle/init.lua`, `client_fake_test.lua` (T1.S2 appends cases 17-27), Pi files, daemon.
- README overlap: T1.S2 edits rows :55-84 + :33-36; this task edits :180-185 (§Wiring) and ~:240-252 (splice ownership) — disjoint anchors; use `edit` with unique oldText.

## 4. Test harness idioms to mirror (file-local builders — copy the minimal subset into actions_test.lua)

- `target_guard_test.lua` :64-165: `new_state(over)` (mode/buf/modifiable/ft/lines/cursor/tick…), `make_api(s)` (nvim facade over the state: `nvim_get_mode`, `nvim_buf_get_lines`, `nvim_win_get_buf`, `buf_is_valid/is_loaded`, `nvim_get_current_buf`, `create_augroup/create_autocmd`…), `make_mock_vim(s)` (queueing `vim.schedule` + `vim.notify`), `make_client(s)` (records `lost`), `flush(s)`.
- `splice_test.lua` :59-160: `new_world(over)` → `w.deps` recorder seam (`get_lines/set_text/get_cursor/set_cursor/get_changedtick/cmd/warn` over `w.lines`/`w.cursor`/`w.tick`; knobs `raise_set_text`, `tick_bump`, `repin_ok`, `ack_result`), `idx(w, what)`/`before(w,a,b,label)` ORDER assertions.
- `client_fake_test.lua` :12-165: `fake_timers`, `fake_scheduler`, `fake_transport`, `build(cbs)` — for a REAL-client variant if desired; the controller test uses a hand-rolled RECORDING fake client (below) since the controller only needs the method/callback contract.
- `ui_test.lua` :41-70: `ok/eq/case` kit; `case(name, fn)` runner printing `ALL GREEN (N pass, M fail)`.

**Recording fake client (pinned contract):** `new(path, callbacks, opts)`; records `calls = { {name=..., args=...} }`; `state` field idle→connecting→starting→listening→finishing→ended; `start(ctx)` → connecting (returns true); `stop/cancel/lost` set finishing + record (cancel/lost mark `delivery_disabled=true`); `ack(seq)` records + returns true; `close()` records once; `:emit(name, ...)` invokes `callbacks["on_"..name](...)` through the fake scheduler (flush to run — mirrors the real client's scheduled dispatch + lets the stale-closure test hold a closure un-flushed).

## 5. Test matrix (actions_test.lua, 11 cases)

| # | Case | Asserts |
|---|---|---|
| 1 | refusal / no arm | mode "n" → `start()` false; `client_factory` NOT called; `on_refused("unsupported_mode")`; statusline callbacks untouched; no pipe |
| 2 | one exact verified edit + ACK | Insert pin → `emit("listening")` → `emit("offer", {seq=1,text=" and more"})` → recorder: ONE `set_text` with the exact payload; `ack(1)` once; buffer/caret exact; `on_start(1)`; outcome applied (verify via deps/warn absence) |
| 3 | Stop-in-flight | offer 1 applied → `stop()` → guard STILL `live` and attached (no detach) → `emit("offer", {seq=2,…})` spliced + acked → `emit("ended","stopped",false)` → guard detached; state "ended"; NO recovery warning (recoverable=false) |
| 4 | Cancel | pending offer → `cancel()` → ORDER: `guard:detach` BEFORE `client:cancel`; cancel written once; second `cancel()` → false, no frame; late `emit("offer")` → no splice, no ack |
| 5 | Lost (target invalidation) | observer fires (mode→"n") → guard revoke → `client:lost()` ONCE → `on_loss` → release; then `actions.cancel()` → no-op; terminal frames == 1 (lost) |
| 6 | stale offer / restart | gen1: emit offer WITHOUT flush; cancel; ended; `start()` → gen2; flush → the gen-1 closure does NOT splice against client2 (client2 acks == 0; buffer unchanged); a gen-2 offer splices |
| 7 | idempotent teardown | `close()` twice; cancel→close; close with nothing active → no error, no extra frames; `client:close` once per generation; detach idempotent |
| 8 | setup error | `socket_path()` → nil, reason → `start()` false; ONE warning carrying the reason; `on_refused("setup")`; no client |
| 9 | explicit fan-out | statusline spies (`on_state/on_listening/on_finishing/on_ended/on_loss/on_error`) AND user callbacks BOTH fire for the same events |
| 10 | conditional warnings | no offers + loss → no recover hint; offers seen + loss → exactly one hint containing `voicectl recover`, no transcript words |
| 11 | state()/toggle compatibility | phases idle/connecting/listening/finishing/ended + generation; `toggle.dispatcher(actions)` on listening calls stop(), on idle calls start() |

## 6. Preflight checks the implementer must run (cheap, read-only)

- `sed -n '161,179p' lua/voice_typing/target.lua` — confirm the `seed` shape returned by `capture_seed` (the controller passes `pinned.seed.context_text` to `client:start`; adjust the field name if it differs).
- `sed -n '378,395p' lua/voice_typing/guard.lua` — confirm `detach()` is idempotent / safe when not attached (release relies on it).
- `sed -n '203,219p' lua/voice_typing/client.lua` — confirm `close()` is local teardown (no wire frame).

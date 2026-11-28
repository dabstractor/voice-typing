# Notes artifact — `plan/009_ef3b49b0fc0d/P1M2T1S1/research/v1_wire_and_conventions.md`

## Executive summary

Native v1 is a closed-schema, strict-UTF-8 JSONL protocol over the owner-only Unix socket. One accepted `editor-start` converts that connection from generic request/reply into a single-owner event stream. The client must maintain the ping lease, apply each sequenced final exactly once, acknowledge only the outstanding offer, and treat unconfirmed text as uncertain rather than replaying it. **Brief terminology correction:** wire `ended` contains `reason` and `recoverable`, **not `cause`**; `cause` is internal diagnostics only (`voice_typing/daemon.py:319-323,327-370`).

## 1. Framing and common rules

> “MAX_FRAME_BYTES is the wire limit PER FRAME INCLUDING the terminating newline (32 KiB).” (`voice_typing/editor_protocol.py:3`)

- Every request/event is one UTF-8 JSON object plus `\n`, at most **32,768 bytes including newline**; live encoding uses `ensure_ascii=False` (`editor_protocol.py:81,157-159`).
- Schemas are closed: unknown fields are `invalid_request`. IDs must match  
  `^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`; uppercase, braces, URN and hyphen-less forms fail (`editor_protocol.py:208-212,232-236`).
- Strings reject lone surrogates. Integers require `type(x) is int`, so booleans fail (`editor_protocol.py:274-306`).
- `ProtocolError(code: str, detail: str = "")`; detail identifies field/class, never its value. `native_error_reply(code: str) -> dict` returns exactly `{"ok": False, "error": code}` (`editor_protocol.py:215-226`).

Contracts:

- `validate_request(obj) -> dict`: returns the unchanged object or raises `ProtocolError`; precedence is **shape/types → version → context bytes** (`editor_protocol.py:336-341`).
- `validate_event(obj) -> dict`: validates daemon events before encoding/client acceptance (`editor_protocol.py:381-385`).
- `FrameReader`: “Bytes-only JSONL frame reader: byte-bounded while reading; preserves post-newline bytes.” It resynchronizes oversized frames through their newline (`editor_protocol.py:93-145`).
- `write_reject(conn, code, *, cap_s=WRITE_CAP_S)`: best-effort single native error line under the write cap, then EOF; never echoes the request (`editor_protocol.py:577-582`).
- `OwnerPump`: accepted-owner transport with a reader thread, **one** writer thread, bounded queue, lease and sticky loss; `send_event()` performs no socket I/O (`editor_protocol.py:594-638`).

## 2. Complete wire grammar

`SID` below is the session’s canonical lowercase UUIDv4.

### Handshake

```json
{"cmd":"editor-start","version":1,"id":"SID","context":"pre-caret text"}
```

All four fields are required. `version` must be integer `1`; `context` must be a string, may be empty, and is limited to **4,096 UTF-8 text bytes**, not JSON-escaped bytes. Wrong shape/types → `invalid_request`; wrong version → `unsupported_version`; oversized context → `too_large` (`editor_protocol.py:172-175,336-363`).

A rejected first request is exactly one line followed by EOF:

```json
{"ok":false,"error":"invalid_request"}
```

Allowed error codes: `invalid_request`, `too_large`, `unsupported_version`, `busy`, `duplicate_id`; the latter two are reservation-state decisions (`editor_protocol.py:178-185,224-226`).

The daemon subsequently normalizes context as:

> “Newest <= _CONTEXT_MAX_BYTES of `text`, UTF-8-safe, stripped; "" for anything non-str/empty.” (`voice_typing/daemon.py:4768-4771`)

Thus leading/trailing whitespace is stripped; whitespace-only context becomes empty. Native start forbids target names, extra buffer text and output-mode options (`editor_protocol.py:315-317`).

### Editor → daemon after acceptance

```json
{"cmd":"ping","id":"SID"}
{"cmd":"applied","id":"SID","seq":1}
{"cmd":"stop","id":"SID"}
{"cmd":"cancel","id":"SID"}
{"cmd":"lost","id":"SID"}
```

No additional fields are allowed. `seq` is an integer ≥1 (`editor_protocol.py:318-329,364-368`). Every post-start frame must carry the owner’s ID. A valid ping renews the lease and produces `pong`; a second `editor-start`, wrong ID, malformed frame or invalid request is terminal transport loss, not a native error reply (`editor_protocol.py:704-737`).

`applied` settles only the exact outstanding `(id,seq)`. An exact duplicate of the last settled ACK is harmless and does not refresh any deadline; stale, older, future or never-offered sequences revoke delivery with `delivery_failed` (`voice_typing/editor_session.py:348-375`).

`stop` gracefully drains and emits `finishing`; `cancel` aborts without a drain; `lost` ends as `target_lost` (`daemon.py:583-594`; `tests/test_native_socket.py:650-680`).

### Daemon → editor

```json
{"event":"starting","id":"SID"}
{"event":"listening","id":"SID","context_seeded":true}
{"event":"listening","id":"SID","context_seeded":false,"context_reason":"empty"}
{"event":"final","id":"SID","seq":1,"text":"dictated text"}
{"event":"finishing","id":"SID"}
{"event":"ended","id":"SID","reason":"stopped","recoverable":false}
{"event":"pong","id":"SID"}
```

Rules (`editor_protocol.py:188-204,371-418`):

- `context_reason`: `empty | disabled | unavailable`; forbidden when seeded is true. The codec treats it as optional, but the daemon emits it for every unseeded native `listening` frame (`daemon.py:633-647`).
- `final.text`: string ≤4,096 UTF-8 bytes. Sequences start at 1 and increase monotonically; one offer is outstanding and at most eight finals are unsettled.
- `ended.reason`: `stopped | idle | cancelled | target_lost | disconnected | timeout | delivery_failed | load_failed | shutdown`.
- `recoverable` is a real boolean. `ended` is last, then EOF. Transport-level loss shuts down first, so the client may receive EOF without `ended`; inspect `status["native"]` for the recorded end (`editor_protocol.py:635-638`).

ControlServer’s lifecycle quote:

> “starting (handshake, BEFORE begin_native_start) → listening (the moment the arm commits, via begin_native_start(on_committed)) → final/applied (one outstanding, 5 s ACK deadline, ≤8 unsettled) → finishing (graceful stop/drain; ordered before any final accepted during the drain) → ended (the S6 teardown hook; EOF after).” (`daemon.py:4841-4846`)

## 3. Timers and caps

| Item | Value | Source |
|---|---:|---|
| Client ping interval, including load/drain | 2 s | `editor_protocol.py:454` |
| Lease after last valid ping | 6 s | `editor_protocol.py:455` |
| Whole-line write cap | 2 s | `editor_protocol.py:456` |
| Total Start cap | 30 s | `editor_protocol.py:457` |
| Offer ACK deadline | 5 s | `editor_protocol.py:458`; `editor_session.py:166` |
| Post-drain settlement budget | 5 s | `daemon.py:257-262` |
| `MAX_UNSETTLED`, including outstanding | 8 | `editor_session.py:167` |
| Frame | 32 KiB including newline | `editor_protocol.py:81` |
| Context/final text | 4 KiB UTF-8 each | `editor_protocol.py:174-175` |
| Outbound writer queue | 64 lines | `editor_protocol.py:459` |
| Native recovery store | 1 MiB/session, ≤2 nonempty ended sessions | `session_recovery.py:237-239` |
| Recovery reply | 7 MiB escaped JSON including newline | `daemon.py:393` |

## 4. Socket, status and configuration

`ctl.py` imports the canonical resolver rather than duplicating it (`ctl.py:91-94`). Resolution is `$XDG_RUNTIME_DIR/voice-typing/control.sock`; unset/empty XDG raises `RuntimeError`, with no fallback path (`daemon.py:934-957`). `ControlServer.start()` creates the parent directory `0700`, binds and chmods the socket `0600`, then `listen(8)` (`daemon.py:4891-4924`). Tests override with explicit `socket_path=`.

`status["native"]` always contains:

```json
{"state":"inactive","id":null,"reason":null,"recoverable":false,"hint":null}
```

States are `inactive | starting | listening | draining | ended`; hints are `none | recover | recover_maybe_applied`. It contains codes/ID only—no cause, seed or dictated text (`daemon.py:269-273,444-467,4515-4518`).

The relevant configuration key is `[asr] context_prompt: bool = True`; repo default `context_prompt = true` (`config.py:69-71,121-125`; `config.toml:39`). No native/editor-specific configuration keys were found. Focus-based context starts are distinct from native pinning:

```json
{"cmd":"start-context","context":"...","mode":"block"}
```

`mode` is `block` or `stream` (plain CLI start omits it). Replies use `context_seeded`, optional opaque `context_tokens`, and `context_reason`; busy while arming/listening/draining, never echoing the seed (`daemon.py:4816-4825`; `ctl.py:42-50`).

## 5. Production-socket test conventions

`tests/test_native_socket.py` is hermetic CPU-only: real `ControlServer` and `VoiceTypingDaemon`, fake host/backend/feedback, injected clock/timers, no live daemon, `voicectl`, CUDA or subprocess (`tests/test_native_socket.py:1-17`).

Key helpers:

- `_no_subprocess(monkeypatch)`, autouse `_forbid_subprocess(monkeypatch)` (`:57-69`).
- `_PrimeHost(*a, **kw)`, `prime_prompt(seed, timeout=1.0)`; `_GatedHost(*a, gate=None, **kw)`, `spawn(timeout=180.0)` (`:72-97`).
- `_fire_due(mt, fc)`, `_until(fn, timeout=3.0, step=0.05)` (`:102-117`).
- `Client(path, *, rcvbuf=None)`, `send(obj)`, `send_raw(raw)`, `recv(timeout=2.0)`, `expect(timeout=3.0)`, `drain(quiet=0.4)`, `close()` (`:120-180`). `recv` parses one JSON line and appends every frame to `Client.frames`; `expect` skips pongs.
- `_build_env(tmp_path, monkeypatch, *, cfg=None, host_cls=_BHost)` and fixture `env(tmp_path, monkeypatch)` (`:186-222`).
- `_editor_start(e, sid=SID, context="")`, `_owner_listening(...)`, `_emit_final(e, uid, text)`, `_assert_frames_valid(frames)`, `_assert_privacy(...)`, `_refusal_case(...)` (`:227-283,374-383`).

Imported doubles are `FakeClock`, `ManualTimers`, `_BHost`, `_NoBackend`, `_ev` (`test_native_socket.py:38-44`; definitions `test_native_lifecycle.py:53-113`). `_NoBackend` fails on any generic typing/backspace; `_BHost` adds relay identity and capture boundaries.

Frame traces are asserted by exact frame dictionaries and exact event sequence, followed by `c.recv() is None`; `_assert_frames_valid(c.frames)` validates every event (`test_native_socket.py:294-326`).

XDG is **not mutated** in this module. Isolation comes from `path = str(tmp_path / "ctl.sock")` passed explicitly to `ControlServer`, bypassing `_default_control_socket_path` (`test_native_socket.py:203-205`; `daemon.py:947-948`).

## 6. Tooling and Pi directory

G1’s operative rule:

> “a NEW name is a new failure — investigate before trusting the change; a GONE name is a fix — update this addendum (dated). Pass counts are never identity evidence” (`tests/G1_BASELINE.md:342-347`).

`pyproject.toml` requires Python `>=3.12,<3.13`; runtime dependencies are RealtimeSTT faster-whisper/Silero VAD, cuBLAS, cuDNN 9, huggingface_hub and evdev; dev dependency is pytest ≥9.1.1. Pytest excludes `node_modules` and `tools`; no Ruff or mypy configuration exists (`pyproject.toml:8-14,25-33`).

`ls -la integrations/pi` shows **only `node_modules/`**—no package.json or tsconfig.json. Installed versions: pi-coding-agent **1.7.0**, pi-tui **1.7.0**, TypeScript **7.0.2**, @types/node **24.19.4** (each package.json:3). `node_modules/.bin/tsc` exists and is executable. `git ls-files integrations | head` is empty; `.gitignore:11` ignores every `node_modules/`.

## 7. Recovery / README limits

Adapter contract:

> “on `ended` with reason ∉ {stopped, idle} show the editor-side warning; with recoverable == true append "Unconfirmed text: voicectl recover <id>"” (`daemon.py:354-356`).

> “One-shot and NON-CONSUMING: the text is never replayed, re-inserted, copied, typed, or logged; reading never mutates the store.” (`session_recovery.py:292-296`)

`voicectl recover [ID]` prints recovered text to stdout and warnings to stderr; `possibly_applied` means an edit may already have landed, so check duplication before pasting. Recovery is memory-only, disappears on daemon restart, and is never automatically retried/replayed (`ctl.py:33-41,413-425`). A fresh generic connection may send `{"cmd":"editor-recover"}` or add `"id":"SID"`; success contains exactly `ok,id,text,truncated,possibly_applied` (`editor_protocol.py:47-63`).

## 8. Architecture constraints

> “Ensure one writer, deadline on the whole frame (not just each fragment), no waits/joins/writes on daemon control lock or recorder reader; do not echo arbitrary request fragments in reasons.” (`architecture/system_context.md:19`)

> “Use isolated PTY/private XDG + fake protocol server/ASR… No live service or real desktop/audio; remove DISPLAY/WAYLAND_DISPLAY, exclude desktop-tool PATH entries, launch actual upstream Pi + stock non-JIT Bolt + Neovim from identified binaries.” (`architecture/verification.md:10`)

> “No tracked `docs/` files or integration dirs at the inspected HEAD; the two new adapter READMEs are per-feature Mode A.” (`verification.md:17`)

The architecture documents do **not** contain an explicit sentence naming `integrations/pi`; the current task supplies that location. The inspected-HEAD statement above predates the current untracked `integrations/pi/node_modules` directory.
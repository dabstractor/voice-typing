# Research — BUG-005: sibling native busy envelope on start-context (P1.M2.T2.S1)

The PRP (../PRP.md) is the runbook. This note pins the live reproduction, the two
busy causes that share ONE reason code, the race-free discriminator design, the edit
sites, the tests, and the scope.

## 1. The defect (BUG-005, Minor) — REPRODUCED LIVE on the production ControlServer

`tests/test_native_socket.py::_build_env` (production daemon + ControlServer on a private
socket, fake host via host_factory), owner taken to LISTENING, second connection:

```
start-context (mode omitted) : {'ok': False, 'listening': False, 'context_seeded': False,
                                'error': 'start-context rejected: busy (arming, listening or draining)'}
start-context mode=block      : (same — no `busy` key)
sibling start                 : {'ok': False, 'listening': False, 'busy': True,
                                'error': 'busy: a native editor session owns the mic'}
generic-contention (listening): {'ok': False, 'listening': False, 'context_seeded': False,
                                'error': 'start-context rejected: busy (arming, listening or draining)'}  ← must STAY
```
While a native editor session owns the mic, EVERY sibling arm command (`start`,
`start-block/stream`, `toggle*`, `cancel`) replies the `{ok:false, busy:true, error:"busy:
a native editor session owns the mic"}` envelope (daemon.py ~5343-5361); `start-context`
takes the `_start_fenced → _context_reply` path and replies the generic-contention shape
with NO `busy` key. A caller/UI branching on `busy` misreads the native denial as an
ordinary failure.

## 2. Root cause: ONE reason code, TWO causes (both decided UNDER the lock)

`_start_fenced` (daemon.py:3292-3335) returns `ArmOutcome(False, False, "busy", None, None,
self._arm_seq)` from TWO distinct under-lock branches:
- **(N) native owner live** (`:3325-3326`): `elif self._native_owner_live_locked_locked()`
  → "no generic or context arm supersedes or joins a native session (§4.8.1 B)".
- **(G) generic contention** (`:3327-3335`): `reject_busy and (_arming is not None or
  _loading or _listening.is_set() or _drain)` → "arming, listening or draining".
`_context_reply` (daemon.py:4339-4352) maps `reason=="busy"` → ONE fixed string, so (N)
and (G) are indistinguishable downstream. The PRD's reproduction notation
`{cmd:"start",context:...}` is NOT a seeded route on this checkout — `ctl.py` maps all
three `--context-stdin` variants to `{cmd:"start-context",context,mode?}`; **do not add a
wire alias** (native_lifecycle.md §BUG-005).

## 3. Design — carry the discriminator from the EXISTING under-lock decision (no re-read, no race)

native_lifecycle.md: "Preserve that shared reason and carry a native-specific internal
discriminator from the existing under-lock decision (or equivalent, no racy re-read). Map
just native-owner denial in `_context_reply`."

- **`ArmOutcome`** (daemon.py:691-709, `@dataclass(frozen=True)`): add a trailing field
  `native_busy: bool = False` (WITH a default — every existing construction is positional
  and every consumer reads attributes; a defaulted trailing field breaks none). "Sanitized
  result … safe to repr/log/return" — a bool is text-free; the class contract holds.
- **`_start_fenced`** branch (N) at `:3326`: `return ArmOutcome(False, False, "busy", None,
  None, self._arm_seq, native_busy=True)`. Branch (G) at `:3335` and the toggle-path busy at
  `:4418` stay `native_busy=False`. The discriminator is set INSIDE the same `with
  self._lock:` block that made the decision → atomic, no second read of
  `_native_owner_live_locked()` (which could flip between decision and reply).
- **`_context_reply`** (daemon.py:4339-4352): in the `if not out.ok:` block, BEFORE the
  generic `errors` mapping:
  ```python
          if not out.ok:
              if out.reason == "busy" and out.native_busy:   # BUG-005: the NATIVE-owner denial only
                  return {"ok": False, "listening": False, "busy": True,
                          "context_seeded": False,
                          "error": "busy: a native editor session owns the mic"}
              errors = {...unchanged...}
  ```
  This keeps `context_seeded:false` (the start-context contract field) AND adds the
  sibling `busy:true` + the sibling error string — the union of both shapes, so callers
  keying on EITHER `busy` or `context_seeded` work. Every other reason (generic busy,
  seed-unconfirmed, prompt-unconfirmed, load-failed, aborted, superseded) and both success
  shapes are byte-identical.

Why extend `ArmOutcome` rather than re-check in `_context_reply`: `_context_reply` runs
OUTSIDE the lock after `_start_fenced` returned; a re-read of `_native_owner_live_locked()`
there could observe a different owner state (owner ended between decision and reply → a
generic contention mislabeled native, or vice versa). The item: "no second read/race".

## 4. Tests

### 4.1 `tests/test_native_socket.py` — REAL start-context requests on the production socket
Use `_build_env` + `_owner_listening` (production path to LISTENING) and the `Client`
helper. Parametrize over mode ∈ {omitted, "block", "stream"} and over the owner stage
{STARTING, LISTENING, DRAINING}:
- **LISTENING**: `c = _owner_listening(env)`; `other = Client(env.path)`;
  `other.send({"cmd":"start-context","context":"some seed text"[,"mode":m]})` → assert
  `reply == {"ok": False, "listening": False, "busy": True, "context_seeded": False,
  "error": "busy: a native editor session owns the mic"}` (EXACT dict — pins the whole
  envelope incl. no seed echo). Then: the owner's stream is silent
  (`pytest.raises(socket.timeout): c.expect(timeout=1.0)`), `len(env.sessions) == 1`
  (unchanged), `env.d._arm_seq` unchanged, the fake host's `prime_calls == []` (no prime),
  the recorder factory's spawn count unchanged (no host build), `_assert_privacy(e, caplog,
  other.frames, secrets=("some seed text",))` — the seed never appears in frames or logs.
  Finally the owner's own `stop` still winds down normally (reuse the tail of
  `test_old_clients_during_owner_session`) and a later generic `start` works.
- **STARTING**: use `_GatedHost` (the gated-spawn fake) to hold the owner in STARTING;
  send start-context → the same native envelope; release the gate; the owner reaches
  LISTENING normally (no interference).
- **DRAINING**: owner LISTENING → `c.send({"cmd":"stop","id":SID})` → expect `finishing`
  (the session is now draining with the reservation still live) → send start-context →
  native envelope; then `ended` arrives normally.
- **Generic-contention socket control** (the shape that must NOT change): no owner; a
  generic `start` on connection A (ok:true, listening:true); `start-context` on B →
  `reply["ok"] is False and reply["context_seeded"] is False and "busy" in reply["error"]`
  and `"busy" not in reply or reply.get("busy") is not True` — i.e. the generic shape has
  NO `busy:true` (assert `reply.get("busy") is None`). Stop A.
- **Sibling parity**: on the same LISTENING owner, `{"cmd":"start"}` still returns the
  exact same `{ok, listening, busy, error}` 4-key dict (unchanged).

### 4.2 `tests/test_daemon.py` — generic-context controls stay UNCHANGED
`test_start_context_busy_while_listening/_arming/_draining` (6259-6307) assert `"busy" in
r["error"]` on GENERIC contention (no native owner) — they must keep passing verbatim
(the generic path is untouched). ADD one daemon-level unit test that pins the
discriminator at the seam: with a native reservation live, `out = d._start_fenced(None,
reject_busy=True)` → `out.reason == "busy" and out.native_busy is True`; and the generic
contention case → `out.native_busy is False`. Keep the dispatch/CLI routing tests
(`tests/test_voicectl*.py`, control-socket tests) green — no wire alias, no CLI change.

## 5. Docs (Mode A)
- **`ControlServer` wire docstring** (daemon.py:4919-4929): the start-context `{"ok":false,…}`
  line gains the native-owner case: `| {"ok":false,"listening":false,"busy":true,
  "context_seeded":false,"error":"busy: a native editor session owns the mic"}` ("while a
  native editor session owns the mic — same envelope as start/toggle"), and the existing
  "'busy' while arming/listening/draining" sentence stays for generic contention.
- **`voice_typing/ctl.py --context-stdin` help** (:663-668): append "rejected with
  `busy: a native editor session owns the mic` while an editor session owns the mic".
  (`ctl.py`'s CLI rendering keys on the ERROR text; the generic-vs-native distinction is
  visible via the new error string — no CLI logic change needed; keep `main()` untouched.)

## 6. Scope boundary
- Parallel P1.M2.T1.S3 edits `voice_typing/config.py` + `config.toml` + `tests/test_config.py`
  (language/compute_type spellings) — disjoint from daemon.py / ctl.py help text /
  test_native_socket.py / test_daemon.py.
- No protocol-v1 change (no new frame, no alias); no arm-sequence/host-prime/session/
  prompt-privacy change (proven by the tests); the seed is never echoed. Legacy `cancel`'s
  distinct `listening` behavior is out of scope. Root README = P1.M3.T3.S1's.

## 7. Tooling
`timeout 300 .venv/bin/python -m pytest tests/test_native_socket.py tests/test_daemon.py -q`
(+ `-k "context or busy or old_clients"` for the slice; the wider fast sweep for safety).
The socket tests bind a private tmp_path socket + FakeClock/ManualTimers — no system
daemon, mic, CUDA, or desktop. Full paths (zsh aliases).

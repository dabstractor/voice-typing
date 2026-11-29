# PRP — P1.M2.T2.S1: Return the sibling native busy envelope on start-context (BUG-005)

**Plan:** `plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec` · **Parent:** P1.M2.T2 (Unify the context-start native-owner rejection) · **PRD:** §4.8.1 A (context-only start rejects while arming/listening/draining) / B (all other arm attempts return busy while a native reservation exists) · Parallel **P1.M2.T1.S3** edits `config.py`/`config.toml`/`test_config.py` only — disjoint.

---

## Goal

**Feature Goal**: Close BUG-005: while a **native editor session owns the mic**, `voicectl start|start-block|start-stream --context-stdin` (all three map to the single wire command `{"cmd":"start-context",…}`) is correctly **refused without arming** but replies in a different wire shape than every sibling arm command — `{"ok":false,"listening":false,"context_seeded":false,"error":"start-context rejected: busy (arming, listening or draining)"}` with **no `busy` key** — so a caller/UI that branches on `busy` treats the native denial as an ordinary failure. Make the native-owner denial return the **sibling envelope** `{"ok":false,"listening":false,"busy":true,"context_seeded":false,"error":"busy: a native editor session owns the mic"}`, carried by an **internal discriminator decided inside the existing under-lock rejection** (no second read, no race), while generic contention, invalid mode/context, every other error, and every success shape stay byte-identical. **No wire alias, no protocol-v1 change.**

**Deliverable** (2 source files + 2 test files; TDD):
1. `voice_typing/daemon.py` — (a) `ArmOutcome` gains a trailing `native_busy: bool = False`; (b) `_start_fenced`'s native-owner branch sets `native_busy=True` (the generic-contention and toggle-path busy branches stay False); (c) `_context_reply` maps `reason=="busy" and native_busy` to the sibling envelope BEFORE the generic `errors` table; (d) [Mode A] `ControlServer` wire docstring gains the native-owner reply line.
2. `voice_typing/ctl.py` — [Mode A] `--context-stdin` help describes the native-owner denial (no logic change).
3. `tests/test_native_socket.py` — REAL `start-context` requests through the production `ControlServer` with a fake host, across owner stage {STARTING, LISTENING, DRAINING} × mode {omitted, block, stream}: exact sibling envelope, owner stream silent, no session/token/arm-seq change, no host spawn/prime, seed never echoed; plus the generic-contention socket control (shape unchanged, no `busy:true`) and sibling parity.
4. `tests/test_daemon.py` — a seam-level test pinning the discriminator (`out.native_busy` True for native, False for generic); the three existing generic-contention controls stay unchanged.

**Success Definition**:
- (a) With a native owner in STARTING/LISTENING/DRAINING, `{"cmd":"start-context","context":<seed>[,"mode":m]}` for m ∈ {omitted, "block", "stream"} → **exactly** `{"ok": False, "listening": False, "busy": True, "context_seeded": False, "error": "busy: a native editor session owns the mic"}`.
- (b) Nothing else changes: no `_arm_seq` bump, no reservation token, no `prime_prompt` call, no recorder-host spawn, the owner's event stream is silent, `len(srv._sessions)` unchanged, the seed appears in NO frame or log line, and the owner's own Stop later winds down normally.
- (c) Generic contention (no native owner; daemon generically listening/arming/draining) keeps the current shape — `"busy" in error` and NO `busy:true` — and `tests/test_daemon.py::test_start_context_busy_while_{listening,arming,draining}` pass unchanged.
- (d) Sibling commands (`start`, `toggle`, `cancel`) reply the same envelopes as before; `{"cmd":"start"}` under a live owner still returns the 4-key busy dict.
- (e) `timeout 300 .venv/bin/python -m pytest tests/test_native_socket.py tests/test_daemon.py -q` → 0 failed (plus the CLI/control-socket suites); the fast sweep shows no new failures; `git status --short` == the 4 files.

**Confidence Score**: 10/10 — the mismatch is reproduced live on the production `ControlServer`, both busy causes and their exact lines are identified, the discriminator design is the race-free one the research prescribes, `ArmOutcome`'s frozen-dataclass/positional-construction/attribute-consumer facts make the defaulted field provably safe, and the test harness (`_build_env`, `_owner_listening`, `_GatedHost`, `Client`, `_assert_privacy`) is mapped.

---

## User Persona

**Target User**: a script/UI wrapper or the operator invoking `voicectl start --context-stdin` while an editor dictation session is active.

**Use Case**: The operator has Pi/Neovim dictation running and a script runs `voicectl start-block --context-stdin`. Today the reply lacks `busy:true`, so a wrapper that checks `.busy` to display "an editor session owns the mic" instead shows a generic failure. After this fix the wrapper's existing `busy` branch fires.

**Pain Points Addressed**: wire-shape inconsistency across arm commands under a native owner; callers keying on `busy` misclassifying the denial.

## Why

- **Consistency with the documented busy contract.** README/ctl help tell users to key on `busy` to learn an editor session owns the mic; every sibling arm command honors it; `start-context` is the lone exception (PRD §4.8.1 A/B require rejection — behavior is correct; the shape is not).
- **The discriminator must come from the under-lock decision.** `_start_fenced` decides native-vs-generic busy under `self._lock`; `_context_reply` runs outside it. Re-reading owner liveness in the reply would race (owner ends between decision and reply → mislabeled). Carrying a bool on `ArmOutcome` from the decision point is atomic by construction.
- **Provably non-invasive.** `ArmOutcome` is `@dataclass(frozen=True)` with all-positional constructions and attribute-reading consumers → a defaulted trailing field changes no existing call; `_context_reply`'s generic mapping and both success branches are untouched; generic contention is pinned by three existing tests that stay green.

## What

Add `native_busy` to `ArmOutcome`; set it only in `_start_fenced`'s native-owner branch; in `_context_reply` return the sibling envelope for that one case. Update the two Mode A docs. Add socket-level tests across the 3 owner stages × 3 modes + generic control + sibling parity, and a seam-level discriminator test.

### Success Criteria

- [ ] `ArmOutcome.native_busy` exists (default False); `_start_fenced` native branch sets True; generic + toggle busy branches leave False.
- [ ] `_context_reply` returns the exact 5-key sibling envelope for native busy; all other reasons/successes byte-identical.
- [ ] Socket tests: 9 native cases (3 stages × 3 modes) exact-match the envelope; no arm/prime/spawn/session/token change; seed absent from frames + logs.
- [ ] Generic-contention socket control: no `busy:true`; the 3 daemon-level generic controls unchanged and green.
- [ ] Wire docstring + `--context-stdin` help describe the native-owner denial.
- [ ] `git status --short` == `voice_typing/daemon.py`, `voice_typing/ctl.py`, `tests/test_native_socket.py`, `tests/test_daemon.py`.

## All Needed Context

### Context Completeness Check

_Pass._ The bug is reproduced live on the production `ControlServer` with both the wrong and the correct shapes quoted (research §1); the root cause (one reason code, two under-lock causes, exact lines) is identified (research §2); the race-free discriminator design + why-not-re-read is argued (research §3); every edit site has line anchors and verbatim code; the test harness helpers are mapped by line; the three generic-contention controls that must stay green are quoted; and the parallel item is confirmed disjoint.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/P1M2T2S1/research/bug005_native_busy_envelope.md
  why: "§1 the live repro (4 quoted replies). §2 root cause: _start_fenced returns 'busy' from the native branch
        (:3325-3326) AND the generic branch (:3327-3335); _context_reply (:4339-4352) maps both to one string.
        §3 the design (ArmOutcome.native_busy set INSIDE the under-lock decision; _context_reply maps only that
        case) + why not re-read. §4 the tests (socket matrix + generic control + seam test). §5 the two Mode A
        doc edits. §6 scope."
  section: "ALL load-bearing. §2 (root cause), §3 (design), §4 (tests) are the core."
- docfile: plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/architecture/native_lifecycle.md
  why: "§BUG-005 (the item's RESEARCH): ctl maps all three --context-stdin flavors to start-context (no new
        alias); _start_fenced already atomically rejects a live native reservation; generic contention also
        returns reason 'busy'; 'carry a native-specific internal discriminator from the existing under-lock
        decision (or equivalent, no racy re-read)'; map just native-owner denial in _context_reply to the
        sibling envelope; preserve generic contention + invalid request/prime failures; test via the real
        ControlServer with modes omitted/block/stream across STARTING/LISTENING/DRAINING; no host call/token/
        session change; no seed echo."
- file: voice_typing/daemon.py
  why: "ArmOutcome :691-709 (@dataclass(frozen=True); fields ok/listening/reason/context_seeded/tokens/arm_seq;
        all 7 constructions positional — :3324,:3326,:3335,:3370,:3421,:3461,:4418; consumers read attributes).
        _start_fenced :3292-3335: native branch :3325-3326 (`elif self._native_owner_live_locked()`), generic
        branch :3327-3335 (`reject_busy and (...)`). start_context :4304-4337 (calls _start_fenced(reject_busy=True)
        then _context_reply). _context_reply :4339-4361 (the `if not out.ok:` errors table :4341-4352; two
        success branches :4353-4361). ControlServer wire docstring :4919-4929 (the start-context reply lines).
        Sibling busy envelope sites :5343-5361."
  critical: "Add the native_busy field WITH a default at the END of ArmOutcome. Set it ONLY on the native branch.
            In _context_reply, insert the native case BEFORE the `errors` table and keep everything else verbatim."
- file: voice_typing/ctl.py
  why: "--context-stdin help :663-668 (Mode A text only). ctl's rendering (:404) keys on the ERROR text for
        recover; start-context results are rendered by the generic ok/error path — the new error string needs
        no CLI logic. main() :772-791 maps start|start-block|start-stream --context-stdin → wire_cmd
        'start-context' with mode."
  critical: "Help text ONLY. Do not add a wire alias, a new command, or change main()/format_result."
- file: tests/test_native_socket.py
  why: "Harness: _no_subprocess :58, _BHost/_PrimeHost/_GatedHost :73-101, _until :111, Client :121-135 (send/
        recv/expect; .frames wire trace), _build_env :187-212 (production ControlServer + fake host via
        host_factory + FakeClock/ManualTimers), env fixture :215-226, _editor_start :228, _owner_listening
        :234-249, _assert_privacy :287, test_old_clients_during_owner_session :591-640 (the sibling-parity
        + owner-wind-down template)."
  critical: "Use the production path (_owner_listening) — NOT a hand-built session. For STARTING use _GatedHost
             (gated spawn) via _build_env(host_cls=_GatedHost); for DRAINING send the owner's stop and expect
             `finishing` BEFORE sending start-context (the reservation is still live during the drain)."
- file: tests/test_daemon.py
  why: "Generic-contention controls test_start_context_busy_while_listening/_arming/_draining :6259-6307 assert
        `\"busy\" in r[\"error\"]` with NO native owner — they pin the generic shape and must stay green verbatim.
        _make_lazy_daemon(host_factory=_primeable_factory(...)) is the daemon-level seam for the new
        discriminator test."
  critical: "Do NOT modify the three controls. Add the discriminator test beside them."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/
├── daemon.py                 # EDIT: ArmOutcome.native_busy; _start_fenced native branch; _context_reply; wire docstring.
└── ctl.py                    # EDIT: --context-stdin help text (Mode A) only.
tests/
├── test_native_socket.py     # EDIT: + socket matrix (3 stages × 3 modes) + generic control + sibling parity.
└── test_daemon.py            # EDIT: + seam-level discriminator test; 3 generic controls unchanged.
# config.py / config.toml / test_config.py — parallel P1.M2.T1.S3's. README — P1.M3.T3.S1's. Untouched.
```

### Known Gotchas

```python
# CRITICAL #1 — THE DISCRIMINATOR IS SET INSIDE THE EXISTING `with self._lock:` BLOCK, on the native branch
#   ONLY (:3325-3326). Never re-read _native_owner_live_locked() in _context_reply (it runs outside the lock;
#   the owner can end between decision and reply → mislabel). The generic branch (:3335) and the toggle-path
#   busy (:4418) stay native_busy=False.
# CRITICAL #2 — ArmOutcome IS frozen + POSITIONALLY CONSTRUCTED everywhere. Add `native_busy: bool = False`
#   as the LAST field WITH a default; update the `reason` comment block only if useful. Do not reorder fields.
# CRITICAL #3 — _context_reply: insert the native case BEFORE the `errors = {...}` table and return the
#   EXACT 5-key dict {"ok": False, "listening": False, "busy": True, "context_seeded": False,
#   "error": "busy: a native editor session owns the mic"} — keep `context_seeded` (start-context contract)
#   AND add the sibling `busy` + string. Everything below stays verbatim (generic busy, seed-unconfirmed,
#   prompt-unconfirmed, load-failed, aborted, superseded, both success branches).
# CRITICAL #4 — GENERIC CONTENTION MUST NOT CHANGE. The three test_daemon controls assert only `"busy" in
#   error`; your new socket control should additionally assert `reply.get("busy") is None` for the generic
#   case, proving the discriminator did not leak.
# CRITICAL #5 — THE STARTING STAGE NEEDS A GATED SPAWN, AND EVERY OWNER SESSION NEEDS A FRESH ID.
#   _owner_listening returns only at LISTENING. For STARTING: _build_env(host_cls=_GatedHost),
#   _editor_start → recv `starting`, send start-context, assert envelope, release the gate, expect
#   `listening` (owner unaffected). For DRAINING: owner LISTENING → owner sends stop → expect
#   `finishing` → NOW send start-context (reservation still live) → envelope → then `ended`
#   arrives normally. **QA-VERIFIED TRAP:** an id that has already been used for an ended session is
#   RETAINED and rejected as `duplicate_id` (§4.8.1 B) — a parametrized test that starts several
#   owners on ONE env MUST use a distinct id per case (e.g. f"123e4567-e89b-42d3-a456-{i:012d}"),
#   else `_owner_listening` fails on `{'ok': False, 'error': 'duplicate_id'}` (not the code under test).
# CRITICAL #6 — PROVE NON-INTERFERENCE, not just the reply. Per case assert: owner stream silent
#   (pytest.raises(socket.timeout): c.expect(timeout=1.0)), len(env.sessions) unchanged, env.d._arm_seq
#   unchanged, host prime_calls == [] and spawn count unchanged (fake host records), and _assert_privacy(
#   e, caplog, other.frames, secrets=(<seed>,)) — the seed never appears in frames or caplog.
# CRITICAL #7 — NO WIRE ALIAS / NO CLI LOGIC. ctl already maps all three flavors to start-context; do not
#   add cmd=start-with-context. ctl edit is help text only. No protocol-v1 frame changes.
# CRITICAL #8 — AGENTS.md: `timeout 300 .venv/bin/python -m pytest …` + bash-tool timeout; private tmp_path
#   sockets + fakes only (no system daemon/mic/CUDA/desktop). Full paths.
```

## Implementation Blueprint

### Data models and structure

```python
@dataclass(frozen=True)
class ArmOutcome:
    ok: bool
    listening: bool
    reason: str
    context_seeded: bool | None
    tokens: int | None
    arm_seq: int
    native_busy: bool = False   # BUG-005 (P1.M2.T2.S1): True ONLY when reason == "busy" was caused by a live
                                # native owner (decided under _lock in _start_fenced). Lets _context_reply emit
                                # the sibling native envelope WITHOUT re-reading owner state outside the lock.
```

### Implementation Tasks (ordered; TDD — tests RED first)

```yaml
Task 1: EDIT tests/test_native_socket.py — the socket matrix + controls (RED)
  - Parametrized test (owner stage × mode): native envelope exact-match + non-interference assertions
    (Critical #5/#6). Helper `_expect_native_busy(other, seed)`. **Use a FRESH session id per
    parametrized case** (a reused id → `duplicate_id`, a real rule, would fail the harness not the fix;
    QA-verified).
  - Generic-contention socket control (no owner): generic `start` on A; start-context on B → ok False,
    context_seeded False, "busy" in error, reply.get("busy") is None; stop A.
  - Sibling parity: under a LISTENING owner, {"cmd":"start"} → the exact 4-key busy dict (unchanged).

Task 2: EDIT tests/test_daemon.py — the seam-level discriminator test (RED)
  - With a native reservation live (reserve via the daemon's native seam or a stubbed
    _native_owner_live_locked → True under the lock): `out = d._start_fenced(None, reject_busy=True)`
    → reason "busy", native_busy True, arm_seq unchanged. Generic listening case → native_busy False.

Task 3: EDIT voice_typing/daemon.py — ArmOutcome.native_busy + _start_fenced native branch + _context_reply (GREEN)
  - ArmOutcome: add the defaulted trailing field (+ comment).
  - _start_fenced :3326: `return ArmOutcome(False, False, "busy", None, None, self._arm_seq, native_busy=True)`.
  - _context_reply: insert the native case before the errors table (verbatim in Patterns).

Task 4: EDIT docs (Mode A): ControlServer wire docstring (daemon.py :4928) + ctl.py --context-stdin help (:667).

Task 5: VALIDATE — both suites green; CLI + control-socket suites green; fast sweep no new failures; git status == 4 files.
```

### Implementation Patterns & Key Details

```python
# (1) The discriminator at the under-lock decision (daemon.py _start_fenced, native branch ONLY):
            elif self._native_owner_live_locked():   # P1.M1.T3.S4: never supersede/join a native owner
                # BUG-005 (P1.M2.T2.S1): carry WHY from THIS under-lock decision so _context_reply can
                # emit the sibling native envelope without a racy owner re-read outside the lock.
                return ArmOutcome(False, False, "busy", None, None, self._arm_seq, native_busy=True)

# (2) _context_reply — the native case FIRST, everything else verbatim:
        if not out.ok:
            if out.reason == "busy" and out.native_busy:   # BUG-005: NATIVE-owner denial only
                return {"ok": False, "listening": False, "busy": True,
                        "context_seeded": False,
                        "error": "busy: a native editor session owns the mic"}
            errors = {   # generic contention + the rest — UNCHANGED
                "busy": "start-context rejected: busy (arming, listening or draining)",
                ...}

# (3) Socket test core (tests/test_native_socket.py):
NATIVE_BUSY = {"ok": False, "listening": False, "busy": True, "context_seeded": False,
               "error": "busy: a native editor session owns the mic"}
@pytest.mark.parametrize("mode", [None, "block", "stream"])
def test_start_context_native_busy_while_listening(env, caplog, mode):
    c = _owner_listening(env)
    seq0 = e_arm_seq = env.d._arm_seq
    other = Client(e.path)
    msg = {"cmd": "start-context", "context": "some seed text"}
    if mode is not None: msg["mode"] = mode
    other.send(msg)
    assert other.recv() == NATIVE_BUSY
    assert env.d._arm_seq == seq0 and len(env.sessions) == 1
    with pytest.raises(socket.timeout):
        c.expect(timeout=1.0)              # owner stream silent
    _assert_privacy(env, caplog, other.frames, secrets=("some seed text",))
    c.send({"cmd": "stop", "id": SID}); assert c.expect()["event"] == "finishing"
    assert c.expect()["event"] == "ended"; assert c.recv() is None
```

### Integration Points

```yaml
WIRE (no new frames; one reply shape gains a key for ONE cause):
  - start-context: "native-owner denial → {ok:false, listening:false, busy:true, context_seeded:false,
                    error:'busy: a native editor session owns the mic'} (== start/toggle envelope + context_seeded)"
  - unchanged: "generic contention / invalid mode|context / seed-unconfirmed / prompt-unconfirmed / load-failed /
                aborted / superseded / success shapes; start|toggle|cancel envelopes"
INTERNAL:
  - ArmOutcome.native_busy: "default False; True only from _start_fenced's under-lock native branch"
DOCS (Mode A):
  - daemon.py: "ControlServer wire docstring: add the native-owner start-context reply line"
  - ctl.py: "--context-stdin help: 'rejected with busy: a native editor session owns the mic while an editor
              session owns the mic'"
```

## Validation Loop

### Level 1–2 (the gate)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_native_socket.py tests/test_daemon.py -q -k "context or busy or old_clients"
timeout 300 .venv/bin/python -m pytest tests/test_native_socket.py tests/test_daemon.py -q          # 0 failed
timeout 300 .venv/bin/python -m pytest tests/test_voicectl.py tests/test_control_socket.py -q       # routing unchanged
timeout 700 .venv/bin/python -m pytest tests/ --ignore=tests/test_feed_audio.py -q                   # no new failures
# Optional: /home/dustin/.local/bin/ruff check voice_typing/daemon.py voice_typing/ctl.py
```

### Level 3 (live repro, now fixed — production ControlServer, private socket)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python - <<'PY'
import sys, tempfile, pathlib, shutil, pytest
sys.path.insert(0, "tests"); import tests.test_native_socket as tns
mp = pytest.MonkeyPatch(); tmp = pathlib.Path(tempfile.mkdtemp(prefix="vtbug5_"))
e = tns._build_env(tmp, mp)
try:
    owner = tns._owner_listening(e); other = tns.Client(e.path)
    other.send({"cmd": "start-context", "context": "some seed text"}); r = other.recv()
    assert r == {"ok": False, "listening": False, "busy": True, "context_seeded": False,
                 "error": "busy: a native editor session owns the mic"}, r
    other.send({"cmd": "start"}); assert other.recv() == {"ok": False, "listening": False, "busy": True,
                 "error": "busy: a native editor session owns the mic"}
    assert not any("some seed" in f for f in other.frames)
    owner.send({"cmd": "stop", "id": tns.SID}); owner.expect(); owner.expect()
    tns._until(lambda: len(e.sessions) == 0); assert tns._until(lambda: not getattr(e.d, "_drain", False), timeout=4.0)
    g = tns.Client(e.path); g.send({"cmd": "start"}); assert g.recv()["ok"] is True
    g.send({"cmd": "start-context", "context": ""}); rg = g.recv()
    assert rg["ok"] is False and "busy" in rg["error"] and rg.get("busy") is None, rg   # generic shape intact
    print("OK: native → sibling envelope (+context_seeded); generic contention unchanged; no seed echo")
finally:
    e.srv.stop(); mp.undo(); shutil.rmtree(tmp, ignore_errors=True)
PY
```

### Level 4 (scope guard)

```bash
git status --short   # == voice_typing/daemon.py voice_typing/ctl.py tests/test_native_socket.py tests/test_daemon.py
git diff voice_typing/ctl.py | grep '^[-+][^-+]' | grep -v '^[-+]\s*#' | grep -v 'help=' | grep -v '"' | head   # expect nothing non-help
```

## Final Validation Checklist

### Technical Validation
- [ ] Both suites + CLI/control-socket suites green under `timeout`; fast sweep no new failures.
- [ ] Level-3 probe prints OK (native → sibling envelope; generic unchanged; no seed echo).
- [ ] `git status --short` == the 4 files; ctl.py diff is help-text only.

### Feature Validation
- [ ] 9 socket cases (STARTING/LISTENING/DRAINING × omitted/block/stream) exact-match the 5-key envelope.
- [ ] Non-interference proven per case (no arm_seq/token/prime/spawn/session change; owner stream silent; seed absent from frames+logs).
- [ ] Generic contention keeps its shape (no `busy:true`); the 3 daemon controls unchanged and green.
- [ ] Sibling `start`/`toggle`/`cancel` envelopes unchanged; owner Stop winds down normally after the denial.

### Code Quality Validation
- [ ] `ArmOutcome.native_busy` defaulted, trailing; set only on the under-lock native branch (no re-read).
- [ ] `_context_reply` change is a single early-return branch; everything below verbatim.
- [ ] No wire alias, no CLI logic, no config/README edits.

### Documentation & Deployment
- [ ] Wire docstring lists the native-owner start-context reply; `--context-stdin` help mentions the denial.
- [ ] No new env vars/keys; no protocol-v1 change.

---

## Anti-Patterns to Avoid

- ❌ Don't re-read `_native_owner_live_locked()` in `_context_reply` — it runs outside the lock and races the owner's lifetime (Critical #1).
- ❌ Don't set `native_busy=True` on the generic-contention or toggle-path busy branches (Critical #1).
- ❌ Don't insert `native_busy` anywhere but the END of `ArmOutcome` or without a default — positional constructions would break (Critical #2).
- ❌ Don't drop `context_seeded` from the native reply or alter any other `_context_reply` branch (Critical #3).
- ❌ Don't "fix" the generic shape too — generic contention must keep its current reply (Critical #4).
- ❌ Don't hand-build a native session for the socket tests or forget the `finishing` step for DRAINING (Critical #5).
- ❌ Don't assert only the reply — prove non-interference + privacy (Critical #6).
- ❌ Don't add a wire alias / new command / CLI logic (Critical #7). Don't run un-timed commands or touch the live daemon (Critical #8).

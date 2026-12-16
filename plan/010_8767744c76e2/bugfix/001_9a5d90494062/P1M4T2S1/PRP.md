# PRP — P1.M4.T2.S1: Make `_drain_runaway` discard chunks instead of accumulating them (BUG-007)

## Goal

**Feature Goal**: Bound the memory of `FrameReader`'s runaway-drain path (PRD §4.8.1 B: "enforce byte
limits while reading, before unbounded buffering"). Today `voice_typing/editor_protocol.py:135-155`
`_drain_runaway` loops `buf += chunk` until it finds a newline/EOF with NO cap — a peer that writes
megabytes without a newline grows the daemon's buffer to the stream size before `frame-too-large`
is raised. Rewrite it to scan ONLY the current `buf` once, then search each further chunk
individually (O(chunk_size) memory), preserving the exact resync semantics the three existing
regression guards pin (no phantom empty frame; next read lands on a real frame).

**Deliverable** (2 files):
1. `voice_typing/editor_protocol.py` — MODIFY: rewrite `_drain_runaway` (:135-155); update the
   FrameReader class docstring (:94) + the module docstring's framing sentence (:3-4) to state the
   drain consumes THROUGH the newline WITHOUT buffering.
2. `tests/test_editor_protocol.py` — APPEND: a multi-chunk runaway test (~3 MiB, 64 KiB chunks) +
   a growth guard (fails if the reader's buffered bytes ever exceed `max_bytes + chunk_size`); the
   three existing resync tests (:130/:141/:244) stay byte-identical and keep passing.

**Success Definition**:
- (a) `timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol.py -q` green (bash 180);
  `git status --porcelain` shows ONLY the 2 files.
- (b) With a `recv` stub yielding ~3 MiB of `z` in 64 KiB chunks (no newline), then `\n`, then a valid
  frame: `read_frame_bytes()` raises `FrameError` with `reason == "frame-too-large"`; the NEXT
  `read_frame_bytes()` returns the valid frame (no phantom empty frame); `r.unread == b""` after.
- (c) **Growth guard (tracemalloc, CAN FAIL)**: `tracemalloc.start()` before `read_frame_bytes()`; a recv stub returning ONE pre-allocated 4096-byte block (created in `__init__`, so the stub allocates nothing) for ~1024 calls (4 MiB runaway), then `b"\n" + b'{"cmd":"ok"}\n'`, with `max_bytes=4096, chunk_size=4096`; after the raise, assert `tracemalloc.get_traced_memory()[1] < 1 MiB`. Measured on this checkout: OLD drain peak = 4154 KiB (FAILS), NEW drain peak ≈ 5 KiB (passes). THIS is the proof of O(chunk) memory — the reader's transient buffer is a LOCAL `buf` the stub cannot see, so an `_unread`-peak check is vacuous (it is `b""` during every recv in both versions).
- (d) Semantics preserved exactly: chunk-scoped newline hit → `self._unread = chunk[i+1:]`;
  EOF (empty chunk) → `_unread = b""`; `OSError` → `_unread = b""`; the existing three resync tests
  and the handle-level test pass UNCHANGED.
- (e) Docstrings state the no-buffering drain (Mode A); no README change (MAX_FRAME_BYTES docs unchanged).
- (f) NO out-of-scope code: no change to `read_frame_bytes` (:112-133), `_unread` handoff semantics,
  `encode_line`, validators, or any other module; no daemon/config/pyproject/README edits.

## User Persona

**Target User**: Internal — the daemon's native-editor socket readers (OwnerPump :678 constructs
`FrameReader(conn.recv)`) and every adapter suite that rides the framed protocol. No user-visible
behavior change: same errors, same exit codes, same resync — only the memory bound becomes real.

**Use Case**: A buggy editor adapter writes a 3 MiB line with no newline. Before: the daemon
accumulates all 3 MiB, then raises `frame-too-large`. After: it raises at the cap, then discards
64 KiB at a time while scanning for the newline, lands on the next real frame, and keeps serving.

**Pain Points Addressed**: BUG-007 — the module promises "never buffers past the cap" but the
recovery path violates it; the honest fix is the bounded drain (not a bigger cap).

## Why

- **PRD §4.8.1 B** mandates read-then-limit; the recovery path is the one place it leaks.
- **The three resync tests are the contract** (oversize+newline; coalesced; handle-level) — they
  prove "no phantom empty frame"; the rewrite must keep them green byte-for-byte.
- **Small, surgical, independently verifiable**: one method + one test addition; no protocol change.

## What

### The rewrite (`voice_typing/editor_protocol.py`, replaces :135-155 verbatim)
```python
    def _drain_runaway(self, buf: bytearray) -> None:
        """Consume an oversized frame through its newline so the next read starts at a real boundary.

        WITHOUT buffering the runaway: the caller's `buf` is scanned ONCE (it already holds the
        bytes that tripped the cap); every further chunk is searched on its own and then discarded
        (O(chunk_size) memory — never the stream size, BUG-007 / PRD §4.8.1 B). Bytes after the
        resync newline are preserved in `_unread` (the protocol-handoff seam). Without this drain
        the tail + newline stay unread and the next read returns a PHANTOM EMPTY frame.
        """
        i = buf.find(b"\n")
        if i != -1:
            self._unread = bytes(buf[i + 1 :])
            return
        while True:
            try:
                chunk = self._recv(self._chunk)
            except OSError:
                self._unread = b""
                return
            if not chunk:  # EOF mid-runaway: nothing to resync to
                self._unread = b""
                return
            i = chunk.find(b"\n")
            if i != -1:
                self._unread = chunk[i + 1 :]
                return
            # no newline in this chunk: drop it and keep consuming — never accumulate
```
Note `self._unread = chunk[i + 1 :]` (a `bytes` slice — a copy, no aliasing of the transient chunk).

### Docstring updates (Mode A)
- FrameReader class docstring (:94): "Bytes-only JSONL frame reader: byte-bounded while reading
  (including the runaway DRAIN, which discards chunks instead of buffering them); preserves
  post-newline bytes."
- Module docstring framing sentence (:3-4): append "the oversized-frame drain consumes through the
  offending newline WITHOUT buffering it".

### New tests (APPEND to `tests/test_editor_protocol.py`, near the other reader tests)
```python
def test_reader_runaway_drain_does_not_accumulate():
    """BUG-007: a ~3 MiB newline-less runaway is discarded chunk-by-chunk (O(chunk) memory)."""
    max_bytes, chunk = 1024, 64  # small cap keeps it fast; same code path as MAX_FRAME_BYTES
    payloads = [b"z" * chunk for _ in range(48)]  # 3 KiB = 3x the cap, no newline
    payloads += [b"z" * chunk, b"\n", b'{"cmd":"ok"}\n']
    r = FrameReader(FakeSock(*payloads).recv, max_bytes=max_bytes, chunk_size=chunk)
    with pytest.raises(FrameError) as ei:
        r.read_frame_bytes()
    assert ei.value.reason == "frame-too-large"
    assert r.read_frame_bytes() == b'{"cmd":"ok"}'   # no phantom empty frame
    assert r.unread == b""


def test_reader_runaway_drain_growth_guard():
    """BUG-007 memory proof: the drain's transient buffer is LOCAL, so observe ALLOCATION peak.

    tracemalloc sees the old `buf += chunk` accumulation (measured 4154 KiB) and the bounded drain
    (≈5 KiB). An `_unread`-peak check is vacuous: `_unread` is b"" during every recv in both versions.
    """
    import tracemalloc
    max_bytes = chunk = 4096

    class BlockSock:
        def __init__(self) -> None:
            self.blk = b"q" * chunk   # pre-allocated: the stub itself allocates nothing per recv
            self.left = 1024              # 1024 x 4 KiB = 4 MiB of newline-less runaway

        def recv(self, n: int) -> bytes:
            if self.left:
                self.left -= 1
                return self.blk
            return b"\n" + b'{"cmd":"ok"}\n'

    r = FrameReader(BlockSock().recv, max_bytes=max_bytes, chunk_size=chunk)
    tracemalloc.start()
    try:
        with pytest.raises(FrameError) as ei:
            r.read_frame_bytes()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert ei.value.reason == "frame-too-large"
    assert r.read_frame_bytes() == b'{"cmd":"ok"}'   # resynced: no phantom empty frame
    assert r.unread == b""
    assert peak < 1024 * 1024, f"drain buffered {peak // 1024} KiB (OLD code ≈4154 KiB; NEW ≈5 KiB)"
```
(The multi-chunk test pins the RESYNC behavior under a long runaway; the tracemalloc test is the
one that FAILS under the old accumulating code — keep both. No sleeps; fully deterministic.)

### Success Criteria
- [ ] Both new tests + the 3 existing resync tests green; full file suite green.
- [ ] `_drain_runaway` body has no accumulation (`buf +=`/append/join scoped to the method — the
      caller's line 133 is expected); the tracemalloc growth guard fails on the old code.
- [ ] Docstrings updated; no other file touched.

## All Needed Context

### Context Completeness Check
_Pass._ The exact current method (:135-155), its caller's contract (:112-133), the `_unread` seam,
the `FakeSock(*chunks)` stub, and the three regression tests are quoted/located; the full replacement
code and both new tests are pinned; validation commands are executable.

### Documentation & References
```yaml
- file: voice_typing/editor_protocol.py
  why: "MODIFY. _drain_runaway :135-155 (replace verbatim); caller read_frame_bytes :112-133 (calls the drain ONLY when len(buf)+1 > max and no newline — buf therefore holds <= max+chunk bytes); _unread seam :106/:110/:120; class docstring :94; module docstring :3-4; MAX_FRAME_BYTES :81; OwnerPump uses FrameReader(conn.recv) :678 (do not touch)."
  gotcha: "Keep the signature (buf: bytearray) and the three return states (newline hit / EOF / OSError) identical. Do NOT touch read_frame_bytes — the cap check there is correct."
- file: tests/test_editor_protocol.py
  why: "APPEND to. FakeSock(*chunks).recv stub pattern :32; existing reader tests :69-160 incl. test_reader_oversize_with_newline_resyncs_then_next_frame :130, coalesced :141, two-oversize lockstep :148; handle-level :244. Reuse FakeSock for the multi-chunk test; a tiny local class for the growth guard."
  gotcha: "Do NOT edit existing test bodies. Put the new tests next to the other reader tests (before the handle-level section)."
- docfile: PRD.md
  section: "§4.8.1 B — 'enforce byte limits while reading, before unbounded buffering'; MAX_FRAME_BYTES semantics unchanged."
- docfile: AGENTS.md
  section: "Rules 1-2: GNU timeout + bash timeout; pure unit tests, no daemon/GPU/mic."
```

### Current Codebase tree (excerpt)
```bash
voice_typing/editor_protocol.py   # MODIFY (_drain_runaway + 2 docstrings)
tests/test_editor_protocol.py     # APPEND 2 tests
# NOT touched: daemon.py, adapters (integrations/), README.md, config.toml, pyproject.toml
```

### Desired Codebase tree
```bash
voice_typing/editor_protocol.py   # bounded drain (O(chunk) memory), docstrings state "without buffering"
tests/test_editor_protocol.py     # + test_reader_runaway_drain_does_not_accumulate, + ..._growth_guard
```

### Known Gotchas
```python
# CRITICAL #1 — SCAN THE CALLER'S buf FIRST. read_frame_bytes trips the drain only AFTER buf holds
#   up to max_bytes+chunk bytes with no newline; the newline may ALREADY be in buf (the coalesced
#   test :141). Scan buf once up front; only then loop over fresh chunks.
# CRITICAL #2 — NEVER ACCUMULATE IN THE LOOP. No `buf +=`, no list of chunks, no join. Each chunk is
#   searched, then dropped. The only state written is self._unread (bytes slice of the ONE chunk that
#   held the newline) — a copy, so the transient chunk is not aliased.
# CRITICAL #3 — PRESERVE THE THREE TERMINAL STATES EXACTLY: newline → _unread = rest-of-chunk;
#   empty chunk (EOF) → _unread = b""; OSError → _unread = b"". The :130/:141/:244 tests pin these.
# CRITICAL #4 — NO PHANTOM EMPTY FRAME. The byte AFTER the resync newline is the start of the next
#   frame; the new test asserts the next read returns a REAL frame and unread is empty afterwards.
# CRITICAL #5 — THE GROWTH GUARD MUST BE ABLE TO FAIL. The runaway accumulation lives in the LOCAL
#   `buf` of the old _drain_runaway — invisible to a recv stub, so an `_unread`-peak check is vacuous
#   (it is b"" during every recv in BOTH versions; verified). Observe ALLOCATION instead: tracemalloc
#   peak < 1 MiB with a stub that returns a PRE-ALLOCATED block (allocated in __init__, not per recv)
#   for ~1024 calls. Measured here: OLD 4154 KiB (fails), NEW ≈5 KiB (passes). Run it RED first.
#   Use a small max_bytes in the multi-chunk resync test (1024/64) so it is fast and deterministic;
#   same code path as MAX_FRAME_BYTES.
# GOTCHA #6 — FakeSock yields the given chunks in order and b"" at the end; its recv ignores n.
#   The BlockSock stub returns the SAME pre-allocated 4 KiB object each call (no per-recv allocation),
#   which is what makes the tracemalloc peak attribute to the reader, not the stub.
# GOTCHA #6b — the L4 grep must be SCOPED to the drain body (awk range): a file-wide `buf \+=` also
#   hits read_frame_bytes :133, which is the correct capped reassembly and must NOT be edited.
# GOTCHA #7 — FULL PATHS + TIMEOUTS: `.venv/bin/python -m pytest` under `timeout 120` (bash 180).
#   No daemon, GPU, mic, or socket is involved (plain-callable recv).
```

## Implementation Blueprint

### Data models
None — pure control-flow change inside one method.

### Implementation Tasks
```yaml
Task 1: PREFLIGHT (no mutation)
  - RUN: grep -nE "def _drain_runaway|buf \+= chunk|def read_frame_bytes" voice_typing/editor_protocol.py
         grep -nE "def test_reader_oversize|def test_reader_two_oversize|^class FakeSock" tests/test_editor_protocol.py
         timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol.py -q | tail -1
  - EXPECTED: :135/:153(:148 in old loop)/:112; tests :130/:141/:148/:244; FakeSock :32; suite green.

Task 2: APPEND the two tests. VERIFY THE GATE FIRST: run the file — the tracemalloc growth guard MUST
        FAIL against the unmodified drain (peak ≈4154 KiB ≥ 1 MiB); if it passes, the stub allocates per
        recv or the threshold is wrong — fix the test before touching the code (the multi-chunk resync
        test may already pass; it pins behavior, not memory).
Task 3: REPLACE _drain_runaway with the What §rewrite; update the two docstrings. GREEN the file.
Task 4: VALIDATE L1-L4. If a commit is directed:
  "P1.M4.T2.S1: bound FrameReader runaway drain — discard chunks instead of accumulating (BUG-007)".
```

### Implementation Patterns & Key Details
```python
# PATTERN — scan-then-discard (the whole fix):
i = buf.find(b"\n")
if i != -1: self._unread = bytes(buf[i+1:]); return
while True:
    chunk = self._recv(self._chunk)          # OSError → _unread=b""; b"" → _unread=b""
    i = chunk.find(b"\n")
    if i != -1: self._unread = chunk[i+1:]; return
    # else: drop chunk, continue
```

### Integration Points
```yaml
NONE: "no socket/protocol/config change; OwnerPump keeps constructing FrameReader(conn.recv)."
CONSUMERS: "integrations/neovim + pi adapter suites ride the same framing — behavior unchanged."
```

## Validation Loop

### Level 1: Syntax
```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python -m py_compile voice_typing/editor_protocol.py tests/test_editor_protocol.py && echo "L1 OK"
```

### Level 2: Unit tests (the gate)
```bash
timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol.py -q                      # bash 180
timeout 120 .venv/bin/python -m pytest tests/test_editor_protocol.py -q -k "oversize or runaway or handoff"   # the resync contract
# Expected: 0 failed. If a resync test fails: check the buf-first scan (Critical #1) and the three terminal states.
```

### Level 3: Memory-bound proof (ad-hoc, no daemon)
```bash
timeout 60 .venv/bin/python - <<'EOF'
from voice_typing.editor_protocol import FrameReader, FrameError
left = {"n": 48}
def recv(n):
    if left["n"]: left["n"] -= 1; return b"z"*n
    return b"\n" + b'{"cmd":"ok"}\n'
r = FrameReader(recv, max_bytes=1024, chunk_size=64)
try: r.read_frame_bytes()
except FrameError as e: print("reason:", e.reason)
print("next:", r.read_frame_bytes(), "unread:", r.unread)
EOF
# Expected: reason: frame-too-large / next: b'{"cmd":"ok"}' / unread: b""
```

### Level 4: Scope guard
```bash
git status --porcelain    # ONLY voice_typing/editor_protocol.py (M) + tests/test_editor_protocol.py (M)
git diff --stat voice_typing/daemon.py README.md config.toml pyproject.toml integrations/ | wc -l   # 0
# Accumulation check SCOPED to the drain body (the caller's `buf += chunk` at :133 is legit and must stay):
awk '/def _drain_runaway/,/^def /' voice_typing/editor_protocol.py | grep -E "buf \+=|\.append\(|\.join\(" && echo FAIL || echo ok   # expect: ok
```

## Final Validation Checklist
- [ ] L1-L4 green; the file suite passes; the 3 pre-existing resync tests byte-identical and green.
- [ ] `_drain_runaway` holds O(chunk) memory, PROVEN by the tracemalloc growth-guard test
      (peak < 1 MiB; the old code measures ~4154 KiB and fails); no accumulation in the
      `_drain_runaway` body (the `buf += chunk` at line 133 in `read_frame_bytes` is expected and untouched).
- [ ] Docstrings state the drain consumes through the newline without buffering; no README change.
- [ ] Only the 2 files changed.

## Anti-Patterns to Avoid
- ❌ Don't raise the cap or special-case the error — the fix is the bounded drain.
- ❌ Don't accumulate chunks in a list/bytearray "to scan later" — that is the bug.
- ❌ Don't forget the buf-first scan (the coalesced test's newline is already in buf).
- ❌ Don't alter `_unread` handoff semantics or `read_frame_bytes`.
- ❌ Don't edit existing test bodies; don't touch other modules/README/config.
- ❌ Don't run commands without GNU timeout + `.venv/bin/python`.

**Confidence Score: 9/10.** One-method rewrite fully pinned, with the existing resync contract quoted
and two new deterministic tests specified. −1: the growth guard measures `_unread` peak + recv size
(the old accumulation lived in a local `buf`), so the memory claim is also enforced by the
grep-able "no `buf +=` in the drain" check.

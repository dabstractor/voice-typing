# PRP — P1.M2.T1.S3: Read bounded session replies for print and clipboard (BUG-001)

## Goal

**Feature Goal**: Complete the CLI half of **BUG-001**: `voicectl session [--copy]` must retrieve **any retained snapshot within the store cap** (up to 1 MiB of text, ~7 MiB escaped on the wire) instead of dying on the daemon's old 32 KiB reply class. Route `session` through the **shared bounded reply cap** (`MAX_SESSION_REPLY_BYTES`, the S2 daemon contract), **require the complete LF-terminated first line** for session, and **reject over-cap or incomplete replies cleanly** — nothing printed, nothing copied. Command shape, `--copy` flag, success exit, exact stdout, the existing truncation warning on stderr, no-session behavior, `editor-recover`, and every other command stay byte-identical.

**Deliverable** (1 source file + 1 test file; TDD):
1. `voice_typing/ctl.py` — (a) import + re-export `_SESSION_REPLY_MAX_BYTES = MAX_SESSION_REPLY_BYTES` (mirrors `_RECOVERY_REPLY_MAX_BYTES`); (b) `send_command` gains keyword-only `require_newline: bool = False` — when True, EOF before the newline raises `ValueError` naming the condition (no content); the cap check already names only the bound; (c) `main`: `session` takes the bounded branch `send_command(..., extra=extra, max_reply_bytes=_SESSION_REPLY_MAX_BYTES, require_newline=True)` — plain send, no loading hint; (d) Mode A docstring updates (`send_command`, `main`'s session paragraph).
2. `tests/test_voicectl_session.py` — additive: long successful print (exact stdout, exit 0), exact `--copy` payload (mocked clipboard helper), over-cap clean failure, incomplete (EOF-before-LF) clean failure, no-session unchanged, `copy` flag still on the wire, other commands unaffected (no cap, old tail semantics).

**Success Definition**:
- (a) A > 32 KiB session reply (e.g. ~90 KB, 12,000 words) prints `session.text` + ONE trailing newline to stdout, exit 0; `--copy` hands EXACTLY `session.text` to `_copy_session_to_clipboard` (mocked), prints "copied N chars".
- (b) An over-cap reply (tiny monkeypatched cap) or an incomplete reply (peer closes before LF) → `voicectl: <fixed words>` on stderr, exit 1, **stdout empty**, clipboard helper **never called**.
- (c) `{"cmd":"session","copy":true}` is still sent for `--copy`; no-session → exit 1 with the existing message; `truncated` still warns on stderr only.
- (d) `editor-recover` path, all other commands (unbounded default, current EOF-after-bytes tail semantics) byte-identical.
- (e) `timeout 300 .venv/bin/python -m pytest tests/test_voicectl_session.py tests/test_voicectl.py tests/test_voicectl_recover.py tests/test_control_socket.py -q` green; only `voice_typing/ctl.py`, `tests/test_voicectl_session.py`, `README.md` change.

## User Persona

**Target User**: the dictation operator recovering a long session after a crash/target loss; downstream P1.M3.T4.S1 (README sync).
**Use Case**: `voicectl session` after a 5,500+ word dictation → the full retained text prints (or `--copy` stages it), instead of "daemon closed the connection without replying".
**Pain Points Addressed**: recovery text silently unreachable for long sessions; a partial/corrupt reply ever reaching stdout or the clipboard.

## Why

- **BUG-001 (Major) is half-fixed**: S2 makes the daemon emit a bounded `session` reply up to 7 MiB; the CLI still sends `session` through the **unbounded** default read with **no completeness requirement**, so the fix is invisible to users until the client reads that class.
- **PRD §4.2sexies R.6 / README "Session recovery"** promise the retained text is retrievable; core.md: only `session` gains the larger reply class alongside `editor-recover` — the client reader is bound to the **same** cap.
- **Fail-closed discipline**: an over-cap or LF-less reply must never print or copy partial content ("exact output", "no clipboard side effect").

## What

- `session` reads with `max_reply_bytes = MAX_SESSION_REPLY_BYTES` (shared value, own name) **and** `require_newline=True`.
- `send_command` default behavior for every other command is unchanged (no cap; EOF-after-bytes tail semantics preserved).
- Errors are fixed-words stderr lines (bound/condition only, never reply content); exit 1; stdout empty; clipboard untouched.

### Success Criteria

- [ ] `_SESSION_REPLY_MAX_BYTES` re-exported from `daemon.MAX_SESSION_REPLY_BYTES` in `ctl.py`.
- [ ] `send_command(..., require_newline=False)` keyword; True ⇒ EOF-before-LF raises `ValueError` (no content).
- [ ] `main` routes `session` through the bounded + complete-line read; `--copy` wire flag unchanged.
- [ ] Tests: long print exact; `--copy` exact payload (mocked); over-cap clean failure; incomplete clean failure; no clipboard side effects; other commands untouched.
- [ ] `README.md` §Session recovery (Mode A) + `send_command` docstring updated; only 3 files change.

## All Needed Context

### Context Completeness Check

_Pass._ S2's exact contract (cap name/value, reply shape, error strings), the current `send_command`/`main`/`format_result` code with line anchors, the `editor-recover` precedent, the test fakes, and the preserved behaviors are all pinned.

### Documentation & References

```yaml
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M2T1S2/PRP.md
  why: "The daemon-half CONTRACT this item consumes: MAX_SESSION_REPLY_BYTES = MAX_RECOVERY_REPLY_BYTES (7 MiB
        incl. LF) in voice_typing/daemon.py; session reply = unchanged session_reply() payload (6 keys, ok:true;
        no-session → ok:false 'no completed session yet'; copy flag preserved); over-cap → small
        {'ok':false,'error':'session reply too large'}; capped/failed write closes the connection."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/core.md
  why: "Prescribes that ONLY session gains the larger reply class alongside editor-recover and that the CLI
        reader is bound to the same cap."
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M2T1S3/research/session_reply_cli.md
  why: "Distilled CLI surfaces with line anchors, the EOF-after-bytes tail gap, S2 contract, test fakes, design
        decisions (require_newline keyword; default semantics untouched)."
- file: voice_typing/ctl.py
  why: "send_command @:427 (recv(4096) loop, max_reply_bytes post-chunk check naming only the bound, EOF→empty
        ValueError, tail split/decode); imports @:92 + _RECOVERY_REPLY_MAX_BYTES @:131 (the re-export pattern);
        format_result session branch @:332 (stdout = text + ONE newline); _copy_session_to_clipboard @:526;
        main @:650 — --copy usage check @:697, wire routing @:741-775 (editor-recover bounded branch = the
        precedent; session rides the unbounded else), session success path @:831 (truncation warning → copy/print)."
  gotcha: "The existing tail decodes whatever was buffered even without a newline — do NOT change that default;
          gate the completeness requirement behind require_newline=True (session only)."
- file: tests/test_voicectl.py
  why: "running_server(monkeypatch, tmp_path) @:247 private fake peer; _SESSION canned reply; session tests
        monkeypatch ctl._copy_session_to_clipboard (:689/:702/:716) — copy the pattern (G10: never a real
        clipboard)."
- file: tests/test_voicectl_recover.py
  why: "The bounded-reply pattern for editor-recover (over-cap clean failure, tiny monkeypatched cap)."
- file: tests/test_voicectl_session.py
  why: "Existing session CLI tests (S2's gate lists them) — keep green; add the new section here."
- file: README.md
  why: "§ 'Session recovery (voicectl session)' @:290 — Mode A: full stored-text print/copy within the store
        cap; keep the existing retention/truncation distinction."
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/ctl.py                 # EDIT: bounded+complete session read, re-export, docstrings
tests/test_voicectl_session.py      # EDIT: additive bounded-reply cases (mocked clipboard)
README.md                           # EDIT: § Session recovery (Mode A)
# voice_typing/daemon.py = S2 (in flight) — READ-ONLY here. editor_protocol.py untouched.
```

### Desired Codebase tree with files to be added and responsibility of file

```bash
voice_typing/ctl.py                 # + _SESSION_REPLY_MAX_BYTES re-export; + send_command(require_newline=);
                                    #   session routed bounded+complete; Mode-A docstrings
tests/test_voicectl_session.py      # + long print / exact --copy / over-cap / incomplete / no-side-effect cases
README.md                           # § Session recovery: cap-aware print/copy wording
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL #1 — DON'T CHANGE THE DEFAULT send_command TAIL. EOF after some bytes currently decodes the partial
#   line; every other command relies on it. Gate completeness behind require_newline=True (session only).
# CRITICAL #2 — NEVER PRINT OR COPY PARTIAL CONTENT. Over-cap/incomplete ⇒ ValueError (fixed words, bound or
#   condition only) BEFORE json.loads; main maps to stderr + exit 1; stdout stays empty; clipboard helper never
#   reached (it only runs on ok:true + code 0).
# CRITICAL #3 — SHARE THE CAP, DON'T DUPLICATE IT. Import MAX_SESSION_REPLY_BYTES from daemon (S2's name);
#   if S2 hasn't landed, the import fails loudly — do NOT add a fallback constant (pin the dependency).
# CRITICAL #4 — EXACT OUTPUT PRESERVED. stdout == session.text + ONE "\n"; --copy sends {"copy": true} on the
#   wire and passes EXACTLY session.text to the helper; truncation warning → stderr only; no-session → exit 1.
# CRITICAL #5 — NO LOADING HINT for session (plain send, like editor-recover); editor-recover untouched.
# CRITICAL #6 — HERMETIC. running_server/private fake peer + mocked _copy_session_to_clipboard; no live daemon,
#   no system clipboard (G10). Full paths + functional `timeout` on every command (AGENTS.md). pytest>=9.1.1.
```

## Implementation Blueprint

### Data models and structure

None new. One module-level int re-export; one keyword-only bool parameter; one routing branch.

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: ADD failing tests FIRST (RED) — additive section in tests/test_voicectl_session.py.
  - Reuse running_server + the mocked _copy_session_to_clipboard pattern; a fake peer that writes a canned
    JSON line + b"\n" (long: ~90 KB text), or closes before the LF (incomplete), or exceeds a tiny
    monkeypatched ctl._SESSION_REPLY_MAX_BYTES (over-cap).
  - Cases: (1) long print → stdout == text + "\n", exit 0; (2) --copy → helper called once with EXACTLY text,
    "copied N chars", exit 0, stdout has no session text beyond the notice; (3) over-cap → exit 1, stderr names
    the bound, stdout empty, helper NOT called; (4) incomplete (EOF before LF) → exit 1, fixed-words stderr,
    stdout empty, helper NOT called; (5) no-session reply → existing message, exit 1; (6) wire: request line
    carries "copy": true for --copy; (7) send_command default: EOF-after-bytes WITHOUT require_newline keeps
    today's behavior; with require_newline=True raises.
  - RUN (RED): timeout 300 .venv/bin/python -m pytest tests/test_voicectl_session.py -q -k 'bounded or
    incomplete or over_cap or long' → fails (session still unbounded; no require_newline).

Task 2: EDIT voice_typing/ctl.py — send_command + re-export (GREEN part 1).
  - Import MAX_SESSION_REPLY_BYTES from voice_typing.daemon (next to the recovery import); add
    `_SESSION_REPLY_MAX_BYTES: int = MAX_SESSION_REPLY_BYTES` with a comment mirroring :129-131.
  - send_command(..., *, max_reply_bytes=None, require_newline: bool = False): after the recv loop, if
    require_newline and b"\n" not in buf and buf is non-empty → raise ValueError("daemon reply ended before its
    newline — refused") (fixed words). Empty buffer keeps the existing "without replying" error.
  - Docstring (Mode A): name the session reply class (shared 7 MiB cap), the completeness rule, and that other
    commands keep the unbounded default.

Task 3: EDIT voice_typing/ctl.py — main routing (GREEN part 2).
  - Add `elif wire_cmd == "session":` beside the editor-recover branch:
    send_command(socket_path, wire_cmd, extra=extra, max_reply_bytes=_SESSION_REPLY_MAX_BYTES,
    require_newline=True). Keep the ValueError handler (stderr + return 1) as-is — stdout stays empty because
    format_result is never reached.
  - Update main's session paragraph docstring (Mode A): full stored text within the store cap; over-cap/
    incomplete fail cleanly with nothing printed or copied.

Task 4: EDIT README.md §Session recovery (Mode A) — the print/copy now retrieves any retained snapshot within
  the store cap; keep the retention (≤2 sessions × 1 MiB) vs truncation (dropped-finals warning) distinction.

Task 5: VALIDATE.
  - timeout 300 .venv/bin/python -m pytest tests/test_voicectl_session.py -q
  - timeout 300 .venv/bin/python -m pytest tests/test_voicectl.py tests/test_voicectl_recover.py tests/test_control_socket.py -q
  - git status --short → ONLY voice_typing/ctl.py, tests/test_voicectl_session.py, README.md.
```

### Implementation Patterns & Key Details

```python
# PATTERN — the bounded, complete-line session read (mirrors the editor-recover branch):
elif wire_cmd == "session":
    # BUG-001: the daemon's session reply is its own (larger) reply class, shared cap, and must be complete.
    response = send_command(socket_path, wire_cmd, extra=extra,
                            max_reply_bytes=_SESSION_REPLY_MAX_BYTES, require_newline=True)

# PATTERN — completeness gate in send_command (default OFF; never changes other commands):
if require_newline and buf and b"\n" not in buf:
    raise ValueError("daemon reply ended before its newline — refused")   # fixed words, no content
```

### Integration Points

```yaml
UPSTREAM — P1.M2.T1.S2 (in flight): provides daemon.MAX_SESSION_REPLY_BYTES + the bounded session write.
  This item imports the constant; it must land first (or the import pins the dependency loudly).
DOWNSTREAM — P1.M3.T4.S1 (README sync): consumes this item's CLI output/error wording.
UNCHANGED: editor-recover path, format_result, _copy_session_to_clipboard, all other commands, daemon.py.
```

## Validation Loop

> Run from `/home/dustin/projects/voice-typing`. Full paths + functional `timeout` (AGENTS.md). Hermetic only.

### Level 1: Syntax & shape

```bash
cd /home/dustin/projects/voice-typing
timeout 60 .venv/bin/python -m py_compile voice_typing/ctl.py
grep -nE '_SESSION_REPLY_MAX_BYTES|require_newline' voice_typing/ctl.py | head -6   # re-export + keyword + session branch
# Expected: compiles; all three present.
```

### Level 2: The contract (unit)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_voicectl_session.py -q          # new + existing session tests
# Expected: all pass. An over-cap/incomplete failure that prints text or calls the clipboard helper = wrong gate.
```

### Level 3: No regression (neighbors)

```bash
cd /home/dustin/projects/voice-typing
timeout 300 .venv/bin/python -m pytest tests/test_voicectl.py tests/test_voicectl_recover.py tests/test_control_socket.py -q
# Expected: 0 failures — default send_command semantics, editor-recover, and the control server untouched.
```

### Level 4: Scope guard

```bash
cd /home/dustin/projects/voice-typing && git status --short
# Expected: ONLY voice_typing/ctl.py, tests/test_voicectl_session.py, README.md. No daemon.py, editor_protocol.py.
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: compiles; re-export, `require_newline`, and the bounded session branch present.
- [ ] L2: session tests green (long print, exact `--copy`, over-cap, incomplete, no-session, wire flag).
- [ ] L3: voicectl/recover/control-socket suites green (defaults unchanged).
- [ ] L4: only the 3 files changed.

### Feature Validation
- [ ] >32 KiB session prints/copies exactly; `--copy` payload byte-exact to `session.text`.
- [ ] Over-cap and EOF-before-LF ⇒ exit 1, stderr fixed words, empty stdout, clipboard untouched.
- [ ] No-session, truncation warning (stderr only), copy wire flag, success exit all unchanged.

### Code Quality Validation
- [ ] Mode A docstrings (`send_command`, `main` session paragraph) + README §Session recovery updated.
- [ ] Cap shared (imported), not duplicated; no fallback constant; no loading hint for session.

## Anti-Patterns to Avoid

- ❌ Don't change `send_command`'s default tail/EOF behavior — gate completeness behind `require_newline=True`.
- ❌ Don't print, partial-decode, or clipboard-stage an over-cap or incomplete reply; don't put reply content in errors.
- ❌ Don't define a local 7 MiB constant — import `MAX_SESSION_REPLY_BYTES` from the daemon (S2's contract).
- ❌ Don't alter `editor-recover`, `format_result`, the copy helper, or any other command's path.
- ❌ Don't run a live daemon or real clipboard in tests; no pytest without `timeout`.

## Confidence Score

**9/10** — a one-file, one-keyword wiring fix with the S2 contract, the exact code anchors, the `editor-recover`
precedent, and the test fakes all pinned; every preserved behavior is enumerated. The −1: S2 lands in parallel,
so `MAX_SESSION_REPLY_BYTES` may not exist yet at implementation start — the PRP makes that a loud import
failure (never a silent fallback) and names the dependency explicitly.

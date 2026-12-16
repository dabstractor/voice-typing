# PRP — P1.M1.T1.S1: Assert the session none-reply error on stderr with empty stdout (BUG-001)

## Goal

**Feature Goal**: Turn the hermetic suite green again by fixing the ONE stale test left behind by the Issue 2 validation fix: `tests/test_voicectl_session.py::test_main_session_none_reply_unchanged` still asserts the `error: no completed session yet` line on **stdout**, while the (correct) product code at `voice_typing/ctl.py` now prints a session FAILURE's text to **stderr** so stdout stays exactly the session text (`voicectl session | wl-copy` can never copy an error string). Change ONLY the test's assertion tail to mirror its two siblings (`out, err = capsys.readouterr(); assert out == ''; assert err == 'error: no completed session yet\n'`), keep the exit-code and no-clipboard assertions, and update the docstring to state the stderr contract.

**Deliverable**: One file — `tests/test_voicectl_session.py`: the assertion tail + docstring of `test_main_session_none_reply_unchanged` (:286-299). **No product code.** (`voice_typing/ctl.py` is correct and MUST NOT be touched.)

**Success Definition**: (a) `timeout 120 .venv/bin/python -m pytest tests/test_voicectl_session.py -q` → **12 passed, 0 failed** (today: 1 failed / 11 passed); (b) the test asserts `code == 1`, `out == ""`, `err == "error: no completed session yet\n"` (exact text, now on `err`), and `calls == []`; (c) the docstring says the error rides stderr (stdout purity); (d) `voice_typing/` untouched; (e) the hermetic sweep's single known failure is gone (P1.M5.T1.S1's baseline becomes 0 failed — the sweep itself is S5's gate, not this subtask's).

## User Persona

**Target User**: The release gate / CI leg / AGENTS.md "clean run" check on the hermetic suite — currently RED at HEAD (`1 failed, 1992 passed, 3 skipped`), which also makes any `-x`/`--maxfail=1` run stop early and hide later results.

**Use Case**: Run the hermetic suite at HEAD → green; `voicectl session` with no completed session → the error on stderr, exit 1, stdout empty, clipboard untouched.

**Pain Points Addressed**: BUG-001 (Major): a stale test contradicts the intended, correct Issue 2 behavior and keeps the whole suite red, so every later gate in this plan fails until it is fixed.

## Why

- **The product behavior is correct by design:** commit `4b17f6c`'s predecessor (the Issue 2 fix) moved the session failure text to stderr (ctl.py:1246-1253: `if cmd == "session" and code != 0: print(text, file=sys.stderr); return code`) — "stdout stays EXACTLY the session text (empty on failure), so `voicectl session | wl-copy` can never copy an error string. Mirrors recover's stdout-purity discipline." Changing the product to satisfy the stale test would REINTRODUCE the exact bug Issue 2 fixed.
- **Only the test is stale:** the two sibling tests in the same file — `test_main_session_over_cap_fails_clean` (:248-265) and `test_main_session_incomplete_reply_fails_clean` (:268-283) — already use the correct shape: `out, err = capsys.readouterr(); assert code == 1; assert out == ""; assert "<fixed words>" in err; assert calls == []`. The none-reply test is the odd one out.
- **PRD contract:** stdout purity for the session command (Issue 2) is the intended behavior; if the test could not pass without a product change, that would contradict the PRD — hence the explicit STOP rule in the contract.

## What

A three-line assertion change plus a docstring sentence in one test. No mocks added (the test already uses the `_session_wire` fake server + a monkeypatched `_copy_session_to_clipboard`).

### Success Criteria

- [ ] `test_main_session_none_reply_unchanged` reads `out, err = capsys.readouterr()`, asserts `code == 1`, `out == ""`, `err == "error: no completed session yet\n"`, `calls == []`.
- [ ] Its docstring states the error rides stderr with stdout empty (Issue 2 stdout purity; `| wl-copy` can never copy an error string).
- [ ] `voice_typing/ctl.py` (and all of `voice_typing/`) untouched.
- [ ] `tests/test_voicectl_session.py` fully green (12 passed).

## All Needed Context

### Context Completeness Check

_Pass._ The stale test's exact body, the two sibling tests' exact assertion shape, the product code it must agree with, the RED reproduction (run this session), and the file's header/imports are all verified below. An agent new to this repo can make the edit from this PRP alone.

### Verified Current State (re-verified this session at HEAD `7458589`)

**The stale test — `tests/test_voicectl_session.py:286-299` (verbatim):**
```python
def test_main_session_none_reply_unchanged(monkeypatch, tmp_path, capsys):
    """(c) The no-session reply rides the SAME bounded branch — existing message,
    exit 1, clipboard untouched."""
    calls: list[str] = []
    monkeypatch.setattr(_ctl, "_copy_session_to_clipboard", lambda t: calls.append(t))
    path = _session_wire(monkeypatch, tmp_path)
    payload = (json.dumps({"ok": False, "error": "no completed session yet"}) + "\n").encode("utf-8")
    t = _serve_one(path, payload, [])
    code = _ctl.main(["session"])
    t.join(timeout=5)
    out = capsys.readouterr().out
    assert code == 1
    assert out == "error: no completed session yet\n"     # ← STALE: asserts stdout
    assert calls == []
```

**The sibling shape to mirror — `test_main_session_incomplete_reply_fails_clean` (:268-283):**
```python
    out, err = capsys.readouterr()
    assert code == 1
    assert out == ""
    assert "ended before its newline" in err
    assert "half a sent" not in err  # no reply content in the error
    assert calls == []
```
(and `test_main_session_over_cap_fails_clean` :260-265 is identical in shape with `"exceeded 64 bytes" in err`).

**The product code (READ-ONLY) — `voice_typing/ctl.py` ~:1246-1253:** `if cmd == "session" and code != 0: print(text, file=sys.stderr); return code` — the none-case is a logical failure (`ok:false` → `format_result`'s first branch → `code 1`, text `error: no completed session yet`). Correct; do not touch.

**RED reproduced this session:** `timeout 120 .venv/bin/python -m pytest tests/test_voicectl_session.py -q --tb=line -p no:cacheprovider` → `1 failed, 11 passed in 0.07s`; `AssertionError: assert '' == 'error: no co...session yet\n'` at `:298` — stdout is empty because the text went to stderr. In the full hermetic sweep: `1 failed, 1992 passed, 3 skipped in 127.44s`.

### Documentation & References

```yaml
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/architecture/system_context.md
  why: §"BUG-001 (Major) — stale test, suite RED at HEAD" pins the test lines (:288-299) vs the product
       lines (ctl.py print-to-stderr) and the fix direction ("assert the error on capsys.readouterr().err
       and stdout == '' (mirrors the recover stdout-purity tests)").
  critical: "Product code is correct; ONLY the test is stale. Any product change here contradicts the PRD."
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/prd_snapshot.md
  why: h2.2/h3.0 Issue 1 (the 1-failed sweep; the exact reproduction command and assertion text) and h2.5
        recommendation #1 ("Update … to assert the error on stderr with empty stdout … and re-run the
        hermetic sweep to confirm 0 failed").
- file: tests/test_voicectl_session.py
  pattern: "Sibling tests use `out, err = capsys.readouterr()` then assert stdout EMPTY + fixed words in
            stderr + `calls == []`. Mirror exactly; the none-reply case can assert the EXACT stderr text
            because the message is fixed (not reply-derived)."
  gotcha: "The file uses `capsys.readouterr()` ONCE per test (it drains the buffers) — read into
           `out, err` in a single call; a second read would return empty strings."
- file: voice_typing/ctl.py
  why: The session failure branch (:1246-1253) — the contract being asserted. READ-ONLY.
```

### Current Codebase tree (relevant slice)

```bash
tests/test_voicectl_session.py     # test_main_session_none_reply_unchanged :286-299 (stale stdout assert)  ← EDIT (only file)
voice_typing/ctl.py                # session failure → stderr :1246-1253 (correct)  ← READ-ONLY
```

### Desired Codebase tree with files to be changed

```bash
tests/test_voicectl_session.py     # MODIFY: assertion tail (out, err; stdout empty; exact stderr) + docstring
# NOTHING ELSE.
```

### Known Gotchas of our Codebase & Library Quirks

```python
# CRITICAL #1 — TEST-ONLY CHANGE. ctl.py is correct. If the new assertion cannot pass without a product
# change, STOP and report (the contract's rule): that would mean the product regressed the Issue 2 fix —
# a different bug, not this subtask. Expected: it passes with ONLY the test edit (verified RED cause:
# stdout is '' and stderr carries the text).

# CRITICAL #2 — EXACT TEXT ON err, EMPTY stdout. assert err == "error: no completed session yet\n" (the
# message is a fixed string, so equality — not `in` — is right, and it pins the trailing newline);
# assert out == "" (stdout purity — the whole point of Issue 2).

# CRITICAL #3 — KEEP THE OTHER TWO ASSERTIONS. `assert code == 1` (logical failure) and `assert calls == []`
# (clipboard untouched) stay exactly as they are.

# GOTCHA #4 — capsys IS A ONE-SHOT DRAIN: `out, err = capsys.readouterr()` in ONE call (the current
# code reads only `.out`; replace that line entirely — do not add a second readouterr()).

# GOTCHA #5 — DOCSTRING: say the error rides stderr with stdout EMPTY (Issue 2 stdout purity: a
# `voicectl session | wl-copy` can never copy an error string), same bounded branch, exit 1, clipboard untouched.

# GOTCHA #6 — DO NOT RUN THE FULL HERMETIC SWEEP HERE. The contract's OUTPUT says the sweep baseline
# "for P1.M5.T1.S1 is 0 failed" — the sweep is S5's gate (it takes ~127 s and must be backgrounded per
# AGENTS.md). This subtask's gate is the single file (seconds). Running the whole sweep in the foreground
# is the exact session-killing pattern the repo's AGENTS.md warns about.

# GOTCHA #7 — TWO-TIMEOUT RULE: `timeout 120 .venv/bin/python -m pytest tests/test_voicectl_session.py -q`
# with the bash-tool timeout at 180. Full path (.venv/bin/python; zsh aliases python3). -p no:cacheprovider
# keeps .pytest_cache out of the tree.

# GOTCHA #8 — NO NEW MOCKS. The test already uses _session_wire + _serve_one + the monkeypatched
# clipboard helper; leave all of that untouched.
```

## Implementation Blueprint

### Data models and structure

None — a test assertion change.

### Implementation Tasks (ordered)

```yaml
Task 0: CONFIRM RED (optional, seconds): timeout 120 .venv/bin/python -m pytest tests/test_voicectl_session.py -q --tb=line -p no:cacheprovider
  → expect 1 failed (test_main_session_none_reply_unchanged), 11 passed. (Verified this session.)

Task 1: EDIT tests/test_voicectl_session.py — the assertion tail of test_main_session_none_reply_unchanged.
  - REPLACE the last three lines:
        out = capsys.readouterr().out
        assert code == 1
        assert out == "error: no completed session yet\n"
        assert calls == []
    WITH (mirrors the siblings :260-265 / :278-283):
        out, err = capsys.readouterr()
        assert code == 1
        assert out == ""                                          # stdout purity (Issue 2): nothing to copy
        assert err == "error: no completed session yet\n"          # the SAME fixed message, on stderr
        assert calls == []
  - REPLACE the docstring with:
        """(c) The no-session reply rides the SAME bounded branch — the fixed message, exit 1,
        clipboard untouched — and (Issue 2) the error rides STDERR with stdout EMPTY, so
        `voicectl session | wl-copy` can never copy an error string."""
  - DO NOT touch anything else in the file or anything under voice_typing/.

Task 2: VERIFY (gates below). If GREEN with only this edit → done. If it still fails, STOP: compare
  the actual stderr line against the expected text (whitespace/trailing newline) — if the PRODUCT text
  differs, that is a product regression to report, not to patch here. Commit only if the orchestrator
  directs: "P1.M1.T1.S1: assert session none-reply error on stderr, stdout empty (BUG-001)".
```

### Implementation Patterns & Key Details

```python
# The whole change: one capsys read into (out, err), stdout asserted EMPTY, the fixed error asserted
# on stderr with exact equality (fixed string + trailing newline), code 1, clipboard untouched.
# Why exact equality is correct here (unlike the siblings' `in`): the none-reply message is a constant
# ("no completed session yet" from the daemon's fixed reply), not derived from reply content.
# Siblings' `"<fixed words>" in err` exist because their messages embed a variable bound/condition.
```

### Integration Points

```yaml
PRODUCT (READ-ONLY): voice_typing/ctl.py session failure branch (:1246-1253) — unchanged; this test now
  pins its stdout-purity contract.
DOWNSTREAM: P1.M5.T1.S1 (final hermetic sweep) expects 0 failed with this fix in place. The validator
  harness C2 (P1.M1.T2.S1) is separate.
NO API/CONFIG/DOC SURFACE CHANGES.
```

## Validation Loop

> AGENTS.md two-timeout rule on every pytest run; `.venv/bin/python -m pytest`; the single-file gate takes <1 s. Do NOT run the full sweep here (S5's gate).

### Level 1: The edit landed (static)

```bash
cd /home/dustin/projects/voice-typing
sed -n '/def test_main_session_none_reply_unchanged/,/assert calls == \[\]/p' tests/test_voicectl_session.py
grep -q 'assert err == "error: no completed session yet\\n"' tests/test_voicectl_session.py && echo "L1a PASS: exact stderr assert present" || echo "L1a FAIL"
grep -q 'assert out == ""' tests/test_voicectl_session.py && echo "L1b PASS: stdout-empty assert present" || echo "L1b FAIL"
grep -c 'capsys.readouterr()' tests/test_voicectl_session.py | xargs -I{} sh -c 'test {} -eq 12 && echo "L1c PASS: still one readouterr per test (12)" || echo "L1c CHECK: {} readouterr calls (expected 12 — no double read)"'
# Expected: L1a/L1b PASS; L1c 12 (one per test — confirms no second drain was added).
```

### Level 2: The file is green (the S1 gate)

```bash
cd /home/dustin/projects/voice-typing
timeout 120 .venv/bin/python -m pytest tests/test_voicectl_session.py -q -p no:cacheprovider 2>&1 | tail -3
# Expected: 12 passed (was 1 failed / 11 passed). Any failure → STOP and inspect the actual stderr text.
```

### Level 3: Product untouched + the contract is the product's (one-off)

```bash
cd /home/dustin/projects/voice-typing
git diff --name-only | grep -vE 'plan/'                # Expected: ONLY tests/test_voicectl_session.py
git diff voice_typing/ | grep -q . && echo "L3 FAIL: product touched" || echo "L3 PASS: voice_typing/ untouched"
timeout 60 .venv/bin/python -m pytest tests/test_voicectl_session.py -q -p no:cacheprovider -k "none_reply or incomplete or over_cap" 2>&1 | tail -2
# Expected: 3 passed — the three failure-path tests now share one shape (stderr + empty stdout + no clipboard).
```

### Level 4: Scope — no stray artifacts

```bash
cd /home/dustin/projects/voice-typing
git status --short | grep -vE 'plan/' | grep -v 'tests/test_voicectl_session.py' && echo "L4 FAIL: unexpected file" || echo "L4 PASS: only the test file changed"
ls .pytest_cache 2>/dev/null && echo "L4 CHECK: cache dir present" || echo "L4 PASS: no cache dir"
# Expected: only the test file modified; no cache dir (thanks to -p no:cacheprovider).
```

## Final Validation Checklist

### Technical Validation
- [ ] `out, err = capsys.readouterr()` (single read); `code == 1`; `out == ""`; `err == "error: no completed session yet\n"`; `calls == []`.
- [ ] Docstring states the stderr/stdout-purity contract.
- [ ] `tests/test_voicectl_session.py` → 12 passed under `timeout 120`.
- [ ] `voice_typing/` untouched; no new mocks; no cache artifacts.

### Feature Validation
- [ ] The test now pins the Issue 2 contract: a session failure's text never reaches stdout.
- [ ] If it had required a product change, the subtask STOPPED and reported (not expected — RED cause verified as stdout-empty).

### Code Quality Validation
- [ ] Mirrors the sibling tests' shape exactly; exact-equality justified by the fixed message.

### Scope Boundary Validation
- [ ] Only `tests/test_voicectl_session.py` changed; no README/config/ctl/validator-harness edits; the full sweep is S5's, not run here.

---

## Anti-Patterns to Avoid

- ❌ Don't touch `voice_typing/ctl.py` to make the old assertion pass — that reintroduces the Issue 2 bug (error text on stdout → `| wl-copy` copies it).
- ❌ Don't add a second `capsys.readouterr()` call — it drains; the second read returns empty strings and would false-pass.
- ❌ Don't loosen to `in` for a fixed message — exact equality (with the trailing newline) is the stronger, correct pin; the siblings use `in` only because their messages embed variables.
- ❌ Don't drop `assert code == 1` or `assert calls == []`.
- ❌ Don't run the full hermetic sweep in the foreground here — ~127 s; it is P1.M5.T1.S1's gate and must be backgrounded per AGENTS.md if run at all.
- ❌ Don't add xfail/skip or any mock — the existing fakes suffice.
- ❌ Don't use bare `pytest`/`python3` (zsh aliases) — `.venv/bin/python -m pytest` under `timeout 120` (bash 180).
- ❌ Don't edit the PRD or any plan file.

---

## Confidence Score

**10/10** for one-pass success. The RED was reproduced this session with the exact assertion text and cause (stdout `''` because the text went to stderr), the two sibling tests' exact shape is quoted, the product branch is verified correct and read-only, and the edit is three assertion lines plus a docstring in one file. The only failure mode (the test still failing after the edit) would indicate a product regression — which the contract explicitly says to STOP and report, and which cannot be confused with success.

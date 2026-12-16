# PRP — P1.M4.T3.S3: Apply the sanitizer at the streaming `type_text` choke point (BUG-008, stream half)

## Goal

**Feature Goal**: Close the STREAM-mode half of BUG-008 (PRD §4.11 / bug-hunt Issue 7). S1 landed
`textproc.strip_unsafe_controls` and wired it into `clean()`, but only block-mode finals pass
through `clean()` (`daemon.py:2308/4184`). Streaming partials take `on_partial` (`streaming.py:606`)
→ `apply_streaming_guards` (~1023) → `_safe_type` → `self._backend.type_text(s)` (~1045), and
`commit()` (:842) types its final directly — so a stream partial carrying ESC/NUL/BEL, zero-width or
bidi controls is injected verbatim today. After this task **no control bytes reach any backend from
the streaming path**, and the engine's bookkeeping (`_tail`, `keep_n`, backspace counts) is in the
SAME stripped space as what is on screen.

**Deliverable** (1 MODIFY source + 1 CREATE test; everything else fenced):
1. `voice_typing/streaming.py` — **MODIFY**: (a) strip at INGEST — the first statement of
   `on_partial(self, text)` and of `commit(self, final_text)`: `text = textproc.strip_unsafe_controls(text)`
   (no new import; `:78` already imports `textproc`); (b) the choke-point enforcement in
   `_safe_type` (:1042-1045): `self._backend.type_text(textproc.strip_unsafe_controls(s))` with a
   one-line comment naming it the enforcement point (P1.M4.T3.S3); (c) module docstring CONSUMES
   line (:57) gains `textproc.strip_unsafe_controls`. **No call-site edits** (`:698/:742/:788/:968/:997`
   stay byte-identical — ingest stripping makes them correct as-is).
2. `tests/test_streaming_sanitize.py` — **CREATE** (hermetic, `RecordingBackend`): the matrix below.

**Success Definition**:
- (a) `timeout 300 .venv/bin/python -m pytest tests/test_streaming_sanitize.py
  tests/test_streaming_core.py tests/test_streaming_commit.py tests/test_streaming_freeze.py
  tests/test_textproc.py -q --tb=short` → 0 failed (baseline: 145 collected in the four existing
  files — record the LIVE number, never hard-code; the new file adds its own).
- (b) Choke-point enforcement: `engine._safe_type("ab\x1b[31m")` → `RecordingBackend.typed ==
  ["ab[31m"]` (ESC deleted, clean text identical); zero-width/bidi partial `"hi\u200bthere\u202e"`
  types `"hithere"`; a clean partial is typed UNCHANGED (byte-identical regression).
- (c) Bookkeeping == typed: after `on_partial("ab\x1b[31m")`, `engine._tail == "ab[31m"` and the
  feedback's last `update_partial` carries no control bytes.
- (d) Diff-space consistency (the proof that ingest, not wrapper-only, is required): partial
  `"ab\x1b[31m"` then `"ab\x1b[31m more"` ⇒ **ZERO** `press_backspace` calls and the second typed
  delta is exactly `" more"` (wrapper-only stripping would rewind 4 chars and retype `"[31m more"`).
- (e) Commit path: partial `"ab\x1b"` then `commit("ab\x1b cd")` ⇒ no typed string contains any
  `_UNSAFE_CONTROLS` member; every `press_backspace(n)` equals the stripped-space tail length
  difference; the final on-screen text ends with `"ab cd "`.
- (f) Invariant sweep over the whole scripted run: `not any(textproc.has_unsafe_controls(s) for s
  in be.typed)` and `not textproc.has_unsafe_controls(engine._tail)` at every step.
- (g) Fences: NO edits to `typing_backends.py` (the six backends — never strip inside), `daemon.py`,
  `textproc.py` (S1 owns the predicate), `vocabulary.py`/`ctl.py` (S2), README; `tests/test_streaming.py`
  (real model) is NEVER run. Single-source rule: `streaming.py` calls `textproc.strip_unsafe_controls`
  — no local re-implementation (grep-pinned).
- (h) DOCS [Mode A]: comment at the choke point + the CONSUMES docstring line. No README change.

## User Persona

**Target User**: Internal — the daemon's streaming engine (`StreamingOutput`) is the only caller;
P1.M5.T1.S1 runs the final hermetic sweep that includes this file. No end-user surface.

**Use Case**: Bulk/stream dictation armed; a decoder partial arrives carrying an ANSI escape or a
zero-width char (vocabulary-taught terms are now rejected by S2, but the decoder and native-editor
`final.text` are external inputs). The partial is sanitized on entry; the guards, minimal-diff,
debounce, `_tail` bookkeeping and the typed delta all operate on the stripped string; the backend
receives only clean text; a later rewind deletes exactly what is on screen.

**Pain Points**: (1) ESC typed into a terminal = an escape sequence (PRD R.3: "No control bytes …
escape sequences"). (2) A sanitizer applied only at the wrapper makes `_tail` longer than the
screen → the next `press_backspace(len(_tail) - keep_n)` over-deletes USER text. (3) A control byte
in the raw partial vs a stripped `_tail` creates a phantom divergence → spurious mid-utterance rewind.

## Why

- BUG-008 is filed "defense-in-depth before keystroke injection"; S1 covered `clean()`, which this
  path bypasses. Realism is low but the blast radius (terminal escape, display spoofing) is high.
- The item's own verification clause mandates "strip before both" when the wrapper strips after the
  committed text is recorded — which is exactly the current shape (every `_safe_type` caller
  records the string it passed, after success).

## What

### Success Criteria

- [ ] Ingest strip in `on_partial` + `commit`; choke-point strip in `_safe_type`; CONSUMES line updated.
- [ ] (b)–(f) pinned by tests; existing hermetic suites unchanged and green.
- [ ] Call sites untouched; fenced files untouched; single-source grep clean; `test_streaming.py` not run.

## All Needed Context

### Context Completeness Check

_Pass._ Every anchor is live-verified (research note §1): the predicate and its delete-vs-space
contract (`textproc.py:57-89`), the import already present (`streaming.py:78`), the choke point and
all five call sites with their record-after-success lines, the raw-partial diff at `:781`, the
backspace arithmetic at `:785`, both ingest points, and the `RecordingBackend` harness
(`test_streaming_core.py:28-46`). The design decision is derived and worked through in §2.

### Documentation & References

```yaml
# MUST READ — this task's design record.
- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M4T3S3/research/streaming_sanitize_chokepoint.md
  section: "§1 anchors table; §2 the three-way desync + worked example + resolution; §3 the \\n/\\t
            trade-off (RECORD, do not implement); §4 fences."

# MUST READ — the single source (S1, landed). CONSUME ONLY.
- file: voice_typing/textproc.py
  why: ":57 _UNSAFE_CONTROL_RANGES (C0, C1, ZWSP/joiners, bidi embeddings/overrides/isolates, word
        joiner, BOM); :71 strip_unsafe_controls — DELETE not replace, PURE, clean text returned
        identically; :82 has_unsafe_controls (honest: TAB counts)."
  gotcha: "\\t\\n\\r are members — standalone callers DELETE them (clean() runs its whitespace join
           FIRST for that reason). On the streaming path this means a decoder newline is deleted
           (word fusion), which is safer than typing Enter but is NOT R.3's 'normalize to a space'.
           Out of contract here — record it, do not add whitespace collapsing to the diff engine."

# MUST READ — the file being MODIFIED.
- file: voice_typing/streaming.py
  why: ":57 CONSUMES line; :78 textproc import (present); :606 on_partial(text) and :842
        commit(final_text) — add the ingest strip as the FIRST statement of each, before any
        diff/guard/bookkeeping/feedback; :1042-1045 _safe_type — the enforcement strip + comment."
  gotcha: "Do NOT touch :698/:742/:788/:968/:997 (the _safe_type callers), :781
           _ci_common_prefix_len, :785/:993 backspace arithmetic, _safe_backspace, or the freeze
           logic. Ingest stripping makes them correct without edits."

# MUST READ — the hermetic harness to reuse.
- file: tests/test_streaming_core.py
  why: ":28 class RecordingBackend(TypingBackend) — type_text :41 records, press_backspace :46
        records n; the `_typed(be)` helper; how an engine is constructed with a feedback stub.
        Mirror the construction pattern in the new test file."
  gotcha: "Import RecordingBackend the way an existing cross-file test does (grep
           `from test_streaming_core import` / `from tests.test_streaming_core import`); if none
           does, define a 10-line local recording backend in the new file — never edit existing
           test bodies."

# READ — grounding + discipline.
- docfile: PRD.md (bug-fix round 001)
  section: "Issue 7 / BUG-008 (the Reproduce line: clean() returns ESC/NUL/ZWSP verbatim before
            S1; typing_backends.py:134-170 applies no filtering); Recommendations ('add a
            control-byte/bidi strip … as defense-in-depth before keystroke injection')."
- docfile: AGENTS.md
  section: "Rules 1-3 (GNU timeout + bash-tool timeout on every command; .venv/bin/python; bounded
            scratch; tests/test_streaming.py is the real-model suite — NEVER run it)."
```

### Current Codebase tree (excerpt)

```bash
voice_typing/textproc.py            # S1: strip_unsafe_controls / has_unsafe_controls / clean() — READ-ONLY
voice_typing/streaming.py           # MODIFY: 2 ingest strips + choke-point strip + CONSUMES line
voice_typing/typing_backends.py     # FENCED (never strip inside the six backends)
tests/test_streaming_core.py        # RecordingBackend harness — untouched (import only)
tests/test_streaming_commit.py      # hermetic consumer suite — untouched
tests/test_streaming_freeze.py      # hermetic consumer suite — untouched
tests/test_streaming.py             # REAL-MODEL suite — NEVER RUN
# NOT YET: tests/test_streaming_sanitize.py
```

### Desired Codebase tree

```bash
voice_typing/streaming.py           # sanitize on ingest + enforce at the choke point
tests/test_streaming_sanitize.py    # hermetic matrix (RecordingBackend)
```

### Known Gotchas

```python
# CRITICAL #1 — WRAPPER-ONLY STRIPPING EATS USER TEXT. Every _safe_type caller records the string
#   it PASSED after success (:701, :745, :791/:794, :970, :998/:1005). If only _safe_type strips,
#   _tail > on-screen text by the number of stripped chars, and the next
#   _safe_backspace(len(self._tail) - keep_n) over-deletes. Hence the INGEST strip (before the
#   diff, guards and bookkeeping) is the load-bearing half; the choke-point strip is the guarantee.
# CRITICAL #2 — THE DIFF RUNS ON THE RAW PARTIAL (:781 _ci_common_prefix_len(vtail, text)). With a
#   stripped _tail vs a raw partial, a control byte is a phantom divergence → spurious rewind.
#   Ingest stripping puts both sides in the same space. Pinned by the ZERO-backspace test (d).
# CRITICAL #3 — INGEST MEANS THE FIRST STATEMENT. In on_partial and commit, before ANY early-return
#   that touches text, before apply_streaming_guards, before feedback.update_partial(text) (:617/:621
#   use the raw partial — after the strip they carry the clean one).
# CRITICAL #4 — DELETE, NOT REPLACE (S1's contract): 'ab\x1b[31m' -> 'ab[31m'; 'hi\u200bthere' ->
#   'hithere'. Never substitute a space (that would change keep_n semantics).
# CRITICAL #5 — NEVER STRIP INSIDE typing_backends.py. The six backends stay byte-identical; the
#   guarantee is enforced at the streaming choke point only (daemon block-mode path is covered by
#   clean() via S1).
# CRITICAL #6 — SINGLE SOURCE: call textproc.strip_unsafe_controls; never re-implement the set
#   (grep-pinned: no `_UNSAFE` or `chr(0x` in streaming.py).
# GOTCHA #7 — An all-control partial strips to "" — assert no exception and that nothing unsafe is
#   typed; record the observed empty-string behaviour rather than over-specifying it.
# GOTCHA #8 — _safe_type's failure path (WARNING + _frozen) is untouched; the strip is a pure
#   pre-transform on the argument, inside the existing try.
# GOTCHA #9 — GNU timeout + bash-tool timeout on EVERY pytest; .venv/bin/python; never
#           tests/test_streaming.py (loads CUDA models, minutes).
```

## Implementation Blueprint

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: PREFLIGHT (no mutation)
  - RUN: grep -n "def strip_unsafe_controls" voice_typing/textproc.py        # S1 landed, else STOP
         grep -n "_safe_type(\|strip_unsafe" voice_typing/streaming.py         # 5 call sites, 0 strips
         timeout 300 .venv/bin/python -m pytest tests/test_streaming_core.py \
           tests/test_streaming_commit.py tests/test_streaming_freeze.py tests/test_textproc.py -q | tail -1
  - EXPECTED: green; RECORD the live count (145 at research time) and any pre-existing red.

Task 1: CREATE tests/test_streaming_sanitize.py FIRST (TDD RED). Reuse RecordingBackend (import
        per the existing cross-file style, else a 10-line local fake). Cases:
  choke_point_strips_esc: engine._safe_type("ab\x1b[31m") is True; _typed(be) == ["ab[31m"]
  choke_point_strips_zero_width_and_bidi: _safe_type("hi\u200bthere\u202e") → ["hithere"]
  choke_point_clean_text_identical: _safe_type("hello world") → ["hello world"] (no regression)
  partial_ingest_matches_bookkeeping: on_partial("ab\x1b[31m") → _tail == "ab[31m"; typed == ["ab[31m"];
    last feedback.update_partial arg has no unsafe chars
  diff_space_zero_rewind: on_partial("ab\x1b[31m"); on_partial("ab\x1b[31m more") → zero
    press_backspace calls; second typed == " more"
  zero_width_partial_stripped: on_partial("hi\u200bthere") → typed == ["hithere"]
  commit_path_sanitized: on_partial("ab\x1b"); commit("ab\x1b cd") → every typed string clean;
    screen text ends with "ab cd "; every backspace n consistent with the stripped tail
  invariant_sweep: over a 4-step scripted run (clean, esc, zwsp, extend): no typed string and no
    _tail snapshot contains any _UNSAFE_CONTROLS member
  all_control_partial: on_partial("\x1b\x00") → no exception, nothing unsafe typed (record observed)
  clean_run_unchanged: a clean 3-partial run produces the exact typed list it did before (mirror an
    existing core test's expected list).

Task 2: MODIFY voice_typing/streaming.py:
  (a) on_partial: first statement `text = textproc.strip_unsafe_controls(text)  # BUG-008: sanitize on
      ingest, BEFORE diff/bookkeeping (P1.M4.T3.S3)`; (b) commit: same on final_text; (c) _safe_type:
      `# BUG-008 choke point: NO control bytes reach any backend from the streaming path
      # (P1.M4.T3.S3) — enforcement; ingest already stripped.` then
      `self._backend.type_text(textproc.strip_unsafe_controls(s))`; (d) :57 CONSUMES line appends
      `textproc.strip_unsafe_controls`. Nothing else.
  → Task 1 GREEN + the four existing hermetic suites GREEN.

Task 3: VALIDATE (below). Commit if directed:
  "P1.M4.T3.S3: sanitize streaming partials/finals on ingest + enforce at the _safe_type choke
   point (BUG-008 stream half)".
```

### Implementation Patterns & Key Details

```python
# on_partial — the FIRST statement (likewise commit on final_text)
def on_partial(self, text: str) -> None:
    text = textproc.strip_unsafe_controls(text)   # BUG-008: ingest — BEFORE diff/guards/bookkeeping

# _safe_type — the enforcement (behaviour otherwise unchanged)
def _safe_type(self, s: str) -> bool:
    try:
        # BUG-008 choke point: no control bytes reach any backend from the streaming path
        # (P1.M4.T3.S3). Enforcement — ingest already stripped; callers record what they passed.
        self._backend.type_text(textproc.strip_unsafe_controls(s))
        return True
    except Exception as exc:  # existing freeze path — UNTOUCHED
        ...
```

### Integration Points

```yaml
PACKAGE SEAM:
  - P1.M5.T1.S1: "the final hermetic sweep includes tests/test_streaming_sanitize.py"
  - block-mode finals: "already sanitized via clean() (S1) at daemon.py:2308/4184 — untouched"
NOT WIRED: "no typing_backends/daemon/textproc/vocabulary/ctl/README changes; no whitespace
            collapsing (recorded trade-off, research §3)."
```

## Validation Loop

```bash
cd /home/dustin/projects/voice-typing
# L1 syntax + purity
timeout 60 .venv/bin/python -m py_compile voice_typing/streaming.py tests/test_streaming_sanitize.py && echo "L1 OK"
env -u WAYLAND_DISPLAY .venv/bin/python -c "import voice_typing.streaming as s; print('import ok')"

# L2 the gate — hermetic ONLY (never tests/test_streaming.py)
timeout 300 .venv/bin/python -m pytest tests/test_streaming_sanitize.py tests/test_streaming_core.py \
  tests/test_streaming_commit.py tests/test_streaming_freeze.py tests/test_textproc.py -q --tb=short | tail -1
# Expected: 0 failed. A core/commit regression ⇒ the ingest strip landed after an early-return or
# the diff/guard — re-read Critical #3.

# L3 direct proof (no compositor, no models) — the desync case that mandates ingest
timeout 60 env -u WAYLAND_DISPLAY .venv/bin/python - <<'EOF'
import voice_typing.textproc as T
from voice_typing.streaming import StreamingOutput
# construct exactly as tests/test_streaming_core.py does with its RecordingBackend + feedback stub,
# then: on_partial("ab\x1b[31m"); on_partial("ab\x1b[31m more")
# assert: be.backspaces == [] and the last typed delta == " more" and not T.has_unsafe_controls(engine._tail)
print("L3 OK")
EOF

# L4 scope + single-source guards
git status --porcelain                     # ONLY: streaming.py(M), tests/test_streaming_sanitize.py(??)
git diff --stat voice_typing/typing_backends.py voice_typing/textproc.py voice_typing/daemon.py \
  voice_typing/vocabulary.py voice_typing/ctl.py README.md | wc -l      # 0
grep -c "strip_unsafe_controls" voice_typing/streaming.py               # 4 (2 ingest + choke + CONSUMES)
grep -c "_UNSAFE\|chr(0x" voice_typing/streaming.py                     # 0 (single source)
grep -c "strip_unsafe_controls" voice_typing/typing_backends.py         # 0 (fence held)
grep -n "CONSUMES" voice_typing/streaming.py | grep -c strip_unsafe_controls   # 1 (DOCS)
```

Every success-criterion letter (a)–(h) maps to a check above that FAILS when the behaviour is wrong:
(b)(c)(d)(e)(f) → named tests in L2; (a) → the L2 count/tail; (g) → L4 greps + `git status`;
(h) → the CONSUMES grep.

## Final Validation Checklist

### Technical Validation
- [ ] L1–L4 green; the five hermetic suites pass with zero edits to existing test bodies.
- [ ] Ingest strip is the first statement of `on_partial` and `commit`; choke-point strip in
      `_safe_type`; the five call sites and all backspace arithmetic untouched.
- [ ] Zero-backspace diff test passes (ingest is load-bearing); `_tail` never holds unsafe chars.
- [ ] `typing_backends.py` untouched; single-source grep clean; `test_streaming.py` never run.

### Feature Validation
- [ ] (b)–(f) met; clean text byte-identical (no regression in typed lists).
- [ ] The `\n`/`\t` deletion-vs-space trade-off is RECORDED in the commit message or handoff note,
      not implemented.

### Code Quality Validation
- [ ] Comment at the choke point + CONSUMES line (DOCS Mode A); no README change.
- [ ] Follows the existing `_safe_type` pattern (pure pre-transform inside the existing try).

## Anti-Patterns to Avoid

- ❌ Don't strip only inside `_safe_type` — `_tail` over-counts and the next rewind eats user text.
- ❌ Don't strip AFTER a guard/diff/early-return in `on_partial`/`commit` — first statement only.
- ❌ Don't replace controls with spaces or add whitespace collapsing — S1's contract is DELETE;
      collapsing changes `keep_n` semantics (recorded trade-off, out of contract).
- ❌ Don't touch `typing_backends.py`, `textproc.py`, `daemon.py`, the call sites, or any existing
      test body; don't re-implement the unsafe set.
- ❌ Don't run `tests/test_streaming.py` or any command without GNU timeout + `.venv/bin/python`.

---

**Confidence Score: 9/10.** Single-file change with every anchor live-verified, the harness named,
the desync worked through with a concrete example, and a test that distinguishes ingest from
wrapper-only stripping. −1: the exact engine-construction incantation for the new test file is
"mirror `test_streaming_core.py`" rather than quoted verbatim (Task 0 reading resolves it).

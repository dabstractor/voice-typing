# PRP — P1.M4.T4.S2: Correct at the final acceptance point — typing, native offers, recovery and feedback share ONE corrected final

## Goal

**Feature Goal**: Honour the user's personal vocabulary (PRD §4.11, `architecture/personal_vocabulary.md`
contract 5) on every *finalized* utterance: the SAME corrected final feeds streaming typing, block typing,
native editor offers, their recovery stores and feedback, and a continuation casing guard never undoes a
preferred term's casing.

**Deliverable** (3 small source edits + 2 test files; nothing else):
1. `voice_typing/daemon.py` — **ADD** one helper `VoiceTypingDaemon._apply_vocabulary(cleaned) -> str` and
   call it at BOTH acceptance points, immediately after `textproc.clean` returned non-empty and BEFORE the
   seed→rolling handoff / typing / offer / feedback / recovery. **ADD** `_sync_preferred_terms()` (called
   from `_arm` and from the helper).
2. `voice_typing/streaming.py` — **ADD** `preferred_terms: tuple[str, ...] = ()` and ONE private `_guard()`
   choke point replacing the four identical `textproc.apply_streaming_guards(...)` calls (default ⇒ byte-identical).
3. `voice_typing/textproc.py` — **EVOLVE** `apply_streaming_guards(committed, fragment, *, preferred_terms=())`:
   skip ONLY rule (a)'s lowercasing when the first cased char begins a preferred term.
4. `tests/test_daemon_vocab_final.py` — **CREATE** (~11 cases). `tests/test_streaming_vocab_casing.py` — **CREATE** (~5 cases).
5. No config / CLI / README / wire changes (DOCS: none). Partials are P1.M4.T4.S1 (do not touch `_on_partial`).

**Success Definition**:
- (a) Gate green: `timeout 500 .venv/bin/python -m pytest tests/test_daemon.py tests/test_native_final_route.py
  tests/test_native_recover.py -q --tb=no` (bash tool timeout 560) AND the wider gate of the Validation Loop.
- (b) Stream final `'Hyperland rocks'` (rule heard=`hyperland` → term=`hyprland`) is typed `'hyprland rocks'`;
  the block final, the native offer text, `NativeRecovery.retain_final`, `SessionRecovery.note_final` and
  feedback `last_final` all carry the identical corrected text.
- (c) A final with no applicable rule is typed/offered/recorded verbatim (zero-diff).
- (d) A mid-sentence continuation does not lowercase a preferred term at the fragment start:
  after committed `"then he said"`, heard `"hyper land rocks"` lands as `"Hyperland rocks "` — NOT `"hyperland rocks "`.
- (e) Rejected (blocklist / min_chars) and cancelled/suppressed finals are untouched by the correction.

## Why

- PRD §4.11: "finals: utterance end is a boundary … The same corrected final feeds stream, block, native
  offers, their feedback and recovery … continuation casing guards must not undo preferred casing … no
  editing previous commits." Hotwords (T3.S1/S2) only bias the decoder; `--instead-of` is deterministic and
  must land on the authoritative final. Today `correct()` is never applied to finals (BUG-005 remainder).
- **Research finding that corrects the item brief**: `textproc.clean` does NO casing (it is whitespace →
  min_chars → blocklist only). The continuation casing guard is `textproc.apply_streaming_guards`, called at
  FOUR sites inside `StreamingOutput` (commit uses `self._committed` as context and lowercases the FIRST
  cased char of the whole final when mid-sentence). So "correct after clean" alone leaves
  `"GraphQL is great"` after `"then he said"` as `"graphQL is great"`. Deliverable 2+3 is the minimal fix,
  default-off (no terms ⇒ identical keystrokes ⇒ every existing engine test stays byte-identical).

## What

`on_final` (generic): gate → drops → `cleaned = textproc.clean(...)` → reject branch → **`cleaned =
self._apply_vocabulary(cleaned)`** → `_handoff_context_prompt(cleaned)` → `_stream.commit(cleaned)` /
Rev 1 `type_text` → `record_final(cleaned)` → `note_final(cleaned)` → latency.
`_native_on_final`: verdict → `cleaned = textproc.clean(...)` → `"filtered"` reject → **`cleaned =
self._apply_vocabulary(cleaned)`** → handoff/refresh → `q.enqueue(cleaned)`. `OfferQueue.enqueue` is
retain-before-offer (`editor_session.py`: `retain_final(sid, seq, stripped)` then `_Item(seq, stripped)`),
so ONE correction reaches the offer AND native recovery. The native route deliberately bypasses
`feedback.record_final` / `SessionRecovery.note_final` — keep that.

### Success Criteria

- [ ] (a)–(e) above, each pinned by a test that FAILS when the helper call is removed/misplaced or the guard
      exemption is missing.

## All Needed Context

### Context Completeness Check

_Pass._ Exact anchors (code strings — line numbers in `daemon.py` DRIFT while S1 lands in parallel: +16
between two reads of the same function), the helper body, the engine/textproc change with its four call
sites, the rules source, the retain-before-offer proof, the fakes and the test matrix are all given.

### Documentation & References

```yaml
- file: voice_typing/daemon.py
  why: the edit sites. ANCHORS (each unique unless noted):
       `cleaned = textproc.clean(text, self._cfg.filter)`  (EXACTLY 2 hits: on_final + _native_on_final —
       verify with `rg -n "cleaned = textproc.clean\(text, self._cfg.filter\)" voice_typing/daemon.py`);
       `self._handoff_context_prompt(cleaned)` (2 hits, right after each clean+reject branch);
       `self._stream.commit(cleaned)`; `payload = cleaned + (" " if self._cfg.output.append_space else "")`;
       `self._feedback.record_final(` / `self._session_recovery.note_final(` (one call site, 2 lines);
       `outcome = q.enqueue(cleaned)`; `self._native_reject_final("filtered")`;
       `self._vocab = getattr(self, "_vocab_pending", None) or _VocabSession()` (in _arm — the ONE install);
       `self._stream = streaming.StreamingOutput(` (ctor); `from voice_typing.vocabulary import
       VocabularyError, default_store` (S1 extends this import with `correct` — reuse it, do not duplicate).
  gotcha: the helper call goes AFTER the `if not cleaned:` reject branch (rejected finals are never
          corrected) and BEFORE `_handoff_context_prompt` (the rolling context should carry the preferred
          spelling). Runs on the reader thread under `_on_final_lock`: pure, fast, no I/O, no text in logs.

- file: voice_typing/vocabulary.py
  why: `correct(text, rules, *, right_closed)` :517 (keyword-only — positional True is a TypeError);
       `Rule` :86 (`Rule(heard=..., term=...)` or positional); boundary = text start/end or a non-(alnum|`_`)
       char; longest heard first; term casing verbatim; `[]`/no match ⇒ the SAME string back.
  gotcha: a term WITH a correction also normalises case variants of the term itself
          (`test_case_variant_of_term_with_correction_is_normalised`); a term with NO correction is never
          rewritten (`test_term_without_correction_is_never_rewritten`).

- file: voice_typing/textproc.py
  why: `clean` :41-78 (NO casing). `apply_streaming_guards(committed, fragment)` :82-150: rule (a)
       lowercases the first cased (alpha, case-distinct) char when `context` is non-empty and does not end
       in `.!?`; rule (b) then strips ONE trailing '.'. THE EDIT SITE of deliverable 3.
  pattern: keep rule (b) exactly as is — tie only the lowercasing to the exemption.

- file: voice_typing/streaming.py
  why: the FOUR guard call sites to route through `_guard`: extend delta (`guarded =
       textproc.apply_streaming_guards(self._guard_context_delta(), delta)`), fresh start
       (`self._guard_context(""), fresh`), revise retype (`self._guard_context(self._tail[:keep_n]), text[k:]`),
       commit (`target = textproc.apply_streaming_guards(self._committed, bare)`).
  gotcha: change NOTHING else. commit compares the displayed tail against the guarded target — with the
          exemption the partial-typed tail (also exempted) and the final agree, so a corrected utterance
          stays a zero-backspace EXTEND at commit.

- file: voice_typing/editor_session.py
  why: `OfferQueue.enqueue` — retain-before-offer proof (see What). `pending_count`, `begin_offer()`
       (returns the outstanding `OfferAttempt` — its text is the offered final), `finish_offer(ok)`.
- file: voice_typing/feedback.py
  why: `record_final(text)` :270 sets `last_final` AND `partial` :282 → `status_snapshot` shows the
       corrected final for free. Do not edit.
- file: voice_typing/session_recovery.py
  why: `SessionRecovery.note_final(text, key=None)` :190; `NativeRecovery.retain_final(sid, seq, text)` :341.

- file: tests/test_daemon.py
  why: fakes only. `_make_cancel_daemon()` :4770 → `(d, fb)`: an ARMED daemon (resident `_FakeHost`,
       `_listening` + `_text_in_flight` set, no threads) — tests call `d.on_final(...)` directly
       (`test_native_final_route.py::test_generic_session_is_byte_identical` does `d.on_final("hello")`).
       `_FakeFeedback` :36 records `fb.finals` (list of `record_final` texts); `_FakeBackend.typed` is a
       list of `("type", payload)` / `("bs", n)`. `_FakeStream` :4754 has NO `on_partial`/`commit` — do
       NOT leave it as `d._stream` in a final test; assign a real engine.
  gotcha: check `d._streaming_now()` before the streaming case; set `d._cfg.output.streaming = True /
          False` to select the commit path vs the Rev 1 `type_text` path.
- file: tests/test_streaming_core.py
  why: `RecordingBackend` :28 (`backend.calls` of `("type", s)` / `("bs", n)`), `_make_stream(backend=None,
       *, streaming=True, clock=None, revision_debounce_s=0.0)` :77 → `(stream, backend, fb)`, `_typed` :92.
- file: tests/test_native_final_route.py
  why: the native-route TEMPLATE. Imports sibling fakes from test_daemon (repo convention). `_wire_native()`
       :232, `native_listening(d, host)` :210 → host; `ev()` :190 builds the ACCEPTED relay event matching the
       latched fence; `host.relay_event = ev()` then `d.on_final(text)`. `_RecordingRecovery` :121 records
       `retain_final` calls. COPY the shape of
       `test_accepted_final_is_retained_queued_and_not_typed` :266 (asserts `d._native_queue.pending_count`,
       nothing typed) and `test_filtered_final_is_rejected_and_seed_kept` :399 (the "filtered" reject).
- file: tests/test_native_recover.py
  why: `_NoBackend(td._FakeBackend)` :53, `_seed(store, sid)` :63 (`store.retain_final(sid, 1, "alpha")`),
       `rc_env` fixture :72 — proves a retained corrected final is what recovery later returns.
- file: tests/native_editor_harness.py
  why: `NativeEditorHarness` :184 (hermetic: "No foreground daemon, no model import, no live socket, no
       mic/CUDA"). `start_session(sid)` :363, `begin_utterance(uid)` :407, `deliver_final(uid, text)` :415,
       `pump_tick()` :396, `lost(sid)` :443, `recover(sid)` :448 → reply dict.
  gotcha: a NEW test file must NOT import torch / ctranslate2 / RealtimeSTT (the "torch must never load"
          tripwire in tests/test_native_editor_harness.py + the autouse blocker in tests/test_cuda_check.py).
- file: tests/test_vocabulary_correct.py
  why: T11b vectors and the `Rule` construction style (`H = Rule(...)`; `correct("Hyperland", H,
       right_closed=True) == "hyprland"`).
- file: tests/test_textproc.py
  why: existing guard tests — must stay green unchanged (the new kwarg defaults to `()`).
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/architecture/personal_vocabulary.md
  section: contract 2 (`correct`), contract 5 (finals in ONE helper right after clean at both sites).
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T4S2/research/final_acceptance_seam.md
  why: verified anchors, the casing-guard finding, retain-before-offer proof, harness inventory.
- docfile: plan/009_ef3b49b0fc0d/bugfix/003_60b4123602a1/P1M4T4S1/PRP.md
  why: the SIBLING contract (partials). S1 inserts `correct(text, rules, right_closed=False)` in `_on_partial`
       only. Do not duplicate it; do not touch `_on_partial`.
```

### Current Codebase tree (relevant slice)

```bash
voice_typing/
  daemon.py          # on_final (clean → type/commit → record_final → note_final); _native_on_final (clean → enqueue)
  streaming.py       # StreamingOutput: 4 × textproc.apply_streaming_guards(...) ; commit()
  textproc.py        # clean() ; apply_streaming_guards()
  vocabulary.py      # correct(text, rules, *, right_closed) ; Rule
  editor_session.py  # OfferQueue.enqueue: retain_final(sid, seq, stripped) → _Item(seq, stripped)
tests/
  test_daemon.py                # _make_cancel_daemon, _FakeFeedback(.finals), _FakeBackend(.typed), _FakeStream
  test_streaming_core.py        # RecordingBackend, _make_stream, _typed
  test_native_final_route.py    # _wire_native, native_listening, ev, _RecordingRecovery
  native_editor_harness.py      # NativeEditorHarness
```

### Desired Codebase tree with files to be added and responsibility of file

```bash
voice_typing/daemon.py                      # MODIFY: _apply_vocabulary + _sync_preferred_terms; 2 call sites; _arm sync
voice_typing/streaming.py                   # MODIFY: preferred_terms attr + _guard() (4 call sites)
voice_typing/textproc.py                    # MODIFY: apply_streaming_guards(..., *, preferred_terms=())
tests/test_daemon_vocab_final.py            # CREATE: generic stream/block, feedback+recovery, native offer+retain,
                                            #        harness journey, no-rewrite, rejected, cancelled
tests/test_streaming_vocab_casing.py        # CREATE: textproc exemption units + engine guard (commit/extend/revise)
```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL: `correct` is keyword-only: correct(text, rules, right_closed=True). Finals ALWAYS True.
# CRITICAL: the helper runs AFTER the `if not cleaned:` branch — a rejected final is never corrected
#           (min_chars/blocklist are decided on what was HEARD; accepted boundary of this contract).
# CRITICAL: rules come from the per-arm snapshot: `self._vocab.rules` (default []); test daemons never run
#           the real __init__, so guard the attribute (S1's pattern):
rules = getattr(self, "_vocab", None); rules = rules.rules if rules is not None else []
# CRITICAL: the casing guard is NOT in textproc.clean — it is apply_streaming_guards inside the ENGINE.
#           Without the exemption a capitalized term at a mid-sentence fragment start is mangled
#           ("GraphQL is" -> "graphQL is"). The exemption must be default-off: preferred_terms=() keeps
#           every existing engine test and S1's tests byte-identical.
# GOTCHA: `_FakeStream` (test_daemon.py:4754) has no commit() — a final test must assign a REAL engine
#         (`_make_stream()`) or the Rev 1 path (output.streaming=False) with the daemon's `_FakeBackend`.
# GOTCHA: the native route bypasses feedback.record_final and SessionRecovery.note_final by design; native
#         recovery is fed by OfferQueue.enqueue (retain-before-offer). Assert on BOTH queue and recovery.
# GOTCHA: line numbers in daemon.py drift while S1 lands — locate edits by the anchor strings above.
# CRITICAL (AGENTS.md): inner `timeout 500` + bash tool timeout 560; --tb=no; no GPU/host/mic needed;
#         never run the daemon in the foreground.
```

## Implementation Blueprint

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: MODIFY voice_typing/textproc.py::apply_streaming_guards   (pure, default-off)
  - SIGNATURE: def apply_streaming_guards(committed: str, fragment: str, *,
               preferred_terms: "tuple[str, ...]" = ()) -> str
  - ADD module helper:
        def _begins_preferred_term(fragment: str, i: int, terms: "tuple[str, ...]") -> bool:
            """True when fragment[i:] starts with a preferred term (verbatim) that ends at a word
            boundary (end of text or a non-(alnum|'_') char)."""
            return any(fragment.startswith(t, i) and (len(fragment) == i + len(t)
                       or not (fragment[i + len(t)].isalnum() or fragment[i + len(t)] == "_"))
                       for t in terms if t)
  - RULE (a): inside the existing `for i, ch in enumerate(fragment)` loop, lowercase the first cased
    char ONLY when `not _begins_preferred_term(fragment, i, preferred_terms)`; keep the `break` and
    rule (b) EXACTLY as they are (the trailing-'.' strip still fires mid-sentence).
  - DOCSTRING: add one paragraph (§4.11: a continuation guard never undoes a preferred term's casing).

Task 2: MODIFY voice_typing/streaming.py::StreamingOutput
  - ADD in __init__: `self.preferred_terms: tuple[str, ...] = ()` (public; set by the daemon at arm).
  - ADD method:
        def _guard(self, context: str, piece: str) -> str:
            """The ONE casing-guard choke point (P1.M4.T4.S2): the arm's preferred vocabulary terms
            keep their casing at a fragment start; no terms ⇒ identical to today."""
            return textproc.apply_streaming_guards(context, piece, preferred_terms=self.preferred_terms)
  - REPLACE the four `textproc.apply_streaming_guards(X, Y)` calls with `self._guard(X, Y)`:
    extend delta, fresh start, revise retype, commit target. Nothing else changes.

Task 3: MODIFY voice_typing/daemon.py
  - IMPORT: ensure `correct` is in `from voice_typing.vocabulary import ...` (S1 adds it; reuse).
  - ADD methods on VoiceTypingDaemon:
        def _sync_preferred_terms(self) -> None:
            """P1.M4.T4.S2: hand the engine THIS arm's preferred TERMS (spellings only; never the heard
            forms; never logged) so apply_streaming_guards never lowercases a term at a fragment start."""
            sess = getattr(self, "_vocab", None)
            terms = tuple(dict.fromkeys(r.term for r in sess.rules)) if sess is not None else ()
            stream = getattr(self, "_stream", None)
            if getattr(stream, "preferred_terms", None) != terms and hasattr(stream, "preferred_terms"):
                stream.preferred_terms = terms

        def _apply_vocabulary(self, cleaned: str) -> str:
            """P1.M4.T4.S2 (PRD §4.11 contract 5): the ONE final-acceptance correction. Runs right
            after textproc.clean returned non-empty at BOTH acceptance points, BEFORE the seed→rolling
            handoff, typing, the native offer, feedback and recovery — every consumer sees the same
            corrected final. Utterance end is a right boundary. Pure; no I/O; never logs text."""
            sess = getattr(self, "_vocab", None)
            rules = sess.rules if sess is not None else []
            self._sync_preferred_terms()
            return correct(cleaned, rules, right_closed=True)
  - on_final: insert `cleaned = self._apply_vocabulary(cleaned)` immediately AFTER the `if not cleaned:`
    reject branch's `return` and BEFORE `self._handoff_context_prompt(cleaned)` (generic site).
  - _native_on_final: insert the same line immediately AFTER `self._native_reject_final("filtered")`'s
    `return` and BEFORE `self._handoff_context_prompt(cleaned)` (native site).
  - _arm: call `self._sync_preferred_terms()` right after
    `self._vocab = getattr(self, "_vocab_pending", None) or _VocabSession()` (covers S1's partial path).
  - VERIFY: `rg -n "_apply_vocabulary\(|correct\(" voice_typing/daemon.py` → the helper def + exactly 2
    call sites + S1's ONE partial `correct(` call inside _on_partial. No other `correct(` anywhere.
    `rg -n "apply_streaming_guards" voice_typing/streaming.py` → exactly ONE hit (inside _guard).

Task 4: CREATE tests/test_streaming_vocab_casing.py   (pure + engine; no daemon)
  - UNITS on textproc.apply_streaming_guards: (1) `("then he said", "GraphQL is", preferred_terms=("GraphQL",))`
    == "GraphQL is" (control without terms == "graphQL is"); (2) term mid-fragment untouched by the exemption:
    ("we deploy", "with GraphQL daily") == "with GraphQL daily"; (3) rule (b) still fires:
    ("then he said", "GraphQL.", ("GraphQL",)) == "GraphQL"; (4) a term that is NOT at the first cased
    position gives no exemption: ("x", "the GraphQL", ("GraphQL",)) == "the GraphQL" (first char already
    lowercase — no-op) AND ("x", "The GraphQL", ("GraphQL",)) == "the GraphQL"; (5) substring is not a term
    start: ("x", "GraphQLish", ("GraphQL",)) == "graphQLish"; (6) session start / after ".!?": unchanged
    with or without terms; (7) default kwarg: every call in tests/test_textproc.py keeps its result
    (run that file).
  - ENGINE (via test_streaming_core._make_stream): (8) commit after a mid-sentence commit:
    stream.commit("then he said"); stream.preferred_terms = ("GraphQL",); stream.commit("graphql is great")
    → the second commit types "GraphQL is great" + the engine's separator, ZERO "bs" calls; (9) the SAME
    sequence with preferred_terms=() types "graphQL is great" (pins that the exemption is what lands);
    (10) zero-diff: with preferred_terms=() a two-commit sequence has the identical `backend.calls` list
    to a fresh engine with the attribute never set; (11) partial fresh start / extend / revise with the
    term at the piece start keep the casing: on_partial("then he said ") → on_partial("GraphQL is") →
    typed pieces never contain "graphQL".

Task 5: CREATE tests/test_daemon_vocab_final.py   (real daemon seams; hermetic)
  - SETUP: `from test_daemon import _make_cancel_daemon`; `from test_streaming_core import _make_stream`;
    `from voice_typing.vocabulary import Rule`; inject rules with
    `d._vocab = SimpleNamespace(rules=[Rule(heard="hyperland", term="hyprland")])` (S1's pattern).
  - (1) STREAM: `stream, backend, _ = _make_stream(); d._stream = stream; d._cfg.output.streaming = True`;
    assert `d._streaming_now()`; `d.on_final("Hyperland rocks")` → concatenated typed text rstrip ==
    "hyprland rocks", no ("bs", n); (2) BLOCK: `d._cfg.output.streaming = False`; `d.on_final("Hyperland
    rocks")` → `d._backend.typed` has one ("type", payload) with payload.rstrip() == "hyprland rocks" and
    `d._rev1_committed.startswith("hyprland rocks")`; (3) FEEDBACK + RECOVERY (stream or block):
    `fb.finals == ["hyprland rocks"]` AND a spy `rec = []; d._session_recovery = SimpleNamespace(note_final=
    rec.append, note_rejected=lambda key=None: None)` → `rec == ["hyprland rocks"]`; (4) NATIVE OFFER +
    RETAIN: copy test_native_final_route's template — `_wire_native()` / `native_listening(d)`,
    `host.relay_event = ev()`, `d.on_final("Hyperland rocks")` → `d._native_queue.pending_count == 1`,
    `d._native_queue.begin_offer().text == "hyprland rocks"` (check the OfferAttempt attribute name),
    the `_RecordingRecovery` retained text == "hyprland rocks", NOTHING typed, `d._feedback.finals == []`
    (native bypasses feedback); (5) HARNESS: one NativeEditorHarness journey — start_session, begin_utterance,
    deliver_final(uid, "Hyperland rocks"), pump_tick, then `lost(sid)` + `recover(sid)` → the recovery
    reply's joined text contains "hyprland rocks" (FOLLOW tests/test_native_editor_harness.py's existing
    recover journey for the exact call shape); (6) NO REWRITE: rules=[] → stream final "Hyperland rocks"
    typed verbatim; with heard="hyperland" the final "Hyperlander rocks" is typed verbatim (substring);
    with heard="kubernetes" absent from the text → verbatim; (7) CASING: rules=[Rule(heard="hyper land",
    term="Hyperland")], engine `_make_stream()`, `d._streaming_now()` true; first `d.on_final("then he said")`
    (no match), then `d.on_final("hyper land rocks")` → the second commit's typed payload == "Hyperland rocks"
    (+ the engine separator), no "graphQL"-style mangling; (8) CASING CONTROL at session start: fresh
    daemon, committed empty, `d.on_final("hyper land rocks")` → "Hyperland rocks" too; (9) REJECTED:
    rules present, `d.on_final("you")` (hermetic blocklist) → nothing typed, `fb.finals == []`, spy shows
    `note_rejected` called and `note_final` NOT called; native: `_native_rejects["filtered"] == 1`,
    `d._native_queue.pending_count == 0`; (10) CANCELLED: with a pending tail on the real engine, call
    `d.cancel()` then `d.on_final("Hyperland rocks")` → nothing further typed (only the cancel rewind),
    `fb.finals == []`; (11) MIN_CHARS boundary: rules present, a final shorter than min_chars stays
    rejected (never rescued by a longer term) — documents the heard-based reject decision.
```

### Implementation Patterns & Key Details

```python
# The seam (both sites identical):
cleaned = textproc.clean(text, self._cfg.filter)
if not cleaned:
    ...reject... ; return
cleaned = self._apply_vocabulary(cleaned)        # ← NEW (contract 5)
self._handoff_context_prompt(cleaned)            # rolling context carries the preferred spelling
# generic: self._stream.commit(cleaned) / type_text ; record_final(cleaned) ; note_final(cleaned)
# native : q.enqueue(cleaned)  → retain_final(sid, seq, cleaned) AND the offer, same text

# Why the engine exemption is needed (worked example, commit path):
#   committed "then he said", final heard "hyper land rocks" → correct → "Hyperland rocks"
#   guard (no terms): first cased char lowercased → "hyperland rocks"   ← preferred casing undone
#   guard (terms=("Hyperland",)): rule (a) skipped → "Hyperland rocks"; rule (b) unchanged
#   displayed tail (partial path, also exempted) == target prefix → zero-backspace EXTEND at commit.
```

### Integration Points

```yaml
DAEMON:
  - add to: voice_typing/daemon.py (_apply_vocabulary, _sync_preferred_terms; _arm sync)
  - pattern: "getattr(self, \"_vocab\", None).rules — the per-arm snapshot from T3.S2; never the store"
ENGINE:
  - add to: voice_typing/streaming.py (preferred_terms attr, _guard)
  - pattern: "public attribute set OFF the reader thread path (arm) and idempotently in the helper"
CONFIG: none. ROUTES/WIRE: none. DOCS: none (M5.T1 syncs README later).
```

## Validation Loop

### Level 1: Syntax & Style (Immediate Feedback)

```bash
ruff check voice_typing/daemon.py voice_typing/streaming.py voice_typing/textproc.py \
  tests/test_daemon_vocab_final.py tests/test_streaming_vocab_casing.py --fix
ruff format voice_typing/daemon.py voice_typing/streaming.py voice_typing/textproc.py \
  tests/test_daemon_vocab_final.py tests/test_streaming_vocab_casing.py
# Expected: zero errors. Fix before proceeding.
```

### Level 2: Unit Tests (Component Validation)

```bash
timeout 300 .venv/bin/python -m pytest tests/test_streaming_vocab_casing.py tests/test_textproc.py -q   # bash 360
timeout 300 .venv/bin/python -m pytest tests/test_daemon_vocab_final.py -q                              # bash 360
# Zero-diff proof for the engine change (all pre-existing pins):
timeout 500 .venv/bin/python -m pytest tests/test_streaming_core.py tests/test_streaming_commit.py \
  tests/test_streaming_freeze.py tests/test_streaming_chunks.py tests/test_zero_diff_rewind.py -q --tb=no  # bash 560
# Expected: all green.
```

### Level 3: Integration Testing (the item's gate + native/harness)

```bash
# REQUIRED GATE (the item's Verify command):
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py tests/test_native_final_route.py \
  tests/test_native_recover.py -q --tb=no                                     # bash tool timeout 560
# Wider gate (harness tripwire included; do NOT add test_cuda_check / real-model suites):
timeout 500 .venv/bin/python -m pytest tests/test_daemon.py tests/test_native_final_route.py \
  tests/test_native_recover.py tests/test_native_editor_harness.py tests/test_daemon_vocab_final.py \
  tests/test_streaming_vocab_casing.py tests/test_textproc.py tests/test_streaming_core.py -q --tb=no   # bash 560
# Expected: all passed, 0 failed. Any FAILED name is a NEW failure.
```

### Level 4: Mutation checks (prove the tests bite)

```bash
# (A) delete the helper call in on_final        → S5 (1)(2)(3)(7) FAIL (raw text typed/recorded)
# (B) delete the helper call in _native_on_final → S5 (4)(5) FAIL (raw offer/retain)
# (C) move the generic call AFTER record_final   → S5 (3) FAIL (feedback uncorrected, typing corrected)
# (D) pass right_closed=False in the helper      → a final ENDING in the heard form stays raw:
#                                                 add that vector to S5 (6): "we use hyperland" → "we use hyprland"
# (E) revert the textproc exemption (terms=())   → S4 (1)(8) FAIL and S5 (7) FAIL ("hyperland rocks")
# (F) apply the exemption when the term is NOT at the first cased position → S4 (4) FAIL
# (G) restore everything → all green; `git status --porcelain` shows exactly the 5 files.
```

## Final Validation Checklist

### Technical Validation

- [ ] Level 1 ruff clean on the 5 files; Level 2 + Level 3 gates green under the dual timeouts.
- [ ] `rg -n "_apply_vocabulary\(" voice_typing/daemon.py` → def + exactly 2 calls; no `correct(` outside
      the helper and S1's `_on_partial` site; `rg -n "apply_streaming_guards" voice_typing/streaming.py`
      → exactly one hit (inside `_guard`).
- [ ] Zero-diff: no terms ⇒ `preferred_terms == ()` ⇒ identical `backend.calls` in every pre-existing
      engine test (ran green, untouched).

### Feature Validation

- [ ] (b) stream + block + native offer + retain_final + note_final + last_final all equal the corrected final.
- [ ] (c) verbatim when no rule applies; (d) casing survives a mid-sentence continuation; (e) rejected and
      cancelled finals untouched (no typed text, nothing recorded, `note_rejected` / `"filtered"` paths).

### Code Quality Validation

- [ ] Helper is pure (no I/O, no lock, no logging of text); runs under `_on_final_lock` only via its callers.
- [ ] No edits to `_on_partial`, vocabulary.py, editor_session.py, feedback.py, session_recovery.py, wire
      schemas, config, README. No previous commits or the immediate-stop tail are ever rewritten.

---

## Anti-Patterns to Avoid

- ❌ Correcting inside `StreamingOutput.commit` or after the guard — splits typing from feedback/recovery.
- ❌ Passing `right_closed=False` for finals (that is S1's partial value).
- ❌ Correcting BEFORE `textproc.clean` — the reject decision (blocklist/min_chars) is made on the heard text.
- ❌ Making the casing exemption unconditional or term-substring-based — must be a word-boundary term start,
      default-off, with rule (b) untouched.
- ❌ Assuming `textproc.clean` lowercases/cases anything — it does not; the engine does.
- ❌ Leaving `_FakeStream` as `d._stream` in a final test (no `commit()` → AttributeError, vacuous asserts).
- ❌ Running the daemon, the real-model suites, or `voicectl` without `timeout`.

## Confidence Score

**8/10** — the daemon seam is two identical one-line insertions with a pure function and proven
retain-before-offer downstream; the residual risk is the engine guard change, fenced by a default-off kwarg,
a single choke point, and the full pre-existing engine suite as a zero-diff gate. S1 lands in parallel in a
disjoint hunk (`_on_partial` + one import); reuse its import, never re-add `correct`.

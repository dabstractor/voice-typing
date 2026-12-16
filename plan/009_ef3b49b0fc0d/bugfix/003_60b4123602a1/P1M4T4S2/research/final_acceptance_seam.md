# P1.M4.T4.S2 research — the final acceptance seam (verified at HEAD 6af026c)

Line numbers in daemon.py DRIFT while P1.M4.T4.S1 lands in parallel (+16 between two reads of
the same function). The PRP anchors on code strings; every anchor below is unique in daemon.py
unless stated.

## A. The two acceptance points (voice_typing/daemon.py)

Generic — `def on_final(self, text)`: listening gate → `with self._on_final_lock:` →
`if self._native_fence is not None: self._native_on_final(text); return` (NATIVE ROUTE FIRST) →
cancel-suppression / sentinel drops → **`cleaned = textproc.clean(text, self._cfg.filter)`** →
`if not cleaned:` rejected branch (note_rejected, streaming freeze, notify, `return`) →
`self._handoff_context_prompt(cleaned)` (seed → rolling) →
`if self._streaming_now(): self._stream.commit(cleaned)` ELSE Rev 1
`self._backend.type_text(cleaned + maybe " ")` + `self._rev1_committed` →
**`self._feedback.record_final(cleaned)`** → **`self._session_recovery.note_final(cleaned)`** →
latency finalize.

Native — `def _native_on_final(self, text)`: `why = self._native_final_verdict(...)`; reject →
`_native_reject_final(why); return` → **`cleaned = textproc.clean(text, self._cfg.filter)`** →
`if not cleaned: self._native_reject_final("filtered"); return` →
`self._handoff_context_prompt(cleaned)` → `self._refresh_context_prompt()` → under `self._lock`:
`outcome = q.enqueue(cleaned)` → `_native_offer_evt.set()` when QUEUED.
The native route BYPASSES feedback.record_final and SessionRecovery.note_final (on_final docstring).
Recovery for native sessions happens downstream: `voice_typing/editor_session.py:377`
`retained = self._recovery.retain_final(self._sid, seq, stripped)` — on the OFFERED text, so a
correction applied to `cleaned` BEFORE `q.enqueue` automatically reaches `retain_final`.

`rg -n "cleaned = textproc.clean\(text, self._cfg.filter\)" voice_typing/daemon.py` → exactly 2 hits.
`rg -n "q.enqueue\(cleaned\)|self._stream.commit\(cleaned\)|record_final\(|note_final\(" voice_typing/daemon.py`

## B. Rules source (T3.S2, landed)

- `class _VocabSession` daemon.py:1256 — fields profile/state/reason/hints_total/applied/omitted and
  `rules: list` (:1276, "P1.M4.T4.S1/S2 consume this").
- `__init__` :1500 `self._vocab = _VocabSession()`; `_arm` :2442
  `self._vocab = getattr(self, "_vocab_pending", None) or _VocabSession()` (the ONE install point).
- Engine: `self._stream = streaming.StreamingOutput(` daemon.py:1606.
- `vocabulary.correct(text, rules, *, right_closed)` vocabulary.py:517 — keyword-only; `Rule` :86;
  boundary = text start/end or a non-(alnum|`_`) char; longest heard first; term casing verbatim;
  `[]`/`""` → unchanged. `_VocabSession` is a dataclass? (has `field(default_factory=list)`) — test
  daemons may lack `_vocab` entirely → the S1 `getattr` guard pattern is the precedent.

## C. THE FINDING the item description gets wrong: the casing guard is NOT in textproc.clean

`textproc.clean` (textproc.py:41-78) = whitespace collapse + min_chars + blocklist. NO casing.
The continuation casing guard is `textproc.apply_streaming_guards(committed, fragment)` (:82):
mid-sentence (context non-empty and not ending in `.!?`) → lowercases the FIRST cased char of the
fragment, then strips ONE trailing '.'. The engine calls it at FOUR sites (streaming.py):
extend delta :664 (ctx `_guard_context_delta()`), fresh start :697, revise retype :737
(ctx `_guard_context(self._tail[:keep_n])`), commit :896 (ctx `self._committed`, whole final).

Consequence: a corrected final `"GraphQL is great"` committed after `"then he said"` becomes
`"graphQL is great"` on screen — the guard undoes the preferred casing at the fragment start.
"Correct AFTER textproc.clean" does not prevent this. Partials (S1) hit the same guard in the
revise path (retype `text[k:]` starting with the term).

Minimal fix (S2 scope, zero-diff when no terms): `apply_streaming_guards(commed, fragment, *,
preferred_terms: tuple[str, ...] = ())` — in rule (a), when the first cased char at index `i`
begins a preferred term (`fragment.startswith(term, i)` and the char after the term is a
non-word char or end), skip ONLY the lowercasing; rule (b) unchanged. Engine: ONE private
`_guard(ctx, piece)` → `apply_streaming_guards(ctx, piece, preferred_terms=self.preferred_terms)`,
replacing the 4 identical calls; `preferred_terms: tuple[str, ...] = ()` public attribute set by
the daemon right after the `_arm` install of `self._vocab`. No terms ⇒ identical call lists ⇒
every existing engine test (test_streaming_core/commit/freeze/chunks, test_zero_diff_rewind) and
S1's tests (they never set the attribute) stay byte-identical.

## D. Block mode (Rev 1, output.streaming=false) and native offers have NO casing guard —
the helper's output is typed/offered verbatim; only the streaming commit path needs C's fix.

## E. Harness survey — see delegate report appended below (fakes, helpers, native queue API).

## E. Harness inventory (verified directly; the bg_delegate handle was lost after a session reload)

tests/test_daemon.py — `_FakeFeedback` :36 (records `fb.finals`); `_FakeBackend` (`.typed` list of
("type", payload) / ("bs", n)); `_make_daemon` :904; `_make_daemon_with_feedback` :2174;
`_make_lazy_daemon` :3614; `_FakeStream` :4754 (NO on_partial/commit); `_make_cancel_daemon()` :4770 →
(d, fb): armed, `_listening` + `_text_in_flight` set, no threads; `d.on_final(...)` callable directly.
tests/test_streaming_core.py — `RecordingBackend` :28 (`.calls`), `FakeClock` :64,
`_make_stream(backend=None, *, streaming=True, clock=None, revision_debounce_s=0.0)` :77 → (stream, backend,
fb), `_typed` :92.
tests/test_native_final_route.py — imports sibling fakes from test_daemon; `_NoBackend` :48, `_NoStream` :58,
`_NoFeedback` :104, `_RecordingRecovery` :121, `_IdentityHost` :166, `ev()` :190, `native_listening(d, host)`
:210, `_wire_native(cfg=None)` :232; templates: `test_accepted_final_is_retained_queued_and_not_typed` :266,
`test_generic_session_is_byte_identical` :291, `test_filtered_final_is_rejected_and_seed_kept` :399.
tests/test_native_recover.py — `_NoBackend` :53, `_seed(store, sid)` :63 (`store.retain_final(sid, 1, "alpha")`),
`rc_env` :72, `ask` :101.
tests/native_editor_harness.py — `NativeEditorHarness` :184 (header: "No foreground daemon, no model import,
no live socket, no mic/CUDA"); `start_session` :363, `wait_for_native_state` :387, `pump_tick` :396,
`begin_utterance(uid)` :407, `deliver_final(uid, text)` :415, `advance` :424, `stop/cancel/lost/recover`
:437-:448.
editor_session.OfferQueue — `enqueue` (retain-before-offer), `begin_offer` :391 → OfferAttempt,
`finish_offer(ok)` :413, `pending_count` :356, `outstanding` :321, `drain_pending` :511.
feedback.record_final :270 sets `last_final` AND `partial` (:282) → status_snapshot shows the final.
tests/test_vocabulary_correct.py — `H = Rule(heard="hyperland", term="hyprland")`;
`correct("Hyperland", H, right_closed=True) == "hyprland"`; `correct("Hyperlander", H, ...) == "Hyperlander"`.

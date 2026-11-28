# Research — P1.M2.T1.S4: Splice and verify one undoable Pi final

Verified against the worktree (S1 landed as `integrations/pi/index.ts` + `editor.ts` — there is NO
`src/wrapper.ts`; S2 landed as `native-client.ts`/`protocol.ts`/`session.ts`/`net-transport.ts`;
S3 in flight adds `src/target.ts` + `src/guard.ts`). Find symbols by name, not line number.

## 1. The primitive (pi_seam_proof.md §findings 1-3; .pi/extensions/voice-editor.ts:140-161)

- `editor.getLines(): string[]`, `editor.getCursor(): {line, col}` — **col is UTF-16 code units**
  (seam proof #2: `"Zoë — naïve 日本語 🫡"` → cursor `{0,36}`; the emoji is 2 units).
- `editor.insertTextAtCursor(text)` — ONE undo snapshot ("atomic for undo"), caret lands at
  **end-of-insert**. Source normalizes CR and tabs and splits on `\n` ⇒ a payload containing any of
  those cannot land byte-exactly ⇒ refuse BEFORE mutating.
- `setText()` is the whole-buffer setter (caret jumps to end-of-buffer) — FORBIDDEN here.
- `tui.requestRender()` (non-force) suffices after programmatic edits; `invalidate()` is a no-op.
- `onChange` fires once per programmatic op (zero-diff ⇒ 0); the app overwrites `editor.onChange`
  after the factory returns — S1's observer is chained ahead of it (`editor.ts:16`, `:98`).

## 2. S1 seam (integrations/pi/editor.ts)

- `_ownMutation` flag (`:80`); `onTextChanged` observer skipped while set (`:98`); a bracket method
  "Run `fn` as an OWN mutation: the change observer is suppressed" (`:151-158`).
- S3's `TargetGuard.beginOwnMutation()/endOwnMutation()` is the public bracket S4 must use.

## 3. S2 client surface (integrations/pi/native-client.ts)

- `cbs.onOffer({seq, text})` (`:68`) — fired only while Listening and delivery enabled (`:354`).
- `ack(seq): boolean` (`:210`) — accepted ONLY for the outstanding seq; writes
  `{cmd:"applied", id, seq}`; returns false (no write) otherwise. Never auto-ACKs, never resends.
- ACK deadline `ACK_DEADLINE_S` (5 s) from OFFER WRITE (`:370`) ⇒ expiry = loss. The splice is one
  synchronous turn, so no timer races — but ack must be the LAST step.
- `lost()` (`:203`) — disables local delivery synchronously before its write.
- No non-terminal "refused" reply was found in the surface (grep `refused` in native-client.ts /
  protocol.ts before implementing; absent ⇒ an unsplicable offer maps to `lost()`, never ack).

## 4. S3 contract (PRP, in flight) — what S4 consumes

`TargetGuard { pin(), revoke(reason), assertLive(), beginOwnMutation(), endOwnMutation() }`,
`TargetCheckpoint { sessionId, editor(ref), revision, caret{line,col}, mode, sendContext, pinnedAt }`,
`isCheckpointLive(editor, cp)`. "revision is the wrapper's change counter (incremented on every
onChange, including own mutations — S4 re-pins with the new value)"; "only S4's own verified edit
advances the checkpoint, once". `guard.pin()` is LOCAL (no socket write; session.ts alone calls
`client.start`). If S3 ships a dedicated advance/re-pin method, prefer it.

## 5. Shared padding oracle (P1.M1.T3.S2, landed)

- `voice_typing/editor_protocol.py:splice_padding(before, text, after) -> (left, right)`; constants
  `OPEN_DELIMITERS = "([{"`, `CLOSE_PUNCTUATION = ")]},.!?;:"`; `_is_ws(ch) = ch.isspace()` — per
  CODE POINT, no normalization. Adapter "inserts before + left_pad + text + right_pad + after and
  places the caret after right_pad".
- Fixture `tests/fixtures/editor_v1.json`: `pad_tables {open_delimiters(3), close_punctuation(9)}`,
  18 cases with `kind:"pad"` and `{before, text, after, expect:[left,right]}` — e.g.
  `("hello","there",", world")→(" ","")`, `("hello","there","world")→(" "," ")`, empty text → `("","")`.
  From `integrations/pi/test/`, the path is `../../../tests/fixtures/editor_v1.json`.
- JS mirror trap: `/\s/` ≠ Python `isspace` (U+001C–001F are Python-space, not JS `\s`; U+FEFF is
  JS `\s`, not Python-space). Use `\p{White_Space}` + the 0x1C–0x1F range; iterate code points
  (`Array.from`), never UTF-16 units.

## 6. Conventions

- `package.json` "test" is an EXPLICIT `node --test` file list ⇒ a new test file must be appended.
- Tests run `.ts` directly ⇒ erasable TS only (no enums / parameter properties).
- Node built-ins only; `docs/client-api.md` documents the onOffer → verify → ack contract.
- README headings: "## Native session client (P1.M2.T1.S2)" (:107), "## Modules" (:116),
  "## Wire contract (v1)" (:125), "## The failure law — no automatic fallback" (:151).

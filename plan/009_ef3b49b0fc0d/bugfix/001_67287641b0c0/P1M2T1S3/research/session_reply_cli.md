# Research — read bounded session replies for print and clipboard (BUG-001, CLI half)

## 1. The bug + the split
BUG-001 (Major): `voicectl session [--copy]` died with "daemon closed the connection without replying" for any
session > ~32 KiB because the daemon encoded the reply with the 32 KiB live-frame encoder. S2 (daemon half, in
flight) routes `session` replies through a dedicated bounded write. S3 (this item) is the CLI half: the client
reader must accept the larger reply class, bound its buffering to the SAME cap, and never print/copy partial text.

## 2. S2 contract assumed landed (from P1M2T1S2/PRP.md)
- `voice_typing/daemon.py`: `MAX_SESSION_REPLY_BYTES: int = MAX_RECOVERY_REPLY_BYTES` (7 MiB incl. LF; own
  name, shared value). `_handle` gains a `session` branch after `editor-recover`: size check → small normal
  `{"ok": false, "error": "session reply too large"}`; `send_line_capped` (absolute 2 s whole-write cap); capped/
  failed write CLOSES the connection. Payload unchanged: `session_reply()` → all 6 snapshot keys, `ok is True`;
  no-session → `{"ok": false, "error": "no completed session yet"}`; `{"cmd":"session","copy":true}` returns the
  same snapshot (copy flag preserved). Standard-size replies stay byte-identical to
  `json.dumps(session_reply(), ensure_ascii=False).encode() + b"\n"`.
- core.md: "Only `session` should gain the larger reply class alongside the already-bounded `editor-recover`."
  The CLI reader is bound to the shared cap.

## 3. CLI surfaces today (voice_typing/ctl.py, HEAD)
- `send_command(socket_path, cmd, extra=None, *, max_reply_bytes=None)` (:427): `settimeout` bounds connect +
  every recv; `recv(4096)` loop until `b"\n"`; when `max_reply_bytes` is set the buffered length is checked
  AFTER each chunk and raises `ValueError("daemon reply exceeded N bytes before its newline — refused")`
  (names the bound, never content). EOF with an empty buffer → `ValueError("daemon closed the connection
  without replying")`. NOTE the existing tail: `bytes(buf).split(b"\n",1)[0].decode(errors="replace")` —
  an EOF AFTER some bytes but BEFORE the newline currently falls through to `json.loads` on a PARTIAL line.
- `main` (:650): `--copy` only valid with `session` (usage 64). Wire routing (:741-775): `editor-recover` is
  the ONE bounded call — `send_command(..., max_reply_bytes=_RECOVERY_REPLY_MAX_BYTES)` where
  `_RECOVERY_REPLY_MAX_BYTES = MAX_RECOVERY_REPLY_BYTES` (re-exported from daemon at :92/:131). `session`
  currently rides the unbounded `else: send_command(socket_path, wire_cmd, extra=extra)` — exactly the gap.
- `format_result` (:227) `session` branch (:332-336): stdout is EXACTLY `session.text` + one terminal newline;
  truncation is reported on stderr by `main`. Success exit 0; ok:false → exit 1 via the error branch.
- `main` session success path (:831+): if `session.truncated` → stderr warning naming dropped finals; then
  `--copy` flow (`_copy_session_to_clipboard(text)` → `(ok, err)`; "copied N chars") or the plain print.
- `_copy_session_to_clipboard` (:526): wl-clipboard + bounded subprocess; ONLY reached on `ok:true` + code 0.

## 4. Test fakes (conventions to reuse)
- `tests/test_voicectl.py`: `running_server(monkeypatch, tmp_path)` (:247) private fake peer fixture; the
  session tests monkeypatch `ctl._copy_session_to_clipboard` (:689/:702/:716) — never a real clipboard (G10);
  `_SESSION` canned reply; `test_main_session_truncation_warns_on_stderr` (:666).
- `tests/test_voicectl_recover.py`: the bounded-reply pattern for `editor-recover` (over-cap clean failure).
- `tests/test_voicectl_session.py` (S2's gate also lists it): existing session CLI tests — must stay green.

## 5. Design decisions
- Route `session` through the bounded read: `max_reply_bytes=_SESSION_REPLY_MAX_BYTES` (re-export of
  `daemon.MAX_SESSION_REPLY_BYTES`, mirroring `_RECOVERY_REPLY_MAX_BYTES`). Plain send, no loading hint.
- Completeness rule: for `session` REQUIRE the complete LF-terminated first line — a reply that ends (EOF)
  before its newline, or that exceeds the cap, is a clean failure (`ValueError` naming only the bound/condition),
  mapped by `main` to exit 1 with nothing on stdout and the clipboard untouched. Implement as a keyword on
  `send_command` (e.g. `require_newline: bool = False`, True only for session) so other commands' behavior is
  byte-identical — do NOT change the default tail semantics.
- Preserve: `{"copy": true}` wire flag, success exit, EXACT stdout (`text` + one `\n`), truncation warning on
  stderr, no-session behavior (ok:false → exit 1, "no completed session yet"), `editor-recover` untouched.

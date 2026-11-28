# Brief D — voice-typing v1 wire grammar + conventions (briefId P1M2T1S1-D)
You are a READ-ONLY research child. Echo the briefId in supervisor asks; never treat it as a file.
CWD: /home/dustin/projects/voice-typing
Authority/edit boundary: modify NOTHING. Your ONLY write is
/home/dustin/projects/voice-typing/plan/009_ef3b49b0fc0d/P1M2T1S1/research/v1_wire_and_conventions.md (create it).
NEVER run the voice-typing daemon or voicectl start/stop/toggle; wrap every possibly-blocking command in
`timeout N`; no logs under /tmp.
Goal: give the implementer of a NEW Pi editor adapter (TypeScript under integrations/pi/) the exact wire grammar
and client-side facts of the native v1 protocol already shipped in this repo, plus repo test/tooling conventions.
MUST-QUOTE verbatim with file:line:
1. voice_typing/editor_protocol.py: the editor-start request fields and validators (cmd, version, id — UUIDv4 rule,
   context — normalization/size cap, others), frame/size caps in bytes.
2. Every daemon->editor event shape (starting; listening [context_seeded/context_reason]; final [seq, text, ...];
   finishing; ended [reason, cause]; pong; the error reply) and every editor->daemon request after the handshake
   (applied, stop, cancel, lost, ping — exact field names and allowed values).
3. ping/lease interval and ACK-deadline constants, MAX_UNSETTLED, the error-code list, ProtocolError /
   native_error_reply signatures; one-line contracts of validate_request / validate_event / write_reject /
   FrameReader / OwnerPump.
4. voice_typing/daemon.py: the ControlServer class docstring (the [Mode A] protocol table + message lifecycle) and
   the `native` block that `status` returns (fields).
5. voice_typing/ctl.py: socket-path resolution (XDG_RUNTIME_DIR default, env override, mode/permissions).
   voice_typing/config.py + config.toml: keys mentioning native/editor/context (grep -n 'native\|editor\|context')
   — especially the context-prompt / focus-based context start keys from P1.M1.T2.S5 and what `_normalize_context`
   (or equivalent) accepts (caps; rejection reasons -> context_reason values).
6. tests/test_native_socket.py: fixtures/helpers that drive the production ControlServer on a private temp socket
   (fake host, tripwire backend, injected clock) — names + file:line + signatures; the client-connection/frame-read
   helper; how a frame trace is asserted; how XDG_RUNTIME_DIR is isolated. Also summarize tests/G1_BASELINE.md
   rules (set-diff of test_daemon.py failures), pyproject.toml (python version, deps, pytest/ruff/mypy config
   presence), and .gitignore entries relevant to integrations/ or node_modules/.
7. integrations/pi/: `ls -la integrations/pi` (package.json/tsconfig.json or only node_modules?); versions
   (grep '"version"' in integrations/pi/node_modules/@earendil-works/pi-coding-agent/package.json,
   .../@earendil-works/pi-tui/package.json, .../typescript/package.json, .../@types/node/package.json); whether
   integrations/pi/node_modules/.bin/tsc exists; `git ls-files integrations | head`.
8. What a client must do on `ended` with unconfirmed text: quote the recovery contract (voicectl recover /
   session_recovery.py docstring, P1.M1.T5) in a few lines — for a README "limits" section.
9. Read plan/009_ef3b49b0fc0d/architecture/system_context.md and plan/009_ef3b49b0fc0d/architecture/verification.md
   and quote the sentences constraining the Pi adapter / integrations/pi location / PTY smoke tests / [Mode A].
Expected output: (1) the notes file with all quotes; (2) final reply ≤ ~2000 words with the complete wire grammar
(every frame as a JSON example with field rules), the timers/caps table, the socket-path rule, test-helper names,
and the integrations/pi toolchain state. If blocked, ask via contact_supervisor instead of guessing.

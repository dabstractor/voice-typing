# Validation Report — voice-typing

**Validated:** `voice-typing` at HEAD **`5ab9ac3`** ("P1.M3.T1.S2: Neovim production-stack PTY journey test"), 2026-11-29 00:29–01:20 EST.
**Input PRD:** "Bug Fix Requirements" — 5 findings raised against `3b6ca98` (BUG-001 critical, BUG-002 major, BUG-003/004/005 minor). At validation time all five were already marked *Complete* in `plan/009_ef3b49b0fc0d/bugfix/002_849a54d224ec/tasks.json` and committed (`d04bb16`, `d49b289`, `4df7ce4`, `b7a802a`/`f143b56`/`f403739`, `4f3eca2`, plus follow-ups `4e149a8`, `020366c`, `7e4eb22`, `5ab9ac3`).
**Environment:** Python 3.12.10, node v24.22.0, NVIM v0.12.6, RTX 3080 Ti; **the operator's production daemon was running under systemd for the whole run** (started 2026-11-28 21:43:36 EST, CUDA model resident, `listening: off`). The checkout is shared with an active implementer (HEAD advanced `7e4eb22 → 5ab9ac3` during analysis; one untracked plan directory appeared). The validator wrote only `validate.sh`, `validation_report.md`, `validation_result.json`.

## Verdict

| | |
|---|---|
| **Issues found** | **2** — 0 critical, **1 major**, 1 minor |
| PRD fix verification | **All five PRD bugs (BUG-001…BUG-005) are fixed and verified on the production stack**, including against a real tokenizer, a real CPU `WhisperModel`, a real Neovim TUI, and the real Pi client |
| Gate suites | **1,576 of 1,577** hermetic pytest cases pass (the single failure is VAL-001), plus **9/9** in the opt-in real-GPU file (1,585/1,586 overall); Neovim Lua gate ALL GREEN; Pi `npm test` 288 pass / 0 fail; `tsc` clean |
| New defect classes found | one stale test left red by the BUG-002 fix (the product behaviour it models is correct); one pre-existing lint nit |

```json
{ "hasIssues": true, "issueCount": 2, "summary": "All five PRD bugs are fixed and verified on the production stack, but the repo's own gate is red at HEAD: BUG-002's behaviour change left tests/test_native_stop_drain.py failing (1 of 1577); plus one pre-existing unused import." }
```

---

## 1. How this was validated

`./validate.sh` (this directory) runs, under AGENTS.md discipline (inner `timeout` + outer caller timeout on every command; the daemon is never run in the foreground; `/tmp` scratch is one `mktemp` dir removed by a trap; every log is size-capped):

| Phase | Tool (as configured by the project) | Result |
|---|---|---|
| 1 Lint | `ruff check --select F,E9 voice_typing` (pyflakes + syntax; the repo configures no linter — README: "pytest is the gate"), `bash -n` on the 9 shell scripts, `shellcheck -S warning` (informational) | **1 FAIL** (VAL-002); bash-n 9/9; shellcheck 1 warning (test script, non-product) |
| 2 Type check | `integrations/pi: npm run typecheck` (`tsc --noEmit`) | PASS; no Python type checker is configured (reported, not invented) |
| 3 Style | none configured in the repo (no `.editorconfig`/prettier/black/ruff style file) | reported as not applicable |
| 4 Unit | every `tests/test_*.py`, **one file per invocation** under `timeout 600`; Neovim gate `integrations/neovim/tests/run.sh` (levels 1–3); Pi `npm test` | **1,576 passed / 1 failed / 0 errors** across 47 files; `test_daemon.py` 292/292 clean; Neovim ALL GREEN; Pi 291 tests: 288 pass, 3 env-gated skips, 0 fail |
| 5 E2E | see §3 — real clients against the **production** `VoiceTypingDaemon` + `ControlServer` on a private `$XDG_RUNTIME_DIR` (the repo's bounded harness), the real `voicectl` CLI, a real CPU `WhisperModel`, the real tokenizer, the real Neovim TUI on a PTY, the real Pi and Pi-Bolt TUIs, and the real-GPU offline pipeline test | **45 of 45 checks PASS** (the only FAILs are in phases 1 and 4) |

Legs that are **opt-in** and were exercised in the final run: `VT_VALIDATE_LIVE=1` (read-only `status`/`recover`/`--help` against the operator's daemon), `VT_VALIDATE_CUDA=1` (`tests/test_feed_audio.py`, real `small.en` on the GPU, no mic/typing), `VT_VALIDATE_EDITOR_TUI=1` (ACCEPTANCE.md T10c: the shipped extension inside real `pi` and `pi-bolt` on private PTYs + the isolated-PTY wrapper smoke for both binaries).

**Not run (deliberately):** `tests/test_idle_and_gpu.sh` and `tests/e2e_virtual_mic.sh` (`VT_VALIDATE_E2E=1`). Both require the systemd unit to be stopped — i.e. stopping the operator's live dictation daemon — and the second one **rebinds the system-wide default audio source**. AGENTS.md classifies them as the most dangerous commands in the repo. The script refuses them while the unit is active and prints why.

---

## 2. PRD fix verification (BUG-001 … BUG-005)

Every item below is a check that ran in `validate.sh` (name in `code`). "Production pump" means the real `ControlServer` + real owner-pump threads of `VoiceTypingDaemon`, with only ASR/audio/desktop/typing faked (the repo's `tests/native_editor_harness.py` boundary).

### BUG-001 (critical) — seeded native Start failed closed for seeds over the 223-token budget — **FIXED, VERIFIED ON THE REAL STACK**

| Check | Evidence |
|---|---|
| `tok:prd-repro-short-seed-applies` | the PRD's control seed: `applied, 12 tokens` |
| `tok:prd-repro-400-words-applies` | the PRD's failing seed (`word0 … word399`): `applied, 223 tokens; decode-side form 223 <= 223; newest suffix` |
| `tok:fit-python-source-60-lines` / `tok:fit-prose-3000-words` / `tok:fit-cjk-4kib-class` / `tok:fit-emoji-zwj-4byte-boundary` / `tok:fit-mixed-code-and-prose` | every seed class the adapters can send (code, prose, 4 KiB of CJK, ZWJ emoji / 4-byte codepoints at the cut) fits to ≤ 223 tokens with no replacement character, always the newest suffix |
| `tok:no-sentence-boundary-cut` | 209 words kept where a sentence-tail cut would keep 0 — the PRD's "WITHOUT cutting at the last sentence boundary" |
| `tok:property-1500-random-seeds` | 1,500 random mixed-script seeds: **1,500/1,500 applied**, every count on faster-whisper's real decode-side form (`" " + prompt.strip()`, `max_length//2-1`) ≤ 223 |
| `tok:degenerate-inputs-never-raise` | `None`, empty, whitespace, int, bytes, float, list, dict, lone surrogates → `clear`/`unconfirmed`, never an exception, prompt forced to `None` (fail closed) |
| `model:real-cpu-whispermodel-seeded-start` | **a real `faster_whisper.WhisperModel("tiny.en", device="cpu", compute_type="int8")`** (faster-whisper 1.2.1, CUDA disabled): attribute layout as the fix assumes (`hf_tokenizer` = raw `tokenizers.Tokenizer`, no `.tokenizer`, `max_length = 448` → budget 223); a 3,000-word prose seed applies (222 tokens); a **real decode with the installed prompt succeeds**; the real `utt_simple.wav` still transcribes ("The quick brown fox jumps over the lazy dog.") |
| `wire:seeded-start-over-budget-on-production-pump` | over the real wire: 400 prose words → `listening{context_seeded:true}` (223 tok), 60 lines of Python (223 tok), 3,960 bytes of CJK (37 tok) |
| `wire:inbound-context-size-bounds` | the daemon **rejects** (never clamps, never crashes): a 20,000-byte context → `too_large` + EOF, nothing reserved; a 60,000-byte frame → `frame too large (max 32768 bytes)`; the next session is served |
| `e2e:neovim-pty-journey`, `cli:voicectl-first-run-journey-private-socket` | real Neovim TUI + shipped Lua adapter start seeded over-budget sessions against the production daemon; `voicectl start --context-stdin` seeds via the real CLI (`context: seeded`; empty stdin → `unseeded (empty)`; binary and 1 MiB input handled without a traceback) |

The installed faster-whisper source was read to confirm the fix's premises rather than trust its comments: `WhisperModel.__init__` sets `self.hf_tokenizer = tokenizers.Tokenizer…` and `self.max_length = 448` (`transcribe.py:702–722`), and the decoder encodes `" " + initial_prompt.strip()` without special tokens and keeps the newest `max_length//2-1` ids (`transcribe.py:1143–1146`, `tokenizer.py:92–93`, `:1550`).

### BUG-002 (major) — loss/disconnect with an utterance in flight ended the session and dropped the words — **FIXED, VERIFIED ON THE PRODUCTION PUMP**

| Check | Evidence |
|---|---|
| `pump:lost-inflight-drains-to-recovery` | the PRD's reproduction (a): `lost` with words in flight → the session stays **draining** across ≥ 2 real pump ticks → `finishing` → `ended{target_lost, recoverable:true}`; **no `final` is ever offered**; `editor-recover` returns "words that were in flight"; nothing typed; the next session reaches `listening` |
| `pump:eof-inflight-ends-disconnected-recoverable` | reproduction (a), EOF variant: the editor closes the socket → `ended(disconnected, recoverable=true)`; recover returns the words |
| `pump:lease-expiry-inflight-drains-recovery-only` | the one external revocation whose fast pump termination the fix removed: lease lapse with words in flight → owner sees EOF (documented) → `ended(timeout, recoverable=true)`; recover returns the words |
| `pump:lost-inflight-watchdog-bounded` | the in-flight utterance never returns: the real 5 s watchdog aborts the recorder at **5.0 s**; with the run-loop tail supplied the session ends `target_lost, recoverable=false` — never wedges |
| `pump:lost-nothing-inflight-ends-immediately`, `pump:lost-inflight-empty-final-not-recoverable` | nothing in flight / empty drain final → `ended(target_lost, recoverable=false)`, `recover → not_found` |
| `pump:lost-during-stop-drain-keeps-recovery-only`, `pump:lost-after-unacked-offer-recoverable`, `pump:lost-after-acked-offer-not-recoverable` | loss during a graceful Stop drain, with an unsettled offer (recoverable), with an acknowledged offer (not recoverable) — first reason wins, retention matches the unsettled set |
| `pump:duplicate-lost-inert-single-end`, `pump:cancel-during-loss-drain`, `pump:lost-during-start-ends-target-lost` | 3× `lost` → exactly one `ended`; cancel before the drain final drops the words (`ended(cancelled, recoverable=false)`), cancel after it is inert; loss during startup never opens capture |
| `pump:protocol-violations-terminate-safely` | a bad ACK delivers `ended{delivery_failed}`; an unknown command or a foreign-id frame ends `delivery_failed` (cause `request`) and drops the connection — the next session is served |
| `pi:real-client-happy-stop-cancel-loss` | **the real Pi client** (`integrations/pi/native-client.ts` + `net-transport.ts`): `lost()` with words in flight → `ended(target_lost, recoverable=true)` and `voicectl recover <id>` returns them |
| `e2e:neovim-pty-journey` | reproduction (b): a **real keystroke** into a real Neovim TUI invalidates the session; the daemon ends it correctly |

### BUG-003 (minor) — shutdown advertised `recoverable:true` although recovery is wiped at exit — **FIXED**

| Check | Evidence |
|---|---|
| `wire:shutdown-end-never-promises-recovery` | the PRD's reproduction: an unacknowledged offer, then `quit` → the owner receives `ended{shutdown, recoverable:false}` (no `finishing`); quit reply `{"ok": true, "shutting_down": true}` |
| adapters (read + suites) | Pi `session.ts endMessage`: shutdown → "…the daemon is stopping. Unconfirmed words … cannot be recovered after the daemon exits." (no recover command); Neovim `actions.lua:133–136`: `SHUTDOWN_NOTICE`, "Unconfirmed text is not recoverable; it may or may not have been typed." — both truthful per PRD §4.8.1 C, and neither claims the words were unapplied. `test_native_socket` / `test_native_teardown` additions and Pi `loss-notice.test.ts` pass |

### BUG-004 (minor) — mistyped config values surfaced at runtime instead of load time — **FIXED**

| Check | Evidence |
|---|---|
| `config:every-key-rejects-wrong-types-loudly` | **all 28 keys** × 4–7 wrong-typed values each (bool given to numbers, strings given to bools, lists given to scalars, `nan`/`inf`/`-inf`, inline tables…): every one raises a `TypeError`/`ValueError` that names the key; nothing loads silently, no tracebacks |
| `config:prd-repro-values-rejected` | the six PRD values (`state_file = 123`, `realtime_processing_pause = -0.15`, `auto_stop_idle_seconds = nan`, `min_chars = -1`, `compute_type = "float8"`, `language = "zzz"`) are rejected by name at load |
| `config:shipped-and-installed-configs-load` | **regression guard for the stricter validator:** the repo `config.toml` **and the operator's installed `~/.config/voice-typing/config.toml`** (`duck_mode = "volume"`) both load; resolver order is XDG first, then repo |
| boundary values | `auto_stop_idle_seconds = 0.0` (disables), `min_chars = 0`, `realtime_processing_pause = 0.0`, `state_file = ""` load by design; `language = "auto"` is rejected with a message giving the real spelling (`""`) |

### BUG-005 (minor) — `start-context` native-busy reply lacked the `busy:true` flag — **FIXED**

| Check | Evidence |
|---|---|
| `wire:start-context-busy-envelope-matches-siblings` | while an editor session owns the mic, `{"cmd":"start-context","context":…}` → `{"ok":false,"busy":true,"context_seeded":false,"error":"busy: a native editor session owns the mic"}`; the 8 sibling arm commands (`start`, `start-block`, `start-stream`, `toggle`, `toggle-block`, `toggle-stream`, `toggle-lite`, `cancel`) return the same error text and `busy:true`; after the native session ends `start-context` succeeds (`ok:true`, seeded) |

Note for the PRD owner (read-only here): the PRD's BUG-005 reproduction sends `{"cmd":"start","context":"some seed text"}`. On the generic control socket a plain `start` has always **ignored** an unknown `context` field (unchanged by the fix — `git show 4f3eca2` touches only `_context_reply` and the `native_busy` flag); the seeded wire command is `start-context`, as the README states. The underlying defect (the missing `busy` flag on `start-context`) was real and is fixed.

---

## 3. End-to-end coverage — real user workflows

The workflows are the ones the README documents ("Install", "First run", "Dictation commands", "Editor dictation"), minus anything that needs a real microphone, real speech, or the operator's desktop.

| # | Journey (as a user performs it) | How it was exercised | Result |
|---|---|---|---|
| 1 | **System-wide dictation via the CLI** — `voicectl status` → `start-block` → `status` → speak → `stop` → `session` | the **real `.venv/bin/voicectl`** over the production `ControlServer` on a private socket; the final injected through the production `on_final` reader seam; the typed text captured by a recording backend | PASS — `listening: on/off` tracks each command; `hello world` typed once; `voicectl session` prints it |
| 2 | **Seeded start from a file** — `voicectl start --context-stdin <file>` | real CLI, empty / text / binary / 1 MiB inputs | PASS — `context: seeded` / `unseeded (empty)`; no traceback |
| 3 | **Cancel keeps listening** — `voicectl cancel` | real CLI | PASS — fragment dropped, `listening: on`, then `stop` |
| 4 | **Recovery** — `voicectl recover <id>` after an editor session could not confirm a splice | real CLI and the `editor-recover` wire command for unknown, cancelled, timed-out, lost, disconnected and lease-expired sessions | PASS — returns the retained words exactly when `recoverable:true`; `nothing to recover` (exit 1) otherwise |
| 5 | **Neovim editor dictation** — `require("voice_typing").setup()`, `:VoiceTyping`/`start()`, dictate, `stop()`; cancel; lose the target by typing | **real NVIM 0.12.6 TUI on a PTY, the shipped Lua adapter, the production daemon, the real tokenizer; the invalidating edit is a real keystroke** | PASS (`e2e:neovim-pty-journey`) |
| 6 | **Pi editor dictation** — the extension's native client: start → listening → a final is spliced and ACKed → stop; `cancel`; loss with words in flight | **the real `native-client.ts` + `net-transport.ts`** against the production daemon (a node driver written for this validation) | PASS — `listening → offer(seq 1) → ack → finishing → ended(stopped)`; `ended(cancelled)`; `ended(target_lost, recoverable=true)` + recover |
| 7 | **Pi / Pi-Bolt TUI qualification** (ACCEPTANCE.md T10c) — the shipped `index.ts` loaded into the real `pi` and `pi-bolt` binaries, Start/final/Stop/Cancel/loss through the real TUI, verified-splice ACK as proof | `tests/pi_t10c_pty.py` (both binaries), `node --test test/t10c.test.ts`, `tests/pi_wrapper_smoke.py` (both binaries) | PASS — 5/5 |
| 8 | **Daemon lifecycle from the user's seat** — `voicectl status`, `voicectl --help`, `systemctl --user` unit state, the installed unit file | read-only against the operator's **live** daemon; unit template vs installed file | PASS — status/help as documented; **no drift** between `systemd/voice-typing.service` (with `__REPO__` substituted) and the installed unit |
| 9 | **Offline recognition pipeline** (PRD §6 T1) — the real `small.en` model on the GPU, WAV fixtures at real-time pacing, partials < 1.5 s, both halves of the paused utterance | `tests/test_feed_audio.py` | PASS — 9 passed |
| 10 | **Editor text that is too long to seed** — a 20 KB / 60 KB context | raw wire frames | PASS — refused cleanly (`too_large` / `frame too large`), server keeps serving |

---

## 4. Issues

### Major

#### VAL-001 — The project's own test gate is red at HEAD: BUG-002's behaviour change left `tests/test_native_stop_drain.py` failing, and the fix was verified on a 4-file subset

- **Severity:** Major
- **Location:** `tests/test_native_stop_drain.py:346–372` (`test_invalidate_while_finishing_no_apply_no_ack`, the invalidate branch — `_emit_final(env, UID, DRAIN_TEXT)` at line 356 has no run-loop tail); interplay with `voice_typing/daemon.py:4243–4253` (`native_lost`, the new "DRAINING + `_drain` → reuse the drain, no end here" branch) and `voice_typing/daemon.py:597–613` (the owner pump now terminates only on a `queue_fault` revocation).
- **Introduced by:** `d49b289` "BUG-002: terminate only on queue faults; loss retains recovery" (2026-11-28 23:31).
- **Description:** The test drives the **real Pi client** through a scripted peer: Stop → `finishing` → the drain final lands and is offered → the client sends `lost` → it expects one terminal frame within 6 s. At HEAD that frame never comes: after BUG-002 a loss that arrives while a graceful drain is active no longer ends the session in the pump; it waits for the drain tail (`_text_returned`), which in production the run loop always supplies the moment `text()` returns. The test models a daemon **without** that tail in this branch (its own `stop` scenario, 30 lines above, does call `_text_returned(env.d)`), so the client's 6 s `waitFor` times out. README: "pytest is the gate"; PRD §6: "ALL must pass before declaring success". A red gate blocks release and would mask any later regression in this exact area.
- **The product behaviour is correct.** Evidence, all in throwaway `/tmp` exports of the git tree (the repo was not modified):
  - at the PRD base `3b6ca98`: `3 passed in 1.11s`
  - at HEAD `5ab9ac3`: `1 failed, 2 passed` — `test_invalidate_while_finishing_no_apply_no_ack[lost-target_lost-lost-True]`
  - at HEAD with a **one-line test-side change** (add `_text_returned(env.d)` right after `_emit_final(env, UID, DRAIN_TEXT)` in the invalidate branch, mirroring the `stop` branch): `3 passed` — and the test's own assertions (`offers == [the drain final]`, `ackResults == [False]`, `appliedWrites == 0`, one `ended{target_lost, recoverable:true}`) all hold.
  - independently on the production pump: `pump:lost-during-stop-drain-keeps-recovery-only` and `pump:lost-after-unacked-offer-recoverable` pass, i.e. a loss during a Stop drain retains the final for recovery and ends once.
- **Why it was missed:** the implementation task's recorded verification (`plan/…/P1M1T2S2/PRP.md:212, 363, 374`) ran only `tests/test_native_socket.py tests/test_native_lifecycle.py tests/test_native_teardown.py tests/test_editor_offer_queue.py`. `tests/test_native_stop_drain.py` is not mentioned anywhere in the fix plan, and `TEST_RESULTS.md` in that plan directory is a copy of the PRD, not a test transcript.
- **Steps to reproduce:**
  1. `timeout 300 .venv/bin/python -m pytest tests/test_native_stop_drain.py -q --tb=short` → `1 failed, 2 passed`; `node driver exited early (rc=1) … Error: waitFor timeout (6000ms) at … pi_stop_driver.mjs:88`.
  2. Base comparison: `mkdir /tmp/vt-base && git archive 3b6ca98 voice_typing tests integrations pyproject.toml | tar -x -C /tmp/vt-base && ln -s "$PWD/integrations/pi/node_modules" /tmp/vt-base/integrations/pi/node_modules && (cd /tmp/vt-base && timeout 300 "$OLDPWD/.venv/bin/python" -m pytest tests/test_native_stop_drain.py -q)` → `3 passed`.
  3. Or simply `./validate.sh` → `FAILED: pytest:test_native_stop_drain`.
- **Recommendation:** either (a) update the test to model production — add `_text_returned(env.d)` after `_emit_final(...)` in the invalidate branch (verified: 3/3) — or (b) make `native_lost` end at once when it arrives in `DRAINING + _drain` **after the drain final has already landed** (the PRD's "drains at most the already-in-flight utterance" permits both; (a) is the smaller change and mirrors the run loop). Either way, make the implementer PRP template's verification step run the whole gate (one file per invocation under `timeout`, as `validate.sh` phase 4 does, or at least every `tests/test_native_*.py` + `tests/test_editor_*.py`), so a fix cannot be declared green on a subset again.

### Minor

#### VAL-002 — Unused import `START_CAP_S` in `voice_typing/editor_session.py`

- **Severity:** Minor
- **Location:** `voice_typing/editor_session.py:47`
- **Description:** `ruff check --select F,E9 voice_typing` reports `F401 … 'voice_typing.editor_protocol.START_CAP_S' imported but unused`. It is the only pyflakes finding in the package and **pre-dates this fix set** (present at the PRD base `3b6ca98`; introduced by `5cb0ca6`), so it is not a regression — but the project has no lint gate ("pytest is the gate"), so nothing in the pipeline can catch this class. Zero functional impact.
- **Steps to reproduce:** `ruff check --select F,E9 voice_typing` → `Found 1 error`.
- **Recommendation:** remove the name from the import (the docstring keeps its mention). Optionally add `ruff check --select F,E9 voice_typing` as a cheap gate; the remaining 22 default-ruleset findings are style only (10× E402 import-purity by design, 8× E702, 4× E701).

---

## 5. Observations (verified, not defects)

1. **Request-class protocol violations end with a bare EOF.** An owner frame with an unknown command or a foreign session id ends the session with the PRD's `delivery_failed` (cause `request`), but — unlike a bad ACK, which delivers `ended{delivery_failed}` first — the owner gets no terminal frame, so an adapter would render its generic "eof" loss notice instead of the authoritative reason. This is documented design (`daemon.py` ControlServer docstring: "bad frame/bad request … are LOSS … An EOF owner cannot receive `ended`") and unreachable with the shipped adapters, which only ever send their own id and the four documented commands.
2. **The fitted seed may begin with a space, and the reported token count can be one off.** A token such as `Ġword` decodes with its leading space, so ~55 % of random fits start with `" "`; the fix then proves the bound on a double-space form, which tokenizes to the same count or one more (827/1,500 in the sweep). Harmless: faster-whisper strips the prompt before encoding, and the true decode-side count was ≤ 223 in 1,500/1,500 random and 9/9 targeted seeds. Two targeted fits left exactly one token of budget unused (conservative side).
3. **`cancel`'s native-busy reply says `listening:true`** (the daemon's true flag: it is listening, for the editor) while the eight arm commands say `listening:false`. Pre-existing (`cancel()` untouched since `5cb0ca6`'s era); the PRD's BUG-005 text described all nine as `listening:false`. Truthful, not a defect.
4. **A plain `start` ignores an unknown `context` field** on the generic control socket (lenient generic protocol); the seeded wire command is `start-context`. See the note under BUG-005.
5. **The operator's running daemon predates every fix.** `systemctl --user show voice-typing`: `ActiveEnterTimestamp=Sat 2026-11-28 21:43:36 EST`; the fix commits are 23:17–00:29. Until `systemctl --user restart voice-typing`, the live daemon still runs the pre-fix code (e.g. seeded editor starts over the budget still fail there). Not a code defect — flagged so the fixes actually reach the user. The installed unit file matches the shipped template exactly (no drift).
6. **Documentation counts are stale by one:** README and AGENTS.md cite "291 passed" for `tests/test_daemon.py`; it is 292 after `4f3eca2`. The plan's `P1.M3.T3.S1` (documentation sync) is still *Planned*.
7. **Plan tracker lag:** `tasks.json` lists `P1.M1.T4.S2` ("Give Pi reason-specific terminal warnings") as *Ready*, yet its commit `020366c` exists and the behaviour is present (`session.ts endMessage`). `P1.M3.T1.S3` (real Pi client against the daemon) is *Ready*/in progress and `P1.M3.T2.S1` (CI workflow) *Planned* — the PRD's recommendation to add a hermetic CI leg for real clients is therefore not yet done. The validator's `pi_driver.ts` + harness pattern (inside `validate.sh`) is one working, ~90-line way to do it.
8. **`shellcheck -S warning`:** one finding, `SC2164` in `integrations/neovim/tests/run.sh:14` (`cd "$(dirname "$0")/.."` without `|| exit`). Test script only.
9. **Checkout hygiene:** nothing under `/tmp` was left behind by the validator (scratch is removed by an `EXIT` trap; peak 432 KB); no stray `nvim`/`node`/`pi` processes survived the journeys; the repo working tree contains only this report's three files plus the implementer's untracked plan directory.

---

## 6. Results at a glance (definitive run)

```
validate.sh — voice-typing @ 5ab9ac3 — options: LIVE=1 CUDA=1 EDITOR_TUI=1 E2E=0
checks: 94 PASS, 2 FAIL, 3 SKIP, 19 info
  FAILED: lint:ruff-F,E9 — ruff found pyflakes/syntax errors (VAL-002)
  FAILED: pytest:test_native_stop_drain — rc=1 1 failed, 2 passed (VAL-001)
validate.sh: VERDICT = ISSUES FOUND (2 failed check(s))
```

Skips are all deliberate: no Python type checker / style checker is configured in the repo, and the systemd + virtual-mic E2E leg is opt-in because it must stop the operator's daemon and rebind the default audio source.

---

## 7. Recommendations

1. **VAL-001:** repair the stale test (or end immediately on a post-final loss during an active drain) and re-run the **whole** gate; add the full per-file gate to the implementer template so "all green" cannot mean a subset again.
2. **VAL-002:** drop the unused import; consider `ruff check --select F,E9 voice_typing` as a 1-second gate.
3. Restart the user service so the validated code is the code that runs: `systemctl --user restart voice-typing`.
4. Land `P1.M3.T1.S2/S3` and `P1.M3.T2.S1` as planned; the Neovim PTY journey is already in the suite (`VT_NVIM_PTY=1`), and the Pi-client-vs-production-daemon journey in this validation can be lifted almost verbatim.
5. Update the two "291 passed" references to the current count when `P1.M3.T3.S1` syncs the docs.

## 8. Reproduce

```sh
timeout 2400 ./validate.sh                                   # hermetic default (≈6 min on this machine)
VT_VALIDATE_LIVE=1 VT_VALIDATE_CUDA=1 VT_VALIDATE_EDITOR_TUI=1 \
  timeout 4500 ./validate.sh                                 # definitive run used here (≈9 min)
timeout 300 .venv/bin/python -m pytest tests/test_native_stop_drain.py -q --tb=short   # VAL-001
ruff check --select F,E9 voice_typing                                                      # VAL-002
```

`validate.sh` exits non-zero when any gating check fails and prints one line per check; `VT_VALIDATE_E2E=1` additionally runs the two heavy systemd/virtual-mic suites, which it refuses while the `voice-typing` unit is active.

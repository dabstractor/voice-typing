---
name: "P1.M3.T4.S1 — Sync README.md and document output.stream_chunks (BUG-010)"
description: "Mode B docs-only PRP: reconcile the root README.md overview with the landed bugfix changeset (commits 50be1dd..6bde743), add the missing output.stream_chunks row, remove stale/unreachable claims, fix the broken anchor. README.md is the ONLY file edited."
---

## Goal

**Feature Goal**: Make the root `README.md` a truthful, self-consistent overview of the code that actually shipped in this bugfix changeset (`git log 50be1dd..HEAD`): all 28 config keys documented (BUG-010 closed by adding `output.stream_chunks`), the editor/adapter/action overview matching the shipped Pi and Neovim surfaces (incl. typed `/voice-stop` from an empty prompt and conditional loss notices), streaming punctuation stated correctly, session-recovery bounds matching the code, config validation (bool + range) described, and adapter Stop (drain + apply the in-flight final) explicitly distinguished from the generic immediate Stop default. No unsupported promise remains and no internal anchor is broken.

**Deliverable**: ONE modified file — `README.md` at the repo root (Mode B). Nothing else: no source, no `config.toml`, no `integrations/*/README.md`, no PRD/companion docs, no `tasks.json`. Research notes may go under `plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T4S1/research/` only.

**Success Definition**: All of the following hold at the end, verified by the scripts in "Validation Loop":
- The Configuration table has a `output.stream_chunks` row whose default and allowed values equal `voice_typing/config.py:169,217` and whose behavior text equals `config.toml:54`; every other table default matches the code (case-normalized diff = 0 diffs).
- Anchor checker reports 0 broken `](#…)` links (today: 1, at the Logs section, line ~537).
- Forbidden-phrase grep returns nothing: `bulk-text (active)`, `bulk-text-delivery-opt-in-experimental`, `nothing was typed`, `safe on the daemon`, `Until S4`, `the modules stand alone`, `finals during a stop-drain are dropped`.
- Every claim in "Editor dictation" is backed by a file:line cited in this PRP (or by `integrations/pi/README.md` / `integrations/neovim/README.md`), and the section states: native-session Stop drains + applies the in-flight final regardless of `asr.graceful_stop`; Cancel and target loss apply nothing; recovery hints are conditional.
- `git status --porcelain` shows only `README.md` modified (plus pre-existing plan files).

## User Persona (if applicable)

**Target User**: (1) A dictation user reading the root README to install, configure and run voice-typing; (2) a Pi or Neovim user deciding whether/how to enable the native editor adapter.

**Use Case**: Someone reads the README top-to-bottom after this changeset and finds every config knob (incl. the word-vs-letter streaming granularity), the real adapter surfaces, and the real Stop semantics — without being told anything the code does not do.

**User Journey**: Install → First run → Dictation commands → Editor dictation (choose adapter) → Streaming dictation (punctuation/Stop) → Session recovery → Configuration table → validation paragraph → Troubleshooting/Logs.

**Pain Points Addressed**: BUG-010 (undocumented `output.stream_chunks`); a README that still describes an unreachable bulk-mode status line and carries a dead anchor; an editor overview that predates the Neovim `:VoiceTyping` surface and the Pi typed-command route; no statement that adapter Stop always finishes the utterance while `voicectl stop` is immediate by default.

## Why

- The README is the only user-facing overview; it is the place the PRD's own audit (h3.9) found the gap. Twelve bugfix commits landed since it was last reconciled; several of its sections were edited piecemeal by earlier items (e.g. the BUG-001 parenthetical in Session recovery), so it now mixes accurate and stale text.
- Documentation drift here is a correctness issue, not polish: a reader who sets `stream_chunks = "word"` cannot discover the key; a reader who expects `delivery: bulk-text (active)` in `voicectl status` can never see it (config rejects the value); a reader who believes `/voice-stop` is ordinary input (pre-T3.S3) is told the wrong thing.
- Integration with existing work: this item consumes the landed outputs of P1.M1.T1.S1, P1.M2.T1.S1–S3, P1.M2.T2.S1–S2, P1.M3.T1.S1–S2, P1.M3.T2.S1–S2, P1.M3.T3.S1–S4 (all Complete). It produces nothing later items depend on except an accurate README.

## What

Navigate `README.md` by **heading name**, never by line number (lines shift as you edit). Headings, in order: Install · First run · Dictation commands and optional shortcuts · Editor dictation (integrations/pi, integrations/neovim) · Upgrading from Rev 1 · Streaming dictation · Backspace-cancel (erase the in-flight fragment) · Media ducking while listening · Bulk text delivery (retired lab archive) · Session recovery (voicectl session) · Feedback surfaces · Configuration · Voice-activity constants are NOT config keys · CPU-only mode · Troubleshooting (cuDNN load error · Wrong microphone · wtype vs ydotool · Bulk delivery (retired)) · Logs, status, stopping · Model lifecycle & VRAM · Running the tests.

### Requirements (R1–R9)

**R1 — Config table: add `output.stream_chunks` (BUG-010).** Insert a row directly after the `output.streaming` row (same `[output]` block), in the table's exact 3-column format (`| \`section.key\` | \`default\` | effect |`):

```
| `output.stream_chunks` | `"char"` | Live-stream flush granularity, ONLY while `output.streaming = true`: `"char"` types each stabilized partial's delta letter-by-letter; `"word"` holds the delta until the next non-word character and then types the whole word-chunk at once (steadier reading, slightly later text). Any other value is rejected at config load with `ValueError` (`[output] stream_chunks must be "char" or "word"`). Ignored when `streaming = false`. |
```

Ground truth: `voice_typing/config.py:169` (`stream_chunks: str = "char"`), `:210-219` (TypeError for non-str, ValueError for non-`char`/`word`), `voice_typing/streaming.py:227,249` (`_chunk_words = stream_chunks == "word"`), `voice_typing/daemon.py:1469` (wiring), `config.toml:54` (comment: "word" = hold each partial's delta until the next non-word char, then type the whole word-chunk). Do not invent more behavior than that.

**R2 — Config table integrity (28 keys).** `config.py` and `config.toml` carry 28 keys in lockstep. The README table has 25 rows; two keys are deliberately documented in prose instead: `feedback.state_file` ("Feedback surfaces", override path) and `asr.post_speech_silence_duration` (the paragraph right after the table: "still exists … but the daemon does not consume it"). Keep that split; do not move them into the table. After R1 the only undocumented key is gone. Re-run the diff script (Validation L1) and fix any default that differs from code (today none: all 25 defaults match; the `filter.blocklist` row says `list`, which is acceptable shorthand — optionally write the four default phrases).

**R3 — Config validation paragraph** (the paragraph beginning "The config loader (`config.py`) rejects unknown keys…" under "Voice-activity constants are NOT config keys"). It currently says a wrong-typed value is rejected and gives `auto_stop_idle_seconds = "thirty"` / `device = 123`. Extend it, in the same voice, with the two validations that landed in P1.M2.T2.S1/S2 (BUG-007): (a) every boolean key requires a real `true`/`false` — a quoted `"false"` is rejected with `TypeError` (e.g. `[asr] graceful_stop expects bool, got str`), naming `asr.graceful_stop`, `output.append_space`, `feedback.hypr_notify`, `feedback.notify_on_final` as the four that used to load silently; (b) numeric ranges: `asr.post_speech_silence_duration` / `asr.lite_post_speech_silence_duration` must be finite and ≥ 0; `audio.duck_volume_pct` must be an integer percentage 0..100 (`config.py:118-124`, `:317-323`). Do NOT claim `feedback.notify_ms` is range-checked (it is not).

**R4 — Streaming dictation: punctuation (BUG-003 fix, P1.M1.T1.S1).** The bullet "Continuations read coherently" ends "…so a mid-paragraph fragment doesn't start capitalized or gain a spurious trailing period." That is still true, but incomplete since the fix. Append one sentence: "The guards key on the committed text alone at commit time, so an utterance that ends a sentence keeps its terminal `.`/`!`/`?` and the next sentence starts capitalized; only a fragment that continues the current sentence is lower-cased and stripped of a spurious period." Ground truth: `voice_typing/textproc.py:82-94` (two call-time contracts; commit uses PRIOR `committed` alone as context). Do not add test-evidence claims (no "verified on GPU" wording).

**R5 — Stop semantics: adapter drain vs generic immediate Stop.** Two edits:
1. In the "A pause never ends the session" bullet, after "Opt into the old drain (`asr.graceful_stop = true`)…", add: "This key governs only the system-wide `voicectl stop`/`toggle` route; in a native editor session (below) Stop always finishes the in-flight utterance regardless of `asr.graceful_stop`." Ground truth: `voice_typing/daemon.py:2508-2517` and `:3993` ("Drains REGARDLESS of cfg.asr.graceful_stop").
2. In "Editor dictation", state the adapter contract once, for both adapters: **Stop** drains: the daemon emits `finishing`, offers the in-flight final, the adapter splices + ACKs it (one native undoable edit) and the session ends normally; **Cancel** and **target loss** apply nothing — the words stay recoverable with `voicectl recover <id>`; recovery hints are conditional ("if the daemon still holds unconfirmed words…"), never "nothing was typed"/"safe on the daemon" (PRD h3.8, landed in `integrations/pi/session.ts:156-165`). Ground truth: `integrations/pi/native-client.ts` (P1.M3.T1.S1, commit e93b323), `integrations/neovim/lua/voice_typing/client.lua` (P1.M3.T1.S2, d2751e8).

**R6 — Editor dictation: Pi bullet.** Replace the current one-sentence Pi bullet with an accurate overview (≤ 8 lines), all backed by code:
- Install/load: the extension under `integrations/pi/` is opt-in and loaded by Pi from that directory (see `integrations/pi/README.md` "Install"); `install.sh` does NOT install it (verified: `grep -n -i "integration\|neovim\|extension" install.sh` → no matches). Do not describe a different install route than that README.
- Surface: `voice-start` / `voice-stop` / `voice-cancel` commands (`integrations/pi/index.ts:30` `BUILTIN_COMMANDS`, registered at `:234`/`:315`), `[start]`/`[stop]`/`[cancel]` border controls, and opt-in shortcuts via the mappings API (`integrations/pi/src/ui/mappings.ts`; registered Stop/Cancel shortcuts dispatch without revoking the pinned target — P1.M3.T3.S2, 32a934b).
- Typed commands (P1.M3.T3.S3, 3367c60, `integrations/pi/src/ui/command_stage.ts`): typing `/voice-stop` or `/voice-cancel` + Enter **in a genuinely empty prompt** is staged (shown in the border) for up to 2 s per keystroke and dispatched without touching the draft; a mistype or a timeout mid-token makes the keys ordinary input and ends the session exactly like any other keystroke; with a non-empty draft typed `/` is ordinary input — use `[stop]`/`[cancel]` or a registered shortcut. `/voice-start` is never typed-staged.
- Loss notices (P1.M3.T3.S4, 6bde743, `integrations/pi/session.ts:156-165`): conditional on what the session actually inserted; keyed to the session id.
- Telemetry: the old per-keystroke smoke socket traffic is gone (P1.M3.T3.S1, b8f8813) — one clause at most, or omit.
Keep the existing pointer "See `integrations/pi/README.md`." Keep "verified on upstream Pi and Pi-Bolt" only because `integrations/pi/README.md:13` states the 2026-11-28 isolated-PTY smoke; do not widen it.

**R7 — Editor dictation: Neovim bullet.** Replace the current bullet with (≤ 7 lines): `require("voice_typing").setup(opts)` (`integrations/neovim/lua/voice_typing/init.lua:112`) registers the `:VoiceTyping` user command (`:23`, created `:160`), the four opt-in `<Plug>` hooks `VoiceTypingStart`/`VoiceTypingStop`/`VoiceTypingCancel`/`VoiceTypingToggle` (Toggle defined in both `n` and `i`; `toggle.lua:87-120`) — **no keymaps are created by default; map `<Plug>` yourself** — the Lua actions `start()` / `stop()` / `cancel()` (`init.lua:221-229`), and a statusline feed; options `command`, `plugs`, `statusline` default `true`. Install = add `integrations/neovim` to your runtimepath (any plugin manager); `install.sh` does not install it. Keep "with splice/undo verified" only in the form the Neovim README supports (`vim.uv` libuv Unix pipe, `integrations/neovim/README.md:18`; S3 splice + undo, `:112`); keep the pointer to that README.

**R8 — Session recovery section.** Verify, then minimally tidy. Facts to match: store cap `_MAX_SESSION_BYTES = 1 << 20` per session, ≤ 2 sessions (`voice_typing/session_recovery.py:63`); replies written under `MAX_RECOVERY_REPLY_BYTES = 7 << 20` (`voice_typing/daemon.py:393`) — the same bound as `recover`; the CLI refuses an incomplete/over-cap reply whole (fixed stderr words, exit 1, empty stdout, clipboard untouched; `voice_typing/ctl.py:508`); `--copy` stages via `/usr/bin/wl-copy` fork mode (`ctl.py:158,552`) and prints `copied N chars`; exit `0`/`1`/`64` as already documented. Replace the jargon clause "the reply is read at the daemon's session reply class — the same 7 MiB bound as `recover`" with "the reply travels over the same bounded 7 MiB write as `voicectl recover`". Change nothing else in this section unless a claim fails verification.

**R9 — Remove unreachable/stale claims and fix links.**
1. "Logs, status, stopping": delete the sentence "In bulk mode (`output.delivery = "bulk-text"`) the same line reads `delivery: bulk-text (active)` — or `(unsupported)`/`(fault)` — and `delivery reason:` / `delivery op:` lines appear when non-empty (see [Bulk text delivery](#bulk-text-delivery-opt-in-experimental))." — the value is rejected at config load, so it can never print (`config.py:193`; `ctl.py:62-63` names only the migration error). Replace with: "`delivery:` always reads `stream-edit` — the Rev-4 `bulk-text` value is rejected at config load (see [Bulk text delivery](#bulk-text-delivery-retired-lab-archive)); `delivery_state`/`delivery_reason`/`last_confirmed_op` in `state.json` are inert retired-lab bookkeeping." This also removes the repo's only broken anchor.
2. Troubleshooting → "Bulk delivery (retired)": "dictation never writes the clipboard" → "dictation never writes the clipboard on its own; only `voicectl session --copy` stages text (via `wl-copy`) when you ask it to."
3. "Dictation commands": keep `voicectl recover` wording ("unconfirmed text … never typed" is accurate: an unverified splice is refused). Keep the eight-command count (toggle, start, stop, status, cancel, quit, session, recover; `start-context` is an alias — `ctl.py:126,346`).
4. Optional polish: make "See Model lifecycle." in the `asr.auto_unload_idle_seconds` row a link to `#model-lifecycle--vram`.

### Success Criteria

- [ ] `output.stream_chunks` row present; config-diff script: 0 keys undocumented (except the 2 prose keys), 0 default mismatches.
- [ ] Validation paragraph names bool + the two range checks; does not over-claim (`notify_ms`).
- [ ] Streaming bullet states sentence-final punctuation is kept (R4).
- [ ] Stop semantics stated in both places (R5), adapters' Stop/Cancel/Lost contract in Editor dictation.
- [ ] Pi bullet mentions commands, border controls, shortcuts, typed-command rule (empty prompt, 2 s, mistype = ordinary input), conditional loss notices, and the install pointer; Neovim bullet mentions `setup()`, `:VoiceTyping`, `<Plug>` names, Lua actions, no default keymaps, runtimepath install.
- [ ] Bulk-mode status sentence and dead anchor gone; clipboard sentence corrected.
- [ ] Anchor script: 0 broken. Forbidden-phrase grep: 0 hits. Only `README.md` modified.

## All Needed Context

### Context Completeness Check

Passes the "No Prior Knowledge" test: every required statement is tied to a file:line below, the exact row text and replacement sentences are given, and validation is three copy-pasteable scripts. No adapter or daemon internals need to be re-derived.

### Documentation & References

```yaml
- file: README.md
  why: the only file to edit; navigate by heading (list in "What")
  gotcha: line numbers in this PRP are approximate (pre-edit); one dead anchor today at the Logs section

- file: voice_typing/config.py
  why: 28 keys + defaults (:60-330); stream_chunks :169, validation :210-219; bool guards :136-145,:199-207,:274; ranges :118-124 (silence durations), :317-323 (duck_volume_pct 0..100)
  pattern: error texts to quote verbatim: "[output] stream_chunks must be \"char\" or \"word\"", "[asr] graceful_stop expects bool, got …"
  gotcha: feedback.notify_ms is NOT range-checked — do not claim it is

- file: config.toml
  why: :54 stream_chunks comment (source of the row's behavior text); all 28 keys mirror config.py
- file: voice_typing/streaming.py
  why: :227,:249 `_chunk_words` — "word" is only a hold-and-flush of partial deltas
- file: voice_typing/textproc.py
  why: :82-94 apply_streaming_guards contract (commit uses prior committed alone) — basis of R4
- file: voice_typing/daemon.py
  why: :393 MAX_RECOVERY_REPLY_BYTES = 7<<20; :2508-2517,:3993 native Stop drains regardless of graceful_stop; :1469 stream_chunks wiring
- file: voice_typing/session_recovery.py
  why: :63 1 MiB per-session cap (legacy), :254 1 MiB native cap
- file: voice_typing/ctl.py
  why: :126 toggle-lite alias; :346 start-context; :158,:552 wl-copy fork mode; :508 incomplete session reply refused whole
- file: integrations/pi/index.ts
  why: :30 BUILTIN_COMMANDS; :234,:315 registerCommand — exact command names for R6
- file: integrations/pi/src/ui/command_stage.ts   # P1.M3.T3.S3 (3367c60)
  why: typed `/voice-stop`/`/voice-cancel` staging rules (empty prompt, 2 s idle timer, ≤33 chars, mistype → pass-through)
- file: integrations/pi/src/ui/mappings.ts
  why: opt-in shortcuts; registered stop/cancel shortcuts are dispatch-confirmed (P1.M3.T3.S2)
- file: integrations/pi/session.ts
  why: :156-165 the landed conditional loss notices (quote shapes, not ids)
- file: integrations/pi/README.md
  why: install route (:13 verification date), limits; the root README must not contradict it
- file: integrations/neovim/lua/voice_typing/init.lua
  why: :23 COMMAND, :104-111 setup opts, :112 setup(), :160 user command, :221-229 start/stop/cancel — basis of R7
- file: integrations/neovim/lua/voice_typing/toggle.lua
  why: :87-120 <Plug> names and modes; no default keymaps
- file: integrations/neovim/README.md
  why: :18 libuv pipe, :112 splice+undo — the only "verified" claims allowed in R7
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T3S3/PRP.md
  why: contract for the typed-command route (landed) — "User Journey" lines ~44-56, eligible tokens ~80-86
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T3S4/PRP.md
  why: contract for loss-notice wording (landed) — message shapes ~70-88
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/core.md
  why: cross-cutting summary the research note pointed at; read-only, never edit
- docfile: plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/architecture/adapters.md
  why: adapter summary; read-only
```

No external URLs are needed: this is an internal-documentation sync; every fact is in the repo.

### Current codebase tree (relevant slice)

```bash
README.md                                  # 597 lines; the ONLY file to edit
config.toml                                # 28 keys (read-only reference)
voice_typing/{config,streaming,textproc,daemon,session_recovery,ctl}.py
integrations/pi/{index.ts,package.json,README.md,src/**,test/**}
integrations/neovim/{README.md,lua/voice_typing/{init,toggle,client,actions,...}.lua,tests/run.sh}
tests/pi_wrapper_smoke.py                  # mentions "README" only in its own messages; reads no README
```

### Desired codebase tree with files to be added and responsibility of file

```bash
README.md                                  # MODIFIED: sections Configuration, Voice-activity constants…, Streaming dictation,
                                           #   Dictation commands, Editor dictation, Session recovery, Troubleshooting, Logs
plan/009_ef3b49b0fc0d/bugfix/001_67287641b0c0/P1M3T4S1/research/sync-findings.md   # NEW (optional): findings log
```

No other file is added or modified.

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL: Mode B — README.md only. Never edit the PRD, its companion docs, tasks.json, prd_snapshot.md,
#   config.toml, source, or the adapter READMEs (even where this PRP flags them as stale — report, don't fix).
# CRITICAL: No pytest test reads README.md (verified by grep over tests/ and tools/). "README pins" in this
#   repo means the static scripts in Validation L1 — run them; do not expect pytest to catch README drift.
# GOTCHA: This repo's AGENTS.md — never run the daemon in the foreground; every non-trivial command under
#   GNU `timeout` plus the bash-tool `timeout`; `/tmp` is RAM — write nothing large there (you need no /tmp).
# GOTCHA: lane worktrees — if your checkout lacks commits 3367c60 (T3.S3) or 6bde743 (T3.S4), do NOT claim
#   the typed-command route or the conditional notices; fall back to: "typed `/…` is ordinary input; use the
#   border controls or a registered shortcut" and omit the loss-notice sentence. Check first:
#   git log --oneline | grep -E 'P1.M3.T3.S[34]'
# GOTCHA: GitHub anchor slugs — lowercase, strip punctuation except hyphens, spaces → hyphens; "Model lifecycle & VRAM"
#   → #model-lifecycle--vram (double hyphen). The existing links already follow this; keep them.
# GOTCHA: The Pi `connect:<err>` failure legitimately still says "Nothing was typed." (daemon never saw the session)
#   — that is adapter UI text, not a README claim; do not "fix" it and do not quote it in README.
# GOTCHA: Keep user-facing voice; bug ids at most as a brief parenthetical (the README already has one for BUG-001).
```

## Implementation Blueprint

### Data models and structure

None (documentation only). The only "model" is the README table row format: ``| `section.key` | `default` | effect |`` with defaults rendered exactly as in `config.py` (strings quoted, numbers bare, `[]` for lists).

### Implementation Tasks (ordered by dependencies)

```yaml
Task 0: PREFLIGHT (read-only)
  - RUN: git log --oneline | grep -E 'P1.M3.T3.S[34]|P1.M3.T2.S2|P1.M3.T1.S[12]'  # all present → full wording
  - RUN: the three Validation-L1 scripts BEFORE editing; record their output in research/sync-findings.md
  - READ: README.md sections listed in "What"; config.py:60-330; config.toml; init.lua:100-230; session.ts:150-170
  - DO NOT: start the daemon, run voicectl, run CUDA pytest suites

Task 1: EDIT README.md → "Configuration" table (R1, R2)
  - ADD: the output.stream_chunks row (exact text in R1) after the output.streaming row
  - VERIFY: config-diff script → 0 default mismatches, 0 undocumented keys

Task 2: EDIT README.md → "Voice-activity constants are NOT config keys" paragraph (R3)
  - EXTEND: bool TypeError sentence naming the four keys; range sentence (silence ≥ 0 finite; duck_volume_pct int 0..100)
  - KEEP: existing unknown-key / wrong-type / allowed-set sentences intact

Task 3: EDIT README.md → "Streaming dictation" (R4, R5.1)
  - APPEND to "Continuations read coherently": the sentence in R4
  - APPEND to "A pause never ends the session": the graceful_stop-scope sentence in R5.1

Task 4: EDIT README.md → "Editor dictation (integrations/pi, integrations/neovim)" (R5.2, R6, R7)
  - ADD after the intro paragraph: the shared Stop/Cancel/Lost + conditional-recovery contract (R5.2)
  - REPLACE the Pi bullet (R6) and the Neovim bullet (R7); keep "Both adapters are opt-in…" and both README pointers
  - DEPENDENCIES: Task 0 preflight (which commits are present)

Task 5: EDIT README.md → "Session recovery (voicectl session)" (R8)
  - REPLACE the jargon clause with the bounded-write sentence; confirm every number against the cited lines

Task 6: EDIT README.md → "Logs, status, stopping" and Troubleshooting → "Bulk delivery (retired)" (R9.1, R9.2)
  - DELETE the bulk-mode status sentence; ADD the replacement; FIX the anchor; REWORD the clipboard sentence
  - OPTIONAL: link "See Model lifecycle." in the auto_unload row (R9.4)

Task 7: VALIDATE (see Validation Loop) and write research/sync-findings.md with before/after script outputs
  - STOP: if any check fails, fix README.md only — never the code — then re-run
```

### Implementation Patterns & Key Details

```markdown
<!-- Table row pattern (copy the neighbouring output.streaming row's shape) -->
| `output.stream_chunks` | `"char"` | … effect … |

<!-- Anchor pattern used everywhere in this README -->
[Bulk text delivery](#bulk-text-delivery-retired-lab-archive)      ← heading "Bulk text delivery (retired lab archive)"
[Model lifecycle & VRAM](#model-lifecycle--vram)                    ← "&" dropped, double hyphen

<!-- Stop semantics, one sentence each, no duplication -->
Generic route : "Stop is IMMEDIATE by default (`asr.graceful_stop = false`, Rev 3) … opt into the old drain (`true`)"
Native route : "In a native editor session Stop always finishes the in-flight utterance, regardless of `asr.graceful_stop`;
               Cancel and target loss apply nothing and leave the words recoverable with `voicectl recover <id>`."
```

### Integration Points

```yaml
DATABASE: none
CONFIG:
  - none changed; README documents existing config.py/config.toml (read-only)
ROUTES:
  - none
DOCS:
  - README.md (root) — the only edit surface
  - adapter READMEs are references, not targets
```

## Validation Loop

### Level 1: Syntax & Style (Immediate Feedback — run after each task)

```bash
cd /home/dustin/projects/voice-typing
# (a) anchors — expect NO "BROKEN" lines
timeout 60 .venv/bin/python - <<'EOF'
import re; r=open('README.md').read()
h=re.findall(r'^#{1,6} (.+)$', r, re.M); s={re.sub(r'[^\w\- ]','',x.strip().lower()).replace(' ','-') for x in h}
[print('BROKEN', r.count('\n',0,m.start())+1, m.group(1)) for m in re.finditer(r'\]\(#([^)]+)\)', r) if m.group(1) not in s]
EOF
# (b) config coverage + defaults — expect 28 code keys, "MISSING from README" ⊆ {asr.post_speech_silence_duration, feedback.state_file}, no DIFF lines
timeout 60 .venv/bin/python - <<'EOF'
import re, dataclasses, tomllib; from voice_typing import config as C
r=open('README.md').read(); t=r[r.index('| Section.key |'):r.index('`asr.post_speech_silence_duration` still exists')]
rd={m.group(1):m.group(2).strip() for m in re.finditer(r'^\| `([a-z_]+\.[a-z_]+)` \| ([^|]*) \|', t, re.M)}
rows={}
for s in dataclasses.fields(C.VoiceTypingConfig):
    o=s.default_factory() if s.default_factory is not dataclasses.MISSING else s.default
    if dataclasses.is_dataclass(o) and not isinstance(o,type):
        for f in dataclasses.fields(o): rows[s.name+'.'+f.name]=f.default if f.default is not dataclasses.MISSING else f.default_factory()
n=lambda x:repr(x).strip('`\'"').lower()
print(len(rows),'code keys'); print('MISSING from README:', sorted(set(rows)-set(rd)))
[print('DEFAULT-DIFF',k,repr(d),'readme=',rd[k]) for k,d in rows.items() if k in rd and rd[k]!='list' and n(rd[k])!=n(d)]
EOF
# (c) forbidden phrases — expect no output
grep -nE 'bulk-text \(active\)|opt-in-experimental|nothing was typed|safe on the daemon|Until S4|stand alone|stop-drain are dropped' README.md
# (d) table shape — expect 26 data rows with 4 pipes each
grep -cE '^\| `[a-z_]+\.[a-z_]+` \| ' README.md
```

### Level 2: Unit Tests (Component Validation)

```bash
# No pytest file reads README.md; these two are the nearest CPU-only sanity gates (they pin install.sh and the
# voicectl docstring/epilog that README mirrors). ~seconds; still two timeouts per AGENTS.md.
timeout 300 .venv/bin/python -m pytest tests/test_systemd_unit.py tests/test_voicectl.py -q --tb=short   # bash-tool timeout ≥ 360
# Expected: all pass. Do NOT run tests/test_daemon.py, test_streaming*.py or any adapter suite for a docs change.
```

### Level 3: Integration Testing (System Validation)

```bash
# Cross-checks that each README claim has a code backing (expect the cited lines):
grep -n "stream_chunks" voice_typing/config.py config.toml voice_typing/streaming.py | head -6
grep -n "REGARDLESS of cfg.asr.graceful_stop\|independent of asr.graceful_stop" voice_typing/daemon.py
grep -n "BUILTIN_COMMANDS" integrations/pi/index.ts
grep -n "VoiceTyping\(Start\|Stop\|Cancel\|Toggle\)" integrations/neovim/lua/voice_typing/toggle.lua | head -4
grep -n "already inserted\|still holds unconfirmed" integrations/pi/session.ts
git status --porcelain | grep -v '^??' | grep -v ' README.md$'     # expect empty (README.md is the only tracked change)
git diff --stat -- README.md
```

### Level 4: Creative & Domain-Specific Validation

```bash
# Render sanity: every table row has 4 pipes; no line > 400 chars in the new rows (README has long rows already — keep new ones ≤ 2 sentences per cell where possible)
awk -F'|' '/^\| `output\./{print NF-1, $2}' README.md | head -8
# Read the final "Editor dictation" section aloud against integrations/pi/README.md and integrations/neovim/README.md:
# no sentence may state something those READMEs deny or omit without a code citation.
```

## Final Validation Checklist

### Technical Validation
- [ ] L1 scripts (a)–(d) all clean; L2 pytest green; L3 cross-checks show the cited lines; `git status` clean except README.md.
- [ ] No code, config, adapter README, PRD/companion doc or tasks.json touched.

### Feature Validation
- [ ] R1–R9 each satisfied; Success Criteria boxes ticked with evidence pasted into `research/sync-findings.md`.
- [ ] Every "verified"/"proven" word in the Editor dictation section traces to a line in the adapter READMEs.

### Code Quality Validation
- [ ] Table rows follow the existing 3-column shape and default rendering; new prose matches the README's voice (second person, backticked keys).
- [ ] Anchors follow the GitHub slug rule; internal links only (no external URLs added).

### Documentation & Deployment
- [ ] No new environment variables, keys or commands documented that do not exist in code.
- [ ] Stale text found in `integrations/*/README.md` (if any) is reported in the final summary, not edited.

## Anti-Patterns to Avoid

- ❌ Editing `config.toml`, `config.py`, adapter code or adapter READMEs to "make the README true" — Mode B: README only.
- ❌ Editing the PRD, architecture/*.md, tasks.json or prd_snapshot.md (pipeline-owned, hashed).
- ❌ Claiming test evidence ("verified on GPU", "proven end-to-end") in README — describe behavior only.
- ❌ Over-claiming validation (e.g. `feedback.notify_ms` range) or the typed-command route when the checkout lacks 3367c60.
- ❌ Running the daemon, `voicectl` without `timeout`, or CUDA pytest suites for a docs change.
- ❌ Adding new sections/headings when a sentence in an existing section suffices (keeps anchors stable).

---

**Confidence Score**: 8/10 — every required statement is pinned to a file:line; residual risk is a checkout lacking T3.S3/S4 (handled by the Task 0 gate) and minor wording taste.

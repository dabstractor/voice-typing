# Research Note: lint + adapter unit suites at HEAD (P1.M1.T1.S2)

**Status:** EMPIRICALLY RE-RUN at HEAD `939f2c2` (on top of `62ac79a`) on 2026-12-16, under the contract's two-timeout rule. **All three legs are GREEN at HEAD** — the subtask's remaining work is the RECORD (append to `regression_baseline.md`), not fixes. This is the "never re-observed" gap the contract names, now observed.

## §1. Lint — CLEAN (BUG-004 resolved; nothing to fix)

- **No ruff config in the repo**: no `ruff.toml`/`.ruff.toml`; `pyproject.toml` has only `[tool.hatch.build.targets.wheel]` (:21) and `[tool.pytest.ini_options]` (:29). `README.md:874`: "there is no ruff/mypy gate — pytest is the gate". `.github/workflows/native-editor-hermetic.yml` has NO lint step (its legs: pytest, Neovim PTY journey, Pi net client). → **no repo-documented ruff/pyflakes invocation exists**, so the contract's fallback applies verbatim.
- **Result**: `timeout 180 /home/dustin/.local/bin/uvx ruff check --select F tests tools/asr-lab voice_typing` → **`All checks passed!`** (0 findings). The round-004 BUG-004 ("29 pyflakes findings in tests/ and tools/asr-lab/") is RESOLVED at HEAD. No F401/F841 edits are needed.
- Note on `62ac79a`: its stat shows only `plan/` files (validate.sh, check JSONs) — the lint fix itself lives in the earlier working-tree changes; regardless, the live observation is the proof.

## §2. Pi adapter suite — GREEN

- `cd integrations/pi && timeout 300 npm test` → **310 tests: 307 pass / 0 fail / 3 skipped / 0 cancelled, 1.98 s** (node v24.22.0; `node --test` over the 16 `.test.ts` files).
- `timeout 300 npm run typecheck` (`tsc --noEmit -p .`) → **exit 0**, no errors.
- **The 3 skips are BY DESIGN (env-gated opt-ins + one deferred vector family)**, not gaps:
  - `test/smoke.test.ts:28` — `t.skip("env-gated: set PI_WRAPPER_SMOKE=1 …")` (two-binary PTY smoke; real orchestration in `tests/pi_wrapper_smoke.py`).
  - `test/t10c.test.ts:58` — `t.skip("env-gated: set PI_T10C=1 …")` (T10c two-binary PTY; `tests/pi_t10c_pty.py`).
  - `test/protocol.test.ts:80` — `{ skip: "P1.M2.T1.S4 owns splice_padding; S2 ships the raw scalars only" }` (the 18 `pad` vector cases; a deliberate deferral note, mirrors Neovim's).
- **Noise to NOT misread as failure**: `voice-typing: session_start setup failed: TypeError: ctx.ui.setWidget is not a function` + a stack through `index.ts:382`/`makeRig` — this is `index.ts:386`'s OWN `console.error` in its `session_start` failure handler, deliberately triggered by `test/ui-tripwire.test.ts`'s negative test (`makeRig` passes a `ui` lacking `setWidget` to prove the handler logs-and-continues). `fail 0` is authoritative. Do not "fix" it.
- package.json `test` script lists exactly the **16 `.test.ts` files on disk** (verified set-equal). The 18 files under `test/` include 2 non-suite helpers: `test/journey-driver.ts` (the real-stack Pi journey driver used by CI leg 3 / `tests/test_native_editor_journeys.py`), `test/mock-editor.ts` (the splice fixture). Neither is a missing suite.
- Peer deps present: `node_modules/@earendil-works`, `@types`, `@typescript` (installed).

## §3. Neovim adapter suite — GREEN (read `run.sh` first, per contract)

`timeout 300 integrations/neovim/tests/run.sh` → **`run.sh: ALL GREEN`, exit 0** (nvim v0.12.6, LuaJIT 2.1). The script self-bounds every level (inner timeouts 20-120 s; its own comment asks the caller for ≥150 s — 300 used) and removes its socket on exit (verified absent afterwards). Per level:
- L1 loadfile syntax: every `lua/voice_typing/*.lua` loads (no SYNTAX FAIL).
- L2 `run.lua`: **ALL GREEN — 405 assertions**; vectors **83/83 OK** (18 pad cases skipped — S3 splice_padding deferral, same as Pi).
- L2b `target_guard_test.lua`: **144 assertions, 29 cases**.
- L2c `splice_test.lua`: **146 assertions** (incl. the real-runtime PTY undo proof: "PTY undo proof: probe session completed").
- L2d `ui_test.lua`: **172 pass, 0 fail**. L2e `actions_test.lua`: **135 pass**. L2f `setup_test.lua`: **100 pass**. L2g `partial_test.lua`: **32 pass**. L2h `hotkey_test.lua`: **52 pass**.
- L3 real pipe suite vs the Python fake peer: **PIPE OK (21 checks)**.

## §4. Scope cleanliness + the record

- `git status --short` after both suites: clean except `plan/` (no stray `.pipe_test.sock`, no build artifacts). `npm test`/`tsc --noEmit` write nothing.
- **The deliverable is the appended record**: `plan/010_8767744c76e2/architecture/regression_baseline.md` has a "## Results appended by implementing subtasks" section with the placeholder "_(P1.M1.T1.S1, P1.M1.T1.S2, P1.M1.T1.S3: append date, HEAD, command, counts, duration, and every fix made.)_" and research rows "Lint … not run / Pi … not run / Neovim … not run". S2 appends a dated entry with the three commands, counts, durations, HEAD, the by-design skip inventory, and "fixes: none needed". **Append only; never edit the research rows** (S1 appends its sweep to the same section — do not collide; S3 appends the CI legs).

## §5. Fix policy (if a leg had been red — for the implementer's guidance)

- Lint: only F401/F841 (unused import / assigned-but-unused local); no logic edits; verify with the exact fallback command.
- Adapter suite failure: fix at the root; a test-only fix must NOT weaken an assertion (no loosening, no new skips, no deleting a case). If a fix changes adapter BEHAVIOR, update `integrations/pi/README.md` or `integrations/neovim/README.md` in the same subtask (Mode A).
- Pi env-gated skips are NOT failures and must not be "un-skipped" (they need real Pi binaries in PTYs — CI legs / opt-in).

## §6. Commands (exact, two-timeout form)

```bash
cd /home/dustin/projects/voice-typing
timeout 180 /home/dustin/.local/bin/uvx ruff check --select F tests tools/asr-lab voice_typing      # bash 240
cd integrations/pi && timeout 300 npm test && timeout 300 npm run typecheck                         # bash >= 700
cd /home/dustin/projects/voice-typing && timeout 300 integrations/neovim/tests/run.sh               # bash >= 360
```

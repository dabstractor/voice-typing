# Research — P1.M2.T4.S1: README.md reconciliation across the delta-009 changeset

## §0 State of the tree (verified live)

- `README.md` is **737 lines** with 30 headings. It was already partially refreshed by the PRIOR
  changeset (delta 008): bulk is already labelled "retired lab archive", `session`/`recover`/
  `hotkey`/`--context-stdin`/block-vs-stream are already documented, media ducking is documented
  as landed (12/12 evidence), and the "Hermetic CI and adapter suites" section exists. **This task
  is therefore a RECONCILIATION SWEEP with targeted fixes — NOT a from-scratch rewrite.**
- `architecture/verification.md` (final bullet) is the operative Mode-B instruction: "Mode B must
  run last … Replace [bulk/how-to/troubleshooting + old shortcut claims] with explicit distinctions
  for generic stream/block, focus context-only, pinned native editors, recovery vs ordinary copy,
  and label lab material as archive … Installation guidance should distinguish daemon vs adapter
  prerequisites, optional CUDA/CPU fallback, optional systemd service, optional user-owned
  mappings and explicit clipboard dependencies for `session --copy` only."
- The parallel contract **P1.M2.T3.S4** produces the `## T10d — operator opt-in checklist and T10
  status` section in `tests/ACCEPTANCE.md` (all rows `PENDING` unless operator evidence) and updates
  row #14. T3.S3 (Neovim T10c) is "Implementing". README must CONSUME that ledger by reference and
  must NOT claim T10c-Neovim or T10d as passed.

## §1 Verified acceptance state to mirror (source: tests/ACCEPTANCE.md row #14, live)

| Gate | Status (README must say exactly this) |
|---|---|
| T10a priming/compat | PASS (automated, hermetic) 311/311 |
| T10b native v1 lifecycle | PASS (automated, hermetic) 167/167 |
| Generic migration | 125/127 (2 named `test_systemd_unit.py` reds, classified) |
| T10c Pi + stock Pi-Bolt | PASS — isolated PTYs, 8/8 per binary (S2) |
| T10c Neovim | PENDING (S3 in flight) |
| T10d operator opt-in | PENDING — checklist published (S4) |

README line 142 currently says "Verified on upstream Pi and Pi-Bolt" — acceptable ONLY if scoped to
the isolated-PTY T10c evidence, and Neovim must read as pending-not-failed. The README has NO
mention of T10 status at all today → a new short "Verification status" subsection is needed.

## §2 The specific reconciliation defects (each verified with line numbers)

| # | Defect | Evidence | Fix |
|---|---|---|---|
| D1 | **Command inventory is stale: 12 commands, but `hotkey` makes 13.** ctl.py `_COMMANDS` @107-120 = toggle, **hotkey**, start, toggle-block, toggle-stream, start-block, start-stream, stop, status, quit, cancel, session, recover = 13. | README L209-212 "twelve commands in total (...)" omits `hotkey`; yet L163 documents `voicectl hotkey`. | Say thirteen; list `hotkey` in both the commands section and the upgrade note. |
| D2 | **`toggle-lite` wording drift.** README L218-220 says the alias "is undocumented and may be removed" — correct — but L223 "mode: lite" reads as a mode; fine. The install.sh usage line @209 lists only 8 commands (`toggle\|start\|stop\|status\|cancel\|session\|recover\|quit`) and the ACCEPTANCE caveat says the 2 systemd-test reds are "stale landed test needles vs install.sh's correct 8-command usage line". | README must not claim install.sh prints all 13. | State that `install.sh` prints a short usage subset and point to this README for the full list. |
| D3 | **Systemd framed as a hard requirement.** L13 "Linux with a working systemd user session" — the task contract says "optional systemd stop"/"optional systemd service". The daemon can run via `.venv/bin/voice-typing-daemon` without the unit. | L13, L22-44. | Reword: systemd user session is required only for the *supplied installer/service*; running the daemon manually is supported. |
| D4 | **Distrowording: "On Arch it runs pacman -Q"** is fine but prerequisites should be distro-neutral first (portaudio, pipewire, uv), with Arch as one example. | L11-18, L30-33. | Add a distro-neutral prerequisite list; keep Arch as an example line. |
| D5 | **No attribution / third-party statement in README.** The two `THIRD_PARTY_NOTICES.md` files exist (pi-voice-stt MIT @ commit 1e134b9; whisper.nvim MIT @ 43b9317, MIT OR Apache-2.0) and both say "development reference only — not required at install or runtime". The task contract REQUIRES README to state this and that system-wide dictation stays separate. | `grep -i "pi-voice-stt\|whisper.nvim\|attribut" README.md` → 0 hits. | Add an "Attribution and references" subsection. |
| D6 | **Verification-status distinctions missing.** No T10 table; no "verified vs pending hardware check" statement. | §1 above. | Add "Verification status" subsection: automated/hermetic vs PTY-qualified vs PENDING operator checks, pointing at `tests/ACCEPTANCE.md` (the T10d section from S4). |
| D7 | **Test-count claims are dated and may drift.** L704 "291 passed / 0 failed as of 2026-11-28"; ACCEPTANCE says daemon baseline 271/20 FAILED-set-identical (different HEADs). | L704-706. | Do NOT assert a bare number as timeless: phrase as "expected to pass clean; compare any FAILED names to `tests/G1_BASELINE.md`'s CPU addendum" and cite the dated source rather than a count. |
| D8 | **Generic stream/block vs context-only vs native editors are documented in 3 separate places** (L84-112, L117-160, L163-200) with no single orientation paragraph. | verification.md demands "explicit distinctions". | Add a short "Four ways text reaches a field" orientation list near the top of Editor dictation, linking to the detail sections. |
| D9 | **Recovery vs ordinary copy** is documented (L380-394 vs recover in L96-99) but not contrasted in one place. | L96-99, L380. | One contrast sentence in the orientation list: `session` = last COMPLETED generic dictation (read-only print; `--copy` needs `wl-copy`); `recover` = UNCONFIRMED words of an ENDED native editor session, never re-inserted, no `--copy`. |
| D10 | **Clipboard dependency** for `session --copy` (wl-copy) is mentioned only in passing. | L383. | State explicitly in Requirements: `wl-copy` is needed ONLY for `session --copy`. |
| D11 | **`hypr-binds.conf` no longer exists** but README never references it — OK (no fix). `hyprctl` toasts are correctly marked optional (L16). | verified MISSING + 0 refs. | none (record as verified-clean). |
| D12 | **Bulk section** is already correctly "retired lab archive" with migration + archive links (L361-378). The task says "replace bulk instructions with migration and archived lab link" — ALREADY DONE. | L361-378. | Keep; only verify links resolve and no "how to enable bulk" survives. |

## §3 Distinctions the orientation must make (the contract's five)

1. **Generic stream** (`toggle`/`start`/`toggle-stream`/`start-stream`): system-wide injection, live
   typed partials, minimal-diff revision.
2. **Generic block** (`toggle-block`/`start-block`): same injection, FINAL-ONLY typing (not paste).
3. **Focus context-only** (`voicectl start|--block|--stream --context-stdin <file>`): generic
   injection but ASR seeded from a file/stdin — the route for editors WITHOUT an adapter; bounded
   4 KiB read, 223-token budget, fail-closed `load_failed`.
4. **Pinned native editors** (`integrations/pi`, `integrations/neovim`, or `voicectl hotkey` with
   `backend="auto"`): editor owns the session; verified undoable splices at the caret; seed from the
   editor's buffer API; **Stop always drains, Cancel discards, target-loss → recovery-only**.
5. **Recovery**: `voicectl recover [ID]` (native, unconfirmed, memory-only, no --copy) vs
   `voicectl session [--copy]` (generic, last COMPLETED, --copy needs wl-copy).

## §4 Static checks available (no services, no config mutation)

```bash
# 1. Every intra-README anchor resolves:
grep -o "](#[a-z0-9-]*)" README.md | sort -u | sed 's/](#//;s/)//' | while read a; do
  grep -qiE "^#+ .*" README.md && :; done   # (simplified in PRP: list anchors vs slugged headings)
# 2. Every referenced repo path exists:
grep -oE '`(tests|voice_typing|tools|integrations|systemd)/[A-Za-z0-9_./-]+`' README.md | tr -d '`' | sort -u | while read p; do [ -e "$p" ] || echo "MISSING $p"; done
# 3. Command inventory lockstep with ctl.py:
grep -c '"' voice_typing/ctl.py   # (PRP: explicit 13-name compare instead)
# 4. CLI help agrees (no daemon contact — argparse only):
timeout 15 .venv/bin/voicectl --help
# 5. No stale terms:
grep -n -iE "enable bulk|set .*delivery *= *\"bulk|toggle-lite.*works|start-lite" README.md
```
`voicectl --help` is argparse-only (no socket) — safe under `timeout 15`. Do NOT run `voicectl
status` (assumes a live operator service per AGENTS.md Rule 2).

## §5 Do-NOT list

- Do NOT edit `tests/ACCEPTANCE.md` (S4 owns it), `integrations/*/README.md` (Mode A, per-feature),
  `PRD.md`, any `voice_typing/*`, `install.sh`, or `config.toml`.
- Do NOT start/stop/restart the user's service or call any socket-touching `voicectl` command.
- Do NOT claim T10c-Neovim or T10d passed; do NOT cite Rev-4 G5/G6 lab logs as T10 evidence.
- Do NOT add external services/links beyond the two already-licensed reference repos.

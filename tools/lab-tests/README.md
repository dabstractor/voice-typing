# Rev-4 bulk-text lab reference (PRD §4.2sexies — superseded)

These suites exercised the retired `output.delivery="bulk-text"` experiment. The delivery
selector is retired at the config boundary (P1.M1.T1.S1) and the daemon-side bulk routing,
activation, and seams are detached (P1.M1.T1.S2). **The lab implementation now lives HERE**
(2026-11-28, issue NEW-009): the retired runtime modules were moved out of the shipped
package into `rev4/` (bulk_controller, bulk_delivery, clipboard_target, pi_editor, ime/)
and their G3/G4/G5 lab harnesses + unit suites moved next to them, so `voice_typing/`
ships only live code and the repo's pytest sweep no longer pays their collection time.

**These files are NOT collected by any pytest run** (`[tool.pytest.ini_options]
norecursedirs` excludes `tools/` in pyproject.toml). They are kept for the evidence trail
(controller/IM-adapter/G5 timing measurements — see tests/G5_TIMING_EVIDENCE.md and the
plan/009 architecture notes) and as the reference implementation for any future native
editor integration, which per PRD §4.5 will be a separate opt-in surface, never a
`output.delivery` backend.

Running them explicitly (from the repo root):

```
timeout 300 .venv/bin/python -m pytest tools/lab-tests/test_bulk_delivery.py …
```

Most suites pass unchanged (each file puts its own dirs on sys.path: the repo root for
the live `voice_typing` package, this directory for `rev4` + sibling helpers, and
`tests/` for the shared conftest/fixtures). The suites that pin the REMOVED daemon bulk
wiring (test_bulk_dispatch, test_bulk_context_prompt, test_bulk_stage_remediation,
test_prompt_engine_bulk_lane) are skipped wholesale with the retirement reason — kept as
reference, never rewritten against a contract that no longer exists.

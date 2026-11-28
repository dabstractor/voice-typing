"""tools/lab-tests/rev4 — the RETIRED Rev-4 bulk/IME/clipboard lab modules.

Archived here (issue NEW-009, 2026-11-28): the shipped daemon has no import of any
of these (the public bulk route is disconnected at the config boundary —
`output.delivery = "bulk-text"` is a migration error), so they no longer ship with
the `voice_typing` package. PRD keeps Rev 4 as lab/reference material; the G3/G4/G5
lab harnesses (this directory) import them as `rev4.<module>`. Intra-archive
imports are package-relative; imports of LIVE modules (voice_typing.config etc.)
stay absolute on purpose.
"""

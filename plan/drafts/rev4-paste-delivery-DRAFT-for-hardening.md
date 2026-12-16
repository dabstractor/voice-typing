# DRAFT PROPOSAL — Rev 4: paste-delivered dictation (caption bar + append-only document)

**STATUS: NOT SPEC.** Brainstorm output from the 2026-11-18 session (which ran over its
context budget and is not trusted to finish planning). This document exists to be ATTACKED
and hardened by a fresh session; nothing here is a PRD delta until that review says so.
Start with §Open weaknesses — they are the reason this is a draft.

Source session convergences: user requirements below are settled; the architecture is the
leading candidate (Option 2 of 4 considered); alternatives are summarized at the end.

---

## User requirements (fixed — the user's own words, 2026-11-18)

1. Words must be visible WHILE SPEAKING — near-instant, cause and effect close together.
   Sub-second-ish target; NEVER sentence-end dumps; NEVER a 15-second void. (The user
   cannot hold a mental feed of their own speech 15s back while continuing to think.)
2. The document must not be edited mid-speech. Mid-monologue rewrites = corruption risk.
3. No corruption of any kind: no over-backspacing, no artifacts, no repeated sections.
   (Specimen class of 2026-11-18: dropped insertions → belief desync → miscounted
   rewinds compounding into "total destruction far into a monologue".)
4. The bar to beat: the user types 110 wpm. The tool must beat type-then-proofread
   effective throughput, or it fails its purpose.
5. Letter-by-letter output was NEVER a requirement — it was an artifact of the
   keystroke-only design. (Cell-phone comfort = the UI owns its display; the model is
   dumb but the feedback loop is tight and nothing is ever corrupted by revision.)

## Evidence base (artifacts on disk; do not re-derive)

- `tools/asr-lab/` — offline bake-off harness + results. Key numbers: large-v3-turbo at
  float16 polled = 382 ms median word lag, WER 0.021 (vs small.en@float32: 521 ms,
  0.071); turbo at float32 = 2667 ms lag (why the dtype matters); streaming transducers
  (vosk/sherpa zipformer) = wobble ~10x lower but WER far behind on synthetic fixtures —
  pending real-voice validation (`tools/asr-lab/voice/` protocol in its README).
- Adversarial finding (2026-11-18): the corruption lives in (a) insertion transport —
  ~1,100 per-burst `ydotool type` CLI spawns/week, silent compositor drops, exits 0 —
  and (b) revision-decision desync that (a) feeds. NOT in backspace transport (467
  chars/week, zero loss evidence). Therefore: fix insertions first; a delivery channel
  that cannot drop insertions starves the desync.
- ydotoold protocol proven twice independently (ydotool 1.0.4, source + byte captures
  via YDOTOOL_SOCKET redirect): AF_UNIX SOCK_DGRAM, 24-byte `struct input_event`
  datagrams, no handshake. Fix branch `fix/ydotoold-datagram` (commit 33321c6, 11 tests)
  validated in isolation; needs merge + a 6 ms press→release contact gap added.
- PRD Rev 3 preamble invariants (HALT, rewind clamping, injector pacing, dropped-final
  boundary resets) remain binding on anything Rev 4 does.

## Proposed architecture (candidate §4.2sexies)

Two channels, split by job:

1. **Caption bar — feedback channel (we own it).** Small floating Hyprland window,
   visible only while armed. Renders the CURRENT live partial continuously; may rewrite
   itself freely (wobble is free here — nothing is typed). Shows armed/model status and
   delivery faults. Never types into the document. Target: < ~1 s behind speech.
2. **Document channel — delivery (append-only pastes).** The document receives ONLY
   stabilized text, written once, never edited mid-utterance. STABLE = word span
   survived ≥ 2 consecutive partial updates (~300 ms) AND sits ≥ 1 word behind the
   speech frontier. Flush a stable batch as ONE paste at `paste_min_chars` (default 8)
   or `paste_flush_s` (default 1.5) — a couple of seconds behind the caption at most.

**Paste protocol:** save clipboard → `wl-copy` batch → synthesize one Ctrl+V → restore
the saved clipboard ONLY IF current clipboard still equals what we pasted (compare
before restore; user copies are never clobbered).

**Commit correction (the only permitted document edit):** at utterance commit, if the
authoritative final differs from pasted stable text, ONE clamped correction burst
(fixed-socket backspaces + single paste) under all Rev 3 accounting invariants;
configurable off for literally zero document edits.

**Rollback hatch:** `output.delivery = "stream-edit"` (today's behavior; the default
until graduation) | `"paste-append"`. Stream-edit must stay byte-identical.

**Proposed config (`[output]`):** delivery, caption, commit_correction,
paste_min_chars, paste_flush_s (lockstep with key-set test).

**Also proposed (candidate §4.2septies):** session transcript + one-key recovery —
daemon accumulates finals+tail per arm→disarm session; `voicectl session [--copy]`;
Hyprland bind Ctrl+Alt+Super+R; always-on. Ground-truth re-render backstop regardless
of delivery mode; doubles as error-taxonomy capture for the lab.

## Open weaknesses — HARDEN THESE FIRST

1. **Stability-gate numbers are guesses.** 2 partials / 300 ms / frontier-lag=1 word
   have zero live calibration. Too loose → garbage still lands; too tight → the document
   trails too far and requirement 1 breaks in a new way. Needs a calibration plan
   (instrument first, tune second) — possibly live-trial-with-logging before defaults.
2. **Paste acceptance is undetectable.** We cannot read the document back. A paste the
   app ignored = silent loss, the exact failure class we're escaping. Options: passive
   fault surfacing only; per-app fallback lists; or accept the risk because paste-loss
   is rarer than key-drop. Unresolved.
3. **Clipboard races at 1.5 s cadence.** Save/compare/restore assumes no interference;
   Klipper and other clipboard managers may sync/restore asynchronously and break the
   compare. Also: what does the user experience if they paste (Ctrl+V) mid-dictation —
   they get our restored old clipboard, or a race? Needs a stated policy + tests.
4. **Ctrl+V synthesis vs HALT/evdev listener.** The cancel listener watches physical
   keyboards and excludes virtual devices (PRD §4.2quater) — VERIFY that the synthesized
   paste keystroke cannot trigger the any-key HALT. If it can, every paste disarms.
5. **Commit-correction UX is unconfirmed** with the user: is one visible correction
   burst per sentence acceptable? Or must even that move out of the document (caption
   shows the corrected sentence; document gets corrected only when the user approves)?
6. **Caption window scope creep.** layer-shell vs eww vs custom client; multi-monitor;
   position (cursor-follow? fixed?); font/sizing; what it shows when idle. Unscoped.
7. **Terminal bracketed-paste and paste side effects** (some terminals escape, some
   apps treat paste specially). Fallback path UX unspecified.
8. **Cancel gesture under append-only:** tail definition, compensation math for
   multi-repeat physical Backspace (known defect, PRD §8) — interaction unworked.
9. **Endpointer interaction:** with feedback moved to the caption, is the 0.8 s commit
   gate still the right knob for the DOCUMENT channel, or should document flushes ride
   the stability gate only and let commits handle corrections alone?
10. **Session transcript:** storage bound (memory? /tmp tmpfs?), retention, privacy.

## Alternatives considered (2026-11-18)

- A. Sentence-end pastes only — REJECTED by user (it was their starting point last
  year and on this tool; the silent-then-dump experience is the reason Rev 2 exists).
- B. This proposal.
- C. Streaming-transducer engine (never-retract words) under the same caption
  architecture — deferred pending real-voice WER validation (voice clips); would
  further reduce caption wobble. Already noted in PRD §9.
- D. Pure pipe-fix (paste insertions, keep stream-edit) — strictly a subset of B;
  viable as B's first milestone.

## Handoff notes

- PRD.md is CLEAN of this proposal (reverted 2026-11-18). It still contains, correctly:
  §4.2quinquies media ducking (user-requested spec), §4.5 `compute_type` documentation
  (matches shipped code; PRD §4.4 already said float16), §8 known-defects triage note
  (facts + evidence), §9 future-work bullets.
- Working tree: `compute_type` feature implemented + tested, UNCOMMITTED (user's commit
  decision pending). Branch `fix/ydotoold-datagram` awaiting merge + 6 ms gap.
- The three §8 defects (datagram client, cancel auto-repeat, suppression-window drops)
  are independent bugfix work that Rev 4 does not depend on except the datagram merge.

# External dependencies & test tooling — bug-fix round 001

## No new third-party dependencies
Every fix is stdlib-only. Nothing is added to `pyproject.toml` / `uv.lock`. Do not import
`unicodedata` unless a category test is genuinely clearer than an explicit code-point set —
an explicit, documented set is preferred so the strip list is reviewable in one place.

| Concern | Stdlib surface used | Note |
|---|---|---|
| BUG-004 argparse double usage | `argparse` `error()` → `SystemExit(2)` | argparse writes usage + `error:` to stderr itself before raising; the handler must not reprint. `--help` → `SystemExit(0)`, `--version` n/a. |
| BUG-005 unknown keys | `dataclasses.fields(section_cls)` | Source of the `known: ...` list for the friendly error; `TypeError` for wrong types stays as-is. |
| BUG-006 apostrophe rule | `str.isalnum()`, `str.casefold()` | U+0027 `'` and U+2019 `’` only; no regex needed (keep `correct()` allocation-free beyond the existing fold map). |
| BUG-007 bounded drain | `bytes.find`, `recv` callable | No socket code; `FrameReader(recv)` is constructed with a plain callable in tests. |
| BUG-008 sanitizer | explicit code-point ranges | C0 U+0000-U+001F, C1 U+0080-U+009F, ZW U+200B-U+200D + U+2060 + U+FEFF, bidi U+202A-U+202E + U+2066-U+2069. Keep `\t\n\r` handling identical to today's step-1 whitespace collapse (they are removed by `split()` anyway). |

## Tooling already present (versions pinned by the repo)
- `uv` project, `.venv` — run tests via `.venv/bin/python -m pytest` (NOT bare `pytest`).
- Adapter suites: Node + `npm` under `integrations/pi` (`npm test`, `tsc --noEmit`); real `nvim`
  for `integrations/neovim tests/run.sh`. CI legs 2/3 use `VT_NVIM_PTY=1` / `VT_PI_NET=1` — not
  needed for any fix here; the hermetic sweep + adapters are the gates.
- `ruff`/lint config: follow whatever `pyproject.toml` pins; the PRP agent should run the repo's
  lint on touched files only.

## Validation harness (plan/010_8767744c76e2/validate.sh)
Bash + the repo's own `.venv` python; boots a real daemon from a SCRATCH COPY with a scripted
host, private runtime dirs and `backend=null` (no injection). Its e2e phase is the only executor
of the C2 check. Re-running it is allowed ONLY for the harness subtask, from a scratch copy,
with the systemd unit stopped first, under two timeouts (inner `timeout`, bash-tool ≥ 900), and
with teardown verified (`timeout 15 .venv/bin/voicectl status` → down, `pactl list short
sources` unchanged). A `bash -n` syntax check is the minimum verification if the full phase is
not run; record which was done.

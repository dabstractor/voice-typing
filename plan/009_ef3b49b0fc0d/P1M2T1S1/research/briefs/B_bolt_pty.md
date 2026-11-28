# Brief B — pi-bolt stock runtime + lab PTY harness (briefId P1M2T1S1-B)
You are a READ-ONLY research child. Echo the briefId in supervisor asks; never treat it as a file.
CWD: /home/dustin/projects/voice-typing
Authority/edit boundary: modify NOTHING. Your ONLY write is
/home/dustin/projects/voice-typing/plan/009_ef3b49b0fc0d/P1M2T1S1/research/pi_bolt_runtime_and_pty_harness.md (create it).
NEVER run the voice-typing daemon or `voicectl start/stop/toggle`; never run pi/pi-bolt in the foreground without
`timeout`; wrap EVERY possibly-blocking command in `timeout N`; no unbounded logs under /tmp (tmpfs = RAM); kill
every process you spawn (put a unique token like P1M2T1S1B in its argv and pkill -f it). Never read giant files.
Part 1 — identify `pi-bolt` ("stock non-JIT Bolt"): `command -v pi-bolt`, `timeout 20 pi-bolt --version`,
`file $(command -v pi-bolt)`, `readlink -f`, find its package root (/home/dustin/.local/lib/node_modules,
~/.local/share, ~/.local/bin, `npm root -g`). Report package.json name/version/repository, whether it bundles
@earendil-works/pi-coding-agent dist (find dist/modes/interactive/interactive-mode.js inside it) and pi-tui, and
how "JIT off" is chosen (a build variant/env? we must NOT use a JIT switch). Then `cmp`/`diff` (bounded:
`diff a b | head -80`) its bundled dist/modes/interactive/interactive-mode.js and
dist/modes/interactive/components/custom-editor.js against upstream
/home/dustin/.local/lib/node_modules/@earendil-works/pi-coding-agent/dist/... — byte-identical code path or list
differences. Determine how pi-bolt loads project extensions (.pi/extensions/*.ts): interpreted TS via which loader
(jiti? Node? custom interpreter), whether extensions may import node:net/node:fs/node:os/node:path (find any module
allowlist/sandbox in its loader — quote lines), and whether `timeout 20 pi-bolt --help` shows the same --extension/
-e/--no-extensions/--mode flags as `timeout 20 pi --help`. If web tools are available, check
github.com/opensec-git/Pi-Bolt (branch pi-bolt) README for claims about interpreted extensions on the stock non-JIT
build; cite URLs.
Part 2 — the existing lab PTY harness in this repo. Read: tests/pi_seam_lab.py, tests/pi_seam_support.py,
tests/pi_g3_row_lab.py, tests/pi_g3_row_support.py, tests/test_pi_editor.py, tests/test_pi_seam_support.py,
.pi/extensions/voice-editor.ts (if present), voice_typing/pi_editor.py (if present), and
plan/008_a47116bb2b79/architecture/pi_seam_proof.md + plan/008_a47116bb2b79/architecture/g3_pi_prompt_row.md (if
present). Report with file:line: (a) exactly how pi is launched inside a PTY (python pty / pyte / pexpect /
ptyprocess? exact command line; isolation env — HOME, XDG_*, PI_*, API-key avoidance, dummy provider; flags like
--no-extensions / -e / --session; TERM; window size; cwd), (b) how the screen is read/asserted (helpers; how
editor text/caret were observed), (c) timeouts + teardown (EXIT traps, process-group kill), (d) how the TS
extension is compiled/run (tsc? tsx? node --experimental-strip-types? Node version), (e) the orphan-editor bug:
what the lab did wrong (separately instantiating the factory) and the correct approach the proof found (base
created inside the app-invoked factory; the SAME returned component instrumented), (f) reusable helper functions
for a new smoke test (names + file:line + signatures), (g) anything the lab proved about mouse/fullscreen/pointer
controls and about remapped `external` keybindings, (h) the proven facts and limits stated in pi_seam_proof.md /
g3_pi_prompt_row.md (quote key sentences).
Part 3 — toolchain: `timeout 20 node --version`; `ls -la integrations/pi`; `ls integrations/pi/node_modules/.bin`;
versions of @earendil-works/pi-coding-agent, @earendil-works/pi-tui, typescript, @types/node there (grep
'"version"' in each package.json); whether
`timeout 20 node --experimental-strip-types -e 'const x: number = 1; console.log(x)'` works; `git status --short
integrations/ | head -20`; `git check-ignore -v integrations/pi/node_modules`; `git ls-files integrations | head`.
Expected output: (1) the notes file with all findings (verbatim command outputs trimmed, file:line refs);
(2) final reply ≤ ~1800 words: pi-bolt identity/version/path + loader/allowlist facts + code-path identity
verdict; the PTY launch recipe (exact command + env) and reusable helpers; the orphan-editor lesson; toolchain
verdict. If blocked, ask via contact_supervisor instead of guessing.

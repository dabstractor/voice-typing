# P1M2T1S1-B — pi-bolt runtime and PTY harness notes

**Artifact for:** `plan/009_ef3b49b0fc0d/P1M2T1S1/research/pi_bolt_runtime_and_pty_harness.md`  
**Persistence note:** no write-capable tool is available in this read-only child, so the complete notes are returned here for runtime persistence. No files were changed.

## Executive summary

`pi-bolt` is the standalone **Pi-Bolt 1.3.2 / Pi 1.7.0 linux-x64 JIT-off** executable at `/home/dustin/.local/bin/pi-bolt`, resolving to `/home/dustin/.pi-bolt/pi-bolt-linux-x64/pi`. Runtime-loaded TypeScript extensions still use **jiti plus Babel transformation**, then execute in JavaScriptCore’s bytecode interpreter; there is no extension sandbox or builtin-module allowlist, so `node:net`, `node:fs`, `node:os`, and `node:path` are available with normal process privileges. Bolt embeds Pi and pi-tui 1.7.0, but its editor code is **not byte-identical** to the installed upstream distribution: `custom-editor` contains Bolt-specific border caches, while `interactive-mode` is embedded as a transformed bundle rather than a discrete dist file. The lightest existing PTY recipe is the detached tmux lab; reuse its process lifecycle and socket oracles, but do not reuse the orphan-editor factory composition mistake.

## 1. Stock pi-bolt runtime

### Identity and layout — FACT

Trimmed verbatim probes:

```text
$ command -v pi-bolt
/home/dustin/.local/bin/pi-bolt
$ file /home/dustin/.local/bin/pi-bolt
symbolic link to /home/dustin/.pi-bolt/pi-bolt-linux-x64/pi
$ readlink -f /home/dustin/.local/bin/pi-bolt
/home/dustin/.pi-bolt/pi-bolt-linux-x64/pi
$ timeout 20 pi-bolt --version
1.7.0 (Pi-Bolt 1.3.2, linux-x64, JIT off)
$ file .../pi
ELF 64-bit LSB executable, x86-64, dynamically linked, not stripped
```

The executable is approximately 235 MiB. Its package root is `/home/dustin/.pi-bolt/pi-bolt-linux-x64`; no additional Bolt package root was found under the searched `.local/share` or global Node roots. `npm root -g` returned `/home/dustin/.config/nvm/versions/node/v24.22.0/lib/node_modules`.

`package.json:2-3` identifies `@earendil-works/pi-coding-agent` version `1.7.0`; its repository is `git+https://github.com/earendil-works/pi.git`, directory `packages/coding-agent`. Dependencies include `@earendil-works/pi-tui: 1.7.0` and `jiti: 2.7.0`. Bolt’s own version is recorded separately in `pi-bolt.txt:1`:

```text
Pi-Bolt 1.3.2 (Pi 1.7.0), linux-x64, JIT off, built 2026-11-27
```

There is no physical `dist/` tree. Both requested module markers and jiti loader code are embedded in the ELF. Thus Pi-coding-agent and pi-tui are bundled, not external runtime prerequisites.

### JIT selection — FACT

This installed command directly selects the stock non-JIT binary; no JIT environment switch was used. The README documents `PIBOLT_VARIANT=jit` as an installer/launcher choice for the alternate build, not something needed by this installation:

- <https://github.com/opensec-git/Pi-Bolt/blob/pi-bolt/README.md#jit-build-for-heavy-plugins>
- “The default build has no JIT: Pi's own code is compiled machine code, and an extension loaded at run time is interpreted.”
- Plugin table: JIT-off runtime code runs as **“bytecode interpreter”**: <https://github.com/opensec-git/Pi-Bolt/blob/pi-bolt/docs/PLUGINS.md#three-ways-to-run-a-plugin>

### Loader and module privileges — FACT, then INFERENCE

Bolt’s `loader.ts` chooses `loadJitiBunLoader()` for a compiled Bun binary (`loader.ts:65-74`). `jiti-bun-loader.ts:14-22` lazily invokes Babel transformation through jiti. The actual load is:

```ts
const jiti = createJitiImpl(import.meta.url, {
    moduleCache: false,
    ...resolutionOptions,
    ...extensionTransformCache(),
});
const module = await jiti.import(canonicalizePath(extensionPath), { default: true });
```

Source: <https://github.com/opensec-git/Pi-Bolt/blob/pi-bolt/packages/coding-agent/src/core/extensions/loader.ts#L654-L682>. Embedded copies of `getCreateJiti` and this `jiti.import` call were also located in the installed ELF.

Project discovery remains supported: `docs/PLUGINS.md:56-59` names `~/.pi/agent/extensions`, project `.pi/extensions`, `--extension`, and installed packages. Project extensions are not compiled into a global custom build (`docs/PLUGINS.md:104-106`).

No `sandbox`, builtin allowlist, or module-permission filter occurs in the loader. `tryNative:false` and `virtualModules` provide Pi’s own package instances; `compiled-modules.ts:13-24` says otherwise runtime resolution behaves normally. The only JIT-off-specific exclusion is `@ff-labs/fff-bun`, because `bun:ffi` needs JIT (`loader.ts:86-106`), not a general security boundary.

**INFERENCE from that implementation:** extensions may import `node:net`, `node:fs`, `node:os`, and `node:path` with full host-process authority. Bolt interpretation is a performance distinction, not a sandbox. The existing extension already imports their bare equivalents at `.pi/extensions/voice-editor.ts:37-40`. Bolt’s `virtual-modules.ts:44-46` also maps legacy `@mariozechner/pi-*` imports to bundled Pi modules.

### Code-path identity — FACT

Upstream comparator: `/home/dustin/.local/lib/node_modules/@earendil-works/pi-coding-agent`, also version `1.7.0`.

| Module | Result |
|---|---|
| `interactive-mode.js` | No discrete Bolt dist file exists. Its embedded bundle segment begins with renamed imports `fs3`, `path4`, `spawn3`, versus upstream’s full 296,085-byte file and `node:` imports. Therefore byte identity is false/not applicable to the bundle segment; a standalone full-file `cmp` is impossible. Bolt source retains `newEditor.onChange = this.defaultEditor.onChange` at `interactive-mode.ts:3503`. |
| `components/custom-editor.js` | Not identical. Upstream is 6,018 bytes; embedded class segment is 4,357 bytes after bundling. Beyond formatting, Bolt adds `borderStatus` and `statusBorderSuffix` caches (`custom-editor.ts:17-19,46-47,74-77`). |

Verdict: **same Pi 1.7.0 lineage, but not a byte-identical editor code path.**

Requested help flags exist in both:

```text
--extension, -e <path>
--no-extensions, -ne
--mode <mode>
```

They are not completely equivalent: Bolt advertises `text, json, rpc, acp, or mcp`; stock `pi` advertises only `text, json, or rpc`.

## 2. Existing PTY/terminal labs

### Lightweight launch recipe — FACT

No Python `pty`, `pyte`, `pexpect`, or `ptyprocess` is used. `tests/pi_seam_lab.py:168-204` launches a real PTY through a dedicated detached tmux server:

```sh
tmux -L vtseam -f /dev/null new-session -d -s vtseam \
  -x 140 -y 45 -c /home/dustin/projects/voice-typing \
  'env TERM=xterm-256color XDG_RUNTIME_DIR=<real-xdg> HOME=<real-home> PATH=<path> <PI_BIN>'
```

`PI_BIN` defaults to `shutil.which("pi")` (`tests/pi_seam_lab.py:177-188`). No `--no-extensions`, `-e`, `--session`, dummy provider, or API-key scrub is present; it relies on project discovery and sends no model prompt.

The heavier G3 recipe constructs an API-key-free environment with real `HOME`, private `XDG_RUNTIME_DIR`, `XDG_CONFIG_HOME`, and `TMPDIR`, plus isolated Wayland settings (`tests/pi_g3_row_lab.py:138-161`). It copies the extension into a temporary project and launches:

```sh
ghostty --gtk-single-instance=false --shell-integration=none \
  -e sh -c 'export XDG_RUNTIME_DIR=<root>; cd <temp-project>; exec <pi_bin> 2><root>/pi.err'
```

See `tests/pi_g3_row_lab.py:625-643`. It passes no extension flags and explicitly sends no message. `TERM` and window dimensions are not explicitly set there.

### Observation, timeouts, teardown — FACT

- Visible text: `capture_pane()` uses `tmux capture-pane -t vtseam -p` (`tests/pi_seam_lab.py:225-227`); `wait_for_capture(needle)` polls for 15 seconds (`:407-415`).
- Buffer/caret truth: the extension’s `read` returns `text`, `cursor`, `owned`, `dirty`, UTF-16 units, and changes (`.pi/extensions/voice-editor.ts:198-213,301-313`). G3’s `witness(client, mirror)` exactly compares these against `EditorMirror` (`tests/pi_g3_row_lab.py:291-319`).
- Seam budgets: socket 20 s, startup settle 6 s, takeover 3 s, request 10 s, SIGALRM 200 s (`tests/pi_seam_lab.py:69-72,125,477-479`).
- Tmux teardown always kills the dedicated server, unlinks the socket, and removes scratch (`:230-239,467-473`).
- G3 uses `start_new_session=True`, reverse-order `os.killpg(..., SIGKILL)`, two-second joins, a 200-second outer subprocess timeout, and `TemporaryDirectory` (`tests/pi_g3_row_lab.py:588-597,959-969,1005-1029`).

### TypeScript execution — FACT

The labs do **not** invoke `tsc`, `tsx`, or Node type stripping. Historical proof states jiti compilation with `/tmp/jiti` cache (`plan/008_a47116bb2b79/architecture/pi_seam_proof.md:76-79`). Bolt instead uses its agent-local jiti cache by default (`loader.ts:640-651`).

### Orphan-editor lesson — FACT

The bug was invoking the captured previous factory, thereby constructing a second hidden editor: socket writes reached the orphan while keyboard input reached the mounted editor (`pi_seam_proof.md:66-71`). The correct implementation creates `new VoiceEditor(...)` only inside the app-invoked factory and stores/instruments **that same returned instance** (`.pi/extensions/voice-editor.ts:412-415`). Capture `previousFactory` but never call it (`:404-406`). Deferred `setTimeout(0)` installation handles last-writer-wins (`:410-419`). `onChange` must intercept later assignment through `defineProperty`, because the app replaces it after factory return (`:113-123`; `pi_seam_proof.md:54-58`).

### Reusable helpers — FACT

- `tmux(*args, timeout=15.0)`, `spawn_pi(sock_path)`, `wait_for_socket(path)`, `capture_pane()`, `wait_for_capture(needle)`, `teardown(...)`: `tests/pi_seam_lab.py:168-239,407-415`.
- `SeamClient.request(req, timeout=10.0)`, `.wait_event(timeout)`: `tests/pi_seam_lab.py:125-154`.
- `OpRequest.encode()`, `classify_reply(raw)`, `classify_event(raw)`, `build_probe_payloads(prefix="")`, `render_proof_table(...)`: `tests/pi_seam_support.py:63-80,152,220,278,354`.
- `until(probe, seconds)`, `cmd(args, timeout=5)`, `desktop_env(root, pi_bin)`, `witness(client, mirror)`: `tests/pi_g3_row_lab.py:120-161,291`.
- `EditorMirror`, `row_traces()`, `row_status(...)`, `assert_no_paste_markers(text)`: `tests/pi_g3_row_support.py:159,227,291,361`.
- `PiEditorClient.request(op, timeout=.25, **fields)`, `PiEditorTarget.acquire/show/finalize/leave/cancel`, `PiEditorTakeoverWatch.attach(client)`: `voice_typing/pi_editor.py:248-250,387,440-442,603-605,634,658,746-749`.

### Controls and proof limits — FACT

There is **no existing proof** of mouse/pointer operation, fullscreen/alternate-screen behavior, or a specifically remapped `external` keybinding. The only related evidence is disabled focus-follows-mouse (`tests/pi_g3_row_lab.py:601`) and intentional `CustomEditor` key pass-through (`.pi/extensions/voice-editor.ts:126-135`). `EVENT_SOURCES={"key"}` merely validates protocol vocabulary; a test rejecting `source:"mouse"` is not a mouse-runtime experiment (`tests/test_pi_seam_support.py:264-268`).

Key proof boundaries:

- “Proven here: buffer truth, one-op insert/replace/cancel, zero-diff and refusal semantics, ownership + at-the-target takeover, zero synthesized keystrokes, visible render in tmux.” (`pi_seam_proof.md:83-85`)
- Explicitly not proven: frame-level single-visible-edit/no-blank-frames in real Ghostty (`:85-87`).
- G3 recorded 20/20 traces but **“not verified (visibility instrumentation absent)”** (`g3_pi_prompt_row.md:30-33`).
- No Enter/submission, API key, or model message occurred (`:35`).

## 3. Toolchain verdict

```text
node: v24.22.0
integrations/pi/node_modules/.bin: pi, tsc
@earendil-works/pi-coding-agent: 1.7.0
@earendil-works/pi-tui: 1.7.0
typescript: 7.0.2
@types/node: 24.19.4
node --experimental-strip-types ...: prints 1
git status --short integrations/: empty
git ls-files integrations: empty
git check-ignore: .gitignore:11:node_modules/ integrations/pi/node_modules
```

Therefore native TypeScript stripping works, but it is **not the existing extension mechanism**; use stock jiti discovery for a Bolt smoke test. `integrations/pi` contains only ignored dependencies and no tracked integration source.

### Source/evidence drift and residual cautions

- Historical proof used Pi CLI 1.0.2 / `@mariozechner` 0.73.1, not current Pi/Bolt 1.7.0 (`pi_seam_proof.md:12-15`).
- G3 reports Node v26.13.1, while the current probe is v24.22.0 (`g3_pi_prompt_row.md:4`).
- Current tmux source says 140×45; historical proof says 160×60.
- G3’s warm-up/Unicode change counts contradict a universal “exactly once per op” interpretation (`g3_pi_prompt_row.md:33`); retain its caveat rather than generalizing the earlier tmux result.
- `pi.err` is redirected to a temp file and only its head is read, but the redirect itself has no size cap (`tests/pi_g3_row_lab.py:627-632`). A new harness should actively bound it.
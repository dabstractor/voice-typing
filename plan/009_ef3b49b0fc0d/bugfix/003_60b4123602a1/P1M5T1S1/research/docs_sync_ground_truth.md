# P1.M5.T1.S1 research — docs sync to the shipped changeset

## §1 Ground truth at HEAD (verified this session)

| surface | path | size | state |
|---|---|---|---|
| user manual | README.md | 840 lines | NO `vocab` mention anywhere; `--help` epilog DOES list `vocab add|list|remove|use` |
| Neovim manual | integrations/neovim/README.md | 567 | has `vocabulary_profile` setup row (:455) + router refusal text (:524-528) |
| Pi manual | integrations/pi/README.md | 698 | has `vocabulary_profile` prose (:427, :575-578) |
| **Pi client API** | **integrations/pi/docs/client-api.md** (the item's `docs/client-api.md` — no top-level docs/) | — | grep `vocab|Normal|socket-less` → 0 hits: the gap |
| config reference | config.toml (no docs/ dir) | 96 | NO vocab key; `[output]` has `tmux_pane_seed = false` (:56) already |
| ctl help (generated) | `XDG_RUNTIME_DIR=/nonexistent .venv/bin/voicectl --help` | — | lists all commands + `--vocab`; `--vocab` applies to 6 arm cmds; `vocab` is daemon-less |

Already shipped in README (router rules :249-:268 incl. ambiguity refusal + pane-seed opt-in;
cancel full-rewind :389-:413; `output.tmux_pane_seed` table row :541; `start-lite → 64` :319).

## §2 The gaps this item closes (the contract's INPUT list → where each lands)

1. **Vocabulary (README)** — NEW `## Personal vocabulary` section: the §4.11 workflow
   (`vocab add <term> ['phrase'] [--instead-of HEARD] [--profile NAME]`, `list [--profile]`,
   `remove`, `use NAME|default|off`), profiles + precedence (**`--vocab` > adapter
   `vocabulary_profile` > saved `vocab use`**; `off` = opt-out), store
   `$XDG_CONFIG_HOME/voice-typing/vocabulary.json` (fallback `~/.config/voice-typing/`),
   snapshot-at-arm (edits never touch in-flight text; no restart), bounded hotword hints on
   both decode lanes, `--instead-of` = case-insensitive WHOLE-word correction (never substr),
   status fields (`vocabulary_profile` + counts; never entries), `--vocab` on the six arm
   commands (validated before the daemon is contacted). **Old-daemon note:** an adapter may send
   `vocabulary_profile` but a pre-vocabulary daemon ignores it (field is optional) — say so.
2. **Usage table (README :95-:140)** — add `vocab` subcommands, `--vocab`, exit codes
   **0 / 1 / 2 / 64** (64 = any usage error incl. argparse; 2 = daemon not running ONLY),
   `tmux_pane_seed` cross-ref. Fix :51 command list (missing `hotkey`, `vocab`).
3. **Cancel paragraph (:389-:393)** — already states the socket full rewind, but the parenthetical
   is tangled; split into two clean bullets (evdev `len(tail)−1` vs socket `len(tail)`).
4. **Router cross-check (:214-:268)** — confirm no "recommended", limitations present (they are);
   only touch if a line contradicts HEAD.
5. **Adapter manuals** — Neovim: `vocabulary_profile` row exists (add the old-daemon + precedence
   note); hotkey rules (Normal-mode refusal, ambiguity, socket-less nvim) exist at :512-:528 —
   cross-check wording against HEAD, fix only drift. Pi: client-api.md lacks the optional
   `vocabulary_profile` wire field on `editor-start` → add it (default frames stay byte-identical).
6. **config.toml** — every key documented in its section comment; `tmux_pane_seed` present.
   Verify no shipped key is undocumented; vocabulary has NO config key by design (CLI-only store)
   — do not invent one.

## §3 Rules

- Docs ONLY. No PRD.md / TEST_RESULTS.md / AGENTS.md / source / tests / tasks.json edits.
- Documentation must describe what the code DOES (read the live `--help`, `config.py`, ctl.py);
  never document an aspiration. `--help` is generated from ctl.py → the README command list
  must MATCH it, not the reverse.
- Verify with the contract's two probes + the exit-code matrix (`status --bogus` → 64; daemon
  down → 2; `toggle extra` → 64) — all under `timeout 30`, `XDG_RUNTIME_DIR=/nonexistent`.
- AGENTS.md: every voicectl under `timeout`; no daemon start; no test changes.

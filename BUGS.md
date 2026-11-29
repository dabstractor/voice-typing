# BUGS.md — validation-findings tracker (VT-001…VT-007)

`PRD.md` and code comments cite these ids (PRD §"Implementation note (recorder-host
subprocess)": *"…caveat: `voicectl status` currently violates this; see BUGS.md
VT-001"*). This file is the tracker they resolve against; without it the ids cited in
`voice_typing/daemon.py`, `voice_typing/recorder_host.py`, `systemd/voice-typing.service`,
`install.sh`, `config.toml` and the editor adapters dangle (validation Issue 3, item 5).

Each entry: the finding (as originally raised by the machine's validation passes), the
contract its fix established, and where the fix lives. All seven are RESOLVED in code;
the ids are retained so history and comments stay resolvable.

| ID | Finding (one line) | Fix contract (one line) | Where the fix lives |
|---|---|---|---|
| VT-001 | The daemon process probed CUDA — `voicectl status` imported `ctranslate2`/`torch`, creating a CUDA context in the daemon (breaking idle-unload VRAM release, PRD recorder-host isolation) and the generic terminate funnel could leave the mic open. | The daemon NEVER probes CUDA: the status device cache is seeded from the UN-PROBED config and never triggers `cuda_check`; the terminate funnel releases the microphone in the same hold it ends the native session. | `voice_typing/daemon.py` (`_resolved_device_*` docs + terminate funnel, VT-001 comments at :3941/:4590+), `tests/test_native_socket.py` |
| VT-002 | After recorder-host death / idle-unload, `status` reported the child's stale RESOLVED device with `models_loaded=false` — a value no live probe backed. | The torn-down child's resolved device is treated as stale and the cache is reseeded to the un-probed config values (never re-probing — that would reintroduce VT-001). | `voice_typing/daemon.py:1207,1844,3135` (VT-002 comments) |
| VT-003 | Installer/paths hardcoded `/home/<user>` — the unit and docs were not portable across users/repo locations. | `__REPO__` is a placeholder substituted by install.sh on the COPY only (the git template stays generic); explicit `UV=` override honored; stable `~/.local/bin/voicectl` launcher created when absent. | `systemd/voice-typing.service:47`, `install.sh:28,116,174` |
| VT-004 | The unit was ordered after `default.target` — a Wayland client daemon raced the graphical session at cold boot and its lifecycle was not bound to it. | `After=`/`PartOf=` `graphical-session.target`, `WantedBy=graphical-session.target`; install.sh removes the stale `default.target.wants` symlink a prior install left. | `systemd/voice-typing.service:3,88,91`, `install.sh:121` |
| VT-005 | The Neovim adapter leaked ownership-probe errors (E174) into the editor as if they were dictation errors. | Ownership is probed by LOOKING first (`nvim_get_commands`) instead of a raising call; the expected E174 is swallowed and no editor error text leaks from the probe. | `integrations/neovim/lua/voice_typing/init.lua:160`, `integrations/neovim/tests/setup_test.lua:295` |
| VT-006 | The hallucination filter blocklisted the bare word "you" — a common word users legitimately dictate. | The bare "you" entry was removed from the blocklist (genuine multi-word hallucination patterns kept). | `config.toml:86` (NOTE comment) |
| VT-007 | A duplicate/stale final that the relay tracker drops still had to unblock `host.text()` — otherwise the utterance boundary never closed and the host wedged. | The reader sets `_final_evt` on EVERY final-kind event — including DUPLICATE/STALE finals that are dropped for relay — so `text()` always unblocks; the drop class is reported via `host.relay_event`. | `voice_typing/recorder_host.py:80-99,670-673` (VT-007 comments) |

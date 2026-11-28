# Brief A — Pi v1.7.0 editor/extension API (briefId P1M2T1S1-A)
You are a READ-ONLY research child. Echo the briefId in supervisor asks; never treat it as a file.
CWD: /home/dustin/.local/lib/node_modules/@earendil-works/pi-coding-agent (installed upstream Pi 1.7.0 Node build: dist/ compiled JS + .d.ts, docs/, examples/extensions/*.ts; TUI package under node_modules/@earendil-works/pi-tui or wherever dist imports it from).
Authority/edit boundary: modify NOTHING in any repo. Your ONLY write is
/home/dustin/projects/voice-typing/plan/009_ef3b49b0fc0d/P1M2T1S1/research/pi_extension_api.md (create it).
Never run the voice-typing daemon or voicectl. Wrap every command that could block in `timeout N`. No logs under /tmp.
Goal: the exact facts needed to write a Pi extension that (1) wraps the TUI editor component via
ctx.ui.getEditorComponent()/ctx.ui.setEditorComponent() while PRESERVING the default/previous factory and the
app's hooked callbacks (onSubmit/onChange etc.); (2) registers editor-local callable actions (Start/Stop/Cancel)
bound to user-configurable keybindings AND to a non-shortcut pointer/mouse control that acts on a nonempty draft
WITHOUT modifying or submitting it; (3) runs only in the TUI and fails closed otherwise.
MUST-QUOTE verbatim with file:line (exact lines, not paraphrase):
1. docs/extensions.md: ctx.ui section (getEditorComponent/setEditorComponent semantics, hasUI, setStatus,
   setWidget + positions, setHeader/setFooter/custom footer, notify/alert/confirm/select, setEditorComponent return),
   ctx.commands/registerCommand, ctx.keybindings (register/shortcuts/conflict rules), events session_start /
   session_shutdown / input / before_agent_start, ctx.hasUI. Quote signatures and any statement about TUI-only
   availability and about wrapping an existing editor component.
2. .d.ts signatures (dist/core/extensions/types.d.ts or similar): the interface holding getEditorComponent/
   setEditorComponent, EditorComponentFactory, CustomEditorProps, KeybindingContext/when-expression,
   registerCommand, ctx.keybindings.register, ctx.ui.setWidget, MouseEvent/MouseRegion types exposed to
   extensions, InputEvent.
3. dist/modes/interactive/interactive-mode.js (+ .d.ts): the code where the editor factory is invoked and where
   onSubmit/onChange are rewired AFTER the factory returns and default app handlers are copied/installed; where
   app.editor.external keybinding (default chord) is registered and dispatched to CustomEditor.handleInput; where
   session_shutdown is emitted. Quote the sequence with function names + line numbers.
4. dist/modes/interactive/components/custom-editor.js: public props, handleInput order
   (overrideSubmissions -> ... -> external -> ...), getEditorComponent, footer/text accessors, mouse handling.
5. TUI Editor public API (pi-tui dist/components/editor.d.ts or bundled copy): getText, setText, getLines,
   getCursor, getExpandedText, insertTextAtCursor, onChange, onSubmit, onPaste, onExternalEditor (if any),
   focused/setFocus, invalidate, undo/snapshot, mouse. Plus MouseRegion (dist/components/mouse-region.d.ts) and
   how a component receives mouse events (terminal mouse enable API; who calls it; can extensions request it).
6. Extension loading: discovery (.pi/extensions/*.ts, ~/.pi/agent/extensions, settings packages, CLI
   --extension/-e, --no-extensions), --mode json / -p where hasUI is false; TS loading mechanism (jiti/tsx/
   node strip-types?) and any module allowlist/sandbox for extensions (can an extension import node:net,
   node:fs, node:os, node:path?). Quote loader lines.
7. examples/extensions/: border-status-editor.ts, rainbow-editor.ts, custom-footer.ts, commands.ts,
   widget-placement.ts, overlay-test.ts, notify.ts — quote key lines: how they wrap the editor (what they read
   from the previous component and preserve), register commands/keybindings, place widgets; any mouse use.
8. Run `timeout 20 pi --help`, `timeout 20 node --version`; report installed @earendil-works/pi-tui version.
Expected output: (1) the notes file with ALL verbatim quotes organized by items 1-8; (2) final reply ≤ ~1800
words with the snippets that matter most (3 sequence, 2 signatures, 4 handleInput order, 5 Editor methods,
6 loader/allowlist, 7 wrapper patterns) + gotchas. If blocked, ask via contact_supervisor instead of guessing.

# Pi 1.7.0 host internals: non-mutating typed-command recognition

**Executive summary.** Intercept `onTerminalInput`: normal typing is split per key, paste is atomic, and bare LF is newline rather than submit. Stage exact strings only; `submitValue()` clears before command dispatch.

Roots: `CA=/home/dustin/.local/lib/node_modules/@earendil-works/pi-coding-agent`; `TUI=CA/node_modules/@earendil-works/pi-tui`. Abbreviations link to v1.7.0.

[CE]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/src/modes/interactive/components/custom-editor.ts
[E]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/tui/src/components/editor.ts
[SB]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/tui/src/stdin-buffer.ts
[TE]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/tui/src/terminal.ts
[TU]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/tui/src/tui.ts
[K]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/tui/src/keys.ts
[KI]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/tui/src/index.ts
[IM]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/src/modes/interactive/interactive-mode.ts
[AS]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/src/core/agent-session.ts
[XL]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/src/core/extensions/loader.ts
[XR]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/src/core/extensions/runner.ts
[DX]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/docs/extensions.md
[DK]: https://github.com/earendil-works/pi/blob/v1.7.0/packages/coding-agent/docs/keybindings.md

## §1 `CustomEditor.handleInput`: actual order and key tests

`CustomEditor.handleInput(data)` order: **(1)** `onExtensionShortcut?.(data)`; **(2)** autocomplete PageUp/PageDown; **(3)** paste-image; **(4)** interrupt/Escape (autocomplete changes its path); **(5)** exit/Ctrl+D only when empty; **(6)** history; **(7)** follow-up after `confirmAutocomplete()`; **(8)** other app actions, including external editor; **(9)** `super.handleInput(data)`. External-editor Ctrl+G is therefore step 8, not step 2. (`CA/dist/modes/interactive/components/custom-editor.js:62-131`; `CA/docs/keybindings.md:128`; [CE], [DK])

No binding-overlay test exists; TUI routes focused overlays first (`TUI/dist/tui.js:838-874`; [TU]). Base `Editor` order: jump-mode; paste; copy; undo; autocomplete (cancel/navigation/Tab/Enter); Tab; deletion/kill/history/cursor; newline; submit; arrows/page/jump; Shift+Space; decoded printable; `data.charCodeAt(0)>=32`. (`TUI/dist/components/editor.js:553-797`; [E])

Exact significant tests:
* Bracketed paste is `data.includes("\x1b[200~")`, `replace` of that marker, buffering until `indexOf("\x1b[201~")`; it is not a `startsWith` test (`editor.js:573-598`; [E]).
* Newline precedes submit: keybinding `tui.input.newLine`, `(data.charCodeAt(0)===10 && data.length>1)`, `data==="\x1b\r"`, `data==="\x1b[13;2~"`, an ESC-and-CR-containing multi-character string, or bare `data==="\n"` (`editor.js:697-711`; [E]). Submit is `kb.matches(data,"tui.input.submit")`, default `enter` (`editor.js:713-726`; `CA/docs/keybindings.md:88-90`; [E], [DK]).
* `matchesKey(data,"enter"/"return")` accepts `"\r"`, `"\n"` **only when Kitty is inactive**, `"\x1bOM"`, and unmodified Kitty keypad/Enter CSI-u; codepoint 13 means forms include `"\x1b[13u"` (with protocol variants also parsed). (`TUI/dist/keys.js:177-184,759-810`; [K]) Bare LF nevertheless inserts a newline in `Editor`, because its earlier explicit LF branch wins.
* Backspace is `kb.matches(...deleteCharBackward)` or `matchesKey(...,"shift+backspace")`; plain matching accepts `"\x7f"`, raw `"\x08"` outside Windows Terminal, and protocol forms (`editor.js:653-660`; `keys.js:599-614,811-831`; [E], [K]). Tab is `"\t"`, Shift+Tab `"\x1b[Z"`, or protocol forms; Escape is `"\x1b"` or protocol forms (`keys.js:723-758`; [K]). Arrows use keybindings/`matchesKey`; legacy values are `ESC[A/B/C/D` and `ESCOA/B/C/D` for up/down/right/left (`keys.js:262-265,885-960`; [K]).

## §2 Batching, splitting, and mixed text+Enter

Normal typing is **not** coalesced: `ProcessTerminal` uses `StdinBuffer` to emit individual sequences (`TUI/dist/terminal.js:151-183`; [TE]). The ordinary, non-escape branch is verbatim:

```js
// Not an escape sequence - take a single character
sequences.push(remaining[0]);
pos++;
```

(`TUI/dist/stdin-buffer.js:237-240`; [SB]). Escape sequences are accumulated as complete sequences; incomplete buffered sequences flush after 50 ms, or 10 ms for a lone ESC (`stdin-buffer.js:21-22,342-369`; [SB]). Paste is deliberately different: `StdinBuffer` emits `paste`, and `ProcessTerminal` re-wraps it as one `"\x1b[200~"+content+"\x1b[201~"` input event (`stdin-buffer.js:286-340`; `terminal.js:178-183`; [SB], [TE]).

Thus `abc`+Enter becomes `a`,`b`,`c`,`\r`. A direct caller bypassing `StdinBuffer` gets no tokenization: printable-led text+CR/LF reaches `data.charCodeAt(0)>=32` and is wholly inserted without submit; leading LF+text takes the newline branch (`editor.js:697-704,789-797`; [E]).

## §3 Public read-only state (and what is absent)

| API | Evidence / meaning |
|---|---|
| `getText(): string`, `getExpandedText(): string`, `getLines(): string[]` | Joined state, expanded paste markers, copy of lines (`TUI/dist/components/editor.js:880-902`; [E]). |
| `getCursor(): {line,col}` | Exact logical cursor (`editor.js:901-902`; [E]). |
| `isShowingAutocomplete(): boolean` | `autocompleteState !== null`; `capturesViewportInput` is also a public getter (`editor.js:2061-2063,208-211`; [E]). |
| `focused`, `disableSubmit` | Public fields, not an “idle” verdict (`TUI/dist/components/editor.d.ts:35-76`; [E]). |
| `ctx.ui.getEditorText()` | Uses `getExpandedText?.() ?? getText()` (`CA/dist/modes/interactive/interactive-mode.js:2250-2253`; [IM]). Agent idleness is separate (`ctx.isIdle()` at `interactive-mode.js:1894`). |

No public `getSelectedText`/selection, `bindingOverlayActive`, `autocompleteVisible`, `commandMatches`, or insert/normal mode exists (`editor.d.ts:35-171`; `CA/dist/modes/interactive/components/custom-editor.d.ts:12-30`; [E], [CE]). Public state proves empty text, `(0,0)` cursor and closed autocomplete, not paste-in-progress or custom mode.

## §4 Submit clearing and slash dispatch

`submitValue()` trims expanded text, synchronously assigns `{lines:[""],cursorLine:0,cursorCol:0}`, clears paste/history/undo, calls `onChange("")`, then `onSubmit(result)` (`TUI/dist/components/editor.js:1121-1135`; [E]). **The command handler cannot normally run before this clear.** `AgentSession.prompt()` tries extension commands before input hooks/templates (`CA/dist/core/agent-session.js:1704-1723`; [AS]). `_tryExecuteExtensionCommand` finds only the first literal `" "`; name is `text.slice(1)` or `text.slice(1,spaceIndex)`, and args are the unsplit remainder `text.slice(spaceIndex+1)` (`agent-session.js:1789-1803`; [AS]). Thus tabs do not delimit args, extra spaces remain in args, and arguments are not whitespace-tokenized. Lookup is case-sensitive exact `invocationName === name` (`CA/dist/core/extensions/runner.js:609-610`; [XR]).

## §5 Registration, menu, terminal hook, and editor replacement

`registerCommand` requires only a non-empty string and handler—no character regex—so **`voice-stop`/`voice-cancel` are valid** (`CA/dist/core/extensions/loader.js:250-263`; [XL]). Invocation names are case-sensitive. Duplicate base names receive `:1`, `:2`, etc. (`runner.js:581-595`; [XR]). The handler receives raw args (`agent-session.js:1794-1803`; [AS]). Autocomplete lists non-built-in-conflicting commands by `invocationName`, description, and optional argument completion (`interactive-mode.js:601-624`; [IM]); docs show `/command ...` completion and duplicate suffixes (`CA/docs/extensions.md:1737-1772`; [DX]). There is no documented `hidden` command option. A same-base-name built-in collision is omitted from the extension portion of the menu, not a general hiding mechanism (`interactive-mode.js:603-606`; [IM]).

`onTerminalInput` listeners run sequentially **before** debug/overlay/editor: `{consume:true}` stops dispatch, `{data}` rewrites input, and empty output is dropped (`TUI/dist/tui.js:806-874`; `CA/docs/extensions.md:2951-2952`; [TU], [DX]). This is earlier than `CustomEditor.onExtensionShortcut`, which is itself the editor's first check (`custom-editor.js:62-66`; [CE]).

`setEditorComponent(factory)` constructs a replacement, copying text, callbacks, settings and CustomEditor handlers; `undefined` restores the default with text preserved (`interactive-mode.js:2381-2455`; [IM]). `getEditorComponent()` returns the currently configured factory, enabling composition (`docs/extensions.md:2992-2998,3157-3171`; [DX]). Last setter wins; the previous extension gets no replacement notification.

## §6 pi-tui key normalization exports

Exports: `matchesKey(data:string,keyId:KeyId):boolean`, `parseKey(data:string):string|undefined`, `decodeKittyPrintable`, key-release/repeat helpers, `Key`, Kitty-state functions (`TUI/dist/index.js:28-29`; `TUI/dist/keys.d.ts:142-172`; [KI], [K]). **There is no `parseKeybind` export or implementation in installed pi-tui 1.7.0**; internal `parseKeyId` parses key IDs, while public `parseKey` parses raw input (`keys.js:672-691,1079-1119`; [K]). Canonical names: `escape`/`esc`, `enter`/`return`, `tab`, `space`, `backspace`, `delete`, arrows/navigation, F1–F12, letters/digits/symbols; modifiers `ctrl`/`shift`/`alt`/`super` (`keys.d.ts:31-38`; [K]). `matchesKey(data,"enter")` accepts both CR and LF only in legacy mode, not Kitty mode (`keys.js:799-809`; [K]).

## §7 Paste behavior

Markers are `ESC[200~`/`ESC[201~`; the terminal enables paste with `ESC[?2004h` (`TUI/dist/terminal.js:132-134`; `TUI/dist/stdin-buffer.js:23-24`; [TE], [SB]). Paste is buffered, normalized (CRLF/CR→LF, tabs→four spaces), filtered/inserted, and pasted newlines do not submit (`TUI/dist/components/editor.js:573-598,933-949,1033-1055`; [E]). Unbracketed multiline input is split: LF inserts a newline and CR can submit; it is not one plain-text event (`stdin-buffer.js:237-240`; `editor.js:697-726`; [SB], [E]).

## §8 Implications for a staging recognizer

* Use `onTerminalInput`; return `{consume:true}` for every accepted staged key. `onExtensionShortcut` is early but inside the editor, while terminal listeners are earlier.
* Arm only on exact `data==="/"` with empty text, cursor `(0,0)`, closed autocomplete and desired editor mode; check agent `ctx.isIdle()` separately.
* Accept only exact one-character literals in the two commands; under Kitty also accept `decodePrintableKey(data)` only if it returns that same character. Never treat an arbitrary multi-character chunk as typing.
* Confirm with `data==="\r"` or `matchesKey(data,"enter") && data!=="\n"` (SS3/keypad/Kitty). Never confirm bare LF: it inserts a newline.
* Treat bare `data==="\n"`, `data==="\x1b\r"`, Shift+Enter and other newline bindings as deviation/newline, never confirmation.
* On `matchesKey(data,"backspace")` (`"\x7f"`, legacy `"\x08"`, protocols), cancel rather than forwarding deletion into the pinned draft.
* Tab, Escape, arrows/page/history, Ctrl+G, clipboard chords and app bindings are deviations: cancel without firing.
* Paste markers/events, control sequences, key releases and unrecognized multi-character data are deviations; never split them in the recognizer.
* Require exact staged `/voice-stop` or `/voice-cancel`; matching is case-sensitive and hyphens are valid.
* Invoke the recognized action directly; do not manufacture editor input or rely on post-dispatch clearing.
* For cursor/mode visibility, compose the prior editor factory and reinstall on session setup; replacement is unannounced, and paste/selection state is not public.

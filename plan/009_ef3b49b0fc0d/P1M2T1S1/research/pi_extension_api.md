# Pi v1.7.0 editor/extension API — Brief A (P1M2T1S1-A)

## Executive summary (facts and inference separated)

**FACT:** The installed API is `EditorFactory`, not `EditorComponentFactory`; `EditorComponent`, not `CustomEditorProps`; `pi.registerShortcut()`, not `ctx.keybindings.register()`; and mouse types are named `TuiMouseEvent`/`TuiMouseEventResult`. Searches found no `KeybindingContext`, `when` expression API, `ctx.ui.alert()`, `overrideSubmissions`, public `Editor.setFocus()`, public `Editor.snapshot()`, `onPaste`, or `onExternalEditor` in this installation. `setEditorComponent()` returns `void`.

**FACT:** Pi invokes the configured factory, then overwrites the returned component's `onSubmit` and `onChange` with the default editor's current callbacks, transfers text/appearance/autocomplete, and duck-type copies `CustomEditor` app handlers. This preserves the app's hooked callbacks automatically, but can overwrite callbacks installed by a previous factory. A wrapper that must preserve *both* needs explicit composition/interposition (see gotchas below).

**INFERENCE:** Use one action dispatcher for `/start`, `/stop`, `/cancel`, shortcuts, and pointer handling. Gate installation and every action with `ctx.mode === "tui"` (stronger than `ctx.hasUI`, which is also true in RPC). A custom `CustomEditor` subclass can render a pointer affordance and handle its click without calling `setText()` or `onSubmit`; test `getText().length > 0` (or `.trim().length > 0` if whitespace should not count). Extensions cannot request terminal mouse mode through `ctx.ui`; fullscreen TUI enables it by default.

All quotations below are verbatim. Paths are relative to the installed package root unless absolute. Line ranges are inclusive.


## 1. `docs/extensions.md`: UI, commands, shortcuts, events, and mode guards


### Context mode and `hasUI`

`docs/extensions.md:1161`-1178

````text
<a id="use-extension-context"></a>

## ExtensionContext

All handlers receive `ctx: ExtensionContext`. Tool `execute()` receives `ExtensionToolContext`, which adds `ctx.tools` and `ctx.executeTool()` (see [Calling Other Tools](#calling-other-tools)). Command handlers receive [`ExtensionCommandContext`](#extensioncommandcontext).

### ctx.ui

UI methods for user interaction. See [Custom UI](#custom-ui) for full details.

### ctx.mode

Current run mode: `"tui"`, `"rpc"`, `"json"`, or `"print"`. Use `ctx.mode === "tui"` to guard terminal-only features such as `custom()`, component factories, terminal input, and direct TUI rendering.

### ctx.hasUI

`true` in TUI and RPC modes. `false` in print mode (`-p`) and JSON mode. Use this to guard dialog methods (`select`, `confirm`, `input`, `editor`) and fire-and-forget methods (`notify`, `setStatus`, `setWidget`, `setTitle`, `setEditorText`) that work in both TUI and RPC modes. In RPC mode, some TUI-specific methods are no-ops or return defaults (see [RPC Extension UI](rpc-extension-ui.md)).

````


### `registerCommand` and duplicate-name behavior

`docs/extensions.md:1737`-1770

````text
### pi.registerCommand(name, options)

Register a command.

If multiple extensions register the same command name, Pi keeps them all and assigns numeric invocation suffixes in load order, for example `/review:1` and `/review:2`.

```typescript
pi.registerCommand("stats", {
  description: "Show session statistics",
  handler: async (args, ctx) => {
    const count = ctx.sessionManager.getEntries().length;
    ctx.ui.notify(`${count} entries`, "info");
  }
});
```

Optional: add argument auto-completion for `/command ...`. `getArgumentCompletions` can also return a `Promise`:

```typescript
import type { AutocompleteItem } from "@earendil-works/pi-tui";

pi.registerCommand("deploy", {
  description: "Deploy to an environment",
  getArgumentCompletions: (prefix: string): AutocompleteItem[] | null => {
    const envs = ["dev", "staging", "prod"];
    const items = envs.map((e) => ({ value: e, label: e }));
    const filtered = items.filter((i) => i.value.startsWith(prefix));
    return filtered.length > 0 ? filtered : null;
  },
  handler: async (args, ctx) => {
    ctx.ui.notify(`Deploying: ${args}`, "info");
  },
});
```
````


### Shortcut registration

`docs/extensions.md:1865`-1878

````text
### pi.registerShortcut(shortcut, options)

Register a keyboard shortcut. See [keybindings.md](keybindings.md) for the shortcut format and built-in keybindings.

```typescript
pi.registerShortcut("ctrl+shift+p", {
  description: "Toggle plan mode",
  handler: async (ctx) => {
    ctx.ui.notify("Toggled!");
  },
});
```

### pi.registerFlag(name, options)
````


### `session_start`

`docs/extensions.md:473`-483

````text
#### session_start

Fired when a session is started, loaded, or reloaded.

```typescript
pi.on("session_start", async (event, ctx) => {
  // event.reason - "startup" | "reload" | "new" | "resume" | "fork"
  // event.previousSessionFile - present for "new", "resume", and "fork"
  ctx.ui.notify(`Session: ${ctx.sessionManager.getSessionFile() ?? "ephemeral"}`, "info");
});
```
````


### `session_shutdown` and `before_agent_start`

`docs/extensions.md:601`-633

````text
#### session_shutdown

Fired before a started session runtime is torn down. Use this to clean up resources opened from `session_start` or other session-scoped hooks.

```typescript
pi.on("session_shutdown", async (event, ctx) => {
  // event.reason - "quit" | "reload" | "new" | "resume" | "fork"
  // event.targetSessionFile - destination session for session replacement flows
  // Cleanup, save state, etc.
});
```

### Agent Events

#### before_agent_start

Fired before a run starts, after input handling and expansion. Can inject a message and/or modify the system prompt.

`event.messageType` says what started the run: `"user"` for a prompt or `pi.sendUserMessage()`, with `prompt` and `images`; `"custom"` for `pi.sendMessage(..., { triggerTurn: true })` while idle, with the starting `message` and no `prompt`.

```typescript
pi.on("before_agent_start", async (event, ctx) => {
  // event.messageType - "user" | "custom"
  // event.prompt, event.images - user's prompt text and images (messageType "user")
  // event.message - the custom message that starts the run (messageType "custom")
  // event.systemPrompt - current chained system prompt for this handler
  //   (includes changes from earlier before_agent_start handlers)
  // event.systemPromptOptions - structured options used to build the system prompt
  //   .customPrompt - exact prompt prefix from --system-prompt, SYSTEM.md, or custom templates
  //   .forceSystemPrompt - optional exact replacement for the complete prompt
  //   .selectedTools - tools currently active in the prompt
  //   .hiddenTools - selected tools whose declarations requests leave out
  //   .toolSnippets - one-line descriptions for each tool
````


### `input` processing and results

`docs/extensions.md:1110`-1160

````text
### Input Events

#### input

Fired when user input is received, after extension commands are checked but before skill and template expansion. The event sees the raw input text, so `/skill:foo` and `/template` are not yet expanded.

**Processing order:**
1. Extension commands (`/cmd`) checked first - if found, handler runs and input event is skipped. Messages from `pi.sendUserMessage()` are checked only with `expandPromptTemplates: true`.
2. `input` event fires - can intercept, transform, or handle
3. If not handled: skill commands (`/skill:name`) expanded to skill content
4. If not handled: prompt templates (`/template`) expanded to template content
5. Agent processing begins (`before_agent_start`, etc.)

```typescript
pi.on("input", async (event, ctx) => {
  // event.text - raw input (before skill/template expansion)
  // event.images - attached images, if any
  // event.source - "interactive" (typed), "rpc" (API), or "extension" (via sendUserMessage)
  // event.streamingBehavior - "steer" | "followUp" | undefined
  //   undefined when idle, "steer" for mid-stream interrupts,
  //   "followUp" for messages queued until the agent finishes

  // Transform: rewrite input before expansion
  if (event.text.startsWith("?quick "))
    return { action: "transform", text: `Respond briefly: ${event.text.slice(7)}` };

  // Handle: respond without LLM (extension shows its own feedback)
  if (event.text === "ping") {
    ctx.ui.notify("pong", "info");
    return { action: "handled" };
  }

  // Route by source: skip processing for extension-injected messages
  if (event.source === "extension") return { action: "continue" };

  // Intercept skill commands before expansion
  if (event.text.startsWith("/skill:")) {
    // Could transform, block, or let pass through
  }

  return { action: "continue" };  // Default: pass through to expansion
});
```

**Results:**
- `continue` - pass through unchanged (default if handler returns nothing)
- `transform` - modify text/images, then continue to expansion
- `handled` - skip agent entirely (first handler to return this wins)

Transforms chain across handlers. See [input-transform.ts](../examples/extensions/input-transform.ts) and [input-transform-streaming.ts](../examples/extensions/input-transform-streaming.ts) for `streamingBehavior`-aware routing.

````


### Status, widgets, footer/header, notifications and editor wrapping

`docs/extensions.md:2821`-2838

````text
### Dialogs

```typescript
// Select from options
const choice = await ctx.ui.select("Pick one:", ["A", "B", "C"]);

// Confirm dialog
const ok = await ctx.ui.confirm("Delete?", "This cannot be undone");

// Text input
const name = await ctx.ui.input("Name:", "placeholder");

// Multi-line editor
const text = await ctx.ui.editor("Edit:", "prefilled text");

// Notification (non-blocking)
ctx.ui.notify("Done!", "info");  // "info" | "warning" | "error"
```
````


### Widgets/status/footer/editor factories

`docs/extensions.md:2903`-3002

````text
```typescript
// Status in footer (persistent until cleared)
ctx.ui.setStatus("my-ext", "Processing...");
ctx.ui.setStatus("my-ext", undefined);  // Clear

// Working loader (shown during streaming)
ctx.ui.setWorkingMessage("Thinking deeply...");
ctx.ui.setWorkingMessage();  // Restore default
ctx.ui.setWorkingVisible(false);  // Hide the built-in working loader row entirely
ctx.ui.setWorkingVisible(true);   // Show the built-in working loader row

// Working indicator (shown during streaming)
ctx.ui.setWorkingIndicator({ frames: [ctx.ui.theme.fg("accent", "●")] });  // Static dot
ctx.ui.setWorkingIndicator({
  frames: [
    ctx.ui.theme.fg("dim", "·"),
    ctx.ui.theme.fg("muted", "•"),
    ctx.ui.theme.fg("accent", "●"),
    ctx.ui.theme.fg("muted", "•"),
  ],
  intervalMs: 120,
});
ctx.ui.setWorkingIndicator({ frames: [] });  // Hide indicator
ctx.ui.setWorkingIndicator();  // Restore default spinner

// Widget above editor (default)
ctx.ui.setWidget("my-widget", ["Line 1", "Line 2"]);
// Widget below editor
ctx.ui.setWidget("my-widget", ["Line 1", "Line 2"], { placement: "belowEditor" });
ctx.ui.setWidget("my-widget", (tui, theme) => new Text(theme.fg("accent", "Custom"), 0, 0));
ctx.ui.setWidget("my-widget", undefined);  // Clear

// Custom footer (replaces built-in footer entirely)
// footerData provides the git branch and extension statuses from setStatus()
ctx.ui.setFooter((tui, theme, footerData) => ({
  render(width) { return [theme.fg("dim", "Custom footer")]; },
  invalidate() {},
}));
ctx.ui.setFooter(undefined);  // Restore built-in footer

// Custom header shown at startup above the chat
ctx.ui.setHeader((tui, theme) => new Text(theme.fg("accent", "my-project"), 0, 0));
ctx.ui.setHeader(undefined);  // Restore built-in header

// Label shown for hidden thinking blocks
ctx.ui.setHiddenThinkingLabel("Reasoning...");
ctx.ui.setHiddenThinkingLabel();  // Restore default

// Raw terminal input (interactive mode only); return { consume: true } to swallow it
const unsubscribe = ctx.ui.onTerminalInput((data) => undefined);

// Terminal title
ctx.ui.setTitle("pi - my-project");

// Editor text
ctx.ui.setEditorText("Prefill text");
const current = ctx.ui.getEditorText();

// Paste into editor (triggers paste handling, including collapse for large content)
ctx.ui.pasteToEditor("pasted content");

// Stack custom autocomplete behavior on top of the built-in provider
ctx.ui.addAutocompleteProvider((current) => ({
  triggerCharacters: ["#"],
  async getSuggestions(lines, line, col, options) {
    const beforeCursor = (lines[line] ?? "").slice(0, col);
    const match = beforeCursor.match(/(?:^|[ \t])#([^\s#]*)$/);
    if (!match) {
      return current.getSuggestions(lines, line, col, options);
    }

    return {
      prefix: `#${match[1] ?? ""}`,
      items: [{ value: "#2983", label: "#2983", description: "Extension API for autocomplete" }],
    };
  },
  applyCompletion(lines, line, col, item, prefix) {
    return current.applyCompletion(lines, line, col, item, prefix);
  },
  shouldTriggerFileCompletion(lines, line, col) {
    return current.shouldTriggerFileCompletion?.(lines, line, col) ?? true;
  },
}));

// Tool output expansion
const wasExpanded = ctx.ui.getToolsExpanded();
ctx.ui.setToolsExpanded(true);
ctx.ui.setToolsExpanded(wasExpanded);

// Custom editor (vim mode, emacs mode, etc.)
ctx.ui.setEditorComponent((tui, theme, keybindings) => new VimEditor(tui, theme, keybindings));
const currentEditor = ctx.ui.getEditorComponent();
ctx.ui.setEditorComponent((tui, theme, keybindings) =>
  new WrappedEditor(tui, theme, keybindings, currentEditor?.(tui, theme, keybindings))
);
ctx.ui.setEditorComponent(undefined);  // Restore default editor

// Theme management (see themes.md for creating themes)
const themes = ctx.ui.getAllThemes();  // [{ name: "dark", path: "/..." | undefined }, ...]
const lightTheme = ctx.ui.getTheme("light");  // Load without switching
````


**Absence/contradiction note (FACT):** the brief's requested `ctx.keybindings` registration/when-expression/conflict documentation and `ctx.ui.alert()` do not exist in this v1.7.0 file/API. Actual registration and conflict behavior are quoted in item 2 and below. `setEditorComponent` has no restored-factory return value: its declared return is `void`; restoration is done by passing `undefined`. The documentation explicitly wraps the previous factory, but the shipped editor examples instead replace it by subclassing `CustomEditor` (item 7).


### Editor-widget placement example

`examples/extensions/widget-placement.ts:1`-8

````text
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function widgetPlacementExtension(pi: ExtensionAPI) {
	pi.on("session_start", (_event, ctx) => {
		if (!ctx.hasUI) return;
		ctx.ui.setWidget("widget-above", ["Above editor widget"]);
		ctx.ui.setWidget("widget-below", ["Below editor widget"], { placement: "belowEditor" });
	});
````


### Actual shortcut conflict rules (implementation)

`dist/core/extensions/runner.js:7`-49

````text
// Extension shortcuts compete with canonical keybinding ids from keybindings.json.
// Only editor-global shortcuts are reserved here. Picker-specific bindings are not.
const RESERVED_KEYBINDINGS_FOR_EXTENSION_CONFLICTS = [
    "app.interrupt",
    "app.clear",
    "app.exit",
    "app.suspend",
    "app.thinking.cycle",
    "app.model.cycleForward",
    "app.model.cycleBackward",
    "app.model.select",
    "app.tools.expand",
    "app.thinking.toggle",
    "app.editor.external",
    "app.message.copy",
    "app.message.followUp",
    "tui.input.submit",
    "tui.select.confirm",
    "tui.select.cancel",
    "tui.input.copy",
    "tui.editor.deleteToLineEnd",
];
const buildBuiltinKeybindings = (resolvedKeybindings) => {
    const builtinKeybindings = {};
    for (const [keybinding, keys] of Object.entries(resolvedKeybindings)) {
        if (keys === undefined)
            continue;
        const keyList = Array.isArray(keys) ? keys : [keys];
        const restrictOverride = RESERVED_KEYBINDINGS_FOR_EXTENSION_CONFLICTS.includes(keybinding);
        for (const key of keyList) {
            const normalizedKey = key.toLowerCase();
            // If multiple actions bind the same key, the reserved action wins so extensions
            // remain blocked by reserved shortcuts regardless of iteration order.
            const existing = builtinKeybindings[normalizedKey];
            if (existing?.restrictOverride && !restrictOverride)
                continue;
            builtinKeybindings[normalizedKey] = {
                keybinding,
                restrictOverride,
            };
        }
    }
    return builtinKeybindings;
````


### Shortcut precedence and diagnostics (implementation)

`dist/core/extensions/runner.js:455`-483

````text
    getShortcuts(resolvedKeybindings) {
        this.shortcutDiagnostics = [];
        const builtinKeybindings = buildBuiltinKeybindings(resolvedKeybindings);
        const extensionShortcuts = new Map();
        const addDiagnostic = (message, extensionPath) => {
            this.shortcutDiagnostics.push({ type: "warning", message, path: extensionPath });
            if (!this.hasUI()) {
                console.warn(message);
            }
        };
        for (const ext of this.extensions) {
            for (const [key, shortcut] of ext.shortcuts) {
                const normalizedKey = key.toLowerCase();
                const builtInKeybinding = builtinKeybindings[normalizedKey];
                if (builtInKeybinding?.restrictOverride === true) {
                    addDiagnostic(`Extension shortcut '${key}' from ${shortcut.extensionPath} conflicts with built-in shortcut. Skipping.`, shortcut.extensionPath);
                    continue;
                }
                if (builtInKeybinding?.restrictOverride === false) {
                    addDiagnostic(`Extension shortcut conflict: '${key}' is built-in shortcut for ${builtInKeybinding.keybinding} and ${shortcut.extensionPath}. Using ${shortcut.extensionPath}.`, shortcut.extensionPath);
                }
                const existingExtensionShortcut = extensionShortcuts.get(normalizedKey);
                if (existingExtensionShortcut) {
                    addDiagnostic(`Extension shortcut conflict: '${key}' registered by both ${existingExtensionShortcut.extensionPath} and ${shortcut.extensionPath}. Using ${shortcut.extensionPath}.`, shortcut.extensionPath);
                }
                extensionShortcuts.set(normalizedKey, shortcut);
            }
        }
        return extensionShortcuts;
````


## 2. Public declaration signatures


### Editor factory and complete core UI signatures

`dist/core/extensions/types.d.ts:50`-203

````text
}
/** Placement for extension widgets. */
export type WidgetPlacement = "aboveEditor" | "belowEditor";
/** Options for extension widgets. */
export interface ExtensionWidgetOptions {
    /** Where the widget is rendered. Defaults to "aboveEditor". */
    placement?: WidgetPlacement;
}
/** Raw terminal input listener for extensions. */
export type TerminalInputHandler = (data: string) => {
    consume?: boolean;
    data?: string;
} | undefined;
/** Working indicator configuration for the interactive streaming loader. */
export interface WorkingIndicatorOptions {
    /** Animation frames. Use an empty array to hide the indicator entirely. Custom frames are rendered verbatim. */
    frames?: string[];
    /** Frame interval in milliseconds for animated indicators. */
    intervalMs?: number;
}
/** Wrap the current autocomplete provider with additional behavior. */
export type AutocompleteProviderFactory = (current: AutocompleteProvider) => AutocompleteProvider;
export type EditorFactory = (tui: TUI, theme: EditorTheme, keybindings: KeybindingsManager) => EditorComponent;
/**
 * Formats the host's configured keybindings for display.
 * Extensions should use these instead of importing `keyText`/`keyHint`: an import may resolve to another copy of
 * pi-coding-agent, which does not see the host's keybindings.
 */
export interface KeybindingHints {
    /** Configured keys for a keybinding id, for example `"ctrl+o"`. Empty when the id has no keys. */
    keyText(keybinding: Keybinding): string;
    /** Configured keys followed by a description, styled as a hint, for example `"ctrl+o to expand"`. */
    keyHint(keybinding: Keybinding, description: string): string;
}
/**
 * UI context for extensions to request interactive UI.
 * Each mode (interactive, RPC, print) provides its own implementation.
 */
export interface ExtensionUIContext {
    /** Show a selector and return the user's choice. */
    select(title: string, options: string[], opts?: ExtensionUIDialogOptions): Promise<string | undefined>;
    /** Show a confirmation dialog. */
    confirm(title: string, message: string, opts?: ExtensionUIDialogOptions): Promise<boolean>;
    /** Show a text input dialog. */
    input(title: string, placeholder?: string, opts?: ExtensionUIDialogOptions): Promise<string | undefined>;
    /** Show a notification to the user. */
    notify(message: string, type?: "info" | "warning" | "error"): void;
    /** Listen to raw terminal input (interactive mode only). Returns an unsubscribe function. */
    onTerminalInput(handler: TerminalInputHandler): () => void;
    /** Set status text in the footer/status bar. Pass undefined to clear. */
    setStatus(key: string, text: string | undefined): void;
    /** Set the working/loading message shown during streaming. Call with no argument to restore default. */
    setWorkingMessage(message?: string): void;
    /** Show or hide the built-in interactive working loader row during streaming. */
    setWorkingVisible(visible: boolean): void;
    /**
     * Configure the interactive working indicator shown during streaming.
     *
     * - Omit the argument to restore the default animated spinner.
     * - Use `frames: ["●"]` for a static indicator.
     * - Use `frames: []` to hide the indicator entirely.
     * - Custom frames are rendered as provided, so extensions must add their own colors.
     */
    setWorkingIndicator(options?: WorkingIndicatorOptions): void;
    /** Set the label shown for hidden thinking blocks. Call with no argument to restore default. */
    setHiddenThinkingLabel(label?: string): void;
    /** Set a widget to display above or below the editor. Accepts string array or component factory. */
    setWidget(key: string, content: string[] | undefined, options?: ExtensionWidgetOptions): void;
    setWidget(key: string, content: ((tui: TUI, theme: Theme) => Component & {
        dispose?(): void;
    }) | undefined, options?: ExtensionWidgetOptions): void;
    /** Set a custom footer component, or undefined to restore the built-in footer.
     *
     * The factory receives a FooterDataProvider for data not otherwise accessible:
     * git branch and extension statuses from setStatus(). Context usage is on
     * ctx.getContextUsage(), token stats on ctx.sessionManager.getEntries(), model info on ctx.model.
     */
    setFooter(factory: ((tui: TUI, theme: Theme, footerData: ReadonlyFooterDataProvider) => Component & {
        dispose?(): void;
    }) | undefined): void;
    /** Set a custom header component (shown at startup, above chat), or undefined to restore the built-in header. */
    setHeader(factory: ((tui: TUI, theme: Theme) => Component & {
        dispose?(): void;
    }) | undefined): void;
    /** Set the terminal window/tab title. */
    setTitle(title: string): void;
    /** Show a custom component with keyboard focus. */
    custom<T>(factory: (tui: TUI, theme: Theme, keybindings: KeybindingsManager, done: (result: T) => void) => (Component & {
        dispose?(): void;
    }) | Promise<Component & {
        dispose?(): void;
    }>, options?: {
        overlay?: boolean;
        /** Overlay positioning/sizing options. Can be static or a function for dynamic updates. */
        overlayOptions?: OverlayOptions | (() => OverlayOptions);
        /** Called with the overlay handle after the overlay is shown. Use to control visibility. */
        onHandle?: (handle: OverlayHandle) => void;
        /**
         * Report pi as blocked on user input (OSC 7501 program status) while this component waits for input.
         * Inline components report it while visible. Overlays report it until `done()` is called, also while
         * hidden with `setHidden()`.
         */
        blocked?: {
            kind: NonNullable<ProgramStatus["kind"]>;
            message: string;
        };
    }): Promise<T>;
    /** Paste text into the editor, triggering paste handling (collapse for large content). */
    pasteToEditor(text: string): void;
    /** Set the text in the core input editor. */
    setEditorText(text: string): void;
    /** Get the current text from the core input editor. */
    getEditorText(): string;
    /** Show a multi-line editor for text editing. */
    editor(title: string, prefill?: string): Promise<string | undefined>;
    /** Stack additional autocomplete behavior on top of the built-in provider. */
    addAutocompleteProvider(factory: AutocompleteProviderFactory): void;
    /**
     * Set a custom editor component via factory function.
     * Pass undefined to restore the default editor.
     *
     * The factory receives:
     * - `theme`: EditorTheme for styling borders and autocomplete
     * - `keybindings`: KeybindingsManager for app-level keybindings
     *
     * For full app keybinding support (escape, ctrl+d, model switching, etc.),
     * extend `CustomEditor` from `@earendil-works/pi-coding-agent` and call
     * `super.handleInput(data)` for keys you don't handle.
     *
     * @example
     * ```ts
     * import { CustomEditor } from "@earendil-works/pi-coding-agent";
     *
     * class VimEditor extends CustomEditor {
     *   private mode: "normal" | "insert" = "insert";
     *
     *   handleInput(data: string): void {
     *     if (this.mode === "normal") {
     *       // Handle vim normal mode keys...
     *       if (data === "i") { this.mode = "insert"; return; }
     *     }
     *     super.handleInput(data);  // App keybindings + text editing
     *   }
     * }
     *
     * ctx.ui.setEditorComponent((tui, theme, keybindings) =>
     *   new VimEditor(tui, theme, keybindings)
     * );
     * ```
     */
    setEditorComponent(factory: EditorFactory | undefined): void;
    /** Get the currently configured custom editor factory, or undefined when using the default editor. */
    getEditorComponent(): EditorFactory | undefined;
    /** Get the current theme for styling. */
````


### Mode and `hasUI` declarations

`dist/core/extensions/types.d.ts:233`-253

````text
}
/**
 * Context passed to extension event handlers.
 */
export type ExtensionMode = "tui" | "rpc" | "json" | "print";
export interface ExtensionContext {
    /** UI methods for user interaction */
    ui: ExtensionUIContext;
    /** Current run mode. Use "tui" to guard terminal-only UI such as custom components. */
    mode: ExtensionMode;
    /** Whether dialog-capable UI is available (true in TUI and RPC modes) */
    hasUI: boolean;
    /** Current working directory */
    cwd: string;
    /** Session manager (read-only) */
    sessionManager: ReadonlySessionManager;
    /** Model registry for API key resolution */
    modelRegistry: ModelRegistry;
    /** Current model (may be undefined) */
    model: Model<any> | undefined;
    /** Models scoped to this session (resolved from `--models` /
````


### Command registration type

`dist/core/extensions/types.d.ts:1221`-1241

````text
export interface RegisteredCommand {
    name: string;
    sourceInfo: SourceInfo;
    description?: string;
    getArgumentCompletions?: (argumentPrefix: string) => AutocompleteItem[] | null | Promise<AutocompleteItem[] | null>;
    handler: (args: string, ctx: ExtensionCommandContext) => Promise<void>;
}
export interface ResolvedCommand extends RegisteredCommand {
    invocationName: string;
}
/** Handler function type for events */
export type ExtensionHandler<E, R = undefined> = (event: E, ctx: ExtensionContext) => Promise<R | void> | R | void;
/**
 * ExtensionAPI passed to extension factory functions.
 */
export interface ExtensionAPI {
    on(event: "project_trust", handler: ProjectTrustHandler): () => void;
    on(event: "resources_discover", handler: ExtensionHandler<ResourcesDiscoverEvent, ResourcesDiscoverResult>): () => void;
    on(event: "session_start", handler: ExtensionHandler<SessionStartEvent>): () => void;
    on(event: "session_info_changed", handler: ExtensionHandler<SessionInfoChangedEvent>): () => void;
    on(event: "session_before_switch", handler: ExtensionHandler<SessionBeforeSwitchEvent, SessionBeforeSwitchResult>): () => void;
````


### Extension API command and shortcut registration

`dist/core/extensions/types.d.ts:1274`-1287

````text
    on(event: "tool_call", handler: ExtensionHandler<ToolCallEvent, ToolCallEventResult>): () => void;
    on(event: "tool_result", handler: ExtensionHandler<ToolResultEvent, ToolResultEventResult>): () => void;
    on(event: "user_bash", handler: ExtensionHandler<UserBashEvent, UserBashEventResult>): () => void;
    on(event: "input", handler: ExtensionHandler<InputEvent, InputEventResult>): () => void;
    /** Register a tool that the LLM can call. */
    registerTool<TParams extends TSchema = TSchema, TDetails = unknown, TState = any>(tool: ToolDefinition<TParams, TDetails, TState>): void;
    /** Register a custom command. */
    registerCommand(name: string, options: Omit<RegisteredCommand, "name" | "sourceInfo">): void;
    /** Register a keyboard shortcut. */
    registerShortcut(shortcut: KeyId, options: {
        description?: string;
        handler: (ctx: ExtensionContext) => Promise<void> | void;
    }): void;
    /** Register a CLI flag. */
````


### `InputEvent`

`dist/core/extensions/types.d.ts:932`-952

````text
    /** Current working directory */
    cwd: string;
}
/** Source of user input */
export type InputSource = "interactive" | "rpc" | "extension";
/** Fired when user input is received, before agent processing */
export interface InputEvent {
    type: "input";
    /** The input text */
    text: string;
    /** Attached images, if any */
    images?: ImageContent[];
    /** Where the input came from */
    source: InputSource;
    /** How the input will be delivered during streaming, or undefined when idle */
    streamingBehavior?: "steer" | "followUp";
}
/** Result from input event handler */
export type InputEventResult = {
    action: "continue";
} | {
````


### Editor component interface

`node_modules/@earendil-works/pi-tui/dist/editor-component.d.ts:1`-36

````text
import type { AutocompleteProvider } from "./autocomplete.ts";
import type { Component } from "./tui.ts";
/**
 * Interface for custom editor components.
 *
 * This allows extensions to provide their own editor implementation
 * (e.g., vim mode, emacs mode, custom keybindings) while maintaining
 * compatibility with the core application.
 */
export interface EditorComponent extends Component {
    /** Get the current text content */
    getText(): string;
    /** Set the text content */
    setText(text: string): void;
    /** Handle raw terminal input (key presses, paste sequences, etc.) */
    handleInput(data: string): void;
    /** Called when user submits (e.g., Enter key) */
    onSubmit?: (text: string) => void;
    /** Called when text changes */
    onChange?: (text: string) => void;
    /** Add text to history for up/down navigation */
    addToHistory?(text: string): void;
    /** Insert text at current cursor position */
    insertTextAtCursor?(text: string): void;
    /**
     * Get text with any markers expanded (e.g., paste markers).
     * Falls back to getText() if not implemented.
     */
    getExpandedText?(): string;
    /** Set the autocomplete provider */
    setAutocompleteProvider?(provider: AutocompleteProvider): void;
    /** Border color function */
    borderColor?: (str: string) => string;
    /** Set horizontal padding */
    setPaddingX?(padding: number): void;
    /** Set max visible items in autocomplete dropdown */
````


### Mouse event, result, and component contracts

`node_modules/@earendil-works/pi-tui/dist/tui.d.ts:10`-91

````text
export type TuiMouseEventType = "press" | "release" | "move" | "drag" | "click" | "wheel";
export type TuiMouseButton = "left" | "middle" | "right" | "none";
/** Normalized cell-based mouse event. Coordinates are zero-based. */
export interface TuiMouseEvent {
    type: TuiMouseEventType;
    button: TuiMouseButton;
    /** Coordinates local to the receiving component. */
    x: number;
    y: number;
    /** Absolute terminal coordinates. */
    screenX: number;
    screenY: number;
    /** Current component bounds. */
    width: number;
    height: number;
    shift: boolean;
    alt: boolean;
    ctrl: boolean;
    /** Logical lines. Negative values scroll up. */
    wheelDelta?: number;
    /** Consecutive click count when type is click. */
    clickCount?: number;
}
export interface TuiMouseEventResult {
    /** Stop propagation and suppress renderer-level fallback behavior. */
    handled?: boolean;
    /** Route subsequent drag/release events to this component. Implies handled. */
    capture?: boolean;
    /** Give keyboard focus to this component. Implies handled. */
    focus?: boolean;
    /**
     * Explicitly request or suppress a render. Move and release default to false;
     * press, click, drag, and wheel default to true.
     */
    render?: boolean;
}
/** Internal target metadata used by containers and alternate-screen dispatch. */
export interface TuiMouseDispatchTarget {
    component: Component;
    originX: number;
    originY: number;
    width: number;
    height: number;
}
/** Result of dispatching to a concrete component. */
export interface TuiMouseDispatchResult extends TuiMouseEventResult {
    handled: true;
    target: TuiMouseDispatchTarget;
    /** Keyboard focus target, which may be a delegating parent container. */
    focusTarget?: Component;
}
/**
 * Dispatch an event to a component and retain the exact target and coordinate
 * transform. Containers use this when forwarding events to nested children.
 */
export declare function dispatchMouseEvent(component: Component, event: TuiMouseEvent): TuiMouseDispatchResult | undefined;
/** Recreate local coordinates for a previously dispatched mouse target. */
export declare function retargetMouseEvent(event: TuiMouseEvent, target: TuiMouseDispatchTarget): TuiMouseEvent;
export interface Component {
    /**
     * Render the component to lines for the given viewport width
     * @param width - Current viewport width
     * @returns Lines to draw. Components may return a cached array: callers must not modify it.
     */
    render(width: number): readonly string[];
    /** Optional handler for keyboard input when component has focus. */
    handleInput?(data: string): void;
    /** Optional normalized mouse handler. */
    handleMouse?(event: TuiMouseEvent): TuiMouseEventResult | undefined;
    /**
     * If true, component receives key release events (Kitty protocol).
     * Default is false - release events are filtered out.
     */
    wantsKeyRelease?: boolean;
    /**
     * If true while focused, fullscreen viewport keys (`tui.altScreen.*` scrolling and prompt jumps) go to this
     * component instead of scrolling the transcript, as they do for a focused overlay. Default is false.
     */
    capturesViewportInput?: boolean;
    /**
     * Invalidate any cached rendering state.
     * Called when theme changes or when component needs to re-render from scratch.
````


### MouseRegion public API

`node_modules/@earendil-works/pi-tui/dist/components/mouse-region.d.ts:1`-11

````text
import { type Component, type TuiMouseDispatchResult, type TuiMouseEvent, type TuiMouseEventResult } from "../tui.ts";
export type MouseRegionHandler = (event: TuiMouseEvent) => TuiMouseEventResult | undefined;
/** Adds mouse handling to an existing component without changing its rendering. */
export declare class MouseRegion implements Component {
    private readonly child;
    private readonly onMouse;
    constructor(child: Component, onMouse: MouseRegionHandler);
    render(width: number): readonly string[];
    handleMouse(event: TuiMouseEvent): TuiMouseDispatchResult | TuiMouseEventResult | undefined;
    invalidate(): void;
}
````


**Name discrepancies (FACT):** `EditorComponentFactory`, `CustomEditorProps`, `KeybindingContext`, when-expressions, `ctx.keybindings.register`, and a core-extension `MouseEvent` export were not found. The exact replacements are quoted above. `MouseRegion` and `TuiMouseEvent` are exported by `@earendil-works/pi-tui` (`node_modules/@earendil-works/pi-tui/dist/index.d.ts:12,33`).


## 3. Interactive-mode construction, callback rewiring, external editor, and shutdown


### UI getter/setter wiring

`dist/modes/interactive/interactive-mode.js:2255`-2261

````text
            addAutocompleteProvider: (factory) => {
                this.autocompleteProviderWrappers.push(factory);
                this.setupAutocompleteProvider();
            },
            setEditorComponent: (factory) => this.setCustomEditorComponent(factory),
            getEditorComponent: () => this.editorComponentFactory,
            get theme() {
````


### Factory invocation and post-factory rewiring sequence

`dist/modes/interactive/interactive-mode.js:2381`-2456

````text
    /**
     * Set a custom editor component from an extension.
     * Pass undefined to restore the default editor.
     */
    setCustomEditorComponent(factory) {
        this.editorComponentFactory = factory;
        // Save text from current editor before switching
        const currentText = this.editor.getExpandedText?.() ?? this.editor.getText();
        // An open extension dialog keeps the editor slot; the new editor is shown when the last dialog closes.
        const dialogOpen = this.extensionDialogs.length > 0;
        if (!dialogOpen) {
            this.disposeActiveSelector();
            this.editorContainer.clear();
        }
        if (factory) {
            // Create the custom editor with tui, theme, and keybindings
            const newEditor = factory(this.ui, getEditorTheme(), this.keybindings);
            // Wire up callbacks from the default editor
            newEditor.onSubmit = this.defaultEditor.onSubmit;
            newEditor.onChange = this.defaultEditor.onChange;
            // Copy text from previous editor
            newEditor.setText(currentText);
            // Copy appearance settings if supported
            if (newEditor.borderColor !== undefined) {
                newEditor.borderColor = this.defaultEditor.borderColor;
            }
            if (newEditor.setPaddingX !== undefined) {
                newEditor.setPaddingX(this.defaultEditor.getPaddingX());
            }
            if (newEditor.setAutocompleteMaxVisible !== undefined) {
                newEditor.setAutocompleteMaxVisible(this.defaultEditor.getAutocompleteMaxVisible());
            }
            // Set autocomplete if supported
            if (newEditor.setAutocompleteProvider && this.autocompleteProvider) {
                newEditor.setAutocompleteProvider(this.autocompleteProvider);
            }
            // If extending CustomEditor, copy app-level handlers
            // Use duck typing since instanceof fails across jiti module boundaries
            const customEditor = newEditor;
            if ("actionHandlers" in customEditor && customEditor.actionHandlers instanceof Map) {
                if (!customEditor.onEscape) {
                    customEditor.onEscape = () => this.defaultEditor.onEscape?.();
                }
                if (!customEditor.onCtrlD) {
                    customEditor.onCtrlD = () => this.defaultEditor.onCtrlD?.();
                }
                if (!customEditor.onPasteImage) {
                    customEditor.onPasteImage = () => this.defaultEditor.onPasteImage?.();
                }
                if (!customEditor.onExtensionShortcut) {
                    customEditor.onExtensionShortcut = (data) => this.defaultEditor.onExtensionShortcut?.(data);
                }
                // Copy action handlers (clear, suspend, model switching, etc.)
                for (const [action, handler] of this.defaultEditor.actionHandlers) {
                    customEditor.actionHandlers.set(action, handler);
                }
            }
            this.editor = newEditor;
        }
        else {
            // Restore default editor with text from custom editor
            this.defaultEditor.setText(currentText);
            this.editor = this.defaultEditor;
        }
        if (!dialogOpen)
            this.editorContainer.addChild(this.editor);
        if (this.activeStatusIndicator) {
            this.statusContainer.clear();
            this.activeWorkingIndicatorEmbedded = this.setEditorWorkingStatusIndicator(this.activeStatusIndicator);
            if (!this.activeWorkingIndicatorEmbedded) {
                this.statusContainer.addChild(this.activeStatusIndicator);
            }
        }
        if (!dialogOpen)
            this.ui.setFocus(this.editor);
        this.ui.requestRender();
````


### Extension shortcut installation and dispatch

`dist/modes/interactive/interactive-mode.js:1880`-1934

````text
    /**
     * Set up keyboard shortcuts registered by extensions.
     */
    setupExtensionShortcuts(extensionRunner) {
        const shortcuts = extensionRunner.getShortcuts(this.keybindings.getEffectiveConfig());
        if (shortcuts.size === 0)
            return;
        // Create a context for shortcut handlers
        const createContext = () => ({
            ui: this.createExtensionUIContext(),
            mode: "tui",
            hasUI: true,
            cwd: this.sessionManager.getCwd(),
            sessionManager: this.sessionManager,
            modelRegistry: extensionRunner.getModelRegistry(),
            model: this.session.model,
            scopedModels: this.session.scopedModels,
            thinkingLevel: this.session.thinkingLevel,
            isIdle: () => this.session.isIdle,
            isProjectTrusted: () => this.settingsManager.isProjectTrusted(),
            signal: this.session.agent.signal,
            abort: () => {
                this.restoreQueuedMessagesToEditor({ abort: true });
            },
            hasPendingMessages: () => this.session.pendingMessageCount > 0,
            shutdown: () => {
                this.shutdownRequested = true;
            },
            getContextUsage: () => this.session.getContextUsage(),
            compact: (options) => {
                void (async () => {
                    try {
                        const result = await this.session.compact(options?.customInstructions);
                        options?.onComplete?.(result);
                    }
                    catch (error) {
                        const err = error instanceof Error ? error : new Error(String(error));
                        options?.onError?.(err);
                    }
                })();
            },
            getSystemPrompt: () => this.session.systemPrompt,
        });
        // Set up the extension shortcut handler on the default editor
        this.defaultEditor.onExtensionShortcut = (data) => {
            for (const [shortcutStr, shortcut] of shortcuts) {
                // Cast to KeyId - extension shortcuts use the same format
                if (matchesKey(data, shortcutStr)) {
                    // Run handler async, don't block input
                    Promise.resolve(shortcut.handler(createContext())).catch((err) => {
                        this.showError(`Shortcut handler error: ${err instanceof Error ? err.message : String(err)}`);
                    });
                    return true;
                }
            }
````


### App handler registration, external editor, and `onChange`

`dist/modes/interactive/interactive-mode.js:2608`-2645

````text
                        this.lastEscapeTime = now;
                    }
                }
            }
        };
        // Register app action handlers
        this.defaultEditor.onAction("app.clear", () => this.handleCtrlC());
        this.defaultEditor.onCtrlD = () => this.handleCtrlD();
        this.defaultEditor.onAction("app.suspend", () => this.handleCtrlZ());
        this.defaultEditor.onAction("app.thinking.cycle", () => this.cycleThinkingLevel());
        this.defaultEditor.onAction("app.model.cycleForward", () => this.cycleModel("forward"));
        this.defaultEditor.onAction("app.model.cycleBackward", () => this.cycleModel("backward"));
        // Global debug handler on TUI (works regardless of focus)
        this.ui.onDebug = () => this.handleDebugCommand();
        this.defaultEditor.onAction("app.model.select", () => this.showModelSelector());
        this.defaultEditor.onAction("app.tools.expand", () => this.toggleToolOutputExpansion());
        this.defaultEditor.onAction("app.thinking.toggle", () => this.toggleThinkingBlockVisibility());
        this.defaultEditor.onAction("app.editor.external", () => void this.handleOpenExternalEditor());
        this.defaultEditor.onAction("app.message.copy", () => void this.handleCopyCommand({ flashConfirmation: true, preferSelection: true }));
        this.defaultEditor.onAction("app.message.followUp", () => this.handleFollowUp());
        this.defaultEditor.onAction("app.message.dequeue", () => this.handleDequeue());
        this.defaultEditor.onAction("app.session.new", () => this.handleClearCommand());
        this.defaultEditor.onAction("app.session.tree", () => this.showTreeSelector());
        this.defaultEditor.onAction("app.session.fork", () => this.showUserMessageSelector());
        this.defaultEditor.onAction("app.session.resume", () => this.showSessionSelector());
        this.defaultEditor.onChange = (text) => {
            const wasBashMode = this.isBashMode;
            this.isBashMode = text.trimStart().startsWith("!");
            if (wasBashMode !== this.isBashMode) {
                this.updateEditorBorderColor();
            }
        };
        // Handle clipboard paste (triggered on Ctrl+V). Copied files use their original paths,
        // images are attached via temporary files, and plain text is the final fallback.
        this.defaultEditor.onPasteImage = () => {
            void this.handleClipboardPaste();
        };
    }
````


### Default external-editor chord

`dist/core/keybindings.d.ts:52`-55

````text
    readonly "app.editor.external": {
        readonly defaultKeys: "ctrl+g";
        readonly description: "Open external editor";
    };
````


### Submit handler installation

`dist/modes/interactive/interactive-mode.js:2701`-2714

````text
    handleStartupSubmit(text) {
        this.editor.setText(text);
        this.showStatus("Startup is still in progress");
    }
    setupEditorSubmitHandler() {
        this.defaultEditor.onSubmit = async (text) => {
            text = text.trim();
            if (!text)
                return;
            // Handle commands
            if (text === "/settings") {
                this.showSettingsSelector();
                this.editor.setText("");
                return;
````


### Interactive shutdown path

`dist/modes/interactive/interactive-mode.js:3657`-3707

````text
        // Only called when editor is empty (enforced by CustomEditor)
        void this.shutdown();
    }
    /**
     * Gracefully shutdown the agent.
     * Stops the TUI before emitting shutdown events so extension UI cleanup cannot
     * repaint the final frame while the process is exiting.
     */
    isShuttingDown = false;
    async shutdown(options) {
        if (this.isShuttingDown)
            return;
        this.isShuttingDown = true;
        // Keep signal handlers registered until terminal cleanup has completed.
        // `signal-exit` checks the listener list during the same SIGTERM/SIGHUP
        // dispatch and re-sends the signal if only its own listeners remain.
        if (options?.fromSignal) {
            // Signal-triggered shutdown (SIGTERM/SIGHUP, SIGBREAK on Windows). Emit extension cleanup
            // (session_shutdown) BEFORE touching the terminal. Extension teardown
            // such as removing sockets does not write to the tty, so it must not be
            // skipped if a later terminal-restore write fails on a dead or stalled
            // terminal. If the terminal is gone, the restore writes below emit EIO,
            // which the stdout/stderr error handler turns into emergencyTerminalExit;
            // the render loop is already idle, so this cannot hot-spin (see #4144).
            await this.runtimeHost.dispose();
            this.themeController.disableAutoSync();
            await this.ui.terminal.drainInput(1000);
            this.stop();
            await flushStdout();
            killTrackedDetachedChildren();
            process.exit(0);
        }
        // Interactive quit (Ctrl+D, Ctrl+C, /quit, extension shutdown()). Stop the
        // TUI before emitting shutdown events so extension UI cleanup cannot repaint
        // the final frame while the process is exiting.
        // Drain any in-flight Kitty key release events before stopping.
        // This prevents escape sequences from leaking to the parent shell over slow SSH.
        this.themeController.disableAutoSync();
        await this.ui.terminal.drainInput(1000);
        // The user ended pi, so the terminal must not bring it back. Signal shutdowns above keep the command.
        this.programResume?.clear();
        this.stop();
        await this.runtimeHost.dispose();
        const resumeCommand = formatResumeCommand(this.sessionManager);
        if (resumeCommand) {
            // Own line so the command can be selected with a triple-click (#12237).
            process.stdout.write(`${chalk.dim("To resume this session:")}\n${resumeCommand}\n`);
        }
        await flushStdout();
        // dispose() only starts killing a running `!` command, which on Windows loses the race with
        // exit. After the last await, so it also catches a shell spawned after the abort.
````


### Where `session_shutdown` is actually emitted

`dist/core/agent-session-runtime.js:323`-338

````text
    /**
     * Dispose the session for process exit. Also waits for credential writes in progress: an OAuth
     * refresh may already have spent the old single-use refresh token, so exiting before the new one
     * is saved would lose the login (#11692).
     */
    async dispose() {
        await this.session.abort();
        await emitSessionShutdownEvent(this.session.extensionRunner, {
            type: "session_shutdown",
            reason: "quit",
        });
        this.beforeSessionInvalidate?.();
        this.session.dispose();
        await this.services.modelRuntime.settleCredentialWrites();
    }
}
````


**Numbered flow (FACT):** (1) `setCustomEditorComponent()` stores the factory and reads current expanded text. (2) It calls `factory(this.ui, getEditorTheme(), this.keybindings)`. (3) It assigns default `onSubmit`, then default `onChange`. (4) It calls `newEditor.setText(currentText)` and copies appearance/autocomplete. (5) If duck-typed as `CustomEditor`, missing dynamic callbacks are forwarded and every default `actionHandlers` entry is copied, including `app.editor.external`. (6) It swaps `this.editor`, mounts it, focuses it, and renders. `CustomEditor.handleInput()` dispatches registered actions; therefore external-editor handling reaches `handleOpenExternalEditor` through the copied map rather than through a special `CustomEditor` branch. Shutdown calls `runtimeHost.dispose()`, whose implementation emits `session_shutdown`.

**Gotcha (FACT):** assignment of `onSubmit`/`onChange` occurs after the factory returns. **INFERENCE:** merely assigning a wrapper's callbacks inside the factory cannot preserve earlier callbacks against this overwrite. Use property setters or a stable forwarding callback that fans out to the previous component and the app-assigned callback; avoid recursion and double submission. Alternatively, subclass/wrap `CustomEditor` and deliberately own the callback contract, but test chained factories.


## 4. `CustomEditor`: public props and actual input order


### CustomEditor declarations

`dist/modes/interactive/components/custom-editor.d.ts:1`-33

````text
import { Editor, type EditorOptions, type EditorTheme, type TUI } from "@earendil-works/pi-tui";
import type { AppKeybinding, KeybindingsManager } from "../../../core/keybindings.ts";
import type { StatusIndicator } from "./status-indicator.ts";
export type CustomEditorOptions = EditorOptions & {
    /** Render working, compaction, summarization, and retry status in the editor's top border. */
    embedWorkingStatus?: boolean;
};
/**
 * Custom editor that handles app-level keybindings for coding-agent.
 */
export declare class CustomEditor extends Editor {
    private keybindings;
    private workingStatusIndicator;
    readonly embedWorkingStatus: boolean;
    actionHandlers: Map<AppKeybinding, () => void>;
    onEscape?: () => void;
    onCtrlD?: () => void;
    onPasteImage?: () => void;
    /** Handler for extension-registered shortcuts. Returns true if handled. */
    onExtensionShortcut?: (data: string) => boolean;
    constructor(tui: TUI, theme: EditorTheme, keybindings: KeybindingsManager, options?: CustomEditorOptions);
    setWorkingStatusIndicator(indicator: StatusIndicator | undefined): void;
    protected renderTopBorder(width: number, hiddenLineCount: number): string;
    /**
     * Register a handler for an app action.
     */
    onAction(action: AppKeybinding, handler: () => void): void;
    handleInput(data: string): void;
}
//# sourceMappingURL=custom-editor.d.ts.map
````


### CustomEditor input dispatch

`dist/modes/interactive/components/custom-editor.js:51`-136

````text
        const prefixWidth = Math.min(3, Math.max(0, width - statusWidth));
        return (this.borderColor("─".repeat(prefixWidth)) +
            status +
            this.borderColor("─".repeat(Math.max(0, width - prefixWidth - statusWidth))));
    }
    /**
     * Register a handler for an app action.
     */
    onAction(action, handler) {
        this.actionHandlers.set(action, handler);
    }
    handleInput(data) {
        // Check extension-registered shortcuts first
        if (this.onExtensionShortcut?.(data)) {
            return;
        }
        // Selection page keys move an open autocomplete menu before app actions run.
        // This lets users bind Ctrl+V even though it pastes images by default.
        if (this.isShowingAutocomplete() &&
            (this.keybindings.matches(data, "tui.select.pageUp") || this.keybindings.matches(data, "tui.select.pageDown"))) {
            super.handleInput(data);
            return;
        }
        // Check for clipboard paste keybinding
        if (this.keybindings.matches(data, "app.clipboard.pasteImage")) {
            this.onPasteImage?.();
            return;
        }
        // Check app keybindings first
        // Escape/interrupt - only if autocomplete is NOT active
        if (this.keybindings.matches(data, "app.interrupt")) {
            if (!this.isShowingAutocomplete()) {
                // Use dynamic onEscape if set, otherwise registered handler
                const handler = this.onEscape ?? this.actionHandlers.get("app.interrupt");
                if (handler) {
                    handler();
                    return;
                }
            }
            // Let parent handle escape for autocomplete cancellation
            super.handleInput(data);
            return;
        }
        // Exit (Ctrl+D) - only when editor is empty
        if (this.keybindings.matches(data, "app.exit")) {
            if (this.getText().length === 0) {
                const handler = this.onCtrlD ?? this.actionHandlers.get("app.exit");
                if (handler)
                    handler();
                return;
            }
            // Fall through to editor handling for delete-char-forward when not empty
        }
        // Explicit history bindings take precedence over app actions while the editor is focused.
        // This lets users bind Ctrl+P even though it cycles models by default.
        if (this.keybindings.matches(data, "tui.editor.historyPrevious") ||
            this.keybindings.matches(data, "tui.editor.historyNext")) {
            super.handleInput(data);
            return;
        }
        // Follow-up submit (Alt+Enter) - apply the selected autocomplete suggestion just like Enter does
        const followUpHandler = this.actionHandlers.get("app.message.followUp");
        if (followUpHandler && this.keybindings.matches(data, "app.message.followUp")) {
            if (this.confirmAutocomplete() === "applied") {
                return;
            }
            followUpHandler();
            return;
        }
        // Check all other app actions
        for (const [action, handler] of this.actionHandlers) {
            if (action !== "app.interrupt" &&
                action !== "app.exit" &&
                action !== "app.message.followUp" &&
                this.keybindings.matches(data, action)) {
                handler();
                return;
            }
        }
        // Pass to parent for editor handling
        super.handleInput(data);
    }
}
//# sourceMappingURL=custom-editor.js.map
````


**Actual order (FACT):** `onExtensionShortcut` → autocomplete page up/down → clipboard image paste → interrupt/Escape → empty-editor exit/Ctrl+D → history previous/next → follow-up submit → all other app actions (including external) → `Editor.handleInput` via `super`. There is no `overrideSubmissions` stage/property and no editor-footer accessor. Public footer APIs are `ctx.ui.setFooter`/`setHeader`; text access is inherited `getText()`/`getExpandedText()`; mouse handling is inherited `Editor.handleMouse()`.


## 5. TUI Editor and pointer/mouse API


### Editor public state and methods

`node_modules/@earendil-works/pi-tui/dist/components/editor.d.ts:33`-137

````text
export declare class Editor implements Component, Focusable {
    private state;
    /** Focusable interface - set by TUI when focus changes */
    focused: boolean;
    /** The open autocomplete menu receives fullscreen viewport keys, such as PageUp/PageDown. */
    get capturesViewportInput(): boolean;
    protected tui: TUI;
    private theme;
    private paddingX;
    private lastWidth;
    private renderedVisibleLineCount;
    private renderedAutocompleteHeight;
    private scrollOffset;
    borderColor: (str: string) => string;
    private autocompleteProvider?;
    private autocompleteTriggerCharacters;
    private autocompleteTriggerPattern;
    private autocompleteDebouncePattern;
    private autocompleteList?;
    private autocompleteState;
    private autocompletePrefix;
    private autocompleteMaxVisible;
    private autocompleteAbort?;
    private autocompleteDebounceTimer?;
    private autocompleteRequestTask;
    private autocompleteStartToken;
    private autocompleteRequestId;
    private pastes;
    private pasteCounter;
    private pasteBuffer;
    private isInPaste;
    private history;
    private historyIndex;
    private historyDraft;
    private killRing;
    private lastAction;
    private jumpMode;
    private preferredVisualCol;
    private snappedFromCursorCol;
    private undoStack;
    onSubmit?: (text: string) => void;
    onChange?: (text: string) => void;
    disableSubmit: boolean;
    constructor(tui: TUI, theme: EditorTheme, options?: EditorOptions);
    /** Set of currently valid paste IDs, for marker-aware segmentation. */
    private validPasteIds;
    /** Segment text with paste-marker awareness, only merging markers with valid IDs. */
    private segment;
    getPaddingX(): number;
    setPaddingX(padding: number): void;
    getAutocompleteMaxVisible(): number;
    setAutocompleteMaxVisible(maxVisible: number): void;
    setAutocompleteProvider(provider: AutocompleteProvider): void;
    /**
     * Add a prompt to history for up/down arrow navigation.
     * A prompt already in history moves to the most recent position instead of being added twice.
     */
    addToHistory(text: string): void;
    private isEditorEmpty;
    private isOnFirstVisualLine;
    private isOnLastVisualLine;
    private navigateHistory;
    private exitHistoryBrowsing;
    /** Internal setText that doesn't reset history state - used by navigateHistory */
    private setTextInternal;
    invalidate(): void;
    protected renderTopBorder(width: number, hiddenLineCount: number): string;
    protected renderBottomBorder(width: number, hiddenLineCount: number): string;
    render(width: number): string[];
    handleMouse(event: TuiMouseEvent): TuiMouseEventResult | undefined;
    handleInput(data: string): void;
    private layoutText;
    getText(): string;
    private expandPasteMarkers;
    /**
     * Get text with paste markers expanded to their actual content.
     * Use this when you need the full content (e.g., for external editor).
     */
    getExpandedText(): string;
    getLines(): string[];
    getCursor(): {
        line: number;
        col: number;
    };
    setText(text: string): void;
    /**
     * Insert text at the current cursor position.
     * Used for programmatic insertion (e.g., clipboard image markers).
     * This is atomic for undo - single undo restores entire pre-insert state.
     */
    insertTextAtCursor(text: string): void;
    /**
     * Normalize text for editor storage:
     * - Normalize line endings (\r\n and \r -> \n)
     * - Expand tabs to 4 spaces
     */
    private normalizeText;
    /**
     * Internal text insertion at cursor. Handles single and multi-line text.
     * Does not push undo snapshots or trigger autocomplete - caller is responsible.
     * Normalizes line endings and calls onChange once at the end.
     */
    private insertTextAtCursorInternal;
    private insertCharacter;
    private handlePaste;
````


### Undo is private

`node_modules/@earendil-works/pi-tui/dist/components/editor.d.ts:214`-224

````text
     */
    private insertYankedText;
    /**
     * Delete the previously yanked text (used by yank-pop).
     * The yanked text is derived from killRing[end] since it hasn't been rotated yet.
     */
    private deleteYankedText;
    private pushUndoSnapshot;
    private undo;
    /**
     * Jump to the first occurrence of a character in the specified direction.
````


### TUI focus method

`node_modules/@earendil-works/pi-tui/dist/tui.d.ts:338`-347

````text
    get fullRedraws(): number;
    getShowHardwareCursor(): boolean;
    setShowHardwareCursor(enabled: boolean): void;
    getClearOnShrink(): boolean;
    /**
     * Set whether to trigger full re-render when content shrinks.
     * When true, empty rows are cleared when content shrinks.
     * When false (default), empty rows remain (reduces redraws on slower terminals).
     */
    setClearOnShrink(enabled: boolean): void;
````


### MouseRegion behavior (child gets first chance)

`node_modules/@earendil-works/pi-tui/dist/components/mouse-region.js:1`-18

````text
import { dispatchMouseEvent, } from "../tui.js";
/** Adds mouse handling to an existing component without changing its rendering. */
export class MouseRegion {
    child;
    onMouse;
    constructor(child, onMouse) {
        this.child = child;
        this.onMouse = onMouse;
    }
    render(width) {
        return this.child.render(width);
    }
    handleMouse(event) {
        const childResult = dispatchMouseEvent(this.child, event);
        return childResult ?? this.onMouse(event);
    }
    invalidate() {
        this.child.invalidate();
````


### Editor mouse handling

`node_modules/@earendil-works/pi-tui/dist/components/editor.js:492`-552

````text
    handleMouse(event) {
        const autocompleteStartRow = this.renderedVisibleLineCount + 2;
        if (this.autocompleteState &&
            this.autocompleteList &&
            event.y >= autocompleteStartRow &&
            event.y < autocompleteStartRow + this.renderedAutocompleteHeight) {
            const maxPadding = Math.max(0, Math.floor((event.width - 1) / 2));
            const paddingX = Math.min(this.paddingX, maxPadding);
            const contentWidth = Math.max(1, event.width - paddingX * 2);
            const result = this.autocompleteList.handleMouse?.({
                ...event,
                x: event.x - paddingX,
                y: event.y - autocompleteStartRow,
                width: contentWidth,
                height: this.renderedAutocompleteHeight,
            });
            return result ? { ...result, focus: true } : undefined;
        }
        // Leave press/drag/release unhandled so the renderer's screen-level text
        // selection can run over the editor rows (drag to select, release to copy).
        // The renderer synthesizes a click when press and release land on the same
        // cell without movement, which is the gesture that positions the cursor.
        if (event.type !== "click" || event.button !== "left")
            return undefined;
        if (event.y <= 0 || event.y > this.renderedVisibleLineCount)
            return { handled: true, focus: true };
        const visualLines = this.buildVisualLineMap(this.lastWidth);
        const visualLineIndex = this.scrollOffset + event.y - 1;
        const visualLine = visualLines[visualLineIndex];
        if (!visualLine)
            return { handled: true, focus: true };
        const logicalLine = this.state.lines[visualLine.logicalLine] ?? "";
        const chunkEnd = visualLine.startCol + visualLine.length;
        const chunk = logicalLine.slice(visualLine.startCol, chunkEnd);
        const maxPadding = Math.max(0, Math.floor((event.width - 1) / 2));
        const paddingX = Math.min(this.paddingX, maxPadding);
        const targetColumn = Math.max(0, event.x - paddingX);
        let visibleColumn = 0;
        let targetIndex = chunk.length;
        let lastGraphemeIndex = 0;
        for (const grapheme of this.segment(chunk, "grapheme")) {
            const nextColumn = visibleColumn + visibleWidth(grapheme.segment);
            lastGraphemeIndex = grapheme.index;
            if (targetColumn < nextColumn) {
                targetIndex = grapheme.index;
                break;
            }
            visibleColumn = nextColumn;
        }
        const isLastSegment = visualLineIndex === visualLines.length - 1 ||
            visualLines[visualLineIndex + 1]?.logicalLine !== visualLine.logicalLine;
        if (!isLastSegment && targetIndex === chunk.length && chunk.length > 0)
            targetIndex = lastGraphemeIndex;
        this.state.cursorLine = visualLine.logicalLine;
        this.setCursorCol(visualLine.startCol + targetIndex);
        this.lastAction = null;
        this.exitHistoryBrowsing();
        if (this.autocompleteState)
            this.updateAutocomplete();
        return { handled: true, focus: true };
    }
````


### Fullscreen mouse option

`node_modules/@earendil-works/pi-tui/dist/tui-alt-screen.d.ts:1`-14

````text
import type { Terminal } from "./terminal.ts";
import { type Component, TuiBase, type TuiStopOptions, VIEWPORT_TUI, type ViewportTUI } from "./tui.ts";
import { type WheelScrollLines } from "./wheel-scroll.ts";
export interface TuiAltScreenOptions {
    /**
     * Logical lines moved for each mouse-wheel event (default: 1). `"auto"` accelerates fast wheel
     * spins on terminals that send one event per notch. Alt+wheel moves five times as far.
     */
    wheelScrollLines?: WheelScrollLines;
    /** Capture mouse events for viewport scrolling and application-owned text selection. */
    mouse?: boolean;
    /** Style a non-current transcript search match. */
    searchMatchStyle?: (text: string) => string;
    /** Style the current transcript search match. */
````


### Fullscreen renderer enables/disables terminal mouse

`node_modules/@earendil-works/pi-tui/dist/tui-alt-screen.js:192`-215

````text
        const term = process.env.TERM?.toLowerCase() ?? "";
        // Multiplexers can lag when every pointer movement is forwarded. Button-motion
        // tracking preserves clicks, wheel events, selections, and scrollbar dragging.
        const mouseSequence = process.env.TMUX !== undefined ||
            process.env.ZELLIJ !== undefined ||
            process.env.STY !== undefined ||
            term.startsWith("tmux") ||
            term.startsWith("screen")
            ? ENABLE_BUTTON_MOTION_MOUSE
            : ENABLE_ALL_MOTION_MOUSE;
        this.terminal.write(`${ENTER_ALT_SCREEN}${DISABLE_AUTOWRAP}${this.mouseEnabled ? mouseSequence : ""}\x1b[2J\x1b[H\x1b[?25l`);
    }
    beforeTerminalStop(_options) {
        this.closeSearch();
        this.stopSelectionAutoScroll();
        this.selectionPressActive = false;
        this.stopScrollbarHover();
        this.stopScrollbarDrag();
        this.clearComponentMouseGesture();
        this.flashes.dispose();
        if (!this.altScreenActive)
            return;
        this.terminal.write(`${BEGIN_SYNCHRONIZED_OUTPUT}${this.deleteKittyImages()}${this.mouseEnabled ? DISABLE_MOUSE : ""}${ENABLE_AUTOWRAP}${END_SYNCHRONIZED_OUTPUT}`);
        this.uploadedKittyImages.clear();
````


**FACT:** available public text APIs are `getText`, `setText`, `getLines`, `getCursor`, `getExpandedText`, `insertTextAtCursor`; callbacks are `onSubmit` and `onChange`; focus is the `focused` property plus `tui.setFocus(component)`; cache invalidation is `invalidate()`. There is no public `onPaste`, `onExternalEditor`, `setFocus`, or snapshot API, and undo is private. Mouse is `handleMouse(TuiMouseEvent)`. `MouseRegion` delegates to its child first, so an editor click consumed by the child never reaches the region callback.

**Terminal mouse ownership (FACT):** `TuiAltScreen` writes enable/disable sequences and defaults `mouse` to true in its constructor (`tui-alt-screen.js:104`). Neither `ctx.ui` nor `Terminal` exposes an extension mouse-enable request. `TuiMainScreen` contains no mouse-enable code in this installation. **INFERENCE:** pointer support should be treated as fullscreen-only/degraded in regular mode, not manually enabled by writing escape sequences from an extension.

**Pointer-action pattern (INFERENCE):** intercept the custom control's left `click` before `super.handleMouse(event)` when it lies on a border/control row (the base class consumes border clicks), check the draft, call only the shared action, and return `{ handled: true, focus: true }`. Do not call `setText`, `insertTextAtCursor`, or `onSubmit`. Delegate all other events to `super.handleMouse(event)`.


## 6. Discovery, CLI, modes, TypeScript loading, and module policy


### Extension locations and available imports

`docs/extensions.md:120`-185

````text

<a id="choose-where-it-loads"></a>

## Extension Locations

> **Security:** Extensions run with your full system permissions and can execute arbitrary code. Only install from sources you trust.

Extensions are auto-discovered from trusted locations. Project-local `.pi/extensions` entries load only after the project is trusted.

| Location | Scope |
|----------|-------|
| `~/.pi/agent/extensions/*.ts` or `*.js` | Global (all projects) |
| `~/.pi/agent/extensions/*/index.ts` or `index.js` | Global (subdirectory) |
| `~/.pi/agent/extensions/*/package.json` with a `pi.extensions` field | Global (subdirectory with manifest) |
| `.pi/extensions/...` | Project-local, same layouts |

Discovery goes one level deep. Larger packages declare their entry points in a `package.json` manifest.

Additional paths via `settings.json`:

```json
{
  "packages": [
    "npm:@foo/bar@1.0.0",
    "git:github.com/user/repo@v1"
  ],
  "extensions": [
    "/path/to/local/extension.ts",
    "/path/to/local/extension/dir"
  ]
}
```

Settings also accept built-in extensions as `builtin:<name>` entries; see [Settings](settings.md#resources). To share extensions via npm or git as Pi packages, see [packages.md](packages.md).

## Available Imports

| Package | Purpose |
|---------|---------|
| `@earendil-works/pi-coding-agent` | Extension types (`ExtensionAPI`, `ExtensionContext`, events) and helpers |
| `@earendil-works/pi-agent-core` | Agent message and tool types |
| `typebox`, `typebox/compile`, `typebox/value` | Schema definitions for tool parameters |
| `@earendil-works/pi-ai` | AI utilities (`StringEnum` for string enums, transcript helpers, model types). Inside Pi it also exports TypeBox's `Type`, `Static` and `TSchema`, which the published package no longer re-exports; import them from `typebox` in new code |
| `@earendil-works/pi-ai/compat`, `/models`, `/oauth`, `/providers/all` | Provider construction, built-in APIs, and OAuth helpers |
| `@earendil-works/pi-tui` | TUI components for custom rendering |

Pi maps these imports to its own copies, so extensions share Pi's classes and registries. The legacy `@mariozechner/*` and `@sinclair/typebox` names map to the same modules.

npm dependencies work too. Add a `package.json` next to your extension (or in a parent directory), run `npm install`, and imports from `node_modules/` are resolved automatically.

For distributed Pi packages installed with `pi install` (npm or git), runtime deps must be in `dependencies`; `devDependencies` are not installed. Do not list the host-provided packages above in `dependencies`. See [Declare dependencies](packages.md#declare-dependencies).

### Tool parameter schemas and TypeBox

Pi validates tool arguments as JSON Schema with `@earendil-works/pi-schema`, whatever built the schema; TypeBox schemas are JSON Schema and work unchanged. Before validation, loosely typed arguments are coerced: numeric strings to numbers, `"true"` to `true`, a single value to a one-item array, `null` in an optional property dropped. TypeBox features outside JSON Schema do not apply to tool arguments:

- `Type.Refine()` refinements are not run. Check such constraints in `execute()`.
- `Type.BigInt()`, `Type.Undefined()` and `Type.Void()` reject every argument, since JSON has no such values. Codecs (`Type.Codec()`) do not decode: `execute()` receives the JSON value.
- Formats registered with TypeBox's `Format.Set()` are not checked. The standard formats are, plus `url` and `json-pointer-uri-fragment`.
- Property names are matched as names, not as regular expressions, and `additionalProperties` applies only to properties the object does not declare.
- A `$ref` that names nothing rejects only arguments at its place.

Validation errors the model sees use pi-schema's messages, such as `- path: missing` or `- limit: expected number, got string`.

Node.js built-ins (`node:fs`, `node:path`, etc.) are also available.

````


### Writing/loading with jiti

`docs/extensions.md:186`-213

````text
## Writing an Extension

An extension exports a default factory function that receives `ExtensionAPI`. The factory can be synchronous or asynchronous:

```typescript
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function (pi: ExtensionAPI) {
  // Subscribe to events
  pi.on("event_name", async (event, ctx) => {
    // ctx.ui for user interaction
    const ok = await ctx.ui.confirm("Title", "Are you sure?");
    ctx.ui.notify("Done!", "info");
    ctx.ui.setStatus("my-ext", "Processing...");  // Footer status
    ctx.ui.setWidget("my-ext", ["Line 1", "Line 2"]);  // Widget above editor (default)
  });

  // Register tools, commands, shortcuts, flags
  pi.registerTool({ ... });
  pi.registerCommand("name", { ... });
  pi.registerShortcut("ctrl+x", { ... });
  pi.registerFlag("my-flag", { ... });
}
```

Extensions are loaded via [jiti](https://github.com/unjs/jiti), so TypeScript works without compilation.

If the factory returns a `Promise`, Pi awaits it before continuing startup. That means async initialization completes before `session_start`, before `resources_discover`, and before provider registrations queued via `pi.registerProvider()` are flushed.
````


### Loader implementation

`dist/core/extensions/loader.js:487`-516

````text
async function loadExtensionModule(extensionPath, cacheToken) {
    if (isCurrentCacheToken(cacheToken)) {
        const cachedFactory = extensionCache.get(extensionPath);
        if (cachedFactory) {
            return cachedFactory;
        }
    }
    const createJitiImpl = await getCreateJiti();
    // Compiled binaries and the bundled Node distribution use embedded modules.
    // Source TypeScript reuses host modules and root tsconfig paths. Unbundled
    // Node builds use dist aliases and do not need the bundled virtual modules.
    const resolutionOptions = usesEmbeddedModules
        ? { virtualModules: await getVirtualModules(), tryNative: false }
        : isTypeScriptSourceRuntime
            ? { virtualModules: await getVirtualModules(), tsconfigPaths: true }
            : { alias: getAliases() };
    const jiti = createJitiImpl(import.meta.url, {
        moduleCache: false,
        ...resolutionOptions,
    });
    const module = await jiti.import(canonicalizePath(extensionPath), { default: true });
    const factory = module;
    if (typeof factory !== "function") {
        return undefined;
    }
    if (isCurrentCacheToken(cacheToken)) {
        extensionCache.set(extensionPath, factory);
    }
    return factory;
}
````


### Node jiti transform loader

`dist/core/extensions/jiti-loader.js:1`-4

````text
// Normal Node runtimes use jiti's lazy transform so Babel is loaded only when
// native loading fails and an extension needs transformation.
export { createJiti } from "jiti";
//# sourceMappingURL=jiti-loader.js.map
````


### No-op non-UI editor API

`dist/core/extensions/runner.js:133`-164

````text
const noOpUIContext = {
    select: async () => undefined,
    confirm: async () => false,
    input: async () => undefined,
    notify: () => { },
    onTerminalInput: () => () => { },
    setStatus: () => { },
    setWorkingMessage: () => { },
    setWorkingVisible: () => { },
    setWorkingIndicator: () => { },
    setHiddenThinkingLabel: () => { },
    setWidget: () => { },
    setFooter: () => { },
    setHeader: () => { },
    setTitle: () => { },
    custom: async () => undefined,
    pasteToEditor: () => { },
    setEditorText: () => { },
    getEditorText: () => "",
    editor: async () => undefined,
    addAutocompleteProvider: () => { },
    setEditorComponent: () => { },
    getEditorComponent: () => undefined,
    get theme() {
        return theme;
    },
    getAllThemes: () => [],
    getTheme: () => undefined,
    setTheme: (_theme) => ({ success: false, error: "UI not available" }),
    getToolsExpanded: () => false,
    setToolsExpanded: () => { },
};
````


### Mode and `hasUI` are dynamic

`dist/core/extensions/runner.js:361`-364

````text
    setUIContext(uiContext, mode = "print") {
        this.uiContext = uiContext ? this.wrapUIPromptContext(uiContext) : noOpUIContext;
        this.mode = mode;
    }
````


### RPC editor factories are unsupported

`dist/modes/rpc/rpc-mode.js:198`-209

````text
        },
        addAutocompleteProvider() {
            // Autocomplete provider composition is not supported in RPC mode
        },
        setEditorComponent() {
            // Custom editor components not supported in RPC mode
        },
        getEditorComponent() {
            // Custom editor components not supported in RPC mode
            return undefined;
        },
        get theme() {
````


### Resource loader honors explicit paths with `--no-extensions`

`dist/core/resource-loader.js:422`-430

````text
        const cliEnabledExtensions = getEnabledPaths(cliExtensionPaths.extensions);
        const cliEnabledSkills = getEnabledPaths(cliExtensionPaths.skills);
        const cliEnabledPrompts = getEnabledPaths(cliExtensionPaths.prompts);
        const cliEnabledThemes = getEnabledPaths(cliExtensionPaths.themes);
        const extensionPaths = (this.noExtensions ? cliEnabledExtensions : this.mergePaths(cliEnabledExtensions, enabledExtensions)).filter((path) => !path.startsWith(BUILTIN_PATH_PREFIX) ||
            !this.disabledBuiltinExtensions.has(path.slice(BUILTIN_PATH_PREFIX.length)));
        const packageWarnings = collectExtensionPackageWarnings(extensionPaths, metadataByPath);
        const extensionsResult = await this.loadFinalExtensionSet(extensionPaths, preTrustExtensions);
        mergeExtensionWarnings(extensionsResult, [...installWarnings, ...packageWarnings]);
````


### `timeout 20 pi --help` (relevant verbatim lines)

````text
  --mode <mode>                  Output mode: text (default), json, or rpc
  --print, -p                    Non-interactive mode: process prompt and exit
  --extension, -e <path>         Load an extension file or builtin:<name> (can be used multiple times)
  --no-extensions, -ne           Disable extension discovery and built-in extensions (explicit -e paths still work)
````

`timeout 20 node --version` → `v24.22.0`. Installed `@earendil-works/pi-tui` version → `1.7.0`. Both commands exited successfully.

**Module policy (FACT):** this is not a permission sandbox for extensions. The docs say they run with full system permissions, and Node builtins are available; therefore `node:net`, `node:fs`, `node:os`, and `node:path` can be imported. Host package specifiers are aliased/virtualized, not a builtin allowlist. Normal Node builds use jiti with `moduleCache: false`; TypeScript needs no precompilation. JSON and print use the no-op UI and have `hasUI === false` per docs; RPC has UI but custom editor factories are no-ops, proving `ctx.mode === "tui"` is the correct fail-closed guard.


## 7. Requested examples


### Border editor imports and shutdown cleanup

`examples/extensions/border-status-editor.ts:1`-8

````text
import {
	CustomEditor,
	type ExtensionAPI,
	type ExtensionContext,
	type KeybindingsManager,
} from "@earendil-works/pi-coding-agent";
import type { Component, EditorTheme, TUI } from "@earendil-works/pi-tui";
import { truncateToWidth, visibleWidth } from "@earendil-works/pi-tui";
````


### Border editor cleanup and installation

`examples/extensions/border-status-editor.ts:95`-149

````text
	pi.on("agent_settled", () => {
		isWorking = false;
		stopSpinner();
		activeTui?.requestRender();
	});

	pi.on("session_shutdown", () => {
		stopSpinner();
		activeTui = undefined;
	});

	pi.on("session_start", (_event, ctx) => {
		ctx.ui.setWorkingVisible(false);
		ctx.ui.setFooter(() => new EmptyFooter());

		let branch: string | undefined;

		const refreshBranch = async () => {
			const result = await pi.exec("git", ["branch", "--show-current"], { cwd: ctx.cwd }).catch(() => undefined);
			const stdout = result?.stdout.trim();
			branch = stdout && stdout.length > 0 ? stdout : undefined;
			activeTui?.requestRender();
		};
		void refreshBranch();

		class BorderStatusEditor extends CustomEditor {
			constructor(tui: TUI, theme: EditorTheme, keybindings: KeybindingsManager) {
				super(tui, theme, keybindings, { paddingX: 0 });
				activeTui = tui;
			}

			render(width: number): string[] {
				const lines = super.render(width);
				if (lines.length < 2) return lines;

				const thm = ctx.ui.theme;
				const model = ctx.model ? `${ctx.model.provider}/${ctx.model.id}` : "no model";
				const thinking = pi.getThinkingLevel();
				const topLeft = isWorking ? thm.fg("accent", ` ${spinnerFrames[spinnerIndex]} `) : "";
				const topRight = "";
				const bottomLeft = thm.fg("muted", ` ${model} · ${formatThinking(thinking)} `);
				const bottomRight = thm.fg(
					"muted",
					` ${formatContext(ctx)} · ${formatCwd(ctx.cwd)}${branch ? ` (${branch})` : ""} `,
				);
				const borderColor = (text: string) => this.borderColor(text);

				lines[0] = fitBorder(topLeft, topRight, width, borderColor);
				lines[lines.length - 1] = fitBorder(bottomLeft, bottomRight, width, borderColor);
				return lines;
			}
		}

		ctx.ui.setEditorComponent((tui, theme, keybindings) => new BorderStatusEditor(tui, theme, keybindings));
	});
````


### Rainbow editor subclass and installation

`examples/extensions/rainbow-editor.ts:44`-88

````text
class RainbowEditor extends CustomEditor {
	private animationTimer?: ReturnType<typeof setInterval>;
	private frame = 0;

	private hasUltrathink(): boolean {
		return /ultrathink/i.test(this.getText());
	}

	private startAnimation(): void {
		if (this.animationTimer) return;
		this.animationTimer = setInterval(() => {
			this.frame++;
			this.tui.requestRender();
		}, 60);
	}

	private stopAnimation(): void {
		if (this.animationTimer) {
			clearInterval(this.animationTimer);
			this.animationTimer = undefined;
		}
	}

	handleInput(data: string): void {
		super.handleInput(data);
		if (this.hasUltrathink()) {
			this.startAnimation();
		} else {
			this.stopAnimation();
		}
	}

	render(width: number): string[] {
		// Cycle: 10 shine positions + 10 pause frames
		const cycle = this.frame % 20;
		const shinePos = cycle < 10 ? cycle : -1; // -1 means no shine (pause)
		return super.render(width).map((line) => line.replace(/ultrathink/gi, (m) => colorize(m, shinePos)));
	}
}

export default function (pi: ExtensionAPI) {
	pi.on("session_start", (_event, ctx) => {
		ctx.ui.setEditorComponent((tui, theme, kb) => new RainbowEditor(tui, theme, kb));
	});
}
````


### Custom footer command

`examples/extensions/custom-footer.ts:15`-64

````text
export default function (pi: ExtensionAPI) {
	let enabled = false;

	pi.registerCommand("footer", {
		description: "Toggle custom footer",
		handler: async (_args, ctx) => {
			enabled = !enabled;

			if (enabled) {
				ctx.ui.setFooter((tui, theme, footerData) => {
					const unsub = footerData.onBranchChange(() => tui.requestRender());

					return {
						dispose: unsub,
						invalidate() {},
						render(width: number): string[] {
							// Compute tokens from ctx (already accessible to extensions)
							let input = 0,
								output = 0,
								cost = 0;
							for (const e of ctx.sessionManager.getBranch()) {
								if (e.type === "message" && e.message.role === "assistant") {
									const m = e.message as AssistantMessage;
									input += m.usage.input;
									output += m.usage.output;
									cost += m.usage.cost.total;
								}
							}

							// Get git branch (not otherwise accessible)
							const branch = footerData.getGitBranch();
							const fmt = (n: number) => (n < 1000 ? `${n}` : `${(n / 1000).toFixed(1)}k`);

							const left = theme.fg("dim", `↑${fmt(input)} ↓${fmt(output)} $${cost.toFixed(3)}`);
							const branchStr = branch ? ` (${branch})` : "";
							const right = theme.fg("dim", `${ctx.model?.id || "no-model"}${branchStr}`);

							const pad = " ".repeat(Math.max(1, width - visibleWidth(left) - visibleWidth(right)));
							return [truncateToWidth(left + pad + right, width)];
						},
					};
				});
				ctx.ui.notify("Custom footer enabled", "info");
			} else {
				ctx.ui.setFooter(undefined);
				ctx.ui.notify("Default footer restored", "info");
			}
		},
	});
}
````


### Commands and dialogs

`examples/extensions/commands.ts:15`-59

````text
export default function commandsExtension(pi: ExtensionAPI) {
	pi.registerCommand("commands", {
		description: "List available slash commands",
		getArgumentCompletions: (prefix) => {
			const sources = ["extension", "prompt", "skill"];
			const filtered = sources.filter((s) => s.startsWith(prefix));
			return filtered.length > 0 ? filtered.map((s) => ({ value: s, label: s })) : null;
		},
		handler: async (args, ctx) => {
			const commands = pi.getCommands();
			const sourceFilter = args.trim() as "extension" | "prompt" | "skill" | "";

			// Filter by source if specified
			const filtered = sourceFilter ? commands.filter((c) => c.source === sourceFilter) : commands;

			if (filtered.length === 0) {
				ctx.ui.notify(sourceFilter ? `No ${sourceFilter} commands found` : "No commands found", "info");
				return;
			}

			// Build selection items grouped by source
			const formatCommand = (cmd: SlashCommandInfo): string => {
				const desc = cmd.description ? ` - ${cmd.description}` : "";
				return `/${cmd.name}${desc}`;
			};

			const items: string[] = [];
			const sources: Array<{ key: "extension" | "prompt" | "skill"; label: string }> = [
				{ key: "extension", label: "Extensions" },
				{ key: "prompt", label: "Prompts" },
				{ key: "skill", label: "Skills" },
			];

			for (const { key, label } of sources) {
				const cmds = filtered.filter((c) => c.source === key);
				if (cmds.length > 0) {
					items.push(`--- ${label} ---`);
					items.push(...cmds.map(formatCommand));
				}
			}

			// Show in a selector (user can scroll and see all commands)
			const selected = await ctx.ui.select("Available Commands", items);

			// If user selected a command (not a header), offer to show its path
````


### Widget placement

`examples/extensions/widget-placement.ts:1`-8

````text
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function widgetPlacementExtension(pi: ExtensionAPI) {
	pi.on("session_start", (_event, ctx) => {
		if (!ctx.hasUI) return;
		ctx.ui.setWidget("widget-above", ["Above editor widget"]);
		ctx.ui.setWidget("widget-below", ["Below editor widget"], { placement: "belowEditor" });
	});
````


### Overlay command/custom component

`examples/extensions/overlay-test.ts:12`-29

````text
import { CURSOR_MARKER, type Focusable, matchesKey, renderFakeCursor, visibleWidth } from "@earendil-works/pi-tui";

export default function (pi: ExtensionAPI) {
	pi.registerCommand("overlay-test", {
		description: "Test overlay rendering with edge cases",
		handler: async (_args: string, ctx: ExtensionCommandContext) => {
			const result = await ctx.ui.custom<{ action: string; query?: string } | undefined>(
				(_tui, theme, _keybindings, done) => new OverlayTestComponent(theme, done),
				{ overlay: true },
			);

			if (result) {
				const msg = result.query ? `${result.action}: "${result.query}"` : result.action;
				ctx.ui.notify(msg, "info");
			}
		},
	});
}
````


### Notification on settled

`examples/extensions/notify.ts:45`-57

````text
		notifyOSC99(title, body);
	} else {
		notifyOSC777(title, body);
	}
}

export default function (pi: ExtensionAPI) {
	// `agent_end` fires after each low-level run; Pi may still retry, compact,
	// or continue with queued follow-ups. Notify only after the full run settles.
	pi.on("agent_settled", async () => {
		notify("Pi", "Ready for input");
	});
}
````


**Comparison (FACT):** both editor examples replace the factory with a fresh `CustomEditor` subclass; neither calls `getEditorComponent()` nor preserves a previous factory. The docs' `WrappedEditor` example is the only requested source showing previous-factory composition. None of these seven examples registers a shortcut or uses mouse APIs. `commands.ts` and `custom-footer.ts` show command registration; `widget-placement.ts` guards only `hasUI`; `overlay-test.ts` shows `ctx.ui.custom`; `notify.ts` waits for `agent_settled`, not `agent_end`.

## 8. Commands run and practical implementation gotchas

- Ran `timeout 20 pi --help`, `timeout 20 node --version`, and a bounded Node package-version query. Results above.
- **FACT:** shortcut conflicts with reserved editor-global builtins are skipped; nonreserved builtin collisions are won by the extension; later extension registration wins an extension/extension collision. Shortcut handlers run before all other `CustomEditor` input handling.
- **FACT:** there is no `when` expression/context parameter. **INFERENCE:** implement draft/mode predicates inside the shared handler and return without side effects when closed.
- **INFERENCE:** for user-configurable chords, read extension-owned configuration during load/session setup and pass the resulting `KeyId` to `pi.registerShortcut`; the built-in `keybindings.json` documentation does not expose extension action IDs or `when` clauses.
- **INFERENCE:** cleanup should restore only your own wrapper: capture `previous = ctx.ui.getEditorComponent()`, and on `session_shutdown` call `setEditorComponent(previous)` (or `undefined` if none), clear widgets/status/timers, and avoid clobbering a later extension's factory by checking identity where feasible.
- **FACT:** Pi transfers editor text with `getExpandedText()` and then calls `setText()`, so pointer actions need not modify the draft and wrappers should not submit it.
- **INFERENCE:** if wrapping a previous factory rather than subclassing a fresh `CustomEditor`, verify all `EditorComponent` members and focus behavior are forwarded. `MouseRegion` alone is only a `Component`, not an `EditorComponent`, and child-first mouse delegation can hide border clicks.

## Residual risks

1. No live TUI extension was executed; callback fan-out for chains of third-party editor factories needs integration testing, especially avoiding duplicate `onSubmit`/`onChange` calls.
2. Pointer delivery in regular TUI mode and across terminal/multiplexer combinations remains environment-dependent; fullscreen enables mouse by default, regular mode does not expose an extension enable API.
3. The brief names APIs from another Pi revision. The notes intentionally report the installed v1.7.0 names and absences rather than inventing compatibility signatures.

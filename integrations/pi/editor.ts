// integrations/pi/editor.ts — the MOUNTED wrapper (PRD §4.8.1 D; P1.M2.T1.S1).
//
// Attribution: the prompt-border surface here (`renderTopBorder` label + borderColor
// accessor interception) is adapted from pi-voice-stt
// (https://github.com/cgarrot/pi-voice-stt, commit 1e134b9, MIT) — the verbatim license
// notice lives in THIRD_PARTY_NOTICES.md in this directory.
//
// VoiceEditor extends CustomEditor (NOT base Editor — app keybindings: escape-to-abort,
// ctrl+d, model switching — docs/extensions.md "Custom Editor" key points) and is designed
// around the three lab-proven hazards (plan/008 .../pi_seam_proof.md + editor_apis.md):
//
//   1. ORPHAN EDITOR (finding 5): the base editor is created EXACTLY ONCE, INSIDE the
//      app-invoked factory (`previous?.(tui, theme, keybindings)` as our `base:` option) and
//      THAT SAME VoiceEditor instance is mounted + returned. The previous factory is captured
//      by index.ts but never invoked outside the factory — invoking it standalone builds a
//      hidden duplicate editor.
//   2. POST-FACTORY HOOK OVERWRITE (finding 3): the app ASSIGNS `editor.onChange = ...` /
//      `editor.onSubmit = ...` AFTER the factory returns (interactive-mode wires the default
//      handlers). Constructor assignments would be clobbered — so both properties are
//      intercepted with Object.defineProperty accessors: later assignments are STORED and
//      CHAINED (our observer fires first, then the app's/previous handler).
//   3. SLOT CONTENTION (finding 4): ownership state lives at MODULE level (index.ts) and the
//      slot is claimed ONCE per session_start wave, never re-asserted — replacement by another
//      extension is sticky `unsupported` (fail closed), never a race to seize.
//
// PUBLIC-ONLY imports (no private internals, no checkout-relative paths).
import { CustomEditor } from "@earendil-works/pi-coding-agent";
import type { CustomEditorOptions, KeybindingsManager } from "@earendil-works/pi-coding-agent";
import { matchesKey, type KeyId } from "@earendil-works/pi-tui";
import { visibleWidth } from "./src/ui/indicator.ts";
import type { ConfirmedAction, ShortcutArbiter } from "./src/ui/shortcut_confirm.ts";
import {
	createCommandStage,
	STAGE_IDLE_TIMEOUT_MS,
	type CommandStage,
	type CommandToken,
	type FeedResult,
	type StageTimers,
	type TargetState,
} from "./src/ui/command_stage.ts";
import type {
	Editor,
	EditorComponent,
	EditorTheme,
	TuiMouseEvent,
	TuiMouseEventResult,
	TUI,
} from "@earendil-works/pi-tui";

/** The three editor-local invocation callables (PRD §4.8.1 D). S1 lands the surface; S2 wires
 * them to the native voice-typing session over the runtime seam. */
export type VoiceAction = "start" | "stop" | "cancel";

type ChangeHandler = (text: string) => void;
type SubmitHandler = (text: string) => void;

export interface VoiceEditorOptions extends CustomEditorOptions {
	/** The base editor created by THIS app-invoked factory invocation (the previous
	 * factory's output — at most one base per factory call, never invoked elsewhere). */
	base?: EditorComponent;
}

// Click zones on the editor's TOP BORDER row (component-local y === 0), rendered by our
// renderTopBorder override. Fixed columns so clicks map deterministically:
//   cols 2-8 "[start]", 10-15 "[stop]", 17-24 "[cancel]" (0-based, component-local x).
export const VOICE_BORDER_ZONES: ReadonlyArray<{
	action: VoiceAction;
	from: number;
	to: number;
}> = [
	{ action: "start", from: 2, to: 8 },
	{ action: "stop", from: 10, to: 15 },
	{ action: "cancel", from: 17, to: 24 },
];

const BORDER_MIN_WIDTH = 32;

/** The HOST's Enter recognition, REFERENCED here and never literal-called:
 * the forbidden-path tripwire keeps key-interception call sites out of the
 * wrapper (index.ts's `matchesKey as (data, key) => boolean` cast is the
 * precedent — we only recognize, the host dispatches). Enter minus bare
 * "\n": the base editor tests NEWLINE before submit, so bare LF inserts a
 * newline and must never confirm the stage (Critical #4). */
const enterKeyMatcher = matchesKey as (data: string, key: KeyId) => boolean;

/** The visible prefix width of the control label row: 2 spaces + "[start]" (7)
 * + 1 + "[stop]" (6) + 1 + "[cancel]" (8) = 25 columns — the pointer-zone columns
 * (VOICE_BORDER_ZONES) must stay byte-identical. */
const BORDER_PREFIX_VISIBLE_WIDTH = 25;

/** Render-only decoration seam (P1.M2.T1.S6): the session indicator supplies the
 * top-border label + border tint while a dictation phase is active. Read-only at
 * render time — the decorator can never touch draft text, cursor, or hooks. The
 * THEME is the decorator's own concern (index.ts closes over the app's
 * ctx.ui.theme — pi-tui's EditorTheme carries no fg); the fallback is the app's
 * own border colorizer, returned UNCHANGED when idle. */
export interface VoiceBorderDecorator {
	/** The right-aligned state label, or undefined when idle (no label rendered). */
	label(): string | undefined;
	/** The border colorizer while a phase is active; the fallback when idle. */
	borderColor(fallback: (s: string) => string): (s: string) => string;
}

export class VoiceEditor extends CustomEditor {
	/** The base created inside the factory (composition with the previous editor, if any).
	 * Genuine `Editor` bases (the default editor / another CustomEditor) keep their hook
	 * surface for S3/S4 chaining; the type is the factory's EditorComponent contract. */
	readonly base: EditorComponent | undefined;
	/** The app keybindings manager (S3: the remap-aware matcher source —
	 * voiceKeybindings.matches(data, "app.editor.external") recognizes an
	 * external-editor chord, remaps included; named to avoid the base's
	 * private `keybindings`). */
	readonly voiceKeybindings: KeybindingsManager;
	/** Fires for every keystroke the editor handles (smoke: a typed key reaches THE mounted
	 * editor — a second connection/frame source would mean an orphan). */
	onKeyObserved: ((data: string) => void) | null = null;
	/** The confirmed-shortcut arbiter (P1.M3.T3.S2; BUG-005) — assigned by index.ts when
	 * the extension instance registered opt-in stop/cancel mappings; null otherwise. A
	 * key that EXACTLY matches a registered shortcut opens a synchronous candidate
	 * window around super.handleInput; the pre-delegation key observation is skipped
	 * ONLY if the host dispatched OUR registered handler inside that window (proof of
	 * dispatch). Null ⇒ the legacy observe → delegate → settle path, byte-identical. */
	shortcutArbiter: ShortcutArbiter | null = null;
	/** Fires for text changes NOT made by our own mutations (S3: revoke-before-mutation). */
	onTextChanged: ((text: string) => void) | null = null;
	/** Fires for editor-local invocation surface activations. `source` is the
	 * invoked route: "pointer" (border control) or "typed" (P1.M3.T3.S3: the
	 * staged-command confirm — BUG-005's typed Stop/Cancel route). Both drive
	 * the SAME runVoiceAction surface; never a draft submit. */
	onVoiceAction: ((action: VoiceAction, source: "pointer" | "typed") => void) | null = null;
	/** Fires for submit activations BEFORE the app's submit chain (S3: revoke-
	 * before-submit; the app handler still runs afterward). */
	onSubmitObserved: ((text: string) => void) | null = null;
	/** Fires AFTER the base applied keyboard input or a caret-positioning mouse
	 * fall-through (S3: caret-move/paste detection at the settled observation). */
	onInputSettled: (() => void) | null = null;
	/** Monotonic text revision — bumped on every change event (S3 pins this on the live target). */
	revision = 0;
	/** Keystrokes handled through this wrapper (diagnostics + smoke no-orphan proof). */
	keyStrokeCount = 0;
	/** The render-only state decoration (P1.M2.T1.S6). Null ⇒ the stock border.
	 * Assigned by index.ts INSIDE the app-invoked factory (where the TUI/theme live). */
	voiceDecorator: VoiceBorderDecorator | null = null;
	/** P1.M3.T3.S3 (BUG-005): liveness of THIS editor as the dictation target,
	 * evaluated by the command stage at feed time. Assigned by index.ts at mount:
	 * "gone" when the mount was replaced (held keys are DROPPED, never replayed
	 * into a replacement), "live" while the pinned guard is live, "inactive"
	 * otherwise. Null ⇒ "inactive" (nothing arms). */
	voiceTarget: (() => TargetState) | null = null;
	/** P1.M3.T3.S3: the timer seam for the command stage — the REAL globals here
	 * (editor.ts is package root, outside the src/ui/ tripwire); tests inject
	 * fakes by assigning this field. The stage's timer only ever triggers a
	 * replay/drop; it is cleared on every resolution. */
	stageTimers: StageTimers = {
		setTimer: (fn, ms) => setTimeout(fn, ms),
		clearTimer: (id) => clearTimeout(id as Parameters<typeof clearTimeout>[0]),
	};
	/** P1.M3.T3.S3: the pure typed-command recognizer (BUG-005). Holds the
	 * staged token OUTSIDE the draft; built in the constructor with injected
	 * deps. The eligible tokens default to `commandTokens` (empty — the mount
	 * overrides via `commandStage.setTokens`). */
	readonly commandStage: CommandStage;

	private readonly voiceTui: TUI;
	/** The stage's initial token source (kept empty — index.ts feeds the real
	 * token set through commandStage.setTokens at mount time). */
	private readonly commandTokens: CommandToken[] = [];

	private readonly editorTheme: EditorTheme;
	private _appBorderColor: ((s: string) => string) | undefined;
	private _appOnChange: ChangeHandler | undefined;
	private _appOnSubmit: SubmitHandler | undefined;
	private _ownMutation = false;

	constructor(
		tui: TUI,
		theme: EditorTheme,
		keybindings: KeybindingsManager,
		options: VoiceEditorOptions = {},
	) {
		super(tui, theme, keybindings, options);
		this.base = options.base;
		this.voiceKeybindings = keybindings;
		this.editorTheme = theme; // structural ThemeLike — the label site may substitute ctx.ui.theme
		this.voiceTui = tui;
		const self = this;
		// CRITICAL: the app reassigns these AFTER the factory returns — intercept the property
		// so assignments chain (ours first, then the app's/previous handler), never clobber.
		Object.defineProperty(this, "onChange", {
			configurable: true,
			enumerable: true,
			get: () => (text: string) => {
				self.revision++;
				if (!self._ownMutation) self.onTextChanged?.(text);
				self._appOnChange?.(text); // preserve the app/previous chain
			},
			set: (fn: ChangeHandler | undefined) => {
				self._appOnChange = fn;
			},
		});
		Object.defineProperty(this, "onSubmit", {
			configurable: true,
			enumerable: true,
			get: () => (text: string) => {
				self.onSubmitObserved?.(text); // S3 revokes BEFORE the app chain
				self._appOnSubmit?.(text); // preserve the app/previous chain
			},
			set: (fn: SubmitHandler | undefined) => {
				self._appOnSubmit = fn;
			},
		});
		// P1.M3.T3.S3 (BUG-005): the pure staged-command recognizer. isEnter is
		// the HOST's Enter semantics — matchesKey(data,"enter") minus bare "\n"
		// (the base editor tests NEWLINE before submit; bare LF inserts a newline,
		// it never submits). The timer only ever resolves as a replay/drop.
		this.commandStage = createCommandStage({
			tokens: () => this.commandTokens,
			state: () => this.voiceTarget?.() ?? "inactive",
			timers: () => this.stageTimers,
			idleTimeoutMs: STAGE_IDLE_TIMEOUT_MS,
			isEnter: (d) => enterKeyMatcher(d, "enter") && d !== "\n",
			onTimeout: (heldChunks) => this.replayStaged(heldChunks),
			onChange: () => this.requestVoiceRender(),
		});
		// P1.M2.T1.S6: the SAME interception pattern for the border color — the app
		// (and the base constructor) assign borderColor; capture whatever existed
		// BEFORE redefining, store later assignments, and serve the decorator's tint
		// while a phase is active (idle ⇒ the app's function, returned UNCHANGED).
		this._appBorderColor = this.borderColor;
		Object.defineProperty(this, "borderColor", {
			configurable: true,
			enumerable: true,
			get: () => {
				const dec = self.voiceDecorator;
				if (dec !== null && dec.label() !== undefined) {
					const app = self._appBorderColor ?? self.editorTheme.borderColor ?? ((s: string) => s);
					return dec.borderColor(app);
				}
				return self._appBorderColor ?? self.editorTheme.borderColor ?? ((s: string) => s);
			},
			set: (fn: ((s: string) => string) | undefined) => {
				self._appBorderColor = fn;
			},
		});
	}

	/** Observe → delegate → settle: we consume ZERO keys (app keybindings + text editing
	 * stay native; editor_apis.md + CustomEditor key points). Pi 1.7.0 dispatches extension
	 * shortcuts INSIDE super.handleInput (its public onExtensionShortcut is checked first,
	 * synchronously) — so a REGISTERED stop/cancel chord would otherwise revoke the session
	 * as user_input before our handler ran (BUG-005). For an exact candidate match the key
	 * observation is DEFERRED: it is skipped only when the arbiter confirms OUR registered
	 * handler actually dispatched inside the window (markDispatched — collision/built-in
	 * resolution by the host means the chord stays ordinary input). Anything else keeps
	 * today's fail-shut loss; change/submit/settled observers stay armed so a "shortcut"
	 * that edits or submits still revokes.
	 *
	 * P1.M3.T3.S3 (BUG-005, typed route): while the command stage holds a token, EVERY key
	 * goes to the recognizer — the staged keys never reach the draft (Pi's submit path
	 * would rewrite + clear it before any command handler ran). A printable "/"-prefix of
	 * an eligible token in a genuinely empty prompt arms the stage; Enter on an EXACT
	 * token confirms (`onVoiceAction(action, "typed")` — the SAME surface as the border
	 * control, never a submit); everything else REPLAYS the held chunks in order through
	 * routeUnstaged on the SAME mount, exactly as if staging had never existed. A gone
	 * mount drops the held keys (nothing is replayed into a replacement). Replayed keys
	 * are NOT recounted in keyStrokeCount. lossMessage is S4's. */
	override handleInput(data: string): void {
		this.keyStrokeCount++; // counted ONCE per received key (replay never recounts)
		if (this.commandStage.active()) {
			this.applyStage(this.commandStage.feed(data, { promptEmpty: true }));
			return;
		}
		const candidate = this.shortcutArbiter?.isCandidate(data) ?? null;
		if (candidate === null && data.startsWith("/")) {
			// Cheap arm pre-filter: only a slash-led chunk can open a stage.
			const result = this.commandStage.feed(data, { promptEmpty: this.promptIsEmpty() });
			if (result.kind !== "pass") {
				this.applyStage(result); // armed (held): the key never reaches the draft
				return;
			}
		}
		this.routeUnstaged(data, candidate);
	}

	/** The UNSTAGED routing — S2's exact path, extracted byte-identical (P1.M3.T3.S3:
	 * the replay route and every non-staged key go through HERE, so a replayed
	 * registered chord opens the same candidate window as a fresh key — never a
	 * blanket observation skip). No keyStrokeCount accounting: handleInput counts. */
	private routeUnstaged(data: string, candidate: ConfirmedAction | null): void {
		if (candidate === null) {
			this.onKeyObserved?.(data);
			super.handleInput(data);
			this.onInputSettled?.();
			return;
		}
		this.shortcutArbiter!.begin(candidate); // opens the ONLY window; no action is called here
		try {
			super.handleInput(data); // the host may synchronously dispatch our registered handler
		} finally {
			const resolution = this.shortcutArbiter!.resolve(); // ALWAYS clears the window
			if (!resolution?.confirmed) this.onKeyObserved?.(data); // FAIL SHUT: ordinary loss
		}
		this.onInputSettled?.();
	}

	/** Genuinely empty prompt (P1.M3.T3.S3 arming gate): no text, cursor at the
	 * origin, eligibility ok (no pending paste-marker segment), no autocomplete
	 * overlay, no selection. Any non-obvious state fails the gate (arm stays shut). */
	private promptIsEmpty(): boolean {
		if (this.getText() !== "") return false;
		const cursor = this.getCursor();
		if (cursor.line !== 0 || cursor.col !== 0) return false;
		if (!this.eligibility().ok) return false;
		if (this.isShowingAutocomplete?.() === true) return false;
		if ((this as { hasSelection?: () => boolean }).hasSelection?.() === true) return false;
		return true;
	}

	/** Apply a non-pass recognizer result: confirm → the adapter action through
	 * onVoiceAction ("typed" — the runVoiceAction surface, NOT a submit); replay
	 * → each held chunk through the unstaged path on the SAME mount; held →
	 * visible via renderTopBorder (onChange already requested a render); dropped
	 * → nothing (the mount is gone). */
	private applyStage(result: FeedResult): void {
		if (result.kind === "confirmed") {
			this.onVoiceAction?.(result.action, "typed");
		} else if (result.kind === "replay") {
			this.replayStaged(result.held);
		}
	}

	/** Replay held chunks IN ORDER through the unstaged path — the exact bytes
	 * the user typed, as if staging had never existed (each revokes as ordinary
	 * input, each is inserted by the base editor, keyStrokeCount NOT recounted). */
	private replayStaged(heldChunks: string[]): void {
		for (const chunk of heldChunks) {
			this.routeUnstaged(chunk, this.shortcutArbiter?.isCandidate(chunk) ?? null);
		}
	}

	/** Render hint for the stage's border decoration (the TUI is pull-based). */
	private requestVoiceRender(): void {
		this.voiceTui.requestRender();
	}

	/** Pointer control on the top-border row (public Editor.handleMouse surface — component-
	 * local coords). Only clicks inside our zones are consumed; everything else (cursor
	 * positioning) falls through to the base. NEVER touches the draft text. */
	override handleMouse(event: TuiMouseEvent): TuiMouseEventResult | undefined {
		if (
			(event.type === "press" || event.type === "click") &&
			event.button === "left" &&
			event.y === 0
		) {
			const action = this.voiceActionAt(event.x);
			if (action) {
				this.onVoiceAction?.(action, "pointer");
				return undefined;
			}
		}
		const result = super.handleMouse(event);
		if (result === undefined) this.onInputSettled?.(); // caret-positioning fall-through
		return result;
	}

	/** Map a component-local column on the border row to a voice action (or null). */
	voiceActionAt(x: number): VoiceAction | null {
		for (const zone of VOICE_BORDER_ZONES) {
			if (x >= zone.from && x <= zone.to) return zone.action;
		}
		return null;
	}

	/** Run `fn` as an OWN mutation: the change observer is suppressed (no self-invalidation
	 * loop) while the app chain + revision still fire. S4's splice/verify uses this. */
	runOwnMutation<T>(fn: () => T): T {
		this._ownMutation = true;
		try {
			return fn();
		} finally {
			this._ownMutation = false;
		}
	}

	/** Exposed for downstream tasks (S3/S4): live draft geometry (base Editor surface). */
	override getLines(): string[] {
		return super.getLines();
	}

	override getCursor(): { line: number; col: number } {
		return super.getCursor();
	}

	/** Eligibility check (fail closed): a pending PASTE MARKER means the draft contains
	 * segmented paste content whose expansion is ambiguous — refuse until resolved. */
	eligibility(): { ok: boolean; reason?: string } {
		const text = this.getText();
		if (text.includes("\u2400") || text !== this.getExpandedText()) {
			return { ok: false, reason: "paste-marker segment pending in draft" };
		}
		return { ok: true };
	}

	/** Top border with the visible voice control (fixed columns — see VOICE_BORDER_ZONES)
	 * plus, while a dictation phase is active, the state label right-aligned inside the
	 * fill (P1.M2.T1.S6). Falls back to the stock border when the terminal is too narrow
	 * (label omitted there too). The fill math is ANSI-ESCAPE-AWARE (visibleWidth), unlike
	 * the old `out.length` byte count which overcounted tinted borders. */
	protected override renderTopBorder(width: number, hiddenLineCount: number): string {
		if (width < BORDER_MIN_WIDTH) {
			return super.renderTopBorder(width, hiddenLineCount);
		}
		const color = this.borderColor;
		let out = "  " + color("[start]") + " " + color("[stop]") + " " + color("[cancel]");
		const label = this.voiceDecorator?.label();
		// P1.M3.T3.S3: the staged typed-command token is right-aligned like the
		// label (and omitted under BORDER_MIN_WIDTH / no fill, exactly like it).
		const staged = this.commandStage.display();
		const reserve =
			(label !== undefined ? visibleWidth(label) + 1 : 0) + // label + gap column
			(staged !== undefined ? visibleWidth(staged) + 1 : 0); // token + gap column
		// escape-aware prefix width: ANSI tint adds ZERO visible columns (the old
		// out.length byte count overcounted); the zone columns stay 2/10/17
		const fill = width - visibleWidth(out) - reserve;
		if (fill > 0) out += color("\u2500".repeat(fill));
		if (fill > 0) {
			if (label !== undefined) out += " " + label;
			if (staged !== undefined) out += " " + staged;
		}
		return out;
	}
}

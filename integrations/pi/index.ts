// integrations/pi/index.ts — extension entry: mount + lifecycle + actions (PRD §4.8.1 D;
// P1.M2.T1.S1). Mounted wrapper foundation; the native session wiring lands in S2.
//
// SHIPPING RULES (editor_apis.md + the lab findings in pi_seam_proof.md):
//   - install ONCE per session_start wave (startup fires session_start more than once —
//     idempotent); NO deferred claim / re-assert / slot seizure. If a later wave observes the
//     slot replaced by another extension → STICKY unsupported (fail closed).
//   - the base editor is created EXACTLY ONCE INSIDE the app-invoked factory (the captured
//     previous factory is never invoked elsewhere — no orphan editor).
//   - resources (the native client) start in session_start — NEVER in the extension factory —
//     and are released by an idempotent session_shutdown handler.
//   - public-only imports; unsupported modes fail closed with a visible notice.
import type {
	ExtensionAPI,
	ExtensionContext,
	KeybindingsManager,
} from "@earendil-works/pi-coding-agent";
import type { Editor, EditorComponent, EditorTheme, TUI } from "@earendil-works/pi-tui";
import { matchesKey, type KeyId } from "@earendil-works/pi-tui";
import { VoiceEditor, type VoiceAction } from "./editor.ts";
import { createIndicator, type IndicatorTimers } from "./src/ui/indicator.ts";
import { onSessionState, resetSessionStateForTest, type SessionUiState } from "./src/ui/session-state.ts";
import {
	currentTargetGuard,
	currentVoiceClient,
	ensureVoiceClient,
	releaseVoiceClient,
	runVoiceAction,
	setNotifySink,
	setSpliceRender,
	setTargetGuardFactory,
	setVocabularyProfile,
	wireVoiceActions,
} from "./session.ts";
import { TargetGuard } from "./src/guard.ts";
import { registerMappings, type Mapping, type MappingHost } from "./src/ui/mappings.ts";
// P1.M2.T1.S5: the editor-local callables + the status widget (the non-shortcut
// route — no draft write, works from a nonempty draft).
import { createActions, type ActionResult, type VoiceActions } from "./actions.ts";
import type { CommandToken } from "./src/ui/command_stage.ts";
import {
	createShortcutArbiter,
	type ConfirmedAction,
	type ShortcutArbiter,
} from "./src/ui/shortcut_confirm.ts";

/** Mirrors the app's internal EditorFactory (not re-exported at the package root):
 * (tui, theme, keybindings) => EditorComponent (docs/extensions.md:3165-3173). */
type EditorFactory = (
	tui: TUI,
	theme: EditorTheme,
	keybindings: KeybindingsManager,
) => EditorComponent;

// Ownership state lives at MODULE level: pi re-fires session_start on startup/reload/resume
// waves and each wave may swap the editor instance — the seam survives the swap.
const state = {
	mounted: null as VoiceEditor | null,
	unsupported: false,
	factory: null as EditorFactory | null,
	notifiedMounted: false,
	// P1.M4.T5.S2: the vocabularyProfile misuse warning fires ONCE per process (a
	// later wave stays silent; resetStateForTest clears it for hermetic tests).
	vocabProfileWarned: false,
	// P1.M2.T1.S6: ONE indicator + state subscription per mount wave (disposed in
	// session_shutdown; the module-level state survives the wave swap).
	indicator: null as ReturnType<typeof createIndicator> | null,
	unsubscribe: null as (() => void) | null,
};

// P1.M3.T3.S2 (BUG-005): the confirmed-shortcut arbiter for THIS extension instance —
// created per createVoiceTypingExtension call (a reload re-imports the module, so a
// reload starts fresh), assigned onto the mounted editor at factory time, and reset in
// resetStateForTest. It holds no cross-turn state: the candidate window opens and
// resolves inside one synchronous handleInput call.
let shortcutArbiter: ShortcutArbiter | null = null;

// P1.M2.T1.S5: the LIVE editor-local actions (built per session_start wave, bound
// to the landed session.ts surface; disposed in session_shutdown). Exposed through
// the voiceActions() accessor so an embedder/UI picker can invoke dictation without
// a shortcut and without writing the draft.
let liveActions: VoiceActions | null = null;

/** The mounted extension's editor-local actions (start/stop/cancel), or null
 * outside a live session_start wave. These are the NON-SHORTCUT invocation route:
 * they act on the pinned editor through the native session path and never write
 * the draft (the typed-slash-command caveat does not apply to them). */
export function voiceActions(): VoiceActions | null {
	return liveActions;
}

/** Map one landed runVoiceAction outcome onto the fixed ActionResult contract.
 * The seed snapshot is the session layer's own target pin (S3 sendContext) — this
 * adapter never reads the editor. Reason mapping (contract in actions.ts):
 * start !sent ⇒ unsupported (no client) / busy (session live) / ineligible
 * (no target or pin refusal); stop/cancel on an idle session are normal no-ops
 * (ok=true, already_stopped / not_active — session.ts confirms with one info line). */
function runMapped(
	action: "start" | "stop" | "cancel",
	source?: string,
): ActionResult {
	const before = currentVoiceClient();
	const beforeState = before?.state ?? null;
	const { sent } = runVoiceAction(action, source);
	const id = currentVoiceClient()?.id ?? before?.id ?? undefined;
	if (action === "start") {
		if (sent) return { action, ok: true, reason: "started", id };
		if (before === null) return { action, ok: false, reason: "unsupported", id };
		if (beforeState !== null && beforeState !== "idle") {
			return { action, ok: false, reason: "busy", id };
		}
		return { action, ok: false, reason: "ineligible", id };
	}
	if (action === "stop") {
		return sent
			? { action, ok: true, reason: "stopped", id }
			: { action, ok: true, reason: "already_stopped", id };
	}
	return sent
		? { action, ok: true, reason: "cancelled", id }
		: { action, ok: true, reason: "not_active", id };
}

// P1.M3.T3.S3 (BUG-005): the eligible TYPED-command tokens — the two built-ins
// are ON by default (they are only ever recognized in a live session's genuinely
// empty prompt, input that today is a guaranteed user_input loss, so they cannot
// collide with host keybindings). Registered stop/cancel alias command names join
// at factory time; /voice-start is NEVER staged (Critical #6). The mount feeds
// this set to the editor's command stage (editor.commandStage.setTokens).
const BUILTIN_TOKENS = [
	{ action: "stop", name: "voice-stop" },
	{ action: "cancel", name: "voice-cancel" },
] as const satisfies readonly CommandToken[];
let commandTokens: readonly CommandToken[] = [...BUILTIN_TOKENS];

/** Test-only timer seam for the indicator (undefined ⇒ the global timers). Injected
 * BEFORE the session_start wave that mounts the editor (the factory reads it). */
let indicatorTimers: IndicatorTimers | undefined;
export function setIndicatorTimersForTest(timers: IndicatorTimers | undefined): void {
	indicatorTimers = timers;
}

/** True when the UI state maps onto an indicator phase (ended/idle clear it). */
function isIndicatorPhase(s: SessionUiState): s is "starting" | "listening" | "finishing" {
	return s === "starting" || s === "listening" || s === "finishing";
}

/** Test-only: reset module ownership state (hermetic unit tests import this module fresh
 * per process, so this only matters for multi-scenario runs). */
export function resetStateForTest(): void {
	state.mounted = null;
	state.unsupported = false;
	state.factory = null;
	state.notifiedMounted = false;
	state.vocabProfileWarned = false;
	releaseVoiceClient(); // P1.M2.T1.S2: the module-level client must not leak across tests
	// P1.M2.T1.S6: the indicator + state registry must not leak across tests either.
	state.indicator?.dispose();
	state.indicator = null;
	state.unsubscribe?.();
	state.unsubscribe = null;
	shortcutArbiter = null; // P1.M3.T3.S2: the arbiter must not leak across tests
	commandTokens = [...BUILTIN_TOKENS]; // P1.M3.T3.S3: staged tokens reset to the built-ins
	liveActions?.dispose(); // P1.M2.T1.S5: the actions + widget must not leak across tests
	liveActions = null;
	resetSessionStateForTest();
}

function invokeAction(
	action: VoiceAction,
	source: "pointer" | "typed" | "command",
): { notify: string; sent: boolean } {
	// P1.M2.T1.S2: the stub is GONE — the editor-local route drives the SAME native v1
	// session as the commands (runVoiceAction; failures surface via the client callbacks).
	return runVoiceAction(action, source);
}

function mountEditor(ctx: ExtensionContext): void {
	// Capture the previous factory — NEVER invoke it outside the app-invoked factory.
	const previous: EditorFactory | undefined = ctx.ui.getEditorComponent();
	const factory: EditorFactory = (tui, theme, keybindings) => {
		// The base is created HERE, exactly once per factory invocation, and the SAME
		// VoiceEditor instance is mounted + returned (no orphan).
		const base = previous ? previous(tui, theme, keybindings) : undefined;
		const editor = new VoiceEditor(tui, theme, keybindings, {
			base: base as Editor | undefined,
		});
		state.mounted = editor;
		// P1.M3.T3.S3 (BUG-005): the typed-command stage rides the mount — mount
		// identity + guard liveness are evaluated at FEED time (a replaced/unmounted
		// slot reads "gone": held keys are dropped, never replayed into a
		// replacement), and the token set is the module's current built-ins+aliases.
		editor.voiceTarget = () =>
			state.mounted !== editor
				? "gone"
				: currentTargetGuard()?.live === true
					? "live"
					: "inactive";
		editor.commandStage.setTokens(commandTokens);
		// P1.M3.T3.S2 (BUG-005): the arbiter rides the mount — it was created at
		// extension-init so opt-in setKeys lands BEFORE any wave mounts the editor.
		editor.shortcutArbiter = shortcutArbiter;
		// P1.M2.T1.S6: the state indicator lives HERE (the factory is where the TUI +
		// app theme are reachable) — created once per mount wave, subscribed to the
		// session-state registry, disposed in session_shutdown. The label/tint render
		// with the APP's Theme (ctx.ui.theme — pi-tui's EditorTheme has no fg); the
		// timer only requestRender()s (tripwire-enforced).
		const uiTheme = ctx.ui.theme;
		const indicator = createIndicator({
			requestRender: () => tui.requestRender(),
			timers: indicatorTimers,
		});
		editor.voiceDecorator = {
			label: () => indicator.label(uiTheme),
			borderColor: (fallback) => indicator.borderColor(uiTheme, fallback),
		};
		state.indicator = indicator;
		state.unsubscribe = onSessionState((s) =>
			indicator.setPhase(isIndicatorPhase(s) ? s : null),
		);
		// P1.M2.T1.S4: the verified splice's render refresh — the factory closure
		// is where the TUI instance lives (ctx invalidate() is a no-op after
		// programmatic edits; tui.requestRender() is the proven surface).
		setSpliceRender(() => tui.requestRender());
		// P1.M2.T1.S3: the pinned-target guard factory — EVERY explicit Start
		// builds a FRESH guard over THIS editor instance (a revoked guard never
		// resurrects; sticky). The mount adapter reads module state, so slot
		// replacement/unmount flips validity without resnapshotting.
		setTargetGuardFactory(() => {
			return new TargetGuard({
				mount: {
					instance: () => state.mounted,
					checkMounted: () => state.mounted === editor,
					valid: () => state.mounted === editor && !state.unsupported,
				},
				editor,
				client: () => currentVoiceClient(),
			});
		});
		editor.onVoiceAction = (action, source) => {
			const { notify } = invokeAction(action, source);
			ctx.ui.notify(notify, "info");
		};
		return editor; // same instance mounted
	};
	state.factory = factory;
	ctx.ui.setEditorComponent(factory);
}

export interface VoiceTypingExtensionOptions {
	/** P1.M3.T3.S2 (BUG-005): STRICTLY opt-in shortcut/command mappings (the same
	 * shape as registerMappings). Empty/absent ⇒ NOTHING is registered (the
	 * no-default policy: no env var, no daemon setting, no key claims). Stop/cancel
	 * shortcuts dispatch through the confirming wrapper — the host must synchronously
	 * run OUR registered handler inside the edited key's window, or the chord stays
	 * ordinary input (fail shut). Start shortcuts work only from idle (no live guard
	 * exists mid-session, so a Start chord during dictation revokes as ordinary input). */
	mappings?: Mapping[];
	/** P1.M4.T5.S2 (PRD §4.11): the vocabulary profile pinned for THIS extension's
	 * sessions — a name from `voicectl vocab list`, "default", or "off". Alias:
	 * `vocabulary_profile` (camelCase wins when both are set). Sent on editor-start
	 * ONLY when set (a default frame stays byte-identical); `voicectl start --vocab`
	 * still beats it, and it beats the saved `voicectl vocab use` selection. Mis-typed
	 * (non-string or empty) ⇒ ONE warning, ignored — dictation keeps working. No env
	 * var, no daemon setting, no default (the no-default policy). */
	vocabularyProfile?: string;
	/** Alias of `vocabularyProfile` (the wire field's own spelling). */
	vocabulary_profile?: string;
}

/** Named factory — the opt-in route (P1.M3.T3.S2): a tiny wrapper extension imports
 * this and passes options.mappings; behavior is otherwise identical to the default
 * extension (mount + lifecycle + commands). Holds the ENTIRE extension body so the
 * opt-in mappings register through the SAME session_start wiring. */
export function createVoiceTypingExtension(
	pi: ExtensionAPI,
	options: VoiceTypingExtensionOptions = {},
): void {
	// P1.M3.T3.S2 (BUG-005): the arbiter exists before any mount wave (the opt-in
	// setKeys below runs at init; the factory only assigns it onto the editor). The
	// matcher is the HOST's own chord normalization (pi-tui matchesKey — the same
	// matcher that dispatches extension shortcuts, so candidate recognition is exactly
	// consistent with host dispatch). It is REFERENCED, never called, here: the host
	// dispatches; we only recognize. The cast widens matchesKey's KeyId parameter for
	// the arbiter's injected seam.
	shortcutArbiter = createShortcutArbiter({
		matches: matchesKey as (data: string, key: string) => boolean,
	});
	// P1.M3.T3.S3: this factory instance stages exactly the built-ins plus any
	// stop/cancel alias commands registered below (a second factory call in one
	// process starts from the built-ins again; resetStateForTest resets too).
	commandTokens = [...BUILTIN_TOKENS];
	pi.on("session_start", (_event, ctx) => {
		try {
			// Fail closed outside the TUI (print/rpc/json never build the editor factory).
			if (ctx.mode !== "tui") return;
			// Sticky unsupported: another extension replaced the editor slot on a previous
			// wave — never re-claim (no race to seize the slot; fail closed + explain).
			if (state.unsupported) return;
			// Replacement detection on THIS wave: the getter returns the CURRENT factory.
			const current = ctx.ui.getEditorComponent();
			if (state.factory && current !== state.factory) {
				state.unsupported = true;
				ctx.ui.notify(
					"voice-typing: editor slot was replaced by another extension — staying out (fail closed)",
					"warning",
				);
				return;
			}
			// Idempotent per wave: our factory is already installed → nothing to do.
			if (state.factory && current === state.factory) return;
			mountEditor(ctx);
			if (!state.notifiedMounted) {
				state.notifiedMounted = true;
				ctx.ui.notify("voice-typing: voice editor mounted", "info");
			}
			// BUG-008: NO socket is opened here. The native client (ensureVoiceClient,
			// below) is the ONLY production resource — it dials lazily on the first eligible
			// Start and is released in session_shutdown. Startup, /reload waves and ordinary
			// input MUST produce zero daemon-socket traffic (the smoke asserts this).
			// P1.M2.T1.S2: surface the native client's visible warnings/notices through
			// THIS session's ui, and create the (module-level) client — it does NOT connect
			// here (lazy connect on the first start; one session per lifetime).
			setNotifySink((msg, level) => ctx.ui.notify(msg, level));
			// P1.M4.T5.S2: resolve the vocabulary-profile pin per wave (next to the
			// notify wiring so it refreshes on each session_start). camelCase wins over
			// the `vocabulary_profile` alias; a mis-typed value warns ONCE and is
			// ignored (dictation keeps working — Neovim parity, README:455). No env var,
			// no default: unset ⇒ the key never rides the frame (byte-identical default).
			const raw = options.vocabularyProfile ?? options.vocabulary_profile; // P1.M1.T4.S1: trim like Neovim (actions.lua) — "  " ⇒ ignored+warned, " linux " ⇒ "linux"
			const profile = typeof raw === "string" ? raw.trim() : raw;
			if (profile !== undefined && (typeof profile !== "string" || profile === "")) {
				if (!state.vocabProfileWarned) {
					state.vocabProfileWarned = true;
					ctx.ui.notify(
						"voice-typing: vocabularyProfile ignored — expected a non-empty profile name",
						"warning",
					);
				}
				setVocabularyProfile(undefined);
			} else {
				setVocabularyProfile(profile);
			}
			ensureVoiceClient();
			// P1.M2.T1.S5: the editor-local callables + the status widget — the
			// non-shortcut invocation route (PRD §4.8.1 D). Bound to the LANDED session
			// surface; the widget follows the session-state registry feed. The notify
			// dep is intentionally SILENT here: session.ts owns every user-facing line
			// (the single-notice law — its sink IS ctx.ui.notify), so an actions-layer
			// line would double it. The hint/refusal CONTRACT stays in actions.ts
			// (unit-proven) for embedders whose session layer is silent, and for S6's
			// UI pieces.
			liveActions?.dispose(); // idempotent per wave (a swap wave rebuilds)
			liveActions = createActions({
				session: {
					start: async (_seed, source) => runMapped("start", source),
					stop: () => runMapped("stop"),
					cancel: () => runMapped("cancel"),
					onState: (cb) =>
						onSessionState((s) => {
							cb(s);
						}),
					onEnd: (cb) =>
						onSessionState((s, d) => {
							if (s !== "ended") return;
							cb({
								reason: d.reason ?? "unknown",
								recoverable: d.recoverable ?? false,
								id: currentVoiceClient()?.id ?? "",
							});
						}),
				},
				revokeLocal: () => {
					// The S3 sticky invalidation — MUST complete before the cancel frame
					// is written (the ordering law, test-pinned in actions.test.ts).
					// "user_input": the user's explicit cancel (the guard's vocabulary has
					// no dedicated cancel code; the sticky effect is what matters).
					currentTargetGuard()?.revoke("user_input");
				},
				notify: () => {
					/* silent in production — see the single-notice note above */
				},
				ui: { setWidget: (name, lines) => ctx.ui.setWidget(name, lines) },
			});
		} catch (err) {
			// ONE error line; never break pi's session start.
			console.error("voice-typing: session_start setup failed:", err);
		}
	});

	pi.on("session_shutdown", (_event, ctx) => {
		// Idempotent release: hooks/timers live on the editor instance (dropped with the
		// wave); the native client's socket is closed by releaseVoiceClient below.
		// Ownership state is module-level and survives.
		// P1.M2.T1.S5: the actions + status widget die with the wave (the widget is
		// cleared through the captured ctx.ui — idempotent).
		liveActions?.dispose();
		liveActions = null;
		releaseVoiceClient(); // P1.M2.T1.S2: idempotent native-session release (revokes the pinned target: shutdown; P1.M2.T1.S6: state → idle)
		// P1.M2.T1.S6: this wave's indicator is disposed — timer stopped, no further
		// requestRender, no lingering tint; the state subscription is cancelled.
		state.indicator?.dispose();
		state.indicator = null;
		state.unsubscribe?.();
		state.unsubscribe = null;
		state.mounted = null;
		setTargetGuardFactory(null); // P1.M2.T1.S3: this wave's target factory is gone
		setSpliceRender(null); // P1.M2.T1.S4: this wave's render surface is gone
		// NOTE: `unsupported` is intentionally sticky across waves; a /reload re-evaluates
		// this module (fresh state) so a reload can legitimately retry the mount.
	});

	// Editor-local invocation callables, ALSO exposed as commands (typing /voice-* into a
	// NONEMPTY draft changes/submits it — so commands are a convenience route, not the
	// native surface; the editor-local pointer control is the draft-safe route).
	// P1.M2.T1.S2: the S1 stub bodies are REPLACED — the commands drive the native v1
	// session client (same names, same surface; S1's wrapper test pins the names).
	wireVoiceActions(pi);
	// P1.M3.T3.S2 (BUG-005): opt-in shortcut registration — registerMappings (the
	// validated helper, src/ui/mappings.ts) is STILL the only registration path, and
	// ONLY an explicit options.mappings reaches it. The default extension (empty
	// options) registers NOTHING: no env var, no daemon setting, no default chords —
	// claiming keys by default would collide with other extensions (the old policy,
	// kept). Opted-in shortcut handlers run through the CONFIRMING wrapper:
	// markDispatched FIRST (proof the host dispatched us synchronously inside
	// super.handleInput), THEN the action — so even a throwing action counts as
	// dispatched and the chord is never re-processed as ordinary input. Only
	// stop/cancel keys become arbiter candidates (start has no live guard while
	// idle — a Start chord mid-session revokes as ordinary input, fail shut). A
	// chord Pi resolves to another extension, a restricted built-in conflict, or a
	// consumed-without-dispatch stays ordinary input and revokes exactly as before
	// (guard.ts is untouched — the fail-shut path IS the ordinary-loss path).
	if (options.mappings?.length && shortcutArbiter !== null) {
		// registerMappings consumes a structural MappingHost; adapt pi's real API
		// (async command handlers, KeyId shortcut keys) onto it — forwarding only,
		// no behavior change (the parse-validated canonical key id IS a KeyId).
		const mappingHost: MappingHost = {
			registerShortcut: (key, def) =>
				pi.registerShortcut(key as KeyId, {
					description: def.description,
					handler: () => def.handler(),
				}),
			registerCommand: (name, def) =>
				pi.registerCommand(name, {
					description: def.description,
					handler: async () => def.handler(),
				}),
		};
		const registration = registerMappings(mappingHost, options.mappings, (action) => {
			if (action !== "start") shortcutArbiter?.markDispatched(action);
			return runVoiceAction(action);
		});
		shortcutArbiter.setKeys(
			registration.keys.filter(
				(k): k is { action: ConfirmedAction; key: string } => k.action !== "start",
			),
		);
		// P1.M3.T3.S3 (BUG-005): the registered alias COMMAND names join the typed
		// staging set (start commands excluded — Critical #6: native Start stays
		// native; a typed start during a live session stays ordinary input).
		commandTokens = [
			...BUILTIN_TOKENS,
			...registration.commands.filter(
				(c): c is typeof c & { action: "stop" | "cancel" } => c.action !== "start",
			),
		];
	}
}

/** The DEFAULT extension: empty options — ZERO shortcuts registered, ZERO arbiter
 * keys (the no-default policy; the mounted wrapper + commands are unchanged). */
export default function voiceTypingPiExtension(pi: ExtensionAPI): void {
	createVoiceTypingExtension(pi);
}
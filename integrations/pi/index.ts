// integrations/pi/index.ts — extension entry: mount + lifecycle + actions (PRD §4.8.1 D;
// P1.M2.T1.S1). Mounted wrapper foundation; the native session wiring lands in S2.
//
// SHIPPING RULES (editor_apis.md + the lab findings in pi_seam_proof.md):
//   - install ONCE per session_start wave (startup fires session_start more than once —
//     idempotent); NO deferred claim / re-assert / slot seizure. If a later wave observes the
//     slot replaced by another extension → STICKY unsupported (fail closed).
//   - the base editor is created EXACTLY ONCE INSIDE the app-invoked factory (the captured
//     previous factory is never invoked elsewhere — no orphan editor).
//   - resources (the runtime seam) start in session_start — NEVER in the extension factory —
//     and are released by an idempotent session_shutdown handler.
//   - public-only imports; unsupported modes fail closed with a visible notice.
import * as fs from "node:fs";
import type {
	ExtensionAPI,
	ExtensionContext,
	KeybindingsManager,
} from "@earendil-works/pi-coding-agent";
import type { Editor, EditorComponent, EditorTheme, TUI } from "@earendil-works/pi-tui";
import { VoiceEditor, type VoiceAction } from "./editor.ts";
import { SocketPeerRuntime, xdgControlSocketPath, type EditorRuntime } from "./runtime.ts";
import { createIndicator, type IndicatorTimers } from "./src/ui/indicator.ts";
import { onSessionState, resetSessionStateForTest, type SessionUiState } from "./src/ui/session-state.ts";
import {
	currentVoiceClient,
	ensureVoiceClient,
	releaseVoiceClient,
	runVoiceAction,
	setNotifySink,
	setSpliceRender,
	setTargetGuardFactory,
	wireVoiceActions,
} from "./session.ts";
import { TargetGuard } from "./src/guard.ts";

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
	runtime: null as EditorRuntime | null,
	factory: null as EditorFactory | null,
	notifiedMounted: false,
	// P1.M2.T1.S6: ONE indicator + state subscription per mount wave (disposed in
	// session_shutdown; the module-level state survives the wave swap).
	indicator: null as ReturnType<typeof createIndicator> | null,
	unsubscribe: null as (() => void) | null,
};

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
	if (state.runtime) state.runtime.close();
	state.runtime = null;
	state.factory = null;
	state.notifiedMounted = false;
	releaseVoiceClient(); // P1.M2.T1.S2: the module-level client must not leak across tests
	// P1.M2.T1.S6: the indicator + state registry must not leak across tests either.
	state.indicator?.dispose();
	state.indicator = null;
	state.unsubscribe?.();
	state.unsubscribe = null;
	resetSessionStateForTest();
}

function invokeAction(
	action: VoiceAction,
	source: "pointer" | "command",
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
		editor.onKeyObserved = (data) => {
			// Smoke/no-orphan telemetry: one frame per keystroke from THE mounted editor only.
			if (state.runtime?.connected) {
				state.runtime.send(JSON.stringify({ type: "key", length: data.length }));
			}
		};
		editor.onTextChanged = () => {
			if (state.runtime?.connected) {
				state.runtime.send(
					JSON.stringify({ type: "change", revision: editor.revision }),
				);
			}
		};
		editor.onVoiceAction = (action, source) => {
			const { notify } = invokeAction(action, source);
			ctx.ui.notify(notify, "info");
		};
		return editor; // same instance mounted
	};
	state.factory = factory;
	ctx.ui.setEditorComponent(factory);
}

export default function voiceTypingPiExtension(pi: ExtensionAPI): void {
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
				ctx.ui.notify("voice-typing: voice editor mounted (S1)", "info");
			}
			// Runtime seam: connect to the peer if one is listening at the canonical XDG
			// path (the smoke's mock peer in S1; the real daemon socket from S2 on). Started
			// HERE in session_start (never from the factory); released in session_shutdown.
			try {
				const sockPath = xdgControlSocketPath();
				if (fs.existsSync(sockPath)) {
					const rt = new SocketPeerRuntime(sockPath);
					state.runtime = rt;
					void rt.connect().then((ok) => {
						if (!ok && state.runtime === rt) state.runtime = null;
					});
				}
			} catch {
				// No XDG_RUNTIME_DIR: the seam stays offline; the editor keeps working.
			}
			// P1.M2.T1.S2: surface the native client's visible warnings/notices through
			// THIS session's ui, and create the (module-level) client — it does NOT connect
			// here (lazy connect on the first start; one session per lifetime).
			setNotifySink((msg, level) => ctx.ui.notify(msg, level));
			ensureVoiceClient();
		} catch (err) {
			// ONE error line; never break pi's session start.
			console.error("voice-typing: session_start setup failed:", err);
		}
	});

	pi.on("session_shutdown", (_event, _ctx) => {
		// Idempotent release: hooks/timers live on the editor instance (dropped with the
		// wave) + the runtime transport. Ownership state is module-level and survives.
		const rt = state.runtime;
		state.runtime = null;
		rt?.close();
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
	// No registerShortcut mappings by default: shortcuts are opt-in and user-chosen (S5
	// ships the installer choices). Adding one here would claim keys other extensions use.
	// P1.M2.T1.S6: the validated opt-in helper is src/ui/mappings.ts registerMappings
	// (parseKeybind/parseMapping + the slash-command hazard) — still NOT called here.
}

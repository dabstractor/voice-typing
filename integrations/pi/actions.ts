// integrations/pi/actions.ts — the editor-local action callables + the state→text
// contract (PRD §4.8.1 D/E; P1.M2.T1.S5).
//
// WHY THIS EXISTS (the invocation caveat, architecture/editor_apis.md): a slash
// command TYPED into the pinned draft changes/submits that draft, so a slash-only
// Start can never use a nonempty draft and a typed Stop is not proof of a native
// one. These callables are the non-shortcut route: they act on the live mounted
// editor through the SAME session path the commands use, without ever writing the
// draft (the seed snapshot is read by the session layer's target pin — nothing is
// inserted before the first verified splice).
//
// LAWS (all test-pinned in test/actions.test.ts):
//   - ORDERING (S3's sticky invalidation precedes the wire): cancel() flips the
//     local revoke FIRST, THEN writes the session cancel — a queued callback or an
//     in-flight splice observes a dead target before any abort frame leaves. stop()
//     NEVER revokes: the editor stays the delivery sink until the session's ended.
//   - NO QUEUE. A busy/unsupported/ineligible start is surfaced ONCE as a fixed
//     reason and dropped — the user retries explicitly (PRD §4.8.1 C: no automatic
//     restart, no handoff).
//   - SANITIZED HINTS. recoveryHint() carries a FIXED reason code + the session id
//     ONLY — never draft text, never transcripts, never exception text. Unknown
//     end reasons collapse to the fixed "error" code (a marker string can never
//     pass through).
//   - ONE TERMINAL HINT. A clean stop (stopped/idle/cancelled, non-recoverable)
//     never hints; an abnormal or recoverable end clears the widget and hints
//     exactly once.
//
// COMPOSITION NOTE (this tree evolved past the S5 snapshot — S2/S6 landed the
// session notices and the indicator): the session layer (session.ts) already emits
// the single user-facing loss/end/reject notice (lossMessage/endMessage — the
// single-notice law). createActions' notify dep therefore stays SILENT in the
// production index.ts binding (pass a recorder in tests); recoveryHint() is the
// shared template the widget contract and S6's UI pieces attach to.
//
// Public-only imports; no editor access, no socket access, no environment reads.
import type { SessionUiState } from "./src/ui/session-state.ts";
import { renderWidget, clearWidget, WIDGET_NAME } from "./status-widget.ts";

export type { SessionUiState };

/** The fixed reason codes an action can report. These are CONTRACT, not prose:
 * UI surfaces may switch on them; unknown values never originate here. */
export type ActionReason =
	| "started"
	| "busy"
	| "unsupported"
	| "ineligible"
	| "not_active"
	| "stopped"
	| "cancelled"
	| "already_stopped";

export type ActionName = "start" | "stop" | "cancel";

/** One action outcome. `ok` mirrors whether the requested transition was engaged
 * (a normal no-op — e.g. cancelling an idle session — is ok=true with reason
 * "not_active"/"already_stopped": it confirms once and asks for nothing). */
export interface ActionResult {
	action: ActionName;
	ok: boolean;
	reason: ActionReason;
	/** The session id the action applied to (absent when no session exists). */
	id?: string;
}

/** A terminal session report. `reason` is a fixed code (see KNOWN_END_REASONS);
 * `recoverable` means the daemon still holds unconfirmed text for `id`. */
export interface EndInfo {
	reason: string;
	recoverable: boolean;
	id: string;
}

/** End reasons this contract KNOWS (fixed vocabulary: session.ts's end/loss/
 * reject codes). Anything else renders as "error" — never echoed verbatim. */
export const KNOWN_END_REASONS: readonly string[] = [
	"stopped",
	"idle",
	"cancelled",
	"target_lost",
	"disconnected",
	"timeout",
	"delivery_failed",
	"load_failed",
	"shutdown",
	"unsupported",
	"busy",
	"duplicate_id",
];

/** End reasons that are CLEAN endings — the user (or a graceful drain) asked for
 * them, nothing was lost, no hint is warranted. */
const CLEAN_END_REASONS: readonly string[] = ["stopped", "idle", "cancelled"];

/** The one-line indicator text for a UI state. idle shows the available actions
 * (the non-shortcut control), the active phases show the phase, ended renders as
 * empty (the widget is cleared rather than drawn). */
export function indicatorText(state: SessionUiState): string {
	switch (state) {
		case "starting":
			return "● Starting…";
		case "listening":
			return "● Listening";
		case "finishing":
			return "● Finishing";
		case "ended":
			return "";
		case "idle":
			return "○ voice-typing: Start · Stop · Cancel";
	}
}

/** The sanitized loss/recovery hint (fixed template; the reason code and the
 * session id are the ONLY variables). Unknown reasons collapse to "error" so a
 * raw exception/seed/transcript can never ride the hint into the UI. */
export function recoveryHint(end: EndInfo): string {
	const reason = KNOWN_END_REASONS.includes(end.reason) ? end.reason : "error";
	return `Dictation stopped: ${reason}. Start again here. Unconfirmed text: \`voicectl recover ${end.id}\``;
}

/** The session surface actions.ts needs (structural; the index.ts binding adapts
 * the landed session.ts onto it). `start` receives the source tag for provenance
 * and a seed snapshot slot the landed session layer fills from its own target pin
 * (this module never reads the editor). */
export interface ActionDeps {
	session: {
		start(seed: string, source: string): Promise<ActionResult>;
		stop(): ActionResult;
		cancel(): ActionResult;
		/** Subscribe to UI-state transitions (starting/listening/finishing/…).
		 * Returns the unsubscribe function. */
		onState(cb: (s: SessionUiState) => void): () => void;
		/** Subscribe to terminal reports. Returns the unsubscribe function. */
		onEnd(cb: (e: EndInfo) => void): () => void;
	};
	/** The S3 sticky invalidation (TargetGuard.revoke). MUST complete before the
	 * cancel frame is written — the ordering law below. */
	revokeLocal(): void;
	/** The sanitized feedback channel. The production binding may keep this silent
	 * when the session layer already emits the single user-facing notice. */
	notify(msg: string, level: "info" | "warning" | "error"): void;
	/** The widget host (ctx.ui's setWidget surface, structural). */
	ui: { setWidget(name: string, lines: string[] | undefined): void };
}

/** The editor-local callables. The same objects route the widget, an opt-in
 * mapping, or an embedder — the source tag travels for provenance only. */
export interface VoiceActions {
	start(source: "widget" | "mapping" | "command"): Promise<ActionResult>;
	stop(): ActionResult;
	cancel(): ActionResult;
	/** Unsubscribe + clear the widget (idempotent; session_shutdown calls it). */
	dispose(): void;
}

/** Fixed refusal lines — one per failure reason, no variable parts. */
const REFUSAL_LINES: Record<string, string> = {
	busy: "voice-typing: dictation is already active — stop it first (nothing was queued)",
	unsupported:
		"voice-typing: dictation is not supported here (the running daemon has no native editor sessions)",
	ineligible:
		"voice-typing: dictation refused for this editor state — nothing was armed",
};

/** Build the editor-local actions + wire the status widget to the session's
 * state/end feeds. Never reads the editor, the socket, or the environment:
 * everything arrives injected, which is what keeps the whole contract unit-testable. */
export function createActions(deps: ActionDeps): VoiceActions {
	let disposed = false;

	// The widget starts at idle (the always-visible non-shortcut control).
	if (!disposed) deps.ui.setWidget(WIDGET_NAME, renderWidget("idle"));

	const unsubs: Array<() => void> = [
		// Widget text follows the session's state transitions exactly (render-only);
		// "ended" CLEARS the widget (removal — not an empty drawn widget).
		deps.session.onState((s) => {
			if (disposed) return;
			deps.ui.setWidget(WIDGET_NAME, s === "ended" ? undefined : renderWidget(s));
		}),
		// Terminal: clear the widget; hint ONCE on an abnormal or recoverable end.
		deps.session.onEnd((e) => {
			if (disposed) return;
			clearWidget(deps.ui);
			const clean = CLEAN_END_REASONS.includes(e.reason);
			if (!clean || e.recoverable) {
				deps.notify(recoveryHint(e), "warning");
			}
		}),
	];

	return {
		async start(source): Promise<ActionResult> {
			if (disposed) {
				return { action: "start", ok: false, reason: "unsupported" };
			}
			const r = await deps.session.start("", source);
			if (!r.ok) {
				// Never queued, never retried: one visible line, explicit retry.
				deps.notify(REFUSAL_LINES[r.reason] ?? REFUSAL_LINES.ineligible, "warning");
			}
			return r;
		},
		stop(): ActionResult {
			// Graceful: the in-flight final may still land (the editor stays the
			// sink until the session's ended) — revoke() is deliberately NOT called.
			const r = deps.session.stop();
			return { ...r, action: "stop" };
		},
		cancel(): ActionResult {
			// ORDERING LAW: the sticky local invalidation completes BEFORE the
			// cancel frame is written (queued callbacks re-check a dead target;
			// an in-flight splice aborts on TargetLostError). Then abort on the wire.
			deps.revokeLocal();
			const r = deps.session.cancel();
			return { ...r, action: "cancel" };
		},
		dispose(): void {
			if (disposed) return; // idempotent (session_shutdown may fire per wave)
			disposed = true;
			for (const u of unsubs) u();
			clearWidget(deps.ui);
		},
	};
}

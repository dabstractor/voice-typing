// integrations/pi/session.ts — the voice actions wired to the native v1 session client
// (PRD §4.8.1 B; P1.M2.T1.S2). This REPLACES S1's "no session" stub behavior: the
// voice-start/stop/cancel surface now drives NativeSessionClient over the REAL node:net
// transport to the daemon's owner-only control socket.
//
// Scope guard: this module does NOT implement P1.M2.T1.S3's live-target pinning, S4's
// splice/verify/pad logic (onOffer is its hook — it ack()s ONLY after a verified edit),
// S5's installer, or S6's UI. It exposes the client + its callbacks and renders the
// VISIBLE loss/recovery warnings (PRD §4.8.1 C: a loss is always surfaced, with the
// `voicectl recover <id>` hint — never silent, never retried).
//
// No fallback exists BY DESIGN: if the daemon is unreachable or the session is lost,
// nothing is typed, nothing is retried, and the user sees exactly one warning.
import type { Clock, ClientCallbacks, SocketLike } from "./native-client.ts";
import { NativeSessionClient } from "./native-client.ts";
import { connectNativeSocket } from "./net-transport.ts";
import { xdgControlSocketPath } from "./runtime.ts";
import type { EndReason } from "./protocol.ts";
import type { TargetGuard } from "./src/guard.ts";
import { describeRefusal } from "./src/target.ts";
import { applySplice, type SpliceEditor } from "./src/splice.ts";
// P1.M2.T1.S6: the UI state feed + transcript-free cancel wording/levels. Emission
// ONLY — this module stays free of editor access (the indicator reads the registry).
import { setSessionState } from "./src/ui/session-state.ts";
import { cancelFeedback, endFeedbackLevel } from "./src/ui/feedback.ts";

/** Structural command host (S1's ExtensionAPI surface this module touches). The handler
 * returns Promise<void> — the real RegisteredCommand shape (public type). */
export interface VoiceCommandHost {
	registerCommand(
		name: string,
		def: {
			description: string;
			handler: (args: string, ctx: unknown) => Promise<void>;
		},
	): void;
}

type NotifyLevel = "info" | "warning";

/** Where visible warnings/notices go. index.ts points this at ctx.ui.notify in
 * session_start; the console fallback keeps losses VISIBLE even without a sink. */
let notifySink: ((msg: string, level: NotifyLevel) => void) | null = null;

export function setNotifySink(fn: (msg: string, level: NotifyLevel) => void): void {
	notifySink = fn;
}

function notifyUser(msg: string, level: NotifyLevel = "info"): void {
	if (notifySink !== null) {
		try {
			notifySink(msg, level);
			return;
		} catch {
			// a broken sink must never swallow a loss — fall through to the console
		}
	}
	if (level === "warning") console.error(msg);
	else console.log(msg);
}

/** The pinned-target guard factory (P1.M2.T1.S3): index.ts installs it when the
 * editor mounts; EVERY explicit Start builds a FRESH guard (a revoked guard
 * never resurrects — sticky). Null ⇒ Start refuses (no editor target), never
 * falls back to global delivery. */
let targetGuardFactory: (() => TargetGuard) | null = null;
/** The guard from the MOST RECENT Start — the live target's guard (client
 * loss/shutdown and S4 route through it). */
let currentTarget: TargetGuard | null = null;

export function setTargetGuardFactory(fn: (() => TargetGuard) | null): void {
	targetGuardFactory = fn;
	currentTarget = null;
}

/** The render refresh used by S4's verified splice (P1.M2.T1.S4): index.ts
 * binds it to the mounted editor's tui.requestRender() when the editor mounts
 * (the factory closure is the ONLY place the TUI is reachable — the ctx
 * invalidate() surface is a documented no-op after programmatic edits). */
let spliceRender: (() => void) | null = null;

export function setSpliceRender(fn: (() => void) | null): void {
	spliceRender = fn;
}

/** The guard pinned by the most recent Start (null before any Start). */
export function currentTargetGuard(): TargetGuard | null {
	return currentTarget;
}

function makeTargetGuard(): TargetGuard | null {
	if (targetGuardFactory === null) return null;
	return targetGuardFactory();
}

/** The production clock (real timers — tests inject a fake into the client directly). */
const realClock: Clock = {
	now: () => Date.now(),
	setTimeout: (fn, ms) => setTimeout(fn, ms),
	clearTimeout: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
};

/** The module-level client (ONE per Pi session): created in session_start via
 * ensureVoiceClient(), released in session_shutdown via releaseVoiceClient() — both
 * idempotent. It does NOT connect at creation: the transport connects lazily on the
 * first start (a connect failure is a visible loss, never a second attempt). */
let client: NativeSessionClient | null = null;

export function currentVoiceClient(): NativeSessionClient | null {
	return client;
}

function lossMessage(reason: string, id: string): string {
	if (reason.startsWith("connect:")) {
		return `voice-typing: could not reach the voice-typing daemon (${reason.slice(8)}) — is it running? Nothing was typed.`;
	}
	// PRD §4.8.1 C: every loss ends with a visible warning + the recovery hint.
	return `voice-typing: dictation stopped (${reason}) — nothing was typed. Your last words are safe on the daemon: run \`voicectl recover ${id}\`.`;
}

function endMessage(end: { reason: EndReason; recoverable: boolean }, id: string): string {
	if (!end.recoverable) return `voice-typing: dictation ended (${end.reason}).`;
	return `voice-typing: dictation ended (${end.reason}) — recover the text with \`voicectl recover ${id}\`.`;
}

function rejectMessage(code: string): string {
	if (code === "unsupported") {
		return "voice-typing: the running daemon does not support native editor sessions (pre-v1 build) — update voice-typing to use dictation here.";
	}
	if (code === "busy") {
		return "voice-typing: the daemon is busy (already armed/listening) — stop the other session first. Nothing was queued.";
	}
	if (code === "duplicate_id") {
		return "voice-typing: the daemon still holds this editor's previous session — try again in a moment. Nothing was queued.";
	}
	return `voice-typing: the native session was rejected (${code}) — nothing was queued.`;
}

/** Construct (or return) the session client. NEVER throws: a setup failure (e.g. no
 * XDG_RUNTIME_DIR) warns visibly and returns null — the editor keeps working. */
export function ensureVoiceClient(): NativeSessionClient | null {
	if (client !== null) return client;
	let path: string;
	try {
		path = xdgControlSocketPath();
	} catch (err) {
		notifyUser(
			`voice-typing: native dictation unavailable — ${(err as Error).message}`,
			"warning",
		);
		return null;
	}
	const callbacks: ClientCallbacks = {
		onListening: (info) => {
			// P1.M2.T1.S6: the arm committed — the indicator turns red (listening).
			setSessionState("listening", { reason: info.contextReason });
			notifyUser(
				info.contextSeeded
					? "voice-typing: listening — context seeded from the editor"
					: `voice-typing: listening${info.contextReason ? ` (context ${info.contextReason})` : ""}`,
			);
		},
		// P1.M2.T1.S4: splice/verify the offer against the live draft, then call
		// client.ack(seq) ONLY after a verified native edit. S2 surfaces nothing here.
		onOffer: (offer) => {
			const guard = currentTargetGuard();
			const cp = guard?.checkpoint;
			if (!guard || !cp) {
				// No live pinned target: nothing may be spliced and nothing acked
				// (the ACK deadline revokes — delivery is already lost() by the
				// revoke that cleared the checkpoint). One visible line.
				notifyUser(
					"voice-typing: a final arrived with no pinned target — delivery stopped",
					"warning",
				);
				return;
			}
			applySplice(cp.editor as SpliceEditor, guard, offer, {
				requestRender: () => spliceRender?.(),
				warn: (msg) => notifyUser(msg, "warning"),
				ack: (seq) => currentVoiceClient()?.ack(seq) === true,
			});
		},
		onFinishing: () => {
			// P1.M2.T1.S6: the drain started — the indicator shows Finishing (orange).
			setSessionState("finishing");
			notifyUser("voice-typing: finishing…");
		},
		onEnded: (end) => {
			// P1.M2.T1.S3: the pinned target dies with the session (sticky).
			currentTargetGuard()?.revoke("client_lost");
			// P1.M2.T1.S6: the indicator clears; the notice LEVEL follows the reason
			// (warning only when the user must act — the TEXT stays S2's endMessage).
			setSessionState("ended", { reason: end.reason, recoverable: end.recoverable });
			notifyUser(endMessage(end, client?.id ?? ""), endFeedbackLevel(end.reason));
		},
		onLoss: (reason) => {
			currentTargetGuard()?.revoke("client_lost");
			// P1.M2.T1.S6: a loss is a warning-level terminal (indicator cleared).
			setSessionState("ended", { reason });
			notifyUser(lossMessage(reason, client?.id ?? ""), "warning");
		},
		onRejected: (code) => {
			// P1.M2.T1.S6: a rejected start is a terminal too — the starting indicator
			// clears and the reason records (S2's reject wording stays the only text).
			setSessionState("ended", { reason: code });
			notifyUser(rejectMessage(code), "warning");
		},
		onWarn: (msg) => {
			notifyUser(msg, "info");
		},
	};
	const transport: SocketLike = connectNativeSocket(path);
	client = new NativeSessionClient({
		transport,
		clock: realClock,
		path,
		callbacks,
	});
	return client;
}

/** Idempotent release (session_shutdown). Fires no loss — a shutdown is not a failure.
 * P1.M2.T1.S3: the pinned target is invalidated FIRST (sticky, idempotent). */
export function releaseVoiceClient(): void {
	currentTargetGuard()?.revoke("shutdown");
	if (client !== null) client.close();
	client = null;
	// P1.M2.T1.S6: shutdown is terminal for the UI too — the indicator clears and
	// the state returns to idle (a later Start re-emits from scratch).
	setSessionState("idle");
}

/** Drive ONE voice action (the shared surface behind the commands AND S1's editor-local
 * invokeAction). Returns the user-facing line + whether the session path was engaged.
 * A terminal client (loss/fail/ended) is replaced by a FRESH one for a new start —
 * never reused (one session per lifetime), never resumed. */
export function runVoiceAction(
	action: "start" | "stop" | "cancel",
	source?: string,
	opts?: { sendContext?: boolean },
): { notify: string; sent: boolean } {
	void source; // the editor-local vs command route — same native surface (S5 may differentiate)
	let c = ensureVoiceClient();
	if (c === null) {
		return {
			notify: "voice-typing: native dictation unavailable (see the warning) — nothing was sent",
			sent: false,
		};
	}
	if (action === "start") {
		if (c.state === "revoked" || c.state === "failed" || c.state === "ended") {
			releaseVoiceClient(); // a dead session is never resumed — a fresh lifetime starts
			c = ensureVoiceClient();
			if (c === null) {
				return { notify: "voice-typing: native dictation unavailable", sent: false };
			}
		}
		if (c.state !== "idle") {
			return { notify: `voice-typing: already ${c.state} — stop first`, sent: false };
		}
		// P1.M2.T1.S3: the guard-gated Start — pin the live target in ONE turn;
		// a refusal is surfaced visibly and NOTHING is written to the socket (no
		// global-delivery fallback exists).
		const guard = makeTargetGuard();
		if (guard === null) {
			const line =
				"voice-typing: no mounted editor target — dictation starts from the editor's [start] control";
			notifyUser(line, "warning");
			return { notify: line, sent: false };
		}
		const pinned = guard.pin({ sendContext: opts?.sendContext });
		if (!pinned.ok) {
			const line = `voice-typing: dictation refused here — ${describeRefusal(pinned.reason)}; nothing was armed (no global fallback)`;
			notifyUser(line, "warning");
			return { notify: line, sent: false };
		}
		currentTarget = guard; // adopted ONLY once actually pinned (loss routes hit the live target)
		void c.start({ context: pinned.context }); // failures surface via onLoss/onRejected
		// P1.M2.T1.S6: the border shows Starting… until the daemon commits (listening).
		setSessionState("starting");
		return { notify: "voice-typing: starting dictation…", sent: true };
	}
	if (c.state === "idle") {
		// P1.M2.T1.S6: cancelling an idle session is a normal no-op (info, never an error).
		return { notify: cancelFeedback(false).message, sent: false };
	}
	if (action === "stop") {
		c.stop();
		// P1.M2.T1.S6: locally-driven drain — the indicator shows Finishing until the
		// daemon's ended lands.
		setSessionState("finishing", { local: true });
		return { notify: "voice-typing: stopping…", sent: true };
	}
	// Cancel: S3's local revoke already preceded this frame write; the indicator
	// clears SYNCHRONOUSLY here (setSessionState listeners run inline) — BEFORE the
	// cancel frame reaches the socket (tripwire-asserted ordering).
	c.cancel();
	setSessionState("ended", { reason: "cancelled", local: true });
	return { notify: cancelFeedback(true).message, sent: true };
}

/** Register the voice-start/stop/cancel commands driving the native session (replaces
 * S1's "no session" stubs). The command names are unchanged — the action surface is the
 * SAME (S1's wrapper test pins the names). */
export function wireVoiceActions(
	pi: VoiceCommandHost,
	getClient: () => NativeSessionClient | null = currentVoiceClient,
): void {
	void getClient; // the module-level client IS the surface; the seam stays injectable
	const handlerFor = (action: "start" | "stop" | "cancel") => async () => {
		const { notify } = runVoiceAction(action);
		notifyUser(notify);
	};
	pi.registerCommand("voice-start", {
		description: "voice-typing: start dictation (native v1 session)",
		handler: handlerFor("start"),
	});
	pi.registerCommand("voice-stop", {
		description:
			"voice-typing: stop dictation (drain + end the native session). Typed /voice-stop works from an EMPTY prompt while a session is live; with text in the draft use [stop] or a shortcut",
		handler: handlerFor("stop"),
	});
	pi.registerCommand("voice-cancel", {
		description:
			"voice-typing: cancel dictation (discard the pending utterance). Typed /voice-cancel works from an EMPTY prompt while a session is live; with text in the draft use [cancel] or a shortcut",
		handler: handlerFor("cancel"),
	});
}

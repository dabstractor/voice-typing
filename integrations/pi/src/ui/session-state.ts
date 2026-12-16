// integrations/pi/src/ui/session-state.ts — the v1 session→UI state registry
// (PRD §4.8.1 C/D; P1.M2.T1.S6).
//
// ONE module-level source of truth for the user-visible dictation state. session.ts
// (the S2 event seam) EMITS transitions; index.ts's mount wave SUBSCRIBES on the
// indicator's behalf; S5's status widget may subscribe too (same feed, different
// surface). Nothing here touches the editor, the client, or the socket — a pure
// registry (the tripwire forbids editor access under src/ui/).
//
// The state vocabulary mirrors the client's (native-client.ts ClientState) minus the
// two non-UI verdicts: client "revoked"/"failed" surface as "ended" carrying the
// reason (S2's onLoss/onRejected texts stay the only end/loss WORDING — this module
// carries no user-facing strings).

export type SessionUiState = "idle" | "starting" | "listening" | "finishing" | "ended";

export interface SessionUiDetail {
	/** Terminal/transition reason (client end/loss reason, reject code, or
	 * "cancelled" for a local cancel). Absent for started/listening/finishing. */
	reason?: string;
	/** The daemon marked the session recoverable (voicectl recover). */
	recoverable?: boolean;
	/** True when the transition was driven locally (stop/cancel buttons). */
	local?: boolean;
	/** The vocabulary profile in effect for THIS session (adapter setting;
	 * P1.M4.T5.S2). Absent ⇒ the daemon's default/saved selection applies. */
	vocabularyProfile?: string;
}

export type SessionUiListener = (state: SessionUiState, detail: SessionUiDetail) => void;

let current: SessionUiState = "idle";
let currentDetail: SessionUiDetail = {};
const listeners = new Set<SessionUiListener>();

/** The current UI state (no side effects). */
export function sessionUiState(): SessionUiState {
	return current;
}

/** The detail of the LAST delivered transition (diagnostics/tests). */
export function sessionUiDetail(): SessionUiDetail {
	return currentDetail;
}

/** Subscribe to state transitions. Returns the unsubscribe function (idempotent). */
export function onSessionState(cb: SessionUiListener): () => void {
	listeners.add(cb);
	return () => {
		listeners.delete(cb);
	};
}

/** Emit a transition. Notifies listeners when the state CHANGES or when the same
 * state carries a NEW detail.reason (e.g. ended{cancelled} → ended{target_lost}).
 * A same-state, same-reason emission is a no-op (terminal events are idempotent).
 * Synchronous by design: a listener observing `ended` always runs BEFORE the code
 * that triggered it proceeds (the cancel path clears the indicator before its
 * frame is written). */
export function setSessionState(next: SessionUiState, detail: SessionUiDetail = {}): void {
	const reason = detail.reason;
	const sameState = next === current;
	const sameReason = (reason ?? undefined) === (currentDetail.reason ?? undefined);
	if (sameState && sameReason) return; // idempotent terminal / redundant re-emit
	current = next;
	currentDetail = detail;
	for (const cb of [...listeners]) {
		try {
			cb(current, currentDetail);
		} catch {
			// a broken UI listener must never break the session path
		}
	}
}

/** Test-only: clear listeners and reset to "idle" (mirrors index.ts resetStateForTest). */
export function resetSessionStateForTest(): void {
	current = "idle";
	currentDetail = {};
	listeners.clear();
}

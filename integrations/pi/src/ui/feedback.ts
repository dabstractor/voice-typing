// integrations/pi/src/ui/feedback.ts — transcript-free lifecycle feedback
// (PRD §4.8.1 C/E; P1.M2.T1.S6).
//
// Pattern: Adapted from pi-voice-stt cancel notices (MIT, Copyright (c) 2026 pi-voice-stt
// contributors; see THIRD_PARTY_NOTICES.md) — src/index.ts cancel branches + i18n strings.
//
// The end/loss/reject MESSAGE TEXTS stay in session.ts (S2's endMessage/lossMessage/
// rejectMessage) — this module owns only the cancel lines and the LEVEL rule.

export type FeedbackLevel = "info" | "warning";

export interface FeedbackLine {
	message: string;
	level: FeedbackLevel;
}

/** The cancel acknowledgement. `dictating` false is NOT an error — cancelling an
 * idle session is a normal, idempotent no-op that still confirms once. */
export function cancelFeedback(dictating: boolean): FeedbackLine {
	if (dictating) {
		return {
			message:
				"voice-typing: cancelled — pending speech discarded; completed edits stay. Start again to resume.",
			level: "info",
		};
	}
	return {
		message: "voice-typing: nothing to cancel — not dictating",
		level: "info",
	};
}

/** The notice LEVEL for a session end/loss reason: warn exactly when the user must
 * act (target lost, disconnect, timeouts, delivery/load failures, shutdown); plain
 * info for the clean endings (stopped/idle/cancelled). */
export function endFeedbackLevel(reason: string | undefined): FeedbackLevel {
	switch (reason) {
		case "target_lost":
		case "disconnected":
		case "timeout":
		case "delivery_failed":
		case "load_failed":
		case "shutdown":
			return "warning";
		default:
			// stopped | idle | cancelled | undefined — clean endings
			return "info";
	}
}

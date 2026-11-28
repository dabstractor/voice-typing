// integrations/pi/src/ui/shortcut_confirm.ts — the confirmed-shortcut arbiter
// (P1.M3.T3.S2; BUG-005).
//
// BUG-005: VoiceEditor.handleInput observes EVERY key BEFORE delegating, and
// TargetGuard.observeInput treats any non-external key as user_input → client.lost().
// Pi 1.7.0 dispatches extension shortcuts INSIDE CustomEditor.handleInput (its public
// onExtensionShortcut is checked first; the host handler runs synchronously) — so the
// Stop/Cancel chord itself killed the session before our handler ran.
//
// THE CONTRACT (proof of dispatch, never a chord allowlist): a chord that EXACTLY
// matches an adapter-registered stop/cancel shortcut merely OPENS a synchronous
// candidate window around super.handleInput. The key observation is skipped ONLY if
// the registered handler actually ran in that window (markDispatched — the host gave
// the chord to US). Everything else — Pi resolved the collision to another extension,
// a restricted built-in conflict, consumed-without-dispatch, an unknown chord — stays
// ordinary input and fails shut exactly as before (guard.ts is untouched).
//
// PURE STATE: no Pi imports, no editor access, no timers. The candidate window is
// exactly the synchronous super.handleInput call (JS is single-threaded; a candidate
// never survives a turn: begin → markDispatched? → resolve).

import { parseKeybind } from "./mappings.ts";

/** The actions a live-session shortcut may confirm. Start is NEVER a candidate
 * (no guard is live while idle; a Start chord during a session stays ordinary
 * input — fail shut). */
export type ConfirmedAction = "stop" | "cancel";

/** One adapter-registered shortcut: `key` is the canonical host key id (the
 * parseKeybind/KeyId grammar, e.g. "ctrl+alt+s") as returned by
 * MappingRegistration.keys. */
export interface ConfirmedKey {
	action: ConfirmedAction;
	key: string;
}

/** Chord comparison seam: does raw input `data` match canonical key `key`?
 * Production injects pi-tui's host matcher (the same normalization that dispatches
 * extension shortcuts); the default compares canonical key ids built by parseKeybind
 * (case-insensitive, modifier-ordered) — deterministic and unit-testable without
 * the host. */
export type ChordMatcher = (data: string, key: string) => boolean;

const defaultChordMatcher: ChordMatcher = (data, key) => {
	const parsed = parseKeybind(data);
	return parsed.ok && parsed.keyId === key;
};

/** The resolved outcome of one candidate window. `confirmed` is true only when
 * markDispatched ran for THIS candidate's action while the window was open. */
export interface ShortcutResolution {
	action: ConfirmedAction;
	confirmed: boolean;
}

/** Candidate registry + one synchronous confirmation window (see module doc).
 * Zero keys ⇒ isCandidate is null for every input (the default, no-mappings
 * extension keeps the legacy path byte-identical). */
export interface ShortcutArbiter {
	/** Replace the candidate registry (call after registerMappings). Entries whose
	 * action is not stop/cancel are dropped — Start keys are never candidates. */
	setKeys(entries: ConfirmedKey[]): void;
	/** The candidate action for `data` (EXACT chord match against the registered
	 * stop/cancel keys), or null when `data` is ordinary input. */
	isCandidate(data: string): ConfirmedAction | null;
	/** Open the synchronous window for one candidate (handleInput, just before
	 * super.handleInput). A second begin replaces an open stale candidate. */
	begin(action: ConfirmedAction): void;
	/** The registered handler ran synchronously inside the open window. True only
	 * while a candidate for THIS action is open; false (no state change) otherwise —
	 * in particular without begin, or for a different action. */
	markDispatched(action: ConfirmedAction): boolean;
	/** Close the window and report it (ALWAYS clears, even unconfirmed). Null when
	 * no window is open. */
	resolve(): ShortcutResolution | null;
}

export function createShortcutArbiter(
	options: { matches?: ChordMatcher } = {},
): ShortcutArbiter {
	const matches = options.matches ?? defaultChordMatcher;
	let keys: ConfirmedKey[] = [];
	let open: { action: ConfirmedAction; dispatched: boolean } | null = null;
	return {
		setKeys(entries: ConfirmedKey[]): void {
			keys = entries.filter(
				(entry): entry is ConfirmedKey =>
					entry.action === "stop" || entry.action === "cancel",
			);
		},
		isCandidate(data: string): ConfirmedAction | null {
			for (const entry of keys) {
				if (matches(data, entry.key)) return entry.action;
			}
			return null;
		},
		begin(action: ConfirmedAction): void {
			open = { action, dispatched: false };
		},
		markDispatched(action: ConfirmedAction): boolean {
			if (open === null || open.action !== action) return false;
			open.dispatched = true;
			return true;
		},
		resolve(): ShortcutResolution | null {
			if (open === null) return null;
			const result: ShortcutResolution = {
				action: open.action,
				confirmed: open.dispatched,
			};
			open = null;
			return result;
		},
	};
}

/** The deliverable name (BUG-005 fix): the arbiter type VoiceEditor mounts. */
export type ConfirmedShortcutArbiter = ShortcutArbiter;

// integrations/pi/src/ui/indicator.ts — the prompt-border state indicator
// (PRD §4.8.1 C/D; P1.M2.T1.S6).
//
// Adapted from pi-voice-stt src/ui/input-indicator.ts — MIT, Copyright (c) 2026
// pi-voice-stt contributors; see THIRD_PARTY_NOTICES.md.
//
// Adaptations from the reference (borrowed mechanics → ours):
//   - THREE phases only (starting/listening/finishing) mapped to PRD states; the
//     reference's recording/streaming/processing/polishing/connecting/stopping set
//     collapses onto them (mode→color mapping borrowed from applyModeBorder).
//   - Blink dot advances every 4th tick (480 ms at the 120 ms spinner frame — the
//     reference blinks per tick).
//   - NO live-partial line (setLive/renderLiveLine NOT adopted — v1 has no live
//     partials and transcript must not appear in status).
//   - NO i18n/profile/keybind hint in labels; no idle label at all (idle renders
//     the app's own border, no label).
//   - The timer calls ONLY requestRender() — never the editor, guard, client or
//     socket (tripwire-enforced). Injected timers keep tests hermetic.
//
// Render-only: the editor draws label + tint from the decorator seam; this module
// never touches editor state.

export type IndicatorPhase = "starting" | "listening" | "finishing";

export interface IndicatorTimers {
	setInterval(cb: () => void, ms: number): unknown;
	clearInterval(handle: unknown): void;
}

export interface IndicatorOptions {
	requestRender: () => void;
	/** Defaults to the global timers; tests inject fakes. */
	timers?: IndicatorTimers;
}

/** Structural stand-in for both pi's Theme.fg and any test fake — pi's
 * ThemeColor tokens we use (accent/error/warning) are plain strings here. */
export interface ThemeLike {
	fg(name: string, s: string): string;
}

/** Spinner frames (borrowed: PROCESSING_FRAMES). One frame per 120 ms tick. */
const FRAMES = ["•  ", " • ", "  •", " • "] as const;

/** Animation frame interval in ms (borrowed constant: 120). */
const INTERVAL_MS = 120;
/** The listening blink advances every BLINK_EVERY ticks (4 × 120 = 480 ms). */
const BLINK_EVERY = 4;

/** Visible width of `s`: strips ANSI CSI sequences (ESC [ … final byte) and counts
 * CODE POINTS, so ● ○ • … each count 1 (the old border math counted ANSI bytes —
 * the latent overcount this replaces). */
export function visibleWidth(s: string): number {
	const stripped = s.replace(/\x1b\[[0-9;?]*[ -\/]*[@-~]/g, "");
	let n = 0;
	for (const _ of stripped) n++; // code points (● ○ • … are single points)
	return n;
}

function colorFor(phase: IndicatorPhase): string {
	if (phase === "listening") return "error"; // red tint while the mic is hot
	if (phase === "finishing") return "warning"; // orange while draining
	return "accent"; // starting
}

export function createIndicator(opts: IndicatorOptions): {
	setPhase(phase: IndicatorPhase | null): void;
	phase(): IndicatorPhase | null;
	label(theme: ThemeLike): string | undefined;
	borderColor(
		theme: ThemeLike,
		fallback: (s: string) => string,
	): (s: string) => string;
	ticks(): number;
	dispose(): void;
} {
	const timers: IndicatorTimers = opts.timers ?? {
		setInterval: (cb, ms) => setInterval(cb, ms),
		clearInterval: (handle) => clearInterval(handle as ReturnType<typeof setInterval>),
	};
	let phase: IndicatorPhase | null = null;
	let tick = 0;
	let timer: unknown = undefined;

	const requestRender = () => opts.requestRender();

	const stopAnimation = (): void => {
		if (timer === undefined) return;
		timers.clearInterval(timer);
		timer = undefined;
	};

	const startAnimation = (): void => {
		if (timer !== undefined || phase === null) return; // ONE handle, only while active
		timer = timers.setInterval(() => {
			tick += 1;
			requestRender(); // the ONLY thing a tick does (tripwire)
		}, INTERVAL_MS);
	};

	return {
		setPhase(next) {
			if (next === phase) return; // same phase (or same null) — no-op
			phase = next;
			tick = 0; // every transition restarts the animation
			if (phase === null) stopAnimation();
			else startAnimation();
			requestRender();
		},
		phase: () => phase,
		label(theme) {
			if (phase === "listening") {
				// Clear/on blink in red so the recording state is obvious (borrowed).
				const dot = tick % BLINK_EVERY === 0 ? "●" : "○";
				return `${theme.fg("error", dot)} ${theme.fg("error", "Listening")}`;
			}
			if (phase === "starting" || phase === "finishing") {
				const frame = FRAMES[tick % FRAMES.length] ?? "…";
				const name = phase === "starting" ? "Starting…" : "Finishing";
				return `${theme.fg(colorFor(phase), frame)} ${theme.fg(colorFor(phase), name)}`;
			}
			return undefined; // idle: the app's own border, no label
		},
		borderColor(theme, fallback) {
			if (phase === null) return fallback; // restore the app's own color
			const name = colorFor(phase);
			return (s: string) => theme.fg(name, s);
		},
		ticks: () => tick,
		dispose() {
			stopAnimation(); // after dispose the timer never fires again…
			phase = null; // …and no label/border tint renders
			tick = 0;
		},
	};
}

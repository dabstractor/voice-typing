// integrations/pi/status-widget.ts — the always-visible, non-blocking status
// widget (PRD §4.8.1 C/D; P1.M2.T1.S5).
//
// The widget is the NON-SHORTCUT route's visible half: a status line rendered
// through pi's public `ctx.ui.setWidget(name, lines)` surface (verified against
// the installed 1.7.0 docs — extensions.md :200). It shows what dictation is doing
// and which actions exist; it NEVER writes the draft, never renders transcript or
// seed text, and never blocks input. The pointer/clickable route on this surface
// is S6/T10c's to verify — today the lines are plain text and the actions are the
// callables exported from actions.ts.
//
// State→lines contract (mirrors actions.ts indicatorText; single source for the
// widget rows):
//   idle      → ["○ voice-typing: Start · Stop · Cancel"]   (the control line)
//   starting  → ["● Starting…"]
//   listening → ["● Listening"]
//   finishing → ["● Finishing"]
//   ended     → []   — the widget is CLEARED (clearWidget removes it entirely)
//
// Render-only: no editor access, no socket access, no timers, no environment
// reads (the src/ui tripwire discipline).
import type { SessionUiState } from "./src/ui/session-state.ts";

/** The widget's registry key (install/clear/update all use it). */
export const WIDGET_NAME = "voice-typing";

/** The structural widget host (pi's ExtensionContext.ui satisfies it; tests pass
 * recorders). `undefined` lines REMOVE the widget — that is how "cleared" renders. */
export interface WidgetHost {
	setWidget(name: string, lines: string[] | undefined): void;
}

/** The widget rows for a UI state. Ended renders zero rows — callers clear the
 * widget rather than draw an empty one. */
export function renderWidget(state: SessionUiState): string[] {
	switch (state) {
		case "starting":
			return ["● Starting…"];
		case "listening":
			return ["● Listening"];
		case "finishing":
			return ["● Finishing"];
		case "ended":
			return [];
		case "idle":
			return ["○ voice-typing: Start · Stop · Cancel"];
	}
}

/** Install (or reset) the widget to its idle control line. Idempotent. */
export function installWidget(ui: WidgetHost): void {
	ui.setWidget(WIDGET_NAME, renderWidget("idle"));
}

/** Update the widget rows for a state transition (install first if not present —
 * setWidget is upsert-shaped in pi). */
export function updateWidget(ui: WidgetHost, state: SessionUiState): void {
	ui.setWidget(WIDGET_NAME, renderWidget(state));
}

/** Remove the widget entirely (session_shutdown and terminal ends). Idempotent. */
export function clearWidget(ui: WidgetHost): void {
	ui.setWidget(WIDGET_NAME, undefined);
}

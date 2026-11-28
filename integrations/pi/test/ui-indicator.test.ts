// integrations/pi/test/ui-indicator.test.ts — hermetic unit tests for the S6 UI
// pieces: the phase indicator (fake timers + fake theme), the editor's render-only
// decoration seam, and the session-state registry (P1.M2.T1.S6).
// NO socket, NO pi process, NO desktop. Run: node --test test/ui-indicator.test.ts
import * as assert from "node:assert/strict";
import test from "node:test";

import {
	createIndicator,
	visibleWidth,
	type IndicatorTimers,
	type ThemeLike,
} from "../src/ui/indicator.ts";
import {
	onSessionState,
	resetSessionStateForTest,
	sessionUiState,
	setSessionState,
	type SessionUiState,
} from "../src/ui/session-state.ts";
import { VoiceEditor } from "../editor.ts";
import type { EditorComponent, EditorTheme, TUI } from "@earendil-works/pi-tui";
import type { KeybindingsManager } from "@earendil-works/pi-coding-agent";

// ---------------------------------------------------------------------------
// Fakes (mirroring test/wrapper.test.ts's structural stand-ins)
// ---------------------------------------------------------------------------

/* eslint-disable @typescript-eslint/no-explicit-any */
function fakeTui(): any {
	return new Proxy(
		{ requests: 0 },
		{
			get(_t, prop) {
				if (prop === "requests") return (_t as any).requests;
				return (..._args: unknown[]) => undefined;
			},
			set(_t, prop, value) {
				(_t as any)[prop] = value;
				return true;
			},
		},
	);
}

function fakeTheme(): any {
	return new Proxy({}, { get: () => (str: string) => str });
}

function fakeKeybindings(): any {
	return new Proxy({}, { get: () => () => undefined });
}

/** ANSI-emitting fake theme: fg("error", s) = "\x1b[31m…s…\x1b[0m" etc. */
const FG_CODES: Record<string, string> = { accent: "36", error: "31", warning: "33" };
function fakeUiTheme(): ThemeLike {
	return {
		fg: (name: string, s: string) =>
			`\u001b[${FG_CODES[name] ?? "0"}m${s}\u001b[0m`,
	};
}

const ESC_RE = /\u001b\[[0-9;?]*[ -\/]*[@-~]/g;
function stripAnsi(s: string): string {
	return s.replace(ESC_RE, "");
}

/** Deterministic timer fake: handles fire only on advance(). */
class FakeTimers implements IndicatorTimers {
	private next = 1;
	private readonly live = new Map<number, { cb: () => void; ms: number; due: number }>();
	requests = 0;
	setInterval(cb: () => void, ms: number): unknown {
		const id = this.next++;
		this.live.set(id, { cb, ms, due: ms });
		return id;
	}
	clearInterval(handle: unknown): void {
		this.live.delete(handle as number);
	}
	advance(ms: number): void {
		// event-loop style: fire handles in due order, never past the window
		let remaining = ms;
		while (remaining > 0 && this.live.size > 0) {
			const step = Math.min(...[...this.live.values()].map((h) => h.due), remaining);
			for (const [, h] of [...this.live]) h.due -= step;
			remaining -= step;
			for (const [, h] of [...this.live]) {
				if (h.due <= 0) {
					h.due += h.ms;
					h.cb();
				}
			}
		}
	}
	get activeCount(): number {
		return this.live.size;
	}
}

// ---------------------------------------------------------------------------
// visibleWidth
// ---------------------------------------------------------------------------

test("visibleWidth strips ANSI and counts code points (● ○ • … = 1)", () => {
	assert.equal(visibleWidth("abc"), 3);
	assert.equal(visibleWidth("\u001b[31mabc\u001b[0m"), 3);
	assert.equal(visibleWidth("\u001b[36m●\u001b[0m Listening"), 11);
	assert.equal(visibleWidth("•  Starting…"), 12); // • + 2 spaces + Starting… (9 incl. …)
});

// ---------------------------------------------------------------------------
// createIndicator — phase → label / border color table
// ---------------------------------------------------------------------------

test("phase → label table: accent Starting…, blinking red Listening, warning Finishing, undefined when idle", () => {
	const timers = new FakeTimers();
	const renders: number[] = [];
	const ind = createIndicator({
		requestRender: () => {
			renders.push(1);
		},
		timers: timers,
	});
	const theme = fakeUiTheme();

	assert.equal(ind.label(theme), undefined); // idle
	assert.equal(ind.phase(), null);

	ind.setPhase("starting");
	const starting = ind.label(theme)!;
	assert.match(starting, /Starting…/);
	assert.match(starting, /\u001b\[36m/); // accent

	ind.setPhase("listening");
	const listening = stripAnsi(ind.label(theme)!);
	assert.match(listening, /● Listening/); // tick 0 → ● (on)
	assert.match(ind.label(theme)!, /\u001b\[31m/); // error red

	ind.setPhase("finishing");
	const finishing = ind.label(theme)!;
	assert.match(stripAnsi(finishing), /Finishing/);
	assert.match(finishing, /\u001b\[33m/); // warning orange

	ind.setPhase(null);
	assert.equal(ind.label(theme), undefined);
	ind.dispose();
});

test("listening blink: ● on tick%4==0, ○ otherwise (480 ms blink at 120 ms ticks)", () => {
	const timers = new FakeTimers();
	const ind = createIndicator({ requestRender: () => {}, timers: timers });
	const theme = fakeUiTheme();
	ind.setPhase("listening");
	assert.match(stripAnsi(ind.label(theme)!), /● Listening/);
	timers.advance(120);
	assert.match(stripAnsi(ind.label(theme)!), /○ Listening/);
	timers.advance(120 * 3);
	assert.match(stripAnsi(ind.label(theme)!), /● Listening/); // tick 4 → on again
	assert.equal(ind.ticks(), 4);
	ind.dispose();
});

test("borderColor: tinted while active (per-phase color), the fallback when idle", () => {
	const timers = new FakeTimers();
	const ind = createIndicator({ requestRender: () => {}, timers: timers });
	const theme = fakeUiTheme();
	const fallback = (s: string) => `<app>${s}</app>`;

	assert.equal(ind.borderColor(theme, fallback), fallback); // idle ⇒ the fallback ITSELF

	ind.setPhase("listening");
	const tinted = ind.borderColor(theme, fallback);
	assert.match(tinted("[start]"), /\u001b\[31m\[start\]\u001b\[0m/);
	ind.setPhase("starting");
	assert.match(ind.borderColor(theme, fallback)("x"), /\u001b\[36mx\u001b\[0m/);
	ind.setPhase("finishing");
	assert.match(ind.borderColor(theme, fallback)("x"), /\u001b\[33mx\u001b\[0m/);
	ind.dispose();
});

// ---------------------------------------------------------------------------
// createIndicator — timer lifecycle (exactly one handle; requestRender == ticks)
// ---------------------------------------------------------------------------

test("timer: starts on first phase, ONE handle, ticks drive requestRender, stops on clear and dispose", () => {
	const timers = new FakeTimers();
	let renders = 0;
	const ind = createIndicator({
		requestRender: () => {
			renders += 1;
		},
		timers: timers,
	});
	ind.setPhase("starting");
	assert.equal(timers.activeCount, 1, "exactly one interval while active");
	timers.advance(120);
	assert.equal(ind.ticks(), 1);
	assert.equal(renders, ind.ticks() + 1, "requestRender == ticks (+ the setPhase render)");
	timers.advance(120 * 5);
	assert.equal(ind.ticks(), 6);

	ind.setPhase("listening"); // phase change keeps ONE handle (no stacking)
	assert.equal(timers.activeCount, 1);

	ind.setPhase(null); // clear stops the timer
	assert.equal(timers.activeCount, 0);
	const ticksAtClear = ind.ticks();
	timers.advance(120 * 10);
	assert.equal(ind.ticks(), ticksAtClear, "no ticks after clear");

	ind.setPhase("starting");
	assert.equal(timers.activeCount, 1);
	ind.dispose(); // dispose stops the timer and clears
	assert.equal(timers.activeCount, 0);
	assert.equal(ind.phase(), null);
	const rendersAfterDispose = renders;
	timers.advance(120 * 10);
	assert.equal(renders, rendersAfterDispose, "no requestRender after dispose");
	assert.equal(ind.label(fakeUiTheme()), undefined);
});

test("same-phase setPhase is a no-op (no extra render, tick continues)", () => {
	const timers = new FakeTimers();
	let renders = 0;
	const ind = createIndicator({
		requestRender: () => {
			renders += 1;
		},
		timers: timers,
	});
	ind.setPhase("listening");
	timers.advance(120);
	const ticksBefore = ind.ticks();
	const rendersBefore = renders;
	ind.setPhase("listening"); // same phase — no-op
	assert.equal(ind.ticks(), ticksBefore);
	assert.equal(renders, rendersBefore);
	assert.equal(timers.activeCount, 1);
	ind.dispose();
});

// ---------------------------------------------------------------------------
// editor decoration — render-only seam on VoiceEditor
// ---------------------------------------------------------------------------

function makeEditor(): VoiceEditor {
	return new VoiceEditor(
		fakeTui() as unknown as TUI,
		fakeTheme() as unknown as EditorTheme,
		fakeKeybindings() as unknown as KeybindingsManager,
		{},
	);
}

function renderBorder(editor: VoiceEditor, width: number): string {
	const rn = editor as unknown as {
		renderTopBorder(width: number, hiddenLineCount: number): string;
	};
	return rn.renderTopBorder(width, 0);
}

test("editor decoration: tinted border + right-aligned label while active; pointer columns unchanged", () => {
	const timers = new FakeTimers();
	const ind = createIndicator({ requestRender: () => {}, timers: timers });
	const editor = makeEditor();
	const appColor = (s: string) => `\u001b[90m${s}\u001b[0m`; // ANSI: adds ZERO visible columns
	editor.borderColor = appColor; // the app assigns AFTER the factory returns
	const theme = fakeUiTheme();
	editor.voiceDecorator = {
		label: () => ind.label(theme),
		borderColor: (fallback) => ind.borderColor(theme, fallback),
	};

	ind.setPhase("starting");
	const line = renderBorder(editor, 60);
	const visible = stripAnsi(line);
	assert.equal(visible.length, 60, "escape-aware fill: visible width == terminal width");
	assert.match(visible, /Starting…$/, "label right-aligned (line ends with it)");
	assert.equal(visible.indexOf("[start]"), 2, "[start] column unchanged");
	assert.equal(visible.indexOf("[stop]"), 10, "[stop] column unchanged");
	assert.equal(visible.indexOf("[cancel]"), 17, "[cancel] column unchanged");
	assert.match(line, /\u001b\[36m\[start\]\u001b\[0m/, "border tinted accent while active");
	ind.dispose();
});

test("editor decoration: after clear the app's border function is returned UNCHANGED and no label renders", () => {
	const timers = new FakeTimers();
	const ind = createIndicator({ requestRender: () => {}, timers: timers });
	const editor = makeEditor();
	const appColor = (s: string) => `\u001b[90m${s}\u001b[0m`;
	editor.borderColor = appColor;
	const theme = fakeUiTheme();
	editor.voiceDecorator = {
		label: () => ind.label(theme),
		borderColor: (fallback) => ind.borderColor(theme, fallback),
	};
	ind.setPhase("listening");
	ind.setPhase(null); // ended/idle

	assert.equal(editor.borderColor, appColor, "the app's function, identity-unchanged");
	const line = renderBorder(editor, 60);
	const visible = stripAnsi(line);
	assert.equal(visible.length, 60);
	assert.doesNotMatch(visible, /Listening|Starting|Finishing/);
	assert.match(visible, /\[start\]/, "the app's colorizer renders the controls");
	assert.equal(visible.indexOf("[cancel]"), 17, "pointer columns still unchanged");
	ind.dispose();
});

test("editor decoration: no decorator ⇒ stock behavior; narrow width falls back to the base border", () => {
	const editor = makeEditor();
	const appColor = (s: string) => `\u001b[90m${s}\u001b[0m`;
	editor.borderColor = appColor;
	const line = renderBorder(editor, 60);
	const visible = stripAnsi(line);
	assert.match(visible, /\[start\]/);
	assert.equal(visible.length, 60);

	const narrow = renderBorder(editor, 20); // < BORDER_MIN_WIDTH ⇒ base border
	assert.ok(typeof narrow === "string");
	assert.doesNotMatch(narrow, /Starting|Listening|Finishing/);
});

// ---------------------------------------------------------------------------
// session-state registry
// ---------------------------------------------------------------------------

test("session-state: notifies on change, idempotent terminal, unsubscribe works, reset clears", () => {
	resetSessionStateForTest();
	assert.equal(sessionUiState(), "idle");
	const seen: Array<[SessionUiState, string | undefined]> = [];
	const unsub = onSessionState((s, d) => seen.push([s, d.reason]));

	setSessionState("starting");
	assert.deepEqual(seen, [["starting", undefined]]);
	setSessionState("listening", { reason: "empty" });
	assert.deepEqual(seen[1], ["listening", "empty"]);

	setSessionState("ended", { reason: "cancelled" });
	setSessionState("ended", { reason: "cancelled" }); // same state + same reason ⇒ no-op
	assert.equal(seen.length, 3, "terminal is idempotent for identical detail");

	setSessionState("ended", { reason: "target_lost" }); // new reason ⇒ notifies
	assert.equal(seen.length, 4);
	assert.deepEqual(seen[3], ["ended", "target_lost"]);

	unsub();
	setSessionState("idle");
	assert.equal(seen.length, 4, "unsubscribed listeners are not notified");
	assert.equal(sessionUiState(), "idle");
	resetSessionStateForTest();
	assert.equal(sessionUiState(), "idle");
});

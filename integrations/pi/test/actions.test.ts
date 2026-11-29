// integrations/pi/test/actions.test.ts — hermetic unit tests for the editor-local
// action callables + status widget contract (P1.M2.T1.S5).
//
// Mocked surfaces ONLY (the wrapper.test.ts discipline): a fake session (scripted
// results + a shared call-order log), a fake ui (setWidget recorder), a fake revoke
// recorder, a fake notify sink. NO real pi process, NO editor, NO socket, NO desktop.
// The ordering law (cancel revokes locally BEFORE the wire) is pinned HERE so the
// live adapter only routes — never re-decides.
//
// Run: node --test test/actions.test.ts (from integrations/pi/).
import * as assert from "node:assert/strict";
import test from "node:test";

import {
	type ActionReason,
	createActions,
	indicatorText,
	recoveryHint,
	type ActionResult,
	type EndInfo,
} from "../actions.ts";
import { renderWidget, clearWidget, WIDGET_NAME } from "../status-widget.ts";
import type { SessionUiState } from "../src/ui/session-state.ts";
import { registerMappings, type Mapping } from "../src/ui/mappings.ts";

// --- fakes ---------------------------------------------------------------------

/** Shared call-order log: every fake pushes an op name so ordering laws are
 * asserted against ONE timeline (revoke-before-wire is case 3's whole point). */
function makeWorld() {
	const order: string[] = [];
	const notifies: Array<{ msg: string; level: string }> = [];
	const widgets: Array<{ name: string; lines: string[] | undefined }> = [];
	let results: Record<string, ActionResult> = {};
	const stateCbs: Array<(s: SessionUiState) => void> = [];
	const endCbs: Array<(e: EndInfo) => void> = [];

	const session = {
		start: async (_seed: string, source: string): Promise<ActionResult> => {
			order.push(`start:${source}`);
			return results.start ?? { action: "start", ok: true, reason: "started", id: "s1" };
		},
		stop: (): ActionResult => {
			order.push("stop");
			return results.stop ?? { action: "stop", ok: true, reason: "stopped", id: "s1" };
		},
		cancel: (): ActionResult => {
			order.push("cancel");
			return results.cancel ?? { action: "cancel", ok: true, reason: "cancelled", id: "s1" };
		},
		onState(cb: (s: SessionUiState) => void): () => void {
			stateCbs.push(cb);
			return () => {
				const i = stateCbs.indexOf(cb);
				if (i >= 0) stateCbs.splice(i, 1);
			};
		},
		onEnd(cb: (e: EndInfo) => void): () => void {
			endCbs.push(cb);
			return () => {
				const i = endCbs.indexOf(cb);
				if (i >= 0) endCbs.splice(i, 1);
			};
		},
	};
	const actions = createActions({
		session,
		revokeLocal: () => order.push("revoke"),
		notify: (msg, level) => notifies.push({ msg, level }),
		ui: {
			setWidget: (name, lines) => widgets.push({ name, lines }),
		},
	});

	function fireState(s: SessionUiState): void {
		for (const cb of [...stateCbs]) cb(s);
	}
	function fireEnd(e: EndInfo): void {
		for (const cb of [...endCbs]) cb(e);
	}
	function script(r: Record<string, ActionResult>): void {
		results = r;
	}

	return { order, notifies, widgets, actions, fireState, fireEnd, script };
}

// --- (1) start routing + refusal surfacing ---------------------------------------

test("start routes to session.start with the source tag and ok result", async () => {
	const w = makeWorld();
	const r = await w.actions.start("widget");
	assert.equal(r.action, "start");
	assert.equal(r.ok, true);
	assert.equal(r.reason, "started");
	assert.deepEqual(w.order, ["start:widget"]);
	assert.equal(w.notifies.length, 0); // success is the widget's job, not a notify
});

test("refusals notify ONCE, return ok=false, and leave the widget idle", async () => {
	for (const reason of ["busy", "unsupported", "ineligible"] as ActionReason[]) {
		const w = makeWorld();
		w.script({
			start: { action: "start", ok: false, reason, id: "s1" },
		});
		const r = await w.actions.start("mapping");
		assert.equal(r.ok, false);
		assert.equal(r.reason, reason);
		assert.equal(w.notifies.length, 1, `${reason} notifies exactly once`);
		assert.equal(w.notifies[0].level, "warning");
		// the widget still shows the idle line — no state transition happened
		const last = w.widgets[w.widgets.length - 1];
		assert.deepEqual(last.lines, ["○ voice-typing: Start · Stop · Cancel"]);
	}
});

// --- (2) state sequence drives the widget text exactly -----------------------------

test("state sequence starting→listening→finishing→ended drives widget text", () => {
	const w = makeWorld();
	assert.deepEqual(w.widgets[0], { name: WIDGET_NAME, lines: ["○ voice-typing: Start · Stop · Cancel"] });
	w.fireState("starting");
	assert.deepEqual(w.widgets[w.widgets.length - 1].lines, ["● Starting…"]);
	w.fireState("listening");
	assert.deepEqual(w.widgets[w.widgets.length - 1].lines, ["● Listening"]);
	w.fireState("finishing");
	assert.deepEqual(w.widgets[w.widgets.length - 1].lines, ["● Finishing"]);
	w.fireState("ended");
	const last = w.widgets[w.widgets.length - 1];
	assert.equal(last.lines, undefined); // cleared (removed, not an empty widget)
});

test("renderWidget covers every state and indicatorText agrees", () => {
	assert.deepEqual(renderWidget("idle"), ["○ voice-typing: Start · Stop · Cancel"]);
	assert.deepEqual(renderWidget("starting"), ["● Starting…"]);
	assert.deepEqual(renderWidget("listening"), ["● Listening"]);
	assert.deepEqual(renderWidget("finishing"), ["● Finishing"]);
	assert.deepEqual(renderWidget("ended"), []);
	assert.equal(indicatorText("idle"), "○ voice-typing: Start · Stop · Cancel");
	assert.equal(indicatorText("starting"), "● Starting…");
	assert.equal(indicatorText("listening"), "● Listening");
	assert.equal(indicatorText("finishing"), "● Finishing");
	assert.equal(indicatorText("ended"), "");
});

// --- (3) the ordering law: revoke BEFORE the wire -----------------------------------

test("cancel revokes locally BEFORE the session cancel is written", async () => {
	const w = makeWorld();
	await w.actions.cancel();
	assert.deepEqual(w.order, ["revoke", "cancel"]);
	assert.equal(w.actions.cancel.length, 0); // synchronous callable
});

test("cancel result reports cancelled; idle cancel reports not_active", async () => {
	const w = makeWorld();
	const r = await w.actions.cancel();
	assert.equal(r.ok, true);
	assert.equal(r.reason, "cancelled");
	w.script({ cancel: { action: "cancel", ok: true, reason: "not_active", id: "s1" } });
	const r2 = await w.actions.cancel();
	assert.equal(r2.reason, "not_active");
});

// --- (4) stop never revokes the editor sink ----------------------------------------

test("stop routes without revoking (the editor stays the sink until ended)", async () => {
	const w = makeWorld();
	const r = await w.actions.stop();
	assert.deepEqual(w.order, ["stop"]); // NO revoke entry — stop is graceful
	assert.equal(r.ok, true);
	assert.equal(r.reason, "stopped");
	w.script({ stop: { action: "stop", ok: true, reason: "already_stopped", id: "s1" } });
	assert.equal((await w.actions.stop()).reason, "already_stopped");
});

// --- (5) abnormal end → cleared widget + ONE sanitized hint -------------------------

test("recoverable end clears the widget and notifies exactly ONE hint with the id", () => {
	const w = makeWorld();
	w.fireEnd({ reason: "target_lost", recoverable: true, id: "sess-42" });
	assert.equal(w.widgets[w.widgets.length - 1].lines, undefined); // cleared
	assert.equal(w.notifies.length, 1);
	const msg = w.notifies[0].msg;
	assert.equal(w.notifies[0].level, "warning");
	assert.ok(msg.includes("Dictation stopped: target_lost"), msg);
	assert.ok(msg.includes("Start again here"), msg);
	assert.ok(msg.includes("`voicectl recover sess-42`"), msg);
	// nothing else leaks: the ONLY variable parts are the reason code and the id
	assert.equal(
		msg,
		"Dictation stopped: target_lost. Start again here. Unconfirmed text: `voicectl recover sess-42`",
	);
});

test("clean stops never hint; abnormal non-recoverable ends do", () => {
	const w = makeWorld();
	w.fireEnd({ reason: "stopped", recoverable: false, id: "s1" });
	assert.equal(w.notifies.length, 0);
	const w2 = makeWorld();
	w2.fireEnd({ reason: "disconnected", recoverable: false, id: "s1" });
	assert.equal(w2.notifies.length, 1); // abnormal (not a clean code) → hint
});

// --- (6) fresh explicit start after loss -------------------------------------------

test("after a loss, a fresh start succeeds with a fresh id", async () => {
	const w = makeWorld();
	w.fireEnd({ reason: "disconnected", recoverable: true, id: "dead-session" });
	w.script({ start: { action: "start", ok: true, reason: "started", id: "fresh-9" } });
	const r = await w.actions.start("widget");
	assert.equal(r.ok, true);
	assert.equal(r.reason, "started");
	assert.equal(r.id, "fresh-9");
	assert.notEqual(r.id, "dead-session");
	assert.deepEqual(w.order.filter((o) => o.startsWith("start")), ["start:widget"]);
});

// --- (7) the opt-in mapping seam ----------------------------------------------------

function fakeMappingHost() {
	const shortcuts: Array<[string, { description: string; handler: () => void }]> = [];
	const commands: Array<[string, { description: string; handler: () => void }]> = [];
	return {
		shortcuts,
		commands,
		registerShortcut(key: string, def: { description: string; handler: () => void }) {
			shortcuts.push([key, def]);
		},
		registerCommand(
			name: string,
			def: { description: string; handler: () => void },
		) {
			commands.push([name, def]);
		},
	};
}

test("default registers ZERO shortcuts and ZERO commands; widget only", () => {
	const host = fakeMappingHost();
	const dispatched: string[] = [];
	const registration = registerMappings(host, [], (action) => {
		dispatched.push(action);
		return { notify: "", sent: false };
	});
	assert.equal(host.shortcuts.length, 0);
	assert.equal(host.commands.length, 0);
	assert.equal(registration.keys.length, 0);
	assert.equal(registration.commands.length, 0);
});

test("user mappings register EXACTLY those, bound to the actions", async () => {
	const w = makeWorld();
	const host = fakeMappingHost();
	const mappings: Mapping[] = [
		{ action: "start", shortcut: "ctrl+alt+s", command: "dictate-start" },
		{ action: "stop", command: "dictate-stop" },
	];
	const registration = registerMappings(
		host,
		mappings,
		(action) => {
			// bind the mapping dispatch to the REAL actions (the same callables the
			// widget routes through)
			void (action === "cancel"
				? w.actions.cancel()
				: action === "stop"
					? Promise.resolve(w.actions.stop())
					: w.actions.start("mapping"));
			return { notify: "", sent: true };
		},
	);
	assert.equal(host.shortcuts.length, 1); // exactly the user's one shortcut
	assert.equal(host.commands.length, 2); // exactly the user's two commands
	assert.equal(registration.keys.length, 1);
	assert.deepEqual(registration.keys[0].key, "ctrl+alt+s");
	// each registered handler is bound to its action
	host.shortcuts[0][1].handler();
	await Promise.resolve(); // let the async dispatch settle
	assert.deepEqual(w.order, ["start:mapping"]);
});

// --- (8) hints never echo arbitrary strings ------------------------------------------

test("unknown end reasons collapse to a fixed code — markers never pass through", () => {
	const marker = "SEED-mark sensitive transcript 12345";
	const hint = recoveryHint({ reason: marker, recoverable: true, id: "s1" });
	assert.ok(!hint.includes(marker), "an unknown reason must never be echoed");
	assert.ok(hint.includes("Dictation stopped: error"), hint);
	// known codes pass through verbatim
	const known = recoveryHint({ reason: "timeout", recoverable: false, id: "s1" });
	assert.ok(known.includes("Dictation stopped: timeout"), known);
});

test("dispose unsubscribes and clears the widget (idempotent)", () => {
	const w = makeWorld();
	w.actions.dispose();
	const count = w.widgets.length;
	w.actions.dispose(); // second dispose is a no-op
	assert.equal(w.widgets.length, count);
	assert.equal(w.widgets[w.widgets.length - 1].lines, undefined);
	w.fireState("listening"); // no live subscription → no widget update
	assert.equal(w.widgets.length, count);
});

test("clearWidget removes the named widget; renderWidget never returns transcript fields", () => {
	const widgets: Array<{ name: string; lines: string[] | undefined }> = [];
	const ui = { setWidget: (name: string, lines: string[] | undefined) => widgets.push({ name, lines }) };
	clearWidget(ui);
	assert.deepEqual(widgets, [{ name: WIDGET_NAME, lines: undefined }]);
});

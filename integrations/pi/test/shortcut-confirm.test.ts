// integrations/pi/test/shortcut-confirm.test.ts — unit tests for the confirmed-shortcut
// arbiter (P1.M3.T3.S2; BUG-005). PURE module: no Pi imports, no editor, no timers —
// the exact-match registry + the one synchronous confirmation window are asserted in
// isolation. Runner: node --test (package.json).
import * as assert from "node:assert/strict";
import test from "node:test";

import {
	createShortcutArbiter,
	type ChordMatcher,
	type ConfirmedKey,
} from "../src/ui/shortcut_confirm.ts";

const STOP: ConfirmedKey = { action: "stop", key: "ctrl+alt+s" };
const CANCEL: ConfirmedKey = { action: "cancel", key: "alt+c" };

test("isCandidate: EXACT registered chord matches; every other chord is ordinary input", () => {
	const arbiter = createShortcutArbiter();
	arbiter.setKeys([STOP, CANCEL]);
	assert.equal(arbiter.isCandidate("ctrl+alt+s"), "stop");
	assert.equal(arbiter.isCandidate("alt+c"), "cancel");
	// near-misses are NOT candidates (no prefix/partial/superset matching):
	assert.equal(arbiter.isCandidate("alt+s"), null, "missing modifier");
	assert.equal(arbiter.isCandidate("ctrl+shift+s"), null, "different modifier");
	assert.equal(arbiter.isCandidate("ctrl+alt+s+x"), null, "extra segment");
	assert.equal(arbiter.isCandidate("x"), null, "plain typing");
	assert.equal(arbiter.isCandidate(""), null, "empty data");
});

test("isCandidate: the default matcher compares CANONICAL key ids (parseKeybind), not raw strings", () => {
	// parseKeybind is case-insensitive and modifier-ordered by contract ("Ctrl+Alt+S"
	// → "ctrl+alt+s", "alt+ctrl+s" → "ctrl+alt+s"): equality is canonical, decided
	// by the normalizer — never a raw string comparison.
	const arbiter = createShortcutArbiter();
	arbiter.setKeys([STOP]);
	assert.equal(arbiter.isCandidate("Ctrl+Alt+S"), "stop");
	assert.equal(arbiter.isCandidate("alt+ctrl+s"), "stop", "modifiers canonicalized to registry order");
});

test("isCandidate: unknown chords and non-registered actions are ordinary input", () => {
	const arbiter = createShortcutArbiter();
	arbiter.setKeys([STOP]);
	assert.equal(arbiter.isCandidate("alt+c"), null, "only registered keys are candidates");
	arbiter.setKeys([STOP, CANCEL]);
	assert.equal(arbiter.isCandidate("alt+c"), "cancel");
});

test("setKeys: START keys are never candidates (no live guard while idle — fail shut)", () => {
	const arbiter = createShortcutArbiter();
	arbiter.setKeys([
		{ action: "stop", key: STOP.key },
		// "start" is not a ConfirmedAction — reach around the type to prove the runtime filter.
		{ action: "start", key: "ctrl+alt+v" } as unknown as ConfirmedKey,
	]);
	assert.equal(arbiter.isCandidate("ctrl+alt+v"), null, "start chord dropped by setKeys");
	assert.equal(arbiter.isCandidate("ctrl+alt+s"), "stop", "stop key retained");
});

test("setKeys: REPLACES the registry (not merges) — a re-registration starts clean", () => {
	const arbiter = createShortcutArbiter();
	arbiter.setKeys([STOP]);
	arbiter.setKeys([CANCEL]);
	assert.equal(arbiter.isCandidate("ctrl+alt+s"), null, "old key gone");
	assert.equal(arbiter.isCandidate("alt+c"), "cancel", "new key live");
});

test("confirmed lifecycle: begin → markDispatched → resolve(true) → window closed", () => {
	const arbiter = createShortcutArbiter();
	arbiter.setKeys([STOP]);
	assert.equal(arbiter.resolve(), null, "nothing open before begin");
	arbiter.begin("stop");
	assert.equal(arbiter.markDispatched("stop"), true, "the registered handler ran inside the window");
	assert.deepEqual(arbiter.resolve(), { action: "stop", confirmed: true });
	assert.equal(arbiter.resolve(), null, "resolve ALWAYS clears");
});

test("unconfirmed lifecycle: begin without dispatch resolves confirmed:false (fail shut)", () => {
	const arbiter = createShortcutArbiter();
	arbiter.setKeys([STOP]);
	arbiter.begin("stop");
	// Pi gave the chord to another extension / a restricted built-in consumed it / the
	// host returned consumed without calling our handler:
	assert.deepEqual(arbiter.resolve(), { action: "stop", confirmed: false });
	assert.equal(arbiter.resolve(), null);
});

test("markDispatched: false without begin, for a different action, or after resolve", () => {
	const arbiter = createShortcutArbiter();
	arbiter.setKeys([STOP, CANCEL]);
	assert.equal(arbiter.markDispatched("stop"), false, "no open window");
	arbiter.begin("stop");
	assert.equal(arbiter.markDispatched("cancel"), false, "different action than the open candidate");
	assert.equal(arbiter.markDispatched("stop"), true);
	assert.deepEqual(arbiter.resolve(), { action: "stop", confirmed: true });
	assert.equal(arbiter.markDispatched("stop"), false, "window closed");
});

test("a second begin REPLACES the stale open candidate", () => {
	const arbiter = createShortcutArbiter();
	arbiter.setKeys([STOP, CANCEL]);
	arbiter.begin("stop");
	arbiter.begin("cancel"); // stale window overwritten (single-threaded turns; defensive)
	assert.equal(arbiter.markDispatched("stop"), false, "the stale candidate is gone");
	assert.equal(arbiter.markDispatched("cancel"), true);
	assert.deepEqual(arbiter.resolve(), { action: "cancel", confirmed: true });
});

test("zero keys ⇒ every chord is ordinary input (the default, no-mappings extension)", () => {
	const arbiter = createShortcutArbiter();
	arbiter.setKeys([]);
	for (const chord of ["ctrl+alt+s", "alt+c", "ctrl+alt+v", "x"]) {
		assert.equal(arbiter.isCandidate(chord), null);
	}
	assert.equal(arbiter.resolve(), null);
});

test("an injected matcher is honored (the mount passes the host's chord normalizer)", () => {
	// Production injects pi-tui's matchesKey (raw terminal data vs key id); prove the
	// seam drives matching with a stand-in that recognizes one raw sequence.
	const hostMatch: ChordMatcher = (data, key) =>
		key === "ctrl+alt+s" && data === "\x1b\x13"; // legacy terminal encoding of ctrl+alt+s
	const arbiter = createShortcutArbiter({ matches: hostMatch });
	arbiter.setKeys([STOP, CANCEL]);
	assert.equal(arbiter.isCandidate("\x1b\x13"), "stop", "raw sequence via the injected matcher");
	assert.equal(arbiter.isCandidate("ctrl+alt+s"), null, "symbolic data is NOT raw terminal data for the host matcher");
	assert.equal(arbiter.isCandidate("\x1bc"), null);
});

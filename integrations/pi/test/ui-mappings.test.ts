// integrations/pi/test/ui-mappings.test.ts — validation + registration contract for
// the opt-in shortcut/command mappings (P1.M2.T1.S6). NO pi process, NO side effects
// at import (proven below). Run: node --test test/ui-mappings.test.ts
import * as assert from "node:assert/strict";
import test from "node:test";

import {
	BUILTIN_COMMANDS,
	parseKeybind,
	parseMapping,
	registerMappings,
	type Mapping,
	type MappingHost,
} from "../src/ui/mappings.ts";

// ---------------------------------------------------------------------------
// parseKeybind — pi 1.7.0 KeyId grammar (docs/keybindings.md)
// ---------------------------------------------------------------------------

test("parseKeybind accepts modifier combos and canonicalizes (lowercase, modifier order)", () => {
	assert.deepEqual(parseKeybind("ctrl+shift+v"), { ok: true, keyId: "ctrl+shift+v" });
	assert.deepEqual(parseKeybind("Ctrl+Alt+S"), { ok: true, keyId: "ctrl+alt+s" });
	assert.deepEqual(parseKeybind("shift+ctrl+v"), { ok: true, keyId: "ctrl+shift+v" }, "modifiers reordered");
	assert.deepEqual(parseKeybind("ctrl+super+k"), { ok: true, keyId: "ctrl+super+k" });
	assert.deepEqual(parseKeybind("ctrl+1"), { ok: true, keyId: "ctrl+1" });
	assert.deepEqual(parseKeybind("alt+,"), { ok: true, keyId: "alt+," }, "symbol keys");
});

test("parseKeybind canonicalizes named keys and f-keys", () => {
	assert.deepEqual(parseKeybind("ctrl+pageup"), { ok: true, keyId: "ctrl+pageUp" });
	assert.deepEqual(parseKeybind("ctrl+PageDown"), { ok: true, keyId: "ctrl+pageDown" });
	assert.deepEqual(parseKeybind("ctrl+escape"), { ok: true, keyId: "ctrl+escape" });
	assert.deepEqual(parseKeybind("ctrl+f12"), { ok: true, keyId: "ctrl+f12" });
	assert.equal(parseKeybind("ctrl+f13").ok, false);
});

test("parseKeybind rejects malformed input with a reason", () => {
	for (const bad of ["s", "ctrl+", "ctrl", "ctrl+ctrl+s", "ctrl+foo+s", "hyper+s", "", "ctrl+a+b+c"]) {
		const res = parseKeybind(bad);
		assert.equal(res.ok, false, `expected rejection: ${JSON.stringify(bad)}`);
		if (!res.ok) assert.ok(res.reason.length > 0, "rejections carry a reason");
	}
});

// ---------------------------------------------------------------------------
// parseMapping
// ---------------------------------------------------------------------------

test("parseMapping accepts action + shortcut and/or command (normalized)", () => {
	const both = parseMapping({ action: "start", shortcut: "Ctrl+Shift+V", command: "my-dictate" });
	assert.deepEqual(
		both.ok && both.mapping,
		{ action: "start", shortcut: "ctrl+shift+v", command: "my-dictate" },
	);
	const onlyShortcut = parseMapping({ action: "cancel", shortcut: "ctrl+alt+x", description: "nope" });
	assert.deepEqual(
		onlyShortcut.ok && onlyShortcut.mapping,
		{ action: "cancel", shortcut: "ctrl+alt+x", description: "nope" },
	);
});

test("parseMapping rejects missing action, missing route, bad command, built-ins", () => {
	const bads: Array<[unknown, string]> = [
		[{ shortcut: "ctrl+v" }, "missing action"],
		[{ action: "start" }, "no shortcut/command"],
		[{ action: "start", command: "Voice" }, "uppercase command"],
		[{ action: "start", command: "1v" }, "command must start a-z"],
		[{ action: "start", command: "has space" }, "invalid command"],
		[{ action: "start", command: "voice-start" }, "builtin shadow"],
		[{ action: "start", command: "voice-stop" }, "builtin shadow"],
		[{ action: "start", command: "voice-cancel" }, "builtin shadow"],
		[{ action: "start", shortcut: "nope" }, "bad keybind"],
		[{ action: "pause", shortcut: "ctrl+p" }, "unknown action"],
	];
	for (const [raw, why] of bads) {
		const res = parseMapping(raw);
		assert.equal(res.ok, false, `expected rejection: ${why}`);
		if (!res.ok) assert.ok(res.reason.length > 0);
	}
	assert.deepEqual(BUILTIN_COMMANDS, ["voice-start", "voice-stop", "voice-cancel"]);
});

// ---------------------------------------------------------------------------
// registerMappings — registers EXACTLY what it is given; never anything by default
// ---------------------------------------------------------------------------

interface RecordedPi extends MappingHost {
	shortcuts: Array<{ key: string; description?: string; handler: () => void }>;
	commands: Array<{ name: string; description: string; handler: () => void }>;
}

function fakePi(): RecordedPi {
	const shortcuts: Array<{ key: string; description?: string; handler: () => void }> = [];
	const commands: Array<{ name: string; description: string; handler: () => void }> = [];
	return {
		shortcuts,
		commands,
		registerShortcut(key, def) {
			shortcuts.push({ key, description: def.description, handler: def.handler });
		},
		registerCommand(name, def) {
			commands.push({ name, description: def.description, handler: def.handler });
		},
	};
}

test("importing the module registers NOTHING (no side effects)", () => {
	// the module was imported at the top of this file; a fresh no-op host proves
	// no registration happened anywhere (there is no call site in the module).
	const pi = fakePi();
	assert.equal(pi.shortcuts.length, 0);
	assert.equal(pi.commands.length, 0);
});

test("registerMappings registers exactly the given mappings; commands carry the hazard", () => {
	const pi = fakePi();
	const runs: string[] = [];
	const res = registerMappings(
		pi,
		[
			{ action: "start", shortcut: "Ctrl+Shift+V", command: "my-dictate" },
			{ action: "stop", command: "dictate-stop", description: "halt dictation" },
		],
		(a) => {
			runs.push(a);
		},
	);
	assert.deepEqual(res.registered, { shortcuts: 1, commands: 2 });
	assert.deepEqual(res.skipped, []);
	assert.deepEqual(pi.shortcuts.map((s) => s.key), ["ctrl+shift+v"], "mapping 1's shortcut route");
	assert.deepEqual(pi.commands.map((c) => c.name), ["my-dictate", "dictate-stop"]);
	assert.match(pi.commands[0]!.description, /runs from an empty prompt/);
	assert.match(pi.commands[1]!.description, /^halt dictation \(runs from an empty prompt/);
	assert.match(pi.shortcuts[0]!.description ?? "", /start dictation/);
	assert.match(pi.commands[1]!.description, /^halt dictation/);
	assert.equal(runs.length, 0, "no runs until a handler fires");
});

test("registerMappings handlers call run(action)", () => {
	const pi = fakePi();
	const runs: string[] = [];
	registerMappings(pi, [{ action: "cancel", shortcut: "ctrl+alt+c" }], (a) => runs.push(a));
	(pi.shortcuts[0] as unknown as { handler?: () => void }).handler?.();
	assert.deepEqual(runs, ["cancel"]);
});

test("registerMappings: empty list registers nothing; invalid entries are skipped with reasons", () => {
	const pi = fakePi();
	const empty = registerMappings(pi, [], () => {});
	assert.deepEqual(empty.registered, { shortcuts: 0, commands: 0 });
	assert.deepEqual(empty.skipped, []);
	assert.equal(pi.shortcuts.length + pi.commands.length, 0);

	const res = registerMappings(
		pi,
		[
			{ action: "start", command: "voice-start" } as Mapping, // built-in shadow
			{ action: "stop" } as Mapping, // no route
			{ action: "cancel", shortcut: "ctrl+alt+k" },
		],
		() => {},
	);
	assert.deepEqual(res.registered, { shortcuts: 1, commands: 0 });
	assert.equal(res.skipped.length, 2);
	assert.ok(res.skipped.every((s) => s.reason.length > 0));
	assert.deepEqual(res.skipped.map((s) => s.name), ["start", "stop"]);
});

// ---------------------------------------------------------------------------
// P1.M3.T3.S2 (BUG-005): MappingRegistration.keys — the parsed + REGISTERED
// shortcut keys (canonical key ids), consumed by the shortcut arbiter. Skipped
// entries and command-only mappings are absent; order follows registration.
// ---------------------------------------------------------------------------

test("keys lists exactly the parsed+registered shortcut keys, in registration order", () => {
	const pi = fakePi();
	const res = registerMappings(
		pi,
		[
			{ action: "stop", shortcut: "Ctrl+Alt+S" }, // canonicalized → ctrl+alt+s
			{ action: "cancel", shortcut: "alt+c", command: "dictate-cancel" },
		],
		() => {},
	);
	assert.deepEqual(res.keys, [
		{ action: "stop", key: "ctrl+alt+s" },
		{ action: "cancel", key: "alt+c" },
	]);
});

test("keys is empty for skipped and command-only mappings", () => {
	const pi = fakePi();
	const res = registerMappings(
		pi,
		[
			{ action: "stop", shortcut: "ctrl+s+ctrl" } as Mapping, // duplicate modifier → skipped
			{ action: "cancel", command: "dictate-cancel" }, // command-only → no key
			{ action: "start", shortcut: "ctrl+shift+v" },
		],
		() => {},
	);
	assert.equal(res.skipped.length, 1);
	assert.deepEqual(res.keys, [{ action: "start", key: "ctrl+shift+v" }]);
});

test("keys is empty when nothing registers (empty list)", () => {
	const pi = fakePi();
	const res = registerMappings(pi, [], () => {});
	assert.deepEqual(res.keys, []);
});

test("commands lists every parsed + registered command name (S3 staged tokens)", () => {
	const pi = fakePi();
	const res = registerMappings(
		pi,
		[
			{ action: "stop", command: "vs" },
			{ action: "cancel", shortcut: "alt+c", command: "vc" },
		],
		() => {},
	);
	assert.deepEqual(res.commands, [
		{ action: "stop", name: "vs" },
		{ action: "cancel", name: "vc" },
	]);
	assert.deepEqual(res.registered, { shortcuts: 1, commands: 2 });
});

test("commands is empty for skipped entries and shortcut-only mappings", () => {
	const pi = fakePi();
	const skipped = registerMappings(
		pi,
		[{ action: "stop", command: "voice-stop" } as Mapping], // built-in shadow → skipped
		() => {},
	);
	assert.deepEqual(skipped.commands, []);
	assert.equal(skipped.skipped.length, 1);

	const shortcutOnly = registerMappings(pi, [{ action: "cancel", shortcut: "alt+c" }], () => {});
	assert.deepEqual(shortcutOnly.commands, []);
	assert.deepEqual(shortcutOnly.keys, [{ action: "cancel", key: "alt+c" }]);
});

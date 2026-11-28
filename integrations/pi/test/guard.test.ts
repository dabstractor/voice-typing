// integrations/pi/test/guard.test.ts — the TargetGuard revocation laws
// (P1.M2.T1.S3): revoke BEFORE delegation/mutation (order asserted, not
// assumed), remap-aware external-action interception, stickiness, own-mutation
// immunity, byte-identical forwarding. Hermetic: mock client + fake editor
// harness; NO socket, NO desktop (R.7).
// Run: cd integrations/pi && timeout 180 npm test -- test/guard.test.ts
import * as assert from "node:assert/strict";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import test from "node:test";

import { DEFAULT_TARGET_MODE, type PinResult, type TargetMount } from "../src/target.ts";
import { TargetGuard, type ExternalKeyMatcher } from "../src/guard.ts";
import {
	currentVoiceClient,
	releaseVoiceClient,
	runVoiceAction,
	setNotifySink,
	setTargetGuardFactory,
} from "../session.ts";

/** Recorded stand-in for NativeSessionClient (structural — only lost()/start()
 * matter to the guard and the session smoke). */
class MockClient {
	lostCalls = 0;
	startCalls: string[] = [];
	lost(): void {
		this.lostCalls += 1;
		this.trace.push("client.lost"); // order proof: revoke → lost BEFORE delegation
	}
	trace: string[] = [];
	async start(opts: { context: string }): Promise<void> {
		this.startCalls.push(opts.context);
	}
}

/** Fake editor harness reproducing VoiceEditor's structural input order:
 * observe (onKeyObserved) → delegate (super.handleInput) → onInputSettled. */
class FakeEditor {
	lines: string[];
	caret: { line: number; col: number };
	revision = 3;
	mode: unknown = DEFAULT_TARGET_MODE;
	eligibilityOk = true;
	selection = false;
	voiceKeybindings: { matches: (data: string, keybinding: string) => boolean };
	onKeyObserved: ((data: string) => void) | null = null;
	onInputSettled: (() => void) | null = null;
	onTextChanged: ((text: string) => void) | null = null;
	onSubmitObserved: ((text: string) => void) | null = null;
	trace: string[]; // shared order record (client.lost + base delegation)
	baseCalls: string[] = [];
	private data = "hello world"; // the draft text (distinct from caret geometry)

	constructor(trace: string[], opts: { externalKeys?: string[] } = {}) {
		const external = new Set(opts.externalKeys ?? ["ctrl+g"]);
		this.voiceKeybindings = {
			matches: (data, keybinding) =>
				keybinding === "app.editor.external" && external.has(data),
		};
		this.lines = ["hello world", ""];
		this.caret = { line: 0, col: 11 };
		this.trace = trace;
	}

	getText(): string {
		return this.data;
	}
	getLines(): string[] {
		return this.lines;
	}
	getCursor(): { line: number; col: number } {
		return this.caret;
	}
	eligibility(): { ok: boolean; reason?: string } {
		return this.eligibilityOk ? { ok: true } : { ok: false, reason: "paste marker" };
	}
	hasSelection(): boolean {
		return this.selection;
	}
	/** S1's structural handleInput: observe FIRST, then delegate, then settle. */
	dispatchInput(data: string): void {
		this.onKeyObserved?.(data); // guard hooks here (revoke-before-delegation)
		this.trace.push(`base.handleInput:${data}`); // super.handleInput — the app/matcher acts HERE
		this.baseCalls.push(data);
		this.onInputSettled?.(); // post-application observation (caret/paste checks)
	}
	simulateChange(text: string, caret?: { line: number; col: number }): void {
		this.data = text;
		if (caret) this.caret = caret;
		this.revision++;
		this.onTextChanged?.(text); // S1 fires this for non-own changes
	}
	simulateSubmit(text: string): void {
		this.onSubmitObserved?.(text); // guard first…
		this.trace.push("app.submit"); // …then the app's submit handler
	}
}

function mkMount(editor: FakeEditor, overrides: Partial<TargetMount> = {}): TargetMount {
	return {
		instance: () => editor,
		checkMounted: () => true,
		valid: () => true,
		...overrides,
	};
}

/** Harness bundling editor + mount + client + guard with a shared order trace. */
function setup(opts: {
	mount?: Partial<TargetMount>;
	externalKeys?: string[];
	sendContext?: boolean;
} = {}) {
	const editor = new FakeEditor([], { externalKeys: opts.externalKeys });
	const client = new MockClient();
	client.trace = editor.trace; // one shared order record
	const matcher: ExternalKeyMatcher = {
		isExternal: (data: string) => editor.voiceKeybindings.matches(data, "app.editor.external"),
	};
	const mount = mkMount(editor, opts.mount);
	const guard = new TargetGuard({ mount, editor, client: () => client, matcher });
	const pinResult = guard.pin({ sendContext: opts.sendContext ?? true });
	return { editor, client, mount, guard, pinResult };
}

// --- the order law: revoke (→ client.lost) BEFORE delegation -------------------

test("user key revokes BEFORE the base sees input; input forwarded byte-identical", () => {
	const { editor, client, guard, pinResult } = setup();
	assert.equal(pinResult.ok, true);
	assert.equal(guard.live, true);
	editor.dispatchInput("x");
	// THE ORDER LAW, asserted: revoke completed (client.lost) before delegation…
	assert.deepEqual(editor.trace, ["client.lost", "base.handleInput:x"]);
	assert.deepEqual(editor.baseCalls, ["x"]); // …and the key still lands byte-identical
	assert.equal(guard.live, false);
	assert.equal(guard.revocationReason, "user_input");
	assert.equal(client.lostCalls, 1);
	// sticky: later observations do nothing, never un-revoke
	editor.simulateChange("more", { line: 0, col: 4 });
	assert.equal(client.lostCalls, 1);
	assert.equal(guard.checkpoint, null);
	assert.equal(guard.revocationReason, "user_input");
});

test("remapped external chord revokes as external_action BEFORE the action runs", () => {
	const { editor, guard } = setup({ externalKeys: ["ctrl+o"] }); // REMAPPED (not ctrl+g)
	assert.equal(guard.live, true);
	editor.dispatchInput("ctrl+o");
	assert.equal(guard.revocationReason, "external_action");
	assert.deepEqual(editor.trace, ["client.lost", "base.handleInput:ctrl+o"]);
	// the DEFAULT chord is NOT special anymore (matcher consulted, never hardcoded)
	const s2 = setup({ externalKeys: ["ctrl+o"] });
	s2.editor.dispatchInput("ctrl+g");
	assert.equal(s2.guard.revocationReason, "user_input");
});

test("external change revokes 'edit'; text+caret equal afterwards STILL revokes 'edit_and_return'", () => {
	const { editor, guard, client } = setup();
	editor.simulateChange("hello world!", { line: 0, col: 12 });
	assert.equal(guard.revocationReason, "edit");
	assert.equal(client.lostCalls, 1);
	// edit-AND-RETURN: the draft+caret end exactly at the pinned state — still a loss
	const s2 = setup();
	s2.editor.simulateChange(s2.editor.getText(), s2.editor.getCursor());
	assert.equal(s2.guard.revocationReason, "edit_and_return");
	assert.equal(s2.client.lostCalls, 1);
});

test("caret move revokes caret_move at the settled observation", () => {
	const { editor, guard } = setup();
	editor.caret = { line: 1, col: 0 }; // arrows moved the caret, text unchanged
	guard.observeSettled();
	assert.equal(guard.revocationReason, "caret_move");
});

test("paste marker pending at an observation revokes 'paste'", () => {
	const { editor, guard } = setup();
	editor.eligibilityOk = false; // an unexpanded paste segment appeared
	editor.simulateChange("pasted content", { line: 0, col: 14 });
	assert.equal(guard.revocationReason, "paste");
});

test("selection / mode change at an observation revoke", () => {
	const s1 = setup();
	s1.editor.selection = true;
	s1.editor.simulateChange("hello world!", { line: 0, col: 12 });
	assert.equal(s1.guard.revocationReason, "selection");
	// a mode change is caught at the settled observation (no change event fired)
	const s2 = setup();
	s2.editor.mode = "view";
	s2.guard.observeSettled();
	assert.equal(s2.guard.revocationReason, "mode_change");
});

test("submit revokes BEFORE the app's submit handler runs", () => {
	const { editor, guard, client } = setup();
	editor.simulateSubmit("hello world");
	// order: the guard's revoke (client.lost) precedes the app submit chain
	assert.deepEqual(editor.trace, ["client.lost", "app.submit"]);
	assert.equal(guard.revocationReason, "submit");
	assert.equal(client.lostCalls, 1);
});

test("own-mutation bracket: changes during S4's splice do NOT revoke", () => {
	const { editor, guard, client } = setup();
	guard.beginOwnMutation();
	editor.simulateChange("hello world voice", { line: 0, col: 17 });
	editor.dispatchInput("\x00");
	assert.equal(guard.live, true); // immune while the bracket is held
	assert.equal(client.lostCalls, 0);
	guard.endOwnMutation();
	editor.simulateChange("external!", { line: 0, col: 9 });
	assert.equal(guard.live, false); // external revokes again
	assert.equal(guard.revocationReason, "edit");
});

test("mount replaced (valid() flips false / unmounted) ⇒ revoke 'replaced'", () => {
	let valid = true;
	const s1 = setup({ mount: { valid: () => valid } });
	valid = false;
	s1.guard.observeSettled();
	assert.equal(s1.guard.revocationReason, "replaced");
	let mounted = true;
	const s2 = setup({ mount: { checkMounted: () => mounted } });
	mounted = false;
	s2.guard.observeSettled();
	assert.equal(s2.guard.revocationReason, "replaced");
});

test("revoke('shutdown')/revoke('client_lost') are sticky+idempotent; a revoked guard never resurrects", () => {
	const { guard, client } = setup();
	guard.revoke("shutdown");
	assert.equal(client.lostCalls, 1);
	guard.revoke("shutdown"); // idempotent
	guard.revoke("client_lost"); // a later loss never re-fires nor un-revokes
	assert.equal(client.lostCalls, 1);
	assert.equal(guard.revocationReason, "shutdown");
	// a revoked guard can never resurrect by pinning again (fail closed)
	const again: PinResult = guard.pin();
	assert.equal(again.ok, false);
});

test("assertLive: checkpoint while live; TargetLostError names the reason after revoke", () => {
	const { guard } = setup();
	const cp = guard.assertLive();
	assert.equal(cp.mode, DEFAULT_TARGET_MODE);
	guard.revoke("user_input");
	assert.throws(() => guard.assertLive(), /user_input/);
});

// --- session-level wiring (hermetic; NO socket is ever connected) -------------

/** Refused Start through the REAL session wiring: ONE visible reason, nothing
 * armed, NO socket write (the client never leaves idle — connect happens in
 * start(), which a refusal never reaches). */
test("session Start: refusal surfaces one reason and writes nothing; no target refuses too", () => {
	// fresh isolated XDG so ensureVoiceClient can never see a live daemon socket
	process.env.XDG_RUNTIME_DIR = fs.mkdtempSync(path.join(os.tmpdir(), "vtguard-xdg-"));
	const notes: string[] = [];
	setNotifySink((msg) => notes.push(msg));
	try {
		// no mounted editor target at all
		setTargetGuardFactory(null);
		let r = runVoiceAction("start");
		assert.equal(r.sent, false);
		assert.ok(notes.some((m) => m.includes("no mounted editor target")));

		// a mounted target that REFUSES (unsupported mode)
		const bad = new FakeEditor([]);
		bad.mode = "view";
		setTargetGuardFactory(() => {
			return new TargetGuard({
				mount: mkMount(bad),
				editor: bad,
				client: () => currentVoiceClient(),
			});
		});
		r = runVoiceAction("start");
		assert.equal(r.sent, false);
		assert.ok(notes.some((m) => m.includes("unsupported mode")));
		assert.ok(notes.some((m) => m.includes("no global fallback")));
		const c = currentVoiceClient();
		assert.ok(c !== null); // the client exists (lazy — nothing connected)
		assert.equal(c.state, "idle"); // start() never engaged: NO socket write
	} finally {
		releaseVoiceClient(); // revokes the target + closes (idempotent)
		setTargetGuardFactory(null);
		setNotifySink(() => {});
	}
});

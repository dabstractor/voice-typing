// integrations/pi/test/splice.test.ts — the S4 splice contract matrix
// (P1.M2.T1.S4): shared pad vectors (the fixture IS the oracle), UTF-16
// caret math incl. astral/combining (never folded), ONE insertTextAtCursor =
// ONE undo snapshot with neighbours intact, refusals BEFORE mutation,
// uncertainty (throw/mismatch/caret-drift/re-pin/ack-refusal) revoking with
// NO retry/undo/compensation, ack exactly once and LAST — plus the session
// wiring over a real loopback socket with a scripted in-process peer (no
// daemon, no PTY, no desktop — R.7).
// Run: cd integrations/pi && timeout 180 node --test test/splice.test.ts
import * as assert from "node:assert/strict";
import * as fs from "node:fs";
import * as net from "node:net";
import * as os from "node:os";
import * as path from "node:path";
import test from "node:test";

import {
	applySplice,
	isInsertableExactly,
	planSplice,
	splicePadding,
	utf16Len,
	type SpliceDeps,
	type SpliceOutcome,
	type SplicePlan,
} from "../src/splice.ts";
import { TargetGuard } from "../src/guard.ts";
import {
	currentVoiceClient,
	releaseVoiceClient,
	runVoiceAction,
	setNotifySink,
	setSpliceRender,
	setTargetGuardFactory,
} from "../session.ts";
import { MockEditor } from "./mock-editor.ts";

const PHRASE = "Zoë — naïve 日本語 🫡"; // 18 UTF-16 units (the 🫡 is 2) — seam proof #9
const FIXTURE = JSON.parse(
	fs.readFileSync(
		path.resolve(import.meta.dirname, "../../../tests/fixtures/editor_v1.json"),
		"utf8",
	),
) as {
	cases: Array<{ name: string; kind: string; before: string; text: string; after: string; expect: [string, string] }>;
};

/** Structural client: lost() for the guard; ack for the splice deps. */
class SpliceClient {
	lostCalls = 0;
	ackCalls: number[] = [];
	ackOk = true;
	lost(): void {
		this.lostCalls += 1;
	}
	ack(seq: number): boolean {
		this.ackCalls.push(seq);
		return this.ackOk;
	}
}

/** Harness: editor + guard (pre-pinned) + recorded deps. `trace` pins the
 * ORDERING LAW (insert → … → render → ack LAST). */
function makeRig(
	lines: string[] = ["hello"],
	caret: { line: number; col: number } = { line: 0, col: 5 },
) {
	const editor = new MockEditor(lines, caret);
	const client = new SpliceClient();
	const guard = new TargetGuard({
		mount: {
			instance: () => editor,
			checkMounted: () => true,
			valid: () => true,
		},
		editor,
		client: () => client,
	});
	const pinned = guard.pin();
	if (!pinned.ok) throw new Error(`rig pin refused: ${pinned.reason}`);
	const trace: string[] = [];
	const warns: string[] = [];
	let renders = 0;
	const deps: SpliceDeps = {
		requestRender: () => {
			renders += 1;
			trace.push("render");
		},
		warn: (msg: string) => {
			warns.push(msg);
			trace.push("warn");
		},
		ack: (seq: number) => {
			trace.push(`ack:${seq}`);
			return client.ack(seq);
		},
	};
	const origInsert = editor.insertTextAtCursor.bind(editor);
	editor.insertTextAtCursor = (text: string) => {
		trace.push("insert");
		origInsert(text);
	};
	return { editor, client, guard, deps, trace, warns, renders: () => renders };
}

function outcome(seq: number, text: string, rig: ReturnType<typeof makeRig>): SpliceOutcome {
	return applySplice(rig.editor, rig.guard, { seq, text }, rig.deps);
}

// --- padding: the shared fixture is the oracle -----------------------------------

test("all 18 shared pad vectors pass through splicePadding (fixture is the oracle)", () => {
	const pads = FIXTURE.cases.filter((c) => c.kind === "pad");
	assert.equal(pads.length, 18);
	for (const c of pads) {
		assert.deepEqual(splicePadding(c.before, c.text, c.after), c.expect, `vector ${c.name}`);
	}
});

test("JS mirror traps: U+001C is space, U+FEFF is not, astral neighbour via code points", () => {
	assert.deepEqual(splicePadding("abc\u001c", "x", ""), ["", ""]); // Python isspace ⇒ no left pad
	assert.deepEqual(splicePadding("abc\ufeff", "x", ""), [" ", ""]); // JS \s, NOT Python-space ⇒ LEFT pad
	assert.deepEqual(splicePadding("\ud83e\udee1", "x", ""), [" ", ""]); // 🫡 as surrogate PAIR units
	assert.deepEqual(splicePadding("🫡", "x", ""), [" ", ""]); // astral neighbour still one code point
	assert.deepEqual(splicePadding("", "x", "y"), ["", " "]); // empty before ⇒ no left pad
	assert.deepEqual(splicePadding("a", "x", " y"), [" ", ""]); // whitespace after ⇒ no right pad
});

// --- insertability (refuse BEFORE mutation) ---------------------------------------

test("isInsertableExactly refuses every control class", () => {
	assert.equal(isInsertableExactly("plain words"), true);
	for (const bad of [
		"a\nb", // LF
		"a\rb", // CR
		"a\r\nb", // CRLF
		"a\tb", // TAB
		"a\u0000b", // NUL
		"a\u0001b", // C0
		"a\u007fb", // DEL
		"a\u009fb", // C1
		"a\u2028b", // LINE SEPARATOR
		"a\u2029b", // PARAGRAPH SEPARATOR
		"a\ud800b", // lone surrogate
		"\udfff", // lone low surrogate
	]) {
		assert.equal(isInsertableExactly(bad), false, `U+${bad.codePointAt(0)?.toString(16)} must refuse`);
	}
});

// --- planSplice / utf16Len: exact UTF-16 caret math, no folding -------------------

function plan(lines: string[], caret: { line: number; col: number }, text: string): SplicePlan {
	return planSplice(lines, caret, text);
}

test("utf16Len counts UTF-16 units: the seam-proof phrase is 18 units, doubled 36", () => {
	assert.equal(utf16Len(PHRASE), 18); // seam proof #9: one copy = 18 units
	assert.equal(utf16Len(PHRASE + PHRASE), 36); // the lab's {0,36} = two 18-unit copies
	assert.equal(utf16Len("e\u0301"), 2); // combining mark is NOT folded
});

test("planSplice predicts text + caret exactly (astral/combining stay uncomposed)", () => {
	const p1 = plan([""], { line: 0, col: 0 }, PHRASE);
	assert.equal(p1.ok, true);
	if (p1.ok) {
		assert.equal(p1.payload, PHRASE); // empty neighbours ⇒ no pads
		assert.equal(utf16Len(p1.payload), 18);
		assert.deepEqual(p1.caret, { line: 0, col: 18 });
	}
	const p2 = plan([""], { line: 0, col: 0 }, PHRASE + PHRASE);
	assert.equal(p2.ok, true);
	if (p2.ok) assert.deepEqual(p2.caret, { line: 0, col: 36 }); // the seam-proof measurement
	const p3 = plan(["a"], { line: 0, col: 1 }, "e\u0301");
	assert.equal(p3.ok, true);
	if (p3.ok) {
		assert.equal(p3.payload, " e\u0301"); // left pad ("a" would touch the text)
		assert.deepEqual(p3.caret, { line: 0, col: 4 }); // 1 + 1 pad + 2 units — never folded
	}
});

test("planSplice refuses out-of-range carets", () => {
	assert.deepEqual(plan(["hello"], { line: 0, col: 6 }, "x"), { ok: false, reason: "caret_out_of_range" });
	assert.deepEqual(plan(["hello"], { line: 1, col: 0 }, "x"), { ok: false, reason: "caret_out_of_range" });
	assert.deepEqual(plan([], { line: 0, col: 0 }, "x"), { ok: false, reason: "caret_out_of_range" });
});

// --- the applied flow: ONE insert, ONE undo step, render, ack LAST ----------------

test("applied offer: one insert, exact read-back, checkpoint advanced once, render then ack", () => {
	const rig = makeRig(["hello", "keep me"], { line: 0, col: 5 });
	const before = rig.guard.checkpoint;
	const out = outcome(1, "world", rig);
	assert.deepEqual(out, { kind: "applied", seq: 1, caret: { line: 0, col: 11 } });
	assert.deepEqual(rig.editor.getLines(), ["hello world", "keep me"]); // neighbours intact
	assert.deepEqual(rig.editor.getCursor(), { line: 0, col: 11 }); // end-of-insert, UTF-16
	assert.equal(rig.editor.calls.insertTextAtCursor, 1); // exactly ONE call
	assert.equal(rig.editor.calls.undoSnapshots, 1); // ONE undo step
	assert.deepEqual(rig.client.ackCalls, [1]); // exactly one ack
	assert.equal(rig.renders(), 1); // render BEFORE ack (trace proves the order)
	assert.deepEqual(rig.trace, ["insert", "render", "ack:1"]); // ack is LAST
	// the checkpoint advanced EXACTLY once, to the post-edit state:
	const after = rig.guard.checkpoint;
	assert.ok(after && before);
	assert.equal(after.revision, before.revision + 1);
	assert.deepEqual(after.caret, { line: 0, col: 11 });
});

test("undo restores the exact pre-splice text + caret; two offers = two undo steps", () => {
	const rig = makeRig(["hello ", "tail"], { line: 0, col: 6 });
	assert.equal(outcome(1, "there", rig).kind, "applied");
	assert.deepEqual(rig.editor.getLines(), ["hello there", "tail"]);
	assert.equal(outcome(2, "now", rig).kind, "applied");
	assert.deepEqual(rig.editor.getLines(), ["hello there now", "tail"]);
	assert.equal(rig.editor.calls.undoSnapshots, 2); // ONE per offer, not merged
	rig.editor.undo(); // undoes offer 2 only
	assert.deepEqual(rig.editor.getLines(), ["hello there", "tail"]);
	assert.deepEqual(rig.editor.getCursor(), { line: 0, col: 11 });
	rig.editor.undo(); // undoes offer 1: back to the pre-splice state
	assert.deepEqual(rig.editor.getLines(), ["hello ", "tail"]);
	assert.deepEqual(rig.editor.getCursor(), { line: 0, col: 6 });
	assert.equal(rig.client.ackCalls.length, 2);
});

test("user-typed prefix adjacency: undo after splice restores the typed state", () => {
	// The user types BEFORE the guard pins (typing afterwards would revoke the
	// target — observeChange('edit') — and no splice may ever run).
	const editor = new MockEditor([""], { line: 0, col: 0 });
	const client = new SpliceClient();
	const guard = new TargetGuard({
		mount: { instance: () => editor, checkMounted: () => true, valid: () => true },
		editor,
		client: () => client,
	});
	editor.typeText("hello "); // user keystrokes: revision bumps, NO undo snapshot
	assert.equal(guard.pin().ok, true);
	const deps: SpliceDeps = {
		requestRender: () => {},
		warn: () => {},
		ack: (seq) => client.ack(seq),
	};
	const out = applySplice(editor, guard, { seq: 1, text: "there" }, deps);
	assert.equal(out.kind, "applied");
	assert.deepEqual(editor.getLines(), ["hello there"]); // "hello " ends in space ⇒ no left pad
	editor.undo();
	assert.deepEqual(editor.getLines(), ["hello "]); // the user's words survive
	assert.deepEqual(editor.getCursor(), { line: 0, col: 6 });
	assert.deepEqual(client.ackCalls, [1]);
});

// --- refusals BEFORE mutation ------------------------------------------------------

test("uninsertable payloads refuse before ANY editor call (lost, warned, no ack)", () => {
	for (const text of ["a\nb", "a\tb", "a\rb", "a\u0000b", "a\u007fb", "a\u009fb", "a\u2028b", "a\u2029b", "a\ud800b"]) {
		const rig = makeRig();
		const out = outcome(7, text, rig);
		assert.deepEqual(out, { kind: "refused", seq: 7, reason: "not_insertable" }, text);
		assert.equal(rig.editor.calls.insertTextAtCursor, 0);
		assert.equal(rig.editor.calls.undoSnapshots, 0);
		assert.equal(rig.client.lostCalls, 1); // revoke ⇒ client.lost()
		assert.equal(rig.client.ackCalls.length, 0); // NEVER acked
		assert.equal(rig.warns.length, 1); // ONE concise warning
	}
});

test("caret out of range refuses before any editor call", () => {
	// A caret that addresses no existing line/col (e.g. the line shrank after
	// the pin) ⇒ refused BEFORE mutation, revoked, no ack.
	const editor = new MockEditor(["hello"], { line: 0, col: 2 });
	const client = new SpliceClient();
	const guard = new TargetGuard({
		mount: { instance: () => editor, checkMounted: () => true, valid: () => true },
		editor,
		client: () => client,
	});
	assert.equal(guard.pin().ok, true);
	editor.lines.length = 0; // the caret now addresses no line
	editor.lines.push("");
	const res = applySplice(
		editor,
		guard,
		{ seq: 4, text: "x" },
		{
			requestRender: () => {},
			warn: () => {},
			ack: () => true,
		},
	);
	assert.deepEqual(res, { kind: "refused", seq: 4, reason: "caret_out_of_range" });
	assert.equal(editor.calls.insertTextAtCursor, 0);
	assert.equal(client.lostCalls, 1);
	assert.equal(client.ackCalls.length, 0);
});

test("empty text is a zero-diff: ack without any mutation or re-pin", () => {
	const rig = makeRig(["hello"], { line: 0, col: 5 });
	const rev = rig.guard.checkpoint?.revision;
	const out = outcome(5, "", rig);
	assert.deepEqual(out, { kind: "zero_diff", seq: 5 });
	assert.equal(rig.editor.calls.insertTextAtCursor, 0);
	assert.deepEqual(rig.client.ackCalls, [5]);
	assert.deepEqual(rig.trace, ["ack:5"]); // no render, no insert
	assert.equal(rig.guard.checkpoint?.revision, rev); // checkpoint NOT advanced
});

// --- uncertainty revokes (no retry, no undo, no compensation) ----------------------

test("thrown mutation + exact read-back ⇒ applied (the read-back alone decides)", () => {
	const rig = makeRig(["hello"], { line: 0, col: 5 });
	rig.editor.insertBehavior = "throwAfterInsert";
	const out = outcome(1, "up", rig);
	assert.deepEqual(out, { kind: "applied", seq: 1, caret: { line: 0, col: 8 } });
	assert.deepEqual(rig.client.ackCalls, [1]);
	assert.equal(rig.client.lostCalls, 0);
});

test("thrown mutation + mismatched read-back ⇒ uncertain: no ack, no undo, revoke", () => {
	const rig = makeRig(["hello"], { line: 0, col: 5 });
	rig.editor.insertBehavior = "throw";
	const out = outcome(1, "up", rig);
	assert.equal(out.kind, "uncertain");
	assert.deepEqual(rig.client.ackCalls, []); // NEVER acked
	assert.equal(rig.client.lostCalls, 1); // revoked ⇒ lost()
	assert.equal(rig.editor.calls.undo, 0); // NO compensating undo
	assert.equal(rig.renders(), 0); // nothing to render — nothing verified
	assert.equal(rig.warns.length, 1);
	assert.deepEqual(rig.editor.getLines(), ["hello"]); // text stays as it was
});

test("text mismatch (short insert) ⇒ uncertain — never re-pinned, never healed", () => {
	const rig = makeRig(["hello"], { line: 0, col: 5 });
	rig.editor.insertBehavior = "wrongText";
	const out = outcome(1, "there", rig);
	assert.equal(out.kind, "uncertain");
	assert.deepEqual(rig.client.ackCalls, []);
	assert.equal(rig.client.lostCalls, 1);
	assert.equal(rig.editor.calls.undo, 0); // the landed text STAYS (no compensation)
});

test("caret drift after insert ⇒ uncertain", () => {
	const rig = makeRig(["hello"], { line: 0, col: 5 });
	rig.editor.insertBehavior = "caretDrift";
	const out = outcome(1, "there", rig);
	assert.equal(out.kind, "uncertain");
	assert.deepEqual(rig.client.ackCalls, []);
	assert.equal(rig.client.lostCalls, 1);
});

test("editor-side NFC folding ⇒ uncertain — comparisons are code-point exact", () => {
	const rig = makeRig(["e"], { line: 0, col: 1 });
	rig.editor.insertBehavior = "nfcFold";
	const out = outcome(1, "e\u0301", rig); // the editor folds é → read-back ≠ prediction
	assert.equal(out.kind, "uncertain");
	assert.deepEqual(rig.client.ackCalls, []);
});

test("failed re-pin (paste marker appears) ⇒ uncertain('re_pin_failed')", () => {
	const rig = makeRig(["hello"], { line: 0, col: 5 });
	rig.editor.eligibilityAfterEditOk = false; // the edit lands, then eligibility degrades
	const out = outcome(1, "there", rig);
	assert.equal(out.kind, "uncertain");
	assert.ok((out as { reason?: string }).reason?.includes("re_pin_failed"));
	assert.deepEqual(rig.client.ackCalls, []); // unverified ⇒ never acked
	assert.equal(rig.client.lostCalls, 1);
});

test("ack refusal (false) ⇒ one warning + revoke; exactly ONE ack, no second ack", () => {
	const rig = makeRig(["hello"], { line: 0, col: 5 });
	rig.client.ackOk = false;
	const out = outcome(1, "there", rig);
	assert.deepEqual(out, { kind: "applied", seq: 1, caret: { line: 0, col: 11 } }); // the edit verified
	assert.deepEqual(rig.client.ackCalls, [1]); // exactly once — never resent
	assert.equal(rig.client.lostCalls, 1); // client_lost revoke
	assert.equal(rig.warns.length, 1);
});

test("checkpoint not live at offer time ⇒ revoked, zero editor calls, no ack", () => {
	const rig = makeRig(["hello"], { line: 0, col: 5 });
	rig.guard.revoke("user_input"); // e.g. the user typed between pin and offer
	const out = outcome(9, "there", rig);
	assert.deepEqual(out, { kind: "revoked", seq: 9 });
	assert.equal(rig.editor.calls.insertTextAtCursor, 0);
	assert.deepEqual(rig.client.ackCalls, []);
});

// --- session wiring: onOffer → applySplice → ack, over a real loopback socket ------

function spinPeer(
	sockPath: string,
	sent: { applied: string[]; lost: string[] },
	onListening: (sendFinal: (seq: number, text: string) => void) => void,
): net.Server {
	const server = net.createServer((conn) => {
		conn.setEncoding("utf8");
		let buf = "";
		conn.on("data", (chunk) => {
			buf += chunk;
			let idx;
			while ((idx = buf.indexOf("\n")) >= 0) {
				const line = buf.slice(0, idx);
				buf = buf.slice(idx + 1);
				if (!line) continue;
				let msg: Record<string, unknown>;
				try {
					msg = JSON.parse(line) as Record<string, unknown>;
				} catch {
					continue;
				}
				const id = msg.id as string;
				if (msg.cmd === "editor-start") {
					conn.write(JSON.stringify({ event: "starting", id }) + "\n");
					conn.write(JSON.stringify({ event: "listening", id, context_seeded: false }) + "\n");
					onListening((seq, text) =>
						conn.write(JSON.stringify({ event: "final", id, seq, text }) + "\n"),
					);
				} else if (msg.cmd === "applied") {
					sent.applied.push(line);
				} else if (msg.cmd === "lost") {
					sent.lost.push(line);
				} else if (msg.cmd === "ping") {
					conn.write(JSON.stringify({ event: "pong", id }) + "\n");
				}
			}
		});
	});
	return server;
}

async function waitFor(pred: () => boolean, ms = 5000, what = "condition"): Promise<void> {
	const start = Date.now();
	while (!pred()) {
		if (Date.now() - start > ms) throw new Error(`waitFor timeout: ${what}`);
		await new Promise((r) => setTimeout(r, 10));
	}
}

test("session onOffer routes through applySplice: splice, render, ack; zero-diff acks; refusal loses", async () => {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "vt-splice-session-"));
	const sockDir = path.join(dir, "voice-typing");
	fs.mkdirSync(sockDir, { recursive: true });
	const sockPath = path.join(sockDir, "control.sock");
	const sent = { applied: [] as string[], lost: [] as string[] };
	let sendFinal: ((seq: number, text: string) => void) | null = null;
	const server = spinPeer(sockPath, sent, (send) => {
		sendFinal = send;
	});
	await new Promise<void>((resolve) => server.listen(sockPath, () => resolve()));
	const prevEnv = process.env.XDG_RUNTIME_DIR;
	process.env.XDG_RUNTIME_DIR = dir;
	const warns: string[] = [];
	setNotifySink((msg) => warns.push(msg));
	let renders = 0;
	setSpliceRender(() => {
		renders += 1;
	});
	const editor = new MockEditor(["hello"], { line: 0, col: 5 });
	setTargetGuardFactory(() => {
		return new TargetGuard({
			mount: {
				instance: () => editor,
				checkMounted: () => true,
				valid: () => true,
			},
			editor,
			client: () => currentVoiceClient(),
		});
	});
	try {
		const started = runVoiceAction("start");
		assert.equal(started.sent, true);
		await waitFor(() => currentVoiceClient()?.state === "listening", 5000, "listening");
		sendFinal!(1, "there");
		await waitFor(() => sent.applied.length === 1, 5000, "applied#1");
		assert.deepEqual(JSON.parse(sent.applied[0]), { cmd: "applied", id: JSON.parse(sent.applied[0]).id, seq: 1 });
		assert.deepEqual(editor.getLines(), ["hello there"]); // ONE splice landed
		assert.deepEqual(editor.getCursor(), { line: 0, col: 11 });
		assert.equal(editor.calls.undoSnapshots, 1);
		assert.equal(editor.calls.insertTextAtCursor, 1);
		assert.equal(editor.calls.setText, 0);
		assert.equal(renders, 1);

		sendFinal!(2, ""); // zero-diff final: acked WITHOUT any mutation
		await waitFor(() => sent.applied.length === 2, 5000, "applied#2");
		assert.deepEqual(editor.getLines(), ["hello there"]); // unchanged
		assert.equal(editor.calls.insertTextAtCursor, 1);

		sendFinal!(3, "bad\nline"); // uninsertable ⇒ refused before mutation ⇒ lost()
		await waitFor(() => sent.lost.length === 1, 5000, "lost");
		await waitFor(() => warns.some((w) => w.includes("refused")), 5000, "refusal warning");
		assert.equal(sent.applied.length, 2); // NEVER acked
		assert.equal(editor.calls.insertTextAtCursor, 1); // zero editor calls
	} finally {
		releaseVoiceClient();
		setTargetGuardFactory(null);
		setSpliceRender(null);
		setNotifySink(() => {}); // restore the silent-console fallback
		process.env.XDG_RUNTIME_DIR = prevEnv;
		await new Promise<void>((resolve) => server.close(() => resolve()));
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

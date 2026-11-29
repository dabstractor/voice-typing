// integrations/pi/test/loss-notice.test.ts — BUG-009 (P1.M3.T3.S4): the local-loss
// notice is CONDITIONAL and TRUTHFUL. A `connect:` failure keeps the setup text
// verbatim (no id, no hint); every other loss states only what THIS adapter
// established (listening reached, verified inserts, uncertain edits) and phrases the
// recovery hint as a condition keyed to THAT session's id — never "nothing was typed"
// while a passage may be in the editor, never "are safe on the daemon", and never a
// recovery request (no `editor-recover` frame, no child process). The
// daemon-authoritative `ended.recoverable` notice stays a distinct, unchanged path.
//
// PART A pins the pure `lossMessage` table byte-exactly. PART B drives the REAL
// session.ts wiring (ensureVoiceClient → NativeSessionClient → applySplice → the
// ledger → onLoss) over a FakeClock + scriptable transport (file-private fakes, the
// repo convention — shapes copied from client.test.ts) so timer-based losses
// (lease:timeout, write:expired) are covered hermetically: NO socket, NO daemon,
// NO PTY, NO real timers, an isolated XDG_RUNTIME_DIR under os.tmpdir().
//
// Hermeticity (R.7 / AGENTS.md Rule 3): every scratch dir is removed in `finally`;
// every module singleton is restored (setNotifySink, setVoiceIoForTest,
// setTargetGuardFactory, releaseVoiceClient).
import * as assert from "node:assert/strict";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import test from "node:test";

import type { EditorComponent } from "@earendil-works/pi-tui";

import type { Clock, SocketLike } from "../native-client.ts";
import { TargetGuard } from "../src/guard.ts";
import {
	currentVoiceClient,
	endMessage,
	lossMessage,
	releaseVoiceClient,
	runVoiceAction,
	setNotifySink,
	setTargetGuardFactory,
	setVoiceIoForTest,
	type LossFacts,
} from "../session.ts";
import { MockEditor } from "./mock-editor.ts";

const enc = new TextEncoder();

// ===========================================================================
// PART A — the pure message table (no client, no I/O)
// ===========================================================================

const LISTENING: LossFacts = { listening: true, inserted: 0, uncertain: 0, acksSent: 0 };

test("pure table: connect failure keeps the setup text VERBATIM (no id, no hint)", () => {
	assert.equal(
		lossMessage("connect:ECONNREFUSED", "ignored-id", LISTENING),
		"voice-typing: could not reach the voice-typing daemon (ECONNREFUSED) — is it running? Nothing was typed.",
	);
});

test("pure table: verified insert + clean loss → 'stay there' + the duplicate-caveat hint", () => {
	assert.equal(
		lossMessage("eof", "id-7", { ...LISTENING, inserted: 1, acksSent: 1 }),
		"voice-typing: dictation stopped (eof). The 1 passage already inserted into this editor stay there. " +
			"If the daemon still holds unconfirmed words for this session, `voicectl recover id-7` prints them — " +
			"they may include a passage already in the editor, so check before using them.",
	);
	assert.match(
		lossMessage("lease:timeout", "id-7", { ...LISTENING, inserted: 2 }),
		/The 2 passages already inserted into this editor stay there\./,
	);
});

test("pure table: nothing inserted, listening reached → the kept-words hint", () => {
	assert.equal(
		lossMessage("ack:timeout", "id-9", LISTENING),
		"voice-typing: dictation stopped (ack:timeout). Nothing was inserted into this editor by this session. " +
			"If the daemon kept any words for this session, `voicectl recover id-9` prints them.",
	);
});

test("pure table: loss BEFORE listening says so explicitly", () => {
	assert.equal(
		lossMessage("eof", "id-3", { ...LISTENING, listening: false }),
		"voice-typing: dictation stopped (eof). Nothing was inserted into this editor by this session. " +
			"The session never reached listening. " +
			"If the daemon kept any words for this session, `voicectl recover id-3` prints them.",
	);
});

test("pure table: uncertain edits are counted as 'may be partly inserted'", () => {
	const msg = lossMessage("eof", "id-5", { ...LISTENING, inserted: 1, uncertain: 1 });
	assert.match(msg, / 1 passage may be partly inserted — check the editor\./);
	assert.match(lossMessage("eof", "id-5", { ...LISTENING, uncertain: 2 }), /2 passages may be partly inserted/);
});

test("pure table: a write-stall after an insert → the 'may list it again' hint", () => {
	assert.equal(
		lossMessage("write:expired", "id-11", { ...LISTENING, inserted: 1, acksSent: 1 }),
		"voice-typing: dictation stopped (write:expired). The 1 passage already inserted into this editor stay there. " +
			"The daemon may not have received the confirmation of the last passage: `voicectl recover id-11` may list it again — " +
			"check before using it.",
	);
});

test("pure table: no non-connect message ever claims daemon retention or an untouched draft", () => {
	const reasons = [
		"eof",
		"lease:timeout",
		"ack:timeout",
		"start:timeout",
		"write:expired",
		"write:error",
		"malformed_json",
		"invalid_utf8",
		"frame:invalid",
		"protocol:bad",
	];
	const shapes: LossFacts[] = [
		{ listening: true, inserted: 0, uncertain: 0, acksSent: 0 },
		{ listening: true, inserted: 1, uncertain: 0, acksSent: 1 },
		{ listening: true, inserted: 2, uncertain: 1, acksSent: 2 },
		{ listening: false, inserted: 0, uncertain: 0, acksSent: 0 },
	];
	for (const reason of reasons) {
		for (const facts of shapes) {
			const msg = lossMessage(reason, "sid", facts);
			assert.doesNotMatch(
				msg,
				/are safe|Your last words|nothing was typed|No dictated text|retains the/i,
				`${reason} ${JSON.stringify(facts)}: ${msg}`,
			);
			assert.equal((msg.match(/sid/g) ?? []).length, 1, `the id appears exactly ONCE: ${msg}`);
			assert.match(msg, /voicectl recover sid/);
			assert.ok(msg.includes("dictation stopped"), msg);
			assert.ok(!msg.includes("ignored"), msg);
		}
	}
	// the connect branch is the ONLY text with neither the hint nor the id
	const connect = lossMessage("connect:x", "sid", LISTENING);
	assert.ok(!connect.includes("voicectl") && !connect.includes("sid"), connect);
});

// ===========================================================================
// PART B — the REAL session.ts wiring over file-private fakes
// ===========================================================================

/** Manual clock: advance(ms) fires due timers in order (ties by arming order) and
 * YIELDS to the macrotask queue after each — a fired timer's async continuations
 * (e.g. a ping write re-arming the next ping) run before the NEXT timer fires, exactly
 * as with the real clock (shape copied from client.test.ts's FakeClock). */
class FakeClock implements Clock {
	private t = 0;
	private seq = 0;
	private jobs = new Map<number, { at: number; fn: () => void }>();

	now(): number {
		return this.t;
	}

	setTimeout(fn: () => void, ms: number): unknown {
		const id = ++this.seq;
		this.jobs.set(id, { at: this.t + ms, fn });
		return id;
	}

	clearTimeout(handle: unknown): void {
		this.jobs.delete(handle as number);
	}

	async advance(ms: number): Promise<void> {
		const target = this.t + ms;
		for (;;) {
			let dueId: number | null = null;
			let dueAt = Number.POSITIVE_INFINITY;
			for (const [id, job] of this.jobs) {
				if (job.at <= target && job.at < dueAt) {
					dueId = id;
					dueAt = job.at;
				}
			}
			if (dueId === null) break;
			const job = this.jobs.get(dueId)!;
			this.jobs.delete(dueId);
			this.t = Math.max(this.t, job.at);
			job.fn();
			await new Promise<void>((r) => setTimeout(r, 0)); // settle the fired timer's continuations
		}
		this.t = target;
	}
}

/** Scriptable transport: records writes, pushes JSON events at will, can EOF, can hang
 * writes past the client's 2 s write cap, can fail the connect (shape from
 * client.test.ts's FakeServerTransport). NO socket is ever created. */
class FakeTransport implements SocketLike {
	writes: string[] = [];
	hangWrites = false;
	connectError: string | null = null;
	private closed = false;
	private dataCbs: Array<(b: Uint8Array) => void> = [];
	private closeCbs: Array<() => void> = [];

	async connect(_path: string): Promise<void> {
		if (this.connectError !== null) throw new Error(this.connectError);
	}

	async write(line: string): Promise<void> {
		this.writes.push(line);
		if (this.hangWrites) return new Promise<void>(() => {}); // stalls past any cap
	}

	onData(cb: (b: Uint8Array) => void): void {
		this.dataCbs.push(cb);
	}

	onClose(cb: () => void): void {
		this.closeCbs.push(cb);
	}

	close(): void {
		if (this.closed) return;
		this.closed = true;
		for (const cb of this.closeCbs.splice(0)) cb();
	}

	pushJson(obj: unknown): void {
		const bytes = enc.encode(JSON.stringify(obj) + "\n");
		for (const cb of [...this.dataCbs]) cb(bytes);
	}

	eof(): void {
		this.close();
	}
}

/** The v1 frame set (PRD): no leg may ever write `editor-recover` or anything else. */
const PROTOCOL_CMDS = ["editor-start", "ping", "applied", "stop", "cancel", "lost"];

function assertProtocolOnly(writes: string[], what: string): void {
	const cmds = writes
		.map((w) => (JSON.parse(w) as { cmd?: string }).cmd)
		.filter((c): c is string => typeof c === "string");
	assert.ok(
		cmds.every((c) => PROTOCOL_CMDS.includes(c)),
		`${what}: no frame outside the v1 set (never editor-recover): ${cmds.join(",")}`,
	);
}

async function waitFor(cond: () => boolean, ms = 2000, what = "condition"): Promise<void> {
	const start = Date.now();
	while (!cond()) {
		if (Date.now() - start > ms) throw new Error(`waitFor timeout: ${what}`);
		await new Promise((r) => setImmediate(r));
	}
}

interface Rig {
	clock: FakeClock;
	transport: FakeTransport;
	notes: Array<[string, string]>;
	editor: MockEditor;
	warnings(): Array<[string, string]>;
	cleanup(): void;
}

/** Hermetic session.ts rig: isolated XDG dir, recorded notify sink, FakeClock +
 * FakeTransport behind setVoiceIoForTest, a MockEditor pinned by OUR guard factory,
 * then a Start. cleanup() restores EVERY module singleton and removes the scratch. */
function rig(opts: { connectError?: string } = {}): Rig {
	const xdg = fs.mkdtempSync(path.join(os.tmpdir(), "vtloss-xdg-"));
	process.env.XDG_RUNTIME_DIR = xdg;
	const notes: Array<[string, string]> = [];
	setNotifySink((msg, level) => notes.push([msg, level]));
	const clock = new FakeClock();
	const transport = new FakeTransport();
	if (opts.connectError !== undefined) transport.connectError = opts.connectError;
	setVoiceIoForTest({ clock, transport: () => transport });
	const editor = new MockEditor([""]);
	setTargetGuardFactory(() => {
		return new TargetGuard({
			mount: { instance: () => editor, checkMounted: () => true, valid: () => true },
			editor: editor as unknown as EditorComponent,
			client: () => currentVoiceClient(),
		});
	});
	return {
		clock,
		transport,
		notes,
		editor,
		warnings: () => notes.filter(([, level]) => level === "warning"),
		cleanup: () => {
			releaseVoiceClient();
			setVoiceIoForTest(null);
			setTargetGuardFactory(null);
			setNotifySink(() => {});
			fs.rmSync(xdg, { recursive: true, force: true });
		},
	};
}

/** Start + the v1 handshake (starting → listening) over the fake transport. */
async function startToListening(r: Rig): Promise<string> {
	const started = runVoiceAction("start");
	assert.equal(started.sent, true);
	await waitFor(() => r.transport.writes.some((w) => w.includes("editor-start")), 2000, "start frame");
	const id = (JSON.parse(r.transport.writes.find((w) => w.includes("editor-start"))!) as { id: string }).id;
	r.transport.pushJson({ event: "starting", id });
	r.transport.pushJson({ event: "listening", id, context_seeded: true });
	await waitFor(() => currentVoiceClient()?.state === "listening", 2000, "listening");
	return id;
}

function assertOneLossWarning(
	r: Rig,
	id: string,
	matchers: RegExp[],
	forbidden = /nothing was typed|No dictated text|are safe|Your last words/i,
): void {
	const warnings = r.warnings();
	assert.equal(warnings.length, 1, `exactly ONE loss warning, got: ${JSON.stringify(r.notes)}`);
	const [msg, level] = warnings[0]!;
	assert.equal(level, "warning");
	for (const re of matchers) assert.match(msg, re, `expected ${re} in: ${msg}`);
	assert.ok(msg.includes(`voicectl recover ${id}`), `hint keyed to the LOST client's id: ${msg}`);
	assert.doesNotMatch(msg, forbidden);
}

test("wiring: acknowledged edit then lease expiry → ONE warning, 'already inserted', session-keyed hint", async () => {
	const r = rig();
	try {
		const id = await startToListening(r);
		r.transport.pushJson({ event: "final", id, seq: 1, text: "first sentence" });
		await waitFor(() => r.editor.calls.insertTextAtCursor === 1, 2000, "splice");
		assert.deepEqual(r.editor.insertedTexts, ["first sentence"]);
		await waitFor(() => r.transport.writes.some((w) => w.includes('"cmd":"applied"')), 2000, "ack");

		await r.clock.advance(6000); // lease: 6 s without a VALID pong (pings draw no pong)
		await waitFor(() => currentVoiceClient()?.state === "revoked", 2000, "lease loss");

		assertOneLossWarning(r, id, [
			/dictation stopped \(lease:timeout\)/,
			/1 passage already inserted into this editor stay there\./,
		]);
		assertProtocolOnly(r.transport.writes, "lease leg");
	} finally {
		r.cleanup();
	}
});

test("wiring: loss before retention (EOF while starting) → 'never reached listening' + the kept-words hint", async () => {
	const r = rig();
	try {
		const started = runVoiceAction("start");
		assert.equal(started.sent, true);
		await waitFor(() => r.transport.writes.some((w) => w.includes("editor-start")), 2000, "start frame");
		const id = (JSON.parse(r.transport.writes.find((w) => w.includes("editor-start"))!) as { id: string }).id;
		r.transport.pushJson({ event: "starting", id }); // NO listening — the arm never commits
		r.transport.eof();
		await waitFor(() => currentVoiceClient()?.state === "revoked", 2000, "eof loss");

		assertOneLossWarning(r, id, [
			/dictation stopped \(eof\)/,
			/Nothing was inserted into this editor by this session\. The session never reached listening\./,
			new RegExp("If the daemon kept any words for this session, `voicectl recover " + id + "` prints them\\."),
		]);
		assertProtocolOnly(r.transport.writes, "starting-eof leg");
	} finally {
		r.cleanup();
	}
});

test("wiring: ambiguous ACK (applied write stalls past the 2 s cap) → ONE write:expired warning, 'may list it again'", async () => {
	const r = rig();
	try {
		const id = await startToListening(r);
		r.transport.hangWrites = true; // ONLY after the handshake (else start:timeout)
		r.transport.pushJson({ event: "final", id, seq: 1, text: "second sentence" });
		await waitFor(() => r.editor.calls.insertTextAtCursor === 1, 2000, "splice (the edit LANDED)");
		await r.clock.advance(2000); // the write cap
		await waitFor(() => currentVoiceClient()?.state === "revoked", 2000, "write loss");

		assertOneLossWarning(r, id, [
			/dictation stopped \(write:expired\)/,
			/1 passage already inserted/,
			/may not have received the confirmation of the last passage/,
			/may list it again/,
		]);
		assertProtocolOnly(r.transport.writes, "write leg");
	} finally {
		r.cleanup();
	}
});

test("wiring: connect failure → the UNCHANGED connection text; no hint, no id", async () => {
	const r = rig({ connectError: "ECONNREFUSED-test" });
	try {
		const started = runVoiceAction("start");
		assert.equal(started.sent, true);
		await waitFor(() => r.warnings().length === 1, 2000, "connect loss");
		const [msg, level] = r.warnings()[0]!;
		assert.equal(level, "warning");
		assert.equal(
			msg,
			"voice-typing: could not reach the voice-typing daemon (ECONNREFUSED-test) — is it running? Nothing was typed.",
		);
		assert.ok(!msg.includes("voicectl"), "no recover hint on a connect failure");
		const id = currentVoiceClient()?.id ?? "";
		assert.ok(id !== "" && !msg.includes(id), "the id is never quoted on a connect failure");
		assertProtocolOnly(r.transport.writes, "connect leg (nothing but the failed start attempt)");
	} finally {
		r.cleanup();
	}
});

test("wiring: ended{timeout, recoverable} keeps the UNCHANGED daemon-authoritative endMessage (distinct path)", async () => {
	const r = rig();
	try {
		const id = await startToListening(r);
		r.transport.pushJson({ event: "ended", id, reason: "timeout", recoverable: true });
		await waitFor(() => currentVoiceClient()?.state === "ended", 2000, "daemon end");

		const ended = r.notes.filter(([m]) => m.startsWith("voice-typing: dictation ended"));
		assert.equal(ended.length, 1, `exactly one end notice: ${JSON.stringify(r.notes)}`);
		assert.equal(
			ended[0]![0],
			`voice-typing: dictation ended (timeout) — recover the text with \`voicectl recover ${id}\`.`,
		);
		assert.equal(ended[0]![1], "warning");
		assert.equal(
			r.notes.filter(([m]) => m.includes("dictation stopped")).length,
			0,
			"no LOSS notice on a daemon-authoritative end — the paths stay distinct",
		);
		assertProtocolOnly(r.transport.writes, "ended leg");
	} finally {
		r.cleanup();
	}
});

// ===========================================================================
// PART A2 — the pure `endMessage` table (P1.M1.T4.S2 / BUG-003): reason-specific,
// daemon-authoritative end notices. Shutdown NEVER advertises recovery (an older
// daemon may still send recoverable:true; the recovery store is wiped at exit) and
// never claims the words were unapplied (they MAY be in the editor). target_lost
// visibly explains that dictation stopped + says start again; the ID hint follows
// ONLY the daemon's authoritative `recoverable` flag — never a local offer count
// (the function takes no ledger, by design). Every other reason: byte-identical
// to the S2 text (the wiring pin above stays green untouched).
// ===========================================================================

test("pure end: shutdown ignores a stale recoverable:true — no recover command, no 'nothing was typed'", () => {
	const a = endMessage({ reason: "shutdown", recoverable: true }, "id-1");
	const b = endMessage({ reason: "shutdown", recoverable: false }, "id-1");
	assert.equal(a, b);
	assert.doesNotMatch(a, /voicectl recover/);
	assert.doesNotMatch(a, /nothing was (typed|inserted)/i);
	assert.match(a, /dictation ended \(shutdown\)/);
});

test("pure end: target_lost explains + start again; hint ONLY on the authoritative flag", () => {
	const t = endMessage({ reason: "target_lost", recoverable: true }, "id-2");
	assert.match(t, /dictation ended \(target_lost\)/);
	assert.match(t, /start dictation again/);
	assert.match(t, /`voicectl recover id-2`/);
	const f = endMessage({ reason: "target_lost", recoverable: false }, "id-2");
	assert.doesNotMatch(f, /recover/);
	assert.match(f, /dictation ended \(target_lost\)/);
	assert.match(f, /start dictation again/);
	assert.ok(t.startsWith(f), "recoverable:false is the same text minus the hint sentence");
});

test("pure end: every other reason is byte-identical to the S2 text", () => {
	for (const reason of [
		"stopped",
		"idle",
		"cancelled",
		"disconnected",
		"timeout",
		"delivery_failed",
		"load_failed",
	] as const) {
		assert.equal(
			endMessage({ reason, recoverable: false }, "id-3"),
			`voice-typing: dictation ended (${reason}).`,
		);
		assert.equal(
			endMessage({ reason, recoverable: true }, "id-3"),
			`voice-typing: dictation ended (${reason}) — recover the text with \`voicectl recover id-3\`.`,
		);
	}
});

// ===========================================================================
// PART B2 — wiring for the reason-specific end notices (mirrors the :413 pin):
// the REAL onEnded path (revoke guard → setSessionState → notifyUser with
// endFeedbackLevel) over the FakeTransport rig. Exactly ONE end notice per end,
// severity "warning", zero loss notices — the end/loss paths stay distinct.
// ===========================================================================

test("wiring: ended{shutdown, recoverable:true} — stale flag ignored: ONE warning, no recover command", async () => {
	const r = rig();
	try {
		const id = await startToListening(r);
		r.transport.pushJson({ event: "ended", id, reason: "shutdown", recoverable: true });
		await waitFor(() => currentVoiceClient()?.state === "ended", 2000, "daemon end");

		const ended = r.notes.filter(([m]) => m.startsWith("voice-typing: dictation ended"));
		assert.equal(ended.length, 1, `exactly one end notice: ${JSON.stringify(r.notes)}`);
		assert.equal(ended[0]![1], "warning");
		assert.doesNotMatch(ended[0]![0], /voicectl recover/);
		assert.doesNotMatch(ended[0]![0], /nothing was (typed|inserted)/i);
		assert.equal(
			r.notes.filter(([m]) => m.includes("dictation stopped")).length,
			0,
			"no LOSS notice on a daemon-authoritative end — the paths stay distinct",
		);
		assertProtocolOnly(r.transport.writes, "shutdown end leg");
	} finally {
		r.cleanup();
	}
});

test("wiring: ended{target_lost, recoverable:true} — explains + the ID-keyed hint (zero local offers)", async () => {
	const r = rig();
	try {
		const id = await startToListening(r); // no final pushed: no local offer facts at all
		r.transport.pushJson({ event: "ended", id, reason: "target_lost", recoverable: true });
		await waitFor(() => currentVoiceClient()?.state === "ended", 2000, "daemon end");

		const ended = r.notes.filter(([m]) => m.startsWith("voice-typing: dictation ended"));
		assert.equal(ended.length, 1, `exactly one end notice: ${JSON.stringify(r.notes)}`);
		assert.equal(ended[0]![1], "warning");
		assert.match(ended[0]![0], new RegExp("`voicectl recover " + id + "`"));
		assert.match(ended[0]![0], /start dictation again/);
		assert.match(ended[0]![0], /dictation ended \(target_lost\)/);
		assertProtocolOnly(r.transport.writes, "target_lost end leg");
	} finally {
		r.cleanup();
	}
});

test("wiring: ended{target_lost, recoverable:false} — same explanation, NO recover hint", async () => {
	const r = rig();
	try {
		const id = await startToListening(r);
		r.transport.pushJson({ event: "ended", id, reason: "target_lost", recoverable: false });
		await waitFor(() => currentVoiceClient()?.state === "ended", 2000, "daemon end");

		const ended = r.notes.filter(([m]) => m.startsWith("voice-typing: dictation ended"));
		assert.equal(ended.length, 1, `exactly one end notice: ${JSON.stringify(r.notes)}`);
		assert.equal(ended[0]![1], "warning");
		assert.doesNotMatch(ended[0]![0], /voicectl recover/);
		assert.match(ended[0]![0], /start dictation again/);
		assertProtocolOnly(r.transport.writes, "target_lost end leg");
	} finally {
		r.cleanup();
	}
});

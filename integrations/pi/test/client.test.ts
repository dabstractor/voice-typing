// integrations/pi/test/client.test.ts — NativeSessionClient's fail-closed laws (P1.M2.T1.S2).
//
// Hermetic by construction (R.7): a FakeServerTransport (scriptable replies, recorded
// writes, pushable events, EOF, hangable writes) + a FakeClock (manual time, no sleeps).
// NO socket, NO daemon, NO desktop, NO real timers.
// Run: cd integrations/pi && timeout 180 npm test -- test/client.test.ts
import * as assert from "node:assert/strict";
import test from "node:test";

import {
	type Clock,
	type ClientCallbacks,
	type ClientState,
	NativeSessionClient,
} from "../native-client.ts";
import type { SocketLike } from "../native-client.ts";

const enc = new TextEncoder();

/** Scriptable peer: records writes; pushes raw bytes / JSON events at will; can EOF; can
 * hang writes past the client's write cap (write-ambiguity law). */
class FakeServerTransport implements SocketLike {
	writes: string[] = [];
	connectCalls: string[] = [];
	closed = false;
	closeCalls = 0;
	hangWrites = false;
	private dataCbs: Array<(b: Uint8Array) => void> = [];
	private closeCbs: Array<() => void> = [];

	async connect(path: string): Promise<void> {
		this.connectCalls.push(path);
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
		this.closeCalls += 1;
		if (this.closed) return;
		this.closed = true;
		for (const cb of this.closeCbs.splice(0)) cb();
	}

	// --- test drivers ---
	pushBytes(bytes: Uint8Array): void {
		for (const cb of [...this.dataCbs]) cb(bytes);
	}

	pushJson(obj: unknown): void {
		this.pushBytes(enc.encode(JSON.stringify(obj) + "\n"));
	}

	pushLine(raw: string): void {
		this.pushBytes(enc.encode(raw + "\n"));
	}

	eof(): void {
		this.close();
	}
}

/** Manual clock: advance(ms) fires due timers in order (re-armed timers chain correctly);
 * NEVER real sleeps. */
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

	pendingCount(): number {
		return this.jobs.size;
	}

	/** Fire due timers in order, YIELDING to the microtask queue after each — with the real
	 * clock, a fired timer's async continuations (e.g. a ping write settling its own write-cap
	 * timer) run before the NEXT timer fires; the fake must interleave identically or timer
	 * chains self-collide. */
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
			await new Promise<void>((r) => setTimeout(r, 0)); // settle the fired timer's microtasks
		}
		this.t = target;
	}
}

/** Recorded callbacks: every terminal/offer/listening/reject/warn, in order. */
class Recorder implements ClientCallbacks {
	listening: Array<{ contextSeeded: boolean; contextReason?: string }> = [];
	offers: Array<{ seq: number; text: string }> = [];
	finishing = 0;
	ended: Array<{ reason: string; recoverable: boolean }> = [];
	losses: string[] = [];
	rejected: string[] = [];
	warns: string[] = [];

	onListening(i: { contextSeeded: boolean; contextReason?: string }): void {
		this.listening.push(i);
	}

	onOffer(o: { seq: number; text: string }): void {
		this.offers.push(o);
	}

	onFinishing(): void {
		this.finishing += 1;
	}

	onEnded(e: { reason: string; recoverable: boolean }): void {
		this.ended.push(e);
	}

	onLoss(reason: string): void {
		this.losses.push(reason);
	}

	onRejected(code: string): void {
		this.rejected.push(code);
	}

	onWarn(msg: string): void {
		this.warns.push(msg);
	}
}

const SOCKET = "/run/user/test/voice-typing/control.sock";

interface Rig {
	client: NativeSessionClient;
	server: FakeServerTransport;
	clock: FakeClock;
	rec: Recorder;
}

function makeClient(): Rig {
	const server = new FakeServerTransport();
	const clock = new FakeClock();
	const rec = new Recorder();
	const client = new NativeSessionClient({ transport: server, clock, path: SOCKET, callbacks: rec });
	return { client, server, clock, rec };
}

/** Microtask drain: settles the client's async write/start continuations without real time. */
const tick = async () => {
	for (let i = 0; i < 10; i += 1) await new Promise<void>((r) => setTimeout(r, 0));
};

async function startListening(rig: Rig, context = "hello world"): Promise<void> {
	const p = rig.client.start({ context });
	await tick();
	rig.server.pushJson({ event: "starting", id: rig.client.id });
	rig.server.pushJson({ event: "listening", id: rig.client.id, context_seeded: true });
	await p;
}

// --- the happy path ---

test("happy path: start→starting→listening→final→ack→final→stop→finishing→ended", async () => {
	const rig = makeClient();
	await startListening(rig);
	assert.deepEqual(rig.server.connectCalls, [SOCKET]);
	assert.match(rig.server.writes[0]!, /"cmd":"editor-start"/);
	assert.match(rig.server.writes[0]!, new RegExp(`"${rig.client.id}"`));
	assert.equal(rig.client.state, "listening");
	assert.deepEqual(rig.rec.listening, [{ contextSeeded: true }]);

	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 1, text: "one" });
	assert.deepEqual(rig.rec.offers, [{ seq: 1, text: "one" }]);
	assert.equal(rig.client.ack(1), true, "the verified-edit hook ACKs the outstanding seq");
	await tick();
	assert.ok(
		rig.server.writes.some((w) => w.includes('"applied"') && w.includes('"seq":1')),
		"ack writes ONE applied frame",
	);

	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 2, text: "two" });
	assert.equal(rig.rec.offers.length, 2, "second offer surfaces after the first ACK");

	// seq 2 is still OUTSTANDING when stop() lands: the offer + its ACK slot must SURVIVE.
	rig.client.stop();
	await tick();
	assert.ok(rig.server.writes.some((w) => w.includes('"cmd":"stop"')));
	assert.equal(rig.client.state, "finishing");
	rig.server.pushJson({ event: "finishing", id: rig.client.id });
	assert.equal(rig.rec.finishing, 1, "onFinishing exactly once");
	assert.equal(rig.client.ack(2), true, "Stop keeps the outstanding offer: ack(2) still works");
	await tick();
	assert.equal(
		rig.server.writes.filter((w) => w.includes('"applied"') && w.includes('"seq":2')).length,
		1,
		"ONE applied frame for the outstanding offer",
	);
	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 3, text: "drain" });
	assert.equal(rig.rec.offers.length, 3, "the drain final SURFACES (Stop keeps delivery alive)");
	assert.equal(rig.client.ack(3), true, "the drain offer ACKs");
	await tick();
	assert.equal(
		rig.server.writes.filter((w) => w.includes('"applied"') && w.includes('"seq":3')).length,
		1,
		"ONE applied frame for the drain offer",
	);
	rig.server.pushJson({ event: "ended", id: rig.client.id, reason: "stopped", recoverable: false });
	assert.deepEqual(rig.rec.ended, [{ reason: "stopped", recoverable: false }]);
	assert.equal(rig.client.state, "ended");
	assert.deepEqual(rig.rec.losses, [], "a clean end is NOT a loss");
	await rig.server.eof();
	await tick();
	assert.equal(rig.rec.losses.length, 0, "EOF after ended is not a second terminal");
	assert.equal(rig.rec.finishing, 1, "terminal callbacks exactly once");
});

// --- timers, proven via the fake clock ---

test("ping every 2 s while reserved (and never after loss)", async () => {
	const rig = makeClient();
	await startListening(rig);
	const pings = () => rig.server.writes.filter((w) => w.includes('"cmd":"ping"')).length;
	await rig.clock.advance(2000);
	await tick();
	assert.equal(pings(), 1, "one ping at T+2s");
	await rig.clock.advance(2000);
	await tick();
	assert.equal(pings(), 2, "another at T+4s (re-armed)");
	rig.server.pushJson({ event: "pong", id: rig.client.id }); // valid pong resets the lease
	await rig.clock.advance(2000);
	await tick();
	assert.equal(pings(), 3, "ping at T+6s");
	rig.client.stop(); // finishing still pings (reserved through the drain)
	await rig.clock.advance(2000);
	await tick();
	assert.equal(pings(), 4, "ping during the drain");
	const before = pings();
	rig.server.pushJson({ event: "ended", id: rig.client.id, reason: "stopped", recoverable: true });
	await rig.clock.advance(6000);
	await tick();
	assert.equal(pings(), before, "NO ping after the terminal (never after local invalidation)");
});

test("lease: 6 s without a valid pong → loss; a pong renews it", async () => {
	// no pongs at all: loss fires at exactly T+6s — NOT at 5.9s
	const a = makeClient();
	await startListening(a);
	await a.clock.advance(5900);
	await tick();
	assert.deepEqual(a.rec.losses, [], "no loss at T+5.9s");
	await a.clock.advance(100);
	await tick();
	assert.deepEqual(a.rec.losses, ["lease:timeout"], "loss at exactly T+6s");
	assert.equal(a.client.state, "revoked");

	// a valid pong at T+4s renews: no loss at T+6s; loss at T+4+6=10s
	const b = makeClient();
	await startListening(b);
	await b.clock.advance(4000);
	b.server.pushJson({ event: "pong", id: b.client.id });
	await b.clock.advance(2100); // T+6.1s > 6s since start, but only 2.1s since the pong
	await tick();
	assert.deepEqual(b.rec.losses, [], "the lease renews from the LAST VALID pong");
	await b.clock.advance(3900); // T+10s = 6s since the pong
	await tick();
	assert.deepEqual(b.rec.losses, ["lease:timeout"]);
});

test("start cap: 30 s without listening → loss (cleared by listening)", async () => {
	const a = makeClient();
	const p = a.client.start({ context: "x" });
	await tick();
	for (let i = 0; i < 14; i += 1) {
		// pongs keep the lease alive through the load phase (the daemon pongs while arming)
		await a.clock.advance(2000);
		a.server.pushJson({ event: "pong", id: a.client.id });
		await tick();
	}
	await a.clock.advance(1900); // t=29.9s
	await tick();
	assert.deepEqual(a.rec.losses, [], "no loss at T+29.9s");
	await a.clock.advance(100); // t=30s
	await tick();
	assert.deepEqual(a.rec.losses, ["start:timeout"], "loss at exactly T+30s");

	const b = makeClient();
	await startListening(b);
	for (let i = 0; i < 20; i += 1) {
		await b.clock.advance(2000); // past the 30 s start cap in total...
		b.server.pushJson({ event: "pong", id: b.client.id }); // ...but leased alive by pongs
		await tick();
	}
	assert.deepEqual(
		b.rec.losses,
		[],
		"listening cleared the start cap; pongs keep the lease alive past 30s",
	);
});

test("ACK deadline: 5 s without ack(seq) → loss (from the offer WRITE)", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 1, text: "edit me" });
	await rig.clock.advance(4900);
	await tick();
	assert.deepEqual(rig.rec.losses, [], "no loss at offer+4.9s");
	await rig.clock.advance(100);
	await tick();
	assert.deepEqual(rig.rec.losses, ["ack:timeout"], "loss at exactly offer+5s");
	assert.equal(rig.client.state, "revoked");
});

test("write-cap expiry: a stalled transport → write:expired loss", async () => {
	const rig = makeClient();
	rig.server.hangWrites = true;
	const p = rig.client.start({ context: "x" });
	await tick();
	assert.deepEqual(rig.rec.losses, [], "no loss while the write is within its 2 s cap");
	await rig.clock.advance(2000);
	await tick();
	await p;
	assert.deepEqual(rig.rec.losses, ["write:expired"], "write ambiguity at exactly T+2s");
	assert.equal(rig.client.state, "revoked");
});

// --- fail-closed frame laws ---

test("malformed JSON → loss", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.server.pushLine("{not json");
	assert.deepEqual(rig.rec.losses, ["malformed_json"]);
	assert.equal(rig.client.state, "revoked");
	assert.equal(rig.server.closeCalls >= 1, true, "revoked locally — transport closed");
});

test("unknown event (closed schema) → protocol loss", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.server.pushJson({ event: "weather", id: rig.client.id, forecast: "sunny" });
	assert.equal(rig.rec.losses.length, 1);
	assert.match(rig.rec.losses[0]!, /^protocol:invalid_request/);
});

test("unexpected ok-reply on the owner channel → loss", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.server.pushJson({ ok: true, context_seeded: true });
	assert.deepEqual(rig.rec.losses, ["unexpected:ok-reply"]);
});

test("event id mismatch (foreign session) → loss", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.server.pushJson({ event: "final", id: "00000000-0000-4000-8000-000000000000", seq: 1, text: "x" });
	assert.deepEqual(rig.rec.losses, ["event:id-mismatch"]);
});

test("invalid UTF-8 frame → loss (strict decode is the client's job)", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.server.pushBytes(new Uint8Array([0xff, 0xfe, 0x7b, 0x0a])); // the vector's raw bytes
	assert.deepEqual(rig.rec.losses, ["invalid_utf8"]);
});

test("EOF mid-start → loss", async () => {
	const rig = makeClient();
	const p = rig.client.start({ context: "" });
	await tick();
	rig.server.eof();
	await tick();
	await p;
	assert.deepEqual(rig.rec.losses, ["eof"]);
	assert.equal(rig.client.state, "revoked");
});

test("frame-too-large → loss (the client never resync-and-hopes)", async () => {
	const rig = makeClient();
	await startListening(rig);
	const runaway = "x".repeat(40000);
	rig.server.pushLine(JSON.stringify({ event: "final", id: rig.client.id, seq: 1, text: runaway }));
	assert.deepEqual(rig.rec.losses, ["frame:frame-too-large"]);
});

// --- the offer/ACK exactly-once laws ---

test("wrong seq → loss; duplicate final (while outstanding) → loss; ack(wrong seq)=false, no write", async () => {
	const rig = makeClient();
	await startListening(rig);

	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 2, text: "skip" });
	assert.deepEqual(rig.rec.losses, ["final:seq"], "seq 2 when 1 is expected — no gaps, ever");
	assert.equal(rig.rec.offers.length, 0);

	const b = makeClient();
	await startListening(b);
	b.server.pushJson({ event: "final", id: b.client.id, seq: 1, text: "first" });
	const writesBefore = b.server.writes.length;
	assert.equal(b.client.ack(9), false, "ack(wrong seq) rejected");
	assert.equal(b.client.ack(2), false, "ack(future seq) rejected");
	assert.equal(b.server.writes.length, writesBefore, "a rejected ack NEVER writes");
	assert.equal(b.client.ack(1), true);
	b.server.pushJson({ event: "final", id: b.client.id, seq: 2, text: "second" });
	assert.equal(b.rec.offers.length, 2);
	const beforeOverlap = b.server.writes.length;
	b.server.pushJson({ event: "final", id: b.client.id, seq: 3, text: "overlap" });
	assert.deepEqual(b.rec.losses, ["final:overlap"], "ONE outstanding offer — ever");
	assert.equal(b.server.writes.length, beforeOverlap, "the overlapping final is not ACKed/answered");
});

test("final while starting (outside Listening) → loss", async () => {
	const rig = makeClient();
	const p = rig.client.start({ context: "" });
	await tick();
	rig.server.pushJson({ event: "starting", id: rig.client.id });
	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 1, text: "too early" });
	await p;
	assert.deepEqual(rig.rec.losses, ["final:starting"]);
	assert.equal(rig.rec.offers.length, 0);
});

test("old-daemon unknown-command reply → onRejected('unsupported') (setup error, no retry)", async () => {
	const rig = makeClient();
	const p = rig.client.start({ context: "" });
	await tick();
	rig.server.pushJson({ ok: false, error: "unknown command: editor-start" });
	await p;
	assert.deepEqual(rig.rec.rejected, ["unsupported"]);
	assert.deepEqual(rig.rec.losses, [], "a setup reject is not a delivery loss");
	assert.equal(rig.client.state, "failed");
	const pings = rig.server.writes.filter((w) => w.includes("ping"));
	assert.equal(pings.length, 0, "no ping/lease traffic after a failed setup");
	await rig.clock.advance(60000);
	await tick();
	assert.equal(rig.rec.losses.length, 0, "terminal — no timers armed, no late loss");
});

test("busy reject → onRejected('busy') as-is (no queueing, no retry)", async () => {
	const rig = makeClient();
	const p = rig.client.start({ context: "" });
	await tick();
	rig.server.pushJson({ ok: false, error: "busy" });
	await p;
	assert.deepEqual(rig.rec.rejected, ["busy"]);
	assert.equal(rig.client.state, "failed");
});

test("duplicate_id reject → onRejected('duplicate_id') as-is", async () => {
	const rig = makeClient();
	const p = rig.client.start({ context: "" });
	await tick();
	rig.server.pushJson({ ok: false, error: "duplicate_id" });
	await p;
	assert.deepEqual(rig.rec.rejected, ["duplicate_id"]);
});

// --- stop / cancel / lost: local invalidation precedes the wire ---

test("stop during startup: racing listening does NOT re-engage, drain offer still flows", async () => {
	const rig = makeClient();
	const p = rig.client.start({ context: "" });
	await tick();
	rig.server.pushJson({ event: "starting", id: rig.client.id });
	rig.client.stop();
	await tick();
	assert.ok(rig.server.writes.some((w) => w.includes('"cmd":"stop"')), "stop written");
	assert.equal(rig.client.state, "finishing");
	rig.server.pushJson({ event: "listening", id: rig.client.id, context_seeded: false, context_reason: "empty" });
	assert.deepEqual(rig.rec.losses, [], "the racing listening is not a breach");
	assert.deepEqual(rig.rec.listening, [], "a racing listening NEVER re-engages a finishing client");
	assert.equal(rig.client.state, "finishing", "state stays finishing");
	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 1, text: "late" });
	assert.deepEqual(rig.rec.offers, [{ seq: 1, text: "late" }], "a valid drain final SURFACES after stop");
	assert.equal(rig.client.ack(1), true, "the drain offer ACKs");
	await tick();
	rig.server.pushJson({ event: "ended", id: rig.client.id, reason: "stopped", recoverable: false });
	await p;
	assert.deepEqual(rig.rec.ended, [{ reason: "stopped", recoverable: false }]);
});

test("cancel clears the outstanding offer SYNCHRONOUSLY (before the wire) + late final drops", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 1, text: "pending" });
	assert.equal(rig.client.ack(1), true, "outstanding before cancel");
	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 2, text: "second" });
	rig.client.cancel(); // must clear seq 2's outstanding offer BEFORE writing anything
	assert.equal(rig.client.ack(2), false, "the pending offer is dead the instant cancel() runs");
	await tick();
	const cancelWrite = rig.server.writes.findIndex((w) => w.includes('"cmd":"cancel"'));
	assert.ok(cancelWrite >= 0, "cancel written");
	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 3, text: "late" });
	assert.equal(rig.rec.offers.length, 2, "the late final produced NO onOffer (2 offers pre-cancel)");
	assert.deepEqual(rig.rec.losses, [], "dropping a post-cancel final is not a loss");
});

test("racing stop + EOF → exactly ONE terminal callback", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.client.stop();
	rig.server.eof(); // races the stop
	await tick();
	assert.equal(rig.rec.losses.length + rig.rec.ended.length, 1, "exactly one terminal, ever");
	assert.equal(rig.rec.finishing <= 1, true);
	// every later command is a no-op:
	rig.client.stop();
	rig.client.cancel();
	rig.client.lost();
	rig.client.ack(1);
	await tick();
	assert.equal(rig.rec.losses.length + rig.rec.ended.length, 1, "still exactly one");
});

test("stop keeps an ALREADY-outstanding offer's ACK slot (no ack:timeout, no loss)", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 1, text: "in flight" });
	assert.deepEqual(rig.rec.offers, [{ seq: 1, text: "in flight" }]);
	rig.client.stop();
	await tick();
	assert.equal(rig.client.state, "finishing");
	assert.equal(rig.client.ack(1), true, "the ACK slot survives the Stop");
	await tick();
	assert.equal(rig.server.writes.filter((w) => w.includes('"applied"')).length, 1, "ONE applied frame");
	rig.server.pushJson({ event: "ended", id: rig.client.id, reason: "stopped", recoverable: false });
	assert.deepEqual(rig.rec.ended, [{ reason: "stopped", recoverable: false }]);
	assert.deepEqual(rig.rec.losses, [], "no ack:timeout, no loss — Stop is graceful");
});

test("server-initiated finishing: drain offer surfaces and ACKs", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.server.pushJson({ event: "finishing", id: rig.client.id }); // the DAEMON initiates (idle stop)
	assert.equal(rig.rec.finishing, 1);
	assert.equal(rig.client.state, "finishing");
	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 1, text: "drained" });
	assert.deepEqual(rig.rec.offers, [{ seq: 1, text: "drained" }], "offer without any local stop() call");
	assert.equal(rig.client.ack(1), true);
	await tick();
	assert.equal(rig.server.writes.filter((w) => w.includes('"applied"')).length, 1);
	rig.server.pushJson({ event: "ended", id: rig.client.id, reason: "stopped", recoverable: false });
	assert.deepEqual(rig.rec.losses, []);
});

test("cancel after stop (finishing): invalidates before the wire, escalates ONCE, never reopens", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 1, text: "pending" });
	rig.client.stop(); // graceful: offer + slot kept
	assert.equal(rig.client.ack(1), true, "graceful stop keeps the slot");
	await tick();
	rig.client.cancel(); // invalidation BEFORE the wire — even while finishing
	assert.equal(rig.client.state, "finishing");
	assert.ok(rig.server.writes.some((w) => w.includes('"cmd":"cancel"')), "cancel written");
	rig.client.cancel(); // repeat: no second frame
	rig.client.lost(); // lost-after-cancel: no second frame either
	await tick();
	assert.equal(
		rig.server.writes.filter((w) => w.includes('"cmd":"cancel"') || w.includes('"cmd":"lost"')).length,
		1,
		"EXACTLY ONE terminal escalation frame",
	);
	rig.server.pushJson({ event: "final", id: rig.client.id, seq: 2, text: "late" });
	assert.equal(rig.rec.offers.length, 1, "late finals never fire onOffer after cancel");
	assert.deepEqual(rig.rec.losses, [], "dropping a post-cancel final is not a loss");
	rig.server.pushJson({ event: "ended", id: rig.client.id, reason: "cancelled", recoverable: false });
	assert.deepEqual(rig.rec.ended, [{ reason: "cancelled", recoverable: false }]);
});

test("lost after stop: same one-shot invalidation", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.client.stop();
	rig.client.lost();
	await tick();
	assert.equal(rig.server.writes.filter((w) => w.includes('"cmd":"lost"')).length, 1, "lost written once");
	rig.client.lost();
	rig.client.cancel();
	await tick();
	assert.equal(
		rig.server.writes.filter((w) => w.includes('"cmd":"lost"') || w.includes('"cmd":"cancel"')).length,
		1,
		"still exactly one terminal frame",
	);
	assert.equal(rig.client.ack(9), false);
	rig.server.pushJson({ event: "ended", id: rig.client.id, reason: "target_lost", recoverable: false });
	assert.deepEqual(rig.rec.ended, [{ reason: "target_lost", recoverable: false }]);
	assert.deepEqual(rig.rec.losses, []);
});

test("stop while starting: starting accepted once; racing listening does not re-engage", async () => {
	const rig = makeClient();
	const p = rig.client.start({ context: "" });
	await tick();
	rig.server.pushJson({ event: "starting", id: rig.client.id }); // the handshake confirmation
	rig.client.stop();
	await tick();
	assert.equal(rig.client.state, "finishing");
	// a racing `listening` clears the start cap but must NOT re-engage...
	rig.server.pushJson({ event: "listening", id: rig.client.id, context_seeded: true });
	assert.deepEqual(rig.rec.listening, [], "onListening never fires after stop");
	assert.equal(rig.client.state, "finishing");
	// ...and a DUPLICATE `starting` handshake is a protocol breach (accepted at most once)
	rig.server.pushJson({ event: "starting", id: rig.client.id });
	assert.deepEqual(rig.rec.losses, ["event:starting-in-finishing"], "starting accepted at most once");
	await p;
});

test("pre-start stop intent: editor-start is ALWAYS the first physical frame", async () => {
	const rig = makeClient();
	const p = rig.client.start({ context: "" });
	rig.client.stop(); // races the async connect/write — must PARK, never precede editor-start
	await tick();
	await p;
	const startIdx = rig.server.writes.findIndex((w) => w.includes('"cmd":"editor-start"'));
	const stopIdx = rig.server.writes.findIndex((w) => w.includes('"cmd":"stop"'));
	assert.equal(startIdx, 0, "editor-start is writes[0]");
	assert.ok(stopIdx > startIdx, "the parked stop follows the start frame IN ORDER");
	assert.equal(rig.client.state, "finishing");

	// the same law for cancel: parked pre-start, applied after editor-start
	const b = makeClient();
	const pb = b.client.start({ context: "" });
	b.client.cancel();
	await tick();
	await pb;
	assert.equal(b.server.writes.length, 2, "no frame other than start+cancel");
	assert.ok(b.server.writes[0]!.includes('"cmd":"editor-start"'));
	assert.ok(b.server.writes[1]!.includes('"cmd":"cancel"'), "cancel applied in order after editor-start");
	b.server.pushJson({ event: "final", id: b.client.id, seq: 1, text: "late" });
	assert.equal(b.rec.offers.length, 0, "the parked cancel disabled delivery");
});

test("idle/ended/repeat guards: stop-family writes nothing", async () => {
	const idle = makeClient();
	idle.client.stop();
	idle.client.cancel();
	idle.client.lost();
	await tick();
	assert.deepEqual(idle.server.writes, [], "idle: no stop-family frame at all");
	assert.equal(idle.client.state, "idle");

	const done = makeClient();
	await startListening(done);
	done.server.pushJson({ event: "ended", id: done.client.id, reason: "stopped", recoverable: false });
	done.client.stop();
	done.client.cancel();
	done.client.lost();
	await tick();
	assert.equal(
		done.server.writes.filter((w) => w.includes('"cmd":"stop"') || w.includes('"cmd":"cancel"') || w.includes('"cmd":"lost"'))
			.length,
		0,
		"terminal: no frames",
	);

	const once = makeClient();
	await startListening(once);
	once.client.stop();
	await tick();
	once.client.stop();
	once.client.stop();
	await tick();
	assert.equal(once.server.writes.filter((w) => w.includes('"cmd":"stop"')).length, 1, "stop while finishing is a no-op");
});

test("close() is an idempotent local release with NO callbacks", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.client.close();
	assert.equal(rig.client.state, "ended");
	assert.deepEqual(rig.rec.losses, []);
	assert.deepEqual(rig.rec.ended, []);
	rig.client.close();
	rig.server.eof();
	await tick();
	assert.deepEqual(rig.rec.losses, [], "close() after everything stays silent");
	await rig.clock.advance(60000);
	await tick();
	assert.deepEqual(rig.rec.losses, [], "no timers survive close()");
	assert.equal(rig.clock.pendingCount() <= 1, true, "at most the (resolved) write-cap handle remains");
});

test("double start is ignored with a warning (one session per client lifetime)", async () => {
	const rig = makeClient();
	await startListening(rig);
	rig.client.start({ context: "again" });
	await tick();
	assert.equal(rig.server.connectCalls.length, 1, "no second connect");
	assert.equal(rig.rec.warns.length, 1, "the ignored start warns");
	assert.deepEqual(rig.rec.losses, []);
	// state typing sanity:
	const s: ClientState = rig.client.state;
	assert.equal(s, "listening");
});

// integrations/pi/test/command-stage.test.ts — unit tests for the pure
// typed-command staging recognizer (P1.M3.T3.S3; BUG-005). No Pi imports, no
// editor: the recognizer is fed directly and the timer seam is a fake (the
// module itself owns NO real timers — the static tripwire forbids it).
import * as assert from "node:assert/strict";
import test from "node:test";
import { matchesKey } from "@earendil-works/pi-tui";
import {
	createCommandStage,
	STAGE_IDLE_TIMEOUT_MS,
	type CommandToken,
	type CommandTokenInput,
	type FeedResult,
	type TargetState,
} from "../src/ui/command_stage.ts";

const BUILTINS: CommandToken[] = [
	{ action: "stop", name: "voice-stop" },
	{ action: "cancel", name: "voice-cancel" },
];

class FakeTimeouts {
	private next = 1;
	private readonly live = new Map<number, { cb: () => void }>();
	setTimer(cb: () => void, _ms: number): unknown {
		const id = this.next++;
		this.live.set(id, { cb });
		return id;
	}
	clearTimer(handle: unknown): void {
		this.live.delete(handle as number);
	}
	get activeCount(): number {
		return this.live.size;
	}
	fire(): void {
		for (const { cb } of [...this.live.values()]) cb();
	}
}

/** A fake that IGNORES clearTimer: models a callback already dequeued by the
 * host before the synchronous resolution ran — the generation/emptiness guards
 * must make such stale fires no-ops. */
class LeakyTimeouts extends FakeTimeouts {
	override clearTimer(_handle: unknown): void {}
}

interface Harness {
	stage: ReturnType<typeof createCommandStage>;
	timers: FakeTimeouts;
	timeouts: string[][];
	changes: number;
	state: TargetState;
	setState(s: TargetState): void;
}

function makeHarness(
	opts: {
		tokens?: CommandTokenInput[];
		max?: number;
		timers?: FakeTimeouts;
	} = {},
): Harness {
	const timers = opts.timers ?? new FakeTimeouts();
	const timeouts: string[][] = [];
	let changes = 0;
	let state: TargetState = "live";
	const stage = createCommandStage({
		tokens: () => opts.tokens ?? BUILTINS,
		state: () => state,
		timers: () => timers,
		idleTimeoutMs: STAGE_IDLE_TIMEOUT_MS,
		maxBufferLength: opts.max,
		isEnter: (d) => matchesKey(d, "enter") && d !== "\n",
		onTimeout: (held) => timeouts.push(held),
		onChange: () => {
			changes += 1;
		},
	});
	return {
		stage,
		timers,
		timeouts,
		get changes() {
			return changes;
		},
		get state() {
			return state;
		},
		setState(s: TargetState) {
			state = s;
		},
	};
}

function feed(h: Harness, data: string, promptEmpty = true): FeedResult {
	return h.stage.feed(data, { promptEmpty });
}

function replayOf(h: Harness, data: string): string[] {
	const r = feed(h, data);
	assert.equal(r.kind, "replay");
	return (r as { held: string[] }).held;
}

test("STAGE_IDLE_TIMEOUT_MS is the bounded human-typing value (2 s)", () => {
	assert.equal(STAGE_IDLE_TIMEOUT_MS, 2000);
});

test("arm + hold chain + Enter confirms stop; the timer never confirms", () => {
	const h = makeHarness();
	assert.equal(h.stage.active(), false);
	assert.equal(h.stage.display(), undefined);
	assert.deepEqual(feed(h, "/"), { kind: "held" });
	assert.ok(h.stage.active());
	assert.equal(h.stage.display(), "/▏");
	assert.deepEqual(feed(h, "voice-st"), { kind: "held" });
	assert.equal(h.stage.display(), "/voice-st▏");
	assert.deepEqual(feed(h, "op"), { kind: "held" });
	assert.equal(h.stage.display(), "/voice-stop▏");
	assert.deepEqual(feed(h, "\r"), { kind: "confirmed", action: "stop" });
	assert.equal(h.stage.active(), false);
	assert.equal(h.stage.display(), undefined);
	assert.deepEqual(h.timeouts, [], "confirm is never routed through onTimeout");
	assert.equal(h.timers.activeCount, 0, "timer cleared after confirm");
});

test("Kitty/legacy Enter forms confirm; bare \\n NEVER confirms (replay)", () => {
	for (const enter of ["\r", "\x1bOM", "\x1b[13u"]) {
		const h = makeHarness();
		assert.deepEqual(feed(h, "/voice-cancel"), { kind: "held" });
		assert.deepEqual(feed(h, enter), { kind: "confirmed", action: "cancel" });
	}
	const h = makeHarness();
	feed(h, "/voice-stop");
	assert.deepEqual(replayOf(h, "\n"), ["/voice-stop", "\n"]);
	assert.equal(h.stage.active(), false, "bare LF resolved the stage as a replay");
});

test("built-in tokens are eligible until setTokens; start entries are ignored", () => {
	const h = makeHarness();
	assert.deepEqual(feed(h, "/voice-stop"), { kind: "held" });
	h.stage.reset();
	h.stage.setTokens([{ action: "stop", name: "vs" }]);
	assert.deepEqual(feed(h, "/voice-stop"), { kind: "pass" }, "old token gone");
	assert.deepEqual(feed(h, "/vs"), { kind: "held" });
	h.stage.reset();
	h.stage.setTokens([
		{ action: "start", name: "voice-start" },
		{ action: "cancel", name: "vs" },
	]);
	assert.deepEqual(feed(h, "/voice-start"), { kind: "pass" }, "start is never staged");
	assert.deepEqual(feed(h, "/vs"), { kind: "held" });
});

test("arming requires live + genuinely empty prompt + a token prefix", () => {
	const h = makeHarness();
	h.setState("inactive");
	assert.deepEqual(feed(h, "/"), { kind: "pass" }, "not live");
	h.setState("live");
	assert.deepEqual(feed(h, "/", false), { kind: "pass" }, "nonempty prompt");
	assert.deepEqual(feed(h, "x"), { kind: "pass" }, "not a slash");
	assert.deepEqual(feed(h, "/h"), { kind: "pass" }, "not a token prefix");
	assert.deepEqual(feed(h, "\r"), { kind: "pass" }, "enter alone is never staged");
	assert.deepEqual(feed(h, "/"), { kind: "held" });
});

test("strict prefix + Enter replays the held chunks in order (trigger last)", () => {
	const h = makeHarness();
	for (const ch of "/voice-s") assert.deepEqual(feed(h, ch), { kind: "held" });
	assert.deepEqual(replayOf(h, "\r"), ["/", "v", "o", "i", "c", "e", "-", "s", "\r"]);
	assert.equal(h.stage.active(), false);
});

test("multi-char chunks stage whole (press('/voi'))", () => {
	const h = makeHarness();
	assert.deepEqual(feed(h, "/voi"), { kind: "held" });
	assert.equal(h.stage.display(), "/voi▏");
	assert.deepEqual(feed(h, "ce-stop"), { kind: "held" });
	assert.deepEqual(feed(h, "\r"), { kind: "confirmed", action: "stop" });
});

test("non-printable chunks are whole-chunk deviations (replay, never split)", () => {
	for (const chunk of ["\x1b[D", "\x7f", "\t", "\x1b[200~x\x1b[201~", "a\r", "\n"]) {
		const h = makeHarness();
		assert.deepEqual(feed(h, "/voice"), { kind: "held" });
		assert.deepEqual(replayOf(h, chunk), ["/voice", chunk], JSON.stringify(chunk));
	}
});

test("length cap: a buffer that can never complete is replayed", () => {
	const long = "a".repeat(32);
	const h = makeHarness({ tokens: [{ action: "stop", name: long }], max: 33 });
	assert.deepEqual(feed(h, "/"), { kind: "held" });
	assert.deepEqual(feed(h, long), { kind: "held" }, "33 chars is the cap");
	assert.deepEqual(replayOf(h, "b"), ["/", long, "b"], "34 can never complete");
});

test("idle timer fires → replay via onTimeout (never a confirm)", () => {
	const h = makeHarness();
	feed(h, "/");
	feed(h, "voice-st");
	assert.equal(h.timers.activeCount, 1, "one live timer; each hold restarts it");
	h.timers.fire();
	assert.deepEqual(h.timeouts, [["/", "voice-st"]]);
	assert.equal(h.stage.active(), false);
	assert.equal(h.timers.activeCount, 0, "timer cleared after the replay");
});

test("timer with the mount gone → dropped: onTimeout NOT called", () => {
	const h = makeHarness();
	feed(h, "/voice");
	h.setState("gone");
	h.timers.fire();
	assert.deepEqual(h.timeouts, [], "nothing is replayed into a gone mount");
	assert.equal(h.stage.active(), false);
});

test("timer with liveness merely inactive → still replays", () => {
	const h = makeHarness();
	feed(h, "/voice");
	h.setState("inactive");
	h.timers.fire();
	assert.deepEqual(h.timeouts, [["/voice"]]);
});

test("each hold clears the previous timer; a stale fire after reset is a no-op", () => {
	// Leaky fake: clearTimer is ignored, so the OLD timer's callback still runs.
	const h = makeHarness({ timers: new LeakyTimeouts() });
	feed(h, "/");
	feed(h, "v"); // restarted: old callback (gen 1) is now stale
	assert.deepEqual(h.timeouts, [], "no callback fired yet");
	h.stage.reset();
	h.timers.fire();
	assert.deepEqual(h.timeouts, [], "stale/resolved callbacks are no-ops");
	assert.equal(h.stage.active(), false);

	// Same leaky fake, timers left armed: exactly ONE valid fire (the newest gen).
	const h2 = makeHarness({ timers: new LeakyTimeouts() });
	feed(h2, "/");
	feed(h2, "voice");
	h2.timers.fire();
	assert.deepEqual(h2.timeouts, [["/", "voice"]], "only the live generation fires");
});

test("onChange fires on every stage change (arm, hold growth, resolution)", () => {
	const h = makeHarness();
	assert.equal(h.changes, 0);
	feed(h, "/");
	assert.equal(h.changes, 1, "armed → visible");
	feed(h, "v");
	assert.equal(h.changes, 2, "hold → hint grew");
	feed(h, "\r"); // "/v" is a strict prefix → replay → hidden
	assert.equal(h.changes, 3);
});

test("state flips while active: inactive replays, gone drops", () => {
	const h = makeHarness();
	feed(h, "/voice-st");
	h.setState("inactive");
	assert.deepEqual(replayOf(h, "o"), ["/voice-st", "o"]);

	const h2 = makeHarness();
	feed(h2, "/voice-st");
	h2.setState("gone");
	assert.deepEqual(feed(h2, "o"), { kind: "dropped" });
	assert.deepEqual(h2.timeouts, []);
	assert.equal(h2.stage.active(), false);
});

test("setTokens while active → held chunks replay via onTimeout", () => {
	const h = makeHarness();
	feed(h, "/voice-st");
	h.stage.setTokens([{ action: "cancel", name: "vc" }]);
	assert.deepEqual(h.timeouts, [["/voice-st"]], "staged under the OLD set → replay");
	assert.equal(h.stage.active(), false);
});

test("reset while inactive is a pass and fires no onChange", () => {
	const h = makeHarness();
	assert.deepEqual(h.stage.reset(), { kind: "pass" });
	assert.equal(h.changes, 0);
});

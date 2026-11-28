// integrations/pi/test/ui-tripwire.test.ts — the S6 guard rails (P1.M2.T1.S6):
//
// STATIC — every non-test .ts in integrations/pi is scanned (as text) for forbidden
//   paths: audio capture, providers, Enter-to-send, timer-driven insertion,
//   clipboard/save/global-typing tools, child processes, checkout paths, fs beyond
//   index.ts's single existsSync. UI timers are confined to src/ui/indicator.ts.
//   Deviation note: S2's transport/clock legitimately use setTimeout (net-transport.ts
//   write caps, session.ts realClock, native-client.ts injected Clock type) — those
//   pre-existing seams are allowed; the UI files are not.
// DYNAMIC — a scripted v1 session against an IN-PROCESS fake socket server (real
//   node:net transport, fake daemon) + MockEditor + the wrapper-test-style fake
//   pi/ctx/tui + injected indicator timers. Proves: the phase sequence, ONE splice
//   per accepted final, cancel clears the indicator BEFORE the cancel frame is
//   written, a late final after cancel causes ZERO editor calls, the loss warning,
//   and clean shutdown disposal. NO daemon, NO PTY, NO desktop.
import * as assert from "node:assert/strict";
import * as fs from "node:fs";
import * as net from "node:net";
import * as os from "node:os";
import * as path from "node:path";
import * as url from "node:url";
import test from "node:test";

import { default as voiceTypingExtension, createVoiceTypingExtension, resetStateForTest, setIndicatorTimersForTest } from "../index.ts";
import {
	currentVoiceClient,
	releaseVoiceClient,
	setNotifySink,
	setSpliceRender,
	setTargetGuardFactory,
} from "../session.ts";
import { TargetGuard } from "../src/guard.ts";
import { onSessionState, resetSessionStateForTest, sessionUiState, type SessionUiState } from "../src/ui/session-state.ts";
import { VoiceEditor } from "../editor.ts";
import { matchesKey, type KeyId } from "@earendil-works/pi-tui";
import { MockEditor } from "./mock-editor.ts";
import type {
	ExtensionAPI,
	ExtensionContext,
	KeybindingsManager,
} from "@earendil-works/pi-coding-agent";
import type { EditorComponent, EditorTheme, TUI } from "@earendil-works/pi-tui";

// HERMETICITY (R.7): never touch the operator's live voice-typing socket.
process.env.XDG_RUNTIME_DIR = fs.mkdtempSync(path.join(os.tmpdir(), "vttrip-xdg-"));

// ===========================================================================
// STATIC SCAN
// ===========================================================================

const here = path.dirname(url.fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");

function listTs(dir: string): string[] {
	const out: string[] = [];
	for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			if (entry.name === "node_modules" || entry.name === "test") continue;
			out.push(...listTs(full));
		} else if (entry.name.endsWith(".ts") && !entry.name.endsWith(".d.ts")) {
			out.push(full);
		}
	}
	return out;
}

/** Full-line `//` comments are prose (attribution headers) — stripped before the
 * path scan; code and string literals are scanned verbatim. */
function stripLineComments(text: string): string {
	return text
		.split("\n")
		.filter((line) => !/^\s*\/\//.test(line))
		.join("\n");
}

const FORBIDDEN: Array<[RegExp, string]> = [
	[/pi-voice-stt|\/home\/dustin|cgarrot/, "reference checkout path"],
	[/mediaDevices|getUserMedia/, "audio capture API"],
	[/node:child_process|execSync|spawn\(/, "child process"],
	[/\b(ffmpeg|sox|arecord|pw-cat|paplay)\b/, "audio tool"],
	[/\b(openai|deepgram|assemblyai|elevenlabs|groq|mistral|soniox|gladia)\b/i, "transcription provider"],
	[/onSend|matchesKey\(|\.submit\(|addToHistory\(|setEditorText/, "key interception / send path"],
	[/clipboard|wl-copy|xclip|xsel|osc52|\u001b\]52/, "clipboard path"],
	[/\b(wtype|ydotool|hyprctl|pactl|wpctl|playerctl|notify-send|evdev)\b/, "global typing / desktop tool"],
	[/process\.env\.(DISPLAY|WAYLAND_DISPLAY|TMUX)/, "display env probing"],
	[/\/dev\/input/, "evdev device"],
	[
		/readFileSync|readFile\(|statSync|createReadStream|readdirSync|writeFileSync|appendFile|createWriteStream/,
		"fs beyond index.ts's single existsSync",
	],
];

test("static tripwire: no forbidden path in any non-test .ts (comments stripped for the attribution allowlist)", () => {
	const files = listTs(pkgRoot);
	assert.ok(files.length > 5, "scan found the package sources");
	const violations: string[] = [];
	for (const file of files) {
		const raw = fs.readFileSync(file, "utf8");
		const rel = path.relative(pkgRoot, file);
		const scanned = stripLineComments(raw);
		for (const [re, why] of FORBIDDEN) {
			if (re.test(scanned)) violations.push(`${rel}: ${why} (${re})`);
		}
	}
	assert.deepEqual(violations, []);
});

test("static tripwire: attribution headers present in the adapted files (the ONLY allowed mentions)", () => {
	for (const rel of ["src/ui/indicator.ts", "src/ui/mappings.ts", "src/ui/feedback.ts"]) {
		const raw = fs.readFileSync(path.join(pkgRoot, rel), "utf8");
		const header = raw
			.split("\n")
			.filter((line) => /^	*\/\//.test(line) || /^\/\//.test(line))
			.join(" ")
			.replace(/\/\/\s*/g, "");
		assert.match(header, /[Aa]dapted from pi-voice-stt/, `${rel} names the reference`);
		assert.match(
			header,
			/MIT.*Copyright \(c\) 2026 pi-voice-stt contributors/s,
			`${rel} carries the MIT notice`,
			);
	}
});

test("static tripwire: UI timers confined to src/ui/indicator.ts; no editor access under src/ui/", () => {
	const files = listTs(pkgRoot);
	const intervalFiles: string[] = [];
	for (const file of files) {
		const rel = path.relative(pkgRoot, file);
		const raw = fs.readFileSync(file, "utf8");
		if (/\bsetInterval\b/.test(raw)) intervalFiles.push(rel);
		if (rel.startsWith("src/ui/") && /insertTextAtCursor|setText\(|setCursor\(|getLines\(|getCursor\(/.test(raw)) {
			assert.fail(`src/ui file touches the editor: ${rel}`);
		}
		if (rel.startsWith("src/ui/") && /\bsetTimeout\b/.test(raw)) {
			assert.fail(`UI file uses setTimeout: ${rel}`);
		}
	}
	assert.deepEqual(
		intervalFiles,
		["src/ui/indicator.ts"],
		"setInterval exists ONLY in the indicator (S2's transport/clock setTimeout seams are pre-existing and allowed)",
	);
});

// ===========================================================================
// DYNAMIC — the scripted v1 session
// ===========================================================================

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

class FakeTimers {
	private next = 1;
	private readonly live = new Map<number, { cb: () => void }>();
	setInterval(cb: () => void, _ms: number): unknown {
		const id = this.next++;
		this.live.set(id, { cb });
		return id;
	}
	clearInterval(handle: unknown): void {
		this.live.delete(handle as number);
	}
	get activeCount(): number {
		return this.live.size;
	}
}

/** P1.M3.T3.S3: timeout-fake sibling of FakeTimers for the command stage's
 * {setTimer, clearTimer} seam — the stage NEVER owns real timers (tripwire).
 * fire() runs every pending callback (a stage arms at most one at a time). */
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

/** In-process fake v1 daemon: real node:net server, newline-delimited JSON frames.
 * Replies to editor-start with starting+listening; every received frame is logged
 * into `order` (`frame:<cmd>`) so the test can prove the indicator-clear-before-
 * cancel-frame ordering. Extra events are driven by the test via send(). */
class FakeV1Peer {
	private server: net.Server | null = null;
	private sockets: net.Socket[] = [];
	/** P1.M3.T3.S4 (BUG-009): "starting-only" stops the handshake before the commit so
	 * a loss BEFORE retention is drivable on the real clock (default: full handshake). */
	private readonly opts: { handshake?: "full" | "starting-only" };

	constructor(opts: { handshake?: "full" | "starting-only" } = {}) {
		this.opts = opts;
	}
	readonly writes: string[] = [];
	readonly chunks: string[] = [];
	readonly order: string[] = [];
	socketPath = "";
	notices: Array<[string, string]> = [];

	async start(): Promise<void> {
		// Bind the CANONICAL socket path the extension resolves (runtime.ts) — the
		// XDG env is isolated per process (set at module load).
		const dir = path.join(process.env.XDG_RUNTIME_DIR ?? "", "voice-typing");
		this.socketPath = path.join(dir, "control.sock");
		fs.mkdirSync(dir, { recursive: true });
		try {
			fs.unlinkSync(this.socketPath); // stale socket from an earlier run
		} catch {}
		this.server = net.createServer((conn) => {
			this.sockets.push(conn);
			conn.setEncoding("utf8");
			let buf = "";
			conn.on("data", (chunk: string) => {
				this.chunks.push(chunk);
				buf += chunk;
				let idx: number;
				while ((idx = buf.indexOf("\n")) >= 0) {
					const line = buf.slice(0, idx).trim();
					buf = buf.slice(idx + 1);
					if (!line) continue;
					this.writes.push(line);
					try {
						const parsed = JSON.parse(line) as { cmd?: string; id?: string };
						if (parsed.cmd) this.order.push(`frame:${parsed.cmd}`);
						if (parsed.cmd === "editor-start" && parsed.id) {
							// the v1 handshake: starting, then listening (context seeded)
							this.send({ event: "starting", id: parsed.id });
							if ((this.opts.handshake ?? "full") === "full") {
								this.send({ event: "listening", id: parsed.id, context_seeded: true });
							}
						}
					} catch {
						// non-JSON (the S1 telemetry seam) — logged, ignored
					}
				}
			});
			conn.on("error", () => {});
		});
		await new Promise<void>((resolve) => this.server!.listen(this.socketPath, resolve));
	}

	send(obj: Record<string, unknown>): void {
		const line = JSON.stringify(obj) + "\n";
		for (const conn of this.sockets) {
			try {
				conn.write(line);
			} catch {}
		}
	}

	lastId(): string | undefined {
		const start = this.writes.find((w) => w.includes("editor-start"));
		if (!start) return undefined;
		return (JSON.parse(start) as { id?: string }).id;
	}

	dropSockets(): void {
		for (const conn of this.sockets.splice(0)) conn.destroy();
	}

	async close(): Promise<void> {
		this.dropSockets();
		const srv = this.server;
		this.server = null;
		if (!srv) return;
		await new Promise<void>((resolve) => srv.close(() => resolve()));
	}
}

function makePi() {
	const handlers: Record<string, Array<(event: any, ctx: ExtensionContext) => void>> = {};
	const commands: Array<{ name: string; description: string }> = [];
	const shortcuts = new Map<string, () => void>(); // P1.M3.T3.S2: captured registered handlers
	const pi = {
		on: (event: string, handler: (event: any, ctx: ExtensionContext) => void) => {
			(handlers[event] ??= []).push(handler);
		},
		registerCommand: (name: string, def: { description: string }) => {
			commands.push({ name, description: def.description });
		},
		registerShortcut: (key: string, def: { handler?: () => void }) => {
			shortcuts.set(key, def.handler ?? (() => {}));
		},
	} as unknown as ExtensionAPI;
	return { pi, handlers, commands, shortcuts };
}

function makeCtx(notices: Array<[string, string]>, theme: unknown): {
	ctx: ExtensionContext;
	getFactory(): ((
		tui: TUI,
		theme: EditorTheme,
		keybindings: KeybindingsManager,
	) => EditorComponent) | undefined;
} {
	type EditorFactory = (
		tui: TUI,
		theme: EditorTheme,
		keybindings: KeybindingsManager,
	) => EditorComponent;
	let current: EditorFactory | undefined;
	const ctx = {
		mode: "tui",
		hasUI: true,
		ui: {
			theme,
			getEditorComponent: () => current,
			setEditorComponent: (factory: EditorFactory | undefined) => {
				current = factory;
			},
			notify: (msg: string, level?: string) => {
				notices.push([msg, level ?? "info"]);
			},
		},
	} as unknown as ExtensionContext;
	return { ctx, getFactory: () => current };
}

async function waitFor(cond: () => boolean, ms = 2000, what = "condition"): Promise<void> {
	const start = Date.now();
	while (!cond()) {
		if (Date.now() - start > ms) {
			throw new Error(`waitFor timeout: ${what}`);
		}
		await new Promise((r) => setImmediate(r));
	}
}

interface Rig {
	peer: FakeV1Peer;
	timers: FakeTimers;
	editor: VoiceEditor;
	phases: SessionUiState[];
	drive(action: "start" | "stop" | "cancel"): void;
	mockEditor: MockEditor;
	cleanup(): Promise<void>;
}

async function makeRig(opts: { handshake?: "full" | "starting-only" } = {}): Promise<Rig> {
	resetStateForTest();
	resetSessionStateForTest();
	const timers = new FakeTimers();
	setIndicatorTimersForTest(timers as never);
	const peer = new FakeV1Peer(opts);
	await peer.start();

	const { pi, handlers } = makePi();
	voiceTypingExtension(pi);
	const uiTheme = {
		fg: (name: string, s: string) => `\u001b[${({ accent: 36, error: 31, warning: 33 } as Record<string, number>)[name] ?? 0}m${s}\u001b[0m`,
	};
	const notices: Array<[string, string]> = peer.notices;
	const { ctx, getFactory } = makeCtx(notices, uiTheme);
	handlers["session_start"]![0]!({}, ctx); // mounts the editor + the client + the indicator
	const editor = getFactory()!(fakeTui() as unknown as TUI, fakeTheme() as unknown as EditorTheme, fakeKeybindings() as unknown as KeybindingsManager) as VoiceEditor;

	// The splice target: a MockEditor pinned by OUR guard factory (replacing the
	// index-installed one) so the call log is observable — the REAL session.ts/splice
	// path is exercised end to end.
	const mockEditor = new MockEditor([""]);
	setTargetGuardFactory(() => {
		return new TargetGuard({
			mount: {
				instance: () => mockEditor,
				checkMounted: () => true,
				valid: () => true,
			},
			editor: mockEditor as unknown as EditorComponent,
			client: () => currentVoiceClient(),
		});
	});

	const phases: SessionUiState[] = [];
	onSessionState((s) => {
		phases.push(s);
		peer.order.push(`indicator:${s}`);
	});

	return {
		peer,
		timers,
		editor,
		phases,
		mockEditor,
		drive: (action) => {
			// the mounted wrapper's own action surface drives the SAME runVoiceAction
			// (index.ts's invokeAction → session.ts); outcomes surface via phases/notices
			editor.onVoiceAction!(action, "pointer");
		},
		async cleanup() {
			handlers["session_shutdown"]?.[0]?.({}, ctx);
			await peer.close();
		},
	};
}

test("dynamic tripwire: start → splice → stop phases, exactly ONE insert, protocol frames only", async () => {
	const rig = await makeRig();
	try {
		// 1. Start → peer replies starting + listening.
		rig.drive("start");
		await waitFor(() => rig.peer.writes.some((w) => w.includes("editor-start")), 2000, "start frame");
		await waitFor(() => rig.phases.includes("listening"), 2000, "listening");
		assert.deepEqual(rig.phases, ["starting", "listening"]);
		assert.equal(rig.mockEditor.calls.insertTextAtCursor, 0, "no editor calls before a final");

		// 2. One final → the S4 splice → exactly ONE insert + one applied ack.
		const id = rig.peer.lastId()!;
		rig.peer.send({ event: "final", id, seq: 1, text: "hello" });
		await waitFor(() => rig.mockEditor.calls.insertTextAtCursor === 1, 2000, "splice");
		assert.deepEqual(rig.mockEditor.insertedTexts, ["hello"]);
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"applied"')), 2000, "ack");
		assert.match(rig.peer.writes.find((w) => w.includes('"cmd":"applied"'))!, /"seq":1/);

		// 3. Stop → finishing (local) → daemon finishing → ended(stopped) → cleared.
		rig.drive("stop");
		assert.equal(rig.phases[rig.phases.length - 1], "finishing");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"stop"')), 2000, "stop frame");
		const id2 = rig.peer.lastId()!;
		rig.peer.send({ event: "finishing", id: id2 });
		rig.peer.send({ event: "ended", id: id2, reason: "stopped", recoverable: false });
		await waitFor(() => rig.phases[rig.phases.length - 1] === "ended", 2000, "ended");

		assert.deepEqual(
			rig.phases,
			["starting", "listening", "finishing", "ended"],
			"the PRD phase sequence (daemon finishing is a same-state no-op)",
		);
		const cmds = rig.peer.writes
			.map((w) => (JSON.parse(w) as { cmd?: string }).cmd)
			.filter((c): c is string => typeof c === "string");
		assert.ok(cmds.every((c) => ["editor-start", "ping", "applied", "stop"].includes(c)), `frames ⊆ protocol set: ${cmds}`);
		assert.ok(rig.peer.chunks.every((c) => !c.includes("\r")), "no CR in any frame payload");
		assert.equal(rig.mockEditor.calls.setText, 0);
		assert.equal((rig.mockEditor as unknown as { calls: { undo: number } }).calls.undo >= 0, true);
	} finally {
		await rig.cleanup();
	}
});

test("dynamic tripwire: cancel clears the indicator BEFORE the cancel frame; late final is inert", async () => {
	const rig = await makeRig();
	try {
		rig.drive("start");
		await waitFor(() => rig.phases.includes("listening"), 2000, "listening");

		rig.drive("cancel");
		// setSessionState listeners run synchronously in runVoiceAction — the shared
		// order log records the indicator clear BEFORE the peer saw the cancel frame.
		assert.equal(rig.phases[rig.phases.length - 1], "ended");
		const clearedAt = rig.peer.order.indexOf("indicator:ended");
		await waitFor(() => rig.peer.order.some((e) => e === "frame:cancel"), 2000, "cancel frame");
		const cancelAt = rig.peer.order.indexOf("frame:cancel");
		assert.ok(clearedAt >= 0 && cancelAt > clearedAt, `clear (${clearedAt}) precedes frame (${cancelAt})`);

		// The late final: delivery is disabled ⇒ dropped silently — ZERO editor calls,
		// the indicator never re-lights.
		const before = rig.mockEditor.calls.insertTextAtCursor;
		const id = rig.peer.lastId()!;
		rig.peer.send({ event: "final", id, seq: 1, text: "late" });
		await new Promise((r) => setTimeout(r, 50));
		assert.equal(rig.mockEditor.calls.insertTextAtCursor, before, "no editor calls for the late final");
		assert.equal(rig.phases[rig.phases.length - 1], "ended", "no phase re-engagement");

		// Exactly ONE cancelled info line (transcript-free).
		const cancelled = rig.peer.notices.filter(([m]) => m.includes("cancelled"));
		assert.equal(cancelled.length, 1);
		assert.equal(cancelled[0]![1], "info");
		assert.doesNotMatch(cancelled[0]![0], /hello|late/);
	} finally {
		await rig.cleanup();
	}
});

test("dynamic tripwire: loss → cleared + ONE warning with the voicectl recover hint", async () => {
	const rig = await makeRig();
	try {
		rig.drive("start");
		await waitFor(() => rig.phases.includes("listening"), 2000, "listening");

		rig.peer.dropSockets(); // daemon death — the client treats any non-terminal close as loss
		await waitFor(() => rig.phases[rig.phases.length - 1] === "ended", 2000, "loss terminal");

		const warnings = rig.peer.notices.filter(([, level]) => level === "warning");
		assert.equal(warnings.length, 1, `exactly one loss warning: ${JSON.stringify(warnings)}`);
		assert.match(warnings[0]![0], /voicectl recover/);
		assert.doesNotMatch(warnings[0]![0], /hello|late/);
	} finally {
		await rig.cleanup();
	}
});

// P1.M3.T3.S4 (BUG-009): the loss notice is CONDITIONAL and truthful — private-peer
// legs on the REAL clock. After an ACKED edit the notice says the passage STAYS (never
// "nothing was typed"); before `listening` it says nothing was inserted HERE and the
// session never reached listening. Every hint is keyed to the LOST session's id, and
// no recovery frame is ever sent (the hint is text the user runs).
test("BUG-009: acknowledged edit then daemon death → ONE conditional warning, 'already inserted', session-keyed hint", async () => {
	const rig = await makeRig();
	try {
		rig.drive("start");
		await waitFor(() => rig.phases.includes("listening"), 2000, "listening");
		const id = rig.peer.lastId()!;
		rig.peer.send({ event: "final", id, seq: 1, text: "hello" });
		await waitFor(() => rig.mockEditor.calls.insertTextAtCursor === 1, 2000, "splice");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"applied"')), 2000, "ack");

		rig.peer.dropSockets(); // daemon death AFTER the ACK left the adapter
		await waitFor(() => rig.phases[rig.phases.length - 1] === "ended", 2000, "loss terminal");

		const warnings = rig.peer.notices.filter(([, level]) => level === "warning");
		assert.equal(warnings.length, 1, `exactly one loss warning: ${JSON.stringify(warnings)}`);
		const [msg] = warnings[0]!;
		assert.match(msg, /dictation stopped \(eof\)/);
		assert.match(msg, /1 passage already inserted into this editor stay there\./);
		assert.ok(msg.includes(`voicectl recover ${id}`), `hint keyed to the lost session: ${msg}`);
		assert.doesNotMatch(msg, /nothing was typed|No dictated text|are safe|Your last words/i);
		assert.ok(rig.peer.writes.every((w) => !w.includes("editor-recover")), "no recovery request is ever sent");
	} finally {
		await rig.cleanup();
	}
});

test("BUG-009: loss during starting → ONE warning: nothing inserted here, never reached listening, conditional hint", async () => {
	const rig = await makeRig({ handshake: "starting-only" });
	try {
		rig.drive("start");
		await waitFor(() => rig.peer.writes.some((w) => w.includes("editor-start")), 2000, "start frame");
		const id = rig.peer.lastId()!;
		rig.peer.dropSockets(); // the daemon dies BEFORE listening / before any final
		await waitFor(() => rig.phases[rig.phases.length - 1] === "ended", 2000, "loss terminal");

		const warnings = rig.peer.notices.filter(([, level]) => level === "warning");
		assert.equal(warnings.length, 1, `exactly one loss warning: ${JSON.stringify(warnings)}`);
		const [msg] = warnings[0]!;
		assert.match(msg, /dictation stopped \(eof\)/);
		assert.match(msg, /Nothing was inserted into this editor by this session\. The session never reached listening\./);
		assert.ok(
			msg.includes(`If the daemon kept any words for this session, \`voicectl recover ${id}\` prints them.`),
			`conditional hint keyed to the lost session: ${msg}`,
		);
		assert.doesNotMatch(msg, /nothing was typed|No dictated text|are safe|Your last words/i);
		assert.ok(rig.peer.writes.every((w) => !w.includes("editor-recover")), "no recovery request is ever sent");
	} finally {
		await rig.cleanup();
	}
});

test("dynamic tripwire: session_shutdown disposes the indicator (timers 0, no renders, unsubscribe); idempotent", async () => {
	const rig = await makeRig();
	try {
		rig.drive("start");
		await waitFor(() => rig.phases.includes("listening"), 2000, "listening");
		assert.equal(rig.timers.activeCount, 1, "the indicator timer runs while active");
	} finally {
		await rig.cleanup(); // fires session_shutdown + closes the peer
	}
	// after shutdown: timer stopped, state back to idle, a SECOND shutdown is a no-op.
	assert.equal(rig.timers.activeCount, 0);
	assert.equal(sessionUiState(), "idle");
	assert.equal(currentVoiceClient(), null);
	releaseVoiceClient(); // second release — must not throw (idempotent)
	setSpliceRender(null); // parity with the shutdown block (idempotent)
});

// ===========================================================================
// P1.M3.T3.S2 (BUG-005) — confirmed shortcut dispatch through a FAKE EFFECTIVE
// HOST. Pi 1.7.0 checks CustomEditor's public onExtensionShortcut FIRST inside
// handleInput and runs the registered handler SYNCHRONOUSLY (verified in the
// installed dist). The fake host mirrors that contract with conflict variants:
//   dispatch             — find our registered handler for the chord, call it, true
//   consumed-no-callback — true WITHOUT calling us (Pi resolved a collision away)
//   unconsumed           — false (restricted built-in conflict / nobody handled it)
//   dispatch-then-edit   — dispatch, then the "handler" also edits the draft
// The guard is pinned over the REAL mounted editor (the production shape) so the
// fail-shut legs genuinely revoke, and the confirmed-Stop drain final is spliced
// into the real draft + ACKed (P1.M3.T1.S1 contract, same client).
// ===========================================================================

const STOP_CHORD_ID = "ctrl+alt+s"; // registered shortcut (canonical key id)
const STOP_CHORD_RAW = "\x1b\x13"; // legacy terminal encoding matchesKey recognizes
const CANCEL_CHORD_ID = "alt+c";
const CANCEL_CHORD_RAW = "\x1bc";

type HostVariant = "dispatch" | "consumed-no-callback" | "unconsumed" | "dispatch-then-edit";

interface KeyboardRig {
	peer: FakeV1Peer;
	timers: FakeTimers;
	editor: VoiceEditor;
	phases: SessionUiState[];
	notices: Array<[string, string]>;
	guard: () => TargetGuard | null;
	guardFactoryCalls: () => number;
	setVariant(v: HostVariant): void;
	press(data: string): void;
	startSession(): Promise<void>;
	cleanup(): Promise<void>;
}

async function makeKeyboardRig(opts: { guardMatcher?: { isExternal(data: string): boolean } } = {}): Promise<KeyboardRig> {
	resetStateForTest();
	resetSessionStateForTest();
	const timers = new FakeTimers();
	setIndicatorTimersForTest(timers as never);
	const peer = new FakeV1Peer();
	await peer.start();

	const { pi, handlers, shortcuts } = makePi();
	const mappings = [
		{ action: "stop", shortcut: STOP_CHORD_ID },
		{ action: "cancel", shortcut: CANCEL_CHORD_ID },
	] as const;
	createVoiceTypingExtension(pi, { mappings: [...mappings] });
	assert.equal(shortcuts.size, 2, "the opt-in factory registered exactly our two shortcuts");

	const uiTheme = {
		fg: (name: string, s: string) => `\u001b[${({ accent: 36, error: 31, warning: 33 } as Record<string, number>)[name] ?? 0}m${s}\u001b[0m`,
	};
	const notices: Array<[string, string]> = peer.notices;
	const { ctx, getFactory } = makeCtx(notices, uiTheme);
	handlers["session_start"]![0]!({}, ctx); // mounts the editor + the client + the indicator
	const editor = getFactory()!(fakeTui() as unknown as TUI, fakeTheme() as unknown as EditorTheme, fakeKeybindings() as unknown as KeybindingsManager) as VoiceEditor;

	// The guard over the REAL mounted editor (production shape): the fail-shut legs
	// revoke through the REAL handleInput observation chain, and the splice target
	// (cp.editor) is the real draft. The factory invocation count pins "no re-pin".
	let liveGuard: TargetGuard | null = null;
	let guardFactoryCalls = 0;
	setTargetGuardFactory(() => {
		guardFactoryCalls += 1;
		liveGuard = new TargetGuard({
			mount: {
				instance: () => editor,
				checkMounted: () => true,
				valid: () => true,
			},
			editor,
			client: () => currentVoiceClient(),
			matcher: opts.guardMatcher,
		});
		return liveGuard;
	});

	const phases: SessionUiState[] = [];
	onSessionState((s) => phases.push(s));

	// The FAKE EFFECTIVE HOST (the host's seam — assigned in TESTS only).
	let variant: HostVariant = "dispatch";
	const dispatch = (data: string): boolean => {
		for (const [key, handler] of shortcuts) {
			if (matchesKey(data, key as KeyId)) {
				handler();
				return true;
			}
		}
		return false;
	};
	editor.onExtensionShortcut = (data: string): boolean => {
		switch (variant) {
			case "dispatch":
				return dispatch(data);
			case "consumed-no-callback":
				// Pi consumed the chord (collision resolved to another extension) — our
				// handler NEVER ran:
				return true;
			case "unconsumed":
				// restricted built-in conflict: the chord fell through to the editor:
				return false;
			case "dispatch-then-edit": {
				const handled = dispatch(data);
				if (handled) {
					// the "shortcut" handler ALSO edited the draft — the REAL mutation path
					// (insertTextAtCursor fires onChange → the intercepted accessor →
					// revision bump + onTextChanged → guard.observeChange)
					editor.insertTextAtCursor("x");
				}
				return handled;
			}
		}
	};

	return {
		peer,
		timers,
		editor,
		phases,
		notices,
		guard: () => liveGuard,
		guardFactoryCalls: () => guardFactoryCalls,
		setVariant: (v) => {
			variant = v;
		},
		press: (data) => editor.handleInput(data),
		async startSession() {
			editor.onVoiceAction!("start", "pointer");
			await waitFor(() => peer.writes.some((w) => w.includes("editor-start")), 2000, "start frame");
			await waitFor(() => phases.includes("listening"), 2000, "listening");
		},
		async cleanup() {
			handlers["session_shutdown"]?.[0]?.({}, ctx);
			await peer.close();
		},
	};
}

// ===========================================================================
// P1.M3.T3.S3 (BUG-005) — the TYPED command route: per-keystroke handleInput
// on the REAL mounted editor (makeTypedRig below); staging keeps the keys off
// the pinned draft, confirms on exact Enter, replays everything else.
// ===========================================================================

interface TypedRig extends Omit<KeyboardRig, "setVariant"> {
	stage: FakeTimeouts;
	shutdown(): void;
}

/** The typed-command rig: the DEFAULT extension (exactly the two built-in
 * tokens) unless opts.mappings adds alias commands. Same shape as
 * makeKeyboardRig — real mounted VoiceEditor, FakeV1Peer, real TargetGuard —
 * plus the injected stage timers and a manual session_shutdown trigger. */
async function makeTypedRig(opts: { mappings?: Array<{ action: "stop" | "cancel"; command: string }> } = {}): Promise<TypedRig> {
	resetStateForTest();
	resetSessionStateForTest();
	const timers = new FakeTimers();
	setIndicatorTimersForTest(timers as never);
	const stageTimers = new FakeTimeouts();
	const peer = new FakeV1Peer();
	await peer.start();

	const { pi, handlers, commands, shortcuts } = makePi();
	createVoiceTypingExtension(pi, opts.mappings ? { mappings: [...opts.mappings] } : {});
	if (opts.mappings) {
		assert.ok(
			commands.some((c) => c.name === opts.mappings![0]!.command),
			"the alias command registered through the mapping host",
		);
	} else {
		assert.equal(shortcuts.size, 0, "the default extension registers no shortcuts");
	}

	const uiTheme = { fg: (_n: string, s: string) => s };
	const notices: Array<[string, string]> = peer.notices;
	const { ctx, getFactory } = makeCtx(notices, uiTheme);
	handlers["session_start"]![0]!({}, ctx); // mounts the editor + the client + the indicator
	const editor = getFactory()!(fakeTui() as unknown as TUI, fakeTheme() as unknown as EditorTheme, fakeKeybindings() as unknown as KeybindingsManager) as VoiceEditor;
	editor.stageTimers = stageTimers; // the stage's idle timer is a test fake

	let liveGuard: TargetGuard | null = null;
	let guardFactoryCalls = 0;
	setTargetGuardFactory(() => {
		guardFactoryCalls += 1;
		liveGuard = new TargetGuard({
			mount: {
				instance: () => editor,
				checkMounted: () => true,
				valid: () => true,
			},
			editor,
			client: () => currentVoiceClient(),
		});
		return liveGuard;
	});

	const phases: SessionUiState[] = [];
	onSessionState((s) => phases.push(s));

	// No shortcuts registered by default: Pi's seam falls through (unconsumed).
	editor.onExtensionShortcut = (_data: string): boolean => false;

	return {
		peer,
		timers,
		stage: stageTimers,
		editor,
		phases,
		notices,
		guard: () => liveGuard,
		guardFactoryCalls: () => guardFactoryCalls,
		press: (data) => editor.handleInput(data),
		async startSession() {
			editor.onVoiceAction!("start", "pointer");
			await waitFor(() => peer.writes.some((w) => w.includes("editor-start")), 2000, "start frame");
			await waitFor(() => phases.includes("listening"), 2000, "listening");
		},
		shutdown() {
			handlers["session_shutdown"]?.[0]?.({}, ctx);
		},
		async cleanup() {
			handlers["session_shutdown"]?.[0]?.({}, ctx);
			await peer.close();
		},
	};
}

function typeInto(rig: TypedRig, text: string): void {
	for (const ch of text) rig.press(ch);
}

test("typed /voice-stop ⏎: guard stays live, drain final spliced + ACKed on the same client (no lost)", async () => {
	const rig = await makeTypedRig();
	try {
		await rig.startSession();
		const guardAtStart = rig.guard();
		assert.ok(guardAtStart, "Start pinned a live guard");
		assert.equal(guardAtStart!.live, true);

		const revisionBefore = rig.editor.revision;
		typeInto(rig, "/voice-stop");
		assert.equal(rig.editor.getText(), "", "the staged keys never reach the draft");
		assert.equal(rig.editor.revision, revisionBefore, "staging never edits the draft");
		rig.press("\r"); // the confirming Enter
		assert.equal(rig.editor.revision, revisionBefore, "the Enter never edits the draft");
		assert.equal(rig.guardFactoryCalls(), 1, "no re-pin");
		assert.equal(rig.guard()!.live, true, "the guard is NOT revoked by the typed route");
		assert.equal(rig.phases[rig.phases.length - 1], "finishing", "stop drained locally");
		assert.equal(rig.editor.keyStrokeCount, 12, "11 staged keys + Enter; replay never recounts");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"stop"')), 2000, "stop frame");

		// The in-flight final lands AFTER stop (Stop drains): spliced + ACKed on
		// the SAME client — the P1.M3.T1.S1 contract on the typed route.
		const id = rig.peer.lastId()!;
		rig.peer.send({ event: "final", id, seq: 1, text: "drained words" });
		await waitFor(() => rig.editor.getText().includes("drained words"), 2000, "drain splice");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"applied"')), 2000, "ack");
		assert.match(rig.peer.writes.find((w) => w.includes('"cmd":"applied"'))!, /"seq":1/);
		assert.ok(!rig.peer.writes.some((w) => w.includes("lost")), "no lost frame — never revoked");
		assert.ok(rig.notices.every(([m]) => !m.includes("lost target")), "no loss warning");

		rig.peer.send({ event: "finishing", id });
		rig.peer.send({ event: "ended", id, reason: "stopped", recoverable: false });
		await waitFor(() => rig.phases[rig.phases.length - 1] === "ended", 2000, "ended");
		const warnings = rig.notices.filter(([, level]) => level === "warning");
		assert.equal(warnings.length, 0, `no recovery hint: ${JSON.stringify(warnings)}`);
		assert.equal(rig.stage.activeCount, 0, "no lingering stage timers");
	} finally {
		await rig.cleanup();
	}
});

test("typed /voice-cancel ⏎: ended(cancelled), draft stays empty, zero splice, zero ACK", async () => {
	const rig = await makeTypedRig();
	try {
		await rig.startSession();
		typeInto(rig, "/voice-cancel");
		rig.press("\r");
		await waitFor(() => rig.phases[rig.phases.length - 1] === "ended", 2000, "ended");
		assert.equal(rig.editor.getText(), "", "cancel never edits the draft");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"cancel"')), 2000, "cancel frame");
		assert.ok(!rig.peer.writes.some((w) => w.includes('"cmd":"applied"')), "zero ACK");
		assert.ok(!rig.peer.writes.some((w) => w.includes('"cmd":"stop"')), "no stop frame");
		assert.ok(!rig.peer.writes.some((w) => w.includes('"cmd":"lost"')), "no lost frame");
		assert.ok(rig.notices.every(([m]) => !m.includes("lost target")), "no loss warning");
	} finally {
		await rig.cleanup();
	}
});

test("typed alias /vs ⏎ (mappings command): staged and routed identically to /voice-stop", async () => {
	const rig = await makeTypedRig({ mappings: [{ action: "stop", command: "vs" }] });
	try {
		await rig.startSession();
		typeInto(rig, "/vs");
		rig.press("\r");
		assert.equal(rig.guard()!.live, true, "alias confirm never revokes");
		assert.equal(rig.phases[rig.phases.length - 1], "finishing");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"stop"')), 2000, "stop frame");
		assert.ok(!rig.peer.writes.some((w) => w.includes("lost")), "no lost frame");
	} finally {
		await rig.cleanup();
	}
});

test("typed /help: the prefix break replays as ordinary input — user_input loss, text in the draft", async () => {
	const rig = await makeTypedRig();
	try {
		await rig.startSession();
		typeInto(rig, "/help");
		assert.equal(rig.editor.getText(), "/help", "the replayed text lands in the draft");
		assert.equal(rig.guard()!.revocationReason, "user_input");
		assert.equal(rig.guard()!.live, false);
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"lost"')), 2000, "lost frame");
		assert.ok(!rig.peer.writes.some((w) => w.includes('"cmd":"stop"')), "no stop frame");
	} finally {
		await rig.cleanup();
	}
});

test("typed /voice-s + Enter (strict prefix): replay → user_input loss, exactly today's behavior", async () => {
	const rig = await makeTypedRig();
	try {
		await rig.startSession();
		typeInto(rig, "/voice-s");
		assert.equal(rig.editor.getText(), "", "still staged — nothing reached the draft");
		rig.press("\r");
		// The replayed Enter is an UNSTAGED key exactly as if staging had never
		// existed: it SUBMITS the draft (submitValue clears it) — today's loss,
		// byte-identical. The loss itself came from the FIRST replayed chunk.
		assert.equal(rig.editor.getText(), "", "the replayed Enter submits + clears, exactly as today");
		assert.equal(rig.guard()!.revocationReason, "user_input");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"lost"')), 2000, "lost frame");
		assert.ok(!rig.peer.writes.some((w) => w.includes('"cmd":"stop"')));
		assert.equal(rig.editor.keyStrokeCount, 9, "8 staged keys + Enter, counted once");
	} finally {
		await rig.cleanup();
	}
});

test("typed /voice-s + idle timeout: replay via the injected stage timer (timers back to 0)", async () => {
	const rig = await makeTypedRig();
	try {
		await rig.startSession();
		typeInto(rig, "/voice-s");
		assert.equal(rig.stage.activeCount, 1, "one armed idle timer while staging");
		rig.stage.fire();
		assert.equal(rig.stage.activeCount, 0, "timer cleared after the replay");
		assert.equal(rig.editor.getText(), "/voice-s");
		assert.equal(rig.guard()!.revocationReason, "user_input");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"lost"')), 2000, "lost frame");
	} finally {
		await rig.cleanup();
	}
});

test("movement key during staging: whole-chunk deviation → replay → user_input loss", async () => {
	const rig = await makeTypedRig();
	try {
		await rig.startSession();
		typeInto(rig, "/voice");
		rig.press("\x1b[D");
		assert.equal(rig.editor.getText(), "/voice", "the arrow is consumed as a cursor move, not text");
		assert.equal(rig.guard()!.revocationReason, "user_input");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"lost"')), 2000, "lost frame");
	} finally {
		await rig.cleanup();
	}
});

test("paste during staging: bracketed-paste chunk is a deviation → replay → user_input loss", async () => {
	const rig = await makeTypedRig();
	try {
		await rig.startSession();
		typeInto(rig, "/voice");
		rig.press("\x1b[200~x\x1b[201~");
		assert.equal(rig.guard()!.revocationReason, "user_input");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"lost"')), 2000, "lost frame");
		assert.ok(!rig.peer.writes.some((w) => w.includes('"cmd":"stop"')));
		assert.notEqual(rig.editor.getText(), "", "the paste content landed as ordinary input");
	} finally {
		await rig.cleanup();
	}
});

test("nonempty draft: '/' is NOT staged — ordinary user_input loss, draft keeps the slash", async () => {
	const rig = await makeTypedRig();
	try {
		rig.editor.insertTextAtCursor("hello");
		await rig.startSession();
		rig.press("/");
		assert.equal(rig.editor.getText(), "hello/", "typed / is ordinary input on a nonempty draft");
		assert.equal(rig.guard()!.revocationReason, "user_input");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"lost"')), 2000, "lost frame");
	} finally {
		await rig.cleanup();
	}
});

test("session_shutdown during staging: the timer finds the mount gone — dropped, never replayed", async () => {
	const rig = await makeTypedRig();
	try {
		await rig.startSession();
		typeInto(rig, "/voice");
		const revisionDuring = rig.editor.revision;
		rig.shutdown();
		rig.stage.fire(); // the mount is gone ⇒ dropped, onTimeout NOT called
		assert.equal(rig.editor.getText(), "", "held keys are never replayed after unmount");
		assert.equal(rig.editor.revision, revisionDuring, "nothing edited the draft");
		assert.ok(!rig.peer.writes.some((w) => w.includes('"cmd":"stop"')));
		assert.ok(!rig.peer.writes.some((w) => w.includes('"cmd":"applied"')));
	} finally {
		await rig.cleanup(); // idempotent second shutdown + socket close
	}
});

test("/voice-start is NEVER staged: live typing replays to an ordinary user_input loss", async () => {
	const rig = await makeTypedRig();
	try {
		await rig.startSession();
		typeInto(rig, "/voice-start");
		assert.equal(rig.editor.getText(), "/voice-start", "start token is ordinary input while live");
		assert.equal(rig.guard()!.revocationReason, "user_input");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"lost"')), 2000, "lost frame");
		assert.equal(
			rig.peer.writes.filter((w) => w.includes("editor-start")).length,
			1,
			"no NEW session started — only the original editor-start",
			);
	} finally {
		await rig.cleanup();
	}
});

test("/voice-start idle: nothing stages without a live session (Pi's native command stays native)", async () => {
	const rig = await makeTypedRig();
	try {
		typeInto(rig, "/voice-start");
		assert.equal(rig.editor.getText(), "/voice-start", "plain typing with no session");
		assert.equal(rig.guard(), null, "no guard ever pinned");
		assert.equal(rig.peer.writes.length, 0, "zero socket traffic from idle typing");
	} finally {
		await rig.cleanup();
	}
});

test("confirmed Stop chord: guard stays live, drains the in-flight final, splices + ACKs (no lost)", async () => {
	const rig = await makeKeyboardRig();
	try {
		await rig.startSession();
		const guardAtStart = rig.guard();
		assert.ok(guardAtStart, "Start pinned a live guard");
		assert.equal(guardAtStart!.live, true);

		// THE BUG-005 FIX: the registered Stop chord reaches the adapter instead of
		// self-revoking. Draft/revision untouched BY THE KEY (the drain final edits
		// later, by the splice contract); no second guard is built (no re-pin).
		const revisionBefore = rig.editor.revision;
		rig.press(STOP_CHORD_RAW);
		assert.equal(rig.editor.revision, revisionBefore, "the confirmed key itself never edits the draft");
		assert.equal(rig.guardFactoryCalls(), 1, "no re-pin");
		assert.equal(rig.guard()!.live, true, "the guard is NOT revoked by the confirmed chord");
		assert.equal(rig.phases[rig.phases.length - 1], "finishing", "stop drained locally");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"stop"')), 2000, "stop frame");

		// The in-flight final lands AFTER stop (Stop drains): spliced into the pinned
		// editor + ACKed on the SAME client (P1.M3.T1.S1) — no lost anywhere.
		const id = rig.peer.lastId()!;
		rig.peer.send({ event: "final", id, seq: 1, text: "drained words" });
		await waitFor(() => rig.editor.getText().includes("drained words"), 2000, "drain splice");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"applied"')), 2000, "ack");
		assert.match(rig.peer.writes.find((w) => w.includes('"cmd":"applied"'))!, /"seq":1/);
		assert.ok(
			!rig.peer.writes.some((w) => w.includes("lost")),
			"no lost frame — the session was never revoked",
		);
		assert.ok(rig.notices.every(([m]) => !m.includes("lost target")), "no loss warning");

		// daemon finishing → ended(stopped): the normal end, never target_lost.
		rig.peer.send({ event: "finishing", id });
		rig.peer.send({ event: "ended", id, reason: "stopped", recoverable: false });
		await waitFor(() => rig.phases[rig.phases.length - 1] === "ended", 2000, "ended");
		const warnings = rig.notices.filter(([, level]) => level === "warning");
		assert.equal(warnings.length, 0, `no recovery hint: ${JSON.stringify(warnings)}`);
	} finally {
		await rig.cleanup();
	}
});

test("confirmed Cancel chord: guard released, ended(cancelled), zero splice, zero ACK", async () => {
	const rig = await makeKeyboardRig();
	try {
		await rig.startSession();
		rig.press(CANCEL_CHORD_RAW);
		assert.equal(rig.phases[rig.phases.length - 1], "ended", "cancel ends synchronously");
		await waitFor(() => rig.peer.writes.some((w) => w.includes('"cmd":"cancel"')), 2000, "cancel frame");

		// a late final is INERT (delivery disabled by cancel): no editor calls, no ACK.
		const id = rig.peer.lastId()!;
		rig.peer.send({ event: "final", id, seq: 1, text: "late" });
		await new Promise((r) => setTimeout(r, 50));
		assert.ok(!rig.editor.getText().includes("late"), "no splice");
		assert.ok(!rig.peer.writes.some((w) => w.includes('"cmd":"applied"')), "no ACK");
	} finally {
		rig.cleanup();
	}
});

// (the cancelled info line is the POINTER route's surface — runVoiceAction's notify
// return is consumed by editor.onVoiceAction's ctx.ui.notify there; the shortcut
// wrapper's contract is the indicator state + inert delivery, which are asserted above.)

test("consumed-without-dispatch (collision): fail shut — user_input loss exactly as today", async () => {
	const rig = await makeKeyboardRig();
	try {
		await rig.startSession();
		rig.setVariant("consumed-no-callback");
		const revisionBefore = rig.editor.revision;
		rig.press(STOP_CHORD_RAW);
		const guard = rig.guard()!;
		assert.equal(guard.live, false, "the guard revoked");
		assert.equal(guard.revocationReason, "user_input", "the chord stayed ordinary input");
		assert.equal(rig.editor.revision, revisionBefore, "no draft change");

		// delivery is dead: a late final causes ZERO editor calls and ZERO acks.
		const id = rig.peer.lastId()!;
		rig.peer.send({ event: "final", id, seq: 1, text: "late" });
		await new Promise((r) => setTimeout(r, 50));
		assert.ok(!rig.editor.getText().includes("late"));
		assert.ok(!rig.peer.writes.some((w) => w.includes('"cmd":"applied"')), "no ACK after loss");
	} finally {
		await rig.cleanup();
	}
});

test("unconsumed chord (restricted built-in conflict): fail shut — user_input loss", async () => {
	const rig = await makeKeyboardRig();
	try {
		await rig.startSession();
		rig.setVariant("unconsumed");
		rig.press(STOP_CHORD_RAW);
		const guard = rig.guard()!;
		assert.equal(guard.live, false);
		assert.equal(guard.revocationReason, "user_input");
	} finally {
		await rig.cleanup();
	}
});

test("dispatch-then-edit: the observers stay armed — a shortcut that edits still revokes via edit", async () => {
	const rig = await makeKeyboardRig();
	try {
		await rig.startSession();
		rig.setVariant("dispatch-then-edit");
		rig.press(STOP_CHORD_RAW);
		const guard = rig.guard()!;
		assert.equal(guard.live, false);
		assert.equal(guard.revocationReason, "edit", "the edit revoked, NOT the key observation");
		assert.ok(rig.editor.getText().includes("x"), "the edit landed in the draft");
	} finally {
		await rig.cleanup();
	}
});

test("ordinary key unchanged: user_input loss on the legacy path (client lost)", async () => {
	const rig = await makeKeyboardRig();
	try {
		await rig.startSession();
		const guard0 = rig.guard()!;

		rig.press("x"); // ordinary typing — NOT a registered chord
		assert.equal(guard0.live, false);
		assert.equal(guard0.revocationReason, "user_input");
		await waitFor(() => rig.peer.writes.some((w) => w.includes("lost")), 2000, "lost frame");
	} finally {
		await rig.cleanup();
	}
});

test("external chord unchanged: external_action loss (the remap-aware matcher class)", async () => {
	const rig = await makeKeyboardRig({
		guardMatcher: { isExternal: (data) => matchesKey(data, "alt+e") },
	});
	try {
		await rig.startSession();
		const guard0 = rig.guard()!;
		rig.press("\x1be"); // alt+e — the fake external-editor chord
		assert.equal(guard0.live, false);
		assert.equal(guard0.revocationReason, "external_action", "external chord class unchanged");
		assert.ok(!rig.editor.getText().includes("x"), "no draft change");
	} finally {
		await rig.cleanup();
	}
});

test("DEFAULT extension: zero shortcuts registered, zero arbiter keys — every chord is ordinary input", async () => {
	resetStateForTest();
	resetSessionStateForTest();
	const timers = new FakeTimers();
	setIndicatorTimersForTest(timers as never);
	const peer = new FakeV1Peer();
	await peer.start();
	try {
		const { pi, handlers, shortcuts } = makePi();
		voiceTypingExtension(pi); // the default export — EMPTY options
		const uiTheme = { fg: (_n: string, s: string) => s };
		const notices: Array<[string, string]> = peer.notices;
		const { ctx, getFactory } = makeCtx(notices, uiTheme);
		handlers["session_start"]![0]!({}, ctx);
		const editor = getFactory()!(fakeTui() as unknown as TUI, fakeTheme() as unknown as EditorTheme, fakeKeybindings() as unknown as KeybindingsManager) as VoiceEditor;

		assert.equal(shortcuts.size, 0, "registerShortcut never called by the default extension");
		assert.ok(editor.shortcutArbiter, "the arbiter rides the mount");
		for (const chord of [STOP_CHORD_RAW, CANCEL_CHORD_RAW, STOP_CHORD_ID, CANCEL_CHORD_ID, "x"]) {
			assert.equal(editor.shortcutArbiter!.isCandidate(chord), null, `zero keys: ${JSON.stringify(chord)} is ordinary input`);
		}
	} finally {
		await peer.close();
	}
});
